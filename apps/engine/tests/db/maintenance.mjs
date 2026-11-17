// Audit retention: prune_audit_events is the only way to delete audit rows.
import assert from 'node:assert/strict';
import { asRole, asUser, createUser } from './helpers.mjs';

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
  const prune = (...args) => asRole(admin, 'service_role', async () => (await admin.query(
    `SELECT prune_audit_events(${args.map((_, i) => `$${i + 1}`).join(', ')}) AS n`, args)).rows[0].n);

  await asRole(admin, 'service_role', async () => {
    await assert.rejects(admin.query('DELETE FROM api_audit_events WHERE user_id = $1', [user]), /permission denied/);
    await assert.rejects(admin.query('DELETE FROM mcp_audit_events WHERE user_id = $1', [user]), /permission denied/);
  });
  assert.equal(await prune(), 3, 'The default keeps 90 days');
  assert.deepEqual(await remaining(), { api: 1, mcp: 2 });
  assert.equal(await prune(90), 0);
  assert.equal(await prune(1000000), 0, 'A very long retention is accepted');
  assert.equal(await prune(5), 2);
  assert.deepEqual(await remaining(), { api: 0, mcp: 1 });
  for (const days of [0, -1, null]) {
    await assert.rejects(prune(days), /p_keep_days must be at least 1/, `keep days ${days}`);
  }
  for (const role of ['anon', 'authenticated']) {
    await asRole(admin, role, () => assert.rejects(admin.query('SELECT prune_audit_events(1)'), /permission denied/));
  }
  await asUser(admin, user, () => assert.rejects(admin.query('SELECT prune_audit_events(1)'), /permission denied/));
  assert.deepEqual(await remaining(), { api: 0, mcp: 1 });
  console.log('PASS: prune_audit_events deletes only rows past retention, validates input and is service-role only');
}
