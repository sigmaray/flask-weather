from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db

MAX_ROWS = 500
MAX_SQL_LENGTH = 10_000
DEFAULT_STATEMENT_TIMEOUT_SECONDS = 30
MAX_STATEMENT_TIMEOUT_SECONDS = 300


@dataclass(frozen=True)
class SqlConsoleResult:
    ok: bool
    columns: list[str] | None = None
    rows: list[list[str]] | None = None
    row_count: int | None = None
    message: str | None = None
    error: str | None = None


def sql_result_to_dict(result: SqlConsoleResult) -> dict[str, Any]:
    return {
        "ok": result.ok,
        "columns": result.columns,
        "rows": result.rows,
        "row_count": result.row_count,
        "message": result.message,
        "error": result.error,
    }


def _serialize_cell(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    return str(value)


def statement_timeout_seconds() -> int:
    raw = os.environ.get("SQL_CONSOLE_TIMEOUT_SECONDS", "").strip()
    if not raw:
        return DEFAULT_STATEMENT_TIMEOUT_SECONDS
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_STATEMENT_TIMEOUT_SECONDS
    return max(1, min(value, MAX_STATEMENT_TIMEOUT_SECONDS))


def _apply_statement_timeout() -> None:
    bind = db.session.get_bind()
    if bind.dialect.name != "postgresql":
        return
    seconds = statement_timeout_seconds()
    db.session.execute(text(f"SET LOCAL statement_timeout = '{seconds}s'"))


def execute_sql_query(sql: str) -> SqlConsoleResult:
    query = sql.strip()
    if not query:
        return SqlConsoleResult(ok=False, error="SQL query cannot be empty.")
    if len(query) > MAX_SQL_LENGTH:
        return SqlConsoleResult(
            ok=False,
            error=f"SQL query is too long (max {MAX_SQL_LENGTH} characters).",
        )

    single_statement = query.rstrip().rstrip(";").strip()
    if ";" in single_statement:
        return SqlConsoleResult(ok=False, error="Only a single SQL statement is allowed.")

    try:
        _apply_statement_timeout()
        result = db.session.execute(text(query))
        if result.returns_rows:  # type: ignore[attr-defined]
            columns = [str(column) for column in result.keys()]
            fetched = result.fetchmany(MAX_ROWS + 1)
            truncated = len(fetched) > MAX_ROWS
            if truncated:
                fetched = fetched[:MAX_ROWS]
            rows = [[_serialize_cell(cell) for cell in row] for row in fetched]
            db.session.rollback()
            message = f"Showing first {MAX_ROWS} rows." if truncated else None
            return SqlConsoleResult(
                ok=True,
                columns=columns,
                rows=rows,
                message=message,
            )

        db.session.commit()
        row_count = result.rowcount  # type: ignore[attr-defined]
        if row_count < 0:
            row_count = 0
        return SqlConsoleResult(
            ok=True,
            row_count=row_count,
            message=f"{row_count} row(s) affected.",
        )
    except SQLAlchemyError as exc:
        db.session.rollback()
        return SqlConsoleResult(ok=False, error=str(exc))
