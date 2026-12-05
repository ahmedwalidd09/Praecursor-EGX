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


def _frozen_clock(monkeypatch, moment=NOW):
    class FrozenClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment

    monkeypatch.setattr(workspace, "datetime", FrozenClock)


_UNSET = object()


def _make_release_payload(db_gz_bytes, models_zip_bytes=None, snap_gz_bytes=None, *,
                          snap_digest_override=_UNSET, snap_updated="2026-11-16T15:00:00Z",
                          db_updated="2026-11-16T14:55:00Z", models_updated="2026-11-16T14:50:00Z",
                          snap_size_override=None):
    db_assets = [{
        "id": 1001,
        "browser_download_url": workspace.DATABASE_ASSET,
        "size": len(db_gz_bytes),
        "updated_at": db_updated,
        "digest": "sha256:" + sha256(db_gz_bytes).hexdigest(),
    }]
    if snap_gz_bytes is not None:
        digest = (
            snap_digest_override
            if snap_digest_override is not _UNSET
            else ("sha256:" + sha256(snap_gz_bytes).hexdigest())
        )
        db_assets.append({
            "id": 1002,
            "browser_download_url": workspace.SNAPSHOT_ASSET,
            "size": snap_size_override if snap_size_override is not None else len(snap_gz_bytes),
            "updated_at": snap_updated,
            "digest": digest,
        })
    models_assets = []
    if models_zip_bytes is not None:
        models_assets.append({
            "id": 2001,
            "browser_download_url": workspace.VALIDATION_ASSET,
            "size": len(models_zip_bytes),
            "updated_at": models_updated,
            "digest": "sha256:" + sha256(models_zip_bytes).hexdigest(),
        })
    return {"assets": db_assets}, {"assets": models_assets}


def test_build_workspace_snapshot_and_asset_metadata_parsing(tmp_path, monkeypatch):
    from tools.build_workspace_snapshot import build_workspace_snapshot

    db_path = tmp_path / "backup.db"
    build_test_db(db_path)
    db_gz = tmp_path / "praecursor.db.gz"
    db_gz.write_bytes(gzip.compress(db_path.read_bytes()))

    val_dir = tmp_path / "reports"
    val_dir.mkdir()
    (val_dir / "next_day_validation.json").write_text(
        json.dumps({"status": "insufficient_history", "promoted": False, "reason": "Need 40 sessions"}),
        encoding="utf-8",
    )
    models_zip = tmp_path / "model-state.zip"
    with ZipFile(models_zip, "w") as z:
        z.writestr("next_day/report.json", (val_dir / "next_day_validation.json").read_text(encoding="utf-8"))

    snap_out = tmp_path / "workspace-snapshot.json.gz"
    summary = build_workspace_snapshot(
        db_path,
        val_dir,
        snap_out,
        db_archive=db_gz,
        models_archive=models_zip,
        as_of=NOW,
    )
    assert snap_out.is_file()
    assert summary["run_id"] == 1
    assert summary["feature_session"] == "2026-11-15"
    assert summary["digest"] == "sha256:" + sha256(snap_out.read_bytes()).hexdigest()
    assert 0 < summary["compressed_bytes"] < summary["uncompressed_bytes"]
    decoded = workspace.decode(gzip.decompress(snap_out.read_bytes()), NOW)
    assert decoded["source_digests"] == {
        "db": "sha256:" + sha256(db_gz.read_bytes()).hexdigest(),
        "models": "sha256:" + sha256(models_zip.read_bytes()).hexdigest(),
    }
    assert decoded["data"]["validation"]["next_day"]["reason"] == "Need 40 sessions"

    # asset_metadata queries db-latest once and handles snapshot present vs absent/oversized
    db_rel, models_rel = _make_release_payload(db_gz.read_bytes(), models_zip.read_bytes(), snap_out.read_bytes())
    fetched_tags = []

    def fake_fetch_release(tag):
        fetched_tags.append(tag)
        return db_rel if tag == "db-latest" else models_rel

    monkeypatch.setattr(workspace, "_fetch_release", fake_fetch_release)
    identity, as_of, digest = workspace.asset_metadata()
    assert fetched_tags == ["db-latest", "models-latest"]
    assert identity.startswith("db:1001:")
    assert digest["snapshot"]["id"] == "1002"
    assert digest["snapshot"]["digest"] == summary["digest"]

    # Oversized snapshot asset is ignored cleanly (snapshot=None)
    db_rel_big, _ = _make_release_payload(
        db_gz.read_bytes(), models_zip.read_bytes(), snap_out.read_bytes(),
        snap_size_override=workspace.SNAPSHOT_ASSET_BYTES + 1,
    )
    monkeypatch.setattr(workspace, "_fetch_release", lambda tag: db_rel_big if tag == "db-latest" else models_rel)
    _, _, digest_big = workspace.asset_metadata()
    assert digest_big["snapshot"] is None


def test_workspace_feed_prefers_snapshot_asset_and_skips_db_download(tmp_path, monkeypatch):
    from tools.build_workspace_snapshot import build_workspace_snapshot

    _frozen_clock(monkeypatch, NOW)
    db_path = tmp_path / "src.db"
    build_test_db(db_path, include_post_open_rerun=True)
    db_gz = tmp_path / "praecursor.db.gz"
    db_gz.write_bytes(gzip.compress(db_path.read_bytes()))
    val_dir = tmp_path / "reports"
    val_dir.mkdir()
    (val_dir / "next_day_validation.json").write_text(
        json.dumps({"status": "insufficient_history", "promoted": False, "reason": "Need 40 sessions"}),
        encoding="utf-8",
    )
    models_zip = tmp_path / "model-state.zip"
    with ZipFile(models_zip, "w") as z:
        z.writestr("next_day/report.json", (val_dir / "next_day_validation.json").read_text(encoding="utf-8"))
    snap_gz = tmp_path / "workspace-snapshot.json.gz"
    build_workspace_snapshot(db_path, val_dir, snap_gz, db_archive=db_gz, models_archive=models_zip, as_of=NOW)
    snap_bytes = snap_gz.read_bytes()

    db_rel, models_rel = _make_release_payload(db_gz.read_bytes(), models_zip.read_bytes(), snap_bytes)
    monkeypatch.setattr(workspace, "_fetch_release", lambda tag: db_rel if tag == "db-latest" else models_rel)

    downloaded = []

    def fake_release_asset(url, path, limit):
        downloaded.append(url)
        if url == workspace.SNAPSHOT_ASSET:
            path.write_bytes(snap_bytes)
            return
        raise AssertionError(f"Unexpected asset download: {url}")

    monkeypatch.setattr(workspace, "release_asset", fake_release_asset)
    cache = tmp_path / "cache.json"
    feed = workspace.WorkspaceFeed(cache)
    view = feed.read()
    assert downloaded == [workspace.SNAPSHOT_ASSET]
    assert view["source_mode"] == "Cloud snapshot"
    assert view["run_id"] == 1
    assert [s["symbol"] for s in view["signals"]] == ["COMI"]
    assert view["validation"]["next_day"]["reason"] == "Need 40 sessions"
    assert cache.is_file()

    # Second read with unchanged identity uses in-memory/cached identity without re-downloading
    feed.next_check = 0
    second = feed.read()
    assert downloaded == [workspace.SNAPSHOT_ASSET]
    assert second["source_mode"] == "Cloud snapshot"


@pytest.mark.parametrize("mode", ["digest_mismatch", "missing_digest", "missing_asset", "http_404", "stale_timestamp", "source_digest_mismatch"])
def test_workspace_feed_falls_back_to_database_when_snapshot_unavailable_or_untrusted(tmp_path, monkeypatch, mode):
    from tools.build_workspace_snapshot import build_workspace_snapshot

    _frozen_clock(monkeypatch, NOW)
    db_path = tmp_path / "src.db"
    build_test_db(db_path)
    db_gz = tmp_path / "praecursor.db.gz"
    db_gz_bytes = gzip.compress(db_path.read_bytes())
    db_gz.write_bytes(db_gz_bytes)
    val_dir = tmp_path / "reports"
    val_dir.mkdir()
    (val_dir / "next_day_validation.json").write_text(
        json.dumps({"status": "insufficient_history", "promoted": False, "reason": "From DB fallback"}),
        encoding="utf-8",
    )
    models_zip = tmp_path / "model-state.zip"
    with ZipFile(models_zip, "w") as z:
        z.writestr("next_day/report.json", (val_dir / "next_day_validation.json").read_text(encoding="utf-8"))
    models_bytes = models_zip.read_bytes()

    snap_gz = tmp_path / "workspace-snapshot.json.gz"
    build_workspace_snapshot(db_path, val_dir, snap_gz, db_archive=db_gz, models_archive=models_zip, as_of=NOW)
    snap_bytes = snap_gz.read_bytes()

    if mode == "source_digest_mismatch":
        # Rebuild snapshot against a different DB archive digest while release metadata advertises db_gz_bytes
        other_gz = tmp_path / "other.db.gz"
        other_gz.write_bytes(db_gz_bytes + b"\x00")
        build_workspace_snapshot(db_path, val_dir, snap_gz, db_archive=other_gz, models_archive=models_zip, as_of=NOW)
        snap_bytes = snap_gz.read_bytes()

    kwargs = {}
    if mode == "digest_mismatch":
        kwargs["snap_digest_override"] = "sha256:" + ("0" * 64)
    elif mode == "missing_digest":
        kwargs["snap_digest_override"] = None
    elif mode == "stale_timestamp":
        kwargs["snap_updated"] = "2026-11-16T14:00:00Z"

    db_rel, models_rel = _make_release_payload(
        db_gz_bytes,
        models_bytes,
        None if mode == "missing_asset" else snap_bytes,
        **kwargs,
    )
    monkeypatch.setattr(workspace, "_fetch_release", lambda tag: db_rel if tag == "db-latest" else models_rel)

    downloaded = []

    def fake_release_asset(url, path, limit):
        downloaded.append(url)
        if url == workspace.SNAPSHOT_ASSET:
            if mode == "http_404":
                raise HTTPError(url, 404, "Not Found", {}, None)
            path.write_bytes(snap_bytes)
        elif url == workspace.DATABASE_ASSET:
            path.write_bytes(db_gz_bytes)
        elif url == workspace.VALIDATION_ASSET:
            path.write_bytes(models_bytes)

    monkeypatch.setattr(workspace, "release_asset", fake_release_asset)
    feed = workspace.WorkspaceFeed(tmp_path / "cache.json")
    view = feed.read()
    assert view["source_mode"] == "Cloud snapshot"
    assert [s["symbol"] for s in view["signals"]] == ["COMI"]
    assert view["validation"]["next_day"]["reason"] == "From DB fallback"
    assert workspace.DATABASE_ASSET in downloaded
    if mode in ("missing_asset", "missing_digest", "stale_timestamp"):
        assert workspace.SNAPSHOT_ASSET not in downloaded
    else:
        assert workspace.SNAPSHOT_ASSET in downloaded


@pytest.mark.parametrize("corrupt_kind", ["bad_gzip", "invalid_json", "nan_value", "bad_rank", "oversized"])
def test_corrupt_snapshot_payload_is_rejected_and_falls_back_safely(tmp_path, monkeypatch, corrupt_kind):
    _frozen_clock(monkeypatch, NOW)
    db_path = tmp_path / "src.db"
    build_test_db(db_path)
    db_gz_bytes = gzip.compress(db_path.read_bytes())

    if corrupt_kind == "bad_gzip":
        bad_snap = b"not-gzip-bytes"
    elif corrupt_kind == "invalid_json":
        bad_snap = gzip.compress(b"{broken-json")
    elif corrupt_kind == "nan_value":
        payload = json.dumps(saved()).replace('"next_day_score": 80', '"next_day_score": NaN').encode()
        bad_snap = gzip.compress(payload)
    elif corrupt_kind == "bad_rank":
        bad = saved()
        bad["data"]["signals"][0]["candidate_rank"] = 4
        bad_snap = gzip.compress(json.dumps(bad).encode())
    else:
        monkeypatch.setattr(workspace, "MAX_BYTES", 12_000)
        monkeypatch.setattr(workspace, "SNAPSHOT_ASSET_BYTES", 12_000)
        padded = saved()
        padded["extra"] = "x" * 25_000
        bad_snap = gzip.compress(json.dumps(padded).encode())

    db_rel, models_rel = _make_release_payload(db_gz_bytes, None, bad_snap)
    monkeypatch.setattr(workspace, "_fetch_release", lambda tag: db_rel if tag == "db-latest" else models_rel)

    # 1. With praecursor.db.gz available, corrupt snapshot falls back cleanly
    def fallback_release_asset(url, path, limit):
        if url == workspace.SNAPSHOT_ASSET:
            path.write_bytes(bad_snap)
        elif url == workspace.DATABASE_ASSET:
            path.write_bytes(db_gz_bytes)
        else:
            raise HTTPError(url, 404, "Missing", {}, None)

    monkeypatch.setattr(workspace, "release_asset", fallback_release_asset)
    cache = tmp_path / "cache.json"
    feed = workspace.WorkspaceFeed(cache)
    view = feed.read()
    assert view["source_mode"] == "Cloud snapshot"
    assert [s["symbol"] for s in view["signals"]] == ["COMI"]

    # 2. When DB fallback also fails, existing valid cache is preserved and never overwritten
    prior_bytes = json.dumps(saved()).encode()
    cache.write_bytes(prior_bytes)
    feed2 = workspace.WorkspaceFeed(cache)
    db_rel2, models_rel2 = _make_release_payload(db_gz_bytes, None, bad_snap)
    db_rel2["assets"][0]["id"] = 9999
    monkeypatch.setattr(workspace, "_fetch_release", lambda tag: db_rel2 if tag == "db-latest" else models_rel2)

    def both_bad(url, path, limit):
        if url == workspace.SNAPSHOT_ASSET:
            path.write_bytes(bad_snap)
        else:
            raise URLError("DB download unavailable")

    monkeypatch.setattr(workspace, "release_asset", both_bad)
    cached_view = feed2.read(allow_default_local_db=False)
    assert cached_view["source_mode"] == "Cached cloud snapshot"
    assert cached_view["sync_error_stage"] == "network_or_asset"
    assert cache.read_bytes() == prior_bytes


def test_workspace_cancelled_during_snapshot_download_does_not_fallback(tmp_path, monkeypatch):
    _frozen_clock(monkeypatch, NOW)
    snap_bytes = gzip.compress(json.dumps(saved()).encode())
    db_rel, models_rel = _make_release_payload(b"db", None, snap_bytes)
    monkeypatch.setattr(workspace, "_fetch_release", lambda tag: db_rel if tag == "db-latest" else models_rel)

    downloaded = []

    def cancel_on_snap(url, path, limit):
        downloaded.append(url)
        raise workspace.WorkspaceCancelled("cancelled")

    monkeypatch.setattr(workspace, "release_asset", cancel_on_snap)
    feed = workspace.WorkspaceFeed(tmp_path / "cache.json")
    view = feed.read(allow_default_local_db=False)
    assert downloaded == [workspace.SNAPSHOT_ASSET]
    assert view["source_mode"] == "Unavailable"
    assert view["sync_error_stage"] == "cancelled"


def test_add_sessions_skips_weekends_and_closures():
    from datetime import date
    from praecursor.core.sessions import add_sessions

    closures = frozenset({"2026-12-07"})  # Monday holiday
    anchor = date(2026, 12, 3)  # Thursday
    assert add_sessions(anchor, 0, closures=closures) == anchor
    # +1 skips Fri/Sat -> Sun 2026-12-06; +2 skips Mon 2026-12-07 -> Tue 2026-12-08
    assert add_sessions(anchor, 1, closures=closures) == date(2026, 12, 6)
    assert add_sessions(anchor, 2, closures=closures) == date(2026, 12, 8)
    with pytest.raises(ValueError):
        add_sessions(anchor, -1, closures=closures)
    with pytest.raises(ValueError):
        add_sessions(anchor, True, closures=closures)


def test_compute_maturity_gate_progress_states_and_projections():
    from praecursor.analysis.maturity_gates import compute_maturity_gate_progress

    closures = frozenset({"2026-12-07"})
    meta = {"verified_through": "2026-12-31"}

    # 1. Missing inputs stay explicitly unresolved (no fabricated zeros)
    unresolved = compute_maturity_gate_progress(
        anchor_session=None,
        closures=closures,
        closure_metadata=meta,
    )
    assert len(unresolved["gates"]) == 5
    assert all(g["status"] == "unresolved" for g in unresolved["gates"])
    assert all(g["current"] is None for g in unresolved["gates"])
    assert all(g["earliest_unlock_date"] is None for g in unresolved["gates"])

    # 2. Populated accumulating, met, and blocked states with EGX holiday projection
    progress = compute_maturity_gate_progress(
        anchor_session="2026-12-03",
        indicator_study={"mature_sessions": 38, "minimum_mature_sessions": 40, "status": "insufficient_history", "active_selection_policy": "verified-egp-v1"},
        shadow_experiments=[{"name": "liquidity_1m_v1", "status": "collecting", "resolved_sessions": 60}],
        adaptive_levels={"horizons": [{"horizon": 1, "paired_sessions": 59, "awaiting_resolution": 1}, {"horizon": 20, "paired_sessions": 10}]},
        disclosure_study={"resolved": 58, "pairs": 59, "minimum_pairs": 60, "sessions": 59, "coverage": {"paired": 59}},
        validation={"next_day": {"rolling_validation": {"status": "not_run", "passed": False, "folds": []}}},
        ml_mature_sessions={"eligible_sessions": 141, "next_day": 140, "swing": 121},
        closures=closures,
        closure_metadata=meta,
    )
    by_id = {g["id"]: g for g in progress["gates"]}
    # 38/40 -> 2 EGX sessions after 2026-12-03 (skipping Fri/Sat + Mon 2026-12-07 holiday) = 2026-12-08
    assert by_id["indicator_study_holdout"]["remaining_sessions"] == 2
    assert by_id["indicator_study_holdout"]["earliest_unlock_date"] == "2026-12-08"
    assert by_id["indicator_study_holdout"]["status"] == "accumulating"
    assert by_id["filter_shadow_trials"]["status"] == "met"
    assert by_id["filter_shadow_trials"]["projection_status"] == "unlocked"
    assert by_id["adaptive_levels_shadow"]["remaining_sessions"] == 1
    assert by_id["adaptive_levels_shadow"]["earliest_unlock_date"] == "2026-12-06"
    assert by_id["disclosure_study"]["remaining_sessions"] == 2
    assert by_id["disclosure_study"]["earliest_unlock_date"] == "2026-12-08"
    assert by_id["ml_challenger_promotion"]["status"] == "blocked"
    assert by_id["ml_challenger_promotion"]["remaining_sessions"] == 0
    assert by_id["ml_challenger_promotion"]["secondary_current"] == 0
    assert by_id["ml_challenger_promotion"]["secondary_threshold"] == 3


def test_projection_includes_maturity_gates_and_backward_compat_validation(tmp_path):
    db_path = tmp_path / "engine.db"
    build_test_db(db_path)
    val_dir = tmp_path / "val"
    val_dir.mkdir()
    projected = workspace.projection(db_path, val_dir, NOW, "asset-maturity-1")
    payload = workspace.encode(projected)
    decoded = workspace.decode(payload, NOW)
    mg = decoded["data"]["research"].get("maturity_gates")
    assert isinstance(mg, dict)
    assert [g["id"] for g in mg["gates"]] == [
        "indicator_study_holdout",
        "filter_shadow_trials",
        "adaptive_levels_shadow",
        "disclosure_study",
        "ml_challenger_promotion",
    ]

    # Older v1 snapshot omitting maturity_gates must still decode cleanly
    legacy = saved()
    legacy["data"]["research"].pop("maturity_gates", None)
    assert workspace.decode(workspace.encode(legacy), NOW)["data"]["research"] == {}

    # Malformed maturity_gates or non-finite values inside maturity_gates are rejected
    bad_type = saved()
    bad_type["data"]["research"]["maturity_gates"] = ["not-a-dict"]
    with pytest.raises(ValueError, match="maturity gates"):
        workspace.decode(workspace.encode(bad_type), NOW)

    bad_nan = payload.replace(b'"threshold":40', b'"threshold":NaN')
    with pytest.raises(ValueError, match="Invalid JSON number"):
        workspace.decode(bad_nan, NOW)
