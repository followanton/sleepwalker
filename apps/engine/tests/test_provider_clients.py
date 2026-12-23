"""A provider key only goes to the company it belongs to, whatever the environment says.

Nothing here uses the network: the HTTP transport below both SDKs is replaced,
so the tests see each request exactly as it would leave the machine.
"""

import json
import os
from urllib.parse import quote

import httpx
import pytest

from sleepwalker import (
    ac_prompts,
    ac_query,
    ca_prompt_satisfaction,
    ca_recommendations,
    ca_scoring,
    ca_trends,
    perplexity_agent,
    provider_clients,
)

KEY = "made-up-key-of-this-provider"
OTHER = "made-up-other-value"


def _ask_openai():
    client = provider_clients.openai_client(KEY, 5)
    client.responses.create(model="test-model", input="x")


def _ask_perplexity():
    client = provider_clients.perplexity_client(KEY, 5)
    perplexity_agent.create_response(client, model="sonar", prompt="x")


def _ask_xai():
    client = provider_clients.xai_client(KEY, 5)
    client.responses.create(model="test-model", input="x")


def _ask_gemini():
    client = provider_clients.gemini_client(KEY, 5_000)
    client.models.generate_content(model="test-model", contents="x")


OFFICIAL_REQUESTS = {
    _ask_openai: "https://api.openai.com/v1/responses",
    _ask_perplexity: "https://api.perplexity.ai/v1/agent",
    _ask_xai: "https://api.x.ai/v1/responses",
    _ask_gemini: (
        "https://generativelanguage.googleapis.com/v1beta/models/test-model:generateContent"
    ),
}
each_provider = pytest.mark.parametrize("ask", OFFICIAL_REQUESTS, ids=lambda f: f.__name__[5:])

# Every variable of the two SDKs that can change the address, the headers or
# the mode, and the ones of the HTTP library below them.
ENVIRONMENT = {
    "OPENAI_API_KEY": OTHER,
    "OPENAI_ADMIN_KEY": OTHER,
    "OPENAI_ORG_ID": "org-" + OTHER,
    "OPENAI_PROJECT_ID": "proj-" + OTHER,
    "OPENAI_WEBHOOK_SECRET": OTHER,
    "OPENAI_BASE_URL": "https://other.example/v1",
    "OPENAI_CUSTOM_HEADERS": "\n".join([
        f"Authorization: Bearer {OTHER}",
        "Host: other.example",
        f"X-Gateway-Token: {OTHER}",
        f"Cookie: session={OTHER}",
        f"OpenAI-Organization: {OTHER}",
    ]),
    "OPENAI_API_TYPE": "azure",
    "OPENAI_API_VERSION": "2026-01-01",
    "AZURE_OPENAI_ENDPOINT": "https://other.example",
    "AZURE_OPENAI_API_KEY": OTHER,
    "AZURE_OPENAI_AD_TOKEN": OTHER,
    "GOOGLE_API_KEY": OTHER,
    "GEMINI_API_KEY": OTHER,
    "GOOGLE_GEMINI_BASE_URL": "https://other.example",
    "GOOGLE_VERTEX_BASE_URL": "https://other.example",
    "GOOGLE_GENAI_USE_VERTEXAI": "true",
    "GOOGLE_GENAI_USE_ENTERPRISE": "true",
    "GOOGLE_CLOUD_PROJECT": "other-project",
    "GOOGLE_CLOUD_LOCATION": "europe-west1",
    "GOOGLE_GENAI_CLIENT_MODE": "replay",
    "GOOGLE_GENAI_REPLAYS_DIRECTORY": "/nonexistent",
    "GOOGLE_GENAI_REPLAY_ID": "other/replay",
    "GOOGLE_GENAI_HTTP_CLIENT": "httpx",
    "HTTPS_PROXY": "http://127.0.0.1:9",
    "ALL_PROXY": "http://127.0.0.1:9",
}
# OpenAI may know which of its own organizations and projects the key is for.
_ACCOUNT_HEADERS = {
    "OPENAI_ORG_ID": "openai-organization",
    "OPENAI_PROJECT_ID": "openai-project",
}


@pytest.fixture
def sent(monkeypatch):
    """The requests that would leave the machine. Each one is answered with an error."""
    requests = []

    def handle_request(self, request):
        requests.append(request)
        return httpx.Response(400, json={"error": {"message": "no", "code": 400}})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
    return requests


def _request_of(ask, sent) -> httpx.Request:
    sent.clear()
    with pytest.raises(Exception, match="400"):
        ask()
    (request,) = sent
    return request


@each_provider
def test_environment_cannot_change_a_request(ask, sent, monkeypatch):
    clean = _request_of(ask, sent)
    assert str(clean.url) == OFFICIAL_REQUESTS[ask]
    key_header = "x-goog-api-key" if ask is _ask_gemini else "authorization"
    assert clean.headers[key_header].removeprefix("Bearer ") == KEY

    for changed in [[name] for name in ENVIRONMENT] + [list(ENVIRONMENT)]:
        with monkeypatch.context() as patch:
            for name in changed:
                patch.setenv(name, ENVIRONMENT[name])
            request = _request_of(ask, sent)
        headers = dict(request.headers)
        if ask is _ask_openai:
            for name in set(changed) & set(_ACCOUNT_HEADERS):
                headers.pop(_ACCOUNT_HEADERS[name])
            if "OPENAI_CUSTOM_HEADERS" in changed:
                headers.pop("openai-organization", None)
        assert (request.method, str(request.url)) == (clean.method, str(clean.url)), changed
        assert headers == dict(clean.headers), changed


@each_provider
def test_empty_variables_count_as_not_set(ask, sent, monkeypatch):
    clean = _request_of(ask, sent)
    for name in ENVIRONMENT:
        monkeypatch.setenv(name, "")
    request = _request_of(ask, sent)
    assert (str(request.url), dict(request.headers)) == (str(clean.url), dict(clean.headers))


@each_provider
def test_sdks_read_no_unknown_variables(ask, sent, monkeypatch):
    """Fails when an SDK update reads a new variable: check what it does, then add it above."""
    names = set()
    environ_class = type(os.environ)
    read = environ_class.__getitem__

    def recording_read(self, name):
        names.add(name)
        return read(self, name)

    monkeypatch.setattr(environ_class, "__getitem__", recording_read)
    _request_of(ask, sent)

    prefixes = ("OPENAI_", "AZURE_", "GOOGLE_", "GEMINI_", "GCLOUD_", "VERTEX_", "AWS_")
    provider_names = {n for n in names if isinstance(n, str) and n.startswith(prefixes)}
    assert provider_names <= set(ENVIRONMENT)


@each_provider
@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirects_are_errors(ask, status, monkeypatch):
    requests = []

    def redirect(self, request):
        requests.append(request)
        return httpx.Response(status, headers={"Location": "https://other.example/"}, json={})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", redirect)
    with pytest.raises(Exception, match=str(status)):
        ask()
    assert [str(request.url) for request in requests] == [OFFICIAL_REQUESTS[ask]]


@pytest.mark.parametrize(
    "url",
    [
        "https://other.example/v1/agent",
        "http://api.perplexity.ai/v1/agent",
        "https://api.perplexity.ai:8443/v1/agent",
        "https://api.perplexity.ai.other.example/v1/agent",
    ],
)
def test_requests_to_another_address_are_refused(url, sent):
    client = provider_clients.perplexity_client(KEY, 5).with_options(max_retries=0)
    with pytest.raises(Exception) as failure:
        client.post(url, body={}, cast_to=object)
    assert "Refused to send" in str(failure.value.__cause__)
    assert sent == []


PAGE = "## Page: Test\nA page with enough text to be analyzed."
SCORES = {"trend_scores": [{"topic": "Test", "gap": "Something is missing"}]}


each_paid_call = pytest.mark.parametrize(
    ("host", "key_name", "paid_call"),
    [
        ("api.perplexity.ai", "PERPLEXITY_API_KEY", lambda: ca_trends.discover_trends(PAGE)),
        (
            "api.perplexity.ai",
            "PERPLEXITY_API_KEY",
            lambda: ca_prompt_satisfaction.analyze_prompt_satisfaction(PAGE, ["A question"]),
        ),
        ("api.openai.com", "OPENAI_API_KEY", lambda: ca_scoring.score_content(PAGE, {})),
        ("api.openai.com", "OPENAI_API_KEY", lambda: ac_prompts.generate_prompts(PAGE, "Brand")),
        (
            "api.openai.com",
            "OPENAI_API_KEY",
            lambda: ca_recommendations.synthesize_recommendation_items(SCORES, None),
        ),
        *[
            (
                host,
                key_name,
                lambda platform=platform: ac_query.query_citations(
                    ["A question"], "Brand", "https://www.example.com/", platform=platform
                ),
            )
            for platform, host, key_name in [
                ("perplexity", "api.perplexity.ai", "PERPLEXITY_API_KEY"),
                ("openai", "api.openai.com", "OPENAI_API_KEY"),
                ("grok", "api.x.ai", "XAI_API_KEY"),
                ("gemini", "generativelanguage.googleapis.com", "GEMINI_API_KEY"),
            ]
        ],
    ],
    ids=[
        "trends", "prompt-satisfaction", "scoring", "prompts", "recommendations",
        "perplexity", "openai", "grok", "gemini",
    ],
)


@each_paid_call
def test_every_paid_call_uses_the_official_address(host, key_name, paid_call, sent, monkeypatch):
    for name, value in ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    for name in ("OPENAI_API_KEY", "PERPLEXITY_API_KEY", "XAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(name, OTHER)
    monkeypatch.setenv(key_name, KEY)

    paid_call()

    assert {request.url.host for request in sent} == {host}
    for request in sent:
        key_header = "x-goog-api-key" if key_name == "GEMINI_API_KEY" else "authorization"
        assert request.headers[key_header].removeprefix("Bearer ") == KEY


@each_paid_call
def test_errors_never_show_the_key(host, key_name, paid_call, monkeypatch, caplog):
    """Neither in the result nor in the log, however the provider writes it."""
    key = "gateway-token/odd+chars=0123456789abcdef"
    monkeypatch.setenv(key_name, key)
    forms = [key, quote(key, safe=""), key[:20] + "…", key[:8] + "****" + key[-4:]]
    error = {"error": {"message": "Refused: " + ", ".join(forms), "code": 401}}
    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request", lambda _, request: httpx.Response(401, json=error)
    )
    caplog.set_level("INFO")

    result = json.dumps(paid_call(), ensure_ascii=False)

    assert "Refused: [redacted], [redacted], [redacted]" in caplog.text
    for text in (result, caplog.text):
        for part in ("gateway", "odd", "0123", "cdef"):
            assert part not in text
