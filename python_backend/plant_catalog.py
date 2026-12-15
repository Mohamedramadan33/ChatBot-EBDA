"""The crop catalogue: the association's own crop records plus the matching that finds them.

Loads `data/association_plants_database.csv` (falling back to a names-and-aliases index
when the file is not on disk, with demo text where the detail would be) and answers what the flow engine asks: which crop did the farmer
name, what is close enough to suggest, and which crops suit a plot they describe.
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

CROP_CATEGORY_CHOICES = [
    {"label": "قسم الخضروات", "category": "خضروات"},
    {"label": "قسم النباتات الطبية والعطرية", "category": "نباتات طبية وعطرية"},
    {"label": "قسم المحاصيل الحقلية", "category": "محاصيل حقلية"},
    {"label": "قسم أشجار الفاكهة", "category": "أشجار فاكهة"},
    {"label": "قسم المحاصيل الزيتية والجذرية", "category": "محاصيل زيتية وألياف وجذرية"},
]

# Tuple format: (display_name, raw_name, category, extra_aliases, env_soil, seeds_time, irrig, fert, biocontrol, harvest)
# The embedded fallback is an index, not the association's records: names, categories and
# aliases only, so crop matching still works when the private file is absent. The agronomic
# detail (seed rates, compost volumes, products, harvest windows) is the association's own
# data: it lives in `data/association_plants_database.csv` and is loaded at runtime. What a
# visitor sees when that file is not on disk is the demo line below, nothing more.
# Tuple format: (display_name, raw_name, category, extra_aliases)
DEMO_DETAIL = "بيانات تجريبية للعرض — التفاصيل الزراعية بتتحمّل من ملف الجمعية وقت التشغيل."

EMBEDDED_CROP_INDEX: list[tuple[str, str, str, list[str]]] = [
    ('الطماطم', 'الطماطم', 'خضروات', ['طماطم', 'طماطه', 'قوطه', 'بندوره', 'بندورة']),
    ('النعناع', 'النعناع', 'نباتات طبية وعطرية', ['نعناع', 'نعناع بلدي', 'نعناع فلفلي']),
    ('الكاموميل (البابونج)', 'الكاموميل', 'نباتات طبية وعطرية', ['كاموميل', 'بابونج', 'شيح البابونج']),
    ('الكلانديولا (الأقحوان)', 'كلانديولا', 'نباتات طبية وعطرية', ['كلانديولا', 'اقحوان']),
    ('المورينجا', 'مورينجا', 'نباتات طبية وعطرية', ['مورينجا']),
    ('الكزبرة (والشبت والبقدونس)', 'الكزبرة', 'نباتات طبية وعطرية', ['كزبره', 'كسبره', 'شبت', 'بقدونس', 'كرفس']),
    ('القمح', 'القمح', 'محاصيل حقلية', ['قمح', 'غله']),
    ('حبة البركة', 'حبة البركة', 'نباتات طبية وعطرية', ['حبه البركه', 'الحبه السوداء']),
    ('الينسون', 'الينسون', 'نباتات طبية وعطرية', ['ينسون', 'يانسون']),
    ('الكراوية', 'الكراوية', 'نباتات طبية وعطرية', ['كراويه', 'كراويا']),
    ('الفول البلدي', 'الفول البلدي', 'محاصيل حقلية', ['فول بلدي', 'فول تدميس']),
    ('المريمية (المرمرية)', 'المريمية', 'نباتات طبية وعطرية', ['مريميه', 'مرمريه']),
    ('الحمص', 'الحمص', 'محاصيل حقلية', ['حمص']),
    ('العدس', 'العدس', 'محاصيل حقلية', ['عدس']),
    ('الحلبة', 'الحلبة', 'محاصيل حقلية', ['حلبه']),
    ('حشيشة الليمون', 'حشيشة الليمون', 'نباتات طبية وعطرية', ['حشيشه الليمون', 'ليمون جراس']),
    ('بنجر السكر', 'البنجر (محاصيل سكرية)', 'محاصيل زيتية وألياف وجذرية', ['بنجر', 'بنجر السكر', 'شمندر']),
    ('اللفت', 'اللفت', 'خضروات', ['لفت']),
    ('الذرة الشامية', 'الذرة', 'محاصيل حقلية', ['ذره', 'ذره شاميه', 'دره']),
    ('الستيفيا', 'الستيفيا', 'نباتات طبية وعطرية', ['ستيفيا', 'استيفيا']),
    ('فول الصويا', 'فول الصويا', 'محاصيل زيتية وألياف وجذرية', ['فول صويا', 'صويا']),
    ('عباد الشمس (دوار الشمس)', 'عباد الشمس', 'محاصيل زيتية وألياف وجذرية', ['عباد الشمس', 'دوار الشمس']),
    ('الروزماري (حصى لبان)', 'الروز ماري (حصي لبان)', 'نباتات طبية وعطرية', ['روزماري', 'حصي لبان', 'اكليل الجبل']),
    ('الكتان', 'الكتان', 'محاصيل زيتية وألياف وجذرية', ['كتان', 'بذر الكتان']),
    ('السورجم (الذرة الرفيعة)', 'سورجم', 'محاصيل حقلية', ['سورجم', 'ذره رفيعه', 'حشيشه السودان']),
    ('الفول السوداني', 'الفول السوداني', 'محاصيل زيتية وألياف وجذرية', ['فول سوداني', 'سوداني']),
    ('الفاصوليا', 'الفاصوليا', 'خضروات', ['فاصوليا']),
    ('الملوخية', 'الملوخية', 'خضروات', ['ملوخيه']),
    ('العتر', 'العتر', 'نباتات طبية وعطرية', ['عتر', 'عطر', 'عطرشان']),
    ('اللوف', 'اللوف', 'محاصيل زيتية وألياف وجذرية', ['لوف']),
    ('الخرشوف', 'الخرشوف', 'نباتات طبية وعطرية', ['خرشوف']),
    ('الكركديه', 'الكركديه', 'نباتات طبية وعطرية', ['كركديه']),
    ('الريحان', 'الريحان', 'نباتات طبية وعطرية', ['ريحان']),
    ('الشعير', 'شعير', 'محاصيل حقلية', ['شعير']),
    ('الشوفان', 'الشوفان', 'محاصيل حقلية', ['شوفان']),
    ('الأرز', 'الارز', 'محاصيل حقلية', ['ارز', 'رز']),
    ('الكينوا', 'الكينوا', 'محاصيل حقلية', ['كينوا']),
    ('العرقسوس', 'العرقسوس', 'محاصيل زيتية وألياف وجذرية', ['عرقسوس', 'عرق سوس']),
    ('الكرات', 'كرات', 'خضروات', ['كرات']),
    ('الخلة', 'الخلة', 'نباتات طبية وعطرية', ['خله', 'خله بلدي']),
    ('الجوجوبا (الهوهوبا)', 'الجوجوبا', 'نباتات طبية وعطرية', ['جوجوبا', 'هوهوبا']),
    ('الرمان', 'الرمان', 'أشجار فاكهة', ['رمان', 'رمان منفلوطي']),
    ('الحناء (الحنة)', 'الحناء', 'نباتات طبية وعطرية', ['حناء', 'حنه']),
    ('الكمون', 'الكمون', 'نباتات طبية وعطرية', ['كمون']),
    ('السافوري', 'السافوري', 'نباتات طبية وعطرية', ['سافوري', 'ندغ']),
    ('الميليسيا (المليسة)', 'ميليسيا', 'نباتات طبية وعطرية', ['ميليسيا', 'مليسه', 'ترنجان']),
    ('السلاميكي (السنامكي)', 'السلاميكي', 'نباتات طبية وعطرية', ['سلاميكي', 'سنامكي', 'سنا مكي']),
    ('البطاطس', 'البطاطس', 'خضروات', ['بطاطس']),
    ('الجزر', 'الجزر', 'خضروات', ['جزر']),
    ('العنب', 'العنب', 'أشجار فاكهة', ['عنب', 'كرمه العنب']),
    ('الكوسة', 'الكوسة', 'خضروات', ['كوسه']),
    ('الباذنجان', 'الباذنجان', 'خضروات', ['باذنجان', 'بتنجان']),
    ('الفلفل', 'الفلفل', 'خضروات', ['فلفل', 'فلفل رومي', 'شطه']),
    ('التفاح', 'تفاح', 'أشجار فاكهة', ['تفاح']),
    ('البرسيم المصري', 'البرسيم', 'محاصيل حقلية', ['برسيم', 'برسيم مسقاوي']),
    ('البطاطا الحلوة', 'البطاطا', 'خضروات', ['بطاطا', 'بطاطا حلوه']),
    ('البازلاء (البسلة)', 'البازلاء', 'خضروات', ['بازلاء', 'بسله']),
    ('الفجل', 'الفجل', 'خضروات', ['فجل']),
    ('الخس', 'الخس', 'خضروات', ['خس', 'كابوتشا']),
    ('الكرنب (الملفوف)', 'الكرنب', 'خضروات', ['كرنب', 'ملفوف']),
    ('المشمش', 'المشمش', 'أشجار فاكهة', ['مشمش']),
    ('الكمثرى', 'الكمثري', 'أشجار فاكهة', ['كمثري', 'كمثرى']),
    ('الجوافة', 'الجوافة', 'أشجار فاكهة', ['جوافه']),
    ('الفراولة', 'فراولة', 'أشجار فاكهة', ['فراوله', 'فريز']),
    ('اللافندر (الخزامى)', 'اللافندر', 'نباتات طبية وعطرية', ['لافندر', 'خزامي']),
    ('الشيا', 'الشيا', 'نباتات طبية وعطرية', ['شيا', 'بذور الشيا']),
    ('اللوز', 'اللوز', 'أشجار فاكهة', ['لوز']),
]

CLEAN_NAME_OVERRIDES: dict[str, dict[str, Any]] = {
    row[1]: {"display": row[0], "aliases": row[3]} for row in EMBEDDED_CROP_INDEX
}


def normalize_category(raw_cat: str) -> str:
    c = (raw_cat or "").strip()
    if not c:
        return "محاصيل حقلية"
    if "طبية" in c:
        return "نباتات طبية وعطرية"
    if "خضروات" in c:
        return "خضروات"
    if "حقلية" in c or "علف" in c:
        return "محاصيل حقلية"
    if "فاكهة" in c:
        return "أشجار فاكهة"
    if "زيتية" in c or "ألياف" in c or "جزرية" in c or "جذرية" in c:
        return "محاصيل زيتية وألياف وجذرية"
    return c


def build_search_keys(raw_name: str, clean_name: str, aliases: list[str]) -> list[str]:
    raw_keys = [raw_name, clean_name, re.sub(r"\(.*?\)", "", clean_name).strip(), *aliases]
    seen: list[str] = []
    for k in raw_keys:
        nk = normalize_arabic_for_match(k)
        sk = strip_al_prefix(nk)
        for cand in (nk, sk):
            if len(cand) >= 2 and cand not in seen:
                seen.append(cand)
    return seen


def _build_plant_record(
    idx: int,
    name: str,
    raw_name: str,
    category: str,
    aliases: list[str],
    importance: str = "",
    environment: str = "",
    seeds_and_nursery: str = "",
    agricultural_practices: str = "",
    irrigation: str = "",
    fertilization: str = "",
    pest_and_disease_control: str = "",
    harvest: str = "",
    post_harvest: str = "",
    extra_notes: str = "",
) -> dict[str, Any]:
    sections = [f"المحصول: {name} ({category})"]
    if importance:
        sections.append(f"- القيمة الاقتصادية والأهمية:\n{importance}")
    if environment:
        sections.append(f"- التربة والمناخ والاحتياجات البيئية:\n{environment}")
    if seeds_and_nursery:
        sections.append(f"- كمية التقاوي والشتلات ومواعيد الزراعة:\n{seeds_and_nursery}")
    if agricultural_practices:
        sections.append(f"- تجهيز الأرض وطريقة الزراعة والخدمة:\n{agricultural_practices}")
    if irrigation:
        sections.append(f"- نظام الري والاحتياجات المائية والملوحة:\n{irrigation}")
    if fertilization:
        sections.append(f"- برنامج التسميد العضوي والحيوي:\n{fertilization}")
    if pest_and_disease_control:
        sections.append(f"- الآفات والأمراض وطرق الوقاية والمكافحة الحيوية:\n{pest_and_disease_control}")
    if harvest:
        sections.append(f"- مواعيد وطرق الحصاد والإنتاجية:\n{harvest}")
    if post_harvest:
        sections.append(f"- معاملات ما بعد الحصاد والتجفيف والتخزين:\n{post_harvest}")
    if extra_notes:
        sections.append(f"- ملاحظات إضافية:\n{extra_notes}")

    return {
        "id": f"plant_{idx}",
        "name": name,
        "raw_name": raw_name,
        "category": category,
        "importance": importance,
        "environment": environment,
        "seeds_and_nursery": seeds_and_nursery,
        "agricultural_practices": agricultural_practices,
        "irrigation": irrigation,
        "fertilization": fertilization,
        "pest_and_disease_control": pest_and_disease_control,
        "harvest": harvest,
        "post_harvest": post_harvest,
        "extra_notes": extra_notes,
        "search_keys": build_search_keys(raw_name, name, aliases),
        "full_reference_text": "\n\n".join(sections),
    }


def load_plants_database() -> list[dict[str, Any]]:
    """Load the association's 67-crop CSV when it is on disk; otherwise the name index."""
    # DATA_DIR first: that is where corpus_sync downloads the association's file on the
    # Space, so the records it fetched are the ones that get loaded. Then data/ beside
    # python_backend/, which is where a local checkout keeps them.
    base_dir = Path(__file__).resolve().parent.parent
    from .config import settings as _settings

    candidate_csvs = [
        Path(_settings.data_dir) / "association_plants_database.csv",
        base_dir / "data" / "association_plants_database.csv",
        base_dir / "association_plants_database.csv",
        base_dir / "Plants_Data_Collection__Responses_.xlsx_-_Form_Responses_1_293b71cd.csv",
    ]
    csv_path = next((p for p in candidate_csvs if p.exists()), None)
    if csv_path:
        try:
            records: list[dict[str, Any]] = []
            with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    col_sel = (row.get("اختر المحصول") or "").strip()
                    col_other = (row.get("إذا كانت إجابة السؤال السابق أخرى، من فضلك حدد المحصول") or "").strip()
                    raw_name = col_sel if col_sel and col_sel not in ("أخرى", "اخري") else col_other
                    if len(raw_name) < 2:
                        continue
                    importance = (row.get("حدد القيمة الاقتصادية أو اهمية المحصول") or "").strip()
                    env = (row.get("حدد الاحتياجات البيئية للمحصول (نوع التربة - الضوء - الحرارة - الرطوبة)؟") or "").strip()
                    seeds = (row.get("بالنسبة للبذور وتقاوي الزراعة (ما كمية البذور والشتلات للفدان - طرق ومواعيد النقل)؟") or "").strip()
                    prac = (row.get("حدد الممارسات الزراعية المطلوبة (تحضير الارض قبل الزراعة - ممارسات اثناء الزراعة)؟") or "").strip()
                    irr = (row.get("الري (طرق الري وتكلفتها - مواعيد الري - الاحتياجات المائية - الملوحة)؟") or "").strip()
                    fert = (row.get("حدد التسميد (الكمبوست - اماكن شراء المنتجات)؟") or "").strip()
                    pest = (row.get("طرق الوقاية والمكافحة (الافات والامراض المحتملة - الوقاية - المكافحة - الحشائش)؟") or "").strip()
                    harv = (row.get("ما هي طرق ومواعيد الحصاد؟") or "").strip()
                    post = (row.get("اذكر معاملات بعد الحصاد (النقل - التخزين)؟") or "").strip()
                    extra = (row.get("معلومات إضافية") or "").strip()
                    if not any(len(v) > 2 for v in (importance, env, seeds, prac, irr, fert, pest, harv, post, extra)):
                        continue
                    ov = CLEAN_NAME_OVERRIDES.get(raw_name, {})
                    clean_name = ov.get("display", raw_name)
                    aliases = ov.get("aliases", [])
                    cat = normalize_category(row.get("نوع المحصول") or "")
                    records.append(
                        _build_plant_record(
                            idx=len(records) + 1,
                            name=clean_name,
                            raw_name=raw_name,
                            category=cat,
                            aliases=aliases,
                            importance=importance,
                            environment=env,
                            seeds_and_nursery=seeds,
                            agricultural_practices=prac,
                            irrigation=irr,
                            fertilization=fert,
                            pest_and_disease_control=pest,
                            harvest=harv,
                            post_harvest=post,
                            extra_notes=extra,
                        )
                    )
            if records:
                logger.info("Loaded %d crops from %s", len(records), csv_path)
                return records
        except Exception as exc:
            logger.warning("CSV crop load warning (%s); falling back to embedded 67 crops.", exc)

    embedded = [
        _build_plant_record(
            idx=i,
            name=row[0],
            raw_name=row[1],
            category=row[2],
            aliases=row[3],
            extra_notes=DEMO_DETAIL,
        )
        for i, row in enumerate(EMBEDDED_CROP_INDEX, start=1)
    ]
    logger.info("Loaded %d crops from embedded catalog.", len(embedded))
    return embedded


PLANTS_DB = load_plants_database()


KNOWN_EXTRA_ARABIC_CROPS = [
    "مانجو", "مانجا", "زيتون", "نخيل", "نخل", "بلح", "تمر", "بصل", "ثوم", "توم",
    "خيار", "باميه", "قلقاس", "سبانخ", "جرجير", "لوبيا", "ترمس", "سمسم", "قصب",
    "موز", "برتقال", "يوسفي", "ليمون", "موالح", "تين", "تين شوكي", "خوخ", "برقوق",
    "كاكي", "كيوي", "افوكادو", "توت", "زعتر", "بردقوش", "شمر", "شيح", "حبق",
    "صبار", "الوفيرا", "ازولا", "بونيكام", "برسيم حجازي", "دخن", "كانولا",
    "قرنبيط", "بروكلي", "بطيخ", "شمام", "كنتالوب", "خردل", "زنجبيل", "كركم",
]


def find_matching_plants(query: str, max_matches: int = 2) -> list[dict[str, Any]]:
    cleaned = re.sub(r"^نعم[،,\s]+", "", query.strip())
    norm_q = normalize_arabic_for_match(cleaned)
    if not norm_q:
        return []
    stripped_q = strip_al_prefix(norm_q)
    padded_norm = f" {norm_q} "
    padded_stripped = f" {stripped_q} "

    for p in PLANTS_DB:
        if (
            normalize_arabic_for_match(p["name"]) == norm_q
            or normalize_arabic_for_match(p["raw_name"]) == norm_q
            or norm_q in p["search_keys"]
            or stripped_q in p["search_keys"]
        ):
            return [p]

    candidates: list[tuple[int, dict[str, Any]]] = []
    for p in PLANTS_DB:
        best_len = 0
        for key in p["search_keys"]:
            if len(key) < 2:
                continue
            if f" {key} " in padded_norm or f" {key} " in padded_stripped:
                if len(key) > best_len:
                    best_len = len(key)
        if best_len > 0:
            candidates.append((best_len, p))
    candidates.sort(key=lambda x: x[0], reverse=True)
    return [c[1] for c in candidates[:max_matches]]


def find_fuzzy_plant_suggestion(query: str) -> dict[str, Any] | None:
    norm_q = strip_al_prefix(normalize_arabic_for_match(query))
    if not norm_q or len(norm_q) < 3 or len(norm_q.split()) > 3:
        return None
    best_plant = None
    best_dist = 99
    for p in PLANTS_DB:
        for key in p["search_keys"]:
            sk = strip_al_prefix(key)
            if len(sk) < 3:
                continue
            dist = levenshtein_distance(norm_q, sk)
            max_allowed = 2 if len(sk) >= 6 else 1
            if dist <= max_allowed and dist < best_dist:
                best_dist = dist
                best_plant = p
    return best_plant


def detect_extra_arabic_crop(raw: str, norm: str) -> str | None:
    stripped = strip_al_prefix(norm)
    padded = f" {norm} "
    padded_stripped = f" {stripped} "
    for extra in KNOWN_EXTRA_ARABIC_CROPS:
        ne = normalize_arabic_for_match(extra)
        if norm == ne or stripped == ne or f" {ne} " in padded or f" {ne} " in padded_stripped:
            return raw.strip() if len(norm.split()) <= 2 else extra
    return None


def score_crops_for_land(combined_notes: str, top_n: int = 6) -> list[dict[str, Any]]:
    n = normalize_arabic_for_match(combined_notes)
    wants_sandy = any(norm_has(n, t) for t in ("رملي", "رمل", "صحراو", "خفيف", "مستصلح"))
    wants_clay = any(norm_has(n, t) for t in ("طيني", "طين", "ثقيل", "طميي", "صفراء"))
    wants_calc = norm_has(n, "جيري") or norm_has(n, "كلسي")
    has_salinity = any(norm_has(n, t) for t in ("ملوح", "ملح", "ابار", "بئر", "ارتوازي"))
    wants_winter = any(norm_has(n, t) for t in ("شتاء", "شتوي", "خريف", "سبتمبر", "اكتوبر", "نوفمبر", "ديسمبر"))
    wants_summer = any(norm_has(n, t) for t in ("صيف", "صيفي", "ربيع", "فبراير", "مارس", "ابريل", "مايو", "يونيو"))
    wants_drip = norm_has(n, "تنقيط")
    wants_flood = norm_has(n, "غمر")
    wants_sprinkler = norm_has(n, "رش") or norm_has(n, "محوري")
    wants_med = norm_has(n, "طبي") or norm_has(n, "عطري") or norm_has(n, "تصدير")
    wants_veg = norm_has(n, "خضار") or norm_has(n, "خضروات") or norm_has(n, "سريع")
    wants_field = norm_has(n, "حقلي") or norm_has(n, "حبوب") or norm_has(n, "علف")
    wants_trees = norm_has(n, "فاكهه") or norm_has(n, "اشجار") or norm_has(n, "شجر") or norm_has(n, "مستديم")

    scored: list[tuple[int, dict[str, Any]]] = []
    for p in PLANTS_DB:
        score = 0
        env_n = normalize_arabic_for_match(p.get("environment", "") + " " + p.get("extra_notes", ""))
        seed_n = normalize_arabic_for_match(p.get("seeds_and_nursery", "") + " " + p.get("environment", ""))
        irr_n = normalize_arabic_for_match(p.get("irrigation", "") + " " + p.get("environment", ""))
        cat_n = normalize_arabic_for_match(p.get("category", ""))

        if wants_sandy:
            if any(norm_has(env_n, t) for t in ("رملي", "خفيف", "صحراو", "مستصلح")):
                score += 10
            if normalize_arabic_for_match(p["name"]) == normalize_arabic_for_match("الأرز"):
                score -= 12
        if wants_clay and any(norm_has(env_n, t) for t in ("طيني", "طميي", "صفراء", "خصب")):
            score += 10
        if wants_calc and (norm_has(env_n, "جيري") or norm_has(env_n, "كلسي")):
            score += 10
        if has_salinity:
            if any(norm_has(irr_n, t) for t in ("حساس للملوح", "عدا الملوح", "بدون ملوح")):
                score -= 12
            elif any(norm_has(env_n + " " + irr_n, t) for t in ("ملوح", "يتحمل الملوح", "متحمل للملوح")):
                score += 12
        if wants_winter:
            if any(norm_has(seed_n + " " + env_n, t) for t in ("شتوي", "شتاء", "سبتمبر", "اكتوبر", "نوفمبر")):
                score += 14
            elif any(norm_has(seed_n + " " + env_n, t) for t in ("فبراير", "مارس", "صيفي")):
                score -= 8
        if wants_summer:
            if any(norm_has(seed_n + " " + env_n, t) for t in ("صيفي", "صيف", "ربيع", "ابريل", "مايو")):
                score += 14
            elif any(norm_has(seed_n + " " + env_n, t) for t in ("اكتوبر", "نوفمبر", "شتوي")):
                score -= 8
        if wants_drip and norm_has(irr_n, "تنقيط"):
            score += 7
        if wants_flood and norm_has(irr_n, "غمر"):
            score += 7
        if wants_sprinkler and norm_has(irr_n, "رش"):
            score += 7
        if wants_med and norm_has(cat_n, "طبيه"):
            score += 10
        if wants_veg and norm_has(cat_n, "خضروات"):
            score += 10
        if wants_field and norm_has(cat_n, "حقليه"):
            score += 10
        if wants_trees and norm_has(cat_n, "فاكهه"):
            score += 11
        scored.append((score, p))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [s[1] for s in scored[:top_n]]

# Crops farmers ask about that the association's files hold nothing on. The list exists so a
# question about one of them is answered with an honest "no information" instead of the
# nearest crop the files do hold: onion advice for a vanilla field is worse than no answer.
# Arabic, English and German spellings, because the bot answers in all three.
CROPS_OUTSIDE_THE_FILES: list[tuple[str, list[str]]] = [
    ("الفانيلا", ["فانيلا", "vanilla", "vanille"]),
    ("الكيوي", ["كيوي", "kiwi"]),
    ("المانجو", ["مانجو", "مانجا", "mango"]),
    ("الموز", ["موز", "banana", "banane"]),
    ("القهوة", ["قهوة", "بن", "coffee", "kaffee"]),
    ("الكاكاو", ["كاكاو", "cocoa", "kakao"]),
    ("الأفوكادو", ["افوكادو", "avocado"]),
    ("الأناناس", ["اناناس", "pineapple", "ananas"]),
    ("البابايا", ["بابايا", "papaya"]),
    ("الليتشي", ["ليتشي", "lychee"]),
    ("الكينوا", ["كينوا", "quinoa"]),
    ("جوز الهند", ["جوز الهند", "نارجيل", "coconut", "kokosnuss"]),
    ("التين الشوكي", ["تين شوكي", "برشومي", "prickly pear"]),
    ("البلوبيري", ["بلوبيري", "blueberry", "blaubeere"]),
    ("الفستق", ["فستق", "pistachio", "pistazie"]),
    ("اللوز", ["لوز", "almond", "mandel"]),
    ("قصب السكر", ["قصب السكر", "قصب", "sugar cane", "zuckerrohr"]),
    ("بنجر السكر", ["بنجر", "sugar beet"]),
    ("القطن", ["قطن", "cotton", "baumwolle"]),
    ("السمسم", ["سمسم", "sesame", "sesam"]),
    ("عباد الشمس", ["عباد الشمس", "sunflower", "sonnenblume"]),
    ("الثوم", ["ثوم", "garlic", "knoblauch"]),
    ("البطاطا", ["بطاطا", "بطاطس", "sweet potato"]),
    ("العنب", ["عنب", "grape", "traube"]),
    ("النخيل", ["نخيل", "بلح", "تمر", "date palm"]),
]
