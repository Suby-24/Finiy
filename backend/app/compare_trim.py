"""Local-only comparison: python -m app.compare_trim. No LLM or network.

docs/done/trim-sim-draft.md: 100 random 10-stock portfolios for each start year 2006-2021, 5 years.
"""

import csv
import random
import sqlite3
from bisect import bisect_left, bisect_right
from collections import defaultdict
from contextlib import closing
from datetime import date
from functools import cache
from multiprocessing import Pool
from statistics import mean, median

from app.config import load_settings
from app.services import stooq_history as h
from app.services import trim_sim as ts

YEARS = range(2006, 2022)
PORTFOLIOS = 100
SIZE = 10
HOLD_YEARS = 5
COST = 0.001
ARMS = [
    ("hold", False),
    ("trim", False),
    ("trim", True),
    ("cap", False),
    ("cap", True),
    ("cap30", False),
    ("cap30", True),
    ("two_step", False),
    ("two_step", True),
    ("rebalance", False),
]
CASH_OR_SPY = ("trim", "cap", "cap30", "two_step")
TREND_BARS = 260  # enough for the 200-day average and a 5-day support check


def name(rule, to_spy):
    return rule + ("_spy" if to_spy else "_cash" if rule in CASH_OR_SPY else "")


def starts(spy_days):
    """year -> (first day index, last day index at most five years later)."""
    out = {}
    for year in YEARS:
        a = bisect_left(spy_days, date(year, 1, 1))
        first = spy_days[a]
        out[year] = (a, bisect_right(spy_days, first.replace(year=year + HOLD_YEARS)) - 1)
    return out


def load_one(args):
    """Float prices of one ticker and the start years in which it can be bought."""
    db, ticker, firsts = args
    bars = h.load_history(db, ticker)
    days = [b.bar_date for b in bars]
    eligible = []
    for year, first in firsts.items():
        i = bisect_left(days, first)
        # Liquid on the bar before the purchase, which must be recent, and tradable that day.
        if 0 < i < len(days) and days[i] == first and (first - days[i - 1]).days <= 7:
            if h.is_liquid(bars, i - 1):
                eligible.append(year)
    return ticker, {b.bar_date: (float(b.open), float(b.close)) for b in bars}, eligible


@cache
def history(db, ticker):
    bars = h.load_history(db, ticker)
    return bars, [b.bar_date for b in bars]


def trend_on(db, ticker, days):
    """Uptrend at the close of days[d], from bars up to that day only."""

    @cache
    def check(d):
        bars, dates = history(db, ticker)
        end = bisect_right(dates, days[d])
        return ts.uptrend(bars[max(0, end - TREND_BARS) : end])

    return check


def align(ticker, prices, days, trend=None):
    opens, closes, last, final = [], [], None, None
    for d, day in enumerate(days):
        bar = prices.get(day)
        opens.append(bar[0] if bar else None)
        if bar:
            last, final = bar[1], d
        closes.append(last)
    ended = final != len(days) - 1 and max(prices) <= days[-1]
    return ts.Stock(ticker, opens, closes, final if ended else None, trend)


def run_year(args):
    db, year, days, spy, prices, picks = args
    years = (days[-1] - days[0]).days / 365.25
    aligned = {t: align(t, p, days, trend_on(db, t, days)) for t, p in prices.items()}
    spy_curve = [100_000 * (1 - COST) / spy[0][0] * c for _, c in spy]
    spy_curve[-1] *= 1 - COST
    rows, stock_rows = [], []
    for number, tickers in enumerate(picks):
        stocks = [aligned[t] for t in tickers]
        window = ts.Window(days, [o for o, _ in spy], [c for _, c in spy], stocks)
        trips = [ts.round_trip(s) for s in stocks]
        watch = defaultdict(list)
        for k, (_, back) in enumerate(trips):
            if back is not None:
                watch[back].append(k)
        paths = {
            name(r, s): ts.simulate(window, r, to_spy=s, cost=COST, watch=watch) for r, s in ARMS
        }

        def add(arm, curve, cash, trades, fees):
            rows.append(
                dict(
                    year=year,
                    portfolio=number,
                    arm=arm,
                    cagr=ts.cagr(curve, years),
                    mdd=ts.max_drawdown(curve),
                    cash=cash * 100,
                    trades=trades,
                    fees=fees,
                    final=curve[-1],
                )
            )

        for arm, p in paths.items():
            add(arm, p.curve, mean(p.cash), p.trades, p.fees)
            if arm.endswith("_cash"):
                add(
                    arm + "_control",
                    ts.scaled_hold(paths["hold"], mean(p.cash)),
                    mean(p.cash),
                    0,
                    0,
                )
        add("spy", spy_curve, 0, 0, 0)
        for k, (up, back) in enumerate(trips):
            row = dict(year=year, portfolio=number, ticker=tickers[k], up="", back="", days="")
            if up is not None:
                row["up"] = days[up]
            if back is not None:
                row |= dict(back=days[back], days=(days[back] - days[up]).days)
            for arm, p in paths.items():
                if not arm.endswith("_spy"):
                    row["at_back_" + arm] = p.watched[(k, back)] * 100 if back is not None else ""
                    row["at_end_" + arm] = p.final_pnl[k] * 100
            stock_rows.append(row)
    return rows, stock_rows


def write(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(rows)


def summarize(rows):
    by = defaultdict(dict)
    for r in rows:
        by[r["arm"]][(r["year"], r["portfolio"])] = r
    out = []
    for arm, runs in by.items():
        # The fixed pass mark: same-cash Hold for the cash versions, plain Hold for the rest.
        reference = by.get(arm + "_control", by["hold"])
        cost = median(r["cagr"] for r in by["hold"].values()) - median(
            r["cagr"] for r in runs.values()
        )
        mdd = median(r["mdd"] for r in runs.values())
        ref_mdd = median(r["mdd"] for r in reference.values())

        def beats(other, key="cagr", runs=runs):
            return mean(r[key] > by[other][k][key] for k, r in runs.items()) * 100

        rule = arm in {name(r, s) for r, s in ARMS if r != "hold"}
        out.append(
            dict(
                arm=arm,
                median_cagr=median(r["cagr"] for r in runs.values()),
                mean_cagr=mean(r["cagr"] for r in runs.values()),
                p10_cagr=sorted(r["cagr"] for r in runs.values())[len(runs) // 10],
                median_mdd=mdd,
                mean_cash=mean(r["cash"] for r in runs.values()),
                median_trades=median(r["trades"] for r in runs.values()),
                beats_hold=beats("hold"),
                beats_spy=beats("spy"),
                shallower_than_hold=beats("hold", "mdd"),
                reference_mdd=ref_mdd,
                reference_cagr=median(r["cagr"] for r in reference.values()),
                cagr_cost_vs_hold=cost,
                passed=(cost <= 1 and mdd > ref_mdd) if rule else "",
            )
        )
    return out


def main():
    settings = load_settings()
    db = settings.history_db
    out = settings.data_dir / "history_reports" / "trim"
    out.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as con:
        tickers = [
            r[0]
            for r in con.execute(
                "SELECT ticker FROM history_universe WHERE kind='stock' AND liquid=1 AND ticker IN"
                " (SELECT DISTINCT ticker FROM history_bars) ORDER BY ticker"
            )
        ]
    spy = {b.bar_date: (float(b.open), float(b.close)) for b in h.load_history(db, h.BENCHMARK)}
    spy_days = sorted(spy)
    spans = starts(spy_days)
    firsts = {y: spy_days[a] for y, (a, _) in spans.items()}
    prices, pools = {}, defaultdict(list)
    with Pool() as pool:
        for t, p, years in pool.imap(load_one, [(db, t, firsts) for t in tickers], chunksize=8):
            prices[t] = p
            for y in years:
                pools[y].append(t)
        jobs = []
        for y, (a, b) in spans.items():
            picks = [
                sorted(random.Random(y * 1000 + n).sample(pools[y], SIZE))
                for n in range(PORTFOLIOS)
            ]
            days = spy_days[a : b + 1]
            used = {t: prices[t] for p in picks for t in p}
            jobs.append((db, y, days, [spy[d] for d in days], used, picks))
        print("stocks", len(tickers), "eligible", {y: len(p) for y, p in pools.items()})
        rows, stock_rows = [], []
        for r, s in pool.imap(run_year, jobs, chunksize=1):
            rows += r
            stock_rows += s
    summary = summarize(rows)
    write(out / "portfolios.csv", rows)
    write(out / "stocks.csv", stock_rows)
    write(out / "summary.csv", summary)
    for r in summary:
        print({k: round(v, 2) if isinstance(v, float) else v for k, v in r.items()})
    up = [r for r in stock_rows if r["up"]]
    back = [r for r in up if r["back"]]
    print("positions", len(stock_rows), "rose 50%", len(up), "came back", len(back))
    print("came back within 92 days", sum(r["days"] <= 92 for r in back))
    print("median days to come back", median(r["days"] for r in back))
    for arm in ("hold", "trim_cash", "cap_cash", "cap30_cash", "two_step_cash", "rebalance"):
        print(
            arm,
            "came back: at that day",
            round(median(r["at_back_" + arm] for r in back), 2),
            "at end",
            round(median(r["at_end_" + arm] for r in back), 2),
            "| did not come back: at end median",
            round(median(r["at_end_" + arm] for r in up if not r["back"]), 2),
            "mean",
            round(mean(r["at_end_" + arm] for r in up if not r["back"]), 2),
        )


if __name__ == "__main__":
    main()
