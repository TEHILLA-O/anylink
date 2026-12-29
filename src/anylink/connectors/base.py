"""Connector runtime protocol and factory."""

from __future__ import annotations

from typing import Any, Protocol

from anylink.models import (
    CliConnector,
    Connector,
    HttpConnector,
    McpConnector,
    OpenApiConnector,
    SqliteConnector,
    ToolDefinition,
    WebhookConnector,
)


class ConnectorRuntime(Protocol):
    name: str
    config: Any

    def list_tools(self) -> list[ToolDefinition]: ...

    def call(self, tool: str, arguments: dict[str, Any], *, confirmed: bool) -> Any: ...

    def health(self) -> dict[str, Any]: ...

    def close(self) -> None: ...


def build_runtime(name: str, config: Connector) -> ConnectorRuntime:
    if isinstance(config, McpConnector):
        from anylink.connectors.mcp import McpRuntime

        return McpRuntime(name, config)
    if isinstance(config, OpenApiConnector):
        from anylink.connectors.openapi import OpenApiRuntime

        return OpenApiRuntime(name, config)
    if isinstance(config, HttpConnector):
        from anylink.connectors.http import HttpRuntime

        return HttpRuntime(name, config)
    if isinstance(config, CliConnector):
        from anylink.connectors.cli import CliRuntime

        return CliRuntime(name, config)
    if isinstance(config, WebhookConnector):
        from anylink.connectors.webhook import WebhookRuntime

        return WebhookRuntime(name, config)
    if isinstance(config, SqliteConnector):
        from anylink.connectors.sqlite import SqliteRuntime

        return SqliteRuntime(name, config)
    raise TypeError(f"unsupported connector type for {name}")
