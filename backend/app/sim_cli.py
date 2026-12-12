"""Trade simulation of the 6e rules on long Stooq history (docs/trade-sim-draft.md).

Run from backend/ after `history_cli scan`:
    ../.venv/bin/python -m app.sim_cli --count 300 --seed 0
Runs the rule and a random control, each with cost 0% / 0.1% and market filter off / on,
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

VARIANTS = [
    (picker, cost, market_filter)
    for picker in ("rule", "random")
    for cost in (Decimal(0), Decimal("0.1"))
    for market_filter in (False, True)
]


def _label(config: SimConfig) -> str:
    flt = "filter" if config.market_filter else "no-filter"
    return f"{config.picker:6} cost {config.cost_pct}% {flt}"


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
    for picker, cost, market_filter in VARIANTS:
        config = SimConfig(
            picker=picker, cost_pct=cost, market_filter=market_filter, seed=args.seed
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
