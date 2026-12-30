"""Filed figures for the fair-value rules (docs/done/fair-value-draft.md section 27).

Extraction only.

Annual values come from the original 10-K. The latest 10-Q adds the change between this year's
and last year's year-to-date figures, so annual + change covers the last four quarters.
"""

from datetime import date
from decimal import Decimal

VERSION = 1
REVENUE = (
    "Revenues RevenueFromContractWithCustomerExcludingAssessedTax SalesRevenueNet "
    "RevenueFromContractWithCustomerIncludingAssessedTax"
)
# The first tag with a value wins, except revenue: the largest tag is the company total.
FLOWS = {
    "revenue": REVENUE,
    "net_income": "NetIncomeLoss ProfitLoss",
    "operating_income": "OperatingIncomeLoss",
    "tax": "IncomeTaxExpenseBenefit",
    "interest": "InterestExpense InterestExpenseNonoperating InterestExpenseDebt",
    "depreciation": "DepreciationDepletionAndAmortization DepreciationAmortizationAndAccretionNet "
    "DepreciationAndAmortization DepreciationAmortizationAndOther Depreciation",
    "amortization": "AmortizationOfIntangibleAssets AmortizationOfAcquiredIntangibleAssets "
    "FiniteLivedIntangibleAssetsAmortizationExpense",
    "operating_cash_flow": "NetCashProvidedByUsedInOperatingActivities "
    "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    "capex": "PaymentsToAcquirePropertyPlantAndEquipment PaymentsToAcquireProductiveAssets",
}
SHARES = (
    "WeightedAverageNumberOfDilutedSharesOutstanding "
    "WeightedAverageNumberOfShareOutstandingBasicAndDiluted "
    "WeightedAverageNumberOfSharesOutstandingBasic"
)
EPS = "EarningsPerShareDiluted EarningsPerShareBasicAndDiluted EarningsPerShareBasic"
EQUITY = "StockholdersEquity StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"
INTANGIBLES = "IntangibleAssetsNetExcludingGoodwill FiniteLivedIntangibleAssetsNet"
# Without these in one 10-Q the last four quarters cannot be built.
QUARTER_REQUIRED = ("revenue", "net_income", "operating_income", "operating_cash_flow", "capex")
UNIT_ERRORS = (Decimal(1000), Decimal(1000000))  # shares filed in thousands or millions


def _days(start, end):
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def _text(value):
    return None if value is None else format(value, "f")


class _Facts:
    def __init__(self, facts):
        self.gaap = facts.get("facts", {}).get("us-gaap", {})

    def rows(self, tag, unit="USD"):
        return self.gaap.get(tag, {}).get("units", {}).get(unit, [])

    def pick(self, tags, keep, unit="USD", largest=False):
        """Value of the first tag with one distinct value; a tag with several is not usable."""
        found = []
        for tag in tags.split():
            values = {Decimal(str(f["val"])) for f in self.rows(tag, unit) if keep(f)}
            if len(values) > 1:
                return None
            if values:
                found.append(values.pop())
                if not largest:
                    break
        return max(found, default=None)


def _annual(year):
    def keep(f):
        return (
            f["accn"] == year["accession"]
            and f["end"] == year["end"]
            and bool(f.get("start"))
            and 350 <= _days(f["start"], f["end"]) <= 380
        )

    return keep


def _amortization(facts, end):
    """Many 10-Ks give this only as a comparative, so the earliest later 10-K may supply it."""
    for tag in FLOWS["amortization"].split():
        found = [
            f
            for f in facts.rows(tag)
            if f["form"] == "10-K"
            and f["end"] == end
            and f.get("start")
            and 350 <= _days(f["start"], end) <= 380
        ]
        if found:
            first = min(f["filed"] for f in found)
            values = {Decimal(str(f["val"])) for f in found if f["filed"] == first}
            return values.pop() if len(values) == 1 else None
    return None


def _checked_shares(shares, net_income, eps):
    """Repair unit errors using the filed EPS; drop a share count that contradicts it."""
    if not shares or shares <= 0 or net_income is None or not eps or abs(eps) <= Decimal(".1"):
        return shares if shares and shares > 0 else None
    ratio = abs(net_income / shares / eps)
    for factor in (Decimal(1), *UNIT_ERRORS):
        if Decimal(".67") <= ratio / factor <= Decimal("1.5"):
            return shares * factor
    return None


def _year(facts, year):
    keep = _annual(year)
    row = {k: facts.pick(tags, keep, largest=k == "revenue") for k, tags in FLOWS.items()}
    row["amortization"] = _amortization(facts, year["end"])
    row["shares"] = _checked_shares(
        facts.pick(SHARES, keep, "shares"),
        row["net_income"],
        facts.pick(EPS, keep, "USD/shares"),
    )
    return {"end": year["end"], "filed": year["filed"]} | {k: _text(v) for k, v in row.items()}


def _balance(facts, year):
    def get(tags):
        return facts.pick(
            tags,
            lambda f: (
                f["accn"] == year["accession"] and f["end"] == year["end"] and not f.get("start")
            ),
        )

    debt = get("DebtLongtermAndShorttermCombinedAmount LongTermDebt")
    if debt is None:
        noncurrent = get("LongTermDebtNoncurrent LongTermDebtAndCapitalLeaseObligations")
        if noncurrent is not None:
            debt = noncurrent + (get("LongTermDebtCurrent DebtCurrent") or 0)
    return {
        "equity": _text(get(EQUITY)),
        "debt": _text(debt),
        "goodwill": _text(get("Goodwill")),
        "intangibles": _text(get(INTANGIBLES)),
    }


def _quarter(facts, year, annual_shares):
    """Year-to-date change from the latest 10-Q after the annual report; None if there is none."""
    recent = [
        f
        for tag in FLOWS["net_income"].split()
        for f in facts.rows(tag)
        if f["form"] == "10-Q"
        and f.get("start")
        and f["filed"] > year["filed"]
        and f["end"] > year["end"]
        and 0 <= _days(year["end"], f["start"]) <= 10
    ]
    if not recent:
        return None
    last = max(recent, key=lambda f: (f["end"], f["filed"]))
    end, accession, length = last["end"], last["accn"], _days(last["start"], last["end"])

    def current(f):
        return f["accn"] == accession and f["end"] == end and f.get("start") == last["start"]

    def year_ago(f):
        return (
            f["accn"] == accession
            and bool(f.get("start"))
            and abs(_days(f["start"], f["end"]) - length) <= 8
            and 350 <= _days(f["end"], end) <= 380
        )

    def change(key):
        found = []
        for tag in FLOWS[key].split():
            now, before = facts.pick(tag, current), facts.pick(tag, year_ago)
            if now is not None and before is not None:
                if key != "revenue":
                    return now - before
                found.append((now, now - before))
        return max(found)[1] if found else None

    def diluted(f):
        return (
            f["accn"] == accession
            and f["end"] == end
            and bool(f.get("start"))
            and 80 <= _days(f["start"], end) <= 100
        )

    shares = facts.pick(SHARES, diluted, "shares") or facts.pick(SHARES, current, "shares")
    if shares and annual_shares:  # the 10-Q may use another unit than the 10-K
        for factor in UNIT_ERRORS:
            if Decimal(".7") < shares * factor / annual_shares < Decimal("1.4"):
                shares *= factor
                break
    changes = {key: change(key) for key in FLOWS}
    complete = bool(shares) and all(changes[k] is not None for k in QUARTER_REQUIRED)
    return {
        "end": end,
        "filed": last["filed"],
        "complete": complete,
        "shares": _text(shares),
    } | {k: _text(v) for k, v in changes.items()}


def extract(sic, facts, years):
    """`years` are parsed annual reports, newest first (financial_parser.parse)."""
    source = _Facts(facts)
    rows = [_year(source, y) for y in years]
    shares = rows[0]["shares"]
    return {
        "version": VERSION,
        "sic": sic,
        "years": rows,
        "quarter": _quarter(source, years[0], Decimal(shares) if shares else None),
        "balance": _balance(source, years[0]),
    }
