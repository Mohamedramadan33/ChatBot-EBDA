"""Dialect phrasing, follow-ups, thanks and foreign-language questions.

Each case here was a wrong answer seen in a live run of the demo app.
"""
from __future__ import annotations

from python_backend.axis_intent import detect_axes
from python_backend.router import asks_about_joining, route_message


def test_spraying_is_pest_control_not_irrigation():
    assert detect_axes("الطماطم بترش بإيه للمن") == ["pest_control"]
    assert detect_axes("الطماطم عندها من، أرشها بإيه؟") == ["pest_control"]
    # Sprinkler irrigation still reads as irrigation.
    assert detect_axes("نظام الري بالرش")[0] == "irrigation"


def test_a_conjunction_does_not_hide_the_axis():
    assert detect_axes("وبتتسمد بإيه؟") == ["fertilization"]
    assert detect_axes("وبيتحصد امتى؟") == ["harvest"]


def test_irrigation_verbs_from_translated_questions():
    assert detect_axes("أروي المورينجا ازاي؟") == ["irrigation"]
    assert detect_axes("أسقي الطماطم كل قد إيه؟") == ["irrigation"]


def test_thanks_gets_its_own_route():
    for phrase in ("شكراً", "متشكر", "تسلم", "thanks"):
        assert route_message(phrase).kind == "thanks", phrase


def test_joining_questions_are_recognised_and_open_the_flow():
    # 15 Dec: the route used to stay "rag" (answered, then a hint). The user ordered a
    # joining request to open the registration flow, so the route is what changed.
    question = "إزاي أنضم للجمعية؟"
    assert route_message(question).kind == "registration"
    assert asks_about_joining(question)
    assert asks_about_joining("عايز أبقى عضو في الجمعية")
    assert not asks_about_joining("الطماطم بتتسقى إزاي")


def test_question_language():
    from python_backend.i18n import detect_language as _question_language

    assert _question_language("المورينجا بتتسقى إزاي؟") == "ar"
    assert _question_language("what is the best fertilizer for tomatoes?") == "en"
    assert _question_language("Wie bewässere ich Moringa?") == "de"


def test_follow_up_inherits_the_last_crop(monkeypatch):
    from python_backend import main

    monkeypatch.setattr(main.rag_pipeline, "detect_crops", lambda text: ["مورينجا"] if "مورينجا" in text else [])
    main._last_crop.pop("t:follow", None)
    assert main._contextual_query("t:follow", "المورينجا بتتسقى إزاي") == "المورينجا بتتسقى إزاي"
    assert main._contextual_query("t:follow", "وبتتسمد بإيه؟") == "مورينجا وبتتسمد بإيه؟"
    # A message with no agronomic subject is not rewritten.
    assert main._contextual_query("t:follow", "سعر الدولار كام") == "سعر الدولار كام"


def test_every_fixed_message_exists_in_three_languages():
    from python_backend.i18n import LANGUAGES, MESSAGES

    for key, variants in MESSAGES.items():
        for language in LANGUAGES:
            assert variants.get(language, "").strip(), (key, language)


def test_language_detection_keeps_digits_neutral():
    from python_backend.i18n import detect_script_language as detect_language

    assert detect_language("01012345678") is None
    assert detect_language("5") is None
    assert detect_language("Danke") == "de"
    assert detect_language("register") == "en"


def test_registration_speaks_the_session_language(tmp_path):
    from python_backend.registration import RegistrationStore

    store = RegistrationStore(db_path=str(tmp_path / "reg.db"))
    assert "full name" in store.start("s-en", channel="widget", external_user_id="u", language="en")["reply"]
    reply = store.step("s-en", "Mohamed Ali", language="en")["reply"]
    assert "mobile" in reply.lower()
    assert "valid" in store.step("s-en", "123", language="en")["reply"]


def test_german_registration_command_and_association_questions():
    from python_backend.router import mentions_association

    assert route_message("Anmeldung").kind == "registration"
    assert asks_about_joining("How do I join the association?")
    assert asks_about_joining("Wie kann ich dem Verband beitreten?")
    assert mentions_association("الجمعية بتعمل إيه؟")
    assert mentions_association("What is EBDA?")
    assert not mentions_association("الطماطم بتتسقى إزاي")


def test_whatsapp_keeps_names_and_english_parentheses():
    from python_backend.persona import format_message_for_channel

    arabic = format_message_for_channel("الزراعة الحيوية (Biodynamic) بتمويل من (BMZ) وتنفيذ (bbw gGmbH)", "whatsapp")
    assert "Biodynamic" not in arabic and "BMZ" in arabic and "bbw gGmbH" in arabic
    english = format_message_for_channel("Land area in feddan (a number, e.g. 5 or 2.5).", "whatsapp")
    assert "(a number, e.g. 5 or 2.5)" in english


def test_single_german_words_are_german():
    from python_backend.i18n import detect_script_language as detect_language

    assert detect_language("Anmeldung") == "de"
    assert detect_language("abbrechen") == "de"


def test_every_flow_button_has_an_english_and_german_title():
    """Crawl the flow engine from the main menu: every Arabic button it can show has a
    translated title in flow_labels_i18n.json (a new button needs one added there)."""
    import re

    from python_backend.flow_engine import evaluate_flow_turn, get_language_menu_suggestions
    from python_backend.i18n import FLOW_LABELS

    queue = [({"mode": "idle", "language": "ar"}, label, 0) for label in get_language_menu_suggestions("ar")]
    seen, missing = set(), set()
    while queue:
        state, label, depth = queue.pop(0)
        key = (repr(sorted(state.items()))[:200], label)
        if key in seen or depth > 4:
            continue
        seen.add(key)
        if re.search(r"[\u0600-\u06FF]", label) and label not in FLOW_LABELS:
            missing.add(label)
        turn = evaluate_flow_turn(
            user_message=label, current_flow=dict(state), session_id="crawl", channel="whatsapp",
            registrations_count=0, has_prior_messages=True,
        )
        nxt = turn.get("next_flow_state") or {}
        if turn.get("kind") != "instant" or nxt.get("mode") == "register":
            continue
        queue.extend((nxt, reply, depth + 1) for reply in turn.get("quick_replies") or [])
    assert not missing, sorted(missing)[:10]


def test_buttons_keep_arabic_ids_and_get_translated_titles():
    import asyncio

    from python_backend.channels import dispatch_whatsapp_reply
    from python_backend.i18n import canonical_label, label_title

    assert label_title("القائمة الرئيسية", "de") == "Hauptmenü"
    assert canonical_label("Main menu") == "القائمة الرئيسية"
    preview = asyncio.run(
        dispatch_whatsapp_reply("201000000000", "x", ["القائمة الرئيسية", "أخرى (سؤال آخر)"], language="en")
    )
    buttons = preview["graph_payload"]["interactive"]["action"]["buttons"]
    assert buttons[0]["reply"]["id"] == "القائمة الرئيسية"
    assert buttons[0]["reply"]["title"] == "Main menu"


def test_video_topics_are_not_crops():
    """The video catalogue files videos under "الري" or "التربة"; those are subjects, and a
    question mentioning irrigation must not be scoped to a "crop" called الري."""
    from python_backend.rag_pipeline import NON_CROP_TOPICS
    from python_backend.text_normalize import strip_definite_article

    for topic in ("الري", "التربة", "المكافحة الحيوية"):
        assert strip_definite_article(topic) in NON_CROP_TOPICS


def test_salinity_words_name_an_axis():
    assert detect_axes("التربة المالحة أعالجها إزاي؟")
