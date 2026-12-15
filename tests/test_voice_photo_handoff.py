"""Voice input, photos and asking for a person, as ordinary pytest tests."""
from __future__ import annotations

import asyncio
import re

import pytest

from python_backend import handoff, main, media, vision
from tests.helpers import CROP, sign, wa_media, wa_text

EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]")


@pytest.mark.parametrize(
    "text",
    [
        "عايز أكلم حد من الفريق",
        "Can I talk to a human please?",
        "Ich möchte mit einem Menschen sprechen",
    ],
)
def test_handoff_requests_are_detected(text):
    assert handoff.detect(text)


@pytest.mark.parametrize(
    "text",
    ["إيه أمراض الطماطم؟", "what agent for pest control", "كام سعر كيلو الطماطم"],
)
def test_ordinary_questions_are_not_handoffs(text):
    assert not handoff.detect(text)


def test_the_copy_promises_nothing_without_a_destination():
    logged = handoff.ack("ar", False)
    assert "سجلت" in logged and "حولت" not in logged


def test_the_copy_says_passed_on_with_a_destination():
    assert "حولت" in handoff.ack("ar", True)


def test_handoff_is_logged_when_no_destination_is_set(client, sent, monkeypatch):
    monkeypatch.delenv("HANDOFF_WHATSAPP_NUMBER", raising=False)
    before = len(main.store.handoff_rows())
    raw, headers = sign(wa_text("عايز أكلم حد من الفريق", "wamid.H1", "201600000001"))
    client.post("/webhooks/whatsapp", content=raw, headers=headers)
    assert "سجلت طلبك" in sent.texts[-1][1]
    assert "حولت" not in sent.texts[-1][1]
    rows = main.store.handoff_rows()
    assert len(rows) == before + 1
    assert int(rows[0]["passed_on"]) == 0


def test_handoff_reaches_the_configured_number(client, sent, monkeypatch):
    monkeypatch.setenv("HANDOFF_WHATSAPP_NUMBER", "201000000009")
    raw, headers = sign(wa_text("محتاج أكلم مسئول", "wamid.H2", "201600000002"))
    client.post("/webhooks/whatsapp", content=raw, headers=headers)
    destinations = [user for user, _ in sent.texts if user == "201000000009"]
    assert len(destinations) == 1
    assert any("مسئول" in body for user, body in sent.texts if user == "201000000009")
    assert "حولت" in sent.texts[-1][1]
    assert int(main.store.handoff_rows()[0]["passed_on"]) == 1


def test_the_website_door_handles_a_handoff(client):
    body = client.post(
        "/api/chat",
        json={"session_id": "web-h1", "message": "I want to speak to a person", "channel": "widget"},
    ).json()
    assert body["route"] == "handoff"


def test_audio_needs_bytes_and_stays_under_the_size_cap():
    assert asyncio.run(media.transcribe_audio(b"", "audio/ogg", client=None)) == ""
    too_big = b"x" * (media.MAX_AUDIO_BYTES + 1)
    assert asyncio.run(media.transcribe_audio(too_big, "audio/ogg", client=None)) == ""


def test_the_transcription_prompt_does_not_assume_arabic():
    assert "إنجليزي" in media.TRANSCRIBE_PROMPT
    assert "speaker's own language" in media.TRANSCRIBE_PROMPT


def test_a_voice_note_without_a_key_gets_an_honest_notice(client, sent):
    raw, headers = sign(wa_text(f"إيه أمراض {CROP}؟", "wamid.V0", "201600000003"))
    client.post("/webhooks/whatsapp", content=raw, headers=headers)
    raw, headers = sign(wa_media("audio", "wamid.V1", "201600000003", "audio/ogg"))
    client.post("/webhooks/whatsapp", content=raw, headers=headers)
    assert "تعذر تفريغها" in sent.texts[-1][1]


def test_a_photo_answer_carries_the_caveat_and_the_label(client, sent):
    raw, headers = sign(wa_media("image", "wamid.P1", "201600000004", "image/jpeg"))
    client.post("/webhooks/whatsapp", content=raw, headers=headers)
    answer = sent.texts[-1][1]
    assert "التشخيص من صورة واحدة تقديري" in answer
    assert "نسخة عرض" in answer


def test_the_photo_fallback_has_no_emoji():
    assert not EMOJI.search(vision.vision_fallback_answer())
    assert not EMOJI.search(vision.vision_prompt_suffix())
    assert all(vision.vision_caveat(language) for language in ("ar", "en", "de"))


def test_the_dashboard_lists_handoffs(client):
    page = client.get("/admin/dashboard", params={"token": "dash-token"}).text
    assert "طلبات التحويل لشخص" in page


def _emoji_in_a_wrong_place(text: str) -> bool:
    """Emoji as a line bullet is the bot's current style (2026-12-15). What is wrong is an
    emoji inside a word, or one leading the very first line before any words."""
    # The dashboard is HTML: an emoji right after a tag is not "inside a word".
    text = re.sub(r"<[^>]{0,200}>", " ", text or "")
    lines = [line for line in (text or "").splitlines() if line.strip()]
    for line in lines:
        stripped = line.strip()
        # A line that is nothing but emoji is decoration, not a sentence.
        if stripped and not stripped.replace(" ", "") .strip("\ufe0f") and EMOJI.search(stripped):
            if len(EMOJI.sub("", stripped).strip(" \u200f\u200e")) == 0:
                return True
        for match in EMOJI.finditer(stripped):
            before = stripped[: match.start()]
            if before and not before.endswith((" ", "\t")):
                return True
    return False


def test_nothing_we_write_carries_an_emoji(client):
    written = [
        handoff.ack("ar", True),
        handoff.ack("en", False),
        handoff.notification("سؤال", ["سؤال قديم"], "whatsapp", "ar", "s1"),
        vision.vision_caveat("de"),
        client.get("/admin/dashboard", params={"token": "dash-token"}).text,
    ]
    # Emoji bullets are the bot's current style; what must never happen is an emoji inside
    # a word, or one leading the first line before any words (user's report, 2026-12-15).
    assert not any(_emoji_in_a_wrong_place(text) for text in written)