"""AgriPulse FastAPI application: retrieval-first advisor + verified multi-channel webhooks."""
from __future__ import annotations

import asyncio
import base64
import contextvars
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
from . import demo_data, durable, organic_guard
from .axis_intent import detect_axes
from .text_normalize import normalize_for_match, strip_definite_article, tokenize
from .answers import (
    GENERAL_KNOWLEDGE_MARKER,
    axis_gap_answer,
    no_answer_reply,
    price_reply,
    retry_reply,
    localize_crop,
    localize_topics,
    for_speech,
    engineer_closing,
    engineer_phone,
    finalize_answer,
    hedges_coverage,
    should_close,
    strip_unsourced_numbers,
    whatsapp_question_link,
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
    build_general_answer_prompt,
    ADVISOR_SYSTEM_INSTRUCTION,
    DEMO_SYSTEM_NOTE,
    build_rag_augmented_prompt,
    format_message_for_channel,
)
from .rag_pipeline import asks_for_video, AgronomyRAGPipeline
from .scope import blocked, clearly_outside, in_scope
from .registration import RegistrationStore
from .router import asks_about_joining, mentions_association, menu_text, route_message, thanks_text
from .session_store import SessionAndFeedbackStore
from . import tts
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
    VISION_FALLBACK_ANSWER,
    VISION_QUERY_PLACEHOLDER,
    vision_caveat,
    vision_prompt_suffix,
)
from .weather_advisory import spray_and_irrigation_advisory

logger = logging.getLogger("agripulse")

# The provider receives the farmer's question and the association's chunks, nothing else.
# Set MINIMAL_PROVIDER_PAYLOAD=0 to also send the farm profile and the earlier turns.
MINIMAL_PROVIDER_PAYLOAD = os.getenv("MINIMAL_PROVIDER_PAYLOAD", "1") not in {"0", "false", "False"}

MAX_HISTORY_TURNS = 8

# How many earlier exchanges of this conversation the model sees, so it talks like someone
# who remembers: the crop, the governorate, the problem and what was already said (16 Dec).
# Only the chat text travels; the farm profile stays here unless MINIMAL_PROVIDER_PAYLOAD=0.
# CONVERSATION_MEMORY_TURNS=0 switches the memory off.
CONVERSATION_MEMORY_TURNS = max(0, int(os.getenv("CONVERSATION_MEMORY_TURNS", "6")))
# A remembered message is cut to this many characters: the model needs the gist of an old
# answer, not every bullet, and a long transcript slows every turn after it.
MEMORY_MESSAGE_CHARS = 700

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
_registration_language: dict[str, str] = {}
_session_language: dict[str, str] = {}
_last_crop: dict[str, str] = {}
_TRANSLATION_CACHE: dict[tuple[str, str], str] = {}
_flow_states: dict[str, dict[str, Any]] = {}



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
    "جاوب سؤاله هو بالظبط من السجلات أعلاه بس. لو سؤاله عام (الجمعية إيه؟ مين إنتم؟)، "
    "عرّف بالجمعية في 4 إلى 5 نقاط: هي مين واتأسست امتى، "
    "خدماتها للمزارعين (تسجيل المزارع والتحويل للزراعة الحيوية، التدريب، الاستشارات، "
    "شهادة ديميتر واقتصاد المحبة)، والشراكة الألمانية المصرية. "
    "لو سأل عن الانضمام، قول إن أول خطوة هي التسجيل هنا في المحادثة. "
    "ما تضيفش أي معلومة مش موجودة في السجلات (عناوين، تليفونات، رسوم)."
)

# Added to a question about the association when it is searched again: the words the pages
# that describe the association are written in.
ASSOCIATION_SEARCH_TERMS = "الجمعية المصرية للزراعة الحيوية EBDA تأسست أهداف خدمات المزارعين ديميتر"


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


def _public_turn(turn: dict[str, Any]) -> dict[str, Any]:
    """A turn as the webhook response shows it: the voice note's size, not its bytes,
    which are not JSON (an OGG or MP3 file breaks the response encoder)."""
    if "voice_audio" not in turn:
        return turn
    public = {key: value for key, value in turn.items() if key != "voice_audio"}
    public["voice_bytes"] = len(turn.get("voice_audio") or b"")
    return public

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


# A question that opens with a connector is about what was just discussed: «وكام مرة أسقي؟»,
# «ولو الأرض مالحه؟», «طب لو زرعته في الصيف؟». A question that opens with its own subject
# («الخيار بيتتسقى كام مرة؟») is not, and must not inherit the previous crop. (15 Dec)
_FOLLOW_UP_OPENERS = ("وكمان", "وكذلك", "ولو", "وبعدين", "وبعد", "و")


def _looks_like_a_follow_up(text: str) -> bool:
    tokens = normalize_for_match(text or "").split()
    if not tokens:
        return False
    first = tokens[0]
    if first in {"طب", "also", "and", "und"}:
        return True
    return any(first.startswith(opener) for opener in _FOLLOW_UP_OPENERS)


def _crop_from_the_turn_before(session_id: str) -> str:
    """The crop the previous turn was about, or "" when there is none to carry.

    The conversation store already holds the last exchange, so a follow-up can be scoped to
    the crop it is really about without asking the farmer to repeat it.
    """
    try:
        history = store.get_genai_history(session_id, max_turns=3)
    except Exception as exc:  # noqa: BLE001 - a missing history is not a failed turn
        logger.warning("Could not read the previous turn: %s", exc)
        return ""
    for item in reversed(history or []):
        if str(getattr(item, "role", "")) != "user":
            continue
        text = " ".join(
            str(getattr(part, "text", "") or "") for part in (getattr(item, "parts", None) or [])
        )
        crops = rag_pipeline.detect_crops(text)
        if crops:
            return crops[0]
    return ""


_HTML_TAG = re.compile(r"<[^>]+>")


def _conversation_memory(session_id: str) -> list[Any]:
    """The earlier turns of this conversation, cleaned for the model.

    The page's buttons and links are HTML the model does not need, and an old answer is cut
    to its first part: enough to remember what was said, not a transcript to re-read.
    """
    if CONVERSATION_MEMORY_TURNS <= 0:
        return []
    try:
        history = store.get_genai_history(session_id, max_turns=CONVERSATION_MEMORY_TURNS)
    except Exception as exc:  # noqa: BLE001 - a missing memory is not a failed turn
        logger.warning("Could not read the conversation memory: %s", exc)
        return []
    cleaned: list[Any] = []
    for item in history or []:
        text = " ".join(
            str(getattr(part, "text", "") or "") for part in (getattr(item, "parts", None) or [])
        )
        text = _HTML_TAG.sub(" ", text).replace("[[NEEDS_ENGINEER]]", " ").strip()
        if not text:
            continue
        if len(text) > MEMORY_MESSAGE_CHARS:
            text = text[:MEMORY_MESSAGE_CHARS].rstrip() + " …"
        cleaned.append(
            types.Content(role=str(getattr(item, "role", "user")), parts=[types.Part.from_text(text=text)])
        )
    return cleaned


def _memory_text(history: list[Any], role: str = "user") -> str:
    """What the farmer said earlier in this conversation, as one string."""
    said: list[str] = []
    for item in history or []:
        if str(getattr(item, "role", "")) != role:
            continue
        said.extend(
            str(getattr(part, "text", "") or "") for part in (getattr(item, "parts", None) or [])
        )
    return " ".join(said)


# Said when a figure was taken out of a general answer: the rest of the advice still stands.
FIGURES_FROM_ENGINEER = {
    "ar": "الكميات والمعدلات والمواعيد بالظبط لأرضك هتاخدها من مهندس الجمعية.",
    "en": "The exact amounts, rates and timing for your field come from the association's engineer.",
    "de": "Die genauen Mengen, Raten und Zeitpunkte für Ihr Feld nennt Ihnen der Ingenieur des Verbands.",
}

# A question that is not about farming or the association: a friendly word and an
# invitation, in the advisor's own voice. No engineer and no WhatsApp button: an engineer
# is for a field problem, not for a football score.
OFF_TOPIC_REPLY = {
    "ar": (
        "😊 ده بعيد شوية عن اللي أقدر أساعدك فيه. أنا مرشدك الزراعي في الجمعية المصرية "
        "للزراعة الحيوية، وشغلي الزراعة العضوية: محصولك، أرضك، الري، التسميد العضوي، "
        "والمكافحة الحيوية للآفات.\n\nقولي إنت زارع إيه أو عندك مشكلة إيه في الأرض، وأنا معاك."
    ),
    "en": (
        "😊 That's a bit outside what I can help with. I'm the farming advisor of the Egyptian "
        "Biodynamic Association, and my field is organic farming: your crop, your soil, "
        "irrigation, organic fertilising and biological pest control.\n\nTell me what you grow "
        "or what's going on in your field, and I'm with you."
    ),
    "de": (
        "😊 Das liegt etwas außerhalb dessen, wobei ich helfen kann. Ich bin der Anbauberater "
        "des Ägyptischen Biodynamischen Verbands, mein Gebiet ist der ökologische Anbau: Ihre "
        "Kultur, Ihr Boden, Bewässerung, organische Düngung und biologischer Pflanzenschutz.\n\n"
        "Erzählen Sie mir, was Sie anbauen oder was auf Ihrem Feld los ist."
    ),
}

# A question about the association that its files do not answer. The model never answers
# this from general knowledge: on 16 Dec it invented a founding year, a member count and
# certifications for «ممكن اسئل عن الجمعية». Facts about the association come from its files
# or from a person, never from a guess.
ASSOCIATION_REPLY = {
    "ar": (
        "🌿 أكيد، اسأل براحتك عن الجمعية المصرية للزراعة الحيوية.\n"
        "أقدر أكلمك عن التسجيل في الجمعية وتحويل مزرعتك للزراعة الحيوية، والتدريب والاستشارات، "
        "وشهادة ديميتر واقتصاد المحبة.\n\n"
        "قولي عايز تعرف إيه بالظبط، ولو حابب تنضم اكتب «تسجيل في الجمعية»."
    ),
    "en": (
        "🌿 Of course, ask me anything about the Egyptian Biodynamic Association.\n"
        "I can tell you about joining the association and converting your farm to biodynamic "
        "farming, training and advice, and the Demeter and Economy of Love certification.\n\n"
        "Tell me what you would like to know, or write «register» if you want to join."
    ),
    "de": (
        "🌿 Gern, fragen Sie mich alles über den Ägyptischen Biodynamischen Verband.\n"
        "Ich kann Ihnen von der Mitgliedschaft und der Umstellung Ihres Betriebs auf "
        "biodynamischen Anbau erzählen, von Schulungen und Beratung und von der Demeter- und "
        "Economy-of-Love-Zertifizierung.\n\n"
        "Sagen Sie mir, was Sie wissen möchten, oder schreiben Sie «Anmeldung», um beizutreten."
    ),
}

# The shortest general answer worth sending once its figures are taken out.
MIN_GENERAL_ANSWER_CHARS = 60


async def _general_answer(
    query: str,
    language: str,
    image_parts: list[Any],
    history: list[Any] | None = None,
) -> str | None:
    """The general-knowledge answer for a question the association's files do not cover.

    One call, used by every route that needs it, so the two doors into the bot cannot drift
    apart: the same prompt (it holds the question and the language, nothing about the
    channel), no earlier turns, and no sampling. A question asked on the page and the same
    question asked through the API reach the model as the same request and come back the
    same way. (15 Dec)

    16 Dec: the conversation travels with it, so a follow-up («ولو الأرض مالحة؟») is answered
    about the crop already being discussed. Two doors with the same conversation still send
    the same request: the history is the conversation's, not the door's.

    None means the answer cannot be given safely: empty, or nothing useful left once the
    figures are taken out. A figure comes from the association's files or not at all, so a
    line carrying one is dropped and the farmer is told the engineer gives the exact amount;
    the rest of the advice still goes out instead of the whole answer being thrown away.
    """
    prompt = build_general_answer_prompt(query, language)
    answer = await asyncio.to_thread(
        _generate_answer, prompt, list(history or []), image_parts, True
    )
    if not answer:
        return None
    kept = strip_unsourced_numbers(answer, [], language=language).strip()
    if kept == answer.strip():
        return answer
    body = kept.replace("[[NEEDS_ENGINEER]]", "").strip()
    if len(body) < MIN_GENERAL_ANSWER_CHARS:
        return None
    note = FIGURES_FROM_ENGINEER.get(language, FIGURES_FROM_ENGINEER["ar"])
    return f"{kept}\n\n{note}"


# A provider hiccup, not a verdict: Google answers 503 UNAVAILABLE ("high demand") and 504
# DEADLINE_EXCEEDED on a busy minute, and a read timeout is the same kind of thing. Those
# earn one more try; a rejected key or a retired model does not.
_HICCUP_MARKERS = ("503", "504", "UNAVAILABLE", "DEADLINE_EXCEEDED", "TIMEOUT", "TIMED OUT")
GENERATION_RETRY_DELAY_SECONDS = float(os.environ.get("GENERATION_RETRY_DELAY_SECONDS", "1.5"))

# One generation budget for the whole turn, not one per model call (16 Dec). A turn can ask
# the model twice (the files answer, then the general answer when the files hedge), and two
# separate 32 s budgets added up past the page's 45 s turn timeout, so a slow minute at the
# provider ended in «مشغول». The turn sets this once; every call in it stops at the same
# moment. A ContextVar, because asyncio.to_thread copies it into the worker thread.
_TURN_DEADLINE: contextvars.ContextVar[float | None] = contextvars.ContextVar(
    "turn_generation_deadline", default=None
)


def _is_a_hiccup(exc: Exception) -> bool:
    text = f"{type(exc).__name__}: {exc}".upper()
    return any(marker in text for marker in _HICCUP_MARKERS)


def _generate_answer(
    prompt: str,
    history: list[Any],
    image_parts: list[Any],
    deterministic: bool = False,
) -> str:
    """Call Gemini. Any failure falls back to the extractive answer, and the reason is
    kept in GENERATION_ERROR so the failure is visible rather than papered over.

    Two limits keep one slow model from holding a turn: each call carries its own
    http timeout, and the whole loop stops once the turn's generation budget is spent.
    This is a blocking function; callers on the event loop run it in a worker thread.

    `deterministic` is for the general-knowledge answer: the same question has to come
    back the same way from every door, and a sampled answer does not (15 Dec).
    """
    global GENERATION_ERROR
    if genai_client is None:
        return ""
    contents = [*history, types.Content(role="user", parts=[*image_parts, types.Part.from_text(text=prompt)])]
    last_error: Exception | None = None
    # Models retire: gemini-2.5-flash and gemini-2.0-flash now answer 404 for a new key, so
    # the fallbacks are live flash models the key can actually see (client.models.list()).
    # Measured on a real key: gemini-3.8-flash took ~38 s per answer and returned 503 once;
    # gemini-3.5-flash-lite answered the same question in ~1.1 s with the same citations.
    candidates = (settings.generation_model, *GENERATION_FALLBACK_MODELS)
    system_instruction = ADVISOR_SYSTEM_INSTRUCTION
    if label_enabled():
        system_instruction += DEMO_SYSTEM_NOTE

    call_cap = max(0.1, float(settings.generation_call_timeout_seconds))
    deadline = time.monotonic() + max(0.0, float(settings.generation_budget_seconds))
    turn_deadline = _TURN_DEADLINE.get()
    if turn_deadline is not None:
        deadline = min(deadline, turn_deadline)
    # One more try for a provider hiccup, and only one: a busy minute at Google is not an
    # answer, and «مفيش معلومة» is the wrong thing to tell a farmer because a model was
    # briefly unavailable. The retry lives inside the same budget, so a bad minute cannot
    # stretch the turn past what the turn already allows. (15 Dec)
    retries_left = 1
    for candidate_model in dict.fromkeys(candidates):
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0.05:
                logger.warning("Generation budget spent before trying %s", candidate_model)
                break
            # The call gets the smaller of its own cap and what is left of the budget.
            timeout_ms = int(min(call_cap, remaining) * 1000)
            try:
                response = genai_client.models.generate_content(
                    model=candidate_model,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        temperature=0.0 if deterministic else None,
                        http_options=types.HttpOptions(timeout=timeout_ms),
                    ),
                )
                text = (response.text or "").strip()
                if text:
                    GENERATION_ERROR = None
                    return text
                break
            except Exception as exc:
                # A rejected key, a quota, a retired model: the turn still has to answer.
                last_error = exc
                logger.warning("Generation failed on %s: %s", candidate_model, exc)
                pause = min(GENERATION_RETRY_DELAY_SECONDS, max(0.0, deadline - time.monotonic()))
                if retries_left and _is_a_hiccup(exc) and pause > 0.05:
                    retries_left -= 1
                    time.sleep(pause)
                    continue
                break
    if last_error:
        GENERATION_ERROR = f"{type(last_error).__name__}: {last_error}"[:400]
        logger.error("Generation failed on every candidate model: %s", last_error)
    return ""


_QUESTION_STOPWORDS = {
    "على", "عن", "في", "من", "ايه", "إيه", "هو", "هي", "ما", "هل", "مع", "بعد", "قبل",
    "لو", "او", "أو", "و", "يا", "دة", "ده", "دي", "كل", "اي", "أي", "به", "لة",
    "عندي", "عندنا", "عايز", "عاوز", "افضل", "أفضل", "طريقة", "طرق", "the", "and", "for",
}


def _question_terms(query: str) -> list[str]:
    """The words of the question that carry its subject: crop names are dropped because
    every chunk about that crop would match them, and a match has to mean something."""
    try:
        crops = {crop.lower() for crop in rag_pipeline.detect_crops(query or "")}
    except Exception:
        crops = set()
    terms = []
    for term in re.findall(r"[\w\u0600-\u06FF]{2,}", (query or "").lower()):
        if term in _QUESTION_STOPWORDS or term in crops:
            continue
        if term.startswith("ال") and term[2:] in crops:
            continue
        terms.append(term)
    return terms


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?؟؛])\s+|\s*،\s*|\n+")


def _term_pattern(term: str) -> "re.Pattern[str]":
    """A whole-word matcher that also accepts the definite article.

    "ري" is two letters and sits inside "طريق" and "تجاري"; matching it as a substring is
    how an outreach page became the answer to a watering question.
    """
    escaped = re.escape(term)
    return re.compile(rf"(?<![\w\u0600-\u06FF])(?:ال)?{escaped}(?![\w\u0600-\u06FF])")


def _mentions(text: str, terms: list[str]) -> int:
    """How many of the question's words the text actually uses."""
    return sum(1 for term in terms if _term_pattern(term).search(text))


def _focus_on_question(text: str, query: str, max_sentences: int = 4) -> str:
    """The sentences of a chunk that answer this question, in the order they were written.

    A guide page carries several subjects: the irrigation page opens with the association's
    outreach work and only then gets to watering. Quoting the chunk from its first line
    answers a question the farmer did not ask, so the sentences that carry the question's
    own words are the ones that are kept.
    """
    sentences = [part.strip() for part in _SENTENCE_SPLIT.split(text or "") if part.strip()]
    if len(sentences) <= 1:
        return (text or "").strip()
    terms = _question_terms(query)
    if not terms:
        return " ".join(sentences[:max_sentences])
    scored = []
    for index, sentence in enumerate(sentences):
        scored.append((_mentions(sentence.lower(), terms), index, sentence))
    first_match = next((index for score, index, _text in scored if score), None)
    if first_match is None:
        return " ".join(sentences[:max_sentences])
    # A piece can open mid-list ("8والبوتاسيوم…"): a sentence that starts with a digit or a
    # Latin letter is the tail of the previous one, so the answer starts after it.
    while (
        first_match < len(sentences) - 1
        and re.match(r"^[0-9A-Za-z(\[]", sentences[first_match].strip())
    ):
        first_match += 1
    # Start where the answer starts and keep reading: the sentences before the first match
    # belong to whatever the page was about before the farmer's subject came up.
    return " ".join(sentences[first_match : first_match + max_sentences])


def _extractive_answer(hits: list[dict[str, Any]], query: str = "") -> str:
    """Answer without a model: quote the part of the best chunk that answers the question.

    No prefix: the farmer reads the advice itself, not a note about where it came from. The
    chunk is still the first retrieved hit, so the dashboard can trace it.
    """
    if not hits:
        return ""
    # A table of contents answers nothing, and a page that only mentions the question in
    # passing answers something else: the first hit whose own sentences carry the question
    # is the answer, and the first hit is the fallback when none of them do.
    terms = _question_terms(query)
    fallback = ""
    for hit in hits:
        text = str(hit.get("text", "")).strip()
        if not text:
            continue
        if "الفهرس" in text[:200]:
            continue
        focused = _focus_on_question(text, query)
        if not fallback:
            fallback = focused
        # The match is checked against the whole chunk: the answering sentence can sit deep
        # in a page that opens with something else.
        if not terms or _mentions(text.lower(), terms):
            return focused
    return fallback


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


# A definition question ("ما هو البصل") names a crop but asks for the crop itself. The files
# are advisory: they hold what to do with a crop, not what it is. Answering such a question
# from whichever chunk happens to mention the crop is how a storage paragraph became the
# answer to "what is onion". When the files hold no definition, the honest reply names the
# subjects they do cover and asks which one the farmer wants.
_DEFINITION = re.compile(
    r"^\s*(?:"
    r"ما\s+(?:هو|هي|هما|معنى|تعريف)\s+"
    r"|ايه\s+(?:هو|هي)\s+|إيه\s+(?:هو|هي)\s+"
    r"|عرفني\s+(?:على|عن|ب)\s*|عرّفني\s+(?:على|عن|ب)\s*"
    r"|تعريف\s+|معلومات\s+عن\s+|حدثني\s+عن\s+|كلمني\s+عن\s+"
    r"|what\s+is\s+|what\s+are\s+|tell\s+me\s+about\s+"
    r"|was\s+ist\s+|erzähl\s+mir\s+über\s+"
    r")(?P<subject>[^\n؟?]+?)\s*[؟?.!]*\s*$",
    re.IGNORECASE,
)

# The order a farmer usually wants the subjects in, so the list reads like advice.
_CLARIFY_ORDER = (
    "seeds", "environment", "irrigation", "fertilization", "pest_control", "harvest",
    "post_harvest", "education",
)
_CLARIFY_LABEL = {
    "seeds": "الزراعة والأصناف",
    "environment": "التربة والجو",
    "irrigation": "الري",
    "fertilization": "التسميد",
    "pest_control": "الآفات والأمراض",
    "harvest": "الحصاد",
    "post_harvest": "التخزين والتسويق",
    "education": "خطوات المتابعة",
}


def _crop_subjects(crop: str, limit: int = 6) -> list[str]:
    """The subjects the files actually hold for this crop, in reading order."""
    present: dict[str, int] = {}
    for chunk in rag_pipeline.chunks:
        if str(chunk.get("crop") or "") != crop:
            continue
        axis = str(chunk.get("axis") or "")
        if axis in _CLARIFY_LABEL:
            present[axis] = present.get(axis, 0) + 1
    ordered = [axis for axis in _CLARIFY_ORDER if present.get(axis)]
    ordered += [axis for axis in present if axis not in ordered]
    return [_CLARIFY_LABEL[axis] for axis in ordered[:limit]]


# Price words. A question about the cost of production is a different question and keeps
# its normal path, because that is what the files actually hold.
_PRICE_WORDS = re.compile(
    r"(أسعار|اسعار|سعر|بكام|\bprices?\b|\bprice\b|\bpreis\b|\bpreise\b|\bkosten\b|\bcosts?\b|تكلفة|تكاليف)",
    re.IGNORECASE,
)
_COST_QUESTION = re.compile(
    r"(تكلفة\s*الإنتاج|تكاليف\s*الإنتاج|تكلفة\s*الانتاج|تكاليف\s*الانتاج|production\s+costs?|produktionskosten)",
    re.IGNORECASE,
)
# "How much ..." alone is not a price question: "how much onion seed per feddan" is a seed
# rate. It counts as one only with money or a market unit, and never with seed words.
_AMOUNT_WORDS = re.compile(r"(how\s+much|\bكم\b|\bكام\b)", re.IGNORECASE)
_MONEY_WORDS = re.compile(
    r"(جنيه|جنية|ريال|دولار|يورو|\bEGP\b|\bUSD\b|\bEUR\b|\bLE\b|kilo|\bkg\b|كيلو|كجم)",
    re.IGNORECASE,
)
_SEED_WORDS = re.compile(r"(بذور|تقاوي|تقاوى|شتلات|\bseeds?\b|Saatgut|Setzling)", re.IGNORECASE)


def _is_price_question(text: str) -> bool:
    """A question about a market price, as opposed to one about the cost of producing."""
    body = (text or "").strip()
    if not body:
        return False
    if _PRICE_WORDS.search(body):
        return not _COST_QUESTION.search(body)
    if _AMOUNT_WORDS.search(body) and _MONEY_WORDS.search(body) and not _SEED_WORDS.search(body):
        return True
    return False


def _has_cost_data(crop: str = "") -> bool:
    """Whether the files carry production-cost figures for this crop."""
    try:
        for chunk in rag_pipeline.chunks:
            body = str(chunk.get("text") or "")
            if "تكلفة" not in body and "تكاليف" not in body:
                continue
            if not crop or str(chunk.get("crop") or "").strip() == crop:
                return True
    except Exception:
        return False
    return False


def _available_crops() -> list[str]:
    """The crops the association's files actually cover, for the no-answer reply.

    A few spreadsheet rows carry a row number where the crop belongs; a crop name has
    letters, so those are dropped here instead of being offered to the farmer.
    """
    try:
        counts: dict[str, int] = {}
        for chunk in rag_pipeline.chunks:
            name = str(chunk.get("crop") or "").strip()
            if not name or len(name) > 30 or not re.search(r"[\u0621-\u064A]", name):
                continue
            counts[name] = counts.get(name, 0) + 1
        # The crops the files say most about come first: those are the nearest thing to
        # offer a farmer whose question the files do not answer.
        ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        return [name for name, _count in ordered][:12]
    except Exception:
        return []


def _crop_subjects(crop: str) -> list[str]:
    """The subjects the files hold for one crop."""
    if not crop:
        return []
    try:
        labels = {
            str(chunk.get("axis_label") or "").strip()
            for chunk in rag_pipeline.chunks
            if str(chunk.get("crop") or "").strip() == crop
        }
        return sorted(label for label in labels if label and label != "عام")
    except Exception:
        return []


_BARE_NAME_FILLERS = {
    "عندي", "عندنا", "فيه", "في", "يا", "باشا", "هو", "هي", "ده", "دي",
    # «بصل ابى» is white onion and «بطاطا حلوه» is sweet potato: a colour or a variety
    # qualifier is part of the crop's name, not a subject of its own. (15 Dec)
    "ابي", "ابيض", "ابيضه", "احمر", "حمرا", "بلدي", "جاف", "حلو", "حلوه",
}


def _is_a_bare_crop_name(text: str) -> bool:
    """«بصل ابى» and «بندورة» are the whole question: the crop and nothing else."""
    tokens = normalize_for_match(text or "").split()
    if not tokens or len(tokens) > 4:
        return False
    if detect_axes(text or ""):
        return False
    crops = rag_pipeline.detect_crops(text or "")
    if not crops:
        return False
    # Every spelling the crop is known by, not only its written name: «قوطه» is a tomato
    # and the token in the question is the alias, not «الطماطم». (15 Dec)
    crop_tokens: set[str] = set()
    for crop in crops:
        for spelling in rag_pipeline._crop_spellings.get(crop, []):
            crop_tokens.update(spelling)
            crop_tokens.update(strip_definite_article(token) for token in spelling)
        crop_tokens.update(tokenize(crop, drop_stopwords=False))
        crop_tokens.update(strip_definite_article(t) for t in tokenize(crop, drop_stopwords=False))
    rest = [
        token
        for token in tokens
        if strip_definite_article(token) not in crop_tokens and token not in _BARE_NAME_FILLERS
    ]
    return not rest


def _definition_clarification(text: str, language: str) -> dict[str, Any] | None:
    """A crop definition the files do not hold: name the subjects and ask which one."""
    match = _DEFINITION.match(text or "")
    if match:
        subject = match.group("subject") or ""
    elif _is_a_bare_crop_name(text):
        # A bare crop name asks for that crop. The subject list is a better answer than
        # «مفيش معلومة» about a crop the files do cover. (15 Dec)
        subject = text or ""
    else:
        return None
    crops = rag_pipeline.detect_crops(subject)
    if not crops:
        return None
    crop = crops[0]
    subjects = _crop_subjects(crop)
    if not subjects:
        return None
    joined = "، ".join(subjects[:-1]) + " و" + subjects[-1] if len(subjects) > 1 else subjects[0]
    if language == "en":
        answer = (
            f"The association's files do not carry a written definition of {crop}. "
            f"What they do cover for it: {joined}. Which one shall I open?"
        )
    elif language == "de":
        answer = (
            f"Die Unterlagen der Vereinigung enthalten keine geschriebene Definition von {crop}. "
            f"Behandelt werden: {joined}. Womit soll ich anfangen?"
        )
    else:
        lam = f"لل{crop[2:]}" if crop.startswith("ال") else f"لـ{crop}"
        answer = (
            f"مفيش عندي تعريف مكتوب {lam}، بس عندي إزاي تتعامل معاه. "
            f"الموجود عنه: {joined}.\nتحب نبدأ بأنهي واحد؟"
        )
    return {"crop": crop, "answer": answer}


def _finish_registration(step_result: dict[str, Any], language: str) -> dict[str, Any]:
    """A completed registration, saved where it survives a restart before it is announced.

    The row in SQLite is a working copy: the Space's disk is wiped on restart, so the farmer
    hears "saved" only after the sheet or the dataset has the record. When neither took it,
    the reply says so and asks them to try again, instead of claiming a save that is gone.
    """
    record = step_result.get("registration")
    if not record:
        return step_result
    if durable.save("registration", {**record, "language": language}):
        return step_result
    return {**step_result, "reply": t("reg_not_saved", language)}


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
        step_result = _finish_registration(step_result, language)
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
            # The page reads the reply's language from here. A phone number or an area has
            # no letters, and guessing from it read «0101111» as English and stripped every
            # Arabic word from the reply, leaving «. 11 01.» (16 Dec).
            "language": language,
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
            "language": language,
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

    # 3b. "ما هو البصل" asks for the crop itself, which the advisory files do not define.
    #     A subject list beats a paragraph about storage that merely mentions the crop.
    if text and not has_image:
        clarification = _definition_clarification(text, language)
        if clarification is not None:
            answer = format_message_for_channel(clarification["answer"], channel=channel)
            store.append_message(session_id=session_id, role="user", content=text)
            assistant_message = store.append_message(session_id=session_id, role="assistant", content=answer)
            return {
                "session_id": session_id,
                "channel": channel,
                "route": "clarify",
                "message_id": assistant_message["message_id"],
                "answer": answer,
                "citations": [],
                "has_evidence": False,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "farm_context": session["farm_context"],
                "retrieved": [],
            }

    # 4. Retrieval is the entry point for the question itself. A photo with no caption
    #    retrieves on the crop the farmer already told us about, if there is one.
    crop_hint = str((session.get("farm_context") or {}).get("crop") or "").strip()
    if has_image and not text and crop_hint:
        query = f"{crop_hint} آفات وأمراض"
    else:
        query = text or VISION_QUERY_PLACEHOLDER
    # The files are Arabic, so an English or German question is searched in Arabic while the
    # answer keeps the farmer's language. Without this, every English question looked like a
    # question the files do not cover.
    search_text = text
    # A follow-up («وكام مرة أسقي؟», «ولو الأرض مالحه؟») names no crop, and a retrieval
    # without one searches the whole corpus: the tomato question landed on a basil drying
    # page and a summer-planting question found nothing. The crop from the turn before is
    # the subject of the sentence. A crop named in this question always wins: this is only
    # the fallback when it names none. (15 Dec)
    carried_crop = ""
    if text and not has_image and _looks_like_a_follow_up(text) and not rag_pipeline.detect_crops(text):
        carried_crop = _crop_from_the_turn_before(session_id)

    def _scoped(question: str) -> str:
        """The question with the carried crop in front of it, for the retrievers only."""
        if not carried_crop or not question:
            return question
        return f"{carried_crop} {question}"
    if text and language != "ar" and not has_image:
        # Two ways to find Arabic records from a foreign-language question: the multilingual
        # embedding of the question itself, and the same question translated to Arabic. The
        # search that finds more records wins.
        try:
            from .translate import to_arabic

            translated = await to_arabic(text, language)
        except Exception as exc:  # noqa: BLE001 - searching the original is still better
            logger.warning("Translation step failed: %s", exc)
            translated = ""
        # Retrieval is CPU work over the local index: off the event loop, so one slow
        # question cannot freeze every other visitor's page.
        native_hits = await asyncio.to_thread(
            rag_pipeline.retrieve, _scoped(text), top_k=settings.rag_top_k
        )
        arabic_hits = (
            await asyncio.to_thread(
                rag_pipeline.retrieve, _scoped(translated), top_k=settings.rag_top_k
            )
            if translated
            else []
        )
        if translated:
            print(
                f"query_translated {language}: {translated} "
                f"(native={len(native_hits)} arabic={len(arabic_hits)})",
                flush=True,
            )
        retrieved = arabic_hits if len(arabic_hits) >= len(native_hits) else native_hits
        search_text = translated or text
    else:
        retrieved = await asyncio.to_thread(
            rag_pipeline.retrieve, _scoped(search_text or query), top_k=settings.rag_top_k
        )
    # A question about the association itself («ايه هيا الجمعية؟») shares few words with the
    # pages that describe it, so it found nothing and got the fixed invitation twice in a row
    # (16 Dec). It is searched again with the association's own name, and the pages that
    # describe the association answer it.
    asks_association = (
        bool(text) and not has_image and mentions_association(search_text or text)
        and not rag_pipeline.detect_crops(search_text or text)
    )
    if asks_association:
        association_hits = await asyncio.to_thread(
            rag_pipeline.retrieve,
            f"{search_text or text} {ASSOCIATION_SEARCH_TERMS}",
            top_k=settings.rag_top_k,
        )
        if association_hits:
            retrieved = association_hits
    # The subject the farmer named is decisive: when the crop has nothing on that subject,
    # the answer says so instead of answering from a different subject.
    asked_axes = detect_axes(search_text or text or "")
    axis_gap = bool(asked_axes) and not retrieved
    # A crop the question names that none of the retrieved pages mention: the nearest page is
    # a different crop, and its advice would be wrong for this farmer's field.
    missing_crop = rag_pipeline.uncovered_crop(text, retrieved)
    # What leaves the machine is the farmer's own question plus the association's chunks.
    # The farm profile and the earlier turns stay here: they are the farmer's data and the
    # answer does not need them, so they are not part of the request to the provider.
    # 16 Dec: the conversation travels with the question (CONVERSATION_MEMORY_TURNS, six by
    # default), so the advisor remembers the crop, the place and what was already said, and
    # talks like someone following the conversation. The farm profile still stays here.
    history: list[Any] = _conversation_memory(session_id)
    remembered_farming = in_scope(_memory_text(history))
    prompt = build_rag_augmented_prompt(
        user_query=query,
        retrieved_chunks=retrieved,
        farm_context={} if MINIMAL_PROVIDER_PAYLOAD else session["farm_context"],
        channel=channel,
        language=language,
    )
    if asks_association and retrieved:
        prompt += ABOUT_ASSOCIATION_INSTRUCTION

    no_answer = False
    general_used = False
    raw_answer = ""
    image_parts: list[Any] = []
    if has_image:
        clean_b64 = re.sub(r"^data:[^;]+;base64,", "", image_base64 or "").strip()
        try:
            image_parts.append(types.Part.from_bytes(data=base64.b64decode(clean_b64), mime_type=image_mime))
            prompt += vision_prompt_suffix()
        except Exception:
            logger.warning("Could not decode the attached image; continuing without it.")

    # The order is the same for every door into the bot. The page, the widget API and the
    # messaging channels all run this turn, so a question takes one route whatever it
    # arrived on: (1) the absolute blocklist, (2) a question clearly outside farming,
    # (3) the association's files, (4) organic general knowledge when the files do not
    # cover a farming question, (5) a person when the general answer cannot be given safely.
    #
    # 16 Dec: the scope test used to run before the files and needed a farming word in the
    # message itself, so «الورق بيصفر ليه؟» and the follow-up «ولو الأرض مالحة؟» were
    # refused although the files hold the answer. Now only a question that is clearly about
    # something else (politics, sport, medicine) stops before the files; the scope decides
    # only whether the model may answer from general knowledge. The scope reads the crop the
    # conversation is about too, so a follow-up keeps its subject.
    blocked_question = blocked(text) and not has_image
    # The translated question counts too: an English or German question is also read in
    # the Arabic the files are written in.
    scope_text = " ".join(part for part in (carried_crop, text, search_text) if part)
    outside = clearly_outside(text) and not has_image
    # Gemini answers a farming question the files do not cover, and also a short follow-up
    # in a conversation that is already about farming («طب وبعدين؟»): the memory says what
    # it is about even when the message does not.
    general_allowed = has_image or in_scope(scope_text) or (remembered_farming and not outside)
    # Not farming and not about the association: a friendly word back, not a handoff.
    off_topic = False
    # A question about the association itself is answered from its files or not at all:
    # the model is never asked to describe the association from general knowledge.
    # A farming question that names the association («الجمعية بتنصح بإيه للمن على الطماطم؟»)
    # names a crop too, and stays a farming question.
    about_association = asks_association
    association_reply = False
    # The files cover the question when the pages retrieved are about what was asked:
    # nothing retrieved, or a named crop none of the pages mention, is a question they do
    # not cover, and it takes the general-knowledge step instead of a neighbour's text.
    files_cover = has_image or (bool(retrieved) and not missing_crop)
    # Every model call in this turn shares one budget (see _TURN_DEADLINE).
    _TURN_DEADLINE.set(time.monotonic() + max(0.0, float(settings.generation_budget_seconds)))

    if blocked_question:
        # An absolute stop (drugs, weapons, harm to a person): a person answers this, not the
        # model. Decided first, so a price or a video request cannot intercept it.
        no_answer = True
    elif outside:
        # Politics, sport, medicine: the advisor says kindly what it is for and invites the
        # farming question, instead of handing a football question to an engineer.
        off_topic = True
    elif _is_price_question(text) and not has_image:
        # A price question gets the price answer, whatever the retrieval found: a
        # feasibility study holds production costs, and a cost is not today's price.
        named = rag_pipeline.detect_crops(search_text or text) or []
        price_crop = (named[0] if named else "") or crop_hint
        raw_answer = with_engineer_closing(
            price_reply(language, crop=price_crop, has_costs=_has_cost_data(price_crop)),
            language=language,
            grounded=False,
        )
    elif about_association and not files_cover:
        association_reply = True
    elif not files_cover:
        # Nothing in the files answers this. Inside the farming scope Gemini answers from
        # organic general knowledge, as the association's advisor and marked as such. A
        # question with no farming in it and no farming conversation behind it gets the
        # friendly redirect; a general answer that cannot be given safely goes to a person.
        if not general_allowed:
            off_topic = True
        else:
            general = await _general_answer(query, language, image_parts, history)
            if general is not None:
                # The escalation marker stays in the text: split_escalation_marker below
                # reads it. Stripping it here lost the handoff (escalated was reset there).
                raw_answer = general
                general_used = True
            else:
                no_answer = True
    elif axis_gap:
        raw_answer = axis_gap_answer(
            asked_axes, language, crop_hint or ", ".join(rag_pipeline.detect_crops(text) or [])
        )
    else:
        raw_answer = await asyncio.to_thread(_generate_answer, prompt, history, image_parts)

    if raw_answer and not no_answer and not general_used and hedges_coverage(raw_answer):
        # The files answered nothing and the model said so itself: the same general step,
        # and the same rule when it cannot be given safely. Keeping the hedged files answer
        # here would answer one door differently from the other.
        if about_association:
            association_reply = True
        else:
            general = (
                await _general_answer(query, language, image_parts, history)
                if general_allowed
                else None
            )
            if general is not None:
                raw_answer = general
                general_used = True
            else:
                no_answer = True

    if off_topic:
        raw_answer = OFF_TOPIC_REPLY.get(language, OFF_TOPIC_REPLY["ar"])
    if association_reply:
        raw_answer = ASSOCIATION_REPLY.get(language, ASSOCIATION_REPLY["ar"])

    if no_answer:
        named = rag_pipeline.detect_crops(search_text or text) or []
        named_crop = missing_crop or (named[0] if named else "") or crop_hint
        # The crop the farmer named is the subject of the sentence, even when it is a crop
        # the catalogue does not hold: localize_crop only knows the covered ones.
        subject = localize_crop(named_crop, language) or named_crop
        raw_answer = no_answer_reply(language=language, crop=subject, question=text)

    if not raw_answer:
        if language != "ar" and retrieved and not has_image:
            # The extractive fallback would quote Arabic at a reader who asked in English.
            raw_answer = retry_reply(language)
        else:
            raw_answer = VISION_FALLBACK_ANSWER if has_image else _extractive_answer(retrieved, query)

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
    if asks_for_video(query) and not no_answer and not off_topic:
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

        # The crop name alone does not say what the answer is about: a heading has to carry the
    # subject the farmer asked about, so the crop words are taken out of the check.
    heading_query = query
    for crop_name in rag_pipeline.detect_crops(query) or []:
        heading_query = heading_query.replace(crop_name, " ")
    finalized = finalize_answer(
        raw_answer, retrieved, channel=channel, language=language, question=heading_query
    )
    answer_text = format_message_for_channel(finalized["answer"], channel=channel)
    if text and asks_about_joining(text):
        # A farmer who asked how to join gets the answer and the way to start, in one turn.
        hint = format_message_for_channel(t("registration_hint", language), channel=channel)
        if hint and hint not in answer_text:
            answer_text = f"{answer_text}\n\n{hint}"
    if has_image:
        # One photo is not a diagnosis; every photo answer says so, in its own language.
        answer_text = f"{answer_text}\n\n{vision_caveat(language)}"

    # An answer the files do not cover, and a case beyond organic control, both close the
    # same way: the best next step is an association engineer, with the number when it is
    # configured. CLOSE_EVERY_ANSWER in answers.py extends that to every answer.
    answer_text = with_engineer_closing(
        answer_text,
        language=language,
        # A general-knowledge answer is still an answer: no closing line unless the model
        # itself asked for a person.
        # The off-topic reply is not a gap either: it is the advisor saying what it is for.
        grounded=True if (general_used or off_topic or association_reply) else finalized["has_evidence"],
        escalated=escalated,
    )
    # 16 Dec: the line «الإجابة دي من معرفة عامة، مش من ملفات الجمعية» that opened every
    # general answer is gone at the association's request. The answer is still marked
    # internally (has_evidence is False), and the general prompt still forbids figures,
    # synthetic inputs and any claim that the association's files said it.
    if no_answer:
        # A reply with nothing behind it ends with a way to reach a person: the closing line
        # carries the number, the link opens the chat. The link goes on last, untouched by
        # the formatting that shapes the answer above it.
        closing = engineer_closing(language)
        if closing and closing not in answer_text:
            answer_text = f"{answer_text}\n\n{closing}"
        link = whatsapp_question_link(text, language)
        if link and "wa.me/" not in answer_text:
            answer_text = f"{answer_text}\n\n{link}"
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
        answer_text = answer_text.rstrip() + "\n\nفيديوهات إرشادية من قناة الجمعية:\n" + "\n".join(lines)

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
    # The mount prefix counts: served at /widget/embed, the snippet has to point at
    # /widget/widget.js, or the page asks for a file that is not there.
    # The scheme does too: a proxy terminates TLS and hands the app a plain http request, so
    # request.base_url alone would print an http snippet that an https page refuses to load.
    # The forwarded headers say what the visitor actually used. (15 Dec)
    mounted_at = (request.scope.get("root_path") or "").rstrip("/")
    forwarded_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
    scheme = forwarded_proto or request.url.scheme or "http"
    forwarded_host = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
    host = forwarded_host or request.url.netloc
    base_url = (
        os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
        or f"{scheme}://{host}{mounted_at}"
    )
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
    """Turn a voice question's answer into a voice note, or leave the text alone.

    Every failure here is silent by design: no key, no quota, no ffmpeg, a rejected model.
    The farmer gets the text answer and is never told the voice attempt failed.
    """
    if not event.get("_voice_in"):
        return turn
    if not tts.enabled():
        return turn
    try:
        audio = await tts.synthesize(
            turn.get("spoken_text") or turn.get("answer") or "",
            language=turn.get("language") or "ar",
            client=genai_client,
        )
    except Exception:
        logger.exception("Voice answer failed; sending text")
        return turn
    if not audio:
        return turn
    return {**turn, "voice_audio": audio, "voice_mime": "audio/ogg"}


async def _deliver(event: dict[str, Any], channel: str, turn: dict[str, Any], dispatch: Any) -> dict[str, Any]:
    """Send one answer: as a voice note plus a short line when there is audio, else as text.

    Returns what the channel reported, so a synchronous call can say whether the reply went
    out or was only built (no Meta credentials means sandbox_preview).
    """
    audio = turn.get("voice_audio")
    if audio:
        if channel == "whatsapp":
            sent = await dispatch_whatsapp_audio(event["external_user_id"], audio, turn.get("voice_mime") or "audio/ogg")
        else:
            sent = await dispatch_messenger_audio(event["external_user_id"], audio, turn.get("voice_mime") or "audio/ogg")
        footer = turn.get("voice_footer") or ""
        if footer:
            await dispatch(event["external_user_id"], footer, None)
        return sent or {}
    sent = await dispatch(event["external_user_id"], turn["answer"], turn.get("quick_replies"))
    return sent or {}


async def _answer_and_deliver(event: dict[str, Any], channel: str, dispatch: Any) -> None:
    """Answer one inbound event and send the reply, after Meta has already been acknowledged."""
    language = detect_language(event.get("text"))
    limit_key = key_for(channel, event.get("external_user_id") or "")
    if not limiter.allow(limit_key):
        # Over the limit: answer with the notice instead of spending a model call on it.
        await dispatch(event["external_user_id"], RATE_LIMITED[language], None)
        return
    try:
        turn = await _run_channel_event(event, channel=channel)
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
        results.append({"inbound": event, "advisor_turn": turn, "delivery": delivery})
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
        results.append({"inbound": event, "advisor_turn": turn, "delivery": delivery})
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


