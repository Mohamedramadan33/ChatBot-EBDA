"""Lexical (BM25) retrieval over the chunk store.

Vector search alone is a poor fit for this corpus. Crop names are rare exact tokens
("الستيفيا", "الكركدية", "الروز ماري"), and a farmer's question is short, so the
embedding for "الطماطم بتتسقى إزاي" sits closer to every tomato chunk than to the
irrigation one. Lexical matching on the normalised crop name plus the axis label is
cheap, needs no API key, and pins the right axis. The two are merged in the pipeline.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from .text_normalize import tokenize

BM25_K1 = 1.5
BM25_B = 0.75

# Crop and axis are the fields that identify a chunk, so they are repeated in the
# indexed text to give them more weight than ordinary body words.
FIELD_REPEAT = 2


@dataclass
class LexicalHit:
    chunk_id: str
    score: float
    chunk: dict[str, Any]


class LexicalIndex:
    def __init__(self, chunks: list[dict[str, Any]]) -> None:
        self.chunks = chunks
        self.doc_tokens: list[list[str]] = []
        self.doc_len: list[int] = []
        self.term_freq: list[dict[str, int]] = []
        self.doc_freq: dict[str, int] = {}

        for chunk in chunks:
            crop = chunk.get("crop", "") or ""
            axis = chunk.get("axis_label", "") or ""
            indexed_text = " ".join(
                [
                    " ".join([crop] * FIELD_REPEAT),
                    " ".join([axis] * FIELD_REPEAT),
                    chunk.get("text", "") or "",
                ]
            )
            tokens = tokenize(indexed_text)
            counts: dict[str, int] = {}
            for token in tokens:
                counts[token] = counts.get(token, 0) + 1
            self.doc_tokens.append(tokens)
            self.doc_len.append(len(tokens))
            self.term_freq.append(counts)
            for token in counts:
                self.doc_freq[token] = self.doc_freq.get(token, 0) + 1

        self.n_docs = len(chunks)
        self.avg_len = (sum(self.doc_len) / self.n_docs) if self.n_docs else 0.0

    def _idf(self, term: str) -> float:
        df = self.doc_freq.get(term, 0)
        if df == 0:
            return 0.0
        return math.log(1.0 + (self.n_docs - df + 0.5) / (df + 0.5))

    def query_coverage(self, query: str) -> float:
        """IDF-weighted share of the question's words that exist anywhere in the corpus.

        A question about the dollar rate or a phone contract shares at most a crop name
        with these files, so coverage stays low and the pipeline can decline instead of
        answering from a chunk that merely mentions the same crop.
        """
        tokens = tokenize(query)
        if not tokens:
            return 0.0
        max_idf = math.log(1.0 + (self.n_docs + 0.5) / 0.5) if self.n_docs else 1.0
        total = 0.0
        matched = 0.0
        for term in tokens:
            idf = self._idf(term) if term in self.doc_freq else max_idf
            total += idf
            if term in self.doc_freq:
                matched += idf
        return (matched / total) if total else 0.0

    def search(
        self, query: str, top_k: int = 10, allowed_ids: set[str] | None = None
    ) -> list[LexicalHit]:
        query_tokens = tokenize(query)
        if not query_tokens or not self.n_docs:
            return []
        scored: list[tuple[float, int]] = []
        for index, counts in enumerate(self.term_freq):
            if allowed_ids is not None and self.chunks[index]["chunk_id"] not in allowed_ids:
                continue
            score = 0.0
            length = self.doc_len[index] or 1
            for term in query_tokens:
                freq = counts.get(term, 0)
                if not freq:
                    continue
                idf = self._idf(term)
                denominator = freq + BM25_K1 * (1 - BM25_B + BM25_B * length / (self.avg_len or 1))
                score += idf * (freq * (BM25_K1 + 1)) / (denominator or 1)
            if score > 0:
                scored.append((score, index))
        scored.sort(reverse=True)
        return [
            LexicalHit(chunk_id=self.chunks[index]["chunk_id"], score=round(score, 4), chunk=self.chunks[index])
            for score, index in scored[:top_k]
        ]
