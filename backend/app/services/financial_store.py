import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime


def load(path, ticker):
    if not path.exists() or not path.stat().st_size:
        return None
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT payload FROM companies WHERE ticker=?", (ticker,)).fetchone()
    return json.loads(row[0]) if row else None


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.touch(mode=0o600, exist_ok=True)
    now = datetime.now(UTC).isoformat()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS companies(ticker TEXT PRIMARY KEY,payload TEXT NOT NULL)"
        )
        db.execute("CREATE TABLE IF NOT EXISTS financial_refresh_log(ticker TEXT,at TEXT)")
        ticker = data["ticker"]
        old = db.execute("SELECT payload FROM companies WHERE ticker=?", (ticker,)).fetchone()
        if old:
            previous = json.loads(old[0])
            if (
                previous["cik"] != data["cik"]
                or len(previous["years"]) > len(data["years"])
                or previous["years"][0]["end"] > data["years"][0]["end"]
            ):
                raise ValueError("기업 또는 최신 결산일이 기존 저장본과 맞지 않습니다.")
        db.execute(
            "INSERT OR REPLACE INTO companies VALUES (?,?)",
            (ticker, json.dumps(dict(data, updated=now))),
        )
        db.execute("INSERT INTO financial_refresh_log VALUES (?,?)", (ticker, now))
