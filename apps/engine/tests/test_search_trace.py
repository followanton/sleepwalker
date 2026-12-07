"""
Tests for search traces: the web searches an AI platform reports per answer.

Covers sleepwalker/search_trace.py (provider shapes, limits, stored-trace
checks), the four visibility probes that record traces, and the engine and
local mode paths that store and return them. Provider responses are small
synthetic copies of the shapes the providers return. No external calls.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from openai.types.responses import Response

import engine_service
import local_views
from sleepwalker import ac_query, search_trace
from sleepwalker.search_trace import (
    MAX_OPENED_PAGES,
    MAX_QUERIES,
    MAX_QUERY_CHARS,
    MAX_SEARCHES,
    MAX_SOURCES,
    MAX_TITLE_CHARS,
    MAX_URL_CHARS,
    capture_off_trace,
    gemini_search_trace_enabled,
    gemini_trace,
    normalize_search_trace,
    perplexity_agent_trace,
    responses_api_trace,
    strip_provider_tracking,
    without_search_trace,
    without_source_lists,
)


def _responses_payload(output, *, model="gpt-6-luna"):
    return {
        "id": "resp_test",
        "created_at": 0,
        "model": model,
        "object": "response",
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "output": output,
        "usage": {
            "input_tokens": 1000,
            "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
            "output_tokens": 100,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 1100,
        },
    }


def _search_call(call_id, *, queries=None, query=None, sources=None):
    action = {"type": "search"}
    if queries is not None:
        action["queries"] = queries
    if query is not None:
        action["query"] = query
    if sources is not None:
        action["sources"] = [{"type": "url", "url": url} for url in sources]
    return {"type": "web_search_call", "id": call_id, "status": "completed", "action": action}


def _message(text, citations=()):
    return {
        "type": "message",
        "id": "msg_1",
        "role": "assistant",
        "status": "completed",
        "content": [{
            "type": "output_text",
            "text": text,
            "annotations": [
                {"type": "url_citation", "url": url, "title": "", "start_index": 0, "end_index": 1}
                for url in citations
            ],
        }],
    }


OPENAI_SEARCHES = [
    _search_call(
        "ws_1",
        queries=["best uptime monitors", "uptime kuma vs gatus"],
        query="best uptime monitors",
        sources=[
            "https://www.uptime-guide.example/tools?utm_source=openai",
            "https://www.uptime-guide.example/tools",
            "https://github.example/louislam/uptime-kuma",
        ],
    ),
    _search_call(
        "ws_2",
        queries=["gatus status page"],
        query="gatus status page",
        sources=["https://github.example/TwiN/gatus/", "https://github.example/louislam/uptime-kuma"],
    ),
]


class TestResponsesApiTrace:
    def test_openai_searches_keep_order_grouping_and_distinct_pages(self):
        response = Response.model_validate(_responses_payload(OPENAI_SEARCHES + [_message("Answer.")]))
        trace = responses_api_trace(response)
        assert trace == {
            "version": 1,
            "status": "reported",
            "searches": [
                {
                    "queries": ["best uptime monitors", "uptime kuma vs gatus"],
                    "sources": [
                        {"url": "https://www.uptime-guide.example/tools"},
                        {"url": "https://github.example/louislam/uptime-kuma"},
                    ],
                },
                {
                    "queries": ["gatus status page"],
                    "sources": [
                        {"url": "https://github.example/TwiN/gatus/"},
                        {"url": "https://github.example/louislam/uptime-kuma"},
                    ],
                },
            ],
            "opened_pages": [],
            "search_count": 2,
            "query_count": 3,
            "source_count": 3,
            "opened_page_count": 0,
            "sources_reported": True,
            "truncated": False,
        }

    def test_xai_reports_one_query_per_search(self):
        # xAI's Responses API sends queries as null and the query on its own.
        payload = _responses_payload([
            {
                "type": "web_search_call",
                "id": "ws_a",
                "status": "completed",
                "action": {"type": "search", "queries": None, "query": "open source uptime tools",
                           "sources": [{"type": "url", "url": "https://tools.example/uptime"}]},
            },
            {
                "type": "web_search_call",
                "id": "ws_b",
                "status": "completed",
                "action": {"type": "search", "queries": None, "query": "uptime kuma alternatives",
                           "sources": []},
            },
            _message("Answer."),
        ], model="grok-4.3")
        trace = responses_api_trace(payload)
        assert trace["status"] == "reported"
        assert [search["queries"] for search in trace["searches"]] == [
            ["open source uptime tools"], ["uptime kuma alternatives"],
        ]
        assert trace["searches"][1]["sources"] == []
        assert trace["search_count"] == 2
        assert trace["query_count"] == 2
        assert trace["source_count"] == 1

    def test_pages_the_model_opened_are_listed_once(self):
        response = Response.model_validate(_responses_payload([
            {"type": "web_search_call", "id": "ws_1", "status": "completed",
             "action": {"type": "open_page", "url": "https://docs.example/guide"}},
            {"type": "web_search_call", "id": "ws_2", "status": "completed",
             "action": {"type": "find_in_page", "url": "https://docs.example/guide/", "pattern": "pricing"}},
            {"type": "web_search_call", "id": "ws_3", "status": "completed",
             "action": {"type": "open_page", "url": None}},
            _message("Answer."),
        ]))
        trace = responses_api_trace(response)
        assert trace["status"] == "reported"
        assert trace["searches"] == []
        assert trace["opened_pages"] == ["https://docs.example/guide"]

    def test_queries_without_pages_say_the_pages_were_not_reported(self):
        response = Response.model_validate(_responses_payload([
            _search_call("ws_1", queries=["uptime tools"], query="uptime tools"),
            _message("Answer."),
        ]))
        trace = responses_api_trace(response)
        assert trace["searches"] == [{"queries": ["uptime tools"], "sources": []}]
        assert trace["sources_reported"] is False

    def test_no_search_call_means_no_searches(self):
        response = Response.model_validate(_responses_payload([_message("Answer.")]))
        assert responses_api_trace(response)["status"] == "no_searches"

    def test_a_search_with_nothing_usable_is_not_counted(self):
        trace = responses_api_trace({"output": [
            _search_call("ws_1", queries=["  ", ""], sources=["javascript:alert(1)"]),
            _search_call("ws_2", queries=["uptime tools"]),
        ]})
        assert trace["search_count"] == 1
        assert trace["searches"] == [{"queries": ["uptime tools"], "sources": []}]

    def test_a_stored_search_count_is_kept_when_it_is_larger(self):
        stored = {"version": 1, "status": "reported", "searches": [{"queries": ["q"]}], "search_count": 25}
        assert normalize_search_trace(stored)["search_count"] == 25
        stored["search_count"] = True
        assert normalize_search_trace(stored)["search_count"] == 1

    def test_search_calls_without_details_are_not_reported(self):
        trace = responses_api_trace({"output": [
            {"type": "web_search_call", "id": "ws_1", "status": "completed"},
            {"type": "web_search_call", "id": "ws_2", "status": "completed", "action": {"type": "search"}},
        ]})
        assert trace["status"] == "not_reported"
        assert trace["searches"] == []

    @pytest.mark.parametrize("response", [None, {}, {"output": None}, {"output": "text"}, SimpleNamespace()])
    def test_missing_output_is_no_searches(self, response):
        assert responses_api_trace(response)["status"] == "no_searches"


class _Exploding:
    """An object that fails on every read, like an SDK shape the parser does not know."""

    def __getattr__(self, name):
        raise RuntimeError("unexpected shape")

    def __iter__(self):
        raise RuntimeError("unexpected shape")


class TestUnreadableShapes:
    def test_parsers_never_raise(self, caplog):
        exploding = _Exploding()
        for trace in (
            responses_api_trace(SimpleNamespace(output=[exploding])),
            responses_api_trace(SimpleNamespace(output=exploding)),
            perplexity_agent_trace({"output": [{"type": "search_results", "queries": exploding}]}),
            gemini_trace([SimpleNamespace(grounding_metadata=exploding)]),
        ):
            assert trace["status"] == "not_reported"
            assert trace["searches"] == []
        assert "Could not read the search details" in caplog.text

    def test_reading_a_stored_trace_never_raises(self):
        assert normalize_search_trace({"version": 1, "status": "reported", "searches": _Exploding()}) is None

    def test_an_unreadable_trace_keeps_the_answer(self):
        client = _FakeResponsesClient(_responses_payload([_message("Uptime Kuma leads.")]))
        with patch.object(ac_query, "responses_api_trace", wraps=lambda response: responses_api_trace(_Exploding())):
            result = ac_query._analyse_single_prompt_openai(
                client, "gpt-6-luna", "Best uptime monitors?", "Uptime Kuma", "https://uptime.example", "uptime.example",
            )
        assert result["error"] is None
        assert result["response_text"] == "Uptime Kuma leads."
        assert result["search_trace"]["status"] == "not_reported"


class TestPerplexityAgentTrace:
    def test_each_search_results_item_is_one_search(self):
        response = {
            "output": [
                {
                    "type": "search_results",
                    "queries": ["best uptime monitors 2026", "uptime kuma features"],
                    "results": [
                        {"id": 1, "url": "https://reviews.example/uptime", "title": "Uptime tools",
                         "snippet": "Long publisher text that is not stored.", "date": "2026-11-09"},
                        {"id": 2, "url": "https://github.example/louislam/uptime-kuma", "title": None},
                    ],
                },
                {"type": "message", "content": [{"type": "output_text", "text": "Answer [1]."}]},
            ]
        }
        assert perplexity_agent_trace(response) == {
            "version": 1,
            "status": "reported",
            "searches": [{
                "queries": ["best uptime monitors 2026", "uptime kuma features"],
                "sources": [
                    {"url": "https://reviews.example/uptime", "title": "Uptime tools"},
                    {"url": "https://github.example/louislam/uptime-kuma"},
                ],
            }],
            "opened_pages": [],
            "search_count": 1,
            "query_count": 2,
            "source_count": 2,
            "opened_page_count": 0,
            "sources_reported": True,
            "truncated": False,
        }

    def test_no_search_results_item_means_no_searches(self):
        response = {"output": [{"type": "message", "content": "Answer."}]}
        assert perplexity_agent_trace(response)["status"] == "no_searches"


def _gemini_candidates(queries, chunks):
    return [SimpleNamespace(grounding_metadata=SimpleNamespace(
        web_search_queries=queries,
        grounding_chunks=[
            SimpleNamespace(web=SimpleNamespace(uri=uri, title=title)) for uri, title in chunks
        ],
    ))]


class TestGeminiTrace:
    def test_queries_and_resolved_pages_form_one_search(self):
        redirect = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc"
        candidates = _gemini_candidates(
            ["best uptime monitors", "uptime kuma review"],
            [(redirect, "reviews.example"), ("https://plain.example/a", None)],
        )
        trace = gemini_trace(candidates, {redirect: "https://reviews.example/uptime"})
        assert trace["status"] == "reported"
        assert trace["searches"] == [{
            "queries": ["best uptime monitors", "uptime kuma review"],
            "sources": [
                {"url": "https://reviews.example/uptime", "title": "reviews.example"},
                {"url": "https://plain.example/a"},
            ],
        }]

    def test_no_grounding_metadata_means_no_searches(self):
        assert gemini_trace([SimpleNamespace(grounding_metadata=None)])["status"] == "no_searches"
        assert gemini_trace(None)["status"] == "no_searches"

    def test_empty_grounding_metadata_means_no_search(self):
        # Gemini can attach empty grounding metadata to an answer it gave
        # without searching. That is not a search.
        trace = gemini_trace(_gemini_candidates([], []))
        assert trace["status"] == "no_searches"
        assert trace["search_count"] == 0

    def test_a_search_entry_point_without_queries_or_pages_is_not_reported(self):
        metadata = SimpleNamespace(
            web_search_queries=None,
            grounding_chunks=None,
            search_entry_point=SimpleNamespace(rendered_content="<div></div>"),
        )
        trace = gemini_trace([SimpleNamespace(grounding_metadata=metadata)])
        assert trace["status"] == "not_reported"
        assert trace["searches"] == []

    @pytest.mark.parametrize(
        ("value", "enabled"),
        [(None, False), ("", False), ("false", False), ("0", False), ("off", False),
         ("true", True), ("TRUE", True), ("1", True), (" yes ", True), ("on", True)],
    )
    def test_gemini_capture_setting(self, value, enabled):
        environ = {} if value is None else {"GEMINI_SEARCH_TRACE": value}
        assert gemini_search_trace_enabled(environ) is enabled


class TestLimits:
    def test_searches_are_capped(self):
        searches = [
            _search_call(f"ws_{index}", queries=[f"query {index}"], sources=[f"https://site{index}.example"])
            for index in range(MAX_SEARCHES + 5)
        ]
        trace = responses_api_trace({"output": searches})
        assert len(trace["searches"]) == MAX_SEARCHES
        assert trace["searches"][-1]["queries"] == [f"query {MAX_SEARCHES - 1}"]
        assert trace["search_count"] == MAX_SEARCHES + 5
        assert trace["query_count"] == MAX_SEARCHES + 5
        assert trace["source_count"] == MAX_SEARCHES + 5
        assert trace["truncated"] is True

    def test_queries_and_sources_are_capped_but_counts_cover_everything_reported(self):
        searches = [
            _search_call(
                f"ws_{index}",
                queries=[f"query {index}-{n}" for n in range(6)],
                sources=[f"https://site{index}.example/page{n}" for n in range(12)],
            )
            for index in range(MAX_SEARCHES)
        ]
        trace = responses_api_trace({"output": searches})
        assert sum(len(search["queries"]) for search in trace["searches"]) == MAX_QUERIES
        assert sum(len(search["sources"]) for search in trace["searches"]) == MAX_SOURCES
        assert trace["query_count"] == MAX_SEARCHES * 6
        assert trace["source_count"] == MAX_SEARCHES * 12
        assert trace["truncated"] is True

    def test_nothing_cut_means_not_truncated(self):
        trace = responses_api_trace({"output": [
            _search_call("ws_1", queries=["q"] * 3, sources=["https://a.example", "https://A.example/"]),
        ]})
        assert trace["searches"] == [{"queries": ["q"], "sources": [{"url": "https://a.example"}]}]
        assert trace["search_count"] == 1
        assert trace["query_count"] == 1
        assert trace["source_count"] == 1
        assert trace["truncated"] is False

    def test_long_text_is_shortened_and_unusable_addresses_are_dropped(self):
        trace = perplexity_agent_trace({"output": [{
            "type": "search_results",
            "queries": ["q" * (MAX_QUERY_CHARS + 50), "tab\tand\x00nul", "   ", 42],
            "results": [
                {"url": "javascript:alert(1)", "title": "script"},
                {"url": "data:text/html,hi"},
                {"url": "ftp://files.example/a"},
                {"url": "https://"},
                {"url": "https://ok.example/a\x00b"},
                {"url": "https://ok.example/" + "a" * MAX_URL_CHARS},
                {"url": "https://ok.example/page", "title": "t" * (MAX_TITLE_CHARS + 10)},
                {"url": None},
                "https://ok.example/plain-string",
            ],
        }]})
        search = trace["searches"][0]
        assert search["queries"] == ["q" * MAX_QUERY_CHARS, "tab and nul"]
        assert search["sources"] == [
            {"url": "https://ok.example/page", "title": "t" * MAX_TITLE_CHARS},
            {"url": "https://ok.example/plain-string"},
        ]
        # The address over the length limit is left out of the list but
        # counted; addresses that are not http(s) URLs are not pages at all.
        assert trace["source_count"] == 3
        assert trace["truncated"] is True

    def test_shortened_text_alone_is_not_truncation(self):
        trace = perplexity_agent_trace({"output": [{
            "type": "search_results",
            "queries": ["q" * (MAX_QUERY_CHARS + 1)],
            "results": [{"url": "https://ok.example/page", "title": "t" * (MAX_TITLE_CHARS + 1)}],
        }]})
        assert trace["searches"][0]["queries"] == ["q" * MAX_QUERY_CHARS]
        assert trace["searches"][0]["sources"][0]["title"] == "t" * MAX_TITLE_CHARS
        assert trace["truncated"] is False

    def test_opened_pages_are_capped_and_counted(self):
        trace = responses_api_trace({"output": [
            {"type": "web_search_call", "action": {"type": "open_page", "url": f"https://docs.example/{n}"}}
            for n in range(MAX_OPENED_PAGES + 3)
        ] + [
            {"type": "web_search_call", "action": {"type": "open_page", "url": "https://docs.example/0/"}},
        ]})
        assert len(trace["opened_pages"]) == MAX_OPENED_PAGES
        assert trace["opened_page_count"] == MAX_OPENED_PAGES + 3
        assert trace["truncated"] is True

    def test_text_that_cannot_be_saved_is_cleaned(self):
        # Lone surrogates (half an emoji) cannot be encoded as UTF-8, and
        # direction characters can make text read differently than it is.
        half_emoji = "\ud83d"
        trace = perplexity_agent_trace({"output": [{
            "type": "search_results",
            "queries": [f"uptime {half_emoji}tools", "status\u202e page\x85"],
            "results": [
                {"url": "https://ok.example/a", "title": f"Uptime {half_emoji} list\u2066"},
                {"url": f"https://ok.example/{half_emoji}"},
                {"url": "https://ok.example/b\u202e"},
            ],
        }]})
        search = trace["searches"][0]
        assert search["queries"] == ["uptime  tools", "status  page"]
        assert search["sources"] == [{"url": "https://ok.example/a", "title": "Uptime   list"}]
        assert trace["source_count"] == 1
        # The engine sends traces to Supabase as UTF-8 JSON, as httpx does.
        json.dumps(trace, ensure_ascii=False).encode("utf-8")


class TestStoredTraces:
    @pytest.mark.parametrize(
        "value",
        [None, [], "trace", {}, {"version": 2, "status": "reported"}, {"version": 1, "status": "unknown"},
         {"version": "1", "status": "reported"}],
    )
    def test_anything_but_a_version_1_trace_reads_as_not_recorded(self, value):
        assert normalize_search_trace(value) is None

    def test_a_stored_trace_is_checked_again(self):
        stored = {
            "version": 1,
            "status": "reported",
            "searches": [
                {"queries": ["fine", "<b>kept as text</b>", None],
                 "sources": [{"url": "javascript:alert(1)"}, {"url": "https://ok.example", "title": "ok", "extra": "x"}],
                 "provider_id": "dropped"},
                "not a search",
            ],
            "opened_pages": ["https://ok.example/opened", "vbscript:x"],
            "query_count": 9,
            "source_count": 1,
            "sources_reported": True,
            "truncated": False,
            "raw": {"secret": "dropped"},
        }
        assert normalize_search_trace(stored) == {
            "version": 1,
            "status": "reported",
            "searches": [{
                "queries": ["fine", "<b>kept as text</b>"],
                "sources": [{"url": "https://ok.example", "title": "ok"}],
            }],
            "opened_pages": ["https://ok.example/opened"],
            "search_count": 1,
            "query_count": 9,
            "source_count": 1,
            "opened_page_count": 1,
            "sources_reported": True,
            "truncated": False,
        }

    def test_oversized_stored_lists_are_cut(self):
        stored = {
            "version": 1,
            "status": "reported",
            "searches": [{"queries": [f"q{n}" for n in range(500)],
                          "sources": [{"url": f"https://s.example/{n}"} for n in range(500)]}],
        }
        trace = normalize_search_trace(stored)
        assert len(trace["searches"][0]["queries"]) == MAX_QUERIES
        assert len(trace["searches"][0]["sources"]) == MAX_SOURCES
        assert trace["query_count"] == 500
        assert trace["truncated"] is True

    @pytest.mark.parametrize("status", ["off", "no_searches"])
    def test_empty_statuses_carry_no_lists(self, status):
        stored = {"version": 1, "status": status, "searches": [{"queries": ["leftover"]}], "query_count": 3}
        assert normalize_search_trace(stored) == {
            "version": 1, "status": status, "searches": [], "opened_pages": [], "search_count": 0,
            "query_count": 0, "source_count": 0, "opened_page_count": 0, "sources_reported": False,
            "truncated": False,
        }

    def test_a_reported_trace_survives_a_round_trip(self):
        trace = responses_api_trace(Response.model_validate(_responses_payload(OPENAI_SEARCHES)))
        assert normalize_search_trace(trace) == trace

    def test_a_trace_without_pages_survives_a_round_trip(self):
        # Searches without reported pages are stored with empty page lists;
        # reading them back must not turn sources_reported on.
        no_pages = [
            responses_api_trace(Response.model_validate(_responses_payload([
                _search_call("ws_1", queries=["uptime tools"], query="uptime tools"),
            ]))),
            perplexity_agent_trace({"output": [{"type": "search_results", "queries": ["uptime tools"]}]}),
        ]
        for trace in no_pages:
            assert trace["sources_reported"] is False
            assert normalize_search_trace(trace) == trace
        # A page list the provider reported empty keeps sources_reported on.
        empty_list = perplexity_agent_trace(
            {"output": [{"type": "search_results", "queries": ["uptime tools"], "results": []}]}
        )
        assert empty_list["sources_reported"] is True
        assert normalize_search_trace(empty_list) == empty_list

    def test_a_trace_at_the_limits_survives_a_round_trip(self):
        trace = responses_api_trace({"output": [
            _search_call(
                f"ws_{index}",
                queries=[f"query {index}-{n}" for n in range(6)],
                sources=[f"https://site{index}.example/page{n}" for n in range(12)],
            )
            for index in range(MAX_SEARCHES + 2)
        ] + [{"type": "web_search_call", "action": {"type": "open_page", "url": "https://docs.example/" + "a" * MAX_URL_CHARS}}]})
        assert trace["truncated"] is True and trace["opened_page_count"] == 1 and trace["opened_pages"] == []
        assert normalize_search_trace(trace) == trace
        assert normalize_search_trace(capture_off_trace()) == capture_off_trace()

    def test_without_source_lists_keeps_queries_and_counts(self):
        trace = responses_api_trace(Response.model_validate(_responses_payload(OPENAI_SEARCHES)))
        slim = without_source_lists(trace)
        assert slim["searches"] == [
            {"queries": ["best uptime monitors", "uptime kuma vs gatus"]},
            {"queries": ["gatus status page"]},
        ]
        assert slim["source_count"] == 3
        assert slim["opened_pages"] == []
        opened = responses_api_trace({"output": [
            {"type": "web_search_call", "action": {"type": "open_page", "url": "https://docs.example/guide"}},
        ]})
        assert without_source_lists(opened)["opened_page_count"] == 1
        assert trace["searches"][0]["sources"]
        assert without_source_lists(None) is None


class _FakeResponsesClient:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []
        self.responses = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return Response.model_validate(self.payload)


class TestVisibilityProbes:
    def test_openai_asks_for_search_pages_and_records_the_trace(self):
        client = _FakeResponsesClient(_responses_payload(OPENAI_SEARCHES + [
            _message("Uptime Kuma and Gatus lead.", citations=["https://github.example/TwiN/gatus/?utm_source=openai"]),
        ]))
        result = ac_query._analyse_single_prompt_openai(
            client, "gpt-6-luna", "Best uptime monitors?", "Uptime Guide",
            "https://www.uptime-guide.example/tools", "uptime-guide.example",
        )
        assert client.calls[0]["include"] == ["web_search_call.action.sources"]
        assert client.calls[0]["tool_choice"] == {"type": "web_search"}
        assert result["search_trace"]["status"] == "reported"
        assert result["search_trace"]["query_count"] == 3
        # A page the search returned is not a citation: mention analysis
        # still reads only the answer and its citations.
        assert result["citations"] == ["https://github.example/TwiN/gatus/"]
        assert result["citation_mentions"]["url_mentioned"] is False
        assert result["mentioned"] is False

    def test_grok_records_the_trace(self):
        client = _FakeResponsesClient(_responses_payload([
            _search_call("ws_1", queries=None, query="uptime tools", sources=["https://tools.example/uptime"]),
            _message("Answer."),
        ], model="grok-4.3"))
        result = ac_query._analyse_single_prompt_grok(
            client, "grok-4.3", "Best uptime monitors?", "Acme", "https://acme.example", "acme.example",
        )
        assert "include" not in client.calls[0]
        assert result["search_trace"]["searches"] == [
            {"queries": ["uptime tools"], "sources": [{"url": "https://tools.example/uptime"}]},
        ]

    def test_perplexity_records_the_trace_and_counts_queries(self):
        payload = {
            "status": "completed",
            "model": "perplexity/sonar",
            "output": [
                {"type": "search_results", "queries": ["q1", "q2"],
                 "results": [{"id": 1, "url": "https://reviews.example/uptime", "title": "Uptime"}]},
                {"type": "message", "content": [{"type": "output_text", "text": "Answer [1]."}]},
            ],
            "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
        }
        client = MagicMock()
        client.post.return_value = payload
        result = ac_query._analyse_single_prompt_perplexity(
            client, "sonar", "Best uptime monitors?", "Acme", "https://acme.example", "acme.example",
        )
        assert result["search_trace"]["searches"][0]["queries"] == ["q1", "q2"]
        assert result["provider_metadata"]["search_query_count"] == 2
        assert "search_queries" not in result["provider_metadata"]

    @pytest.mark.parametrize("setting", [None, "false"])
    def test_gemini_trace_is_off_by_default(self, monkeypatch, setting):
        if setting is None:
            monkeypatch.delenv("GEMINI_SEARCH_TRACE", raising=False)
        else:
            monkeypatch.setenv("GEMINI_SEARCH_TRACE", setting)
        result = self._gemini_result()
        assert result["search_trace"] == capture_off_trace()
        assert "web_search_queries" not in result["provider_metadata"]["grounding"]
        assert result["provider_metadata"]["grounding"]["web_search_query_count"] == 2

    def test_gemini_trace_is_recorded_when_turned_on(self, monkeypatch):
        monkeypatch.setenv("GEMINI_SEARCH_TRACE", "true")
        result = self._gemini_result()
        assert result["search_trace"]["searches"] == [{
            "queries": ["best uptime monitors", "uptime kuma review"],
            "sources": [{"url": "https://reviews.example/uptime", "title": "reviews.example"}],
        }]
        assert result["citations"] == ["https://reviews.example/uptime"]

    @staticmethod
    def _gemini_result():
        redirect = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc"
        response = SimpleNamespace(
            text="Uptime Kuma is popular.",
            candidates=_gemini_candidates(
                ["best uptime monitors", "uptime kuma review"], [(redirect, "reviews.example")],
            ),
            usage_metadata=SimpleNamespace(total_token_count=50),
            model_version="gemini-3.8-flash",
        )
        client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **_: response))
        with patch.object(ac_query, "_resolve_citation_urls", lambda urls: ["https://reviews.example/uptime" for _ in urls]):
            return ac_query._analyse_single_prompt_gemini(
                client, "gemini-3.8-flash", "Best uptime monitors?", "Acme", "https://acme.example", "acme.example",
            )

    def test_failed_calls_have_no_trace(self):
        client = MagicMock()
        client.responses.create.side_effect = RuntimeError("boom")
        with patch.object(ac_query, "call_llm_with_retry", lambda fn, label: fn()):
            result = ac_query._analyse_single_prompt_openai(
                client, "gpt-6-luna", "q", "Acme", "https://acme.example", "acme.example",
            )
        assert result["error"]
        assert "search_trace" not in result


REPORTED = responses_api_trace(Response.model_validate(_responses_payload(OPENAI_SEARCHES)))


def _probe():
    return {
        "id": "11111111-1111-4111-8111-111111111111",
        "run_id": "22222222-2222-4222-8222-222222222222",
        "user_id": "33333333-3333-4333-8333-333333333333",
        "prompt": "Best uptime monitors?",
        "platform": "openai",
        "model": "gpt-6-luna",
        "target_entity": "Acme",
        "target_url": "https://acme.example",
        "competitors": [],
    }


def _ac_result(trace):
    result = {
        "prompt": "Best uptime monitors?",
        "response_text": "Uptime Kuma and Gatus lead.",
        "citations": ["https://github.example/TwiN/gatus/"],
        "body_mentions": {},
        "citation_mentions": {},
        "mentioned": False,
        "tokens_used": 10,
        "elapsed_seconds": 1.5,
        "error": None,
        "platform": "openai",
    }
    if trace is not None:
        result["search_trace"] = trace
    return {"results": [result], "summary": {}, "platform": "openai", "model": "gpt-6-luna"}


class TestStorageAndReads:
    @pytest.mark.parametrize("module", [engine_service, local_views], ids=["engine", "local"])
    def test_probe_rows_store_the_trace_and_results_return_it(self, module):
        if module is engine_service:
            with patch.object(engine_service, "query_citations", return_value=_ac_result(REPORTED)):
                execution = engine_service._execute_visibility_probe(_probe())
        else:
            execution = local_views._visibility_probe_execution_from_ac_result(
                _probe(), _ac_result(REPORTED), platform="openai", prompt="Best uptime monitors?",
            )
        row = execution["result"]
        assert row["provider_metadata"]["search_trace"] == REPORTED
        assert module._visibility_result_to_ac_result(row)["search_trace"] == REPORTED

    @pytest.mark.parametrize("module", [engine_service, local_views], ids=["engine", "local"])
    def test_rows_without_a_trace_have_none(self, module):
        execution = local_views._visibility_probe_execution_from_ac_result(
            _probe(), _ac_result(None), platform="openai", prompt="Best uptime monitors?",
        )
        row = execution["result"]
        assert "search_trace" not in row["provider_metadata"]
        assert "search_trace" not in module._visibility_result_to_ac_result(row)
        assert "search_trace" not in module._visibility_result_to_ac_result({"provider_metadata": "not json"})

    @pytest.mark.parametrize("module", [engine_service, local_views], ids=["engine", "local"])
    def test_prompt_response_returns_the_trace(self, module):
        results = _ac_result(REPORTED)["results"] + _ac_result(None)["results"]
        run = {"id": "run", "status": "completed"}
        full = module._prompt_response_payload(
            results, SimpleNamespace(result_index=0, platform=None, prompt_index=0, offset=0,
                                     max_chars=12000, include_citations=True), run=run,
        )
        assert full["search_trace"] == REPORTED
        slim = module._prompt_response_payload(
            results, SimpleNamespace(result_index=0, platform=None, prompt_index=0, offset=0,
                                     max_chars=12000, include_citations=False), run=run,
        )
        assert slim["search_trace"] == without_source_lists(REPORTED)
        assert "citations" not in slim
        none = module._prompt_response_payload(
            results, SimpleNamespace(result_index=1, platform=None, prompt_index=0, offset=0,
                                     max_chars=12000, include_citations=True), run=run,
        )
        assert none["search_trace"] is None

    def test_status_results_carry_the_trace(self):
        run = {"id": "22222222-2222-4222-8222-222222222222", "status": "completed",
               "url": "https://acme.example", "target_entity": "Acme"}
        row = local_views._visibility_probe_execution_from_ac_result(
            _probe(), _ac_result(REPORTED), platform="openai", prompt="Best uptime monitors?",
        )["result"]
        for module in (engine_service, local_views):
            ca_result = module._build_visibility_ca_result(run, [row])
            assert ca_result["results"][0]["search_trace"] == REPORTED
            # The per-platform block repeats the answer. The trace is stored
            # once, on the answer in results.
            repeated = ca_result["platform_results"]["openai"]["results"][0]
            assert "search_trace" not in repeated
            assert repeated["response_text"] == ca_result["results"][0]["response_text"]


class TestProviderTracking:
    @pytest.mark.parametrize(
        ("url", "expected"),
        [
            ("https://x.example/p?utm_source=openai", "https://x.example/p"),
            ("https://x.example/p?utm_source=openai&id=5", "https://x.example/p?id=5"),
            ("https://x.example/p?id=5&utm_source=openai", "https://x.example/p?id=5"),
            ("https://x.example/p?a=1&utm_source=xai&b=2", "https://x.example/p?a=1&b=2"),
            ("https://x.example/p?utm_source=openai#part", "https://x.example/p#part"),
            # Anything that is not exactly the provider's parameter stays.
            ("https://x.example/p?utm_source=xai-search", "https://x.example/p?utm_source=xai-search"),
            ("https://x.example/p?utm_source=openai.com", "https://x.example/p?utm_source=openai.com"),
            ("https://x.example/p?ref=utm_source=openai", "https://x.example/p?ref=utm_source=openai"),
            ("https://x.example/utm_source=openai", "https://x.example/utm_source=openai"),
            ("https://x.example/p#utm_source=openai", "https://x.example/p#utm_source=openai"),
            ("https://x.example/p", "https://x.example/p"),
        ],
    )
    def test_only_the_exact_parameter_is_removed(self, url, expected):
        assert strip_provider_tracking(url) == expected

    def test_citations_and_traces_clean_an_address_the_same_way(self):
        url = "https://x.example/p?utm_source=openai&id=5"
        assert ac_query._sanitize_citation_url(url) == "https://x.example/p?id=5"
        trace = perplexity_agent_trace(
            {"output": [{"type": "search_results", "queries": ["q"], "results": [{"url": url}]}]}
        )
        assert [source["url"] for source in trace["searches"][0]["sources"]] == ["https://x.example/p?id=5"]


class TestAddressesWithUserNames:
    def test_the_user_name_and_password_are_dropped(self):
        trace = perplexity_agent_trace(
            {
                "output": [
                    {
                        "type": "search_results",
                        "queries": ["q"],
                        "results": [
                            {"url": "https://user:secret@a.example/x?y=1#z"},
                            # Opens evil.example, whatever the text before "@" says.
                            {"url": "https://bank.example@evil.example/login"},
                        ],
                    }
                ]
            }
        )
        urls = [source["url"] for source in trace["searches"][0]["sources"]]
        assert urls == ["https://a.example/x?y=1#z", "https://evil.example/login"]

    def test_an_address_with_a_backslash_is_left_out(self):
        # A browser opens evil.example for this text; Python would read acme.example.
        trace = perplexity_agent_trace(
            {
                "output": [
                    {
                        "type": "search_results",
                        "queries": ["q"],
                        "results": [{"url": "https://evil.example\\@acme.example/login"}, {"url": "https://acme.example/ok"}],
                    }
                ]
            }
        )
        assert [source["url"] for source in trace["searches"][0]["sources"]] == ["https://acme.example/ok"]

    def test_an_address_with_nothing_after_the_user_name_is_left_out(self):
        trace = perplexity_agent_trace(
            {"output": [{"type": "search_results", "queries": ["q"], "results": [{"url": "https://user@"}]}]}
        )
        assert trace["searches"][0].get("sources", []) == []


class TestTheTraceIsStoredOnce:
    def test_without_search_trace_copies_the_answer(self):
        answer = {"prompt": "q", "response_text": "a", "search_trace": REPORTED}
        assert without_search_trace(answer) == {"prompt": "q", "response_text": "a"}
        assert answer["search_trace"] == REPORTED

    def test_merged_platform_blocks_leave_the_trace_out(self):
        block = _ac_result(REPORTED)
        merged = ac_query._merge_platform_results(
            {"openai": block}, "Acme", "https://acme.example", "acme.example", 0.0, "openai"
        )
        assert merged["results"][0]["search_trace"] == REPORTED
        repeated = merged["platform_results"]["openai"]["results"][0]
        assert "search_trace" not in repeated
        assert repeated["response_text"] == merged["results"][0]["response_text"]
        # The platform's own block is not changed.
        assert block["results"][0]["search_trace"] == REPORTED


def test_module_exports():
    for name in search_trace.__all__:
        assert hasattr(search_trace, name)


def test_both_mcp_servers_describe_the_search_trace():
    import mcp_tools
    import sleepwalker_mcp

    text = mcp_tools.SEARCH_TRACE_TOOL_TEXT
    assert text in " ".join(mcp_tools.get_sleepwalker_prompt_response.__doc__.split())
    assert text in sleepwalker_mcp.LOCAL_TOOL_TEXT["get_sleepwalker_prompt_response"].description
