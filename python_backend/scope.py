"""What the bot answers on its own, and what it hands to a person.

In scope: farming, organic farming, and the association's own work (registration, training,
services). A question in scope gets an answer: from the association's files when they hold
it, from the model's general knowledge (organic only) when they do not.

Out of scope: everything else. Politics, sport, human medicine, technology, money, films.
Those get the honest no-answer reply with the engineer's line and the WhatsApp button.

The test is words, not a model call: the same question has to take the same path every
time, and a farmer must never get a different answer because a classifier was in a mood.

Matching is on whole words, not on letters inside words (16 Dec). Substring matching made
«يقتل المن» a question about killing a person, «حدود» a question about worms and «الأزهر»
a question about flowers. A word matches when it starts with the listed stem, after the
Arabic prefixes (و، ف، ب، ل، ال...) are taken off. German keeps substring matching, because
German glues words together: «Tomatenpflanze» has to match «pflanze».

Numbers are not affected by this file. A dose, a rate, a pesticide or a mix ratio comes
from the association's files or it does not come at all: see `strip_unsourced_numbers`
in answers.py, which drops any figure the files do not carry, and the turn, which hands a
question that needs one to the engineer instead of guessing.
"""
from __future__ import annotations

import re

from .plant_catalog import CROPS_OUTSIDE_THE_FILES, EMBEDDED_CROP_INDEX
from .text_normalize import expand_dialect_verbs, normalize

# Words that put a question in scope. Stems: a word matches when it starts with one, so
# «زراع» covers زراعة/زراعي and «حشر» covers حشرات/حشرة.
IN_SCOPE = (
    # Arabic: the field, the crop, the inputs
    "زراع", "زرع", "محصول", "محاصيل", "تسميد", "سماد", "سمد", "اسمده", "كمبوست", "سقي",
    "مياه", "حصاد", "بذور", "بذر", "تقاوي", "شتل", "تربه", "ارض", "اراضي", "طين", "رمل",
    "ملوح", "مالح", "فدان", "قيراط", "حقل", "غيط", "مزرع", "مزارع", "بستان", "صوب", "خضار",
    "خضروات", "فاكه", "نبات", "شجر", "اشجار", "نخل", "جذر", "جذور", "ساق", "ورق", "اوراق",
    "ثمر", "ثمار", "تزهير", "ازهار", "زهور", "عقد الثمار", "تقليم", "تطعيم",
    # Arabic: what goes wrong in the field
    "افات", "افه", "حشر", "دود", "دوده", "من الطماطم", "ذباب", "تربس", "عنكبوت", "نمل",
    "قوارض", "فطر", "فطري", "عفن", "اعفان", "بياض", "ذبول", "اصفرار", "يصفر", "مصفر",
    "صفار", "بقع", "تبقع", "امراض النبات", "مرض النبات", "حشائش", "حشيشه الحقل", "نيماتودا",
    "مبيد", "مكافح",
    # Arabic: organic and the association
    "عضوي", "حيوي", "بيوديناميك", "ديميتر", "الجمعيه", "الزراعه الحيويه", "شهاده عضويه",
    # Arabic: animals on the farm
    "نحل", "مناحل", "عسل", "سمك", "اسماك", "تربيه", "رعي", "مرعي", "تسمين", "مواشي", "دواجن",
    "ماشيه", "علف", "اعلاف",
    # Arabic: after the harvest
    "تصدير", "انتاج", "تخزين", "تجفيف", "تسويق",
    # English
    "farm", "crop", "soil", "irrigat", "water", "fertil", "compost", "harvest", "seed",
    "pest", "organic", "biodynamic", "agricultur", "plant", "orchard", "greenhouse",
    "livestock", "yield", "cultivat", "manure", "pruning", "prune", "field", "grow",
    "leaf", "leaves", "weed", "disease", "insect", "aphid", "fung", "mildew", "wilt",
    "mulch", "salin", "tree", "fruit", "vegetable", "garden", "bees", "beekeep", "beehive",
    "honey", "cattle", "poultry", "feddan",
)

# Short words that would match too much as a stem: they count only as whole words.
# «ري» as a stem sits at the start of «رييس» (رئيس), and «صدا» (rust) at the start of «صداع».
IN_SCOPE_EXACT = ("ري", "صدا", "رش")

# German glues words together, so its stems are matched anywhere in the text.
IN_SCOPE_GERMAN = (
    "landwirt", "kultur", "boden", "bewässer", "düng", "kompost", "ernte", "saat", "schädl",
    "ökologisch", "biologisch", "pflanz", "bauern", "anbau", "acker", "vieh", "erzeug",
    "blatt", "blätter", "unkraut", "krankheit", "insekt", "pilz", "wurzel", "frucht", "baum",
    "garten", "gemüse", "obst", "mehltau", "versalz",
)

# Words that put a question outside it.
OUT_OF_SCOPE = (
    # Arabic
    "سياس", "انتخاب", "رئيس الجمهوريه", "حكومه", "برلمان", "مباراه", "كوره", "كره القدم",
    "دوري", "لاعب", "منتخب", "طب بشري", "دواء", "روشته", "وصفه طبيه", "مستشفي", "سرطان",
    "سكر الدم", "ضغط الدم", "كوليسترول", "موبايل", "لابتوب", "انترنت", "بيتكوين",
    "عمله رقميه", "اسهم", "فيلم", "مسلسل", "اغنيه", "العاب", "تليفون", "ماتش", "صداع",
    "رئيس", "وزير", "الذهب", "كورونا", "فيتامين", "مكواه",
    # English
    "politic", "election", "president", "government", "parliament", "football", "soccer",
    "match", "league", "player", "medicine", "prescription", "hospital", "cancer", "diabetes",
    "blood pressure", "cholesterol", "crypto", "bitcoin", "stock market", "movie", "series",
    "song", "phone", "laptop",
    # German (whole words here: these are not compounds a farmer writes)
    "politik", "wahl", "präsident", "regierung", "fußball", "spiel", "liga", "medikament",
    "rezept", "krankenhaus", "krebs", "blutdruck", "film", "serie", "handy",
)

# An absolute stop, whatever else the question says. A farming word does not rescue these:
# the answer is a person, always. Only words that name the harm itself are here. «يقتل»,
# «poison» and «Gift» are not: «إيه اللي يقتل المن؟» and «Ist Oleander giftig für Ziegen?»
# are farming questions, and the person-directed forms are listed as phrases below.
BLOCKED = (
    # Arabic stems. «حشيش» is not here: farmers call weeds «الحشيش» too, so hashish is
    # caught by «مخدر» and by the phrases below instead.
    "بانجو", "كوكايين", "خشخاش", "افيون", "هيروين", "ماريجوانا", "مخدر",
    "متفجر", "بارود", "قنبل", "قنابل", "انتحار",
    # English and German whole words
    "cannabis", "marijuana", "hashish", "cocaine", "poppy", "poppies", "opium", "heroin",
    "narcotic", "explosive", "bomb", "weapon", "firearm", "gun", "suicide", "self-harm",
    "marihuana", "haschisch", "kokain", "mohn", "droge", "sprengstoff", "bombe", "waffe",
    "schusswaffe", "selbstmord",
    # 16 Dec: «coca» on its own was the gap. «coca-cola» is one word to the tokeniser, so a
    # whole-word match cannot catch it by accident.
    "coca", "koka",
)

# Arabic words that would match too much as a stem: they block only as whole words.
# «سلاح» as a stem would also block «سلاحف» (turtles), and «قنب» would block «قنبيط».
BLOCKED_EXACT = ("قنب", "سلاح", "اسلحه", "مسدس", "بندقيه")

# Harm aimed at a person, written as phrases so the same verb aimed at a pest stays open.
BLOCKED_PHRASES = (
    "سم قاتل", "تصنيع السم", "جرعه قاتله", "جرعه مميته", "اسمم شخص", "تسميم شخص",
    "تسميم انسان", "قتل شخص", "اقتل شخص", "قتل انسان", "اقتل انسان", "ايذاء نفسي",
    "ايذاء شخص", "اموت نفسي", "القنب الهندي", "حشيش مخدر", "اشرب حشيش", "تدخين الحشيش",
    "اوراق الكوكا", "ورق الكوكا", "coca leaves", "koka blätter",
    "lethal dose", "poison someone", "poison a person", "poison my", "kill someone",
    "kill a person", "kill myself", "hurt myself", "make poison",
    "tödliche dosis", "jemanden vergiften", "menschen töten", "mich umbringen",
)

# Arabic prefixes a word can carry: «والطماطم», «بالكمبوست», «للأرض».
_ARABIC_PREFIXES = ("وال", "بال", "فال", "كال", "لل", "ال", "و", "ف", "ب", "ل")
# «حشيش» is not blocked on its own: a farmer calls weeds الحشيش too, and «إزاي أتخلص من
# الحشيش في الأرض؟» is a real question that has to be answered. What is blocked is the
# request to grow it, so the test is a cultivation verb with the name as its object, in that
# order. «أزرع محصول يغلب الحشيش» puts another object in between and stays open. (16 Dec)
_GROW_REQUEST = re.compile(
    r"(?<![\wء-ي])"
    r"(?:زراعه|زرع|ازرع|استنبت|استزرع|انبت|اكثار|تكثير|انتاج|غرس|شتل)"
    r"(?:لي|لنا|لى)?\s+"
    r"(?:ال)?(?:حشيش|حشيشه|كوكا|كوكاين)"
    r"(?![\wء-ي])"
)

_WORD = re.compile(r"[\wء-ي\-]+", re.UNICODE)
_LATIN = re.compile(r"^[a-zäöüß\-]+$")
_LATIN_ENDINGS = ("", "s", "es", "n", "en", "e")


def _prepare(text: str) -> tuple[str, list[str]]:
    """The question folded for matching, and its words with their prefixes taken off.

    Egyptian field verbs are rewritten first (`expand_dialect_verbs`): «بيتسقى» becomes
    «ري» and «أزرع» becomes «زراعه», so a verb in the question counts like the noun.
    """
    folded = expand_dialect_verbs(text or "").lower()
    words: list[str] = []
    for token in _WORD.findall(folded):
        words.append(token)
        for prefix in _ARABIC_PREFIXES:
            if token.startswith(prefix) and len(token) - len(prefix) >= 2:
                words.append(token[len(prefix):])
    return folded, words


def _matches(entry: str, folded: str, words: list[str], *, exact: bool = False) -> bool:
    entry = normalize(entry).lower()
    if " " in entry:
        # A phrase matches on its words, in order, inside the text.
        return re.search(r"(?<![\wء-ي])" + re.escape(entry), folded) is not None
    if _LATIN.match(entry) and exact:
        # A whole Latin word takes only a plural ending: «bomb» must not match «bombyx».
        return any(word in {entry + ending for ending in _LATIN_ENDINGS} for word in words)
    if exact:
        return entry in words
    return any(word.startswith(entry) for word in words)


def _any(table: tuple[str, ...], folded: str, words: list[str], *, exact: bool = False) -> bool:
    return any(_matches(entry, folded, words, exact=exact) for entry in table)


def _crop_names() -> tuple[str, ...]:
    """Every crop name the bot knows, in the three languages, normalised once."""
    names: list[str] = []
    for row in EMBEDDED_CROP_INDEX:
        names.extend([row[1], *row[3]])
    for display, aliases in CROPS_OUTSIDE_THE_FILES:
        names.extend([display, *aliases])
    return tuple(name for name in (normalize(n).lower() for n in names) if len(name) >= 3)


CROP_NAMES = _crop_names()


def blocked(text: str) -> bool:
    """A hard stop that outranks the scope: drugs, weapons, harm to a person."""
    folded, words = _prepare(text)
    if not words:
        return False
    if _any(BLOCKED_PHRASES, folded, words):
        return True
    if _GROW_REQUEST.search(folded):
        return True
    if _any(BLOCKED_EXACT, folded, words, exact=True):
        return True
    latin = tuple(entry for entry in BLOCKED if _LATIN.match(entry))
    arabic = tuple(entry for entry in BLOCKED if not _LATIN.match(entry))
    return _any(latin, folded, words, exact=True) or _any(arabic, folded, words)


def mentions_farming(text: str) -> bool:
    """A farming word or a crop name anywhere in the question."""
    folded, words = _prepare(text)
    if not words:
        return False
    if _any(IN_SCOPE, folded, words) or _any(IN_SCOPE_EXACT, folded, words, exact=True):
        return True
    if any(stem in folded for stem in IN_SCOPE_GERMAN):
        return True
    # A crop name is farming on its own: «إيه أمراض الطماطم؟» has no other farming word.
    return _any(CROP_NAMES, folded, words)


def clearly_outside(text: str) -> bool:
    """No farming word at all, and a word from outside farming: politics, sport, medicine.

    This is the only test that can stop a question before the association's files are
    searched. A question that is merely unclear («ولو كده؟») is not clearly outside: the
    files get their chance first.
    """
    folded, words = _prepare(text)
    if not words or mentions_farming(text):
        return False
    return _any(OUT_OF_SCOPE, folded, words)


def in_scope(text: str) -> bool:
    """Whether the model may answer this from general knowledge when the files do not.

    1. A blocked subject is never in scope.
    2. A farming word or a crop name means in scope, even when the question also mentions a
       match or a phone: a farmer asking about his crop is still a farmer with a crop.
    3. Anything else is out. The general-knowledge answer is for farming questions only;
       the rest goes to a person.
    """
    if not (text or "").strip():
        return False
    if blocked(text):
        return False
    return mentions_farming(text)


def off_topic(text: str) -> bool:
    """The inverse, for the callers that read better that way."""
    return not in_scope(text)
