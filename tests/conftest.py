"""Shared pytest fixtures."""

from __future__ import annotations

import ipaddress
from pathlib import Path

import pytest
import yaml

from anylink.models import AnyLinkConfig


@pytest.fixture
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    def _resolve(hostname: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
        _ = hostname
        return [ipaddress.ip_address("1.1.1.1")]

    monkeypatch.setattr("anylink.ssrf.resolve_host", _resolve)


@pytest.fixture
def config_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "anylink.yaml"
    path.write_text("version: 1\nconnectors: {}\n", encoding="utf-8")
    monkeypatch.setenv("ANYLINK_CONFIG", str(path))
    monkeypatch.chdir(tmp_path)
    return path


def write_config(path: Path, connectors: dict) -> AnyLinkConfig:
    payload = {"version": 1, "connectors": connectors}
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return AnyLinkConfig.model_validate(payload)
