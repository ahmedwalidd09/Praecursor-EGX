"""Pure maturity and promotion gate progress calculations across shadow and ML pipelines."""
from datetime import date

from praecursor.analysis.published_history import original_predictions
from praecursor.core.sessions import (
    add_sessions,
    load_market_closure_metadata,
    load_market_closures,
)
from praecursor.ml.published import eligible_features

MATURITY_GATES_VERSION = "maturity-gates-v1"

INDICATOR_STUDY_MIN_SESSIONS = 40
PROSPECTIVE_PAIRED_MIN_SESSIONS = 60
DISCLOSURE_MIN_PAIRS = 60
ML_CHALLENGER_MIN_SESSIONS = 140
ML_CHALLENGER_REQUIRED_SPLITS = 3

_REQUIRED_SIGNAL_COLS = frozenset({
    "generated_at",
    "feature_version",
    "indicator_values_json",
    "opportunity_score",
})


def _nonneg_int(value) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _parse_iso_date(value) -> date | None:
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def count_ml_mature_sessions(conn) -> dict[str, int | None]:
    """Count eligible published sessions and ML maturity-adjusted counts from SQLite."""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "scanner_signals" not in tables:
        return {"eligible_sessions": None, "next_day": None, "swing": None}
    cols = {r[1] for r in conn.execute("PRAGMA table_info(scanner_signals)")}
    if not _REQUIRED_SIGNAL_COLS.issubset(cols):
        return {"eligible_sessions": None, "next_day": None, "swing": None}
    sessions: set[str] = set()
    for row in original_predictions(conn):
        if eligible_features(row) is not None and row.get("feature_session"):
            sessions.add(str(row["feature_session"]))
    eligible = len(sessions)
    return {
        "eligible_sessions": eligible,
        "next_day": max(0, eligible - 1),
        "swing": max(0, eligible - 20),
    }


def _project_unlock(
    remaining: int | None,
    status: str,
    *,
    anchor: date | None,
    active_closures: frozenset[str],
    cal_verified: str | None,
    note_prefix: str,
) -> tuple[str | None, str, bool, str]:
    if remaining is None or status == "unresolved":
        return (None, "unresolved", False, "Unresolved — missing saved counts or anchor session")
    if remaining == 0 and status == "met":
        return (None, "unlocked", False, "Threshold met on saved records")
    if remaining == 0 and status == "blocked":
        return (
            None,
            "blocked",
            False,
            f"{note_prefix}; session floor met, awaiting secondary gate criteria",
        )
    if anchor is None:
        return (None, "unresolved", False, "Unresolved — missing anchor session date for calendar projection")
    projected = add_sessions(anchor, remaining, closures=active_closures).isoformat()
    exceeds = bool(cal_verified and projected > cal_verified)
    suffix = f"; extends beyond verified closures ({cal_verified})" if exceeds else ""
    return (projected, "projected", exceeds, f"{note_prefix}{suffix}")


def _gate_record(
    *,
    gate_id: str,
    label: str,
    tier: str,
    unit: str,
    current: int | None,
    threshold: int,
    status: str,
    anchor: date | None,
    active_closures: frozenset[str],
    cal_verified: str | None,
    note_prefix: str,
    policy_or_scope: str | None = None,
    secondary_current: int | None = None,
    secondary_threshold: int | None = None,
    secondary_unit: str | None = None,
    secondary_passed: bool | None = None,
    force_zero_remaining: bool = False,
) -> dict:
    if current is None or status == "unresolved":
        remaining: int | None = None
    elif force_zero_remaining:
        remaining = 0
    else:
        remaining = max(0, threshold - current)

    earliest, proj_status, exceeds, proj_note = _project_unlock(
        remaining,
        status,
        anchor=anchor,
        active_closures=active_closures,
        cal_verified=cal_verified,
        note_prefix=note_prefix,
    )
    return {
        "id": gate_id,
        "label": label,
        "tier": tier,
        "unit": unit,
        "current": current,
        "threshold": threshold,
        "remaining_sessions": remaining,
        "secondary_current": secondary_current,
        "secondary_threshold": secondary_threshold,
        "secondary_unit": secondary_unit,
        "secondary_passed": secondary_passed,
        "status": status,
        "projection_status": proj_status,
        "earliest_unlock_date": earliest,
        "exceeds_verified_calendar": exceeds,
        "policy_or_scope": policy_or_scope,
        "projection_note": proj_note,
    }


def compute_maturity_gate_progress(
    *,
    anchor_session: str | date | None,
    indicator_study: dict | None = None,
    performance: dict | None = None,
    shadow_experiments: list[dict] | None = None,
    adaptive_levels: dict | None = None,
    disclosure_study: dict | None = None,
    validation: dict | None = None,
    ml_mature_sessions: dict | None = None,
    closures: frozenset[str] | None = None,
    closure_metadata: dict | None = None,
) -> dict:
    """Compute progress and EGX calendar projections for the 40 / 60 / 140 maturity gates."""
    del performance  # Reserved for caller symmetry; prospective gates use dedicated study records.
    anchor_date = _parse_iso_date(anchor_session)
    active_closures = load_market_closures() if closures is None else closures
    cal_meta = load_market_closure_metadata() if closure_metadata is None else closure_metadata
    cal_verified = cal_meta.get("verified_through") if isinstance(cal_meta, dict) else None

    gates: list[dict] = []

    # 1. 40 mature sessions — indicator-study-v1 holdout
    ind_thr = INDICATOR_STUDY_MIN_SESSIONS
    ind_cur: int | None = None
    ind_scope: str | None = None
    ind_status = "unresolved"
    if isinstance(indicator_study, dict):
        ind_thr = _nonneg_int(indicator_study.get("minimum_mature_sessions")) or INDICATOR_STUDY_MIN_SESSIONS
        ind_cur = _nonneg_int(indicator_study.get("mature_sessions"))
        ind_scope = indicator_study.get("active_selection_policy")
        if ind_cur is not None:
            if ind_cur < ind_thr:
                ind_status = "accumulating"
            elif indicator_study.get("status") == "insufficient_history":
                ind_status = "blocked"
            else:
                ind_status = "met"
    gates.append(_gate_record(
        gate_id="indicator_study_holdout",
        label="Indicator Study Holdout (indicator-study-v1)",
        tier="40-session holdout",
        unit="mature sessions",
        current=ind_cur,
        threshold=ind_thr,
        status=ind_status,
        anchor=anchor_date,
        active_closures=active_closures,
        cal_verified=cal_verified,
        note_prefix="Calendar projection (1 mature session/EGX trading day)",
        policy_or_scope=ind_scope,
    ))

    # 2. 60 resolved prospective sessions — sequential filter shadow trials
    flt_cur: int | None = None
    flt_scope: str | None = None
    flt_status = "unresolved"
    flt_note = "Calendar projection (1 resolved prospective session/EGX trading day; sequential trials)"
    flt_force_zero = False
    if isinstance(shadow_experiments, list):
        if len(shadow_experiments) == 0:
            flt_cur = 0
            flt_status = "accumulating"
            flt_scope = "no active trial registered"
            flt_note = (
                "No filter trial currently collecting; earliest projection assumes "
                "registration next trading day (1/day)"
            )
        else:
            active = next(
                (t for t in shadow_experiments if isinstance(t, dict) and t.get("status") == "collecting"),
                shadow_experiments[-1],
            )
            if isinstance(active, dict):
                flt_cur = _nonneg_int(active.get("resolved_sessions"))
                t_name = str(active.get("name") or "trial")
                t_state = str(active.get("status") or "")
                flt_scope = f"{t_name} ({t_state}, {len(shadow_experiments)} registered)"
                if flt_cur is not None:
                    if t_state in ("approved", "rejected") and flt_cur >= PROSPECTIVE_PAIRED_MIN_SESSIONS:
                        flt_status = "met"
                        flt_force_zero = True
                    elif flt_cur >= PROSPECTIVE_PAIRED_MIN_SESSIONS:
                        flt_status = "met"
                    else:
                        flt_status = "accumulating"
    gates.append(_gate_record(
        gate_id="filter_shadow_trials",
        label="Sequential Filter Trials (shadow)",
        tier="60-session prospective",
        unit="resolved prospective sessions",
        current=flt_cur,
        threshold=PROSPECTIVE_PAIRED_MIN_SESSIONS,
        status=flt_status,
        anchor=anchor_date,
        active_closures=active_closures,
        cal_verified=cal_verified,
        note_prefix=flt_note,
        policy_or_scope=flt_scope,
        force_zero_remaining=flt_force_zero,
    ))

    # 3. 60 resolved paired sessions — adaptive levels shadow study
    adp_cur: int | None = None
    adp_scope: str | None = None
    adp_status = "unresolved"
    horizons = adaptive_levels.get("horizons") if isinstance(adaptive_levels, dict) else None
    if isinstance(horizons, list):
        h1 = next((h for h in horizons if isinstance(h, dict) and h.get("horizon") == 1), None)
        h20 = next((h for h in horizons if isinstance(h, dict) and h.get("horizon") == 20), None)
        if isinstance(h1, dict):
            adp_cur = _nonneg_int(h1.get("paired_sessions"))
            h20_paired = _nonneg_int(h20.get("paired_sessions")) if isinstance(h20, dict) else None
            h1_await = _nonneg_int(h1.get("awaiting_resolution"))
            await_txt = str(h1_await) if h1_await is not None else "—"
            h20_txt = str(h20_paired) if h20_paired is not None else "—"
            adp_scope = f"1d paired (awaiting {await_txt}; 20d paired {h20_txt}/60)"
            if adp_cur is not None:
                adp_status = "met" if adp_cur >= PROSPECTIVE_PAIRED_MIN_SESSIONS else "accumulating"
    gates.append(_gate_record(
        gate_id="adaptive_levels_shadow",
        label="Adaptive Levels (structure-excursion-shadow-1)",
        tier="60-session prospective",
        unit="resolved paired sessions",
        current=adp_cur,
        threshold=PROSPECTIVE_PAIRED_MIN_SESSIONS,
        status=adp_status,
        anchor=anchor_date,
        active_closures=active_closures,
        cal_verified=cal_verified,
        note_prefix="Calendar projection (1 resolved 1d paired session/EGX trading day; shadow only)",
        policy_or_scope=adp_scope,
    ))

    # 4. 60 resolved matched pairs — disclosure event study
    disc_thr = DISCLOSURE_MIN_PAIRS
    disc_cur: int | None = None
    disc_scope: str | None = None
    disc_status = "unresolved"
    if isinstance(disclosure_study, dict) and "resolved" in disclosure_study:
        missing_table = (
            "minimum_pairs" not in disclosure_study
            and "coverage" not in disclosure_study
            and disclosure_study.get("sessions") == 0
        )
        if not missing_table:
            disc_thr = _nonneg_int(disclosure_study.get("minimum_pairs")) or DISCLOSURE_MIN_PAIRS
            disc_cur = _nonneg_int(disclosure_study.get("resolved"))
            pairs_total = _nonneg_int(disclosure_study.get("pairs"))
            pairs_txt = str(pairs_total) if pairs_total is not None else "—"
            disc_scope = f"pairs recorded {pairs_txt} (event-driven)"
            if disc_cur is not None:
                disc_status = "met" if disc_cur >= disc_thr else "accumulating"
    gates.append(_gate_record(
        gate_id="disclosure_study",
        label="Disclosure Event Study (consolidated-results-1)",
        tier="60-session prospective",
        unit="resolved matched pairs",
        current=disc_cur,
        threshold=disc_thr,
        status=disc_status,
        anchor=anchor_date,
        active_closures=active_closures,
        cal_verified=cal_verified,
        note_prefix="Lower bound (event-driven: <=1 matched pair/trading day; calendar projection assumes 1/day)",
        policy_or_scope=disc_scope,
    ))

    # 5. 140 mature sessions + 3 rolling splits — ML challenger promotion (next_day)
    nd_val = validation.get("next_day") if isinstance(validation, dict) else None
    ml_cur = _nonneg_int(ml_mature_sessions.get("next_day")) if isinstance(ml_mature_sessions, dict) else None
    if ml_cur is None and isinstance(nd_val, dict):
        ml_cur = _nonneg_int(nd_val.get("mature_sessions"))
    swing_mature = _nonneg_int(ml_mature_sessions.get("swing")) if isinstance(ml_mature_sessions, dict) else None

    rolling = nd_val.get("rolling_validation") if isinstance(nd_val, dict) else None
    sec_cur: int | None = None
    sec_passed: bool | None = None
    rolling_status: str | None = None
    if isinstance(rolling, dict):
        folds = rolling.get("folds")
        rolling_status = rolling.get("status")
        if isinstance(folds, list):
            sec_cur = len(folds)
        elif rolling_status in ("not_run", "insufficient_history"):
            sec_cur = 0
        if isinstance(rolling.get("passed"), bool):
            sec_passed = rolling["passed"]

    ml_scope = f"next_day (swing {swing_mature}/140)" if swing_mature is not None else "next_day"
    if rolling_status:
        ml_scope = f"{ml_scope} · rolling: {rolling_status}"

    if ml_cur is None:
        ml_status = "unresolved"
    elif ml_cur < ML_CHALLENGER_MIN_SESSIONS:
        ml_status = "accumulating"
    elif sec_passed is True and (sec_cur or 0) >= ML_CHALLENGER_REQUIRED_SPLITS:
        ml_status = "met"
    else:
        ml_status = "blocked"

    gates.append(_gate_record(
        gate_id="ml_challenger_promotion",
        label="ML Challenger Promotion (Next-Day)",
        tier="140-session + 3 splits",
        unit="mature sessions",
        current=ml_cur,
        threshold=ML_CHALLENGER_MIN_SESSIONS,
        status=ml_status,
        anchor=anchor_date,
        active_closures=active_closures,
        cal_verified=cal_verified,
        note_prefix="Calendar projection (1 mature next-day session/EGX trading day; also requires 3 passing rolling splits)",
        policy_or_scope=ml_scope,
        secondary_current=sec_cur,
        secondary_threshold=ML_CHALLENGER_REQUIRED_SPLITS,
        secondary_unit="rolling splits",
        secondary_passed=sec_passed,
    ))

    return {
        "version": MATURITY_GATES_VERSION,
        "anchor_session": anchor_date.isoformat() if anchor_date else None,
        "calendar_verified_through": cal_verified,
        "projection_basis": (
            "Calendar projection assumes 1 mature/resolved EGX session per Sun-Thu trading day "
            "(excluding verified closures in config/market_closures.json); unannounced future "
            "holidays, data gaps, or event-driven studies can delay actual unlock."
        ),
        "gates": gates,
    }
