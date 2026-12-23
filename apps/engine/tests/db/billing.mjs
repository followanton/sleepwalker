// Credits as a usage meter: the usage summary, the starting credits and manual top-ups.
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { createUser, creditBalance } from './helpers.mjs';

export async function testUsageSummary(client) {
  const user = await createUser(client), other = await createUser(client);
  const insertUsage = async (userId, status, reserved, settled = null, created = '2020-01-02T12:00:00Z') => client.query(`
    INSERT INTO usage_events (user_id, source, actor_type, action_name, event_type, credit_units, status, metadata, created_at)
    VALUES ($1, 'api', 'api_key', 'test.synthetic', 'reservation', $2, $3, $4, $5)
  `, [userId, reserved, status, settled == null ? {} : { settled_credits: settled }, created]);
  await insertUsage(user, 'settled', 9, 3);
  await insertUsage(user, 'released', 6, 0);
  await insertUsage(user, 'reserved', 5);
  await insertUsage(user, 'settled', 2);
  await insertUsage(other, 'settled', 999);
  await insertUsage(user, 'settled', 7, null, '2019-12-31T23:30:00-02:00');
  await insertUsage(user, 'settled', 900, null, '2019-12-30T00:00:00Z');
  await insertUsage(user, 'settled', 9999, null, new Date(Date.now() + 86400000).toISOString());
  const { rows } = await client.query(`SELECT get_usage_credit_summary($1, '2020-01-01T00:00:00Z') AS summary`, [user]);
  assert.equal(rows[0].summary.used_credit_units, 912, 'Lifetime usage includes history, not foreign or future rows');
  assert.equal(rows[0].summary.timezone, 'UTC');
  assert.deepEqual(rows[0].summary.daily_usage, [
    { day: '2020-01-01', source: 'api', action_count: 1, settled_credit_units: 7, pending_credit_units: 0 },
    { day: '2020-01-02', source: 'api', action_count: 4, settled_credit_units: 5, pending_credit_units: 5 },
  ], 'Days are UTC days, whatever the time zone of the server');
  console.log('PASS: usage totals from actual settlements, per UTC day and per account');
}

export async function testBilling(admin) {
  const grants = async user => (await admin.query(`SELECT source, credit_units, remaining_credit_units, metadata
    FROM credit_grants WHERE user_id = $1 ORDER BY created_at`, [user])).rows;
  const ledger = async user => (await admin.query(`SELECT entry_type, status, action_name, credit_units, metadata
    FROM credit_ledger WHERE user_id = $1 ORDER BY created_at`, [user])).rows;
  const create = async (...args) => (await admin.query(
    `SELECT create_account(${args.map((_, i) => `$${i + 1}`).join(', ')}) AS id`, args)).rows[0].id;
  const start = { grant_type: 'admin', note: 'Starting credits' };

  // Without a number an account starts with the amount in instance_settings.
  const first = await create();
  assert.deepEqual(await grants(first),
    [{ source: 'admin', credit_units: '1000000.00', remaining_credit_units: '1000000.00', metadata: start }]);
  assert.deepEqual(await ledger(first), [{ entry_type: 'grant', status: 'posted',
    action_name: 'billing.credits.admin_grant', credit_units: '1000000.00', metadata: start }]);
  await admin.query('UPDATE instance_settings SET starting_credits = 250');
  assert.equal(await creditBalance(admin, await create()), 250);
  assert.equal(await creditBalance(admin, first), 1000000, 'The setting only counts for new accounts');
  await admin.query('UPDATE instance_settings SET starting_credits = 0');
  assert.deepEqual(await grants(await create()), []);
  await assert.rejects(admin.query('UPDATE instance_settings SET starting_credits = -1'), /violates check constraint/);
  await admin.query('UPDATE instance_settings SET starting_credits = 1000000');

  // A number given for one account replaces the setting. 0 means no credits.
  assert.equal(await creditBalance(admin, await create(null, 12.345)), 12.35);
  const none = await create(null, 0);
  assert.deepEqual(await grants(none), []);
  assert.deepEqual(await ledger(none), []);
  const count = async () => (await admin.query('SELECT count(*)::int AS n FROM profiles')).rows[0].n;
  const before = await count();
  for (const amount of ['-1', '-0.001', '0.001', 'NaN', 'Infinity', '-Infinity', '10000000000']) {
    await assert.rejects(create(null, amount), /p_credit_units must be/, `starting credits ${amount}`);
  }
  assert.equal(await count(), before, 'A refused amount leaves no account behind');
  console.log('PASS: starting credits from instance_settings or for one account, 0 for none, impossible amounts refused');

  const user = await create(null, 1000);
  const topped = (await admin.query(`SELECT grant_admin_credits($1, 500, '  Manual top-up  ') AS id`, [user])).rows[0].id;
  assert.match(topped, /^[0-9a-f-]{36}$/);
  assert.equal(await creditBalance(admin, user), 1500);
  assert.deepEqual((await admin.query(`SELECT source, credit_units, remaining_credit_units, metadata FROM credit_grants WHERE id = $1`, [topped])).rows,
    [{ source: 'admin', credit_units: '500.00', remaining_credit_units: '500.00', metadata: { grant_type: 'admin', note: 'Manual top-up' } }]);
  assert.deepEqual((await admin.query(`SELECT entry_type, status, action_name, credit_units, idempotency_key, metadata
    FROM credit_ledger WHERE grant_id = $1`, [topped])).rows, [{ entry_type: 'grant', status: 'posted',
    action_name: 'billing.credits.admin_grant', credit_units: '500.00', idempotency_key: null,
    metadata: { grant_type: 'admin', note: 'Manual top-up' } }]);
  const unnoted = (await admin.query('SELECT grant_admin_credits($1, 12.345) AS id', [user])).rows[0].id;
  assert.deepEqual((await admin.query('SELECT credit_units, metadata FROM credit_grants WHERE id = $1', [unnoted])).rows,
    [{ credit_units: '12.35', metadata: { grant_type: 'admin' } }]);
  await assert.rejects(admin.query('SELECT grant_admin_credits($1, 10, NULL)', [randomUUID()]), /account not found/);
  await assert.rejects(admin.query('SELECT grant_admin_credits(NULL, 10, NULL)'), /account not found/);
  for (const amount of ['0', '-5', null, 'NaN', 'Infinity', '10000000000']) {
    await assert.rejects(admin.query('SELECT grant_admin_credits($1, $2::numeric, NULL)', [user, amount]),
      /p_credit_units must be greater than 0/, `amount ${amount}`);
  }
  await assert.rejects(admin.query('SELECT grant_admin_credits($1, 0.001, NULL)', [user]), /at least 0\.01/);
  assert.equal(await creditBalance(admin, user), 1512.35, 'Rejected top-ups change nothing');
  console.log('PASS: grant_admin_credits adds a grant and a ledger entry, rounds to cents and rejects bad input');
}
