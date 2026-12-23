// The four functions that hand out waiting work. Accounts take turns, so that one long
// queue does not keep the others waiting; suspended accounts wait; and two workers never
// get the same job.
import assert from 'node:assert/strict';
import { createSavedTest, createUser, queueContentRun, queueSavedRun, queueVisibilityRun } from './helpers.mjs';

const call = async (client, statement, parameters) => (await client.query(`SELECT ${statement} AS r`, parameters)).rows[0].r;
const repeat = async (count, step) => {
  const results = [];
  for (let n = 0; n < count; n++) results.push(await step(n));
  return results;
};

// add() queues jobs and returns their ids, oldest first. claim() returns what a worker got.
const QUEUES = [{
  name: 'claim_visibility_probes', batches: true,
  add: async (client, user, count) => {
    const run = await queueVisibilityRun(client, user, { probes: count });
    return (await client.query('SELECT id FROM visibility_probes WHERE run_id = $1 ORDER BY ordinal', [run])).rows.map(row => row.id);
  },
  claim: async (client, limit) => (await call(client, `claim_visibility_probes($1, 'gemini', 'worker', 60, 3)`, [limit])).probes,
}, {
  name: 'claim_content_runs', batches: true,
  add: (client, user, count) => repeat(count, () => queueContentRun(client, user)),
  claim: async (client, limit) => (await call(client, `claim_content_runs($1, 'worker', 60)`, [limit])).runs,
}, {
  name: 'claim_saved_content_run', batches: false,
  add: async (client, user, count) => {
    const test = await createSavedTest(client, user), start = Date.now() - count;
    return repeat(count, async n => (await queueSavedRun(client, user, test, { createdAt: new Date(start + n) })).id);
  },
  claim: async client => [await call(client, `claim_saved_content_run('worker', 900)`)].filter(Boolean),
}, {
  name: 'claim_due_scheduled_test', batches: false,
  add: (client, user, count) => repeat(count, () => createSavedTest(client, user, { schedule: 'daily' })),
  claim: async client => [await call(client, 'claim_due_scheduled_test()')].filter(Boolean),
}];

export async function testQueues(client, pg) {
  const workers = await repeat(4, async () => {
    const worker = pg.getPgClient();
    await worker.connect();
    // Workers must not wait for each other.
    await worker.query(`SET lock_timeout = '3s'`);
    return worker;
  });
  try {
    for (const queue of QUEUES) {
      const accounts = async count => {
        await client.query('DELETE FROM profiles');
        return repeat(count, () => createUser(client, { credits: 1000 }));
      };
      const ids = jobs => jobs.map(job => job.id);

      // One account queues thirty jobs before another one queues its only job.
      let [busy, quiet] = await accounts(2);
      const long = await queue.add(client, busy, 30), [only] = await queue.add(client, quiet, 1);
      if (queue.batches) {
        assert.deepEqual(ids(await queue.claim(client, 5)).sort(), [...long.slice(0, 4), only].sort(),
          `${queue.name}: the first batch has the only job of one account and the oldest of the other`);
        assert.deepEqual(ids(await queue.claim(client, 5)), long.slice(4, 9), `${queue.name}: oldest first within an account`);
        const three = await accounts(3);
        for (const user of three) await queue.add(client, user, 10);
        const shares = await repeat(2, async () => (await queue.claim(client, 6)).map(job => job.user_id));
        for (const share of shares) {
          assert.deepEqual(three.map(user => share.filter(id => id === user).length), [2, 2, 2], `${queue.name}: equal shares`);
        }
      } else {
        // One job at a time, from a random account: the chance to be last is one in 2^30.
        const order = [];
        while (!order.includes(only)) order.push(...ids(await queue.claim(client)));
        assert.ok(order.length < 31, `${queue.name}: the only job of one account does not wait for all others`);
        assert.deepEqual(order.slice(0, -1), long.slice(0, order.length - 1), `${queue.name}: oldest first within an account`);
      }

      // Work of a suspended account waits, also when it was there first.
      const [suspended, active] = await accounts(2);
      const held = await queue.add(client, suspended, 2), free = await queue.add(client, active, 2);
      await client.query('UPDATE profiles SET suspended_at = now() WHERE id = $1', [suspended]);
      const got = (await repeat(4, () => queue.claim(client, 1))).flat();
      assert.deepEqual(ids(got), free, `${queue.name}: suspended accounts are skipped`);
      await client.query('UPDATE profiles SET suspended_at = NULL WHERE id = $1', [suspended]);
      assert.deepEqual(ids((await repeat(4, () => queue.claim(client, 1))).flat()), held, `${queue.name}: and served afterwards`);

      // A job that one worker is just taking is not offered to the next one.
      const [user] = await accounts(1);
      const pair = [...await queue.add(client, user, 1), ...await queue.add(client, user, 1)];
      const [a, b] = workers;
      await a.query('BEGIN');
      const [first] = ids(await queue.claim(a, 1));
      assert.deepEqual(ids(await queue.claim(b, 1)), pair.filter(id => id !== first), `${queue.name}: no waiting for a taken job`);
      assert.deepEqual(await queue.claim(b, 1), []);
      await a.query('ROLLBACK');
      assert.deepEqual(ids(await queue.claim(b, 1)), [first], `${queue.name}: a claim that failed is offered again`);

      // Four workers empty a queue together.
      const jobs = (await repeat(3, async n => queue.add(client, (await createUser(client, { credits: 1000 })), 20 + n))).flat();
      const drain = async worker => {
        const taken = [];
        for (let misses = 0; misses < 3;) {
          const batch = ids(await queue.claim(worker, 3));
          misses = batch.length ? 0 : misses + 1;
          taken.push(...batch);
        }
        return taken;
      };
      const taken = await Promise.all(workers.map(drain));
      assert.ok(taken.filter(list => list.length).length > 1, `${queue.name}: several workers got work`);
      const all = [...taken.flat(), ...await drain(client)];
      assert.equal(new Set(all).size, all.length, `${queue.name}: no job is handed out twice`);
      assert.deepEqual(all.sort(), jobs.sort(), `${queue.name}: no job is left out`);
    }

    // A probe is not tried for ever.
    await client.query('DELETE FROM profiles');
    const [probe] = await QUEUES[0].add(client, await createUser(client, { credits: 5 }), 1);
    for (const attempt of [1, 2, 3]) {
      const [job] = await QUEUES[0].claim(client, 1);
      assert.deepEqual([job.id, job.attempt_count], [probe, attempt]);
      await client.query(`UPDATE visibility_probes SET lease_expires_at = now() - interval '1 second'`);
    }
    assert.deepEqual(await QUEUES[0].claim(client, 1), [], 'Three attempts are the limit');
    await client.query('DELETE FROM profiles');
  } finally {
    for (const worker of workers) await worker.end();
  }
  console.log('PASS: accounts take turns in all four queues, suspended accounts wait, and no job is handed out twice');
}
