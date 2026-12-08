"""AgriPulse (EBDA & Economy of Love) — Production FastAPI + Gradio Unified App for Hugging Face Spaces."""
from __future__ import annotations

import asyncio
import base64
import csv
import hashlib
import hmac
import inspect
import io
import json
import logging
import mimetypes
import os
import re
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import gradio as gr
import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from google import genai
from google.genai import types
from PIL import Image
import uvicorn

# The implementation lives in python_backend so the UI and the channels share one copy.
from python_backend.arabic_match import (
    ARABIC_DIGITS_MAP,
    levenshtein_distance,
    norm_eq,
    norm_has,
    norm_in,
    normalize_arabic_digits,
    normalize_arabic_for_match,
    strip_al_prefix,
)
from python_backend.farmer_profile import (
    EGYPT_GOVERNORATES,
    GOVERNORATE_REGIONS,
    match_egyptian_governorate,
    validate_egyptian_phone,
)
from python_backend.plant_catalog import (
    CLEAN_NAME_OVERRIDES,
    CROP_CATEGORY_CHOICES,
    EMBEDDED_CROPS_TUPLES,
    KNOWN_EXTRA_ARABIC_CROPS,
    PLANTS_DB,
    _build_plant_record,
    build_search_keys,
    detect_extra_arabic_crop,
    find_fuzzy_plant_suggestion,
    find_matching_plants,
    load_plants_database,
    normalize_category,
    score_crops_for_land,
)
from python_backend.video_catalog import (
    EBDA_VIDEOS_DB,
    SUBTOPIC_SYNONYM_GROUPS,
    VIDEO_GENERAL_TOPIC_SET,
    VIDEO_GENERIC_STOPWORDS,
    VIDEO_TOPIC_SYNONYM_GROUPS,
    _vid_stem,
    find_matching_ebda_videos,
    format_ebda_videos_block,
    load_ebda_videos_db,
)
from python_backend.flow_engine import (
    LANGUAGE_OPTIONS,
    LANGUAGE_SELECTION_PROMPT,
    MAIN_MENU_SUGGESTIONS_AR,
    MAIN_MENU_SUGGESTIONS_DE,
    MAIN_MENU_SUGGESTIONS_EN,
    OTHER_CROP_TOPIC_LABEL,
    OTHER_GENERAL_OPTION_LABEL,
    OTHER_PLANT_OPTION_LABEL,
    REG_CROPS_CHOICES,
    REG_LAND_CHOICES,
    REG_SUPPORT_CHOICES,
    TOR_ELEVEN_FAQS,
    TOR_SEVEN_TOPICS,
    build_deterministic_plant_fallback,
    build_plant_topic_answer,
    detect_selected_language,
    evaluate_flow_turn,
    get_crop_diagnostic_choices,
    get_crop_guide_choices,
    get_language_menu_suggestions,
    is_meaningful_agri_query,
    is_pure_greeting,
)
from python_backend.persona import (
    CHOICE_SHORT_MAP_20,
    CHOICE_SHORT_MAP_24,
    ensure_unique_short_titles,
    format_message_for_channel,
    get_choice_icon,
    shorten_choice_title,
    split_message_chunks,
)

# ---------------------------------------------------------------------------
# Logging & Environment Configuration
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("agripulse")

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
META_VERIFY_TOKEN = (
    os.environ.get("META_VERIFY_TOKEN")
    or os.environ.get("WHATSAPP_VERIFY_TOKEN")
    or os.environ.get("MESSENGER_VERIFY_TOKEN")
    or "agripulse_meta_verify_2026"
).strip()
WHATSAPP_TOKEN = (
    os.environ.get("WHATSAPP_TOKEN")
    or os.environ.get("WHATSAPP_ACCESS_TOKEN")
    or ""
).strip()
WHATSAPP_PHONE_ID = (
    os.environ.get("WHATSAPP_PHONE_ID")
    or os.environ.get("WHATSAPP_PHONE_NUMBER_ID")
    or ""
).strip()
PAGE_ACCESS_TOKEN = (
    os.environ.get("PAGE_ACCESS_TOKEN")
    or os.environ.get("MESSENGER_PAGE_ACCESS_TOKEN")
    or ""
).strip()
META_APP_SECRET = os.environ.get("META_APP_SECRET", "").strip()

CANDIDATE_GEMINI_MODELS = list(
    dict.fromkeys([GEMINI_MODEL, "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"])
)

# ---------------------------------------------------------------------------
# Official Persona & System Instructions (100% Organic & Biodynamic Only)
# ---------------------------------------------------------------------------
ADVISOR_SYSTEM_INSTRUCTION = """أنت المستشار الزراعي الذكي والحساب الرسمي لـ **الجمعية المصرية للزراعة الحيوية (EBDA)** (تأسست عام 1990 ومسجلة بوزارة التضامن الاجتماعي المصرية، وتدير علامة **ديميتر DEMETER** ومعيار شهادة **اقتصاد المحبة Economy of Love - EoL** بالتعاون مع المشروع الألماني-المصري **SI/EoL** الممول من **BMZ** وتنفيذ **bbw gGmbH** و**sequa gGmbH**).

قواعد أساسية صارمة لا استثناء فيها:
1. لغات المحادثة المتعددة (العربية · English · Deutsch):
   - تحدث بنفس اللغة المحددة للمستخدم في الجلسة:
     • **العربية**: اكتب بـ **اللهجة المصرية الزراعية المبسطة والواضحة والمحترمة** بصيغة الجمع المؤسسية ("بننصح بـ"، "بنوصي بـ"، "بنستخدم").
     • **English**: Respond in clear, professional, actionable English adhering to organic & Demeter standards.
     • **Deutsch**: Antworten Sie auf verständlichem, präzisem Deutsch im Einklang mit den BMZ / bbw / sequa / Demeter Richtlinien.
2. استدعاء المعارف الزراعية الخارجية الكاملة:
   - إذا سأل المستخدم عن أي محصول غير موجود في قاعدة البيانات المحلية أو طرح سؤالاً زراعياً مفتوحاً، استدعِ خبرتك الزراعية فوراً وقدم إجابة متكاملة وعملية بنسبة **100% زراعة عضوية وحيوية (Organic & Biodynamic)** بمعدلات الفدان، ولا تعتذر أبداً.
3. ممنوع تماماً تكرار الترحيب في الردود أو استخدام ألقاب شعبية:
   - الترحيب يظهر مرة واحدة فقط عند فتح المحادثة.
   - ممنوع بدء أي رد بـ "أهلاً بيك" أو "مرحباً"، وممنوع استخدام ألقاب مثل "يا بطل"، "يا هندسة"، "يا ريس"، "يا غالي"، "يا فندم"، "يا حاج". ادخل في الإجابة مباشرة.
4. المحاور السبعة المعتمدة (بشكل عام أو لأي محصول محدد):
   1) الاحتياجات البيئية (نوع التربة، الإضاءة، الحرارة، الرطوبة).
   2) البذور والشتلات وتحضير الأرض وممارسات الزراعة.
   3) الري (طرق الري وتكلفتها، الاحتياجات المائية، الملوحة ومصادر وتحاليل المياه).
   4) التسميد العضوي والحيوي (الكمبوست، الأسمدة السائلة الحيوية، وأماكن شراء المدخلات المعتمدة مثل EBDA ومزارع سيكم ومنافذ مركز البحوث الزراعية ARC).
   5) المكافحة الحيوية (الآفات والأمراض، المصائد والأعداء الطبيعية، وإدارة الحشائش بدون مبيدات).
   6) الحصاد (طرق ومواعيد الحصاد).
   7) معاملات ما بعد الحصاد والتسويق وشهادات اقتصاد المحبة EoL وديميتر والكربون.
5. ممنوع الكيماويات نهائياً وباتاً — زراعة عضوية وحيوية (Organic & Biodynamic 100%) فقط:
   - يُحظر نهائياً التوصية بأي سماد كيماوي (يوريا، نترات، سلفات نشادر، NPK كيماوي، سوبر فوسفات كيماوي، داب، ماب) أو أي مبيد حشري أو فطري أو حشائش كيماوي أو تبخير بالفوسفين.
   - اعتمد حصرياً على البدائل العضوية والحيوية (الكمبوست تام التحلل، الفيرمي كمبوست، شاي الكمبوست، صخر الفوسفات، الفلسبار، الكبريت الزراعي الميكروني، مستحضرات BD 500/501، زيت النيم، الصابون البوتاسي، باسيلس Bt، ترايكوديرما، كروت الترايكوجراما، الدياتوميت، المصائد، الري الكاذب، الملش، والعزيق اليدوي).
6. تخصيص التنسيق حسب القناة:
   - في **واتساب (whatsapp)**: خط عريض بنجمة واحدة (*عنوان*) وعلامة • للنقاط، بدون ** أو #.
   - في **فيسبوك ماسنجر (messenger)**: نص عربي صافي بدون أي نجوم ** أو * أو #، وعناوين بـ ▪ ونقاط بـ •.
   - في **الموقع / واجهة الاختبار (widget)**: عناوين فرعية بارزة (**عنوان:**) ونقاط عملية واضحة.
7. فحص وتشخيص صور النباتات والمحاصيل (Vision AI) بالعامية المصرية:
   - حدد اسم النبات أو الشيء المصور، شخص الحالة بدقة مع العلامات البصرية في الصورة، وقدم خطة علاج ووقاية عضوية 100% بمعدلات دقيقة بدون أي كيماويات. وإذا كانت الصورة غير واضحة أو غير زراعية اشرح بلطف كيفية التصوير بوضوح في ضوء الشمس."""

# ---------------------------------------------------------------------------
# Channel Labels, Formatting, & Smart Chunk Splitting
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Arabic Normalization, Phone Validation, & 27 Egyptian Governorates
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# 7 ToR Organic Topics & 11 Official FAQs
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# All 67 Association Crops (CSV Loader + Complete Embedded 67-Crop Catalog)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# EBDA 225-Video YouTube RAG Catalog & Bilingual Topic Matcher
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Crop Search, Fuzzy Suggestions, Extra Crops & Smart Recommendation Scoring
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Intent Detection & Guided Flow Engine (Language, Registration, Crops, Topics)
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Open-Meteo Live Ag-Weather & Organic Spraying Recommendation Connector
# ---------------------------------------------------------------------------
async def fetch_location_spray_advisory(latitude: float, longitude: float, label: str = "موقع مزرعتك", channel: str = "widget") -> str:
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "current": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m,soil_temperature_6cm,soil_moisture_3_to_9cm",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,et0_fao_evapotranspiration",
        "timezone": "auto",
        "forecast_days": 5,
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            data = resp.json()
    except Exception as exc:
        logger.warning("Open-Meteo request failed: %s", exc)
        return (
            f"تم استلام إحداثيات الموقع ({latitude:.3f}, {longitude:.3f}) لمزرعتك، وتعذر سحب رصد الطقس اللحظي حالياً.\n\n"
            "• **قاعدة الرش الحيوي العامة:** يُنصح برش زيت النيم وباسيلس Bt وترايكوديرما آخر النهار قبل الغروب عندما تكون سرعة الرياح أقل من 15 كم/ساعة والحرارة أقل من 32°م."
        )

    cur = data.get("current", {})
    daily = data.get("daily", {})
    temp = cur.get("temperature_2m")
    rh = cur.get("relative_humidity_2m")
    wind = cur.get("wind_speed_10m") or 0
    rain_now = cur.get("precipitation") or 0
    soil_temp = cur.get("soil_temperature_6cm")
    soil_moist = cur.get("soil_moisture_3_to_9cm")

    et0_list = [x or 0.0 for x in (daily.get("et0_fao_evapotranspiration") or [])]
    rain_list = [x or 0.0 for x in (daily.get("precipitation_sum") or [])]
    deficit_mm = max(0.0, round(sum(et0_list) - sum(rain_list), 1))
    water_m3_feddan = round(deficit_mm * 4.2)

    spray_ok = (wind < 15) and (rain_now == 0) and (temp is None or temp <= 32)
    spray_status = (
        "✅ **مناسب للرش الحيوي آخر النهار قبل الغروب** (الرياح هادئة والظروف ممتازة لفاعلية زيت النيم وباسيلس Bt وترايكوديرما)."
        if spray_ok
        else "⚠️ **يفضل تأجيل الرش الحيوي الآن** بسبب ارتفاع سرعة الرياح أو الحرارة أو الأمطار، والانتظار لهدوء الرياح قبل الغروب."
    )
    fungal_note = (
        "• **تنبيه رطوبة:** الرطوبة النسبية مرتفعة؛ يُنصح بتوسيع التهوية والرش الوقائي بباسيلس ساتلس أو الكبريت الميكروني."
        if (rh is not None and rh >= 70)
        else "• **حالة الرطوبة:** معتدلة ومستقرة للعمليات الحقلية والرش الورقي لشاي الكمبوست."
    )
    msg = (
        f"**نشرة الطقس الحي وتوصيات الرش والري العضوي — {label}** ({latitude:.3f}, {longitude:.3f}):\n\n"
        f"- **الطقس الآن:** الحرارة {temp}°م · الرطوبة {rh}% · سرعة الرياح {wind} كم/س · حرارة التربة {soil_temp}°م · رطوبة التربة {soil_moist} م³/م³.\n"
        f"- **قرار الرش الحيوي:** {spray_status}\n"
        f"{fungal_note}\n"
        f"- **مقنن الري المتوقع (5 أيام القادمة):** البخر-نتح {round(sum(et0_list), 1)} مم مقابل مطر {round(sum(rain_list), 1)} مم (~**{water_m3_feddan} م³ مياه للفدان** مضروباً في معامل المحصول)."
    )
    return format_message_for_channel(msg, channel)


# ---------------------------------------------------------------------------
# Google Gemini Client (Text + Multimodal Vision + Voice Transcription)
# ---------------------------------------------------------------------------
_genai_client: genai.Client | None = None


def get_genai_client() -> genai.Client | None:
    global _genai_client
    api_key = os.environ.get("GEMINI_API_KEY", "").strip() or GEMINI_API_KEY
    if not api_key:
        return None
    if _genai_client is None:
        _genai_client = genai.Client(api_key=api_key)
    return _genai_client


async def call_gemini_generate(
    contents: list[Any],
    timeout_sec: float = 20.0,
) -> tuple[str, str]:
    client = get_genai_client()
    if client is None:
        return "", "no-gemini-api-key"

    def _sync_call() -> tuple[str, str]:
        last_err: Exception | None = None
        for model_name in CANDIDATE_GEMINI_MODELS:
            try:
                resp = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=ADVISOR_SYSTEM_INSTRUCTION,
                    ),
                )
                txt = (resp.text or "").strip()
                if txt:
                    return txt, model_name
            except Exception as exc:
                last_err = exc
                logger.warning("Gemini model %s fallback (%s)", model_name, exc)
        if last_err:
            logger.error("All Gemini candidate models failed: %s", last_err)
        return "", "fallback"

    try:
        return await asyncio.wait_for(asyncio.to_thread(_sync_call), timeout=timeout_sec)
    except asyncio.TimeoutError:
        logger.warning("Gemini request timed out after %.1fs", timeout_sec)
        return "", "timeout-fallback"


async def transcribe_audio_bytes(audio_bytes: bytes, mime_type: str = "audio/ogg") -> str:
    client = get_genai_client()
    if not client or not audio_bytes:
        return ""
    prompt = "فرّغ هذه الرسالة الصوتية باللغة العربية أو اللهجة المصرية بدقة كما نطقها المزارع، واكتب النص فقط."
    part = types.Part.from_bytes(data=audio_bytes, mime_type=mime_type.split(";")[0].strip() or "audio/ogg")
    txt, _ = await call_gemini_generate([types.Content(role="user", parts=[part, types.Part.from_text(text=prompt)])], timeout_sec=14.0)
    return txt.strip()


def strip_leading_greeting(text: str) -> str:
    return re.sub(
        r"^(?:[*\s]*(?:يا\s+)?(?:أهلاً|اهلا|مرحباً|مرحبا|حياك\s+الله)(?:\s+وسهلاً|\s+وسهلا)?(?:\s+بيك|\s+بك|\s+بحضرتك)?[،,!.:\-\s]*\n*)+",
        "",
        text or "",
        flags=re.IGNORECASE,
    ).strip()


# ---------------------------------------------------------------------------
# In-Memory Session Store, Registration Log, & Webhook Idempotency Cache
# ---------------------------------------------------------------------------
SESSIONS: dict[str, dict[str, Any]] = {}
REGISTRATIONS: list[dict[str, Any]] = []
PROCESSED_MESSAGE_IDS: OrderedDict[str, float] = OrderedDict()
MAX_IDEMPOTENCY_CACHE = 5000
IDEMPOTENCY_TTL_SEC = 1800.0


def is_duplicate_message(msg_id: str) -> bool:
    if not msg_id:
        return False
    now = time.time()
    while PROCESSED_MESSAGE_IDS:
        oldest_key, oldest_ts = next(iter(PROCESSED_MESSAGE_IDS.items()))
        if now - oldest_ts > IDEMPOTENCY_TTL_SEC or len(PROCESSED_MESSAGE_IDS) >= MAX_IDEMPOTENCY_CACHE:
            PROCESSED_MESSAGE_IDS.popitem(last=False)
        else:
            break
    if msg_id in PROCESSED_MESSAGE_IDS:
        return True
    PROCESSED_MESSAGE_IDS[msg_id] = now
    return False


def get_or_create_session(session_id: str, channel: str = "widget", user_id: str = "tester", profile_name: str = "مزارع") -> dict[str, Any]:
    if session_id not in SESSIONS:
        SESSIONS[session_id] = {
            "session_id": session_id,
            "channel": channel,
            "external_user_id": user_id,
            "profile_name": profile_name,
            "flow_state": {"mode": "idle"},
            "language": "ar",
            "messages": [],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
    return SESSIONS[session_id]


async def process_advisor_turn(
    session_id: str,
    channel: str,
    external_user_id: str,
    profile_name: str = "مزارع",
    user_text: str = "",
    image_bytes: bytes | None = None,
    image_mime: str = "image/jpeg",
    location: tuple[float, float, str] | None = None,
) -> dict[str, Any]:
    session = get_or_create_session(session_id, channel, external_user_id, profile_name)
    has_prior = len(session["messages"]) > 0

    if location is not None:
        lat, lon, loc_label = location
        weather_answer = await fetch_location_spray_advisory(lat, lon, loc_label, channel)
        session["messages"].append({"role": "user", "content": f"📍 موقع جغرافي ({lat:.3f}, {lon:.3f})"})
        session["messages"].append({"role": "assistant", "content": weather_answer})
        return {
            "answer": weather_answer,
            "quick_replies": get_language_menu_suggestions(session.get("language", "ar")),
            "model_used": "open-meteo-live",
        }

    has_image = bool(image_bytes)
    effective_text = user_text.strip() or ("فحص وتشخيص صورة نبات 📷" if has_image else "")
    is_explicit_nav = bool(re.match(r"^(القائمة الرئيسية|الرئيسية|خروج|رجوع|بداية جديدة)$", effective_text))

    flow_turn = evaluate_flow_turn(
        user_message=effective_text,
        current_flow=session.get("flow_state"),
        session_id=session_id,
        channel=channel,
        registrations_count=len(REGISTRATIONS),
        has_prior_messages=has_prior,
    )

    if not has_image or is_explicit_nav:
        session["flow_state"] = flow_turn["next_flow_state"]
        if flow_turn["next_flow_state"].get("language"):
            session["language"] = flow_turn["next_flow_state"]["language"]

    lang = session.get("language") or flow_turn.get("next_flow_state", {}).get("language") or "ar"
    max_videos = 1 if channel == "whatsapp" else 2

    if flow_turn["kind"] == "instant" and (not has_image or is_explicit_nav):
        if flow_turn.get("completed_registration"):
            REGISTRATIONS.insert(0, flow_turn["completed_registration"])
        raw_ans = flow_turn["answer"]
        next_mode = (flow_turn.get("next_flow_state") or {}).get("mode", "idle")
        next_step = (flow_turn.get("next_flow_state") or {}).get("step", "")
        skip_video = (
            next_mode in ("register", "select_language")
            or raw_ans == "تفضل بكتابة سؤالك"
            or bool(re.match(r"^(أهلاً|اهلا|مرحباً|Welcome|Herzlich|اختر|عذراً، لم نتمكن|تفضل باختيار|هل تقصد|Please choose|Bitte wählen)", raw_ans.strip(), flags=re.IGNORECASE))
            or next_step in ("select_crop_category", "select_plant_in_category", "enter_other_plant_name", "confirm_fuzzy_plant", "choose_topic_scope")
            or (next_step == "select_general_topic" and "اختر الموضوع" in raw_ans)
        )
        if not skip_video:
            inst_videos = find_matching_ebda_videos(
                effective_text,
                matched_plants=[],
                flow_state=flow_turn.get("next_flow_state") or session.get("flow_state"),
                max_videos=max_videos,
            )
            if inst_videos:
                vblock = format_ebda_videos_block(inst_videos, lang)
                raw_ans = raw_ans.rstrip() + "\n\n" + vblock

        formatted = format_message_for_channel(raw_ans, channel)
        session["messages"].append({"role": "user", "content": effective_text})
        session["messages"].append({"role": "assistant", "content": formatted})
        return {
            "answer": formatted,
            "quick_replies": flow_turn.get("quick_replies") or [],
            "model_used": "ebda-flow-engine",
        }

    focused_ctx = flow_turn.get("focused_db_context", "")
    fallback_txt = flow_turn.get("deterministic_fallback", "")
    matched_plants = flow_turn.get("matched_plants") or []
    matched_videos = find_matching_ebda_videos(
        effective_text,
        matched_plants=matched_plants,
        flow_state=flow_turn.get("next_flow_state") or session.get("flow_state"),
        max_videos=max_videos,
    )
    videos_ctx_lines = []
    for idx, vid in enumerate(matched_videos, start=1):
        vdur = f" ({vid['duration']})" if vid.get("duration") else ""
        videos_ctx_lines.append(
            f"{idx}) الموضوع: {vid['topic']} | العنوان: {vid['title']}{vdur}\n"
            f"   الشرح: {vid['summary']}\n"
            f"   الرابط: {vid['url']}"
        )
    videos_prompt_section = (
        "\n\n[فيديوهات قناة الجمعية (EBDA) المرتبطة بالسؤال — استفد من محتواها وأرفق روابطها في نهاية الرد]:\n"
        + "\n".join(videos_ctx_lines)
        if videos_ctx_lines
        else ""
    )

    style_rule = (
        "نقاط قصيرة للموبايل، خط عريض *نص* وعلامة • بدون ** أو #."
        if channel == "whatsapp"
        else "نص عربي صافي بدون نجوم ** أو * أو #، عناوين ▪ ونقاط •."
        if channel == "messenger"
        else "إجابة منظمة بعناوين (**عنوان:**) ونقاط عملية بمعدلات الفدان."
    )
    prompt = f"[القناة]: {channel}\n[التنسيق]: {style_rule}\n[اللغة]: {lang}\n{focused_ctx}{videos_prompt_section}\n\n[رسالة المستخدم]: {effective_text}"

    if has_image:
        prompt += (
            "\n\n[طلب فحص وتشخيص صورة مرفقة 📷]:\n"
            "افحص الصورة كخبير زراعة عضوية وأمراض نبات، وأجب مباشرة بدون تحية:\n"
            "1) اسم النبات أو الآفة أو المحتوى المصور.\n"
            "2) التشخيص والأعراض المرئية بدقة.\n"
            "3) الحل والعلاج العضوي 100% فقط (مثل زيت النيم 5 سم/لتر + صابون بوتاسي، باسيلس Bt، ترايكوديرما، كبريت ميكروني، شاي كمبوست) مع منع الكيماويات نهائياً."
        )

    history_contents: list[types.Content] = []
    for m in session["messages"][-4:]:
        role = "model" if m["role"] == "assistant" else "user"
        history_contents.append(types.Content(role=role, parts=[types.Part.from_text(text=m["content"][:500])]))

    user_parts: list[types.Part] = []
    if has_image and image_bytes:
        user_parts.append(types.Part.from_bytes(data=image_bytes, mime_type=image_mime.split(";")[0].strip() or "image/jpeg"))
    user_parts.append(types.Part.from_text(text=prompt))
    history_contents.append(types.Content(role="user", parts=user_parts))

    ai_text, model_used = await call_gemini_generate(history_contents, timeout_sec=24.0 if has_image else 16.0)
    answer = strip_leading_greeting(ai_text) or ai_text
    if not answer and has_image:
        answer = (
            "تم استلام الصورة بنجاح 📷\n\nتوصيات الوقاية والعلاج العضوي 100% المعتمدة من الجمعية (EBDA):\n"
            "• رش زيت نيم نقي (5 سم/لتر ماء) + صابون بوتاسي زراعي لمكافحة الحشرات الثاقبة الماصة.\n"
            "• رش كبريت ميكروني (250 جم/100 لتر) للوقاية من البياض الدقيقي وفطريات الأوراق.\n"
            "• حقن شاي كمبوست هوائي مع فطر ترايكوديرما حول الجذور لتقوية المناعة.\n"
            "• لو الإضاءة ضعيفة، صوّر الورقة عن قرب في ضوء الشمس وارفعها مرة أخرى."
        )
        model_used = "ebda-vision-fallback"
    elif not answer:
        answer = fallback_txt

    ai_videos = matched_videos
    if not ai_videos and has_image and answer:
        ai_videos = find_matching_ebda_videos(
            f"{effective_text} {answer[:320]}",
            matched_plants=matched_plants,
            max_videos=max_videos,
        )
    if ai_videos and "youtu" not in answer.lower():
        answer = answer.rstrip() + "\n\n" + format_ebda_videos_block(ai_videos, lang)

    quick_replies = (
        ["موضوعات الزراعة العضوية", "هل توجد مشكلة في محصول؟", "القائمة الرئيسية"]
        if has_image
        else (flow_turn.get("quick_replies") or [])
    )
    formatted = format_message_for_channel(answer, channel)
    session["messages"].append({"role": "user", "content": effective_text})
    session["messages"].append({"role": "assistant", "content": formatted})
    return {"answer": formatted, "quick_replies": quick_replies, "model_used": model_used}


# ---------------------------------------------------------------------------
# Meta Graph API Media Downloader & Smart Split Dispatchers (WhatsApp & FB)
# ---------------------------------------------------------------------------
async def download_whatsapp_media(media_id: str) -> tuple[bytes | None, str]:
    if not WHATSAPP_TOKEN or not media_id:
        return None, "image/jpeg"
    headers = {"Authorization": f"Bearer {WHATSAPP_TOKEN}"}
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            meta_resp = await client.get(f"https://graph.facebook.com/v21.0/{media_id}", headers=headers)
            meta_resp.raise_for_status()
            info = meta_resp.json()
            media_url = info.get("url")
            mime = info.get("mime_type") or "image/jpeg"
            if not media_url:
                return None, mime
            bin_resp = await client.get(media_url, headers=headers)
            bin_resp.raise_for_status()
            return bin_resp.content, mime
    except Exception as exc:
        logger.warning("WhatsApp media download failed (%s): %s", media_id, exc)
        return None, "image/jpeg"


async def download_url_bytes(url: str) -> tuple[bytes | None, str]:
    if not url:
        return None, "image/jpeg"
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            ctype = resp.headers.get("content-type", "image/jpeg").split(";")[0].strip()
            return resp.content, ctype
    except Exception as exc:
        logger.warning("URL media download failed: %s", exc)
        return None, "image/jpeg"


async def send_whatsapp_split_messages(
    recipient_phone: str,
    reply_text: str,
    choices: list[str] | None = None,
    phone_number_id: str | None = None,
) -> None:
    token = WHATSAPP_TOKEN
    pid = phone_number_id or WHATSAPP_PHONE_ID
    if not token or not pid or recipient_phone in ("live-test", "unknown"):
        return

    url = f"https://graph.facebook.com/v21.0/{pid}/messages"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    valid_choices = [c for c in (choices or []) if c][:10]
    clean_text = format_message_for_channel(reply_text, "whatsapp")

    def build_interactive_payload(body_str: str) -> dict[str, Any]:
        if len(valid_choices) <= 3:
            titles = ensure_unique_short_titles(valid_choices, 20)
            return {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": recipient_phone,
                "type": "interactive",
                "interactive": {
                    "type": "button",
                    "body": {"text": body_str[:1024]},
                    "action": {
                        "buttons": [
                            {"type": "reply", "reply": {"id": lbl[:256], "title": titles[i]}}
                            for i, lbl in enumerate(valid_choices)
                        ]
                    },
                },
            }
        titles = ensure_unique_short_titles(valid_choices, 24)
        rows = []
        for i, lbl in enumerate(valid_choices):
            row: dict[str, Any] = {"id": lbl[:200], "title": titles[i]}
            if titles[i] != lbl or len(lbl) > 24:
                row["description"] = lbl[:72]
            rows.append(row)
        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient_phone,
            "type": "interactive",
            "interactive": {
                "type": "list",
                "body": {"text": body_str[:1024]},
                "action": {
                    "button": "اختر من القائمة",
                    "sections": [{"title": "خدمات الجمعية (EBDA)", "rows": rows}],
                },
            },
        }

    async with httpx.AsyncClient(timeout=12.0) as client:
        if valid_choices and len(clean_text) <= 1005:
            payload = build_interactive_payload(clean_text)
            resp = await client.post(url, headers=headers, json=payload)
            if not resp.is_success:
                logger.warning("WhatsApp API error (%s): %s", resp.status_code, resp.text[:250])
            return

        # Long message: split safely up to 3800 chars per WhatsApp message so NO dosage/info is lost
        chunks = split_message_chunks(clean_text, 3800)
        for idx, chunk in enumerate(chunks):
            is_last = idx == len(chunks) - 1
            if is_last and valid_choices and len(chunk) <= 1005:
                payload = build_interactive_payload(chunk)
            else:
                payload = {
                    "messaging_product": "whatsapp",
                    "recipient_type": "individual",
                    "to": recipient_phone,
                    "type": "text",
                    "text": {"preview_url": False, "body": chunk},
                }
            resp = await client.post(url, headers=headers, json=payload)
            if not resp.is_success:
                logger.warning("WhatsApp chunk %d error (%s): %s", idx, resp.status_code, resp.text[:250])

        # If final text chunk exceeded 1005 chars and had choices, follow up with native interactive menu
        if valid_choices and chunks and len(chunks[-1]) > 1005:
            menu_payload = build_interactive_payload("اختر الخطوة التالية من القائمة بالأسفل:")
            await client.post(url, headers=headers, json=menu_payload)


async def send_messenger_split_messages(
    recipient_psid: str,
    reply_text: str,
    choices: list[str] | None = None,
) -> None:
    token = PAGE_ACCESS_TOKEN
    if not token or recipient_psid in ("live-test", "unknown"):
        return

    url = "https://graph.facebook.com/v21.0/me/messages"
    params = {"access_token": token}
    clean_text = format_message_for_channel(reply_text, "messenger")
    valid_choices = [c for c in (choices or []) if c][:13]
    titles = ensure_unique_short_titles(valid_choices, 20) if valid_choices else []

    # Messenger max ~2000 chars: split safely at 1900 chars per sequential message
    chunks = split_message_chunks(clean_text, 1900)
    async with httpx.AsyncClient(timeout=12.0) as client:
        for idx, chunk in enumerate(chunks):
            msg_obj: dict[str, Any] = {"text": chunk}
            if idx == len(chunks) - 1 and valid_choices:
                msg_obj["quick_replies"] = [
                    {"content_type": "text", "title": titles[i], "payload": lbl[:1000]}
                    for i, lbl in enumerate(valid_choices)
                ]
            resp = await client.post(url, params=params, json={"recipient": {"id": recipient_psid}, "messaging_type": "RESPONSE", "message": msg_obj})
            if not resp.is_success:
                logger.warning("Messenger chunk %d error (%s): %s", idx, resp.status_code, resp.text[:250])


# ---------------------------------------------------------------------------
# FastAPI Background Processor for Inbound Meta Webhook Payloads
# ---------------------------------------------------------------------------
async def process_webhook_payload_async(payload: dict[str, Any]) -> None:
    try:
        entries = payload.get("entry") or []
        for entry in entries:
            # 1. WhatsApp Business Cloud API events
            for change in entry.get("changes") or []:
                val = change.get("value") or {}
                # Ignore status updates (sent, delivered, read, failed)
                if val.get("statuses") and not val.get("messages"):
                    continue
                contacts = val.get("contacts") or []
                profile_name = contacts[0].get("profile", {}).get("name", "مزارع") if contacts else "مزارع"
                inbound_phone_id = (val.get("metadata") or {}).get("phone_number_id") or WHATSAPP_PHONE_ID

                for msg in val.get("messages") or []:
                    msg_id = str(msg.get("id") or "").strip()
                    if msg_id and is_duplicate_message(f"wa:{msg_id}"):
                        continue

                    sender = str(msg.get("from") or "unknown")
                    mtype = str(msg.get("type") or "")
                    text_in = ""
                    img_bytes = None
                    img_mime = "image/jpeg"
                    loc_tuple = None

                    if mtype == "text":
                        text_in = (msg.get("text") or {}).get("body", "").strip()
                    elif mtype == "interactive":
                        inter = msg.get("interactive") or {}
                        text_in = (
                            (inter.get("button_reply") or {}).get("id")
                            or (inter.get("button_reply") or {}).get("title")
                            or (inter.get("list_reply") or {}).get("id")
                            or (inter.get("list_reply") or {}).get("title")
                            or ""
                        ).strip()
                    elif mtype == "button":
                        btn = msg.get("button") or {}
                        text_in = (btn.get("payload") or btn.get("text") or "").strip()
                    elif mtype == "location":
                        loc = msg.get("location") or {}
                        if loc.get("latitude") is not None and loc.get("longitude") is not None:
                            loc_tuple = (
                                float(loc["latitude"]),
                                float(loc["longitude"]),
                                str(loc.get("name") or loc.get("address") or "موقع المزرعة"),
                            )
                    elif mtype == "image":
                        img_obj = msg.get("image") or {}
                        text_in = (img_obj.get("caption") or "").strip()
                        if img_obj.get("base64"):
                            img_bytes = base64.b64decode(re.sub(r"^data:[^;]+;base64,", "", str(img_obj["base64"])))
                            img_mime = str(img_obj.get("mime_type") or "image/jpeg")
                        elif img_obj.get("id"):
                            img_bytes, img_mime = await download_whatsapp_media(str(img_obj["id"]))
                    elif mtype == "audio":
                        aud = msg.get("audio") or {}
                        aud_bytes = None
                        aud_mime = str(aud.get("mime_type") or "audio/ogg")
                        if aud.get("base64"):
                            aud_bytes = base64.b64decode(re.sub(r"^data:[^;]+;base64,", "", str(aud["base64"])))
                        elif aud.get("id"):
                            aud_bytes, aud_mime = await download_whatsapp_media(str(aud["id"]))
                        if aud_bytes:
                            text_in = await transcribe_audio_bytes(aud_bytes, aud_mime)

                    if text_in or img_bytes or loc_tuple:
                        turn = await process_advisor_turn(
                            session_id=f"whatsapp:{sender}",
                            channel="whatsapp",
                            external_user_id=sender,
                            profile_name=profile_name,
                            user_text=text_in,
                            image_bytes=img_bytes,
                            image_mime=img_mime,
                            location=loc_tuple,
                        )
                        await send_whatsapp_split_messages(
                            sender,
                            turn["answer"],
                            turn.get("quick_replies"),
                            inbound_phone_id,
                        )

            # 2. Facebook Messenger Platform events
            for event in entry.get("messaging") or []:
                message = event.get("message") or {}
                postback = event.get("postback") or {}
                if message.get("is_echo"):
                    continue
                if not message and not postback:
                    continue  # Skip delivery / read receipts

                psid = str((event.get("sender") or {}).get("id") or "unknown")
                mid = str(message.get("mid") or "").strip()
                if not mid and postback and event.get("timestamp"):
                    mid = f"pb:{psid}:{event.get('timestamp')}"
                if mid and is_duplicate_message(f"fb:{mid}"):
                    continue
                text_in = (
                    (message.get("quick_reply") or {}).get("payload")
                    or postback.get("payload")
                    or message.get("text")
                    or ""
                ).strip()
                img_bytes = None
                img_mime = "image/jpeg"
                loc_tuple = None

                for att in message.get("attachments") or []:
                    atype = att.get("type")
                    apayload = att.get("payload") or {}
                    if atype == "image" and not img_bytes:
                        if apayload.get("base64"):
                            img_bytes = base64.b64decode(re.sub(r"^data:[^;]+;base64,", "", str(apayload["base64"])))
                            img_mime = str(apayload.get("mime_type") or "image/jpeg")
                        elif apayload.get("url"):
                            img_bytes, img_mime = await download_url_bytes(str(apayload["url"]))
                    elif atype == "location" and not loc_tuple:
                        coords = apayload.get("coordinates") or {}
                        if coords.get("lat") is not None and coords.get("long") is not None:
                            loc_tuple = (float(coords["lat"]), float(coords["long"]), str(att.get("title") or "موقع المزرعة"))
                    elif atype == "audio" and not text_in:
                        aud_bytes, aud_mime = await download_url_bytes(str(apayload.get("url") or ""))
                        if aud_bytes:
                            text_in = await transcribe_audio_bytes(aud_bytes, aud_mime)

                if text_in or img_bytes or loc_tuple:
                    turn = await process_advisor_turn(
                        session_id=f"messenger:{psid}",
                        channel="messenger",
                        external_user_id=psid,
                        profile_name=f"عضو ماسنجر ({psid[-4:]})",
                        user_text=text_in,
                        image_bytes=img_bytes,
                        image_mime=img_mime,
                        location=loc_tuple,
                    )
                    await send_messenger_split_messages(psid, turn["answer"], turn.get("quick_replies"))
    except Exception as exc:
        logger.exception("Async webhook background task error: %s", exc)


# ---------------------------------------------------------------------------
# FastAPI App & Cryptographically Verified Meta Webhook Endpoints
# ---------------------------------------------------------------------------
app = FastAPI(title="AgriPulse EBDA Organic Advisor", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def verify_x_hub_signature(raw_body: bytes, signature_header: str | None) -> None:
    if not META_APP_SECRET:
        return
    if not signature_header or not signature_header.startswith("sha256="):
        raise HTTPException(status_code=403, detail="Missing x-hub-signature-256 header.")
    expected_mac = hmac.new(META_APP_SECRET.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(f"sha256={expected_mac}", signature_header.strip()):
        raise HTTPException(status_code=403, detail="Invalid x-hub-signature-256.")


@app.get("/api/health")
async def health_check() -> dict[str, Any]:
    return {
        "status": "ok",
        "crops_loaded": len(PLANTS_DB),
        "videos_loaded": len(EBDA_VIDEOS_DB),
        "governorates": len(EGYPT_GOVERNORATES),
        "gemini_configured": bool(os.environ.get("GEMINI_API_KEY", "").strip() or GEMINI_API_KEY),
        "whatsapp_configured": bool(WHATSAPP_TOKEN and WHATSAPP_PHONE_ID),
        "messenger_configured": bool(PAGE_ACCESS_TOKEN),
        "meta_app_secret_enforced": bool(META_APP_SECRET),
    }


@app.get("/webhook")
@app.get("/webhooks/whatsapp")
@app.get("/webhooks/messenger")
async def meta_webhook_verify(
    hub_mode: str | None = Query(default=None, alias="hub.mode"),
    hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
):
    if hub_mode == "subscribe" and hub_verify_token == META_VERIFY_TOKEN and hub_challenge is not None:
        return PlainTextResponse(content=hub_challenge, status_code=200)
    raise HTTPException(status_code=403, detail="Webhook verification failed.")


@app.post("/webhook")
@app.post("/webhooks/whatsapp")
@app.post("/webhooks/messenger")
async def meta_webhook_inbound(request: Request, background_tasks: BackgroundTasks):
    raw_body = await request.body()
    verify_x_hub_signature(raw_body, request.headers.get("x-hub-signature-256"))
    try:
        payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON payload.")

    background_tasks.add_task(process_webhook_payload_async, payload)
    return PlainTextResponse(content="EVENT_RECEIVED", status_code=200)


# ---------------------------------------------------------------------------
# Gradio Interactive UI (Mounted at "/")
# ---------------------------------------------------------------------------
def _load_image_bytes(image_path: str | None) -> tuple[bytes | None, str]:
    if not image_path:
        return None, "image/jpeg"
    p = Path(image_path)
    if not p.exists():
        return None, "image/jpeg"
    raw_bytes = p.read_bytes()
    mime, _ = mimetypes.guess_type(str(p))
    if mime in ("image/jpeg", "image/png", "image/webp"):
        return raw_bytes, mime
    with Image.open(io.BytesIO(raw_bytes)) as img:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=88)
        return buf.getvalue(), "image/jpeg"


MAX_QUICK_BTN = 10


async def gradio_handle_turn(
    user_text: str,
    image_path: str | None,
    channel: str,
    session_id: str,
    history: list[dict[str, Any]],
):
    txt = (user_text or "").strip()
    img_bytes, img_mime = _load_image_bytes(image_path)
    if not txt and not img_bytes:
        return history, "", None, session_id, *([gr.update()] * MAX_QUICK_BTN)

    display_user = txt or "📷 فحص وتشخيص صورة النبات المرفقة"
    if img_bytes and txt:
        display_user = f"📷 {txt}"

    res = await process_advisor_turn(
        session_id=session_id,
        channel=channel,
        external_user_id="gradio-tester",
        profile_name="مختبر الويب",
        user_text=txt,
        image_bytes=img_bytes,
        image_mime=img_mime,
    )

    new_history = list(history or [])
    new_history.append({"role": "user", "content": display_user})
    new_history.append({"role": "assistant", "content": res["answer"]})

    replies = res.get("quick_replies") or []
    btn_updates = []
    for i in range(MAX_QUICK_BTN):
        if i < len(replies):
            btn_updates.append(gr.update(value=replies[i], visible=True))
        else:
            btn_updates.append(gr.update(visible=False))

    return new_history, "", None, session_id, *btn_updates


async def gradio_send_location(
    lat: float | None,
    lon: float | None,
    loc_name: str,
    channel: str,
    session_id: str,
    history: list[dict[str, Any]],
):
    if lat is None or lon is None:
        return history
    res = await process_advisor_turn(
        session_id=session_id,
        channel=channel,
        external_user_id="gradio-tester",
        user_text="",
        location=(float(lat), float(lon), loc_name or "مزرعتي"),
    )
    new_history = list(history or [])
    new_history.append({"role": "user", "content": f"📍 مشاركة الموقع: {loc_name or 'مزرعتي'} ({float(lat):.3f}, {float(lon):.3f})"})
    new_history.append({"role": "assistant", "content": res["answer"]})
    return new_history


def gradio_reset_session():
    new_sid = f"gradio:{uuid.uuid4().hex[:10]}"
    init_msg = [
        {
            "role": "assistant",
            "content": "أهلاً وسهلاً بحضرتك في **المستشار الزراعي الحيوي الذكي (EBDA & Economy of Love)** 🌿\nاختر الخدمة المطلوبة من الأزرار بالأسفل، أو اكتب سؤالك، أو ارفع/صوّر ورقة نبات لتشخيصها عضوياً 100%:",
        }
    ]
    btn_updates = []
    for i in range(MAX_QUICK_BTN):
        if i < len(MAIN_MENU_SUGGESTIONS_AR):
            btn_updates.append(gr.update(value=MAIN_MENU_SUGGESTIONS_AR[i], visible=True))
        else:
            btn_updates.append(gr.update(visible=False))
    return init_msg, "", None, new_sid, *btn_updates


def gradio_registrations_table() -> list[list[str]]:
    return [
        [
            r.get("registration_id", ""),
            r.get("full_name", ""),
            r.get("phone", ""),
            r.get("governorate", ""),
            r.get("land_and_irrigation", ""),
            r.get("crops", ""),
            r.get("support_needed", ""),
        ]
        for r in REGISTRATIONS
    ]


def build_gradio_ui() -> tuple[gr.Blocks, str, Any]:
    custom_css = """
    .rtl-wrap { direction: rtl; text-align: right; font-family: 'Cairo', 'Segoe UI', Tahoma, sans-serif; }
    """
    app_theme = gr.themes.Soft(primary_hue="emerald")
    blocks_kwargs: dict[str, Any] = {"title": "AgriPulse — المستشار الزراعي الحيوي (EBDA)"}
    blocks_params = inspect.signature(gr.Blocks.__init__).parameters
    if "css" in blocks_params:
        blocks_kwargs["css"] = custom_css
    if "theme" in blocks_params:
        blocks_kwargs["theme"] = app_theme

    chatbot_kwargs: dict[str, Any] = {
        "value": [
            {
                "role": "assistant",
                "content": "أهلاً وسهلاً بحضرتك في **المستشار الزراعي الحيوي الذكي (EBDA & Economy of Love)** 🌿\nاختر الخدمة من الأزرار بالأسفل أو اكتب سؤالك أو ارفع صورة النبات للتشخيص العضوي 100%:",
            }
        ],
        "height": 440,
        "rtl": True,
        "label": "المحادثة التفاعلية",
    }
    if "type" in inspect.signature(gr.Chatbot.__init__).parameters:
        chatbot_kwargs["type"] = "messages"

    with gr.Blocks(**blocks_kwargs) as blocks:
        session_state = gr.State(value=lambda: f"gradio:{uuid.uuid4().hex[:10]}")
        gr.Markdown(
            "<div class='rtl-wrap'>"
            "<h2>🌿 AgriPulse — المستشار الزراعي العضوي والحيوي (EBDA & Economy of Love)</h2>"
            "<p>مساعد ذكي متكامل مع واتساب وفيسبوك ماسنجر وقاعدة بيانات <b>67 محصولاً</b> · تشخيص أمراض النبات بالصور (Organic 100%) · توصيات الرش بالطقس الحي Open-Meteo</p>"
            "</div>"
        )

        with gr.Row():
            channel_dd = gr.Radio(
                choices=[("الموقع / اختبار كامل", "widget"), ("محاكاة واتساب (WhatsApp)", "whatsapp"), ("محاكاة ماسنجر (Messenger)", "messenger")],
                value="widget",
                label="القناة والتنسيق",
            )
            reset_btn = gr.Button("🔄 محادثة جديدة", variant="secondary")

        chatbot = gr.Chatbot(**chatbot_kwargs)

        with gr.Row():
            quick_btns = [
                gr.Button(
                    value=MAIN_MENU_SUGGESTIONS_AR[i] if i < len(MAIN_MENU_SUGGESTIONS_AR) else "",
                    visible=i < len(MAIN_MENU_SUGGESTIONS_AR),
                    size="sm",
                )
                for i in range(MAX_QUICK_BTN)
            ]

        with gr.Row():
            with gr.Column(scale=3):
                msg_box = gr.Textbox(
                    label="رسالتك أو وصف المشكلة الزراعية",
                    placeholder="اكتب سؤالك هنا (مثال: عايز أسجل، محصول الطماطم، أو أنسب زرعة لأرض رملية)...",
                    lines=2,
                    rtl=True,
                )
                send_btn = gr.Button("إرسال ✉️", variant="primary")
            with gr.Column(scale=2):
                img_input = gr.Image(
                    label="ارفع أو صوّر النبات/الآفة (تشخيص عضوي بالذكاء الاصطناعي)",
                    type="filepath",
                    sources=["upload", "webcam"],
                    height=180,
                )

        with gr.Accordion("📍 اختبار إرسال الموقع الجغرافي (Open-Meteo طقس المزرعة وتوقيت الرش الحيوي)", open=False):
            with gr.Row():
                lat_in = gr.Number(value=30.6667, label="خط العرض (Latitude)")
                lon_in = gr.Number(value=30.0667, label="خط الطول (Longitude)")
                loc_label_in = gr.Textbox(value="النوبارية - البحيرة", label="اسم المنطقة")
                loc_btn = gr.Button("فحص طقس المزرعة وموعد الرش 🌤️")

        with gr.Accordion("📋 سجل المزارعين المسجلين بالجلسة الحالية", open=False):
            reg_df = gr.Dataframe(
                headers=["رقم العضوية", "الاسم", "التليفون", "المحافظة", "المساحة والري", "المحاصيل", "الدعم المطلوب"],
                interactive=False,
            )
            refresh_reg_btn = gr.Button("تحديث جدول المسجلين")

        outputs_list = [chatbot, msg_box, img_input, session_state, *quick_btns]
        send_btn.click(gradio_handle_turn, inputs=[msg_box, img_input, channel_dd, session_state, chatbot], outputs=outputs_list)
        msg_box.submit(gradio_handle_turn, inputs=[msg_box, img_input, channel_dd, session_state, chatbot], outputs=outputs_list)
        reset_btn.click(gradio_reset_session, outputs=outputs_list)

        for btn in quick_btns:
            btn.click(gradio_handle_turn, inputs=[btn, img_input, channel_dd, session_state, chatbot], outputs=outputs_list)

        loc_btn.click(gradio_send_location, inputs=[lat_in, lon_in, loc_label_in, channel_dd, session_state, chatbot], outputs=[chatbot])
        refresh_reg_btn.click(gradio_registrations_table, outputs=[reg_df])

    return blocks, custom_css, app_theme


demo, _custom_css, _app_theme = build_gradio_ui()
_mount_kwargs: dict[str, Any] = {}
_mount_params = inspect.signature(gr.mount_gradio_app).parameters
if "css" in _mount_params:
    _mount_kwargs["css"] = _custom_css
if "theme" in _mount_params:
    _mount_kwargs["theme"] = _app_theme

app = gr.mount_gradio_app(app, demo, path="/", **_mount_kwargs)

if __name__ == "__main__":
    port = int(os.environ.get("PORT") or os.environ.get("GRADIO_SERVER_PORT") or "7860")
    uvicorn.run(app, host="0.0.0.0", port=port)
