"""AI client detection paths."""

from __future__ import annotations

from pathlib import Path

from anylink.clients import CLIENTS, candidate_paths, detect_clients, preferred_config_path


def test_all_required_clients_present() -> None:
    ids = {spec.id for spec in CLIENTS}
    assert ids >= {
        "cursor",
        "claude-code",
        "claude-desktop",
        "codex",
        "windsurf",
        "vscode",
        "gemini",
        "zed",
        "cline",
        "continue",
    }


def test_detect_clients_reports_paths(tmp_path: Path) -> None:
    results = detect_clients(home=tmp_path, cwd=tmp_path)
    assert len(results) == len(CLIENTS)
    cursor = next(item for item in results if item["id"] == "cursor")
    assert str(cursor["config_path"]).endswith("mcp.json")


def test_preferred_path_uses_existing_file(tmp_path: Path) -> None:
    spec = next(item for item in CLIENTS if item.id == "cursor")
    target = tmp_path / ".cursor" / "mcp.json"
    target.parent.mkdir()
    target.write_text("{}", encoding="utf-8")
    assert preferred_config_path(spec, home=tmp_path, cwd=tmp_path) == target
    assert target in candidate_paths(spec, home=tmp_path, cwd=tmp_path)
