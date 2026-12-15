"""Axis-aware chunking for every document type the advisor ingests.

Each chunk is one retrievable unit about one subject, and it carries the metadata an
answer needs to cite itself: the crop, the axis, and the source document.

The previous pipeline put one whole crop record (all seven axes, ~700 characters on
average and up to 5,400) into a single chunk. A question about irrigation therefore
matched the crop, not the axis, and the model answered from a blob it could not
attribute. Splitting per axis fixes the retrieval unit; the metadata makes citations
possible at all.
"""
from __future__ import annotations

import csv
import hashlib
import json
import unicodedata
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from openpyxl import load_workbook
from pypdf import PdfReader

from .agronomy_axes import (
    FAQ_AXIS,
    GENERAL_AXIS,
    axis_for_heading,
    axis_label,
)

MAX_CHARS = 900
OVERLAP = 140
MIN_BODY_CHARS = 20

# Columns of the association's crop survey (Google Form export) that hold the crop name.
_CROP_COLUMNS = (
    "اختر المحصول",
    "إذا كانت إجابة السؤال السابق أخرى، من فضلك حدد المحصول",
)
_CROP_TYPE_COLUMN = "نوع المحصول"
_TIMESTAMP_COLUMN = "Timestamp"
_UNNAMED_CROP = "غير محدد"


@dataclass
class Chunk:
    """One retrievable unit plus the metadata needed to cite it."""

    text: str
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def id(self) -> str:
        digest = hashlib.sha256(
            f"{self.metadata.get('source', '')}::{self.metadata.get('section', '')}::{self.text}".encode("utf-8")
        ).hexdigest()[:20]
        return f"chk_{digest}"


def _cut_point(line: str, max_chars: int) -> int:
    """Where to end a piece: after a sentence, else at a space, else hard at the budget."""
    window = line[:max_chars]
    sentence_end = max(window.rfind(sep) for sep in (". ", "؟ ", "! ", "؛ ", ": "))
    if sentence_end > max_chars * 0.4:
        return sentence_end + 1
    space = window.rfind(" ")
    return space if space > max_chars * 0.4 else max_chars


def split_long_text(text: str, max_chars: int = MAX_CHARS, overlap: int = OVERLAP) -> list[str]:
    """Split long text on line/paragraph boundaries, never mid-word where avoidable."""
    clean = "\n".join(line.strip() for line in (text or "").splitlines() if line.strip())
    if not clean:
        return []
    if len(clean) <= max_chars:
        return [clean]

    pieces: list[str] = []
    lines = clean.split("\n")
    buffer = ""
    for line in lines:
        candidate = f"{buffer}\n{line}" if buffer else line
        if len(candidate) <= max_chars:
            buffer = candidate
            continue
        if buffer:
            pieces.append(buffer)
        # A single line longer than the budget still has to be cut somewhere: at a sentence
        # end when one is near, otherwise at a space, so a piece never opens mid-word.
        while len(line) > max_chars:
            cut = _cut_point(line, max_chars)
            pieces.append(line[:cut].strip())
            rest = line[cut:]
            # Keep a short overlap for retrieval, but only from a word boundary.
            tail = rest[:overlap]
            if " " in tail:
                tail = tail[tail.rfind(" ") :]
            else:
                tail = ""
            line = (tail + rest).strip()
        buffer = line
    if buffer:
        pieces.append(buffer)
    return pieces


def _build_text(header: str, body: str) -> str:
    return f"{header}\n{body}".strip()


def _crop_header(crop: str, axis_id: str, source: str, crop_type: str = "") -> str:
    parts = [f"المحصول: {crop}", f"المحور: {axis_label(axis_id)}", f"المصدر: {source}"]
    if crop_type:
        parts.append(f"نوع المحصول: {crop_type}")
    return " | ".join(parts)


def _is_video_catalogue(fieldnames: list[str]) -> bool:
    joined = " ".join(fieldnames)
    return ("اللينك" in joined or "رابط" in joined) and ("عنوان الفيديو" in joined or "الفيديو" in joined)


def _youtube_chunks(path: Path, rows: list[dict[str, str]]) -> Iterator[Chunk]:
    for row in rows:
        url = (row.get("اللينك") or row.get("url") or row.get("link") or row.get("URL") or "").strip()
        title = (row.get("عنوان الفيديو") or row.get("title") or "").strip()
        if not url or "youtu" not in url.lower() or not title:
            continue
        topic = (row.get("الموضوع / المحصول") or row.get("الموضوع") or "").strip()
        summary = (row.get("بيتكلم عن ايه") or row.get("الوصف") or "").strip()
        duration = (row.get("المدة") or "").strip()
        playlist = (row.get("البلاي ليست على القناة") or "").strip()

        parts = [f"فيديو إرشادي EBDA — الموضوع: {topic or 'عام'} | العنوان: {title}"]
        if playlist:
            parts.append(f"السلسلة: {playlist}")
        if duration:
            parts.append(f"المدة: {duration}")
        body = " | ".join(parts)
        if summary:
            body += f"\nملخص المحتوى: {summary}"
        body += f"\nرابط الفيديو: {url}"

        section = f"فيديو {topic or 'EBDA'} — {title}"[:110]
        yield Chunk(
            text=_build_text(_crop_header(topic or "عام", GENERAL_AXIS.id, path.name), body),
            metadata={
                "source": path.name,
                "format": "CSV",
                "doc_kind": "video",
                "source_type": "local_file",
                "crop": topic or "",
                "axis": GENERAL_AXIS.id,
                "axis_label": axis_label(GENERAL_AXIS.id),
                "section": section,
                "video_url": url,
                "video_title": title,
                "video_topic": topic,
                "video_duration": duration,
            },
        )


def _crop_name(row: dict[str, str]) -> str:
    for column in _CROP_COLUMNS:
        value = (row.get(column) or "").strip()
        if value and value not in {"أخرى", "اخري", "أخري"}:
            return value
    return ""


def crop_axis_chunks(path: Path, rows: list[dict[str, str]]) -> Iterator[Chunk]:
    """One chunk per (crop, axis). Multiple survey rows for the same crop are merged."""
    fieldnames = list(rows[0].keys()) if rows else []
    axis_columns: list[tuple[str, str]] = []
    for column in fieldnames:
        axis = axis_for_heading(column)
        if axis is not None:
            axis_columns.append((column, axis.id))

    # crop -> axis -> {"texts": [...], "timestamps": [...], "crop_type": str}
    merged: dict[str, dict[str, dict[str, Any]]] = {}
    for row in rows:
        crop = _crop_name(row) or _UNNAMED_CROP
        crop_type = (row.get(_CROP_TYPE_COLUMN) or "").strip()
        timestamp = (row.get(_TIMESTAMP_COLUMN) or "").strip()
        bucket = merged.setdefault(crop, {})
        for column, axis_id in axis_columns:
            value = (row.get(column) or "").strip()
            if not value:
                continue
            entry = bucket.setdefault(axis_id, {"texts": [], "timestamps": [], "crop_type": ""})
            if value not in entry["texts"]:
                entry["texts"].append(value)
            if timestamp:
                entry["timestamps"].append(timestamp)
            if crop_type and not entry["crop_type"]:
                entry["crop_type"] = crop_type

    for crop, axes in merged.items():
        for axis_id, entry in axes.items():
            body = "\n\n".join(entry["texts"])
            if len(body) < MIN_BODY_CHARS:
                # A cell holding one or two words ("خضروات") is not a usable passage.
                continue
            header = _crop_header(crop, axis_id, path.name, entry.get("crop_type", ""))
            # Split the cell, not the header+cell: a single-line cell has no newlines to
            # split on, and every part must still say which crop and axis it belongs to.
            body_parts = split_long_text(body)
            total = len(body_parts)
            for index, part in enumerate(body_parts, start=1):
                suffix = f" ({index}/{total})" if total > 1 else ""
                yield Chunk(
                    text=_build_text(header, part),
                    metadata={
                        "source": path.name,
                        "format": "CSV",
                        "doc_kind": "crop_axis",
                        "source_type": "local_file",
                        "crop": crop,
                        "crop_type": entry.get("crop_type", ""),
                        "axis": axis_id,
                        "axis_label": axis_label(axis_id),
                        "section": f"{crop} · {axis_label(axis_id)}{suffix}",
                        "form_timestamps": sorted(set(entry["timestamps"])),
                        "part": index,
                        "parts": total,
                    },
                )


def _generic_csv_chunks(path: Path, rows: list[dict[str, str]]) -> Iterator[Chunk]:
    for row_index, row in enumerate(rows, start=1):
        pairs = [f"{key}: {value}" for key, value in row.items() if value is not None and str(value).strip()]
        if not pairs:
            continue
        primary = next((str(v).strip() for v in row.values() if str(v).strip()), f"صف {row_index}")
        body = " | ".join(pairs)
        yield Chunk(
            text=_build_text(f"سجل جدول — {primary} | المصدر: {path.name}", body),
            metadata={
                "source": path.name,
                "format": "CSV",
                "doc_kind": "table_row",
                "source_type": "local_file",
                "crop": "",
                "axis": GENERAL_AXIS.id,
                "axis_label": axis_label(GENERAL_AXIS.id),
                "section": f"صف {row_index} ({primary[:60]})",
                "row": row_index,
            },
        )


def csv_chunks(path: Path) -> Iterator[Chunk]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = [row for row in reader]
    if not rows:
        return
    fieldnames = list(rows[0].keys())
    if _is_video_catalogue(fieldnames):
        yield from _youtube_chunks(path, rows)
    elif any(column in fieldnames for column in _CROP_COLUMNS):
        yield from crop_axis_chunks(path, rows)
    else:
        yield from _generic_csv_chunks(path, rows)


_HEADING = re.compile(r"^(#{2,4})\s+(.*)$")
_NUMBERED_ITEM = re.compile(r"^\s*(\d{1,2})[.)]\s+\*\*(.+?)\*\*\s*$")


def markdown_chunks(path: Path) -> Iterator[Chunk]:
    """Split a Markdown guide into one chunk per heading section, FAQs one per question."""
    lines = path.read_text(encoding="utf-8").splitlines()
    sections: list[tuple[str, list[str]]] = []
    current_heading = ""
    current_body: list[str] = []
    for line in lines:
        match = _HEADING.match(line)
        if match:
            if current_heading or current_body:
                sections.append((current_heading, current_body))
            current_heading = match.group(2).strip()
            current_body = []
            continue
        current_body.append(line)
    if current_heading or current_body:
        sections.append((current_heading, current_body))

    for heading, body_lines in sections:
        body_text = "\n".join(body_lines).strip()
        if not heading and not body_text:
            continue
        axis = axis_for_heading(heading)
        axis_id = axis.id if axis else GENERAL_AXIS.id

        # FAQ sections: one chunk per numbered question.
        faq_matches = [i for i, line in enumerate(body_lines) if _NUMBERED_ITEM.match(line)]
        if len(faq_matches) >= 2:
            bounds = faq_matches + [len(body_lines)]
            for start, end in zip(bounds, bounds[1:]):
                block = "\n".join(body_lines[start:end]).strip()
                if not block:
                    continue
                item = _NUMBERED_ITEM.match(body_lines[start])
                question = item.group(2).strip() if item else block[:60]
                for part in split_long_text(block):
                    yield Chunk(
                        text=_build_text(f"سؤال شائع | المصدر: {path.name}", part),
                        metadata={
                            "source": path.name,
                            "format": "MD",
                            "doc_kind": "faq",
                            "source_type": "local_file",
                            "crop": "",
                            "axis": FAQ_AXIS.id,
                            "axis_label": axis_label(FAQ_AXIS.id),
                            "section": question[:120],
                        },
                    )
            continue

        if not body_text:
            continue
        for index, part in enumerate(split_long_text(body_text), start=1):
            header = f"دليل الجمعية — {heading or 'مقدمة'} | المحور: {axis_label(axis_id)} | المصدر: {path.name}"
            yield Chunk(
                text=_build_text(header, part),
                metadata={
                    "source": path.name,
                    "format": "MD",
                    "doc_kind": "guide",
                    "source_type": "local_file",
                    "crop": "",
                    "axis": axis_id,
                    "axis_label": axis_label(axis_id),
                    "section": heading or "مقدمة",
                    "part": index,
                },
            )


def _flatten_json(data: Any, label_hint: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, list):
                for index, item in enumerate(value, start=1):
                    if isinstance(item, dict):
                        label = (
                            item.get("topic")
                            or item.get("question")
                            or item.get("pest_or_disease")
                            or f"{key} #{index}"
                        )
                        body = "; ".join(
                            f"{k}: {json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v}"
                            for k, v in item.items()
                        )
                        yield str(label), f"{key} — {label}: {body}"
                    else:
                        yield f"{key}[{index}]", f"{key}: {item}"
            elif isinstance(value, dict):
                yield from _flatten_json(value, label_hint=f"{label_hint}.{key}")
    elif isinstance(data, list):
        for index, item in enumerate(data, start=1):
            yield from _flatten_json(item, label_hint=f"{label_hint}[{index}]")


def json_chunks(path: Path) -> Iterator[Chunk]:
    data = json.loads(path.read_text(encoding="utf-8"))
    for label, passage in _flatten_json(data):
        axis = axis_for_heading(label)
        axis_id = axis.id if axis else GENERAL_AXIS.id
        for part in split_long_text(passage):
            yield Chunk(
                text=_build_text(f"سجل معرفي — {label} | المصدر: {path.name}", part),
                metadata={
                    "source": path.name,
                    "format": "JSON",
                    "doc_kind": "record",
                    "source_type": "local_file",
                    "crop": "",
                    "axis": axis_id,
                    "axis_label": axis_label(axis_id),
                    "section": str(label)[:120],
                },
            )


_ARABIC_GLYPHS = str.maketrans(
    {
        "ی": "ي",
        "ک": "ك",
        "ۀ": "ه",
        "\u200c": "",
        "\u200d": "",
        # Arabic-Indic and Persian digits, so a rate reads "30" in the index and in the
        # answer instead of "۰۳", which the model then repeats or misreads.
        "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4",
        "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
        "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4",
        "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9",
    }
)


def _clean_pdf_text(raw: str) -> str:
    """Arabic PDFs embed presentation-form glyphs; NFKC turns them back into real letters."""
    text = unicodedata.normalize("NFKC", raw or "")
    text = text.translate(_ARABIC_GLYPHS)
    # Poppler marks its right-to-left runs with embedding characters; they are invisible on
    # the page and would sit between a number and its unit in the index.
    text = re.sub(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069\u200b]", "", text)
    # A character the extractor could not map takes its whole word with it: "ي\ufffd ج\ufffdة"
    # reaches the farmer as noise, and half a word reads worse than none.
    text = re.sub(r"\S*\ufffd\S*", " ", text)
    text = re.sub(r"\ufffd+", "", text)
    # Bullet glyphs the guide prints down the page; in a sentence they read as noise.
    text = text.replace("●", " ").replace("•", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _pdftotext_pages(path: Path) -> list[str] | None:
    """Poppler's page text, which lays Arabic digits out the way they are printed.

    Checked against the rendered pages: poppler returns "30 كجم" where pypdf returns
    "03كجم" and PyMuPDF returns "2 كجم" - the difference between a dose of 30 and a dose
    of 2. Returns None when poppler is not installed.
    """
    try:
        result = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"],
            capture_output=True,
            text=True,
            timeout=180,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0 or not result.stdout.strip():
        return None
    pages = result.stdout.split("\f")
    return pages[:-1] if pages and not pages[-1].strip() else pages


def _pymupdf_pages(path: Path) -> list[str] | None:
    """PyMuPDF's page text, which keeps the letters intact where poppler loses them.

    Checked on the association's own guides: poppler returns 179 replacement characters in
    the onion guide ("ي\ufffd ج\ufffdة") where PyMuPDF returns none. Poppler still wins on
    digits, so the two are merged page by page rather than one replacing the other.
    """
    try:
        import pymupdf
    except ImportError:  # pragma: no cover - depends on the installed wheels
        return None
    try:
        with pymupdf.open(str(path)) as document:
            return [page.get_text("text") for page in document]
    except Exception:  # a broken PDF should not take the whole ingest down
        return None


def _pdf_pages(path: Path) -> Iterator[str]:
    """Page text in reading order, from the extractor that keeps each page intact.

    Poppler lays Arabic digits out the way they are printed, so it is the default. Where a
    page comes back with replacement characters (a font poppler cannot map), that page is
    taken from PyMuPDF instead: a garbled letter costs the reader more than a reordered one.
    """
    poppler = _pdftotext_pages(path)
    if poppler:
        # Poppler keeps the digits in printed order, which matters for a dose or a date.
        # The pages where it loses a letter are cleaned in _clean_pdf_text instead of being
        # taken from another extractor: PyMuPDF reorders those same digits.
        yield from poppler
        return
    pymupdf_pages = _pymupdf_pages(path)
    if pymupdf_pages:
        yield from pymupdf_pages
        return
    reader = PdfReader(str(path))
    for page in reader.pages:
        yield page.extract_text() or ""


def pdf_chunks(path: Path) -> Iterator[Chunk]:
    for page_index, raw_page in enumerate(_pdf_pages(path), start=1):
        raw = _clean_pdf_text(raw_page)
        if not raw:
            continue
        for part_index, part in enumerate(split_long_text(raw), start=1):
            yield Chunk(
                text=_build_text(f"مستند — صفحة {page_index}.{part_index} | المصدر: {path.name}", part),
                metadata={
                    "source": path.name,
                    "format": "PDF",
                    "doc_kind": "document",
                    "source_type": "local_file",
                    "crop": "",
                    "axis": GENERAL_AXIS.id,
                    "axis_label": axis_label(GENERAL_AXIS.id),
                    "section": f"صفحة {page_index}.{part_index}",
                },
            )


_BARE_NUMBER = re.compile(r"^\s*\d+(?:\.\d+)?\s*$")
_CROP_HEADER = re.compile(r"(المحصول|محصول|محاصيل|النبات|crop|plant)", re.IGNORECASE)
_CROP_SPLIT = re.compile(r"[،,;/]")


def _row_primary_and_crop(values: list[str], headers: list[str]) -> tuple[str, str]:
    """What names this row, and which crop it is about.

    A sheet whose first column is a row counter ("م" = 1, 2, 3 ...) used to hand that
    number in as the crop, which then showed up as a crop called "1.0". The row's own name
    is its first real text cell, and the crop comes from a column that says it holds crops.
    """
    primary = ""
    for value in values:
        if value and not _BARE_NUMBER.match(value):
            primary = value
            break
    crop = ""
    for index, header in enumerate(headers):
        if index >= len(values) or not values[index]:
            continue
        if _CROP_HEADER.search(header or "") and not _BARE_NUMBER.match(values[index]):
            # "الذرة, الحمص, الكزبرة": the first crop names the row, the rest stay in the text.
            crop = _CROP_SPLIT.split(values[index])[0].strip()
            break
    if not crop and primary and not _BARE_NUMBER.match(primary):
        crop = primary
    return primary, crop


def xlsx_chunks(path: Path) -> Iterator[Chunk]:
    workbook = load_workbook(filename=str(path), read_only=True, data_only=True)
    try:
        for sheet_name in workbook.sheetnames:
            sheet = workbook[sheet_name]
            rows = [
                [("" if cell is None else str(cell).strip()) for cell in row]
                for row in sheet.iter_rows(values_only=True)
            ]
            non_empty = [row for row in rows if any(cell for cell in row)]
            if len(non_empty) < 2:
                continue
            header_index = 0
            for index, candidate in enumerate(non_empty[:4]):
                if sum(1 for cell in candidate if cell) >= 2:
                    header_index = index
                    break
            headers = [header or f"عمود_{i + 1}" for i, header in enumerate(non_empty[header_index])]
            for row_number, values in enumerate(non_empty[header_index + 1 :], start=1):
                pairs = [
                    f"{headers[i]}: {value}"
                    for i, value in enumerate(values)
                    if i < len(headers) and value
                ]
                if not pairs:
                    continue
                primary, crop = _row_primary_and_crop(values, headers)
                if not primary:
                    primary = f"صف {row_number}"
                body = " | ".join(pairs)
                axis = axis_for_heading(primary)
                axis_id = axis.id if axis else GENERAL_AXIS.id
                for part in split_long_text(body):
                    yield Chunk(
                        text=_build_text(f"شيت {sheet_name} — {primary} | المصدر: {path.name}", part),
                        metadata={
                            "source": path.name,
                            "format": "XLSX",
                            "doc_kind": "table_row",
                            "source_type": "local_file",
                            "crop": crop[:80],
                            "axis": axis_id,
                            "axis_label": axis_label(axis_id),
                            "section": f"{sheet_name} · صف {row_number} ({primary[:50]})",
                        },
                    )
    finally:
        workbook.close()


def text_chunks(path: Path) -> Iterator[Chunk]:
    raw = path.read_text(encoding="utf-8").strip()
    for index, part in enumerate(split_long_text(raw), start=1):
        yield Chunk(
            text=_build_text(f"ملف نصي — مقطع {index} | المصدر: {path.name}", part),
            metadata={
                "source": path.name,
                "format": path.suffix.lstrip(".").upper() or "TXT",
                "doc_kind": "document",
                "source_type": "local_file",
                "crop": "",
                "axis": GENERAL_AXIS.id,
                "axis_label": axis_label(GENERAL_AXIS.id),
                "section": f"مقطع {index}",
            },
        )


SUPPORTED_SUFFIXES = {".xlsx", ".pdf", ".csv", ".json", ".txt", ".md"}


def chunks_for_file(path: Path) -> Iterator[Chunk]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        yield from csv_chunks(path)
    elif suffix == ".md":
        yield from markdown_chunks(path)
    elif suffix == ".json":
        yield from json_chunks(path)
    elif suffix == ".pdf":
        yield from pdf_chunks(path)
    elif suffix == ".xlsx":
        yield from xlsx_chunks(path)
    elif suffix in {".txt"}:
        yield from text_chunks(path)
    else:
        return


def chunks_for_directory(folder: Path) -> Iterator[Chunk]:
    if not folder.exists():
        return
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.name.startswith(".") or path.name.startswith("~$"):
            continue
        # READMEs document the folder; they are not part of the knowledge base.
        if path.name.lower().startswith("readme"):
            continue
        if path.suffix.lower() in SUPPORTED_SUFFIXES:
            yield from chunks_for_file(path)
