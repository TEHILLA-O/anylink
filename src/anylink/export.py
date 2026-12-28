"""Export registered tools to MCP JSON, OpenAI, and Anthropic formats."""

from __future__ import annotations

import re
from typing import Any, Literal

from anylink.catalog import Catalog
from anylink.models import AnyLinkConfig, ToolDefinition

ExportFormat = Literal["mcp-json", "openai-tools", "anthropic-tools"]
SAFE_FN_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def openai_function_name(namespaced: str) -> str:
    cleaned = SAFE_FN_RE.sub("_", namespaced.replace(".", "_")).strip("_")
    if not cleaned:
        cleaned = "tool"
    if cleaned[0].isdigit():
        cleaned = f"fn_{cleaned}"
    return cleaned[:64]


def export_tools(config: AnyLinkConfig, fmt: ExportFormat) -> Any:
    catalog = Catalog(config)
    try:
        tools = catalog.list_tools()
    finally:
        catalog.close()
    if fmt == "mcp-json":
        return {"tools": [_mcp_tool(tool) for tool in tools]}
    if fmt == "openai-tools":
        return [_openai_tool(tool) for tool in tools]
    if fmt == "anthropic-tools":
        return [_anthropic_tool(tool) for tool in tools]
    raise ValueError(f"unsupported export format: {fmt}")


def _mcp_tool(tool: ToolDefinition) -> dict[str, Any]:
    return {
        "name": tool.name,
        "description": tool.description,
        "inputSchema": tool.input_schema,
    }


def _openai_tool(tool: ToolDefinition) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": openai_function_name(tool.name),
            "description": f"[{tool.name}] {tool.description}",
            "parameters": tool.input_schema,
        },
    }


def _anthropic_tool(tool: ToolDefinition) -> dict[str, Any]:
    return {
        "name": openai_function_name(tool.name),
        "description": f"[{tool.name}] {tool.description}",
        "input_schema": tool.input_schema,
    }
