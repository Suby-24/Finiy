"""Original annual consolidated 10-K facts only. Never use a later comparative as a new year."""

import re
from datetime import date
from decimal import Decimal

TAGS = {
    "revenue": "RevenueFromContractWithCustomerExcludingAssessedTax Revenues "
    "SalesRevenueNet RevenueFromContractWithCustomerIncludingAssessedTax",
    "gross_profit": "GrossProfit",
    "operating_income": "OperatingIncomeLoss",
    "net_income": "NetIncomeLoss",
    "diluted_eps": "EarningsPerShareDiluted",
    "research_expense": "ResearchAndDevelopmentExpense",
    "total_assets": "Assets",
    "total_liabilities": "Liabilities",
    "equity": "StockholdersEquity",
    "current_assets": "AssetsCurrent",
    "current_liabilities": "LiabilitiesCurrent",
    "cash_equivalents": "CashAndCashEquivalentsAtCarryingValue",
    "shares_outstanding": "CommonStockSharesOutstanding",
    "operating_cash_flow": "NetCashProvidedByUsedInOperatingActivities",
    "capex": "PaymentsToAcquirePropertyPlantAndEquipment",
    "investing_cash_flow": "NetCashProvidedByUsedInInvestingActivities",
    "financing_cash_flow": "NetCashProvidedByUsedInFinancingActivities",
    "dividends_paid": "PaymentsOfDividends PaymentsOfDividendsCommonStock",
    "share_repurchases": "PaymentsForRepurchaseOfCommonStock",
}
INSTANT = {
    "total_assets",
    "total_liabilities",
    "equity",
    "current_assets",
    "current_liabilities",
    "cash_equivalents",
    "shares_outstanding",
}
# Used only when the standard tag has no value (docs/done/financial-score-draft.md section 5).
CAPEX_FALLBACK = "PaymentsToAcquireProductiveAssets"
TOTAL_EQUITY = "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"
SHARES_ISSUED = "CommonStockSharesIssued"
TREASURY_SHARES = "TreasuryStockCommonShares"
# Equity outside both liabilities and total equity: the subtraction would overstate liabilities.
MEZZANINE = (
    "RedeemableNoncontrollingInterestEquityCarryingAmount "
    "TemporaryEquityCarryingAmountAttributableToParent "
    "TemporaryEquityCarryingAmountIncludingPortionAttributableToNoncontrollingInterests"
)


def _matches(gaap, tags, unit, instant, acc, end):
    """Distinct values, each with its first tag, reported for this fiscal year in this filing."""
    matches = {}
    for tag in tags.split():
        for f in gaap.get(tag, {}).get("units", {}).get(unit, []):
            if f["accn"] != acc or f["end"] != end or f["form"] != "10-K":
                continue
            if instant:
                if f.get("start"):
                    continue
            elif (
                not f.get("start")
                or not 350 <= (date.fromisoformat(end) - date.fromisoformat(f["start"])).days <= 380
            ):
                continue
            val = Decimal(str(f["val"]))
            if val.is_finite():
                matches.setdefault(val, tag)
    return matches


def _only(matches):
    return next(iter(matches)) if len(matches) == 1 else None


def _fill_missing(gaap, acc, end, values, sources, issues, conflicts):
    def missing(key):
        return values[key] is None and key not in conflicts

    if missing("capex"):
        capex = _only(_matches(gaap, CAPEX_FALLBACK, "USD", False, acc, end))
        if capex is not None:
            values["capex"] = str(capex)
            sources["capex"] = CAPEX_FALLBACK
            issues.append("설비투자에 무형자산 취득이 포함될 수 있음")
    if missing("total_liabilities") and values["total_assets"] is not None:
        equity = _only(_matches(gaap, TOTAL_EQUITY, "USD", True, acc, end))
        if equity is not None and not _matches(gaap, MEZZANINE, "USD", True, acc, end):
            liabilities = Decimal(values["total_assets"]) - equity
            if liabilities >= 0:
                values["total_liabilities"] = str(liabilities)
                sources["total_liabilities"] = f"Assets - {TOTAL_EQUITY}"
    if missing("shares_outstanding"):
        issued = _only(_matches(gaap, SHARES_ISSUED, "shares", True, acc, end))
        treasury = _only(_matches(gaap, TREASURY_SHARES, "shares", True, acc, end))
        if issued is not None and treasury is not None and issued > treasury:
            values["shares_outstanding"] = str(issued - treasury)
            sources["shares_outstanding"] = f"{SHARES_ISSUED} - {TREASURY_SHARES}"


def parse(ticker, meta, facts):
    gaap = facts.get("facts", {}).get("us-gaap", {})
    if not gaap:
        raise ValueError("미국 회계기준(US GAAP) 표준 항목이 없습니다.")
    cik = int(meta["cik"])
    recent = meta["filings"]["recent"]
    docs = {}
    amendments = set()
    for i, form in enumerate(recent["form"]):
        if form not in ("10-K", "10-K/A"):
            continue
        end = recent["reportDate"][i]
        if not end:
            continue
        if form == "10-K/A":
            amendments.add(end)
            continue
        acc = recent["accessionNumber"][i]
        doc = recent["primaryDocument"][i]
        if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", acc) or not re.fullmatch(r"[\w.-]+", doc):
            continue
        docs.setdefault(end, (acc, doc, recent["filingDate"][i]))
    years = []
    for end in sorted(docs, reverse=True)[:6]:
        acc, doc, filed = docs[end]
        date.fromisoformat(end)
        date.fromisoformat(filed)
        values, sources, issues, conflicts = {}, {}, [], set()
        if end in amendments:
            issues.append("정정 공시 있음 · 원 10-K 기준")
        for key, tags in TAGS.items():
            unit = {"diluted_eps": "USD/shares", "shares_outstanding": "shares"}.get(key, "USD")
            matches = _matches(gaap, tags, unit, key in INSTANT, acc, end)
            values[key] = None
            if len(matches) == 1:
                value, tag = next(iter(matches.items()))
                values[key] = str(value)
                sources[key] = tag
            elif matches:
                issues.append(key + " 값 충돌")
                conflicts.add(key)
        _fill_missing(gaap, acc, end, values, sources, issues, conflicts)
        years.append(
            dict(
                end=end,
                filed=filed,
                accession=acc,
                url=f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}",
                values=values,
                sources=sources,
                issues=issues,
            )
        )
    if not years or not any(
        years[0]["values"][k] for k in ("revenue", "total_assets", "net_income")
    ):
        raise ValueError("사용 가능한 연간 10-K 자료가 없습니다.")
    # A later comparative EPS differing from the original can indicate a split.
    for year in years:
        eps = year["values"]["diluted_eps"]
        if not eps:
            continue
        for f in gaap.get("EarningsPerShareDiluted", {}).get("units", {}).get("USD/shares", []):
            if (
                f.get("end") == year["end"]
                and f.get("form") == "10-K"
                and f.get("filed", "") > year["filed"]
                and f.get("start")
                and 350
                <= (date.fromisoformat(f["end"]) - date.fromisoformat(f["start"])).days
                <= 380
                and Decimal(str(f["val"])) != Decimal(eps)
            ):
                year["issues"].append("후속 공시 EPS와 다름 · 분할 또는 정정 확인 필요")
                break
    splits = gaap.get("StockholdersEquityNoteStockSplitConversionRatio1", {}).get("units", {})
    split_dates = sorted({r["end"] for rows in splits.values() for r in rows if r.get("end")})
    return dict(
        ticker=ticker,
        cik=str(cik),
        name=meta["name"],
        industry=meta.get("sicDescription", ""),
        multiple_classes=len(meta.get("tickers", [])) > 1,
        splits=split_dates,
        years=years,
    )
