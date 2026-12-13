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
import re
from typing import Any

from . import i18n
from .answer_format import for_speech, format_answer
from .answer_surface import for_farmer

# One line to flip: True closes every answer with the engineer line, not only the ungrounded
# ones and the escalations.
CLOSE_EVERY_ANSWER = False

ENGINEER_PHONE_ENV = "ENGINEER_PHONE"

SOURCES_HEADER = "المصادر من ملفات الجمعية:"

MAX_CITED_SOURCES = 3

# One line to flip: the source list is internal. The farmer gets the answer on its own; the
# citation lines still travel in the finalized turn and the chunk store logs them for the
# dashboard, so traceability does not depend on the visible text.
SOURCES_IN_ANSWER = os.environ.get("SHOW_SOURCES_IN_ANSWER", "0").strip() in {"1", "true", "yes"}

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


_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_MONTHS = (
    "يناير", "فبراير", "مارس", "أبريل", "ابريل", "مايو", "يونيو", "يوليو", "أغسطس", "اغسطس",
    "سبتمبر", "أكتوبر", "اكتوبر", "نوفمبر", "ديسمبر",
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december",
)
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")

_YT_RE = re.compile(
    r"https?://(?:www\.)?(?:youtube\.com/(?:watch\?[^\s]*?v=|shorts/|embed/|live/|v/)|youtu\.be/)"
    r"([A-Za-z0-9_-]{11})"
)
_YT_TITLES: dict[str, str] = {}


def _youtube_title(video_id: str) -> str:
    """The video title from YouTube's oEmbed endpoint, or empty when it does not answer."""
    if video_id in _YT_TITLES:
        return _YT_TITLES[video_id]
    title = ""
    try:
        import httpx

        response = httpx.get(
            "https://www.youtube.com/oembed",
            params={"url": f"https://www.youtube.com/watch?v={video_id}", "format": "json"},
            timeout=4.0,
        )
        if response.status_code == 200:
            title = str(response.json().get("title") or "").strip()
    except Exception:  # noqa: BLE001 - a missing title must not break the answer
        title = ""
    _YT_TITLES[video_id] = title
    return title


def youtube_cards(text: str) -> str:
    """Turn every YouTube link into a preview card: thumbnail, title, then the link."""
    if not text or "youtu" not in text:
        return text
    seen: set[str] = set()

    def replace(match: "re.Match[str]") -> str:
        video_id = match.group(1)
        if video_id in seen or f"img.youtube.com/vi/{video_id}" in text:
            return match.group(0) if video_id in seen else ""
        seen.add(video_id)
        url = f"https://www.youtube.com/watch?v={video_id}"
        title = _youtube_title(video_id)
        heading = f"**{title}**" if title else "**فيديو يوتيوب**"
        return (
            f"\n\n[![{title or 'YouTube'}](https://img.youtube.com/vi/{video_id}/hqdefault.jpg)]"
            f"({url})\n\n{heading}\n{url}\n"
        )

    return _YT_RE.sub(replace, text).strip()


def _numbers_in(text: str) -> list[str]:
    plain = (text or "").translate(_ARABIC_DIGITS).replace(",", "").replace("٬", "")
    return _NUMBER_RE.findall(plain)


def strip_unsourced_numbers(answer: str, hits: list[dict[str, Any]], language: str = "ar") -> str:
    """Drop any line whose numbers are not in the retrieved text.

    A rate carried over from general knowledge, or a range written with the wrong basis, is
    the one kind of answer a farmer can act on and lose a crop by. The prompt forbids it;
    this is the check that makes it true.
    """
    corpus = " ".join(str(hit.get("text", "")) for hit in hits).translate(_ARABIC_DIGITS)
    corpus = corpus.replace(",", "").replace("٬", "")
    corpus_numbers = set(_numbers_in(corpus))
    corpus_plain = corpus.lower()
    kept: list[str] = []
    dropped = 0
    for line in (answer or "").splitlines():
        numbers = [number for number in _numbers_in(line) if number not in corpus_numbers]
        months = [month for month in _MONTHS if month in line.lower() and month not in corpus_plain]
        if numbers or months:
            dropped += 1
            continue
        kept.append(line)
    if not dropped:
        return answer
    body = "\n".join(kept).strip()
    note = {
        "ar": "الأرقام اللي مش متأكدين منها اتشالت، والنقطة دي محتاجة مهندس من الجمعية.",
        "en": "Figures we cannot back up were removed; this point needs an association engineer.",
        "de": "Zahlen, die wir nicht belegen können, wurden entfernt; dieser Punkt braucht einen Berater des Verbands.",
    }.get(language, "Figures we cannot back up were removed.")
    return f"{body}\n\n{note}" if body else note


# What the answer says when the files hold nothing on the subject the question asked about:
# the crop is covered, this axis is not. Naming the subject keeps it honest without
# answering from a different one.
AXIS_NAMES = {
    "irrigation": {"ar": "الري", "en": "irrigation", "de": "zur Bewässerung"},
    "fertilization": {"ar": "التسميد", "en": "fertilising", "de": "zur Düngung"},
    "pest_control": {"ar": "المكافحة والأمراض", "en": "pest control and diseases", "de": "zu Pflanzenschutz und Krankheiten"},
    "harvest": {"ar": "الحصاد", "en": "harvesting", "de": "zur Ernte"},
    "post_harvest": {"ar": "ما بعد الحصاد والتخزين", "en": "post-harvest and storage", "de": "zu Nachernte und Lagerung"},
    "seeds": {"ar": "البذور والشتلات", "en": "seeds and seedlings", "de": "zu Saatgut und Jungpflanzen"},
    "environment": {"ar": "الاحتياجات البيئية والتربة", "en": "growing conditions and soil", "de": "zu Standort und Boden"},
    "overview": {"ar": "المعلومات العامة", "en": "the general record", "de": "zu den allgemeinen Angaben"},
    "services": {"ar": "خدمات الجمعية", "en": "association services", "de": "zu Verbandsleistungen"},
    "education": {"ar": "الإرشاد والتعليم", "en": "guidance and training", "de": "zu Beratung und Schulung"},
}

AXIS_GAP = {
    "ar": "مفيش في أدلة الجمعية تفاصيل كافية عن {axis} لمحصول {crop}. الأفضل إنك تكلم مهندس من الجمعية.",
    "en": "The association's guidance has no details on {axis} for {crop}. Best to talk to an association engineer.",
    "de": "Die Leitfäden des Verbands enthalten keine Einzelheiten {axis} für {crop}. Am besten sprichst du mit einem Ingenieur des Verbands.",
}


def axis_gap_answer(axes: list[str], language: str = "ar", crop: str = "") -> str:
    """The honest reply when the crop is known but the subject asked about is not covered."""
    lang = language if language in AXIS_GAP else "ar"
    names = [AXIS_NAMES.get(axis, {}).get(lang, axis) for axis in (axes or []) if axis]
    subject = " و ".join(names[:2]) if lang == "ar" else (", ".join(names[:2]) or names[0])
    subject = subject or AXIS_NAMES["irrigation"][lang]
    if not crop:
        crop = {"ar": "ده", "en": "this crop", "de": "diese Kultur"}[lang]
    return AXIS_GAP[lang].format(axis=subject, crop=crop)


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
    # The check runs whether or not the files answered: an answer written from general
    # knowledge has no source for any figure either.
    answer = strip_unsourced_numbers(answer, hits, language=lang)
    # One idea per line, an emoji that fits, short lines: the shape of an answer on a phone.
    answer = format_answer(answer, language=lang)
    answer = youtube_cards(answer)

    if not has_evidence:
        if not answer:
            answer = EMPTY_ANSWER[lang]
        return {
            "answer": for_farmer(answer),
            "has_evidence": False,
            "citations": [],
            "sources_block": "",
        }

    sources_block = build_sources_block(hits, language=lang)
    if sources_block and SOURCES_IN_ANSWER:
        answer = f"{answer}{sources_block}"
    return {
        "answer": for_farmer(answer),
        "has_evidence": True,
        "citations": citation_lines(hits, limit=10),
        "sources_block": sources_block,
    }
