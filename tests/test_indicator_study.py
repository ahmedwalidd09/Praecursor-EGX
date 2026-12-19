from datetime import date, timedelta
import json
import sqlite3

import pytest

from praecursor.analysis.indicator_study import (
    CORE_GROUPED_COMPONENTS,
    MICROSTRUCTURE_PROXY_COMPONENTS,
    OVERLAPPING_OSCILLATOR_COMPONENTS,
    indicator_inventory,
    run_indicator_study,
)
from praecursor.analysis.outcomes import LABEL_VERSION
from praecursor.analysis.research import measurement_samples
from praecursor.analysis.verified_history import SCHEMA as VERIFIED_SCHEMA
from praecursor.analysis.weekly_report import build_weekly, format_weekly
from praecursor.ml.features import FEATURES, FEATURE_VERSION
from praecursor.reporting.overview import overview
from praecursor.scoring.opportunity_score import OpportunityScorer
from praecursor.storage.price_cache import PriceCache
from praecursor.storage.signal_history import SignalHistoryStore
from helpers import build_stock


def test_user_facing_components_use_honest_daily_ohlcv_names_and_keep_serialized_keys():
    stock = build_stock(symbol="COMI", days=260, daily_change=0.15, volume_step=50)
    score = OpportunityScorer().score(stock)

    for key in ("OrderFlowImbalance", "RecentBlockTrade", "DistributionExhaustion",
                "LiquidityVacuumScore", "ClosingAggression", "VSA_Absorption"):
        assert key in score.indicator_values

    names = {c.name for c in score.components}
    assert CORE_GROUPED_COMPONENTS <= names
    assert MICROSTRUCTURE_PROXY_COMPONENTS <= names
    assert OVERLAPPING_OSCILLATOR_COMPONENTS <= names

    reasons = " ".join(c.reason for c in score.components).lower()
    assert "Order Flow" not in names
    assert "Liq Vacuum" not in names
    assert "Close-Range Volume Proxy" in names
    assert "Overhead Range Proxy" in names
    assert "institutional" not in reasons
    assert "buying pressure" not in reasons
    assert len(FEATURES) == 35
    assert len(indicator_inventory()) == len(score.components)


def _seed_study_db(path, sessions_count, *, include_legacy_sessions=0, latest_policy=None,
                   latest_policy_feature_version=FEATURE_VERSION):
    from praecursor.core.sessions import is_session
    SignalHistoryStore(path)
    PriceCache(path)
    start = date(2026, 1, 4)
    sessions = []
    cur = start
    while len(sessions) < sessions_count + include_legacy_sessions + 2:
        if is_session(cur):
            sessions.append(cur)
        cur += timedelta(days=1)

    base_values = {
        "RSI14": 60.0, "RelVolume20": 1.6, "MACDHistogram": 0.4, "MACD": 0.5,
        "Momentum20": 8.0, "Breakout20": 1.0, "Breakout50": 0.0, "RSIRebound": 0.0,
        "EMA20Reclaim": 0.0, "MACDHistogramImprovement": 0.0, "VolumeSpikeFromWeakness": 0.0,
        "Momentum5": 2.0, "BBW20": 5.0, "MTF_Trend": 1.0, "VPOC_Distance": {"VPOC_Distance": 0.02, "VPOC_Above": 0.0},
        "ADX14": 28.0, "ROC10": 4.0, "StochRSI": 0.5, "VWAPMom10": 1.0,
        "AvgTurnover20": 1_500_000.0, "ClosedAtLimitUp": 0.0, "ATRPercent14": 4.0,
        "NearCloseHigh250Percent": -2.0, "CMF20": 0.2, "MFI14": 62.0, "RS_vs_EGX30_50": 1.0,
        "VolumeConfirmedBreakout": 1.0, "WilliamsR14": -25.0, "KCSqueeze20": 0.0,
        "Ichimoku_Score": 2.0, "ElderRay_Score": 1.0, "ClosingAggression": 80.0,
        "NR7_Compression": 0.0, "VSA_Absorption": 60.0, "SectorSpillover": 0.0,
        "EMA20": 10.0, "EMA50": 9.5, "EMA200": 9.0,
        "OrderFlowImbalance": 2.0, "RecentBlockTrade": 1.0, "LiquidityVacuumScore": 0.9,
    }
    total = sessions_count + include_legacy_sessions + int(latest_policy is not None)
    with sqlite3.connect(path) as conn:
        conn.executescript(VERIFIED_SCHEMA)
        for idx in range(total):
            feat = sessions[idx]
            target = sessions[idx + 1]
            run_id = idx + 1
            gen_at = f"{feat.isoformat()}T18:30:00+00:00"
            if idx < include_legacy_sessions:
                policy_name = "legacy-raw-units"
            elif latest_policy is not None and idx == total - 1:
                policy_name = latest_policy
            else:
                policy_name = "verified-egp-v1"
            feature_version = (
                latest_policy_feature_version
                if latest_policy is not None and idx == total - 1
                else FEATURE_VERSION
            )
            conn.execute(
                "INSERT INTO scanner_runs (id,generated_at,source_name,symbols,success_count,error_count) "
                "VALUES (?,?,'tradingview','[]',8,0)",
                (run_id, gen_at),
            )
            for s_idx in range(8):
                sym = f"SYM{s_idx}"
                vals = dict(base_values, RSI14=55.0 + s_idx)
                shortlist = None if policy_name == "legacy-raw-units" else json.dumps(
                    {"policy": policy_name, "as_of": gen_at, "status": "verified", "currency": "EGP", "exclusion": None}
                )
                conn.execute(
                    """INSERT INTO scanner_signals
                       (run_id,generated_at,rank,candidate_rank,symbol,company,opportunity_score,
                        final_predictor_score,predictor_label,latest_close,consensus_confidence,
                        data_quality_score,feature_session,feature_version,next_day_target,
                        next_day_stop_loss,indicator_values_json,shortlist_json)
                       VALUES (?,?,?, ?,?,?,?, ?,?,?,?, ?,?,?,?, ?,?,?)""",
                    (run_id, gen_at, s_idx + 1, s_idx + 1 if s_idx < 5 else None, sym, sym,
                     70.0 + s_idx, 70.0 + s_idx, "Watch", 10.0, 100.0, 100.0,
                     feat.isoformat(), feature_version, 10.8, 9.6, json.dumps(vals), shortlist),
                )
                hit = 1 if s_idx % 2 == 0 else 0
                net = 1.5 if hit else -1.0
                conn.execute(
                    """INSERT INTO verified_outcomes
                       (run_id,symbol,signal_date,next_day_hit,next_day_net_return,resolved_session,label_version,next_day_status)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (run_id, sym, feat.isoformat(), hit, net, target.isoformat(), LABEL_VERSION, "target" if hit else "stop"),
                )
        conn.commit()


def test_indicator_study_separates_policies_matches_weighting_and_labels_provenance(tmp_path):
    small_db = tmp_path / "small.db"
    _seed_study_db(small_db, 12, include_legacy_sessions=3)
    small = run_indicator_study(small_db, min_sessions=40)
    assert small["status"] == "insufficient_history"
    assert small["active_selection_policy"] == "verified-egp-v1"
    assert small["mature_sessions"] == 12
    assert small["by_selection_policy"]["legacy-raw-units"]["mature_sessions"] == 3
    assert small["adopted_change"] is False
    # Guard against min_sessions < 3 split crash.
    assert run_indicator_study(small_db, min_sessions=2)["status"] == "insufficient_history"

    large_db = tmp_path / "large.db"
    _seed_study_db(large_db, 45, include_legacy_sessions=5)
    res = run_indicator_study(large_db, min_sessions=40)
    assert res["status"] == "evaluated"
    assert res["active_selection_policy"] == "verified-egp-v1"
    assert res["adopted_change"] is False
    assert set(res["policies"]) == {
        "actual-active-shortlist",
        "existing-opportunity-v1",
        "core-grouped-v1",
        "drop-ohlcv-microstructure-proxies-v1",
        "drop-overlapping-oscillators-v1",
    }
    assert res["policies"]["actual-active-shortlist"]["provenance"] == "published_prediction"
    for name, policy in res["policies"].items():
        if name != "actual-active-shortlist":
            assert policy["provenance"] == "retrospective_component_reconstruction"
        assert policy["adopted"] is False
        assert policy["execution_coverage"] == 1.0
        assert policy["complete_sessions"] == res["splits"]["test_sessions"]
        assert policy["excess_vs_universe_pct"] == pytest.approx(
            policy["mean_net_return_pct"] - policy["universe_mean_net_return_pct"]
        )


def test_latest_policy_with_no_eligible_features_does_not_reuse_older_cohort(tmp_path):
    db_path = tmp_path / "latest-policy-ineligible.db"
    _seed_study_db(
        db_path,
        12,
        latest_policy="verified-egp-v2",
        latest_policy_feature_version="stale-v0",
    )

    result = run_indicator_study(db_path, min_sessions=40)

    assert result["active_selection_policy"] == "verified-egp-v2"
    assert result["status"] == "insufficient_history"
    assert result["eligible_sessions"] == 0
    assert result["mature_sessions"] == 0
    assert result["eligible_rows"] == 0
    assert result["by_selection_policy"]["verified-egp-v1"]["mature_sessions"] == 12
    assert result["by_selection_policy"]["verified-egp-v2"]["eligible_sessions"] == 0
    assert result["by_selection_policy"]["verified-egp-v2"]["mature_sessions"] == 0
    assert result["adopted_change"] is False


def test_empty_database_uses_current_shortlist_policy(tmp_path):
    from praecursor.scoring.candidates import SHORTLIST_POLICY

    db_path = tmp_path / "empty.db"
    sqlite3.connect(db_path).close()

    result = run_indicator_study(db_path)

    assert result["active_selection_policy"] == SHORTLIST_POLICY
    assert result["status"] == "insufficient_history"
    assert result["eligible_sessions"] == 0
    assert result["mature_sessions"] == 0
    assert result["eligible_rows"] == 0


def test_scheduled_export_and_weekly_paths_persist_and_surface_indicator_study(tmp_path, monkeypatch):
    from tools import export_learning_samples
    import praecursor.ml.published as pub

    db_path = tmp_path / "database" / "praecursor.db"
    db_path.parent.mkdir(parents=True)
    _seed_study_db(db_path, 6)

    monkeypatch.setattr(export_learning_samples, "ROOT", tmp_path)
    orig_pub = pub.published_samples
    monkeypatch.setattr(export_learning_samples, "published_samples", lambda _p: orig_pub(db_path))

    export_learning_samples.main()

    study_file = tmp_path / "reports/indicator_study.json"
    evidence_file = tmp_path / "reports/research_evidence.json"
    assert study_file.is_file()
    assert evidence_file.is_file()
    study = json.loads(study_file.read_text(encoding="utf-8"))
    evidence = json.loads(evidence_file.read_text(encoding="utf-8"))
    assert study["status"] == "insufficient_history"
    assert study["mature_sessions"] == 6
    assert evidence["indicator_study"]["mature_sessions"] == 6

    ov = overview(db_path, validation_dir=tmp_path / "reports")
    assert ov["research"]["indicator_study"]["mature_sessions"] == 6

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        weekly = build_weekly(conn, measurement_samples(conn), date(2026, 1, 15))
        text = format_weekly(weekly)
    assert weekly["indicator_study"]["mature_sessions"] == 6
    assert "Indicator study (indicator-study-v1, shadow): insufficient_history (6/40 mature verified-egp-v1 sessions)" in text
