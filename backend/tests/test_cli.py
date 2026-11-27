import json
from pathlib import Path

import pytest

from app.cli import main
from app.services.balance_store import load_balance


@pytest.fixture
def paths(tmp_path: Path) -> list[str]:
    return [
        "--balance-db",
        str(tmp_path / "p" / "finiy.sqlite3"),
        "--market-db",
        str(tmp_path / "p" / "market.sqlite3"),
    ]


@pytest.fixture
def csv_file(tmp_path: Path) -> str:
    path = tmp_path / "holdings.csv"  # synthetic
    path.write_text("ticker,quantity,average_cost\nAAPL,2,80\nVOO,1,220\n")
    return str(path)


def _import(paths, csv_file, answer):
    return main(
        [*paths, "import-csv", csv_file, "--cash", "100", "--date", "2026-11-20"],
        ask=lambda _: answer,
    )


def test_import_requires_typed_yes(paths, csv_file, capsys) -> None:
    assert _import(paths, csv_file, "y") == 1
    assert "Nothing saved" in capsys.readouterr().out
    assert load_balance(Path(paths[1])) is None
    assert _import(paths, csv_file, "yes") == 0
    assert [h.ticker for h in load_balance(Path(paths[1])).holdings] == ["AAPL", "VOO"]


def test_import_with_errors_never_asks(paths, tmp_path, capsys) -> None:
    bad = tmp_path / "bad.csv"
    bad.write_text("ticker,quantity,average_cost\nAAPL,x,1\n")
    asked = []
    code = main(
        [*paths, "import-csv", str(bad), "--cash", "1", "--date", "2026-11-20"],
        ask=asked.append,
    )
    assert code == 1 and asked == []
    assert "row 2 [quantity]" in capsys.readouterr().out


def test_manual_prices_and_report_without_network(paths, csv_file, capsys, monkeypatch) -> None:
    monkeypatch.delenv("MASSIVE_API_KEY", raising=False)
    _import(paths, csv_file, "yes")
    assert main([*paths, "report"]) == 1  # prices missing
    assert main([*paths, "price-set", "AAPL", "100", "2026-11-26"]) == 0
    assert main([*paths, "price-set", "VOO", "200", "2026-11-26"]) == 0
    capsys.readouterr()
    assert main([*paths, "report", "--limit", "AAPL=35"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["valuation"]["total_value"] == "500.00"
    assert report["weight_limits"]["status"] == "exceeded"


def test_network_commands_fail_cleanly_without_key(paths, csv_file, capsys, monkeypatch) -> None:
    monkeypatch.delenv("MASSIVE_API_KEY", raising=False)
    _import(paths, csv_file, "yes")
    assert main([*paths, "prices-refresh"]) == 2
    assert main([*paths, "news", "--refresh"]) == 2
    assert "MASSIVE_API_KEY" in capsys.readouterr().err


def test_news_cache_only_by_default(paths, capsys) -> None:
    assert main([*paths, "news", "AAPL"]) == 0
    assert "cache is empty" in capsys.readouterr().out


def test_invalid_input_reports_error(paths, capsys) -> None:
    assert main([*paths, "price-set", "AAPL", "-1", "2026-11-26"]) == 2
    assert main([*paths, "report", "--limit", "AAPL"]) == 2
