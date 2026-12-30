"""Sell review rules and chat tool: synthetic data and a fake Gemini, no network."""

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from itertools import product
from pathlib import Path

import pytest

import app.tools  # noqa: F401  (registers tools)
from app.schemas.balance import BalanceHolding, BalanceInput
from app.schemas.chart import DailyBar
from app.services.balance_store import initialize_balance_db, save_balance
from app.services.combined import deterioration
from app.services.daily_bars import eastern_date, replace_bars
from app.services.financial_parser import parse
from app.services.financial_store import save
from app.services.limits_store import parse_limits, save_limits
from app.services.market_cache import initialize_market_db, set_manual_price
from app.services.profit_marks import holding_pnl_pct, stage_of, third_of
from app.services.sell_review import decide, review_sell
from app.services.stock_price import last_weekday_before
from app.tools.registry import get_tool
from tests.api_helpers import ApiClient
from tests.test_chat import FakeGemini, call, chat, use
from tests.test_financials import sample

NOW = datetime(2026, 1, 7, 15, tzinfo=UTC)
LAST = date(2026, 1, 6)


def bars_for(ticker, closes, last=LAST) -> list[DailyBar]:
    out, day = [], last
    for close in reversed(closes):
        while day.weekday() >= 5:
            day -= timedelta(days=1)
        close = D(str(close))
        out.append(
            DailyBar(
                ticker=ticker,
                bar_date=day,
                open=close,
                high=close,
                low=close,
                close=close,
                volume=D(1000),
            )
        )
        day -= timedelta(days=1)
    return out[::-1]


def waves(end, count=300) -> list:
    """Closes swing between 90 and 110, so 90 is a support, then end at `end`."""
    return [90 + abs(i % 40 - 20) for i in range(count - 1)] + [end]


class World:
    def __init__(self, path: Path) -> None:
        self.api = ApiClient(path)
        self.cfg = self.api.settings
        initialize_balance_db(self.cfg.balance_db)
        initialize_market_db(self.cfg.market_db)

    def balance(self, *holdings, cash="1000000") -> None:
        data = {
            "currency": "USD",
            "balance_date": "2026-01-02",
            "cash": cash,
            "holdings": [{"ticker": t, "quantity": q, "average_cost": c} for t, q, c in holdings],
        }
        save_balance(self.cfg.balance_db, BalanceInput.model_validate(data), confirm=True)

    def bars(self, ticker, closes, last=LAST, fetched=NOW) -> None:
        bars = bars_for(ticker, closes, last)
        replace_bars(self.cfg.market_db, ticker, bars, bars[0].bar_date, last, fetched)
        set_manual_price(self.cfg.market_db, ticker, str(bars[-1].close), last.isoformat())

    def recent_bars(self, ticker, closes) -> None:
        """For chat, which reviews at the real current time."""
        now = datetime.now(UTC)
        self.bars(ticker, closes, last_weekday_before(eastern_date(now)), now)

    def limit(self, pct) -> None:
        save_limits(self.cfg.balance_db, parse_limits(pct, {}), confirm=True)

    def review(self, ticker="", now=NOW) -> dict:
        return review_sell(self.cfg, ticker, now)


@pytest.fixture
def world(tmp_path) -> World:
    return World(tmp_path / "private")


def states(result) -> dict:
    return {name: check["state"] for name, check in result["checks"].items()}


# Opinion


def test_every_combination_follows_the_order() -> None:
    three = ("hit", "clear", "unknown")
    for support, weight, profit, fin in product(three, (*three, "not_set"), three, three):
        opinion = decide(support, weight, profit, fin)
        if support == "hit":
            assert opinion == "sell_review"
        elif weight == "hit" or profit == "hit":
            assert opinion == "trim_review"
        elif fin == "hit":
            assert opinion == "check_financials"
        elif support == "unknown" or profit == "unknown":
            assert opinion == "pending"
        else:
            assert opinion == "none"


@pytest.mark.parametrize(
    ("close", "stage"),
    [("149.99", 0), ("150", 1), ("199.99", 1), ("200", 2), ("320", 4), ("10", 0)],
)
def test_steps(close, stage) -> None:
    holding = BalanceHolding(ticker="ABC", quantity="100", average_cost="100")
    assert stage_of(holding_pnl_pct(holding, D(close))) == stage


def test_a_third_is_whole_shares_and_zero_cost_has_no_rate() -> None:
    assert [third_of(D(q)) for q in ("2", "3", "10", "30", "3.9")] == [0, 1, 3, 10, 1]
    free = BalanceHolding(ticker="ABC", quantity="1", average_cost="0")
    assert holding_pnl_pct(free, D(5)) is None


def test_design_example(world) -> None:
    """Section 1: 30 shares, cost 20, close 32.60, 34% of the total against a 30% cap."""
    world.balance(("ABC", "30", "20"), cash="1898.47")
    world.limit("30")
    world.bars("ABC", [*waves("32.60")[:-6], *["32.60"] * 6])
    r = world.review("abc")
    # The path has no support below 32.60, so that check stays open.
    assert r["opinion"] == "trim_review" and states(r)["support"] == "unknown"
    assert r["checks"]["profit"] | {"state": "hit"} == {
        "state": "hit",
        "pnl_pct": "63.00",
        "stage": 1,
        "handled": 0,
        "shares": 10,
        "next_price": "40.00",
    }
    assert r["checks"]["weight"] == {
        "state": "hit",
        "weight_pct": "34.00",
        "limit_pct": "30",
        "over_pct": "4.00",
        "shares": 4,
    }
    text = " ".join(r["reasons"])
    assert "+63.00%로 +50% 단계에 도달했고 아직 처리하지 않음. 남은 주식의 1/3이면 10주" in text
    assert "비중 34.00%로 내가 정한 상한 30%를 4.00%p 넘음. 상한에 맞추려면 4주" in text
    assert "두 수량은 각각 계산한 값이며 더하지 않습니다." in r["warnings"]


def test_take_profit_alone_is_a_trim_review(world) -> None:
    world.balance(("ABC", "10", "60"))
    world.bars("ABC", waves(100))
    r = world.review("ABC")
    assert r["opinion"] == "trim_review" and states(r)["support"] == "clear"
    assert r["checks"]["profit"]["shares"] == 3
    assert "종가가 $90.00 아래로 마감하면 매도 검토로 바뀜" in r["changes_if"]
    assert "다음 익절 단계는 $120.00(+100%)" in r["changes_if"]
    assert "비중 상한: 상한 미설정" in r["unchecked"]


def test_a_loss_or_nothing_reached_gives_no_reason(world) -> None:
    world.balance(("ABC", "10", "500"))
    world.limit("50")
    world.bars("ABC", waves(100))
    r = world.review("ABC")
    assert (r["opinion"], r["reasons"]) == ("none", [])
    assert "수익률 -80.00%" in r["situation"] and "최근 1년 고점 대비 -9.09%" in r["situation"]
    assert "재무: 저장된 연간 공시가 없음" in r["unchecked"]
    assert not any("재무" in line or "영업이익" in line for line in r["clear"])


def test_support_break_matches_the_analysis_screen(world) -> None:
    world.balance(("ABC", "10", "100"))
    world.bars("ABC", waves(80))
    r = world.review("ABC")
    screen = world.api.get("/api/signal/ABC").json()["support_break"]
    assert r["opinion"] == "sell_review"
    assert r["checks"]["support"]["support"] == screen["support"]
    assert r["checks"]["support"]["break_date"] == screen["break_date"]


def test_recovery_after_a_break_is_mentioned(world) -> None:
    world.balance(("ABC", "10", "100"))
    world.bars("ABC", [*waves(80), 95])
    r = world.review("ABC")
    assert r["opinion"] == "sell_review" and "다시 그 지지선 이상" in r["reasons"][0]


def test_weight_equal_to_the_cap_is_not_over_and_matches_the_plan(world) -> None:
    world.balance(("ABC", "10", "100"), cash="3000")
    world.bars("ABC", waves(100))
    world.limit("25")
    assert states(world.review("ABC"))["weight"] == "clear"
    world.limit("20")
    weight = world.review("ABC")["checks"]["weight"]
    [action] = world.api.get("/api/rebalance").json()["plan"]["actions"]
    assert (weight["state"], weight["shares"]) == ("hit", action["quantity"])


# Financials


def years(income, fcf, ends=("2025-12-31", "2024-12-31")) -> list[dict]:
    return [
        {"end": e, "values": {"operating_income": i}, "metrics": {"fcf": f}}
        for e, i, f in zip(ends, income, fcf, strict=True)
    ]


@pytest.mark.parametrize(
    ("income", "fcf", "state"),
    [
        (("1", "1"), ("1", "1"), "clear"),
        (("-1", "1"), ("1", "1"), "hit"),
        (("-1", "-1"), ("1", "1"), "clear"),
        (("1", "1"), ("-1", "-1"), "hit"),
        (("1", "1"), (None, "1"), "unknown"),
        (("-1", "1"), (None, "1"), "hit"),
    ],
)
def test_deterioration(income, fcf, state) -> None:
    assert deterioration(years(income, fcf))[0] == state


def test_missing_years_are_unknown() -> None:
    assert deterioration(years(("1", "1"), ("1", "1"))[:1])[0] == "unknown"
    gap = years(("1", "1"), ("1", "1"), ("2025-12-31", "2023-12-31"))
    assert deterioration(gap)[0] == "unknown"


def test_worse_financials_only_warn(world) -> None:
    world.balance(("ABC", "10", "100"))
    world.bars("ABC", waves(100))
    meta, facts = sample()
    data = parse("ABC", meta, facts)
    data["years"][0]["values"]["operating_income"] = "-5"
    save(world.cfg.financial_db, data)
    r = world.review("ABC")
    assert r["opinion"] == "check_financials"
    assert "연간 영업이익이 적자로 전환됐습니다." in r["reasons"]


# Missing or old data


def test_short_or_missing_history_is_pending_never_clear(world) -> None:
    world.balance(("ABC", "10", "100"), ("NEW", "10", "100"), ("NONE", "10", "100"))
    world.bars("ABC", waves(100, 300))
    world.bars("NEW", waves(100, 252))
    for ticker in ("NEW", "NONE"):
        r = world.review(ticker)
        assert r["opinion"] == "pending" and states(r)["support"] == "unknown"
        assert not any("지지선" in line for line in r["clear"])
        assert any(line.startswith("지지선") for line in r["unchecked"])
    assert states(world.review("NEW"))["profit"] == "clear"
    # NONE has no price, so no weight can be known.
    assert "NONE" in next(x for x in world.review("ABC")["unchecked"] if "비중" in x)


def test_no_support_below_the_close_is_pending(world) -> None:
    world.balance(("ABC", "10", "100"))
    world.bars("ABC", list(range(400, 100, -1)))
    r = world.review("ABC")
    assert r["opinion"] == "pending" and "지지선: 종가 아래에 지지선이 없음" in r["unchecked"]


def test_bars_older_than_seven_days_are_not_used(world) -> None:
    world.balance(("ABC", "10", "60"))
    world.bars("ABC", waves(100))
    week = datetime(2026, 1, 13, 15, tzinfo=UTC)
    assert states(world.review("ABC", week))["profit"] == "hit"
    r = world.review("ABC", week + timedelta(days=1))
    assert states(r)["support"] == states(r)["profit"] == "unknown"
    assert r["opinion"] == "pending"


def test_different_dates_and_zero_cost_are_shown(world) -> None:
    world.balance(("ABC", "10", "0"))
    world.bars("ABC", waves(100))
    set_manual_price(world.cfg.market_db, "ABC", "101", "2026-01-07")
    r = world.review("ABC")
    assert "평단가가 0" in " ".join(r["unchecked"]) and states(r)["profit"] == "unknown"
    world.limit("50")
    assert "비중과 종가의 기준일이 다릅니다." in world.review("ABC")["warnings"]


def test_not_held_no_balance_and_demo(tmp_path, world) -> None:
    assert world.review("ABC")["status"] == "no_balance"
    world.balance()
    assert world.review("")["status"] == "no_balance"
    world.balance(("ABC", "10", "100"))
    assert world.review("XYZ")["status"] == "not_held"
    demo = ApiClient(tmp_path / "demo", demo=True).settings
    assert review_sell(demo, "ABC") == {"status": "demo", "ticker": "ABC"}


# All holdings


def test_all_holdings_are_ordered_and_match_the_single_review(world) -> None:
    world.balance(
        ("AAA", "10", "100"), ("BBB", "10", "60"), ("CCC", "10", "100"), ("DDD", "10", "100")
    )
    world.limit("90")
    world.bars("AAA", waves(100))
    world.bars("BBB", waves(100))
    world.bars("CCC", waves(80))
    world.bars("DDD", waves(100, 100))
    result = world.review()
    assert result["status"] == "all"
    assert [(r["ticker"], r["opinion"]) for r in result["items"]] == [
        ("CCC", "sell_review"),
        ("BBB", "trim_review"),
        ("DDD", "pending"),
        ("AAA", "none"),
    ]
    assert result["items"][1]["hits"] == ["익절 단계"]
    assert result["items"][2]["unchecked"] == ["지지선", "재무"]
    for row in result["items"]:
        assert world.review(row["ticker"])["opinion"] == row["opinion"]


# Chat


def test_rule_answers_without_gemini(world) -> None:
    world.balance(("ABC", "10", "60"))
    world.recent_bars("ABC", waves(100))
    fake = use(world.api, FakeGemini())
    for message, status in (("ABC 팔아야 할까?", "ok"), ("뭘 팔아야 해?", "all")):
        body = chat(world.api, message).json()
        [result] = body["results"]
        assert result["kind"] == "sell_review" and result["data"]["status"] == status
        assert body["error"] is None and body["prices"] == []
    assert fake.sent == []


def test_nothing_about_the_review_is_sent(world) -> None:
    world.balance(("ABC", "17", "61.23"))
    world.limit("37")
    world.recent_bars("ABC", waves("99.87"))
    fake = use(
        world.api,
        FakeGemini({"steps": [call("review_sell", ticker="ABC")]}, {"steps": []}),
    )
    body = chat(world.api, "ABC가 많이 올랐는데 슬슬 정리하는 게 나을까").json()
    data = body["results"][0]["data"]
    chat(world.api, "그다음은 어떻게 하지")
    sent = json.dumps(fake.sent, ensure_ascii=False)
    assert data["checks"]["profit"]["state"] == "hit"
    private = [data["checks"]["profit"]["pnl_pct"], data["headline"], "61.23", "99.87"]
    for value in private:
        assert value and value not in sent
    assert get_tool("review_sell").digest is None and len(fake.sent) == 2
    system = fake.sent[0]["system_instruction"]
    assert "call only review_sell" in system and "Never recommend" in " ".join(system.split())
