"""AgriPulse FastAPI application: retrieval-first advisor + verified multi-channel webhooks."""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import BackgroundTasks, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from .admin_dashboard import aggregate, render_csv, render_dashboard
from . import demo_data, organic_guard
from .answers import (
    axis_gap_answer,
    for_speech,
    engineer_closing,
    engineer_phone,
    finalize_answer,
    should_close,
    with_engineer_closing,
)
from .answers import SOURCES_IN_ANSWER
from .i18n import (
    DEMO_LABEL,
    EMPTY_MESSAGE,
    RATE_LIMITED,
    canonical_label,
    detect_language,
    detect_script_language,
    label_enabled,
    label_title,
    t,
)
from .rate_limit import key_for, limiter
from .widget_embed import WIDGET_JS, render_embed_page
from .channels import (
    dispatch_messenger_audio,
    dispatch_messenger_reply,
    dispatch_whatsapp_audio,
    dispatch_whatsapp_reply,
    parse_messenger_inbound,
    parse_payload,
    parse_whatsapp_inbound,
    verify_meta_signature,
    verify_meta_webhook,
)
from .axis_intent import detect_axes
from .config import GENERATION_FALLBACK_MODELS, settings
from .external_connectors import sync_isric_soilgrids_profile, sync_open_meteo_ag_weather
from .flow_engine import evaluate_flow_turn
from .handoff import (
    REASON_ASKED,
    REASON_BEYOND_ORGANIC,
    ack as handoff_ack,
    destination as handoff_destination,
    detect as is_handoff_request,
    notification as handoff_notification,
    split_marker as split_escalation_marker,
)
from .idempotency import is_duplicate
from .media import download_url_bytes, download_whatsapp_media, transcribe_audio
from .persona import (
    ADVISOR_SYSTEM_INSTRUCTION,
    build_rag_augmented_prompt,
    format_message_for_channel,
)
from .rag_pipeline import asks_for_video, AgronomyRAGPipeline
from .registration import RegistrationStore
from .router import asks_about_joining, mentions_association, menu_text, route_message, thanks_text
from .session_store import SessionAndFeedbackStore
from . import speech, tts
from .suggestions import (
    build_suggestions,
    feedback_ack,
    feedback_without_answer,
    is_thumbs_signal,
    pick_suggestion,
    rating_hint,
    render_suggestions_block,
)
from .vision import (
    IDENTIFY_PROMPT,
    VISION_FALLBACK_ANSWER,
    VISION_QUERY_PLACEHOLDER,
    vision_caveat,
    vision_prompt_suffix,
)
from .weather_advisory import spray_and_irrigation_advisory

logger = logging.getLogger("agripulse")

MAX_HISTORY_TURNS = 8

# Meta treats a slow webhook response as a failed delivery and retries it. Retrieval plus
# generation routinely takes longer than Meta waits, so when this is on the handler only
# verifies the signature and de-duplicates, answers 200, and does the work afterwards.
# Off by default, so the synchronous behaviour (and the tests that assert it) is unchanged.
FAST_ACK = os.environ.get("WEBHOOK_FAST_ACK", "").strip().lower() in {"1", "true", "yes", "on"}


def _build_genai_client() -> genai.Client | None:
    """Only build a client when a key exists: the advisor still answers from files without one."""
    if not settings.has_gemini():
        logger.warning("GEMINI_API_KEY is not set: running in retrieval-only mode.")
        return None
    try:
        return genai.Client(api_key=settings.gemini_api_key)
    except Exception as exc:  # pragma: no cover - depends on SDK internals
        logger.error("Could not initialise the Gemini client: %s", exc)
        return None


genai_client = _build_genai_client()
rag_pipeline = AgronomyRAGPipeline(genai_client=genai_client)

# Set when the model was asked and refused (bad key, quota, model not found). The answer
# then falls back to the extractive path, and /api/health says why instead of claiming
# generation is fine.
GENERATION_ERROR: str | None = None
store = SessionAndFeedbackStore()
registrations = RegistrationStore()

# Where each conversation is inside the guided flow. The answers themselves are not kept
# here (the session store owns the transcript); this is only the menu state.
_flow_states: dict[str, dict[str, Any]] = {}
# The crop a session last asked about, so "وبتتسمد بإيه؟" after a moringa question is
# read as a moringa question. In memory, like the flow state.
_last_crop: dict[str, str] = {}

# The language a session is talking in: set by a message's script, kept across
# messages with no letters (a phone number, an area) and by the flow's language menu.
_session_language: dict[str, str] = {}
# A registration keeps the language it started in: a name typed in Latin letters
# must not switch an Arabic registration to English halfway through.
_registration_language: dict[str, str] = {}
# Chinese/Japanese/Korean characters occasionally leak into generated Arabic
# (seen live: "ع有机ة"). An answer containing them is regenerated once, then cleaned.
_CJK = re.compile(r"[\u3040-\u30FF\u3400-\u4DBF\u4E00-\u9FFF\uAC00-\uD7AF]+")



def _is_button_label(text: str) -> bool:
    """A tapped button sends its Arabic id; that is not the farmer switching to Arabic."""
    from .flow_engine import MAIN_MENU_SUGGESTIONS_AR
    from .i18n import FLOW_LABELS

    clean = (text or "").strip()
    return clean in FLOW_LABELS or clean in MAIN_MENU_SUGGESTIONS_AR or canonical_label(clean) != clean


def _turn_language(session_id: str, text: str) -> str:
    from .flow_engine import LANGUAGE_OPTIONS, detect_selected_language

    if (text or "").strip() in LANGUAGE_OPTIONS:
        # The language menu: "Deutsch (German)" is German, whatever its letters say.
        chosen_language = detect_selected_language(text) or "ar"
        _session_language[session_id] = chosen_language
        return chosen_language
    detected = None if _is_button_label(text) and session_id in _session_language else detect_script_language(text)
    if detected is None:
        chosen = (_flow_states.get(session_id) or {}).get("language")
        return _session_language.get(session_id) or (chosen if chosen in ("ar", "en", "de") else "ar")
    _session_language[session_id] = detected
    return detected


ABOUT_ASSOCIATION_INSTRUCTION = (
    "\n\n[تعليمات خاصة]: المزارع بيسأل عن الجمعية نفسها أو عن الانضمام ليها. "
    "عرّف بالجمعية من السجلات أعلاه في 4 إلى 5 نقاط: هي مين واتأسست امتى، "
    "خدماتها للمزارعين (تسجيل المزارع والتحويل للزراعة الحيوية، التدريب، الاستشارات، "
    "شهادة ديميتر واقتصاد المحبة)، والشراكة الألمانية المصرية. "
    "لو سأل عن الانضمام، قول إن أول خطوة هي التسجيل هنا في المحادثة. "
    "ما تضيفش أي معلومة مش موجودة في السجلات (عناوين، تليفونات، رسوم)."
)


def _translate_query_to_arabic(text: str) -> str:
    """The files are Arabic: retrieve with an Arabic rendering of a foreign-language question."""
    if genai_client is None:
        return text
    try:
        response = genai_client.models.generate_content(
            model=settings.generation_model,
            contents=(
                "Translate this farmer's question into Egyptian Arabic, using the usual Arabic "
                "names of crops, pests and farming practices. Output only the translation.\n\n" + text
            ),
        )
        translated = (response.text or "").strip()
        return translated or text
    except Exception as exc:
        logger.warning("Query translation failed, retrieving with the original text: %s", exc)
        return text


def _identify_attachment(data: bytes, mime_type: str) -> str:
    """One Arabic line naming the crop and problem in a photo, so retrieval can find the
    association's own treatment for it instead of answering from the photo alone."""
    if genai_client is None or not data:
        return ""
    for candidate_model in dict.fromkeys((settings.generation_model, *GENERATION_FALLBACK_MODELS)):
        try:
            response = genai_client.models.generate_content(
                model=candidate_model,
                contents=[
                    types.Content(
                        role="user",
                        parts=[
                            types.Part.from_bytes(data=data, mime_type=mime_type),
                            types.Part.from_text(text=IDENTIFY_PROMPT),
                        ],
                    )
                ],
                config=types.GenerateContentConfig(temperature=0),
            )
        except Exception as exc:
            logger.warning("Attachment identification failed on %s: %s", candidate_model, exc)
            continue
        line = (response.text or "").strip().splitlines()
        if line and not _CJK.search(line[0]):
            return line[0][:200]
    return ""


def _contextual_query(session_id: str, text: str) -> str:
    """Carry the last named crop into a follow-up that names an axis but no crop."""
    crops = rag_pipeline.detect_crops(text)
    if crops:
        _last_crop[session_id] = crops[0]
        return text
    previous = _last_crop.get(session_id)
    if previous and detect_axes(text):
        return f"{previous} {text}"
    return text


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # The association's own services and guidance are seeded from the demo records only when
    # the data directory holds nothing real, so the four domains are answerable from day one
    # and the demo numbers stop the moment his files land.
    seeded = demo_data.seed(settings.data_dir)
    logger.info("Demo records: %s", seeded)
    if demo_data.real_files(settings.data_dir) and label_enabled():
        logger.warning(
            "Real records are in %s but DEMO_LABEL_ENABLED is still on, so every answer will "
            "say it comes from demo data. Set DEMO_LABEL_ENABLED=0 when the real files are live.",
            settings.data_dir,
        )
    stats = rag_pipeline.ingest_directory()
    logger.info(
        "Indexed %s chunks from %s files (vectors=%s)",
        stats.get("chunks_upserted"),
        stats.get("files_processed"),
        rag_pipeline.vector_enabled,
    )
    yield


app = FastAPI(
    title="AgriPulse RAG Agronomy & Agribusiness Advisor",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    session_id: str = Field(default="widget:default")
    message: str = Field(default="")
    channel: str = Field(default="widget")
    external_user_id: str = Field(default="web-visitor")
    farm_context: dict[str, Any] | None = None
    image_base64: str | None = None
    image_mime: str = Field(default="image/jpeg")


class FeedbackRequest(BaseModel):
    message_id: str
    session_id: str
    rating: int = Field(description="+1 for thumbs up, -1 for thumbs down")
    category: str = Field(default="general")
    comment: str = Field(default="")
    channel: str = Field(default="")
    language: str = Field(default="")


class PromoteCorrectionRequest(BaseModel):
    feedback_id: str
    verified_fact_passage: str
    topic_label: str
    crop: str = ""
    axis: str = "general"


class LiveSyncRequest(BaseModel):
    latitude: float = 30.0444
    longitude: float = 31.2357
    region_label: str = "Farm location"
    include_soilgrids: bool = True


class GoogleSheetSyncRequest(BaseModel):
    spreadsheet_url: str
    gid: str = "0"


class VectorQueryRequest(BaseModel):
    query: str
    top_k: int = 5


def _generate_answer(prompt: str, history: list[Any], image_parts: list[Any]) -> str:
    """Call Gemini. Any failure falls back to the extractive answer, and the reason is
    kept in GENERATION_ERROR so the failure is visible rather than papered over."""
    global GENERATION_ERROR
    if genai_client is None:
        return ""
    contents = [*history, types.Content(role="user", parts=[*image_parts, types.Part.from_text(text=prompt)])]
    last_error: Exception | None = None
    cjk_fallback = ""
    # Models retire: gemini-2.5-flash and gemini-2.0-flash now answer 404 for a new key, so
    # the fallbacks are live flash models the key can actually see (client.models.list()).
    # Measured on a real key: gemini-3.8-flash took ~38 s per answer and returned 503 once;
    # gemini-3.5-flash-lite answered the same question in ~1.1 s with the same citations.
    candidates = (settings.generation_model, *GENERATION_FALLBACK_MODELS)
    for candidate_model in dict.fromkeys(candidates):
        try:
            response = genai_client.models.generate_content(
                model=candidate_model,
                contents=contents,
                config=types.GenerateContentConfig(system_instruction=ADVISOR_SYSTEM_INSTRUCTION),
            )
            text = (response.text or "").strip()
            if text and _CJK.search(text):
                logger.warning("Answer from %s contained CJK characters; trying the next model.", candidate_model)
                cjk_fallback = cjk_fallback or text
                continue
            if text:
                GENERATION_ERROR = None
                return text
        except Exception as exc:
            # A rejected key, a quota, a retired model: the turn still has to answer.
            last_error = exc
            logger.warning("Generation failed on %s: %s", candidate_model, exc)
    if cjk_fallback:
        GENERATION_ERROR = None
        return re.sub(r"[ \t]{2,}", " ", _CJK.sub("", cjk_fallback))
    if last_error:
        GENERATION_ERROR = f"{type(last_error).__name__}: {last_error}"[:400]
        logger.error("Generation failed on every candidate model: %s", last_error)
    return ""


def _extractive_answer(hits: list[dict[str, Any]]) -> str:
    """Answer without a model: quote the best chunk and let the citation layer label it."""
    if not hits:
        return ""
    return str(hits[0].get("text", "")).strip()


def _escalation_details(session: dict[str, Any], text: str) -> tuple[str, str]:
    """The crop and the governorate that travel with a handoff, when we know them."""
    context = session.get("farm_context") or {}
    try:
        crops = rag_pipeline.detect_crops(text) if text else []
    except Exception:
        crops = []
    crop = ", ".join(str(item) for item in crops) or str(context.get("primary_crops") or "")
    governorate = str(context.get("region") or "")
    return crop.strip()[:120], governorate.strip()[:120]


async def _record_handoff(
    session_id: str,
    channel: str,
    language: str,
    question: str,
    reason: str = REASON_ASKED,
    crop: str = "",
    governorate: str = "",
) -> dict[str, Any]:
    """Log the request, and pass it on only when a destination is configured.

    One path for both ways in: the farmer asking for a person, and an answer that concluded
    the case is beyond organic control. Every escalation is logged with its reason, so the
    dashboard shows how often the bot escalates, not only that someone asked.
    """
    destination = handoff_destination()
    passed_on = False
    if destination:
        message = handoff_notification(
            question=question,
            recent_questions=store.recent_user_questions(session_id, limit=3),
            channel=channel,
            language=language,
            session_id=session_id,
            crop=crop,
            governorate=governorate,
            reason=reason,
        )
        try:
            await dispatch_whatsapp_reply(destination, message, None)
            passed_on = True
        except Exception:
            # A destination that cannot be reached must not lose the request: it is logged
            # either way, and the farmer is told what actually happened.
            logger.exception("Handoff notification to %s failed", destination)
    store.log_handoff(
        session_id=session_id,
        channel=channel,
        language=language,
        question=question,
        destination=destination,
        passed_on=passed_on,
        reason=reason,
        crop=crop,
        governorate=governorate,
    )
    logger.info(
        "Handoff recorded (reason=%s channel=%s language=%s passed_on=%s)",
        reason,
        channel,
        language,
        passed_on,
    )
    return {"passed_on": passed_on, "destination": destination, "reason": reason}


async def _handoff_turn(
    session_id: str, channel: str, language: str, text: str
) -> dict[str, Any]:
    """The farmer asked for a person: log it, pass it on when configured, say what happened."""
    session = store.get_or_create_session(session_id, channel=channel)
    crop, governorate = _escalation_details(session, text)
    recorded = await _record_handoff(
        session_id,
        channel,
        language,
        text,
        reason=REASON_ASKED,
        crop=crop,
        governorate=governorate,
    )
    answer = format_message_for_channel(handoff_ack(language, recorded["passed_on"]), channel)
    store.append_message(session_id=session_id, role="user", content=text)
    assistant_message = store.append_message(session_id=session_id, role="assistant", content=answer)
    return {
        "session_id": session_id,
        "channel": channel,
        "route": "handoff",
        "message_id": assistant_message["message_id"],
        "answer": answer,
        "suggestions": [],
        "language": language,
        "citations": [],
        "has_evidence": False,
        "handoff": recorded,
    }


_TRANSLATION_CACHE: dict[tuple[str, str], str] = {}
_TRANSLATION_CACHE_LIMIT = 2000


def _translate_for_farmer(text: str, language: str) -> str:
    """Translate one of the flow engine's fixed Arabic messages for an English or German
    session. Cached, since the same guide is shown to many farmers; Arabic on failure."""
    if language not in ("en", "de") or genai_client is None or not text:
        return text
    arabic = len(re.findall(r"[\u0600-\u06FF]", text))
    if arabic <= len(re.findall(r"[A-Za-z]", text)):
        return text  # already written in a Latin-script language
    key = (text, language)
    if key in _TRANSLATION_CACHE:
        return _TRANSLATION_CACHE[key]
    target = "English" if language == "en" else "German"
    translated = ""
    for candidate_model in dict.fromkeys((settings.generation_model, *GENERATION_FALLBACK_MODELS)):
        try:
            response = genai_client.models.generate_content(
                model=candidate_model,
                contents=(
                    f"Translate this message from an Egyptian organic-farming association's chatbot into {target}. "
                    "Translate faithfully: keep every number, rate, date and unit exactly, keep the bullets, "
                    "line breaks and *bold* markers, add nothing and leave nothing out. "
                    "Output only the translation.\n\n" + text
                ),
                config=types.GenerateContentConfig(temperature=0),
            )
            translated = (response.text or "").strip()
        except Exception as exc:
            logger.warning("Flow message translation failed on %s: %s", candidate_model, exc)
            continue
        if translated and not _CJK.search(translated):
            break
        translated = ""
    if not translated:
        return text
    if len(_TRANSLATION_CACHE) >= _TRANSLATION_CACHE_LIMIT:
        _TRANSLATION_CACHE.pop(next(iter(_TRANSLATION_CACHE)))
    _TRANSLATION_CACHE[key] = translated
    return translated


async def run_advisor_turn(
    session_id: str,
    user_message: str,
    channel: str,
    external_user_id: str,
    context_patch: dict[str, Any] | None = None,
    image_base64: str | None = None,
    image_mime: str = "image/jpeg",
    present_options: bool = True,
) -> dict[str, Any]:
    """One turn, in the farmer's language.

    The turn itself runs in Arabic against the Arabic files. This wrapper adds the
    session's language, translates the flow engine's fixed Arabic messages for an
    English or German session, and gives each choice button a translated title while
    its id stays the Arabic label the flow engine understands.
    """
    result = await _run_advisor_turn_arabic(
        session_id=session_id,
        user_message=user_message,
        channel=channel,
        external_user_id=external_user_id,
        context_patch=context_patch,
        image_base64=image_base64,
        image_mime=image_mime,
        present_options=present_options,
    )
    language = _session_language.get(session_id) or "ar"
    result["language"] = language
    if language != "ar" and result.get("route") == "flow":
        result["answer"] = format_message_for_channel(
            _translate_for_farmer(str(result.get("answer") or ""), language), channel=channel
        )
    result["quick_reply_titles"] = [label_title(label, language) for label in result.get("quick_replies") or []]
    return result


async def _run_advisor_turn_arabic(
    session_id: str,
    user_message: str,
    channel: str,
    external_user_id: str,
    context_patch: dict[str, Any] | None = None,
    image_base64: str | None = None,
    image_mime: str = "image/jpeg",
    present_options: bool = True,
) -> dict[str, Any]:
    """One conversational turn: retrieval first, flow only for explicit navigation/registration.

    `present_options=False` keeps the guided flow out of the turn entirely: no menu text,
    no quick replies. A message that would have opened a menu falls through to retrieval,
    so a bare crop name gets an answer (or an honest refusal) instead of a list of choices.
    """
    started = time.perf_counter()
    session = store.get_or_create_session(session_id, channel=channel, external_user_id=external_user_id)
    if context_patch:
        session = store.update_farm_context(session_id, context_patch)

    has_image = bool(image_base64 and image_base64.strip())
    text = (user_message or "").strip()
    in_registration = bool(registrations.active_draft(session_id)) and not has_image
    language = (
        _registration_language.get(session_id) or _turn_language(session_id, "")
        if in_registration
        else _turn_language(session_id, text)
    )
    if not in_registration:
        # A tapped or typed English/German button title becomes the Arabic label.
        text = canonical_label(text)

    # 0. Asking for a person is not an agronomic question: it is logged, and sent to the
    #    configured number when there is one.
    if text and is_handoff_request(text):
        return await _handoff_turn(session_id, channel, language, text)

    # 1. An open registration draft continues until it is finished or cancelled.
    if in_registration:
        step_result = registrations.step(session_id, text, language=language)
        if step_result.get("done"):
            _registration_language.pop(session_id, None)
        answer = format_message_for_channel(step_result["reply"], channel=channel)
        store.append_message(session_id=session_id, role="user", content=text)
        assistant_message = store.append_message(session_id=session_id, role="assistant", content=answer)
        return {
            "session_id": session_id,
            "channel": channel,
            "route": "registration",
            "message_id": assistant_message["message_id"],
            "answer": answer,
            "citations": [],
            "has_evidence": False,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "farm_context": session["farm_context"],
            "registration_done": step_result.get("done", False),
        }

    # 2. Explicit navigation / registration start. Everything else goes to retrieval.
    route = route_message(text) if (text and not has_image) else None
    if route is not None and route.kind == "navigation" and present_options:
        answer = format_message_for_channel(menu_text(language), channel=channel)
        store.append_message(session_id=session_id, role="user", content=text)
        assistant_message = store.append_message(session_id=session_id, role="assistant", content=answer)
        return {
            "session_id": session_id,
            "channel": channel,
            "route": "navigation",
            "message_id": assistant_message["message_id"],
            "answer": answer,
            "citations": [],
            "has_evidence": False,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "farm_context": session["farm_context"],
        }
    if route is not None and route.kind == "thanks":
        answer = format_message_for_channel(thanks_text(language), channel=channel)
        store.append_message(session_id=session_id, role="user", content=text)
        assistant_message = store.append_message(session_id=session_id, role="assistant", content=answer)
        return {
            "session_id": session_id,
            "channel": channel,
            "route": "thanks",
            "message_id": assistant_message["message_id"],
            "answer": answer,
            "citations": [],
            "has_evidence": False,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "farm_context": session["farm_context"],
        }
    if route is not None and route.kind == "registration":
        _registration_language[session_id] = language
        step_result = registrations.start(
            session_id, channel=channel, external_user_id=external_user_id, language=language
        )
        answer = format_message_for_channel(step_result["reply"], channel=channel)
        store.append_message(session_id=session_id, role="user", content=text)
        assistant_message = store.append_message(session_id=session_id, role="assistant", content=answer)
        return {
            "session_id": session_id,
            "channel": channel,
            "route": "registration",
            "message_id": assistant_message["message_id"],
            "answer": answer,
            "citations": [],
            "has_evidence": False,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "farm_context": session["farm_context"],
        }

    # 3. The guided flow answers the choices it was given - a menu tap, a crop name, a
    #    greeting - and never stands between a free-text question and retrieval.
    flow_turn: dict[str, Any] | None = None
    # A message that names a crop is a question, not a menu tap: it goes straight to
    # retrieval. The menu is kept for a greeting, a bare choice and a flow already open.
    active_flow = _flow_states.get(session_id)
    names_a_crop = bool(rag_pipeline.detect_crops(text))
    if not has_image and not (names_a_crop and not active_flow):
        flow_turn = evaluate_flow_turn(
            user_message=text,
            current_flow=_flow_states.get(session_id),
            session_id=session_id,
            channel=channel,
            registrations_count=len(registrations.list_confirmed()),
            has_prior_messages=bool(store.get_genai_history(session_id, max_turns=1)),
        )
        _flow_states[session_id] = flow_turn.get("next_flow_state") or {}
        # A flow turn that carries quick replies is a menu. When options are switched off
        # the menu is never shown, so the message drops through to retrieval instead.
        offers_menu = bool(flow_turn.get("quick_replies"))
        if flow_turn.get("kind") == "instant" and (present_options or not offers_menu):
            answer = format_message_for_channel(str(flow_turn.get("answer") or ""), channel)
            store.append_message(session_id=session_id, role="user", content=text)
            assistant_message = store.append_message(session_id=session_id, role="assistant", content=answer)
            return {
                "session_id": session_id,
                "channel": channel,
                "route": "flow",
                "message_id": assistant_message["message_id"],
                "answer": answer,
                "quick_replies": (flow_turn.get("quick_replies") or []) if present_options else [],
                "citations": [],
                "has_evidence": False,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "farm_context": session["farm_context"],
            }

    # 4. Retrieval is the entry point for the question itself. A foreign-language question
    #    is searched in Arabic; a photo or PDF is named first so the files can be searched
    #    for the association's own treatment; a photo with no caption falls back to the
    #    crop the farmer already told us about.
    foreign_text = detect_script_language(text) in ("en", "de")
    search_text = _translate_query_to_arabic(text) if foreign_text else text
    attachment_bytes: bytes | None = None
    if has_image:
        try:
            attachment_bytes = base64.b64decode(re.sub(r"^data:[^;]+;base64,", "", image_base64 or "").strip())
        except Exception:
            logger.warning("Could not decode the attached file; continuing without it.")
        seen_in_photo = _identify_attachment(attachment_bytes or b"", image_mime)
        if seen_in_photo:
            search_text = f"{search_text} {seen_in_photo}".strip()
    crop_hint = str((session.get("farm_context") or {}).get("crop") or "").strip()
    if search_text:
        query = _contextual_query(session_id, search_text)
    elif has_image and crop_hint:
        query = f"{crop_hint} آفات وأمراض"
    else:
        query = VISION_QUERY_PLACEHOLDER
    retrieved = rag_pipeline.retrieve(query, top_k=settings.rag_top_k)
    # The subject the farmer named is decisive: when the crop has nothing on that subject,
    # the answer says so instead of answering from a different subject.
    asked_axes = detect_axes(str(globals().get("search_text") or text or ""))
    axis_gap = bool(asked_axes) and not retrieved
    about_association = bool(text) and (mentions_association(text) or mentions_association(search_text))
    if about_association and not any(hit.get("crop") for hit in retrieved):
        # "What is the association / how do I join": answer from its own description.
        overview = rag_pipeline.association_overview()
        overview_ids = {item["id"] for item in overview}
        retrieved = overview + [hit for hit in retrieved if hit["id"] not in overview_ids]
        retrieved = retrieved[: settings.rag_top_k]
    history = store.get_genai_history(session_id, max_turns=MAX_HISTORY_TURNS)
    prompt = build_rag_augmented_prompt(
        user_query=query if not foreign_text else f"{text}\n(بالعربي: {query})",
        retrieved_chunks=retrieved,
        farm_context=session["farm_context"],
        channel=channel,
        language=language,
    )
    if about_association:
        prompt += ABOUT_ASSOCIATION_INSTRUCTION

    image_parts: list[Any] = []
    if attachment_bytes:
        image_parts.append(types.Part.from_bytes(data=attachment_bytes, mime_type=image_mime))
        prompt += vision_prompt_suffix(image_mime)

    if axis_gap:
        raw_answer = axis_gap_answer(
            asked_axes, language, crop_hint or ", ".join(rag_pipeline.detect_crops(text) or [])
        )
    else:
        raw_answer = _generate_answer(prompt, history, image_parts)
    if not raw_answer:
        raw_answer = VISION_FALLBACK_ANSWER if has_image else _extractive_answer(retrieved)

    NO_VIDEO_LINE = {
        "ar": (
            "مفيش فيديو عن المحصول دا عندنا، بس أقدر أقولك على الفيديوهات المتاحة عن {topics}.",
            "مفيش فيديو عن المحصول دا في كتالوج القناة.",
        ),
        "en": (
            "We have no video on this crop, but I can point you to the videos we do have on {topics}.",
            "There is no video on this crop in the channel's catalogue.",
        ),
        "de": (
            "Zu dieser Kultur haben wir kein Video, aber ich kann dir die Videos zu {topics} nennen.",
            "Zu dieser Kultur gibt es kein Video im Katalog des Kanals.",
        ),
    }
    # A video request always gets its cards: the link comes from the chunk's own metadata, not
    # from the model remembering to write one.
    if asks_for_video(query):
        video_links = [
            hit for hit in retrieved if hit.get("doc_kind") == "video" and hit.get("video_url")
        ][:2]
        if video_links:
            cards = "\n".join(
                f"{hit.get('video_title') or 'فيديو يوتيوب'} {hit['video_url']}" for hit in video_links
            )
            raw_answer = f"{raw_answer}\n\n{cards}"
        else:
            # Silence is worse than a plain answer: say the crop is not in the catalogue.
            with_topics, without_topics = NO_VIDEO_LINE.get(language, NO_VIDEO_LINE["ar"])
            # The catalogue's topic names are Arabic, so only an Arabic answer lists them.
            topics = rag_pipeline.video_topics(3) if language == "ar" else []
            if topics:
                joined = "، ".join(topics) if language == "ar" else ", ".join(topics)
                line = with_topics.format(topics=joined)
            else:
                line = without_topics
            raw_answer = f"{raw_answer}\n\n{line}" if raw_answer else line

    # A case the model judges to be beyond organic control: the marker it was told to write
    # is the decision. It never reaches the farmer, and the same handoff path as a request
    # for a person carries it, with the crop and the governorate when we know them.
    raw_answer, escalated = split_escalation_marker(raw_answer)

    # The organic ceiling, enforced a second time on the text itself: the prompt asks for it,
    # this check is what makes it true. A tripped answer never reaches the farmer; the organic
    # route goes instead, and the trip is logged with what the model actually wrote.
    if organic_guard.enabled():
        trips = organic_guard.find_banned(raw_answer)
        if trips:
            guarded = organic_guard.fallback_answer(raw_answer, retrieved, language)
            organic_guard.record_trip(
                trips,
                original=raw_answer,
                replaced=guarded,
                session_id=session_id,
                channel=channel,
                language=language,
            )
            raw_answer = guarded

    finalized = finalize_answer(raw_answer, retrieved, channel=channel, language=language)
    answer_text = format_message_for_channel(finalized["answer"], channel=channel)
    if has_image:
        # One photo is not a diagnosis; every photo answer says so, in its own language.
        answer_text = f"{answer_text}\n\n{vision_caveat(language)}"

    # An answer the files do not cover, and a case beyond organic control, both close the
    # same way: the best next step is an association engineer, with the number when it is
    # configured. CLOSE_EVERY_ANSWER in answers.py extends that to every answer.
    answer_text = with_engineer_closing(
        answer_text,
        language=language,
        grounded=finalized["has_evidence"],
        escalated=escalated,
    )
    if text and asks_about_joining(text):
        answer_text = answer_text.rstrip() + "\n\n" + format_message_for_channel(
            t("registration_hint", language), channel=channel
        )
    handoff_record: dict[str, Any] | None = None
    if escalated:
        crop, governorate = _escalation_details(session, text or query)
        handoff_record = await _record_handoff(
            session_id,
            channel,
            language,
            text or query,
            reason=REASON_BEYOND_ORGANIC,
            crop=crop,
            governorate=governorate,
        )
        logger.warning(
            "Escalated to an association engineer (channel=%s language=%s crop=%s governorate=%s)",
            channel,
            language,
            crop or "-",
            governorate or "-",
        )

    latency_ms = int((time.perf_counter() - started) * 1000)

    store.append_message(session_id=session_id, role="user", content=text or query)
    assistant_message = store.append_message(
        session_id=session_id,
        role="assistant",
        content=answer_text,
        citations=retrieved,
        latency_ms=latency_ms,
    )

    video_hits = [hit for hit in retrieved if hit.get("video_url")][:2]
    if video_hits and "youtu" not in answer_text.lower():
        lines = []
        for video in video_hits:
            title = video.get("video_title") or video.get("section") or "فيديو إرشادي"
            duration = f" ({video['video_duration']})" if video.get("video_duration") else ""
            lines.append(f"- {title}{duration}: {video['video_url']}")
        answer_text = answer_text.rstrip() + f"\n\n{t('videos_header', language)}\n" + "\n".join(lines)

    suggestions = build_suggestions(retrieved, language=language, rag=rag_pipeline)
    store.set_last_suggestions(session_id, suggestions)
    store.log_answer(
        message_id=assistant_message["message_id"],
        session_id=session_id,
        channel=channel,
        language=language,
        query_text=text or query,
        assistant_text=answer_text,
        has_evidence=finalized["has_evidence"],
        suggestions=suggestions,
        retrieved=retrieved,
    )

    # A voice note cannot carry a sources line or the demo label, so the spoken part is the
    # answer itself and those two go out underneath it as one short text message.
    footer_parts = [finalized["sources_block"].strip() if SOURCES_IN_ANSWER else ""]
    if should_close(finalized["has_evidence"], escalated):
        footer_parts.append(engineer_closing(language))
    if label_enabled():
        footer_parts.append(DEMO_LABEL[language])
    voice_footer = "\n\n".join(part for part in footer_parts if part)

    return {
        "session_id": session_id,
        "channel": channel,
        "route": "rag",
        "message_id": assistant_message["message_id"],
        "answer": answer_text,
        # The reader reads emoji and markdown out loud, so the spoken copy is plain sentences.
        "spoken_text": for_speech(raw_answer),
        "voice_footer": voice_footer,
        "quick_replies": ((flow_turn or {}).get("quick_replies") or []) if present_options else [],
        "suggestions": suggestions,
        "language": language,
        "citations": finalized["citations"],
        "has_evidence": finalized["has_evidence"],
        "handoff": handoff_record,
        "retrieved": [
            {
                "source": hit.get("source"),
                "crop": hit.get("crop"),
                "axis": hit.get("axis"),
                "axis_label": hit.get("axis_label"),
                "section": hit.get("section"),
                "similarity": hit.get("similarity"),
                "lexical_score": hit.get("lexical_score"),
                "score": hit.get("score"),
                "retrievers": hit.get("retrievers"),
            }
            for hit in retrieved
        ],
        "latency_ms": latency_ms,
        "farm_context": session["farm_context"],
    }


@app.get("/widget.js")
async def widget_script() -> Response:
    """The one line a site owner pastes into a page: this file builds the chat widget."""
    return Response(content=WIDGET_JS, media_type="application/javascript; charset=utf-8")


@app.get("/embed")
async def embed_demo(request: Request, lang: str = Query(default="ar")) -> Response:
    """Demo page showing the widget and the exact snippet to paste, in the page language."""
    base_url = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/") or str(request.base_url).rstrip("/")
    return Response(content=render_embed_page(base_url, lang), media_type="text/html; charset=utf-8")


@app.get("/api/health")
async def health_check() -> dict[str, Any]:
    return {
        "status": "ok",
        "generation_model": settings.generation_model,
        "embedding_model": settings.embedding_model,
        "generation_ready": genai_client is not None,
        "generation_error": GENERATION_ERROR,
        "retrieval": rag_pipeline.status(),
        "webhooks_ready": all(settings.webhook_readiness().values()),
        "missing_webhook_secrets": settings.missing_webhook_secrets(),
        # The demo label is a separate switch from loading the real corpus: a deployment
        # with his files in place still shows the label until DEMO_LABEL_ENABLED=0.
        "demo_label_enabled": label_enabled(),
        "real_records_present": bool(demo_data.real_files(settings.data_dir)),
        "engineer_phone_configured": bool(engineer_phone()),
        "voices": {language: voice for language, voice in tts.VOICE.items()},
    }


@app.post("/api/chat")
@app.post("/webhooks/widget")
async def widget_chat_endpoint(req: ChatRequest) -> dict[str, Any]:
    has_text = bool(req.message and req.message.strip())
    has_image = bool(req.image_base64 and req.image_base64.strip())
    language = detect_language(req.message)
    if not has_text and not has_image:
        raise HTTPException(status_code=400, detail=EMPTY_MESSAGE[language])
    limit_key = key_for("widget", req.external_user_id or req.session_id)
    if not limiter.allow(limit_key):
        raise HTTPException(
            status_code=429,
            detail=RATE_LIMITED[language],
            headers={"Retry-After": str(limiter.retry_after(limit_key))},
        )
    return await run_advisor_turn(
        session_id=req.session_id,
        user_message=req.message.strip() if has_text else "",
        channel=req.channel,
        external_user_id=req.external_user_id,
        context_patch=req.farm_context,
        image_base64=req.image_base64,
        image_mime=req.image_mime,
    )


async def _resolve_channel_media(event: dict[str, Any]) -> tuple[bytes | None, str]:
    """Fetch whatever a farmer attached, whichever channel and whichever shape it arrived in."""
    default_mime = str(event.get("mime_type") or "image/jpeg")
    if event.get("media_b64"):
        try:
            return base64.b64decode(re.sub(r"^data:[^;]+;base64,", "", str(event["media_b64"]))), default_mime
        except Exception as exc:
            logger.warning("Could not decode inline media: %s", exc)
            return None, default_mime
    if event.get("media_id"):
        return await download_whatsapp_media(str(event["media_id"]))
    if event.get("media_url"):
        return await download_url_bytes(str(event["media_url"]))
    return None, default_mime


VOICE_NOTE_UNREADABLE = {
    "ar": (
        "وصلت رسالتك الصوتية، لكن تعذر تفريغها الآن. "
        "اكتب سؤالك نصاً وأنا أجاوبك من ملفات الجمعية."
    ),
    "en": (
        "Your voice note arrived but could not be transcribed right now. "
        "Type your question and I will answer it from the association's files."
    ),
    "de": (
        "Deine Sprachnachricht ist angekommen, konnte aber gerade nicht verschriftlicht "
        "werden. Schreib deine Frage als Text, dann antworte ich aus den Dateien des Verbands."
    ),
}


async def _record_chat_rating(
    event: dict[str, Any], channel: str, rating: int, text: str
) -> dict[str, Any]:
    """A rating typed on WhatsApp or Messenger applies to that session's newest answer."""
    language = detect_language(text)
    session_id = event["session_id"]
    message_id = store.last_assistant_message_id(session_id)
    base = {"session_id": session_id, "channel": channel, "citations": [], "has_evidence": False}
    if not message_id:
        return {
            **base,
            "route": "feedback",
            "answer": format_message_for_channel(feedback_without_answer(language), channel),
        }
    store.record_feedback(
        message_id=message_id,
        session_id=session_id,
        rating=rating,
        category="thumbs",
        comment="",
        channel=channel,
        language=language,
    )
    return {
        **base,
        "route": "feedback",
        "answer": format_message_for_channel(feedback_ack(rating, language), channel),
    }


async def _run_channel_event(event: dict[str, Any], channel: str) -> dict[str, Any]:
    """Turn one inbound event - text, photo, voice note or shared location - into one answer."""
    kind = str(event.get("kind") or "text")
    base = {
        "session_id": event["session_id"],
        "channel": channel,
        "citations": [],
        "has_evidence": False,
    }

    if kind == "location":
        answer = await spray_and_irrigation_advisory(
            float(event["latitude"]),
            float(event["longitude"]),
            str(event.get("location_label") or "موقع مزرعتك"),
            channel,
        )
        return {**base, "route": "weather", "answer": answer}

    text = str(event.get("text") or "")

    # A rating of the previous answer, or the number of one of the questions we offered
    # under it. Both are handled before retrieval: they are not questions about crops.
    if kind == "text" and text:
        rating = is_thumbs_signal(text)
        if rating is not None:
            return await _record_chat_rating(event, channel, rating, text)
        picked = pick_suggestion(store.get_last_suggestions(event["session_id"]), text)
        if picked:
            text = picked

    image_base64: str | None = None
    image_mime = str(event.get("mime_type") or "image/jpeg")

    if kind == "image":
        media, media_mime = await _resolve_channel_media(event)
        if media:
            image_base64 = base64.b64encode(media).decode("ascii")
            image_mime = media_mime
    elif kind == "audio":
        media, audio_mime = await _resolve_channel_media(event)
        text = await transcribe_audio(media or b"", audio_mime, client=genai_client)
        if text:
            # A voice question is answered with a voice note, not with text.
            event["_voice_in"] = True
        if not text:
            # A voice note carries no text, so the language comes from the conversation.
            spoken_language = detect_language(
                " ".join(store.recent_user_questions(event["session_id"], limit=1))
            )
            return {
                **base,
                "route": "audio",
                "answer": format_message_for_channel(VOICE_NOTE_UNREADABLE[spoken_language], channel),
            }

    turn = await run_advisor_turn(
        session_id=event["session_id"],
        user_message=text,
        channel=channel,
        external_user_id=event["external_user_id"],
        image_base64=image_base64,
        image_mime=image_mime,
    )
    return await _maybe_voice(event, channel, _decorate_channel_turn(event, channel, turn))


def _decorate_channel_turn(event: dict[str, Any], channel: str, turn: dict[str, Any]) -> dict[str, Any]:
    """Add the parts of a chat reply a website bubble renders as buttons.

    A chat has no buttons for suggestions, so the follow-ups go out as a numbered list,
    and the same numbers are accepted back as the question. Both the synchronous webhook
    path and the fast-ack background path go through here, so a reply looks the same
    whichever way Meta was answered.
    """
    questions = turn.get("suggestions") or []
    if questions:
        turn = {**turn, "answer": f"{turn['answer']}{render_suggestions_block(questions, turn.get('language'))}"}
    # The rating hint goes out once, under the first real answer of a conversation, so a
    # farmer knows a rating is welcome without the hint repeating on every reply.
    if turn.get("route") == "rag" and store.count_answers(event["session_id"]) <= 1:
        turn = {**turn, "answer": f"{turn['answer']}\n\n{rating_hint(turn.get('language'))}"}
    return turn


async def _maybe_voice(event: dict[str, Any], channel: str, turn: dict[str, Any]) -> dict[str, Any]:
    """Turn an answer into a voice note when the farmer asked by voice (or VOICE_REPLIES=always).

    Gemini TTS first (an OGG voice note); when it gives nothing (no quota on the key, no
    ffmpeg), the free edge-tts voice instead (MP3). Every failure is silent: the farmer gets
    the text answer and is never told the voice attempt failed.
    """
    if not speech.should_reply_with_voice(bool(event.get("_voice_in"))):
        return turn
    spoken = turn.get("spoken_text") or turn.get("answer") or ""
    language = turn.get("language") or "ar"
    if tts.enabled():
        try:
            audio = await tts.synthesize(spoken, language=language, client=genai_client)
        except Exception:
            logger.exception("Gemini voice answer failed; trying edge-tts")
            audio = None
        if audio:
            return {**turn, "voice_audio": audio, "voice_mime": "audio/ogg"}
    if os.environ.get("VOICE_EDGE_FALLBACK", "1").strip().lower() in {"0", "false", "no", "off"}:
        return turn
    try:
        audio, mime = await speech.synthesize(spoken, language=language)
    except Exception:
        logger.exception("Voice answer failed; sending text")
        return turn
    if not audio:
        return turn
    return {**turn, "voice_audio": audio, "voice_mime": mime}


def _public_turn(turn: dict[str, Any]) -> dict[str, Any]:
    """A turn as the webhook response shows it: the voice note's size, not its bytes,
    which are not JSON (an OGG or MP3 file breaks the response encoder)."""
    if "voice_audio" not in turn:
        return turn
    public = {key: value for key, value in turn.items() if key != "voice_audio"}
    public["voice_bytes"] = len(turn.get("voice_audio") or b"")
    return public


async def _deliver(event: dict[str, Any], channel: str, turn: dict[str, Any], dispatch: Any) -> dict[str, Any]:
    """Send one answer: as a voice note plus a short line when there is audio, else as text.

    Instagram uses the Messenger Send API with its own token, so `channel` may be
    "instagram" while the turn itself was formatted as a Messenger reply. Returns what the
    channel reported, so a synchronous call can say whether the reply went out or was only
    built (no Meta credentials means sandbox_preview).
    """
    language = turn.get("language") or "ar"
    token_kwargs = {"access_token": settings.instagram_access_token} if channel == "instagram" else {}

    async def send_text(text: str, choices: Any) -> dict[str, Any]:
        return await dispatch(event["external_user_id"], text, choices, language=language, **token_kwargs)

    audio = turn.get("voice_audio")
    if audio:
        mime = turn.get("voice_mime") or "audio/ogg"
        if channel == "whatsapp":
            sent = await dispatch_whatsapp_audio(event["external_user_id"], audio, mime)
        else:
            sent = await dispatch_messenger_audio(event["external_user_id"], audio, mime, **token_kwargs)
        footer = turn.get("voice_footer") or ""
        if sent and not sent.get("dispatched") and sent.get("mode") != "sandbox_preview":
            # The voice note did not go out: the farmer still gets the full text answer.
            footer = turn["answer"]
        if footer:
            await send_text(footer, None)
        return sent or {}
    sent = await send_text(turn["answer"], turn.get("quick_replies"))
    return sent or {}


async def _answer_and_deliver(event: dict[str, Any], channel: str, dispatch: Any) -> None:
    """Answer one inbound event and send the reply, after Meta has already been acknowledged."""
    language = detect_language(event.get("text"))
    limit_key = key_for(channel, event.get("external_user_id") or "")
    if not limiter.allow(limit_key):
        # Over the limit: answer with the notice instead of spending a model call on it.
        await _deliver(event, channel, {"answer": RATE_LIMITED[language], "language": language}, dispatch)
        return
    try:
        # Instagram replies are formatted like Messenger replies; only the token differs.
        turn = await _run_channel_event(event, channel="messenger" if channel == "instagram" else channel)
        await _deliver(event, channel, turn, dispatch)
    except Exception:  # one bad event must not drop the rest of the batch
        logger.exception("Channel event failed on %s: %s", channel, event.get("message_id"))


@app.get("/webhooks/whatsapp")
async def whatsapp_verify(
    hub_mode: str | None = Query(default=None, alias="hub.mode"),
    hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
):
    return verify_meta_webhook(hub_mode, hub_verify_token, hub_challenge, settings.whatsapp_verify_token)


@app.post("/webhooks/whatsapp")
async def whatsapp_inbound(
    request: Request,
    background: BackgroundTasks,
    x_hub_signature_256: str | None = Header(default=None),
) -> dict[str, Any]:
    raw_body = await request.body()
    verify_meta_signature(raw_body, x_hub_signature_256, settings.meta_app_secret)
    payload = parse_payload(raw_body)
    events = [
        event
        for event in parse_whatsapp_inbound(payload)
        if not is_duplicate(f"wa:{event.get('message_id', '')}")
    ]
    if FAST_ACK:
        for event in events:
            background.add_task(_answer_and_deliver, event, "whatsapp", dispatch_whatsapp_reply)
        return {"status": "accepted", "events_queued": len(events)}
    results = []
    for event in events:
        turn = await _run_channel_event(event, channel="whatsapp")
        delivery = await _deliver(event, "whatsapp", turn, dispatch_whatsapp_reply)
        results.append({"inbound": event, "advisor_turn": _public_turn(turn), "delivery": delivery})
    return {"status": "processed", "events_handled": len(results), "results": results}


@app.get("/webhooks/messenger")
async def messenger_verify(
    hub_mode: str | None = Query(default=None, alias="hub.mode"),
    hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
):
    return verify_meta_webhook(hub_mode, hub_verify_token, hub_challenge, settings.messenger_verify_token)


@app.post("/webhooks/messenger")
async def messenger_inbound(
    request: Request,
    background: BackgroundTasks,
    x_hub_signature_256: str | None = Header(default=None),
) -> dict[str, Any]:
    raw_body = await request.body()
    verify_meta_signature(raw_body, x_hub_signature_256, settings.meta_app_secret)
    payload = parse_payload(raw_body)
    events = [
        event
        for event in parse_messenger_inbound(payload)
        if not is_duplicate(f"fb:{event.get('message_id', '')}")
    ]
    if FAST_ACK:
        for event in events:
            background.add_task(_answer_and_deliver, event, "messenger", dispatch_messenger_reply)
        return {"status": "accepted", "events_queued": len(events)}
    results = []
    for event in events:
        turn = await _run_channel_event(event, channel="messenger")
        delivery = await _deliver(event, "messenger", turn, dispatch_messenger_reply)
        results.append({"inbound": event, "advisor_turn": _public_turn(turn), "delivery": delivery})
    return {"status": "processed", "events_handled": len(results), "results": results}


@app.get("/webhooks/instagram")
async def instagram_verify(
    hub_mode: str | None = Query(default=None, alias="hub.mode"),
    hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
):
    return verify_meta_webhook(hub_mode, hub_verify_token, hub_challenge, settings.instagram_verify_token)


@app.post("/webhooks/instagram")
async def instagram_inbound(
    request: Request,
    background: BackgroundTasks,
    x_hub_signature_256: str | None = Header(default=None),
) -> dict[str, Any]:
    """Instagram direct messages: the Messenger payload shape and Send API, with its own token."""
    raw_body = await request.body()
    verify_meta_signature(raw_body, x_hub_signature_256, settings.meta_app_secret)
    payload = parse_payload(raw_body)
    events = []
    for event in parse_messenger_inbound(payload):
        if is_duplicate(f"ig:{event.get('message_id', '')}"):
            continue
        event["session_id"] = event["session_id"].replace("messenger:", "instagram:", 1)
        events.append(event)
    if FAST_ACK:
        for event in events:
            background.add_task(_answer_and_deliver, event, "instagram", dispatch_messenger_reply)
        return {"status": "accepted", "events_queued": len(events)}
    results = []
    for event in events:
        turn = await _run_channel_event(event, channel="messenger")
        delivery = await _deliver(event, "instagram", turn, dispatch_messenger_reply)
        results.append({"inbound": event, "advisor_turn": _public_turn(turn), "delivery": delivery})
    return {"status": "processed", "events_handled": len(results), "results": results}


@app.post("/api/connectors/sync")
async def sync_external_ag_sources(req: LiveSyncRequest) -> dict[str, Any]:
    weather = await sync_open_meteo_ag_weather(rag_pipeline, req.latitude, req.longitude, req.region_label)
    soil = None
    if req.include_soilgrids:
        soil = await sync_isric_soilgrids_profile(rag_pipeline, req.latitude, req.longitude, req.region_label)
    return {"weather": weather, "soilgrids": soil, "chunks": rag_pipeline.store.count()}


@app.post("/api/feedback")
async def submit_feedback(req: FeedbackRequest) -> dict[str, Any]:
    return store.record_feedback(
        message_id=req.message_id,
        session_id=req.session_id,
        rating=req.rating,
        category=req.category,
        comment=req.comment,
        channel=req.channel,
        language=req.language,
    )


# The dashboard token is read from the environment on every request, so the page can be
# switched on or rotated without touching code. Unset means the page does not exist.
def _dashboard_token() -> str:
    return os.environ.get("ADMIN_DASHBOARD_TOKEN", "").strip()


@app.get("/admin/dashboard")
async def admin_dashboard(
    token: str | None = Query(default=None),
    lang: str = Query(default="ar"),
    format: str = Query(default="html"),
    x_admin_token: str | None = Header(default=None),
) -> Response:
    """What farmers ask, what the files could not answer, what was marked down."""
    import hmac as _hmac

    expected = _dashboard_token()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="ADMIN_DASHBOARD_TOKEN is not configured; the dashboard is disabled.",
        )
    supplied = token or x_admin_token or ""
    if not supplied or not _hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=403, detail="A valid token is required for the dashboard.")

    answers = store.answer_log_rows()
    feedback = store.feedback_rows()
    handoffs = store.handoff_rows()
    if format.lower() == "csv":
        return Response(
            content=render_csv(answers, feedback),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="ebda-answers.csv"'},
        )
    snapshot = aggregate(answers, feedback, handoffs)
    snapshot["organic_trips"] = organic_guard.recent_trips(limit=20)
    snapshot["organic_trip_count"] = organic_guard.count_trips()
    return Response(
        content=render_dashboard(snapshot, language=lang, storage_path=store.db_path),
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/knowledge/upload")
async def upload_crop_excel_or_file(file: UploadFile = File(...)) -> dict[str, Any]:
    """Upload an Excel/CSV/PDF/JSON file and index it through the axis-aware chunker."""
    from pathlib import Path

    safe_name = Path(file.filename or "uploaded_crops.xlsx").name
    suffix = Path(safe_name).suffix.lower()
    if suffix not in {".xlsx", ".csv", ".pdf", ".json", ".txt", ".md"}:
        raise HTTPException(status_code=400, detail="صيغة الملف غير مدعومة. ارفع Excel أو CSV أو PDF أو JSON.")
    destination = Path(settings.data_dir) / safe_name
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(await file.read())
    chunks_added = rag_pipeline.ingest_file(destination)
    return {
        "status": "ingested",
        "filename": safe_name,
        "chunks_upserted": chunks_added,
        "chunks_total": rag_pipeline.store.count(),
    }


@app.post("/api/knowledge/query")
async def query_chromadb_endpoint(req: VectorQueryRequest) -> dict[str, Any]:
    hits = rag_pipeline.retrieve(req.query, top_k=req.top_k)
    return {"query": req.query, "count": len(hits), "has_evidence": bool(hits), "results": hits}


@app.post("/api/google-sheets/sync")
async def sync_google_sheet_endpoint(
    req: GoogleSheetSyncRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    from .google_sheets_connector import sync_google_sheet_live

    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    return await sync_google_sheet_live(
        rag=rag_pipeline,
        spreadsheet_url_or_id=req.spreadsheet_url,
        bearer_token=token,
        gid=req.gid,
    )


@app.post("/api/feedback/promote")
async def promote_verified_correction(
    req: PromoteCorrectionRequest,
    x_admin_token: str | None = Header(default=None),
) -> dict[str, Any]:
    """Promote a human-verified correction into the knowledge base.

    Guarded: a farmer's thumbs-up is not evidence that an answer is agronomically
    correct, and the previous version let anyone write text the bot would later cite
    as the association's guidance.
    """
    import hmac as _hmac

    expected = settings.admin_promote_token
    if not expected:
        raise HTTPException(status_code=503, detail="ADMIN_PROMOTE_TOKEN is not configured; promotion is disabled.")
    if not x_admin_token or not _hmac.compare_digest(x_admin_token, expected):
        raise HTTPException(status_code=403, detail="A valid x-admin-token is required to promote knowledge.")

    count = rag_pipeline.upsert_dynamic_records(
        source_name="sme_verified_feedback_kb",
        format_label="GOLDEN_QA",
        records=[
            {
                "section": req.topic_label,
                "text": req.verified_fact_passage,
                "crop": req.crop,
                "axis": req.axis,
            }
        ],
        source_type="feedback_verified",
    )
    return {"upserted_chunks": count, "feedback_id": req.feedback_id}
