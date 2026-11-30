from datetime import datetime, timedelta, timezone
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import sqlite3
from urllib.error import HTTPError, URLError
from urllib.request import Request
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pytest

from praecursor.reporting import snapshot_transport as transport
from praecursor.reporting import workspace_snapshot as workspace
from praecursor.storage.price_cache import PriceCache
from praecursor.storage.signal_history import SignalHistoryStore

NOW = datetime(2026, 11, 16, 15, tzinfo=timezone.utc)


def saved():
    return dict(
        version=1,
        asset_identity="101",
        generated_at=NOW.isoformat(),
        run_id=53,
        feature_session="2026-11-15",
        verified_through="2026-11-15",
        verification_updated_at=None,
        selection_policy="verified-egp-v1",
        plan_versions={"next_day": "structure-atr-v2"},
        partial_failures=[],
        data=dict(
            scan={"run_id": 53, "generated_at": "2026-11-15T19:00:00+00:00", "error_count": 0},
            target_session="2026-11-16",
            price_session="2026-11-15",
            outcomes={},
            validation={},
            paper={},
            disclosures={},
            research={},
            history=[],
            signals=[
                dict(
                    symbol="COMI",
                    company="Example",
                    feature_session="2026-11-15",
                    candidate_rank=1,
                    next_day_score=80,
                    selection_reasons=[],
                    plans={},
                ),
            ],
        ),
    )


def build_test_db(db_path: Path, *, include_post_open_rerun=False):
    SignalHistoryStore(db_path)
    PriceCache(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO source_prices (ticker,trade_date,source,open,high,low,close,volume,confidence,collected_at) "
            "VALUES ('COMI','2026-11-15','tradingview',100,105,99,104,1000000,1.0,'2026-11-15T16:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO scanner_runs (id,generated_at,source_name,symbols,success_count,error_count) "
            "VALUES (1,'2026-11-15T19:00:00+00:00','tradingview','[\"COMI\"]',1,0)"
        )
        shortlist = json.dumps({"policy": "verified-egp-v1", "as_of": "2026-11-15T19:00:00+00:00",
                                "status": "verified", "currency": "EGP", "exclusion": None})
        plans = json.dumps({"next_day": {"policy": "structure-atr-v2", "horizon_sessions": 1,
                                         "status": "heuristic-active", "atr14": 2.0,
                                         "target_reason": "ATR", "stop_reason": "ATR"}})
        conn.execute(
            """INSERT INTO scanner_signals
               (run_id,generated_at,rank,candidate_rank,symbol,company,opportunity_score,
                final_predictor_score,predictor_label,latest_close,consensus_confidence,
                data_quality_score,feature_session,feature_version,next_day_target,
                next_day_stop_loss,selection_reasons,shortlist_json,plans_json)
               VALUES (1,'2026-11-15T19:00:00+00:00',1,1,'COMI','CIB',82,82,'Daily Candidate #1',
                       104,100,100,'2026-11-15','v-test',110,99,'["Setup strong"]',?,?)""",
            (shortlist, plans),
        )
        if include_post_open_rerun:
            # Post-09:00 Cairo rerun on target_session 2026-11-16 must NOT displace original run 1.
            conn.execute(
                "INSERT INTO scanner_runs (id,generated_at,source_name,symbols,success_count,error_count) "
                "VALUES (2,'2026-11-16T08:00:00+00:00','tradingview','[\"HRHO\"]',1,0)"
            )
            conn.execute(
                """INSERT INTO scanner_signals
                   (run_id,generated_at,rank,candidate_rank,symbol,company,opportunity_score,
                    final_predictor_score,predictor_label,latest_close,consensus_confidence,
                    data_quality_score,feature_session,feature_version,next_day_target,
                    next_day_stop_loss,selection_reasons,shortlist_json,plans_json)
                   VALUES (2,'2026-11-16T08:00:00+00:00',1,1,'HRHO','EFG',95,95,'Daily Candidate #1',
                           20,100,100,'2026-11-15','v-test',22,19,'["Late rerun"]',?,?)""",
                (shortlist, plans),
            )
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("PRAGMA journal_mode=DELETE")


def test_cache_fallback_rejects_bad_and_regressive_assets_and_recovers(tmp_path, monkeypatch):
    class FrozenClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(workspace, "datetime", FrozenClock)
    cache = tmp_path / "cache"
    token = json.dumps(saved()).encode()
    cache.write_bytes(token)
    feed = workspace.WorkspaceFeed(cache)
    monkeypatch.setattr(workspace, "asset_metadata", lambda: ("102", NOW, None))

    def corrupt(*args):
        raise ValueError("bad database")

    monkeypatch.setattr(workspace, "cloud_projection", corrupt)
    first = feed.read()
    assert first["source_mode"] == "Cached cloud snapshot"
    assert cache.read_bytes() == token

    old = saved()
    old["verified_through"] = "2026-11-12"
    old["generated_at"] = "2026-11-16T15:01:00+00:00"
    monkeypatch.setattr(workspace, "cloud_projection", lambda *args: old)
    feed.next_check = 0
    regressive = feed.read()
    assert regressive["verified_through"] == "2026-11-15"
    assert regressive["source_mode"] == "Cached cloud snapshot"
    assert cache.read_bytes() == token

    newer = saved()
    newer["asset_identity"] = "102"
    newer["generated_at"] = "2026-11-16T15:02:00+00:00"
    monkeypatch.setattr(workspace, "cloud_projection", lambda *args: newer)
    feed.next_check = 0
    refreshed = feed.read()
    assert refreshed["source_mode"] == "Cloud snapshot"
    assert refreshed["snapshot_at"] == newer["generated_at"]
    assert json.loads(cache.read_bytes()) == newer


def test_schema_rejects_truncation_unknown_version_nonfinite_and_rank_gaps():
    state = saved()
    payload = json.dumps(state).encode()
    with pytest.raises(ValueError):
        workspace.decode(payload[:-10], NOW)
    with pytest.raises(ValueError, match="Unrecognized"):
        workspace.decode(json.dumps(dict(state, version=32)).encode(), NOW)
    state["data"]["signals"][0]["candidate_rank"] = 3
    with pytest.raises(ValueError, match="shortlist order"):
        workspace.decode(json.dumps(state).encode(), NOW)
    bad_nan = payload.replace(b'"next_day_score": 80', b'"next_day_score": NaN')
    with pytest.raises(ValueError, match="Invalid JSON number"):
        workspace.decode(bad_nan, NOW)


def test_timestamps_and_compatible_schema_evolution():
    state = saved()
    # Compatible additive keys must still decode cleanly.
    state["future_meta"] = {"note": "ok"}
    state["data"]["future_section"] = [1, 2, 3]
    assert workspace.decode(json.dumps(state).encode(), NOW)["future_meta"] == {"note": "ok"}

    # Naive timestamp without timezone rejected.
    bad_tz = saved()
    bad_tz["generated_at"] = "2026-11-16T15:00:00"
    with pytest.raises(ValueError, match="timezone"):
        workspace.decode(json.dumps(bad_tz).encode(), NOW)

    # Verification or publication ahead of snapshot generation rejected.
    bad_pub = saved()
    bad_pub["data"]["scan"]["generated_at"] = (NOW + timedelta(hours=1)).isoformat()
    with pytest.raises(ValueError, match="Inconsistent workspace dates"):
        workspace.decode(json.dumps(bad_pub).encode(), NOW)


def test_download_time_is_not_data_freshness(tmp_path, monkeypatch):
    later = datetime(2026, 11, 18, 15, tzinfo=timezone.utc)

    class LaterClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return later

    monkeypatch.setattr(workspace, "datetime", LaterClock)
    monkeypatch.setattr(workspace, "completed_session", lambda now=None: datetime(2026, 11, 17).date())
    stale_cloud = saved()
    stale_cloud["generated_at"] = later.isoformat()
    monkeypatch.setattr(workspace, "asset_metadata", lambda: ("105", later, None))
    monkeypatch.setattr(workspace, "cloud_projection", lambda *args: stale_cloud)

    feed = workspace.WorkspaceFeed(tmp_path / "cache.json")
    view = feed.read()
    assert view["source_mode"] == "Cloud snapshot"
    assert view["feature_session"] == "2026-11-15"
    assert view["stale"] is True


def test_cloud_projection_handles_partial_model_outage_and_bad_archives(tmp_path, monkeypatch):
    db_path = tmp_path / "src.db"
    build_test_db(db_path, include_post_open_rerun=True)
    gz_bytes = gzip.compress(db_path.read_bytes())
    gz_digest = "sha256:" + sha256(gz_bytes).hexdigest()

    # 1. Digest mismatch and invalid gzip must both fail closed.
    def bad_gz(url, path, limit):
        path.write_bytes(b"not-a-gzip")

    monkeypatch.setattr(workspace, "release_asset", bad_gz)
    with pytest.raises(ValueError, match="digest"):
        workspace.cloud_projection(NOW, "db:1|models:1", gz_digest)
    with pytest.raises(OSError):
        workspace.cloud_projection(NOW, "db:1|models:1", None)

    # 2. Bad ZIP / path traversal / missing models-latest falls back to partial failure without mixing old validation.
    bad_zip_buf = io.BytesIO()
    with ZipFile(bad_zip_buf, "w") as z:
        z.writestr("../next_day/report.json", "{}")
    bad_zip_bytes = bad_zip_buf.getvalue()

    def db_ok_models_bad_zip(url, path, limit):
        if url == workspace.DATABASE_ASSET:
            path.write_bytes(gz_bytes)
        else:
            path.write_bytes(bad_zip_bytes)

    monkeypatch.setattr(workspace, "release_asset", db_ok_models_bad_zip)
    prev = saved()
    prev["data"]["validation"] = {"next_day": {"status": "stale_from_prev"}}
    projected = workspace.cloud_projection(NOW, "db:1|models:1", {"db": gz_digest, "models": None}, previous=prev)
    assert projected["partial_failures"] == ["Model validation metadata unavailable"]
    assert projected["data"]["validation"] == {}
    # Preserved pre-open run 1 (COMI), ignored post-open rerun 2 (HRHO).
    assert [s["symbol"] for s in projected["data"]["signals"]] == ["COMI"]
    assert projected["run_id"] == 1

    # 3. Valid models-latest ZIP populates validation without loading pickles.
    good_zip_buf = io.BytesIO()
    with ZipFile(good_zip_buf, "w") as z:
        z.writestr("next_day/report.json", json.dumps({"status": "insufficient_history", "reason": "Need 40 sessions", "promoted": False}))
    good_zip_bytes = good_zip_buf.getvalue()
    m_digest = "sha256:" + sha256(good_zip_bytes).hexdigest()

    def both_ok(url, path, limit):
        path.write_bytes(gz_bytes if url == workspace.DATABASE_ASSET else good_zip_bytes)

    monkeypatch.setattr(workspace, "release_asset", both_ok)
    projected_ok = workspace.cloud_projection(NOW, "db:1|models:2", {"db": gz_digest, "models": m_digest})
    assert projected_ok["partial_failures"] == []
    assert projected_ok["data"]["validation"]["next_day"]["reason"] == "Need 40 sessions"


def test_cloud_projection_rejects_missing_schema_tables(tmp_path, monkeypatch):
    bad_db = tmp_path / "empty.db"
    with sqlite3.connect(bad_db) as conn:
        conn.execute("CREATE TABLE unrelated (id INTEGER)")
    gz_bytes = gzip.compress(bad_db.read_bytes())

    monkeypatch.setattr(workspace, "release_asset", lambda url, path, limit: path.write_bytes(gz_bytes))
    with pytest.raises(ValueError, match="schema"):
        workspace.cloud_projection(NOW, "db:1|models:1", None)


def test_snapshot_transport_blocks_bad_redirects_and_retries_transient_errors():
    handler = transport.GitHubAssetRedirect(workspace.DATABASE_ASSET)
    req = Request(workspace.DATABASE_ASSET)
    with pytest.raises(ValueError, match="redirect"):
        handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example/payload")
    with pytest.raises(ValueError, match="redirect"):
        handler.redirect_request(req, None, 302, "Found", {}, "https://user@release-assets.githubusercontent.com/x")

    attempts = []

    class FakeOpener:
        def open(self, r, timeout=12):
            attempts.append(timeout)
            if len(attempts) == 1:
                raise URLError("transient")
            if len(attempts) == 2:
                raise HTTPError(r.full_url, 503, "Busy", {}, None)
            return io.BytesIO(b"ok")

    slept = []
    resp = transport.open_with_retry(req, opener=FakeOpener(), retries=2, backoff=0.1, sleeper=slept.append)
    assert resp.read() == b"ok"
    assert slept == [0.1, 0.2]

    class NotFoundOpener:
        def open(self, r, timeout=12):
            raise HTTPError(r.full_url, 404, "Not Found", {}, None)

    with pytest.raises(HTTPError):
        transport.open_with_retry(req, opener=NotFoundOpener(), retries=2, sleeper=lambda _: pytest.fail("Should not retry 404"))


def test_overview_endpoint_fallback_modes_and_no_side_effects(tmp_path, monkeypatch):
    from praecursor.cli import dashboard

    monkeypatch.setattr(workspace, "asset_metadata", lambda: (_ for _ in ()).throw(URLError("offline")))
    empty_db = tmp_path / "missing.db"
    feed = workspace.WorkspaceFeed(tmp_path / "missing-cache.json")
    assert feed.read(local_database=empty_db)["source_mode"] == "Unavailable"

    local_db = tmp_path / "local.db"
    build_test_db(local_db)
    local_view = feed.read(local_database=local_db)
    assert local_view["source_mode"] == "Local data"
    assert [s["symbol"] for s in local_view["signals"]] == ["COMI"]

    monkeypatch.setattr(dashboard, "workspace_feed", workspace.WorkspaceFeed(tmp_path / "api-cache.json"))
    (tmp_path / "api-cache.json").write_bytes(json.dumps(saved()).encode())
    client = TestClient(dashboard.app)
    monkeypatch.setattr(dashboard, "is_machine_whitelisted", lambda: False)
    assert client.get("/api/overview").status_code == 403

    monkeypatch.setattr(dashboard, "is_machine_whitelisted", lambda: True)
    res = client.get("/api/overview")
    assert res.status_code == 200
    assert res.headers["Cache-Control"] == "no-store"
    assert res.json()["source_mode"] == "Cached cloud snapshot"
