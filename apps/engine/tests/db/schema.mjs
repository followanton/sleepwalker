// Schema contract for the baseline: tables, removed objects, browser-role privileges,
// function security, default privileges for later objects, and safe re-application.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createSavedTest, createUser, migrationFiles } from './helpers.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));

const TABLES = [
  'action_decisions', 'api_audit_events', 'api_keys', 'content_runs', 'credit_grants',
  'credit_ledger', 'credit_settlement_jobs', 'email_domain_allowlist', 'email_domain_blocklist',
  'instance_settings', 'mcp_audit_events', 'mcp_oauth_authorization_codes', 'mcp_tokens',
  'profiles', 'runs', 'scheduled_test_claims', 'security_events', 'tests', 'usage_events',
  'visibility_probe_results', 'visibility_probes', 'visibility_runs',
];
const PROFILE_COLUMNS = ['id', 'email', 'created_at', 'updated_at', 'notify_email',
  'suspended_at', 'suspended_reason', 'onboarding_version'];
const SECURITY_DEFINER = ['enforce_saved_test_limit', 'grant_signup_credit_balance',
  'guard_active_scheduled_test_delete', 'handle_new_user', 'handle_verified_user_credit_grant',
  'is_email_domain_blocked', 'prune_audit_events', 'reject_blocked_email_domain'];
const PRIVILEGES = ['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER', 'MAINTAIN'];
const AUTHENTICATED_TABLES = { tests: ['SELECT', 'INSERT', 'UPDATE', 'DELETE'], runs: ['SELECT'] };
// Profiles are readable column by column: everything except the suspension fields.
const PROFILE_READABLE_COLUMNS = ['created_at', 'email', 'id', 'notify_email', 'onboarding_version', 'updated_at'];
const POLICIES = [
  'profiles.Users can update own profile', 'profiles.Users can view own profile',
  'runs.Users can view own runs', 'tests.Users can delete own tests', 'tests.Users can insert own tests',
  'tests.Users can update own tests', 'tests.Users can view own tests',
];

async function snapshot(client) {
  const exported = (await client.query(await readFile(path.join(here, 'export-public-schema.sql'), 'utf8'))).rows[0].schema;
  const extra = (await client.query(`SELECT
      (SELECT jsonb_agg(pg_get_triggerdef(t.oid) ORDER BY t.tgname) FROM pg_trigger t
        WHERE t.tgrelid = 'auth.users'::regclass AND NOT t.tgisinternal) AS auth_triggers,
      (SELECT jsonb_agg(concat_ws(' ', pg_get_userbyid(d.defaclrole), d.defaclnamespace::regnamespace::text,
        d.defaclobjtype, d.defaclacl::text) ORDER BY 1) FROM pg_default_acl d) AS default_acl,
      (SELECT jsonb_agg(jsonb_build_object('grant', s.signup_credit_grant, 'tests', s.max_tests_per_user))
        FROM public.instance_settings s) AS settings,
      (SELECT jsonb_agg(concat_ws(' ', d.classoid::regclass::text, d.objoid, d.objsubid, d.description) ORDER BY 1)
        FROM pg_description d JOIN pg_class c ON d.classoid = 'pg_class'::regclass AND c.oid = d.objoid
        JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public') AS table_comments`)).rows[0];
  const all = { ...exported, ...extra };
  for (const [key, value] of Object.entries(all)) {
    if (Array.isArray(value)) all[key] = value.map(item => JSON.stringify(item)).sort();
  }
  return all;
}

export async function testSchema(client) {
  const tables = (await client.query(`SELECT c.oid::regclass::text AS name, c.relname, c.relrowsecurity
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm', 'f') ORDER BY c.relname`)).rows;
  assert.deepEqual(tables.map(t => t.relname), TABLES, 'The baseline creates exactly the expected public tables');
  for (const t of tables) assert.equal(t.relrowsecurity, true, `${t.relname} enables row level security`);
  const profileColumns = (await client.query(`SELECT attname FROM pg_attribute
    WHERE attrelid = 'public.profiles'::regclass AND attnum > 0 AND NOT attisdropped ORDER BY attnum`)).rows.map(r => r.attname);
  assert.deepEqual(profileColumns, PROFILE_COLUMNS, 'Billing and Slack columns are gone from profiles');
  assert.equal((await client.query(`SELECT count(*)::int AS n FROM pg_attribute
    WHERE attrelid = 'public.visibility_runs'::regclass AND attname = 'surface_id'`)).rows[0].n, 0);
  const removed = (await client.query(`SELECT proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'public' AND proname IN ('increment_usage', 'grant_stripe_topup_credits', 'profiles_protect_billing_columns')`)).rows;
  assert.deepEqual(removed, [], 'Legacy usage, Stripe and billing-guard functions are gone');
  assert.equal((await client.query('SELECT count(*)::int AS n FROM public.email_domain_blocklist')).rows[0].n, 0, 'No domain rows ship');
  assert.equal((await client.query('SELECT count(*)::int AS n FROM public.email_domain_allowlist')).rows[0].n, 0);
  assert.deepEqual((await client.query('SELECT id, signup_credit_grant, max_tests_per_user FROM public.instance_settings')).rows,
    [{ id: true, signup_credit_grant: '1000000.00', max_tests_per_user: 100 }]);
  await assert.rejects(client.query('INSERT INTO public.instance_settings (id) VALUES (false)'), /violates check constraint/);
  await assert.rejects(client.query('INSERT INTO public.instance_settings (id) VALUES (true)'), /duplicate key/);
  console.log('PASS: baseline tables, RLS everywhere, removed legacy objects, no shipped domain rows, default instance settings');

  for (const t of tables) {
    for (const privilege of PRIVILEGES) {
      const { rows: [row] } = await client.query(`SELECT has_table_privilege('anon', $1::regclass, $2) AS anon,
        has_table_privilege('authenticated', $1::regclass, $2) AS authenticated`, [t.name, privilege]);
      assert.equal(row.anon, false, `anon ${privilege} on ${t.relname}`);
      assert.equal(row.authenticated, (AUTHENTICATED_TABLES[t.relname] || []).includes(privilege),
        `authenticated ${privilege} on ${t.relname}`);
    }
    // Column-level grants beyond the table grants above: only the profile columns below.
    const forbidden = { profiles: 'INSERT, REFERENCES', tests: 'REFERENCES', runs: 'INSERT, UPDATE, REFERENCES' }[t.relname]
      ?? 'SELECT, INSERT, UPDATE, REFERENCES';
    const { rows: [columns] } = await client.query(`SELECT
      has_any_column_privilege('anon', $1::regclass, 'SELECT, INSERT, UPDATE, REFERENCES') AS anon,
      has_any_column_privilege('authenticated', $1::regclass, $2) AS authenticated`, [t.name, forbidden]);
    assert.equal(columns.anon, false, `anon column privileges on ${t.relname}`);
    assert.equal(columns.authenticated, false, `authenticated ${forbidden} columns on ${t.relname}`);
  }
  const updatable = (await client.query(`SELECT attname FROM pg_attribute
    WHERE attrelid = 'public.profiles'::regclass AND attnum > 0 AND NOT attisdropped
      AND has_column_privilege('authenticated', attrelid, attnum, 'UPDATE') ORDER BY attname`)).rows.map(r => r.attname);
  assert.deepEqual(updatable, ['notify_email', 'onboarding_version'], 'Signed-in users may update only these profile columns');
  const readable = (await client.query(`SELECT attname FROM pg_attribute
    WHERE attrelid = 'public.profiles'::regclass AND attnum > 0 AND NOT attisdropped
      AND has_column_privilege('authenticated', attrelid, attnum, 'SELECT') ORDER BY attname`)).rows.map(r => r.attname);
  assert.deepEqual(readable, PROFILE_READABLE_COLUMNS, 'Signed-in users read every profile column except the suspension fields');
  const policies = (await client.query(`SELECT tablename || '.' || policyname AS name, roles::text AS roles
    FROM pg_policies WHERE schemaname = 'public' ORDER BY 1`)).rows;
  assert.deepEqual(policies.map(p => p.name), POLICIES);
  for (const policy of policies) assert.equal(policy.roles, '{authenticated}', `${policy.name} applies to signed-in users only`);
  console.log('PASS: anon has no table or column privileges; authenticated reads profile columns except suspension fields, updates two, owns tests, reads runs');

  const functions = (await client.query(`SELECT p.proname, p.prosecdef, p.proconfig,
      has_function_privilege('anon', p.oid, 'EXECUTE') AS anon,
      has_function_privilege('authenticated', p.oid, 'EXECUTE') AS authenticated,
      has_function_privilege('service_role', p.oid, 'EXECUTE') AS service_role
    FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'public' ORDER BY p.proname`)).rows;
  assert.equal(functions.length, 34);
  for (const fn of functions) {
    assert.equal(fn.anon, false, `anon cannot execute ${fn.proname}`);
    assert.equal(fn.authenticated, fn.proname === 'get_runs_dashboard', `authenticated execute on ${fn.proname}`);
    assert.equal(fn.service_role, true, `service_role executes ${fn.proname}`);
    assert.ok((fn.proconfig || []).some(setting => setting.startsWith('search_path=')), `${fn.proname} pins its search path`);
  }
  assert.deepEqual(functions.filter(fn => fn.prosecdef).map(fn => fn.proname), SECURITY_DEFINER,
    'Only trigger helpers, the sign-up grant and audit pruning run with owner rights');
  console.log('PASS: 34 functions pin search_path; only get_runs_dashboard is callable by signed-in users; 8 reviewed SECURITY DEFINER functions');

  await client.query('BEGIN');
  try {
    await client.query(`CREATE TABLE public.zz_privilege_probe (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, note text);
      CREATE SEQUENCE public.zz_privilege_probe_seq;
      CREATE FUNCTION public.zz_privilege_probe_fn() RETURNS integer LANGUAGE sql AS 'SELECT 1';`);
    const { rows: [probe] } = await client.query(`SELECT
      has_table_privilege('anon', 'public.zz_privilege_probe', 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN') AS anon_table,
      has_table_privilege('authenticated', 'public.zz_privilege_probe', 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN') AS auth_table,
      has_sequence_privilege('anon', 'public.zz_privilege_probe_seq', 'USAGE,SELECT,UPDATE') AS anon_sequence,
      has_sequence_privilege('authenticated', 'public.zz_privilege_probe_seq', 'USAGE,SELECT,UPDATE') AS auth_sequence,
      has_sequence_privilege('authenticated', pg_get_serial_sequence('public.zz_privilege_probe', 'id'), 'USAGE,SELECT,UPDATE') AS auth_identity,
      has_function_privilege('anon', 'public.zz_privilege_probe_fn()', 'EXECUTE') AS anon_function,
      has_function_privilege('authenticated', 'public.zz_privilege_probe_fn()', 'EXECUTE') AS auth_function,
      has_table_privilege('service_role', 'public.zz_privilege_probe', 'SELECT') AS service_table`);
    assert.deepEqual(probe, { anon_table: false, auth_table: false, anon_sequence: false, auth_sequence: false,
      auth_identity: false, anon_function: false, auth_function: false, service_table: true },
      'Objects created after the baseline are not exposed to browser roles');
  } finally {
    await client.query('ROLLBACK');
  }
  console.log('PASS: default privileges keep later tables, sequences and functions away from anon and authenticated');

  const before = await snapshot(client);
  await client.query('BEGIN');
  try {
    const owner = await createUser(client);
    await createSavedTest(client, owner);
    for (const file of await migrationFiles()) await client.query(await readFile(file, 'utf8'));
    assert.deepEqual(await snapshot(client), before, 'Applying the migrations again leaves the schema unchanged');
    assert.equal((await client.query('SELECT count(*)::int AS n FROM public.tests WHERE user_id = $1', [owner])).rows[0].n, 1,
      'Applying the migrations again keeps existing rows');
  } finally {
    await client.query('ROLLBACK');
  }
  console.log('PASS: migrations can be applied again without changing schema, grants, settings or rows');
}
