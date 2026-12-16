"""The advisor remembers the conversation and answers like someone following it (16 Dec).

Gemini answers when the files do not, as the association's advisor and organic only, with
the earlier turns of the same conversation in front of it. A question outside farming gets
a friendly redirect; a short follow-up in a farming conversation is answered.
"""
from __future__ import annotations

import asyncio


def _wire(monkeypatch, reply, calls):
    import python_backend.main as engine

    def fake_generate(prompt, history, image_parts, deterministic=False):
        calls.append({"prompt": prompt, "history": list(history)})
        return reply

    monkeypatch.setattr(engine.rag_pipeline, "retrieve", lambda *a, **k: [])
    monkeypatch.setattr(engine, "_generate_answer", fake_generate)
    monkeypatch.setenv("ENGINEER_PHONE", "01280960113")
    monkeypatch.delenv("HANDOFF_WHATSAPP_NUMBER", raising=False)
    return engine


def _ask(engine, session_id, question):
    return asyncio.run(
        engine.run_advisor_turn(
            session_id=session_id,
            user_message=question,
            channel="gradio",
            external_user_id="web-visitor",
        )
    )["answer"]


def _texts(history):
    return " ".join(
        str(getattr(part, "text", "") or "")
        for item in history
        for part in (getattr(item, "parts", None) or [])
    )


def test_the_second_question_reaches_the_model_with_the_first(monkeypatch):
    calls: list[dict] = []
    engine = _wire(monkeypatch, "الطماطم محتاجة ري منتظم وتربة جيدة الصرف وملش يحفظ الرطوبة.", calls)

    _ask(engine, "memory-tomato", "الطماطم بتتسقى إزاي؟")
    _ask(engine, "memory-tomato", "ولو الأرض مالحة؟")

    assert len(calls) == 2
    assert calls[0]["history"] == []
    remembered = _texts(calls[1]["history"])
    assert "الطماطم" in remembered, "the follow-up is asked with the tomato question in memory"


def test_a_short_follow_up_in_a_farming_conversation_is_answered(monkeypatch):
    calls: list[dict] = []
    engine = _wire(monkeypatch, "بعد الملش، راقب الرطوبة واسقي على الخفيف وبانتظام.", calls)

    _ask(engine, "memory-followup", "الطماطم بتتسقى إزاي؟")
    answer = _ask(engine, "memory-followup", "طب وبعدين؟")

    assert len(calls) == 2
    assert "مرشدك الزراعي" not in answer
    assert "راقب الرطوبة" in answer


def test_the_same_follow_up_with_no_conversation_gets_the_friendly_redirect(monkeypatch):
    calls: list[dict] = []
    engine = _wire(monkeypatch, "أي حاجة", calls)

    answer = _ask(engine, "memory-fresh", "طب وبعدين؟")

    assert calls == []
    assert "مرشدك الزراعي" in answer
    assert "wa.me/" not in answer


def test_a_figure_is_taken_out_and_the_rest_of_the_advice_stays(monkeypatch):
    calls: list[dict] = []
    engine = _wire(
        monkeypatch,
        "الفانيلا نبات متسلق محتاج ظل جزئي ورطوبة عالية وتربة خفيفة جيدة الصرف.\n"
        "سمّدها بـ 5 كجم كمبوست للنبات.",
        calls,
    )

    answer = _ask(engine, "memory-figure", "إزاي أزرع الفانيلا في الصعيد؟")

    assert "ظل جزئي" in answer
    assert "5 كجم" not in answer
    assert "مهندس الجمعية" in answer
    assert "معنديش معلومة" not in answer


def test_the_memory_drops_the_page_html_and_cuts_long_answers(monkeypatch):
    import python_backend.main as engine

    session = "memory-clean"
    engine.store.get_or_create_session(session, channel="gradio", external_user_id="web-visitor")
    engine.store.append_message(session_id=session, role="user", content="البصل بيتخزن إزاي؟")
    engine.store.append_message(
        session_id=session,
        role="assistant",
        content="خزّن البصل في مكان مهوّى. " * 80
        + '<a class="ebda-wa" href="https://wa.me/1">واتساب</a> [[NEEDS_ENGINEER]]',
    )

    memory = engine._conversation_memory(session)
    text = _texts(memory)
    assert "البصل" in text
    assert "<a " not in text and "[[NEEDS_ENGINEER]]" not in text
    assert all(len(_texts([item])) <= engine.MEMORY_MESSAGE_CHARS + 2 for item in memory)


def test_the_memory_can_be_switched_off(monkeypatch):
    import python_backend.main as engine

    monkeypatch.setattr(engine, "CONVERSATION_MEMORY_TURNS", 0)
    assert engine._conversation_memory("memory-clean") == []
