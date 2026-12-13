"""One app, one database, one set of fakes for every feature test in this folder.

The environment has to be set before `python_backend.main` is imported, so it happens here,
once, at collection time. Each test then gets the real app on an empty data directory with
retrieval stubbed to a known corpus and the outbound senders captured.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

WORKDIR = Path(tempfile.mkdtemp(prefix="ebda-tests-"))
os.environ.update(
    {
        "DATA_DIR": str(WORKDIR / "data"),
        "CHUNK_DB_PATH": str(WORKDIR / "chunks.db"),
        "SQLITE_DB_PATH": str(WORKDIR / "app.db"),
        "CHROMA_PERSIST_DIR": str(WORKDIR / "chroma"),
        "META_APP_SECRET": "test-secret",
        "WHATSAPP_VERIFY_TOKEN": "test-verify",
        "MESSENGER_VERIFY_TOKEN": "test-verify",
        "GEMINI_API_KEY": "",
        "WEBHOOK_FAST_ACK": "0",
        "RATE_LIMIT_MAX": "200",
        "RATE_LIMIT_WINDOW_SECONDS": "600",
        "ADMIN_DASHBOARD_TOKEN": "dash-token",
        # The free edge-tts voice needs the network; the tests use the faked Gemini voice only.
        "VOICE_EDGE_FALLBACK": "0",
        # Never read the developer's .env: the tests define their whole environment here.
        "AGRIPULSE_NO_DOTENV": "1",
    }
)
os.environ.pop("HANDOFF_WHATSAPP_NUMBER", None)
os.environ.pop("VOICE_REPLIES", None)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from python_backend import main  # noqa: E402
from tests.helpers import StubRag  # noqa: E402


@pytest.fixture(autouse=True)
def stub_retrieval(monkeypatch: pytest.MonkeyPatch) -> StubRag:
    """Every test runs against the stub corpus, never against real retrieval."""
    rag = StubRag()
    monkeypatch.setattr(main, "rag_pipeline", rag)
    return rag


@pytest.fixture
def client(stub_retrieval: StubRag) -> TestClient:  # noqa: ARG001
    return TestClient(main.app)


@pytest.fixture
def app() -> SimpleNamespace:
    """The application module, for the tests that reach into its store."""
    return SimpleNamespace(main=main, store=main.store)


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Capture what would have gone out, instead of calling Meta."""
    texts: list[tuple[str, str]] = []
    audio: list[tuple[str, str, bytes]] = []

    async def capture_text(user: str, answer: str, quick: object = None, **_kwargs: object):  # noqa: ARG001
        texts.append((user, answer))
        return {"mode": "captured"}

    async def capture_whatsapp_audio(user: str, payload: bytes, mime: str = "audio/ogg", **_kwargs: object):  # noqa: ARG001
        audio.append(("whatsapp", user, payload))
        return {"dispatched": True, "mode": "captured"}

    async def capture_messenger_audio(user: str, payload: bytes, mime: str = "audio/ogg", **_kwargs: object):  # noqa: ARG001
        audio.append(("messenger", user, payload))
        return {"dispatched": True, "mode": "captured"}

    monkeypatch.setattr(main, "dispatch_whatsapp_reply", capture_text)
    monkeypatch.setattr(main, "dispatch_messenger_reply", capture_text)
    monkeypatch.setattr(main, "dispatch_whatsapp_audio", capture_whatsapp_audio)
    monkeypatch.setattr(main, "dispatch_messenger_audio", capture_messenger_audio)
    return SimpleNamespace(texts=texts, audio=audio)