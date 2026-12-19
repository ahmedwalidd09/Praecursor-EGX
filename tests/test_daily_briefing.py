from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import patch
import json
import sqlite3
import pytest

from praecursor.scoring.candidates import select_daily_candidates
from praecursor.notifications.telegram import TelegramReportFormatter
from praecursor.notifications import owner_briefing
from tools.run_autonomous_pipeline import is_egx_scan_day, run_pipeline


@dataclass(frozen=True)
class Setup:
    symbol: str
    next_day_score: float
    opportunity_score: object
    next_day_prediction: object
    data_quality_score: float = 100
    consensus_result: object = None
    candidate_rank: int | None = None
    selection_reasons: tuple = ()
    override_next_day_label: str | None = None
    shortlist: dict | None = None

    @property
    def source_status(self):
        return "Source disagreement" if self.consensus_result and not self.consensus_result.accepted else ""


def setup(symbol, score=65, sector="Banks"):
    return Setup(symbol, score, NS(latest_close=100, stock=NS(sector=sector),
        indicator_values=dict(AvgTurnover20=1_000_000, EMA20=95)),
        NS(score=score, target_price=105, stop_loss_price=97))


def egp(rows):
    return {r.symbol: {"currency": "EGP", "status": "verified"} for r in rows}


def test_five_ranked_research_candidates_without_inventing_consensus():
    rows=[setup(str(i),80-i,"Banks" if i<4 else "Energy") for i in range(8)]
    result=select_daily_candidates(rows, currencies=egp(rows))
    chosen=sorted((r for r in result if r.candidate_rank),key=lambda r:r.candidate_rank)
    assert [r.symbol for r in chosen]==["0","1","4","5","2"]
    assert all(r.consensus_result is None and len(r.selection_reasons)==3 for r in chosen)
    assert all(r.candidate_rank is None for r in rows)
    assert chosen[0].override_next_day_label=="Daily Candidate #1"


def test_quality_filters_do_not_fill_quota_with_invalid_data():
    low_history=replace(setup("SHORT"),data_quality_score=0)
    conflict=replace(setup("CONFLICT"),consensus_result=NS(accepted=False))
    illiquid=setup("ILLIQUID");illiquid.opportunity_score.indicator_values["AvgTurnover20"]=0
    locked=setup("LOCKED");locked.opportunity_score.indicator_values["ClosedAtLimitUp"]=1
    invalid=setup("INVALID");invalid.next_day_prediction.target_price=float("nan")
    rows = [setup("VALID"), low_history, conflict, illiquid, locked, invalid]
    result = select_daily_candidates(rows, currencies=egp(rows))
    assert [r.symbol for r in result if r.candidate_rank]==["VALID"]


def test_scan_days_are_evenings_before_market_sessions():
    saturday=date(2026,11,7)
    assert [is_egx_scan_day(saturday+timedelta(days=i)) for i in range(7)]==[True]*5+[False]*2


def test_telegram_reasons_order_and_shortage_are_explicit():
    rows=[dict(candidate_rank=i,symbol=f"TEST{i}",next_day_score=70,latest_close=100,
               next_day_target=105,next_day_stop_loss=97,selection_reasons=["Price > EMA20", "Liquid & active"],
               source_status="Single source",next_day_probability=None) for i in range(5,0,-1)]
    formatter=TelegramReportFormatter()
    message=formatter.format_snapshot(dict(signals=rows,target_session="2026-11-08",price_session="2026-11-05"))
    assert message.index("TEST1")<message.index("TEST5")
    assert "Price &gt; EMA20" in message and "Liquid &amp; active" in message
    assert len(message)<4096 and message.count("Single source")==5
    assert "Only 0/5" in formatter.format_snapshot(dict(signals=[]))


def test_delivery_failure_fails_daily_pipeline_and_daily_skips_retraining(tmp_path):
    with patch("tools.run_autonomous_pipeline.run_stage",side_effect=[True,True,True,True,False]) as stage:
        assert run_pipeline(tmp_path,tmp_path/"logs",run_date=date(2026,11,7))==1
    assert len(stage.call_args_list)==5
    assert all("tools/retrain_models.py" not in c.args[3] for c in stage.call_args_list)
    status=json.loads((tmp_path/"data/scan_status.json").read_text())
    assert not status["completed"] and status["telegram_status"]=="Delivery failed"


def test_preview_never_claims_delivery(tmp_path):
    with patch("tools.run_autonomous_pipeline.run_stage",return_value=True):
        assert run_pipeline(tmp_path,tmp_path/"logs",dry_run_telegram=True,run_date=date(2026,11,7))==0
    assert json.loads((tmp_path/"data/scan_status.json").read_text())["telegram_status"]=="Preview only"


def test_thursday_morning_recovers_thursday_from_wednesday_close(tmp_path, monkeypatch):
    from praecursor.core import sessions
    from tools import run_autonomous_pipeline as pipeline

    now = datetime(2026, 11, 12, 6, tzinfo=timezone.utc)
    completed = sessions.completed_session
    monkeypatch.setattr(sessions, "completed_session", lambda: completed(now))
    with patch.object(pipeline, "datetime", wraps=datetime) as clock, patch.object(pipeline, "run_stage", return_value=True) as stage:
        clock.now.side_effect = now.astimezone
        assert run_pipeline(tmp_path, tmp_path/"logs", dry_run_telegram=True) == 0
    assert stage.call_args_list[0].args[3][-2:] == ["--date", "2026-11-11"]
    assert stage.call_args.args[3][-3:] == ["--session", "2026-11-12", "--dry-run"]


@pytest.mark.parametrize("invalid", [
    {"ok": False}, {"ok": True, "result": {"chat": {"id": 100}}},
    {"ok": True, "result": {"message_id": 50, "chat": {"id": 999}}},
])
def test_owner_briefing_requires_matching_message_then_reuses_receipt(tmp_path, monkeypatch, invalid):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "mock-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "100")
    with sqlite3.connect(":memory:") as conn:
        conn.execute("""CREATE TABLE scanner_signals(run_id,symbol,generated_at,feature_session,
            candidate_rank,next_day_score,latest_close,next_day_target,next_day_stop_loss,selection_reasons)""")
        conn.executemany("INSERT INTO scanner_signals VALUES (?,?,?,?,1,70,100,105,97,?)", [
            (1, "ORIGINAL", "2026-11-11T18:30:00Z", "2026-11-11", '["Saved reason"]'),
            (2, "RERUN", "2026-11-12T06:00:00Z", "2026-11-11", '["Later reason"]'),
        ])
        with patch.object(owner_briefing, "TelegramClient") as client:
            sender = client.return_value
            sender.send_message.return_value = invalid
            assert owner_briefing.deliver_owner_briefing(conn, "2026-11-12", tmp_path) == 1
            assert conn.execute("SELECT count(*) FROM telegram_owner_receipts").fetchone()[0] == 0
            accepted = {"ok": True, "result": {"message_id": 50, "chat": {"id": 100}}}
            sender.send_message.return_value = sender.send_photo.return_value = accepted
            (tmp_path / "2026-11-12_ORIGINAL_chart.png").touch()
            if invalid["ok"]:
                # Unknown acceptance must be reconciled before another send.
                assert owner_briefing.deliver_owner_briefing(conn, "2026-11-12", tmp_path) == 1
                sender.send_message.assert_called_once()
                sender.send_photo.assert_not_called()
                assert conn.execute("SELECT count(*) FROM telegram_owner_text_attempts").fetchone()[0] == 1
                conn.execute("DELETE FROM telegram_owner_text_attempts WHERE session='2026-11-12'")
            assert owner_briefing.deliver_owner_briefing(conn, "2026-11-12", tmp_path) == 0
            message = sender.send_message.call_args.args[0]
            assert "For session: 2026-11-12" in message and "Price session: 2026-11-11" in message
            assert "ORIGINAL" in message and "Saved reason" in message and "RERUN" not in message
            assert sender.send_photo.call_count == 1
            assert owner_briefing.deliver_owner_briefing(conn, "2026-11-12", tmp_path) == 0
            assert sender.send_message.call_count == 2


def test_chart_retry_after_restore_keeps_accepted_and_uncertain_photos(tmp_path, monkeypatch):
    from tools.database_state import backup_database

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "mock-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "100")
    source = tmp_path / "source.db"
    saved = tmp_path / "restored.db"
    ok = {"ok":True,"result":{"message_id":50,"chat":{"id":100}}}
    session = "2026-11-12"
    with sqlite3.connect(source) as conn, patch.object(owner_briefing,"TelegramClient") as client:
        conn.executescript("""CREATE TABLE scanner_signals(run_id,symbol,generated_at,feature_session,
            candidate_rank,next_day_score,latest_close,next_day_target,next_day_stop_loss,selection_reasons);
            CREATE TABLE source_prices(id); INSERT INTO source_prices VALUES (1);
            CREATE TABLE scanner_runs(id); INSERT INTO scanner_runs VALUES (1);""")
        conn.executemany("""INSERT INTO scanner_signals VALUES
            (1,?,'2026-11-11T18:30:00Z','2026-11-11',?,70,100,105,97,'[]')""", [("ONE",1),("TWO",2),("THREE",3)])
        for symbol in ("ONE","THREE"):
            (tmp_path / f"{session}_{symbol}_chart.png").touch()
        sender = client.return_value
        sender.send_message.return_value = ok
        sender.send_photo.side_effect = [ok, TimeoutError]
        # ONE accepted, TWO absent, THREE acceptance unknown.
        assert owner_briefing.deliver_owner_briefing(conn,session,tmp_path) == 1
        backup_database(source,saved)
        (tmp_path / f"{session}_TWO_chart.png").touch()
        sender.send_photo.side_effect = [ok]
        with sqlite3.connect(saved) as restored:
            assert owner_briefing.deliver_owner_briefing(restored,session,tmp_path) == 1
            assert dict(restored.execute("SELECT symbol,status FROM telegram_owner_charts")) == {
                "ONE":"accepted", "TWO":"accepted", "THREE":"uncertain"}
            assert owner_briefing.deliver_owner_briefing(restored,session,tmp_path) == 1
        sender.send_message.assert_called_once()
        assert [c.args[0].name for c in sender.send_photo.call_args_list] == [
            f"{session}_ONE_chart.png",f"{session}_THREE_chart.png",f"{session}_TWO_chart.png"]


def test_telegram_shows_paper_decisions_only_for_matching_session():
    saved=dict(target_session="2026-11-11", signals=[dict(symbol="TEST",candidate_rank=1,next_day_score=70)],
               paper=dict(session="2026-11-11",orders=[dict(symbol="TEST",decision="watch_only",quantity=0,reasons=["Sector limit"])]))
    assert "Watch only: Sector limit" in TelegramReportFormatter().format_snapshot(saved)
    saved["paper"]["session"]="2026-11-10"
    assert "Watch only" not in TelegramReportFormatter().format_snapshot(saved)

def test_egp_boundary_foreign_stale_unknown_and_conflicting_quotes():
    from praecursor.analysis.data_quality import SCHEMA, quote_currency_snapshot
    from praecursor.scoring.candidates import SHORTLIST_POLICY

    now = datetime(2026, 11, 16, 20, tzinfo=timezone.utc)
    symbols = ["EGP", "USD", "STALE", "UNKNOWN", "CONFLICT", "LOW_TURNOVER"]
    rows = [setup(symbol) for symbol in symbols]
    for row in rows:
        row.opportunity_score.latest_close = .20
        row.opportunity_score.indicator_values["AvgTurnover20"] = 250_000
        row.next_day_prediction.target_price = .21
        row.next_day_prediction.stop_loss_price = .19
    # USD may have equivalent or greater EGP economic liquidity. It stays outside this universe.
    rows[1].opportunity_score.indicator_values["AvgTurnover20"] = 1_000_000
    rows[-1].opportunity_score.indicator_values["AvgTurnover20"] = 249_999.99
    with sqlite3.connect(":memory:") as conn:
        conn.executescript(SCHEMA)
        for ticker, source, observed, code in [
            ("EGP", "a", now-timedelta(days=7), "EGP"),
            ("EGP", "a", now+timedelta(milliseconds=1), "USD"),
            ("USD", "a", now, "USD"),
            ("STALE", "a", now-timedelta(days=7, milliseconds=1), "EGP"),
            ("UNKNOWN", "a", now+timedelta(hours=1), "EGP"),
            ("CONFLICT", "a", now, "EGP"),
            ("CONFLICT", "b", now, "USD"),
            ("LOW_TURNOVER", "a", now, "EGP"),
        ]:
            conn.execute("INSERT INTO instrument_observations VALUES (?,?,?,?,?)",
                         (ticker, source, observed.isoformat(), code, "https://example.com"))
        currencies = {ticker: quote_currency_snapshot(conn, ticker, now) for ticker in symbols}
    selected = select_daily_candidates(rows, currencies=currencies)
    assert [r.symbol for r in selected if r.candidate_rank] == ["EGP"]
    assert [r.shortlist["status"] for r in selected] == [
        "verified", "verified", "stale", "unknown", "conflicting", "verified"]
    assert selected[0].shortlist["policy"] == SHORTLIST_POLICY
    assert len(selected[0].shortlist["observations"]) == 1
    assert selected[-1].shortlist["exclusion"] == "Average turnover below EGP 250,000"
    assert rows[1].opportunity_score.latest_close == .20
    assert all(r.candidate_rank is None and r.shortlist is None for r in rows)
