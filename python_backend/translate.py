"""A question in English or German is searched in Arabic.

The association's files are Arabic. A lexical search with English words finds nothing in
them, which used to look like "we have no information" for a question the files answer
fully. The question is turned into Arabic first, the Arabic words do the searching, and the
answer still comes back in the language the farmer used.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re

from .config import settings

logger = logging.getLogger("agripulse")

MODEL = os.environ.get("TRANSLATE_MODEL", settings.generation_model)

ARABIC = re.compile(r"[\u0600-\u06FF]")

PROMPT = (
    "Translate this agricultural question into Egyptian Arabic so it can be searched in an "
    "Arabic farming guide. Keep crop names and numbers exactly. Use the words an Egyptian "
    "farmer and the association's own guides use: أصناف for varieties (not أنواع), ري for "
    "irrigation, تسميد for fertilising, مكافحة for pest control, حصاد for harvest, تخزين or "
    "بعد الحصاد for storage, تقاوى for seed rate, مواعيد الزراعة for planting dates, "
    "الشتل for transplanting. Answer with the Arabic question only, no explanation, no "
    "quotes, no transliteration.\n\n"
)


def _translate_blocking(text: str) -> str:
    from google import genai

    client = genai.Client(api_key=settings.gemini_api_key)
    response = client.models.generate_content(model=MODEL, contents=PROMPT + text)
    body = (getattr(response, "text", "") or "").strip()
    body = body.splitlines()[0].strip().strip('"').strip("«»")
    return body if ARABIC.search(body) else ""


async def to_arabic(text: str, language: str = "en") -> str:
    """The Arabic wording of the question, or "" when it could not be translated."""
    body = (text or "").strip()
    if not body or language == "ar" or not settings.has_gemini():
        return ""
    try:
        return await asyncio.to_thread(_translate_blocking, body)
    except Exception as exc:  # noqa: BLE001 - a failed translation must not stop the answer
        logger.warning("Query translation failed: %s", exc)
        return ""
