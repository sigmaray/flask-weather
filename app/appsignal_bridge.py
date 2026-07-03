"""Optional AppSignal reporting; no-op when monitoring is disabled."""

from __future__ import annotations

import logging
import os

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
