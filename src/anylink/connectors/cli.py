"""Safe local CLI wrapper. Never uses a shell."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from anylink.errors import ConnectorError, ToolNotFoundError, ValidationError
from anylink.models import CliConnector, CliTool, ToolDefinition
from anylink.policy import enforce_policy
from anylink.schema import object_schema, validate_arguments
from anylink.secrets import redact_text

FORBIDDEN_ARG_CHARS = ("\x00", "\n", "\r")


def _reject_unsafe_token(token: str) -> None:
    if any(char in token for char in FORBIDDEN_ARG_CHARS):
        raise ValidationError("CLI arguments must not contain NUL or newline characters")


def _flag_name(token: str) -> str:
    if token.startswith("--") and "=" in token:
        return token.split("=", 1)[0]
    return token


def cli_tool_schema(tool: CliTool) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    required: list[str] = []
    for arg in tool.args:
        json_type = "boolean" if arg.type == "boolean" else arg.type
        properties[arg.name] = {"type": json_type, "description": arg.description}
        if arg.required:
            required.append(arg.name)
    return object_schema(properties, required=required or None, additional=False)


def generic_run_schema() -> dict[str, Any]:
    return object_schema(
        {
            "args": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Argument vector passed to the allowlisted command",
            }
        },
        required=["args"],
        additional=False,
    )


def build_typed_argv(config: CliConnector, tool: CliTool, arguments: dict[str, Any]) -> list[str]:
    argv = [config.command, *config.args, *tool.subcommand]
    positionals: list[str] = []
    for arg in tool.args:
        if arg.name not in arguments:
            continue
        value = arguments[arg.name]
        if arg.flag:
            if arg.flag not in config.allowed_flags and config.allowed_flags:
                raise ValidationError(f"flag '{arg.flag}' is not allowlisted")
            if arg.type == "boolean":
                if value:
                    argv.append(arg.flag)
            else:
                token = str(value)
                _reject_unsafe_token(token)
                argv.extend([arg.flag, token])
        elif arg.positional or not arg.flag:
            token = str(value)
            _reject_unsafe_token(token)
            if token.startswith("-"):
                raise ValidationError(f"positional argument '{arg.name}' must not look like a flag")
            positionals.append(token)
    argv.extend(positionals)
    return argv


def validate_generic_args(config: CliConnector, args: list[str]) -> list[str]:
    cleaned: list[str] = []
    saw_subcommand = False
    for index, raw in enumerate(args):
        if not isinstance(raw, str):
            raise ValidationError("CLI args must be strings")
        _reject_unsafe_token(raw)
        if raw.startswith("-"):
            flag = _flag_name(raw)
            if config.allowed_flags and flag not in config.allowed_flags:
                raise ValidationError(f"flag '{flag}' is not allowlisted")
            if not config.allowed_flags:
                raise ValidationError("flags are disabled until allowed_flags is set")
            cleaned.append(raw)
            continue
        if (
            not saw_subcommand
            and index == 0
            and config.allowed_subcommands
            and raw not in config.allowed_subcommands
        ):
            raise ValidationError(
                f"subcommand '{raw}' is not allowlisted: {config.allowed_subcommands}"
            )
        if raw in config.allowed_subcommands:
            saw_subcommand = True
        cleaned.append(raw)
    return cleaned


class CliRuntime:
    def __init__(self, name: str, config: CliConnector) -> None:
        self.name = name
        self.config = config
        self._tools = {tool.name: tool for tool in config.tools}

    def list_tools(self) -> list[ToolDefinition]:
        if self.config.tools:
            return [
                ToolDefinition(
                    name=f"{self.name}.{tool.name}",
                    description=tool.description or f"Run {self.config.command} ({tool.name})",
                    input_schema=cli_tool_schema(tool),
                    connector=self.name,
                    mutating=tool.mutating,
                    original_name=tool.name,
                )
                for tool in self.config.tools
            ]
        return [
            ToolDefinition(
                name=f"{self.name}.run",
                description=self.config.description
                or f"Run allowlisted invocations of {self.config.command}",
                input_schema=generic_run_schema(),
                connector=self.name,
                mutating=True,
                original_name="run",
            )
        ]

    def call(self, tool: str, arguments: dict[str, Any], *, confirmed: bool) -> Any:
        if self.config.tools:
            spec = self._tools.get(tool)
            if spec is None:
                raise ToolNotFoundError(f"{self.name}.{tool}")
            mutating = spec.mutating
            schema = cli_tool_schema(spec)
            args = validate_arguments(schema, arguments)
            argv = build_typed_argv(self.config, spec, args)
        else:
            if tool != "run":
                raise ToolNotFoundError(f"{self.name}.{tool}")
            mutating = True
            args = validate_arguments(generic_run_schema(), arguments)
            raw_args = args["args"]
            if not isinstance(raw_args, list):
                raise ValidationError("args must be an array of strings")
            argv = [
                self.config.command,
                *self.config.args,
                *validate_generic_args(self.config, raw_args),
            ]
        enforce_policy(
            self.config.policy,
            mutating=mutating,
            confirmed=confirmed,
            connector=self.name,
            tool=tool,
        )
        return self._execute(argv)

    def _execute(self, argv: list[str]) -> dict[str, Any]:
        cwd = None
        if self.config.cwd:
            cwd_path = Path(self.config.cwd).expanduser()
            if not cwd_path.is_dir():
                raise ConnectorError(f"working directory does not exist: {self.config.cwd}")
            cwd = str(cwd_path)
        try:
            completed = subprocess.run(
                argv,
                check=False,
                capture_output=True,
                text=True,
                timeout=self.config.timeout,
                cwd=cwd,
                shell=False,
                env=os.environ.copy(),
            )
        except FileNotFoundError as exc:
            raise ConnectorError(f"command not found: {self.config.command}") from exc
        except subprocess.TimeoutExpired as exc:
            raise ConnectorError(f"command timed out after {self.config.timeout}s") from exc
        stdout = completed.stdout or ""
        stderr = completed.stderr or ""
        encoded = (stdout + stderr).encode("utf-8")
        if len(encoded) > self.config.max_response_bytes:
            raise ConnectorError("CLI output exceeded max_response_bytes")
        result = {
            "argv": argv,
            "returncode": completed.returncode,
            "stdout": redact_text(stdout),
            "stderr": redact_text(stderr),
        }
        if completed.returncode != 0:
            raise ConnectorError(
                f"command exited {completed.returncode}: {redact_text(stderr or stdout)}"
            )
        return result

    def health(self) -> dict[str, Any]:
        resolved = shutil.which(self.config.command) or (
            self.config.command if Path(self.config.command).exists() else None
        )
        ok = resolved is not None
        return {
            "ok": ok,
            "type": "cli",
            "command": self.config.command,
            "resolved": resolved,
            "detail": "command found" if ok else "command not found on PATH",
        }

    def close(self) -> None:
        return None
