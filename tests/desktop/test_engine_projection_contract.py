"""End-to-end contract tests from real engine SQLite projection through PySide6 widgets."""

from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt

from praecursor.analysis.outcomes import LABEL_VERSION
from praecursor.desktop.app import main as desktop_main
from praecursor.desktop.controllers.workspace import WorkspaceController
from praecursor.desktop.main_window import MainWindow
from praecursor.desktop.models.history import HistoryTableModel
from praecursor.desktop.services.news import NewsDataService, classify_summary_origin
from praecursor.desktop.services.operations import (
    WORKFLOW_CATALOG,
    OperationsService,
    format_cairo_schedule_window,
    next_cairo_occurrence,
)
from praecursor.desktop.services.settings import load_settings
from praecursor.desktop.services.workspace import WorkspaceDataService
from praecursor.desktop.widgets.access_dialog import (
    AccessGateDialog,
    check_desktop_access,
    migrate_validated_legacy_license,
)
from praecursor.reporting.news import NewsFeed
from praecursor.reporting.workspace_snapshot import (
    decode as decode_snapshot,
    projection as engine_projection,
    validate as validate_snapshot,
)
from praecursor.security import access_gate


def _build_engine_db(db_path: Path, val_dir: Path) -> None:
    """Create a realistic minimal engine SQLite DB matching production schema."""
    val_dir.mkdir(parents=True, exist_ok=True)
    (val_dir / "next_day_validation.json").write_text(
        json.dumps(
            {
                "horizon": "next_day",
                "status": "insufficient_history",
                "promoted": False,
                "reason": "Only 15 labelled sessions; need 40",
                "metrics": {
                    "precision_at_5": 0.4,
                    "sessions": 15,
                    "selected": 75,
                    "resolved_selected": 70,
                    "session_coverage": 1.0,
                    "execution_coverage": 0.9333,
                    "unresolved_selected": 5,
                    "net_expectancy_pct": 0.0,
                },
            }
        ),
        encoding="utf-8",
    )

    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE source_prices (
            ticker TEXT, trade_date TEXT, source TEXT,
            open REAL, high REAL, low REAL, close REAL, volume REAL,
            confidence REAL, collected_at TEXT
        );
        CREATE TABLE scanner_runs (
            id INTEGER PRIMARY KEY, generated_at TEXT, source_name TEXT,
            symbols TEXT, success_count INTEGER, error_count INTEGER,
            report_path TEXT, markdown_report_path TEXT,
            archive_report_path TEXT, archive_markdown_report_path TEXT
        );
        CREATE TABLE scanner_signals (
            id INTEGER PRIMARY KEY, run_id INTEGER, generated_at TEXT, rank INTEGER,
            symbol TEXT, company TEXT, opportunity_score REAL, final_predictor_score REAL,
            predictor_label TEXT, latest_close REAL, consensus_confidence REAL,
            data_quality_score REAL, previous_rank INTEGER, rank_change INTEGER,
            score_components TEXT, next_day_score REAL, next_day_label TEXT,
            next_day_target REAL, swing_score REAL, swing_label TEXT,
            swing_stop_loss REAL, indicator_values_json TEXT, next_day_stop_loss REAL,
            next_day_reasons TEXT, feature_version TEXT, feature_session TEXT,
            model_version TEXT, next_day_probability REAL, swing_target REAL,
            swing_probability REAL, swing_model_version TEXT, candidate_rank INTEGER,
            selection_reasons TEXT, source_status TEXT, shortlist_json TEXT, plans_json TEXT
        );
        CREATE TABLE verified_outcomes (
            run_id INTEGER, symbol TEXT, signal_date TEXT, resolved_session TEXT,
            label_version TEXT, next_day_hit INTEGER, next_day_trade_hit INTEGER,
            next_day_return REAL, next_day_max_return REAL, next_day_net_return REAL,
            next_day_status TEXT, swing_resolved_session TEXT, swing_hit INTEGER,
            swing_net_return REAL, swing_status TEXT
        );
        CREATE TABLE research_snapshots (id INTEGER PRIMARY KEY, payload TEXT);
        CREATE TABLE disclosure_study_sessions (session TEXT PRIMARY KEY, run_id INTEGER, snapshot TEXT);
        CREATE TABLE adaptive_level_trials (
            session TEXT, symbol TEXT, horizon INTEGER, run_id INTEGER, plan TEXT, result TEXT,
            PRIMARY KEY(session, symbol, horizon)
        );
        """
    )

    # Price bars spanning 2026-11-23 .. 2026-11-26 so 2026-11-24, 2026-11-25, 2026-11-26 are distinct
    for sym in ("COMI", "USDX"):
        for d, px in (
            ("2026-11-23", 99.0),
            ("2026-11-24", 100.0),
            ("2026-11-25", 101.0),
            ("2026-11-26", 104.0),
        ):
            for src in ("tradingview", "stockanalysis"):
                conn.execute(
                    "INSERT INTO source_prices VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (sym, d, src, px, px + 2.0, px - 1.0, px, 150000.0, 1.0, f"{d}T15:00:00+00:00"),
                )

    conn.execute(
        "INSERT INTO scanner_runs VALUES (1,'2026-11-24T18:30:00+00:00','tradingview','[\"COMI\"]',1,0,'','','','')",
    )
    conn.execute(
        "INSERT INTO scanner_runs VALUES (2,'2026-11-25T18:30:00+00:00','tradingview','[\"COMI\",\"USDX\"]',2,0,'','','','')",
    )

    # Run 1 (feature=2026-11-24 -> target=2026-11-25): COMI with exact 0.0% return & unfilled/flat edge
    conn.execute(
        """INSERT INTO scanner_signals VALUES (
            1,1,'2026-11-24T18:30:00+00:00',1,'COMI','Commercial International Bank',
            70.0,70.0,'High',100.0,1.0,95.0,1,0,'{}',70.0,'High',105.0,65.0,'Constructive',92.0,
            '{}',97.5,'["Momentum"]','3','2026-11-24',NULL,NULL,112.0,NULL,NULL,1,
            '["Zero return test"]','Corroborated by 2 sources',
            '{"policy":"verified-egp-v1","as_of":"2026-11-24T18:30:00+00:00","status":"selected","currency":"EGP","exclusion":null}',
            '{"next_day":{"policy":"structure-atr-v2","horizon_sessions":1,"status":"active","atr14":2.1,"gross_reward_risk":2.0,"net_reward_risk":1.8,"scenario_cost_bps":25,"target_reason":"ATR","stop_reason":"Support"}}'
        )"""
    )
    conn.execute(
        "INSERT INTO verified_outcomes VALUES (1,'COMI','2026-11-24','2026-11-25',?,0,0,0.0,2.0,0.0,'horizon_exit',NULL,NULL,NULL,'pending')",
        (LABEL_VERSION,),
    )

    # Run 2 (feature=2026-11-25 -> target=2026-11-26): COMI again (pending) + USDX in USD with missing target/stop
    conn.execute(
        """INSERT INTO scanner_signals VALUES (
            2,2,'2026-11-25T18:30:00+00:00',1,'COMI','Commercial International Bank',
            75.0,75.0,'High',101.0,1.0,96.0,1,0,'{}',75.0,'High',106.0,68.0,'Constructive',93.0,
            '{}',98.0,'["Breakout"]','3','2026-11-25',NULL,NULL,115.0,NULL,NULL,1,
            '["Latest session"]','Corroborated by 2 sources',
            '{"policy":"verified-egp-v1","as_of":"2026-11-25T18:30:00+00:00","status":"selected","currency":"EGP","exclusion":null}',
            '{"next_day":{"policy":"structure-atr-v2","horizon_sessions":1,"status":"active","atr14":2.2,"gross_reward_risk":1.67,"net_reward_risk":1.48,"scenario_cost_bps":25},"swing":{"policy":"swing-atr-v2","horizon_sessions":20,"status":"active","atr14":2.2,"gross_reward_risk":1.75,"net_reward_risk":1.60,"scenario_cost_bps":25}}'
        )"""
    )
    conn.execute(
        """INSERT INTO scanner_signals VALUES (
            3,2,'2026-11-25T18:30:00+00:00',2,'USDX','USD Settled Issuer',
            62.0,62.0,'Neutral',101.0,0.5,88.0,2,0,'{}',62.0,'Neutral',NULL,50.0,'Neutral',NULL,
            '{}',NULL,'["Foreign currency"]','3','2026-11-25',NULL,NULL,NULL,NULL,NULL,NULL,
            '["Excluded USD currency"]','Single source',
            '{"policy":"verified-egp-v1","as_of":"2026-11-25T18:30:00+00:00","status":"excluded","currency":"USD","exclusion":"Foreign quote currency"}',
            '{}'
        )"""
    )
    conn.execute(
        "INSERT INTO verified_outcomes VALUES (2,'COMI','2026-11-25','2026-11-26',?,NULL,NULL,NULL,NULL,NULL,'unfilled',NULL,NULL,NULL,'pending')",
        (LABEL_VERSION,),
    )

    research_payload = {
        "updated_at": "2026-11-26T16:35:00+00:00",
        "performance": {
            "status": "Evidence accumulating",
            "sessions": 2,
            "selections": 10,
            "mean_net_return_pct": 0.0,
            "universe_mean_net_return_pct": -0.5,
            "stressed_net_return_pct": -0.25,
            "excess_95pct_interval": None,
            "selection_policy": "verified-egp-v1",
            "by_selection_policy": {
                "verified-egp-v1": {
                    "sessions": 2,
                    "selections": 10,
                    "mean_net_return_pct": 0.0,
                    "universe_mean_net_return_pct": -0.5,
                    "stressed_net_return_pct": -0.25,
                    "excess_95pct_interval": None,
                }
            },
            "basis": "Frozen shortlist vs equal-weight eligible universe",
            "cost_scenario": "25 bps",
            "limitations": "Small sample",
        },
        "disclosure_study": {
            "version": "consolidated-results-1",
            "sessions": 5,
            "pairs": 2,
            "resolved": 1,
            "unresolved": 1,
            "coverage": {"paired": 2},
            "eligible_symbol_sessions": 100,
            "observed_issuer_sessions": 3,
            "mean_excess_pct": 0.0,
            "stressed_excess_pct": -0.1,
            "interval_95": None,
            "minimum_pairs": 60,
            "interpretation": "Insufficient pairs",
        },
        "event_cohorts": [
            {"event_type": "financial_results", "selections": 3, "sessions": 2, "mean_net_return_pct": 0.0, "status": "Exploratory"}
        ],
        "indicator_study": {
            "version": "indicator-study-v1",
            "active_policy": "actual-active-shortlist",
            "active_selection_policy": "verified-egp-v1",
            "adopted_change": False,
            "status": "insufficient_history",
            "eligible_sessions": 2,
            "mature_sessions": 1,
            "minimum_mature_sessions": 40,
            "reason": "Need 40 mature sessions",
            "basis": "25 bps next-open",
            "by_selection_policy": {
                "verified-egp-v1": {
                    "eligible_sessions": 2,
                    "mature_sessions": 1,
                    "minimum_mature_sessions": 40,
                    "policies": {
                        "actual-active-shortlist": {
                            "provenance": "published_prediction",
                            "sessions": 2,
                            "complete_sessions": 1,
                            "precision_at_5": 0.0,
                            "mean_net_return_pct": 0.0,
                            "excess_vs_universe_pct": 0.5,
                            "excess_95pct_interval": None,
                            "adopted": False,
                        }
                    },
                }
            },
        },
    }
    conn.execute("INSERT INTO research_snapshots VALUES (1,?)", (json.dumps(research_payload),))
    conn.commit()
    conn.close()


def test_real_engine_projection_through_desktop_pages(qt_app, authorized_env, tmp_path):
    db_path = tmp_path / "engine.sqlite"
    val_dir = tmp_path / "validation"
    _build_engine_db(db_path, val_dir)

    as_of = datetime(2026, 11, 26, 17, 0, tzinfo=timezone.utc)
    projected = engine_projection(db_path, val_dir, as_of, "db:1:2026-11-26T17:00:00+00:00|models:unavailable")
    validated = validate_snapshot(projected, as_of)

    cache_file = authorized_env / "cache" / "workspace_snapshot.json"
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(validated), encoding="utf-8")

    svc = WorkspaceDataService(cache_path=cache_file, local_db=None)
    # Test bounded startup cache read against the real projection
    loaded = svc.read_cached_only()
    assert loaded is not None
    assert loaded["run_id"] == 2
    assert loaded["feature_session"] == "2026-11-25"
    assert loaded["target_session"] == "2026-11-26"

    settings, _ = load_settings()
    ctrl = WorkspaceController(workspace_service=svc)
    win = MainWindow(settings, ctrl)
    ctrl.workspaceLoaded.emit(loaded)
    qt_app.processEvents()

    # 1. Overview FUI HUD (001_MARKET_REGIME, A1-A5 shortlist cards, Launch Bay, click-to-candidates)
    overview = win._pages["overview"]
    assert overview._kpi_universe.value_lbl.text() == "2"
    assert overview.coverage_gauge.value() > 0.0
    assert len(overview._shortlist_cards) == 1
    overview._shortlist_cards[0].clicked.emit("COMI")
    qt_app.processEvents()
    assert win.stack.currentWidget() is win._pages["candidates"]
    assert win._pages["candidates"]._selected_symbol == "COMI"
    overview.launch_bay_btn.click()
    qt_app.processEvents()
    assert win.stack.currentWidget() is win._pages["operations"]

    # 2. Candidates & Currency & Missing Levels & Chart Source Agreement & HUD Inspector
    cand = win._pages["candidates"]
    cand._set_bucket("all")
    qt_app.processEvents()
    cand.select_symbol("USDX")
    qt_app.processEvents()
    assert "USD" in cand.detail._key_labels["close"].text()
    assert "EGP" not in cand.detail._key_labels["close"].text()
    assert cand.detail._kv["target"].text() == "—"  # Missing target must NOT become 0.00
    assert cand.detail._kv["stop"].text() == "—"
    assert "2 agreeing sources" in cand.chart.readout_label.text()

    # Switch to COMI and test horizon toggle (Next session -> 20 sessions Swing)
    cand.select_symbol("COMI")
    qt_app.processEvents()
    assert "106.00 EGP" in cand.detail._kv["target"].text()
    assert cand.detail.score_gauge.value() > 0.0
    assert len(cand.detail.terrain_mesh.terrain_profile()) > 0
    cand._set_horizon("swing")
    qt_app.processEvents()
    assert "115.00 EGP" in cand.detail._kv["target"].text()
    assert "93.00 EGP" in cand.detail._kv["stop"].text()

    # Live chart theme propagation across Candidates and History
    settings.chart_theme = "paper_light"
    win._apply_live_settings(settings)
    assert cand.chart.chart_theme() == "paper_light"
    assert win._pages["history"].chart.chart_theme() == "paper_light"
    settings.chart_theme = "tactical_dark"
    win._apply_live_settings(settings)
    assert cand.chart.chart_theme() == "tactical_dark"
    assert win._pages["history"].chart.chart_theme() == "tactical_dark"

    # 2. History: same symbol COMI across two sessions, numeric 0.0 preserved, decision-time cutoff enforced
    hist = win._pages["history"]
    model: HistoryTableModel = hist._model
    assert model.rowCount() == 2  # Run 2 (2026-11-26 target) and Run 1 (2026-11-25 target)

    # Locate Run 1 COMI (0.0% return, decision=2026-11-24, target=2026-11-25)
    run1_proxy = None
    run2_proxy = None
    for r in range(hist._proxy.rowCount()):
        idx = hist._proxy.index(r, 0)
        row_obj = model.row_at(hist._proxy.mapToSource(idx).row())
        if row_obj["run_id"] == 1:
            run1_proxy = idx
        elif row_obj["run_id"] == 2:
            run2_proxy = idx
    assert run1_proxy is not None and run2_proxy is not None

    hist.table.setCurrentIndex(run1_proxy)
    qt_app.processEvents()
    # Decision-time mode is default: later_bars_toggle is OFF, target session 2026-11-25 and 2026-11-26 hidden!
    assert hist.chart.later_bars_toggle.isChecked() is False
    vis_dates = [b[0] for b in hist.chart.canvas.visible_bars()]
    assert vis_dates == ["2026-11-23", "2026-11-24"]
    assert "2026-11-25" not in vis_dates

    # Numeric zero must render as +0.00% / 0.00%, NEVER "—"
    src_r1 = hist._proxy.mapToSource(run1_proxy).row()
    assert model.index(src_r1, 10).data() == "+0.00%"
    assert model.index(src_r1, 11).data() == "+0.00%"
    assert model.index(src_r1, 12).data() == "Target not touched"
    assert model.index(src_r1, 13).data() == "Breakeven"

    # Enable Outcome review -> reveals 2026-11-25 and 2026-11-26 bars
    hist.chart.later_bars_toggle.setChecked(True)
    qt_app.processEvents()
    assert "2026-11-25" in [b[0] for b in hist.chart.canvas.visible_bars()]

    # Switching to Run 2 COMI preserves distinct cutoff 2026-11-25 and unfilled outcome
    hist.chart.later_bars_toggle.setChecked(False)
    hist.table.setCurrentIndex(run2_proxy)
    qt_app.processEvents()
    assert [b[0] for b in hist.chart.canvas.visible_bars()] == ["2026-11-23", "2026-11-24", "2026-11-25"]
    src_r2 = hist._proxy.mapToSource(run2_proxy).row()
    assert model.index(src_r2, 12).data() == "Unresolved evidence"
    assert model.index(src_r2, 13).data() == "Unfilled"

    # Missing decision-time cutoff (feature_session=None) must hide bars until Outcome review is opted into
    no_cutoff_snap = dict(
        loaded,
        history=[
            {
                **loaded["history"][0],
                "run_id": 99,
                "feature_session": None,
                "session": "2026-11-26",
            }
        ],
    )
    hist.update_snapshot(no_cutoff_snap)
    qt_app.processEvents()
    assert hist.chart.later_bars_toggle.isChecked() is False
    assert hist.chart.canvas.visible_bars() == []
    assert "decision-time cutoff unavailable" in hist.chart.readout_label.text().lower()
    hist.chart.later_bars_toggle.setChecked(True)
    qt_app.processEvents()
    assert len(hist.chart.canvas.visible_bars()) > 0
    hist.chart.later_bars_toggle.setChecked(False)
    hist.update_snapshot(loaded)
    qt_app.processEvents()
    # Reselect Run 2 COMI before identity filter test
    for r in range(hist._proxy.rowCount()):
        idx = hist._proxy.index(r, 0)
        if model.row_at(hist._proxy.mapToSource(idx).row())["run_id"] == 2:
            hist.table.setCurrentIndex(idx)
            break
    qt_app.processEvents()

    # Refreshing snapshot preserves selected identity (Run 2 COMI); filtering it out shows missing notice instead of silent swap
    hist.update_snapshot(loaded)
    assert hist._selected_identity == (2, "2026-11-26", "COMI", "next_day")
    hist.filter_symbol("NONEXISTENT_XYZ")
    qt_app.processEvents()
    assert "No historical predictions match" in hist.detail_label.text()
    hist.filter_symbol("")
    qt_app.processEvents()

    # Export CSV with real engine keys
    csv_out = tmp_path / "export_real.csv"
    from praecursor.desktop.models.history import export_history_csv

    export_history_csv(loaded["history"], csv_out)
    with csv_out.open("r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 2
    assert rows[0]["feature_session"] == "2026-11-25"
    assert rows[0]["target_session"] == "2026-11-26"
    assert rows[1]["net_return_pct"] == "0.0"

    # 3. Research page renders real PERFORMANCE_FIELDS / DISCLOSURE_STUDY_FIELDS / validation / indicator_study
    res_page = win._pages["research"]
    assert res_page._perf_total.text() == "2"
    assert "+0.50%" in res_page._perf_ret.text()
    assert "+0.00%" in res_page._perf_disc.text()
    assert "Pairs 2/60" in res_page._perf_disc_sub.text()
    # Models tab: no fabricated "isotonic" string
    assert res_page._models_table.rowCount() == 1
    assert res_page._models_table.item(0, 1).text() == "insufficient_history"
    assert res_page._models_table.item(0, 2).text() == "No"
    assert "40.0%" in res_page._models_table.item(0, 3).text()
    # Experiments tab: cohort + policy rows from by_selection_policy
    assert res_page._indicator_table.rowCount() == 1
    assert "verified-egp-v1" in res_page._indicator_table.item(0, 0).text()
    assert "published_prediction" in res_page._indicator_table.item(0, 1).text()

    # Maturity Gate Progress card/table on Performance tab + terrain mesh + shadow hazard
    mg = loaded["research"]["maturity_gates"]
    assert len(mg["gates"]) == 5
    assert len(res_page.terrain_mesh.terrain_profile()) > 0
    assert len(res_page._gate_gauges) == 3
    assert len(res_page._gate_bars) == 3
    assert "SHADOW ZONE" in res_page.shadow_hazard_badge.text()
    assert res_page._maturity_table.accessibleName() == "Maturity gate progress table"
    assert res_page._maturity_table.rowCount() == 5
    assert "1/40" in res_page._maturity_table.item(0, 1).text()
    assert res_page._maturity_table.item(1, 2).text() == "Unresolved"
    assert "0/60" in res_page._maturity_table.item(2, 1).text()
    assert res_page._maturity_table.item(2, 2).text() == "Accumulating"
    assert "1/60" in res_page._maturity_table.item(3, 1).text()
    assert "/140" in res_page._maturity_table.item(4, 1).text()
    assert "3 splits" in res_page._maturity_table.item(4, 1).text()

    # Compact 980x660 check on ResearchPage (zero horizontal overflow & zero overlap)
    win.resize(980, 660)
    win.navigate_to("research")
    qt_app.processEvents()
    from PySide6.QtWidgets import QScrollArea

    for sc in res_page.findChildren(QScrollArea):
        if sc.isVisible() and sc.widget() is not None:
            assert sc.widget().width() <= sc.viewport().width()

    win.close()
    ctrl.shutdown(timeout_ms=1000)


def test_research_page_handles_older_snapshot_without_maturity_gates(qt_app):
    from praecursor.desktop.pages.research import ResearchPage
    from praecursor.reporting.workspace_snapshot import decode

    now = datetime(2026, 11, 26, 17, 0, tzinfo=timezone.utc)
    legacy = {
        "version": 1,
        "generated_at": now.isoformat(),
        "asset_identity": "legacy-v1-test",
        "run_id": 1,
        "feature_session": "2026-11-25",
        "verified_through": "2026-11-25",
        "verification_updated_at": now.isoformat(),
        "selection_policy": "verified-egp-v1",
        "plan_versions": {},
        "partial_failures": [],
        "data": {
            "scan": {"run_id": 1, "generated_at": now.isoformat(), "error_count": 0},
            "price_session": "2026-11-25",
            "target_session": "2026-11-26",
            "signals": [{
                "symbol": "COMI",
                "company": "Commercial International Bank",
                "feature_session": "2026-11-25",
                "next_day_score": 80.0,
                "candidate_rank": 1,
                "selection_reasons": ["Trend"],
                "shortlist": None,
                "plans": {},
            }],
            "history": [],
            "outcomes": {},
            "validation": {},
            "paper": {},
            "disclosures": {},
            "charts": {},
            "research": {},
        },
    }
    decoded = decode(json.dumps(legacy).encode("utf-8"), now)
    flat = dict(decoded["data"])
    page = ResearchPage()
    page.update_snapshot(flat)
    assert page._maturity_table.rowCount() == 0
    assert "unavailable" in page._maturity_summary.text().lower()


def test_corrupt_cache_rejected_and_cloud_failure_surfaces_error(authorized_env, tmp_path, monkeypatch):
    cache_file = authorized_env / "cache" / "workspace_snapshot.json"
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    # Non-finite NaN or missing required schema must be rejected by read_cached_only()
    cache_file.write_text('{"version": 1, "data": {"signals": []}}', encoding="utf-8")
    svc = WorkspaceDataService(cache_path=cache_file, local_db=None)
    assert svc.read_cached_only() is None
    assert svc.last_cache_error is not None

    # Mock cloud metadata failure -> must return Unavailable with explicit sync_error (not fake data)
    import praecursor.reporting.workspace_snapshot as ws

    def boom():
        raise OSError("Simulated DNS timeout")

    monkeypatch.setattr(ws, "asset_metadata", boom)
    snap = svc.fetch_snapshot(force=True)
    assert snap["source_mode"] == "Unavailable"
    assert snap["sync_error_stage"] == "network_or_asset"
    assert "Simulated DNS timeout" in snap["sync_error"]


def test_news_feed_present_item_and_rendered_labels(qt_app, isolated_env):
    feed = NewsFeed(isolated_env / "cache" / "news.json")
    feed.headlines = {
        "https://arabfinance.com/1": {
            "title": "Local Headline",
            "summary": "Local Excerpt",
            "summary_kind": "personal_rss_excerpt",
        },
        "https://arabfinance.com/2": {
            "title": "Headline Only",
            "summary": "",
            "summary_kind": "personal_rss_headline",
        },
    }
    items = [
        feed._present_item({"source": "egx", "url": "https://egx.com/1", "title": "T1", "summary_kind": "official_excerpt", "summary": "Ex"}),
        feed._present_item({"source": "egx", "url": "https://egx.com/2", "title": "T2", "summary_kind": "official_title_only"}),
        feed._present_item({"source": "macro", "url": "https://arabfinance.com/1", "title": "Topic 1"}),
        feed._present_item({"source": "macro", "url": "https://arabfinance.com/2", "title": "Topic 2"}),
        feed._present_item({"source": "banking", "url": "https://arabfinance.com/3", "title": "Topic 3", "summary_kind": "cloud_topic_index"}),
    ]
    labels = [classify_summary_origin(i) for i in items]
    assert labels == [
        "Official notice excerpt",
        "Official notice — title only",
        "Publisher excerpt — stored on this device",
        "Publisher headline — stored on this device",
        "Cloud topic / link index",
    ]
    assert all("AI" not in lbl for lbl in labels)

    # NewsPage Arabic RTL layout direction, alignment, and delegate sizing
    from PySide6.QtWidgets import QStyleOptionViewItem
    from praecursor.desktop.pages.news import NewsPage

    news_page = NewsPage()
    news_page.resize(980, 620)
    news_page.show()
    ar_item = {
        "organization": "البورصة المصرية",
        "source": "egx",
        "source_kind": "official_disclosure",
        "title_ar": "البورصة المصرية تعلن تعديل حدود الإيقاف المؤقت والأسعار الاسترشادية للجلسة القادمة",
        "summary_ar": "بيان رسمي: تم تحديث الضوابط اليومية للتداول والأسعار المرجعية اعتباراً من جلسة الغد.",
        "summary_kind": "official_excerpt",
        "url": "https://www.egx.com.eg/ar/News.aspx",
        "symbols": ["COMI"],
        "published_at": "2026-11-26T15:10:00+02:00",
    }
    news_page.update_news({"status": "ok", "items": [ar_item]})
    qt_app.processEvents()
    try:
        assert news_page.title_label.layoutDirection() == Qt.LayoutDirection.RightToLeft
        assert bool(news_page.title_label.alignment() & Qt.AlignmentFlag.AlignRight)
        assert news_page.summary_label.layoutDirection() == Qt.LayoutDirection.RightToLeft
        assert bool(news_page.summary_label.alignment() & Qt.AlignmentFlag.AlignRight)
        assert news_page.origin_badge._text == "Official notice excerpt"
        idx0 = news_page._proxy.index(0, 0)
        hint = news_page._delegate.sizeHint(QStyleOptionViewItem(), idx0)
        assert hint.height() >= 90
    finally:
        news_page.close()
        news_page.deleteLater()
        qt_app.processEvents()


def test_operations_workflow_drift_and_cairo_dst_rollover():
    repo_root = Path(__file__).resolve().parents[2]
    wf_dir = repo_root / ".github" / "workflows"
    for entry in WORKFLOW_CATALOG:
        wf_text = (wf_dir / entry["file"]).read_text(encoding="utf-8")
        for cron_expr in entry["crons"]:
            assert cron_expr in wf_text, f"{entry['file']} missing cron {cron_expr!r}"

    # Winter (EET, UTC+2) + day rollover: 2026-12-03 22:45 UTC -> 2026-12-04 00:45 EET
    winter_ref = datetime(2026, 12, 3, 22, 0, tzinfo=timezone.utc)
    nxt_w = next_cairo_occurrence(("45 21-23 * * *",), winter_ref)
    assert nxt_w is not None
    assert nxt_w.strftime("%Y-%m-%d %H:%M") == "2026-12-04 00:45"
    assert nxt_w.tzinfo == ZoneInfo("Africa/Cairo")

    # Summer (EEST, UTC+3, e.g. July): 18:30 UTC -> 21:30 EEST
    summer_ref = datetime(2026, 7, 5, 12, 0, tzinfo=timezone.utc)
    nxt_s = next_cairo_occurrence(("30 18 * * 6,0,1,2,3",), summer_ref)
    assert nxt_s is not None
    assert nxt_s.strftime("%Y-%m-%d %H:%M") == "2026-07-05 21:30"
    assert "EEST" in format_cairo_schedule_window(("30 18 * * 6,0,1,2,3",), summer_ref)


def test_access_gate_paths_legacy_migration_and_unavailable_service(qt_app, isolated_env, monkeypatch):
    # Unapproved path: main() returns 0 without opening MainWindow when gate rejects
    class RejectGate:
        def exec(self):
            return AccessGateDialog.DialogCode.Rejected

    rc = desktop_main(
        ["praecursor"],
        access_checker=check_desktop_access,
        gate_factory=RejectGate,
    )
    assert rc == 0

    # Invalid legacy license must NOT migrate
    fake_legacy = isolated_env / "legacy_bad.lic"
    fake_legacy.write_text('{"signature": "0000bad"}', encoding="utf-8")
    dest_lic = isolated_env / "settings" / "whitelist.lic"
    monkeypatch.setattr(
        "praecursor.desktop.widgets.access_dialog._validated_legacy_license_paths",
        lambda: [fake_legacy],
    )
    assert migrate_validated_legacy_license(dest_lic) is False
    assert not dest_lic.exists()

    # Valid legacy license migrates cleanly
    assert access_gate.whitelist_current_machine("9999", license_path=fake_legacy) is True
    assert migrate_validated_legacy_license(dest_lic) is True
    assert dest_lic.exists()

    # Unavailable verification service + request throttling
    monkeypatch.setattr(
        "praecursor.desktop.widgets.access_dialog.get_telegram_credentials",
        lambda: ("123:FAKE", "999"),
    )
    monkeypatch.setattr(
        "praecursor.desktop.widgets.access_dialog.send_telegram_access_request",
        lambda **_kw: (_ for _ in ()).throw(RuntimeError("Simulated outage")),
    )
    dlg = AccessGateDialog(license_path=dest_lic)
    dlg._request_pin()
    dlg._pool.waitForDone(1500)
    qt_app.processEvents()
    assert "temporarily unavailable" in dlg.status_label.text().lower()

    # Successful request starts cooldown throttle
    calls = 0

    def ok_req(**_kw):
        nonlocal calls
        calls += 1
        return True, "Sent"

    monkeypatch.setattr("praecursor.desktop.widgets.access_dialog.send_telegram_access_request", ok_req)
    dlg._request_pin()
    dlg._pool.waitForDone(1500)
    qt_app.processEvents()
    dlg._request_pin()  # Throttled!
    assert calls == 1
    dlg.close()


def test_desktop_workspace_service_snapshot_first_and_fallbacks(authorized_env, tmp_path, monkeypatch):
    import gzip
    from hashlib import sha256
    from zipfile import ZipFile
    import praecursor.reporting.workspace_snapshot as ws
    from tools.build_workspace_snapshot import build_workspace_snapshot

    db_path = tmp_path / "engine.sqlite"
    val_dir = tmp_path / "validation"
    _build_engine_db(db_path, val_dir)

    as_of = datetime(2026, 11, 26, 17, 0, tzinfo=timezone.utc)

    class FrozenClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return as_of

    monkeypatch.setattr(ws, "datetime", FrozenClock)

    db_gz = tmp_path / "praecursor.db.gz"
    db_gz_bytes = gzip.compress(db_path.read_bytes())
    db_gz.write_bytes(db_gz_bytes)
    models_zip = tmp_path / "model-state.zip"
    with ZipFile(models_zip, "w") as z:
        z.writestr("next_day/report.json", (val_dir / "next_day_validation.json").read_text(encoding="utf-8"))
    models_bytes = models_zip.read_bytes()

    snap_gz = tmp_path / "workspace-snapshot.json.gz"
    build_workspace_snapshot(db_path, val_dir, snap_gz, db_archive=db_gz, models_archive=models_zip, as_of=as_of)
    snap_bytes = snap_gz.read_bytes()

    def make_meta(snap_present=True, snap_digest=None):
        return (
            "db:10:2026-11-26T17:00:00+00:00|models:20:2026-11-26T16:50:00+00:00",
            as_of,
            {
                "db": "sha256:" + sha256(db_gz_bytes).hexdigest(),
                "models": "sha256:" + sha256(models_bytes).hexdigest(),
                "db_updated_at": "2026-11-26T16:55:00+00:00",
                "models_updated_at": "2026-11-26T16:50:00+00:00",
                "snapshot": (
                    {
                        "id": "30",
                        "updated_at": "2026-11-26T17:00:00+00:00",
                        "digest": snap_digest or ("sha256:" + sha256(snap_bytes).hexdigest()),
                    }
                    if snap_present
                    else None
                ),
            },
        )

    # 1. Snapshot-first load: only SNAPSHOT_ASSET is downloaded, read_cached_only() validates it
    downloaded = []

    def snap_only(url, path, limit):
        downloaded.append(url)
        assert url == ws.SNAPSHOT_ASSET
        path.write_bytes(snap_bytes)

    monkeypatch.setattr(ws, "asset_metadata", lambda: make_meta(snap_present=True))
    monkeypatch.setattr(ws, "release_asset", snap_only)

    cache_file = authorized_env / "cache" / "workspace_snapshot.json"
    svc = WorkspaceDataService(cache_path=cache_file, local_db=None)
    loaded = svc.fetch_snapshot(force=True)
    assert downloaded == [ws.SNAPSHOT_ASSET]
    assert loaded["source_mode"] == "Cloud snapshot"
    assert loaded["run_id"] == 2
    assert loaded["feature_session"] == "2026-11-25"
    assert [s["symbol"] for s in loaded["signals"]] == ["COMI", "USDX"]
    cached = svc.read_cached_only()
    assert cached is not None
    assert cached["run_id"] == 2

    # 2. SHA-256 mismatch -> automatic fallback to praecursor.db.gz
    downloaded.clear()

    def fallback_assets(url, path, limit):
        downloaded.append(url)
        if url == ws.SNAPSHOT_ASSET:
            path.write_bytes(snap_bytes)
        elif url == ws.DATABASE_ASSET:
            path.write_bytes(db_gz_bytes)
        elif url == ws.VALIDATION_ASSET:
            path.write_bytes(models_bytes)

    svc.clear_cache()
    monkeypatch.setattr(ws, "asset_metadata", lambda: make_meta(snap_present=True, snap_digest="sha256:" + ("f" * 64)))
    monkeypatch.setattr(ws, "release_asset", fallback_assets)
    fallback_view = svc.fetch_snapshot(force=True)
    assert fallback_view["source_mode"] == "Cloud snapshot"
    assert fallback_view["run_id"] == 2
    assert ws.SNAPSHOT_ASSET in downloaded
    assert ws.DATABASE_ASSET in downloaded

    # 3. Missing-asset fallback (snapshot=None) -> skips SNAPSHOT_ASSET, loads praecursor.db.gz
    downloaded.clear()
    svc.clear_cache()
    monkeypatch.setattr(ws, "asset_metadata", lambda: make_meta(snap_present=False))
    missing_view = svc.fetch_snapshot(force=True)
    assert missing_view["source_mode"] == "Cloud snapshot"
    assert ws.SNAPSHOT_ASSET not in downloaded
    assert ws.DATABASE_ASSET in downloaded

    # 4. Corrupt payload with matching SHA-256 + unavailable DB -> rejected, returns Unavailable
    corrupt_snap = gzip.compress(b"{not-valid-json")
    svc.clear_cache()
    monkeypatch.setattr(
        ws,
        "asset_metadata",
        lambda: make_meta(snap_present=True, snap_digest="sha256:" + sha256(corrupt_snap).hexdigest()),
    )

    def corrupt_snap_and_missing_db(url, path, limit):
        if url == ws.SNAPSHOT_ASSET:
            path.write_bytes(corrupt_snap)
        else:
            raise OSError("DB mirror unavailable")

    monkeypatch.setattr(ws, "release_asset", corrupt_snap_and_missing_db)
    err_view = svc.fetch_snapshot(force=True)
    assert err_view["source_mode"] == "Unavailable"
    assert err_view["sync_error_stage"] == "network_or_asset"
    assert not cache_file.exists()
