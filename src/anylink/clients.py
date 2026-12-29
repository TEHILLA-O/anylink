"""Detect installed AI clients and their MCP config paths."""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class ClientSpec:
    id: str
    name: str
    binaries: tuple[str, ...]
    format: str
    root_key: str
    paths: dict[str, tuple[str, ...]]
    project_paths: tuple[str, ...] = ()
    extra_detect_paths: dict[str, tuple[str, ...]] = field(default_factory=dict)


CLIENTS: tuple[ClientSpec, ...] = (
    ClientSpec(
        id="cursor",
        name="Cursor",
        binaries=("cursor", "cursor-agent"),
        format="json",
        root_key="mcpServers",
        paths={
            "linux": ("~/.cursor/mcp.json",),
            "darwin": ("~/.cursor/mcp.json",),
            "win32": ("~/.cursor/mcp.json",),
        },
        project_paths=(".cursor/mcp.json",),
        extra_detect_paths={
            "linux": ("~/.cursor",),
            "darwin": ("~/.cursor", "~/Library/Application Support/Cursor"),
            "win32": ("~/.cursor", "~/AppData/Roaming/Cursor"),
        },
    ),
    ClientSpec(
        id="claude-code",
        name="Claude Code",
        binaries=("claude",),
        format="json",
        root_key="mcpServers",
        paths={
            "linux": ("~/.claude.json",),
            "darwin": ("~/.claude.json",),
            "win32": ("~/.claude.json",),
        },
        project_paths=(".mcp.json",),
        extra_detect_paths={
            "linux": ("~/.claude",),
            "darwin": ("~/.claude",),
            "win32": ("~/.claude",),
        },
    ),
    ClientSpec(
        id="claude-desktop",
        name="Claude Desktop",
        binaries=(),
        format="json",
        root_key="mcpServers",
        paths={
            "linux": ("~/.config/Claude/claude_desktop_config.json",),
            "darwin": ("~/Library/Application Support/Claude/claude_desktop_config.json",),
            "win32": ("~/AppData/Roaming/Claude/claude_desktop_config.json",),
        },
        extra_detect_paths={
            "linux": ("~/.config/Claude",),
            "darwin": ("~/Library/Application Support/Claude",),
            "win32": ("~/AppData/Roaming/Claude",),
        },
    ),
    ClientSpec(
        id="codex",
        name="OpenAI Codex CLI",
        binaries=("codex",),
        format="toml",
        root_key="mcp_servers",
        paths={
            "linux": ("~/.codex/config.toml",),
            "darwin": ("~/.codex/config.toml",),
            "win32": ("~/.codex/config.toml",),
        },
        project_paths=(".codex/config.toml",),
        extra_detect_paths={
            "linux": ("~/.codex",),
            "darwin": ("~/.codex",),
            "win32": ("~/.codex",),
        },
    ),
    ClientSpec(
        id="windsurf",
        name="Windsurf",
        binaries=("windsurf",),
        format="json",
        root_key="mcpServers",
        paths={
            "linux": (
                "~/.config/devin/mcp_config.json",
                "~/.codeium/windsurf/mcp_config.json",
            ),
            "darwin": (
                "~/.config/devin/mcp_config.json",
                "~/.codeium/windsurf/mcp_config.json",
            ),
            "win32": (
                "~/AppData/Roaming/devin/mcp_config.json",
                "~/.codeium/windsurf/mcp_config.json",
            ),
        },
        extra_detect_paths={
            "linux": ("~/.config/devin", "~/.codeium/windsurf"),
            "darwin": ("~/.config/devin", "~/.codeium/windsurf"),
            "win32": ("~/AppData/Roaming/devin", "~/.codeium/windsurf"),
        },
    ),
    ClientSpec(
        id="vscode",
        name="VS Code / GitHub Copilot",
        binaries=("code", "code-insiders"),
        format="json",
        root_key="servers",
        paths={
            "linux": ("~/.config/Code/User/mcp.json", "~/.copilot/mcp-config.json"),
            "darwin": (
                "~/Library/Application Support/Code/User/mcp.json",
                "~/.copilot/mcp-config.json",
            ),
            "win32": (
                "~/AppData/Roaming/Code/User/mcp.json",
                "~/.copilot/mcp-config.json",
            ),
        },
        project_paths=(".vscode/mcp.json", ".mcp.json"),
        extra_detect_paths={
            "linux": ("~/.config/Code", "~/.copilot"),
            "darwin": ("~/Library/Application Support/Code", "~/.copilot"),
            "win32": ("~/AppData/Roaming/Code", "~/.copilot"),
        },
    ),
    ClientSpec(
        id="gemini",
        name="Gemini CLI",
        binaries=("gemini",),
        format="json",
        root_key="mcpServers",
        paths={
            "linux": ("~/.gemini/settings.json",),
            "darwin": ("~/.gemini/settings.json",),
            "win32": ("~/.gemini/settings.json",),
        },
        project_paths=(".gemini/settings.json",),
        extra_detect_paths={
            "linux": ("~/.gemini",),
            "darwin": ("~/.gemini",),
            "win32": ("~/.gemini",),
        },
    ),
    ClientSpec(
        id="zed",
        name="Zed",
        binaries=("zed", "zeditor"),
        format="json",
        root_key="context_servers",
        paths={
            "linux": ("~/.config/zed/settings.json",),
            "darwin": ("~/.config/zed/settings.json",),
            "win32": ("~/AppData/Roaming/Zed/settings.json",),
        },
        project_paths=(".zed/settings.json",),
        extra_detect_paths={
            "linux": ("~/.config/zed",),
            "darwin": ("~/.config/zed",),
            "win32": ("~/AppData/Roaming/Zed",),
        },
    ),
    ClientSpec(
        id="cline",
        name="Cline",
        binaries=("cline",),
        format="json",
        root_key="mcpServers",
        paths={
            "linux": (
                "~/.cline/data/settings/cline_mcp_settings.json",
                "~/.config/Code/User/globalStorage/"
                "saoudrizwan.claude-dev/settings/cline_mcp_settings.json",
            ),
            "darwin": (
                "~/.cline/data/settings/cline_mcp_settings.json",
                "~/Library/Application Support/Code/User/globalStorage/"
                "saoudrizwan.claude-dev/settings/cline_mcp_settings.json",
            ),
            "win32": (
                "~/.cline/data/settings/cline_mcp_settings.json",
                "~/AppData/Roaming/Code/User/globalStorage/"
                "saoudrizwan.claude-dev/settings/cline_mcp_settings.json",
            ),
        },
        extra_detect_paths={
            "linux": ("~/.cline",),
            "darwin": ("~/.cline",),
            "win32": ("~/.cline",),
        },
    ),
    ClientSpec(
        id="continue",
        name="Continue",
        binaries=("continue", "cn"),
        format="yaml",
        root_key="mcpServers",
        paths={
            "linux": ("~/.continue/config.yaml", "~/.continue/config.json"),
            "darwin": ("~/.continue/config.yaml", "~/.continue/config.json"),
            "win32": ("~/.continue/config.yaml", "~/.continue/config.json"),
        },
        extra_detect_paths={
            "linux": ("~/.continue",),
            "darwin": ("~/.continue", "~/.vscode/extensions"),
            "win32": ("~/.continue",),
        },
    ),
)


def current_os() -> str:
    if sys.platform.startswith("win"):
        return "win32"
    if sys.platform == "darwin":
        return "darwin"
    return "linux"


def expand(path: str, *, home: Path | None = None) -> Path:
    home_dir = home or Path.home()
    if path.startswith("~/"):
        return home_dir / path[2:]
    if path == "~":
        return home_dir
    return Path(path).expanduser()


def client_by_id(client_id: str) -> ClientSpec:
    for spec in CLIENTS:
        if spec.id == client_id:
            return spec
    known = ", ".join(spec.id for spec in CLIENTS)
    raise KeyError(f"unknown client '{client_id}'. Known clients: {known}")


def candidate_paths(
    spec: ClientSpec, *, home: Path | None = None, cwd: Path | None = None
) -> list[Path]:
    os_name = current_os()
    paths = [expand(item, home=home) for item in spec.paths.get(os_name, ())]
    project_root = cwd or Path.cwd()
    for item in spec.project_paths:
        paths.append(project_root / item)
    # Deduplicate while preserving order.
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in paths:
        resolved = path
        if resolved not in seen:
            seen.add(resolved)
            unique.append(resolved)
    return unique


def preferred_config_path(
    spec: ClientSpec, *, home: Path | None = None, cwd: Path | None = None
) -> Path:
    paths = candidate_paths(spec, home=home, cwd=cwd)
    for path in paths:
        if path.is_file():
            return path
    return paths[0]


def _detect_paths(spec: ClientSpec, *, home: Path | None = None) -> list[Path]:
    os_name = current_os()
    extras = spec.extra_detect_paths.get(os_name, ())
    return [expand(item, home=home) for item in extras]


def is_installed(spec: ClientSpec, *, home: Path | None = None) -> bool:
    if any(shutil.which(binary) for binary in spec.binaries):
        return True
    for path in candidate_paths(spec, home=home):
        if path.exists():
            return True
    return any(path.exists() for path in _detect_paths(spec, home=home))


def detect_clients(*, home: Path | None = None, cwd: Path | None = None) -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    for spec in CLIENTS:
        config_path = preferred_config_path(spec, home=home, cwd=cwd)
        results.append(
            {
                "id": spec.id,
                "name": spec.name,
                "installed": is_installed(spec, home=home),
                "config_path": str(config_path),
                "config_exists": config_path.is_file(),
                "format": spec.format,
                "root_key": spec.root_key,
            }
        )
    return results


def anylink_command() -> str:
    return os.environ.get("ANYLINK_COMMAND", "anylink")
