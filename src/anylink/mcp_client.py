"""Upstream MCP client for stdio, Streamable HTTP, and SSE transports."""

from __future__ import annotations

import json
import os
import subprocess
import threading
from typing import Any
from urllib.parse import urljoin

import httpx

from anylink.errors import ConnectorError
from anylink.mcp_protocol import PROTOCOL_VERSION, encode_message
from anylink.models import McpConnector
from anylink.secrets import interpolate, interpolate_mapping, redact_text
from anylink.ssrf import validate_url
from anylink.version import __version__


class McpClient:
    def __init__(self, config: McpConnector) -> None:
        self.config = config
        self._id = 0
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._http = httpx.Client(timeout=config.timeout, follow_redirects=False)
        self._session_id: str | None = None
        self._sse_endpoint: str | None = None
        self._initialized = False

    def _next_id(self) -> int:
        self._id += 1
        return self._id

    def start(self) -> None:
        if self.config.transport == "stdio":
            self._start_stdio()
        elif self.config.transport == "sse":
            self._start_sse()
        self.initialize()

    def initialize(self) -> dict[str, Any]:
        result = self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "anylink", "version": __version__},
            },
        )
        self.notify("notifications/initialized")
        self._initialized = True
        return result if isinstance(result, dict) else {}

    def list_tools(self) -> list[dict[str, Any]]:
        if not self._initialized:
            self.start()
        result = self.request("tools/list", {})
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            raise ConnectorError("upstream MCP tools/list returned no tools array")
        return [tool for tool in tools if isinstance(tool, dict)]

    def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        if not self._initialized:
            self.start()
        return self.request("tools/call", {"name": name, "arguments": arguments})

    def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        message = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": method,
            "params": params or {},
        }
        response = self._dispatch(message)
        if "error" in response:
            err = response["error"]
            raise ConnectorError(redact_text(f"MCP error: {err}"))
        return response.get("result")

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params:
            message["params"] = params
        if self.config.transport == "stdio":
            self._write_stdio(message)
        elif self.config.transport == "http":
            self._http_post(message, expect_response=False)
        else:
            self._sse_post(message, expect_response=False)

    def close(self) -> None:
        if self._proc is not None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            self._proc = None
        self._http.close()

    def _dispatch(self, message: dict[str, Any]) -> dict[str, Any]:
        if self.config.transport == "stdio":
            if self._proc is None:
                self._start_stdio()
            return self._stdio_roundtrip(message)
        if self.config.transport == "http":
            return self._http_post(message, expect_response=True)
        if self._sse_endpoint is None:
            self._start_sse()
        return self._sse_post(message, expect_response=True)

    def _start_stdio(self) -> None:
        if not self.config.command:
            raise ConnectorError("stdio MCP connector is missing command")
        env = os.environ.copy()
        env.update(interpolate_mapping(self.config.env))
        cwd = self.config.cwd
        try:
            self._proc = subprocess.Popen(
                [self.config.command, *self.config.args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=cwd,
                env=env,
                shell=False,
            )
        except OSError as exc:
            raise ConnectorError(f"failed to start MCP server: {exc}") from exc

    def _write_stdio(self, message: dict[str, Any]) -> None:
        if self._proc is None or self._proc.stdin is None:
            raise ConnectorError("MCP stdio process is not running")
        self._proc.stdin.write(encode_message(message) + "\n")
        self._proc.stdin.flush()

    def _stdio_roundtrip(self, message: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._write_stdio(message)
            if self._proc is None or self._proc.stdout is None:
                raise ConnectorError("MCP stdio process is not running")
            deadline_lines = 0
            while deadline_lines < 100:
                line = self._proc.stdout.readline()
                deadline_lines += 1
                if line == "":
                    stderr = ""
                    if self._proc.stderr is not None:
                        stderr = self._proc.stderr.read()
                    raise ConnectorError(redact_text(f"MCP stdio server closed stdout: {stderr}"))
                line = line.strip()
                if not line:
                    continue
                if line.lower().startswith("content-length:"):
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(payload, dict) and payload.get("id") == message["id"]:
                    return payload
            raise ConnectorError("timed out waiting for MCP stdio response")

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        headers.update(interpolate_mapping(self.config.headers))
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _http_post(self, message: dict[str, Any], *, expect_response: bool) -> dict[str, Any]:
        if not self.config.url:
            raise ConnectorError("HTTP MCP connector is missing url")
        url = interpolate(self.config.url)
        validate_url(url, allow_private_network=self.config.allow_private_network)
        try:
            response = self._http.post(url, headers=self._headers(), json=message)
        except httpx.HTTPError as exc:
            raise ConnectorError(redact_text(f"MCP HTTP request failed: {exc}")) from exc
        session = response.headers.get("mcp-session-id")
        if session:
            self._session_id = session
        if not expect_response:
            return {}
        return self._parse_http_response(response, message.get("id"))

    def _parse_http_response(self, response: httpx.Response, msg_id: Any) -> dict[str, Any]:
        if len(response.content) > self.config.max_response_bytes:
            raise ConnectorError("MCP HTTP response exceeded max_response_bytes")
        content_type = response.headers.get("content-type", "")
        if response.status_code >= 400:
            raise ConnectorError(f"MCP HTTP {response.status_code}: {response.text[:500]}")
        if "text/event-stream" in content_type:
            for line in response.text.splitlines():
                if line.startswith("data:"):
                    data = line[5:].strip()
                    if not data:
                        continue
                    payload = json.loads(data)
                    if isinstance(payload, dict) and (
                        msg_id is None or payload.get("id") == msg_id
                    ):
                        return payload
            raise ConnectorError("MCP SSE stream contained no JSON-RPC response")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ConnectorError("MCP HTTP response was not JSON") from exc
        if not isinstance(payload, dict):
            raise ConnectorError("MCP HTTP response was not a JSON object")
        return payload

    def _start_sse(self) -> None:
        if not self.config.url:
            raise ConnectorError("SSE MCP connector is missing url")
        url = interpolate(self.config.url)
        validate_url(url, allow_private_network=self.config.allow_private_network)
        try:
            with self._http.stream("GET", url, headers=self._headers()) as response:
                if response.status_code >= 400:
                    raise ConnectorError(f"MCP SSE HTTP {response.status_code}")
                event_name = "message"
                for raw in response.iter_lines():
                    line = raw.strip()
                    if line.startswith("event:"):
                        event_name = line[6:].strip()
                    elif line.startswith("data:"):
                        data = line[5:].strip()
                        if event_name == "endpoint" and data:
                            self._sse_endpoint = urljoin(url, data)
                            return
        except httpx.HTTPError as exc:
            raise ConnectorError(redact_text(f"MCP SSE connect failed: {exc}")) from exc
        if not self._sse_endpoint:
            raise ConnectorError("MCP SSE server did not advertise an endpoint")

    def _sse_post(self, message: dict[str, Any], *, expect_response: bool) -> dict[str, Any]:
        if not self._sse_endpoint:
            raise ConnectorError("MCP SSE endpoint is not ready")
        validate_url(self._sse_endpoint, allow_private_network=self.config.allow_private_network)
        try:
            response = self._http.post(self._sse_endpoint, headers=self._headers(), json=message)
        except httpx.HTTPError as exc:
            raise ConnectorError(redact_text(f"MCP SSE POST failed: {exc}")) from exc
        if not expect_response:
            return {}
        if response.headers.get("content-type", "").startswith("application/json"):
            return self._parse_http_response(response, message.get("id"))
        # Some SSE servers ack the POST and deliver the result on the event stream.
        # Fall back to treating a JSON body as the response when present.
        if response.content:
            try:
                payload = response.json()
                if isinstance(payload, dict) and ("result" in payload or "error" in payload):
                    return payload
            except ValueError:
                pass
        raise ConnectorError("MCP SSE tool call did not return a JSON-RPC result")
