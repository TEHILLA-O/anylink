"""Multi-client config sync with dry-run and backups."""

from __future__ import annotations

import json
from pathlib import Path

from anylink.sync import apply_sync, is_synced, plan_sync


def test_cursor_dry_run_does_not_write(tmp_path: Path, monkeypatch) -> None:
    home = tmp_path / "home"
    cursor_dir = home / ".cursor"
    cursor_dir.mkdir(parents=True)
    config = cursor_dir / "mcp.json"
    config.write_text(json.dumps({"mcpServers": {"other": {"command": "other"}}}), encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: home)
    plan = plan_sync("cursor", home=home, cwd=tmp_path)
    assert plan.changed
    assert "anylink" in plan.after
    apply_sync(plan, dry_run=True)
    saved = json.loads(config.read_text(encoding="utf-8"))
    assert "anylink" not in saved["mcpServers"]
    assert not list(cursor_dir.glob("*.bak"))


def test_cursor_sync_writes_backup(tmp_path: Path) -> None:
    home = tmp_path / "home"
    cursor_dir = home / ".cursor"
    cursor_dir.mkdir(parents=True)
    config = cursor_dir / "mcp.json"
    original = {"mcpServers": {"other": {"command": "other"}}}
    config.write_text(json.dumps(original), encoding="utf-8")
    plan = plan_sync("cursor", home=home, cwd=tmp_path)
    apply_sync(plan, dry_run=False)
    saved = json.loads(config.read_text(encoding="utf-8"))
    assert saved["mcpServers"]["anylink"]["args"] == ["serve"]
    assert saved["mcpServers"]["other"]["command"] == "other"
    backups = list(cursor_dir.glob("mcp.json.*.bak"))
    assert len(backups) == 1
    assert json.loads(backups[0].read_text(encoding="utf-8")) == original
    assert is_synced("cursor", home=home, cwd=tmp_path)


def test_codex_toml_sync(tmp_path: Path) -> None:
    home = tmp_path / "home"
    codex = home / ".codex"
    codex.mkdir(parents=True)
    path = codex / "config.toml"
    path.write_text('model = "gpt-5"\n', encoding="utf-8")
    plan = plan_sync("codex", home=home, cwd=tmp_path)
    apply_sync(plan, dry_run=False)
    text = path.read_text(encoding="utf-8")
    assert "mcp_servers" in text
    assert "anylink" in text
    assert is_synced("codex", home=home, cwd=tmp_path)


def test_vscode_uses_servers_key(tmp_path: Path) -> None:
    home = tmp_path / "home"
    path = home / ".config" / "Code" / "User" / "mcp.json"
    path.parent.mkdir(parents=True)
    plan = plan_sync("vscode", home=home, cwd=tmp_path, path=path)
    apply_sync(plan, dry_run=False)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["servers"]["anylink"]["type"] == "stdio"
