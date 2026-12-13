"""No choice buttons: what the free-text-only UI does with the same messages.

The guided flow stays in the backend for the messaging channels, where quick replies are
native. The demo UI turns options off, so a message that would have opened a menu has to
reach retrieval and answer (or refuse honestly) instead of printing a list of choices.
"""
from __future__ import annotations

import asyncio
import importlib
import os
import sys
from pathlib import Path

import pytest

DATA = Path(os.environ.get("DATA_DIR") or Path(__file__).resolve().parents[2] / "data")

pytestmark = pytest.mark.skipif(
    not (DATA / "association_plants_database.csv").exists(),
    reason="association data files are not present",
)


@pytest.fixture(scope="module")
def main_module(tmp_path_factory):
    workdir = tmp_path_factory.mktemp("no_options")
    os.environ.update(
        {
            "DATA_DIR": str(DATA),
            "CHUNK_DB_PATH": str(workdir / "chunks.db"),
            "SQLITE_DB_PATH": str(workdir / "app.db"),
            "CHROMA_PERSIST_DIR": str(workdir / "chroma"),
            "META_APP_SECRET": "test-meta-app-secret",
            "GEMINI_API_KEY": "",
        }
    )
    for name in [module for module in list(sys.modules) if module.startswith("python_backend")]:
        del sys.modules[name]
    main = importlib.import_module("python_backend.main")
    main.rag_pipeline.ingest_directory()
    return main


def _turn(main, session_id, message, **kwargs):
    return asyncio.run(
        main.run_advisor_turn(
            session_id=session_id,
            user_message=message,
            channel="whatsapp",
            external_user_id="test-user",
            **kwargs,
        )
    )


def test_menu_message_reaches_retrieval_when_options_are_off(main_module):
    turn = _turn(main_module, "noopt:crop", "الطماطم", present_options=False)
    assert turn["route"] != "flow", "a bare crop name must not open a menu in the demo UI"
    assert turn["quick_replies"] == [], "no choice buttons may be offered"
    assert turn["answer"].strip(), "the farmer still gets a sentence, not silence"


def test_menu_stays_available_for_messaging_channels(main_module):
    turn = _turn(main_module, "opt:crop", "الطماطم", present_options=True)
    assert turn["route"] == "flow"
    assert turn["quick_replies"], "the guided flow is kept for WhatsApp/Messenger"


def test_free_text_question_answers_with_citations(main_module):
    turn = _turn(main_module, "noopt:q", "حبة البركة بيتسقى إزاي؟", present_options=False)
    assert turn["route"] == "rag"
    assert turn["has_evidence"] is True
    assert turn["citations"], "an answer from the files carries its sources"
    assert turn["quick_replies"] == []


def test_uncovered_question_is_refused_not_invented(main_module):
    turn = _turn(main_module, "noopt:price", "سعر الطماطم النهاردة كام؟", present_options=False)
    assert turn["has_evidence"] is False
    # No disclaimer, no invented facts: the answer stands on its own and closes with the
    # engineer line, with no phone number because ENGINEER_PHONE is unset here.
    assert "مفيش في ملفات الجمعية" not in turn["answer"]
    assert "أفضل حاجة إنك تكلم مهندس من الجمعية" in turn["answer"]


def test_voice_note_without_a_key_is_explicit(main_module):
    from python_backend.media import transcribe_audio

    assert asyncio.run(transcribe_audio(b"fake-audio", "audio/ogg")) == ""
    # The notice became one message per language when the doors went trilingual; the
    # Arabic text still says the same thing.
    assert "تعذر تفريغها" in main_module.VOICE_NOTE_UNREADABLE["ar"]
    assert set(main_module.VOICE_NOTE_UNREADABLE) == {"ar", "en", "de"}
