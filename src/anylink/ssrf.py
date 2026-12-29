"""SSRF protection for outbound HTTP from connectors."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from anylink.errors import SSRFError

ALWAYS_BLOCKED_HOSTS = frozenset(
    {
        "metadata.google.internal",
        "metadata.goog",
        "metadata",
        "kubernetes.default",
        "kubernetes.default.svc",
    }
)

METADATA_IPS = frozenset(
    {
        ipaddress.ip_address("169.254.169.254"),
        ipaddress.ip_address("169.254.170.2"),
        ipaddress.ip_address("fd00:ec2::254"),
    }
)


def resolve_host(hostname: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """Resolve a hostname to IP addresses. Isolated for tests."""
    try:
        infos = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SSRFError(f"unable to resolve host '{hostname}': {exc}") from exc
    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    seen: set[str] = set()
    for info in infos:
        raw = str(info[4][0])
        if raw in seen:
            continue
        seen.add(raw)
        addresses.append(ipaddress.ip_address(raw))
    if not addresses:
        raise SSRFError(f"host '{hostname}' resolved to no addresses")
    return addresses


def _is_link_local_or_metadata(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if ip in METADATA_IPS:
        return True
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        return True
    # ::1 is marked reserved by the stdlib; treat loopback as private, not metadata.
    if ip.is_reserved and not ip.is_loopback:
        return True
    return bool(ip.version == 4 and ip in ipaddress.ip_network("169.254.0.0/16"))


def _is_private_or_loopback(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(ip.is_private or ip.is_loopback)


def check_ip(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address, *, allow_private_network: bool
) -> None:
    if _is_link_local_or_metadata(ip):
        raise SSRFError(f"blocked address {ip}: link-local or cloud metadata range")
    if _is_private_or_loopback(ip) and not allow_private_network:
        raise SSRFError(
            f"blocked address {ip}: private or loopback range "
            "(set allow_private_network: true on the connector to permit)"
        )


def validate_url(url: str, *, allow_private_network: bool = False) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise SSRFError(f"unsupported URL scheme '{parsed.scheme or ''}': only http and https")
    hostname = parsed.hostname
    if not hostname:
        raise SSRFError("URL is missing a hostname")
    lowered = hostname.lower().rstrip(".")
    if lowered in ALWAYS_BLOCKED_HOSTS:
        raise SSRFError(f"blocked metadata hostname '{hostname}'")

    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        literal = None

    addresses = [literal] if literal is not None else resolve_host(hostname)
    for address in addresses:
        check_ip(address, allow_private_network=allow_private_network)
