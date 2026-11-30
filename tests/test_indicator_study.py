from datetime import date, timedelta
import json
import sqlite3

from praecursor.analysis.indicator_study import indicator_inventory, run_indicator_study
from praecursor.analysis.outcomes import LABEL_VERSION
from praecursor.analysis.verified_history import SCHEMA as VERIFIED_SCHEMA
from praecursor.ml.features import FEATURES, FEATURE_VERSION
from praecursor.scoring.opportunity_score import OpportunityScorer
from praecursor.storage.price_cache import PriceCache
from praecursor.storage.signal_history import SignalHistoryStore
from helpers import build_stock


def test_user_facing_components_use_honest_daily_ohlcv_names_and_keep_serialized_keys():
    stock = build_stock(symbol="COMI", days=260, daily_change=0.15, volume_step=50)
    score = OpportunityScorer().score(stock)

    # Serialized keys expected by ML/features and historical payloads remain intact.
    for key in ("OrderFlowImbalance", "RecentBlockTrade", "DistributionExhaustion",
                "LiquidityVacuumScore", "ClosingAggression", "VSA_Absorption"):
        assert key in score.indicator_values

    names = [c.name for c in score.components]
    reasons = " ".join(c.reason for c in score.components).lower()
    assert "Order Flow" not in names
    assert "Liq Vacuum" not in names
    assert "Close-Range Volume Proxy" in names
    assert "Overhead Range Proxy" in names
    assert "institutional" not in reasons
    assert "buying pressure" not in reasons
    assert len(FEATURES) == 35
    assert len(indicator_inventory()) == len(score.components)


def _seed_study_db(path, sessions_count):
    SignalHistoryStore(path)
    PriceCache(path)
    start = date(2026, 1, 4)
    # Build weekday trading sessions (Sun-Thu).
    sessions = []
    cur = start
    while len(sessions) < sessions_count + 2:
        if cur.weekday() in (6, 0, 1, 2, 3):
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
    with sqlite3.connect(path) as conn:
        conn.executescript(VERIFIED_SCHEMA)
        for idx in range(sessions_count):
            feat = sessions[idx]
            target = sessions[idx + 1]
            run_id = idx + 1
            gen_at = f"{feat.isoformat()}T18:30:00+00:00"
            conn.execute(
                "INSERT INTO scanner_runs (id,generated_at,source_name,symbols,success_count,error_count) "
                "VALUES (?,?,'tradingview','[]',8,0)",
                (run_id, gen_at),
            )
            for s_idx in range(8):
                sym = f"SYM{s_idx}"
                vals = dict(base_values, RSI14=55.0 + s_idx)
                shortlist = json.dumps({"policy": "verified-egp-v1", "as_of": gen_at, "status": "verified", "currency": "EGP", "exclusion": None})
                conn.execute(
                    """INSERT INTO scanner_signals
                       (run_id,generated_at,rank,candidate_rank,symbol,company,opportunity_score,
                        final_predictor_score,predictor_label,latest_close,consensus_confidence,
                        data_quality_score,feature_session,feature_version,next_day_target,
                        next_day_stop_loss,indicator_values_json,shortlist_json)
                       VALUES (?,?,?, ?,?,?,?, ?,?,?,?, ?,?,?,?, ?,?,?)""",
                    (run_id, gen_at, s_idx + 1, s_idx + 1 if s_idx < 5 else None, sym, sym,
                     70.0 + s_idx, 70.0 + s_idx, "Watch", 10.0, 100.0, 100.0,
                     feat.isoformat(), FEATURE_VERSION, 10.8, 9.6, json.dumps(vals), shortlist),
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


def test_indicator_study_respects_insufficient_history_and_maturity_purged_splits(tmp_path):
    small_db = tmp_path / "small.db"
    _seed_study_db(small_db, 12)
    small = run_indicator_study(small_db, min_sessions=40)
    assert small["status"] == "insufficient_history"
    assert small["mature_sessions"] == 12
    assert small["adopted_change"] is False

    large_db = tmp_path / "large.db"
    _seed_study_db(large_db, 45)
    res = run_indicator_study(large_db, min_sessions=40)
    assert res["status"] == "evaluated"
    assert res["adopted_change"] is False
    assert set(res["policies"]) == {
        "existing-opportunity-v1",
        "core-grouped-v1",
        "drop-ohlcv-microstructure-proxies-v1",
        "drop-overlapping-oscillators-v1",
    }
    for policy in res["policies"].values():
        assert policy["adopted"] is False
        assert policy["execution_coverage"] == 1.0
        assert policy["sessions"] == res["splits"]["test_sessions"]
