"""Local mode one-off actions: page serialization and prompt suggestions.

Serialization fetches a public page and needs no key. Prompt suggestions make
one OpenAI call.
"""

from __future__ import annotations

import pytest

from e2e_support.checks import assert_keys
from e2e_support.prereq import require_keys

pytestmark = [pytest.mark.local, pytest.mark.anyio]

# Addresses local mode must never fetch: loopback, the cloud metadata
# address, a private network, and a scheme that is not http(s).
REFUSED_URLS = (
    "http://127.0.0.1/",
    "http://localhost:8000/health",
    "http://169.254.169.254/latest/meta-data/",
    "http://10.0.0.1/",
    "file:///etc/passwd",
)


async def test_serialize_a_public_page_and_refuse_private_addresses(local_server, e2e_settings):
    url = e2e_settings.page_url
    # No keys: serialization is a page fetch and never asks a provider.
    async with local_server(keys={}) as server:
        first = (await server.call("serialize_sleepwalker_page_content", {"url": url, "max_chars": 1500}))["serialization"]
        second = None
        if first.get("content_view_truncated"):
            second = (
                await server.call(
                    "serialize_sleepwalker_page_content",
                    {"url": url, "max_chars": 1500, "offset": first["next_offset"]},
                )
            )["serialization"]
        refused = {
            address: await server.call_error("serialize_sleepwalker_page_content", {"url": address})
            for address in REFUSED_URLS
        }

    assert not first.get("blocked"), first.get("blocked_message")
    assert not first.get("serialization_issue"), first.get("issue_message")
    assert_keys(
        first,
        ("url", "extraction_mode", "engine_mode", "http_status", "content_view", "content_view_offset",
         "content_view_chars", "content_view_truncated", "next_offset", "payload_limits"),
        "serialization",
    )
    assert first["extraction_mode"] == "ssr" and first["engine_mode"] == "ssr_only"
    assert first["http_status"] == 200
    view = first["content_view"]
    assert isinstance(view, str) and view.strip(), "empty content view"
    assert len(view) <= 1500
    assert first["content_view_offset"] == 0
    assert first["content_view_chars"] >= len(view)
    assert first["payload_limits"] == {"raw_extraction_returned": False, "max_chars": 1500}
    if first["content_view_truncated"]:
        assert first["next_offset"] == len(view) == 1500
        assert second is not None and second["content_view_offset"] == 1500
        assert second["content_view"].strip()
    else:
        assert first["next_offset"] is None
        assert first["content_view_chars"] == len(view)

    for address, error in refused.items():
        assert "Unsafe or unsupported URL" in error, f"{address}: {error}"


@pytest.mark.providers
async def test_suggest_prompts_for_a_url_and_brand(local_server, e2e_settings):
    require_keys(e2e_settings, "OPENAI_API_KEY")
    s = e2e_settings
    # Prompt suggestions need only the OpenAI key.
    async with local_server(keys={"OPENAI_API_KEY": s.keys["OPENAI_API_KEY"]}) as server:
        data = (
            await server.call(
                "suggest_sleepwalker_visibility_prompts",
                {"url": s.page_url, "brand_name": s.brand, "language": "en", "country": "US"},
                timeout=240,
            )
        )["prompt_suggestion"]

    assert not data.get("blocked"), data.get("blocked_message")
    assert not data.get("prompt_generation_issue"), data.get("issue_message")
    assert data["brand_name"] == s.brand
    assert data["language"] == "en" and data["country"] == "US"
    prompts = data["prompts"]
    assert isinstance(prompts, list) and 1 <= len(prompts) <= 5, prompts
    assert all(isinstance(prompt, str) and prompt.strip() for prompt in prompts), prompts
    assert data["prompt_count"] == len(prompts)
    assert isinstance(data.get("model"), str) and data["model"]
    assert data["payload_limits"] == {
        "content_view_returned": False,
        "raw_llm_response_returned": False,
        "max_prompt_count": 5,
    }
