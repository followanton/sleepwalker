"""
PostgreSQL access  (database.py)

Sleepwalker works with any PostgreSQL server, version 14 or newer: the one
Compose starts, your own, or a hosted one such as Supabase, Neon or RDS. The only
setting is ``DATABASE_URL``. Everything is stored in the schema ``sleepwalker``;
see migrations/ and manage.py.

Queries are written with a small builder::

    db = get_database()
    rows = db.table("tests").select("id,name").eq("user_id", user_id).limit(10).execute().data
    result = db.rpc("claim_content_runs", {"p_limit": 5}).execute().data

Rows and function results come back the way they look in JSON: UUIDs and times are
text, numbers are numbers, JSON columns are dicts and lists. Values are always sent
as parameters. Names of tables, columns and functions come from the code, never from
a request, and are quoted.

Every statement runs in its own transaction. Work that has to change several rows
together is a database function.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import threading
import uuid
from typing import Any, Iterable, Mapping, Optional, Sequence

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg_pool import ConnectionPool

from sleepwalker.storable import storable_json

logger = logging.getLogger(__name__)

SCHEMA = "sleepwalker"
CONNECT_TIMEOUT_SECONDS = 10
STATEMENT_TIMEOUT_SECONDS = 60
DEFAULT_POOL_SIZE = 10
_VOID_OID = 2278


# Any refusal or failure from the server. ``sqlstate`` holds the PostgreSQL error code.
DatabaseError = psycopg.Error

# The server cannot be reached or a statement takes too long.
DatabaseUnavailable = psycopg.OperationalError


class DatabaseConfigError(RuntimeError):
    """DATABASE_URL is missing or cannot be used. The message never contains it."""


class RowNotFound(LookupError):
    """``.single()`` expected exactly one row."""


class Result:
    """What a query returned: a list of rows, one row, or a function's result."""

    __slots__ = ("data",)

    def __init__(self, data: Any) -> None:
        self.data = data


def _is_private_host(host: str) -> bool:
    """Whether a database host is on this machine or a private network.

    Compose service names have no dot. Unix sockets start with a slash.
    """

    host = host.strip("[]")
    if not host or host.startswith(("/", "@")):
        return True
    if "." not in host and ":" not in host:
        return True
    if host.endswith((".localhost", ".internal", ".local")):
        return True
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return False


def _cuts_password_short(settings: Mapping[str, Any]) -> bool:
    """Whether an unencoded "@" or "/" ended the password too early.

    The rest of it is then taken for the host, the port or the database name, and
    errors such as "failed to resolve host" would show it.
    """

    ports = str(settings.get("port") or "").split(",")
    return (
        "@" in str(settings.get("host") or "")[1:]
        or "@" in str(settings.get("dbname") or "")
        or not all(port.isdecimal() for port in ports if port)
    )


def connection_settings(url: Optional[str]) -> str:
    """The connection string to use for a DATABASE_URL.

    Connections to public hosts are encrypted: without an ``sslmode``, the PostgreSQL
    client would fall back to an unencrypted connection. One set in the URL or in
    PGSSLMODE is kept.
    """

    url = (url or "").strip()
    if not url:
        raise DatabaseConfigError("DATABASE_URL is not set")
    if not url.startswith(("postgresql://", "postgres://")):
        raise DatabaseConfigError("DATABASE_URL must start with postgresql://")
    try:
        settings = conninfo_to_dict(url)
    except psycopg.ProgrammingError:
        settings = None
    if settings is None or _cuts_password_short(settings):
        # Never repeat what is wrong with it: that can be a part of the password.
        raise DatabaseConfigError(
            "DATABASE_URL is not a valid PostgreSQL address. Percent-encode special characters "
            "in the password, for example @ as %40 and / as %2F, and leave out parameters that "
            "PostgreSQL does not know, such as pgbouncer=true"
        )
    # Where it really connects to: with both given, the host is only a name.
    hosts = str(settings.get("hostaddr") or settings.get("host") or os.getenv("PGHOST") or "").split(",")
    if "sslmode" not in settings and not os.getenv("PGSSLMODE") and not all(map(_is_private_host, hosts)):
        settings["sslmode"] = "require"
    settings.setdefault("connect_timeout", CONNECT_TIMEOUT_SECONDS)
    settings.setdefault("application_name", "sleepwalker")
    return make_conninfo(**settings)


def _configure(connection: psycopg.Connection) -> None:
    # Some transaction poolers do not keep these two. Nothing depends on them: rows have
    # their times in UTC either way, and the server has a time limit of its own.
    connection.execute("SET TIME ZONE 'UTC'")
    connection.execute(f"SET statement_timeout = '{STATEMENT_TIMEOUT_SECONDS}s'")


def connect(url: Optional[str] = None) -> psycopg.Connection:
    """One plain connection, for migrations and the admin command."""

    connection = psycopg.connect(
        connection_settings(url if url is not None else os.getenv("DATABASE_URL")),
        autocommit=True,
        prepare_threshold=None,
    )
    _configure(connection)
    return connection


def _parameter(value: Any) -> Any:
    """A value in the text form PostgreSQL reads for any column type."""

    if value is None or isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (Mapping, list, tuple)):
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


class Query:
    """One statement on one table. Build it, then call ``execute()``."""

    def __init__(self, pool: ConnectionPool, table: str) -> None:
        self._pool = pool
        self._table = sql.Identifier(SCHEMA, table)
        self._action = "select"
        self._columns: sql.Composable = sql.SQL("*")
        self._payload: Any = None
        self._filters: list[sql.Composable] = []
        self._parameters: list[Any] = []
        self._order: list[sql.Composable] = []
        self._limit: Optional[int] = None
        self._offset: Optional[int] = None
        self._single = False
        self._negate = False

    # What to do

    def select(self, columns: str = "*") -> "Query":
        names = [name.strip() for name in columns.split(",") if name.strip()]
        self._action = "select"
        if names and names != ["*"]:
            self._columns = sql.SQL(", ").join(map(sql.Identifier, names))
        return self

    def insert(self, rows: Any) -> "Query":
        return self._write("insert", rows if isinstance(rows, list) else [rows])

    def update(self, values: Mapping[str, Any]) -> "Query":
        return self._write("update", [values])

    def delete(self) -> "Query":
        self._action = "delete"
        return self

    def _write(self, action: str, rows: Sequence[Mapping[str, Any]]) -> "Query":
        if not rows or not rows[0] or any(row.keys() != rows[0].keys() for row in rows):
            raise ValueError(f"{action} needs rows that all name the same columns")
        self._action = action
        self._payload = rows
        return self

    # Which rows

    def _where(self, column: str, condition: str, *values: Any) -> "Query":
        clause = sql.SQL(condition).format(sql.Identifier(column))
        if self._negate:
            clause = sql.SQL("NOT ({})").format(clause)
            self._negate = False
        self._filters.append(clause)
        self._parameters.extend(map(_parameter, values))
        return self

    @property
    def not_(self) -> "Query":
        """Negates the next condition."""

        self._negate = True
        return self

    def eq(self, column: str, value: Any) -> "Query":
        return self._where(column, "t.{} = %s", value)

    def differs(self, column: str, value: Any) -> "Query":
        """Rows where the column is empty or has another value."""

        return self._where(column, "t.{} IS DISTINCT FROM %s", value)

    def gt(self, column: str, value: Any) -> "Query":
        return self._where(column, "t.{} > %s", value)

    def gte(self, column: str, value: Any) -> "Query":
        return self._where(column, "t.{} >= %s", value)

    def lt(self, column: str, value: Any) -> "Query":
        return self._where(column, "t.{} < %s", value)

    def is_null(self, column: str) -> "Query":
        return self._where(column, "t.{} IS NULL")

    def in_(self, column: str, values: Iterable[Any]) -> "Query":
        values = list(values)
        if not values:
            return self._where(column, "t.{} IS NULL AND FALSE")
        return self._where(column, "t.{} IN (" + ", ".join(["%s"] * len(values)) + ")", *values)

    def contains(self, column: str, value: Any) -> "Query":
        """Rows whose JSON column contains the value."""

        return self._where(column, "t.{} @> %s::jsonb", value)

    # Which part of the result

    def order(self, column: str, *, desc: bool = False) -> "Query":
        direction = "t.{} DESC" if desc else "t.{} ASC"
        self._order.append(sql.SQL(direction).format(sql.Identifier(column)))
        return self

    def limit(self, count: int) -> "Query":
        self._limit = int(count)
        return self

    def range(self, first: int, last: int) -> "Query":
        """Rows first to last, both included, counted from zero."""

        self._offset = int(first)
        self._limit = int(last) - int(first) + 1
        return self

    def single(self) -> "Query":
        """Return one row instead of a list, and raise RowNotFound without exactly one."""

        self._single = True
        return self

    # Running it

    def _statement(self) -> tuple[sql.Composable, list[Any]]:
        where = sql.SQL("")
        if self._filters:
            where = sql.SQL(" WHERE ") + sql.SQL(" AND ").join(self._filters)
        if self._action == "select":
            tail = sql.SQL("")
            if self._order:
                tail += sql.SQL(" ORDER BY ") + sql.SQL(", ").join(self._order)
            if self._limit is not None:
                tail += sql.SQL(" LIMIT {}").format(sql.Literal(self._limit))
            if self._offset:
                tail += sql.SQL(" OFFSET {}").format(sql.Literal(self._offset))
            statement = sql.SQL("SELECT sleepwalker.row_json(r) FROM (SELECT {} FROM {} AS t{}{}) AS r").format(
                self._columns, self._table, where, tail
            )
            return statement, self._parameters
        if self._action == "insert":
            columns = sql.SQL(", ").join(map(sql.Identifier, self._payload[0]))
            statement = sql.SQL(
                "INSERT INTO {0} AS t ({1}) SELECT {1} FROM jsonb_populate_recordset(NULL::{0}, %s::jsonb)"
                " RETURNING sleepwalker.row_json(t)"
            ).format(self._table, columns)
            return statement, [_parameter(storable_json(self._payload))]
        if not self._filters:
            raise ValueError(f"{self._action} without a condition would change every row")
        if self._order or self._limit is not None:
            raise ValueError(f"{self._action} changes every row that matches: it takes no order or limit")
        if self._action == "update":
            assignments = sql.SQL(", ").join(
                sql.SQL("{0} = v.{0}").format(sql.Identifier(name)) for name in self._payload[0]
            )
            statement = sql.SQL(
                "UPDATE {0} AS t SET {1} FROM jsonb_populate_record(NULL::{0}, %s::jsonb) AS v{2}"
                " RETURNING sleepwalker.row_json(t)"
            ).format(self._table, assignments, where)
            return statement, [_parameter(storable_json(self._payload[0])), *self._parameters]
        statement = sql.SQL("DELETE FROM {} AS t{} RETURNING sleepwalker.row_json(t)").format(self._table, where)
        return statement, self._parameters

    def execute(self) -> Result:
        if self._negate:
            raise ValueError("not_ needs a condition after it")
        statement, parameters = self._statement()
        with self._pool.connection() as connection:
            rows = [row[0] for row in connection.execute(statement, parameters).fetchall()]
        if not self._single:
            return Result(rows)
        if len(rows) != 1:
            raise RowNotFound(f"expected one row, found {len(rows)}")
        return Result(rows[0])


class FunctionCall:
    """A call of a database function with named arguments."""

    def __init__(self, pool: ConnectionPool, name: str, arguments: Optional[Mapping[str, Any]]) -> None:
        self._pool = pool
        self._name = sql.Identifier(SCHEMA, name)
        self._arguments = dict(arguments or {})

    def execute(self) -> Result:
        arguments = sql.SQL(", ").join(
            sql.SQL("{} => %s").format(sql.Identifier(name)) for name in self._arguments
        )
        statement = sql.SQL("SELECT {}({})").format(self._name, arguments)
        parameters = [_parameter(storable_json(value)) for value in self._arguments.values()]
        with self._pool.connection() as connection:
            cursor = connection.execute(statement, parameters)
            value = cursor.fetchone()[0]
            returns_nothing = cursor.description[0].type_code == _VOID_OID
        if returns_nothing:
            return Result(None)
        return Result(str(value) if isinstance(value, uuid.UUID) else value)


class Database:
    """A pool of connections to the Sleepwalker schema. Safe to use from threads."""

    def __init__(self, url: str, *, pool_size: int = DEFAULT_POOL_SIZE) -> None:
        self._pool = ConnectionPool(
            connection_settings(url),
            min_size=1,
            max_size=max(1, pool_size),
            timeout=CONNECT_TIMEOUT_SECONDS,
            # Prepared statements do not survive transaction poolers such as the
            # ones in front of Supabase and Neon.
            kwargs={"autocommit": True, "prepare_threshold": None},
            configure=_configure,
            # A database restart leaves dead connections behind; check before use.
            check=ConnectionPool.check_connection,
            name="sleepwalker",
            open=False,
        )
        self._pool.open(wait=False)

    def table(self, name: str) -> Query:
        return Query(self._pool, name)

    def rpc(self, name: str, arguments: Optional[Mapping[str, Any]] = None) -> FunctionCall:
        return FunctionCall(self._pool, name, arguments)

    def close(self) -> None:
        self._pool.close()


_database: Optional[Database] = None
_database_lock = threading.Lock()


def _pool_size() -> int:
    try:
        return max(1, min(int(os.getenv("DATABASE_POOL_SIZE", "") or DEFAULT_POOL_SIZE), 100))
    except ValueError:
        logger.warning("DATABASE_POOL_SIZE is not a number; using %d", DEFAULT_POOL_SIZE)
        return DEFAULT_POOL_SIZE


def get_database() -> Database:
    """The database this process uses, opened on first use."""

    global _database
    if _database is None:
        with _database_lock:
            if _database is None:
                _database = Database(os.getenv("DATABASE_URL", ""), pool_size=_pool_size())
    return _database


__all__ = [
    "Database",
    "DatabaseConfigError",
    "DatabaseError",
    "DatabaseUnavailable",
    "RowNotFound",
    "SCHEMA",
    "connect",
    "connection_settings",
    "get_database",
]
