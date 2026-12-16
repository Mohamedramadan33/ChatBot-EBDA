"""Gemini Vision diagnosis for a farmer's plant photo.

The instruction lives here, in the backend, because two entry points need it: the Gradio
UI (a farmer uploads or photographs a leaf) and the messaging webhooks (a farmer sends a
photo on WhatsApp or Messenger). Keeping one copy means the advice a photo produces does
not depend on which channel it arrived through.

`VISION_FALLBACK_ANSWER` is what the advisor says when the photo arrived but no model
answered (no GEMINI_API_KEY, a timeout, or an empty reply): it is the association's
standing organic protocol, clearly generic, so the farmer still gets something usable
instead of silence.
"""
from __future__ import annotations

VISION_QUERY_PLACEHOLDER = "فحص وتشخيص صورة نبات مرفقة"

VISION_DIAGNOSIS_SECTION = (
    "\n\n[طلب فحص صورة مرفقة]:\n"
    "افحص الصورة الأول وحدد نوعها:\n"
    "أ) نبات أو ورقة أو حشرة: افحصها كخبير زراعة عضوية وأمراض نبات، وأجب مباشرة بدون تحية:\n"
    "   1) اسم النبات أو الآفة.\n"
    "   2) التشخيص والأعراض المرئية بدقة.\n"
    "   3) الحل والعلاج العضوي 100% فقط (زيت النيم + صابون بوتاسي، باسيلس Bt، "
    "ترايكوديرما، كبريت ميكروني، شاي كمبوست) مع منع الكيماويات نهائياً.\n"
    "ب) ورقة أو شاشة فيها أسئلة مكتوبة: انقل كل سؤال زي ما هو، وبعدين جاوب كل سؤال لوحده من "
    "القسم اللي بيخص موضوعه في الملفات المسترجعة (سؤال الأصناف من قسم الأصناف، سؤال المواعيد "
    "من قسم المواعيد، سؤال التسميد من قسم التسميد). ممنوع تجاوب سؤال بجواب سؤال تاني، وممنوع "
    "تدمج إجابتين في واحدة."
)

VISION_FALLBACK_ANSWER = (
    "تم استلام الصورة.\n\n"
    "توصيات الوقاية والعلاج العضوي المعتمدة من الجمعية (EBDA):\n"
    "- رش زيت نيم نقي مع صابون بوتاسي زراعي لمكافحة الحشرات الثاقبة الماصة.\n"
    "- رش كبريت ميكروني للوقاية من البياض الدقيقي وفطريات الأوراق.\n"
    "- المعدلات بتاعة الرش من مهندس الجمعية.\n"
    "- حقن شاي كمبوست هوائي مع فطر ترايكوديرما حول الجذور لتقوية المناعة.\n"
    "- لو الإضاءة ضعيفة، صوّر الورقة عن قرب في ضوء الشمس وارفعها مرة أخرى."
)

# Said after every answer that came from a photo. One photo is not a diagnosis, and the
# association must not be shown a bot that claims otherwise.
VISION_CAVEAT = {
    "ar": (
        "ملاحظة: التشخيص من صورة واحدة تقديري، لأن الأعراض المتشابهة بتيجي من أسباب مختلفة "
        "(نقص عناصر أو ملوحة أو إصابة حشرية). أكد الحالة على الأرض أو ارفع صورة تانية "
        "للورقة من قريب في ضوء الشمس قبل أي رش."
    ),
    "en": (
        "Note: a diagnosis from one photo is an estimate, because similar symptoms come from "
        "different causes (nutrient shortage, salinity, insects). Confirm it in the field, or "
        "send a second close-up in daylight, before spraying anything."
    ),
    "de": (
        "Hinweis: Eine Diagnose aus einem Foto ist eine Schätzung, weil ähnliche Symptome "
        "verschiedene Ursachen haben (Nährstoffmangel, Salzgehalt, Insekten). Vor dem Spritzen "
        "den Befund im Feld bestätigen oder ein zweites Nahfoto bei Tageslicht senden."
    ),
}


def vision_prompt_suffix() -> str:
    """The instruction appended to a turn's prompt when an image is attached."""
    return VISION_DIAGNOSIS_SECTION


def vision_fallback_answer() -> str:
    """What to answer when an image arrived but the model produced nothing."""
    return VISION_FALLBACK_ANSWER


def vision_caveat(language: str = "ar") -> str:
    """The line that keeps a photo answer honest, in the language of the answer."""
    return VISION_CAVEAT.get(language, VISION_CAVEAT["ar"])
