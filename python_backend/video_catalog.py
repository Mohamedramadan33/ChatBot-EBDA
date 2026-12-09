"""The association's YouTube catalogue and the matcher that finds the right video.

225 videos, matched on topic and summary rather than title alone, so a question about
irrigation surfaces the irrigation video instead of the newest upload.
"""
from __future__ import annotations

import csv
import logging
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger("agripulse")
from .arabic_match import (
    levenshtein_distance,
    norm_eq,
    norm_has,
    norm_in,
    normalize_arabic_digits,
    normalize_arabic_for_match,
    strip_al_prefix,
)

VIDEO_TOPIC_SYNONYM_GROUPS: list[list[str]] = [
    ["مانجو", "مانجا"],
    ["بابونج", "كاموميل", "الكاموميل"],
    ["اقحوان", "كلانديولا", "الكلانديولا", "ماريجولد", "قطيفه"],
    ["حناء", "حنه", "الحنة"],
    ["ينسون", "يانسون", "اليانسون"],
    ["يوسفي", "يوستفندي", "يوسفندي", "مندرين"],
    ["تين شوكي", "التين الشوكي"],
    ["كربون", "شهادات الكربون", "الكربون والمناخ", "مناخ", "انبعاثات"],
    ["اجروفورست", "الاجروفورست", "غابات شجرية", "غابات", "تحميل اشجار", "اشجار خشبية"],
    ["سماد", "تسميد", "اسمدة", "الاسمدة والكمبوست", "كمبوست", "كومبوست", "فيرمي", "شاي الكمبوست", "بيوفيرت", "بايوفيرت", "مخصبات"],
    ["مكافحة", "المكافحة الحيوية", "افات", "حشرات", "امراض", "بياض", "ندوة", "اعفان", "من", "ذبابة", "عناكب", "توتا", "مفترس", "حشائش"],
    ["ري", "الري", "تنقيط", "غمر", "مقنن مائي", "عطش", "صرف"],
    ["تربة", "التربة", "ملوحة", "استصلاح", "قلوية", "خصوبة"],
    ["زراعة عضوية", "الزراعة العضوية", "زراعة حيوية", "ديميتر", "اقتصاد المحبة", "تحول للعضوي", "عضوي"],
    ["جمعية", "تعريفي بالجمعية", "عن الجمعية", "ebda"],
    ["ثروة حيوانية", "الثروة الحيوانية", "مواشي", "ابقار", "جاموس", "دواجن", "علف", "حظيرة", "البان"],
    ["حلقات تدريبية", "تدريب", "تدريبات", "توعية", "ندوة تدريبية"],
    ["شمر", "الشمر"],
    ["مورينجا", "المورينجا"],
    ["سمسم", "السمسم"],
    ["نعناع", "النعناع"],
    ["ريحان", "الريحان"],
    ["ثوم", "الثوم"],
    ["بصل", "البصل"],
    ["برتقال", "البرتقال", "موالح"],
    ["ليمون", "الليمون"],
    ["كركديه", "الكركديه"],
    ["بردقوش", "البردقوش"],
    ["زعتر", "الزعتر"],
]


def _vid_stem(word: str) -> str:
    return word[2:] if len(word) >= 4 and word.startswith("ال") else word


VIDEO_GENERIC_STOPWORDS: set[str] = {
    _vid_stem(normalize_arabic_for_match(w))
    for w in (
        "في", "من", "علي", "على", "عن", "الي", "الى", "مع", "او", "و", "ثم", "ما", "هو", "هي",
        "هل", "كيف", "ازاي", "ايه", "عايز", "ممكن", "لو", "عندي", "بتاع", "محصول", "زراعة",
        "فدان", "للفدان", "ارض", "مشكلة", "علاج", "حل", "عضوي", "عضوية", "حيوي", "حيوية",
        "طرق", "طريقة", "شرح", "فيديو", "فيديوهات", "لينك", "رابط", "قناة", "الجمعية", "مصر",
        "اورجانيك", "انتاج", "مناسبة", "اهمية", "فوائد", "جديدة", "عامة", "نبات", "اشجار",
        "توصيات", "ارشادات", "دليل", "كامل", "اخرى", "سؤال", "موضوعات",
    )
}


def load_ebda_videos_db() -> list[dict[str, Any]]:
    # data/ sits beside python_backend/, not inside it
    base_dir = Path(__file__).resolve().parent.parent
    data_dir = base_dir / "data"
    candidates: list[Path] = []
    for p in (data_dir / "ebda_youtube_videos_rag.csv", base_dir / "ebda_youtube_videos_rag.csv"):
        if p.exists():
            candidates.append(p)
    if data_dir.exists():
        for p in sorted(data_dir.glob("*.csv")):
            if p.name != "association_plants_database.csv" and p not in candidates:
                candidates.append(p)

    seen_urls: set[str] = set()
    videos: list[dict[str, Any]] = []
    for csv_path in candidates:
        try:
            with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
                reader = csv.DictReader(fh)
                for idx, row in enumerate(reader, start=1):
                    url = (row.get("اللينك") or row.get("url") or row.get("link") or "").strip()
                    title = (row.get("عنوان الفيديو") or row.get("title") or "").strip()
                    if not url or "youtu" not in url.lower() or not title or url in seen_urls:
                        continue
                    seen_urls.add(url)
                    topic = (row.get("الموضوع / المحصول") or row.get("الموضوع") or "").strip()
                    summary = (row.get("بيتكلم عن ايه") or row.get("الوصف") or "").strip()
                    duration = (row.get("المدة") or "").strip()
                    playlist = (row.get("البلاي ليست على القناة") or "").strip()
                    views_digits = re.sub(r"[^\d]", "", (row.get("المشاهدات") or "0"))
                    videos.append(
                        {
                            "id": f"vid_{len(videos) + 1}",
                            "index": int(re.sub(r"[^\d]", "", row.get("م") or "") or idx),
                            "title": title,
                            "url": url,
                            "topic": topic,
                            "summary": summary,
                            "duration": duration,
                            "playlist": playlist,
                            "views": int(views_digits or "0"),
                            "topic_norm": normalize_arabic_for_match(topic),
                            "title_norm": normalize_arabic_for_match(title),
                            "summary_norm": normalize_arabic_for_match(f"{summary} {playlist}"),
                        }
                    )
        except Exception as exc:
            logger.warning("Video CSV load warning (%s): %s", csv_path, exc)
    logger.info("Loaded %d EBDA YouTube videos for RAG.", len(videos))
    return videos


EBDA_VIDEOS_DB = load_ebda_videos_db()


VIDEO_GENERAL_TOPIC_SET: set[str] = {
    _vid_stem(normalize_arabic_for_match(t))
    for t in (
        "حلقات تدريبية", "الزراعة العضوية", "المكافحة الحيوية", "الأسمدة والكمبوست",
        "شهادات الكربون", "الكربون والمناخ", "تعريفي بالجمعية", "الري", "التربة",
        "الثروة الحيوانية", "الأجروفورست",
    )
}

SUBTOPIC_SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("تسميد", "سماد", "اسمدة", "تغذية", "كمبوست", "كومبوست", "فيرمي", "بيوفيرت", "بايوفيرت", "شاي"),
    ("ري", "مياه", "تنقيط", "غمر", "مقنن"),
    ("مكافحة", "افات", "حشرات", "امراض", "حشائش", "بياض", "ندوة", "اعفان", "ذبابة", "من", "عناكب", "تربس", "جاسيد"),
    ("حصاد", "جمع", "تجفيف", "تقليم", "تصدير", "تخزين", "مشتل", "شتلات", "تجهيز", "جور", "مسافات"),
    ("ملوحة", "تربة", "تزهير", "عقد", "ثمار", "فوائد"),
)


def find_matching_ebda_videos(
    query: str,
    matched_plants: list[dict[str, Any]] | None = None,
    flow_state: dict[str, Any] | None = None,
    max_videos: int = 2,
) -> list[dict[str, Any]]:
    if not EBDA_VIDEOS_DB:
        return []
    matched_plants = matched_plants or []
    parts = [query or "", *[p.get("name", "") for p in matched_plants]]
    if flow_state and flow_state.get("selected_plant_name"):
        parts.append(str(flow_state["selected_plant_name"]))
    combined_norm = normalize_arabic_for_match(" ".join(parts))
    base_words = [w for w in combined_norm.split() if len(w) >= 2]

    meaningful_tokens: set[str] = set()
    expanded_phrases: set[str] = set()
    for w in base_words:
        st = _vid_stem(w)
        if len(st) >= 2 and st not in VIDEO_GENERIC_STOPWORDS:
            meaningful_tokens.add(st)

    base_stems = {_vid_stem(w) for w in base_words}
    combined_stripped = " ".join(_vid_stem(w) for w in base_words)
    for grp in VIDEO_TOPIC_SYNONYM_GROUPS:
        ngrp = [normalize_arabic_for_match(g) for g in grp]
        hit = any(
            ((g in combined_norm) or (" ".join(_vid_stem(x) for x in g.split()) in combined_stripped))
            if (" " in g)
            else (_vid_stem(g) in base_stems or (len(_vid_stem(g)) >= 5 and _vid_stem(g) in combined_norm))
            for g in ngrp
        )
        if hit:
            for ng in ngrp:
                expanded_phrases.add(ng)
                for w in ng.split():
                    st = _vid_stem(w)
                    if len(st) >= 2 and st not in VIDEO_GENERIC_STOPWORDS:
                        meaningful_tokens.add(st)

    if not meaningful_tokens and not expanded_phrases:
        return []

    subtopic_set: set[str] = set()
    for sg in SUBTOPIC_SYNONYM_GROUPS:
        norm_sg = [normalize_arabic_for_match(x) for x in sg]
        if any(_vid_stem(nx) in base_stems or (len(_vid_stem(nx)) >= 5 and _vid_stem(nx) in combined_norm) for nx in norm_sg):
            for nx in norm_sg:
                subtopic_set.add(_vid_stem(nx))

    plant_stems = [
        _vid_stem(normalize_arabic_for_match(p.get("name", "")))
        for p in matched_plants
        if p.get("name")
    ]
    if flow_state and flow_state.get("selected_plant_name"):
        psel = _vid_stem(normalize_arabic_for_match(str(flow_state["selected_plant_name"])))
        if len(psel) >= 2 and psel not in plant_stems:
            plant_stems.append(psel)

    scored: list[tuple[float, dict[str, Any]]] = []
    for vid in EBDA_VIDEOS_DB:
        score = 0.0
        topic_norm = vid["topic_norm"]
        topic_stem = _vid_stem(topic_norm)
        topic_words = [_vid_stem(w) for w in topic_norm.split()]
        is_generic_cat = topic_stem in VIDEO_GENERAL_TOPIC_SET
        title_norm = vid["title_norm"]
        summary_norm = vid["summary_norm"]
        title_words = [_vid_stem(w) for w in title_norm.split()]
        summary_words = [_vid_stem(w) for w in summary_norm.split()]

        for phr in expanded_phrases:
            p_stem = _vid_stem(phr)
            if topic_norm == phr or topic_stem == p_stem:
                score += 38 if is_generic_cat else 72
                break
            if len(phr) >= 5 and (phr in topic_norm or topic_norm in phr):
                score += 26 if is_generic_cat else 52
                break

        for ps in plant_stems:
            if len(ps) < 2:
                continue
            if topic_stem == ps or ps in topic_words:
                score += 56
            elif ps in title_words or (len(ps) >= 5 and ps in title_norm):
                score += 28

        for tok in meaningful_tokens:
            if topic_stem == tok or tok in topic_words:
                score += 16 if is_generic_cat else 34
            elif len(tok) >= 5 and tok in topic_norm:
                score += 10 if is_generic_cat else 20
            if tok in title_words or (len(tok) >= 5 and tok in title_norm):
                score += 14
            elif tok in summary_words or (len(tok) >= 5 and tok in summary_norm):
                score += 7

        matched_sub = False
        for sub in subtopic_set:
            if sub in title_words or (len(sub) >= 5 and sub in title_norm):
                score += 24
                matched_sub = True
                break
        if not matched_sub:
            for sub in subtopic_set:
                if sub in summary_words or (len(sub) >= 5 and sub in summary_norm):
                    score += 12
                    break

        if score > 0 and vid["views"] > 0:
            score += min(1.5, vid["views"] / 2000.0)
        scored.append((score, vid))

    min_score = 18.0 if plant_stems else 22.0
    scored.sort(key=lambda item: item[0], reverse=True)
    return [v for s, v in scored if s >= min_score][:max_videos]


def format_ebda_videos_block(videos: list[dict[str, Any]], lang: str = "ar") -> str:
    if not videos:
        return ""
    heading = (
        "🎥 **Recommended EBDA Video Guides (Arabic):**"
        if lang == "en"
        else "🎥 **Empfohlene EBDA-Lernvideos (Arabisch):**"
        if lang == "de"
        else "🎥 **فيديوهات إرشادية من قناة الجمعية (EBDA):**"
    )
    lines = []
    for v in videos:
        dur = f" ({v['duration']})" if v.get("duration") else ""
        lines.append(f"- 🎬 [{v['title']}]({v['url']}){dur}")
    return heading + "\n" + "\n".join(lines)
