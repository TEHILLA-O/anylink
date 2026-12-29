"""Secret reference validation and redaction."""

from __future__ import annotations

import pytest

from anylink.errors import SecretError
from anylink.secrets import (
    assert_no_hardcoded_secrets,
    find_hardcoded_secrets,
    interpolate,
    is_env_ref_value,
    looks_like_hardcoded_secret,
    missing_env_refs,
    redact_text,
)


def test_env_ref_detection() -> None:
    assert is_env_ref_value("${GITHUB_TOKEN}")
    assert is_env_ref_value("Bearer ${GITHUB_TOKEN}")
    assert not is_env_ref_value("Bearer ghp_not_a_ref_value_here")


def test_interpolate_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_TOKEN", "secret-value")
    assert interpolate("Bearer ${API_TOKEN}") == "Bearer secret-value"


def test_interpolate_missing() -> None:
    with pytest.raises(SecretError):
        interpolate("${DOES_NOT_EXIST_ANYLINK}")


def test_hardcoded_github_token() -> None:
    assert looks_like_hardcoded_secret("Authorization", "Bearer ghp_abcdefghijklmnopqrstuvwxyz")
    hits = find_hardcoded_secrets(
        {"headers": {"Authorization": "token ghp_abcdefghijklmnopqrstuvwxyz12"}}
    )
    assert hits


def test_env_ref_is_not_hardcoded() -> None:
    assert not looks_like_hardcoded_secret("Authorization", "Bearer ${GITHUB_TOKEN}")
    assert_no_hardcoded_secrets({"headers": {"Authorization": "Bearer ${GITHUB_TOKEN}"}})


def test_missing_env_refs() -> None:
    missing = missing_env_refs({"url": "${SLACK_WEBHOOK_URL}"}, environ={})
    assert missing == ["SLACK_WEBHOOK_URL"]


def test_redact_text() -> None:
    text = redact_text("using ghp_abcdefghijklmnopqrstuvwxyz12 now")
    assert "ghp_" not in text
    assert "[REDACTED]" in text
