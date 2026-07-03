"""AppSignal client configuration.

Activated only when APPSIGNAL_PUSH_API_KEY and APPSIGNAL_APP_NAME are set.
See https://docs.appsignal.com/python/configuration/options.html
"""

from __future__ import annotations

import os

from appsignal import Appsignal

_push_api_key = os.environ.get("APPSIGNAL_PUSH_API_KEY", "").strip()
_app_name = os.environ.get("APPSIGNAL_APP_NAME", "").strip()
_active = bool(_push_api_key and _app_name)

appsignal = Appsignal(
    active=_active,
    name=_app_name or None,
    push_api_key=_push_api_key or None,
    environment=os.environ.get("APPSIGNAL_APP_ENV"),
)
