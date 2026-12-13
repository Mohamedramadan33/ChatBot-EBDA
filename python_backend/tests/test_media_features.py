"""Voice replies, documents and Instagram: the parts that need no network."""
from __future__ import annotations

import asyncio


def test_spoken_text_drops_sources_links_and_marks():
    from python_backend.speech import spoken_text

    answer = (
        "*ري المورينجا*\n\n• الري جيداً عند الزراعة\n• بانتظام أول شهرين\n"
        "https://youtu.be/x\n\n📄 المصادر من ملفات الجمعية:\n1. مورينجا · الري — association_plants_database.csv"
    )
    spoken = spoken_text(answer)
    assert "المصادر" not in spoken and "csv" not in spoken and "http" not in spoken
    assert "*" not in spoken and "•" not in spoken
    assert "الري جيداً عند الزراعة." in spoken


def test_voice_reply_modes(monkeypatch):
    from python_backend.speech import should_reply_with_voice, voice_for

    monkeypatch.delenv("VOICE_REPLIES", raising=False)
    assert should_reply_with_voice(True) and not should_reply_with_voice(False)
    monkeypatch.setenv("VOICE_REPLIES", "always")
    assert should_reply_with_voice(False)
    monkeypatch.setenv("VOICE_REPLIES", "off")
    assert not should_reply_with_voice(True)
    assert voice_for("ar").startswith("ar-EG")


def test_whatsapp_pdf_document_is_read_like_a_photo():
    from python_backend.channels import parse_whatsapp_inbound

    payload = {"entry": [{"changes": [{"value": {"messages": [
        {"from": "201000000000", "id": "m1", "type": "document",
         "document": {"id": "media-1", "mime_type": "application/pdf", "caption": "تحليل التربة"}},
        {"from": "201000000000", "id": "m2", "type": "document",
         "document": {"id": "media-2", "mime_type": "application/zip"}},
    ]}}]}]}
    events = parse_whatsapp_inbound(payload)
    assert len(events) == 1
    assert events[0]["kind"] == "image" and events[0]["mime_type"] == "application/pdf"
    assert events[0]["text"] == "تحليل التربة" and events[0]["media_id"] == "media-1"


def test_voice_dispatch_without_tokens_is_a_preview():
    from python_backend.channels import dispatch_messenger_audio, dispatch_whatsapp_audio

    assert asyncio.run(dispatch_whatsapp_audio("201000000000", b"mp3"))["mode"] == "sandbox_preview"
    assert asyncio.run(dispatch_messenger_audio("psid", b"mp3", access_token=""))["mode"] == "sandbox_preview"


def test_instagram_webhook_refuses_without_a_token():
    from fastapi.testclient import TestClient

    from python_backend.main import app

    client = TestClient(app)
    response = client.get(
        "/webhooks/instagram",
        params={"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "1"},
    )
    assert response.status_code in (403, 503)
    assert client.post("/webhooks/instagram", content=b"{}").status_code in (403, 503)
