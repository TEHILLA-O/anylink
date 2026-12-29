"""SQLite read-only enforcement and schema inspection."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from anylink.connectors.sqlite import SqliteRuntime, is_write_sql
from anylink.errors import PolicyError
from anylink.models import SqliteConnector


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "app.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE pets (id INTEGER PRIMARY KEY, name TEXT)")
    conn.execute("INSERT INTO pets (name) VALUES ('milo')")
    conn.commit()
    conn.close()
    return path


def test_schema_and_select(db_path: Path) -> None:
    runtime = SqliteRuntime("db", SqliteConnector(path=str(db_path)))
    schema = runtime.call("schema", {}, confirmed=False)
    assert schema["tables"][0]["name"] == "pets"
    result = runtime.call("query", {"sql": "SELECT name FROM pets"}, confirmed=False)
    assert result["rows"][0]["name"] == "milo"


def test_write_sql_detected() -> None:
    assert is_write_sql("INSERT INTO pets(name) VALUES ('x')")
    assert is_write_sql("DELETE FROM pets")
    assert not is_write_sql("SELECT * FROM pets")
    assert not is_write_sql("WITH c AS (SELECT 1) SELECT * FROM c")


def test_writes_blocked_without_opt_in(db_path: Path) -> None:
    runtime = SqliteRuntime("db", SqliteConnector(path=str(db_path), allow_write=False))
    with pytest.raises(PolicyError):
        runtime.call(
            "query",
            {"sql": "INSERT INTO pets(name) VALUES ('nori')"},
            confirmed=True,
        )


def test_writes_allowed_with_opt_in(db_path: Path) -> None:
    runtime = SqliteRuntime(
        "db",
        SqliteConnector(path=str(db_path), allow_write=True, policy="full"),
    )
    runtime.call("query", {"sql": "INSERT INTO pets(name) VALUES ('nori')"}, confirmed=True)
    result = runtime.call("query", {"sql": "SELECT COUNT(*) AS n FROM pets"}, confirmed=False)
    assert result["rows"][0]["n"] == 2
