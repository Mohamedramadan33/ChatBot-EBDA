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
    "\n\n[طلب فحص وتشخيص صورة مرفقة 📷]:\n"
    "افحص الصورة كخبير زراعة عضوية وأمراض نبات، وأجب مباشرة بدون تحية:\n"
    "1) اسم النبات أو الآفة أو المحتوى المصور.\n"
    "2) التشخيص والأعراض المرئية بدقة.\n"
    "3) الحل والعلاج العضوي 100% فقط (مثل زيت النيم 5 سم/لتر + صابون بوتاسي، باسيلس Bt، "
    "ترايكوديرما، كبريت ميكروني، شاي كمبوست) مع منع الكيماويات نهائياً."
)

VISION_FALLBACK_ANSWER = (
    "تم استلام الصورة بنجاح 📷\n\n"
    "توصيات الوقاية والعلاج العضوي 100% المعتمدة من الجمعية (EBDA):\n"
    "• رش زيت نيم نقي (5 سم/لتر ماء) + صابون بوتاسي زراعي لمكافحة الحشرات الثاقبة الماصة.\n"
    "• رش كبريت ميكروني (250 جم/100 لتر) للوقاية من البياض الدقيقي وفطريات الأوراق.\n"
    "• حقن شاي كمبوست هوائي مع فطر ترايكوديرما حول الجذور لتقوية المناعة.\n"
    "• لو الإضاءة ضعيفة، صوّر الورقة عن قرب في ضوء الشمس وارفعها مرة أخرى."
)


def vision_prompt_suffix() -> str:
    """The instruction appended to a turn's prompt when an image is attached."""
    return VISION_DIAGNOSIS_SECTION


def vision_fallback_answer() -> str:
    """What to answer when an image arrived but the model produced nothing."""
    return VISION_FALLBACK_ANSWER
