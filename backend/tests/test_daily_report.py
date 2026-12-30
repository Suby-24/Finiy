"""Daily report calculations on synthetic bars (no network, not real prices)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.schemas.balance import StoredBalance
from app.schemas.chart import DailyBar
from app.services.daily_report import (
    big_movers,
    build_daily_report,
    finished_bars,
    history_changed,
)

DAY, BEFORE = date(2026, 1, 6), date(2026, 1, 5)  # Tuesday, Monday
TODAY = date(2026, 1, 7)
NO_LIMITS = (None, {})


def bar(ticker, day, close) -> DailyBar:
    close = D(str(close))
    return DailyBar(
        ticker=ticker, bar_date=day, open=close, high=close, low=close, close=close, volume=D(1)
    )


def series(ticker, closes, last=DAY) -> list[DailyBar]:
    """Weekday bars ending on `last`."""
    out, day = [], last
    for close in reversed(closes):
        while day.weekday() >= 5:
            day -= timedelta(days=1)
        out.append(bar(ticker, day, close))
        day -= timedelta(days=1)
    return out[::-1]


def balance(holdings, cash="1000", day="2025-12-31") -> StoredBalance:
    return StoredBalance.model_validate(
        {
            "currency": "USD",
            "balance_date": day,
            "cash": cash,
            "updated_at": datetime(2026, 1, 1, tzinfo=UTC),
            "holdings": [{"ticker": t, "quantity": q, "average_cost": c} for t, q, c in holdings],
        }
    )


TWO = [("AAA", "10", "50"), ("BBB", "20", "40")]


def example_bars() -> dict:
    return {
        "SPY": series("SPY", ["499", "500", "502"]),
        "AAA": series("AAA", ["95", "80", "78"]),
        "BBB": series("BBB", ["60", "40", "40.5"]),
    }


def build(holdings=TWO, bars=None, limits=NO_LIMITS, today=TODAY, **kw):
    options = {k: kw.pop(k) for k in ("cash", "day") if k in kw}
    return build_daily_report(
        balance(holdings, **options), bars or example_bars(), limits, today, **kw
    )


def rows(report):
    return {h.ticker: h for h in report.holdings}


def test_design_example() -> None:
    report = build()
    assert (report.report_date, report.previous_date, report.status) == (DAY, BEFORE, "complete")
    c = report.change
    assert (c.total, c.amount, c.pct) == (D("2590.00"), D("-10.00"), D("-0.38"))
    assert (c.spy_pct, c.vs_spy, c.covered, c.holdings) == (D("0.40"), D("-0.78"), 2, 2)
    assert [h.ticker for h in report.holdings] == ["AAA", "BBB"]
    a, b = report.holdings
    assert (a.change_pct, a.impact, a.impact_pct) == (D("-2.50"), D("-20.00"), D("-0.77"))
    assert (b.change_pct, b.impact, b.impact_pct) == (D("1.25"), D("10.00"), D("0.38"))
    assert (a.pnl_pct, a.peak_pnl_pct, a.from_peak_pct) == (D("56.00"), D("90.00"), D("-17.89"))
    assert (b.pnl_pct, b.peak_pnl_pct, b.from_peak_pct) == (D("1.25"), D("50.00"), D("-32.50"))
    assert (a.stage, a.stage_new, b.stage, b.stage_new) == (1, True, 0, False)
    assert report.summary == (
        "1월 6일 총자산은 $10.00(0.38%) 줄었습니다. 가장 큰 영향을 준 종목은 AAA(−$20.00)입니다."
    )
    assert report.notes == ["same_balance_assumed"]


def test_no_change_and_offsetting_changes() -> None:
    flat = {t: series(t, ["10", "10"]) for t in ("SPY", "AAA", "BBB")}
    assert build(bars=flat).summary == "1월 6일 총자산에 변화가 없습니다."
    offset = {
        "SPY": series("SPY", ["10", "10"]),
        "AAA": series("AAA", ["10", "12"]),
        "BBB": series("BBB", ["10", "9"]),
    }
    report = build(bars=offset)
    assert report.change.amount == 0 and [h.ticker for h in report.holdings] == ["AAA", "BBB"]
    assert report.summary.endswith("변화가 없습니다. 가장 큰 영향을 준 종목은 AAA(+$20.00)입니다.")


def test_positions_are_rounded_before_the_difference() -> None:
    bars = {"SPY": series("SPY", ["1", "1"]), "AAA": series("AAA", ["1.004", "1.005"])}
    report = build([("AAA", "1", "1")], bars, cash="0")
    assert report.change.amount == D("0.01")


def test_cash_dilutes_the_rate_and_spy_can_be_held() -> None:
    bars = {"SPY": series("SPY", ["500", "510"])}
    report = build([("SPY", "1", "400")], bars, cash="500")
    assert (report.change.spy_pct, report.change.pct) == (D("2.00"), D("1.00"))
    assert report.change.vs_spy == D("-1.00")


def test_missing_report_bar_is_partial_not_zero() -> None:
    bars = example_bars() | {"BBB": series("BBB", ["39", "40"], last=BEFORE)}
    report = build(bars=bars, limits=("20", {}), fetch_errors={"BBB": "rate_limited"})
    c = report.change
    assert report.status == "partial"
    assert (c.total, c.pct, c.spy_pct, c.vs_spy) == (None, None, None, None)
    assert (c.amount, c.covered) == (D("-20.00"), 1)
    assert report.summary.startswith("2개 중 1개 종목 기준, 평가액이 $20.00 줄었습니다.")
    b = rows(report)["BBB"]
    assert (b.reason, b.pnl_pct, b.impact, b.stage) == ("no_report_bar", None, None, None)
    assert report.holdings[-1] is b
    data = next(x for x in report.checks if x.kind == "data")
    assert (data.ticker, data.last_bar, data.fetch_error) == ("BBB", BEFORE, "rate_limited")
    limit = next(x for x in report.checks if x.kind == "limit")
    assert limit.state == "unknown" and limit.ticker is None


def test_missing_previous_bar_hides_only_the_day_change() -> None:
    bars = example_bars() | {"BBB": [bar("BBB", date(2026, 1, 2), 40), bar("BBB", DAY, 44)]}
    report = build(bars=bars)
    b = rows(report)["BBB"]
    assert (b.reason, b.change_pct, b.pnl_pct) == ("no_previous_bar", None, D("10.00"))
    assert report.change.total == D("2660.00") and report.change.pct is None


def test_no_holding_can_be_compared() -> None:
    bars = {"SPY": series("SPY", ["500"]), "AAA": series("AAA", ["80", "78"])}
    report = build([("AAA", "10", "50")], bars)
    assert report.previous_date is None and report.status == "partial"
    assert report.summary == "1월 6일 하루 변화를 계산할 수 없습니다."
    assert rows(report)["AAA"].pnl_pct == D("56.00")


def test_bars_after_the_report_date_are_ignored() -> None:
    bars = example_bars()
    bars["AAA"].append(bar("AAA", TODAY, 500))
    assert build(bars=bars).change.total == D("2590.00")


def test_spy_dates_skip_a_holiday_and_late_data_is_noted() -> None:
    friday, tuesday = date(2026, 1, 16), date(2026, 1, 20)  # the 19th is a holiday
    bars = {t: [bar(t, friday, 10), bar(t, tuesday, 11)] for t in ("SPY", "AAA")}
    report = build([("AAA", "1", "10")], bars, today=date(2026, 1, 21))
    assert report.previous_date == friday and report.change.covered == 1
    assert "before_expected" not in report.notes
    late = build([("AAA", "1", "10")], bars, today=date(2026, 1, 22))
    assert "before_expected" in late.notes


def test_no_spy_bar_raises() -> None:
    with pytest.raises(ValueError):
        build(bars={"AAA": series("AAA", ["1"])})


def test_balance_newer_than_previous_day_is_noted() -> None:
    assert "balance_newer" not in build(day="2026-01-05").notes
    assert "balance_newer" in build(day="2026-01-06").notes


def test_finished_bars_need_18_eastern_of_their_day() -> None:
    bars = series("AAA", ["1", "2"])
    at = lambda hour, minute=0: datetime(2026, 1, 6, hour, minute, tzinfo=UTC)  # noqa: E731
    assert [b.bar_date for b in finished_bars(bars, at(22, 59))] == [BEFORE]  # 17:59 EST
    assert len(finished_bars(bars, at(23))) == 2  # 18:00 EST
    assert len(finished_bars(bars, None)) == 2


def test_history_changed_over_two_percent() -> None:
    old = series("AAA", ["100", "100"], last=BEFORE)
    assert not history_changed(old, series("AAA", ["100", "102", "300"]))
    assert history_changed(old, series("AAA", ["50", "50", "51"]))
    assert not history_changed([], old)


def _peak(closes, cost="50"):
    bars = {"SPY": series("SPY", ["1", "1"]), "AAA": series("AAA", closes)}
    return rows(build([("AAA", "1", cost)], bars))["AAA"]


def test_peak_window_and_ties() -> None:
    assert _peak(["99"] + ["10"] * 251).peak_close == 99
    outside = _peak(["99"] + ["10"] * 252)
    assert (outside.peak_close, outside.peak_bars) == (10, 252)
    tie = _peak(["10", "20", "20", "15"])
    assert (tie.peak_date, tie.peak_bars) == (date(2026, 1, 5), 4)
    free = _peak(["10", "12"], cost="0")
    assert (free.pnl_pct, free.peak_pnl_pct, free.stage) == (None, None, None)


@pytest.mark.parametrize(
    ("close", "stage"), [("149.99", 0), ("150", 1), ("199.99", 1), ("220", 2), ("40", 0)]
)
def test_stage_boundaries(close, stage) -> None:
    row = _peak(["100", close], cost="100")
    assert (row.stage, row.stage_new) == (stage, stage > 0)


def _at(close, cost="100", previous=None):
    bars = {"SPY": series("SPY", ["1", "1"]), "AAA": series("AAA", ["100", close])}
    return build([("AAA", "1", cost)], bars, previous=previous)


def test_stage_is_new_only_when_higher_than_the_previous_report() -> None:
    first = _at("155")
    assert rows(_at("160", previous=first))["AAA"].stage_new is False
    assert rows(_at("210", previous=first))["AAA"].stage_new is True
    dipped = _at("140", previous=first)
    assert rows(_at("155", previous=dipped))["AAA"].stage_new is True
    assert rows(_at("160", cost="99", previous=first))["AAA"].stage_new is True  # new cost
    assert rows(_at("160", cost="100.00", previous=first))["AAA"].stage_new is False


def test_limit_equal_to_weight_is_fine() -> None:
    bars = {"SPY": series("SPY", ["1", "1"]), "AAA": series("AAA", ["25", "25"])}
    held = [("AAA", "1", "25")]
    assert [c.kind for c in build(held, bars, ("25", {}), cash="75").checks] == ["support"]
    over = build(held, bars, ("24", {}), cash="75").checks[0]
    assert (over.kind, over.state, over.weight_pct) == ("limit", "hit", D("25.0000"))
    assert (
        build(held, bars, (None, {"ZZZ": "5"}), cash="75").checks[0].kind == "support"
    )  # AAA has no cap


def test_support_hit_clear_and_unknown() -> None:
    def check(closes):
        bars = {"SPY": series("SPY", ["1", "1"]), "AAA": series("AAA", closes)}
        return [c for c in build([("AAA", "1", "50")], bars).checks if c.kind == "support"]

    flat = ["90" if i in (100, 150) else "100" for i in range(260)]
    assert check(flat) == []
    hit = check(flat[:-1] + ["89"])[0]
    assert (hit.state, hit.break_date, hit.support) == ("hit", DAY, D("90.00"))
    assert check(["100"] * 260)[0].reason == "no_support"
    assert check(["100"] * 252)[0].reason == "short_history"


def test_big_movers_threshold_order_and_cap() -> None:
    moves = {"AAA": "97", "BBB": "97.01", "CCC": "110", "DDD": "120", "EEE": "105"}
    bars = {t: series(t, ["100", c]) for t, c in moves.items()}
    bars["SPY"] = series("SPY", ["1", "1"])
    report = build([(t, "1", "1") for t in moves], bars)
    assert big_movers(report) == ["DDD", "CCC", "EEE"]
    small = build([("AAA", "1", "1"), ("BBB", "1", "1")], bars)
    assert big_movers(small) == ["AAA"]  # exactly -3% counts


def test_split_warning_only_for_holdings() -> None:
    assert build(split_tickers={"AAA", "SPY"}).split_tickers == ["AAA"]
