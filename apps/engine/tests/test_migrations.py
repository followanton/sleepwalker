"""What can be checked in the text of the migrations without a server.

tests/db and tests/test_manage.py check the same database for real.
"""

import re

import pytest

import manage

FILES = sorted(manage.MIGRATIONS.glob("[0-9]*.sql"))


def _statements(text: str) -> str:
    """The SQL without comments."""

    return re.sub(r"--[^\n]*", "", text)


def _functions(text: str) -> dict[str, tuple[str, str]]:
    """Name -> what stands before the body, and the body."""

    return {
        match[1]: (match[2], match[3])
        for match in re.finditer(r"CREATE OR REPLACE FUNCTION (\S+?)\((.*?)\$\$(.*?)\$\$", text, re.S)
    }


def test_files_are_numbered_without_gaps():
    assert [file.name[:4] for file in FILES] == [f"{number:04}" for number in range(1, len(FILES) + 1)]


@pytest.mark.parametrize("file", FILES, ids=lambda file: file.stem)
def test_everything_belongs_to_the_schema(file):
    """Nothing depends on the search path, on Supabase or on an extension."""

    text = _statements(file.read_text(encoding="utf-8"))
    created = re.findall(r"\bCREATE (?:OR REPLACE )?(?:TABLE|FUNCTION|VIEW|TYPE|SEQUENCE)(?: IF NOT EXISTS)? (\S+)", text)
    created += re.findall(r"\bCREATE (?:UNIQUE )?INDEX (?:IF NOT EXISTS )?\S+\s+ON (\S+)", text)
    assert created and all(name.startswith("sleepwalker.") for name in created), created
    assert not re.search(r"\b(public|auth|extensions|storage)\.|\bCREATE EXTENSION\b|\b(service_role|authenticated|anon)\b", text)


@pytest.mark.parametrize("file", FILES, ids=lambda file: file.stem)
def test_functions_run_with_the_rights_of_the_caller_and_a_fixed_search_path(file):
    text = file.read_text(encoding="utf-8")
    functions = _functions(text)
    assert len(functions) == text.count("CREATE OR REPLACE FUNCTION "), "Every function was found"
    for name, (before, _) in functions.items():
        assert "SET search_path = sleepwalker, pg_temp" in before, name
    assert "SECURITY DEFINER" not in _statements(text)


def test_tables_are_closed_to_other_roles():
    text = "".join(_statements(file.read_text(encoding="utf-8")) for file in FILES)
    for table in re.findall(r"CREATE TABLE IF NOT EXISTS (\S+)", text):
        assert f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;" in text, table
    assert "CREATE POLICY" not in text
    assert not re.search(r"^\s*GRANT ", text, re.M)
    for kind in ("SCHEMA", "ALL TABLES IN SCHEMA", "ALL FUNCTIONS IN SCHEMA"):
        assert f"REVOKE ALL ON {kind} sleepwalker FROM PUBLIC;" in text


def test_the_month_argument_of_older_callers_is_ignored():
    before, body = _functions(FILES[0].read_text(encoding="utf-8"))["sleepwalker.complete_scheduled_test_claim"]
    assert "p_usage_month text" in before
    assert "p_usage_month" not in _statements(body)


def test_nothing_of_a_hosted_service_is_left():
    text = "".join(file.read_text(encoding="utf-8").lower() for file in FILES)
    for name in ("stripe", "subscription", "current_period", "purchase", "promo", "increment_usage", "email_domain", "slack", "supabase"):
        assert name not in text, name
