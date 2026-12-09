"""Session store: no fabricated farm profile, and history keeps its order."""
from __future__ import annotations

from python_backend.session_store import DEFAULT_FARM_CONTEXT, SessionAndFeedbackStore


def test_default_farm_context_is_empty():
    """The old default invented a farm ("مزرعة البركة - كفر الشيخ", 10 feddan) for everyone."""
    assert DEFAULT_FARM_CONTEXT == {}


def test_new_session_has_no_invented_facts(tmp_path):
    store = SessionAndFeedbackStore(db_path=str(tmp_path / "s.db"))
    session = store.get_or_create_session("s1")
    assert session["farm_context"] == {}


def test_farm_context_only_holds_what_was_stated(tmp_path):
    store = SessionAndFeedbackStore(db_path=str(tmp_path / "s2.db"))
    store.get_or_create_session("s1")
    session = store.update_farm_context("s1", {"region": "المنيا", "farm_size_ha": 3})
    assert session["farm_context"] == {"region": "المنيا", "farm_size_ha": 3}


def test_history_is_in_insertion_order(tmp_path):
    store = SessionAndFeedbackStore(db_path=str(tmp_path / "s3.db"))
    store.get_or_create_session("s1")
    for index in range(4):
        store.append_message("s1", "user", f"سؤال {index}")
        store.append_message("s1", "assistant", f"رد {index}")
    history = store.get_genai_history("s1", max_turns=4)
    texts = [part.text for content in history for part in content.parts]
    assert texts[:4] == ["سؤال 0", "رد 0", "سؤال 1", "رد 1"]
    assert texts[-1] == "رد 3"
