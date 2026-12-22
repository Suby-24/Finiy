"""Command-line backtests on long Stooq daily history and the forward record (no network).

Run from backend/:  ../.venv/bin/python -m app.history_cli --help
1. scan ZIP          read the downloaded Stooq US daily zip once and list liquid tickers
2. backtest          score buckets on a random liquid sample (all results shown)
3. validate          split validation; confirm-side results stay hidden until `confirm`
4. confirm RUN SET   reveal the confirm side of one weight set (once per run)
5. forward           show the forward record of the live scores (signal.sqlite3)
Results are rules applied to past prices, not investment advice. Stooq data is personal-use
only: the database and reports stay in data/private and are never committed.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path

from app.config import load_settings
from app.schemas.signal import BacktestResult, SignalWeights
from app.services.backtest_validation import run_validation
from app.services.forward_record import forward_summary
from app.services.signal_backtest import collect_samples, evaluate
from app.services.signal_score import DEFAULT_WEIGHTS, VARIABLES
from app.services.signal_store import (
    AlreadyConfirmed,
    confirm_validation,
    get_validation,
    initialize_signal_db,
    save_validation,
)
from app.services.stooq_history import (
    BENCHMARK,
    DEFAULT_START,
    REPORT_FOLDER,
    StooqFormatError,
    ensure_bars,
    load_history,
    meta,
    pick_tickers,
    sample_filter,
    scan,
    universe_counts,
)

DEFAULT_COUNT = 300
BUCKETS = ("high", "mid", "low")


def _weights(text: str) -> SignalWeights:
    parts = text.split("/")
    if len(parts) != len(VARIABLES):
        raise argparse.ArgumentTypeError("weights look like 0/0/0/30/70 (A1/A3/B1/B2/C1)")
    try:
        return SignalWeights(**dict(zip(VARIABLES, (int(p) for p in parts), strict=True)))
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def _weights_text(weights) -> str:
    data = weights if isinstance(weights, dict) else weights.model_dump()
    return "/".join(str(data[k]) for k in VARIABLES)


def _print_side(title: str, side: dict | None) -> None:
    if side is None:
        print(f"    {title}: not available")
        return
    for horizon, stats in side["stats"].items():
        cells = []
        for bucket in BUCKETS:
            s = stats[bucket]
            mean = "-" if s["mean"] is None else s["mean"]
            cells.append(f"{bucket} {mean} ({s['samples']}/{s['tickers']}t)")
        spread = (side.get("spread") or {}).get(horizon)
        tail = ""
        if spread:
            interval = f"[{spread['low']}, {spread['high']}]"
            tail = f" | spread {spread['spread']} {interval} {spread['verdict']}"
        print(f"    {title} {horizon}: " + ", ".join(cells) + tail)


def _load(count: int, seed: int, end: date | None) -> tuple[dict, list, date]:
    cfg = load_settings()
    info = meta(cfg.history_db)
    if "zip_path" not in info:
        raise StooqFormatError("No scan yet: run `scan ZIP` first")
    start = date.fromisoformat(info["start"])
    tickers = pick_tickers(cfg.history_db, count, seed)
    print(f"Picked {len(tickers)} liquid tickers (seed {seed}); loading bars from the zip...")
    missing = ensure_bars(cfg.history_db, [BENCHMARK, *tickers])
    if BENCHMARK in missing:
        raise StooqFormatError("SPY is not in the zip")
    bars = {t: load_history(cfg.history_db, t, end) for t in tickers}
    return bars, load_history(cfg.history_db, BENCHMARK, end), start


def _sets(extra: Sequence[SignalWeights]) -> list[SignalWeights]:
    return [SignalWeights(**DEFAULT_WEIGHTS), *extra]


def cmd_scan(args) -> int:
    cfg = load_settings()
    start = date.fromisoformat(args.start)
    counts = scan(
        Path(args.zip),
        cfg.history_db,
        start,
        progress=lambda n, total: print(f"  {n}/{total} files", flush=True),
    )
    print(
        f"Scanned {counts['files']} files: {counts['liquid']} liquid since {start}, "
        f"{counts['empty']} empty, {counts['bad_rows']} bad rows dropped."
    )
    return 0


def cmd_status(_args) -> int:
    cfg = load_settings()
    info = meta(cfg.history_db)
    if not info:
        print("No scan yet.")
        return 0
    print(f"Zip: {Path(info['zip_path']).name} ({int(info['zip_size']):,} bytes)")
    print(f"Start: {info['start']}  Scanned at: {info['scanned_at']}")
    for kind, (files, liquid) in universe_counts(cfg.history_db).items():
        print(f"  {kind}: {files} files, {liquid} liquid")
    return 0


def cmd_backtest(args) -> int:
    end = date.fromisoformat(args.end) if args.end else None
    bars, benchmark, start = _load(args.count, args.seed, end)
    print("Scoring weekly samples (this can take a few minutes)...", flush=True)
    samples, skipped, missing = collect_samples(bars, benchmark, sample_filter(start))
    dates = [s.as_of for s in samples]
    result = BacktestResult(
        tickers=list(bars),
        missing=missing,
        scored_samples=len(samples),
        skipped_samples=skipped,
        sample_from=min(dates) if dates else None,
        sample_to=max(dates) if dates else None,
        results=[evaluate(samples, w) for w in _sets(args.weights)],
    )
    data = result.model_dump(mode="json")
    print(
        f"Samples {data['scored_samples']} ({data['sample_from']}..{data['sample_to']}), "
        f"skipped {data['skipped_samples']}, tickers with samples "
        f"{len({s.ticker for s in samples})}"
    )
    for i, item in enumerate(data["results"]):
        print(f"  set {i}: {_weights_text(item['weights'])}")
        _print_side("all", item)
    _save_report("backtest", args, data)
    return 0


def cmd_validate(args) -> int:
    end = date.fromisoformat(args.end) if args.end else None
    bars, benchmark, start = _load(args.count, args.seed, end)
    print("Scoring weekly samples (this can take a few minutes)...", flush=True)
    run = run_validation(bars, benchmark, _sets(args.weights), sample_filter(start))
    cfg = load_settings()
    initialize_signal_db(cfg.history_db)
    run_id = save_validation(cfg.history_db, run, datetime.now(UTC))
    public = get_validation(cfg.history_db, run_id)
    print(f"Saved validation run {run_id}. Confirm-side results stay hidden until `confirm`.")
    _print_validation(public)
    return 0


def _print_validation(run: dict) -> None:
    print(
        f"Samples {run['scored_samples']} ({run['sample_from']}..{run['sample_to']}), "
        f"time boundary {run['splits']['time']['boundary']}"
    )
    for i, item in enumerate(run["results"]):
        print(f"  set {i}: {_weights_text(item['weights'])}")
        for method in ("tickers", "time"):
            _print_side(f"choose/{method}", item["choose"][method])
            confirm = (item.get("confirm") or {}).get(method)
            if confirm is not None:
                _print_side(f"confirm/{method}", confirm)


def cmd_confirm(args) -> int:
    cfg = load_settings()
    try:
        run = confirm_validation(cfg.history_db, args.run, args.set, datetime.now(UTC))
    except AlreadyConfirmed as error:
        print(f"Already confirmed: {error}")
        return 1
    except IndexError as error:
        print(f"Bad set index: {error}")
        return 1
    if run is None:
        print(f"No validation run {args.run}")
        return 1
    _print_validation(run)
    return 0


def cmd_forward(_args) -> int:
    """Forward record of the live scores: recorded on each bar refresh, judged 4 / 13 weeks on."""
    cfg = load_settings()
    summary = forward_summary(cfg.signal_db, cfg.market_db).model_dump(mode="json")
    if not summary["records"]:
        print("No forward records yet; they are added when daily bars are refreshed in the app.")
        return 0
    print(
        f"Records {summary['records']} (scored {summary['scored']}), "
        f"{summary['first_as_of']}..{summary['last_as_of']}"
    )
    for weights in summary["weights_used"]:
        print(f"Weights {_weights_text(SignalWeights(**weights))}")
    for horizon, h in summary["horizons"].items():
        print(f"  {horizon}: evaluated {h['evaluated']}, pending {h['pending']}")
        if h["evaluated"]:
            _print_side(
                "forward", {"stats": {horizon: h["stats"]}, "spread": {horizon: h["spread"]}}
            )
    return 0


def _save_report(kind: str, args, data: dict) -> None:
    cfg = load_settings()
    folder = cfg.data_dir / REPORT_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = folder / f"{kind}-{stamp}-seed{args.seed}-n{args.count}.json"
    path.write_text(json.dumps(data, indent=1))
    path.chmod(0o600)
    print(f"Report: {path.name} (in data/private/history_reports)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="history_cli", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("scan", help="Read the Stooq US daily zip and list liquid tickers")
    p.add_argument("zip")
    p.add_argument("--start", default=DEFAULT_START.isoformat(), help="first sample date")
    p.set_defaults(func=cmd_scan)

    sub.add_parser("status", help="Show the scanned zip and universe size").set_defaults(
        func=cmd_status
    )

    for name, func in (("backtest", cmd_backtest), ("validate", cmd_validate)):
        p = sub.add_parser(name, help=f"{name} on a random liquid sample")
        p.add_argument("--count", type=int, default=DEFAULT_COUNT)
        p.add_argument("--seed", type=int, default=0)
        p.add_argument("--end", help="last bar date (YYYY-MM-DD)")
        p.add_argument(
            "--weights",
            type=_weights,
            action="append",
            default=[],
            help="extra weight set A1/A3/B1/B2/C1, e.g. 25/25/25/10/15 (repeatable)",
        )
        p.set_defaults(func=func)

    p = sub.add_parser("confirm", help="Reveal the confirm side of one weight set (once)")
    p.add_argument("run", type=int)
    p.add_argument("set", type=int)
    p.set_defaults(func=cmd_confirm)

    sub.add_parser("forward", help="Show the forward record of the live scores").set_defaults(
        func=cmd_forward
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (StooqFormatError, FileNotFoundError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
