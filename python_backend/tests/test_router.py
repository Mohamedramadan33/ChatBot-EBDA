"""Routing: free text is the default; only explicit commands enter a flow."""
from __future__ import annotations

from python_backend.router import menu_text, route_message


def test_a_real_question_is_not_swallowed_by_the_flow():
    for question in (
        "الطماطم بيتسقى إزاي؟",
        "عندي مشكلة في ورق العنب",
        "إزاي أسجل في الجمعية؟",  # a question that mentions registration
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
