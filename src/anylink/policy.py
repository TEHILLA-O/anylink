"""Safety-tier enforcement for connector operations."""

from __future__ import annotations

from anylink.errors import PolicyError
from anylink.models import Policy


def enforce_policy(
    policy: Policy,
    *,
    mutating: bool,
    confirmed: bool,
    connector: str,
    tool: str,
) -> None:
    if not mutating:
        return
    if policy is Policy.READ_ONLY:
        raise PolicyError(
            f"{connector}.{tool} is a write operation and connector policy is read-only"
        )
    if policy is Policy.CONFIRM_WRITE and not confirmed:
        raise PolicyError(
            f"{connector}.{tool} requires confirmation "
            "(pass --yes on the CLI or _confirm: true in tool arguments)"
        )
