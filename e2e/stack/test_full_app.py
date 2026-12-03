"""The full app end to end: engine, worker, scheduler, console, MCP server, Supabase and the CLI.

The tests run in this file's order against a running stack (README quickstart)
and share one throwaway account. Endpoint, payload and field names come from
apps/engine/engine_service.py and apps/engine/mcp_server_cloud.py; comments
name the function that serves each one where it is not obvious.

Provider calls: one prompt suggestion, one probe per selected platform for
the API run, one Content Intelligence run at the score depth (two calls), and
one probe each for the saved test, the MCP run and the CLI run.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import uuid
from decimal import Decimal
from typing import Any

import anyio
import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from e2e_support import redaction
from e2e_support.checks import (
    assert_keys,
    assert_uuid,
    check_visibility_result,
    check_visibility_summary,
    credit_amount,
    probe_problems,
    result_problems,
)
from e2e_support.local_mcp import ALL_TOOLS, VISIBILITY_TERMINAL, single_exception
from e2e_support.prereq import skip_or_fail
from e2e_support.settings import CLI_ENTRY
from e2e_support.stack import (
    ACTION_SCOPES,
    API_KEYS_PATH,
    MCP_TOKENS_PATH,
    READ_SCOPES,
    available_credits,
    bearer,
    create_credential,
    poll_run,
    reachable,
    revoke_credential,
    supabase_headers,
    wait_until,
)

pytestmark = pytest.mark.stack

CONTENT_TERMINAL = {"completed", "failed", "cancelled"}


def _mcp_base(mcp_url: str) -> str:
    return mcp_url[: -len("/mcp")] if mcp_url.endswith("/mcp") else mcp_url


def _decimal_sum(values) -> Decimal:
    return sum((Decimal(str(value)) for value in values), Decimal("0"))


def _default_price(models: dict[str, Any], platform: str) -> Decimal:
    """credits_per_probe of the platform's default model (sleepwalker/ac_models.py catalog)."""

    for option in models["platforms"][platform]:
        if option.get("default") is True:
            return credit_amount(option["credits_per_probe"], f"{platform} credits_per_probe")
    raise AssertionError(f"{platform} has no default model in /v1/visibility/models")


def _check_secret_equal(actual: Any, expected: str, what: str) -> None:
    """Compare a secret without letting pytest print either value."""

    if actual != expected:
        pytest.fail(f"{what} does not match the expected value", pytrace=False)


# Health -------------------------------------------------------------------------


def test_engine_is_healthy(stack, engine):
    # engine_service.py: health() at GET /health.
    data = engine.json("GET", "/health")
    assert data["status"] == "healthy" and data["service"] == "sleepwalker-engine"


@pytest.mark.anyio
async def test_mcp_server_is_healthy_and_lists_19_tools(stack, e2e_settings):
    base = _mcp_base(stack.mcp_url)
    ok, reason = reachable(f"{base}/health")
    if not ok:
        skip_or_fail(e2e_settings, f"the MCP server does not answer at {base}/health ({reason}); start it with --profile mcp")
    async with httpx.AsyncClient(timeout=30) as client:
        health = (await client.get(f"{base}/health")).json()
        # mcp_server_cloud.py: root() lists the tools without a token.
        root = (await client.get(f"{base}/", headers={"Accept": "application/json"})).json()
        unauthenticated = await client.post(
            stack.mcp_url,
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Accept": "application/json, text/event-stream"},
        )
    assert health == {"status": "healthy", "transport": "streamable_http"}
    assert root["service"] == "Sleepwalker MCP" and root["status"] == "operational"
    assert root["write_tools_enabled"] is True
    assert len(root["tools"]) == 19 and set(root["tools"]) == ALL_TOOLS
    # McpBearerAuthMiddleware: /mcp needs a bearer token.
    assert unauthenticated.status_code == 401
    assert "www-authenticate" in unauthenticated.headers


def test_console_is_healthy_and_serves_its_runtime_config(stack, e2e_settings):
    ok, reason = reachable(f"{stack.console_url}/healthz")
    if not ok:
        skip_or_fail(e2e_settings, f"the console does not answer at {stack.console_url}/healthz ({reason})")
    with httpx.Client(base_url=stack.console_url, timeout=30) as client:
        health = client.get("/healthz")
        config_js = client.get("/config.js")
        index = client.get("/")
    assert health.status_code == 200 and health.text.strip() == "ok"
    assert config_js.status_code == 200
    assert config_js.headers.get("cache-control") == "no-store"

    # apps/console/docker/entrypoint.sh writes: window.__SLEEPWALKER_CONFIG__ = {...};
    match = re.fullmatch(r"\s*window\.__SLEEPWALKER_CONFIG__ = (\{.*\});\s*", config_js.text, re.DOTALL)
    assert match, f"unexpected config.js: {redaction.mask(config_js.text)[:300]}"
    config = json.loads(match.group(1))
    assert_keys(config, ("supabaseUrl", "supabaseAnonKey", "engineApiUrl"), "config.js")
    expected = stack.expected_console
    assert config["supabaseUrl"] == expected.get("VITE_SUPABASE_URL", stack.supabase_url)
    assert config["engineApiUrl"].rstrip("/") == expected.get("VITE_ENGINE_API_URL", stack.engine_url).rstrip("/")
    _check_secret_equal(
        config["supabaseAnonKey"], expected.get("VITE_SUPABASE_ANON_KEY", stack.anon_key), "config.js supabaseAnonKey"
    )
    if "VITE_MCP_SERVER_URL" in expected:
        assert config.get("mcpServerUrl") == expected["VITE_MCP_SERVER_URL"]

    # Only public values reach the browser.
    for name, value in (
        ("the service role key", stack.service_role_key),
        ("the scheduler secret", stack.scheduler_secret),
        *((f"provider key {key}", secret) for key, secret in e2e_settings.keys.items()),
    ):
        if value and value in config_js.text:
            pytest.fail(f"config.js contains {name}", pytrace=False)

    # The entrypoint puts the engine and Supabase origins into the content
    # security policy of index.html, so the browser may reach them.
    assert index.status_code == 200
    connect_src = re.search(r"connect-src ([^;\"]+)", index.text)
    assert connect_src, "index.html has no connect-src policy"
    assert "__SLEEPWALKER_CONNECT_SRC__" not in connect_src.group(1)
    origins = connect_src.group(1).split()
    for url in (config["supabaseUrl"], config["engineApiUrl"]):
        origin = "/".join(url.split("/")[:3])
        assert origin in origins, f"{origin} is not in connect-src {origins}"


# Account, API key and MCP token ---------------------------------------------------


def test_new_account_gets_a_profile_and_the_signup_credit_grant(stack, engine, supabase, account):
    # Row level security lets a signed-in user read only their own profile, and
    # column grants keep the suspension fields private (the console names its
    # columns, see DB_PROFILE_COLUMNS in apps/console/src/lib/supabase.ts).
    user_headers = supabase_headers(stack.anon_key, account.access_token)
    profiles = supabase.json(
        "GET",
        "/rest/v1/profiles",
        params={"select": "id,email,notify_email,onboarding_version", "id": f"eq.{account.user_id}"},
        headers=user_headers,
    )
    assert len(profiles) == 1, profiles
    assert profiles[0]["id"] == account.user_id
    assert profiles[0]["email"] == account.email and profiles[0]["notify_email"] is True
    for select in ("*", "id,suspended_at", "suspended_reason"):
        refused = supabase.request(
            "GET",
            "/rest/v1/profiles",
            params={"select": select, "id": f"eq.{account.user_id}"},
            headers=user_headers,
            expect=(401, 403),
        )
        assert "permission denied" in refused.text, refused.text[:300]

    # The grant comes from instance_settings.signup_credit_grant (handle_new_user ->
    # grant_signup_credit_balance in the schema). Only the service role can read it.
    grant = Decimal("1000000")
    if stack.service_role_key:
        rows = supabase.json(
            "GET",
            "/rest/v1/instance_settings",
            params={"select": "signup_credit_grant"},
            headers=supabase_headers(stack.service_role_key),
        )
        grant = credit_amount(rows[0]["signup_credit_grant"], "signup_credit_grant")
    if grant <= 0:
        pytest.skip("this instance gives new accounts no credits (signup_credit_grant is 0)")

    # _get_usage_summary_for_user: a signed-in user's token works like an API key here.
    usage = engine.json("GET", "/v1/usage", headers=bearer(account.access_token), params={"recent_limit": 20})
    credits = usage["credits"]
    assert credit_amount(credits["available_credit_units"], "available") == grant
    assert credit_amount(credits["used_credit_units"], "used") == 0
    signup_grants = [row for row in credits["active_grants"] if row["source"] == "signup"]
    assert len(signup_grants) == 1, credits["active_grants"]
    assert credit_amount(signup_grants[0]["credit_units"], "grant") == grant
    ledger = [row for row in usage["recent_credit_ledger"] if row["action_name"] == "billing.credits.signup_grant"]
    assert len(ledger) == 1, usage["recent_credit_ledger"]
    assert ledger[0]["entry_type"] == "grant" and ledger[0]["status"] == "posted"


def test_console_endpoints_create_an_api_key_and_an_mcp_token(stack, engine, account, api_key, mcp_token):
    # create_api_key / create_mcp_token return the raw value once, plus the stored record.
    if not api_key.secret.startswith("sw_api_live_"):
        pytest.fail("the new API key does not start with sw_api_live_", pytrace=False)
    if not mcp_token.secret.startswith("sw_mcp_live_"):
        pytest.fail("the new MCP token does not start with sw_mcp_live_", pytrace=False)
    assert_uuid(api_key.id, "API key id")
    assert_uuid(mcp_token.id, "MCP token id")
    assert api_key.record["status"] == "active" and mcp_token.record["status"] == "active"
    assert sorted(api_key.record["scopes"]) == sorted(READ_SCOPES + ACTION_SCOPES)
    assert sorted(mcp_token.record["scopes"]) == sorted(READ_SCOPES + ACTION_SCOPES)
    # Only a display prefix is stored and listed, never the whole value.
    _check_secret_equal(api_key.record["key_prefix"], api_key.secret[:20], "API key display prefix")
    _check_secret_equal(mcp_token.record["token_prefix"], mcp_token.secret[:20], "MCP token display prefix")
    assert "key_hash" not in api_key.record and "token_hash" not in mcp_token.record

    keys = engine.json("GET", "/v1/api/keys", headers=bearer(account.access_token))["keys"]
    tokens = engine.json("GET", "/v1/mcp/tokens", headers=bearer(account.access_token))["tokens"]
    assert api_key.id in [row["id"] for row in keys]
    assert mcp_token.id in [row["id"] for row in tokens]
    listed = json.dumps(keys) + json.dumps(tokens)
    if api_key.secret in listed or mcp_token.secret in listed:
        pytest.fail("a list endpoint returned a whole API key or MCP token", pytrace=False)

    # The key authenticates on its own; a signed-in session is no longer needed.
    usage = engine.json("GET", "/v1/usage", headers=bearer(api_key.secret))
    assert usage["profile"]["user_id"] == account.user_id


# API with the API key -------------------------------------------------------------


def _assert_settled(billing: dict[str, Any], credits: str, what: str) -> None:
    """Credit enforcement is on by default: the action reserved its price and settled it."""

    assert billing["credits_enforced"] is True, f"{what}: {billing}"
    assert billing["status"] == "settled", f"{what}: {billing}"
    assert credit_amount(billing["settled_credits"], f"{what} settled") == Decimal(credits)
    assert credit_amount(billing["released_credits"], f"{what} released") == 0


@pytest.mark.providers
def test_api_serializes_a_page_and_suggests_prompts(stack, engine, api_key, e2e_settings):
    s = e2e_settings
    headers = bearer(api_key.secret)
    before = available_credits(engine, api_key.secret)
    serialization = engine.json(
        "POST", "/v1/pages/content/serialize", headers=headers, json={"url": s.page_url, "max_chars": 1500}
    )["serialization"]
    assert not serialization.get("blocked") and not serialization.get("serialization_issue"), serialization
    assert serialization["content_view"].strip() and len(serialization["content_view"]) <= 1500
    assert serialization["http_status"] == 200
    _assert_settled(serialization["billing"], "1.00", "serialization")

    refused = engine.request(
        "POST", "/v1/pages/content/serialize", headers=headers, json={"url": "http://127.0.0.1/"}, expect=(400,)
    )
    assert "Unsafe or unsupported URL" in refused.text

    suggestion = engine.json(
        "POST",
        "/v1/visibility/prompts/suggest",
        headers=headers,
        json={"url": s.page_url, "brand_name": s.brand, "language": "en", "country": "US"},
        timeout=240,
    )["prompt_suggestion"]
    assert not suggestion.get("blocked") and not suggestion.get("prompt_generation_issue"), suggestion
    assert 1 <= len(suggestion["prompts"]) <= 5 and suggestion["prompt_count"] == len(suggestion["prompts"])
    assert all(isinstance(prompt, str) and prompt.strip() for prompt in suggestion["prompts"])
    _assert_settled(suggestion["billing"], "1.00", "prompt suggestion")
    # Two settled credits; the refused private address cost nothing.
    wait_until(
        lambda: available_credits(engine, api_key.secret) == before - 2,
        timeout=30, interval=3, what="the balance to drop by the two settled credits",
    )


@pytest.mark.providers
def test_api_visibility_run_completes_and_spends_what_it_reports(
    stack, engine, api_key, account, stack_models, stack_platforms, stack_state, e2e_settings
):
    s = e2e_settings
    headers = bearer(api_key.secret)
    count = len(stack_platforms)
    expected_price = _decimal_sum(_default_price(stack_models, platform) for platform in stack_platforms)

    before = available_credits(engine, api_key.secret)
    # create_visibility_run -> _create_visibility_run_for_user: reserves each probe's price.
    created = engine.json(
        "POST",
        "/v1/visibility/runs",
        headers=headers,
        json={
            "url": s.page_url,
            "target_entity": s.brand,
            "prompts": [s.prompt],
            "platforms": stack_platforms,
            "competitors": [s.competitor],
            "idempotency_key": f"e2e-{uuid.uuid4()}",
        },
    )
    run_id = assert_uuid(created["run_id"], "run_id")
    stack_state["api_run_id"] = run_id
    assert created["status"] == "queued", created
    assert created["probe_count"] == created["queued_probe_count"] == count
    assert created["skipped_probe_count"] == 0 and created["skipped_reason"] is None
    assert credit_amount(created["estimated_credits"], "estimated") == expected_price
    assert credit_amount(created["reserved_credits"], "reserved") == expected_price
    assert available_credits(engine, api_key.secret) == before - expected_price, "the reservation is not held"

    # The worker picks the probes up (VISIBILITY_WORKER_INTERVAL_SECONDS, 30 by default).
    final = poll_run(
        engine, f"/v1/visibility/runs/{run_id}", headers=headers, terminal=VISIBILITY_TERMINAL,
        timeout=s.run_timeout, params={"include_probes": "true"},
    )
    assert final["status"] == "completed", f"run ended {final['status']}: {probe_problems(final['probes'])}"
    assert final["source"] == "api"
    assert final["succeeded_probe_count"] == count and final["errored_probe_count"] == 0

    full = engine.json(
        "GET", f"/v1/visibility/runs/{run_id}", headers=headers, params={"include_results": "true"}
    )
    results = full["ca_result"]["results"]
    assert len(results) == count, result_problems(results)
    for item in results:
        check_visibility_result(item, prompt=s.prompt, platforms=stack_platforms)
    check_visibility_summary(full["ca_result"]["summary"], attempted=count, what="run summary")
    assert set(full["ca_result"]["platform_results"]) == set(stack_platforms)

    # Every probe succeeded, so the run settles its whole reservation and the
    # balance drops by exactly the settled amount.
    settled = credit_amount(full["settled_credits"], "settled")
    assert settled == expected_price, f"settled {settled}, expected {expected_price}"
    wait_until(
        lambda: available_credits(engine, api_key.secret) == before - settled,
        timeout=30, interval=3, what="the balance to settle",
    )

    listed = engine.json("GET", "/v1/visibility/runs", headers=headers, params={"limit": 20})
    assert run_id in [item["run_id"] for item in listed["runs"]]


@pytest.mark.providers
def test_api_content_run_and_the_activity_list(stack, engine, api_key, stack_state, e2e_settings):
    s = e2e_settings
    headers = bearer(api_key.secret)
    # create_content_intelligence_run -> _create_standalone_content_run_for_user.
    created = engine.json(
        "POST", "/v1/content-intelligence/runs", headers=headers, json={"url": s.page_url, "analysis_depth": "score"}
    )
    run_id = assert_uuid(created["run_id"], "run_id")
    stack_state["api_content_run_id"] = run_id
    assert created["status"] == "queued" and created["analysis_depth"] == "score"
    estimated = credit_amount(created["estimated_credits"], "estimated")

    final = poll_run(
        engine, f"/v1/content-intelligence/runs/{run_id}", headers=headers, terminal=CONTENT_TERMINAL,
        timeout=s.run_timeout,
    )
    assert final["status"] == "completed", f"content run ended {final['status']}: {final.get('explanation')}"
    assert isinstance(final["overall_score"], int) and final["overall_band"]
    # get_content_intelligence_run_status takes include_result (singular).
    full = engine.json(
        "GET", f"/v1/content-intelligence/runs/{run_id}", headers=headers, params={"include_result": "true"}
    )
    scores = full["ca_result"]["scores"]
    assert scores["overall_score"] == final["overall_score"]
    assert full["ca_result"]["analysis_depth"] == "score"
    # The run reserved its price when it was created and settles it on completion.
    wait_until(
        lambda: credit_amount(
            engine.json("GET", f"/v1/content-intelligence/runs/{run_id}", headers=headers)["settled_credits"],
            "settled",
        ) == estimated,
        timeout=30, interval=3, what="the content run to settle its credits",
    )

    listed = engine.json("GET", "/v1/content-intelligence/runs", headers=headers)
    assert run_id in [item["run_id"] for item in listed["runs"]]

    # _list_activity_for_user merges saved test runs, visibility runs and content runs.
    activity = engine.json("GET", "/v1/activity", headers=headers, params={"limit": 50})
    seen = {(item["kind"], item["run_id"]) for item in activity["items"]}
    assert ("content_run", run_id) in seen, activity["items"][:5]
    if stack_state.get("api_run_id"):
        assert ("visibility_run", stack_state["api_run_id"]) in seen


# Saved test and the scheduler ---------------------------------------------------------


@pytest.mark.providers
def test_a_saved_test_runs_on_a_scheduler_tick(stack, engine, supabase, account, api_key, stack_platforms, stack_state, e2e_settings):
    s = e2e_settings
    if not stack.scheduler_secret:
        skip_or_fail(s, "needs the scheduler secret: set SLEEPWALKER_E2E_SCHEDULER_SECRET or SLEEPWALKER_E2E_STACK_ENV_FILE")
    platform = stack_platforms[0]
    # The console inserts saved tests straight into PostgREST as the user (App.vue handleFormSubmit).
    rows = supabase.json(
        "POST",
        "/rest/v1/tests",
        headers={**supabase_headers(stack.anon_key, account.access_token), "Prefer": "return=representation"},
        json={
            "user_id": account.user_id,
            "name": "e2e saved test",
            "url": s.page_url,
            "extraction_mode": "ssr",
            "schedule": "daily",
            "status": "idle",
            "test_type": "ai_citations",
            "notify": False,
            "brand_name": s.brand,
            "prompts": [s.prompt],
            "ai_platforms": platform,
            "language": "en",
            "country": "US",
        },
        expect=(201,),
    )
    test_id = assert_uuid(rows[0]["id"], "saved test id")
    stack_state["saved_test_id"] = test_id

    # scheduler_tick: the x-scheduler-secret header must match SCHEDULER_SECRET.
    engine.request("POST", "/v1/scheduler/tick", headers={"x-scheduler-secret": "not-the-secret"}, expect=(401,))
    # A new daily test with no last run is due (claim_due_scheduled_test); the
    # tick runs it before it answers.
    tick = engine.json(
        "POST", "/v1/scheduler/tick", headers={"x-scheduler-secret": stack.scheduler_secret}, timeout=900
    )
    assert tick["tests_run"] == len(tick["results"])
    ours = [result for result in tick["results"] if result.get("test_id") == test_id]
    if ours:
        assert ours[0]["status"] == "completed", ours[0]
        # _run_scheduled_test: credit enforcement is on by default.
        assert ours[0]["billing"]["credits_enforced"] is True and ours[0]["billing"]["status"] == "settled", ours[0]
    else:
        # The compose scheduler loop can claim the test first; its run still has to appear.
        print("The scheduler service ran the saved test before this tick did.")

    headers = bearer(api_key.secret)

    def finished_test():
        test = engine.json("GET", f"/v1/tests/{test_id}", headers=headers)["test"]
        return test if test.get("last_run") and test.get("status") not in {"idle", "running"} else None

    test = wait_until(finished_test, timeout=s.run_timeout, interval=5, what="the saved test's run")
    assert test["status"] == "completed", test
    assert test["test_type"] == "ai_citations" and test["brand_name"] == s.brand

    listed = engine.json("GET", "/v1/tests", headers=headers)
    assert test_id in [row["id"] for row in listed["tests"]]
    reports = engine.json(
        "GET", "/v1/reports/by-url", headers=headers, params={"url": s.page_url, "test_type": "ai_citations"}
    )
    matches = [match for match in reports["matches"] if match["test"]["id"] == test_id]
    assert len(matches) == 1, reports
    runs = matches[0]["runs"]
    assert len(runs) == 1 and runs[0]["status"] == "completed" and runs[0]["has_full_result"] is True
    assert runs[0]["test_id"] == test_id and runs[0]["platform_rates"].keys() == {platform}
    stack_state["saved_run_id"] = runs[0]["run_id"]


# MCP over HTTP ------------------------------------------------------------------------


@pytest.mark.providers
@pytest.mark.anyio
async def test_mcp_over_http_runs_a_visibility_run_the_api_can_see(
    stack, engine, api_key, mcp_token, stack_platforms, stack_state, e2e_settings
):
    s = e2e_settings
    base = _mcp_base(stack.mcp_url)
    ok, reason = reachable(f"{base}/health")
    if not ok:
        skip_or_fail(s, f"the MCP server does not answer at {base}/health ({reason}); start it with --profile mcp")
    platform = stack_platforms[0]

    async def scenario():
        # The same client settings the SDK uses by default, plus the bearer token.
        timeout = httpx.Timeout(60, read=300)
        async with httpx.AsyncClient(
            headers=bearer(mcp_token.secret), timeout=timeout, follow_redirects=True
        ) as http:
            async with streamable_http_client(stack.mcp_url, http_client=http) as (read, write, _session_id):
                async with ClientSession(read, write) as session:
                    initialized = await session.initialize()
                    tools = (await session.list_tools()).tools
                    created = await session.call_tool(
                        "create_sleepwalker_visibility_run",
                        {"url": s.page_url, "target_entity": s.brand, "prompts": [s.prompt], "platforms": [platform]},
                    )
                    assert not created.isError, redaction.mask(created.content)
                    run_id = assert_uuid(created.structuredContent["visibility_run"]["run_id"], "run_id")
                    deadline = time.monotonic() + s.run_timeout
                    while True:
                        status = await session.call_tool("get_sleepwalker_visibility_run_status", {"run_id": run_id})
                        assert not status.isError, redaction.mask(status.content)
                        if status.structuredContent["status"] in VISIBILITY_TERMINAL:
                            break
                        assert time.monotonic() < deadline, f"MCP run {run_id} did not finish"
                        await anyio.sleep(5)
                    listed = await session.call_tool("list_sleepwalker_visibility_runs", {"limit": 50})
                    saved = None
                    if stack_state.get("saved_test_id"):
                        saved = await session.call_tool(
                            "get_sleepwalker_test_results", {"test_id": stack_state["saved_test_id"]}
                        )
        return initialized, tools, created.structuredContent, status.structuredContent, listed, saved

    try:
        initialized, tools, created, final, listed, saved = await scenario()
    except BaseExceptionGroup as group:
        inner = single_exception(group)
        if inner is None:
            raise
        raise inner from None

    assert initialized.serverInfo.name == "Sleepwalker MCP"
    names = [tool.name for tool in tools]
    assert len(names) == 19 and set(names) == ALL_TOOLS, names
    run_id = created["visibility_run"]["run_id"]
    assert created["next_action"]["tool"] == "get_sleepwalker_visibility_run_status"
    assert final["status"] == "completed", probe_problems(final.get("probes") or [])
    assert final["source"] == "mcp"

    assert not listed.isError
    mcp_ids = [item["run_id"] for item in listed.structuredContent["runs"]]
    assert run_id in mcp_ids
    if stack_state.get("api_run_id"):
        # Runs started through the API show up for MCP clients too.
        assert stack_state["api_run_id"] in mcp_ids
    if saved is not None:
        # The saved test's scheduled run, read through MCP.
        assert not saved.isError, redaction.mask(saved.content)
        if stack_state.get("saved_run_id"):
            assert stack_state["saved_run_id"] in json.dumps(saved.structuredContent)

    # Results stay connected: the run the agent started is in the API list.
    api_runs = engine.json("GET", "/v1/visibility/runs", headers=bearer(api_key.secret), params={"limit": 50})["runs"]
    by_id = {item["run_id"]: item for item in api_runs}
    assert run_id in by_id and by_id[run_id]["source"] == "mcp" and by_id[run_id]["status"] == "completed"


# The CLI ------------------------------------------------------------------------------


def _node_version(node: str) -> tuple[int, ...]:
    output = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    return tuple(int(part) for part in re.findall(r"\d+", output)[:3])


@pytest.mark.cli
@pytest.mark.providers
def test_cli_doctor_and_a_watched_visibility_run(stack, engine, api_key, stack_platforms, e2e_settings, tmp_path):
    s = e2e_settings
    node = shutil.which("node")
    if not node or _node_version(node) < (18, 17):
        skip_or_fail(s, "the CLI test needs Node 18.17 or newer on PATH")
    home = tmp_path / "cli-home"
    home.mkdir()
    # The key reaches the CLI through its environment only. A private config
    # folder keeps the user's own CLI settings out of the test.
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(home),
        "SLEEPWALKER_CONFIG_DIR": str(home / ".sleepwalker"),
        "SLEEPWALKER_API_BASE_URL": stack.engine_url,
        "SLEEPWALKER_API_KEY": api_key.secret,
        "NO_COLOR": "1",
    }

    def cli(*args: str, timeout: float) -> dict[str, Any]:
        completed = subprocess.run(
            [node, str(CLI_ENTRY), *args, "--json"],
            capture_output=True, text=True, env=env, timeout=timeout, cwd=str(tmp_path),
        )
        if completed.returncode != 0:
            pytest.fail(
                f"sleepwalker {args[0]} exited with {completed.returncode}: "
                f"{redaction.mask(completed.stderr)[-1500:]} {redaction.mask(completed.stdout)[-1500:]}",
                pytrace=False,
            )
        try:
            return json.loads(completed.stdout)
        except ValueError:
            pytest.fail(f"sleepwalker {args[0]} printed no JSON: {redaction.mask(completed.stdout)[:500]}", pytrace=False)

    doctor = cli("doctor", timeout=60)
    assert doctor["ready"] is True, doctor["checks"]
    assert doctor["api_base_url"] == stack.engine_url and doctor["api_key_source"] == "env"
    assert doctor["credits"]["available_credit_units"]

    run = cli(
        "visibility", "run", s.page_url,
        "--brand", s.brand,
        "--prompt", s.prompt,
        "--platform", stack_platforms[0],
        "--watch", "--poll-interval-ms", "3000", "--max-wait-seconds", str(int(s.run_timeout)),
        timeout=s.run_timeout + 60,
    )
    assert run["status"] == "completed", probe_problems(run.get("probes") or [])
    run_id = assert_uuid(run["run_id"], "run_id")
    assert len(run["ca_result"]["results"]) == 1
    api_runs = engine.json("GET", "/v1/visibility/runs", headers=bearer(api_key.secret), params={"limit": 50})["runs"]
    assert run_id in [item["run_id"] for item in api_runs]


# Revocation -----------------------------------------------------------------------------


@pytest.mark.anyio
async def test_revoked_keys_and_tokens_stop_working(stack, engine, account, e2e_settings):
    key = create_credential(engine, account, API_KEYS_PATH, "e2e revoked key", READ_SCOPES)
    token = create_credential(engine, account, MCP_TOKENS_PATH, "e2e revoked token", READ_SCOPES)
    engine.request("GET", "/v1/usage", headers=bearer(key.secret))

    revoke_credential(engine, account, API_KEYS_PATH, key.id)
    revoke_credential(engine, account, MCP_TOKENS_PATH, token.id)

    # validate_api_key: a revoked key gets 403 "API key has been revoked".
    rejected = engine.request("GET", "/v1/usage", headers=bearer(key.secret), expect=(401, 403))
    assert "revoked" in rejected.text
    assert key.id not in [row["id"] for row in engine.json("GET", "/v1/api/keys", headers=bearer(account.access_token))["keys"]]
    assert token.id not in [
        row["id"] for row in engine.json("GET", "/v1/mcp/tokens", headers=bearer(account.access_token))["tokens"]
    ]

    base = _mcp_base(stack.mcp_url)
    ok, _reason = reachable(f"{base}/health")
    if ok:
        # validate_mcp_token: a revoked token gets 401 "MCP token has been revoked".
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                stack.mcp_url,
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                headers={**bearer(token.secret), "Accept": "application/json, text/event-stream"},
            )
        assert response.status_code == 401 and "revoked" in response.text
