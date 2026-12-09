"""Webhook idempotency: Meta retries a delivery it thinks failed.

Without this, a retried WhatsApp or Messenger event produces a second identical reply to
the farmer. Keys expire so the cache cannot grow without bound.
"""
from __future__ import annotations

import time
from collections import OrderedDict

MAX_ENTRIES = 5000
TTL_SECONDS = 1800.0

_seen: "OrderedDict[str, float]" = OrderedDict()


def is_duplicate(key: str, now: float | None = None) -> bool:
    """True when this key was already handled inside the TTL window.

    A first sighting records the key and returns False, so the caller can proceed.
    """
    if not key:
        return False
    now = time.monotonic() if now is None else now
    while _seen:
        oldest_key, oldest_at = next(iter(_seen.items()))
        if now - oldest_at <= TTL_SECONDS and len(_seen) <= MAX_ENTRIES:
            break
        _seen.popitem(last=False)
    if key in _seen and now - _seen[key] <= TTL_SECONDS:
        return True
    _seen[key] = now
    _seen.move_to_end(key)
    return False


def reset() -> None:
    """Clear the cache (tests, and a clean start)."""
    _seen.clear()
