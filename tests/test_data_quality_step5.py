"""Focused unit tests for Phase 6 Step 5: closures, corporate actions, currency & consensus."""
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sqlite3
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

from praecursor.analysis.corporate_actions import (
    DEFAULT_MANIFEST,
    audit_corporate_actions,
    corporate_action_counts,
    ensure_corporate_actions_schema,
    extract_action_from_disclosure,
    sync_corporate_actions,
    upsert_corporate_action,
    validate_action_record,
)
from praecursor.analysis.data_quality import SCHEMA as QUALITY_SCHEMA, audit_data, currency_evidence, refresh_quote_currencies
from praecursor.analysis.verified_history import resolve_history
from praecursor.collectors.egx_disclosures import SCHEMA as DISCLOSURE_SCHEMA
from praecursor.collectors.yahoo_finance_source import extract_yahoo_quote_currency
from praecursor.consensus.price_consensus import PriceConsensusEngine, SourcePrice
from praecursor.core import sessions
from praecursor.data.canonical import diagnose_candle_rows, select_candle
from praecursor.data.symbol_mapper import SymbolMapper
from praecursor.storage.schema import SCHEMA as STORAGE_SCHEMA
from tools import manage_corporate_actions, run_autonomous_pipeline


def test_configured_market_closures_and_holiday_skipping():
    closures = sessions.load_market_closures()
    meta = sessions.load_market_closure_metadata()
    assert len(closures) == 37
    assert meta["verified_through"] == "2026-12-04"

    # Verified 2025 & 2026 holidays plus July 8, 2025 Ramses Central suspension
    for closed_day in (
        date(2025, 1, 1),
        date(2025, 7, 8),
        date(2025, 10, 9),
        date(2026, 1, 1),
        date(2026, 3, 22),
        date(2026, 5, 27),
        date(2026, 8, 27),
        date(2026, 10, 8),
    ):
        assert not sessions.is_session(closed_day)

    # Regular Sun-Thu trading days remain open
    assert sessions.is_session(date(2026, 12, 3))
    assert sessions.next_session(date(2026, 10, 7)) == date(2026, 10, 11)
    assert sessions.completed_session(datetime(2026, 10, 8, 18, tzinfo=sessions.CAIRO)) == date(2026, 10, 7)

    # Evening scan before a holiday skips cleanly, while evening before open Sunday runs
    assert not run_autonomous_pipeline.is_egx_scan_day(date(2026, 10, 7))
    assert not run_autonomous_pipeline.is_egx_scan_day(date(2025, 7, 7))
    assert run_autonomous_pipeline.is_egx_scan_day(date(2026, 10, 10))


def test_market_closures_legacy_list_and_invalid_entry_rejection(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "__file__", str(tmp_path / "src/praecursor/core/sessions.py"))
    (tmp_path / "config").mkdir()
    manifest = tmp_path / "config/market_closures.json"
    manifest.write_text(json.dumps(["2026-12-06"]), encoding="utf-8")
    assert not sessions.is_session(date(2026, 12, 6))
    assert sessions.is_session(date(2026, 12, 7))

    manifest.write_text(json.dumps(["not-a-date"]), encoding="utf-8")
    with pytest.raises(ValueError):
        sessions.load_market_closures(manifest)


def test_corporate_actions_manifest_migration_disclosures_and_conflicts(tmp_path):
    with sqlite3.connect(":memory:") as conn:
        conn.row_factory = sqlite3.Row
        # Simulate legacy 5-column corporate_actions table + disclosures + prices
        conn.executescript(
            """
            CREATE TABLE corporate_actions (
                symbol TEXT NOT NULL, effective_session TEXT NOT NULL, price_factor REAL NOT NULL,
                source_url TEXT NOT NULL, verified INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(symbol, effective_session)
            );
            CREATE TABLE source_prices (
                ticker TEXT, trade_date TEXT, open REAL, high REAL, low REAL,
                close REAL, volume REAL, source TEXT
            );
            """ + DISCLOSURE_SCHEMA
        )
        ensure_corporate_actions_schema(conn)
        now = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)

        # Insert real-world disclosure samples: BONY capital increase, MPRC attachment-only, UEFM cash div, bond ignored
        conn.executemany(
            "INSERT INTO disclosure_events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    "listingNews:299010", "h1", "BONY", "EGS656M1C010",
                    "2026-12-02T17:27:31+00:00", now.isoformat(), now.isoformat(),
                    "capital_action", "Bonyan (BONY.CA) - Capital Increase", "",
                    "List cash capital increase for ESOP", "",
                    "https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=299010&openNewsDetails=1",
                    "{}", "{}",
                ),
                (
                    "disclosureNews:298424", "h2", "MPRC", "EGS78021C010",
                    "2026-11-23T10:00:00+00:00", now.isoformat(), now.isoformat(),
                    "dividend", "MPRC Stock Dividends", "",
                    "Release from company regarding stock dividends.", "",
                    "https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=298424&openNewsDetails=1",
                    "{}", "{}",
                ),
                (
                    "disclosureNews:299075", "h3", "UEFM", "EGS30451C016",
                    "2026-12-03T12:44:27+00:00", now.isoformat(), now.isoformat(),
                    "dividend", "Upper Egypt Flour Mills (UEFM.CA) Declares Cash Dividends", "",
                    "Type of Dividend : Cash Dividend per Share : EGP 18.000 Dividend Date : 16/12/2026", "",
                    "https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=299075&openNewsDetails=1",
                    "{}", "{}",
                ),
                (
                    "disclosureNews:299078", "h4", None, "EGB69611S0E9",
                    "2026-12-03T14:18:05+00:00", now.isoformat(), now.isoformat(),
                    "dividend", "Securitization Bond Coupon", "",
                    "Coupon Amount : EGP 1.49", "",
                    "https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=299078&openNewsDetails=1",
                    "{}", "{}",
                ),
            ],
        )

        summary = sync_corporate_actions(conn, manifest_path=DEFAULT_MANIFEST, now=now)
        assert summary["verified"] >= 1
        assert summary["unresolved"] == 3

        counts = corporate_action_counts(conn)
        assert counts == {"total": 4, "verified": 1, "unresolved": 3, "conflicting": 0}

        easb = conn.execute("SELECT * FROM corporate_actions WHERE symbol='EASB'").fetchone()
        assert easb["effective_session"] == "2026-12-17"
        assert easb["price_factor"] == pytest.approx(0.8)
        assert easb["verified"] == 1

        # Conflicting verified factor downgrades record to verified=0, status='conflicting'
        status = upsert_corporate_action(
            conn,
            {
                "symbol": "EASB",
                "effective_session": "2026-12-17",
                "action_type": "stock_dividend",
                "price_factor": 0.5,
                "source_url": "https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=299999&openNewsDetails=1",
                "verified": True,
                "status": "verified",
            },
            now=now,
        )
        assert status == "conflicting"
        downgraded = conn.execute("SELECT verified, price_factor, status FROM corporate_actions WHERE symbol='EASB'").fetchone()
        assert (downgraded["verified"], downgraded["price_factor"], downgraded["status"]) == (0, 0.0, "conflicting")

        # Conflicting ratios inside a single disclosure stay conflicting & unverified
        conflict_notice = extract_action_from_disclosure({
            "symbol": "TEST",
            "isin": "EGS12345C010",
            "event_type": "dividend",
            "title": "Test Declares Stock Dividends",
            "body": "Dividend: 1 Share for each 4 Underlying Shares and 1 Share for each 2 Underlying Shares Ex-Dividend Date: 20/12/2026",
            "source_url": "https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=1",
            "published_at": "2026-12-01T10:00:00+00:00",
        })
        assert conflict_notice is not None and conflict_notice["verified"] == 0 and conflict_notice["status"] == "conflicting"

        with pytest.raises(ValueError):
            validate_action_record({
                "symbol": "COMI",
                "effective_session": "2026-12-10",
                "action_type": "cash_dividend",
                "price_factor": 0.9,
                "source_url": "https://beta.egx.com.eg/en",
                "verified": True,
                "status": "verified",
            })

    # Verify CLI --sync, --add, and read-only --audit on a temp file DB
    db_file = tmp_path / "actions.db"
    assert manage_corporate_actions.main(["--db", str(db_file), "--sync", "--no-disclosures"]) == 0
    assert manage_corporate_actions.main([
        "--db", str(db_file), "--add",
        "--symbol", "COMI", "--effective-session", "2026-12-20",
        "--action-type", "stock_split", "--price-factor", "0.5",
        "--source-url", "https://beta.egx.com.eg/en/test", "--verified",
    ]) == 0
    assert manage_corporate_actions.main(["--db", str(db_file), "--audit"]) == 0


def test_verified_history_uses_verified_corporate_action_factor_and_ignores_unresolved(monkeypatch):
    from praecursor.analysis import verified_history

    monkeypatch.setattr(verified_history, "completed_session", lambda: date(2026, 11, 10))
    with sqlite3.connect(":memory:") as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript(
            STORAGE_SCHEMA
            + """
            CREATE TABLE scanner_signals (
                run_id INTEGER, symbol TEXT, generated_at TEXT, feature_session TEXT,
                latest_close REAL, next_day_target REAL, next_day_stop_loss REAL,
                next_day_label TEXT, swing_label TEXT, swing_target REAL, swing_stop_loss REAL
            );
            INSERT INTO scanner_signals VALUES
              (1, 'EASB', '2026-11-08T18:00:00Z', '2026-11-08', 100.0, 105.0, 95.0, 'cand', 'swing', 120.0, 90.0),
              (1, 'BONY', '2026-11-08T18:00:00Z', '2026-11-08', 100.0, 105.0, 95.0, 'cand', 'swing', 120.0, 90.0);
            INSERT INTO source_prices (ticker, trade_date, source, open, high, low, close, volume, confidence, collected_at) VALUES
              ('EASB', '2026-11-09', 'tradingview', 80.0, 84.8, 79.2, 83.2, 10000, 0.85, '2026-11-09T18:00:00Z'),
              ('BONY', '2026-11-09', 'tradingview', 80.0, 84.8, 79.2, 83.2, 10000, 0.85, '2026-11-09T18:00:00Z');
            """
        )
        # EASB verified 0.8 split adjusts 80/84.8/79.2/83.2 back to 100/106/99/104 (target 105 hit!)
        upsert_corporate_action(
            conn,
            {
                "symbol": "EASB",
                "effective_session": "2026-11-09",
                "action_type": "stock_dividend",
                "price_factor": 0.8,
                "source_url": "https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=299009",
                "verified": True,
                "status": "verified",
            },
        )
        # BONY unresolved record must NOT adjust prices (stays below 105 target)
        upsert_corporate_action(
            conn,
            {
                "symbol": "BONY",
                "effective_session": "2026-11-09",
                "action_type": "capital_increase",
                "price_factor": 0.0,
                "source_url": "https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=299010",
                "verified": False,
                "status": "unresolved",
            },
        )
        resolve_history(conn, "2026-11-09")
        easb = conn.execute("SELECT next_day_hit, next_day_status FROM verified_outcomes WHERE symbol='EASB'").fetchone()
        bony = conn.execute("SELECT next_day_hit, next_day_status FROM verified_outcomes WHERE symbol='BONY'").fetchone()
        assert (easb["next_day_hit"], easb["next_day_status"]) == (1, "target")
        assert bony["next_day_status"] == "unfilled" and bony["next_day_hit"] == 0

        # Audit confirms EASB jump (if >35%) is explained when verified, while unexplained jump is flagged
        conn.execute(
            "INSERT INTO source_prices (ticker, trade_date, source, open, high, low, close, volume, confidence, collected_at) VALUES "
            "('JUMP', '2026-11-08', 'tradingview', 100, 101, 99, 100, 1000, 0.85, '2026-11-08T18:00:00Z'),"
            "('JUMP', '2026-11-09', 'tradingview', 50, 51, 49, 50, 2000, 0.85, '2026-11-09T18:00:00Z')"
        )
        audit = audit_corporate_actions(conn)
        assert any(j["symbol"] == "JUMP" and j["effective_session"] == "2026-11-09" for j in audit["unexplained_discontinuities"])


def test_quote_currency_yahoo_fallback_and_aih_mapping():
    mapper = SymbolMapper.from_csv()
    assert mapper.get_stockanalysis_symbol("AIH") == "AIHC"

    assert extract_yahoo_quote_currency(
        {"chart": {"result": [{"meta": {"symbol": "AIFI.CA", "exchangeName": "CAI", "currency": "EGP"}}]}},
        "AIFI.CA",
    ) == "EGP"
    assert extract_yahoo_quote_currency(
        {"chart": {"result": [{"meta": {"symbol": "EGBE.CA", "exchangeName": "CAI", "currency": "USD"}}]}},
        "EGBE.CA",
    ) == "USD"
    # Wrong symbol or wrong exchange is rejected
    assert extract_yahoo_quote_currency(
        {"chart": {"result": [{"meta": {"symbol": "OTHER.CA", "exchangeName": "CAI", "currency": "EGP"}}]}},
        "AIFI.CA",
    ) is None
    assert extract_yahoo_quote_currency(
        {"chart": {"result": [{"meta": {"symbol": "AIFI.CA", "exchangeName": "NMS", "currency": "USD"}}]}},
        "AIFI.CA",
    ) is None

    now = datetime(2026, 12, 4, 18, tzinfo=timezone.utc)
    with sqlite3.connect(":memory:") as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript(QUALITY_SCHEMA + STORAGE_SCHEMA)

        def sa_fetch(url):
            if "/AIHC/" in url:
                return "<title>Arabia Investments Holding (EGX:AIHC)</title><p>Currency is EGP</p>"
            raise HTTPError(url, 404, "Not Found", {}, None)

        def yahoo_fetch(url):
            if "AIFI.CA" in url:
                return {"chart": {"result": [{"meta": {"symbol": "AIFI.CA", "exchangeName": "CAI", "currency": "EGP"}}]}}
            if "EGBE.CA" in url:
                return {"chart": {"result": [{"meta": {"symbol": "EGBE.CA", "exchangeName": "CAI", "currency": "USD"}}]}}
            raise HTTPError(url, 404, "Not Found", {}, None)

        statuses = refresh_quote_currencies(
            conn,
            ["AIH", "AIFI", "EGBE", "VERT"],
            now=now,
            download=sa_fetch,
            symbol_mapper=mapper,
            yahoo_download=yahoo_fetch,
        )
        assert statuses == {
            "AIH": "observed",
            "AIFI": "observed_yahoo",
            "EGBE": "observed_yahoo",
            "VERT": "http_404",
        }
        assert currency_evidence(conn, "AIH", now) == "EGP"
        assert currency_evidence(conn, "AIFI", now) == "EGP"
        assert currency_evidence(conn, "EGBE", now) == "USD"
        assert currency_evidence(conn, "VERT", now) is None

        # Conflicting StockAnalysis vs Yahoo observation stays explicitly "conflicting"
        conn.execute(
            "INSERT INTO instrument_observations VALUES ('EGBE', 'stockanalysis', ?, 'EGP', 'https://stockanalysis.com/quote/egx/EGBE/')",
            (now.isoformat(),),
        )
        assert currency_evidence(conn, "EGBE", now) == "conflicting"

        report = audit_data(conn, now, ["AIH", "AIFI", "EGBE", "VERT"])
        assert report["unknown_or_conflicting_currency"] == ["EGBE", "VERT"]
        assert report["unknown_or_conflicting_currency_enabled"] == ["EGBE", "VERT"]
        assert "37 verified dates" in report["calendar_status"]


def test_consensus_and_canonical_conflict_diagnostics():
    day = date(2026, 12, 2)
    engine = PriceConsensusEngine(tolerance_percent=0.5, minimum_agreeing_sources=2, target_source_count=5)

    # Non-finite values are rejected cleanly
    with pytest.raises(ValueError):
        engine.calculate("COMI", day, [SourcePrice("tradingview", "COMI", day, close=float("nan"), high=100.0)])

    # Currency mismatch prevents acceptance even if numeric prices match
    mismatch = engine.calculate(
        "EGBE",
        day,
        [
            SourcePrice("tradingview", "EGBE", day, close=0.50, high=0.51, volume=1000, currency="USD"),
            SourcePrice("stockanalysis", "EGBE", day, close=0.50, high=0.51, volume=1000, currency="EGP"),
        ],
    )
    assert not mismatch.accepted
    assert mismatch.conflict_reason == "currency_mismatch"

    # 2-decimal display rounding conflict classification
    rounding = engine.calculate(
        "ARAB",
        day,
        [
            SourcePrice("tradingview", "ARAB", day, close=0.275, high=0.282, volume=486111070),
            SourcePrice("stockanalysis", "ARAB", day, close=0.28, high=0.28, volume=486111070),
        ],
    )
    assert not rounding.accepted
    assert rounding.conflict_reason == "display_rounding_conflict"

    # Close-only divergence (EGX VWAP close vs last-trade close) when high & volume match
    vwap_div = engine.calculate(
        "GMCI",
        day,
        [
            SourcePrice("tradingview", "GMCI", day, close=1.55, high=1.61, volume=60733),
            SourcePrice("stockanalysis", "GMCI", day, close=1.58, high=1.61, volume=60733),
        ],
    )
    assert not vwap_div.accepted
    assert vwap_div.conflict_reason == "close_only_divergence"

    # Canonical diagnostics preserve strict select_candle rejection while classifying close_only_conflict
    rows_close_only = [
        {"trade_date": "2026-12-02", "source": "tradingview", "open": 1.58, "high": 1.61, "low": 1.53, "close": 1.55, "volume": 60733},
        {"trade_date": "2026-12-02", "source": "stockanalysis", "open": 1.58, "high": 1.61, "low": 1.53, "close": 1.58, "volume": 60733},
    ]
    assert select_candle(rows_close_only) is None
    diag = diagnose_candle_rows(rows_close_only)
    assert diag["evidence"] == "close_only_conflict"
    assert diag["candle"] is None
    assert diag["close_diff_pct"] > 1.0

    rows_zero_vol = [
        {"trade_date": "2026-12-03", "source": "tradingview", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "volume": 0}
    ]
    assert diagnose_candle_rows(rows_zero_vol)["evidence"] == "invalid_or_no_trades"
    assert diagnose_candle_rows([])["evidence"] == "no_current_observation"
