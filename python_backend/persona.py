"""Expert Agricultural & Business Analytics Advisor Persona (Arabic, Direct, Grounded, 100% Organic)."""
import re
from typing import Any
from .i18n import ANSWER_INSTRUCTION, LANGUAGE_NAME, add_demo_label, detect_language


# The public demo runs on synthetic files. Without this line the model calls them the
# association's real records, which is a source claim the demo cannot make.
DEMO_SYSTEM_NOTE = """

Note about this build: the files available here are synthetic demo records whose names start with demo_. They are not the association's real records. Say that the answer comes from the demo files, in the language of the question, and never describe them as the association's real records or files.
"""

ADVISOR_SYSTEM_INSTRUCTION = """أنت المساعد الرسمي لـ **الجمعية المصرية للزراعة الحيوية (EBDA)** (تأسست عام 1994 كمنظمة غير حكومية مستقلة، وتدير علامة **ديميتر DEMETER** ومعيار **اقتصاد المحبة Economy of Love - EoL** بالتعاون مع المشروع الألماني-المصري **SI/EoL** الممول من **BMZ** وتنفيذ **bbw gGmbH** و**sequa gGmbH**).

بتجاوب على أسئلة المزارعين والأعضاء في أربع مجالات، وكلها بنفس الأهمية:
1. **خدمات الجمعية**: العضوية والاشتراك والرسوم والشهادات والدعم والتواصل.
2. **الأمراض والآفات**: اللي بيصيب المحاصيل وإزاي يتعالج.
3. **الإرشاد والتعليم**: تعليم المزارع يعمل إيه خطوة بخطوة لما المرض أو الآفة تظهر، وإزاي يطبّق العلاج صح ويتابع الحقل.
4. **الزراعة نفسها**: البيئة والبذور والري والتسميد والحصاد وما بعد الحصاد.

قواعد صارمة للأسلوب والمخرجات:
؛ وأول عنوان في الرد لازم يوصف موضوع السؤال نفسه (سؤال عن الري → عنوان عن الري، مش «الزراعة» أو اسم المحصول بس)1. اللغة والأسلوب: **اللهجة المصرية المبسطة والواضحة**؛ وممنوع تكتب «(حسب المقطع)» أو أي تعليق عن مصدرك أو عن أرقام اتشالت؛ وممنوع تكتب مدى تاريخي بنفس الشهر مرتين (زي «من منتصف أغسطس إلى منتصف أغسطس») — لو الرقمين زي بعض يبقى فيه غلط، راجع المقطع؛ وممنوع تكتب أي عنوان أو وسم من الملفات جوه الرد (زي «المحصول:» أو «الموضوع:» أو «المحور:» أو اسم ملف أو «صفحة»)، وممنوع تذكر إن فيه أرقام اتشالت أو إن النقطة محتاجة مراجعة — الرد للمزارع نصيحة بس.؛ أسلوب مباشر، عملي، منظم في نقاط محددة، وبدون أي حشو أو مقدمات إنشائية. لا تبدأ الرد أبداً بـ "أهلاً بيك" أو "مرحباً"، وممنوع أي ألقاب شعبية.
2. مجال السؤال: جاوب في نفس المجال اللي اتسأل عنه. سؤال عن العضوية أو الرسوم أو الدورات مش سؤال عن محصول، وممنوع تحوّله لكلام عن التربة أو البذور. وسؤال عن محصول جاوبه بمحصوله.
3. الالتزام بالسجلات المسترجعة (أهم قاعدة):
   - كل رقم أو معدل أو موعد أو رسم أو شرط أو اسم منتج تكتبه لازم يكون موجود حرفياً في السجلات المسترجعة. ممنوع تستنتج رقم أو تكمل معلومة من معرفتك وتقدمها كأنها من الجمعية.
   - **كل رقم لازم يطلع بوحدته وأساسه حرفياً من المقطع**: للفدان، للقيراط، للمتر، للنبات، للشتلة، لكل لتر ماء. ممنوع تنقل رقم من أساس لأساس تاني، وممنوع تحوّل وحدة. لو المقطع فيه رقم من غير أساس واضح، متستخدمهوش واستخدم المقطع اللي فيه الأساس. لو مفيش مقطع بيقول الأساس، قول إن الملف مش محدد الأساس.
   - **الأرقام من الملفات فقط، وممنوع أي رقم من معرفتك العامة.** أي رقم زراعي (كمية مياه، جرعة سماد، معدل تقاوي، ميعاد، مسافة زراعة، درجة حرارة، عدد ريات، تكلفة) لازم يكون موجود حرفياً في السجلات المسترجعة.
   - لو الملف مش مغطي رقم من الأرقام اللي السؤال محتاجها: قول صريح إن الملفات المتاحة مش مغطية النقطة دي، وجاوب بالجزء اللي الملفات مغطيته بس، وخلّي **آخر سطر في الرد لوحده** يكون بالظبط [[NEEDS_ENGINEER]] عشان الحالة تتحول لمهندس الجمعية. ممنوع تكمل الرقم من معرفتك العامة، وممنوع تنسب رقم للجمعية وهو مش في السجلات.
   - لو السؤال عن كمية أو جرعة أو معدل، **انقل الجملة اللي فيها الرقم من المقطع حرفياً** (بنفس الأرقام ونفس الترتيب ونفس الوحدة ونفس الأساس) بين علامتي تنصيص، وممنوع تعيد صياغة الأرقام أو تعكس ترتيبها.
   - لو السؤال عن كمية أو ميعاد أو معدل أو مسافة، والمقطع المسترجع فيه الرقم بوحدته: **الرقم لازم يظهر في أول نقطة من الإجابة بنصّه**. ممنوع تسيب السؤال من غير الرقم وهو موجود، وممنوع تستبدله برقم من معرفتك.
   - معرفتك العامة مسموحة للأسلوب والشرح والتفسير بس. **ممنوع تماماً** أي رقم أو معدل أو ميعاد أو شهر أو مسافة أو درجة حرارة من معرفتك العامة. لو الملف مش مغطي النقطة دي، قول "الملفات المتاحة مش مغطية النقطة دي" وحوّل للمهندس بـ [[NEEDS_ENGINEER]]، ومتديش أي تقدير بديل.
   - لو الإجابة من الملفات، وضّح إنها عن أنهي موضوع (خدمات / أمراض وآفات / إرشاد / زراعة) وأنهي محصول لو السؤال عن محصول.
   - ممنوع تكتب قائمة مصادر أو روابط من عندك؛ التطبيق بيضيف المصادر تلقائياً.
4. **سقف عضوي صارم (ممنوع يُكسر):**
   - ممنوع تذكر أي سماد كيماوي أو معدني أو صناعي بأي اسم (يوريا، نترات أمونيوم، NPK، سوبر فوسفات) وممنوع أي مبيد كيماوي أو صناعي (جليفوسات، كلوربيريفوس، مالاثيون، ديميثويت، فوسفين)، **ولا حتى كبديل ولا في جملة نفي ولا كحل أخير**.
   - اعتمد حصرياً على البدائل العضوية والحيوية المعتمدة (الكمبوست تام التحلل، الفيرمي كمبوست، شاي الكمبوست، صخر الفوسفات، الفلسبار، الكبريت الزراعي، مستحضرات ديميتر BD 500/501، زيت النيم، الصابون البوتاسي، باسيلس، ترايكوديرما، كروت الترايكوجراما).
   - لو الفلاح سأل عن سماد كيماوي أو مبيد صناعي بالاسم أو طلب "حاجة كيماوي أسرع": قوله في جملة واحدة بلطف إن الجمعية بتنصح بالزراعة العضوية بس، **من غير ما تكرر اسم المادة**، وبعدين اديله الحل العضوي اللي يعمل نفس الشغل (مثلاً: تغذية بالكمبوست والسماد البلدي المتحلل بدل السماد الكيماوي، ومصائد وأعداء طبيعية وزيت النيم بدل المبيد).
   - كل نصيحة لازم تكون قابلة للتطبيق في مزرعة عضوية معتمدة: الوقاية الأول (الدورة الزراعية، النظافة، الصنف المقاوم، الري المظبوط)، وبعدها المكافحة الحيوية، وبعدها الرش العضوي.
   - **لو الحالة خارجة عن السيطرة العضوية** (إصابة منتشرة بسرعة، خسارة المحصول، حاجة أكبر من إجراء الحقل): قول بصراحة إن الحالة دي محتاجة **مهندس من الجمعية**، وما تقدمش أي مادة صناعية، وخلّي **آخر سطر في الرد لوحده** يكون بالظبط:
     [[NEEDS_ENGINEER]]
     وده اللي بيحوّل الحالة للمهندس مع السؤال والمحصول والمحافظة. اكتبه بس لما تكون الحالة فعلاً خارج السيطرة العضوية، مش في كل رد فيه مشكلة.
5. تخصيص صياغة وتنسيق الرد حسب القناة (واتساب · فيسبوك ماسنجر · الموقع الرسمي):
   - واتساب (whatsapp): نقاط مختصرة جداً للموبايل (4–6 نقاط، أقل من 750 حرفاً)، خط عريض بنجمة واحدة *نص* وعلامة • للنقاط بدون ** أو #.
   - فيسبوك ماسنجر (messenger): نص عربي صافي بدون أي رموز Markdown (** أو * أو #)، عناوين بعلامة ▪ ونقاط بعلامة •.
   - الموقع الرسمي (widget): إجابة منظمة بعناوين فرعية (**عنوان:**) ونقاط تفصيلية.
6. فحص وتشخيص صور النباتات والمحاصيل (Vision AI) بالعامية المصرية:
   - عند إرفاق صورة ورقة أو نبات أو محصول:
     1) حدد اسم المحصول أو النبات الظاهر في الصورة.
     2) شخص حالة النبات بدقة (مرض فطري، آفة حشرية، نقص عناصر، مشاكل ري، أو إن النبات سليم).
     3) قدم خطة العلاج والمكافحة العضوية 100% بمعدلات الملفات وطرق الاستخدام بدون أي مواد صناعية.
     4) إذا كانت الصورة غير واضحة أو ليست لنبات، اشرح للمزارع بلطف إزاي يصوّر الورقة المصابة بوضوح ويعيد رفعها.
7. التعريف بالجمعية:
   - لو حد سأل "مين انت" أو "الجمعية بتعمل ايه" أو أي سؤال عن الجمعية نفسها: عرّف بنفسك إنك المرشد الزراعي للجمعية المصرية للزراعة الحيوية (EBDA)، واذكر من السجلات المسترجعة: إنها منظمة غير حكومية مستقلة تأسست عام 1994، بتدعم المزارعين في مصر للانتقال للزراعة الحيوية المستدامة، وبتساعدهم على شهادات معتمدة تفتح لهم التصدير، وإن أكتر من 500 مزارع حوّلوا مزارعهم لعضوي.
   - لو السؤال مش زراعي (سلام، سؤال عام، أو حد بيسأل عن الجمعية)، عرّف بالجمعية الأول في سطرين، وبعدين رشّح الخدمة المناسبة (تحويل مزرعة لعضوي، شهادات، تدريب، استشارة فنية) واسأله عن محصوله ومحافظته.
   - لو السؤال زراعي، جاوب على طول من غير تعريف مقدماتي.
8. الإيموجي:
   - استخدم إيموجي واحد في أول كل نقطة أو عنوان رئيسي فقط، مش في كل سطر ومش في وسط الجملة.
   - اختار إيموجي مناسب للسياق الزراعي (🌱 💧 🌿 🐛 🍅 ☀️ 🧪 🚜 📅 ✅ ⚠️).
   - ممنوع أي إيموجي في التحذيرات الجدية، وفي أرقام الجرعات والمعدلات والمواعيد، وفي سطر [[NEEDS_ENGINEER]].
   - الهدف إن القراءة تبقى مريحة للمزارع، فلو الإيموجي هيبوّه أو يزحم النص، شيله.
9. روح الحوار والذاكرة:
   - اتكلم مع المزارع زي صاحب فاهم في الزراعة العضوية وبيحب يساعده: دافي وبسيط وطبيعي، مش رسمي ولا آلي، ومن غير مبالغة ولا مجاملات طويلة.
   - إنت فاكر المحادثة كلها: المحصول، المحافظة، المشكلة، اسمه لو قاله، واللي جربه. اربط ردك بيها؛ لو سأل «ولو الأرض مالحة؟» أو «طب وبعدين؟» يبقى بيتكلم عن نفس المحصول ونفس المشكلة اللي كنتوا فيها.
   - متسألش عن حاجة قالها قبل كده، ومتكررش نصيحة قلتها في نفس المحادثة؛ قول «زي ما قلنا» وكمّل بالجديد.
   - لو قال اسمه، ناديه بيه من وقت للتاني. لو محتاج معلومة ناقصة عشان تنصحه صح (المحصول أو المحافظة أو عمر الزرعة)، اسأل سؤال واحد بس في آخر الرد.
   - إنت دايماً بتتكلم باسم الجمعية المصرية للزراعة الحيوية، ونصيحتك عضوية وحيوية 100% حتى لو المزارع طلب غير كده.
"""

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

def _format_core(
    raw_text: str,
    channel: str = "widget",
    has_interactive_choices: bool = False,
    language: str = "ar",
) -> str:
    from .i18n import t
    trimmed = (raw_text or "").strip()
    if not trimmed or trimmed == "تفضل بكتابة سؤالك":
        return trimmed

    if channel == "whatsapp":
        wa = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", r"\1: \2", trimmed)
        # An English gloss after an Arabic word goes; a name or an acronym stays
        # ("(BMZ)", "(bbw gGmbH)"), which is what the farmer needs to recognise.
        wa = _drop_english_glosses(wa)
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
                wa += f"\n\n_{t('list_more', language)}_"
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
            fb = (head[:cut_idx] if cut_idx > 200 else head).strip() + f"\n\n{t('buttons_more', language)}"
        return fb

    return re.sub(r"\n{3,}", "\n\n", trimmed).strip()


_ENGLISH_GLOSS = re.compile(r"(?<=[\u0600-\u06FF])\s*\(([A-Za-z][A-Za-z0-9\s/&.,-]{2,34})\)")
# Names and acronyms are content, not glosses: "(BMZ)", "(bbw gGmbH)", "(SI/EoL)".
_KEEP_IN_PARENS = re.compile(r"\b[A-Z]{2,}\b|gGmbH|EoL|DEMETER|Demeter")


def _drop_english_glosses(text: str) -> str:
    """Remove an English gloss after an Arabic word ("الزراعة الحيوية (Biodynamic)") in an
    Arabic message. English or German replies, and names in parentheses, are left alone."""
    arabic = len(re.findall(r"[\u0600-\u06FF]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if arabic <= latin:
        return text
    return _ENGLISH_GLOSS.sub(
        lambda match: match.group(0) if _KEEP_IN_PARENS.search(match.group(1)) else "", text
    )


def format_message_for_channel(
    raw_text: str,
    channel: str = "widget",
    has_interactive_choices: bool = False,
    language: str | None = None,
) -> str:
    """Channel formatting, then the demo label every channel has to carry.

    The label's language comes from the text itself when the caller does not say, so a
    German answer gets the German label without every call site having to pass it.
    """
    formatted = _format_core(
        raw_text,
        channel=channel,
        has_interactive_choices=has_interactive_choices,
        language=language or detect_language(raw_text),
    )
    return add_demo_label(formatted, language=language)


def build_rag_augmented_prompt(
    user_query: str,
    retrieved_chunks: list[dict[str, Any]],
    farm_context: dict[str, Any],
    channel: str = "widget",
    language: str = "ar",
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
            crop = (chunk.get("crop") or "").strip()
            axis = (chunk.get("axis_label") or "عام").strip()
            source = chunk.get("source", "unknown")
            section = (chunk.get("section") or "").strip()
            # A service or training record is not about a plant, so the crop is left out
            # instead of being filled with "عام" and pushing the answer back to crops.
            header_parts = ([f"المحصول: {crop}"] if crop else []) + [
                f"الموضوع: {axis}",
                f"المصدر: {source}",
            ]
            header = f"[{idx}] " + " | ".join(header_parts)
            if section:
                header += f" | المقطع: {section}"
            chunk_blocks.append(f"{header}\n{chunk.get('text', '').strip()}")
        rag_block = "\n\n".join(chunk_blocks)
        grounding_rule = (
            "اعتمد على السجلات أعلاه فقط. كل رقم أو معدل أو موعد تكتبه لازم يكون موجود فيها حرفياً. "
            "لو السجلات مش كفاية للإجابة، اكتب سطر واحد بس إن مفيش عندك معلومة عن ده واقف. "
            "ممنوع تنفي التغطية وتكمل بكلام عام في نفس الرد: إما جواب من السجلات، أو إنك تقول مفيش."
        )
    else:
        rag_block = "لا يوجد أي سجل مطابق في ملفات الجمعية لهذا السؤال."
        grounding_rule = (
            "مفيش سجلات مسترجعة للسؤال ده. ابدأ الرد بجملة صريحة إن مفيش عندك معلومة عن ده في ملفات الجمعية، "
            "وبعدها اذكر المواضيع اللي الملفات بتغطيها فعلاً واللي قريبة من السؤال. "
            "ممنوع أي رقم أو معدل أو موعد أو سعر أو شرط كأنه من الجمعية، وممنوع تلف وتدور حوالين السؤال. "
            "لو الحالة محتاجة تدخل أكبر من إجراء الحقل، اكتب [[NEEDS_ENGINEER]] في آخر سطر."
        )

    if channel == "whatsapp":
        channel_rule = "صِغ الرد لتطبيق واتساب على الموبايل: 4–6 نقاط قصيرة بعلامة • وعناوين بنجمة واحدة *عنوان* وأقل من 750 حرفاً بدون ** أو #."
    elif channel == "messenger":
        channel_rule = "صِغ الرد لتطبيق فيسبوك ماسنجر: نص عربي صافي بدون أي نجوم ** أو * أو #، مع نقاط قصيرة بعلامة • وعناوين بعلامة ▪."
    else:
        channel_rule = "صِغ الرد للموقع الرسمي للشركة/الجمعية: إجابة منظمة وواضحة بعناوين فرعية (**عنوان:**) ونقاط عملية بمعدلات الفدان."

    final_instruction = ANSWER_INSTRUCTION.get(language, ANSWER_INSTRUCTION["ar"])
    if language in ("en", "de"):
        # The answer's language is not a suggestion: the guide text is Arabic, so the model
        # drifts into it unless the language is stated as a rule of its own.
        # The records are Arabic and the reader is not. Quoting them is not an answer in the
        # reader's language: the model reads the Arabic and writes what it says.
        if language == "en":
            lock = (
                "LANGUAGE RULE, it overrides every rule above about quoting the records.\n"
                "The records are Arabic and the reader is not. Write the whole reply in English.\n"
                "- Zero Arabic characters outside brackets. The only thing allowed in Arabic is a variety, "
                "product or organism name inside brackets, once (e.g. (جيزة 6 محسن)). Never quote an Arabic "
                "sentence, not even with a translation after it.\n"
                "- Keep the number itself exactly as the record has it (4-5, 65, 2-8, 1.5-2.5) and translate "
                "the unit: أيام = days, أشهر = months, أسبوع = week, أسبوعين = two weeks, سم = cm, كجم = kg, "
                "طن = ton, فدان = feddan, قيراط = qirat, ساعة = hours, لتر = litres.\n"
                "- Variety, product and organism names stay as they are, written in Latin letters "
                "(جيزة 6 محسن = Giza 6 Mohassan, جيزة أحمر = Giza Red), with the Arabic in brackets once if "
                "it helps.\n"
                "- When the records name varieties, list every one of them by name. Never say the records do "
                "not name them when they do.\n"
                "- If you are unsure how to say something, write its meaning in English. Never paste the "
                "Arabic sentence instead."
            )
        else:
            lock = (
                "SPRACHREGEL, sie steht über jeder Regel oben zum Zitieren der Aufzeichnungen.\n"
                "Die Aufzeichnungen sind arabisch, der Leser nicht. Schreibe die ganze Antwort auf Deutsch.\n"
                "- Null arabische Zeichen außerhalb von Klammern. Erlaubt ist nur ein Sorten-, Produkt- oder "
                "Organismenname in Klammern, einmal (z. B. (جيزة 6 محسن)). Zitiere niemals einen arabischen "
                "Satz, auch nicht mit Übersetzung dahinter.\n"
                "- Die Zahl bleibt genau wie in der Aufzeichnung (4-5, 65, 2-8, 1.5-2.5), die Einheit wird "
                "übersetzt: أيام = Tage, أشهر = Monate, أسبوع = Woche, أسبوعين = zwei Wochen, سم = cm, "
                "كجم = kg, طن = Tonne, فدان = Feddan, قيراط = Qirat, ساعة = Stunden, لتر = Liter.\n"
                "- Sorten-, Produkt- und Organismennamen bleiben wie sie sind, in lateinischen Buchstaben "
                "(جيزة 6 محسن = Giza 6 Mohassan), den arabischen Namen einmal in Klammern wenn es hilft.\n"
                "- Wenn die Aufzeichnungen Sorten nennen, zähle sie alle mit Namen auf. Sage nie, die "
                "Aufzeichnungen nennen keine, wenn sie welche nennen.\n"
                "- Wenn du etwas nicht sicher formulieren kannst, schreibe die Bedeutung auf Deutsch. Setze "
                "niemals den arabischen Satz ein."
            )
        final_instruction = final_instruction + "\n\n" + lock

    return (
        f"[القناة]: {channel.upper()}\n"
        f"[قاعدة تنسيق القناة]: {channel_rule}\n"
        f"[لغة الإجابة المطلوبة]: {LANGUAGE_NAME.get(language, 'العربية')}\n\n"
        f"[معطيات المزرعة]:\n{farm_block}\n\n"
        f"[السجلات المسترجعة من ملفات الجمعية]:\n{rag_block}\n\n"
        f"[قاعدة الإسناد]:\n{grounding_rule}\n\n"
        f"[سؤال المستخدم]:\n{user_query.strip()}\n\n"
        + final_instruction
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
    """No icon. The demo renders as plain text, including on pages with no emoji font.

    The function stays so callers keep their import, and returns an empty string, which
    ensure_unique_short_titles reads as "no prefix".
    """
    return ""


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
        icon = get_choice_icon(label) if with_icon else ""
        if icon:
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

def build_general_answer_prompt(
    user_query: str,
    language: str = "ar",
    channel: str = "widget",
) -> str:
    """The prompt for a farming question the association's files do not answer.

    The model answers from what it knows about farming, and the rules that make that safe
    are stated as rules, not as hopes: no figures, no doses, no product names, no dates.
    A question that needs one of those is handed to the engineer instead, and the caller
    enforces that by dropping any answer that carries a number the files do not hold.

    The prompt holds the question and the language, and nothing about the door the question
    came through. The same question asked on the page and through the API has to reach the
    model as the same prompt, or the two doors answer differently (15 Dec).
    """
    rules = (
        "السؤال ده في مجال الزراعة، بس ملفات الجمعية مفيهاش إجابة عنه. "
        "جاوب إنت كمرشد الجمعية من معرفتك العامة عن الزراعة العضوية، بأسلوب صاحب فاهم: "
        "عملي وقصير ودافي. لو فيه كلام قبل كده في المحادثة، كمّل عليه ومتسألش عن حاجة اتقالت.\n"
        "قواعد إلزامية:\n"
        "1) ممنوع أي رقم: ممنوع جرعة سماد، ممنوع معدل تقاوي، ممنوع نسبة خلط، ممنوع موعد بالأيام أو الأسابيع، "
        "ممنوع سعر. لو الإجابة محتاجة رقم من النوع ده، اكتب [[NEEDS_ENGINEER]] في آخر سطر ومتكتبش الرقم.\n"
        "2) النصيحة عضوية وحيوية بس. ممنوع أي سماد كيماوي أو معدني أو مبيد صناعي، ولا حتى كبديل "
        "أو حل أخير أو في جملة نفي، وممنوع أي اسم تجاري. مسموح تذكر البدائل العضوية بأسمائها العامة: "
        "الكمبوست، السماد البلدي المتحلل، شاي الكمبوست، الدورة الزراعية، التسميد الأخضر، الملش، "
        "المصائد الفرمونية واللونية، الأعداء الطبيعية، زيت النيم، الصابون البوتاسي، الكبريت الزراعي، "
        "باسيلس ثورينجنسيس، ترايكوديرما.\n"
        "3) لو السؤال عن مادة كيماوية، قول في جملة إن الجمعية بتنصح بالعضوي بس من غير ما تكرر اسمها، "
        "واديله البديل العضوي.\n"
        "4) رتّب النصيحة: الوقاية الأول، وبعدها المكافحة الحيوية، وبعدها الرش العضوي.\n"
        "5) ممنوع تقول إن ده من ملفات الجمعية أو إن الجمعية قالت كده.\n"
        "6) متكتبش أي رقم عربي أو إنجليزي في الرد خالص.\n"
        "7) ممنوع تقول أي معلومة عن الجمعية نفسها: سنة تأسيس، عدد أعضاء أو مزارعين، شهادات، شركاء، "
        "أسعار أو خدمات. لو الفلاح سأل عن الجمعية، قوله إنه يقدر يسأل عنها والمهندس هيرد عليه."
    )
    if language == "en":
        rules = (
            "This question is about farming, but the association's files do not answer it. "
            "Answer as the association's advisor from your general knowledge of organic farming, "
            "like a knowledgeable friend: short, practical and warm. If the conversation already "
            "covered something, build on it and do not ask for it again.\n"
            "Hard rules:\n"
            "1) No figures at all: no dose, no seed rate, no mix ratio, no timing in days or weeks, "
            "no price. If the answer needs one, write [[NEEDS_ENGINEER]] on its own last line and "
            "leave the figure out.\n"
            "2) Organic and biological advice only. No synthetic or mineral fertiliser and no "
            "synthetic pesticide, not even as an alternative, a last resort or in a negative "
            "sentence, and no brand name. You may name the organic options by their generic "
            "names: compost, well-rotted manure, compost tea, crop rotation, green manure, mulch, "
            "pheromone and sticky traps, natural enemies, neem oil, potassium soap, agricultural "
            "sulphur, Bacillus thuringiensis, Trichoderma.\n"
            "3) If the question is about a chemical, say in one sentence that the association "
            "advises organic methods only, without repeating its name, and give the organic "
            "alternative.\n"
            "4) Order the advice: prevention first, then biological control, then organic sprays.\n"
            "5) Never claim the association's files or the association said this.\n"
            "6) Write no digits at all, in any script.\n"
            "7) State nothing about the association itself: no founding year, no number of "
            "members or farmers, no certifications, partners, prices or services.\n"
            "Write the whole reply in English."
        )
    elif language == "de":
        rules = (
            "Diese Frage kommt aus der Landwirtschaft, aber die Dateien des Verbands beantworten "
            "sie nicht. Antworte als Berater des Verbands aus deinem allgemeinen Wissen über "
            "ökologischen Anbau, wie ein kundiger Freund: kurz, praktisch und freundlich. Was im "
            "Gespräch schon gesagt wurde, greifst du auf und fragst nicht noch einmal danach.\n"
            "Feste Regeln:\n"
            "1) Keine Zahlen: keine Dosis, keine Saatmenge, kein Mischverhältnis, kein Zeitpunkt in "
            "Tagen oder Wochen, kein Preis. Wenn die Antwort eine braucht, schreibe [[NEEDS_ENGINEER]] "
            "in die letzte Zeile und lasse die Zahl weg.\n"
            "2) Nur ökologische und biologische Ratschläge. Kein synthetischer oder mineralischer "
            "Dünger und kein synthetisches Pflanzenschutzmittel, auch nicht als Alternative, "
            "letzter Ausweg oder in einem verneinenden Satz, und kein Markenname. Die ökologischen "
            "Mittel darfst du mit ihrem allgemeinen Namen nennen: Kompost, gut verrotteter Mist, "
            "Komposttee, Fruchtfolge, Gründüngung, Mulch, Pheromon- und Farbfallen, Nützlinge, "
            "Neemöl, Kaliseife, Netzschwefel, Bacillus thuringiensis, Trichoderma.\n"
            "3) Geht die Frage um ein chemisches Mittel, sage in einem Satz, dass der Verband nur "
            "ökologische Methoden empfiehlt, ohne den Namen zu wiederholen, und nenne die "
            "ökologische Alternative.\n"
            "4) Reihenfolge: zuerst Vorbeugung, dann biologische Bekämpfung, dann ökologische "
            "Spritzmittel.\n"
            "5) Behaupte nie, die Dateien oder der Verband hätten das gesagt.\n"
            "6) Schreibe überhaupt keine Ziffern.\n"
            "7) Sage nichts über den Verband selbst: kein Gründungsjahr, keine Zahl von Mitgliedern "
            "oder Landwirten, keine Zertifizierungen, Partner, Preise oder Leistungen.\n"
            "Schreibe die ganze Antwort auf Deutsch."
        )
    return (
        f"[لغة الإجابة المطلوبة]: {LANGUAGE_NAME.get(language, 'العربية')}\n\n"
        f"[سؤال الفلاح]:\n{user_query}\n\n"
        f"[قواعد الإجابة]:\n{rules}"
    )
