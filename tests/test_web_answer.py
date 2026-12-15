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


def test_the_feedback_sheet_is_off_without_its_variables(monkeypatch):
    record = {"time": "2026-12-15T08:00:00+00:00", "language": "ar", "question": "سؤال"}

    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("FEEDBACK_SHEET_ID", raising=False)
    assert web._push_feedback_sheet(record) is False

    # Half configured is still off: with no sheet id there is nowhere to write the row.
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", '{"type": "service_account"}')
    assert web._push_feedback_sheet(record) is False
