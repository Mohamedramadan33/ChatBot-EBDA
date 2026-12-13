"""End-to-end API tests: the app boots, answers, and refuses what it should.

Runs with no GEMINI_API_KEY, which is the point: retrieval and citations work from the
files alone, and the answer is an extract of the source passage rather than a generated
one. With a key set, the same path returns a generated answer.
"""
from __future__ import annotations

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


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    from fastapi.testclient import TestClient

    workdir = tmp_path_factory.mktemp("api")
    os.environ.update(
        {
            "DATA_DIR": str(DATA),
            "CHUNK_DB_PATH": str(workdir / "chunks.db"),
            "SQLITE_DB_PATH": str(workdir / "app.db"),
            "CHROMA_PERSIST_DIR": str(workdir / "chroma"),
            "META_APP_SECRET": SECRET,
            "WHATSAPP_VERIFY_TOKEN": "wa-verify-token",
            "MESSENGER_VERIFY_TOKEN": "fb-verify-token",
            "GEMINI_API_KEY": "",
            "ADMIN_PROMOTE_TOKEN": "",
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


def test_health_reports_what_is_configured(api):
    client, _ = api
    payload = client.get("/api/health").json()
    assert payload["status"] == "ok"
    assert payload["retrieval"]["chunks"] > 500
    assert payload["retrieval"]["lexical_ready"] is True
    assert payload["generation_ready"] is False  # no key in tests
    assert "whatsapp_access_token" in payload["missing_webhook_secrets"]


def test_whatsapp_webhook_rejects_unsigned_traffic(api):
    client, _ = api
    response = client.post("/webhooks/whatsapp", json={"entry": []})
    assert response.status_code == 403


def test_whatsapp_webhook_rejects_a_bad_signature(api):
    client, _ = api
    response = client.post(
        "/webhooks/whatsapp",
        content=b'{"entry":[]}',
        headers={"x-hub-signature-256": "sha256=deadbeef"},
    )
    assert response.status_code == 403


def test_whatsapp_webhook_accepts_a_signed_payload(api):
    client, _ = api
    body = {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "contacts": [{"profile": {"name": "مزارع"}}],
                            "messages": [{"from": "201234567890", "id": "wamid.X", "type": "text",
                                          "text": {"body": "حبة البركة بيتسقى إزاي؟"}}],
                        }
                    }
                ]
            }
        ]
    }
    raw, headers = _signed(body)
    response = client.post("/webhooks/whatsapp", content=raw, headers=headers)
    assert response.status_code == 200
    payload = response.json()
    assert payload["events_handled"] == 1
    turn = payload["results"][0]["advisor_turn"]
    assert turn["has_evidence"] is True
    assert turn["citations"]
    assert turn["route"] == "rag"
    # No WhatsApp credentials in tests: the reply is built, not sent.
    assert payload["results"][0]["delivery"]["mode"] == "sandbox_preview"


def test_handshake_works_with_the_configured_token(api):
    client, _ = api
    response = client.get(
        "/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "wa-verify-token", "hub.challenge": "42"},
    )
    assert response.status_code == 200
    assert response.text == "42"


def test_chat_answers_from_the_files_with_citations(api):
    client, _ = api
    response = client.post(
        "/api/chat",
        json={"session_id": "t1", "message": "العدس بيتخزن ازاي بعد الحصاد؟", "channel": "widget"},
    )
    payload = response.json()
    assert payload["route"] == "rag"
    assert payload["has_evidence"] is True
    assert any("العدس" in citation for citation in payload["citations"])
    assert "المصادر" in payload["answer"]
    assert payload["retrieved"][0]["source"] == "association_plants_database.csv"


def test_chat_declines_what_the_files_do_not_cover(api):
    client, _ = api
    response = client.post(
        "/api/chat",
        json={"session_id": "t2", "message": "كام سعر كيلو الطماطم النهارده في سوق العبور؟"},
    )
    payload = response.json()
    assert payload["has_evidence"] is False
    # The disclaimer is gone: the farmer is not told what the bot cannot do, and the answer
    # closes by naming an association engineer instead. No number, because none is configured.
    assert "مفيش في ملفات الجمعية" not in payload["answer"]
    assert "أفضل حاجة إنك تكلم مهندس من الجمعية" in payload["answer"]


def test_chat_routes_registration_but_keeps_questions_in_rag(api):
    client, _ = api
    registration = client.post("/api/chat", json={"session_id": "t3", "message": "تسجيل"}).json()
    assert registration["route"] == "registration"
    assert "اسمك" in registration["answer"]

    question = client.post(
        "/api/chat", json={"session_id": "t4", "message": "إزاي أسجل في الجمعية؟"}
    ).json()
    assert question["route"] == "rag"


def test_registration_flow_survives_through_the_api(api):
    client, main = api
    session = {"session_id": "reg-1", "message": ""}
    for message in ("تسجيل", "محمد أحمد علي", "01012345678", "الجيزة", "5", "طماطم", "تأكيد"):
        session["message"] = message
        payload = client.post("/api/chat", json=session).json()
    assert "BIO-" in payload["answer"]
    confirmed = main.registrations.list_confirmed()
    assert confirmed and confirmed[0]["phone"] == "+201012345678"


def test_promotion_is_disabled_without_an_admin_token(api):
    client, _ = api
    response = client.post(
        "/api/feedback/promote",
        json={"feedback_id": "f1", "verified_fact_passage": "نص", "topic_label": "موضوع"},
    )
    assert response.status_code == 503


def test_knowledge_query_endpoint_reports_evidence(api):
    client, _ = api
    payload = client.post("/api/knowledge/query", json={"query": "القمح رية المحاياة"}).json()
    assert payload["has_evidence"] is True
    assert payload["results"]
