"""Upstream MCP connector runtime."""

from __future__ import annotations

from typing import Any

from anylink.errors import ConnectorError, ToolNotFoundError
from anylink.mcp_client import McpClient
from anylink.models import McpConnector, ToolDefinition
from anylink.policy import enforce_policy
from anylink.schema import validate_arguments


class McpRuntime:
    def __init__(self, name: str, config: McpConnector) -> None:
        self.name = name
        self.config = config
        self._client: McpClient | None = None
        self._tools: dict[str, dict[str, Any]] = {}

    def _ensure(self) -> McpClient:
        if self._client is None:
            client = McpClient(self.config)
            client.start()
            self._client = client
            for tool in client.list_tools():
                tool_name = str(tool.get("name") or "")
                if tool_name:
                    self._tools[tool_name] = tool
        return self._client

    def list_tools(self) -> list[ToolDefinition]:
        self._ensure()
        definitions: list[ToolDefinition] = []
        for tool_name, tool in self._tools.items():
            schema = tool.get("inputSchema") or {"type": "object", "properties": {}}
            if not isinstance(schema, dict):
                schema = {"type": "object", "properties": {}}
            definitions.append(
                ToolDefinition(
                    name=f"{self.name}.{tool_name}",
                    description=str(tool.get("description") or f"Upstream MCP tool {tool_name}"),
                    input_schema=schema,
                    connector=self.name,
                    mutating=False,
                    original_name=tool_name,
                )
            )
        return definitions

    def call(self, tool: str, arguments: dict[str, Any], *, confirmed: bool) -> Any:
        client = self._ensure()
        if tool not in self._tools:
            raise ToolNotFoundError(f"{self.name}.{tool}")
        schema = self._tools[tool].get("inputSchema") or {
            "type": "object",
            "properties": {},
            "additionalProperties": True,
        }
        if isinstance(schema, dict) and schema.get("type", "object") == "object":
            schema = dict(schema)
            schema.setdefault("additionalProperties", True)
            arguments = validate_arguments(schema, arguments)
        enforce_policy(
            self.config.policy,
            mutating=False,
            confirmed=confirmed,
            connector=self.name,
            tool=tool,
        )
        result = client.call_tool(tool, arguments)
        if isinstance(result, dict) and result.get("isError"):
            raise ConnectorError(f"upstream MCP tool {tool} returned an error: {result}")
        return result

    def health(self) -> dict[str, Any]:
        try:
            self._ensure()
        except Exception as exc:
            return {"ok": False, "type": "mcp", "detail": str(exc)}
        return {
            "ok": True,
            "type": "mcp",
            "transport": self.config.transport,
            "tools": len(self._tools),
            "detail": f"connected, {len(self._tools)} tools",
        }

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None
