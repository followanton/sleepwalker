"""Fixtures for the full app tests.

The stack's addresses, the scheduler secret and the admin command come from the
environment, or from the compose settings file named by
SLEEPWALKER_E2E_STACK_ENV_FILE (see e2e_support/settings.py). The defaults fit
the README quickstart.

One throwaway account is created per session with the admin command. At the end
its API key and MCP token are revoked and the account is suspended.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest

from e2e_support.prereq import skip_or_fail
from e2e_support.settings import (
    PLATFORM_COST_ORDER,
    E2ESettings,
    SettingsError,
    StackSettings,
    load_stack_settings,
)
from e2e_support.stack import Account, Admin, Credential, Http, bearer, reachable

ACCOUNT_CREDITS = "500"


@pytest.fixture(scope="session")
def stack(e2e_settings: E2ESettings) -> StackSettings:
    try:
        settings = load_stack_settings()
    except SettingsError as exc:
        pytest.fail(f"Full app settings: {exc}", pytrace=False)
    ok, reason = reachable(f"{settings.engine_url}/health")
    if not ok:
        skip_or_fail(
            e2e_settings,
            f"no Sleepwalker engine answers at {settings.engine_url}/health ({reason}). Start the full app "
            "(README quickstart) or set SLEEPWALKER_E2E_ENGINE_URL",
        )
    return settings


@pytest.fixture(scope="session")
def engine(stack: StackSettings) -> Iterator[Http]:
    client = Http(stack.engine_url, timeout=120)
    yield client
    client.close()


@pytest.fixture(scope="session")
def mcp_base(stack: StackSettings, e2e_settings: E2ESettings) -> str:
    """The address of the MCP server without /mcp, once it answers."""

    base = stack.mcp_url.removesuffix("/mcp")
    ok, reason = reachable(f"{base}/health")
    if not ok:
        skip_or_fail(e2e_settings, f"the MCP server does not answer at {base}/health ({reason})")
    return base


@pytest.fixture(scope="session")
def admin(stack: StackSettings, e2e_settings: E2ESettings) -> Admin:
    """manage.py on the server of this stack."""

    command = Admin(stack.manage)
    ok, reason = command.available()
    if not ok:
        skip_or_fail(e2e_settings, f"the admin command does not work ({reason}). Set SLEEPWALKER_E2E_MANAGE")
    return command


@pytest.fixture(scope="session")
def stack_state() -> dict[str, Any]:
    """Run and test ids that later tests reuse, for example to cross-check MCP and the API."""

    return {}


@pytest.fixture(scope="session")
def account(admin: Admin) -> Iterator[Account]:
    """A throwaway account with a small credit balance."""

    email = f"sleepwalker-e2e-{uuid.uuid4().hex[:16]}@example.com"
    user_id = admin.create_account(email, ACCOUNT_CREDITS)
    yield Account(user_id=user_id, email=email, credits=Decimal(ACCOUNT_CREDITS))
    # Its data stays in the database of this throwaway stack, but nothing can use it.
    admin.run("accounts", "update", "--account", user_id, "--suspend")


@pytest.fixture(scope="session")
def api_key(admin: Admin, account: Account) -> Iterator[Credential]:
    key = admin.create_credential("keys", account.user_id, f"e2e key {uuid.uuid4().hex[:8]}")
    yield key
    admin.run("keys", "revoke", key.id)


@pytest.fixture(scope="session")
def mcp_token(admin: Admin, account: Account) -> Iterator[Credential]:
    token = admin.create_credential("tokens", account.user_id, f"e2e token {uuid.uuid4().hex[:8]}")
    yield token
    admin.run("tokens", "revoke", token.id)


@pytest.fixture(scope="session")
def stack_models(engine: Http, api_key: Credential) -> dict[str, Any]:
    """GET /v1/visibility/models: the platforms this engine has a key for, with prices."""

    return engine.json("GET", "/v1/visibility/models", headers=bearer(api_key.secret))


@pytest.fixture(scope="session")
def stack_platforms(stack_models: dict[str, Any], e2e_settings: E2ESettings) -> list[str]:
    """Platforms for full app runs: the engine's configured ones, narrowed by SLEEPWALKER_E2E_PLATFORMS."""

    configured = set(stack_models.get("platforms") or {})
    platforms = [
        platform
        for platform in PLATFORM_COST_ORDER
        if platform in configured and (not e2e_settings.platforms_explicit or platform in e2e_settings.platforms)
    ]
    if not platforms:
        skip_or_fail(
            e2e_settings,
            "the engine has no provider key for the selected platforms; add keys to deploy/compose/.env "
            "or change SLEEPWALKER_E2E_PLATFORMS",
        )
    return platforms


@pytest.fixture(scope="session")
def openai_key(stack_models: dict[str, Any], e2e_settings: E2ESettings) -> None:
    """Prompt suggestions and content scores come from OpenAI."""

    if "openai" not in (stack_models.get("platforms") or {}):
        skip_or_fail(e2e_settings, "the engine has no OPENAI_API_KEY; prompt suggestions and content scores need it")
