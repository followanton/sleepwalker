import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { asRole, createUser } from './helpers.mjs';

export async function testScheduler(admin, pg) {
  const user = await createUser(admin), other = await createUser(admin);
  await admin.query("INSERT INTO credit_grants(user_id,source,credit_units,remaining_credit_units) VALUES ($1,'system',20,20)", [user]);
  const balance = async () => Number((await admin.query('SELECT sum(remaining_credit_units) AS n FROM credit_grants WHERE user_id=$1', [user])).rows[0].n);
  const seed = async () => {
    const id = randomUUID();
    await admin.query(`INSERT INTO tests(id,user_id,name,url,test_type,schedule,status)
      VALUES ($1,$2,'Scheduled test','https://example.test','content_intelligence','daily','idle')`, [id,user]);
    return id;
  };
  const a = pg.getPgClient(), b = pg.getPgClient();
  await a.connect();
  try {
    await b.connect();
    await a.query('SET ROLE service_role');
    await b.query('SET ROLE service_role');
    const claim = async client => (await client.query('SELECT claim_due_scheduled_test() AS result')).rows[0].result;
    const finish = async (row, reason = 'skipped') => a.query('SELECT finish_scheduled_test_claim($1,$2,$3)', [row.id,row._schedule_claim,reason]);
    const start = async (row, owner = user) => {
      const actionId = randomUUID();
      const action = { id: actionId, user_id: owner, source: 'scheduler', actor_type: 'scheduler', actor_id: row.id,
        action_name: 'content_intelligence.runs.create', allowed: true, estimated_credits: 3,
        resource_type: 'one_off_action', resource_id: actionId, requested_work: { test_id: row.id } };
      const usage = { id: randomUUID(), user_id: owner, action_decision_id: actionId, source: 'scheduler',
        actor_type: 'scheduler', action_name: action.action_name, resource_type: 'one_off_action', resource_id: actionId,
        credit_units: 3, event_type: 'reservation', status: 'reserved' };
      await a.query('SELECT start_scheduled_test_claim($1,$2,$3,$4)', [row.id,row._schedule_claim,action,usage]);
      return actionId;
    };

    const id = await seed();
    const competing = await Promise.all([claim(a), claim(b)]);
    assert.equal(competing.filter(Boolean).length, 1, 'Only one engine owns this occurrence');
    const owned = competing.find(Boolean);
    assert.equal(owned.id, id);
    await assert.rejects(start(owned, other), /owner or resource mismatch/);
    assert.equal(await balance(), 20);
    const actionId = await start(owned);
    assert.equal(await balance(), 17);
    await assert.rejects(admin.query('DELETE FROM tests WHERE id=$1', [id]), /active scheduled run/);
    await assert.rejects(start(owned), /claim is not available/);
    assert.equal(await balance(), 17, 'Retrying start cannot reserve twice');
    // Simulate an interrupted request after the reservation commit.
    await finish(owned, 'response_lost');
    assert.equal((await admin.query('SELECT state FROM scheduled_test_claims WHERE test_id=$1', [id])).rows[0].state, 'held');
    assert.equal(await claim(b), null, 'Uncertain paid work is never automatically reclaimed');

    const later = await seed();
    const next = await claim(b);
    assert.equal(next.id, later, 'A held occurrence does not block another test');
    await finish(next, 'insufficient_credits');
    const third = await seed();
    assert.equal((await claim(a)).id, third, 'A skipped test does not monopolize the next tick');

    const payload = { status: 'pass', url: 'https://example.test', explanation: 'Synthetic', overall_score: 83,
      overall_band: 'Good', ca_result: { scores: { overall_score: 83 },
        mcp: { billing: { action_decision_id: actionId, credits_enforced: true, status: 'pending' } } } };
    // The month argument is kept for compatibility and ignored.
    const complete = (client, month = '2026-09') => client.query('SELECT complete_scheduled_test_claim($1,$2,$3,$4,3) AS result',
      [id,owned._schedule_claim,payload,month]);
    // A known result arriving late can resolve its held claim. The run, its
    // settlement instruction and the test summary roll back if a later write fails.
    await admin.query(`CREATE FUNCTION fail_scheduler_claim_fixture() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN RAISE EXCEPTION 'synthetic claim storage failure'; END $$;
      CREATE TRIGGER fail_scheduler_claim_fixture BEFORE UPDATE ON scheduled_test_claims FOR EACH ROW EXECUTE FUNCTION fail_scheduler_claim_fixture()`);
    const statusBefore = (await admin.query('SELECT status FROM tests WHERE id=$1', [id])).rows[0].status;
    await assert.rejects(complete(a), /synthetic claim storage failure/);
    assert.equal((await admin.query('SELECT count(*) FROM runs WHERE id=$1', [owned._schedule_claim])).rows[0].count, '0');
    assert.equal((await admin.query('SELECT count(*) FROM credit_settlement_jobs WHERE resource_id=$1', [actionId])).rows[0].count, '0');
    assert.equal((await admin.query('SELECT state FROM scheduled_test_claims WHERE test_id=$1', [id])).rows[0].state, 'held');
    assert.equal((await admin.query('SELECT status FROM tests WHERE id=$1', [id])).rows[0].status, statusBefore);
    await admin.query('DROP TRIGGER fail_scheduler_claim_fixture ON scheduled_test_claims; DROP FUNCTION fail_scheduler_claim_fixture()');
    const completed = await Promise.all([complete(a, null), complete(b, 'not-a-month')]);
    assert.deepEqual(completed.map(r => r.rows[0].result.already_completed).sort(), [false,true]);
    assert.equal((await admin.query('SELECT count(*) FROM runs WHERE test_id=$1', [id])).rows[0].count, '1');
    assert.equal((await admin.query('SELECT status FROM tests WHERE id=$1', [id])).rows[0].status, 'pass');
    await a.query("SELECT apply_credit_settlement('one_off_action',$1)", [actionId]);
    assert.equal(await balance(), 17);
    await complete(a);
    assert.equal(await balance(), 17);
    await admin.query('DELETE FROM tests WHERE id=$1', [id]);
    assert.equal((await admin.query('SELECT count(*) FROM scheduled_test_claims WHERE test_id=$1', [id])).rows[0].count, '0');
    await admin.query('UPDATE tests SET schedule=NULL WHERE user_id=$1', [user]);

    const changedId = await seed();
    const changed = await claim(a);
    assert.equal(changed.id, changedId);
    await admin.query("UPDATE tests SET url='https://changed.example.test' WHERE id=$1", [changedId]);
    await assert.rejects(start(changed), /changed after claim/);
    assert.equal(await balance(), 17, 'Changed configuration cannot reserve');
    await finish(changed);
    await admin.query('UPDATE tests SET schedule=NULL WHERE user_id=$1', [user]);
    const abandonedId = await seed();
    const abandoned = await claim(a);
    await admin.query("UPDATE scheduled_test_claims SET claimed_at=now()-interval '11 minutes' WHERE test_id=$1", [abandonedId]);
    const replacement = await claim(b);
    assert.equal(replacement.id, abandoned.id);
    assert.notEqual(replacement._schedule_claim, abandoned._schedule_claim);
    await assert.rejects(start(abandoned), /claim is not available/);
    assert.equal(await balance(), 17, 'An abandoned unpaid claim can recover without buying work');
    await finish(replacement);
    await admin.query('UPDATE tests SET schedule=NULL WHERE user_id=$1', [user]);
    // Deleting the whole account remains possible, even with held work.
    const deletingId = await seed();
    const deleting = await claim(a);
    assert.equal(deleting.id, deletingId);
    await start(deleting);
    await finish(deleting, 'interrupted');
    await asRole(admin, 'supabase_auth_admin', () => admin.query('DELETE FROM auth.users WHERE id=$1', [user]));
    assert.equal((await admin.query('SELECT count(*) FROM scheduled_test_claims WHERE user_id=$1', [user])).rows[0].count, '0');
    assert.equal((await admin.query('SELECT count(*) FROM profiles WHERE id=$1', [user])).rows[0].count, '0');
    console.log('PASS: shared schedule claim, fair skips, held paid work, owned reservation, atomic result/settlement/summary, replay, account deletion');
  } finally {
    await a.end();
    await b.end();
  }
}
