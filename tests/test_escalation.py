"""Escalation to an association engineer, as ordinary pytest tests.

Two ways in: the farmer asks for a person, or the answer concludes the case is beyond
organic control. Both end in the same record, and neither promises a callback this service
cannot make.
"""
from __future__ import annotations

import pytest

from python_backend import handoff, main
from python_backend.answers import engineer_closing
from tests.helpers import CROP, sign, wa_text


def _escalating_answer(*_args, **_kwargs) -> str:
    return (
        "الإصابة منتشرة في مساحة كبيرة وخرجت عن السيطرة العضوية.\n"
        f"{handoff.ESCALATION_MARKER}"
    )


def test_the_marker_is_stripped_from_the_answer():
    body, escalated = handoff.split_marker(f"نص الإجابة\n{handoff.ESCALATION_MARKER}")
    assert escalated is True
    assert handoff.ESCALATION_MARKER not in body
    assert body.strip() == "نص الإجابة"


def test_an_answer_without_the_marker_does_not_escalate():
    body, escalated = handoff.split_marker("إجابة عادية")
    assert escalated is False and body == "إجابة عادية"


def test_an_answer_that_concludes_beyond_organic_control_is_escalated(client, monkeypatch):
    monkeypatch.setattr(main, "_generate_answer", _escalating_answer)
    body = client.post(
        "/api/chat",
        json={
            "session_id": "esc-t1",
            "message": f"إصابة شديدة في {CROP}",
            "channel": "widget",
            "farm_context": {"region": "المنوفية", "primary_crops": CROP},
        },
    ).json()

    assert handoff.ESCALATION_MARKER not in body["answer"]
    # The farmer is not told about the machinery: the answer closes by naming the engineer.
    assert body["answer"].rstrip().endswith(engineer_closing("ar"))
    assert body["handoff"]["reason"] == handoff.REASON_BEYOND_ORGANIC
    rows = [row for row in main.store.handoff_rows() if row["session_id"] == "esc-t1"]
    assert rows and rows[0]["reason"] == handoff.REASON_BEYOND_ORGANIC
    assert CROP in rows[0]["crop"]
    assert rows[0]["governorate"] == "المنوفية"
    assert not rows[0]["passed_on"]


def test_asking_for_a_person_uses_the_same_record(client, sent):
    raw, headers = sign(wa_text("عايز أكلم حد من الجمعية", "wamid.ESC1", "201500000002"))
    assert client.post("/webhooks/whatsapp", content=raw, headers=headers).status_code == 200
    answer = sent.texts[-1][1]
    assert handoff.ACK_LOGGED["ar"] in answer
    # No destination is configured in the tests, so nothing may promise a callback.
    assert handoff.ACK_PASSED_ON["ar"] not in answer
    rows = [row for row in main.store.handoff_rows() if row["session_id"].startswith("whatsapp")]
    assert rows and rows[0]["reason"] == handoff.REASON_ASKED


def test_a_destination_carries_the_crop_and_the_governorate(monkeypatch):
    monkeypatch.setenv("HANDOFF_WHATSAPP_NUMBER", "201234567890")
    message = handoff.notification(
        question="إصابة شديدة",
        recent_questions=[],
        channel="whatsapp",
        language="ar",
        session_id="s1",
        crop="الطماطم",
        governorate="المنوفية",
        reason=handoff.REASON_BEYOND_ORGANIC,
    )
    assert "مهندس" in message
    assert "الطماطم" in message and "المنوفية" in message


def test_the_dashboard_counts_escalations(client, monkeypatch):
    monkeypatch.setattr(main, "_generate_answer", _escalating_answer)
    client.post(
        "/api/chat",
        json={"session_id": "esc-t2", "message": f"إصابة في {CROP}", "channel": "widget"},
    )
    page = client.get("/admin/dashboard?token=dash-token").text
    assert "حالات اتحولت لمهندس" in page
    assert "خارج السيطرة العضوية" in page


def test_the_closing_line_carries_the_configured_number(monkeypatch):
    monkeypatch.setenv("ENGINEER_PHONE", "01001234567")
    line = engineer_closing("ar")
    assert "01001234567" in line
    assert "مهندس" in line


def test_without_a_number_the_line_still_names_the_engineer(monkeypatch):
    monkeypatch.delenv("ENGINEER_PHONE", raising=False)
    line = engineer_closing("ar")
    assert "مهندس من الجمعية" in line
    assert not any(character.isdigit() for character in line)


def test_one_constant_extends_the_closing_line_to_every_answer(monkeypatch):
    from python_backend import answers

    monkeypatch.setattr(answers, "CLOSE_EVERY_ANSWER", True)
    assert answers.should_close(grounded=True, escalated=False) is True
    monkeypatch.setattr(answers, "CLOSE_EVERY_ANSWER", False)
    assert answers.should_close(grounded=True, escalated=False) is False
    assert answers.should_close(grounded=False) is True
    assert answers.should_close(grounded=True, escalated=True) is True


def test_a_grounded_answer_gets_no_closing_line(client):
    body = client.post(
        "/api/chat",
        json={"session_id": "esc-t3", "message": f"إيه أمراض {CROP}؟", "channel": "widget"},
    ).json()
    assert body["has_evidence"] is True
    assert engineer_closing("ar") not in body["answer"]


def test_the_prompt_asks_for_the_marker_and_names_the_ceiling():
    from python_backend.persona import ADVISOR_SYSTEM_INSTRUCTION

    assert handoff.ESCALATION_MARKER in ADVISOR_SYSTEM_INSTRUCTION
    assert "مهندس" in ADVISOR_SYSTEM_INSTRUCTION
    # The old rule told the model never to refuse and to answer from general knowledge.
    # That was replaced on 2026-12-15 by the user's order: an uncovered question says so
    # plainly instead of guessing. The prompt now carries that rule, not "ممنوع ترفض".
    assert "ممنوع ترفض" not in ADVISOR_SYSTEM_INSTRUCTION
    assert "مفيش" in ADVISOR_SYSTEM_INSTRUCTION


@pytest.mark.parametrize("language", ["ar", "en", "de"])
def test_the_ack_never_promises_a_callback_when_nothing_was_sent(language):
    ack = handoff.ack(language, passed_on=False)
    passed = handoff.ack(language, passed_on=True)
    assert ack and passed and ack != passed


def test_the_prompt_no_longer_asks_for_a_disclaimer():
    from python_backend.i18n import ANSWER_INSTRUCTION

    assert "إجابة عامة" not in ANSWER_INSTRUCTION["ar"]
    assert "general guidance" not in ANSWER_INSTRUCTION["en"]
    assert "allgemeine Empfehlung" not in ANSWER_INSTRUCTION["de"]
