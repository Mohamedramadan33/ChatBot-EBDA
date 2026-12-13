"""Retrieval tests: the right axis comes back, and nothing comes back when it should not."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from python_backend.rag_pipeline import AgronomyRAGPipeline

DATA = Path(os.environ.get("DATA_DIR") or Path(__file__).resolve().parents[2] / "data")

pytestmark = pytest.mark.skipif(
    not (DATA / "association_plants_database.csv").exists(),
    reason="association data files are not present",
)


@pytest.fixture(scope="module")
def pipeline(tmp_path_factory):
    db = tmp_path_factory.mktemp("store") / "chunks.db"
    # Vectors are off: this exercises the lexical path that works with no API key.
    pipe = AgronomyRAGPipeline(enable_vectors=False, chunk_db_path=str(db))
    pipe.ingest_directory(data_dir=str(DATA), rebuild_vectors=False)
    return pipe


def test_irrigation_question_returns_the_irrigation_chunk(pipeline):
    hits = pipeline.retrieve("حبة البركة بيتسقى إزاي وكمية الماية قد إيه للفدان؟")
    assert hits, "no evidence returned for an answerable question"
    top = hits[0]
    assert top["axis"] == "irrigation"
    assert top["crop"] == "حبة البركة"
    assert top["source"] == "association_plants_database.csv"


def test_axis_intent_beats_a_generic_crop_match(pipeline):
    hits = pipeline.retrieve("القمح بعد ما أزرعه بكم يوم أديله رية المحاياة؟")
    assert hits and hits[0]["axis"] == "irrigation"


def test_a_named_crop_is_never_answered_with_another_crop(pipeline):
    hits = pipeline.retrieve("الفول البلدي بيتسقى كل قد ايه؟")
    assert hits
    assert {hit["crop"] for hit in hits} == {"الفول البلدي"}


def test_missing_axis_for_an_existing_crop_returns_no_evidence(pipeline):
    """الطماطم has environment and seeds in the sheet, but no irrigation cell."""
    assert pipeline.retrieve("الطماطم بيتسقى إزاي؟") == []


def test_off_domain_questions_return_no_evidence(pipeline):
    for question in (
        "كام سعر كيلو الطماطم النهارده في سوق العبور؟",
        "إزاي أطلع فيزا شنغن؟",
        "ميعاد ماتش الأهلي النهارده؟",
    ):
        assert pipeline.retrieve(question) == [], question


def test_crop_without_any_crop_record_is_refused(pipeline):
    """البصل appears only in the video catalogue, with no crop record."""
    assert pipeline.retrieve("البصل بينقل الشتلة امتى للأرض؟") == []


def test_guide_questions_still_work_without_a_crop(pipeline):
    hits = pipeline.retrieve("إزاي أعالج أعفان الجذور عضوياً؟")
    assert hits
    assert any(hit["doc_kind"] in {"guide", "faq"} or hit["axis"] == "pest_control" for hit in hits)


def test_every_hit_carries_citation_fields(pipeline):
    hits = pipeline.retrieve("العدس بيتخزن ازاي بعد الحصاد؟")
    assert hits
    for hit in hits:
        assert hit["source"]
        assert hit["axis_label"]
        assert hit["section"]
        assert hit["score"] > 0


def test_retrieval_is_deterministic(pipeline):
    query = "الكاموميل بيتحط في المشتل امتى وبكام؟"
    first = [hit["id"] for hit in pipeline.retrieve(query)]
    second = [hit["id"] for hit in pipeline.retrieve(query)]
    assert first == second


def test_chunk_store_round_trips(tmp_path):
    db = tmp_path / "roundtrip.db"
    pipe = AgronomyRAGPipeline(enable_vectors=False, chunk_db_path=str(db))
    pipe.ingest_directory(data_dir=str(DATA), rebuild_vectors=False)
    count = pipe.store.count()
    reopened = AgronomyRAGPipeline(enable_vectors=False, chunk_db_path=str(db))
    assert reopened.store.count() == count
    assert reopened.retrieve("حبة البركة بيتسقى إزاي؟")
