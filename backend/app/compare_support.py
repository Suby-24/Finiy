"""Run python -m app.compare_support [0 1 2 3] on local Stooq data."""

import random
import sqlite3
import sys
import zipfile
from collections import defaultdict
from contextlib import closing
from datetime import date, timedelta

from app.config import load_settings
from app.schemas.signal import SignalWeights
from app.services import stooq_history as h
from app.services import trade_sim as sim
from app.services.signal_score import DEFAULT_WEIGHTS
from app.services.support_strength import history, summarize


def compare(seed, bars, spy, start):
    m = sim.Market(bars, spy, SignalWeights(**DEFAULT_WEIGHTS), h.sample_filter(start))
    if len(m.calendar) < 2:
        raise ValueError("Not enough eligible trading days to compare support filters")
    signals = m.signals
    keys = ["base", "count", "rate", "strength", "recent", "all"]
    groups = {k: defaultdict(list) for k in keys}
    events = {}
    for day, ss in signals.items():
        for s in ss:
            if not s.candidate:
                continue
            groups["base"][day].append(s)
            t = s.ticker
            if t not in events:
                events[t] = history(bars[t])
            v = summarize(events[t], m.index[t][day], s.support)
            if not v:
                continue
            for key, value in {**v["scores"], "all": sum(v["scores"].values()) / 4}.items():
                if value >= 60:
                    groups[key][day].append(s)
    print("seed", seed, m.calendar[0], m.calendar[-1])
    for k in keys:
        m.signals = groups[k]
        r = sim.simulate(m, sim.SimConfig(exit_rule="atr_stop", atr_multiple=1))
        w, t = r.whole, r.trade_stats
        print(
            seed,
            k,
            sum(map(len, m.signals.values())),
            w.cagr_pct,
            w.max_drawdown_pct,
            w.sharpe,
            t.trades,
            r.exposure_pct,
            t.win_rate_pct,
            flush=True,
        )


def run_samples(compare, default_seeds, header):
    seeds = set(map(int, sys.argv[1:])) or set(default_seeds)
    if not seeds <= set(range(8)):
        raise SystemExit("Use sample numbers 0 through 7")
    with closing(sqlite3.connect(load_settings().history_db.as_uri() + "?mode=ro", uri=True)) as db:
        info = dict(db.execute("select * from history_meta"))
        names = dict(db.execute("select ticker,member from history_universe where liquid=1"))
        names["SPY"] = db.execute(
            "select member from history_universe where ticker='SPY'"
        ).fetchone()[0]
    start = date.fromisoformat(info["start"])
    first = start - timedelta(days=h.WARMUP_DAYS)
    pool = sorted(set(names) - {"SPY"})
    with zipfile.ZipFile(info["zip_path"]) as archive:

        def read(t):
            n = names[t]
            member = h.Member(t, "etf" if "etfs/" in n else "stock", n)
            return [
                b
                for b in h.read_member(archive, member).bars
                if first <= b.bar_date <= date(2026, 12, 11)
            ]

        spy = read("SPY")
        print(header)
        for seed in range(8):
            ts = sorted(random.Random(seed).sample(pool, 300))
            pool = sorted(set(pool) - set(ts))
            if seed in seeds:
                compare(seed, {t: read(t) for t in ts}, spy, start)


if __name__ == "__main__":
    run_samples(compare, range(4), "sample filter candidates CAGR MDD Sharpe trades exposure win%")
