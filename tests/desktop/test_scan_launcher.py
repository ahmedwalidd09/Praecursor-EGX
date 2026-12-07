"""Offline mocked tests for DPAPI PAT storage, cloud scan dispatch, collision lock, and MissileLaunchConsole."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
import sys
import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

from praecursor.desktop.controllers.workspace import WorkspaceController
from praecursor.desktop.main_window import MainWindow
from praecursor.desktop.services import scan_launcher as sl_mod
from praecursor.desktop.services.scan_launcher import (
    DAILY_SCAN_WORKFLOW,
    DISPATCH_URL,
    MODEL_LEARNING_WORKFLOW,
    ScanLauncherService,
    map_jobs_to_stages,
    validate_github_api_url,
)
from praecursor.desktop.services.settings import configure_logging, load_settings, read_log_tail, redact_secrets
from praecursor.desktop.theme import apply_theme
from praecursor.desktop.widgets.scan_launcher import MissileLaunchConsole


class _FakeHttpResp:
    def __init__(self, status: int = 200, payload: dict | None = None) -> None:
        self.status = status
        self._body = json.dumps(payload).encode("utf-8") if payload is not None else b""

    def read(self, _n: int = -1) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def _assert_monochrome_pixmap(widget) -> None:
    pixmap = widget.grab()
    assert not pixmap.isNull()
    img: QImage = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    step_x = max(1, img.width() // 28)
    step_y = max(1, img.height() // 28)
    for y in range(0, img.height(), step_y):
        for x in range(0, img.width(), step_x):
            c = img.pixelColor(x, y)
            assert c.red() == c.green() == c.blue(), f"Non-monochrome pixel at ({x},{y}): {c.name()}"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI test")
def test_dpapi_pat_roundtrip_and_zero_secret_leakage(isolated_env):
    svc = ScanLauncherService()
    assert svc.pat_path == isolated_env / "settings" / "gh_dispatch.bin"
    assert svc.has_pat() is False

    fake_pat = "github_pat_11TESTEXAMPLE_ABC123DEF456GHI789JKL012"
    svc.save_pat(fake_pat)
    assert svc.has_pat() is True

    raw = svc.pat_path.read_bytes()
    assert fake_pat.encode("utf-8") not in raw
    with pytest.raises(Exception):
        json.loads(raw.decode("utf-8"))

    assert svc.load_pat() == fake_pat

    configure_logging()
    logging.getLogger("praecursor.desktop.scan_launcher").info("Using token Authorization: Bearer %s", fake_pat)
    tail = read_log_tail(20)
    assert fake_pat not in tail
    assert "[REDACTED]" in tail
    assert fake_pat not in redact_secrets(f"raw={fake_pat}")

    svc.clear_pat()
    assert svc.has_pat() is False
    assert svc.load_pat() is None


def test_github_api_url_allowlist():
    ok = validate_github_api_url(DISPATCH_URL)
    assert ok == DISPATCH_URL

    for bad in (
        "http://api.github.com/repos/ahmedwalidd09/Praecursor-EGX/actions/runs",
        "https://evil.example/repos/ahmedwalidd09/Praecursor-EGX/actions/runs",
        "https://api.github.com/repos/other/repo/actions/runs",
        "https://user:pass@api.github.com/repos/ahmedwalidd09/Praecursor-EGX/actions/runs",
        "https://api.github.com/repos/ahmedwalidd09/Praecursor-EGX/actions/../contents",
    ):
        with pytest.raises(ValueError):
            validate_github_api_url(bad)


def test_preflight_collision_lock_prevents_duplicate_dispatch(isolated_env, monkeypatch):
    svc = ScanLauncherService()
    svc.save_pat("github_pat_11FAKE_LOCK_TEST_TOKEN_999999999999")
    recorded_methods: list[tuple[str, str]] = []

    def fake_open(req, timeout=12.0):
        recorded_methods.append((req.get_method(), req.full_url))
        if f"/workflows/{DAILY_SCAN_WORKFLOW}/runs" in req.full_url:
            return _FakeHttpResp(200, {"workflow_runs": []})
        if f"/workflows/{MODEL_LEARNING_WORKFLOW}/runs" in req.full_url:
            return _FakeHttpResp(
                200,
                {
                    "workflow_runs": [
                        {
                            "id": 987654321,
                            "run_number": 88,
                            "name": "Outcome learning",
                            "status": "in_progress",
                            "created_at": "2026-12-07T08:00:00Z",
                            "html_url": "https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/987654321",
                        }
                    ]
                },
            )
        raise AssertionError(f"Unexpected HTTP call: {req.get_method()} {req.full_url}")

    monkeypatch.setattr(sl_mod, "_open_request", fake_open)
    res = svc.dispatch_daily_scan(dry_run=False)
    assert res["locked"] is True
    assert res["dispatched"] is False
    assert res["state"] == "locked"
    assert res["lock_reason"] == "LOCKED // CLOUD WRITER ACTIVE"
    assert res["workflow"] == MODEL_LEARNING_WORKFLOW
    assert res["run_id"] == 987654321
    assert all(method == "GET" for method, _ in recorded_methods)


@pytest.mark.parametrize("dry_run", [True, False])
def test_dispatch_daily_scan_payload_and_headers(isolated_env, monkeypatch, dry_run):
    svc = ScanLauncherService()
    secret_pat = "github_pat_11DISPATCH_TEST_TOKEN_ABCDEF012345"
    svc.save_pat(secret_pat)
    posts: list[dict] = []

    def fake_open(req, timeout=12.0):
        if req.get_method() == "GET":
            return _FakeHttpResp(200, {"workflow_runs": [{"id": 111, "status": "completed", "conclusion": "success"}]})
        if req.get_method() == "POST":
            posts.append(
                {
                    "url": req.full_url,
                    "auth": req.get_header("Authorization"),
                    "body": json.loads(req.data.decode("utf-8")),
                }
            )
            return _FakeHttpResp(204, None)
        raise AssertionError("Unexpected method")

    monkeypatch.setattr(sl_mod, "_open_request", fake_open)
    res = svc.dispatch_daily_scan(dry_run=dry_run)
    assert res["dispatched"] is True
    assert res["locked"] is False
    assert res["state"] == "dispatched"
    assert len(posts) == 1
    assert posts[0]["url"] == DISPATCH_URL
    assert posts[0]["auth"] == f"Bearer {secret_pat}"
    assert posts[0]["body"] == {
        "ref": "main",
        "inputs": {
            "scheduled": "false",
            "recovery": "false",
            "force": "true",
            "dry_run_telegram": "true" if dry_run else "false",
        },
    }


def test_map_jobs_to_stages_progression_dry_run_and_failure():
    now = datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone.utc)

    # 1. Queued initial state
    q_map = map_jobs_to_stages([], run_status="queued", now_utc=now)
    assert q_map["progress"] == 5.0
    assert q_map["stages"][0]["status"] == "active"

    # 2. DB Restore active
    restore_jobs = [
        {
            "name": "Scan & Deliver Next-Session Candidates",
            "steps": [
                {"name": "Checkout Repository", "status": "completed", "conclusion": "success", "started_at": "2026-12-07T09:58:00Z"},
                {"name": "Restore Database State", "status": "in_progress", "started_at": "2026-12-07T09:59:10Z"},
            ],
        }
    ]
    r_map = map_jobs_to_stages(restore_jobs, run_status="in_progress", now_utc=now)
    assert r_map["stages"][0]["status"] == "active"
    assert r_map["progress"] < 20.0

    # 3. Price Consensus (<60s into Execute Autonomous Daily Pipeline)
    early_pipeline = [
        {
            "name": "Scan & Deliver Next-Session Candidates",
            "steps": [
                {"name": "Restore Database State", "status": "completed", "conclusion": "success"},
                {"name": "Execute Autonomous Daily Pipeline", "status": "in_progress", "started_at": (now - timedelta(seconds=25)).isoformat()},
            ],
        }
    ]
    p_map = map_jobs_to_stages(early_pipeline, run_status="in_progress", now_utc=now)
    assert p_map["stages"][0]["status"] == "completed"
    assert p_map["stages"][1]["status"] == "active"
    assert 20.0 <= p_map["progress"] < 40.0

    # 4. 55-Factor Score (>=60s into Execute Autonomous Daily Pipeline)
    late_pipeline = [
        {
            "name": "Scan & Deliver Next-Session Candidates",
            "steps": [
                {"name": "Restore Database State", "status": "completed", "conclusion": "success"},
                {"name": "Execute Autonomous Daily Pipeline", "status": "in_progress", "started_at": (now - timedelta(seconds=95)).isoformat()},
            ],
        }
    ]
    s_map = map_jobs_to_stages(late_pipeline, run_status="in_progress", now_utc=now)
    assert s_map["stages"][1]["status"] == "completed"
    assert s_map["stages"][2]["status"] == "active"
    assert 40.0 <= s_map["progress"] < 60.0

    # 5. Completed live
    done_jobs = [
        {
            "name": "Scan & Deliver Next-Session Candidates",
            "steps": [
                {"name": "Restore Database State", "status": "completed", "conclusion": "success"},
                {"name": "Execute Autonomous Daily Pipeline", "status": "completed", "conclusion": "success"},
                {"name": "Build and Publish Pre-Projected Workspace Snapshot", "status": "completed", "conclusion": "success"},
            ],
        }
    ]
    live_done = map_jobs_to_stages(done_jobs, run_status="completed", run_conclusion="success", dry_run=False, now_utc=now)
    assert live_done["progress"] == 100.0
    assert all(s["status"] == "completed" for s in live_done["stages"])

    # 6. Completed dry-run marks snapshot persist + Telegram skipped
    dry_jobs = [
        {
            "name": "Scan & Deliver Next-Session Candidates",
            "steps": [
                {"name": "Restore Database State", "status": "completed", "conclusion": "success"},
                {"name": "Execute Autonomous Daily Pipeline", "status": "completed", "conclusion": "success"},
                {"name": "Persist Updated Database to GitHub Release", "status": "completed", "conclusion": "skipped"},
                {"name": "Build and Publish Pre-Projected Workspace Snapshot", "status": "completed", "conclusion": "skipped"},
            ],
        }
    ]
    dry_done = map_jobs_to_stages(dry_jobs, run_status="completed", run_conclusion="success", dry_run=True, now_utc=now)
    assert dry_done["progress"] == 100.0
    assert dry_done["stages"][3]["status"] == "skipped"
    assert dry_done["stages"][4]["status"] == "skipped"

    # 7. Failed step
    fail_jobs = [
        {
            "name": "Scan & Deliver Next-Session Candidates",
            "steps": [
                {"name": "Restore Database State", "status": "completed", "conclusion": "failure"},
            ],
        }
    ]
    f_map = map_jobs_to_stages(fail_jobs, run_status="completed", run_conclusion="failure", now_utc=now)
    assert f_map["stages"][0]["status"] == "failed"


def test_missile_launch_console_safety_lock_and_controls(qt_app):
    console = MissileLaunchConsole(pat_configured=False, reduced_motion=True)
    console.resize(960, 390)
    console.show()
    qt_app.processEvents()
    try:
        fired: list[bool] = []
        console.launchRequested.connect(fired.append)

        # Starts closed, PAT bar hidden, and cannot fire
        assert console.is_cover_open() is False
        assert console.can_fire() is False
        assert console.pat_setup_bar.isHidden() is True

        # Clicking trigger unit without PAT opens inline PAT setup bar and never fires
        QTest.mouseClick(console.trigger_unit, Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        assert console.pat_setup_bar.isHidden() is False
        assert console.is_cover_open() is False
        assert console.fire_if_armed() is False
        assert fired == []

        # Configure PAT -> cover still closed until opened
        console.set_pat_configured(True)
        qt_app.processEvents()
        assert console.pat_setup_bar.isHidden() is True
        assert console.can_fire() is False
        assert console.fire_if_armed() is False

        # Open cover -> armed -> toggle DRY RUN / LIVE -> fire
        console.set_cover_open(True, animate=False)
        qt_app.processEvents()
        assert console.is_cover_open() is True
        assert console.can_fire() is True

        console.set_dry_run(True)
        assert console.is_dry_run() is True
        assert "DRY RUN" in console.warning_badge.text()

        assert console.fire_if_armed() is True
        assert fired == [True]

        # Collision lock disables firing even if attempted
        console.update_scan_state(
            {
                "state": "locked",
                "status": "in_progress",
                "locked": True,
                "workflow": MODEL_LEARNING_WORKFLOW,
                "progress": 42.0,
            }
        )
        qt_app.processEvents()
        assert console.is_cover_open() is False
        assert console.can_fire() is False
        assert console.fire_if_armed() is False
        assert fired == [True]

        _assert_monochrome_pixmap(console)
    finally:
        console.close()
        console.deleteLater()
        qt_app.processEvents()


def test_controller_polling_auto_refresh_and_clean_shutdown(qt_app, isolated_env, sample_snapshot):
    workspace_force_calls = 0

    class _FakeWorkspaceSvc:
        def read_cached_only(self):
            return sample_snapshot

        def fetch_snapshot(self, force=False):
            nonlocal workspace_force_calls
            if force:
                workspace_force_calls += 1
            return sample_snapshot

        def clear_cache(self):
            pass

    class _FakeNewsSvc:
        cache_path = isolated_env / "cache" / "news.json"

        def read_cached_only(self):
            return {"status": "Cached", "items": []}

        def fetch_news(self, force=False):
            return {"status": "Live", "items": []}

        def clear_cache(self):
            pass

    class _FakeLauncherSvc:
        def __init__(self):
            self.cancelled = False
            self.poll_step = 0

        def has_pat(self):
            return True

        def reset_cancel(self):
            self.cancelled = False

        def cancel(self):
            self.cancelled = True

        def dispatch_daily_scan(self, dry_run=False):
            return {
                "state": "dispatched",
                "dispatched": True,
                "locked": False,
                "workflow": DAILY_SCAN_WORKFLOW,
                "run_id": None,
                "status": "queued",
                "dry_run": dry_run,
                "dispatched_at": "2026-12-07T10:00:00Z",
                "started_at": "2026-12-07T10:00:00Z",
                "progress": 5.0,
                "stages": map_jobs_to_stages([], run_status="queued", dry_run=dry_run)["stages"],
                "telemetry_entries": [{"timestamp": "10:00:00", "tag": "DISPATCH", "message": "DISPATCHED", "status": "active", "progress": 25.0}],
            }

        def poll_run_progress(self, **_kwargs):
            self.poll_step += 1
            if self.poll_step == 1:
                return {
                    "state": "running",
                    "workflow": DAILY_SCAN_WORKFLOW,
                    "run_id": 555001,
                    "status": "in_progress",
                    "dry_run": False,
                    "locked": False,
                    "started_at": "2026-12-07T10:00:05Z",
                    "progress": 45.0,
                    "stages": map_jobs_to_stages([], run_status="in_progress")["stages"],
                    "telemetry_entries": [{"timestamp": "10:00:05", "tag": "SCORE", "message": "55-FACTOR SCORE", "status": "active", "progress": 55.0}],
                }
            return {
                "state": "completed",
                "workflow": DAILY_SCAN_WORKFLOW,
                "run_id": 555001,
                "status": "completed",
                "conclusion": "success",
                "dry_run": False,
                "locked": False,
                "started_at": "2026-12-07T10:00:05Z",
                "progress": 100.0,
                "stages": map_jobs_to_stages([], run_status="completed", run_conclusion="success")["stages"],
                "telemetry_entries": [{"timestamp": "10:02:00", "tag": "DONE", "message": "COMPLETE", "status": "completed", "progress": 100.0}],
            }

    settings, _ = load_settings()
    apply_theme(qt_app)
    launcher = _FakeLauncherSvc()
    ctrl = WorkspaceController(_FakeWorkspaceSvc(), _FakeNewsSvc(), scan_launcher_service=launcher)
    win = MainWindow(settings, ctrl)
    try:
        completed_events: list[dict] = []
        ctrl.scanCompleted.connect(completed_events.append)

        # Fire live scan -> updates header + Overview Launch Bay + Operations console
        ctrl.fire_cloud_scan(dry_run=False)
        ctrl._pool.waitForDone(1500)
        qt_app.processEvents()
        assert ctrl._scan_poll_timer.isActive() is True
        assert "SCAN //" in win.arm_launch_btn.text()
        ov = win._pages["overview"]
        assert "SCAN //" in ov.launch_status_badge.text()

        # First poll: in_progress
        ctrl._poll_active_scan()
        ctrl._pool.waitForDone(1500)
        qt_app.processEvents()
        assert ctrl._tracked_scan_run_id == 555001

        # Second poll: completed -> stops timer, emits scanCompleted, forces snapshot refresh
        ctrl._poll_active_scan()
        ctrl._pool.waitForDone(1500)
        qt_app.processEvents()
        ctrl._pool.waitForDone(1500)
        qt_app.processEvents()
        assert ctrl._scan_poll_timer.isActive() is False
        assert len(completed_events) == 1
        assert workspace_force_calls >= 1
        assert win.arm_launch_btn.text() == "ARM / LAUNCH SCAN"
    finally:
        win.close()
        ctrl.shutdown(timeout_ms=1000)
        win.deleteLater()
        qt_app.processEvents()
        assert launcher.cancelled is True


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI test")
def test_scan_launcher_test_pat_and_settings_sync(qt_app, isolated_env, monkeypatch, sample_snapshot):
    from urllib.error import HTTPError
    from io import BytesIO

    svc = ScanLauncherService()
    missing = svc.test_pat()
    assert missing["ok"] is False
    assert missing["status"] == "missing"

    secret_pat = "github_pat_11TEST_CHECK_999999999999999999999"
    svc.save_pat(secret_pat)

    # HTTP 200 workflow GET -> verified, zero plaintext token echoed
    monkeypatch.setattr(
        sl_mod,
        "_open_request",
        lambda req, timeout=12.0: _FakeHttpResp(200, {"name": "Daily EGX Scan", "state": "active"}),
    )
    ok_res = svc.test_pat()
    assert ok_res["ok"] is True
    assert ok_res["status"] == "ok"
    assert secret_pat not in str(ok_res)

    # HTTP 401 -> unauthorized
    def _raise_401(req, timeout=12.0):
        raise HTTPError(req.full_url, 401, "Unauthorized", {}, BytesIO(b"{}"))

    monkeypatch.setattr(sl_mod, "_open_request", _raise_401)
    unauth = svc.test_pat()
    assert unauth["ok"] is False
    assert unauth["status"] == "unauthorized"
    assert secret_pat not in str(unauth)

    # Network error containing secret -> redacted
    def _raise_err(req, timeout=12.0):
        raise OSError(f"Network error with Bearer {secret_pat}")

    monkeypatch.setattr(sl_mod, "_open_request", _raise_err)
    net_err = svc.test_pat()
    assert net_err["ok"] is False
    assert secret_pat not in str(net_err)

    # MainWindow + SettingsPage + OperationsPage PAT save/test/clear zero-echo sync
    monkeypatch.setattr(
        sl_mod,
        "_open_request",
        lambda req, timeout=12.0: _FakeHttpResp(200, {"name": "Daily EGX Scan", "state": "active"}),
    )
    svc.clear_pat()
    settings, _ = load_settings()
    apply_theme(qt_app)

    class _NoopWS:
        def read_cached_only(self):
            return sample_snapshot

        def fetch_snapshot(self, force=False):
            return sample_snapshot

        def clear_cache(self):
            pass

    class _NoopNews:
        cache_path = isolated_env / "cache" / "news.json"

        def read_cached_only(self):
            return None

        def fetch_news(self, force=False):
            return {"status": "ok", "items": []}

        def clear_cache(self):
            pass

    ctrl = WorkspaceController(_NoopWS(), _NoopNews(), scan_launcher_service=svc)
    win = MainWindow(settings, ctrl)
    try:
        sp = win._pages["settings"]
        op = win._pages["operations"]
        assert svc.has_pat() is False
        assert op.launch_console._pat_configured is False

        sp.pat_input.setText(secret_pat)
        sp.pat_save_btn.click()
        qt_app.processEvents()
        assert sp.pat_input.text() == ""
        assert svc.has_pat() is True
        assert op.launch_console._pat_configured is True
        assert sp.pat_test_btn.isEnabled() is True

        sp.pat_test_btn.click()
        ctrl._pool.waitForDone(1500)
        qt_app.processEvents()
        assert "VERIFIED" in sp.pat_status_label.text()
        assert secret_pat not in sp.pat_status_label.text()

        sp.pat_clear_btn.click()
        qt_app.processEvents()
        assert svc.has_pat() is False
        assert op.launch_console._pat_configured is False
    finally:
        win.close()
        ctrl.shutdown(timeout_ms=1000)
        win.deleteLater()
        qt_app.processEvents()
