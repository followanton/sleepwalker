"""database.py: how statements are built, which addresses it accepts, and how it behaves
on a real server (those tests run when TEST_DATABASE_URL is set)."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

import database
from database import (
    Database,
    DatabaseConfigError,
    DatabaseError,
    DatabaseUnavailable,
    FunctionCall,
    Query,
    RowNotFound,
    connection_settings,
)
from tests.real_database import needs_postgres, temporary_database

NASTY = "x'; DROP TABLE tests; --"
PASSWORD = "Se(ret"


class _Pool:
    """Stands in for the connection pool: keeps the statement and returns prepared rows."""

    def __init__(self, *rows, type_code=0):
        self.rows, self.type_code = rows, type_code

    @contextmanager
    def connection(self):
        yield self

    def execute(self, statement, parameters):
        self.statement, self.parameters = statement.as_string(None), parameters
        return self

    def fetchall(self):
        return [(row,) for row in self.rows]

    def fetchone(self):
        return (self.rows[0],)

    @property
    def description(self):
        return [SimpleNamespace(type_code=self.type_code)]


@pytest.fixture
def pool():
    return _Pool()


# Building statements -------------------------------------------------------------


def test_a_select_names_its_columns_and_sends_values_as_parameters(pool):
    Query(pool, "tests").select("id, name").eq("user_id", "u").differs("status", "good").gt("a", 1).gte("b", 2).lt(
        "c", 3
    ).is_null("d").in_("e", ["x", "y"]).contains("f", {"k": 1}).order("created_at", desc=True).order("id").range(
        20, 29
    ).execute()
    assert pool.statement == (
        'SELECT sleepwalker.row_json(r) FROM (SELECT "id", "name" FROM "sleepwalker"."tests" AS t'
        ' WHERE t."user_id" = %s AND t."status" IS DISTINCT FROM %s AND t."a" > %s AND t."b" >= %s AND t."c" < %s'
        ' AND t."d" IS NULL AND t."e" IN (%s, %s) AND t."f" @> %s::jsonb'
        ' ORDER BY t."created_at" DESC, t."id" ASC LIMIT 10 OFFSET 20) AS r'
    )
    assert pool.parameters == ["u", "good", "1", "2", "3", "x", "y", '{"k": 1}']


@pytest.mark.parametrize("columns", ["*", "", " "])
def test_all_columns(pool, columns):
    Query(pool, "tests").select(columns).execute()
    assert pool.statement == 'SELECT sleepwalker.row_json(r) FROM (SELECT * FROM "sleepwalker"."tests" AS t) AS r'


def test_an_empty_list_matches_nothing_and_not_applies_to_one_condition(pool):
    Query(pool, "tests").select("id").not_.eq("a", 1).in_("b", []).not_.is_null("c").execute()
    assert ' WHERE NOT (t."a" = %s) AND t."b" IS NULL AND FALSE AND NOT (t."c" IS NULL)' in pool.statement
    with pytest.raises(ValueError, match="not_ needs a condition"):
        Query(pool, "tests").select("id").not_.execute()


def test_writes_go_through_one_json_parameter(pool):
    Query(pool, "tests").insert([{"name": NASTY, "prompts": ["a"]}, {"prompts": None, "name": "b"}]).execute()
    assert pool.statement == (
        'INSERT INTO "sleepwalker"."tests" AS t ("name", "prompts") SELECT "name", "prompts"'
        ' FROM jsonb_populate_recordset(NULL::"sleepwalker"."tests", %s::jsonb) RETURNING sleepwalker.row_json(t)'
    )
    assert pool.parameters == [f'[{{"name": "{NASTY}", "prompts": ["a"]}}, {{"prompts": null, "name": "b"}}]']
    Query(pool, "tests").update({"name": "n", "status": None}).eq("id", "1").execute()
    assert pool.statement == (
        'UPDATE "sleepwalker"."tests" AS t SET "name" = v."name", "status" = v."status"'
        ' FROM jsonb_populate_record(NULL::"sleepwalker"."tests", %s::jsonb) AS v WHERE t."id" = %s RETURNING sleepwalker.row_json(t)'
    )
    assert pool.parameters == ['{"name": "n", "status": null}', "1"]
    Query(pool, "tests").delete().eq("id", "1").execute()
    assert pool.statement == 'DELETE FROM "sleepwalker"."tests" AS t WHERE t."id" = %s RETURNING sleepwalker.row_json(t)'


def test_names_are_quoted_and_values_never_become_part_of_a_statement(pool):
    quoted = '"' + 'a"b; DROP TABLE x'.replace('"', '""') + '"'
    name = 'a"b; DROP TABLE x'
    for query in (
        Query(pool, name).select(name).eq(name, NASTY).order(name),
        Query(pool, name).insert({name: NASTY}),
        Query(pool, name).update({name: NASTY}).in_(name, [NASTY, NASTY]),
        Query(pool, name).delete().not_.contains(name, [NASTY]),
        FunctionCall(_Pool(1), name, {name: NASTY}),
    ):
        query._pool = pool if isinstance(query, Query) else query._pool
        query.execute()
        statement = query._pool.statement
        assert f'"sleepwalker".{quoted}' in statement
        assert "DROP TABLE" not in statement.replace(quoted, "")
        assert any("DROP TABLE tests" in value for value in query._pool.parameters)


def test_function_calls_use_named_arguments():
    pool = _Pool({"claimed_count": 0})
    result = FunctionCall(pool, "claim_content_runs", {"p_limit": 5, "p_worker_id": None, "p_data": {"a": [1]}}).execute()
    assert pool.statement == (
        'SELECT "sleepwalker"."claim_content_runs"("p_limit" => %s, "p_worker_id" => %s, "p_data" => %s)'
    )
    assert pool.parameters == ["5", None, '{"a": [1]}']
    assert result.data == {"claimed_count": 0}
    identifier = uuid.uuid4()
    assert FunctionCall(_Pool(identifier), "create_account", None).execute().data == str(identifier)
    assert FunctionCall(_Pool("", type_code=2278), "refresh_saved_test_summary", {}).execute().data is None


def test_values_are_sent_as_text():
    when = datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc)
    identifier = uuid.uuid4()
    for value, text in [
        (None, None), ("a", "a"), (True, "true"), (False, "false"), (3, "3"), (1.5, "1.5"), (Decimal("0.10"), "0.10"),
        (when, "2026-01-02T03:04:00+00:00"), (identifier, str(identifier)), ([1, "é"], '[1, "é"]'), ({}, "{}"),
    ]:
        assert database._parameter(value) == text
    with pytest.raises(ValueError):
        database._parameter({"score": float("nan")})


@pytest.mark.parametrize("write", [
    lambda query: query.update({"name": "x"}),
    lambda query: query.delete(),
    lambda query: query.update({"name": "x"}).eq("id", 1).limit(1),
    lambda query: query.delete().eq("id", 1).order("id"),
    lambda query: query.delete().eq("id", 1).range(0, 1),
    lambda query: query.insert([]),
    lambda query: query.insert({}),
    lambda query: query.update({}),
    lambda query: query.insert([{"a": 1}, {"b": 2}]),
])
def test_writes_that_would_do_something_else_are_refused(pool, write):
    with pytest.raises(ValueError):
        write(Query(pool, "tests")).execute()
    assert not hasattr(pool, "statement"), "Nothing was sent"


def test_single_needs_exactly_one_row():
    assert Query(_Pool({"id": 1}), "tests").select("id").single().execute().data == {"id": 1}
    assert Query(_Pool({"id": 1}, {"id": 2}), "tests").select("id").execute().data == [{"id": 1}, {"id": 2}]
    for rows in ([], [{"id": 1}, {"id": 2}]):
        with pytest.raises(RowNotFound, match=f"found {len(rows)}"):
            Query(_Pool(*rows), "tests").select("id").single().execute()


# DATABASE_URL --------------------------------------------------------------------


@pytest.fixture(autouse=True)
def no_client_settings(monkeypatch):
    for name in ("PGSSLMODE", "PGHOST", "PGHOSTADDR", "PGPASSWORD", "PGSERVICE", "PGOPTIONS"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("host, sslmode", [
    ("db.example.com", "require"), ("8.8.8.8", "require"), ("[2606:4700::1]", "require"),
    ("db.example.com:5433,10.0.0.1:5432", "require"), ("db.example.com.", "require"),
    ("localhost", None), ("postgres", None), ("127.0.0.1", None), ("10.1.2.3", None), ("192.168.1.5:6432", None),
    ("[::1]", None), ("[fd00::1]", None), ("host.docker.internal", None), ("db.local", None), ("", None),
    ("%2Fvar%2Frun%2Fpostgresql", None), ("10.0.0.1,10.0.0.2", None),
])
def test_connections_to_public_hosts_are_encrypted(host, sslmode):
    settings = conninfo_to_dict(connection_settings(f"postgresql://user:pw@{host}/db"))
    assert settings.get("sslmode") == sslmode


@pytest.mark.parametrize("host, address, sslmode", [
    ("", "8.8.8.8", "require"), ("postgres", "8.8.8.8", "require"), ("db.example.com", "10.0.0.1", None),
])
def test_the_address_decides_when_it_differs_from_the_host(host, address, sslmode):
    settings = conninfo_to_dict(connection_settings(f"postgresql://user:pw@{host}/db?hostaddr={address}"))
    assert settings.get("sslmode") == sslmode


def test_a_chosen_sslmode_is_kept(monkeypatch):
    public = "postgresql://user:pw@db.example.com/db"
    for mode in ("disable", "verify-full"):
        assert conninfo_to_dict(connection_settings(f"{public}?sslmode={mode}"))["sslmode"] == mode
    monkeypatch.setenv("PGSSLMODE", "verify-full")
    assert "sslmode" not in conninfo_to_dict(connection_settings(public)), "The client reads PGSSLMODE itself"
    monkeypatch.delenv("PGSSLMODE")
    monkeypatch.setenv("PGHOST", "db.example.com")
    assert conninfo_to_dict(connection_settings("postgresql:///db"))["sslmode"] == "require"


def test_defaults_and_everything_else_in_the_address():
    settings = conninfo_to_dict(connection_settings(" postgres://me:p%40ss%2Fw@10.0.0.1:6543/db?application_name=mine "))
    assert settings == {
        "user": "me", "password": "p@ss/w", "host": "10.0.0.1", "port": "6543", "dbname": "db",
        "application_name": "mine", "connect_timeout": "10",
    }
    settings = conninfo_to_dict(connection_settings("postgresql://localhost/db?connect_timeout=3"))
    assert (settings["connect_timeout"], settings["application_name"]) == ("3", "sleepwalker")


@pytest.mark.parametrize("url, message", [
    (None, "DATABASE_URL is not set"), ("  ", "DATABASE_URL is not set"),
    (f"mysql://user:{PASSWORD}@host/db", "must start with postgresql://"),
    (f"host=localhost password={PASSWORD}", "must start with postgresql://"),
    (f"https://user:{PASSWORD}@project.supabase.co", "must start with postgresql://"),
])
def test_addresses_of_something_else_are_refused(url, message):
    with pytest.raises(DatabaseConfigError, match=message) as error:
        connection_settings(url)
    assert PASSWORD not in str(error.value)


@pytest.mark.parametrize("password", ["Se(ret@tail", "Se(ret/tail", "Se(ret:tail@x", "Se(ret%tail", "Se(ret?tail", "Se(ret#tail/x", "Se(ret@a@b/c"])
def test_no_part_of_a_password_appears_in_an_error(password):
    url = f"postgresql://user:{password}@127.0.0.1:1/db"
    with pytest.raises((DatabaseConfigError, DatabaseUnavailable)) as error:
        database.connect(url)
    text = f"{error.value} {error.value.__cause__} {error.value.__context__}"
    for part in ("Se(ret", "tail"):
        assert part not in text, text


def test_parameters_postgresql_does_not_know_are_explained():
    with pytest.raises(DatabaseConfigError, match="pgbouncer=true"):
        connection_settings(f"postgresql://user:{PASSWORD}@localhost:6543/db?pgbouncer=true")


def test_an_unreachable_server_is_unavailable_and_the_logs_hold_no_password(monkeypatch, caplog):
    monkeypatch.setattr(database, "CONNECT_TIMEOUT_SECONDS", 1)
    db = Database(f"postgresql://user:{PASSWORD}@127.0.0.1:1/db")
    try:
        with caplog.at_level(logging.DEBUG), pytest.raises(DatabaseUnavailable) as error:
            db.table("tests").select("id").execute()
    finally:
        db.close()
    assert "Connection refused" in caplog.text or "refused" in str(error.value)
    assert PASSWORD not in caplog.text + str(error.value)


def test_get_database_opens_one_pool_for_all_threads(monkeypatch):
    opened = []

    def slow(url, *, pool_size):
        time.sleep(0.05)
        opened.append((url, pool_size))
        return SimpleNamespace(url=url)

    monkeypatch.setattr(database, "_database", None)
    monkeypatch.setattr(database, "Database", slow)
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/db")
    monkeypatch.setenv("DATABASE_POOL_SIZE", "7")
    with ThreadPoolExecutor(8) as threads:
        found = list(threads.map(lambda _: database.get_database(), range(8)))
    assert opened == [("postgresql://localhost/db", 7)]
    assert all(db is found[0] for db in found)


def test_get_database_needs_an_address(monkeypatch):
    monkeypatch.setattr(database, "_database", None)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(DatabaseConfigError, match="not set"):
        database.get_database()
    assert database._database is None


@pytest.mark.parametrize("value, size", [(None, 10), ("", 10), ("25", 25), ("0", 1), ("-3", 1), ("5000", 100), ("many", 10)])
def test_pool_size(monkeypatch, value, size):
    monkeypatch.delenv("DATABASE_POOL_SIZE", raising=False)
    if value is not None:
        monkeypatch.setenv("DATABASE_POOL_SIZE", value)
    assert database._pool_size() == size


# On a real server ----------------------------------------------------------------


@pytest.fixture(scope="module")
def server():
    with temporary_database() as url:
        with database.connect(url) as admin:
            # Seen from inside a connection of the pool.
            admin.execute("""
                CREATE FUNCTION sleepwalker.test_setting(p_name text) RETURNS text LANGUAGE sql
                  AS 'SELECT current_setting(p_name)';
                CREATE FUNCTION sleepwalker.test_prepared() RETURNS integer LANGUAGE sql
                  AS 'SELECT count(*)::int FROM pg_prepared_statements';
                CREATE FUNCTION sleepwalker.test_backend() RETURNS integer LANGUAGE sql AS 'SELECT pg_backend_pid()';
                CREATE FUNCTION sleepwalker.test_sleep(p_seconds numeric) RETURNS void LANGUAGE sql
                  AS 'SELECT pg_sleep(p_seconds::float8)';
                CREATE FUNCTION sleepwalker.test_echo(p_value jsonb) RETURNS jsonb LANGUAGE sql AS 'SELECT p_value';
                CREATE TABLE public.tests (name text);
                INSERT INTO public.tests VALUES ('a table of somebody else');
            """)
        yield url


@pytest.fixture
def db(server):
    opened = Database(server, pool_size=3)
    with database.connect(server) as admin:
        admin.execute("DELETE FROM sleepwalker.profiles")
    try:
        yield opened
    finally:
        opened.close()


@pytest.fixture
def user(db):
    return db.rpc("create_account", {"p_starting_credits": 0}).execute().data


def _saved_test(user, **fields):
    return {"user_id": user, "name": "Test", "url": "https://example.test", "test_type": "ai_citations", **fields}


@needs_postgres
def test_rows_look_the_way_they_do_in_json(db, user):
    prompts = ["What is \"it\"?", "Ünïcode 🌙", "a\\b\n\tc", "it's, {fine}"]
    rows = db.table("tests").insert(_saved_test(
        user, prompts=prompts, competitors=["Acme, Inc", 'B"C', "{}"], alert_threshold=80, schedule="daily",
    )).execute().data
    assert len(rows) == 1
    row = db.table("tests").select("*").eq("id", rows[0]["id"]).single().execute().data
    assert row == rows[0], "A write returns the row as a read would"
    assert (row["prompts"], row["competitors"]) == (prompts, ["Acme, Inc", 'B"C', "{}"])
    assert (row["alert_threshold"], row["brand_name"], row["user_id"]) == (80, None, user)
    assert str(uuid.UUID(row["id"])) == row["id"]
    created = datetime.fromisoformat(row["created_at"])
    assert row["created_at"].endswith("+00:00") and abs((datetime.now(timezone.utc) - created).total_seconds()) < 60

    grant = db.rpc("grant_admin_credits", {"p_user_id": user, "p_credit_units": Decimal("2.50"), "p_note": "é"}).execute().data
    stored = db.table("credit_grants").select("credit_units,metadata,expires_at").eq("id", grant).single().execute().data
    assert stored == {"credit_units": 2.5, "metadata": {"grant_type": "admin", "note": "é"}, "expires_at": None}
    flags = db.table("profiles").select("notify_email").eq("id", user).single().execute().data
    assert flags == {"notify_email": True}


@needs_postgres
def test_filters_order_and_ranges(db, user):
    db.table("tests").insert([
        _saved_test(user, name=f"n{n}", alert_threshold=n * 10, brand_name=None if n == 2 else f"b{n}",
                    prompts=[f"p{n}", "all"])
        for n in range(5)
    ]).execute()

    def names(build):
        return [row["name"] for row in build(db.table("tests").select("name")).order("name").execute().data]

    everything = ["n0", "n1", "n2", "n3", "n4"]
    assert names(lambda q: q) == everything
    assert names(lambda q: q.eq("alert_threshold", 30)) == ["n3"]
    assert names(lambda q: q.gt("alert_threshold", 20).lt("alert_threshold", 40)) == ["n3"]
    assert names(lambda q: q.gte("alert_threshold", 20).not_.eq("name", "n3")) == ["n2", "n4"]
    assert names(lambda q: q.is_null("brand_name")) == ["n2"]
    assert names(lambda q: q.not_.is_null("brand_name")) == ["n0", "n1", "n3", "n4"]
    assert names(lambda q: q.differs("brand_name", "b1")) == ["n0", "n2", "n3", "n4"]
    assert names(lambda q: q.in_("name", ["n4", "n0", NASTY])) == ["n0", "n4"]
    assert names(lambda q: q.in_("name", [])) == []
    assert names(lambda q: q.not_.in_("name", [])) == everything
    assert names(lambda q: q.contains("prompts", ["p1"])) == ["n1"]
    assert names(lambda q: q.eq("name", NASTY)) == []
    ordered = db.table("tests").select("name").order("alert_threshold", desc=True)
    assert [row["name"] for row in ordered.range(1, 2).execute().data] == ["n3", "n2"]
    assert db.table("tests").select("name").limit(0).execute().data == []
    assert len(db.table("tests").select("id").limit(3).execute().data) == 3


@needs_postgres
def test_updates_and_deletes_change_the_matching_rows_only(db, user):
    first, second = db.table("tests").insert([_saved_test(user, name="a", prompts=["p"]), _saved_test(user, name="b", prompts=["p"])]).execute().data
    changed = db.table("tests").update({"name": NASTY, "prompts": None, "competitors": []}).eq("id", first["id"]).execute().data
    assert [(row["name"], row["prompts"], row["competitors"]) for row in changed] == [(NASTY, None, [])]
    assert db.table("tests").select("name,prompts").eq("id", second["id"]).single().execute().data == {"name": "b", "prompts": ["p"]}
    assert db.table("tests").update({"name": "c"}).eq("id", str(uuid.uuid4())).execute().data == []
    assert [row["id"] for row in db.table("tests").delete().eq("id", first["id"]).execute().data] == [first["id"]]
    assert [row["id"] for row in db.table("tests").select("id").execute().data] == [second["id"]]


@needs_postgres
def test_characters_postgresql_cannot_store_are_cleaned(db, user):
    text = "a\x00b \ud83d\ude00 \ud83d end"
    row = db.table("tests").insert(_saved_test(user, name=text, prompts=[text])).execute().data[0]
    assert (row["name"], row["prompts"]) == ("ab 😀 \ufffd end", ["ab 😀 \ufffd end"])
    row = db.table("tests").update({"brand_name": text}).eq("id", row["id"]).execute().data[0]
    assert row["brand_name"] == "ab 😀 \ufffd end"
    assert db.rpc("test_echo", {"p_value": {text: [text]}}).execute().data == {"ab 😀 \ufffd end": ["ab 😀 \ufffd end"]}


@needs_postgres
def test_errors_carry_the_postgresql_code(db, user):
    with pytest.raises(DatabaseError) as error:
        db.table("tests").insert(_saved_test(user, url="")).execute()
    assert error.value.sqlstate == "23514"
    with pytest.raises(DatabaseError) as error:
        db.rpc("grant_admin_credits", {"p_user_id": user, "p_credit_units": -1}).execute()
    assert "p_credit_units must be greater than 0" in str(error.value)
    for call, state in [
        (db.table("tests").select("nothing"), "42703"), (db.table("nothing").select("*"), "42P01"),
        (db.rpc("nothing"), "42883"), (db.table("tests").select("id").eq("id", "not-an-id"), "22P02"),
    ]:
        with pytest.raises(DatabaseError) as error:
            call.execute()
        assert error.value.sqlstate == state
    assert db.table("profiles").select("id").execute().data == [{"id": user}], "The pool still works"


@needs_postgres
def test_what_functions_return(db, user):
    assert db.rpc("refresh_saved_test_summary", {"p_test_id": str(uuid.uuid4())}).execute().data is None
    assert db.rpc("claim_due_scheduled_test").execute().data is None
    assert db.rpc("prune_audit_events").execute().data == 0
    assert db.rpc("claim_content_runs", {"p_worker_id": "w"}).execute().data["claimed_count"] == 0


@needs_postgres
def test_every_connection_uses_utc_a_time_limit_and_no_prepared_statements(server):
    with database.connect(server) as admin:
        admin.execute("ALTER DATABASE {} SET timezone = 'Asia/Kolkata'".format(admin.info.dbname))
    db = Database(server, pool_size=1)
    try:
        def setting(name):
            return db.rpc("test_setting", {"p_name": name}).execute().data

        assert [setting(name) for name in ("TimeZone", "statement_timeout", "application_name")] == ["UTC", "1min", "sleepwalker"]
        for _ in range(12):
            db.table("profiles").select("id").eq("notify_email", True).execute()
        assert db.rpc("test_prepared").execute().data == 0, "They would break behind a transaction pooler"
    finally:
        db.close()
    with database.connect(server) as connection:
        for _ in range(12):
            connection.execute("SELECT id FROM sleepwalker.profiles WHERE notify_email = %s", [True])
        row = connection.execute("SELECT current_setting('TimeZone'), (SELECT count(*) FROM pg_prepared_statements)").fetchone()
        assert row == ("UTC", 0)


@needs_postgres
def test_times_are_in_utc_whatever_the_session_says(server):
    """A transaction pooler can hand out a connection whose settings another client changed."""

    db = Database(server, pool_size=1)
    try:
        user = db.rpc("create_account", {}).execute().data
        with db._pool.connection() as connection:
            connection.execute("SET TIME ZONE 'Asia/Kolkata'")
        inserted = db.table("tests").insert(_saved_test(user)).execute().data[0]
        tests = db.table("tests")
        rows = [
            inserted,
            tests.select("created_at").eq("id", inserted["id"]).single().execute().data,
            db.table("tests").update({"name": "New"}).eq("id", inserted["id"]).execute().data[0],
            db.table("tests").delete().eq("id", inserted["id"]).execute().data[0],
        ]
        assert {row["created_at"] for row in rows} == {inserted["created_at"]}
        assert inserted["created_at"].endswith("+00:00")
        with db._pool.connection() as connection:
            assert connection.execute("SHOW TIME ZONE").fetchone() == ("Asia/Kolkata",), "The session still has its own"
    finally:
        db.close()


@needs_postgres
def test_a_statement_that_takes_too_long_is_stopped(server, monkeypatch):
    monkeypatch.setattr(database, "STATEMENT_TIMEOUT_SECONDS", 1)
    db = Database(server, pool_size=1)
    try:
        started = time.monotonic()
        with pytest.raises(DatabaseUnavailable):
            db.rpc("test_sleep", {"p_seconds": 20}).execute()
        assert time.monotonic() - started < 10
        assert db.rpc("test_sleep", {"p_seconds": 0}).execute().data is None
    finally:
        db.close()


@needs_postgres
def test_connections_that_died_are_replaced(server):
    db = Database(server, pool_size=1)
    try:
        before = db.rpc("test_backend").execute().data
        with database.connect(server) as admin:
            admin.execute("SELECT pg_terminate_backend(%s)", [before])
        assert db.rpc("test_backend").execute().data != before
    finally:
        db.close()


@needs_postgres
def test_threads_share_a_few_connections(db):
    barrier = threading.Barrier(12)

    def work(number):
        barrier.wait()
        return [
            (db.rpc("test_echo", {"p_value": [number, step]}).execute().data == [number, step], db.rpc("test_backend").execute().data)
            for step in range(10)
        ]

    with ThreadPoolExecutor(12) as threads:
        results = [item for items in threads.map(work, range(12)) for item in items]
    assert all(right for right, _ in results)
    assert len({backend for _, backend in results}) <= 3


@needs_postgres
def test_a_connection_can_be_encrypted_only_when_the_server_can(server):
    """With sslmode=require, a server without encryption is refused, not used in the clear."""

    with database.connect(server) as connection:
        encrypted = connection.execute("SELECT current_setting('ssl')").fetchone()[0] == "on"
    if encrypted:
        pytest.skip("this server offers encryption")
    separator = "&" if "?" in server else "?"
    with pytest.raises(psycopg.OperationalError, match="SSL"):
        database.connect(f"{server}{separator}sslmode=require")
