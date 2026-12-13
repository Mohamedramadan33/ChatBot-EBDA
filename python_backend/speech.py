"""Voice replies: turn an answer into a short voice note in the farmer's language.

Many farmers send voice notes because reading and typing are hard for them, so an
answer to a voice note is sent back as text (with its sources) *and* as audio.

The audio is made with edge-tts (Microsoft's neural voices, no key needed), which has
Egyptian Arabic voices (ar-EG-SalmaNeural, ar-EG-ShakirNeural). The Gemini audio models
on a free-tier key have no quota, so they are not used here. Only the answer text is
sent to the speech service, never the farmer's own message or details.

Settings (.env):
  VOICE_REPLIES   auto (default): voice when the farmer sent voice
                  always: voice with every answer
                  off: never
  VOICE_AR / VOICE_EN / VOICE_DE   the voice per language
"""
from __future__ import annotations

import logging
import os
import re

logger = logging.getLogger("agripulse")

DEFAULT_VOICES = {
    "ar": "ar-EG-SalmaNeural",
    "en": "en-US-AvaNeural",
    "de": "de-DE-KatjaNeural",
}

# A voice note longer than this is hard to follow on a phone; the text has the rest.
MAX_SPOKEN_CHARS = 900

_SOURCES_MARKERS = ("📄", "المصادر من ملفات الجمعية", "Sources from the association", "Quellen aus den Unterlagen", "Quellen aus den Dateien")
_VIDEO_MARKERS = ("فيديوهات إرشادية", "Guidance videos", "Lehrvideos")


def voice_mode() -> str:
    mode = (os.environ.get("VOICE_REPLIES") or "auto").strip().lower()
    if mode in ("0", "false", "no", "off"):
        return "off"
    return "always" if mode == "always" else "auto"


def should_reply_with_voice(farmer_sent_voice: bool) -> bool:
    mode = voice_mode()
    if mode == "off":
        return False
    return mode == "always" or farmer_sent_voice


def voice_for(language: str) -> str:
    env_name = f"VOICE_{(language or 'ar').upper()}"
    return (os.environ.get(env_name) or DEFAULT_VOICES.get(language) or DEFAULT_VOICES["ar"]).strip()


def spoken_text(answer: str) -> str:
    """The part of an answer worth hearing: no source list, links, or formatting marks."""
    text = answer or ""
    for marker in (*_SOURCES_MARKERS, *_VIDEO_MARKERS):
        index = text.find(marker)
        if index > 0:
            text = text[:index]
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_`#▪]", "", text)
    text = re.sub(r"^\s*[•\-]\s*", "", text, flags=re.MULTILINE)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    # Each bullet becomes a sentence, so the voice pauses between points.
    joined = " ".join(line if line.endswith((".", "؟", "?", "!", ":", "،")) else line + "." for line in lines)
    joined = re.sub(r"\s{2,}", " ", joined).strip()
    if len(joined) > MAX_SPOKEN_CHARS:
        cut = joined[:MAX_SPOKEN_CHARS]
        end = max(cut.rfind("."), cut.rfind("؟"), cut.rfind("?"))
        joined = cut[: end + 1] if end > 200 else cut
    return joined


async def synthesize(answer: str, language: str = "ar") -> tuple[bytes | None, str]:
    """MP3 bytes of the spoken answer, or (None, mime) when speech is unavailable."""
    text = spoken_text(answer)
    if not text:
        return None, "audio/mpeg"
    try:
        import edge_tts
    except ImportError:
        logger.warning("edge-tts is not installed; voice replies are off.")
        return None, "audio/mpeg"
    try:
        communicate = edge_tts.Communicate(text, voice_for(language))
        chunks: list[bytes] = []
        async for item in communicate.stream():
            if item.get("type") == "audio" and item.get("data"):
                chunks.append(item["data"])
        audio = b"".join(chunks)
        return (audio or None), "audio/mpeg"
    except Exception as exc:
        logger.warning("Voice reply could not be generated: %s", exc)
        return None, "audio/mpeg"
