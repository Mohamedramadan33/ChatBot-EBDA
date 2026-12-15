"""The guard that keeps the association's figures out of the repository.

It is the reference for every future commit, so the two things that make it usable are
tested here: it finds a figure, and an exemption only covers the exact line it names.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location(
    "check_no_private_data", ROOT / "python_backend" / "scripts" / "check_no_private_data.py"
)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)


def test_a_figure_in_a_tracked_file_is_reported(tmp_path):
    sample = tmp_path / "guide.py"
    sample.write_text('GUIDE = "أضف 15 م³ كمبوست للفدان"\n', encoding="utf-8")
    problems = guard.check_contents([str(sample)])
    assert problems and "م³" in problems[0]
    assert "guide.py:1" in problems[0]


def test_a_price_written_as_abbreviation_is_reported(tmp_path):
    # The reason the check was widened: costs are written "ج.م", not "جنيه".
    sample = tmp_path / "guide.py"
    sample.write_text('COST = "تأسيس 18,000 ج.م/فدان"\n', encoding="utf-8")
    problems = guard.check_contents([str(sample)])
    assert problems and "ج.م" in problems[0]


def test_an_exemption_covers_its_own_line_only(tmp_path, monkeypatch):
    sample = tmp_path / "guide.py"
    sample.write_text('TERMS = ("جنيه", "ج.م")\nFIGURES = "15 م³ كمبوست"\n', encoding="utf-8")
    monkeypatch.setattr(
        guard,
        "EXEMPTIONS",
        (
            {
                "path": str(sample),
                "line": 1,
                "snippet": 'TERMS = ("جنيه", "ج.م")',
                "reason": "a detector, not a figure",
            },
        ),
    )
    problems = guard.check_contents([str(sample)])
    # Line 1 is exempt; line 2 still has a figure and is still reported.
    assert len(problems) == 1
    assert "guide.py:2" in problems[0]


def test_an_exemption_stops_applying_when_the_line_moves(tmp_path, monkeypatch):
    sample = tmp_path / "guide.py"
    sample.write_text('TERMS = ("جنيه", "ج.م")\n', encoding="utf-8")
    monkeypatch.setattr(
        guard,
        "EXEMPTIONS",
        (
            {
                "path": str(sample),
                "line": 7,
                "snippet": 'TERMS = ("جنيه", "ج.م")',
                "reason": "a detector, not a figure",
            },
        ),
    )
    # The exemption names line 7 and the content sits on line 1: it must not hide anything.
    assert guard.check_contents([str(sample)])


def test_every_exemption_carries_a_reason_and_a_snippet():
    for exemption in guard.EXEMPTIONS:
        assert exemption["reason"], exemption
        assert exemption["snippet"], exemption
        assert exemption["path"] and exemption["line"], exemption
