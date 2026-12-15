"""A registration and a rating are announced only once a durable sink has them.

The Space's disk is wiped on every restart, so "saved" may only follow the association's
Apps Script web app (which appends the row to the sheet) or the dataset taking the record.
"""
from __future__ import annotations

import httpx

from python_backend import durable, main

RECORD = {"registration_id": "BIO-1001", "full_name": "محمد", "phone": "+201012345678"}


class _Answer:
    def __init__(self, status_code: int, body: object) -> None:
        self.status_code = status_code
        self._body = body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


def _clean(monkeypatch):
    for name in (
        "RECORDS_WEBHOOK_URL", "RECORDS_WEBHOOK_SECRET", "HF_WRITE_TOKEN", "RECORDS_REPO",
        "GOOGLE_SERVICE_ACCOUNT_JSON", "FEEDBACK_SHEET_ID", "REGISTRATIONS_SHEET_ID",
    ):
        monkeypatch.delenv(name, raising=False)


def test_nothing_configured_means_nothing_durable(monkeypatch):
    _clean(monkeypatch)
    assert durable.save("feedback", {"time": "t", "question": "q"}) is False
    assert durable.save("registration", RECORD) is False
    assert durable.configured("registration") is False


def test_a_confirmed_row_is_a_success(monkeypatch):
    _clean(monkeypatch)
    monkeypatch.setenv("RECORDS_WEBHOOK_URL", "https://script.google.com/macros/s/x/exec")
    monkeypatch.setenv("RECORDS_WEBHOOK_SECRET", "s3cret")
    sent = {}

    def post(url, json=None, timeout=None, follow_redirects=None):
        sent.update({"url": url, "payload": json, "timeout": timeout})
        return _Answer(200, {"ok": True, "row": 2})

    monkeypatch.setattr(durable.httpx, "post", post)
    assert durable.save("registration", RECORD) is True
    assert sent["payload"]["secret"] == "s3cret"
    assert sent["payload"]["kind"] == "registration"
    assert sent["payload"]["record"] == RECORD


def test_a_rejected_secret_is_not_a_save(monkeypatch):
    _clean(monkeypatch)
    monkeypatch.setenv("RECORDS_WEBHOOK_URL", "https://script.google.com/macros/s/x/exec")
    monkeypatch.setenv("RECORDS_WEBHOOK_SECRET", "wrong")
    monkeypatch.setattr(durable.httpx, "post", lambda *a, **k: _Answer(200, {"ok": False, "error": "bad secret"}))
    assert durable.save("registration", RECORD) is False


def test_a_server_error_is_not_a_save(monkeypatch):
    _clean(monkeypatch)
    monkeypatch.setenv("RECORDS_WEBHOOK_URL", "https://script.google.com/macros/s/x/exec")
    monkeypatch.setattr(durable.httpx, "post", lambda *a, **k: _Answer(500, {}))
    assert durable.save("registration", RECORD) is False


def test_a_timeout_is_not_a_save(monkeypatch):
    _clean(monkeypatch)
    monkeypatch.setenv("RECORDS_WEBHOOK_URL", "https://script.google.com/macros/s/x/exec")

    def boom(*_args, **_kwargs):
        raise httpx.TimeoutException("too slow")

    monkeypatch.setattr(durable.httpx, "post", boom)
    assert durable.save("registration", RECORD) is False


def test_an_unreadable_answer_is_not_a_save(monkeypatch):
    _clean(monkeypatch)
    monkeypatch.setenv("RECORDS_WEBHOOK_URL", "https://script.google.com/macros/s/x/exec")
    monkeypatch.setattr(durable.httpx, "post", lambda *a, **k: _Answer(200, ValueError("not json")))
    assert durable.save("registration", RECORD) is False


def test_the_dataset_is_enough_on_its_own(monkeypatch):
    _clean(monkeypatch)
    monkeypatch.setenv("HF_WRITE_TOKEN", "hf_x")
    monkeypatch.setattr(durable, "_save_to_webhook", lambda kind, record: False)
    monkeypatch.setattr(durable, "_save_to_dataset", lambda kind, record: True)
    assert durable.save("registration", RECORD) is True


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
    assert result["registration"]["registration_id"] == "BIO-1001"


def test_a_successful_write_keeps_the_saved_reply(monkeypatch):
    step = {"reply": "تم حفظ التسجيل برقم BIO-1002.", "done": True, "registration": {"registration_id": "BIO-1002"}}
    monkeypatch.setattr(main.durable, "save", lambda kind, record: True)
    assert main._finish_registration(step, "ar")["reply"] == "تم حفظ التسجيل برقم BIO-1002."


def test_the_registration_row_carries_the_farmer_language(monkeypatch):
    seen = {}
    monkeypatch.setattr(main.durable, "save", lambda kind, record: seen.update(record) or True)
    step = {"reply": "تم", "done": True, "registration": {"registration_id": "BIO-1003"}}
    main._finish_registration(step, "de")
    assert seen["language"] == "de"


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
