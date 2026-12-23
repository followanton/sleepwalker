// Accounts: the rules for their address, what goes with them when they are deleted, and
// how many saved tests each of them can keep.
import assert from 'node:assert/strict';
import { createSavedTest, createUser, queueContentRun, queueSavedRun, queueVisibilityRun } from './helpers.mjs';

export async function testAccounts(admin, pg) {
  const create = async email => (await admin.query('SELECT create_account($1, 0) AS id', [email])).rows[0].id;
  const profile = async id => (await admin.query('SELECT * FROM profiles WHERE id = $1', [id])).rows[0];

  const plain = await profile((await admin.query('SELECT create_account() AS id')).rows[0].id);
  assert.match(plain.id, /^[0-9a-f-]{36}$/);
  assert.deepEqual({ email: plain.email, notify_email: plain.notify_email, suspended_at: plain.suspended_at,
    suspended_reason: plain.suspended_reason }, { email: null, notify_email: true, suspended_at: null, suspended_reason: null });
  assert.equal((await profile(await create('  Someone@Example.TEST '))).email, 'someone@example.test',
    'Addresses are stored without spaces around them and in lower case');
  for (const email of ['', '   ', null]) {
    assert.equal((await profile(await create(email))).email, null, 'An account does not need an address');
  }
  for (const email of ['someone@example.test', 'SOMEONE@example.test']) {
    await assert.rejects(create(email), error => {
      assert.equal(error.code, '23505');
      assert.equal(error.constraint, 'profiles_email_key');
      return true;
    }, 'One address belongs to one account');
  }
  for (const email of ['ab', `${'x'.repeat(320)}@example.test`]) await assert.rejects(create(email), /profiles_email_check/);
  await create(`${'x'.repeat(307)}@example.test`);
  console.log('PASS: account defaults, optional addresses, one account per address');

  const alice = await createUser(admin, { credits: 100 }), bob = await createUser(admin, { credits: 100 });
  for (const user of [alice, bob]) {
    const test = await createSavedTest(admin, user, { schedule: 'daily' });
    await queueSavedRun(admin, user, test, { credits: 3 });
    await queueContentRun(admin, user, { testId: test });
    await queueVisibilityRun(admin, user, { probes: 2 });
    const { rows: [token] } = await admin.query(`INSERT INTO mcp_tokens (user_id, name, token_prefix, token_hash)
      VALUES ($1, 'Token', 'sw_mcp_', $2) RETURNING id`, [user, `sha256:mcp-${user}`]);
    const { rows: [key] } = await admin.query(`INSERT INTO api_keys (user_id, name, key_prefix, key_hash)
      VALUES ($1, 'Key', 'sw_api_', $2) RETURNING id`, [user, `sha256:api-${user}`]);
    await admin.query(`INSERT INTO mcp_oauth_authorization_codes
        (code_hash, user_id, name, redirect_uri, client_id, resource, code_challenge, expires_at)
      VALUES ($2, $1, 'Code', 'https://example.test/cb', 'client', 'resource', 'challenge', now())`, [user, `sha256:code-${user}`]);
    await admin.query(`INSERT INTO mcp_audit_events (user_id, token_id, tool_name) VALUES ($1, $2, 'tool')`, [user, token.id]);
    await admin.query(`INSERT INTO api_audit_events (user_id, key_id, endpoint) VALUES ($1, $2, '/v1/synthetic')`, [user, key.id]);
    await admin.query(`INSERT INTO security_events (event_type, user_id, test_id) VALUES ('synthetic', $1, $2)`, [user, test]);
  }
  const tables = ['profiles', 'tests', 'runs', 'content_runs', 'visibility_runs', 'visibility_probes', 'mcp_tokens',
    'api_keys', 'mcp_oauth_authorization_codes', 'credit_grants', 'credit_ledger', 'usage_events', 'mcp_audit_events',
    'api_audit_events', 'security_events', 'action_decisions'];
  const owned = async user => (await admin.query(`SELECT ${tables.map(table =>
    `(SELECT count(*)::int FROM ${table} WHERE ${table === 'profiles' ? 'id' : 'user_id'} = $1) AS ${table}`)}`, [user])).rows[0];
  const bobBefore = await owned(bob);
  assert.ok(Object.values(bobBefore).every(n => n > 0), 'The example covers every table');
  await admin.query('DELETE FROM profiles WHERE id = $1', [alice]);
  assert.ok(Object.values(await owned(alice)).every(n => n === 0), 'Nothing of a deleted account points to it any more');
  assert.deepEqual(await owned(bob), bobBefore, 'Other accounts keep everything');
  await admin.query('DELETE FROM profiles WHERE id = $1', [bob]);
  console.log('PASS: deleting an account removes its data and nothing of another account');

  await admin.query('UPDATE instance_settings SET max_tests_per_user = 3');
  const count = async owner => (await admin.query('SELECT count(*)::int AS n FROM tests WHERE user_id = $1', [owner])).rows[0].n;
  const carol = await createUser(admin);
  for (let i = 0; i < 3; i++) await createSavedTest(admin, carol);
  await assert.rejects(createSavedTest(admin, carol), error => {
    assert.equal(error.message, 'saved test limit reached');
    assert.equal(error.code, 'P0001');
    assert.equal(error.detail, 'Each account can keep up to 3 saved tests.');
    return true;
  });
  assert.equal(await count(carol), 3);

  const dave = await createUser(admin);
  await assert.rejects(admin.query(`INSERT INTO tests (user_id, name, url, test_type)
    SELECT $1, 'Bulk ' || n, 'https://example.test', 'ai_citations' FROM generate_series(1, 4) n`, [dave]), /saved test limit reached/);
  assert.equal(await count(dave), 0, 'A bulk insert over the limit is rejected as a whole');
  await createSavedTest(admin, dave);
  assert.equal(await count(dave), 1, 'The limit applies per account');

  const erin = await createUser(admin);
  await createSavedTest(admin, erin);
  await createSavedTest(admin, erin);
  const a = pg.getPgClient(), b = pg.getPgClient();
  await a.connect();
  try {
    await b.connect();
    await a.query('BEGIN');
    await createSavedTest(a, erin);
    const second = createSavedTest(b, erin).then(() => 'inserted', error => error.message);
    await new Promise(resolve => setTimeout(resolve, 200));
    await a.query('COMMIT');
    assert.equal(await second, 'saved test limit reached', 'Concurrent inserts cannot pass the limit');
  } finally {
    await a.end();
    await b.end();
  }
  assert.equal(await count(erin), 3);

  await admin.query('DELETE FROM tests WHERE id = (SELECT id FROM tests WHERE user_id = $1 LIMIT 1)', [carol]);
  await createSavedTest(admin, carol);
  await admin.query('UPDATE instance_settings SET max_tests_per_user = 0');
  await assert.rejects(createSavedTest(admin, dave), /saved test limit reached/);
  await admin.query('UPDATE instance_settings SET max_tests_per_user = NULL');
  await createSavedTest(admin, carol);
  assert.equal(await count(carol), 4, 'NULL means no limit');
  await admin.query('UPDATE instance_settings SET max_tests_per_user = 100');
  console.log('PASS: saved test limit from instance_settings, per account, for bulk and concurrent inserts, NULL for no limit');
}
