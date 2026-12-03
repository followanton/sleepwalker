"""Skip a test when what it needs is missing, or fail in strict mode.

SLEEPWALKER_E2E_STRICT=1 (set in CI) turns every such skip into a failure,
so a missing key or a stack that did not come up cannot pass unnoticed.
"""

from __future__ import annotations

from typing import NoReturn

import pytest

from e2e_support.settings import PLATFORM_KEY_ENV, E2ESettings


def skip_or_fail(settings: E2ESettings, reason: str) -> NoReturn:
    if settings.strict:
        pytest.fail(f"{reason} (SLEEPWALKER_E2E_STRICT is on, so this is a failure)", pytrace=False)
    pytest.skip(reason)


def require_keys(settings: E2ESettings, *names: str) -> None:
    missing = settings.missing_keys(*names)
    if missing:
        skip_or_fail(
            settings,
            f"needs {' and '.join(missing)} in the environment or in the file SLEEPWALKER_E2E_ENV_FILE names",
        )


def require_platforms(settings: E2ESettings) -> tuple[str, ...]:
    """The selected platforms for local runs, each with its key, or skip."""

    if not settings.platforms:
        skip_or_fail(
            settings,
            "no AI Visibility platform has a provider key; set at least one of "
            + ", ".join(PLATFORM_KEY_ENV.values()),
        )
    require_keys(settings, *(PLATFORM_KEY_ENV[platform] for platform in settings.platforms))
    return settings.platforms


def require_cheapest_platform(settings: E2ESettings) -> str:
    """The cheapest selected platform, for checks that need one probe."""

    require_platforms(settings)
    platform = settings.cheapest_platform
    assert platform is not None
    return platform
