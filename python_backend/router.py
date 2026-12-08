"""Message routing: free text is the default, menus only when the farmer asks for one.

The Gradio app ran every message through a choice-flow engine first, so a genuine
question that did not look like one of the scripted options was answered with
"لم نتعرف على اختيارك". Retrieval has to be the entry point. Only an explicit,
short navigation or registration phrase is treated as flow input; everything else,
including a question that mentions registration, goes to retrieval.
"""
from __future__ import annotations

from dataclasses import dataclass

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
)

# A phrase longer than this is treated as a question, never as a menu pick.
_MAX_COMMAND_LENGTH = 40


@dataclass(frozen=True)
class Route:
    kind: str  # "rag" | "navigation" | "registration"
    matched: str = ""


_MENU_NORMALIZED = {normalize_for_match(phrase) for phrase in MENU_PHRASES}
_REGISTRATION_NORMALIZED = {normalize_for_match(phrase) for phrase in REGISTRATION_PHRASES}


def route_message(text: str) -> Route:
    normalized = normalize_for_match(text or "")
    if not normalized:
        return Route("rag")
    if len(normalized) > _MAX_COMMAND_LENGTH:
        # Long enough to be a question, even if it contains "تسجيل" or "قائمة".
        return Route("rag")
    if normalized in _REGISTRATION_NORMALIZED:
        return Route("registration", matched=normalized)
    if normalized in _MENU_NORMALIZED:
        return Route("navigation", matched=normalized)
    return Route("rag")


def menu_text() -> str:
    return (
        "تحت أمرك. تقدر تسألني سؤالك الزراعي مباشرة باللي انت عايزه، أو تختار من دول:\n"
        "• اكتب اسم المحصول والمشكلة، وأنا أدور في ملفات الجمعية وأرد عليك بالمصدر.\n"
        "• اكتب «تسجيل» لو عايز تسجل في الجمعية.\n"
        "• اكتب «الأسئلة الشائعة» لو عايز أهم أسئلة الزراعة العضوية."
    )
