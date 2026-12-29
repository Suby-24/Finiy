"""Compare the baseline and twelve ATR variants on the original Stooq sample."""

from datetime import date

from app.history_cli import _load
from app.schemas.signal import SignalWeights
from app.schemas.trade_sim import SimConfig
from app.services.signal_score import DEFAULT_WEIGHTS
from app.services.stooq_history import sample_filter
from app.services.trade_sim import Market, simulate


def main():
    bars, spy, start = _load(300, 0, date(2026, 12, 11))
    market = Market(bars, spy, SignalWeights(**DEFAULT_WEIGHTS), sample_filter(start))
    configs = [SimConfig()]
    for entry, exit_rule in [
        ("original", "atr_stop"),
        ("original", "atr_trend"),
        ("near", "atr_trend"),
        ("pullback", "atr_trend"),
    ]:
        for multiple in (1, 1.5, 2):
            configs.append(SimConfig(entry_rule=entry, exit_rule=exit_rule, atr_multiple=multiple))
    print(market.calendar[0], market.calendar[-1], len(bars))
    print("entry exit ATR CAGR MDD Sharpe win% days trades exposure%")
    for cfg in configs:
        result = simulate(market, cfg)
        w, t = result.whole, result.trade_stats
        print(
            cfg.entry_rule,
            cfg.exit_rule,
            cfg.atr_multiple if cfg.exit_rule.startswith("atr") else "-",
            w.cagr_pct,
            w.max_drawdown_pct,
            w.sharpe,
            t.win_rate_pct,
            t.avg_hold_days,
            t.trades,
            result.exposure_pct,
            flush=True,
        )


if __name__ == "__main__":
    main()
