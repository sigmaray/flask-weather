"""AppSignal client configuration.

Activated only when APPSIGNAL_PUSH_API_KEY and APPSIGNAL_APP_NAME are set.
See https://docs.appsignal.com/python/configuration/options.html
"""

from __future__ import annotations

import logging
import os

from appsignal import Appsignal

logger = logging.getLogger(__name__)

_push_api_key = os.environ.get("APPSIGNAL_PUSH_API_KEY", "").strip()
_app_name = os.environ.get("APPSIGNAL_APP_NAME", "").strip()
_app_env = os.environ.get("APPSIGNAL_APP_ENV", "").strip() or None
_in_container = os.environ.get("APPSIGNAL_RUNNING_IN_CONTAINER", "").strip()
_active = bool(_push_api_key and _app_name)

appsignal = Appsignal(
    active=_active,
    name=_app_name or None,
    push_api_key=_push_api_key or None,
    environment=_app_env,
)


def log_status(*, started: bool = False) -> None:
    """Log AppSignal configuration to console (never logs the API key)."""
    if _active:
        logger.info(
            "AppSignal monitoring enabled (app=%r, env=%r, in_container=%r)",
            _app_name,
            _app_env,
            _in_container or "(default)",
        )
        if started:
            logger.info("AppSignal agent started")
    else:
        missing = []
        if not _push_api_key:
            missing.append("APPSIGNAL_PUSH_API_KEY")
        if not _app_name:
            missing.append("APPSIGNAL_APP_NAME")
        logger.info(
            "AppSignal monitoring disabled (missing: %s) — "
            "set both APPSIGNAL_PUSH_API_KEY and APPSIGNAL_APP_NAME to enable",
            ", ".join(missing),
        )
