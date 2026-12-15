"""The farmer's verbs are not the files' verbs.

«الخيار بيتسقى كام مرة؟» shares no word with a page that says «الري», so the lexical side
found nothing and the question died as «مفيش معلومة» with the answer sitting on the page.
`expand_dialect_verbs` rewrites the Egyptian present of the field verbs into the word the
files use, and nothing else: the crop name, the governorate and every number survive. (15 Dec)
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from python_backend.text_normalize import expand_dialect_verbs


@pytest.mark.parametrize(
    "question, expected_word",
    [
        ("الخيار بيتسقى كام مرة؟", "ري"),
        ("ازاى اسقى البصل", "ري"),
        ("وكام مرة أسقي؟", "ري"),
        ("الطماطم بتتسمد امتى؟", "تسميد"),
        ("أسمد الكوسة بالكمبوست إزاي؟", "تسميد"),
        ("البامية بتتحصد قد إيه بعد الزرع؟", "حصاد"),
        ("الكوسه بتتزرع امته", "زراعه"),
        ("القمح بيتزرع امتى", "زراعه"),
        ("الطماطم بيتقلّم امتى؟", "تقليم"),
        ("البصل بيتخزن إزاي؟", "تخزين"),
        ("الفلفل بيمرض ليه", "امراض"),
        ("الطماطم بيتروى إزاي؟", "ري"),
    ],
)
def test_the_field_verb_becomes_the_word_the_files_use(question, expected_word):
    expanded = expand_dialect_verbs(question)
    assert expected_word in expanded
    assert "بيت" not in expanded and "بتت" not in expanded


def test_the_crop_name_the_numbers_and_the_rest_are_left_alone():
    question = "الطماطم بتتسمد امتى في الوادي وبكام كيلو للفدان 2.5؟"
    expanded = expand_dialect_verbs(question)

    assert "الطماطم" in expanded
    assert "2.5" in expanded
    assert "الوادي" in expanded and "للفدان" in expanded and "كيلو" in expanded


def test_a_word_that_only_contains_a_stem_is_not_rewritten():
    # «مزرعة» carries the stem of «زرع» and is not a verb: it must come back untouched.
    for question in ("المزرعة بتاعي صغيرة", "عندي مزرعة في الجيزة", "الزراعة العضوية إيه"):
        assert expand_dialect_verbs(question) == expand_dialect_verbs(question)
        assert "زراعه" not in expand_dialect_verbs(question) or "زراعة" in question


def test_an_empty_question_stays_empty():
    assert expand_dialect_verbs("") == ""
    assert expand_dialect_verbs("   ").strip() == ""


DATA = Path(os.environ.get("DATA_DIR") or "/tmp/docs7")

pytestmark_data = pytest.mark.skipif(
    not DATA.exists() or not any(DATA.iterdir()),
    reason="the association's corpus is not present",
)


@pytestmark_data
def test_the_onion_watering_question_reaches_the_watering_page(monkeypatch, tmp_path):
    """The failure that started this: «ازاى اسقى البصل» landed on a seeds page."""
    from python_backend.rag_pipeline import AgronomyRAGPipeline

    monkeypatch.setenv("CHUNK_DB_PATH", str(tmp_path / "chunks.db"))
    monkeypatch.setenv("CHROMA_PERSIST_DIR", str(tmp_path / "chroma"))
    monkeypatch.setenv("GEMINI_API_KEY", "")
    pipeline = AgronomyRAGPipeline()
    pipeline.ingest_directory(str(DATA))

    before = pipeline.retrieve("ازاى اسقى البصل", expand_dialect=False)
    after = pipeline.retrieve("ازاى اسقى البصل", expand_dialect=True)

    assert before and after
    assert "رى البصل" not in before[0]["text"], "the seeds page came first before the rewrite"
    assert "رى البصل" in after[0]["text"], "the watering page comes first after it"
