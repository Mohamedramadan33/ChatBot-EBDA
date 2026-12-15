"""A busy minute at the provider is not an answer.

Google answered 503 UNAVAILABLE ("high demand") and then 504 DEADLINE_EXCEEDED on the two
fallback models while a farmer's question was in flight, and the turn settled for «مفيش
معلومة» even though the files had nothing to do with it. One more try fixes that; more than
one would stretch a slow turn, so there is exactly one retry to spend. (15 Dec)
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from python_backend import main


class _BusyProvider:
    """A model endpoint that fails the first time and answers the second."""

    def __init__(self, failures: int, message: str = "503 UNAVAILABLE. high demand") -> None:
        self.failures = failures
        self.message = message
        self.calls: list[str] = []

    def generate_content(self, **kwargs):
        self.calls.append(kwargs["model"])
        if len(self.calls) <= self.failures:
            raise RuntimeError(self.message)
        return SimpleNamespace(text="الطماطم تحتاج ري منتظم.")


@pytest.fixture(autouse=True)
def _fast_retry(monkeypatch):
    # The pause is real in production (1.5 s) and pointless in a test.
    monkeypatch.setattr(main, "GENERATION_RETRY_DELAY_SECONDS", 0.2)


def _wire(monkeypatch, provider):
    monkeypatch.setattr(main, "genai_client", SimpleNamespace(models=provider))
    monkeypatch.setattr(
        main,
        "settings",
        SimpleNamespace(
            generation_model="gemini-3.5-flash-lite",
            generation_call_timeout_seconds=20.0,
            generation_budget_seconds=32.0,
        ),
    )
    main.GENERATION_ERROR = None


def test_a_hiccup_gets_one_more_try(monkeypatch):
    provider = _BusyProvider(failures=1)
    _wire(monkeypatch, provider)

    assert main._generate_answer("الطماطم بتتسمد امتى؟", [], []) == "الطماطم تحتاج ري منتظم."
    assert len(provider.calls) == 2, "one failure, one retry"
    assert provider.calls[0] == provider.calls[1], "the same model is tried again"
    assert main.GENERATION_ERROR is None


def test_a_rejected_key_is_not_retried(monkeypatch):
    provider = _BusyProvider(failures=9, message="400 INVALID_ARGUMENT: API key not valid")
    _wire(monkeypatch, provider)

    assert main._generate_answer("سؤال", [], []) == ""
    assert len(provider.calls) == 3, "one call per candidate model, no retry for a rejected key"
    assert main.GENERATION_ERROR and "API key not valid" in main.GENERATION_ERROR


def test_a_persistent_outage_spends_the_one_retry_and_stops(monkeypatch):
    provider = _BusyProvider(failures=9)
    _wire(monkeypatch, provider)

    assert main._generate_answer("سؤال", [], []) == ""
    # Three candidate models plus the single retry: a long outage cannot hold the turn.
    assert len(provider.calls) == 4
    assert main.GENERATION_ERROR and "503" in main.GENERATION_ERROR
