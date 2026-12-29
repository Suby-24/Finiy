"""Technical screen comparison. Default samples 4-7 exclude the first 1200 tickers."""

from collections import defaultdict

from app.compare_support import run_samples
from app.schemas.signal import SignalWeights
from app.services import stooq_history as h
from app.services import trade_sim as sim
from app.services.signal_score import DEFAULT_WEIGHTS
from app.services.support_strength import history, summarize
from app.services.technical import diagnostics, filters


def matched_spy(market, exposure_pct):
    """Daily constant weight, cash at zero, no costs. Descriptive, not tradable ex ante."""
    weight = float(exposure_pct) / 100
    calendar = market.calendar
    equity = peak = 1.0
    drawdown = 0.0
    for day, next_day in zip(calendar, calendar[1:], strict=False):
        change = float(market.spy_close[next_day]) / float(market.spy_close[day]) - 1
        equity *= 1 + weight * change
        peak = max(equity, peak)
        drawdown = min(drawdown, equity / peak - 1)
    days = (calendar[-1] - calendar[0]).days
    return round((equity ** (365.25 / days) - 1) * 100, 2), round(drawdown * 100, 2)


def compare(seed, bars, spy, start):
    m = sim.Market(bars, spy, SignalWeights(**DEFAULT_WEIGHTS), h.sample_filter(start))
    groups = defaultdict(lambda: defaultdict(list))
    events = {}
    for day, signals in m.signals.items():
        for s in signals:
            if not s.candidate:
                continue
            t = s.ticker
            i = m.index[t][day]
            if t not in events:
                events[t] = history(bars[t])
            strength = summarize(events[t], i, s.support)
            d = diagnostics(bars[t][max(0, i - 251) : i + 1], m.spy_close, s.support)
            for key, passed in filters(d, strength).items():
                group = groups[key]
                if passed:
                    group[day].append(s)
    for key, group in groups.items():
        m.signals = group
        r = sim.simulate(m, sim.SimConfig(exit_rule="atr_stop", atr_multiple=1))
        w, t = r.whole, r.trade_stats
        print(
            seed,
            key,
            w.start,
            w.end,
            w.cagr_pct,
            w.max_drawdown_pct,
            w.sharpe,
            t.trades,
            r.exposure_pct,
            t.win_rate_pct,
            w.spy_cagr_pct,
            w.spy_max_drawdown_pct,
            t.exits.get("data_end", 0),
            *matched_spy(m, r.exposure_pct),
            flush=True,
        )


if __name__ == "__main__":
    run_samples(
        compare,
        range(4, 8),
        "seed rule start end CAGR MDD Sharpe trades exposure win SPY SPY_MDD data_end "
        "matched_CAGR matched_MDD",
    )
