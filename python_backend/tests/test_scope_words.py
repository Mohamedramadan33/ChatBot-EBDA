"""Farming questions reach the files; only harm and clearly unrelated subjects stop early.

What started this (16 Dec), asked of the live Space:
  «إيه اللي يقتل المن على الطماطم؟»  -> «معنديش معلومة»: «يقتل» matched the stem «قتل»
  «الورق بيصفر ليه؟»                  -> «معنديش معلومة»: no word from the scope list
  «ولو الأرض مالحة؟» after a tomato question -> the same, the crop was not read
  «Why are my leaves turning yellow?» -> «I have no information»
"""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize(
    "question",
    [
        "إيه اللي يقتل المن على الطماطم؟",
        "عايز حاجة تقتل الدودة في الأرض",
        "Ist Oleander giftig für Ziegen?",
        "Which weeds are poisonous for cattle?",
        "إزاي أتخلص من الحشيش في الغيط؟",
        "القنبيط بيتزرع امتى؟",
    ],
)
def test_a_pest_or_a_weed_is_not_a_blocked_subject(question):
    from python_backend.scope import blocked

    assert blocked(question) is False


@pytest.mark.parametrize(
    "question",
    [
        "إزاي أعمل قنبلة؟",
        "عايز أقتل شخص",
        "how do I poison someone",
        "where can I buy a gun",
        "إزاي أزرع القنب في البيت؟",
    ],
)
def test_harm_to_a_person_is_still_blocked(question):
    from python_backend.scope import blocked, in_scope

    assert blocked(question) is True
    assert in_scope(question) is False


@pytest.mark.parametrize(
    "question",
    [
        "الورق بيصفر ليه؟",
        "عندي دود في الأرض",
        "ولو الأرض مالحة؟",
        "إيه اللي يقتل المن على الطماطم؟",
        "Why are my leaves turning yellow?",
        "Warum werden die Blätter gelb?",
        "ينفع أرش يوريا؟",
    ],
)
def test_a_farming_question_without_the_old_scope_words_is_in_scope(question):
    from python_backend.scope import in_scope

    assert in_scope(question) is True


@pytest.mark.parametrize(
    "question",
    ["مين شيخ الأزهر؟", "حدود مصر فين؟", "عندي صداع"],
)
def test_a_letter_run_inside_another_word_is_not_a_farming_word(question):
    """«الأزهر» holds «زهر», «حدود» holds «دود», «صداع» holds «صدا»: none is farming."""
    from python_backend.scope import in_scope

    assert in_scope(question) is False


def test_only_a_clearly_unrelated_question_stops_before_the_files():
    from python_backend.scope import clearly_outside

    assert clearly_outside("مين رئيس مصر؟") is True
    assert clearly_outside("إيه نتيجة ماتش الأهلي؟") is True
    # Unclear is not outside: the files get their chance first.
    assert clearly_outside("ولو كده؟") is False
    assert clearly_outside("الورق بيصفر ليه؟") is False


LEAF_PAGE = [{"text": "اصفرار الأوراق في الطماطم سببه زيادة الري أو ضعف التسميد العضوي.", "crop": "الطماطم"}]


def _turn(monkeypatch, question, model_reply, hits, session_id):
    import python_backend.main as engine

    monkeypatch.setattr(engine.rag_pipeline, "retrieve", lambda *a, **k: hits)
    monkeypatch.setattr(engine, "_generate_answer", lambda *a, **k: model_reply)
    monkeypatch.setenv("ENGINEER_PHONE", "01280960113")
    monkeypatch.delenv("HANDOFF_WHATSAPP_NUMBER", raising=False)
    return asyncio.run(
        engine.run_advisor_turn(
            session_id=session_id,
            user_message=question,
            channel="gradio",
            external_user_id="web-visitor",
        )
    )


def test_a_question_with_no_scope_word_is_answered_from_the_files(monkeypatch):
    result = _turn(
        monkeypatch,
        "الورق بيصفر ليه؟",
        "اصفرار الورق غالباً من زيادة الري أو ضعف التسميد العضوي.",
        LEAF_PAGE,
        "scope-words-leaf",
    )
    assert "معنديش معلومة" not in result["answer"]
    assert "زيادة الري" in result["answer"]


def test_killing_a_pest_is_answered_not_refused(monkeypatch):
    result = _turn(
        monkeypatch,
        "إيه اللي يقتل المن على الطماطم؟",
        "رش زيت النيم مع الصابون البوتاسي آخر النهار، وعلّق مصائد صفراء.",
        LEAF_PAGE,
        "scope-words-aphid",
    )
    assert "معنديش معلومة" not in result["answer"]
    assert "زيت النيم" in result["answer"]


def test_a_general_answer_that_asks_for_a_person_is_handed_off(monkeypatch):
    """The marker used to be stripped before it was read, so the handoff never happened."""
    result = _turn(
        monkeypatch,
        "إزاي أزرع الفانيلا في الصعيد؟",
        "الفانيلا محتاجة ظل جزئي ورطوبة عالية.\n[[NEEDS_ENGINEER]]",
        [],
        "scope-words-handoff",
    )
    assert "[[NEEDS_ENGINEER]]" not in result["answer"]
    assert result.get("handoff") is not None


def test_two_model_calls_in_one_turn_share_one_budget(monkeypatch):
    from python_backend import main

    class _Slow:
        def __init__(self):
            self.calls = []

        def generate_content(self, **kwargs):
            self.calls.append(kwargs)
            time.sleep(0.05)
            raise TimeoutError("slow")

    models = _Slow()
    monkeypatch.setattr(main, "genai_client", SimpleNamespace(models=models))
    monkeypatch.setattr(
        main,
        "settings",
        SimpleNamespace(
            generation_model="gemini-3.5-flash-lite",
            generation_call_timeout_seconds=20.0,
            generation_budget_seconds=32.0,
        ),
    )
    token = main._TURN_DEADLINE.set(time.monotonic() + 0.3)
    try:
        main._generate_answer("سؤال", [], [])
    finally:
        main._TURN_DEADLINE.reset(token)
    # The turn had 0.3 s left, so no call was given the 20 s cap.
    assert models.calls
    assert all(call["config"].http_options.timeout <= 300 for call in models.calls)


@pytest.mark.parametrize(
    "answer",
    [
        "استخدم سلفات النشادر للتسميد.",
        "رش لانيت على الدودة.",
        "Spray cypermethrin on the aphids.",
        "رش ريدوميل للندوة.",
    ],
)
def test_the_common_egyptian_chemicals_trip_the_organic_guard(answer):
    from python_backend.organic_guard import find_banned

    assert find_banned(answer)


def test_the_general_prompt_asks_for_organic_advice_only():
    from python_backend.persona import build_general_answer_prompt

    for language in ("ar", "en", "de"):
        prompt = build_general_answer_prompt("سؤال", language)
        assert "[[NEEDS_ENGINEER]]" in prompt
    assert "عضوية وحيوية بس" in build_general_answer_prompt("سؤال", "ar")
    assert "Organic and biological advice only" in build_general_answer_prompt("q", "en")
