"""A registration and a rating are announced only once a durable sink has them.

The Space's disk is wiped on every restart, so "saved" may only follow the sheet or the
dataset taking the record.
"""
from __future__ import annotations

from python_backend import durable, main


def test_nothing_configured_means_nothing_durable(monkeypatch):
    for name in ("GOOGLE_SERVICE_ACCOUNT_JSON", "FEEDBACK_SHEET_ID", "REGISTRATIONS_SHEET_ID", "HF_WRITE_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    assert durable.save("feedback", {"time": "t", "question": "q"}) is False
    assert durable.save("registration", {"registration_id": "BIO-1001"}) is False
    assert durable.configured("registration") is False


def test_a_failed_write_is_reported_to_the_farmer(monkeypatch):
    step = {
        "reply": "تم حفظ التسجيل برقم BIO-1001.",
        "done": True,
        "registration": {"registration_id": "BIO-1001", "phone": "+201012345678"},
    }
    monkeypatch.setattr(main.durable, "save", lambda kind, record: False)
    result = main._finish_registration(step, "ar")
    assert result["reply"] == main.t("reg_not_saved", "ar")
    assert "BIO-1001" not in result["reply"]
    # The rest of the turn is untouched: the record itself is still handed back.
    assert result["registration"]["registration_id"] == "BIO-1001"


def test_a_successful_write_keeps_the_saved_reply(monkeypatch):
    step = {"reply": "تم حفظ التسجيل برقم BIO-1002.", "done": True, "registration": {"registration_id": "BIO-1002"}}
    monkeypatch.setattr(main.durable, "save", lambda kind, record: True)
    assert main._finish_registration(step, "ar")["reply"] == "تم حفظ التسجيل برقم BIO-1002."
    assert main._finish_registration(step, "de")["reply"] == "تم حفظ التسجيل برقم BIO-1002."


def test_a_step_without_a_registration_is_left_alone(monkeypatch):
    called = []
    monkeypatch.setattr(main.durable, "save", lambda kind, record: called.append(kind) or True)
    step = {"reply": "اكتب اسمك الثلاثي.", "done": False}
    assert main._finish_registration(step, "ar") is step
    assert called == []


def test_the_failure_line_exists_in_every_language():
    for language in ("ar", "en", "de"):
        text = main.t("reg_not_saved", language)
        assert text and "{" not in text
