"""Offline unit tests for live intraday scalp engine, shadow ledger, Claude->Telda bridge, and blotter."""

from __future__ import annotations

import json
import subprocess
from urllib.parse import parse_qs, urlparse

import pytest

from praecursor.desktop.services import claude_telda_bridge as bridge_mod
from praecursor.desktop.services.claude_telda_bridge import (
    CLAUDE_WEB_BASE,
    MAX_DEEPLINK_PROMPT_CHARS,
    LocalBlotterStore,
    TradeTicket,
    build_claude_deeplink,
    build_isolated_claude_env,
    build_login_command,
    build_telda_claude_prompt,
    dispatch_ticket_via_cli,
    find_claude_executable,
    format_telegram_ticket,
    isolated_claude_config_dir,
    probe_claude_bridge,
    validate_claude_url,
    validate_ticket,
)
from praecursor.desktop.services.intraday_scalp import (
    LIQUID_EGX30_DEFAULTS,
    MAX_SHADOW_ENTRIES,
    MAX_WATCHLIST_SIZE,
    IntradayShadowLedger,
    ScalpConfig,
    ScalpSignal,
    build_sniper_watchlist,
    evaluate_eod_plan_live,
    evaluate_intraday_scalp,
)


def _strong_quote(
    *,
    last: float = 85.60,
    ref: float = 85.00,
    turnover: float = 12_500_000.0,
    high: float | None = None,
    low: float | None = None,
) -> dict:
    return {
        "isin": "EGS60121C018",
        "lastTradePrice": last,
        "refPrice": ref,
        "highPrice": high if high is not None else max(last, ref),
        "lowPrice": low if low is not None else min(last, ref),
        "closePrice": ref,
        "cumVolume": 146_000,
        "cumTradeValue": turnover,
        "cumNumTransact": 412,
        "currency": "EGP",
    }


def _strong_book(*, best_bid: float = 85.55, best_ask: float = 85.70, imb: float = 0.42) -> dict:
    mid = (best_bid + best_ask) / 2.0
    spread_pct = ((best_ask - best_bid) / mid) * 100.0
    return {
        "bids": [{"price": best_bid, "qty": 14_000, "orders": 9, "cum_qty": 14_000}],
        "asks": [{"price": best_ask, "qty": 5_700, "orders": 4, "cum_qty": 5_700}],
        "best_bid": best_bid,
        "best_ask": best_ask,
        "mid_price": mid,
        "spread_egp": round(best_ask - best_bid, 4),
        "spread_pct": round(spread_pct, 4),
        "bid_depth_top5": 42_000,
        "ask_depth_top5": 17_150,
        "imbalance_ratio": imb,
        "is_otc": False,
    }


def _strong_tape(*, vwap: float = 85.30, aggr: float = 0.66) -> dict:
    return {
        "vwap": vwap,
        "buy_volume": 66_000,
        "sell_volume": 34_000,
        "aggressor_buy_pct": aggr,
        "net_delta_pct": round((aggr - (1.0 - aggr)) * 100.0, 2),
        "is_otc": False,
    }


def _valid_ticket(**overrides) -> TradeTicket:
    params = dict(
        symbol="COMI",
        isin="EGS60121C018",
        side="BUY",
        order_type="LIMIT",
        limit_price=85.70,
        quantity=100,
        estimated_value_egp=8_570.0,
        stop_price=84.20,
        target_price=89.09,
        net_target_pct=3.5,
        t0_eligible=True,
        is_otc=False,
        max_spread_pct=0.60,
        rationale="L2 bid imbalance +0.42, buyer tape 66%, above VWAP",
    )
    params.update(overrides)
    return TradeTicket(**params)


# ---------------------------------------------------------------------------
# MODULE 1: Intraday Scalp Engine & Shadow Ledger
# ---------------------------------------------------------------------------


def test_scalp_actionable_full_confirmation():
    sig = evaluate_intraday_scalp(
        "COMI.CA",
        "EGS60121C018",
        _strong_quote(),
        order_book=_strong_book(),
        tape=_strong_tape(),
        market_activity={"advanced": 110, "declined": 60, "unchanged": 20, "total": 190},
        company="Commercial International Bank",
        is_open=True,
        is_t0_eligible=True,
        is_otc=False,
        eod_score=84.6,
    )
    assert isinstance(sig, ScalpSignal)
    assert sig.symbol == "COMI"
    assert sig.status == "ACTIONABLE"
    assert sig.block_reasons == []
    assert sig.watch_reasons == []
    assert sig.score >= 75.0
    assert sig.limit_entry == pytest.approx(85.70)
    assert sig.gross_target_pct == pytest.approx(3.95)
    assert sig.net_target_pct == pytest.approx(3.5)
    assert sig.target_price == pytest.approx(round(85.70 * 1.0395, 4))
    assert sig.stop_price == pytest.approx(round(85.70 * (1.0 - 0.0175), 4))
    assert sig.net_rr == pytest.approx(round(3.5 / (1.75 + 0.45), 4))
    assert sig.above_vwap is True
    assert sig.target_crosses_halt_5pct is False

    serialized = json.dumps(sig.to_dict())
    decoded = json.loads(serialized)
    assert decoded["symbol"] == "COMI"
    assert decoded["status"] == "ACTIONABLE"


def test_scalp_hard_blocks_all_gates():
    # 1. OTC is unconditionally hard-blocked even if config.block_otc=False.
    sig_otc = evaluate_intraday_scalp(
        "OTCX",
        "EGS99999C011",
        _strong_quote(),
        order_book=_strong_book(),
        tape=_strong_tape(),
        is_otc=True,
        config=ScalpConfig(block_otc=False),
    )
    assert sig_otc.status == "BLOCKED"
    assert "OTC_BLOCKED" in sig_otc.block_reasons
    assert sig_otc.score == 0.0

    # OTC flagged inside order book or quote is also blocked.
    book_otc = _strong_book()
    book_otc["is_otc"] = True
    sig_book_otc = evaluate_intraday_scalp("COMI", "EGS60121C018", _strong_quote(), order_book=book_otc)
    assert "OTC_BLOCKED" in sig_book_otc.block_reasons
    assert sig_book_otc.is_otc is True

    # 2. Not T+0 eligible.
    sig_t0 = evaluate_intraday_scalp(
        "COMI", "EGS60121C018", _strong_quote(), _strong_book(), _strong_tape(), is_t0_eligible=False
    )
    assert sig_t0.status == "BLOCKED"
    assert "NOT_T0_ELIGIBLE" in sig_t0.block_reasons

    # 3. Market closed.
    sig_closed = evaluate_intraday_scalp(
        "COMI", "EGS60121C018", _strong_quote(), _strong_book(), _strong_tape(), is_open=False
    )
    assert sig_closed.status == "BLOCKED"
    assert "MARKET_CLOSED" in sig_closed.block_reasons

    # 4. Invalid quotes.
    for bad_quote in (None, {}, {"lastTradePrice": 0, "refPrice": 85.0}, {"lastTradePrice": 85.0, "refPrice": 0}):
        sig_bad = evaluate_intraday_scalp("COMI", "EGS60121C018", bad_quote)
        assert sig_bad.status == "BLOCKED"
        assert "INVALID_QUOTE" in sig_bad.block_reasons
        assert sig_bad.score == 0.0

    # 5. Risk-off breadth (33/189 = 17.5% — both normalized and raw Halan items format).
    sig_riskoff_norm = evaluate_intraday_scalp(
        "COMI",
        "EGS60121C018",
        _strong_quote(),
        _strong_book(),
        _strong_tape(),
        market_activity={"advanced": 33, "declined": 140, "unchanged": 16, "total": 189},
    )
    assert sig_riskoff_norm.status == "BLOCKED"
    assert "RISK_OFF_BREADTH" in sig_riskoff_norm.block_reasons
    assert sig_riskoff_norm.breadth_adv_ratio == pytest.approx(33 / 189, abs=1e-3)

    sig_riskoff_raw = evaluate_intraday_scalp(
        "COMI",
        "EGS60121C018",
        _strong_quote(),
        _strong_book(),
        _strong_tape(),
        market_activity={
            "items": [
                {"description": "ADVANCED", "symbolsTraded": 33},
                {"description": "TOTAL", "symbolsTraded": 189},
            ]
        },
    )
    assert "RISK_OFF_BREADTH" in sig_riskoff_raw.block_reasons

    # 6. Wide spread blocks and falls back limit_entry to last_price.
    wide_book = _strong_book(best_bid=85.00, best_ask=86.10, imb=0.40)
    sig_spread = evaluate_intraday_scalp(
        "COMI", "EGS60121C018", _strong_quote(last=85.50, ref=85.00), wide_book, _strong_tape()
    )
    assert sig_spread.status == "BLOCKED"
    assert "SPREAD_TOO_WIDE" in sig_spread.block_reasons
    assert sig_spread.limit_entry == pytest.approx(85.50)

    # 7. Already up > +2.80% beneath +5% halt.
    sig_chase = evaluate_intraday_scalp(
        "COMI",
        "EGS60121C018",
        _strong_quote(last=87.80, ref=85.00),
        _strong_book(best_bid=87.75, best_ask=87.85),
        _strong_tape(vwap=86.90),
    )
    assert sig_chase.status == "BLOCKED"
    assert "NEAR_HALT_5PCT" in sig_chase.block_reasons

    # 8. Insufficient runway for net target inside +10% limit-up ceiling.
    sig_runway = evaluate_intraday_scalp(
        "COMI",
        "EGS60121C018",
        _strong_quote(last=102.50, ref=100.0),
        _strong_book(best_bid=102.45, best_ask=102.55),
        _strong_tape(vwap=101.80),
        config=ScalpConfig(target_net_pct=7.5),
    )
    assert sig_runway.status == "BLOCKED"
    assert "INSUFFICIENT_RUNWAY_FOR_NET_TARGET" in sig_runway.block_reasons

    # 9. Low turnover.
    sig_liq = evaluate_intraday_scalp(
        "COMI",
        "EGS60121C018",
        _strong_quote(turnover=420_000.0),
        _strong_book(),
        _strong_tape(),
    )
    assert sig_liq.status == "BLOCKED"
    assert "LOW_TURNOVER" in sig_liq.block_reasons


def test_scalp_target_crosses_halt_5pct_warning():
    # Up +2.0% (<= 2.80% chase cap), +3.95% gross target reaches ~+6.15% > +5% halt but < +10% limit-up.
    sig = evaluate_intraday_scalp(
        "COMI",
        "EGS60121C018",
        _strong_quote(last=102.00, ref=100.00),
        _strong_book(best_bid=101.95, best_ask=102.10, imb=0.35),
        _strong_tape(vwap=101.20, aggr=0.65),
        market_activity={"adv_ratio": 0.55},
    )
    assert sig.status == "ACTIONABLE"
    assert sig.target_crosses_halt_5pct is True
    assert sig.target_price > 105.0
    assert sig.target_price < 110.0


def test_scalp_soft_watch_conditions_and_percent_scale_normalization():
    # Missing book and tape -> WATCH (not BLOCKED).
    sig_missing = evaluate_intraday_scalp(
        "COMI",
        "EGS60121C018",
        _strong_quote(),
        order_book=None,
        tape=None,
        market_activity={"adv_ratio": 0.52},
    )
    assert sig_missing.status == "WATCH"
    assert sig_missing.block_reasons == []
    assert "NO_ORDERBOOK" in sig_missing.watch_reasons
    assert "NO_INTRADAY_TAPE" in sig_missing.watch_reasons

    # Weak book imbalance, weak tape aggression, and below VWAP -> WATCH.
    sig_weak = evaluate_intraday_scalp(
        "COMI",
        "EGS60121C018",
        _strong_quote(last=85.10, ref=85.00),
        order_book=_strong_book(best_bid=85.05, best_ask=85.15, imb=0.05),
        tape=_strong_tape(vwap=85.50, aggr=0.48),
        market_activity={"adv_ratio": 0.50},
    )
    assert sig_weak.status == "WATCH"
    assert set(sig_weak.watch_reasons) == {"WEAK_BOOK_IMBALANCE", "WEAK_TAPE_AGGRESSION", "BELOW_VWAP"}
    assert sig_weak.above_vwap is False

    # Aggressor buy pct passed in 0..100 scale normalizes cleanly.
    sig_pct = evaluate_intraday_scalp(
        "COMI",
        "EGS60121C018",
        _strong_quote(),
        order_book=_strong_book(),
        tape={"vwap": 85.20, "aggressor_buy_pct": 65.0},
        market_activity={"adv_ratio": 55.0},
    )
    assert sig_pct.status == "ACTIONABLE"
    assert sig_pct.aggressor_buy_pct == pytest.approx(0.65)
    assert sig_pct.breadth_adv_ratio == pytest.approx(0.55)


def test_build_sniper_watchlist_priority_dedup_otc_and_cap_20(sample_snapshot):
    symbol_cache = {
        "COMI": {"isin": "EGS60121C018", "engName": "CIB", "is_otc": False},
        "OTCSYM": {"isin": "EGS99999C019", "engName": "OTC Deal Co", "is_otc": True},
        "TMGH": {"isin": "EGS69101C011", "engName": "TMG Holding", "is_otc": False},
    }
    watchlist = build_sniper_watchlist(
        sample_snapshot,
        custom_symbols=["comi.ca", "OTCSYM", "CUSTOM1", "COMI"],
        t0_isins={"EGS60121C018"},
        symbol_cache=symbol_cache,
        max_size=50,  # must still cap strictly at 20!
    )
    assert len(watchlist) == MAX_WATCHLIST_SIZE
    symbols = [row["symbol"] for row in watchlist]
    assert len(symbols) == len(set(symbols))
    assert "OTCSYM" not in symbols
    assert symbols[0] == "COMI"
    assert symbols[1] == "CUSTOM1"
    assert symbols[2] == "TMGH"
    # Enriched custom COMI retains snapshot EOD score & cache ISIN.
    assert watchlist[0]["isin"] == "EGS60121C018"
    assert watchlist[0]["eod_score"] == pytest.approx(84.6)
    assert watchlist[0]["is_t0_eligible"] is True
    # TMGH ISIN not in t0_isins -> marked False.
    assert watchlist[2]["is_t0_eligible"] is False
    assert all(row["is_otc"] is False for row in watchlist)
    # EGX30 defaults fill remaining slots.
    assert any(sym in symbols for sym in LIQUID_EGX30_DEFAULTS)


def test_evaluate_eod_plan_live_all_statuses(sample_snapshot):
    comi = sample_snapshot["signals"][0]  # close=85.10, target=87.20, stop=83.60

    assert evaluate_eod_plan_live(comi, None)["intraday_status"] == "UNAVAILABLE"
    assert evaluate_eod_plan_live(sample_snapshot["signals"][2], _strong_quote())["intraday_status"] == "UNAVAILABLE"

    hit = evaluate_eod_plan_live(comi, {"lastTradePrice": 87.35, "refPrice": 85.10})
    assert hit["intraday_status"] == "TARGET_HIT"
    assert hit["dist_to_target_pct"] < 0

    hit_by_high = evaluate_eod_plan_live(comi, {"lastTradePrice": 86.50, "highPrice": 87.30, "lowPrice": 85.00, "refPrice": 85.10})
    assert hit_by_high["intraday_status"] == "TARGET_HIT"

    stopped = evaluate_eod_plan_live(comi, {"lastTradePrice": 83.40, "refPrice": 85.10})
    assert stopped["intraday_status"] == "STOPPED"
    assert stopped["dist_to_stop_pct"] < 0

    stopped_by_low = evaluate_eod_plan_live(comi, {"lastTradePrice": 84.50, "highPrice": 85.30, "lowPrice": 83.55, "refPrice": 85.10})
    assert stopped_by_low["intraday_status"] == "STOPPED"

    approaching = evaluate_eod_plan_live(comi, {"lastTradePrice": 86.65, "refPrice": 85.10})
    assert approaching["intraday_status"] == "APPROACHING"

    triggered = evaluate_eod_plan_live(comi, {"lastTradePrice": 85.75, "refPrice": 85.10})
    assert triggered["intraday_status"] == "TRIGGERED"

    watching = evaluate_eod_plan_live(comi, {"lastTradePrice": 84.70, "refPrice": 85.10})
    assert watching["intraday_status"] == "WATCHING"

    swing = evaluate_eod_plan_live(comi, {"lastTradePrice": 91.20, "refPrice": 85.10}, horizon="swing")
    assert swing["intraday_status"] == "TARGET_HIT"


def test_shadow_ledger_lifecycle_cap_and_corrupt_recovery(isolated_env):
    ledger = IntradayShadowLedger()
    assert ledger.path == isolated_env / "blotter" / "scalp_shadow.json"
    assert MAX_SHADOW_ENTRIES == 500

    sig = evaluate_intraday_scalp(
        "COMI",
        "EGS60121C018",
        _strong_quote(last=100.0, ref=100.0),
        order_book=_strong_book(best_bid=99.95, best_ask=100.00, imb=0.40),
        tape=_strong_tape(vwap=99.80, aggr=0.65),
        market_activity={"adv_ratio": 0.55},
    )

    e1 = ledger.record_signal(sig)
    e2 = ledger.record_signal(sig)
    e3 = ledger.record_signal(sig)
    assert len(ledger.list_entries()) == 3

    # e1 hits target (+3.95% gross - 0.45% cost = +3.50% net).
    r1 = ledger.resolve_entry(
        e1["entry_id"],
        actual_high=104.20,
        actual_low=99.60,
        actual_close=103.50,
        notes="Bearer secret_token_should_be_redacted",
    )
    assert r1["outcome"] == "TARGET_HIT"
    assert r1["net_return_pct"] == pytest.approx(3.5, abs=0.02)
    assert "secret_token_should_be_redacted" not in r1["notes"]
    assert "[REDACTED]" in r1["notes"]

    # e2 hits BOTH stop and target -> conservative rule resolves as STOPPED.
    r2 = ledger.resolve_entry(e2["entry_id"], actual_high=105.00, actual_low=97.90, actual_close=104.00)
    assert r2["outcome"] == "STOPPED"
    assert r2["net_return_pct"] == pytest.approx(-2.20, abs=0.02)

    stats = ledger.summary_stats()
    assert stats["total_logged"] == 3
    assert stats["resolved_count"] == 2
    assert stats["pending_count"] == 1
    assert stats["wins"] == 1
    assert stats["losses"] == 1
    assert stats["win_rate"] == pytest.approx(0.5)
    assert stats["mean_net_return_pct"] == pytest.approx(0.65, abs=0.02)
    assert stats["expectancy_pct"] == pytest.approx(0.65, abs=0.02)
    assert stats["avg_spread_pct"] is not None

    # e3 resolved with explicit exit price.
    r3 = ledger.resolve_entry(e3["entry_id"], actual_high=102.0, actual_low=99.5, actual_close=101.0, exit_price=101.50)
    assert r3["outcome"] == "WIN"
    assert r3["net_return_pct"] == pytest.approx(1.05, abs=0.02)

    # Cap enforcement.
    capped = IntradayShadowLedger(isolated_env / "blotter" / "capped_shadow.json", max_entries=3)
    for _ in range(5):
        capped.record_signal(sig)
    assert len(capped.list_entries()) == 3

    # Corrupt JSON recovery.
    ledger.path.write_text("{corrupt json", encoding="utf-8")
    assert ledger.list_entries() == []
    assert ledger.path.with_suffix(".corrupt.json").exists()


# ---------------------------------------------------------------------------
# MODULE 2: Claude -> Telda Dual-Mode Bridge & Local Blotter
# ---------------------------------------------------------------------------


def test_validate_ticket_enforces_all_safety_guards():
    ok, errs = validate_ticket(_valid_ticket())
    assert ok is True
    assert errs == []

    # OTC blocked.
    ok, errs = validate_ticket(_valid_ticket(is_otc=True))
    assert ok is False
    assert any("OTC_BLOCKED" in e for e in errs)

    # Non-LIMIT (MARKET) blocked.
    ok, errs = validate_ticket(_valid_ticket(order_type="MARKET"))
    assert ok is False
    assert any("LIMIT_ONLY" in e for e in errs)

    # Invalid side.
    ok, errs = validate_ticket(_valid_ticket(side="HOLD"))
    assert ok is False
    assert any("INVALID_SIDE" in e for e in errs)

    # Non-positive limit price & quantity.
    ok, errs = validate_ticket(_valid_ticket(limit_price=0.0, quantity=0, estimated_value_egp=0.0))
    assert ok is False
    assert any("INVALID_LIMIT_PRICE" in e for e in errs)
    assert any("INVALID_QUANTITY" in e for e in errs)

    # Exceeding EGP cap (both direct estimated_value_egp and spoofed lower estimated_value_egp).
    ok, errs = validate_ticket(_valid_ticket(limit_price=100.0, quantity=300, estimated_value_egp=30_000.0))
    assert ok is False
    assert any("ORDER_CAP_EXCEEDED" in e for e in errs)

    ok, errs = validate_ticket(_valid_ticket(limit_price=100.0, quantity=300, estimated_value_egp=500.0))
    assert ok is False
    assert any("ORDER_CAP_EXCEEDED" in e for e in errs)

    # Market closed.
    ok, errs = validate_ticket(_valid_ticket(), market_open=False)
    assert ok is False
    assert any("MARKET_CLOSED" in e for e in errs)

    # Not T+0 eligible when required.
    ok, errs = validate_ticket(_valid_ticket(t0_eligible=False), require_t0_for_scalp=True)
    assert ok is False
    assert any("NOT_T0_ELIGIBLE" in e for e in errs)

    # Invalid ISINs.
    for bad_isin in ("", "EGS60121C01", "EGS60121C0189", "123456789012", "EGS60121C01X"):
        ok, errs = validate_ticket(_valid_ticket(isin=bad_isin))
        assert ok is False
        assert any("INVALID_ISIN" in e for e in errs)


def test_mode_a_prompt_deeplink_url_allowlist_and_telegram():
    tkt = _valid_ticket()
    prompt = build_telda_claude_prompt(tkt)
    assert "Telda" in prompt
    assert "LIMIT" in prompt
    assert "COMI" in prompt
    assert "EGS60121C018" in prompt
    assert "0.60%" in prompt

    # OTC and MARKET tickets cannot even build prompts or deep-links.
    with pytest.raises(ValueError, match="OTC_BLOCKED"):
        build_claude_deeplink(_valid_ticket(is_otc=True))
    with pytest.raises(ValueError, match="LIMIT_ONLY"):
        build_claude_deeplink(_valid_ticket(order_type="MARKET"))

    # Deep-link generation & strict URL allowlist.
    url = build_claude_deeplink(tkt)
    assert url.startswith(f"{CLAUDE_WEB_BASE}?q=")
    assert validate_claude_url(url) == url

    # Truncation cap <= 3500 chars for huge rationale.
    huge_tkt = _valid_ticket(rationale="X" * 5000)
    huge_url = build_claude_deeplink(huge_tkt)
    parsed = urlparse(huge_url)
    q_val = parse_qs(parsed.query)["q"][0]
    assert len(q_val) <= MAX_DEEPLINK_PROMPT_CHARS
    assert q_val.endswith("...")

    # URL allowlist rejects unsafe targets.
    for bad_url in (
        "http://claude.ai/new?q=hi",
        "https://evil.example/new?q=hi",
        "https://claude.ai.evil.example/new",
        "https://sub.claude.ai/new",
        "https://user:pass@claude.ai/new",
        "https://claude.ai:8443/new",
        "https://claude.ai/new/../../admin",
        "https://claude.ai/new?q=a\nb",
    ):
        with pytest.raises(ValueError):
            validate_claude_url(bad_url)

    # Telegram mirror redacts secrets.
    tg = format_telegram_ticket(_valid_ticket(rationale="Bearer my_secret_tok_999"))
    assert "COMI" in tg
    assert "LIMIT ONLY" in tg
    assert "my_secret_tok_999" not in tg


def test_mode_b_isolated_env_and_user_claude_settings_untouched(isolated_env, tmp_path, monkeypatch):
    fake_home = tmp_path / "user_home"
    user_claude_dir = fake_home / ".claude"
    user_claude_dir.mkdir(parents=True)
    user_settings = user_claude_dir / "settings.json"
    original_content = json.dumps({"env": {"ANTHROPIC_BASE_URL": "https://user-proxy.local"}})
    user_settings.write_text(original_content, encoding="utf-8")

    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://user-proxy.local")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "sk-ant-proxy-secret-token-123456")

    cfg_dir = isolated_claude_config_dir()
    assert cfg_dir == isolated_env / "claude_profile"
    assert cfg_dir.is_dir()

    env = build_isolated_claude_env()
    assert env["CLAUDE_CONFIG_DIR"] == str(cfg_dir)
    assert env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "true"
    assert "ANTHROPIC_BASE_URL" not in env
    assert "ANTHROPIC_AUTH_TOKEN" not in env

    login_cmd = build_login_command()
    assert "CLAUDE_CONFIG_DIR" in login_cmd
    assert str(cfg_dir) in login_cmd
    assert "ANTHROPIC_BASE_URL" in login_cmd
    assert "ANTHROPIC_AUTH_TOKEN" in login_cmd
    assert "claude auth login --claudeai" in login_cmd

    # Verify user ~/.claude/settings.json was never modified.
    assert user_settings.read_text(encoding="utf-8") == original_content


def test_find_claude_executable_prefers_native_exe(tmp_path, monkeypatch):
    fake_appdata = tmp_path / "Roaming"
    native_exe = fake_appdata / "npm" / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    native_exe.parent.mkdir(parents=True)
    native_exe.write_bytes(b"MZ")

    monkeypatch.setenv("APPDATA", str(fake_appdata))
    monkeypatch.setattr(bridge_mod.shutil, "which", lambda _name: r"C:\Users\x\AppData\Roaming\npm\claude.cmd")
    assert find_claude_executable() == str(native_exe)

    # Fallback to shutil.which when APPDATA exe does not exist.
    native_exe.unlink()
    assert find_claude_executable() == r"C:\Users\x\AppData\Roaming\npm\claude.cmd"

    # Returns None when neither exists.
    monkeypatch.setattr(bridge_mod.shutil, "which", lambda _name: None)
    assert find_claude_executable() is None


def test_probe_claude_bridge_mocked_states(isolated_env, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://should-be-stripped.local")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "sk-ant-should-be-stripped-999999")
    monkeypatch.setattr(bridge_mod, "find_claude_executable", lambda: r"C:\fake\claude.exe")

    captured: dict = {}

    def _fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        stdout = "\n".join(
            [
                json.dumps(
                    {
                        "type": "system",
                        "subtype": "init",
                        "mcp_servers": [
                            {"name": "claude.ai Telda", "status": "connected"},
                            {"name": "claude.ai Halan", "status": "connected"},
                        ],
                    }
                ),
                json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "OK"}),
            ]
        )
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(bridge_mod.subprocess, "run", _fake_run)
    res = probe_claude_bridge(timeout_seconds=12.0)

    assert res["cli_found"] is True
    assert res["executable"] == r"C:\fake\claude.exe"
    assert res["logged_in"] is True
    assert res["telda_detected"] is True
    assert res["status"] == "READY"
    assert len(res["mcp_servers"]) == 2
    assert captured["cmd"] == [
        r"C:\fake\claude.exe",
        "-p",
        "Reply OK",
        "--setting-sources",
        "",
        "--max-turns",
        "1",
        "--output-format",
        "stream-json",
        "--verbose",
    ]
    assert captured["kwargs"]["stdin"] is subprocess.DEVNULL
    assert "ANTHROPIC_BASE_URL" not in captured["kwargs"]["env"]
    assert "ANTHROPIC_AUTH_TOKEN" not in captured["kwargs"]["env"]
    assert captured["kwargs"]["env"]["CLAUDE_CONFIG_DIR"] == str(isolated_env / "claude_profile")
    assert captured["kwargs"]["env"]["ENABLE_CLAUDEAI_MCP_SERVERS"] == "true"

    # Logged in, no Telda MCP.
    def _fake_no_telda(cmd, **_kwargs):
        stdout = "\n".join(
            [
                json.dumps({"type": "system", "subtype": "init", "mcp_servers": [{"name": "other", "status": "connected"}]}),
                json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "OK"}),
            ]
        )
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(bridge_mod.subprocess, "run", _fake_no_telda)
    res_no_telda = probe_claude_bridge()
    assert res_no_telda["logged_in"] is True
    assert res_no_telda["telda_detected"] is False
    assert res_no_telda["status"] == "NO_TELDA_MCP"

    # Not logged in.
    def _fake_not_logged_in(cmd, **_kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="Not logged in. Please run /login.")

    monkeypatch.setattr(bridge_mod.subprocess, "run", _fake_not_logged_in)
    res_login = probe_claude_bridge()
    assert res_login["logged_in"] is False
    assert res_login["status"] == "LOGIN_REQUIRED"

    # Timeout.
    def _fake_timeout(cmd, **_kwargs):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=5.0)

    monkeypatch.setattr(bridge_mod.subprocess, "run", _fake_timeout)
    res_to = probe_claude_bridge(timeout_seconds=5.0)
    assert res_to["status"] == "TIMEOUT"
    assert res_to["logged_in"] is False

    # CLI missing.
    monkeypatch.setattr(bridge_mod, "find_claude_executable", lambda: None)
    res_missing = probe_claude_bridge()
    assert res_missing["cli_found"] is False
    assert res_missing["status"] == "CLI_NOT_FOUND"


def test_dispatch_ticket_via_cli_validation_mocked_pipe_and_redaction(isolated_env, monkeypatch):
    # Invalid ticket MUST be rejected before touching subprocess.
    called = False

    def _must_not_run(*_args, **_kwargs):
        nonlocal called
        called = True
        raise AssertionError("subprocess.run must never be invoked for invalid tickets")

    monkeypatch.setattr(bridge_mod.subprocess, "run", _must_not_run)
    rejected = dispatch_ticket_via_cli(_valid_ticket(is_otc=True))
    assert rejected["ok"] is False
    assert rejected["status"] == "REJECTED"
    assert called is False

    rejected_mkt = dispatch_ticket_via_cli(_valid_ticket(order_type="MARKET"))
    assert rejected_mkt["ok"] is False
    assert rejected_mkt["status"] == "REJECTED"
    assert called is False

    # Valid ticket invokes isolated CLI and redacts secrets + extracts order ref.
    monkeypatch.setattr(bridge_mod, "find_claude_executable", lambda: r"C:\fake\claude.exe")
    captured: dict = {}

    def _fake_dispatch(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        payload = {
            "type": "result",
            "is_error": False,
            "result": (
                "Telda buying power verified (22,400 EGP). Spread 0.18% OK. "
                "Staged BUY LIMIT 100 COMI @ 85.70 EGP. "
                "Telda Order Ref: TLD-20261217-0042. "
                "Debug leaked Bearer topsecret_bearer_token_123 and sk-ant-api03-SECRETKEY1234567890"
            ),
        }
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(bridge_mod.subprocess, "run", _fake_dispatch)
    tkt = _valid_ticket()
    res = dispatch_ticket_via_cli(tkt, timeout_seconds=30.0)

    assert res["ok"] is True
    assert res["status"] == "DISPATCHED"
    assert res["telda_order_ref"] == "TLD-20261217-0042"
    assert tkt.status == "DISPATCHED"
    assert tkt.telda_order_ref == "TLD-20261217-0042"
    assert "topsecret_bearer_token_123" not in res["response"]
    assert "sk-ant-api03-SECRETKEY1234567890" not in res["response"]
    assert "[REDACTED]" in res["response"]
    assert "[REDACTED_ANTHROPIC_KEY]" in res["response"]
    assert captured["kwargs"]["stdin"] is subprocess.DEVNULL
    assert "--setting-sources" in captured["cmd"]
    assert "--output-format" in captured["cmd"]
    assert "json" in captured["cmd"]
    assert "--max-turns" in captured["cmd"]
    assert "4" in captured["cmd"]


def test_local_blotter_store_tickets_positions_and_pnl(isolated_env):
    store = LocalBlotterStore()
    assert store.tickets_path == isolated_env / "blotter" / "tickets.json"
    assert store.positions_path == isolated_env / "blotter" / "positions.json"

    # Ticket CRUD.
    t1 = _valid_ticket(ticket_id="tkt-001")
    saved = store.save_ticket(t1)
    assert saved["ticket_id"] == "tkt-001"
    updated = store.update_ticket("tkt-001", status="DISPATCHED", telda_order_ref="TLD-777")
    assert updated["status"] == "DISPATCHED"
    assert updated["telda_order_ref"] == "TLD-777"
    listed = store.list_tickets(status="DISPATCHED", symbol="COMI")
    assert len(listed) == 1
    assert listed[0]["telda_order_ref"] == "TLD-777"

    # OTC position hard-blocked.
    with pytest.raises(ValueError, match="OTC_BLOCKED"):
        store.add_position("OTCX", "EGS99999C011", 100, 10.0, is_otc=True)

    # Add two open positions (standard args + dict payload).
    p1 = store.add_position("COMI", "EGS60121C018", 100, 85.00, stop_price=83.50, target_price=88.40)
    p2 = store.add_position({"symbol": "TMGH", "isin": "EGS69101C011", "quantity": 200, "entry_price": 58.00})
    p3 = store.add_position("HRHO", "EGS69101C022", 100, 20.00)

    # Close p3 for realized profit (+100 EGP).
    closed_p3 = store.close_position(p3["position_id"], 21.00, notes="Scaled out on strength")
    assert closed_p3["status"] == "CLOSED"
    assert closed_p3["realized_pnl_egp"] == pytest.approx(100.0)
    assert closed_p3["realized_pnl_pct"] == pytest.approx(5.0)

    assert len(store.list_positions(include_closed=False)) == 2
    assert len(store.list_positions(include_closed=True)) == 3

    # Portfolio P&L with live quotes for COMI (+200 EGP) and unquoted TMGH (marked at cost).
    pnl = store.compute_portfolio_pnl(
        {
            "EGS60121C018": {"lastTradePrice": 87.00},
        }
    )
    assert pnl["open_count"] == 2
    assert pnl["closed_count"] == 1
    assert pnl["total_cost_egp"] == pytest.approx(8_500.0 + 11_600.0)
    assert pnl["total_market_value_egp"] == pytest.approx(8_700.0 + 11_600.0)
    assert pnl["total_unrealized_egp"] == pytest.approx(200.0)
    assert pnl["total_realized_egp"] == pytest.approx(100.0)
    assert pnl["total_pnl_egp"] == pytest.approx(300.0)

    by_id = {row["position_id"]: row for row in pnl["positions"]}
    assert by_id[p1["position_id"]]["unrealized_egp"] == pytest.approx(200.0)
    assert by_id[p1["position_id"]]["quote_available"] is True
    assert by_id[p2["position_id"]]["unrealized_egp"] == pytest.approx(0.0)
    assert by_id[p2["position_id"]]["quote_available"] is False

    # Corrupt file recovery.
    store.tickets_path.write_text("not-json", encoding="utf-8")
    assert store.list_tickets() == []
    assert store.tickets_path.with_suffix(".corrupt.json").exists()


def test_scalp_fallback_derivation_from_raw_book_and_trades():
    raw_book = {
        "bids": [{"price": 85.50, "qty": 12_000}, {"price": 85.40, "qty": 8_000}],
        "asks": [{"price": 85.65, "qty": 4_000}, {"price": 85.75, "qty": 6_000}],
    }
    raw_tape = {
        "trades": [
            {"price": 85.60, "volume": 7_000, "buyOrderNumber": 2002, "sellOrderNumber": 1001},
            {"price": 85.40, "volume": 3_000, "buyOrderNumber": 1002, "sellOrderNumber": 2005},
        ]
    }
    sig = evaluate_intraday_scalp(
        "COMI",
        "EGS60121C018",
        _strong_quote(last=85.60, ref=85.00),
        order_book=raw_book,
        tape=raw_tape,
        market_activity={"adv_ratio": 0.55},
    )
    assert sig.status == "ACTIONABLE"
    assert sig.imbalance_ratio == pytest.approx((20_000 - 10_000) / 30_000, abs=1e-3)
    assert sig.aggressor_buy_pct == pytest.approx(0.7, abs=1e-3)
    assert sig.vwap == pytest.approx((85.60 * 7_000 + 85.40 * 3_000) / 10_000, abs=1e-3)
    assert sig.above_vwap is True


def test_probe_telda_needs_auth_and_dispatch_failures(isolated_env, monkeypatch):
    monkeypatch.setattr(bridge_mod, "find_claude_executable", lambda: r"C:\fake\claude.exe")

    def _fake_needs_auth(cmd, **_kwargs):
        stdout = "\n".join(
            [
                json.dumps(
                    {
                        "type": "system",
                        "subtype": "init",
                        "mcp_servers": [{"name": "claude.ai Telda", "status": "needs-auth"}],
                    }
                ),
                json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "OK"}),
            ]
        )
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(bridge_mod.subprocess, "run", _fake_needs_auth)
    res_auth = probe_claude_bridge()
    assert res_auth["logged_in"] is True
    assert res_auth["telda_detected"] is False
    assert res_auth["status"] == "TELDA_AUTH_REQUIRED"

    # Dispatch timeout.
    def _fake_timeout(cmd, **_kwargs):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=10.0)

    monkeypatch.setattr(bridge_mod.subprocess, "run", _fake_timeout)
    tkt = _valid_ticket()
    res_to = dispatch_ticket_via_cli(tkt, timeout_seconds=10.0)
    assert res_to["ok"] is False
    assert res_to["status"] == "TIMEOUT"
    assert tkt.status == "TIMEOUT"

    # Dispatch non-zero error with secret redaction.
    def _fake_err(cmd, **_kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="Error with token=super_secret_val")

    monkeypatch.setattr(bridge_mod.subprocess, "run", _fake_err)
    tkt2 = _valid_ticket()
    res_err = dispatch_ticket_via_cli(tkt2)
    assert res_err["ok"] is False
    assert res_err["status"] == "FAILED"
    assert "super_secret_val" not in res_err["response"]


def test_blotter_and_ledger_edge_cases(isolated_env):
    ledger = IntradayShadowLedger()
    empty_stats = ledger.summary_stats()
    assert empty_stats["total_logged"] == 0
    assert empty_stats["win_rate"] is None
    assert empty_stats["expectancy_pct"] is None
    with pytest.raises(KeyError):
        ledger.resolve_entry("missing-id", 10.0, 9.0, 9.5)

    store = LocalBlotterStore()
    with pytest.raises(KeyError):
        store.update_ticket("missing-tkt", status="CANCELLED")
    with pytest.raises(KeyError):
        store.close_position("missing-pos", 10.0)

    pos = store.add_position("COMI", "EGS60121C018", 100, 100.0)
    closed = store.close_position(pos["position_id"], 104.0, fee_pct=0.45)
    assert closed["realized_pnl_egp"] == pytest.approx(355.0)
    assert closed["realized_pnl_pct"] == pytest.approx(3.55)
    with pytest.raises(ValueError, match="already closed"):
        store.close_position(pos["position_id"], 105.0)


def test_user_excluded_27_stocks_blocked_across_watchlist_scalp_and_tickets(sample_snapshot):
    from praecursor.desktop.services.intraday_scalp import USER_EXCLUDED_SYMBOLS

    assert len(USER_EXCLUDED_SYMBOLS) == 27
    for sym in ("APPC", "IRON", "RAKT", "VLMR", "VLMRA", "EGSA", "SUCE"):
        assert sym in USER_EXCLUDED_SYMBOLS

    wl = build_sniper_watchlist(
        sample_snapshot,
        custom_symbols=["IRON", "VLMR", "COMI"],
        max_size=20,
    )
    wl_syms = {row["symbol"] for row in wl}
    assert "COMI" in wl_syms
    assert "IRON" not in wl_syms
    assert "VLMR" not in wl_syms

    sig = evaluate_intraday_scalp(
        "IRON",
        "EGS3D0C1C018",
        _strong_quote(),
        order_book=_strong_book(),
        tape=_strong_tape(),
        market_activity={"adv_ratio": 0.55},
    )
    assert sig.status == "BLOCKED"
    assert "USER_EXCLUDED" in sig.block_reasons

    ok, errs = validate_ticket(_valid_ticket(symbol="IRON"))
    assert ok is False
    assert any("USER_EXCLUDED" in e for e in errs)


