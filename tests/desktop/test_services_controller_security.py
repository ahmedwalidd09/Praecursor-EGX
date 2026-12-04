"""Tests for settings recovery, log/bundle secret redaction, controller coalescing, and access gate."""

from __future__ import annotations

import logging
import time
import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QRect

from praecursor.desktop.controllers.workspace import WorkspaceController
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
    log.info("Connecting https://api.telegram.org/bot1234567890:SECRET_TOKEN_XYZ/sendMessage bot_token=abc999")
    tail = read_log_tail(20)
    assert "SECRET_TOKEN_XYZ" not in tail
    assert "abc999" not in tail
    assert "[REDACTED]" in tail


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
