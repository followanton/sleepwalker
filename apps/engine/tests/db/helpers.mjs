// Shared helpers for the disposable database tests.
import { randomUUID } from 'node:crypto';
import { readdir, readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const engineDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');

export async function migrationFiles() {
  const folder = path.join(engineDir, 'migrations');
  return (await readdir(folder)).filter(file => /^[0-9].*\.sql$/.test(file)).sort()
    .map(file => path.join(folder, file));
}

// What `python manage.py migrate` does. tests/test_manage.py covers the command itself.
export async function buildDatabase(client) {
  await client.query('BEGIN');
  try {
    await client.query(`CREATE SCHEMA sleepwalker;
      CREATE TABLE sleepwalker.schema_migrations (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now());
      ALTER TABLE sleepwalker.schema_migrations ENABLE ROW LEVEL SECURITY;`);
    for (const file of await migrationFiles()) {
      await client.query(await readFile(file, 'utf8')).catch(error => {
        throw new Error(`${path.basename(file)}: ${error.message}`);
      });
      await client.query('INSERT INTO sleepwalker.schema_migrations (name) VALUES ($1)', [path.basename(file, '.sql')]);
    }
    await client.query('COMMIT');
  } catch (error) {
    await client.query('ROLLBACK');
    throw error;
  }
}

// Accounts start without credits here, so every test adds exactly what it needs.
export async function createUser(client, { email = null, credits = 0 } = {}) {
  return (await client.query('SELECT sleepwalker.create_account($1, $2) AS id', [email, credits])).rows[0].id;
}

export async function createSavedTest(client, userId, fields = {}) {
  const row = {
    id: randomUUID(), user_id: userId, name: 'Synthetic test', url: 'https://example.test',
    test_type: 'content_intelligence', ...fields,
  };
  const columns = Object.keys(row);
  await client.query(`INSERT INTO sleepwalker.tests (${columns.join(', ')})
    VALUES (${columns.map((_, i) => `$${i + 1}`).join(', ')})`, Object.values(row));
  return row.id;
}

export async function creditBalance(client, userId) {
  return Number((await client.query(
    'SELECT COALESCE(sum(remaining_credit_units), 0) AS n FROM sleepwalker.credit_grants WHERE user_id = $1',
    [userId])).rows[0].n);
}

// The payloads the engine sends for one governed action and its credit reservation.
function billing(userId, { actionName, resourceType, resourceId, credits, runId }) {
  const id = randomUUID();
  const shared = { user_id: userId, action_name: actionName, actor_type: 'api_key', source: 'api',
    resource_type: resourceType, resource_id: resourceId ?? id };
  return {
    action: { ...shared, id, allowed: true, estimated_credits: credits },
    usage: { ...shared, id: randomUUID(), action_decision_id: id, run_id: runId ?? null,
      event_type: 'reservation', status: 'reserved', credit_units: credits },
  };
}

// An AI Visibility run with waiting probes. Returns the run id.
export async function queueVisibilityRun(client, userId, { probes = 1, platform = 'gemini', creditsEach = 1 } = {}) {
  const id = randomUUID(), credits = probes * creditsEach;
  const { action, usage } = billing(userId, { actionName: 'visibility.runs.create', resourceType: 'visibility_run',
    resourceId: id, credits, runId: id });
  const run = { id, user_id: userId, source: 'api', created_by_actor_type: 'api_key', url: 'https://example.test',
    target_entity: 'Example', requested_probe_count: probes, queued_probe_count: probes,
    estimated_credits: credits, reserved_credits: credits };
  const rows = Array.from({ length: probes }, (_, ordinal) => ({ id: randomUUID(), run_id: id, user_id: userId, ordinal,
    prompt: 'Synthetic', platform, target_entity: 'Example', target_url: run.url, reserved_credits: creditsEach }));
  await client.query('SELECT sleepwalker.create_visibility_run_queue($1, $2, $3, $4)',
    [action, run, JSON.stringify(rows), usage]);
  return id;
}

// A waiting Content Intelligence run for a URL. Returns the run id.
export async function queueContentRun(client, userId, { credits = 3, testId = null } = {}) {
  const id = randomUUID();
  const { action, usage } = billing(userId, { actionName: 'content_intelligence.runs.create',
    resourceType: 'content_run', resourceId: id, credits });
  await client.query('SELECT sleepwalker.create_content_run_queue($1, $2, $3)', [action, { id, user_id: userId,
    test_id: testId, source: 'api', created_by_actor_type: 'api_key', url: 'https://example.test/',
    estimated_credits: credits, reserved_credits: credits, metadata: { credits_enforced: true } }, usage]);
  return id;
}

export async function reserveOneOff(client, userId, credits) {
  const { action, usage } = billing(userId, { actionName: 'content_intelligence.runs.create',
    resourceType: 'one_off_action', credits });
  await client.query('SELECT sleepwalker.reserve_one_off_action_credits($1, $2)', [action, usage]);
  return action.id;
}

// Starts a claimed scheduled test and reserves its credits, as the engine does. Returns
// the id of the billing action.
export async function startScheduledTest(client, claim, { credits = 3, userId = claim.user_id } = {}) {
  const { action, usage } = billing(userId, { actionName: 'content_intelligence.runs.create',
    resourceType: 'one_off_action', credits });
  const scheduler = { source: 'scheduler', actor_type: 'scheduler', actor_id: claim.id };
  await client.query('SELECT sleepwalker.start_scheduled_test_claim($1, $2, $3, $4)', [claim.id, claim._schedule_claim,
    { ...action, ...scheduler, requested_work: { test_id: claim.id } }, { ...usage, ...scheduler }]);
  return action.id;
}

// A waiting Content Intelligence run of a saved test, stored the way the engine stores
// it: as running, without a start time. Without credits it is not billed.
export async function queueSavedRun(client, userId, testId, { credits = 0, createdAt = new Date(), mcp = {} } = {}) {
  const id = randomUUID();
  const actionId = credits ? await reserveOneOff(client, userId, credits) : null;
  const metadata = { source: 'api', action: 'content_intelligence.runs.create', analysis_depth: 'score',
    queued_at: createdAt.toISOString(), queued_by: 'api', ...mcp };
  if (actionId) {
    metadata.billing = { credits_enforced: true, action_decision_id: actionId, estimated_credits: credits, status: 'reserved' };
  }
  await client.query(`INSERT INTO sleepwalker.runs (id, test_id, user_id, status, explanation, url, ca_result, created_at)
    VALUES ($1, $2, $3, 'running', 'Content Intelligence run queued.', 'https://example.test', $4, $5)`,
  [id, testId, userId, { mcp: metadata }, createdAt]);
  return { id, actionId };
}
