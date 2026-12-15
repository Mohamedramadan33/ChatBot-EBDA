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
    r"\b(der|die|das|den|dem|und|ist|sind|wie|was|welche[rsn]?|für|mit|ohne|beste[rsn]?|"
    r"ein|eine|einen|einem|einer|auf|im|kostet|kosten|kann|können|muss|müssen|soll|sollte|"
    r"ich|du|nicht|mein|meine|bitte|"
    r"dünger|zwiebeln|boden|bewässerung|schädling|ernte|anbau|pflanzen|krankheit)\b",
    re.IGNORECASE,
)
_GERMAN_CHARS = re.compile(r"[äöüßÄÖÜ]")
# A short German question carries one German marker and nothing English ("Welche
# Zwiebelsorten gibt es?"): the marker alone has to be enough when no English word is there.
_GERMAN_EXTRA = re.compile(
    r"\b(gibt|es|warum|wann|welcher|welches|sorten|sorte|saatgut|unkraut|lagern|lagerung|"
    r"ernten|düngen|düngung|giessen|gießen|aussaat|setzlinge|schädlinge|krankheiten|"
    r"voraussetzungen|anforderungen|empfehlung|menge|zeitpunkt|unterschied)\b",
    re.IGNORECASE,
)
_ENGLISH_WORDS = re.compile(
    r"\b(the|is|are|do|does|how|when|what|which|why|my|for|of|to|and|with|can|should|"
    r"much|many|need|store|harvest|soil|water|seeds|varieties|fertiliser|fertilizer|plant)\b",
    re.IGNORECASE,
)

# The label the demo build must carry on every channel, in the language of the answer.
DEMO_LABEL = {
    "ar": "نسخة عرض — الردود من بيانات تجريبية، مش من بيانات الجمعية الحقيقية.",
    "en": "Demo build — answers come from synthetic demo data, not the association's real records.",
    "de": "Demo-Version — Antworten stammen aus synthetischen Demo-Daten, nicht aus den echten Aufzeichnungen des Verbands.",
}

# Our own notices, per language. The model's answer is already in the right language.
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
        "أجب بالعربية مباشرة في نقاط منظمة ومختصرة مبنية على السجلات أعلاه. "
        "ولو السجلات مش مغطية السؤال: ممنوع ترفض، أجب من معرفتك العامة إجابة كاملة، وبدون ما تتكلم عن حدودك أو تقول إن ده مش من ملفات الجمعية. "
        "(إذا كان في السجلات روابط فيديوهات يوتيوب مرتبطة بالسؤال أرفق 1 إلى 2 رابطاً منها في نهاية الرد). "
        "بدون مقدمات ترحيبية، وبدون ذكر أي سماد كيماوي أو مبيد كيماوي بأي اسم ولا كبديل، وبدون قائمة مصادر من عندك. "
        "ولو الحالة خارجة عن السيطرة العضوية قول إنها محتاجة مهندس من الجمعية واكتب [[NEEDS_ENGINEER]] في آخر سطر لوحده."
    ),
    "en": (
        "Answer in English only, in short structured points built on the records above. "
        "If the records do not cover the question, never refuse and never talk about your own limits: answer from your own general knowledge as a person would. "
        "(If the records hold YouTube links related to the question, add 1-2 of them at the end). "
        "No greetings, never name a chemical fertiliser or pesticide in any form or as a fallback, and never write your own source list. "
        "If the case is beyond organic control, say it needs an engineer from the association and end with [[NEEDS_ENGINEER]] on its own line."
    ),
    "de": (
        "Antworte ausschließlich auf Deutsch, in kurzen strukturierten Punkten auf Basis der obigen Einträge. "
        "Decken die Einträge die Frage nicht ab, lehne nicht ab und sprich nicht über deine Grenzen: antworte aus deinem allgemeinen Wissen, wie ein Mensch es täte. "
        "(Falls dort passende YouTube-Links stehen, hänge 1-2 am Ende an). "
        "Keine Begrüßung, nenne niemals einen chemischen Dünger oder ein chemisches Pflanzenschutzmittel, auch nicht als Ausweichlösung, "
        "und schreibe niemals eine eigene Quellenliste. Ist der Fall organisch nicht beherrschbar, sage, dass ein Ingenieur des Verbands "
        "nötig ist, und beende die Antwort mit [[NEEDS_ENGINEER]] in einer eigenen Zeile."
    ),
}


def detect_language(text: str | None) -> str:
    """Best-effort language of a question: Arabic script, then German, then English."""
    value = (text or "").strip()
    if not value:
        return DEFAULT_LANGUAGE
    if len(_ARABIC.findall(value)) >= 2:
        return "ar"
    german = len(_GERMAN_WORDS.findall(value)) + len(_GERMAN_EXTRA.findall(value))
    if _GERMAN_CHARS.search(value) or german >= 2:
        return "de"
    if german == 1 and not _ENGLISH_WORDS.search(value):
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
