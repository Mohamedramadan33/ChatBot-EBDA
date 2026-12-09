"""Answer assembly: citations come from the chunks, and honesty when there is none."""
from __future__ import annotations

from python_backend.answers import (
    GENERAL_ADVICE_LABEL,
    NO_EVIDENCE_MARKER,
    build_sources_block,
    citation_lines,
    finalize_answer,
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


def test_answer_with_evidence_gets_a_sources_block():
    result = finalize_answer("نقطتين عن الري.", [_hit()])
    assert result["has_evidence"] is True
    assert result["sources_block"]
    assert result["answer"].endswith(result["sources_block"].strip())
    assert "الطماطم · الري" in result["answer"]


def test_answer_without_evidence_is_labelled_as_general():
    result = finalize_answer("نصيحة عامة عن الري.", [])
    assert result["has_evidence"] is False
    assert NO_EVIDENCE_MARKER in result["answer"]
    assert GENERAL_ADVICE_LABEL in result["answer"]
    assert result["citations"] == []


def test_empty_answer_without_evidence_still_says_something():
    result = finalize_answer("", [])
    assert result["answer"].strip()
    assert NO_EVIDENCE_MARKER in result["answer"]


def test_the_notice_is_not_duplicated():
    already = f"{NO_EVIDENCE_MARKER}\n\nنصيحة عامة."
    result = finalize_answer(already, [])
    assert result["answer"].count(NO_EVIDENCE_MARKER) == 1


def test_sources_block_is_empty_without_hits():
    assert build_sources_block([]) == ""
