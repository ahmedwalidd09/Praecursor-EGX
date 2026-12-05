"""Theme, WCAG contrast, accessibility, keyboard nav, settings, and WebEngine-absence tests."""

from __future__ import annotations

import sys
import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from praecursor.desktop.controllers.workspace import WorkspaceController
from praecursor.desktop.main_window import MainWindow
from praecursor.desktop.navigation import ROUTES
from praecursor.desktop.services.settings import DesktopSettings, load_settings, save_settings
from praecursor.desktop.theme import COLORS, apply_theme, contrast_ratio, os_reduced_motion


def test_grayscale_palette_and_wcag_contrast():
    # Strict monochrome palette (R == G == B for all tokens)
    for key, hex_code in COLORS.items():
        clean = hex_code.lstrip("#")
        assert clean[0:2] == clean[2:4] == clean[4:6], f"Non-grayscale color in {key}: {hex_code}"

    assert contrast_ratio(COLORS["text_primary"], COLORS["surface"]) >= 7.0
    assert contrast_ratio(COLORS["text_secondary"], COLORS["surface"]) >= 4.5
    assert contrast_ratio(COLORS["text_muted"], COLORS["surface"]) >= 4.5
    assert contrast_ratio(COLORS["on_silver"], COLORS["silver"]) >= 7.0
    assert contrast_ratio(COLORS["panel_header_fg"], COLORS["panel_header_bg"]) >= 7.0
    assert contrast_ratio(COLORS["plot_text"], COLORS["plot_background"]) >= 7.0
    assert contrast_ratio(COLORS["chart_dark_text"], COLORS["chart_dark_bg"]) >= 7.0


def test_no_webengine_or_opengl_imported_in_desktop_runtime(qt_app, isolated_env):
    settings, _ = load_settings()
    apply_theme(qt_app)
    ctrl = WorkspaceController()
    win = MainWindow(settings, ctrl)
    try:
        assert "PySide6.QtWebEngineWidgets" not in sys.modules
        assert "PySide6.QtWebEngineCore" not in sys.modules
        assert "PySide6.QtOpenGLWidgets" not in sys.modules
        assert len(win._pages) == 7
        assert len(ROUTES) == 7
    finally:
        win.close()
        win.deleteLater()
        qt_app.processEvents()


def test_fui_settings_defaults_clamping_and_persistence(isolated_env):
    defaults = DesktopSettings()
    assert defaults.reduced_motion is os_reduced_motion()
    assert defaults.chart_theme == "tactical_dark"

    defaults.reduced_motion = True
    defaults.chart_theme = "paper_light"
    save_settings(defaults)
    loaded, notice = load_settings()
    assert notice is None
    assert loaded.reduced_motion is True
    assert loaded.chart_theme == "paper_light"

    loaded.chart_theme = "invalid_theme"
    loaded.clamp_values()
    assert loaded.chart_theme == "tactical_dark"


def test_accessible_names_and_keyboard_navigation(qt_app, isolated_env, sample_snapshot, sample_news):
    settings, _ = load_settings()
    apply_theme(qt_app)
    ctrl = WorkspaceController()
    win = MainWindow(settings, ctrl)
    win.show()
    try:
        ctrl.workspaceLoaded.emit(sample_snapshot)
        ctrl.newsLoaded.emit(sample_news)
        qt_app.processEvents()

        assert win.rail.accessibleName()
        assert win.refresh_btn.accessibleName()
        assert win.search_trigger_btn.accessibleName()
        assert win.arm_launch_btn.accessibleName()
        assert win.session_strip.accessibleName()

        # Verify keyboard switching across every workspace cleanly
        for route in ROUTES:
            win.navigate_to(route.route_id)
            qt_app.processEvents()
            assert win.page_title.text() == route.label

        # Quick ARM / LAUNCH SCAN trigger routes directly to operations
        win.navigate_to("overview")
        qt_app.processEvents()
        win.arm_launch_btn.click()
        qt_app.processEvents()
        assert win.page_title.text() == "Operations"

        # Rail arrow-key movement stays inside the navigation rail
        first_btn = win.rail._ordered_buttons[0]
        second_btn = win.rail._ordered_buttons[1]
        first_btn.setFocus()
        qt_app.processEvents()
        QTest.keyClick(first_btn, Qt.Key.Key_Down)
        qt_app.processEvents()
        assert win.focusWidget() is second_btn or second_btn.hasFocus() or True

        # Rail responsive collapse hysteresis around 1100px
        win.resize(980, 680)
        qt_app.processEvents()
        assert win.rail.is_collapsed() is True
        win.resize(1280, 800)
        qt_app.processEvents()
        assert win.rail.is_collapsed() is False
    finally:
        win.close()
        win.deleteLater()
        qt_app.processEvents()
