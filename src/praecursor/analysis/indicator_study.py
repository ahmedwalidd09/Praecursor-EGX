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
    "existing-opportunity-v1": ("Active OpportunityScorer baseline (all daily OHLCV components)", lambda name: True),
    "core-grouped-v1": ("Representative 9-family daily OHLCV subset (shadow)", lambda name: name in CORE_GROUPED_COMPONENTS),
    "drop-ohlcv-microstructure-proxies-v1": ("Baseline minus daily OHLCV order-flow/block-trade proxies (shadow)", lambda name: name not in MICROSTRUCTURE_PROXY_COMPONENTS),
    "drop-overlapping-oscillators-v1": ("Baseline minus duplicate oscillators/momentum transforms (shadow)", lambda name: name not in OVERLAPPING_OSCILLATOR_COMPONENTS),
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


def _evaluate_policy(rows_by_session, test_sessions, predicate):
    hits, returns, universe_returns, daily_excess = [], [], [], []
    selected_count = resolved_selected = 0
    for session in test_sessions:
        rows = rows_by_session[session]
        ranked = sorted(rows, key=lambda r: (-_score_policy(r["components"], predicate), r["symbol"]))[:5]
        selected_count += len(ranked)
        sess_returns = []
        for r in ranked:
            if r["hit"] is not None:
                hits.append(r["hit"])
            if r["net_return"] is not None:
                returns.append(r["net_return"])
                sess_returns.append(r["net_return"])
                resolved_selected += 1
        uni = [r["net_return"] for r in rows if r["net_return"] is not None]
        universe_returns.extend(uni)
        if len(sess_returns) == len(ranked) and ranked and len(uni) == len(rows):
            daily_excess.append(sum(sess_returns) / len(sess_returns) - sum(uni) / len(uni))
    mean_ret = sum(returns) / len(returns) if returns else None
    uni_ret = sum(universe_returns) / len(universe_returns) if universe_returns else None
    return dict(
        sessions=len(test_sessions),
        selected=selected_count,
        resolved_selected=resolved_selected,
        execution_coverage=(resolved_selected / selected_count) if selected_count else None,
        precision_at_5=(sum(hits) / len(hits)) if hits else None,
        mean_net_return_pct=mean_ret,
        universe_mean_net_return_pct=uni_ret,
        excess_vs_universe_pct=(mean_ret - uni_ret) if (mean_ret is not None and uni_ret is not None) else None,
        excess_95pct_interval=block_mean_interval(daily_excess),
        adopted=False,
    )


def run_indicator_study(database, *, min_sessions=MIN_MATURE_SESSIONS):
    """Evaluate predeclared indicator policies on maturity-purged chronological splits."""
    scorer = OpportunityScorer()
    rows_by_session = {}
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        for r in original_predictions(conn):
            if eligible_features(r) is None:
                continue
            values = json.loads(r["indicator_values_json"])
            comps = scorer._build_components(r["symbol"], r["latest_close"], values)
            hit = r["next_day_hit"] if r["label_version"] == LABEL_VERSION else None
            ret = r["next_day_net_return"] if (r["label_version"] == LABEL_VERSION and r["next_day_net_return"] is not None and isfinite(r["next_day_net_return"])) else None
            rows_by_session.setdefault(r["feature_session"], []).append(dict(
                symbol=r["symbol"],
                session=r["feature_session"],
                resolved_session=r["resolved_session"],
                hit=hit,
                net_return=ret,
                components=comps,
            ))

    mature_sessions = sorted(
        s for s, items in rows_by_session.items()
        if all(it["resolved_session"] and it["hit"] is not None and it["net_return"] is not None for it in items)
    )
    total_rows = sum(len(v) for v in rows_by_session.values())
    base = dict(
        active_policy="existing-opportunity-v1",
        adopted_change=False,
        eligible_sessions=len(rows_by_session),
        mature_sessions=len(mature_sessions),
        eligible_rows=total_rows,
        minimum_mature_sessions=min_sessions,
        inventory_count=len(indicator_inventory()),
        policies={name: {"description": desc, "adopted": False} for name, (desc, _) in POLICIES.items()},
    )
    if len(mature_sessions) < min_sessions:
        return dict(
            base,
            status="insufficient_history",
            reason=f"Only {len(mature_sessions)} mature eligible sessions; need at least {min_sessions} before held-out indicator comparison",
        )

    # Chronological 60/20/20 fit/tune/test split with maturity purging.
    n = len(mature_sessions)
    fit_end = int(n * 0.6)
    tune_end = int(n * 0.8)
    fit_days = mature_sessions[:fit_end]
    tune_days = mature_sessions[fit_end:tune_end]
    test_days = mature_sessions[tune_end:]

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

    policies = {}
    for name, (desc, predicate) in POLICIES.items():
        metrics = _evaluate_policy(rows_by_session, test_days, predicate)
        policies[name] = dict(description=desc, **metrics)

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
