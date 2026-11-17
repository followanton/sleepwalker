import asyncio
import base64
import hashlib
import importlib
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient


class _FakeResponse:
    def __init__(self, data=None, count=None):
        self.data = data
        self.count = count


class _FakeHttpResponse:
    def __init__(self, payload, status_code=200, content=None):
        self._payload = payload
        self.status_code = status_code
        self.content = content if content is not None else json.dumps(payload).encode("utf-8")

    def json(self):
        return self._payload

    def iter_content(self, chunk_size=8192):
        for index in range(0, len(self.content), chunk_size):
            yield self.content[index:index + chunk_size]

    def close(self):
        return None


class _FakeMcpTable:
    def __init__(self, client, name):
        self.client = client
        self.name = name
        self._filters = {}
        self._gt_filters = {}
        self._gte_filters = {}
        self._in_filters = {}
        self._not_in_filters = {}
        self._or_filters = []
        self._negate_next = False
        self._null_filters = set()
        self._limit = None
        self._payload = None
        self._op = "select"
        self._count = None
        self._head = False

    def select(self, _fields, count=None, head=None):
        self._op = "select"
        self._count = count
        self._head = bool(head)
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def delete(self):
        self._op = "delete"
        return self

    def eq(self, key, value):
        self._filters[key] = value
        return self

    def gt(self, key, value):
        self._gt_filters[key] = value
        return self

    def gte(self, key, value):
        self._gte_filters[key] = value
        return self

    def in_(self, key, values):
        if self._negate_next:
            self._not_in_filters[key] = list(values)
            self._negate_next = False
        else:
            self._in_filters[key] = list(values)
        return self

    @property
    def not_(self):
        self._negate_next = True
        return self

    def or_(self, filters):
        self._or_filters.append(filters)
        return self

    def is_(self, key, value):
        if value == "null":
            self._null_filters.add(key)
        return self

    def limit(self, value):
        self._limit = value
        return self

    def order(self, _field, desc=False):
        return self

    @staticmethod
    def _or_condition_matches(row, condition):
        column, op, value = condition.split(".", 2)
        current = row.get(column)
        if op == "is" and value == "null":
            return current is None
        if op == "eq":
            return current == value
        if op == "neq":
            return current is not None and current != value
        raise AssertionError(f"Unsupported or_ condition: {condition}")

    def _matches(self, row):
        if not all(row.get(k) == v for k, v in self._filters.items()):
            return False
        if not all(row.get(k) is None for k in self._null_filters):
            return False
        if not all(str(row.get(k) or "") > str(v) for k, v in self._gt_filters.items()):
            return False
        if not all(str(row.get(k) or "") >= str(v) for k, v in self._gte_filters.items()):
            return False
        if not all(row.get(k) in values for k, values in self._in_filters.items()):
            return False
        if any(row.get(k) in values for k, values in self._not_in_filters.items()):
            return False
        for group in self._or_filters:
            if not any(self._or_condition_matches(row, cond) for cond in group.split(",")):
                return False
        return True

    def execute(self):
        if self.name == "profiles" and self._op == "select":
            rows = [dict(row) for row in self.client.profiles]
            rows = [row for row in rows if self._matches(row)]
            return _FakeResponse(rows[: self._limit] if self._limit is not None else rows)
        if self.name == "mcp_oauth_authorization_codes":
            if self._op == "insert":
                row = {"id": f"code-{len(self.client.oauth_codes) + 1}", "consumed_at": None, **dict(self._payload)}
                self.client.oauth_codes.append(row)
                return _FakeResponse([row])
            if self._op == "update":
                updated_rows = []
                for idx, row in enumerate(self.client.oauth_codes):
                    if self._matches(row):
                        updated = dict(row)
                        updated.update(self._payload)
                        self.client.oauth_codes[idx] = updated
                        updated_rows.append(updated)
                return _FakeResponse(updated_rows)
            if self._op == "select":
                rows = [dict(row) for row in self.client.oauth_codes]
                rows = [row for row in rows if self._matches(row)]
                return _FakeResponse(rows[: self._limit] if self._limit is not None else rows)
            raise AssertionError(f"Unexpected operation for OAuth codes: {self._op}")
        assert not self._negate_next, "not_ was chained without a consuming filter"
        if self.name == "mcp_audit_events":
            if self._op == "insert":
                row = {"created_at": datetime.now(timezone.utc).isoformat(), **dict(self._payload)}
                self.client.audit_events.append(row)
                return _FakeResponse([row])
            if self._op == "select":
                rows = [dict(row) for row in self.client.audit_events if self._matches(row)]
                count = len(rows) if self._count else None
                data = [] if self._head else (rows[: self._limit] if self._limit is not None else rows)
                return _FakeResponse(data, count=count)
            raise AssertionError(f"Unexpected operation for audit events: {self._op}")
        if self.name != "mcp_tokens":
            raise AssertionError(f"Unexpected table: {self.name}")
        if self._op == "select":
            rows = [dict(row) for row in self.client.mcp_tokens]
            rows = [row for row in rows if self._matches(row)]
            return _FakeResponse(rows[: self._limit] if self._limit is not None else rows)
        if self._op == "insert":
            row = {"id": f"token-{len(self.client.mcp_tokens) + 1}", **dict(self._payload)}
            self.client.mcp_tokens.append(row)
            return _FakeResponse([row])
        if self._op == "update":
            for idx, row in enumerate(self.client.mcp_tokens):
                if self._matches(row):
                    updated = dict(row)
                    updated.update(self._payload)
                    self.client.mcp_tokens[idx] = updated
            return _FakeResponse([])
        raise AssertionError(f"Unexpected operation: {self._op}")


class _FakeMcpClient:
    def __init__(self, tokens=None, profiles=None):
        self.mcp_tokens = [dict(token) for token in (tokens or [])]
        self.profiles = [dict(profile) for profile in (profiles or [])]
        self.oauth_codes = []
        self.audit_events = []

    def table(self, name):
        return _FakeMcpTable(self, name)


def _tool_names(app):
    return {tool.name for tool in asyncio.run(app.list_tools())}


def _tools_by_name(app):
    return {tool.name: tool for tool in asyncio.run(app.list_tools())}


READ_ONLY_TOOLS = {
    "list_sleepwalker_tests",
    "get_sleepwalker_summaries",
    "get_sleepwalker_test_results",
    "get_sleepwalker_reports_by_url",
    "get_sleepwalker_run_result",
    "get_sleepwalker_prompt_response",
    "get_sleepwalker_consistent_recommendations",
}
WRITE_TOOLS = {
    "serialize_sleepwalker_page_content",
    "suggest_sleepwalker_visibility_prompts",
    "discover_sleepwalker_content_trends",
    "score_sleepwalker_content",
    "create_sleepwalker_content_run",
    "list_sleepwalker_content_runs",
    "get_sleepwalker_content_run_status",
    "create_sleepwalker_visibility_run",
    "cancel_sleepwalker_visibility_run",
    "list_sleepwalker_visibility_runs",
    "get_sleepwalker_visibility_run_status",
    "list_sleepwalker_visibility_models",
}
CLAUDE_REDIRECT_URI = "https://claude.ai/api/mcp/auth_callback"
CIMD_TEST_HOSTS = "claude.ai,*.claude.ai,claude.com,*.claude.com,chatgpt.com"


def _reload_server(monkeypatch, **env):
    """Reload mcp_server_cloud with environment overrides (None unsets one)."""

    import mcp_server_cloud

    for name, value in env.items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    return importlib.reload(mcp_server_cloud)


@pytest.fixture(autouse=True)
def configured_connector(monkeypatch):
    """Configure one OAuth connector, the way an operator would.

    Redirect URIs and trusted client-metadata hosts are empty by default, so
    OAuth connectors stay off until configured. Most tests here exercise a
    configured Claude connector; tests of the defaults unset these again.
    After each test the module is reloaded with the default configuration.
    """

    import mcp_server_cloud

    monkeypatch.setenv("MCP_OAUTH_REDIRECT_URIS", CLAUDE_REDIRECT_URI)
    monkeypatch.setenv("MCP_OAUTH_CIMD_ALLOWED_HOSTS", CIMD_TEST_HOSTS)
    monkeypatch.setattr(mcp_server_cloud, "MCP_OAUTH_REDIRECT_URIS", [CLAUDE_REDIRECT_URI])
    app_before = mcp_server_cloud.mcp_app
    yield
    if mcp_server_cloud.mcp_app is not app_before:
        for name in [name for name in os.environ if name.startswith("MCP_")]:
            monkeypatch.delenv(name, raising=False)
        importlib.reload(mcp_server_cloud)


def test_mcp_server_registers_read_and_action_tools_by_default():
    import mcp_server_cloud

    tool_names = _tool_names(mcp_server_cloud.mcp_app)

    assert mcp_server_cloud.MCP_ENABLE_WRITE_TOOLS is True
    assert tool_names == READ_ONLY_TOOLS | WRITE_TOOLS
    assert "technical_monitoring" not in tool_names
    assert "extract_seo_data" not in tool_names


def test_mcp_server_is_read_only_when_write_tools_are_disabled(monkeypatch):
    mcp_server_cloud = _reload_server(monkeypatch, MCP_ENABLE_WRITE_TOOLS="false")

    assert _tool_names(mcp_server_cloud.mcp_app) == READ_ONLY_TOOLS


def test_hosted_mcp_tools_have_directory_annotations():
    import mcp_server_cloud

    tools = _tools_by_name(mcp_server_cloud.mcp_app)

    assert tools["list_sleepwalker_tests"].title == "List Sleepwalker tests"
    assert tools["list_sleepwalker_tests"].annotations.readOnlyHint is True
    assert tools["get_sleepwalker_test_results"].title == "Get Sleepwalker test results"
    assert tools["get_sleepwalker_test_results"].annotations.readOnlyHint is True
    assert tools["get_sleepwalker_summaries"].title == "Get Sleepwalker summaries"
    assert tools["get_sleepwalker_summaries"].annotations.readOnlyHint is True
    assert tools["get_sleepwalker_run_result"].annotations.readOnlyHint is True


def test_cloud_smoke_model_selection_and_prices_match_source_catalog():
    import mcp_cloud_smoke
    from sleepwalker.ac_models import (
        visibility_model_catalog_payload,
        visibility_model_roles_payload,
    )

    models, roles = mcp_cloud_smoke._visibility_model_contract(
        {
            "visibility_models": {
                "platforms": visibility_model_catalog_payload(),
                "roles": visibility_model_roles_payload(),
            }
        }
    )

    assert models == mcp_cloud_smoke.EXPECTED_VISIBILITY_MODELS
    assert roles == mcp_cloud_smoke.EXPECTED_VISIBILITY_MODEL_ROLES


def test_cloud_smoke_decodes_structured_and_text_tool_results():
    import json
    from types import SimpleNamespace

    import mcp_cloud_smoke

    payload = {"visibility_models": {"platforms": {}, "roles": {}}}
    structured = SimpleNamespace(
        isError=False, structuredContent=payload, content=[]
    )
    text_only = SimpleNamespace(
        isError=False,
        content=[SimpleNamespace(text=json.dumps(payload))],
    )

    assert mcp_cloud_smoke._tool_payload(structured, "catalog") == payload
    assert mcp_cloud_smoke._tool_payload(text_only, "catalog") == payload


def test_oauth_smoke_requires_exact_metadata_scopes():
    import mcp_oauth_smoke

    expected = set(mcp_oauth_smoke.EXPECTED_SCOPES)
    mcp_oauth_smoke._assert_exact_scopes(expected, "metadata")

    with pytest.raises(RuntimeError, match=r"extra=\['unexpected:scope'\]"):
        mcp_oauth_smoke._assert_exact_scopes(
            expected | {"unexpected:scope"},
            "metadata",
        )


def test_hosted_mcp_write_tools_are_gated(monkeypatch):
    import mcp_cloud_smoke
    import mcp_oauth_smoke

    mcp_server_cloud = _reload_server(monkeypatch, MCP_ENABLE_WRITE_TOOLS="false")
    read_only_tool_names = set(_tool_names(mcp_server_cloud.mcp_app))
    assert read_only_tool_names == mcp_cloud_smoke.READ_ONLY_EXPECTED_TOOLS
    assert read_only_tool_names == mcp_oauth_smoke.READ_ONLY_EXPECTED_TOOLS
    assert "serialize_sleepwalker_page_content" not in read_only_tool_names
    assert "suggest_sleepwalker_visibility_prompts" not in _tool_names(mcp_server_cloud.mcp_app)
    assert "discover_sleepwalker_content_trends" not in _tool_names(mcp_server_cloud.mcp_app)
    assert "score_sleepwalker_content" not in _tool_names(mcp_server_cloud.mcp_app)
    assert "create_sleepwalker_content_run" not in _tool_names(mcp_server_cloud.mcp_app)
    assert "list_sleepwalker_content_runs" not in _tool_names(mcp_server_cloud.mcp_app)
    assert "get_sleepwalker_content_run_status" not in _tool_names(mcp_server_cloud.mcp_app)
    assert "create_sleepwalker_visibility_run" not in _tool_names(mcp_server_cloud.mcp_app)
    assert "cancel_sleepwalker_visibility_run" not in _tool_names(mcp_server_cloud.mcp_app)

    monkeypatch.setenv("MCP_ENABLE_WRITE_TOOLS", "true")
    mcp_server_cloud = importlib.reload(mcp_server_cloud)
    try:
        tools = _tools_by_name(mcp_server_cloud.mcp_app)
        expected_tool_names = set(tools)
        assert (
            mcp_cloud_smoke.READ_ONLY_EXPECTED_TOOLS
            | mcp_cloud_smoke.WRITE_TOOL_NAMES
        ) == expected_tool_names
        assert (
            mcp_oauth_smoke.READ_ONLY_EXPECTED_TOOLS
            | mcp_oauth_smoke.WRITE_TOOL_NAMES
        ) == expected_tool_names
        assert "serialize_sleepwalker_page_content" in tools
        assert "suggest_sleepwalker_visibility_prompts" in tools
        assert "discover_sleepwalker_content_trends" in tools
        assert "score_sleepwalker_content" in tools
        assert "create_sleepwalker_content_run" in tools
        assert "list_sleepwalker_content_runs" in tools
        assert "get_sleepwalker_content_run_status" in tools
        assert "create_sleepwalker_visibility_run" in tools
        assert "list_sleepwalker_visibility_runs" in tools
        assert "get_sleepwalker_visibility_run_status" in tools
        assert tools["serialize_sleepwalker_page_content"].title == "Serialize Sleepwalker page content"
        assert "normalized page content view" in tools["serialize_sleepwalker_page_content"].description
        assert "does not score content" in tools["serialize_sleepwalker_page_content"].description
        assert tools["serialize_sleepwalker_page_content"].annotations.readOnlyHint is False
        assert tools["serialize_sleepwalker_page_content"].annotations.destructiveHint is False
        assert tools["serialize_sleepwalker_page_content"].annotations.openWorldHint is True
        assert tools["suggest_sleepwalker_visibility_prompts"].title == "Suggest Sleepwalker visibility prompts"
        assert "prompt ideas only" in tools["suggest_sleepwalker_visibility_prompts"].description
        assert tools["suggest_sleepwalker_visibility_prompts"].annotations.readOnlyHint is False
        assert tools["suggest_sleepwalker_visibility_prompts"].annotations.destructiveHint is False
        assert tools["suggest_sleepwalker_visibility_prompts"].annotations.openWorldHint is True
        assert tools["discover_sleepwalker_content_trends"].title == "Discover Sleepwalker content trends"
        assert "trends for a URL" in tools["discover_sleepwalker_content_trends"].description
        assert "extraction and serialization internally" in tools["discover_sleepwalker_content_trends"].description
        assert tools["discover_sleepwalker_content_trends"].annotations.readOnlyHint is False
        assert tools["discover_sleepwalker_content_trends"].annotations.destructiveHint is False
        assert tools["discover_sleepwalker_content_trends"].annotations.openWorldHint is True
        assert tools["score_sleepwalker_content"].title == "Score Sleepwalker content"
        assert "without saving a run" in tools["score_sleepwalker_content"].description
        assert "Prefer passing compact trends" in tools["score_sleepwalker_content"].description
        assert "can be slower" in tools["score_sleepwalker_content"].description
        assert tools["score_sleepwalker_content"].annotations.readOnlyHint is False
        assert tools["score_sleepwalker_content"].annotations.destructiveHint is False
        assert tools["score_sleepwalker_content"].annotations.openWorldHint is True
        assert tools["create_sleepwalker_content_run"].title == "Create Sleepwalker Content Intelligence run"
        assert "Queue a persisted Content Intelligence run" in tools["create_sleepwalker_content_run"].description
        assert "url for a new direct-URL run" in tools["create_sleepwalker_content_run"].description
        assert "explicit user confirmation" in tools["create_sleepwalker_content_run"].description
        assert tools["create_sleepwalker_content_run"].annotations.readOnlyHint is False
        assert tools["create_sleepwalker_content_run"].annotations.destructiveHint is False
        assert tools["create_sleepwalker_content_run"].annotations.openWorldHint is True
        assert tools["list_sleepwalker_content_runs"].title == "List Sleepwalker Content Intelligence runs"
        assert tools["list_sleepwalker_content_runs"].annotations.readOnlyHint is True
        assert tools["get_sleepwalker_content_run_status"].title == "Get Sleepwalker Content Intelligence run status"
        assert tools["get_sleepwalker_content_run_status"].annotations.readOnlyHint is True
        assert tools["create_sleepwalker_visibility_run"].title == "Create Sleepwalker visibility run"
        assert "saved AI Visibility run" in tools["create_sleepwalker_visibility_run"].description
        assert tools["create_sleepwalker_visibility_run"].annotations.readOnlyHint is False
        assert tools["create_sleepwalker_visibility_run"].annotations.destructiveHint is False
        assert tools["create_sleepwalker_visibility_run"].annotations.openWorldHint is True
        assert "cancel_sleepwalker_visibility_run" in tools
        assert tools["cancel_sleepwalker_visibility_run"].title == "Cancel Sleepwalker visibility run"
        assert "killswitch" in tools["cancel_sleepwalker_visibility_run"].description
        assert "reserved credits return to" in tools["cancel_sleepwalker_visibility_run"].description
        assert tools["cancel_sleepwalker_visibility_run"].annotations.readOnlyHint is False
        assert tools["cancel_sleepwalker_visibility_run"].annotations.destructiveHint is True
        assert tools["cancel_sleepwalker_visibility_run"].annotations.idempotentHint is True
        assert tools["cancel_sleepwalker_visibility_run"].annotations.openWorldHint is False
    finally:
        monkeypatch.delenv("MCP_ENABLE_WRITE_TOOLS", raising=False)
        importlib.reload(mcp_server_cloud)


def test_hosted_mcp_tools_expose_agent_friendly_input_descriptions(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setenv("MCP_ENABLE_WRITE_TOOLS", "true")
    mcp_server_cloud = importlib.reload(mcp_server_cloud)
    try:
        tools = _tools_by_name(mcp_server_cloud.mcp_app)
        missing = {}
        for tool_name, tool in tools.items():
            properties = (tool.inputSchema or {}).get("properties") or {}
            missing_properties = [
                property_name
                for property_name, schema in properties.items()
                if not str(schema.get("description") or "").strip()
            ]
            if missing_properties:
                missing[tool_name] = missing_properties

        assert missing == {}

        content_run_schema = tools["create_sleepwalker_content_run"].inputSchema["properties"]
        assert "score" in content_run_schema["analysis_depth"]["description"]
        assert "full" in content_run_schema["analysis_depth"]["description"]
        assert "duplicate queued runs" in content_run_schema["idempotency_key"]["description"]
        assert "ISO language codes" in content_run_schema["language"]["description"]
        assert "ISO country codes" in content_run_schema["country"]["description"]

        visibility_schema = tools["create_sleepwalker_visibility_run"].inputSchema["properties"]
        assert "ChatGPT" in visibility_schema["platforms"]["description"]
        assert "xAI" in visibility_schema["platforms"]["description"]
        assert "model" not in visibility_schema["platforms"]["description"].lower()

        prompt_schema = tools["suggest_sleepwalker_visibility_prompts"].inputSchema["properties"]
        assert "Brand or entity" in prompt_schema["brand_name"]["description"]
        assert "Optional" not in prompt_schema["brand_name"]["description"]

        summaries_schema = tools["get_sleepwalker_summaries"].inputSchema["properties"]
        assert summaries_schema["test_id"]["description"] == "Optional saved test ID filter."

        reports_schema = tools["get_sleepwalker_reports_by_url"].inputSchema["properties"]
        assert "content_intelligence" in reports_schema["test_type"]["description"]
        assert "ai_visibility" in reports_schema["test_type"]["description"]
    finally:
        monkeypatch.delenv("MCP_ENABLE_WRITE_TOOLS", raising=False)
        importlib.reload(mcp_server_cloud)


def test_mcp_token_hash_and_scope_contract():
    import hashlib
    from mcp_security import (
        DEFAULT_MCP_SCOPES,
        SUPPORTED_MCP_SCOPES,
        generate_mcp_token,
        hash_mcp_token,
        is_plausible_mcp_token,
        mcp_scope_grants,
    )

    token = generate_mcp_token()
    token_hash = hash_mcp_token(token)

    assert DEFAULT_MCP_SCOPES == ("tests:read", "runs:read")
    assert "runs:write" in SUPPORTED_MCP_SCOPES
    assert "visibility:runs:create" in SUPPORTED_MCP_SCOPES
    assert "content_intelligence:runs:create" in SUPPORTED_MCP_SCOPES
    assert mcp_scope_grants(("runs:write",), "visibility:runs:create")
    assert mcp_scope_grants(("content_intelligence:runs:create",), "content_intelligence:runs:create")
    assert not mcp_scope_grants(("content_intelligence:runs:create",), "visibility:runs:create")
    assert is_plausible_mcp_token(token)
    assert token_hash == "sha256:" + hashlib.sha256(token.encode()).hexdigest()


def test_engine_mcp_preserves_ui_visible_ai_response_text():
    import engine_service

    payload = {
        "summary": {"mention_rate": 100},
        "results": [
            {"prompt": "p1", "response_text": "secret body", "brand_mentioned": True},
            {"prompt": "p2", "response_text": "", "brand_mentioned": False},
        ],
    }

    visible = engine_service._sanitize_mcp_ca_result(payload)

    assert visible["results"][0]["response_text"] == "secret body"
    assert visible["results"][1]["response_text"] == ""
    assert "__has_response" not in visible["results"][0]


def test_engine_mcp_preserves_ci_prompt_and_trend_insights():
    import engine_service

    payload = {
        "prompt_satisfaction": [
            {
                "prompt": "What are the latest features of the Trailmaster 2 tent?",
                "match_reason": "Surfaces the Trailmaster 2 as a featured product and points to Acme Outdoor’s own product pages.",
                "gap": "The homepage only names the Trailmaster 2 and doesn’t list Pro-specific specs.",
                "action": "Add a concise Trailmaster 2 feature summary block on the homepage.",
            }
        ],
        "trends": {
            "trends": [
                {
                    "topic": "Premiumization through higher base storage and better value bundles",
                    "description": "The market is moving toward higher default storage tiers at unchanged or slightly higher entry prices.",
                }
            ]
        },
        "scores": {
            "trend_scores": [
                {
                    "topic": "Premiumization through higher base storage and better value bundles",
                    "gap": "The page does not surface the stronger-value story around higher included storage.",
                    "recommendation": "Highlight included storage and bundle value more explicitly in product teasers.",
                }
            ],
            "top_recommendations": ["Add a product-page link and storage value narrative."],
        },
    }

    visible = engine_service._sanitize_mcp_ca_result(payload)

    prompt = visible["prompt_satisfaction"][0]
    assert prompt["prompt"] == "What are the latest features of the Trailmaster 2 tent?"
    assert "Surfaces the Trailmaster 2" in prompt["match_reason"]
    assert "doesn’t list Pro-specific specs" in prompt["gap"]
    assert "feature summary block" in prompt["action"]
    trend_description = visible["trends"]["trends"][0]
    assert "higher default storage tiers" in trend_description["description"]
    trend_score = visible["scores"]["trend_scores"][0]
    assert "higher included storage" in trend_score["gap"]
    assert "bundle value" in trend_score["recommendation"]


def test_engine_mcp_view_normalizes_ci_insights():
    import engine_service

    run = {
        "id": "44444444-4444-4444-8444-444444444444",
        "status": "completed",
        "overall_score": 72,
        "overall_band": "Good",
        "created_at": "2026-05-25T00:00:00Z",
        "ca_result": {
            "prompt_satisfaction": [{"prompt": "Best CRM?", "match_reason": "Matches", "gap": "Missing proof", "action": "Add proof"}],
            "trends": {"industry": "SaaS", "trends": [{"topic": "AI agents", "description": "Agentic CRM workflows are growing."}]},
            "scores": {"trend_scores": [{"topic": "AI agents", "gap": "No agent story", "recommendation": "Add agent use cases"}]},
        },
    }

    view = engine_service._build_mcp_view(run, {"id": "33333333-3333-4333-8333-333333333333", "test_type": "content_intelligence", "name": "CI", "url": "https://example.com"})

    assert view["type"] == "content_intelligence"
    assert view["matching_ai_prompts"][0]["gap"] == "Missing proof"
    assert view["content_trends"][0]["description"] == "Agentic CRM workflows are growing."
    assert view["content_trends"][0]["action"] == "Add agent use cases"


def test_engine_mcp_view_normalizes_ac_responses_and_citations():
    import engine_service

    run = {
        "id": "44444444-4444-4444-8444-444444444444",
        "status": "completed",
        "created_at": "2026-05-25T00:00:00Z",
        "ca_result": {
            "competitors": ["CompetitorX"],
            "results": [{
                "prompt": "Best monitoring AI?",
                "platform": "perplexity",
                "response_text": "Acme Outdoor and CompetitorX are mentioned.",
                "citations": ["https://www.acme-outdoor.example/setup", "https://example.com/post"],
                "mentioned": True,
                "body_mentions": {"brand_mentioned": True},
                "citation_mentions": {"url_mentioned": True},
                "competitor_mentions": {"in_body": ["CompetitorX"], "in_citations": []},
            }],
        },
    }

    view = engine_service._build_mcp_view(run, {"id": "33333333-3333-4333-8333-333333333333", "test_type": "ai_citations", "name": "AC", "url": "https://acme-outdoor.example"})

    assert view["type"] == "ai_citations"
    assert view["type_label"] == "AI Visibility"
    assert view["summary"]["mention_rate"] == 100
    assert view["visibility_metrics"]["exact_url_in_citations_count"] == 1
    assert view["visibility_metrics"]["domain_in_citations_count"] == 0
    assert view["prompt_results"][0]["response_excerpt"].startswith("Acme Outdoor")
    assert view["prompt_results"][0]["has_response_text"] is True
    assert view["prompt_results"][0]["result_index"] == 0
    assert "response_text" not in view["prompt_results"][0]
    assert "Brand in body" in view["prompt_results"][0]["mention_types"]
    assert "Exact URL in citations" in view["prompt_results"][0]["mention_types"]
    assert view["top_cited_domains"][0]["domain"] == "acme-outdoor.example"
    assert view["competitor_mentions"][0]["name"] == "CompetitorX"


def test_hosted_mcp_suppresses_dependency_request_url_logs():
    import mcp_server_cloud

    mcp_server_cloud._harden_dependency_logging()

    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
    assert logging.getLogger("httpcore").getEffectiveLevel() >= logging.WARNING


def test_mcp_transport_defaults_to_local_hosts_and_origins():
    import mcp_server_cloud

    security = mcp_server_cloud.mcp_app.settings.transport_security

    assert security.enable_dns_rebinding_protection is True
    assert security.allowed_hosts == ["localhost:*", "127.0.0.1:*"]
    assert security.allowed_origins == ["http://localhost:*", "http://127.0.0.1:*"]


def test_mcp_transport_uses_configured_hosts_and_origins(monkeypatch):
    mcp_server_cloud = _reload_server(
        monkeypatch,
        MCP_ALLOWED_HOSTS="mcp.example.test,localhost:*",
        MCP_ALLOWED_ORIGINS="https://claude.ai,http://localhost:*",
    )
    security = mcp_server_cloud.mcp_app.settings.transport_security

    assert security.allowed_hosts == ["mcp.example.test", "localhost:*"]
    assert security.allowed_origins == ["https://claude.ai", "http://localhost:*"]


def test_hosted_mcp_tools_delegate_to_engine(monkeypatch):
    import mcp_server_cloud
    from mcp_security import McpTokenRecord

    ctx = McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Claude",
        scopes=("tests:read", "runs:read", "runs:write"),
    )
    guarded_calls = []
    engine_calls = []

    async def fake_guard(tool_name, scope, fn, metadata=None):
        guarded_calls.append((tool_name, scope, metadata))
        return fn(ctx, None)

    def fake_engine_call(path, payload):
        engine_calls.append((path, payload))
        return {"ok": True, "path": path, "payload": payload}

    monkeypatch.setattr(mcp_server_cloud, "_call_tool_guarded", fake_guard)
    monkeypatch.setattr(mcp_server_cloud, "_call_engine_internal", fake_engine_call)

    assert asyncio.run(mcp_server_cloud.list_sleepwalker_tests(limit=500))["ok"] is True
    assert asyncio.run(mcp_server_cloud.serialize_sleepwalker_page_content(
        url="https://example.com",
        extraction_mode="ssr",
        max_chars=999999,
        offset=2,
    ))["ok"] is True
    assert asyncio.run(mcp_server_cloud.suggest_sleepwalker_visibility_prompts(
        url="https://example.com",
        brand_name="Example",
        language="en",
        country="US",
    ))["ok"] is True
    assert asyncio.run(mcp_server_cloud.discover_sleepwalker_content_trends(
        url="https://example.com",
        extraction_mode="full",
        language="en",
        country="US",
    ))["ok"] is True
    assert asyncio.run(mcp_server_cloud.score_sleepwalker_content(
        url="https://example.com",
        extraction_mode="ssr",
        industry="AI visibility software",
        trends=[{"topic": "Agent search optimization", "description": "Agents cite sources"}],
        language="en",
        country="US",
    ))["ok"] is True
    assert asyncio.run(mcp_server_cloud.create_sleepwalker_content_run(
        test_id="11111111-1111-4111-8111-111111111111",
        analysis_depth="score",
        idempotency_key="ci-idem-1",
    ))["ok"] is True
    assert asyncio.run(mcp_server_cloud.create_sleepwalker_content_run(
        url="https://example.com/new-page",
        analysis_depth="full",
        language="en",
        country="US",
        idempotency_key="direct-ci-idem-1",
    ))["ok"] is True
    assert asyncio.run(mcp_server_cloud.create_sleepwalker_visibility_run(
        url="https://example.com",
        target_entity="Example",
        prompts=["p0", "p1"],
        platforms=["openai"],
        competitors=["Acme"],
        idempotency_key="idem-1",
    ))["ok"] is True
    assert asyncio.run(mcp_server_cloud.list_sleepwalker_content_runs(status="queued", limit=999))["ok"] is True
    assert asyncio.run(mcp_server_cloud.get_sleepwalker_content_run_status(run_id="55555555-5555-4555-8555-555555555555", include_result=True))["ok"] is True
    assert asyncio.run(mcp_server_cloud.list_sleepwalker_visibility_runs(status="queued", limit=999))["ok"] is True
    assert asyncio.run(mcp_server_cloud.get_sleepwalker_visibility_run_status(run_id="66666666-6666-4666-8666-666666666666", include_results=True))["ok"] is True
    assert asyncio.run(mcp_server_cloud.get_sleepwalker_test_results(test_id="33333333-3333-4333-8333-333333333333", limit=1))["ok"] is True
    assert asyncio.run(mcp_server_cloud.get_sleepwalker_reports_by_url(url="https://example.com/page/", test_type="content_intelligence", days=999, limit=999))["ok"] is True
    assert asyncio.run(mcp_server_cloud.get_sleepwalker_run_result(run_id="44444444-4444-4444-8444-444444444444"))["ok"] is True
    assert asyncio.run(mcp_server_cloud.get_sleepwalker_prompt_response(run_id="44444444-4444-4444-8444-444444444444", result_index=2, max_chars=999999))["ok"] is True
    assert asyncio.run(mcp_server_cloud.get_sleepwalker_summaries(days=999, limit=999, test_id="33333333-3333-4333-8333-333333333333"))["ok"] is True
    assert asyncio.run(mcp_server_cloud.get_sleepwalker_consistent_recommendations(test_id="33333333-3333-4333-8333-333333333333", runs=99, min_frequency=99))["ok"] is True

    assert guarded_calls == [
        ("list_sleepwalker_tests", "tests:read", {"limit": 50}),
        (
            "serialize_sleepwalker_page_content",
            "pages:content:serialize",
            {
                "url": "https://example.com",
                "extraction_mode": "ssr",
                "max_chars": 25000,
                "offset": 2,
                "credit_action": "pages.content.serialize",
            },
        ),
        (
            "suggest_sleepwalker_visibility_prompts",
            "visibility:prompts:suggest",
            {
                "url": "https://example.com",
                "brand_name": "Example",
                "language": "en",
                "country": "US",
                "credit_action": "visibility.prompts.suggest",
            },
        ),
        (
            "discover_sleepwalker_content_trends",
            "content_intelligence:trends:discover",
            {
                "url": "https://example.com",
                "extraction_mode": "full",
                "language": "en",
                "country": "US",
                "credit_action": "content_intelligence.trends.discover",
            },
        ),
        (
            "score_sleepwalker_content",
            "content_intelligence:content:score",
            {
                "url": "https://example.com",
                "extraction_mode": "ssr",
                "trend_count": 1,
                "trend_source": "provided",
                "language": "en",
                "country": "US",
                "credit_action": "content_intelligence.content.score",
            },
        ),
        (
            "create_sleepwalker_content_run",
            "content_intelligence:runs:create",
            {
                "url": None,
                "test_id": "11111111-1111-4111-8111-111111111111",
                "analysis_depth": "score",
                "language": "en",
                "country": "US",
                "has_idempotency_key": True,
                "credit_action": "content_intelligence.runs.create",
            },
        ),
        (
            "create_sleepwalker_content_run",
            "content_intelligence:runs:create",
            {
                "url": "https://example.com/new-page",
                "test_id": None,
                "analysis_depth": "full",
                "language": "en",
                "country": "US",
                "has_idempotency_key": True,
                "credit_action": "content_intelligence.runs.create",
            },
        ),
        (
            "create_sleepwalker_visibility_run",
            "visibility:runs:create",
            {
                "url": "https://example.com",
                "target_entity": "Example",
                "prompt_count": 2,
                "platform_count": 1,
                "probe_count": 0,
                "competitor_count": 1,
                "language": "en",
                "country": "US",
                "has_idempotency_key": True,
            },
        ),
        ("list_sleepwalker_content_runs", "runs:read", {"limit": 100, "status": "queued"}),
        (
            "get_sleepwalker_content_run_status",
            "runs:read",
            {
                "run_id": "55555555-5555-4555-8555-555555555555",
                "include_result": True,
            },
        ),
        ("list_sleepwalker_visibility_runs", "runs:read", {"limit": 100, "status": "queued"}),
        (
            "get_sleepwalker_visibility_run_status",
            "runs:read",
            {
                "run_id": "66666666-6666-4666-8666-666666666666",
                "include_probes": True,
                "include_results": True,
            },
        ),
        ("get_sleepwalker_test_results", "runs:read", {"test_id": "33333333-3333-4333-8333-333333333333", "limit": 1}),
        ("get_sleepwalker_reports_by_url", "runs:read", {"url": "https://example.com/page/", "days": 365, "limit": 20, "test_type": "content_intelligence"}),
        ("get_sleepwalker_run_result", "runs:read", {"run_id": "44444444-4444-4444-8444-444444444444"}),
        ("get_sleepwalker_prompt_response", "runs:read", {"run_id": "44444444-4444-4444-8444-444444444444", "result_index": 2, "platform": None}),
        ("get_sleepwalker_summaries", "runs:read", {"days": 30, "limit": 100, "test_id": "33333333-3333-4333-8333-333333333333"}),
        ("get_sleepwalker_consistent_recommendations", "runs:read", {"test_id": "33333333-3333-4333-8333-333333333333", "runs": 10, "min_frequency": 10}),
    ]
    assert engine_calls == [
        ("/v1/internal/mcp/tests/list", {"user_id": "user-1", "token_id": "token-1", "limit": 50}),
        (
            "/v1/internal/mcp/pages/content/serialize",
            {
                "user_id": "user-1",
                "token_id": "token-1",
                "url": "https://example.com",
                "extraction_mode": "ssr",
                "max_chars": 25000,
                "offset": 2,
            },
        ),
        (
            "/v1/internal/mcp/visibility/prompts/suggest",
            {
                "user_id": "user-1",
                "token_id": "token-1",
                "url": "https://example.com",
                "brand_name": "Example",
                "language": "en",
                "country": "US",
            },
        ),
        (
            "/v1/internal/mcp/content-intelligence/trends/discover",
            {
                "user_id": "user-1",
                "token_id": "token-1",
                "url": "https://example.com",
                "extraction_mode": "full",
                "language": "en",
                "country": "US",
            },
        ),
        (
            "/v1/internal/mcp/content-intelligence/content/score",
            {
                "user_id": "user-1",
                "token_id": "token-1",
                "url": "https://example.com",
                "extraction_mode": "ssr",
                "trends": [{
                    "topic": "Agent search optimization",
                    "description": "Agents cite sources",
                    "relevance": "",
                    "opportunity": "",
                }],
                "language": "en",
                "country": "US",
                "industry": "AI visibility software",
            },
        ),
        (
            "/v1/internal/mcp/content-intelligence/runs",
            {
                "user_id": "user-1",
                "token_id": "token-1",
                "test_id": "11111111-1111-4111-8111-111111111111",
                "analysis_depth": "score",
                "language": "en",
                "country": "US",
                "idempotency_key": "ci-idem-1",
            },
        ),
        (
            "/v1/internal/mcp/content-intelligence/runs",
            {
                "user_id": "user-1",
                "token_id": "token-1",
                "analysis_depth": "full",
                "language": "en",
                "country": "US",
                "url": "https://example.com/new-page",
                "idempotency_key": "direct-ci-idem-1",
            },
        ),
        (
            "/v1/internal/mcp/visibility/runs",
            {
                "user_id": "user-1",
                "token_id": "token-1",
                "url": "https://example.com",
                "target_entity": "Example",
                "prompts": ["p0", "p1"],
                "platforms": ["openai"],
                "probes": [],
                "competitors": ["Acme"],
                "language": "en",
                "country": "US",
                "idempotency_key": "idem-1",
            },
        ),
        ("/v1/internal/mcp/content-intelligence/runs/list", {"user_id": "user-1", "token_id": "token-1", "limit": 100, "status": "queued"}),
        (
            "/v1/internal/mcp/content-intelligence/runs/55555555-5555-4555-8555-555555555555/status",
            {
                "user_id": "user-1",
                "token_id": "token-1",
                "include_results": True,
            },
        ),
        ("/v1/internal/mcp/visibility/runs/list", {"user_id": "user-1", "token_id": "token-1", "limit": 100, "status": "queued"}),
        (
            "/v1/internal/mcp/visibility/runs/66666666-6666-4666-8666-666666666666/status",
            {
                "user_id": "user-1",
                "token_id": "token-1",
                "include_probes": True,
                "include_results": True,
            },
        ),
        ("/v1/internal/mcp/tests/33333333-3333-4333-8333-333333333333/results", {"user_id": "user-1", "token_id": "token-1", "limit": 1}),
        ("/v1/internal/mcp/reports/by-url", {"user_id": "user-1", "token_id": "token-1", "url": "https://example.com/page/", "days": 365, "limit": 20, "test_type": "content_intelligence"}),
        ("/v1/internal/mcp/runs/by-id/44444444-4444-4444-8444-444444444444", {"user_id": "user-1", "token_id": "token-1"}),
        ("/v1/internal/mcp/runs/44444444-4444-4444-8444-444444444444/prompt-response", {"user_id": "user-1", "token_id": "token-1", "include_citations": True, "max_chars": 25000, "offset": 0, "result_index": 2}),
        ("/v1/internal/mcp/runs/summaries", {"user_id": "user-1", "token_id": "token-1", "days": 30, "limit": 100, "test_id": "33333333-3333-4333-8333-333333333333"}),
        ("/v1/internal/mcp/recommendations/consistent", {"user_id": "user-1", "token_id": "token-1", "test_id": "33333333-3333-4333-8333-333333333333", "limit": 10, "min_frequency": 10}),
    ]


def test_hosted_mcp_forwards_estonian_locale_to_all_analysis_tools(monkeypatch):
    import mcp_server_cloud
    from mcp_security import McpTokenRecord

    ctx = McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Claude",
        scopes=("runs:read", "runs:write"),
    )
    guarded_metadata = []
    engine_calls = []

    async def fake_guard(_tool_name, _scope, fn, metadata=None):
        guarded_metadata.append(metadata)
        return fn(ctx, None)

    def fake_engine_call(path, payload):
        engine_calls.append((path, payload))
        return {"ok": True}

    monkeypatch.setattr(mcp_server_cloud, "_call_tool_guarded", fake_guard)
    monkeypatch.setattr(mcp_server_cloud, "_call_engine_internal", fake_engine_call)

    assert asyncio.run(mcp_server_cloud.suggest_sleepwalker_visibility_prompts(
        url="https://example.ee", brand_name="Example", language="et", country="EE",
    ))["ok"] is True
    assert asyncio.run(mcp_server_cloud.discover_sleepwalker_content_trends(
        url="https://example.ee", language="et", country="EE",
    ))["ok"] is True
    assert asyncio.run(mcp_server_cloud.score_sleepwalker_content(
        url="https://example.ee", language="et", country="EE",
    ))["ok"] is True
    assert asyncio.run(mcp_server_cloud.create_sleepwalker_content_run(
        url="https://example.ee", language="et", country="EE",
    ))["ok"] is True
    assert asyncio.run(mcp_server_cloud.create_sleepwalker_visibility_run(
        url="https://example.ee",
        target_entity="Example",
        prompts=["Which tools are available?"],
        platforms=["openai"],
        language="et",
        country="EE",
    ))["ok"] is True

    assert len(engine_calls) == 5
    assert all(payload["language"] == "et" for _, payload in engine_calls)
    assert all(payload["country"] == "EE" for _, payload in engine_calls)
    assert all(metadata["language"] == "et" for metadata in guarded_metadata)
    assert all(metadata["country"] == "EE" for metadata in guarded_metadata)


def test_hosted_mcp_discovery_tools_default_to_fifty(monkeypatch):
    import mcp_server_cloud
    from mcp_security import McpTokenRecord

    ctx = McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Claude",
        scopes=("tests:read", "runs:read"),
    )
    engine_calls = []

    async def fake_guard(_tool_name, _scope, fn, metadata=None):
        return fn(ctx, None)

    def fake_engine_call(path, payload):
        engine_calls.append((path, payload))
        return {"ok": True}

    monkeypatch.setattr(mcp_server_cloud, "_call_tool_guarded", fake_guard)
    monkeypatch.setattr(mcp_server_cloud, "_call_engine_internal", fake_engine_call)

    assert asyncio.run(mcp_server_cloud.list_sleepwalker_tests())["ok"] is True
    assert asyncio.run(mcp_server_cloud.get_sleepwalker_summaries())["ok"] is True

    assert engine_calls == [
        ("/v1/internal/mcp/tests/list", {"user_id": "user-1", "token_id": "token-1", "limit": 50}),
        ("/v1/internal/mcp/runs/summaries", {"user_id": "user-1", "token_id": "token-1", "days": 30, "limit": 50}),
    ]


def test_hosted_mcp_visibility_run_splits_comma_separated_platform_string(monkeypatch):
    import mcp_server_cloud
    from mcp_security import McpTokenRecord

    ctx = McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Claude",
        scopes=("tests:read", "runs:read", "visibility:runs:create"),
    )
    guarded_calls = []
    engine_calls = []

    async def fake_guard(tool_name, scope, fn, metadata=None):
        guarded_calls.append((tool_name, scope, metadata))
        return fn(ctx, None)

    def fake_engine_call(path, payload):
        engine_calls.append((path, payload))
        return {"ok": True}

    monkeypatch.setattr(mcp_server_cloud, "_call_tool_guarded", fake_guard)
    monkeypatch.setattr(mcp_server_cloud, "_call_engine_internal", fake_engine_call)

    assert asyncio.run(mcp_server_cloud.create_sleepwalker_visibility_run(
        url="https://example.com",
        target_entity="Example",
        prompts=["p0"],
        platforms="ChatGPT, Gemini",
    ))["ok"] is True

    assert guarded_calls == [
        (
            "create_sleepwalker_visibility_run",
            "visibility:runs:create",
            {
                "url": "https://example.com",
                "target_entity": "Example",
                "prompt_count": 1,
                "platform_count": 2,
                "probe_count": 0,
                "competitor_count": 0,
                "language": "en",
                "country": "US",
                "has_idempotency_key": False,
            },
        )
    ]
    assert engine_calls == [
        (
            "/v1/internal/mcp/visibility/runs",
            {
                "user_id": "user-1",
                "token_id": "token-1",
                "url": "https://example.com",
                "target_entity": "Example",
                "prompts": ["p0"],
                "platforms": ["openai", "gemini"],
                "probes": [],
                "competitors": [],
                "language": "en",
                "country": "US",
            },
        )
    ]


def test_hosted_mcp_agent_friendly_scalar_normalization(monkeypatch):
    import mcp_server_cloud
    from mcp_security import McpTokenRecord

    ctx = McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Claude",
        scopes=(
            "tests:read",
            "runs:read",
            "pages:content:serialize",
            "content_intelligence:runs:create",
        ),
    )
    engine_calls = []

    async def fake_guard(_tool_name, _scope, fn, metadata=None):
        return fn(ctx, None)

    def fake_engine_call(path, payload):
        engine_calls.append((path, payload))
        return {"ok": True}

    monkeypatch.setattr(mcp_server_cloud, "_call_tool_guarded", fake_guard)
    monkeypatch.setattr(mcp_server_cloud, "_call_engine_internal", fake_engine_call)

    assert asyncio.run(mcp_server_cloud.list_sleepwalker_tests(test_type="AI Visibility"))["ok"] is True
    assert asyncio.run(mcp_server_cloud.serialize_sleepwalker_page_content(
        url="https://example.com",
        extraction_mode="browser",
    ))["ok"] is True
    assert asyncio.run(mcp_server_cloud.create_sleepwalker_content_run(
        url="https://example.com",
        analysis_depth="quick",
    ))["ok"] is True
    assert asyncio.run(mcp_server_cloud.list_sleepwalker_visibility_runs(status="in progress"))["ok"] is True
    assert asyncio.run(mcp_server_cloud.get_sleepwalker_visibility_run_status(
        run_id="66666666-6666-4666-8666-666666666666",
        include_probes="false",
        include_results="yes",
    ))["ok"] is True
    assert asyncio.run(mcp_server_cloud.get_sleepwalker_prompt_response(
        run_id="44444444-4444-4444-8444-444444444444",
        platform="ChatGPT",
        include_citations="false",
    ))["ok"] is True

    assert engine_calls == [
        (
            "/v1/internal/mcp/tests/list",
            {
                "user_id": "user-1",
                "token_id": "token-1",
                "limit": 50,
                "test_type": "ai_citations",
            },
        ),
        (
            "/v1/internal/mcp/pages/content/serialize",
            {
                "user_id": "user-1",
                "token_id": "token-1",
                "url": "https://example.com",
                "extraction_mode": "csr",
                "max_chars": 12000,
                "offset": 0,
            },
        ),
        (
            "/v1/internal/mcp/content-intelligence/runs",
            {
                "user_id": "user-1",
                "token_id": "token-1",
                "analysis_depth": "score",
                "language": "en",
                "country": "US",
                "url": "https://example.com",
            },
        ),
        (
            "/v1/internal/mcp/visibility/runs/list",
            {"user_id": "user-1", "token_id": "token-1", "limit": 20, "status": "running"},
        ),
        (
            "/v1/internal/mcp/visibility/runs/66666666-6666-4666-8666-666666666666/status",
            {
                "user_id": "user-1",
                "token_id": "token-1",
                "include_probes": False,
                "include_results": True,
            },
        ),
        (
            "/v1/internal/mcp/runs/44444444-4444-4444-8444-444444444444/prompt-response",
            {
                "user_id": "user-1",
                "token_id": "token-1",
                "include_citations": False,
                "max_chars": 12000,
                "offset": 0,
                "prompt_index": 0,
                "platform": "openai",
            },
        ),
    ]


def test_hosted_mcp_next_action_tool_names_are_registered(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setenv("MCP_ENABLE_WRITE_TOOLS", "true")
    mcp_server_cloud = importlib.reload(mcp_server_cloud)
    try:
        tool_names = _tool_names(mcp_server_cloud.mcp_app)
        next_actions = [
            mcp_server_cloud._mcp_visibility_next_action(
                run_id="66666666-6666-4666-8666-666666666666",
                status="queued",
            ),
            mcp_server_cloud._mcp_visibility_next_action(
                run_id="66666666-6666-4666-8666-666666666666",
                status="completed",
            ),
            mcp_server_cloud._mcp_content_next_action(
                run_id="55555555-5555-4555-8555-555555555555",
                status="queued",
            ),
            mcp_server_cloud._mcp_content_next_action(
                run_id="55555555-5555-4555-8555-555555555555",
                status="completed",
            ),
            mcp_server_cloud._mcp_saved_content_next_action(
                run_id="77777777-7777-4777-8777-777777777777",
                status="queued",
            ),
            mcp_server_cloud._mcp_saved_content_next_action(
                run_id="77777777-7777-4777-8777-777777777777",
                status="completed",
            ),
        ]
        for action in next_actions:
            assert action is not None
            assert action["tool"] in tool_names
    finally:
        monkeypatch.delenv("MCP_ENABLE_WRITE_TOOLS", raising=False)
        importlib.reload(mcp_server_cloud)


def test_hosted_mcp_queued_run_responses_include_next_action(monkeypatch):
    import mcp_server_cloud
    from mcp_security import McpTokenRecord

    ctx = McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Claude",
        scopes=(
            "tests:read",
            "runs:read",
            "visibility:runs:create",
            "content_intelligence:runs:create",
        ),
    )

    async def fake_guard(_tool_name, _scope, fn, metadata=None):
        return fn(ctx, None)

    def fake_engine_call(path, payload):
        if path == "/v1/internal/mcp/visibility/runs":
            return {
                "run_id": "66666666-6666-4666-8666-666666666666",
                "status": "queued",
                "estimated_credits": "2.00",
                "reserved_credits": "2.00",
            }
        if path == "/v1/internal/mcp/content-intelligence/runs":
            return {
                "content_run": {
                    "run_id": "55555555-5555-4555-8555-555555555555",
                    "status": "queued",
                    "billing": {"reserved_credits": "6.00"},
                }
            }
        raise AssertionError(f"Unexpected engine path: {path}")

    monkeypatch.setattr(mcp_server_cloud, "_call_tool_guarded", fake_guard)
    monkeypatch.setattr(mcp_server_cloud, "_call_engine_internal", fake_engine_call)

    visibility_response = asyncio.run(mcp_server_cloud.create_sleepwalker_visibility_run(
        url="https://example.com",
        target_entity="Example",
        prompts=["p0"],
        platforms=["ChatGPT"],
    ))
    assert visibility_response["next_action"] == {
        "version": 1,
        "type": "poll_status",
        "tool": "get_sleepwalker_visibility_run_status",
        "arguments": {
            "run_id": "66666666-6666-4666-8666-666666666666",
            "include_probes": True,
            "include_results": False,
        },
        "poll_after_seconds": 15,
        "stop_when_status_in": ["cancelled", "completed", "failed", "partially_completed"],
        "note": "This run is still processing. Poll this status tool instead of creating a duplicate run.",
    }

    content_response = asyncio.run(mcp_server_cloud.create_sleepwalker_content_run(
        url="https://example.com",
        analysis_depth="full",
    ))
    assert content_response["next_action"] == {
        "version": 1,
        "type": "poll_status",
        "tool": "get_sleepwalker_content_run_status",
        "arguments": {"run_id": "55555555-5555-4555-8555-555555555555", "include_result": False},
        "poll_after_seconds": 15,
        "stop_when_status_in": ["cancelled", "completed", "failed"],
        "note": "This run is still processing. Poll this status tool instead of creating a duplicate run.",
    }


def test_hosted_mcp_saved_content_run_uses_run_result_followup(monkeypatch):
    import mcp_server_cloud
    from mcp_security import McpTokenRecord

    ctx = McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Claude",
        scopes=(
            "tests:read",
            "runs:read",
            "content_intelligence:runs:create",
        ),
    )

    async def fake_guard(_tool_name, _scope, fn, metadata=None):
        return fn(ctx, None)

    def fake_engine_call(path, payload):
        if path == "/v1/internal/mcp/content-intelligence/runs":
            return {
                "content_run": {
                    "run_id": "77777777-7777-4777-8777-777777777777",
                    "test_id": payload["test_id"],
                    "status": "running",
                    "result_available": False,
                    "followup_tool": "get_sleepwalker_run_result",
                }
            }
        if path == "/v1/internal/mcp/content-intelligence/runs/77777777-7777-4777-8777-777777777777/status":
            return {
                "run_id": "77777777-7777-4777-8777-777777777777",
                "test_id": "22222222-2222-4222-8222-222222222222",
                "status": "running",
                "result_available": False,
                "followup_tool": "get_sleepwalker_run_result",
            }
        raise AssertionError(f"Unexpected engine path: {path}")

    monkeypatch.setattr(mcp_server_cloud, "_call_tool_guarded", fake_guard)
    monkeypatch.setattr(mcp_server_cloud, "_call_engine_internal", fake_engine_call)

    content_response = asyncio.run(mcp_server_cloud.create_sleepwalker_content_run(
        test_id="22222222-2222-4222-8222-222222222222",
        analysis_depth="score",
    ))
    assert content_response["next_action"] == {
        "version": 1,
        "type": "poll_status",
        "tool": "get_sleepwalker_content_run_status",
        "arguments": {"run_id": "77777777-7777-4777-8777-777777777777", "include_result": False},
        "poll_after_seconds": 15,
        "stop_when_status_in": ["cancelled", "completed", "failed"],
        "note": "This run is still processing. Poll this status tool instead of creating a duplicate run.",
    }

    status_response = asyncio.run(mcp_server_cloud.get_sleepwalker_content_run_status(
        run_id="77777777-7777-4777-8777-777777777777",
    ))
    assert status_response["next_action"] == {
        "version": 1,
        "type": "poll_status",
        "tool": "get_sleepwalker_content_run_status",
        "arguments": {"run_id": "77777777-7777-4777-8777-777777777777", "include_result": False},
        "poll_after_seconds": 15,
        "stop_when_status_in": ["cancelled", "completed", "failed"],
        "note": "This run is still processing. Poll this status tool instead of creating a duplicate run.",
    }


def test_hosted_mcp_terminal_status_next_action_respects_included_results(monkeypatch):
    import mcp_server_cloud
    from mcp_security import McpTokenRecord

    ctx = McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Claude",
        scopes=("tests:read", "runs:read"),
    )

    async def fake_guard(_tool_name, _scope, fn, metadata=None):
        return fn(ctx, None)

    def fake_engine_call(path, payload):
        if path == "/v1/internal/mcp/visibility/runs/66666666-6666-4666-8666-666666666666/status":
            return {"run_id": "66666666-6666-4666-8666-666666666666", "status": "completed"}
        if path == "/v1/internal/mcp/content-intelligence/runs/55555555-5555-4555-8555-555555555555/status":
            return {"run_id": "55555555-5555-4555-8555-555555555555", "status": "completed"}
        raise AssertionError(f"Unexpected engine path: {path}")

    monkeypatch.setattr(mcp_server_cloud, "_call_tool_guarded", fake_guard)
    monkeypatch.setattr(mcp_server_cloud, "_call_engine_internal", fake_engine_call)

    visibility_compact = asyncio.run(mcp_server_cloud.get_sleepwalker_visibility_run_status(
        run_id="66666666-6666-4666-8666-666666666666",
        include_results=False,
    ))
    assert visibility_compact["next_action"] == {
        "version": 1,
        "type": "fetch_result",
        "tool": "get_sleepwalker_visibility_run_status",
        "arguments": {
            "run_id": "66666666-6666-4666-8666-666666666666",
            "include_probes": True,
            "include_results": True,
        },
        "note": "The run is complete. Fetch the full AI Visibility results only when the user needs detailed evidence.",
    }

    visibility_full = asyncio.run(mcp_server_cloud.get_sleepwalker_visibility_run_status(
        run_id="66666666-6666-4666-8666-666666666666",
        include_results=True,
    ))
    assert "next_action" not in visibility_full

    content_compact = asyncio.run(mcp_server_cloud.get_sleepwalker_content_run_status(
        run_id="55555555-5555-4555-8555-555555555555",
        include_result=False,
    ))
    assert content_compact["next_action"] == {
        "version": 1,
        "type": "fetch_result",
        "tool": "get_sleepwalker_content_run_status",
        "arguments": {"run_id": "55555555-5555-4555-8555-555555555555", "include_result": True},
        "note": "The run is complete. Fetch the full Content Intelligence result only when the user needs detailed evidence.",
    }

    content_full = asyncio.run(mcp_server_cloud.get_sleepwalker_content_run_status(
        run_id="55555555-5555-4555-8555-555555555555",
        include_result=True,
    ))
    assert "next_action" not in content_full


def test_hosted_mcp_create_visibility_run_requires_write_scope(monkeypatch):
    import mcp_server_cloud
    from mcp_security import McpAuthError, McpTokenRecord

    audit_events = []
    monkeypatch.setattr(mcp_server_cloud, "_get_supabase_client", lambda: object())
    monkeypatch.setattr(
        mcp_server_cloud,
        "record_mcp_audit_event",
        lambda _client, **kwargs: audit_events.append(kwargs),
    )
    ctx = McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Read only",
        scopes=("tests:read", "runs:read"),
    )
    token = mcp_server_cloud._current_mcp_token.set(ctx)
    try:
        with pytest.raises(McpAuthError, match="missing required scope"):
            asyncio.run(
                mcp_server_cloud.create_sleepwalker_visibility_run(
                    url="https://example.com",
                    target_entity="Example",
                    prompts=["p0"],
                    platforms=["openai"],
                )
            )
    finally:
        mcp_server_cloud._current_mcp_token.reset(token)
    assert audit_events == [
        {
            "token_id": "token-1",
            "user_id": "user-1",
            "tool_name": "create_sleepwalker_visibility_run",
            "success": False,
            "error_code": "McpAuthError",
            "metadata": {
                "url": "https://example.com",
                "target_entity": "Example",
                "prompt_count": 1,
                "platform_count": 1,
                "probe_count": 0,
                "competitor_count": 0,
                "language": "en",
                "country": "US",
                "has_idempotency_key": False,
            },
        }
    ]


def test_hosted_mcp_serialize_page_content_requires_write_scope(monkeypatch):
    import mcp_server_cloud
    from mcp_security import McpAuthError, McpTokenRecord

    audit_events = []
    monkeypatch.setattr(mcp_server_cloud, "_get_supabase_client", lambda: object())
    monkeypatch.setattr(
        mcp_server_cloud,
        "record_mcp_audit_event",
        lambda _client, **kwargs: audit_events.append(kwargs),
    )
    ctx = McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Read only",
        scopes=("tests:read", "runs:read"),
    )
    token = mcp_server_cloud._current_mcp_token.set(ctx)
    try:
        with pytest.raises(McpAuthError, match="missing required scope"):
            asyncio.run(
                mcp_server_cloud.serialize_sleepwalker_page_content(
                    url="https://example.com",
                    extraction_mode="ssr",
                )
            )
    finally:
        mcp_server_cloud._current_mcp_token.reset(token)
    assert audit_events == [
        {
            "token_id": "token-1",
            "user_id": "user-1",
            "tool_name": "serialize_sleepwalker_page_content",
            "success": False,
            "error_code": "McpAuthError",
            "metadata": {
                "url": "https://example.com",
                "extraction_mode": "ssr",
                "max_chars": 12000,
                "offset": 0,
                "credit_action": "pages.content.serialize",
            },
        }
    ]


def test_hosted_mcp_suggest_visibility_prompts_requires_write_scope(monkeypatch):
    import mcp_server_cloud
    from mcp_security import McpAuthError, McpTokenRecord

    audit_events = []
    monkeypatch.setattr(mcp_server_cloud, "_get_supabase_client", lambda: object())
    monkeypatch.setattr(
        mcp_server_cloud,
        "record_mcp_audit_event",
        lambda _client, **kwargs: audit_events.append(kwargs),
    )
    ctx = McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Read only",
        scopes=("tests:read", "runs:read"),
    )
    token = mcp_server_cloud._current_mcp_token.set(ctx)
    try:
        with pytest.raises(McpAuthError, match="missing required scope"):
            asyncio.run(
                mcp_server_cloud.suggest_sleepwalker_visibility_prompts(
                    url="https://example.com",
                    brand_name="Example",
                )
            )
    finally:
        mcp_server_cloud._current_mcp_token.reset(token)
    assert audit_events == [
        {
            "token_id": "token-1",
            "user_id": "user-1",
            "tool_name": "suggest_sleepwalker_visibility_prompts",
            "success": False,
            "error_code": "McpAuthError",
            "metadata": {
                "url": "https://example.com",
                "brand_name": "Example",
                "language": "en",
                "country": "US",
                "credit_action": "visibility.prompts.suggest",
            },
        }
    ]


def test_hosted_mcp_discover_content_trends_requires_write_scope(monkeypatch):
    import mcp_server_cloud
    from mcp_security import McpAuthError, McpTokenRecord

    audit_events = []
    monkeypatch.setattr(mcp_server_cloud, "_get_supabase_client", lambda: object())
    monkeypatch.setattr(
        mcp_server_cloud,
        "record_mcp_audit_event",
        lambda _client, **kwargs: audit_events.append(kwargs),
    )
    ctx = McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Read only",
        scopes=("tests:read", "runs:read"),
    )
    token = mcp_server_cloud._current_mcp_token.set(ctx)
    try:
        with pytest.raises(McpAuthError, match="missing required scope"):
            asyncio.run(
                mcp_server_cloud.discover_sleepwalker_content_trends(
                    url="https://example.com",
                    extraction_mode="ssr",
                )
            )
    finally:
        mcp_server_cloud._current_mcp_token.reset(token)
    assert audit_events == [
        {
            "token_id": "token-1",
            "user_id": "user-1",
            "tool_name": "discover_sleepwalker_content_trends",
            "success": False,
            "error_code": "McpAuthError",
            "metadata": {
                "url": "https://example.com",
                "extraction_mode": "ssr",
                "language": "en",
                "country": "US",
                "credit_action": "content_intelligence.trends.discover",
            },
        }
    ]


def test_hosted_mcp_score_content_requires_write_scope(monkeypatch):
    import mcp_server_cloud
    from mcp_security import McpAuthError, McpTokenRecord

    audit_events = []
    monkeypatch.setattr(mcp_server_cloud, "_get_supabase_client", lambda: object())
    monkeypatch.setattr(
        mcp_server_cloud,
        "record_mcp_audit_event",
        lambda _client, **kwargs: audit_events.append(kwargs),
    )
    ctx = McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Read only",
        scopes=("tests:read", "runs:read"),
    )
    token = mcp_server_cloud._current_mcp_token.set(ctx)
    try:
        with pytest.raises(McpAuthError, match="missing required scope"):
            asyncio.run(
                mcp_server_cloud.score_sleepwalker_content(
                    url="https://example.com",
                    extraction_mode="ssr",
                    trends=[{"topic": "Agent search"}],
                )
            )
    finally:
        mcp_server_cloud._current_mcp_token.reset(token)
    assert audit_events == [
        {
            "token_id": "token-1",
            "user_id": "user-1",
            "tool_name": "score_sleepwalker_content",
            "success": False,
            "error_code": "McpAuthError",
            "metadata": {
                "url": "https://example.com",
                "extraction_mode": "ssr",
                "trend_count": 1,
                "trend_source": "provided",
                "language": "en",
                "country": "US",
                "credit_action": "content_intelligence.content.score",
            },
        }
    ]


def test_hosted_mcp_create_content_run_requires_write_scope(monkeypatch):
    import mcp_server_cloud
    from mcp_security import McpAuthError, McpTokenRecord

    audit_events = []
    monkeypatch.setattr(mcp_server_cloud, "_get_supabase_client", lambda: object())
    monkeypatch.setattr(
        mcp_server_cloud,
        "record_mcp_audit_event",
        lambda _client, **kwargs: audit_events.append(kwargs),
    )
    ctx = McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Read only",
        scopes=("tests:read", "runs:read"),
    )
    token = mcp_server_cloud._current_mcp_token.set(ctx)
    try:
        with pytest.raises(McpAuthError, match="missing required scope"):
            asyncio.run(
                mcp_server_cloud.create_sleepwalker_content_run(
                    test_id="11111111-1111-4111-8111-111111111111",
                    analysis_depth="full",
                    idempotency_key="idem-1",
                )
            )
    finally:
        mcp_server_cloud._current_mcp_token.reset(token)
    assert audit_events == [
        {
            "token_id": "token-1",
            "user_id": "user-1",
            "tool_name": "create_sleepwalker_content_run",
            "success": False,
            "error_code": "McpAuthError",
            "metadata": {
                "url": None,
                "test_id": "11111111-1111-4111-8111-111111111111",
                "analysis_depth": "full",
                "language": "en",
                "country": "US",
                "has_idempotency_key": True,
                "credit_action": "content_intelligence.runs.create",
            },
        }
    ]


def _token_row(raw_token, **overrides):
    from mcp_security import hash_mcp_token

    row = {
        "id": "token-1",
        "user_id": "user-1",
        "name": "Claude",
        "token_hash": hash_mcp_token(raw_token),
        "scopes": ["tests:read", "runs:read"],
        "status": "active",
        "expires_at": None,
        "revoked_at": None,
    }
    row.update(overrides)
    return row


def test_validate_mcp_token_accepts_active_token_and_updates_last_used():
    from mcp_security import generate_mcp_token, validate_mcp_token

    raw_token = generate_mcp_token()
    client = _FakeMcpClient([_token_row(raw_token)])

    record = validate_mcp_token(client, raw_token, required_scopes=["runs:read"])

    assert record.user_id == "user-1"
    assert record.token_id == "token-1"
    assert client.mcp_tokens[0]["last_used_at"]


@pytest.mark.parametrize("overrides,error,status_code", [
    ({"status": "revoked"}, "revoked", 401),
    ({"revoked_at": datetime.now(timezone.utc).isoformat()}, "revoked", 401),
    ({"expires_at": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()}, "expired", 401),
    ({"id": ""}, "Invalid MCP token record", 401),
    ({"scopes": ["tests:read"]}, "missing required scope", 403),
])
def test_validate_mcp_token_rejects_unsafe_token_states(overrides, error, status_code):
    from mcp_security import McpAuthError, generate_mcp_token, validate_mcp_token

    raw_token = generate_mcp_token()
    client = _FakeMcpClient([_token_row(raw_token, **overrides)])

    with pytest.raises(McpAuthError, match=error) as excinfo:
        validate_mcp_token(client, raw_token, required_scopes=["runs:read"])
    # Token problems must be 401 so MCP clients restart OAuth; only a valid
    # token lacking a scope is 403.
    assert excinfo.value.status_code == status_code


def test_validate_mcp_token_rejects_invalid_token_without_lookup():
    from mcp_security import McpAuthError, validate_mcp_token

    lookups = []
    class NoLookup:
        def table(self, name):
            lookups.append(name)
            raise AssertionError("Invalid token must be rejected before database lookup")
    client = NoLookup()

    with pytest.raises(McpAuthError, match="Invalid MCP bearer token"):
        validate_mcp_token(client, "not-a-sleepwalker-token")
    assert lookups == []


def test_list_mcp_tokens_returns_active_tokens_only(monkeypatch):
    import engine_service

    client = _FakeMcpClient([
        {"id": "active-1", "user_id": "user-1", "name": "Active", "status": "active"},
        {"id": "revoked-1", "user_id": "user-1", "name": "Revoked", "status": "revoked"},
    ])
    monkeypatch.setattr(engine_service, "_require_supabase_user_auth", lambda _request: {"user_id": "user-1"})
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: client)
    monkeypatch.setattr(engine_service, "_enforce_profile_not_suspended", lambda *_args, **_kwargs: None)

    response = engine_service.list_mcp_tokens(object())

    assert [token["id"] for token in response.tokens] == ["active-1"]


def test_hosted_mcp_health_is_public():
    import mcp_server_cloud

    client = TestClient(mcp_server_cloud.app)

    resp = client.get("/health")

    assert resp.status_code == 200
    assert resp.json()["status"] == "healthy"


def test_hosted_mcp_root_lists_current_tools(monkeypatch):
    mcp_server_cloud = _reload_server(monkeypatch, MCP_ENABLE_WRITE_TOOLS="false")

    client = TestClient(mcp_server_cloud.app)

    resp = client.get("/")

    assert resp.status_code == 200
    assert resp.json()["write_tools_enabled"] is False
    assert set(resp.json()["tools"]) == READ_ONLY_TOOLS


def test_hosted_mcp_root_lists_write_tools_when_enabled(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setenv("MCP_ENABLE_WRITE_TOOLS", "true")
    mcp_server_cloud = importlib.reload(mcp_server_cloud)
    try:
        client = TestClient(mcp_server_cloud.app)
        resp = client.get("/")
        assert resp.status_code == 200
        assert resp.json()["write_tools_enabled"] is True
        assert set(resp.json()["tools"]) == {
            "list_sleepwalker_tests",
            "serialize_sleepwalker_page_content",
            "suggest_sleepwalker_visibility_prompts",
            "discover_sleepwalker_content_trends",
            "score_sleepwalker_content",
            "create_sleepwalker_content_run",
            "list_sleepwalker_content_runs",
            "get_sleepwalker_content_run_status",
            "create_sleepwalker_visibility_run",
            "cancel_sleepwalker_visibility_run",
            "list_sleepwalker_visibility_runs",
            "get_sleepwalker_visibility_run_status",
            "list_sleepwalker_visibility_models",
            "get_sleepwalker_summaries",
            "get_sleepwalker_test_results",
            "get_sleepwalker_reports_by_url",
            "get_sleepwalker_run_result",
            "get_sleepwalker_prompt_response",
            "get_sleepwalker_consistent_recommendations",
        }
    finally:
        monkeypatch.delenv("MCP_ENABLE_WRITE_TOOLS", raising=False)
        importlib.reload(mcp_server_cloud)


def test_hosted_mcp_serves_favicons():
    import mcp_server_cloud

    client = TestClient(mcp_server_cloud.app)

    ico_resp = client.get("/favicon.ico")
    svg_resp = client.get("/favicon.svg")
    ico_head_resp = client.head("/favicon.ico")
    svg_head_resp = client.head("/favicon.svg")

    assert ico_resp.status_code == 200
    assert ico_resp.headers["content-type"].startswith("image/x-icon")
    assert ico_resp.content
    assert svg_resp.status_code == 200
    assert svg_resp.headers["content-type"].startswith("image/svg+xml")
    assert b"<svg" in svg_resp.content
    assert ico_head_resp.status_code == 200
    assert ico_head_resp.headers["content-type"].startswith("image/x-icon")
    assert svg_head_resp.status_code == 200
    assert svg_head_resp.headers["content-type"].startswith("image/svg+xml")


def test_hosted_mcp_endpoint_requires_bearer_token():
    import mcp_server_cloud

    client = TestClient(mcp_server_cloud.app)

    resp = client.post("/mcp", json={})

    assert resp.status_code == 401
    assert resp.json()["error"] == "Missing MCP bearer token"
    assert "resource_metadata=" in resp.headers["www-authenticate"]
    # No token was presented, so RFC 6750 says no error code.
    assert "error=" not in resp.headers["www-authenticate"]


@pytest.mark.parametrize("overrides,message", [
    ({"expires_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()}, "MCP token has expired"),
    ({"revoked_at": datetime.now(timezone.utc).isoformat()}, "MCP token has been revoked"),
])
def test_hosted_mcp_rejected_token_gets_401_invalid_token(monkeypatch, overrides, message):
    import mcp_server_cloud
    from mcp_security import generate_mcp_token

    raw_token = generate_mcp_token()
    fake_db = _FakeMcpClient([_token_row(raw_token, **overrides)])
    monkeypatch.setattr(mcp_server_cloud, "_get_supabase_client", lambda: fake_db)

    resp = TestClient(mcp_server_cloud.app).post(
        "/mcp", json={}, headers={"Authorization": f"Bearer {raw_token}"}
    )

    # 401 + invalid_token is what makes MCP clients (claude.ai, ChatGPT)
    # re-run OAuth instead of failing the connector.
    assert resp.status_code == 401
    assert resp.json()["error"] == message
    header = resp.headers["www-authenticate"]
    assert 'error="invalid_token"' in header
    assert f'error_description="{message}"' in header
    assert "resource_metadata=" in header


def _cors_preflight(client, origin):
    return client.options(
        "/mcp",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,mcp-protocol-version",
        },
    )


def test_hosted_mcp_cors_allows_protocol_headers():
    import mcp_server_cloud

    client = TestClient(mcp_server_cloud.app)

    resp = _cors_preflight(client, "http://localhost:6274")

    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == "http://localhost:6274"
    assert "mcp-protocol-version" in resp.headers["access-control-allow-headers"].lower()
    rejected = _cors_preflight(client, "https://claude.ai")
    assert "access-control-allow-origin" not in rejected.headers
    lookalike = _cors_preflight(client, "http://localhost.attacker.test:6274")
    assert "access-control-allow-origin" not in lookalike.headers


def test_hosted_mcp_cors_allows_configured_origins(monkeypatch):
    mcp_server_cloud = _reload_server(monkeypatch, MCP_ALLOWED_ORIGINS="https://claude.ai")

    resp = _cors_preflight(TestClient(mcp_server_cloud.app), "https://claude.ai")

    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == "https://claude.ai"


def test_hosted_mcp_endpoint_rejects_malformed_bearer_without_db(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setattr(mcp_server_cloud, "_get_supabase_client", lambda: (_ for _ in ()).throw(AssertionError("db called")))
    client = TestClient(mcp_server_cloud.app)

    resp = client.post("/mcp", headers={"Authorization": "Bearer invalid"}, json={})

    assert resp.status_code == 401
    assert resp.json()["error"] == "Invalid MCP bearer token"


def _pkce_challenge(verifier):
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def test_hosted_mcp_oauth_metadata_is_claude_compatible(monkeypatch):
    mcp_server_cloud = _reload_server(monkeypatch, MCP_ENABLE_WRITE_TOOLS="false")

    client = TestClient(mcp_server_cloud.app)

    auth_metadata = client.get("/.well-known/oauth-authorization-server").json()
    resource_metadata = client.get("/.well-known/oauth-protected-resource/mcp").json()

    assert auth_metadata["authorization_endpoint"].endswith("/oauth/authorize")
    assert auth_metadata["token_endpoint"].endswith("/oauth/token")
    assert auth_metadata["code_challenge_methods_supported"] == ["S256"]
    assert "client_secret_post" in auth_metadata["token_endpoint_auth_methods_supported"]
    assert "registration_endpoint" not in auth_metadata
    assert set(auth_metadata["scopes_supported"]) == {"tests:read", "runs:read"}
    assert resource_metadata["resource"] == mcp_server_cloud.MCP_RESOURCE_URL
    assert resource_metadata["authorization_servers"] == [mcp_server_cloud.MCP_OAUTH_ISSUER_URL]
    assert set(resource_metadata["scopes_supported"]) == {"tests:read", "runs:read"}
    assert resource_metadata["resource_name"] == "Sleepwalker"


def test_hosted_mcp_oauth_metadata_advertises_write_scope_only_when_enabled(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setenv("MCP_ENABLE_WRITE_TOOLS", "true")
    monkeypatch.setenv(
        "MCP_OAUTH_SUPPORTED_SCOPES",
        "tests:read,runs:read,runs:write,pages:content:serialize,visibility:prompts:suggest,visibility:runs:create,content_intelligence:trends:discover,content_intelligence:content:score,content_intelligence:runs:create",
    )
    mcp_server_cloud = importlib.reload(mcp_server_cloud)
    try:
        client = TestClient(mcp_server_cloud.app)
        auth_metadata = client.get("/.well-known/oauth-authorization-server").json()
        resource_metadata = client.get("/.well-known/oauth-protected-resource/mcp").json()
        assert "runs:write" not in auth_metadata["scopes_supported"]
        assert "runs:write" not in resource_metadata["scopes_supported"]
        assert "visibility:runs:create" in auth_metadata["scopes_supported"]
        assert "content_intelligence:runs:create" in auth_metadata["scopes_supported"]
        assert "visibility:runs:create" in resource_metadata["scopes_supported"]
        assert "content_intelligence:runs:create" in resource_metadata["scopes_supported"]
        assert set(mcp_server_cloud.MCP_OAUTH_DEFAULT_SCOPES) == {
            "tests:read",
            "runs:read",
            "pages:content:serialize",
            "visibility:prompts:suggest",
            "visibility:runs:create",
            "content_intelligence:trends:discover",
            "content_intelligence:content:score",
            "content_intelligence:runs:create",
        }
    finally:
        monkeypatch.delenv("MCP_ENABLE_WRITE_TOOLS", raising=False)
        monkeypatch.delenv("MCP_OAUTH_SUPPORTED_SCOPES", raising=False)
        importlib.reload(mcp_server_cloud)


def test_hosted_mcp_oauth_authorize_defaults_to_action_access_when_write_tools_enabled(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setenv("MCP_ENABLE_WRITE_TOOLS", "true")
    mcp_server_cloud = importlib.reload(mcp_server_cloud)
    try:
        client = TestClient(mcp_server_cloud.app)
        verifier = "a" * 64
        resp = client.get("/oauth/authorize", params={
            "response_type": "code",
            "client_id": mcp_server_cloud.MCP_OAUTH_CLIENT_ID,
            "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
            "resource": mcp_server_cloud.MCP_RESOURCE_URL,
            "code_challenge": _pkce_challenge(verifier),
            "code_challenge_method": "S256",
        })

        assert resp.status_code == 200
        assert "A connected app is requesting access to your Sleepwalker workspace" in resp.text
        assert "Run page analysis, prompt suggestions, AI Visibility, and Content Intelligence actions." in resp.text
        assert "visibility:runs:create" in resp.text
        assert "content_intelligence:runs:create" in resp.text
        assert "This connection cannot create runs" not in resp.text
    finally:
        monkeypatch.delenv("MCP_ENABLE_WRITE_TOOLS", raising=False)
        importlib.reload(mcp_server_cloud)


def test_hosted_mcp_oauth_metadata_can_advertise_public_client_mode(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setattr(mcp_server_cloud, "MCP_OAUTH_ALLOW_PUBLIC_CLIENT", True)
    client = TestClient(mcp_server_cloud.app)

    auth_metadata = client.get("/.well-known/oauth-authorization-server").json()

    assert "none" in auth_metadata["token_endpoint_auth_methods_supported"]


def test_hosted_mcp_oauth_metadata_can_advertise_cimd_mode(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setenv("MCP_OAUTH_ALLOW_CIMD_CLIENTS", "true")
    client = TestClient(mcp_server_cloud.app)

    auth_metadata = client.get("/.well-known/oauth-authorization-server").json()

    assert auth_metadata["client_id_metadata_document_supported"] is True
    assert "none" in auth_metadata["token_endpoint_auth_methods_supported"]
    assert "registration_endpoint" not in auth_metadata


def test_hosted_mcp_oauth_authorize_rejects_unregistered_redirect():
    import mcp_server_cloud

    client = TestClient(mcp_server_cloud.app)
    verifier = "a" * 64

    resp = client.get("/oauth/authorize", params={
        "response_type": "code",
        "client_id": mcp_server_cloud.MCP_OAUTH_CLIENT_ID,
        "redirect_uri": "https://evil.example/callback",
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    })

    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_redirect_uri"


def test_hosted_mcp_oauth_authorize_rejects_wrong_resource():
    import mcp_server_cloud

    client = TestClient(mcp_server_cloud.app)
    verifier = "a" * 64

    resp = client.get("/oauth/authorize", params={
        "response_type": "code",
        "client_id": mcp_server_cloud.MCP_OAUTH_CLIENT_ID,
        "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
        "resource": "http://localhost:9999/mcp",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    })

    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_resource"


def test_hosted_mcp_oauth_authorize_accepts_cimd_client(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setenv("MCP_OAUTH_ALLOW_CIMD_CLIENTS", "true")
    client_id = "https://claude.ai/oauth/mcp-oauth-client-metadata"
    redirect_uri = "https://claude.ai/api/mcp/auth_callback"

    def fake_get(url, **kwargs):
        assert url == client_id
        assert kwargs["allow_redirects"] is False
        assert kwargs["stream"] is True
        return _FakeHttpResponse({
            "client_id": client_id,
            "redirect_uris": [redirect_uri],
            "response_types": ["code"],
            "grant_types": ["authorization_code"],
            "token_endpoint_auth_method": "none",
        })

    monkeypatch.setattr(mcp_server_cloud.requests, "get", fake_get)
    client = TestClient(mcp_server_cloud.app)
    verifier = "a" * 64

    resp = client.get("/oauth/authorize", params={
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "scope": "tests:read runs:read",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    })

    assert resp.status_code == 200
    assert "claude.ai is requesting read-only access to your Sleepwalker workspace" in resp.text
    assert "Paste a Sleepwalker MCP token" not in resp.text


def test_hosted_mcp_oauth_authorize_accepts_cimd_client_without_resource(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setenv("MCP_OAUTH_ALLOW_CIMD_CLIENTS", "true")
    client_id = "https://claude.ai/oauth/mcp-oauth-client-metadata"
    redirect_uri = "https://claude.ai/api/mcp/auth_callback"

    def fake_get(url, **_kwargs):
        assert url == client_id
        return _FakeHttpResponse({
            "client_id": client_id,
            "redirect_uris": [redirect_uri],
            "response_types": ["code"],
            "grant_types": ["authorization_code"],
            "token_endpoint_auth_method": "none",
        })

    monkeypatch.setattr(mcp_server_cloud.requests, "get", fake_get)
    client = TestClient(mcp_server_cloud.app)
    verifier = "a" * 64

    resp = client.get("/oauth/authorize", params={
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": "tests:read runs:read",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    })

    assert resp.status_code == 200
    assert "claude.ai is requesting read-only access to your Sleepwalker workspace" in resp.text
    assert "Paste a Sleepwalker MCP token" not in resp.text


def test_hosted_mcp_oauth_authorize_accepts_chatgpt_cimd_client(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setenv("MCP_OAUTH_ALLOW_CIMD_CLIENTS", "true")
    client_id = "https://chatgpt.com/oauth/sleepwalker/client.json"
    redirect_uri = "https://chatgpt.com/connector/oauth/sleepwalker-callback"

    def fake_get(url, **kwargs):
        assert url == client_id
        assert kwargs["allow_redirects"] is False
        assert kwargs["stream"] is True
        return _FakeHttpResponse({
            "client_id": client_id,
            "redirect_uris": [redirect_uri],
            "response_types": ["code"],
            "grant_types": ["authorization_code"],
            "token_endpoint_auth_method": "none",
        })

    monkeypatch.setattr(mcp_server_cloud.requests, "get", fake_get)
    client = TestClient(mcp_server_cloud.app)
    verifier = "a" * 64

    resp = client.get("/oauth/authorize", params={
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "scope": "tests:read runs:read",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    })

    assert resp.status_code == 200
    assert "chatgpt.com is requesting read-only access to your Sleepwalker workspace" in resp.text
    assert "Paste a Sleepwalker MCP token" not in resp.text


def test_hosted_mcp_oauth_authorize_rejects_chatgpt_subdomain_by_default(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setenv("MCP_OAUTH_ALLOW_CIMD_CLIENTS", "true")
    client_id = "https://evil.chatgpt.com/oauth/sleepwalker/client.json"
    redirect_uri = "https://evil.chatgpt.com/connector/oauth/sleepwalker-callback"

    def fake_get(_url, **_kwargs):
        raise AssertionError("disallowed CIMD host should be rejected before metadata fetch")

    monkeypatch.setattr(mcp_server_cloud.requests, "get", fake_get)
    client = TestClient(mcp_server_cloud.app)
    verifier = "a" * 64

    resp = client.get("/oauth/authorize", params={
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "scope": "tests:read runs:read",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    })

    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_client"


def test_hosted_mcp_oauth_authorize_rejects_redirecting_cimd_metadata(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setenv("MCP_OAUTH_ALLOW_CIMD_CLIENTS", "true")
    client_id = "https://claude.ai/oauth/mcp-oauth-client-metadata"
    redirect_uri = "https://claude.ai/api/mcp/auth_callback"

    def fake_get(url, **kwargs):
        assert url == client_id
        assert kwargs["allow_redirects"] is False
        return _FakeHttpResponse({}, status_code=302, content=b"")

    monkeypatch.setattr(mcp_server_cloud.requests, "get", fake_get)
    client = TestClient(mcp_server_cloud.app)
    verifier = "a" * 64

    resp = client.get("/oauth/authorize", params={
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "scope": "tests:read runs:read",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    })

    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_client"


def test_hosted_mcp_oauth_authorize_rejects_oversized_cimd_metadata(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setenv("MCP_OAUTH_ALLOW_CIMD_CLIENTS", "true")
    monkeypatch.setattr(mcp_server_cloud, "MCP_OAUTH_CIMD_METADATA_MAX_BYTES", 16)
    client_id = "https://claude.ai/oauth/mcp-oauth-client-metadata"
    redirect_uri = "https://claude.ai/api/mcp/auth_callback"

    def fake_get(url, **_kwargs):
        assert url == client_id
        return _FakeHttpResponse({}, content=b'{"client_id":"' + b"x" * 32 + b'"}')

    monkeypatch.setattr(mcp_server_cloud.requests, "get", fake_get)
    client = TestClient(mcp_server_cloud.app)
    verifier = "a" * 64

    resp = client.get("/oauth/authorize", params={
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "scope": "tests:read runs:read",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    })

    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_client"


def test_hosted_mcp_oauth_authorize_throttles_cimd_attempts_by_source(monkeypatch):
    import mcp_server_cloud

    # Restore the original cache even when an assertion fails.
    monkeypatch.setattr(mcp_server_cloud, "_oauth_cimd_preauth_hits", {})
    monkeypatch.setenv("MCP_OAUTH_ALLOW_CIMD_CLIENTS", "true")
    monkeypatch.setattr(mcp_server_cloud, "MCP_OAUTH_CIMD_PREAUTH_LIMIT_PER_MINUTE", 2)
    client_id = "https://claude.ai/oauth/mcp-oauth-client-metadata"
    redirect_uri = "https://claude.ai/api/mcp/auth_callback"

    def fake_get(url, **_kwargs):
        assert url == client_id
        return _FakeHttpResponse({
            "client_id": client_id,
            "redirect_uris": [redirect_uri],
            "response_types": ["code"],
            "grant_types": ["authorization_code"],
            "token_endpoint_auth_method": "none",
        })

    monkeypatch.setattr(mcp_server_cloud.requests, "get", fake_get)
    client = TestClient(mcp_server_cloud.app)

    def request_once():
        verifier = "a" * 64
        return client.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "resource": mcp_server_cloud.MCP_RESOURCE_URL,
                "scope": "tests:read runs:read",
                "code_challenge": _pkce_challenge(verifier),
                "code_challenge_method": "S256",
            },
            headers={"cf-connecting-ip": "203.0.113.10"},
        )

    assert request_once().status_code == 200
    assert request_once().status_code == 200
    limited = request_once()
    assert limited.status_code == 429
    assert limited.json()["error"] == "rate_limited"


def test_hosted_mcp_oauth_authorize_rejects_disallowed_cimd_host(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setenv("MCP_OAUTH_ALLOW_CIMD_CLIENTS", "true")
    monkeypatch.setattr(mcp_server_cloud.requests, "get", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("network called")))
    client = TestClient(mcp_server_cloud.app)
    verifier = "a" * 64

    resp = client.get("/oauth/authorize", params={
        "response_type": "code",
        "client_id": "https://evil.example/client-metadata.json",
        "redirect_uri": "https://evil.example/callback",
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "scope": "tests:read runs:read",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    })

    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_client"


def test_hosted_mcp_oauth_authorize_uses_sleepwalker_login_form_by_default():
    import mcp_server_cloud

    client = TestClient(mcp_server_cloud.app)
    verifier = "a" * 64

    resp = client.get("/oauth/authorize", params={
        "response_type": "code",
        "client_id": mcp_server_cloud.MCP_OAUTH_CLIENT_ID,
        "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "scope": "tests:read runs:read",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    })

    assert resp.status_code == 200
    assert 'id="authorize-title">Connect Sleepwalker</h1>' in resp.text
    assert "A connected app is requesting read-only access to your Sleepwalker workspace" in resp.text
    assert "This connection cannot create runs, spend credits, or change account settings." in resp.text
    assert ">Email<" in resp.text
    assert "Password" in resp.text
    assert "Paste a Sleepwalker MCP token" not in resp.text
    assert "Claude" not in resp.text


def test_hosted_mcp_oauth_authorize_can_render_signup_mode():
    import mcp_server_cloud

    client = TestClient(mcp_server_cloud.app)
    verifier = "a" * 64

    resp = client.get("/oauth/authorize", params={
        "response_type": "code",
        "client_id": mcp_server_cloud.MCP_OAUTH_CLIENT_ID,
        "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "scope": "tests:read runs:read",
        "state": "state-1",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
        "auth_mode": "signup",
    })

    assert resp.status_code == 200
    assert 'id="authorize-title">Create account</h1>' in resp.text
    assert 'name="intent" value="signup_start"' in resp.text
    assert "terms_accepted" not in resp.text
    assert "Terms" not in resp.text
    assert "Already have an account?" in resp.text
    assert "state-1" in resp.text


def test_hosted_mcp_oauth_authorize_describes_write_scopes(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setattr(
        mcp_server_cloud,
        "MCP_OAUTH_SUPPORTED_SCOPES",
        tuple(sorted(set(mcp_server_cloud.MCP_OAUTH_SUPPORTED_SCOPES) | set(mcp_server_cloud.MCP_WRITE_SCOPES))),
    )
    client = TestClient(mcp_server_cloud.app)
    verifier = "a" * 64

    resp = client.get("/oauth/authorize", params={
        "response_type": "code",
        "client_id": mcp_server_cloud.MCP_OAUTH_CLIENT_ID,
        "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "scope": "tests:read runs:read visibility:runs:create content_intelligence:runs:create",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    })

    assert resp.status_code == 200
    assert "A connected app is requesting access to your Sleepwalker workspace" in resp.text
    assert "Run page analysis, prompt suggestions, AI Visibility, and Content Intelligence actions." in resp.text
    assert "Use your credit balance when actions run." in resp.text
    assert "prepaid" not in resp.text
    assert "Technical details" in resp.text
    assert "Access scopes:" in resp.text
    assert "This connection cannot create runs" not in resp.text


def test_hosted_mcp_oauth_authorize_allows_registered_loopback_wildcard(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setattr(mcp_server_cloud, "MCP_OAUTH_REDIRECT_URIS", ["http://127.0.0.1:*"])
    client = TestClient(mcp_server_cloud.app)
    verifier = "a" * 64

    resp = client.get("/oauth/authorize", params={
        "response_type": "code",
        "client_id": mcp_server_cloud.MCP_OAUTH_CLIENT_ID,
        "redirect_uri": "http://127.0.0.1:48129/oauth/callback",
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "scope": "tests:read runs:read",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    })

    assert resp.status_code == 200
    assert 'id="authorize-title">Connect Sleepwalker</h1>' in resp.text


def test_hosted_mcp_oauth_redirect_with_code_preserves_existing_query():
    import mcp_server_cloud

    resp = mcp_server_cloud._redirect_with_code("http://localhost:8765/callback?existing=1", "code-1", "state-1")
    parsed = urlparse(resp.headers["location"])
    params = parse_qs(parsed.query)

    assert params == {"existing": ["1"], "code": ["code-1"], "state": ["state-1"]}


def test_hosted_mcp_oauth_authorization_code_flow_issues_account_bound_mcp_token(monkeypatch):
    import mcp_server_cloud

    mcp_server_cloud._oauth_authorization_codes.clear()
    monkeypatch.setattr(mcp_server_cloud, "MCP_OAUTH_CLIENT_SECRET", "test-client-secret")
    fake_db = _FakeMcpClient(profiles=[{"id": "user-1", "email": "user@example.com", "suspended_at": None}])
    monkeypatch.setattr(mcp_server_cloud, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(
        mcp_server_cloud,
        "_authenticate_sleepwalker_user",
        lambda email, password: mcp_server_cloud.OAuthUserRecord(user_id="user-1", email=email),
    )
    client = TestClient(mcp_server_cloud.app)
    verifier = "v" * 64
    authorize_payload = {
        "response_type": "code",
        "client_id": mcp_server_cloud.MCP_OAUTH_CLIENT_ID,
        "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "scope": "tests:read runs:read",
        "state": "state-1",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
        "email": "user@example.com",
        "password": "correct horse battery staple",
    }

    authorize_resp = client.post("/oauth/authorize", data=authorize_payload, follow_redirects=False)

    assert authorize_resp.status_code == 302
    parsed_redirect = urlparse(authorize_resp.headers["location"])
    redirect_params = parse_qs(parsed_redirect.query)
    code = redirect_params["code"][0]
    assert redirect_params["state"] == ["state-1"]

    token_resp = client.post("/oauth/token", data={
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "client_id": mcp_server_cloud.MCP_OAUTH_CLIENT_ID,
        "client_secret": "test-client-secret",
        "code_verifier": verifier,
    })

    assert token_resp.status_code == 200
    body = token_resp.json()
    assert body["token_type"] == "Bearer"
    assert body["access_token"].startswith("sw_mcp_live_")
    assert body["scope"] == "runs:read tests:read"
    issued_row = fake_db.mcp_tokens[-1]
    assert issued_row["name"] == "Connected app (user@example.com)"
    assert issued_row["scopes"] == ["runs:read", "tests:read"]
    assert issued_row["token_hash"].startswith("sha256:")
    assert body["access_token"] not in issued_row["token_hash"]
    assert fake_db.oauth_codes[-1]["consumed_at"]

    reuse_resp = client.post("/oauth/token", data={
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "client_id": mcp_server_cloud.MCP_OAUTH_CLIENT_ID,
        "client_secret": "test-client-secret",
        "code_verifier": verifier,
    })
    assert reuse_resp.status_code == 400
    assert reuse_resp.json()["error"] == "invalid_grant"


def test_hosted_mcp_oauth_signup_verification_flow_issues_account_bound_mcp_token(monkeypatch):
    import mcp_server_cloud

    mcp_server_cloud._oauth_authorization_codes.clear()
    monkeypatch.setattr(mcp_server_cloud, "MCP_OAUTH_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setattr(mcp_server_cloud, "SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(mcp_server_cloud, "SUPABASE_ANON_KEY", "anon-key")
    fake_db = _FakeMcpClient(profiles=[{"id": "user-new", "email": "new-user@example.com", "suspended_at": None}])
    monkeypatch.setattr(mcp_server_cloud, "_get_supabase_client", lambda: fake_db)

    auth_calls = []

    def fake_post(url, **kwargs):
        auth_calls.append((url, kwargs.get("json")))
        if url.endswith("/auth/v1/signup"):
            assert kwargs["json"]["email"] == "new-user@example.com"
            assert kwargs["json"]["password"] == "correct horse battery staple"
            return _FakeHttpResponse({
                "user": {
                    "id": "pending-user",
                    "email": "new-user@example.com",
                    "identities": [{"id": "identity-1"}],
                }
            })
        if url.endswith("/auth/v1/verify"):
            assert kwargs["json"] == {
                "email": "new-user@example.com",
                "token": "12345678",
                "type": "email",
            }
            return _FakeHttpResponse({
                "user": {
                    "id": "user-new",
                    "email": "new-user@example.com",
                }
            })
        raise AssertionError(f"Unexpected Supabase auth URL: {url}")

    monkeypatch.setattr(mcp_server_cloud.requests, "post", fake_post)
    client = TestClient(mcp_server_cloud.app)
    verifier = "v" * 64
    authorize_payload = {
        "response_type": "code",
        "client_id": mcp_server_cloud.MCP_OAUTH_CLIENT_ID,
        "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "scope": "tests:read runs:read",
        "state": "state-1",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    }
    signup_payload = {
        **authorize_payload,
        "intent": "signup_start",
        "email": "new-user@example.com",
        "password": "correct horse battery staple",
    }

    signup_resp = client.post("/oauth/authorize", data=signup_payload)

    assert signup_resp.status_code == 200
    assert 'id="authorize-title">Check your email</h1>' in signup_resp.text
    assert "We sent a verification code to your email." in signup_resp.text
    assert 'name="email" value="new-user@example.com"' in signup_resp.text
    assert "correct horse battery staple" not in signup_resp.text

    verify_payload = {
        **authorize_payload,
        "intent": "signup_verify",
        "email": "new-user@example.com",
        "otp_token": "1234 5678",
    }
    authorize_resp = client.post("/oauth/authorize", data=verify_payload, follow_redirects=False)

    assert authorize_resp.status_code == 302
    parsed_redirect = urlparse(authorize_resp.headers["location"])
    redirect_params = parse_qs(parsed_redirect.query)
    code = redirect_params["code"][0]
    assert redirect_params["state"] == ["state-1"]
    assert [call[0].rsplit("/", 1)[-1] for call in auth_calls] == ["signup", "verify"]

    token_resp = client.post("/oauth/token", data={
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "client_id": mcp_server_cloud.MCP_OAUTH_CLIENT_ID,
        "client_secret": "test-client-secret",
        "code_verifier": verifier,
    })

    assert token_resp.status_code == 200
    body = token_resp.json()
    assert body["access_token"].startswith("sw_mcp_live_")
    issued_row = fake_db.mcp_tokens[-1]
    assert issued_row["user_id"] == "user-new"
    assert issued_row["name"] == "Connected app (new-user@example.com)"


def test_hosted_mcp_oauth_signup_does_not_authorize_duplicate_account(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setattr(mcp_server_cloud, "SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(mcp_server_cloud, "SUPABASE_ANON_KEY", "anon-key")
    monkeypatch.setattr(mcp_server_cloud, "_oauth_authorization_codes", {})

    database_calls = []
    class NoDatabaseAccess:
        def table(self, *args, **kwargs):
            database_calls.append(("table", args))
            raise AssertionError("Duplicate signup reached the database")

        def rpc(self, *args, **kwargs):
            database_calls.append(("rpc", args))
            raise AssertionError("Duplicate signup reached a database function")

    monkeypatch.setattr(mcp_server_cloud, "_get_supabase_client", lambda: NoDatabaseAccess())

    def fake_post(url, **_kwargs):
        assert url.endswith("/auth/v1/signup")
        return _FakeHttpResponse({
            "user": {
                "id": "existing-user",
                "email": "existing-user@example.com",
                "identities": [],
            }
        })

    monkeypatch.setattr(mcp_server_cloud.requests, "post", fake_post)
    client = TestClient(mcp_server_cloud.app)
    verifier = "v" * 64

    resp = client.post("/oauth/authorize", data={
        "response_type": "code",
        "client_id": mcp_server_cloud.MCP_OAUTH_CLIENT_ID,
        "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "scope": "tests:read runs:read",
        "state": "state-1",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
        "intent": "signup_start",
        "email": "existing-user@example.com",
        "password": "correct horse battery staple",
    })

    assert resp.status_code == 200
    assert 'id="authorize-title">Create account</h1>' in resp.text
    assert "We could not create that account" in resp.text
    assert "Already have an account?" in resp.text
    assert not mcp_server_cloud._oauth_authorization_codes
    assert database_calls == []


def test_hosted_mcp_oauth_authorization_code_flow_can_use_public_pkce_client(monkeypatch):
    import mcp_server_cloud

    mcp_server_cloud._oauth_authorization_codes.clear()
    monkeypatch.setattr(mcp_server_cloud, "MCP_OAUTH_ALLOW_PUBLIC_CLIENT", True)
    monkeypatch.setattr(mcp_server_cloud, "MCP_OAUTH_CLIENT_SECRET", "")
    fake_db = _FakeMcpClient(profiles=[{"id": "user-1", "email": "user@example.com", "suspended_at": None}])
    monkeypatch.setattr(mcp_server_cloud, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(
        mcp_server_cloud,
        "_authenticate_sleepwalker_user",
        lambda email, password: mcp_server_cloud.OAuthUserRecord(user_id="user-1", email=email),
    )
    client = TestClient(mcp_server_cloud.app)
    verifier = "v" * 64
    authorize_payload = {
        "response_type": "code",
        "client_id": mcp_server_cloud.MCP_OAUTH_CLIENT_ID,
        "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "scope": "tests:read runs:read",
        "state": "state-1",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
        "email": "user@example.com",
        "password": "correct horse battery staple",
    }

    authorize_resp = client.post("/oauth/authorize", data=authorize_payload, follow_redirects=False)
    code = parse_qs(urlparse(authorize_resp.headers["location"]).query)["code"][0]
    token_resp = client.post("/oauth/token", data={
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
        "resource": mcp_server_cloud.MCP_RESOURCE_URL,
        "client_id": mcp_server_cloud.MCP_OAUTH_CLIENT_ID,
        "code_verifier": verifier,
    })

    assert token_resp.status_code == 200
    assert token_resp.json()["access_token"].startswith("sw_mcp_live_")


def test_hosted_mcp_oauth_authorization_code_flow_can_use_cimd_public_client_without_resource(monkeypatch):
    import mcp_server_cloud

    mcp_server_cloud._oauth_authorization_codes.clear()
    monkeypatch.setenv("MCP_OAUTH_ALLOW_CIMD_CLIENTS", "true")
    client_id = "https://claude.ai/oauth/mcp-oauth-client-metadata"
    redirect_uri = "https://claude.ai/api/mcp/auth_callback"

    def fake_get(url, **_kwargs):
        assert url == client_id
        return _FakeHttpResponse({
            "client_id": client_id,
            "redirect_uris": [redirect_uri],
            "response_types": ["code"],
            "grant_types": ["authorization_code"],
            "token_endpoint_auth_method": "none",
        })

    monkeypatch.setattr(mcp_server_cloud.requests, "get", fake_get)
    fake_db = _FakeMcpClient(profiles=[{"id": "user-1", "email": "user@example.com", "suspended_at": None}])
    monkeypatch.setattr(mcp_server_cloud, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(
        mcp_server_cloud,
        "_authenticate_sleepwalker_user",
        lambda email, password: mcp_server_cloud.OAuthUserRecord(user_id="user-1", email=email),
    )
    client = TestClient(mcp_server_cloud.app)
    verifier = "v" * 64
    authorize_payload = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": "tests:read runs:read",
        "state": "state-1",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
        "email": "user@example.com",
        "password": "correct horse battery staple",
    }

    authorize_resp = client.post("/oauth/authorize", data=authorize_payload, follow_redirects=False)
    code = parse_qs(urlparse(authorize_resp.headers["location"]).query)["code"][0]
    token_resp = client.post("/oauth/token", data={
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": client_id,
        "code_verifier": verifier,
    })

    assert token_resp.status_code == 200
    assert token_resp.json()["access_token"].startswith("sw_mcp_live_")
    assert fake_db.oauth_codes[-1]["client_id"] == client_id


def _seed_audit_rows(client, tool_name, count, *, error_code=None, minutes_ago=5):
    created_at = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()
    for _ in range(count):
        client.audit_events.append({
            "user_id": "user-1",
            "tool_name": tool_name,
            "success": error_code is None,
            "error_code": error_code,
            "created_at": created_at,
        })


def _rate_limit_ctx():
    from mcp_security import McpTokenRecord

    return McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Claude",
        scopes=("tests:read", "runs:read"),
    )


def test_mcp_status_polls_do_not_consume_main_rate_limit_budget(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setattr(mcp_server_cloud, "MCP_RATE_LIMIT_PER_HOUR", 5)
    monkeypatch.setattr(mcp_server_cloud, "MCP_STATUS_RATE_LIMIT_PER_HOUR", 50)
    client = _FakeMcpClient()
    ctx = _rate_limit_ctx()
    _seed_audit_rows(client, "get_sleepwalker_visibility_run_status", 20)

    mcp_server_cloud._enforce_rate_limit(client, ctx, "list_sleepwalker_tests")
    mcp_server_cloud._enforce_rate_limit(client, ctx, "get_sleepwalker_visibility_run_status")

    monkeypatch.setattr(mcp_server_cloud, "MCP_STATUS_RATE_LIMIT_PER_HOUR", 20)
    with pytest.raises(mcp_server_cloud.McpRateLimitError):
        mcp_server_cloud._enforce_rate_limit(client, ctx, "get_sleepwalker_content_run_status")


def test_mcp_main_tools_do_not_consume_status_poll_budget(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setattr(mcp_server_cloud, "MCP_RATE_LIMIT_PER_HOUR", 10)
    monkeypatch.setattr(mcp_server_cloud, "MCP_STATUS_RATE_LIMIT_PER_HOUR", 10)
    client = _FakeMcpClient()
    ctx = _rate_limit_ctx()
    _seed_audit_rows(client, "list_sleepwalker_tests", 10)

    mcp_server_cloud._enforce_rate_limit(client, ctx, "get_sleepwalker_visibility_run_status")
    with pytest.raises(mcp_server_cloud.McpRateLimitError):
        mcp_server_cloud._enforce_rate_limit(client, ctx, "list_sleepwalker_tests")


def test_mcp_rate_limit_rejections_do_not_extend_lockout(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setattr(mcp_server_cloud, "MCP_RATE_LIMIT_PER_HOUR", 5)
    client = _FakeMcpClient()
    ctx = _rate_limit_ctx()
    _seed_audit_rows(client, "list_sleepwalker_tests", 3)
    _seed_audit_rows(client, "get_sleepwalker_summaries", 1, error_code="RuntimeError")
    _seed_audit_rows(client, "list_sleepwalker_tests", 40, error_code="McpRateLimitError")

    mcp_server_cloud._enforce_rate_limit(client, ctx, "list_sleepwalker_tests")

    _seed_audit_rows(client, "get_sleepwalker_summaries", 1)
    with pytest.raises(mcp_server_cloud.McpRateLimitError):
        mcp_server_cloud._enforce_rate_limit(client, ctx, "list_sleepwalker_tests")


def test_call_tool_guarded_rate_limit_audits_excluded_error_code(monkeypatch):
    import mcp_server_cloud

    monkeypatch.setattr(mcp_server_cloud, "MCP_RATE_LIMIT_PER_HOUR", 1)
    client = _FakeMcpClient()
    monkeypatch.setattr(mcp_server_cloud, "_get_supabase_client", lambda: client)
    ctx = _rate_limit_ctx()
    _seed_audit_rows(client, "list_sleepwalker_tests", 1)

    token = mcp_server_cloud._current_mcp_token.set(ctx)
    try:
        with pytest.raises(mcp_server_cloud.McpAuthError) as exc_info:
            asyncio.run(mcp_server_cloud._call_tool_guarded(
                "get_sleepwalker_summaries", "tests:read", lambda _ctx, _client: {"ok": True},
            ))
        assert exc_info.value.status_code == 429

        rejections = [row for row in client.audit_events if row.get("error_code") == "McpRateLimitError"]
        assert len(rejections) == 1
        assert rejections[0]["tool_name"] == "get_sleepwalker_summaries"
        assert rejections[0]["success"] is False

        client.audit_events = rejections
        result = asyncio.run(mcp_server_cloud._call_tool_guarded(
            "get_sleepwalker_summaries", "tests:read", lambda _ctx, _client: {"ok": True},
        ))
        assert result == {"ok": True}
    finally:
        mcp_server_cloud._current_mcp_token.reset(token)


def test_all_poll_status_guidance_points_at_exempt_status_tools():
    import mcp_server_cloud

    actions = [
        mcp_server_cloud._mcp_visibility_next_action(run_id="44444444-4444-4444-8444-444444444444", status="queued"),
        mcp_server_cloud._mcp_content_next_action(run_id="44444444-4444-4444-8444-444444444444", status="queued", include_result=False),
        mcp_server_cloud._mcp_saved_content_next_action(run_id="44444444-4444-4444-8444-444444444444", status="queued"),
    ]
    for action in actions:
        assert action["type"] == "poll_status"
        assert action["tool"] in mcp_server_cloud.MCP_STATUS_POLL_TOOLS


def test_saved_content_run_polls_status_tool_but_fetches_run_result():
    import mcp_server_cloud

    polling = mcp_server_cloud._mcp_saved_content_next_action(run_id="44444444-4444-4444-8444-444444444444", status="running")
    assert polling["tool"] == "get_sleepwalker_content_run_status"
    assert polling["arguments"] == {"run_id": "44444444-4444-4444-8444-444444444444", "include_result": False}

    fetch = mcp_server_cloud._mcp_saved_content_next_action(run_id="44444444-4444-4444-8444-444444444444", status="completed")
    assert fetch["type"] == "fetch_result"
    assert fetch["tool"] == "get_sleepwalker_run_result"
    assert fetch["arguments"] == {"run_id": "44444444-4444-4444-8444-444444444444"}


def test_hosted_mcp_list_run_tools_forward_starting_after(monkeypatch):
    import mcp_server_cloud
    from mcp_security import McpTokenRecord

    ctx = McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Claude",
        scopes=("tests:read", "runs:read"),
    )
    engine_calls = []

    async def fake_guard(_tool_name, _scope, fn, metadata=None):
        return fn(ctx, None)

    def fake_engine_call(path, payload):
        engine_calls.append((path, payload))
        return {"ok": True}

    monkeypatch.setattr(mcp_server_cloud, "_call_tool_guarded", fake_guard)
    monkeypatch.setattr(mcp_server_cloud, "_call_engine_internal", fake_engine_call)

    asyncio.run(mcp_server_cloud.list_sleepwalker_content_runs(starting_after="88888888-8888-4888-8888-888888888888"))
    asyncio.run(mcp_server_cloud.list_sleepwalker_visibility_runs(starting_after="99999999-9999-4999-8999-999999999999"))
    asyncio.run(mcp_server_cloud.list_sleepwalker_content_runs())

    assert engine_calls == [
        ("/v1/internal/mcp/content-intelligence/runs/list", {"user_id": "user-1", "token_id": "token-1", "limit": 20, "starting_after": "88888888-8888-4888-8888-888888888888"}),
        ("/v1/internal/mcp/visibility/runs/list", {"user_id": "user-1", "token_id": "token-1", "limit": 20, "starting_after": "99999999-9999-4999-8999-999999999999"}),
        ("/v1/internal/mcp/content-intelligence/runs/list", {"user_id": "user-1", "token_id": "token-1", "limit": 20}),
    ]


def test_mcp_clean_models_map_preserves_alias_keys():
    """Alias keys must reach the engine unmerged so duplicate_model_platform fires.

    Collapsing {"openai": ..., "chatgpt": ...} in the adapter would let JSON
    key order silently pick which model runs and at which price.
    """
    import mcp_server_cloud

    cleaned = mcp_server_cloud._mcp_clean_models_map(
        {"openai": "gpt-5.4", "chatgpt": "gpt-5.5", " ": "x", "grok": "  "}
    )
    assert cleaned == {"openai": "gpt-5.4", "chatgpt": "gpt-5.5"}
    assert mcp_server_cloud._mcp_clean_models_map(None) == {}
    assert mcp_server_cloud._mcp_clean_models_map("latest") == {}
