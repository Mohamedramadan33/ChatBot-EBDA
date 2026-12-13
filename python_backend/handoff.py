"""A farmer asking for a person, or a case beyond organic control, and what the bot says.

There are two ways into this path, and they end in the same place:

* the farmer asks for a person ("أكلم حد", "talk to a human"), detected here;
* the answer itself concludes the case is beyond organic control. That is the model's
  judgement, so it is made explicit: the prompt tells the model to end such an answer with
  ESCALATION_MARKER on its own line, and the answer path strips the marker and escalates.
  Every fire is logged, so the association can see how often the bot escalates and judge
  whether it is too eager or too shy.

Both carry the question, the crop, the governorate when it is known, and the language.

The destination is a phone number in an environment variable, so turning the handoff on
later is a config change and no code change:

    HANDOFF_WHATSAPP_NUMBER=201234567890

When it is set, the request is sent to that number on WhatsApp and the farmer is told it was
passed on. When it is unset, nothing is sent anywhere, the request is still logged, and the
farmer is told a team member will follow up, without any promise that a message went out.

Detection is a short list of phrases per language, deliberately specific: "أكلم حد" and
"speak to a person" are requests for a human, while "مكافحة" or "agent" alone are not.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone

from .i18n import DEFAULT_LANGUAGE, SUPPORTED

PHRASES: dict[str, tuple[str, ...]] = {
    "ar": (
        "اكلم حد", "أكلم حد", "اكلم شخص", "أكلم شخص", "حد من الفريق", "حد من الجمعية",
        "موظف", "مسئول", "مسؤول", "مش عايز بوت", "مش عايزة بوت", "كلمني مع حد",
        "عايز اتكلم مع انسان", "عايز أكلم إنسان", "كلم حد", "محتاج مساعدة بشرية",
        "مش بوت", "عايز حد يتابع",
    ),
    "en": (
        "talk to a human", "speak to a human", "talk to a person", "speak to a person",
        "talk to someone", "speak to someone", "real person", "human agent",
        "contact a person", "not a bot", "someone from the team", "call me back",
    ),
    "de": (
        "mit einem menschen", "mit einer person", "mit jemandem sprechen", "echte person",
        "mitarbeiter", "jemand vom team", "kein bot", "rückruf",
    ),
}

_WS = re.compile(r"\s+")

# A machine-readable marker, so the escalation is a decision the code can see rather than a
# sentence it has to guess at. The model is told to put it on its own last line; it is
# stripped from the answer before the farmer sees anything.
ESCALATION_MARKER = "[[NEEDS_ENGINEER]]"

REASON_ASKED = "asked_for_person"
REASON_BEYOND_ORGANIC = "beyond_organic_control"


def split_marker(text: str | None) -> tuple[str, bool]:
    """The answer without the escalation marker, and whether the marker was there."""
    body = text or ""
    if ESCALATION_MARKER not in body:
        return body, False
    cleaned = _WS.sub(" ", body.replace(ESCALATION_MARKER, " ")).strip()
    return cleaned, True


def has_marker(text: str | None) -> bool:
    return ESCALATION_MARKER in (text or "")


def _normalize(text: str | None) -> str:
    value = _WS.sub(" ", (text or "").strip().lower())
    # The Arabic phrases are written with and without hamza, so both are folded here.
    return value.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي")


def detect(text: str | None) -> bool:
    """True when the message asks for a person rather than for agronomic advice."""
    value = _normalize(text)
    if not value:
        return False
    for phrases in PHRASES.values():
        for phrase in phrases:
            if _normalize(phrase) in value:
                return True
    return False


def destination() -> str:
    """The number a handoff goes to, or an empty string when the handoff is off."""
    return os.environ.get("HANDOFF_WHATSAPP_NUMBER", "").strip()


def _lang(language: str | None) -> str:
    return language if language in SUPPORTED else DEFAULT_LANGUAGE


ACK_PASSED_ON = {
    "ar": "تمام، حولت طلبك لفريق الجمعية وهما هيتابعوا معاك.",
    "en": "Done, I passed your request to the association's team and they will follow up with you.",
    "de": "Erledigt, ich habe deine Anfrage an das Team des Verbands weitergegeben, es meldet sich bei dir.",
}

# With no destination configured nothing left this service, so the wording promises nothing
# beyond what actually happened: the request is on the dashboard the team already reads.
ACK_LOGGED = {
    "ar": "سجلت طلبك بالسؤال والمحصول والمحافظة في طلبات الجمعية، وفريق الجمعية بيشوف الطلبات دي.",
    "en": "I logged your request with the question, the crop and the governorate in the association's requests, which the team reads.",
    "de": "Ich habe deine Anfrage mit Frage, Kultur und Gouvernement in den Anfragen des Verbands gespeichert; das Team liest diese Anfragen.",
}

def ack(language: str | None, passed_on: bool) -> str:
    """What the farmer is told after asking for a person.

    `passed_on` is true only when a destination was configured. Nothing here promises a
    callback that this service cannot make: when the handoff is off, the request is logged
    and read on the dashboard, and that is exactly what the answer says. A case beyond
    organic control does not use this text; it closes with the engineer line instead.
    """
    lang = _lang(language)
    return (ACK_PASSED_ON if passed_on else ACK_LOGGED)[lang]


def notification(
    question: str,
    recent_questions: list[str],
    channel: str,
    language: str,
    session_id: str,
    crop: str = "",
    governorate: str = "",
    reason: str = REASON_ASKED,
) -> str:
    """The short message that reaches the configured number."""
    heading = (
        "حالة خارجة عن السيطرة العضوية — محتاجة مهندس من الجمعية"
        if reason == REASON_BEYOND_ORGANIC
        else "طلب تحويل لشخص من مستشار الجمعية الزراعية"
    )
    lines = [
        heading,
        f"القناة: {channel}",
        f"اللغة: {language}",
        f"السؤال: {question.strip()[:400] or '(صورة أو رسالة صوتية)'}",
    ]
    if crop:
        lines.append(f"المحصول: {crop}")
    if governorate:
        lines.append(f"المحافظة: {governorate}")
    earlier = [item.strip()[:160] for item in recent_questions if item.strip()][-3:]
    if earlier:
        lines.append("آخر أسئلته: " + " | ".join(earlier))
    lines.append(f"المحادثة: {session_id}")
    lines.append("الوقت: " + datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    return "\n".join(lines)