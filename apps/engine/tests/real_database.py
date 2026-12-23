"""Databases on a real PostgreSQL server, for the tests that need one.

Set TEST_DATABASE_URL to a server whose role may create databases and roles. Every test
module works in databases of its own with random names and drops them afterwards; the
database in the address itself is not changed.
"""

from __future__ import annotations

import os
import uuid
from contextlib import contextmanager
from typing import Iterator, Optional
from urllib.parse import quote, urlsplit, urlunsplit

import psycopg
import pytest
from psycopg import sql

import database
import manage

SERVER_URL = os.getenv("TEST_DATABASE_URL", "").strip()
if not SERVER_URL and os.getenv("GITHUB_ACTIONS") == "true":
    # The workflow starts a server for these tests. Skipping them there would hide a mistake.
    raise RuntimeError("TEST_DATABASE_URL is not set in CI")
needs_postgres = pytest.mark.skipif(
    not SERVER_URL,
    reason="needs a PostgreSQL server: set TEST_DATABASE_URL to its address to run these tests",
)


def _admin() -> psycopg.Connection:
    return psycopg.connect(SERVER_URL, autocommit=True)


def address(url: str, *, name: Optional[str] = None, role: Optional[str] = None, password: str = "") -> str:
    """The same server with another database or another login."""

    parts = urlsplit(url)
    login, _, place = parts.netloc.rpartition("@")
    if role:
        login = f"{role}:{quote(password, safe='')}"
    return urlunsplit(parts._replace(netloc=f"{login}@{place}", path=f"/{name}" if name else parts.path))


@contextmanager
def temporary_database(*, migrated: bool = True, owner: Optional[str] = None) -> Iterator[str]:
    """The address of a new database that is dropped at the end."""

    name = f"sleepwalker_test_{uuid.uuid4().hex[:12]}"
    with _admin() as admin:
        statement = sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name))
        if owner:
            statement += sql.SQL(" OWNER {}").format(sql.Identifier(owner))
        admin.execute(statement)
        try:
            url = address(SERVER_URL, name=name)
            if migrated:
                with database.connect(url) as connection:
                    manage.migrate(connection)
            yield url
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@contextmanager
def temporary_role(password: str) -> Iterator[str]:
    """The name of a new role without any rights. Drop what it owns before the end."""

    name = f"sleepwalker_test_{uuid.uuid4().hex[:12]}"
    with _admin() as admin:
        admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(name), sql.Literal(password)))
        try:
            yield name
        finally:
            admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(name)))
