import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { createSavedTest } from './helpers.mjs';

export async function testCreditRecovery(client, pg, user, other) {
  const grant = randomUUID();
  await client.query(`INSERT INTO credit_grants(id,user_id,source,credit_units,remaining_credit_units)
    VALUES ($1,$2,'system',100,100)`, [grant, user]);
  const balance = async () => Number((await client.query('SELECT remaining_credit_units FROM credit_grants WHERE id=$1', [grant])).rows[0].remaining_credit_units);
  const reserve = async (amount = 9) => {
    const id = randomUUID();
    const action = { id, user_id: user, allowed: true, estimated_credits: amount,
      action_name: 'test.synthetic', actor_type: 'api_key', actor_id: 'synthetic', source: 'api',
      resource_type: 'one_off_action', resource_id: id };
    const usage = { id: randomUUID(), user_id: user, action_decision_id: id,
      resource_type: 'one_off_action', resource_id: id, event_type: 'reservation', status: 'reserved',
      credit_units: amount, action_name: action.action_name, source: 'api', actor_type: 'api_key' };
    await client.query('SELECT reserve_one_off_action_credits($1,$2)', [action, usage]);
    return id;
  };
  const record = (id, amount) => client.query(`SELECT record_credit_settlement('one_off_action',$1,$2,$3)`,
    [id, amount > 0 ? 'completed' : 'released', amount]);
  const apply = (connection, id) => connection.query(`SELECT apply_credit_settlement('one_off_action',$1) AS result`, [id]);
  const id = await reserve();
  assert.equal(await balance(), 91);
  await record(id, 3);
  const second = pg.getPgClient();
  await second.connect();
  try {
    const results = await Promise.all([apply(client, id), apply(second, id)]);
    assert.equal(results[0].rows[0].result.settled_credits, 3);
    assert.deepEqual(results[0].rows, results[1].rows);
  } finally { await second.end(); }
  assert.equal(await balance(), 97, 'Concurrent retries refund six credits exactly once');
  await assert.rejects(record(id, 0), /different amounts/);
  await apply(client, id);
  assert.equal(await balance(), 97);

  const failed = await reserve();
  await record(failed, 3);
  await client.query(`CREATE FUNCTION test_credit_fault() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN IF current_setting('sw.inject_fault',true) = 'on' THEN RAISE EXCEPTION 'synthetic outage'; END IF;
    RETURN NEW; END $$;
    CREATE TRIGGER test_credit_fault BEFORE UPDATE ON credit_grants FOR EACH ROW EXECUTE FUNCTION test_credit_fault();
    SET sw.inject_fault = 'on';`);
  await assert.rejects(apply(client, failed), /synthetic outage/);
  assert.equal(await balance(), 88, 'Failed settlement rolls back the refund');
  const retry = (await client.query('SELECT reconcile_credit_settlements(20) AS result')).rows[0].result;
  assert.equal(retry.pending_count, 1);
  await client.query(`SET sw.inject_fault = 'off'`);
  await client.query('UPDATE credit_settlement_jobs SET next_attempt_at=now() WHERE resource_id=$1', [failed]);
  assert.equal((await client.query('SELECT reconcile_credit_settlements(20) AS result')).rows[0].result.completed_count, 1);
  assert.equal(await balance(), 94);
  await apply(client, failed);
  assert.equal(await balance(), 94);
  await client.query('DROP TRIGGER test_credit_fault ON credit_grants; DROP FUNCTION test_credit_fault(); RESET sw.inject_fault;');

  const action = await reserve(3), run = randomUUID(), savedTest = await createSavedTest(client, user);
  const metadata = { mcp: { worker_id: 'new-claim', billing: { credits_enforced: true,
    action_decision_id: action, estimated_credits: 3, status: 'reserved' } } };
  await client.query(`INSERT INTO runs(id,test_id,user_id,status,url,ca_result)
    VALUES ($1,$2,$3,'running','https://example.test',$4)`, [run,savedTest,user,metadata]);
  const payload = { status: 'good', ca_result: { mcp: { ...metadata.mcp,
    billing: { ...metadata.mcp.billing, status: 'pending', settlement_target_credits: 3 } } } };
  const finish = (worker, body = payload) => client.query(`SELECT complete_owned_content_run('runs',$1,$2,$3) AS updated`, [run,worker,body]);
  assert.equal((await finish('old-claim')).rows[0].updated, false);
  assert.equal((await client.query('SELECT count(*) FROM credit_settlement_jobs WHERE resource_id=$1', [action])).rows[0].count, '0');
  await client.query('UPDATE action_decisions SET user_id=$1 WHERE id=$2', [other, action]);
  await assert.rejects(finish('new-claim'), /does not belong/);
  assert.equal((await client.query('SELECT status FROM runs WHERE id=$1', [run])).rows[0].status, 'running', 'Ownership failure rolls back result');
  await client.query('UPDATE action_decisions SET user_id=$1 WHERE id=$2', [user, action]);
  assert.equal((await finish('new-claim')).rows[0].updated, true);
  assert.equal((await finish('old-claim', { ...payload, status: 'fail' })).rows[0].updated, false);
  assert.equal((await client.query('SELECT count(*) FROM credit_settlement_jobs WHERE resource_id=$1', [action])).rows[0].count, '1');
  await client.query('SELECT reconcile_credit_settlements(20)');
  assert.equal((await client.query(`SELECT ca_result #>> '{mcp,billing,status}' AS status FROM runs WHERE id=$1`, [run])).rows[0].status, 'settled');

  for (const role of ['anon', 'authenticated']) {
    await client.query(`SET ROLE ${role}`);
    for (const statement of [
      `SELECT * FROM credit_settlement_jobs`,
      `SELECT record_credit_settlement('one_off_action','${id}','released',0)`,
      `SELECT apply_credit_settlement('one_off_action','${id}')`,
      `SELECT reconcile_credit_settlements(20)`,
      `SELECT complete_owned_content_run('runs','${run}','new-claim','{}')`,
      `SELECT expire_exhausted_visibility_probes(20,3,NULL)`,
    ]) await assert.rejects(client.query(statement), /permission denied/);
    await client.query('RESET ROLE');
  }
  const security = (await client.query(`SELECT bool_and(NOT p.prosecdef) AS invoker_only,
      bool_and(has_function_privilege('service_role',p.oid,'EXECUTE')) AS service_access
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='public' AND p.proname IN ('get_usage_credit_summary','record_credit_settlement',
      'apply_credit_settlement','reconcile_credit_settlements','complete_owned_content_run','expire_exhausted_visibility_probes')`)).rows[0];
  assert.deepEqual(security, { invoker_only: true, service_access: true });
  assert.equal((await client.query(`SELECT relrowsecurity FROM pg_class WHERE oid='public.credit_settlement_jobs'::regclass`)).rows[0].relrowsecurity, true);
  console.log('PASS: settlement concurrency, immutable outcomes, rollback/retry, atomic completion, stale-worker and cross-account rejection');
}
