"""6a weight adjustment plan. Pure functions: no I/O, no network, no orders.

Rules (docs/done/rebalance-draft.md; user choices 2026-12-11, details approved 2026-12-13):
- Effective target = min(target, limit). Weights use unrounded values; T stays fixed.
- Over its limit: sell ceil((V - L*T) / P) whole shares so the weight ends at or under L.
- With a target: |weight - target| <= band does nothing; above sells round_half_up shares,
  below buys. A limit sell and a target sell take the larger quantity.
- Buys use cash + this plan's sales - target cash, floored at 0. Target cash (only when
  targets exist) = T x (100 - sum of targets)% minus the value kept in holdings without a
  target (fix from the 2026-12-13 screen check: untargeted holdings are not cash).
  If wanted buys exceed it, each is scaled by the same ratio.
  Shares are floored, then cut one at a time while the result would break the limit.
  A wanted buy that ends at 0 shares says why: cash_short or under_one_share.
- Sells never exceed the whole shares held. When the needed sell does, the reason is
  limit_fraction or target_fraction. A target sell that rounds to 0 is under_one_share.
- No fees or taxes.
Money 2 decimals, weights 2 decimals, ROUND_HALF_UP.
"""

from collections.abc import Mapping
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal, localcontext

from app.schemas.portfolio import ValuationResponse
from app.schemas.rebalance import RebalanceAction, RebalancePlan

BAND_PCT = Decimal(2)
_CENT = Decimal("0.01")
_HUNDRED = Decimal(100)


def _q(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _shares(value: Decimal, rounding: str) -> int:
    return int(value.to_integral_value(rounding=rounding))


def plan_rebalance(
    valuation: ValuationResponse,
    default_limit: Decimal | None,
    limits: Mapping[str, Decimal],
    targets: Mapping[str, Decimal],
    band: Decimal = BAND_PCT,
) -> RebalancePlan:
    total = valuation.total_value
    held = {p.ticker for p in valuation.positions}
    warnings = [f"unused_target:{t}" for t in sorted(set(targets) - held)]
    used_targets = {t: v for t, v in targets.items() if t in held}
    rows = []
    with localcontext() as context:
        context.prec = 100  # covers the largest stored quantity x price
        weight = {
            p.ticker: (p.market_value / total * _HUNDRED if total else Decimal(0))
            for p in valuation.positions
        }
        # 1. sells and buy wishes
        sell_qty: dict[str, int] = {}
        reasons: dict[str, str] = {}
        wishes: dict[str, Decimal] = {}
        effective: dict[str, Decimal | None] = {}
        for p in valuation.positions:
            limit = limits.get(p.ticker, default_limit)
            target = used_targets.get(p.ticker)
            if target is not None and limit is not None and target > limit:
                warnings.append(f"target_above_limit:{p.ticker}")
            eff = min(target, limit) if target is not None and limit is not None else target
            effective[p.ticker] = eff
            whole = _shares(p.quantity, ROUND_FLOOR)
            limit_qty = 0
            qty, reason = 0, "no_target" if eff is None else "within_band"
            if limit is not None and weight[p.ticker] > limit and total:
                qty = _shares((p.market_value - limit * total / _HUNDRED) / p.price, ROUND_CEILING)
                limit_qty, reason = qty, "limit"
            if eff is not None and total:
                gap = weight[p.ticker] - eff
                if gap > band:
                    wanted = _shares(
                        (p.market_value - eff * total / _HUNDRED) / p.price, ROUND_HALF_UP
                    )
                    if wanted > qty:
                        qty, reason = wanted, "target"
                    elif qty == 0:
                        reason = "under_one_share"
                elif gap < -band and reason != "limit":
                    wishes[p.ticker] = eff * total / _HUNDRED - p.market_value
                    reason = "target"
            if limit_qty > whole:
                reason = "limit_fraction"
            elif qty > whole:
                reason = "target_fraction"
            sell_qty[p.ticker] = min(max(qty, 0), whole)
            reasons[p.ticker] = reason
        sells = sum((_q(sell_qty[p.ticker] * p.price) for p in valuation.positions), Decimal(0))
        # 2. cash for buys
        target_cash = None
        if used_targets:
            # Holdings without a target keep their value (after any limit sell): only the
            # rest of the untargeted share is target cash.
            untargeted = sum(
                (
                    p.market_value - sell_qty[p.ticker] * p.price
                    for p in valuation.positions
                    if p.ticker not in used_targets
                ),
                Decimal(0),
            )
            free = total * (_HUNDRED - sum(used_targets.values())) / _HUNDRED - untargeted
            target_cash = _q(max(free, Decimal(0)))
        available = valuation.cash + sells - (target_cash or Decimal(0))
        available = max(available, Decimal(0))
        wanted_total = sum(wishes.values(), Decimal(0))
        scale = Decimal(1)
        if wanted_total > available:
            scale = available / wanted_total if wanted_total else Decimal(0)
        buy_qty: dict[str, int] = {}
        for p in valuation.positions:
            if p.ticker not in wishes:
                continue
            qty = _shares(wishes[p.ticker] * scale / p.price, ROUND_FLOOR)
            limit = limits.get(p.ticker, default_limit)
            while qty > 0 and limit is not None and total:
                after = (p.market_value + qty * p.price) / total * _HUNDRED
                if after <= limit:
                    break
                qty -= 1
            buy_qty[p.ticker] = max(qty, 0)
        buys = sum(
            (_q(buy_qty.get(p.ticker, 0) * p.price) for p in valuation.positions), Decimal(0)
        )
        # 3. rows
        for p in valuation.positions:
            sold, bought = sell_qty[p.ticker], buy_qty.get(p.ticker, 0)
            if sold:
                action, qty = "sell", sold
            elif bought:
                action, qty = "buy", bought
            else:
                action, qty = "none", 0
            reason = reasons[p.ticker]
            if action == "none" and p.ticker in wishes:
                reason = "cash_short" if scale < 1 else "under_one_share"
            value_after = p.market_value + (bought - sold) * p.price
            rows.append(
                RebalanceAction(
                    ticker=p.ticker,
                    action=action,
                    quantity=qty,
                    price=p.price,
                    amount=_q(qty * p.price),
                    weight_before=_q(weight[p.ticker]),
                    weight_after=_q(value_after / total * _HUNDRED) if total else Decimal("0.00"),
                    target_pct=effective[p.ticker],
                    limit_pct=limits.get(p.ticker, default_limit),
                    reason=reason,
                )
            )
        scale_pct = None if scale == 1 or not wishes else _q(scale * _HUNDRED)
        return RebalancePlan(
            status="ok",
            as_of=valuation.as_of,
            total_value=total,
            cash_before=valuation.cash,
            cash_after=_q(valuation.cash + sells - buys),
            target_cash=target_cash,
            sell_total=_q(sells),
            buy_total=_q(buys),
            buy_scale_pct=scale_pct,
            band_pct=band,
            actions=rows,
            warnings=warnings,
        )


def empty_plan(status: str) -> RebalancePlan:
    return RebalancePlan(
        status=status,
        as_of=None,
        total_value=None,
        cash_before=None,
        cash_after=None,
        target_cash=None,
        sell_total=Decimal("0.00"),
        buy_total=Decimal("0.00"),
        buy_scale_pct=None,
        band_pct=BAND_PCT,
        actions=[],
        warnings=[],
    )
