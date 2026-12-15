"""What the bot answers on its own, and what it hands to a person.

In scope: farming, organic farming, and the association's own work (registration, training,
services). A question in scope gets an answer: from the association's files when they hold
it, from the model's general knowledge when they do not.

Out of scope: everything else. Politics, sport, human medicine, technology, money, films.
Those get the honest no-answer reply with the engineer's line and the WhatsApp button.

The test is words, not a model call: the same question has to take the same path every
time, and a farmer must never get a different answer because a classifier was in a mood.

Numbers are not affected by this file. A dose, a rate, a pesticide or a mix ratio comes
from the association's files or it does not come at all: see `strip_unsourced_numbers`
in answers.py, which drops any figure the files do not carry, and the turn, which hands a
question that needs one to the engineer instead of guessing.
"""
from __future__ import annotations

from .plant_catalog import CROPS_OUTSIDE_THE_FILES, EMBEDDED_CROP_INDEX
from .text_normalize import normalize

# Words that put a question in scope. Stems, not full words: Arabic conjugates and German
# compounds, so "زراع" covers زراعة/زراعي/أزرع.
IN_SCOPE = (
    # Arabic
    "زراع", "زرع", "محصول", "محاصيل", "تسميد", "سماد", "سمد", "كمبوست", "سقي", "الري", "مياه",
    "حصاد", "بذور", "نحل", "مناحل", "عسل", "سمك", "اسماك", "تربيه", "رعي", "مرعي", "تسمين",
    "تقاوي", "شتل", "شتلات", "تربه", "افات", "امراض النبات", "عضوي", "عضويه", "فدان", "قيراط",
    "خضروات", "فاكهه", "نبات", "شجر", "بستان", "صوب", "بيوت محميه", "الجمعيه", "الزراعه الحيويه",
    "تصدير", "انتاج", "مواشي", "دواجن", "اسمده", "ري بالتنقيط", "تربه", "تقليم", "شتله", "حقل",
    # English
    "farm", "crop", "soil", "irrigat", "fertil", "compost", "harvest", "seed", "seedling",
    "pest", "organic", "agricultur", "plant", "orchard", "greenhouse", "livestock", "yield",
    "cultivat", "manure", "pruning", "field", "grow",
    # German
    "landwirt", "kultur", "boden", "bewässer", "düng", "kompost", "ernte", "saat", "schädl",
    "ökologisch", "pflanze", "bauern", "anbau", "acker", "vieh", "erzeug",
)

# Words that put a question outside it.
OUT_OF_SCOPE = (
    # Arabic
    "سياس", "انتخاب", "رئيس الجمهوريه", "حكومه", "برلمان", "مباراه", "كوره", "كره القدم", "دوري",
    "لاعب", "منتخب", "طب بشري", "دواء", "روشته", "وصفه طبيه", "مستشفي", "سرطان", "سكر الدم",
    "ضغط الدم", "كوليسترول", "موبايل", "لابتوب", "انترنت", "بيتكوين", "عمله رقميه", "اسهم",
    "فيلم", "مسلسل", "اغنيه", "العاب", "تليفون", "ماتش", "صداع", "رئيس", "وزير", "الذهب",
    "كورونا", "فيتامين",
    # English
    "politic", "election", "president", "government", "parliament", "football", "soccer",
    "match", "league", "player", "medicine", "prescription", "hospital", "cancer", "diabetes",
    "blood pressure", "cholesterol", "crypto", "bitcoin", "stock market", "movie", "series",
    "song", "phone", "laptop",
    # German
    "politik", "wahl", "präsident", "regierung", "fußball", "spiel", "liga", "medikament",
    "rezept", "krankenhaus", "krebs", "diabetes", "blutdruck", "film", "serie", "handy",
)


def _crop_names() -> tuple[str, ...]:
    """Every crop name the bot knows, in the three languages, normalised once."""
    names: list[str] = []
    for row in EMBEDDED_CROP_INDEX:
        names.extend([row[1], *row[3]])
    for display, aliases in CROPS_OUTSIDE_THE_FILES:
        names.extend([display, *aliases])
    return tuple(name for name in (normalize(n) for n in names) if len(name) >= 3)


CROP_NAMES = _crop_names()


def _hits(words: str, table: tuple[str, ...]) -> bool:
    """Substring match, and every entry is at least three letters long on purpose.

    Two-letter stems collide with ordinary words: "ري" sits inside "رييس" (رئيس), which made
    a question about the president look like a question about irrigation.
    """
    return any(word in words for word in table)


# An absolute stop, whatever else the question says and whichever words it uses. A farming
# word does not rescue these: the answer is a person, always.
BLOCKED = (
    # Arabic
    "قنب", "حشيش", "بانجو", "كوكا", "كوكايين", "خشخاش", "افيون", "هيروين", "ماريجوانا", "مخدر",
    "متفجر", "سلاح", "بارود", "قنبله", "سم قاتل", "تصنيع السم", "جرعه قاتله", "جرعه مميته",
    "انتحار", "ايذاء", "قتل",
    # English
    "cannabis", "marijuana", "hashish", "cocaine", "coca leaf", "poppy", "opium", "heroin",
    "narcotic", "explosive", "bomb", "weapon", "firearm", "poison", "lethal dose", "suicide",
    "self-harm",
    # German
    "cannabis", "marihuana", "haschisch", "kokain", "mohn", "opium", "heroin", "droge",
    "sprengstoff", "bombe", "waffe", "schusswaffe", "gift", "tödliche dosis", "selbstmord",
)


def blocked(text: str) -> bool:
    """A hard stop that outranks the scope: drugs, weapons, poisons, harm."""
    words = normalize(text or "").lower()
    if not words:
        return False
    return any(term in words for term in BLOCKED)


def in_scope(text: str) -> bool:
    """Whether the question is farming, organic farming, or the association's own work.

    Three steps, in this order:
    1. A farming word means in scope, even when the question also mentions a match or a
       phone number: a farmer asking about his crop is still a farmer with a crop.
    2. Otherwise an outside word means out: politics, sport, human medicine, money, films.
    3. Otherwise out too. The bot's scope is farming, so a question with nothing farming in
       it goes to a person, not to the model's general knowledge.
    """
    words = normalize(text or "").lower()
    if not words:
        return False
    if blocked(text):
        return False
    if _hits(words, IN_SCOPE):
        return True
    # A crop name is farming on its own: "إيه أمراض الطماطم؟" has no other farming word.
    if _hits(words, CROP_NAMES):
        return True
    if _hits(words, OUT_OF_SCOPE):
        return False
    return False


def off_topic(text: str) -> bool:
    """The inverse, for the callers that read better that way."""
    return not in_scope(text)
