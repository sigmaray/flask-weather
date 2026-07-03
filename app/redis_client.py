from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import redis
from redis.exceptions import RedisError

if TYPE_CHECKING:
    from redis import Redis

logger = logging.getLogger(__name__)

_UNSET = object()
_client: Redis | None | object = _UNSET


def _redact_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.password:
        netloc = parsed.netloc.replace(f":{parsed.password}@", ":***@")
        return parsed._replace(netloc=netloc).geturl()
    return url


def get_redis() -> Redis | None:
    global _client
    if _client is not _UNSET:
        return _client  # type: ignore[return-value]

    url = os.environ.get("REDIS_URL")
    if not url:
        _client = None
        return None

    try:
        client = redis.from_url(url, decode_responses=True)
        client.ping()
        _client = client
        return client
    except RedisError:
        logger.warning("Redis unavailable at %s, app logs disabled", _redact_url(url))
        _client = None
        return None


def set_redis_client(client: Redis | None) -> None:
    global _client
    _client = client


def reset_redis_client() -> None:
    global _client
    if _client is not _UNSET and _client is not None and hasattr(_client, "close"):
        try:
            _client.close()
        except Exception:
            pass
    _client = _UNSET
