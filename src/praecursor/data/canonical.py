"""Select complete observed candles; never combine a high from one source with another close."""
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class Candle:
    session: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    source: str
    agreeing_sources: int


def select_candle(rows, tolerance=.01):
    candidates = []
    seen = set()
    for row in rows:
        r = dict(row)
        # Latest-page quotes have no verified session timestamp or complete OHLCV.
        source = r.get("source", "")
        if source == "mubasher" or source in seen:
            continue
        vals = [r.get(k) for k in ("open", "high", "low", "close", "volume")]
        if any(v is None or not isfinite(float(v)) for v in vals):
            continue
        o, h, l, c, v = map(float, vals)
        if min(o, h, l, c) <= 0 or v <= 0 or not (l <= min(o, c) <= max(o, c) <= h):
            continue
        seen.add(source)
        candidates.append(Candle(str(r["trade_date"])[:10], o, h, l, c, v, source, 1))
    if not candidates:
        return None
    def agrees(a, b):
        return all(abs(getattr(a, k) / getattr(b, k) - 1) <= tolerance for k in ("open", "high", "low", "close"))
    ranked = sorted(candidates, key=lambda a: (
        -sum(agrees(a, b) for b in candidates),
        {"official_egx": 0, "tradingview": 1, "stockanalysis": 2}.get(a.source, 3), a.source))
    chosen = ranked[0]
    count = sum(agrees(chosen, b) for b in candidates)
    if len(candidates) > 1 and count <= len(candidates) / 2:
        return None
    return Candle(chosen.session, chosen.open, chosen.high, chosen.low, chosen.close,
                  chosen.volume, chosen.source, count)


def diagnose_candle_rows(rows, tolerance: float = 0.01) -> dict:
    """Classify multi-source candle rows without weakening canonical selection rules."""
    if not rows:
        return {
            "evidence": "no_current_observation",
            "candle": None,
            "valid_sources": {},
            "close_diff_pct": None,
            "max_diff_pct": None,
        }

    candle = select_candle(rows, tolerance=tolerance)
    valid = {
        item.source: item
        for row in rows
        if (item := select_candle([row], tolerance=tolerance)) is not None
    }
    if candle is not None:
        return {
            "evidence": "complete",
            "candle": candle,
            "valid_sources": valid,
            "close_diff_pct": 0.0 if len(valid) <= 1 else max(
                abs(item.close / candle.close - 1.0) * 100.0 for item in valid.values()
            ),
            "max_diff_pct": 0.0 if len(valid) <= 1 else max(
                abs(getattr(item, field) / getattr(candle, field) - 1.0) * 100.0
                for item in valid.values()
                for field in ("open", "high", "low", "close")
            ),
        }

    if len(valid) <= 1:
        return {
            "evidence": "invalid_or_no_trades",
            "candle": None,
            "valid_sources": valid,
            "close_diff_pct": None,
            "max_diff_pct": None,
        }

    prices = ("open", "high", "low", "close")
    display = valid.get("stockanalysis")
    primary = valid.get("tradingview")
    # Audit-only comparison to the published two-decimal history display.
    # Keep canonical selection and its verification gates unchanged.
    display_compatible = bool(
        display
        and primary
        and display.volume == primary.volume
        and all(
            abs(getattr(display, field) * 100 - round(getattr(display, field) * 100)) < 1e-7
            and abs(getattr(display, field) - getattr(primary, field)) <= 0.0050000001
            for field in prices
        )
    )

    items = list(valid.values())
    close_diff_pct = max(
        abs(a.close / b.close - 1.0) * 100.0 for i, a in enumerate(items) for b in items[i + 1 :]
    )
    max_diff_pct = max(
        abs(getattr(a, field) / getattr(b, field) - 1.0) * 100.0
        for i, a in enumerate(items)
        for b in items[i + 1 :]
        for field in prices
    )

    if display_compatible and len(valid) == 2:
        evidence = "display_compatible_conflict"
    else:
        ohl_agree = len(valid) == 2 and all(
            abs(getattr(items[0], field) / getattr(items[1], field) - 1.0) <= tolerance
            for field in ("open", "high", "low")
        )
        same_volume = len({int(item.volume) for item in items}) == 1
        evidence = "close_only_conflict" if (ohl_agree and same_volume) else "source_conflict"

    return {
        "evidence": evidence,
        "candle": None,
        "valid_sources": valid,
        "close_diff_pct": round(close_diff_pct, 4),
        "max_diff_pct": round(max_diff_pct, 4),
    }
