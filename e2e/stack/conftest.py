"""Fixtures for the full app tests.

The stack's addresses and secrets come from the environment, or from the
compose settings file named by SLEEPWALKER_E2E_STACK_ENV_FILE (see
e2e_support/settings.py). Defaults are the README's local addresses.

One throwaway account is created per session and deleted at the end. Its API
key and MCP token are revoked before the account is deleted.
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

from e2e_support import redaction
from e2e_support.prereq import skip_or_fail
from e2e_support.settings import (
    PLATFORM_COST_ORDER,
    E2ESettings,
    SettingsError,
    StackSettings,
    load_stack_settings,
)
from e2e_support.stack import (
    ACTION_SCOPES,
    API_KEYS_PATH,
    MCP_TOKENS_PATH,
    READ_SCOPES,
    Account,
    Credential,
    Http,
    bearer,
    create_credential,
    reachable,
    revoke_credential,
    supabase_headers,
)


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
def supabase(stack: StackSettings, e2e_settings: E2ESettings) -> Iterator[Http]:
    if not stack.anon_key:
        skip_or_fail(
            e2e_settings,
            "needs the Supabase anon key: set SLEEPWALKER_E2E_SUPABASE_ANON_KEY or SLEEPWALKER_E2E_STACK_ENV_FILE",
        )
    ok, reason = reachable(f"{stack.supabase_url}/auth/v1/health", headers=supabase_headers(stack.anon_key))
    if not ok:
        skip_or_fail(e2e_settings, f"Supabase Auth does not answer at {stack.supabase_url}/auth/v1/health ({reason})")
    client = Http(stack.supabase_url, timeout=60)
    yield client
    client.close()


@pytest.fixture(scope="session")
def stack_state() -> dict[str, Any]:
    """Run and test ids that later tests reuse, for example to cross-check MCP and the API."""

    return {}


def _create_with_admin_api(supabase: Http, stack: StackSettings, email: str, password: str) -> tuple[str | None, str]:
    """POST /auth/v1/admin/users with email_confirm, as a service role caller."""

    response = supabase.request(
        "POST",
        "/auth/v1/admin/users",
        headers=supabase_headers(stack.service_role_key),
        json={"email": email, "password": password, "email_confirm": True},
        expect=(200, 201, 400, 401, 403, 422),
    )
    if response.status_code in (200, 201):
        return str(response.json()["id"]), ""
    return None, f"HTTP {response.status_code}: {redaction.mask(response.text)[:300]}"


def _create_with_signup(supabase: Http, stack: StackSettings, email: str, password: str) -> str | None:
    """POST /auth/v1/signup with the anon key. Returns the user id when the account is usable now."""

    data = supabase.json(
        "POST",
        "/auth/v1/signup",
        headers=supabase_headers(stack.anon_key),
        json={"email": email, "password": password},
    )
    redaction.register_all([data.get("access_token"), data.get("refresh_token")])
    user = data.get("user") or data
    if not data.get("access_token"):
        return None
    return str(user["id"])


@pytest.fixture(scope="session")
def account(stack: StackSettings, supabase: Http, e2e_settings: E2ESettings) -> Iterator[Account]:
    """A throwaway account: created confirmed through the Auth admin API, or by sign-up."""

    email = f"sleepwalker-e2e-{uuid.uuid4().hex[:16]}@example.com"
    password = secrets.token_urlsafe(24)
    redaction.register(password)

    user_id: str | None = None
    created_with = "admin"
    admin_problem = "no service role key is set"
    if stack.service_role_key:
        user_id, admin_problem = _create_with_admin_api(supabase, stack, email, password)
    if user_id is None:
        created_with = "signup"
        print(f"Creating the test account by sign-up instead of the Auth admin API ({admin_problem}).")
        user_id = _create_with_signup(supabase, stack, email, password)
        if user_id is None:
            skip_or_fail(
                e2e_settings,
                "could not create a usable test account: the Auth admin API was not available "
                f"({admin_problem}) and sign-up needs email confirmation",
            )

    session = supabase.json(
        "POST",
        "/auth/v1/token",
        params={"grant_type": "password"},
        headers=supabase_headers(stack.anon_key),
        json={"email": email, "password": password},
    )
    redaction.register_all([session.get("access_token"), session.get("refresh_token")])
    assert session.get("access_token"), "sign-in returned no access token"
    assert str(session["user"]["id"]) == user_id, "sign-in returned another user"

    yield Account(
        user_id=user_id,
        email=email,
        password=password,
        access_token=session["access_token"],
        created_with=created_with,
    )

    if stack.service_role_key:
        # Deleting the auth user removes the profile, its keys, tokens, tests and runs.
        supabase.request(
            "DELETE",
            f"/auth/v1/admin/users/{user_id}",
            headers=supabase_headers(stack.service_role_key),
            expect=(200, 204),
        )
    else:
        print("The test account was left in place: deleting it needs the service role key.")


@pytest.fixture(scope="session")
def api_key(engine: Http, account: Account) -> Iterator[Credential]:
    key = create_credential(engine, account, API_KEYS_PATH, "e2e api key", READ_SCOPES + ACTION_SCOPES)
    yield key
    if key.id:
        revoke_credential(engine, account, API_KEYS_PATH, key.id)


@pytest.fixture(scope="session")
def mcp_token(engine: Http, account: Account) -> Iterator[Credential]:
    token = create_credential(engine, account, MCP_TOKENS_PATH, "e2e mcp token", READ_SCOPES + ACTION_SCOPES)
    yield token
    if token.id:
        revoke_credential(engine, account, MCP_TOKENS_PATH, token.id)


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
