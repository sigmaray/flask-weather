from __future__ import annotations

import json
import traceback
import xml.dom.minidom
from datetime import UTC, datetime
from typing import Any, cast

import requests
from sqlalchemy import delete, select

from app.extensions import db
from app.models import AppErrorLog, WeatherApiRequestLog

_MAX_REQUESTS = 100
_MAX_ERRORS = 100


def _header_dict(headers: Any) -> dict[str, str]:
    if headers is None:
        return {}
    return {str(key): str(value) for key, value in headers.items()}


def _prune[M: WeatherApiRequestLog | AppErrorLog](model: type[M], limit: int) -> None:
    excess = model.query.count() - limit
    if excess <= 0:
        return
    oldest_ids = (
        db.session.execute(
            select(model.id).order_by(model.timestamp.asc()).limit(excess)
        )
        .scalars()
        .all()
    )
    if oldest_ids:
        db.session.execute(delete(model).where(model.id.in_(oldest_ids)))


def format_http_body(body: str, headers: dict[str, str] | None = None) -> str:
    if not body:
        return body

    content_type = ""
    if headers:
        content_type = headers.get("Content-Type", "").lower()

    stripped = body.strip()

    if "json" in content_type or stripped.startswith(("{", "[")):
        try:
            parsed = json.loads(stripped)
            return json.dumps(parsed, indent=2, ensure_ascii=False)
        except (json.JSONDecodeError, TypeError, ValueError):
            pass

    if "xml" in content_type or stripped.startswith("<?xml"):
        try:
            dom = xml.dom.minidom.parseString(stripped)
            return dom.toprettyxml(indent="  ")
        except Exception:
            pass

    return body


def log_weather_api_request(
    *,
    method: str,
    url: str,
    client_headers: dict[str, str],
    server_headers: dict[str, str],
    response_body: str,
    status_code: int | None,
) -> None:
    entry = WeatherApiRequestLog(
        timestamp=datetime.now(UTC).replace(tzinfo=None),
        method=method,
        url=url,
        client_headers=client_headers,
        server_headers=server_headers,
        response_body=response_body,
        status_code=status_code,
    )
    db.session.add(entry)
    db.session.commit()
    _prune(WeatherApiRequestLog, _MAX_REQUESTS)
    db.session.commit()


def log_weather_api_request_from_response(response: requests.Response) -> None:
    log_weather_api_request(
        method=response.request.method or "GET",
        url=response.url,
        client_headers=_header_dict(response.request.headers),
        server_headers=_header_dict(response.headers),
        response_body=response.text,
        status_code=response.status_code,
    )


def log_weather_api_request_failed(
    *,
    method: str,
    url: str,
    client_headers: dict[str, str],
    error_message: str,
) -> None:
    log_weather_api_request(
        method=method,
        url=url,
        client_headers=client_headers,
        server_headers={},
        response_body=error_message,
        status_code=None,
    )


def weather_api_get(url: str, params: dict[str, Any], timeout: int = 15) -> requests.Response:
    prepared_headers: dict[str, str] = {}
    try:
        response = requests.get(url, params=params, timeout=timeout)
        log_weather_api_request_from_response(response)
        return response
    except requests.RequestException as exc:
        request = getattr(exc, "request", None)
        if request is not None:
            log_weather_api_request_failed(
                method=request.method or "GET",
                url=request.url or url,
                client_headers=_header_dict(request.headers),
                error_message=str(exc),
            )
        else:
            log_weather_api_request_failed(
                method="GET",
                url=url,
                client_headers=prepared_headers,
                error_message=str(exc),
            )
        raise


def log_app_error(source: str, message: str, exc: BaseException | None = None) -> None:
    entry = AppErrorLog(
        timestamp=datetime.now(UTC).replace(tzinfo=None),
        source=source,
        message=message,
        exception_type=type(exc).__name__ if exc is not None else None,
        traceback=traceback.format_exc() if exc is not None else None,
    )
    db.session.add(entry)
    db.session.commit()
    _prune(AppErrorLog, _MAX_ERRORS)
    db.session.commit()


def get_weather_api_requests() -> list[WeatherApiRequestLog]:
    return cast(
        list[WeatherApiRequestLog],
        WeatherApiRequestLog.query.order_by(WeatherApiRequestLog.timestamp.desc())
        .limit(_MAX_REQUESTS)
        .all(),
    )


def get_app_errors() -> list[AppErrorLog]:
    return cast(
        list[AppErrorLog],
        AppErrorLog.query.order_by(AppErrorLog.timestamp.desc()).limit(_MAX_ERRORS).all(),
    )


def clear_weather_api_requests() -> None:
    db.session.execute(delete(WeatherApiRequestLog))
    db.session.commit()


def clear_app_errors() -> None:
    db.session.execute(delete(AppErrorLog))
    db.session.commit()


def clear_all() -> None:
    clear_weather_api_requests()
    clear_app_errors()
