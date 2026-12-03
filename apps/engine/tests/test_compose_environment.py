"""Each Docker Compose service gets only the settings and secrets it uses.

deploy/compose/.env holds every secret of the instance. The MCP server must not
receive the provider keys, the JWT secret or the worker, scheduler and SMTP
secrets (see the secrets table in the security docs), and the engine must not
receive the MCP OAuth client secret. CI runs "docker compose config" on the
file; this test checks the variables without Docker.
"""

import re
from pathlib import Path

import pytest

ENGINE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = ENGINE_DIR.parents[1]
COMPOSE = REPO_ROOT / "deploy/compose/docker-compose.yml"

SECRETS_THE_MCP_SERVER_NEVER_GETS = {
    "SUPABASE_JWT_SECRET",
    "OPENAI_API_KEY",
    "PERPLEXITY_API_KEY",
    "XAI_API_KEY",
    "GEMINI_API_KEY",
    "VISIBILITY_WORKER_SECRET",
    "SCHEDULER_SECRET",
    "SMTP_PASSWORD",
}


def _service(name: str) -> list[str]:
    lines = COMPOSE.read_text().splitlines()
    start = lines.index(f"  {name}:")
    block = []
    for line in lines[start + 1:]:
        if line.strip() and not line.startswith("    "):
            break
        block.append(line)
    return block


def _environment(block: list[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    inside = False
    for line in block:
        if line.startswith("    ") and not line.startswith("     "):
            inside = line.strip() == "environment:"
            continue
        if inside and line.startswith("      ") and not line.strip().startswith("#"):
            key, _, value = line.strip().partition(":")
            values[key] = value.strip()
    return values


def _variables_read_by_the_mcp_server() -> set[str]:
    source = (ENGINE_DIR / "mcp_server_cloud.py").read_text()
    pattern = r"(?:os\.environ\.get|_env_int|_env_flag|_csv_env|require_strong_secret|optional_strong_secret)\(\s*\"([A-Z0-9_]+)\""
    names = set(re.findall(pattern, source))
    # mcp_tools.write_tools_enabled_from_env reads MCP_ENABLE_WRITE_TOOLS.
    names.add("MCP_ENABLE_WRITE_TOOLS")
    # PORT is read only when the file runs as a script, not under uvicorn.
    names.discard("PORT")
    return names


def test_the_mcp_server_gets_an_explicit_list_of_settings():
    block = _service("mcp")
    environment = _environment(block)

    assert not any(line.strip().startswith("env_file") for line in block), "the MCP server must not load all of .env"
    # Everything the server reads, plus uvicorn's trusted proxy setting, and nothing else.
    assert set(environment) == _variables_read_by_the_mcp_server() | {"FORWARDED_ALLOW_IPS"}
    assert not set(environment) & SECRETS_THE_MCP_SERVER_NEVER_GETS
    assert environment["ENGINE_INTERNAL_BASE_URL"] == "${ENGINE_INTERNAL_BASE_URL:-http://engine:8000}"


def test_the_engine_does_not_get_the_mcp_oauth_client_secret():
    block = _service("engine")
    assert any(line.strip() == "env_file: .env" for line in block)
    assert _environment(block)["MCP_OAUTH_CLIENT_SECRET"] == '""'


@pytest.mark.parametrize(
    "service,allowed",
    [
        ("worker", lambda name: name == "VISIBILITY_WORKER_SECRET" or name.startswith(
            ("VISIBILITY_WORKER_", "CONTENT_RUN_WORKER_", "ENGINE_INTERNAL_BASE_URL", "LOG_LEVEL"))),
        ("scheduler", lambda name: name == "SCHEDULER_SECRET"),
        ("console", lambda name: name.startswith("VITE_") and "SERVICE_ROLE" not in name),
    ],
)
def test_other_services_get_only_what_they_use(service, allowed):
    block = _service(service)
    environment = _environment(block)

    assert environment
    assert not any(line.strip().startswith("env_file") for line in block)
    assert all(allowed(name) for name in environment), sorted(environment)
