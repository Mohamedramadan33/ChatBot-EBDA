"""The guided flow: menus, the registration wizard, crop drill-downs and land matching.

This is the association's own product design - the paths a farmer who does not know what
to type can follow - and it lives in the backend so the Gradio UI and the messaging
channels run the same one. Free text never depends on it: the router sends questions to
retrieval, and the flow only answers the choices it was given.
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
from .farmer_profile import (
    EGYPT_GOVERNORATES,
    GOVERNORATE_REGIONS,
    match_egyptian_governorate,
    validate_egyptian_phone,
)
from .persona import (
    ensure_unique_short_titles,
    format_message_for_channel,
    get_choice_icon,
    shorten_choice_title,
    split_message_chunks,
)
from .plant_catalog import (
    CROP_CATEGORY_CHOICES,
    KNOWN_EXTRA_ARABIC_CROPS,
    PLANTS_DB,
    detect_extra_arabic_crop,
    find_fuzzy_plant_suggestion,
    find_matching_plants,
    score_crops_for_land,
)
from .video_catalog import (
    EBDA_VIDEOS_DB,
    find_matching_ebda_videos,
    format_ebda_videos_block,
)

OTHER_GENERAL_OPTION_LABEL = "أخرى (سؤال آخر)"
OTHER_PLANT_OPTION_LABEL = "أخرى (نبات غير موجود)"
OTHER_CROP_TOPIC_LABEL = "أخرى (سؤال آخر عن المحصول)"

LANGUAGE_OPTIONS = [
    "🇪🇬 العربية (Arabic)",
    "🇬🇧 English",
    "🇩🇪 Deutsch (German)",
]

LANGUAGE_SELECTION_PROMPT = (
    "🌿 **الجمعية المصرية للزراعة الحيوية (EBDA)** & **Economy of Love**\n"
    "German-Egyptian Project (BMZ · bbw gGmbH · sequa gGmbH)\n\n"
    "من فضلك اختر لغة المحادثة:\n"
    "Please select your preferred language:\n"
    "Bitte wählen Sie Ihre Sprache:"
)

MAIN_MENU_SUGGESTIONS_AR = [
    "تسجيل في الجمعية (EBDA)",
    "عن الجمعية واقتصاد المحبة",
    "موضوعات الزراعة العضوية",
    "الأسئلة الشائعة (FAQs)",
    "هل توجد مشكلة في محصول؟",
    "ترشيح أنسب محصول لأرضي",
    "دليل زراعة محصول كامل",
    OTHER_GENERAL_OPTION_LABEL,
    "🌐 تغيير اللغة (Language)",
]

MAIN_MENU_SUGGESTIONS_EN = [
    "Register with EBDA",
    "About EBDA & Economy of Love",
    "Organic Farming Topics",
    "Frequently Asked Questions (FAQs)",
    "Crop Problem or Pest Control",
    "Recommend Best Crop for My Land",
    "Complete Organic Crop Guide",
    "Ask Any Question (Other)",
    "🌐 Change Language / تغيير اللغة",
]

MAIN_MENU_SUGGESTIONS_DE = [
    "Registrierung bei EBDA",
    "Über EBDA & Economy of Love",
    "Themen des Ökolandbaus",
    "Häufig gestellte Fragen (FAQs)",
    "Pflanzenproblem & Schädlingsbekämpfung",
    "Geeignete Kulturpflanze empfehlen",
    "Vollständiger Bio-Anbauleitfaden",
    "Offene Frage stellen (Andere)",
    "🌐 Sprache ändern / Change Language",
]


def get_language_menu_suggestions(lang: str = "ar") -> list[str]:
    if lang == "en":
        return list(MAIN_MENU_SUGGESTIONS_EN)
    if lang == "de":
        return list(MAIN_MENU_SUGGESTIONS_DE)
    return list(MAIN_MENU_SUGGESTIONS_AR)




TOR_SEVEN_TOPICS: list[dict[str, str]] = [
    {
        "id": "env",
        "buttonLabel": "1. الاحتياجات البيئية",
        "shortTitle": "الاحتياجات البيئية (التربة · الإضاءة · الحرارة · الرطوبة)",
        "generalGuideArabic": (
            "**1. الاحتياجات البيئية في الزراعة العضوية والحيوية (بشكل عام):**\n\n"
            "- **نوع التربة:** تنجح الزراعة العضوية في الأراضي الطينية والطميية والصفراء والرملية المستصلحة بشرط بناء خصوبة التربة بإضافة 15–20 م³ كمبوست تام التحلل للفدان وتحسين الصرف.\n"
            "- **الإضاءة:** معظم المحاصيل تحتاج 6–10 ساعات شمس مباشرة يومياً لرفع كفاءة التمثيل الضوئي والزيوت العطرية.\n"
            "- **الحرارة:** المحاصيل الشتوية تجود في 15–22°م (كالقمح والفول والبابونج)، والصيفية في 25–35°م (كالذرة والسمسم والكركديه). عند موجات الحر أو الصقيع يُرش مستخلص الطحالب البحرية والسليكات الطبيعية.\n"
            "- **الرطوبة:** تجنب تغريق الأرض ووسّع مسافات الزراعة للتهوية الجيدة للوقاية من أعفان الجذور والبياض."
        ),
    },
    {
        "id": "seeds",
        "buttonLabel": "2. البذور والزراعة وتجهيز الأرض",
        "shortTitle": "البذور والتقاوي والشتلات وتجهيز الأرض وممارسات الزراعة",
        "generalGuideArabic": (
            "**2. البذور والشتلات وتحضير الأرض وممارسات الزراعة:**\n\n"
            "- **التقاوي والشتلات:** تقاوي نظيفة غير معاملة كيماوياً. تربية الشتلات في صواني فوم (بيتموس + فيرميكيوليت + 20% فيرمي كمبوست + ترايكوديرما) وتُشتل آخر النهار.\n"
            "- **تحضير الأرض للفدان:** حرث سكتين متعامدتين وتشميس، ثم إضافة الخدمة العضوية: **15–20 م³ كمبوست تام التحلل + 150–300 كجم صخر فوسفات طبيعي + 150–250 كجم فلسبار بوتاسي + 50–100 كجم كبريت زراعي ميكروني** وتخميرها بالري.\n"
            "- **ممارسات الزراعة:** تطبيق الدورة الزراعية بعد البقوليات وزراعة سياج عازل حول المزرعة."
        ),
    },
    {
        "id": "irrigation",
        "buttonLabel": "3. الري والاحتياجات المائية والملوحة",
        "shortTitle": "الري (طرق الري وتكلفتها · الاحتياجات المائية · الملوحة)",
        "generalGuideArabic": (
            "**3. الري والاحتياجات المائية والملوحة عضوياً:**\n\n"
            "- **طرق الري وتكلفتها التقريبية للفدان:** التنقيط الأنسب عضوياً (يوفر 35–45% مياه ويسهل حقن شاي الكمبوست، تأسيس 18,000–28,000 ج.م/فدان)؛ الرش للمحاصيل الحقلية (20,000–32,000 ج.م)؛ أو الغمر المطور على مصاطب.\n"
            "- **المقننات المائية:** الشتوية 1,200–1,800 م³/فدان، والصيفية 2,200–3,500 م³/فدان.\n"
            "- **إدارة الملوحة:** إضافة الجبس الزراعي الطبيعي والكبريت الميكروني والكمبوست والهيوميك الطبيعي (ليونارديت) مع ري متقارب لطرد الأملاح."
        ),
    },
    {
        "id": "fertilization",
        "buttonLabel": "4. التسميد والكمبوست وأماكن الشراء",
        "shortTitle": "التسميد العضوي والحيوي (الكمبوست · أماكن شراء المدخلات)",
        "generalGuideArabic": (
            "**4. التسميد العضوي والحيوي وأماكن شراء المدخلات المعتمدة:**\n\n"
            "- **البرنامج الحيوي للفدان:** 15–20 م³ كمبوست ناضج عند التجهيز + حقن أسبوعي لـ **شاي الكمبوست الهوائي** (40–60 لتر/فدان) + مخصبات بكتيرية (أزوتوباكتر ومذيبات الفوسفات والبوتاسيوم) + مستحضرات **ديميتر BD 500 وBD 501**.\n"
            "- **أماكن شراء المدخلات المعتمدة في مصر:** الجمعية المصرية للزراعة الحيوية **(EBDA)**، مزارع سيكم **(SEKEM)**، ومنافذ ووحدات الإنتاج الحيوي بـ **مركز البحوث الزراعية (ARC)**."
        ),
    },
    {
        "id": "biocontrol",
        "buttonLabel": "5. المكافحة الحيوية والحشائش",
        "shortTitle": "المكافحة الحيوية (الآفات والأمراض · طرق المكافحة · الحشائش)",
        "generalGuideArabic": (
            "**5. المكافحة الحيوية للآفات والأمراض وإدارة الحشائش (بدون كيماويات):**\n\n"
            "- **المصائد والأعداء الطبيعية:** مصائد فرمونية ولونية (صفراء وزرقاء) + كروت طفيل الترايكوجراما (25–30 كارت/فدان) ومفترس أسد المن.\n"
            "- **الرش الحيوي آخر النهار قبل الغروب:** بكتيريا **باسيلس Bt** للديدان، **زيت النيم 5 سم/لتر + صابون بوتاسي** للثاقبة الماصة، **كبريت ميكروني** للبياض والعناكب، وفطر **ترايكوديرما** لأعفان الجذور.\n"
            "- **الحشائش:** الري الكاذب قبل الزراعة، الملش بقش الأرز النظيف، والعزيق الميكانيكي واليدوي المبكر."
        ),
    },
    {
        "id": "harvest",
        "buttonLabel": "6. الحصاد (الطرق والمواعيد)",
        "shortTitle": "الحصاد (طرق الحصاد · مواعيد الحصاد السليمة)",
        "generalGuideArabic": (
            "**6. طرق ومواعيد الحصاد في الزراعة العضوية:**\n\n"
            "- **أفضل وقت:** الصباح الباكر بعد تطاير الندى وقبل اشتداد الشمس للحفاظ على الجودة والزيوت العطرية.\n"
            "- **الأدوات والعبوات:** أدوات نظيفة وصناديق مهواة أو شكائر خيش نظيفة مخصصة للإنتاج العضوي فقط (ممنوع نهائياً استخدام عبوات كيماويات سابقة) وتظليل المحصول فوراً."
        ),
    },
    {
        "id": "postharvest",
        "buttonLabel": "7. معاملات ما بعد الحصاد والتسويق",
        "shortTitle": "معاملات ما بعد الحصاد (التجهيز · النقل · التخزين · التسويق)",
        "generalGuideArabic": (
            "**7. معاملات ما بعد الحصاد والتسويق للمنتجات العضوية:**\n\n"
            "- **التجهيز والنقل:** فرز وتدريج وغسيل بمياه نقية، وتجفيف في مناشر مظللة مهواة مرفوعة عن الأرض، والنقل بسيارات مظللة مفصولة تماماً عن التقليدي برقم تشغيلة (Lot).\n"
            "- **التخزين الآمن:** يمنع الفوسفين الكيماوي؛ يُستخدم ضبط الرطوبة والتبريد أو التراب الدياتومي الغذائي أو CO2.\n"
            "- **التسويق:** التعاقدات مع شبكة الجمعية (EBDA) وشركاء التصدير وشهادات **اقتصاد المحبة (EoL)** و**ديميتر (DEMETER)** بعلاوة سعرية (+30% إلى +60%)."
        ),
    },
]

TOR_ELEVEN_FAQS: list[dict[str, Any]] = [
    {"id": "faq_biodynamic", "number": 1, "buttonLabel": "1. ما هي الزراعة الحيوية (Biodynamic)؟", "keywords": ["الزراعه الحيويه", "بيوديناميك", "biodynamic", "ديميتر", "demeter"], "answerArabic": "**ما هي الزراعة الحيوية (Biodynamic Agriculture)؟**\n\n- أرقى مستويات الزراعة العضوية النقية 100% بقيادة **الجمعية المصرية للزراعة الحيوية (EBDA)** منذ 1990 تحت علامة **DEMETER** ومعيار **اقتصاد المحبة (EoL)**.\n- تعامل المزرعة ككائن حي متكامل بدون أي كيماويات، وتتميز بمستحضرات ديميتر الطبيعية (**BD 500** لتنشيط التربة والجذور و**BD 501** للضوء وجودة الثمار)."},
    {"id": "faq_weeds", "number": 2, "buttonLabel": "2. إزاي أكافح الحشائش عضوياً؟", "keywords": ["مكافحه الحشائش", "علاج الحشائش", "الحشائش"], "answerArabic": "**إدارة الحشائش عضوياً (بدون مبيدات حشائش):**\n\n1. **الري الكاذب قبل الزراعة** بـ 10–14 يوم ثم الحرث السطحي.\n2. **التغطية الحيوية (الملش)** بقش الأرز النظيف.\n3. **الري بالتنقيط** لحصر المياه عند الجذور.\n4. **العزيق المبكر** قبل التزهير وتطبيق الدورة الزراعية بعد البرسيم."},
    {"id": "faq_biocontrol", "number": 3, "buttonLabel": "3. إيه هي المكافحة الحيوية للآفات؟", "keywords": ["المكافحه الحيويه", "مكافحه الافات", "الرش الحيوي"], "answerArabic": "**المكافحة الحيوية في المزرعة العضوية:**\n\n- تعليق مصائد فرمونية ولونية + إطلاق كروت طفيل **الترايكوجراما** (25–30 كارت/فدان).\n- الرش آخر النهار بـ **باسيلس Bt** للديدان، **زيت النيم 5 سم/لتر + صابون بوتاسي** للمن والذبابة والتربس، **كبريت ميكروني** للبياض، و**ترايكوديرما** لأعفان الجذور."},
    {"id": "faq_inputs", "number": 4, "buttonLabel": "4. منين أشتري مستلزمات الزراعة العضوية؟", "keywords": ["منين اشتري", "شراء المدخلات", "اماكن شراء", "شراء الكمبوست"], "answerArabic": "**أماكن شراء مستلزمات الزراعة العضوية المعتمدة في مصر:**\n\n1. **الجمعية المصرية للزراعة الحيوية (EBDA):** مستحضرات BD 500/501 وقوائم الموردين المعتمدين.\n2. **مزارع وشركات سيكم (SEKEM):** الكمبوست الحيوي والشتلات العضوية.\n3. **مركز البحوث الزراعية (ARC) ووحدات الإنتاج الحيوي:** العقدين وأزوتوباكتر وفوسفورين وترايكوديرما وترايكوجراما."},
    {"id": "faq_marketing", "number": 5, "buttonLabel": "5. إزاي أسوق المنتجات العضوية والحيوية؟", "keywords": ["اسوق", "تسويق", "بيع المحصول"], "answerArabic": "**تسويق المنتجات العضوية والحيوية:**\n\n1. **الزراعة التعاقدية** مع شبكة EBDA والشركات الشريكة (مثل إيزيس ولوتس ونيتشر تكس وسيكم).\n2. **شهادتا اقتصاد المحبة (EoL) وديميتر (DEMETER)** للتتبع الرقمي والتصدير لأوروبا بعلاوة +30% إلى +60%.\n3. **المنافذ العضوية المتخصصة** والسلاسل التجارية."},
    {"id": "faq_compost", "number": 6, "buttonLabel": "6. إزاي أعمل كمبوست عالي الكفاءة؟", "keywords": ["اعمل كمبوست", "انتاج كمبوست", "عمل الكمبوست"], "answerArabic": "**إنتاج كمبوست حيوي عالي الكفاءة:**\n\n1. نسبة الخلط **65% مخلفات نباتية جافة مفرومة + 35% روث حيواني نظيف ومخلفات خضراء**.\n2. إضافة صخر فوسفات وكبريت زراعي ومنشط ميكروبي/كمبوست بين الطبقات.\n3. ضبط الرطوبة 50–60% ومراقبة ارتفاع الحرارة (55–65°م) مع التقليب كل 7–10 أيام لمدة 8–12 أسبوع حتى زوال الرائحة."},
    {"id": "faq_irrigation_sources", "number": 7, "buttonLabel": "7. إيه مصادر مياه الري المسموحة؟", "keywords": ["مصادر مياه الري", "مصادر الري"], "answerArabic": "**مصادر مياه الري المسموحة والمحظورة عضوياً:**\n\n- **مسموح:** مياه النيل والترع النظيفة، الآبار الجوفية المفحوصة، وحصاد الأمطار.\n- **محظور تماماً:** مياه الصرف الصحي أو الصناعي أو المصارف الملوثة بالكيماويات."},
    {"id": "faq_water_tests", "number": 8, "buttonLabel": "8. إيه تحاليل المياه المطلوبة للري؟", "keywords": ["تحاليل المياه", "تحليل ميه الري"], "answerArabic": "**تحاليل المياه المطلوبة للزراعة العضوية:**\n\n1. **الملوحة الكلية (EC & TDS)** بالـ ppm.\n2. **pH وSAR والكلوريد والبورون والبيكربونات**.\n3. **التحليل الميكروبيولوجي (E. coli & Salmonella)**.\n4. **المعادن الثقيلة ومتبقيات المبيدات** عند الشك في مصدر الري."},
    {"id": "faq_liquid_fertilizers", "number": 9, "buttonLabel": "9. إيه هي الأسمدة السائلة الحيوية؟", "keywords": ["الاسمده السائله", "سماد سائل", "شاي الكمبوست"], "answerArabic": "**الأسمدة السائلة الحيوية وكيفية استخدامها:**\n\n1. **شاي الكمبوست الهوائي:** نقع 10–15 كجم كمبوست + 500 جم عسل أسود في 100 لتر مياه خالية من الكلور مع تهوية 24–36 ساعة، والحقن 40–60 لتر/فدان.\n2. **الأسمدة البكتيرية السائلة (Bio-NPK)** ومستخلصات الطحالب والأحماض الأمينية النباتية."},
    {"id": "faq_planting_times", "number": 10, "buttonLabel": "10. إيه إرشادات ومواعيد الزراعة؟", "keywords": ["مواعيد الزراعه", "العروات", "امتي ازرع"], "answerArabic": "**مواعيد الزراعة في مصر:**\n\n- **الشتوية (سبتمبر–نوفمبر):** القمح، الفول، البرسيم، الشعير، البصل، الثوم، البسلة، البطاطس الشتوية، الكاموميل، الكلنديولا، الكمون، اليانسون.\n- **الصيفية (فبراير–مايو):** الطماطم، الفلفل، الباذنجان، الكوسة، الذرة، الصويا، عباد الشمس، السوداني، السمسم، الكركديه، الريحان، النعناع.\n- **النيلية (أغسطس–سبتمبر):** الفاصوليا والبطاطس النيلية والكرنب."},
    {"id": "faq_carbon_credits", "number": 11, "buttonLabel": "11. إيه هي شهادات الكربون للمزارعين؟", "keywords": ["شهادات الكربون", "سندات الكربون", "carbon credits"], "answerArabic": "**شهادات الكربون (Carbon Credits) في مشروع اقتصاد المحبة (EoL):**\n\n- التزامك بالكمبوست وزراعة الأشجار ومنع الكيماويات يحتجز الكربون في تربتك.\n- تقوم الجمعية (EBDA) ومعيار اقتصاد المحبة بقياس وتوثيق الكربون سنوياً وإصدار **شهادات كربون معتمدة** تدر عائداً مالياً إضافياً مباشراً لكل فدان للمزارعين المسجلين."},
]



def is_meaningful_agri_query(raw: str, norm: str) -> bool:
    if not norm or len(norm) < 3 or not any(ch.isalpha() for ch in raw):
        return False
    low = raw.lower()
    ar_kw = (
        "زراع", "محصول", "نبات", "ارض", "ترب", "ري", "ميه", "مياه", "ملوح", "تسميد", "سماد",
        "كمبوست", "شاي", "فوسفات", "فلسبار", "كبريت", "حيوي", "عضوي", "اورجانيك", "افه", "حشر",
        "فطر", "مرض", "اصاب", "علاج", "مكافح", "وقاي", "رش", "دود", "من", "ذباب", "عنكبوت",
        "تربس", "نيماتودا", "بياض", "ذبول", "عفن", "اصفرار", "حشائش", "تقاوي", "بذور", "شتل",
        "حصاد", "فدان", "شجر", "ورق", "جذور", "ثمار", "نيم", "بوتاسي", "ترايكوديرما", "باسيلس",
        "طقس", "حراره", "موقع", "فستق", "بولونيا", "تنين", "دراجون", "افوكادو", "كيوي",
    )
    if any(k in norm for k in ar_kw):
        return True
    multi_kw = (
        "organic", "biodynamic", "agriculture", "farming", "crop", "plant", "soil", "fertiliz",
        "compost", "pest", "disease", "fungus", "harvest", "irrigation", "seed", "tomato", "wheat",
        "demeter", "carbon", "ebda", "ökolandbau", "ökologisch", "landwirtschaft", "pflanze",
        "boden", "kompost", "schädling", "bewässerung", "ernte",
    )
    if any(k in low for k in multi_kw):
        return True
    words = [w for w in norm.split() if len(w) >= 2]
    latin_words = [w for w in low.split() if len(w) >= 2]
    return len(words) >= 2 or len(latin_words) >= 3


def is_pure_greeting(norm: str) -> bool:
    return norm in {
        "السلام عليكم", "سلام عليكم", "وعليكم السلام", "اهلا", "اهلا بيك", "اهلا وسهلا",
        "مرحبا", "صباح الخير", "مساء الخير", "ازيك", "هاي", "hello", "hi",
        "hey", "good morning", "hallo", "guten tag", "guten morgen", "servus",
    }


def detect_selected_language(raw: str) -> str | None:
    l = raw.lower().strip()
    if "عربية" in l or "عربي" in l or "arabic" in l or l == "1" or "🇪🇬" in l:
        return "ar"
    if "english" in l or "انجليزي" in l or "إنجليزي" in l or l == "en" or l == "2" or "🇬🇧" in l:
        return "en"
    if "deutsch" in l or "german" in l or "الماني" in l or "ألماني" in l or l == "de" or l == "3" or "🇩🇪" in l:
        return "de"
    return None


def get_crop_diagnostic_choices(plant_name: str) -> list[str]:
    return [
        "إصابة حشرية في المحصول",
        "إصابة فطرية أو أعفان",
        "ضعف نمو أو تسميد حيوي",
        "مشكلة في الري أو الملوحة",
        "مشكلة حشائش في الأرض",
        OTHER_CROP_TOPIC_LABEL,
        f"دليل زراعة {plant_name}",
        "اختيار محصول آخر",
        "القائمة الرئيسية",
    ]


def get_crop_guide_choices() -> list[str]:
    return [
        *[t["buttonLabel"] for t in TOR_SEVEN_TOPICS],
        OTHER_CROP_TOPIC_LABEL,
        "اختيار محصول آخر",
        "القائمة الرئيسية",
    ]


def build_plant_topic_answer(plant: dict[str, Any], topic_id: str) -> str:
    name = plant["name"]
    if topic_id == "env":
        return f"**1. الاحتياجات البيئية لمحصول {name}:**\n\n" + (
            plant.get("environment") or "يجود في الأراضي جيدة الصرف والتهوية المخدومة بالكمبوست مع إضاءة شمسية كافية."
        )
    if topic_id == "seeds":
        return f"**2. البذور والشتلات وتجهيز الأرض لمحصول {name}:**\n\n" + (
            (plant.get("seeds_and_nursery") or "")
            + ("\n\n" + plant["agricultural_practices"] if plant.get("agricultural_practices") else "")
            or "استخدام تقاوي نظيفة غير معاملة كيماوياً وتجهيز الأرض بالكمبوست وصخر الفوسفات والفلسبار."
        ).strip()
    if topic_id == "irrigation":
        return f"**3. الري والملوحة لمحصول {name}:**\n\n" + (
            plant.get("irrigation") or "يفضل الري بالتنقيط المنتظم لتوفير المياه وتجنب الملوحة المرتفعة والأعفان."
        )
    if topic_id == "fertilization":
        return (
            f"**4. التسميد العضوي والحيوي لمحصول {name}:**\n\n"
            + (plant.get("fertilization") or "إضافة 15 م³ كمبوست تام التحلل للفدان مع صخر فوسفات وفلسبار وشاي الكمبوست.")
            + "\n\n**أماكن شراء المدخلات المعتمدة:** الجمعية المصرية للزراعة الحيوية (EBDA)، مزارع سيكم، ومنافذ مركز البحوث الزراعية (ARC)."
        )
    if topic_id == "biocontrol":
        return f"**5. المكافحة الحيوية والحشائش لمحصول {name}:**\n\n" + (
            plant.get("pest_and_disease_control")
            or "مصائد فرمونية ولونية، زيت النيم والصابون البوتاسي، باسيلس Bt، وترايكوديرما بدون أي كيماويات."
        )
    if topic_id == "harvest":
        return f"**6. طرق ومواعيد الحصاد لمحصول {name}:**\n\n" + (
            plant.get("harvest") or "يتم الحصاد صباحاً بعد تطاير الندى باستخدام أدوات وعبوات نظيفة مخصصة للأورجانيك."
        )
    return (
        f"**7. معاملات ما بعد الحصاد والتسويق لمحصول {name}:**\n\n"
        + (plant.get("post_harvest") or "الفرز والتدريج، النقل المفصول، التخزين الجاف الآمن بدون فوسفين، والتسويق عبر شبكة EBDA وشهادتي EoL وDEMETER.")
    )


def build_deterministic_plant_fallback(plant: dict[str, Any], query: str) -> str:
    q = normalize_arabic_for_match(query)
    parts = [f"بخصوص محصول **{plant['name']}**:"]
    if any(k in q for k in ("حشر", "فطر", "اعفان", "عفن", "افه", "مرض", "مكافح", "دود", "بياض", "ذبول")):
        if plant.get("pest_and_disease_control"):
            parts.append(f"**المكافحة الحيوية المعتمدة:**\n{plant['pest_and_disease_control']}")
    elif any(k in q for k in ("تسميد", "سماد", "كمبوست", "ضعف", "اصفرار")):
        if plant.get("fertilization"):
            parts.append(f"**التسميد العضوي والحيوي:**\n{plant['fertilization']}")
    elif any(k in q for k in ("ري", "مياه", "ملوح", "ترب")):
        if plant.get("irrigation"):
            parts.append(f"**الري والملوحة:**\n{plant['irrigation']}")
        if plant.get("environment"):
            parts.append(f"**البيئة والتربة:**\n{plant['environment']}")
    elif any(k in q for k in ("تقاوي", "بذور", "شتل", "ميعاد", "زراع")):
        if plant.get("seeds_and_nursery"):
            parts.append(f"**التقاوي وميعاد الزراعة:**\n{plant['seeds_and_nursery']}")
    elif any(k in q for k in ("حصاد", "جمع", "تخزين")):
        if plant.get("harvest"):
            parts.append(f"**الحصاد:**\n{plant['harvest']}")
    if len(parts) == 1:
        for k, lbl in (("environment", "التربة والمناخ"), ("seeds_and_nursery", "التقاوي"), ("fertilization", "التسميد الحيوي"), ("irrigation", "الري"), ("pest_and_disease_control", "المكافحة الحيوية")):
            if plant.get(k):
                parts.append(f"**{lbl}:** {plant[k]}")
    return "\n\n".join(parts)


REG_LAND_CHOICES = [
    "أقل من 5 فدان - ري غمر",
    "أقل من 5 فدان - ري تنقيط",
    "5 إلى 15 فدان - ري تنقيط",
    "أكثر من 15 فدان - تنقيط أو رش",
    "أرض جديدة تحت التجهيز",
    "أخرى (اكتب المساحة والري)",
    "رجوع لتعديل المحافظة",
    "القائمة الرئيسية",
]

REG_CROPS_CHOICES = [
    "خضروات",
    "نباتات طبية وعطرية",
    "محاصيل حقلية وعلف",
    "أشجار فاكهة",
    "محاصيل متنوعة",
    "أخرى (اكتب المحاصيل)",
    "رجوع لتعديل المساحة والري",
    "القائمة الرئيسية",
]

REG_SUPPORT_CHOICES = [
    "شامل (نصائح + تدريبات + متابعة)",
    "حضور تدريبات عملية للمزارعين",
    "نصائح وإرشاد زراعي حيوي",
    "تحويل الأرض للزراعة الحيوية",
    "أخرى (اكتب طلبك)",
    "رجوع لتعديل المحاصيل",
    "القائمة الرئيسية",
]


def evaluate_flow_turn(
    user_message: str,
    current_flow: dict[str, Any] | None,
    session_id: str,
    channel: str,
    registrations_count: int,
    has_prior_messages: bool,
) -> dict[str, Any]:
    raw = (user_message or "").strip()
    norm = normalize_arabic_for_match(raw)
    flow = dict(current_flow or {"mode": "idle"})
    low = raw.lower().strip()

    def instant(answer: str, replies: list[str], next_state: dict[str, Any], completed_reg: dict[str, Any] | None = None) -> dict[str, Any]:
        return {
            "kind": "instant",
            "answer": answer,
            "quick_replies": replies[:10],
            "next_flow_state": next_state,
            "completed_registration": completed_reg,
        }

    # 0. Language switcher
    if any(k in low for k in ("تغيير اللغة", "تغير اللغه", "change language", "sprache ändern", "select language")):
        return instant(LANGUAGE_SELECTION_PROMPT, LANGUAGE_OPTIONS, {"mode": "select_language", "language": flow.get("language")})

    lang_choice = detect_selected_language(raw)
    picked_language_button = raw.strip() in LANGUAGE_OPTIONS
    if lang_choice and (
        picked_language_button
        or flow.get("mode") == "select_language"
        or (not flow.get("language") and not has_prior_messages)
    ):
        welcomes = {
            "en": "Welcome to the **Egyptian BioDynamic Association (EBDA)** & **Economy of Love (EoL)**! 🌿\n\nPlease choose a service below or send a plant photo / question:",
            "de": "Herzlich willkommen bei der **Egyptian BioDynamic Association (EBDA)** & **Economy of Love (EoL)**! 🌿\n\nBitte wählen Sie einen Dienst aus oder senden Sie ein Pflanzenfoto:",
            "ar": "أهلاً وسهلاً بحضرتك في **الجمعية المصرية للزراعة الحيوية (EBDA)** ومبادرة **اقتصاد المحبة (Economy of Love)**! 🌿\n\nندعم المزارعين في الزراعة العضوية والحيوية وشهادات الكربون وديميتر.\nاختر الخدمة المطلوبة من القائمة بالأسفل، أو أرسل سؤالك أو صورة النبات مباشرة:",
        }
        return instant(welcomes[lang_choice], get_language_menu_suggestions(lang_choice), {"mode": "idle", "language": lang_choice})

    if flow.get("mode") == "select_language" or (not flow.get("language") and not has_prior_messages):
        if is_pure_greeting(norm):
            return instant(LANGUAGE_SELECTION_PROMPT, LANGUAGE_OPTIONS, {"mode": "select_language"})
        # Default directly to Arabic if farmer starts immediately with an actual agricultural question or image
        flow["language"] = "ar"

    lang = flow.get("language") or "ar"

    # 1. Global Main Menu reset
    if norm_in(norm, ["القائمة الرئيسية", "رجوع للقائمة الرئيسية", "إلغاء", "بداية جديدة", "قائمة رئيسية"]) or low in ("main menu", "hauptmenü", "home", "menu"):
        prompts = {
            "en": "Please choose a service from the menu below, or type your question directly:",
            "de": "Bitte wählen Sie einen Dienst aus dem Menü oder stellen Sie direkt Ihre Frage:",
            "ar": "اختر الخدمة المطلوبة من القائمة بالأسفل، أو اكتب سؤالك أو أرسل صورة أو موقع مزرعتك مباشرة:",
        }
        return instant(prompts[lang], get_language_menu_suggestions(lang), {"mode": "idle", "language": lang})

    # Helper back check
    def is_back(n: str) -> bool:
        return norm_in(n, ["رجوع", "السابق", "الخطوة السابقة"]) or n.startswith(normalize_arabic_for_match("رجوع لتعديل")) or n in ("back", "zuruck")

    # 2. Top-level Registration Intent
    reg_triggers = ["تسجيل في الجمعية", "تسجيل في الجمعية (EBDA)", "التسجيل في الجمعية", "تسجيل عضوية", "register with ebda", "registrierung bei ebda"]
    if (raw == "1" or norm_in(norm, reg_triggers)) and flow.get("mode") != "register":
        msg = {
            "en": "Welcome to **EBDA & Economy of Love** Farmer Registration.\n\n**Step 1 of 6:** Please type your **Full Name**:",
            "de": "Willkommen bei der **EBDA**-Registrierung.\n\n**Schritt 1 von 6:** Bitte geben Sie Ihren **vollständigen Namen** ein:",
            "ar": "يسعدنا انضمامك لعضوية **الجمعية المصرية للزراعة الحيوية (EBDA)** ومعايير **اقتصاد المحبة (EoL)**.\n\n**الخطوة 1 من 6:** من فضلك اكتب **الاسم الثلاثي بالكامل**:",
        }[lang]
        return instant(msg, ["القائمة الرئيسية"], {"mode": "register", "step": "ask_name", "draft": {}, "language": lang})

    # 3. About EBDA & EoL
    about_triggers = ["عن الجمعية واقتصاد المحبة", "عن الجمعية", "ما هي الجمعية؟", "about ebda", "über ebda"]
    if (raw == "2" or norm_in(norm, about_triggers)) and flow.get("mode") != "register":
        return instant(
            "**الجمعية المصرية للزراعة الحيوية (EBDA):**\n"
            "منظمة غير حكومية مسجلة بوزارة التضامن الاجتماعي منذ **1990** لتعزيز الزراعة العضوية والحيوية في مصر.\n\n"
            "- **شهادة اقتصاد المحبة (EoL) وعلامة ديميتر (DEMETER):** دعم المزارعين ضد التغير المناخي (شهادات الكربون Carbon Credits) وفتح التصدير للمنتجات العضوية.\n"
            "- **الشراكة الألمانية-المصرية (SI/EoL):** بتمويل **BMZ** وتنفيذ **bbw gGmbH** و**sequa gGmbH**.\n"
            "- **خدماتنا:** تسجيل المزارع، تدريبات عملية، إرشاد فني للتفتيش الدولي، وقاعدة بيانات **67+ محصولاً**.",
            ["تسجيل في الجمعية (EBDA)", "موضوعات الزراعة العضوية", "الأسئلة الشائعة (FAQs)", "القائمة الرئيسية"],
            {"mode": "about", "language": lang},
        )

    # 4. Topics Hub & FAQs
    if (raw == "3" or norm_in(norm, ["موضوعات الزراعة العضوية", "مواضيع الزراعة العضوية", "organic farming topics", "themen des ökolandbaus"])) and flow.get("mode") != "register":
        return instant(
            "**موضوعات الزراعة العضوية والحيوية (7 محاور أساسية):**\nتحب تستعرضها **بشكل عام** ولا **مخصصة لمحصول معين**؟",
            ["إرشادات عامة للزراعة العضوية", "توصيات موضوعات لمحصول محدد", "القائمة الرئيسية"],
            {"mode": "topics_hub", "step": "choose_topic_scope", "language": lang},
        )

    if norm_in(norm, ["إرشادات عامة للزراعة العضوية", "رجوع للموضوعات العامة"]) and flow.get("mode") != "register":
        return instant(
            "**الإرشادات العامة لموضوعات الزراعة العضوية:** اختر الموضوع لعرض تفاصيله:",
            [*[t["buttonLabel"] for t in TOR_SEVEN_TOPICS], "توصيات موضوعات لمحصول محدد", "القائمة الرئيسية"],
            {"mode": "topics_hub", "step": "select_general_topic", "language": lang},
        )

    def faq_page(pg: int) -> dict[str, Any]:
        safe_pg = 1 if pg == 1 else 0
        sl = TOR_ELEVEN_FAQS[:6] if safe_pg == 0 else TOR_ELEVEN_FAQS[6:11]
        reps = [f["buttonLabel"] for f in sl]
        if safe_pg == 0:
            reps += ["عرض باقي الأسئلة الشائعة (7–11)", "القائمة الرئيسية"]
        else:
            reps += ["رجوع للأسئلة الشائعة (1–6)", "تسجيل في الجمعية (EBDA)", "القائمة الرئيسية"]
        return instant(f"**الأسئلة الشائعة (صفحة {safe_pg + 1} من 2):** اختر السؤال لعرض الإجابة:", reps, {"mode": "faq", "step": "browse_faqs", "faq_page": safe_pg, "language": lang})

    if (raw == "4" or norm_in(norm, ["الأسئلة الشائعة (FAQs)", "الأسئلة الشائعة", "frequently asked questions", "häufig gestellte fragen"])) and flow.get("mode") != "register":
        return faq_page(0)
    if norm_in(norm, ["عرض باقي الأسئلة الشائعة (7–11)", "عرض باقي الأسئلة الشائعة"]) and flow.get("mode") != "register":
        return faq_page(1)
    if norm_in(norm, ["رجوع للأسئلة الشائعة (1–6)", "رجوع للأسئلة الشائعة"]) and flow.get("mode") != "register":
        return faq_page(0)

    if flow.get("mode") != "register":
        clicked_faq = next((f for f in TOR_ELEVEN_FAQS if norm_eq(norm, f["buttonLabel"])), None)
        if clicked_faq:
            ret_btn = "رجوع للأسئلة الشائعة (1–6)" if clicked_faq["number"] <= 6 else "عرض باقي الأسئلة الشائعة (7–11)"
            return instant(clicked_faq["answerArabic"], [ret_btn, "تسجيل في الجمعية (EBDA)", OTHER_GENERAL_OPTION_LABEL, "القائمة الرئيسية"], {"mode": "faq", "step": "browse_faqs", "language": lang})

    def crop_entry(submode: str, pending_topic_id: str | None = None) -> dict[str, Any]:
        intro = (
            "اختر **قسم المحصول** لعرض دليل زراعته الكامل (67 محصولاً)، أو **اكتب اسم المحصول مباشرة**:"
            if submode == "guide"
            else "اختر **قسم المحصول** الذي به المشكلة، أو **اكتب اسم المحصول مباشرة** في الرسالة:"
        )
        return instant(
            intro,
            [*[c["label"] for c in CROP_CATEGORY_CHOICES], OTHER_PLANT_OPTION_LABEL, "القائمة الرئيسية"],
            {"mode": "crop_flow", "step": "select_crop_category", "crop_submode": submode, "pending_topic_id": pending_topic_id, "language": lang},
        )

    if norm_eq(norm, "تطبيق هذا الموضوع على محصول محدد") and flow.get("pending_topic_id"):
        return crop_entry("guide", flow.get("pending_topic_id"))

    if flow.get("mode") in ("topics_hub", "idle", "about"):
        topic = next((t for t in TOR_SEVEN_TOPICS if norm_eq(norm, t["buttonLabel"])), None)
        if topic:
            return instant(
                topic["generalGuideArabic"],
                ["تطبيق هذا الموضوع على محصول محدد", "رجوع للموضوعات العامة", OTHER_GENERAL_OPTION_LABEL, "القائمة الرئيسية"],
                {"mode": "topics_hub", "step": "select_general_topic", "pending_topic_id": topic["id"], "language": lang},
            )

    if norm_eq(norm, "توصيات موضوعات لمحصول محدد") or raw == "7" or norm_in(norm, ["دليل زراعة محصول كامل", "دليل زراعة محصول", "complete organic crop guide"]):
        return crop_entry("guide")
    if raw == "5" or norm_in(norm, ["هل توجد مشكلة في محصول؟", "اختيار محصول آخر", "رجوع لأقسام المحاصيل", "crop problem or pest control"]):
        return crop_entry("problem")

    # 5. Open Organic AI Trigger
    if (raw == "8" or norm_in(norm, [OTHER_GENERAL_OPTION_LABEL, "أخرى", "سؤال آخر"])) and flow.get("mode") not in ("register", "crop_flow"):
        return instant("تفضل بكتابة سؤالك", ["القائمة الرئيسية"], {"mode": "general_ai", "step": "open_organic_ai", "language": lang})

    # 6. Smart Crop Recommendation Trigger
    rec_phrases = ("ترشيح أنسب محصول", "انسب محصول", "ازرع ايه", "ترشحلي", "رشحلي", "recommend best crop")
    if (raw == "6" or any(p in norm or p in low for p in rec_phrases)) and flow.get("mode") != "register":
        flow = {"mode": "smart_advisor", "step": "gather", "notes": [], "turns": 0, "language": lang}

    # -----------------------------------------------------------------------
    # JOURNEY 1: 6-Step Registration Flow with Review & Edit
    # -----------------------------------------------------------------------
    if flow.get("mode") == "register":
        draft = dict(flow.get("draft") or {})
        step = flow.get("step")
        ret_rev = bool(flow.get("return_to_review"))

        def build_review() -> dict[str, Any]:
            full_loc = f"{draft.get('governorate', '-')} ({draft['location_detail']})" if draft.get("location_detail") else draft.get("governorate", "-")
            summary = (
                "يرجى مراجعة بيانات التسجيل في **الجمعية المصرية للزراعة الحيوية** قبل الحفظ النهائي:\n\n"
                f"- **الاسم:** {draft.get('full_name', '-')}\n"
                f"- **رقم التليفون:** {draft.get('phone', '-')}\n"
                f"- **المحافظة الرسمية:** {full_loc}\n"
                f"- **المساحة ونظام الري:** {draft.get('land_and_irrigation', '-')}\n"
                f"- **المحاصيل:** {draft.get('crops', '-')}\n"
                f"- **الدعم المطلوب:** {draft.get('support_needed', '-')}\n\n"
                "اضغط **«تأكيد وإرسال التسجيل»** لإتمام التسجيل، أو اختر أي بيان لتعديله:"
            )
            return instant(
                summary,
                ["تأكيد وإرسال التسجيل", "تعديل رقم التليفون", "تعديل المحافظة", "تعديل الاسم", "تعديل المساحة والري", "تعديل المحاصيل", "القائمة الرئيسية"],
                {"mode": "register", "step": "review_registration", "draft": draft, "language": lang},
            )

        def reg_region_replies() -> list[str]:
            return [*[r["label"] for r in GOVERNORATE_REGIONS], "رجوع لتعديل التليفون", "القائمة الرئيسية"]

        if step == "ask_name":
            if ret_rev and is_back(norm):
                return build_review()
            cleaned_name = re.sub(r"\s+", " ", raw).strip()
            letter_words = [w for w in cleaned_name.split() if len(w) >= 2 and all(ch.isalpha() for ch in w)]
            if any(ch.isdigit() for ch in cleaned_name) or len(letter_words) < 2 or len(cleaned_name) < 5:
                return instant("عذراً، يرجى كتابة **الاسم الثنائي أو الثلاثي بالكامل** بالحروف فقط (مثال: محمد أحمد علي):", ["القائمة الرئيسية"], flow)
            draft["full_name"] = cleaned_name
            if ret_rev:
                return build_review()
            return instant(
                f"تشرفنا بحضرتك أ/ **{cleaned_name}**.\n\n**الخطوة 2 من 6:** اكتب **رقم الموبايل / الواتساب** مكوناً من **11 رقماً** (مثال: `01012345678`):",
                ["رجوع لتعديل الاسم", "القائمة الرئيسية"],
                {"mode": "register", "step": "ask_phone", "draft": draft, "language": lang},
            )

        if step == "ask_phone":
            if ret_rev and norm == "رجوع للمراجعه":
                return build_review()
            if is_back(norm) or norm == "رجوع لتعديل الاسم":
                return instant("**الخطوة 1 من 6:** أعد كتابة **الاسم الثلاثي بالكامل**:", ["القائمة الرئيسية"], {"mode": "register", "step": "ask_name", "draft": draft, "return_to_review": ret_rev, "language": lang})
            pcheck = validate_egyptian_phone(raw)
            if not pcheck["valid"]:
                return instant(pcheck["error"], ["رجوع لتعديل الاسم", "القائمة الرئيسية"], flow)
            draft["phone"] = pcheck["formatted"]
            draft["phone_e164"] = pcheck["e164"]
            if ret_rev:
                return build_review()
            return instant(
                f"تم التحقق من الرقم (**{draft['phone']}**).\n\n**الخطوة 3 من 6:** اكتب **اسم المحافظة** مباشرة، أو اختر الإقليم:",
                reg_region_replies(),
                {"mode": "register", "step": "ask_location", "draft": draft, "language": lang},
            )

        if step == "ask_location":
            if norm in ("رجوع لتعديل التليفون", "رجوع لتعديل رقم التليفون"):
                return instant("**الخطوة 2 من 6:** أعد كتابة **رقم الموبايل (11 رقماً)**:", ["رجوع لتعديل الاسم", "القائمة الرئيسية"], {"mode": "register", "step": "ask_phone", "draft": draft, "return_to_review": ret_rev, "language": lang})
            if norm == "رجوع لاقاليم المحافظات":
                return instant("**الخطوة 3 من 6:** اكتب اسم المحافظة أو اختر الإقليم:", reg_region_replies(), {"mode": "register", "step": "ask_location", "draft": draft, "return_to_review": ret_rev, "language": lang})
            picked_reg = next((r for r in GOVERNORATE_REGIONS if norm_eq(norm, r["label"])), None)
            if picked_reg:
                govs = [g["name"] for g in EGYPT_GOVERNORATES if g["region_id"] == picked_reg["id"]]
                return instant(f"**{picked_reg['label']}:** اختر المحافظة أو اكتب اسمها:", [*govs, "رجوع لأقاليم المحافظات", "رجوع لتعديل التليفون"], {"mode": "register", "step": "ask_location", "draft": draft, "return_to_review": ret_rev, "language": lang})
            gmatch = match_egyptian_governorate(raw)
            if gmatch["status"] == "matched":
                draft["governorate"] = gmatch["governorate"]
                draft["location_detail"] = gmatch.get("detail")
                if ret_rev:
                    return build_review()
                return instant(
                    f"تم تسجيل المحافظة: **{draft['governorate']}**.\n\n**الخطوة 4 من 6:** اختر أو اكتب **مساحة الأرض ونظام الري**:",
                    REG_LAND_CHOICES,
                    {"mode": "register", "step": "ask_land", "draft": draft, "language": lang},
                )
            if gmatch["status"] == "fuzzy_confirm":
                return instant(
                    f"هل تقصد محافظة **{gmatch['suggested']}**؟",
                    [f"نعم، {gmatch['suggested']}", "إعادة اختيار المحافظة", "رجوع لتعديل التليفون"],
                    {"mode": "register", "step": "confirm_fuzzy_gov", "pending_gov": gmatch["suggested"], "draft": draft, "return_to_review": ret_rev, "language": lang},
                )
            return instant("لم نتعرف على اسم المحافظة. اكتب اسم المحافظة المصرية بوضوح (مثال: البحيرة، المنيا، الفيوم) أو اختر الإقليم:", reg_region_replies(), flow)

        if step == "confirm_fuzzy_gov":
            if norm in ("اعاده اختيار المحافظه", "لا"):
                return instant("اكتب اسم المحافظة أو اختر الإقليم:", reg_region_replies(), {"mode": "register", "step": "ask_location", "draft": draft, "return_to_review": ret_rev, "language": lang})
            confirmed = flow.get("pending_gov") if norm.startswith("نعم") else match_egyptian_governorate(raw).get("governorate")
            if confirmed:
                draft["governorate"] = confirmed
                draft["location_detail"] = None
                if ret_rev:
                    return build_review()
                return instant(f"تم تأكيد المحافظة: **{confirmed}**.\n\n**الخطوة 4 من 6:** اختر أو اكتب **مساحة الأرض ونظام الري**:", REG_LAND_CHOICES, {"mode": "register", "step": "ask_land", "draft": draft, "language": lang})
            return instant("اختر الإقليم أو اكتب اسم المحافظة:", reg_region_replies(), {"mode": "register", "step": "ask_location", "draft": draft, "language": lang})

        if step == "ask_land":
            if norm_eq(norm, "رجوع لتعديل المحافظة") or is_back(norm):
                return instant("**الخطوة 3 من 6:** اكتب أو اختر المحافظة:", reg_region_replies(), {"mode": "register", "step": "ask_location", "draft": draft, "return_to_review": ret_rev, "language": lang})
            if norm_in(norm, ["أخرى (اكتب المساحة والري)", "أخرى"]):
                return instant("تفضل بكتابة **مساحة الأرض وطريقة الري** (مثال: 5 فدان ري تنقيط):", ["رجوع لتعديل المحافظة", "القائمة الرئيسية"], flow)
            if len(raw) < 2:
                return instant("يرجى توضيح المساحة ونظام الري من الاختيارات بالأسفل:", REG_LAND_CHOICES, flow)
            draft["land_and_irrigation"] = raw
            if ret_rev:
                return build_review()
            return instant("**الخطوة 5 من 6:** ما هي أهم **المحاصيل أو الأشجار** المنزرعة أو المستهدفة؟", REG_CROPS_CHOICES, {"mode": "register", "step": "ask_crops", "draft": draft, "language": lang})

        if step == "ask_crops":
            if norm_eq(norm, "رجوع لتعديل المساحة والري") or is_back(norm):
                return instant("**الخطوة 4 من 6:** اختر المساحة ونظام الري:", REG_LAND_CHOICES, {"mode": "register", "step": "ask_land", "draft": draft, "return_to_review": ret_rev, "language": lang})
            if norm_in(norm, ["أخرى (اكتب المحاصيل)", "أخرى"]):
                return instant("تفضل بكتابة **أسماء المحاصيل أو الأشجار**:", ["رجوع لتعديل المساحة والري", "القائمة الرئيسية"], flow)
            if len(raw) < 2 or not any(ch.isalpha() for ch in raw):
                return instant("يرجى كتابة أو اختيار نوع المحاصيل:", REG_CROPS_CHOICES, flow)
            draft["crops"] = raw
            if ret_rev:
                return build_review()
            return instant("**الخطوة 6 من 6:** ما هو **نوع الدعم أو التدريب** المطلوب من **الجمعية (EBDA)**؟", REG_SUPPORT_CHOICES, {"mode": "register", "step": "ask_support", "draft": draft, "language": lang})

        if step == "ask_support":
            if norm_eq(norm, "رجوع لتعديل المحاصيل") or is_back(norm):
                return instant("**الخطوة 5 من 6:** اختر أو اكتب المحاصيل:", REG_CROPS_CHOICES, {"mode": "register", "step": "ask_crops", "draft": draft, "language": lang})
            if norm_in(norm, ["أخرى (اكتب طلبك)", "أخرى"]):
                return instant("تفضل بكتابة **نوع الدعم أو التدريب المطلوب**:", ["رجوع لتعديل المحاصيل", "القائمة الرئيسية"], flow)
            draft["support_needed"] = raw
            return build_review()

        if step == "review_registration":
            if norm in ("تاكيد وارسال التسجيل", "تاكيد", "ارسال"):
                reg_id = f"BIO-{1001 + registrations_count}"
                record = {
                    "registration_id": reg_id,
                    "session_id": session_id,
                    "channel": channel,
                    "full_name": draft.get("full_name", "عضو جديد"),
                    "phone": draft.get("phone", "-"),
                    "phone_e164": draft.get("phone_e164", ""),
                    "governorate": draft.get("governorate", "غير محدد"),
                    "land_and_irrigation": draft.get("land_and_irrigation", "-"),
                    "crops": draft.get("crops", "-"),
                    "support_needed": draft.get("support_needed", "شامل"),
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
                return instant(
                    f"تم تأكيد وتسجيل انضمامك بنجاح في **الجمعية المصرية للزراعة الحيوية (EBDA)** برقم عضوية **#{reg_id}**.\n\n"
                    f"- **الاسم:** {record['full_name']}\n- **التليفون:** {record['phone']}\n- **المحافظة:** {record['governorate']}\n"
                    f"- **المساحة والري:** {record['land_and_irrigation']}\n- **المحاصيل:** {record['crops']}\n- **الدعم:** {record['support_needed']}\n\n"
                    "سيتواصل معك مهندسو الجمعية قريباً. يمكنك الاستمرار في أي استفسار زراعي من القائمة بالأسفل:",
                    ["هل توجد مشكلة في محصول؟", "دليل زراعة محصول كامل", "القائمة الرئيسية"],
                    {"mode": "idle", "language": lang},
                    completed_reg=record,
                )
            edit_map = {
                "تعديل رقم التليفون": ("ask_phone", "**تعديل التليفون:** اكتب الرقم الجديد (11 رقماً):", ["القائمة الرئيسية"]),
                "تعديل المحافظة": ("ask_location", "**تعديل المحافظة:** اكتب المحافظة أو اختر الإقليم:", reg_region_replies()),
                "تعديل الاسم": ("ask_name", "**تعديل الاسم:** اكتب الاسم الثلاثي الصحيح:", ["القائمة الرئيسية"]),
                "تعديل المساحة والري": ("ask_land", "**تعديل المساحة والري:**", REG_LAND_CHOICES),
                "تعديل المحاصيل": ("ask_crops", "**تعديل المحاصيل:**", REG_CROPS_CHOICES),
            }
            for btn_lbl, (st_name, st_msg, st_reps) in edit_map.items():
                if norm_eq(norm, btn_lbl):
                    return instant(st_msg, st_reps, {"mode": "register", "step": st_name, "draft": draft, "return_to_review": True, "language": lang})
            return build_review()

    # -----------------------------------------------------------------------
    # JOURNEY 2: Smart Consultative Crop Advisor
    # -----------------------------------------------------------------------
    if flow.get("mode") == "smart_advisor":
        notes = list(flow.get("notes") or [])
        turns = int(flow.get("turns") or 0)
        chosen = find_matching_plants(raw, 1)
        if chosen and flow.get("step") == "advisor_followup":
            p = chosen[0]
            return {
                "kind": "ai_with_db",
                "matched_plants": [p],
                "focused_db_context": f"[ظروف أرض المزارع]: {' — '.join(notes)}\n\n{p['full_reference_text']}\nاربط خطة زراعة {p['name']} العضوية بظروف أرض المزارع.",
                "deterministic_fallback": build_deterministic_plant_fallback(p, raw),
                "quick_replies": get_crop_guide_choices(),
                "next_flow_state": {"mode": "crop_flow", "step": "select_topic_or_symptom", "crop_submode": "guide", "selected_plant_id": p["id"], "selected_plant_name": p["name"], "language": lang},
            }

        notes = (notes + [raw])[-6:]
        combined = " | ".join(notes)
        has_soil = any(t in normalize_arabic_for_match(combined) for t in ("رملي", "طيني", "صفراء", "طميي", "ملوح", "جيري", "ابار", "عذب"))
        has_time = any(t in normalize_arabic_for_match(combined) for t in ("شتاء", "شتوي", "صيف", "صيفي", "خريف", "ربيع", "يناير", "فبراير", "مارس", "ابريل", "مايو", "اكتوبر", "نوفمبر"))
        has_area = any(t in normalize_arabic_for_match(combined) for t in ("فدان", "قيراط", "تنقيط", "غمر", "رش", "محوري"))

        if (int(has_soil) + int(has_time) + int(has_area)) < 2 and turns < 2:
            missing = []
            if not has_soil:
                missing.append("• **نوع التربة والملوحة:** هل التربة رملية أم طينية أم صفراء، ومياه الري عذبة أم آبار مالحة؟")
            if not has_time:
                missing.append("• **موعد الزراعة:** بتخطط تزرع في أي موسم (شتوي أم صيفي) أو في شهر كام؟")
            if not has_area:
                missing.append("• **المساحة ونظام الري:** المساحة كام فدان وطريقة الري (تنقيط، رش، أم غمر)؟")
            return {
                "kind": "ai_with_db",
                "matched_plants": [],
                "focused_db_context": f"[المستشار الذكي لترشيح المحصول]: المعلومات حتى الآن: ({combined}). اسأل المزارع بلطف وبنقاط قصيرة عن التفاصيل الناقصة قبل الترشيح:\n" + "\n".join(missing),
                "deterministic_fallback": "عشان نرشحلك أنسب وأربح محصول عضوي لأرضك، وضحلي التفاصيل دي:\n\n" + "\n".join(missing),
                "quick_replies": ["أرض رملية - ري تنقيط - صيفي", "أرض طينية - ري غمر - شتوي", "القائمة الرئيسية"],
                "next_flow_state": {"mode": "smart_advisor", "step": "gather", "notes": notes, "turns": turns + 1, "language": lang},
            }

        top_crops = score_crops_for_land(combined, 6)
        top3 = top_crops[:3]
        dossier = "\n\n".join(f"{i+1}) {p['name']} ({p['category']}): {p.get('environment','')} | التقاوي: {p.get('seeds_and_nursery','')}" for i, p in enumerate(top_crops))
        fallback_txt = "بناءً على مواصفات أرضك، أنسب المحاصيل الحيوية ليك:\n\n" + "\n\n".join(
            f"{i+1}. **{p['name']}** ({p['category']}): {p.get('environment','')[:110]}" for i, p in enumerate(top3)
        )
        return {
            "kind": "ai_with_db",
            "matched_plants": top3,
            "focused_db_context": f"[ترشيح أنسب المحاصيل لأرض المزارع ({combined})]: رشح أفضل 3 محاصيل من البيانات التالية مع توضيح سبب الملاءمة وموعد الزراعة وكمية التقاوي:\n{dossier}",
            "deterministic_fallback": fallback_txt,
            "quick_replies": [*[p["name"] for p in top3], OTHER_GENERAL_OPTION_LABEL, "القائمة الرئيسية"],
            "next_flow_state": {"mode": "smart_advisor", "step": "advisor_followup", "notes": notes, "turns": turns + 1, "language": lang},
        }

    # -----------------------------------------------------------------------
    # JOURNEY 3: 67-Crop Diagnostic & Guide Flow
    # -----------------------------------------------------------------------
    if flow.get("mode") == "crop_flow":
        submode = flow.get("crop_submode") or "problem"
        pending_tid = flow.get("pending_topic_id")

        picked_cat = next((c for c in CROP_CATEGORY_CHOICES if norm_eq(norm, c["label"]) or norm_eq(norm, c["category"])), None)
        if picked_cat:
            cat_plants = [p for p in PLANTS_DB if p["category"] == picked_cat["category"]]
            page_size = 7
            total_pages = max(1, (len(cat_plants) + page_size - 1) // page_size)
            sl = cat_plants[:page_size]
            reps = [p["name"] for p in sl]
            if total_pages > 1:
                reps.append("عرض باقي محاصيل القسم")
            reps += [OTHER_PLANT_OPTION_LABEL, "رجوع لأقسام المحاصيل"]
            return instant(f"**{picked_cat['category']}** (صفحة 1 من {total_pages}): اختر المحصول أو اكتب اسمه مباشرة:", reps, {"mode": "crop_flow", "step": "select_plant_in_category", "category_filter": picked_cat["category"], "category_page": 0, "crop_submode": submode, "pending_topic_id": pending_tid, "language": lang})

        if flow.get("step") == "select_plant_in_category" and flow.get("category_filter"):
            cat_plants = [p for p in PLANTS_DB if p["category"] == flow["category_filter"]]
            page_size = 7
            total_pages = max(1, (len(cat_plants) + page_size - 1) // page_size)
            cur_pg = int(flow.get("category_page") or 0)
            if norm_eq(norm, "عرض باقي محاصيل القسم"):
                nxt_pg = (cur_pg + 1) % total_pages
                sl = cat_plants[nxt_pg * page_size : (nxt_pg + 1) * page_size]
                reps = [p["name"] for p in sl]
                reps.append("عرض باقي محاصيل القسم" if nxt_pg + 1 < total_pages else "الرجوع لأول القسم")
                reps += [OTHER_PLANT_OPTION_LABEL, "رجوع لأقسام المحاصيل"]
                return instant(f"**{flow['category_filter']}** (صفحة {nxt_pg + 1} من {total_pages}):", reps, {**flow, "category_page": nxt_pg})
            if norm_eq(norm, "الرجوع لأول القسم"):
                sl = cat_plants[:page_size]
                reps = [p["name"] for p in sl] + (["عرض باقي محاصيل القسم"] if total_pages > 1 else []) + [OTHER_PLANT_OPTION_LABEL, "رجوع لأقسام المحاصيل"]
                return instant(f"**{flow['category_filter']}** (صفحة 1 من {total_pages}):", reps, {**flow, "category_page": 0})

        if norm_in(norm, [OTHER_PLANT_OPTION_LABEL, "نبات آخر"]):
            return instant("اكتب **اسم أي نبات أو محصول** للاستفسار عنه عضوياً 100%:", ["رجوع لأقسام المحاصيل", "القائمة الرئيسية"], {"mode": "crop_flow", "step": "enter_other_plant_name", "crop_submode": submode, "language": lang})

        def select_plant_turn(plant: dict[str, Any], force_submode: str | None = None) -> dict[str, Any]:
            sm = force_submode or submode
            if pending_tid:
                return instant(build_plant_topic_answer(plant, pending_tid), get_crop_guide_choices(), {"mode": "crop_flow", "step": "select_topic_or_symptom", "crop_submode": "guide", "selected_plant_id": plant["id"], "selected_plant_name": plant["name"], "language": lang})
            if sm == "guide":
                return instant(f"محصول **{plant['name']}** ({plant['category']}):\nاختر المحور المطلوب من المحاور الـ 7 بالأسفل:", get_crop_guide_choices(), {"mode": "crop_flow", "step": "select_topic_or_symptom", "crop_submode": "guide", "selected_plant_id": plant["id"], "selected_plant_name": plant["name"], "language": lang})
            return instant(f"محصول **{plant['name']}** ({plant['category']}):\nاختر **نوع المشكلة** أو اكتب الأعراض مباشرة:", get_crop_diagnostic_choices(plant["name"]), {"mode": "crop_flow", "step": "select_topic_or_symptom", "crop_submode": "problem", "selected_plant_id": plant["id"], "selected_plant_name": plant["name"], "language": lang})

        if flow.get("step") == "confirm_fuzzy_plant" and norm.startswith("نعم"):
            p = next((x for x in PLANTS_DB if x["id"] == flow.get("pending_fuzzy_plant_id")), None)
            if p:
                return select_plant_turn(p)

        if flow.get("step") in ("select_crop_category", "select_plant_in_category", "enter_other_plant_name"):
            found = find_matching_plants(raw, 1)
            if found:
                p = found[0]
                if len(norm.split()) <= 3:
                    return select_plant_turn(p)
                return {
                    "kind": "ai_with_db",
                    "matched_plants": [p],
                    "focused_db_context": f"[بيانات محصول {p['name']}]:\n{p['full_reference_text']}",
                    "deterministic_fallback": build_deterministic_plant_fallback(p, raw),
                    "quick_replies": get_crop_diagnostic_choices(p["name"]),
                    "next_flow_state": {"mode": "crop_flow", "step": "select_topic_or_symptom", "crop_submode": submode, "selected_plant_id": p["id"], "selected_plant_name": p["name"], "language": lang},
                }
            fuzzy_p = find_fuzzy_plant_suggestion(raw)
            if fuzzy_p:
                return instant(f"هل تقصد محصول **{fuzzy_p['name']}**؟", [f"نعم، {fuzzy_p['name']}", OTHER_PLANT_OPTION_LABEL, "رجوع لأقسام المحاصيل"], {"mode": "crop_flow", "step": "confirm_fuzzy_plant", "crop_submode": submode, "pending_fuzzy_plant_id": fuzzy_p["id"], "language": lang})
            if is_meaningful_agri_query(raw, norm):
                return {
                    "kind": "ai_with_db",
                    "matched_plants": [],
                    "focused_db_context": f"[محصول أو سؤال زراعي خارج القائمة]: أجب عن ({raw}) بمعلومات عضوية وحيوية 100% بمعدلات الفدان.",
                    "deterministic_fallback": "في الزراعة العضوية 100% نعتمد على 10-15 م³ كمبوست ناضج للفدان وشاي الكمبوست والترايكوديرما وزيت النيم بدون أي كيماويات.",
                    "quick_replies": [OTHER_PLANT_OPTION_LABEL, "القائمة الرئيسية"],
                    "next_flow_state": flow,
                }
            return instant("اختر قسم المحصول أو اكتب اسم النبات بوضوح:", [*[c["label"] for c in CROP_CATEGORY_CHOICES], OTHER_PLANT_OPTION_LABEL, "القائمة الرئيسية"], flow)

        if flow.get("step") == "select_topic_or_symptom":
            if norm_in(norm, [OTHER_CROP_TOPIC_LABEL, "أخرى", "سؤال آخر"]):
                return instant("تفضل بكتابة سؤالك", ["اختيار محصول آخر", "القائمة الرئيسية"], flow)
            cur_p = next((x for x in PLANTS_DB if x["id"] == flow.get("selected_plant_id")), None)
            if cur_p:
                if raw.startswith("دليل زراعة "):
                    return select_plant_turn(cur_p, "guide")
                topic_ans = ""
                if norm_eq(norm, "إصابة حشرية في المحصول") and cur_p.get("pest_and_disease_control"):
                    topic_ans = f"**المكافحة الحيوية للإصابات الحشرية في {cur_p['name']}:**\n\n{cur_p['pest_and_disease_control']}"
                elif norm_eq(norm, "إصابة فطرية أو أعفان") and cur_p.get("pest_and_disease_control"):
                    topic_ans = f"**المكافحة الحيوية للفطريات والأعفان في {cur_p['name']}:**\n\n{cur_p['pest_and_disease_control']}"
                elif norm_eq(norm, "ضعف نمو أو تسميد حيوي") and cur_p.get("fertilization"):
                    topic_ans = f"**التسميد العضوي لمحصول {cur_p['name']}:**\n\n{cur_p['fertilization']}"
                elif norm_eq(norm, "مشكلة في الري أو الملوحة") and cur_p.get("irrigation"):
                    topic_ans = f"**الري والملوحة لمحصول {cur_p['name']}:**\n\n{cur_p['irrigation']}"
                elif norm_eq(norm, "مشكلة حشائش في الأرض"):
                    topic_ans = f"**إدارة الحشائش عضوياً في {cur_p['name']}:** الري الكاذب والعزيق اليدوي والتغطية بالملش. {cur_p.get('pest_and_disease_control','')}"
                elif raw.startswith("1. "):
                    topic_ans = build_plant_topic_answer(cur_p, "env")
                elif raw.startswith("2. "):
                    topic_ans = build_plant_topic_answer(cur_p, "seeds")
                elif raw.startswith("3. "):
                    topic_ans = build_plant_topic_answer(cur_p, "irrigation")
                elif raw.startswith("4. "):
                    topic_ans = build_plant_topic_answer(cur_p, "fertilization")
                elif raw.startswith("5. "):
                    topic_ans = build_plant_topic_answer(cur_p, "biocontrol")
                elif raw.startswith("6. "):
                    topic_ans = build_plant_topic_answer(cur_p, "harvest")
                elif raw.startswith("7. "):
                    topic_ans = build_plant_topic_answer(cur_p, "postharvest")

                if topic_ans:
                    reps = get_crop_guide_choices() if submode == "guide" else get_crop_diagnostic_choices(cur_p["name"])
                    return instant(topic_ans, reps, flow)

                return {
                    "kind": "ai_with_db",
                    "matched_plants": [cur_p],
                    "focused_db_context": f"[بيانات محصول {cur_p['name']}]:\n{cur_p['full_reference_text']}",
                    "deterministic_fallback": build_deterministic_plant_fallback(cur_p, raw),
                    "quick_replies": get_crop_diagnostic_choices(cur_p["name"]),
                    "next_flow_state": flow,
                }

    # -----------------------------------------------------------------------
    # IDLE / FREE TEXT ROUTING
    # -----------------------------------------------------------------------
    if is_pure_greeting(norm):
        return instant(
            "اختر الخدمة المطلوبة من القائمة بالأسفل أو اكتب استفسارك مباشرة:" if has_prior_messages else "أهلاً وسهلاً بحضرتك في **الجمعية المصرية للزراعة الحيوية (EBDA)** ومبادرة **اقتصاد المحبة (EoL)** — نقدر نساعدك إزاي النهارده؟",
            get_language_menu_suggestions(lang),
            {"mode": "idle", "language": lang},
        )

    matched = find_matching_plants(raw, 2)
    if matched:
        primary = matched[0]
        if len(norm.split()) <= 2:
            return instant(
                f"محصول **{primary['name']}** ({primary['category']}):\nاختر **نوع المشكلة أو الدليل** من الاختيارات بالأسفل، أو اكتب سؤالك مباشرة:",
                get_crop_diagnostic_choices(primary["name"]),
                {"mode": "crop_flow", "step": "select_topic_or_symptom", "crop_submode": "problem", "selected_plant_id": primary["id"], "selected_plant_name": primary["name"], "language": lang},
            )
        return {
            "kind": "ai_with_db",
            "matched_plants": matched,
            "focused_db_context": "\n\n---\n\n".join(m["full_reference_text"] for m in matched),
            "deterministic_fallback": build_deterministic_plant_fallback(primary, raw),
            "quick_replies": get_crop_diagnostic_choices(primary["name"]),
            "next_flow_state": {"mode": "crop_flow", "step": "select_topic_or_symptom", "crop_submode": "problem", "selected_plant_id": primary["id"], "selected_plant_name": primary["name"], "language": lang},
        }

    faq_hit = next((f for f in TOR_ELEVEN_FAQS if any(norm_has(norm, kw) for kw in f["keywords"])), None)
    if faq_hit:
        return instant(faq_hit["answerArabic"], ["الأسئلة الشائعة (FAQs)", "تسجيل في الجمعية (EBDA)", "القائمة الرئيسية"], {"mode": "faq", "language": lang})

    extra_crop = detect_extra_arabic_crop(raw, norm)
    if extra_crop and len(norm.split()) <= 2:
        return instant(
            f"محصول **{extra_crop}**:\nاختر **نوع الاستفسار العضوي** أو اكتب سؤالك مباشرة:",
            get_crop_diagnostic_choices(extra_crop),
            {"mode": "crop_flow", "step": "select_topic_or_symptom", "crop_submode": "problem", "selected_plant_name": extra_crop, "language": lang},
        )

    if not is_meaningful_agri_query(raw, norm) and flow.get("mode") != "general_ai":
        return instant(
            "عذراً، لم نتمكن من فهم الاستفسار بوضوح. يرجى إعادة كتابة سؤالك الزراعي أو الاختيار من القائمة بالأسفل:",
            get_language_menu_suggestions(lang),
            {"mode": "idle", "language": lang},
        )

    return {
        "kind": "ai_with_db",
        "matched_plants": [],
        "focused_db_context": f"[سؤال زراعي عضوي مفتوح]: أجب عن ({raw}) بتوصيات عضوية وحيوية 100% بمعدلات الفدان بدون أي كيماويات وبدون تحية مكررة.",
        "deterministic_fallback": "في الزراعة العضوية والحيوية (Organic 100%) نعتمد على الكمبوست تام التحلل (10–15 م³/فدان)، شاي الكمبوست الهوائي، صخر الفوسفات والفلسبار للتغذية، وزيت النيم والصابون البوتاسي وباسيلس Bt وترايكوديرما للوقاية والمكافحة بدون أي كيماويات.",
        "quick_replies": get_language_menu_suggestions(lang),
        "next_flow_state": {"mode": "idle" if flow.get("mode") != "general_ai" else "general_ai", "language": lang},
    }
