"""AgriPulse FastAPI application: retrieval-first advisor + verified multi-channel webhooks."""
from __future__ import annotations

import base64
import json
import logging
import re
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from .answers import finalize_answer
from .channels import (
    dispatch_messenger_reply,
    dispatch_whatsapp_reply,
    parse_messenger_inbound,
    parse_payload,
    parse_whatsapp_inbound,
    verify_meta_signature,
    verify_meta_webhook,
)
from .config import settings
from .external_connectors import sync_isric_soilgrids_profile, sync_open_meteo_ag_weather
from .flow_engine import evaluate_flow_turn
from .idempotency import is_duplicate
from .limits import limiter
from .media import download_url_bytes, download_whatsapp_media, transcribe_audio
from .persona import (
    ADVISOR_SYSTEM_INSTRUCTION,
    build_rag_augmented_prompt,
    format_message_for_channel,
)
from .rag_pipeline import AgronomyRAGPipeline
from .registration import RegistrationStore
from .router import menu_text, route_message
from .webui import render_chat_page
from .session_store import SessionAndFeedbackStore
from .vision import VISION_FALLBACK_ANSWER, VISION_QUERY_PLACEHOLDER, vision_prompt_suffix
from .weather_advisory import spray_and_irrigation_advisory

logger = logging.getLogger("agripulse")

MAX_HISTORY_TURNS = 8
EXTRACTIVE_PREFIX = "من ملفات الجمعية (مقتطف بدون موديل توليد):"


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


@asynccontextmanager
async def lifespan(_app: FastAPI):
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
    # Models retire: gemini-2.5-flash and gemini-2.0-flash now answer 404 for a new key, so
    # the fallbacks are live flash models the key can actually see (client.models.list()).
    # Measured on a real key: gemini-3.8-flash took ~38 s per answer and returned 503 once;
    # gemini-3.5-flash-lite answered the same question in ~1.1 s with the same citations.
    candidates = (
        settings.generation_model,
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
    )
    for candidate_model in dict.fromkeys(candidates):
        try:
            response = genai_client.models.generate_content(
                model=candidate_model,
                contents=contents,
                config=types.GenerateContentConfig(system_instruction=ADVISOR_SYSTEM_INSTRUCTION),
            )
            text = (response.text or "").strip()
            if text:
                GENERATION_ERROR = None
                return text
        except Exception as exc:
            # A rejected key, a quota, a retired model: the turn still has to answer.
            last_error = exc
            logger.warning("Generation failed on %s: %s", candidate_model, exc)
    if last_error:
        GENERATION_ERROR = f"{type(last_error).__name__}: {last_error}"[:400]
        logger.error("Generation failed on every candidate model: %s", last_error)
    return ""


def _extractive_answer(hits: list[dict[str, Any]]) -> str:
    """Answer without a model: quote the best chunk and let the citation layer label it."""
    if not hits:
        return ""
    best = hits[0]
    return f"{EXTRACTIVE_PREFIX}\n{best.get('text', '').strip()}"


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

    # 1. An open registration draft continues until it is finished or cancelled.
    if registrations.active_draft(session_id) and not has_image:
        step_result = registrations.step(session_id, text)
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
        answer = format_message_for_channel(menu_text(), channel=channel)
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
    if route is not None and route.kind == "registration":
        step_result = registrations.start(session_id, channel=channel, external_user_id=external_user_id)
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
    if not has_image:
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

    # 4. Retrieval is the entry point for the question itself.
    query = text or VISION_QUERY_PLACEHOLDER
    retrieved = rag_pipeline.retrieve(query, top_k=settings.rag_top_k)
    history = store.get_genai_history(session_id, max_turns=MAX_HISTORY_TURNS)
    prompt = build_rag_augmented_prompt(
        user_query=query,
        retrieved_chunks=retrieved,
        farm_context=session["farm_context"],
        channel=channel,
    )

    image_parts: list[Any] = []
    if has_image:
        clean_b64 = re.sub(r"^data:[^;]+;base64,", "", image_base64 or "").strip()
        try:
            image_parts.append(types.Part.from_bytes(data=base64.b64decode(clean_b64), mime_type=image_mime))
            prompt += vision_prompt_suffix()
        except Exception:
            logger.warning("Could not decode the attached image; continuing without it.")

    raw_answer = _generate_answer(prompt, history, image_parts)
    if not raw_answer:
        raw_answer = VISION_FALLBACK_ANSWER if has_image else _extractive_answer(retrieved)

    finalized = finalize_answer(raw_answer, retrieved, channel=channel)
    answer_text = format_message_for_channel(finalized["answer"], channel=channel)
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

    return {
        "session_id": session_id,
        "channel": channel,
        "route": "rag",
        "message_id": assistant_message["message_id"],
        "answer": answer_text,
        "quick_replies": ((flow_turn or {}).get("quick_replies") or []) if present_options else [],
        "citations": finalized["citations"],
        "has_evidence": finalized["has_evidence"],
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
    }


@app.get("/", response_class=HTMLResponse)
@app.get("/chat", response_class=HTMLResponse)
async def chat_page() -> str:
    """The web face of the bot: same advisor turn as WhatsApp and Messenger."""
    return render_chat_page(demo=settings.demo_mode)


@app.post("/api/chat")
@app.post("/webhooks/widget")
async def widget_chat_endpoint(req: ChatRequest) -> dict[str, Any]:
    has_text = bool(req.message and req.message.strip())
    has_image = bool(req.image_base64 and req.image_base64.strip())
    if not has_text and not has_image:
        raise HTTPException(status_code=400, detail="يرجى كتابة سؤالك أو إرفاق صورة النبات للفحص.")
    decision = limiter.check(req.external_user_id or req.session_id)
    if not decision.allowed:
        return {
            "session_id": req.session_id,
            "channel": req.channel,
            "route": "rate_limited",
            "answer": decision.message,
            "citations": [],
            "has_evidence": False,
            "limited": decision.reason,
        }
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


VOICE_NOTE_UNREADABLE = (
    "وصلت رسالتك الصوتية، لكن تعذر تفريغها الآن. "
    "اكتب سؤالك نصاً وأنا أجاوبك من ملفات الجمعية."
)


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
        if not text:
            return {
                **base,
                "route": "audio",
                "answer": format_message_for_channel(VOICE_NOTE_UNREADABLE, channel),
            }

    return await run_advisor_turn(
        session_id=event["session_id"],
        user_message=text,
        channel=channel,
        external_user_id=event["external_user_id"],
        image_base64=image_base64,
        image_mime=image_mime,
    )


@app.get("/webhooks/whatsapp")
async def whatsapp_verify(
    hub_mode: str | None = Query(default=None, alias="hub.mode"),
    hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
):
    return verify_meta_webhook(hub_mode, hub_verify_token, hub_challenge, settings.whatsapp_verify_token)


@app.post("/webhooks/whatsapp")
async def whatsapp_inbound(request: Request, x_hub_signature_256: str | None = Header(default=None)) -> dict[str, Any]:
    raw_body = await request.body()
    verify_meta_signature(raw_body, x_hub_signature_256, settings.meta_app_secret)
    payload = parse_payload(raw_body)
    results = []
    for event in parse_whatsapp_inbound(payload):
        if is_duplicate(f"wa:{event.get('message_id', '')}"):
            continue
        decision = limiter.check(event["external_user_id"])
        if not decision.allowed:
            await dispatch_whatsapp_reply(event["external_user_id"], decision.message, None)
            results.append({"inbound": event, "limited": decision.reason})
            continue
        turn = await _run_channel_event(event, channel="whatsapp")
        delivery = await dispatch_whatsapp_reply(
            event["external_user_id"], turn["answer"], turn.get("quick_replies")
        )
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
async def messenger_inbound(request: Request, x_hub_signature_256: str | None = Header(default=None)) -> dict[str, Any]:
    raw_body = await request.body()
    verify_meta_signature(raw_body, x_hub_signature_256, settings.meta_app_secret)
    payload = parse_payload(raw_body)
    results = []
    for event in parse_messenger_inbound(payload):
        if is_duplicate(f"fb:{event.get('message_id', '')}"):
            continue
        decision = limiter.check(event["external_user_id"])
        if not decision.allowed:
            await dispatch_messenger_reply(event["external_user_id"], decision.message, None)
            results.append({"inbound": event, "limited": decision.reason})
            continue
        turn = await _run_channel_event(event, channel="messenger")
        delivery = await dispatch_messenger_reply(
            event["external_user_id"], turn["answer"], turn.get("quick_replies")
        )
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
