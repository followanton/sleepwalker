import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

import engine_service
from tests.conftest import TEST_SHARED_SECRETS

ENGINE_DIR = Path(__file__).resolve().parents[1]
# Derived at runtime: a fixed 64-character value, not a real credential.
HS256_SECRET = hashlib.sha256(b"sleepwalker offline test suite: hs256").hexdigest()


def _claims(**overrides):
    claims = {
        "sub": "00000000-0000-4000-8000-000000000001",
        "aud": "authenticated",
        "role": "authenticated",
        "exp": int(time.time()) + 300,
    }
    claims.update(overrides)
    return {key: value for key, value in claims.items() if value is not None}


def _hs256(secret=HS256_SECRET, **overrides):
    return jwt.encode(_claims(**overrides), secret, algorithm="HS256")


@pytest.fixture
def jwks(monkeypatch):
    """An ES256 signing key served through a real PyJWKClient, offline."""

    private_key = ec.generate_private_key(ec.SECP256R1())
    public_jwk = jwt.algorithms.ECAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
    client = jwt.PyJWKClient("https://auth.example.test/auth/v1/.well-known/jwks.json", cache_keys=True)
    fetches = []

    def fetch_data():
        # Stands in for the HTTP fetch and, like the real method, fills the cache.
        fetches.append(1)
        data = {"keys": [dict(public_jwk, kid="current-key", use="sig", alg="ES256")]}
        if client.jwk_set_cache is not None:
            client.jwk_set_cache.put(data)
        return data

    client.fetch_data = fetch_data
    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://auth.example.test")
    monkeypatch.setattr(engine_service, "_get_jwks_client", lambda: client)
    monkeypatch.setattr(engine_service, "_jwks_last_forced_refetch", None)

    def sign(kid="current-key", **overrides):
        return jwt.encode(_claims(**overrides), private_key, algorithm="ES256", headers={"kid": kid})

    return sign, fetches


def _run_engine_import(cases):
    """Import engine_service in a clean interpreter once per environment case.

    Returns, per case, the startup error message or None when the import works.
    """

    script = r"""
import importlib, json, os, sys
base = json.loads(sys.argv[1])
cases = json.loads(sys.argv[2])
results = []
for extra in cases:
    os.environ.clear()
    os.environ.update(base)
    os.environ.update(extra)
    for name in ("engine_service", "notifications"):
        sys.modules.pop(name, None)
    try:
        importlib.import_module("engine_service")
    except RuntimeError as exc:
        results.append(str(exc))
    else:
        results.append(None)
print(json.dumps(results))
"""
    base = {
        "HOME": os.environ.get("HOME", "/tmp"),
        "PATH": os.defpath,
        "PYTHON_DOTENV_DISABLED": "1",
    }
    completed = subprocess.run(
        [sys.executable, "-c", script, json.dumps(base), json.dumps(cases)],
        cwd=ENGINE_DIR,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    return json.loads(completed.stdout.strip().splitlines()[-1])


def test_engine_refuses_to_start_with_missing_or_weak_configuration():
    required = {
        "SUPABASE_URL": "http://127.0.0.1:54321",
        "SUPABASE_SERVICE_ROLE_KEY": "service-role-key-for-a-local-test",
    }
    results = _run_engine_import([
        {},
        {"SUPABASE_URL": "http://127.0.0.1:54321"},
        {**required, "SCHEDULER_SECRET": "test-secret"},
        {**required, "VISIBILITY_WORKER_SECRET": "generate_a_long_random_secret_here_please_now"},
        {**required, "ENGINE_INTERNAL_MCP_SECRET": "ab" * 20},
        {**required, "SUPABASE_JWT_SECRET": "too-short"},
        {**required, "SMTP_HOST": "smtp.example.com"},
        {**required, **TEST_SHARED_SECRETS, "SUPABASE_JWT_SECRET": HS256_SECRET},
    ])

    assert "SUPABASE_URL" in results[0] and "SUPABASE_SERVICE_ROLE_KEY" in results[0]
    assert "SUPABASE_SERVICE_ROLE_KEY" in results[1]
    assert results[2].startswith("SCHEDULER_SECRET must be at least 32 characters")
    assert results[3].startswith("VISIBILITY_WORKER_SECRET looks like a placeholder")
    assert results[4].startswith("ENGINE_INTERNAL_MCP_SECRET is not random enough")
    assert "SUPABASE_JWT_SECRET" in results[5]
    assert results[6] == "SMTP_FROM is required when SMTP_HOST is set"
    assert results[7] is None


def test_self_hosting_defaults():
    # conftest clears these variables, so the module holds its code defaults.
    assert engine_service.ENABLE_VISIBILITY_ACTION_ENDPOINTS is True
    assert engine_service.ENABLE_TOOLBOX_ACTION_ENDPOINTS is True
    assert engine_service.ENABLE_VISIBILITY_PROBE_WORKER is True
    assert engine_service.ENABLE_MCP_WRITE_TOKEN_SCOPES is True
    assert engine_service.ENABLE_API_KEY_WRITE_SCOPES is True
    # Credits are a hard limit unless the operator turns enforcement off.
    assert engine_service.ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT is True
    assert engine_service.ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT is True
    assert engine_service.ENABLE_API_DOCS is False
    assert engine_service.ENGINE_CORS_ORIGINS == ["http://localhost:3000", "http://127.0.0.1:3000"]
    assert engine_service.MAX_REQUEST_BODY_BYTES == 2 * 1024 * 1024
    assert engine_service.AUDIT_RETENTION_DAYS == 90
    assert engine_service._get_referer_header() is None


def test_removed_auth_switches_are_gone():
    for name in (
        "ENGINE_TOKEN",
        "ENGINE_ALLOW_LEGACY_TOKEN",
        "ENGINE_REQUIRE_AUTH",
        "_validate_legacy_token",
        "_require_engine_auth",
        "_blocked_user_ids",
        "_is_blocked_user",
    ):
        assert not hasattr(engine_service, name), name


@pytest.mark.parametrize("path,header,attribute", [
    ("/v1/scheduler/tick", "x-scheduler-secret", "SCHEDULER_SECRET"),
    ("/v1/internal/visibility/probes/process", "x-visibility-worker-secret", "VISIBILITY_WORKER_SECRET"),
    ("/v1/internal/mcp/tests/list", "x-internal-mcp-secret", "ENGINE_INTERNAL_MCP_SECRET"),
])
def test_shared_secrets_are_compared_in_constant_time(monkeypatch, path, header, attribute):
    compared = []
    real_compare = engine_service.hmac.compare_digest

    def recording_compare(left, right):
        compared.append((type(left), type(right)))
        return real_compare(left, right)

    monkeypatch.setattr(engine_service.hmac, "compare_digest", recording_compare)
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: pytest.fail("no work without a valid secret"))
    monkeypatch.setattr(engine_service, "_scheduler_tick_locked", lambda: pytest.fail("no tick without a valid secret"))
    body = {"worker_id": "worker-1"} if "probes" in path else {"user_id": "user-1"}
    client = TestClient(engine_service.app)

    configured = getattr(engine_service, attribute)
    for supplied in [configured[:-1] + "0", "wrong", configured.upper()]:
        response = client.post(path, json=body, headers={header: supplied})
        assert response.status_code == 401, supplied
    assert client.post(path, json=body).status_code == 401
    # A non-ASCII header value must be refused, not crash the comparison.
    response = client.post(path, json=body, headers={header: "secrét".encode("latin-1")})
    assert response.status_code == 401
    assert compared and all(kinds == (bytes, bytes) for kinds in compared)

    monkeypatch.setattr(engine_service, attribute, "")
    assert client.post(path, json=body, headers={header: configured}).status_code == 500


def test_hs256_token_is_accepted_only_with_the_configured_secret(monkeypatch):
    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://auth.example.test")
    monkeypatch.setattr(engine_service, "_get_jwks_client", lambda: pytest.fail("HS256 must not use JWKS"))

    monkeypatch.setattr(engine_service, "SUPABASE_JWT_SECRET", "")
    assert engine_service._validate_supabase_jwt(_hs256()) is None

    monkeypatch.setattr(engine_service, "SUPABASE_JWT_SECRET", HS256_SECRET)
    payload = engine_service._validate_supabase_jwt(_hs256())
    assert payload["sub"] == "00000000-0000-4000-8000-000000000001"
    assert engine_service._validate_supabase_jwt(_hs256(secret="another-secret-that-is-at-least-32-chars")) is None


def test_none_and_other_algorithms_are_rejected(monkeypatch, jwks):
    sign, _fetches = jwks
    monkeypatch.setattr(engine_service, "SUPABASE_JWT_SECRET", HS256_SECRET)

    unsigned = jwt.encode(_claims(), None, algorithm="none")
    assert engine_service._validate_supabase_jwt(unsigned) is None
    hs512 = jwt.encode(_claims(), HS256_SECRET + "-for-hs512-signing-key-length", algorithm="HS512")
    assert engine_service._validate_supabase_jwt(hs512) is None
    assert engine_service._validate_supabase_jwt("not-a-jwt") is None
    # The asymmetric path still works next to the HS256 fallback.
    assert engine_service._validate_supabase_jwt(sign())["aud"] == "authenticated"


def test_jwks_token_checks_audience_expiry_and_subject(monkeypatch, jwks):
    sign, _fetches = jwks

    assert engine_service._validate_supabase_jwt(sign())["sub"] == "00000000-0000-4000-8000-000000000001"
    assert engine_service._validate_supabase_jwt(sign(aud="anon")) is None
    assert engine_service._validate_supabase_jwt(sign(exp=int(time.time()) - 10)) is None
    assert engine_service._validate_supabase_jwt(sign(exp=None)) is None
    assert engine_service._validate_supabase_jwt(sign(sub=None)) is None


def test_issuer_is_enforced_when_configured(monkeypatch):
    issuer = "http://127.0.0.1:54321/auth/v1"
    monkeypatch.setattr(engine_service, "SUPABASE_JWT_SECRET", HS256_SECRET)

    monkeypatch.setattr(engine_service, "SUPABASE_JWT_ISSUER", "")
    assert engine_service._validate_supabase_jwt(_hs256(iss="https://elsewhere.example.test/auth/v1")) is not None

    monkeypatch.setattr(engine_service, "SUPABASE_JWT_ISSUER", issuer)
    assert engine_service._validate_supabase_jwt(_hs256(iss=issuer)) is not None
    assert engine_service._validate_supabase_jwt(_hs256(iss="https://elsewhere.example.test/auth/v1")) is None
    assert engine_service._validate_supabase_jwt(_hs256()) is None


def test_jwks_client_is_shared_and_unknown_key_ids_refetch_at_most_once_a_minute(monkeypatch, jwks):
    sign, fetches = jwks

    assert engine_service._validate_supabase_jwt(sign()) is not None
    assert engine_service._validate_supabase_jwt(sign()) is not None
    assert len(fetches) == 1, "the key set is cached between requests"

    for _ in range(5):
        assert engine_service._validate_supabase_jwt(sign(kid="made-up")) is None
    assert len(fetches) == 2, "unknown key ids force at most one refetch per minute"

    monkeypatch.setattr(engine_service, "_jwks_last_forced_refetch", time.monotonic() - 61)
    assert engine_service._validate_supabase_jwt(sign(kid="made-up")) is None
    assert len(fetches) == 3


def test_get_jwks_client_returns_one_instance_per_process(monkeypatch):
    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://auth.example.test")
    monkeypatch.setattr(engine_service, "_jwks_client", None)
    monkeypatch.setattr(engine_service, "_jwks_client_url", "")

    first = engine_service._get_jwks_client()
    assert engine_service._get_jwks_client() is first
    assert first.uri == "https://auth.example.test/auth/v1/.well-known/jwks.json"


def test_user_routes_accept_hs256_tokens_end_to_end(monkeypatch):
    from tests.test_engine_service import _VisibilityFakeClient

    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://auth.example.test")
    monkeypatch.setattr(engine_service, "SUPABASE_JWT_SECRET", HS256_SECRET)
    db = _VisibilityFakeClient(profiles=[{
        "id": "00000000-0000-4000-8000-000000000001",
        "email": "user@example.com",
        "suspended_at": None,
        "suspended_reason": None,
    }])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: db)
    client = TestClient(engine_service.app)

    assert client.get("/v1/tests", headers={"Authorization": f"Bearer {_hs256()}"}).status_code == 200
    assert client.get("/v1/tests", headers={"Authorization": "Bearer " + _hs256(secret="x" * 40)}).status_code == 401
    assert client.get("/v1/tests").status_code == 401


# The Supabase CLI's published default JWT secret, built at run time so the
# literal value does not sit in the repository.
SUPABASE_CLI_DEFAULT_JWT_SECRET = "-".join(
    ["super", "secret", "jwt", "token", "with", "at", "least", "32", "characters", "long"]
)


def test_startup_warns_when_the_jwt_secret_is_the_supabase_cli_default(monkeypatch, caplog):
    monkeypatch.setattr(engine_service, "SUPABASE_JWT_SECRET", SUPABASE_CLI_DEFAULT_JWT_SECRET)
    monkeypatch.setattr(engine_service, "_configure_logging", lambda: None)
    monkeypatch.setattr(engine_service, "_log_visibility_model_resolution", lambda: None)

    with caplog.at_level("WARNING", logger=engine_service.logger.name):
        engine_service._init_engine()

    warnings = [record.getMessage() for record in caplog.records if "SUPABASE_JWT_SECRET" in record.getMessage()]
    assert len(warnings) == 1
    assert warnings[0].startswith("Security warning: SUPABASE_JWT_SECRET is the default JWT secret")
    assert "only on your own computer" in warnings[0]
    # The value itself is never logged.
    assert SUPABASE_CLI_DEFAULT_JWT_SECRET not in caplog.text


@pytest.mark.parametrize("secret", ["", HS256_SECRET, SUPABASE_CLI_DEFAULT_JWT_SECRET + "-changed"])
def test_no_warning_for_other_jwt_secrets(monkeypatch, caplog, secret):
    monkeypatch.setattr(engine_service, "SUPABASE_JWT_SECRET", secret)

    with caplog.at_level("WARNING", logger=engine_service.logger.name):
        engine_service._warn_if_jwt_secret_is_well_known()

    assert "SUPABASE_JWT_SECRET" not in caplog.text
