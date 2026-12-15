"""Routing: free text is the default; only explicit commands enter a flow."""
from __future__ import annotations

from python_backend.router import (
    REGISTRATION_HINT,
    asks_about_joining,
    menu_text,
    route_message,
    thanks_text,
)


def test_a_real_question_is_not_swallowed_by_the_flow():
    # 15 Dec: «إزاي أسجل في الجمعية؟» used to be listed here and is not any more. The user
    # ordered a joining request to open the registration flow instead of being answered and
    # then hinted at, so that message now routes to registration (see the test below).
    for question in (
        "الطماطم بيتسقى إزاي؟",
        "عندي مشكلة في ورق العنب",
        "التسجيل في الجمعية محتاج إيه من أوراق؟",
        "القائمة دي فيها إيه من محاصيل؟",
    ):
        assert route_message(question).kind == "rag", question


def test_explicit_navigation_phrases_are_navigation():
    for phrase in ("القائمة", "القائمة الرئيسية", "menu", "مساعدة"):
        assert route_message(phrase).kind == "navigation", phrase


def test_explicit_registration_phrases_start_registration():
    for phrase in ("تسجيل", "تسجيل في الجمعية", "register"):
        assert route_message(phrase).kind == "registration", phrase


def test_empty_message_goes_to_rag():
    assert route_message("").kind == "rag"
    assert route_message("   ").kind == "rag"


def test_menu_offers_free_text_first():
    text = menu_text()
    assert "سؤالك الزراعي" in text
    assert "تسجيل" in text


def test_thanks_get_a_courteous_reply_in_every_language():
    for phrase in ("شكرا جزيلا", "thanks", "Danke schön"):
        assert route_message(phrase).kind == "thanks", phrase
    assert "العفو" in thanks_text("ar")
    assert "welcome" in thanks_text("en")
    assert "Gern geschehen" in thanks_text("de")


def test_a_joining_question_opens_the_registration_flow():
    # 15 Dec: this used to assert "rag" — answered by retrieval with the hint underneath.
    # The user ordered the flow to open instead: a joining request is the start of a
    # registration, not a question to answer, in all three languages.
    for question in (
        "إزاي أنضم للجمعية؟",
        "How do I join the association?",
        "Wie kann ich dem Verein beitreten?",
        "عايز أسجل",
    ):
        assert route_message(question).kind == "registration", question
    # A farming question with no joining intent gets no registration hint.
    assert asks_about_joining("الطماطم بيتسقى إزاي؟") is False
    assert "تسجيل" in REGISTRATION_HINT
