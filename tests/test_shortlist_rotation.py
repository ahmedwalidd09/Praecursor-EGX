from dataclasses import replace
import sqlite3

from test_daily_briefing import setup, egp
from praecursor.analysis.published_history import previous_shortlist
from praecursor.scoring.candidates import select_daily_candidates


def select(rows, prior=None):
    result = select_daily_candidates(rows, currencies=egp(rows), prior=prior)
    return sorted((r for r in result if r.candidate_rank), key=lambda r: r.candidate_rank)


def test_nearby_alternatives_keep_leaders_and_respect_quality():
    prior = ("2026-12-17", {"A", "B", "C", "D", "E"})
    rows = [setup(sym, score, "General") for sym, score in zip("ABCDEFGH", [80, 74, 70, 69, 68, 67, 66, 54])]
    rows.append(replace(setup("BAD", 90), data_quality_score=1))
    picks = select(rows[::-1], prior)
    assert [r.symbol for r in picks] == ["A", "B", "C", "F", "G"]
    assert [r.next_day_score for r in picks] == [80, 74, 70, 67, 66]
    assert picks[0].selection_reasons[-1].startswith("Repeat from 2026-12-17")
    assert picks[-1].selection_reasons[-1].startswith("New versus 2026-12-17")
    assert picks[-1].shortlist["prior_session"] == "2026-12-17"
    assert picks[-1].shortlist["repeat"] is False
    assert all(r.shortlist["policy"] == "verified-egp-v2" for r in picks)
    assert [r.symbol for r in select(rows)] == list("ABCDE")
    assert not any(r.candidate_rank for r in rows)


def test_no_forced_rotation_or_zero_fill_even_on_stale_objects():
    rows = [setup(sym, score, "General") for sym, score in zip("ABCDEF", [85, 75, 70, 69, 68, 40])]
    assert [r.symbol for r in select(rows, ("2026-12-17", set("ABCDE")))] == list("ABCDE")
    prior_ranked = replace(setup("ZERO", 0), candidate_rank=1, override_next_day_label="Daily Candidate #1")
    invalid = replace(setup("NAN"), data_quality_score=float("nan"))
    assert select([prior_ranked, invalid]) == []


def test_sector_and_score_boundaries_and_determinism():
    rows = [setup(sym, score, sector) for sym, score, sector in [
        ("B", 80, "Banks"), ("A", 80, "Banks"), ("C", 72, "Real Estate"),
        ("D", 71, "Food"), ("E", 70, "Real Estate"), ("F", 69, "Banks"),
        ("G", 65, "Technology"), ("H", 64.9, "Chemicals")]]
    for ordered in (rows, rows[::-1]):
        assert [r.symbol for r in select(ordered, ("2026-12-17", set("ABCDE")))] == list("ABCDG")


def test_previous_slate_uses_first_on_time_original_only():
    with sqlite3.connect(":memory:") as conn:
        assert previous_shortlist(conn, "2026-12-20") is None
        conn.execute("CREATE TABLE scanner_signals(run_id, symbol, generated_at, feature_session, candidate_rank, shortlist_json)")
        conn.executemany("INSERT INTO scanner_signals VALUES (?,?,?,?,?,?)", [
            (1,"ONE","2026-12-17T18:00:00Z","2026-12-17",1,"{}"),
            (1,"OTHER","2026-12-17T18:00:00Z","2026-12-17",None,"{}"),
            (2,"RERUN","2026-12-18T14:00:00Z","2026-12-17",1,"{}"),
            (3,"LATE","2026-12-20T16:00:00Z","2026-12-20",1,'{"as_of":"2026-12-21T07:00:00Z"}'),
            (4,"FUTURE","2026-12-21T18:00:00Z","2026-12-21",1,"{}")])
        assert previous_shortlist(conn, "2026-12-20") == ("2026-12-20", {"ONE"})
        assert previous_shortlist(conn, "2026-12-21") is None
        assert previous_shortlist(conn, "2026-12-17") is None


def test_agreed_sector_fallback_prevents_bank_cluster_without_overwriting_config():
    rows = [setup(s, 80-i, "General") for i, s in enumerate(["CANA", "SAUD", "UBEE", "ARAB", "AJWA", "PHTV"])]
    chosen = select(rows)
    assert [r.symbol for r in chosen] == ["CANA", "SAUD", "ARAB", "AJWA", "PHTV"]
    assert chosen[0].shortlist["sector"] == "Banks"
    assert rows[0].opportunity_score.stock.sector == "General"
    assert select([setup("CANA", 70, "Other")])[0].shortlist["sector"] == "Other"


def test_weekly_repeat_and_target_denominators_exclude_unknown_evidence():
    import pandas as pd
    from praecursor.analysis.weekly_report import shortlist_diagnostics
    frame = pd.DataFrame([
        ("A", None, 10, 2, 0, "Single source"),
        ("A", True, 6, 7, 1, "Corroborated"),
        ("B", False, 20, None, None, "Unknown"),
        ("C", None, 40, 60, None, None),
    ], columns=["symbol", "repeat", "target_distance_pct", "observed_high_pct",
                "next_day_target_hit", "source_status"])
    assert shortlist_diagnostics(frame) == dict(distinct=3, repeats=1, comparable=2, paired=2,
                                               median_target_pct=8.0, median_high_pct=4.5, single_source=1)
