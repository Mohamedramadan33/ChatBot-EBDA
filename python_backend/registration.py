"""Farm registration flow, persisted in SQLite instead of process memory.

The Gradio app kept registrations in a module-level list (`REGISTRATIONS: list = []`),
so every restart, redeploy or second worker lost every registration and the
`BIO-1001` id numbering restarted. This module keeps the same steps but stores drafts
and completed records in SQLite, keyed by session.
"""
from __future__ import annotations

from datetime import datetime, timezone
import re
import sqlite3
from pathlib import Path
from typing import Any

from .config import settings

_SCHEMA = """
CREATE TABLE IF NOT EXISTS registrations (
    registration_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT '',
    external_user_id TEXT NOT NULL DEFAULT '',
    full_name TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    governorate TEXT NOT NULL DEFAULT '',
    land_area_feddan REAL,
    current_crops TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_registrations_session ON registrations(session_id);
"""

STEPS = ("full_name", "phone", "governorate", "land_area_feddan", "current_crops", "confirm")

PROMPTS = {
    "full_name": "تسجيل الجمعية. اكتب اسمك الثلاثي.",
    "phone": "اكتب رقم الموبايل اللي بنتواصل بيه (11 رقم يبدأ بـ 01).",
    "governorate": "اكتب المحافظة.",
    "land_area_feddan": "مساحة الأرض بالفدان (اكتب رقم، مثلاً 5 أو 2.5).",
    "current_crops": "اكتب المحاصيل اللي بتزرعها دلوقتي.",
    "confirm": "راجع بياناتك. اكتب «تأكيد» للحفظ، أو «إلغاء» للخروج.",
}

CANCEL_WORDS = {"الغاء", "إلغاء", "cancel", "الغاء التسجيل"}
CONFIRM_WORDS = {"تاكيد", "تأكيد", "confirm", "تم", "موافق"}

_EGYPT_PHONE = re.compile(r"^(?:\+?20|0)?1[0125]\d{8}$")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_phone(raw: str) -> str | None:
    digits = re.sub(r"[^\d+]", "", raw or "")
    digits = digits.replace("+", "")
    if not _EGYPT_PHONE.match(digits):
        return None
    if digits.startswith("20"):
        return f"+{digits}"
    if digits.startswith("0"):
        return f"+20{digits[1:]}"
    return f"+20{digits}"


class RegistrationStore:
    """SQLite-backed registration drafts and completed records."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or settings.sqlite_db_path
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def active_draft(self, session_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM registrations WHERE session_id = ? AND status = 'draft'",
                (session_id,),
            ).fetchone()
        return dict(row) if row else None

    def start(self, session_id: str, channel: str, external_user_id: str) -> dict[str, Any]:
        existing = self.active_draft(session_id)
        if existing:
            step = self._next_step(existing)
            if step == "confirm":
                return {"reply": self._summary(existing), "done": False, "step": "confirm"}
            return {"reply": PROMPTS[step], "done": False, "step": step}
        now = _now()
        draft_id = f"draft_{session_id}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO registrations
                (registration_id, session_id, channel, external_user_id, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'draft', ?, ?)
                """,
                (draft_id, session_id, channel, external_user_id, now, now),
            )
        return {"reply": PROMPTS["full_name"], "done": False}

    def _next_step(self, record: dict[str, Any]) -> str:
        for step in STEPS:
            if step == "confirm":
                continue
            if step == "land_area_feddan":
                if record.get(step) is None:
                    return step
                continue
            if not (record.get(step) or "").strip():
                return step
        return "confirm"

    def _summary(self, record: dict[str, Any]) -> str:
        return (
            "بيانات التسجيل:\n"
            f"• الاسم: {record.get('full_name', '')}\n"
            f"• الموبايل: {record.get('phone', '')}\n"
            f"• المحافظة: {record.get('governorate', '')}\n"
            f"• المساحة: {record.get('land_area_feddan', '')} فدان\n"
            f"• المحاصيل: {record.get('current_crops', '')}\n\n"
            "اكتب «تأكيد» للحفظ، أو «إلغاء» للخروج."
        )

    def step(self, session_id: str, text: str) -> dict[str, Any]:
        draft = self.active_draft(session_id)
        if not draft:
            return self.start(session_id, channel="", external_user_id="")
        normalized = (text or "").strip()
        lowered = normalized.lower().replace("أ", "ا").replace("إ", "ا")

        if lowered in CANCEL_WORDS:
            self.cancel(session_id)
            return {"reply": "تمام، لغيت التسجيل. تحب تسأل عن أي حاجة تانية؟", "done": True, "cancelled": True}

        current_step = self._next_step(draft)

        if current_step == "confirm":
            if lowered in CONFIRM_WORDS:
                record = self.confirm(session_id)
                return {
                    "reply": (
                        f"تم حفظ التسجيل برقم {record['registration_id']}.\n"
                        "الجمعية هتتواصل معاك على الرقم اللي كتبته."
                    ),
                    "done": True,
                    "registration": record,
                }
            return {"reply": self._summary(draft), "done": False}

        value: Any = normalized
        if current_step == "phone":
            phone = normalize_phone(normalized)
            if not phone:
                return {"reply": "الرقم مش واضح. اكتبه 11 رقم يبدأ بـ 01.", "done": False}
            value = phone
        elif current_step == "land_area_feddan":
            try:
                value = float(normalized.replace("فدان", "").replace("،", "").strip())
            except ValueError:
                return {"reply": "اكتب المساحة رقم بالفدان، مثلاً 5 أو 2.5.", "done": False}
            if value <= 0 or value > 10000:
                return {"reply": "المساحة مش منطقية. اكتبها بالفدان بالرقم.", "done": False}
        elif current_step == "full_name" and len(normalized) < 3:
            return {"reply": "اكتب الاسم بالكامل.", "done": False}

        with self._connect() as conn:
            conn.execute(
                f"UPDATE registrations SET {current_step} = ?, updated_at = ? WHERE session_id = ? AND status = 'draft'",
                (value, _now(), session_id),
            )
        updated = self.active_draft(session_id) or draft
        next_step = self._next_step(updated)
        if next_step == "confirm":
            return {"reply": self._summary(updated), "done": False, "step": "confirm"}
        return {"reply": PROMPTS[next_step], "done": False, "step": next_step}

    def confirm(self, session_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            count = int(conn.execute("SELECT COUNT(*) FROM registrations WHERE status = 'confirmed'").fetchone()[0])
            registration_id = f"BIO-{1001 + count}"
            conn.execute(
                "UPDATE registrations SET registration_id = ?, status = 'confirmed', updated_at = ? WHERE session_id = ?",
                (registration_id, _now(), session_id),
            )
            row = conn.execute("SELECT * FROM registrations WHERE session_id = ?", (session_id,)).fetchone()
        return dict(row) if row else {"registration_id": registration_id}

    def cancel(self, session_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM registrations WHERE session_id = ? AND status = 'draft'", (session_id,)
            )

    def list_confirmed(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM registrations WHERE status = 'confirmed' ORDER BY rowid DESC"
            ).fetchall()
        return [dict(row) for row in rows]
