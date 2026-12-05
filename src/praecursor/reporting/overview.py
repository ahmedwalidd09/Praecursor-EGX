"""Read-only dashboard view of saved signals and versioned validation evidence."""
from pathlib import Path
from contextlib import closing
import json
import math
import sqlite3
from praecursor.storage.database import DATABASE
from praecursor.ml.features import FEATURE_VERSION
from praecursor.core.sessions import completed_session, next_session
from datetime import date
from praecursor.reporting.prediction_history import prediction_history
from praecursor.analysis.paper_portfolio import paper_summary
from praecursor.collectors.egx_disclosures import disclosure_summary
from praecursor.analysis.maturity_gates import compute_maturity_gate_progress, count_ml_mature_sessions
from praecursor.analysis.research import research_summary

ROOT=Path(__file__).resolve().parents[3]


def clean(value):
    """Represent unavailable numeric measurements as JSON null."""
    if isinstance(value,float) and not math.isfinite(value): return None
    if isinstance(value,dict): return {k:clean(v) for k,v in value.items()}
    if isinstance(value,list): return [clean(v) for v in value]
    return value


def overview(database=DATABASE, *, run_id=None, validation_dir=ROOT / "reports", include_private=True, immutable=False):
    result=dict(signals=[],scan=None,price_session=None,expected_session=completed_session().isoformat(),
                outcomes={},validation={},model_status="Technical scoring",stale=True,history=[],paper={},disclosures={},research={})
    for horizon in ("next_day","swing"):
        path=Path(validation_dir)/f"{horizon}_validation.json"
        if path.exists():
            result["validation"][horizon]=json.loads(path.read_text(encoding="utf-8"))
    if not Path(database).exists():
        return clean(result)
    mode = "?mode=ro&immutable=1" if immutable else "?mode=ro"
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + mode, uri=True)) as conn:
        if immutable:
            conn.execute("PRAGMA trusted_schema=OFF")
        conn.row_factory=sqlite3.Row
        result["history"] = prediction_history(conn)
        if include_private:
            result["paper"] = paper_summary(conn)
            result["disclosures"] = disclosure_summary(conn)
        result["research"] = research_summary(conn)
        from praecursor.analysis.adaptive_levels import adaptive_summary
        from praecursor.analysis.indicator_study import run_indicator_study_conn
        result["research"]["adaptive_levels"] = adaptive_summary(conn)
        if "indicator_study" not in result["research"]:
            result["research"]["indicator_study"] = run_indicator_study_conn(conn)
        if "shadow_experiments" in {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
            sess_exists = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE name='shadow_sessions'").fetchone())
            result["research"]["shadow_experiments"] = [
                dict(
                    name=r["name"], status=r["status"],
                    definition=json.loads(r["definition"]) if r["definition"] else {},
                    registered_at=r["registered_at"], decision_at=r["decision_at"],
                    result=json.loads(r["result"]) if r["result"] else None,
                    collected_sessions=conn.execute("SELECT count(*) FROM shadow_sessions WHERE name=?", (r["name"],)).fetchone()[0] if sess_exists else 0,
                    resolved_sessions=conn.execute("SELECT count(*) FROM shadow_sessions WHERE name=? AND result IS NOT NULL", (r["name"],)).fetchone()[0] if sess_exists else 0,
                )
                for r in conn.execute("SELECT * FROM shadow_experiments ORDER BY registered_at")
            ]
        tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "source_prices" in tables:
            result["price_session"]=conn.execute("SELECT max(date(trade_date)) FROM source_prices WHERE source!='mubasher'").fetchone()[0]
        if "scanner_runs" in tables:
            if run_id is None:
                run=conn.execute("SELECT * FROM scanner_runs WHERE id IN (SELECT run_id FROM scanner_signals) ORDER BY id DESC LIMIT 1").fetchone()
            else:
                run=conn.execute("SELECT * FROM scanner_runs WHERE id=?", (run_id,)).fetchone()
            if run:
                result["scan"]=dict(run)
                from praecursor.analysis.adaptive_levels import adaptive_notes
                notes = adaptive_notes(conn, run["id"])
                signals=conn.execute("SELECT * FROM scanner_signals WHERE run_id=? ORDER BY next_day_score DESC,symbol",(run["id"],)).fetchall()
                for r in signals:
                    row=dict(r)
                    row["adaptive_levels"] = notes.get(row["symbol"], [])
                    row["selection_reasons"]=json.loads(row.get("selection_reasons") or "[]")
                    row["shortlist"] = json.loads(row.pop("shortlist_json", None) or "null")
                    row["plans"] = json.loads(row.pop("plans_json", None) or "{}")
                    row["legacy"]=row.get("feature_version")!=FEATURE_VERSION
                    row["next_day_probability"]=None if row["legacy"] else row.get("next_day_probability")
                    result["signals"].append(row)
                result["stale"]=any(r["legacy"] or r.get("feature_session")!=result["expected_session"] for r in result["signals"])
        if "verified_outcomes" in tables:
            # Count one published prediction per symbol/session, keeping the earliest.
            rows=conn.execute("""WITH ranked AS (
              SELECT *,ROW_NUMBER() OVER(PARTITION BY signal_date,symbol ORDER BY run_id) AS n
              FROM verified_outcomes)
              SELECT * FROM ranked WHERE n=1""").fetchall()
            known=[r for r in rows if r["next_day_hit"] is not None]
            traded=[r for r in rows if r["next_day_trade_hit"] is not None]
            result["outcomes"]=dict(total=len(known),hits=sum(r["next_day_hit"] for r in known),
                target_hit_rate=sum(r["next_day_hit"] for r in known)/len(known) if known else None,
                executable_trades=len(traded),trade_win_rate=sum(r["next_day_trade_hit"] for r in traded)/len(traded) if traded else None,
                uncertain=sum(r["next_day_status"] in ("ambiguous_barrier_order","missing_or_conflicting_candle","corporate_action_review","no_recorded_stop") for r in rows))
            verified_through = conn.execute("SELECT max(resolved_session) FROM verified_outcomes").fetchone()[0]
        else:
            verified_through = None
        ml_counts = count_ml_mature_sessions(conn)
        feature_sess = result["signals"][0].get("feature_session") if result["signals"] else None
        anchor = verified_through or result["price_session"] or feature_sess
        result["research"]["maturity_gates"] = compute_maturity_gate_progress(
            anchor_session=anchor,
            indicator_study=result["research"].get("indicator_study"),
            performance=result["research"].get("performance"),
            shadow_experiments=result["research"].get("shadow_experiments"),
            adaptive_levels=result["research"].get("adaptive_levels"),
            disclosure_study=result["research"].get("disclosure_study"),
            validation=result["validation"],
            ml_mature_sessions=ml_counts,
        )
    if result["signals"]:
        feature_session=result["signals"][0].get("feature_session")
        result["target_session"]=next_session(date.fromisoformat(feature_session)).isoformat() if feature_session else None
    # SQLite and report JSON may contain NaN from unavailable measurements.
    return clean(result)
