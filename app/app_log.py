from __future__ import annotations

import json
import logging
import traceback
import xml.dom.minidom
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

import requests
from redis.exceptions import RedisError

from app.redis_client import get_redis

logger = logging.getLogger(__name__)

_MAX_REQUESTS = 100
_MAX_ERRORS = 100
_WEATHER_API_LOG_KEY = "weather_api_request_logs"
_APP_ERROR_LOG_KEY = "app_error_logs"
_STATS_KEY_PREFIX = "weather_api_stats"
_STATS_TTL_SECONDS = 30 * 24 * 3600
_STATS_PROVIDERS = ("open_meteo", "openweathermap")
_PROVIDER_LABELS = {
    "open_meteo": "Open-Meteo",
    "openweathermap": "OpenWeatherMap",
    "unknown": "Other",
}


@dataclass
class WeatherApiRequestLogEntry:
    timestamp: datetime
    method: str
    url: str
    client_headers: dict[str, str]
    server_headers: dict[str, str]
    response_body: str
    status_code: int | None


@dataclass
class AppErrorLogEntry:
    timestamp: datetime
    source: str
    message: str
    exception_type: str | None
    traceback: str | None


def _header_dict(headers: Any) -> dict[str, str]:
    if headers is None:
        return {}
    return {str(key): str(value) for key, value in headers.items()}


def _push_log(key: str, payload: dict[str, Any], max_entries: int) -> None:
    client = get_redis()
    if client is None:
        return
    try:
        client.lpush(key, json.dumps(payload, default=str))
        client.ltrim(key, 0, max_entries - 1)
    except RedisError:
        logger.warning("Failed to write log entry to Redis key %s", key)


def _get_logs[T](key: str, max_entries: int, parser: Callable[[dict[str, Any]], T]) -> list[T]:
    client = get_redis()
    if client is None:
        return []
    try:
        raw_entries = client.lrange(key, 0, max_entries - 1)
    except RedisError:
        logger.warning("Failed to read log entries from Redis key %s", key)
        return []

    entries: list[T] = []
    for raw in raw_entries:
        try:
            payload = json.loads(raw)
            entries.append(parser(payload))
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            continue
    return entries


def _clear_log(key: str) -> None:
    client = get_redis()
    if client is None:
        return
    try:
        client.delete(key)
    except RedisError:
        logger.warning("Failed to clear Redis log key %s", key)


def _provider_from_url(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if "open-meteo.com" in host:
        return "open_meteo"
    if "openweathermap.org" in host:
        return "openweathermap"
    return "unknown"


def _stats_bucket(timestamp: datetime | None = None) -> str:
    ts = timestamp or datetime.now(UTC).replace(tzinfo=None)
    return ts.strftime("%Y-%m-%dT%H")


def _stats_label(bucket: str) -> str:
    return datetime.fromisoformat(bucket).strftime("%Y-%m-%d %H:00")


def _is_successful_status(status_code: int | None) -> bool:
    return status_code is not None and status_code < 400


def _stats_key(provider: str, bucket: str, outcome: str) -> str:
    return f"{_STATS_KEY_PREFIX}:{provider}:{bucket}:{outcome}"


def _record_weather_api_stat(url: str, status_code: int | None) -> None:
    client = get_redis()
    if client is None:
        return

    provider = _provider_from_url(url)
    outcome = "success" if _is_successful_status(status_code) else "failure"
    bucket = _stats_bucket()
    key = _stats_key(provider, bucket, outcome)
    try:
        pipe = client.pipeline()
        pipe.incr(key)
        pipe.expire(key, _STATS_TTL_SECONDS)
        pipe.execute()
    except RedisError:
        logger.warning("Failed to write weather API stat to Redis key %s", key)


def _hour_buckets(hours: int) -> list[str]:
    now = datetime.now(UTC).replace(tzinfo=None).replace(minute=0, second=0, microsecond=0)
    return [
        (now - timedelta(hours=offset)).strftime("%Y-%m-%dT%H")
        for offset in range(hours - 1, -1, -1)
    ]


def _empty_weather_api_load_stats(hours: int, *, redis_available: bool) -> dict[str, Any]:
    buckets = _hour_buckets(hours)
    zero_series = [0] * len(buckets)
    providers: dict[str, dict[str, Any]] = {}
    totals: dict[str, dict[str, int]] = {}
    for provider in _STATS_PROVIDERS:
        providers[provider] = {
            "label": _PROVIDER_LABELS[provider],
            "success": list(zero_series),
            "failure": list(zero_series),
        }
        totals[provider] = {"success": 0, "failure": 0}
    return {
        "labels": [_stats_label(bucket) for bucket in buckets],
        "providers": providers,
        "totals": totals,
        "hours": hours,
        "redis_available": redis_available,
        "has_data": False,
    }


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _weather_api_request_from_payload(payload: dict[str, Any]) -> WeatherApiRequestLogEntry:
    return WeatherApiRequestLogEntry(
        timestamp=_parse_timestamp(str(payload["timestamp"])),
        method=str(payload["method"]),
        url=str(payload["url"]),
        client_headers=dict(payload.get("client_headers") or {}),
        server_headers=dict(payload.get("server_headers") or {}),
        response_body=str(payload.get("response_body", "")),
        status_code=payload.get("status_code"),
    )


def _app_error_from_payload(payload: dict[str, Any]) -> AppErrorLogEntry:
    return AppErrorLogEntry(
        timestamp=_parse_timestamp(str(payload["timestamp"])),
        source=str(payload["source"]),
        message=str(payload["message"]),
        exception_type=payload.get("exception_type"),
        traceback=payload.get("traceback"),
    )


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
    _push_log(
        _WEATHER_API_LOG_KEY,
        {
            "timestamp": datetime.now(UTC).replace(tzinfo=None).isoformat(),
            "method": method,
            "url": url,
            "client_headers": client_headers,
            "server_headers": server_headers,
            "response_body": response_body,
            "status_code": status_code,
        },
        _MAX_REQUESTS,
    )
    _record_weather_api_stat(url, status_code)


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




class MonitoringTestError(RuntimeError):
    """Raised deliberately to verify monitoring integrations."""


def trigger_monitoring_test_error() -> None:
    """Log a test error to Redis, the server console, and AppSignal."""
    try:
        raise MonitoringTestError(
            "Deliberate monitoring test error from /admin/tools"
        )
    except MonitoringTestError as exc:
        logger.error(
            "Monitoring test error triggered from admin tools: %s",
            exc,
            exc_info=True,
        )
        log_app_error("monitoring.test", str(exc), exc)


def log_app_error(source: str, message: str, exc: BaseException | None = None) -> None:
    _push_log(
        _APP_ERROR_LOG_KEY,
        {
            "timestamp": datetime.now(UTC).replace(tzinfo=None).isoformat(),
            "source": source,
            "message": message,
            "exception_type": type(exc).__name__ if exc is not None else None,
            "traceback": traceback.format_exc() if exc is not None else None,
        },
        _MAX_ERRORS,
    )
    from app.appsignal_bridge import report_app_error

    report_app_error(source, message, exc)


def get_weather_api_requests() -> list[WeatherApiRequestLogEntry]:
    return _get_logs(_WEATHER_API_LOG_KEY, _MAX_REQUESTS, _weather_api_request_from_payload)


def get_app_errors() -> list[AppErrorLogEntry]:
    return _get_logs(_APP_ERROR_LOG_KEY, _MAX_ERRORS, _app_error_from_payload)


def clear_weather_api_requests() -> None:
    _clear_log(_WEATHER_API_LOG_KEY)


def clear_app_errors() -> None:
    _clear_log(_APP_ERROR_LOG_KEY)


def clear_weather_api_stats() -> None:
    client = get_redis()
    if client is None:
        return
    try:
        for key in client.scan_iter(match=f"{_STATS_KEY_PREFIX}:*"):
            client.delete(key)
    except RedisError:
        logger.warning("Failed to clear weather API stats from Redis")


def get_weather_api_load_stats(*, hours: int = 24) -> dict[str, Any]:
    client = get_redis()
    if client is None:
        return _empty_weather_api_load_stats(hours, redis_available=False)

    buckets = _hour_buckets(hours)
    providers: dict[str, dict[str, Any]] = {}
    totals: dict[str, dict[str, int]] = {}
    has_data = False

    try:
        for provider in _STATS_PROVIDERS:
            success_series: list[int] = []
            failure_series: list[int] = []
            success_total = 0
            failure_total = 0
            for bucket in buckets:
                success = int(client.get(_stats_key(provider, bucket, "success")) or 0)
                failure = int(client.get(_stats_key(provider, bucket, "failure")) or 0)
                success_series.append(success)
                failure_series.append(failure)
                success_total += success
                failure_total += failure
            providers[provider] = {
                "label": _PROVIDER_LABELS[provider],
                "success": success_series,
                "failure": failure_series,
            }
            totals[provider] = {"success": success_total, "failure": failure_total}
            if success_total or failure_total:
                has_data = True
    except RedisError:
        logger.warning("Failed to read weather API stats from Redis")
        return _empty_weather_api_load_stats(hours, redis_available=False)

    return {
        "labels": [_stats_label(bucket) for bucket in buckets],
        "providers": providers,
        "totals": totals,
        "hours": hours,
        "redis_available": True,
        "has_data": has_data,
    }


def clear_all() -> None:
    clear_weather_api_requests()
    clear_app_errors()
    clear_weather_api_stats()
