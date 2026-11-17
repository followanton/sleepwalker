import assert from 'node:assert/strict';

export async function testPermissions(client) {
  const functions = [
    'create_visibility_run_queue', 'claim_visibility_probes', 'complete_visibility_probe',
    'claim_content_runs', 'grant_admin_credits', 'get_usage_credit_summary',
    'record_credit_settlement', 'apply_credit_settlement', 'reconcile_credit_settlements',
    'complete_owned_content_run', 'expire_exhausted_visibility_probes',
    'cancel_visibility_run', 'reserve_one_off_action_credits',
    'refresh_saved_test_summary', 'claim_due_scheduled_test', 'start_scheduled_test_claim',
    'finish_scheduled_test_claim', 'complete_scheduled_test_claim', 'claim_saved_content_run',
  ];
  const { rows } = await client.query(`SELECT proname, prosecdef, proconfig,
      has_function_privilege('anon', p.oid, 'EXECUTE') AS anon,
      has_function_privilege('authenticated', p.oid, 'EXECUTE') AS authenticated,
      has_function_privilege('service_role', p.oid, 'EXECUTE') AS service_role
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='public' AND proname=ANY($1::text[])`, [functions]);
  assert.deepEqual(rows.map(row => row.proname).sort(), [...functions].sort(), 'Every expected function must exist exactly once');
  for (const row of rows) {
    assert.equal(row.prosecdef, false, `${row.proname} must not escalate privileges`);
    assert.ok(row.proconfig.includes('search_path=public, pg_temp'), `${row.proname} pins its search path`);
    assert.equal(row.anon, false, row.proname);
    assert.equal(row.authenticated, false, row.proname);
    assert.equal(row.service_role, true, row.proname);
  }
  const guard = (await client.query(`SELECT prosecdef, proconfig,
    has_function_privilege('anon',oid,'EXECUTE') AS anon,
    has_function_privilege('authenticated',oid,'EXECUTE') AS authenticated
    FROM pg_proc WHERE oid='public.guard_active_scheduled_test_delete()'::regprocedure`)).rows[0];
  assert.equal(guard.prosecdef, true, 'The rejecting delete trigger needs private claim visibility');
  assert.ok(guard.proconfig.includes('search_path=public, pg_temp'));
  assert.equal(guard.anon, false);
  assert.equal(guard.authenticated, false);
  const tables = ['credit_grants', 'credit_ledger', 'credit_settlement_jobs', 'usage_events',
    'visibility_runs', 'visibility_probes', 'visibility_probe_results', 'content_runs', 'scheduled_test_claims',
    'action_decisions', 'api_keys', 'api_audit_events', 'mcp_tokens', 'mcp_audit_events',
    'mcp_oauth_authorization_codes', 'security_events', 'email_domain_blocklist', 'email_domain_allowlist',
    'instance_settings'];
  for (const table of tables) {
    assert.equal((await client.query('SELECT relrowsecurity FROM pg_class WHERE oid=$1::regclass', [table])).rows[0].relrowsecurity, true);
    for (const role of ['anon', 'authenticated']) {
      await client.query(`SET ROLE ${role}`);
      try {
        await assert.rejects(client.query(`SELECT * FROM public.${table}`), /permission denied/);
      } finally { await client.query('RESET ROLE'); }
    }
  }
  console.log('PASS: effective migrated function permissions, invoker/search-path safety, private data denied to browser roles');
}
