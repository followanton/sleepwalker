import assert from 'node:assert/strict';
import { createSavedTest, createUser, creditBalance, startScheduledTest } from './helpers.mjs';

export async function testScheduler(admin, pg) {
  const user = await createUser(admin), other = await createUser(admin);
  await admin.query("INSERT INTO credit_grants(user_id,source,credit_units,remaining_credit_units) VALUES ($1,'admin',20,20)", [user]);
  const balance = async () => Number((await admin.query('SELECT sum(remaining_credit_units) AS n FROM credit_grants WHERE user_id=$1', [user])).rows[0].n);
  const seed = () => createSavedTest(admin, user, { schedule: 'daily' });
  const a = pg.getPgClient(), b = pg.getPgClient();
  await a.connect();
  try {
    await b.connect();
    const claim = async client => (await client.query('SELECT claim_due_scheduled_test() AS result')).rows[0].result;
    const finish = async (row, reason = 'skipped') => a.query('SELECT finish_scheduled_test_claim($1,$2,$3)', [row.id,row._schedule_claim,reason]);
    const start = (row, owner = user) => startScheduledTest(a, row, { userId: owner });

    const id = await seed();
    const competing = await Promise.all([claim(a), claim(b)]);
    assert.equal(competing.filter(Boolean).length, 1, 'Only one engine owns this occurrence');
    const owned = competing.find(Boolean);
    assert.equal(owned.id, id);
    await assert.rejects(start(owned, other), /owner or resource mismatch/);
    assert.equal(await balance(), 20);
    const actionId = await start(owned);
    assert.equal(await balance(), 17);
    await assert.rejects(admin.query('DELETE FROM tests WHERE id=$1', [id]), /This test is running/);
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
    await admin.query('DELETE FROM profiles WHERE id=$1', [user]);
    assert.equal((await admin.query('SELECT count(*) FROM scheduled_test_claims WHERE user_id=$1', [user])).rows[0].count, '0');
    assert.equal((await admin.query('SELECT count(*) FROM profiles WHERE id=$1', [user])).rows[0].count, '0');
    console.log('PASS: shared schedule claim, fair skips, held paid work, owned reservation, atomic result/settlement/summary, replay, account deletion');
  } finally {
    await a.end();
    await b.end();
  }
}

// An engine that stops in the middle of a scheduled run leaves its claim behind. After six
// hours the run is recorded as failed, its credits go back and the test is due again as usual.
export async function testInterruptedSchedules(client) {
  await client.query('DELETE FROM profiles');
  const user = await createUser(client, { credits: 20 });
  const claimNext = async () => (await client.query('SELECT claim_due_scheduled_test() AS result')).rows[0].result;
  const close = async (...after) => (await client.query(
    `SELECT close_interrupted_scheduled_tests(${after.length ? '$1' : ''}) AS n`, after)).rows[0].n;
  const begin = async (hours, { billed = true, state = 'executing' } = {}) => {
    const id = await createSavedTest(client, user, { schedule: 'daily', url: `https://example.test/${hours}` });
    const claim = await claimNext();
    assert.equal(claim.id, id);
    const actionId = state !== 'claimed' && billed ? await startScheduledTest(client, claim) : null;
    await client.query(`UPDATE scheduled_test_claims SET state = $2, claimed_at = date_trunc('second', now() - make_interval(hours => $3))
      WHERE test_id = $1`, [id, state, hours]);
    return { id, actionId, token: claim._schedule_claim };
  };
  const lost = await begin(7), held = await begin(8, { state: 'held' });
  const unbilled = await begin(9, { billed: false }), recent = await begin(5);
  assert.equal(await creditBalance(client, user), 11);

  assert.equal(await close(), 3, 'Only runs that started more than six hours ago are closed');
  assert.equal(await close(), 0);
  await client.query('SELECT reconcile_credit_settlements(20)');
  assert.equal(await creditBalance(client, user), 17, 'The credits of both billed runs are back, exactly');
  for (const { id, actionId, token } of [lost, held, unbilled]) {
    const { rows: [run] } = await client.query(`SELECT r.id, r.status, r.explanation, r.url = t.url AS same_url,
        r.created_at = c.claimed_at AS same_start, t.status AS test_status, t.last_run = c.claimed_at AS counted, c.state
      FROM runs r JOIN tests t ON t.id = r.test_id JOIN scheduled_test_claims c ON c.test_id = t.id WHERE t.id = $1`, [id]);
    assert.match(run.explanation, /was interrupted before it finished/);
    assert.deepEqual({ ...run, explanation: null }, { id: token, status: 'fail', explanation: null, same_url: true,
      same_start: true, test_status: 'fail', counted: true, state: 'completed' });
    if (actionId) {
      assert.deepEqual((await client.query(`SELECT l.status AS ledger, u.status AS usage FROM credit_ledger l
        JOIN usage_events u ON u.id = l.usage_event_id WHERE l.action_decision_id = $1`, [actionId])).rows,
      [{ ledger: 'released', usage: 'released' }]);
    }
  }
  assert.equal((await client.query('SELECT state FROM scheduled_test_claims WHERE test_id = $1', [recent.id])).rows[0].state, 'executing');

  // The first engine was only slow and delivers its result after all.
  const late = (await client.query(`SELECT complete_scheduled_test_claim($1, $2, $3, NULL, 3) AS result`,
    [lost.id, lost.token, { status: 'good', url: 'https://example.test/7' }])).rows[0].result;
  assert.deepEqual(late, { already_completed: true });
  await client.query('SELECT reconcile_credit_settlements(20)');
  assert.equal(await creditBalance(client, user), 17);
  assert.equal((await client.query('SELECT count(*)::int AS n FROM runs WHERE test_id = $1', [lost.id])).rows[0].n, 1);

  assert.equal(await claimNext(), null, 'An interrupted run is not repeated at once');
  await client.query(`UPDATE tests SET last_run = now() - interval '25 hours' WHERE id = $1`, [lost.id]);
  const next = await claimNext();
  assert.equal(next.id, lost.id, 'It runs again at its next turn');
  assert.notEqual(next._schedule_claim, lost.token);
  assert.equal(await close('30 minutes'), 1, 'The waiting time can be given');

  await client.query('DELETE FROM profiles');
  const many = await createUser(client);
  await client.query(`WITH added AS (INSERT INTO tests (user_id, name, url, test_type, schedule)
      SELECT $1, 'Test ' || n, 'https://example.test', 'ai_citations', 'daily' FROM generate_series(1, 25) n RETURNING *)
    INSERT INTO scheduled_test_claims (test_id, user_id, claim_token, state, test_snapshot, claimed_at)
    SELECT id, user_id, gen_random_uuid(), 'executing', to_jsonb(added), now() - interval '1 day' FROM added`, [many]);
  assert.deepEqual([await close(), await close(), await close()], [20, 5, 0], 'A long list is closed in steps');
  console.log('PASS: interrupted scheduled runs are recorded as failed once, with exact credits, and run again at their next turn');
}
