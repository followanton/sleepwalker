"""Shared setup for the end-to-end suite.

- Reads the settings and provider keys once (see e2e_support/settings.py).
- Registers every secret with the redaction layer and masks every test report,
  so no key, token or password reaches the terminal or a CI log.
- Skips tests whose prerequisites are missing, with the reason. With
  SLEEPWALKER_E2E_STRICT=1 (used in CI) they fail instead, so a missing key or
  a stack that did not start can never pass as a skip.
- Refuses to run the suite under any configuration other than e2e/pytest.ini,
  so a plain "pytest" from another folder never starts paid provider calls.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from e2e_support import redaction
from e2e_support.prereq import skip_or_fail
from e2e_support.settings import (
    PLATFORM_KEY_ENV,
    E2ESettings,
    SettingsError,
    load_settings,
)

E2E_DIR = Path(__file__).resolve().parent
_SETTINGS_KEY = pytest.StashKey[E2ESettings]()


def pytest_configure(config: pytest.Config) -> None:
    try:
        config.stash[_SETTINGS_KEY] = load_settings()
    except SettingsError as exc:
        raise pytest.UsageError(f"End-to-end settings: {exc}") from None


def pytest_report_header(config: pytest.Config) -> list[str]:
    settings = config.stash.get(_SETTINGS_KEY, None)
    if settings is None:
        return []
    present = [name for name in PLATFORM_KEY_ENV.values() if settings.keys.get(name)]
    return [
        "e2e provider keys present: " + (", ".join(present) or "none"),
        "e2e platforms for runs: " + (", ".join(settings.platforms) or "none"),
        f"e2e strict mode: {'on' if settings.strict else 'off'}",
    ]


def _uses_suite_config(config: pytest.Config) -> bool:
    inipath = config.inipath
    return inipath is not None and inipath.resolve() == E2E_DIR / "pytest.ini"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if _uses_suite_config(config):
        return
    skip = pytest.mark.skip(
        reason="the end-to-end suite only runs with e2e/pytest.ini: run "
        "'uv run --project apps/engine --frozen pytest e2e' from the repository root"
    )
    for item in items:
        if E2E_DIR in Path(str(item.path)).resolve().parents:
            item.add_marker(skip)


# Masking ----------------------------------------------------------------------


def _scrub(report: pytest.TestReport | pytest.CollectReport) -> None:
    longrepr = report.longrepr
    if isinstance(longrepr, tuple) and len(longrepr) == 3:
        path, lineno, message = longrepr
        report.longrepr = (path, lineno, redaction.mask(message))
    elif longrepr is not None:
        text = str(longrepr)
        masked = redaction.mask(text)
        if masked != text:
            report.longrepr = masked
    report.sections = [(title, redaction.mask(content)) for title, content in report.sections]


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]):
    outcome = yield
    _scrub(outcome.get_result())


@pytest.hookimpl(hookwrapper=True)
def pytest_make_collect_report(collector: pytest.Collector):
    outcome = yield
    _scrub(outcome.get_result())


# Fixtures ---------------------------------------------------------------------


@pytest.fixture(scope="session")
def e2e_settings(pytestconfig: pytest.Config) -> E2ESettings:
    return pytestconfig.stash[_SETTINGS_KEY]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def uv_path(e2e_settings: E2ESettings) -> str:
    path = shutil.which("uv")
    if not path:
        skip_or_fail(e2e_settings, "uv is not on PATH; local mode is started with 'uv --directory apps/engine run sleepwalker_mcp.py'")
    return path
