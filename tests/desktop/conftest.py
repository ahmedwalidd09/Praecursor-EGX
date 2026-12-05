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
    monkeypatch.delenv("PRAECURSOR_BYPASS_GATE", raising=False)
    monkeypatch.setenv("PRAECURSOR_SKIP_INITIAL_FETCH", "1")
    monkeypatch.setenv("PRAECURSOR_DISABLE_LOCAL_DB", "1")
    return data_dir


@pytest.fixture()
def authorized_env(isolated_env):
    from praecursor.security.access_gate import whitelist_current_machine

    lic_path = isolated_env / "settings" / "whitelist.lic"
    assert whitelist_current_machine("test-pin", license_path=lic_path) is True
    return isolated_env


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
                "run_id": 101,
                "feature_session": "2026-11-25",
                "session": "2026-11-26",
                "resolved_session": "2026-11-26",
                "session_confirmed": True,
                "candidate_rank": 1,
                "symbol": "COMI",
                "company": "Commercial International Bank",
                "horizon": "next_day",
                "quote_currency": "EGP",
                "plan_version": "atr-v2",
                "selection_policy": "rank-top5-v2",
                "reference": 84.50,
                "target": 86.20,
                "stop": 83.20,
                "actual_close": 85.10,
                "actual_high": 85.40,
                "close_change_pct": 0.71,
                "net_return_pct": 0.46,
                "status": "hit",
                "trade_category": "profitable",
                "outcome_status": "target",
            },
            {
                "run_id": 100,
                "feature_session": "2026-11-24",
                "session": "2026-11-25",
                "resolved_session": "2026-11-25",
                "session_confirmed": True,
                "candidate_rank": 2,
                "symbol": "TMGH",
                "company": "Talaat Moustafa Group",
                "horizon": "next_day",
                "quote_currency": "EGP",
                "plan_version": "atr-v2",
                "selection_policy": "rank-top5-v2",
                "reference": 59.00,
                "target": 60.50,
                "stop": 57.90,
                "actual_close": 57.60,
                "actual_high": 59.10,
                "close_change_pct": -2.37,
                "net_return_pct": -2.62,
                "status": "miss",
                "trade_category": "loss",
                "outcome_status": "stop",
            },
        ],
        "outcomes": {"total": 2, "hits": 1, "target_hit_rate": 0.50, "executable_trades": 2, "trade_win_rate": 0.50},
        "paper": {
            "status": "Active",
            "sessions": 2,
            "trades": 2,
            "equity": 108450.0,
            "net_return_pct": 8.45,
            "max_drawdown_pct": -3.12,
            "orders": [],
        },
        "validation": {
            "next_day": {
                "horizon": "next_day",
                "status": "evaluated",
                "promoted": False,
                "reason": "Test fixture cohort",
                "test_start": "2026-11-01",
                "test_end": "2026-11-26",
                "metrics": {
                    "sessions": 12,
                    "selected": 60,
                    "resolved_selected": 58,
                    "unresolved_selected": 2,
                    "session_coverage": 1.0,
                    "execution_coverage": 0.96,
                    "precision_at_5": 0.58,
                    "net_expectancy_pct": 0.35,
                },
            }
        },
        "disclosures": {"events": [{"symbol": "COMI", "published_at": "2026-11-26T10:00:00+02:00", "title": "Board quarterly financial release"}]},
        "charts": {"COMI": bars_comi, "TMGH": bars_comi},
        "research": {
            "updated_at": "2026-11-26T18:10:00+02:00",
            "performance": {
                "status": "Evidence accumulating",
                "sessions": 42,
                "selections": 210,
                "mean_net_return_pct": 0.88,
                "universe_mean_net_return_pct": 0.40,
                "stressed_net_return_pct": 0.38,
                "excess_95pct_interval": [0.05, 0.91],
                "selection_policy": "rank-top5-v2",
                "by_selection_policy": {
                    "rank-top5-v2": {
                        "sessions": 42,
                        "selections": 210,
                        "mean_net_return_pct": 0.88,
                        "universe_mean_net_return_pct": 0.40,
                        "stressed_net_return_pct": 0.38,
                        "excess_95pct_interval": [0.05, 0.91],
                    }
                },
                "basis": "Frozen daily shortlist versus equal-weight eligible published universe",
                "cost_scenario": "25 bps baseline; 50 bps stress",
                "limitations": "Test fixture only",
            },
            "disclosure_study": {
                "version": "consolidated-results-1",
                "sessions": 42,
                "pairs": 12,
                "resolved": 11,
                "unresolved": 1,
                "minimum_pairs": 60,
                "mean_excess_pct": 0.34,
                "stressed_excess_pct": 0.14,
                "interpretation": "Test fixture exploratory association",
            },
            "event_cohorts": [
                {"event_type": "financial_results", "selections": 48, "sessions": 16, "mean_net_return_pct": 0.62, "status": "Exploratory"}
            ],
            "adaptive_levels": {
                "version": "structure-excursion-shadow-1",
                "horizons": [
                    {
                        "horizon": 1,
                        "recorded_sessions": 10,
                        "paired_sessions": 10,
                        "awaiting_resolution": 0,
                        "promotion": "shadow only",
                        "baseline": {"eligible": 5, "filled": 4, "mean_candidate_pct": -0.2},
                        "adaptive": {"eligible": 6, "filled": 5, "mean_candidate_pct": 0.3},
                        "paired_excess_95pct_interval": None,
                    }
                ],
            },
            "shadow_experiments": [
                {"name": "adaptive-atr-v3", "status": "shadow", "collected_sessions": 10, "resolved_sessions": 8, "decision_at": None, "result": None}
            ],
            "indicator_study": {
                "version": "indicator-study-v1",
                "active_policy": "actual-active-shortlist",
                "active_selection_policy": "rank-top5-v2",
                "adopted_change": False,
                "status": "evaluated",
                "eligible_sessions": 45,
                "mature_sessions": 42,
                "minimum_mature_sessions": 40,
                "basis": "Test fixture basis",
                "reason": "Shadow comparison only",
                "by_selection_policy": {
                    "rank-top5-v2": {
                        "eligible_sessions": 45,
                        "mature_sessions": 42,
                        "minimum_mature_sessions": 40,
                        "policies": {
                            "actual-active-shortlist": {
                                "provenance": "published_prediction",
                                "sessions": 10,
                                "complete_sessions": 10,
                                "precision_at_5": 0.58,
                                "mean_net_return_pct": 0.88,
                                "excess_vs_universe_pct": 0.48,
                                "excess_95pct_interval": [0.02, 0.94],
                                "adopted": False,
                            }
                        },
                    }
                },
            },
            "maturity_gates": {
                "version": "maturity-gates-v1",
                "anchor_session": "2026-11-26",
                "calendar_verified_through": "2026-12-04",
                "gates": [
                    {
                        "id": "indicator_study_holdout",
                        "label": "Indicator Study Holdout (indicator-study-v1)",
                        "tier": "40-session holdout",
                        "unit": "mature sessions",
                        "current": 42,
                        "threshold": 40,
                        "remaining_sessions": 0,
                        "secondary_current": None,
                        "secondary_threshold": None,
                        "secondary_unit": None,
                        "secondary_passed": None,
                        "status": "met",
                        "projection_status": "unlocked",
                        "earliest_unlock_date": None,
                        "exceeds_verified_calendar": False,
                        "policy_or_scope": "rank-top5-v2",
                        "projection_note": "Threshold met on saved records",
                    },
                    {
                        "id": "filter_shadow_trials",
                        "label": "Sequential Filter Trials (shadow)",
                        "tier": "60-session prospective",
                        "unit": "resolved prospective sessions",
                        "current": 8,
                        "threshold": 60,
                        "remaining_sessions": 52,
                        "secondary_current": None,
                        "secondary_threshold": None,
                        "secondary_unit": None,
                        "secondary_passed": None,
                        "status": "accumulating",
                        "projection_status": "projected",
                        "earliest_unlock_date": "2027-02-09",
                        "exceeds_verified_calendar": True,
                        "policy_or_scope": "adaptive-atr-v3 (shadow, 1 registered)",
                        "projection_note": "Calendar projection (1 resolved prospective session/EGX trading day); extends beyond verified closures (2026-12-04)",
                    },
                    {
                        "id": "adaptive_levels_shadow",
                        "label": "Adaptive Levels (structure-excursion-shadow-1)",
                        "tier": "60-session prospective",
                        "unit": "resolved paired sessions",
                        "current": 10,
                        "threshold": 60,
                        "remaining_sessions": 50,
                        "secondary_current": None,
                        "secondary_threshold": None,
                        "secondary_unit": None,
                        "secondary_passed": None,
                        "status": "accumulating",
                        "projection_status": "projected",
                        "earliest_unlock_date": "2027-02-07",
                        "exceeds_verified_calendar": True,
                        "policy_or_scope": "1d paired (awaiting 0; 20d paired —/60)",
                        "projection_note": "Calendar projection (1 resolved 1d paired session/EGX trading day; shadow only)",
                    },
                    {
                        "id": "disclosure_study",
                        "label": "Disclosure Event Study (consolidated-results-1)",
                        "tier": "60-session prospective",
                        "unit": "resolved matched pairs",
                        "current": 11,
                        "threshold": 60,
                        "remaining_sessions": 49,
                        "secondary_current": None,
                        "secondary_threshold": None,
                        "secondary_unit": None,
                        "secondary_passed": None,
                        "status": "accumulating",
                        "projection_status": "projected",
                        "earliest_unlock_date": "2027-02-04",
                        "exceeds_verified_calendar": True,
                        "policy_or_scope": "pairs recorded 12 (event-driven)",
                        "projection_note": "Lower bound (event-driven: <=1 matched pair/trading day)",
                    },
                    {
                        "id": "ml_challenger_promotion",
                        "label": "ML Challenger Promotion (Next-Day)",
                        "tier": "140-session + 3 splits",
                        "unit": "mature sessions",
                        "current": 41,
                        "threshold": 140,
                        "remaining_sessions": 99,
                        "secondary_current": 0,
                        "secondary_threshold": 3,
                        "secondary_unit": "rolling splits",
                        "secondary_passed": False,
                        "status": "accumulating",
                        "projection_status": "projected",
                        "earliest_unlock_date": "2027-04-15",
                        "exceeds_verified_calendar": True,
                        "policy_or_scope": "next_day (swing 22/140) · rolling: not_run",
                        "projection_note": "Calendar projection (1 mature next-day session/EGX trading day; also requires 3 passing rolling splits)",
                    },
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
                "organization": "Egyptian Exchange",
                "source": "egx",
                "source_kind": "official_disclosure",
                "title": "EGX announces updated daily trading limits for flagship constituents",
                "summary": "Official notice excerpt confirming updated reference band calculations.",
                "summary_kind": "official_excerpt",
                "url": "https://www.egx.com.eg/en/News.aspx",
                "symbols": ["COMI"],
                "published_at": "2026-11-26T15:10:00+02:00",
            },
            {
                "organization": "Arab Finance",
                "source": "macro",
                "source_kind": "editorial_news",
                "title_ar": "البورصة المصرية تغلق على ارتفاع بدعم مشتريات المؤسسات",
                "summary_ar": "ملخص محلي: ارتفع المؤشر الرئيسي مع تداولات نشطة على الأسهم القيادية.",
                "summary_kind": "personal_rss_excerpt",
                "local_enriched": True,
                "url": "https://www.arabfinance.com/en/news/details/1",
                "symbols": ["TMGH"],
                "published_at": "2026-11-26T15:30:00+02:00",
            },
        ],
    }
