"""The web page: the question and a working line reach the page before the answer does,
and the ratings sheet is off unless the deployment configures it."""
from __future__ import annotations

import asyncio

import app as web

QUESTION = "الطماطم بيتسقى إزاي؟"


def test_the_question_and_a_working_line_are_shown_before_the_answer(monkeypatch):
    async def never_answers(**_kwargs):
        raise asyncio.TimeoutError

    monkeypatch.setattr(web, "run_advisor_turn", never_answers)

    async def drive():
        generator = web.respond(QUESTION, [], "session-web-1")
        first = await generator.__anext__()
        second = await generator.__anext__()
        await generator.aclose()
        return first, second

    first, second = asyncio.run(drive())

    # The first thing the page gets: the farmer's own question, then the working line.
    assert first[0][-2]["content"] == QUESTION
    assert first[0][-1]["content"] == web.WORKING_LINE["ar"]
    assert first[1] == ""

    # The turn never came back: the working line is replaced by the busy line, so the page
    # does not keep showing "searching" for a turn that is over.
    assert second[0][-2]["content"] == QUESTION
    assert second[0][-1]["content"] == web.busy_reply("ar")
    assert len(second[0]) == 2


def test_a_rating_is_announced_only_after_a_durable_write(monkeypatch):
    record = {"time": "2026-12-15T08:00:00+00:00", "language": "ar", "question": "سؤال"}

    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("FEEDBACK_SHEET_ID", raising=False)
    monkeypatch.delenv("HF_WRITE_TOKEN", raising=False)
    # Nothing configured: there is nowhere durable to put the rating, so it says so.
    assert web.durable.save("feedback", record) is False
    assert web.flag_answer("سؤال", "رد", "ar") == web.TEXT["ar"]["bad_failed"]

    monkeypatch.setattr(web.durable, "save", lambda kind, rec: True)
    assert web.flag_answer("سؤال", "رد", "ar") == web.TEXT["ar"]["bad_done"]


def test_a_no_answer_turn_ends_with_the_whatsapp_button(monkeypatch):
    """Nothing in the files, so the last thing on the page is the way to a person."""
    import python_backend.main as engine

    monkeypatch.setenv("HANDOFF_WHATSAPP_NUMBER", "201280960113")
    monkeypatch.setenv("ENGINEER_PHONE", "01280960113")
    monkeypatch.setattr(engine.rag_pipeline, "retrieve", lambda *a, **k: [])
    # 16 Dec: a question outside farming now gets the friendly redirect, so the no-answer
    # case is a farming question the model cannot answer either.
    monkeypatch.setattr(engine, "_generate_answer", lambda *a, **k: "")

    result = asyncio.run(
        engine.run_advisor_turn(
            session_id="session-no-answer",
            user_message="إزاي أزرع الفانيلا في الصعيد؟",
            channel="gradio",
            external_user_id="web-visitor",
        )
    )
    answer = result["answer"]
    assert "wa.me/201280960113" in answer
    assert answer.rstrip().endswith("</a>")
    assert answer.count("كلم المهندس المختص") == 1
