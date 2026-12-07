"""
Tests for per-run AI model selection on visibility runs.

Covers:
- sleepwalker/ac_models.py catalog invariants
- actions.py matrix-mode `models` map validation and probe stamping
- ac_query.query_citations threading the override down to platform dispatch
- engine_service plumbing: request conversion, probe execution, saved-test
  sanitizing, run persistence, and the GET /v1/visibility/models endpoint

No external calls: provider entry points are monkeypatched and the engine
tests reuse the in-memory Supabase fakes from test_engine_service.
"""

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import engine_service
from sleepwalker import ac_query
from sleepwalker.ac_models import (
    VISIBILITY_MODEL_CATALOG,
    VISIBILITY_MODEL_TIERS,
    allowed_visibility_models_by_platform,
    default_model_for_platform,
    model_credit_units,
    resolve_model_role,
    role_models_for_platform,
    timeout_seconds_for_model,
    visibility_model_catalog_payload,
)
from sleepwalker.actions import (
    DEFAULT_ACTION_LIMITS,
    DEFAULT_VISIBILITY_MODELS_BY_PLATFORM,
    VISIBILITY_PLATFORMS,
    ActionActor,
    VisibilityProbeRequest,
    VisibilityRunRequest,
    authorize_visibility_run,
    build_visibility_requested_work,
    estimate_visibility_run_credits,
    expand_visibility_probes,
    fund_probes_in_order,
    probe_credit_units,
)

from tests.test_engine_service import _VisibilityFakeClient


def _matrix_request(**overrides):
    base = dict(
        url="https://example.com",
        target_entity="Example",
        prompts=("What is the best AI visibility tool?",),
        platforms=("perplexity", "openai"),
    )
    base.update(overrides)
    return VisibilityRunRequest(**base)


class TestModelCatalog:
    """Invariants every catalog edit must keep."""

    def test_every_platform_has_exactly_one_default(self):
        for platform, options in VISIBILITY_MODEL_CATALOG.items():
            defaults = [option for option in options if option.default]
            assert len(defaults) == 1, f"{platform} must have exactly one default"

    def test_model_ids_unique_per_platform(self):
        for platform, options in VISIBILITY_MODEL_CATALOG.items():
            ids = [option.id for option in options]
            assert len(ids) == len(set(ids)), f"duplicate model id for {platform}"

    def test_catalog_platforms_match_visibility_platforms(self):
        assert set(VISIBILITY_MODEL_CATALOG) == set(VISIBILITY_PLATFORMS)

    def test_actions_allowlist_derives_from_catalog(self):
        assert DEFAULT_VISIBILITY_MODELS_BY_PLATFORM == (
            allowed_visibility_models_by_platform()
        )

    def test_catalog_defaults_match_env_fallbacks(self, monkeypatch):
        """Removing an env override must resolve to the catalog default."""
        for env_var in (
            "PERPLEXITY_MODEL",
            "OPENAI_WEB_SEARCH_MODEL",
            "XAI_GROK_MODEL",
            "GEMINI_MODEL",
        ):
            monkeypatch.delenv(env_var, raising=False)
        assert ac_query._get_perplexity_model() == default_model_for_platform("perplexity")
        assert ac_query._get_openai_model() == default_model_for_platform("openai")
        assert ac_query._get_grok_model() == default_model_for_platform("grok")
        assert ac_query._get_gemini_model() == default_model_for_platform("gemini")

    def test_every_non_default_entry_has_an_explicit_price_and_a_valid_badge(self):
        for platform, options in VISIBILITY_MODEL_CATALOG.items():
            for option in options:
                if not option.default:
                    # A badge is optional (an entry without one is reported
                    # as "standard"), but a badge that is set must be known.
                    if option.tier is not None:
                        assert option.tier in VISIBILITY_MODEL_TIERS, (
                            f"{platform}:{option.id} has an unknown tier badge"
                        )
                    assert option.credit_units is not None, (
                        f"{platform}:{option.id} needs an explicit credit_units price"
                    )
                    assert option.credit_units > 0
                else:
                    # A default may carry its own explicit price (pricing is
                    # per model, not per selection mechanics); without one it
                    # costs the flat rate. It may also carry a badge.
                    if option.credit_units is not None:
                        assert option.credit_units > 0
                    if option.tier is not None:
                        assert option.tier in VISIBILITY_MODEL_TIERS

    def test_first_tiered_entry_designates_the_role(self):
        """Tiers may be shared; catalog order picks the role target.

        openai encodes the live case: gpt-6.1-sol, gpt-5.6-terra and
        gpt-5.4-mini all carry tier prior, and the keyword must resolve to
        gpt-6.1-sol (first) while the others stay selectable by id at their
        own price.
        """
        prior_entries = [
            option.id
            for option in VISIBILITY_MODEL_CATALOG["openai"]
            if option.tier == "prior"
        ]
        assert prior_entries == ["gpt-6.1-sol", "gpt-5.6-terra", "gpt-5.4-mini"]
        assert role_models_for_platform("openai")["prior"] == "gpt-6.1-sol"
        assert resolve_model_role("openai", "prior") == "gpt-6.1-sol"

    def test_role_table_is_total_with_sharing_allowed(self):
        for platform in VISIBILITY_MODEL_CATALOG:
            roles = role_models_for_platform(platform)
            assert set(roles) == {"default", "latest", "prior"}
            allowed = {o.id for o in VISIBILITY_MODEL_CATALOG[platform]}
            assert set(roles.values()) <= allowed
        # The concrete role targets the catalog encodes today: perplexity has
        # a single model, so latest and prior fall back to its default; grok's
        # badged default fills its own prior role.
        assert role_models_for_platform("perplexity") == {
            "default": "sonar", "latest": "sonar", "prior": "sonar",
        }
        assert role_models_for_platform("openai") == {
            "default": "gpt-6-luna", "latest": "gpt-6.2-sol", "prior": "gpt-6.1-sol",
        }
        assert role_models_for_platform("grok") == {
            "default": "grok-4.3", "latest": "grok-4.7", "prior": "grok-4.3",
        }
        assert role_models_for_platform("gemini") == {
            "default": "gemini-3.8-flash", "latest": "gemini-4-argon", "prior": "gemini-3.6-flash",
        }

    def test_resolve_model_role(self):
        assert resolve_model_role("openai", "latest") == "gpt-6.2-sol"
        assert resolve_model_role("perplexity", "prior") == "sonar"
        assert resolve_model_role("gemini", "latest") == "gemini-4-argon"
        # Non-role values pass through untouched, valid or not, including
        # "lite", which is a tier but deliberately not a role keyword.
        assert resolve_model_role("openai", "gpt-5.6-terra") == "gpt-5.6-terra"
        assert resolve_model_role("openai", "lite") == "lite"
        assert resolve_model_role("openai", "made-up") == "made-up"

    def test_model_credit_helpers(self):
        # Per-model prices; same-tier models can differ (terra 6 vs gpt-5.4-mini 1).
        assert model_credit_units("openai", "gpt-6.1-sol") == Decimal("6.00")
        assert model_credit_units("openai", "gpt-5.6-terra") == Decimal("6.00")
        assert model_credit_units("openai", "gpt-5.4-mini") == Decimal("1.00")
        assert model_credit_units("grok", "grok-4.3") == Decimal("6.00")
        assert model_credit_units("grok", "grok-4.7") == Decimal("15.00")
        assert model_credit_units("gemini", "gemini-3.8-flash") == Decimal("3.00")
        assert model_credit_units("gemini", "gemini-4-argon") == Decimal("4.00")
        assert model_credit_units("gemini", "gemini-3.6-flash") == Decimal("2.00")
        assert model_credit_units("gemini", "gemini-3.5-flash-lite") == Decimal("1.00")
        # Unpriced defaults, missing selections, and retired ids fall back to
        # the flat rate (None); a priced default resolves whether it is named
        # explicitly or reached implicitly with no selection.
        assert model_credit_units("perplexity", "sonar") is None
        assert model_credit_units("perplexity", None) is None
        assert model_credit_units("openai", "gpt-6-luna") is None
        assert model_credit_units("openai", None) is None
        assert model_credit_units("perplexity", "retired-model") is None
        assert model_credit_units("perplexity", "sonar-pro") is None  # retired
        assert model_credit_units("openai", "gpt-5.5") is None  # retired
        assert model_credit_units("gemini", "gemini-3.7-flash") is None  # retired
        assert model_credit_units("grok", "grok-4-fast") is None  # retired slug
        assert model_credit_units("gemini", None) == Decimal("3.00")
        assert model_credit_units("grok", None) == Decimal("6.00")
        # Slow flagships carry their own timeout; everything else inherits.
        assert timeout_seconds_for_model("grok", "grok-4.3") == 60
        assert timeout_seconds_for_model("grok", "grok-4.7") == 150
        assert timeout_seconds_for_model("openai", "gpt-6.1-sol") == 120
        assert timeout_seconds_for_model("openai", "gpt-5.6-terra") == 90
        assert timeout_seconds_for_model("gemini", "gemini-4-argon") == 90
        assert timeout_seconds_for_model("openai", "gpt-6-luna") is None
        assert timeout_seconds_for_model("grok", "grok-4-fast") is None
        assert timeout_seconds_for_model("perplexity", None) is None

    def test_payload_is_json_safe_with_stable_pricing_fields(self):
        payload = visibility_model_catalog_payload()
        json.dumps(payload)
        for platform, options in payload.items():
            assert platform in VISIBILITY_PLATFORMS
            assert sum(1 for option in options if option["default"]) == 1
            for option in options:
                assert set(option) == {
                    "id", "label", "default", "tier", "credits_per_probe",
                }
                if option["default"]:
                    # A priced default advertises its own price; an unpriced
                    # one advertises the flat rate.
                    expected = model_credit_units(platform, option["id"])
                    assert option["credits_per_probe"] == str(
                        expected
                        if expected is not None
                        else DEFAULT_ACTION_LIMITS.credit_units_per_visibility_probe
                    )
                else:
                    assert option["tier"] in VISIBILITY_MODEL_TIERS | {"standard"}
                    # The payload price must equal the catalog entry's
                    # explicit per-model price.
                    assert option["credits_per_probe"] == str(
                        model_credit_units(platform, option["id"])
                    )
        # The priced-default case concretely: gemini's unbadged default
        # (3.8-flash) carries its own 3-credit price.
        gemini_default = next(
            option for option in payload["gemini"] if option["default"]
        )
        assert gemini_default["id"] == "gemini-3.8-flash"
        assert gemini_default["tier"] == "standard"
        assert gemini_default["credits_per_probe"] == "3.00"


class TestMatrixModelsExpansion:
    """actions.expand_visibility_probes with the matrix-mode models map."""

    def test_no_models_map_leaves_probe_models_none(self):
        probes = expand_visibility_probes(_matrix_request())
        assert [probe.model for probe in probes] == [None, None]

    def test_models_map_applied_per_platform_with_aliases(self):
        probes = expand_visibility_probes(
            _matrix_request(models={"perplexity": "sonar", "ChatGPT": "gpt-5.6-terra"})
        )
        by_platform = {probe.platform: probe.model for probe in probes}
        assert by_platform == {"perplexity": "sonar", "openai": "gpt-5.6-terra"}

    def test_models_map_accepts_role_keywords(self):
        probes = expand_visibility_probes(
            _matrix_request(models={"perplexity": "latest", "openai": "Latest"})
        )
        by_platform = {probe.platform: probe.model for probe in probes}
        # Keywords resolve to concrete ids before storage; matching is
        # case-insensitive like platform names. Perplexity has no separate
        # latest model, so its keyword resolves to the default.
        assert by_platform == {"perplexity": "sonar", "openai": "gpt-6.2-sol"}

    def test_role_keyword_resolving_to_default_prices_flat(self):
        # "prior" on perplexity falls back to the default model, so the probe
        # stores the default id and prices at 1 credit: the price follows
        # the model, never the role name.
        request = _matrix_request(models={"perplexity": "prior"})
        probes = expand_visibility_probes(request)
        by_platform = {probe.platform: probe.model for probe in probes}
        assert by_platform["perplexity"] == "sonar"
        perplexity_probe = next(p for p in probes if p.platform == "perplexity")
        assert probe_credit_units(perplexity_probe) == Decimal("1.00")

    def test_partial_models_map_leaves_other_platforms_default(self):
        probes = expand_visibility_probes(
            _matrix_request(models={"openai": "gpt-6.1-sol"})
        )
        by_platform = {probe.platform: probe.model for probe in probes}
        assert by_platform == {"perplexity": None, "openai": "gpt-6.1-sol"}

    def test_models_map_rejected_in_probes_mode(self):
        request = VisibilityRunRequest(
            url="https://example.com",
            target_entity="Example",
            probes=(
                VisibilityProbeRequest(prompt="q", platform="perplexity"),
            ),
            models={"perplexity": "sonar"},
        )
        with pytest.raises(ValueError, match="models_map_requires_prompt_platform_matrix"):
            expand_visibility_probes(request)

    def test_model_for_unrequested_platform_rejected(self):
        with pytest.raises(ValueError, match="model_platform_not_requested"):
            expand_visibility_probes(_matrix_request(models={"grok": "grok-4.3"}))

    def test_unknown_model_rejected(self):
        with pytest.raises(ValueError, match="unsupported_model"):
            expand_visibility_probes(
                _matrix_request(models={"perplexity": "sonar-huge"})
            )

    def test_unknown_platform_key_rejected(self):
        with pytest.raises(ValueError, match="unsupported_platform"):
            expand_visibility_probes(
                _matrix_request(models={"copilot": "copilot-fast"})
            )

    def test_duplicate_platform_via_alias_rejected(self):
        with pytest.raises(ValueError, match="duplicate_model_platform"):
            expand_visibility_probes(
                _matrix_request(
                    models={"openai": "gpt-5.6-terra", "chatgpt": "gpt-5.4-mini"}
                )
            )

    def test_probe_mode_accepts_non_default_catalog_model(self):
        request = VisibilityRunRequest(
            url="https://example.com",
            target_entity="Example",
            probes=(
                VisibilityProbeRequest(
                    prompt="q", platform="grok", model="grok-4.3"
                ),
            ),
        )
        probes = expand_visibility_probes(request)
        assert probes[0].model == "grok-4.3"

    def test_requested_work_records_models_only_when_overridden(self):
        request = _matrix_request(models={"openai": "gpt-6.1-sol"})
        probes = expand_visibility_probes(request)
        work = build_visibility_requested_work(request, probes)
        assert work["models"] == ["openai:gpt-6.1-sol"]

        # Runs without model overrides leave models out of requested_work.
        default_request = _matrix_request()
        default_probes = expand_visibility_probes(default_request)
        assert "models" not in build_visibility_requested_work(
            default_request, default_probes
        )

    def test_limits_applied_records_allowed_models_and_prices(self):
        from sleepwalker.actions import _limits_applied

        applied = _limits_applied(DEFAULT_ACTION_LIMITS)
        assert applied["allowed_models_by_platform"] == {
            platform: sorted(models)
            for platform, models in DEFAULT_VISIBILITY_MODELS_BY_PLATFORM.items()
        }
        # Prices are recorded per model; there is no tier_credit_units field.
        assert "tier_credit_units" not in applied
        prices = applied["model_credit_units"]
        assert prices["openai:gpt-6.1-sol"] == "6.00"
        assert prices["grok:grok-4.7"] == "15.00"
        assert prices["gemini:gemini-4-argon"] == "4.00"
        # Unpriced defaults (Sonar, GPT-6 Luna) are omitted; explicitly priced
        # defaults remain.
        assert not any(key.endswith((":sonar", ":gpt-6-luna")) for key in prices)
        assert prices["gemini:gemini-3.8-flash"] == "3.00"


class TestPerModelBilling:
    """Per-model prices flow through estimation, funding, and authorization.

    Funding is strictly in probe (ordinal) order and stops at the first probe
    that no longer fits: the engine marks exactly the first N probes queued,
    so out-of-order funding would corrupt which rows get reserved credits.
    """

    def _mixed_probes(self):
        # Prices: gemini-3.6-flash 2, perplexity default 1, gpt-6.1-sol 6  ->  sum 9.
        request = VisibilityRunRequest(
            url="https://example.com",
            target_entity="Example",
            probes=(
                VisibilityProbeRequest(
                    prompt="prior?", platform="gemini", model="gemini-3.6-flash"
                ),
                VisibilityProbeRequest(prompt="default?", platform="perplexity"),
                VisibilityProbeRequest(
                    prompt="latest?", platform="openai", model="gpt-6.1-sol"
                ),
            ),
        )
        return request, expand_visibility_probes(request)

    def test_probe_credit_units_per_model(self):
        _, probes = self._mixed_probes()
        assert [probe_credit_units(p) for p in probes] == [
            Decimal("2.00"), Decimal("1.00"), Decimal("6.00"),
        ]

    def test_estimate_sums_per_model_prices(self):
        _, probes = self._mixed_probes()
        assert estimate_visibility_run_credits(probes) == Decimal("9.00")

    def test_same_tier_models_price_differently(self):
        # terra and gpt-5.4-mini are both "prior" but cost 6 and 1, which is the
        # whole point of per-model pricing over flat tiers.
        request = VisibilityRunRequest(
            url="https://example.com",
            target_entity="Example",
            probes=(
                VisibilityProbeRequest(prompt="q", platform="openai", model="gpt-5.6-terra"),
                VisibilityProbeRequest(prompt="q", platform="openai", model="gpt-5.4-mini"),
            ),
        )
        probes = expand_visibility_probes(request)
        assert [probe_credit_units(p) for p in probes] == [
            Decimal("6.00"), Decimal("1.00"),
        ]

    def test_fund_probes_in_order(self):
        _, probes = self._mixed_probes()  # prices 2, 1, 6
        assert fund_probes_in_order(probes, None) == (3, Decimal("9.00"))
        assert fund_probes_in_order(probes, Decimal("9.00")) == (3, Decimal("9.00"))
        # 3.00 funds the first two probes (2 + 1); the 6-credit probe no
        # longer fits.
        assert fund_probes_in_order(probes, "3.00") == (2, Decimal("3.00"))
        # In-order semantics: 1.50 cannot fund the first probe (2), so nothing
        # queues even though the 1-credit probe would fit by itself.
        assert fund_probes_in_order(probes, "1.50") == (0, Decimal("0.00"))

    def test_authorize_partial_funding_mixed_models(self):
        actor = ActionActor(
            actor_type="api_key",
            user_id="user-1",
            scopes=("visibility:runs:create",),
            source="api",
        )
        request, _ = self._mixed_probes()

        partial = authorize_visibility_run(
            actor, request, available_credits="3.00"
        )
        assert partial.allowed is True
        assert partial.reason == "partial_insufficient_credits"
        assert partial.estimated_credits == Decimal("9.00")
        assert partial.reserved_credits == Decimal("3.00")
        assert partial.queued_probe_count == 2
        assert partial.skipped_probe_count == 1
        assert partial.limits_applied["model_credit_units"]["gemini:gemini-3.6-flash"] == "2.00"

        denied = authorize_visibility_run(
            actor, request, available_credits="1.50"
        )
        assert denied.allowed is False
        assert denied.reason == "insufficient_credits"
        assert denied.reserved_credits == Decimal("0.00")

    def test_default_only_runs_price_exactly_as_before(self):
        request = _matrix_request()
        probes = expand_visibility_probes(request)
        assert estimate_visibility_run_credits(probes) == Decimal("2.00")
        assert fund_probes_in_order(probes, "20.00") == (2, Decimal("2.00"))

    def test_create_visibility_run_reserves_per_model_prices(self, monkeypatch):
        monkeypatch.setattr(
            engine_service, "_normalize_url", lambda url: "https://example.com"
        )
        fake_db = _VisibilityFakeClient(
            credit_grants=[{"user_id": "user-1", "remaining_credit_units": "20.00"}]
        )
        body = engine_service.VisibilityRunCreateRequest(
            url="example.com",
            target_entity="Example",
            prompts=["p0"],
            platforms=["perplexity", "openai"],
            models={"openai": "gpt-6.1-sol"},
        )
        response = engine_service._create_visibility_run_for_user(
            fake_db,
            {"user_id": "user-1", "email": "user@example.com"},
            body,
        )
        # perplexity default 1 + gpt-6.1-sol 6 = 7
        assert response.estimated_credits == "7.00"
        assert response.reserved_credits == "7.00"
        assert response.status == "queued"
        probes = fake_db.tables["visibility_probes"]
        assert {probe["platform"]: probe["model"] for probe in probes} == {
            "perplexity": None, "openai": "gpt-6.1-sol",
        }
        assert fake_db.tables["action_decisions"][0]["requested_work"]["models"] == ["openai:gpt-6.1-sol"]
        assert {p["platform"]: p["reserved_credits"] for p in probes} == {
            "perplexity": 1.0, "openai": 6.0,
        }
        assert fake_db.tables["usage_events"][0]["credit_units"] == 7.0
        assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "13.00"


class TestQueryCitationsModelOverride:
    """query_citations threads per-platform overrides into platform dispatch."""

    def _fake_prompt_result(self, prompt, model):
        return {
            "prompt": prompt,
            "response_text": f"answer from {model}",
            "citations": [],
            "mentioned": True,
            "tokens_used": 5,
        }

    def test_override_reaches_analyse_fn(self, monkeypatch):
        seen_models = []

        def fake_analyse(client, model, prompt, brand, url, domain, language, country):
            seen_models.append(model)
            return self._fake_prompt_result(prompt, model)

        monkeypatch.setenv("PERPLEXITY_API_KEY", "test-key")
        monkeypatch.delenv("PERPLEXITY_MODEL", raising=False)
        monkeypatch.setattr(
            ac_query, "_analyse_single_prompt_perplexity", fake_analyse
        )

        result = ac_query.query_citations(
            prompts=["best tools?"],
            brand_name="Example",
            url="https://example.com",
            platform="perplexity",
            models={"perplexity": "sonar-pro"},
        )
        assert seen_models == ["sonar-pro"]
        assert result["model"] == "sonar-pro"

    def test_no_override_uses_env_then_default(self, monkeypatch):
        seen_models = []

        def fake_analyse(client, model, prompt, brand, url, domain, language, country):
            seen_models.append(model)
            return self._fake_prompt_result(prompt, model)

        monkeypatch.setenv("PERPLEXITY_API_KEY", "test-key")
        monkeypatch.setattr(
            ac_query, "_analyse_single_prompt_perplexity", fake_analyse
        )

        monkeypatch.setenv("PERPLEXITY_MODEL", "sonar-pro")
        ac_query.query_citations(
            prompts=["q"], brand_name="B", url="https://example.com",
            platform="perplexity",
        )
        monkeypatch.delenv("PERPLEXITY_MODEL", raising=False)
        ac_query.query_citations(
            prompts=["q"], brand_name="B", url="https://example.com",
            platform="perplexity",
        )
        assert seen_models == ["sonar-pro", "sonar"]

    def test_multi_platform_overrides_routed_independently(self, monkeypatch):
        seen = {}

        def capture(platform):
            def fake_analyse(client, model, prompt, brand, url, domain, language, country):
                seen[platform] = model
                return self._fake_prompt_result(prompt, model)

            return fake_analyse

        monkeypatch.setenv("PERPLEXITY_API_KEY", "test-key")
        monkeypatch.setenv("XAI_API_KEY", "test-key")
        monkeypatch.delenv("PERPLEXITY_MODEL", raising=False)
        monkeypatch.delenv("XAI_GROK_MODEL", raising=False)
        monkeypatch.setattr(
            ac_query, "_analyse_single_prompt_perplexity", capture("perplexity")
        )
        monkeypatch.setattr(
            ac_query, "_analyse_single_prompt_grok", capture("grok")
        )

        result = ac_query.query_citations(
            prompts=["q"],
            brand_name="B",
            url="https://example.com",
            platform="perplexity,grok",
            models={"grok": "grok-4.3"},
        )
        assert seen == {"perplexity": "sonar", "grok": "grok-4.3"}
        assert result["error"] is None


class TestGeminiProviderMetadata:
    def test_gemini_metadata_extracts_usage_and_search_counts(self):
        usage = SimpleNamespace(
            prompt_token_count=100,
            candidates_token_count=50,
            total_token_count=175,
            cached_content_token_count=None,
            thoughts_token_count=25,
            tool_use_prompt_token_count=7,
        )
        candidates = [
            SimpleNamespace(
                grounding_metadata=SimpleNamespace(
                    web_search_queries=["best ai visibility tools", "sleepwalker ai"],
                    grounding_chunks=[object(), object(), object()],
                )
            ),
            SimpleNamespace(grounding_metadata=None),
        ]

        assert ac_query._gemini_usage_metadata(usage) == {
            "prompt_token_count": 100,
            "candidates_token_count": 50,
            "total_token_count": 175,
            "thoughts_token_count": 25,
            "tool_use_prompt_token_count": 7,
        }
        # Counts only: the query text belongs to the search trace, which
        # GEMINI_SEARCH_TRACE controls.
        assert ac_query._gemini_grounding_metadata(candidates) == {
            "web_search_query_count": 2,
            "grounding_chunk_count": 3,
        }


class TestEnginePlumbing:
    """engine_service request conversion, execution, and persistence."""

    def test_run_request_from_body_passes_models(self):
        body = engine_service.VisibilityRunCreateRequest(
            url="example.com",
            target_entity="Example",
            prompts=["p0"],
            platforms=["perplexity"],
            models={"perplexity": "sonar-pro"},
        )
        run_request = engine_service._visibility_run_request_from_body(
            body, "https://example.com"
        )
        assert run_request.models == {"perplexity": "sonar-pro"}

    def test_execute_visibility_probe_passes_model(self, monkeypatch):
        captured = {}

        def fake_query_citations(**kwargs):
            captured.update(kwargs)
            return {
                "results": [
                    {
                        "prompt": kwargs["prompts"][0],
                        "response_text": "ok",
                        "citations": [],
                        "mentioned": True,
                        "tokens_used": 3,
                        "platform": kwargs["platform"],
                    }
                ],
                "summary": {"mentioned_count": 1, "total_prompts": 1},
                "model": "sonar-pro",
            }

        monkeypatch.setattr(engine_service, "query_citations", fake_query_citations)
        probe = {
            "id": "probe-1",
            "run_id": "run-1",
            "user_id": "user-1",
            "prompt": "best tool?",
            "platform": "perplexity",
            "model": "sonar-pro",
            "target_entity": "Example",
            "target_url": "https://example.com",
        }
        outcome = engine_service._execute_visibility_probe(probe)
        assert captured["models"] == {"perplexity": "sonar-pro"}
        assert outcome["result"]["model"] == "sonar-pro"

    def test_execute_visibility_probe_without_model_passes_none(self, monkeypatch):
        captured = {}

        def fake_query_citations(**kwargs):
            captured.update(kwargs)
            return {
                "results": [
                    {
                        "prompt": kwargs["prompts"][0],
                        "response_text": "ok",
                        "citations": [],
                        "mentioned": False,
                        "tokens_used": 3,
                        "platform": kwargs["platform"],
                    }
                ],
                "summary": {},
                "model": "sonar",
            }

        monkeypatch.setattr(engine_service, "query_citations", fake_query_citations)
        probe = {
            "id": "probe-1",
            "run_id": "run-1",
            "user_id": "user-1",
            "prompt": "best tool?",
            "platform": "perplexity",
            "target_entity": "Example",
            "target_url": "https://example.com",
        }
        engine_service._execute_visibility_probe(probe)
        assert captured["models"] is None

    def test_sanitize_test_ai_models(self):
        sanitize = engine_service._sanitize_test_ai_models
        assert sanitize(None) is None
        assert sanitize("gpt-6.1-sol") is None
        assert sanitize({}) is None
        assert sanitize({"openai": "gpt-6.1-sol"}) == {"openai": "gpt-6.1-sol"}
        # Platform aliases normalize the same way run creation does.
        assert sanitize({"ChatGPT": "gpt-5.6-terra"}) == {"openai": "gpt-5.6-terra"}
        # Unknown model or platform entries degrade to defaults, not failures;
        # that includes ids the catalog has since retired.
        assert sanitize({"perplexity": "retired-model"}) is None
        assert sanitize({"perplexity": "sonar-pro"}) is None
        assert sanitize({"copilot": "copilot-fast"}) is None
        assert sanitize(
            {"perplexity": "retired-model", "grok": "grok-4.3"}
        ) == {"grok": "grok-4.3"}
        # Alias collisions drop the platform rather than letting jsonb key
        # order pick an arbitrary winner; other platforms are unaffected.
        assert sanitize({"openai": "gpt-5.4-mini", "chatgpt": "gpt-5.6-terra"}) is None
        assert sanitize(
            {"openai": "gpt-5.4-mini", "chatgpt": "gpt-5.6-terra", "grok": "grok-4.3"}
        ) == {"grok": "grok-4.3"}

    def test_managed_run_credit_plan_prices_model_overrides(self):
        """Saved-test reservations price tiered ai_models, not flat counts."""
        tiered = engine_service._managed_run_credit_plan(
            {
                "id": "t1",
                "url": "https://example.com",
                "prompts": ["p0", "p1"],
                "ai_platforms": "perplexity,openai",
                "ai_models": {"openai": "latest"},
            },
            "ai_citations",
        )
        # 2 prompts x (perplexity default 1 + openai latest = gpt-6.2-sol 6)
        assert tiered["estimated_credits"] == Decimal("14.00")
        assert tiered["requested_work"]["models"] == {"openai": "gpt-6.2-sol"}

        flat = engine_service._managed_run_credit_plan(
            {
                "id": "t1",
                "url": "https://example.com",
                "prompts": ["p0", "p1"],
                "ai_platforms": "perplexity,openai",
            },
            "ai_citations",
        )
        assert flat["estimated_credits"] == Decimal("4.00")
        assert "models" not in flat["requested_work"]


    def test_create_visibility_run_rejects_unknown_model(self, monkeypatch):
        from fastapi import HTTPException

        monkeypatch.setattr(
            engine_service, "_normalize_url", lambda url: "https://example.com"
        )
        fake_db = _VisibilityFakeClient(
            credit_grants=[{"user_id": "user-1", "remaining_credit_units": "20.00"}]
        )
        body = engine_service.VisibilityRunCreateRequest(
            url="example.com",
            target_entity="Example",
            prompts=["p0"],
            platforms=["perplexity"],
            models={"perplexity": "sonar-huge"},
        )
        with pytest.raises(HTTPException) as excinfo:
            engine_service._create_visibility_run_for_user(
                fake_db,
                {"user_id": "user-1", "email": "user@example.com"},
                body,
            )
        assert excinfo.value.status_code == 400
        assert "unsupported_model" in str(excinfo.value.detail)
        assert fake_db.tables["visibility_runs"] == []

    def test_models_endpoint_returns_catalog(self, monkeypatch):
        monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
        monkeypatch.setattr(
            engine_service, "ENABLE_VISIBILITY_ACTION_ENDPOINTS", True, raising=False
        )
        monkeypatch.setattr(
            engine_service, "SUPABASE_URL", "https://project.supabase.co", raising=False
        )
        monkeypatch.setattr(
            engine_service,
            "_validate_supabase_jwt",
            lambda token: {
                "sub": "user-1",
                "email": "user@example.com",
                "role": "authenticated",
            },
        )

        client = TestClient(engine_service.app)
        resp = client.get(
            "/v1/visibility/models",
            headers={"Authorization": "Bearer valid-token"},
        )
        assert resp.status_code == 200
        platforms = resp.json()["platforms"]
        assert set(platforms) == set(VISIBILITY_PLATFORMS)
        assert platforms["perplexity"] == [{
            "id": "sonar",
            "label": "Sonar",
            "default": True,
            "tier": "standard",
            "credits_per_probe": "1.00",
        }]
        assert {
            "id": "gpt-6.2-sol",
            "label": "GPT-6.2 Sol",
            "default": False,
            "tier": "latest",
            "credits_per_probe": "6.00",
        } in platforms["openai"]
        # A model without a badge is reported as "standard" at its own weight.
        assert {
            "id": "gpt-6.1-terra",
            "label": "GPT-6.1 Terra",
            "default": False,
            "tier": "standard",
            "credits_per_probe": "3.00",
        } in platforms["openai"]
        roles = resp.json()["roles"]
        assert set(roles) == set(VISIBILITY_PLATFORMS)
        for platform_roles in roles.values():
            assert set(platform_roles) == {"default", "latest", "prior"}

    def test_models_endpoint_disabled_without_flag(self, monkeypatch):
        monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
        monkeypatch.setattr(
            engine_service, "ENABLE_VISIBILITY_ACTION_ENDPOINTS", False, raising=False
        )
        client = TestClient(engine_service.app)
        resp = client.get(
            "/v1/visibility/models",
            headers={"Authorization": "Bearer valid-token"},
        )
        assert resp.status_code == 403


class TestResultsAtScale:
    """Paged status results and direct-run prompt drill-down."""

    def _run_row(self):
        return {
            "id": "run-1",
            "status": "completed",
            "url": "https://example.com",
            "target_entity": "Example",
            "competitors": [],
            "requested_probe_count": 3,
        }

    def _probe_rows(self):
        return [
            {"id": f"p{i}", "ordinal": i, "prompt": f"prompt {i}",
             "platform": "openai" if i < 2 else "perplexity",
             "model": "gpt-5.6-terra" if i < 2 else "sonar"}
            for i in range(3)
        ]

    def _result_rows(self):
        return [
            {"probe_id": f"p{i}", "run_id": "run-1",
             "prompt": f"prompt {i}",
             "platform": "openai" if i < 2 else "perplexity",
             "model": "gpt-5.6-terra" if i < 2 else "sonar",
             "response_text": f"answer {i} " + "x" * 50,
             "citations": [f"https://cite{i}.example.com"],
             "mentioned": i == 0, "tokens_used": 100 + i}
            for i in range(3)
        ]

    def test_status_results_paging_slices_lists_but_not_summary(self):
        response = engine_service._visibility_run_status_response(
            self._run_row(),
            probes=self._probe_rows(),
            results=self._result_rows(),
            include_results=True,
            results_offset=1,
            results_limit=1,
        )
        ca = response.ca_result
        assert ca["results_total"] == 3
        assert ca["results_offset"] == 1
        assert ca["results_returned"] == 1
        assert len(ca["results"]) == 1
        assert ca["results"][0]["prompt"] == "prompt 1"
        # Summary and totals always describe the full run.
        assert ca["summary"]["total_prompts"] == 3
        assert ca["summary"]["mentioned_count"] == 1
        assert ca["total_tokens"] == 100 + 101 + 102
        assert ca["platform"] == "openai,perplexity"
        # platform_results reflect the returned page only.
        assert set(ca["platform_results"]) == {"openai"}

    def test_status_results_default_is_unpaged(self):
        response = engine_service._visibility_run_status_response(
            self._run_row(),
            probes=self._probe_rows(),
            results=self._result_rows(),
            include_results=True,
        )
        ca = response.ca_result
        assert len(ca["results"]) == 3
        assert ca["results_total"] == 3
        assert ca["results_offset"] == 0
        assert ca["results_returned"] == 3

    def test_prompt_response_payload_selection_and_slicing(self):
        results = [
            {"prompt": f"prompt {i}",
             "platform": "openai" if i < 2 else "perplexity",
             "model": "gpt-5.6-terra",
             "response_text": "HEADtail" + str(i),
             "citations": [f"https://cite{i}.example.com"],
             "mentioned": True}
            for i in range(3)
        ]
        run = {"id": "run-1", "status": "completed", "url": "https://example.com"}

        by_index = engine_service._prompt_response_payload(
            results,
            engine_service.InternalMCPRequest(user_id="user-1", result_index=2),
            run=run,
        )
        assert by_index["result_index"] == 2
        assert by_index["platform"] == "perplexity"
        assert "test" not in by_index

        by_platform = engine_service._prompt_response_payload(
            results,
            engine_service.InternalMCPRequest(
                user_id="user-1", platform="openai", prompt_index=1
            ),
            run=run,
        )
        assert by_platform["result_index"] == 1

        sliced = engine_service._prompt_response_payload(
            results,
            engine_service.InternalMCPRequest(
                user_id="user-1", result_index=0, offset=4, max_chars=4,
                include_citations=False,
            ),
            run=run,
        )
        assert sliced["response_text"] == "tail"
        assert sliced["citation_count"] == 1
        assert "citations" not in sliced

        with pytest.raises(engine_service.HTTPException) as excinfo:
            engine_service._prompt_response_payload(
                results,
                engine_service.InternalMCPRequest(user_id="user-1", result_index=9),
                run=run,
            )
        assert "results available: 3" in str(excinfo.value.detail)
        assert excinfo.value.status_code == 404

    def test_direct_visibility_prompt_response_owner_scoped(self):
        fake_db = _VisibilityFakeClient(
            credit_grants=[{"user_id": "user-1", "remaining_credit_units": "20.00"}]
        )
        fake_db.tables["visibility_runs"].append(
            {**self._run_row(), "user_id": "user-1"}
        )
        fake_db.tables["visibility_probes"].extend(
            {**probe, "run_id": "run-1", "user_id": "user-1"}
            for probe in self._probe_rows()
        )
        fake_db.tables["visibility_probe_results"].extend(
            {**row, "user_id": "user-1"} for row in self._result_rows()
        )

        payload = engine_service._direct_visibility_prompt_response(
            fake_db, "run-1",
            engine_service.InternalMCPRequest(user_id="user-1", result_index=0),
        )
        assert payload is not None
        assert payload["prompt"] == "prompt 0"
        assert payload["model"] == "gpt-5.6-terra"
        assert payload["citations"] == ["https://cite0.example.com"]
        assert payload["run"]["target_entity"] == "Example"

        foreign = engine_service._direct_visibility_prompt_response(
            fake_db, "run-1",
            engine_service.InternalMCPRequest(user_id="someone-else", result_index=0),
        )
        assert foreign is None
