"""Offline 10-K snapshots. Never use a comparative from a future filing."""

import gzip
import json
import sqlite3
from bisect import bisect_right
from collections import defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal

from app.services import financial_parser as parser
from app.services.financial_metrics import compute
from app.services.financial_score import score

D = date.fromisoformat
SPLIT = "StockholdersEquityNoteStockSplitConversionRatio1"
TAGS = set(" ".join(parser.TAGS.values()).split()) | {
    parser.CAPEX_FALLBACK,
    parser.TOTAL_EQUITY,
    parser.SHARES_ISSUED,
    parser.TREASURY_SHARES,
    SPLIT,
    "ProfitLoss",
    *parser.MEZZANINE.split(),
}
ANCHORS = set(parser.TAGS["revenue"].split()) | {
    "NetIncomeLoss",
    "ProfitLoss",
    "OperatingIncomeLoss",
    "NetCashProvidedByUsedInOperatingActivities",
}


def filings(raw):
    """Recover the latest annual period corroborated by multiple flow tags."""
    batches = defaultdict(list)
    ends = defaultdict(lambda: defaultdict(set))
    for tag, entry in raw["facts"]["us-gaap"].items():
        if tag not in TAGS:
            continue
        for unit, facts in entry["units"].items():
            for f in facts:
                if f["form"] != "10-K" or f["end"] > f["filed"]:
                    continue
                key = f["filed"], f["accn"]
                batches[key].append((tag, unit, f))
                if tag in ANCHORS and unit == "USD" and f.get("start"):
                    if 350 <= (D(f["end"]) - D(f["start"])).days <= 380:
                        ends[key][f["end"]].add(tag)
    for key in sorted(batches):
        end = max((e for e, tags in ends[key].items() if len(tags) >= 2), default=None)
        if end and (D(key[0]) - D(end)).days > 365:
            end = None
        yield *key, end, batches[key]


def quality(data):
    years = data["years"]
    for i, y in enumerate(years[:5]):
        prev = years[i + 1] if i + 1 < len(years) else None
        metrics, states = compute(y, prev)
        if prev and (
            any(prev["end"] < x <= y["end"] for x in data["splits"])
            or any("EPS" in msg for msg in y["issues"] + prev["issues"])
        ):
            metrics["diluted_eps_growth"] = None
            states["diluted_eps_growth"] = "분할 확인 필요"
        y.update(metrics=metrics, states=states)
    result = score(years[:5], False)["quality"]
    if len(years) < 3:
        result["score"] = None
        result["held_reasons"].append("3개년 미만")
    return result


def snapshots(ticker, raw):
    gaap = {}
    docs = {}
    for filed, acc, end, batch in filings(raw):
        if end is None or (docs and end <= max(docs)):
            yield filed, acc, end, None, {"score": None, "held_reasons": ["결산일 확인 필요"]}
            continue
        for tag, unit, f in batch:
            gaap.setdefault(tag, {"units": {}})["units"].setdefault(unit, []).append(f)
        docs[end] = (filed, acc)
        # Company Facts has no primary document names. Discard the parser's URL.
        recent = dict(
            form=["10-K"] * len(docs),
            reportDate=list(docs),
            filingDate=[v[0] for v in docs.values()],
            accessionNumber=[v[1] for v in docs.values()],
            primaryDocument=["unknown.htm"] * len(docs),
        )
        meta = dict(cik=raw["cik"], name=raw["entityName"], filings=dict(recent=recent))
        try:
            data = parser.parse(ticker, meta, {"facts": {"us-gaap": gaap}})
        except ValueError as exc:
            yield filed, acc, end, None, {"score": None, "held_reasons": [str(exc)]}
            continue
        assert data["years"][0]["accession"] == acc
        result = quality(data)
        row = data["years"][0]
        row.pop("url")
        yield filed, acc, end, row, result


def build(path, folder, tickers, calendar):
    """Rebuild only the two derived history tables in one transaction."""
    history = {}
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS financial_filings("
            "ticker,cik,accn,period_end,filed,payload,PRIMARY KEY(ticker,accn))"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS financial_scores("
            "ticker,accn,available,quality,details,PRIMARY KEY(ticker,accn))"
        )
        db.execute("DELETE FROM financial_filings")
        db.execute("DELETE FROM financial_scores")
        for t in sorted(tickers):
            with gzip.open(folder / f"{t}.json.gz") as file:
                raw = json.load(file, parse_float=Decimal)
            records = []
            for filed, acc, end, row, result in snapshots(t, raw):
                i = bisect_right(calendar, D(filed))
                if i >= len(calendar):
                    continue
                available = calendar[i]
                db.execute(
                    "INSERT INTO financial_filings VALUES(?,?,?,?,?,?)",
                    (t, raw["cik"], acc, end, filed, json.dumps(row, ensure_ascii=False)),
                )
                db.execute(
                    "INSERT INTO financial_scores VALUES(?,?,?,?,?)",
                    (
                        t,
                        acc,
                        available.isoformat(),
                        result["score"],
                        json.dumps(result, ensure_ascii=False),
                    ),
                )
                records.append((available, D(end) if end else None, result["score"]))
            history[t] = records
    return history


def at(records, day):
    for available, end, value in reversed(records):
        if available <= day:
            if value is not None and end and 0 <= (day - end).days <= 460:
                return Decimal(value)
            break
    return None
