// migrations/from_0.1.0.sql: this database becomes one of 0.1.0, and every row of it must
// arrive in new tables.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import {
  buildDatabase, createSavedTest, createUser, creditBalance, engineDir, queueContentRun, queueVisibilityRun, startScheduledTest,
} from './helpers.mjs';

const tablesOf = async (client, schema) => (await client.query(`SELECT relname FROM pg_class
  WHERE relnamespace = $1::regnamespace AND relkind = 'r' ORDER BY 1`, [schema])).rows.map(row => row.relname);

const rowsOf = async (client, table) => (await client.query(
  `SELECT to_jsonb(t) AS row FROM ${table} t ORDER BY to_jsonb(t)->>'id', to_jsonb(t)::text`)).rows.map(({ row }) => row);

// Everything the script changes for a moment.
const rulesOf = async client => (await client.query(`
  SELECT conrelid::regclass::text AS name, pg_get_constraintdef(oid) AS rule FROM pg_constraint
   WHERE connamespace = 'sleepwalker'::regnamespace
  UNION ALL SELECT tgrelid::regclass::text, tgname || ' ' || tgenabled::text FROM pg_trigger
   WHERE NOT tgisinternal ORDER BY 1, 2`)).rows;

const answerProbe = async (client, credits) => {
  const [probe] = (await client.query(`SELECT sleepwalker.claim_visibility_probes(1, 'gemini', 'worker') AS claim`)).rows[0].claim.probes;
  await client.query(`SELECT sleepwalker.complete_visibility_probe($1, 'worker', 'succeeded', $2, $3)`,
    [probe.id, { response_text: 'Synthetic', mentioned: true }, credits]);
  return probe.run_id;
};

// An account with finished, running and waiting work, so that no table is empty.
async function createHistory(client) {
  const user = await createUser(client, { email: 'moved@example.test', credits: 100 });
  const run = await queueVisibilityRun(client, user, { probes: 2, creditsEach: 3 });
  assert.equal(await answerProbe(client, 2), run);
  await queueContentRun(client, user);
  for (let i = 0; i < 3; i++) await createSavedTest(client, user, { schedule: 'daily', prompts: '["Synthetic"]' });
  for (const finished of [true, false]) {
    const claim = (await client.query('SELECT sleepwalker.claim_due_scheduled_test() AS claim')).rows[0].claim;
    await startScheduledTest(client, claim);
    if (finished) {
      await client.query('SELECT sleepwalker.complete_scheduled_test_claim($1, $2, $3, NULL, 2)', [claim.id, claim._schedule_claim,
        { status: 'good', overall_score: 80, overall_band: 'Good', url: claim.url, ca_result: { score: 80 } }]);
    }
  }
  const [mine] = (await client.query(`INSERT INTO sleepwalker.mcp_tokens (user_id, name, token_prefix, token_hash, expires_at)
    VALUES ($1, 'Mine', 'sw', 'sha256:1', NULL), ($1, 'ChatGPT (mine)', 'sw', 'sha256:2', '2999-01-01') RETURNING id`, [user])).rows;
  await client.query(`INSERT INTO sleepwalker.mcp_audit_events (token_id, user_id, tool_name) VALUES ($1, $2, 'synthetic')`, [mine.id, user]);
  await client.query(`WITH key AS (INSERT INTO sleepwalker.api_keys (user_id, name, key_prefix, key_hash)
      VALUES ($1, 'Mine', 'sw', 'sha256:3') RETURNING id, user_id)
    INSERT INTO sleepwalker.api_audit_events (key_id, user_id, endpoint) SELECT id, user_id, '/synthetic' FROM key`, [user]);
  await client.query(`INSERT INTO sleepwalker.security_events (user_id, event_type) VALUES ($1, 'synthetic')`, [user]);
  await client.query(`INSERT INTO sleepwalker.mcp_oauth_authorization_codes
      (code_hash, user_id, name, redirect_uri, client_id, resource, code_challenge, expires_at)
    VALUES ('sha256:4', $1, 'Mine', 'https://example.test', 'synthetic', 'https://example.test', 'synthetic', now())`, [user]);
  return user;
}

// The differences between the tables of 0.1.0 and the ones of today.
async function makeOld(client) {
  await client.query('DROP TABLE sleepwalker.schema_migrations');
  const tables = await tablesOf(client, 'sleepwalker');
  for (const table of tables) await client.query(`ALTER TABLE sleepwalker.${table} SET SCHEMA public`);
  await client.query(`DROP SCHEMA sleepwalker CASCADE;
    ALTER TABLE public.instance_settings RENAME starting_credits TO signup_credit_grant;
    ALTER TABLE public.profiles ADD onboarding_version smallint NOT NULL DEFAULT 0;
    ALTER TABLE public.content_runs DROP COLUMN attempt_count;
    ALTER TABLE public.tests DROP CONSTRAINT tests_test_type_check;
    ALTER TABLE public.credit_grants DROP CONSTRAINT credit_grants_source_check;
    CREATE TABLE public.email_domain_blocklist (domain text PRIMARY KEY)`);
  return tables;
}

export async function testMove(client) {
  const script = await readFile(path.join(engineDir, 'migrations/from_0.1.0.sql'), 'utf8');
  const user = await createHistory(client);
  const tables = await makeOld(client);
  // Two of the three tests are over this limit, which only counts for new ones.
  await client.query('UPDATE public.instance_settings SET signup_credit_grant = 77, max_tests_per_user = 1');
  await client.query(`UPDATE public.credit_grants SET source = 'signup' WHERE user_id = $1`, [user]);
  const old = {};
  for (const table of tables) old[table] = await rowsOf(client, `public.${table}`);
  assert.deepEqual(tables.filter(table => !old[table].length), [], 'Every table has rows to copy');
  await buildDatabase(client);
  const rules = await rulesOf(client);

  const refused = async (pattern, message) => {
    await assert.rejects(client.query(script), pattern, message);
    assert.equal((await rowsOf(client, 'sleepwalker.usage_events')).length + (await rowsOf(client, 'sleepwalker.profiles')).length, 0, message);
    assert.deepEqual(await rulesOf(client), rules, message);
  };
  await client.query('ALTER TABLE public.profiles FORCE ROW LEVEL SECURITY');
  await refused(/row-level security/, 'Rows that a policy hides are not left behind silently');
  await client.query('ALTER TABLE public.profiles NO FORCE ROW LEVEL SECURITY');
  await client.query(`INSERT INTO public.tests (id, user_id, name, url, test_type)
    VALUES (gen_random_uuid(), $1, 'Old', 'https://example.test', 'technical_monitoring')`, [user]);
  await refused(/tests_test_type_check/, 'A row that does not fit stops everything');
  await client.query(`DELETE FROM public.tests WHERE test_type = 'technical_monitoring'`);

  const summary = (await client.query(script)).at(-1).rows[0];
  assert.deepEqual(Object.values(summary).map(Number), [old.profiles.length, old.tests.length, old.runs.length]);
  for (const table of tables) {
    const rows = await rowsOf(client, `sleepwalker.${table}`);
    if (table === 'instance_settings') {
      assert.deepEqual([rows[0].starting_credits, rows[0].max_tests_per_user], [77, 1]);
      continue;
    }
    const expected = old[table].map(({ onboarding_version: _, ...row }) => ({
      ...row, ...(table === 'content_runs' ? { attempt_count: 0 } : {}),
    }));
    if (table === 'mcp_tokens') {
      const revoked = expected.filter(row => row.status === 'active' && row.expires_at);
      assert.ok(revoked.some(row => row.name === 'ChatGPT (mine)') && !revoked.some(row => row.name === 'Mine'));
      for (const row of revoked) {
        row.status = 'revoked';
        row.revoked_at = rows.find(({ id }) => id === row.id).revoked_at;
        assert.ok(row.revoked_at, 'A token that an app may hold stops working');
      }
    }
    assert.deepEqual(rows, expected, `${table} arrives unchanged`);
  }
  assert.deepEqual(await rulesOf(client), rules, 'All rules are back in force');
  await assert.rejects(createSavedTest(client, user), /saved test limit reached/);
  // Work that was waiting goes on: 15 of 100 credits are reserved, and what is not used of
  // them comes back.
  assert.equal(await creditBalance(client, user), 85);
  const run = await answerProbe(client, 1);
  assert.equal((await client.query('SELECT status FROM sleepwalker.visibility_runs WHERE id = $1', [run])).rows[0].status, 'completed');
  assert.equal(await creditBalance(client, user), 88, 'The two answers cost 3 of the 6 reserved credits');
  await client.query('SELECT sleepwalker.reconcile_credit_settlements()');
  assert.equal(await creditBalance(client, user), 89, 'The finished test cost 2 of the 3 reserved credits');
  await assert.rejects(client.query(script), /already have accounts/, 'A second run changes nothing');
  assert.equal((await rowsOf(client, 'sleepwalker.profiles')).length, old.profiles.length);
  console.log(`PASS: the move from 0.1.0 copies every row of ${tables.length} tables, or nothing`);
}
