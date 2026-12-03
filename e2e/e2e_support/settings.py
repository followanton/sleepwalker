"""Settings for the end-to-end suite, read from the environment.

Provider keys come from the process environment and, optionally, from the
.env file named by SLEEPWALKER_E2E_ENV_FILE. Only the four provider key names
are read from that file; every other line is skipped without being parsed, so
model overrides and other settings in it never reach the tests or the servers
they start.

Nothing here prints or logs a value. Every secret it reads is registered with
redaction.register() before it is returned.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from e2e_support import redaction

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_DIR = REPO_ROOT / "apps" / "engine"
CLI_ENTRY = REPO_ROOT / "packages" / "cli" / "bin" / "sleepwalker.js"

# The provider key each AI Visibility platform needs, as the engine and local mode name them.
PLATFORM_KEY_ENV: dict[str, str] = {
    "openai": "OPENAI_API_KEY",
    "perplexity": "PERPLEXITY_API_KEY",
    "grok": "XAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
}
PROVIDER_KEY_NAMES: tuple[str, ...] = tuple(PLATFORM_KEY_ENV.values())

# Cheapest first, by the default model's credits per probe in the catalog
# (Perplexity 1, ChatGPT 1, Gemini 3, Grok 6). Single-probe checks use the
# first selected platform in this order.
PLATFORM_COST_ORDER: tuple[str, ...] = ("perplexity", "openai", "gemini", "grok")

_PLATFORM_ALIASES = {
    "perplexity": "perplexity",
    "openai": "openai",
    "chatgpt": "openai",
    "grok": "grok",
    "xai": "grok",
    "gemini": "gemini",
}

# Defaults for the page and brand the tests use. Page tools fetch PAGE_URL;
# AI Visibility runs only use it to classify citations. The prompt asks for a
# short answer that almost always names the brand.
DEFAULT_PAGE_URL = "https://www.python.org/"
DEFAULT_BRAND = "Python"
DEFAULT_COMPETITOR = "JavaScript"
DEFAULT_PROMPT = (
    "Which programming language is most often recommended to complete beginners? "
    "Answer in two short sentences."
)

ENV_FILE_VARIABLE = "SLEEPWALKER_E2E_ENV_FILE"
STACK_ENV_FILE_VARIABLE = "SLEEPWALKER_E2E_STACK_ENV_FILE"

_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class SettingsError(ValueError):
    """A setting is invalid. The message never contains a secret value."""


def read_env_file(path: str | os.PathLike[str], names: Iterable[str]) -> dict[str, str]:
    """Read only the given variable names from a .env file.

    Lines for other names are skipped before their value is looked at. Supports
    NAME=value, export NAME=value, single or double quotes, and a trailing
    " # comment" after an unquoted value. Values are never logged.
    """

    wanted = set(names)
    file_path = Path(path).expanduser()
    if not file_path.is_file():
        raise SettingsError(f"{file_path} does not exist or is not a file")
    found: dict[str, str] = {}
    with file_path.open(encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export ") :].lstrip()
            name, separator, rest = line.partition("=")
            name = name.strip()
            if not separator or not _NAME_RE.match(name) or name not in wanted:
                continue
            found[name] = _env_file_value(rest)
    return found


def _env_file_value(rest: str) -> str:
    value = rest.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    if value[:1] in {"'", '"'}:
        # An opening quote without a closing one: take everything after it.
        return value[1:]
    comment = value.find(" #")
    if comment >= 0:
        value = value[:comment]
    return value.strip()


def load_provider_keys(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Provider keys by environment variable name.

    The process environment wins over SLEEPWALKER_E2E_ENV_FILE. Empty values
    count as missing.
    """

    env = os.environ if environ is None else environ
    keys: dict[str, str] = {}
    env_file = (env.get(ENV_FILE_VARIABLE) or "").strip()
    if env_file:
        try:
            from_file = read_env_file(env_file, PROVIDER_KEY_NAMES)
        except OSError as exc:
            raise SettingsError(f"{ENV_FILE_VARIABLE} could not be read: {type(exc).__name__}") from None
        keys.update({name: value for name, value in from_file.items() if value})
    for name in PROVIDER_KEY_NAMES:
        value = (env.get(name) or "").strip()
        if value:
            keys[name] = value
    redaction.register_all(keys.values())
    return keys


def configured_platforms(keys: Mapping[str, str]) -> list[str]:
    """Platforms whose key is present, cheapest first."""

    return [platform for platform in PLATFORM_COST_ORDER if keys.get(PLATFORM_KEY_ENV[platform])]


def parse_platforms(value: str) -> list[str]:
    """Parse SLEEPWALKER_E2E_PLATFORMS: comma-separated platform names."""

    platforms: list[str] = []
    for item in value.split(","):
        name = item.strip().lower()
        if not name:
            continue
        canonical = _PLATFORM_ALIASES.get(name)
        if canonical is None:
            raise SettingsError(
                f"SLEEPWALKER_E2E_PLATFORMS has an unknown platform {name!r}. "
                "Use perplexity, openai, grok or gemini."
            )
        if canonical not in platforms:
            platforms.append(canonical)
    return platforms


def _positive_number(environ: Mapping[str, str], name: str, default: float) -> float:
    raw = (environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise SettingsError(f"{name} must be a number of seconds") from None
    if value <= 0:
        raise SettingsError(f"{name} must be greater than 0")
    return value


def _flag(environ: Mapping[str, str], name: str) -> bool:
    return (environ.get(name) or "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class E2ESettings:
    keys: Mapping[str, str]
    # Platforms the runs use: SLEEPWALKER_E2E_PLATFORMS, or every platform with a key.
    platforms: tuple[str, ...]
    # True when SLEEPWALKER_E2E_PLATFORMS was set; the stack tests then keep to it.
    platforms_explicit: bool
    page_url: str
    brand: str
    competitor: str
    prompt: str
    run_timeout: float
    strict: bool
    server_log_level: str

    @property
    def cheapest_platform(self) -> str | None:
        for platform in PLATFORM_COST_ORDER:
            if platform in self.platforms:
                return platform
        return None

    def has_keys(self, *names: str) -> bool:
        return all(self.keys.get(name) for name in names)

    def missing_keys(self, *names: str) -> list[str]:
        return [name for name in names if not self.keys.get(name)]


def load_settings(environ: Mapping[str, str] | None = None) -> E2ESettings:
    env = os.environ if environ is None else environ
    keys = load_provider_keys(env)
    available = configured_platforms(keys)
    raw_platforms = (env.get("SLEEPWALKER_E2E_PLATFORMS") or "").strip()
    if raw_platforms:
        platforms = parse_platforms(raw_platforms)
        if not platforms:
            raise SettingsError("SLEEPWALKER_E2E_PLATFORMS names no platform")
    else:
        platforms = available
    page_url = (env.get("SLEEPWALKER_E2E_PAGE_URL") or DEFAULT_PAGE_URL).strip()
    if urlsplit(page_url).scheme not in {"http", "https"}:
        raise SettingsError("SLEEPWALKER_E2E_PAGE_URL must be an http:// or https:// URL")
    log_level = (env.get("SLEEPWALKER_E2E_SERVER_LOG_LEVEL") or "INFO").strip().upper()
    if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
        raise SettingsError("SLEEPWALKER_E2E_SERVER_LOG_LEVEL must be DEBUG, INFO, WARNING or ERROR")
    return E2ESettings(
        keys=keys,
        platforms=tuple(platforms),
        platforms_explicit=bool(raw_platforms),
        page_url=page_url,
        brand=(env.get("SLEEPWALKER_E2E_BRAND") or DEFAULT_BRAND).strip(),
        competitor=(env.get("SLEEPWALKER_E2E_COMPETITOR") or DEFAULT_COMPETITOR).strip(),
        prompt=(env.get("SLEEPWALKER_E2E_PROMPT") or DEFAULT_PROMPT).strip(),
        run_timeout=_positive_number(env, "SLEEPWALKER_E2E_RUN_TIMEOUT", 600.0),
        strict=_flag(env, "SLEEPWALKER_E2E_STRICT"),
        server_log_level=log_level,
    )


# Full app ---------------------------------------------------------------------

# Names read from SLEEPWALKER_E2E_STACK_ENV_FILE (deploy/compose/.env). The
# browser-facing VITE_* addresses are used because the tests run on the host,
# where the container addresses (host.docker.internal, engine:8000) do not resolve.
_STACK_FILE_NAMES = (
    "VITE_SUPABASE_URL",
    "VITE_SUPABASE_ANON_KEY",
    "VITE_ENGINE_API_URL",
    "VITE_MCP_SERVER_URL",
    "MCP_PUBLIC_BASE_URL",
    "SUPABASE_ANON_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SCHEDULER_SECRET",
)


@dataclass(frozen=True)
class StackSettings:
    engine_url: str
    mcp_url: str
    console_url: str
    supabase_url: str
    anon_key: str
    service_role_key: str
    scheduler_secret: str
    # What the console's config.js should contain, when known.
    expected_console: Mapping[str, str] = field(default_factory=dict)

    def missing(self) -> list[str]:
        names = {
            "SLEEPWALKER_E2E_SUPABASE_ANON_KEY": self.anon_key,
            "SLEEPWALKER_E2E_SUPABASE_SERVICE_ROLE_KEY": self.service_role_key,
            "SLEEPWALKER_E2E_SCHEDULER_SECRET": self.scheduler_secret,
        }
        return [name for name, value in names.items() if not value]


def _url(value: str) -> str:
    return value.strip().rstrip("/")


def load_stack_settings(environ: Mapping[str, str] | None = None) -> StackSettings:
    env = os.environ if environ is None else environ
    from_file: dict[str, str] = {}
    stack_file = (env.get(STACK_ENV_FILE_VARIABLE) or "").strip()
    if stack_file:
        try:
            from_file = read_env_file(stack_file, _STACK_FILE_NAMES)
        except OSError as exc:
            raise SettingsError(f"{STACK_ENV_FILE_VARIABLE} could not be read: {type(exc).__name__}") from None

    def pick(env_name: str, *file_names: str, default: str = "") -> str:
        value = (env.get(env_name) or "").strip()
        if value:
            return value
        for name in file_names:
            if from_file.get(name, "").strip():
                return from_file[name].strip()
        return default

    mcp_base = from_file.get("MCP_PUBLIC_BASE_URL", "").strip()
    settings = StackSettings(
        engine_url=_url(pick("SLEEPWALKER_E2E_ENGINE_URL", "VITE_ENGINE_API_URL", default="http://localhost:8000")),
        mcp_url=_url(
            (env.get("SLEEPWALKER_E2E_MCP_URL") or "").strip()
            or (f"{_url(mcp_base)}/mcp" if mcp_base else "http://localhost:8002/mcp")
        ),
        console_url=_url(pick("SLEEPWALKER_E2E_CONSOLE_URL", default="http://localhost:3000")),
        supabase_url=_url(pick("SLEEPWALKER_E2E_SUPABASE_URL", "VITE_SUPABASE_URL", default="http://127.0.0.1:54321")),
        anon_key=pick("SLEEPWALKER_E2E_SUPABASE_ANON_KEY", "SUPABASE_ANON_KEY", "VITE_SUPABASE_ANON_KEY"),
        service_role_key=pick("SLEEPWALKER_E2E_SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_SERVICE_ROLE_KEY"),
        scheduler_secret=pick("SLEEPWALKER_E2E_SCHEDULER_SECRET", "SCHEDULER_SECRET"),
        expected_console={
            name: from_file[name].strip()
            for name in ("VITE_SUPABASE_URL", "VITE_SUPABASE_ANON_KEY", "VITE_ENGINE_API_URL", "VITE_MCP_SERVER_URL")
            if from_file.get(name, "").strip()
        },
    )
    redaction.register_all([settings.anon_key, settings.service_role_key, settings.scheduler_secret])
    redaction.register_all(from_file.get(name) for name in ("SUPABASE_ANON_KEY", "VITE_SUPABASE_ANON_KEY"))
    return settings
