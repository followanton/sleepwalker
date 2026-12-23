import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { createUser, creditBalance, queueVisibilityRun } from './helpers.mjs';

export async function testVisibilityLifecycle(admin, pg) {
  const user = await createUser(admin), other = await createUser(admin);
  const runId = randomUUID(), probeId = randomUUID(), decisionId = randomUUID();
  await admin.query(`INSERT INTO credit_grants(user_id,source,credit_units,remaining_credit_units) VALUES ($1,'admin',5,5)`, [user]);
  const balance = async () => Number((await admin.query('SELECT remaining_credit_units FROM credit_grants WHERE user_id=$1', [user])).rows[0].remaining_credit_units);
  const action = { id: decisionId, user_id: user, action_name: 'visibility.runs.create',
    actor_type: 'api_key', source: 'api', allowed: true, estimated_credits: 3, resource_type: 'visibility_run', resource_id: runId };
  const run = { id: runId, user_id: user, source: 'api', created_by_actor_type: 'api_key',
    url: 'https://example.test', target_entity: 'Example', requested_probe_count: 1, queued_probe_count: 1,
    estimated_credits: 3, reserved_credits: 3 };
  const probe = { id: probeId, run_id: runId, user_id: user, ordinal: 0, prompt: 'Synthetic',
    platform: 'gemini', target_entity: 'Example', target_url: run.url, reserved_credits: 3 };
  const usage = { id: randomUUID(), user_id: user, run_id: runId, action_decision_id: decisionId,
    source: 'api', actor_type: 'api_key', action_name: action.action_name, event_type: 'reservation', credit_units: 3, status: 'reserved' };
  const a = pg.getPgClient(), b = pg.getPgClient();
  await a.connect();
  try {
    await b.connect();
    await assert.rejects(a.query('SELECT create_visibility_run_queue($1,$2,$3,$4)',
      [action,run,JSON.stringify([{ ...probe, user_id: other }]),usage]), /mismatched user_id/);
    assert.equal(await balance(), 5);
    assert.equal((await admin.query('SELECT count(*) FROM visibility_runs WHERE id=$1', [runId])).rows[0].count, '0');
    await a.query('SELECT create_visibility_run_queue($1,$2,$3,$4)', [action,run,JSON.stringify([probe]),usage]);
    assert.equal(await balance(), 2);
    const claims = await Promise.all([
      a.query(`SELECT claim_visibility_probes(1,'gemini','visibility-a',60,3) AS claim`),
      b.query(`SELECT claim_visibility_probes(1,'gemini','visibility-b',60,3) AS claim`),
    ]);
    assert.equal(claims.reduce((count,result) => count + result.rows[0].claim.claimed_count, 0), 1);
    const owner = claims.find(result => result.rows[0].claim.claimed_count === 1).rows[0].claim.worker_id;
    const finish = worker => a.query(`SELECT complete_visibility_probe($1,$2,'succeeded',$3,2) AS result`,
      [probeId,worker,{ response_text: 'Synthetic provider response', mentioned: true }]);
    await assert.rejects(finish('stale-worker'), /owned by another worker/);
    await finish(owner);
    assert.equal((await finish(owner)).rows[0].result.already_completed, true);
    const stored = (await admin.query('SELECT * FROM visibility_runs WHERE id=$1', [runId])).rows[0];
    assert.equal(stored.status, 'completed');
    assert.equal(stored.succeeded_probe_count, 1);
    assert.equal(Number(stored.settled_credits), 2);
    assert.equal(await balance(), 3, 'Reserve three, charge two, refund one exactly once');
    assert.equal((await admin.query('SELECT count(*) FROM visibility_probe_results WHERE probe_id=$1', [probeId])).rows[0].count, '1');
    assert.equal((await admin.query('SELECT status FROM usage_events WHERE run_id=$1', [runId])).rows[0].status, 'settled');
  } finally {
    await a.end();
    await b.end();
  }
  console.log('PASS: Visibility queue -> exclusive claim -> owned completion -> persisted result and exact settlement');
}

export async function testVisibilityCancellation(admin, pg) {
  for (const mode of ['queued', 'expired', 'live']) {
    const user = await createUser(admin), other = await createUser(admin), id = randomUUID(), actionId = randomUUID();
    const grants = [randomUUID(), randomUUID()];
    for (const [index, amount] of [1, 5].entries()) {
      await admin.query(`INSERT INTO credit_grants(id,user_id,source,credit_units,remaining_credit_units)
        VALUES ($1,$2,'admin',$3,$3)`, [grants[index],user,amount]);
    }
    const balances = async () => (await admin.query(`SELECT id,credit_units,remaining_credit_units
      FROM credit_grants WHERE user_id=$1 ORDER BY id`, [user])).rows;
    const total = async () => (await balances()).reduce((sum,row) => sum + Number(row.remaining_credit_units), 0);
    const original = await balances();
    const action = { id: actionId, user_id: user, action_name: 'visibility.runs.create', actor_type: 'api_key',
      source: 'api', allowed: true, estimated_credits: 6, resource_type: 'visibility_run', resource_id: id };
    const run = { id, user_id: user, source: 'api', created_by_actor_type: 'api_key', url: 'https://example.test',
      target_entity: 'Example', requested_probe_count: 2, queued_probe_count: 2, estimated_credits: 6, reserved_credits: 6 };
    const probes = [0, 1].map(ordinal => ({ id: randomUUID(), run_id: id, user_id: user, ordinal,
      prompt: 'Synthetic', platform: 'gemini', target_entity: 'Example', target_url: run.url, reserved_credits: 3 }));
    const usage = { id: randomUUID(), user_id: user, run_id: id, action_decision_id: actionId,
      source: 'api', actor_type: 'api_key', action_name: action.action_name,
      event_type: 'reservation', credit_units: 6, status: 'reserved' };
    const a = pg.getPgClient(), b = pg.getPgClient();
    await a.connect();
    try {
      await b.connect();
      await a.query('SELECT create_visibility_run_queue($1,$2,$3,$4)', [action,run,JSON.stringify(probes),usage]);
      assert.equal(await total(), 0, 'Reservation draws from both grants');
      const cancel = async (connection, owner = user) => (await connection.query(
        'SELECT cancel_visibility_run($1,$2) AS result', [id,owner])).rows[0].result;
      assert.deepEqual(await cancel(a, other), { not_found: true });
      assert.equal(await total(), 0);
      assert.equal((await admin.query("SELECT count(*) FROM visibility_probes WHERE run_id=$1 AND status='queued'", [id])).rows[0].count, '2');
      if (mode !== 'queued') {
        const claim = (await a.query("SELECT claim_visibility_probes(1,'gemini','cancel-worker',60,3) AS result")).rows[0].result;
        assert.equal(claim.claimed_count, 1);
        if (mode === 'expired') await admin.query("UPDATE visibility_probes SET lease_expires_at=now()-interval '1 second' WHERE run_id=$1 AND status='running'", [id]);
      }
      await Promise.all([cancel(a), cancel(b)]);
      if (mode === 'live') {
        assert.equal(await total(), 0, 'A live probe holds billing pending');
        const live = (await admin.query("SELECT id,worker_id FROM visibility_probes WHERE run_id=$1 AND status='running'", [id])).rows;
        assert.equal(live.length, 1);
        assert.equal((await cancel(a)).billing_pending, true);
        await a.query("SELECT complete_visibility_probe($1,$2,'succeeded',$3,2)",
          [live[0].id,live[0].worker_id,{ response_text: 'Synthetic result' }]);
        assert.equal(await total(), 4, 'Only the completed work is charged');
      } else {
        assert.deepEqual(await balances(), original, 'All reserved credits return to the same grants');
      }
      const settled = await balances();
      const terminal = (await admin.query('SELECT status,settled_credits FROM visibility_runs WHERE id=$1', [id])).rows[0];
      assert.equal(terminal.status, mode === 'live' ? 'partially_completed' : 'cancelled');
      assert.equal(Number(terminal.settled_credits), mode === 'live' ? 2 : 0);
      assert.equal((await cancel(a)).already_terminal, true);
      assert.deepEqual(await balances(), settled, 'Repeated cancellation cannot refund twice');
      const ledger = (await admin.query('SELECT status,metadata FROM credit_ledger WHERE run_id=$1', [id])).rows;
      assert.equal(ledger.length, 1);
      assert.equal(ledger[0].status, mode === 'live' ? 'settled' : 'released');
      assert.equal(Number(ledger[0].metadata.settled_credits), mode === 'live' ? 2 : 0);
      assert.equal(Number(ledger[0].metadata.released_credits), mode === 'live' ? 4 : 6);
      assert.equal((await admin.query('SELECT status FROM usage_events WHERE run_id=$1', [id])).rows[0].status, ledger[0].status);
    } finally {
      await a.end();
      await b.end();
    }
  }
  console.log('PASS: cross-owner and concurrent cancellation, live/expired claims, multi-grant refunds and replay');
}

// Several workers claim and finish probes of the same runs at the same moment. The row of
// a run is locked before its probes are counted, and rows of several runs in one order.
export async function testVisibilityConcurrency(admin, pg) {
  await admin.query('DELETE FROM profiles');
  const user = await createUser(admin, { credits: 100 });
  const a = pg.getPgClient(), b = pg.getPgClient();
  const claim = async (connection, limit) => (await connection.query(
    `SELECT claim_visibility_probes($1, 'gemini', 'worker', 60, 3) AS r`, [limit])).rows[0].r.probes;
  const finish = (connection, probe) => connection.query(
    `SELECT complete_visibility_probe($1, 'worker', 'succeeded', '{"response_text": "Synthetic"}', 1) AS r`, [probe.id]);
  const counts = async id => (await admin.query(`SELECT status, queued_probe_count AS queued, running_probe_count AS running,
    succeeded_probe_count AS succeeded, settled_credits::int AS settled FROM visibility_runs WHERE id = $1`, [id])).rows[0];
  const pause = () => new Promise(resolve => setTimeout(resolve, 200));
  await a.connect();
  try {
    await b.connect();
    // Waiting ends here, so that a wrong order shows as an error and not as a hang.
    for (const connection of [a, b]) await connection.query(`SET statement_timeout = '5s'`);

    // The second claim waits for the first one and counts what it did.
    const run = await queueVisibilityRun(admin, user, { probes: 3 });
    await a.query('BEGIN');
    const [first] = await claim(a, 1);
    const waiting = claim(b, 1);
    await pause();
    await a.query('COMMIT');
    const [second] = await waiting;
    assert.notEqual(second.id, first.id);
    assert.deepEqual(await counts(run), { status: 'running', queued: 1, running: 2, succeeded: 0, settled: 0 });

    // Two results of one run arrive together. The pause sits between storing a result and
    // counting the run.
    await admin.query(`CREATE FUNCTION zz_pause() RETURNS trigger LANGUAGE plpgsql AS
        $$ BEGIN PERFORM pg_sleep(0.3); RETURN NULL; END $$;
      CREATE TRIGGER zz_pause AFTER INSERT ON visibility_probe_results FOR EACH ROW EXECUTE FUNCTION zz_pause()`);
    try {
      const results = await Promise.all([finish(a, first), finish(b, second)]);
      assert.deepEqual(results.map(result => result.rows[0].r.remaining_probe_count).sort(), [1, 2]);
      const [third] = await claim(a, 1);
      await finish(a, third);
    } finally {
      await admin.query('DROP TRIGGER zz_pause ON visibility_probe_results; DROP FUNCTION zz_pause()');
    }
    assert.deepEqual(await counts(run), { status: 'completed', queued: 0, running: 0, succeeded: 3, settled: 3 });
    assert.equal(await creditBalance(admin, user), 97);

    // One claim over two runs takes the row with the lower id first.
    for (const blocked of [0, 1]) {
      await admin.query('DELETE FROM visibility_runs');
      const runs = [await queueVisibilityRun(admin, user, { probes: 1 }), await queueVisibilityRun(admin, user, { probes: 1 })].sort();
      const lock = id => `SELECT 1 FROM visibility_runs WHERE id = '${id}' FOR UPDATE NOWAIT`;
      await a.query('BEGIN');
      await a.query(lock(runs[blocked]));
      const both = claim(b, 2);
      await pause();
      if (blocked === 1) await assert.rejects(admin.query(lock(runs[0])), { code: '55P03' }, 'The lower id is held already');
      else assert.equal((await admin.query(lock(runs[1]))).rowCount, 1, 'The higher id is not held yet');
      await a.query('COMMIT');
      assert.equal((await both).length, 2);
      for (const id of runs) assert.deepEqual(await counts(id), { status: 'running', queued: 0, running: 1, succeeded: 0, settled: 0 });
    }
  } finally {
    await a.end();
    await b.end();
  }
  console.log('PASS: probes of one run are claimed and finished at the same moment without a deadlock or a wrong count');
}
