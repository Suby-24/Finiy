from app.agent.digest import ratios_digest, statements_digest
from app.schemas.financials import Company
from app.services.financial_report import report
from app.tools.registry import ToolSpec, register


def statements(cfg, args):
    return {"kind": "financials", "data": report(cfg, args.ticker)}


def analysis(cfg, args):
    return {"kind": "financial_report", "data": report(cfg, args.ticker)}


register(
    ToolSpec(
        "get_financials",
        "Annual 10-K statement amounts for one ticker: revenue, gross profit, research expense, "
        "operating and net income, EPS, cash flow, capex, assets, liabilities and equity, "
        "each with its change from the year before, plus operating costs other than research.",
        Company,
        "read",
        statements,
        statements_digest,
    )
)
register(
    ToolSpec(
        "get_financial_report",
        "Annual ratios for one ticker: revenue, operating income and EPS growth, operating "
        "margin, ROE, ROA, debt and current ratios, free cash flow and its margin.",
        Company,
        "read",
        analysis,
        ratios_digest,
    )
)
register(
    ToolSpec(
        "refresh_financials",
        "Refresh SEC 10-K data only for one explicitly requested ticker after confirmation.",
        Company,
        "external",
    )
)
