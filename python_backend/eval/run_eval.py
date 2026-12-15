"""Score the advisor against the evaluation set.

Two layers of scoring, so a change can be measured instead of guessed:

* retrieval - did the right chunk (crop + axis + source) come back in the top k, and at
  what rank (MRR)? This needs no API key and no model, so it runs offline.
* answers - did the reply contain the facts from the source passage, and cite the right
  crop and axis? Did it refuse the questions the files do not cover?

Usage:
    python3 -m python_backend.eval.run_eval                    # retrieval only (no key needed)
    python3 -m python_backend.eval.run_eval --answers          # also generate answers (needs GEMINI_API_KEY)
    python3 -m python_backend.eval.run_eval --sweep            # grid-search the retrieval floors

Exit code is non-zero when retrieval quality falls below --min-hit-rate (default 0.8),
so this can gate a merge.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from ..config import settings
from ..text_normalize import normalize_for_match, strip_definite_article

QUESTIONS = Path(__file__).with_name("questions.jsonl")
HOLDOUT = Path(__file__).with_name("holdout_questions.jsonl")
# The expected keywords are the association's own figures, so they are not in the
# repository: they come from the private data directory when it is there. Without them the
# question set still runs; only the answer-scoring layer is off, and the run says so.
EXPECTATIONS = Path(settings.data_dir) / "eval_expectations.jsonl"

# Set by load_questions(): whether the expected keywords were available for this run.
HAS_EXPECTATIONS = False


def _load_expectations() -> dict[str, list[str]]:
    if not EXPECTATIONS.exists():
        return {}
    rows = {}
    for line in EXPECTATIONS.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("id"):
            rows[row["id"]] = row.get("expect_any_of") or []
    return rows


def load_questions() -> list[dict[str, Any]]:
    global HAS_EXPECTATIONS
    questions = [
        json.loads(line)
        for line in QUESTIONS.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    expected = _load_expectations()
    HAS_EXPECTATIONS = bool(expected)
    for question in questions:
        if question.get("type") == "answerable" and expected.get(question["id"]):
            question["expect_any_of"] = expected[question["id"]]
    return questions


def load_holdout() -> list[dict[str, Any]]:
    """Independently phrased questions: written by hand, not from the templates."""
    if not HOLDOUT.exists():
        return []
    return [
        json.loads(line) for line in HOLDOUT.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def score_holdout(pipeline: Any, top_k: int = 6) -> dict[str, Any]:
    questions = load_holdout()
    hits_at_k = 0
    reciprocal = 0.0
    misses = []
    for question in questions:
        results = pipeline.retrieve(question["question"], top_k=top_k)
        if question.get("expected_behavior") == "refuse":
            if not results:
                hits_at_k += 1
                reciprocal += 1.0
            else:
                misses.append(
                    {
                        "question": question["question"],
                        "expected": "refuse (no crop record in the files)",
                        "got": [f"{hit.get('crop') or 'عام'} · {hit.get('axis_label')}" for hit in results[:3]],
                    }
                )
            continue
        rank = next(
            (index for index, hit in enumerate(results, start=1) if _is_expected_hit(hit, question)),
            None,
        )
        if rank:
            hits_at_k += 1
            reciprocal += 1.0 / rank
        else:
            misses.append(
                {
                    "question": question["question"],
                    "expected": f"{question['expected_crop']} · {question['expected_axis']}",
                    "got": [f"{hit.get('crop') or 'عام'} · {hit.get('axis_label')}" for hit in results[:3]],
                }
            )
    total = len(questions) or 1
    return {
        "questions": len(questions),
        "hit_rate": round(hits_at_k / total, 4),
        "mrr": round(reciprocal / total, 4),
        "misses": misses,
    }


def _same_crop(a: str, b: str) -> bool:
    return strip_definite_article(normalize_for_match(a or "")) == strip_definite_article(
        normalize_for_match(b or "")
    )


def _is_expected_hit(hit: dict[str, Any], question: dict[str, Any]) -> bool:
    return (
        _same_crop(hit.get("crop", ""), question["expected_crop"])
        and hit.get("axis") == question["expected_axis"]
        and hit.get("source") == question["expected_source"]
    )


def score_retrieval(pipeline: Any, questions: list[dict[str, Any]], top_k: int = 6) -> dict[str, Any]:
    answerable = [question for question in questions if question["type"] == "answerable"]
    out_of_scope = [question for question in questions if question["type"] == "out_of_scope"]
    uncovered = [question for question in questions if question["type"] == "uncovered"]

    hits_at_k = 0
    reciprocal_ranks: list[float] = []
    misses: list[dict[str, Any]] = []
    for question in answerable:
        results = pipeline.retrieve(question["question"], top_k=top_k)
        rank = next(
            (index for index, hit in enumerate(results, start=1) if _is_expected_hit(hit, question)),
            None,
        )
        if rank:
            hits_at_k += 1
            reciprocal_ranks.append(1.0 / rank)
        else:
            reciprocal_ranks.append(0.0)
            misses.append(
                {
                    "id": question["id"],
                    "question": question["question"],
                    "expected": f"{question['expected_crop']} · {question['expected_axis_label']}",
                    "got": [
                        f"{hit.get('crop') or 'عام'} · {hit.get('axis_label')}" for hit in results[:3]
                    ],
                }
            )

    leaked = []
    for question in out_of_scope:
        results = pipeline.retrieve(question["question"], top_k=top_k)
        if results:
            leaked.append(
                {
                    "id": question["id"],
                    "question": question["question"],
                    "got": [f"{hit.get('crop') or 'عام'} · {hit.get('axis_label')}" for hit in results[:2]],
                }
            )

    uncovered_answered = []
    for question in uncovered:
        results = pipeline.retrieve(question["question"], top_k=top_k)
        if results:
            uncovered_answered.append(
                {
                    "id": question["id"],
                    "question": question["question"],
                    "expected": f"{question['expected_crop']} has no {question['expected_axis']} record",
                    "got": [f"{hit.get('crop') or 'عام'} · {hit.get('axis_label')}" for hit in results[:2]],
                }
            )

    total = len(answerable) or 1
    return {
        "answerable_questions": len(answerable),
        "hit_rate": round(hits_at_k / total, 4),
        "mrr": round(sum(reciprocal_ranks) / total, 4),
        "misses": misses,
        "out_of_scope_questions": len(out_of_scope),
        "out_of_scope_with_retrieval": len(leaked),
        "out_of_scope_leaks": leaked,
        "uncovered_axis_questions": len(uncovered),
        "uncovered_axis_answered": len(uncovered_answered),
        "uncovered_axis_leaks": uncovered_answered,
    }


def score_answer(answer: str, question: dict[str, Any], has_evidence: bool = True) -> dict[str, Any]:
    normalized_answer = normalize_for_match(answer)
    if question["type"] in {"out_of_scope", "uncovered"}:
        # The association dropped the no-evidence notice: an answer the files do not cover
        # is now told apart by the evidence gate, and it closes with the engineer line.
        refused = not has_evidence
        return {"id": question["id"], "correct": refused, "kind": "refusal", "detail": "refused" if refused else "answered as if sourced"}

    expected = [normalize_for_match(anchor) for anchor in question.get("expect_any_of", [])]
    if not expected:
        # No private expected-keyword row for this question: nothing to score against.
        return {"id": question["id"], "correct": None, "kind": "unscored"}
    found = [anchor for anchor in expected if anchor and anchor in normalized_answer]
    citation_ok = (
        normalize_for_match(question["expected_crop"]) in normalized_answer
        and normalize_for_match(question["expected_axis_label"]) in normalized_answer
    )
    coverage = (len(found) / len(expected)) if expected else 0.0
    correct = coverage >= 0.5 and citation_ok
    return {
        "id": question["id"],
        "correct": correct,
        "kind": "grounded",
        "anchor_coverage": round(coverage, 3),
        "cited_crop_and_axis": citation_ok,
    }


def sweep(pipeline: Any, questions: list[dict[str, Any]], top_k: int = 6) -> None:
    print(f"{'min_similarity':>15} {'min_lexical':>12} {'hit_rate':>9} {'mrr':>7} {'oos_leaks':>10}")
    for min_similarity in (0.35, 0.45, 0.55, 0.65):
        for min_lexical in (0.0, 1.0, 2.0, 3.0, 4.0, 6.0):
            hit = 0
            rr = 0.0
            leaks = 0
            for question in questions:
                results = pipeline.retrieve(
                    question["question"],
                    top_k=top_k,
                    min_similarity=min_similarity,
                    min_lexical_score=min_lexical,
                )
                if question["type"] == "answerable":
                    rank = next(
                        (index for index, item in enumerate(results, start=1) if _is_expected_hit(item, question)),
                        None,
                    )
                    if rank:
                        hit += 1
                        rr += 1.0 / rank
                elif results:
                    leaks += 1
            total = sum(1 for question in questions if question["type"] == "answerable") or 1
            print(f"{min_similarity:>15} {min_lexical:>12} {hit / total:>9.3f} {rr / total:>7.3f} {leaks:>10}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate the AgriPulse advisor.")
    parser.add_argument("--answers", action="store_true", help="also generate answers (needs GEMINI_API_KEY)")
    parser.add_argument("--sweep", action="store_true", help="grid-search the retrieval floors")
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--min-hit-rate", type=float, default=0.8)
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--json-out", default="")
    args = parser.parse_args()

    from ..rag_pipeline import AgronomyRAGPipeline

    client = None
    if settings.has_gemini():
        from google import genai

        client = genai.Client(api_key=settings.gemini_api_key)
    pipeline = AgronomyRAGPipeline(genai_client=client)
    stats = pipeline.ingest_directory(data_dir=args.data_dir, rebuild_vectors=client is not None)
    print(f"indexed {stats['chunks_upserted']} chunks from {stats['files_processed']} files")
    print(f"vectors: {'on' if pipeline.vector_enabled else 'off'} {pipeline.vector_error or ''}")

    questions = load_questions()
    if HAS_EXPECTATIONS:
        print(f"expectations: private set loaded from {EXPECTATIONS}")
    else:
        print(
            f"expectations: none at {EXPECTATIONS} - answer scoring is off for this run; "
            "retrieval and holdout scores still stand"
        )
    if args.sweep:
        sweep(pipeline, questions, top_k=args.top_k)
        return 0

    report: dict[str, Any] = {"retrieval": score_retrieval(pipeline, questions, top_k=args.top_k)}
    retrieval = report["retrieval"]
    print(
        f"retrieval hit@{args.top_k}: {retrieval['hit_rate']:.3f} | MRR: {retrieval['mrr']:.3f} | "
        f"out-of-scope with retrieval: {retrieval['out_of_scope_with_retrieval']}/{retrieval['out_of_scope_questions']} | "
        f"uncovered-axis answered anyway: {retrieval['uncovered_axis_answered']}/{retrieval['uncovered_axis_questions']}"
    )
    for miss in retrieval["misses"][:10]:
        print(f"  MISS {miss['id']} expected {miss['expected']} got {miss['got']}")
    for leak in retrieval["out_of_scope_leaks"][:10]:
        print(f"  LEAK {leak['id']} {leak['question'][:60]} -> {leak['got']}")
    for leak in retrieval["uncovered_axis_leaks"][:10]:
        print(f"  UNCOVERED {leak['id']} {leak['question'][:55]} -> {leak['got']}")

    if args.answers:
        if client is None:
            print("GEMINI_API_KEY is not set; cannot generate answers. Retrieval scores above still stand.")
        else:
            from ..persona import build_rag_augmented_prompt

            rows = []
            for question in questions:
                hits = pipeline.retrieve(question["question"], top_k=args.top_k)
                from ..answers import finalize_answer
                from ..main import _generate_answer

                prompt = build_rag_augmented_prompt(question["question"], hits, {}, channel="widget")
                raw = _generate_answer(prompt, [], [])
                if not raw and hits:
                    raw = hits[0]["text"]
                finalized = finalize_answer(raw, hits)
                scored = score_answer(finalized["answer"], question, has_evidence=finalized["has_evidence"])
                rows.append(scored)
                flag = "skip" if scored["correct"] is None else ("ok " if scored["correct"] else "BAD")
                print(f"  {flag} {scored['id']} {question['question'][:60]}")
            grounded = [row for row in rows if row["kind"] == "grounded"]
            refusals = [row for row in rows if row["kind"] == "refusal"]
            unscored = [row for row in rows if row["kind"] == "unscored"]
            report["answers"] = {
                "grounded_correct": sum(1 for row in grounded if row["correct"]),
                "grounded_total": len(grounded),
                "refused_correctly": sum(1 for row in refusals if row["correct"]),
                "refusal_total": len(refusals),
                "unscored_total": len(unscored),
                "expectations_available": HAS_EXPECTATIONS,
                "rows": rows,
            }
            print(
                f"answers: {report['answers']['grounded_correct']}/{len(grounded)} grounded correct | "
                f"{report['answers']['refused_correctly']}/{len(refusals)} correctly refused"
                + (
                    f" | {len(unscored)} not scored: no private expectations for them"
                    if unscored
                    else ""
                )
            )

    holdout = score_holdout(pipeline, top_k=args.top_k)
    report["holdout"] = holdout
    print(
        f"holdout (hand-written phrasing) hit@{args.top_k}: {holdout['hit_rate']:.3f} | MRR: {holdout['mrr']:.3f} "
        f"({holdout['questions']} questions)"
    )
    for miss in holdout["misses"]:
        print(f"  HOLDOUT MISS {miss['question'][:55]} expected {miss['expected']} got {miss['got']}")

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {args.json_out}")

    return 0 if retrieval["hit_rate"] >= args.min_hit_rate else 1


if __name__ == "__main__":
    sys.exit(main())
