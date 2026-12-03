"""Fixtures for the local mode tests."""

from __future__ import annotations

import itertools
from collections.abc import Mapping
from pathlib import Path

import pytest

from e2e_support.local_mcp import start_local_server
from e2e_support.settings import E2ESettings


@pytest.fixture
def local_server(tmp_path: Path, e2e_settings: E2ESettings, uv_path: str):
    """Start local mode servers: "async with local_server() as server: ...".

    Each server gets a fresh data folder under the test's temporary folder
    unless data_dir is given. keys defaults to every provider key the suite
    has; pass a smaller mapping to start the server with fewer keys.
    """

    counter = itertools.count(1)

    def start(
        *,
        data_dir: Path | None = None,
        keys: Mapping[str, str] | None = None,
        extra_env: Mapping[str, str] | None = None,
        label: str | None = None,
    ):
        index = next(counter)
        return start_local_server(
            uv=uv_path,
            workdir=tmp_path / "work",
            data_dir=data_dir if data_dir is not None else tmp_path / f"data-{index}",
            keys=e2e_settings.keys if keys is None else keys,
            log_level=e2e_settings.server_log_level,
            extra_env=extra_env,
            label=label or f"server-{index}",
        )

    return start
