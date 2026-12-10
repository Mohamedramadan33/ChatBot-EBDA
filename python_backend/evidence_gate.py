"""Decide whether a question is answerable from the association's files at all.

Retrieval always returns *something* for a question that names a crop, which is why the
old pipeline answered "what is the price of a kilo of tomatoes" from a tomato record.
Two cheap signals separate the two cases before any retrieval happens:

* axis vocabulary - the question talks about soil, irrigation, fertiliser, pests,
  harvest, membership, course dates and so on, i.e. a subject the files actually cover
  (four domains: association services, diseases and pests, education and training, and
  the growing itself);
* vocabulary coverage - the share of the question's words (IDF-weighted) that appear
  anywhere in the files.

A question with axis vocabulary is in domain. A question without it has to overlap the
files heavily to count. Everything else is declined, and the answer layer says plainly
that the files do not cover it.
"""
from __future__ import annotations

from dataclasses import dataclass

from .axis_intent import detect_axes

# Below this, the question shares almost nothing with the corpus.
HARD_COVERAGE_FLOOR = 0.12
# Without any axis vocabulary, the question needs this much overlap to be answerable.
TOPICLESS_COVERAGE_FLOOR = 0.60


@dataclass(frozen=True)
class GateDecision:
    answerable: bool
    reason: str
    axes: list[str]
    coverage: float


def check(
    query: str,
    coverage: float,
    axes: list[str] | None = None,
    crops: list[str] | None = None,
) -> GateDecision:
    """A named crop plus a subject the files cover is in domain. Neither alone is enough.

    "القمح بيتحصد إمتي" names a crop and an axis, so it is answerable even though the
    dialect verb is absent from the files. "كام سعر كيلو الطماطم" names a crop but no
    subject the files cover, and shares too little of the files' vocabulary to be answered.

    A question with no crop at all is answerable when it uses a subject the files cover:
    "مواعيد الدورات التدريبية إمتي" is an education question, and it is not pushed
    through crop vocabulary it never used.
    """
    axes = detect_axes(query) if axes is None else axes
    crops = crops or []
    if crops and axes:
        return GateDecision(True, "named crop and a subject the files cover", axes, coverage)
    if coverage < HARD_COVERAGE_FLOOR:
        return GateDecision(False, "no shared vocabulary with the files", axes, coverage)
    if not axes and coverage < TOPICLESS_COVERAGE_FLOOR:
        return GateDecision(False, "no subject the files cover in the question", axes, coverage)
    return GateDecision(True, "in domain", axes, coverage)

