from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.appsignal_bridge import (
    AppSignalLoggingHandler,
    is_active,
    report_app_error,
    report_weather_api_failure,
    setup_logging_bridge,
    worker_action,
)


@pytest.fixture(autouse=True)
def reset_active_cache() -> None:
    import app.appsignal_bridge as bridge

    bridge._active = None
    yield
    bridge._active = None


def test_is_active_false_without_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APPSIGNAL_PUSH_API_KEY", raising=False)
    monkeypatch.delenv("APPSIGNAL_APP_NAME", raising=False)
    assert is_active() is False


def test_is_active_true_with_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APPSIGNAL_PUSH_API_KEY", "key")
    monkeypatch.setenv("APPSIGNAL_APP_NAME", "flask-weather")
    assert is_active() is True


def test_report_app_error_noop_when_inactive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APPSIGNAL_PUSH_API_KEY", raising=False)
    with patch("appsignal.send_error_with_context") as mock_send:
        report_app_error("weather.fetch", "failed", ValueError("boom"))
    mock_send.assert_not_called()


def test_report_app_error_skips_unhandled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APPSIGNAL_PUSH_API_KEY", "key")
    monkeypatch.setenv("APPSIGNAL_APP_NAME", "flask-weather")
    with patch("appsignal.send_error_with_context") as mock_send:
        report_app_error("unhandled", "boom", RuntimeError("boom"))
    mock_send.assert_not_called()


def test_report_app_error_sends_when_active(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APPSIGNAL_PUSH_API_KEY", "key")
    monkeypatch.setenv("APPSIGNAL_APP_NAME", "flask-weather")
    with (
        patch("appsignal.send_error_with_context") as mock_send,
        patch("appsignal.set_namespace") as mock_namespace,
        patch("appsignal.set_tag") as mock_tag,
    ):
        mock_send.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_send.return_value.__exit__ = MagicMock(return_value=False)
        report_app_error("weather.fetch", "failed", ValueError("boom"))
    mock_send.assert_called_once()
    mock_namespace.assert_called_once_with("application")
    mock_tag.assert_any_call("source", "weather.fetch")
    mock_tag.assert_any_call("message", "failed")


def test_report_weather_api_failure_increments_counter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APPSIGNAL_PUSH_API_KEY", "key")
    monkeypatch.setenv("APPSIGNAL_APP_NAME", "flask-weather")
    with patch("appsignal.increment_counter") as mock_counter:
        report_weather_api_failure("https://api.open-meteo.com/v1/forecast", 503)
    mock_counter.assert_called_once_with(
        "weather_api_requests_failed",
        1,
        tags={"provider": "open_meteo", "status_code": "503"},
    )


def test_report_weather_api_failure_skips_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APPSIGNAL_PUSH_API_KEY", "key")
    monkeypatch.setenv("APPSIGNAL_APP_NAME", "flask-weather")
    with patch("appsignal.increment_counter") as mock_counter:
        report_weather_api_failure("https://api.open-meteo.com/v1/forecast", 200)
    mock_counter.assert_not_called()


def test_worker_action_noop_when_inactive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APPSIGNAL_PUSH_API_KEY", raising=False)
    with worker_action("fetch_due_cities") as stats:
        stats["fetched"] = 2
        stats["failed"] = 1
    assert stats == {"fetched": 2, "failed": 1}


def test_worker_action_creates_span_when_active(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APPSIGNAL_PUSH_API_KEY", "key")
    monkeypatch.setenv("APPSIGNAL_APP_NAME", "flask-weather")
    span_cm = MagicMock()
    span_cm.__enter__ = MagicMock(return_value=span_cm)
    span_cm.__exit__ = MagicMock(return_value=False)
    tracer = MagicMock()
    tracer.start_as_current_span.return_value = span_cm
    with (
        patch("opentelemetry.trace.get_tracer", return_value=tracer),
        patch("appsignal.set_root_name") as mock_root_name,
        patch("appsignal.set_namespace") as mock_namespace,
        patch("appsignal.set_category") as mock_category,
        patch("appsignal.set_tag") as mock_tag,
        worker_action("fetch_due_cities") as stats,
    ):
        stats["fetched"] = 3
        stats["failed"] = 2
    tracer.start_as_current_span.assert_called_once_with("fetch_due_cities")
    mock_root_name.assert_called_once_with("WeatherWorker#fetch_due_cities")
    mock_namespace.assert_called_once_with("background")
    mock_category.assert_called_once_with("worker.fetch_due_cities")
    mock_tag.assert_any_call("cities_fetched", "3")
    mock_tag.assert_any_call("cities_failed", "2")


def test_setup_logging_bridge_attaches_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APPSIGNAL_PUSH_API_KEY", "key")
    monkeypatch.setenv("APPSIGNAL_APP_NAME", "flask-weather")
    import logging

    root = logging.getLogger()
    original_handlers = list(root.handlers)
    try:
        setup_logging_bridge()
        setup_logging_bridge()
        handlers = [
            handler for handler in root.handlers if isinstance(handler, AppSignalLoggingHandler)
        ]
        assert len(handlers) == 1
    finally:
        root.handlers = original_handlers
