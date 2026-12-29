"""6a weight adjustment plan on synthetic valuations (not real data)."""

from datetime import date
from decimal import Decimal as D

from app.schemas.portfolio import PositionValuation, ValuationResponse
from app.services.rebalance import plan_rebalance


def valuation(cash: str, *positions: tuple[str, str, str]) -> ValuationResponse:
    """positions: (ticker, quantity, price). Weights are filled for completeness only."""
    rows = []
    for ticker, qty, price in positions:
        value = (D(qty) * D(price)).quantize(D("0.01"))
        rows.append((ticker, D(qty), D(price), value))
    securities = sum((r[3] for r in rows), D(0))
    total = securities + D(cash)
    return ValuationResponse(
        currency="USD",
        as_of=date(2026, 12, 11),
        securities_value=securities,
        cash=D(cash),
        total_value=total,
        total_cost_basis=securities,
        unrealized_pnl=D(0),
        cash_weight_pct=(D(cash) / total * 100).quantize(D("0.01")),
        positions=[
            PositionValuation(
                ticker=t,
                quantity=q,
                average_cost=p,
                price=p,
                cost_basis=v,
                market_value=v,
                unrealized_pnl=D(0),
                weight_pct=(v / total * 100).quantize(D("0.01")),
            )
            for t, q, p, v in rows
        ],
    )


def by_ticker(plan):
    return {a.ticker: a for a in plan.actions}


def test_limit_sell_rounds_up_and_keeps_cash() -> None:
    # total 100,000; AAA 13,000 (13%) with a 10% cap -> sell ceil(3000/100) = 30
    plan = plan_rebalance(
        valuation("50000", ("AAA", "130", "100"), ("BBB", "370", "100")), D(10), {"BBB": D(40)}, {}
    )
    a = by_ticker(plan)["AAA"]
    assert (a.action, a.quantity, a.reason) == ("sell", 30, "limit")
    assert a.weight_after == D("10.00")
    assert by_ticker(plan)["BBB"].action == "none"
    assert plan.cash_after == D("53000.00") and plan.buy_total == D("0.00")


def test_limit_sell_never_ends_above_cap() -> None:
    plan = plan_rebalance(valuation("0", ("AAA", "7", "33.33"), ("BBB", "10", "10")), D(50), {}, {})
    a = by_ticker(plan)["AAA"]
    assert a.action == "sell" and a.weight_after <= D(50)


def test_band_keeps_small_gaps() -> None:
    plan = plan_rebalance(valuation("80000", ("AAA", "210", "100")), None, {}, {"AAA": D(20)})
    a = by_ticker(plan)["AAA"]  # 21% vs 20% target: inside +-2%p
    assert (a.action, a.reason) == ("none", "within_band")


def test_target_sell_and_buy_with_target_cash() -> None:
    # total 100,000: AAA 30% -> target 20% sells 100; BBB 10% -> target 30% buys
    v = valuation("60000", ("AAA", "300", "100"), ("BBB", "100", "100"))
    plan = plan_rebalance(v, None, {}, {"AAA": D(20), "BBB": D(30)})
    a, b = by_ticker(plan)["AAA"], by_ticker(plan)["BBB"]
    assert (a.action, a.quantity) == ("sell", 100)
    assert (b.action, b.quantity, b.reason) == ("buy", 200, "target")
    assert plan.target_cash == D("50000.00")
    assert plan.cash_after == D("50000.00") and plan.buy_scale_pct is None


def test_buys_scale_down_when_cash_is_short() -> None:
    # Cash 10,000 but buys want 20,000 + 10,000 -> scaled to one third each
    v = valuation("10000", ("AAA", "100", "100"), ("BBB", "200", "100"), ("CCC", "600", "100"))
    plan = plan_rebalance(v, None, {}, {"AAA": D(30), "BBB": D(30), "CCC": D(40)})
    rows = by_ticker(plan)
    # CCC 60% -> 40% sells 200 shares (20,000): available = 10,000 + 20,000 - 0
    assert (rows["CCC"].action, rows["CCC"].quantity) == ("sell", 200)
    assert rows["AAA"].quantity == 200 and rows["BBB"].quantity == 100
    assert plan.cash_after >= 0


def test_scaled_buys_and_cash_never_negative() -> None:
    # total 10,000: AAA 41.9% stays inside its band, BBB 56% wants +400 but cash is 210
    v = valuation("210", ("AAA", "419", "10"), ("BBB", "560", "10"))
    plan = plan_rebalance(v, None, {}, {"AAA": D(40), "BBB": D(60)})
    b = by_ticker(plan)["BBB"]
    assert plan.buy_scale_pct == D("52.50")
    assert (b.action, b.quantity) == ("buy", 21)
    assert plan.cash_after == D("0.00") and plan.buy_total <= D(210)


def test_buy_does_not_cross_the_cap() -> None:
    v = valuation("90000", ("AAA", "100", "100"))
    plan = plan_rebalance(v, None, {"AAA": D("15.5")}, {"AAA": D("15.5")})
    a = by_ticker(plan)["AAA"]
    assert a.action == "buy" and a.weight_after <= D("15.5")


def test_target_above_cap_is_capped_and_warned() -> None:
    v = valuation("70000", ("AAA", "300", "100"))
    plan = plan_rebalance(v, D(10), {}, {"AAA": D(25), "ZZZ": D(5)})
    a = by_ticker(plan)["AAA"]
    assert a.target_pct == D(10) and a.action == "sell" and a.weight_after <= D(10)
    assert "target_above_limit:AAA" in plan.warnings and "unused_target:ZZZ" in plan.warnings


def test_sells_whole_shares_only() -> None:
    v = valuation("0", ("AAA", "0.5", "100"), ("BBB", "10", "1"))
    plan = plan_rebalance(v, D(10), {}, {})
    assert by_ticker(plan)["AAA"].quantity == 0  # cannot sell a fraction


def test_no_limits_no_targets() -> None:
    plan = plan_rebalance(valuation("100", ("AAA", "1", "100")), None, {}, {})
    assert by_ticker(plan)["AAA"].reason == "no_target" and plan.target_cash is None


def test_untargeted_holding_is_not_target_cash() -> None:
    # Screen check case: AAA has only a cap; BBB/CCC targets 35/25 (sum 60)
    v = valuation("20000", ("AAA", "300", "100"), ("BBB", "100", "200"), ("CCC", "50", "300"))
    plan = plan_rebalance(v, D(40), {"AAA": D(30)}, {"BBB": D(35), "CCC": D(25)})
    rows = by_ticker(plan)
    assert (rows["AAA"].action, rows["AAA"].quantity) == ("sell", 45)
    # target cash = 85,000 x 40% - AAA kept 25,500 = 8,500
    assert plan.target_cash == D("8500.00")
    assert (rows["BBB"].action, rows["BBB"].quantity) == ("buy", 48)
    assert (rows["CCC"].action, rows["CCC"].quantity) == ("buy", 20)
    assert plan.cash_after >= plan.target_cash


def test_zero_share_buys_explain_why() -> None:
    # total 800: BBB 12.5% -> 24% wants 92 (< one 100 share); cash for it is exactly 92
    v = valuation("200", ("AAA", "5", "100"), ("BBB", "1", "100"))
    plan = plan_rebalance(v, None, {}, {"BBB": D(24)})
    assert (by_ticker(plan)["BBB"].action, by_ticker(plan)["BBB"].reason) == (
        "none",
        "under_one_share",
    )
    short = plan_rebalance(
        valuation("50", ("AAA", "5", "100"), ("BBB", "1", "100")), None, {}, {"BBB": D(30)}
    )
    assert by_ticker(short)["BBB"].reason == "cash_short"


def _reason(v, limit, targets):
    a = by_ticker(plan_rebalance(v, limit, {}, targets))["AAA"]
    return a.action, a.quantity, a.weight_after, a.reason


def test_fractional_shares_over_the_cap_say_so() -> None:
    half = valuation("50", ("AAA", "0.5", "100"))  # 50% with a 20% cap
    assert _reason(half, D(20), {}) == ("none", 0, D("50.00"), "limit_fraction")
    assert _reason(half, D(20), {"AAA": D(10)}) == ("none", 0, D("50.00"), "limit_fraction")
    # One whole share is sold, but the rest is still 25%.
    more = valuation("50", ("AAA", "1.5", "100"))
    assert _reason(more, D(20), {}) == ("sell", 1, D("25.00"), "limit_fraction")
    whole = valuation("50", ("AAA", "2", "100"))
    assert _reason(whole, D(20), {}) == ("sell", 2, D("0.00"), "limit")


def test_fractional_shares_over_the_target_say_so() -> None:
    # Total 180, target 1%: 0.78 shares round to 1, and no whole share is held.
    v = valuation("100", ("AAA", "0.8", "100"))
    assert _reason(v, None, {"AAA": D(1)}) == ("none", 0, D("44.44"), "target_fraction")
    v = valuation("100", ("AAA", "1.8", "100"))
    assert _reason(v, None, {"AAA": D(1)}) == ("sell", 1, D("28.57"), "target_fraction")


def test_target_sell_rounded_to_zero_is_under_one_share() -> None:
    v = valuation("9000", ("AAA", "1", "1000"))  # 10% vs 6%: 0.4 shares
    assert _reason(v, None, {"AAA": D(6)}) == ("none", 0, D("10.00"), "under_one_share")
