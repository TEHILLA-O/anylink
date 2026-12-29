"""CLI command smoke tests."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from typer.testing import CliRunner

from anylink.cli import app

runner = CliRunner()


def test_init_list_presets(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ANYLINK_CONFIG", str(tmp_path / "anylink.yaml"))
    result = runner.invoke(app, ["init"])
    assert result.exit_code == 0, result.output
    listed = runner.invoke(app, ["list"])
    assert listed.exit_code == 0
    presets = runner.invoke(app, ["presets"])
    assert presets.exit_code == 0
    assert "github-rest" in presets.output


def test_add_sqlite_call_and_export(tmp_path: Path, monkeypatch) -> None:
    db = tmp_path / "app.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE t (v TEXT)")
    conn.execute("INSERT INTO t(v) VALUES ('ok')")
    conn.commit()
    conn.close()
    config = tmp_path / "anylink.yaml"
    monkeypatch.setenv("ANYLINK_CONFIG", str(config))
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init"]).exit_code == 0
    added = runner.invoke(app, ["add", "sqlite", "db", "--path", str(db)])
    assert added.exit_code == 0, added.output
    called = runner.invoke(
        app, ["call", "db.query", "--json", json.dumps({"sql": "SELECT v FROM t"})]
    )
    assert called.exit_code == 0, called.output
    assert "ok" in called.output
    exported = runner.invoke(app, ["export", "--format", "openai-tools"])
    assert exported.exit_code == 0, exported.output
    doctor = runner.invoke(app, ["doctor"])
    assert doctor.exit_code == 0, doctor.output


def test_clients_command() -> None:
    result = runner.invoke(app, ["clients"])
    assert result.exit_code == 0
    assert "cursor" in result.output.lower() or "Cursor" in result.output
