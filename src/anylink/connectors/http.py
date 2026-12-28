"""Ad-hoc REST endpoint connector."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from anylink.errors import ConnectorError, ToolNotFoundError
from anylink.http import join_url, request
from anylink.models import WRITE_HTTP_METHODS, HttpConnector, HttpEndpoint, ToolDefinition
from anylink.policy import enforce_policy
from anylink.schema import object_schema, validate_arguments


def _path_param_names(url: str) -> list[str]:
    names: list[str] = []
    current = ""
    in_brace = False
    for char in url:
        if char == "{":
            in_brace = True
            current = ""
        elif char == "}" and in_brace:
            in_brace = False
            if current:
                names.append(current)
        elif in_brace:
            current += char
    return names


def endpoint_schema(endpoint: HttpEndpoint) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    required: list[str] = []
    for name in _path_param_names(endpoint.url):
        spec = endpoint.path_params.get(name) or {"type": "string"}
        properties[name] = spec if isinstance(spec, dict) else {"type": "string"}
        required.append(name)
    for name, spec in endpoint.query.items():
        properties[name] = spec if isinstance(spec, dict) else {"type": "string"}
        if isinstance(spec, dict) and spec.get("required"):
            required.append(name)
    if endpoint.body:
        properties["body"] = endpoint.body
        if endpoint.method in WRITE_HTTP_METHODS:
            required.append("body")
    return object_schema(properties, required=required or None, additional=False)


class HttpRuntime:
    def __init__(self, name: str, config: HttpConnector) -> None:
        self.name = name
        self.config = config
        self._endpoints = {endpoint.name: endpoint for endpoint in config.endpoints}

    def list_tools(self) -> list[ToolDefinition]:
        tools: list[ToolDefinition] = []
        for endpoint in self.config.endpoints:
            tools.append(
                ToolDefinition(
                    name=f"{self.name}.{endpoint.name}",
                    description=endpoint.description or f"{endpoint.method} {endpoint.url}",
                    input_schema=endpoint_schema(endpoint),
                    connector=self.name,
                    mutating=endpoint.method in WRITE_HTTP_METHODS,
                    original_name=endpoint.name,
                )
            )
        return tools

    def call(self, tool: str, arguments: dict[str, Any], *, confirmed: bool) -> Any:
        endpoint = self._endpoints.get(tool)
        if endpoint is None:
            raise ToolNotFoundError(f"{self.name}.{tool}")
        mutating = endpoint.method in WRITE_HTTP_METHODS
        enforce_policy(
            self.config.policy,
            mutating=mutating,
            confirmed=confirmed,
            connector=self.name,
            tool=tool,
        )
        args = validate_arguments(endpoint_schema(endpoint), arguments)
        url = join_url(self.config.base_url, endpoint.url)
        for param in _path_param_names(endpoint.url):
            url = url.replace("{" + param + "}", quote(str(args[param]), safe=""))
        query = {key: args[key] for key in endpoint.query if key in args and args[key] is not None}
        headers = {**self.config.headers, **endpoint.headers}
        body = args.get("body")
        result = request(
            endpoint.method,
            url,
            headers=headers,
            params=query or None,
            json_body=body,
            timeout=self.config.timeout,
            max_response_bytes=self.config.max_response_bytes,
            allow_private_network=self.config.allow_private_network,
        )
        if result["status"] >= 400:
            raise ConnectorError(f"HTTP {result['status']} from {endpoint.name}: {result['body']}")
        return result

    def health(self) -> dict[str, Any]:
        return {
            "ok": True,
            "type": "http",
            "endpoints": len(self.config.endpoints),
            "detail": "ad-hoc REST endpoints registered",
        }

    def close(self) -> None:
        return None
