"""Configuration, connector, security, and client-sync diagnostics."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from anylink.catalog import Catalog
from anylink.clients import detect_clients
from anylink.config import load_config, load_raw
from anylink.errors import AnyLinkError, ConfigError
from anylink.secrets import find_hardcoded_secrets, missing_env_refs, redact_obj
from anylink.sync import is_synced


def run_doctor(config_path: Path | None = None) -> dict[str, Any]:
    report: dict[str, Any] = {
        "ok": True,
        "config_path": None,
        "checks": [],
    }

    def add(name: str, ok: bool, detail: str, **extra: Any) -> None:
        report["checks"].append({"name": name, "ok": ok, "detail": detail, **extra})
        if not ok:
            report["ok"] = False

    try:
        config, resolved = load_config(config_path)
        report["config_path"] = str(resolved)
        add("config", True, f"loaded {resolved}")
    except ConfigError as exc:
        add("config", False, str(exc))
        redacted = redact_obj(report)
        assert isinstance(redacted, dict)
        return redacted

    raw = load_raw(resolved)
    secrets = find_hardcoded_secrets(raw)
    add(
        "secrets",
        not secrets,
        (
            "no hardcoded secrets detected"
            if not secrets
            else "hardcoded secrets: " + ", ".join(secrets)
        ),
    )

    missing = missing_env_refs(raw)
    add(
        "env",
        not missing,
        "all ${ENV_VAR} references are set" if not missing else "missing: " + ", ".join(missing),
    )

    catalog = Catalog(config)
    try:
        if not config.connectors:
            add("connectors", True, "no connectors registered yet")
        for name, connector in config.connectors.items():
            if not connector.enabled:
                add(f"connector:{name}", True, "disabled")
                continue
            try:
                health = catalog.health(name)
                add(
                    f"connector:{name}",
                    bool(health.get("ok")),
                    str(health.get("detail") or health),
                    health=health,
                )
            except AnyLinkError as exc:
                add(f"connector:{name}", False, str(exc))
            policy_ok = True
            detail = f"policy={connector.policy.value}"
            if connector.type == "sqlite" and getattr(connector, "allow_write", False):
                detail += "; writes opted in"
            if connector.allow_private_network:
                detail += "; private network allowlisted"
            add(f"policy:{name}", policy_ok, detail)
    finally:
        catalog.close()

    clients = detect_clients()
    for client in clients:
        if not client["installed"] and not client["config_exists"]:
            continue
        synced = is_synced(str(client["id"]))
        add(
            f"client:{client['id']}",
            True,
            "synced" if synced else "not synced",
            synced=synced,
            config_path=client["config_path"],
        )
    redacted = redact_obj(report)
    assert isinstance(redacted, dict)
    return redacted
