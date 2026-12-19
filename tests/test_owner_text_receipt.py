import sqlite3
from pathlib import Path
from unittest.mock import patch

from praecursor.notifications import owner_briefing


SESSION = "2026-11-12"
ACCEPTED = {"ok": True, "result": {"message_id": 50, "chat": {"id": "100"}}}


def _database(path: Path):
    with sqlite3.connect(path) as conn:
        conn.execute("""CREATE TABLE scanner_signals(
            run_id, symbol, generated_at, feature_session, candidate_rank,
            next_day_score, latest_close, next_day_target, next_day_stop_loss,
            selection_reasons)""")
        conn.execute("""INSERT INTO scanner_signals VALUES
            (1, 'ORIGINAL', '2026-11-11T18:30:00Z', '2026-11-11', 1,
             70, 100, 105, 97, '[]')""")


def _deliver(conn, charts_dir):
    return owner_briefing.deliver_owner_briefing(conn, SESSION, charts_dir)


def test_uncertain_text_attempt_blocks_replay_after_reopen(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "100")
    db = tmp_path / "briefing.db"
    _database(db)

    with patch.object(owner_briefing, "TelegramClient") as client:
        client.return_value.send_message.side_effect = TimeoutError("request timed out")
        with sqlite3.connect(db) as conn:
            assert _deliver(conn, tmp_path) == 1
            assert conn.execute("SELECT count(*) FROM telegram_owner_text_attempts").fetchone()[0] == 1

        with sqlite3.connect(db) as reopened:
            assert _deliver(reopened, tmp_path) == 1
        assert client.return_value.send_message.call_count == 1

    output = capsys.readouterr().out
    assert "Reconcile manually before retrying" in output
    assert "test-token" not in output


def test_wrong_chat_confirmation_remains_uncertain_after_reopen(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "100")
    db = tmp_path / "briefing.db"
    _database(db)

    with patch.object(owner_briefing, "TelegramClient") as client:
        client.return_value.send_message.return_value = {
            "ok": True, "result": {"message_id": 50, "chat": {"id": 999}}
        }
        with sqlite3.connect(db) as conn:
            assert _deliver(conn, tmp_path) == 1
        with sqlite3.connect(db) as reopened:
            assert _deliver(reopened, tmp_path) == 1
            assert reopened.execute("SELECT count(*) FROM telegram_owner_text_attempts").fetchone()[0] == 1
        assert client.return_value.send_message.call_count == 1


def test_accepted_text_receipt_allows_replay_without_resending(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "100")
    db = tmp_path / "briefing.db"
    _database(db)
    (tmp_path / f"{SESSION}_ORIGINAL_chart.png").touch()

    with patch.object(owner_briefing, "TelegramClient") as client, sqlite3.connect(db) as conn:
        client.return_value.send_message.return_value = ACCEPTED
        client.return_value.send_photo.return_value = ACCEPTED
        assert _deliver(conn, tmp_path) == 0
        assert conn.execute("SELECT count(*) FROM telegram_owner_receipts").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM telegram_owner_text_attempts").fetchone()[0] == 0
        assert _deliver(conn, tmp_path) == 0
        assert client.return_value.send_message.call_count == 1


def test_preview_does_not_create_text_attempt_marker(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "100")
    db = tmp_path / "briefing.db"
    _database(db)

    with sqlite3.connect(db) as conn:
        assert owner_briefing.deliver_owner_briefing(conn, SESSION, tmp_path, preview=True) == 0
        assert not conn.execute("""SELECT 1 FROM sqlite_master
            WHERE type='table' AND name='telegram_owner_text_attempts'""").fetchone()


def test_explicit_telegram_rejection_clears_marker_for_safe_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "100")
    db = tmp_path / "briefing.db"
    _database(db)
    (tmp_path / f"{SESSION}_ORIGINAL_chart.png").touch()

    with patch.object(owner_briefing, "TelegramClient") as client, sqlite3.connect(db) as conn:
        client.return_value.send_message.side_effect = [{"ok": False}, ACCEPTED]
        client.return_value.send_photo.return_value = ACCEPTED
        assert _deliver(conn, tmp_path) == 1
        assert conn.execute("SELECT count(*) FROM telegram_owner_text_attempts").fetchone()[0] == 0
        assert _deliver(conn, tmp_path) == 0
        assert client.return_value.send_message.call_count == 2
        assert conn.execute("SELECT count(*) FROM telegram_owner_receipts").fetchone()[0] == 1
