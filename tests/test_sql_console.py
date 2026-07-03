from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask

from app.extensions import db
from app.models import City
from app.services.sql_console import (
    DEFAULT_STATEMENT_TIMEOUT_SECONDS,
    execute_sql_query,
    sql_result_to_dict,
    statement_timeout_seconds,
)


def _postgres_available() -> bool:
    database_url = os.environ.get("DATABASE_URL", "")
    if "postgresql" not in database_url:
        return False
    try:
        from sqlalchemy import create_engine

        engine = create_engine(database_url)
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
        engine.dispose()
        return True
    except Exception:
        return False


def test_execute_sql_query_select(app: Flask) -> None:
    with app.app_context():
        db.session.add(City(name="Paris", country="France"))
        db.session.commit()

        result = execute_sql_query("SELECT name, country FROM cities ORDER BY name")

    assert result.ok is True
    assert result.columns == ["name", "country"]
    assert result.rows == [["Paris", "France"]]


def test_execute_sql_query_empty_input(app: Flask) -> None:
    with app.app_context():
        result = execute_sql_query("   ")

    assert result.ok is False
    assert result.error == "SQL query cannot be empty."


def test_execute_sql_query_rejects_multiple_statements(app: Flask) -> None:
    with app.app_context():
        result = execute_sql_query("SELECT 1; SELECT 2")

    assert result.ok is False
    assert result.error == "Only a single SQL statement is allowed."


def test_execute_sql_query_invalid_sql(app: Flask) -> None:
    with app.app_context():
        result = execute_sql_query("SELECT FROM broken_table")

    assert result.ok is False
    assert result.error is not None


def test_execute_sql_query_write_statement(app: Flask) -> None:
    with app.app_context():
        result = execute_sql_query(
            "INSERT INTO cities (name, country, created_at) "
            "VALUES ('Oslo', 'Norway', CURRENT_TIMESTAMP)"
        )

        assert result.ok is True
        assert result.row_count == 1
        assert result.message == "1 row(s) affected."
        assert City.query.filter_by(name="Oslo").count() == 1


def test_execute_sql_query_truncates_large_result_sets(app: Flask) -> None:
    with app.app_context():
        for index in range(505):
            db.session.add(City(name=f"City {index}", country="Testland"))
        db.session.commit()

        result = execute_sql_query("SELECT name FROM cities ORDER BY id")

    assert result.ok is True
    assert result.rows is not None
    assert len(result.rows) == 500
    assert result.message == "Showing first 500 rows."


def test_sql_result_to_dict() -> None:
    from app.services.sql_console import SqlConsoleResult

    payload = sql_result_to_dict(
        SqlConsoleResult(
            ok=True,
            columns=["id"],
            rows=[["1"]],
            message="done",
        )
    )
    assert payload == {
        "ok": True,
        "columns": ["id"],
        "rows": [["1"]],
        "row_count": None,
        "message": "done",
        "error": None,
    }


def test_statement_timeout_seconds_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SQL_CONSOLE_TIMEOUT_SECONDS", raising=False)
    assert statement_timeout_seconds() == DEFAULT_STATEMENT_TIMEOUT_SECONDS


def test_statement_timeout_seconds_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SQL_CONSOLE_TIMEOUT_SECONDS", "45")
    assert statement_timeout_seconds() == 45


def test_statement_timeout_seconds_clamps_invalid_and_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SQL_CONSOLE_TIMEOUT_SECONDS", "not-a-number")
    assert statement_timeout_seconds() == DEFAULT_STATEMENT_TIMEOUT_SECONDS

    monkeypatch.setenv("SQL_CONSOLE_TIMEOUT_SECONDS", "0")
    assert statement_timeout_seconds() == 1

    monkeypatch.setenv("SQL_CONSOLE_TIMEOUT_SECONDS", "9999")
    assert statement_timeout_seconds() == 300


def test_apply_statement_timeout_on_postgresql(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SQL_CONSOLE_TIMEOUT_SECONDS", "15")

    with app.app_context():
        mock_bind = MagicMock()
        mock_bind.dialect.name = "postgresql"
        mock_result = MagicMock()
        mock_result.returns_rows = True
        mock_result.keys.return_value = ["value"]
        mock_result.fetchmany.return_value = [[1]]

        with (
            patch.object(db.session, "get_bind", return_value=mock_bind),
            patch.object(db.session, "execute", return_value=mock_result) as mock_execute,
        ):
            result = execute_sql_query("SELECT 1 AS value")

    assert result.ok is True
    timeout_call = mock_execute.call_args_list[0]
    assert "SET LOCAL statement_timeout = '15s'" in str(timeout_call.args[0])


@pytest.mark.skipif(not _postgres_available(), reason="requires reachable PostgreSQL")
def test_execute_sql_query_times_out_on_postgresql(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import create_app

    monkeypatch.setenv("SQL_CONSOLE_TIMEOUT_SECONDS", "1")
    application = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": os.environ["DATABASE_URL"],
            "WTF_CSRF_ENABLED": False,
            "SECRET_KEY": "test-secret",
        }
    )

    with application.app_context():
        db.create_all()
        try:
            result = execute_sql_query("SELECT pg_sleep(5)")
        finally:
            db.session.remove()
            db.drop_all()

    assert result.ok is False
    assert result.error is not None
    assert "timeout" in result.error.lower() or "cancel" in result.error.lower()
