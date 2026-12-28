"""Local MCP server that aggregates every enabled connector."""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from anylink.catalog import Catalog
from anylink.errors import AnyLinkError
from anylink.mcp_protocol import (
    INTERNAL_ERROR,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    encode_message,
    error,
    negotiate_version,
    parse_message,
    success,
)
from anylink.models import AnyLinkConfig
from anylink.secrets import redact_text
from anylink.version import __version__


class McpBridge:
    def __init__(self, config: AnyLinkConfig) -> None:
        self.catalog = Catalog(config)
        self.initialized = False

    def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        if message.get("jsonrpc") != "2.0":
            return error(message.get("id"), INVALID_REQUEST, "jsonrpc must be '2.0'")
        method = message.get("method")
        msg_id = message.get("id")
        is_notification = "id" not in message
        if not isinstance(method, str):
            if is_notification:
                return None
            return error(msg_id, INVALID_REQUEST, "method is required")
        try:
            if method == "initialize":
                result = self._initialize(message.get("params") or {})
                return success(msg_id, result)
            if method == "notifications/initialized":
                self.initialized = True
                return None
            if method == "ping":
                return None if is_notification else success(msg_id, {})
            if method == "tools/list":
                return success(msg_id, {"tools": self._tools_list()})
            if method == "tools/call":
                return success(msg_id, self._tools_call(message.get("params") or {}))
            if method in {"resources/list", "prompts/list"}:
                key = "resources" if method.startswith("resources") else "prompts"
                return success(msg_id, {key: []})
            if is_notification:
                return None
            return error(msg_id, METHOD_NOT_FOUND, f"method not found: {method}")
        except AnyLinkError as exc:
            if method == "tools/call":
                return success(
                    msg_id,
                    {
                        "content": [{"type": "text", "text": redact_text(str(exc))}],
                        "isError": True,
                    },
                )
            return error(msg_id, INTERNAL_ERROR, redact_text(str(exc)))
        except Exception as exc:
            return error(msg_id, INTERNAL_ERROR, redact_text(str(exc)))

    def handle_raw(self, raw: str) -> dict[str, Any] | None:
        try:
            message = parse_message(raw)
        except ValueError as exc:
            return error(None, PARSE_ERROR, str(exc))
        return self.handle(message)

    def _initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        version = negotiate_version(
            params.get("protocolVersion") if isinstance(params, dict) else None
        )
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "anylink", "version": __version__},
            "instructions": (
                "AnyLink aggregates MCP servers, OpenAPI/REST APIs, local CLIs, "
                "webhooks, and SQLite databases. Tool names are namespaced as "
                "<connector>.<tool>."
            ),
        }

    def _tools_list(self) -> list[dict[str, Any]]:
        tools = []
        for item in self.catalog.list_tools():
            tools.append(
                {
                    "name": item.name,
                    "description": item.description,
                    "inputSchema": item.input_schema,
                }
            )
        return tools

    def _tools_call(self, params: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(params, dict) or "name" not in params:
            raise AnyLinkError("tools/call requires params.name")
        name = str(params["name"])
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise AnyLinkError("tools/call arguments must be an object")
        result = self.catalog.call(name, arguments)
        text = result if isinstance(result, str) else json.dumps(result, default=str, indent=2)
        return {
            "content": [{"type": "text", "text": text}],
            "structuredContent": result if isinstance(result, dict) else {"result": result},
            "isError": False,
        }

    def close(self) -> None:
        self.catalog.close()


def serve_stdio(config: AnyLinkConfig) -> None:
    bridge = McpBridge(config)
    try:
        for line in sys.stdin:
            raw = line.strip()
            if not raw:
                continue
            if raw.lower().startswith("content-length:"):
                continue
            response = bridge.handle_raw(raw)
            if response is not None:
                sys.stdout.write(encode_message(response) + "\n")
                sys.stdout.flush()
    finally:
        bridge.close()


def serve_http(config: AnyLinkConfig, host: str, port: int) -> None:
    bridge = McpBridge(config)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            sys.stderr.write("anylink serve: " + (format % args) + "\n")

        def _send(self, status: int, payload: dict[str, Any] | None) -> None:
            body = b"" if payload is None else encode_message(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("MCP-Protocol-Version", "2025-03-26")
            self.end_headers()
            if body:
                self.wfile.write(body)

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path in {"/", "/health"}:
                self._send(200, {"ok": True, "server": "anylink"})
                return
            self._send(405, {"error": "use POST for MCP Streamable HTTP"})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length).decode("utf-8")
            try:
                message = parse_message(raw)
            except ValueError as exc:
                self._send(400, error(None, PARSE_ERROR, str(exc)))
                return
            if not isinstance(message, dict):
                self._send(400, error(None, INVALID_REQUEST, "expected a JSON object"))
                return
            response = bridge.handle(message)
            if response is None:
                self._send(202, None)
                return
            self._send(200, response)

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self.send_header("Allow", "GET, POST, OPTIONS")
            self.end_headers()

    server = ThreadingHTTPServer((host, port), Handler)
    sys.stderr.write(f"AnyLink MCP bridge listening on http://{host}:{port}/mcp\n")
    try:
        server.serve_forever()
    finally:
        server.server_close()
        bridge.close()
