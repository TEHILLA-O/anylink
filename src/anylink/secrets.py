"""Environment-variable secret references, hardcoded-secret detection, and redaction."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Any

from anylink.errors import SecretError

ENV_REF_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
ENV_REF_ONLY_RE = re.compile(
    r"^(?:Bearer\s+|Basic\s+|Token\s+)?\$\{[A-Za-z_][A-Za-z0-9_]*\}$",
    re.IGNORECASE,
)

SECRET_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"sk-ant-[A-Za-z0-9\-_]{16,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"gho_[A-Za-z0-9]{20,}"),
    re.compile(r"ghu_[A-Za-z0-9]{20,}"),
    re.compile(r"ghs_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"ya29\.[A-Za-z0-9\-_]+"),
    re.compile(r"eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9\-._~+/]+=*"),
)

SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "api-key",
    "authorization",
    "access_key",
    "private_key",
    "client_secret",
    "webhook",
)


def env_refs_in(value: str) -> list[str]:
    return ENV_REF_RE.findall(value)


def is_env_ref_value(value: str) -> bool:
    stripped = value.strip()
    if ENV_REF_ONLY_RE.match(stripped):
        return True
    refs = env_refs_in(stripped)
    if not refs:
        return False
    remainder = ENV_REF_RE.sub("", stripped)
    remainder = re.sub(r"(?i)\b(bearer|basic|token)\b", "", remainder).strip(" :")
    return remainder == ""


def interpolate(value: str, *, environ: Mapping[str, str] | None = None) -> str:
    env = os.environ if environ is None else environ

    def _replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in env or env[name] == "":
            raise SecretError(f"missing environment variable: {name}")
        return env[name]

    return ENV_REF_RE.sub(_replace, value)


def interpolate_mapping(
    mapping: Mapping[str, str], *, environ: Mapping[str, str] | None = None
) -> dict[str, str]:
    return {key: interpolate(val, environ=environ) for key, val in mapping.items()}


def collect_env_refs(obj: Any) -> set[str]:
    found: set[str] = set()

    def _walk(node: Any) -> None:
        if isinstance(node, str):
            found.update(env_refs_in(node))
        elif isinstance(node, Mapping):
            for item in node.values():
                _walk(item)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(obj)
    return found


def missing_env_refs(obj: Any, *, environ: Mapping[str, str] | None = None) -> list[str]:
    env = os.environ if environ is None else environ
    missing = [name for name in sorted(collect_env_refs(obj)) if not env.get(name)]
    return missing


def _key_looks_sensitive(key: str) -> bool:
    lowered = key.lower().replace("-", "_")
    return any(fragment in lowered for fragment in SENSITIVE_KEY_FRAGMENTS)


def looks_like_hardcoded_secret(key: str, value: str) -> bool:
    if not value or is_env_ref_value(value):
        return False
    if any(pattern.search(value) for pattern in SECRET_VALUE_PATTERNS):
        return True
    if _key_looks_sensitive(key):
        stripped = value.strip()
        if stripped.startswith(("http://", "https://", "/", "./")):
            return False
        if len(stripped) >= 8 and " " not in stripped:
            return True
    return False


def find_hardcoded_secrets(obj: Any, *, path: str = "") -> list[str]:
    hits: list[str] = []

    def _walk(node: Any, current: str, key: str) -> None:
        if isinstance(node, str):
            if looks_like_hardcoded_secret(key, node):
                hits.append(current or key or "<root>")
        elif isinstance(node, Mapping):
            for child_key, child in node.items():
                child_path = f"{current}.{child_key}" if current else str(child_key)
                _walk(child, child_path, str(child_key))
        elif isinstance(node, list):
            for index, child in enumerate(node):
                _walk(child, f"{current}[{index}]", key)

    _walk(obj, path, "")
    return hits


def assert_no_hardcoded_secrets(obj: Any) -> None:
    hits = find_hardcoded_secrets(obj)
    if hits:
        joined = ", ".join(hits)
        raise SecretError(
            "refusing to write hardcoded secrets; use ${ENV_VAR} references instead: " + joined
        )


def redact_text(text: str, *, extra_values: list[str] | None = None) -> str:
    redacted = text
    for pattern in SECRET_VALUE_PATTERNS:
        redacted = pattern.sub("[REDACTED]", redacted)
    if extra_values:
        for secret in extra_values:
            if secret and len(secret) >= 6:
                redacted = redacted.replace(secret, "[REDACTED]")
    return redacted


def redact_obj(obj: Any) -> Any:
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, Mapping):
        result: dict[str, Any] = {}
        for key, value in obj.items():
            if (
                isinstance(value, str)
                and _key_looks_sensitive(str(key))
                and not is_env_ref_value(value)
            ):
                result[str(key)] = "[REDACTED]"
            else:
                result[str(key)] = redact_obj(value)
        return result
    if isinstance(obj, list):
        return [redact_obj(item) for item in obj]
    return obj
