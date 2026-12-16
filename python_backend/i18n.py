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


# ===========================================================================
# Fixed bot messages and choice buttons in ar / en / de
#
# The association's files stay in Arabic and retrieval runs in Arabic. Everything the
# bot says in its own voice (registration steps, thanks, menus, button titles) is written
# here once per language instead of being machine-translated at runtime.
# ===========================================================================
import json as _json
from pathlib import Path as _Path

LANGUAGES = ("ar", "en", "de")

_ARABIC_LETTERS = re.compile(r"[؀-ۿ]")
_LATIN_LETTERS = re.compile(r"[A-Za-zÀ-ɏ]")
_GERMAN_MARKERS = (
    " ich ", " wie ", " was ", " welche", " der ", " die ", " das ", " und ", " ist ",
    " nicht ", " mein", " danke", " hallo", "ä", "ö", "ü", "ß",
    # Single German words a farmer may send on their own.
    " anmeldung ", " anmelden ", " registrieren ", " abbrechen ", " bestätigen ", " tschüss ",
    " verband ", " beitreten ", " bewässer", " dünger", " schädling", " ernte",
)

MESSAGES: dict[str, dict[str, str]] = {
    "no_evidence_notice": {
        "ar": "مفيش عندنا سجل يغطي السؤال ده، فالإجابة اللي تحت إجابة عامة ومش من توصيات الجمعية.",
        "en": "We have no record covering this question, so the answer below is general advice, not the association's guidance.",
        "de": "Die Unterlagen des Verbands enthalten keinen Eintrag zu dieser Frage. Die folgende Antwort ist ein allgemeiner Hinweis, keine Empfehlung des Verbands.",
    },
    "general_advice_label": {
        "ar": "إجابة عامة",
        "en": "General advice",
        "de": "Allgemeiner Hinweis",
    },
    "sources_header": {
        "ar": "المصادر من ملفات الجمعية:",
        "en": "Sources from the association's files:",
        "de": "Quellen aus den Unterlagen des Verbands:",
    },
    "videos_header": {
        "ar": "فيديوهات إرشادية من قناة الجمعية:",
        "en": "Guidance videos from the association's channel:",
        "de": "Lehrvideos vom Kanal des Verbands:",
    },
    "registration_hint": {
        "ar": "لو عايز تسجل في الجمعية دلوقتي، اكتب «تسجيل» وأنا هكمل معاك البيانات خطوة بخطوة.",
        "en": "To register with the association now, type “register” and I will take your details step by step.",
        "de": "Um sich jetzt beim Verband anzumelden, schreiben Sie „Anmeldung“ und ich nehme Ihre Angaben Schritt für Schritt auf.",
    },
    "thanks": {
        "ar": "العفو، تحت أمرك في أي وقت. لو عندك أي سؤال تاني عن زرعتك ابعتهولي.",
        "en": "You're welcome. Send me any other question about your crops whenever you like.",
        "de": "Gern geschehen. Schicken Sie mir jederzeit weitere Fragen zu Ihren Kulturen.",
    },
    "menu": {
        "ar": (
            "تحت أمرك. تقدر تسألني سؤالك الزراعي مباشرة باللي انت عايزه، أو تختار من دول:\n"
            "• اكتب اسم المحصول والمشكلة، وأنا أرد عليك باللي عندنا.\n"
            "• اكتب «تسجيل» لو عايز تسجل في الجمعية.\n"
            "• اكتب «الأسئلة الشائعة» لو عايز أهم أسئلة الزراعة العضوية."
        ),
        "en": (
            "Happy to help. Ask your farming question directly, or:\n"
            "• Write the crop and the problem, and I will answer with what we have.\n"
            "• Type “register” to register with the association.\n"
            "• Ask “what is the association?” to learn about EBDA."
        ),
        "de": (
            "Gern. Stellen Sie Ihre Frage zur Landwirtschaft direkt, oder:\n"
            "• Schreiben Sie Kultur und Problem, dann suche ich in den Unterlagen des Verbands und antworte mit Quelle.\n"
            "• Schreiben Sie „Anmeldung“, um sich beim Verband anzumelden.\n"
            "• Fragen Sie „Was ist der Verband?“, um mehr über EBDA zu erfahren."
        ),
    },
    # Registration flow
    "reg_full_name": {
        "ar": (
            "أهلاً بيك 🌿 يسعدنا تنضم للجمعية. هسألك كام سؤال سريع، "
            "ولو حبيت توقف في أي وقت اكتب «إلغاء».\n\nالأول: اسمك إيه؟ اكتبه بالكامل."
        ),
        "en": "Association registration. Please write your full name.",
        "de": "Anmeldung beim Verband. Bitte schreiben Sie Ihren vollständigen Namen.",
    },
    "reg_phone": {
        "ar": "تشرفنا 🙏 إيه رقم الموبايل بتاعك؟ عشان الجمعية تتواصل معاك (11 رقم، يبدأ بـ 01).",
        "en": "Write the mobile number we can reach you on (11 digits starting with 01).",
        "de": "Schreiben Sie Ihre Handynummer (11 Ziffern, beginnend mit 01).",
    },
    "reg_governorate": {
        "ar": "تمام. إنت من أنهي محافظة؟ اكتب اسم المحافظة.",
        "en": "Write your governorate.",
        "de": "Schreiben Sie Ihr Gouvernement (Provinz).",
    },
    "reg_land_area_feddan": {
        "ar": "أرضك مساحتها كام فدان تقريباً؟ اكتب رقم، زي 5 أو 2.5.",
        "en": "Land area in feddan (a number, e.g. 5 or 2.5).",
        "de": "Fläche in Feddan (eine Zahl, z. B. 5 oder 2,5).",
    },
    "reg_current_crops": {
        "ar": "آخر سؤال: بتزرع إيه دلوقتي؟",
        "en": "Write the crops you are growing now.",
        "de": "Schreiben Sie, welche Kulturen Sie derzeit anbauen.",
    },
    "reg_summary": {
        "ar": (
            "بيانات التسجيل:\n• الاسم: {full_name}\n• الموبايل: {phone}\n• المحافظة: {governorate}\n"
            "• المساحة: {land_area_feddan} فدان\n• المحاصيل: {current_crops}\n\n"
            "اكتب «تأكيد» للحفظ، أو «إلغاء» للخروج."
        ),
        "en": (
            "Your registration:\n• Name: {full_name}\n• Mobile: {phone}\n• Governorate: {governorate}\n"
            "• Area: {land_area_feddan} feddan\n• Crops: {current_crops}\n\n"
            "Type “confirm” to save, or “cancel” to stop."
        ),
        "de": (
            "Ihre Anmeldung:\n• Name: {full_name}\n• Handy: {phone}\n• Gouvernement: {governorate}\n"
            "• Fläche: {land_area_feddan} Feddan\n• Kulturen: {current_crops}\n\n"
            "Schreiben Sie „bestätigen“ zum Speichern oder „abbrechen“ zum Beenden."
        ),
    },
    "reg_cancelled": {
        "ar": "تمام، لغيت التسجيل. تحب تسأل عن أي حاجة تانية؟",
        "en": "OK, registration cancelled. Anything else I can help with?",
        "de": "In Ordnung, die Anmeldung wurde abgebrochen. Kann ich sonst helfen?",
    },
    "reg_saved": {
        "ar": "تم حفظ التسجيل برقم {registration_id}.\nالجمعية هتتواصل معاك على الرقم اللي كتبته.",
        "en": "Registration saved as {registration_id}.\nThe association will contact you on the number you gave.",
        "de": "Anmeldung gespeichert unter {registration_id}.\nDer Verband meldet sich unter der angegebenen Nummer.",
    },
    "reg_bad_phone": {
        "ar": "الرقم مش واضح 🙏 اكتبه تاني: 11 رقم، يبدأ بـ 01، زي 01012345678.",
        "en": "That number is not valid. Write 11 digits starting with 01.",
        "de": "Die Nummer ist ungültig. Bitte 11 Ziffern, beginnend mit 01.",
    },
    "reg_bad_area": {
        "ar": "اكتب المساحة رقم بالفدان، مثلاً 5 أو 2.5.",
        "en": "Write the area as a number of feddan, e.g. 5 or 2.5.",
        "de": "Bitte die Fläche als Zahl in Feddan, z. B. 5 oder 2,5.",
    },
    "reg_implausible_area": {
        "ar": "المساحة مش منطقية. اكتبها بالفدان بالرقم.",
        "en": "That area does not look right. Write it as a number of feddan.",
        "de": "Diese Fläche scheint nicht zu stimmen. Bitte als Zahl in Feddan.",
    },
    # Said only when a durable write failed: never "saved" for a record that may be gone
    # with the next restart.
    "reg_not_saved": {
        "ar": "مقدرتش أحفظ التسجيل دلوقتي. جرّب تاني بعد شوية، ولو المشكلة كملت كلم المهندس المختص.",
        "en": "I could not save your registration just now. Try again in a moment; if it keeps failing, contact the association engineer.",
        "de": "Ich konnte Ihre Anmeldung gerade nicht speichern. Versuchen Sie es gleich noch einmal; wenn es weiter scheitert, wenden Sie sich an den Ingenieur des Verbands.",
    },
    "reg_bad_name": {
        "ar": "اكتب اسمك بالكامل لو سمحت.",
        "en": "Please write your full name.",
        "de": "Bitte schreiben Sie Ihren vollständigen Namen.",
    },
}


def t(key: str, language: str = "ar", **values: object) -> str:
    """The message in the requested language, falling back to Arabic."""
    variants = MESSAGES[key]
    text = variants.get(language) or variants["ar"]
    return text.format(**values) if values else text


def detect_script_language(text: str) -> str | None:
    """Like detect_language, but None when the message has no letters at all (a phone
    number, an area), so a session keeps its language instead of falling back to Arabic.
    Single German words a farmer may send on their own ("Anmeldung") count as German."""
    if not text:
        return None
    if _ARABIC_LETTERS.search(text):
        return "ar"
    if not _LATIN_LETTERS.search(text):
        return None
    lowered = f" {text.lower()} "
    if any(marker in lowered for marker in _GERMAN_MARKERS):
        return "de"
    return detect_language(text)


# ---------------------------------------------------------------------------
# Choice buttons (WhatsApp / Messenger quick replies)
#
# A button's id stays the Arabic label the flow engine understands; only the title the
# farmer sees is translated. flow_labels_i18n.json holds those titles. It was generated
# once with Gemini from every label the flow engine can show and is meant to be reviewed
# and edited by hand: a label missing from it is shown in Arabic.
# ---------------------------------------------------------------------------

_LABELS_FILE = _Path(__file__).with_name("flow_labels_i18n.json")
try:
    FLOW_LABELS: dict[str, dict[str, str]] = _json.loads(_LABELS_FILE.read_text(encoding="utf-8"))
except (OSError, ValueError):
    FLOW_LABELS = {}

MESSAGES.update(
    {
        "list_button": {"ar": "اختر من القائمة", "en": "Choose an option", "de": "Option wählen"},
        "list_section": {"ar": "خدمات الجمعية (EBDA)", "en": "EBDA services", "de": "EBDA-Dienste"},
        "buttons_more": {
            "ar": "اختر من الأزرار بالأسفل للمتابعة.",
            "en": "Choose a button below to continue.",
            "de": "Wählen Sie unten eine Schaltfläche, um fortzufahren.",
        },
        "list_more": {
            "ar": "للمزيد من التفاصيل اختر من القائمة بالأسفل.",
            "en": "For more details, choose from the list below.",
            "de": "Weitere Details finden Sie in der Liste unten.",
        },
    }
)


def _menu_pairs() -> list[tuple[str, str]]:
    """The flow engine's own English/German main menu, paired with the Arabic one."""
    from .flow_engine import (
        MAIN_MENU_SUGGESTIONS_AR,
        MAIN_MENU_SUGGESTIONS_DE,
        MAIN_MENU_SUGGESTIONS_EN,
    )

    pairs = list(zip(MAIN_MENU_SUGGESTIONS_EN, MAIN_MENU_SUGGESTIONS_AR))
    pairs += list(zip(MAIN_MENU_SUGGESTIONS_DE, MAIN_MENU_SUGGESTIONS_AR))
    return pairs


_REVERSE: dict[str, str] | None = None


def _reverse_labels() -> dict[str, str]:
    global _REVERSE
    if _REVERSE is None:
        reverse: dict[str, str] = {}
        for arabic, variants in FLOW_LABELS.items():
            for language in ("en", "de"):
                title = (variants.get(language) or "").strip().lower()
                if title:
                    reverse.setdefault(title, arabic)
        for foreign, arabic in _menu_pairs():
            reverse.setdefault(foreign.strip().lower(), arabic)
        _REVERSE = reverse
    return _REVERSE


def label_title(label: str, language: str = "ar") -> str:
    """What the farmer sees on a button whose id is `label`."""
    if language == "ar":
        return label
    if language in ("en", "de") and label.strip() in FLOW_LABELS:
        return FLOW_LABELS[label.strip()].get(language) or label
    if _ARABIC_LETTERS.search(label or ""):
        # The flow engine's English/German main menu has no Arabic id of its own.
        for foreign, arabic in _menu_pairs():
            if arabic == label and detect_script_language(foreign) == language:
                return foreign
    return label


def canonical_label(text: str) -> str:
    """A typed or tapped English/German button title, mapped back to the Arabic label."""
    return _reverse_labels().get((text or "").strip().lower(), text)
