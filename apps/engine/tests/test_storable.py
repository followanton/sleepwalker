"""
Tests for storable text: a character that cannot be saved never stops a write.

Postgres rejects NUL, and a lone surrogate (half of an emoji pair) cannot be
encoded as UTF-8. Covers sleepwalker/storable.py, the AI Visibility parser
that cleans answers where they are built, the engine's Supabase client and API
responses, and local mode's SQLite connection. The characters are built from
their code points. No external calls.
"""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

import engine_service
import local_store
from sleepwalker import ac_query
from sleepwalker.storable import storable_json, storable_text

NUL = chr(0)
HIGH = chr(0xD83D)  # first half of an emoji pair
LOW = chr(0xDE00)  # second half
EMOJI = chr(0x1F600)
REPLACEMENT = chr(0xFFFD)
RIGHT_TO_LEFT = "".join(chr(code) for code in (0x627, 0x644, 0x639, 0x631, 0x628, 0x64A, 0x629))
DIRECTION_MARKS = chr(0x200F) + chr(0x202B)


def _send_like_httpx(value):
    """httpx sends request bodies as json.dumps(ensure_ascii=False) in UTF-8."""

    return json.dumps(value, ensure_ascii=False).encode("utf-8")


class TestStorableText:
    def test_nul_is_removed_and_lone_halves_are_marked(self):
        assert storable_text(f"a{NUL}b{HIGH}c{LOW}d") == f"ab{REPLACEMENT}c{REPLACEMENT}d"

    def test_two_halves_that_belong_together_become_the_emoji(self):
        assert storable_text(f"smile {HIGH}{LOW}") == f"smile {EMOJI}"

    @pytest.mark.parametrize(
        "text",
        ["plain", "", "line one\nline two\tafter a tab", f"emoji {EMOJI}", "caf" + chr(0xE9),
         f"{RIGHT_TO_LEFT} {DIRECTION_MARKS} mixed"],
    )
    def test_ordinary_text_is_kept_as_it_is(self, text):
        assert storable_text(text) is text

    def test_cleaned_text_can_be_sent_and_stored(self):
        cleaned = storable_text(f"{NUL}{HIGH}x{LOW}")
        _send_like_httpx(cleaned)
        assert "\\u0000" not in json.dumps(cleaned)


class TestStorableJson:
    def test_nested_values_and_keys_are_cleaned(self):
        value = {"text": f"a{NUL}", f"key{HIGH}": [f"b{LOW}", 1, None, True, 2.5, ("t", f"u{NUL}")], "n": 3}
        cleaned = storable_json(value)
        assert cleaned == {
            "text": "a",
            f"key{REPLACEMENT}": [f"b{REPLACEMENT}", 1, None, True, 2.5, ["t", "u"]],
            "n": 3,
        }
        _send_like_httpx(cleaned)

    def test_clean_values_come_back_as_they_are(self):
        value = {"results": [{"response_text": f"fine {EMOJI}", "citations": ["https://a.example"]}]}
        assert storable_json(value) is value
        assert storable_json(None) is None
        assert storable_json(5) == 5


class _Recorder:
    """Stands in for the Supabase client and its query builders and records every call."""

    auth = "auth client"

    def __init__(self):
        self.calls = []

    def table(self, name):
        self.calls.append(("table", name))
        return self

    def insert(self, json, **options):
        self.calls.append(("insert", json, options))
        return self

    def update(self, json, **options):
        self.calls.append(("update", json, options))
        return self

    def upsert(self, json, **options):
        self.calls.append(("upsert", json, options))
        return self

    def rpc(self, fn, params=None, **options):
        self.calls.append(("rpc", fn, params, options))
        return self

    def select(self, columns):
        self.calls.append(("select", columns))
        return self

    def eq(self, column, value):
        self.calls.append(("eq", column, value))
        return self

    def execute(self):
        return SimpleNamespace(data=[])


BAD_RESULT = {
    "response_text": f"Acme{NUL} leads {HIGH}",
    "citations": [f"https://acme.example/{LOW}"],
    "error_message": None,
}
CLEAN_RESULT = {
    "response_text": f"Acme leads {REPLACEMENT}",
    "citations": [f"https://acme.example/{REPLACEMENT}"],
    "error_message": None,
}


class TestEngineDatabaseWrites:
    def test_every_write_is_cleaned_and_reads_pass_through(self):
        inner = _Recorder()
        client = engine_service._StorableSupabaseClient(inner)
        client.table("visibility_probe_results").insert(BAD_RESULT).execute()
        client.table("runs").update(json={"ca_result": BAD_RESULT}).eq("id", "r1").execute()
        client.table("runs").upsert([BAD_RESULT], on_conflict="id").execute()
        client.rpc("complete_visibility_probe", {"p_result": BAD_RESULT}).execute()
        client.rpc("complete_visibility_probe", params={"p_result": BAD_RESULT}).execute()
        client.table("runs").select("*").eq("id", "r1").execute()

        assert inner.calls == [
            ("table", "visibility_probe_results"),
            ("insert", CLEAN_RESULT, {}),
            ("table", "runs"),
            ("update", {"ca_result": CLEAN_RESULT}, {}),
            ("eq", "id", "r1"),
            ("table", "runs"),
            ("upsert", [CLEAN_RESULT], {"on_conflict": "id"}),
            ("rpc", "complete_visibility_probe", {"p_result": CLEAN_RESULT}, {}),
            ("rpc", "complete_visibility_probe", {"p_result": CLEAN_RESULT}, {}),
            ("table", "runs"),
            ("select", "*"),
            ("eq", "id", "r1"),
        ]
        assert client.auth == "auth client"
        assert BAD_RESULT["response_text"].endswith(HIGH), "the caller's own value is not changed"

    def test_the_engine_client_is_wrapped(self, monkeypatch):
        import supabase

        inner = _Recorder()
        monkeypatch.setattr(engine_service, "SUPABASE_URL", "http://127.0.0.1:54321")
        monkeypatch.setattr(engine_service, "SUPABASE_SERVICE_ROLE_KEY", "local-test-value")
        monkeypatch.setattr(supabase, "create_client", lambda url, key: inner)
        engine_service._get_supabase_client().table("runs").insert({"explanation": f"x{NUL}"}).execute()
        assert inner.calls == [("table", "runs"), ("insert", {"explanation": "x"}, {})]


class _CountBody(BaseModel):
    """Request body for the 422 test. Defined here, not in the test, so FastAPI
    can resolve the annotation and reads it from the body."""

    count: int


class TestEngineResponses:
    def test_a_response_with_a_lone_half_is_sent_cleaned(self):
        path = "/test-storable-response"
        engine_service.app.add_api_route(path, lambda: {"answer": f"Acme {HIGH}", "emoji": EMOJI}, methods=["GET"])
        try:
            response = TestClient(engine_service.app).get(path)
        finally:
            engine_service.app.router.routes[:] = [
                route for route in engine_service.app.router.routes if getattr(route, "path", None) != path
            ]
        assert response.status_code == 200
        assert response.json() == {"answer": f"Acme {REPLACEMENT}", "emoji": EMOJI}

    def test_an_error_with_a_lone_half_keeps_its_status(self):
        path = "/test-storable-error"

        def fail():
            raise engine_service.HTTPException(status_code=502, detail=f"Page extraction failed: {HIGH}")

        engine_service.app.add_api_route(path, fail, methods=["GET"])
        try:
            response = TestClient(engine_service.app, raise_server_exceptions=False).get(path)
        finally:
            engine_service.app.router.routes[:] = [
                route for route in engine_service.app.router.routes if getattr(route, "path", None) != path
            ]
        assert response.status_code == 502
        assert response.json() == {"detail": f"Page extraction failed: {REPLACEMENT}"}

    def test_rejected_input_with_a_lone_half_is_still_a_422(self):
        # The JSON escape \ud83d is valid JSON text, but it decodes to half of
        # an emoji pair. FastAPI's own 422 response repeats the rejected input
        # and would fail to encode it, which turns the 422 into a 500.
        path = "/test-storable-validation"

        def needs_a_number(body: _CountBody):
            return {"count": body.count}

        engine_service.app.add_api_route(path, needs_a_number, methods=["POST"])
        try:
            response = TestClient(engine_service.app, raise_server_exceptions=False).post(
                path, content='{"count": "x\\ud83d"}', headers={"content-type": "application/json"}
            )
        finally:
            engine_service.app.router.routes[:] = [
                route for route in engine_service.app.router.routes if getattr(route, "path", None) != path
            ]
        assert response.status_code == 422
        assert response.json()["detail"][0]["input"] == f"x{REPLACEMENT}"

    def test_without_the_handler_the_422_would_fail(self):
        import asyncio

        from fastapi.exception_handlers import request_validation_exception_handler
        from fastapi.exceptions import RequestValidationError

        error = RequestValidationError(
            [{"type": "int_parsing", "loc": ("body", "count"), "msg": "Input should be an integer", "input": f"x{HIGH}"}]
        )
        with pytest.raises(UnicodeEncodeError):
            asyncio.run(request_validation_exception_handler(None, error))

    def test_ordinary_errors_are_unchanged(self):
        path = "/test-storable-plain-error"

        def fail():
            raise engine_service.HTTPException(status_code=404, detail="Not found", headers={"x-test": "1"})

        engine_service.app.add_api_route(path, fail, methods=["GET"])
        try:
            response = TestClient(engine_service.app, raise_server_exceptions=False).get(path)
        finally:
            engine_service.app.router.routes[:] = [
                route for route in engine_service.app.router.routes if getattr(route, "path", None) != path
            ]
        assert response.status_code == 404
        assert response.json() == {"detail": "Not found"}
        assert response.headers["x-test"] == "1"

    def test_without_it_the_response_would_fail(self):
        from fastapi.responses import JSONResponse

        with pytest.raises(UnicodeEncodeError):
            JSONResponse({"answer": f"Acme {HIGH}"})

    def test_ordinary_responses_are_encoded_as_before(self):
        content = {"answer": f"{RIGHT_TO_LEFT} {EMOJI}", "n": 1}
        expected = json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        assert engine_service._StorableJSONResponse(content).body == expected


class TestAnswersAreCleanedWhereTheyAreBuilt:
    def test_prompt_result(self):
        result = ac_query._build_prompt_result(
            f"Best tools{NUL}?",
            f"Acme{NUL} leads {HIGH}today",
            [f"https://acme.example/{NUL}", f"https://b.example/{LOW}", "https://acme.example/", None],
            "Acme",
            "https://acme.example/",
            "acme.example",
            10,
            1.0,
        )
        assert result["prompt"] == "Best tools?"
        assert result["response_text"] == f"Acme leads {REPLACEMENT}today"
        assert result["citations"] == ["https://acme.example/", f"https://b.example/{REPLACEMENT}"]
        assert result["body_mentions"]["brand_mentioned"] is True
        assert result["citation_mentions"]["url_mentioned"] is True
        _send_like_httpx(result)

    def test_error_result(self):
        result = ac_query._error_prompt_result(f"q{NUL}", f"provider said {HIGH}")
        assert result["prompt"] == "q"
        assert result["error"] == f"provider said {REPLACEMENT}"


class TestLocalStore:
    def test_the_connection_cleans_every_text_parameter(self, tmp_path):
        conn = sqlite3.connect(str(tmp_path / "t.db"), factory=local_store._StorableConnection)
        try:
            conn.execute("CREATE TABLE t (a TEXT, b TEXT, n INTEGER)")
            conn.execute("INSERT INTO t VALUES (?, ?, ?)", (f"x{HIGH}", f"y{NUL}z", 3))
            conn.execute("INSERT INTO t VALUES (:a, :b, :n)", {"a": LOW, "b": "plain", "n": 4})
            conn.executemany("INSERT INTO t VALUES (?, ?, ?)", [(f"m{HIGH}{LOW}", "q", 5)])
            rows = conn.execute("SELECT a, b, n FROM t ORDER BY n").fetchall()
        finally:
            conn.close()
        assert rows == [(f"x{REPLACEMENT}", "yz", 3), (REPLACEMENT, "plain", 4), (f"m{EMOJI}", "q", 5)]

    def test_without_it_the_write_would_fail(self, tmp_path):
        conn = sqlite3.connect(str(tmp_path / "t.db"))
        try:
            conn.execute("CREATE TABLE t (a TEXT)")
            with pytest.raises(UnicodeEncodeError):
                conn.execute("INSERT INTO t VALUES (?)", (f"x{HIGH}",))
        finally:
            conn.close()
