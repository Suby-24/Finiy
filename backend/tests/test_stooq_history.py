"""Stooq bulk-zip history on a synthetic zip (no network, not real prices)."""

import zipfile
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest

from app import history_cli
from app.services.stooq_history import (
    HEADER,
    StooqFormatError,
    ensure_bars,
    is_liquid,
    liquid_flags,
    load_history,
    member_of,
    meta,
    parse_lines,
    pick_tickers,
    scan,
    universe_counts,
)

START = date(2020, 1, 1)


def _rows(ticker: str, closes, volume=1_000_000) -> list[str]:
    lines, day = [HEADER], date(2018, 1, 1)
    for close in closes:
        while day.weekday() >= 5:
            day += timedelta(days=1)
        c = D(str(close))
        lines.append(f"{ticker}.US,D,{day:%Y%m%d},000000,{c},{c + 1},{c - D('0.5')},{c},{volume},0")
        day += timedelta(days=1)
    return lines


def _wave(n: int, base: int = 50) -> list[int]:
    return [base + abs(i % 40 - 20) for i in range(n)]


def make_zip(path: Path) -> Path:
    files = {
        "data/daily/us/nyse etfs/1/spy.us.txt": _rows("SPY", _wave(1000, 300)),
        "data/daily/us/nasdaq stocks/1/big.us.txt": _rows("BIG", _wave(1000)),  # ~$60M/day
        "data/daily/us/nyse stocks/1/tiny.us.txt": _rows("TINY", _wave(1000), volume=100),
        "data/daily/us/nyse stocks/1/cheap.us.txt": _rows("CHEAP", [3] * 1000, 10**9),
        "data/daily/us/nasdaq etfs/1/fund.us.txt": _rows("FUND", _wave(1000)),
        "data/daily/us/nyse stocks/1/empty.us.txt": [HEADER],
        "data/daily/us/nyse stocks/1/zero.us.txt": [],
        "data/daily/world/x.txt": ["ignored"],
    }
    with zipfile.ZipFile(path, "w") as archive:
        for name, lines in files.items():
            archive.writestr(name, "\r\n".join(lines) + "\r\n")
    return path


@pytest.fixture
def scanned(tmp_path: Path):
    archive = make_zip(tmp_path / "d_us_txt.zip")
    db = tmp_path / "history.sqlite3"
    counts = scan(archive, db, START)
    return db, counts


def test_member_of() -> None:
    m = member_of("data/daily/us/nasdaq etfs/2/qqq.us.txt")
    assert m and m.ticker == "QQQ" and m.kind == "etf"
    assert member_of("data/daily/us/nyse stocks/1/brk-b.us.txt").ticker == "BRK-B"
    assert member_of("data/daily/world/currencies/eurusd.txt") is None


def test_parse_drops_bad_rows_and_checks_header() -> None:
    lines = [
        HEADER,
        "AAA.US,D,20200102,000000,10,11,9,10.5,100.25,0",
        "AAA.US,D,20200103,000000,0,1,0,0,5,0",  # non-positive prices
        "AAA.US,D,20200106,000000,10,9,8,10,5,0",  # high below close
        "AAA.US,D,2020010X,000000,10,11,9,10,5,0",
        "",
    ]
    parsed = parse_lines(lines, "AAA")
    assert [b.bar_date for b in parsed.bars] == [date(2020, 1, 2)]
    assert parsed.bars[0].volume == D("100.25") and parsed.bars[0].source == "stooq"
    assert parsed.bad_rows == 3
    with pytest.raises(StooqFormatError):
        parse_lines(["Date,Open"], "AAA")


def test_liquidity_rules() -> None:
    bars = parse_lines(_rows("BIG", _wave(100)), "BIG").bars
    flags = liquid_flags(bars)
    assert flags[:59] == [False] * 59 and all(flags[59:])
    assert all(is_liquid(bars, i) == flags[i] for i in range(len(bars)))
    cheap = parse_lines(_rows("CHEAP", [3] * 100, 10**9), "CHEAP").bars
    assert not any(liquid_flags(cheap))


def test_scan_universe_and_pick(scanned) -> None:
    db, counts = scanned
    assert counts == {"files": 7, "liquid": 3, "bad_rows": 0, "empty": 2}
    assert universe_counts(db) == {"etf": (2, 2), "stock": (3, 1)}
    assert meta(db)["start"] == "2020-01-01"
    assert pick_tickers(db, 10, 0) == ["BIG", "FUND"]  # SPY excluded
    one = pick_tickers(db, 1, 0)
    assert one == pick_tickers(db, 1, 0) and len(one) == 1


def test_ensure_and_load_keep_warmup_only(scanned) -> None:
    db, _ = scanned
    assert ensure_bars(db, ["SPY", "BIG", "NOPE"]) == ["NOPE"]
    bars = load_history(db, "BIG")
    assert bars[0].bar_date >= date(2018, 1, 1) and bars[-1].close > 0
    assert load_history(db, "BIG", end=date(2019, 1, 1))[-1].bar_date <= date(2019, 1, 1)
    assert ensure_bars(db, ["BIG"]) == []  # already stored


def test_cli_backtest_validate_confirm(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("FINIY_DATA_DIR", str(tmp_path / "private"))
    archive = make_zip(tmp_path / "d_us_txt.zip")
    assert history_cli.main(["scan", str(archive), "--start", "2020-01-01"]) == 0
    assert history_cli.main(["status"]) == 0
    assert history_cli.main(["backtest", "--count", "5", "--weights", "25/25/25/10/15"]) == 0
    out = capsys.readouterr().out
    assert "set 0: 0/0/0/30/70" in out and "set 1: 25/25/25/10/15" in out
    assert list((tmp_path / "private" / "history_reports").glob("backtest-*.json"))
    assert history_cli.main(["validate", "--count", "5"]) == 0
    out = capsys.readouterr().out
    assert "Saved validation run 1" in out and "confirm/" not in out
    assert history_cli.main(["confirm", "1", "0"]) == 0
    assert history_cli.main(["confirm", "1", "0"]) == 1


def test_cli_without_scan_is_an_error(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("FINIY_DATA_DIR", str(tmp_path / "private"))
    assert history_cli.main(["backtest"]) == 2
