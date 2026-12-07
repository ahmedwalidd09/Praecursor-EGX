"""Unit tests for pure PySide6 tactical FUI primitives and NumPy 3D wireframes."""

from __future__ import annotations

import sys
import pytest

pytest.importorskip("PySide6")
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from praecursor.desktop.widgets.fui_primitives import (
    ChamferedFrame,
    ChevronFlowWidget,
    HazardBadge,
    RadialArcGauge,
    SegmentedBar,
)
from praecursor.desktop.widgets.fui_wireframe import HarmonicWaveWidget, Wireframe3DWidget


def _assert_monochrome_pixmap(widget: QWidget) -> None:
    pixmap = widget.grab()
    assert not pixmap.isNull()
    assert pixmap.width() > 0 and pixmap.height() > 0
    img: QImage = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    step_x = max(1, img.width() // 24)
    step_y = max(1, img.height() // 24)
    for y in range(0, img.height(), step_y):
        for x in range(0, img.width(), step_x):
            c = img.pixelColor(x, y)
            assert c.red() == c.green() == c.blue(), f"Non-monochrome pixel at ({x},{y}): {c.name()}"


def test_chamfered_frame_variants_and_offscreen_paint(qt_app):
    frame = ChamferedFrame(
        "DATA SCANNING // CLOUD LAUNCH CONTROL",
        hazard_stripes=True,
        corner_brackets=True,
        active=True,
    )
    layout = QVBoxLayout(frame)
    layout.addWidget(QLabel("TELEMETRY BODY"))
    frame.resize(420, 180)
    frame.show()
    qt_app.processEvents()
    try:
        _assert_monochrome_pixmap(frame)
        frame.set_active(False)
        frame.set_hazard_stripes(False)
        frame.set_corner_brackets(False)
        qt_app.processEvents()
        _assert_monochrome_pixmap(frame)
    finally:
        frame.close()
        frame.deleteLater()
        qt_app.processEvents()


def test_segmented_bar_and_radial_gauge_reduced_motion(qt_app):
    bar = SegmentedBar(segments=20, value=0.0, reduced_motion=True)
    bar.resize(260, 28)
    bar.show()
    qt_app.processEvents()
    try:
        bar.set_value(64.0)
        assert bar.display_value() == pytest.approx(64.0)
        assert bar.is_animating() is False
        _assert_monochrome_pixmap(bar)

        bar.set_reduced_motion(False)
        bar.set_value(90.0)
        assert bar.is_animating() is True
        bar.hide()
        qt_app.processEvents()
        assert bar.is_animating() is False
    finally:
        bar.close()
        bar.deleteLater()
        qt_app.processEvents()

    gauge_180 = RadialArcGauge(value=25.0, span_degrees=180.0, caption="CONFIDENCE", reduced_motion=True)
    gauge_220 = RadialArcGauge(value=50.0, span_degrees=220.0, caption="BREADTH", reduced_motion=False)
    gauge_180.resize(200, 140)
    gauge_220.resize(200, 140)
    gauge_180.show()
    gauge_220.show()
    qt_app.processEvents()
    try:
        gauge_180.set_value(75.0)
        assert gauge_180.display_value() == pytest.approx(75.0)
        assert gauge_180.is_animating() is False
        _assert_monochrome_pixmap(gauge_180)

        gauge_220.set_value(82.0)
        assert gauge_220.is_animating() is True
        _assert_monochrome_pixmap(gauge_220)
        gauge_220.hide()
        qt_app.processEvents()
        assert gauge_220.is_animating() is False
    finally:
        gauge_180.close()
        gauge_220.close()
        gauge_180.deleteLater()
        gauge_220.deleteLater()
        qt_app.processEvents()


def test_hazard_badge_offscreen_paint(qt_app):
    badge = HazardBadge("WARNING // LIVE CLOUD DISPATCH", "GITHUB ACTIONS WORKFLOW", show_icon=True)
    badge.resize(300, 56)
    badge.show()
    qt_app.processEvents()
    try:
        _assert_monochrome_pixmap(badge)
        badge.set_text("ARMED", "DRY RUN")
        qt_app.processEvents()
        _assert_monochrome_pixmap(badge)
    finally:
        badge.close()
        badge.deleteLater()
        qt_app.processEvents()


def test_animated_chevrons_and_wireframes_pause_when_hidden_minimized_or_reduced(qt_app):
    host = QWidget()
    layout = QVBoxLayout(host)
    chev = ChevronFlowWidget(count=6, active=True, reduced_motion=False)
    wire = Wireframe3DWidget(mode="torus", reduced_motion=False)
    wave = HarmonicWaveWidget(strands=9, reduced_motion=False)
    layout.addWidget(chev)
    layout.addWidget(wire)
    layout.addWidget(wave)
    host.resize(360, 420)
    host.show()
    qt_app.processEvents()
    try:
        assert chev.is_animating() is True
        assert wire.is_animating() is True
        assert wave.is_animating() is True

        # Render all 3 wireframe modes and advance phase/angle
        for mode in ("torus", "sphere_grid", "terrain_mesh"):
            wire.set_mode(mode)
            wire.step_angle(0.2)
            qt_app.processEvents()
            _assert_monochrome_pixmap(wire)

        wave.step_phase(0.3)
        chev.step_phase(0.5)
        qt_app.processEvents()
        _assert_monochrome_pixmap(wave)
        _assert_monochrome_pixmap(chev)

        # Hide pauses timers
        host.hide()
        qt_app.processEvents()
        assert chev.is_animating() is False
        assert wire.is_animating() is False
        assert wave.is_animating() is False

        # Show resumes timers
        host.show()
        qt_app.processEvents()
        assert chev.is_animating() is True
        assert wire.is_animating() is True
        assert wave.is_animating() is True

        # Window minimized pauses timers
        for w in (chev, wire, wave):
            w.set_window_minimized(True)
        assert chev.is_animating() is False
        assert wire.is_animating() is False
        assert wave.is_animating() is False

        for w in (chev, wire, wave):
            w.set_window_minimized(False)
        assert chev.is_animating() is True
        assert wire.is_animating() is True
        assert wave.is_animating() is True

        # Reduced motion disables timers even while visible
        for w in (chev, wire, wave):
            w.set_reduced_motion(True)
        assert chev.is_animating() is False
        assert wire.is_animating() is False
        assert wave.is_animating() is False

        assert "PySide6.QtWebEngineWidgets" not in sys.modules
        assert "PySide6.QtOpenGLWidgets" not in sys.modules
    finally:
        host.close()
        host.deleteLater()
        qt_app.processEvents()


def test_part4_fui_widgets_and_pages_monochrome_plus_settings_propagation(qt_app, isolated_env, sample_snapshot, sample_news):
    from praecursor.desktop.controllers.workspace import WorkspaceController
    from praecursor.desktop.main_window import MainWindow
    from praecursor.desktop.services.settings import load_settings
    from praecursor.desktop.theme import apply_theme
    from praecursor.desktop.widgets.access_dialog import AccessGateDialog
    from praecursor.desktop.widgets.command_palette import CommandPalette
    from praecursor.desktop.widgets.state_panel import StatePanel

    panel = StatePanel("OFFLINE SNAPSHOT", "Using validated local cache.", action_label="Retry Sync")
    panel.resize(420, 160)
    panel.show()
    qt_app.processEvents()
    try:
        _assert_monochrome_pixmap(panel)
    finally:
        panel.close()
        panel.deleteLater()

    palette = CommandPalette()
    palette.populate(sample_snapshot["signals"])
    palette.resize(560, 400)
    palette.show()
    qt_app.processEvents()
    try:
        _assert_monochrome_pixmap(palette)
        assert palette.results_list.count() > 0
    finally:
        palette.close()
        palette.deleteLater()

    dlg = AccessGateDialog(license_path=isolated_env / "settings" / "whitelist.lic")
    dlg.show()
    qt_app.processEvents()
    try:
        assert dlg.windowTitle() == "Praecursor — Device Authorization"
        _assert_monochrome_pixmap(dlg)
    finally:
        dlg.close()
        dlg.deleteLater()

    settings, _ = load_settings()
    settings.reduced_motion = False
    settings.chart_theme = "tactical_dark"
    apply_theme(qt_app)
    ctrl = WorkspaceController()
    win = MainWindow(settings, ctrl)
    ctrl.workspaceLoaded.emit(sample_snapshot)
    ctrl.newsLoaded.emit(sample_news)
    win.resize(1360, 860)
    win.show()
    qt_app.processEvents()
    try:
        for route_id in ("research", "news", "settings"):
            win.navigate_to(route_id)
            qt_app.processEvents()
            _assert_monochrome_pixmap(win._pages[route_id])

        # SettingsPage reduced_motion + chart_theme propagate live across the workbench
        sp = win._pages["settings"]
        sp.reduced_motion_check.setChecked(True)
        sp.chart_theme_combo.setCurrentIndex(1)  # Paper Silver (#E5E5E5)
        qt_app.processEvents()
        assert win.settings.reduced_motion is True
        assert win.settings.chart_theme == "paper_light"
        assert win._pages["research"].terrain_mesh.is_animating() is False
        assert win._pages["candidates"].chart.chart_theme() == "paper_light"
        assert win._pages["history"].chart.chart_theme() == "paper_light"
    finally:
        win.close()
        ctrl.shutdown(timeout_ms=1000)
        win.deleteLater()
        qt_app.processEvents()
