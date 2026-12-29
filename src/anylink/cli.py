"""AnyLink command-line interface."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, NoReturn

import typer
import yaml
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table

from anylink.catalog import Catalog
from anylink.clients import CLIENTS, detect_clients
from anylink.config import (
    init_config,
    load_config,
    parse_config,
    remove_connector,
    resolve_config_path,
    save_config,
    upsert_connector,
    user_config_path,
)
from anylink.doctor import run_doctor
from anylink.errors import AnyLinkError, ConfigError
from anylink.export import export_tools
from anylink.mcp_server import serve_http, serve_stdio
from anylink.models import AnyLinkConfig, Connector
from anylink.presets import get_preset, list_presets
from anylink.secrets import redact_obj, redact_text
from anylink.sync import apply_sync, is_synced, plan_sync
from anylink.version import __version__

app = typer.Typer(
    name="anylink",
    help="Connect any AI agent or model to any tool, API, MCP server, CLI, webhook, or database.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console(stderr=False)
err_console = Console(stderr=True)

ConfigOption = Path | None


def _fail(message: str, code: int = 1) -> NoReturn:
    err_console.print(f"[red]error:[/red] {redact_text(message)}")
    raise typer.Exit(code)


def _load(config: Path | None) -> tuple[AnyLinkConfig, Path]:
    try:
        return load_config(config)
    except ConfigError as exc:
        _fail(str(exc))
        raise


def _print_json(data: Any) -> None:
    console.print_json(data=redact_obj(data) if isinstance(data, (dict, list)) else data)


def _version_callback(value: bool) -> None:
    if value:
        console.print(__version__)
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        help="Show version and exit.",
        callback=_version_callback,
        is_eager=True,
    ),
) -> None:
    """AnyLink universal connector CLI."""
    _ = version


@app.command()
def init(
    local: bool = typer.Option(
        False, "--local", help="Create ./anylink.yaml instead of user config."
    ),
    force: bool = typer.Option(False, "--force", help="Overwrite an existing config."),
    config: ConfigOption = typer.Option(None, "--config", help="Explicit config path."),
) -> None:
    """Create a starter AnyLink registry."""
    if config is not None:
        path = config
    elif local:
        path = Path.cwd() / "anylink.yaml"
    elif os.environ.get("ANYLINK_CONFIG"):
        path = Path(os.environ["ANYLINK_CONFIG"])
    else:
        path = user_config_path()
    try:
        init_config(path, force=force)
    except ConfigError as exc:
        _fail(str(exc))
    console.print(f"[green]Initialized[/green] {path}")


@app.command("presets")
def presets_cmd() -> None:
    """List built-in starter connector templates."""
    table = Table(title="AnyLink presets")
    table.add_column("Name")
    table.add_column("Type")
    table.add_column("Description")
    for item in list_presets():
        table.add_row(item["name"], item["type"], item["description"])
    console.print(table)
    console.print("Add one with: [bold]anylink add <type> <name> --preset <preset>[/bold]")


def _connector_from_mapping(data: dict[str, Any]) -> Connector:
    parsed = parse_config({"version": 1, "connectors": {"tmp": data}})
    return parsed.connectors["tmp"]


@app.command()
def add(
    connector_type: str = typer.Argument(..., help="mcp | openapi | http | cli | webhook | sqlite"),
    name: str = typer.Argument(..., help="Connector name used in namespaced tools."),
    preset: str | None = typer.Option(None, "--preset", help="Start from a built-in preset."),
    spec: str | None = typer.Option(None, "--spec", help="OpenAPI file path or URL."),
    url: str | None = typer.Option(None, "--url", help="HTTP, webhook, or MCP URL."),
    base_url: str | None = typer.Option(None, "--base-url", help="Base URL for OpenAPI/HTTP."),
    command: str | None = typer.Option(None, "--command", help="CLI or MCP stdio command."),
    arg: list[str] | None = typer.Option(None, "--arg", help="Repeatable MCP/CLI process args."),
    transport: str = typer.Option("stdio", "--transport", help="MCP transport: stdio|http|sse."),
    method: str = typer.Option("GET", "--method", help="HTTP method for ad-hoc endpoints."),
    path: str | None = typer.Option(None, "--path", help="SQLite database path."),
    header: list[str] | None = typer.Option(
        None, "--header", help="Repeatable Header: Value entries. Use ${ENV_VAR} for secrets."
    ),
    policy: str | None = typer.Option(None, "--policy", help="read-only|confirm-write|full"),
    allow_write: bool = typer.Option(False, "--allow-write", help="Opt in to SQLite writes."),
    allow_private_network: bool = typer.Option(
        False, "--allow-private-network", help="Permit RFC1918 and loopback destinations."
    ),
    endpoint_name: str = typer.Option(
        "request", "--endpoint-name", help="HTTP endpoint tool name."
    ),
    config: ConfigOption = typer.Option(None, "--config", help="Explicit config path."),
) -> None:
    """Register a connector in the AnyLink registry."""
    cfg, cfg_path = _ensure_config(config)
    headers = _parse_headers(header or [])
    try:
        if preset:
            data = get_preset(preset)
        else:
            data = _build_connector_data(
                connector_type=connector_type,
                spec=spec,
                url=url,
                base_url=base_url,
                command=command,
                args=arg or [],
                transport=transport,
                method=method,
                path=path,
                headers=headers,
                allow_write=allow_write,
                endpoint_name=endpoint_name,
            )
        data["type"] = data.get("type") or connector_type
        if policy:
            data["policy"] = policy
        if allow_private_network:
            data["allow_private_network"] = True
        if headers and "headers" not in data:
            data["headers"] = headers
        connector = _connector_from_mapping(data)
        cfg = upsert_connector(cfg, name, connector)
        save_config(cfg, cfg_path)
    except (AnyLinkError, KeyError, ValueError) as exc:
        _fail(str(exc))
    console.print(
        f"[green]Added[/green] {connector_type} connector [bold]{name}[/bold] → {cfg_path}"
    )


def _ensure_config(config: Path | None) -> tuple[AnyLinkConfig, Path]:
    path = resolve_config_path(config)
    if not path.is_file():
        init_config(path)
    return load_config(path)


def _parse_headers(items: list[str]) -> dict[str, str]:
    headers: dict[str, str] = {}
    for item in items:
        if ":" not in item:
            raise ValueError(f"header must be 'Name: Value', got {item}")
        key, value = item.split(":", 1)
        headers[key.strip()] = value.strip()
    return headers


def _build_connector_data(
    *,
    connector_type: str,
    spec: str | None,
    url: str | None,
    base_url: str | None,
    command: str | None,
    args: list[str],
    transport: str,
    method: str,
    path: str | None,
    headers: dict[str, str],
    allow_write: bool,
    endpoint_name: str,
) -> dict[str, Any]:
    kind = connector_type.lower()
    if kind == "mcp":
        payload: dict[str, Any] = {"type": "mcp", "transport": transport, "policy": "full"}
        if transport == "stdio":
            if not command:
                raise ValueError("mcp stdio connectors require --command")
            payload["command"] = command
            payload["args"] = args
        else:
            if not url:
                raise ValueError("mcp http/sse connectors require --url")
            payload["url"] = url
            if headers:
                payload["headers"] = headers
        return payload
    if kind == "openapi":
        if not spec:
            raise ValueError("openapi connectors require --spec")
        payload = {"type": "openapi", "spec": spec, "policy": "read-only"}
        if base_url:
            payload["base_url"] = base_url
        if headers:
            payload["headers"] = headers
        return payload
    if kind == "http":
        if not url:
            raise ValueError("http connectors require --url")
        payload = {
            "type": "http",
            "policy": "read-only" if method.upper() == "GET" else "confirm-write",
            "endpoints": [
                {
                    "name": endpoint_name,
                    "method": method.upper(),
                    "url": url,
                    "description": f"{method.upper()} {url}",
                }
            ],
        }
        if base_url:
            payload["base_url"] = base_url
        if headers:
            payload["headers"] = headers
        return payload
    if kind == "cli":
        if not command:
            raise ValueError("cli connectors require --command")
        return {
            "type": "cli",
            "command": command,
            "policy": "confirm-write",
            "allowed_flags": [],
            "allowed_subcommands": args,
        }
    if kind == "webhook":
        if not url:
            raise ValueError("webhook connectors require --url")
        payload = {"type": "webhook", "url": url, "policy": "confirm-write"}
        if headers:
            payload["headers"] = headers
        return payload
    if kind == "sqlite":
        if not path:
            raise ValueError("sqlite connectors require --path")
        return {
            "type": "sqlite",
            "path": path,
            "allow_write": allow_write,
            "policy": "full" if allow_write else "read-only",
        }
    raise ValueError("type must be one of: mcp, openapi, http, cli, webhook, sqlite")


@app.command("list")
def list_cmd(
    config: ConfigOption = typer.Option(None, "--config"),
    tools: bool = typer.Option(False, "--tools", help="Also list namespaced tools."),
) -> None:
    """List registered connectors."""
    cfg, path = _load(config)
    table = Table(title=f"Connectors ({path})")
    table.add_column("Name")
    table.add_column("Type")
    table.add_column("Enabled")
    table.add_column("Policy")
    table.add_column("Summary")
    for name, connector in cfg.connectors.items():
        table.add_row(
            name,
            connector.type,
            "yes" if connector.enabled else "no",
            connector.policy.value,
            connector.description or "",
        )
    console.print(table)
    if tools:
        catalog = Catalog(cfg)
        try:
            tool_table = Table(title="Tools")
            tool_table.add_column("Tool")
            tool_table.add_column("Mutating")
            tool_table.add_column("Description")
            for tool in catalog.list_tools():
                tool_table.add_row(tool.name, "yes" if tool.mutating else "no", tool.description)
            console.print(tool_table)
        except AnyLinkError as exc:
            _fail(str(exc))
        finally:
            catalog.close()


@app.command()
def inspect(
    name: str = typer.Argument(...),
    config: ConfigOption = typer.Option(None, "--config"),
) -> None:
    """Show a connector definition and its tools."""
    cfg, _ = _load(config)
    connector = cfg.connectors.get(name)
    if connector is None:
        _fail(f"unknown connector: {name}")
    dumped = redact_obj(connector.model_dump(mode="json"))
    console.print(Panel(Syntax(yaml.safe_dump(dumped, sort_keys=False), "yaml"), title=name))
    catalog = Catalog(cfg)
    try:
        for tool in catalog.runtime(name).list_tools():
            console.print(f"[bold]{tool.name}[/bold] — {tool.description}")
    except AnyLinkError as exc:
        err_console.print(f"[yellow]tools unavailable:[/yellow] {redact_text(str(exc))}")
    finally:
        catalog.close()


@app.command()
def remove(
    name: str = typer.Argument(...),
    config: ConfigOption = typer.Option(None, "--config"),
) -> None:
    """Remove a connector from the registry."""
    cfg, path = _load(config)
    try:
        cfg = remove_connector(cfg, name)
        save_config(cfg, path)
    except AnyLinkError as exc:
        _fail(str(exc))
    console.print(f"[green]Removed[/green] {name}")


@app.command()
def test(
    connector: str | None = typer.Argument(None),
    config: ConfigOption = typer.Option(None, "--config"),
) -> None:
    """Validate connectors and run health checks."""
    cfg, _ = _load(config)
    names = [connector] if connector else list(cfg.connectors)
    if connector and connector not in cfg.connectors:
        _fail(f"unknown connector: {connector}")
    catalog = Catalog(cfg)
    failed = False
    try:
        table = Table(title="Connector health")
        table.add_column("Connector")
        table.add_column("Status")
        table.add_column("Detail")
        for name in names:
            try:
                health = catalog.health(name)
                ok = bool(health.get("ok"))
                failed = failed or not ok
                table.add_row(name, "ok" if ok else "fail", redact_text(str(health.get("detail"))))
            except AnyLinkError as exc:
                failed = True
                table.add_row(name, "fail", redact_text(str(exc)))
        console.print(table)
    finally:
        catalog.close()
    if failed:
        raise typer.Exit(1)


@app.command()
def call(
    tool: str = typer.Argument(..., help="Namespaced tool, e.g. github.get_repo"),
    json_args: str = typer.Option("{}", "--json", help="JSON object of tool arguments."),
    yes: bool = typer.Option(False, "--yes", help="Confirm write operations."),
    config: ConfigOption = typer.Option(None, "--config"),
) -> None:
    """Invoke a registered tool from the terminal."""
    cfg, _ = _load(config)
    try:
        arguments = json.loads(json_args)
    except json.JSONDecodeError as exc:
        _fail(f"invalid --json: {exc}")
    if not isinstance(arguments, dict):
        _fail("--json must be a JSON object")
    catalog = Catalog(cfg)
    try:
        result = catalog.call(tool, arguments, confirmed=yes)
    except AnyLinkError as exc:
        _fail(str(exc))
    finally:
        catalog.close()
    if isinstance(result, (dict, list)):
        _print_json(result)
    else:
        console.print(result)


@app.command()
def doctor(
    config: ConfigOption = typer.Option(None, "--config"),
) -> None:
    """Check config, secrets, connectors, policies, and client sync status."""
    report = run_doctor(config)
    table = Table(title="AnyLink doctor")
    table.add_column("Check")
    table.add_column("Status")
    table.add_column("Detail")
    for check in report["checks"]:
        table.add_row(
            str(check["name"]),
            "ok" if check["ok"] else "fail",
            redact_text(str(check["detail"])),
        )
    console.print(table)
    if not report["ok"]:
        raise typer.Exit(1)


@app.command()
def serve(
    transport: str = typer.Option("stdio", "--transport", help="stdio or http"),
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8765, "--port"),
    config: ConfigOption = typer.Option(None, "--config"),
) -> None:
    """Run the unified local MCP bridge."""
    cfg, _ = _load(config)
    if transport == "stdio":
        serve_stdio(cfg)
        return
    if transport == "http":
        serve_http(cfg, host, port)
        return
    _fail("transport must be stdio or http")


@app.command("clients")
def clients_cmd() -> None:
    """Detect installed AI clients and MCP config paths."""
    table = Table(title="AI clients")
    table.add_column("ID")
    table.add_column("Name")
    table.add_column("Installed")
    table.add_column("Config")
    table.add_column("Synced")
    for item in detect_clients():
        synced = is_synced(str(item["id"])) if item["config_exists"] else False
        table.add_row(
            str(item["id"]),
            str(item["name"]),
            "yes" if item["installed"] else "no",
            str(item["config_path"]),
            "yes" if synced else "no",
        )
    console.print(table)
    return None


@app.command()
def sync(
    client: list[str] | None = typer.Option(
        None, "--client", help="Client id to sync. Repeatable. Defaults to installed clients."
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview diffs without writing."),
    all_clients: bool = typer.Option(
        False, "--all", help="Sync every known client, even if undetected."
    ),
) -> None:
    """Wire AnyLink's MCP server into AI client configs."""
    detected = detect_clients()
    if client:
        targets = client
    elif all_clients:
        targets = [spec.id for spec in CLIENTS]
    else:
        targets = [
            str(item["id"]) for item in detected if item["installed"] or item["config_exists"]
        ]
        if not targets:
            _fail("no AI clients detected; pass --client <id> or --all")
    for client_id in targets:
        try:
            plan = plan_sync(client_id)
        except (KeyError, ConfigError, json.JSONDecodeError) as exc:
            _fail(str(exc))
        console.print(f"[bold]{client_id}[/bold] → {plan.path}")
        if plan.diff:
            console.print(Syntax(plan.diff, "diff"))
        else:
            console.print("  already up to date")
        if dry_run:
            console.print("  dry-run: no files written")
            continue
        apply_sync(plan, dry_run=False)
        if plan.backup_path:
            console.print(f"  backup: {plan.backup_path}")
        if plan.changed:
            console.print("  [green]updated[/green]")


@app.command("export")
def export_cmd(
    fmt: str = typer.Option(
        "mcp-json",
        "--format",
        help="mcp-json | openai-tools | anthropic-tools",
    ),
    output: Path | None = typer.Option(None, "--output", "-o"),
    config: ConfigOption = typer.Option(None, "--config"),
) -> None:
    """Export every registered tool definition for LLM SDKs."""
    if fmt not in {"mcp-json", "openai-tools", "anthropic-tools"}:
        _fail("format must be mcp-json, openai-tools, or anthropic-tools")
    cfg, _ = _load(config)
    try:
        payload = export_tools(cfg, fmt)  # type: ignore[arg-type]
    except AnyLinkError as exc:
        _fail(str(exc))
    text = json.dumps(payload, indent=2)
    if output:
        output.write_text(text + "\n", encoding="utf-8")
        console.print(f"[green]Wrote[/green] {output}")
    else:
        console.print_json(text)
