"""Load, resolve, and persist AnyLink configuration."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError as PydanticValidationError

from anylink.errors import ConfigError
from anylink.models import AnyLinkConfig, Connector
from anylink.secrets import assert_no_hardcoded_secrets, redact_obj

DEFAULT_TEMPLATE = """\
# AnyLink registry. Secrets must use ${ENV_VAR} references — never paste tokens here.
version: 1
connectors: {}
"""


def user_config_dir() -> Path:
    override = os.environ.get("ANYLINK_HOME")
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg).expanduser() / "anylink"
    return Path.home() / ".config" / "anylink"


def user_config_path() -> Path:
    return user_config_dir() / "config.yaml"


def project_config_path(start: Path | None = None) -> Path | None:
    current = (start or Path.cwd()).resolve()
    for directory in [current, *current.parents]:
        candidate = directory / "anylink.yaml"
        if candidate.is_file():
            return candidate
        if directory.parent == directory:
            break
    return None


def resolve_config_path(explicit: Path | None = None) -> Path:
    if explicit is not None:
        return explicit.expanduser().resolve()
    env_path = os.environ.get("ANYLINK_CONFIG")
    if env_path:
        return Path(env_path).expanduser().resolve()
    project = project_config_path()
    if project is not None:
        return project
    return user_config_path()


def load_raw(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ConfigError(f"config file not found: {path}")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"unable to read config {path}: {exc}") from exc
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"config root must be a mapping: {path}")
    return data


def parse_config(data: dict[str, Any]) -> AnyLinkConfig:
    try:
        return AnyLinkConfig.model_validate(data)
    except PydanticValidationError as exc:
        raise ConfigError(f"invalid config: {exc}") from exc


def load_config(path: Path | None = None) -> tuple[AnyLinkConfig, Path]:
    resolved = resolve_config_path(path)
    raw = load_raw(resolved)
    return parse_config(raw), resolved


def dump_config(config: AnyLinkConfig) -> str:
    payload = config.model_dump(mode="json", exclude_none=True)
    return yaml.safe_dump(payload, sort_keys=False, default_flow_style=False)


def save_config(config: AnyLinkConfig, path: Path) -> None:
    payload = config.model_dump(mode="json", exclude_none=True)
    assert_no_hardcoded_secrets(payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_config(config), encoding="utf-8")


def init_config(path: Path, *, force: bool = False) -> Path:
    if path.exists() and not force:
        raise ConfigError(f"config already exists: {path} (pass --force to overwrite)")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(DEFAULT_TEMPLATE, encoding="utf-8")
    return path


def upsert_connector(config: AnyLinkConfig, name: str, connector: Connector) -> AnyLinkConfig:
    connectors = dict(config.connectors)
    connectors[name] = connector
    return config.model_copy(update={"connectors": connectors})


def remove_connector(config: AnyLinkConfig, name: str) -> AnyLinkConfig:
    if name not in config.connectors:
        raise ConfigError(f"unknown connector: {name}")
    connectors = dict(config.connectors)
    del connectors[name]
    return config.model_copy(update={"connectors": connectors})


def redacted_config_dict(config: AnyLinkConfig) -> Any:
    return redact_obj(config.model_dump(mode="json"))
