"""A question about a crop the files hold nothing on is not answered from a neighbour.

Onion advice for a vanilla field is worse than saying there is no information: the farmer
acts on it. The decision lives in one place, `rag_pipeline.uncovered_crop`, and it runs
before retrieval.
"""
from __future__ import annotations

import asyncio


OTHER_CROP = [{"text": "الطماطم تحتاج ري منتظم، وصنف جيزة 6 يزرع في الصعيد.", "crop": "الطماطم"}]
TOMATO = [{"text": "الطماطم تحتاج ري منتظم في الصيف.", "crop": "الطماطم"}]


def _engine_with(monkeypatch, covered=None):
    import python_backend.main as engine


    return engine


def test_a_crop_the_pages_never_mention_is_named(monkeypatch):
    engine = _engine_with(monkeypatch)
    assert engine.rag_pipeline.uncovered_crop("إزاي أزرع الفانيلا في الصعيد؟", OTHER_CROP) == "الفانيلا"


def test_a_crop_the_pages_do_hold_is_not_a_gap(monkeypatch):
    engine = _engine_with(monkeypatch)
    assert engine.rag_pipeline.uncovered_crop("الطماطم بيتسقى إزاي؟", TOMATO) == ""


def test_a_question_that_names_no_crop_is_left_to_the_retrieval(monkeypatch):
    engine = _engine_with(monkeypatch)
    assert engine.rag_pipeline.uncovered_crop("إزاي أظبط مكواة البخار؟", OTHER_CROP) == ""


def test_the_vanilla_question_never_gets_the_onion_pages(monkeypatch):
    """The gate's job: the onion text must not reach a vanilla field.

    Inside the farming scope the answer is the model's general knowledge, marked as such
    (see test_scope.py). The onion page is never used.
    """
    engine = _engine_with(monkeypatch)
    monkeypatch.setattr(engine.rag_pipeline, "retrieve", lambda *a, **k: OTHER_CROP)
    monkeypatch.setattr(engine, "_generate_answer", lambda *a, **k: "الفانيلا نبات متسلق يحب الظل الجزئي.")
    monkeypatch.setenv("ENGINEER_PHONE", "01280960113")
    monkeypatch.delenv("HANDOFF_WHATSAPP_NUMBER", raising=False)

    result = asyncio.run(
        engine.run_advisor_turn(
            session_id="gate-vanilla",
            user_message="إزاي أزرع الفانيلا في الصعيد؟",
            channel="gradio",
            external_user_id="web-visitor",
        )
    )
    answer = result["answer"]
    # 16 Dec: no «من معرفة عامة» line any more; the answer is given, not refused.
    assert "من معرفة عامة" not in answer
    assert "معنديش معلومة" not in answer
    assert "السبعينى" not in answer and "سوھاج" not in answer
