from __future__ import annotations

import json
import logging
import os
from typing import Any


log = logging.getLogger("backlot.snapshot_cache")
TTL_SECONDS = 3600
_client: Any | None = None
_client_url: str | None = None
_missing_url_warning_logged = False


def _redis_client() -> Any | None:
    global _client, _client_url, _missing_url_warning_logged

    url = os.getenv("REDIS_URL")
    if not url:
        if not _missing_url_warning_logged:
            log.warning("Snapshot cache disabled because REDIS_URL is not set")
            _missing_url_warning_logged = True
        return None
    if _client is None or _client_url != url:
        import redis

        _client = redis.Redis.from_url(
            url, decode_responses=True, socket_connect_timeout=0.5, socket_timeout=0.5)
        _client_url = url
    return _client


def get_snapshot(return_id: str) -> dict | None:
    try:
        client = _redis_client()
        if client is None:
            return None
        value = client.get(f"snapshot:{return_id}")
        return json.loads(value) if value is not None else None
    except Exception as exc:
        log.warning("Unable to read reconciliation snapshot from Redis: %s", exc)
        return None


def set_snapshot(return_id: str, data: dict, only_if_absent: bool = False) -> None:
    try:
        client = _redis_client()
        if client is not None:
            if only_if_absent:
                client.set(f"snapshot:{return_id}", json.dumps(data), ex=TTL_SECONDS, nx=True)
            else:
                client.set(f"snapshot:{return_id}", json.dumps(data), ex=TTL_SECONDS)
    except Exception as exc:
        log.warning("Unable to write reconciliation snapshot to Redis: %s", exc)


def delete_snapshot(return_id: str) -> None:
    try:
        client = _redis_client()
        if client is not None:
            client.delete(f"snapshot:{return_id}")
    except Exception as exc:
        log.warning("Unable to delete reconciliation snapshot from Redis: %s", exc)
