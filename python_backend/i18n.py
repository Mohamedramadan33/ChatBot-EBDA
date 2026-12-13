"""Fixed bot messages in Arabic, English and German.

The association's files stay in Arabic and retrieval runs in Arabic: a foreign-language
question is translated before retrieval and the model answers in the farmer's language.
Everything the bot says in its own voice (notices, headers, registration steps, menus)
is written here once per language instead of being machine-translated at runtime.
"""
from __future__ import annotations

import re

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
        "ar": "مفيش في ملفات الجمعية سجل يغطي السؤال ده، فالإجابة اللي تحت إجابة عامة ومش من ملفات الجمعية.",
        "en": "The association's files have no record covering this question, so the answer below is general advice, not the association's guidance.",
        "de": "Die Unterlagen des Verbands enthalten keinen Eintrag zu dieser Frage. Die folgende Antwort ist ein allgemeiner Hinweis, keine Empfehlung des Verbands.",
    },
    "general_advice_label": {
        "ar": "إجابة عامة (مش من ملفات الجمعية)",
        "en": "General advice (not from the association's files)",
        "de": "Allgemeiner Hinweis (nicht aus den Unterlagen des Verbands)",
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
        "ar": "العفو، تحت أمرك في أي وقت 🌿 لو عندك أي سؤال تاني عن زرعتك ابعتهولي.",
        "en": "You're welcome 🌿 Send me any other question about your crops whenever you like.",
        "de": "Gern geschehen 🌿 Schicken Sie mir jederzeit weitere Fragen zu Ihren Kulturen.",
    },
    "menu": {
        "ar": (
            "تحت أمرك. تقدر تسألني سؤالك الزراعي مباشرة باللي انت عايزه، أو تختار من دول:\n"
            "• اكتب اسم المحصول والمشكلة، وأنا أدور في ملفات الجمعية وأرد عليك بالمصدر.\n"
            "• اكتب «تسجيل» لو عايز تسجل في الجمعية.\n"
            "• اكتب «الأسئلة الشائعة» لو عايز أهم أسئلة الزراعة العضوية."
        ),
        "en": (
            "Happy to help. Ask your farming question directly, or:\n"
            "• Write the crop and the problem, and I will search the association's files and answer with the source.\n"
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
        "ar": "تسجيل الجمعية. اكتب اسمك الثلاثي.",
        "en": "Association registration. Please write your full name.",
        "de": "Anmeldung beim Verband. Bitte schreiben Sie Ihren vollständigen Namen.",
    },
    "reg_phone": {
        "ar": "اكتب رقم الموبايل اللي بنتواصل بيه (11 رقم يبدأ بـ 01).",
        "en": "Write the mobile number we can reach you on (11 digits starting with 01).",
        "de": "Schreiben Sie Ihre Handynummer (11 Ziffern, beginnend mit 01).",
    },
    "reg_governorate": {
        "ar": "اكتب المحافظة.",
        "en": "Write your governorate.",
        "de": "Schreiben Sie Ihr Gouvernement (Provinz).",
    },
    "reg_land_area_feddan": {
        "ar": "مساحة الأرض بالفدان (اكتب رقم، مثلاً 5 أو 2.5).",
        "en": "Land area in feddan (a number, e.g. 5 or 2.5).",
        "de": "Fläche in Feddan (eine Zahl, z. B. 5 oder 2,5).",
    },
    "reg_current_crops": {
        "ar": "اكتب المحاصيل اللي بتزرعها دلوقتي.",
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
        "ar": "الرقم مش واضح. اكتبه 11 رقم يبدأ بـ 01.",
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
    "reg_bad_name": {
        "ar": "اكتب الاسم بالكامل.",
        "en": "Please write your full name.",
        "de": "Bitte schreiben Sie Ihren vollständigen Namen.",
    },
}


def t(key: str, language: str = "ar", **values: object) -> str:
    """The message in the requested language, falling back to Arabic."""
    variants = MESSAGES[key]
    text = variants.get(language) or variants["ar"]
    return text.format(**values) if values else text


def detect_language(text: str) -> str | None:
    """"ar", "en" or "de" from the script and a few German markers; None when the
    message has no letters (a phone number, an area), so the session keeps its language."""
    if not text:
        return None
    if _ARABIC_LETTERS.search(text):
        return "ar"
    if not _LATIN_LETTERS.search(text):
        return None
    lowered = f" {text.lower()} "
    return "de" if any(marker in lowered for marker in _GERMAN_MARKERS) else "en"


# ---------------------------------------------------------------------------
# Choice buttons (WhatsApp / Messenger quick replies)
#
# A button's id stays the Arabic label the flow engine understands; only the title the
# farmer sees is translated. flow_labels_i18n.json holds those titles. It was generated
# once with Gemini from every label the flow engine can show and is meant to be reviewed
# and edited by hand: a label missing from it is shown in Arabic.
# ---------------------------------------------------------------------------
import json as _json
from pathlib import Path as _Path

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
            if arabic == label and detect_language(foreign) == language:
                return foreign
    return label


def canonical_label(text: str) -> str:
    """A typed or tapped English/German button title, mapped back to the Arabic label."""
    return _reverse_labels().get((text or "").strip().lower(), text)
