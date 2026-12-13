"""Restarting the server must not re-embed chunks that are already in the vector index."""
from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest

chromadb = pytest.importorskip("chromadb")

from python_backend.rag_pipeline import AgronomyRAGPipeline  # noqa: E402


class CountingClient:
    """Stands in for the Gemini client: a deterministic vector per text, and a count."""

    def __init__(self) -> None:
        self.embedded = 0
        self.models = SimpleNamespace(embed_content=self._embed)

    def _embed(self, model: str, contents: list[str]):  # noqa: ARG002
        self.embedded += len(contents)
        vectors = []
        for text in contents:
            digest = hashlib.sha256(text.encode("utf-8")).digest()
            vectors.append(SimpleNamespace(values=[byte / 255 for byte in digest[:16]]))
        return SimpleNamespace(embeddings=vectors)


def _write(folder, rows: list[str]) -> None:
    lines = ["المحصول,المحور,التفاصيل"] + [f"مورينجا,الري,{row}" for row in rows]
    (folder / "plants.csv").write_text("\n".join(lines), encoding="utf-8")


def test_a_restart_embeds_only_what_changed(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    _write(data, ["تروى مرة كل أسبوع في الصيف", "يتوقف الري قبل الحش بعشرة أيام"])
    client = CountingClient()
    pipeline = AgronomyRAGPipeline(genai_client=client, in_memory=True, chunk_db_path=str(tmp_path / "c.db"))
    if not pipeline.vector_enabled:
        pytest.skip(pipeline.vector_error or "vectors unavailable")

    pipeline.ingest_directory(str(data))
    first = client.embedded
    count = pipeline.collection_count
    assert first > 0 and count > 0

    pipeline.ingest_directory(str(data))
    assert client.embedded == first, "an unchanged file was embedded again"
    assert pipeline.collection_count == count

    _write(data, ["تروى مرة كل أسبوع في الصيف", "يتوقف الري قبل الحش بأسبوعين"])
    pipeline.ingest_directory(str(data))
    assert 0 < client.embedded - first <= count, "only the changed chunk should be embedded"
    assert pipeline.collection_count == count
