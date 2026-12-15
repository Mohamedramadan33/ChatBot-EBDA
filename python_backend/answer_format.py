"""How an answer is laid out: one idea per line, a fitting emoji, short lines.

The farmer reads on a phone, in a hurry, sometimes in the field. A dense paragraph buries
the advice, so every point gets its own line, an emoji that says what kind of point it is,
and a line short enough to read without losing the place.

The voice note is the opposite surface: the reader reads emoji out loud, so the spoken text
is plain sentences with no markup. `for_speech` is the one conversion for that.

Nothing here changes the wording. It only decides where the lines break and which emoji
leads a line, so the number guard and the content rules still see the same text.
"""
from __future__ import annotations

import re

MAX_LINE = 120

# The kind of point, from the words it uses, in the three languages the advisor speaks.
EMOJI_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("⚠️", ("تحذير", "ممنوع", "خطر", "احترس", "ضرر", "warn", "avoid", "danger", "caution",
            "never", "vorsicht", "nicht ", "gefahr", "schaden")),
    ("💧", ("ري", "ماء", "مياه", "رطوبة", "irrig", "water", "moist", "bewässer", "wasser", "feucht")),
    ("🐛", ("آف", "حشر", "مرض", "أمراض", "مكافح", "فطر", "pest", "disease", "insect", "fung",
            "schädl", "krankheit", "pilz", "befall")),
    ("✂️", ("حصاد", "حصد", "قطف", "جمع المحصول", "harvest", "ernte", "pflück", "schnitt")),
    ("📦", ("تخزين", "مخزن", "تبريد", "تعبئة", "تداول", "storage", "store", "lager", "kühl",
            "verpack", "transport")),
    ("💰", ("اقتصاد", "تكلفة", "سعر", "ربح", "تسويق", "cost", "price", "econom", "profit",
            "market", "kosten", "preis", "gewinn", "vermarkt")),
    ("🌱", ("تسميد", "سماد", "كمبوست", "خصوبة", "تربة", "بذور", "شتل", "زراعة", "نمو",
            "fertil", "compost", "nutrient", "soil", "seed", "plant", "growth", "düng",
            "boden", "saat", "wachstum", "nährstoff")),
)
DEFAULT_EMOJI = "🌿"

_EMOJI_RE = re.compile(
    "[" "\U0001F300-\U0001FAFF" "\U0001F000-\U0001F2FF" "\u2600-\u27BF"
    "\uFE0F" "\u200D" "\U0001F900-\U0001F9FF" "]"
)
_LEAD_EMOJI = re.compile(r"^[\s\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]*")
_MD_BOLD = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_BULLET = re.compile(r"^\s*(?:[-*•·▪◦‣–—]|\d+[.)])\s*")
_HTML = re.compile(r"<[^>]+>")
_SENTENCE = re.compile(r"(?<=[.!?؟।])\s+|(?<=[؛])\s+")
_HEADING = re.compile(r"^\s*(?:\*\*|__)?\s*([^:\n]{2,60}?)\s*(?:\*\*|__)?\s*:\s*$")


def pick_emoji(line: str) -> str:
    """The emoji that fits this point: the subject it opens with, or a warning anywhere."""
    low = (line or "").lower()
    best: tuple[int, str] | None = None
    for emoji, words in EMOJI_RULES:
        if emoji == "⚠️":
            continue
        for word in words:
            at = low.find(word)
            if at >= 0 and (best is None or at < best[0]):
                best = (at, emoji)
    warning = any(word in low for word in dict(EMOJI_RULES)["⚠️"])
    if warning and (best is None or best[0] > 0):
        return "⚠️"
    return best[1] if best else DEFAULT_EMOJI


def _strip_lead_emoji(line: str) -> str:
    return _LEAD_EMOJI.sub("", line, count=1).strip()


def _wrap(line: str, width: int = MAX_LINE) -> list[str]:
    """Break one long line at word boundaries, keeping every number with its unit."""
    words = line.split()
    if len(line) <= width or not words:
        return [line]
    out: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if len(candidate) <= width:
            current = candidate
        else:
            out.append(current)
            current = word
    out.append(current)
    return out


CONTINUATION = "\u2003"  # an em space: the line continues the point above it


def _split_points(line: str) -> list[str]:
    """A long line holding several sentences becomes one line per sentence.

    A wrapped piece keeps a continuation mark so the renderer knows it belongs to the point
    above and must not get an emoji of its own.
    """
    if len(line) <= MAX_LINE:
        return [line]
    pieces = [piece.strip() for piece in _SENTENCE.split(line) if piece.strip()]
    if len(pieces) <= 1:
        wrapped = _wrap(line)
        return [wrapped[0]] + [f"{CONTINUATION}{piece}" for piece in wrapped[1:]]
    out: list[str] = []
    for piece in pieces:
        wrapped = _wrap(piece)
        out.append(wrapped[0])
        out.extend(f"{CONTINUATION}{part}" for part in wrapped[1:])
    return out


# In a right-to-left line a figure with a hyphen or a percent sign can be drawn in the wrong
# order ("4-5" as "5-4"). Wrapping the run in a left-to-right isolate keeps its own order
# without changing the line's direction.
_LATIN_OR_NUMBER = re.compile(r"[A-Za-z][A-Za-z0-9.\-–_]*|[0-9][0-9.,%/:\-–]*")
LRI, PDI = "\u2066", "\u2069"


_URL = re.compile(r"https?://\S+")
_ARABIC = re.compile(r"[\u0600-\u06FF]")



# "كل 12 7يوم" is a range the PDF laid out right-to-left. Two bare numbers before a unit are
# that case and nothing else, so the shorter one leads. Applied here as well as in the answer
# cleaner: this is the last pass every answer goes through.
_SPLIT_RANGE = re.compile(
    r"(\d+)\s+(\d+)(?=\s?(?:يوم|یوم|شهر|شھر|أسبوع|اسبوع|سم|كجم|كیلو|كيلو|طن|جرام|لتر|م3))"
)
_BIDI_MARKS = re.compile(r"[\u200b\u200c\u200d\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]")


def repair_split_ranges(line: str) -> str:
    line = _BIDI_MARKS.sub("", line)

    def _fix(match: "re.Match[str]") -> str:
        first, second = int(match.group(1)), int(match.group(2))
        return f"{second}-{first} " if first > second else match.group(0)

    return _SPLIT_RANGE.sub(_fix, line)

def isolate_runs(line: str) -> str:
    """Keep figures and Latin names in their own order inside an Arabic line.

    A URL is left exactly as written: the card renderer matches it, and a broken link is worse
    than a reordered figure.
    """
    if not line or not _ARABIC.search(line):
        # An English or German line needs no isolate: the words are already in reading order.
        return line
    pieces: list[str] = []
    last = 0
    for match in _URL.finditer(line):
        pieces.append(_LATIN_OR_NUMBER.sub(lambda m: f"{LRI}{m.group(0)}{PDI}", line[last:match.start()]))
        pieces.append(match.group(0))
        last = match.end()
    pieces.append(_LATIN_OR_NUMBER.sub(lambda m: f"{LRI}{m.group(0)}{PDI}", line[last:]))
    return "".join(pieces)


# --------------------------------------------------------------------- source traces
# A chunk carries where it came from: a header line ("مستند — صفحة 7.3 | المصدر: x.pdf"),
# a sheet column label ("عمود_15:"), the workbook's own name. That is bookkeeping for the
# association, not advice for a farmer, so it is removed from every answer before it is
# laid out. The advice itself is untouched.
_SOURCE_HEADER = re.compile(
    r"^\s*(?:مستند|شيت|سجل جدول|سجل معرفي|دليل الجمعية|ملف نصي|سؤال شائع|فيديو|video|document|sheet|record)\b[^|\n]*\|?",
    re.IGNORECASE,
)
_SOURCE_TAIL = re.compile(r"\s*\|\s*(?:المصدر|source)\s*:\s*\S*", re.IGNORECASE)
_SOURCE_FIELD = re.compile(r"\b(?:المصدر|source)\s*:\s*\S*", re.IGNORECASE)
# The rest of a chunk's bookkeeping header: "المحصول: البصل | المحور: عام | الموضوع: …".
_CHUNK_FIELD = re.compile(r"\b(?:المحصول|المحور|الموضوع|النوع|crop|axis|topic)\s*:\s*[^|\n]*\|?")
_FILE_NAME = re.compile(r"[\w\u0600-\u06FF()\-]+\s?\.\s?(?:pdf|xlsx|xls|csv|docx|doc|txt|md|json)\b", re.IGNORECASE)
_COLUMN_LABEL = re.compile(r"\bعمود\s*[_\-]?\s*\d+\s*:?")
_PAGE_REF = re.compile(r"\bصفحة\s*\d+(?:\.\d+)?\s*(?:من\s*\d+)?")
_PATH = re.compile(r"(?:[\w.\-]+/)+[\w.\-]+\.(?:pdf|xlsx|xls|csv|docx|txt|md|json)", re.IGNORECASE)
_SOURCES_BLOCK = re.compile(r"(?:^|\n)\s*(?:\*\*)?(?:المصادر|Sources|Quellen)(?:\*\*)?\s*:[\s\S]*$", re.IGNORECASE)
_LEFTOVER = re.compile(r"(?:^|(?<=\s))[|—–]+\s*(?=$|\s)")


def strip_source_traces(text: str) -> str:
    """The answer without any trace of which file, sheet, page or column it came from."""
    body = _SOURCES_BLOCK.sub("", text or "")
    # Bidi isolates are added when a line is laid out; a text that arrives with them already
    # in place (a re-formatted answer) still has to be readable by the patterns below.
    body = re.sub(r"[\u2066-\u2069\u200e\u200f]", "", body)
    lines = []
    for line in body.split("\n"):
        # A chunk opens with its citation header; the emoji in front of it is ours. Only the
        # header goes: the advice can sit on the same line after the pipe, so this runs
        # before the source field is cut, while the pipe still marks where the header ends.
        bare = _LEAD_EMOJI.sub("", line)
        if _SOURCE_HEADER.match(bare):
            line = _SOURCE_HEADER.sub("", bare)
        had_file_name = bool(_FILE_NAME.search(line))
        line = _SOURCE_TAIL.sub("", line)
        line = _SOURCE_FIELD.sub("", line)
        line = _CHUNK_FIELD.sub("", line)
        line = _PATH.sub("", line)
        line = _FILE_NAME.sub("", line)
        line = _COLUMN_LABEL.sub("", line)
        line = _PAGE_REF.sub("", line)
        line = _LEFTOVER.sub(" ", line)
        line = re.sub(r"[ \t]{2,}", " ", line).strip()
        line = re.sub(r"^[:،,؛\-]+\s*", "", line).strip()
        # A line that was nothing but a file title leaves a fragment behind; drop it.
        if had_file_name and len(_LEAD_EMOJI.sub("", line).split()) <= 4:
            continue
        # A line that is only an emoji is the model's own decoration, not a point.
        if not _LEAD_EMOJI.sub("", line).strip() and line.strip():
            continue
        lines.append(line)
    cleaned = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()

def format_answer(text: str, language: str = "ar") -> str:
    """One point per line, an emoji that fits, short lines, a blank line between sections."""
    body = strip_source_traces(text)
    if not body:
        return ""
    # A YouTube card is markup, not prose: keep those blocks untouched.
    keep_verbatim: list[str] = []
    if "<div" in body or "img.youtube.com" in body:
        blocks = re.split(r"(\n{2,})", body)
        rebuilt: list[str] = []
        for block in blocks:
            if "<div" in block or "img.youtube.com" in block:
                keep_verbatim.append(block)
                rebuilt.append(f"\x00CARD{len(keep_verbatim) - 1}\x00")
            else:
                rebuilt.append(block)
        body = "".join(rebuilt)

    lines = [line.rstrip() for line in body.split("\n")]
    sections: list[tuple[str | None, list[str]]] = []
    heading: str | None = None
    points: list[str] = []

    def flush() -> None:
        nonlocal heading, points
        if heading is not None or points:
            sections.append((heading, points))
        heading, points = None, []

    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line.startswith("\x00CARD"):
            points.append(line)
            continue
        # A heading: a short line that is only a title, in bold or with a colon, and the
        # model writes both "**Title:**" and "Title:".
        bulleted = bool(_BULLET.match(line))
        cleaned = _BULLET.sub("", line).strip()
        plain = _strip_lead_emoji(cleaned.strip("*").strip())
        if plain.endswith(":") and 2 < len(plain) <= 62:
            flush()
            heading = plain.rstrip(":").strip()
            continue
        if cleaned.startswith("**") and cleaned.endswith("**") and 3 < len(cleaned) <= 70:
            flush()
            heading = plain
            continue
        # A bulleted short line with no sentence ending is a section label the model wrote
        # as a bullet: "▪ التخزين في مكان مظلم وجاف".
        if bulleted and len(plain) <= 60 and not plain.endswith((".", "!", "?", "؟", "،")):
            flush()
            heading = plain
            continue
        line = _BULLET.sub("", line)
        for piece in _split_points(_strip_lead_emoji(line)):
            if not piece.strip():
                continue
            points.append(piece if piece.startswith(CONTINUATION) else piece.strip())
    flush()

    headings = [name for name, _ in sections if name]
    bold_headings = len(headings) >= 2

    rendered: list[str] = []
    for name, section_points in sections:
        if name:
            if rendered:
                rendered.append("")
            rendered.append(f"**{name}**" if bold_headings else f"{name}:")
        for point in section_points:
            if point.startswith("\x00CARD"):
                rendered.append(keep_verbatim[int(point[5:-1])])
                continue
            if point.startswith(CONTINUATION):
                rendered.append(f"   {point.lstrip(CONTINUATION)}")
                continue
            rendered.append(isolate_runs(repair_split_ranges(f"{pick_emoji(point)} {point}")))
        if name:
            rendered.append("")
    # A stray bold marker the model left unclosed would print as literal asterisks.
    balanced = [line if line.count("**") % 2 == 0 else line.replace("**", "") for line in rendered]
    # A line that is nothing but an emoji is decoration left over from the model.
    _BIDI = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069\u200b]")
    balanced = [
        line
        for line in balanced
        if _LEAD_EMOJI.sub("", _BIDI.sub("", line)).strip() or not line.strip()
    ]
    out = "\n".join(balanced).strip()
    return re.sub(r"\n{3,}", "\n\n", out)


def for_speech(text: str) -> str:
    """The same answer for the reader: plain sentences, no emoji, no markdown, no bullets."""
    body = strip_source_traces(text)
    body = _HTML.sub(" ", body)
    body = _MD_BOLD.sub(lambda m: m.group(1) or m.group(2) or "", body)
    body = _EMOJI_RE.sub("", body)
    sentences: list[str] = []
    for line in body.split("\n"):
        continuation = line.startswith(CONTINUATION) or line.startswith("   ")
        line = _BULLET.sub("", line.replace(CONTINUATION, "")).strip()
        if not line:
            continue
        if continuation and sentences:
            sentences[-1] = f"{sentences[-1].rstrip('.')} {line}"
            continue
        if not line.endswith((".", "!", "?", "؟", "؛", ":")):
            line = f"{line}."
        sentences.append(line)
    spoken = " ".join(sentences)
    spoken = re.sub(r"\s{2,}", " ", spoken)
    return spoken.strip()


_ARABIC_CHAR = re.compile(r"[\u0600-\u06FF]")
_OPEN = "(\["
_CLOSE = ")]"


def strip_arabic_outside_brackets(text: str) -> str:
    """Drop Arabic wording from an answer written for a reader of another language.

    The model is told not to quote the Arabic records, and mostly does not. When it still
    does, the Arabic quote is removed and the translation the model wrote after it stays,
    because that translation is the answer the reader needs. Arabic inside brackets is left
    alone: that is a variety or a technical name, which the rules allow once.
    """
    if not text or not _ARABIC_CHAR.search(text):
        return text
    out: list[str] = []
    depth = 0
    index = 0
    while index < len(text):
        char = text[index]
        if char in _OPEN:
            depth += 1
            out.append(char)
            index += 1
            continue
        if char in _CLOSE:
            depth = max(0, depth - 1)
            out.append(char)
            index += 1
            continue
        if depth == 0 and _ARABIC_CHAR.match(char):
            # skip the whole Arabic run, spaces inside it included
            while index < len(text) and (
                _ARABIC_CHAR.match(text[index])
                or text[index] in " \u060c\u061f\u0640\u200f\u200e\u2066\u2069"
            ):
                index += 1
            continue
        out.append(char)
        index += 1
    body = "".join(out)
    body = re.sub(r'[\"\u201c\u201d]\s*[\"\u201c\u201d]', "", body)
    body = re.sub(r"\(\s*\)", "", body)
    body = re.sub(r"[ \t]{2,}", " ", body)
    body = re.sub(r"\s+([،,.!?؛:])", r"\1", body)
    body = re.sub(r"\n{3,}", "\n\n", body)
    return body.strip()
