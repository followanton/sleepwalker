// What a signed-in browser session can do: its own profile (without the suspension
// fields) and preferences, its own saved tests and runs, nothing of other accounts, no
// more saved tests than the limit, and only saved tests within the action limits.
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { asRole, asUser, createSavedTest, createUser } from './helpers.mjs';

export async function testAccounts(admin, pg) {
  const alice = await createUser(admin, { confirmed: true });
  const bob = await createUser(admin, { confirmed: true });
  const profile = async id => (await admin.query('SELECT * FROM profiles WHERE id = $1', [id])).rows[0];
  const aliceBefore = await profile(alice);

  await asUser(admin, alice, async () => {
    assert.deepEqual((await admin.query('SELECT id FROM profiles')).rows, [{ id: alice }], 'A user sees only their own profile');
    const own = (await admin.query(`SELECT id, email, created_at, updated_at, notify_email, onboarding_version
      FROM profiles`)).rows;
    assert.deepEqual(own.map(row => row.id), [alice], 'Named profile columns stay readable');
    for (const statement of ['SELECT * FROM profiles', 'SELECT suspended_at FROM profiles',
      'SELECT suspended_reason FROM profiles', 'SELECT id FROM profiles WHERE suspended_at IS NULL']) {
      await assert.rejects(admin.query(statement), /permission denied/, `${statement} must not reveal the suspension fields`);
    }
    const updated = await admin.query(`UPDATE profiles SET notify_email = false, onboarding_version = 2
      WHERE id = $1 RETURNING notify_email, onboarding_version`, [alice]);
    assert.deepEqual(updated.rows, [{ notify_email: false, onboarding_version: 2 }]);
    for (const [column, value] of [['email', 'someone-else@example.test'], ['suspended_at', new Date().toISOString()],
      ['suspended_reason', 'cleared by user'], ['id', bob], ['created_at', '2000-01-01T00:00:00Z'], ['updated_at', '2000-01-01T00:00:00Z']]) {
      await assert.rejects(admin.query(`UPDATE profiles SET ${column} = $1 WHERE id = $2`, [value, alice]),
        /permission denied/, `profiles.${column} is not writable by users`);
    }
    await assert.rejects(admin.query('INSERT INTO profiles (id, email) VALUES ($1, $2)', [randomUUID(), 'new@example.test']), /permission denied/);
    await assert.rejects(admin.query('DELETE FROM profiles WHERE id = $1', [alice]), /permission denied/);
    assert.equal((await admin.query('UPDATE profiles SET notify_email = false WHERE id = $1', [bob])).rowCount, 0,
      'Another account cannot be changed');
  });
  const aliceAfter = await profile(alice);
  assert.equal(aliceAfter.email, aliceBefore.email);
  assert.equal((await profile(bob)).notify_email, true);

  await admin.query(`UPDATE profiles SET suspended_at = now(), suspended_reason = 'synthetic review' WHERE id = $1`, [alice]);
  await asUser(admin, alice, async () => {
    await assert.rejects(admin.query('UPDATE profiles SET suspended_at = NULL WHERE id = $1', [alice]), /permission denied/);
    await assert.rejects(admin.query('UPDATE profiles SET suspended_reason = NULL WHERE id = $1', [alice]), /permission denied/);
    await assert.rejects(admin.query('SELECT suspended_reason FROM profiles WHERE id = $1', [alice]), /permission denied/,
      'A suspended user cannot read the internal reason');
  });
  assert.notEqual((await profile(alice)).suspended_at, null, 'A suspended user cannot lift the suspension');
  await admin.query('UPDATE profiles SET suspended_at = NULL, suspended_reason = NULL WHERE id = $1', [alice]);
  console.log('PASS: users read their profile without the suspension fields and change only notify_email and onboarding_version');

  const bobTest = await createSavedTest(admin, bob);
  const aliceTest = await asUser(admin, alice, async () => (await admin.query(
    `INSERT INTO tests (user_id, name, url, test_type) VALUES ($1, 'Acme Outdoor', 'https://example.test', 'ai_citations')
     RETURNING id`, [alice])).rows[0].id);
  const insertRun = (testId, owner, results, extra = {}) => admin.query(`INSERT INTO runs (test_id, user_id, status, url, ca_result)
    VALUES ($1, $2, 'good', 'https://example.test', $3)`, [testId, owner, { results, ...extra }]);
  const trace = { version: 1, status: 'reported', searches: [{ queries: ['best tents'], sources: [] }] };
  await insertRun(aliceTest, alice, [{ prompt: 'Best tents', response_text: 'Acme Outdoor makes tents.', search_trace: trace }, 'raw'], {
    platform_results: {
      perplexity: { model: 'sonar', summary: { mention_rate: 100 }, results: [{ prompt: 'Best tents', response_text: 'Acme', search_trace: trace }] },
      odd: 'kept',
    },
  });
  await insertRun(bobTest, bob, [{ prompt: 'Private', response_text: 'Not for Alice' }]);

  await asUser(admin, alice, async () => {
    assert.deepEqual((await admin.query('SELECT id FROM tests')).rows, [{ id: aliceTest }]);
    assert.deepEqual((await admin.query('SELECT test_id FROM runs')).rows, [{ test_id: aliceTest }]);
    await assert.rejects(admin.query(`INSERT INTO tests (user_id, name, url) VALUES ($1, 'Forged', 'https://example.test')`, [bob]),
      /row-level security/);
    assert.equal((await admin.query(`UPDATE tests SET name = 'Taken' WHERE id = $1`, [bobTest])).rowCount, 0);
    assert.equal((await admin.query('DELETE FROM tests WHERE id = $1', [bobTest])).rowCount, 0);
    await assert.rejects(admin.query('UPDATE tests SET user_id = $1 WHERE id = $2', [bob, aliceTest]), /row-level security/);
    await assert.rejects(admin.query(`INSERT INTO runs (test_id, user_id, status, url) VALUES ($1, $2, 'pass', 'https://example.test')`,
      [aliceTest, alice]), /permission denied/);
    await assert.rejects(admin.query(`UPDATE runs SET status = 'pass' WHERE test_id = $1`, [aliceTest]), /permission denied/);
    const dashboard = (await admin.query(`SELECT * FROM get_runs_dashboard($1, '2000-01-01T00:00:00Z')`, [[aliceTest, bobTest]])).rows;
    assert.deepEqual(dashboard.map(row => row.test_id), [aliceTest], 'The dashboard RPC returns only own runs');
    assert.deepEqual(dashboard[0].ca_result.results, [{ prompt: 'Best tents', __has_response: true }, 'raw'],
      'Response text and search traces are stripped and result order kept');
    assert.deepEqual(dashboard[0].ca_result.platform_results,
      { perplexity: { model: 'sonar', summary: { mention_rate: 100 } }, odd: 'kept' },
      'Per-platform result copies are left out');
  });
  await asUser(admin, bob, async () => {
    assert.deepEqual((await admin.query('SELECT id FROM tests')).rows, [{ id: bobTest }]);
    assert.equal((await admin.query(`UPDATE tests SET name = 'Renamed' WHERE id = $1`, [bobTest])).rowCount, 1);
  });
  await asRole(admin, 'anon', async () => {
    for (const statement of ['SELECT * FROM profiles', 'SELECT * FROM tests', 'SELECT * FROM runs',
      `SELECT * FROM get_runs_dashboard(ARRAY['${aliceTest}']::uuid[], now())`]) {
      await assert.rejects(admin.query(statement), /permission denied/, statement);
    }
  });
  console.log('PASS: row level security isolates profiles, saved tests, runs and the dashboard RPC between users');

  await admin.query('UPDATE instance_settings SET max_tests_per_user = 3');
  const carol = await createUser(admin, { confirmed: true });
  const insertOwnTest = (owner, name = 'Saved test') => asUser(admin, owner, () => admin.query(
    `INSERT INTO tests (user_id, name, url) VALUES ($1, $2, 'https://example.test')`, [owner, name]));
  const count = async owner => (await admin.query('SELECT count(*)::int AS n FROM tests WHERE user_id = $1', [owner])).rows[0].n;
  for (let i = 0; i < 3; i++) await insertOwnTest(carol);
  await assert.rejects(insertOwnTest(carol), error => {
    assert.equal(error.message, 'saved test limit reached');
    assert.equal(error.detail, 'Each account can keep up to 3 saved tests.');
    return true;
  });
  assert.equal(await count(carol), 3);
  await assert.rejects(asUser(admin, alice, () => admin.query(
    `INSERT INTO tests (user_id, name, url) VALUES ($1, 'Forged', 'https://example.test')`, [carol])), /row-level security/,
    'A row for another account fails on row level security, not on that account\'s limit');

  const dave = await createUser(admin);
  await asRole(admin, 'service_role', async () => {
    await assert.rejects(admin.query(`INSERT INTO tests (user_id, name, url)
      SELECT $1, 'Bulk ' || n, 'https://example.test' FROM generate_series(1, 4) n`, [dave]), /saved test limit reached/);
  });
  assert.equal(await count(dave), 0, 'A bulk insert over the limit is rejected as a whole');

  const erin = await createUser(admin);
  await createSavedTest(admin, erin);
  await createSavedTest(admin, erin);
  const a = pg.getPgClient(), b = pg.getPgClient();
  await a.connect();
  try {
    await b.connect();
    const insert = connection => connection.query(`INSERT INTO tests (user_id, name, url) VALUES ($1, 'Race', 'https://example.test')`, [erin]);
    await a.query('BEGIN');
    await insert(a);
    const second = insert(b).then(() => 'inserted', error => error.message);
    await new Promise(resolve => setTimeout(resolve, 200));
    await a.query('COMMIT');
    assert.equal(await second, 'saved test limit reached', 'Concurrent inserts cannot pass the limit');
  } finally {
    await a.end();
    await b.end();
  }
  assert.equal(await count(erin), 3);
  await insertOwnTest(alice);
  assert.equal(await count(alice), 2, 'The limit applies per account');

  await admin.query('UPDATE instance_settings SET max_tests_per_user = NULL');
  await insertOwnTest(carol);
  assert.equal(await count(carol), 4, 'NULL means no limit');
  await admin.query('UPDATE instance_settings SET max_tests_per_user = 100');
  console.log('PASS: saved test limit from instance_settings, per account, for bulk and concurrent inserts, NULL for no limit');
}
