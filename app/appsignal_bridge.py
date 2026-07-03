"""Optional AppSignal reporting; no-op when monitoring is disabled."""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from typing import Any, Iterator
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

_active: bool | None = None


def is_active() -> bool:
    global _active
    if _active is None:
        _active = bool(
            os.environ.get("APPSIGNAL_PUSH_API_KEY", "").strip()
            and os.environ.get("APPSIGNAL_APP_NAME", "").strip()
        )
    return _active


def report_app_error(source: str, message: str, exc: BaseException | None = None) -> None:
    """Send application errors to AppSignal (skipped for unhandled web exceptions)."""
    if not is_active() or source == "unhandled":
        return
    try:
        from appsignal import send_error_with_context, set_namespace, set_tag

        error: Exception
        if isinstance(exc, BaseException) and isinstance(exc, Exception):
            error = exc
        else:
            error = RuntimeError(message)
        with send_error_with_context(error):
            set_namespace("application")
            set_tag("source", source[:255])
            set_tag("message", message[:255])
    except Exception:
        logger.debug("Failed to report error to AppSignal", exc_info=True)


def report_weather_api_failure(url: str, status_code: int | None) -> None:
    """Increment a counter when a weather API request fails."""
    if not is_active():
        return
    if status_code is not None and status_code < 400:
        return
    try:
        from appsignal import increment_counter

        host = urlparse(url).netloc.lower()
        if "open-meteo.com" in host:
            provider = "open_meteo"
        elif "openweathermap.org" in host:
            provider = "openweathermap"
        else:
            provider = "other"
        increment_counter(
            "weather_api_requests_failed",
            1,
            tags={"provider": provider, "status_code": str(status_code or "none")},
        )
    except Exception:
        logger.debug("Failed to report weather API failure to AppSignal", exc_info=True)


@contextmanager
def worker_action(action: str) -> Iterator[dict[str, int]]:
    """Create an AppSignal background span for a worker action."""
    stats = {"fetched": 0, "failed": 0}
    if not is_active():
        yield stats
        return

    from opentelemetry import trace

    from appsignal import set_category, set_namespace, set_root_name, set_tag

    tracer = trace.get_tracer(__name__)
    with tracer.start_as_current_span(action):
        set_root_name(f"WeatherWorker#{action}")
        set_namespace("background")
        set_category(f"worker.{action}")
        try:
            yield stats
        finally:
            set_tag("cities_fetched", str(stats["fetched"]))
            set_tag("cities_failed", str(stats["failed"]))


class AppSignalLoggingHandler(logging.Handler):
    """Forward ERROR and CRITICAL log records to AppSignal."""

    def emit(self, record: logging.LogRecord) -> None:
        if not is_active():
            return
        try:
            from appsignal import send_error_with_context, set_namespace, set_tag

            message = self.format(record)
            exc = record.exc_info[1] if record.exc_info else None
            error: Exception
            if isinstance(exc, Exception):
                error = exc
            else:
                error = RuntimeError(message)
            with send_error_with_context(error):
                set_namespace("application")
                set_tag("logger", record.name[:255])
                set_tag("level", record.levelname)
                if not isinstance(exc, Exception):
                    set_tag("message", message[:255])
        except Exception:
            pass


def setup_logging_bridge(*, level: int = logging.ERROR) -> None:
    """Attach an AppSignal handler to the root logger."""
    if not is_active():
        return
    root = logging.getLogger()
    if any(isinstance(handler, AppSignalLoggingHandler) for handler in root.handlers):
        return
    handler = AppSignalLoggingHandler(level=level)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root.addHandler(handler)
