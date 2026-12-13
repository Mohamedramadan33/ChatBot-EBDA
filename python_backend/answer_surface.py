"""What the farmer sees: the answer on its own, with no source list and no file names.

The association is the speaker, so an answer does not need to announce where it came from.
Citations still exist: every turn keeps its retrieved chunks, its citation lines travel in
the finalized turn, and the chunk store logs them for the dashboard. This module owns the
one rule for the visible text, so every surface applies it the same way:

* cut the source block, in any of the three languages;
* drop file names (``collected_data_for_chatbot.xlsx``, the PDFs, the video catalogue);
* drop a parenthetical or a line that only talks about the files.
"""
from __future__ import annotations

import re

# The core appends a paperclip marker before its Arabic source block.
_SOURCE_MARKERS = ("\U0001F4C4",)

SOURCE_HEADERS = (
    "المصادر من ملفات الجمعية:",
    "من ملفات الجمعية:",
    "Sources from the association's files:",
    "From the association's files:",
    "Quellen aus den Dateien des Verbands:",
    "Aus den Dateien des Verbands:",
)

_EXT = r"(?:xlsx|xlsm|xls|csv|pdf|docx|doc|md|txt|pptx|json)"
_FILE_NAME = re.compile(
    rf"[\w\u0600-\u06FF][\w\u0600-\u06FF .()\-]*?\.{_EXT}\b",
    re.IGNORECASE,
)

# A parenthesis that talks about the files rather than about farming.
_FILE_TALK = re.compile(
    r"(من ملفات الجمعية|من الملفات|ملفات الجمعية|association'?s files|"
    r"aus den Dateien|Dateien des Verbands)",
    re.IGNORECASE,
)
_PARENS = re.compile(r"\([^()]{0,200}\)")
_BRACKETS = re.compile(r"\[[^\[\]]{0,200}\]")

# A separator left dangling once a file name is gone: "فاصوليا بيضاء · عام — ".
_DANGLING = re.compile(r"[—–\-·,;:|]\s*$")


def cut_source_block(text: str) -> str:
    """Drop everything from the first source header or paperclip marker onward."""
    if not text:
        return ""
    cut = len(text)
    for marker in _SOURCE_MARKERS:
        index = text.find(marker)
        if 0 < index < cut:
            cut = index
    for header in SOURCE_HEADERS:
        index = text.find(header)
        if 0 < index < cut:
            cut = index
    return text[:cut].rstrip()


def drop_file_names(text: str) -> str:
    """Remove file names, then the punctuation they leave behind."""
    if not text:
        return ""
    lines: list[str] = []
    for line in text.split("\n"):
        cleaned = _FILE_NAME.sub("", line)
        if cleaned != line:
            cleaned = _DANGLING.sub("", cleaned).rstrip()
        lines.append(cleaned)
    return "\n".join(lines)


# A phrase inside a longer sentence is swapped for the same idea without the files, so the
# sentence still reads as a sentence.
_FILE_TALK_SWAPS = (
    (re.compile(r"الأدلة المتاحة", re.IGNORECASE), "المعلومات المتاحة"),
    (re.compile(r"أدلة الجمعية", re.IGNORECASE), "معلومات الجمعية"),
    (re.compile(r"الأدلة", re.IGNORECASE), "المعلومات"),
    (re.compile(r"\bأدلة\b", re.IGNORECASE), "معلومات"),
    (re.compile(r"من ملفات الجمعية", re.IGNORECASE), "من اللي عندنا"),
    (re.compile(r"ملفات الجمعية", re.IGNORECASE), "المعلومات المتاحة"),
    (re.compile(r"الملفات المتاحة", re.IGNORECASE), "المعلومات المتاحة"),
    (re.compile(r"الملفات", re.IGNORECASE), "المعلومات"),
    (re.compile(r"ملفات", re.IGNORECASE), "معلومات"),
    (re.compile(r"المستندات", re.IGNORECASE), "المعلومات"),
    (re.compile(r"مستندات", re.IGNORECASE), "معلومات"),
    (re.compile(r"الوثائق", re.IGNORECASE), "المعلومات"),
    (re.compile(r"السجلات", re.IGNORECASE), "المعلومات"),
    (re.compile(r"سجلات", re.IGNORECASE), "معلومات"),
    (re.compile(r"the association'?s files", re.IGNORECASE), "the association's guidance"),
    (re.compile(r"\bfiles\b", re.IGNORECASE), "records"),
    (re.compile(r"\bdocuments\b", re.IGNORECASE), "records"),
    (re.compile(r"Dateien des Verbands", re.IGNORECASE), "Leitfäden des Verbands"),
    (re.compile(r"\bDateien\b", re.IGNORECASE), "Leitfäden"),
    (re.compile(r"\bDokumente\b", re.IGNORECASE), "Leitfäden"),
)


def drop_file_talk(text: str) -> str:
    """Remove a parenthetical or a whole line that only talks about the files.

    A line that carries real advice keeps its words: only the file talk inside it is
    swapped for the same idea without the files. A line that was nothing but a header or a
    parenthetical about the files disappears.
    """
    if not text:
        return ""
    kept: list[str] = []
    for line in text.split("\n"):
        stripped = line.strip()
        # A bare header: "من ملفات الجمعية:" / "Sources from the association's files:"
        if stripped.endswith(":") and len(stripped) <= 80 and _FILE_TALK.search(stripped):
            continue
        line = _PARENS.sub(lambda m: "" if _FILE_TALK.search(m.group(0)) else m.group(0), line)
        line = _BRACKETS.sub(lambda m: "" if _FILE_TALK.search(m.group(0)) else m.group(0), line)
        for pattern, replacement in _FILE_TALK_SWAPS:
            line = pattern.sub(replacement, line)
        if not line.strip(" \t\u060c،.,;:!?—–-·|()[]"):
            continue
        kept.append(line.rstrip())
    return "\n".join(kept)


_DOUBLED = re.compile(r"\b(المعلومات|المتاحة|الأدلة)\s+\1\b")


def tidy(text: str) -> str:
    """Collapse the blank space a removal leaves, without touching the wording."""
    text = re.sub(r"\(\s*\)", "", text)
    text = re.sub(r"\[\s*\]", "", text)
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"\s+\)", ")", text)
    text = _DOUBLED.sub(r"\1", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r" +([،,.!?؛:])", r"\1", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def for_farmer(text: str) -> str:
    """The visible answer: no source block, no file names, no talk about the files."""
    return tidy(drop_file_talk(drop_file_names(cut_source_block(text or ""))))
