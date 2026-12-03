"""Static checks of function hardening and removed objects in the baseline migration.

The embedded PostgreSQL harness in tests/db checks effective privileges on a real
database; these checks fail fast in pytest when the SQL text drifts.
"""
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
BASELINE = REPO_ROOT / "supabase/migrations/20261117000000_init.sql"

SECURITY_DEFINER = {
    "enforce_saved_test_limit",
    "grant_signup_credit_balance",
    "guard_active_scheduled_test_delete",
    "handle_new_user",
    "handle_verified_user_credit_grant",
    "is_email_domain_blocked",
    "prune_audit_events",
    "reject_blocked_email_domain",
}


def _sql() -> str:
    return BASELINE.read_text()


def _functions(sql: str) -> dict[str, str]:
    functions = {}
    for match in re.finditer(r"CREATE OR REPLACE FUNCTION public\.([a-z_]+)\(", sql):
        body_start = sql.index("$$", match.start())
        body_end = sql.index("$$", body_start + 2)
        functions[match.group(1)] = sql[match.start():sql.index(";", body_end) + 1]
    return functions


def _function_list(sql: str, prefix: str, suffix: str) -> set[str]:
    start = sql.index(prefix)
    block = sql[start + len(prefix):sql.index(suffix, start)]
    return {item.strip().split("(")[0].removeprefix("public.") for item in block.split("),") if item.strip()}


def test_every_function_pins_its_search_path():
    functions = _functions(_sql())
    assert len(functions) == 34
    for name, definition in functions.items():
        header = definition.split("$$", 1)[0]
        assert "SET search_path = public" in header, name


def test_only_reviewed_functions_run_with_owner_rights():
    functions = _functions(_sql())
    definers = {name for name, definition in functions.items() if "SECURITY DEFINER" in definition.split("$$", 1)[0]}
    assert definers == SECURITY_DEFINER


def test_functions_are_service_role_only_except_the_dashboard_rpc():
    sql = _sql()
    names = set(_functions(sql))
    assert _function_list(sql, "REVOKE ALL ON FUNCTION\n", "FROM PUBLIC, anon, authenticated;") == names
    assert _function_list(sql, "GRANT EXECUTE ON FUNCTION\n", "TO service_role;") == names
    browser_grants = re.findall(r"GRANT EXECUTE ON FUNCTION ([^;]+) TO (?:anon|authenticated)", sql)
    assert browser_grants == ["public.get_runs_dashboard(uuid[], timestamptz)"]


def test_partial_credit_visibility_queue_contract_is_service_role_only():
    create_function = _functions(_sql())["create_visibility_run_queue"]

    assert "SECURITY DEFINER" not in create_function
    assert "SET search_path = public, pg_temp" in create_function
    assert "v_cancelled_probe_count integer := 0" in create_function
    assert "visibility run cancelled_probe_count does not match cancelled probe payload" in create_function
    assert "visibility probe reserved credits do not match usage reservation credits" in create_function
    assert "cancelled visibility probes must not reserve credits" in create_function


def test_hot_path_foreign_key_indexes_exist():
    sql = _sql()
    for index_name in [
        "idx_action_decisions_reserved_credit_ledger_id",
        "idx_content_runs_action_decision_id",
        "idx_credit_ledger_action_decision_id",
        "idx_credit_ledger_grant_id",
        "idx_credit_ledger_usage_event_id",
        "idx_credit_ledger_run_id",
        "idx_usage_events_action_decision_id",
        "idx_usage_events_test_id",
        "idx_visibility_runs_action_decision_id",
        "idx_security_events_test_id",
    ]:
        assert f"CREATE INDEX IF NOT EXISTS {index_name}" in sql


def test_signup_grant_comes_from_instance_settings_once_per_user():
    functions = _functions(_sql())
    grant = functions["grant_signup_credit_balance"]
    assert "FROM public.instance_settings" in grant
    assert "pg_advisory_xact_lock" in grant
    assert "v_idempotency_key text := 'signup:' || p_user_id::text" in grant
    assert "10.00" not in grant
    assert "OLD.email_confirmed_at IS NULL AND NEW.email_confirmed_at IS NOT NULL" in functions["handle_verified_user_credit_grant"]
    sql = _sql()
    assert "AFTER INSERT ON auth.users\nFOR EACH ROW EXECUTE FUNCTION public.handle_new_user();" in sql
    assert "AFTER UPDATE OF email_confirmed_at, confirmed_at ON auth.users" in sql
    assert "BEFORE INSERT ON auth.users\nFOR EACH ROW EXECUTE FUNCTION public.reject_blocked_email_domain();" in sql


def test_scheduled_completion_ignores_the_month_argument():
    complete = _functions(_sql())["complete_scheduled_test_claim"]
    assert "p_usage_month text" in complete
    body = re.sub(r"--[^\n]*", "", complete.split("$$", 1)[1])
    assert "p_usage_month" not in body
    assert "increment_usage" not in body


def test_removed_billing_objects_are_absent():
    sql = _sql().lower()
    for name in ("stripe", "increment_usage", "public.usage ", "profiles_protect_billing_columns",
                 "visibility_surfaces", "visibility_summaries", "surface_id", "slack_webhook",
                 "subscription_status", "current_period"):
        assert name not in sql, name
    assert not re.search(r"insert into public\.email_domain_(block|allow)list", sql), "no domain rows ship"
