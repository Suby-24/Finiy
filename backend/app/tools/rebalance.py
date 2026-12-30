"""Weight adjustment plan for chat: the dashboard's calculation, no orders."""

from app.config import Settings
from app.services.limits_store import load_limits
from app.services.overview import rebalance_payload
from app.services.targets_store import load_targets
from app.tools.finance import NoArgs
from app.tools.registry import ToolSpec, register


def _plan(cfg: Settings, _: NoArgs) -> dict:
    limits = load_limits(cfg.balance_db)
    configured = bool(limits.default_pct is not None or limits.per_ticker) or bool(
        load_targets(cfg.balance_db)
    )
    return {
        "kind": "rebalance",
        "data": {**rebalance_payload(cfg.balance_db, cfg.market_db), "configured": configured},
    }


register(
    ToolSpec(
        "get_rebalance_plan",
        "Show how many whole shares to sell or buy so that holdings fit the user's own saved "
        "weight caps and targets. Not for opinions on whether to buy or sell a stock.",
        NoArgs,
        "read",
        _plan,
    )
)
