"""Answer assembly: citations come from the chunks, and no label when there is none.

An answer the files do not cover is not labelled as general advice: it reads as an answer,
and the closing line in `answers.with_engineer_closing` offers the association's engineer.
"""
from __future__ import annotations

from python_backend.answers import (
    CLOSING_WITHOUT_PHONE,
    build_sources_block,
    citation_lines,
    finalize_answer,
    with_engineer_closing,
)


def _hit(**overrides):
    hit = {
        "crop": "الطماطم",
        "axis": "irrigation",
        "axis_label": "الري",
        "source": "association_plants_database.csv",
        "section": "الطماطم · الري",
    }
    hit.update(overrides)
    return hit


def test_citations_name_crop_axis_and_source():
    lines = citation_lines([_hit()])
    assert lines == ["الطماطم · الري — association_plants_database.csv"]


def test_citations_are_deduplicated():
    lines = citation_lines([_hit(), _hit(), _hit(axis="pest_control", axis_label="المكافحة")])
    assert len(lines) == 2


def test_general_documents_cite_their_section():
    lines = citation_lines(
        [_hit(crop="", axis="faq", axis_label="الأسئلة الشائعة", source="ebda_tor_knowledge_base.md",
              section="كيف تتم إدارة ومكافحة الحشائش عضوياً (Weed Management)؟")]
    )
    assert "الأسئلة الشائعة" in lines[0]
    assert "Weed Management" in lines[0]


def test_answer_with_evidence_keeps_its_sources_internal():
    """Sources are internal by the user's decision of 2026-12-14 ("مش عايز يجيب الأماكن
    اللي جاب منها"). The block is still built for the dashboard, but it never enters the
    text the farmer reads."""
    result = finalize_answer("نقطتين عن الري.", [_hit()])
    assert result["has_evidence"] is True
    assert result["sources_block"]
    assert result["sources_block"].strip() not in result["answer"]
    assert "الطماطم · الري" not in result["answer"]


def test_answer_without_evidence_keeps_its_wording():
    """The visible answer carries the current bullet style (a 💧 or 🌿 before each line).
    What matters is that the words are untouched and nothing is appended for a turn with
    no evidence."""
    result = finalize_answer("نصيحة عن الري.", [])
    assert result["has_evidence"] is False
    assert "نصيحة عن الري." in result["answer"]
    assert result["answer"].strip().endswith("نصيحة عن الري.")
    assert result["citations"] == []


def test_empty_answer_without_evidence_still_says_something():
    result = finalize_answer("", [])
    assert result["answer"].strip()


def test_an_ungrounded_answer_closes_with_the_engineer_line(monkeypatch):
    monkeypatch.delenv("ENGINEER_PHONE", raising=False)
    result = finalize_answer("نصيحة عن الري.", [])
    closed = with_engineer_closing(result["answer"], "ar", grounded=result["has_evidence"])
    assert closed.endswith(CLOSING_WITHOUT_PHONE["ar"])


def test_a_grounded_answer_does_not_close_by_default():
    result = finalize_answer("نقطتين عن الري.", [_hit()])
    closed = with_engineer_closing(result["answer"], "ar", grounded=result["has_evidence"])
    assert CLOSING_WITHOUT_PHONE["ar"] not in closed


def test_sources_block_is_empty_without_hits():
    assert build_sources_block([]) == ""


def test_the_no_answer_reply_is_one_sentence_without_a_crop_list():
    from python_backend.answers import no_answer_reply

    text = no_answer_reply("ar", crop="البصل", available=["الطماطم", "اليانسون"], question="سؤال")
    assert "معنديش معلومة عن البصل" in text
    # The crops the files do hold are not listed back at the farmer.
    assert "الطماطم" not in text and "اليانسون" not in text
    assert "💰" not in text
    # The person to call is still there.
    assert "مهندس" in text


def test_the_no_answer_reply_speaks_each_language():
    from python_backend.answers import no_answer_reply

    assert "no information" in no_answer_reply("en")
    assert "keine Angaben" in no_answer_reply("de")


def test_the_whatsapp_button_carries_the_question(monkeypatch):
    from python_backend.answers import whatsapp_question_link

    monkeypatch.delenv("HANDOFF_WHATSAPP_NUMBER", raising=False)
    assert whatsapp_question_link("البصل بيتخزن إزاي؟") == ""

    monkeypatch.setenv("HANDOFF_WHATSAPP_NUMBER", "+20 100 000 0000")
    link = whatsapp_question_link("البصل بيتخزن إزاي؟")
    assert link.startswith('<a class="ebda-wa" href="https://wa.me/201000000000?text=')
    # The question travels encoded, so the link opens with it already written.
    assert "%D8%A7" in link


def test_the_handoff_link_is_not_mistaken_for_an_unsourced_number(monkeypatch):
    """The button's digits are a URL: the number check used to delete the whole line."""
    from python_backend.answers import strip_unsourced_numbers, whatsapp_question_link

    monkeypatch.setenv("HANDOFF_WHATSAPP_NUMBER", "201280960113")
    link = whatsapp_question_link("البصل بيتخزن إزاي؟", "ar")
    assert link.startswith('<a class="ebda-wa"')

    kept = strip_unsourced_numbers("سطر عادي.\n" + link, [], language="ar")
    assert "wa.me/201280960113" in kept
    # A figure the files never carry still goes: the guard protects the link only.
    assert strip_unsourced_numbers("المحصول ٤٢ طن للفدان.", [], language="ar") == ""


def test_the_no_answer_reply_leaves_the_button_to_the_end_of_the_turn(monkeypatch):
    """The link is appended after formatting; inside the reply the formatter broke the tag."""
    from python_backend.answers import no_answer_reply

    monkeypatch.setenv("HANDOFF_WHATSAPP_NUMBER", "201280960113")
    text = no_answer_reply("ar", crop="", question="سؤال")
    assert "<a " not in text
