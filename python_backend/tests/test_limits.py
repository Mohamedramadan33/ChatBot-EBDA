"""Rate-limit behaviour: the gate that keeps a shared bot from burning the quota."""

from python_backend.limits import UserLimiter


def test_six_messages_a_minute_then_a_short_wait():
    limiter = UserLimiter(per_minute=3, per_day=100, global_day=1000)
    now = 1_800_000_000.0
    assert [limiter.check("u1", now).allowed for _ in range(3)] == [True, True, True]
    blocked = limiter.check("u1", now)
    assert blocked.allowed is False
    assert blocked.reason == "per_minute"
    assert blocked.retry_after >= 1
    assert blocked.message


def test_the_window_slides_and_lets_the_user_back_in():
    limiter = UserLimiter(per_minute=2, per_day=100, global_day=1000)
    now = 1_800_000_000.0
    limiter.check("u1", now)
    limiter.check("u1", now)
    assert limiter.check("u1", now + 1).allowed is False
    assert limiter.check("u1", now + 61).allowed is True


def test_users_do_not_share_a_budget():
    limiter = UserLimiter(per_minute=1, per_day=100, global_day=1000)
    now = 1_800_000_000.0
    assert limiter.check("a", now).allowed is True
    assert limiter.check("a", now).allowed is False
    assert limiter.check("b", now).allowed is True


def test_daily_cap_per_user_holds_across_the_minute_window():
    limiter = UserLimiter(per_minute=100, per_day=2, global_day=1000)
    now = 1_800_000_000.0
    assert limiter.check("u1", now).allowed is True
    assert limiter.check("u1", now + 120).allowed is True
    blocked = limiter.check("u1", now + 240)
    assert blocked.allowed is False
    assert blocked.reason == "per_day"


def test_global_cap_stops_everyone():
    limiter = UserLimiter(per_minute=100, per_day=100, global_day=2)
    now = 1_800_000_000.0
    assert limiter.check("a", now).allowed is True
    assert limiter.check("b", now).allowed is True
    blocked = limiter.check("c", now)
    assert blocked.allowed is False
    assert blocked.reason == "global_day"


def test_a_refused_message_is_not_counted():
    limiter = UserLimiter(per_minute=1, per_day=5, global_day=100)
    now = 1_800_000_000.0
    assert limiter.check("u1", now).allowed is True
    for _ in range(5):
        assert limiter.check("u1", now).allowed is False
    assert limiter.snapshot("u1", now)["used_today"] == 1


def test_counters_roll_over_at_midnight():
    limiter = UserLimiter(per_minute=100, per_day=1, global_day=100)
    day_one = 1_800_000_000.0
    assert limiter.check("u1", day_one).allowed is True
    assert limiter.check("u1", day_one + 3600).allowed is False
    assert limiter.check("u1", day_one + 86400 + 60).allowed is True


def test_limits_can_be_switched_off_with_zero():
    limiter = UserLimiter(per_minute=0, per_day=0, global_day=0)
    now = 1_800_000_000.0
    assert all(limiter.check("u1", now).allowed for _ in range(50))
