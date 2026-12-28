"""SSRF blocking tests."""

from __future__ import annotations

import pytest

from anylink.errors import SSRFError
from anylink.ssrf import validate_url


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://169.254.1.1/",
        "http://[::1]/",
        "http://127.0.0.1:8080/",
        "http://10.0.0.5/internal",
        "http://192.168.1.20/admin",
        "http://172.16.0.4/",
        "ftp://example.com/file",
        "http://metadata.google.internal/",
    ],
)
def test_blocked_urls(url: str) -> None:
    with pytest.raises(SSRFError):
        validate_url(url, allow_private_network=False)


def test_private_allowed_when_opted_in() -> None:
    validate_url("http://127.0.0.1:9/", allow_private_network=True)
    validate_url("http://10.1.2.3/", allow_private_network=True)
    validate_url("http://[::1]/", allow_private_network=True)


def test_metadata_still_blocked_when_private_allowed() -> None:
    with pytest.raises(SSRFError):
        validate_url("http://169.254.169.254/", allow_private_network=True)


def test_public_ip_allowed() -> None:
    validate_url("https://1.1.1.1/", allow_private_network=False)
