"""manage.py: the command line of the administrator. The tests that need a real server run
when TEST_DATABASE_URL is set."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest

import database
import manage
from api_security import API_READ_SCOPES, SUPPORTED_API_SCOPES, hash_api_key
from mcp_security import DEFAULT_MCP_SCOPES, MCP_ACTION_SCOPES, hash_mcp_token
from tests.real_database import address, needs_postgres, temporary_database, temporary_role

ENGINE = Path(manage.__file__).resolve().parent
PASSWORD = "Se(ret"
# Colors, a cleared screen, a title change, a carriage return and reversed text.
CONTROL = "\x1b[31mred\x1b[2J \x1b]0;title\x07 \r\n over \u202eend"
API_KEY = re.compile(r"sw_api_live_[\w-]{40,}")
MCP_TOKEN = re.compile(r"sw_mcp_live_[\w-]{40,}")


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    for name in (*manage._PROVIDER_KEYS, "DATABASE_URL", "MCP_PUBLIC_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("COLUMNS", "400")


@pytest.fixture
def run(capsys):
    """Run a command and return its exit code, what it printed and its errors."""

    def command(*arguments):
        capsys.readouterr()
        try:
            code = manage.main([str(argument) for argument in arguments])
        except SystemExit as stop:
            code = stop.code
        out, err = capsys.readouterr()
        return SimpleNamespace(code=code, out=out, err=err)

    return command


def _is_clean(text):
    return all(character.isprintable() or character == "\n" for character in text)


# Without a server ----------------------------------------------------------------


@pytest.mark.parametrize("line", [
    "migrate", "setup", "setup --email a@b.c --credits 0", "status", "keys list",
    "keys create --name x --read-only --expires-days 1 --account a@b.c", "keys create --scopes runs:read",
    "keys revoke 1", "tokens list", "tokens create", "tokens revoke 1", "credits show --account 1",
    "credits add 0.01 --note thanks", "accounts list", "accounts create --email a@b.c --credits 9999999999.99",
    "accounts update --email none --alerts off --suspend", "accounts update --activate",
])
def test_every_command_is_understood(line):
    assert callable(manage._parser().parse_args(line.split()).run)


@pytest.mark.parametrize("arguments, reason", [
    ([], "required"), (["keys"], "required"), (["accounts"], "required"), (["destroy"], "invalid choice"),
    (["setup", "--email", "nobody"], "not an email address"), (["setup", "--email", "a b@c.d"], "not an email address"),
    (["accounts", "create", "--email", f"{'x' * 320}@b.c"], "not an email address"),
    *[(["setup", "--credits", amount], "must be a number from 0") for amount in ("-1", "many", "NaN", "Infinity", "1e10", "9999999999.999")],
    (["credits", "add", "0.001"], "must be at least 0.01"), (["credits", "add"], "required"),
    (["credits", "add", "5", "--note", CONTROL], "control characters"), (["credits", "add", "5", "--note", "x" * 501], "1 to 500"),
    *[(["keys", "create", "--expires-days", days], "from 1 to 3650") for days in ("0", "-1", "1.5", "3651", "soon")],
    (["keys", "create", "--name", " "], "1 to 80 characters"), (["tokens", "create", "--name", "x" * 81], "1 to 80 characters"),
    (["keys", "create", "--name", CONTROL], "control characters"),
    (["keys", "create", "--read-only", "--scopes", "runs:read"], "not allowed with"),
    (["accounts", "update", "--suspend", "--activate"], "not allowed with"),
])
def test_wrong_arguments_are_explained(run, arguments, reason):
    result = run(*arguments)
    assert (result.code, result.out) == (2, "")
    assert reason in result.err


def test_values_from_the_command_line():
    assert manage._email("  Me@Example.COM ") == "me@example.com"
    assert manage._email_or_none("None") == ""
    assert manage._name("  two \n  words ") == "two words"
    assert [manage._credits(text) for text in ("0", "0.01", "1e3")] == [Decimal(0), Decimal("0.01"), Decimal(1000)]
    assert [manage._show(value) for value in (None, "", Decimal("1234567.50"), Decimal("100.00"), Decimal(0))] == ["-", "-", "1,234,567.5", "100", "0"]
    assert manage._show(datetime(2026, 1, 2, 5, 4, tzinfo=timezone(timedelta(hours=2)))) == "2026-01-02 03:04 UTC"


def test_without_an_address_or_a_server_the_error_is_one_line(run, monkeypatch):
    result = run("status")
    assert (result.code, result.out, result.err) == (1, "", "Error: DATABASE_URL is not set\n")
    for password in (PASSWORD, "Se(ret@tail", "Se(ret/tail", "Se(ret%tail"):
        monkeypatch.setenv("DATABASE_URL", f"postgresql://user:{password}@127.0.0.1:1/db")
        result = run("setup")
        assert (result.code, result.out, result.err.count("\n")) == (1, "", 1)
        assert result.err.startswith("Error: ")
        assert PASSWORD not in result.err and "tail" not in result.err
    monkeypatch.setenv("DATABASE_URL", f"postgresql://user:{PASSWORD}@127.0.0.1:1/db")
    assert run("migrate").err.startswith("Error: the database is not available. ")


@pytest.mark.parametrize("version", [90624, 130012])
def test_old_servers_are_refused_before_anything_changes(version):
    connection = SimpleNamespace(info=SimpleNamespace(server_version=version))  # it cannot run anything
    with pytest.raises(manage.CommandError, match="needs PostgreSQL 14 or newer"):
        manage.migrate(connection)


def test_the_script_starts_on_its_own():
    done = subprocess.run([sys.executable, "manage.py", "--help"], cwd=ENGINE, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    for name in ("migrate", "setup", "status", "keys", "tokens", "credits", "accounts"):
        assert re.search(rf"^    {name}\s", done.stdout, re.M)
    done = subprocess.run([sys.executable, "manage.py", "status"], cwd=ENGINE, capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stdout, done.stderr) == (1, "", "Error: DATABASE_URL is not set\n")


# On a real server: the tables ----------------------------------------------------


def _query(url, statement, *parameters):
    with database.connect(url) as connection:
        cursor = connection.execute(statement, parameters)
        return cursor.fetchall() if cursor.description else []


def _everything(url):
    """All rows of all tables as one text."""

    tables = _query(url, "SELECT relname FROM pg_class WHERE relnamespace = 'sleepwalker'::regnamespace AND relkind = 'r'")
    return json.dumps([_query(url, f'SELECT row_to_json(t)::text FROM sleepwalker."{name}" t') for (name,) in tables])


@pytest.fixture
def empty(monkeypatch):
    """A new database without the tables of Sleepwalker."""

    with temporary_database(migrated=False) as url:
        monkeypatch.setenv("DATABASE_URL", url)
        yield url


@pytest.fixture(scope="module")
def server():
    with temporary_database() as url:
        yield url


@pytest.fixture
def ready(server, monkeypatch):
    """A database with the tables and no accounts."""

    _query(server, "DELETE FROM sleepwalker.profiles")
    monkeypatch.setenv("DATABASE_URL", server)
    return server


@needs_postgres
def test_migrate_twice(run, empty):
    before = run("status")
    assert "update needed: 0001_init" in before.out and "Accounts" not in before.out
    for command in (["keys", "list"], ["accounts", "create"], ["credits", "show"]):
        assert run(*command).err == "Error: The database tables are missing or out of date. Run: python manage.py migrate\n"
    assert run("migrate").out == "Database updated: 0001_init\n"
    applied = _query(empty, "SELECT * FROM sleepwalker.schema_migrations")
    assert run("migrate").out == "The database is up to date.\n"
    assert _query(empty, "SELECT * FROM sleepwalker.schema_migrations") == applied
    assert "up to date" in run("status").out
    open_tables = _query(empty, "SELECT relname FROM pg_class WHERE relnamespace = 'sleepwalker'::regnamespace AND relkind = 'r' AND NOT relrowsecurity")
    assert open_tables == [], "Row level security is on everywhere, also for the list of migrations"


@needs_postgres
def test_migrations_that_start_together_wait_for_each_other(empty, monkeypatch):
    # The one that waits longest waits longer than a statement may take otherwise.
    monkeypatch.setattr(database, "STATEMENT_TIMEOUT_SECONDS", 1)
    barrier = threading.Barrier(3)

    def start(_):
        with database.connect(empty) as connection:
            barrier.wait()
            return manage.migrate(connection)

    with database.connect(empty) as first, ThreadPoolExecutor(3) as threads:
        first.execute("SELECT pg_advisory_lock(%s)", [manage._MIGRATION_LOCK])
        running = [threads.submit(start, n) for n in range(3)]
        time.sleep(2)
        assert not any(future.done() for future in running)
        first.execute("SELECT pg_advisory_unlock(%s)", [manage._MIGRATION_LOCK])
        results = [future.result(timeout=60) for future in running]
    assert sorted(results) == [[], [], ["0001_init"]]


@needs_postgres
def test_migrations_apply_completely_or_not_at_all(run, empty, monkeypatch, tmp_path):
    monkeypatch.setattr(manage, "MIGRATIONS", tmp_path)
    assert run("migrate").err.startswith("Error: There are no migration files in ")
    (tmp_path / "0001_first.sql").write_text("CREATE TABLE sleepwalker.first (id int); INSERT INTO sleepwalker.first VALUES (1);")
    (tmp_path / "0002_second.sql").write_text("CREATE TABLE sleepwalker.second (id int); SELECT broken;")
    (tmp_path / "notes.sql").write_text("SELECT broken;")
    result = run("migrate")
    assert (result.code, result.err) == (1, 'Error: the database refused this. column "broken" does not exist\n')
    assert _query(empty, "SELECT to_regnamespace('sleepwalker')") == [(None,)], "Nothing is left of the first file"
    (tmp_path / "0002_second.sql").write_text("CREATE TABLE sleepwalker.second (id int);")
    assert run("migrate").out == "Database updated: 0001_first, 0002_second\n"
    (tmp_path / "0003_third.sql").write_text("INSERT INTO sleepwalker.first VALUES (3);")
    assert "update needed: 0003_third" in run("status").out
    assert run("migrate").out == "Database updated: 0003_third\n"
    assert _query(empty, "SELECT id FROM sleepwalker.first ORDER BY id") == [(1,), (3,)]


# On a real server: the first start -----------------------------------------------


@needs_postgres
def test_setup_creates_the_first_account_once(run, empty):
    result = run("setup", "--email", "Owner@Example.test")
    assert (result.code, result.err) == (0, "")
    keys, tokens = set(API_KEY.findall(result.out)), set(MCP_TOKEN.findall(result.out))
    assert len(keys) == len(tokens) == 1
    key, token = keys.pop(), tokens.pop()
    assert f'claude mcp add --transport http sleepwalker http://localhost:8002/mcp \\\n    --header "Authorization: Bearer {token}"' in result.out
    assert "No AI provider key is set yet" in result.out

    assert _query(empty, "SELECT key_hash, scopes FROM sleepwalker.api_keys") == [(hash_api_key(key), sorted(SUPPORTED_API_SCOPES))]
    assert _query(empty, "SELECT token_hash, scopes FROM sleepwalker.mcp_tokens") == [
        (hash_mcp_token(token), sorted((*DEFAULT_MCP_SCOPES, *MCP_ACTION_SCOPES)))]
    stored = _everything(empty)
    assert key not in stored and token not in stored
    assert key[:20] in stored, "The start of a key is kept for the list"
    assert _query(empty, "SELECT p.email, sum(g.remaining_credit_units) FROM sleepwalker.profiles p JOIN sleepwalker.credit_grants g ON g.user_id = p.id GROUP BY 1") == [
        ("owner@example.test", Decimal(1000000))]

    again = run("setup", "--email", "other@example.test")
    assert (again.code, again.out) == (1, "")
    assert again.err.startswith("Error: Sleepwalker is already set up, so nothing was changed.")
    assert _everything(empty) == stored


@needs_postgres
def test_setup_options(run, empty, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic")
    monkeypatch.setenv("MCP_PUBLIC_BASE_URL", "https://mcp.example.test/")
    result = run("setup", "--credits", "0")
    assert "sleepwalker https://mcp.example.test/mcp " in result.out
    assert "No AI provider key" not in result.out
    assert _query(empty, "SELECT email, (SELECT count(*) FROM sleepwalker.credit_grants) FROM sleepwalker.profiles") == [(None, 0)]
    assert run("credits", "show").out == "Balance  0\nUsed     0\n"
    status = run("status").out
    assert re.search(r"^Database        PostgreSQL \d+, up to date$", status, re.M)
    assert "Provider keys   OPENAI_API_KEY\n" in status and "synthetic" not in status


@needs_postgres
def test_two_setups_at_the_same_time_create_one_account(empty):
    def setup(_):
        done = subprocess.run([sys.executable, "manage.py", "setup"], cwd=ENGINE, capture_output=True, text=True, timeout=60,
                              env={**os.environ, "DATABASE_URL": empty})
        return done.returncode, len(API_KEY.findall(done.stdout)), "already set up" in done.stderr

    with ThreadPoolExecutor(3) as threads:
        results = sorted(threads.map(setup, range(3)))
    assert results == [(0, 1, False), (1, 0, True), (1, 0, True)]
    assert _query(empty, "SELECT (SELECT count(*) FROM sleepwalker.profiles), (SELECT count(*) FROM sleepwalker.api_keys)") == [(1, 1)]


# On a real server: keys and tokens -----------------------------------------------


KINDS = [
    ("keys", "API key", "api_keys", "key_hash", API_KEY, hash_api_key, API_READ_SCOPES),
    ("tokens", "MCP token", "mcp_tokens", "token_hash", MCP_TOKEN, hash_mcp_token, DEFAULT_MCP_SCOPES),
]


@needs_postgres
@pytest.mark.parametrize("command, noun, table, column, secret, digest, read", KINDS)
def test_keys_and_tokens(run, ready, command, noun, table, column, secret, digest, read):
    assert run(command, "create").err == "Error: There is no account yet. Run: python manage.py setup\n"
    assert run(command, "list").out == f"There is no {noun} yet.\n"
    assert run("accounts", "create", "--email", "a@b.c").code == 0
    secrets = {}
    for name, options in [
        ("full access", []), ("readers", ["--read-only"]), ("one", ["--scopes", " runs:read ,, runs:read"]), ("short", ["--expires-days", "2"]),
    ]:
        result = run(command, "create", "--name", name, *options)
        assert (result.code, result.err) == (0, "")
        found = set(secret.findall(result.out))
        assert len(found) == 1
        secrets[name] = found.pop()
        assert ("claude mcp add" in result.out) is (command == "tokens")
    assert len(set(secrets.values())) == 4

    rows = {name: (hashed, scopes, expires) for name, hashed, scopes, expires in _query(ready, f"SELECT name, {column}, scopes, expires_at FROM sleepwalker.{table}")}
    assert {name: row[0] for name, row in rows.items()} == {name: digest(value) for name, value in secrets.items()}
    assert (rows["readers"][1], rows["one"][1]) == (sorted(read), ["runs:read"])
    assert rows["full access"][2] is None
    assert timedelta(days=1, hours=23) < rows["short"][2] - datetime.now(timezone.utc) <= timedelta(days=2)
    stored = _everything(ready)
    assert not any(value in stored for value in secrets.values())

    _query(ready, f"UPDATE sleepwalker.{table} SET expires_at = now() - interval '1 minute' WHERE name = 'short'")
    listed = run(command, "list").out
    assert not any(value in listed for value in secrets.values()), "A list never shows a whole secret"
    lines = {name: next(line for line in listed.splitlines() if name in line) for name in secrets}
    assert all(secrets[name][:20] + "..." in line for name, line in lines.items())
    assert ["everything" in lines["full access"], "read only" in lines["readers"], "read only" in lines["one"], "expired" in lines["short"]] == [True] * 4

    identifier = lines["readers"].split()[0]
    assert run(command, "revoke", identifier.upper()).out == "Revoked: readers. It stops working immediately.\n"
    first = _query(ready, f"SELECT status, revoked_at FROM sleepwalker.{table} WHERE id::text = %s", identifier)
    assert first[0][0] == "revoked" and first[0][1] is not None
    assert run(command, "revoke", identifier).code == 0
    assert _query(ready, f"SELECT status, revoked_at FROM sleepwalker.{table} WHERE id::text = %s", identifier) == first, "The first date is kept"
    assert re.search(r"readers .* revoked ", run(command, "list").out)
    unknown = run(command, "revoke", "123")
    assert (unknown.code, unknown.err) == (1, f"Error: There is no {noun} with the id 123. List them with: python manage.py {command} list\n")
    wrong = run(command, "create", "--scopes", "runs:read,all:everything")
    assert wrong.code == 1 and wrong.err.startswith("Error: Unknown scope: all:everything. The scopes for an ")
    assert run(command, "create", "--scopes", ",").code == 1
    assert _query(ready, f"SELECT count(*) FROM sleepwalker.{table}") == [(4,)]


@needs_postgres
def test_revoking_a_token_ends_the_access_of_the_apps_it_approved(run, ready):
    assert run("accounts", "create", "--email", "a@b.c").code == 0
    for name in ("Laptop", "Other"):
        assert run("tokens", "create", "--name", name).code == 0
        for app in ("Claude", "ChatGPT"):
            _query(ready, """
                INSERT INTO sleepwalker.mcp_tokens (user_id, name, token_prefix, token_hash, approved_by)
                SELECT user_id, %s, 'sw_mcp_live_app_', gen_random_uuid()::text, id FROM sleepwalker.mcp_tokens WHERE name = %s
            """, f"{app} ({name})", name)
    [(laptop,)] = _query(ready, "SELECT id::text FROM sleepwalker.mcp_tokens WHERE name = 'Laptop'")

    result = run("tokens", "revoke", laptop.upper())

    assert result.code == 0
    first, *others = result.out.splitlines()
    assert first == "Revoked: Laptop. It stops working immediately."
    assert sorted(others) == [
        "Also revoked, because this token approved it: ChatGPT (Laptop)",
        "Also revoked, because this token approved it: Claude (Laptop)",
    ]
    assert _query(ready, """
        SELECT name FROM sleepwalker.mcp_tokens WHERE status = 'active' AND revoked_at IS NULL ORDER BY name
    """) == [("ChatGPT (Other)",), ("Claude (Other)",), ("Other",)]
    assert run("tokens", "revoke", laptop).out == "Revoked: Laptop. It stops working immediately.\n"


# On a real server: accounts and credits ------------------------------------------


@needs_postgres
def test_accounts(run, ready):
    assert run("accounts", "list").out == "There is no account yet. Run: python manage.py setup\n"
    first = run("accounts", "create", "--email", "First@example.test", "--credits", "12.5").out
    first_id = re.search(r"New account: ([0-9a-f-]{36})", first)[1]
    assert f"keys create --account {first_id}" in first
    second_id = re.search(r"New account: ([0-9a-f-]{36})", run("accounts", "create").out)[1]
    duplicate = run("accounts", "create", "--email", "first@EXAMPLE.test")
    assert (duplicate.code, duplicate.err) == (1, "Error: There already is an account with the address first@example.test\n")

    for command in (["keys", "create"], ["tokens", "create"], ["credits", "show"], ["credits", "add", "1"], ["accounts", "update", "--suspend"]):
        assert "There are several accounts. Choose one with --account" in run(*command).err
        assert run(*command, "--account", "nobody@example.test").err.startswith("Error: There is no account nobody@example.test.")
    assert run("keys", "create", "--account", " FIRST@example.test ").code == 0
    assert run("keys", "create", "--account", second_id).code == 0
    assert _query(ready, "SELECT user_id::text, count(*) FROM sleepwalker.api_keys GROUP BY 1 ORDER BY 1") == sorted([(first_id, 1), (second_id, 1)])

    header, *rows = run("accounts", "list").out.splitlines()
    assert header.split() == ["id", "email", "status", "alerts", "saved", "tests", "credits", "created"]
    assert [row.split()[:6] for row in rows] == [
        [first_id, "first@example.test", "active", "on", "0", "12.5"], [second_id, "-", "active", "off", "0", "1,000,000"]]

    def profile():
        return _query(ready, "SELECT email, notify_email, suspended_at IS NOT NULL, suspended_reason FROM sleepwalker.profiles WHERE id = %s", first_id)[0]

    assert "stop working" in run("accounts", "update", "--account", first_id, "--suspend", "--alerts", "off", "--email", "New@example.test").out
    _query(ready, "UPDATE sleepwalker.profiles SET suspended_reason = 'x' WHERE id = %s", first_id)
    assert profile() == ("new@example.test", False, True, "x")
    assert "suspended" in run("accounts", "list").out and ", 1 suspended" in run("status").out
    assert run("accounts", "update", "--account", "new@example.test", "--activate", "--alerts", "on", "--email", "none").out == "Account updated.\n"
    assert profile() == (None, True, False, None)
    assert run("accounts", "update", "--account", first_id).err == "Error: Say what to change: --email, --alerts, --suspend or --activate\n"
    run("accounts", "update", "--account", first_id, "--email", "taken@example.test")
    assert "already is an account" in run("accounts", "update", "--account", second_id, "--email", "taken@example.test").err


@needs_postgres
def test_credits(run, ready):
    run("accounts", "create", "--credits", "100")
    added = run("credits", "add", "1234.505", "--note", "  Thank   you ")
    assert added.out == "Added 1,234.51 credits.\nBalance  1,334.51\nUsed     0\n"
    assert _query(ready, "SELECT credit_units, metadata->>'note' FROM sleepwalker.credit_ledger ORDER BY created_at") == [
        (Decimal("100.00"), "Starting credits"), (Decimal("1234.51"), "Thank you")]
    assert run("credits", "add", "0").err == "Error: The amount must be at least 0.01\n"
    user = _query(ready, "SELECT id FROM sleepwalker.profiles")[0][0]
    _query(ready, "INSERT INTO sleepwalker.usage_events (user_id, source, actor_type, action_name, event_type, credit_units, status)"
                  " VALUES (%s, 'api', 'api_key', 'test', 'reservation', 7.25, 'settled')", user)
    _query(ready, "INSERT INTO sleepwalker.credit_grants (user_id, source, credit_units, remaining_credit_units, expires_at)"
                  " VALUES (%s, 'admin', 50, 50, now() - interval '1 day')", user)
    assert run("credits", "show").out == "Balance  1,334.51\nUsed     7.25\n", "Expired credits do not count"


@needs_postgres
def test_status_counts_what_is_waiting(run, ready):
    run("accounts", "create")
    user = _query(ready, "SELECT id FROM sleepwalker.profiles")[0][0]
    quiet = run("status").out
    assert "Accounts        1\nSaved tests     0, 0 on a schedule\nQueue           0 waiting\n" in quiet
    with database.connect(ready) as connection:
        test = connection.execute(
            "INSERT INTO sleepwalker.tests (user_id, name, url, test_type, schedule) VALUES (%s, 'T', 'https://example.test', 'ai_citations', 'daily') RETURNING id",
            [user]).fetchone()[0]
        for minutes, state in ((3, {"queued_at": "2026-01-01T00:00:00Z"}), (90, {"queued_at": "x", "started_at": "y"}), (90, {})):
            connection.execute(
                "INSERT INTO sleepwalker.runs (test_id, user_id, status, url, ca_result, created_at) VALUES (%s, %s, 'running', 'https://example.test', %s, now() - make_interval(mins => %s))",
                [test, user, json.dumps({"mcp": state}), minutes])
    assert "Saved tests     1, 1 on a schedule\nQueue           1 waiting, the oldest for 3 minutes\n" in run("status").out
    _query(ready, "INSERT INTO sleepwalker.content_runs (user_id, source, created_by_actor_type, url, estimated_credits, created_at)"
                  " VALUES (%s, 'api', 'api_key', 'https://example.test', 1, now() - interval '25 minutes')", user)
    assert "2 waiting, the oldest for 25 minutes. Is the worker running?" in run("status").out


@needs_postgres
def test_control_characters_never_reach_the_terminal(run, ready):
    run("accounts", "create", "--email", "a@b.c")
    user = _query(ready, "SELECT id FROM sleepwalker.profiles")[0][0]
    _query(ready, "UPDATE sleepwalker.profiles SET email = %s", f"{CONTROL}@example.test")
    for _, _, table, column, *_ in KINDS:
        _query(ready, f"INSERT INTO sleepwalker.{table} (user_id, name, {column}, {column.replace('hash', 'prefix')}, scopes) VALUES (%s, %s, 'h', 'sw', '{{}}')", user, CONTROL)
    for command in (["accounts", "list"], ["keys", "list"], ["tokens", "list"]):
        result = run(*command)
        assert result.code == 0 and "over" in result.out
        assert _is_clean(result.out), repr(result.out)
        assert len(result.out.splitlines()) == 2, "A line break in a name does not fake another row"
    key = _query(ready, "SELECT id FROM sleepwalker.api_keys")[0][0]
    assert _is_clean(run("keys", "revoke", key).out)
    for command in (["keys", "revoke", CONTROL], ["keys", "create", "--account", CONTROL], ["keys", "create", "--scopes", CONTROL]):
        result = run(*command)
        assert result.code == 1 and result.err.count("\n") == 1
        assert _is_clean(result.err), repr(result.err)


# On a real server: who may do what -----------------------------------------------


@needs_postgres
def test_a_role_that_owns_its_database_is_enough_and_others_get_nothing(run, monkeypatch):
    with temporary_role(PASSWORD) as owner, temporary_role(PASSWORD) as other:
        with temporary_database(migrated=False, owner=owner) as url:
            monkeypatch.setenv("DATABASE_URL", address(url, role=owner, password=PASSWORD))
            result = run("setup", "--email", "a@b.c")
            assert (result.code, result.err) == (0, "")
            assert _query(url, "SELECT rolsuper FROM pg_roles WHERE rolname = %s", owner) == [(False,)]
            assert _query(url, "SELECT DISTINCT pg_get_userbyid(relowner) FROM pg_class WHERE relnamespace = 'sleepwalker'::regnamespace") == [(owner,)]
            assert run("migrate").out == "The database is up to date.\n"
            db = database.Database(os.environ["DATABASE_URL"], pool_size=1)
            try:
                user = db.table("profiles").select("id").eq("email", "a@b.c").single().execute().data["id"]
                assert db.rpc("claim_visibility_probes", {"p_limit": 1}).execute().data["claimed_count"] == 0
                db.table("tests").insert({"user_id": user, "name": "T", "url": "https://example.test", "test_type": "ai_citations"}).execute()
            finally:
                db.close()

            monkeypatch.setenv("DATABASE_URL", address(url, role=other, password=PASSWORD))
            for command in ("status", "migrate", "setup"):
                result = run(command)
                assert (result.code, result.out) == (1, ""), command
                assert result.err.startswith("Error: the database role in DATABASE_URL is not allowed to do this. permission denied for schema sleepwalker")
            db = database.Database(os.environ["DATABASE_URL"], pool_size=1)
            try:
                for call in (db.table("tests").select("id"), db.rpc("create_account"), db.table("tests").insert({"name": "x"})):
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        call.execute()
            finally:
                db.close()

            monkeypatch.setenv("DATABASE_URL", address(url, role=owner, password="wr(ng"))
            result = run("status")
            assert result.code == 1 and "password authentication failed" in result.err
            assert "wr(ng" not in result.err


@needs_postgres
def test_a_role_needs_a_schema_or_the_right_to_create_one(run, monkeypatch):
    with temporary_role(PASSWORD) as guest, temporary_database(migrated=False) as url:
        monkeypatch.setenv("DATABASE_URL", address(url, role=guest, password=PASSWORD))
        result = run("setup")
        assert result.code == 1 and "is not allowed to do this. permission denied for database" in result.err
        assert _query(url, "SELECT to_regnamespace('sleepwalker')") == [(None,)]
        # An empty schema of its own is all it needs.
        _query(url, f"CREATE SCHEMA sleepwalker AUTHORIZATION {guest}")
        result = run("setup", "--email", "a@b.c")
        assert (result.code, result.err) == (0, "")
        assert run("status").code == 0


@needs_postgres
def test_a_row_the_database_refuses_does_not_end_up_in_the_error(run, ready):
    run("accounts", "create", "--email", "a@b.c")
    _query(ready, "ALTER TABLE sleepwalker.api_keys ADD CONSTRAINT refused CHECK (name <> 'refused')")
    try:
        result = run("keys", "create", "--name", "refused")
    finally:
        _query(ready, "ALTER TABLE sleepwalker.api_keys DROP CONSTRAINT refused")
    assert (result.code, result.out) == (1, "")
    assert result.err == 'Error: the database refused this. new row for relation "api_keys" violates check constraint "refused"\n'


def test_a_local_address_in_a_container_gets_an_explanation(monkeypatch, tmp_path):
    refused = 'connection to server at "127.0.0.1", port 5432 failed: Connection refused'

    monkeypatch.setattr(manage, "_CONTAINER_MARK", tmp_path / "missing")
    assert manage._localhost_hint(refused) == ""

    (tmp_path / "dockerenv").touch()
    monkeypatch.setattr(manage, "_CONTAINER_MARK", tmp_path / "dockerenv")
    assert "host.docker.internal" in manage._localhost_hint(refused)
    assert manage._localhost_hint('connection to server at "10.0.0.5", port 5432 failed') == ""
