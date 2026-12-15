"""Detect which subject axis a question is about.

Lexical matching alone cannot connect "بيتسقى إزاي" to a sheet that says "تروى الأرض
رية الزراعة". Detecting the axis from the question's own words, then preferring chunks
from that axis, is what makes "a question about irrigation retrieves the irrigation
chunk" hold for dialect phrasing. It is a soft preference, never a filter: a wrong
guess still leaves the other axes retrievable.

The two association-level axes (services, education) work the same way, so a question
about course dates or the subscription fee is recognised as being about something the
files cover, and is not pushed through crop vocabulary it never used.
"""
from __future__ import annotations

from .text_normalize import normalize_for_match, strip_definite_article, tokenize

AXIS_INTENT_TERMS: dict[str, tuple[str, ...]] = {
    "services": (
        "عضوية", "العضوية", "اشتراك", "الاشتراك", "تجديد العضوية", "رسوم", "الرسوم",
        "رسوم الاشتراك", "خدمة الأعضاء", "خدمات الجمعية", "خدمات", "دعم فني",
        "التسجيل في الجمعية", "شهادة ديمتر", "ديمتر", "الفاتورة",
        "membership", "fee", "fees", "services", "subscription",
        "mitgliedschaft", "beitrag", "leistungen",
    ),
    "education": (
        "إرشاد", "الإرشاد", "إرشادات", "خطوات", "خطوة", "طريقة التطبيق", "طريقة الاستخدام",
        "متابعة", "أتابع", "تسجيل", "أسجل", "سجل", "دفتر", "تشخيص", "أشخص", "أفرق",
        "كشف", "مسح", "تعليم", "أعلم", "خطة",
        "guidance", "steps", "step", "scouting", "monitoring", "diagnosis", "diagnose",
        "record", "records", "anleitung", "beratung", "schritte", "überwachung",
        "dokumentation",
    ),
    "environment": (
        "تربة", "التربة", "ضوء", "اضاءة", "إضاءة", "حرارة", "رطوبة", "بيئة", "مناخ", "جو",
        "شمس", "ظل", "صقيع", "برد",
    ),
    "seeds": (
        # Varieties belong with the planting decision: the association's guides keep them in
        # the same section as seed rate and transplanting dates.
        "أصناف", "اصناف", "الأصناف", "صنف", "varieties", "variety", "sorte",
        "بذور", "تقاوي", "شتلات", "مشتل", "تحضير الارض", "تحضير الأرض", "زراعة البذور",
        "كمية التقاوي", "مواعيد الزراعة", "ميعاد الزراعة", "صواني", "زراعة", "بيتزرع",
        "بتتزرع", "ازرع", "أزرع", "زرع", "شتلة",
    ),
    "irrigation": (
        "ري", "الري", "سقاية", "سقايه", "بيتسقى", "بتتسقى", "مياه", "مية", "ماية", "مايه",
        "ملوحة", "تنقيط", "احتياجات مائية", "كمية الماية", "السقي",
        "ريه", "تروى", "بتروى", "الغمر", "المحاياة", "محاياه",
        "اروي", "أروي", "نروي", "بروي", "يروى", "اسقي", "أسقي", "نسقي", "بسقي", "يسقى", "بنسقي",
        # Salinity is handled in the irrigation section of the guide (leaching, gypsum).
        "مالحة", "مالحه", "ملحية", "املاح", "أملاح", "الاملاح", "الأملاح", "قلوية", "قلويه", "ملوحه",
    ),
    "fertilization": (
        "تسميد", "سماد", "أسمدة", "اسمدة", "كمبوست", "فيرمي", "شاي الكمبوست", "تغذية",
        "عناصر غذائية", "نيتروجين", "فوسفات", "بوتاسيوم", "مخصبات", "بيتسمد", "بتتسمد",
        "سمد", "أسمد", "اسمد", "تسمد",
    ),
    "pest_control": (
        "مكافحة", "مكافحه", "آفة", "افة", "آفات", "افات", "مرض", "امراض", "أمراض",
        "حشائش", "حشرة", "حشرات", "ديدان", "فطري", "بياض", "تربس", "ذبابة",
        "تعفن", "أعفان", "اعفان", "وقاية", "بتصيبه", "يصيبها", "نكافحها", "كافح",
        "مبيد", "رش", "إصابة", "اصابة", "منّة", "المن",
        # Spraying is pest control, not irrigation: "بترش بإيه" asks what to spray.
        "بترش", "برش", "بيترش", "يترش", "نرش", "ارش", "أرش", "بارش", "رشه", "رشها",
        "ارشه", "أرشه", "ارشها", "أرشها", "نرشها", "بترشها", "برشها", "الرش",
        # Aphids: "المن" written with a preposition, or "من" after has/on ("عندها من").
        "للمن", "بالمن", "حشرة المن", "عندها من", "عنده من", "عليها من", "عليه من",
        "فيها من", "فيه من", "جالها من", "جاله من",
    ),
    "harvest": (
        "حصاد", "بيتحصد", "بتتحصد", "موعد الحصاد", "مواعيد الحصاد", "جمع المحصول",
        "الحصاد", "بيتحصد", "أحصد", "احصد", "إمتي", "امتي", "بحصد",
    ),
    "post_harvest": (
        "تخزين", "نقل", "تسويق", "بعد الحصاد", "تصنيع", "تجفيف", "فرز", "تدريج",
        "تعليب", "تشغيل", "بيتخزن", "بتتخزن", "بيتنقل", "بيتجفف", "بيتحفظ", "التجفيف",
    ),
}

_NORMALIZED_TERMS: dict[str, tuple[str, ...]] = {
    axis: tuple(normalize_for_match(term) for term in terms)
    for axis, terms in AXIS_INTENT_TERMS.items()
}

_NORMALIZED_TERMS_BARE: dict[str, tuple[str, ...]] = {
    axis: tuple(strip_definite_article(term) for term in terms)
    for axis, terms in _NORMALIZED_TERMS.items()
}


def detect_axes(text: str) -> list[str]:
    """Axes whose vocabulary the question uses, most specific first.

    Longer phrases claim their words before shorter terms can: "بعد الحصاد" is a
    post-harvest question, and the word "الحصاد" inside it must not also register as a
    harvest question.
    """
    normalized = normalize_for_match(text or "")
    if not normalized:
        return []
    tokens = tokenize(text or "", drop_stopwords=False)
    if not tokens:
        return []

    candidates: list[tuple[str, str, bool]] = []
    for axis, terms in _NORMALIZED_TERMS.items():
        bare_terms = _NORMALIZED_TERMS_BARE[axis]
        for term, bare in zip(terms, bare_terms):
            if not term:
                continue
            candidates.append((term, axis, " " in term))
    # Phrases first, then long tokens, so the most specific term wins the words.
    candidates.sort(key=lambda item: len(item[0]), reverse=True)

    consumed: set[int] = set()
    hits: dict[str, int] = {}
    for term, axis, is_phrase in candidates:
        term_tokens = term.split()
        span = len(term_tokens)
        if is_phrase:
            for start_index in range(len(tokens) - span + 1):
                window = tokens[start_index : start_index + span]
                if window == term_tokens and not (set(range(start_index, start_index + span)) & consumed):
                    consumed.update(range(start_index, start_index + span))
                    hits[axis] = hits.get(axis, 0) + 1
                    break
            continue
        for index, token in enumerate(tokens):
            if index in consumed:
                continue
            # A conjunction glued to the word ("وبتتسمد", "وبيتحصد") still names the axis.
            bare_token = token[1:] if token.startswith("و") and len(token) > 3 else token
            if (
                token == term
                or bare_token == term
                or strip_definite_article(token) == strip_definite_article(term)
            ):
                consumed.add(index)
                hits[axis] = hits.get(axis, 0) + 1
                break

    ordered = sorted(hits.items(), key=lambda item: item[1], reverse=True)
    return [axis for axis, _ in ordered]


# Everyday words next to the word the association's files use for the same thing. The
# file word is appended to the question before retrieval, so "أرضي مالحة" also searches
# for "ملوحة". Keys are compared after normalisation (ة -> ه, أ -> ا).
DIALECT_TO_FILE_WORDS: dict[str, str] = {
    "مالحه": "ملوحة",
    "ملحيه": "ملوحة",
    "املاح": "ملوحة",
    "الاملاح": "ملوحة",
    "ملوحه": "ملوحة",
    "قلويه": "ملوحة قلوية",
    "بترش": "رش مكافحة",
    "ارشها": "رش مكافحة",
}


def expand_with_file_words(text: str) -> str:
    """The question plus the files' own word for any everyday term it uses."""
    extra = []
    for token in tokenize(text or "", drop_stopwords=False):
        bare = strip_definite_article(token)
        word = DIALECT_TO_FILE_WORDS.get(token) or DIALECT_TO_FILE_WORDS.get(bare)
        if word and word not in extra:
            extra.append(word)
    return f"{text} {' '.join(extra)}" if extra else text
