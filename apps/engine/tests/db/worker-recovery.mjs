import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { createUser } from './helpers.mjs';

export async function testWorkerRecovery(client, pg) {
  const user = await createUser(client), grant = randomUUID();
  await client.query(`INSERT INTO credit_grants(id,user_id,source,credit_units,remaining_credit_units)
    VALUES ($1,$2,'admin',100,100)`, [grant,user]);
  for (const target of [3, 0]) {
    const id = randomUUID(), actionId = randomUUID();
    const action = { id: actionId, user_id: user, allowed: true, estimated_credits: 3, reason: 'allowed',
      resource_type: 'content_run', resource_id: id, action_name: 'content_intelligence.runs.create',
      actor_type: 'api_key', actor_id: 'synthetic', source: 'api' };
    const run = { id, user_id: user, source: 'api', created_by_actor_type: 'api_key',
      url: 'https://example.test/', estimated_credits: 3, reserved_credits: 3, metadata: { credits_enforced: true } };
    const usage = { id: randomUUID(), user_id: user, action_decision_id: actionId,
      resource_type: 'content_run', resource_id: id, event_type: 'reservation', status: 'reserved',
      action_name: action.action_name, source: 'api', actor_type: 'api_key', credit_units: 3 };
    await client.query('SELECT create_content_run_queue($1,$2,$3)', [action,run,usage]);
    const second = pg.getPgClient();
    await second.connect();
    let owner;
    try {
      const results = await Promise.all([
        client.query(`SELECT claim_content_runs(1,'claim-a',60) AS claim`),
        second.query(`SELECT claim_content_runs(1,'claim-b',60) AS claim`),
      ]);
      assert.equal(results.reduce((n,r) => n + r.rows[0].claim.claimed_count, 0), 1);
      owner = results.find(r => r.rows[0].claim.claimed_count === 1).rows[0].claim.worker_id;
    } finally { await second.end(); }
    await client.query(`UPDATE content_runs SET lease_expires_at=now()-interval '1 second' WHERE id=$1`, [id]);
    const again = (await client.query(`SELECT claim_content_runs(1,'replacement',60) AS claim`)).rows[0].claim;
    assert.deepEqual([again.claimed_count, again.runs[0].id, again.runs[0].attempt_count], [1, id, 2], 'Every claim is one attempt');
    const payload = { status: 'completed', completed_at: new Date().toISOString(), ca_result: { scores: { overall_score: 72 } },
      overall_score: 72, metadata: { credits_enforced: true, billing_status: 'pending', settlement_target_credits: target } };
    const finish = (worker, body = payload) => client.query(`SELECT complete_owned_content_run('content_runs',$1,$2,$3) AS updated`, [id,worker,body]);
    assert.equal((await finish(owner)).rows[0].updated, false);
    await assert.rejects(finish('replacement', { ...payload, metadata: { credits_enforced: true } }), /null value/);
    assert.equal((await client.query('SELECT status FROM content_runs WHERE id=$1', [id])).rows[0].status, 'running');
    assert.equal((await finish('replacement')).rows[0].updated, true);
    let stored = (await client.query('SELECT * FROM content_runs WHERE id=$1', [id])).rows[0];
    assert.equal(Number(stored.settled_credits), 0);
    assert.equal(stored.metadata.billing_status, 'pending');
    await client.query('SELECT reconcile_credit_settlements(20)');
    stored = (await client.query('SELECT * FROM content_runs WHERE id=$1', [id])).rows[0];
    assert.equal(Number(stored.settled_credits), target);
    assert.equal(stored.metadata.billing_status, target ? 'settled' : 'released');
    assert.equal((await finish(owner, { ...payload, status: 'failed' })).rows[0].updated, false);
    stored = (await client.query('SELECT * FROM content_runs WHERE id=$1', [id])).rows[0];
    assert.equal(stored.ca_result.scores.overall_score, 72);
  }
  assert.equal(Number((await client.query('SELECT remaining_credit_units FROM credit_grants WHERE id=$1', [grant])).rows[0].remaining_credit_units), 97);

  const runId = randomUUID(), probes = [randomUUID(),randomUUID(),randomUUID()];
  await client.query(`INSERT INTO visibility_runs(id,user_id,source,created_by_actor_type,url,target_entity,status,
    requested_probe_count,running_probe_count,succeeded_probe_count,reserved_credits)
    VALUES ($1,$2,'api','api_key','https://example.test','Example','running',3,2,1,9)`, [runId,user]);
  for (let i = 0; i < 3; i++) {
    await client.query(`INSERT INTO visibility_probes(id,user_id,run_id,ordinal,prompt,platform,target_entity,target_url,
      status,worker_id,attempt_count,reserved_credits,settled_credits,lease_expires_at)
      VALUES ($1,$2,$3,$4,'Synthetic','gemini','Example','https://example.test',$5,'old',3,3,$6,$7)`,
    [probes[i],user,runId,i,i === 0 ? 'succeeded' : 'running',i === 0 ? 3 : 0,
      new Date(Date.now() + (i === 2 ? 60000 : -60000)).toISOString()]);
  }
  await client.query('UPDATE credit_grants SET remaining_credit_units=remaining_credit_units-9 WHERE id=$1', [grant]);
  await client.query(`INSERT INTO credit_ledger(user_id,run_id,action_name,entry_type,credit_units,status,metadata)
    VALUES ($1,$2,'visibility.runs.create','reservation',-9,'pending',$3)`, [user,runId,{grants:[{grant_id:grant,credit_units:9}]}]);
  await client.query(`INSERT INTO usage_events(user_id,run_id,source,actor_type,action_name,event_type,credit_units,status)
    VALUES ($1,$2,'api','api_key','visibility.runs.create','reservation',9,'reserved')`, [user,runId]);
  const expire = async () => (await client.query(`SELECT expire_exhausted_visibility_probes(20,3,'gemini') AS result`)).rows[0].result;
  assert.equal((await expire()).expired_count, 1, 'Live claims are not expired');
  assert.equal((await client.query('SELECT status FROM visibility_probes WHERE id=$1', [probes[2]])).rows[0].status, 'running');
  await client.query(`UPDATE visibility_probes SET lease_expires_at=now()-interval '1 second' WHERE id=$1`, [probes[2]]);
  assert.deepEqual((await expire()).terminal_run_ids, [runId]);
  const final = (await client.query('SELECT * FROM visibility_runs WHERE id=$1', [runId])).rows[0];
  assert.equal(final.status, 'partially_completed');
  assert.equal(final.succeeded_probe_count, 1);
  assert.equal(final.errored_probe_count, 2);
  assert.equal(Number(final.settled_credits), 3);
  assert.equal((await expire()).expired_count, 0);
  assert.equal(Number((await client.query('SELECT remaining_credit_units FROM credit_grants WHERE id=$1', [grant])).rows[0].remaining_credit_units), 94);
  console.log('PASS: competing claims, stale completion, atomic rollback, CI settlement/release, exhausted Visibility attempts, conserved refunds');
}
