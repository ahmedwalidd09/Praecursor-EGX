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
