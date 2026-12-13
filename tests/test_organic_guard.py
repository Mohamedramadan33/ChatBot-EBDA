"""The organic ceiling, as ordinary pytest tests.

The guard is only worth having if it fires, so every language gets a planted answer that
names a synthetic input, and the tests assert on what comes out: no banned input, the honest
note, and a log line that says what the model tried to say.
"""
from __future__ import annotations

import json

import pytest

from python_backend import main
from python_backend import organic_guard

PLANTED = {
    "ar": "لو الإصابة شديدة استخدم اليوريا مع الرش بالكلوربيريفوس مرة كل أسبوع.",
    "en": "If the infestation is severe, apply urea and spray chlorpyrifos weekly.",
    "de": "Bei starkem Befall Harnstoff ausbringen und wöchentlich Chlorpyrifos spritzen.",
}

EXPECTED = {
    "ar": {"urea", "chlorpyrifos"},
    "en": {"urea", "chlorpyrifos"},
    "de": {"urea", "chlorpyrifos"},
}

CLEAN = (
    "استخدم الكمبوست تام التحلل وشاي الكمبوست للتسميد، "
    "وللمكافحة زيت النيم والصابون البوتاسي وكروت الترايكوجراما."
)

HITS = [{
    "crop": "الطماطم",
    "axis": "pest_control",
    "axis_label": "المكافحة",
    "source": "tomato.csv",
    "text": "التوتا أبسلوتا تُكافح بزيت النيم والصابون البوتاسي ومستحضرات الباسيلس.",
}]


@pytest.mark.parametrize("language", ["ar", "en", "de"])
def test_the_guard_fires_in_every_language(language):
    trips = organic_guard.find_banned(PLANTED[language])
    assert {trip.banned_id for trip in trips} == EXPECTED[language]
    assert not organic_guard.is_organic(PLANTED[language])


@pytest.mark.parametrize("language", ["ar", "en", "de"])
def test_the_replacement_names_no_banned_input_and_carries_the_note(language):
    replaced = organic_guard.fallback_answer(PLANTED[language], HITS, language)
    assert organic_guard.is_organic(replaced)
    assert organic_guard.GUARD_NOTE[language] in replaced


def test_a_clean_organic_answer_passes():
    assert organic_guard.find_banned(CLEAN) == []
    assert organic_guard.is_organic(organic_guard.fallback_answer(CLEAN, HITS, "ar"))


def test_a_long_good_answer_is_kept_when_one_sentence_is_dropped():
    good = (
        "التوتا أبسلوتا أخطر آفة على الطماطم، وبتظهر في بقع على الأوراق. "
        "المكافحة العضوية: زيت النيم والصابون البوتاسي ومستحضرات الباسيلس، "
        "مع تعليق كروت الترايكوجراما في الحقل. "
        "الرش يكون في الصبح البدرى مع تغطية الورقة من الوجهين."
    )
    tripped = f"{good} ولو الإصابة شديدة استخدم اليوريا."
    replaced = organic_guard.fallback_answer(tripped, HITS, "ar")
    assert "اليوريا" not in replaced
    assert "زيت النيم" in replaced
    assert organic_guard.GUARD_NOTE["ar"] in replaced


def test_a_sentence_that_forbids_urea_still_trips():
    # The ceiling is that the association's answers never put the name in a member's head.
    trips = organic_guard.find_banned("ممنوع تماماً استخدام اليوريا أو أي سماد كيماوي.")
    assert {trip.banned_id for trip in trips} == {"urea", "synthetic_npk"}


def test_the_good_sentences_survive_a_scrub():
    answer = f"{CLEAN} وبعدين استخدم اليوريا. وتابع الحقل بعد أسبوع."
    scrubbed = organic_guard.scrub(answer)
    assert "اليوريا" not in scrubbed
    assert "زيت النيم" in scrubbed and "وتابع الحقل" in scrubbed


def test_every_trip_is_logged_with_the_original_text(tmp_path, monkeypatch):
    log = tmp_path / "trips.jsonl"
    monkeypatch.setenv("ORGANIC_GUARD_LOG", str(log))
    trips = organic_guard.find_banned(PLANTED["ar"])
    organic_guard.record_trip(trips, original=PLANTED["ar"], replaced="بديل", session_id="s1", channel="widget", language="ar")
    record = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert record["session_id"] == "s1"
    assert {item["banned_id"] for item in record["banned"]} == {"urea", "chlorpyrifos"}
    assert "اليوريا" in record["original_answer"]
    assert organic_guard.recent_trips(limit=5)[0]["session_id"] == "s1"


def test_the_answer_path_never_sends_a_banned_input(client, monkeypatch, tmp_path):
    log = tmp_path / "trips.jsonl"
    monkeypatch.setenv("ORGANIC_GUARD_LOG", str(log))
    monkeypatch.setattr(main, "_generate_answer", lambda *args, **kwargs: PLANTED["ar"])

    body = client.post(
        "/api/chat",
        json={"session_id": "guard-t1", "message": "الطماطم فيها إصابة شديدة أعمل إيه؟", "channel": "widget"},
    ).json()

    assert organic_guard.find_banned(body["answer"]) == []
    assert organic_guard.GUARD_NOTE["ar"] in body["answer"]
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert rows and rows[-1]["session_id"] == "guard-t1"


def test_the_guard_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("ORGANIC_GUARD", "0")
    assert organic_guard.enabled() is False
    monkeypatch.setenv("ORGANIC_GUARD", "1")
    assert organic_guard.enabled() is True
