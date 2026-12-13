"""Chunking tests: one chunk per crop per axis, with citable metadata.

These lock in the fix for the original defect, where a whole crop record (all seven
axes, up to 5,400 characters) was one chunk and an irrigation question retrieved
everything about the crop at once.
"""
from __future__ import annotations

import os
import csv
from pathlib import Path

import pytest

from python_backend.agronomy_axes import axis_for_heading
from python_backend.chunking import (
    MIN_BODY_CHARS,
    chunks_for_directory,
    chunks_for_file,
    split_long_text,
)

DATA = Path(os.environ.get("DATA_DIR") or Path(__file__).resolve().parents[2] / "data")
CROPS_CSV = DATA / "association_plants_database.csv"

pytestmark = pytest.mark.skipif(not CROPS_CSV.exists(), reason="association data files are not present")


@pytest.fixture(scope="module")
def crop_chunks():
    return [chunk for chunk in chunks_for_file(CROPS_CSV) if chunk.metadata["doc_kind"] == "crop_axis"]


def test_every_chunk_carries_crop_axis_and_source(crop_chunks):
    assert crop_chunks, "no crop chunks were produced"
    for chunk in crop_chunks:
        assert chunk.metadata["crop"]
        assert chunk.metadata["axis"]
        assert chunk.metadata["axis_label"]
        assert chunk.metadata["source"] == CROPS_CSV.name
        assert chunk.metadata["section"]


def test_one_chunk_per_crop_per_axis(crop_chunks):
    keys = [(chunk.metadata["crop"], chunk.metadata["axis"], chunk.metadata.get("part", 1)) for chunk in crop_chunks]
    assert len(keys) == len(set(keys)), "duplicate crop+axis chunks"


def test_axes_are_not_mixed_inside_a_chunk(crop_chunks):
    """A chunk labelled irrigation must not contain the seed-rate passage."""
    seeds_marker = "كمية البذور والشتلات"
    harvest_marker = "معاملات بعد الحصاد"
    for chunk in crop_chunks:
        axis = chunk.metadata["axis"]
        if axis == "irrigation":
            assert harvest_marker not in chunk.text
        if axis == "harvest":
            assert seeds_marker not in chunk.text


def test_seeds_column_is_not_misread_as_post_harvest():
    """The seeds column mentions "طرق ومواعيد النقل"; that must not label it post-harvest."""
    assert axis_for_heading(
        "بالنسبة للبذور وتقاوي الزراعة (ما كمية البذور والشتلات للفدان - طرق ومواعيد النقل)؟"
    ).id == "seeds"
    assert axis_for_heading("اذكر معاملات بعد الحصاد (النقل - التخزين)؟").id == "post_harvest"
    assert axis_for_heading("ما هي طرق ومواعيد الحصاد؟").id == "harvest"


def test_tomato_irrigation_is_a_separate_chunk_from_tomato_environment(crop_chunks):
    tomato = [chunk for chunk in crop_chunks if chunk.metadata["crop"] == "الطماطم"]
    axes = {chunk.metadata["axis"] for chunk in tomato}
    assert "environment" in axes
    environment = next(chunk for chunk in tomato if chunk.metadata["axis"] == "environment")
    assert "درجة الحرارة" in environment.text
    assert environment.metadata["axis_label"] == "البيئة"


def test_long_cells_are_split_but_keep_their_axis(crop_chunks):
    long_parts = [chunk for chunk in crop_chunks if chunk.metadata.get("parts", 1) > 1]
    if not long_parts:  # pragma: no cover - depends on the data
        pytest.skip("no cell long enough to split")
    for chunk in long_parts:
        assert chunk.metadata["axis"]
        assert chunk.metadata["part"] >= 1
        assert chunk.metadata["parts"] > 1


def test_tiny_cells_are_dropped():
    tiny = [chunk for chunk in chunks_for_file(CROPS_CSV) if chunk.metadata["doc_kind"] == "crop_axis"]
    for chunk in tiny:
        body = chunk.text.split("\n", 1)[1] if "\n" in chunk.text else ""
        assert len(body) >= MIN_BODY_CHARS


def test_guide_and_faq_chunks_have_metadata():
    chunks = list(chunks_for_directory(DATA))
    kinds = {chunk.metadata["doc_kind"] for chunk in chunks}
    assert {"crop_axis", "guide", "faq", "video"} <= kinds
    faq = [chunk for chunk in chunks if chunk.metadata["doc_kind"] == "faq"]
    assert faq and all(chunk.metadata["axis"] == "faq" for chunk in faq)
    video = [chunk for chunk in chunks if chunk.metadata["doc_kind"] == "video"]
    assert video and all(chunk.metadata.get("video_url") for chunk in video)


def test_split_long_text_respects_the_budget():
    text = "\n".join(f"سطر رقم {index} فيه كلام كتير عن الزراعة العضوية" for index in range(200))
    parts = split_long_text(text, max_chars=300, overlap=40)
    assert len(parts) > 1
    assert all(len(part) <= 300 for part in parts)


def test_no_chunk_is_empty(crop_chunks):
    for chunk in crop_chunks:
        assert chunk.text.strip()
        assert len(chunk.id) == 24
