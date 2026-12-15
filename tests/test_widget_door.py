"""The widget and the messaging channels need a plain HTTP door on the same host as the page.

The Space runs app.py, which is a Gradio app, so the FastAPI app that serves /api/chat,
/widget.js and /embed was never reachable there: Gradio owns /api for its own client-side
routing, and a POST to /api/chat came back 405 with `allow: GET`. The FastAPI app is mounted
under /widget now, and these tests hold the two things that matter: the new door answers,
and it answers under the prefix it is mounted at. (15 Dec)
"""
from __future__ import annotations

import pytest

QUESTION = "الطماطم بتتسقى إزاي؟"


@pytest.fixture(scope="module")
def page_and_widget_door():
    import python_backend.main as engine
    import app as web
    from fastapi.testclient import TestClient

    # The Space mounts the door right after launch() builds the app; this is the same call.
    assert web.mount_widget_door(), "the widget door has to mount on the page's own app"
    # No lifespan: retrieval and generation are stubbed in each test.
    return engine, web, TestClient(web.demo.app)


def _stub(monkeypatch, engine):
    monkeypatch.setattr(engine.rag_pipeline, "retrieve", lambda *a, **k: [])
    monkeypatch.setattr(engine, "_generate_answer", lambda *a, **k: "الطماطم تحتاج ري منتظم.")
    monkeypatch.setenv("ENGINEER_PHONE", "01280960113")
    monkeypatch.delenv("HANDOFF_WHATSAPP_NUMBER", raising=False)
    monkeypatch.setenv("DEMO_LABEL_ENABLED", "0")


def test_the_widget_door_reports_its_health_under_the_prefix(monkeypatch, page_and_widget_door):
    engine, _, client = page_and_widget_door
    _stub(monkeypatch, engine)

    response = client.get("/widget/api/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_the_widget_door_answers_a_question(monkeypatch, page_and_widget_door):
    engine, _, client = page_and_widget_door
    _stub(monkeypatch, engine)

    response = client.post(
        "/widget/api/chat",
        json={"session_id": "widget-door", "message": QUESTION, "channel": "widget"},
    )

    assert response.status_code == 200
    assert response.json()["answer"].strip()
    assert response.json()["session_id"] == "widget-door"


def test_the_pages_own_routes_are_untouched(monkeypatch, page_and_widget_door):
    """The mount goes in front of Gradio's router, so this is the guard that it did not
    take anything away from the page: its config still answers."""
    engine, _, client = page_and_widget_door
    _stub(monkeypatch, engine)

    assert client.get("/config").status_code == 200


def test_the_embed_page_points_the_snippet_at_the_prefix(monkeypatch, page_and_widget_door):
    engine, _, client = page_and_widget_door
    _stub(monkeypatch, engine)

    html = client.get("/widget/embed").text

    assert "/widget/widget.js" in html, "the page has to load the script it is actually served from"
    assert 'data-api="http://testserver/widget"' in html


def test_the_snippet_carries_the_scheme_the_visitor_used(monkeypatch, page_and_widget_door):
    """A proxy terminates TLS and the app sees http; the snippet must not send the page to
    an http script that an https site refuses to load."""
    engine, _, client = page_and_widget_door
    _stub(monkeypatch, engine)

    html = client.get(
        "/widget/embed",
        headers={"x-forwarded-proto": "https", "x-forwarded-host": "ebda.example.hf.space"},
    ).text

    assert 'data-api="https://ebda.example.hf.space/widget"' in html
    assert "http://ebda.example.hf.space" not in html
