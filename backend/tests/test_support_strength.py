from decimal import Decimal as D

from app.services.support_strength import Bounce, history, measure, summarize
from tests.test_signal_score import make_bars, wave
from tests.test_trade_sim import bars


def test_history_at_signal_matches_truncated_prices():
    daily = make_bars("AAPL", wave(400))
    full = history(daily)
    assert full[0].day == 100
    for day in (105, 109, 110, 131, 155, 305):
        assert summarize(full, day, D(89)) == summarize(history(daily[: day + 1]), day, D(89))
    assert summarize(full, 109, D(89)) is None
    assert summarize(full, 110, D(89))["wins"] == 1


def test_break_before_rebound_and_contact_day_gap():
    a = bars("A", [("100", "102")] * 14 + [("102", "100"), ("100", "97")] + [("97", "120")] * 9)
    assert measure(a, 14, D(100)).success is None
    assert measure(a, 15, D(100)).success is None


def test_exact_atr_on_tenth_day_counts():
    a = bars("A", [("100", "102")] * 14 + [("102", "100")] * 10 + [("100", "102")])
    assert measure(a, 14, D(100)) == Bounce(14, D(100), 24, D(1))


def test_scores_exclude_old_distant_and_pending_contacts():
    events = [
        Bounce(i, D(price), win, D(peak))
        for i, price, win, peak in [
            (48, 100, 49, 2),
            (110, 104, 111, 2),
            (200, 100, None, 0),
            (237, 102, 240, 2),
            (291, 100, 292, 2),
        ]
    ]
    v = summarize(events, 300, D(100))
    assert v["contacts"] == 2 and v["wins"] == 1
    assert v["scores"] == dict(count=25, rate=50, strength=50, recent=75)
    assert v["score"] == 50
