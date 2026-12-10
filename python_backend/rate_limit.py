"""Per-sender rate limiting shared by the three doors.

In-process and deliberately simple: a sliding window per key, no dependency, no storage.
It protects the free Gemini quota and stops one farmer (or one page visitor) from running
up a bill or a queue. State is per process, so a restart clears it; that is fine for the
job it does, and the module says so rather than pretending to be distributed.
"""
from __future__ import annotations

import os
import threading
import time
from collections import deque

DEFAULT_WINDOW_SECONDS = 600.0
DEFAULT_MAX_REQUESTS = 15


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


class SlidingWindowLimiter:
    """Allow at most `max_requests` per `window_seconds` for each key."""

    def __init__(self, max_requests: int | None = None, window_seconds: float | None = None) -> None:
        self.max_requests = max_requests or _env_int("RATE_LIMIT_MAX", DEFAULT_MAX_REQUESTS)
        self.window_seconds = float(window_seconds or _env_int("RATE_LIMIT_WINDOW_SECONDS", int(DEFAULT_WINDOW_SECONDS)))
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, now: float | None = None) -> bool:
        """Record a hit and say whether it is allowed."""
        if not key:
            return True
        stamp = time.monotonic() if now is None else now
        cutoff = stamp - self.window_seconds
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                return False
            bucket.append(stamp)
            if len(self._hits) > 5000:  # keep the map from growing without bound
                for stale in [k for k, v in self._hits.items() if not v or v[-1] < cutoff]:
                    self._hits.pop(stale, None)
            return True

    def retry_after(self, key: str, now: float | None = None) -> int:
        """Seconds until this key has room again (0 when it already does)."""
        stamp = time.monotonic() if now is None else now
        with self._lock:
            bucket = self._hits.get(key)
            if not bucket or len(bucket) < self.max_requests:
                return 0
            return max(1, int(bucket[0] + self.window_seconds - stamp))

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


# One limiter for the chat doors, keyed by "channel:sender". Webhook retries are already
# filtered by idempotency, so a retry never counts twice against a farmer.
limiter = SlidingWindowLimiter()


def key_for(channel: str, sender: str) -> str:
    return f"{(channel or 'widget').strip().lower()}:{(sender or 'anonymous').strip()}"
