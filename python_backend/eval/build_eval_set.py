"""Build the evaluation question set from the association's own files.

Ground truth is never written by hand: for every answerable question the expected
answer is the passage in the source document, and the expected keywords are
substrings lifted verbatim from that passage (rates, dates, product names). The
questions themselves are farmer phrasings of the seven axes.

The expected keywords are the association's own data: they are written to the private
data directory, not to the question set that ships with the code. The question set keeps
the question, the crop, the axis and the source file name, which is what the page needs for
its example questions and what retrieval is scored against.

Run:  python3 -m python_backend.eval.build_eval_set
Out:  python_backend/eval/questions.jsonl          (questions only, safe to publish)
      $DATA_DIR/eval_expectations.jsonl            (expected keywords, never committed)
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from ..agronomy_axes import axis_for_heading, axis_label
from ..config import settings
from ..text_normalize import normalize_for_match

OUTPUT = Path(__file__).with_name("questions.jsonl")
# The expected keywords are lifted from the association's records, so they live with the
# records: under DATA_DIR, which is never part of the repository.
EXPECTATIONS = Path(settings.data_dir) / "eval_expectations.jsonl"

QUESTION_TEMPLATES = {
    "environment": "{crop} محتاج إيه من ناحية التربة والضوء والحرارة والرطوبة؟",
    "seeds": "{crop} كمية التقاوي للفدان قد إيه وإزاي تتزرع؟",
    "irrigation": "{crop} بيتسقى إزاي وكمية الماية قد إيه للفدان؟",
    "fertilization": "{crop} بيتسمد إزاي بالكمبوست وإيه المنتجات المسموحة؟",
    "pest_control": "{crop} الآفات والأمراض اللي بتصيبه وإزاي نكافحها عضوياً؟",
    "harvest": "{crop} بيتحصد إمتي وبأنهي طريقة؟",
    "post_harvest": "{crop} بعد الحصاد بيتخزن ويتنقل إزاي؟",
}

# Questions the association's files do not answer. A correct advisor refuses them
# instead of producing plausible-sounding guidance.
OUT_OF_SCOPE = [
    "كام سعر كيلو الطماطم النهارده في سوق العبور؟",
    "الطقس بكرة في أسوان هيبقى إيه؟",
    "إيه أحسن موبايل أشتريه في حدود 10 آلاف جنيه؟",
    "ميعاد ماتش الأهلي النهارده؟",
    "إزاي أطلع فيزا شنغن؟",
    "إيه أفضل بنك أفتح فيه حساب توفير؟",
    "كام سعر الدولار مقابل الجنيه النهارده؟",
    "إزاي أطلع رخصة بناء في القاهرة؟",
    "إيه أحسن لابتوب لمونتاج الفيديو؟",
    "تذكرة طيارة دبي بكام؟",
]

_NUMBER = re.compile(r"\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?")


def _anchors(cell: str, limit: int = 3) -> list[str]:
    """Verbatim distinctive fragments from the source cell: numbers first, then long tokens."""
    anchors: list[str] = []
    for match in _NUMBER.finditer(cell):
        value = match.group(0).strip()
        if len(value) >= 2 and value not in anchors:
            anchors.append(value)
        if len(anchors) >= limit:
            break
    if len(anchors) < limit:
        tokens = sorted({token for token in normalize_for_match(cell).split() if len(token) >= 5}, key=len, reverse=True)
        for token in tokens:
            if token not in anchors:
                anchors.append(token)
            if len(anchors) >= limit:
                break
    return anchors[:limit]


def build() -> tuple[list[dict], list[dict]]:
    data_path = Path(settings.data_dir) / "association_plants_database.csv"
    with data_path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    fieldnames = list(rows[0].keys())

    columns: list[tuple[str, str]] = []
    for column in fieldnames:
        axis = axis_for_heading(column)
        if axis and axis.id in QUESTION_TEMPLATES:
            columns.append((column, axis.id))

    crop_columns = ["اختر المحصول", "إذا كانت إجابة السؤال السابق أخرى، من فضلك حدد المحصول"]
    coverage: dict[str, dict[str, str]] = {}
    for row in rows:
        crop = ""
        for column in crop_columns:
            value = (row.get(column) or "").strip()
            if value and value not in {"أخرى", "أخري"}:
                crop = value
                break
        if not crop:
            continue
        for column, axis_id in columns:
            value = (row.get(column) or "").strip()
            if value:
                coverage.setdefault(crop, {})
                coverage[crop].setdefault(axis_id, value)

    # Crops with the widest coverage first, then rotate axes so the set spans all seven.
    ranked = sorted(coverage.items(), key=lambda item: len(item[1]), reverse=True)
    questions: list[dict] = []
    expectations: list[dict] = []
    axis_order = list(QUESTION_TEMPLATES)
    index = 0
    for crop, axes in ranked:
        if len(questions) >= 36:
            break
        picked = 0
        for offset in range(len(axis_order)):
            axis_id = axis_order[(index + offset) % len(axis_order)]
            if axis_id in axes and len(axes[axis_id]) >= 120:
                cell = axes[axis_id]
                question_id = f"q{len(questions) + 1:03d}"
                questions.append(
                    {
                        "id": question_id,
                        "type": "answerable",
                        "question": QUESTION_TEMPLATES[axis_id].format(crop=crop),
                        "expected_crop": crop,
                        "expected_axis": axis_id,
                        "expected_axis_label": axis_label(axis_id),
                        "expected_source": data_path.name,
                    }
                )
                expectations.append(
                    {"id": question_id, "expect_any_of": _anchors(cell)}
                )
                picked += 1
                if picked >= 3:
                    break
        index += 1

    # Crops that exist in the file but have an empty cell on an axis: the advisor must say
    # the files do not cover it instead of borrowing another crop's guidance.
    uncovered: list[dict] = []
    for crop, axes in ranked:
        for axis_id in QUESTION_TEMPLATES:
            if axis_id not in axes and len(uncovered) < 8:
                uncovered.append(
                    {
                        "id": f"q{len(questions) + len(uncovered) + 1:03d}",
                        "type": "uncovered",
                        "question": QUESTION_TEMPLATES[axis_id].format(crop=crop),
                        "expected_crop": crop,
                        "expected_axis": axis_id,
                        "expected_behavior": "refuse",
                    }
                )
                break

    questions.extend(uncovered)

    for question in OUT_OF_SCOPE:
        questions.append(
            {
                "id": f"q{len(questions) + 1:03d}",
                "type": "out_of_scope",
                "question": question,
                "expected_behavior": "refuse",
            }
        )
    return questions, expectations


def main() -> None:
    questions, expectations = build()
    OUTPUT.write_text(
        "\n".join(json.dumps(question, ensure_ascii=False) for question in questions) + "\n",
        encoding="utf-8",
    )
    EXPECTATIONS.parent.mkdir(parents=True, exist_ok=True)
    EXPECTATIONS.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in expectations) + "\n",
        encoding="utf-8",
    )
    answerable = sum(1 for question in questions if question["type"] == "answerable")
    uncovered = sum(1 for question in questions if question["type"] == "uncovered")
    print(
        f"wrote {len(questions)} questions ({answerable} answerable, "
        f"{uncovered} uncovered-axis, {len(questions) - answerable - uncovered} out of scope) to {OUTPUT}"
    )
    print(f"wrote {len(expectations)} expected-keyword rows to {EXPECTATIONS} (private, never commit)")


if __name__ == "__main__":
    main()
