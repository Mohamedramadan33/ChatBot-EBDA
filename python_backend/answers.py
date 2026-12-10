"""Deterministic answer assembly: citations, and the closing line that offers an engineer.

The model never writes its own source list. Citations are built from the retrieved chunks
here, so an answer can only cite a document that actually exists in the chunk store, with
the crop and axis it came from.

An answer the files do not cover is not labelled as general advice. The farmer is not told
about the bot's limits; the answer reads like a person answering, and it closes by naming
the best next step: talk to an association engineer, with the number when one is configured.
A case beyond organic control closes the same way.

The closing line is one function, so turning it on for every answer is one constant:
`CLOSE_EVERY_ANSWER`.
"""
from __future__ import annotations

import os
from typing import Any

from . import i18n

# One line to flip: True closes every answer with the engineer line, not only the ungrounded
# ones and the escalations.
CLOSE_EVERY_ANSWER = False

ENGINEER_PHONE_ENV = "ENGINEER_PHONE"

SOURCES_HEADER = "المصادر من ملفات الجمعية:"

MAX_CITED_SOURCES = 3

# Plain text, digits only: on WhatsApp and Messenger a bare number is tappable and copyable
# on its own, and a link or a button is more than the message needs.
CLOSING_WITH_PHONE = {
    "ar": "أفضل حاجة إنك تكلم مهندس من الجمعية على الرقم {phone}.",
    "en": "The best thing is to talk to an engineer from the association on {phone}.",
    "de": "Am besten sprichst du mit einem Ingenieur des Verbands unter {phone}.",
}

CLOSING_WITHOUT_PHONE = {
    "ar": "أفضل حاجة إنك تكلم مهندس من الجمعية.",
    "en": "The best thing is to talk to an engineer from the association.",
    "de": "Am besten sprichst du mit einem Ingenieur des Verbands.",
}

# Shown when there is nothing at all to say: the closing line on its own still helps.
EMPTY_ANSWER = {
    "ar": "محتاج أعرف المحصول والمشكلة اللي بتشوفها في الحقل عشان أساعدك.",
    "en": "Tell me the crop and what you are seeing in the field, and I will help.",
    "de": "Nenne mir die Kultur und was du im Feld siehst, dann helfe ich dir.",
}


def engineer_phone() -> str:
    """The number the closing line offers, or empty when none is configured yet."""
    return os.environ.get(ENGINEER_PHONE_ENV, "").strip()


def engineer_closing(language: str = "ar") -> str:
    """The closing sentence, with the number when ENGINEER_PHONE is set."""
    lang = language if language in i18n.SUPPORTED else i18n.DEFAULT_LANGUAGE
    phone = engineer_phone()
    if phone:
        return CLOSING_WITH_PHONE[lang].format(phone=phone)
    return CLOSING_WITHOUT_PHONE[lang]


def should_close(grounded: bool, escalated: bool = False) -> bool:
    """When the closing line is appended: an ungrounded answer, an escalation, or always."""
    return CLOSE_EVERY_ANSWER or (not grounded) or escalated


def with_engineer_closing(
    answer: str,
    language: str = "ar",
    grounded: bool = True,
    escalated: bool = False,
) -> str:
    """The answer with the closing line appended once, when it belongs."""
    body = (answer or "").strip()
    if not should_close(grounded, escalated):
        return body
    line = engineer_closing(language)
    if not body:
        return line
    if line in body:
        return body
    return f"{body}\n\n{line}"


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
    """Attach the citations. An answer the files do not cover is left as the model wrote it.

    `has_evidence` still travels with the answer, because the dashboard counts those
    questions as gaps the association should fill. The farmer does not see a label: the
    answer simply reads as an answer, and the closing line offers the engineer.
    """
    answer = (raw_answer or "").strip()
    lang = language if language in i18n.SUPPORTED else i18n.detect_language(raw_answer)
    has_evidence = bool(hits)

    if not has_evidence:
        if not answer:
            answer = EMPTY_ANSWER[lang]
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
