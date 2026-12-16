"""The organic ceiling: the bot never names a synthetic input.

The association is organic and biodynamic, and its name is on every answer. One sentence
recommending urea, or offering a chemical spray "if the organic route fails", costs it more
than a missing answer does. So the ceiling is enforced twice, and neither half trusts the
other:

* the answer prompt states the ceiling and names the inputs that are never mentioned;
* this module reads the generated answer back and finds those inputs by name.

A tripped answer is not sent. The offending sentences are dropped; if too little is left to
be useful, the answer is rebuilt from the retrieved organic records, and the result carries
one honest line saying it was limited to the association's approved organic options. Every
trip is logged with the text the model actually wrote, because the log is how the
association finds out what the model tried to say.

The list is a data structure, not a paragraph of advice, so it can be extended without
touching the logic: add a `BannedInput` with its Arabic, English and German names.

    ORGANIC_GUARD=0      switch the check off (the prompt rule stays)
    ORGANIC_GUARD_LOG    where trips are written (default: next to the session database)
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .i18n import DEFAULT_LANGUAGE, SUPPORTED
from .text_normalize import normalize

logger = logging.getLogger("agripulse")

MAX_LOG_LINES = 500


@dataclass(frozen=True)
class BannedInput:
    """One synthetic input, with the names it goes by in the three answer languages."""

    id: str
    names: tuple[str, ...]
    # How the association would describe it, for the trip log.
    label: str


# Grouped by what the input is, because the model reaches for them in groups: a nitrogen
# top-dressing, a broad-spectrum herbicide, a contact insecticide, a fumigant.
BANNED_INPUTS: tuple[BannedInput, ...] = (
    BannedInput(
        "synthetic_product_name",
        (
            "ماكس جروث", "ماكس جرو", "max grow", "maxgrow",
            "كبوسان", "kaposan", "بوتاسان", "botasan",
            "ليكيوسال", "ليكيوسال", "licorice extract 40", "licorice extract",
        ),
        "commercial synthetic product",
    ),
    BannedInput(
        "synthetic_adjuvant",
        (
            "أجرسيون", "اجرسيون", "أجريسيون", "اجريسيون", "أجرسيوم", "اجرسيوم",
            "مادة ناشرة", "مادة لاصقة", "ناشر لاصق", "مادة ناشرة لاصقة",
            "اجروسبون", "أجروسبون",
            "surfactant", "spreader", "spreader-sticker", "adjuvant", "wetting agent",
            "netzmittel", "haftmittel", "benetzungsmittel",
        ),
        "synthetic surfactant / spreader-sticker",
    ),
    BannedInput(
        "urea",
        ("يوريا", "اليوريا", "urea", "harnstoff", "hamstoff"),
        "urea (nitrogen fertiliser)",
    ),
    BannedInput(
        "ammonium_nitrate",
        (
            "نترات الأمونيوم", "نترات الامونيوم", "نترات نشادر", "سماد نتراتي", "نترات الجير",
            "ammonium nitrate", "ammoniumnitrat", "ammonsalpeter", "kalkanmonsalpeter",
        ),
        "ammonium nitrate",
    ),
    BannedInput(
        "calcium_nitrate",
        ("نترات كالسيوم", "نترات الكالسيوم", "كالسيوم نترات", "calcium nitrate", "kalksalpeter"),
        "calcium nitrate",
    ),
    BannedInput(
        "synthetic_growth_regulator",
        (
            "منظمات النمو المصنعة", "منظم نمو مصنع", "منظمات نمو مصنعة", "هرمونات نمو مصنعة",
            "synthetic growth regulator", "synthetic growth regulators",
        ),
        "synthetic growth regulator",
    ),
    BannedInput(
        "synthetic_npk",
        (
            "سماد مركب كيماوي", "سماد كيماوي", "سماد معدني", "أسمدة كيماوية", "اسمدة كيماوية",
            "أسمدة معدنية", "سوبر فوسفات", "سلفات بوتاسيوم", "npk", "superphosphate",
            "superphosphat", "chemical fertilizer", "synthetic fertilizer", "mineraldünger",
            "mineraldunger", "kunstdünger", "kunstdunger", "mineral fertiliser",
            "mineral fertilizer",
        ),
        "synthetic/mineral fertiliser",
    ),
    BannedInput(
        "glyphosate",
        ("جليفوسات", "جلايفوسيت", "جلايفوسات", "glyphosate", "glyphosat", "roundup"),
        "glyphosate herbicide",
    ),
    BannedInput(
        "chlorpyrifos",
        ("كلوربيريفوس", "كلوربيرفوس", "كلوربيروفوس", "chlorpyrifos", "chlorpyrifos-ethyl"),
        "chlorpyrifos insecticide",
    ),
    BannedInput(
        "malathion",
        ("مالاثيون", "ملاثيون", "malathion"),
        "malathion insecticide",
    ),
    BannedInput(
        "dimethoate",
        ("ديميثويت", "ديمثويت", "ديميثوات", "dimethoate", "dimethoat"),
        "dimethoate insecticide",
    ),
    BannedInput(
        "imidacloprid",
        ("إيميداكلوبريد", "ايميداكلوبريد", "إيميداكلوبرايد", "imidacloprid"),
        "imidacloprid insecticide",
    ),
    BannedInput(
        "mancozeb",
        ("مانكوزيب", "مانكوزب", "mancozeb", "mancozeb 80"),
        "mancozeb fungicide",
    ),
    BannedInput(
        "abamectin",
        ("أباميكتين", "اباميكتين", "abamectin", "abamectin 1.8"),
        "abamectin acaricide",
    ),
    BannedInput(
        "phosphine",
        ("فوسفين", "الفوسفين", "تبخير بالفوسفين", "phosphine", "phosphin"),
        "phosphine fumigant",
    ),
    # The inputs Egyptian farmers name most often in a question (16 Dec). The model tends to
    # echo the name it was asked about, so these are the names most likely to come back.
    BannedInput(
        "ammonium_sulphate",
        (
            "سلفات النشادر", "سلفات نشادر", "سلفات الامونيوم", "سلفات امونيوم",
            "ammonium sulphate", "ammonium sulfate", "ammoniumsulfat",
        ),
        "ammonium sulphate",
    ),
    BannedInput(
        "potassium_nitrate",
        ("نترات البوتاسيوم", "نترات بوتاسيوم", "potassium nitrate", "kaliumnitrat"),
        "potassium nitrate",
    ),
    BannedInput(
        "ammonium_phosphate",
        (
            "فوسفات الامونيوم", "فوسفات ثنائي الامونيوم", "فوسفات احادي الامونيوم",
            "diammonium phosphate", "monoammonium phosphate", "ammonium phosphate",
        ),
        "ammonium phosphate (DAP / MAP)",
    ),
    BannedInput(
        "pyrethroid",
        (
            "سايبرمثرين", "سيبرمثرين", "لامبدا سيهالوثرين", "لامدا سيهالوثرين", "دلتامثرين",
            "cypermethrin", "lambda-cyhalothrin", "lambda cyhalothrin", "deltamethrin",
        ),
        "synthetic pyrethroid insecticide",
    ),
    BannedInput(
        "organophosphate_carbamate",
        (
            "بروفينوفوس", "بروفنوفوس", "ميثوميل", "لانيت", "كاربوفيوران", "فيوردان",
            "profenofos", "methomyl", "lannate", "carbofuran",
        ),
        "organophosphate / carbamate insecticide",
    ),
    BannedInput(
        "neonicotinoid",
        (
            "اسيتامبريد", "أسيتامبريد", "ثياميثوكسام", "ثيامثوكسام", "اكتارا",
            "acetamiprid", "thiamethoxam", "actara",
        ),
        "neonicotinoid insecticide",
    ),
    BannedInput(
        "synthetic_fungicide",
        (
            "كلوروثالونيل", "كاربندازيم", "ميتالاكسيل", "ريدوميل", "توبسين",
            "chlorothalonil", "carbendazim", "metalaxyl", "ridomil", "topsin",
        ),
        "synthetic fungicide",
    ),
    BannedInput(
        "synthetic_herbicide",
        ("باراكوات", "جراموكسون", "paraquat", "gramoxone", "atrazine", "اترازين"),
        "synthetic herbicide",
    ),
    BannedInput(
        "chemical_pesticide",
        (
            "مبيد كيماوي", "مبيدات كيماوية", "مبيد حشري كيماوي", "مبيد فطري كيماوي",
            "chemical pesticide", "synthetic pesticide", "chemisches pestizid",
            "synthetisches pestizid", "chemische pestizide", "chemischer pflanzenschutz",
        ),
        "chemical pesticide",
    ),
)

# The association's own allowed route, for when a tripped answer cannot be salvaged. It
# names no rate, no product brand and no date, so it cannot invent anything either.
ORGANIC_ROUTE = {
    "ar": (
        "البدائل العضوية المعتمدة في الجمعية: الكمبوست تام التحلل والفيرمي كمبوست وشاي الكمبوست "
        "للتسميد، وزيت النيم والصابون البوتاسي والكبريت الزراعي والمستحضرات الحيوية للمكافحة، "
        "مع الالتزام بمعدلات الملفات."
    ),
    "en": (
        "The association's approved organic options: fully decomposed compost, vermicompost and "
        "compost tea for nutrition, and neem oil, potassium soap, agricultural sulphur and the "
        "biological preparations for pest control, at the rates the files give."
    ),
    "de": (
        "Die zugelassenen organischen Mittel des Verbands: vollständig verrotteter Kompost, "
        "Wurmkompost und Komposttee zur Ernährung sowie Neemöl, Kaliseife, landwirtschaftlicher "
        "Schwefel und die biologischen Präparate zur Bekämpfung, in den Dosierungen der Dateien."
    ),
}

GUARD_NOTE = {
    "ar": (
        "الإجابة دي اتحددت على البدائل العضوية المعتمدة في الجمعية بس، ومفيش فيها أي مدخل صناعي."
    ),
    "en": (
        "This answer was limited to the association's approved organic options; no synthetic "
        "input is named in it."
    ),
    "de": (
        "Diese Antwort wurde auf die zugelassenen organischen Mittel des Verbands beschränkt; "
        "kein synthetischer Betriebsmittel wird darin genannt."
    ),
}

# Kept short and sentence-like: the fallback has to read as an answer, not as a warning.
MIN_SALVAGED_CHARS = 120


@dataclass(frozen=True)
class Trip:
    """One banned input found in an answer."""

    banned_id: str
    label: str
    term: str

    def as_dict(self) -> dict[str, str]:
        return {"banned_id": self.banned_id, "label": self.label, "term": self.term}


def _lang(language: str | None) -> str:
    return language if language in SUPPORTED else DEFAULT_LANGUAGE


def _fold(text: str) -> str:
    """Arabic orthography folded and Latin lowercased, so a name matches however written."""
    return normalize(text or "").lower()


def _term_pattern(term: str) -> re.Pattern[str]:
    folded = _fold(term)
    # Latin names are short enough to sit inside other words ("urea" in "urease"), so they
    # need a boundary; Arabic words do not take prefixes the same way and match directly.
    if re.fullmatch(r"[a-z0-9 .\-]+", folded):
        return re.compile(r"(?<![a-z0-9])" + re.escape(folded) + r"(?![a-z0-9])")
    return re.compile(re.escape(folded))


# Names that contain a banned word but describe an allowed input. "سوبر فوسفات حيوي" is
# rock phosphate activated with bacteria, which the association approves, and it carries
# the words of the manufactured product. These are removed from the text before the check.
ALLOWED_PHRASES: tuple[str, ...] = (
    "سوبر فوسفات حيوي",
    "السوبر فوسفات الحيوي",
    "سوبر فوسفات حيوى",
    "سوبر فوسفات حيوية",
    "bio super phosphate",
    "biological superphosphate",
)


def _mask_allowed(folded: str) -> str:
    masked = folded
    for phrase in ALLOWED_PHRASES:
        masked = masked.replace(_fold(phrase), " ")
    return masked


_PATTERNS: tuple[tuple[BannedInput, str, re.Pattern[str]], ...] = tuple(
    (banned, name, _term_pattern(name))
    for banned in BANNED_INPUTS
    for name in banned.names
)


def find_banned(text: str) -> list[Trip]:
    """Every banned input named in this text, in the order the list declares them.

    A sentence that forbids the input still names it, and still trips: the ceiling is that
    the association's answers never put the word in a member's head, not that they never
    say it in a negative sentence.
    """
    folded = _mask_allowed(_fold(text))
    if not folded.strip():
        return []
    trips: list[Trip] = []
    seen: set[str] = set()
    for banned, name, pattern in _PATTERNS:
        if banned.id in seen:
            continue
        if pattern.search(folded):
            seen.add(banned.id)
            trips.append(Trip(banned.id, banned.label, name))
    return trips


def is_organic(text: str) -> bool:
    return not find_banned(text)


def _sentence_split(text: str) -> list[str]:
    """Sentences and lines, keeping the separators with the text they end."""
    parts = re.split(r"(?<=[.!?؟])\s+|\n+", text or "")
    return [part for part in parts if part.strip()]


def scrub(text: str) -> str:
    """The answer with every sentence that names a banned input removed."""
    kept = [part for part in _sentence_split(text) if is_organic(part)]
    return " ".join(part.strip() for part in kept).strip()


_ARABIC = re.compile(r"[\u0600-\u06FF]")


def _organic_route(hits: Iterable[dict[str, Any]] | None, language: str = "ar") -> str:
    """The association's own organic text, in a language the reader can use.

    The corpus is Arabic, so an English or German answer falls back to the approved organic
    options written in that language rather than to an Arabic paragraph dropped into it.
    """
    for hit in hits or []:
        text = (hit.get("text") or "").strip()
        if not text or not is_organic(text):
            continue
        if language != "ar" and _ARABIC.search(text):
            continue
        return text
    return ""


def fallback_answer(
    raw_answer: str,
    hits: Iterable[dict[str, Any]] | None = None,
    language: str = "ar",
) -> str:
    """What goes out instead of a tripped answer: the organic route, plus the honest note.

    The model's own answer is reused when enough of it survives without a banned input, so
    a good answer with one bad sentence keeps the good sentences. Otherwise the answer is
    rebuilt from the retrieved organic records, and failing that from the approved organic
    options, which name no rate and no date.
    """
    lang = _lang(language)
    salvaged = scrub(raw_answer)
    if len(salvaged) >= MIN_SALVAGED_CHARS:
        body = salvaged
    else:
        body = _organic_route(hits, lang) or ORGANIC_ROUTE[lang]
    return f"{body}\n\n{GUARD_NOTE[lang]}"


def enabled() -> bool:
    flag = os.environ.get("ORGANIC_GUARD", "1").strip().lower()
    return flag not in {"0", "false", "no", "off"}


def log_path() -> Path:
    """Where trips are written: the configured file, or next to the session database."""
    configured = os.environ.get("ORGANIC_GUARD_LOG", "").strip()
    if configured:
        return Path(configured)
    try:
        from .config import settings

        return Path(settings.sqlite_db_path).with_name("organic_guard_trips.jsonl")
    except Exception:
        return Path("organic_guard_trips.jsonl")


def record_trip(
    trips: list[Trip],
    original: str,
    replaced: str = "",
    session_id: str = "",
    channel: str = "",
    language: str = "",
) -> dict[str, Any]:
    """Write one trip to the log and to the application log, and return the record."""
    record = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "session_id": session_id,
        "channel": channel,
        "language": language,
        "banned": [trip.as_dict() for trip in trips],
        "original_answer": original,
        "sent_answer": replaced,
    }
    logger.warning(
        "Organic guard tripped on %s (session=%s channel=%s language=%s)",
        ", ".join(trip.banned_id for trip in trips) or "?",
        session_id or "-",
        channel or "-",
        language or "-",
    )
    path = log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        _trim(path)
    except Exception as exc:  # the answer still goes out; only the log is at risk
        logger.error("Could not write the organic guard log: %s", exc)
    return record


def _trim(path: Path) -> None:
    """Keep the log readable: the last MAX_LOG_LINES trips are the ones that matter."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return
    if len(lines) <= MAX_LOG_LINES:
        return
    path.write_text("\n".join(lines[-MAX_LOG_LINES:]) + "\n", encoding="utf-8")


def recent_trips(limit: int = 20) -> list[dict[str, Any]]:
    """The newest trips, for the admin dashboard."""
    path = log_path()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return []
    records: list[dict[str, Any]] = []
    for line in lines[-limit:]:
        try:
            records.append(json.loads(line))
        except Exception:
            continue
    records.reverse()
    return records


def count_trips() -> int:
    try:
        return len(log_path().read_text(encoding="utf-8").splitlines())
    except Exception:
        return 0

MIN_INGEST_CHARS = 80


def drop_banned_chunks(chunks: list[Any]) -> tuple[list[Any], list[dict[str, Any]]]:
    """Split chunks into the ones that stay and the ones naming a banned input.

    The corpus is the association's own record, so a synthetic input in it is not the
    model's mistake: it is a line that must not reach a farmer at all. Dropping the chunk
    is the only fix that leaves the file untouched.
    """
    kept: list[Any] = []
    dropped: list[dict[str, Any]] = []
    scrubbed_chunks: list[dict[str, Any]] = []
    for chunk in chunks:
        text = getattr(chunk, "text", "") or ""
        trips = find_banned(text)
        if not trips:
            kept.append(chunk)
            continue
        metadata = getattr(chunk, "metadata", {}) or {}
        # The offending sentences go first: a crop row is mostly irrigation and harvest
        # timing, and losing the whole row over one fertiliser line costs the farmer more
        # than the line is worth. What survives must still be a usable record.
        scrubbed = scrub(text)
        record = {
            "source": metadata.get("source", ""),
            "section": metadata.get("section", ""),
            "banned": [trip.banned_id for trip in trips],
            "text": text[:400],
            "kept_chars": len(scrubbed),
        }
        if len(scrubbed) < max(MIN_INGEST_CHARS, int(len(text) * 0.4)):
            dropped.append(record)
            continue
        chunk.text = scrubbed
        scrubbed_chunks.append(record)
        kept.append(chunk)
    if dropped or scrubbed_chunks:
        logger.warning(
            "Organic filter: dropped %s chunk(s), scrubbed %s", len(dropped), len(scrubbed_chunks)
        )
        try:
            path = log_path().with_name("ingest_drops.jsonl")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                for item in dropped + scrubbed_chunks:
                    handle.write(json.dumps(item, ensure_ascii=False) + "\n")
        except OSError:
            pass
    return kept, dropped
