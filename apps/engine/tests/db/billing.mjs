// Credits as a usage meter: the sign-up grant, instance settings and manual top-ups.
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { asRole, asUser, confirmUser, createUser, creditBalance } from './helpers.mjs';

export async function testBilling(admin, pg) {
  const grants = async user => (await admin.query(`SELECT source, credit_units, remaining_credit_units
    FROM credit_grants WHERE user_id = $1 ORDER BY created_at`, [user])).rows;
  const ledger = async user => (await admin.query(`SELECT entry_type, status, action_name, credit_units, idempotency_key
    FROM credit_ledger WHERE user_id = $1 ORDER BY created_at`, [user])).rows;
  const setGrant = amount => admin.query('UPDATE instance_settings SET signup_credit_grant = $1', [amount]);
  const signupGrant = (user, amount) => [{ entry_type: 'grant', status: 'posted', action_name: 'billing.credits.signup_grant',
    credit_units: amount, idempotency_key: `signup:${user}` }];

  // Email confirmation off: Auth inserts the user already confirmed.
  const instant = await createUser(admin, { confirmed: true });
  assert.deepEqual(await grants(instant), [{ source: 'signup', credit_units: '1000000.00', remaining_credit_units: '1000000.00' }]);
  assert.deepEqual(await ledger(instant), signupGrant(instant, '1000000.00'));
  await confirmUser(admin, instant);
  assert.equal(await creditBalance(admin, instant), 1000000, 'A later confirmation update grants nothing more');

  // Email confirmation on: the profile exists at sign-up, credits arrive at confirmation, once.
  const pending = await createUser(admin);
  assert.equal((await admin.query('SELECT count(*)::int AS n FROM profiles WHERE id = $1', [pending])).rows[0].n, 1);
  assert.equal(await creditBalance(admin, pending), 0, 'No credits before the address is confirmed');
  await confirmUser(admin, pending);
  await confirmUser(admin, pending);
  assert.deepEqual(await ledger(pending), signupGrant(pending, '1000000.00'));

  // Auth with auto-confirm inserts and then confirms within one transaction.
  await admin.query('BEGIN');
  let autoconfirmed;
  try {
    autoconfirmed = await createUser(admin);
    await confirmUser(admin, autoconfirmed);
    await admin.query('COMMIT');
  } catch (error) {
    await admin.query('ROLLBACK');
    throw error;
  }
  assert.deepEqual(await ledger(autoconfirmed), signupGrant(autoconfirmed, '1000000.00'));

  // Concurrent grants for one user serialize: one grant, no error.
  const racing = await createUser(admin);
  const a = pg.getPgClient(), b = pg.getPgClient();
  await a.connect();
  try {
    await b.connect();
    await a.query('BEGIN');
    await a.query(`SELECT grant_signup_credit_balance($1, $2, 'race-a')`, [racing, `${racing}@example.test`]);
    const second = b.query(`SELECT grant_signup_credit_balance($1, $2, 'race-b')`, [racing, `${racing}@example.test`]);
    await new Promise(resolve => setTimeout(resolve, 200));
    await a.query('COMMIT');
    await second;
  } finally {
    await a.end();
    await b.end();
  }
  assert.deepEqual(await ledger(racing), signupGrant(racing, '1000000.00'));
  console.log('PASS: sign-up grant exactly once with email confirmation off, on, auto-confirm and concurrent confirmations');

  // instance_settings.signup_credit_grant sets the amount at grant time; 0 turns it off.
  const waiting = await createUser(admin);
  await setGrant(250);
  const small = await createUser(admin, { confirmed: true });
  assert.deepEqual(await grants(small), [{ source: 'signup', credit_units: '250.00', remaining_credit_units: '250.00' }]);
  await confirmUser(admin, waiting);
  assert.equal(await creditBalance(admin, waiting), 250, 'The amount is read when the grant happens');
  await setGrant(0);
  const none = await createUser(admin, { confirmed: true });
  assert.equal((await admin.query('SELECT count(*)::int AS n FROM profiles WHERE id = $1', [none])).rows[0].n, 1,
    'Sign-up still creates the profile when the grant is off');
  assert.deepEqual(await grants(none), []);
  assert.deepEqual(await ledger(none), []);
  await setGrant(250);
  await confirmUser(admin, none);
  assert.equal(await creditBalance(admin, none), 0, 'Raising the grant later is not retroactive');
  await setGrant(1000000);
  console.log('PASS: instance_settings controls the sign-up grant amount, and 0 turns it off');

  // Manual top-ups by an operator or the service role.
  const topped = await asRole(admin, 'service_role', async () => (await admin.query(
    `SELECT grant_admin_credits($1, 500, '  Manual top-up  ') AS id`, [pending])).rows[0].id);
  assert.match(topped, /^[0-9a-f-]{36}$/);
  assert.equal(await creditBalance(admin, pending), 1000500);
  assert.deepEqual((await admin.query(`SELECT source, credit_units, remaining_credit_units, metadata FROM credit_grants WHERE id = $1`, [topped])).rows,
    [{ source: 'admin', credit_units: '500.00', remaining_credit_units: '500.00', metadata: { grant_type: 'admin', note: 'Manual top-up' } }]);
  assert.deepEqual((await admin.query(`SELECT entry_type, status, action_name, credit_units, idempotency_key, metadata
    FROM credit_ledger WHERE grant_id = $1`, [topped])).rows, [{ entry_type: 'grant', status: 'posted',
    action_name: 'billing.credits.admin_grant', credit_units: '500.00', idempotency_key: null,
    metadata: { grant_type: 'admin', note: 'Manual top-up' } }]);
  const unnoted = (await admin.query('SELECT grant_admin_credits($1, 12.345) AS id', [pending])).rows[0].id;
  assert.deepEqual((await admin.query('SELECT credit_units, metadata FROM credit_grants WHERE id = $1', [unnoted])).rows,
    [{ credit_units: '12.35', metadata: { grant_type: 'admin' } }]);
  await assert.rejects(admin.query('SELECT grant_admin_credits($1, 10, NULL)', [randomUUID()]), /user not found/);
  await assert.rejects(admin.query('SELECT grant_admin_credits(NULL, 10, NULL)'), /user not found/);
  for (const amount of ['0', '-5', null, 'NaN', 'Infinity', '10000000000']) {
    await assert.rejects(admin.query('SELECT grant_admin_credits($1, $2::numeric, NULL)', [pending, amount]),
      /p_credit_units must be greater than 0/, `amount ${amount}`);
  }
  await assert.rejects(admin.query('SELECT grant_admin_credits($1, 0.001, NULL)', [pending]), /at least 0\.01/);
  assert.equal(await creditBalance(admin, pending), 1000512.35, 'Rejected top-ups change nothing');
  console.log('PASS: grant_admin_credits adds a grant and a ledger entry, rounds to cents and rejects bad input');

  // Browser roles cannot mint credits or read instance settings.
  const attempts = [
    `SELECT grant_admin_credits('${pending}', 100, NULL)`,
    `SELECT grant_signup_credit_balance('${pending}', 'someone@example.test', 'browser')`,
    `INSERT INTO credit_grants (user_id, source, credit_units, remaining_credit_units) VALUES ('${pending}', 'admin', 1, 1)`,
    `UPDATE credit_grants SET remaining_credit_units = credit_units WHERE user_id = '${pending}'`,
    `INSERT INTO credit_ledger (user_id, entry_type, credit_units) VALUES ('${pending}', 'grant', 1)`,
    'SELECT * FROM instance_settings',
    'UPDATE instance_settings SET signup_credit_grant = 9999999999',
  ];
  for (const role of ['anon', 'authenticated']) {
    await asRole(admin, role, async () => {
      for (const statement of attempts) await assert.rejects(admin.query(statement), /permission denied/, `${role}: ${statement}`);
    });
  }
  await asUser(admin, pending, async () => {
    for (const statement of attempts) await assert.rejects(admin.query(statement), /permission denied/, statement);
  });
  assert.equal(await creditBalance(admin, pending), 1000512.35);
  console.log('PASS: browser roles cannot mint credits, change balances or read instance settings');
}
