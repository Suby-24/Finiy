"""Local command-line entry point for this phase (no HTTP API added).

Run from the project root:  .venv/bin/python -m app.cli --help
Only `prices-refresh` and `news --refresh` contact the network (Massive), sending tickers only.
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from app.providers.massive import MassiveClient, ProviderError
from app.services.balance_store import initialize_balance_db, load_balance
from app.services.csv_import import apply_csv_import, preview_csv_import
from app.services.market_cache import initialize_market_db, set_manual_price
from app.services.news import collect_news
from app.services.portfolio_report import build_portfolio_report
from app.services.prices import refresh_prices

DEFAULT_BALANCE_DB = Path("data/private/finiy.sqlite3")
DEFAULT_MARKET_DB = Path("data/private/market_cache.sqlite3")


def _print_preview(preview) -> None:
    for issue in preview.errors:
        where = f"row {issue.row}" if issue.row else "input"
        field = f" [{issue.field}]" if issue.field else ""
        print(f"ERROR {where}{field}: {issue.message}")
    if not preview.ok:
        return
    balance = preview.balance
    print(f"Balance date: {balance.balance_date}  Cash (USD): {balance.cash}")
    if preview.had_existing_balance:
        print(f"Current stored cash (USD): {preview.old_cash}")
    for change in preview.changes:
        print(
            f"  {change.change:<9} {change.ticker:<8} "
            f"qty {change.old_quantity} -> {change.new_quantity}  "
            f"avg cost {change.old_average_cost} -> {change.new_average_cost}"
        )
    for warning in preview.warnings:
        print(f"WARNING: {warning.message}")


def cmd_import_csv(args, ask: Callable[[str], str]) -> int:
    data = Path(args.csv).read_bytes()
    preview = preview_csv_import(
        data, cash=args.cash, balance_date=args.date, db_path=args.balance_db
    )
    _print_preview(preview)
    if not preview.ok:
        print("Nothing saved.")
        return 1
    answer = ask("Replace the whole stored balance with this preview? Type 'yes' to save: ")
    if answer.strip() != "yes":
        print("Cancelled. Nothing saved.")
        return 1
    initialize_balance_db(args.balance_db)
    stored = apply_csv_import(args.balance_db, preview, confirm=True)
    print(f"Saved {len(stored.holdings)} holdings at {stored.updated_at.isoformat()} (backup made)")
    return 0


def cmd_balance(args) -> int:
    balance = load_balance(args.balance_db)
    print("No stored balance." if balance is None else balance.model_dump_json(indent=2))
    return 0


def cmd_price_set(args) -> int:
    initialize_market_db(args.market_db)
    quote = set_manual_price(args.market_db, args.ticker, args.price, args.date)
    print(f"Manual price saved: {quote.ticker} {quote.price} USD on {quote.price_date}")
    return 0


def _tickers(args) -> list[str]:
    if args.tickers:
        return args.tickers
    balance = load_balance(args.balance_db)
    return [h.ticker for h in balance.holdings] if balance else []


def cmd_prices_refresh(args) -> int:
    tickers = _tickers(args)
    if not tickers:
        print("No tickers to refresh.")
        return 1
    client = MassiveClient.from_env()
    initialize_market_db(args.market_db)
    print(f"Requesting previous close from Massive for: {', '.join(tickers)} (tickers only)")
    failed = 0
    for result in refresh_prices(args.market_db, tickers, client):
        if result.status == "updated":
            q = result.quote
            print(f"  {q.ticker}: {q.price} USD close of {q.price_date} (source {q.source})")
        else:
            failed += 1
            kept = result.cached
            hint = (
                f"cached {kept.price} USD from {kept.price_date} ({kept.source})"
                if kept
                else "no cached price; use price-set"
            )
            print(f"  {result.ticker}: FAILED ({result.error}); {hint}")
    return 1 if failed else 0


def _limits(values: Sequence[str] | None) -> dict[str, str]:
    limits = {}
    for value in values or []:
        ticker, sep, pct = value.partition("=")
        if not sep:
            raise ValueError("Use --limit TICKER=PERCENT")
        limits[ticker] = pct
    return limits


def cmd_report(args) -> int:
    report = build_portfolio_report(
        args.balance_db,
        args.market_db,
        weight_limits=_limits(args.limit),
        default_limit=args.default_limit,
    )
    print(report.model_dump_json(indent=2))
    return 0 if report.status == "complete" else 1


def cmd_news(args) -> int:
    tickers = _tickers(args)
    provider = None
    if args.refresh:
        provider = MassiveClient.from_env()
        initialize_market_db(args.market_db)
    results = collect_news(args.market_db, tickers, provider, days=args.days, force=args.force)
    for result in results:
        print(
            f"== {result.ticker}: {result.status}, {len(result.items)} items "
            f"({result.window_start:%Y-%m-%d} to {result.window_end:%Y-%m-%d} UTC)"
            + (f" — {result.error}" if result.error else "")
        )
        for item in result.items:
            scope = (
                "title only" if item.content_scope == "title_only" else "title + provided summary"
            )
            print(f"  {item.published_at:%Y-%m-%d %H:%M}Z  {item.title}")
            print(f"    {item.publisher or 'unknown publisher'} | {scope} | {item.url}")
            if item.description:
                print(f"    Provided summary: {item.description}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__)
    parser.add_argument("--balance-db", type=Path, default=DEFAULT_BALANCE_DB)
    parser.add_argument("--market-db", type=Path, default=DEFAULT_MARKET_DB)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("import-csv", help="Preview a holdings CSV, then save after typing 'yes'")
    p.add_argument("csv")
    p.add_argument("--cash", required=True, help="USD cash, e.g. 1200.50")
    p.add_argument("--date", required=True, help="Balance date YYYY-MM-DD")

    sub.add_parser("balance", help="Show the stored balance")

    p = sub.add_parser("price-set", help="Enter a manual USD daily price")
    p.add_argument("ticker")
    p.add_argument("price")
    p.add_argument("date", help="Trading date YYYY-MM-DD")

    p = sub.add_parser("prices-refresh", help="NETWORK: fetch previous close from Massive")
    p.add_argument("tickers", nargs="*")

    p = sub.add_parser("report", help="Value the stored balance with cached prices")
    p.add_argument("--limit", action="append", help="Per-ticker cap, e.g. AAPL=25")
    p.add_argument("--default-limit", help="Cap for tickers without their own limit")

    p = sub.add_parser("news", help="Show cached news; --refresh contacts Massive")
    p.add_argument("tickers", nargs="*")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--refresh", action="store_true", help="NETWORK: fetch from Massive")
    p.add_argument("--force", action="store_true", help="Ignore cache freshness on refresh")
    return parser


def main(argv: Sequence[str] | None = None, ask: Callable[[str], str] = input) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "import-csv":
            return cmd_import_csv(args, ask)
        handler = {
            "balance": cmd_balance,
            "price-set": cmd_price_set,
            "prices-refresh": cmd_prices_refresh,
            "report": cmd_report,
            "news": cmd_news,
        }[args.command]
        return handler(args)
    except (ValueError, PermissionError, FileNotFoundError, ProviderError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
