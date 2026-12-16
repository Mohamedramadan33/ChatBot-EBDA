"""The page and the API are two doors into one turn: the same question gets the same answer.

What started this (15 Dec): «إزاي أزرع الفانيلا في الصعيد؟» came back from general knowledge
through the API and as «مفيش معلومة» on the page. The general-knowledge prompt carried the
channel name and the turn's earlier exchange, so the two doors sent the model two different
requests and the no-figure guard then decided differently. The route is one order now, the
general prompt holds the question and the language only, and it is called without earlier
turns and without sampling.

These tests drive both doors with the same question and compare what the model was asked and
what the farmer got back.
"""
from __future__ import annotations

import asyncio

import pytest

QUESTION = "إزاي أزرع الفانيلا في الصعيد؟"
GENERAL = "الفانيلا نبات متسلق يحب الظل الجزئي والرطوبة العالية والتربة الخفيفة جيدة الصرف."
WITH_A_FIGURE = "الفانيلا تحتاج 2 كجم تقاوي للفدان، وتتحمل الحرارة العالية."


@pytest.fixture(scope="module")
def doors():
    """The two doors, sharing one engine: the Gradio page and the widget API."""
    import python_backend.main as engine
    import app as web
    from fastapi.testclient import TestClient

    # No lifespan: the index does not need building, retrieval is stubbed in each test.
    client = TestClient(engine.app)
    return engine, web, client


def _stub_model(monkeypatch, engine, reply, calls):
    def fake_generate(prompt, history, image_parts, deterministic=False):
        calls.append({"prompt": prompt, "history": list(history), "deterministic": deterministic})
        return reply

    # Nothing retrieved: the files do not cover the question, whatever the corpus holds.
    monkeypatch.setattr(engine.rag_pipeline, "retrieve", lambda *a, **k: [])
    monkeypatch.setattr(engine, "_generate_answer", fake_generate)
    monkeypatch.setenv("ENGINEER_PHONE", "01280960113")
    monkeypatch.delenv("HANDOFF_WHATSAPP_NUMBER", raising=False)
    # The demo label is a deployment flag, not part of the answer: the live Space runs with
    # it off, and it is the one thing the page adds that the API does not.
    monkeypatch.setenv("DEMO_LABEL_ENABLED", "0")


def _ask_the_page(web, session_id):
    async def drive():
        generator = web.respond(QUESTION, [], session_id)
        last = None
        async for step in generator:
            last = step
        await generator.aclose()
        return last

    history, _ = asyncio.run(drive())
    answer = history[-1]["content"]
    # The page decorates the answer with its two buttons and the suggestions block; the
    # answer itself is what comes before them.
    return answer.split('<div class="ebda-actions"')[0].strip()


def _ask_the_api(client, session_id):
    response = client.post(
        "/api/chat",
        json={"session_id": session_id, "message": QUESTION, "channel": "widget"},
    )
    assert response.status_code == 200, response.text
    return response.json()["answer"].strip()


def test_the_same_question_reaches_the_model_as_the_same_request(monkeypatch, doors):
    engine, web, client = doors
    calls: list[dict] = []
    _stub_model(monkeypatch, engine, GENERAL, calls)

    _ask_the_page(web, "parity-page")
    _ask_the_api(client, "parity-api")

    assert len(calls) == 2, "both doors ask the model once for a question the files do not cover"
    assert calls[0]["prompt"] == calls[1]["prompt"], "the channel must not be part of the prompt"
    assert calls[0]["history"] == calls[1]["history"] == [], "no earlier turn travels with it"
    assert calls[0]["deterministic"] and calls[1]["deterministic"], "the same question, the same answer"
    assert QUESTION in calls[0]["prompt"]


def test_the_same_question_gets_the_same_answer_from_both_doors(monkeypatch, doors):
    engine, web, client = doors
    _stub_model(monkeypatch, engine, GENERAL, [])

    page = _ask_the_page(web, "parity-page-answer")
    api = _ask_the_api(client, "parity-api-answer")

    assert page == api
    # 16 Dec: no «من معرفة عامة» line any more, on either door.
    assert "من معرفة عامة" not in page and "من معرفة عامة" not in api
    assert "معنديش معلومة" not in page and "معنديش معلومة" not in api
    assert GENERAL in page


def test_a_general_answer_with_a_figure_goes_to_the_engineer_from_both_doors(monkeypatch, doors):
    engine, web, client = doors
    _stub_model(monkeypatch, engine, WITH_A_FIGURE, [])

    page = _ask_the_page(web, "parity-page-figure")
    api = _ask_the_api(client, "parity-api-figure")

    assert page == api
    assert "معنديش معلومة" in page
    assert "كلم المهندس المختص" in page
    assert "كجم" not in page and "تقاوي للفدان" not in page, "the figure never reaches the farmer"
    assert WITH_A_FIGURE not in page
