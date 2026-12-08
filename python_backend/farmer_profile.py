"""Egyptian governorates and phone numbers: what the registration flow validates.

The association works across 27 governorates, and a registration is only useful if the
phone number on it can be called.
"""
from __future__ import annotations

import csv
import logging
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger("agripulse")
from .arabic_match import (
    levenshtein_distance,
    norm_eq,
    norm_has,
    norm_in,
    normalize_arabic_digits,
    normalize_arabic_for_match,
    strip_al_prefix,
)

def validate_egyptian_phone(raw_input: str) -> dict[str, Any]:
    ascii_txt = normalize_arabic_digits(raw_input).strip()
    if any(ch.isalpha() for ch in ascii_txt):
        return {
            "valid": False,
            "error": "عذراً، يحتوي رقم التليفون على حروف. يرجى كتابة رقم الموبايل بالأرقام فقط مكوناً من **11 رقماً** (مثال: `01012345678`):",
        }
    cleaned = re.sub(r"[\s\-().]", "", ascii_txt)
    if cleaned.startswith("+20"):
        cleaned = "0" + cleaned[3:]
    elif cleaned.startswith("0020"):
        cleaned = "0" + cleaned[4:]
    elif len(cleaned) == 12 and cleaned.startswith("201"):
        cleaned = "0" + cleaned[2:]

    if not cleaned.isdigit():
        return {
            "valid": False,
            "error": "عذراً، الصيغة المدخلة غير صحيحة. يرجى كتابة رقم الموبايل مكوناً من **11 رقماً** (مثال: `01012345678`):",
        }
    if len(cleaned) != 11:
        return {
            "valid": False,
            "error": f"عذراً، عدد أرقام التليفون غير صحيح (أدخلت **{len(cleaned)}** أرقام). يجب أن يتكون رقم الموبايل المصري من **11 رقماً** بالضبط (مثال: `01012345678`):",
        }
    if not re.match(r"^01[0125]\d{8}$", cleaned):
        return {
            "valid": False,
            "error": "عذراً، يجب أن يبدأ رقم الموبايل المصري بـ **010** أو **011** أو **012** أو **015** ويليه 8 أرقام (مثال: `01012345678`):",
        }
    if re.match(r"^01[0125](\d)\1{7}$", cleaned):
        return {
            "valid": False,
            "error": "عذراً، يبدو أن الرقم المدخل غير حقيقي. يرجى كتابة رقم الموبايل الفعلي لسهولة تواصل فريق الجمعية معك (مثال: `01012345678`):",
        }
    return {"valid": True, "formatted": cleaned, "e164": f"+2{cleaned}"}


GOVERNORATE_REGIONS = [
    {"id": "delta", "label": "محافظات الدلتا والوجه البحري"},
    {"id": "cairo_alex", "label": "القاهرة الكبرى والإسكندرية"},
    {"id": "north_upper", "label": "محافظات شمال ووسط الصعيد"},
    {"id": "south_upper", "label": "محافظات جنوب الصعيد"},
    {"id": "canal_frontier", "label": "مدن القناة وسيناء والحدودية"},
]

EGYPT_GOVERNORATES: list[dict[str, Any]] = [
    {"id": "beheira", "name": "البحيرة", "region_id": "delta", "aliases": ["بحيره", "دمنهور", "النوباريه", "النوبارية", "وادي النطرون", "ابو المطامير", "كفر الدوار", "حوش عيسي", "الدلنجات", "كوم حماده", "ايتاي البارود", "رشيد", "ادكو", "مركز بدر", "التحرير"]},
    {"id": "dakahlia", "name": "الدقهلية", "region_id": "delta", "aliases": ["دقهليه", "المنصوره", "ميت غمر", "السنبلاوين", "بلقاس", "دكرنس", "طلخا", "شربين", "اجا", "المنزله", "جمصه"]},
    {"id": "sharqia", "name": "الشرقية", "region_id": "delta", "aliases": ["شرقيه", "الزقازيق", "بلبيس", "فاقوس", "منيا القمح", "ابو حماد", "الحسينيه", "الصالحيه", "العاشر من رمضان", "ههيا", "كفر صقر"]},
    {"id": "gharbia", "name": "الغربية", "region_id": "delta", "aliases": ["غربيه", "طنطا", "المحله", "المحله الكبري", "زفتي", "كفر الزيات", "السنطه", "بسيون", "قطور", "سمنود"]},
    {"id": "monufia", "name": "المنوفية", "region_id": "delta", "aliases": ["منوفيه", "شبين الكوم", "السادات", "مدينه السادات", "منوف", "اشمون", "قويسنا", "الباجور", "تلا", "بركه السبع", "الشهداء"]},
    {"id": "kafr_el_sheikh", "name": "كفر الشيخ", "region_id": "delta", "aliases": ["كفرالشيخ", "كفر شيخ", "دسوق", "بلطيم", "الحامول", "بيلا", "سيدي سالم", "فوه", "مطوبس", "قلين"]},
    {"id": "damietta", "name": "دمياط", "region_id": "delta", "aliases": ["دمياط الجديده", "فارسكور", "كفر سعد", "الزرقا", "كفر البطيخ"]},
    {"id": "cairo", "name": "القاهرة", "region_id": "cairo_alex", "aliases": ["قاهره", "حلوان", "مدينه نصر", "المعادي", "التجمع", "الشروق", "cairo"]},
    {"id": "giza", "name": "الجيزة", "region_id": "cairo_alex", "aliases": ["جيزه", "الواحات البحريه", "البدرشين", "الصف", "العياط", "اطفيح", "ابو النمرس", "كرداسه", "اكتوبر", "6 اكتوبر", "الشيخ زايد", "ابو غالب", "giza"]},
    {"id": "qalyubia", "name": "القليوبية", "region_id": "cairo_alex", "aliases": ["قليوبيه", "قلوبيه", "بنها", "طوخ", "قليوب", "القناطر الخيريه", "شبين القناطر", "كفر شكر", "الخانكه", "شبرا الخيمه", "العبور"]},
    {"id": "alexandria", "name": "الإسكندرية", "region_id": "cairo_alex", "aliases": ["اسكندريه", "اسكندريا", "برج العرب", "العامريه", "النهضه", "مريوط", "alex", "alexandria"]},
    {"id": "faiyum", "name": "الفيوم", "region_id": "north_upper", "aliases": ["فيوم", "اطسا", "طاميه", "سنورس", "ابشواي", "يوسف الصديق"]},
    {"id": "beni_suef", "name": "بني سويف", "region_id": "north_upper", "aliases": ["بنيسويف", "بنسويف", "الواسطي", "ناصر", "اهناسيا", "ببا", "سمسطا", "الفشن"]},
    {"id": "minya", "name": "المنيا", "region_id": "north_upper", "aliases": ["منيا", "المنيه", "المينا", "ملوي", "سمالوط", "مغاغه", "بني مزار", "مطاي", "ابو قرقاص", "ديرمواس", "العدوه", "غرب المنيا"]},
    {"id": "asyut", "name": "أسيوط", "region_id": "north_upper", "aliases": ["اسيوط", "اسوط", "ديروط", "القوصيه", "منفلوط", "ابوتيج", "ابو تيج", "الفتح", "ابنوب", "البداري", "ساحل سليم", "صدفا"]},
    {"id": "sohag", "name": "سوهاج", "region_id": "south_upper", "aliases": ["سهاج", "سوهاق", "طما", "طهطا", "المراغه", "اخميم", "جرجا", "البلينا", "المنشاه", "دار السلام", "جهينه", "ساقلته"]},
    {"id": "qena", "name": "قنا", "region_id": "south_upper", "aliases": ["قنه", "نجع حمادي", "دشنا", "قوص", "نقاده", "ابو تشت", "فرشوط", "قفط", "الوقف"]},
    {"id": "luxor", "name": "الأقصر", "region_id": "south_upper", "aliases": ["اقصر", "لقصر", "اسنا", "ارمنت", "القرنه", "البياضيه", "الطود", "الزينيه", "luxor"]},
    {"id": "aswan", "name": "أسوان", "region_id": "south_upper", "aliases": ["اسوان", "اصوان", "كوم امبو", "ادفو", "دراو", "نصر النوبه", "توشكي", "وادي النقره", "aswan"]},
    {"id": "ismailia", "name": "الإسماعيلية", "region_id": "canal_frontier", "aliases": ["اسماعيليه", "اسمعليه", "القنطره", "القنطره شرق", "القنطره غرب", "فايد", "التل الكبير", "القصاصين", "ابو صوير"]},
    {"id": "suez", "name": "السويس", "region_id": "canal_frontier", "aliases": ["سويس", "الجناين", "حي الجناين"]},
    {"id": "port_said", "name": "بورسعيد", "region_id": "canal_frontier", "aliases": ["بور سعيد", "بورفؤاد", "سهل الطينه"]},
    {"id": "matrouh", "name": "مطروح", "region_id": "canal_frontier", "aliases": ["مرسي مطروح", "الحمام", "العلمين", "الضبعه", "سيدي براني", "السلوم", "سيوه", "واحه سيوه", "مغره"]},
    {"id": "new_valley", "name": "الوادي الجديد", "region_id": "canal_frontier", "aliases": ["وادي جديد", "الوادي", "الخارجه", "الداخله", "الفرافره", "باريس", "بلاط", "شرق العوينات", "العوينات"]},
    {"id": "red_sea", "name": "البحر الأحمر", "region_id": "canal_frontier", "aliases": ["بحر احمر", "الغردقه", "سفاجا", "القصير", "مرسي علم", "راس غارب", "الشلاتين"]},
    {"id": "north_sinai", "name": "شمال سيناء", "region_id": "canal_frontier", "aliases": ["شمال سينا", "العريش", "بئر العبد", "بير العبد", "الشيخ زويد", "رفح", "الحسنه", "نخل"]},
    {"id": "south_sinai", "name": "جنوب سيناء", "region_id": "canal_frontier", "aliases": ["جنوب سينا", "الطور", "طور سيناء", "شرم الشيخ", "دهب", "نويبع", "راس سدر", "سانت كاترين", "طابا"]},
]


def match_egyptian_governorate(raw_input: str) -> dict[str, Any]:
    cleaned_raw = re.sub(r"^نعم[،,\s]+", "", re.sub(r"^محافظ[ةه]\s+", "", raw_input.strip())).strip()
    norm = normalize_arabic_for_match(cleaned_raw)
    if len(norm) < 2:
        return {"status": "not_found"}
    stripped = strip_al_prefix(norm)
    padded_norm = f" {norm} "
    padded_stripped = f" {stripped} "

    for gov in EGYPT_GOVERNORATES:
        ng = normalize_arabic_for_match(gov["name"])
        sg = strip_al_prefix(ng)
        if norm == ng or stripped == sg:
            return {"status": "matched", "governorate": gov["name"]}
        if f" {ng} " in padded_norm or f" {sg} " in padded_stripped:
            rem = cleaned_raw.replace(gov["name"], "").strip(" -،,/")
            res: dict[str, Any] = {"status": "matched", "governorate": gov["name"]}
            if len(rem) >= 2:
                res["detail"] = rem
            return res

    for gov in EGYPT_GOVERNORATES:
        sg = strip_al_prefix(normalize_arabic_for_match(gov["name"]))
        for alias in gov["aliases"]:
            na = normalize_arabic_for_match(alias)
            sa = strip_al_prefix(na)
            if norm == na or stripped == sa or f" {na} " in padded_norm or (len(sa) >= 4 and f" {sa} " in padded_stripped):
                is_spelling = levenshtein_distance(sa, sg) <= 2 or sg in na
                res = {"status": "matched", "governorate": gov["name"]}
                if not is_spelling:
                    res["detail"] = cleaned_raw
                return res

    best_gov = None
    best_dist = 99
    words = [w for w in stripped.split() if len(w) >= 3]
    for gov in EGYPT_GOVERNORATES:
        cands = [
            normalize_arabic_for_match(gov["name"]),
            strip_al_prefix(normalize_arabic_for_match(gov["name"])),
            *[strip_al_prefix(normalize_arabic_for_match(a)) for a in gov["aliases"][:4]],
        ]
        for cand in cands:
            if not cand:
                continue
            max_allowed = 2 if len(cand) >= 6 else 1
            for probe in [stripped, *words]:
                d = levenshtein_distance(probe, cand)
                if d <= max_allowed and d < best_dist:
                    best_dist = d
                    best_gov = gov
    if best_gov:
        return {"status": "fuzzy_confirm", "suggested": best_gov["name"]}
    return {"status": "not_found"}
