"""Builds the client for every model provider.

The SDKs take their address, extra headers and even their mode from environment
variables such as OPENAI_BASE_URL or GOOGLE_GEMINI_BASE_URL, which are often set
for another tool on the same machine. A key may only go to the company it
belongs to, so every client here has the official address fixed, checks each
request before it leaves, and never follows a redirect.

The network settings of the machine (HTTPS_PROXY, SSL_CERT_FILE) still apply.
Some networks have no other way out, and a proxy only sees the host name.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, FrozenSet
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from google.genai import Client as GeminiClient
    from openai import OpenAI

OPENAI_BASE_URL = "https://api.openai.com/v1"
PERPLEXITY_BASE_URL = "https://api.perplexity.ai/v1"
XAI_BASE_URL = "https://api.x.ai/v1"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/"

# All that the OpenAI SDK needs to send. OPENAI_CUSTOM_HEADERS can add anything
# else, or replace the key, for every company the SDK is used with.
_ALLOWED_HEADERS = frozenset([
    "accept",
    "accept-encoding",
    "authorization",
    "connection",
    "content-length",
    "content-type",
    "host",
    "transfer-encoding",
    "user-agent",
])
_ALLOWED_HEADER_PREFIX = "x-stainless-"  # version details the SDK adds
# From OPENAI_ORG_ID and OPENAI_PROJECT_ID. Only OpenAI may see them.
_OPENAI_ACCOUNT_HEADERS = frozenset(["openai-organization", "openai-project"])


def openai_client(api_key: str, timeout_seconds: float) -> OpenAI:
    return _openai_sdk_client(
        api_key,
        OPENAI_BASE_URL,
        timeout_seconds,
        _ALLOWED_HEADERS | _OPENAI_ACCOUNT_HEADERS,
    )


def perplexity_client(api_key: str, timeout_seconds: float) -> OpenAI:
    return _openai_sdk_client(
        api_key, PERPLEXITY_BASE_URL, timeout_seconds, _ALLOWED_HEADERS
    )


def xai_client(api_key: str, timeout_seconds: float) -> OpenAI:
    return _openai_sdk_client(api_key, XAI_BASE_URL, timeout_seconds, _ALLOWED_HEADERS)


def gemini_client(api_key: str, timeout_ms: int) -> GeminiClient:
    """The client closes itself when nothing refers to it anymore, so keep it."""
    from google import genai
    from google.genai import types
    from google.genai.client import DebugConfig

    return genai.Client(
        api_key=api_key,
        vertexai=False,
        # The defaults come from the environment and can make the client answer
        # from files, or write every request to a file.
        debug_config=DebugConfig(
            client_mode=None, replays_directory=None, replay_id=None
        ),
        http_options=types.HttpOptions(
            base_url=GEMINI_BASE_URL,
            timeout=timeout_ms,
            client_args={
                "follow_redirects": False,
                "event_hooks": {"request": [_address_check(GEMINI_BASE_URL)]},
            },
        ),
    )


def _openai_sdk_client(
    api_key: str,
    base_url: str,
    timeout_seconds: float,
    allowed_headers: FrozenSet[str],
) -> OpenAI:
    from openai import DefaultHttpxClient, OpenAI

    return OpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=timeout_seconds,
        http_client=DefaultHttpxClient(
            follow_redirects=False,
            event_hooks={
                "request": [
                    _address_check(base_url),
                    _header_cleanup(api_key, base_url, allowed_headers),
                ]
            },
        ),
    )


def _address_check(base_url: str) -> Callable[[Any], None]:
    host = urlsplit(base_url).hostname

    def check(request: Any) -> None:
        url = request.url
        if (url.scheme, url.host, url.port) != ("https", host, None):
            raise RuntimeError(f"Refused to send a request for {host} to {url.host}")

    return check


def _header_cleanup(
    api_key: str, base_url: str, allowed_headers: FrozenSet[str]
) -> Callable[[Any], None]:
    host = urlsplit(base_url).hostname

    def clean(request: Any) -> None:
        for name, value in list(request.headers.items()):
            allowed = name in allowed_headers or name.startswith(_ALLOWED_HEADER_PREFIX)
            # An empty OPENAI_ORG_ID would name an organization without a name.
            if not allowed or not value.strip():
                del request.headers[name]
        request.headers["Host"] = host
        request.headers["Authorization"] = f"Bearer {api_key}"

    return clean
