"""Local-only comparison: python -m app.compare_combined. No LLM or network."""

import csv
import json
import math
import sqlite3
import zipfile
from contextlib import closing
from copy import copy
from datetime import date
from decimal import Decimal as D
from statistics import mean, pstdev

from app.config import load_settings
from app.schemas.signal import SignalWeights
from app.services import financial_history as fh
from app.services import stooq_history as h
from app.services import trade_sim as sim
from app.services.signal_score import DEFAULT_WEIGHTS

START = date(2020, 1, 2)
END = date(2026, 12, 11)
INITIAL = D(100000)
ZERO = D(0)


def load(root, db):
    pool = set(json.loads((root / "state.json").read_text())["accepted"])
    tickers = {p.name[:-8] for p in (root / "raw").glob("*.json.gz")} - {"mapping"}
    extra = tickers - pool
    if not pool <= tickers or (len(pool), len(extra)) != (91, 10):
        raise ValueError("Unexpected sample. Check the frozen 91 + 10 cohort.")
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as con:
        names = dict(con.execute("select ticker,member from history_universe"))
        path = dict(con.execute("select * from history_meta"))["zip_path"]
    with zipfile.ZipFile(path) as archive:

        def read(t):
            raw = h.read_member(archive, h.member_of(names[t])).bars
            return [
                b
                for b in raw
                if (t == "SPY" or b.bar_date >= date(2018, 1, 1)) and b.bar_date <= END
            ]

        spy = read("SPY")
        bars = {t: read(t) for t in sorted(tickers)}
    return {"random91": pool, "extra10": extra, "all101": tickers}, spy, bars


def pick(m, names, history, when):
    ranks = []
    for t in names:
        i = m.index[t].get(when)
        q = fh.at(history[t], when)
        if i is not None and q is not None and q >= 75 and h.is_liquid(m.bars[t], i):
            ranks.append((-q, t))
    return [t for _, t in sorted(ranks)[:20]]


def annual(m, names, history, cost):
    """E: rebalance by differences at the first open, rank at last year's close."""
    cash = INITIAL
    rate = cost / 100
    fees = ZERO
    prior = max(d for d in m.spy_close if d < START)
    shares = {}
    marks = {}
    trace = dict(curve=[], exposure=[])
    orders = []
    for day in m.calendar:
        if day.year != prior.year:
            chosen = pick(m, names, history, prior)
            prices = {
                t: m.bars[t][m.index[t][day]].open
                for t in sorted(set(shares) | set(chosen))
                if day in m.index[t]
            }
            if not shares.keys() <= prices.keys():
                raise ValueError("Missing rebalance open for held security")
            target = (cash + sum(q * prices[t] for t, q in shares.items())) / 20
            changes = {
                t: (target if t in chosen else ZERO) - shares.get(t, ZERO) * p
                for t, p in prices.items()
            }
            for t, v in changes.items():
                if v < 0:
                    shares[t] = target / prices[t] if t in chosen else ZERO
                    cash -= v * (1 - rate)
                    fees -= v * rate
                    orders.append((prior, day, t, "sell", -v))
            needed = sum(v for v in changes.values() if v > 0)
            scale = min(D(1), cash * (1 - rate) / needed) if needed else ZERO
            for t, v in changes.items():
                if v > 0 and scale > 0:
                    spend = v * scale / (1 - rate)
                    cash -= spend
                    fees += spend * rate
                    shares[t] = shares.get(t, ZERO) + v * scale / prices[t]
                    orders.append((prior, day, t, "buy", spend))
            shares = {t: q for t, q in shares.items() if q > 0}
        for t in shares:
            if day in m.index[t]:
                marks[t] = m.bars[t][m.index[t][day]].close
        invested = sum((q * marks[t] for t, q in shares.items()), ZERO)
        equity = cash + invested
        trace["exposure"].append(invested / equity)
        if day == END:
            fees += invested * rate
            equity -= invested * rate
            orders.extend((day, day, t, "end", q * marks[t]) for t, q in shares.items())
        trace["curve"].append((day, equity))
        prior = day
    return dict(trace, fees=fees), orders


def benchmark(m, cost):
    rate = cost / 100
    opening = next(b.open for b in m.benchmark if b.bar_date == START)
    units = INITIAL * (1 - rate) / opening
    curve = [(d, units * m.spy_close[d]) for d in m.calendar]
    fees = (INITIAL + curve[-1][1]) * rate
    curve[-1] = (END, curve[-1][1] * (1 - rate))
    return dict(curve=curve, exposure=[1] * len(curve), fees=fees)


def stats(values, years):
    peak = last = float(INITIAL)
    dd = 0
    returns = []
    for v in values:
        v = float(v)
        peak = max(peak, v)
        dd = min(dd, v / peak - 1)
        returns.append(v / last - 1)
        last = v
    vol = pstdev(returns)
    cagr = (last / float(INITIAL)) ** (1 / years) - 1
    return dict(
        final=last,
        total=(last / float(INITIAL) - 1) * 100,
        cagr=cagr * 100,
        mdd=dd * 100,
        sharpe=mean(returns) * math.sqrt(252) / vol if vol else None,
        calmar=cagr / abs(dd) if dd else None,
    ), returns


def summarize(m, trace):
    values = [v for d, v in trace["curve"]]
    years = (END - START).days / 365.25
    row, rets = stats(values, years)
    w = float(mean(trace["exposure"]))
    previous = max(d for d in m.spy_close if d < START)
    parts = {"bull": [], "bear": [], "early": [], "late": []}
    matched = []
    wealth = float(INITIAL)
    for d, r in zip(m.calendar, rets, strict=True):
        parts["bear" if m.spy_below[previous] else "bull"].append(r)
        parts["early" if d.year < 2024 else "late"].append(r)
        base = (
            m.spy_close[previous]
            if d != START
            else next(b.open for b in m.benchmark if b.bar_date == START)
        )
        wealth *= 1 + w * float(m.spy_close[d] / base - 1)
        matched.append(wealth)
        previous = d
    row.update(
        exposure=100 * w, fees=float(trace["fees"]), matched=stats(matched, years)[0]["cagr"]
    )
    for k, rr in parts.items():
        row[k] = 100 * (math.prod(1 + x for x in rr) - 1)
    return row


def write(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        out = csv.DictWriter(file, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)


def run():
    cfg = load_settings()
    root = cfg.data_dir / "fair_value_test"
    groups, spy, bars = load(root, cfg.history_db)
    out = cfg.data_dir / "history_reports" / "combined"
    out.mkdir(parents=True, exist_ok=True)
    calendar = [b.bar_date for b in spy]
    history = fh.build(cfg.data_dir / "financial_history.sqlite3", root / "raw", bars, calendar)
    print("history built", len(history), flush=True)
    market = sim.Market(bars, spy, SignalWeights(**DEFAULT_WEIGHTS), h.sample_filter(START))
    market.calendar = [d for d in calendar if START <= d <= END]
    assert market.calendar[0] == START and market.calendar[-1] == END
    results = []
    daily = []
    trades = []
    orders = []
    counts = []
    for group, names in groups.items():
        print(group, flush=True)
        for d in market.calendar:
            if d.month == 1 and (
                not counts or counts[-1]["year"] != d.year or counts[-1]["group"] != group
            ):
                scores = [fh.at(history[t], d) for t in names]
                counts.append(
                    dict(
                        group=group,
                        year=d.year,
                        available=sum(s is not None for s in scores),
                        qualified=sum(s is not None and s >= 75 for s in scores),
                    )
                )
        for strategy in ["A", "B", "C", "D75", "E", "D60", "D70", "D80", "D90"]:
            m = copy(market)

            def allowed(t, day):
                if t not in names:
                    return False
                if strategy == "B":
                    return True
                q = fh.at(history[t], day)
                return q is not None and (strategy == "C" or q >= int(strategy[1:]))

            if strategy not in ("A", "E"):
                m.signals = {
                    d: [s for s in ss if s.candidate and allowed(s.ticker, d)]
                    for d, ss in market.signals.items()
                }
            for fee in map(D, ["0", "0.1", "0.3"]):
                keys = dict(group=group, strategy=strategy, cost=str(fee))
                detail = dict(trades=None, win=None, payoff=None, hold=None)
                if strategy == "A":
                    trace = benchmark(m, fee)
                elif strategy == "E":
                    trace, legs = annual(m, names, history, fee)
                    orders.extend(
                        dict(**keys, signal=d, day=day, ticker=t, side=side, amount=v)
                        for d, day, t, side, v in legs
                    )
                else:
                    trace = {}
                    result = sim.simulate(
                        m,
                        sim.SimConfig(exit_rule="atr_stop", atr_multiple=1, cost_pct=fee),
                        trace=trace,
                    )
                    st = result.trade_stats
                    detail = dict(
                        trades=st.trades,
                        win=st.win_rate_pct,
                        payoff=-st.avg_win_pct / st.avg_loss_pct
                        if st.avg_win_pct and st.avg_loss_pct
                        else None,
                        hold=st.avg_hold_days,
                    )
                    for tr in result.trades:
                        q = fh.at(history[tr.ticker], tr.signal_date)
                        trades.append(dict(**keys, quality=q, **tr.model_dump()))
                row = summarize(m, trace)
                results.append(
                    {
                        k: round(float(v), 4) if isinstance(v, (D, float)) else v
                        for k, v in (keys | row | detail).items()
                    }
                )
                if fee == D(".1"):
                    daily.extend(
                        dict(**keys, date=d, equity=round(v, 4), exposure=round(w, 6))
                        for (d, v), w in zip(trace["curve"], trace["exposure"], strict=True)
                    )
    for file, rows in [
        ("summary", results),
        ("daily", daily),
        ("trades", trades),
        ("annual_orders", orders),
        ("coverage", counts),
    ]:
        write(out / (file + ".csv"), rows)
    print(out)


if __name__ == "__main__":
    run()
