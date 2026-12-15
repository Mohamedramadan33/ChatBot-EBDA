"""Message routing: free text is the default, menus only when the farmer asks for one.

The Gradio app ran every message through a choice-flow engine first, so a genuine
question that did not look like one of the scripted options was answered with
"لم نتعرف على اختيارك". Retrieval has to be the entry point. Only an explicit,
short navigation or registration phrase is treated as flow input; everything else,
including a question that mentions registration, goes to retrieval.
"""
from __future__ import annotations

from dataclasses import dataclass

from .i18n import t
from .text_normalize import normalize_for_match

MENU_PHRASES = (
    "القائمة",
    "القائمة الرئيسية",
    "menu",
    "main menu",
    "ابدأ",
    "ابدا",
    "start",
    "help",
    "مساعدة",
    "مساعده",
)

REGISTRATION_PHRASES = (
    "تسجيل",
    "تسجيل في الجمعية",
    "تسجيل في الجمعية (ebda)",
    "التسجيل في الجمعية",
    "تسجيل عضوية",
    "تسجيل بالجمعية",
    "register",
    "registration",
    "sign up",
    "anmeldung",
    "anmelden",
    "registrieren",
)

# Thanks and goodbyes get a short courteous reply instead of "we did not understand".
THANKS_PHRASES = (
    "شكرا", "شكرا جزيلا", "شكرا ليك", "شكرا لك", "شكرا يا باشا", "متشكر", "متشكرين",
    "متشكره", "تسلم", "تسلمي", "تسلم ايدك", "الف شكر", "ربنا يكرمك", "جزاك الله خيرا",
    "مع السلامه", "سلام", "باي", "thanks", "thank you", "thx", "bye", "danke", "danke schön", "danke schon", "vielen dank",
    "tschüss", "tschuss",
)

# Words that mean "join / become a member": a question with one of these next to the
# association gets a pointer to the registration command after its answer.
_JOIN_TERMS = ("انضم", "اشترك", "عضويه", "عضو", "اسجل", "تسجيل", "التسجيل")
_ASSOCIATION_TERMS = ("جمعيه", "للجمعيه", "بالجمعيه", "الجمعيه")
# The same intent in English and German, checked on the lower-cased text.
_JOIN_TERMS_LATIN = ("join", "member", "register", "sign up", "beitreten", "mitglied", "anmelden", "anmeldung")
_ASSOCIATION_TERMS_LATIN = ("association", "ebda", "verband", "verein", "vereinigung")

REGISTRATION_HINT = t("registration_hint", "ar")

# Words that turn a joining message into a question about joining rather than a request.
_REQUIREMENT_MARKERS = (
    "محتاج", "مطلوب", "اوراق", "ورق", "رسوم", "شروط", "تكلفه", "بفلوس",
    "documents", "requirements", "fees", "cost", "unterlagen", "gebuhren", "kosten",
)

# A phrase longer than this is treated as a question, never as a menu pick.
_MAX_COMMAND_LENGTH = 40


@dataclass(frozen=True)
class Route:
    kind: str  # "rag" | "navigation" | "registration" | "thanks"
    matched: str = ""


_MENU_NORMALIZED = {normalize_for_match(phrase) for phrase in MENU_PHRASES}
_REGISTRATION_NORMALIZED = {normalize_for_match(phrase) for phrase in REGISTRATION_PHRASES}
_THANKS_NORMALIZED = {normalize_for_match(phrase) for phrase in THANKS_PHRASES}


def route_message(text: str) -> Route:
    normalized = normalize_for_match(text or "")
    if not normalized:
        return Route("rag")
    if is_a_joining_request(text):
        # «إزاي أنضم للجمعية؟» is not a question to answer, it is the start of a
        # registration: the farmer asked how to join, so the flow opens instead of a
        # refusal with a hint under it. This sits in front of the scope check on purpose.
        return Route("registration", matched="join")
    if len(normalized) > _MAX_COMMAND_LENGTH:
        # Long enough to be a question, even if it contains "تسجيل" or "قائمة".
        return Route("rag")
    if normalized in _REGISTRATION_NORMALIZED:
        return Route("registration", matched=normalized)
    if normalized in _MENU_NORMALIZED:
        return Route("navigation", matched=normalized)
    if normalized in _THANKS_NORMALIZED:
        return Route("thanks", matched=normalized)
    return Route("rag")


def is_a_joining_request(text: str) -> bool:
    """A message that asks to join, rather than one that merely mentions joining.

    A join word plus either the association or a short message: «عايز أسجل» is a request,
    «الجمعية قدمت إيه للمزارعين؟» is a question. Anything long is left to retrieval. (15 Dec)
    """
    tokens = normalize_for_match(text or "").split()
    if not tokens:
        return False
    has_join = any(token in _JOIN_TERMS or token.lstrip("وا") in _JOIN_TERMS for token in tokens)
    if not has_join:
        lowered = (text or "").lower()
        has_join = any(term in lowered for term in _JOIN_TERMS_LATIN)
    if not has_join:
        return False
    # «التسجيل في الجمعية محتاج إيه من أوراق؟» asks about the requirements: it is a question
    # to answer, not a request to start, and opening the flow would ask for a name instead
    # of telling the farmer what to bring. (15 Dec)
    lowered = (text or "").lower()
    if any(marker in lowered for marker in _REQUIREMENT_MARKERS) or any(
        marker in tokens for marker in _REQUIREMENT_MARKERS
    ):
        return False
    return mentions_association(text) or len(tokens) <= 6


def asks_about_joining(text: str) -> bool:
    """True for "إزاي أنضم للجمعية؟" and the like: answered by retrieval, plus a hint."""
    tokens = normalize_for_match(text or "").split()
    has_join = any(token.lstrip("وا") in _JOIN_TERMS or token in _JOIN_TERMS for token in tokens)
    if has_join and mentions_association(text):
        return True
    lowered = (text or "").lower()
    return any(term in lowered for term in _JOIN_TERMS_LATIN) and any(
        term in lowered for term in _ASSOCIATION_TERMS_LATIN
    )


def mentions_association(text: str) -> bool:
    """The message is about the association itself ("الجمعية بتعمل إيه؟", "what is EBDA?")."""
    tokens = normalize_for_match(text or "").split()
    if any(token in _ASSOCIATION_TERMS or token.lstrip("و") in _ASSOCIATION_TERMS for token in tokens):
        return True
    lowered = (text or "").lower()
    return any(term in lowered for term in _ASSOCIATION_TERMS_LATIN)


def thanks_text(language: str = "ar") -> str:
    return t("thanks", language)


def menu_text(language: str = "ar") -> str:
    return t("menu", language)
