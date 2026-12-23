"""The full app end to end: engine, worker, scheduler, MCP server, database, admin command and CLI.

The tests run in this file's order against a running stack (README quickstart)
and share one throwaway account. Endpoint, payload and field names come from
apps/engine/engine_service.py and apps/engine/mcp_server_cloud.py; comments
name the function that serves each one where it is not obvious.

Provider calls: one prompt suggestion, one probe per selected platform for
the API run, one Content Intelligence run at the score depth (two calls), and
one probe each for the saved test, the MCP run and the CLI run. Without them
(-m "stack and not providers") the tests are free and need only a provider key
that looks like one, because no provider is called.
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

from e2e_support import redaction
from e2e_support.checks import (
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
    SECRET,
    available_credits,
    bearer,
    mcp_session,
    poll_run,
    wait_until,
)

pytestmark = pytest.mark.stack

CONTENT_TERMINAL = {"completed", "failed", "cancelled"}


def _decimal_sum(values) -> Decimal:
    return sum((Decimal(str(value)) for value in values), Decimal("0"))


def _default_price(models: dict[str, Any], platform: str) -> Decimal:
    """credits_per_probe of the platform's default model (sleepwalker/ac_models.py catalog)."""

    for option in models["platforms"][platform]:
        if option.get("default") is True:
            return credit_amount(option["credits_per_probe"], f"{platform} credits_per_probe")
    raise AssertionError(f"{platform} has no default model in /v1/visibility/models")


def _saved_test(settings, **fields: Any) -> dict[str, Any]:
    """The body of a saved AI Visibility test that asks one question."""

    return {
        "name": "e2e saved test",
        "url": settings.page_url,
        "test_type": "ai_citations",
        "brand_name": settings.brand,
        "prompts": [settings.prompt],
        "notify": False,
        **fields,
    }


async def _call(session, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    result = await session.call_tool(tool, arguments)
    assert not result.isError, f"{tool}: {redaction.mask(result.content)}"
    return result.structuredContent


async def _in_mcp_session(mcp_url: str, token: str, scenario) -> Any:
    """Run a scenario in an MCP session and show its own failure, not the SDK's task group."""

    try:
        async with mcp_session(mcp_url, token) as session:
            return await scenario(session)
    except BaseExceptionGroup as group:
        inner = single_exception(group)
        if inner is None:
            raise
        raise inner from None


# Health -------------------------------------------------------------------------


def test_engine_is_healthy(stack, engine):
    # engine_service.py: health() at GET /health.
    data = engine.json("GET", "/health")
    assert data["status"] == "healthy" and data["service"] == "sleepwalker-engine"


@pytest.mark.anyio
async def test_mcp_server_is_healthy_and_needs_a_token(stack, mcp_base):
    async with httpx.AsyncClient(timeout=30) as client:
        health = (await client.get(f"{mcp_base}/health")).json()
        # mcp_server_cloud.py: root() lists the tools without a token.
        root = (await client.get(f"{mcp_base}/", headers={"Accept": "application/json"})).json()
        unauthenticated = await client.post(
            stack.mcp_url,
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Accept": "application/json, text/event-stream"},
        )
    assert health == {"status": "healthy", "transport": "streamable_http"}
    assert root["service"] == "Sleepwalker MCP" and root["status"] == "operational"
    assert root["write_tools_enabled"] is True
    assert sorted(root["tools"]) == sorted(ALL_TOOLS)
    # McpBearerAuthMiddleware: /mcp needs a bearer token.
    assert unauthenticated.status_code == 401
    assert "www-authenticate" in unauthenticated.headers


# Accounts, API keys and MCP tokens ------------------------------------------------


def test_setup_creates_the_owner_once(engine, admin):
    """The last step of the quickstart. An instance that is already set up stays as it is."""

    if re.search(r"^Accounts\s+0$", admin.run("status"), re.MULTILINE):
        first = SECRET.findall(admin.run("setup"))
        keys = [secret for secret in first if secret.startswith("sw_api_live_")]
        assert len(set(keys)) == 1 and len({*first} - {*keys}) == 1, "setup prints one API key and one MCP token"
        usage = engine.json("GET", "/v1/usage", headers=bearer(keys[0]))
        assert credit_amount(usage["credits"]["available_credit_units"], "available") == Decimal("1000000")

    refused = admin.run("setup", expect=1)
    assert "already set up" in refused
    if SECRET.search(refused):
        pytest.fail("setup on an existing instance printed a new key or token", pytrace=False)


def test_an_account_gets_its_credits_a_key_and_a_token(engine, admin, account, api_key, mcp_token):
    if not api_key.secret.startswith("sw_api_live_") or not mcp_token.secret.startswith("sw_mcp_live_"):
        pytest.fail("a new key or token does not have the expected prefix", pytrace=False)
    for kind, credential in (("keys", api_key), ("tokens", mcp_token)):
        row = admin.row(kind, credential.name)
        assert " active " in row and " everything " in row
        # Lists show only the start of a key or token, never the whole value.
        if credential.secret in row or credential.secret[:20] not in row:
            pytest.fail(f"manage.py {kind} list does not show exactly the display prefix", pytrace=False)

    # _get_usage_summary_for_user
    usage = engine.json("GET", "/v1/usage", headers=bearer(api_key.secret), params={"recent_limit": 20})
    assert usage["profile"]["user_id"] == account.user_id
    credits = usage["credits"]
    assert credit_amount(credits["available_credit_units"], "available") == account.credits
    assert credit_amount(credits["used_credit_units"], "used") == 0
    grants = [credit_amount(row["credit_units"], "grant") for row in credits["active_grants"]]
    assert grants == [account.credits]
    ledger = usage["recent_credit_ledger"]
    assert [(row["entry_type"], row["status"]) for row in ledger] == [("grant", "posted")], ledger


def test_only_api_keys_open_the_api_and_only_tokens_open_mcp(stack, engine, mcp_base, api_key, mcp_token):
    engine.request("GET", "/v1/usage", expect=(401,))
    engine.request("GET", "/v1/usage", headers=bearer(mcp_token.secret), expect=(401,))
    with httpx.Client(timeout=30) as client:
        refused = client.post(
            stack.mcp_url,
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={**bearer(api_key.secret), "Accept": "application/json, text/event-stream"},
        )
    assert refused.status_code == 401
    # No web page may call the API unless its address is configured.
    preflight = engine.request(
        "OPTIONS", "/v1/tests", expect=(400, 405),
        headers={"Origin": "https://pages.example.com", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in preflight.headers


def test_the_credit_balance_is_a_spending_limit(engine, admin, e2e_settings):
    account = admin.create_account(f"sleepwalker-e2e-{uuid.uuid4().hex[:16]}@example.com", "0")
    key = admin.create_credential("keys", account, f"e2e key {uuid.uuid4().hex[:8]}")
    page = {"headers": bearer(key.secret), "json": {"url": e2e_settings.page_url, "max_chars": 500}}

    engine.request("POST", "/v1/pages/content/serialize", **page, expect=(402,))
    # An administrator adds credits, and one serialization costs one credit.
    admin.run("credits", "add", "1", "--account", account)
    engine.request("POST", "/v1/pages/content/serialize", **page)
    engine.request("POST", "/v1/pages/content/serialize", **page, expect=(402,))
    assert available_credits(engine, key.secret) == 0

    # Suspending the account stops its keys at once.
    admin.run("accounts", "update", "--account", account, "--suspend")
    engine.request("GET", "/v1/usage", headers=bearer(key.secret), expect=(403,))


# Saved tests without running them ---------------------------------------------------


def test_the_api_creates_changes_and_deletes_a_saved_test(engine, api_key, stack_platforms, e2e_settings):
    headers = bearer(api_key.secret)
    platform = stack_platforms[0]
    created = engine.json(
        "POST", "/v1/tests", headers=headers, json=_saved_test(e2e_settings, platforms=[platform]), expect=(201,)
    )["test"]
    path = f"/v1/tests/{assert_uuid(created['id'], 'saved test id')}"
    assert created["schedule"] is None and created["platforms"] == [platform] and created["prompt_count"] == 1

    refused = engine.request("PATCH", path, headers=headers, json={"schedule": "hourly"}, expect=(400,)).json()["detail"]
    assert (refused["reason"], refused["field"]) == ("invalid_saved_test", "schedule")
    engine.request("PATCH", path, headers=headers, json={"url": "http://127.0.0.1/"}, expect=(400,))
    changed = engine.json("PATCH", path, headers=headers, json={"name": "e2e renamed", "tags": ["e2e"]})["test"]
    assert changed["name"] == "e2e renamed" and changed["tags"] == ["e2e"] and changed["url"] == e2e_settings.page_url

    listed = engine.json("GET", "/v1/tests", headers=headers, params={"limit": 1})
    assert [test["id"] for test in listed["tests"]] == [created["id"]] and "prompts" not in listed["tests"][0]
    assert engine.json("DELETE", path, headers=headers) == {"deleted": True, "test_id": created["id"]}
    engine.request("GET", path, headers=headers, expect=(404,))


@pytest.mark.anyio
async def test_mcp_manages_saved_tests(stack, mcp_base, engine, api_key, mcp_token, stack_platforms, e2e_settings):
    platform = stack_platforms[0]

    async def scenario(session):
        initialized = await session.initialize()
        assert initialized.serverInfo.name == "Sleepwalker MCP"
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        assert set(tools) == ALL_TOOLS
        assert tools["delete_sleepwalker_test"].annotations.destructiveHint is True

        created = await _call(session, "create_sleepwalker_test", _saved_test(e2e_settings, platforms=[platform]))
        test_id = assert_uuid(created["test"]["id"], "saved test id")
        changed = await _call(session, "update_sleepwalker_test", {"test_id": test_id, "name": "e2e by an agent"})
        assert changed["test"]["name"] == "e2e by an agent"
        # The API shows what the agent made.
        seen = engine.json("GET", f"/v1/tests/{test_id}", headers=bearer(api_key.secret))["test"]
        assert seen["name"] == "e2e by an agent" and seen["platforms"] == [platform]
        await _call(session, "delete_sleepwalker_test", {"test_id": test_id})
        engine.request("GET", f"/v1/tests/{test_id}", headers=bearer(api_key.secret), expect=(404,))

    await _in_mcp_session(stack.mcp_url, mcp_token.secret, scenario)


# API with the API key -------------------------------------------------------------


def _assert_settled(billing: dict[str, Any], credits: str, what: str) -> None:
    """Credit enforcement is on by default: the action reserved its price and settled it."""

    assert billing["credits_enforced"] is True, f"{what}: {billing}"
    assert billing["status"] == "settled", f"{what}: {billing}"
    assert credit_amount(billing["settled_credits"], f"{what} settled") == Decimal(credits)
    assert credit_amount(billing["released_credits"], f"{what} released") == 0


@pytest.mark.providers
def test_api_serializes_a_page(stack, engine, api_key, e2e_settings):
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
    # One settled credit; the refused private address cost nothing.
    wait_until(
        lambda: available_credits(engine, api_key.secret) == before - 1,
        timeout=30, interval=3, what="the balance to drop by the settled credit",
    )


@pytest.mark.providers
def test_api_suggests_prompts(stack, engine, api_key, openai_key, e2e_settings):
    s = e2e_settings
    headers = bearer(api_key.secret)
    before = available_credits(engine, api_key.secret)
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
    wait_until(
        lambda: available_credits(engine, api_key.secret) == before - 1,
        timeout=30, interval=3, what="the balance to drop by the settled credit",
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
def test_api_content_run_and_the_activity_list(stack, engine, api_key, openai_key, stack_state, e2e_settings):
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


def test_the_scheduler_needs_its_secret(stack, engine, api_key):
    # scheduler_tick: the x-scheduler-secret header must match SCHEDULER_SECRET.
    engine.request("POST", "/v1/scheduler/tick", headers={"x-scheduler-secret": "not-the-secret"}, expect=(401,))
    engine.request("POST", "/v1/scheduler/tick", headers=bearer(api_key.secret), expect=(401,))


@pytest.mark.providers
def test_a_saved_test_runs_on_a_scheduler_tick(stack, engine, api_key, stack_platforms, stack_state, e2e_settings):
    s = e2e_settings
    if not stack.scheduler_secret:
        skip_or_fail(s, "needs the scheduler secret: set SLEEPWALKER_E2E_SCHEDULER_SECRET or SLEEPWALKER_E2E_STACK_ENV_FILE")
    platform = stack_platforms[0]
    headers = bearer(api_key.secret)
    created = engine.json(
        "POST", "/v1/tests", headers=headers, expect=(201,),
        json=_saved_test(s, platforms=[platform], schedule="daily"),
    )["test"]
    test_id = assert_uuid(created["id"], "saved test id")
    assert created["schedule"] == "daily" and created["alert_threshold"] == 20
    stack_state["saved_test_id"] = test_id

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
    page = engine.json("GET", f"/v1/tests/{test_id}/runs", headers=headers)
    runs = page["runs"]
    assert runs == matches[0]["runs"] and page["has_more"] is False
    assert len(runs) == 1 and runs[0]["status"] == "completed" and runs[0]["has_full_result"] is True
    assert runs[0]["test_id"] == test_id and runs[0]["platform_rates"].keys() == {platform}
    stack_state["saved_run_id"] = runs[0]["run_id"]

    run = engine.json("GET", f"/v1/tests/{test_id}/runs/{runs[0]['run_id']}", headers=headers)["run"]
    [answer] = run["ca_result"]["results"]
    check_visibility_result(answer, prompt=s.prompt, platforms=[platform])


# MCP over HTTP ------------------------------------------------------------------------


@pytest.mark.providers
@pytest.mark.anyio
async def test_mcp_over_http_runs_a_visibility_run_the_api_can_see(
    stack, mcp_base, engine, api_key, mcp_token, stack_platforms, stack_state, e2e_settings
):
    s = e2e_settings

    async def scenario(session):
        await session.initialize()
        created = await _call(
            session, "create_sleepwalker_visibility_run",
            {"url": s.page_url, "target_entity": s.brand, "prompts": [s.prompt], "platforms": [stack_platforms[0]]},
        )
        run_id = assert_uuid(created["visibility_run"]["run_id"], "run_id")
        assert created["next_action"]["tool"] == "get_sleepwalker_visibility_run_status"
        deadline = time.monotonic() + s.run_timeout
        while True:
            final = await _call(session, "get_sleepwalker_visibility_run_status", {"run_id": run_id})
            if final["status"] in VISIBILITY_TERMINAL:
                break
            assert time.monotonic() < deadline, f"MCP run {run_id} did not finish"
            await anyio.sleep(5)
        assert final["status"] == "completed", probe_problems(final.get("probes") or [])
        assert final["source"] == "mcp"

        listed = await _call(session, "list_sleepwalker_visibility_runs", {"limit": 50})
        ids = [item["run_id"] for item in listed["runs"]]
        assert run_id in ids
        if stack_state.get("api_run_id"):
            # Runs started through the API show up for MCP clients too.
            assert stack_state["api_run_id"] in ids
        if stack_state.get("saved_run_id"):
            # The saved test's scheduled run, read through MCP.
            saved = await _call(session, "get_sleepwalker_test_results", {"test_id": stack_state["saved_test_id"]})
            assert stack_state["saved_run_id"] in json.dumps(saved)
        return run_id

    run_id = await _in_mcp_session(stack.mcp_url, mcp_token.secret, scenario)

    # Results stay connected: the run the agent started is in the API list.
    api_runs = engine.json("GET", "/v1/visibility/runs", headers=bearer(api_key.secret), params={"limit": 50})["runs"]
    by_id = {item["run_id"]: item for item in api_runs}
    assert run_id in by_id and by_id[run_id]["source"] == "mcp" and by_id[run_id]["status"] == "completed"


@pytest.mark.providers
def test_deleting_a_saved_test_deletes_its_runs(engine, api_key, stack_state, e2e_settings):
    test_id = stack_state.get("saved_test_id")
    if not test_id:
        pytest.skip("needs the saved test of the scheduler check")
    headers = bearer(api_key.secret)
    run_path = f"/v1/tests/{test_id}/runs/{stack_state['saved_run_id']}"
    engine.request("GET", run_path, headers=headers)
    engine.request("DELETE", f"/v1/tests/{test_id}", headers=headers)
    engine.request("GET", run_path, headers=headers, expect=(404,))
    reports = engine.json("GET", "/v1/reports/by-url", headers=headers, params={"url": e2e_settings.page_url})
    assert test_id not in [match["test"]["id"] for match in reports["matches"]]
    activity = engine.json("GET", "/v1/activity", headers=headers, params={"limit": 100})["items"]
    assert stack_state.get("saved_run_id") not in [item["run_id"] for item in activity]


# The CLI ------------------------------------------------------------------------------


def _node_version(node: str) -> tuple[int, ...]:
    output = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    return tuple(int(part) for part in re.findall(r"\d+", output)[:3])


@pytest.fixture
def cli(stack, api_key, e2e_settings, tmp_path):
    """Runs the CLI from packages/cli with --json and returns what it printed."""

    node = shutil.which("node")
    if not node or _node_version(node) < (20,):
        skip_or_fail(e2e_settings, "the CLI tests need Node.js 20 or newer on PATH")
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

    def run(*args: str, timeout: float = 60) -> dict[str, Any]:
        completed = subprocess.run(
            [node, str(CLI_ENTRY), *args, "--json"],
            capture_output=True, text=True, env=env, timeout=timeout, cwd=str(tmp_path),
        )
        what = f"sleepwalker {' '.join(args[:2])}"
        if completed.returncode != 0:
            pytest.fail(
                f"{what} exited with {completed.returncode}: "
                f"{redaction.mask(completed.stderr)[-1500:]} {redaction.mask(completed.stdout)[-1500:]}",
                pytrace=False,
            )
        try:
            return json.loads(completed.stdout)
        except ValueError:
            pytest.fail(f"{what} printed no JSON: {redaction.mask(completed.stdout)[:500]}", pytrace=False)

    return run


@pytest.mark.cli
def test_cli_doctor(stack, cli):
    doctor = cli("doctor")
    assert doctor["ready"] is True, doctor["checks"]
    assert doctor["api_base_url"] == stack.engine_url and doctor["api_key_source"] == "env"
    assert doctor["credits"]["available_credit_units"]


@pytest.mark.cli
@pytest.mark.providers
def test_cli_watches_a_visibility_run(engine, api_key, cli, stack_platforms, e2e_settings):
    s = e2e_settings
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


def test_revoked_keys_and_tokens_stop_working(stack, engine, admin, account, mcp_base):
    key = admin.create_credential("keys", account.user_id, f"e2e key {uuid.uuid4().hex[:8]}", "--read-only")
    token = admin.create_credential("tokens", account.user_id, f"e2e token {uuid.uuid4().hex[:8]}", "--read-only")

    def ask_mcp() -> httpx.Response:
        return httpx.post(
            stack.mcp_url, timeout=30,
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={**bearer(token.secret), "Accept": "application/json, text/event-stream"},
        )

    engine.request("GET", "/v1/usage", headers=bearer(key.secret))
    # A read-only key cannot change anything.
    engine.request("DELETE", f"/v1/tests/{uuid.uuid4()}", headers=bearer(key.secret), expect=(403,))
    assert ask_mcp().status_code == 200

    admin.run("keys", "revoke", key.id)
    admin.run("tokens", "revoke", token.id)

    # validate_api_key answers 403, validate_mcp_token 401.
    assert "revoked" in engine.request("GET", "/v1/usage", headers=bearer(key.secret), expect=(403,)).text
    refused = ask_mcp()
    assert refused.status_code == 401 and "revoked" in refused.text
    assert " revoked " in admin.row("keys", key.name) and " revoked " in admin.row("tokens", token.name)
