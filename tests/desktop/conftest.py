"""Shared Qt offscreen fixtures and realistic snapshot/news datasets for desktop tests."""

from __future__ import annotations

import importlib.util
import os
from typing import Any

import pytest

if importlib.util.find_spec("PySide6") is None:
    collect_ignore_glob = ["test_*.py"]


def pytest_configure(config):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("PRAECURSOR_ALLOW_MULTI", "1")
    os.environ.setdefault("PRAECURSOR_SKIP_INITIAL_FETCH", "1")


@pytest.fixture(scope="session")
def qt_app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from praecursor.desktop.resources.icons import clear_icon_caches

    app = QApplication.instance()
    if app is None:
        app = QApplication(["praecursor-test"])
    yield app
    for widget in list(app.topLevelWidgets()):
        widget.close()
        widget.deleteLater()
    clear_icon_caches()
    app.processEvents()
    import gc

    gc.collect()


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    data_dir = tmp_path / "app_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PRAECURSOR_DATA_DIR", str(data_dir))
    monkeypatch.setenv("PRAECURSOR_BYPASS_GATE", "1")
    monkeypatch.setenv("PRAECURSOR_SKIP_INITIAL_FETCH", "1")
    monkeypatch.setenv("PRAECURSOR_DISABLE_LOCAL_DB", "1")
    return data_dir


@pytest.fixture()
def sample_snapshot() -> dict[str, Any]:
    bars_comi = [
        ["2026-11-18", 80.0, 81.5, 79.4, 81.0, 1200000, ["egx"]],
        ["2026-11-19", 81.0, 82.2, 80.6, 82.0, 1450000, ["egx"]],
        ["2026-11-23", 82.1, 83.4, 81.8, 83.1, 1650000, ["egx"]],
        ["2026-11-24", 83.1, 84.0, 82.5, 83.7, 1500000, ["egx"]],
        ["2026-11-25", 83.7, 84.9, 83.2, 84.5, 1920000, ["egx"]],
        ["2026-11-26", 84.5, 85.4, 84.0, 85.1, 2100000, ["egx"]],
        ["2026-11-29", 85.2, 87.2, 85.0, 86.8, 2500000, ["egx"]],
    ]
    return {
        "source_mode": "Cloud snapshot",
        "stale": False,
        "partial_failures": [],
        "price_session": "2026-11-26",
        "target_session": "2026-11-29",
        "expected_session": "2026-11-26",
        "feature_session": "2026-11-26",
        "verified_through": "2026-11-25",
        "verification_updated_at": "2026-11-26T16:40:00+02:00",
        "snapshot_at": "2026-11-26T17:42:00+02:00",
        "selection_policy": "rank-top5-v2",
        "plan_versions": {"next_day": "atr-v2", "swing": "swing-v2"},
        "scan": {"run_id": "run-20261126", "generated_at": "2026-11-26T17:40:00+02:00", "error_count": 0},
        "signals": [
            {
                "symbol": "COMI",
                "company": "Commercial International Bank",
                "feature_session": "2026-11-26",
                "latest_close": 85.10,
                "candidate_rank": 1,
                "next_day_score": 84.6,
                "next_day_label": "High",
                "next_day_probability": 0.67,
                "next_day_target": 87.20,
                "next_day_stop_loss": 83.60,
                "next_day_reasons": ["Strong institutional volume breakout"],
                "swing_score": 78.2,
                "swing_label": "Constructive",
                "swing_target": 91.0,
                "swing_stop_loss": 82.0,
                "swing_probability": 0.61,
                "model_version": "nd-cal-v4",
                "swing_model_version": "sw-cal-v3",
                "data_quality_score": 0.98,
                "consensus_confidence": 0.89,
                "source_status": "Verified",
                "selection_reasons": ["Top liquidity leader", "Breakout above 20D high"],
                "shortlist": {"policy": "rank-top5-v2", "status": "selected", "exclusion": None},
                "plans": {
                    "next_day": {
                        "policy": "atr-v2",
                        "atr14": 1.85,
                        "net_reward_risk": 1.40,
                        "scenario_cost_bps": 35,
                        "target_reason": "1.1x ATR expansion",
                        "stop_reason": "0.8x ATR below close",
                    }
                },
                "adaptive_levels": {"next_day": {"target": 88.0, "stop_loss": 83.9, "method": "regime-adaptive-shadow"}},
            },
            {
                "symbol": "TMGH",
                "company": "Talaat Moustafa Group",
                "feature_session": "2026-11-26",
                "latest_close": 58.40,
                "candidate_rank": 2,
                "next_day_score": 79.1,
                "next_day_label": "Constructive",
                "next_day_probability": 0.62,
                "next_day_target": 60.10,
                "next_day_stop_loss": 57.10,
                "next_day_reasons": ["Trend continuation"],
                "swing_score": 74.0,
                "swing_label": "Constructive",
                "swing_target": 62.50,
                "swing_stop_loss": 55.80,
                "swing_probability": 0.58,
                "model_version": "nd-cal-v4",
                "swing_model_version": "sw-cal-v3",
                "data_quality_score": 0.96,
                "consensus_confidence": 0.81,
                "source_status": "Verified",
                "selection_reasons": ["Relative strength"],
                "shortlist": {"policy": "rank-top5-v2", "status": "selected", "exclusion": None},
                "plans": {"next_day": {"policy": "atr-v2", "atr14": 1.42, "net_reward_risk": 1.31, "scenario_cost_bps": 35}},
            },
            {
                "symbol": "EFID",
                "company": "Edita Food Industries",
                "feature_session": "2026-11-26",
                "latest_close": None,
                "candidate_rank": None,
                "next_day_score": 52.3,
                "next_day_label": "Neutral",
                "next_day_probability": None,
                "next_day_target": None,
                "next_day_stop_loss": None,
                "next_day_reasons": [],
                "swing_score": 50.0,
                "swing_label": "Neutral",
                "model_version": "nd-cal-v4",
                "data_quality_score": 0.61,
                "consensus_confidence": 0.44,
                "source_status": "Partial",
                "selection_reasons": ["Excluded due to liquidity cap"],
                "shortlist": {"policy": "rank-top5-v2", "status": "excluded", "exclusion": "Liquidity threshold"},
                "plans": {},
            },
        ],
        "history": [
            {
                "session": "2026-11-25",
                "target_session": "2026-11-26",
                "candidate_rank": 1,
                "symbol": "COMI",
                "status": "hit",
                "horizon": "next_day",
                "entry_price": 84.50,
                "target_price": 86.20,
                "stop_loss_price": 83.20,
                "actual_close": 85.10,
                "actual_high": 85.40,
                "actual_low": 84.00,
                "return_pct": 0.71,
            },
            {
                "session": "2026-11-24",
                "target_session": "2026-11-25",
                "candidate_rank": 2,
                "symbol": "TMGH",
                "status": "miss",
                "horizon": "next_day",
                "entry_price": 59.00,
                "target_price": 60.50,
                "stop_loss_price": 57.90,
                "actual_close": 57.60,
                "actual_high": 59.10,
                "actual_low": 57.50,
                "return_pct": -2.37,
            },
        ],
        "outcomes": {"total": 2, "hits": 1, "target_hit_rate": 0.50, "executable_trades": 2, "trade_win_rate": 0.50},
        "paper": {"equity": 108450.0, "net_return_pct": 8.45, "max_drawdown_pct": -3.12, "orders": []},
        "validation": {
            "next_day": {"model_version": "nd-cal-v4", "decision": "promoted", "n_samples": 1240, "metrics": {"roc_auc": 0.614, "precision_at_5": 0.58}}
        },
        "disclosures": {"events": [{"symbol": "COMI", "published_date": "2026-11-26", "title": "Board quarterly financial release"}]},
        "charts": {"COMI": bars_comi, "TMGH": bars_comi},
        "research": {
            "updated_at": "2026-11-26T18:10:00+02:00",
            "performance": {"evaluated_sessions": 42, "shortlist_excess_return_pct": 0.48, "win_rate": 0.57},
            "disclosure_study": {"total_events": 115, "mean_excess_return_pct": 0.34},
            "event_cohorts": [{"cohort": "Earnings Release", "count": 48, "mean_return_pct": 0.62, "hit_rate": 0.60}],
            "shadow_experiments": [{"name": "adaptive-atr-v3", "status": "shadow", "metric": 0.041, "summary": "Unpromoted shadow test"}],
            "indicator_study": {
                "study_version": "indicator-study-v1",
                "status": "ready",
                "session_count": 35,
                "min_sessions": 20,
                "components": [
                    {"component": "rsi_divergence", "samples": 35, "excess_return_pct": 0.21, "ci_low": -0.05, "ci_high": 0.47, "status": "evaluated"}
                ],
            },
        },
    }


@pytest.fixture()
def sample_news() -> dict[str, Any]:
    return {
        "status": "ok",
        "generated_at": "2026-11-26T18:00:00+02:00",
        "items": [
            {
                "organization": "EGX",
                "source": "egx_official",
                "source_kind": "official",
                "title": "EGX announces updated daily trading limits for flagship constituents",
                "summary": "Cloud release feed note confirming updated reference band calculations.",
                "summary_kind": "cloud_release",
                "url": "https://www.egx.com.eg/en/News.aspx",
                "symbols": ["COMI"],
                "published_at": "2026-11-26T15:10:00+02:00",
            },
            {
                "organization": "Mubasher",
                "source": "mubasher_rss",
                "source_kind": "rss",
                "title_ar": "البورصة المصرية تغلق على ارتفاع بدعم مشتريات المؤسسات",
                "summary_ar": "ملخص محلي: ارتفع المؤشر الرئيسي مع تداولات نشطة على الأسهم القيادية.",
                "local_enriched": True,
                "url": "https://www.mubasher.info/markets/EGX",
                "symbols": ["TMGH"],
                "published_at": "2026-11-26T15:30:00+02:00",
            },
        ],
    }
