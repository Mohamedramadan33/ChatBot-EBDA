"""Deterministic answer assembly: citations, and honesty when there is no evidence.

The model never writes its own source list. Citations are built from the retrieved
chunks here, so an answer can only cite a document that actually exists in the chunk
store, with the crop and axis it came from. When retrieval finds nothing above the
floors, the answer is labelled as general advice instead of being presented as the
association's guidance.
"""
from __future__ import annotations

from typing import Any

from . import i18n

NO_EVIDENCE_NOTICE = (
    "مفيش في ملفات الجمعية سجل يغطي السؤال ده، فالإجابة اللي تحت إجابة عامة ومش من ملفات الجمعية."
)
NO_EVIDENCE_MARKER = "مفيش في ملفات الجمعية سجل يغطي السؤال ده"
GENERAL_ADVICE_LABEL = "إجابة عامة (مش من ملفات الجمعية)"
SOURCES_HEADER = "المصادر من ملفات الجمعية:"

MAX_CITED_SOURCES = 3


def _describe(item: dict[str, Any]) -> str:
    crop = (item.get("crop") or "").strip()
    axis = (item.get("axis_label") or "").strip()
    source = (item.get("source") or "").strip()
    section = (item.get("section") or "").strip()

    subject_parts = [part for part in (crop, axis) if part]
    subject = " · ".join(subject_parts) if subject_parts else (section or "عام")
    # A guide or FAQ cites the section it came from; a crop chunk already names its axis.
    if section and not section.startswith(subject) and section not in subject:
        subject = f"{subject} ({section})"
    return f"{subject} — {source}" if source else subject


def citation_lines(hits: list[dict[str, Any]], limit: int = MAX_CITED_SOURCES) -> list[str]:
    lines: list[str] = []
    seen: set[str] = set()
    for hit in hits:
        described = _describe(hit)
        if described in seen:
            continue
        seen.add(described)
        lines.append(described)
        if len(lines) >= limit:
            break
    return lines


def build_sources_block(hits: list[dict[str, Any]], language: str = "ar") -> str:
    lines = citation_lines(hits)
    if not lines:
        return ""
    numbered = "\n".join(f"{index}. {line}" for index, line in enumerate(lines, start=1))
    header = i18n.SOURCES_HEADER.get(language, i18n.SOURCES_HEADER["ar"])
    return f"\n\n{header}\n{numbered}"


def finalize_answer(
    raw_answer: str,
    hits: list[dict[str, Any]],
    channel: str = "widget",
    language: str = "ar",
) -> dict[str, Any]:
    """Attach citations, or label the answer as general when nothing was retrieved."""
    answer = (raw_answer or "").strip()
    lang = language if language in i18n.SUPPORTED else i18n.detect_language(raw_answer)
    notice = i18n.NO_EVIDENCE_NOTICE[lang]
    general = i18n.GENERAL_ADVICE_LABEL[lang]
    has_evidence = bool(hits)

    if not has_evidence:
        if not answer:
            answer = notice
        elif NO_EVIDENCE_MARKER not in answer:
            answer = f"{notice}\n\n{general}:\n{answer}"
        return {
            "answer": answer,
            "has_evidence": False,
            "citations": [],
            "sources_block": "",
        }

    sources_block = build_sources_block(hits, language=lang)
    if sources_block:
        answer = f"{answer}{sources_block}"
    return {
        "answer": answer,
        "has_evidence": True,
        "citations": citation_lines(hits, limit=10),
        "sources_block": sources_block,
    }
