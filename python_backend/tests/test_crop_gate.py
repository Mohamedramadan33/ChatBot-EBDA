"""A question about a crop the files hold nothing on is not answered from a neighbour.

Onion advice for a vanilla field is worse than saying there is no information: the farmer
acts on it. The decision lives in one place, `rag_pipeline.uncovered_crop`, and it runs
before retrieval.
"""
from __future__ import annotations

import asyncio


ONION = [{"text": "البصل يحتاج ري منتظم، وصنف السبعينى يزرع في سوهاج.", "crop": "البصل"}]
TOMATO = [{"text": "الطماطم تحتاج ري منتظم في الصيف.", "crop": "الطماطم"}]


def _engine_with(monkeypatch, covered=None):
    import python_backend.main as engine

    return engine


def test_a_crop_the_pages_never_mention_is_named(monkeypatch):
    engine = _engine_with(monkeypatch)
    assert engine.rag_pipeline.uncovered_crop("إزاي أزرع الفانيلا في الصعيد؟", ONION) == "الفانيلا"


def test_a_crop_the_pages_do_hold_is_not_a_gap(monkeypatch):
    engine = _engine_with(monkeypatch)
    assert engine.rag_pipeline.uncovered_crop("الطماطم بيتسقى إزاي؟", TOMATO) == ""


def test_a_question_that_names_no_crop_is_left_to_the_retrieval(monkeypatch):
    engine = _engine_with(monkeypatch)
    assert engine.rag_pipeline.uncovered_crop("إزاي أظبط مكواة البخار؟", ONION) == ""


def test_the_vanilla_question_gets_the_no_answer_reply(monkeypatch):
    engine = _engine_with(monkeypatch)
    monkeypatch.setattr(engine.rag_pipeline, "retrieve", lambda *a, **k: ONION)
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
    assert "معنديش معلومة" in answer
    assert "الفانيلا" in answer
    # The farmer still gets a person to call, not only a button.
    assert "كلم المهندس المختص" in answer
    assert "السبعينى" not in answer and "سوھاج" not in answer


def test_a_covered_crop_still_gets_a_normal_answer(monkeypatch):
    engine = _engine_with(monkeypatch)
    chunk = {
        "text": "الطماطم تحتاج ري منتظم في الصيف.",
        "crop": "الطماطم",
        "source": "tomato_organic_guide.pdf",
        "doc_kind": "guide",
    }
    monkeypatch.setattr(engine.rag_pipeline, "retrieve", lambda *a, **k: [chunk])

    result = asyncio.run(
        engine.run_advisor_turn(
            session_id="gate-tomato",
            user_message="الطماطم بيتسقى إزاي؟",
            channel="gradio",
            external_user_id="web-visitor",
        )
    )
    assert "معنديش معلومة" not in result["answer"]
