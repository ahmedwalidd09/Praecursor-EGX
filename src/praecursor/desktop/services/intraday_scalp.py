"""Live intraday 3%-4% EGX T+0 scalp evaluator, EOD live overlay, and local shadow ledger.

Strictly isolated from EOD OpportunityScorer, FEATURE_VERSION="3", 40/60/140
maturity gates, and cloud praecursor.db. Pure stdlib plus desktop settings
helpers only.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import logging
import math
import os
from pathlib import Path
import threading
from typing import Any
import uuid

from praecursor.desktop.services.settings import app_data_dir, redact_secrets

_LOG = logging.getLogger("praecursor.desktop.intraday_scalp")

EGX_HALT_PCT = 5.0
EGX_LIMIT_UP_PCT = 10.0
MAX_WATCHLIST_SIZE = 20
MAX_SHADOW_ENTRIES = 500

USER_EXCLUDED_SYMBOLS: frozenset[str] = frozenset(
    {
        "APPC",
        "CID",
        "CPME",
        "DEIN",
        "EFAC",
        "EGSA",
        "FTNS",
        "GPIM",
        "IBCT",
        "IEEC",
        "IRAX",
        "IRON",
        "MEGM",
        "MENA",
        "MKIT",
        "NBKE",
        "POCO",
        "RAKT",
        "SEIG",
        "SEIGA",
        "SUCE",
        "TRTO",
        "UPMS",
        "UTOP",
        "VERT",
        "VLMR",
        "VLMRA",
    }
)

LIQUID_EGX30_DEFAULTS: tuple[str, ...] = (
    "COMI",
    "TMGH",
    "HRHO",
    "EAST",
    "ETEL",
    "FWRY",
    "ABUK",
    "EFIH",
    "ORWE",
    "SWDY",
    "EMFD",
    "PHDC",
    "AMOC",
    "SKPC",
    "ADIB",
    "CIEB",
    "HELI",
    "ORAS",
    "MFPC",
    "JUFO",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _finite_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _num(mapping: Mapping[str, Any] | None, *keys: str) -> float | None:
    if not isinstance(mapping, Mapping):
        return None
    for key in keys:
        if key in mapping:
            val = _finite_float(mapping.get(key))
            if val is not None:
                return val
    return None


def _normalize_symbol(raw: Any) -> str:
    text = str(raw or "").strip().upper()
    if not text:
        return ""
    if "." in text:
        text = text.split(".", 1)[0].strip()
    return text


def _normalize_ratio(value: float | None) -> float | None:
    """Normalize a 0..1 ratio or 0..100 percentage into 0..1."""
    if value is None or not math.isfinite(value):
        return None
    if value > 1.0 and value <= 100.0:
        return value / 100.0
    return _clamp(value, 0.0, 1.0)


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def _extract_breadth_ratio(market_activity: Mapping[str, Any] | None) -> float | None:
    if not isinstance(market_activity, Mapping):
        return None

    direct = _num(market_activity, "adv_ratio", "breadth_adv_ratio", "advance_ratio")
    if direct is not None:
        return _normalize_ratio(direct)

    advanced = _num(market_activity, "advanced")
    declined = _num(market_activity, "declined")
    unchanged = _num(market_activity, "unchanged")
    total = _num(market_activity, "total", "symbols_traded", "symbolsTraded")

    if advanced is None and isinstance(market_activity.get("items"), list):
        for item in market_activity["items"]:
            if not isinstance(item, Mapping):
                continue
            desc = str(item.get("description") or "").strip().upper()
            count = _num(item, "symbolsTraded", "symbols_traded", "count")
            if count is None:
                continue
            if desc == "ADVANCED":
                advanced = count
            elif desc == "DECLINED":
                declined = count
            elif desc == "UNCHANGED":
                unchanged = count
            elif desc == "TOTAL":
                total = count

    if advanced is None:
        return None
    if total is not None and total > 0:
        return _clamp(advanced / total, 0.0, 1.0)
    parts_sum = advanced + (declined or 0.0) + (unchanged or 0.0)
    if parts_sum > 0:
        return _clamp(advanced / parts_sum, 0.0, 1.0)
    return None


def _extract_orderbook_metrics(
    order_book: Mapping[str, Any] | None,
) -> tuple[bool, float | None, float | None, float | None, float | None]:
    """Return (has_book, best_bid, best_ask, spread_pct, imbalance_ratio)."""
    if not isinstance(order_book, Mapping) or not order_book:
        return False, None, None, None, None

    bids_raw = order_book.get("bids")
    asks_raw = order_book.get("asks")
    bids = [b for b in bids_raw if isinstance(b, Mapping)] if isinstance(bids_raw, list) else []
    asks = [a for a in asks_raw if isinstance(a, Mapping)] if isinstance(asks_raw, list) else []

    best_bid = _num(order_book, "best_bid", "bestBid")
    best_ask = _num(order_book, "best_ask", "bestAsk")
    if best_bid is None and bids:
        bid_prices = [p for b in bids if (p := _num(b, "price")) is not None and p > 0]
        if bid_prices:
            best_bid = max(bid_prices)
    if best_ask is None and asks:
        ask_prices = [p for a in asks if (p := _num(a, "price")) is not None and p > 0]
        if ask_prices:
            best_ask = min(ask_prices)

    spread_pct = _num(order_book, "spread_pct", "spreadPct")
    if spread_pct is None and best_bid is not None and best_ask is not None and best_bid > 0 and best_ask > 0:
        mid = (best_bid + best_ask) / 2.0
        if mid > 0:
            spread_pct = max(0.0, ((best_ask - best_bid) / mid) * 100.0)

    imbalance = _num(order_book, "imbalance_ratio", "imbalanceRatio")
    if imbalance is None:
        bid5 = _num(order_book, "bid_depth_top5", "bidDepthTop5")
        ask5 = _num(order_book, "ask_depth_top5", "askDepthTop5")
        if bid5 is None and bids:
            sorted_bids = sorted(bids, key=lambda r: _num(r, "price") or 0.0, reverse=True)[:5]
            bid5 = sum(_num(r, "qty", "quantity", "volume") or 0.0 for r in sorted_bids)
        if ask5 is None and asks:
            sorted_asks = sorted(asks, key=lambda r: _num(r, "price") or float("inf"))[:5]
            ask5 = sum(_num(r, "qty", "quantity", "volume") or 0.0 for r in sorted_asks)
        if bid5 is not None or ask5 is not None:
            b_val = max(0.0, bid5 or 0.0)
            a_val = max(0.0, ask5 or 0.0)
            denom = b_val + a_val
            if denom > 0:
                imbalance = (b_val - a_val) / denom

    if imbalance is not None:
        imbalance = _clamp(imbalance, -1.0, 1.0)

    has_book = any(
        x is not None for x in (best_bid, best_ask, spread_pct, imbalance)
    ) or bool(bids) or bool(asks)
    return has_book, best_bid, best_ask, spread_pct, imbalance


def _extract_tape_metrics(
    tape: Mapping[str, Any] | None,
) -> tuple[bool, float | None, float | None]:
    """Return (has_tape, vwap, aggressor_buy_pct_ratio)."""
    if not isinstance(tape, Mapping) or not tape:
        return False, None, None

    vwap = _num(tape, "vwap", "intraday_vwap")
    aggr_raw = _num(tape, "aggressor_buy_pct", "aggressorBuyPct")
    buy_vol = _num(tape, "buy_volume", "buyVolume")
    sell_vol = _num(tape, "sell_volume", "sellVolume")

    aggr = _normalize_ratio(aggr_raw)
    if aggr is None and buy_vol is not None and sell_vol is not None:
        total_aggr_vol = max(0.0, buy_vol) + max(0.0, sell_vol)
        if total_aggr_vol > 0:
            aggr = _clamp(max(0.0, buy_vol) / total_aggr_vol, 0.0, 1.0)

    trades = tape.get("trades")
    if trades is None:
        trades = tape.get("items")
    if isinstance(trades, list) and trades:
        if vwap is None:
            num_sum = 0.0
            vol_sum = 0.0
            for tr in trades:
                if not isinstance(tr, Mapping):
                    continue
                p = _num(tr, "price")
                v = _num(tr, "volume", "qty")
                if p is not None and p > 0 and v is not None and v > 0:
                    num_sum += p * v
                    vol_sum += v
            if vol_sum > 0:
                vwap = num_sum / vol_sum
        if aggr is None:
            b_sum = 0.0
            s_sum = 0.0
            for tr in trades:
                if not isinstance(tr, Mapping):
                    continue
                v = _num(tr, "volume", "qty") or 0.0
                side = str(tr.get("aggressor") or tr.get("side") or "").strip().upper()
                if side == "BUY":
                    b_sum += v
                elif side == "SELL":
                    s_sum += v
                else:
                    buy_no = _num(tr, "buyOrderNumber", "buy_order_number")
                    sell_no = _num(tr, "sellOrderNumber", "sell_order_number")
                    if buy_no is not None and sell_no is not None:
                        if buy_no > sell_no:
                            b_sum += v
                        elif sell_no > buy_no:
                            s_sum += v
            if (b_sum + s_sum) > 0:
                aggr = _clamp(b_sum / (b_sum + s_sum), 0.0, 1.0)

    has_tape = (vwap is not None and vwap > 0) or (aggr is not None)
    return has_tape, vwap, aggr


def _is_entry_otc(entry: Mapping[str, Any] | None) -> bool:
    if not isinstance(entry, Mapping):
        return False
    if bool(entry.get("is_otc")) or bool(entry.get("isOtc")):
        return True
    for key in ("market", "marketCode", "market_code"):
        val = str(entry.get(key) or "").strip().upper()
        if val in ("OTC", "OTCM", "DEAL", "DEALS"):
            return True
    return False


def _cache_lookup(symbol_cache: Mapping[str, Any] | None, symbol: str) -> Mapping[str, Any] | None:
    if not isinstance(symbol_cache, Mapping) or not symbol:
        return None
    containers: list[Mapping[str, Any]] = [symbol_cache]
    nested = symbol_cache.get("symbols")
    if isinstance(nested, Mapping):
        containers.insert(0, nested)
    for container in containers:
        for key in (symbol, f"{symbol}.CA", symbol.lower(), f"{symbol.lower()}.ca"):
            val = container.get(key)
            if isinstance(val, Mapping):
                return val
            if isinstance(val, str) and val.strip():
                return {"isin": val.strip().upper()}
    return None


@dataclass
class ScalpConfig:
    """Configuration thresholds for live EGX T+0 3%-4% net intraday scalps."""

    target_net_pct: float = 3.5
    stop_pct: float = 1.75
    est_roundtrip_cost_pct: float = 0.45
    max_spread_pct: float = 0.60
    min_breadth_adv_ratio: float = 0.35
    max_already_up_pct: float = 2.80
    min_imbalance_ratio: float = 0.15
    min_aggressor_buy_pct: float = 0.54
    min_session_turnover_egp: float = 1_500_000.0
    require_t0_eligible: bool = True
    block_otc: bool = True
    max_watchlist_size: int = MAX_WATCHLIST_SIZE

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ScalpSignal:
    """Deterministic, JSON-serializable intraday scalp evaluation for one EGX security."""

    symbol: str
    isin: str
    company: str
    evaluated_at: str
    status: str  # "ACTIONABLE" | "WATCH" | "BLOCKED"
    score: float  # 0.0..100.0
    is_t0_eligible: bool
    is_otc: bool
    last_price: float | None
    ref_price: float | None
    change_pct: float | None
    limit_entry: float | None
    target_price: float | None
    stop_price: float | None
    gross_target_pct: float
    net_target_pct: float
    stop_pct: float
    net_rr: float | None
    spread_pct: float | None
    imbalance_ratio: float | None
    aggressor_buy_pct: float | None
    vwap: float | None
    above_vwap: bool | None
    dist_to_halt_5pct: float | None
    target_crosses_halt_5pct: bool
    breadth_adv_ratio: float | None
    eod_score: float | None
    block_reasons: list[str] = field(default_factory=list)
    pass_reasons: list[str] = field(default_factory=list)
    watch_reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        raw = asdict(self)
        cleaned: dict[str, Any] = {}
        for key, value in raw.items():
            if isinstance(value, float) and not math.isfinite(value):
                cleaned[key] = None
            elif isinstance(value, list):
                cleaned[key] = list(value)
            else:
                cleaned[key] = value
        return cleaned


def build_sniper_watchlist(
    snapshot: Mapping[str, Any] | None,
    *,
    custom_symbols: Iterable[Any] = (),
    t0_isins: Iterable[str] = frozenset(),
    symbol_cache: Mapping[str, Any] | None = None,
    excluded_symbols: Iterable[str] = USER_EXCLUDED_SYMBOLS,
    max_size: int = MAX_WATCHLIST_SIZE,
) -> list[dict[str, Any]]:
    """Build a deduplicated, OTC-free intraday sniper watchlist capped strictly at <= 20."""
    cap = max(0, min(int(max_size), MAX_WATCHLIST_SIZE))
    if cap == 0:
        return []

    t0_set = {str(x).strip().upper() for x in (t0_isins or ()) if str(x).strip()}
    excluded_set = {_normalize_symbol(x) for x in (excluded_symbols or ()) if _normalize_symbol(x)}

    # Index snapshot EOD signals by normalized symbol for enrichment and priority sorting.
    signal_by_sym: dict[str, Mapping[str, Any]] = {}
    ranked_signals: list[tuple[int, int, float, str, Mapping[str, Any]]] = []
    raw_signals = snapshot.get("signals") if isinstance(snapshot, Mapping) else None
    if isinstance(raw_signals, list):
        for row in raw_signals:
            if not isinstance(row, Mapping):
                continue
            sym = _normalize_symbol(row.get("symbol"))
            if not sym:
                continue
            if _is_entry_otc(row):
                continue
            signal_by_sym[sym] = row
            shortlist = row.get("shortlist") if isinstance(row.get("shortlist"), Mapping) else {}
            sl_status = str(shortlist.get("status") or "").strip().lower()
            is_selected = 0 if sl_status == "selected" else 1
            rank = row.get("candidate_rank")
            rank_key = int(rank) if isinstance(rank, (int, float)) and not isinstance(rank, bool) and rank > 0 else 9999
            score = _num(row, "next_day_score", "opportunity_score") or 0.0
            # Include shortlisted or eligible (non-excluded) signals before defaults.
            if sl_status == "excluded":
                continue
            ranked_signals.append((is_selected, rank_key, -score, sym, row))
    ranked_signals.sort(key=lambda item: (item[0], item[1], item[2], item[3]))

    ordered_candidates: list[tuple[str, str, Mapping[str, Any] | None]] = []
    for item in custom_symbols or ():
        if isinstance(item, Mapping):
            if _is_entry_otc(item):
                continue
            sym = _normalize_symbol(item.get("symbol") or item.get("reuters"))
            if sym:
                ordered_candidates.append((sym, "custom", item))
        else:
            sym = _normalize_symbol(item)
            if sym:
                ordered_candidates.append((sym, "custom", None))

    for is_sel, _rank, _neg_score, sym, row in ranked_signals:
        src = "eod_shortlist" if is_sel == 0 else "eod_signal"
        ordered_candidates.append((sym, src, row))

    for sym in LIQUID_EGX30_DEFAULTS:
        ordered_candidates.append((sym, "egx30_default", None))

    watchlist: list[dict[str, Any]] = []
    seen: set[str] = set()

    for sym, source, inline_meta in ordered_candidates:
        if len(watchlist) >= cap:
            break
        if sym in seen:
            continue
        if sym in excluded_set:
            seen.add(sym)
            continue

        cached = _cache_lookup(symbol_cache, sym)
        sig = signal_by_sym.get(sym)

        # Hard OTC exclusion across cache, snapshot, and inline custom metadata.
        if _is_entry_otc(cached) or _is_entry_otc(sig) or _is_entry_otc(inline_meta):
            seen.add(sym)
            continue

        isin = ""
        for meta in (inline_meta, cached, sig):
            if isinstance(meta, Mapping):
                cand_isin = str(meta.get("isin") or "").strip().upper()
                if cand_isin:
                    isin = cand_isin
                    break

        company = ""
        for meta in (sig, cached, inline_meta):
            if isinstance(meta, Mapping):
                cand_name = str(
                    meta.get("company")
                    or meta.get("engName")
                    or meta.get("name")
                    or meta.get("arbName")
                    or ""
                ).strip()
                if cand_name:
                    company = cand_name
                    break

        eod_score = _num(sig, "next_day_score", "opportunity_score") if sig else None
        cand_rank = sig.get("candidate_rank") if isinstance(sig, Mapping) else None
        if not isinstance(cand_rank, int) or isinstance(cand_rank, bool):
            cand_rank = None

        if t0_set:
            is_t0 = bool(isin and isin in t0_set)
        else:
            is_t0 = True

        seen.add(sym)
        watchlist.append(
            {
                "symbol": sym,
                "isin": isin,
                "company": company,
                "source": source,
                "eod_score": round(eod_score, 2) if eod_score is not None else None,
                "candidate_rank": cand_rank,
                "is_t0_eligible": is_t0,
                "is_otc": False,
            }
        )

    return watchlist


def evaluate_intraday_scalp(
    symbol: str,
    isin: str,
    quote: Mapping[str, Any] | None,
    order_book: Mapping[str, Any] | None = None,
    tape: Mapping[str, Any] | None = None,
    market_activity: Mapping[str, Any] | None = None,
    *,
    company: str = "",
    is_open: bool = True,
    is_t0_eligible: bool = True,
    is_otc: bool = False,
    eod_score: float | None = None,
    excluded_symbols: Iterable[str] | None = None,
    config: ScalpConfig | None = None,
) -> ScalpSignal:
    """Evaluate a live EGX symbol for a disciplined 3%-4% net T+0 intraday scalp."""
    cfg = config if config is not None else ScalpConfig()
    norm_symbol = _normalize_symbol(symbol)
    norm_isin = str(isin or "").strip().upper()
    evaluated_at = _utc_now_iso()
    excluded_set = (
        USER_EXCLUDED_SYMBOLS
        if excluded_symbols is None
        else {_normalize_symbol(x) for x in excluded_symbols if _normalize_symbol(x)}
    )

    effective_is_otc = (
        bool(is_otc)
        or _is_entry_otc(quote)
        or _is_entry_otc(order_book)
        or _is_entry_otc(tape)
    )

    gross_target_pct = round(float(cfg.target_net_pct) + float(cfg.est_roundtrip_cost_pct), 4)
    net_target_pct = round(float(cfg.target_net_pct), 4)
    stop_pct = round(float(cfg.stop_pct), 4)
    net_risk_denom = float(cfg.stop_pct) + float(cfg.est_roundtrip_cost_pct)
    net_rr = round(float(cfg.target_net_pct) / net_risk_denom, 4) if net_risk_denom > 0 else None

    block_reasons: list[str] = []
    watch_reasons: list[str] = []
    pass_reasons: list[str] = []

    # 1. Hard non-negotiable OTC & user-excluded symbol blocks.
    if effective_is_otc:
        block_reasons.append("OTC_BLOCKED")
    if norm_symbol and norm_symbol in excluded_set:
        block_reasons.append("USER_EXCLUDED")

    # 2. T+0 eligibility gate.
    if cfg.require_t0_eligible and not is_t0_eligible:
        block_reasons.append("NOT_T0_ELIGIBLE")
    elif is_t0_eligible:
        pass_reasons.append("T0_ELIGIBLE")

    # 3. Session open gate.
    if not is_open:
        block_reasons.append("MARKET_CLOSED")
    else:
        pass_reasons.append("MARKET_OPEN")

    # 4. Quote extraction & validity.
    last_price = _num(quote, "lastTradePrice", "last_price", "last", "price")
    has_explicit_ref = isinstance(quote, Mapping) and ("refPrice" in quote or "ref_price" in quote)
    if has_explicit_ref:
        ref_price = _num(quote, "refPrice", "ref_price")
    else:
        ref_price = _num(quote, "prev_close", "previous_close", "closePrice", "close")

    quote_valid = (
        isinstance(quote, Mapping)
        and last_price is not None
        and last_price > 0
        and ref_price is not None
        and ref_price > 0
    )
    if not quote_valid:
        block_reasons.append("INVALID_QUOTE")

    # 5. Breadth gate.
    breadth_adv_ratio = _extract_breadth_ratio(market_activity)
    if breadth_adv_ratio is not None:
        if breadth_adv_ratio < cfg.min_breadth_adv_ratio:
            block_reasons.append("RISK_OFF_BREADTH")
        else:
            pass_reasons.append("BREADTH_SUPPORTIVE")

    # 6. Order book metrics.
    has_book, _best_bid, best_ask, spread_pct, imbalance_ratio = _extract_orderbook_metrics(order_book)
    if not has_book:
        watch_reasons.append("NO_ORDERBOOK")
    else:
        if spread_pct is not None:
            if spread_pct > cfg.max_spread_pct:
                block_reasons.append("SPREAD_TOO_WIDE")
            else:
                pass_reasons.append("TIGHT_SPREAD")
        if imbalance_ratio is None or imbalance_ratio < cfg.min_imbalance_ratio:
            watch_reasons.append("WEAK_BOOK_IMBALANCE")
        else:
            pass_reasons.append("BOOK_IMBALANCE_BULLISH")

    # 7. Intraday tape metrics.
    has_tape, vwap, aggressor_buy_pct = _extract_tape_metrics(tape)
    above_vwap: bool | None = None
    if not has_tape:
        watch_reasons.append("NO_INTRADAY_TAPE")
    else:
        if aggressor_buy_pct is None or aggressor_buy_pct < cfg.min_aggressor_buy_pct:
            watch_reasons.append("WEAK_TAPE_AGGRESSION")
        else:
            pass_reasons.append("TAPE_BUYER_CONTROL")
        if vwap is not None and vwap > 0 and last_price is not None and last_price > 0:
            above_vwap = last_price >= vwap
            if above_vwap:
                pass_reasons.append("ABOVE_VWAP")
            else:
                watch_reasons.append("BELOW_VWAP")

    # 8. Price-derived levels, turnover, halt proximity, and +10% limit-up runway.
    change_pct: float | None = None
    limit_entry: float | None = None
    target_price: float | None = None
    stop_price: float | None = None
    dist_to_halt_5pct: float | None = None
    target_crosses_halt_5pct = False

    if quote_valid and last_price is not None and ref_price is not None:
        change_pct = round(((last_price - ref_price) / ref_price) * 100.0, 4)
        halt_5pct = ref_price * (1.0 + EGX_HALT_PCT / 100.0)
        limit_up_10pct = ref_price * (1.0 + EGX_LIMIT_UP_PCT / 100.0)
        dist_to_halt_5pct = round(((halt_5pct - last_price) / last_price) * 100.0, 4)

        if change_pct > cfg.max_already_up_pct or dist_to_halt_5pct <= 0.0:
            block_reasons.append("NEAR_HALT_5PCT")
        else:
            pass_reasons.append("BELOW_CHASE_CAP")

        # Realistic entry: best ask if book is present and tight, else last_price.
        if (
            has_book
            and best_ask is not None
            and best_ask > 0
            and spread_pct is not None
            and spread_pct <= cfg.max_spread_pct
        ):
            limit_entry = round(best_ask, 4)
        else:
            limit_entry = round(last_price, 4)

        target_price = round(limit_entry * (1.0 + gross_target_pct / 100.0), 4)
        stop_price = round(limit_entry * (1.0 - stop_pct / 100.0), 4)
        target_crosses_halt_5pct = bool(target_price > halt_5pct + 1e-9)

        if target_price > limit_up_10pct + 1e-9:
            block_reasons.append("INSUFFICIENT_RUNWAY_FOR_NET_TARGET")
        else:
            pass_reasons.append("RUNWAY_CLEAR")

        # Session turnover check (use cumTradeValue or cumVolume * last_price when provided).
        turnover_egp = _num(quote, "cumTradeValue", "cum_trade_value", "turnover_egp", "turnover", "value")
        if turnover_egp is None:
            cum_vol = _num(quote, "cumVolume", "cum_volume", "volume")
            if cum_vol is not None:
                turnover_egp = cum_vol * last_price
        if turnover_egp is not None:
            if turnover_egp < cfg.min_session_turnover_egp:
                block_reasons.append("LOW_TURNOVER")
            else:
                pass_reasons.append("LIQUID_TURNOVER")

    # 9. Final status.
    if block_reasons:
        status = "BLOCKED"
    elif watch_reasons:
        status = "WATCH"
    else:
        status = "ACTIONABLE"

    # 10. Transparent 0..100 readiness score.
    eod_val = _finite_float(eod_score)
    if eod_val is not None and eod_val >= 70.0:
        pass_reasons.append("EOD_ALIGNED")

    if effective_is_otc or not quote_valid:
        score = 0.0
    else:
        breadth_pts = (
            8.0
            if breadth_adv_ratio is None
            else 18.0 * _clamp((breadth_adv_ratio - 0.20) / 0.45, 0.0, 1.0)
        )
        imb_pts = (
            0.0
            if imbalance_ratio is None
            else 22.0 * _clamp((imbalance_ratio + 0.20) / 0.75, 0.0, 1.0)
        )
        aggr_pts = (
            0.0
            if aggressor_buy_pct is None
            else 22.0 * _clamp((aggressor_buy_pct - 0.40) / 0.35, 0.0, 1.0)
        )
        if above_vwap is True:
            vwap_pts = 12.0
        elif above_vwap is False:
            vwap_pts = 2.0
        else:
            vwap_pts = 0.0
        if spread_pct is None:
            spread_pts = 4.0
        else:
            spread_pts = 12.0 * _clamp(
                1.0 - (spread_pct / max(cfg.max_spread_pct, 0.01)),
                0.0,
                1.0,
            )
        runway_pts = (
            0.0
            if dist_to_halt_5pct is None
            else 8.0 * _clamp(dist_to_halt_5pct / EGX_HALT_PCT, 0.0, 1.0)
        )
        eod_pts = (
            0.0
            if eod_val is None
            else 6.0 * _clamp((eod_val - 50.0) / 40.0, 0.0, 1.0)
        )

        raw_score = _clamp(
            breadth_pts + imb_pts + aggr_pts + vwap_pts + spread_pts + runway_pts + eod_pts,
            0.0,
            100.0,
        )
        if status == "BLOCKED":
            score = round(min(raw_score, 39.0), 1)
        elif status == "WATCH":
            score = round(min(raw_score, 74.0), 1)
        else:
            score = round(raw_score, 1)

    return ScalpSignal(
        symbol=norm_symbol,
        isin=norm_isin,
        company=str(company or "").strip(),
        evaluated_at=evaluated_at,
        status=status,
        score=score,
        is_t0_eligible=bool(is_t0_eligible),
        is_otc=effective_is_otc,
        last_price=round(last_price, 4) if last_price is not None and last_price > 0 else None,
        ref_price=round(ref_price, 4) if ref_price is not None and ref_price > 0 else None,
        change_pct=change_pct,
        limit_entry=limit_entry,
        target_price=target_price,
        stop_price=stop_price,
        gross_target_pct=gross_target_pct,
        net_target_pct=net_target_pct,
        stop_pct=stop_pct,
        net_rr=net_rr,
        spread_pct=round(spread_pct, 4) if spread_pct is not None else None,
        imbalance_ratio=round(imbalance_ratio, 4) if imbalance_ratio is not None else None,
        aggressor_buy_pct=round(aggressor_buy_pct, 4) if aggressor_buy_pct is not None else None,
        vwap=round(vwap, 4) if vwap is not None and vwap > 0 else None,
        above_vwap=above_vwap,
        dist_to_halt_5pct=dist_to_halt_5pct,
        target_crosses_halt_5pct=target_crosses_halt_5pct,
        breadth_adv_ratio=round(breadth_adv_ratio, 4) if breadth_adv_ratio is not None else None,
        eod_score=round(eod_val, 2) if eod_val is not None else None,
        block_reasons=block_reasons,
        pass_reasons=pass_reasons,
        watch_reasons=watch_reasons,
    )


def evaluate_eod_plan_live(
    signal_row: Mapping[str, Any] | None,
    live_quote: Mapping[str, Any] | None,
    *,
    horizon: str = "next_day",
) -> dict[str, Any]:
    """Overlay a live Halan quote onto a saved EOD candidate plan."""
    unavailable = {
        "live_price": None,
        "change_pct": None,
        "dist_to_target_pct": None,
        "dist_to_stop_pct": None,
        "intraday_status": "UNAVAILABLE",
    }
    if not isinstance(signal_row, Mapping) or not isinstance(live_quote, Mapping):
        return unavailable

    live_price = _num(live_quote, "lastTradePrice", "last_price", "last", "price")
    if live_price is None or live_price <= 0:
        return unavailable

    live_high = _num(live_quote, "highPrice", "high_price", "high")
    live_low = _num(live_quote, "lowPrice", "low_price", "low")
    latest_close = _num(signal_row, "latest_close", "reference", "close")
    ref_price = _num(live_quote, "refPrice", "ref_price") or latest_close

    if horizon == "swing":
        target = _num(signal_row, "swing_target", "next_day_target", "target")
        stop = _num(signal_row, "swing_stop_loss", "next_day_stop_loss", "stop")
    else:
        target = _num(signal_row, "next_day_target", "swing_target", "target")
        stop = _num(signal_row, "next_day_stop_loss", "swing_stop_loss", "stop")

    change_pct = _num(live_quote, "change_pct", "changePct")
    if change_pct is None and ref_price is not None and ref_price > 0:
        change_pct = ((live_price - ref_price) / ref_price) * 100.0

    dist_to_target = (
        ((target - live_price) / live_price) * 100.0
        if target is not None and target > 0
        else None
    )
    dist_to_stop = (
        ((live_price - stop) / live_price) * 100.0
        if stop is not None and stop > 0
        else None
    )

    if target is None and stop is None:
        intraday_status = "UNAVAILABLE"
    elif stop is not None and live_price <= stop:
        intraday_status = "STOPPED"
    elif target is not None and live_price >= target:
        intraday_status = "TARGET_HIT"
    elif stop is not None and live_low is not None and live_low > 0 and live_low <= stop:
        intraday_status = "STOPPED"
    elif target is not None and live_high is not None and live_high >= target:
        intraday_status = "TARGET_HIT"
    else:
        approaching = False
        if target is not None and dist_to_target is not None:
            if 0.0 < dist_to_target <= 1.0:
                approaching = True
            elif latest_close is not None and target > latest_close:
                progress = (live_price - latest_close) / (target - latest_close)
                if progress >= 0.70:
                    approaching = True
        if approaching:
            intraday_status = "APPROACHING"
        elif latest_close is not None and live_price > latest_close:
            intraday_status = "TRIGGERED"
        else:
            intraday_status = "WATCHING"

    return {
        "live_price": round(live_price, 4),
        "change_pct": round(change_pct, 4) if change_pct is not None else None,
        "dist_to_target_pct": round(dist_to_target, 4) if dist_to_target is not None else None,
        "dist_to_stop_pct": round(dist_to_stop, 4) if dist_to_stop is not None else None,
        "intraday_status": intraday_status,
    }


class IntradayShadowLedger:
    """Local JSON shadow ledger for tracking intraday scalp signals & expectancy."""

    def __init__(self, path: Path | None = None, *, max_entries: int = MAX_SHADOW_ENTRIES) -> None:
        self._explicit_path = Path(path) if path is not None else None
        self._max_entries = max(1, min(int(max_entries), MAX_SHADOW_ENTRIES))
        self._lock = threading.RLock()

    @property
    def path(self) -> Path:
        if self._explicit_path is not None:
            return self._explicit_path
        return app_data_dir() / "blotter" / "scalp_shadow.json"

    def _load_raw(self) -> list[dict[str, Any]]:
        target = self.path
        if not target.exists():
            return []
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("entries"), list):
                items = data["entries"]
            elif isinstance(data, list):
                items = data
            else:
                raise ValueError("Shadow ledger JSON has unexpected root structure")
            return [dict(item) for item in items if isinstance(item, Mapping)]
        except Exception as exc:
            backup = target.with_suffix(".corrupt.json")
            try:
                os.replace(target, backup)
            except OSError:
                pass
            _LOG.warning("Recovered corrupt scalp shadow ledger (%s); backup at %s", exc, backup)
            return []

    def _save_raw(self, entries: list[dict[str, Any]]) -> None:
        trimmed = entries[-self._max_entries :]
        _atomic_write_json(self.path, {"version": 1, "entries": trimmed})

    def record_signal(self, signal: ScalpSignal | Mapping[str, Any]) -> dict[str, Any]:
        payload = signal.to_dict() if isinstance(signal, ScalpSignal) else dict(signal)
        gross_pct = _finite_float(payload.get("gross_target_pct"))
        net_pct = _finite_float(payload.get("net_target_pct"))
        if gross_pct is not None and net_pct is not None and gross_pct >= net_pct:
            cost_pct = round(gross_pct - net_pct, 4)
        else:
            cost_pct = ScalpConfig().est_roundtrip_cost_pct

        entry: dict[str, Any] = {
            "entry_id": f"shd-{uuid.uuid4().hex[:10]}",
            "logged_at": _utc_now_iso(),
            "evaluated_at": str(payload.get("evaluated_at") or _utc_now_iso()),
            "symbol": _normalize_symbol(payload.get("symbol")),
            "isin": str(payload.get("isin") or "").strip().upper(),
            "company": str(payload.get("company") or "").strip(),
            "status": str(payload.get("status") or "WATCH"),
            "score": _finite_float(payload.get("score")),
            "is_t0_eligible": bool(payload.get("is_t0_eligible", True)),
            "is_otc": bool(payload.get("is_otc", False)),
            "last_price": _finite_float(payload.get("last_price")),
            "limit_entry": _finite_float(payload.get("limit_entry")) or _finite_float(payload.get("last_price")),
            "target_price": _finite_float(payload.get("target_price")),
            "stop_price": _finite_float(payload.get("stop_price")),
            "gross_target_pct": gross_pct,
            "net_target_pct": net_pct,
            "stop_pct": _finite_float(payload.get("stop_pct")),
            "est_roundtrip_cost_pct": cost_pct,
            "spread_pct": _finite_float(payload.get("spread_pct")),
            "imbalance_ratio": _finite_float(payload.get("imbalance_ratio")),
            "aggressor_buy_pct": _finite_float(payload.get("aggressor_buy_pct")),
            "vwap": _finite_float(payload.get("vwap")),
            "breadth_adv_ratio": _finite_float(payload.get("breadth_adv_ratio")),
            "eod_score": _finite_float(payload.get("eod_score")),
            "block_reasons": list(payload.get("block_reasons") or []),
            "watch_reasons": list(payload.get("watch_reasons") or []),
            "pass_reasons": list(payload.get("pass_reasons") or []),
            "resolved": False,
            "resolved_at": None,
            "outcome": "PENDING",
            "actual_high": None,
            "actual_low": None,
            "actual_close": None,
            "exit_price": None,
            "gross_return_pct": None,
            "net_return_pct": None,
            "notes": "",
        }
        with self._lock:
            entries = self._load_raw()
            entries.append(entry)
            self._save_raw(entries)
        return dict(entry)

    def resolve_entry(
        self,
        entry_id: str,
        actual_high: float,
        actual_low: float,
        actual_close: float,
        exit_price: float | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        hi = _finite_float(actual_high)
        lo = _finite_float(actual_low)
        cl = _finite_float(actual_close)
        if hi is None or lo is None or cl is None or hi <= 0 or lo <= 0 or cl <= 0:
            raise ValueError("actual_high, actual_low, and actual_close must be positive finite numbers.")
        if hi < lo:
            raise ValueError("actual_high must be >= actual_low.")
        explicit_exit = _finite_float(exit_price)
        if exit_price is not None and (explicit_exit is None or explicit_exit <= 0):
            raise ValueError("exit_price must be a positive finite number when provided.")

        with self._lock:
            entries = self._load_raw()
            target_entry: dict[str, Any] | None = None
            for item in entries:
                if item.get("entry_id") == entry_id:
                    target_entry = item
                    break
            if target_entry is None:
                raise KeyError(f"Shadow ledger entry not found: {entry_id}")

            entry_px = _finite_float(target_entry.get("limit_entry")) or _finite_float(target_entry.get("last_price"))
            target_px = _finite_float(target_entry.get("target_price"))
            stop_px = _finite_float(target_entry.get("stop_price"))
            cost_pct = _finite_float(target_entry.get("est_roundtrip_cost_pct"))
            if cost_pct is None:
                cost_pct = ScalpConfig().est_roundtrip_cost_pct

            if explicit_exit is not None:
                used_exit = explicit_exit
                gross_ret = ((used_exit - entry_px) / entry_px) * 100.0 if entry_px and entry_px > 0 else 0.0
                net_ret = gross_ret - cost_pct
                outcome = "WIN" if net_ret > 0 else "LOSS"
            else:
                stop_hit = stop_px is not None and lo <= stop_px
                target_hit = target_px is not None and hi >= target_px
                # Conservative ordering: if both hit without explicit fill price, assume stop hit first.
                if stop_hit:
                    used_exit = float(stop_px)
                    outcome = "STOPPED"
                elif target_hit:
                    used_exit = float(target_px)
                    outcome = "TARGET_HIT"
                else:
                    used_exit = cl
                    outcome = "CLOSED_EOD"
                gross_ret = ((used_exit - entry_px) / entry_px) * 100.0 if entry_px and entry_px > 0 else 0.0
                net_ret = gross_ret - cost_pct

            target_entry["resolved"] = True
            target_entry["resolved_at"] = _utc_now_iso()
            target_entry["outcome"] = outcome
            target_entry["actual_high"] = round(hi, 4)
            target_entry["actual_low"] = round(lo, 4)
            target_entry["actual_close"] = round(cl, 4)
            target_entry["exit_price"] = round(used_exit, 4)
            target_entry["gross_return_pct"] = round(gross_ret, 4)
            target_entry["net_return_pct"] = round(net_ret, 4)
            target_entry["notes"] = redact_secrets(str(notes or "").strip())

            self._save_raw(entries)
            return dict(target_entry)

    def list_entries(self, *, resolved_only: bool = False, limit: int | None = None) -> list[dict[str, Any]]:
        with self._lock:
            entries = self._load_raw()
        if resolved_only:
            entries = [e for e in entries if e.get("resolved")]
        result = [dict(e) for e in reversed(entries)]
        if limit is not None:
            result = result[: max(0, int(limit))]
        return result

    def summary_stats(self) -> dict[str, Any]:
        with self._lock:
            entries = self._load_raw()

        total_logged = len(entries)
        resolved = [e for e in entries if e.get("resolved") and _finite_float(e.get("net_return_pct")) is not None]
        resolved_count = len(resolved)
        pending_count = total_logged - resolved_count

        spreads = [s for e in entries if (s := _finite_float(e.get("spread_pct"))) is not None]
        avg_spread = round(sum(spreads) / len(spreads), 4) if spreads else None

        if resolved_count == 0:
            return {
                "total_logged": total_logged,
                "resolved": 0,
                "resolved_count": 0,
                "pending_count": pending_count,
                "wins": 0,
                "losses": 0,
                "win_rate": None,
                "win_rate_pct": None,
                "mean_net_return_pct": None,
                "expectancy_pct": None,
                "avg_spread": avg_spread,
                "avg_spread_pct": avg_spread,
            }

        returns = [float(e["net_return_pct"]) for e in resolved]
        wins = [r for r in returns if r > 0.0]
        losses = [r for r in returns if r <= 0.0]
        win_rate = len(wins) / resolved_count
        mean_net = sum(returns) / resolved_count
        avg_win = (sum(wins) / len(wins)) if wins else 0.0
        avg_loss = (sum(losses) / len(losses)) if losses else 0.0
        expectancy = (win_rate * avg_win) + ((1.0 - win_rate) * avg_loss)

        return {
            "total_logged": total_logged,
            "resolved": resolved_count,
            "resolved_count": resolved_count,
            "pending_count": pending_count,
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": round(win_rate, 4),
            "win_rate_pct": round(win_rate * 100.0, 2),
            "mean_net_return_pct": round(mean_net, 4),
            "expectancy_pct": round(expectancy, 4),
            "avg_spread": avg_spread,
            "avg_spread_pct": avg_spread,
        }


__all__ = [
    "EGX_HALT_PCT",
    "EGX_LIMIT_UP_PCT",
    "LIQUID_EGX30_DEFAULTS",
    "MAX_SHADOW_ENTRIES",
    "MAX_WATCHLIST_SIZE",
    "USER_EXCLUDED_SYMBOLS",
    "IntradayShadowLedger",
    "ScalpConfig",
    "ScalpSignal",
    "build_sniper_watchlist",
    "evaluate_eod_plan_live",
    "evaluate_intraday_scalp",
]
