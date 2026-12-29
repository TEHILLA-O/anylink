"""CLI wrapper safety tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from anylink.connectors.cli import CliRuntime, validate_generic_args
from anylink.errors import PolicyError, ValidationError
from anylink.models import CliArg, CliConnector, CliTool


def test_typed_echo_runs_without_shell() -> None:
    runtime = CliRuntime(
        "echoer",
        CliConnector(
            command="echo",
            policy="full",
            tools=[
                CliTool(
                    name="echo",
                    mutating=False,
                    args=[CliArg(name="message", required=True, positional=True)],
                )
            ],
        ),
    )
    result = runtime.call("echo", {"message": "hello-anylink"}, confirmed=False)
    assert result["returncode"] == 0
    assert "hello-anylink" in result["stdout"]
    assert result["argv"][0] == "echo"


def test_rejects_flag_like_positional() -> None:
    runtime = CliRuntime(
        "echoer",
        CliConnector(
            command="echo",
            policy="full",
            tools=[
                CliTool(
                    name="echo",
                    args=[CliArg(name="message", required=True, positional=True)],
                )
            ],
        ),
    )
    with pytest.raises(ValidationError):
        runtime.call("echo", {"message": "--help"}, confirmed=True)


def test_generic_args_reject_unlisted_flags() -> None:
    config = CliConnector(command="echo", allowed_flags=["-n"], policy="full")
    with pytest.raises(ValidationError):
        validate_generic_args(config, ["-rf", "/"])
    assert validate_generic_args(config, ["-n", "ok"]) == ["-n", "ok"]


def test_shell_metacharacters_are_literal(tmp_path: Path) -> None:
    script = tmp_path / "printer.py"
    script.write_text("import sys; print(sys.argv[1])\n", encoding="utf-8")
    runtime = CliRuntime(
        "printer",
        CliConnector(
            command=sys.executable,
            args=[str(script)],
            policy="full",
            tools=[
                CliTool(
                    name="print",
                    args=[CliArg(name="message", required=True, positional=True)],
                )
            ],
        ),
    )
    payload = "hello; rm -rf / && echo pwned"
    result = runtime.call("print", {"message": payload}, confirmed=True)
    assert payload in result["stdout"]
    assert result["argv"][-1] == payload


def test_read_only_blocks_mutating_cli() -> None:
    runtime = CliRuntime(
        "echoer",
        CliConnector(command="echo", policy="read-only"),
    )
    with pytest.raises(PolicyError):
        runtime.call("run", {"args": ["hi"]}, confirmed=True)
