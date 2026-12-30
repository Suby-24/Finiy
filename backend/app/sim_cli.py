"""Trade simulation of the 6e rules on long Stooq history (docs/done/trade-sim-draft.md).

Run from backend/ after `history_cli scan`:
    ../.venv/bin/python -m app.sim_cli --count 300 --seed 0
Runs every exit rule (spike / overheat: every --spike-days x --spike-pct, every --overheat-k)
for the rule and a random control, market filter off / on, at one cost,
prints a summary and saves a JSON report in data/private/history_reports/.
Rules applied to past prices, not investment advice. No network.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal

from app.config import load_settings
from app.history_cli import _load, _weights, _weights_text
from app.schemas.signal import SignalWeights
from app.schemas.trade_sim import SimConfig
from app.services.signal_score import DEFAULT_WEIGHTS
from app.services.stooq_history import REPORT_FOLDER, StooqFormatError, sample_filter
from app.services.trade_sim import Market, simulate

EXITS = ("sell_review", "support_break", "support_sma50", "trailing", "spike", "overheat", "hold")


def _variants(exit_rule: str, args: argparse.Namespace) -> list[dict]:
    """Rule parameter sets to run: every N x X for spike, every k for overheat."""
    if exit_rule == "spike":
        return [{"spike_days": n, "spike_pct": x} for n in args.spike_days for x in args.spike_pct]
    if exit_rule == "overheat":
        return [{"overheat_k": k} for k in args.overheat_k]
    return [{}]


def _label(config: SimConfig) -> str:
    flt = "filter" if config.market_filter else "no-filter"
    cap = f"cap {config.max_hold_days}d" if config.max_hold_days else "no-cap"
    rule = config.exit_rule
    if rule == "spike":
        rule = f"spike {config.spike_days}d/{config.spike_pct}%"
    elif rule == "overheat":
        rule = f"overheat k{config.overheat_k}"
    return f"{rule:17} {cap:9} {config.picker:6} cost {config.cost_pct}% {flt}"


def _print(config: SimConfig, result) -> None:
    w, t = result.whole, result.trade_stats
    print(
        f"{_label(config):32} CAGR {w.cagr_pct:>6}%  vol {w.volatility_pct:>5}%  "
        f"sharpe {w.sharpe}  MDD {w.max_drawdown_pct}%  exposure {result.exposure_pct}%  "
        f"trades {t.trades}  win {t.win_rate_pct}%  avg +{t.avg_win_pct}/{t.avg_loss_pct}  "
        f"exp {t.expectancy_pct}%  hold {t.avg_hold_days}d  exits {t.exits}"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sim_cli", description=__doc__.split("\n")[0])
    parser.add_argument("--count", type=int, default=300)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--end", help="last bar date (YYYY-MM-DD)")
    parser.add_argument("--weights", type=_weights, help="A1/A3/B1/B2/C1, default 0/0/0/30/70")
    parser.add_argument("--cost", type=Decimal, default=Decimal("0.1"), help="cost per side in %%")
    parser.add_argument("--exits", nargs="+", choices=EXITS, default=list(EXITS))
    parser.add_argument(
        "--max-hold", type=int, default=182, help="calendar days, 0 for no cap (default 182)"
    )
    parser.add_argument("--spike-days", type=int, nargs="+", default=[20], help="trading days")
    parser.add_argument("--spike-pct", type=Decimal, nargs="+", default=[Decimal(15)])
    parser.add_argument("--overheat-k", type=Decimal, nargs="+", default=[Decimal("2.5")])
    args = parser.parse_args(argv)
    weights = args.weights or SignalWeights(**DEFAULT_WEIGHTS)
    try:
        bars, benchmark, start = _load(
            args.count, args.seed, date.fromisoformat(args.end) if args.end else None
        )
    except (StooqFormatError, FileNotFoundError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    print(f"Scoring weekly signals with weights {_weights_text(weights)}...", flush=True)
    market = Market(bars, benchmark, weights, sample_filter(start))
    print(f"Days {market.calendar[0]}..{market.calendar[-1]}, signal weeks {len(market.signals)}")
    runs = []
    for exit_rule in args.exits:
        for params in _variants(exit_rule, args):
            for picker in ("rule", "random"):
                for market_filter in (False, True):
                    config = SimConfig(
                        picker=picker,
                        exit_rule=exit_rule,
                        cost_pct=args.cost,
                        market_filter=market_filter,
                        seed=args.seed,
                        max_hold_days=args.max_hold or None,
                        **params,
                    )
                    result = simulate(market, config)
                    _print(config, result)
                    runs.append(result.model_dump(mode="json"))
    w = runs[0]["whole"]
    print(f"{'SPY hold':32} CAGR {w['spy_cagr_pct']:>6}%  MDD {w['spy_max_drawdown_pct']}%")

    cfg = load_settings()
    folder = cfg.data_dir / REPORT_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = folder / f"simulate-{stamp}-seed{args.seed}-n{args.count}.json"
    report = {"tickers": list(bars), "weights": weights.as_dict(), "runs": runs}
    path.write_text(json.dumps(report, indent=1))
    path.chmod(0o600)
    print(f"Report: {path.name} (in data/private/history_reports)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
