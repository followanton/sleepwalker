// The real admin command and API handlers of the engine on a database of their own.
// Runs only when SW_TEST_PYTHON is the absolute path of the engine's Python.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import path from 'node:path';
import { engineDir } from './helpers.mjs';

export async function testBackendLifecycle(pg, url) {
  const python = process.env.SW_TEST_PYTHON;
  assert.ok(path.isAbsolute(python), 'SW_TEST_PYTHON must be an absolute path');
  const child = spawn(python, ['-m', 'tests.backend_lifecycle_smoke'], {
    cwd: engineDir, env: { PATH: process.env.PATH, PYTHON_DOTENV_DISABLED: '1', DATABASE_URL: url },
    stdio: ['ignore', 'inherit', 'inherit'],
  });
  const timeout = setTimeout(() => child.kill('SIGKILL'), 60000);
  try {
    const [code] = await once(child, 'exit');
    assert.equal(code, 0, 'The engine lifecycle must pass');
  } finally {
    clearTimeout(timeout);
  }
  const client = pg.getPgClient('lifecycle');
  await client.connect();
  try {
    const { rows: [left] } = await client.query(`SELECT
      (SELECT count(*)::int FROM sleepwalker.credit_settlement_jobs WHERE completed_at IS NULL) AS settlements,
      (SELECT array_agg(name) FROM sleepwalker.schema_migrations) AS migrations`);
    assert.deepEqual(left, { settlements: 0, migrations: ['0001_init'] });
  } finally {
    await client.end();
  }
}
