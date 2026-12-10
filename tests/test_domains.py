"""The four domains, as ordinary pytest tests.

The bot answers on four fronts (services, diseases and pests, guidance and how-to, the
growing itself). A question on one front is answered and followed up on that same front, the
association-level records are not pushed through crop vocabulary, and the demo records cover
the two fronts the association's crop files do not.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from python_backend import suggestions as sug
from python_backend.agronomy_axes import axis_for_heading
from python_backend.axis_intent import detect_axes
from python_backend.demo_data import demo_source_dir, seed
from python_backend.domains import DOMAIN_AXES, domain_for_axis, domain_for_hits
from python_backend.evidence_gate import check as check_gate

CROP = "الطماطم"

SERVICES_HITS = [
    {"crop": "", "axis": "services", "axis_label": "خدمات الجمعية", "source": "demo_services_ar.md",
     "section": "العضوية", "text": "العضوية السنوية: [قيمة تجريبية] جنيه للفدان، والتجديد قبل نهاية السنة."},
]
EDUCATION_HITS = [
    {"crop": "", "axis": "education", "axis_label": "الإرشاد والتعليم", "source": "demo_education_ar.md",
     "section": "خطوات", "text": "شيل الأجزاء المصابة في كيس مقفول وسجل الإصابة في دفتر الحقل."},
]
FARMING_HITS = [
    {"crop": CROP, "axis": "irrigation", "axis_label": "الري", "source": "tomato.csv",
     "section": "الري", "text": "الطماطم تحتاج ري منتظم بالتنقيط."},
]

DOMAIN_CHUNKS: list[dict[str, Any]] = [
    {"chunk_id": "s1", "crop": "", "axis": "services", "axis_label": "خدمات الجمعية",
     "source": "demo_services_ar.md", "section": "العضوية", "text": "شروط العضوية والاشتراك في الجمعية."},
    {"chunk_id": "s2", "crop": "", "axis": "services", "axis_label": "خدمات الجمعية",
     "source": "demo_services_ar.md", "section": "الرسوم", "text": "رسوم الاشتراك السنوي وقيمة التجديد."},
    {"chunk_id": "e1", "crop": "", "axis": "education", "axis_label": "الإرشاد والتعليم",
     "source": "demo_education_ar.md", "section": "خطوات", "text": "خطوات التعامل مع المرض أول ما يظهر في الحقل."},
    {"chunk_id": "e2", "crop": "", "axis": "education", "axis_label": "الإرشاد والتعليم",
     "source": "demo_education_ar.md", "section": "متابعة", "text": "متابعة الحقل بعد العلاج وتسجيل النتيجة."},
    {"chunk_id": "f1", "crop": CROP, "axis": "irrigation", "axis_label": "الري",
     "source": "tomato.csv", "section": "الري", "text": "الطماطم تحتاج ري منتظم بالتنقيط."},
    {"chunk_id": "f2", "crop": CROP, "axis": "harvest", "axis_label": "الحصاد",
     "source": "tomato.csv", "section": "الحصاد", "text": "حصاد الطماطم بعد 70-90 يوم."},
]


class DomainLexical:
    def query_coverage(self, query: str) -> float:  # noqa: ARG002
        return 0.9

    def search(self, query: str, top_k: int = 8):  # noqa: ARG002
        return []


class DomainRag:
    """A corpus with all four fronts, so a suggestion either comes from one or fails."""

    chunks = DOMAIN_CHUNKS
    lexical = DomainLexical()

    def detect_crops(self, query: str) -> list[str]:
        return [CROP] if CROP in (query or "") else []


def test_every_axis_belongs_to_exactly_one_domain():
    seen = [axis for axes in DOMAIN_AXES.values() for axis in axes]
    assert len(seen) == len(set(seen))
    assert domain_for_axis("pest_control") == "protection"
    assert domain_for_axis("services") == "services"
    assert domain_for_axis("education") == "education"
    assert domain_for_axis("irrigation") == "farming"
    assert domain_for_axis("general") is None


def test_the_answered_domain_is_the_domain_of_the_top_chunk():
    assert domain_for_hits(SERVICES_HITS) == "services"
    assert domain_for_hits(EDUCATION_HITS) == "education"
    assert domain_for_hits(FARMING_HITS) == "farming"
    assert domain_for_hits([]) is None


def test_a_services_question_is_recognised_as_services():
    assert detect_axes("إيه شروط العضوية في الجمعية؟")[0] == "services"


def test_a_how_to_question_is_recognised_as_guidance():
    assert detect_axes("خطوات التعامل مع المرض أول ما يظهر في الحقل")[0] == "education"


def test_a_services_question_passes_the_gate_without_a_crop():
    decision = check_gate("إيه شروط العضوية في الجمعية؟", 0.4)
    assert decision.answerable is True
    assert "services" in decision.axes


def test_services_followups_stay_on_services_and_name_no_crop():
    questions = sug.build_suggestions(SERVICES_HITS, language="ar", rag=DomainRag())
    assert questions
    assert all(CROP not in question for question in questions)
    assert all(
        any(word in question for word in ("العضوية", "الاشتراك", "الخدمات", "خدمة الأعضاء"))
        for question in questions
    )
    # No agronomic axis leaks into a services answer.
    assert not any("الري" in question or "التسميد" in question for question in questions)


def test_guidance_followups_stay_on_guidance():
    questions = sug.build_suggestions(EDUCATION_HITS, language="ar", rag=DomainRag())
    assert questions
    assert all(CROP not in question for question in questions)
    assert any("المرض" in question or "العلاج" in question or "الحقل" in question for question in questions)


def test_farming_followups_keep_the_crop():
    questions = sug.build_suggestions(FARMING_HITS, language="ar", rag=DomainRag())
    assert questions
    assert all(CROP in question for question in questions)


def test_followups_come_in_the_answer_language():
    english = sug.build_suggestions(SERVICES_HITS, language="en", rag=DomainRag())
    german = sug.build_suggestions(EDUCATION_HITS, language="de", rag=DomainRag())
    assert english and all(" " in question for question in english)
    assert german and all(" " in question for question in german)


def test_the_demo_records_cover_services_and_guidance_in_three_languages():
    folder = demo_source_dir()
    files = sorted(folder.glob("demo_*.md"))
    assert len(files) == 6
    axes: dict[str, set[str]] = {}
    for path in files:
        headings = [
            line.lstrip("#").strip()
            for line in Path(path).read_text(encoding="utf-8").splitlines()
            if line.startswith("## ")
        ]
        found = {axis_for_heading(heading).id for heading in headings if axis_for_heading(heading)}
        axes[path.name] = found
        assert found, f"{path.name} has no heading the chunker can tag"
    assert all("services" in found for name, found in axes.items() if "services" in name)
    assert all("education" in found for name, found in axes.items() if "education" in name)


def test_the_demo_records_say_they_are_sample_data():
    for path in demo_source_dir().glob("demo_*.md"):
        text = path.read_text(encoding="utf-8")
        assert "تجريبية" in text or "sample" in text or "Beispiel" in text


def test_seeding_happens_only_when_the_data_dir_is_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_DATA", "1")
    empty = tmp_path / "data"
    result = seed(empty)
    assert result["seeded"] == 6
    assert len(list(empty.glob("demo_*.md"))) == 6

    real = tmp_path / "real"
    real.mkdir()
    (real / "association_plants_database.csv").write_text("crop,axis\n", encoding="utf-8")
    skipped = seed(real)
    assert skipped["seeded"] == 0
    assert skipped["reason"] == "real files present"
    assert not list(real.glob("demo_*.md"))


def test_seeding_can_be_switched_off(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_DATA", "0")
    assert seed(tmp_path / "off")["seeded"] == 0


@pytest.mark.parametrize("language", ["ar", "en", "de"])
def test_domain_labels_exist_in_every_language(language):
    from python_backend.domains import DOMAIN_ORDER, label

    for domain in DOMAIN_ORDER:
        assert label(domain, language)
