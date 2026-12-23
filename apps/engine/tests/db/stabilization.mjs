// Disposable PostgreSQL tests for apps/engine/migrations. Never accepts a database URL:
// the server gets a fresh temporary directory, random passwords and a loopback port, and
// stops on success or failure.
//
// The tests connect as a role that owns its database and is not a superuser, like the one
// a hosted database gives you. The server runs in another time zone than UTC.
import { randomUUID } from 'node:crypto';
import { mkdtemp, rm } from 'node:fs/promises';
import net from 'node:net';
import { tmpdir } from 'node:os';
import path from 'node:path';
import EmbeddedPostgres from 'embedded-postgres';
import postgres from 'pg';
import { buildDatabase } from './helpers.mjs';
import { testSchema } from './schema.mjs';
import { testCreditRecovery } from './credit-recovery.mjs';
import { testWorkerRecovery } from './worker-recovery.mjs';
import { testBilling, testUsageSummary } from './billing.mjs';
import { testAccounts } from './accounts.mjs';
import { testSavedTestInputs } from './saved-test-inputs.mjs';
import { testInterruptedActions, testMaintenance } from './maintenance.mjs';
import { testPermissions } from './permissions.mjs';
import { testVisibilityLifecycle, testVisibilityCancellation, testVisibilityConcurrency } from './visibility-lifecycle.mjs';
import { testScheduler, testInterruptedSchedules } from './scheduler.mjs';
import { testSavedContent } from './saved-content.mjs';
import { testDeletion } from './deletion.mjs';
import { testQueues } from './queues.mjs';
import { testMove } from './move.mjs';
import { testBackendLifecycle } from './backend-lifecycle.mjs';

const directory = await mkdtemp(path.join(tmpdir(), 'sleepwalker-db-test-'));
const listener = net.createServer();
await new Promise(resolve => listener.listen(0, '127.0.0.1', resolve));
const port = listener.address().port;
await new Promise(resolve => listener.close(resolve));
const server = new EmbeddedPostgres({
  databaseDir: path.join(directory, 'data'), port, user: 'postgres',
  password: randomUUID(), persistent: false, createPostgresUser: false,
  postgresFlags: ['-h', '127.0.0.1', '-k', directory, '-c', 'timezone=Asia/Kolkata'],
  initdbFlags: ['--encoding=UTF8', '--locale=C'],
  onLog: () => {}, onError: message => console.error(message),
});
const owner = { user: 'sleepwalker_owner', password: randomUUID() };
const outsider = { user: 'outsider', password: randomUUID() };
const connection = (login, database = 'sleepwalker') =>
  new postgres.Client({ host: '127.0.0.1', port, database, ...login });
// What the tests use to open more connections.
const pg = { getPgClient: database => connection(owner, database) };

async function createRoles() {
  const superuser = server.getPgClient();
  await superuser.connect();
  try {
    console.log((await superuser.query('SELECT version()')).rows[0].version);
    for (const { user, password } of [owner, outsider]) {
      await superuser.query(`CREATE ROLE ${user} LOGIN PASSWORD '${password}'`);
    }
    for (const name of ['sleepwalker', 'lifecycle']) {
      await superuser.query(`CREATE DATABASE ${name} OWNER ${owner.user}`);
    }
  } finally {
    await superuser.end();
  }
}

let client;
try {
  await server.initialise();
  await server.start();
  await createRoles();
  client = pg.getPgClient();
  await client.connect();
  // Supabase opens every new table and function in "public" to its browser roles like
  // this. Nothing of it may reach the schema of Sleepwalker.
  await client.query(`ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO ${outsider.user};
    ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON FUNCTIONS TO ${outsider.user}`);
  await buildDatabase(client);
  // Only for the statements of the tests, which leave the schema name out.
  await client.query('ALTER DATABASE sleepwalker SET search_path TO sleepwalker');
  await client.query('SET search_path TO sleepwalker');

  await testSchema(client);
  await testUsageSummary(client);
  await testCreditRecovery(client, pg);
  await testWorkerRecovery(client, pg);
  await testVisibilityLifecycle(client, pg);
  await testVisibilityCancellation(client, pg);
  await testVisibilityConcurrency(client, pg);
  await testScheduler(client, pg);
  await testInterruptedSchedules(client);
  await testSavedContent(client, pg);
  await testBilling(client);
  await testAccounts(client, pg);
  await testSavedTestInputs(client);
  await testDeletion(client, pg);
  await testQueues(client, pg);
  await testMaintenance(client);
  await testInterruptedActions(client);
  await testMove(client);
  await testPermissions(client, connection(outsider));
  if (process.env.SW_TEST_PYTHON) {
    await testBackendLifecycle(pg, `postgresql://${owner.user}:${owner.password}@127.0.0.1:${port}/lifecycle`);
  } else {
    console.log('SKIP: engine lifecycle (set SW_TEST_PYTHON to the Python of the engine to run it)');
  }
} finally {
  try {
    if (client) await client.end();
  } finally {
    await server.stop();
    await rm(directory, { recursive: true, force: true });
  }
}
