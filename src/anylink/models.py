"""Pydantic models for AnyLink configuration and tools."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

CONNECTOR_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
TOOL_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")


class Policy(StrEnum):
    READ_ONLY = "read-only"
    CONFIRM_WRITE = "confirm-write"
    FULL = "full"


class ConnectorBase(BaseModel):
    enabled: bool = True
    description: str | None = None
    policy: Policy = Policy.READ_ONLY
    timeout: float = Field(default=30.0, gt=0, le=600)
    max_response_bytes: int = Field(default=1_048_576, ge=256, le=50_000_000)
    allow_private_network: bool = False


class McpConnector(ConnectorBase):
    type: Literal["mcp"] = "mcp"
    policy: Policy = Policy.FULL
    transport: Literal["stdio", "http", "sse"] = "stdio"
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    cwd: str | None = None

    @model_validator(mode="after")
    def _require_transport_fields(self) -> McpConnector:
        if self.transport == "stdio" and not self.command:
            raise ValueError("mcp stdio connectors require 'command'")
        if self.transport in {"http", "sse"} and not self.url:
            raise ValueError(f"mcp {self.transport} connectors require 'url'")
        return self


class OpenApiConnector(ConnectorBase):
    type: Literal["openapi"] = "openapi"
    spec: str
    base_url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    include_operations: list[str] | None = None
    exclude_operations: list[str] = Field(default_factory=list)


class HttpEndpoint(BaseModel):
    name: str
    method: str = "GET"
    url: str
    description: str = ""
    query: dict[str, Any] = Field(default_factory=dict)
    body: dict[str, Any] | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    path_params: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _valid_name(cls, value: str) -> str:
        if not TOOL_NAME_RE.match(value):
            raise ValueError(f"invalid endpoint name: {value}")
        return value

    @field_validator("method")
    @classmethod
    def _valid_method(cls, value: str) -> str:
        method = value.upper()
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"}:
            raise ValueError(f"unsupported HTTP method: {value}")
        return method


class HttpConnector(ConnectorBase):
    type: Literal["http"] = "http"
    base_url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    endpoints: list[HttpEndpoint] = Field(default_factory=list)

    @model_validator(mode="after")
    def _require_endpoints(self) -> HttpConnector:
        if not self.endpoints:
            raise ValueError("http connectors require at least one endpoint")
        return self


class CliArg(BaseModel):
    name: str
    type: Literal["string", "integer", "number", "boolean"] = "string"
    required: bool = False
    description: str = ""
    flag: str | None = None
    positional: bool = False


class CliTool(BaseModel):
    name: str
    description: str = ""
    subcommand: list[str] = Field(default_factory=list)
    args: list[CliArg] = Field(default_factory=list)
    mutating: bool = False

    @field_validator("name")
    @classmethod
    def _valid_name(cls, value: str) -> str:
        if not TOOL_NAME_RE.match(value):
            raise ValueError(f"invalid CLI tool name: {value}")
        return value


class CliConnector(ConnectorBase):
    type: Literal["cli"] = "cli"
    command: str
    args: list[str] = Field(default_factory=list)
    cwd: str | None = None
    allowed_subcommands: list[str] = Field(default_factory=list)
    allowed_flags: list[str] = Field(default_factory=list)
    tools: list[CliTool] = Field(default_factory=list)


class WebhookConnector(ConnectorBase):
    type: Literal["webhook"] = "webhook"
    url: str
    method: str = "POST"
    headers: dict[str, str] = Field(default_factory=dict)
    payload_schema: dict[str, Any] = Field(
        default_factory=lambda: {"type": "object", "additionalProperties": True}
    )
    policy: Policy = Policy.CONFIRM_WRITE

    @field_validator("method")
    @classmethod
    def _valid_method(cls, value: str) -> str:
        method = value.upper()
        if method not in {"POST", "PUT", "PATCH"}:
            raise ValueError("webhook method must be POST, PUT, or PATCH")
        return method


class SqliteConnector(ConnectorBase):
    type: Literal["sqlite"] = "sqlite"
    path: str
    allow_write: bool = False


Connector = Annotated[
    McpConnector
    | OpenApiConnector
    | HttpConnector
    | CliConnector
    | WebhookConnector
    | SqliteConnector,
    Field(discriminator="type"),
]


class AnyLinkConfig(BaseModel):
    version: int = 1
    connectors: dict[str, Connector] = Field(default_factory=dict)

    @field_validator("connectors")
    @classmethod
    def _valid_connector_names(cls, value: dict[str, Connector]) -> dict[str, Connector]:
        for name in value:
            if not CONNECTOR_NAME_RE.match(name):
                raise ValueError(
                    f"invalid connector name '{name}': use letters, digits, '_' or '-'"
                )
        return value


class ToolDefinition(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]
    connector: str
    mutating: bool = False
    original_name: str | None = None


WRITE_HTTP_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
