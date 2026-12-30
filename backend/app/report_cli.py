"""Publish the daily report without the server and print a ratios-only summary for Claude.

    scripts/daily-report.sh

User decision 2026-12-30: a scheduled Claude task runs this and reads what it prints, so the
output goes to Anthropic. `shared_summary` picks each field by name: tickers, percentages,
dates and flags only. Never add amounts, quantities, costs, prices, cash or the summary text.
"""

import json
import sys

from app.api.chart import record_forward
from app.config import load_settings
from app.providers.massive import MassiveClient, ProviderError, ProviderNotConfigured
from app.schemas.daily_report import DailyReport
from app.services.daily_report import STAGE_PCT
from app.services.overview import held_tickers
from app.services.report_publish import publish_daily_report


def _text(value) -> str | None:
    return None if value is None else str(value)


def shared_summary(report: DailyReport) -> dict:
    holdings = []
    for h in report.holdings:
        row = {
            "ticker": h.ticker,
            "change_pct": _text(h.change_pct),
            "gain_pct": _text(h.pnl_pct),
            "gain_at_peak_pct": _text(h.peak_pnl_pct),
            "from_peak_pct": _text(h.from_peak_pct),
            "peak_date": _text(h.peak_date),
            "missing": h.reason,
        }
        if h.stage:
            row["profit_step_pct"] = h.stage * STAGE_PCT
            row["review_selling_one_third"] = h.stage_new
        holdings.append(row)
    checks = []
    for c in report.checks:
        row = {"kind": c.kind, "ticker": c.ticker, "state": c.state, "reason": c.reason}
        if c.kind == "limit" and c.state == "hit":
            row |= {"weight_pct": _text(c.weight_pct), "limit_pct": _text(c.limit_pct)}
        if c.break_date:
            row["break_date"] = _text(c.break_date)
        checks.append(row)
    return {
        "report_date": _text(report.report_date),
        "previous_date": _text(report.previous_date),
        "status": report.status,
        "total_change_pct": _text(report.change.pct),
        "spy_change_pct": _text(report.change.spy_pct),
        "vs_spy_pct_points": _text(report.change.vs_spy),
        "holdings": holdings,
        "checks": checks,
        "notes": report.notes,
        "possible_split": report.split_tickers,
    }


def main(provider_factory=MassiveClient.from_env) -> int:
    """Failures print a fixed code only, so no local detail ends up in the output."""

    def fail(code: str) -> int:
        print(json.dumps({"error": code}))
        return 1

    try:
        cfg = load_settings()
        if cfg.demo:
            return fail("demo_mode")
        held = held_tickers(cfg.balance_db)
        if not held:
            return fail("no_holdings")
        report = publish_daily_report(cfg, provider_factory(), held, record=record_forward)
    except ProviderNotConfigured:
        return fail("massive_key_missing")
    except ProviderError:
        return fail("massive_unavailable")
    except Exception as error:
        return fail(f"failed_{type(error).__name__}")
    print(json.dumps(shared_summary(report), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
