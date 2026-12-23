#!/usr/bin/env python3
"""
Administration  (manage.py)

Sleepwalker has no sign-up page: whoever can run this command on the server
administers it. It creates the database tables, accounts, API keys and MCP tokens::

    python manage.py migrate       create or update the database tables
    python manage.py setup         first start: an account, an API key and an MCP token
    python manage.py status        what is set up and what is waiting
    python manage.py keys          API keys: list, create, revoke
    python manage.py tokens        MCP tokens: list, create, revoke
    python manage.py credits       credit balance: show, add
    python manage.py accounts      accounts: list, create, update

Add --help to any of them for the options. With Docker Compose, put
``docker compose -f deploy/compose/docker-compose.yml exec engine`` in front.

It needs only DATABASE_URL. Keys and tokens are shown once, when they are created;
the database keeps their hashes.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

import psycopg
from psycopg.rows import dict_row

from api_security import (
    API_READ_SCOPES,
    SUPPORTED_API_SCOPES,
    api_key_display_prefix,
    generate_api_key,
    hash_api_key,
)
from database import DatabaseConfigError, connect
from mcp_security import (
    DEFAULT_MCP_SCOPES,
    MCP_ACTION_SCOPES,
    generate_mcp_token,
    hash_mcp_token,
    token_display_prefix,
)

MIGRATIONS = Path(__file__).resolve().parent / "migrations"
OLDEST_POSTGRES = 14
DEFAULT_MCP_BASE_URL = "http://localhost:8002"
# Docker puts this file into every container.
_CONTAINER_MARK = Path("/.dockerenv")
# Any fixed number: whoever holds this lock is changing the tables.
_MIGRATION_LOCK = 730591730
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+")
_PROVIDER_KEYS = ("OPENAI_API_KEY", "PERPLEXITY_API_KEY", "XAI_API_KEY", "GEMINI_API_KEY")
_MCP_SCOPES = tuple(sorted((*DEFAULT_MCP_SCOPES, *MCP_ACTION_SCOPES)))


class CommandError(Exception):
    """The command cannot do what was asked. The message says why."""


class Credential:
    """What differs between API keys and MCP tokens."""

    def __init__(self, noun: str, table: str, column: str, scopes: Sequence[str], read_scopes: Sequence[str]) -> None:
        self.noun, self.table, self.column = noun, table, column
        self.scopes, self.read_scopes = tuple(scopes), tuple(read_scopes)

    def new(self) -> tuple[str, str, str]:
        """A new secret, its hash and the part of it that lists show."""

        if self is API_KEY:
            secret = generate_api_key()
            return secret, hash_api_key(secret), api_key_display_prefix(secret)
        secret = generate_mcp_token()
        return secret, hash_mcp_token(secret), token_display_prefix(secret)


API_KEY = Credential("API key", "api_keys", "key", SUPPORTED_API_SCOPES, API_READ_SCOPES)
MCP_TOKEN = Credential("MCP token", "mcp_tokens", "token", _MCP_SCOPES, DEFAULT_MCP_SCOPES)


# Database ------------------------------------------------------------------------


def _rows(connection: psycopg.Connection, query: str, parameters: Sequence[Any] = ()) -> list[dict[str, Any]]:
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(query, parameters).fetchall()


def _exists(connection: psycopg.Connection, expression: str) -> bool:
    return _rows(connection, f"SELECT {expression} IS NOT NULL AS found")[0]["found"]


def _pending(connection: psycopg.Connection) -> list[Path]:
    """The migration files this database does not have yet, oldest first."""

    files = sorted(MIGRATIONS.glob("[0-9]*.sql"))
    if not files:
        raise CommandError(f"There are no migration files in {MIGRATIONS}")
    if not _exists(connection, "to_regclass('sleepwalker.schema_migrations')"):
        return files
    done = {row["name"] for row in _rows(connection, "SELECT name FROM sleepwalker.schema_migrations")}
    return [file for file in files if file.stem not in done]


def migrate(connection: psycopg.Connection) -> list[str]:
    """Bring the tables up to date and return what was applied. All of it, or nothing."""

    if connection.info.server_version < OLDEST_POSTGRES * 10000:
        raise CommandError(f"Sleepwalker needs PostgreSQL {OLDEST_POSTGRES} or newer")
    with connection.transaction():
        # Containers that start at the same time wait here for the first one, however
        # long it takes.
        connection.execute("SET LOCAL statement_timeout = 0")
        connection.execute("SET LOCAL lock_timeout = 0")
        connection.execute("SELECT pg_advisory_xact_lock(%s)", [_MIGRATION_LOCK])
        if not _exists(connection, "to_regnamespace('sleepwalker')"):
            connection.execute("CREATE SCHEMA sleepwalker")
        if not _exists(connection, "to_regclass('sleepwalker.schema_migrations')"):
            connection.execute(
                "CREATE TABLE sleepwalker.schema_migrations"
                " (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
            )
            connection.execute("ALTER TABLE sleepwalker.schema_migrations ENABLE ROW LEVEL SECURITY")
        pending = _pending(connection)
        for file in pending:
            connection.execute(file.read_text(encoding="utf-8"))
            connection.execute("INSERT INTO sleepwalker.schema_migrations (name) VALUES (%s)", [file.stem])
    return [file.stem for file in pending]


def _require_tables(connection: psycopg.Connection) -> None:
    if _pending(connection):
        raise CommandError("The database tables are missing or out of date. Run: python manage.py migrate")


def _find_account(connection: psycopg.Connection, wanted: Optional[str]) -> dict[str, Any]:
    """The account named by --account, or the only one there is."""

    accounts = _rows(connection, "SELECT id::text, email, suspended_at FROM sleepwalker.profiles ORDER BY created_at")
    if not accounts:
        raise CommandError("There is no account yet. Run: python manage.py setup")
    if wanted:
        accounts = [a for a in accounts if wanted.strip().lower() in (a["id"], a["email"])]
        if not accounts:
            raise CommandError(f"There is no account {wanted}. List them with: python manage.py accounts list")
    if len(accounts) > 1:
        raise CommandError(
            "There are several accounts. Choose one with --account and its email address or id. "
            "List them with: python manage.py accounts list"
        )
    return accounts[0]


def _create_account(connection: psycopg.Connection, email: Optional[str], credits: Optional[Decimal]) -> str:
    try:
        return _rows(connection, "SELECT sleepwalker.create_account(%s, %s)::text AS id", [email, credits])[0]["id"]
    except psycopg.errors.UniqueViolation:
        raise CommandError(f"There already is an account with the address {email}") from None


def _create_credential(
    connection: psycopg.Connection,
    kind: Credential,
    account_id: str,
    name: str,
    scopes: Iterable[str],
    expires_at: Optional[datetime] = None,
) -> str:
    """Store a new key or token and return the secret itself, which only exists now."""

    secret, digest, prefix = kind.new()
    connection.execute(
        f"INSERT INTO sleepwalker.{kind.table} (user_id, name, {kind.column}_hash, {kind.column}_prefix, scopes, expires_at)"
        " VALUES (%s, %s, %s, %s, %s, %s)",
        [account_id, name, digest, prefix, sorted(scopes), expires_at],
    )
    return secret


# Values from the command line ----------------------------------------------------


def _email(value: str) -> str:
    text = value.strip().lower()
    if not _EMAIL.fullmatch(text) or len(text) > 320:
        raise argparse.ArgumentTypeError("not an email address")
    return text


def _email_or_none(value: str) -> str:
    return "" if value.strip().lower() == "none" else _email(value)


def _credits(value: str) -> Decimal:
    try:
        amount = Decimal(value)
    except InvalidOperation:
        amount = Decimal(-1)
    # The largest amount the credit columns can hold.
    if not amount.is_finite() or not 0 <= amount <= Decimal("9999999999.99"):
        raise argparse.ArgumentTypeError("must be a number from 0 up to ten billion")
    if 0 < amount < Decimal("0.01"):
        raise argparse.ArgumentTypeError("must be at least 0.01")
    # The way PostgreSQL rounds, so that what is printed is what was added.
    return amount.quantize(Decimal("0.01"), ROUND_HALF_UP)


def _days(value: str) -> int:
    if not value.isdigit() or not 1 <= int(value) <= 3650:
        raise argparse.ArgumentTypeError("must be a number of days from 1 to 3650")
    return int(value)


def _name(value: str, longest: int = 80) -> str:
    text = " ".join(value.split())
    if not 1 <= len(text) <= longest:
        raise argparse.ArgumentTypeError(f"must be 1 to {longest} characters long")
    if not text.isprintable():
        raise argparse.ArgumentTypeError("must not contain control characters")
    return text


def _note(value: str) -> str:
    return _name(value, 500)


def _chosen_scopes(args: argparse.Namespace, kind: Credential) -> tuple[str, ...]:
    if args.read_only:
        return kind.read_scopes
    if not args.scopes:
        return kind.scopes
    chosen = {scope.strip() for scope in args.scopes.split(",") if scope.strip()}
    unknown = sorted(chosen - set(kind.scopes))
    if unknown or not chosen:
        raise CommandError(
            f"Unknown scope: {', '.join(unknown) or args.scopes}. The scopes for an {kind.noun} are: {', '.join(kind.scopes)}"
        )
    return tuple(sorted(chosen))


# Printing ------------------------------------------------------------------------


def _show(value: Any) -> str:
    if value is None or value == "":
        return "-"
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    if isinstance(value, Decimal):
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    # Names can hold anything: no control characters on the terminal.
    return "".join(character if character.isprintable() else " " for character in str(value))


def _fail(message: str) -> int:
    print(f"Error: {_show(' '.join(message.split()))}", file=sys.stderr)
    return 1


def _localhost_hint(error: str) -> str:
    """In a container, localhost is not the machine that runs Docker."""

    if not _CONTAINER_MARK.exists() or not re.search(r"localhost|127\.0\.0\.1|::1", error):
        return ""
    return " Inside a container, localhost means the container itself. With Docker Desktop, use host.docker.internal instead."


def _table(rows: Sequence[dict[str, Any]], columns: Sequence[str], empty: str) -> None:
    if not rows:
        print(empty)
        return
    lines = [[column.replace("_", " ") for column in columns]]
    lines += [[_show(row[column]) for column in columns] for row in rows]
    widths = [max(len(line[index]) for line in lines) for index in range(len(columns))]
    for line in lines:
        print("  ".join(cell.ljust(width) for cell, width in zip(line, widths)).rstrip())


def _mcp_url() -> str:
    base = (os.environ.get("MCP_PUBLIC_BASE_URL") or DEFAULT_MCP_BASE_URL).strip().rstrip("/")
    return f"{base}/mcp"


def _connect_claude(token: str) -> str:
    return (
        f"  claude mcp add --transport http sleepwalker {_mcp_url()} \\\n"
        f'    --header "Authorization: Bearer {token}"'
    )


# Commands ------------------------------------------------------------------------


def run_migrate(connection: psycopg.Connection, args: argparse.Namespace) -> None:
    applied = migrate(connection)
    print(f"Database updated: {', '.join(applied)}" if applied else "The database is up to date.")


def run_setup(connection: psycopg.Connection, args: argparse.Namespace) -> None:
    migrate(connection)
    with connection.transaction():
        # Two people running this at the same time still get one owner.
        connection.execute("LOCK TABLE sleepwalker.profiles IN SHARE ROW EXCLUSIVE MODE")
        if _rows(connection, "SELECT 1 FROM sleepwalker.profiles LIMIT 1"):
            raise CommandError(
                "Sleepwalker is already set up, so nothing was changed. For another API key or MCP token run: "
                "python manage.py keys create, or: python manage.py tokens create"
            )
        account_id = _create_account(connection, args.email, args.credits)
        api_key = _create_credential(connection, API_KEY, account_id, "First API key", API_KEY.scopes)
        token = _create_credential(connection, MCP_TOKEN, account_id, "First MCP token", MCP_TOKEN.scopes)
    print(
        "Sleepwalker is set up. Copy these two now: they are not shown again.\n"
        "\n"
        f"  MCP token  {token}\n"
        f"  API key    {api_key}\n"
        "\n"
        "Connect Claude Code (other MCP clients take the same address and header):\n"
        f"{_connect_claude(token)}\n"
        "\n"
        "Use the command line tool. It asks for the API key:\n"
        "  npx @sleepwalkerai/cli login\n"
        "\n"
        "Anyone with one of them can use your AI provider keys. To take one back:\n"
        "  python manage.py keys revoke <id>, or: python manage.py tokens revoke <id>"
    )
    if not any((os.environ.get(name) or "").strip() for name in _PROVIDER_KEYS):
        print(
            f"\nNo AI provider key is set yet. Set at least one of {', '.join(_PROVIDER_KEYS)},\n"
            "then start Sleepwalker again the way you started it."
        )


def run_status(connection: psycopg.Connection, args: argparse.Namespace) -> None:
    version = connection.info.server_version // 10000
    pending = _pending(connection)
    print(f"Database        PostgreSQL {version}, " + (f"update needed: {', '.join(p.stem for p in pending)}" if pending else "up to date"))
    present = [name for name in _PROVIDER_KEYS if (os.environ.get(name) or "").strip()]
    print(f"Provider keys   {', '.join(present) or 'none in the environment of this command'}")
    if pending:
        return
    counts = _rows(connection, """
        SELECT (SELECT count(*) FROM sleepwalker.profiles) AS accounts,
          (SELECT count(*) FROM sleepwalker.profiles WHERE suspended_at IS NOT NULL) AS suspended,
          (SELECT count(*) FROM sleepwalker.tests) AS tests,
          (SELECT count(*) FROM sleepwalker.tests WHERE schedule IS NOT NULL) AS scheduled,
          (SELECT max(claimed_at) FROM sleepwalker.scheduled_test_claims) AS last_scheduled
    """)[0]
    suspended = f", {counts['suspended']} suspended" if counts["suspended"] else ""
    print(f"Accounts        {counts['accounts']}{suspended}")
    last = f", last scheduled run {_show(counts['last_scheduled'])}" if counts["last_scheduled"] else ""
    print(f"Saved tests     {counts['tests']}, {counts['scheduled']} on a schedule{last}")
    waiting = _rows(connection, """
        SELECT count(*) AS count, min(created_at) AS oldest FROM (
          SELECT created_at FROM sleepwalker.visibility_probes WHERE status = 'queued'
          UNION ALL SELECT created_at FROM sleepwalker.content_runs WHERE status = 'queued'
          -- A queued run of a saved test is stored as running, without a start time.
          UNION ALL SELECT created_at FROM sleepwalker.runs WHERE status = 'running'
            AND ca_result #>> '{mcp,queued_at}' IS NOT NULL AND ca_result #>> '{mcp,started_at}' IS NULL
        ) AS queue
    """)[0]
    line = f"Queue           {waiting['count']} waiting"
    if waiting["oldest"]:
        minutes = int((datetime.now(timezone.utc) - waiting["oldest"]).total_seconds() // 60)
        line += f", the oldest for {minutes} minute{'' if minutes == 1 else 's'}"
        if minutes >= 10:
            line += ". Is the worker running?"
    print(line)


def run_credential_list(connection: psycopg.Connection, args: argparse.Namespace) -> None:
    kind: Credential = args.kind
    rows = _rows(connection, f"""
        SELECT c.id::text, c.name, c.{kind.column}_prefix || '...' AS starts_with, p.email AS account,
          CASE WHEN c.status <> 'active' THEN c.status WHEN c.expires_at <= now() THEN 'expired' ELSE 'active' END AS status,
          CASE WHEN c.scopes <@ %s::text[] THEN 'read only' WHEN c.scopes @> %s::text[] THEN 'everything' ELSE 'some' END AS access,
          c.last_used_at AS last_used, c.expires_at AS expires
        FROM sleepwalker.{kind.table} c JOIN sleepwalker.profiles p ON p.id = c.user_id
        ORDER BY c.created_at
    """, [list(kind.read_scopes), list(kind.scopes)])
    _table(rows, ("id", "name", "starts_with", "account", "status", "access", "last_used", "expires"), f"There is no {kind.noun} yet.")


def run_credential_create(connection: psycopg.Connection, args: argparse.Namespace) -> None:
    kind: Credential = args.kind
    account = _find_account(connection, args.account)
    scopes = _chosen_scopes(args, kind)
    expires_at = datetime.now(timezone.utc) + timedelta(days=args.expires_days) if args.expires_days else None
    secret = _create_credential(connection, kind, account["id"], args.name or f"{kind.noun} made with manage.py", scopes, expires_at)
    print(f"New {kind.noun}. Copy it now: it is not shown again.\n\n  {secret}")
    if kind is MCP_TOKEN:
        print(f"\nConnect Claude Code (other MCP clients take the same address and header):\n{_connect_claude(secret)}")


def run_credential_revoke(connection: psycopg.Connection, args: argparse.Namespace) -> None:
    kind: Credential = args.kind
    rows = _rows(connection, f"""
        UPDATE sleepwalker.{kind.table} SET status = 'revoked', revoked_at = COALESCE(revoked_at, now())
        WHERE id::text = %s RETURNING name
    """, [args.id.strip().lower()])
    if not rows:
        raise CommandError(f"There is no {kind.noun} with the id {args.id}. List them with: python manage.py {args.command} list")
    print(f"Revoked: {_show(rows[0]['name'])}. It stops working immediately.")
    if kind is MCP_TOKEN:
        # The access of an app ends with the token that approved it.
        for app in _rows(connection, """
            UPDATE sleepwalker.mcp_tokens SET status = 'revoked', revoked_at = now()
            WHERE approved_by::text = %s AND status = 'active' RETURNING name
        """, [args.id.strip().lower()]):
            print(f"Also revoked, because this token approved it: {_show(app['name'])}")


def run_credits_show(connection: psycopg.Connection, args: argparse.Namespace) -> None:
    account = _find_account(connection, args.account)
    row = _rows(connection, """
        SELECT (SELECT COALESCE(sum(remaining_credit_units), 0) FROM sleepwalker.credit_grants
                WHERE user_id = %(id)s AND (expires_at IS NULL OR expires_at > now())) AS balance,
          (sleepwalker.get_usage_credit_summary(%(id)s, now())->>'used_credit_units')::numeric AS used
    """, {"id": account["id"]})[0]  # type: ignore[arg-type]
    print(f"Balance  {_show(row['balance'])}\nUsed     {_show(row['used'])}")


def run_credits_add(connection: psycopg.Connection, args: argparse.Namespace) -> None:
    account = _find_account(connection, args.account)
    if not args.amount:
        raise CommandError("The amount must be at least 0.01")
    connection.execute("SELECT sleepwalker.grant_admin_credits(%s, %s, %s)", [account["id"], args.amount, args.note])
    print(f"Added {_show(args.amount)} credits.")
    run_credits_show(connection, args)


def run_accounts_list(connection: psycopg.Connection, args: argparse.Namespace) -> None:
    rows = _rows(connection, """
        SELECT p.id::text, p.email, p.created_at AS created,
          CASE WHEN p.suspended_at IS NULL THEN 'active' ELSE 'suspended' END AS status,
          CASE WHEN p.notify_email AND p.email IS NOT NULL THEN 'on' ELSE 'off' END AS alerts,
          (SELECT count(*) FROM sleepwalker.tests t WHERE t.user_id = p.id) AS saved_tests,
          (SELECT COALESCE(sum(g.remaining_credit_units), 0) FROM sleepwalker.credit_grants g
           WHERE g.user_id = p.id AND (g.expires_at IS NULL OR g.expires_at > now())) AS credits
        FROM sleepwalker.profiles p ORDER BY p.created_at
    """)
    _table(rows, ("id", "email", "status", "alerts", "saved_tests", "credits", "created"), "There is no account yet. Run: python manage.py setup")


def run_accounts_create(connection: psycopg.Connection, args: argparse.Namespace) -> None:
    account_id = _create_account(connection, args.email, args.credits)
    print(
        f"New account: {account_id}\n"
        f"Give it access with: python manage.py keys create --account {account_id}\n"
        f"                 or: python manage.py tokens create --account {account_id}\n"
        "All accounts share the AI provider keys of this server."
    )


def run_accounts_update(connection: psycopg.Connection, args: argparse.Namespace) -> None:
    account = _find_account(connection, args.account)
    changes: dict[str, Any] = {}
    if args.email is not None:
        changes["email"] = args.email or None
    if args.alerts is not None:
        changes["notify_email"] = args.alerts == "on"
    if args.suspend:
        changes["suspended_at"] = datetime.now(timezone.utc)
    if args.activate:
        changes["suspended_at"] = changes["suspended_reason"] = None
    if not changes:
        raise CommandError("Say what to change: --email, --alerts, --suspend or --activate")
    assignments = ", ".join(f"{column} = %s" for column in changes)
    try:
        connection.execute(f"UPDATE sleepwalker.profiles SET {assignments} WHERE id = %s", [*changes.values(), account["id"]])
    except psycopg.errors.UniqueViolation:
        raise CommandError(f"There already is an account with the address {args.email}") from None
    print("Account updated.")
    if args.suspend:
        print("Its API keys and MCP tokens stop working, and its queued and scheduled work waits.")


# Command line --------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="manage.py", description="Administer this Sleepwalker server.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    def add(group: Any, name: str, text: str, run: Any, **defaults: Any) -> argparse.ArgumentParser:
        command = group.add_parser(name, help=text, description=text)
        command.set_defaults(run=run, **defaults)
        return command

    def add_group(name: str, text: str) -> Any:
        group = commands.add_parser(name, help=text, description=text)
        return group.add_subparsers(dest="action", required=True, metavar="action")

    def add_account(command: argparse.ArgumentParser) -> None:
        command.add_argument("--account", metavar="EMAIL_OR_ID", help="needed only when there are several accounts")

    def add_new_account(command: argparse.ArgumentParser) -> None:
        command.add_argument("--email", type=_email, help="where alert emails go (optional)")
        command.add_argument(
            "--credits", type=_credits, help="how much the account can spend, in credits (default: 1,000,000)"
        )

    add(commands, "migrate", "Create or update the database tables", run_migrate, needs_tables=False)
    add_new_account(add(commands, "setup", "Create the first account, API key and MCP token", run_setup, needs_tables=False))
    add(commands, "status", "Show what is set up and what is waiting", run_status, needs_tables=False)

    for name, kind in (("keys", API_KEY), ("tokens", MCP_TOKEN)):
        group = add_group(name, f"List, create or revoke {kind.noun}s")
        add(group, "list", f"List every {kind.noun}", run_credential_list, kind=kind)
        create = add(group, "create", f"Create an {kind.noun}", run_credential_create, kind=kind)
        create.add_argument("--name", type=_name, help="what it is for")
        access = create.add_mutually_exclusive_group()
        access.add_argument("--read-only", action="store_true", help="it can read results but not start or change anything")
        access.add_argument("--scopes", help=f"comma-separated list, from: {', '.join(kind.scopes)}")
        create.add_argument("--expires-days", type=_days, metavar="DAYS", help="stop working after this many days")
        add_account(create)
        revoke = add(group, "revoke", f"Turn an {kind.noun} off for good", run_credential_revoke, kind=kind)
        revoke.add_argument("id", help="the id from the list")

    group = add_group("credits", "Show or add credits, the spending limit of an account")
    add_account(add(group, "show", "Show the balance", run_credits_show))
    top_up = add(group, "add", "Add credits", run_credits_add)
    top_up.add_argument("amount", type=_credits)
    top_up.add_argument("--note", type=_note, help="a note for the ledger")
    add_account(top_up)

    group = add_group("accounts", "List, create or change accounts")
    add(group, "list", "List every account", run_accounts_list)
    add_new_account(add(group, "create", "Create another account", run_accounts_create))
    update = add(group, "update", "Change an account", run_accounts_update)
    update.add_argument("--email", type=_email_or_none, help='a new address, or "none" to remove it')
    update.add_argument("--alerts", choices=("on", "off"), help="alert emails for this account")
    state = update.add_mutually_exclusive_group()
    state.add_argument("--suspend", action="store_true", help="stop its keys, tokens and scheduled tests")
    state.add_argument("--activate", action="store_true", help="undo --suspend")
    add_account(update)
    return parser


def main(arguments: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(arguments)
    try:
        with connect() as connection:
            if getattr(args, "needs_tables", True):
                _require_tables(connection)
            args.run(connection, args)
    except (CommandError, DatabaseConfigError) as exc:
        return _fail(str(exc))
    except psycopg.OperationalError as exc:
        return _fail(f"the database is not available. {exc}{_localhost_hint(str(exc))}")
    except psycopg.errors.InsufficientPrivilege as exc:
        return _fail(f"the database role in DATABASE_URL is not allowed to do this. {exc}")
    except psycopg.Error as exc:
        # Only the first line: the details can repeat a whole row.
        return _fail(f"the database refused this. {exc.diag.message_primary or exc}")
    return 0


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().with_name(".env"), override=False)
    sys.exit(main())
