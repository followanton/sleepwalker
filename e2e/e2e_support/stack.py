"""Helpers for the full app tests: the admin command, the HTTP API and the MCP server.

Accounts, API keys and MCP tokens come from manage.py on the server, the way the
owner of an instance makes them. Everything else goes through the engine API
(apps/engine/engine_service.py) with "Authorization: Bearer <API key>" and through
the MCP server with an MCP token.

Failures raise AssertionError with masked text, so output that contains a key or
token never reaches the report unmasked.
"""

from __future__ import annotations

import re
import subprocess
import time
from collections.abc import AsyncIterator, Callable, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from e2e_support import redaction
from e2e_support.checks import credit_amount
from e2e_support.settings import REPO_ROOT


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _describe(response: httpx.Response) -> str:
    try:
        body = response.text
    except Exception:  # pragma: no cover - a body that cannot be decoded
        body = "<unreadable body>"
    return redaction.mask(body)[:1200]


class Http:
    """A small JSON client for one base URL."""

    def __init__(self, base_url: str, *, timeout: float = 60.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout, follow_redirects=False)

    def close(self) -> None:
        self._client.close()

    def request(
        self,
        method: str,
        path: str,
        *,
        headers: Mapping[str, str] | None = None,
        json: Any = None,
        params: Mapping[str, Any] | None = None,
        expect: Iterable[int] = (200,),
        timeout: float | None = None,
    ) -> httpx.Response:
        try:
            response = self._client.request(
                method,
                path,
                headers=dict(headers or {}),
                json=json,
                params={key: value for key, value in (params or {}).items() if value is not None},
                timeout=timeout if timeout is not None else httpx.USE_CLIENT_DEFAULT,
            )
        except httpx.HTTPError as exc:
            raise AssertionError(f"{method} {self.base_url}{path} failed: {redaction.mask(exc)}") from None
        allowed = tuple(expect)
        if response.status_code not in allowed:
            raise AssertionError(
                f"{method} {self.base_url}{path} returned {response.status_code}, expected "
                f"{' or '.join(map(str, allowed))}: {_describe(response)}"
            )
        return response

    def json(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self.request(method, path, **kwargs)
        try:
            return response.json()
        except ValueError:
            raise AssertionError(f"{method} {path} did not return JSON: {_describe(response)}") from None


def reachable(url: str, *, timeout: float = 5.0, headers: Mapping[str, str] | None = None) -> tuple[bool, str]:
    """Whether a GET on url answers 2xx, with a short reason when it does not."""

    try:
        response = httpx.get(url, timeout=timeout, headers=dict(headers or {}), follow_redirects=False)
    except httpx.HTTPError as exc:
        return False, type(exc).__name__
    if 200 <= response.status_code < 300:
        return True, ""
    return False, f"HTTP {response.status_code}"


def wait_until(check: Callable[[], Any], *, timeout: float, interval: float, what: str) -> Any:
    """Call check until it returns something truthy, or fail after timeout."""

    deadline = time.monotonic() + timeout
    last: Any = None
    while True:
        last = check()
        if last:
            return last
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out after {timeout:.0f}s waiting for {what}")
        time.sleep(interval)


def poll_run(
    engine: Http,
    path: str,
    *,
    headers: Mapping[str, str],
    terminal: Iterable[str],
    timeout: float,
    interval: float = 5.0,
    params: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Poll a run status endpoint until the run reaches a terminal status."""

    terminal_set = frozenset(terminal)
    deadline = time.monotonic() + timeout
    seen: list[str] = []
    while True:
        data = engine.json("GET", path, headers=headers, params=params)
        status = str(data.get("status") or "")
        if not seen or seen[-1] != status:
            seen.append(status)
        if status in terminal_set:
            return data
        if time.monotonic() > deadline:
            raise AssertionError(f"{path} did not finish within {timeout:.0f}s (statuses seen: {', '.join(seen)})")
        time.sleep(interval)


# The admin command --------------------------------------------------------------

READ_SCOPES = ("runs:read", "tests:read")
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
SECRET = re.compile(r"\bsw_(?:api|mcp)_live_[A-Za-z0-9_-]{20,}")


class Admin:
    """Runs manage.py on the server. Keys and tokens it prints are masked from then on."""

    def __init__(self, command: Sequence[str]) -> None:
        self.command = list(command)

    def _run(self, arguments: Sequence[str]) -> subprocess.CompletedProcess[str]:
        done = subprocess.run(
            [*self.command, *arguments], capture_output=True, text=True, timeout=180, cwd=str(REPO_ROOT), check=False
        )
        redaction.register_all(SECRET.findall(done.stdout))
        return done

    def available(self) -> tuple[bool, str]:
        try:
            done = self._run(["status"])
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, type(exc).__name__
        return done.returncode == 0, redaction.mask(done.stderr or done.stdout)[-300:].strip()

    def run(self, *arguments: str, expect: int = 0) -> str:
        """What the command printed. Fails when it ends with another exit code."""

        done = self._run(arguments)
        output = done.stdout + done.stderr
        if done.returncode != expect:
            raise AssertionError(
                f"manage.py {' '.join(arguments)} exited with {done.returncode}, expected {expect}: "
                f"{redaction.mask(output)[-1200:]}"
            )
        return output

    def create_account(self, email: str, credits: str) -> str:
        return UUID.search(self.run("accounts", "create", "--email", email, "--credits", credits))[0]

    def create_credential(self, kind: str, account: str, name: str, *options: str) -> Credential:
        """A new API key (kind "keys") or MCP token (kind "tokens")."""

        secret = SECRET.search(self.run(kind, "create", "--account", account, "--name", name, *options))[0]
        return Credential(id=UUID.search(self.row(kind, name))[0], name=name, secret=secret)

    def row(self, kind: str, name: str) -> str:
        """The line of one key or token in the list."""

        rows = [line for line in self.run(kind, "list").splitlines() if f" {name} " in line]
        if len(rows) != 1:
            raise AssertionError(f"manage.py {kind} list has {len(rows)} lines for {name}")
        return rows[0]


@dataclass(frozen=True)
class Credential:
    id: str
    name: str
    secret: str


@dataclass(frozen=True)
class Account:
    user_id: str
    email: str
    credits: Decimal


# The MCP server -----------------------------------------------------------------


@asynccontextmanager
async def mcp_session(mcp_url: str, token: str) -> AsyncIterator[ClientSession]:
    """A session of the official MCP client over HTTP, with a bearer token."""

    timeout = httpx.Timeout(60, read=300)
    async with httpx.AsyncClient(headers=bearer(token), timeout=timeout, follow_redirects=True) as http:
        async with streamable_http_client(mcp_url, http_client=http) as (read, write, _session_id):
            async with ClientSession(read, write) as session:
                yield session


def available_credits(engine: Http, token: str) -> Decimal:
    """credits.available_credit_units from GET /v1/usage (_get_usage_summary_for_user)."""

    usage = engine.json("GET", "/v1/usage", headers=bearer(token), params={"recent_limit": 1})
    return credit_amount(usage["credits"]["available_credit_units"], "available_credit_units")
