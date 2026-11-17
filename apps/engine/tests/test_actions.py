from decimal import Decimal

from sleepwalker.actions import (
    ActionActor,
    ActionLimits,
    VISIBILITY_RUNS_CREATE_SCOPE,
    VisibilityProbeRequest,
    VisibilityRunRequest,
    authorize_visibility_run,
    build_visibility_requested_work,
    estimate_visibility_run_credits,
    expand_visibility_probes,
)


def _actor(scopes=(VISIBILITY_RUNS_CREATE_SCOPE,)):
    return ActionActor(
        actor_type="api_key",
        actor_id="api-key-1",
        user_id="user-1",
        scopes=scopes,
        source="api",
    )


def test_visibility_matrix_expands_to_ordered_probes_and_credits():
    request = VisibilityRunRequest(
        url="https://example.com",
        target_entity="Example",
        prompts=("Best CRM?", "Example alternatives?"),
        platforms=("openai", "perplexity"),
        language="EN",
        country="gb",
    )

    probes = expand_visibility_probes(request)

    assert [(p.ordinal, p.prompt, p.platform) for p in probes] == [
        (0, "Best CRM?", "openai"),
        (1, "Best CRM?", "perplexity"),
        (2, "Example alternatives?", "openai"),
        (3, "Example alternatives?", "perplexity"),
    ]
    assert all(p.language == "en" for p in probes)
    assert all(p.country == "GB" for p in probes)
    assert estimate_visibility_run_credits(probes) == Decimal("4.00")


def test_visibility_matrix_accepts_public_platform_aliases():
    request = VisibilityRunRequest(
        url="https://example.com",
        target_entity="Example",
        prompts=("Best CRM?",),
        platforms=("ChatGPT", "Perplexity AI", "XAI", "Google Gemini"),
        language="EN",
        country="gb",
    )

    probes = expand_visibility_probes(request)

    assert [(p.ordinal, p.platform) for p in probes] == [
        (0, "openai"),
        (1, "perplexity"),
        (2, "grok"),
        (3, "gemini"),
    ]


def test_explicit_visibility_probes_support_uneven_platform_surfaces():
    request = VisibilityRunRequest(
        url="https://example.com",
        target_entity="Example",
        probes=(
            VisibilityProbeRequest(prompt="p0", platform="openai"),
            VisibilityProbeRequest(prompt="p1", platform="openai"),
            VisibilityProbeRequest(prompt="p2", platform="perplexity"),
            VisibilityProbeRequest(prompt="p2", platform="perplexity"),
        ),
    )

    probes = expand_visibility_probes(request)

    assert [(p.ordinal, p.prompt, p.platform) for p in probes] == [
        (0, "p0", "openai"),
        (1, "p1", "openai"),
        (2, "p2", "perplexity"),
    ]


def test_explicit_visibility_probes_accept_public_platform_aliases():
    request = VisibilityRunRequest(
        url="https://example.com",
        target_entity="Example",
        probes=(
            VisibilityProbeRequest(prompt="p0", platform="ChatGPT"),
            VisibilityProbeRequest(prompt="p1", platform="Google Gemini"),
        ),
    )

    probes = expand_visibility_probes(request)

    assert [(p.ordinal, p.prompt, p.platform) for p in probes] == [
        (0, "p0", "openai"),
        (1, "p1", "gemini"),
    ]


def test_authorize_visibility_run_denies_missing_write_scope():
    request = VisibilityRunRequest(
        url="https://example.com",
        target_entity="Example",
        prompts=("p0",),
        platforms=("openai",),
    )

    decision = authorize_visibility_run(
        _actor(scopes=("runs:read",)),
        request,
        available_credits=10,
    )

    assert decision.allowed is False
    assert decision.reason == "missing_scope"
    assert decision.required_scope == VISIBILITY_RUNS_CREATE_SCOPE


def test_authorize_visibility_run_denies_unknown_actor_type():
    request = VisibilityRunRequest(
        url="https://example.com",
        target_entity="Example",
        prompts=("p0",),
        platforms=("openai",),
    )
    actor = ActionActor(
        actor_type="browser_extension",
        actor_id="actor-1",
        user_id="user-1",
        scopes=(VISIBILITY_RUNS_CREATE_SCOPE,),
        source="api",
    )

    decision = authorize_visibility_run(actor, request, available_credits=10)

    assert decision.allowed is False
    assert decision.reason == "invalid_actor_type"


def test_authorize_visibility_run_denies_unknown_source():
    request = VisibilityRunRequest(
        url="https://example.com",
        target_entity="Example",
        prompts=("p0",),
        platforms=("openai",),
    )
    actor = ActionActor(
        actor_type="api_key",
        actor_id="api-key-1",
        user_id="user-1",
        scopes=(VISIBILITY_RUNS_CREATE_SCOPE,),
        source="browser_extension",
    )

    decision = authorize_visibility_run(actor, request, available_credits=10)

    assert decision.allowed is False
    assert decision.reason == "invalid_source"


def test_authorize_visibility_run_denies_unsupported_platform():
    request = VisibilityRunRequest(
        url="https://example.com",
        target_entity="Example",
        prompts=("p0",),
        platforms=("unknown-ai",),
    )

    decision = authorize_visibility_run(_actor(), request, available_credits=10)

    assert decision.allowed is False
    assert decision.reason == "invalid_request"
    assert decision.errors == ("unsupported_platform",)


def test_authorize_visibility_run_denies_custom_model_without_allowlist():
    request = VisibilityRunRequest(
        url="https://example.com",
        target_entity="Example",
        probes=(
            VisibilityProbeRequest(
                prompt="p0",
                platform="openai",
                model="unreviewed-model",
            ),
        ),
    )

    decision = authorize_visibility_run(_actor(), request, available_credits=10)

    assert decision.allowed is False
    assert decision.reason == "invalid_request"
    assert decision.errors == ("unsupported_model",)


def test_authorize_visibility_run_denies_too_many_probes_before_execution():
    limits = ActionLimits(max_prompts=3, max_platforms=2, max_probes=5)
    request = VisibilityRunRequest(
        url="https://example.com",
        target_entity="Example",
        prompts=("p0", "p1", "p2"),
        platforms=("openai", "perplexity"),
    )

    decision = authorize_visibility_run(
        _actor(),
        request,
        available_credits=10,
        limits=limits,
    )

    assert decision.allowed is False
    assert decision.reason == "invalid_request"
    assert decision.errors == ("too_many_probes",)


def test_authorize_visibility_run_partially_allows_insufficient_credits():
    request = VisibilityRunRequest(
        url="https://example.com",
        target_entity="Example",
        prompts=("p0", "p1"),
        platforms=("openai", "perplexity"),
    )

    decision = authorize_visibility_run(_actor(), request, available_credits=3)

    assert decision.allowed is True
    assert decision.reason == "partial_insufficient_credits"
    assert decision.estimated_credits == Decimal("4.00")
    assert decision.reserved_credits == Decimal("3.00")
    assert decision.probe_count == 4
    assert decision.queued_probe_count == 3
    assert decision.skipped_probe_count == 1


def test_authorize_visibility_run_denies_when_no_probe_can_be_reserved():
    request = VisibilityRunRequest(
        url="https://example.com",
        target_entity="Example",
        prompts=("p0", "p1"),
        platforms=("openai", "perplexity"),
    )

    decision = authorize_visibility_run(_actor(), request, available_credits=0)

    assert decision.allowed is False
    assert decision.reason == "insufficient_credits"
    assert decision.estimated_credits == Decimal("4.00")
    assert decision.reserved_credits == Decimal("0.00")
    assert decision.probe_count == 4
    assert decision.queued_probe_count == 0
    assert decision.skipped_probe_count == 4


def test_build_visibility_requested_work_is_compact_and_json_safe():
    request = VisibilityRunRequest(
        url="https://example.com",
        target_entity="Example",
        prompts=("p0", "p0"),
        platforms=("openai", "perplexity"),
        competitors=("Acme", "acme", "Beta"),
        idempotency_key="run-123",
    )
    probes = expand_visibility_probes(request)

    requested_work = build_visibility_requested_work(request, probes)

    assert requested_work == {
        "url": "https://example.com",
        "target_entity": "Example",
        "language": "en",
        "country": "US",
        "competitors": ["Acme", "Beta"],
        "prompt_count": 1,
        "platform_count": 2,
        "probe_count": 2,
        "platforms": ["openai", "perplexity"],
        "idempotency_key": "run-123",
    }
