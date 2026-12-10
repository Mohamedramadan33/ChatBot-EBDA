"""The language of a turn is the language of the question.

German is detected from its markers, not from a keyword list that misses the way people
actually ask: "Was kostet ein Kilo Tomaten heute auf dem Markt?" carries one marker in the
old list and was answered in English.
"""
from python_backend.i18n import detect_language

GERMAN = [
    "Was kostet ein Kilo Tomaten heute auf dem Markt?",
    "Wie oft soll ich im Sommer giessen?",
    "Was ist der Preis für Tomaten?",
    "Ich habe Flecken auf den Blättern, was kann ich machen?",
]

ENGLISH = [
    "What is the price of a kilo of tomatoes at the market today?",
    "How often should I water tomatoes in summer?",
    "I have spots on the leaves, what can I do?",
    "Tell me the crop and what you are seeing in the field.",
]


def test_german_questions_are_german():
    for question in GERMAN:
        assert detect_language(question) == "de", question


def test_english_questions_stay_english():
    for question in ENGLISH:
        assert detect_language(question) == "en", question


def test_arabic_script_wins():
    assert detect_language("الطماطم بتتسقى إزاي في الصيف؟") == "ar"
