"""Outbound webhook connector."""

from __future__ import annotations

from typing import Any

from anylink.errors import ConnectorError
from anylink.http import request
from anylink.models import ToolDefinition, WebhookConnector
from anylink.policy import enforce_policy
from anylink.schema import object_schema, validate_arguments


class WebhookRuntime:
    def __init__(self, name: str, config: WebhookConnector) -> None:
        self.name = name
        self.config = config

    def _schema(self) -> dict[str, Any]:
        payload = self.config.payload_schema or {"type": "object", "additionalProperties": True}
        return object_schema(
            {"payload": payload},
            required=["payload"],
            additional=False,
        )

    def list_tools(self) -> list[ToolDefinition]:
        return [
            ToolDefinition(
                name=f"{self.name}.send",
                description=self.config.description
                or f"POST a JSON payload to the {self.name} webhook",
                input_schema=self._schema(),
                connector=self.name,
                mutating=True,
                original_name="send",
            )
        ]

    def call(self, tool: str, arguments: dict[str, Any], *, confirmed: bool) -> Any:
        if tool != "send":
            raise ConnectorError(f"unknown webhook tool: {tool}")
        enforce_policy(
            self.config.policy,
            mutating=True,
            confirmed=confirmed,
            connector=self.name,
            tool=tool,
        )
        args = validate_arguments(self._schema(), arguments)
        result = request(
            self.config.method,
            self.config.url,
            headers=self.config.headers,
            json_body=args["payload"],
            timeout=self.config.timeout,
            max_response_bytes=self.config.max_response_bytes,
            allow_private_network=self.config.allow_private_network,
        )
        if result["status"] >= 400:
            raise ConnectorError(f"webhook returned HTTP {result['status']}: {result['body']}")
        return result

    def health(self) -> dict[str, Any]:
        return {
            "ok": True,
            "type": "webhook",
            "detail": "webhook URL configured; send is a write action",
        }

    def close(self) -> None:
        return None
