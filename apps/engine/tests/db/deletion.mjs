// Deleting a saved test. Runs that still wait go with it and give their credits back; a run
// that has started keeps the test. The engine turns the code 55000 into a 409 answer.
import assert from 'node:assert/strict';
import {
  createSavedTest, createUser, creditBalance, queueContentRun, queueSavedRun, queueVisibilityRun, startScheduledTest,
} from './helpers.mjs';

const isRunning = error => {
  assert.equal(error.code, '55000');
  assert.equal(error.message, 'This test is running. Wait until the run has finished before deleting it.');
  return true;
};
const hoursAgo = hours => new Date(Date.now() - hours * 3600000);

export async function testDeletion(client, pg) {
  await client.query('DELETE FROM profiles');
  const user = await createUser(client, { credits: 100 });
  const balance = () => creditBalance(client, user);
  const remove = async (id, connection = client) => (await connection.query('DELETE FROM tests WHERE id = $1', [id])).rowCount;
  const count = async (table, id) => (await client.query(
    `SELECT count(*)::int AS n FROM ${table} WHERE ${table === 'tests' ? 'id' : 'test_id'} = $1`, [id])).rows[0].n;
  const claim = async (connection = client, worker = 'worker') => (await connection.query(
    'SELECT claim_saved_content_run($1, 900) AS r', [worker])).rows[0].r;
  const settle = async () => (await client.query('SELECT reconcile_credit_settlements(100) AS r')).rows[0].r;
  const finish = (connection, run, settled) => connection.query(`SELECT complete_owned_content_run('runs', $1, $2, $3) AS ok`,
    [run.id, run.ca_result.mcp.worker_id, { status: 'good', ca_result: { mcp: { ...run.ca_result.mcp,
      billing: { ...run.ca_result.mcp.billing, settlement_target_credits: settled } } } }]);

  // Finished work: the runs go with the test, other records stay without it.
  const idle = await createSavedTest(client, user);
  await client.query(`INSERT INTO runs (test_id, user_id, status, url) VALUES ($1, $2, 'good', 'https://example.test')`, [idle, user]);
  const kept = await queueContentRun(client, user, { testId: idle });
  await client.query(`INSERT INTO security_events (event_type, user_id, test_id) VALUES ('synthetic', $1, $2)`, [user, idle]);
  assert.equal(await remove(idle), 1);
  assert.deepEqual([await count('runs', idle), await count('security_events', idle), await count('content_runs', idle)], [0, 0, 0]);
  assert.equal((await client.query('SELECT test_id FROM content_runs WHERE id = $1', [kept])).rows[0].test_id, null);
  await client.query('DELETE FROM content_runs');
  await client.query('UPDATE credit_grants SET remaining_credit_units = 100');

  // Waiting runs, however long they have been waiting.
  const waiting = await createSavedTest(client, user);
  await queueSavedRun(client, user, waiting, { credits: 3 });
  await queueSavedRun(client, user, waiting, { credits: 1.5, createdAt: hoursAgo(50) });
  await queueSavedRun(client, user, waiting);
  assert.equal(await balance(), 95.5);
  assert.equal(await remove(waiting), 1);
  assert.equal(await count('runs', waiting), 0);
  assert.deepEqual(await settle(), { completed_count: 2, pending_count: 0 });
  assert.equal(await balance(), 100, 'Exactly the reserved credits come back');
  assert.deepEqual(await settle(), { completed_count: 0, pending_count: 0 });
  assert.equal(await balance(), 100, 'And only once');
  assert.deepEqual((await client.query(`SELECT DISTINCT l.status AS ledger, u.status AS usage, j.metadata->>'reason' AS reason
    FROM credit_ledger l JOIN usage_events u ON u.id = l.usage_event_id
    JOIN credit_settlement_jobs j ON j.resource_id = l.action_decision_id`)).rows,
  [{ ledger: 'released', usage: 'released', reason: 'test_deleted' }]);
  console.log('PASS: a saved test is deleted with its waiting runs, and their credits come back exactly once');

  // A started run keeps the test and the runs that wait behind it.
  const busy = await createSavedTest(client, user);
  const old = await queueSavedRun(client, user, busy, { credits: 3, createdAt: hoursAgo(50) });
  await queueSavedRun(client, user, busy, { credits: 2 });
  const jobs = async () => (await client.query('SELECT count(*)::int AS n FROM credit_settlement_jobs WHERE completed_at IS NULL')).rows[0].n;
  let running = await claim();
  assert.equal(running.id, old.id);
  await assert.rejects(remove(busy), isRunning, 'A run that waited for two days and has just started counts as running');
  assert.deepEqual([await count('tests', busy), await count('runs', busy), await jobs(), await balance()], [1, 2, 0, 95],
    'A refused delete changes nothing');
  assert.equal((await finish(client, running, 3)).rows[0].ok, true);
  assert.equal(await remove(busy), 1);
  await settle();
  assert.equal(await balance(), 97, 'The finished run is paid, the waiting one is not');

  // A crash leaves a run behind that never finishes.
  const crashed = await createSavedTest(client, user);
  const stuck = await queueSavedRun(client, user, crashed, { credits: 3 });
  await claim();
  const startedAt = hours => client.query(`UPDATE runs SET ca_result = jsonb_set(ca_result, '{mcp,started_at}', to_jsonb($2::text))
    WHERE id = $1`, [stuck.id, hoursAgo(hours).toISOString()]);
  await startedAt(23);
  await assert.rejects(remove(crashed), isRunning);
  await startedAt(25);
  assert.equal(await remove(crashed), 1);
  await settle();
  assert.equal(await balance(), 97);
  // Without a stored start the age of the row counts. Such rows come from version 0.1.0.
  for (const [hours, result] of [[2, null], [2, { mcp: { started_at: 'not a time' } }], [25, null], [25, { mcp: { started_at: 'not a time' } }]]) {
    const id = await createSavedTest(client, user);
    await client.query(`INSERT INTO runs (test_id, user_id, status, url, ca_result, created_at)
      VALUES ($1, $2, 'running', 'https://example.test', $3, $4)`, [id, user, result, hoursAgo(hours)]);
    if (hours < 24) await assert.rejects(remove(id), isRunning);
    else assert.equal(await remove(id), 1);
  }
  console.log('PASS: a running test is not deleted, a run left behind by a crash stops blocking after a day');

  const a = pg.getPgClient(), b = pg.getPgClient();
  await a.connect();
  try {
    await b.connect();
    // Waiting for a lock ends here, so that a wrong order shows as an error and not as a hang.
    for (const connection of [a, b]) await connection.query(`SET statement_timeout = '5s'`);
    await client.query('DELETE FROM tests WHERE user_id = $1 AND NOT EXISTS (SELECT 1 FROM runs WHERE test_id = tests.id)', [user]);
    const raced = await createSavedTest(client, user);
    const queued = await queueSavedRun(client, user, raced, { credits: 3 });
    await a.query('BEGIN');
    assert.equal(await remove(raced, a), 1);
    assert.equal(await claim(b), null, 'A worker does not start a run that is being deleted');
    await a.query('ROLLBACK');
    await a.query('BEGIN');
    assert.equal((await claim(a)).id, queued.id);
    await assert.rejects(remove(raced, b), isRunning, 'A run that is being started counts as running');
    await a.query('COMMIT');
    // The worker that finishes a run locks the run first and the test after it.
    running = (await client.query('SELECT to_jsonb(r) AS r FROM runs r WHERE id = $1', [queued.id])).rows[0].r;
    await a.query('BEGIN');
    await a.query('SELECT 1 FROM runs WHERE id = $1 FOR UPDATE', [queued.id]);
    await assert.rejects(remove(raced, b), isRunning, 'The delete gives way at once');
    assert.equal((await finish(a, running, 3)).rows[0].ok, true);
    await a.query('COMMIT');
    assert.equal(await remove(raced, b), 1);
    await settle();
    assert.equal(await balance(), 94);
  } finally {
    await a.end();
    await b.end();
  }
  console.log('PASS: deleting, starting and finishing at the same moment neither lose a run nor block each other');

  const scheduled = async () => {
    const id = await createSavedTest(client, user, { schedule: 'daily' });
    const row = (await client.query('SELECT claim_due_scheduled_test() AS r')).rows[0].r;
    assert.equal(row.id, id);
    return row;
  };
  assert.equal(await remove((await scheduled()).id), 1, 'A claim that has not started yet costs nothing');
  const active = await scheduled();
  await startScheduledTest(client, active);
  await assert.rejects(remove(active.id), isRunning);
  await client.query(`SELECT finish_scheduled_test_claim($1, $2, 'interrupted')`, [active.id, active._schedule_claim]);
  await assert.rejects(remove(active.id), isRunning, 'Held work may have been paid for');
  assert.equal((await client.query(`SELECT close_interrupted_scheduled_tests('0 seconds') AS n`)).rows[0].n, 1);
  assert.equal(await remove(active.id), 1);
  await settle();
  assert.equal(await balance(), 94);

  // Deleting a whole account is not held up by its running work.
  const last = await scheduled();
  await startScheduledTest(client, last);
  await queueSavedRun(client, user, last.id, { credits: 3 });
  assert.equal((await claim()).test_id, last.id);
  await queueSavedRun(client, user, last.id, { credits: 3 });
  await queueVisibilityRun(client, user, { probes: 2 });
  await assert.rejects(remove(last.id), isRunning);
  await client.query('DELETE FROM profiles WHERE id = $1', [user]);
  for (const table of ['tests', 'runs', 'scheduled_test_claims', 'credit_settlement_jobs', 'visibility_probes']) {
    assert.equal((await client.query(`SELECT count(*)::int AS n FROM ${table}`)).rows[0].n, 0, table);
  }
  console.log('PASS: active scheduled runs keep their test, and a whole account can be deleted at any time');
}
