"""Simple integration with Wyze security systems"""

import logging
import random
import threading
import time

import requests

from protohaven_api.config import get_config
from protohaven_api.integrations.data.connector import get as get_connector

log = logging.getLogger("integrations.wyze")

WYZE_RETRYABLE_STATUSES = (429, 500, 502, 503, 504)
WYZE_CACHE_TTL_SEC = float(get_config("wyze/cache_ttl_sec", 30.0))


class _TTLCache:
    """Small thread-safe TTL cache for Wyze API responses."""

    def __init__(self, ttl_sec: float):
        self.ttl_sec = ttl_sec
        self.data: dict[str, tuple[object, float]] = {}
        self.lock = threading.Lock()

    def get(self, key: str):
        """Return a cached value, or None when missing/expired."""
        with self.lock:
            entry = self.data.get(key)
            if entry is None:
                return None
            value, expires = entry
            if time.monotonic() < expires:
                return value
            self.data.pop(key, None)
            return None

    def set(self, key: str, value):
        """Store a value with the configured TTL."""
        with self.lock:
            self.data[key] = (value, time.monotonic() + self.ttl_sec)

    def clear(self):
        """Clear all cached values."""
        with self.lock:
            self.data.clear()


_wyze_cache = _TTLCache(WYZE_CACHE_TTL_SEC)


def _retry(fn, description: str):
    """Retry transient Wyze HTTP failures with randomized backoff."""
    attempts = max(1, int(get_config("connector/num_attempts") or 3))
    max_delay = float(get_config("connector/max_retry_delay_sec") or 3.0)

    for attempt in range(attempts):
        try:
            return fn()
        except requests.exceptions.HTTPError as err:
            response = getattr(err, "response", None)
            status = getattr(response, "status_code", None)
            if status not in WYZE_RETRYABLE_STATUSES or attempt == attempts - 1:
                raise

            delay = random.uniform(0, max_delay)
            log.warning(
                "Wyze request (%s) returned HTTP %s; "
                "retrying in %.2fs (attempt %d/%d)",
                description,
                status,
                delay,
                attempt + 1,
                attempts,
            )
            time.sleep(delay)
    return None


def _cached_wyze_list(key: str, fetch):
    """Return a cached Wyze list response, fetching it when needed."""
    cached = _wyze_cache.get(key)
    if cached is not None:
        return cached

    result = list(_retry(fetch, key))
    _wyze_cache.set(key, result)
    return result


def _fetch_door_states():
    """Fetch door sensor state from Wyze."""
    return get_connector().wyze_client().entry_sensors.list()


def _fetch_camera_states():
    """Fetch camera state from Wyze."""
    return get_connector().wyze_client().cameras.list()


def get_door_states():
    """Gets the states of all doors in the shop"""
    for d in _cached_wyze_list("door_states", _fetch_door_states):
        yield {
            "name": d.nickname,
            "mac": d.mac,
            "is_online": d.is_online,
            "open_close_state": d.open_close_state,
        }


def get_camera_states():
    """Gets the states of all cameras in the shop"""
    for d in _cached_wyze_list("camera_states", _fetch_camera_states):
        yield {"name": d.nickname, "mac": d.mac, "is_online": d.is_online}
