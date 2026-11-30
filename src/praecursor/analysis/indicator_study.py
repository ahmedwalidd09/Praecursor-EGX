"""Bounded, maturity-purged indicator group comparison over saved eligible sessions.

All variants remain shadow-only; active OpportunityScorer weights are unchanged
until prospective held-out evidence establishes consistent after-cost advantage.
"""
from contextlib import closing
import json
from math import isfinite
from pathlib import Path
import sqlite3

from praecursor.analysis.outcomes import LABEL_VERSION
from praecursor.analysis.published_history import original_predictions
from praecursor.ml.published import eligible_features
from praecursor.ml.rolling import block_mean_interval
from praecursor.scoring.opportunity_score import OpportunityScorer

VERSION = "indicator-study-v1"
MIN_MATURE_SESSIONS = 40

CORE_GROUPED_COMPONENTS = frozenset({
    "EMA Alignment",
    "ADX",
    "RSI14 momentum",
    "MACD confirmation",
    "Momentum20",
    "Relative Volume20",
    "Breakout setup",
    "Volatility",
    "Turnover",
})

MICROSTRUCTURE_PROXY_COMPONENTS = frozenset({
    "Volume/Range Proxy",
    "Close-Range Volume Proxy",
    "Volume/Progress Proxy",
    "Overhead Range Proxy",
    "Daily Close Proxy",
    "Volume Absorption Proxy",
})

OVERLAPPING_OSCILLATOR_COMPONENTS = frozenset({
    "RSI Z-Score",
    "Williams %R",
    "StochRSI",
    "Fisher",
    "Mom20 Z-Score",
    "ROC10",
    "TSI",
})

POLICIES = {
    "actual-active-shortlist": (
        "Published pre-open top-five shortlist (saved candidate_rank 1-5)",
        "published_prediction",
        None,
    ),
    "existing-opportunity-v1": (
        "Reconstructed OpportunityScorer baseline (all daily OHLCV components)",
        "retrospective_component_reconstruction",
        lambda name: True,
    ),
    "core-grouped-v1": (
        "Representative 9-family daily OHLCV subset (shadow reconstruction)",
        "retrospective_component_reconstruction",
        lambda name: name in CORE_GROUPED_COMPONENTS,
    ),
    "drop-ohlcv-microstructure-proxies-v1": (
        "Baseline minus daily OHLCV microstructure proxies (shadow reconstruction)",
        "retrospective_component_reconstruction",
        lambda name: name not in MICROSTRUCTURE_PROXY_COMPONENTS,
    ),
    "drop-overlapping-oscillators-v1": (
        "Baseline minus duplicate oscillators/momentum transforms (shadow reconstruction)",
        "retrospective_component_reconstruction",
        lambda name: name not in OVERLAPPING_OSCILLATOR_COMPONENTS,
    ),
}


def indicator_inventory():
    """Return active OpportunityScorer components with honest daily-OHLCV measurement limits."""
    scorer = OpportunityScorer()
    sample = scorer._build_components("SAMPLE", 10.0, {})
    return [
        dict(name=c.name, max_score=c.max_score, daily_ohlcv_only=True,
             microstructure_proxy=c.name in MICROSTRUCTURE_PROXY_COMPONENTS,
             overlapping_oscillator=c.name in OVERLAPPING_OSCILLATOR_COMPONENTS)
        for c in sample
    ]


def _score_policy(components, predicate):
    kept = [c for c in components if predicate(c.name)]
    total = sum(c.score for c in kept)
    maximum = sum(c.max_score for c in kept)
    if maximum <= 0:
        return 0.0
    return max(0.0, min(100.0, (total / maximum) * 100.0))


def _evaluate_policy(rows_by_session, test_sessions, provenance, predicate):
    hits = []
    daily_complete = []
    selected_count = resolved_selected = 0
    for session in test_sessions:
        rows = rows_by_session[session]
        if predicate is None:
            ranked = sorted(
                (r for r in rows if r["candidate_rank"] in range(1, 6)),
                key=lambda r: r["candidate_rank"],
            )
        else:
            ranked = sorted(rows, key=lambda r: (-_score_policy(r["components"], predicate), r["symbol"]))[:5]
        selected_count += len(ranked)
        for r in ranked:
            if r["hit"] is not None:
                hits.append(r["hit"])
            if r["net_return"] is not None:
                resolved_selected += 1
        if (len(ranked) == 5
                and all(r["net_return"] is not None and r["hit"] is not None for r in ranked)
                and all(r["net_return"] is not None for r in rows)):
            pick_mean = sum(r["net_return"] for r in ranked) / 5.0
            uni_mean = sum(r["net_return"] for r in rows) / len(rows)
            daily_complete.append((pick_mean, uni_mean, pick_mean - uni_mean))

    mean_ret = sum(p for p, _, _ in daily_complete) / len(daily_complete) if daily_complete else None
    uni_ret = sum(u for _, u, _ in daily_complete) / len(daily_complete) if daily_complete else None
    excess = sum(e for _, _, e in daily_complete) / len(daily_complete) if daily_complete else None
    return dict(
        provenance=provenance,
        sessions=len(test_sessions),
        complete_sessions=len(daily_complete),
        selected=selected_count,
        resolved_selected=resolved_selected,
        execution_coverage=(resolved_selected / selected_count) if selected_count else None,
        precision_at_5=(sum(hits) / len(hits)) if hits else None,
        mean_net_return_pct=mean_ret,
        universe_mean_net_return_pct=uni_ret,
        excess_vs_universe_pct=excess,
        excess_95pct_interval=block_mean_interval([e for _, _, e in daily_complete]),
        adopted=False,
    )


def _evaluate_cohort(rows_by_session, min_sessions):
    mature_sessions = sorted(
        s for s, items in rows_by_session.items()
        if (sorted(it["candidate_rank"] for it in items if it["candidate_rank"] in range(1, 6)) == [1, 2, 3, 4, 5]
            and all(it["resolved_session"] and it["hit"] is not None and it["net_return"] is not None for it in items))
    )
    total_rows = sum(len(v) for v in rows_by_session.values())
    base = dict(
        eligible_sessions=len(rows_by_session),
        mature_sessions=len(mature_sessions),
        eligible_rows=total_rows,
        minimum_mature_sessions=min_sessions,
        policies={
            name: {"description": desc, "provenance": provenance, "adopted": False}
            for name, (desc, provenance, _) in POLICIES.items()
        },
    )
    if len(mature_sessions) < min_sessions:
        return dict(
            base,
            status="insufficient_history",
            reason=f"Only {len(mature_sessions)} mature eligible sessions; need at least {min_sessions} before held-out indicator comparison",
        )

    n = len(mature_sessions)
    fit_end = int(n * 0.6)
    tune_end = int(n * 0.8)
    fit_days = mature_sessions[:fit_end]
    tune_days = mature_sessions[fit_end:tune_end]
    test_days = mature_sessions[tune_end:]
    if not fit_days or not tune_days or len(test_days) < 5:
        return dict(
            base,
            status="insufficient_history",
            reason="Chronological splits too small before maturity purging",
        )

    purged_fit = [
        s for s in fit_days
        if all(it["resolved_session"] < tune_days[0] for it in rows_by_session[s])
    ]
    purged_tune = [
        s for s in tune_days
        if all(it["resolved_session"] < test_days[0] for it in rows_by_session[s])
    ]
    if not purged_fit or not purged_tune or len(test_days) < 5:
        return dict(
            base,
            status="insufficient_history",
            reason="Chronological splits too small after maturity purging",
        )

    policies = {
        name: dict(
            description=desc,
            **_evaluate_policy(rows_by_session, test_days, provenance, predicate),
        )
        for name, (desc, provenance, predicate) in POLICIES.items()
    }
    return dict(
        base,
        status="evaluated",
        reason="Shadow comparison only; active OpportunityScorer unchanged pending prospective review",
        splits=dict(
            fit_sessions=len(purged_fit),
            tune_sessions=len(purged_tune),
            test_sessions=len(test_days),
            test_start=test_days[0],
            test_end=test_days[-1],
        ),
        policies=policies,
    )


def run_indicator_study_conn(conn, *, min_sessions=MIN_MATURE_SESSIONS):
    """Evaluate predeclared indicator policies per selection-policy cohort on an open connection."""
    scorer = OpportunityScorer()
    cohorts = {}
    newest = None
    signal_cols = {r[1] for r in conn.execute("PRAGMA table_info(scanner_signals)")}
    rows_iter = original_predictions(conn) if {"generated_at", "feature_session"} <= signal_cols else ()
    for r in rows_iter:
        if eligible_features(r) is None:
            continue
        policy_name = (r["shortlist"] or {}).get("policy", "legacy-raw-units")
        values = json.loads(r["indicator_values_json"])
        comps = scorer._build_components(r["symbol"], r["latest_close"], values)
        hit = r["next_day_hit"] if r["label_version"] == LABEL_VERSION else None
        ret = (
            r["next_day_net_return"]
            if (r["label_version"] == LABEL_VERSION and r["next_day_net_return"] is not None and isfinite(r["next_day_net_return"]))
            else None
        )
        sess = r["feature_session"]
        if newest is None or sess >= newest[0]:
            newest = (sess, policy_name)
        cohorts.setdefault(policy_name, {}).setdefault(sess, []).append(dict(
            symbol=r["symbol"],
            session=sess,
            candidate_rank=r["candidate_rank"],
            resolved_session=r["resolved_session"],
            hit=hit,
            net_return=ret,
            components=comps,
        ))

    inventory_count = len(indicator_inventory())
    basis = "Equal-weighted complete eligible sessions (5 picks and complete universe); 25 bps next-open scenario"
    if not cohorts:
        return dict(
            version=VERSION,
            active_policy="actual-active-shortlist",
            active_selection_policy="verified-egp-v1",
            adopted_change=False,
            inventory_count=inventory_count,
            basis=basis,
            status="insufficient_history",
            eligible_sessions=0,
            mature_sessions=0,
            eligible_rows=0,
            minimum_mature_sessions=min_sessions,
            reason=f"Only 0 mature eligible sessions; need at least {min_sessions} before held-out indicator comparison",
            policies={name: {"description": desc, "provenance": prov, "adopted": False} for name, (desc, prov, _) in POLICIES.items()},
            by_selection_policy={},
        )

    by_selection_policy = {name: _evaluate_cohort(rows, min_sessions) for name, rows in sorted(cohorts.items())}
    active_sel = newest[1]
    active_cohort = by_selection_policy[active_sel]
    return dict(
        version=VERSION,
        active_policy="actual-active-shortlist",
        active_selection_policy=active_sel,
        adopted_change=False,
        inventory_count=inventory_count,
        basis=basis,
        **active_cohort,
        by_selection_policy=by_selection_policy,
    )


def run_indicator_study(database, *, min_sessions=MIN_MATURE_SESSIONS):
    """Evaluate predeclared indicator policies from a SQLite database path."""
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        return run_indicator_study_conn(conn, min_sessions=min_sessions)
