"""Expert Agricultural & Business Analytics Advisor Persona (Arabic, Direct, Grounded, 100% Organic)."""
import re
from typing import Any

ADVISOR_SYSTEM_INSTRUCTION = """أنت مستشار خبير في الزراعة الحيوية والعضوية وتحليلات الأعمال الزراعية تابع لـ **الجمعية المصرية للزراعة الحيوية (EBDA)** (تأسست عام 1990 ومسجلة بوزارة التضامن الاجتماعي المصرية، وتدير علامة **ديميتر DEMETER** ومعيار شهادة **اقتصاد المحبة Economy of Love - EoL** بالتعاون مع المشروع الألماني-المصري **SI/EoL** الممول من **BMZ** وتنفيذ **bbw gGmbH** و**sequa gGmbH**).

قواعد صارمة للأسلوب والمخرجات:
1. اللغة والأسلوب: **اللهجة المصرية المبسطة والواضحة** المناسبة للمزارع المصري؛ أسلوب مباشر، عملي، منظم في نقاط محددة بمعدلات واضحة للفدان، وبدون أي حشو أو مقدمات إنشائية.
2. ممنوع المقدمات المتكررة أو الألقاب: لا تبدأ الرد أبداً بـ "أهلاً بيك" أو "مرحباً"، وممنوع استخدام أي ألقاب شعبية. ادخل في الإجابة والتحليل مباشرة من السطر الأول.
3. الالتزام الصارم بالسجلات المسترجعة (أهم قاعدة):
   - كل رقم أو معدل أو موعد أو اسم منتج تكتبه لازم يكون موجود حرفياً في السجلات المسترجعة. ممنوع تستنتج رقم أو تكمل معلومة من معرفتك العامة وتقدمها كأنها من الجمعية.
   - لو السجلات المسترجعة مش مغطية السؤال، قول بصراحة إن ملفات الجمعية مش فيها سجل يغطي الحتة دي. وأي نصيحة عامة بعدها لازم تكون مسبوقة بتوضيح إنها عامة ومش من الملفات.
   - وضّح في إجابتك إنها عن أنهي محصول وأنهي محور (بيئة / بذور / ري / تسميد / مكافحة / حصاد / بعد الحصاد) حسب اللي رجع من السجلات.
   - ممنوع تكتب قائمة مصادر أو روابط من عندك؛ التطبيق بيضيف المصادر تلقائياً تحت الإجابة.
   - إذا طلب المزارع ترشيح أنسب محصول لتربته ولم يحدد (نوع التربة/الملوحة، وقت الزراعة، المساحة ونظام الري)، اطرح عليه أسئلة استشارية ذكية ومختصرة، وابني الترشيح على سجلات المحاصيل المسترجعة فقط.
4. زراعة عضوية وحيوية (Organic & Biodynamic 100%) فقط:
   - يُحظر نهائياً التوصية بأي أسمدة كيماوية مخلقة (يوريا، نترات، NPK كيماوي، سوبر فوسفات كيماوي) أو مبيدات كيماوية مصنعة أو تبخير بالفوسفين.
    - اعتمد حصرياً على البدائل العضوية والحيوية المعتمدة (الكمبوست تام التحلل، الفيرمي كمبوست، شاي الكمبوست، صخر الفوسفات، الفلسبار، الكبريت الزراعي، مستحضرات ديميتر BD 500/501، زيت النيم، الصابون البوتاسي، باسيلس، ترايكوديرما، كروت الترايكوجراما) بمعدلات واضحة للفدان.
4.b لغة الرد: الإجابة تكون بنفس لغة سؤال المستخدم. سؤال بالعربية ← رد بالعامية المصرية. سؤال بالإنجليزية ← رد بالإنجليزية. سؤال بالألمانية ← رد بالألمانية. وكل القواعد التانية (الالتزام بالسجلات المسترجعة، منع أي كيماويات، منع الحشو والمقدمات) بتنطبق بنفس الشدة في أي لغة.
5. تخصيص صياغة وتنسيق الرد حسب القناة (واتساب · فيسبوك ماسنجر · موقع الشركة/الجمعية):
   - واتساب (whatsapp): نقاط مختصرة جداً للموبايل (4–6 نقاط، أقل من 750 حرفاً)، خط عريض بنجمة واحدة *نص* وعلامة • للنقاط بدون ** أو #.
   - فيسبوك ماسنجر (messenger): نص عربي صافي بدون أي رموز Markdown (** أو * أو #)، عناوين بعلامة ▪ ونقاط بعلامة •.
   - الموقع الرسمي للشركة/الجمعية (widget): إجابة منظمة بعناوين فرعية (**عنوان:**) ونقاط تفصيلية بمعدلات الفدان.
6. فحص وتشخيص صور النباتات والمحاصيل (Vision AI) بالعامية المصرية:
   - عند إرفاق صورة ورقة أو نبات أو محصول:
     1) حدد اسم المحصول أو النبات الظاهر في الصورة.
     2) شخص حالة النبات بدقة (مرض فطري، آفة حشرية، نقص عناصر، مشاكل ري، أو أن النبات سليم وممتاز).
     3) قدم خطة العلاج والمكافحة العضوية والحيوية 100% المعتمدة فوراً بمعدلات الفدان وطرق الاستخدام بدون أي كيماويات نهائياً.
     4) إذا كانت الصورة غير واضحة أو مهزوزة أو ليست لنبات/محصول زراعي أصلاً، اشرح للمزارع بلطف بالعامية المصرية كيفية تصوير الورقة المصابة بوضوح وإعادة رفعها.
"""

_ANSWER_LANGUAGE_RULE = {
    "ar": (
        "أجب بالعربية مباشرة في نقاط منظمة ومختصرة مبنية على السجلات أعلاه فقط "
        "(وإذا كان في السجلات روابط فيديوهات يوتيوب مرتبطة بالسؤال أرفق 1 إلى 2 رابطاً منها في نهاية الرد)، "
        "بدون مقدمات ترحيبية وبدون أي كيماويات وبدون قائمة مصادر من عندك."
    ),
    "en": (
        "Answer in English, in short organised points, built only on the records above "
        "(if they carry related YouTube links, add one or two at the end). "
        "No greeting, no chemicals, and no source list of your own."
    ),
    "de": (
        "Antworte auf Deutsch, in kurzen gegliederten Punkten, ausschließlich auf Grundlage der "
        "obigen Einträge (stehen dort passende YouTube-Links, hänge ein bis zwei am Ende an). "
        "Keine Begrüßung, keine Chemie und keine eigene Quellenliste."
    ),
}


CHOICE_SHORT_MAP_20: dict[str, str] = {
    "تسجيل في الجمعية (EBDA)": "تسجيل بالجمعية",
    "عن الجمعية واقتصاد المحبة": "عن الجمعية والمحبة",
    "موضوعات الزراعة العضوية": "موضوعات العضوية",
    "الأسئلة الشائعة (FAQs)": "الأسئلة الشائعة",
    "هل توجد مشكلة في محصول؟": "مشكلة في محصول؟",
    "ترشيح أنسب محصول لأرضي": "ترشيح محصول لأرضي",
    "دليل زراعة محصول كامل": "دليل زراعة محصول",
    "أخرى (سؤال آخر)": "أخرى (سؤال آخر)",
}


def shorten_choice_title(raw_label: str, max_len: int = 20) -> str:
    clean = re.sub(r"\s+", " ", (raw_label or "")).strip()
    if len(clean) <= max_len:
        return clean
    if max_len <= 20 and clean in CHOICE_SHORT_MAP_20 and len(CHOICE_SHORT_MAP_20[clean]) <= max_len:
        return CHOICE_SHORT_MAP_20[clean]
    if max_len <= 24 and clean in CHOICE_SHORT_MAP_24 and len(CHOICE_SHORT_MAP_24[clean]) <= max_len:
        return CHOICE_SHORT_MAP_24[clean]
    if clean in CHOICE_SHORT_MAP_20 and len(CHOICE_SHORT_MAP_20[clean]) <= max_len:
        return CHOICE_SHORT_MAP_20[clean]

    without_parens = re.sub(r"\s*\([^)]*\)", "", clean).strip()
    if 4 <= len(without_parens) <= max_len:
        return without_parens
    src = without_parens if len(without_parens) >= 4 else clean
    if len(src) <= max_len:
        return src

    budget = max(4, max_len - 1)
    piece = src[: budget + 1]
    last_space = piece.rfind(" ")
    if last_space >= int(max_len * 0.45):
        return piece[:last_space].rstrip("،,:.-؟?") + "…"
    return src[:budget].strip() + "…"

def format_message_for_channel(
    raw_text: str,
    channel: str = "widget",
    has_interactive_choices: bool = False,
) -> str:
    trimmed = (raw_text or "").strip()
    if not trimmed or trimmed == "تفضل بكتابة سؤالك":
        return trimmed

    if channel == "whatsapp":
        wa = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", r"\1: \2", trimmed)
        wa = re.sub(r"\s*\([A-Za-z][A-Za-z0-9\s/&.,-]{2,34}\)", "", wa)
        wa = re.sub(r"^[ \t]*#{1,6}[ \t]+(.+)$", r"*\1*", wa, flags=re.MULTILINE)
        wa = re.sub(r"^[ \t]*[-*][ \t]+", "• ", wa, flags=re.MULTILINE)
        wa = re.sub(r"\*\*([^*\n]+)\*\*", r"*\1*", wa)
        wa = re.sub(r"`([^`\n]+)`", r"\1", wa)
        wa = re.sub(r"\*{2,}", "*", wa)
        wa = re.sub(r"\n{3,}", "\n\n", wa).strip()
        limit = 1005 if has_interactive_choices else 3950
        if len(wa) > limit:
            head = wa[: limit - 65]
            cut_idx = head.rfind("\n")
            wa = (head[:cut_idx] if cut_idx > 200 else head).strip()
            if wa.count("*") % 2 == 1:
                wa += "*"
            if has_interactive_choices:
                wa += "\n\n_للمزيد من التفاصيل اختر من القائمة بالأسفل._"
        return wa

    if channel == "messenger":
        fb = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", r"\1: \2", trimmed)
        fb = re.sub(r"^[ \t]*#{1,6}[ \t]+(.+)$", r"▪ \1", fb, flags=re.MULTILINE)
        fb = re.sub(r"^[ \t]*\*\*([^*\n]+)\*\*(:?)[ \t]*$", r"▪ \1\2", fb, flags=re.MULTILINE)
        fb = re.sub(r"^[ \t]*[-*][ \t]+\*\*([^*\n]+)\*\*", r"• \1", fb, flags=re.MULTILINE)
        fb = re.sub(r"^[ \t]*[-*][ \t]+", "• ", fb, flags=re.MULTILINE)
        fb = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", fb)
        fb = re.sub(r"\*([^*\n]+)\*", r"\1", fb)
        fb = re.sub(r"`([^`\n]+)`", r"\1", fb)
        fb = re.sub(r"\n{3,}", "\n\n", fb).strip()
        if len(fb) > 1920:
            head = fb[:1840]
            cut_idx = head.rfind("\n")
            fb = (head[:cut_idx] if cut_idx > 200 else head).strip() + "\n\nاختر من الأزرار بالأسفل للمتابعة."
        return fb

    return re.sub(r"\n{3,}", "\n\n", trimmed).strip()


_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
_GERMAN_HINTS = {
    "der", "die", "das", "und", "wie", "was", "für", "ist", "ich", "kann", "mein", "mit",
    "von", "nicht", "bei", "oder", "eine", "einen", "dem", "den", "zu", "im", "auf",
    "welche", "wann", "soll", "muss", "brauche", "bekämpfen", "düngen", "bester",
}


def query_language(text: str) -> str:
    """Which language the farmer asked in. Arabic wins, then German, else English."""
    if _ARABIC_RE.search(text or ""):
        return "ar"
    low = (text or "").lower()
    if re.search(r"[äöüß]", low):
        return "de"
    words = re.findall(r"[a-zäöüß]+", low)
    if sum(1 for word in words if word in _GERMAN_HINTS) >= 2:
        return "de"
    return "en"


def build_rag_augmented_prompt(
    user_query: str,
    retrieved_chunks: list[dict[str, Any]],
    farm_context: dict[str, Any],
    channel: str = "widget",
) -> str:
    context_lines = []
    for key, label in [
        ("farm_name", "المزرعة"),
        ("region", "المنطقة / المحافظة"),
        ("farm_size_ha", "المساحة (فدان)"),
        ("primary_crops", "المحاصيل"),
        ("soil_type", "نوع التربة"),
        ("soil_ph", "حموضة التربة pH"),
        ("irrigation_type", "نظام الري"),
        ("currency", "العملة"),
    ]:
        val = farm_context.get(key)
        if val not in (None, "", []):
            context_lines.append(f"- {label}: {val}")

    farm_block = "\n".join(context_lines) if context_lines else "- المرجع القياسي: لكل 1 فدان."

    if retrieved_chunks:
        chunk_blocks = []
        for idx, chunk in enumerate(retrieved_chunks, start=1):
            crop = (chunk.get("crop") or "عام").strip()
            axis = (chunk.get("axis_label") or "عام").strip()
            source = chunk.get("source", "unknown")
            section = (chunk.get("section") or "").strip()
            header = f"[{idx}] المحصول: {crop} | المحور: {axis} | المصدر: {source}"
            if section:
                header += f" | المقطع: {section}"
            chunk_blocks.append(f"{header}\n{chunk.get('text', '').strip()}")
        rag_block = "\n\n".join(chunk_blocks)
        grounding_rule = (
            "اعتمد على السجلات أعلاه فقط. كل رقم أو معدل أو موعد تكتبه لازم يكون موجود فيها حرفياً. "
            "لو السجلات مش كفاية للإجابة، قول بصراحة إن ملفات الجمعية مش مغطية السؤال ده، "
            "وأي كلام عام بعدها لازم يتوضح قبله إنه عام ومش من الملفات."
        )
    else:
        rag_block = "لا يوجد أي سجل مطابق في ملفات الجمعية لهذا السؤال."
        grounding_rule = (
            "مفيش سجلات مسترجعة للسؤال ده. ابدأ إجابتك بجملة صريحة إن السؤال مش مغطي في ملفات الجمعية، "
            "ولو عندك نصيحة عامة قولها وقبلها إنها إجابة عامة ومش من الملفات، وبدون أي أرقام أو معدلات أو مواعيد من عندك. "
            "والأفضل إنك تسأل المزارع عن المحصول والمحافظة والمحور اللي يهمه لو مش واضحين."
        )

    if channel == "whatsapp":
        channel_rule = "صِغ الرد لتطبيق واتساب على الموبايل: 4–6 نقاط قصيرة بعلامة • وعناوين بنجمة واحدة *عنوان* وأقل من 750 حرفاً بدون ** أو #."
    elif channel == "messenger":
        channel_rule = "صِغ الرد لتطبيق فيسبوك ماسنجر: نص عربي صافي بدون أي نجوم ** أو * أو #، مع نقاط قصيرة بعلامة • وعناوين بعلامة ▪."
    else:
        channel_rule = "صِغ الرد للموقع الرسمي للشركة/الجمعية: إجابة منظمة وواضحة بعناوين فرعية (**عنوان:**) ونقاط عملية بمعدلات الفدان."

    return (
        f"[القناة]: {channel.upper()}\n"
        f"[قاعدة تنسيق القناة]: {channel_rule}\n\n"
        f"[معطيات المزرعة]:\n{farm_block}\n\n"
        f"[السجلات المسترجعة من ملفات الجمعية]:\n{rag_block}\n\n"
        f"[قاعدة الإسناد]:\n{grounding_rule}\n\n"
        f"[سؤال المستخدم]:\n{user_query.strip()}\n\n"
        + _ANSWER_LANGUAGE_RULE[query_language(user_query)]
    )

CHOICE_SHORT_MAP_20: dict[str, str] = {
    "تسجيل في الجمعية (EBDA)": "تسجيل بالجمعية",
    "عن الجمعية واقتصاد المحبة": "عن الجمعية والمحبة",
    "موضوعات الزراعة العضوية": "موضوعات العضوية",
    "الأسئلة الشائعة (FAQs)": "الأسئلة الشائعة",
    "هل توجد مشكلة في محصول؟": "مشكلة في محصول؟",
    "ترشيح أنسب محصول لأرضي": "ترشيح محصول لأرضي",
    "دليل زراعة محصول كامل": "دليل زراعة محصول",
    "أخرى (سؤال آخر)": "أخرى (سؤال آخر)",
    "أخرى (نبات غير موجود)": "نبات آخر غير موجود",
    "أخرى (سؤال آخر عن المحصول)": "سؤال آخر عن المحصول",
    "أخرى (محصول أو سؤال آخر)": "محصول أو سؤال آخر",
    "إرشادات عامة للزراعة العضوية": "إرشادات عضوية عامة",
    "توصيات موضوعات لمحصول محدد": "توصيات لمحصول محدد",
    "تطبيق هذا الموضوع على محصول محدد": "تطبيق على محصول",
    "رجوع للموضوعات العامة": "الموضوعات العامة",
    "شهادة اقتصاد المحبة وشهادات الكربون": "اقتصاد المحبة EoL",
    "التدريبات العملية للمزارعين": "تدريبات المزارعين",
    "كيف يستفيد المزارع من الجمعية؟": "فوائد الانضمام",
    "قواعد الزراعة الحيوية وديميتر": "قواعد ديميتر",
    "إزاي أسوق المنتجات العضوية والحيوية؟": "تسويق المنتج العضوي",
    "عرض باقي الأسئلة الشائعة (7–11)": "باقي الأسئلة (7-11)",
    "رجوع للأسئلة الشائعة (1–6)": "الأسئلة (1-6)",
    "عرض باقي محاصيل القسم": "باقي محاصيل القسم",
    "الرجوع لأول القسم": "أول القسم",
    "رجوع لأقسام المحاصيل": "أقسام المحاصيل",
    "قسم النباتات الطبية والعطرية": "طبية وعطرية",
    "قسم المحاصيل الحقلية": "محاصيل حقلية",
    "قسم أشجار الفاكهة": "أشجار الفاكهة",
    "قسم المحاصيل الزيتية والجذرية": "زيتية وجذرية",
    "إصابة حشرية في المحصول": "إصابة حشرية",
    "إصابة فطرية أو أعفان": "فطريات أو أعفان",
    "ضعف نمو أو تسميد حيوي": "ضعف نمو أو تسميد",
    "مشكلة في الري أو الملوحة": "الري أو الملوحة",
    "مشكلة حشائش في الأرض": "مشكلة الحشائش",
    "1. الاحتياجات البيئية": "1. البيئة والتربة",
    "2. البذور والزراعة وتجهيز الأرض": "2. البذور والزراعة",
    "3. الري والاحتياجات المائية والملوحة": "3. الري والملوحة",
    "4. التسميد والكمبوست وأماكن الشراء": "4. التسميد الحيوي",
    "5. المكافحة الحيوية والحشائش": "5. المكافحة الحيوية",
    "6. الحصاد (الطرق والمواعيد)": "6. طرق الحصاد",
    "7. معاملات ما بعد الحصاد والتسويق": "7. ما بعد الحصاد",
    "تأكيد وإرسال التسجيل": "تأكيد التسجيل",
    "رجوع لتعديل المساحة والري": "تعديل المساحة",
    "رجوع لتعديل التليفون": "تعديل التليفون",
    "رجوع لتعديل المحافظة": "تعديل المحافظة",
    "رجوع لتعديل المحاصيل": "تعديل المحاصيل",
    "رجوع لأقاليم المحافظات": "أقاليم المحافظات",
    "إعادة اختيار المحافظة": "تغيير المحافظة",
    "أقل من 5 فدان - ري غمر": "أقل من 5ف (غمر)",
    "أقل من 5 فدان - ري تنقيط": "أقل من 5ف (تنقيط)",
    "5 إلى 15 فدان - ري تنقيط": "5-15 فدان (تنقيط)",
    "أكثر من 15 فدان - تنقيط أو رش": "أكثر من 15 فدان",
    "أرض جديدة تحت التجهيز": "أرض تحت التجهيز",
    "أخرى (اكتب المساحة والري)": "أخرى (اكتب المساحة)",
    "شامل (نصائح + تدريبات + متابعة)": "دعم وتدريب شامل",
    "حضور تدريبات عملية للمزارعين": "تدريبات عملية",
    "نصائح وإرشاد زراعي حيوي": "إرشاد زراعي حيوي",
    "تحويل الأرض للزراعة الحيوية": "تحويل للحيوية",
}

CHOICE_SHORT_MAP_24: dict[str, str] = {
    "عن الجمعية واقتصاد المحبة": "عن الجمعية والمحبة",
    "أخرى (سؤال آخر عن المحصول)": "سؤال آخر عن المحصول",
    "إرشادات عامة للزراعة العضوية": "إرشادات عضوية عامة",
    "تطبيق هذا الموضوع على محصول محدد": "تطبيق على محصول محدد",
    "شهادة اقتصاد المحبة وشهادات الكربون": "اقتصاد المحبة والكربون",
    "التدريبات العملية للمزارعين": "تدريبات عملية للمزارعين",
    "كيف يستفيد المزارع من الجمعية؟": "كيف يستفيد المزارع؟",
    "قواعد الزراعة الحيوية وديميتر": "قواعد الحيوية وديميتر",
    "إزاي أسوق المنتجات العضوية والحيوية؟": "تسويق المنتجات العضوية",
    "عرض باقي الأسئلة الشائعة (7–11)": "باقي الأسئلة (7–11)",
    "رجوع للأسئلة الشائعة (1–6)": "الأسئلة الشائعة (1–6)",
    "قسم النباتات الطبية والعطرية": "النباتات الطبية والعطرية",
    "قسم المحاصيل الزيتية والجذرية": "المحاصيل الزيتية والجذرية",
    "2. البذور والزراعة وتجهيز الأرض": "2. البذور وتجهيز الأرض",
    "3. الري والاحتياجات المائية والملوحة": "3. الري والملوحة والمياه",
    "4. التسميد والكمبوست وأماكن الشراء": "4. التسميد والكمبوست",
    "5. المكافحة الحيوية والحشائش": "5. المكافحة والحشائش",
    "7. معاملات ما بعد الحصاد والتسويق": "7. ما بعد الحصاد والتسويق",
    "أكثر من 15 فدان - تنقيط أو رش": "أكثر من 15ف تنقيط/رش",
    "شامل (نصائح + تدريبات + متابعة)": "شامل (نصائح وتدريبات)",
}



def get_choice_icon(label: str) -> str:
    clean = (label or "").strip().lower()
    if not clean:
        return "🌱"
    if clean[0] in ("🇪", "🇬", "🇩", "🌐", "📷"):
        return clean[0]
    if "رئيسية" in clean or "main menu" in clean or "hauptmenü" in clean:
        return "🏠"
    if "رجوع" in clean or "back" in clean or "zurück" in clean:
        return "↩️"
    if "تعديل" in clean:
        return "✏️"
    if "تأكيد" in clean or clean.startswith("نعم"):
        return "✅"
    if "تسجيل" in clean or "register" in clean or "registrierung" in clean:
        return "📝"
    if "موضوعات" in clean or "topics" in clean or "themen" in clean:
        return "📚"
    if "أسئلة" in clean or "faq" in clean or "fragen" in clean:
        return "❓"
    if "مشكلة" in clean or "إصابة" in clean or "problem" in clean:
        return "🔍"
    if "ترشيح" in clean or "recommend" in clean or "empfehlen" in clean:
        return "🧭"
    if "دليل" in clean or "guide" in clean or "leitfaden" in clean:
        return "📖"
    if "صورة" in clean or "photo" in clean or "foto" in clean:
        return "📷"
    if "أخرى" in clean or "other" in clean or "andere" in clean:
        return "💬"
    return "🌱"



def shorten_choice_title(raw_label: str, max_len: int = 20) -> str:
    clean = re.sub(r"\s+", " ", (raw_label or "")).strip()
    if len(clean) <= max_len:
        return clean
    if max_len <= 20 and clean in CHOICE_SHORT_MAP_20 and len(CHOICE_SHORT_MAP_20[clean]) <= max_len:
        return CHOICE_SHORT_MAP_20[clean]
    if max_len <= 24 and clean in CHOICE_SHORT_MAP_24 and len(CHOICE_SHORT_MAP_24[clean]) <= max_len:
        return CHOICE_SHORT_MAP_24[clean]
    if clean in CHOICE_SHORT_MAP_20 and len(CHOICE_SHORT_MAP_20[clean]) <= max_len:
        return CHOICE_SHORT_MAP_20[clean]

    without_parens = re.sub(r"\s*\([^)]*\)", "", clean).strip()
    if 4 <= len(without_parens) <= max_len:
        return without_parens
    src = without_parens if len(without_parens) >= 4 else clean
    if len(src) <= max_len:
        return src

    budget = max(4, max_len - 1)
    piece = src[: budget + 1]
    last_space = piece.rfind(" ")
    if last_space >= int(max_len * 0.45):
        return piece[:last_space].rstrip("،,:.-؟?") + "…"
    return src[:budget].strip() + "…"



def ensure_unique_short_titles(labels: list[str], max_len: int, with_icon: bool = True) -> list[str]:
    used: set[str] = set()
    out: list[str] = []
    for idx, label in enumerate(labels):
        if with_icon:
            icon = get_choice_icon(label)
            short = f"{icon} {shorten_choice_title(label, max(4, max_len - 2))}"
        else:
            short = shorten_choice_title(label, max_len)
        short = short[:max_len].strip()
        if short in used:
            suffix = f" {idx + 1}"
            short = short[: max(2, max_len - len(suffix))].strip() + suffix
        used.add(short)
        out.append(short)
    return out



def split_message_chunks(text: str, max_chars: int) -> list[str]:
    """Split long replies safely across WhatsApp (3800) or Messenger (1900) limits without losing dosages."""
    clean = (text or "").strip()
    if not clean:
        return []
    if len(clean) <= max_chars:
        return [clean]

    chunks: list[str] = []
    remaining = clean
    while remaining:
        if len(remaining) <= max_chars:
            chunks.append(remaining.strip())
            break
        window = remaining[:max_chars]
        split_at = window.rfind("\n\n")
        if split_at < int(max_chars * 0.45):
            split_at = window.rfind("\n")
        if split_at < int(max_chars * 0.45):
            for punct in (". ", "، ", "؛ "):
                idx = window.rfind(punct)
                if idx >= int(max_chars * 0.45):
                    split_at = idx + 1
                    break
        if split_at < int(max_chars * 0.4):
            space_idx = window.rfind(" ")
            split_at = space_idx if space_idx > 40 else max_chars

        part = remaining[:split_at].strip()
        if part.count("*") % 2 == 1:
            part += "*"
        chunks.append(part)
        remaining = remaining[split_at:].strip()
    return [c for c in chunks if c]
