"""Safely sync the AnyLink MCP server entry into AI client configs."""

from __future__ import annotations

import json
import shutil
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime
from difflib import unified_diff
from pathlib import Path
from typing import Any

import tomli_w
import yaml

from anylink.clients import ClientSpec, anylink_command, client_by_id, preferred_config_path
from anylink.errors import ConfigError


@dataclass
class SyncPlan:
    client_id: str
    path: Path
    before: str
    after: str
    changed: bool
    backup_path: Path | None = None

    @property
    def diff(self) -> str:
        return "".join(
            unified_diff(
                self.before.splitlines(keepends=True),
                self.after.splitlines(keepends=True),
                fromfile=str(self.path),
                tofile=str(self.path) + " (synced)",
            )
        )


def _timestamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def _stdio_entry(spec: ClientSpec) -> dict[str, Any]:
    command = anylink_command()
    if spec.id == "vscode":
        return {"type": "stdio", "command": command, "args": ["serve"]}
    if spec.id == "zed":
        return {"source": "custom", "command": command, "args": ["serve"], "env": {}}
    if spec.id == "continue":
        return {"name": "anylink", "command": command, "args": ["serve"]}
    return {"command": command, "args": ["serve"]}


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        stripped = "\n".join(
            line for line in text.splitlines() if not line.strip().startswith("//")
        )
        data = json.loads(stripped)
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a JSON object")
    return data


def _dump_json(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _load_toml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a TOML table")
    return data


def _dump_toml(data: dict[str, Any]) -> str:
    return tomli_w.dumps(data)


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a YAML mapping")
    return data


def _dump_yaml(data: dict[str, Any]) -> str:
    return yaml.safe_dump(data, sort_keys=False)


def _read_existing(spec: ClientSpec, path: Path) -> tuple[dict[str, Any], str]:
    if spec.format == "json" or path.suffix == ".json":
        data = _load_json(path)
        before = path.read_text(encoding="utf-8") if path.is_file() else ""
        return data, before
    if spec.format == "toml" or path.suffix == ".toml":
        data = _load_toml(path)
        before = path.read_text(encoding="utf-8") if path.is_file() else ""
        return data, before
    data = _load_yaml(path)
    before = path.read_text(encoding="utf-8") if path.is_file() else ""
    return data, before


def _apply_entry(spec: ClientSpec, data: dict[str, Any], path: Path) -> dict[str, Any]:
    updated = dict(data)
    entry = _stdio_entry(spec)
    if spec.id == "continue" or path.suffix in {".yaml", ".yml"}:
        listed = list(updated.get("mcpServers") or [])
        listed = [
            item
            for item in listed
            if not (isinstance(item, dict) and item.get("name") == "anylink")
        ]
        listed.append(entry)
        updated["mcpServers"] = listed
        return updated
    if spec.format == "toml":
        toml_servers = dict(updated.get("mcp_servers") or {})
        toml_servers["anylink"] = {"command": anylink_command(), "args": ["serve"]}
        updated["mcp_servers"] = toml_servers
        return updated
    key = spec.root_key
    # Copilot native config uses mcpServers even though VS Code mcp.json uses servers.
    if path.name == "mcp-config.json" or path.name == ".mcp.json":
        key = "mcpServers"
    json_servers = dict(updated.get(key) or {})
    json_servers["anylink"] = entry
    updated[key] = json_servers
    return updated


def _serialize(spec: ClientSpec, data: dict[str, Any], path: Path) -> str:
    if spec.format == "toml" or path.suffix == ".toml":
        return _dump_toml(data)
    if spec.format == "yaml" or path.suffix in {".yaml", ".yml"}:
        if path.suffix == ".json":
            return _dump_json(data)
        return _dump_yaml(data)
    return _dump_json(data)


def plan_sync(
    client_id: str,
    *,
    home: Path | None = None,
    cwd: Path | None = None,
    path: Path | None = None,
) -> SyncPlan:
    spec = client_by_id(client_id)
    target = path or preferred_config_path(spec, home=home, cwd=cwd)
    data, before = _read_existing(spec, target)
    updated = _apply_entry(spec, data, target)
    after = _serialize(spec, updated, target)
    return SyncPlan(
        client_id=client_id,
        path=target,
        before=before,
        after=after,
        changed=before != after,
    )


def apply_sync(plan: SyncPlan, *, dry_run: bool = False) -> SyncPlan:
    if dry_run or not plan.changed:
        return plan
    plan.path.parent.mkdir(parents=True, exist_ok=True)
    backup: Path | None = None
    if plan.path.is_file():
        backup = plan.path.with_name(plan.path.name + f".{_timestamp()}.bak")
        shutil.copy2(plan.path, backup)
    plan.path.write_text(plan.after, encoding="utf-8")
    plan.backup_path = backup
    return plan


def is_synced(client_id: str, *, home: Path | None = None, cwd: Path | None = None) -> bool:
    spec = client_by_id(client_id)
    path = preferred_config_path(spec, home=home, cwd=cwd)
    if not path.is_file():
        return False
    try:
        data, _ = _read_existing(spec, path)
    except (ConfigError, json.JSONDecodeError, tomllib.TOMLDecodeError, yaml.YAMLError):
        return False
    if spec.format == "toml":
        servers = data.get("mcp_servers") or {}
        return isinstance(servers, dict) and "anylink" in servers
    if spec.id == "continue" or path.suffix in {".yaml", ".yml"}:
        servers = data.get("mcpServers") or []
        return any(isinstance(item, dict) and item.get("name") == "anylink" for item in servers)
    key = spec.root_key
    if path.name in {"mcp-config.json", ".mcp.json"}:
        key = "mcpServers"
    servers = data.get(key) or {}
    return isinstance(servers, dict) and "anylink" in servers
