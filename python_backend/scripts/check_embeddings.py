#!/usr/bin/env python3
"""Confirm the configured Gemini models actually work on this account.

The repository's original default embedding model id was never verified against a live
account, so the vector half of retrieval may never have run. This prints exactly what the
API returns, so the model id can be settled from evidence rather than from a guess.

    export GEMINI_API_KEY=...
    python3 -m python_backend.scripts.check_embeddings
"""
from __future__ import annotations

import sys

from python_backend.config import settings


def main() -> int:
    if not settings.has_gemini():
        print("GEMINI_API_KEY is not set: nothing to check.")
        return 2

    from google import genai

    client = genai.Client(api_key=settings.gemini_api_key)
    status = 0

    print(f"embedding model: {settings.embedding_model}")
    try:
        response = client.models.embed_content(
            model=settings.embedding_model, contents=["اختبار تضمين عربي", "حبة البركة والري"]
        )
        vectors = list(response.embeddings or [])
        print(f"  ok: {len(vectors)} vector(s), dimension {len(vectors[0].values) if vectors else 0}")
    except Exception as exc:
        status = 1
        print(f"  FAILED: {type(exc).__name__}: {exc}")
        print("  Set GEMINI_EMBEDDING_MODEL to a model your account can call, then retry.")

    print(f"generation model: {settings.generation_model}")
    try:
        response = client.models.generate_content(
            model=settings.generation_model, contents="اكتب كلمة واحدة: تم"
        )
        print(f"  ok: {(response.text or '').strip()[:60]!r}")
    except Exception as exc:
        status = 1
        print(f"  FAILED: {type(exc).__name__}: {exc}")

    return status


if __name__ == "__main__":
    sys.exit(main())
