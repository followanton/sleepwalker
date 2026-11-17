// Shared helpers for the disposable database tests.
import { randomUUID } from 'node:crypto';
import { readdir, readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
export const repoRoot = path.resolve(here, '../../../..');
export const migrationsDir = path.join(repoRoot, 'supabase/migrations');

export async function migrationFiles() {
  return (await readdir(migrationsDir)).filter(file => file.endsWith('.sql')).sort()
    .map(file => path.join(migrationsDir, file));
}

// Supabase stand-in first, then every migration in order, each in its own transaction.
export async function buildDatabase(client) {
  await client.query(`SET search_path TO "$user", public, extensions`);
  await client.query(await readFile(path.join(here, 'supabase-fixture.sql'), 'utf8'));
  for (const file of await migrationFiles()) await applyMigration(client, file);
}

export async function applyMigration(client, file) {
  await client.query('BEGIN');
  try {
    await client.query(await readFile(file, 'utf8'));
    await client.query('COMMIT');
  } catch (error) {
    await client.query('ROLLBACK');
    throw new Error(`${path.basename(file)}: ${error.message}`);
  }
}

// Inserts an auth user the way Supabase Auth does: as the auth admin role, so the
// triggers on auth.users run exactly as they do on sign-up.
export async function createUser(client, { confirmed = false, email } = {}) {
  const id = randomUUID();
  await asRole(client, 'supabase_auth_admin', () => client.query(
    `INSERT INTO auth.users (id, aud, role, email, email_confirmed_at)
     VALUES ($1, 'authenticated', 'authenticated', $2, $3)`,
    [id, email ?? `${id}@example.test`, confirmed ? new Date().toISOString() : null]));
  return id;
}

export async function confirmUser(client, id) {
  await asRole(client, 'supabase_auth_admin', () => client.query(
    'UPDATE auth.users SET email_confirmed_at = now(), updated_at = now() WHERE id = $1', [id]));
}

export async function createSavedTest(client, userId, fields = {}) {
  const id = fields.id ?? randomUUID();
  await client.query(`INSERT INTO public.tests (id, user_id, name, url, test_type, schedule, status)
    VALUES ($1, $2, $3, $4, $5, $6, $7)`, [id, userId, fields.name ?? 'Synthetic test',
    fields.url ?? 'https://example.test', fields.test_type ?? 'content_intelligence',
    fields.schedule ?? null, fields.status ?? 'idle']);
  return id;
}

export async function asRole(client, role, fn) {
  await client.query(`SET ROLE ${role}`);
  try {
    return await fn();
  } finally {
    await client.query('RESET ROLE');
  }
}

// Runs fn as a signed-in user, the way the Data API does for a user JWT.
export async function asUser(client, userId, fn) {
  await client.query(`SELECT set_config('request.jwt.claims', $1, false)`,
    [JSON.stringify({ sub: userId, role: 'authenticated' })]);
  await client.query('SET ROLE authenticated');
  try {
    return await fn();
  } finally {
    await client.query('RESET ROLE');
    await client.query(`SELECT set_config('request.jwt.claims', '', false)`);
  }
}

export async function creditBalance(client, userId) {
  return Number((await client.query(
    'SELECT COALESCE(sum(remaining_credit_units), 0) AS n FROM public.credit_grants WHERE user_id = $1',
    [userId])).rows[0].n);
}
