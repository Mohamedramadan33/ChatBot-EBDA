"""Arabic text normalisation and tokenisation for the lexical retrieval layer.

The association's files are Egyptian Arabic with inconsistent spelling (أ/ا، ى/ي،
ة/ه), Latin loanwords, Arabic-Indic digits and tashkeel. Without normalisation the
same crop name matches only when the farmer happens to spell it the way the sheet
does, which is exactly the case the previous crop-name-only matching failed on.
"""
from __future__ import annotations

import re

_TASHKEEL = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0670\u06D6-\u06ED]")
_TATWEEL = "\u0640"
# Arabic letters only: \u0600-\u06FF also contains ؟ ، ؛ ٪ ٠-٩ and diacritics, which must
# split words rather than travel with them.
_NON_WORD = re.compile(r"[^\w\u0621-\u064A]+", re.UNICODE)
_ARABIC_INDIC = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")

_CHAR_MAP = {
    "أ": "ا",
    "إ": "ا",
    "آ": "ا",
    "ٱ": "ا",
    "ى": "ي",
    "ئ": "ي",
    "ؤ": "و",
    "ة": "ه",
}

# Very common Arabic function words: they carry no retrieval signal and inflate scores.
_STOPWORDS = {
    "في", "من", "علي", "على", "عن", "الي", "الى", "و", "او", "أو", "ان", "أن", "التي", "اللي",
    "هو", "هي", "ده", "دي", "دا", "ايه", "إيه", "ازاي", "إزاي", "كام", "هل", "ما", "ماذا",
    "لو", "مع", "بعد", "قبل", "كل", "بس", "يعني", "عشان", "علشان", "كان", "كانت", "يكون",
    "the", "a", "an", "of", "to", "in", "and", "or", "is", "for", "what", "how",
}


def normalize(text: str) -> str:
    """Fold Arabic orthography variants and strip diacritics for matching."""
    if not text:
        return ""
    out = text.translate(_ARABIC_INDIC).translate(_PERSIAN_DIGITS)
    out = _TASHKEEL.sub("", out)
    out = out.replace(_TATWEEL, "")
    out = "".join(_CHAR_MAP.get(ch, ch) for ch in out)
    return out


def tokenize(text: str, drop_stopwords: bool = True) -> list[str]:
    """Normalised word tokens, article-insensitive. Single characters are dropped except digits.

    The definite article is folded away on both sides of a match: farmers write
    "المورينجا" and "الفراولة" where the sheet says "مورينجا" and "فراولة".
    """
    normalized = normalize(text).lower()
    tokens = [t for t in _NON_WORD.split(normalized) if t]
    kept: list[str] = []
    for token in tokens:
        if len(token) == 1 and not token.isdigit():
            continue
        if drop_stopwords and token in _STOPWORDS:
            continue
        kept.append(strip_definite_article(token))
    return kept


def strip_definite_article(token: str) -> str:
    """Drop the Arabic definite article so "الافات" and "افات" compare equal."""
    if len(token) > 4 and token.startswith("ال"):
        return token[2:]
    return token


def normalize_for_match(text: str) -> str:
    """Normalised text with punctuation collapsed, for substring comparisons."""
    return " ".join(tokenize(text, drop_stopwords=False))


# --------------------------------------------------------------------------------------
# The farmer's verbs are not the files' verbs.
#
# The association's files are written in the written Arabic of the sheets: «الري»,
# «التسميد», «الحصاد», «التقليم». A farmer asking «الخيار بيتسقى كام مرة؟» shares no word
# with that page, so the lexical side finds nothing and the question dies as «مفيش معلومة»
# although the answer is on the page. (15 Dec)
#
# Each pattern is the Egyptian present tense of one field verb: an optional ه or ب, the
# person prefix ي/ت/ن, an optional ت, the stem, and an optional ending. The stems are
# agronomic verbs only, and a whole token has to match, so a crop name, a number, a price
# or an unrelated word can never be rewritten. The replacement is the word the files
# actually use, which is what the retrieval needs to see.
_DIALECT_VERBS = (
    ("سق", "ري"),        # بيتسقى · بتتسقي · يسقي · اسقى
    ("سمد", "تسميد"),    # بتتسمد · بيتسمد · اسمد
    ("حصد", "حصاد"),     # بيتحصد · بتتحصد · احصد
    ("زرع", "زراعه"),    # بيتزرع · بتتزرع · ازرع
    ("قلم", "تقليم"),    # بيتقلّم · بتتقلّم · اقلم
    ("روي", "ري"),       # بيتروى · بتتروى
    ("شتل", "شتل"),      # بيشتل · بتشتل · اشتل
    ("نقل", "نقل"),      # بيتنقل · بتتنقل
    ("خزن", "تخزين"),    # بيتخزن · بتتخزن · اخزن
    ("غطي", "تغطيه"),    # بيتغطى · بتتغطى
    ("رش", "رش"),        # بيرش · بترش · ارش
    ("مرض", "امراض"),    # بيمرض · بتمرض
)

def _dialect_pattern(stem: str) -> "re.Pattern[str]":
    """One verb family: an optional ه/ب, the person prefix, an optional ت, the stem, an
    optional ending, and nothing else touching it on either side."""
    return re.compile(
        rf"(?<![\w\u0621-\u064A])(?:ه?ب?[يتن]ت?{stem}|ا{stem})(?:[يى]|وا|و|ه)?(?![\w\u0621-\u064A])"
    )


_DIALECT_FORMS = tuple((_dialect_pattern(stem), written) for stem, written in _DIALECT_VERBS)


def expand_dialect_verbs(text: str) -> str:
    """The question with its Egyptian field verbs written the way the files write them.

    Everything else is left alone: the crop name, the governorate, every number and every
    other word come back as they went in, apart from the orthography folding that
    `normalize` already does for matching. An empty string stays empty.
    """
    if not text:
        return ""
    folded = normalize(text)
    for pattern, written in _DIALECT_FORMS:
        folded = pattern.sub(written, folded)
    return folded
