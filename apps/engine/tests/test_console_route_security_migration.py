"""Static checks of the browser-facing access rules in the baseline migration.

The embedded PostgreSQL harness in tests/db proves the same rules against a real
database; these checks fail fast in pytest when the SQL text drifts.
"""
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
BASELINE = REPO_ROOT / "supabase/migrations/20261117000000_init.sql"


def _sql() -> str:
    return BASELINE.read_text()


def _statements(sql: str) -> list[str]:
    without_comments = re.sub(r"--[^\n]*", "", sql)
    return [" ".join(part.split()) for part in without_comments.split(";")]


def _policy(sql: str, name: str) -> str:
    start = sql.index(f'CREATE POLICY "{name}"')
    return " ".join(sql[start:sql.index(";", start)].split())


def test_browser_roles_get_only_console_table_grants():
    sql = _sql()
    grants = [s for s in _statements(sql) if s.startswith("GRANT ") and " ON FUNCTION" not in s]
    to_browser = sorted(s for s in grants if re.search(r"\bTO (anon|authenticated)\b", s))
    assert to_browser == [
        # Every profile column except suspended_at and suspended_reason.
        "GRANT SELECT (id, email, created_at, updated_at, notify_email, onboarding_version) ON public.profiles TO authenticated",
        "GRANT SELECT ON public.runs TO authenticated",
        "GRANT SELECT, INSERT, UPDATE, DELETE ON public.tests TO authenticated",
        "GRANT UPDATE (notify_email, onboarding_version) ON public.profiles TO authenticated",
    ]
    assert not [s for s in _statements(sql) if s.startswith("GRANT ") and re.search(r"\banon\b", s)]


def test_console_tables_revoke_default_grants_before_granting():
    sql = _sql()
    for table in ("profiles", "tests", "runs"):
        revoke = f"REVOKE ALL ON public.{table} FROM PUBLIC, anon, authenticated, service_role;"
        assert revoke in sql
        assert sql.index(revoke) < sql.index(f"ON public.{table} TO authenticated;")


def test_default_privileges_keep_new_objects_private():
    sql = _sql()
    for kind in ("TABLES", "SEQUENCES", "FUNCTIONS"):
        assert f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON {kind} FROM anon, authenticated;" in sql
    assert "ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;" in sql


def test_owner_policies_are_scoped_to_authenticated_users():
    sql = _sql()
    for policy in (
        "Users can view own profile",
        "Users can update own profile",
        "Users can view own tests",
        "Users can insert own tests",
        "Users can update own tests",
        "Users can delete own tests",
        "Users can view own runs",
    ):
        statement = _policy(sql, policy)
        assert " TO authenticated " in statement
        assert "(select auth.uid())" in statement
    assert "WITH CHECK ((select auth.uid()) = id)" in _policy(sql, "Users can update own profile")
    assert "WITH CHECK ((select auth.uid()) = user_id)" in _policy(sql, "Users can update own tests")


def test_saved_test_limit_trigger_reads_instance_settings():
    sql = _sql()
    assert "max_tests_per_user integer DEFAULT 100" in sql
    assert "signup_credit_grant numeric(12, 2) NOT NULL DEFAULT 1000000" in sql
    assert "INSERT INTO public.instance_settings (id) VALUES (true) ON CONFLICT (id) DO NOTHING;" in sql
    assert "RAISE EXCEPTION 'saved test limit reached'" in sql
    assert "BEFORE INSERT ON public.tests\nFOR EACH ROW EXECUTE FUNCTION public.enforce_saved_test_limit();" in sql
