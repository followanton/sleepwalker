// Cleaning up: old log rows, and the credits of actions that never finished.
import assert from 'node:assert/strict';
import {
  createSavedTest, createUser, creditBalance, queueContentRun, queueSavedRun, queueVisibilityRun, reserveOneOff,
  startScheduledTest,
} from './helpers.mjs';

export async function testMaintenance(admin) {
  const user = await createUser(admin);
  const ages = { api: [120, 95, 10], mcp: [91, 89, 0] };
  for (const days of ages.api) {
    await admin.query(`INSERT INTO api_audit_events (user_id, endpoint, method, success, created_at)
      VALUES ($1, '/v1/synthetic', 'GET', true, now() - make_interval(days => $2))`, [user, days]);
  }
  for (const days of ages.mcp) {
    await admin.query(`INSERT INTO mcp_audit_events (user_id, tool_name, success, created_at)
      VALUES ($1, 'synthetic_tool', true, now() - make_interval(days => $2))`, [user, days]);
  }
  const remaining = async () => (await admin.query(`SELECT
    (SELECT count(*)::int FROM api_audit_events WHERE user_id = $1) AS api,
    (SELECT count(*)::int FROM mcp_audit_events WHERE user_id = $1) AS mcp`, [user])).rows[0];
  const prune = async (...args) => (await admin.query(
    `SELECT prune_audit_events(${args.map((_, i) => `$${i + 1}`).join(', ')}) AS n`, args)).rows[0].n;

  assert.equal(await prune(), 3, 'The default keeps 90 days');
  assert.deepEqual(await remaining(), { api: 1, mcp: 2 });
  assert.equal(await prune(90), 0);
  assert.equal(await prune(1000000), 0, 'A very long retention is accepted');
  assert.equal(await prune(5), 2);
  assert.deepEqual(await remaining(), { api: 0, mcp: 1 });
  for (const days of [0, -1, null]) {
    await assert.rejects(prune(days), /p_keep_days must be at least 1/, `keep days ${days}`);
  }
  assert.deepEqual(await remaining(), { api: 0, mcp: 1 });

  // The other logs, and OAuth codes that can no longer be used.
  for (const days of [120, 10]) {
    await admin.query(`INSERT INTO security_events (user_id, event_type, severity, created_at)
      VALUES ($1, 'unsafe_url_rejected', 'critical', now() - make_interval(days => $2))`, [user, days]);
    for (const allowed of [true, false]) {
      await admin.query(`INSERT INTO action_decisions (user_id, action_name, actor_type, source, allowed, created_at)
        VALUES ($1, 'visibility.runs.create', 'api_key', 'api', $2, now() - make_interval(days => $3))`, [user, allowed, days]);
    }
  }
  for (const [name, minutes, consumed] of [['open', 5, false], ['used', 5, true], ['expired', -5, false]]) {
    await admin.query(`INSERT INTO mcp_oauth_authorization_codes
        (code_hash, user_id, name, redirect_uri, client_id, resource, code_challenge, expires_at, consumed_at)
      VALUES ($2, $1, $2, 'https://app.test/cb', 'app', 'https://mcp.test/mcp', 'x', now() + make_interval(mins => $3),
        CASE WHEN $4 THEN now() END)`, [user, name, minutes, consumed]);
  }
  assert.equal(await prune(90), 4);
  assert.deepEqual((await admin.query(`SELECT
    (SELECT count(*)::int FROM security_events WHERE user_id = $1) AS security,
    (SELECT count(*)::int FROM action_decisions WHERE user_id = $1 AND allowed) AS allowed,
    (SELECT count(*)::int FROM action_decisions WHERE user_id = $1 AND NOT allowed) AS refused,
    (SELECT array_agg(name) FROM mcp_oauth_authorization_codes WHERE user_id = $1) AS codes`, [user])).rows[0],
  { security: 1, allowed: 2, refused: 1, codes: ['open'] });
  console.log('PASS: prune_audit_events deletes only rows past retention and validates its input');
}

// An engine that stops while a saved test runs by hand, or during a page action, leaves only
// the reservation behind.
export async function testInterruptedActions(admin) {
  await admin.query('DELETE FROM profiles');
  const user = await createUser(admin, { credits: 100 });
  const release = async (...after) => (await admin.query(
    `SELECT release_interrupted_actions(${after.length ? '$1' : ''}) AS n`, after)).rows[0].n;
  const testId = await createSavedTest(admin, user);
  const scheduled = await createSavedTest(admin, user, { schedule: 'daily', url: 'https://example.test/daily' });
  const claim = (await admin.query('SELECT claim_due_scheduled_test() AS result')).rows[0].result;
  assert.equal(claim.id, scheduled);

  const lost = [await reserveOneOff(admin, user, 5), await reserveOneOff(admin, user, 7)];
  const finished = await reserveOneOff(admin, user, 11);
  await admin.query(`SELECT record_credit_settlement('one_off_action', $1, 'completed', 11)`, [finished]);
  // Each of these has its own way to an end.
  await queueSavedRun(admin, user, testId, { credits: 3 });
  await startScheduledTest(admin, claim, { credits: 3 });
  await queueContentRun(admin, user, { credits: 3 });
  await queueVisibilityRun(admin, user, { probes: 3 });
  assert.equal(await creditBalance(admin, user), 65);

  assert.equal(await release(), 0, 'Work that may still be going on is left alone');
  await admin.query(`UPDATE credit_ledger SET created_at = created_at - interval '7 hours' WHERE user_id = $1`, [user]);
  assert.equal(await release('8 hours'), 0);
  assert.equal(await release(), 2, 'Only the two actions that nothing else will end');
  assert.equal(await release(), 0);
  await admin.query('SELECT reconcile_credit_settlements(20)');
  assert.equal(await creditBalance(admin, user), 77, 'Their credits are back, exactly');
  assert.deepEqual((await admin.query(`SELECT status, metadata->>'release_reason' AS reason FROM usage_events
    WHERE action_decision_id = ANY($1)`, [lost])).rows, Array(2).fill({ status: 'released', reason: 'interrupted' }));
  assert.equal((await admin.query('SELECT count(*)::int AS n FROM credit_ledger WHERE user_id = $1 AND status = $2',
    [user, 'pending'])).rows[0].n, 4);

  // The engine may still settle such an action later. The outcome stays as it is.
  await assert.rejects(admin.query(`SELECT record_credit_settlement('one_off_action', $1, 'completed', 5)`, [lost[0]]),
    /already recorded with different amounts/);
  await admin.query('DELETE FROM profiles WHERE id = $1', [user]);
  console.log('PASS: the credits of actions that never finished go back, and nothing else does');
}
