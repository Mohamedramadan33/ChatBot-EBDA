"""Rate limits for a bot that strangers can message.

A public WhatsApp number or a Page that other people can message can burn the Gemini
free-tier quota in minutes: one person asking in a loop, or a group sharing the number.
Every inbound message passes this gate before a turn is run.

The counters live in memory on purpose: the bot runs as a single process, and a restart
resetting the counters is fine for this scale. If the bot is ever run with several
workers, this has to move to a shared store (SQLite or Redis), otherwise each worker
keeps its own count.
"""
from __future__ import annotations

import os
import threading
import time
from collections import deque
from dataclasses import dataclass

PER_MINUTE_MESSAGE = (
    "استنى شوية 🙏 أنا برد على رسايل كتير في نفس الوقت. جرّب تاني بعد دقيقة."
)
PER_DAY_MESSAGE = (
    "وصلت لحد الرسايل اليومي بتاعي معاك. جرّب تاني بكرة، ولو عندك سؤال مستعجل ابعته "
    "مجمّع في رسالة واحدة."
)
GLOBAL_MESSAGE = (
    "أنا مشغول جدًا دلوقتي. جرّب تاني بعد شوية صغيرة."
)


@dataclass(frozen=True)
class LimitDecision:
    allowed: bool
    reason: str = ""
    message: str = ""
    retry_after: int = 0


class UserLimiter:
    """Sliding one-minute window per user, plus a daily cap per user and overall."""

    def __init__(
        self,
        per_minute: int = 6,
        per_day: int = 40,
        global_day: int = 400,
        window_seconds: int = 60,
    ) -> None:
        self.per_minute = per_minute
        self.per_day = per_day
        self.global_day = global_day
        self.window_seconds = window_seconds
        self._recent: dict[str, deque[float]] = {}
        self._day: str = ""
        self._per_user_day: dict[str, int] = {}
        self._global_count = 0
        self._lock = threading.Lock()

    def _roll_day(self, today: str) -> None:
        if today != self._day:
            self._day = today
            self._per_user_day.clear()
            self._global_count = 0

    def check(self, user_id: str, now: float | None = None) -> LimitDecision:
        """Count this message if it is allowed. A refused message is not counted."""
        moment = time.time() if now is None else now
        today = time.strftime("%Y-%m-%d", time.localtime(moment))
        key = (user_id or "unknown").strip().lower() or "unknown"

        with self._lock:
            self._roll_day(today)

            if self.global_day and self._global_count >= self.global_day:
                return LimitDecision(False, "global_day", GLOBAL_MESSAGE, 600)

            window = self._recent.setdefault(key, deque())
            cutoff = moment - self.window_seconds
            while window and window[0] < cutoff:
                window.popleft()
            if self.per_minute and len(window) >= self.per_minute:
                wait = int(self.window_seconds - (moment - window[0])) + 1
                return LimitDecision(False, "per_minute", PER_MINUTE_MESSAGE, max(wait, 1))

            used_today = self._per_user_day.get(key, 0)
            if self.per_day and used_today >= self.per_day:
                return LimitDecision(False, "per_day", PER_DAY_MESSAGE, 3600)

            window.append(moment)
            self._per_user_day[key] = used_today + 1
            self._global_count += 1
            return LimitDecision(True)

    def snapshot(self, user_id: str, now: float | None = None) -> dict[str, int]:
        """Counters for one user, for the health endpoint. Never returns user lists."""
        today = time.strftime("%Y-%m-%d", time.localtime(time.time() if now is None else now))
        with self._lock:
            self._roll_day(today)
            key = (user_id or "unknown").strip().lower() or "unknown"
            return {
                "used_today": self._per_user_day.get(key, 0),
                "per_day": self.per_day,
                "per_minute": self.per_minute,
                "global_used_today": self._global_count,
                "global_day": self.global_day,
            }


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(int(raw), 0)
    except ValueError:
        return default


limiter = UserLimiter(
    per_minute=_env_int("RATE_PER_MINUTE", 6),
    per_day=_env_int("DAILY_PER_USER", 40),
    global_day=_env_int("DAILY_GLOBAL", 400),
)
