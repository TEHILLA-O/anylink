"""Unified tool catalog across enabled connectors."""

from __future__ import annotations

from typing import Any

from anylink.connectors.base import ConnectorRuntime, build_runtime
from anylink.errors import AnyLinkError, ConfigError, ToolNotFoundError
from anylink.models import AnyLinkConfig, ToolDefinition
from anylink.schema import validate_arguments
from anylink.secrets import redact_obj, redact_text


class Catalog:
    def __init__(self, config: AnyLinkConfig) -> None:
        self.config = config
        self._runtimes: dict[str, ConnectorRuntime] = {}

    def runtime(self, name: str) -> ConnectorRuntime:
        connector = self.config.connectors.get(name)
        if connector is None:
            raise ConfigError(f"unknown connector: {name}")
        if not connector.enabled:
            raise ConfigError(f"connector is disabled: {name}")
        if name not in self._runtimes:
            self._runtimes[name] = build_runtime(name, connector)
        return self._runtimes[name]

    def list_tools(self, *, connector: str | None = None) -> list[ToolDefinition]:
        tools: list[ToolDefinition] = []
        names = [connector] if connector else list(self.config.connectors)
        for name in names:
            cfg = self.config.connectors.get(name)
            if cfg is None or not cfg.enabled:
                continue
            try:
                tools.extend(self.runtime(name).list_tools())
            except AnyLinkError:
                if connector:
                    raise
        tools.sort(key=lambda item: item.name)
        return tools

    def split_name(self, namespaced: str) -> tuple[str, str]:
        if "." not in namespaced:
            raise ToolNotFoundError(
                f"tool name must be namespaced as <connector>.<tool>, got '{namespaced}'"
            )
        connector, tool = namespaced.split(".", 1)
        return connector, tool

    def get_tool(self, namespaced: str) -> ToolDefinition:
        connector, tool = self.split_name(namespaced)
        for item in self.runtime(connector).list_tools():
            if item.original_name == tool or item.name == namespaced:
                return item
        raise ToolNotFoundError(namespaced)

    def call(
        self,
        namespaced: str,
        arguments: dict[str, Any] | None = None,
        *,
        confirmed: bool = False,
    ) -> Any:
        payload = dict(arguments or {})
        if payload.pop("_confirm", False):
            confirmed = True
        connector, tool = self.split_name(namespaced)
        definition = self.get_tool(namespaced)
        # Confirm flag is stripped before schema validation.
        schema = dict(definition.input_schema)
        if schema.get("additionalProperties") is False:
            payload = {key: value for key, value in payload.items() if key != "_confirm"}
        try:
            if schema.get("type", "object") == "object":
                schema.setdefault("additionalProperties", True)
                payload = validate_arguments(schema, payload)
            result = self.runtime(connector).call(tool, payload, confirmed=confirmed)
        except AnyLinkError:
            raise
        except Exception as exc:
            raise AnyLinkError(redact_text(str(exc))) from exc
        return redact_obj(result) if isinstance(result, (dict, list)) else result

    def health(self, name: str) -> dict[str, Any]:
        return self.runtime(name).health()

    def close(self) -> None:
        for runtime in self._runtimes.values():
            runtime.close()
        self._runtimes.clear()
