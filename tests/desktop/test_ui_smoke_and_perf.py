"""Full UI smoke, layout screenshots capture, resize checks, and latency/memory measurements."""

from __future__ import annotations

import os
from pathlib import Path
from time import perf_counter
import pytest

pytest.importorskip("PySide6")

from praecursor.desktop.controllers.workspace import WorkspaceController
from praecursor.desktop.main_window import MainWindow
from praecursor.desktop.navigation import ROUTES
from praecursor.desktop.services.settings import load_settings
from praecursor.desktop.theme import apply_theme


def test_full_workspaces_render_capture_and_performance(qt_app, isolated_env, sample_snapshot, sample_news):
    settings, _ = load_settings()
    apply_theme(qt_app, density_name=settings.density, text_scale=settings.text_scale)

    ctrl = WorkspaceController()
    t0 = perf_counter()
    win = MainWindow(settings, ctrl)
    ctrl.workspaceLoaded.emit(sample_snapshot)
    ctrl.newsLoaded.emit(sample_news)
    ctrl.operationsLoaded.emit(ctrl.operations_service.read_cached_only())
    win.show()
    qt_app.processEvents()
    launch_ms = (perf_counter() - t0) * 1000.0
    assert launch_ms < 4000.0

    capture_dir = os.environ.get("PRAECURSOR_TEST_CAPTURE_DIR", "").strip()
    out_dir = Path(capture_dir) if capture_dir else isolated_env / "captures"
    out_dir.mkdir(parents=True, exist_ok=True)

    win.resize(1360, 860)
    qt_app.processEvents()

    for route in ROUTES:
        t_sw = perf_counter()
        win.navigate_to(route.route_id)
        if route.route_id == "candidates":
            win._pages["candidates"].select_symbol("COMI")
        qt_app.processEvents()
        sw_ms = (perf_counter() - t_sw) * 1000.0
        assert sw_ms < 500.0
        assert win.grab().save(str(out_dir / f"{route.route_id}.png"), "PNG")

    # Compact breakpoint verification
    from PySide6.QtWidgets import QScrollArea

    win.resize(980, 660)
    qt_app.processEvents()
    assert win.rail.is_collapsed() is True

    for compact_route in ("terminal", "overview", "candidates", "history", "research", "news", "operations", "settings"):
        t_sw = perf_counter()
        win.navigate_to(compact_route)
        qt_app.processEvents()
        assert (perf_counter() - t_sw) * 1000.0 < 500.0
        page = win._pages[compact_route]
        if compact_route == "research":
            for tab_idx in range(page.tabs.count()):
                page.tabs.setCurrentIndex(tab_idx)
                qt_app.processEvents()
                for sc in page.findChildren(QScrollArea):
                    if sc.widget() is not None and sc.isVisible():
                        assert sc.widget().width() <= sc.viewport().width()
        if compact_route == "candidates":
            assert all(s > 0 for s in page.splitter.sizes())
            assert win.grab().save(str(out_dir / "candidates_compact.png"), "PNG")
        if compact_route == "terminal":
            assert all(s > 0 for s in page.splitter.sizes())
            assert win.grab().save(str(out_dir / "terminal_compact.png"), "PNG")
        for sc in page.findChildren(QScrollArea):
            if sc.widget() is not None and sc.isVisible():
                assert sc.widget().width() <= sc.viewport().width()
        if compact_route == "overview":
            assert win.grab().save(str(out_dir / "overview_compact.png"), "PNG")

    t_close = perf_counter()
    win.close()
    close_ms = (perf_counter() - t_close) * 1000.0
    assert close_ms < 2500.0
    win.deleteLater()
    qt_app.processEvents()
