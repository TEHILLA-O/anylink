"""MCP JSON-RPC initialize / tools/list / tools/call handling."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from anylink.mcp_server import McpBridge
from anylink.models import AnyLinkConfig
from tests.conftest import write_config


def _sqlite_config(tmp_path: Path) -> AnyLinkConfig:
    db = tmp_path / "app.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, label TEXT)")
    conn.execute("INSERT INTO items(label) VALUES ('alpha')")
    conn.commit()
    conn.close()
    return write_config(
        tmp_path / "anylink.yaml",
        {"db": {"type": "sqlite", "path": str(db), "policy": "read-only"}},
    )


def test_initialize_tools_list_and_call(tmp_path: Path) -> None:
    bridge = McpBridge(_sqlite_config(tmp_path))
    init = bridge.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "0"},
            },
        }
    )
    assert init is not None
    assert init["result"]["serverInfo"]["name"] == "anylink"
    assert bridge.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    listed = bridge.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    assert listed is not None
    names = {tool["name"] for tool in listed["result"]["tools"]}
    assert "db.query" in names
    assert "db.schema" in names

    called = bridge.handle(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "db.query", "arguments": {"sql": "SELECT label FROM items"}},
        }
    )
    assert called is not None
    assert called["result"]["isError"] is False
    assert "alpha" in called["result"]["content"][0]["text"]
    bridge.close()


def test_unknown_method(tmp_path: Path) -> None:
    bridge = McpBridge(_sqlite_config(tmp_path))
    response = bridge.handle({"jsonrpc": "2.0", "id": 9, "method": "nope"})
    assert response is not None
    assert response["error"]["code"] == -32601
    bridge.close()


def test_stdio_serve_roundtrip(tmp_path: Path) -> None:
    config = _sqlite_config(tmp_path)
    config_path = tmp_path / "anylink.yaml"
    env = os.environ.copy()
    src = str(Path(__file__).resolve().parents[1] / "src")
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.Popen(
        [sys.executable, "-m", "anylink", "serve", "--config", str(config_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    assert proc.stdin is not None and proc.stdout is not None
    try:

        def rpc(payload: dict) -> dict:
            proc.stdin.write(json.dumps(payload) + "\n")
            proc.stdin.flush()
            line = proc.stdout.readline()
            return json.loads(line)

        init = rpc(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "t", "version": "0"},
                },
            }
        )
        assert init["result"]["serverInfo"]["name"] == "anylink"
        proc.stdin.write(
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
        )
        proc.stdin.flush()
        listed = rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert any(tool["name"] == "db.schema" for tool in listed["result"]["tools"])
    finally:
        proc.kill()
        proc.wait(timeout=5)
    _ = config
