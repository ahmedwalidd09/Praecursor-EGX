"""Tests for candidate/history models, CSV formula neutralization, and native OHLCV chart."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from praecursor.desktop.models.candidates import (
    CandidatesFilterProxyModel,
    CandidatesTableModel,
    fmt_num,
)
from praecursor.desktop.models.history import (
    HistoryTableModel,
    escape_csv_cell,
    export_history_csv,
)
from praecursor.desktop.pages.candidates import CandidatesPage
from praecursor.desktop.services.settings import load_settings
from praecursor.desktop.widgets.price_chart import (
    PriceChartWidget,
    compute_price_domain,
    detect_gap_indices,
)


def test_saved_repeat_and_signal_text_do_not_inherit_an_older_paper_order(qt_app, isolated_env, sample_snapshot):
    from praecursor.desktop.models.candidates import (
        paper_eligibility_map, paper_eligibility_text, shortlist_eligibility_text,
    )

    saved = sample_snapshot
    row = saved["signals"][0]
    row.update(candidate_rank=1, shortlist={"status": "verified", "currency": "EGP", "repeat": True, "exclusion": None},
               selection_reasons=["Trend", "Repeat from 2026-11-26"],
               next_day_reasons="Volume resistance observed; Stop below support")
    old = dict(session="2026-11-26", symbol=row["symbol"], decision="watch_only", reasons=["old order"])
    saved["paper"] = dict(session=old["session"], orders=[old])
    assert shortlist_eligibility_text(row) == "Selected (repeat)"
    assert paper_eligibility_text(row, paper_eligibility_map(saved), saved["target_session"]) == "Not in paper log"
    page = CandidatesPage(load_settings()[0])
    page.update_snapshot(saved)
    page.select_symbol(row["symbol"])
    detail = page.detail.reasons_body.text()
    assert "Repeat from 2026-11-26" in detail
    assert "Volume resistance observed" in detail and "Stop below support" in detail
    assert "old order" not in detail and "Watch only" not in detail
    row["shortlist"]["repeat"] = False
    assert shortlist_eligibility_text(row) == "Selected (new)"
    assert "Watch only" in paper_eligibility_text(row, paper_eligibility_map(saved), old["session"])
    row["candidate_rank"] = None
    assert shortlist_eligibility_text(row) == "Eligible"
    page.close()


def test_fmt_num_and_numeric_sorting(sample_snapshot):
    assert fmt_num(None) == "—"
    assert fmt_num(float("nan")) == "—"
    assert fmt_num(True) == "—"
    assert fmt_num(85.125, 2) == "85.12"

    model = CandidatesTableModel()
    model.set_rows(sample_snapshot["signals"])
    proxy = CandidatesFilterProxyModel()
    proxy.setSourceModel(model)
    proxy.sort(4, Qt.SortOrder.DescendingOrder)  # ND Score descending

    symbols_desc = [proxy.index(r, 1).data() for r in range(proxy.rowCount())]
    assert symbols_desc == ["COMI", "TMGH", "EFID"]


def test_candidate_selection_preserved_across_sort_and_refresh(qt_app, isolated_env, sample_snapshot):
    settings, _ = load_settings()
    page = CandidatesPage(settings)
    page.update_snapshot(sample_snapshot)
    page.select_symbol("TMGH")
    assert page._selected_symbol == "TMGH"

    # Re-sort by ND Score ascending and refresh snapshot -> selection remains TMGH
    page.table.sortByColumn(4, Qt.SortOrder.AscendingOrder)
    page.update_snapshot(sample_snapshot)
    assert page._selected_symbol == "TMGH"


def test_csv_formula_escaping_prevents_injection(tmp_path):
    assert escape_csv_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert escape_csv_cell("+1+1") == "'+1+1"
    assert escape_csv_cell("-A1+B2") == "'-A1+B2"
    assert escape_csv_cell("@SUM(1,2)") == "'@SUM(1,2)"
    assert escape_csv_cell("\t=1+2") == "'\t=1+2"
    assert escape_csv_cell(" =1+2") == "' =1+2"
    assert escape_csv_cell(-2.37) == "-2.37"
    assert escape_csv_cell("-2.37") == "-2.37"

    out_csv = tmp_path / "hist.csv"
    export_history_csv([{"symbol": "=BAD", "net_return_pct": -1.5, "status": "+HACK"}], out_csv)
    content = out_csv.read_text(encoding="utf-8")
    assert "'=BAD" in content
    assert "'+HACK" in content
    assert "-1.5" in content


def test_chart_gap_detection_cutoff_shadow_and_png(qt_app, isolated_env, sample_snapshot, tmp_path):
    bars = sample_snapshot["charts"]["COMI"]
    # 2026-11-19 -> 2026-11-23 skips Sunday 2026-11-22 (index 2)
    gaps = detect_gap_indices(bars)
    assert 2 in gaps

    p_min, p_max = compute_price_domain(bars[:4], [87.2, None])
    assert p_min < 79.4 and p_max > 87.2

    chart = PriceChartWidget(default_bars=60)
    comi = sample_snapshot["signals"][0]
    chart.set_chart_context(
        symbol="COMI",
        bars=bars,
        latest_close=comi["latest_close"],
        target=comi["next_day_target"],
        stop_loss=comi["next_day_stop_loss"],
        adaptive_levels=comi["adaptive_levels"],
        cutoff_session="2026-11-26",
        policy="rank-top5-v2",
        source_mode="Cloud snapshot",
    )
    # Shadow hidden by default, future outcome bar hidden by default
    assert chart.shadow_toggle.isChecked() is False
    assert all(str(b[0]) <= "2026-11-26" for b in chart.canvas.visible_bars())

    # Toggle Outcome review shows 2026-11-29 later bar
    chart.later_bars_toggle.setChecked(True)
    assert any(str(b[0]) == "2026-11-29" for b in chart.canvas.visible_bars())

    # Keyboard cursor navigation updates accessible bar description & Escape clears
    QTest.keyClick(chart.canvas, Qt.Key.Key_Home)
    assert chart.canvas.current_bar()[0] == "2026-11-18"
    QTest.keyClick(chart.canvas, Qt.Key.Key_Right)
    assert chart.canvas.current_bar()[0] == "2026-11-19"
    QTest.keyClick(chart.canvas, Qt.Key.Key_Escape)
    assert chart.canvas._cursor_idx is None

    png_path = tmp_path / "comi.png"
    chart.export_png_to_path(png_path)
    assert png_path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_chart_tactical_dark_and_paper_light_themes_plus_wireframe_metrics(qt_app, sample_snapshot, tmp_path):
    from PySide6.QtGui import QImage

    from praecursor.desktop.widgets.fui_wireframe import HarmonicWaveWidget, Wireframe3DWidget

    bars = [list(b[:6]) + [2] for b in sample_snapshot["charts"]["COMI"]]
    comi = sample_snapshot["signals"][0]

    chart = PriceChartWidget(default_bars=60, reduced_motion=True)
    chart.resize(620, 420)
    chart.set_chart_context(
        symbol="COMI",
        bars=bars,
        latest_close=comi["latest_close"],
        target=comi["next_day_target"],
        stop_loss=comi["next_day_stop_loss"],
        currency="EGP",
        policy="rank-top5-v2",
        source_mode="Cloud snapshot",
    )
    chart.show()
    qt_app.processEvents()
    try:
        assert chart.chart_theme() == "tactical_dark"
        assert chart.sources_badge.isVisible() is True
        assert "2 AGREEING SOURCES" in chart.sources_badge._text

        # Reduced motion snaps crosshair without running QVariantAnimation
        QTest.keyClick(chart.canvas, Qt.Key.Key_Home)
        assert chart.canvas.is_animating() is False

        # Verify Tactical Obsidian (#050505) canvas background and strict grayscale
        dark_img: QImage = chart.canvas.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        corner_dark = dark_img.pixelColor(4, 4)
        assert corner_dark.name().lower() == "#050505"
        for y in range(0, dark_img.height(), max(1, dark_img.height() // 20)):
            for x in range(0, dark_img.width(), max(1, dark_img.width() // 20)):
                c = dark_img.pixelColor(x, y)
                assert c.red() == c.green() == c.blue()

        dark_png = tmp_path / "comi_dark.png"
        chart.export_png_to_path(dark_png)
        assert dark_png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

        # Switch live to Paper Light (#E5E5E5)
        chart.set_chart_theme("paper_light")
        qt_app.processEvents()
        assert chart.chart_theme() == "paper_light"
        light_img: QImage = chart.canvas.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        corner_light = light_img.pixelColor(4, 4)
        assert corner_light.name().lower() == "#e5e5e5"

        light_png = tmp_path / "comi_light.png"
        chart.export_png_to_path(light_png)
        assert light_png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    finally:
        chart.close()
        chart.deleteLater()

    wire = Wireframe3DWidget("terrain_mesh", reduced_motion=True)
    wire.resize(220, 140)
    wire.set_terrain_profile([0.9, 0.7, 0.5, 0.8], volatility=0.4)
    assert wire.terrain_profile() == (0.9, 0.7, 0.5, 0.8)
    wire.show()
    wave = HarmonicWaveWidget(strands=9, reduced_motion=True)
    wave.resize(280, 64)
    wave.set_metrics(breadth_ratio=0.72, eligible_ratio=0.65)
    wave.show()
    qt_app.processEvents()
    try:
        for w in (wire, wave):
            img: QImage = w.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
            for y in range(0, img.height(), max(1, img.height() // 16)):
                for x in range(0, img.width(), max(1, img.width() // 16)):
                    c = img.pixelColor(x, y)
                    assert c.red() == c.green() == c.blue()
    finally:
        wire.close()
        wave.close()
        wire.deleteLater()
        wave.deleteLater()
        qt_app.processEvents()
