from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.appsignal_bridge import (
    AppSignalLoggingHandler,
    is_active,
    report_app_error,
    setup_logging_bridge,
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
