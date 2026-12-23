"""The Compose setup: who gets which secret, pinned images, and the setup script.

deploy/compose/.env holds every secret of the instance. The MCP server must not
receive the provider keys or the worker, scheduler and SMTP secrets (see the
secrets table in the security docs), and the engine must not receive the MCP
OAuth client secret. CI runs "docker compose config" on the file; these tests
check it without Docker.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ENGINE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = ENGINE_DIR.parents[1]
COMPOSE = REPO_ROOT / "deploy/compose/docker-compose.yml"
COMPOSE_EXAMPLE = REPO_ROOT / "deploy/compose/.env.example"
ENGINE_EXAMPLE = ENGINE_DIR / ".env.example"
SETUP_SCRIPT = REPO_ROOT / "scripts/setup-local-env.sh"

SECRETS_THE_MCP_SERVER_NEVER_GETS = {
    "POSTGRES_PASSWORD",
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


def _settings(path: Path, *, active_only: bool = False) -> dict[str, str]:
    """NAME=value lines of an example or .env file, also the commented-out ones."""

    pattern = r"^([A-Z][A-Z0-9_]+)=(.*)$" if active_only else r"^(?:# )?([A-Z][A-Z0-9_]+)=(.*)$"
    return dict(re.findall(pattern, path.read_text(), flags=re.MULTILINE))


def _variables_read_by_the_mcp_server() -> set[str]:
    source = (ENGINE_DIR / "mcp_server_cloud.py").read_text()
    pattern = r"(?:os\.environ\.get|env_int|_env_flag|_csv_env|require_strong_secret|optional_strong_secret)\(\s*\"([A-Z0-9_]+)\""
    names = set(re.findall(pattern, source))
    # mcp_tools.write_tools_enabled_from_env reads the first, database.py the others.
    names |= {"MCP_ENABLE_WRITE_TOOLS", "DATABASE_URL", "DATABASE_POOL_SIZE"}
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
        ("db", lambda name: name in {"POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"}),
    ],
)
def test_other_services_get_only_what_they_use(service, allowed):
    block = _service(service)
    environment = _environment(block)

    assert environment
    assert not any(line.strip().startswith("env_file") for line in block)
    assert all(allowed(name) for name in environment), sorted(environment)


def test_only_the_api_and_the_mcp_server_have_ports_and_only_on_this_machine():
    text = COMPOSE.read_text()
    assert re.findall(r'^\s+- "(\S+:\d+)"$', text, flags=re.MULTILINE) == [
        "127.0.0.1:${ENGINE_PORT:-8000}:8000", "127.0.0.1:${MCP_PORT:-8002}:8002",
    ]
    assert text.count("ports:") == 2
    assert "network_mode" not in text and "privileged: true" not in text


def test_no_service_can_gain_privileges():
    text = COMPOSE.read_text()
    services = re.findall(r"^  ([a-z]+):$", text[text.index("\nservices:"):text.index("\nvolumes:")], flags=re.MULTILINE)
    assert services == ["db", "engine", "worker", "scheduler", "mcp"]
    shared = text[text.index("x-engine-service:"):text.index("\nservices:")]
    for block in (shared, *("\n".join(_service(name)) for name in services)):
        assert '- "no-new-privileges:true"' in block or "<<: *engine-service" in block


def test_starting_the_stack_ends_in_success_or_in_an_error():
    # Before Compose 5.0.2, "up --wait" fails for a container whose health check is disabled.
    assert "disable: true" not in "\n".join(line for line in COMPOSE.read_text().splitlines() if "#" not in line)
    # With a database of your own the db service does not run, and the engine must not wait for it.
    engine = "\n".join(_service("engine"))
    assert "condition: service_healthy\n        required: false" in engine
    # A service that cannot start stays up and turns unhealthy (serve.sh).
    assert 'CMD ["sh", "serve.sh", "engine"]' in (ENGINE_DIR / "Dockerfile").read_text()
    assert '    command: ["sh", "serve.sh", "mcp"]' in _service("mcp")


@pytest.mark.parametrize(
    "service,checks,server",
    [
        ("engine", ["manage.py migrate", "manage.py migrate", "-c import engine_service"], "engine_service:app --host 0.0.0.0 --port 8000"),
        ("mcp", ["-c import mcp_server_cloud", "-c import mcp_server_cloud"], "mcp_server_cloud:app --host 0.0.0.0 --port 8002"),
    ],
)
def test_a_service_that_cannot_start_says_so_and_tries_again(tmp_path, service, checks, server):
    calls = tmp_path / "calls"
    for name, script in {
        # Fails at the first call and works from the second on.
        "python": f'echo "$*" >> "{calls}"; [ "$(wc -l < "{calls}")" -gt 1 ]',
        "sleep": "exit 0",
        "uvicorn": 'echo "serving $*"',
    }.items():
        (tmp_path / name).write_text(f"#!/bin/sh\n{script}\n")
        (tmp_path / name).chmod(0o755)

    done = subprocess.run(
        ["sh", str(ENGINE_DIR / "serve.sh"), service],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin"}, capture_output=True, text=True, timeout=30,
    )

    assert calls.read_text().splitlines() == checks
    assert done.stderr == "Sleepwalker cannot start yet. The reason is above. Next try in 10 seconds.\n"
    assert (done.returncode, done.stdout) == (0, f"serving {server}\n")


def test_images_are_pinned_and_ours_has_the_current_version():
    version = re.search(r'^version = "(.+)"$', (ENGINE_DIR / "pyproject.toml").read_text(), flags=re.MULTILINE)[1]
    images = re.findall(r"^\s+image: (\S+)$", COMPOSE.read_text(), flags=re.MULTILINE)
    base_images = re.findall(r"^FROM (\S+)", (ENGINE_DIR / "Dockerfile").read_text(), flags=re.MULTILINE)

    ours = [image for image in images if image.startswith("ghcr.io/followanton/")]
    assert ours == [f"ghcr.io/followanton/sleepwalker-engine:{version}"]
    others = [image for image in images if image not in ours] + base_images
    assert len(others) == 4
    assert all(re.fullmatch(r"[a-z0-9./-]+:[\w.-]+@sha256:[0-9a-f]{64}", image) for image in others), others


@pytest.mark.parametrize("example", [COMPOSE_EXAMPLE, ENGINE_EXAMPLE], ids=["compose", "engine"])
def test_every_setting_in_the_examples_exists(example):
    code = "\n".join(
        path.read_text() for path in [*ENGINE_DIR.glob("*.py"), *(ENGINE_DIR / "sleepwalker").rglob("*.py")]
    )
    known = set(re.findall(r'"([A-Z][A-Z0-9_]+)"', code)) | set(re.findall(r"\$\{([A-Z0-9_]+)", COMPOSE.read_text()))
    assert set(_settings(example)) - known - {"COMPOSE_PROFILES"} == set()


# The setup script ----------------------------------------------------------------


@pytest.fixture
def checkout(tmp_path):
    """A copy of the files the script uses, and a function that runs it."""

    if not shutil.which("bash") or not shutil.which("openssl"):
        pytest.skip("needs bash and openssl")
    for file in (SETUP_SCRIPT, COMPOSE_EXAMPLE):
        target = tmp_path / file.relative_to(REPO_ROOT)
        target.parent.mkdir(parents=True)
        shutil.copy(file, target)

    def run(*arguments):
        return subprocess.run(
            ["bash", str(tmp_path / "scripts/setup-local-env.sh"), *arguments],
            capture_output=True, text=True, timeout=30,
        )

    run.env_file = tmp_path / "deploy/compose/.env"
    return run


def test_the_setup_script_fills_in_new_secrets_and_prints_none(checkout):
    done = checkout()
    settings = _settings(checkout.env_file, active_only=True)

    assert done.returncode == 0, done.stderr
    assert checkout.env_file.stat().st_mode & 0o777 == 0o600
    assert set(settings) == set(_settings(COMPOSE_EXAMPLE, active_only=True))
    password = settings["POSTGRES_PASSWORD"]
    assert settings["DATABASE_URL"] == f"postgresql://sleepwalker:{password}@db:5432/sleepwalker"
    secrets = [password, *(settings[name] for name in (
        "ENGINE_INTERNAL_MCP_SECRET", "VISIBILITY_WORKER_SECRET", "SCHEDULER_SECRET"))]
    assert len(set(secrets)) == 4 and all(re.fullmatch(r"[0-9a-f]{64}", secret) for secret in secrets)
    assert not any(secret in done.stdout + done.stderr for secret in secrets)
    assert settings["OPENAI_API_KEY"] == "" and settings["COMPOSE_PROFILES"] == "db"


def test_the_setup_script_warns_about_variables_that_win_over_the_file(checkout, monkeypatch):
    for name in ("ENGINE_INTERNAL_MCP_SECRET", "VISIBILITY_WORKER_SECRET", "SCHEDULER_SECRET"):
        monkeypatch.delenv(name)
    assert "Warning" not in checkout().stderr

    monkeypatch.setenv("DATABASE_URL", "postgresql://user:hidden-password@another.example/db")
    warned = checkout("--force")

    assert warned.returncode == 0
    assert "unset DATABASE_URL" in warned.stderr and "unset POSTGRES_PASSWORD" not in warned.stderr
    assert "hidden-password" not in warned.stdout + warned.stderr


def test_the_setup_script_keeps_an_existing_file_and_its_database_password(checkout):
    checkout()
    before = _settings(checkout.env_file, active_only=True)

    assert checkout().returncode == 1
    assert _settings(checkout.env_file, active_only=True) == before

    # The database was created with this password, so a new one would lock it.
    assert checkout("--force").returncode == 0
    after = _settings(checkout.env_file, active_only=True)
    assert after["DATABASE_URL"] == before["DATABASE_URL"] and after["POSTGRES_PASSWORD"] == before["POSTGRES_PASSWORD"]
    assert after["SCHEDULER_SECRET"] != before["SCHEDULER_SECRET"]

    checkout.env_file.write_text("POSTGRES_PASSWORD=chosen by hand\n")
    refused = checkout("--force")
    assert refused.returncode == 1 and "chosen by hand" not in refused.stdout + refused.stderr
    assert checkout.env_file.read_text() == "POSTGRES_PASSWORD=chosen by hand\n"
    assert [path.name for path in checkout.env_file.parent.iterdir() if path.name.startswith(".env.")] == [".env.example"]
