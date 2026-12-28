"""Domain errors for AnyLink."""

from __future__ import annotations


class AnyLinkError(Exception):
    """Base error for recoverable AnyLink failures."""


class ConfigError(AnyLinkError):
    """Invalid or missing configuration."""


class SecretError(AnyLinkError):
    """Hardcoded secret or missing environment reference."""


class SSRFError(AnyLinkError):
    """Request blocked by SSRF policy."""


class PolicyError(AnyLinkError):
    """Operation blocked by connector safety policy."""


class ConnectorError(AnyLinkError):
    """Connector invocation or health-check failure."""


class ToolNotFoundError(AnyLinkError):
    """Requested namespaced tool is not registered."""


class ValidationError(AnyLinkError):
    """Tool arguments failed schema validation."""
