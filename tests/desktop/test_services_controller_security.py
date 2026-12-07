"""Tests for settings recovery, log/bundle secret redaction, controller coalescing, and access gate."""

from __future__ import annotations

import logging
import time
import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QRect

from praecursor.desktop.controllers.workspace import WorkspaceController
from praecursor.desktop.main_window import MainWindow
from praecursor.desktop.services.news import classify_summary_origin, contains_arabic, safe_external_url
from praecursor.desktop.services.operations import OperationsService
from praecursor.desktop.services.settings import (
    DesktopSettings,
    clamp_window_geometry,
    configure_logging,
    load_settings,
    read_log_tail,
    redact_secrets,
    save_settings,
    settings_file_path,
)
from praecursor.desktop.services.updates import (
    OFFLINE_STATUS_TEXT,
    ReleaseUpdateService,
    parse_stable_semver,
    validate_release_url,
)
from praecursor.desktop.widgets.access_dialog import AccessGateDialog, check_desktop_access
from praecursor.security import access_gate


def test_settings_recovery_and_geometry_clamp(qt_app, isolated_env):
    path = settings_file_path()
    path.write_text("{corrupt json!!!", encoding="utf-8")
    recovered, notice = load_settings(path)
    assert notice is not None
    assert recovered.density == "standard"
    assert path.with_suffix(".corrupt.json").exists()

    recovered.density = "compact"
    recovered.text_scale = 1.15
    save_settings(recovered, path)
    reloaded, err = load_settings(path)
    assert err is None
    assert reloaded.density == "compact"
    assert reloaded.text_scale == 1.15

    clamped, _ = clamp_window_geometry({"x": 999999, "y": -5000, "width": 1200, "height": 800})
    assert clamped.width() >= 720
    assert clamped.height() >= 560
    assert clamped.x() < 999999


def test_secret_redaction_in_logs(isolated_env):
    configure_logging()
    log = logging.getLogger("praecursor.desktop.test")
    fake_fg_pat = "github_pat_11ABCDEF0123456789_TESTSECRET9876543210"
    fake_classic_pat = "ghp_0123456789abcdefghijklmnopqrstuvwxyz"
    log.info(
        "Connecting https://api.telegram.org/bot1234567890:SECRET_TOKEN_XYZ/sendMessage "
        "bot_token=abc999 Authorization: Bearer %s token=%s",
        fake_fg_pat,
        fake_classic_pat,
    )
    tail = read_log_tail(20)
    assert "SECRET_TOKEN_XYZ" not in tail
    assert "abc999" not in tail
    assert fake_fg_pat not in tail
    assert fake_classic_pat not in tail
    assert "[REDACTED]" in tail
    red = redact_secrets(f"Authorization: token {fake_classic_pat} and {fake_fg_pat}")
    assert fake_classic_pat not in red
    assert fake_fg_pat not in red
    assert "[REDACTED_GH_PAT]" in red


def test_controller_coalesces_refreshes_and_shuts_down(qt_app, isolated_env, sample_snapshot):
    calls = 0

    class FakeWorkspaceService:
        def read_cached_only(self):
            return None

        def fetch_snapshot(self, force=False):
            nonlocal calls
            calls += 1
            time.sleep(0.05)
            return sample_snapshot

        def clear_cache(self):
            pass

    class FakeNewsService:
        cache_path = isolated_env / "cache" / "news.json"

        def read_cached_only(self):
            return None

        def fetch_news(self, force=False):
            return {"status": "ok", "items": []}

        def clear_cache(self):
            pass

    ctrl = WorkspaceController(FakeWorkspaceService(), FakeNewsService(), OperationsService())
    try:
        ctrl.refresh_workspace(force=True)
        ctrl.refresh_workspace(force=True)
        ctrl.refresh_workspace(force=True)
        ctrl.shutdown(timeout_ms=2500)
        assert calls <= 2
    finally:
        ctrl.shutdown(timeout_ms=1000)


def test_access_gate_isolated_and_telegram_mocked(qt_app, isolated_env, monkeypatch):
    assert check_desktop_access() is False

    lic_path = isolated_env / "settings" / "whitelist.lic"
    monkeypatch.setattr(
        "praecursor.desktop.widgets.access_dialog.get_telegram_credentials",
        lambda: ("123:FAKE_TOKEN", "999"),
    )
    monkeypatch.setattr(
        "praecursor.desktop.widgets.access_dialog.check_telegram_approval",
        lambda entered_pin, bot_token, chat_id, license_path: (
            access_gate.whitelist_current_machine(entered_pin, license_path=license_path),
            "Approved",
        ),
    )

    dlg = AccessGateDialog(license_path=lic_path)
    dlg.pin_input.setText("654321")
    dlg._verify_pin()
    qt_app.processEvents()
    dlg._pool.waitForDone(1500)
    qt_app.processEvents()
    assert lic_path.exists()
    assert check_desktop_access() is True


def test_news_safety_rtl_and_operations_offline(isolated_env):
    assert safe_external_url("https://www.egx.com.eg/en") == "https://www.egx.com.eg/en"
    assert safe_external_url("javascript:alert(1)") is None
    assert safe_external_url("file:///C:/Windows/win.ini") is None
    assert contains_arabic("البورصة المصرية") is True
    assert contains_arabic("Commercial Bank") is False
    assert classify_summary_origin({"summary_kind": "extracted_facts"}) == "Official notice facts"
    assert classify_summary_origin({"summary_kind": "official_excerpt"}) == "Official notice excerpt"
    assert classify_summary_origin({"summary_kind": "official_title_only"}) == "Official notice — title only"
    assert classify_summary_origin({"summary_kind": "personal_rss_excerpt", "local_enriched": True}) == "Publisher excerpt — stored on this device"
    assert classify_summary_origin({"summary_kind": "personal_rss_headline", "local_enriched": True}) == "Publisher headline — stored on this device"
    assert classify_summary_origin({"summary_kind": "cloud_topic_index"}) == "Cloud topic / link index"
    assert classify_summary_origin({"title": "Headline only"}) == "Summary unavailable"

    ops = OperationsService().read_cached_only()
    assert len(ops["rows"]) == 7


def test_release_update_service_semver_url_and_offline_resilience(monkeypatch):
    import json
    from urllib.error import URLError

    assert parse_stable_semver("v0.7.0") == (0, 7, 0)
    assert parse_stable_semver("0.6.0") == (0, 6, 0)
    assert parse_stable_semver("db-latest") is None
    assert parse_stable_semver("models-latest") is None
    assert parse_stable_semver("v0.7.0-rc1") is None
    assert parse_stable_semver("") is None

    valid_url = "https://github.com/ahmedwalidd09/Praecursor-EGX/releases/tag/v0.7.0"
    assert validate_release_url(valid_url) == valid_url
    for bad_url in (
        None,
        "",
        "http://github.com/ahmedwalidd09/Praecursor-EGX/releases/tag/v0.7.0",
        "https://evil.example/ahmedwalidd09/Praecursor-EGX/releases/tag/v0.7.0",
        "https://github.com/otheruser/Praecursor-EGX/releases/tag/v0.7.0",
        "https://github.com/ahmedwalidd09/Praecursor-EGX/releases/../evil",
        "https://user:pass@github.com/ahmedwalidd09/Praecursor-EGX/releases/tag/v0.7.0",
        "javascript:alert(1)",
        "file:///C:/Windows/win.ini",
    ):
        assert validate_release_url(bad_url) is None

    class _FakeResp:
        def __init__(self, raw: bytes) -> None:
            self._raw = raw

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit: int = -1) -> bytes:
            return self._raw[:limit] if limit >= 0 else self._raw

    def _stub_response(payload: object | bytes):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        monkeypatch.setattr(
            "praecursor.desktop.services.updates._open_request",
            lambda req, timeout: _FakeResp(raw),
        )

    svc = ReleaseUpdateService(timeout=5.0, max_bytes=4096, current_version_fn=lambda: "0.6.0")

    # Newer stable version detected
    _stub_response({"tag_name": "v0.7.0", "html_url": valid_url, "draft": False, "prerelease": False})
    newer = svc.check_for_updates()
    assert newer["status"] == "update_available"
    assert newer["update_available"] is True
    assert newer["latest_tag"] == "v0.7.0"
    assert newer["release_url"] == valid_url

    # Up-to-date when equal or older
    _stub_response(
        {
            "tag_name": "v0.6.0",
            "html_url": "https://github.com/ahmedwalidd09/Praecursor-EGX/releases/tag/v0.6.0",
        }
    )
    same = svc.check_for_updates()
    assert same["status"] == "up_to_date"
    assert same["update_available"] is False

    # Malformed / non-semver / prerelease tags rejected gracefully
    for bad_tag in ("db-latest", "models-latest", "v0.7.0-beta.1", "not-a-version"):
        _stub_response({"tag_name": bad_tag, "html_url": valid_url})
        res = svc.check_for_updates()
        assert res["status"] == "unavailable"
        assert res["update_available"] is False
        assert res["status_text"] == OFFLINE_STATUS_TEXT

    # Draft / prerelease flag rejected
    _stub_response({"tag_name": "v0.7.0", "html_url": valid_url, "prerelease": True})
    assert svc.check_for_updates()["status"] == "unavailable"

    # Untrusted release URL rejected even if tag is newer
    _stub_response({"tag_name": "v0.7.0", "html_url": "https://evil.example/v0.7.0"})
    untrusted = svc.check_for_updates()
    assert untrusted["status"] == "unavailable"
    assert untrusted["update_available"] is False
    assert untrusted["release_url"] is None

    # Oversized payload rejected cleanly
    _stub_response(b"{" + b"x" * 5000)
    oversized = svc.check_for_updates()
    assert oversized["status"] == "unavailable"
    assert oversized["status_text"] == OFFLINE_STATUS_TEXT

    # Offline timeout / URLError resilience without raising
    def _raise_timeout(req, timeout):
        raise TimeoutError("timed out")

    monkeypatch.setattr("praecursor.desktop.services.updates._open_request", _raise_timeout)
    timed_out = svc.check_for_updates()
    assert timed_out["status"] == "unavailable"
    assert timed_out["status_text"] == OFFLINE_STATUS_TEXT

    def _raise_url_err(req, timeout):
        raise URLError("offline")

    monkeypatch.setattr("praecursor.desktop.services.updates._open_request", _raise_url_err)
    offline = svc.check_for_updates()
    assert offline["status"] == "unavailable"
    assert offline["status_text"] == OFFLINE_STATUS_TEXT


def test_update_check_ui_banner_dismiss_and_settings_persistence(qt_app, isolated_env):
    class _FakeUpdateService:
        def __init__(self, result: dict) -> None:
            self.result = result
            self.cancelled = False

        def cancel(self) -> None:
            self.cancelled = True

        def reset_cancel(self) -> None:
            self.cancelled = False

        def check_for_updates(self) -> dict:
            return dict(self.result)

    class _NoopWorkspaceService:
        def read_cached_only(self):
            return None

        def fetch_snapshot(self, force=False):
            return None

        def clear_cache(self):
            pass

    class _NoopNewsService:
        cache_path = isolated_env / "cache" / "news.json"

        def read_cached_only(self):
            return None

        def fetch_news(self, force=False):
            return {"status": "ok", "items": []}

        def clear_cache(self):
            pass

    settings = DesktopSettings()
    assert settings.check_updates_on_launch is False
    assert settings.dismissed_release_tag == ""

    fake_updates = _FakeUpdateService(
        {
            "status": "update_available",
            "update_available": True,
            "current_version": "0.6.0",
            "latest_tag": "v0.7.0",
            "release_url": "https://github.com/ahmedwalidd09/Praecursor-EGX/releases/tag/v0.7.0",
            "status_text": "Update available: v0.7.0 (installed v0.6.0)",
        }
    )
    ctrl = WorkspaceController(
        _NoopWorkspaceService(),
        _NoopNewsService(),
        OperationsService(),
        update_service=fake_updates,
    )
    win = MainWindow(settings, ctrl)
    try:
        settings_page = win._pages["settings"]
        assert win.update_banner.isVisible() is False
        assert settings_page.check_updates_launch_check.isChecked() is False

        # Opt-in toggle persists
        settings_page.check_updates_launch_check.setChecked(True)
        qt_app.processEvents()
        reloaded, err = load_settings()
        assert err is None
        assert reloaded.check_updates_on_launch is True

        # Trigger manual check -> shows banner & Settings release button
        settings_page.checkUpdatesRequested.emit()
        ctrl._pool.waitForDone(1500)
        qt_app.processEvents()
        assert win.update_banner.isHidden() is False
        assert "v0.7.0" in win.update_banner_label.text()
        assert settings_page.open_release_btn.isHidden() is False

        # Dismiss banner -> persists dismissed_release_tag & keeps banner hidden for same tag
        win.update_banner_dismiss_btn.click()
        qt_app.processEvents()
        assert win.update_banner.isHidden() is True
        reloaded_after, _ = load_settings()
        assert reloaded_after.dismissed_release_tag == "v0.7.0"

        settings_page.checkUpdatesRequested.emit()
        ctrl._pool.waitForDone(1500)
        qt_app.processEvents()
        assert win.update_banner.isHidden() is True

        # Offline fallback updates status label quietly & keeps banner hidden
        fake_updates.result = {
            "status": "unavailable",
            "update_available": False,
            "latest_tag": None,
            "release_url": None,
            "status_text": OFFLINE_STATUS_TEXT,
        }
        settings_page.checkUpdatesRequested.emit()
        ctrl._pool.waitForDone(1500)
        qt_app.processEvents()
        assert settings_page.update_status_label.text() == OFFLINE_STATUS_TEXT
        assert settings_page.open_release_btn.isHidden() is True
        assert win.update_banner.isHidden() is True
    finally:
        win.close()
        ctrl.shutdown(timeout_ms=1000)
        assert fake_updates.cancelled is True
        win.deleteLater()
        qt_app.processEvents()
