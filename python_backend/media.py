"""Inbound media for the messaging channels.

The WhatsApp Cloud API never sends the file itself: it sends a media id that has to be
exchanged for a short-lived URL, and that URL still needs the access token. Messenger
sends a plain attachment URL instead. Voice notes arrive as audio that has to be
transcribed before the advisor can read it.

This module is the single place those steps live, so a leaf photo or a voice note is
handled the same way whichever entry point receives it.
"""
from __future__ import annotations

import asyncio
import logging
import re

import httpx

from .config import settings

logger = logging.getLogger("agripulse")

GRAPH_MEDIA_URL = "https://graph.facebook.com/v21.0/{media_id}"

# The advisor answers in three languages, so the transcription must not assume Arabic:
# it writes down what was said, in the language it was said in, and the turn's language
# detection then runs on the transcript exactly as it would on a typed question.
TRANSCRIBE_PROMPT = (
    "فرّغ هذه الرسالة الصوتية بدقة كما نطقها المتحدث، بنفس لغته (عربي أو لهجة مصرية أو "
    "إنجليزي أو ألماني)، واكتب النص فقط بدون أي تعليق أو ترجمة. "
    "Transcribe the audio exactly as spoken, in the speaker's own language, and write only "
    "the transcript."
)

# Gemini takes audio inline up to 20 MB of total request; a voice note is far smaller, so
# anything larger than this is not a voice note and is not sent.
MAX_AUDIO_BYTES = 15 * 1024 * 1024


async def download_whatsapp_media(media_id: str) -> tuple[bytes | None, str]:
    """Exchange a WhatsApp media id for its bytes. Returns (bytes, mime); never raises."""
    if not settings.whatsapp_access_token or not media_id:
        return None, "image/jpeg"
    headers = {"Authorization": f"Bearer {settings.whatsapp_access_token}"}
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            meta_response = await client.get(GRAPH_MEDIA_URL.format(media_id=media_id), headers=headers)
            meta_response.raise_for_status()
            info = meta_response.json()
            media_url = info.get("url")
            mime = info.get("mime_type") or "image/jpeg"
            if not media_url:
                return None, mime
            binary_response = await client.get(media_url, headers=headers)
            binary_response.raise_for_status()
            return binary_response.content, mime
    except Exception as exc:
        logger.warning("WhatsApp media download failed (%s): %s", media_id, exc)
        return None, "image/jpeg"


async def download_url_bytes(url: str) -> tuple[bytes | None, str]:
    """Fetch an attachment URL (Messenger sends these). Returns (bytes, content type)."""
    if not url:
        return None, "image/jpeg"
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()
            content_type = response.headers.get("content-type", "image/jpeg").split(";")[0].strip()
            return response.content, content_type or "image/jpeg"
    except Exception as exc:
        logger.warning("URL media download failed: %s", exc)
        return None, "image/jpeg"


def _build_client():
    """A Gemini client for transcription, or None when no key is configured."""
    if not settings.has_gemini():
        return None
    try:
        from google import genai

        return genai.Client(api_key=settings.gemini_api_key)
    except Exception as exc:  # pragma: no cover - depends on SDK internals
        logger.error("Could not initialise the Gemini client for transcription: %s", exc)
        return None



QUESTION_READING_PROMPT = (
    "اقرأ الصورة. لو فيها أسئلة مكتوبة، اكتب كل الأسئلة اللي فيها — كل سؤال في سطر لوحده، "
    "بالنص اللي مكتوب، بدون ترقيم وبدون أي كلام تاني. متسيبش ولا سؤال: لو الورقة فيها تلات "
    "أسئلة لازم تطلع تلات سطور. لو مفيش أسئلة مكتوبة (صورة نبات أو حشرة)، اكتب كلمة واحدة: NONE."
)



IMAGE_KIND_PROMPT = (
    "صنّف الصورة. اكتب كلمة واحدة بس من دول:\n"
    "QUESTIONS — ورقة أو شاشة فيها أسئلة زراعية مكتوبة.\n"
    "PLANT — نبات أو ورقة أو ثمرة أو حشرة أو تربة أو حقل.\n"
    "DOCUMENT — وثيقة أو ورقة رسمية أو بطاقة أو فاتورة أو شاشة فيها بيانات شخصية (اسم، رقم قومي، "
    "تليفون، عنوان، حساب بنكي، رقم بطاقة).\n"
    "OTHER — أي حاجة تانية."
)


async def classify_image(image_bytes: bytes, mime_type: str = "image/jpeg", client=None) -> str:
    """QUESTIONS, PLANT, DOCUMENT or OTHER — what the farmer actually sent.

    The page accepts uploads from anyone, and an image leaves the machine to the provider.
    A document with personal details is refused before anything is sent for an answer.
    """
    if not image_bytes:
        return "OTHER"
    client = client or _build_client()
    if client is None:
        return "OTHER"

    def _sync_call() -> str:
        from google.genai import types

        part = types.Part.from_bytes(data=image_bytes, mime_type=(mime_type or "image/jpeg").split(";")[0])
        response = client.models.generate_content(
            model=settings.generation_model,
            contents=[part, IMAGE_KIND_PROMPT],
        )
        return (getattr(response, "text", "") or "").strip().upper()

    try:
        text = await asyncio.to_thread(_sync_call)
    except Exception as exc:
        logger.warning("Could not classify the image: %s", exc)
        return "OTHER"
    for kind in ("QUESTIONS", "PLANT", "DOCUMENT"):
        if kind in text:
            return kind
    return "OTHER"

async def read_questions(image_bytes: bytes, mime_type: str = "image/jpeg", client=None) -> list[str]:
    """The written questions in a photographed page, one per line; empty for a plant photo.

    A sheet of three questions needs three retrievals: one pass over the whole page answers
    the first question well and the rest from whatever happened to be in the same chunk.
    """
    if not image_bytes:
        return []
    client = client or _build_client()
    if client is None:
        return []

    def _sync_call() -> str:
        from google.genai import types

        part = types.Part.from_bytes(data=image_bytes, mime_type=(mime_type or "image/jpeg").split(";")[0])
        response = client.models.generate_content(
            model=settings.generation_model,
            contents=[part, QUESTION_READING_PROMPT],
        )
        return (getattr(response, "text", "") or "").strip()

    try:
        text = await asyncio.to_thread(_sync_call)
    except Exception as exc:
        logger.warning("Could not read the questions from the image: %s", exc)
        return []
    if not text or text.strip().upper().startswith("NONE"):
        return []
    questions = []
    for line in text.splitlines():
        line = line.strip(" -•\t\u200f\u200e")
        if not line:
            continue
        # A sheet of three questions often comes back as one line. The question marks and the
        # numbering still separate them, so they are split out instead of being answered as one.
        parts = re.split(r"(?<=[؟?])|\s+(?=(?:س|Q|F)\s?\d)", line)
        for part in parts:
            part = part.strip(" -•\t\u200f\u200e")
            part = re.sub(r"^(?:س|Q|F)\s?\d+\s*[-–).:]?\s*", "", part).strip()
            part = re.sub(r"^\d+\s*[-–).:]\s*", "", part).strip()
            if len(part) >= 8:
                questions.append(part)
    return questions[:6]

async def transcribe_audio(audio_bytes: bytes, mime_type: str = "audio/ogg", client=None) -> str:
    """Transcribe a voice note to text. Empty string when there is no key or no audio."""
    if not audio_bytes or len(audio_bytes) > MAX_AUDIO_BYTES:
        return ""
    client = client or _build_client()
    if client is None:
        logger.info("No GEMINI_API_KEY: a voice note cannot be transcribed.")
        return ""

    def _sync_call() -> str:
        from google.genai import types

        clean_mime = (mime_type or "audio/ogg").split(";")[0].strip() or "audio/ogg"
        part = types.Part.from_bytes(data=audio_bytes, mime_type=clean_mime)
        response = client.models.generate_content(
            model=settings.generation_model,
            contents=[types.Content(role="user", parts=[part, types.Part.from_text(text=TRANSCRIBE_PROMPT)])],
        )
        return (response.text or "").strip()

    try:
        return await asyncio.to_thread(_sync_call)
    except Exception as exc:
        logger.warning("Audio transcription failed: %s", exc)
        return ""
