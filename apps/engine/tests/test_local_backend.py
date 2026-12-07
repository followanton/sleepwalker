"""Local mode backend: storage, background runs and engine-compatible shapes.

Every AI provider call and page fetch is replaced with a fake. Where a local
response mirrors an engine endpoint, the test feeds the same rows to the
engine's own functions and expects the same payload.
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import logging
import os
import sqlite3
import stat
import subprocess
import sys
import textwrap
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

import engine_service
import local_backend
import local_store
import local_views
from sleepwalker import url_safety
from sleepwalker.ac_query import (
    _add_competitor_analysis,
    _build_prompt_result,
    _build_summary,
    _extract_domain,
)


FAKE_KEYS = {
    "OPENAI_API_KEY": "test-openai-key-not-real",
    "PERPLEXITY_API_KEY": "test-perplexity-key-not-real",
    "XAI_API_KEY": "test-xai-key-not-real",
    "GEMINI_API_KEY": "test-gemini-key-not-real",
}

ALL_INTERNAL_MCP_PATHS = {
    "/v1/internal/mcp/tests/list",
    "/v1/internal/mcp/visibility/runs",
    "/v1/internal/mcp/visibility/runs/{run_id}/cancel",
    "/v1/internal/mcp/visibility/models",
    "/v1/internal/mcp/pages/content/serialize",
    "/v1/internal/mcp/visibility/prompts/suggest",
    "/v1/internal/mcp/content-intelligence/trends/discover",
    "/v1/internal/mcp/content-intelligence/content/score",
    "/v1/internal/mcp/content-intelligence/runs",
    "/v1/internal/mcp/content-intelligence/runs/list",
    "/v1/internal/mcp/content-intelligence/runs/{run_id}/status",
    "/v1/internal/mcp/visibility/runs/list",
    "/v1/internal/mcp/visibility/runs/{run_id}/status",
    "/v1/internal/mcp/tests/{test_id}/results",
    "/v1/internal/mcp/reports/by-url",
    "/v1/internal/mcp/runs/by-id/{run_id}",
    "/v1/internal/mcp/runs/{run_id}/prompt-response",
    "/v1/internal/mcp/runs/summaries",
    "/v1/internal/mcp/recommendations/consistent",
}

EXTRACTION = {
    "http_status": 200,
    "metacontent": {
        "title": "Example Tools",
        "description": "Planning tools for small teams",
        "h1": ["Plan work with Example Tools"],
        "h2": ["Boards", "Docs", "Reports"],
    },
    "body_text": {
        "body_blocks": [
            "Example Tools helps small teams plan projects with boards, shared docs and weekly reports.",
            "Teams use it to track tasks, write specs and share progress with clients.",
        ],
        "word_count": 29,
    },
}

TRENDS_RESULT = {
    "industry": "Software",
    "trends": [
        {
            "topic": "AI planning assistants",
            "description": "Teams expect planning tools to draft plans.",
            "relevance": "high",
            "opportunity": "Explain AI features.",
        }
    ],
    "citations": ["https://news.example.org/ai-planning"],
    "model": "sonar",
    "tokens_used": 120,
    "elapsed_seconds": 1.2,
    "analysis_date": "2026-11-01T10:00:00+00:00",
    "url": "https://example.com/tools",
    "error": None,
}

SCORES_RESULT = {
    "page_type": "product",
    "scope": "single product",
    "sufficiency": {"score": 70, "verdict": "adequate", "reasoning": "Covers the basics. Depth is missing."},
    "freshness": {"score": 60, "verdict": "recent"},
    "trend_scores": [
        {
            "topic": "AI planning assistants",
            "topic_label": "AI planning",
            "canonical_id": "ai-planning",
            "relevance": 80,
            "coverage": 30,
            "gap": "No AI section",
            "recommendation_label": "Add AI section",
            "recommendation": "Add a section on AI planning features.",
        }
    ],
    "overall_score": 72,
    "overall_band": "Good",
    "overall_score_note": None,
    "top_recommendations": ["Add a section on AI planning features."],
    "top_recommendation_labels": ["Add AI section"],
    "model": "gpt-5.4-mini",
    "tokens_used": 300,
    "elapsed_seconds": 2.5,
    "analysis_date": "2026-11-01T10:00:00+00:00",
    "url": "https://example.com/tools",
    "error": None,
}


# ---------------------------------------------------------------------------
# Fakes and fixtures
# ---------------------------------------------------------------------------


class FakeProviders:
    """Stand-ins for every provider and page fetch the local backend uses."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.calls: List[Dict[str, Any]] = []
        self.gate: Optional[threading.Event] = None
        self.started = threading.Semaphore(0)
        self.mentioned = True
        self.raise_for: set[str] = set()
        self.process_url_calls: List[Dict[str, Any]] = []
        self.extraction: Dict[str, Any] = dict(EXTRACTION)

    def block(self) -> threading.Event:
        self.gate = threading.Event()
        return self.gate

    def release(self) -> None:
        if self.gate is not None:
            self.gate.set()

    def query_citations(
        self,
        prompts,
        brand_name,
        url,
        platform="perplexity",
        competitors=None,
        language=None,
        country=None,
        models=None,
    ):
        with self.lock:
            self.calls.append({
                "prompts": list(prompts),
                "brand_name": brand_name,
                "url": url,
                "platform": platform,
                "competitors": list(competitors or []),
                "language": language,
                "country": country,
                "models": models,
            })
        self.started.release()
        if self.gate is not None:
            assert self.gate.wait(timeout=20), "test gate was never released"
        if platform in self.raise_for:
            raise RuntimeError(f"{platform} is unavailable")
        text = (
            f"{brand_name} is a solid pick for small teams. Rival is another option."
            if self.mentioned
            else "Many planning tools exist. Rival is one of them."
        )
        citations = [url, "https://reviews.example.org/best-planning"] if self.mentioned else [
            "https://reviews.example.org/best-planning"
        ]
        result = _build_prompt_result(prompts[0], text, citations, brand_name, url, _extract_domain(url), 42, 1.5)
        result["platform"] = platform
        competitors_list = [c for c in (competitors or []) if c.strip()]
        if competitors_list:
            _add_competitor_analysis([result], competitors_list)
        return {
            "results": [result],
            "summary": _build_summary([result], competitors_list),
            "brand_name": brand_name,
            "url": url,
            "domain": _extract_domain(url),
            "model": (models or {}).get(platform) or f"{platform}-default",
            "platform": platform,
            "total_tokens": 42,
            "elapsed_seconds": 1.5,
            "analysis_date": "2026-11-01T10:00:00+00:00",
            "error": None,
        }

    def process_url(self, url, *args, **kwargs):
        with self.lock:
            self.process_url_calls.append({"url": url, "args": args, "kwargs": kwargs})
        return {"requested_url": url, "ssr": dict(self.extraction)}

    @staticmethod
    def discover_trends(content_view, url=None, language=None, country=None):
        return {**TRENDS_RESULT, "url": url}

    @staticmethod
    def score_content(content_view, trends_result, url=None, prev_scores=None, language=None):
        return {
            **SCORES_RESULT,
            "trend_scores": [dict(item) for item in SCORES_RESULT["trend_scores"]],
            "top_recommendations": list(SCORES_RESULT["top_recommendations"]),
            "top_recommendation_labels": list(SCORES_RESULT["top_recommendation_labels"]),
            "url": url,
        }

    @staticmethod
    def generate_prompts(content_view, brand_name, url=None, language=None):
        return {
            "prompts": ["best planning tools for small teams", "how to plan team projects"],
            "model": "gpt-6-luna",
            "tokens_used": 50,
            "elapsed_seconds": 0.8,
            "error": None,
        }

    @staticmethod
    def analyze_prompt_satisfaction(content_view, prompts, url=None, language=None):
        return {
            "prompt_analysis": [
                {"prompt": prompts[0], "match_reason": "Lists features", "gap": "No pricing", "action": "Add pricing"}
            ],
            "model": "sonar",
            "error": None,
        }

    @staticmethod
    def synthesize_recommendation_items(scores, prompt_satisfaction, url=None, language=None):
        return [{"label": "Publish pricing", "recommendation": "Publish clear pricing for teams."}]


@pytest.fixture(autouse=True)
def offline_url_checks(monkeypatch):
    """URL safety checks resolve hosts; answer with a public address instead of DNS."""

    monkeypatch.setattr(url_safety, "_resolve_host", lambda host, port: ("93.184.216.34",))


@pytest.fixture
def providers(monkeypatch):
    fake = FakeProviders()
    monkeypatch.setattr(local_backend, "query_citations", fake.query_citations)
    monkeypatch.setattr(local_backend, "process_url", fake.process_url)
    monkeypatch.setattr(local_backend, "discover_trends", fake.discover_trends)
    monkeypatch.setattr(local_backend, "score_content", fake.score_content)
    monkeypatch.setattr(local_backend, "generate_ac_prompts", fake.generate_prompts)
    monkeypatch.setattr(local_backend, "analyze_prompt_satisfaction", fake.analyze_prompt_satisfaction)
    monkeypatch.setattr(local_backend, "synthesize_recommendation_items", fake.synthesize_recommendation_items)
    monkeypatch.setattr(local_backend, "CLOSE_GRACE_SECONDS", 0.5)
    yield fake
    fake.release()


_DEFAULT_DIR = object()


@pytest.fixture
def make_backend(tmp_path, providers):
    created: List[local_backend.LocalBackend] = []

    def factory(environ: Optional[Dict[str, str]] = None, data_dir: Any = _DEFAULT_DIR, **extra_env: str):
        env = dict(FAKE_KEYS if environ is None else environ)
        env.update(extra_env)
        if data_dir is _DEFAULT_DIR:
            data_dir = tmp_path / "data"
        backend = local_backend.LocalBackend(data_dir=data_dir, environ=env)
        created.append(backend)
        return backend

    yield factory
    providers.release()
    for backend in created:
        backend.close()


def wait_until(predicate, timeout: float = 10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.01)
    raise AssertionError("condition not met in time")


def visibility_payload(**overrides) -> Dict[str, Any]:
    """The payload create_sleepwalker_visibility_run sends."""

    payload = {
        "user_id": "local-user",
        "token_id": None,
        "url": "https://example.com/tools",
        "target_entity": "Example Tools",
        "prompts": ["best planning tools", "top team software"],
        "platforms": ["openai", "perplexity"],
        "probes": [],
        "competitors": ["Rival"],
        "language": "en",
        "country": "US",
    }
    payload.update(overrides)
    return payload


def status_path(run_id: str) -> str:
    return f"/v1/internal/mcp/visibility/runs/{run_id}/status"


def run_to_end(backend, run_id: str) -> Dict[str, Any]:
    return wait_until(
        lambda: (
            status := backend.call(status_path(run_id), {"include_probes": True})
        )["status"] not in ("queued", "running") and status
    )


def content_status(backend, run_id: str, include_result: bool = False) -> Dict[str, Any]:
    return backend.call(
        f"/v1/internal/mcp/content-intelligence/runs/{run_id}/status",
        {"include_results": include_result},
    )


def content_run_to_end(backend, run_id: str) -> Dict[str, Any]:
    return wait_until(
        lambda: (status := content_status(backend, run_id))["status"] not in ("queued", "running") and status
    )


def model_fields(model) -> set:
    return set(model.model_fields)


posix_only = pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX file modes")


# ---------------------------------------------------------------------------
# Interface and storage
# ---------------------------------------------------------------------------


def test_supported_and_unsupported_paths_cover_every_tool_path():
    assert set(local_backend.SUPPORTED_PATHS) | set(local_backend.UNSUPPORTED_PATH_REASONS) == ALL_INTERNAL_MCP_PATHS
    assert not set(local_backend.SUPPORTED_PATHS) & set(local_backend.UNSUPPORTED_PATH_REASONS)
    assert set(local_backend.UNSUPPORTED_PATH_REASONS) == {
        "/v1/internal/mcp/tests/list",
        "/v1/internal/mcp/tests/{test_id}/results",
        "/v1/internal/mcp/runs/by-id/{run_id}",
        "/v1/internal/mcp/recommendations/consistent",
    }
    assert isinstance(local_backend.SUPPORTED_PATHS, frozenset)


@posix_only
def test_schema_is_created_with_private_permissions(make_backend, tmp_path):
    data_dir = tmp_path / "nested" / "data"
    backend = make_backend(data_dir=data_dir)
    db_path = data_dir / "sleepwalker.db"

    assert stat.S_IMODE(os.stat(data_dir).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(db_path).st_mode) == 0o600
    for sidecar in ("sleepwalker.db-wal", "sleepwalker.db-shm"):
        if (data_dir / sidecar).exists():
            assert stat.S_IMODE(os.stat(data_dir / sidecar).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(data_dir / "locks").st_mode) == 0o700

    with sqlite3.connect(db_path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == local_store.SCHEMA_VERSION
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"visibility_runs", "visibility_probes", "visibility_probe_results", "content_runs"} <= tables

    created = backend.call("/v1/internal/mcp/content-intelligence/runs", {"url": "https://example.com/tools"})
    run_id = created["content_run"]["run_id"]
    content_run_to_end(backend, run_id)
    backend.close()

    reopened = make_backend(data_dir=data_dir)
    assert reopened._store.schema_version() == local_store.SCHEMA_VERSION
    assert content_status(reopened, run_id)["status"] == "completed"


def test_newer_schema_is_refused(make_backend, tmp_path):
    data_dir = tmp_path / "data"
    make_backend(data_dir=data_dir).close()
    with sqlite3.connect(data_dir / "sleepwalker.db") as conn:
        conn.execute("PRAGMA user_version = 99")

    with pytest.raises(local_backend.LocalBackendError, match="newer version of Sleepwalker"):
        local_backend.LocalBackend(data_dir=data_dir, environ=FAKE_KEYS)


def test_data_dir_comes_from_the_environment_or_home(make_backend, tmp_path, monkeypatch):
    configured = make_backend(data_dir=None, SLEEPWALKER_DATA_DIR=str(tmp_path / "from-env"))
    assert configured.data_dir == tmp_path / "from-env"
    assert (tmp_path / "from-env" / "sleepwalker.db").exists()

    monkeypatch.setattr(local_backend.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    default = local_backend.LocalBackend(environ=FAKE_KEYS)
    try:
        assert default.data_dir == tmp_path / "home" / ".sleepwalker"
        assert (tmp_path / "home" / ".sleepwalker" / "sleepwalker.db").exists()
    finally:
        default.close()


def test_invalid_worker_setting_is_refused(tmp_path):
    with pytest.raises(local_backend.LocalBackendError, match="SLEEPWALKER_MAX_WORKERS"):
        local_backend.LocalBackend(data_dir=tmp_path / "data", environ={"SLEEPWALKER_MAX_WORKERS": "0"})


def test_unsupported_and_unknown_paths_fail_clearly(make_backend):
    backend = make_backend()
    run_id = str(uuid.uuid4())
    for path in (
        "/v1/internal/mcp/tests/list",
        f"/v1/internal/mcp/tests/{run_id}/results",
        f"/v1/internal/mcp/runs/by-id/{run_id}",
        "/v1/internal/mcp/recommendations/consistent",
    ):
        with pytest.raises(local_backend.LocalBackendError, match="not available in local mode") as info:
            backend.call(path, {"user_id": "local-user"})
        assert "Saved tests" in info.value.detail

    with pytest.raises(local_backend.LocalBackendError, match="Unknown Sleepwalker action"):
        backend.call("/v1/internal/mcp/does-not-exist", {})
    with pytest.raises(local_backend.LocalBackendError, match="Visibility run not found"):
        backend.call(status_path("not-a-uuid"), {})
    with pytest.raises(local_backend.LocalBackendError, match="Visibility run not found"):
        backend.call(status_path(run_id), {})
    with pytest.raises(local_backend.LocalBackendError, match="Content run not found"):
        content_status(backend, run_id)
    with pytest.raises(local_backend.LocalBackendError, match="the payload must be an object"):
        backend.call("/v1/internal/mcp/visibility/models", ["not", "an", "object"])  # type: ignore[arg-type]
    with pytest.raises(local_backend.LocalBackendError, match="Invalid request: prompts.0"):
        backend.call("/v1/internal/mcp/visibility/runs", visibility_payload(prompts=["x" * 2001]))


def test_user_and_token_ids_are_ignored(make_backend):
    backend = make_backend()
    for payload in ({}, {"user_id": "anything"}, {"user_id": 42, "token_id": {"weird": True}}):
        assert "visibility_models" in backend.call("/v1/internal/mcp/visibility/models", payload)


def test_calls_after_close_fail(make_backend):
    backend = make_backend()
    backend.close()
    backend.close()
    with pytest.raises(local_backend.LocalBackendError, match="closed"):
        backend.call("/v1/internal/mcp/visibility/models", {})


# ---------------------------------------------------------------------------
# AI Visibility runs
# ---------------------------------------------------------------------------


def test_visibility_run_completes_in_the_background_with_summary(make_backend, providers):
    backend = make_backend()
    created = backend.call(
        "/v1/internal/mcp/visibility/runs",
        visibility_payload(models={"openai": "latest"}),
    )

    handle = created["visibility_run"]
    assert set(handle) == model_fields(engine_service.VisibilityRunCreateResponse)
    assert handle["status"] == "queued"
    assert handle["probe_count"] == 4
    assert handle["queued_probe_count"] == 4
    assert handle["prompt_count"] == 2
    assert handle["platform_count"] == 2
    assert handle["estimated_credits"] == "0.00"
    assert handle["reserved_credits"] == "0.00"
    uuid.UUID(handle["run_id"])

    status = run_to_end(backend, handle["run_id"])
    assert status["status"] == "completed"
    assert status["succeeded_probe_count"] == 4
    assert status["queued_probe_count"] == status["running_probe_count"] == 0
    assert status["completed_at"] and status["started_at"]
    assert status["summary"]["mention_rate"] == 100
    assert status["summary"]["total_prompts"] == 4
    assert status["summary"]["overall_band"] == "Strong"
    assert [probe["status"] for probe in status["probes"]] == ["succeeded"] * 4
    assert set(status) == model_fields(engine_service.VisibilityRunStatusResponse)

    openai_calls = [call for call in providers.calls if call["platform"] == "openai"]
    perplexity_calls = [call for call in providers.calls if call["platform"] == "perplexity"]
    assert len(openai_calls) == len(perplexity_calls) == 2
    assert all(call["models"] == {"openai": "gpt-6.2-sol"} for call in openai_calls)
    assert all(call["models"] is None for call in perplexity_calls)
    assert all(call["competitors"] == ["Rival"] for call in providers.calls)
    assert all(len(call["prompts"]) == 1 for call in providers.calls)

    listed = backend.call("/v1/internal/mcp/visibility/runs/list", {"limit": 20})
    assert set(listed) == model_fields(engine_service.VisibilityRunListResponse)
    assert listed["runs"][0]["run_id"] == handle["run_id"]
    assert listed["runs"][0]["summary"]["mention_rate"] == 100
    assert set(listed["runs"][0]) == model_fields(engine_service.VisibilityRunListItem)


def test_visibility_reads_match_the_engine_on_the_same_rows(make_backend, providers):
    backend = make_backend()
    providers.raise_for = {"perplexity"}
    created = backend.call("/v1/internal/mcp/visibility/runs", visibility_payload())
    run_id = created["visibility_run"]["run_id"]
    status = run_to_end(backend, run_id)
    assert status["status"] == "partially_completed"
    assert status["errored_probe_count"] == 2

    run, probes, results = backend._store.get_visibility_run_bundle(run_id)
    for include_probes, include_results in ((True, False), (False, True), (True, True), (False, False)):
        local = backend.call(status_path(run_id), {"include_probes": include_probes, "include_results": include_results})
        engine_probes = probes if include_probes or include_results else []
        engine_results = results if include_results else []
        expected = engine_service._visibility_run_status_response(
            dict(run),
            probes=engine_probes,
            results=engine_results,
            include_results=include_results,
        ).model_dump()
        assert local == expected

    paged = backend.call(
        status_path(run_id),
        {"include_probes": False, "include_results": True, "results_offset": 1, "results_limit": 2},
    )
    run_without_stored_result = {key: value for key, value in run.items() if key != "compatibility_ca_result"}
    expected_page = engine_service._visibility_run_status_response(
        run_without_stored_result,
        probes=probes,
        results=results,
        include_results=True,
        results_offset=1,
        results_limit=2,
    ).model_dump()
    assert paged == expected_page
    assert paged["ca_result"]["results_total"] == 4
    assert paged["ca_result"]["results_returned"] == 2

    light_row = backend._store.list_visibility_runs(status=None, limit=1, starting_after=None)[0]
    listed = backend.call("/v1/internal/mcp/visibility/runs/list", {"status": "partially_completed"})
    assert listed["runs"] == [engine_service._visibility_run_list_item(light_row).model_dump()]

    merged = engine_service._merge_visibility_result_probe_metadata(probes, results)
    ac_results = [
        engine_service._visibility_result_to_ac_result(row)
        for row in sorted(merged, key=engine_service._visibility_result_sort_key)
    ]
    run_summary = {
        "id": run["id"],
        "status": run["status"],
        "url": run["url"],
        "target_entity": run["target_entity"],
        "created_at": run["created_at"],
    }
    for payload in (
        {"prompt_index": 0, "max_chars": 20, "offset": 5},
        {"result_index": 1, "include_citations": False},
        {"platform": "perplexity", "prompt_index": 1},
        {"platform": "openai", "prompt_index": 0, "max_chars": 12000},
    ):
        local = backend.call(f"/v1/internal/mcp/runs/{run_id}/prompt-response", {"user_id": "local-user", **payload})
        expected = engine_service._prompt_response_payload(
            ac_results,
            engine_service.InternalMCPRequest(user_id="local-user", **payload),
            run=run_summary,
            test=None,
        )
        assert local == expected

    with pytest.raises(local_backend.LocalBackendError, match=r"Prompt result not found \(results available: 4"):
        backend.call(f"/v1/internal/mcp/runs/{run_id}/prompt-response", {"result_index": 9})


def test_probe_execution_matches_the_engine(monkeypatch, providers):
    probe = {
        "id": "probe-1",
        "run_id": "run-1",
        "user_id": None,
        "prompt": "best planning tools",
        "platform": "openai",
        "model": "gpt-5.4-mini",
        "language": "en",
        "country": "US",
        "target_entity": "Example Tools",
        "target_url": "https://example.com/tools",
        "competitors": ["Rival"],
    }
    monkeypatch.setattr(engine_service, "query_citations", providers.query_citations)
    assert local_backend._execute_visibility_probe(dict(probe)) == engine_service._execute_visibility_probe(dict(probe))

    providers.raise_for = {"openai"}
    assert local_backend._execute_visibility_probe(dict(probe)) == engine_service._execute_visibility_probe(dict(probe))

    def empty_result(**_kwargs):
        return {"results": [], "error": "Missing OPENAI_API_KEY"}

    monkeypatch.setattr(local_backend, "query_citations", empty_result)
    monkeypatch.setattr(engine_service, "query_citations", empty_result)
    assert local_backend._execute_visibility_probe(dict(probe)) == engine_service._execute_visibility_probe(dict(probe))
    missing = {**probe, "prompt": " "}
    assert local_backend._execute_visibility_probe(dict(missing)) == engine_service._execute_visibility_probe(dict(missing))


def test_models_list_only_platforms_with_keys(make_backend, monkeypatch):
    backend = make_backend(environ={"OPENAI_API_KEY": "test-openai-key-not-real", "GEMINI_API_KEY": " "})
    models = backend.call("/v1/internal/mcp/visibility/models", {"user_id": "local-user"})["visibility_models"]

    assert set(models["platforms"]) == {"openai"}
    assert set(models["roles"]) == {"openai"}
    assert models["unconfigured_platforms"] == {
        "perplexity": "PERPLEXITY_API_KEY",
        "grok": "XAI_API_KEY",
        "gemini": "GEMINI_API_KEY",
    }
    assert all(option["credits_per_probe"] == "0.00" for option in models["platforms"]["openai"])

    monkeypatch.setattr(engine_service, "_configured_visibility_platforms", lambda: frozenset({"openai"}))
    engine_catalog = engine_service._filtered_visibility_model_catalog()
    assert models["roles"] == engine_catalog["roles"]
    assert [
        {key: value for key, value in option.items() if key != "credits_per_probe"}
        for option in models["platforms"]["openai"]
    ] == [
        {key: value for key, value in option.items() if key != "credits_per_probe"}
        for option in engine_catalog["platforms"]["openai"]
    ]


def test_platform_without_key_fails_with_the_env_var_name(make_backend, providers):
    backend = make_backend(environ={"OPENAI_API_KEY": "test-openai-key-not-real"})
    with pytest.raises(local_backend.LocalBackendError) as info:
        backend.call("/v1/internal/mcp/visibility/runs", visibility_payload(platforms=["openai", "xAI"]))
    assert "grok" in info.value.detail and "XAI_API_KEY" in info.value.detail

    with pytest.raises(local_backend.LocalBackendError, match="GEMINI_API_KEY"):
        backend.call(
            "/v1/internal/mcp/visibility/runs",
            visibility_payload(prompts=[], platforms=[], probes=[{"prompt": "p", "platform": "google"}]),
        )
    assert backend.call("/v1/internal/mcp/visibility/runs/list", {})["runs"] == []
    assert providers.calls == []


def test_one_off_actions_and_content_runs_name_missing_keys(make_backend):
    backend = make_backend(environ={})
    cases = [
        ("/v1/internal/mcp/visibility/prompts/suggest", {"url": "https://example.com", "brand_name": "Example"}, ["OPENAI_API_KEY"]),
        ("/v1/internal/mcp/content-intelligence/trends/discover", {"url": "https://example.com"}, ["PERPLEXITY_API_KEY"]),
        ("/v1/internal/mcp/content-intelligence/content/score", {"url": "https://example.com"}, ["PERPLEXITY_API_KEY", "OPENAI_API_KEY"]),
        (
            "/v1/internal/mcp/content-intelligence/content/score",
            {"url": "https://example.com", "trends": [{"topic": "AI"}]},
            ["OPENAI_API_KEY"],
        ),
        ("/v1/internal/mcp/content-intelligence/runs", {"url": "https://example.com"}, ["PERPLEXITY_API_KEY", "OPENAI_API_KEY"]),
    ]
    for path, payload, env_names in cases:
        with pytest.raises(local_backend.LocalBackendError) as info:
            backend.call(path, payload)
        for name in env_names:
            assert name in info.value.detail
        if env_names == ["OPENAI_API_KEY"] and "score" in path:
            assert "PERPLEXITY_API_KEY" not in info.value.detail

    serialized = backend.call("/v1/internal/mcp/pages/content/serialize", {"url": "https://example.com"})
    assert serialized["serialization"]["content_view_chars"] > 0


def test_invalid_visibility_requests_explain_the_problem(make_backend, providers):
    backend = make_backend()
    cases = [
        (visibility_payload(platforms=["myspace"]), "unsupported_platform"),
        (visibility_payload(prompts=[], platforms=[]), "prompts_and_platforms_required"),
        (visibility_payload(probes=[{"prompt": "p", "platform": "openai"}]), "choose_probes_or_prompt_platform_matrix"),
        (visibility_payload(prompts=[f"prompt {i}" for i in range(101)]), "too_many_prompts"),
        (visibility_payload(models={"gemini": "latest"}), "model_platform_not_requested"),
        (visibility_payload(models={"openai": "gpt-1"}), "unsupported_model"),
        (visibility_payload(url="http://localhost:8000/admin"), "Unsafe or unsupported URL"),
        (visibility_payload(url=""), "url is required"),
        (visibility_payload(target_entity="  "), "target_entity is required"),
    ]
    for payload, expected in cases:
        with pytest.raises(local_backend.LocalBackendError, match=expected):
            backend.call("/v1/internal/mcp/visibility/runs", payload)
    assert providers.calls == []


def test_explicit_probes_run_with_their_own_model_and_locale(make_backend, providers):
    backend = make_backend()
    created = backend.call(
        "/v1/internal/mcp/visibility/runs",
        visibility_payload(
            prompts=[],
            platforms=[],
            probes=[
                {"prompt": "beste planning tools", "platform": "Gemini", "model": "prior", "language": "NL", "country": "nl"},
                {"prompt": "best planning tools", "platform": "grok"},
            ],
        ),
    )
    status = run_to_end(backend, created["visibility_run"]["run_id"])
    assert status["status"] == "completed"
    by_platform = {call["platform"]: call for call in providers.calls}
    assert by_platform["gemini"]["models"] == {"gemini": "gemini-3.6-flash"}
    assert (by_platform["gemini"]["language"], by_platform["gemini"]["country"]) == ("nl", "NL")
    assert by_platform["grok"]["models"] is None
    assert [probe["model"] for probe in status["probes"]] == ["gemini-3.6-flash", None]


def test_cancel_stops_queued_probes_and_lets_running_ones_finish(make_backend, providers):
    backend = make_backend(SLEEPWALKER_MAX_WORKERS="1")
    providers.block()
    created = backend.call("/v1/internal/mcp/visibility/runs", visibility_payload())
    run_id = created["visibility_run"]["run_id"]
    assert providers.started.acquire(timeout=10)

    cancelled = backend.call(f"/v1/internal/mcp/visibility/runs/{run_id}/cancel", {"user_id": "local-user"})
    assert set(cancelled) == model_fields(engine_service.VisibilityRunCancelResponse)
    assert cancelled["status"] == "running"
    assert cancelled["cancelled_now"] == 3
    assert cancelled["running_probe_count"] == 1
    assert cancelled["queued_probe_count"] == 0
    assert cancelled["already_terminal"] is False
    assert cancelled["billing_pending"] is False
    assert cancelled["released_credits"] == cancelled["settled_credits"] == "0.00"

    providers.release()
    status = run_to_end(backend, run_id)
    assert status["status"] == "partially_completed"
    assert status["succeeded_probe_count"] == 1
    assert status["cancelled_probe_count"] == 3
    assert len(providers.calls) == 1
    assert status["summary"]["total_prompts"] == 1

    again = backend.call(f"/v1/internal/mcp/visibility/runs/{run_id}/cancel", {})
    assert again["already_terminal"] is True
    assert again["status"] == "partially_completed"
    assert again["cancelled_now"] == 0


def test_cancel_before_any_probe_runs_cancels_the_run(make_backend, providers):
    backend = make_backend(SLEEPWALKER_MAX_WORKERS="1")
    providers.block()
    first = backend.call("/v1/internal/mcp/visibility/runs", visibility_payload(prompts=["only one"], platforms=["openai"]))
    assert providers.started.acquire(timeout=10)
    second = backend.call("/v1/internal/mcp/visibility/runs", visibility_payload())
    second_id = second["visibility_run"]["run_id"]

    cancelled = backend.call(f"/v1/internal/mcp/visibility/runs/{second_id}/cancel", {})
    assert cancelled["status"] == "cancelled"
    assert cancelled["cancelled_now"] == 4
    assert cancelled["already_terminal"] is False

    providers.release()
    assert run_to_end(backend, first["visibility_run"]["run_id"])["status"] == "completed"
    second_status = backend.call(status_path(second_id), {"include_probes": True})
    assert second_status["status"] == "cancelled"
    assert [probe["status"] for probe in second_status["probes"]] == ["cancelled"] * 4
    # Nothing ran, so there is no mention rate that could read as 0% visibility.
    assert second_status["summary"] == {}
    assert len(providers.calls) == 1

    with pytest.raises(local_backend.LocalBackendError, match="Visibility run not found"):
        backend.call(f"/v1/internal/mcp/visibility/runs/{uuid.uuid4()}/cancel", {})


def test_idempotency_key_replays_the_first_run(make_backend, providers):
    backend = make_backend()
    first = backend.call("/v1/internal/mcp/visibility/runs", visibility_payload(idempotency_key="weekly-check"))
    run_id = first["visibility_run"]["run_id"]
    run_to_end(backend, run_id)

    replay = backend.call(
        "/v1/internal/mcp/visibility/runs",
        visibility_payload(idempotency_key="weekly-check", prompts=["something else"], platforms=["grok"]),
    )
    assert replay["visibility_run"]["run_id"] == run_id
    assert replay["visibility_run"]["status"] == "completed"
    assert replay["visibility_run"]["probe_count"] == 4
    assert replay["visibility_run"]["prompt_count"] == 2
    assert len(providers.calls) == 4

    keyless = [
        backend.call("/v1/internal/mcp/visibility/runs", visibility_payload(idempotency_key=key))["visibility_run"]["run_id"]
        for key in (None, "", "  ")
    ]
    assert len(set(keyless)) == 3

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(
            lambda _i: backend.call(
                "/v1/internal/mcp/visibility/runs",
                visibility_payload(idempotency_key="parallel-key"),
            )["visibility_run"]["run_id"],
            range(6),
        ))
    assert len(set(ids)) == 1

    content_first = backend.call(
        "/v1/internal/mcp/content-intelligence/runs",
        {"url": "https://example.com/tools", "idempotency_key": "ci-key"},
    )
    content_replay = backend.call(
        "/v1/internal/mcp/content-intelligence/runs",
        {"url": "https://example.com/other", "analysis_depth": "score", "idempotency_key": "ci-key"},
    )
    assert content_replay["content_run"]["run_id"] == content_first["content_run"]["run_id"]
    assert content_replay["content_run"]["analysis_depth"] == "full"


# ---------------------------------------------------------------------------
# Content Intelligence
# ---------------------------------------------------------------------------


def test_content_run_completes_with_a_full_result(make_backend, providers):
    backend = make_backend()
    created = backend.call(
        "/v1/internal/mcp/content-intelligence/runs",
        {"user_id": "local-user", "url": "https://example.com/tools", "analysis_depth": "full", "language": "en", "country": "US"},
    )
    handle = created["content_run"]
    assert set(handle) == model_fields(engine_service.ContentRunCreateResponse)
    assert handle["status"] == "queued"
    assert handle["estimated_credits"] == "0.00"
    assert "followup_tool" not in handle

    final = content_run_to_end(backend, handle["run_id"])
    assert final["status"] == "completed"
    assert final["overall_score"] == 72
    assert final["overall_band"] == "Good"
    assert final["ca_result"] is None
    assert final["explanation"] == "Content Intelligence score: 'Good'. Covers the basics."
    assert set(final) == model_fields(engine_service.ContentRunStatusResponse)

    with_result = content_status(backend, handle["run_id"], include_result=True)
    ca_result = with_result["ca_result"]
    assert ca_result["analysis_depth"] == "full"
    assert ca_result["extraction_engine"] == "static"
    assert ca_result["scores"]["top_recommendations"] == ["Publish clear pricing for teams."]
    assert ca_result["prompt_satisfaction"][0]["gap"] == "No pricing"
    assert "delta" not in ca_result

    row = backend._store.get_content_run(handle["run_id"])
    assert with_result == engine_service._content_run_status_response(row, include_result=True).model_dump()
    listed = backend.call("/v1/internal/mcp/content-intelligence/runs/list", {"status": "completed"})
    light_row = backend._store.list_content_runs(status=None, limit=1, starting_after=None)[0]
    assert listed["runs"] == [engine_service._content_run_list_item(light_row).model_dump()]

    fetch = providers.process_url_calls[-1]
    assert fetch["kwargs"]["run_dir"] is None
    assert fetch["kwargs"]["allow_browser"] is False
    assert fetch["kwargs"]["extraction_mode"] == "ssr_only"


def test_content_run_failures_are_reported(make_backend, providers, monkeypatch):
    backend = make_backend()
    providers.extraction = {"http_status": 403}
    denied = backend.call("/v1/internal/mcp/content-intelligence/runs", {"url": "https://example.com/denied"})
    denied_final = content_run_to_end(backend, denied["content_run"]["run_id"])
    assert denied_final["status"] == "completed"
    assert denied_final["overall_band"] == "denied"
    assert denied_final["explanation"] == "Page returned HTTP 403: access denied"

    def broken_fetch(*_args, **_kwargs):
        raise RuntimeError("connection reset")

    monkeypatch.setattr(local_backend, "process_url", broken_fetch)
    failed = backend.call("/v1/internal/mcp/content-intelligence/runs", {"url": "https://example.com/broken"})
    failed_final = content_run_to_end(backend, failed["content_run"]["run_id"])
    assert failed_final["status"] == "failed"
    assert failed_final["explanation"] == "CI pipeline failed: connection reset"

    with pytest.raises(local_backend.LocalBackendError, match="^url is required$"):
        backend.call("/v1/internal/mcp/content-intelligence/runs", {})
    with pytest.raises(local_backend.LocalBackendError, match="^url is required$"):
        backend.call("/v1/internal/mcp/content-intelligence/runs", {"url": "  "})
    for payload in ({"test_id": str(uuid.uuid4())}, {"url": "https://example.com", "test_id": str(uuid.uuid4())}):
        with pytest.raises(local_backend.LocalBackendError, match="Saved tests") as info:
            backend.call("/v1/internal/mcp/content-intelligence/runs", payload)
        assert "Send url" in info.value.detail
    with pytest.raises(local_backend.LocalBackendError, match="analysis_depth must be score or full"):
        backend.call("/v1/internal/mcp/content-intelligence/runs", {"url": "https://example.com", "analysis_depth": "deep"})


@pytest.mark.parametrize("analysis_depth", ["score", "full"])
def test_content_pipeline_matches_the_engine(monkeypatch, providers, analysis_depth):
    from sleepwalker import ca_recommendations

    monkeypatch.setattr(engine_service, "discover_trends", providers.discover_trends)
    monkeypatch.setattr(engine_service, "score_content", providers.score_content)
    monkeypatch.setattr(engine_service, "generate_ac_prompts", providers.generate_prompts)
    monkeypatch.setattr(engine_service, "analyze_prompt_satisfaction", providers.analyze_prompt_satisfaction)
    monkeypatch.setattr(ca_recommendations, "synthesize_recommendation_items", providers.synthesize_recommendation_items)

    for extraction in (EXTRACTION, {"http_status": 503}, {"http_status": 200, "challenge_detected": True, "challenge_vendor": "Wall"}, {}):
        arguments = dict(
            url="https://example.com/tools",
            extraction=dict(extraction),
            prev_scores=None,
            prev_ca_result=None,
            language="en",
            country="US",
            analysis_depth=analysis_depth,
            include_delta=False,
            log_context="CI run",
        )
        assert local_backend._run_ci_analysis_from_extraction(**arguments) == engine_service._run_ci_analysis_from_extraction(**arguments)


def test_list_pagination_and_cursor_errors(make_backend):
    backend = make_backend()
    ids = [
        backend.call("/v1/internal/mcp/content-intelligence/runs", {"url": f"https://example.com/page-{index}"})["content_run"]["run_id"]
        for index in range(3)
    ]
    first_page = backend.call("/v1/internal/mcp/content-intelligence/runs/list", {"limit": 2})
    assert [run["run_id"] for run in first_page["runs"]] == [ids[2], ids[1]]
    assert first_page["has_more"] is True
    assert first_page["next_starting_after"] == ids[1]

    second_page = backend.call(
        "/v1/internal/mcp/content-intelligence/runs/list",
        {"limit": 2, "starting_after": first_page["next_starting_after"]},
    )
    assert [run["run_id"] for run in second_page["runs"]] == [ids[0]]
    assert second_page["has_more"] is False
    assert second_page["next_starting_after"] is None

    with pytest.raises(local_backend.LocalBackendError, match="starting_after does not match a visible run"):
        backend.call("/v1/internal/mcp/visibility/runs/list", {"starting_after": str(uuid.uuid4())})


# ---------------------------------------------------------------------------
# One-off actions compared with the engine
# ---------------------------------------------------------------------------


class _ProfileQuery:
    def __init__(self, user_id: str) -> None:
        self.user_id = user_id

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, *_args, **_kwargs):
        return self

    def single(self):
        return self

    def execute(self):
        return SimpleNamespace(data={"id": self.user_id, "email": None, "suspended_at": None})


class _ProfileOnlyClient:
    """Just enough of a database client for the engine's account status check."""

    def __init__(self, user_id: str) -> None:
        self.user_id = user_id

    def table(self, _name: str):
        return _ProfileQuery(self.user_id)


def _without_billing(response: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in response.items() if key != "billing"}


def test_one_off_actions_match_the_engine(make_backend, providers, monkeypatch):
    # Local mode has no credits: compare the shapes without the engine's balance check.
    monkeypatch.setattr(engine_service, "ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT", False)
    monkeypatch.setattr(engine_service, "process_url", providers.process_url)
    monkeypatch.setattr(engine_service, "discover_trends", providers.discover_trends)
    monkeypatch.setattr(engine_service, "score_content", providers.score_content)
    monkeypatch.setattr(engine_service, "generate_ac_prompts", providers.generate_prompts)
    backend = make_backend()
    client = _ProfileOnlyClient("local-user")
    user = {"user_id": "local-user", "email": None, "role": "mcp", "mcp_token_id": None}

    serialized = backend.call(
        "/v1/internal/mcp/pages/content/serialize",
        {"url": "example.com/tools", "extraction_mode": "csr", "max_chars": 40, "offset": 3},
    )["serialization"]
    expected = engine_service._serialize_page_content_for_user(
        client, user, url="example.com/tools", extraction_mode="csr", max_chars=40, offset=3,
        request=None, audit_endpoint="test", actor_source="mcp",
    )
    assert serialized == _without_billing(expected)
    assert serialized["content_view_truncated"] is True

    suggested = backend.call(
        "/v1/internal/mcp/visibility/prompts/suggest",
        {"url": "https://example.com/tools", "brand_name": "Example Tools", "language": "en", "country": "US"},
    )["prompt_suggestion"]
    expected = engine_service._suggest_visibility_prompts_for_user(
        client,
        user,
        engine_service.ACGeneratePromptsRequest(url="https://example.com/tools", brand_name="Example Tools", language="en", country="US"),
        None,
        audit_endpoint="test",
        actor_source="mcp",
    )
    assert suggested == _without_billing(expected)

    discovered = backend.call(
        "/v1/internal/mcp/content-intelligence/trends/discover",
        {"url": "https://example.com/tools", "extraction_mode": "ssr", "language": "en", "country": "US"},
    )["trend_discovery"]
    expected = engine_service._discover_content_trends_for_user(
        client, user, url="https://example.com/tools", extraction_mode="ssr", language="en", country="US",
        request=None, audit_endpoint="test", actor_source="mcp",
    )
    assert discovered == _without_billing(expected)

    trends = [{"topic": "AI planning assistants", "description": "d", "relevance": "high", "opportunity": "o"}]
    for supplied in ([], trends):
        scored = backend.call(
            "/v1/internal/mcp/content-intelligence/content/score",
            {"url": "https://example.com/tools", "trends": supplied, "industry": "Software", "language": "en", "country": "US"},
        )["content_score"]
        expected = engine_service._score_content_for_user(
            client, user, url="https://example.com/tools", extraction_mode="ssr", industry="Software",
            trends=supplied, language="en", country="US", request=None, audit_endpoint="test", actor_source="mcp",
        )
        assert scored == _without_billing(expected)
        assert scored["trend_source"] == ("provided" if supplied else "discovered")

    providers.extraction = {"http_status": 503}
    for path, key in (
        ("/v1/internal/mcp/content-intelligence/trends/discover", "trend_discovery"),
        ("/v1/internal/mcp/content-intelligence/content/score", "content_score"),
    ):
        site_error = backend.call(path, {"url": "https://example.com/tools"})[key]
        assert site_error["site_error"] is True
        assert site_error["site_error_message"] == "The page returned HTTP 503."

    providers.extraction = {"http_status": 403}
    blocked = backend.call(
        "/v1/internal/mcp/visibility/prompts/suggest",
        {"url": "https://example.com/tools", "brand_name": "Example Tools"},
    )["prompt_suggestion"]
    assert blocked["blocked"] is True and blocked["prompts"] == []
    assert blocked["blocked_reason"] == "blocked_http_status"

    def broken_fetch(*_args, **_kwargs):
        raise RuntimeError("timed out")

    monkeypatch.setattr(local_backend, "process_url", broken_fetch)
    with pytest.raises(local_backend.LocalBackendError, match="Page extraction failed: timed out"):
        backend.call("/v1/internal/mcp/pages/content/serialize", {"url": "https://example.com/tools"})
    with pytest.raises(local_backend.LocalBackendError, match="extraction_mode must be ssr, csr, or full"):
        backend.call("/v1/internal/mcp/pages/content/serialize", {"url": "https://example.com", "extraction_mode": "pdf"})


def test_prompt_generation_errors_are_reported(make_backend, monkeypatch):
    backend = make_backend()
    monkeypatch.setattr(local_backend, "generate_ac_prompts", lambda **_kwargs: {"prompts": [], "error": "model refused"})
    with pytest.raises(local_backend.LocalBackendError, match="Prompt generation failed: model refused"):
        backend.call(
            "/v1/internal/mcp/visibility/prompts/suggest",
            {"url": "https://example.com/tools", "brand_name": "Example Tools"},
        )


# ---------------------------------------------------------------------------
# Summaries and reports across local runs
# ---------------------------------------------------------------------------


def test_summaries_and_reports_compare_runs_on_the_same_url(make_backend, providers):
    backend = make_backend()
    first = backend.call("/v1/internal/mcp/visibility/runs", visibility_payload(url="https://www.example.com/tools/"))
    first_id = first["visibility_run"]["run_id"]
    run_to_end(backend, first_id)
    providers.mentioned = False
    second = backend.call("/v1/internal/mcp/visibility/runs", visibility_payload(url="https://example.com/tools"))
    second_id = second["visibility_run"]["run_id"]
    run_to_end(backend, second_id)
    other_brand = backend.call(
        "/v1/internal/mcp/visibility/runs",
        visibility_payload(target_entity="Rival", competitors=[], prompts=["rival tools"], platforms=["openai"]),
    )
    run_to_end(backend, other_brand["visibility_run"]["run_id"])
    content = backend.call("/v1/internal/mcp/content-intelligence/runs", {"url": "https://example.com/tools/"})
    content_id = content["content_run"]["run_id"]
    content_run_to_end(backend, content_id)

    summaries = backend.call("/v1/internal/mcp/runs/summaries", {"user_id": "local-user", "days": 30, "limit": 50})
    assert set(summaries) == {"days", "limit", "test_id", "summaries", "excluded_test_types"}
    by_run = {item["run_id"]: item for item in summaries["summaries"]}
    assert [item["run_id"] for item in summaries["summaries"]] == [
        content_id,
        other_brand["visibility_run"]["run_id"],
        second_id,
        first_id,
    ]
    latest = by_run[second_id]
    assert latest["previous_run_id"] == first_id
    assert latest["mention_rate"] == 0
    assert latest["delta_mention_rate"] == -100
    assert latest["meaningful_change"] is True
    assert "mention rate changed by -100 points" in latest["meaningful_change_reasons"]
    assert latest["test_type"] == "ai_citations"
    assert latest["test_id"] is None
    assert latest["brand_name"] == "Example Tools"
    assert latest["ai_platforms"] == "openai,perplexity"
    assert latest["detail_tool"] == "get_sleepwalker_visibility_run_status"
    assert by_run[first_id]["previous_run_id"] is None
    assert by_run[other_brand["visibility_run"]["run_id"]]["previous_run_id"] is None
    assert by_run[content_id]["overall_score"] == 72
    assert by_run[content_id]["detail_tool"] == "get_sleepwalker_content_run_status"

    run_rows = backend._summary_rows([
        {"kind": "ai_citations", "row": {"id": second_id}},
        {"kind": "ai_citations", "row": {"id": first_id}},
    ])
    test = backend._pseudo_test("ai_citations", backend._store.get_visibility_run(second_id))
    expected = engine_service._build_mcp_run_summary(run_rows[second_id], test, run_rows[first_id])
    assert {key: value for key, value in latest.items() if key != "detail_tool"} == expected

    branded = backend.call("/v1/internal/mcp/runs/summaries", {"brand_name": "example tools"})
    assert [item["run_id"] for item in branded["summaries"]] == [second_id, first_id]
    ci_only = backend.call("/v1/internal/mcp/runs/summaries", {"test_type": "content_intelligence"})
    assert [item["run_id"] for item in ci_only["summaries"]] == [content_id]
    with pytest.raises(local_backend.LocalBackendError, match="Leave test_id out"):
        backend.call("/v1/internal/mcp/runs/summaries", {"test_id": str(uuid.uuid4())})
    with pytest.raises(local_backend.LocalBackendError, match="test_type must be content_intelligence or ai_citations"):
        backend.call("/v1/internal/mcp/runs/summaries", {"test_type": "technical_monitoring"})

    report = backend.call("/v1/internal/mcp/reports/by-url", {"url": "example.com/tools", "days": 90, "limit": 5})
    assert set(report) == {"url", "test_type", "days", "limit", "match_count", "matches", "excluded_test_types"}
    assert report["match_count"] == 3
    series = {
        (match["test"]["test_type"], match["test"]["brand_name"]): match
        for match in report["matches"]
    }
    example_series = series[("ai_citations", "Example Tools")]
    assert [run["run_id"] for run in example_series["runs"]] == [second_id, first_id]
    assert example_series["runs"][0]["previous_run_id"] == first_id
    assert example_series["test"]["id"] is None
    assert example_series["test"]["match_type"] == "normalized_url"
    assert example_series["test"]["last_run"] == example_series["runs"][0]["created_at"]
    assert [run["run_id"] for run in series[("content_intelligence", None)]["runs"]] == [content_id]
    assert backend.call("/v1/internal/mcp/reports/by-url", {"url": "https://other.example.net/"})["match_count"] == 0
    only_ci = backend.call("/v1/internal/mcp/reports/by-url", {"url": "example.com/tools", "test_type": "content_intelligence"})
    assert only_ci["match_count"] == 1
    limited = backend.call("/v1/internal/mcp/reports/by-url", {"url": "example.com/tools", "limit": 1})
    limited_series = {(m["test"]["test_type"], m["test"]["brand_name"]): m for m in limited["matches"]}
    assert [run["previous_run_id"] for run in limited_series[("ai_citations", "Example Tools")]["runs"]] == [first_id]


# ---------------------------------------------------------------------------
# Stopped processes, closing and concurrency
# ---------------------------------------------------------------------------


def _simulate_crash(backend: local_backend.LocalBackend) -> None:
    """Drop the process lock without closing, as a killed process would."""

    backend._instance_lock.release()


def test_runs_left_by_a_stopped_process_fail_on_reopen(make_backend, providers, tmp_path):
    data_dir = tmp_path / "data"
    first = make_backend(data_dir=data_dir, SLEEPWALKER_MAX_WORKERS="1")
    providers.block()
    created = first.call("/v1/internal/mcp/visibility/runs", visibility_payload())
    run_id = created["visibility_run"]["run_id"]
    assert providers.started.acquire(timeout=10)
    content = first.call("/v1/internal/mcp/content-intelligence/runs", {"url": "https://example.com/tools"})
    content_id = content["content_run"]["run_id"]
    _simulate_crash(first)

    second = make_backend(data_dir=data_dir)
    status = second.call(status_path(run_id), {"include_probes": True, "include_results": True})
    assert status["status"] == "failed"
    assert status["error_code"] == "process_stopped"
    assert "stopped before this run finished" in status["error_message"]
    assert status["errored_probe_count"] == 1
    assert status["cancelled_probe_count"] == 3
    assert [probe["status"] for probe in status["probes"]] == ["errored", "cancelled", "cancelled", "cancelled"]
    assert all(probe["error_code"] == "process_stopped" for probe in status["probes"])
    assert status["ca_result"]["results_total"] == 1
    assert status["ca_result"]["summary"]["errored_count"] == 1

    content_final = content_status(second, content_id)
    assert content_final["status"] == "failed"
    assert "stopped before this run finished" in content_final["explanation"]

    providers.release()
    time.sleep(0.2)
    assert second.call(status_path(run_id), {})["status"] == "failed"
    listed = second.call("/v1/internal/mcp/visibility/runs/list", {})
    assert listed["runs"][0]["error_code"] == "process_stopped"


def test_runs_of_a_live_process_are_left_alone(make_backend, providers, tmp_path, monkeypatch):
    monkeypatch.setattr(local_backend, "RECOVERY_INTERVAL_SECONDS", 0.0)
    data_dir = tmp_path / "data"
    first = make_backend(data_dir=data_dir, SLEEPWALKER_MAX_WORKERS="1")
    providers.block()
    run_id = first.call("/v1/internal/mcp/visibility/runs", visibility_payload())["visibility_run"]["run_id"]
    assert providers.started.acquire(timeout=10)

    second = make_backend(data_dir=data_dir)
    assert second.call(status_path(run_id), {})["status"] == "running"
    assert second.call("/v1/internal/mcp/visibility/runs/list", {})["runs"][0]["status"] == "running"

    providers.release()
    assert run_to_end(second, run_id)["status"] == "completed"

    providers.block()
    other = first.call("/v1/internal/mcp/visibility/runs", visibility_payload(prompts=["late"], platforms=["grok"]))
    other_id = other["visibility_run"]["run_id"]
    assert providers.started.acquire(timeout=10)
    _simulate_crash(first)
    assert second.call(status_path(other_id), {})["status"] == "failed"


def test_close_marks_unfinished_runs_failed(make_backend, providers, tmp_path):
    data_dir = tmp_path / "data"
    backend = make_backend(data_dir=data_dir, SLEEPWALKER_MAX_WORKERS="1")
    providers.block()
    run_id = backend.call("/v1/internal/mcp/visibility/runs", visibility_payload())["visibility_run"]["run_id"]
    assert providers.started.acquire(timeout=10)
    started = time.monotonic()
    backend.close()
    assert time.monotonic() - started < 5
    providers.release()

    reopened = make_backend(data_dir=data_dir)
    status = reopened.call(status_path(run_id), {"include_probes": True})
    assert status["status"] == "failed"
    assert status["error_code"] == "process_stopped"
    assert not list((data_dir / "locks").glob(f"{backend.instance_id}.lock"))


def test_old_lock_files_of_stopped_processes_are_removed(make_backend, tmp_path):
    data_dir = tmp_path / "data"
    make_backend(data_dir=data_dir).close()
    locks_dir = data_dir / "locks"
    stale = locks_dir / f"{uuid.uuid4().hex}.lock"
    fresh = locks_dir / f"{uuid.uuid4().hex}.lock"
    stale.touch()
    fresh.touch()
    old = time.time() - 3600
    os.utime(stale, (old, old))

    backend = make_backend(data_dir=data_dir)
    assert not stale.exists()
    assert fresh.exists()
    assert (locks_dir / f"{backend.instance_id}.lock").exists()


def test_concurrent_calls_from_many_threads(make_backend, providers):
    backend = make_backend(SLEEPWALKER_MAX_WORKERS="4")
    errors: List[BaseException] = []
    visibility_ids: List[str] = []
    content_ids: List[str] = []
    lock = threading.Lock()

    def worker(index: int) -> None:
        try:
            for step in range(4):
                if (index + step) % 3 == 0:
                    run_id = backend.call(
                        "/v1/internal/mcp/content-intelligence/runs",
                        {"url": f"https://example.com/page-{index}-{step}", "analysis_depth": "score"},
                    )["content_run"]["run_id"]
                    with lock:
                        content_ids.append(run_id)
                else:
                    run_id = backend.call(
                        "/v1/internal/mcp/visibility/runs",
                        visibility_payload(prompts=[f"prompt {index} {step}"], platforms=["openai", "gemini"]),
                    )["visibility_run"]["run_id"]
                    with lock:
                        visibility_ids.append(run_id)
                    backend.call(status_path(run_id), {"include_probes": True, "include_results": True})
                backend.call("/v1/internal/mcp/visibility/runs/list", {"limit": 5})
                backend.call("/v1/internal/mcp/runs/summaries", {"limit": 5})
        except BaseException as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not errors
    assert len(visibility_ids) + len(content_ids) == 32

    for run_id in visibility_ids:
        status = run_to_end(backend, run_id)
        assert status["status"] == "completed"
        assert status["succeeded_probe_count"] == 2
    for run_id in content_ids:
        assert content_run_to_end(backend, run_id)["status"] == "completed"
    assert len(providers.calls) == 2 * len(visibility_ids)


# ---------------------------------------------------------------------------
# Storage failures in background work
# ---------------------------------------------------------------------------


def _failing(method, error: BaseException, times: Optional[int] = None):
    """method, but raising error on the first `times` calls (every call when None)."""

    calls = {"count": 0}

    def wrapper(*args, **kwargs):
        calls["count"] += 1
        if times is None or calls["count"] <= times:
            raise error
        return method(*args, **kwargs)

    wrapper.calls = calls  # type: ignore[attr-defined]
    return wrapper


def _one_probe(**overrides) -> Dict[str, Any]:
    return visibility_payload(prompts=["best planning tools"], platforms=["openai"], **overrides)


@pytest.fixture
def quick_retries(monkeypatch):
    monkeypatch.setattr(local_backend, "STORAGE_RETRY_DELAYS", (0.01, 0.01))


def test_claims_and_results_are_retried_while_the_database_is_locked(make_backend, providers, monkeypatch, quick_retries):
    backend = make_backend()
    store = backend._store
    locked = sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(store, "claim_probe", _failing(store.claim_probe, locked, times=2))
    monkeypatch.setattr(store, "complete_probe", _failing(store.complete_probe, locked, times=2))
    monkeypatch.setattr(store, "claim_content_run", _failing(store.claim_content_run, locked, times=2))
    monkeypatch.setattr(store, "complete_content_run", _failing(store.complete_content_run, locked, times=2))

    run_id = backend.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]
    content_id = backend.call("/v1/internal/mcp/content-intelligence/runs", {"url": "https://example.com/tools"})[
        "content_run"
    ]["run_id"]

    status = run_to_end(backend, run_id)
    assert status["status"] == "completed"
    assert status["summary"]["mention_rate"] == 100
    assert content_run_to_end(backend, content_id)["status"] == "completed"
    assert len(providers.calls) == 1


def test_a_probe_whose_claim_keeps_failing_is_queued_again_later(make_backend, providers, monkeypatch):
    monkeypatch.setattr(local_backend, "STORAGE_RETRY_DELAYS", (0.01,))
    monkeypatch.setattr(local_backend, "RECOVERY_INTERVAL_SECONDS", 0.0)
    backend = make_backend()
    store = backend._store
    # One more failure than the worker's tries: the first worker gives up.
    claim = _failing(store.claim_probe, sqlite3.OperationalError("disk I/O error"), times=2)
    monkeypatch.setattr(store, "claim_probe", claim)

    run_id = backend.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]
    wait_until(lambda: claim.calls["count"] >= 2 and not backend._live_keys())
    assert store.get_visibility_run(run_id)["status"] == "queued"
    assert providers.calls == []

    # The next request finds the queued probe without a worker and queues it again.
    status = run_to_end(backend, run_id)
    assert status["status"] == "completed"
    assert claim.calls["count"] >= 3
    assert len(providers.calls) == 1


def test_a_result_that_cannot_be_written_is_kept_and_written_later(make_backend, providers, monkeypatch, quick_retries):
    monkeypatch.setattr(local_backend, "RECOVERY_INTERVAL_SECONDS", 0.0)
    backend = make_backend()
    store = backend._store
    broken = {"on": True}
    real_complete = store.complete_probe

    def complete_probe(*args, **kwargs):
        if broken["on"]:
            raise sqlite3.OperationalError("database or disk is full")
        return real_complete(*args, **kwargs)

    monkeypatch.setattr(store, "complete_probe", complete_probe)
    run_id = backend.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]
    wait_until(lambda: backend._unsaved_keys() and not backend._live_keys())

    # Still unwritable: the run reads running, and the result stays in memory.
    assert backend.call(status_path(run_id), {})["status"] == "running"
    assert backend._unsaved_keys()

    broken["on"] = False
    status = run_to_end(backend, run_id)
    assert status["status"] == "completed"
    assert status["summary"]["mention_rate"] == 100
    assert not backend._unsaved_keys()
    # The provider was asked once: the kept result was written, not fetched again.
    assert len(providers.calls) == 1


def test_a_content_outcome_that_cannot_be_written_is_kept_and_written_later(
    make_backend, providers, monkeypatch, quick_retries
):
    monkeypatch.setattr(local_backend, "RECOVERY_INTERVAL_SECONDS", 0.0)
    backend = make_backend()
    store = backend._store
    broken = {"on": True}
    real_complete = store.complete_content_run

    def complete_content_run(*args, **kwargs):
        if broken["on"]:
            raise sqlite3.OperationalError("disk I/O error")
        return real_complete(*args, **kwargs)

    monkeypatch.setattr(store, "complete_content_run", complete_content_run)
    run_id = backend.call("/v1/internal/mcp/content-intelligence/runs", {"url": "https://example.com/tools"})[
        "content_run"
    ]["run_id"]
    wait_until(lambda: backend._unsaved_keys() and not backend._live_keys())
    assert content_status(backend, run_id)["status"] == "running"

    broken["on"] = False
    final = content_run_to_end(backend, run_id)
    assert final["status"] == "completed"
    assert final["overall_score"] == 72
    assert len(providers.process_url_calls) == 1


def test_a_result_the_database_rejects_is_replaced_by_a_storage_error(make_backend, providers, monkeypatch, quick_retries):
    backend = make_backend()
    store = backend._store
    real_complete = store.complete_probe
    rejected = []

    def complete_probe(probe_id, worker_id, status, result):
        if status == "succeeded":
            rejected.append(probe_id)
            raise sqlite3.IntegrityError("CHECK constraint failed near sk-proj-AbCdEfGhIjKlMnOp1234")
        return real_complete(probe_id, worker_id, status, result)

    monkeypatch.setattr(store, "complete_probe", complete_probe)
    run_id = backend.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]

    status = run_to_end(backend, run_id)
    # A rejected row is not retried; an error takes its place and the run ends.
    assert len(rejected) == 1
    assert status["status"] == "failed"
    probe = status["probes"][0]
    assert probe["status"] == "errored"
    assert probe["error_code"] == "storage_error"
    assert probe["error_message"].startswith("Could not save this probe result: CHECK constraint failed")
    assert "sk-proj" not in probe["error_message"] and "[redacted]" in probe["error_message"]


def test_a_running_probe_whose_worker_gave_up_is_marked_failed(make_backend, providers, monkeypatch, quick_retries):
    backend = make_backend()
    store = backend._store
    real_complete = store.complete_probe
    # The database rejects both the result and the error that replaces it.
    monkeypatch.setattr(store, "complete_probe", _failing(real_complete, sqlite3.IntegrityError("rejected")))
    run_id = backend.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]
    wait_until(lambda: providers.calls and not backend._live_keys())
    assert store.get_visibility_run(run_id)["status"] == "running"
    assert not backend._unsaved_keys()

    monkeypatch.setattr(store, "complete_probe", real_complete)
    monkeypatch.setattr(local_backend, "RECOVERY_INTERVAL_SECONDS", 0.0)
    status = run_to_end(backend, run_id)
    assert status["status"] == "failed"
    assert status["probes"][0]["error_code"] == "storage_error"
    assert status["probes"][0]["error_message"] == local_backend.STORAGE_ERROR_MESSAGE


def test_cancel_stops_running_probes_whose_worker_gave_up(make_backend, providers, monkeypatch, quick_retries):
    monkeypatch.setattr(local_backend, "RECOVERY_INTERVAL_SECONDS", 3600.0)
    backend = make_backend()
    store = backend._store
    real_complete = store.complete_probe
    monkeypatch.setattr(store, "complete_probe", _failing(real_complete, sqlite3.IntegrityError("rejected")))
    run_id = backend.call(
        "/v1/internal/mcp/visibility/runs", visibility_payload(prompts=["one", "two"], platforms=["openai"])
    )["visibility_run"]["run_id"]
    wait_until(lambda: len(providers.calls) == 2 and not backend._live_keys())
    monkeypatch.setattr(store, "complete_probe", real_complete)
    assert backend.call(status_path(run_id), {})["running_probe_count"] == 2

    cancelled = backend.call(f"/v1/internal/mcp/visibility/runs/{run_id}/cancel", {})
    assert cancelled["status"] == "cancelled"
    assert cancelled["cancelled_now"] == 2
    assert cancelled["running_probe_count"] == 0
    status = backend.call(status_path(run_id), {"include_probes": True})
    assert status["status"] == "cancelled"
    assert [probe["status"] for probe in status["probes"]] == ["cancelled", "cancelled"]


def test_cancel_leaves_probes_with_a_live_worker_running(make_backend, providers):
    backend = make_backend(SLEEPWALKER_MAX_WORKERS="1")
    providers.block()
    run_id = backend.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]
    assert providers.started.acquire(timeout=10)

    cancelled = backend.call(f"/v1/internal/mcp/visibility/runs/{run_id}/cancel", {})
    assert cancelled["status"] == "running"
    assert cancelled["cancelled_now"] == 0 and cancelled["running_probe_count"] == 1

    providers.release()
    assert run_to_end(backend, run_id)["status"] == "completed"


def test_status_reads_do_not_wait_for_a_blocked_write(make_backend, providers, tmp_path, monkeypatch):
    monkeypatch.setattr(local_backend, "RECOVERY_INTERVAL_SECONDS", 3600.0)
    data_dir = tmp_path / "data"
    backend = make_backend(data_dir=data_dir)
    providers.block()
    run_id = backend.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]
    assert providers.started.acquire(timeout=10)

    # Another process holds the database's write lock, so saving the result waits.
    other = sqlite3.connect(data_dir / "sleepwalker.db", isolation_level=None, timeout=10)
    try:
        other.execute("BEGIN IMMEDIATE")
        providers.release()
        time.sleep(0.3)
        started = time.monotonic()
        status = backend.call(status_path(run_id), {"include_probes": True})
        listed = backend.call("/v1/internal/mcp/visibility/runs/list", {})
        assert time.monotonic() - started < 2
        assert status["status"] == "running"
        assert listed["runs"][0]["run_id"] == run_id
    finally:
        with contextlib.suppress(sqlite3.Error):
            other.execute("ROLLBACK")
        other.close()
    assert run_to_end(backend, run_id)["status"] == "completed"


def test_foreground_storage_errors_are_reported_clearly(make_backend, monkeypatch):
    backend = make_backend()
    monkeypatch.setattr(
        backend._store,
        "create_visibility_run",
        _failing(backend._store.create_visibility_run, sqlite3.OperationalError("database is locked")),
    )
    with pytest.raises(local_backend.LocalBackendError, match=r"could not be used \(database is locked\)"):
        backend.call("/v1/internal/mcp/visibility/runs", _one_probe())


# ---------------------------------------------------------------------------
# Stopping
# ---------------------------------------------------------------------------


def _stored_run(data_dir: Path, table: str, run_id: str):
    with contextlib.closing(sqlite3.connect(data_dir / "sleepwalker.db")) as conn:
        return conn.execute(f"SELECT status, error_code FROM {table} WHERE id = ?", (run_id,)).fetchone()


def test_a_stopped_run_with_results_ends_partially_completed(make_backend, providers, tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    second_started = threading.Event()
    release = threading.Event()
    calls: List[Dict[str, Any]] = []

    def query(**kwargs):
        calls.append(kwargs)
        if len(calls) >= 2:
            second_started.set()
            assert release.wait(20)
        return providers.query_citations(**kwargs)

    monkeypatch.setattr(local_backend, "query_citations", query)
    backend = make_backend(data_dir=data_dir, SLEEPWALKER_MAX_WORKERS="1")
    run_id = backend.call(
        "/v1/internal/mcp/visibility/runs",
        visibility_payload(prompts=["one", "two", "three"], platforms=["openai"], idempotency_key="weekly"),
    )["visibility_run"]["run_id"]
    assert second_started.wait(10)
    backend.close()
    release.set()

    reopened = make_backend(data_dir=data_dir)
    status = reopened.call(status_path(run_id), {"include_probes": True})
    assert status["status"] == "partially_completed"
    assert status["error_code"] == "process_stopped"
    assert "idempotency key, use a new one" in status["error_message"]
    assert (status["succeeded_probe_count"], status["errored_probe_count"], status["cancelled_probe_count"]) == (1, 1, 1)
    assert [probe["status"] for probe in status["probes"]] == ["succeeded", "errored", "cancelled"]
    assert status["summary"]["total_prompts"] == 1 and status["summary"]["mention_rate"] == 100
    listed = reopened.call("/v1/internal/mcp/visibility/runs/list", {})["runs"][0]
    assert listed["status"] == "partially_completed" and listed["error_code"] == "process_stopped"
    # The same key still returns the stopped run, as the message says.
    replay = reopened.call("/v1/internal/mcp/visibility/runs", _one_probe(idempotency_key="weekly"))
    assert replay["visibility_run"]["run_id"] == run_id


def test_a_stopped_run_without_results_fails(make_backend, providers, tmp_path):
    data_dir = tmp_path / "data"
    first = make_backend(data_dir=data_dir, SLEEPWALKER_MAX_WORKERS="1")
    providers.block()
    blocker = first.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]
    assert providers.started.acquire(timeout=10)
    waiting = first.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]
    _simulate_crash(first)

    second = make_backend(data_dir=data_dir)
    for run_id, probe_status in ((blocker, "errored"), (waiting, "cancelled")):
        status = second.call(status_path(run_id), {"include_probes": True})
        assert status["status"] == "failed", run_id
        assert status["error_code"] == "process_stopped"
        assert [probe["status"] for probe in status["probes"]] == [probe_status]


def test_close_marks_runs_stopped_before_it_waits_for_provider_calls(make_backend, providers, tmp_path, monkeypatch):
    monkeypatch.setattr(local_backend, "CLOSE_GRACE_SECONDS", 5.0)
    data_dir = tmp_path / "data"
    backend = make_backend(data_dir=data_dir, SLEEPWALKER_MAX_WORKERS="1")
    providers.block()
    run_id = backend.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]
    assert providers.started.acquire(timeout=10)

    closer = threading.Thread(target=backend.close)
    closer.start()
    try:
        stored = wait_until(
            lambda: (row := _stored_run(data_dir, "visibility_runs", run_id)) and row[0] != "running" and row,
            timeout=3,
        )
        # Marked while close() still gives the provider call its grace.
        assert closer.is_alive()
        assert stored == ("failed", "process_stopped")
    finally:
        providers.release()
        closer.join(10)
    assert not closer.is_alive()
    # The late answer does not overwrite the stopped run.
    assert _stored_run(data_dir, "visibility_runs", run_id) == ("failed", "process_stopped")


def test_a_stopping_backend_starts_no_further_content_step(make_backend, providers, tmp_path, monkeypatch):
    monkeypatch.setattr(local_backend, "CLOSE_GRACE_SECONDS", 5.0)
    data_dir = tmp_path / "data"
    trends_started = threading.Event()
    release = threading.Event()
    later_steps: List[str] = []

    def slow_trends(content_view, url=None, language=None, country=None):
        trends_started.set()
        assert release.wait(20)
        return providers.discover_trends(content_view, url=url, language=language, country=country)

    def recording(name, fn):
        def wrapper(*args, **kwargs):
            later_steps.append(name)
            return fn(*args, **kwargs)

        return wrapper

    monkeypatch.setattr(local_backend, "discover_trends", slow_trends)
    monkeypatch.setattr(local_backend, "score_content", recording("score", providers.score_content))
    monkeypatch.setattr(local_backend, "generate_ac_prompts", recording("prompts", providers.generate_prompts))
    backend = make_backend(data_dir=data_dir)
    run_id = backend.call("/v1/internal/mcp/content-intelligence/runs", {"url": "https://example.com/tools"})[
        "content_run"
    ]["run_id"]
    assert trends_started.wait(10)

    closer = threading.Thread(target=backend.close)
    closer.start()
    wait_until(lambda: backend._closing.is_set())
    release.set()
    closer.join(10)

    assert later_steps == []
    reopened = make_backend(data_dir=data_dir)
    final = content_status(reopened, run_id)
    assert final["status"] == "failed"
    assert final["error_code"] == "process_stopped"
    assert final["started_at"] is not None


def test_stop_starts_no_new_work_and_keeps_the_backend_readable(make_backend, providers):
    backend = make_backend(SLEEPWALKER_MAX_WORKERS="1")
    providers.block()
    run_id = backend.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]
    assert providers.started.acquire(timeout=10)

    backend.stop()
    backend.stop()
    status = backend.call(status_path(run_id), {})
    assert status["status"] == "failed" and status["error_code"] == "process_stopped"
    for path, payload in (
        ("/v1/internal/mcp/visibility/runs", _one_probe()),
        ("/v1/internal/mcp/content-intelligence/runs", {"url": "https://example.com/tools"}),
    ):
        with pytest.raises(local_backend.LocalBackendError, match="shutting down"):
            backend.call(path, payload)
    providers.release()


def test_stopped_content_runs_report_process_stopped(make_backend, providers, tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    started = threading.Event()
    release = threading.Event()

    def slow_fetch(url, *args, **kwargs):
        started.set()
        assert release.wait(20)
        return providers.process_url(url, *args, **kwargs)

    monkeypatch.setattr(local_backend, "process_url", slow_fetch)
    first = make_backend(data_dir=data_dir)
    run_id = first.call("/v1/internal/mcp/content-intelligence/runs", {"url": "https://example.com/tools"})[
        "content_run"
    ]["run_id"]
    assert started.wait(10)
    _simulate_crash(first)

    second = make_backend(data_dir=data_dir)
    status = content_status(second, run_id)
    assert status["status"] == "failed"
    assert status["error_code"] == "process_stopped"
    assert "stopped before this run finished" in status["error_message"]
    listed = second.call("/v1/internal/mcp/content-intelligence/runs/list", {})["runs"][0]
    assert listed["error_code"] == "process_stopped" and listed["error_message"] == status["error_message"]
    release.set()


def test_a_crashed_process_leaves_an_unlocked_lock_file(make_backend, tmp_path):
    """A real second process: its lock holds while it runs, and a kill releases it but leaves the file."""

    data_dir = tmp_path / "data"
    backend = make_backend(data_dir=data_dir)
    locks_dir = data_dir / "locks"
    instance_id = uuid.uuid4().hex
    script = textwrap.dedent(
        f"""
        import sys, time
        from pathlib import Path
        sys.path.insert(0, {str(Path(local_store.__file__).parent)!r})
        from local_store import InstanceLock
        lock = InstanceLock(Path({str(locks_dir)!r}), {instance_id!r})
        print("locked", flush=True)
        time.sleep(120)
        """
    )
    child = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "locked"
        run_id = str(uuid.uuid4())
        now = local_store.utc_now()
        backend._store.create_content_run({
            "id": run_id,
            "created_at": now,
            "updated_at": now,
            "status": "queued",
            "url": "https://example.com/tools",
            "owner_instance_id": instance_id,
        })
        lock_path = locks_dir / f"{instance_id}.lock"
        assert local_store.instance_is_alive(locks_dir, instance_id)
        assert lock_path.exists()
        with pytest.raises(RuntimeError, match="Another process holds this instance lock"):
            local_store.InstanceLock(locks_dir, instance_id)
        backend._recover_abandoned_runs()
        assert content_status(backend, run_id)["status"] == "queued"

        child.kill()
        child.wait(timeout=10)
        # The crash left the file behind, but nobody holds its lock any more.
        assert lock_path.exists()
        backend._recover_abandoned_runs()
        status = content_status(backend, run_id)
        assert status["status"] == "failed" and status["error_code"] == "process_stopped"
        assert not lock_path.exists()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


# ---------------------------------------------------------------------------
# Summaries skip runs without results; series keep the page's identity
# ---------------------------------------------------------------------------


def test_summaries_compare_only_runs_that_finished_with_results(make_backend, providers, monkeypatch):
    backend = make_backend(SLEEPWALKER_MAX_WORKERS="1")
    first_id = backend.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]
    assert run_to_end(backend, first_id)["status"] == "completed"

    # Another brand keeps the only worker busy, so the next runs wait.
    providers.block()
    blocker_id = backend.call(
        "/v1/internal/mcp/visibility/runs", _one_probe(target_entity="Rival", competitors=[])
    )["visibility_run"]["run_id"]
    assert providers.started.acquire(timeout=10)
    cancelled_id = backend.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]
    assert backend.call(f"/v1/internal/mcp/visibility/runs/{cancelled_id}/cancel", {})["status"] == "cancelled"
    waiting_id = backend.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]

    def rows():
        summaries = backend.call("/v1/internal/mcp/runs/summaries", {})["summaries"]
        report = backend.call("/v1/internal/mcp/reports/by-url", {"url": "https://example.com/tools"})
        series = next(m for m in report["matches"] if m["test"]["brand_name"] == "Example Tools")
        return {row["run_id"]: row for row in summaries}, {row["run_id"]: row for row in series["runs"]}

    for by_run in rows():
        for run_id, status in ((cancelled_id, "cancelled"), (waiting_id, "queued")):
            row = by_run[run_id]
            assert row["status"] == status
            assert row["previous_run_id"] == first_id
            assert row["mention_rate"] is None and row["overall_score"] is None and row["overall_band"] is None
            assert row["delta_mention_rate"] is None
            assert row["platform_rates"] == {} and row["platform_deltas"] == {}
            assert row["visibility_metrics"]["mention_rate"] is None
            assert row["meaningful_change"] is False and row["meaningful_change_reasons"] == []
        assert by_run[first_id]["previous_run_id"] is None
        assert by_run[first_id]["mention_rate"] == 100

    providers.release()
    assert run_to_end(backend, waiting_id)["status"] == "completed"
    assert run_to_end(backend, blocker_id)["status"] == "completed"
    for by_run in rows():
        latest = by_run[waiting_id]
        # Compared with the first run, not with the cancelled one in between.
        assert latest["previous_run_id"] == first_id
        assert latest["mention_rate"] == 100 and latest["delta_mention_rate"] == 0
        assert latest["meaningful_change"] is False
        assert by_run[cancelled_id]["previous_run_id"] == first_id


def test_content_summaries_skip_failed_runs(make_backend, providers, monkeypatch):
    backend = make_backend()
    url = {"url": "https://example.com/tools"}
    first_id = backend.call("/v1/internal/mcp/content-intelligence/runs", url)["content_run"]["run_id"]
    assert content_run_to_end(backend, first_id)["status"] == "completed"

    real_fetch = local_backend.process_url

    def broken_fetch(*_args, **_kwargs):
        raise RuntimeError("connection reset")

    monkeypatch.setattr(local_backend, "process_url", broken_fetch)
    failed_id = backend.call("/v1/internal/mcp/content-intelligence/runs", url)["content_run"]["run_id"]
    assert content_run_to_end(backend, failed_id)["status"] == "failed"
    monkeypatch.setattr(local_backend, "process_url", real_fetch)
    last_id = backend.call("/v1/internal/mcp/content-intelligence/runs", url)["content_run"]["run_id"]
    assert content_run_to_end(backend, last_id)["status"] == "completed"

    by_run = {
        row["run_id"]: row
        for row in backend.call("/v1/internal/mcp/runs/summaries", {"test_type": "content_intelligence"})["summaries"]
    }
    failed = by_run[failed_id]
    assert failed["previous_run_id"] == first_id
    assert failed["overall_score"] is None and failed["delta_overall_score"] is None
    assert failed["band_changed"] is False
    assert failed["meaningful_change"] is False and failed["meaningful_change_reasons"] == []
    last = by_run[last_id]
    assert last["previous_run_id"] == first_id
    assert last["delta_overall_score"] == 0 and last["band_changed"] is False


def test_series_keep_the_path_case_and_the_query():
    key = local_backend._canonical_url_key
    assert key("https://www.example.com/item/?id=1") == key("http://example.com/item?id=1")
    assert key("https://EXAMPLE.com/item?id=1") == key("example.com/item?id=1")
    assert key("https://example.com/item?id=1") != key("https://example.com/item?id=2")
    assert key("https://example.com/item?id=1") != key("https://example.com/item")
    assert key("https://example.com/Docs") != key("https://example.com/docs")
    assert key("https://example.com/p?b=2&a=1") == key("https://example.com/p?a=1&b=2")
    assert key(
        "https://example.com/p?a=1&utm_source=news&UTM_Medium=mail&gclid=x&fbclid=y&msclkid=z"
    ) == key("https://example.com/p?a=1")
    assert key("https://example.com/?utm_campaign=launch") == key("https://example.com")
    assert key("https://example.com/p#section") == key("https://example.com/p")


def test_runs_on_different_queries_or_letter_case_form_different_series(make_backend, providers):
    backend = make_backend()
    ids = {}
    for url in (
        "https://example.com/item?id=1",
        "https://example.com/item?id=2",
        "https://example.com/Docs",
        "https://example.com/docs",
        "https://example.com/item?utm_source=news&id=1",
    ):
        ids[url] = backend.call("/v1/internal/mcp/visibility/runs", _one_probe(url=url))["visibility_run"]["run_id"]
        run_to_end(backend, ids[url])

    by_run = {row["run_id"]: row for row in backend.call("/v1/internal/mcp/runs/summaries", {})["summaries"]}
    assert by_run[ids["https://example.com/item?id=2"]]["previous_run_id"] is None
    assert by_run[ids["https://example.com/docs"]]["previous_run_id"] is None
    # Tracking parameters and their order do not make a new page.
    assert (
        by_run[ids["https://example.com/item?utm_source=news&id=1"]]["previous_run_id"]
        == ids["https://example.com/item?id=1"]
    )
    # The URL lookup ignores the query and letter case, and lists each series on its own.
    report = backend.call("/v1/internal/mcp/reports/by-url", {"url": "https://example.com/item"})
    assert report["match_count"] == 2
    assert sorted(len(match["runs"]) for match in report["matches"]) == [1, 2]


# ---------------------------------------------------------------------------
# Private data folder
# ---------------------------------------------------------------------------


@posix_only
def test_an_existing_data_folder_and_database_are_made_private(make_backend, tmp_path, caplog):
    data_dir = tmp_path / "data"
    make_backend(data_dir=data_dir).close()
    wal = data_dir / "sleepwalker.db-wal"
    wal.touch()
    os.chmod(data_dir, 0o755)
    os.chmod(data_dir / "locks", 0o777)
    os.chmod(data_dir / "sleepwalker.db", 0o644)
    os.chmod(wal, 0o664)

    with caplog.at_level(logging.WARNING, logger="local_store"):
        backend = make_backend(data_dir=data_dir)
    assert backend.call("/v1/internal/mcp/visibility/runs/list", {})["runs"] == []

    assert stat.S_IMODE(os.stat(data_dir).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(data_dir / "locks").st_mode) == 0o700
    assert stat.S_IMODE(os.stat(data_dir / "sleepwalker.db").st_mode) == 0o600
    if wal.exists():
        assert stat.S_IMODE(os.stat(wal).st_mode) == 0o600
    assert "Made" in caplog.text and str(data_dir) in caplog.text and "0o755" in caplog.text


@posix_only
def test_a_data_folder_or_database_of_another_user_is_refused(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir(mode=0o700)
    monkeypatch.setattr(local_store, "_current_uid", lambda: os.getuid() + 1)
    with pytest.raises(local_backend.LocalBackendError, match="belongs to another user") as info:
        local_backend.LocalBackend(data_dir=data_dir, environ=FAKE_KEYS)
    assert "SLEEPWALKER_DATA_DIR" in info.value.detail
    assert not (data_dir / "sleepwalker.db").exists()

    database = tmp_path / "sleepwalker.db"
    database.touch(mode=0o600)
    with pytest.raises(local_store.UnsafeDataPath, match="belongs to another user"):
        local_store.ensure_private_file(database)


# ---------------------------------------------------------------------------
# Error text never carries keys
# ---------------------------------------------------------------------------


def test_redact_secrets_removes_key_like_text_and_caps_the_length():
    secrets = {
        "openai": "sk-AbCdEfGhIjKlMnOp0123",
        "openai project": "sk-proj-AbCdEfGhIjKlMnOp0123_xyz",
        "perplexity": "pplx-0123456789abcdef",
        "xai": "xai-ABCDEFGHIJKLMNOP",
        "google": "AIzaSyA1234567890abcdefghijklmnopqrst",
        "bearer": "abc.def-ghi_jkl",
        "configured": "my-own-configured-value",
    }
    text = (
        f"Incorrect API key provided: {secrets['openai']}. Project: {secrets['openai project']}. "
        f"url=https://api.example/v1?key={secrets['google']}&k={secrets['perplexity']} {secrets['xai']} "
        f"Authorization: Bearer {secrets['bearer']} value={secrets['configured']} "
        "task-1234567890 risk-assessment-tool sk-short"
    )
    redacted = local_backend.redact_secrets(text, [secrets["configured"], "short", ""])

    for name, secret in secrets.items():
        assert secret not in redacted, name
    assert "Bearer [redacted]" in redacted
    # Words that only contain a key prefix stay, and so do short values.
    assert "task-1234567890" in redacted and "risk-assessment-tool" in redacted and "sk-short" in redacted

    long_text = local_backend.redact_secrets("x" * 5000)
    assert len(long_text) == local_backend.MAX_ERROR_CHARS and long_text.endswith("…")


def test_answers_with_characters_that_cannot_be_saved_are_stored_cleaned(make_backend, providers, monkeypatch):
    # Half of an emoji pair and a NUL, added after the parser ran, so only the
    # storage cleaning in local_store can save the result.
    half, nul, replacement = chr(0xD83D), chr(0), chr(0xFFFD)

    def odd_provider(**kwargs):
        result = providers.query_citations(**kwargs)
        item = result["results"][0]
        item["response_text"] += f" {half}{nul}"
        item["citations"].append(f"https://odd.example/{half}")
        return result

    monkeypatch.setattr(local_backend, "query_citations", odd_provider)
    backend = make_backend()
    run_id = backend.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]
    status = run_to_end(backend, run_id)
    assert status["status"] == "completed", status
    answer = backend.call(f"/v1/internal/mcp/runs/{run_id}/prompt-response", {"result_index": 0})
    assert answer["response_text"].endswith(f" {replacement}")
    assert f"https://odd.example/{replacement}" in answer["citations"]
    backend.close()


def test_provider_and_page_errors_are_redacted_before_they_are_stored_or_returned(
    make_backend, providers, tmp_path, monkeypatch
):
    key = FAKE_KEYS["OPENAI_API_KEY"]
    leak = f"401 for https://api.example/v1?key={key} Bearer sk-proj-AbCdEfGhIjKlMnOp1234 " + "x" * 3000

    def leaky_provider(**_kwargs):
        raise RuntimeError(leak)

    def leaky_fetch(*_args, **_kwargs):
        raise RuntimeError(leak)

    monkeypatch.setattr(local_backend, "query_citations", leaky_provider)
    data_dir = tmp_path / "data"
    backend = make_backend(data_dir=data_dir)
    run_id = backend.call("/v1/internal/mcp/visibility/runs", _one_probe())["visibility_run"]["run_id"]
    status = run_to_end(backend, run_id)
    full = backend.call(status_path(run_id), {"include_results": True})
    monkeypatch.setattr(local_backend, "process_url", leaky_fetch)
    content_id = backend.call("/v1/internal/mcp/content-intelligence/runs", {"url": "https://example.com/tools"})[
        "content_run"
    ]["run_id"]
    content = content_run_to_end(backend, content_id)
    with pytest.raises(local_backend.LocalBackendError) as info:
        backend.call("/v1/internal/mcp/pages/content/serialize", {"url": "https://example.com/tools"})

    texts = [
        status["probes"][0]["error_message"],
        full["ca_result"]["results"][0]["error"],
        content["explanation"],
        content["error_message"],
        info.value.detail,
    ]
    for text in texts:
        assert key not in text and "sk-proj" not in text, text[:200]
        assert "[redacted]" in text
        assert len(text) <= local_backend.MAX_ERROR_CHARS
    backend.close()
    stored = b"".join(path.read_bytes() for path in data_dir.glob("sleepwalker.db*"))
    assert key.encode() not in stored and b"sk-proj-AbCdEf" not in stored
