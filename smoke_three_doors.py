"""Smoke test for the three doors, without Meta, without Gemini and without the data files.

Run from a checkout root:  python3 smoke_three_doors.py
It boots the real app with WEBHOOK_FAST_ACK=1 and an empty DATA_DIR, then checks the
plumbing that matters: the widget is served, the handshake works, a signed WhatsApp
payload is accepted in milliseconds and processed in the background, a retry is deduped,
and the website door answers in the asker's language with the demo label attached.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
from pathlib import Path

workdir = Path(tempfile.mkdtemp(prefix="ebda-smoke-"))
os.environ.update(
    {
        "DATA_DIR": str(workdir / "data"),
        "CHUNK_DB_PATH": str(workdir / "chunks.db"),
        "SQLITE_DB_PATH": str(workdir / "app.db"),
        "CHROMA_PERSIST_DIR": str(workdir / "chroma"),
        "META_APP_SECRET": "smoke-secret",
        "WHATSAPP_VERIFY_TOKEN": "smoke-verify",
        "MESSENGER_VERIFY_TOKEN": "smoke-verify",
        "GEMINI_API_KEY": "",
        "WEBHOOK_FAST_ACK": "1",
        "RATE_LIMIT_MAX": "5",
        "RATE_LIMIT_WINDOW_SECONDS": "600",
    }
)

from fastapi.testclient import TestClient  # noqa: E402

from python_backend import main  # noqa: E402

SECRET = "smoke-secret"
checks: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    checks.append((name, bool(ok), detail))


def signed(body: dict) -> tuple[bytes, dict]:
    raw = json.dumps(body).encode()
    sig = "sha256=" + hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {"x-hub-signature-256": sig, "content-type": "application/json"}


WA_PAYLOAD = {
    "entry": [
        {
            "changes": [
                {
                    "value": {
                        "contacts": [{"profile": {"name": "مزارع"}}],
                        "messages": [
                            {"from": "201234567890", "id": "wamid.SMOKE1", "type": "text",
                             "text": {"body": "أفضل سماد عضوي للبصل؟"}}
                        ],
                    }
                }
            ]
        }
    ]
}

SENT: list[tuple[str, str]] = []


async def _capture(user: str, answer: str, quick: object = None):
    SENT.append((user, answer))
    return {"mode": "captured"}


main.dispatch_whatsapp_reply = _capture
main.dispatch_messenger_reply = _capture

MESSENGER_PAYLOAD = {
    "object": "page",
    "entry": [
        {
            "messaging": [
                {
                    "sender": {"id": "PSID-1"},
                    "recipient": {"id": "PAGE-1"},
                    "message": {"mid": "mid.SMOKE1", "text": "Best organic fertilizer for onions?"},
                }
            ]
        }
    ]
}

with TestClient(main.app) as client:
    routes = {getattr(route, "path", "") for route in main.app.routes}
    check("three doors registered",
          {"/webhooks/whatsapp", "/webhooks/messenger", "/api/chat", "/widget.js", "/embed"} <= routes,
          sorted(routes))

    response = client.get("/widget.js")
    check("/widget.js serves the widget", response.status_code == 200 and "ebda-widget" in response.text,
          f"{response.status_code} {len(response.text)} bytes")

    response = client.get("/embed", params={"lang": "de"})
    check("/embed renders the snippet", response.status_code == 200 and "data-ebda-widget" in response.text
          and "data-lang=\"de\"" in response.text, str(response.status_code))

    response = client.get("/webhooks/whatsapp",
                          params={"hub.mode": "subscribe", "hub.verify_token": "smoke-verify", "hub.challenge": "42"})
    check("whatsapp handshake echoes the challenge", response.status_code == 200 and response.text == "42",
          response.text[:20])

    response = client.get("/webhooks/messenger",
                          params={"hub.mode": "subscribe", "hub.verify_token": "smoke-verify", "hub.challenge": "77"})
    check("messenger handshake uses the same verify token", response.status_code == 200 and response.text == "77",
          response.text[:20])

    response = client.get("/webhooks/whatsapp",
                          params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "42"})
    check("wrong verify token is refused", response.status_code == 403, str(response.status_code))

    response = client.post("/webhooks/whatsapp", json={"entry": []})
    check("unsigned payload is refused", response.status_code == 403, str(response.status_code))

    raw, headers = signed(WA_PAYLOAD)
    started = time.perf_counter()
    response = client.post("/webhooks/whatsapp", content=raw, headers=headers)
    elapsed_ms = (time.perf_counter() - started) * 1000
    body = response.json()
    check("signed whatsapp payload is accepted", response.status_code == 200 and body.get("status") == "accepted",
          json.dumps(body)[:80])
    check("ack is immediate (background work)", elapsed_ms < 2000, f"{elapsed_ms:.0f} ms")

    response = client.post("/webhooks/whatsapp", content=raw, headers=headers)
    check("a Meta retry is deduped", response.json().get("events_queued") == 0, json.dumps(response.json())[:60])

    check("whatsapp reply carries the demo label",
          any("نسخة عرض" in answer for _, answer in SENT), str(SENT)[:90])

    raw, headers = signed(MESSENGER_PAYLOAD)
    response = client.post("/webhooks/messenger", content=raw, headers=headers)
    check("signed messenger payload is accepted", response.status_code == 200 and response.json().get("status") == "accepted",
          json.dumps(response.json())[:60])
    check("messenger reply answers in the question's language",
          any("Demo build" in answer for user, answer in SENT if user == "PSID-1"), str(SENT)[-80:])

    response = client.post("/api/chat", json={"session_id": "smoke-ar", "message": "أفضل سماد عضوي للبصل؟"})
    answer = response.json().get("answer", "")
    check("website door answers in Arabic with the demo label",
          response.status_code == 200 and "نسخة عرض" in answer, answer[:60])

    response = client.post("/api/chat", json={"session_id": "smoke-en", "message": "Best organic fertilizer for onions?"})
    answer = response.json().get("answer", "")
    check("website door answers in English with the demo label",
          response.status_code == 200 and "Demo build" in answer and "نسخة" not in answer, answer[:60])

    response = client.post("/api/chat", json={"session_id": "smoke-de", "message": "Bester organischer Dünger für Zwiebeln?"})
    answer = response.json().get("answer", "")
    check("website door answers in German with the demo label",
          response.status_code == 200 and "Demo-Version" in answer, answer[:60])

    codes = []
    for index in range(8):
        codes.append(client.post("/api/chat", json={"session_id": f"smoke-limit-{index}",
                                                    "message": "سؤال", "external_user_id": "same-visitor"}).status_code)
    check("website door rate limit returns 429", 429 in codes, str(codes))

failed = [name for name, ok, _ in checks if not ok]
for name, ok, detail in checks:
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))
print(f"\n{len(checks) - len(failed)}/{len(checks)} checks passed")
sys.exit(1 if failed else 0)
