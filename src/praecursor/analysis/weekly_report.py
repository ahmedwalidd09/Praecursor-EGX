"""Weekly frozen top-five evaluation; target touches never imply trade profitability."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

from praecursor.analysis.corporate_actions import scan_disclosure_candidates
from praecursor.analysis.maturity_gates import compute_maturity_gate_progress, count_ml_mature_sessions
from praecursor.analysis.outcomes import outcome_category, LABEL_VERSION
from praecursor.analysis.research import frozen_evidence
from praecursor.analysis.paper_portfolio import paper_summary
from praecursor.core.sessions import CAIRO, PUBLICATION_CUTOFF

SCHEMA = """CREATE TABLE IF NOT EXISTS weekly_reports (
 week_end TEXT PRIMARY KEY, created_at TEXT, protocol_hash TEXT, payload TEXT,
 delivery_status TEXT NOT NULL DEFAULT 'pending');"""
PROTOCOL = dict(version="weekly-2", label_version=LABEL_VERSION, shortlist=5,
    cost_bps=25, stress_additional_bps=50, baseline="matched eligible published universe",
    aggregation="five eligible picks and complete matched-universe outcomes; mean selection return, not portfolio return",
    unresolved="excluded from paired performance, always counted separately")


def completed_week(now=None):
    local = (now or datetime.now(timezone.utc)).astimezone(CAIRO)
    today = local.date()
    if local.time() < PUBLICATION_CUTOFF:
        today -= timedelta(days=1)
    return today-timedelta(days=(today.weekday()-3)%7)


def _load_validation(validation, validation_dir):
    if validation is not None:
        return validation
    if validation_dir is None:
        return None
    base = Path(validation_dir)
    loaded = {}
    for horizon in ("next_day", "swing"):
        path = base / f"{horizon}_validation.json"
        if path.is_file():
            loaded[horizon] = json.loads(path.read_text(encoding="utf-8"))
    return loaded or None


def shortlist_diagnostics(picks):
    """Only compare frozen picks with recorded prior-session or matched price evidence."""
    result = {"distinct": int(picks.symbol.nunique())}
    if "repeat" in picks:
        known = picks["repeat"].dropna()
        result.update(repeats=int(known.eq(True).sum()), comparable=len(known))
    if "source_status" in picks:
        sources = picks["source_status"].dropna().astype(str)
        result.update(single_source=int(sources.str.startswith("Single source").sum()))
    if {"target_distance_pct", "observed_high_pct"} <= set(picks.columns):
        paired = picks[picks.next_day_target_hit.isin([0, 1])].dropna(
            subset=["target_distance_pct", "observed_high_pct"])
        if not paired.empty:
            result.update(paired=len(paired), median_target_pct=float(paired.target_distance_pct.median()),
                          median_high_pct=float(paired.observed_high_pct.median()))
    return result


def build_weekly(conn, frame, end, now=None, *, validation=None, validation_dir=None, manifest_path=None):
    now = now or datetime.now(timezone.utc)
    start = end-timedelta(days=4)
    week = frame[frame.session.between(start.isoformat(),end.isoformat())]
    picks = week[week.candidate_rank.between(1,5)].sort_values(["session", "candidate_rank"])
    categories = Counter(outcome_category(r.next_day_status,r.next_day_net_return_pct) for r in picks.itertuples())
    rows = [dict(symbol=r.symbol, session=r.session, rank=int(r.candidate_rank),
        target="hit" if r.next_day_target_hit==1 else "miss" if r.next_day_target_hit==0 else "unresolved",
        trade=outcome_category(r.next_day_status,r.next_day_net_return_pct), status=r.next_day_status,
        net_return_pct=float(r.next_day_net_return_pct) if r.next_day_net_return_pct==r.next_day_net_return_pct and r.next_day_net_return_pct is not None else None)
        for r in picks.itertuples()]
    paper = paper_summary(conn)
    curve = [d for d in paper["curve"] if start.isoformat()<=d["session"]<=end.isoformat()]
    audit = conn.execute("SELECT payload FROM quality_audits ORDER BY checked_at DESC LIMIT 1").fetchone()
    quality = json.loads(audit[0]) if audit else {}
    experiments = []
    from praecursor.analysis.disclosure_study import disclosure_study_summary
    from praecursor.analysis.adaptive_levels import adaptive_summary
    from praecursor.analysis.indicator_study import run_indicator_study_conn
    disclosure = disclosure_study_summary(conn)
    adaptive = adaptive_summary(conn)
    indicator_study = run_indicator_study_conn(conn)
    cumulative_evidence = frozen_evidence(frame)
    has_shadow_table = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE name='shadow_experiments'").fetchone())
    if has_shadow_table:
        experiments = [dict(name=r["name"],status=r["status"],
            resolved_sessions=conn.execute("SELECT count(*) FROM shadow_sessions WHERE name=? AND result IS NOT NULL",(r["name"],)).fetchone()[0])
            for r in conn.execute("SELECT name,status FROM shadow_experiments ORDER BY registered_at")]
    validation_payload = _load_validation(validation, validation_dir)
    ml_counts = count_ml_mature_sessions(conn)
    maturity_gates = compute_maturity_gate_progress(
        anchor_session=end.isoformat(),
        indicator_study=indicator_study,
        performance=cumulative_evidence,
        shadow_experiments=experiments if has_shadow_table else None,
        adaptive_levels=adaptive,
        disclosure_study=disclosure,
        validation=validation_payload,
        ml_mature_sessions=ml_counts,
    )
    ca_scan = scan_disclosure_candidates(conn, manifest_path=manifest_path, include_recorded=False, limit=10)
    corporate_action_candidates = {
        "table_present": ca_scan["table_present"],
        "scanned_disclosures": ca_scan["scanned_disclosures"],
        "candidate_count": ca_scan["candidate_count"],
        "unresolved_count": ca_scan["unresolved_count"],
        "pending_count": ca_scan["pending_count"],
        "already_in_manifest_count": ca_scan["already_in_manifest_count"],
        "auto_applied": False,
        "items": [
            {
                key: item.get(key)
                for key in (
                    "event_id",
                    "published_date",
                    "symbol",
                    "action_type",
                    "status",
                    "review_required",
                    "reason",
                    "extracted_ratio_text",
                    "extracted_effective_session",
                    "matched_snippet",
                    "source_url",
                )
            }
            for item in ca_scan["candidates"]
        ],
    }
    return dict(week_start=start.isoformat(),week_end=end.isoformat(),created_at=now.isoformat(),
        protocol=PROTOCOL, predictions=len(rows), sessions=int(picks.session.nunique()),
        shortlist_diagnostics=shortlist_diagnostics(picks),
        target_hits=sum(r["target"]=="hit" for r in rows),target_misses=sum(r["target"]=="miss" for r in rows),
        categories={key:categories[key] for key in ("profitable","loss","breakeven","not_filled","ambiguous","unresolved")},
        performance=frozen_evidence(week), cumulative_evidence=cumulative_evidence,
        paper=dict(weekly_pnl_egp=sum(d["pnl"] for d in curve),resolved_weekly_sessions=len(curve),
                   equity=paper["equity"],max_drawdown_pct=paper["max_drawdown_pct"],
                   pending_sessions=paper.get("pending_sessions",0),basis="Hypothetical daily-bar fills; cumulative drawdown"),
        data_quality={key:quality.get(key) for key in ("checked_at","expected_session","coverage_pct","market_wide_data_gap","stale_or_missing","conflicting_or_invalid","unknown_or_conflicting_currency","review_queue","calendar_status")},
        predictions_detail=rows, experiments=experiments, disclosure_study=disclosure, adaptive_levels=adaptive,
        indicator_study=indicator_study, maturity_gates=maturity_gates,
        corporate_action_candidates=corporate_action_candidates,
        definitions="Hit/miss = target touched/not touched. Trade profit is net of assumed costs. Ambiguous barrier order is separate; its return is a conservative stop-first scenario. Unfilled is cash; unresolved is not a loss.")


def freeze_weekly(conn, frame, end, now=None, *, validation=None, validation_dir=None, manifest_path=None):
    conn.executescript(SCHEMA)
    existing = conn.execute("SELECT payload FROM weekly_reports WHERE week_end=?",(end.isoformat(),)).fetchone()
    if existing:
        return json.loads(existing[0])
    report = build_weekly(conn,frame,end,now,validation=validation,validation_dir=validation_dir,manifest_path=manifest_path)
    digest = hashlib.sha256(json.dumps(PROTOCOL,sort_keys=True).encode()).hexdigest()[:16]
    report["protocol_hash"] = digest
    conn.execute("INSERT INTO weekly_reports(week_end,created_at,protocol_hash,payload) VALUES (?,?,?,?)",
                 (end.isoformat(),report["created_at"],digest,json.dumps(report,allow_nan=False)))
    conn.commit()
    return report


def format_weekly(report):
    def pct(value):
        return "unavailable" if value is None else f"{value:+.2f}%"
    perf, cat, paper, quality = (report[k] for k in ("performance","categories","paper","data_quality"))
    interval = report["cumulative_evidence"]["excess_95pct_interval"]
    uncertainty = f"{pct(interval[0])} to {pct(interval[1])}" if interval else "insufficient sessions for an interval"
    lines = [f"Praecursor weekly review | {report['week_start']} to {report['week_end']}",
        f"Original top five: {report['predictions']} predictions across {report['sessions']} sessions.",
        f"Target touches: {report['target_hits']} hits / {report['target_misses']} misses.",
        "Trade scenarios: " + ", ".join(f"{n} {key.replace('_',' ')}" for key,n in cat.items())+".",
        f"Paired complete sessions: {perf['sessions']}. Mean net selection return: {pct(perf['mean_net_return_pct'])}.",
        f"Matched universe: {pct(perf['universe_mean_net_return_pct'])}; higher-cost selections: {pct(perf['stressed_net_return_pct'])}.",
        f"Cumulative excess 95% interval: {uncertainty}.",
        f"Paper P&L this week: EGP {paper['weekly_pnl_egp']:.2f}; lifetime drawdown: {pct(paper['max_drawdown_pct'])}; pending sessions: {paper['pending_sessions']}.",
        f"Latest data audit ({quality.get('expected_session')}): {quality.get('coverage_pct',0) or 0:.1f}% current; {len(quality.get('stale_or_missing') or [])} stale/missing; {len(quality.get('conflicting_or_invalid') or [])} invalid/conflicting; {len(quality.get('unknown_or_conflicting_currency') or [])} currency gaps.",
        report["definitions"],
        "Benchmark is the eligible published universe, not EGX30. Public holiday/corporate-action coverage is incomplete; uncertainty remains flagged.",
        f"Frozen evaluation protocol: {report.get('protocol_hash','preview')}. No actual trades."]
    if stats := report.get("shortlist_diagnostics"):
        summary = [f"{stats['distinct']} distinct symbols"]
        if stats.get("comparable"):
            summary.append(f"{stats['repeats']}/{stats['comparable']} repeated from the prior session")
        if stats.get("single_source"):
            summary.append(f"{stats['single_source']} single-source setups")
        if stats.get("paired"):
            summary.append(f"median target {pct(stats['median_target_pct'])} vs observed high "
                           f"{pct(stats['median_high_pct'])} relative to reference ({stats['paired']} paired)")
        lines.insert(2, ". ".join(summary) + ".")
    for experiment in report.get("experiments",[]):
        lines.append(f"Trial {experiment['name']}: {experiment['status']}; {experiment['resolved_sessions']}/60 resolved sessions.")
    if study := report.get("disclosure_study"):
        lines.append(f"Disclosure study (partial feed): {study['resolved']}/{study['pairs']} pairs resolved. "
                     f"Mean excess {pct(study.get('mean_excess_pct'))}, stressed {pct(study.get('stressed_excess_pct'))}. "
                     f"Feed stale or unavailable for {study.get('coverage', {}).get('feed_unavailable_or_stale', 0)}"
                     f"/{study['sessions']} recorded sessions.")
    horizons = report.get("adaptive_levels", {}).get("horizons", [])
    if horizons:
        lines.append("Adaptive levels (shadow): " + ", ".join(
            f"{h['horizon']}-session {h['paired_sessions']}/{h['recorded_sessions']} cohorts resolved"
            for h in horizons) + ".")
    if ind := report.get("indicator_study"):
        lines.append(
            f"Indicator study ({ind.get('version', 'indicator-study-v1')}, shadow): "
            f"{ind.get('status')} ({ind.get('mature_sessions', 0)}/{ind.get('minimum_mature_sessions', 40)} "
            f"mature {ind.get('active_selection_policy', '')} sessions); active weights unchanged."
        )
    if (mg := report.get("maturity_gates")) and isinstance(mg, dict) and mg.get("gates"):
        anchor_txt = mg.get("anchor_session") or "unresolved"
        cal_txt = mg.get("calendar_verified_through") or "unresolved"
        gate_lines = [
            f"Maturity gates (anchor {anchor_txt}; calendar projection assumes 1 session/EGX trading day, closures verified through {cal_txt}):"
        ]
        any_beyond = False
        for g in mg["gates"]:
            if not isinstance(g, dict):
                continue
            cur = g.get("current")
            thr = g.get("threshold")
            prog = f"{cur}/{thr}" if cur is not None else f"unresolved/{thr}"
            if g.get("secondary_threshold") is not None:
                sec_cur = g.get("secondary_current")
                prog = f"{prog} (+{sec_cur if sec_cur is not None else 'unresolved'}/{g['secondary_threshold']} splits)"
            rem = g.get("remaining_sessions")
            rem_txt = "unresolved" if rem is None else (f"{rem} left" if rem > 0 else "0 left")
            if g.get("projection_status") == "unlocked":
                unlock_txt = "unlocked"
            elif g.get("earliest_unlock_date"):
                star = "*" if g.get("exceeds_verified_calendar") else ""
                if star:
                    any_beyond = True
                unlock_txt = f"earliest >= {g['earliest_unlock_date']}{star}"
            else:
                unlock_txt = "unlock unresolved"
            gate_lines.append(f"- {g.get('label', g.get('id'))}: {prog} ({g.get('status', 'unresolved')}, {rem_txt}, {unlock_txt})")
        if any_beyond:
            gate_lines.append("*Extends beyond verified market closures; unannounced holidays may shift unlock.")
        lines.append("\n".join(gate_lines))
    if isinstance(ca := report.get("corporate_action_candidates"), dict):
        if not ca.get("table_present"):
            lines.append("Corporate action candidates (unverified, review-only): disclosure archive unavailable.")
        else:
            pending = int(ca.get("pending_count") or 0)
            if pending == 0:
                lines.append(
                    f"Corporate action candidates (unverified, review-only): 0 pending "
                    f"({ca.get('scanned_disclosures', 0)} disclosures scanned; none auto-applied)."
                )
            else:
                ca_lines = [
                    f"Corporate action candidates (unverified, review-only; never auto-applied): "
                    f"{ca.get('candidate_count', 0)} candidate, {ca.get('unresolved_count', 0)} unresolved ({pending} pending):"
                ]
                for item in (ca.get("items") or [])[:5]:
                    if not isinstance(item, dict):
                        continue
                    sym = item.get("symbol") or "UNRESOLVED_SYMBOL"
                    line = (
                        f"- [{item.get('status', 'unresolved')}] {sym} | {item.get('action_type', 'unknown')} | "
                        f"{item.get('published_date') or 'unknown-date'} | {item.get('event_id', '')} | "
                        f"{item.get('reason', '')}"
                    )
                    if item.get("extracted_effective_session"):
                        line += f" | ex {item['extracted_effective_session']}"
                    ca_lines.append(line)
                if pending > 5:
                    ca_lines.append(
                        f"- ... +{pending - 5} more (run: python tools/manage_corporate_actions.py scan-disclosures)"
                    )
                lines.append("\n".join(ca_lines))
    return "\n\n".join(lines)
