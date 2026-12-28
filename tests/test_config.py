"""Config loading and connector registry tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from anylink.config import init_config, load_config, parse_config, save_config, upsert_connector
from anylink.errors import ConfigError, SecretError
from anylink.models import SqliteConnector


def test_init_and_load(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    init_config(path)
    config, resolved = load_config(path)
    assert resolved == path
    assert config.version == 1
    assert config.connectors == {}


def test_init_refuses_overwrite(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    init_config(path)
    with pytest.raises(ConfigError):
        init_config(path)


def test_invalid_yaml(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text(":\n  -", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_invalid_connector_name() -> None:
    with pytest.raises(ConfigError):
        parse_config({"version": 1, "connectors": {"1bad": {"type": "sqlite", "path": "x.db"}}})


def test_save_rejects_hardcoded_secret(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    config = parse_config(
        {
            "version": 1,
            "connectors": {
                "gh": {
                    "type": "http",
                    "headers": {"Authorization": "Bearer ghp_abcdefghijklmnopqrstuvwxyz1234"},
                    "endpoints": [
                        {"name": "me", "method": "GET", "url": "https://api.github.com/user"}
                    ],
                }
            },
        }
    )
    with pytest.raises(SecretError):
        save_config(config, path)


def test_upsert_sqlite(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    init_config(path)
    config, _ = load_config(path)
    config = upsert_connector(config, "appdb", SqliteConnector(path=str(tmp_path / "app.db")))
    save_config(config, path)
    loaded, _ = load_config(path)
    assert "appdb" in loaded.connectors
    assert loaded.connectors["appdb"].type == "sqlite"
