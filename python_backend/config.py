"""Environment & runtime configuration for the AgriPulse Python backend.

Security posture: webhook secrets and verification tokens have **no defaults**. A
guessable default token is the same as no token, so an unset value now fails closed
(the webhook refuses the request) instead of falling back to a string in the source.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import os

# Read the repository's .env (if any) so DATA_DIR, keys and tokens set there apply to the
# API, the demo app and the eval scripts alike. Real environment variables win.
# The test suite sets AGRIPULSE_NO_DOTENV so a developer's real keys never reach tests.
if not os.environ.get("AGRIPULSE_NO_DOTENV"):
    try:
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    except ImportError:  # python-dotenv is in requirements; tolerate its absence
        pass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


# Tried in order after GEMINI_MODEL when a call fails (retired model, 503, quota).
GENERATION_FALLBACK_MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash")


@dataclass(frozen=True)
class Settings:
    # Engine & free-tier models
    gemini_api_key: str = field(default_factory=lambda: _env("GEMINI_API_KEY"))
    generation_model: str = field(default_factory=lambda: _env("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    embedding_model: str = field(
        default_factory=lambda: _env("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    )

    # Local zero-cost storage paths
    data_dir: str = field(default_factory=lambda: _env("DATA_DIR", "./data"))
    chroma_persist_dir: str = field(
        default_factory=lambda: _env("CHROMA_PERSIST_DIR", "./.local_store/chroma")
    )
    chroma_collection: str = field(default_factory=lambda: _env("CHROMA_COLLECTION", "agripulse_agronomy_kb"))
    sqlite_db_path: str = field(default_factory=lambda: _env("SQLITE_DB_PATH", "./.local_store/agripulse.db"))
    chunk_db_path: str = field(
        default_factory=lambda: _env("CHUNK_DB_PATH", "./.local_store/chunks.db")
    )

    # Retrieval tuning
    rag_top_k: int = field(default_factory=lambda: int(_env("RAG_TOP_K", "6")))
    # Cosine similarity floor for the vector side. Calibrate with python_backend/eval/run_eval.py.
    rag_min_similarity: float = field(default_factory=lambda: float(_env("RAG_MIN_SIMILARITY", "0.55")))
    # Raw BM25 floor for the lexical side. Calibrate with the same script.
    rag_min_lexical_score: float = field(default_factory=lambda: float(_env("RAG_MIN_LEXICAL_SCORE", "3.0")))

    # Generation time budgets, in seconds. A single model call may not outlast the first;
    # all the model work of one turn may not outlast the second, so a slow model cannot
    # hold the page open while the fallbacks go untried.
    generation_call_timeout_seconds: float = field(
        default_factory=lambda: float(_env("GENERATION_CALL_TIMEOUT_SECONDS", "20"))
    )
    generation_budget_seconds: float = field(
        default_factory=lambda: float(_env("GENERATION_BUDGET_SECONDS", "32"))
    )

    # Meta webhooks. META_APP_SECRET is required for any POST webhook; without it the
    # endpoints refuse traffic rather than trusting unverified payloads.
    meta_app_secret: str = field(default_factory=lambda: _env("META_APP_SECRET"))
    whatsapp_verify_token: str = field(default_factory=lambda: _env("WHATSAPP_VERIFY_TOKEN"))
    whatsapp_access_token: str = field(default_factory=lambda: _env("WHATSAPP_ACCESS_TOKEN"))
    whatsapp_phone_number_id: str = field(default_factory=lambda: _env("WHATSAPP_PHONE_NUMBER_ID"))
    messenger_verify_token: str = field(default_factory=lambda: _env("MESSENGER_VERIFY_TOKEN"))
    messenger_page_access_token: str = field(default_factory=lambda: _env("MESSENGER_PAGE_ACCESS_TOKEN"))
    instagram_verify_token: str = field(default_factory=lambda: _env("INSTAGRAM_VERIFY_TOKEN"))
    instagram_access_token: str = field(default_factory=lambda: _env("INSTAGRAM_ACCESS_TOKEN"))

    # Optional external agricultural data connectors (Open-Meteo & ISRIC need no key)
    openweather_api_key: str = field(default_factory=lambda: _env("OPENWEATHER_API_KEY"))
    usda_quickstats_api_key: str = field(default_factory=lambda: _env("USDA_QUICKSTATS_API_KEY"))

    # Knowledge promotion is an admin action, not a farmer action.
    admin_promote_token: str = field(default_factory=lambda: _env("ADMIN_PROMOTE_TOKEN"))

    def has_gemini(self) -> bool:
        return bool(self.gemini_api_key)

    def webhook_readiness(self) -> dict[str, bool]:
        """Which webhook credentials are configured. Never returns the values."""
        return {
            "meta_app_secret": bool(self.meta_app_secret),
            "whatsapp_verify_token": bool(self.whatsapp_verify_token),
            "whatsapp_access_token": bool(self.whatsapp_access_token),
            "whatsapp_phone_number_id": bool(self.whatsapp_phone_number_id),
            "messenger_verify_token": bool(self.messenger_verify_token),
            "messenger_page_access_token": bool(self.messenger_page_access_token),
            "instagram_verify_token": bool(self.instagram_verify_token),
            "instagram_access_token": bool(self.instagram_access_token),
        }

    def missing_webhook_secrets(self) -> list[str]:
        readiness = self.webhook_readiness()
        return [name for name, configured in readiness.items() if not configured]


settings = Settings()
