"""Shared HTTP client with SSRF checks, timeouts, and response caps."""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

import httpx

from anylink.errors import ConnectorError
from anylink.secrets import interpolate, interpolate_mapping, redact_text
from anylink.ssrf import validate_url


def join_url(base: str | None, url: str) -> str:
    if url.startswith(("http://", "https://")):
        return url
    if not base:
        raise ConnectorError(f"relative URL '{url}' requires a base_url")
    return urljoin(base.rstrip("/") + "/", url.lstrip("/"))


def request(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    timeout: float = 30.0,
    max_response_bytes: int = 1_048_576,
    allow_private_network: bool = False,
) -> dict[str, Any]:
    resolved_url = interpolate(url)
    validate_url(resolved_url, allow_private_network=allow_private_network)
    resolved_headers = interpolate_mapping(headers or {})
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            response = client.request(
                method.upper(),
                resolved_url,
                headers=resolved_headers,
                params=params,
                json=json_body,
            )
    except httpx.HTTPError as exc:
        raise ConnectorError(redact_text(f"HTTP request failed: {exc}")) from exc

    body = response.content
    if len(body) > max_response_bytes:
        raise ConnectorError(
            f"response exceeded max_response_bytes ({len(body)} > {max_response_bytes})"
        )

    content_type = response.headers.get("content-type", "")
    parsed: Any
    if "json" in content_type:
        try:
            parsed = response.json()
        except ValueError:
            parsed = body.decode("utf-8", errors="replace")
    else:
        parsed = body.decode("utf-8", errors="replace")

    return {
        "status": response.status_code,
        "headers": {
            key: value
            for key, value in response.headers.items()
            if key.lower() not in {"set-cookie", "authorization"}
        },
        "body": parsed,
        "url": str(response.url),
    }


def fetch_bytes(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    max_response_bytes: int = 5_000_000,
    allow_private_network: bool = False,
) -> bytes:
    resolved_url = interpolate(url)
    validate_url(resolved_url, allow_private_network=allow_private_network)
    resolved_headers = interpolate_mapping(headers or {})
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            response = client.get(resolved_url, headers=resolved_headers)
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise ConnectorError(redact_text(f"failed to fetch {resolved_url}: {exc}")) from exc
    if len(response.content) > max_response_bytes:
        raise ConnectorError("fetched document exceeded size cap")
    return response.content
