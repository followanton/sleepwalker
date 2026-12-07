"""AI Visibility model catalog (ac_models.py).

Single source of truth for which provider models a visibility run may use,
per platform, and what each choice costs. Everything that needs model names
or model prices derives from this catalog:

- ``actions.py`` builds its per-platform allowlist from it, so run creation
  (public API probes/matrix, MCP, dashboard) validates against one list, and
  prices probes through ``model_credit_units``.
- ``ac_query.py`` falls back to the catalog default when neither a per-run
  override nor a ``*_MODEL`` env var is set, and applies per-model timeouts.
- ``GET /v1/visibility/models`` and MCP model discovery serve
  ``visibility_model_catalog_payload()`` so consumers do not hardcode model ids
  or prices. Dashboard and CLI support must be verified independently.

Model resolution precedence at query time (see ac_query._query_platform):

    per-run override  >  env var (e.g. PERPLEXITY_MODEL)  >  catalog default

Credits are per model, not per tier. An entry may carry an explicit
``credit_units`` weight whether or not it is the default; entries without one
fall back to ``DEFAULT_PROBE_CREDIT_UNITS``. ``tier`` is only a generation
badge (latest / prior / lite) that drives role-keyword resolution and client
grouping; it does not set the weight. This lets two models in the same tier
weigh different amounts (e.g. gpt-5.6-terra and gpt-5.4-mini are both "prior"
but use 6 credits and 1), which flat tiers could not express.

Setting a weight: a model's ``credit_units`` is set once, when it enters the
catalog. It roughly follows what one answer with web search costs at the
provider, on the ladder {1, 2, 3, 4, 6, 12, 15}: 1 for the cheapest models
and 15 for the heaviest. Whoever runs Sleepwalker pays the provider directly,
so the weight is a usage meter, not a bill.

Adding a model = adding one ``ModelOption`` line here, after live citation
probes through the engine with that model. Removing one disables it for new
runs (existing probe rows keep their recorded model and reserved credits).
Each platform must have exactly one ``default=True`` option (weighted flat
unless it carries an explicit ``credit_units``), and every non-default option
must carry an explicit ``credit_units`` weight. A ``tier`` badge is optional:
an entry without one is reported as ``standard``. Defaults must stay in sync
with the documented env-var fallbacks.

This module is intentionally pure Python with no third-party imports so
``actions.py`` (also pure) can depend on it.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Mapping


# What a default-model probe costs. ActionLimits.credit_units_per_visibility_probe
# defaults to this, and the discovery payload advertises it for default
# entries; change it here so billing and the API payload cannot diverge.
DEFAULT_PROBE_CREDIT_UNITS = Decimal("1.00")

# Tier is a generation/class badge, not a price. latest/prior are role
# keywords (see VISIBILITY_MODEL_ROLES); lite marks budget models and is a
# badge only (never a role keyword). Prices live on each ModelOption.
VISIBILITY_MODEL_TIERS = frozenset({"latest", "prior", "lite"})


@dataclass(frozen=True)
class ModelOption:
    """One selectable model for a visibility platform.

    Credits are per model: ``credit_units`` is the entry's per-probe weight and
    is required on every non-default entry. A default entry may carry an
    explicit weight too (gemini-3.8-flash, grok-4.3); when its ``credit_units``
    is None the flat ``DEFAULT_PROBE_CREDIT_UNITS`` applies. ``default=True``
    only sets which model runs when nothing is selected; it never sets a
    weight. ``tier`` is an optional generation badge (``latest``/``prior``/
    ``lite``) that drives role-keyword resolution and client grouping, never
    the weight; same-tier models may weigh differently, and an entry without a
    badge is reported as ``standard``.

    ``timeout_seconds`` overrides the pipeline's per-call timeout for slow
    models (flagship + web search can exceed the 30s default); None uses the
    platform default (AC_TIMEOUT_SECONDS / GEMINI_TIMEOUT_MS).
    """

    id: str
    label: str
    default: bool = False
    tier: str | None = None
    credit_units: Decimal | None = None
    timeout_seconds: int | None = None


# Every option was checked with live citation probes through the override path
# before it was added. The notes record what the probes showed.
# - sonar (default): runs through the Agent API as perplexity/sonar (see
#   perplexity_agent.py); 15 citations per probe, about 6.5s.
# - gpt-6-luna (default): 1-3 citations, 8-12s.
# - gpt-6.2-sol: 2-7 citations, 1-2 web searches, under 20s. Same provider
#   price per token as gpt-6.1-sol.
# - gpt-6.1-sol: 3-5 citations, 17-30s.
# - gpt-6.1-terra: 2-6 citations, 1-3 web searches, under 20s. About half
#   the provider price per token of the Sol models.
# - gpt-5.6-terra: about 6 citations and 18.5k tokens per probe.
# - gpt-5.4-mini: the lightest OpenAI option.
# - grok-4.3 (default): 5-11 citations, 15-23s.
# - grok-4.7: 40-80 citations, 47-80s (timeout 150), 7-10 web searches per
#   probe.
# - gemini-3.8-flash (default): grounding is discretionary: it searched on 1
#   of 3 probes, so many answers carry no citations.
# - gemini-4-argon: 1-11 citations, 24-29s (timeout 90).
# - gemini-3.6-flash: 13 citations, 13.9s.
# - gemini-3.5-flash-lite: 13 citations, 5.7s. Lite models invoke Google
#   Search grounding at their own discretion, so occasional zero-citation
#   answers are expected.
# Deliberately absent:
# - sonar-pro: the Agent API has no Pro tier. perplexity_agent maps any
#   stored sonar-pro value to perplexity/sonar.
# - gpt-5.5, gpt-5.6-sol, gpt-5.6-luna, gpt-5.4, gpt-5.4-nano: superseded by
#   GPT-6.
# - gpt-6-astra, gpt-6.2-astra: reasoning models at several times the Sol
#   price per token; not added.
# - gemini-4-carbon, gemini-4-hydrogen, gemini-4-neon: not probed yet.
# - gemini-3.7-flash, gemini-3.5-flash: superseded by 3.8 Flash and 3.6 Flash.
# - gemini-2.5-flash, gemini-3.1-flash-lite: older generations.
# - grok-4.20-0309-non-reasoning: older than grok-4.3 (77s probes).
# - grok-4-fast: retired by xAI.
# - grok-4.5, grok-4.6: superseded by grok-4.7 at the same token price.
# - gemini pro: only gemini-3.1-pro-preview exists on the API, still preview.
VISIBILITY_MODEL_CATALOG: Mapping[str, tuple[ModelOption, ...]] = {
    "perplexity": (
        ModelOption(id="sonar", label="Sonar", default=True),
    ),
    "openai": (
        ModelOption(id="gpt-6-luna", label="GPT-6 Luna", default=True),
        ModelOption(id="gpt-6.2-sol", label="GPT-6.2 Sol", tier="latest", credit_units=Decimal("6.00"), timeout_seconds=120),
        # First prior badge = the prior role target; gpt-5.6-terra and
        # gpt-5.4-mini stay id-selectable behind it.
        ModelOption(id="gpt-6.1-sol", label="GPT-6.1 Sol", tier="prior", credit_units=Decimal("6.00"), timeout_seconds=120),
        ModelOption(id="gpt-6.1-terra", label="GPT-6.1 Terra", credit_units=Decimal("3.00"), timeout_seconds=90),
        ModelOption(id="gpt-5.6-terra", label="GPT-5.6 Terra", tier="prior", credit_units=Decimal("6.00"), timeout_seconds=90),
        ModelOption(id="gpt-5.4-mini", label="GPT-5.4 mini", tier="prior", credit_units=Decimal("1.00")),
    ),
    "grok": (
        ModelOption(id="grok-4.3", label="Grok 4.3", default=True, tier="prior", credit_units=Decimal("6.00"), timeout_seconds=60),
        ModelOption(id="grok-4.7", label="Grok 4.7", tier="latest", credit_units=Decimal("15.00"), timeout_seconds=150),
    ),
    "gemini": (
        ModelOption(id="gemini-3.8-flash", label="Gemini 3.8 Flash", default=True, credit_units=Decimal("3.00")),
        ModelOption(id="gemini-4-argon", label="Gemini 4 Argon", tier="latest", credit_units=Decimal("4.00"), timeout_seconds=90),
        ModelOption(id="gemini-3.6-flash", label="Gemini 3.6 Flash", tier="prior", credit_units=Decimal("2.00")),
        ModelOption(id="gemini-3.5-flash-lite", label="Gemini 3.5 Flash Lite", tier="lite", credit_units=Decimal("1.00")),
    ),
}


def _find_option(platform: str, model: str | None) -> ModelOption | None:
    if not model:
        return None
    for option in VISIBILITY_MODEL_CATALOG.get(platform, ()):
        if option.id == model:
            return option
    return None


def default_model_for_platform(platform: str) -> str:
    """Return the catalog default model id for a platform.

    Raises KeyError for unknown platforms; callers validate platform ids
    first (actions._normalize_platform / ac_query._parse_platforms).
    """

    for option in VISIBILITY_MODEL_CATALOG[platform]:
        if option.default:
            return option.id
    raise KeyError(f"No default model configured for platform: {platform}")


def allowed_visibility_models_by_platform() -> dict[str, frozenset[str]]:
    """Per-platform allowlist of selectable model ids, for ActionLimits."""

    return {
        platform: frozenset(option.id for option in options)
        for platform, options in VISIBILITY_MODEL_CATALOG.items()
    }


# Product role slots. Every platform always fills all three (a total table),
# so clients never special-case "this platform has no latest/prior". Roles
# may share a model: perplexity's single model fills every role, and grok's
# badged default fills its own prior role. A role with no badged entry falls
# back to the default. The price always follows
# the resolved model, including explicitly priced defaults, never the role name.
VISIBILITY_MODEL_ROLES = frozenset({"default", "latest", "prior"})


def role_models_for_platform(platform: str) -> dict[str, str]:
    """Return the total {role: model_id} mapping for a platform.

    latest/prior resolve to the first catalog entry badged with that tier
    (default entries count: a badged default fills its role), so catalog
    order designates the role target when several models share a tier (e.g.
    a superseded flagship kept id-selectable for cross-version studies). A
    role with no badged entry falls back to the default model, keeping the
    table gap-free.
    """

    default_id = default_model_for_platform(platform)
    roles = {"default": default_id, "latest": default_id, "prior": default_id}
    assigned: set[str] = set()
    for option in VISIBILITY_MODEL_CATALOG[platform]:
        if option.tier in VISIBILITY_MODEL_ROLES and option.tier not in assigned:
            roles[option.tier] = option.id
            assigned.add(option.tier)
    return roles


def resolve_model_role(platform: str, value: str) -> str:
    """Resolve a role keyword ('default'/'latest'/'prior') to its model id.

    Any other value (a concrete model id, valid or not) is returned unchanged
    for normal allowlist validation. Role keywords let callers (especially
    agents via MCP) say "the latest model" without tracking id churn; a
    stored role keyword re-resolves on every run, while a stored id stays
    pinned.
    """

    if value in VISIBILITY_MODEL_ROLES and platform in VISIBILITY_MODEL_CATALOG:
        return role_models_for_platform(platform)[value]
    return value


def visibility_model_roles_payload() -> dict[str, dict[str, str]]:
    """JSON-safe {platform: {role: model_id}} view for discovery endpoints."""

    return {
        platform: role_models_for_platform(platform)
        for platform in VISIBILITY_MODEL_CATALOG
    }


def model_credit_units(platform: str, model: str | None) -> Decimal | None:
    """Return the per-probe price of the model a probe will run, or None for flat pricing.

    Pricing is per model, never per selection mechanics: ``model=None`` (no
    selection) resolves to the platform default, so a default entry that
    carries an explicit ``credit_units`` (gemini-3.8-flash, grok-4.3) prices
    unselected probes too. None means "price this probe at the flat default
    rate": the resolved entry has no explicit price, or the model has since
    left the catalog (settlement of old probes uses their stored
    reserved_credits, never this function).
    """

    if model is None or not str(model).strip():
        if platform not in VISIBILITY_MODEL_CATALOG:
            return None
        model = default_model_for_platform(platform)
    option = _find_option(platform, model)
    if option is None or option.credit_units is None:
        return None
    return option.credit_units


def timeout_seconds_for_model(platform: str, model: str | None) -> int | None:
    """Per-model call timeout override, or None for the platform default."""

    option = _find_option(platform, model)
    return option.timeout_seconds if option else None


def _credits_per_probe(option: ModelOption) -> Decimal:
    """Resolved price for a catalog entry: its explicit price, else the flat rate."""

    if option.credit_units is None:
        return DEFAULT_PROBE_CREDIT_UNITS
    return option.credit_units


def visibility_model_prices() -> dict[str, str]:
    """Audit snapshot of explicit model prices as {"platform:model": price}.

    Recorded in action_decisions.limits_applied so a decision row shows the
    price ladder in force when it was made. Models without an explicit price
    use DEFAULT_PROBE_CREDIT_UNITS and are omitted; explicitly priced defaults
    such as Grok and Gemini are included.
    """

    prices: dict[str, str] = {}
    for platform, options in VISIBILITY_MODEL_CATALOG.items():
        for option in options:
            if option.credit_units is not None:
                prices[f"{platform}:{option.id}"] = str(option.credit_units)
    return prices


def visibility_model_catalog_payload() -> dict[str, list[dict[str, object]]]:
    """JSON-safe catalog view for discovery endpoints and client pickers.

    ``credits_per_probe`` is the product price as a string (matching the
    credit fields elsewhere in the API): each entry's explicit price when set,
    otherwise the flat default price. ``tier`` is the
    stable generation badge ("latest"/"prior"/"lite"/"standard"); UI labels
    belong in the client.
    """

    return {
        platform: [
            {
                "id": option.id,
                "label": option.label,
                "default": option.default,
                "tier": option.tier or "standard",
                "credits_per_probe": str(_credits_per_probe(option)),
            }
            for option in options
        ]
        for platform, options in VISIBILITY_MODEL_CATALOG.items()
    }


__all__ = [
    "DEFAULT_PROBE_CREDIT_UNITS",
    "ModelOption",
    "VISIBILITY_MODEL_CATALOG",
    "VISIBILITY_MODEL_ROLES",
    "VISIBILITY_MODEL_TIERS",
    "allowed_visibility_models_by_platform",
    "default_model_for_platform",
    "model_credit_units",
    "resolve_model_role",
    "role_models_for_platform",
    "timeout_seconds_for_model",
    "visibility_model_catalog_payload",
    "visibility_model_prices",
    "visibility_model_roles_payload",
]
