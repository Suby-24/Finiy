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
        "Show local annual 10-K financial statements for one explicit ticker.",
        Company,
        "read",
        statements,
    )
)
register(
    ToolSpec(
        "get_financial_report",
        "Show cached fundamental ratios and growth summary for one explicit ticker.",
        Company,
        "read",
        analysis,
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
