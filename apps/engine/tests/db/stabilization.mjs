// Disposable PostgreSQL 17 integration tests for supabase/migrations. Never accepts a
// database URL: the cluster gets a fresh temporary directory, random password and
// loopback port, and stops on success or failure.
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { mkdtemp } from 'node:fs/promises';
import net from 'node:net';
import { tmpdir } from 'node:os';
import path from 'node:path';
import EmbeddedPostgres from 'embedded-postgres';
import { buildDatabase, createSavedTest, createUser } from './helpers.mjs';
import { testSchema } from './schema.mjs';
import { testCreditRecovery } from './credit-recovery.mjs';
import { testWorkerRecovery } from './worker-recovery.mjs';
import { testBilling } from './billing.mjs';
import { testAccounts } from './accounts.mjs';
import { testSavedTestInputs } from './saved-test-inputs.mjs';
import { testMaintenance } from './maintenance.mjs';
import { testPermissions } from './permissions.mjs';
import { testVisibilityLifecycle, testVisibilityCancellation } from './visibility-lifecycle.mjs';
import { testScheduler } from './scheduler.mjs';
import { testSavedContent } from './saved-content.mjs';
import { testBackendLifecycle } from './backend-lifecycle.mjs';

const directory = await mkdtemp(path.join(tmpdir(), 'sleepwalker-db-test-'));
const listener = net.createServer();
await new Promise(resolve => listener.listen(0, '127.0.0.1', resolve));
const port = listener.address().port;
await new Promise(resolve => listener.close(resolve));
const password = randomUUID();
const pg = new EmbeddedPostgres({
  databaseDir: path.join(directory, 'data'), port, user: 'postgres',
  password, persistent: false, createPostgresUser: false,
  postgresFlags: ['-h', '127.0.0.1', '-k', directory],
  initdbFlags: ['--encoding=UTF8', '--locale=C'],
  onLog: () => {}, onError: message => console.error(message),
});
let client;
try {
  await pg.initialise();
  await pg.start();
  client = pg.getPgClient();
  await client.connect();
  console.log((await client.query('SELECT version()')).rows[0].version);
  await client.query(`ALTER DATABASE postgres SET search_path TO "$user", public, extensions`);
  await buildDatabase(client);
  await testSchema(client);

  const user = await createUser(client), other = await createUser(client);
  const insertUsage = async (userId, status, reserved, settled = null, created = '2020-01-02T12:00:00Z') => client.query(`
    INSERT INTO usage_events (user_id, source, actor_type, action_name, event_type, credit_units, status, metadata, created_at)
    VALUES ($1, 'api', 'api_key', 'test.synthetic', 'reservation', $2, $3, $4, $5)
  `, [userId, reserved, status, settled == null ? {} : { settled_credits: settled }, created]);
  await insertUsage(user, 'settled', 9, 3);
  await insertUsage(user, 'released', 6, 0);
  await insertUsage(user, 'reserved', 5);
  await insertUsage(user, 'settled', 2);
  await insertUsage(other, 'settled', 999);
  await insertUsage(user, 'settled', 7, null, '2019-12-31T23:30:00-02:00');
  await insertUsage(user, 'settled', 900, null, '2019-12-30T00:00:00Z');
  await insertUsage(user, 'settled', 9999, null, new Date(Date.now() + 86400000).toISOString());
  const { rows } = await client.query(`SELECT get_usage_credit_summary($1, '2020-01-01T00:00:00Z') AS summary`, [user]);
  assert.equal(rows[0].summary.used_credit_units, 912, 'Lifetime usage includes history, not foreign or future rows');
  assert.equal(rows[0].summary.timezone, 'UTC');
  assert.deepEqual(rows[0].summary.daily_usage, [
    { day: '2020-01-01', source: 'api', action_count: 1, settled_credit_units: 7, pending_credit_units: 0 },
    { day: '2020-01-02', source: 'api', action_count: 4, settled_credit_units: 5, pending_credit_units: 5 },
  ]);
  for (const role of ['anon', 'authenticated']) {
    await client.query(`SET ROLE ${role}`);
    await assert.rejects(client.query('SELECT get_usage_credit_summary($1, now())', [other]), /permission denied/);
    await client.query('RESET ROLE');
  }
  console.log('PASS: actual-settlement totals, full-period counts, user isolation, client role denial');
  await testCreditRecovery(client, pg, user, other);
  await testWorkerRecovery(client, pg);
  await testVisibilityLifecycle(client, pg);
  await testVisibilityCancellation(client, pg);
  await testScheduler(client, pg);
  const savedTest = await createSavedTest(client, user);
  await testSavedContent(client, pg, user, savedTest);
  await testBilling(client, pg);
  await testAccounts(client, pg);
  await testSavedTestInputs(client);
  await testMaintenance(client);
  await testPermissions(client);
  if (process.env.SW_TEST_POSTGREST || process.env.SW_TEST_PYTHON) {
    await testBackendLifecycle(pg, { port, password });
  } else {
    console.log('SKIP: PostgREST backend lifecycle (set SW_TEST_POSTGREST and SW_TEST_PYTHON to run it)');
  }
} finally {
  try {
    if (client) await client.end();
  } finally {
    await pg.stop();
  }
}
