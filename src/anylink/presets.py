"""Built-in starter connector templates."""

from __future__ import annotations

from typing import Any

PRESETS: dict[str, dict[str, Any]] = {
    "github-rest": {
        "description": "GitHub REST API via an OpenAPI-free HTTP connector",
        "connector": {
            "type": "http",
            "description": "GitHub REST helpers",
            "policy": "read-only",
            "headers": {
                "Accept": "application/vnd.github+json",
                "Authorization": "Bearer ${GITHUB_TOKEN}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "anylink",
            },
            "endpoints": [
                {
                    "name": "get_authenticated_user",
                    "method": "GET",
                    "url": "https://api.github.com/user",
                    "description": "Get the authenticated GitHub user",
                },
                {
                    "name": "list_user_repos",
                    "method": "GET",
                    "url": "https://api.github.com/user/repos",
                    "description": "List repositories for the authenticated user",
                    "query": {
                        "per_page": {"type": "integer", "description": "Results per page"},
                        "sort": {"type": "string", "description": "Sort order"},
                    },
                },
                {
                    "name": "get_repo",
                    "method": "GET",
                    "url": "https://api.github.com/repos/{owner}/{repo}",
                    "description": "Get a repository",
                    "path_params": {
                        "owner": {"type": "string"},
                        "repo": {"type": "string"},
                    },
                },
            ],
        },
    },
    "slack-webhook": {
        "description": "Outbound Slack incoming webhook",
        "connector": {
            "type": "webhook",
            "description": "Post a message to Slack",
            "url": "${SLACK_WEBHOOK_URL}",
            "policy": "confirm-write",
            "payload_schema": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Message text"},
                },
                "required": ["text"],
            },
        },
    },
    "sqlite": {
        "description": "Read-only SQLite inspection and query connector",
        "connector": {
            "type": "sqlite",
            "path": "./data.db",
            "allow_write": False,
            "policy": "read-only",
        },
    },
    "local-cli": {
        "description": "Allowlisted local CLI wrapper",
        "connector": {
            "type": "cli",
            "command": "echo",
            "policy": "read-only",
            "allowed_flags": ["-n"],
            "tools": [
                {
                    "name": "echo",
                    "description": "Echo a message with the local echo binary",
                    "mutating": False,
                    "args": [
                        {
                            "name": "message",
                            "type": "string",
                            "required": True,
                            "positional": True,
                            "description": "Text to print",
                        }
                    ],
                }
            ],
        },
    },
    "openapi-spec": {
        "description": "OpenAPI 3.x spec exposed as typed tools",
        "connector": {
            "type": "openapi",
            "spec": "./openapi.yaml",
            "base_url": "https://api.example.com",
            "policy": "read-only",
            "headers": {"Authorization": "Bearer ${API_TOKEN}"},
        },
    },
    "mcp-stdio": {
        "description": "Upstream stdio MCP server",
        "connector": {
            "type": "mcp",
            "transport": "stdio",
            "command": "npx",
            "args": ["-y", "@modelcontextprotocol/server-everything"],
            "policy": "full",
        },
    },
}


def list_presets() -> list[dict[str, str]]:
    return [
        {"name": name, "description": str(item["description"]), "type": item["connector"]["type"]}
        for name, item in PRESETS.items()
    ]


def get_preset(name: str) -> dict[str, Any]:
    if name not in PRESETS:
        known = ", ".join(PRESETS)
        raise KeyError(f"unknown preset '{name}'. Available: {known}")
    return dict(PRESETS[name]["connector"])
