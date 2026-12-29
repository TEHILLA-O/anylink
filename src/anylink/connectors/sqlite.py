"""Read-only-by-default SQLite connector."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

from anylink.errors import ConnectorError, PolicyError, ToolNotFoundError, ValidationError
from anylink.models import SqliteConnector, ToolDefinition
from anylink.policy import enforce_policy
from anylink.schema import object_schema, validate_arguments

WRITE_SQL_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|DETACH|"
    r"VACUUM|REINDEX|GRANT|REVOKE|TRUNCATE|INTO)\b",
    re.IGNORECASE,
)
PRAGMA_WRITE_RE = re.compile(r"\bPRAGMA\b.*=", re.IGNORECASE)
COMMENT_RE = re.compile(r"(--[^\n]*|/\*.*?\*/)", re.DOTALL)


def normalize_sql(sql: str) -> str:
    stripped = COMMENT_RE.sub(" ", sql).strip()
    if stripped.endswith(";"):
        stripped = stripped[:-1].strip()
    if ";" in stripped:
        raise ValidationError("multiple SQL statements are not allowed")
    if not stripped:
        raise ValidationError("SQL query is empty")
    return stripped


def is_write_sql(sql: str) -> bool:
    normalized = normalize_sql(sql)
    if WRITE_SQL_RE.search(normalized):
        return True
    return bool(PRAGMA_WRITE_RE.search(normalized))


class SqliteRuntime:
    def __init__(self, name: str, config: SqliteConnector) -> None:
        self.name = name
        self.config = config

    def _db_path(self) -> Path:
        path = Path(self.config.path).expanduser()
        if not path.is_file():
            raise ConnectorError(f"SQLite database not found: {path}")
        return path

    def _connect(self, *, write: bool) -> sqlite3.Connection:
        path = self._db_path()
        if write:
            if not self.config.allow_write:
                raise PolicyError(
                    f"{self.name} is read-only; set allow_write: true to permit writes"
                )
            conn = sqlite3.connect(str(path), timeout=self.config.timeout)
        else:
            uri = path.resolve().as_uri() + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=self.config.timeout)
        conn.row_factory = sqlite3.Row
        return conn

    def list_tools(self) -> list[ToolDefinition]:
        tools = [
            ToolDefinition(
                name=f"{self.name}.schema",
                description=f"Inspect tables and columns in SQLite database {self.config.path}",
                input_schema=object_schema({}, additional=False),
                connector=self.name,
                mutating=False,
                original_name="schema",
            ),
            ToolDefinition(
                name=f"{self.name}.query",
                description=(
                    "Run a SQL query. Writes require allow_write and a write-capable policy."
                ),
                input_schema=object_schema(
                    {
                        "sql": {"type": "string", "description": "Single SQL statement"},
                        "params": {
                            "type": "array",
                            "items": {},
                            "description": "Optional positional query parameters",
                        },
                    },
                    required=["sql"],
                    additional=False,
                ),
                connector=self.name,
                mutating=False,
                original_name="query",
            ),
        ]
        return tools

    def call(self, tool: str, arguments: dict[str, Any], *, confirmed: bool) -> Any:
        if tool == "schema":
            validate_arguments(object_schema({}, additional=False), arguments)
            return self._schema()
        if tool == "query":
            schema = self.list_tools()[1].input_schema
            args = validate_arguments(schema, arguments)
            sql = str(args["sql"])
            params = args.get("params") or []
            if not isinstance(params, list):
                raise ValidationError("params must be an array")
            write = is_write_sql(sql)
            if write and not self.config.allow_write:
                raise PolicyError(
                    f"{self.name}.query blocked a write statement; enable allow_write to opt in"
                )
            enforce_policy(
                self.config.policy,
                mutating=write,
                confirmed=confirmed,
                connector=self.name,
                tool=tool,
            )
            return self._query(sql, params, write=write)
        raise ToolNotFoundError(f"{self.name}.{tool}")

    def _schema(self) -> dict[str, Any]:
        conn = self._connect(write=False)
        try:
            tables = conn.execute(
                "SELECT name, type, sql FROM sqlite_master "
                "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' "
                "ORDER BY name"
            ).fetchall()
            result: list[dict[str, Any]] = []
            for table in tables:
                ident = self._quote_ident(table["name"])
                columns = conn.execute(f"PRAGMA table_info({ident})").fetchall()
                result.append(
                    {
                        "name": table["name"],
                        "type": table["type"],
                        "sql": table["sql"],
                        "columns": [dict(col) for col in columns],
                    }
                )
            return {"tables": result}
        finally:
            conn.close()

    def _quote_ident(self, name: str) -> str:
        return '"' + name.replace('"', '""') + '"'

    def _query(self, sql: str, params: list[Any], *, write: bool) -> dict[str, Any]:
        normalized = normalize_sql(sql)
        conn = self._connect(write=write)
        try:
            cursor = conn.execute(normalized, params)
            if write:
                conn.commit()
                return {"rowcount": cursor.rowcount, "rows": []}
            rows = cursor.fetchmany(1000)
            payload = [dict(row) for row in rows]
            encoded = str(payload).encode("utf-8")
            if len(encoded) > self.config.max_response_bytes:
                raise ConnectorError("query result exceeded max_response_bytes")
            return {"rowcount": len(payload), "rows": payload}
        except sqlite3.Error as exc:
            raise ConnectorError(f"SQLite error: {exc}") from exc
        finally:
            conn.close()

    def health(self) -> dict[str, Any]:
        try:
            path = self._db_path()
            conn = self._connect(write=False)
            conn.execute("SELECT 1")
            conn.close()
        except (ConnectorError, sqlite3.Error, PolicyError) as exc:
            return {"ok": False, "type": "sqlite", "detail": str(exc)}
        return {
            "ok": True,
            "type": "sqlite",
            "path": str(path),
            "allow_write": self.config.allow_write,
            "detail": (
                "database opened read-only" if not self.config.allow_write else "database opened"
            ),
        }

    def close(self) -> None:
        return None
