"""The four subject areas the association's files cover.

The bot is not a crop advisor with extra buttons. The association answers its members on
four fronts, and every one of them is a first-class topic with its own files:

* ``services``   - membership, subscription, fees, certificates, support;
* ``protection`` - diseases and pests of the crops;
* ``education``  - the how-to: what a farmer does step by step when a disease hits, how to
  apply a treatment properly, how to follow the field up afterwards;
* ``farming``    - the growing itself: environment, seed, irrigation, fertiliser, harvest,
  post-harvest.

Chunking tags every chunk with an axis. An axis belongs to exactly one domain, so the
domain of an answer is the domain of the chunks that produced it: a question about course
dates is answered from education chunks and followed up with education questions, and a
question about a tomato disease stays in protection. Nothing here decides whether a
question is answerable; that is the evidence gate's job.
"""
from __future__ import annotations

from typing import Any, Iterable

# Ordered by how a member meets the association: what it offers, what goes wrong in the
# field, what it teaches, and how to grow it.
DOMAIN_ORDER: tuple[str, ...] = ("services", "protection", "education", "farming")

DOMAIN_AXES: dict[str, tuple[str, ...]] = {
    "services": ("services",),
    "protection": ("pest_control",),
    "education": ("education",),
    "farming": (
        "environment",
        "seeds",
        "irrigation",
        "fertilization",
        "harvest",
        "post_harvest",
    ),
}

DOMAIN_LABELS: dict[str, dict[str, str]] = {
    "services": {
        "ar": "خدمات الجمعية",
        "en": "association services",
        "de": "Leistungen des Verbands",
    },
    "protection": {
        "ar": "الأمراض والآفات",
        "en": "diseases and pests",
        "de": "Krankheiten und Schädlinge",
    },
    "education": {
        "ar": "الإرشاد والتعليم",
        "en": "guidance and how-to",
        "de": "Anleitung und Beratung",
    },
    "farming": {
        "ar": "الزراعة",
        "en": "crop growing",
        "de": "Anbau",
    },
}

_AXIS_DOMAIN: dict[str, str] = {
    axis: domain for domain, axes in DOMAIN_AXES.items() for axis in axes
}


def domain_for_axis(axis_id: str | None) -> str | None:
    """The domain an axis belongs to, or None for an axis outside the four (general, faq)."""
    return _AXIS_DOMAIN.get((axis_id or "").strip())


def domains_of(axes: Iterable[str]) -> list[str]:
    """The distinct domains these axes touch, in the canonical order."""
    seen = {domain_for_axis(axis) for axis in axes}
    return [domain for domain in DOMAIN_ORDER if domain in seen]


def domain_for_hits(hits: list[dict[str, Any]] | None) -> str | None:
    """The domain that answered the question.

    Chunks come back ranked, so the top chunk counts for more than the fifth: a services
    answer that cites one irrigation record by way of comparison is still a services
    answer. Ties go to the better-ranked chunk.
    """
    scores: dict[str, float] = {}
    first_seen: dict[str, int] = {}
    for index, hit in enumerate(hits or []):
        domain = domain_for_axis((hit.get("axis") or "").strip())
        if domain is None:
            continue
        scores[domain] = scores.get(domain, 0.0) + 1.0 / (1.0 + index)
        first_seen.setdefault(domain, index)
    if not scores:
        return None
    return max(scores, key=lambda domain: (scores[domain], -first_seen[domain]))


def label(domain: str, language: str = "ar") -> str:
    """The domain's name in the answer's language, for prompts and reports."""
    labels = DOMAIN_LABELS.get(domain) or {}
    return labels.get(language) or labels.get("ar") or domain


def describe(language: str = "ar") -> str:
    """All four domains in one line, for the answer prompt."""
    return " / ".join(label(domain, language) for domain in DOMAIN_ORDER)
