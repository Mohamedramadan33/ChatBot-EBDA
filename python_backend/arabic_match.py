"""Arabic text matching for labels, crop names and free text.

A different job from `text_normalize` (which tokenises for retrieval): this decides whether
"الطماطه" is the tomato the farmer means, tolerant of the definite article, Arabic digits
and a typo or two.
"""
from __future__ import annotations

import csv
import logging
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger("agripulse")

ARABIC_DIGITS_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def normalize_arabic_digits(text: str) -> str:
    return (text or "").translate(ARABIC_DIGITS_MAP)


def normalize_arabic_for_match(text: str) -> str:
    s = normalize_arabic_digits(text).lower()
    s = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", s)
    s = re.sub(r"[أإآٱ]", "ا", s)
    s = s.replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و").replace("ئ", "ي")
    s = re.sub(r"(.)\1{2,}", r"\1", s)
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def strip_al_prefix(norm_text: str) -> str:
    return " ".join(w[2:] if len(w) >= 4 and w.startswith("ال") else w for w in norm_text.split()).strip()


def norm_eq(norm_input: str, raw_target: str) -> bool:
    return norm_input == normalize_arabic_for_match(raw_target)


def norm_in(norm_input: str, raw_targets: list[str]) -> bool:
    return any(norm_input == normalize_arabic_for_match(t) for t in raw_targets)


def norm_has(norm_input: str, raw_sub: str) -> bool:
    sub = normalize_arabic_for_match(raw_sub)
    return bool(sub) and sub in norm_input


def levenshtein_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        cur = [i]
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            cur.append(min(cur[-1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = cur
    return prev[-1]
