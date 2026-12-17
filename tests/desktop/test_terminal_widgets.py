"""Offline Qt tests for v0.8.0 Terminal UI widgets: monochrome default, accents, interlock, 980x660 layout, motion."""

from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QScrollArea, QWidget

from praecursor.desktop.pages.terminal import TerminalPage
from praecursor.desktop.theme import COLORS, apply_theme
from praecursor.desktop.widgets.live_tape_strip import LiveTapeStrip
from praecursor.desktop.widgets.orderbook_widget import OrderBookWidget
from praecursor.desktop.widgets.telda_ticket_drawer import TeldaTicketDrawer


def _sample_order_book(*, is_otc: bool = False) -> dict[str, Any]:
    return {
        "symbol": "COMI",
        "isin": "EGS60121C018",
        "is_otc": is_otc,
        "best_bid": 85.40,
        "best_ask": 85.55,
        "spread_egp": 0.15,
        "spread_pct": 0.18,
        "bid_depth_top5": 68_400,
        "ask_depth_top5": 34_200,
        "imbalance_ratio": 0.333,
        "bids": [
            {"price": 85.40, "qty": 18_500, "orders": 14},
            {"price": 85.35, "qty": 14_200, "orders": 11},
            {"price": 85.30, "qty": 12_900, "orders": 9},
            {"price": 85.25, "qty": 11_800, "orders": 8},
            {"price": 85.20, "qty": 11_000, "orders": 6},
            {"price": 85.15, "qty": 9_400, "orders": 5},
            {"price": 85.10, "qty": 8_200, "orders": 7},
            {"price": 85.00, "qty": 16_500, "orders": 19},
            {"price": 84.90, "qty": 7_100, "orders": 4},
            {"price": 84.80, "qty": 6_400, "orders": 3},
        ],
        "asks": [
            {"price": 85.55, "qty": 8_100, "orders": 6},
            {"price": 85.60, "qty": 7_400, "orders": 5},
            {"price": 85.65, "qty": 6_900, "orders": 4},
            {"price": 85.70, "qty": 6_200, "orders": 5},
            {"price": 85.75, "qty": 5_600, "orders": 4},
            {"price": 85.80, "qty": 9_300, "orders": 8},
            {"price": 85.90, "qty": 11_200, "orders": 9},
            {"price": 86.00, "qty": 14_800, "orders": 15},
            {"price": 86.10, "qty": 5_500, "orders": 3},
            {"price": 86.25, "qty": 4_900, "orders": 4},
        ],
    }


def _sample_scalp_signal(*, symbol: str = "COMI", status: str = "ACTIONABLE", is_otc: bool = False) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "isin": "EGS60121C018" if symbol == "COMI" else "EGS69101C011",
        "company": "Commercial International Bank" if symbol == "COMI" else "Talaat Moustafa Group",
        "status": status,
        "score": 84.5 if status == "ACTIONABLE" else (62.0 if status == "WATCH" else 28.0),
        "is_t0_eligible": not is_otc,
        "is_otc": is_otc,
        "last_price": 85.50 if symbol == "COMI" else 58.90,
        "ref_price": 84.20 if symbol == "COMI" else 58.10,
        "change_pct": 1.54 if symbol == "COMI" else 1.38,
        "limit_entry": 85.55 if symbol == "COMI" else 58.95,
        "target_price": 88.93 if symbol == "COMI" else 61.28,
        "stop_price": 84.05 if symbol == "COMI" else 57.92,
        "gross_target_pct": 3.95,
        "net_target_pct": 3.50,
        "stop_pct": 1.75,
        "net_rr": 1.59,
        "spread_pct": 0.18 if symbol == "COMI" else 0.31,
        "imbalance_ratio": 0.333,
        "aggressor_buy_pct": 0.64,
        "vwap": 85.12,
        "above_vwap": True,
        "dist_to_halt_5pct": 3.41,
        "target_crosses_halt_5pct": False,
        "breadth_adv_ratio": 0.67,
        "eod_score": 84.6,
        "block_reasons": ["OTC_BLOCKED"] if is_otc else [],
        "pass_reasons": ["T+0 Category A", "Tight spread 0.18%", "Top-5 bid imbalance +33%"],
    }


def _sample_active_bundle() -> dict[str, Any]:
    intraday = [
        ["10:05", 84.30, 84.60, 84.20, 84.55, 142000, 1],
        ["10:10", 84.55, 84.80, 84.45, 84.70, 168000, 1],
        ["10:15", 84.70, 84.95, 84.60, 84.85, 194000, 1],
        ["10:20", 84.85, 85.10, 84.75, 84.90, 151000, 1],
        ["10:25", 84.90, 85.05, 84.70, 84.80, 129000, 1],
        ["10:30", 84.80, 85.20, 84.78, 85.15, 224000, 1],
        ["10:35", 85.15, 85.40, 85.05, 85.30, 260000, 1],
        ["10:40", 85.30, 85.55, 85.20, 85.45, 248000, 1],
        ["10:45", 85.45, 85.65, 85.30, 85.50, 215000, 1],
    ]
    return {
        "symbol": "COMI",
        "isin": "EGS60121C018",
        "meta": {
            "engName": "Commercial International Bank",
            "peRatio": 6.4,
            "eps": 13.35,
            "dividendYieldPct": 3.2,
            "high52Week": 91.50,
            "low52Week": 68.20,
            "is_t0_eligible": True,
        },
        "quote": {
            "isin": "EGS60121C018",
            "lastTradePrice": 85.50,
            "refPrice": 84.20,
            "change_pct": 1.54,
            "dist_to_halt_5pct": 3.41,
            "currency": "EGP",
        },
        "order_book": _sample_order_book(is_otc=False),
        "tape": {
            "vwap": 85.12,
            "aggressor_buy_pct": 0.64,
            "net_delta_pct": 28.0,
            "trades": [
                {"execTime": "10:45:12", "price": 85.55, "volume": 4500, "side": "BUY"},
                {"execTime": "10:45:04", "price": 85.50, "volume": 2800, "side": "BUY"},
                {"execTime": "10:44:51", "price": 85.45, "volume": 1600, "side": "SELL"},
                {"execTime": "10:44:38", "price": 85.50, "volume": 6200, "side": "BUY"},
                {"execTime": "10:44:19", "price": 85.40, "volume": 1100, "side": "SELL"},
            ],
        },
        "intraday_bars": intraday,
        "daily_bars": [
            ["2026-11-20", 81.2, 82.5, 80.9, 82.1, 1620000, 1],
            ["2026-11-23", 82.1, 83.4, 81.8, 83.1, 1740000, 1],
            ["2026-11-24", 83.1, 84.0, 82.6, 83.7, 1590000, 1],
            ["2026-11-25", 83.7, 84.6, 83.2, 84.2, 1980000, 1],
            ["2026-11-26", 84.3, 85.65, 84.2, 85.5, 2240000, 1],
        ],
        "bulletins": [
            {
                "date": "2026-11-26 10:12",
                "heading": "EGX Main Market Notice — COMI",
                "content": "Institutional block execution confirmed within normal trading band.",
            },
            {
                "date": "2026-11-26 09:45",
                "headingAr": "إفصاح البنك التجاري الدولي",
                "contentAr": "وافق مجلس الإدارة على نتائج الأعمال المجمعة للفترة المنتهية بنمو صافي الربح.",
            },
        ],
        "scalp_signal": _sample_scalp_signal(symbol="COMI", status="ACTIONABLE"),
    }


def _scan_chroma(widget: QWidget, *, step: int = 3) -> tuple[int, tuple[int, int, str] | None]:
    """Return (count of non-grayscale pixels, first sample (x, y, hex)) from offscreen grab."""
    pixmap = widget.grab()
    assert not pixmap.isNull()
    assert pixmap.width() > 0 and pixmap.height() > 0
    img: QImage = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    non_gray = 0
    first: tuple[int, int, str] | None = None
    for y in range(0, img.height(), step):
        for x in range(0, img.width(), step):
            c = img.pixelColor(x, y)
            if not (c.red() == c.green() == c.blue()):
                non_gray += 1
                if first is None:
                    first = (x, y, c.name())
    return non_gray, first


def _assert_strict_monochrome(widget: QWidget) -> None:
    count, first = _scan_chroma(widget, step=2)
    assert count == 0, f"Expected strict monochrome (R==G==B), found {count} colored pixels; first={first}"


def test_orderbook_widget_monochrome_accents_empty_and_otc(qt_app):
    orig_colors = dict(COLORS)
    ob = OrderBookWidget(live_tick_accents=False)
    ob.resize(460, 280)
    ob.show()
    qt_app.processEvents()
    try:
        # Empty / offline state renders strictly monochrome
        _assert_strict_monochrome(ob)
        assert "offline" in ob.accessibleName().lower() or "empty" in ob.accessibleName().lower()

        # Rich L2 order book renders strictly monochrome by default
        ob.set_symbol_label("COMI")
        ob.set_order_book(_sample_order_book(is_otc=False))
        qt_app.processEvents()
        _assert_strict_monochrome(ob)
        assert "85.40" in ob.accessibleName()
        assert "85.55" in ob.accessibleName()

        # OTC warning badge in monochrome mode
        ob.set_order_book(_sample_order_book(is_otc=True))
        qt_app.processEvents()
        assert ob.is_otc() is True
        _assert_strict_monochrome(ob)

        # Opt-in live accents produce restrained non-grayscale pixels
        ob.set_order_book(_sample_order_book(is_otc=False))
        ob.set_live_accents(True)
        qt_app.processEvents()
        chroma_count, _ = _scan_chroma(ob, step=2)
        assert chroma_count > 20

        # Turning accents back off restores strict monochrome
        ob.set_live_accents(False)
        qt_app.processEvents()
        _assert_strict_monochrome(ob)
        assert COLORS == orig_colors
    finally:
        ob.close()
        ob.deleteLater()
        qt_app.processEvents()


def test_live_tape_strip_monochrome_accents_responsive_and_signals(qt_app):
    strip = LiveTapeStrip(live_tick_accents=False)
    strip.resize(1280, 32)
    strip.show()
    qt_app.processEvents()
    try:
        submitted: list[str] = []
        halan_clicks: list[int] = []
        term_clicks: list[int] = []
        strip.tickerSubmitted.connect(submitted.append)
        strip.connectHalanRequested.connect(lambda: halan_clicks.append(1))
        strip.terminalRequested.connect(lambda: term_clicks.append(1))

        strip.set_market_state(
            {"isOpen": True, "timestamp": 1732610000},
            {"advanced": 124, "declined": 58, "adv_ratio": 0.68},
            [
                {"code": "EGX30", "value": 31420.5, "change_pct": 0.84},
                {"code": "EGX70 EWI", "value": 8915.2, "change_pct": -0.32},
            ],
            halan_status="OK",
        )
        qt_app.processEvents()

        assert strip.height() == 32
        assert strip.halan_status() == "LINKED"
        assert strip.egx70_pill.isVisible() is True
        _assert_strict_monochrome(strip)

        # Narrow width (<1050px) cleanly hides secondary EGX70 pill for 980px zero overflow
        strip.resize(980, 32)
        qt_app.processEvents()
        assert strip.egx70_pill.isVisible() is False
        assert strip.egx30_pill.isVisible() is True
        _assert_strict_monochrome(strip)

        # Opt-in live accents render colored ticks/breadth cleanly
        strip.resize(1280, 32)
        strip.set_live_accents(True)
        qt_app.processEvents()
        chroma_count, _ = _scan_chroma(strip, step=2)
        assert chroma_count > 10

        # Command submit & button signals
        strip.command_input.setText("comi")
        QTest.keyClick(strip.command_input, Qt.Key.Key_Return)
        QTest.mouseClick(strip.halan_btn, Qt.MouseButton.LeftButton)
        QTest.mouseClick(strip.market_btn, Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        assert submitted == ["comi"]
        assert len(halan_clicks) == 1
        assert len(term_clicks) == 1
    finally:
        strip.close()
        strip.deleteLater()
        qt_app.processEvents()


def test_telda_ticket_drawer_interlock_otc_block_motion_and_monochrome(qt_app):
    drawer = TeldaTicketDrawer(max_order_egp=25_000.0, reduced_motion=False, live_tick_accents=False)
    drawer.resize(300, 580)
    drawer.show()
    qt_app.processEvents()
    try:
        web_events: list[dict] = []
        cli_events: list[dict] = []
        copy_events: list[dict] = []
        shadow_events: list[dict] = []
        drawer.sendWebRequested.connect(web_events.append)
        drawer.sendCliRequested.connect(cli_events.append)
        drawer.copyTicketRequested.connect(copy_events.append)
        drawer.logShadowRequested.connect(shadow_events.append)

        drawer.load_from_scalp(_sample_scalp_signal(symbol="COMI", status="ACTIONABLE", is_otc=False))
        drawer.set_bridge_status(cli_ready=False, telda_detected=False)
        qt_app.processEvents()

        # Monochrome check in safe/closed state & verify spinbox lineEdit width isn't collapsed
        assert drawer.limit_spin.lineEdit().width() > 30
        assert drawer.qty_spin.lineEdit().width() > 30
        _assert_strict_monochrome(drawer)

        # Cover starts closed -> cannot trigger Mode A or Mode B
        assert drawer.is_armed() is False
        assert drawer.web_btn.isEnabled() is False
        assert drawer.cli_btn.isEnabled() is False
        QTest.mouseClick(drawer.web_btn, Qt.MouseButton.LeftButton)
        QTest.mouseClick(drawer.cli_btn, Qt.MouseButton.LeftButton)
        drawer._on_web_clicked()
        drawer._on_cli_clicked()
        assert web_events == []
        assert cli_events == []

        # Flip safety cover open -> Mode A armed; Mode B still gated by cli_ready=False
        drawer.set_cover_open(True, animate=True)
        qt_app.processEvents()
        assert drawer.is_armed() is True
        assert drawer.is_animating() is True
        assert drawer.web_btn.isEnabled() is True
        assert drawer.cli_btn.isEnabled() is False

        # Reduced motion & minimized & hide pause animations cleanly
        drawer.set_window_minimized(True)
        assert drawer.is_animating() is False
        drawer.set_window_minimized(False)
        assert drawer.is_animating() is True
        drawer.set_reduced_motion(True)
        assert drawer.is_animating() is False
        drawer.set_reduced_motion(False)
        assert drawer.is_animating() is True
        drawer.hide()
        qt_app.processEvents()
        assert drawer.is_animating() is False
        drawer.show()
        qt_app.processEvents()

        # Monochrome check in armed state
        _assert_strict_monochrome(drawer)

        # Mode A emits LIMIT payload
        QTest.mouseClick(drawer.web_btn, Qt.MouseButton.LeftButton)
        assert len(web_events) == 1
        assert web_events[0]["order_type"] == "LIMIT"
        assert web_events[0]["symbol"] == "COMI"
        assert web_events[0]["is_otc"] is False

        # Enable CLI bridge -> Mode B unlocks and emits payload
        drawer.set_bridge_status(cli_ready=True, telda_detected=True)
        qt_app.processEvents()
        assert drawer.cli_btn.isEnabled() is True
        QTest.mouseClick(drawer.cli_btn, Qt.MouseButton.LeftButton)
        assert len(cli_events) == 1
        assert cli_events[0]["order_type"] == "LIMIT"

        # Utility COPY & LOG SHADOW emit payloads
        QTest.mouseClick(drawer.copy_btn, Qt.MouseButton.LeftButton)
        QTest.mouseClick(drawer.shadow_btn, Qt.MouseButton.LeftButton)
        assert len(copy_events) == 1
        assert len(shadow_events) == 1

        # OTC HARD-BLOCK EVEN WHEN ARMED: loading OTC immediately disarms & locks permanently
        assert drawer.is_armed() is True
        drawer.load_symbol_quote("OTCX", "EGS99999C011", {"lastTradePrice": 2.50}, is_t0_eligible=False, is_otc=True)
        qt_app.processEvents()
        assert drawer.is_armed() is False
        assert drawer.otc_hazard_badge.isHidden() is False
        drawer.set_cover_open(True, animate=False)
        assert drawer.is_armed() is False
        assert drawer.web_btn.isEnabled() is False
        assert drawer.cli_btn.isEnabled() is False
        drawer._on_web_clicked()
        drawer._on_cli_clicked()
        assert len(web_events) == 1
        assert len(cli_events) == 1
        _assert_strict_monochrome(drawer)

        # Live accents mode renders non-grayscale pixels cleanly
        drawer.load_from_scalp(_sample_scalp_signal(symbol="COMI", status="ACTIONABLE", is_otc=False))
        drawer.set_cover_open(True, animate=False)
        drawer.set_live_accents(True)
        qt_app.processEvents()
        chroma_count, _ = _scan_chroma(drawer, step=2)
        assert chroma_count > 15
    finally:
        drawer.close()
        drawer.deleteLater()
        qt_app.processEvents()


def test_terminal_page_monochrome_accents_compact_980x660_and_interactions(qt_app, sample_snapshot):
    apply_theme(qt_app, density_name="standard", text_scale=1.0)
    settings = SimpleNamespace(
        density="standard",
        chart_theme="tactical_dark",
        reduced_motion=True,
        live_tick_accents=False,
        max_ticket_egp=25_000.0,
    )
    page = TerminalPage(settings=settings)
    page.set_snapshot(sample_snapshot)
    page.set_live_overview(
        {"isOpen": True},
        {"advanced": 124, "declined": 58, "adv_ratio": 0.68},
        [{"code": "EGX30", "value": 31420.5, "change_pct": 0.84}],
        halan_status="OK",
    )
    page.set_sniper_watchlist(
        [
            _sample_scalp_signal(symbol="COMI", status="ACTIONABLE"),
            _sample_scalp_signal(symbol="TMGH", status="WATCH"),
            _sample_scalp_signal(symbol="OTCX", status="BLOCKED", is_otc=True),
        ]
    )
    page.set_active_security(_sample_active_bundle())
    page.set_bridge_status(cli_ready=True, telda_detected=True)
    page.set_blotter_state(
        tickets=[{"symbol": "COMI", "side": "BUY", "limit_price": 85.55, "quantity": 100, "status": "STAGED"}],
        positions=[{"position_id": "pos-1", "symbol": "COMI", "quantity": 100, "entry_price": 84.20, "last_price": 85.50}],
        shadow_summary={"total_logged": 14, "resolved": 10, "win_rate": 0.60, "mean_net_return_pct": 1.42, "expectancy_pct": 0.85},
        shadow_entries=[{"symbol": "COMI", "status": "HIT", "limit_entry": 84.20, "net_return_pct": 3.55}],
    )

    page.resize(980, 660)
    page.show()
    qt_app.processEvents()
    try:
        # Compact 980x660 zero horizontal overflow across EVERY tab and non-zero 3-pane widths
        assert all(w > 0 for w in page.splitter.sizes()), f"Zero-width pane at 980x660: {page.splitter.sizes()}"

        for left_tab in range(page.left_tabs.count()):
            page.left_tabs.setCurrentIndex(left_tab)
            for right_tab in range(page.right_tabs.count()):
                page.right_tabs.setCurrentIndex(right_tab)
                qt_app.processEvents()
                for sc in page.findChildren(QScrollArea):
                    if sc.widget() is not None and sc.isVisible():
                        assert sc.widget().width() <= sc.viewport().width(), (
                            f"Scroll overflow at 980x660 (left={left_tab}, right={right_tab}): "
                            f"{sc.widget().width()} > {sc.viewport().width()}"
                        )
                _assert_strict_monochrome(page)

        # Chart mode switching works cleanly (5M LIVE | 1D HALAN | 1D EOD)
        for mode_key in ("1d_halan", "1d_eod", "5m_live"):
            page._set_chart_mode(mode_key)
            qt_app.processEvents()
            assert len(page.chart.canvas.visible_bars()) > 0

        # Watchlist filtering
        page._set_status_filter("ACTIONABLE")
        assert page.watchlist_table.rowCount() == 1
        page._set_status_filter("ALL")
        assert page.watchlist_table.rowCount() == 3

        # Signals: ticker lookup, add position, open candidates
        lookups: list[str] = []
        added_pos: list[dict] = []
        open_cands: list[str] = []
        page.tickerLookupRequested.connect(lookups.append)
        page.addPositionRequested.connect(added_pos.append)
        page.openCandidatesRequested.connect(open_cands.append)

        page.focus_search()
        page.search_input.setText("TMGH")
        QTest.keyClick(page.search_input, Qt.Key.Key_Return)
        page.right_tabs.setCurrentIndex(1)
        page.pos_symbol_input.setText("TMGH")
        page.pos_qty_spin.setValue(50)
        page.pos_price_spin.setValue(58.90)
        QTest.mouseClick(page.add_position_btn, Qt.MouseButton.LeftButton)
        QTest.mouseClick(page.eod_jump_btn, Qt.MouseButton.LeftButton)
        qt_app.processEvents()

        assert lookups == ["TMGH"]
        assert len(added_pos) == 1 and added_pos[0]["symbol"] == "TMGH"
        assert open_cands == ["COMI"]

        # Opt-in live accents propagate to OrderBook, TicketDrawer, quote strip, and tape
        page.right_tabs.setCurrentIndex(0)
        page.left_tabs.setCurrentIndex(0)
        settings.live_tick_accents = True
        page.apply_settings(settings)
        qt_app.processEvents()
        chroma_count, _ = _scan_chroma(page, step=3)
        assert chroma_count > 30

        # Reduced motion & minimized propagation
        settings.reduced_motion = False
        page.apply_settings(settings)
        page.ticket_drawer.set_cover_open(True, animate=False)
        qt_app.processEvents()
        assert page.ticket_drawer.is_animating() is True
        page.set_window_minimized(True)
        assert page.ticket_drawer.is_animating() is False

        # Strict native PySide6 boundary check
        assert "PySide6.QtWebEngineWidgets" not in sys.modules
        assert "PySide6.QtOpenGLWidgets" not in sys.modules
        assert "PySide6.QtCharts" not in sys.modules
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()
