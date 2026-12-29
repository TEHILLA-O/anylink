# AnyLink

**Connect any AI coding agent or model to any tool, API, MCP server, local CLI, webhook, or database.**

AnyLink is a production-grade, open-source CLI that gives you one registry, one client-config syncer, and one local MCP bridge. Register connectors once, then expose them to Cursor, Claude Code, Codex, Gemini CLI, VS Code, Zed, Cline, Continue, Windsurf, or any LLM SDK that speaks OpenAI tools, Anthropic tools, or MCP.

```bash
uv tool install anylink
# or: pipx install anylink
# or: pip install anylink
```

## Quickstart

```bash
anylink init
anylink add sqlite appdb --path ./app.db
anylink add openapi pets --spec ./openapi.yaml --base-url https://api.example.com \
  --header "Authorization: Bearer ${API_TOKEN}"
anylink list --tools
anylink call appdb.query --json '{"sql":"SELECT name FROM sqlite_master"}'
anylink export --format openai-tools
anylink sync --dry-run
anylink serve
```

`anylink serve` speaks MCP over stdio by default. Point every AI client at that single process and it sees a unified, namespaced tool catalog (`<connector>.<tool>`).

## Architecture

```
 AI clients / LLM SDKs
   Cursor · Claude · Codex · Gemini · VS Code · Zed · Ollama · vLLM
                         │
                         ▼
              anylink sync / anylink export
                         │
                         ▼
                 ┌───────────────┐
                 │ anylink serve │  local MCP bridge
                 └───────┬───────┘
                         │
        ┌────────────────┼────────────────┬──────────────┐
        ▼                ▼                ▼              ▼
   MCP servers     OpenAPI / HTTP     CLI / webhook    SQLite
   stdio/http/sse  typed operations   allowlisted      read-only SQL
```

Configuration lives in project-local `anylink.yaml` when present, otherwise `~/.config/anylink/config.yaml`. Override with `--config` or `ANYLINK_CONFIG`.

## Connector types

| Type | What it links | Notes |
| --- | --- | --- |
| `mcp` | Upstream MCP servers | stdio, Streamable HTTP, and SSE |
| `openapi` | OpenAPI 3.x YAML/JSON files or URLs | Operations become typed tools |
| `http` | Ad-hoc REST endpoints | Path, query, and JSON body schemas |
| `cli` | Local binaries and scripts | Argument arrays only; never `shell=True` |
| `webhook` | Outbound HTTP actions | JSON payload schema + confirm-write default |
| `sqlite` | Local SQLite files | Read-only unless `allow_write: true` |

### Examples

```yaml
version: 1
connectors:
  github:
    type: http
    policy: read-only
    headers:
      Authorization: Bearer ${GITHUB_TOKEN}
      Accept: application/vnd.github+json
    endpoints:
      - name: get_repo
        method: GET
        url: https://api.github.com/repos/{owner}/{repo}

  slack:
    type: webhook
    url: ${SLACK_WEBHOOK_URL}
    policy: confirm-write
    payload_schema:
      type: object
      required: [text]
      properties:
        text: { type: string }

  search:
    type: cli
    command: rg
    policy: read-only
    allowed_flags: ["--json", "-n"]
    tools:
      - name: find
        mutating: false
        args:
          - { name: pattern, required: true, positional: true }

  everything:
    type: mcp
    transport: stdio
    command: npx
    args: ["-y", "@modelcontextprotocol/server-everything"]
    policy: full
```

Starter templates: `anylink presets`.

## CLI commands

| Command | Purpose |
| --- | --- |
| `anylink init` | Create a registry (`--local` for `./anylink.yaml`) |
| `anylink presets` | List built-in connector templates |
| `anylink add <type> <name>` | Register a connector |
| `anylink list` / `inspect` / `remove` | Manage the registry |
| `anylink test [connector]` | Health-check connectors |
| `anylink call <connector>.<tool> --json '{...}'` | Invoke a tool from the terminal |
| `anylink doctor` | Config, secrets, reachability, policy, and sync checks |
| `anylink serve` | Unified MCP bridge (`--transport http --host 127.0.0.1 --port 8765`) |
| `anylink clients` | Detect installed AI clients and config paths |
| `anylink sync` | Write the AnyLink MCP entry (`--dry-run`, timestamped `.bak`) |
| `anylink export --format mcp-json\|openai-tools\|anthropic-tools` | Emit tool schemas for any LLM SDK |

## Supported AI clients

| Client | Typical config | Root key |
| --- | --- | --- |
| Cursor | `~/.cursor/mcp.json` | `mcpServers` |
| Claude Code | `~/.claude.json` | `mcpServers` |
| Claude Desktop | `claude_desktop_config.json` | `mcpServers` |
| OpenAI Codex CLI | `~/.codex/config.toml` | `mcp_servers` |
| Windsurf | `~/.codeium/windsurf/mcp_config.json` | `mcpServers` |
| VS Code / GitHub Copilot | `mcp.json` | `servers` |
| Gemini CLI | `~/.gemini/settings.json` | `mcpServers` |
| Zed | `settings.json` | `context_servers` |
| Cline | `cline_mcp_settings.json` | `mcpServers` |
| Continue | `~/.continue/config.yaml` | `mcpServers` |

`anylink sync` detects Linux, macOS, and Windows paths, previews a diff, and writes a timestamped backup before editing.

## Security model

- **No plaintext secrets on disk.** Headers, URLs, and tokens must use `${ENV_VAR}` references. Config writes reject obvious hardcoded API keys. Logs, errors, and `doctor` redact secret-looking values.
- **SSRF protection.** Outbound HTTP blocks link-local and cloud metadata ranges, including `169.254.169.254`. Loopback, `::1`, and RFC1918 addresses are blocked unless the connector sets `allow_private_network: true`.
- **Safety tiers.** Each connector has `policy: read-only | confirm-write | full`. Writes need `--yes` on the CLI or `_confirm: true` in MCP arguments when confirmation is required.
- **Safe CLI execution.** Commands run as argument arrays with schema validation, allowlisted flags/subcommands, timeouts, and working-directory controls.
- **SQLite writes are opt-in.** Query mode opens the database read-only until `allow_write: true`.
- **Timeouts and response caps.** Every connector honors `timeout` and `max_response_bytes`.

## Development

```bash
python -m pip install -e ".[dev]"
ruff check .
ruff format --check .
mypy src/anylink
pytest
```

## License

MIT. See [LICENSE](LICENSE).
