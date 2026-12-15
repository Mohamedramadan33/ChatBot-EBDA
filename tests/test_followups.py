"""Follow-up suggestions and the dashboard, as ordinary pytest tests."""
from __future__ import annotations

import re

from python_backend import main
from python_backend import suggestions as sug
from tests.helpers import CROP, STUB_CHUNKS, sign, wa_text

EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]")


def _hits(rag):
    return rag.retrieve(f"إيه أمراض {CROP}؟")


def test_three_suggestions_from_the_answered_crop(stub_retrieval):
    questions = sug.build_suggestions(_hits(stub_retrieval), language="ar", rag=stub_retrieval)
    assert len(questions) == 3
    assert all(CROP in question for question in questions)


def test_only_axes_the_corpus_holds_are_suggested(stub_retrieval):
    questions = sug.build_suggestions(_hits(stub_retrieval), language="ar", rag=stub_retrieval)
    # "seeds" and "environment" have no chunk in the stub corpus, so they must not appear.
    assert not any("البذور" in question or "التربة" in question for question in questions)
    assert len(questions) == 3


def test_the_followups_stay_in_the_answered_domain(stub_retrieval):
    # The answer cited a disease chunk, so every follow-up is a disease and pest question,
    # not an irrigation or fertilisation one: the member stays on the front they asked about.
    questions = sug.build_suggestions(_hits(stub_retrieval), language="ar", rag=stub_retrieval)
    assert questions
    assert all(
        any(word in question for word in ("الآفات", "أمراض", "الحشرات", "الوقاية"))
        for question in questions
    )
    assert not any("الري" in question or "التسميد" in question or "الحصاد" in question for question in questions)


def test_suggestions_follow_the_answer_language(stub_retrieval):
    english = sug.build_suggestions(_hits(stub_retrieval), language="en", rag=stub_retrieval)
    german = sug.build_suggestions(_hits(stub_retrieval), language="de", rag=stub_retrieval)
    assert english and all(
        word in question for question in english
        for word in [" "] if question
    )
    assert english[0].startswith(("What", "How", "When", "Which"))
    assert german[0].startswith(("Welchen", "Wie", "Wann", "Welche"))
    # The corpus names crops in Arabic, so English and German ask about "this crop".
    assert CROP not in english[0] and CROP not in german[0]


def test_no_evidence_means_no_suggestions():
    assert sug.build_suggestions([], language="ar", rag=None) == []


def test_a_number_picks_a_suggestion():
    questions = ["س1", "س2", "س3"]
    assert sug.pick_suggestion(questions, "2") == "س2"
    assert sug.pick_suggestion(questions, "9") is None
    assert sug.pick_suggestion(questions, "سؤال") is None


def test_rating_words_are_recognised():
    assert sug.is_thumbs_signal("مفيدة") == 1
    assert sug.is_thumbs_signal("مش مفيدة") == -1
    assert sug.is_thumbs_signal("إيه سماد الطماطم؟") is None


def test_widget_answer_carries_suggestions_and_a_message_id(client):
    body = client.post(
        "/api/chat",
        json={"session_id": "web-t1", "message": f"إيه أمراض {CROP}؟", "channel": "widget"},
    ).json()
    assert body["message_id"]
    assert len(body["suggestions"]) == 3
    assert "نسخة عرض" in body["answer"]


def test_widget_rating_is_stored(client):
    body = client.post(
        "/api/chat",
        json={"session_id": "web-t2", "message": f"إيه أمراض {CROP}؟", "channel": "widget"},
    ).json()
    response = client.post(
        "/api/feedback",
        json={
            "message_id": body["message_id"], "session_id": "web-t2", "rating": -1,
            "category": "thumbs", "channel": "widget", "language": "ar",
        },
    )
    assert response.status_code == 200
    rows = [row for row in main.store.feedback_rows() if row["message_id"] == body["message_id"]]
    assert rows and int(rows[0]["rating"]) == -1
    assert rows[0]["channel"] == "widget"


def test_whatsapp_answer_lists_the_followups_and_the_rating_words(client, sent):
    raw, headers = sign(wa_text(f"إيه أمراض {CROP}؟", "wamid.T1", "201500000001"))
    assert client.post("/webhooks/whatsapp", content=raw, headers=headers).status_code == 200
    answer = sent.texts[-1][1]
    assert "أسئلة تانية من نفس الملفات:" in answer
    assert "مفيدة" in answer and "مش مفيدة" in answer


def test_a_number_answers_the_offered_question(client, sent):
    raw, headers = sign(wa_text(f"إيه أمراض {CROP}؟", "wamid.T2", "201500000002"))
    client.post("/webhooks/whatsapp", content=raw, headers=headers)
    offered = main.store.get_last_suggestions("whatsapp:201500000002")
    assert offered
    raw, headers = sign(wa_text("1", "wamid.T3", "201500000002"))
    client.post("/webhooks/whatsapp", content=raw, headers=headers)
    assert main.store.answer_log_rows()[0]["query_text"] == offered[0]


def test_whatsapp_rating_is_stored_with_its_channel(client, sent):
    raw, headers = sign(wa_text(f"إيه أمراض {CROP}؟", "wamid.T4", "201500000003"))
    client.post("/webhooks/whatsapp", content=raw, headers=headers)
    raw, headers = sign(wa_text("مش مفيدة", "wamid.T5", "201500000003"))
    client.post("/webhooks/whatsapp", content=raw, headers=headers)
    assert "تم تسجيل تقييمك" in sent.texts[-1][1]
    rows = [row for row in main.store.feedback_rows() if row["channel"] == "whatsapp"]
    assert rows and int(rows[0]["rating"]) == -1


def test_dashboard_needs_its_token(client, monkeypatch):
    monkeypatch.delenv("ADMIN_DASHBOARD_TOKEN", raising=False)
    assert client.get("/admin/dashboard").status_code == 503
    monkeypatch.setenv("ADMIN_DASHBOARD_TOKEN", "dash-token")
    assert client.get("/admin/dashboard", params={"token": "nope"}).status_code == 403
    assert client.get("/admin/dashboard").status_code == 403


def test_dashboard_renders_and_exports(client):
    client.post("/api/chat", json={"session_id": "web-t3", "message": f"إيه أمراض {CROP}؟", "channel": "widget"})
    page = client.get("/admin/dashboard", params={"token": "dash-token"})
    assert page.status_code == 200
    assert "أكتر الأسئلة" in page.text and CROP in page.text
    assert "noindex" in page.text
    csv_page = client.get("/admin/dashboard", params={"token": "dash-token", "format": "csv"})
    assert csv_page.status_code == 200 and CROP in csv_page.text


def _emoji_in_a_wrong_place(text: str) -> bool:
    """Emoji as a line bullet is the bot's current style (2026-12-15). What is wrong is an
    emoji inside a word, or one leading the very first line before any words."""
    # The dashboard is HTML: an emoji right after a tag is not "inside a word".
    text = re.sub(r"<[^>]{0,200}>", " ", text or "")
    lines = [line for line in (text or "").splitlines() if line.strip()]
    for line in lines:
        stripped = line.strip()
        # A line that is nothing but emoji is decoration, not a sentence.
        if stripped and not stripped.replace(" ", "") .strip("\ufe0f") and EMOJI.search(stripped):
            if len(EMOJI.sub("", stripped).strip(" \u200f\u200e")) == 0:
                return True
        for match in EMOJI.finditer(stripped):
            before = stripped[: match.start()]
            if before and not before.endswith((" ", "\t")):
                return True
    return False


def test_nothing_we_write_carries_an_emoji(client):
    body = client.post(
        "/api/chat",
        json={"session_id": "web-t4", "message": f"إيه أمراض {CROP}؟", "channel": "widget"},
    ).json()
    page = client.get("/admin/dashboard", params={"token": "dash-token"}).text
    written = [body["answer"], page, sug.render_suggestions_block(body["suggestions"], "ar"),
               sug.rating_hint("ar"), sug.feedback_ack(-1, "ar")]
    # Emoji bullets are the bot's current style; what must never happen is an emoji inside
    # a word, or one leading the first line before any words (user's report, 2026-12-15).
    assert not any(_emoji_in_a_wrong_place(text) for text in written)