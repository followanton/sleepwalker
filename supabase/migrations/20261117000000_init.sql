-- Sleepwalker database schema for Supabase.
--
-- Creates the tables, row level security, functions and auth triggers that the
-- engine, worker, MCP server and console use, on a fresh Supabase project.
--
-- Access model: the browser roles get only what the console needs. Signed-in users
-- read their own profile (without the suspension fields) and runs, manage their own
-- saved tests within the run limits and call get_runs_dashboard. Everything else
-- goes through the engine, which uses the
-- service role. Instance-wide settings, such as the sign-up credit grant and the
-- saved test limit, live in public.instance_settings.

-- ---------------------------------------------------------------------------
-- Default privileges
-- ---------------------------------------------------------------------------

-- Objects created later in schema public stay private to the browser roles until a
-- migration grants access explicitly, and new functions are not executable by PUBLIC.
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;

-- ---------------------------------------------------------------------------
-- Shared trigger helper
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
  NEW.updated_at := now();
  RETURN NEW;
END;
$$;

-- ---------------------------------------------------------------------------
-- Instance settings
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.instance_settings (
  id boolean PRIMARY KEY DEFAULT true CHECK (id),
  signup_credit_grant numeric(12, 2) NOT NULL DEFAULT 1000000 CHECK (signup_credit_grant >= 0),
  max_tests_per_user integer DEFAULT 100 CHECK (max_tests_per_user IS NULL OR max_tests_per_user >= 0),
  updated_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO public.instance_settings (id) VALUES (true) ON CONFLICT (id) DO NOTHING;

DROP TRIGGER IF EXISTS instance_settings_set_updated_at ON public.instance_settings;
CREATE TRIGGER instance_settings_set_updated_at
BEFORE UPDATE ON public.instance_settings
FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.instance_settings ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.instance_settings FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE ON public.instance_settings TO service_role;

COMMENT ON TABLE public.instance_settings IS
  'Settings for this Sleepwalker instance (one row). Change them with SQL or the service role.';
COMMENT ON COLUMN public.instance_settings.signup_credit_grant IS
  'Credits every new user receives once after sign-up (at email confirmation when confirmations are on). 0 turns the grant off.';
COMMENT ON COLUMN public.instance_settings.max_tests_per_user IS
  'Maximum saved tests per user. NULL means no limit.';

-- ---------------------------------------------------------------------------
-- Accounts
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.profiles (
  id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
  email text NOT NULL UNIQUE,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  notify_email boolean NOT NULL DEFAULT true,
  suspended_at timestamptz,
  suspended_reason text,
  onboarding_version smallint NOT NULL DEFAULT 0 CHECK (onboarding_version >= 0)
);

CREATE INDEX IF NOT EXISTS idx_profiles_email
  ON public.profiles (email);

DROP TRIGGER IF EXISTS profiles_set_updated_at ON public.profiles;
CREATE TRIGGER profiles_set_updated_at
BEFORE UPDATE ON public.profiles
FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can view own profile" ON public.profiles;
CREATE POLICY "Users can view own profile" ON public.profiles
  FOR SELECT TO authenticated
  USING ((select auth.uid()) = id);

DROP POLICY IF EXISTS "Users can update own profile" ON public.profiles;
CREATE POLICY "Users can update own profile" ON public.profiles
  FOR UPDATE TO authenticated
  USING ((select auth.uid()) = id)
  WITH CHECK ((select auth.uid()) = id);

-- Signed-in users may read their own profile without the suspension fields, and
-- change only their notification and onboarding preferences. The email stays the
-- sign-up address, and suspension fields are backend-only. Column grants mean a
-- browser query must name its columns: select=* is refused.
REVOKE ALL ON public.profiles FROM PUBLIC, anon, authenticated, service_role;
GRANT ALL ON public.profiles TO service_role;
GRANT SELECT (id, email, created_at, updated_at, notify_email, onboarding_version)
  ON public.profiles TO authenticated;
GRANT UPDATE (notify_email, onboarding_version) ON public.profiles TO authenticated;

COMMENT ON COLUMN public.profiles.email IS
  'Sign-up email address. Alert emails go here. Not writable by users.';
COMMENT ON COLUMN public.profiles.suspended_at IS
  'When set, backend services should block this account from running engine actions. Not readable by users.';
COMMENT ON COLUMN public.profiles.suspended_reason IS
  'Internal reason for suspension. Not readable or writable by users.';
COMMENT ON COLUMN public.profiles.onboarding_version IS
  'Latest optional product onboarding completed or dismissed by the user. This field does not grant access or affect billing.';

-- Optional sign-up blocklist for disposable email domains. Empty by default; add
-- rows to email_domain_blocklist with enforced = true to reject a domain.
CREATE TABLE IF NOT EXISTS public.email_domain_blocklist (
  domain text PRIMARY KEY,
  source text NOT NULL DEFAULT 'manual',
  enforced boolean NOT NULL DEFAULT false,
  note text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT email_domain_blocklist_domain_normalized
    CHECK (domain = lower(trim(domain)) AND domain <> '' AND position('@' in domain) = 0)
);

CREATE TABLE IF NOT EXISTS public.email_domain_allowlist (
  domain text PRIMARY KEY,
  source text NOT NULL DEFAULT 'manual',
  note text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT email_domain_allowlist_domain_normalized
    CHECK (domain = lower(trim(domain)) AND domain <> '' AND position('@' in domain) = 0)
);

DROP TRIGGER IF EXISTS email_domain_blocklist_set_updated_at ON public.email_domain_blocklist;
CREATE TRIGGER email_domain_blocklist_set_updated_at
BEFORE UPDATE ON public.email_domain_blocklist
FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

DROP TRIGGER IF EXISTS email_domain_allowlist_set_updated_at ON public.email_domain_allowlist;
CREATE TRIGGER email_domain_allowlist_set_updated_at
BEFORE UPDATE ON public.email_domain_allowlist
FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.email_domain_blocklist ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.email_domain_allowlist ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.email_domain_blocklist FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON public.email_domain_allowlist FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.email_domain_blocklist TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.email_domain_allowlist TO service_role;

-- ---------------------------------------------------------------------------
-- Saved tests and their runs
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.tests (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  name text NOT NULL,
  url text NOT NULL,
  rule text,
  extraction_mode text NOT NULL DEFAULT 'ssr'
    CHECK (extraction_mode IN ('ssr', 'csr', 'headers', 'sitemaps', 'full')),
  schedule text CHECK (schedule IS NULL OR schedule IN ('daily', 'weekly')),
  status text NOT NULL DEFAULT 'idle' CHECK (status IN (
    'idle', 'running', 'pass', 'fail', 'strong', 'good', 'average', 'weak', 'critical',
    'completed', 'denied', 'site_error'
  )),
  last_run timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  notify boolean NOT NULL DEFAULT true,
  test_type text NOT NULL DEFAULT 'technical_monitoring',
  alert_threshold integer,
  brand_name text,
  prompts jsonb,
  ai_platforms text DEFAULT 'perplexity',
  competitors text[],
  tags text[],
  language text DEFAULT 'en',
  country text DEFAULT 'US',
  ai_models jsonb
);

CREATE INDEX IF NOT EXISTS idx_tests_status
  ON public.tests (status);
CREATE INDEX IF NOT EXISTS idx_tests_user_id
  ON public.tests (user_id);
CREATE INDEX IF NOT EXISTS tests_schedule_due_idx
  ON public.tests (last_run, created_at, id)
  WHERE schedule IN ('daily', 'weekly') AND test_type IN ('content_intelligence', 'ai_citations');

ALTER TABLE public.tests ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can view own tests" ON public.tests;
CREATE POLICY "Users can view own tests" ON public.tests
  FOR SELECT TO authenticated
  USING ((select auth.uid()) = user_id);

DROP POLICY IF EXISTS "Users can insert own tests" ON public.tests;
CREATE POLICY "Users can insert own tests" ON public.tests
  FOR INSERT TO authenticated
  WITH CHECK ((select auth.uid()) = user_id);

DROP POLICY IF EXISTS "Users can update own tests" ON public.tests;
CREATE POLICY "Users can update own tests" ON public.tests
  FOR UPDATE TO authenticated
  USING ((select auth.uid()) = user_id)
  WITH CHECK ((select auth.uid()) = user_id);

DROP POLICY IF EXISTS "Users can delete own tests" ON public.tests;
CREATE POLICY "Users can delete own tests" ON public.tests
  FOR DELETE TO authenticated
  USING ((select auth.uid()) = user_id);

REVOKE ALL ON public.tests FROM PUBLIC, anon, authenticated, service_role;
GRANT ALL ON public.tests TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.tests TO authenticated;

COMMENT ON COLUMN public.tests.ai_models IS
  'Per-platform AI model overrides for ai_citations tests, e.g. {"perplexity": "sonar-pro"}. NULL = catalog defaults. Allowed ids come from sleepwalker/ac_models.py.';

CREATE TABLE IF NOT EXISTS public.runs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  test_id uuid NOT NULL REFERENCES public.tests(id) ON DELETE CASCADE,
  user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  status text NOT NULL CHECK (status IN (
    'idle', 'running', 'pass', 'fail', 'strong', 'good', 'average', 'weak', 'critical',
    'completed', 'denied', 'site_error'
  )),
  explanation text,
  run_id text,
  run_dir text,
  engine_mode text,
  url text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  rule text,
  ca_result jsonb,
  overall_score integer,
  overall_band text
);

CREATE INDEX IF NOT EXISTS idx_runs_created_at
  ON public.runs (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_runs_test_id
  ON public.runs (test_id);
CREATE INDEX IF NOT EXISTS idx_runs_user_id
  ON public.runs (user_id);
CREATE INDEX IF NOT EXISTS runs_content_billing_action_idx
  ON public.runs ((ca_result #>> '{mcp,billing,action_decision_id}'))
  WHERE ca_result #>> '{mcp,billing,action_decision_id}' IS NOT NULL;
CREATE INDEX IF NOT EXISTS runs_saved_content_claim_idx
  ON public.runs (created_at, id)
  WHERE status IN ('queued', 'running');

ALTER TABLE public.runs ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can view own runs" ON public.runs;
CREATE POLICY "Users can view own runs" ON public.runs
  FOR SELECT TO authenticated
  USING (
    test_id IN (
      SELECT tests.id
      FROM public.tests
      WHERE tests.user_id = (select auth.uid())
    )
  );

-- Runs are written by the engine only; the console reads them.
REVOKE ALL ON public.runs FROM PUBLIC, anon, authenticated, service_role;
GRANT ALL ON public.runs TO service_role;
GRANT SELECT ON public.runs TO authenticated;

-- ---------------------------------------------------------------------------
-- Security events
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.security_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  event_type text NOT NULL,
  severity text NOT NULL DEFAULT 'warning',
  user_id uuid REFERENCES public.profiles(id) ON DELETE SET NULL,
  email text,
  test_id uuid REFERENCES public.tests(id) ON DELETE SET NULL,
  url text,
  ip_address text,
  user_agent text,
  reason text,
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS security_events_created_at_idx
  ON public.security_events (created_at DESC);
CREATE INDEX IF NOT EXISTS security_events_event_type_idx
  ON public.security_events (event_type, created_at DESC);
CREATE INDEX IF NOT EXISTS security_events_user_id_idx
  ON public.security_events (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_security_events_test_id
  ON public.security_events (test_id);

ALTER TABLE public.security_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.security_events FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT ON public.security_events TO service_role;

-- ---------------------------------------------------------------------------
-- MCP tokens, OAuth codes, API keys and audit trails
-- ---------------------------------------------------------------------------

-- Raw tokens, codes and keys are shown once by the backend and never stored; only
-- SHA-256 hashes are kept.
CREATE TABLE IF NOT EXISTS public.mcp_tokens (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
  token_prefix text NOT NULL,
  token_hash text NOT NULL UNIQUE,
  scopes text[] NOT NULL DEFAULT ARRAY['tests:read', 'runs:read'],
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked')),
  created_at timestamptz NOT NULL DEFAULT now(),
  last_used_at timestamptz,
  expires_at timestamptz,
  revoked_at timestamptz
);

CREATE INDEX IF NOT EXISTS mcp_tokens_user_created_idx
  ON public.mcp_tokens (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS mcp_tokens_hash_idx
  ON public.mcp_tokens (token_hash);
CREATE INDEX IF NOT EXISTS mcp_tokens_active_idx
  ON public.mcp_tokens (user_id, status)
  WHERE status = 'active' AND revoked_at IS NULL;

ALTER TABLE public.mcp_tokens ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.mcp_tokens FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE ON public.mcp_tokens TO service_role;

COMMENT ON TABLE public.mcp_tokens IS
  'Hashed, revocable per-user tokens for MCP access. Raw token values are never stored.';
COMMENT ON COLUMN public.mcp_tokens.token_prefix IS
  'Non-secret display hint such as sw_mcp_live_abcdefgh.';
COMMENT ON COLUMN public.mcp_tokens.token_hash IS
  'SHA-256 hash of the full raw token, prefixed with sha256:.';

CREATE TABLE IF NOT EXISTS public.mcp_audit_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  token_id uuid REFERENCES public.mcp_tokens(id) ON DELETE SET NULL,
  user_id uuid REFERENCES public.profiles(id) ON DELETE SET NULL,
  tool_name text NOT NULL,
  success boolean NOT NULL DEFAULT false,
  error_code text,
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS mcp_audit_events_user_created_idx
  ON public.mcp_audit_events (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS mcp_audit_events_token_created_idx
  ON public.mcp_audit_events (token_id, created_at DESC);
CREATE INDEX IF NOT EXISTS mcp_audit_events_tool_created_idx
  ON public.mcp_audit_events (tool_name, created_at DESC);

ALTER TABLE public.mcp_audit_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.mcp_audit_events FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT ON public.mcp_audit_events TO service_role;

COMMENT ON TABLE public.mcp_audit_events IS
  'Append-only audit trail for MCP tool calls; no raw tokens or large response bodies. Old rows are removed by prune_audit_events.';

CREATE TABLE IF NOT EXISTS public.mcp_oauth_authorization_codes (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code_hash text NOT NULL UNIQUE,
  user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 120),
  scopes text[] NOT NULL DEFAULT ARRAY['tests:read', 'runs:read'],
  redirect_uri text NOT NULL,
  client_id text NOT NULL,
  resource text NOT NULL,
  code_challenge text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  consumed_at timestamptz
);

CREATE INDEX IF NOT EXISTS mcp_oauth_authorization_codes_hash_idx
  ON public.mcp_oauth_authorization_codes (code_hash);
CREATE INDEX IF NOT EXISTS mcp_oauth_authorization_codes_expires_idx
  ON public.mcp_oauth_authorization_codes (expires_at);
CREATE INDEX IF NOT EXISTS mcp_oauth_authorization_codes_user_created_idx
  ON public.mcp_oauth_authorization_codes (user_id, created_at DESC);

ALTER TABLE public.mcp_oauth_authorization_codes ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.mcp_oauth_authorization_codes FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.mcp_oauth_authorization_codes TO service_role;

COMMENT ON TABLE public.mcp_oauth_authorization_codes IS
  'Hashed, short-lived one-time OAuth authorization codes for MCP connector sign-in.';
COMMENT ON COLUMN public.mcp_oauth_authorization_codes.code_hash IS
  'SHA-256 hash of the raw OAuth authorization code. Raw codes are never stored.';

CREATE TABLE IF NOT EXISTS public.api_keys (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
  key_prefix text NOT NULL,
  key_hash text NOT NULL UNIQUE,
  scopes text[] NOT NULL DEFAULT ARRAY['runs:read'],
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked')),
  created_at timestamptz NOT NULL DEFAULT now(),
  last_used_at timestamptz,
  expires_at timestamptz,
  revoked_at timestamptz
);

CREATE INDEX IF NOT EXISTS api_keys_user_created_idx
  ON public.api_keys (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS api_keys_hash_idx
  ON public.api_keys (key_hash);
CREATE INDEX IF NOT EXISTS api_keys_active_idx
  ON public.api_keys (user_id, status)
  WHERE status = 'active' AND revoked_at IS NULL;

ALTER TABLE public.api_keys ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.api_keys FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE ON public.api_keys TO service_role;

COMMENT ON TABLE public.api_keys IS
  'Hashed, revocable per-user API keys for the Sleepwalker API. Raw key values are never stored.';
COMMENT ON COLUMN public.api_keys.key_prefix IS
  'Non-secret display hint such as sw_api_live_abcdefgh.';
COMMENT ON COLUMN public.api_keys.key_hash IS
  'SHA-256 hash of the full raw API key, prefixed with sha256:.';

CREATE TABLE IF NOT EXISTS public.api_audit_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  key_id uuid REFERENCES public.api_keys(id) ON DELETE SET NULL,
  user_id uuid REFERENCES public.profiles(id) ON DELETE SET NULL,
  endpoint text NOT NULL,
  method text,
  success boolean NOT NULL DEFAULT false,
  error_code text,
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS api_audit_events_user_created_idx
  ON public.api_audit_events (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS api_audit_events_key_created_idx
  ON public.api_audit_events (key_id, created_at DESC);
CREATE INDEX IF NOT EXISTS api_audit_events_endpoint_created_idx
  ON public.api_audit_events (endpoint, created_at DESC);

ALTER TABLE public.api_audit_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.api_audit_events FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT ON public.api_audit_events TO service_role;

COMMENT ON TABLE public.api_audit_events IS
  'Append-only audit trail for Sleepwalker API calls; no raw keys or large response bodies. Old rows are removed by prune_audit_events.';

-- ---------------------------------------------------------------------------
-- Governed actions and the credit ledger
-- ---------------------------------------------------------------------------

-- Credits meter usage. Every user receives the instance sign-up grant, and engine
-- actions reserve credits before work and settle or release them afterwards.
-- Client roles cannot read or write any of these tables.
CREATE TABLE IF NOT EXISTS public.action_decisions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  action_name text NOT NULL,
  actor_type text NOT NULL CHECK (actor_type IN (
    'dashboard_user',
    'mcp_token',
    'oauth_mcp_token',
    'api_key',
    'cli_key',
    'scheduler',
    'system'
  )),
  actor_id text,
  source text NOT NULL CHECK (source IN ('dashboard', 'api', 'mcp', 'cli', 'scheduler', 'system')),
  user_id uuid REFERENCES public.profiles(id) ON DELETE SET NULL,
  allowed boolean NOT NULL DEFAULT false,
  reason text,
  required_scope text,
  estimated_credits numeric(12, 2) NOT NULL DEFAULT 0 CHECK (estimated_credits >= 0),
  reserved_credit_ledger_id uuid,
  limits_applied jsonb NOT NULL DEFAULT '{}'::jsonb,
  requested_work jsonb NOT NULL DEFAULT '{}'::jsonb,
  resource_type text,
  resource_id text,
  idempotency_key text,
  audit_id uuid,
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS action_decisions_user_created_idx
  ON public.action_decisions (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS action_decisions_action_created_idx
  ON public.action_decisions (action_name, created_at DESC);
CREATE INDEX IF NOT EXISTS action_decisions_user_source_idempotency_idx
  ON public.action_decisions (user_id, source, idempotency_key)
  WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_action_decisions_reserved_credit_ledger_id
  ON public.action_decisions (reserved_credit_ledger_id);

ALTER TABLE public.action_decisions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.action_decisions FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE ON public.action_decisions TO service_role;

COMMENT ON TABLE public.action_decisions IS
  'Backend-only persisted decisions for governed Sleepwalker actions.';

CREATE TABLE IF NOT EXISTS public.credit_grants (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  source text NOT NULL,
  credit_units numeric(12, 2) NOT NULL CHECK (credit_units > 0),
  remaining_credit_units numeric(12, 2) NOT NULL CHECK (
    remaining_credit_units >= 0
    AND remaining_credit_units <= credit_units
  ),
  expires_at timestamptz,
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
  CONSTRAINT credit_grants_source_check CHECK (source IN (
    'subscription',
    'admin',
    'promo',
    'refund',
    'migration',
    'system',
    'purchase',
    'signup'
  ))
);

CREATE INDEX IF NOT EXISTS credit_grants_user_created_idx
  ON public.credit_grants (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS credit_grants_user_active_idx
  ON public.credit_grants (user_id, expires_at)
  WHERE remaining_credit_units > 0;

DROP TRIGGER IF EXISTS credit_grants_set_updated_at ON public.credit_grants;
CREATE TRIGGER credit_grants_set_updated_at
BEFORE UPDATE ON public.credit_grants
FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.credit_grants ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.credit_grants FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE ON public.credit_grants TO service_role;

COMMENT ON TABLE public.credit_grants IS
  'Backend-only credit allocations: the sign-up grant and manual grants from grant_admin_credits.';

CREATE TABLE IF NOT EXISTS public.credit_ledger (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  grant_id uuid REFERENCES public.credit_grants(id) ON DELETE SET NULL,
  action_decision_id uuid REFERENCES public.action_decisions(id) ON DELETE SET NULL,
  usage_event_id uuid,
  run_id uuid,
  action_name text,
  entry_type text NOT NULL CHECK (entry_type IN (
    'grant',
    'reservation',
    'settlement',
    'refund',
    'release',
    'expiration',
    'adjustment'
  )),
  credit_units numeric(12, 2) NOT NULL,
  reservation_id uuid,
  status text NOT NULL DEFAULT 'posted' CHECK (status IN ('posted', 'pending', 'settled', 'released', 'void')),
  idempotency_key text,
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS credit_ledger_user_created_idx
  ON public.credit_ledger (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS credit_ledger_reservation_idx
  ON public.credit_ledger (reservation_id);
CREATE UNIQUE INDEX IF NOT EXISTS credit_ledger_user_idempotency_idx
  ON public.credit_ledger (user_id, idempotency_key)
  WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_credit_ledger_action_decision_id
  ON public.credit_ledger (action_decision_id);
CREATE INDEX IF NOT EXISTS idx_credit_ledger_grant_id
  ON public.credit_ledger (grant_id);
CREATE INDEX IF NOT EXISTS idx_credit_ledger_usage_event_id
  ON public.credit_ledger (usage_event_id);
CREATE INDEX IF NOT EXISTS idx_credit_ledger_run_id
  ON public.credit_ledger (run_id);

ALTER TABLE public.credit_ledger ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.credit_ledger FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE ON public.credit_ledger TO service_role;

COMMENT ON TABLE public.credit_ledger IS
  'Backend-only credit grants, reservations, settlements, releases, refunds and adjustments.';

CREATE TABLE IF NOT EXISTS public.usage_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  source text NOT NULL CHECK (source IN ('dashboard', 'api', 'mcp', 'cli', 'scheduler', 'system')),
  actor_type text NOT NULL CHECK (actor_type IN (
    'dashboard_user',
    'mcp_token',
    'oauth_mcp_token',
    'api_key',
    'cli_key',
    'scheduler',
    'system'
  )),
  actor_token_id text,
  action_name text NOT NULL,
  resource_type text,
  resource_id text,
  action_decision_id uuid REFERENCES public.action_decisions(id) ON DELETE SET NULL,
  run_id uuid,
  test_id uuid REFERENCES public.tests(id) ON DELETE SET NULL,
  event_type text NOT NULL,
  raw_units numeric(12, 2) NOT NULL DEFAULT 0 CHECK (raw_units >= 0),
  credit_units numeric(12, 2) NOT NULL DEFAULT 0 CHECK (credit_units >= 0),
  provider text,
  platform text,
  model text,
  prompt_count integer NOT NULL DEFAULT 0 CHECK (prompt_count >= 0),
  probe_count integer NOT NULL DEFAULT 0 CHECK (probe_count >= 0),
  status text NOT NULL CHECK (status IN ('estimated', 'reserved', 'settled', 'refunded', 'released', 'failed')),
  idempotency_key text,
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS usage_events_user_created_idx
  ON public.usage_events (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS usage_events_action_created_idx
  ON public.usage_events (action_name, created_at DESC);
CREATE INDEX IF NOT EXISTS usage_events_run_idx
  ON public.usage_events (run_id);
CREATE UNIQUE INDEX IF NOT EXISTS usage_events_user_idempotency_idx
  ON public.usage_events (user_id, idempotency_key)
  WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_usage_events_action_decision_id
  ON public.usage_events (action_decision_id);
CREATE INDEX IF NOT EXISTS idx_usage_events_test_id
  ON public.usage_events (test_id);

ALTER TABLE public.usage_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.usage_events FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE ON public.usage_events TO service_role;

COMMENT ON TABLE public.usage_events IS
  'Backend-only metering events for dashboard, API, MCP, CLI, scheduler and system actions.';

-- Settlement instructions recorded atomically with a terminal result, applied by
-- apply_credit_settlement and retried by reconcile_credit_settlements.
CREATE TABLE IF NOT EXISTS public.credit_settlement_jobs (
  resource_type text NOT NULL CHECK (resource_type IN ('content_run', 'one_off_action')),
  resource_id uuid NOT NULL,
  user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  terminal_status text NOT NULL CHECK (terminal_status IN ('completed', 'released')),
  settled_credits numeric(12, 2) NOT NULL CHECK (settled_credits >= 0 AND settled_credits < 'Infinity'::numeric),
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
  result jsonb,
  attempts integer NOT NULL DEFAULT 0,
  last_error text,
  next_attempt_at timestamptz NOT NULL DEFAULT now(),
  created_at timestamptz NOT NULL DEFAULT now(),
  completed_at timestamptz,
  PRIMARY KEY (resource_type, resource_id),
  CHECK (terminal_status = 'completed' OR settled_credits = 0)
);

CREATE INDEX IF NOT EXISTS credit_settlement_jobs_pending_idx
  ON public.credit_settlement_jobs (next_attempt_at, created_at)
  WHERE completed_at IS NULL;

ALTER TABLE public.credit_settlement_jobs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.credit_settlement_jobs FROM PUBLIC, anon, authenticated, service_role;
GRANT ALL ON public.credit_settlement_jobs TO service_role;

-- ---------------------------------------------------------------------------
-- AI Visibility runs, probes and results
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.visibility_runs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  started_at timestamptz,
  completed_at timestamptz,
  user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  test_id uuid REFERENCES public.tests(id) ON DELETE SET NULL,
  action_decision_id uuid REFERENCES public.action_decisions(id) ON DELETE SET NULL,
  source text NOT NULL CHECK (source IN ('dashboard', 'api', 'mcp', 'cli', 'scheduler', 'system')),
  created_by_actor_type text NOT NULL CHECK (created_by_actor_type IN (
    'dashboard_user',
    'mcp_token',
    'oauth_mcp_token',
    'api_key',
    'cli_key',
    'scheduler',
    'system'
  )),
  created_by_actor_id text,
  status text NOT NULL DEFAULT 'queued' CHECK (status IN (
    'queued',
    'running',
    'completed',
    'partially_completed',
    'failed',
    'cancelled'
  )),
  url text NOT NULL,
  target_entity text NOT NULL,
  competitors text[] NOT NULL DEFAULT ARRAY[]::text[],
  language text NOT NULL DEFAULT 'en',
  country text NOT NULL DEFAULT 'US',
  requested_probe_count integer NOT NULL DEFAULT 0 CHECK (requested_probe_count >= 0),
  queued_probe_count integer NOT NULL DEFAULT 0 CHECK (queued_probe_count >= 0),
  running_probe_count integer NOT NULL DEFAULT 0 CHECK (running_probe_count >= 0),
  succeeded_probe_count integer NOT NULL DEFAULT 0 CHECK (succeeded_probe_count >= 0),
  errored_probe_count integer NOT NULL DEFAULT 0 CHECK (errored_probe_count >= 0),
  cancelled_probe_count integer NOT NULL DEFAULT 0 CHECK (cancelled_probe_count >= 0),
  estimated_credits numeric(12, 2) NOT NULL DEFAULT 0 CHECK (estimated_credits >= 0),
  reserved_credits numeric(12, 2) NOT NULL DEFAULT 0 CHECK (reserved_credits >= 0),
  settled_credits numeric(12, 2) NOT NULL DEFAULT 0 CHECK (settled_credits >= 0),
  idempotency_key text,
  compatibility_ca_result jsonb,
  summary jsonb NOT NULL DEFAULT '{}'::jsonb,
  error_code text,
  error_message text,
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS visibility_runs_user_created_idx
  ON public.visibility_runs (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS visibility_runs_test_created_idx
  ON public.visibility_runs (test_id, created_at DESC);
CREATE INDEX IF NOT EXISTS visibility_runs_user_status_idx
  ON public.visibility_runs (user_id, status);
CREATE UNIQUE INDEX IF NOT EXISTS visibility_runs_user_source_idempotency_idx
  ON public.visibility_runs (user_id, source, idempotency_key)
  WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_visibility_runs_action_decision_id
  ON public.visibility_runs (action_decision_id);

DROP TRIGGER IF EXISTS visibility_runs_set_updated_at ON public.visibility_runs;
CREATE TRIGGER visibility_runs_set_updated_at
BEFORE UPDATE ON public.visibility_runs
FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.visibility_runs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.visibility_runs FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE ON public.visibility_runs TO service_role;

COMMENT ON TABLE public.visibility_runs IS
  'One AI Visibility run: a set of probes for one target, queued and executed by workers.';

CREATE TABLE IF NOT EXISTS public.visibility_probes (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  started_at timestamptz,
  completed_at timestamptz,
  lease_expires_at timestamptz,
  user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  run_id uuid NOT NULL REFERENCES public.visibility_runs(id) ON DELETE CASCADE,
  ordinal integer NOT NULL CHECK (ordinal >= 0),
  prompt text NOT NULL CHECK (char_length(prompt) BETWEEN 1 AND 2000),
  platform text NOT NULL,
  model text,
  language text NOT NULL DEFAULT 'en',
  country text NOT NULL DEFAULT 'US',
  target_entity text NOT NULL,
  target_url text NOT NULL,
  status text NOT NULL DEFAULT 'queued' CHECK (status IN (
    'queued',
    'running',
    'succeeded',
    'errored',
    'timed_out',
    'cancelled'
  )),
  worker_id text,
  attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
  reserved_credits numeric(12, 2) NOT NULL DEFAULT 0 CHECK (reserved_credits >= 0),
  settled_credits numeric(12, 2) NOT NULL DEFAULT 0 CHECK (settled_credits >= 0),
  provider_request_id text,
  error_code text,
  error_message text,
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE UNIQUE INDEX IF NOT EXISTS visibility_probes_run_ordinal_idx
  ON public.visibility_probes (run_id, ordinal);
CREATE INDEX IF NOT EXISTS visibility_probes_run_status_idx
  ON public.visibility_probes (run_id, status);
CREATE INDEX IF NOT EXISTS visibility_probes_user_created_idx
  ON public.visibility_probes (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS visibility_probes_platform_status_idx
  ON public.visibility_probes (platform, status);
CREATE INDEX IF NOT EXISTS visibility_probes_claim_idx
  ON public.visibility_probes (status, platform, lease_expires_at, created_at)
  WHERE status IN ('queued', 'running');

DROP TRIGGER IF EXISTS visibility_probes_set_updated_at ON public.visibility_probes;
CREATE TRIGGER visibility_probes_set_updated_at
BEFORE UPDATE ON public.visibility_probes
FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.visibility_probes ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.visibility_probes FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE ON public.visibility_probes TO service_role;

COMMENT ON TABLE public.visibility_probes IS
  'Atomic AI Visibility work item: prompt + platform + model + locale + target entity.';

CREATE TABLE IF NOT EXISTS public.visibility_probe_results (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  run_id uuid NOT NULL REFERENCES public.visibility_runs(id) ON DELETE CASCADE,
  probe_id uuid NOT NULL REFERENCES public.visibility_probes(id) ON DELETE CASCADE,
  platform text NOT NULL,
  model text,
  prompt text NOT NULL,
  response_text text,
  response_excerpt text,
  citations jsonb NOT NULL DEFAULT '[]'::jsonb,
  body_mentions jsonb NOT NULL DEFAULT '{}'::jsonb,
  citation_mentions jsonb NOT NULL DEFAULT '{}'::jsonb,
  competitor_mentions jsonb NOT NULL DEFAULT '{}'::jsonb,
  mentioned boolean NOT NULL DEFAULT false,
  tokens_used integer NOT NULL DEFAULT 0 CHECK (tokens_used >= 0),
  latency_ms integer CHECK (latency_ms IS NULL OR latency_ms >= 0),
  error_code text,
  error_message text,
  provider_metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE UNIQUE INDEX IF NOT EXISTS visibility_probe_results_probe_idx
  ON public.visibility_probe_results (probe_id);
CREATE INDEX IF NOT EXISTS visibility_probe_results_run_created_idx
  ON public.visibility_probe_results (run_id, created_at);
CREATE INDEX IF NOT EXISTS visibility_probe_results_user_created_idx
  ON public.visibility_probe_results (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS visibility_probe_results_platform_idx
  ON public.visibility_probe_results (run_id, platform);

ALTER TABLE public.visibility_probe_results ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.visibility_probe_results FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE ON public.visibility_probe_results TO service_role;

COMMENT ON TABLE public.visibility_probe_results IS
  'One provider response or error for a visibility probe. Raw responses are backend-scoped.';

-- Foreign keys between the ledger, usage events and runs, added once all tables exist.
ALTER TABLE public.action_decisions DROP CONSTRAINT IF EXISTS action_decisions_reserved_credit_ledger_fk;
ALTER TABLE public.action_decisions ADD CONSTRAINT action_decisions_reserved_credit_ledger_fk
  FOREIGN KEY (reserved_credit_ledger_id) REFERENCES public.credit_ledger(id) ON DELETE SET NULL;
ALTER TABLE public.credit_ledger DROP CONSTRAINT IF EXISTS credit_ledger_usage_event_fk;
ALTER TABLE public.credit_ledger ADD CONSTRAINT credit_ledger_usage_event_fk
  FOREIGN KEY (usage_event_id) REFERENCES public.usage_events(id) ON DELETE SET NULL;
ALTER TABLE public.credit_ledger DROP CONSTRAINT IF EXISTS credit_ledger_visibility_run_fk;
ALTER TABLE public.credit_ledger ADD CONSTRAINT credit_ledger_visibility_run_fk
  FOREIGN KEY (run_id) REFERENCES public.visibility_runs(id) ON DELETE SET NULL;
ALTER TABLE public.usage_events DROP CONSTRAINT IF EXISTS usage_events_visibility_run_fk;
ALTER TABLE public.usage_events ADD CONSTRAINT usage_events_visibility_run_fk
  FOREIGN KEY (run_id) REFERENCES public.visibility_runs(id) ON DELETE SET NULL;

-- ---------------------------------------------------------------------------
-- Content Intelligence runs
-- ---------------------------------------------------------------------------

-- Direct-URL runs from the API, MCP and CLI. Saved dashboard tests keep their runs
-- in public.runs.
CREATE TABLE IF NOT EXISTS public.content_runs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  started_at timestamptz,
  completed_at timestamptz,
  user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  test_id uuid REFERENCES public.tests(id) ON DELETE SET NULL,
  action_decision_id uuid REFERENCES public.action_decisions(id) ON DELETE SET NULL,
  source text NOT NULL CHECK (source IN ('dashboard', 'api', 'mcp', 'cli', 'scheduler', 'system')),
  created_by_actor_type text NOT NULL CHECK (created_by_actor_type IN (
    'dashboard_user',
    'mcp_token',
    'oauth_mcp_token',
    'api_key',
    'cli_key',
    'scheduler',
    'system'
  )),
  created_by_actor_id text,
  status text NOT NULL DEFAULT 'queued' CHECK (status IN (
    'queued',
    'running',
    'completed',
    'failed',
    'cancelled'
  )),
  url text NOT NULL,
  language text NOT NULL DEFAULT 'en',
  country text NOT NULL DEFAULT 'US',
  analysis_depth text NOT NULL DEFAULT 'full' CHECK (analysis_depth IN ('score', 'full')),
  extraction_mode text NOT NULL DEFAULT 'ssr',
  overall_score integer CHECK (overall_score IS NULL OR (overall_score >= 0 AND overall_score <= 100)),
  overall_band text,
  explanation text,
  ca_result jsonb NOT NULL DEFAULT '{}'::jsonb,
  estimated_credits numeric(12, 2) NOT NULL DEFAULT 0 CHECK (estimated_credits >= 0),
  reserved_credits numeric(12, 2) NOT NULL DEFAULT 0 CHECK (reserved_credits >= 0),
  settled_credits numeric(12, 2) NOT NULL DEFAULT 0 CHECK (settled_credits >= 0),
  idempotency_key text,
  worker_id text,
  lease_expires_at timestamptz,
  error_code text,
  error_message text,
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS content_runs_user_created_idx
  ON public.content_runs (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS content_runs_test_created_idx
  ON public.content_runs (test_id, created_at DESC);
CREATE INDEX IF NOT EXISTS content_runs_user_status_idx
  ON public.content_runs (user_id, status);
CREATE INDEX IF NOT EXISTS content_runs_worker_claim_idx
  ON public.content_runs (status, lease_expires_at, created_at)
  WHERE status IN ('queued', 'running');
CREATE UNIQUE INDEX IF NOT EXISTS content_runs_user_source_idempotency_idx
  ON public.content_runs (user_id, source, idempotency_key)
  WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_content_runs_action_decision_id
  ON public.content_runs (action_decision_id);

DROP TRIGGER IF EXISTS content_runs_set_updated_at ON public.content_runs;
CREATE TRIGGER content_runs_set_updated_at
BEFORE UPDATE ON public.content_runs
FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.content_runs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.content_runs FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE ON public.content_runs TO service_role;

COMMENT ON TABLE public.content_runs IS
  'Backend-only standalone Content Intelligence runs for direct URL API/MCP/CLI/dashboard activity.';

-- ---------------------------------------------------------------------------
-- Scheduler claims
-- ---------------------------------------------------------------------------

-- One active occurrence per saved test. Interrupted paid work is held, never
-- automatically reclaimed. Completed accounting stays in the settlement queue.
CREATE TABLE IF NOT EXISTS public.scheduled_test_claims (
  test_id uuid PRIMARY KEY REFERENCES public.tests(id) ON DELETE CASCADE,
  user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  claim_token uuid NOT NULL UNIQUE,
  state text NOT NULL CHECK (state IN ('claimed', 'executing', 'held', 'completed', 'skipped')),
  test_snapshot jsonb NOT NULL,
  claimed_at timestamptz NOT NULL DEFAULT now(),
  next_attempt_at timestamptz NOT NULL DEFAULT now(),
  action_decision_id uuid REFERENCES public.action_decisions(id),
  outcome jsonb,
  reason text
);

CREATE INDEX IF NOT EXISTS scheduled_test_claims_user_idx
  ON public.scheduled_test_claims (user_id);
CREATE INDEX IF NOT EXISTS scheduled_test_claims_action_idx
  ON public.scheduled_test_claims (action_decision_id)
  WHERE action_decision_id IS NOT NULL;

ALTER TABLE public.scheduled_test_claims ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.scheduled_test_claims FROM PUBLIC, anon, authenticated, service_role;
GRANT ALL ON public.scheduled_test_claims TO service_role;

-- ---------------------------------------------------------------------------
-- Sign-up: profiles, the sign-up credit grant and the disposable-domain check
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.normalize_email_domain(p_email text)
RETURNS text
LANGUAGE sql
IMMUTABLE
SET search_path = public, pg_temp
AS $$
  SELECT lower(trim(trailing '.' from trim(split_part(coalesce(p_email, ''), '@', 2))))
$$;

CREATE OR REPLACE FUNCTION public.is_email_domain_blocked(p_email text)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_domain text := public.normalize_email_domain(p_email);
BEGIN
  IF v_domain IS NULL OR v_domain = '' THEN
    RETURN false;
  END IF;

  -- Explicit allowlist always wins over imported/manual block candidates.
  IF EXISTS (SELECT 1 FROM public.email_domain_allowlist WHERE domain = v_domain) THEN
    RETURN false;
  END IF;

  RETURN EXISTS (
    SELECT 1
    FROM public.email_domain_blocklist
    WHERE domain = v_domain
      AND enforced IS TRUE
  );
END;
$$;

CREATE OR REPLACE FUNCTION public.reject_blocked_email_domain()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
  IF public.is_email_domain_blocked(NEW.email) THEN
    RAISE EXCEPTION 'Please use a business or long-term email address. Temporary email providers are not supported.'
      USING ERRCODE = '22023';
  END IF;

  RETURN NEW;
END;
$$;

-- Creates the profile if needed and grants the instance sign-up credits once per
-- user. Safe to call repeatedly and from concurrent confirmations.
CREATE OR REPLACE FUNCTION public.grant_signup_credit_balance(
  p_user_id uuid,
  p_email text,
  p_created_by text DEFAULT 'auth_verification'
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_grant_id uuid;
  v_idempotency_key text := 'signup:' || p_user_id::text;
  v_credit_units numeric(12, 2);
BEGIN
  IF p_user_id IS NULL THEN
    RAISE EXCEPTION 'p_user_id is required';
  END IF;

  INSERT INTO public.profiles (id, email)
  VALUES (p_user_id, p_email)
  ON CONFLICT (id) DO UPDATE
    SET email = EXCLUDED.email,
        updated_at = now();

  PERFORM pg_advisory_xact_lock(hashtextextended(v_idempotency_key, 0));

  IF EXISTS (
    SELECT 1
      FROM public.credit_ledger
     WHERE user_id = p_user_id
       AND idempotency_key = v_idempotency_key
  ) THEN
    RETURN;
  END IF;

  SELECT signup_credit_grant INTO v_credit_units FROM public.instance_settings WHERE id;
  IF NOT FOUND THEN
    v_credit_units := 1000000;
  END IF;

  IF v_credit_units IS NULL OR v_credit_units <= 0 THEN
    RETURN;
  END IF;

  INSERT INTO public.credit_grants (
    user_id,
    source,
    credit_units,
    remaining_credit_units,
    metadata
  )
  VALUES (
    p_user_id,
    'signup',
    v_credit_units,
    v_credit_units,
    jsonb_build_object(
      'grant_type', 'new_verified_user',
      'credit_units', v_credit_units,
      'created_by', p_created_by
    )
  )
  RETURNING id INTO v_grant_id;

  INSERT INTO public.credit_ledger (
    user_id,
    grant_id,
    action_name,
    entry_type,
    credit_units,
    status,
    idempotency_key,
    metadata
  )
  VALUES (
    p_user_id,
    v_grant_id,
    'billing.credits.signup_grant',
    'grant',
    v_credit_units,
    'posted',
    v_idempotency_key,
    jsonb_build_object(
      'grant_type', 'new_verified_user',
      'credit_units', v_credit_units,
      'created_by', p_created_by
    )
  );
END;
$$;

CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
  INSERT INTO public.profiles (id, email)
  VALUES (NEW.id, NEW.email)
  ON CONFLICT (id) DO UPDATE
    SET email = EXCLUDED.email,
        updated_at = now();

  -- OAuth and some imported users can be confirmed at insert time.
  IF NEW.email_confirmed_at IS NOT NULL OR NEW.confirmed_at IS NOT NULL THEN
    PERFORM public.grant_signup_credit_balance(NEW.id, NEW.email, 'handle_new_user');
  END IF;

  RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION public.handle_verified_user_credit_grant()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
  IF (OLD.email_confirmed_at IS NULL AND NEW.email_confirmed_at IS NOT NULL)
     OR (OLD.confirmed_at IS NULL AND NEW.confirmed_at IS NOT NULL)
  THEN
    PERFORM public.grant_signup_credit_balance(NEW.id, NEW.email, 'auth_email_confirmed');
  END IF;

  RETURN NEW;
END;
$$;

COMMENT ON FUNCTION public.grant_signup_credit_balance(uuid, text, text) IS
  'Idempotently creates the profile and grants the one-time sign-up credits set in instance_settings.signup_credit_grant.';
COMMENT ON FUNCTION public.handle_new_user() IS
  'Creates a profile for a new auth user and grants the sign-up credits when the user is already confirmed at insert time.';
COMMENT ON FUNCTION public.handle_verified_user_credit_grant() IS
  'Grants the one-time sign-up credits when an auth user becomes confirmed.';

DROP TRIGGER IF EXISTS block_disposable_email_signup ON auth.users;
CREATE TRIGGER block_disposable_email_signup
BEFORE INSERT ON auth.users
FOR EACH ROW EXECUTE FUNCTION public.reject_blocked_email_domain();

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
AFTER INSERT ON auth.users
FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();

DROP TRIGGER IF EXISTS grant_signup_credits_on_verification ON auth.users;
CREATE TRIGGER grant_signup_credits_on_verification
AFTER UPDATE OF email_confirmed_at, confirmed_at ON auth.users
FOR EACH ROW EXECUTE FUNCTION public.handle_verified_user_credit_grant();

-- ---------------------------------------------------------------------------
-- Saved test limit and the console dashboard
-- ---------------------------------------------------------------------------

-- Rejects a new saved test once its owner has instance_settings.max_tests_per_user
-- tests. Inserts for the same owner are serialized so concurrent requests cannot go
-- over the limit.
CREATE OR REPLACE FUNCTION public.enforce_saved_test_limit()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_limit integer;
  v_count integer;
BEGIN
  -- A signed-in user inserting a row for another account is rejected by row level
  -- security after this trigger. Skip the count so the error reveals nothing.
  IF auth.uid() IS NOT NULL AND NEW.user_id IS DISTINCT FROM auth.uid() THEN
    RETURN NEW;
  END IF;

  SELECT max_tests_per_user INTO v_limit FROM public.instance_settings WHERE id;
  IF NOT FOUND THEN
    v_limit := 100;
  END IF;

  IF v_limit IS NULL THEN
    RETURN NEW;
  END IF;

  PERFORM pg_advisory_xact_lock(hashtextextended('saved_tests:' || NEW.user_id::text, 0));

  SELECT count(*) INTO v_count FROM public.tests WHERE user_id = NEW.user_id;
  IF v_count >= v_limit THEN
    RAISE EXCEPTION 'saved test limit reached'
      USING DETAIL = format('Each account can keep up to %s saved tests.', v_limit),
            HINT = 'Delete a saved test before adding another one.';
  END IF;

  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS enforce_saved_test_limit ON public.tests;
CREATE TRIGGER enforce_saved_test_limit
BEFORE INSERT ON public.tests
FOR EACH ROW EXECUTE FUNCTION public.enforce_saved_test_limit();

-- Signed-in users write saved tests straight through the Data API, so the database
-- keeps prompts and competitors within the engine's action limits
-- (apps/engine/sleepwalker/actions.py): a list of at most 100 prompts of up to 500
-- characters each, and at most 10 competitor names of up to 200 characters each.
-- The engine checks the same limits again before it runs a saved test.
CREATE OR REPLACE FUNCTION public.validate_saved_test_inputs()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  v_prompt jsonb;
BEGIN
  IF NEW.prompts IS NOT NULL THEN
    IF jsonb_typeof(NEW.prompts) <> 'array' THEN
      RAISE EXCEPTION 'saved test is not valid'
        USING ERRCODE = '22023', DETAIL = 'Prompts must be a list of text.';
    END IF;
    IF jsonb_array_length(NEW.prompts) > 100 THEN
      RAISE EXCEPTION 'saved test is not valid'
        USING ERRCODE = '22023', DETAIL = 'A saved test can have at most 100 prompts.';
    END IF;
    FOR v_prompt IN SELECT value FROM jsonb_array_elements(NEW.prompts) LOOP
      IF jsonb_typeof(v_prompt) <> 'string' THEN
        RAISE EXCEPTION 'saved test is not valid'
          USING ERRCODE = '22023', DETAIL = 'Prompts must be a list of text.';
      END IF;
      IF char_length(v_prompt #>> '{}') > 500 THEN
        RAISE EXCEPTION 'saved test is not valid'
          USING ERRCODE = '22023', DETAIL = 'Each prompt can be at most 500 characters long.';
      END IF;
    END LOOP;
  END IF;

  IF NEW.competitors IS NOT NULL THEN
    IF array_ndims(NEW.competitors) > 1 THEN
      RAISE EXCEPTION 'saved test is not valid'
        USING ERRCODE = '22023', DETAIL = 'Competitors must be a list of names.';
    END IF;
    IF cardinality(NEW.competitors) > 10 THEN
      RAISE EXCEPTION 'saved test is not valid'
        USING ERRCODE = '22023', DETAIL = 'A saved test can track at most 10 competitors.';
    END IF;
    IF array_position(NEW.competitors, NULL) IS NOT NULL THEN
      RAISE EXCEPTION 'saved test is not valid'
        USING ERRCODE = '22023', DETAIL = 'Competitors must be a list of names.';
    END IF;
    IF EXISTS (SELECT 1 FROM unnest(NEW.competitors) AS c(name) WHERE char_length(c.name) > 200) THEN
      RAISE EXCEPTION 'saved test is not valid'
        USING ERRCODE = '22023', DETAIL = 'Each competitor name can be at most 200 characters long.';
    END IF;
  END IF;

  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS validate_saved_test_inputs ON public.tests;
CREATE TRIGGER validate_saved_test_inputs
BEFORE INSERT OR UPDATE OF prompts, competitors ON public.tests
FOR EACH ROW EXECUTE FUNCTION public.validate_saved_test_inputs();

CREATE OR REPLACE FUNCTION public.get_runs_dashboard(
  test_ids uuid[],
  since timestamptz
)
RETURNS TABLE(
  test_id uuid,
  created_at timestamptz,
  ca_result jsonb,
  overall_score integer,
  overall_band text
)
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public
AS $$
  SELECT
    r.test_id,
    r.created_at,
    CASE
      WHEN r.ca_result IS NULL THEN NULL
      WHEN jsonb_typeof(r.ca_result) <> 'object' THEN r.ca_result
      ELSE r.ca_result
        -- Answer text and search traces are the heavy parts of a result, and
        -- the dashboard needs neither. __has_response keeps the error check.
        || CASE
          WHEN jsonb_typeof(r.ca_result->'results') = 'array' THEN jsonb_build_object(
            'results',
            COALESCE((
              SELECT jsonb_agg(
                CASE
                  WHEN jsonb_typeof(result_element) = 'object' THEN
                    (result_element - 'response_text' - 'search_trace')
                    || jsonb_build_object(
                      '__has_response',
                      length(COALESCE(result_element->>'response_text', '')) > 0
                    )
                  ELSE result_element
                END
                ORDER BY result_ordinality
              )
              FROM jsonb_array_elements(r.ca_result->'results') WITH ORDINALITY
                AS result_items(result_element, result_ordinality)
            ), '[]'::jsonb)
          )
          ELSE '{}'::jsonb
        END
        -- Each platform block repeats its results in full. Keep the block's
        -- model and summary, leave the copies out.
        || CASE
          WHEN jsonb_typeof(r.ca_result->'platform_results') = 'object' THEN jsonb_build_object(
            'platform_results',
            COALESCE((
              SELECT jsonb_object_agg(
                platform_key,
                CASE
                  WHEN jsonb_typeof(platform_block) = 'object' THEN platform_block - 'results'
                  ELSE platform_block
                END
              )
              FROM jsonb_each(r.ca_result->'platform_results') AS platform_items(platform_key, platform_block)
            ), '{}'::jsonb)
          )
          ELSE '{}'::jsonb
        END
    END AS ca_result,
    r.overall_score,
    r.overall_band
  FROM public.runs r
  WHERE auth.uid() IS NOT NULL
    AND r.user_id = auth.uid()
    AND r.test_id = ANY(test_ids)
    AND r.created_at >= since
  ORDER BY r.created_at ASC;
$$;

COMMENT ON FUNCTION public.get_runs_dashboard(uuid[], timestamptz) IS
  'Authenticated dashboard run fetch that preserves RLS. From ca_result it strips response_text and search_trace from each result (keeping result order and adding __has_response for frontend error semantics) and leaves the per-platform result copies out of platform_results.';

-- ---------------------------------------------------------------------------
-- AI Visibility queue
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.create_visibility_run_queue(
  p_action_decision jsonb,
  p_visibility_run jsonb,
  p_visibility_probes jsonb,
  p_usage_event jsonb
)
RETURNS jsonb
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  v_action_decision_id uuid := (p_action_decision->>'id')::uuid;
  v_run_id uuid := (p_visibility_run->>'id')::uuid;
  v_user_id uuid := (p_visibility_run->>'user_id')::uuid;
  v_usage_event_id uuid := (p_usage_event->>'id')::uuid;
  v_probe_count integer := jsonb_array_length(COALESCE(p_visibility_probes, '[]'::jsonb));
  v_queued_probe_count integer := 0;
  v_cancelled_probe_count integer := 0;
  v_requested_credits numeric(12, 2) := COALESCE((p_visibility_run->>'estimated_credits')::numeric, 0);
  v_required_credits numeric(12, 2) := COALESCE((p_usage_event->>'credit_units')::numeric, 0);
  v_remaining_to_reserve numeric(12, 2) := COALESCE((p_usage_event->>'credit_units')::numeric, 0);
  v_payload_reserved_credits numeric(12, 2) := COALESCE((p_visibility_run->>'reserved_credits')::numeric, v_required_credits);
  v_probe_reserved_total numeric(12, 2) := 0;
  v_take numeric(12, 2);
  v_grant record;
  v_reserved_breakdown jsonb := '[]'::jsonb;
  v_credit_ledger_id uuid := gen_random_uuid();
  v_reservation_id uuid := gen_random_uuid();
BEGIN
  IF v_action_decision_id IS NULL
    OR v_run_id IS NULL
    OR v_user_id IS NULL
    OR v_usage_event_id IS NULL
  THEN
    RAISE EXCEPTION 'visibility queue payload is missing required ids';
  END IF;

  IF v_probe_count <= 0 THEN
    RAISE EXCEPTION 'visibility queue payload must include at least one probe';
  END IF;

  IF v_required_credits <= 0 THEN
    RAISE EXCEPTION 'visibility queue payload must reserve positive credits';
  END IF;

  IF v_requested_credits < v_required_credits THEN
    RAISE EXCEPTION 'visibility run estimated credits must be at least reserved credits';
  END IF;

  IF v_payload_reserved_credits IS DISTINCT FROM v_required_credits THEN
    RAISE EXCEPTION 'visibility run reserved credits do not match usage reservation credits';
  END IF;

  IF COALESCE((p_action_decision->>'allowed')::boolean, false) IS NOT TRUE THEN
    RAISE EXCEPTION 'visibility queue action decision must be allowed';
  END IF;

  IF (p_action_decision->>'user_id')::uuid IS DISTINCT FROM v_user_id THEN
    RAISE EXCEPTION 'action decision user_id does not match visibility run user_id';
  END IF;

  IF p_action_decision->>'resource_id' IS DISTINCT FROM v_run_id::text THEN
    RAISE EXCEPTION 'action decision resource_id does not match visibility run id';
  END IF;

  IF (p_usage_event->>'user_id')::uuid IS DISTINCT FROM v_user_id THEN
    RAISE EXCEPTION 'usage event user_id does not match visibility run user_id';
  END IF;

  IF (p_usage_event->>'action_decision_id')::uuid IS DISTINCT FROM v_action_decision_id THEN
    RAISE EXCEPTION 'usage event action_decision_id does not match action decision id';
  END IF;

  IF (p_usage_event->>'run_id')::uuid IS DISTINCT FROM v_run_id THEN
    RAISE EXCEPTION 'usage event run_id does not match visibility run id';
  END IF;

  IF (p_visibility_run->>'requested_probe_count')::integer <> v_probe_count THEN
    RAISE EXCEPTION 'visibility run probe count does not match probe payload';
  END IF;

  SELECT
    COUNT(*) FILTER (WHERE COALESCE(probe.value->>'status', 'queued') = 'queued')::integer,
    COUNT(*) FILTER (WHERE COALESCE(probe.value->>'status', 'queued') = 'cancelled')::integer,
    COALESCE(SUM(COALESCE((probe.value->>'reserved_credits')::numeric, 0)), 0)::numeric(12, 2)
  INTO
    v_queued_probe_count,
    v_cancelled_probe_count,
    v_probe_reserved_total
  FROM jsonb_array_elements(COALESCE(p_visibility_probes, '[]'::jsonb)) AS probe(value);

  IF v_queued_probe_count <= 0 THEN
    RAISE EXCEPTION 'visibility queue payload must include at least one queued probe';
  END IF;

  IF v_queued_probe_count + v_cancelled_probe_count <> v_probe_count THEN
    RAISE EXCEPTION 'visibility probe payload may only include queued or cancelled probes at creation';
  END IF;

  IF COALESCE((p_visibility_run->>'queued_probe_count')::integer, 0) <> v_queued_probe_count THEN
    RAISE EXCEPTION 'visibility run queued_probe_count does not match queued probe payload';
  END IF;

  IF COALESCE((p_visibility_run->>'cancelled_probe_count')::integer, 0) <> v_cancelled_probe_count THEN
    RAISE EXCEPTION 'visibility run cancelled_probe_count does not match cancelled probe payload';
  END IF;

  IF v_probe_reserved_total IS DISTINCT FROM v_required_credits THEN
    RAISE EXCEPTION 'visibility probe reserved credits do not match usage reservation credits';
  END IF;

  IF EXISTS (
    SELECT 1
    FROM jsonb_array_elements(COALESCE(p_visibility_probes, '[]'::jsonb)) AS probe(value)
    WHERE (probe.value->>'user_id')::uuid IS DISTINCT FROM v_user_id
      OR (probe.value->>'run_id')::uuid IS DISTINCT FROM v_run_id
  ) THEN
    RAISE EXCEPTION 'visibility probe payload contains mismatched user_id or run_id';
  END IF;

  IF EXISTS (
    SELECT 1
    FROM jsonb_array_elements(COALESCE(p_visibility_probes, '[]'::jsonb)) AS probe(value)
    WHERE COALESCE(probe.value->>'status', 'queued') = 'queued'
      AND COALESCE((probe.value->>'reserved_credits')::numeric, 0) <= 0
  ) THEN
    RAISE EXCEPTION 'queued visibility probes must reserve positive credits';
  END IF;

  IF EXISTS (
    SELECT 1
    FROM jsonb_array_elements(COALESCE(p_visibility_probes, '[]'::jsonb)) AS probe(value)
    WHERE COALESCE(probe.value->>'status', 'queued') = 'cancelled'
      AND COALESCE((probe.value->>'reserved_credits')::numeric, 0) <> 0
  ) THEN
    RAISE EXCEPTION 'cancelled visibility probes must not reserve credits';
  END IF;

  INSERT INTO public.action_decisions (
    id,
    action_name,
    actor_type,
    actor_id,
    source,
    user_id,
    allowed,
    reason,
    required_scope,
    estimated_credits,
    limits_applied,
    requested_work,
    resource_type,
    resource_id,
    idempotency_key,
    metadata
  )
  VALUES (
    v_action_decision_id,
    p_action_decision->>'action_name',
    p_action_decision->>'actor_type',
    p_action_decision->>'actor_id',
    p_action_decision->>'source',
    (p_action_decision->>'user_id')::uuid,
    COALESCE((p_action_decision->>'allowed')::boolean, false),
    p_action_decision->>'reason',
    p_action_decision->>'required_scope',
    COALESCE((p_action_decision->>'estimated_credits')::numeric, 0),
    COALESCE(p_action_decision->'limits_applied', '{}'::jsonb),
    COALESCE(p_action_decision->'requested_work', '{}'::jsonb),
    p_action_decision->>'resource_type',
    p_action_decision->>'resource_id',
    p_action_decision->>'idempotency_key',
    COALESCE(p_action_decision->'metadata', '{}'::jsonb)
  );

  INSERT INTO public.visibility_runs (
    id,
    user_id,
    action_decision_id,
    source,
    created_by_actor_type,
    created_by_actor_id,
    status,
    url,
    target_entity,
    competitors,
    language,
    country,
    requested_probe_count,
    queued_probe_count,
    cancelled_probe_count,
    estimated_credits,
    reserved_credits,
    idempotency_key,
    metadata
  )
  VALUES (
    v_run_id,
    v_user_id,
    v_action_decision_id,
    p_visibility_run->>'source',
    p_visibility_run->>'created_by_actor_type',
    p_visibility_run->>'created_by_actor_id',
    COALESCE(p_visibility_run->>'status', 'queued'),
    p_visibility_run->>'url',
    p_visibility_run->>'target_entity',
    ARRAY(
      SELECT jsonb_array_elements_text(
        CASE
          WHEN jsonb_typeof(p_visibility_run->'competitors') = 'array'
            THEN p_visibility_run->'competitors'
          ELSE '[]'::jsonb
        END
      )
    ),
    COALESCE(p_visibility_run->>'language', 'en'),
    COALESCE(p_visibility_run->>'country', 'US'),
    COALESCE((p_visibility_run->>'requested_probe_count')::integer, 0),
    v_queued_probe_count,
    v_cancelled_probe_count,
    v_requested_credits,
    v_required_credits,
    p_visibility_run->>'idempotency_key',
    COALESCE(p_visibility_run->'metadata', '{}'::jsonb)
  );

  INSERT INTO public.visibility_probes (
    id,
    user_id,
    run_id,
    ordinal,
    prompt,
    platform,
    model,
    language,
    country,
    target_entity,
    target_url,
    status,
    completed_at,
    reserved_credits,
    error_code,
    error_message,
    metadata
  )
  SELECT
    (probe.value->>'id')::uuid,
    (probe.value->>'user_id')::uuid,
    (probe.value->>'run_id')::uuid,
    (probe.value->>'ordinal')::integer,
    probe.value->>'prompt',
    probe.value->>'platform',
    probe.value->>'model',
    COALESCE(probe.value->>'language', 'en'),
    COALESCE(probe.value->>'country', 'US'),
    probe.value->>'target_entity',
    probe.value->>'target_url',
    COALESCE(probe.value->>'status', 'queued'),
    CASE
      WHEN probe.value->>'completed_at' IS NULL OR probe.value->>'completed_at' = ''
        THEN NULL
      ELSE (probe.value->>'completed_at')::timestamptz
    END,
    COALESCE((probe.value->>'reserved_credits')::numeric, 0),
    probe.value->>'error_code',
    probe.value->>'error_message',
    COALESCE(probe.value->'metadata', '{}'::jsonb)
  FROM jsonb_array_elements(COALESCE(p_visibility_probes, '[]'::jsonb)) AS probe(value);

  INSERT INTO public.usage_events (
    id,
    user_id,
    source,
    actor_type,
    actor_token_id,
    action_name,
    resource_type,
    resource_id,
    action_decision_id,
    run_id,
    event_type,
    raw_units,
    credit_units,
    prompt_count,
    probe_count,
    status,
    idempotency_key,
    metadata
  )
  VALUES (
    v_usage_event_id,
    (p_usage_event->>'user_id')::uuid,
    p_usage_event->>'source',
    p_usage_event->>'actor_type',
    p_usage_event->>'actor_token_id',
    p_usage_event->>'action_name',
    p_usage_event->>'resource_type',
    p_usage_event->>'resource_id',
    (p_usage_event->>'action_decision_id')::uuid,
    (p_usage_event->>'run_id')::uuid,
    p_usage_event->>'event_type',
    COALESCE((p_usage_event->>'raw_units')::numeric, 0),
    COALESCE((p_usage_event->>'credit_units')::numeric, 0),
    COALESCE((p_usage_event->>'prompt_count')::integer, 0),
    COALESCE((p_usage_event->>'probe_count')::integer, 0),
    p_usage_event->>'status',
    p_usage_event->>'idempotency_key',
    COALESCE(p_usage_event->'metadata', '{}'::jsonb)
  );

  FOR v_grant IN
    SELECT id, remaining_credit_units
    FROM public.credit_grants
    WHERE user_id = v_user_id
      AND remaining_credit_units > 0
      AND (expires_at IS NULL OR expires_at > now())
    ORDER BY expires_at NULLS LAST, created_at, id
    FOR UPDATE
  LOOP
    EXIT WHEN v_remaining_to_reserve <= 0;
    v_take := LEAST(v_grant.remaining_credit_units, v_remaining_to_reserve);

    UPDATE public.credit_grants
    SET remaining_credit_units = remaining_credit_units - v_take
    WHERE id = v_grant.id;

    v_reserved_breakdown := v_reserved_breakdown || jsonb_build_array(
      jsonb_build_object(
        'grant_id', v_grant.id,
        'credit_units', v_take
      )
    );
    v_remaining_to_reserve := v_remaining_to_reserve - v_take;
  END LOOP;

  IF v_remaining_to_reserve > 0 THEN
    RAISE EXCEPTION 'insufficient credits to reserve visibility run';
  END IF;

  INSERT INTO public.credit_ledger (
    id,
    user_id,
    action_decision_id,
    usage_event_id,
    run_id,
    action_name,
    entry_type,
    credit_units,
    reservation_id,
    status,
    idempotency_key,
    metadata
  )
  VALUES (
    v_credit_ledger_id,
    v_user_id,
    v_action_decision_id,
    v_usage_event_id,
    v_run_id,
    p_usage_event->>'action_name',
    'reservation',
    -v_required_credits,
    v_reservation_id,
    'pending',
    p_usage_event->>'idempotency_key',
    jsonb_build_object(
      'credit_units_requested', v_requested_credits,
      'credit_units_reserved', v_required_credits,
      'requested_probe_count', v_probe_count,
      'queued_probe_count', v_queued_probe_count,
      'skipped_probe_count', v_cancelled_probe_count,
      'grants', v_reserved_breakdown
    )
  );

  UPDATE public.action_decisions
  SET reserved_credit_ledger_id = v_credit_ledger_id
  WHERE id = v_action_decision_id;

  RETURN jsonb_build_object(
    'action_decision_id', v_action_decision_id,
    'run_id', v_run_id,
    'probe_count', v_probe_count,
    'queued_probe_count', v_queued_probe_count,
    'skipped_probe_count', v_cancelled_probe_count,
    'reserved_credit_ledger_id', v_credit_ledger_id,
    'reserved_credits', v_required_credits
  );
END;
$$;

COMMENT ON FUNCTION public.create_visibility_run_queue(jsonb, jsonb, jsonb, jsonb) IS
  'Service-role only transaction for creating a queued AI Visibility run, probes, action decision, usage reservation, and credit reservation.';

CREATE OR REPLACE FUNCTION public.claim_visibility_probes(
  p_limit integer DEFAULT 20,
  p_platform text DEFAULT NULL,
  p_worker_id text DEFAULT NULL,
  p_lease_seconds integer DEFAULT 300,
  p_max_attempts integer DEFAULT 3
)
RETURNS jsonb
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  v_limit integer := LEAST(GREATEST(COALESCE(p_limit, 20), 1), 100);
  v_platform text := NULLIF(BTRIM(COALESCE(p_platform, '')), '');
  v_worker_id text := COALESCE(NULLIF(BTRIM(COALESCE(p_worker_id, '')), ''), 'visibility-worker');
  v_lease_seconds integer := LEAST(GREATEST(COALESCE(p_lease_seconds, 300), 30), 3600);
  v_max_attempts integer := LEAST(GREATEST(COALESCE(p_max_attempts, 3), 1), 10);
  v_claimed jsonb;
  v_claimed_probe_ids uuid[] := ARRAY[]::uuid[];
  v_updated_run_count integer := 0;
  v_lease_expires_at timestamptz := now() + (v_lease_seconds || ' seconds')::interval;
BEGIN
  WITH candidates AS (
    SELECT p.id
    FROM public.visibility_probes p
    JOIN public.visibility_runs r ON r.id = p.run_id
    WHERE (
        p.status = 'queued'
        OR (
          p.status = 'running'
          AND p.lease_expires_at IS NOT NULL
          AND p.lease_expires_at <= now()
        )
      )
      AND p.attempt_count < v_max_attempts
      AND r.status IN ('queued', 'running')
      AND (v_platform IS NULL OR p.platform = v_platform)
    ORDER BY p.created_at, p.run_id, p.ordinal
    LIMIT v_limit
    FOR UPDATE OF p SKIP LOCKED
  ),
  claimed AS (
    UPDATE public.visibility_probes p
    SET
      status = 'running',
      started_at = COALESCE(p.started_at, now()),
      worker_id = v_worker_id,
      lease_expires_at = v_lease_expires_at,
      attempt_count = p.attempt_count + 1,
      metadata = jsonb_set(
        COALESCE(p.metadata, '{}'::jsonb),
        '{lease}',
        jsonb_build_object(
          'worker_id', v_worker_id,
          'claimed_at', now(),
          'lease_expires_at', v_lease_expires_at,
          'attempt_count', p.attempt_count + 1
        ),
        true
      )
    FROM candidates c
    WHERE p.id = c.id
    RETURNING p.*
  )
  SELECT
    COALESCE(
      jsonb_agg(
        jsonb_build_object(
          'id', claimed.id,
          'user_id', claimed.user_id,
          'run_id', claimed.run_id,
          'ordinal', claimed.ordinal,
          'prompt', claimed.prompt,
          'platform', claimed.platform,
          'model', claimed.model,
          'language', claimed.language,
          'country', claimed.country,
          'target_entity', claimed.target_entity,
          'target_url', claimed.target_url,
          'competitors', to_jsonb(r.competitors),
          'reserved_credits', claimed.reserved_credits,
          'attempt_count', claimed.attempt_count,
          'worker_id', claimed.worker_id,
          'lease_expires_at', claimed.lease_expires_at
        )
        ORDER BY claimed.created_at, claimed.run_id, claimed.ordinal
      ),
      '[]'::jsonb
    ),
    COALESCE(array_agg(claimed.id), ARRAY[]::uuid[])
  INTO v_claimed, v_claimed_probe_ids
  FROM claimed
  JOIN public.visibility_runs r ON r.id = claimed.run_id;

  IF COALESCE(array_length(v_claimed_probe_ids, 1), 0) > 0 THEN
    WITH affected_runs AS (
      SELECT DISTINCT run_id
      FROM public.visibility_probes
      WHERE id = ANY(v_claimed_probe_ids)
    ),
    run_counts AS (
      SELECT
        p.run_id,
        COUNT(*) FILTER (WHERE p.status = 'queued')::integer AS queued_probe_count,
        COUNT(*) FILTER (WHERE p.status = 'running')::integer AS running_probe_count
      FROM public.visibility_probes p
      WHERE p.run_id IN (SELECT run_id FROM affected_runs)
      GROUP BY p.run_id
    ),
    updated_runs AS (
      UPDATE public.visibility_runs r
      SET
        status = 'running',
        started_at = COALESCE(r.started_at, now()),
        queued_probe_count = run_counts.queued_probe_count,
        running_probe_count = run_counts.running_probe_count
      FROM run_counts
      WHERE r.id = run_counts.run_id
      RETURNING r.id
    )
    SELECT COUNT(*)::integer
    INTO v_updated_run_count
    FROM updated_runs;
  END IF;

  RETURN jsonb_build_object(
    'claimed_count', jsonb_array_length(v_claimed),
    'updated_run_count', v_updated_run_count,
    'lease_seconds', v_lease_seconds,
    'max_attempts', v_max_attempts,
    'platform', v_platform,
    'worker_id', v_worker_id,
    'probes', v_claimed
  );
END;
$$;

COMMENT ON FUNCTION public.claim_visibility_probes(integer, text, text, integer, integer) IS
  'Service-role only worker lease function for claiming queued or expired AI Visibility probes without exposing execution controls to users.';

-- Persists one probe result, recounts the run and, when nothing is left in flight,
-- settles the run reservation and returns unused credits to their grants. The run
-- row lock is taken before the recount so concurrent finishers (another completion
-- or cancel_visibility_run) cannot both skip the settlement. Lock order in every
-- writer: probe rows, then the run row, then the ledger row.
CREATE OR REPLACE FUNCTION public.complete_visibility_probe(
  p_probe_id uuid,
  p_worker_id text,
  p_status text,
  p_result jsonb,
  p_settled_credits numeric DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  v_probe record;
  v_ledger public.credit_ledger%ROWTYPE;
  v_status text := NULLIF(BTRIM(COALESCE(p_status, '')), '');
  v_worker_id text := NULLIF(BTRIM(COALESCE(p_worker_id, '')), '');
  v_result jsonb := COALESCE(p_result, '{}'::jsonb);
  v_settled_credits numeric(12, 2);
  v_queued_count integer := 0;
  v_running_count integer := 0;
  v_succeeded_count integer := 0;
  v_errored_count integer := 0;
  v_cancelled_count integer := 0;
  v_requested_count integer := 0;
  v_active_count integer := 0;
  v_run_status text;
  v_run_completed_at timestamptz;
  v_run_settled_credits numeric(12, 2) := 0;
  v_reserved_credits numeric(12, 2) := 0;
  v_release_credits numeric(12, 2) := 0;
  v_release_remaining numeric(12, 2) := 0;
  v_item jsonb;
  v_grant_id uuid;
  v_item_credits numeric(12, 2);
  v_release_take numeric(12, 2);
  v_ledger_status text := 'settled';
  v_usage_status text := 'settled';
BEGIN
  IF p_probe_id IS NULL THEN
    RAISE EXCEPTION 'probe_id is required';
  END IF;

  IF v_status NOT IN ('succeeded', 'errored', 'timed_out', 'cancelled') THEN
    RAISE EXCEPTION 'invalid visibility probe completion status: %', p_status;
  END IF;

  IF v_worker_id IS NULL THEN
    RAISE EXCEPTION 'worker_id is required';
  END IF;

  SELECT *
  INTO v_probe
  FROM public.visibility_probes
  WHERE id = p_probe_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'visibility probe not found: %', p_probe_id;
  END IF;

  IF v_probe.status IN ('succeeded', 'errored', 'timed_out', 'cancelled') THEN
    RETURN jsonb_build_object(
      'probe_id', v_probe.id,
      'run_id', v_probe.run_id,
      'status', v_probe.status,
      'already_completed', true
    );
  END IF;

  IF v_probe.status <> 'running' THEN
    RAISE EXCEPTION 'visibility probe must be running before completion: %', v_probe.status;
  END IF;

  IF v_worker_id IS NOT NULL AND v_probe.worker_id IS DISTINCT FROM v_worker_id THEN
    RAISE EXCEPTION 'visibility probe lease is owned by another worker';
  END IF;

  v_settled_credits := COALESCE(p_settled_credits, v_probe.reserved_credits);
  IF v_settled_credits < 0 OR v_settled_credits > v_probe.reserved_credits THEN
    RAISE EXCEPTION 'settled credits must be between 0 and reserved credits';
  END IF;

  UPDATE public.visibility_probes
  SET
    status = v_status,
    completed_at = now(),
    lease_expires_at = NULL,
    settled_credits = v_settled_credits,
    provider_request_id = v_result->>'provider_request_id',
    error_code = v_result->>'error_code',
    error_message = v_result->>'error_message',
    metadata = jsonb_set(
      COALESCE(metadata, '{}'::jsonb),
      '{completion}',
      jsonb_build_object(
        'worker_id', v_worker_id,
        'completed_at', now(),
        'status', v_status,
        'settled_credits', v_settled_credits
      ),
      true
    )
  WHERE id = v_probe.id;

  INSERT INTO public.visibility_probe_results (
    user_id,
    run_id,
    probe_id,
    platform,
    model,
    prompt,
    response_text,
    response_excerpt,
    citations,
    body_mentions,
    citation_mentions,
    competitor_mentions,
    mentioned,
    tokens_used,
    latency_ms,
    error_code,
    error_message,
    provider_metadata
  )
  VALUES (
    v_probe.user_id,
    v_probe.run_id,
    v_probe.id,
    COALESCE(v_result->>'platform', v_probe.platform),
    COALESCE(v_result->>'model', v_probe.model),
    COALESCE(v_result->>'prompt', v_probe.prompt),
    v_result->>'response_text',
    v_result->>'response_excerpt',
    CASE
      WHEN jsonb_typeof(v_result->'citations') = 'array'
        THEN v_result->'citations'
      ELSE '[]'::jsonb
    END,
    CASE
      WHEN jsonb_typeof(v_result->'body_mentions') = 'object'
        THEN v_result->'body_mentions'
      ELSE '{}'::jsonb
    END,
    CASE
      WHEN jsonb_typeof(v_result->'citation_mentions') = 'object'
        THEN v_result->'citation_mentions'
      ELSE '{}'::jsonb
    END,
    CASE
      WHEN jsonb_typeof(v_result->'competitor_mentions') = 'object'
        THEN v_result->'competitor_mentions'
      ELSE '{}'::jsonb
    END,
    COALESCE((v_result->>'mentioned')::boolean, false),
    COALESCE((v_result->>'tokens_used')::integer, 0),
    (v_result->>'latency_ms')::integer,
    v_result->>'error_code',
    v_result->>'error_message',
    CASE
      WHEN jsonb_typeof(v_result->'provider_metadata') = 'object'
        THEN v_result->'provider_metadata'
      ELSE '{}'::jsonb
    END
  )
  ON CONFLICT (probe_id)
  DO UPDATE SET
    platform = EXCLUDED.platform,
    model = EXCLUDED.model,
    prompt = EXCLUDED.prompt,
    response_text = EXCLUDED.response_text,
    response_excerpt = EXCLUDED.response_excerpt,
    citations = EXCLUDED.citations,
    body_mentions = EXCLUDED.body_mentions,
    citation_mentions = EXCLUDED.citation_mentions,
    competitor_mentions = EXCLUDED.competitor_mentions,
    mentioned = EXCLUDED.mentioned,
    tokens_used = EXCLUDED.tokens_used,
    latency_ms = EXCLUDED.latency_ms,
    error_code = EXCLUDED.error_code,
    error_message = EXCLUDED.error_message,
    provider_metadata = EXCLUDED.provider_metadata;

  -- Serialize the last-finisher decision: take the run row lock before
  -- recounting (matches cancel_visibility_run). Two concurrent
  -- finishers of the same run's last probes could otherwise both recount
  -- while the other was uncommitted, both skip the run-level settlement,
  -- and leave the reservation pending forever.
  PERFORM 1 FROM public.visibility_runs WHERE id = v_probe.run_id FOR UPDATE;

  SELECT
    COUNT(*) FILTER (WHERE status = 'queued')::integer,
    COUNT(*) FILTER (WHERE status = 'running')::integer,
    COUNT(*) FILTER (WHERE status = 'succeeded')::integer,
    COUNT(*) FILTER (WHERE status IN ('errored', 'timed_out'))::integer,
    COUNT(*) FILTER (WHERE status = 'cancelled')::integer,
    COUNT(*)::integer,
    COALESCE(SUM(settled_credits), 0)::numeric(12, 2)
  INTO
    v_queued_count,
    v_running_count,
    v_succeeded_count,
    v_errored_count,
    v_cancelled_count,
    v_requested_count,
    v_run_settled_credits
  FROM public.visibility_probes
  WHERE run_id = v_probe.run_id;

  v_active_count := v_queued_count + v_running_count;
  IF v_active_count > 0 THEN
    v_run_status := 'running';
    v_run_completed_at := NULL;
  ELSIF v_succeeded_count = v_requested_count THEN
    v_run_status := 'completed';
    v_run_completed_at := now();
  ELSIF v_succeeded_count > 0 THEN
    v_run_status := 'partially_completed';
    v_run_completed_at := now();
  ELSIF v_cancelled_count = v_requested_count THEN
    v_run_status := 'cancelled';
    v_run_completed_at := now();
  ELSE
    v_run_status := 'failed';
    v_run_completed_at := now();
  END IF;

  UPDATE public.visibility_runs
  SET
    status = v_run_status,
    completed_at = v_run_completed_at,
    queued_probe_count = v_queued_count,
    running_probe_count = v_running_count,
    succeeded_probe_count = v_succeeded_count,
    errored_probe_count = v_errored_count,
    cancelled_probe_count = v_cancelled_count,
    settled_credits = v_run_settled_credits
  WHERE id = v_probe.run_id;

  IF v_active_count = 0 THEN
    SELECT *
    INTO v_ledger
    FROM public.credit_ledger
    WHERE run_id = v_probe.run_id
      AND entry_type = 'reservation'
      AND status = 'pending'
    ORDER BY created_at DESC
    LIMIT 1
    FOR UPDATE;

    IF FOUND THEN
      v_reserved_credits := ABS(v_ledger.credit_units);
      v_release_credits := v_reserved_credits - v_run_settled_credits;
      v_release_remaining := v_release_credits;

      IF v_release_credits < 0 THEN
        RAISE EXCEPTION 'settled run credits cannot exceed reserved credits';
      END IF;

      IF v_release_remaining > 0 THEN
        FOR v_item IN
          SELECT value
          FROM jsonb_array_elements(COALESCE(v_ledger.metadata->'grants', '[]'::jsonb))
        LOOP
          EXIT WHEN v_release_remaining <= 0;
          v_grant_id := (v_item->>'grant_id')::uuid;
          v_item_credits := COALESCE((v_item->>'credit_units')::numeric, 0);
          v_release_take := LEAST(v_item_credits, v_release_remaining);

          IF v_grant_id IS NOT NULL AND v_release_take > 0 THEN
            UPDATE public.credit_grants
            SET remaining_credit_units = remaining_credit_units + v_release_take
            WHERE id = v_grant_id;
            v_release_remaining := v_release_remaining - v_release_take;
          END IF;
        END LOOP;

        IF v_release_remaining > 0 THEN
          RAISE EXCEPTION 'could not release all reserved visibility probe credits';
        END IF;
      END IF;

      v_ledger_status := CASE
        WHEN v_run_settled_credits > 0 THEN 'settled'
        ELSE 'released'
      END;
      v_usage_status := v_ledger_status;

      UPDATE public.credit_ledger
      SET
        status = v_ledger_status,
        metadata = COALESCE(metadata, '{}'::jsonb) || jsonb_build_object(
          'settled_credits', v_run_settled_credits,
          'released_credits', v_release_credits,
          'reserved_credits', v_reserved_credits,
          'completed_probe_count', v_succeeded_count + v_errored_count + v_cancelled_count,
          'settled_at', now()
        )
      WHERE id = v_ledger.id;

      UPDATE public.usage_events
      SET
        status = v_usage_status,
        metadata = COALESCE(metadata, '{}'::jsonb) || jsonb_build_object(
          'settled_credits', v_run_settled_credits,
          'released_credits', v_release_credits,
          'settled_at', now()
        )
      WHERE run_id = v_probe.run_id
        AND event_type = 'reservation'
        AND status = 'reserved';
    ELSE
      UPDATE public.usage_events
      SET
        status = 'settled',
        metadata = COALESCE(metadata, '{}'::jsonb) || jsonb_build_object(
          'settled_credits', v_run_settled_credits,
          'settled_at', now()
        )
      WHERE run_id = v_probe.run_id
        AND event_type = 'reservation'
        AND status = 'reserved';
    END IF;
  END IF;

  RETURN jsonb_build_object(
    'probe_id', v_probe.id,
    'run_id', v_probe.run_id,
    'status', v_status,
    'run_status', v_run_status,
    'settled_credits', v_settled_credits,
    'run_settled_credits', v_run_settled_credits,
    'released_credits', v_release_credits,
    'remaining_probe_count', v_active_count
  );
END;
$$;

COMMENT ON FUNCTION public.complete_visibility_probe(uuid, text, text, jsonb, numeric) IS
  'Service-role only worker transaction for persisting one AI Visibility probe result, updating run counters, and settling or releasing the run reservation when all probes finish. Takes the run row lock before recounting so concurrent finishers (another completion or cancel_visibility_run) cannot both skip the settlement.';

-- Owner kill switch for one AI Visibility run, in a single transaction:
--   * probes still queued, and probes running on an expired lease, become
--     cancelled with settled_credits = 0 (expired leases would otherwise be
--     reclaimed by claim_visibility_probes);
--   * probes a live worker holds are left alone; they finish and settle through
--     complete_visibility_probe, so settlement has a single path;
--   * run counters and status are recomputed like complete_visibility_probe;
--   * when nothing is left in flight, the pending reservation settles here and the
--     unused credits return to the grants recorded on the ledger row. Otherwise
--     the last completion releases them. If that completion never happens, running
--     cancel again is the rescue. Both paths require the ledger row to still be
--     pending under FOR UPDATE, so credits are never released twice.
-- Returns {"not_found": true} for a missing run or another user's run, and is
-- idempotent for terminal runs.
CREATE OR REPLACE FUNCTION public.cancel_visibility_run(
  p_run_id uuid,
  p_user_id uuid
)
RETURNS jsonb
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  v_run record;
  v_ledger public.credit_ledger%ROWTYPE;
  v_newly_cancelled integer := 0;
  v_flipped_reserved numeric(12, 2) := 0;
  v_queued_count integer := 0;
  v_running_count integer := 0;
  v_succeeded_count integer := 0;
  v_errored_count integer := 0;
  v_cancelled_count integer := 0;
  v_requested_count integer := 0;
  v_active_count integer := 0;
  v_run_status text;
  v_run_completed_at timestamptz;
  v_run_settled_credits numeric(12, 2) := 0;
  v_reserved_credits numeric(12, 2) := 0;
  v_release_credits numeric(12, 2) := 0;
  v_release_remaining numeric(12, 2) := 0;
  v_item jsonb;
  v_grant_id uuid;
  v_item_credits numeric(12, 2);
  v_release_take numeric(12, 2);
  v_ledger_status text;
  v_ledger_found boolean := false;
  v_billing_pending boolean := false;
BEGIN
  IF p_run_id IS NULL OR p_user_id IS NULL THEN
    RETURN jsonb_build_object('not_found', true);
  END IF;

  SELECT id, user_id, status
  INTO v_run
  FROM public.visibility_runs
  WHERE id = p_run_id;

  IF NOT FOUND OR v_run.user_id IS DISTINCT FROM p_user_id THEN
    RETURN jsonb_build_object('not_found', true);
  END IF;

  IF v_run.status IN ('completed', 'partially_completed', 'failed', 'cancelled') THEN
    SELECT
      COUNT(*) FILTER (WHERE status = 'queued')::integer,
      COUNT(*) FILTER (WHERE status = 'running')::integer,
      COUNT(*) FILTER (WHERE status = 'succeeded')::integer,
      COUNT(*) FILTER (WHERE status IN ('errored', 'timed_out'))::integer,
      COUNT(*) FILTER (WHERE status = 'cancelled')::integer,
      COALESCE(SUM(settled_credits), 0)::numeric(12, 2)
    INTO
      v_queued_count,
      v_running_count,
      v_succeeded_count,
      v_errored_count,
      v_cancelled_count,
      v_run_settled_credits
    FROM public.visibility_probes
    WHERE run_id = p_run_id;

    RETURN jsonb_build_object(
      'run_id', v_run.id,
      'run_status', v_run.status,
      'already_terminal', true,
      'newly_cancelled_count', 0,
      'queued_probe_count', v_queued_count,
      'running_probe_count', v_running_count,
      'succeeded_probe_count', v_succeeded_count,
      'errored_probe_count', v_errored_count,
      'cancelled_probe_count', v_cancelled_count,
      'run_settled_credits', v_run_settled_credits,
      'released_credits', 0,
      'billing_pending', false
    );
  END IF;

  -- Flip everything no live worker holds. The target rows are locked in a
  -- deterministic order (ORDER BY id) before the UPDATE so two concurrent
  -- cancels of the same run cannot deadlock by acquiring the same probe rows
  -- in different orders. Row locks serialize against claim_visibility_probes
  -- (which uses SKIP LOCKED): each probe atomically goes to exactly one side.
  WITH target AS (
    SELECT id
    FROM public.visibility_probes
    WHERE run_id = p_run_id
      AND (
        status = 'queued'
        OR (
          status = 'running'
          AND lease_expires_at IS NOT NULL
          AND lease_expires_at < now()
        )
      )
    ORDER BY id
    FOR UPDATE
  ),
  flipped AS (
    UPDATE public.visibility_probes p
    SET
      status = 'cancelled',
      completed_at = now(),
      lease_expires_at = NULL,
      settled_credits = 0,
      metadata = jsonb_set(
        COALESCE(p.metadata, '{}'::jsonb),
        '{completion}',
        jsonb_build_object(
          'source', 'run_cancel',
          'cancelled_at', now(),
          'requested_by', p_user_id,
          'status', 'cancelled',
          'settled_credits', 0
        ),
        true
      )
    FROM target t
    WHERE p.id = t.id
      AND (
        p.status = 'queued'
        OR (
          p.status = 'running'
          AND p.lease_expires_at IS NOT NULL
          AND p.lease_expires_at < now()
        )
      )
    RETURNING p.reserved_credits
  )
  SELECT COUNT(*)::integer, COALESCE(SUM(reserved_credits), 0)::numeric(12, 2)
  INTO v_newly_cancelled, v_flipped_reserved
  FROM flipped;

  -- Serialize the last-finisher decision: take the run row lock before
  -- recounting. Without it, this cancel and the last in-flight probe's
  -- complete_visibility_probe can each recount while the other is
  -- uncommitted, both conclude probes are still active, and both skip the
  -- reservation settlement, stranding the run 'running' with its credits
  -- stuck 'pending' forever. With the lock (taken before the recount here
  -- and in complete_visibility_probe), the second locker recounts on
  -- a fresh READ COMMITTED snapshot after the first commits, sees the true
  -- terminal state, and performs the release. Lock order stays
  -- probe rows -> run row -> ledger row in every writer, so no deadlock.
  PERFORM 1 FROM public.visibility_runs WHERE id = p_run_id FOR UPDATE;

  SELECT
    COUNT(*) FILTER (WHERE status = 'queued')::integer,
    COUNT(*) FILTER (WHERE status = 'running')::integer,
    COUNT(*) FILTER (WHERE status = 'succeeded')::integer,
    COUNT(*) FILTER (WHERE status IN ('errored', 'timed_out'))::integer,
    COUNT(*) FILTER (WHERE status = 'cancelled')::integer,
    COUNT(*)::integer,
    COALESCE(SUM(settled_credits), 0)::numeric(12, 2)
  INTO
    v_queued_count,
    v_running_count,
    v_succeeded_count,
    v_errored_count,
    v_cancelled_count,
    v_requested_count,
    v_run_settled_credits
  FROM public.visibility_probes
  WHERE run_id = p_run_id;

  v_active_count := v_queued_count + v_running_count;
  IF v_active_count > 0 THEN
    v_run_status := 'running';
    v_run_completed_at := NULL;
    v_billing_pending := true;
  ELSIF v_succeeded_count = v_requested_count THEN
    v_run_status := 'completed';
    v_run_completed_at := now();
  ELSIF v_succeeded_count > 0 THEN
    v_run_status := 'partially_completed';
    v_run_completed_at := now();
  ELSIF v_cancelled_count = v_requested_count THEN
    v_run_status := 'cancelled';
    v_run_completed_at := now();
  ELSE
    v_run_status := 'failed';
    v_run_completed_at := now();
  END IF;

  -- Monotonic guard: never overwrite a terminal run status with 'running'.
  -- Cancel can race the last in-flight probe's complete_visibility_probe:
  -- if our recount ran before that transaction committed, we would derive
  -- 'running' after the run already terminalized, and nothing recomputes run
  -- status later (the worker refresh only rebuilds ca_result). The reverse
  -- direction is safe by construction: cancel only derives a terminal status
  -- after the last completion has committed, so complete cannot stomp a
  -- terminal status written here.
  -- completed_at: keep the timestamp the first terminalizing writer stored.
  -- A cancel that lost the race to the last completion recounts the same
  -- terminal state and must not shift the recorded completion time.
  UPDATE public.visibility_runs
  SET
    status = v_run_status,
    completed_at = COALESCE(completed_at, v_run_completed_at),
    queued_probe_count = v_queued_count,
    running_probe_count = v_running_count,
    succeeded_probe_count = v_succeeded_count,
    errored_probe_count = v_errored_count,
    cancelled_probe_count = v_cancelled_count,
    settled_credits = v_run_settled_credits
  WHERE id = p_run_id
    AND NOT (
      v_billing_pending
      AND status IN ('completed', 'partially_completed', 'failed', 'cancelled')
    );

  IF NOT FOUND THEN
    -- The run terminalized between our recount and this write; report the
    -- stored truth instead of our stale derivation.
    SELECT status INTO v_run_status FROM public.visibility_runs WHERE id = p_run_id;
    v_billing_pending := false;
  END IF;

  IF v_active_count = 0 THEN
    SELECT *
    INTO v_ledger
    FROM public.credit_ledger
    WHERE run_id = p_run_id
      AND entry_type = 'reservation'
      AND status = 'pending'
    ORDER BY created_at DESC
    LIMIT 1
    FOR UPDATE;

    IF FOUND THEN
      v_ledger_found := true;
      v_reserved_credits := ABS(v_ledger.credit_units);
      v_release_credits := v_reserved_credits - v_run_settled_credits;
      v_release_remaining := v_release_credits;

      IF v_release_credits < 0 THEN
        RAISE EXCEPTION 'settled run credits cannot exceed reserved credits';
      END IF;

      IF v_release_remaining > 0 THEN
        FOR v_item IN
          SELECT value
          FROM jsonb_array_elements(COALESCE(v_ledger.metadata->'grants', '[]'::jsonb))
        LOOP
          EXIT WHEN v_release_remaining <= 0;
          v_grant_id := (v_item->>'grant_id')::uuid;
          v_item_credits := COALESCE((v_item->>'credit_units')::numeric, 0);
          v_release_take := LEAST(v_item_credits, v_release_remaining);

          IF v_grant_id IS NOT NULL AND v_release_take > 0 THEN
            UPDATE public.credit_grants
            SET remaining_credit_units = remaining_credit_units + v_release_take
            WHERE id = v_grant_id;
            -- Only count the release if the grant row still exists; a missing
            -- grant must trip the shortfall check below, not vanish credits.
            IF FOUND THEN
              v_release_remaining := v_release_remaining - v_release_take;
            END IF;
          END IF;
        END LOOP;

        IF v_release_remaining > 0 THEN
          RAISE EXCEPTION 'could not release all reserved visibility probe credits';
        END IF;
      END IF;

      v_ledger_status := CASE
        WHEN v_run_settled_credits > 0 THEN 'settled'
        ELSE 'released'
      END;

      UPDATE public.credit_ledger
      SET
        status = v_ledger_status,
        metadata = COALESCE(metadata, '{}'::jsonb) || jsonb_build_object(
          'settled_credits', v_run_settled_credits,
          'released_credits', v_release_credits,
          'reserved_credits', v_reserved_credits,
          'completed_probe_count', v_succeeded_count + v_errored_count + v_cancelled_count,
          'cancelled_by_user', true,
          'settled_at', now()
        )
      WHERE id = v_ledger.id;

      UPDATE public.usage_events
      SET
        status = v_ledger_status,
        metadata = COALESCE(metadata, '{}'::jsonb) || jsonb_build_object(
          'settled_credits', v_run_settled_credits,
          'released_credits', v_release_credits,
          'cancelled_by_user', true,
          'settled_at', now()
        )
      WHERE run_id = p_run_id
        AND event_type = 'reservation'
        AND status = 'reserved';
    ELSE
      UPDATE public.usage_events
      SET
        status = 'settled',
        metadata = COALESCE(metadata, '{}'::jsonb) || jsonb_build_object(
          'settled_credits', v_run_settled_credits,
          'cancelled_by_user', true,
          'settled_at', now()
        )
      WHERE run_id = p_run_id
        AND event_type = 'reservation'
        AND status = 'reserved';
    END IF;
  END IF;

  RETURN jsonb_build_object(
    'run_id', v_run.id,
    'run_status', v_run_status,
    -- True when this call was a pure no-op on a run another writer already
    -- terminalized and settled (lost race / concurrent double-cancel): we
    -- flipped nothing, nothing is in flight, and no pending reservation was
    -- left for us to release.
    'already_terminal', (v_newly_cancelled = 0 AND v_active_count = 0 AND NOT v_ledger_found),
    'newly_cancelled_count', v_newly_cancelled,
    'newly_cancelled_reserved_credits', v_flipped_reserved,
    'queued_probe_count', v_queued_count,
    'running_probe_count', v_running_count,
    'succeeded_probe_count', v_succeeded_count,
    'errored_probe_count', v_errored_count,
    'cancelled_probe_count', v_cancelled_count,
    'run_settled_credits', v_run_settled_credits,
    'released_credits', v_release_credits,
    'billing_pending', v_billing_pending
  );
END;
$$;

COMMENT ON FUNCTION public.cancel_visibility_run(uuid, uuid) IS
  'Service-role only owner kill switch: cancels the queued (and expired-lease) remainder of one AI Visibility run, recomputes run status, and settles/releases the run reservation when nothing is left in flight. Live in-flight probes finish normally and trigger the same release on their last completion.';

CREATE OR REPLACE FUNCTION public.expire_exhausted_visibility_probes(
  p_limit integer DEFAULT 20, p_max_attempts integer DEFAULT 3, p_platform text DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
DECLARE
  v_probe record;
  v_worker text := 'exhaustion:' || gen_random_uuid()::text;
  v_result jsonb;
  v_terminal_runs jsonb := '[]'::jsonb;
  v_count integer := 0;
BEGIN
  FOR v_probe IN SELECT id FROM public.visibility_probes
    WHERE status IN ('queued', 'running')
      AND attempt_count >= LEAST(GREATEST(COALESCE(p_max_attempts, 3), 1), 10)
      AND (status = 'queued' OR lease_expires_at IS NULL OR lease_expires_at <= now())
      AND (p_platform IS NULL OR platform = p_platform)
    ORDER BY run_id, id LIMIT LEAST(GREATEST(COALESCE(p_limit, 20), 1), 100)
    FOR UPDATE SKIP LOCKED
  LOOP
    UPDATE public.visibility_probes SET status = 'running', worker_id = v_worker WHERE id = v_probe.id;
    v_result := public.complete_visibility_probe(v_probe.id, v_worker, 'timed_out',
      jsonb_build_object('error_code', 'attempts_exhausted',
        'error_message', 'Worker attempts exhausted without a stored result.'), 0);
    IF (v_result->>'remaining_probe_count')::integer = 0 THEN
      v_terminal_runs := v_terminal_runs || jsonb_build_array(v_result->'run_id');
    END IF;
    v_count := v_count + 1;
  END LOOP;
  RETURN jsonb_build_object('expired_count', v_count, 'terminal_run_ids', v_terminal_runs);
END $$;

-- ---------------------------------------------------------------------------
-- Content Intelligence queue
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.create_content_run_queue(
  p_action_decision jsonb,
  p_content_run jsonb,
  p_usage_event jsonb
)
RETURNS jsonb
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  v_action_decision_id uuid := (p_action_decision->>'id')::uuid;
  v_run_id uuid := (p_content_run->>'id')::uuid;
  v_user_id uuid := (p_content_run->>'user_id')::uuid;
  v_usage_event_id uuid := (p_usage_event->>'id')::uuid;
  v_estimated_credits numeric(12, 2) := COALESCE((p_content_run->>'estimated_credits')::numeric, 0);
  v_reserved_credits numeric(12, 2) := COALESCE((p_content_run->>'reserved_credits')::numeric, 0);
  v_credits_enforced boolean := COALESCE((p_content_run->'metadata'->>'credits_enforced')::boolean, false);
  v_remaining_to_reserve numeric(12, 2) := COALESCE((p_usage_event->>'credit_units')::numeric, 0);
  v_take numeric(12, 2);
  v_grant record;
  v_reserved_breakdown jsonb := '[]'::jsonb;
  v_credit_ledger_id uuid := gen_random_uuid();
  v_reservation_id uuid := gen_random_uuid();
BEGIN
  IF v_action_decision_id IS NULL
    OR v_run_id IS NULL
    OR v_user_id IS NULL
    OR v_usage_event_id IS NULL
  THEN
    RAISE EXCEPTION 'content queue payload is missing required ids';
  END IF;

  IF v_estimated_credits <= 0 THEN
    RAISE EXCEPTION 'content queue payload must include positive estimated credits';
  END IF;

  IF (p_usage_event->>'credit_units')::numeric IS DISTINCT FROM v_estimated_credits THEN
    RAISE EXCEPTION 'usage event credits do not match content run estimated credits';
  END IF;

  IF v_credits_enforced AND v_reserved_credits IS DISTINCT FROM v_estimated_credits THEN
    RAISE EXCEPTION 'content run reserved credits must match estimated credits when enforcement is enabled';
  END IF;

  IF NOT v_credits_enforced AND v_reserved_credits <> 0 THEN
    RAISE EXCEPTION 'content run reserved credits must be zero when enforcement is disabled';
  END IF;

  IF COALESCE((p_action_decision->>'allowed')::boolean, false) IS NOT TRUE THEN
    RAISE EXCEPTION 'content queue action decision must be allowed';
  END IF;

  IF (p_action_decision->>'user_id')::uuid IS DISTINCT FROM v_user_id THEN
    RAISE EXCEPTION 'action decision user_id does not match content run user_id';
  END IF;

  IF p_action_decision->>'resource_id' IS DISTINCT FROM v_run_id::text THEN
    RAISE EXCEPTION 'action decision resource_id does not match content run id';
  END IF;

  IF p_action_decision->>'resource_type' IS DISTINCT FROM 'content_run' THEN
    RAISE EXCEPTION 'action decision resource_type must be content_run';
  END IF;

  IF (p_usage_event->>'user_id')::uuid IS DISTINCT FROM v_user_id THEN
    RAISE EXCEPTION 'usage event user_id does not match content run user_id';
  END IF;

  IF (p_usage_event->>'action_decision_id')::uuid IS DISTINCT FROM v_action_decision_id THEN
    RAISE EXCEPTION 'usage event action_decision_id does not match action decision id';
  END IF;

  IF p_usage_event->>'resource_id' IS DISTINCT FROM v_run_id::text THEN
    RAISE EXCEPTION 'usage event resource_id does not match content run id';
  END IF;

  IF p_usage_event->>'resource_type' IS DISTINCT FROM 'content_run' THEN
    RAISE EXCEPTION 'usage event resource_type must be content_run';
  END IF;

  IF v_credits_enforced THEN
    IF p_usage_event->>'event_type' IS DISTINCT FROM 'reservation' THEN
      RAISE EXCEPTION 'enforced content usage event_type must be reservation';
    END IF;
    IF p_usage_event->>'status' IS DISTINCT FROM 'reserved' THEN
      RAISE EXCEPTION 'enforced content usage status must be reserved';
    END IF;
  END IF;

  INSERT INTO public.action_decisions (
    id,
    action_name,
    actor_type,
    actor_id,
    source,
    user_id,
    allowed,
    reason,
    required_scope,
    estimated_credits,
    limits_applied,
    requested_work,
    resource_type,
    resource_id,
    idempotency_key,
    metadata
  )
  VALUES (
    v_action_decision_id,
    p_action_decision->>'action_name',
    p_action_decision->>'actor_type',
    p_action_decision->>'actor_id',
    p_action_decision->>'source',
    (p_action_decision->>'user_id')::uuid,
    COALESCE((p_action_decision->>'allowed')::boolean, false),
    p_action_decision->>'reason',
    p_action_decision->>'required_scope',
    COALESCE((p_action_decision->>'estimated_credits')::numeric, 0),
    COALESCE(p_action_decision->'limits_applied', '{}'::jsonb),
    COALESCE(p_action_decision->'requested_work', '{}'::jsonb),
    p_action_decision->>'resource_type',
    p_action_decision->>'resource_id',
    p_action_decision->>'idempotency_key',
    COALESCE(p_action_decision->'metadata', '{}'::jsonb)
  );

  INSERT INTO public.content_runs (
    id,
    user_id,
    test_id,
    action_decision_id,
    source,
    created_by_actor_type,
    created_by_actor_id,
    status,
    url,
    language,
    country,
    analysis_depth,
    extraction_mode,
    estimated_credits,
    reserved_credits,
    idempotency_key,
    metadata
  )
  VALUES (
    v_run_id,
    v_user_id,
    NULLIF(p_content_run->>'test_id', '')::uuid,
    v_action_decision_id,
    p_content_run->>'source',
    p_content_run->>'created_by_actor_type',
    p_content_run->>'created_by_actor_id',
    COALESCE(p_content_run->>'status', 'queued'),
    p_content_run->>'url',
    COALESCE(p_content_run->>'language', 'en'),
    COALESCE(p_content_run->>'country', 'US'),
    COALESCE(p_content_run->>'analysis_depth', 'full'),
    COALESCE(p_content_run->>'extraction_mode', 'ssr'),
    v_estimated_credits,
    v_reserved_credits,
    p_content_run->>'idempotency_key',
    COALESCE(p_content_run->'metadata', '{}'::jsonb)
  );

  INSERT INTO public.usage_events (
    id,
    user_id,
    source,
    actor_type,
    actor_token_id,
    action_name,
    resource_type,
    resource_id,
    action_decision_id,
    event_type,
    raw_units,
    credit_units,
    prompt_count,
    probe_count,
    status,
    idempotency_key,
    metadata
  )
  VALUES (
    v_usage_event_id,
    (p_usage_event->>'user_id')::uuid,
    p_usage_event->>'source',
    p_usage_event->>'actor_type',
    p_usage_event->>'actor_token_id',
    p_usage_event->>'action_name',
    p_usage_event->>'resource_type',
    p_usage_event->>'resource_id',
    (p_usage_event->>'action_decision_id')::uuid,
    p_usage_event->>'event_type',
    COALESCE((p_usage_event->>'raw_units')::numeric, 0),
    COALESCE((p_usage_event->>'credit_units')::numeric, 0),
    COALESCE((p_usage_event->>'prompt_count')::integer, 0),
    COALESCE((p_usage_event->>'probe_count')::integer, 0),
    p_usage_event->>'status',
    p_usage_event->>'idempotency_key',
    COALESCE(p_usage_event->'metadata', '{}'::jsonb)
  );

  IF v_credits_enforced THEN
    FOR v_grant IN
      SELECT id, remaining_credit_units
      FROM public.credit_grants
      WHERE user_id = v_user_id
        AND remaining_credit_units > 0
        AND (expires_at IS NULL OR expires_at > now())
      ORDER BY expires_at NULLS LAST, created_at, id
      FOR UPDATE
    LOOP
      EXIT WHEN v_remaining_to_reserve <= 0;
      v_take := LEAST(v_grant.remaining_credit_units, v_remaining_to_reserve);

      UPDATE public.credit_grants
      SET remaining_credit_units = remaining_credit_units - v_take
      WHERE id = v_grant.id;

      v_reserved_breakdown := v_reserved_breakdown || jsonb_build_array(
        jsonb_build_object(
          'grant_id', v_grant.id,
          'credit_units', v_take
        )
      );
      v_remaining_to_reserve := v_remaining_to_reserve - v_take;
    END LOOP;

    IF v_remaining_to_reserve > 0 THEN
      RAISE EXCEPTION 'insufficient credits to reserve content run';
    END IF;

    INSERT INTO public.credit_ledger (
      id,
      user_id,
      action_decision_id,
      usage_event_id,
      run_id,
      action_name,
      entry_type,
      credit_units,
      reservation_id,
      status,
      idempotency_key,
      metadata
    )
    VALUES (
      v_credit_ledger_id,
      v_user_id,
      v_action_decision_id,
      v_usage_event_id,
      NULL,
      p_usage_event->>'action_name',
      'reservation',
      -v_estimated_credits,
      v_reservation_id,
      'pending',
      p_usage_event->>'idempotency_key',
      jsonb_build_object(
        'resource_type', 'content_run',
        'resource_id', v_run_id,
        'credit_units_requested', v_estimated_credits,
        'credit_units_reserved', v_estimated_credits,
        'grants', v_reserved_breakdown
      )
    );

    UPDATE public.action_decisions
    SET reserved_credit_ledger_id = v_credit_ledger_id
    WHERE id = v_action_decision_id;
  END IF;

  RETURN jsonb_build_object(
    'action_decision_id', v_action_decision_id,
    'run_id', v_run_id,
    'estimated_credits', v_estimated_credits,
    'reserved_credit_ledger_id', CASE WHEN v_credits_enforced THEN v_credit_ledger_id ELSE NULL END,
    'reserved_credits', CASE WHEN v_credits_enforced THEN v_estimated_credits ELSE 0 END
  );
END;
$$;

COMMENT ON FUNCTION public.create_content_run_queue(jsonb, jsonb, jsonb) IS
  'Service-role only transaction for creating a queued standalone Content Intelligence run. When credits_enforced=true, it atomically reserves credits from credit_grants and writes a pending credit_ledger reservation.';

CREATE OR REPLACE FUNCTION public.claim_content_runs(
  p_limit integer DEFAULT 5,
  p_worker_id text DEFAULT NULL,
  p_lease_seconds integer DEFAULT 900
)
RETURNS jsonb
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  v_limit integer := GREATEST(1, LEAST(COALESCE(p_limit, 5), 20));
  v_worker_id text := NULLIF(BTRIM(COALESCE(p_worker_id, '')), '');
  v_lease_seconds integer := GREATEST(60, LEAST(COALESCE(p_lease_seconds, 900), 3600));
  v_lease_expires_at timestamptz := now() + make_interval(secs => v_lease_seconds);
  v_claimed jsonb := '[]'::jsonb;
BEGIN
  IF v_worker_id IS NULL THEN
    RAISE EXCEPTION 'worker_id is required';
  END IF;

  WITH candidates AS (
    SELECT r.id
    FROM public.content_runs r
    WHERE r.status IN ('queued', 'running')
      AND (
        r.status = 'queued'
        OR r.lease_expires_at IS NULL
        OR r.lease_expires_at <= now()
      )
    ORDER BY r.created_at, r.id
    LIMIT v_limit
    FOR UPDATE SKIP LOCKED
  ),
  claimed AS (
    UPDATE public.content_runs r
    SET
      status = 'running',
      started_at = COALESCE(r.started_at, now()),
      worker_id = v_worker_id,
      lease_expires_at = v_lease_expires_at,
      metadata = jsonb_set(
        COALESCE(r.metadata, '{}'::jsonb),
        '{lease}',
        jsonb_build_object(
          'worker_id', v_worker_id,
          'claimed_at', now(),
          'lease_expires_at', v_lease_expires_at
        ),
        true
      )
    FROM candidates c
    WHERE r.id = c.id
    RETURNING r.*
  )
  SELECT COALESCE(
    jsonb_agg(
      jsonb_build_object(
        'id', claimed.id,
        'user_id', claimed.user_id,
        'test_id', claimed.test_id,
        'url', claimed.url,
        'language', claimed.language,
        'country', claimed.country,
        'analysis_depth', claimed.analysis_depth,
        'extraction_mode', claimed.extraction_mode,
        'source', claimed.source,
        'worker_id', claimed.worker_id,
        'lease_expires_at', claimed.lease_expires_at,
        'metadata', claimed.metadata
      )
      ORDER BY claimed.created_at, claimed.id
    ),
    '[]'::jsonb
  )
  INTO v_claimed
  FROM claimed;

  RETURN jsonb_build_object(
    'claimed_count', jsonb_array_length(v_claimed),
    'lease_seconds', v_lease_seconds,
    'worker_id', v_worker_id,
    'runs', v_claimed
  );
END;
$$;

COMMENT ON FUNCTION public.claim_content_runs(integer, text, integer) IS
  'Service-role only worker lease function for claiming queued or expired standalone Content Intelligence runs.';

CREATE OR REPLACE FUNCTION public.settle_content_run_credits(
  p_run_id uuid,
  p_terminal_status text,
  p_settled_credits numeric DEFAULT 0,
  p_metadata jsonb DEFAULT '{}'::jsonb
)
RETURNS jsonb
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  v_run public.content_runs%ROWTYPE;
  v_usage public.usage_events%ROWTYPE;
  v_ledger public.credit_ledger%ROWTYPE;
  v_reserved_credits numeric(12, 2) := 0;
  v_settled_credits numeric(12, 2) := COALESCE(p_settled_credits, 0);
  v_release_credits numeric(12, 2) := 0;
  v_release_remaining numeric(12, 2) := 0;
  v_item jsonb;
  v_grant_id uuid;
  v_item_credits numeric(12, 2);
  v_release_take numeric(12, 2);
  v_usage_status text := CASE
    WHEN p_terminal_status = 'completed' THEN 'settled'
    WHEN p_terminal_status = 'released' THEN 'released'
    ELSE 'failed'
  END;
  v_ledger_status text;
BEGIN
  IF p_run_id IS NULL THEN
    RAISE EXCEPTION 'content run id is required';
  END IF;

  IF v_settled_credits < 0 THEN
    RAISE EXCEPTION 'settled credits cannot be negative';
  END IF;

  SELECT *
  INTO v_run
  FROM public.content_runs
  WHERE id = p_run_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'content run not found';
  END IF;

  SELECT *
  INTO v_usage
  FROM public.usage_events
  WHERE resource_type = 'content_run'
    AND resource_id = p_run_id::text
    AND action_decision_id = v_run.action_decision_id
  ORDER BY created_at DESC
  LIMIT 1
  FOR UPDATE;

  IF NOT FOUND THEN
    RETURN jsonb_build_object(
      'run_id', p_run_id,
      'status', 'no_usage_event'
    );
  END IF;

  SELECT *
  INTO v_ledger
  FROM public.credit_ledger
  WHERE action_decision_id = v_run.action_decision_id
    AND usage_event_id = v_usage.id
    AND entry_type = 'reservation'
  ORDER BY created_at DESC
  LIMIT 1
  FOR UPDATE;

  IF NOT FOUND THEN
    UPDATE public.usage_events
    SET
      status = v_usage_status,
      metadata = COALESCE(metadata, '{}'::jsonb) || COALESCE(p_metadata, '{}'::jsonb) || jsonb_build_object(
        'credits_enforced', false,
        'settled_credits', v_settled_credits,
        'settled_at', now()
      )
    WHERE id = v_usage.id;

    RETURN jsonb_build_object(
      'run_id', p_run_id,
      'status', 'no_credit_reservation'
    );
  END IF;

  IF v_ledger.status <> 'pending' THEN
    RETURN jsonb_build_object(
      'run_id', p_run_id,
      'status', 'already_final',
      'ledger_status', v_ledger.status
    );
  END IF;

  v_reserved_credits := ABS(v_ledger.credit_units);
  IF v_settled_credits > v_reserved_credits THEN
    RAISE EXCEPTION 'settled credits cannot exceed reserved credits';
  END IF;

  v_release_credits := v_reserved_credits - v_settled_credits;
  v_release_remaining := v_release_credits;

  IF v_release_remaining > 0 THEN
    FOR v_item IN
      SELECT value
      FROM jsonb_array_elements(COALESCE(v_ledger.metadata->'grants', '[]'::jsonb))
    LOOP
      EXIT WHEN v_release_remaining <= 0;
      v_grant_id := (v_item->>'grant_id')::uuid;
      v_item_credits := COALESCE((v_item->>'credit_units')::numeric, 0);
      v_release_take := LEAST(v_item_credits, v_release_remaining);

      IF v_grant_id IS NOT NULL AND v_release_take > 0 THEN
        UPDATE public.credit_grants
        SET remaining_credit_units = remaining_credit_units + v_release_take
        WHERE id = v_grant_id;
        v_release_remaining := v_release_remaining - v_release_take;
      END IF;
    END LOOP;

    IF v_release_remaining > 0 THEN
      RAISE EXCEPTION 'could not release all reserved content run credits';
    END IF;
  END IF;

  v_ledger_status := CASE
    WHEN v_settled_credits > 0 THEN 'settled'
    ELSE 'released'
  END;

  UPDATE public.credit_ledger
  SET
    status = v_ledger_status,
    metadata = COALESCE(metadata, '{}'::jsonb) || COALESCE(p_metadata, '{}'::jsonb) || jsonb_build_object(
      'settled_credits', v_settled_credits,
      'released_credits', v_release_credits,
      'reserved_credits', v_reserved_credits,
      'terminal_status', p_terminal_status,
      'settled_at', now()
    )
  WHERE id = v_ledger.id;

  UPDATE public.usage_events
  SET
    status = v_usage_status,
    metadata = COALESCE(metadata, '{}'::jsonb) || COALESCE(p_metadata, '{}'::jsonb) || jsonb_build_object(
      'credits_enforced', true,
      'settled_credits', v_settled_credits,
      'released_credits', v_release_credits,
      'settled_at', now()
    )
  WHERE id = v_usage.id;

  UPDATE public.content_runs
  SET
    settled_credits = v_settled_credits,
    reserved_credits = v_reserved_credits
  WHERE id = p_run_id;

  RETURN jsonb_build_object(
    'run_id', p_run_id,
    'status', v_ledger_status,
    'reserved_credits', v_reserved_credits,
    'settled_credits', v_settled_credits,
    'released_credits', v_release_credits
  );
END;
$$;

COMMENT ON FUNCTION public.settle_content_run_credits(uuid, text, numeric, jsonb) IS
  'Service-role only settlement/release helper for standalone Content Intelligence credit reservations.';

-- ---------------------------------------------------------------------------
-- One-off action credits and the settlement queue
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.reserve_one_off_action_credits(
  p_action_decision jsonb,
  p_usage_event jsonb
)
RETURNS jsonb
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  v_action_decision_id uuid := (p_action_decision->>'id')::uuid;
  v_user_id uuid := (p_action_decision->>'user_id')::uuid;
  v_usage_event_id uuid := (p_usage_event->>'id')::uuid;
  v_estimated_credits numeric(12, 2) := COALESCE((p_action_decision->>'estimated_credits')::numeric, 0);
  v_usage_credits numeric(12, 2) := COALESCE((p_usage_event->>'credit_units')::numeric, 0);
  v_remaining_to_reserve numeric(12, 2) := COALESCE((p_usage_event->>'credit_units')::numeric, 0);
  v_take numeric(12, 2);
  v_grant record;
  v_reserved_breakdown jsonb := '[]'::jsonb;
  v_credit_ledger_id uuid := gen_random_uuid();
  v_reservation_id uuid := gen_random_uuid();
BEGIN
  IF v_action_decision_id IS NULL
    OR v_user_id IS NULL
    OR v_usage_event_id IS NULL
  THEN
    RAISE EXCEPTION 'one-off action payload is missing required ids';
  END IF;

  IF v_estimated_credits <= 0 THEN
    RAISE EXCEPTION 'one-off action must include positive estimated credits';
  END IF;

  IF v_usage_credits IS DISTINCT FROM v_estimated_credits THEN
    RAISE EXCEPTION 'usage event credits do not match one-off action estimated credits';
  END IF;

  IF COALESCE((p_action_decision->>'allowed')::boolean, false) IS NOT TRUE THEN
    RAISE EXCEPTION 'one-off action decision must be allowed';
  END IF;

  IF (p_usage_event->>'user_id')::uuid IS DISTINCT FROM v_user_id THEN
    RAISE EXCEPTION 'usage event user_id does not match action decision user_id';
  END IF;

  IF (p_usage_event->>'action_decision_id')::uuid IS DISTINCT FROM v_action_decision_id THEN
    RAISE EXCEPTION 'usage event action_decision_id does not match action decision id';
  END IF;

  IF p_action_decision->>'resource_type' IS DISTINCT FROM 'one_off_action' THEN
    RAISE EXCEPTION 'action decision resource_type must be one_off_action';
  END IF;

  IF p_usage_event->>'resource_type' IS DISTINCT FROM 'one_off_action' THEN
    RAISE EXCEPTION 'usage event resource_type must be one_off_action';
  END IF;

  IF p_action_decision->>'resource_id' IS DISTINCT FROM v_action_decision_id::text THEN
    RAISE EXCEPTION 'action decision resource_id must match action id for one-off actions';
  END IF;

  IF p_usage_event->>'resource_id' IS DISTINCT FROM v_action_decision_id::text THEN
    RAISE EXCEPTION 'usage event resource_id must match action id for one-off actions';
  END IF;

  IF p_usage_event->>'event_type' IS DISTINCT FROM 'reservation' THEN
    RAISE EXCEPTION 'one-off usage event_type must be reservation';
  END IF;

  IF p_usage_event->>'status' IS DISTINCT FROM 'reserved' THEN
    RAISE EXCEPTION 'one-off usage status must be reserved';
  END IF;

  INSERT INTO public.action_decisions (
    id,
    action_name,
    actor_type,
    actor_id,
    source,
    user_id,
    allowed,
    reason,
    required_scope,
    estimated_credits,
    limits_applied,
    requested_work,
    resource_type,
    resource_id,
    idempotency_key,
    metadata
  )
  VALUES (
    v_action_decision_id,
    p_action_decision->>'action_name',
    p_action_decision->>'actor_type',
    p_action_decision->>'actor_id',
    p_action_decision->>'source',
    v_user_id,
    true,
    COALESCE(p_action_decision->>'reason', 'allowed'),
    p_action_decision->>'required_scope',
    v_estimated_credits,
    COALESCE(p_action_decision->'limits_applied', '{}'::jsonb),
    COALESCE(p_action_decision->'requested_work', '{}'::jsonb),
    p_action_decision->>'resource_type',
    p_action_decision->>'resource_id',
    p_action_decision->>'idempotency_key',
    COALESCE(p_action_decision->'metadata', '{}'::jsonb)
  );

  INSERT INTO public.usage_events (
    id,
    user_id,
    source,
    actor_type,
    actor_token_id,
    action_name,
    resource_type,
    resource_id,
    action_decision_id,
    event_type,
    raw_units,
    credit_units,
    prompt_count,
    probe_count,
    status,
    idempotency_key,
    metadata
  )
  VALUES (
    v_usage_event_id,
    v_user_id,
    p_usage_event->>'source',
    p_usage_event->>'actor_type',
    p_usage_event->>'actor_token_id',
    p_usage_event->>'action_name',
    p_usage_event->>'resource_type',
    p_usage_event->>'resource_id',
    v_action_decision_id,
    p_usage_event->>'event_type',
    COALESCE((p_usage_event->>'raw_units')::numeric, 0),
    v_usage_credits,
    COALESCE((p_usage_event->>'prompt_count')::integer, 0),
    COALESCE((p_usage_event->>'probe_count')::integer, 0),
    p_usage_event->>'status',
    p_usage_event->>'idempotency_key',
    COALESCE(p_usage_event->'metadata', '{}'::jsonb)
  );

  FOR v_grant IN
    SELECT id, remaining_credit_units
    FROM public.credit_grants
    WHERE user_id = v_user_id
      AND remaining_credit_units > 0
      AND (expires_at IS NULL OR expires_at > now())
    ORDER BY expires_at NULLS LAST, created_at, id
    FOR UPDATE
  LOOP
    EXIT WHEN v_remaining_to_reserve <= 0;
    v_take := LEAST(v_grant.remaining_credit_units, v_remaining_to_reserve);

    UPDATE public.credit_grants
    SET remaining_credit_units = remaining_credit_units - v_take
    WHERE id = v_grant.id;

    v_reserved_breakdown := v_reserved_breakdown || jsonb_build_array(
      jsonb_build_object(
        'grant_id', v_grant.id,
        'credit_units', v_take
      )
    );
    v_remaining_to_reserve := v_remaining_to_reserve - v_take;
  END LOOP;

  IF v_remaining_to_reserve > 0 THEN
    RAISE EXCEPTION 'insufficient credits to reserve one-off action';
  END IF;

  INSERT INTO public.credit_ledger (
    id,
    user_id,
    action_decision_id,
    usage_event_id,
    run_id,
    action_name,
    entry_type,
    credit_units,
    reservation_id,
    status,
    idempotency_key,
    metadata
  )
  VALUES (
    v_credit_ledger_id,
    v_user_id,
    v_action_decision_id,
    v_usage_event_id,
    NULL,
    p_usage_event->>'action_name',
    'reservation',
    -v_estimated_credits,
    v_reservation_id,
    'pending',
    p_usage_event->>'idempotency_key',
    jsonb_build_object(
      'resource_type', 'one_off_action',
      'resource_id', v_action_decision_id,
      'credit_units_requested', v_estimated_credits,
      'credit_units_reserved', v_estimated_credits,
      'grants', v_reserved_breakdown
    )
  );

  UPDATE public.action_decisions
  SET reserved_credit_ledger_id = v_credit_ledger_id
  WHERE id = v_action_decision_id;

  RETURN jsonb_build_object(
    'action_decision_id', v_action_decision_id,
    'usage_event_id', v_usage_event_id,
    'reserved_credit_ledger_id', v_credit_ledger_id,
    'reservation_id', v_reservation_id,
    'reserved_credits', v_estimated_credits
  );
END;
$$;

COMMENT ON FUNCTION public.reserve_one_off_action_credits(jsonb, jsonb) IS
  'Service-role only transaction for reserving credits before synchronous one-off API/MCP actions.';

CREATE OR REPLACE FUNCTION public.settle_one_off_action_credits(
  p_action_decision_id uuid,
  p_terminal_status text,
  p_settled_credits numeric DEFAULT 0,
  p_metadata jsonb DEFAULT '{}'::jsonb
)
RETURNS jsonb
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  v_action public.action_decisions%ROWTYPE;
  v_usage public.usage_events%ROWTYPE;
  v_ledger public.credit_ledger%ROWTYPE;
  v_reserved_credits numeric(12, 2) := 0;
  v_settled_credits numeric(12, 2) := COALESCE(p_settled_credits, 0);
  v_release_credits numeric(12, 2) := 0;
  v_release_remaining numeric(12, 2) := 0;
  v_item jsonb;
  v_grant_id uuid;
  v_item_credits numeric(12, 2);
  v_release_take numeric(12, 2);
  v_usage_status text := CASE
    WHEN p_terminal_status = 'completed' THEN 'settled'
    WHEN p_terminal_status = 'released' THEN 'released'
    ELSE 'failed'
  END;
  v_ledger_status text;
BEGIN
  IF p_action_decision_id IS NULL THEN
    RAISE EXCEPTION 'one-off action decision id is required';
  END IF;

  IF v_settled_credits < 0 THEN
    RAISE EXCEPTION 'settled credits cannot be negative';
  END IF;

  SELECT *
  INTO v_action
  FROM public.action_decisions
  WHERE id = p_action_decision_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'one-off action decision not found';
  END IF;

  SELECT *
  INTO v_usage
  FROM public.usage_events
  WHERE resource_type = 'one_off_action'
    AND resource_id = p_action_decision_id::text
    AND action_decision_id = p_action_decision_id
  ORDER BY created_at DESC
  LIMIT 1
  FOR UPDATE;

  IF NOT FOUND THEN
    RETURN jsonb_build_object(
      'action_decision_id', p_action_decision_id,
      'status', 'no_usage_event'
    );
  END IF;

  SELECT *
  INTO v_ledger
  FROM public.credit_ledger
  WHERE action_decision_id = p_action_decision_id
    AND usage_event_id = v_usage.id
    AND entry_type = 'reservation'
  ORDER BY created_at DESC
  LIMIT 1
  FOR UPDATE;

  IF NOT FOUND THEN
    UPDATE public.usage_events
    SET
      status = v_usage_status,
      metadata = COALESCE(metadata, '{}'::jsonb) || COALESCE(p_metadata, '{}'::jsonb) || jsonb_build_object(
        'credits_enforced', false,
        'settled_credits', v_settled_credits,
        'settled_at', now()
      )
    WHERE id = v_usage.id;

    RETURN jsonb_build_object(
      'action_decision_id', p_action_decision_id,
      'status', 'no_credit_reservation'
    );
  END IF;

  IF v_ledger.status <> 'pending' THEN
    RETURN jsonb_build_object(
      'action_decision_id', p_action_decision_id,
      'status', 'already_final',
      'ledger_status', v_ledger.status
    );
  END IF;

  v_reserved_credits := ABS(v_ledger.credit_units);
  IF v_settled_credits > v_reserved_credits THEN
    RAISE EXCEPTION 'settled credits cannot exceed reserved credits';
  END IF;

  v_release_credits := v_reserved_credits - v_settled_credits;
  v_release_remaining := v_release_credits;

  IF v_release_remaining > 0 THEN
    FOR v_item IN
      SELECT value
      FROM jsonb_array_elements(COALESCE(v_ledger.metadata->'grants', '[]'::jsonb))
    LOOP
      EXIT WHEN v_release_remaining <= 0;
      v_grant_id := (v_item->>'grant_id')::uuid;
      v_item_credits := COALESCE((v_item->>'credit_units')::numeric, 0);
      v_release_take := LEAST(v_item_credits, v_release_remaining);

      IF v_grant_id IS NOT NULL AND v_release_take > 0 THEN
        UPDATE public.credit_grants
        SET remaining_credit_units = remaining_credit_units + v_release_take
        WHERE id = v_grant_id;
        v_release_remaining := v_release_remaining - v_release_take;
      END IF;
    END LOOP;

    IF v_release_remaining > 0 THEN
      RAISE EXCEPTION 'could not release all reserved one-off action credits';
    END IF;
  END IF;

  v_ledger_status := CASE
    WHEN v_settled_credits > 0 THEN 'settled'
    ELSE 'released'
  END;

  UPDATE public.credit_ledger
  SET
    status = v_ledger_status,
    metadata = COALESCE(metadata, '{}'::jsonb) || COALESCE(p_metadata, '{}'::jsonb) || jsonb_build_object(
      'settled_credits', v_settled_credits,
      'released_credits', v_release_credits,
      'reserved_credits', v_reserved_credits,
      'terminal_status', p_terminal_status,
      'settled_at', now()
    )
  WHERE id = v_ledger.id;

  UPDATE public.usage_events
  SET
    status = v_usage_status,
    metadata = COALESCE(metadata, '{}'::jsonb) || COALESCE(p_metadata, '{}'::jsonb) || jsonb_build_object(
      'credits_enforced', true,
      'settled_credits', v_settled_credits,
      'released_credits', v_release_credits,
      'settled_at', now()
    )
  WHERE id = v_usage.id;

  RETURN jsonb_build_object(
    'action_decision_id', p_action_decision_id,
    'status', v_ledger_status,
    'reserved_credits', v_reserved_credits,
    'settled_credits', v_settled_credits,
    'released_credits', v_release_credits
  );
END;
$$;

COMMENT ON FUNCTION public.settle_one_off_action_credits(uuid, text, numeric, jsonb) IS
  'Service-role only settlement/release helper for synchronous one-off API/MCP action credit reservations.';

CREATE OR REPLACE FUNCTION public.record_credit_settlement(
  p_resource_type text, p_resource_id uuid, p_terminal_status text,
  p_settled_credits numeric, p_metadata jsonb DEFAULT '{}'::jsonb
) RETURNS jsonb LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
DECLARE v_job public.credit_settlement_jobs%ROWTYPE; v_user_id uuid;
BEGIN
  IF p_resource_type = 'content_run' THEN
    SELECT user_id INTO STRICT v_user_id FROM public.content_runs WHERE id = p_resource_id;
  ELSIF p_resource_type = 'one_off_action' THEN
    SELECT user_id INTO STRICT v_user_id FROM public.action_decisions WHERE id = p_resource_id AND resource_type = 'one_off_action';
  ELSE
    RAISE EXCEPTION 'unsupported settlement resource';
  END IF;
  INSERT INTO public.credit_settlement_jobs(resource_type, resource_id, user_id, terminal_status, settled_credits, metadata)
  VALUES (p_resource_type, p_resource_id, v_user_id, p_terminal_status, p_settled_credits, COALESCE(p_metadata, '{}'::jsonb))
  ON CONFLICT DO NOTHING;
  SELECT * INTO STRICT v_job FROM public.credit_settlement_jobs
  WHERE resource_type = p_resource_type AND resource_id = p_resource_id FOR UPDATE;
  IF v_job.terminal_status <> p_terminal_status OR v_job.settled_credits <> p_settled_credits THEN
    RAISE EXCEPTION 'settlement outcome is already recorded with different amounts';
  END IF;
  RETURN jsonb_build_object('status', CASE WHEN v_job.completed_at IS NULL THEN 'pending' ELSE 'completed' END);
END $$;

CREATE OR REPLACE FUNCTION public.apply_credit_settlement(p_resource_type text, p_resource_id uuid)
RETURNS jsonb LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
DECLARE
  v_job public.credit_settlement_jobs%ROWTYPE;
  v_result jsonb;
  v_ledger public.credit_ledger%ROWTYPE;
  v_action_id uuid;
BEGIN
  SELECT * INTO STRICT v_job FROM public.credit_settlement_jobs
  WHERE resource_type = p_resource_type AND resource_id = p_resource_id FOR UPDATE;
  IF v_job.completed_at IS NOT NULL THEN RETURN v_job.result; END IF;
  IF p_resource_type = 'content_run' THEN
    v_result := public.settle_content_run_credits(p_resource_id, v_job.terminal_status, v_job.settled_credits, v_job.metadata);
    SELECT action_decision_id INTO v_action_id FROM public.content_runs WHERE id = p_resource_id;
  ELSE
    v_result := public.settle_one_off_action_credits(p_resource_id, v_job.terminal_status, v_job.settled_credits, v_job.metadata);
    v_action_id := p_resource_id;
  END IF;
  IF COALESCE(v_result->>'status', '') NOT IN ('settled', 'released', 'already_final') THEN
    RAISE EXCEPTION 'settlement did not find a valid reservation: %', v_result->>'status';
  END IF;
  SELECT * INTO STRICT v_ledger FROM public.credit_ledger
  WHERE action_decision_id = v_action_id AND entry_type = 'reservation'
  ORDER BY created_at DESC LIMIT 1;
  IF v_ledger.status NOT IN ('settled', 'released')
     OR (v_ledger.metadata->>'settled_credits') IS NULL
     OR (v_ledger.metadata->>'settled_credits')::numeric <> v_job.settled_credits THEN
    RAISE EXCEPTION 'confirmed settlement does not match recorded outcome';
  END IF;
  v_result := jsonb_build_object(
    'status', v_ledger.status, 'settled_credits', (v_ledger.metadata->>'settled_credits')::numeric,
    'reserved_credits', abs(v_ledger.credit_units),
    'released_credits', (v_ledger.metadata->>'released_credits')::numeric
  );
  IF p_resource_type = 'content_run' THEN
    UPDATE public.content_runs SET metadata = COALESCE(metadata, '{}'::jsonb) ||
      jsonb_build_object('billing_status', v_ledger.status,
        'settled_credits', v_result->'settled_credits', 'released_credits', v_result->'released_credits')
    WHERE id = p_resource_id;
  ELSE
    -- Patch billing only, never a worker's analysis or terminal status.
    UPDATE public.runs SET ca_result = jsonb_set(ca_result, '{mcp,billing}',
      (ca_result #> '{mcp,billing}') || jsonb_build_object('status', v_ledger.status,
        'settled_credits', v_result->'settled_credits', 'released_credits', v_result->'released_credits'))
    WHERE ca_result #>> '{mcp,billing,action_decision_id}' = p_resource_id::text
      AND status NOT IN ('running', 'queued');
  END IF;
  UPDATE public.credit_settlement_jobs SET result = v_result, completed_at = now(), last_error = NULL,
    attempts = attempts + 1 WHERE resource_type = p_resource_type AND resource_id = p_resource_id;
  RETURN v_result;
END $$;

CREATE OR REPLACE FUNCTION public.reconcile_credit_settlements(p_limit integer DEFAULT 20)
RETURNS jsonb LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
DECLARE v_job record; v_completed integer := 0; v_pending integer := 0;
BEGIN
  FOR v_job IN SELECT resource_type, resource_id FROM public.credit_settlement_jobs
    WHERE completed_at IS NULL AND next_attempt_at <= now()
    ORDER BY next_attempt_at, created_at LIMIT LEAST(GREATEST(p_limit, 1), 100)
    FOR UPDATE SKIP LOCKED
  LOOP
    BEGIN
      PERFORM public.apply_credit_settlement(v_job.resource_type, v_job.resource_id);
      v_completed := v_completed + 1;
    EXCEPTION WHEN OTHERS THEN
      UPDATE public.credit_settlement_jobs SET attempts = attempts + 1, last_error = left(SQLERRM, 500),
        next_attempt_at = now() + interval '5 minutes'
      WHERE resource_type = v_job.resource_type AND resource_id = v_job.resource_id;
      v_pending := v_pending + 1;
    END;
  END LOOP;
  RETURN jsonb_build_object('completed_count', v_completed, 'pending_count', v_pending);
END $$;

-- A terminal result and its accounting instruction commit together. The claim
-- check fences both writes, including failures and responses lost in transit.
CREATE OR REPLACE FUNCTION public.refresh_saved_test_summary(p_test_id uuid)
RETURNS void LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
DECLARE v_user_id uuid; v_latest public.runs%ROWTYPE; v_last_run timestamptz;
BEGIN
  SELECT user_id INTO v_user_id FROM public.tests WHERE id = p_test_id FOR UPDATE;
  IF NOT FOUND THEN RETURN; END IF;
  SELECT * INTO v_latest FROM public.runs WHERE test_id = p_test_id AND user_id = v_user_id
    ORDER BY created_at DESC, id DESC LIMIT 1;
  IF NOT FOUND THEN RETURN; END IF;
  SELECT max(created_at) INTO v_last_run FROM public.runs
    WHERE test_id = p_test_id AND user_id = v_user_id AND status NOT IN ('queued', 'running');
  UPDATE public.tests SET status = CASE WHEN v_latest.status = 'queued' THEN 'running' ELSE v_latest.status END,
    last_run = GREATEST(last_run, v_last_run), updated_at = now() WHERE id = p_test_id;
END $$;

CREATE OR REPLACE FUNCTION public.complete_owned_content_run(
  p_table text, p_run_id uuid, p_worker_id text, p_payload jsonb
) RETURNS boolean LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
DECLARE
  v_user_id uuid;
  v_action_id uuid;
  v_old_metadata jsonb;
  v_billing jsonb;
  v_target numeric;
  v_enforced boolean;
  v_test_id uuid;
BEGIN
  IF p_payload->>'status' IS NULL OR p_payload->>'status' IN ('running', 'queued') THEN
    RAISE EXCEPTION 'terminal content status required';
  END IF;
  IF p_table = 'content_runs' THEN
    SELECT user_id, action_decision_id, metadata INTO v_user_id, v_action_id, v_old_metadata
    FROM public.content_runs WHERE id = p_run_id AND status = 'running' AND worker_id = p_worker_id FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    v_enforced := COALESCE((v_old_metadata->>'credits_enforced')::boolean, false);
    v_target := (p_payload #>> '{metadata,settlement_target_credits}')::numeric;
    UPDATE public.content_runs SET status = p_payload->>'status',
      completed_at = (p_payload->>'completed_at')::timestamptz, lease_expires_at = NULL,
      url = COALESCE(p_payload->>'url', url), ca_result = COALESCE(p_payload->'ca_result', ca_result),
      overall_score = (p_payload->>'overall_score')::numeric, overall_band = p_payload->>'overall_band',
      explanation = p_payload->>'explanation', metadata = p_payload->'metadata', settled_credits = 0,
      error_code = p_payload->>'error_code', error_message = p_payload->>'error_message'
    WHERE id = p_run_id;
  ELSIF p_table = 'runs' THEN
    SELECT user_id, ca_result #> '{mcp,billing}', test_id INTO v_user_id, v_billing, v_test_id FROM public.runs
    WHERE id = p_run_id AND status = 'running' AND ca_result #>> '{mcp,worker_id}' = p_worker_id FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    v_enforced := COALESCE((v_billing->>'credits_enforced')::boolean, false);
    v_action_id := (v_billing->>'action_decision_id')::uuid;
    v_target := (p_payload #>> '{ca_result,mcp,billing,settlement_target_credits}')::numeric;
    UPDATE public.runs SET status = p_payload->>'status', explanation = p_payload->>'explanation',
      url = COALESCE(p_payload->>'url', url), ca_result = p_payload->'ca_result',
      overall_score = (p_payload->>'overall_score')::numeric, overall_band = p_payload->>'overall_band'
    WHERE id = p_run_id;
  ELSE
    RAISE EXCEPTION 'unsupported content table';
  END IF;
  IF v_enforced THEN
    IF NOT EXISTS (SELECT 1 FROM public.action_decisions WHERE id = v_action_id AND user_id = v_user_id) THEN
      RAISE EXCEPTION 'content billing action does not belong to run owner';
    END IF;
    PERFORM public.record_credit_settlement(
      CASE WHEN p_table = 'content_runs' THEN 'content_run' ELSE 'one_off_action' END,
      CASE WHEN p_table = 'content_runs' THEN p_run_id ELSE v_action_id END,
      CASE WHEN v_target > 0 THEN 'completed' ELSE 'released' END, v_target,
      jsonb_build_object('run_id', p_run_id, 'completion_recorded_atomically', true)
    );
  END IF;
  IF v_test_id IS NOT NULL THEN PERFORM public.refresh_saved_test_summary(v_test_id); END IF;
  RETURN true;
END $$;

CREATE OR REPLACE FUNCTION public.claim_saved_content_run(p_worker_id text, p_lease_seconds integer DEFAULT 900)
RETURNS jsonb LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
DECLARE v_run public.runs%ROWTYPE; v_metadata jsonb;
BEGIN
  IF nullif(btrim(p_worker_id), '') IS NULL OR length(p_worker_id) > 200
    OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 60 AND 3600 THEN RAISE EXCEPTION 'invalid saved CI claim'; END IF;
  SELECT r.* INTO v_run FROM public.runs r
  CROSS JOIN LATERAL (SELECT COALESCE(NULLIF(r.ca_result->'mcp', '{}'::jsonb), r.ca_result->'action_metadata') AS data) m
  WHERE m.data->>'action' = 'content_intelligence.runs.create'
    AND m.data->>'source' IN ('mcp', 'api')
    AND (r.status = 'queued' OR (r.status = 'running' AND
      CASE WHEN pg_input_is_valid(m.data->>'started_at', 'timestamp with time zone')
        THEN (m.data->>'started_at')::timestamptz ELSE '-infinity'::timestamptz END
        <= now() - make_interval(secs => p_lease_seconds)))
  ORDER BY r.created_at, r.id LIMIT 1 FOR UPDATE OF r SKIP LOCKED;
  IF NOT FOUND THEN RETURN NULL; END IF;
  v_metadata := COALESCE(NULLIF(v_run.ca_result->'mcp', '{}'::jsonb), v_run.ca_result->'action_metadata') || jsonb_build_object(
    'worker_id', p_worker_id, 'started_at', now(), 'lease_seconds', p_lease_seconds);
  UPDATE public.runs SET status = 'running', explanation = 'Content Intelligence run running.',
    ca_result = jsonb_set(v_run.ca_result, '{mcp}', v_metadata)
  WHERE id = v_run.id RETURNING * INTO v_run;
  RETURN to_jsonb(v_run);
END $$;

-- ---------------------------------------------------------------------------
-- Scheduler
-- ---------------------------------------------------------------------------

-- A browser cannot read private claims. This trigger may only reject deletion;
-- it cannot expose rows or modify credits. Account-deletion cascades still work.
CREATE OR REPLACE FUNCTION public.guard_active_scheduled_test_delete() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.profiles WHERE id = OLD.user_id)
    AND EXISTS (SELECT 1 FROM public.scheduled_test_claims WHERE test_id = OLD.id AND state IN ('executing', 'held')) THEN
    RAISE EXCEPTION 'This test has an active scheduled run. Wait for completion or contact support before deleting it.'
      USING ERRCODE = '55000';
  END IF;
  RETURN OLD;
END $$;

DROP TRIGGER IF EXISTS guard_active_scheduled_test_delete ON public.tests;
CREATE TRIGGER guard_active_scheduled_test_delete
BEFORE DELETE ON public.tests
FOR EACH ROW EXECUTE FUNCTION public.guard_active_scheduled_test_delete();

CREATE OR REPLACE FUNCTION public.claim_due_scheduled_test() RETURNS jsonb
LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
DECLARE v_test public.tests%ROWTYPE; v_token uuid := gen_random_uuid();
BEGIN
  SELECT t.* INTO v_test FROM public.tests t
  LEFT JOIN public.scheduled_test_claims c ON c.test_id = t.id
  WHERE t.schedule IN ('daily', 'weekly')
    AND t.test_type IN ('content_intelligence', 'ai_citations')
    AND (t.last_run IS NULL OR t.last_run <= now() - CASE WHEN t.schedule = 'daily' THEN interval '1 day' ELSE interval '7 days' END)
    AND (c.test_id IS NULL OR (c.state IN ('completed', 'skipped') AND c.next_attempt_at <= now())
      OR (c.state = 'claimed' AND c.claimed_at < now() - interval '10 minutes'))
  ORDER BY c.claimed_at NULLS FIRST, t.last_run NULLS FIRST, t.created_at, t.id
  LIMIT 1 FOR UPDATE OF t SKIP LOCKED;
  IF NOT FOUND THEN RETURN NULL; END IF;
  INSERT INTO public.scheduled_test_claims(test_id, user_id, claim_token, state, test_snapshot)
  VALUES (v_test.id, v_test.user_id, v_token, 'claimed', to_jsonb(v_test))
  ON CONFLICT (test_id) DO UPDATE SET user_id = EXCLUDED.user_id, claim_token = EXCLUDED.claim_token,
    state = 'claimed', test_snapshot = EXCLUDED.test_snapshot, claimed_at = now(),
    next_attempt_at = now(), action_decision_id = NULL, outcome = NULL, reason = NULL
  WHERE scheduled_test_claims.state IN ('completed', 'skipped')
    OR (scheduled_test_claims.state = 'claimed' AND scheduled_test_claims.claimed_at < now() - interval '10 minutes');
  IF NOT FOUND THEN RETURN NULL; END IF;
  RETURN to_jsonb(v_test) || jsonb_build_object('_schedule_claim', v_token, '_scheduled_at', now());
END $$;

-- Lock order is saved test, then claim, then credit grants. Recheck the saved
-- configuration and ownership before reserving or executing any provider work.
CREATE OR REPLACE FUNCTION public.start_scheduled_test_claim(
  p_test_id uuid, p_claim_token uuid,
  p_action_decision jsonb DEFAULT NULL, p_usage_event jsonb DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
DECLARE v_test public.tests%ROWTYPE; v_claim public.scheduled_test_claims%ROWTYPE; v_result jsonb;
BEGIN
  SELECT * INTO STRICT v_test FROM public.tests WHERE id = p_test_id FOR UPDATE;
  SELECT * INTO STRICT v_claim FROM public.scheduled_test_claims WHERE test_id = p_test_id FOR UPDATE;
  IF v_claim.claim_token IS DISTINCT FROM p_claim_token OR v_claim.state <> 'claimed'
    OR v_claim.claimed_at < now() - interval '10 minutes' THEN
    RAISE EXCEPTION 'scheduled claim is not available';
  END IF;
  IF v_claim.user_id IS DISTINCT FROM v_test.user_id
    OR (to_jsonb(v_test) - ARRAY['status','updated_at']) IS DISTINCT FROM
       (v_claim.test_snapshot - ARRAY['status','updated_at']) THEN
    RAISE EXCEPTION 'scheduled test changed after claim';
  END IF;
  IF p_action_decision IS NOT NULL THEN
    IF (p_action_decision->>'user_id')::uuid IS DISTINCT FROM v_claim.user_id
      OR p_action_decision->>'source' IS DISTINCT FROM 'scheduler'
      OR p_action_decision #>> '{requested_work,test_id}' IS DISTINCT FROM p_test_id::text THEN
      RAISE EXCEPTION 'scheduled billing owner or resource mismatch';
    END IF;
    v_result := public.reserve_one_off_action_credits(p_action_decision, p_usage_event);
  ELSE
    IF p_usage_event IS NOT NULL THEN RAISE EXCEPTION 'unexpected scheduled usage'; END IF;
    v_result := '{}'::jsonb;
  END IF;
  UPDATE public.scheduled_test_claims SET state = 'executing',
    action_decision_id = (p_action_decision->>'id')::uuid
  WHERE test_id = p_test_id;
  RETURN v_result || jsonb_build_object('started', true);
END $$;

CREATE OR REPLACE FUNCTION public.finish_scheduled_test_claim(
  p_test_id uuid, p_claim_token uuid, p_reason text
) RETURNS boolean LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
BEGIN
  -- Only pre-execution skips retry. An uncertain reservation/paid response must
  -- remain held even if the caller did not receive the successful start response.
  UPDATE public.scheduled_test_claims SET
    state = CASE WHEN state = 'claimed' THEN 'skipped' ELSE 'held' END,
    next_attempt_at = now() + interval '10 minutes', reason = left(p_reason, 500)
  WHERE test_id = p_test_id AND claim_token = p_claim_token AND state IN ('claimed', 'executing', 'held');
  RETURN FOUND;
END $$;

-- Records the terminal run, its settlement instruction and the saved test summary
-- in one transaction. p_usage_month is accepted for compatibility and ignored.
CREATE OR REPLACE FUNCTION public.complete_scheduled_test_claim(
  p_test_id uuid, p_claim_token uuid, p_run jsonb, p_usage_month text, p_settled_credits numeric
) RETURNS jsonb LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
DECLARE v_test public.tests%ROWTYPE; v_claim public.scheduled_test_claims%ROWTYPE;
BEGIN
  SELECT * INTO STRICT v_test FROM public.tests WHERE id = p_test_id FOR UPDATE;
  SELECT * INTO STRICT v_claim FROM public.scheduled_test_claims WHERE test_id = p_test_id FOR UPDATE;
  IF v_claim.claim_token IS DISTINCT FROM p_claim_token OR v_test.user_id IS DISTINCT FROM v_claim.user_id THEN
    RAISE EXCEPTION 'scheduled claim owner mismatch';
  END IF;
  IF v_claim.state = 'completed' THEN RETURN jsonb_build_object('already_completed', true); END IF;
  IF p_settled_credits IS NULL OR p_settled_credits < 0 OR p_settled_credits >= 'Infinity'::numeric THEN
    RAISE EXCEPTION 'invalid scheduled accounting';
  END IF;
  IF v_claim.action_decision_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM public.action_decisions WHERE id = v_claim.action_decision_id
      AND user_id = v_claim.user_id AND estimated_credits >= p_settled_credits
  ) THEN RAISE EXCEPTION 'invalid scheduled settlement amount'; END IF;
  IF v_claim.state NOT IN ('executing', 'held') OR p_run->>'status' IS NULL
    OR p_run->>'status' IN ('running', 'queued') THEN
    RAISE EXCEPTION 'scheduled terminal outcome required';
  END IF;
  INSERT INTO public.runs(id, test_id, user_id, status, explanation, url, ca_result, overall_score, overall_band, created_at)
  VALUES (v_claim.claim_token, p_test_id, v_claim.user_id, p_run->>'status', p_run->>'explanation',
    p_run->>'url', p_run->'ca_result', (p_run->>'overall_score')::integer, p_run->>'overall_band', v_claim.claimed_at);
  IF v_claim.action_decision_id IS NOT NULL THEN
    PERFORM public.record_credit_settlement('one_off_action', v_claim.action_decision_id,
      CASE WHEN p_settled_credits > 0 THEN 'completed' ELSE 'released' END, p_settled_credits,
      jsonb_build_object('run_id', v_claim.claim_token, 'scheduled_test_id', p_test_id));
  END IF;
  PERFORM public.refresh_saved_test_summary(p_test_id);
  UPDATE public.scheduled_test_claims SET state = 'completed', outcome = p_run, reason = NULL
  WHERE test_id = p_test_id;
  RETURN jsonb_build_object('already_completed', false, 'run_id', v_claim.claim_token);
END $$;

-- ---------------------------------------------------------------------------
-- Reporting and administration
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.get_usage_credit_summary(p_user_id uuid, p_since timestamptz)
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
  WITH events AS (
    SELECT created_at, source, status,
      CASE WHEN status = 'settled' AND credit_units > 0
        THEN COALESCE((metadata->>'settled_credits')::numeric, credit_units)
        ELSE 0 END AS settled,
      CASE WHEN status = 'reserved' THEN GREATEST(credit_units, 0) ELSE 0 END AS pending
    FROM public.usage_events
    WHERE user_id = p_user_id AND created_at <= now()
  ), daily AS (
    SELECT (created_at AT TIME ZONE 'UTC')::date AS day, source,
      count(*) AS action_count, sum(settled) AS settled_credit_units,
      sum(pending) AS pending_credit_units
    FROM events WHERE created_at >= p_since
    GROUP BY 1, 2
  )
  SELECT jsonb_build_object(
    'used_credit_units', COALESCE((SELECT sum(settled) FROM events), 0),
    'since', p_since,
    'timezone', 'UTC',
    'daily_usage', COALESCE((SELECT jsonb_agg(to_jsonb(daily) ORDER BY day, source) FROM daily), '[]'::jsonb)
  );
$$;

-- Manual top-up for one user, for example:
--   select public.grant_admin_credits('<user id>', 5000, 'Extra credits for testing');
CREATE OR REPLACE FUNCTION public.grant_admin_credits(
  p_user_id uuid,
  p_credit_units numeric,
  p_note text DEFAULT NULL
)
RETURNS uuid
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  v_credit_units numeric(12, 2);
  v_grant_id uuid;
  v_metadata jsonb := jsonb_strip_nulls(jsonb_build_object(
    'grant_type', 'admin',
    'note', left(NULLIF(btrim(p_note), ''), 500)
  ));
BEGIN
  IF p_user_id IS NULL OR NOT EXISTS (SELECT 1 FROM public.profiles WHERE id = p_user_id) THEN
    RAISE EXCEPTION 'user not found';
  END IF;

  IF p_credit_units IS NULL OR NOT (p_credit_units > 0 AND p_credit_units < 10000000000) THEN
    RAISE EXCEPTION 'p_credit_units must be greater than 0 and less than 10000000000';
  END IF;

  v_credit_units := round(p_credit_units, 2);
  IF v_credit_units <= 0 THEN
    RAISE EXCEPTION 'p_credit_units must be at least 0.01';
  END IF;

  INSERT INTO public.credit_grants (
    user_id,
    source,
    credit_units,
    remaining_credit_units,
    metadata
  )
  VALUES (
    p_user_id,
    'admin',
    v_credit_units,
    v_credit_units,
    v_metadata
  )
  RETURNING id INTO v_grant_id;

  INSERT INTO public.credit_ledger (
    user_id,
    grant_id,
    action_name,
    entry_type,
    credit_units,
    status,
    metadata
  )
  VALUES (
    p_user_id,
    v_grant_id,
    'billing.credits.admin_grant',
    'grant',
    v_credit_units,
    'posted',
    v_metadata
  );

  RETURN v_grant_id;
END;
$$;

COMMENT ON FUNCTION public.grant_admin_credits(uuid, numeric, text) IS
  'Service-role only manual top-up: adds a credit grant and a ledger entry for one user and returns the grant id.';

-- Deletes API and MCP audit rows older than p_keep_days and returns how many rows
-- were removed. The engine scheduler calls it at most once a day. It runs as the
-- owner because the audit tables are append-only for the service role.
CREATE OR REPLACE FUNCTION public.prune_audit_events(p_keep_days integer DEFAULT 90)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_cutoff timestamptz;
  v_api_rows integer;
  v_mcp_rows integer;
BEGIN
  IF p_keep_days IS NULL OR p_keep_days < 1 THEN
    RAISE EXCEPTION 'p_keep_days must be at least 1';
  END IF;

  v_cutoff := now() - make_interval(days => LEAST(p_keep_days, 36500));

  DELETE FROM public.api_audit_events WHERE created_at < v_cutoff;
  GET DIAGNOSTICS v_api_rows = ROW_COUNT;

  DELETE FROM public.mcp_audit_events WHERE created_at < v_cutoff;
  GET DIAGNOSTICS v_mcp_rows = ROW_COUNT;

  RETURN v_api_rows + v_mcp_rows;
END;
$$;

COMMENT ON FUNCTION public.prune_audit_events(integer) IS
  'Service-role only retention job: deletes api_audit_events and mcp_audit_events rows older than p_keep_days days.';

-- ---------------------------------------------------------------------------
-- Function privileges
-- ---------------------------------------------------------------------------

-- Every function is service-role only, except get_runs_dashboard, which signed-in
-- users call from the console. Trigger functions run without EXECUTE grants.
REVOKE ALL ON FUNCTION
  public.set_updated_at(),
  public.normalize_email_domain(text),
  public.is_email_domain_blocked(text),
  public.reject_blocked_email_domain(),
  public.grant_signup_credit_balance(uuid, text, text),
  public.handle_new_user(),
  public.handle_verified_user_credit_grant(),
  public.enforce_saved_test_limit(),
  public.validate_saved_test_inputs(),
  public.get_runs_dashboard(uuid[], timestamptz),
  public.create_visibility_run_queue(jsonb, jsonb, jsonb, jsonb),
  public.claim_visibility_probes(integer, text, text, integer, integer),
  public.complete_visibility_probe(uuid, text, text, jsonb, numeric),
  public.cancel_visibility_run(uuid, uuid),
  public.expire_exhausted_visibility_probes(integer, integer, text),
  public.create_content_run_queue(jsonb, jsonb, jsonb),
  public.claim_content_runs(integer, text, integer),
  public.settle_content_run_credits(uuid, text, numeric, jsonb),
  public.reserve_one_off_action_credits(jsonb, jsonb),
  public.settle_one_off_action_credits(uuid, text, numeric, jsonb),
  public.record_credit_settlement(text, uuid, text, numeric, jsonb),
  public.apply_credit_settlement(text, uuid),
  public.reconcile_credit_settlements(integer),
  public.refresh_saved_test_summary(uuid),
  public.complete_owned_content_run(text, uuid, text, jsonb),
  public.claim_saved_content_run(text, integer),
  public.guard_active_scheduled_test_delete(),
  public.claim_due_scheduled_test(),
  public.start_scheduled_test_claim(uuid, uuid, jsonb, jsonb),
  public.finish_scheduled_test_claim(uuid, uuid, text),
  public.complete_scheduled_test_claim(uuid, uuid, jsonb, text, numeric),
  public.get_usage_credit_summary(uuid, timestamptz),
  public.grant_admin_credits(uuid, numeric, text),
  public.prune_audit_events(integer)
FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION
  public.set_updated_at(),
  public.normalize_email_domain(text),
  public.is_email_domain_blocked(text),
  public.reject_blocked_email_domain(),
  public.grant_signup_credit_balance(uuid, text, text),
  public.handle_new_user(),
  public.handle_verified_user_credit_grant(),
  public.enforce_saved_test_limit(),
  public.validate_saved_test_inputs(),
  public.get_runs_dashboard(uuid[], timestamptz),
  public.create_visibility_run_queue(jsonb, jsonb, jsonb, jsonb),
  public.claim_visibility_probes(integer, text, text, integer, integer),
  public.complete_visibility_probe(uuid, text, text, jsonb, numeric),
  public.cancel_visibility_run(uuid, uuid),
  public.expire_exhausted_visibility_probes(integer, integer, text),
  public.create_content_run_queue(jsonb, jsonb, jsonb),
  public.claim_content_runs(integer, text, integer),
  public.settle_content_run_credits(uuid, text, numeric, jsonb),
  public.reserve_one_off_action_credits(jsonb, jsonb),
  public.settle_one_off_action_credits(uuid, text, numeric, jsonb),
  public.record_credit_settlement(text, uuid, text, numeric, jsonb),
  public.apply_credit_settlement(text, uuid),
  public.reconcile_credit_settlements(integer),
  public.refresh_saved_test_summary(uuid),
  public.complete_owned_content_run(text, uuid, text, jsonb),
  public.claim_saved_content_run(text, integer),
  public.guard_active_scheduled_test_delete(),
  public.claim_due_scheduled_test(),
  public.start_scheduled_test_claim(uuid, uuid, jsonb, jsonb),
  public.finish_scheduled_test_claim(uuid, uuid, text),
  public.complete_scheduled_test_claim(uuid, uuid, jsonb, text, numeric),
  public.get_usage_credit_summary(uuid, timestamptz),
  public.grant_admin_credits(uuid, numeric, text),
  public.prune_audit_events(integer)
TO service_role;

GRANT EXECUTE ON FUNCTION public.get_runs_dashboard(uuid[], timestamptz) TO authenticated;
