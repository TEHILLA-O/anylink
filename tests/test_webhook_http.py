"""Webhook and ad-hoc HTTP connectors."""

from __future__ import annotations

import httpx
import pytest
import respx

from anylink.connectors.http import HttpRuntime
from anylink.connectors.webhook import WebhookRuntime
from anylink.errors import PolicyError
from anylink.models import HttpConnector, HttpEndpoint, WebhookConnector


def test_http_get(public_dns: None) -> None:
    runtime = HttpRuntime(
        "api",
        HttpConnector(
            policy="read-only",
            endpoints=[
                HttpEndpoint(name="ping", method="GET", url="https://api.example.test/ping")
            ],
        ),
    )
    with respx.mock:
        respx.get("https://api.example.test/ping").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        result = runtime.call("ping", {}, confirmed=False)
    assert result["body"]["ok"] is True


def test_webhook_requires_confirmation(public_dns: None) -> None:
    runtime = WebhookRuntime(
        "slack",
        WebhookConnector(url="https://hooks.example.test/slack", policy="confirm-write"),
    )
    with pytest.raises(PolicyError):
        runtime.call("send", {"payload": {"text": "hi"}}, confirmed=False)

    with respx.mock:
        respx.post("https://hooks.example.test/slack").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        result = runtime.call("send", {"payload": {"text": "hi"}}, confirmed=True)
    assert result["status"] == 200
