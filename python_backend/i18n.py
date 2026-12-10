"""Language handling for the three doors (WhatsApp, Messenger, website widget).

One advisor, three channels, three languages. The language of a turn is the language of
the question, detected here, and it decides three things: the language the model is told
to answer in, the wording of the notices we write ourselves (no-evidence, rate limit), and
the wording of the demo label that has to appear on every channel.

Detection is deliberately cheap and offline: Arabic script, then German markers, then
English. A mis-detection costs a label in the wrong language, never a wrong answer.
"""
from __future__ import annotations

import os
import re

SUPPORTED = ("ar", "en", "de")
DEFAULT_LANGUAGE = "ar"

LANGUAGE_NAME = {"ar": "العربية", "en": "English", "de": "Deutsch"}

_ARABIC = re.compile(r"[\u0600-\u06FF]")
_GERMAN_WORDS = re.compile(
    r"\b(der|die|das|und|ist|sind|wie|was|welche[rsn]?|für|mit|ohne|beste[rsn]?|"
    r"dünger|zwiebeln|boden|bewässerung|schädling|ernte|anbau|pflanzen|krankheit)\b",
    re.IGNORECASE,
)
_GERMAN_CHARS = re.compile(r"[äöüßÄÖÜ]")

# The label the demo build must carry on every channel, in the language of the answer.
DEMO_LABEL = {
    "ar": "نسخة عرض — الردود من بيانات تجريبية، مش من ملفات الجمعية الحقيقية.",
    "en": "Demo build — answers come from synthetic demo data, not the association's real records.",
    "de": "Demo-Version — Antworten stammen aus synthetischen Demo-Daten, nicht aus den echten Aufzeichnungen des Verbands.",
}

# Our own notices, per language. The model's answer is already in the right language.
NO_EVIDENCE_NOTICE = {
    "ar": "مفيش في ملفات الجمعية سجل يغطي السؤال ده، فالإجابة اللي تحت إجابة عامة ومش من ملفات الجمعية.",
    "en": "The association's files have no record covering this question, so the answer below is general advice, not the association's guidance.",
    "de": "In den Dateien des Verbands gibt es keinen Eintrag zu dieser Frage. Die Antwort unten ist eine allgemeine Empfehlung, keine Empfehlung des Verbands.",
}
GENERAL_ADVICE_LABEL = {
    "ar": "إجابة عامة (مش من ملفات الجمعية)",
    "en": "General advice (not from the association's files)",
    "de": "Allgemeine Empfehlung (nicht aus den Dateien des Verbands)",
}
SOURCES_HEADER = {
    "ar": "المصادر من ملفات الجمعية:",
    "en": "Sources from the association's files:",
    "de": "Quellen aus den Dateien des Verbands:",
}

RATE_LIMITED = {
    "ar": "وصلتني رسايل كتير منك في وقت قصير. استنى شوية وابعت تاني.",
    "en": "That is a lot of messages in a short time. Please wait a moment and send again.",
    "de": "Das sind viele Nachrichten in kurzer Zeit. Bitte warte einen Moment und schick es noch einmal.",
}

EMPTY_MESSAGE = {
    "ar": "اكتب سؤالك أو ارفع صورة النبات للفحص.",
    "en": "Type your question or attach a photo of the plant.",
    "de": "Schreib deine Frage oder häng ein Foto der Pflanze an.",
}

# The sentence that closes the retrieval prompt. The rest of the prompt stays Arabic; the
# model is told which language the visible answer has to be in.
ANSWER_INSTRUCTION = {
    "ar": (
        "أجب بالعربية مباشرة في نقاط منظمة ومختصرة مبنية على السجلات أعلاه فقط "
        "(وإذا كان في السجلات روابط فيديوهات يوتيوب مرتبطة بالسؤال أرفق 1 إلى 2 رابطاً منها في نهاية الرد)، "
        "بدون مقدمات ترحيبية وبدون أي كيماويات وبدون قائمة مصادر من عندك."
    ),
    "en": (
        "Answer in English only, in short structured points built strictly on the records above "
        "(if the records hold YouTube links related to the question, add 1-2 of them at the end). "
        "No greetings, no synthetic chemicals, and never write your own source list."
    ),
    "de": (
        "Antworte ausschließlich auf Deutsch, in kurzen strukturierten Punkten und streng auf Basis "
        "der obigen Einträge (falls dort passende YouTube-Links stehen, hänge 1-2 am Ende an). "
        "Keine Begrüßung, keine synthetischen Chemikalien, und schreibe niemals eine eigene Quellenliste."
    ),
}


def detect_language(text: str | None) -> str:
    """Best-effort language of a question: Arabic script, then German, then English."""
    value = (text or "").strip()
    if not value:
        return DEFAULT_LANGUAGE
    if len(_ARABIC.findall(value)) >= 2:
        return "ar"
    if _GERMAN_CHARS.search(value) or len(_GERMAN_WORDS.findall(value)) >= 2:
        return "de"
    return "en"


def label_enabled() -> bool:
    return os.environ.get("DEMO_LABEL_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}


def add_demo_label(text: str, language: str | None = None) -> str:
    """Append the demo label once, in the language of the text itself."""
    body = (text or "").strip()
    if not body or not label_enabled():
        return body
    lang = language if language in SUPPORTED else detect_language(body)
    label = DEMO_LABEL[lang]
    if label in body:
        return body
    return f"{body}\n\n{label}"
