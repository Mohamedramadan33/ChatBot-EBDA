"""Hybrid RAG pipeline: axis-aware chunks, BM25 + ChromaDB retrieval, citable results.

Retrieval is the entry point for every free-text message. Two retrievers run over the
same chunk store:

* lexical (BM25, always on, no API key) - pins the exact crop name and axis label;
* vector (ChromaDB + Gemini embeddings, optional) - catches paraphrase and dialect.

Their ranked lists are fused with Reciprocal Rank Fusion. If neither retriever finds a
chunk above its floor, the pipeline returns no evidence, and the answer layer says so
instead of inventing an answer.
"""
from __future__ import annotations

import hashlib
import re
import os
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

try:  # ChromaDB is optional: without it the lexical retriever still answers from the files.
    import chromadb
    from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
except ImportError:  # pragma: no cover - depends on what is installed
    chromadb = None  # type: ignore[assignment]
    Documents = Embeddings = object  # type: ignore[misc,assignment]

    # The video catalogue files videos under a subject, not a crop: "الري", "التربة",
# "المكافحة الحيوية". Those names must never be treated as a crop, or a question about
# irrigation would be scoped to a crop called الري and retrieve nothing.
NON_CROP_TOPICS = frozenset(
    {
        "ري", "الري", "تربة", "التربة", "مكافحة", "المكافحة", "مكافحة حيوية",
        "المكافحة الحيوية",
        "مكافحة الحيوية", "تسميد", "التسميد", "حصاد", "الحصاد", "بذور", "البذور",
        "شتلات", "الشتلات", "بيئة", "البيئة", "زراعة", "الزراعة", "عام", "العام",
        "أسئلة شائعة", "الأسئلة الشائعة", "خدمات", "الخدمات", "تعليم", "التعليم",
    }
)


class EmbeddingFunction:  # type: ignore[no-redef]
        """Stand-in so the embedding class below can still be defined without ChromaDB."""

        def __class_getitem__(cls, _item):
            return cls

from .agronomy_axes import GENERAL_AXIS, axis_label
from . import organic_guard
from .axis_intent import _NORMALIZED_TERMS, AXIS_INTENT_TERMS, detect_axes
from .evidence_gate import HARD_COVERAGE_FLOOR, TOPICLESS_COVERAGE_FLOOR
from .evidence_gate import check as check_evidence_gate
from .chunk_store import ChunkStore
from .axis_intent import detect_axes
from .chunking import GENERAL_AXIS, Chunk, axis_label, chunks_for_directory, chunks_for_file
from .config import settings
from .lexical import LexicalIndex
from .plant_catalog import CROPS_OUTSIDE_THE_FILES, EMBEDDED_CROP_INDEX
from .text_normalize import (
    expand_dialect_verbs,
    normalize_for_match,
    strip_definite_article,
    tokenize,
)

RRF_K = 60

# "A video about tomato growing": the farmer wants to watch, not to read. Video chunks carry
# their own title and link, and they are the answer even when their axis is not the one the
# question's other words name.
_VIDEO_WORDS = (
    "فيديو", "فيديوهات", "فديو", "مقطع", "مقاطع", "مرئي", "يوتيوب", "اتفرج", "شوف", "أشوف",
    "video", "videos", "youtube", "clip", "watch",
    "anschauen", "video ansehen", "schauen", "video ansehen",
)


def asks_for_video(text: str) -> bool:
    low = (text or "").lower()
    return any(word in low for word in _VIDEO_WORDS)

# How much each kind of chunk counts when the ranked lists are fused. A YouTube summary
# mentioning a pest is not the association's documented pest-control guidance for a crop,
# so it should not outrank the crop's own axis record.
DOC_KIND_WEIGHTS: dict[str, float] = {
    "crop_axis": 1.0,
    "guide": 1.0,
    "faq": 1.0,
    "record": 0.9,
    "dynamic": 1.0,
    "table_row": 0.8,
    "document": 0.7,
    "video": 0.5,
}

# A chunk on the axis the question is about gets a lift worth roughly one top-ranked
# retriever contribution, so the axis the farmer asked about wins ties.
AXIS_INTENT_BONUS = 0.02
# Naming the crop is the strongest signal a farmer gives; it outweighs the axis.
CROP_INTENT_BONUS = 0.05

# Chroma metadata accepts only str/int/float/bool values.
def _text_fingerprint(text: str) -> str:
    """A short, stable fingerprint of a chunk's text, for the incremental vector index."""
    import hashlib

    return hashlib.sha1((text or "").encode("utf-8")).hexdigest()[:16]


def _sanitize_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in metadata.items():
        if value is None:
            continue
        if isinstance(value, (str, int, float, bool)):
            clean[key] = value
        else:
            clean[key] = json.dumps(value, ensure_ascii=False)
    return clean


class GeminiGenAIEmbeddingFunction(EmbeddingFunction[Documents]):
    """Official google-genai SDK embedding adapter for ChromaDB collections."""

    def __init__(self, client: Any, model_name: str, batch_size: int = 20) -> None:
        self._client = client
        self._model_name = model_name
        self._batch_size = batch_size

    def name(self) -> str:
        return f"google-genai-{self._model_name}"

    def __call__(self, input: Documents) -> Embeddings:
        embeddings: Embeddings = []
        items = list(input)
        for start in range(0, len(items), self._batch_size):
            batch = items[start : start + self._batch_size]
            response = self._client.models.embed_content(model=self._model_name, contents=batch)
            for embedding in response.embeddings or []:
                embeddings.append(list(embedding.values))
        return embeddings


_AXIS_PATTERNS: dict[str, "re.Pattern[str]"] = {}


def _axis_pattern(term: str) -> "re.Pattern[str]":
    """A whole-word matcher for one axis word.

    Counting raw substrings labelled a page about the association's outreach work as
    irrigation, because "ري" sits inside "طريق" and "تجاري": the page then answered a
    watering question with something else entirely.
    """
    pattern = _AXIS_PATTERNS.get(term)
    if pattern is None:
        pattern = re.compile(rf"(?<![\w\u0600-\u06FF])(?:ال)?{re.escape(term)}(?![\w\u0600-\u06FF])")
        _AXIS_PATTERNS[term] = pattern
    return pattern


# Crop metadata carries section headings from the spreadsheets: "معاملات ما بعد الحصاد" is a
# section, not a plant. Reading one as a crop made the gate think a page was about a
# different crop and threw away answers that were right.
_NOT_A_CROP = (
    "معاملات", "التجفيف", "التخزين", "الانتاج", "الزراعة", "الري", "التربة", "الحصاد",
    "التسميد", "الاسمدة", "الآفات", "الامراض", "المصادر", "الخانة", "فيديو", "شيت", "عام",
)


class AgronomyRAGPipeline:
    """Owns the chunk store, the lexical index and the optional vector index."""

    def __init__(
        self,
        genai_client: Any | None = None,
        in_memory: bool = False,
        enable_vectors: bool = True,
        chunk_db_path: str | None = None,
    ) -> None:
        self.genai_client = genai_client
        self.store = ChunkStore(chunk_db_path or settings.chunk_db_path)
        self.chunks: list[dict[str, Any]] = []
        self.lexical = LexicalIndex([])
        self._crop_tokens: list[tuple[str, list[str]]] = []
        self._all_crop_tokens: list[tuple[str, list[str]]] = []
        self._crop_spellings: dict[str, list[list[str]]] = {}
        self.vector_error: str | None = None
        self.chroma_client: Any | None = None
        self.collection: Any | None = None
        self.vector_enabled = bool(enable_vectors and genai_client is not None)
        if self.vector_enabled:
            self._init_vectors(in_memory=in_memory)
        self.refresh_index()

    # ------------------------------------------------------------------ vectors

    def _init_vectors(self, in_memory: bool) -> None:
        try:
            if in_memory:
                self.chroma_client = chromadb.EphemeralClient()
            else:
                Path(settings.chroma_persist_dir).mkdir(parents=True, exist_ok=True)
                self.chroma_client = chromadb.PersistentClient(path=settings.chroma_persist_dir)
            self.embedding_fn = GeminiGenAIEmbeddingFunction(
                client=self.genai_client, model_name=settings.embedding_model
            )
            self.collection = self._get_or_create_collection()
        except Exception as exc:  # keep the advisor usable without vectors
            self.vector_enabled = False
            self.vector_error = f"{type(exc).__name__}: {exc}"
            self.collection = None

    def _get_or_create_collection(self) -> Any:
        return self.chroma_client.get_or_create_collection(
            name=settings.chroma_collection,
            embedding_function=self.embedding_fn,
            metadata={"hnsw:space": "cosine"},
        )

    def reset_vectors(self) -> None:
        """Drop and recreate the collection so stale chunks cannot linger."""
        if not self.vector_enabled or self.chroma_client is None:
            return
        try:
            self.chroma_client.delete_collection(name=settings.chroma_collection)
        except Exception:
            pass
        self.collection = self._get_or_create_collection()

    @property
    def collection_count(self) -> int:
        if not self.vector_enabled or self.collection is None:
            return 0
        try:
            return int(self.collection.count())
        except Exception:
            return 0

    # ------------------------------------------------------------------ ingestion

    def refresh_index(self) -> None:
        self.chunks = self.store.all_chunks()
        self.lexical = LexicalIndex(self.chunks)
        # Farmers write "الفراولة" where the sheet says "فراولة", so compare without the
        # definite article. Several crops also appear under two spellings in the sheet
        # (كلانديولا / الكلانديولا), which then resolve to the same key.
        self._crop_tokens = [
            (crop, [strip_definite_article(token) for token in tokenize(crop, drop_stopwords=False)])
            for crop in self.store.crops()
        ]
        # The vocabulary the gate checks against: the association's catalogue and the crops
        # the files hold nothing on. The label is the catalogue's canonical key, because that
        # is the string the corpus carries; the display name only decorates it.
        self._build_crop_vocabulary()

    def detect_crops(self, query: str) -> list[str]:
        """Crop names the question mentions, longest match first.

        Token-sequence matching rather than substring matching, so "كرات" (leek) does not
        fire inside another word and "الفول السوداني" does not also match "الفول".
        """
        # The alias table is part of the vocabulary: «بندورة» and «قوطه» are tomatoes and
        # «بطاطا حلوه» is a sweet potato, and a question written that way has to scope the
        # retrieval to that crop like any other spelling. (15 Dec)
        return self._match_crops(query, self._all_crop_tokens)

    def _build_crop_vocabulary(self) -> None:
        """The vocabulary the crop gate matches against, built once and reused."""
        # The corpus's own crop names come first: they are what a retrieved page is labelled
        # with. Section headings leak into that metadata, so a label with a colon, a comma or
        # a long sentence is skipped rather than read as a crop.
        wider: list[tuple[str, list[str]]] = [
            (crop, tokens)
            for crop, tokens in self._crop_tokens
            if tokens
            and len(crop) <= 25
            and not any(mark in crop for mark in (":", "،"))
            and not any(section in crop for section in _NOT_A_CROP)
        ]
        for row in EMBEDDED_CROP_INDEX:
            for alias in [row[1], *row[3]]:
                wider.append(
                    (
                        row[1],
                        [
                            strip_definite_article(token)
                            for token in tokenize(alias, drop_stopwords=False)
                        ],
                    )
                )
        for display, aliases in CROPS_OUTSIDE_THE_FILES:
            for alias in [display, *aliases]:
                wider.append(
                    (
                        display,
                        [
                            strip_definite_article(token)
                            for token in tokenize(alias, drop_stopwords=False)
                        ],
                    )
                )
        self._all_crop_tokens = [(crop, tokens) for crop, tokens in wider if tokens]
        spellings: dict[str, list[list[str]]] = {}
        for crop, tokens in self._all_crop_tokens:
            spellings.setdefault(crop, []).append(tokens)
        self._crop_spellings = spellings

    def uncovered_crop(self, query: str, hits: list[dict[str, Any]]) -> str:
        """The crop a question names that none of the retrieved pages mention, or "".

        The files' own words are the test, not a crop list: a page about onion is not about
        vanilla, and its advice would be wrong for a vanilla field. Saying there is no
        information is the honest answer, and this is the one place that decides it.
        """
        if not self._all_crop_tokens:
            self._build_crop_vocabulary()
        named = self._match_crops(query, self._all_crop_tokens)
        if not named:
            return ""
        pages = " ".join(str(hit.get("text") or "") for hit in hits)
        words = {
            strip_definite_article(token) for token in tokenize(pages, drop_stopwords=False)
        }
        if not words:
            return named[0]
        for crop in named:
            spellings = self._crop_spellings.get(crop) or []
            if any(all(token in words for token in tokens) for tokens in spellings):
                return ""
        # The question's crop is absent. That is a gap only when the pages are about another
        # crop: a page naming no crop at all (a post-harvest FAQ, a soil note) may still
        # answer the question, and dropping it would lose a right answer.
        asked = {normalize_for_match(crop) for crop in named}
        others = [
            crop
            for crop in self._match_crops(pages, self._all_crop_tokens)
            if crop not in named
            # "الفول" on the page and "الفول البلدي" in the question are the same plant.
            and not any(
                normalize_for_match(crop) in name or name in normalize_for_match(crop)
                for name in asked
            )
        ]
        return named[0] if others else ""

    def _match_crops(self, query: str, table: list[tuple[str, list[str]]]) -> list[str]:
        """Crop names in the question, matched on whole tokens against one table."""
        query_tokens = [
            strip_definite_article(token) for token in tokenize(query, drop_stopwords=False)
        ]
        if not query_tokens:
            return []
        found: list[tuple[int, str]] = []
        for crop, crop_tokens in table:
            if not crop_tokens:
                continue
            span = len(crop_tokens)
            for start in range(len(query_tokens) - span + 1):
                if query_tokens[start : start + span] == crop_tokens:
                    found.append((span, crop))
                    break
        if not found:
            return []
        found.sort(reverse=True)
        longest = found[0][0]
        kept: list[str] = []
        for span, crop in found:
            if span < longest and any(crop in longer for longer_span, longer in found if longer_span > span):
                continue
            kept.append(crop)
        # One crop, one entry: the alias table can name the same crop several times.
        return list(dict.fromkeys(kept))

    def _seed_crop_tokens(self, chunks: list[Any]) -> None:
        """Crop names the corpus itself carries, so a guide's crop reads on a fresh store.

        `refresh_index` derives the crop names from what is already stored, which is empty
        on the first ingest of a new deployment. Without them a document's crop cannot be
        read, every page of a guide is stored with no crop, and a question that names the
        crop filters the whole guide out of the pool.
        """
        known = {crop for crop, _tokens in self._crop_tokens}
        for chunk in chunks:
            crop = str(chunk.metadata.get("crop") or "").strip()
            if not crop or crop in known:
                continue
            known.add(crop)
            self._crop_tokens.append(
                (
                    crop,
                    [strip_definite_article(token) for token in tokenize(crop, drop_stopwords=False)],
                )
            )

    def _fill_document_crops(self, chunks: list[Any]) -> list[Any]:
        """Give a document's chunks the crop the document is about.

        A guide's chunks carry no crop of their own, so a question naming a crop would
        filter every one of them out. The crop is read from the document as a whole, which
        is what a single-crop guide is about.
        """
        self._seed_crop_tokens(chunks)
        by_source: dict[str, list[Any]] = {}
        for chunk in chunks:
            if chunk.metadata.get("crop"):
                continue
            by_source.setdefault(str(chunk.metadata.get("source", "")), []).append(chunk)
        for _source, group in by_source.items():
            crop = self._document_crop("\n".join(chunk.text for chunk in group))
            if crop:
                for chunk in group:
                    chunk.metadata["crop"] = crop
            for chunk in group:
                # A guide's pages are all "general" until each one says what it is about;
                # without that, a question naming a subject finds the crop but no record
                # on the subject, and the answer comes back empty.
                if chunk.metadata.get("axis") in ("", None, GENERAL_AXIS.id):
                    axis = self._dominant_axis(chunk.text)
                    if axis:
                        chunk.metadata["axis"] = axis
                        chunk.metadata["axis_label"] = axis_label(axis)
        return chunks

    def _dominant_axis(self, text: str) -> str:
        """The subject a chunk talks about most, by how often each axis's words appear.

        Taking the first axis detected is wrong for a page that mentions a pest once and
        irrigation ten times, and that page then drops out of an irrigation question.
        """
        lowered = text or ""
        best_axis = ""
        best_hits = 0
        for axis, terms in AXIS_INTENT_TERMS.items():
            hits = sum(len(_axis_pattern(term).findall(lowered)) for term in terms)
            if hits > best_hits:
                best_axis, best_hits = axis, hits
        return best_axis if best_hits >= 2 else ""

    def _document_crop(self, text: str) -> str:
        """The crop a document is mostly about, by how often its name appears.

        Longest-match detection is wrong at document level: a guide mentions dozens of
        other crops in passing, and the longest catalogue name wins. Frequency is the
        signal a single-crop guide actually carries.
        """
        tokens = [
            strip_definite_article(token) for token in tokenize(text, drop_stopwords=False)
        ]
        if not tokens:
            return ""
        index: dict[str, list[tuple[int, str, list[str]]]] = {}
        for crop, crop_tokens in self._crop_tokens:
            if crop_tokens:
                index.setdefault(crop_tokens[0], []).append((len(crop_tokens), crop, crop_tokens))
        counts: dict[str, int] = {}
        for position, token in enumerate(tokens):
            for span, crop, crop_tokens in index.get(token, ()):
                if tokens[position : position + span] == crop_tokens:
                    counts[crop] = counts.get(crop, 0) + 1
        if not counts:
            return ""
        crop, hits = max(counts.items(), key=lambda item: item[1])
        return crop if hits >= 3 else ""

    def ingest_directory(self, data_dir: str | None = None, rebuild_vectors: bool = True) -> dict[str, Any]:
        folder = Path(data_dir or settings.data_dir)
        if not folder.exists():
            return {
                "files_processed": 0,
                "chunks_upserted": 0,
                "collection_count": self.collection_count,
                "missing_data_dir": str(folder),
            }
        chunks = self._fill_document_crops(list(chunks_for_directory(folder)))
        # The organic ceiling, applied to the corpus itself: a record naming a synthetic
        # input never reaches the index, so no answer can quote it back.
        chunks, dropped = organic_guard.drop_banned_chunks(chunks)
        files = sorted({chunk.metadata.get("source", "") for chunk in chunks})
        stored = self.store.replace_all(chunks)
        self.refresh_index()
        if rebuild_vectors:
            self._rebuild_vectors(chunks)
        return {
            "files_processed": len(files),
            "chunks_upserted": stored,
            "chunks_dropped_banned": len(dropped),
            "dropped_banned": dropped[:20],
            "collection_count": self.collection_count,
            "files": files,
        }

    def ingest_file(self, path: Path) -> int:
        chunks = self._fill_document_crops(list(chunks_for_file(Path(path))))
        chunks, _dropped = organic_guard.drop_banned_chunks(chunks)
        if not chunks:
            return 0
        # Replace every chunk that came from this source, then insert the new ones.
        self._delete_source(Path(path).name)
        self.store.append(chunks)
        self.refresh_index()
        self._upsert_vectors(chunks)
        return len(chunks)

    def _delete_source(self, source_name: str) -> None:
        self.store.delete_source(source_name)
        if self.vector_enabled and self.collection is not None:
            try:
                self.collection.delete(where={"source": source_name})
            except Exception:
                pass

    def _rebuild_vectors(self, chunks: Iterable[Chunk]) -> None:
        """Bring the vector index in line with the chunks, embedding only what changed.

        A restart used to re-embed the whole corpus: every chunk, every time, which is slow
        and costs money on a paid key. The index keeps a fingerprint of each chunk's text,
        so an unchanged file embeds nothing and a changed paragraph embeds one chunk.
        """
        if not self.vector_enabled or self.collection is None:
            return
        items = list(chunks)
        existing: dict[str, str] = {}
        try:
            for offset in range(0, max(self.collection.count(), 1), 500):
                page = self.collection.get(include=["metadatas"], limit=500, offset=offset)
                for chunk_id, meta in zip(page.get("ids") or [], page.get("metadatas") or []):
                    fingerprint = (meta or {}).get("text_fingerprint", "")
                    if fingerprint:
                        existing[chunk_id] = fingerprint
        except Exception as exc:
            self.vector_error = f"{type(exc).__name__}: {exc}"
            self.reset_vectors()
            self._upsert_vectors(items)
            return

        stale: list[Chunk] = []
        keep: set[str] = set()
        for chunk in items:
            keep.add(chunk.id)
            if existing.get(chunk.id) != _text_fingerprint(chunk.text):
                stale.append(chunk)
        removed = [chunk_id for chunk_id in existing if chunk_id not in keep]
        if removed:
            try:
                self.collection.delete(ids=removed)
            except Exception as exc:
                self.vector_error = f"{type(exc).__name__}: {exc}"
        if stale:
            self._upsert_vectors(stale)

    def _upsert_vectors(self, chunks: Iterable[Chunk]) -> None:
        if not self.vector_enabled or self.collection is None:
            return
        items = list(chunks)
        if not items:
            return
        try:
            self.collection.upsert(
                ids=[chunk.id for chunk in items],
                documents=[chunk.text for chunk in items],
                metadatas=[
                    {**_sanitize_metadata(chunk.metadata), "text_fingerprint": _text_fingerprint(chunk.text)}
                    for chunk in items
                ],
            )
        except Exception as exc:
            self.vector_error = f"{type(exc).__name__}: {exc}"
            self.vector_enabled = False

    def upsert_dynamic_records(
        self,
        source_name: str,
        format_label: str,
        records: list[dict[str, str]],
        source_type: str = "live_api",
    ) -> int:
        """Add or replace externally sourced records (live APIs, verified corrections)."""
        if not records:
            return 0
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        chunks: list[Chunk] = []
        for record in records:
            section = record.get("section", "Live Record")
            text = (record.get("text") or "").strip()
            if not text:
                continue
            chunks.append(
                Chunk(
                    text=f"{section} | المصدر: {source_name}\n{text}",
                    metadata={
                        "source": source_name,
                        "format": format_label,
                        "doc_kind": "dynamic",
                        "source_type": source_type,
                        "crop": record.get("crop", ""),
                        "axis": record.get("axis", GENERAL_AXIS.id),
                        "axis_label": axis_label(record.get("axis", GENERAL_AXIS.id)),
                        "section": section,
                        "ingested_at": now_iso,
                    },
                )
            )
        if not chunks:
            return 0
        self._delete_source(source_name)
        self.store.append(chunks)
        self.refresh_index()
        self._upsert_vectors(chunks)
        return len(chunks)

    # ------------------------------------------------------------------ retrieval

    def _vector_hits(
        self, query: str, limit: int, min_similarity: float, where: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        if not self.vector_enabled or self.collection is None:
            return []
        total = self.collection_count
        if total == 0:
            return []
        try:
            arguments: dict[str, Any] = {
                "query_texts": [query],
                "n_results": min(max(limit, 1), total),
                "include": ["documents", "metadatas", "distances"],
            }
            if where:
                arguments["where"] = where
            result = self.collection.query(**arguments)
        except Exception as exc:
            self.vector_error = f"{type(exc).__name__}: {exc}"
            return []
        ids = (result.get("ids") or [[]])[0]
        documents = (result.get("documents") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        hits: list[dict[str, Any]] = []
        for chunk_id, document, metadata, distance in zip(ids, documents, metadatas, distances):
            similarity = max(0.0, 1.0 - float(distance))
            if similarity < min_similarity:
                continue
            hits.append(
                {
                    "id": chunk_id,
                    "text": document,
                    "similarity": round(similarity, 4),
                    "metadata": dict(metadata or {}),
                    "retriever": "vector",
                }
            )
        return hits

    @staticmethod
    def _passes_filters(item: dict[str, Any], crop: str | None, axis: str | None, doc_kinds: set[str] | None) -> bool:
        if crop and item.get("crop") != crop:
            return False
        if axis and item.get("axis") != axis:
            return False
        if doc_kinds and item.get("doc_kind") not in doc_kinds:
            return False
        return True

    def video_topics(self, limit: int = 3) -> list[str]:
        """The subjects the channel's catalogue actually covers, most stocked first."""
        counts: dict[str, int] = {}
        for chunk in self.chunks:
            if chunk.get("doc_kind") != "video":
                continue
            topic = str(chunk.get("metadata", {}).get("video_topic") or chunk.get("axis_label") or "").strip()
            if topic:
                counts[topic] = counts.get(topic, 0) + 1
        ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        return [topic for topic, _count in ordered[:limit]]

    def _video_hits(self, query: str, limit: int = 2) -> list[dict[str, Any]]:
        """The catalogue rows that answer a video request, whatever the crop scoping says.

        A video row carries the crop in its topic, not in the crop field, so the crop filter
        that scopes the text retrievers would drop every one of them.
        """
        generic = {
            "زراعه", "زراعة", "فيديو", "فيديوهات", "فديو", "مقطع", "طريقه", "طريقة", "عن",
            "ازاي", "إزاي", "كيف", "video", "videos", "watch", "clip", "youtube",
        }
        words = [
            w for w in tokenize(query, drop_stopwords=True) if len(w) > 2 and w not in generic
        ]
        if not words:
            return []
        scored: list[tuple[int, dict[str, Any]]] = []
        for chunk in self.chunks:
            if chunk.get("doc_kind") != "video":
                continue
            # The title and the topic carry the crop; the summary text is too loose and
            # matches any video that happens to mention farming.
            metadata = chunk.get("metadata", {})
            haystack = " ".join(
                [
                    str(chunk.get("crop", "")),
                    str(chunk.get("axis_label", "")),
                    str(metadata.get("video_title", "")),
                    str(metadata.get("video_topic", "")),
                ]
            )
            score = sum(1 for word in words if word in haystack)
            if score:
                metadata = chunk.get("metadata", {})
                scored.append(
                    (
                        score,
                        {
                            "id": chunk["chunk_id"],
                            "text": chunk.get("text", ""),
                            "source": chunk.get("source", ""),
                            "doc_kind": "video",
                            "crop": chunk.get("crop", ""),
                            "axis": chunk.get("axis", ""),
                            "axis_label": chunk.get("axis_label", ""),
                            "section": chunk.get("section", ""),
                            "video_url": metadata.get("video_url", ""),
                            "video_title": metadata.get("video_title", ""),
                            "score": 1.0 + 0.1 * score,
                            "retrievers": ["video"],
                        },
                    )
                )
        scored.sort(key=lambda item: item[0], reverse=True)
        return [item for _score, item in scored[:limit]]

    def retrieve(
        self,
        query: str,
        top_k: int | None = None,
        min_similarity: float | None = None,
        min_lexical_score: float | None = None,
        crop: str | None = None,
        axis: str | None = None,
        doc_kinds: set[str] | None = None,
        expand_dialect: bool = True,
    ) -> list[dict[str, Any]]:
        """Return the best chunks for a question, fused across both retrievers.

        An empty list means nothing in the association's files clears the floors.
        """
        query = (query or "").strip()
        if not query:
            return []
        if expand_dialect:
            # «بيتسقى» is not «الري»: the files use the written word, so the question is
            # rewritten into it before either retriever sees it. See expand_dialect_verbs.
            query = expand_dialect_verbs(query)
        top_k = top_k or settings.rag_top_k
        min_similarity = settings.rag_min_similarity if min_similarity is None else min_similarity
        min_lexical_score = (
            settings.rag_min_lexical_score if min_lexical_score is None else min_lexical_score
        )
        pool = max(top_k * 4, 20)

        # The files are Arabic, the embeddings are multilingual. An English or German
        # question shares almost no words with the Arabic text, so the word-coverage gate
        # that protects against off-topic questions would reject a question the files do
        # answer. For a non-Arabic question the vector side decides instead, at a floor
        # fitted to cross-lingual similarity.
        non_arabic = not re.search(r"[\u0600-\u06FF]", query)
        coverage = self.lexical.query_coverage(query)
        detected_crops = self.detect_crops(query)
        gate = check_evidence_gate(query, coverage, crops=detected_crops)
        if not gate.answerable and not non_arabic:
            # Nothing to retrieve: the question is outside what these files cover.
            return []
        if non_arabic:
            cross_floor = float(os.environ.get("RAG_CROSSLINGUAL_FLOOR", "0.30"))
            min_similarity = min(min_similarity, cross_floor)

        wants_video = asks_for_video(query)
        intended_axes = set(gate.axes)
        intended_crops = set(detected_crops)

        # A named crop scopes both retrievers. Otherwise a rare crop name competes with
        # hundreds of chunks that merely share a common word and can fall outside the pool.
        allowed_ids: set[str] | None = None
        where: dict[str, Any] | None = None
        if intended_crops:
            allowed_ids = {
                chunk["chunk_id"] for chunk in self.chunks if chunk.get("crop") in intended_crops
            }
            if allowed_ids:
                where = {"crop": {"$in": sorted(intended_crops)}}
            else:
                allowed_ids = None

        # Without embeddings there is no second retriever to carry a short query, so the
        # lexical floor drops: a two-word question still has to find its record.
        lexical_floor = min_lexical_score if self.vector_enabled else max(1.0, min_lexical_score * 0.35)
        if non_arabic:
            # A Latin-script query cannot match Arabic words; the vector side carries it.
            lexical_floor = float("inf")
        lexical_hits = [
            hit
            for hit in self.lexical.search(query, top_k=pool, allowed_ids=allowed_ids)
            if hit.score >= lexical_floor
        ]
        # A third, tightly scoped pass: this crop on the axis asked about. Long video
        # summaries mentioning the crop can crowd the global pool, and this guarantees the
        # crop's own record for that axis is considered.
        axis_scoped_hits: list[Any] = []
        if intended_crops and intended_axes:
            axis_ids = {
                chunk["chunk_id"]
                for chunk in self.chunks
                if chunk.get("crop") in intended_crops and chunk.get("axis") in intended_axes
            }
            if axis_ids:
                axis_scoped_hits = [
                    hit
                    for hit in self.lexical.search(query, top_k=pool, allowed_ids=axis_ids)
                    if hit.score >= lexical_floor * 0.5
                ]

        vector_hits = self._vector_hits(query, pool, min_similarity, where=where)

        fused: dict[str, dict[str, Any]] = {}
        for rank, hit in enumerate(lexical_hits, start=1):
            chunk = hit.chunk
            item = {
                "id": chunk["chunk_id"],
                "text": chunk["text"],
                "source": chunk["source"],
                "doc_kind": chunk["doc_kind"],
                "crop": chunk["crop"],
                "axis": chunk["axis"],
                "axis_label": chunk["axis_label"],
                "section": chunk["section"],
                "format": chunk["metadata"].get("format", ""),
                "source_type": chunk["metadata"].get("source_type", "local_file"),
                "lexical_score": hit.score,
                "similarity": None,
                "score": 1.0 / (RRF_K + rank),
                "retrievers": ["lexical"],
            }
            for key in ("video_url", "video_title", "video_topic", "video_duration"):
                if key in chunk["metadata"]:
                    item[key] = chunk["metadata"][key]
            fused[item["id"]] = item

        for rank, hit in enumerate(axis_scoped_hits, start=1):
            chunk = hit.chunk
            contribution = 1.5 / (RRF_K + rank)
            existing = fused.get(chunk["chunk_id"])
            if existing is not None:
                existing["score"] += contribution
                if "axis_scoped" not in existing["retrievers"]:
                    existing["retrievers"].append("axis_scoped")
                continue
            fused[chunk["chunk_id"]] = {
                "id": chunk["chunk_id"],
                "text": chunk["text"],
                "source": chunk["source"],
                "doc_kind": chunk["doc_kind"],
                "crop": chunk["crop"],
                "axis": chunk["axis"],
                "axis_label": chunk["axis_label"],
                "section": chunk["section"],
                "format": chunk["metadata"].get("format", ""),
                "source_type": chunk["metadata"].get("source_type", "local_file"),
                "lexical_score": hit.score,
                "similarity": None,
                "score": contribution,
                "retrievers": ["axis_scoped"],
            }

        for rank, hit in enumerate(vector_hits, start=1):
            metadata = hit["metadata"]
            existing = fused.get(hit["id"])
            contribution = 1.0 / (RRF_K + rank)
            if existing is not None:
                existing["score"] += contribution
                existing["similarity"] = hit["similarity"]
                existing["retrievers"].append("vector")
                continue
            item = {
                "id": hit["id"],
                "text": hit["text"],
                "source": metadata.get("source", ""),
                "doc_kind": metadata.get("doc_kind", ""),
                "crop": metadata.get("crop", ""),
                "axis": metadata.get("axis", ""),
                "axis_label": metadata.get("axis_label", ""),
                "section": metadata.get("section", ""),
                "format": metadata.get("format", ""),
                "source_type": metadata.get("source_type", "local_file"),
                "lexical_score": 0.0,
                "similarity": hit["similarity"],
                "score": contribution,
                "retrievers": ["vector"],
            }
            for key in ("video_url", "video_title", "video_topic", "video_duration"):
                if key in metadata:
                    item[key] = metadata[key]
            fused[item["id"]] = item

        unit_terms = (
            "للفدان", "للقيراط", "للمتر", "للنبات", "للشتلة", "للدونم", "للهكتار",
            "متر مكعب", "م3", "كجم", "كيلو", "جرام", "جم/", "لتر", "سم3", "سم/",
        )
        asks_quantity = any(
            term in query for term in ("كمية", "كميات", "كم ", "كام", "معدل", "جرعة", "احتياج", "ميعاد")
        )
        cost_terms = ("جنيه", "ج.م", "تكلفة", "تكاليف", "سعر", "أسعار", "دراسة الجدوى", "اقتصاد")
        query_wants_cost = any(term in query for term in cost_terms)

        for item in fused.values():
            item["score"] *= DOC_KIND_WEIGHTS.get(item.get("doc_kind", ""), 1.0)
            text = item.get("text", "")
            if not query_wants_cost:
                # A feasibility study sits inside the same page as the irrigation section,
                # and its prices would otherwise lead an answer about watering.
                cost_hits = sum(text.count(term) for term in cost_terms)
                if cost_hits:
                    item["score"] /= 1.0 + 0.2 * cost_hits
            if asks_quantity:
                # A number without its basis ("20-30" per feddan or per qirat?) is a hazard,
                # so a chunk that states the basis outranks one that leaves it out.
                unit_hits = sum(text.count(term) for term in unit_terms)
                if unit_hits:
                    item["score"] += 0.01 * min(unit_hits, 4)
            if intended_crops and item.get("crop") in intended_crops:
                item["score"] += CROP_INTENT_BONUS
                item["crop_intent"] = True
            if wants_video and item.get("doc_kind") == "video":
                item["score"] += 0.5
                item["video_intent"] = True
            if intended_axes and item.get("axis") in intended_axes:
                item["score"] += AXIS_INTENT_BONUS
                item["axis_intent"] = True
            if intended_axes:
                # A spreadsheet row holds every subject of the crop at once, so it matches a
                # question's words without being written about the subject asked. Weighting
                # the asked subject's own vocabulary by how concentrated it is in the text
                # lets the page written on that subject lead, however long the row is.
                normalized = normalize_for_match(text)
                axis_terms = _NORMALIZED_TERMS.get(next(iter(intended_axes)), ())
                axis_hits = sum(1 for term in axis_terms if term and term in normalized)
                if axis_hits:
                    density = axis_hits / (1.0 + len(normalized) / 600.0)
                    item["score"] *= 1.0 + 1.0 * density
                    item["axis_density"] = round(density, 3)
            item["score"] = round(item["score"], 6)

        results = [
            item for item in fused.values() if self._passes_filters(item, crop, axis, doc_kinds)
        ]

        if intended_crops:
            # A named crop is decisive: answering about another crop is worse than saying
            # the files do not cover this one.
            same_crop = [item for item in results if item.get("crop") in intended_crops]
            if same_crop:
                # The crop is decisive. When the crop has no record on the subject asked
                # about, its own chunks still answer better than an empty reply.
                results = same_crop

        if intended_axes and not wants_video:
            # The subject the question named decides the order, but never empties the answer:
            # a guide labels its pages unevenly, so a fertilisation question on a crop whose
            # pages carry no such label still answers from what the files do say.
            on_axis = [item for item in results if item.get("axis") in intended_axes]
            if on_axis:
                results = on_axis

        if os.environ.get("DEBUG_RETRIEVE") == "1":
            print(
                "retrieve_debug "
                + json.dumps(
                    {
                        "query": query,
                        "answerable": gate.answerable,
                        "vector": self.vector_enabled,
                        "lexical_hits": len(lexical_hits),
                        "floor": lexical_floor,
                        "fused": len(fused),
                        "after_filters": len(results),
                        "axes": sorted(intended_axes),
                        "crops": sorted(intended_crops),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
        results.sort(key=lambda item: item["score"], reverse=True)
        results = results[:top_k]
        if os.environ.get("DEBUG_RETRIEVE") == "1":
            print(
                "retrieve_top "
                + json.dumps(
                    [
                        {
                            "source": item.get("source"),
                            "section": item.get("section"),
                            "axis": item.get("axis"),
                            "score": round(item.get("score", 0.0), 4),
                            "density": item.get("axis_density"),
                        }
                        for item in results[:4]
                    ],
                    ensure_ascii=False,
                ),
                flush=True,
            )
        if wants_video:
            # The farmer asked to watch: the catalogue rows lead, and the text answer follows.
            videos = self._video_hits(query)
            if videos:
                have = {item.get("id") for item in results}
                results = [item for item in videos if item.get("id") not in have] + results
        return results[: top_k + 2]

    # ------------------------------------------------------------------ diagnostics

    def status(self) -> dict[str, Any]:
        return {
            "chunks": self.store.count(),
            "vectors_enabled": self.vector_enabled,
            "vector_error": self.vector_error,
            "collection_count": self.collection_count,
            "embedding_model": settings.embedding_model,
            "lexical_ready": self.lexical.n_docs > 0,
            "min_similarity": settings.rag_min_similarity,
            "min_lexical_score": settings.rag_min_lexical_score,
            "evidence_gate": {
                "hard_coverage_floor": HARD_COVERAGE_FLOOR,
                "topicless_coverage_floor": TOPICLESS_COVERAGE_FLOOR,
            },
            "sources": self.store.stats()["by_source"],
        }
