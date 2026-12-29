"""Daily diagnostics frozen at the signal close. No order execution."""

from decimal import Decimal as D

from app.services.chart_indicators import swing_levels, swing_points


def structure(bars):
    by_day = {b.bar_date: b for b in bars}
    points = swing_points(bars)
    highs = [p for p, d in points if by_day[d].high == p]
    lows = [p for p, d in points if by_day[d].low == p]
    if min(len(highs), len(lows)) < 2:
        return None
    if highs[-1] > highs[-2] and lows[-1] > lows[-2]:
        return "up"
    if highs[-1] < highs[-2] and lows[-1] < lows[-2]:
        return "down"
    return "mixed"


def diagnostics(bars, spy_close, support):
    bars = bars[-252:]
    last = bars[-1]
    atr = stop = resistance = ratio = relative = None
    if len(bars) >= 15:
        atr = sum(
            max(b.high, a.close) - min(b.low, a.close)
            for a, b in zip(bars[-15:-1], bars[-14:], strict=True)
        ) / D(14)
        if support is not None and atr > 0:
            stop = support - atr
    levels = swing_levels(bars, last.close).resistances
    if levels:
        resistance = levels[0].price
    if resistance is not None and stop is not None and 0 < stop < last.close:
        ratio = (resistance - last.close) / (last.close - stop)
    if len(bars) >= 64:
        base = bars[-64]
        x, y = spy_close.get(base.bar_date), spy_close.get(last.bar_date)
        if x and y:
            relative = (last.close / base.close - y / x) * 100
    return dict(
        atr=atr,
        stop=stop,
        resistance=resistance,
        ratio=ratio,
        relative=relative,
        trend=structure(bars),
        breakout=last.close > bars[-2].high if len(bars) > 1 else None,
    )


def filters(d, strength):
    rr = d["ratio"] is not None and d["ratio"] >= 2
    rebound = bool(d["breakout"])
    up = d["trend"] == "up"
    rs = d["relative"] is not None and d["relative"] > 0
    strong = bool(strength and strength["scores"]["strength"] >= 60)
    return dict(
        base=True,
        strong=strong,
        rr=rr,
        rebound=rebound,
        up=up,
        rs=rs,
        core=strong and rr and rebound,
        full=strong and rr and rebound and up and rs,
    )
