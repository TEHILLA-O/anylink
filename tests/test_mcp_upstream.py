"""Upstream stdio MCP aggregation."""

from __future__ import annotations

import sys
from pathlib import Path

from anylink.catalog import Catalog
from tests.conftest import write_config

ECHO = Path(__file__).parent / "fixtures" / "echo_mcp.py"


def test_upstream_mcp_tools_are_namespaced(tmp_path: Path) -> None:
    config = write_config(
        tmp_path / "anylink.yaml",
        {
            "echo": {
                "type": "mcp",
                "transport": "stdio",
                "command": sys.executable,
                "args": [str(ECHO)],
                "policy": "full",
            }
        },
    )
    catalog = Catalog(config)
    try:
        names = [tool.name for tool in catalog.list_tools()]
        assert "echo.echo" in names
        result = catalog.call("echo.echo", {"message": "ping"}, confirmed=True)
        assert result["content"][0]["text"] == "ping"
    finally:
        catalog.close()
