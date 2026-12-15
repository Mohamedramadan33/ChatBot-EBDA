"""Shared helpers for the feature tests: a stub corpus, signed webhook payloads, a WAV."""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import struct
from typing import Any

CROP = "الطماطم"
SECRET = "test-secret"

# Four axes for one crop. An axis that is not here must never be suggested.
STUB_CHUNKS: list[dict[str, Any]] = [
    {"chunk_id": "c1", "crop": CROP, "axis": "pest_control", "axis_label": "المكافحة",
     "source": "tomato.csv", "section": "الآفات", "text": "التوتا أبسلوتا تصيب الطماطم، والعلاج بزيت النيم و Bt."},
    {"chunk_id": "c2", "crop": CROP, "axis": "irrigation", "axis_label": "الري",
     "source": "tomato.csv", "section": "الري", "text": "الطماطم تحتاج ري منتظم بالتنقيط دون تعطيش."},
    {"chunk_id": "c3", "crop": CROP, "axis": "fertilization", "axis_label": "التسميد",
     "source": "tomato.csv", "section": "التسميد", "text": "كمبوست وفيرمي وشاي كمبوست للطماطم."},
    {"chunk_id": "c4", "crop": CROP, "axis": "harvest", "axis_label": "الحصاد",
     "source": "tomato.csv", "section": "الحصاد", "text": "حصاد الطماطم بعد 70-90 يوم من الشتل."},
]


class StubLexical:
    """The lexical half of retrieval, answering the way the real index does."""

    def query_coverage(self, query: str) -> float:  # noqa: ARG002
        return 0.95

    def search(self, query: str, top_k: int = 8):  # noqa: ARG002
        return []


class StubRag:
    """A pipeline whose corpus is known, so a suggestion either comes from it or fails."""

    chunks = STUB_CHUNKS
    lexical = StubLexical()

    def detect_crops(self, query: str) -> list[str]:
        return [CROP] if CROP in (query or "") else []

    def uncovered_crop(self, query: str, hits) -> str:  # noqa: ARG002
        # The stub's corpus holds one crop, and every question it is given names that crop.
        return ""

    def retrieve(self, query: str, top_k: int | None = None, **kwargs: Any):  # noqa: ARG002
        if CROP not in (query or ""):
            return []
        hits = []
        for chunk in STUB_CHUNKS[:2]:
            hit = dict(chunk)
            hit.update({"similarity": 0.8, "score": 0.8})
            hits.append(hit)
        return hits[: top_k or 2]

    def status(self) -> dict[str, Any]:
        return {"chunks": len(STUB_CHUNKS)}


def sign(body: dict[str, Any], secret: str = SECRET) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(body).encode()
    digest = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {"x-hub-signature-256": digest, "content-type": "application/json"}


def wa_text(text: str, msg_id: str, sender: str) -> dict[str, Any]:
    return {"entry": [{"changes": [{"value": {
        "contacts": [{"profile": {"name": "مزارع"}}],
        "messages": [{"from": sender, "id": msg_id, "type": "text", "text": {"body": text}}],
    }}]}]}


def wa_media(kind: str, msg_id: str, sender: str, mime: str, caption: str = "") -> dict[str, Any]:
    import base64

    raw = b"OggS-fake-voice" if kind == "audio" else b"\xff\xd8\xff\xe0fakejpeg"
    body: dict[str, Any] = {"base64": base64.b64encode(raw).decode(), "mime_type": mime}
    if caption:
        body["caption"] = caption
    return {"entry": [{"changes": [{"value": {
        "contacts": [{"profile": {"name": "مزارع"}}],
        "messages": [{"from": sender, "id": msg_id, "type": kind, kind: body}],
    }}]}]}


def messenger_text(text: str, mid: str, psid: str) -> dict[str, Any]:
    return {"object": "page", "entry": [{"messaging": [{
        "sender": {"id": psid},
        "recipient": {"id": "PAGE"},
        "message": {"mid": mid, "text": text},
    }]}]}


def messenger_audio(mid: str, psid: str, url: str = "https://example.invalid/voice.mp4") -> dict[str, Any]:
    return {"object": "page", "entry": [{"messaging": [{
        "sender": {"id": psid},
        "recipient": {"id": "PAGE"},
        "message": {"mid": mid, "attachments": [{"type": "audio", "payload": {"url": url}}]},
    }]}]}


def make_wav(seconds: float = 0.4, rate: int = 24000) -> bytes:
    """A real 24 kHz mono WAV, the shape Gemini TTS returns for a unary request."""
    frames = b"".join(
        struct.pack("<h", int(9000 * math.sin(2 * math.pi * 300 * i / rate)))
        for i in range(int(rate * seconds))
    )
    header = (
        b"RIFF" + struct.pack("<I", 36 + len(frames)) + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
        + b"data" + struct.pack("<I", len(frames))
    )
    return header + frames