"""Governed infrastructure actions for Sleepwalker.

This module is intentionally pure Python. HTTP handlers, MCP tools, CLI
commands, and background workers can all call it before doing expensive or
state-changing work.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Mapping, Sequence

from sleepwalker.ac_models import (
    DEFAULT_PROBE_CREDIT_UNITS,
    VISIBILITY_MODEL_CATALOG,
    allowed_visibility_models_by_platform,
    model_credit_units,
    resolve_model_role,
    visibility_model_prices,
)


VISIBILITY_RUNS_CREATE = "visibility.runs.create"
VISIBILITY_RUNS_CREATE_SCOPE = "visibility:runs:create"
CONTENT_INTELLIGENCE_RUNS_CREATE = "content_intelligence.runs.create"
CONTENT_INTELLIGENCE_RUNS_CREATE_SCOPE = "content_intelligence:runs:create"

ACTION_ACTOR_TYPES = frozenset(
    {
        "dashboard_user",
        "mcp_token",
        "oauth_mcp_token",
        "api_key",
        "cli_key",
        "scheduler",
        "system",
    }
)
ACTION_SOURCES = frozenset({"dashboard", "api", "mcp", "cli", "scheduler", "system"})
# The catalog's platform keys are the supported visibility platforms; deriving
# keeps validation, query dispatch, and the discovery endpoint in lockstep.
VISIBILITY_PLATFORMS = frozenset(VISIBILITY_MODEL_CATALOG)
VISIBILITY_PLATFORM_ALIASES: Mapping[str, str] = {
    "perplexity": "perplexity",
    "perplexity ai": "perplexity",
    "sonar": "perplexity",
    "openai": "openai",
    "open ai": "openai",
    "chatgpt": "openai",
    "chat gpt": "openai",
    "gpt": "openai",
    "grok": "grok",
    "xai": "grok",
    "x ai": "grok",
    "x grok": "grok",
    "gemini": "gemini",
    "google": "gemini",
    "google ai": "gemini",
    "google gemini": "gemini",
}
# Derived from the model catalog so run validation, query-time resolution,
# and the discovery endpoint can never disagree about what is selectable.
DEFAULT_VISIBILITY_MODELS_BY_PLATFORM: Mapping[str, frozenset[str]] = (
    allowed_visibility_models_by_platform()
)

_SPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class ActionActor:
    """Authenticated actor attempting to perform a governed action."""

    actor_type: str
    user_id: str | None
    scopes: Sequence[str] = ()
    source: str = "api"
    actor_id: str | None = None
    is_suspended: bool = False


@dataclass(frozen=True)
class ActionLimits:
    """Server-side caps for a visibility run request."""

    max_prompts: int = 100
    max_platforms: int = 4
    max_probes: int = 400
    max_prompt_chars: int = 500
    max_competitors: int = 10
    credit_units_per_visibility_probe: Decimal = DEFAULT_PROBE_CREDIT_UNITS
    allowed_platforms: frozenset[str] = VISIBILITY_PLATFORMS
    allowed_models_by_platform: Mapping[str, frozenset[str]] = field(
        default_factory=lambda: DEFAULT_VISIBILITY_MODELS_BY_PLATFORM
    )


@dataclass(frozen=True)
class VisibilityProbeRequest:
    """Caller-supplied probe shape."""

    prompt: str
    platform: str
    model: str | None = None
    language: str | None = None
    country: str | None = None
    target_entity: str | None = None


@dataclass(frozen=True)
class VisibilityRunRequest:
    """Infrastructure-first AI Visibility run request.

    Callers can either send a prompts x platforms matrix or explicit probes.
    The existing dashboard wizard should use the matrix form with the default
    preset. Larger API/MCP/CLI surfaces can use explicit probes when prompt
    counts differ by platform.
    """

    url: str
    target_entity: str
    prompts: Sequence[str] = ()
    platforms: Sequence[str] = ()
    probes: Sequence[VisibilityProbeRequest] = ()
    competitors: Sequence[str] = ()
    language: str = "en"
    country: str = "US"
    idempotency_key: str | None = None
    # Matrix-mode per-platform model overrides, e.g. {"openai": "gpt-6.1-sol"}.
    # Platforms not listed keep their default. Explicit probes carry their own
    # model field instead; combining both raises like probes+matrix does.
    models: Mapping[str, str] | None = None


@dataclass(frozen=True)
class VisibilityProbe:
    """Normalized atomic unit: one prompt on one platform/model/locale."""

    ordinal: int
    prompt: str
    platform: str
    model: str | None
    language: str
    country: str
    target_entity: str
    target_url: str
    prompt_index: int | None = None
    platform_index: int | None = None


@dataclass(frozen=True)
class ActionDecision:
    """Result of action authorization and metering estimation."""

    action_name: str
    allowed: bool
    reason: str
    required_scope: str
    estimated_credits: Decimal = Decimal("0.00")
    reserved_credits: Decimal = Decimal("0.00")
    probe_count: int = 0
    queued_probe_count: int = 0
    skipped_probe_count: int = 0
    prompt_count: int = 0
    platform_count: int = 0
    limits_applied: Mapping[str, Any] = field(default_factory=dict)
    errors: tuple[str, ...] = ()


DEFAULT_ACTION_LIMITS = ActionLimits()


def expand_visibility_probes(
    request: VisibilityRunRequest,
    limits: ActionLimits | None = None,
) -> tuple[VisibilityProbe, ...]:
    """Expand a visibility run request into normalized, deduped probes."""

    active_limits = limits or DEFAULT_ACTION_LIMITS
    target_url = _require_text(request.url, "url")
    target_entity = _require_text(request.target_entity, "target_entity")
    language = _normalize_language(request.language)
    country = _normalize_country(request.country)

    if request.probes and (request.prompts or request.platforms):
        raise ValueError("choose_probes_or_prompt_platform_matrix")

    if request.probes:
        if request.models:
            raise ValueError("models_map_requires_prompt_platform_matrix")
        if len(request.probes) > active_limits.max_probes:
            raise ValueError("too_many_probes")
        raw_probes = [
            _normalize_probe_request(
                probe=probe,
                target_url=target_url,
                default_target_entity=target_entity,
                default_language=language,
                default_country=country,
                limits=active_limits,
            )
            for probe in request.probes
        ]
        return _dedupe_and_number(raw_probes)

    if not request.prompts or not request.platforms:
        raise ValueError("prompts_and_platforms_required")

    if len(request.prompts) > active_limits.max_prompts:
        raise ValueError("too_many_prompts")
    if len(request.platforms) > active_limits.max_platforms:
        raise ValueError("too_many_platforms")

    prompts = [
        _normalize_prompt(prompt, active_limits.max_prompt_chars)
        for prompt in request.prompts
    ]
    platforms = [
        _normalize_platform(platform, active_limits.allowed_platforms)
        for platform in request.platforms
    ]
    models_by_platform = _normalize_models_map(
        request.models,
        requested_platforms=platforms,
        limits=active_limits,
    )

    raw_probes: list[VisibilityProbe] = []
    for prompt_index, prompt in enumerate(prompts):
        for platform_index, platform in enumerate(platforms):
            raw_probes.append(
                VisibilityProbe(
                    ordinal=0,
                    prompt=prompt,
                    platform=platform,
                    model=models_by_platform.get(platform),
                    language=language,
                    country=country,
                    target_entity=target_entity,
                    target_url=target_url,
                    prompt_index=prompt_index,
                    platform_index=platform_index,
                )
            )

    probes = _dedupe_and_number(raw_probes)
    if len(probes) > active_limits.max_probes:
        raise ValueError("too_many_probes")
    return probes


def probe_credit_units(
    probe: VisibilityProbe,
    limits: ActionLimits | None = None,
) -> Decimal:
    """Return the credit price of one probe (the single pricing choke point).

    Every probe costs its model's own price: probe.model (or the platform
    default when no model was selected) resolves through model_credit_units
    in ac_models.py, and entries without an explicit ``credit_units`` (plus
    models that have since left the catalog) fall back to the flat
    ``credit_units_per_visibility_probe``.
    """

    active_limits = limits or DEFAULT_ACTION_LIMITS
    per_model_price = model_credit_units(probe.platform, probe.model)
    if per_model_price is not None:
        return per_model_price
    return active_limits.credit_units_per_visibility_probe


def estimate_visibility_run_credits(
    probes: Sequence[VisibilityProbe],
    limits: ActionLimits | None = None,
) -> Decimal:
    """Return estimated credit cost for a normalized visibility run."""

    active_limits = limits or DEFAULT_ACTION_LIMITS
    return sum(
        (probe_credit_units(probe, active_limits) for probe in probes),
        Decimal("0.00"),
    )


def fund_probes_in_order(
    probes: Sequence[VisibilityProbe],
    available_credits: Decimal | int | str | None,
    limits: ActionLimits | None = None,
) -> tuple[int, Decimal]:
    """Return (queued_probe_count, reserved_credits) funding probes in order.

    Probes are funded greedily in their normalized (ordinal) order until the
    next probe no longer fits, matching how the engine marks the first N
    probes queued and the rest cancelled. Each probe is priced by its own
    model, so capacity is not a flat credits // price count.
    available_credits None means "no balance known, queue everything".
    """

    active_limits = limits or DEFAULT_ACTION_LIMITS
    if available_credits is None:
        return len(probes), estimate_visibility_run_credits(probes, active_limits)
    available = _decimal(available_credits)
    queued = 0
    reserved = Decimal("0.00")
    for probe in probes:
        price = probe_credit_units(probe, active_limits)
        if reserved + price > available:
            break
        reserved += price
        queued += 1
    return queued, reserved


def visible_probe_capacity(
    available_credits: Decimal | int | str | None,
    limits: ActionLimits | None = None,
) -> int | None:
    """Return how many default-priced visibility probes current credits buy.

    Flat-price arithmetic only, for capacity displays and back-compat.
    Authorization uses fund_probes_in_order, which prices each probe by its
    selected model.
    """

    if available_credits is None:
        return None
    active_limits = limits or DEFAULT_ACTION_LIMITS
    unit = active_limits.credit_units_per_visibility_probe
    if unit <= 0:
        return None
    available = _decimal(available_credits)
    if available <= 0:
        return 0
    return int(available // unit)


def authorize_visibility_run(
    actor: ActionActor,
    request: VisibilityRunRequest,
    *,
    available_credits: Decimal | int | str | None,
    limits: ActionLimits | None = None,
) -> ActionDecision:
    """Authorize and estimate a visibility run before execution."""

    active_limits = limits or DEFAULT_ACTION_LIMITS
    limits_applied = _limits_applied(active_limits)

    if actor.actor_type not in ACTION_ACTOR_TYPES:
        return _denied("invalid_actor_type", limits_applied)

    if actor.source not in ACTION_SOURCES:
        return _denied("invalid_source", limits_applied)

    if not actor.user_id:
        return _denied("missing_user", limits_applied)

    if VISIBILITY_RUNS_CREATE_SCOPE not in set(actor.scopes or ()):
        return _denied("missing_scope", limits_applied)

    if actor.is_suspended:
        return _denied("user_suspended", limits_applied)

    try:
        competitors = _normalize_competitors(request.competitors)
        if len(competitors) > active_limits.max_competitors:
            raise ValueError("too_many_competitors")
        probes = expand_visibility_probes(request, active_limits)
        _enforce_distinct_caps(probes, active_limits)
    except ValueError as exc:
        return _denied("invalid_request", limits_applied, (str(exc),))

    estimated_credits = estimate_visibility_run_credits(probes, active_limits)
    queued_probe_count, reserved_credits = fund_probes_in_order(
        probes, available_credits, active_limits
    )
    skipped_probe_count = max(0, len(probes) - queued_probe_count)

    if queued_probe_count <= 0:
        return ActionDecision(
            action_name=VISIBILITY_RUNS_CREATE,
            allowed=False,
            reason="insufficient_credits",
            required_scope=VISIBILITY_RUNS_CREATE_SCOPE,
            estimated_credits=estimated_credits,
            reserved_credits=Decimal("0.00"),
            probe_count=len(probes),
            queued_probe_count=0,
            skipped_probe_count=len(probes),
            prompt_count=len({probe.prompt.casefold() for probe in probes}),
            platform_count=len({probe.platform for probe in probes}),
            limits_applied=limits_applied,
            errors=(),
        )

    return ActionDecision(
        action_name=VISIBILITY_RUNS_CREATE,
        allowed=True,
        reason="partial_insufficient_credits" if skipped_probe_count else "allowed",
        required_scope=VISIBILITY_RUNS_CREATE_SCOPE,
        estimated_credits=estimated_credits,
        reserved_credits=reserved_credits,
        probe_count=len(probes),
        queued_probe_count=queued_probe_count,
        skipped_probe_count=skipped_probe_count,
        prompt_count=len({probe.prompt.casefold() for probe in probes}),
        platform_count=len({probe.platform for probe in probes}),
        limits_applied=limits_applied,
        errors=(),
    )


def validate_saved_visibility_test(
    prompts: Sequence[str],
    platforms: Sequence[str],
    competitors: Sequence[str] = (),
    limits: ActionLimits | None = None,
) -> None:
    """Raise ValueError(reason) when a saved AI Visibility test breaks the action limits.

    A saved test runs every stored prompt on every stored platform, without
    the deduplication of a queued run, so the raw counts are checked: prompt
    count, prompt length, platform count, probe count (prompts x platforms)
    and competitor count. Saved tests can be written straight to the
    database, so they get the same caps as runs created through the API.
    """

    active_limits = limits or DEFAULT_ACTION_LIMITS
    if len(prompts) > active_limits.max_prompts:
        raise ValueError("too_many_prompts")
    for prompt in prompts:
        if len(_SPACE_RE.sub(" ", str(prompt or "").strip())) > active_limits.max_prompt_chars:
            raise ValueError("prompt_too_long")
    if len(platforms) > active_limits.max_platforms:
        raise ValueError("too_many_platforms")
    if len(prompts) * len(platforms) > active_limits.max_probes:
        raise ValueError("too_many_probes")
    named_competitors = [name for name in competitors if str(name or "").strip()]
    if len(named_competitors) > active_limits.max_competitors:
        raise ValueError("too_many_competitors")


def build_visibility_requested_work(
    request: VisibilityRunRequest,
    probes: Sequence[VisibilityProbe],
) -> dict[str, Any]:
    """Build a compact JSON-safe action_decisions.requested_work payload."""

    payload: dict[str, Any] = {
        "url": request.url,
        "target_entity": request.target_entity,
        "language": _normalize_language(request.language),
        "country": _normalize_country(request.country),
        "competitors": list(_normalize_competitors(request.competitors)),
        "prompt_count": len({probe.prompt.casefold() for probe in probes}),
        "platform_count": len({probe.platform for probe in probes}),
        "probe_count": len(probes),
        "platforms": sorted({probe.platform for probe in probes}),
        "idempotency_key": request.idempotency_key,
    }
    # Only when a run actually overrides models; runs on default models leave
    # the key out of requested_work. The "platform:model" string form covers
    # probes-mode runs that mix several models on one platform, which a flat
    # {platform: model} dict could not.
    models = sorted(
        {f"{probe.platform}:{probe.model}" for probe in probes if probe.model}
    )
    if models:
        payload["models"] = models
    return payload


def _denied(
    reason: str,
    limits_applied: Mapping[str, Any],
    errors: tuple[str, ...] = (),
) -> ActionDecision:
    return ActionDecision(
        action_name=VISIBILITY_RUNS_CREATE,
        allowed=False,
        reason=reason,
        required_scope=VISIBILITY_RUNS_CREATE_SCOPE,
        limits_applied=limits_applied,
        errors=errors,
    )


def _dedupe_and_number(
    probes: Sequence[VisibilityProbe],
) -> tuple[VisibilityProbe, ...]:
    seen: set[tuple[str, str, str, str, str, str]] = set()
    out: list[VisibilityProbe] = []
    for probe in probes:
        key = (
            probe.prompt.casefold(),
            probe.platform,
            probe.model or "",
            probe.language,
            probe.country,
            probe.target_entity.casefold(),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(
            VisibilityProbe(
                ordinal=len(out),
                prompt=probe.prompt,
                platform=probe.platform,
                model=probe.model,
                language=probe.language,
                country=probe.country,
                target_entity=probe.target_entity,
                target_url=probe.target_url,
                prompt_index=probe.prompt_index,
                platform_index=probe.platform_index,
            )
        )
    return tuple(out)


def _normalize_probe_request(
    *,
    probe: VisibilityProbeRequest,
    target_url: str,
    default_target_entity: str,
    default_language: str,
    default_country: str,
    limits: ActionLimits,
) -> VisibilityProbe:
    platform = _normalize_platform(probe.platform, limits.allowed_platforms)
    model = _normalize_model(platform, probe.model, limits.allowed_models_by_platform)
    return VisibilityProbe(
        ordinal=0,
        prompt=_normalize_prompt(probe.prompt, limits.max_prompt_chars),
        platform=platform,
        model=model,
        language=_normalize_language(probe.language or default_language),
        country=_normalize_country(probe.country or default_country),
        target_entity=_require_text(
            probe.target_entity or default_target_entity,
            "target_entity",
        ),
        target_url=target_url,
    )


def _enforce_distinct_caps(
    probes: Sequence[VisibilityProbe],
    limits: ActionLimits,
) -> None:
    prompt_count = len({probe.prompt.casefold() for probe in probes})
    platform_count = len({probe.platform for probe in probes})

    if prompt_count > limits.max_prompts:
        raise ValueError("too_many_prompts")
    if platform_count > limits.max_platforms:
        raise ValueError("too_many_platforms")
    if len(probes) > limits.max_probes:
        raise ValueError("too_many_probes")


def _normalize_prompt(prompt: str, max_chars: int) -> str:
    value = _SPACE_RE.sub(" ", _require_text(prompt, "prompt"))
    if len(value) > max_chars:
        raise ValueError("prompt_too_long")
    return value


def _normalize_platform(platform: str, allowed_platforms: frozenset[str]) -> str:
    raw = _require_text(platform, "platform").lower()
    value = _SPACE_RE.sub(" ", raw.replace("_", " ").replace("-", " ")).strip()
    value = VISIBILITY_PLATFORM_ALIASES.get(value, value)
    if value not in allowed_platforms:
        raise ValueError("unsupported_platform")
    return value


def _normalize_model(
    platform: str,
    model: str | None,
    allowed_models_by_platform: Mapping[str, frozenset[str]],
) -> str | None:
    if model is None or not str(model).strip():
        return None
    # Role keywords ("default"/"latest"/"prior") resolve to the platform's
    # current model for that slot before allowlist validation, so callers can
    # track a role without chasing id churn. Probe rows always store the
    # resolved concrete id.
    value = resolve_model_role(platform, str(model).strip().lower())
    allowed_models = allowed_models_by_platform.get(platform, frozenset())
    if value not in allowed_models:
        raise ValueError("unsupported_model")
    return value


def sanitize_models_map(
    value: Any,
    limits: ActionLimits | None = None,
) -> dict[str, str] | None:
    """Leniently coerce a stored {platform: model} value into a valid map.

    The strict path (_normalize_models_map) raises, which is right for run
    creation where the caller is present to fix the request. Saved dashboard
    tests replay for months, so here entries that no longer validate
    (unknown platform, model retired from the catalog) are dropped and the
    platform falls back to its default instead of failing every future
    scheduled run. When two keys normalize to the same platform (an alias
    collision like {"openai": ..., "chatgpt": ...}), the platform is dropped
    entirely rather than letting jsonb key order pick an arbitrary winner.
    Callers that need visibility log dropped keys themselves.

    Returns None when nothing valid remains (meaning: all defaults).
    """

    if not isinstance(value, Mapping):
        return None
    active_limits = limits or DEFAULT_ACTION_LIMITS
    cleaned: dict[str, str] = {}
    collided: set[str] = set()
    for raw_platform, raw_model in value.items():
        try:
            platform = _normalize_platform(
                str(raw_platform or ""), active_limits.allowed_platforms
            )
            model = _normalize_model(
                platform, str(raw_model or ""), active_limits.allowed_models_by_platform
            )
        except ValueError:
            continue
        if not model:
            continue
        if platform in collided:
            continue
        if platform in cleaned:
            cleaned.pop(platform)
            collided.add(platform)
            continue
        cleaned[platform] = model
    return cleaned or None


def _normalize_models_map(
    models: Mapping[str, str] | None,
    *,
    requested_platforms: Sequence[str],
    limits: ActionLimits,
) -> dict[str, str]:
    """Normalize a matrix-mode {platform: model} override map.

    Keys accept the same aliases as the platforms list ("chatgpt" → "openai").
    A key for a platform that is not part of the requested matrix is rejected
    rather than ignored: it almost certainly means the caller mistyped or
    dropped a platform, and silently skipping it would run the wrong model.
    """

    if not models:
        return {}
    requested = set(requested_platforms)
    normalized: dict[str, str] = {}
    for raw_platform, raw_model in models.items():
        platform = _normalize_platform(raw_platform, limits.allowed_platforms)
        if platform in normalized:
            raise ValueError("duplicate_model_platform")
        if platform not in requested:
            raise ValueError("model_platform_not_requested")
        model = _normalize_model(platform, raw_model, limits.allowed_models_by_platform)
        if model is None:
            raise ValueError("model_required")
        normalized[platform] = model
    return normalized


def _normalize_language(language: str | None) -> str:
    return _SPACE_RE.sub(" ", str(language or "en").strip()).lower() or "en"


def _normalize_country(country: str | None) -> str:
    return _SPACE_RE.sub(" ", str(country or "US").strip()).upper() or "US"


def _normalize_competitors(competitors: Sequence[str]) -> tuple[str, ...]:
    out: list[str] = []
    seen: set[str] = set()
    for competitor in competitors:
        value = _SPACE_RE.sub(" ", str(competitor or "").strip())
        if not value:
            continue
        key = value.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(value)
    return tuple(out)


def _require_text(value: str, field_name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{field_name}_required")
    return text


def _decimal(value: Decimal | int | str) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _limits_applied(limits: ActionLimits) -> dict[str, Any]:
    return {
        "max_prompts": limits.max_prompts,
        "max_platforms": limits.max_platforms,
        "max_probes": limits.max_probes,
        "max_prompt_chars": limits.max_prompt_chars,
        "max_competitors": limits.max_competitors,
        "credit_units_per_visibility_probe": str(
            limits.credit_units_per_visibility_probe
        ),
        "model_credit_units": dict(sorted(visibility_model_prices().items())),
        "allowed_platforms": sorted(limits.allowed_platforms),
        "allowed_models_by_platform": {
            platform: sorted(models)
            for platform, models in sorted(
                limits.allowed_models_by_platform.items()
            )
        },
    }


__all__ = [
    "ActionActor",
    "ACTION_ACTOR_TYPES",
    "ACTION_SOURCES",
    "ActionDecision",
    "ActionLimits",
    "DEFAULT_ACTION_LIMITS",
    "VISIBILITY_RUNS_CREATE",
    "VISIBILITY_RUNS_CREATE_SCOPE",
    "VisibilityProbe",
    "VisibilityProbeRequest",
    "VisibilityRunRequest",
    "authorize_visibility_run",
    "build_visibility_requested_work",
    "estimate_visibility_run_credits",
    "fund_probes_in_order",
    "probe_credit_units",
    "sanitize_models_map",
    "validate_saved_visibility_test",
    "visible_probe_capacity",
    "expand_visibility_probes",
]
