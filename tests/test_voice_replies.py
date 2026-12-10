"""Voice replies: a voice question gets a voice note, a written one gets text.

The speech model itself is not called here. The wiring is, and so is the real conversion
from the WAV Gemini TTS returns to the OGG/Opus mono file WhatsApp requires, using the
bundled ffmpeg.
"""
from __future__ import annotations

import pytest

from python_backend import main, tts
from tests.helpers import CROP, make_wav, messenger_audio, sign, wa_media, wa_text


def test_wav_becomes_a_real_ogg_file():
    audio = tts.to_voice_note(make_wav())
    assert audio[:4] == b"OggS"
    assert 0 < len(audio) < 1024 * 1024


def test_no_audio_means_no_voice_note():
    assert tts.to_voice_note(b"") == b""


def test_spoken_text_is_plain_sentences():
    assert tts._spoken("- النقطة الأولى\n* النقطة التانية") == "النقطة الأولى النقطة التانية"
    assert len(tts._spoken("ا" * 5000)) <= tts.MAX_SPOKEN_CHARS


def test_the_flag_turns_voice_replies_off(monkeypatch):
    monkeypatch.setenv("VOICE_REPLIES", "0")
    assert not tts.enabled()


def test_without_a_key_there_is_no_voice(monkeypatch):
    monkeypatch.setenv("VOICE_REPLIES", "1")
    assert not tts.enabled()


@pytest.fixture
def voice_on(monkeypatch):
    """Pretend a key exists and the speech model answered."""
    async def fake_synthesize(text: str, language: str = "ar", client=None):  # noqa: ARG001
        return b"OggS" + b"0" * 200

    async def fake_transcribe(audio: bytes, mime_type: str = "audio/ogg", client=None):  # noqa: ARG001
        return f"إيه أمراض {CROP}؟"

    monkeypatch.setattr(main.tts, "enabled", lambda: True)
    monkeypatch.setattr(main.tts, "synthesize", fake_synthesize)
    monkeypatch.setattr(main, "transcribe_audio", fake_transcribe)


def test_a_voice_question_gets_a_voice_note(client, sent, voice_on):
    raw, headers = sign(wa_media("audio", "wamid.R1", "201700000001", "audio/ogg"))
    client.post("/webhooks/whatsapp", content=raw, headers=headers)
    assert len(sent.audio) == 1
    assert sent.audio[0][0] == "whatsapp"
    assert sent.audio[0][1] == "201700000001"
    assert sent.audio[0][2].startswith(b"OggS")
    # One short text line follows, carrying what a voice note cannot.
    assert len(sent.texts) == 1
    assert "نسخة عرض" in sent.texts[0][1]
    assert len(sent.texts[0][1]) < 400


def test_a_written_question_gets_text_only(client, sent, voice_on):
    raw, headers = sign(wa_text(f"إيه أمراض {CROP}؟", "wamid.R2", "201700000002"))
    client.post("/webhooks/whatsapp", content=raw, headers=headers)
    assert sent.audio == []
    assert "نسخة عرض" in sent.texts[-1][1]


def test_a_failed_voice_note_falls_back_silently(client, sent, voice_on, monkeypatch):
    async def broken(text: str, language: str = "ar", client=None):  # noqa: ARG001
        return b""

    monkeypatch.setattr(main.tts, "synthesize", broken)
    raw, headers = sign(wa_media("audio", "wamid.R3", "201700000003", "audio/ogg"))
    client.post("/webhooks/whatsapp", content=raw, headers=headers)
    assert sent.audio == []
    answer = sent.texts[-1][1]
    assert "نسخة عرض" in answer
    assert not any(word in answer for word in ("فشل", "خطأ", "الصوت", "failed", "voice"))


def test_the_flag_off_means_text_even_for_voice(client, sent, voice_on, monkeypatch):
    monkeypatch.setattr(main.tts, "enabled", lambda: False)
    raw, headers = sign(wa_media("audio", "wamid.R4", "201700000004", "audio/ogg"))
    client.post("/webhooks/whatsapp", content=raw, headers=headers)
    assert sent.audio == []
    assert sent.texts


def test_messenger_takes_the_same_path(client, sent, voice_on, monkeypatch):
    async def fake_download(url: str):  # noqa: ARG001
        return b"audio-bytes", "audio/mp4"

    monkeypatch.setattr(main, "download_url_bytes", fake_download)
    raw, headers = sign(messenger_audio("m_voice_1", "PSID-R1"))
    client.post("/webhooks/messenger", content=raw, headers=headers)
    assert any(item[0] == "messenger" for item in sent.audio)


def test_the_voices_he_chose_are_the_defaults(monkeypatch):
    """His pick by ear: an Egyptian voice for Arabic, and the two that read en and de cleanly."""
    for name in ("TTS_VOICE_AR", "TTS_VOICE_EN", "TTS_VOICE_DE"):
        monkeypatch.delenv(name, raising=False)
    import importlib

    from python_backend import tts

    reloaded = importlib.reload(tts)
    assert reloaded.VOICE == {"ar": "ar-eg-advisor-6", "en": "alnilam", "de": "Kore"}
    monkeypatch.setenv("TTS_VOICE_AR", "another-voice")
    assert importlib.reload(tts).VOICE["ar"] == "another-voice"
    monkeypatch.delenv("TTS_VOICE_AR", raising=False)
    importlib.reload(tts)


def test_health_reports_the_demo_label_and_the_voices(client, monkeypatch):
    monkeypatch.setenv("DEMO_LABEL_ENABLED", "1")
    body = client.get("/api/health").json()
    assert body["demo_label_enabled"] is True
    assert body["voices"]["ar"] == "ar-eg-advisor-6"
    assert body["engineer_phone_configured"] is False
