"""Default tests are offline, independent of local credentials and dotenv files."""

import hashlib
import ipaddress
import os
import socket
import sys

import pytest

# This runs before application modules are imported during collection.
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
for name in list(os.environ):
    if name.startswith(
        (
            "SUPABASE_",
            "STRIPE_",
            "RESEND_",
            "SMTP_",
            "OPENAI_",
            "PERPLEXITY_",
            "GEMINI_",
            "GOOGLE_",
            "XAI_",
            "GROK_",
            "ANTHROPIC_",
            "OPENROUTER_",
            "ENGINE_",
            "ENABLE_",
            "MCP_",
            "SLEEPWALKER_",
            "SCHEDULER_",
            "VISIBILITY_WORKER_",
            "CONTENT_RUN_WORKER_",
            "SW_",
            "PUBLIC_APP_URL",
            "AUDIT_RETENTION_",
            "MAX_REQUEST_BODY_",
            "API_KEY_RATE_LIMIT_",
        )
    ):
        os.environ.pop(name)


def _test_secret(label: str) -> str:
    """A fixed, random-looking 64-character value for one shared test secret."""

    return hashlib.sha256(f"sleepwalker offline test suite: {label}".encode()).hexdigest()


# Services refuse weak shared secrets at startup (see secret_policy.py), so the
# suite runs with strong values. They are derived here, not real credentials.
TEST_SHARED_SECRETS = {
    "SCHEDULER_SECRET": _test_secret("scheduler"),
    "ENGINE_INTERNAL_MCP_SECRET": _test_secret("internal mcp"),
    "VISIBILITY_WORKER_SECRET": _test_secret("visibility worker"),
}
os.environ.update(TEST_SHARED_SECRETS)


@pytest.fixture(autouse=True)
def visibility_platforms_have_keys(monkeypatch):
    """Provider calls are mocked in tests, so every visibility platform counts as configured.

    Tests of the provider-key check replace
    engine_service._configured_visibility_platforms again.
    """

    engine = sys.modules.get("engine_service")
    if engine is not None and hasattr(engine, "VISIBILITY_PLATFORM_KEY_ENV"):
        monkeypatch.setattr(
            engine,
            "_configured_visibility_platforms",
            lambda: frozenset(engine.VISIBILITY_PLATFORM_KEY_ENV),
        )


@pytest.fixture(autouse=True)
def loopback_network_only(monkeypatch):
    connect = socket.socket.connect
    connect_ex = socket.socket.connect_ex
    resolve = socket.getaddrinfo

    def allowed(host):
        if isinstance(host, bytes):
            host = host.decode("ascii")
        if host == "localhost":
            return True
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    def check(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and not allowed(address[0]):
            raise AssertionError(f"External network disabled in tests: {address[0]}")

    def guarded_connect(sock, address):
        check(sock, address)
        return connect(sock, address)

    def guarded_connect_ex(sock, address):
        check(sock, address)
        return connect_ex(sock, address)

    def guarded_resolve(host, *args, **kwargs):
        if not allowed(host):
            raise AssertionError(f"External DNS disabled in tests: {host}")
        return resolve(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_resolve)
