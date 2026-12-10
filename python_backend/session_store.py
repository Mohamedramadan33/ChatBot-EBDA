"""SQLite Session History, Farm Context, and User Feedback / RAG Improvement Loop Store."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any
import uuid

from google.genai import types

from .config import settings


# No fabricated defaults: a new session starts with an empty farm profile. The previous
# version seeded every farmer with "مزرعة البركة - كفر الشيخ" (10 feddan, clay soil), so the
# prompt claimed facts about a farm nobody had entered. Only what the farmer states is used.
DEFAULT_FARM_CONTEXT: dict[str, Any] = {}


class SessionAndFeedbackStore:
    """Zero-infrastructure persistent SQLite database for sessions, transcripts, and response ratings."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or settings.sqlite_db_path
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    channel TEXT NOT NULL,
                    external_user_id TEXT NOT NULL,
                    farm_context_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    message_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    citations_json TEXT NOT NULL DEFAULT '[]',
                    latency_ms INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS feedback (
                    feedback_id TEXT PRIMARY KEY,
                    message_id TEXT NOT NULL UNIQUE,
                    session_id TEXT NOT NULL,
                    rating INTEGER NOT NULL CHECK (rating IN (-1, 1)),
                    category TEXT NOT NULL DEFAULT 'general',
                    comment TEXT NOT NULL DEFAULT '',
                    query_text TEXT NOT NULL DEFAULT '',
                    assistant_text TEXT NOT NULL DEFAULT '',
                    retrieved_chunks_json TEXT NOT NULL DEFAULT '[]',
                    promoted_to_rag INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS answers_log (
                    message_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    channel TEXT NOT NULL DEFAULT '',
                    language TEXT NOT NULL DEFAULT '',
                    query_text TEXT NOT NULL DEFAULT '',
                    assistant_text TEXT NOT NULL DEFAULT '',
                    has_evidence INTEGER NOT NULL DEFAULT 0,
                    suggestions_json TEXT NOT NULL DEFAULT '[]',
                    retrieved_chunks_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS last_suggestions (
                    session_id TEXT PRIMARY KEY,
                    questions_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS handoffs (
                    handoff_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    channel TEXT NOT NULL DEFAULT '',
                    language TEXT NOT NULL DEFAULT '',
                    question TEXT NOT NULL DEFAULT '',
                    destination TEXT NOT NULL DEFAULT '',
                    passed_on INTEGER NOT NULL DEFAULT 0,
                    reason TEXT NOT NULL DEFAULT '',
                    crop TEXT NOT NULL DEFAULT '',
                    governorate TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                """
            )
            self._migrate(conn)

    def _migrate(self, conn: sqlite3.Connection) -> None:
        """Add the columns a newer build needs to a database an older build created.

        `feedback` gained the channel, the language and whether retrieval found evidence,
        so the dashboard can split ratings the same way it splits answers. Existing rows
        keep empty values, which the dashboard shows as unknown rather than guessing.
        """
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(feedback)").fetchall()}
        for column, ddl in (
            ("channel", "ALTER TABLE feedback ADD COLUMN channel TEXT NOT NULL DEFAULT ''"),
            ("language", "ALTER TABLE feedback ADD COLUMN language TEXT NOT NULL DEFAULT ''"),
            ("has_evidence", "ALTER TABLE feedback ADD COLUMN has_evidence INTEGER NOT NULL DEFAULT 0"),
        ):
            if column not in existing:
                conn.execute(ddl)

        # `handoffs` gained why the request came in (the farmer asked for a person, or the
        # answer concluded the case is beyond organic control) and the crop and governorate
        # that go with it, so the dashboard can show escalations and not only requests.
        handoff_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(handoffs)").fetchall()
        }
        for column, ddl in (
            ("reason", "ALTER TABLE handoffs ADD COLUMN reason TEXT NOT NULL DEFAULT ''"),
            ("crop", "ALTER TABLE handoffs ADD COLUMN crop TEXT NOT NULL DEFAULT ''"),
            ("governorate", "ALTER TABLE handoffs ADD COLUMN governorate TEXT NOT NULL DEFAULT ''"),
        ):
            if column not in handoff_columns:
                conn.execute(ddl)

    def get_or_create_session(
        self,
        session_id: str,
        channel: str = "widget",
        external_user_id: str = "web-grower",
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            if row:
                return {
                    "session_id": row["session_id"],
                    "channel": row["channel"],
                    "external_user_id": row["external_user_id"],
                    "farm_context": json.loads(row["farm_context_json"]),
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                }
            conn.execute(
                """
                INSERT INTO sessions (session_id, channel, external_user_id, farm_context_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, channel, external_user_id, json.dumps(DEFAULT_FARM_CONTEXT), now, now),
            )
            return {
                "session_id": session_id,
                "channel": channel,
                "external_user_id": external_user_id,
                "farm_context": dict(DEFAULT_FARM_CONTEXT),
                "created_at": now,
                "updated_at": now,
            }

    def update_farm_context(self, session_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        sess = self.get_or_create_session(session_id)
        merged = {**sess["farm_context"], **patch}
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET farm_context_json = ?, updated_at = ? WHERE session_id = ?",
                (json.dumps(merged), now, session_id),
            )
        sess["farm_context"] = merged
        sess["updated_at"] = now
        return sess

    def append_message(
        self,
        session_id: str,
        role: str,
        content: str,
        citations: list[dict[str, Any]] | None = None,
        latency_ms: int = 0,
    ) -> dict[str, Any]:
        message_id = f"msg_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO messages (message_id, session_id, role, content, citations_json, latency_ms, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (message_id, session_id, role, content, json.dumps(citations or []), latency_ms, now),
            )
            conn.execute("UPDATE sessions SET updated_at = ? WHERE session_id = ?", (now, session_id))
        return {
            "message_id": message_id,
            "session_id": session_id,
            "role": role,
            "content": content,
            "citations": citations or [],
            "latency_ms": latency_ms,
            "created_at": now,
        }

    def get_genai_history(self, session_id: str, max_turns: int = 10) -> list[types.Content]:
        """Convert recent SQLite conversation turns into google-genai Content objects."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content FROM messages WHERE session_id = ? ORDER BY rowid DESC LIMIT ?",
                (session_id, max_turns * 2),
            ).fetchall()
        history: list[types.Content] = []
        for row in reversed(rows):
            sdk_role = "model" if row["role"] == "assistant" else "user"
            history.append(types.Content(role=sdk_role, parts=[types.Part.from_text(text=row["content"])]))
        return history

    def record_feedback(
        self,
        message_id: str,
        session_id: str,
        rating: int,
        category: str = "general",
        comment: str = "",
        channel: str = "",
        language: str = "",
        has_evidence: int | None = None,
    ) -> dict[str, Any]:
        """Store thumbs up (+1) or thumbs down (-1) rating with retrieved chunk lineage for RAG auditing."""
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        feedback_id = f"fb_{uuid.uuid4().hex[:12]}"
        with self._connect() as conn:
            msg_row = conn.execute(
                "SELECT rowid AS row_id, * FROM messages WHERE message_id = ?", (message_id,)
            ).fetchone()
            prev_user = conn.execute(
                """
                SELECT content FROM messages
                WHERE session_id = ? AND role = 'user' AND rowid <= ?
                ORDER BY rowid DESC LIMIT 1
                """,
                (session_id, msg_row["row_id"] if msg_row else 0),
            ).fetchone()
            assistant_text = msg_row["content"] if msg_row else ""
            citations_json = msg_row["citations_json"] if msg_row else "[]"
            query_text = prev_user["content"] if prev_user else ""

            # A rating sent from a chat door carries no channel of its own; the session does.
            if not channel or has_evidence is None:
                session_row = conn.execute(
                    "SELECT channel FROM sessions WHERE session_id = ?", (session_id,)
                ).fetchone()
                if not channel and session_row:
                    channel = session_row["channel"] or ""
            if has_evidence is None:
                logged = conn.execute(
                    "SELECT has_evidence FROM answers_log WHERE message_id = ?", (message_id,)
                ).fetchone()
                has_evidence = int(logged["has_evidence"]) if logged else 0

            conn.execute(
                """
                INSERT INTO feedback (
                    feedback_id, message_id, session_id, rating, category, comment,
                    query_text, assistant_text, retrieved_chunks_json, promoted_to_rag, created_at,
                    channel, language, has_evidence
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                ON CONFLICT(message_id) DO UPDATE SET
                    rating = excluded.rating,
                    category = excluded.category,
                    comment = excluded.comment,
                    created_at = excluded.created_at,
                    channel = excluded.channel,
                    language = excluded.language,
                    has_evidence = excluded.has_evidence
                """,
                (
                    feedback_id,
                    message_id,
                    session_id,
                    1 if rating >= 1 else -1,
                    category,
                    comment.strip(),
                    query_text,
                    assistant_text,
                    citations_json,
                    now,
                    channel,
                    language,
                    int(has_evidence or 0),
                ),
            )
        return {"feedback_id": feedback_id, "message_id": message_id, "rating": rating, "category": category}

    # ---- the answer log and the suggestions a session was last offered ---------------

    def log_answer(
        self,
        message_id: str,
        session_id: str,
        channel: str,
        language: str,
        query_text: str,
        assistant_text: str,
        has_evidence: bool,
        suggestions: list[str] | None = None,
        retrieved: list[dict[str, Any]] | None = None,
    ) -> None:
        """One row per answer, rated or not: this is what the dashboard counts."""
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO answers_log (
                    message_id, session_id, channel, language, query_text, assistant_text,
                    has_evidence, suggestions_json, retrieved_chunks_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(message_id) DO NOTHING
                """,
                (
                    message_id,
                    session_id,
                    channel,
                    language,
                    (query_text or "")[:2000],
                    (assistant_text or "")[:8000],
                    1 if has_evidence else 0,
                    json.dumps(suggestions or [], ensure_ascii=False),
                    json.dumps(retrieved or [], ensure_ascii=False)[:8000],
                    now,
                ),
            )

    def set_last_suggestions(self, session_id: str, questions: list[str]) -> None:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO last_suggestions (session_id, questions_json, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    questions_json = excluded.questions_json,
                    created_at = excluded.created_at
                """,
                (session_id, json.dumps(questions or [], ensure_ascii=False), now),
            )

    def get_last_suggestions(self, session_id: str) -> list[str]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT questions_json FROM last_suggestions WHERE session_id = ?", (session_id,)
            ).fetchone()
        if not row:
            return []
        try:
            questions = json.loads(row["questions_json"])
        except Exception:
            return []
        return [str(question) for question in questions] if isinstance(questions, list) else []

    def last_assistant_message_id(self, session_id: str) -> str:
        """The answer a chat rating refers to: the newest assistant turn in the session."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT message_id FROM messages
                WHERE session_id = ? AND role = 'assistant'
                ORDER BY rowid DESC LIMIT 1
                """,
                (session_id,),
            ).fetchone()
        return row["message_id"] if row else ""

    def count_answers(self, session_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT count(*) AS n FROM messages WHERE session_id = ? AND role = 'assistant'",
                (session_id,),
            ).fetchone()
        return int(row["n"]) if row else 0

    def answer_log_rows(self, limit: int = 5000) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM answers_log ORDER BY rowid DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def feedback_rows(self, limit: int = 5000) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM feedback ORDER BY rowid DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    # ---- a farmer asking for a person ------------------------------------------------

    def log_handoff(
        self,
        session_id: str,
        channel: str,
        language: str,
        question: str,
        destination: str = "",
        passed_on: bool = False,
        reason: str = "",
        crop: str = "",
        governorate: str = "",
    ) -> dict[str, Any]:
        """Record the request whether or not a destination was configured to receive it."""
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        handoff_id = f"ho_{uuid.uuid4().hex[:12]}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO handoffs (
                    handoff_id, session_id, channel, language, question, destination, passed_on,
                    reason, crop, governorate, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    handoff_id,
                    session_id,
                    channel,
                    language,
                    (question or "")[:1000],
                    destination,
                    1 if passed_on else 0,
                    reason,
                    crop,
                    governorate,
                    now,
                ),
            )
        return {
            "handoff_id": handoff_id,
            "session_id": session_id,
            "passed_on": bool(passed_on),
            "destination": destination,
        }

    def handoff_rows(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM handoffs ORDER BY rowid DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def recent_user_questions(self, session_id: str, limit: int = 3) -> list[str]:
        """The last few things the farmer asked, for the handoff summary."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT content FROM messages
                WHERE session_id = ? AND role = 'user'
                ORDER BY rowid DESC LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        return [row["content"] for row in reversed(rows)]