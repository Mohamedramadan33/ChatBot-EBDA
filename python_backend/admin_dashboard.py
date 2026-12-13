"""The association's page: what farmers ask, what the files could not answer, what got
marked down, and in which language.

Everything on it is computed from two tables the advisor writes on every turn: the answer
log (one row per answer, with the language, the channel and whether retrieval found
evidence) and the feedback table (thumbs up or down, with the question and the sources the
answer used). Nothing here calls a model, so the page is instant and free to load.

The page is read-only and guarded by a token. Its only job is to tell the association
which files to add next.
"""
from __future__ import annotations

import csv
import io
import re
from collections import Counter
from typing import Any

LANGUAGE_NAME = {"ar": "العربية", "en": "English", "de": "Deutsch"}
CHANNEL_NAME = {"widget": "الموقع", "whatsapp": "واتساب", "messenger": "ماسنجر"}

TEXT = {
    "ar": {
        "title": "لوحة متابعة المستشار الزراعي",
        "sub": "من أسئلة المزارعين الفعلية: أكتر الأسئلة، والأسئلة اللي الملفات ماغطتهاش، والإجابات اللي اتقيّمت بسلبية.",
        "answers": "إجابات مسجّلة",
        "sessions": "محادثات",
        "rated": "تقييمات",
        "up": "مفيدة",
        "down": "مش مفيدة",
        "no_evidence": "إجابات بدون دليل من الملفات",
        "top": "أكتر الأسئلة تكراراً",
        "missing": "أسئلة الملفات ماغطتهاش (أول ملفات محتاجة تتضاف)",
        "downvoted": "إجابات اتقيّمت بسلبية",
        "handoffs": "طلبات التحويل لشخص والحالات اللي اتحولت لمهندس",
        "escalated": "خارج السيطرة العضوية → مهندس",
        "asked": "طلب شخص",
        "escalations": "حالات اتحولت لمهندس",
        "crop": "المحصول / المحافظة",
        "trips": "إجابات اتوقفت عند الحد العضوي (ممنوع أي مدخل صناعي)",
        "banned": "المدخل اللي اتذكر",
        "handed": "اتحول",
        "logged": "اتسجل بس",
        "langs": "التوزيع حسب اللغة",
        "channels": "التوزيع حسب القناة",
        "count": "المرات",
        "question": "السؤال",
        "language": "اللغة",
        "channel": "القناة",
        "answer": "الإجابة",
        "sources": "المصادر",
        "when": "آخر مرة",
        "empty": "مفيش بيانات لسه.",
        "export": "تنزيل كل التقييمات CSV",
        "storage": "مكان التخزين",
        "caveat": "الملف ده على قرص الخدمة، والخدمة المجانية بتفقد القرص عند إعادة النشر. نزّل الـCSV قبل أي نشر جديد، أو اربط قاعدة بيانات مجانية لو عايز البيانات تعيش.",
        "token_missing": "لوحة المتابعة مقفولة: مفيش ADMIN_DASHBOARD_TOKEN متظبط على السيرفر.",
        "forbidden": "التوكن غلط.",
    },
    "en": {
        "title": "Farm advisor dashboard",
        "sub": "From real farmer questions: what is asked most, what the files could not answer, and which answers were marked down.",
        "answers": "answers logged",
        "sessions": "conversations",
        "rated": "ratings",
        "up": "helpful",
        "down": "not helpful",
        "no_evidence": "answers with no evidence from the files",
        "top": "Most asked questions",
        "missing": "Questions the files do not cover (the next files to add)",
        "downvoted": "Answers marked down",
        "handoffs": "Requests for a person, and cases escalated to an engineer",
        "escalated": "Beyond organic control → engineer",
        "asked": "Asked for a person",
        "escalations": "cases escalated to an engineer",
        "crop": "crop / governorate",
        "trips": "Answers stopped at the organic ceiling (no synthetic input allowed)",
        "banned": "Synthetic input named",
        "handed": "Passed on",
        "logged": "Logged only",
        "langs": "Split by language",
        "channels": "Split by channel",
        "count": "times",
        "question": "Question",
        "language": "Language",
        "channel": "Channel",
        "answer": "Answer",
        "sources": "Sources",
        "when": "Last seen",
        "empty": "No data yet.",
        "export": "Download all ratings as CSV",
        "storage": "Storage",
        "caveat": "This file lives on the service disk, and the free tier loses that disk on redeploy. Download the CSV before a redeploy, or connect a free database if the data has to outlive it.",
        "token_missing": "Dashboard is off: ADMIN_DASHBOARD_TOKEN is not set on the server.",
        "forbidden": "Wrong token.",
    },
}

_WS = re.compile(r"\s+")


def normalize_question(text: str | None) -> str:
    """Group the same question asked in different shapes: spacing and trailing marks only."""
    value = _WS.sub(" ", (text or "").strip())
    return value.strip(" .!?؟،,")


def aggregate(
    answers: list[dict[str, Any]],
    feedback: list[dict[str, Any]],
    handoffs: list[dict[str, Any]] | None = None,
    limit: int = 15,
) -> dict[str, Any]:
    """Everything the page shows, computed from the two tables."""
    sessions = {row.get("session_id") for row in answers if row.get("session_id")}
    up = sum(1 for row in feedback if int(row.get("rating") or 0) > 0)
    down = sum(1 for row in feedback if int(row.get("rating") or 0) < 0)

    asked: Counter[str] = Counter()
    last_seen: dict[str, str] = {}
    no_evidence: Counter[str] = Counter()
    for row in answers:
        question = normalize_question(row.get("query_text"))
        if not question:
            continue
        asked[question] += 1
        created = str(row.get("created_at") or "")
        if created > last_seen.get(question, ""):
            last_seen[question] = created
        if not int(row.get("has_evidence") or 0):
            no_evidence[question] += 1

    downvoted = [
        {
            "question": normalize_question(row.get("query_text")) or "(no question text)",
            "answer": (row.get("assistant_text") or "").strip(),
            "sources": (row.get("retrieved_chunks_json") or "").strip(),
            "language": row.get("language") or "",
            "channel": row.get("channel") or "",
            "created_at": row.get("created_at") or "",
        }
        for row in feedback
        if int(row.get("rating") or 0) < 0
    ]
    downvoted.sort(key=lambda item: item["created_at"], reverse=True)

    return {
        "answers": len(answers),
        "sessions": len(sessions),
        "ratings": len(feedback),
        "up": up,
        "down": down,
        "no_evidence": sum(1 for row in answers if not int(row.get("has_evidence") or 0)),
        "top_questions": [
            {"question": question, "count": count, "last_seen": last_seen.get(question, "")}
            for question, count in asked.most_common(limit)
        ],
        "missing_questions": [
            {"question": question, "count": count, "last_seen": last_seen.get(question, "")}
            for question, count in no_evidence.most_common(limit)
        ],
        "downvoted": downvoted[:limit],
        "handoffs": [
            {
                "question": row.get("question") or "",
                "channel": row.get("channel") or "",
                "language": row.get("language") or "",
                "passed_on": bool(int(row.get("passed_on") or 0)),
                "reason": row.get("reason") or "",
                "crop": row.get("crop") or "",
                "governorate": row.get("governorate") or "",
                "created_at": row.get("created_at") or "",
            }
            for row in (handoffs or [])[:limit]
        ],
        "escalations": sum(
            1 for row in (handoffs or [])
            if str(row.get("reason") or "") == "beyond_organic_control"
        ),
        "handoff_requests": sum(
            1 for row in (handoffs or []) if str(row.get("reason") or "") != "beyond_organic_control"
        ),
        "by_language": Counter(row.get("language") or "?" for row in answers).most_common(),
        "by_channel": Counter(row.get("channel") or "?" for row in answers).most_common(),
    }


def _esc(value: Any) -> str:
    text = "" if value is None else str(value)
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _when(value: str) -> str:
    """An ISO timestamp, shown as a readable date and time instead of the raw string."""
    return (value or "").replace("T", " ").replace("Z", "")[:16]


def _share(count: int, total: int) -> str:
    if not total:
        return "0%"
    return f"{round(count * 100 / total)}%"


def _sources_summary(raw: str) -> str:
    """A short, readable list of the sources an answer cited, from its stored JSON."""
    import json

    try:
        chunks = json.loads(raw or "[]")
    except Exception:
        return ""
    seen: list[str] = []
    for chunk in chunks if isinstance(chunks, list) else []:
        if not isinstance(chunk, dict):
            continue
        parts = [chunk.get("crop"), chunk.get("axis_label") or chunk.get("axis"), chunk.get("source")]
        label = " · ".join(str(part) for part in parts if part)
        if label and label not in seen:
            seen.append(label)
        if len(seen) >= 3:
            break
    return " | ".join(seen)


def render_dashboard(snapshot: dict[str, Any], language: str = "ar", storage_path: str = "") -> str:
    """The page itself: no scripts, no external assets, readable on a phone."""
    lang = language if language in TEXT else "ar"
    t = TEXT[lang]
    direction = "rtl" if lang == "ar" else "ltr"
    total = snapshot.get("answers") or 0

    def table(headers: list[str], rows: list[list[Any]]) -> str:
        if not rows:
            return f'<p class="empty">{_esc(t["empty"])}</p>'
        head = "".join(f"<th>{_esc(cell)}</th>" for cell in headers)
        body = "".join(
            "<tr>" + "".join(f"<td>{_esc(cell)}</td>" for cell in row) + "</tr>" for row in rows
        )
        return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"

    top_rows = [
        [row["question"], row["count"], _when(row["last_seen"])]
        for row in snapshot.get("top_questions", [])
    ]
    missing_rows = [
        [row["question"], row["count"], _when(row["last_seen"])]
        for row in snapshot.get("missing_questions", [])
    ]
    down_rows = [
        [
            row["question"],
            row["answer"][:280] + ("…" if len(row["answer"]) > 280 else ""),
            _sources_summary(row["sources"]),
            LANGUAGE_NAME.get(row["language"], row["language"]),
            CHANNEL_NAME.get(row["channel"], row["channel"]),
            _when(row["created_at"]),
        ]
        for row in snapshot.get("downvoted", [])
    ]
    handoff_rows = [
        [
            row["question"][:280],
            t["escalated"] if str(row.get("reason") or "") == "beyond_organic_control" else t["asked"],
            " · ".join(
                part for part in (str(row.get("crop") or ""), str(row.get("governorate") or "")) if part
            ),
            CHANNEL_NAME.get(row["channel"], row["channel"]),
            LANGUAGE_NAME.get(row["language"], row["language"]),
            t["handed"] if row["passed_on"] else t["logged"],
            _when(row["created_at"]),
        ]
        for row in snapshot.get("handoffs", [])
    ]

    trip_rows = [
        [
            _when(str(row.get("at") or "")),
            LANGUAGE_NAME.get(str(row.get("language") or ""), str(row.get("language") or "")),
            ", ".join(
                str(item.get("label") or item.get("banned_id") or "")
                for item in (row.get("banned") or [])
            ),
            (str(row.get("original_answer") or ""))[:280],
        ]
        for row in snapshot.get("organic_trips", [])
    ]
    lang_rows = [
        [LANGUAGE_NAME.get(name, name), count, _share(count, total)]
        for name, count in snapshot.get("by_language", [])
    ]
    channel_rows = [
        [CHANNEL_NAME.get(name, name), count, _share(count, total)]
        for name, count in snapshot.get("by_channel", [])
    ]

    cards = "".join(
        f'<div class="card"><span>{_esc(label)}</span><b>{_esc(value)}</b></div>'
        for label, value in (
            (t["answers"], total),
            (t["sessions"], snapshot.get("sessions", 0)),
            (t["rated"], snapshot.get("ratings", 0)),
            (t["up"], snapshot.get("up", 0)),
            (t["down"], snapshot.get("down", 0)),
            (t["no_evidence"], snapshot.get("no_evidence", 0)),
            (t["escalations"], snapshot.get("escalations", 0)),
        )
    )

    return f"""<!doctype html>
<html lang="{lang}" dir="{direction}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>{_esc(t["title"])}</title>
<style>
:root {{ color-scheme: light; }}
body {{ margin: 0; padding: 24px; background: #f4f6f3; color: #1b1f1c;
  font-family: system-ui, -apple-system, "Segoe UI", Tahoma, sans-serif; line-height: 1.5; }}
h1 {{ font-size: 22px; margin: 0 0 6px; }}
h2 {{ font-size: 16px; margin: 28px 0 8px; }}
p.sub {{ margin: 0 0 18px; color: #4b5550; font-size: 13.5px; max-width: 70ch; }}
.cards {{ display: flex; flex-wrap: wrap; gap: 10px; }}
.card {{ background: #fff; border: 1px solid #dfe4dc; border-radius: 12px; padding: 10px 14px; min-width: 132px; }}
.card span {{ display: block; font-size: 11.5px; color: #5a655f; }}
.card b {{ display: block; font-size: 21px; margin-top: 2px; }}
table {{ width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #dfe4dc;
  border-radius: 12px; overflow: hidden; font-size: 13px; }}
th, td {{ text-align: start; padding: 8px 10px; border-bottom: 1px solid #eceee9; vertical-align: top; }}
th {{ background: #eef2ec; font-weight: 600; font-size: 12px; }}
tr:last-child td {{ border-bottom: 0; }}
p.empty {{ color: #5a655f; font-size: 13px; }}
footer {{ margin-top: 28px; color: #5a655f; font-size: 12px; max-width: 80ch; }}
a {{ color: #1f6f43; }}
code {{ background: #eef2ec; padding: 1px 5px; border-radius: 5px; font-size: 12px; }}
</style>
</head>
<body>
<h1>{_esc(t["title"])}</h1>
<p class="sub">{_esc(t["sub"])}</p>
<div class="cards">{cards}</div>

<h2>{_esc(t["top"])}</h2>
{table([t["question"], t["count"], t["when"]], top_rows)}

<h2>{_esc(t["missing"])}</h2>
{table([t["question"], t["count"], t["when"]], missing_rows)}

<h2>{_esc(t["downvoted"])}</h2>
{table([t["question"], t["answer"], t["sources"], "", "", t["when"]], down_rows)}

<h2>{_esc(t["handoffs"])}</h2>
{table([t["question"], "", t["crop"], t["channel"], t["language"], "", t["when"]], handoff_rows)}

<h2>{_esc(t["trips"])}</h2>
{table([t["when"], t["language"], t["banned"], t["answer"]], trip_rows)}

<h2>{_esc(t["langs"])}</h2>
{table(["", t["count"], "%"], lang_rows)}

<h2>{_esc(t["channels"])}</h2>
{table(["", t["count"], "%"], channel_rows)}

<footer>
<p><a href="?lang={lang}&amp;format=csv">{_esc(t["export"])}</a></p>
<p>{_esc(t["storage"])}: <code>{_esc(storage_path)}</code></p>
<p>{_esc(t["caveat"])}</p>
</footer>
</body>
</html>"""


def render_csv(answers: list[dict[str, Any]], feedback: list[dict[str, Any]]) -> str:
    """Every answer with its rating, in one file the association can open in Excel."""
    ratings = {row.get("message_id"): row for row in feedback}
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "created_at", "channel", "language", "question", "answer",
            "has_evidence", "rating", "comment", "sources",
        ]
    )
    for row in answers:
        rating = ratings.get(row.get("message_id")) or {}
        writer.writerow(
            [
                row.get("created_at", ""),
                row.get("channel", ""),
                row.get("language", ""),
                row.get("query_text", ""),
                (row.get("assistant_text") or "").replace("\n", " "),
                row.get("has_evidence", ""),
                rating.get("rating", ""),
                rating.get("comment", ""),
                _sources_summary(row.get("retrieved_chunks_json") or ""),
            ]
        )
    return buffer.getvalue()