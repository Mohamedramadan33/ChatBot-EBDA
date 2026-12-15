"""Generation is bounded twice over: each call carries its own timeout, and the whole
turn carries a budget, so a slow model cannot hold the page open while the fallbacks go
untried."""
from __future__ import annotations

import time
from types import SimpleNamespace

from python_backend import config, main


class _SlowModels:
    """A model endpoint that never answers inside the time it is given."""

    def __init__(self, delay: float) -> None:
        self.delay = delay
        self.calls: list[dict] = []

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        time.sleep(self.delay)
        raise TimeoutError("the model did not answer")


def test_the_two_budgets_default_to_twenty_and_thirty_two_seconds(monkeypatch):
    monkeypatch.delenv("GENERATION_CALL_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("GENERATION_BUDGET_SECONDS", raising=False)
    fresh = config.Settings()
    assert fresh.generation_call_timeout_seconds == 20.0
    assert fresh.generation_budget_seconds == 32.0


def test_generation_stops_once_the_turn_budget_is_spent(monkeypatch):
    models = _SlowModels(delay=0.35)
    monkeypatch.setattr(main, "genai_client", SimpleNamespace(models=models))
    monkeypatch.setattr(
        main,
        "settings",
        SimpleNamespace(
            generation_model="gemini-3.5-flash-lite",
            generation_call_timeout_seconds=20.0,
            generation_budget_seconds=0.3,
        ),
    )
    main.GENERATION_ERROR = None

    started = time.monotonic()
    assert main._generate_answer("سؤال عن الطماطم", [], []) == ""
    elapsed = time.monotonic() - started

    # One call, then the budget is gone: the fallback models are not each given a turn.
    assert len(models.calls) == 1
    assert elapsed < 2.0
    # The single call was capped by what was left of the budget, not by the 20 s default.
    call_timeout = models.calls[0]["config"].http_options.timeout
    assert 0 < call_timeout <= 300
    # The failure stays visible instead of being papered over with an empty answer.
    assert main.GENERATION_ERROR and "TimeoutError" in main.GENERATION_ERROR
