"""Tests for the inbound-media layer: what a farmer sent, and what the webhook does with it.

The point of these tests is that a photo, a voice note and a shared location are all
recognised as their own kind before anything tries to answer, and that a retried delivery
does not produce a second reply.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import importlib
import json
import os
import sys
from pathlib import Path

import pytest

DATA = Path(os.environ.get("DATA_DIR") or Path(__file__).resolve().parents[2] / "data")
SECRET = "test-meta-app-secret"

pytestmark = pytest.mark.skipif(
    not (DATA / "association_plants_database.csv").exists(),
    reason="association data files are not present",
)

TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
    b"\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00"
    b"\x00\x00IEND\xaeB`\x82"
)


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    from fastapi.testclient import TestClient

    workdir = tmp_path_factory.mktemp("api_media")
    os.environ.update(
        {
            "DATA_DIR": str(DATA),
            "CHUNK_DB_PATH": str(workdir / "chunks.db"),
            "SQLITE_DB_PATH": str(workdir / "app.db"),
            "CHROMA_PERSIST_DIR": str(workdir / "chroma"),
            "META_APP_SECRET": SECRET,
            "WHATSAPP_VERIFY_TOKEN": "wa-verify-token",
            "MESSENGER_VERIFY_TOKEN": "fb-verify-token",
            "WHATSAPP_ACCESS_TOKEN": "",
            "WHATSAPP_PHONE_NUMBER_ID": "",
            "GEMINI_API_KEY": "",
        }
    )
    for name in [module for module in list(sys.modules) if module.startswith("python_backend")]:
        del sys.modules[name]
    main = importlib.import_module("python_backend.main")
    with TestClient(main.app) as client:
        yield client, main


def _signed(body: dict) -> tuple[bytes, dict]:
    raw = json.dumps(body).encode()
    signature = "sha256=" + hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {"x-hub-signature-256": signature, "content-type": "application/json"}


def _reset_idempotency() -> None:
    """Clear the cache the running app actually uses, so tests do not depend on order."""
    module = sys.modules.get("python_backend.idempotency")
    if module is not None:
        module.reset()


def _whatsapp_payload(message: dict) -> dict:
    return {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "contacts": [{"profile": {"name": "مزارع"}}],
                            "messages": [{"from": "201234567890", "id": "wamid.1", **message}],
                        }
                    }
                ]
            }
        ]
    }


def test_text_event_keeps_its_shape():
    from python_backend.channels import parse_whatsapp_inbound

    events = parse_whatsapp_inbound(_whatsapp_payload({"type": "text", "text": {"body": "الري إزاي؟"}}))
    assert len(events) == 1
    assert events[0]["kind"] == "text"
    assert events[0]["text"] == "الري إزاي؟"
    assert events[0]["session_id"] == "whatsapp:201234567890"


def test_image_event_carries_the_media_id_and_caption():
    from python_backend.channels import parse_whatsapp_inbound

    events = parse_whatsapp_inbound(
        _whatsapp_payload(
            {"type": "image", "image": {"id": "media-123", "mime_type": "image/jpeg", "caption": "الورقة بتبقع"}}
        )
    )
    assert events[0]["kind"] == "image"
    assert events[0]["media_id"] == "media-123"
    assert events[0]["text"] == "الورقة بتبقع"


def test_voice_note_is_recognised_as_audio():
    from python_backend.channels import parse_whatsapp_inbound

    events = parse_whatsapp_inbound(_whatsapp_payload({"type": "audio", "audio": {"id": "media-9", "mime_type": "audio/ogg"}}))
    assert events[0]["kind"] == "audio"
    assert events[0]["media_id"] == "media-9"


def test_shared_location_becomes_a_location_event():
    from python_backend.channels import parse_whatsapp_inbound

    events = parse_whatsapp_inbound(
        _whatsapp_payload({"type": "location", "location": {"latitude": 30.6, "longitude": 30.1, "name": "النوبارية"}})
    )
    assert events[0]["kind"] == "location"
    assert events[0]["latitude"] == pytest.approx(30.6)
    assert events[0]["location_label"] == "النوبارية"


def test_status_callbacks_and_unknown_types_produce_no_event():
    from python_backend.channels import parse_whatsapp_inbound

    statuses_only = {"entry": [{"changes": [{"value": {"statuses": [{"id": "x", "status": "read"}]}}]}]}
    assert parse_whatsapp_inbound(statuses_only) == []
    assert parse_whatsapp_inbound(_whatsapp_payload({"type": "sticker", "sticker": {"id": "s"}})) == []


def test_messenger_image_attachment_becomes_a_url_event():
    from python_backend.channels import parse_messenger_inbound

    payload = {
        "entry": [
            {
                "messaging": [
                    {
                        "sender": {"id": "psid-1"},
                        "message": {
                            "mid": "m_1",
                            "attachments": [{"type": "image", "payload": {"url": "https://example.invalid/leaf.jpg"}}],
                        },
                    }
                ]
            }
        ]
    }
    events = parse_messenger_inbound(payload)
    assert events[0]["kind"] == "image"
    assert events[0]["media_url"] == "https://example.invalid/leaf.jpg"


def test_idempotency_blocks_a_retry_and_resets():
    from python_backend.idempotency import is_duplicate, reset

    reset()
    assert is_duplicate("wa:abc") is False
    assert is_duplicate("wa:abc") is True
    assert is_duplicate("wa:def") is False
    reset()
    assert is_duplicate("wa:abc") is False


def test_webhook_answers_a_photo_with_the_organic_fallback(api):
    client, _ = api
    _reset_idempotency()
    body = _whatsapp_payload(
        {
            "id": "wamid.photo",
            "type": "image",
            "image": {"base64": base64.b64encode(TINY_PNG).decode(), "mime_type": "image/png"},
        }
    )
    raw, headers = _signed(body)
    response = client.post("/webhooks/whatsapp", content=raw, headers=headers)
    assert response.status_code == 200
    payload = response.json()
    assert payload["events_handled"] == 1
    turn = payload["results"][0]["advisor_turn"]
    assert "زيت نيم" in turn["answer"] or "زيت النيم" in turn["answer"]


def test_webhook_answers_a_shared_location_from_the_weather_tool(api, monkeypatch):
    client, main = api

    async def fake_advisory(latitude, longitude, label="موقع مزرعتك", channel="widget"):
        return f"نشرة الطقس الحي — {label} ({latitude:.3f}, {longitude:.3f})"

    monkeypatch.setattr(main, "spray_and_irrigation_advisory", fake_advisory)
    _reset_idempotency()
    body = _whatsapp_payload(
        {"id": "wamid.loc", "type": "location", "location": {"latitude": 30.6, "longitude": 30.1, "name": "النوبارية"}}
    )
    raw, headers = _signed(body)
    response = client.post("/webhooks/whatsapp", content=raw, headers=headers)
    assert response.status_code == 200
    turn = response.json()["results"][0]["advisor_turn"]
    assert turn["route"] == "weather"
    assert "النوبارية" in turn["answer"]


def test_webhook_ignores_a_retried_message(api):
    client, _ = api
    _reset_idempotency()
    body = _whatsapp_payload({"id": "wamid.retry", "type": "text", "text": {"body": "الطماطم بتتسقى إزاي؟"}})
    raw, headers = _signed(body)
    first = client.post("/webhooks/whatsapp", content=raw, headers=headers).json()
    second = client.post("/webhooks/whatsapp", content=raw, headers=headers).json()
    assert first["events_handled"] == 1
    assert second["events_handled"] == 0


def test_voice_note_without_a_model_asks_for_text(api):
    client, _ = api
    _reset_idempotency()
    body = _whatsapp_payload({"id": "wamid.audio", "type": "audio", "audio": {"base64": base64.b64encode(b"OggS").decode(), "mime_type": "audio/ogg"}})
    raw, headers = _signed(body)
    response = client.post("/webhooks/whatsapp", content=raw, headers=headers)
    assert response.status_code == 200
    turn = response.json()["results"][0]["advisor_turn"]
    assert turn["route"] == "audio"
    assert "صوتية" in turn["answer"]


def test_weather_advisory_formats_a_real_forecast(monkeypatch):
    from python_backend import weather_advisory

    async def fake_forecast(latitude, longitude):
        return {
            "current": {
                "temperature_2m": 28,
                "relative_humidity_2m": 75,
                "wind_speed_10m": 8,
                "precipitation": 0,
                "soil_temperature_6cm": 24,
                "soil_moisture_3_to_9cm": 0.2,
            },
            "daily": {
                "et0_fao_evapotranspiration": [5.0, 5.0, 5.0, 5.0, 5.0],
                "precipitation_sum": [0, 0, 0, 0, 0],
            },
        }

    monkeypatch.setattr(weather_advisory, "fetch_forecast", fake_forecast)
    text = asyncio.run(weather_advisory.spray_and_irrigation_advisory(30.6, 30.1, "النوبارية", "widget"))
    assert "مناسب للرش الحيوي" in text
    assert "م³ مياه للفدان" in text
    assert "تنبيه رطوبة" in text


def test_weather_advisory_falls_back_when_the_service_is_down(monkeypatch):
    from python_backend import weather_advisory

    async def no_forecast(latitude, longitude):
        return None

    monkeypatch.setattr(weather_advisory, "fetch_forecast", no_forecast)
    text = asyncio.run(weather_advisory.spray_and_irrigation_advisory(30.6, 30.1, "مزرعتي", "whatsapp"))
    assert "تعذر سحب رصد الطقس" in text
    assert "قاعدة الرش الحيوي العامة" in text


def test_vision_instruction_and_fallback_are_present():
    from python_backend.vision import vision_fallback_answer, vision_prompt_suffix

    assert "تشخيص" in vision_prompt_suffix()
    assert "عضوي" in vision_prompt_suffix()
    assert "زيت نيم" in vision_fallback_answer()
