// What the migrations build: exactly these tables and functions, nothing outside the
// schema "sleepwalker", and no change when the files are applied a second time.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createSavedTest, createUser, migrationFiles } from './helpers.mjs';

const TABLES = [
  'action_decisions', 'api_audit_events', 'api_keys', 'content_runs', 'credit_grants',
  'credit_ledger', 'credit_settlement_jobs', 'instance_settings', 'mcp_audit_events',
  'mcp_oauth_authorization_codes', 'mcp_tokens', 'profiles', 'runs', 'scheduled_test_claims',
  'schema_migrations', 'security_events', 'tests', 'usage_events', 'visibility_probe_results',
  'visibility_probes', 'visibility_runs',
];
const FUNCTIONS = [
  'apply_credit_settlement', 'cancel_visibility_run', 'claim_content_runs', 'claim_due_scheduled_test',
  'claim_saved_content_run', 'claim_visibility_probes', 'close_interrupted_scheduled_tests',
  'complete_owned_content_run', 'complete_scheduled_test_claim', 'complete_visibility_probe', 'create_account',
  'create_content_run_queue', 'create_visibility_run_queue', 'enforce_saved_test_limit',
  'expire_exhausted_visibility_probes', 'finish_scheduled_test_claim', 'get_usage_credit_summary',
  'grant_admin_credits', 'guard_running_test_delete', 'prune_audit_events', 'reconcile_credit_settlements',
  'record_credit_settlement', 'refresh_saved_test_summary', 'release_interrupted_actions',
  'reserve_one_off_action_credits', 'row_json', 'set_updated_at',
  'settle_content_run_credits', 'settle_one_off_action_credits', 'start_scheduled_test_claim', 'stored_time',
  'validate_saved_test_inputs',
];

// Everything that applying a migration can change, as sorted text.
async function snapshot(client) {
  const { rows: [all] } = await client.query(`
    WITH tables AS (SELECT * FROM pg_class WHERE relnamespace = 'sleepwalker'::regnamespace AND relkind = 'r')
    SELECT
      (SELECT nspacl::text FROM pg_namespace WHERE nspname = 'sleepwalker') AS schema_access,
      (SELECT jsonb_agg(concat_ws(' ', relname, relrowsecurity, relacl::text, obj_description(oid))) FROM tables) AS tables,
      (SELECT jsonb_agg(concat_ws(' ', t.relname, a.attnum, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,
          pg_get_expr(d.adbin, d.adrelid), col_description(t.oid, a.attnum)))
        FROM tables t JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum > 0 AND NOT a.attisdropped
        LEFT JOIN pg_attrdef d ON d.adrelid = t.oid AND d.adnum = a.attnum) AS columns,
      (SELECT jsonb_agg(concat_ws(' ', conrelid::regclass, conname, pg_get_constraintdef(oid)))
        FROM pg_constraint WHERE connamespace = 'sleepwalker'::regnamespace) AS constraints,
      (SELECT jsonb_agg(indexdef) FROM pg_indexes WHERE schemaname = 'sleepwalker') AS indexes,
      (SELECT jsonb_agg(pg_get_triggerdef(g.oid)) FROM pg_trigger g JOIN tables t ON t.oid = g.tgrelid
        WHERE NOT g.tgisinternal) AS triggers,
      (SELECT jsonb_agg(concat_ws(' ', pg_get_functiondef(oid), proacl::text, obj_description(oid)))
        FROM pg_proc WHERE pronamespace = 'sleepwalker'::regnamespace) AS functions,
      (SELECT jsonb_agg(to_jsonb(s)) FROM sleepwalker.instance_settings s) AS settings`);
  for (const [key, value] of Object.entries(all)) if (Array.isArray(value)) all[key] = value.map(String).sort();
  return all;
}

export async function testSchema(client) {
  const tables = (await client.query(`SELECT relname, relrowsecurity FROM pg_class
    WHERE relnamespace = 'sleepwalker'::regnamespace AND relkind IN ('r', 'p', 'v', 'm', 'f') ORDER BY relname`)).rows;
  assert.deepEqual(tables.map(table => table.relname), TABLES);
  for (const table of tables) assert.equal(table.relrowsecurity, true, `${table.relname} has row level security`);
  assert.equal((await client.query(`SELECT count(*)::int AS n FROM pg_policy`)).rows[0].n, 0,
    'No policy lets anybody but the owner see a row');
  const elsewhere = (await client.query(`SELECT 'table ' || oid::regclass AS name FROM pg_class
      WHERE relnamespace NOT IN ('sleepwalker'::regnamespace, 'pg_catalog'::regnamespace, 'pg_toast'::regnamespace,
        'information_schema'::regnamespace)
    UNION ALL SELECT 'function ' || oid::regprocedure FROM pg_proc
      WHERE pronamespace NOT IN ('sleepwalker'::regnamespace, 'pg_catalog'::regnamespace, 'information_schema'::regnamespace)
    UNION ALL SELECT 'extension ' || extname FROM pg_extension WHERE extname <> 'plpgsql'`)).rows;
  assert.deepEqual(elsewhere, [], 'Nothing is created outside the schema');
  assert.deepEqual((await client.query('SELECT id, starting_credits, max_tests_per_user FROM sleepwalker.instance_settings')).rows,
    [{ id: true, starting_credits: '1000000.00', max_tests_per_user: 100 }]);
  await assert.rejects(client.query('INSERT INTO sleepwalker.instance_settings (id) VALUES (false)'), /violates check constraint/);
  await assert.rejects(client.query('INSERT INTO sleepwalker.instance_settings (id) VALUES (true)'), /duplicate key/);
  console.log(`PASS: ${TABLES.length} tables with row level security, nothing outside the schema, one settings row`);

  const functions = (await client.query(`SELECT proname, prosecdef, proconfig FROM pg_proc
    WHERE pronamespace = 'sleepwalker'::regnamespace ORDER BY proname`)).rows;
  assert.deepEqual(functions.map(fn => fn.proname), FUNCTIONS);
  for (const fn of functions) {
    assert.equal(fn.prosecdef, false, `${fn.proname} runs with the rights of its caller`);
    assert.deepEqual(fn.proconfig, ['search_path=sleepwalker, pg_temp', ...(fn.proname === 'row_json' ? ['TimeZone=UTC'] : [])],
      `${fn.proname} pins its search path`);
  }
  console.log(`PASS: ${FUNCTIONS.length} functions with a fixed search path and no extra rights`);

  // Deleting an account or a test looks up every row that points to it.
  const unindexed = (await client.query(`SELECT c.conrelid::regclass::text || '.' || c.conname AS name
    FROM pg_constraint c WHERE c.contype = 'f' AND c.connamespace = 'sleepwalker'::regnamespace AND NOT EXISTS (
      SELECT 1 FROM pg_index i WHERE i.indrelid = c.conrelid
        AND (i.indkey::smallint[])[0:cardinality(c.conkey) - 1] = c.conkey
        AND (i.indpred IS NULL OR pg_get_expr(i.indpred, i.indrelid) ~ '^\\(\\w+ IS NOT NULL\\)$'))
    ORDER BY 1`)).rows.map(row => row.name);
  assert.deepEqual(unindexed, [], 'Every foreign key has an index');
  const doubled = (await client.query(`SELECT a.indexrelid::regclass::text AS name FROM pg_index a JOIN pg_index b
      ON a.indrelid = b.indrelid AND a.indexrelid <> b.indexrelid AND a.indkey = b.indkey AND NOT a.indisunique
        AND a.indexprs IS NULL AND b.indexprs IS NULL AND a.indpred IS NULL AND b.indpred IS NULL
    WHERE a.indrelid IN (SELECT oid FROM pg_class WHERE relnamespace = 'sleepwalker'::regnamespace)`)).rows;
  assert.deepEqual(doubled, [], 'No index repeats another one');
  console.log('PASS: every foreign key has an index, and no index repeats another one');

  const before = await snapshot(client);
  await client.query('BEGIN');
  try {
    const owner = await createUser(client);
    await createSavedTest(client, owner);
    for (const file of await migrationFiles()) await client.query(await readFile(file, 'utf8'));
    assert.deepEqual(await snapshot(client), before, 'Applying the files again changes nothing');
    assert.equal((await client.query('SELECT count(*)::int AS n FROM sleepwalker.tests WHERE user_id = $1', [owner])).rows[0].n, 1,
      'Applying the files again keeps existing rows');
  } finally {
    await client.query('ROLLBACK');
  }
  console.log('PASS: applying the migrations again changes no table, function, right, setting or row');
}
