import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { createSavedTest, createUser, reserveOneOff } from './helpers.mjs';

export async function testCreditRecovery(client, pg) {
  const user = await createUser(client), other = await createUser(client), grant = randomUUID();
  await client.query(`INSERT INTO credit_grants(id,user_id,source,credit_units,remaining_credit_units)
    VALUES ($1,$2,'admin',100,100)`, [grant, user]);
  const balance = async () => Number((await client.query('SELECT remaining_credit_units FROM credit_grants WHERE id=$1', [grant])).rows[0].remaining_credit_units);
  const reserve = (amount = 9) => reserveOneOff(client, user, amount);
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
  console.log('PASS: settlement concurrency, immutable outcomes, rollback/retry, atomic completion, stale-worker and cross-account rejection');
}
