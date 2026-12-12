"""Long daily history from a Stooq bulk zip, for command-line backtests only (no network).

docs/stooq-history-draft.md (user choices 2026-12-13):
- The zip the user downloaded stays as is; files are read from it without extracting.
- Bars go to a separate database (Settings.history_db), never the market cache or the screens.
- Universe: US stocks and ETFs that were liquid at least once since the start date.
  Liquid on a day = 60-bar average dollar volume (close x volume) >= $20M and close >= $5.
- A run picks `count` tickers at random (sorted list, random.Random(seed)) and keeps only
  weekly samples that are liquid on their own date, so no future information is used.
Stooq data is for personal use only: nothing here is uploaded or committed.
"""

import random
import re
import sqlite3
import zipfile
from collections.abc import Iterable, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.schemas.chart import DailyBar
from app.schemas.signal import BacktestResult

HEADER = "<TICKER>,<PER>,<DATE>,<TIME>,<OPEN>,<HIGH>,<LOW>,<CLOSE>,<VOL>,<OPENINT>"
US_PREFIX = "data/daily/us/"
BENCHMARK = "SPY"
LIQUID_BARS = 60
MIN_DOLLAR_VOLUME = Decimal(20_000_000)
MIN_CLOSE = Decimal(5)
DEFAULT_START = date(2000, 1, 1)
WARMUP_DAYS = 730  # bars kept before the start date: 252-bar scores and the 12-month return

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS history_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS history_universe ("
    " ticker TEXT PRIMARY KEY, kind TEXT NOT NULL, member TEXT NOT NULL,"
    " first_date TEXT NOT NULL, last_date TEXT NOT NULL, rows INTEGER NOT NULL,"
    " liquid INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS history_bars ("
    " ticker TEXT NOT NULL, bar_date TEXT NOT NULL, open TEXT NOT NULL, high TEXT NOT NULL,"
    " low TEXT NOT NULL, close TEXT NOT NULL, volume TEXT NOT NULL,"
    " PRIMARY KEY (ticker, bar_date)) WITHOUT ROWID",
)


class StooqFormatError(ValueError):
    """The zip or a file in it does not look like a Stooq daily ASCII file."""


@dataclass(frozen=True)
class Member:
    ticker: str
    kind: str  # "stock" | "etf"
    name: str  # path inside the zip


@dataclass(frozen=True)
class ParsedFile:
    bars: list[DailyBar]
    bad_rows: int


def member_of(name: str) -> Member | None:
    """US daily file inside the zip, e.g. 'data/daily/us/nasdaq stocks/1/aapl.us.txt'."""
    if not name.startswith(US_PREFIX) or not name.endswith(".us.txt"):
        return None
    folder = name[len(US_PREFIX) :].split("/", 1)[0]
    if folder.endswith("etfs"):
        kind = "etf"
    elif folder.endswith("stocks"):
        kind = "stock"
    else:
        return None
    ticker = name.rsplit("/", 1)[-1][: -len(".us.txt")].upper()
    return Member(ticker=ticker, kind=kind, name=name)


def parse_lines(lines: Iterable[str], ticker: str) -> ParsedFile:
    """Daily rows to bars, oldest first. Rows with bad or non-positive prices are dropped."""
    iterator = iter(lines)
    header = next(iterator, "").strip()
    if header == "":  # some files in the zip are empty
        return ParsedFile(bars=[], bad_rows=0)
    if header != HEADER:
        raise StooqFormatError(f"Unexpected header for {ticker}: {header[:80]!r}")
    by_date: dict[date, DailyBar] = {}
    bad = 0
    for line in iterator:
        line = line.strip()
        if not line:
            continue
        parts = line.split(",")
        if len(parts) != 10 or parts[1] != "D":
            bad += 1
            continue
        try:
            day = datetime.strptime(parts[2], "%Y%m%d").date()
            o, h, lo, c, v = (Decimal(x) for x in parts[4:9])
            bar = DailyBar(
                ticker=ticker,
                bar_date=day,
                open=o,
                high=h,
                low=lo,
                close=c,
                volume=v,
                source="stooq",
            )
        except (ValueError, InvalidOperation):
            bad += 1
            continue
        if not (bar.low <= min(bar.open, bar.close) and bar.high >= max(bar.open, bar.close)):
            bad += 1
            continue
        by_date[day] = bar
    return ParsedFile(bars=[by_date[d] for d in sorted(by_date)], bad_rows=bad)


def read_member(archive: zipfile.ZipFile, member: Member) -> ParsedFile:
    with archive.open(member.name) as raw:
        return parse_lines((b.decode("ascii", "replace") for b in raw), member.ticker)


def liquid_flags(bars: Sequence[DailyBar]) -> list[bool]:
    """Per bar: 60-bar average dollar volume >= $20M and close >= $5 (rolling sum)."""
    flags = [False] * len(bars)
    total = Decimal(0)
    dollars = [b.close * b.volume for b in bars]
    for i, bar in enumerate(bars):
        total += dollars[i]
        if i >= LIQUID_BARS:
            total -= dollars[i - LIQUID_BARS]
        if i >= LIQUID_BARS - 1:
            flags[i] = bar.close >= MIN_CLOSE and total >= MIN_DOLLAR_VOLUME * LIQUID_BARS
    return flags


def is_liquid(bars: Sequence[DailyBar], i: int) -> bool:
    """Eligibility of the weekly sample at index i, using bars up to i only."""
    if i < LIQUID_BARS - 1 or bars[i].close < MIN_CLOSE:
        return False
    window = bars[i - LIQUID_BARS + 1 : i + 1]
    return sum((b.close * b.volume for b in window), Decimal(0)) >= MIN_DOLLAR_VOLUME * LIQUID_BARS


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    new = not db_path.exists()
    connection = sqlite3.connect(db_path)
    if new:
        db_path.chmod(0o600)
    for statement in _SCHEMA:
        connection.execute(statement)
    return connection


def _members(archive: zipfile.ZipFile) -> list[Member]:
    members = [m for m in (member_of(n) for n in archive.namelist()) if m is not None]
    if not members:
        raise StooqFormatError(f"No US daily files under {US_PREFIX!r} in the zip")
    return members


def scan(
    zip_path: Path, db_path: Path, start: date = DEFAULT_START, progress=None
) -> dict[str, int]:
    """Read every US file once and record which tickers were liquid since `start`."""
    zip_path = Path(zip_path)
    rows = []
    counts = {"files": 0, "liquid": 0, "bad_rows": 0, "empty": 0}
    with zipfile.ZipFile(zip_path) as archive:
        members = _members(archive)
        for n, member in enumerate(members, 1):
            parsed = read_member(archive, member)
            counts["files"] += 1
            counts["bad_rows"] += parsed.bad_rows
            if not parsed.bars:
                counts["empty"] += 1
                continue
            flags = liquid_flags(parsed.bars)
            liquid = any(f for f, b in zip(flags, parsed.bars, strict=True) if b.bar_date >= start)
            counts["liquid"] += liquid
            rows.append(
                (
                    member.ticker,
                    member.kind,
                    member.name,
                    parsed.bars[0].bar_date.isoformat(),
                    parsed.bars[-1].bar_date.isoformat(),
                    len(parsed.bars),
                    int(liquid),
                )
            )
            if progress and n % 500 == 0:
                progress(n, len(members))
    with closing(_connect(db_path)) as connection, connection:
        connection.execute("DELETE FROM history_universe")
        connection.executemany(
            "INSERT OR REPLACE INTO history_universe VALUES (?, ?, ?, ?, ?, ?, ?)", rows
        )
        connection.execute("DELETE FROM history_bars")  # bars from an older zip are dropped
        meta = {
            "zip_path": str(zip_path.resolve()),
            "zip_size": str(zip_path.stat().st_size),
            "start": start.isoformat(),
            "scanned_at": datetime.now(UTC).isoformat(),
        }
        connection.executemany("INSERT OR REPLACE INTO history_meta VALUES (?, ?)", meta.items())
    return counts


def meta(db_path: Path) -> dict[str, str]:
    if not Path(db_path).exists():
        return {}
    with closing(_connect(db_path)) as connection:
        return dict(connection.execute("SELECT key, value FROM history_meta").fetchall())


def pick_tickers(db_path: Path, count: int, seed: int) -> list[str]:
    """`count` liquid tickers (benchmark excluded) drawn from the sorted list with the seed."""
    with closing(_connect(db_path)) as connection:
        tickers = [
            r[0]
            for r in connection.execute(
                "SELECT ticker FROM history_universe WHERE liquid = 1 ORDER BY ticker"
            )
            if r[0] != BENCHMARK
        ]
    if count >= len(tickers):
        return tickers
    return sorted(random.Random(seed).sample(tickers, count))


def _stored(connection: sqlite3.Connection, ticker: str) -> bool:
    query = "SELECT 1 FROM history_bars WHERE ticker = ? LIMIT 1"
    return connection.execute(query, (ticker,)).fetchone() is not None


def ensure_bars(db_path: Path, tickers: Sequence[str]) -> list[str]:
    """Copy bars for tickers not stored yet from the scanned zip. Returns tickers not found."""
    info = meta(db_path)
    if "zip_path" not in info:
        raise StooqFormatError("Run scan first")
    start = date.fromisoformat(info["start"])
    keep_from = date.fromordinal(start.toordinal() - WARMUP_DAYS)
    with closing(_connect(db_path)) as connection:
        names = dict(connection.execute("SELECT ticker, member FROM history_universe").fetchall())
        todo = [t for t in tickers if not _stored(connection, t)]
    missing = [t for t in todo if t not in names]
    with zipfile.ZipFile(info["zip_path"]) as archive, closing(_connect(db_path)) as connection:
        for ticker in todo:
            if ticker not in names:
                continue
            kind = "etf" if "etfs/" in names[ticker] else "stock"
            parsed = read_member(archive, Member(ticker=ticker, kind=kind, name=names[ticker]))
            with connection:
                connection.executemany(
                    "INSERT OR REPLACE INTO history_bars VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            ticker,
                            b.bar_date.isoformat(),
                            str(b.open),
                            str(b.high),
                            str(b.low),
                            str(b.close),
                            str(b.volume),
                        )
                        for b in parsed.bars
                        if b.bar_date >= keep_from
                    ],
                )
    return missing


def load_history(db_path: Path, ticker: str, end: date | None = None) -> list[DailyBar]:
    with closing(_connect(db_path)) as connection:
        rows = connection.execute(
            "SELECT bar_date, open, high, low, close, volume FROM history_bars"
            " WHERE ticker = ? AND (? IS NULL OR bar_date <= ?) ORDER BY bar_date",
            (ticker, end and end.isoformat(), end and end.isoformat()),
        ).fetchall()
    return [
        DailyBar(
            ticker=ticker,
            bar_date=date.fromisoformat(r[0]),
            open=Decimal(r[1]),
            high=Decimal(r[2]),
            low=Decimal(r[3]),
            close=Decimal(r[4]),
            volume=Decimal(r[5]),
            source="stooq",
        )
        for r in rows
    ]


def sample_filter(start: date):
    """Eligibility for weekly samples: on or after `start` and liquid on that day."""

    def eligible(bars: Sequence[DailyBar], i: int) -> bool:
        return bars[i].bar_date >= start and is_liquid(bars, i)

    return eligible


def universe_counts(db_path: Path) -> dict[str, tuple[int, int]]:
    """kind -> (files, liquid since the start date)."""
    with closing(_connect(db_path)) as connection:
        rows = connection.execute(
            "SELECT kind, COUNT(*), SUM(liquid) FROM history_universe GROUP BY kind"
        ).fetchall()
    return {kind: (files, liquid or 0) for kind, files, liquid in rows}


# --- saved backtest reports (read-only view on the results page) ---

REPORT_FOLDER = "history_reports"  # under Settings.data_dir; written by app.history_cli
_REPORT_NAME = re.compile(r"^backtest-(\d{8}T\d{6}Z)-seed(\d+)-n(\d+)\.json$")


def list_reports(folder: Path) -> tuple[list[dict], int]:
    """Saved `backtest` reports, newest first, and the count of unreadable ones skipped.

    Only names matching the CLI pattern directly in `folder` are read; paths are not returned.
    """
    reports: list[dict] = []
    skipped = 0
    if not folder.is_dir():
        return reports, skipped
    for path in folder.iterdir():
        match = _REPORT_NAME.match(path.name)
        if match is None or not path.is_file():
            continue
        try:
            result = BacktestResult.model_validate_json(path.read_text())
        except (OSError, ValueError):
            skipped += 1
            continue
        created = datetime.strptime(match.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        reports.append(
            {
                "name": path.name,
                "created_at": created,
                "seed": int(match.group(2)),
                "count": int(match.group(3)),
                "result": result,
            }
        )
    reports.sort(key=lambda r: (r["created_at"], r["name"]), reverse=True)
    return reports, skipped
