"""Three ways a farmer's question was being lost before it reached the files.

1. «إزاي أنضم للجمعية؟» was answered as a question with a hint under it instead of opening
   the registration flow.
2. A follow-up («وكام مرة أسقي؟») names no crop, and the retrieval without one searched the
   whole corpus: it landed on a basil drying page for a tomato question.
3. «قوطه» and «بندورة» are tomatoes and «بصل ابى» is white onion, and a question written
   that way has to reach that crop's pages.

All three were ordered by the user on 15 Dec, and these tests hold them.
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest


def _engine(monkeypatch, answer="إجابة من الموديل."):
    import python_backend.main as engine

    monkeypatch.setattr(engine, "_generate_answer", lambda *a, **k: answer)
    monkeypatch.setenv("ENGINEER_PHONE", "01280960113")
    monkeypatch.delenv("HANDOFF_WHATSAPP_NUMBER", raising=False)
    monkeypatch.setenv("DEMO_LABEL_ENABLED", "0")
    return engine


def _turn(engine, session_id, message):
    return asyncio.run(
        engine.run_advisor_turn(
            session_id=session_id,
            user_message=message,
            channel="web",
            external_user_id="web-visitor",
        )
    )


@pytest.mark.parametrize(
    "message",
    [
        "إزاي أنضم للجمعية؟",
        "عايز أسجل",
        "التسجيل",
        "How do I join the association?",
        "Wie werde ich Mitglied im Verband?",
    ],
)
def test_a_joining_request_opens_the_registration_flow(monkeypatch, message):
    engine = _engine(monkeypatch)
    turn = _turn(engine, f"join-{abs(hash(message)) % 10000}", message)

    assert turn["route"] == "registration"
    assert "اسمك" in turn["answer"] or "name" in turn["answer"].lower() or "Namen" in turn["answer"]


def test_a_question_about_the_paperwork_is_still_a_question(monkeypatch):
    engine = _engine(monkeypatch)
    turn = _turn(engine, "join-paperwork", "التسجيل في الجمعية محتاج إيه من أوراق؟")

    assert turn["route"] != "registration"


def test_a_follow_up_is_searched_under_the_crop_from_the_turn_before(monkeypatch):
    engine = _engine(monkeypatch)
    queries: list[str] = []

    def fake_retrieve(query, **kwargs):
        queries.append(query)
        return []

    monkeypatch.setattr(engine.rag_pipeline, "retrieve", fake_retrieve)

    _turn(engine, "carry-1", "الطماطم بتتسمد امتى؟")
    _turn(engine, "carry-1", "وكام مرة أسقي؟")

    assert queries[-1].startswith("الطماطم"), "the crop of the previous turn travels with it"


def test_a_crop_named_in_the_new_question_wins_over_the_previous_one(monkeypatch):
    engine = _engine(monkeypatch)
    queries: list[str] = []

    def fake_retrieve(query, **kwargs):
        queries.append(query)
        return []

    monkeypatch.setattr(engine.rag_pipeline, "retrieve", fake_retrieve)

    _turn(engine, "carry-2", "الطماطم بتتسمد امتى؟")
    _turn(engine, "carry-2", "البصل بيتسقى كام مرة؟")

    assert "البصل" in queries[-1]
    assert "الطماطم" not in queries[-1]


@pytest.mark.parametrize(
    "written, crop",
    [
        ("قوطه", "الطماطم"),
        ("بندورة", "الطماطم"),
        ("طماطه", "الطماطم"),
        ("بطاطا حلوه", "البطاطا"),
    ],
)
def test_a_local_crop_name_is_that_crop(written, crop):
    """These spellings live in the catalogue, so they need no corpus."""
    from python_backend.rag_pipeline import AgronomyRAGPipeline

    pipeline = AgronomyRAGPipeline()

    assert crop in pipeline.detect_crops(written)


DATA = Path(os.environ.get("DATA_DIR") or "/tmp/docs7")
needs_corpus = pytest.mark.skipif(
    not DATA.exists() or not any(DATA.iterdir()),
    reason="the association's corpus is not present",
)


@needs_corpus
def test_onion_under_its_local_name_and_a_bare_name_gets_the_subjects(monkeypatch):
    """«بصل ابى» is white onion. The onion is a crop of the files, so its name comes from
    the corpus: with it loaded, the bare name gets the subject list, not a refusal."""
    engine = _engine(monkeypatch)
    engine.rag_pipeline.ingest_directory(str(DATA))
    monkeypatch.setattr(engine.rag_pipeline, "retrieve", lambda *a, **k: [])

    assert "البصل" in engine.rag_pipeline.detect_crops("بصل ابى")
    turn = _turn(engine, "bare-name", "بصل ابى")
    assert turn["route"] == "clarify"
    assert "مفيش عندي تعريف" in turn["answer"]
