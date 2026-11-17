"""The public tool catalog (mcp/tools.json) must match the MCP server.

scripts/generate-mcp-tools.mjs writes the catalog by hand-maintained list, so
this test keeps the two copies from drifting apart.
"""

import asyncio
import importlib
import json
from pathlib import Path

import pytest

CATALOG_PATH = Path(__file__).resolve().parents[3] / "mcp" / "tools.json"


def _registered_tools(monkeypatch):
    import mcp_server_cloud

    # The catalog describes the default configuration (action tools on).
    for name in ("MCP_ENABLE_WRITE_TOOLS",):
        monkeypatch.delenv(name, raising=False)
    module = importlib.reload(mcp_server_cloud)
    return {tool.name: tool for tool in asyncio.run(module.mcp_app.list_tools())}


def test_tool_catalog_matches_registered_tools(monkeypatch):
    if not CATALOG_PATH.exists():
        pytest.skip("mcp/tools.json is not part of this checkout")

    catalog = {tool["name"]: tool for tool in json.loads(CATALOG_PATH.read_text())["tools"]}
    registered = _registered_tools(monkeypatch)

    assert set(catalog) == set(registered), {
        "only_in_catalog": sorted(set(catalog) - set(registered)),
        "only_in_server": sorted(set(registered) - set(catalog)),
    }
    for name, entry in catalog.items():
        tool = registered[name]
        assert entry["title"] == tool.title, name
        assert entry["read_only"] is bool(tool.annotations.readOnlyHint), name
