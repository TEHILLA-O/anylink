"""OpenAPI 3.x parser and REST tool generator."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

import yaml

from anylink.errors import ConnectorError, ToolNotFoundError
from anylink.http import fetch_bytes, join_url, request
from anylink.models import WRITE_HTTP_METHODS, OpenApiConnector, ToolDefinition
from anylink.policy import enforce_policy
from anylink.schema import object_schema, validate_arguments

HTTP_METHODS = ("get", "post", "put", "patch", "delete", "head", "options")
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9_]+")


def sanitize_operation_id(value: str) -> str:
    cleaned = SAFE_NAME_RE.sub("_", value).strip("_")
    if not cleaned:
        cleaned = "operation"
    if cleaned[0].isdigit():
        cleaned = f"op_{cleaned}"
    return cleaned


def load_spec_document(
    spec: str,
    *,
    timeout: float,
    allow_private_network: bool,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    if spec.startswith(("http://", "https://")):
        raw = fetch_bytes(
            spec,
            headers=headers,
            timeout=timeout,
            allow_private_network=allow_private_network,
        )
        text = raw.decode("utf-8")
    else:
        path = Path(spec).expanduser()
        if not path.is_file():
            raise ConnectorError(f"OpenAPI spec not found: {spec}")
        text = path.read_text(encoding="utf-8")
    try:
        if spec.endswith((".yaml", ".yml")) or text.lstrip().startswith(("openapi:", "swagger:")):
            data = yaml.safe_load(text)
        else:
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                data = yaml.safe_load(text)
    except (json.JSONDecodeError, yaml.YAMLError) as exc:
        raise ConnectorError(f"unable to parse OpenAPI spec: {exc}") from exc
    if not isinstance(data, dict):
        raise ConnectorError("OpenAPI spec must be a mapping")
    version = str(data.get("openapi") or data.get("swagger") or "")
    if not version.startswith("3."):
        raise ConnectorError(f"only OpenAPI 3.x specs are supported, got '{version or 'unknown'}'")
    return data


def resolve_ref(spec: dict[str, Any], node: Any, *, stack: tuple[str, ...] = ()) -> Any:
    if isinstance(node, list):
        return [resolve_ref(spec, item, stack=stack) for item in node]
    if not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if isinstance(ref, str):
        if not ref.startswith("#/"):
            raise ConnectorError(f"only local OpenAPI $ref values are supported: {ref}")
        if ref in stack:
            return {"type": "object"}
        target: Any = spec
        for part in ref[2:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            if not isinstance(target, dict) or part not in target:
                raise ConnectorError(f"unresolved $ref: {ref}")
            target = target[part]
        resolved = resolve_ref(spec, target, stack=(*stack, ref))
        extras = {key: value for key, value in node.items() if key != "$ref"}
        if extras and isinstance(resolved, dict):
            merged = dict(resolved)
            merged.update(resolve_ref(spec, extras, stack=stack))
            return merged
        return resolved
    return {key: resolve_ref(spec, value, stack=stack) for key, value in node.items()}


def _schema_from_parameter(parameter: dict[str, Any]) -> dict[str, Any]:
    schema = parameter.get("schema") or {"type": "string"}
    if not isinstance(schema, dict):
        schema = {"type": "string"}
    result = dict(schema)
    if parameter.get("description") and "description" not in result:
        result["description"] = parameter["description"]
    return result


def _json_body_schema(operation: dict[str, Any]) -> dict[str, Any] | None:
    body = operation.get("requestBody")
    if not isinstance(body, dict):
        return None
    content = body.get("content") or {}
    if not isinstance(content, dict):
        return None
    for media in ("application/json", "application/*+json"):
        if media in content and isinstance(content[media], dict):
            schema = content[media].get("schema")
            if isinstance(schema, dict):
                return schema
    for item in content.values():
        if isinstance(item, dict) and isinstance(item.get("schema"), dict):
            schema = item["schema"]
            if isinstance(schema, dict):
                return schema
    return {"type": "object", "additionalProperties": True}


def operation_input_schema(operation: dict[str, Any], path_item: dict[str, Any]) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    required: list[str] = []
    parameters = list(path_item.get("parameters") or []) + list(operation.get("parameters") or [])
    for raw in parameters:
        if not isinstance(raw, dict) or "name" not in raw:
            continue
        location = raw.get("in")
        if location not in {"path", "query", "header"}:
            continue
        name = str(raw["name"])
        if location == "header" and name.lower() in {"authorization", "cookie"}:
            continue
        properties[name] = _schema_from_parameter(raw)
        if raw.get("required") or location == "path":
            required.append(name)
    body_schema = _json_body_schema(operation)
    if body_schema:
        if body_schema.get("type") == "object" and isinstance(body_schema.get("properties"), dict):
            for key, value in body_schema["properties"].items():
                properties.setdefault(str(key), value)
            for key in body_schema.get("required") or []:
                if key not in required:
                    required.append(str(key))
        else:
            properties["body"] = body_schema
            required.append("body")
    return object_schema(properties, required=required or None, additional=True)


def iter_operations(spec: dict[str, Any]) -> list[dict[str, Any]]:
    resolved = resolve_ref(spec, spec)
    if not isinstance(resolved, dict):
        raise ConnectorError("resolved OpenAPI spec is invalid")
    paths = resolved.get("paths") or {}
    operations: list[dict[str, Any]] = []
    if not isinstance(paths, dict):
        return operations
    for path, path_item in paths.items():
        if not isinstance(path_item, dict):
            continue
        path_item = resolve_ref(resolved, path_item)
        if not isinstance(path_item, dict):
            continue
        for method in HTTP_METHODS:
            operation = path_item.get(method)
            if not isinstance(operation, dict):
                continue
            operation = resolve_ref(resolved, operation)
            if not isinstance(operation, dict):
                continue
            op_id = operation.get("operationId") or f"{method}_{path}"
            operations.append(
                {
                    "id": sanitize_operation_id(str(op_id)),
                    "method": method.upper(),
                    "path": path,
                    "operation": operation,
                    "path_item": path_item,
                    "summary": operation.get("summary")
                    or operation.get("description")
                    or f"{method.upper()} {path}",
                }
            )
    return operations


def default_base_url(spec: dict[str, Any], override: str | None) -> str:
    if override:
        return override
    servers = spec.get("servers") or []
    if servers and isinstance(servers[0], dict) and servers[0].get("url"):
        return str(servers[0]["url"])
    raise ConnectorError("OpenAPI connector needs base_url or servers[0].url in the spec")


class OpenApiRuntime:
    def __init__(self, name: str, config: OpenApiConnector) -> None:
        self.name = name
        self.config = config
        self._spec: dict[str, Any] | None = None
        self._operations: dict[str, dict[str, Any]] = {}

    def _ensure_loaded(self) -> None:
        if self._spec is not None:
            return
        spec = load_spec_document(
            self.config.spec,
            timeout=self.config.timeout,
            allow_private_network=self.config.allow_private_network,
            headers=self.config.headers,
        )
        resolved = resolve_ref(spec, spec)
        if not isinstance(resolved, dict):
            raise ConnectorError("invalid OpenAPI document")
        self._spec = resolved
        include = set(self.config.include_operations) if self.config.include_operations else None
        exclude = set(self.config.exclude_operations)
        for item in iter_operations(resolved):
            op_id = item["id"]
            if (
                include is not None
                and op_id not in include
                and item["operation"].get("operationId") not in include
            ):
                continue
            if op_id in exclude:
                continue
            self._operations[op_id] = item

    def list_tools(self) -> list[ToolDefinition]:
        self._ensure_loaded()
        tools: list[ToolDefinition] = []
        for op_id, item in self._operations.items():
            tools.append(
                ToolDefinition(
                    name=f"{self.name}.{op_id}",
                    description=str(item["summary"]),
                    input_schema=operation_input_schema(item["operation"], item["path_item"]),
                    connector=self.name,
                    mutating=item["method"] in WRITE_HTTP_METHODS,
                    original_name=op_id,
                )
            )
        return tools

    def call(self, tool: str, arguments: dict[str, Any], *, confirmed: bool) -> Any:
        self._ensure_loaded()
        item = self._operations.get(tool)
        if item is None:
            raise ToolNotFoundError(f"{self.name}.{tool}")
        mutating = item["method"] in WRITE_HTTP_METHODS
        enforce_policy(
            self.config.policy,
            mutating=mutating,
            confirmed=confirmed,
            connector=self.name,
            tool=tool,
        )
        schema = operation_input_schema(item["operation"], item["path_item"])
        args = validate_arguments(schema, arguments)
        assert self._spec is not None
        base = default_base_url(self._spec, self.config.base_url)
        path = str(item["path"])
        parameters = list(item["path_item"].get("parameters") or []) + list(
            item["operation"].get("parameters") or []
        )
        query: dict[str, Any] = {}
        headers = dict(self.config.headers)
        path_names: set[str] = set()
        query_names: set[str] = set()
        header_names: set[str] = set()
        for raw in parameters:
            if not isinstance(raw, dict) or "name" not in raw:
                continue
            name = str(raw["name"])
            location = raw.get("in")
            if location == "path":
                path_names.add(name)
            elif location == "query":
                query_names.add(name)
            elif location == "header" and name.lower() not in {"authorization", "cookie"}:
                header_names.add(name)
        for name in path_names:
            if name not in args:
                raise ConnectorError(f"missing path parameter: {name}")
            path = path.replace("{" + name + "}", quote(str(args[name]), safe=""))
        for name in query_names:
            if name in args and args[name] is not None:
                query[name] = args[name]
        for name in header_names:
            if name in args and args[name] is not None:
                headers[name] = str(args[name])
        body_schema = _json_body_schema(item["operation"])
        json_body: Any = None
        if body_schema:
            if "body" in args:
                json_body = args["body"]
            else:
                reserved = path_names | query_names | header_names
                json_body = {key: value for key, value in args.items() if key not in reserved}
        url = join_url(base, path)
        result = request(
            item["method"],
            url,
            headers=headers,
            params=query or None,
            json_body=json_body,
            timeout=self.config.timeout,
            max_response_bytes=self.config.max_response_bytes,
            allow_private_network=self.config.allow_private_network,
        )
        if result["status"] >= 400:
            raise ConnectorError(f"HTTP {result['status']} from {tool}: {result['body']}")
        return result

    def health(self) -> dict[str, Any]:
        self._ensure_loaded()
        return {
            "ok": True,
            "type": "openapi",
            "operations": len(self._operations),
            "detail": f"loaded {len(self._operations)} OpenAPI operations",
        }

    def close(self) -> None:
        return None
