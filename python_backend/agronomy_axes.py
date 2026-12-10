"""Canonical agronomic axes used for chunking and retrieval.

The association's files organise every record around an axis: seven agronomic axes for
a crop record, plus the two association-level axes (services, education) its non-crop
files use. Domains (see `domains.py`) group the axes into the four subject areas. Chunking one
crop as a single long record (the previous behaviour) makes every axis collide in
one embedding, so a question about irrigation retrieves the whole crop record and
the model has to guess which part answers it. Splitting per axis keeps each
retrieval unit about one subject and lets every answer name the axis it came from.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Axis:
    id: str
    label: str
    # Substrings that identify the axis in a source document heading or CSV column.
    match_keys: tuple[str, ...] = ()


# Order matters: the first axis whose match key is contained in the heading/column wins.
# Longer, more specific keys are listed before the shorter ones they overlap with.
AXES: tuple[Axis, ...] = (
    Axis(
        "services",
        "خدمات الجمعية",
        (
            "شروط العضوية", "العضوية والاشتراك", "رسوم الاشتراك", "تجديد العضوية",
            "خدمة الأعضاء", "خدمات الجمعية", "الخدمات", "خدمات", "الاشتراك",
            "الرسوم", "الدعم الفني",
            "membership", "fees", "fee", "services", "subscription", "member support",
            "support", "mitgliedschaft", "mitglieder", "beitrag", "beiträge", "leistungen",
        ),
    ),
    Axis(
        "education",
        "الإرشاد والتعليم",
        (
            "خطوات التعامل", "طريقة التطبيق", "طريقة تطبيق", "طريقة الاستخدام",
            "تطبيق العلاج", "متابعة الحقل", "تشخيص", "الإرشاد", "إرشادات", "كشف مبكر",
            "تسجيل النتائج", "دفتر الحقل",
            "guidance", "how-to", "how to apply", "steps", "scouting", "monitoring",
            "record keeping", "diagnosis", "diagnose", "application", "anleitung",
            "beratung", "schritte", "überwachung", "dokumentation", "anwendung",
            "behandlung",
        ),
    ),
    Axis(
        "post_harvest",
        "بعد الحصاد",
        ("بعد الحصاد", "ما بعد الحصاد", "معاملات بعد", "التخزين", "النقل", "التسويق"),
    ),
    Axis(
        "harvest",
        "الحصاد",
        ("طرق ومواعيد الحصاد", "مواعيد الحصاد", "الحصاد"),
    ),
    Axis(
        "pest_control",
        "المكافحة",
        ("الوقاية والمكافحة", "المكافحة", "الافات والامراض", "الآفات والأمراض", "الحشائش"),
    ),
    Axis(
        "fertilization",
        "التسميد",
        ("التسميد", "الكمبوست", "أماكن شراء", "اماكن شراء"),
    ),
    Axis(
        "irrigation",
        "الري",
        ("الري", "الاحتياجات المائية", "الملوحة"),
    ),
    Axis(
        "seeds",
        "البذور",
        ("البذور وتقاوي", "البذور والشتلات", "البذور", "الشتلات", "الممارسات الزراعية", "تحضير الارض", "تحضير الأرض"),
    ),
    Axis(
        "environment",
        "البيئة",
        ("الاحتياجات البيئية", "نوع التربة", "الإضاءة", "الحرارة", "الرطوبة"),
    ),
    Axis(
        "overview",
        "نظرة عامة",
        ("القيمة الاقتصادية", "اهمية المحصول", "معلومات إضافية", "معلومات اضافية", "نوع المحصول", "نبذة"),
    ),
)

AXIS_BY_ID: dict[str, Axis] = {axis.id: axis for axis in AXES}

# The seven axes the ToR asks for, in ToR order, excluding the overview bucket.
CANONICAL_AXIS_IDS: tuple[str, ...] = (
    "environment",
    "seeds",
    "irrigation",
    "fertilization",
    "pest_control",
    "harvest",
    "post_harvest",
)

GENERAL_AXIS = Axis("general", "عام")
FAQ_AXIS = Axis("faq", "الأسئلة الشائعة")


def axis_for_heading(heading: str) -> Axis | None:
    """Return the axis a document heading or CSV column belongs to, if any.

    The longest matching key wins. Several columns mention a neighbouring axis in
    brackets (the seeds column says "طرق ومواعيد النقل", the harvest column says
    "طرق الحصاد"), so a first-match-wins scan mislabels them; the most specific key
    is the one that names the column's own subject.
    """
    text = (heading or "").strip()
    if not text:
        return None
    # Latin keys arrive in lower case from the association's English and German files.
    folded = text.lower()
    best_axis: Axis | None = None
    best_length = 0
    for axis in AXES:
        for key in axis.match_keys:
            if key and key in folded and len(key) > best_length:
                best_axis = axis
                best_length = len(key)
    return best_axis


def axis_label(axis_id: str) -> str:
    if axis_id in AXIS_BY_ID:
        return AXIS_BY_ID[axis_id].label
    if axis_id == GENERAL_AXIS.id:
        return GENERAL_AXIS.label
    if axis_id == FAQ_AXIS.id:
        return FAQ_AXIS.label
    return axis_id
