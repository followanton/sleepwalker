// Optional: real engine handlers -> Python REST SDK -> local PostgREST -> migrated SQL.
// Runs only when SW_TEST_POSTGREST (PostgREST binary) and SW_TEST_PYTHON (engine Python)
// are absolute paths. Uses its own database in the disposable cluster.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { randomUUID } from 'node:crypto';
import net from 'node:net';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildDatabase, createSavedTest, createUser } from './helpers.mjs';

export async function testBackendLifecycle(pg, { port, password }) {
  const binary = process.env.SW_TEST_POSTGREST;
  const python = process.env.SW_TEST_PYTHON;
  assert.ok(path.isAbsolute(binary || '') && path.isAbsolute(python || ''), 'Absolute local test runtime paths required');
  await pg.createDatabase('lifecycle');
  const client = pg.getPgClient('lifecycle');
  await client.connect();
  let rest, restExit, child;
  try {
    await client.query(`ALTER DATABASE lifecycle SET search_path TO "$user", public, extensions`);
    await buildDatabase(client);
    const user = await createUser(client, { confirmed: true });
    const other = await createUser(client, { confirmed: true });
    const testId = await createSavedTest(client, user);

    const listener = net.createServer();
    await new Promise(resolve => listener.listen(0, '127.0.0.1', resolve));
    const httpPort = listener.address().port;
    await new Promise(resolve => listener.close(resolve));
    const secret = randomUUID() + randomUUID();
    rest = spawn(binary, [], { env: {
      PATH: process.env.PATH, DYLD_LIBRARY_PATH: process.env.DYLD_LIBRARY_PATH || '',
      PGRST_DB_URI: `postgres://postgres:${password}@127.0.0.1:${port}/lifecycle`,
      PGRST_DB_SCHEMAS: 'public', PGRST_DB_ANON_ROLE: 'anon', PGRST_JWT_SECRET: secret,
      PGRST_SERVER_HOST: '127.0.0.1', PGRST_SERVER_PORT: String(httpPort),
    }, stdio: ['ignore', 'ignore', 'pipe'] });
    restExit = once(rest, 'exit');
    let errors = '';
    rest.stderr.on('data', chunk => { errors = (errors + chunk).slice(-3000); });
    const url = `http://127.0.0.1:${httpPort}`;
    let ready = false;
    for (let i = 0; i < 100; i++) {
      if (rest.exitCode !== null) throw Error(`Local PostgREST exited: ${errors.replaceAll(password, '[redacted]')}`);
      try { ready = (await fetch(url)).ok; } catch {}
      if (ready) break;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    assert.ok(ready, 'Local PostgREST did not become ready');
    child = spawn(python, ['-m', 'tests.backend_lifecycle_smoke'], {
      cwd: path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..'),
      env: { PATH: process.env.PATH, PYTHON_DOTENV_DISABLED: '1', SW_TEST_REST_URL: url,
        SW_TEST_JWT_SECRET: secret, SW_TEST_USER: user, SW_TEST_OTHER: other, SW_TEST_SAVED_ID: testId },
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    child.stdout.pipe(process.stdout);
    child.stderr.pipe(process.stderr);
    const timeout = setTimeout(() => child.kill('SIGKILL'), 60000);
    let code;
    try { [code] = await once(child, 'exit'); } finally { clearTimeout(timeout); }
    assert.equal(code, 0, 'Synthetic backend lifecycle must pass');
    const pending = await client.query('SELECT count(*) FROM credit_settlement_jobs WHERE user_id=$1 AND completed_at IS NULL', [user]);
    assert.equal(pending.rows[0].count, '0');
  } finally {
    if (child && child.exitCode === null && child.signalCode === null) child.kill('SIGKILL');
    if (rest && rest.exitCode === null && rest.signalCode === null) rest.kill('SIGTERM');
    if (restExit) await restExit;
    await client.end();
  }
}
