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

from urllib.parse import quote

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
    "ar": "الحالة دي محتاجة رأي مهندس من الجمعية. كلم المهندس المختص على {phone}.",
    "en": "This case needs an association engineer. Call the specialist engineer on {phone}.",
    "de": "Dieser Fall braucht einen Ingenieur des Verbands. Ruf den zuständigen Ingenieur unter {phone} an.",
}

CLOSING_WITHOUT_PHONE = {
    "ar": "الحالة دي محتاجة رأي مهندس من الجمعية. كلم المهندس المختص.",
    "en": "This case needs an association engineer. Call the specialist engineer.",
    "de": "Dieser Fall braucht einen Ingenieur des Verbands. Ruf den zuständigen Ingenieur an.",
}

# Shown when there is nothing at all to say: the closing line on its own still helps.
# A general-knowledge answer says so, in its first line, before any advice. The farmer has to
# know whether he is reading the association's files or the model's general knowledge.
GENERAL_KNOWLEDGE_MARKER = {
    "ar": "الإجابة دي من معرفة عامة، مش من ملفات الجمعية.",
    "en": "This answer is general knowledge, not from the association's files.",
    "de": "Diese Antwort ist allgemeines Wissen, nicht aus den Dateien des Verbands.",
}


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


import re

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
    """Turn every YouTube link into a preview card: thumbnail, title, then the link.

    A link that already has a card is left alone, so the check can run twice.
    """
    if not text or "youtu" not in text:
        return text
    # The core cards the answer and the app calls this again on the way out: a card that is
    # already there is left exactly as it is, so the title is not printed twice.
    if "🎬" in text:
        return text
    seen: set[str] = set()

    def replace(match: "re.Match[str]") -> str:
        video_id = match.group(1)
        # Already carded once (this runs in the core and again in the app): keep the link,
        # do not add a second title line under it.
        if video_id in seen or f"youtube.com/watch?v={video_id}" in text.split(match.group(0))[0]:
            return match.group(0)
        seen.add(video_id)
        url = f"https://www.youtube.com/watch?v={video_id}"
        title = _youtube_title(video_id)
        # One plain line: the app renders the preview itself, and a markdown image with an
        # empty link shows up raw on the page when that rendering is skipped.
        return f"\n\n🎬 {title or 'فيديو من قناة الجمعية'}\n{url}\n"

    return _YT_RE.sub(replace, text).strip()


_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_MONTHS = (
    "يناير", "فبراير", "مارس", "أبريل", "ابريل", "مايو", "يونيو", "يوليو", "أغسطس", "اغسطس",
    "سبتمبر", "أكتوبر", "اكتوبر", "نوفمبر", "ديسمبر",
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december",
)
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")


def _numbers_in(text: str) -> list[str]:
    plain = (text or "").translate(_ARABIC_DIGITS).replace(",", "").replace("٬", "")
    return _NUMBER_RE.findall(plain)


def _is_our_contact_line(line: str) -> bool:
    """The handoff link is ours, not a figure to verify against the files.

    Its digits are a URL, so the number check would read them as an unsourced rate and
    delete the line that tells the farmer who to call.
    """
    return "ebda-wa" in line or "wa.me/" in line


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
        if _is_our_contact_line(line):
            kept.append(line)
            continue
        numbers = [number for number in _numbers_in(line) if number not in corpus_numbers]
        # A month the files never mention is the same hazard as a number: it reads as a
        # planting date the association gave, and it is not one.
        months = [month for month in _MONTHS if month in line.lower() and month not in corpus_plain]
        if numbers or months:
            dropped += 1
            continue
        kept.append(line)
    if not dropped:
        return answer
    # The farmer reads advice, not a note about our own bookkeeping: a dropped line simply
    # does not appear.
    return "\n".join(kept).strip()


# The subject the question named has nothing behind it. The reply is a handoff, not a
# report about what the association holds: the farmer wants the person who knows.
AXIS_NAMES = {
    "irrigation": {"ar": "الري", "en": "irrigation", "de": "Bewässerung"},
    "fertilization": {"ar": "التسميد", "en": "fertilising", "de": "Düngung"},
    "pest_control": {"ar": "المكافحة والأمراض", "en": "pest control and diseases", "de": "Pflanzenschutz"},
    "harvest": {"ar": "الحصاد", "en": "harvesting", "de": "Ernte"},
    "post_harvest": {"ar": "ما بعد الحصاد والتخزين", "en": "post-harvest and storage", "de": "Nachernte"},
    "seeds": {"ar": "البذور والشتلات", "en": "seeds and seedlings", "de": "Saatgut"},
    "environment": {"ar": "الاحتياجات البيئية والتربة", "en": "growing conditions and soil", "de": "Standort und Boden"},
    "overview": {"ar": "المعلومات العامة", "en": "the general record", "de": "die allgemeinen Angaben"},
    "services": {"ar": "خدمات الجمعية", "en": "association services", "de": "Verbandsleistungen"},
    "education": {"ar": "الإرشاد والتعليم", "en": "guidance and training", "de": "Beratung"},
}


def axis_gap_answer(axes: list[str], language: str = "ar", crop: str = "") -> str:
    """When the subject is not covered, the answer is the handoff line on its own."""
    return engineer_closing(language)


# A question the files do not answer gets one plain sentence first, then what the files do
# hold. The farmer asked something specific; hearing "I do not have that" beats a paragraph
# that circles the question and answers a neighbouring one.
# One sentence, and nothing else: no list of the crops the files do hold, because a farmer
# who asked about onions does not want to hear about tomatoes, and no money emoji on a reply
# that is not about money.
NO_ANSWER_ONE_LINE = {
    "ar": "معنديش معلومة عن {topic}.",
    "en": "I have no information about {topic}.",
    "de": "Dazu habe ich keine Angaben: {topic}.",
}
NO_ANSWER_TOPIC = {
    "ar": "الموضوع ده",
    "en": "that",
    "de": "dieses Thema",
}


# A market price is not in these files, and a production cost is not a price. The reply
# says both plainly instead of handing back a number from a feasibility study.
PRICE_LEAD = {
    "ar": "مفيش عندي أسعار. اللي عندي دراسة جدوى بتكاليف إنتاج مش سعر السوق النهارده.",
    "en": "I have no prices. What I have is a feasibility study with production costs, not today's market price.",
    "de": "Preise habe ich keine. Ich habe eine Machbarkeitsstudie mit Produktionskosten, nicht den heutigen Marktpreis.",
}

PRICE_COSTS = {
    "ar": "وفيها تكاليف إنتاج {crop} للفدان مش سعر بيع، وأقدر أطلعلك الأرقام اللي فيها لو تحب.",
    "en": "It does cover the production cost per feddan for {crop}, not a selling price; I can show those figures if you want.",
    "de": "Sie enthält die Produktionskosten je Feddan für {crop}, keinen Verkaufspreis; ich kann dir die Zahlen zeigen, wenn du willst.",
}


# The extractive fallback quotes the records as they are written, which is Arabic. For a
# reader who asked in English or German that is the wrong language, so the fallback says so
# instead of handing back an Arabic paragraph.
RETRY_IN_LANGUAGE = {
    "ar": "معلش، مش قادر أجمّع الرد دلوقتي. جرّب تسأل تاني بعد لحظة.",
    "en": "Sorry, I could not put the answer together just now. Ask me again in a moment.",
    "de": "Entschuldigung, ich konnte die Antwort gerade nicht zusammenstellen. Frag mich gleich noch einmal.",
}


# A model call that never comes back used to hang the whole page. Past the cap the turn
# gives up and says so, in the language of the question.
BUSY_IN_LANGUAGE = {
    "ar": "الخدمة مشغولة دلوقتي، جرّب تاني بعد شوية.",
    "en": "The service is busy right now. Try again in a moment.",
    "de": "Der Dienst ist gerade ausgelastet. Versuch es gleich noch einmal.",
}


def busy_reply(language: str = "ar") -> str:
    lang = language if language in i18n.SUPPORTED else i18n.DEFAULT_LANGUAGE
    return BUSY_IN_LANGUAGE[lang]


def retry_reply(language: str = "ar") -> str:
    lang = language if language in i18n.SUPPORTED else i18n.DEFAULT_LANGUAGE
    return RETRY_IN_LANGUAGE[lang]


def price_reply(language: str = "ar", crop: str = "", has_costs: bool = False) -> str:
    """No price is quoted here, and no cost figure is dressed up as one."""
    lang = language if language in i18n.SUPPORTED else i18n.DEFAULT_LANGUAGE
    body = PRICE_LEAD[lang]
    if has_costs:
        body += " " + PRICE_COSTS[lang].format(crop=crop or "")
    return body


# The crop names the files hold, said in the language the farmer asked in. A name with no
# entry here is left out of a non-Arabic list rather than dropped into it in Arabic.
CROP_IN_ENGLISH = {
    "الطماطم": "tomatoes", "البصل": "onions", "اليانسون": "anise", "العنب": "grapes",
    "الشمر": "fennel", "البرتقال": "oranges", "المانجا": "mango", "الأرز": "rice",
    "الارز": "rice", "القمح": "wheat", "الذرة": "maize", "الفلفل": "peppers",
    "الباذنجان": "aubergine", "الخيار": "cucumber", "البطاطس": "potatoes",
    "الفراولة": "strawberries", "الزيتون": "olives", "السمسم": "sesame",
    "الكمون": "cumin", "الكزبرة": "coriander", "الحمص": "chickpeas", "العدس": "lentils",
    "الزراعة العضوية": "organic farming", "حلقات تدريبية": "training sessions",
    "الأسمدة والكمبوست": "fertilisers and compost", "الاسمدة والكمبوست": "fertilisers and compost",
    "الأجروفورست": "agroforestry", "الاجروفورست": "agroforestry",
    "خدمات الجمعية": "association services", "الأرز": "rice",
}
CROP_IN_GERMAN = {
    "الطماطم": "Tomaten", "البصل": "Zwiebeln", "اليانسون": "Anis", "العنب": "Weintrauben",
    "الشمر": "Fenchel", "البرتقال": "Orangen", "المانجا": "Mango", "الأرز": "Reis",
    "الارز": "Reis", "القمح": "Weizen", "الذرة": "Mais", "الفلفل": "Paprika",
    "الباذنجان": "Aubergine", "الخيار": "Gurke", "البطاطس": "Kartoffeln",
    "الفراولة": "Erdbeeren", "الزيتون": "Oliven", "السمسم": "Sesam",
    "الكمون": "Kümmel", "الكزبرة": "Koriander", "الحمص": "Kichererbsen", "العدس": "Linsen",
    "الزراعة العضوية": "ökologischer Anbau", "حلقات تدريبية": "Schulungen",
    "الأسمدة والكمبوست": "Dünger und Kompost", "الاسمدة والكمبوست": "Dünger und Kompost",
    "الأجروفورست": "Agroforstwirtschaft", "الاجروفورست": "Agroforstwirtschaft",
    "خدمات الجمعية": "Leistungen des Verbands",
}


def localize_crop(crop: str, language: str = "ar") -> str:
    """One crop name in the language of the answer."""
    name = (crop or "").strip()
    if not name or language == "ar":
        return name
    table = CROP_IN_GERMAN if language == "de" else CROP_IN_ENGLISH
    return table.get(name, "")


def localize_topics(names: list[str] | None, language: str = "ar") -> list[str]:
    """A list of subjects in the language of the answer, Arabic names left out when foreign."""
    items = [str(name or "").strip() for name in (names or [])]
    items = [name for name in items if name]
    if language == "ar":
        return items
    table = CROP_IN_GERMAN if language == "de" else CROP_IN_ENGLISH
    out: list[str] = []
    for name in items:
        translated = table.get(name)
        if translated and translated not in out:
            out.append(translated)
    return out


def no_answer_reply(
    language: str = "ar",
    crop: str = "",
    subjects: list[str] | None = None,
    available: list[str] | None = None,
    question: str = "",
) -> str:
    """The answer when the files hold nothing for this question: one sentence.

    ``subjects`` and ``available`` are accepted and ignored on purpose. Listing the crops the
    files do cover reads as a shrug and buries the one thing the farmer needs, which is a
    person to ask. The engineer closing line carries the number, and when a handoff number is
    configured the question travels with a WhatsApp button so the farmer does not retype it.
    """
    lang = language if language in i18n.SUPPORTED else i18n.DEFAULT_LANGUAGE
    topic = (crop or "").strip() or NO_ANSWER_TOPIC[lang]
    line = NO_ANSWER_ONE_LINE[lang].format(topic=topic)
    # The WhatsApp button is appended at the end of the turn, after the answer is formatted:
    # line formatting would wrap the tag and put an emoji in front of it.
    return with_engineer_closing(line, language=lang, grounded=False)


def whatsapp_question_link(question: str, language: str = "ar") -> str:
    """A wa.me link that opens WhatsApp with the farmer's own question already written."""
    number = (os.environ.get("HANDOFF_WHATSAPP_NUMBER") or "").strip()
    digits = re.sub(r"[^\d]", "", number)
    body = (question or "").strip()
    if not digits or not body:
        return ""
    label = {
        "ar": "📱 ابعت سؤالك للمهندس على واتساب",
        "en": "📱 Send your question to the engineer on WhatsApp",
        "de": "📱 Schicken Sie Ihre Frage dem Ingenieur per WhatsApp",
    }.get(language, "📱 WhatsApp")
    return (
        f'<a class="ebda-wa" href="https://wa.me/{digits}?text={quote(body)}" '
        f'target="_blank" rel="noopener">{label}</a>'
    )


# A reply that hedges its own coverage gets the handoff line underneath it, so a partial
# answer still ends with a person to call.
_HEDGES = (
    "مش مغطية", "مش مغطي", "مش متغطي", "غير مغطى", "مش موجود عندنا", "مش عندنا تفاصيل",
    "not covered", "does not cover", "no details", "not available",
    "nicht abgedeckt", "keine Einzelheiten", "nicht enthalten",
)


def hedges_coverage(text: str) -> bool:
    low = (text or "").lower()
    return any(hedge in low for hedge in _HEDGES)



# What the model says about its own evidence is not advice: "(حسب المقطع)" and its cousins
# are our bookkeeping showing through. A range that opens and closes on the same month is a
# misread date ("من منتصف أغسطس إلى منتصف أغسطس"), and a wrong planting date costs a season.
_META_NOTE = re.compile(
    r"\s*\((?:[^()]*?(?:حسب المقطع|من المقطع|حسب الملف|من الملف|حسب السجلات|من السجلات|حسب المصدر|من المصدر)[^()]*?)\)",
    re.IGNORECASE,
)
_MONTH_NAMES = (
    "يناير", "فبراير", "مارس", "أبريل", "ابريل", "مايو", "يونيو", "يوليو", "أغسطس", "اغسطس",
    "سبتمبر", "أكتوبر", "اكتوبر", "نوفمبر", "ديسمبر",
)
_SAME_MONTH_RANGE = re.compile(
    r"من\s+(?:منتصف\s+|أول\s+|بداية\s+|نهاية\s+|آخر\s+)?(?:شهر\s+)?(" + "|".join(_MONTH_NAMES) + r")"
    r"\s+إلى\s+(?:منتصف\s+|أول\s+|بداية\s+|نهاية\s+|آخر\s+)?(?:شهر\s+)?(" + "|".join(_MONTH_NAMES) + r")"
)


# A PDF that lays a range out right-to-left can hand back "كل 12 7يوم" for "كل 7-12 يوم".
# Two bare numbers in a row before a unit are that case and nothing else.
_SPLIT_RANGE = re.compile(
    r"(\d+)\s+(\d+)(?=\s?(?:يوم|یوم|شهر|شھر|أسبوع|اسبوع|سم|كجم|كیلو|كيلو|طن|جرام|لتر|م3))"
)
_BRACKET_NOTE = re.compile(r"^\s*\[[^\]\n]{0,80}\]\s*$")


def _repair_split_range(match: "re.Match[str]") -> str:
    first, second = int(match.group(1)), int(match.group(2))
    if first > second:
        return f"{second}-{first} "
    return match.group(0)


_OCR_GLITCHES = (
    ("وكجم", "كجم"), ("و كجم", "كجم"), ("وكيلو", "كيلو"), ("وكجم/", "كجم/"),
)


def _question_words(question: str) -> set[str]:
    words = set()
    for term in re.findall(r"[\w\u0600-\u06FF]{2,}", (question or "").lower()):
        if term.startswith("ال"):
            term = term[2:]
        if term not in {"ما", "هو", "هي", "ايه", "إيه", "عن", "في", "من", "على", "كيف", "ازاي", "إزاي"}:
            words.add(term)
    return words


def clean_model_text(text: str, question: str = "") -> str:
    """The answer without our own bookkeeping and without a date range that contradicts itself."""
    body = _META_NOTE.sub("", text or "")
    for wrong, right in _OCR_GLITCHES:
        body = body.replace(wrong, right)
    # Invisible joiners sit inside words in extracted PDF text and stop a unit from being
    # recognised next to its number.
    body = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", body)
    body = _SPLIT_RANGE.sub(_repair_split_range, body)
    # A bracketed chunk label ("[فيديو إرشادي EBDA]") is bookkeeping, not a sentence.
    body = "\n".join(
        line for line in body.splitlines() if not _BRACKET_NOTE.match(line)
    )
    # Drop the broken clause, not the line: the line usually carries a second, correct date.
    out: list[str] = []
    for line in body.splitlines():
        match = _SAME_MONTH_RANGE.search(line)
        if match and match.group(1) == match.group(2):
            start, end = match.span()
            tail = line[end:]
            stop = len(tail)
            for sep in ("،", ".", "؛"):
                at = tail.find(sep)
                if at != -1:
                    stop = min(stop, at + 1)
            line = (line[:start] + tail[stop:]).strip(" ،؛.")
        out.append(line)
    # The opening heading has to describe the question. A heading that shares no word with
    # it ("الزراعة (محصول البصل)" over a watering answer) mislabels the whole answer.
    words = _question_words(question)
    if words:
        for index, line in enumerate(out):
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("**") and stripped.endswith("**"):
                heading = re.sub(r"[*:_()\[\]]", " ", stripped).lower()
                if not any(word in heading for word in words):
                    out[index] = ""
            break
    return "\n".join(line for line in out if line.strip() or line == "").strip()

def finalize_answer(
    raw_answer: str,
    hits: list[dict[str, Any]],
    channel: str = "widget",
    language: str = "ar",
    question: str = "",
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
    answer = clean_model_text(answer, question)
    answer = strip_unsourced_numbers(answer, hits, language=lang)
    # One idea per line, an emoji that fits, short lines: the shape of an answer on a phone.
    answer = format_answer(answer, language=lang)
    answer = youtube_cards(answer)

    closing = engineer_closing(lang)
    if hedges_coverage(answer) and closing and closing not in answer:
        # A partial answer ends with a person to call, not with a note about coverage.
        answer = f"{answer}\n\n{closing}"

    if not has_evidence:
        if not answer:
            answer = EMPTY_ANSWER[lang]
        return {
            "answer": for_farmer(answer),
            "has_evidence": False,
            "citations": [],
            "sources_block": "",
        }

    if hedges_coverage(answer) and closing and closing not in answer:
        answer = f"{answer}\n\n{closing}"
    sources_block = build_sources_block(hits, language=lang)
    if sources_block and SOURCES_IN_ANSWER:
        answer = f"{answer}{sources_block}"
    return {
        "answer": for_farmer(answer),
        "has_evidence": True,
        "citations": citation_lines(hits, limit=10),
        "sources_block": sources_block,
    }
