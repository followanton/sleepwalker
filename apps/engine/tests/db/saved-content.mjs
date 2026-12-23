import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { createSavedTest, createUser } from './helpers.mjs';

export async function testSavedContent(admin, pg) {
  const user = await createUser(admin), testId = await createSavedTest(admin, user);
  const a = pg.getPgClient(), b = pg.getPgClient();
  await a.connect();
  try {
    await b.connect();
    const seed = async (metadata, created = new Date().toISOString()) => {
      const id = randomUUID();
      await admin.query(`INSERT INTO runs(id,test_id,user_id,status,url,ca_result,created_at)
        VALUES ($1,$2,$3,'running','https://example.test',$4,$5)`, [id,testId,user,metadata,created]);
      return id;
    };
    const meta = { source: 'api', action: 'content_intelligence.runs.create', analysis_depth: 'score' };
    // More than the old bounded candidate prefix, all legitimately live.
    for (let i = 0; i < 70; i++) {
      await seed({ mcp: { ...meta, worker_id: `live-${i}`, started_at: new Date().toISOString() } }, '2020-01-01');
    }
    const ready = await seed({ mcp: meta });
    const claim = async (client, worker) => (await client.query('SELECT claim_saved_content_run($1,900) AS r', [worker])).rows[0].r;
    const claims = await Promise.all([claim(a, 'one'), claim(b, 'two')]);
    assert.equal(claims.filter(Boolean).length, 1);
    const owner = claims.find(Boolean).ca_result.mcp.worker_id;
    assert.equal(claims.find(Boolean).id, ready, 'Live jobs cannot hide eligible work');
    const complete = (id, worker, score) => a.query("SELECT complete_owned_content_run('runs',$1,$2,$3) AS ok", [id, worker, {
      status: 'good', overall_score: score, overall_band: 'Good', ca_result: { scores: { overall_score: score }, mcp: { ...meta, worker_id: worker } },
    }]);
    assert.equal((await complete(ready, 'wrong-owner', 1)).rows[0].ok, false);
    await complete(ready, owner, 81);

    const malformed = await seed({ action_metadata: { ...meta, started_at: 'invalid timestamp' } }, '2021-01-01');
    assert.equal((await claim(a, 'legacy')).id, malformed, 'Legacy malformed metadata does not poison the queue');
    await complete(malformed, 'legacy', 33);
    assert.equal((await admin.query('SELECT status FROM tests WHERE id=$1', [testId])).rows[0].status, 'good');
    assert.equal((await admin.query('SELECT last_run FROM tests WHERE id=$1', [testId])).rows[0].last_run.toISOString(),
      (await admin.query('SELECT created_at FROM runs WHERE id=$1', [ready])).rows[0].created_at.toISOString(),
      'An older completion cannot roll the summary timestamp backward');
    await assert.rejects(a.query('SELECT claim_saved_content_run($1,NULL)', ['invalid']), /invalid saved CI claim/);
    // A newer queued request must keep the summary running when old work finishes.
    const older = await seed({ mcp: { ...meta, worker_id: 'older', started_at: new Date().toISOString() } });
    const newer = await seed({ mcp: meta }, new Date(Date.now() + 1000).toISOString());
    await complete(older, 'older', 90);
    assert.equal((await admin.query('SELECT status FROM tests WHERE id=$1', [testId])).rows[0].status, 'running');
    assert.equal((await claim(b, 'newer')).id, newer);
    await complete(newer, 'newer', 71);
    // A worker that stops loses its claim after the lease, and every claim is one attempt.
    const retried = await seed({ mcp: meta });
    const first = await claim(a, 'first');
    assert.deepEqual([first.id, first.ca_result.mcp.attempt_count], [retried, 1]);
    assert.equal(await claim(b, 'second'), null, 'A live claim is not taken over');
    await admin.query(`UPDATE runs SET ca_result = jsonb_set(ca_result, '{mcp,started_at}',
      to_jsonb(now() - interval '16 minutes')) WHERE id = $1`, [retried]);
    const second = await claim(b, 'second');
    assert.deepEqual([second.id, second.ca_result.mcp.attempt_count, second.ca_result.mcp.worker_id], [retried, 2, 'second']);
    assert.equal((await complete(retried, 'first', 10)).rows[0].ok, false, 'The first worker is too late');
    assert.equal((await complete(retried, 'second', 64)).rows[0].ok, true);
    console.log('PASS: full saved queue selection, competing claims, legacy metadata, attempts and ordered summaries');
  } finally { await a.end(); await b.end(); }
}
