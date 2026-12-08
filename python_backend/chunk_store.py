"""SQLite-backed chunk store: the single source of truth for what is retrievable.

Keeping the chunks in SQLite (rather than only inside the vector database) buys three
things the demo did not have: retrieval works with no API key and no embeddings, every
citation can be traced back to a source document, and the lexical index can be rebuilt
from scratch at any time without re-reading the data files.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .chunking import Chunk


_SCHEMA = """
CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    doc_kind TEXT NOT NULL DEFAULT '',
    crop TEXT NOT NULL DEFAULT '',
    axis TEXT NOT NULL DEFAULT '',
    axis_label TEXT NOT NULL DEFAULT '',
    section TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    indexed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_source ON chunks(source);
CREATE INDEX IF NOT EXISTS idx_chunks_crop_axis ON chunks(crop, axis);
"""


class ChunkStore:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def replace_all(self, chunks: Iterable[Chunk]) -> int:
        """Rebuild the store from a fresh chunking pass (idempotent)."""
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = []
        for chunk in chunks:
            metadata = chunk.metadata
            rows.append(
                (
                    chunk.id,
                    str(metadata.get("source", "")),
                    str(metadata.get("doc_kind", "")),
                    str(metadata.get("crop", "")),
                    str(metadata.get("axis", "")),
                    str(metadata.get("axis_label", "")),
                    str(metadata.get("section", "")),
                    chunk.text,
                    json.dumps(metadata, ensure_ascii=False),
                    now,
                )
            )
        with self._connect() as conn:
            conn.execute("DELETE FROM chunks")
            conn.executemany(
                """
                INSERT OR REPLACE INTO chunks
                (chunk_id, source, doc_kind, crop, axis, axis_label, section, text, metadata_json, indexed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        return len(rows)

    def append(self, chunks: Iterable[Chunk]) -> int:
        """Insert or replace chunks without clearing the rest of the store."""
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = [
            (
                chunk.id,
                str(chunk.metadata.get("source", "")),
                str(chunk.metadata.get("doc_kind", "")),
                str(chunk.metadata.get("crop", "")),
                str(chunk.metadata.get("axis", "")),
                str(chunk.metadata.get("axis_label", "")),
                str(chunk.metadata.get("section", "")),
                chunk.text,
                json.dumps(chunk.metadata, ensure_ascii=False),
                now,
            )
            for chunk in chunks
        ]
        if not rows:
            return 0
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO chunks
                (chunk_id, source, doc_kind, crop, axis, axis_label, section, text, metadata_json, indexed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        return len(rows)

    def delete_source(self, source_name: str) -> int:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM chunks WHERE source = ?", (source_name,))
            return cursor.rowcount

    def all_chunks(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT chunk_id, source, doc_kind, crop, axis, axis_label, section, text, metadata_json FROM chunks"
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            try:
                item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
            except json.JSONDecodeError:
                item["metadata"] = {}
            out.append(item)
        return out

    def count(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0])

    def stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            by_source = {
                row["source"]: row["n"]
                for row in conn.execute("SELECT source, COUNT(*) AS n FROM chunks GROUP BY source ORDER BY source")
            }
            by_axis = {
                row["axis_label"]: row["n"]
                for row in conn.execute("SELECT axis_label, COUNT(*) AS n FROM chunks GROUP BY axis_label")
            }
        return {"total": self.count(), "by_source": by_source, "by_axis": by_axis}

    def crops(self) -> list[str]:
        with self._connect() as conn:
            return [
                row[0]
                for row in conn.execute(
                    "SELECT DISTINCT crop FROM chunks WHERE crop != '' ORDER BY crop"
                )
            ]
