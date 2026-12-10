"""Follow-up questions built from what retrieval actually returned.

A suggestion is only offered when the association's own files hold a chunk for the same
crop on the axis the suggestion asks about, and when the question would pass the same
evidence gate a farmer's own question has to pass. So the three questions under an answer
are answerable from the same records the answer came from, never from general knowledge:
a suggested question the files cannot answer is worse than no suggestion at all.

The corpus is Arabic, so the check runs on the Arabic probe for the axis. The question the
farmer sees is written in the language of the answer.
"""
from __future__ import annotations

import re
from typing import Any

from .evidence_gate import check as check_evidence_gate
from .i18n import DEFAULT_LANGUAGE, SUPPORTED

MAX_SUGGESTIONS = 3

HEADER = {
    "ar": "أسئلة تانية من نفس الملفات:",
    "en": "Related questions from the same files:",
    "de": "Weitere Fragen aus denselben Dateien:",
}

# The seven axes the files are organised by, each with the question a farmer would ask
# about it, in the three languages we answer in, and the Arabic probe used for the check.
AXES: tuple[str, ...] = (
    "environment",
    "seeds",
    "irrigation",
    "fertilization",
    "pest_control",
    "harvest",
    "post_harvest",
)

TEMPLATES: dict[str, dict[str, str]] = {
    "environment": {
        "ar": "التربة والضوء المناسبين لمحصول {crop} إيه؟",
        "en": "What soil and light does {crop} need?",
        "de": "Welchen Boden und welches Licht braucht {crop}?",
    },
    "seeds": {
        "ar": "إزاي أجهز البذور والشتلات لمحصول {crop}؟",
        "en": "How do I prepare the seed and seedlings for {crop}?",
        "de": "Wie bereite ich Saatgut und Setzlinge für {crop} vor?",
    },
    "irrigation": {
        "ar": "الري والاحتياجات المائية لمحصول {crop} قد إيه؟",
        "en": "How much water and irrigation does {crop} need?",
        "de": "Wie viel Wasser und Bewässerung braucht {crop}?",
    },
    "fertilization": {
        "ar": "التسميد العضوي لمحصول {crop} إمتى وكام؟",
        "en": "When and how much organic fertiliser does {crop} need?",
        "de": "Wann und wie viel organischer Dünger braucht {crop}?",
    },
    "pest_control": {
        "ar": "الآفات والأمراض اللي بتصيب {crop} وإزاي أعالجها عضوياً؟",
        "en": "Which pests and diseases affect {crop}, and how do I treat them organically?",
        "de": "Welche Schädlinge und Krankheiten hat {crop}, und wie bekämpfe ich sie organisch?",
    },
    "harvest": {
        "ar": "إمتى موعد حصاد {crop} وإزاي؟",
        "en": "When and how is {crop} harvested?",
        "de": "Wann und wie wird {crop} geerntet?",
    },
    "post_harvest": {
        "ar": "تخزين ونقل {crop} بعد الحصاد إزاي؟",
        "en": "How should {crop} be stored and transported after harvest?",
        "de": "Wie wird {crop} nach der Ernte gelagert und transportiert?",
    },
}

# The Arabic probe per axis, used only for the answerability check.
PROBES: dict[str, str] = {
    "environment": "التربة والضوء المناسبين لمحصول {crop}",
    "seeds": "تحضير البذور والشتلات ومواعيد الزراعة لمحصول {crop}",
    "irrigation": "الري والاحتياجات المائية لمحصول {crop}",
    "fertilization": "التسميد العضوي والكمبوست لمحصول {crop}",
    "pest_control": "الآفات والأمراض ومكافحتها عضوياً في {crop}",
    "harvest": "موعد الحصاد لمحصول {crop}",
    "post_harvest": "التخزين والنقل بعد الحصاد لمحصول {crop}",
}

# When the farmer never named a crop, the question is asked without one, so the Arabic
# reads properly ("التسميد العضوي إمتى وكام؟") instead of stacking two nouns.
TEMPLATES_NO_CROP: dict[str, dict[str, str]] = {
    "environment": {
        "ar": "إيه التربة والضوء المناسبين للمحصول؟",
        "en": "What soil and light does this crop need?",
        "de": "Welchen Boden und welches Licht braucht diese Kultur?",
    },
    "seeds": {
        "ar": "إزاي أجهز البذور والشتلات؟",
        "en": "How do I prepare the seed and seedlings?",
        "de": "Wie bereite ich Saatgut und Setzlinge vor?",
    },
    "irrigation": {
        "ar": "الري والاحتياجات المائية قد إيه؟",
        "en": "How much water and irrigation does it need?",
        "de": "Wie viel Wasser und Bewässerung braucht sie?",
    },
    "fertilization": {
        "ar": "التسميد العضوي إمتى وكام؟",
        "en": "When and how much organic fertiliser does it need?",
        "de": "Wann und wie viel organischer Dünger wird gebraucht?",
    },
    "pest_control": {
        "ar": "إيه الآفات والأمراض وإزاي أعالجها عضوياً؟",
        "en": "Which pests and diseases are there, and how are they treated organically?",
        "de": "Welche Schädlinge und Krankheiten gibt es, und wie werden sie organisch bekämpft?",
    },
    "harvest": {
        "ar": "إمتى موعد الحصاد وإزاي؟",
        "en": "When and how is the harvest?",
        "de": "Wann und wie wird geerntet?",
    },
    "post_harvest": {
        "ar": "التخزين والنقل بعد الحصاد إزاي؟",
        "en": "How should it be stored and transported after harvest?",
        "de": "Wie wird es nach der Ernte gelagert und transportiert?",
    },
}

PROBES_NO_CROP: dict[str, str] = {
    "environment": "التربة والضوء المناسبين للمحصول",
    "seeds": "تحضير البذور والشتلات ومواعيد الزراعة",
    "irrigation": "الري والاحتياجات المائية",
    "fertilization": "التسميد العضوي والكمبوست",
    "pest_control": "الآفات والأمراض ومكافحتها عضوياً",
    "harvest": "موعد الحصاد",
    "post_harvest": "التخزين والنقل بعد الحصاد",
}

RATING_HINT = {
    "ar": "لو الإجابة عجبتك اكتب (مفيدة)، ولو مش عاجباك اكتب (مش مفيدة)، والتقييم بيتسجل على آخر إجابة.",
    "en": "If the answer helped, reply with (helpful); if it did not, reply with (not helpful). The rating is saved against the last answer.",
    "de": "Wenn die Antwort geholfen hat, antworte mit (hilfreich); wenn nicht, mit (nicht hilfreich). Die Bewertung wird zur letzten Antwort gespeichert.",
}

FEEDBACK_ACK = {
    "ar": "تم تسجيل تقييمك على آخر إجابة. شكراً، ده اللي بيورينا أي ملفات محتاجة تتضاف.",
    "en": "Your rating of the last answer was saved. Thank you, it shows us which files need adding.",
    "de": "Deine Bewertung der letzten Antwort wurde gespeichert. Danke, daran sehen wir, welche Dateien fehlen.",
}

FEEDBACK_NO_ANSWER = {
    "ar": "مفيش إجابة قبل كده عشان أقيّمها. اسأل سؤالك الأول وأنا أجاوبك من ملفات الجمعية.",
    "en": "There is no earlier answer to rate yet. Ask your question first and I will answer from the association's files.",
    "de": "Es gibt noch keine frühere Antwort zum Bewerten. Stell zuerst deine Frage, dann antworte ich aus den Dateien des Verbands.",
}

_HELPFUL = {
    "مفيدة", "مفيد", "تقييم مفيد", "helpful", "useful", "hilfreich",
}
_UNHELPFUL = {
    "مش مفيدة", "مش مفيد", "غير مفيدة", "غير مفيد", "not helpful", "unhelpful",
    "nicht hilfreich",
}
_THUMBS_UP = {"\U0001F44D", "\U0001F44D\uFE0F", "\u2764", "\u2764\uFE0F"}
_THUMBS_DOWN = {"\U0001F44E", "\U0001F44E\uFE0F"}


def _lang(language: str | None) -> str:
    return language if language in SUPPORTED else DEFAULT_LANGUAGE


def is_thumbs_signal(text: str | None) -> int | None:
    """+1 or -1 when the message is a rating of the previous answer, else None.

    The words are the documented way in (they survive any phone keyboard); the thumbs
    emoji are accepted too, because a farmer will send them whatever we write.
    """
    value = (text or "").strip().strip(".!؟?").strip()
    if not value:
        return None
    if value in _THUMBS_UP or value in _HELPFUL or value.lower() in _HELPFUL:
        return 1
    if value in _THUMBS_DOWN or value in _UNHELPFUL or value.lower() in _UNHELPFUL:
        return -1
    return None


def rating_hint(language: str | None = None) -> str:
    return RATING_HINT[_lang(language)]


def feedback_ack(rating: int, language: str | None = None) -> str:
    return FEEDBACK_ACK[_lang(language)]


def feedback_without_answer(language: str | None = None) -> str:
    return FEEDBACK_NO_ANSWER[_lang(language)]


_ARABIC_SCRIPT = re.compile(r"[\u0600-\u06FF]")


def _question(axis: str, crop: str, language: str) -> str:
    """The question the farmer reads, in the language of the answer.

    The files store crop names in Arabic. An English or German sentence with an Arabic noun
    dropped into the middle reads wrong, so those two languages ask about "this crop" and
    let the answer it follows carry which crop that is. The Arabic question names the crop.
    """
    lang = _lang(language)
    if crop and (lang == "ar" or not _ARABIC_SCRIPT.search(crop)):
        return TEMPLATES[axis][lang].format(crop=crop)
    return TEMPLATES_NO_CROP[axis][lang]


def _probe(axis: str, crop: str) -> str:
    if crop:
        return PROBES[axis].format(crop=crop)
    return PROBES_NO_CROP[axis]


def _corpus_has(rag: Any, crop: str, axis: str) -> bool:
    """Does any chunk carry this crop on this axis? Falls back to the lexical index."""
    chunks = getattr(rag, "chunks", None)
    if chunks:
        for chunk in chunks:
            if (chunk.get("crop") or "") != (crop or "") and crop:
                continue
            if (chunk.get("axis") or "") == axis and (chunk.get("text") or "").strip():
                return True
        return False
    lexical = getattr(rag, "lexical", None)
    if lexical is None:
        return False
    try:
        hits = lexical.search(_probe(axis, crop), top_k=8)
    except Exception:
        return False
    for hit in hits:
        chunk = getattr(hit, "chunk", None) or {}
        if (chunk.get("axis") or "") == axis and (chunk.get("text") or "").strip():
            if not crop or (chunk.get("crop") or "") == crop:
                return True
    return False


def _passes_gate(rag: Any, crop: str, axis: str) -> bool:
    """Would the pipeline answer this question, or decline it as out of domain?"""
    lexical = getattr(rag, "lexical", None)
    detect_crops = getattr(rag, "detect_crops", None)
    if lexical is None or not callable(detect_crops):
        return True
    probe = _probe(axis, crop)
    try:
        coverage = lexical.query_coverage(probe)
        crops = detect_crops(probe)
        return bool(check_evidence_gate(probe, coverage, crops=crops).answerable)
    except Exception:
        return True


def build_suggestions(
    hits: list[dict[str, Any]],
    language: str | None = None,
    rag: Any = None,
    limit: int = MAX_SUGGESTIONS,
) -> list[str]:
    """Two or three next questions, each answerable from the same files.

    Order: the crop that was answered first, then the axes the files cover that the answer
    did not already deal with, so the suggestions open a new direction instead of repeating
    the answer. An empty list means nothing could be verified, and nothing is offered.
    """
    if not hits:
        return []
    lang = _lang(language)

    crops: list[str] = []
    answered_axes: list[str] = []
    for hit in hits:
        crop = (hit.get("crop") or "").strip()
        if crop and crop not in crops:
            crops.append(crop)
        axis = (hit.get("axis") or "").strip()
        if axis in AXES and axis not in answered_axes:
            answered_axes.append(axis)

    if not crops:
        crops = [""]

    ordered_axes = [axis for axis in AXES if axis not in answered_axes] + list(answered_axes)
    questions: list[str] = []
    for crop in crops[:1]:
        for axis in ordered_axes:
            if len(questions) >= limit:
                return questions
            if rag is not None and not _corpus_has(rag, crop, axis):
                continue
            if rag is not None and not _passes_gate(rag, crop, axis):
                continue
            question = _question(axis, crop, lang)
            if question not in questions:
                questions.append(question)
    return questions


def render_suggestions_block(questions: list[str], language: str | None = None) -> str:
    """The numbered list appended to a WhatsApp or Messenger answer."""
    if not questions:
        return ""
    header = HEADER[_lang(language)]
    numbered = "\n".join(f"{index}. {question}" for index, question in enumerate(questions, start=1))
    return f"\n\n{header}\n{numbered}"


def pick_suggestion(questions: list[str], text: str | None) -> str | None:
    """A bare number in the range of the last answer's suggestions means that suggestion."""
    value = (text or "").strip()
    if not questions or not value.isdigit():
        return None
    index = int(value)
    if 1 <= index <= len(questions):
        return questions[index - 1]
    return None