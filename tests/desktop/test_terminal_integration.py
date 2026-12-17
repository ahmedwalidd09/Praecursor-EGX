"""Offline end-to-end Qt integration tests for Praecursor-EGX Live Terminal v0.8.0."""

from __future__ import annotations

from time import perf_counter
from typing import Any

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication

from praecursor.desktop.controllers.workspace import WorkspaceController
from praecursor.desktop.main_window import MainWindow
from praecursor.desktop.services.claude_telda_bridge import LocalBlotterStore
from praecursor.desktop.services.intraday_scalp import IntradayShadowLedger
from praecursor.desktop.services.settings import load_settings
from praecursor.desktop.theme import apply_theme


class _FakeHalanClient:
    """Deterministic offline mock of HalanLiveClient for end-to-end Qt integration tests."""

    def __init__(self, *, connected: bool = True, market_open: bool = True) -> None:
        self._connected = connected
        self._market_open = market_open
        self.clear_called = False
        self._symbols = {
            "COMI": {
                "symbol": "COMI",
                "isin": "EGS60121C018",
                "company": "Commercial International Bank",
                "engName": "Commercial International Bank",
                "peRatio": 7.8,
                "eps": 11.15,
                "dividendYieldPct": 2.4,
                "high52Week": 92.5,
                "low52Week": 68.0,
                "is_otc": False,
                "is_t0_eligible": True,
            },
            "OTCX": {
                "symbol": "OTCX",
                "isin": "EGS99999C019",
                "company": "Over The Counter Sample Co",
                "engName": "Over The Counter Sample Co",
                "market": "OTC",
                "is_otc": True,
                "is_t0_eligible": False,
            },
        }
        self._quotes = {
            "EGS60121C018": {
                "symbol": "COMI",
                "isin": "EGS60121C018",
                "lastTradePrice": 87.35,
                "closePrice": 85.10,
                "openPrice": 85.40,
                "highPrice": 87.60,
                "lowPrice": 85.20,
                "change_pct": 2.64,
                "volume": 2_450_000,
                "turnover": 212_000_000.0,
                "dist_to_halt_5pct": 2.36,
                "currency": "EGP",
            },
            "EGS99999C019": {
                "symbol": "OTCX",
                "isin": "EGS99999C019",
                "lastTradePrice": 4.25,
                "closePrice": 4.10,
                "change_pct": 3.66,
                "volume": 150_000,
                "turnover": 637_500.0,
                "currency": "EGP",
            },
        }

    def has_tokens(self) -> bool:
        return self._connected

    def token_status(self) -> dict[str, Any]:
        return {
            "connected": self._connected,
            "expires_at": "2026-12-17T18:00:00Z" if self._connected else None,
        }

    def clear_tokens(self) -> None:
        self._connected = False
        self.clear_called = True

    def is_market_open(self) -> dict[str, Any]:
        return {"isOpen": self._market_open}

    def get_market_activity(self) -> dict[str, Any]:
        return {"advanced": 124, "declined": 51, "unchanged": 22, "adv_ratio": 124 / 175}

    def get_index_snapshot(self) -> list[dict[str, Any]]:
        return [
            {"code": "EGX30", "value": 31842.5, "change_pct": 1.24},
            {"code": "EGX70", "value": 8912.3, "change_pct": 0.85},
        ]

    def get_t0_eligible_isins(self) -> frozenset[str]:
        return frozenset({"EGS60121C018"})

    def get_cached_symbols(self) -> dict[str, dict[str, Any]]:
        return dict(self._symbols)

    def resolve_symbol(
        self,
        query: str,
        *,
        company_name: str | None = None,
        allow_network: bool = True,
    ) -> dict[str, Any] | None:
        _ = company_name, allow_network
        key = str(query or "").strip().split(".")[0].upper()
        return self._symbols.get(key)

    def get_stock_quote(self, isin: str, *, allow_cache: bool = True) -> dict[str, Any]:
        _ = allow_cache
        return dict(self._quotes[isin])

    def get_stock_quotes(self, isins: list[str]) -> dict[str, dict[str, Any]]:
        return {i: dict(self._quotes[i]) for i in isins if i in self._quotes}

    def get_order_book(self, isin: str) -> dict[str, Any]:
        is_otc = isin == "EGS99999C019"
        return {
            "isin": isin,
            "is_otc": is_otc,
            "bids": [
                {"price": 87.30, "volume": 18500, "orders": 12},
                {"price": 87.25, "volume": 14200, "orders": 9},
                {"price": 87.20, "volume": 22100, "orders": 15},
            ],
            "asks": [
                {"price": 87.40, "volume": 11200, "orders": 8},
                {"price": 87.45, "volume": 9800, "orders": 6},
                {"price": 87.50, "volume": 16400, "orders": 11},
            ],
            "best_bid": 87.30,
            "best_ask": 87.40,
            "spread_pct": 0.1145,
            "bid_ask_ratio": 1.46,
            "imbalance_pct": 18.7,
        }

    def get_intraday_tape(self, isin: str) -> dict[str, Any]:
        return {
            "isin": isin,
            "vwap": 86.72,
            "aggressor_buy_pct": 0.68,
            "net_delta_pct": 0.14,
            "bars": [
                ["2026-12-17 10:05", 85.40, 86.10, 85.20, 85.95, 320_000, ["halan"]],
                ["2026-12-17 10:10", 85.95, 86.45, 85.85, 86.30, 290_000, ["halan"]],
                ["2026-12-17 10:15", 86.30, 86.80, 86.15, 86.65, 355_000, ["halan"]],
                ["2026-12-17 10:20", 86.65, 87.20, 86.55, 87.05, 410_000, ["halan"]],
                ["2026-12-17 10:25", 87.05, 87.60, 86.95, 87.35, 480_000, ["halan"]],
            ],
            "trades": [
                {"time_hhmmss": "10:24:51", "price": 87.35, "volume": 4500, "side": "BUY"},
                {"time_hhmmss": "10:24:38", "price": 87.30, "volume": 2200, "side": "SELL"},
                {"time_hhmmss": "10:24:12", "price": 87.35, "volume": 6100, "side": "BUY"},
            ],
        }

    def get_daily_history(self, isin: str) -> list[list[Any]]:
        _ = isin
        return [
            ["2026-12-14", 82.5, 84.0, 82.0, 83.6, 1_500_000, ["halan"]],
            ["2026-12-15", 83.6, 85.2, 83.4, 84.8, 1_850_000, ["halan"]],
            ["2026-12-16", 84.8, 85.6, 84.4, 85.1, 2_100_000, ["halan"]],
        ]

    def get_bulletins(self, *, isin: str | None = None) -> list[dict[str, Any]]:
        _ = isin
        return [
            {
                "date": "2026-12-17 10:02:00",
                "heading": "CIB Egypt Q4 Trading Volume Update",
                "content": "Official EGX bulletin confirming ordinary main-market T+0 trading.",
            },
            {
                "date": "2026-12-17 09:55:00",
                "heading": "إفصاح البنك التجاري الدولي",
                "content": "بيان رسمي حول توزيعات الأرباح واستمرارية التداول في السوق الرئيسي.",
            },
        ]


def _wait_until(qt_app: QApplication, predicate, timeout_s: float = 3.0) -> None:
    deadline = perf_counter() + timeout_s
    while perf_counter() < deadline:
        qt_app.processEvents()
        if predicate():
            return
    qt_app.processEvents()
    assert predicate(), "Timed out waiting for Qt condition"


def _build_window(qt_app, isolated_env, sample_snapshot, *, halan_client=None):
    settings, _ = load_settings()
    apply_theme(qt_app, density_name=settings.density, text_scale=settings.text_scale)
    halan = halan_client or _FakeHalanClient(connected=True, market_open=True)
    blotter = LocalBlotterStore(isolated_env / "blotter" / "tickets.json")
    shadow = IntradayShadowLedger(isolated_env / "blotter" / "scalp_shadow.json")
    ctrl = WorkspaceController(
        halan_client=halan,
        shadow_ledger=shadow,
        blotter_store=blotter,
    )
    win = MainWindow(settings, ctrl)
    ctrl.workspaceLoaded.emit(sample_snapshot)
    qt_app.processEvents()
    return win, ctrl, halan, blotter


def test_live_tape_lookup_populates_terminal_end_to_end(qt_app, isolated_env, sample_snapshot):
    win, ctrl, _halan, _blotter = _build_window(qt_app, isolated_env, sample_snapshot)
    try:
        term = win._pages["terminal"]
        loaded: list[dict[str, Any]] = []
        ctrl.liveSecurityLoaded.connect(loaded.append)

        # Submit COMI from persistent LiveTapeStrip
        win.live_tape_strip.command_input.setText("COMI")
        win.live_tape_strip.go_btn.click()

        _wait_until(qt_app, lambda: len(loaded) == 1)
        assert win._current_route == "terminal"
        assert win.route_code_label.text().startswith("00_TERMINAL")
        assert term._active_symbol == "COMI"
        assert "COMI" in term._quote_cells["symbol"].fullText()
        assert term._quote_cells["last"].text() == "87.35"
        assert term.tape_table.rowCount() == 3
        assert len(term.orderbook._bids) == 3
        assert len(term.orderbook._asks) == 3
        assert term.orderbook._best_bid == pytest.approx(87.30)
        assert len(term.chart._raw_bars) == 5
        assert "T+0 OK" in term._quote_cells["t0"].text()
    finally:
        win.close()
        win.deleteLater()
        qt_app.processEvents()


def test_candidates_live_overlay_and_open_in_terminal_jump(qt_app, isolated_env, sample_snapshot):
    win, ctrl, _halan, _blotter = _build_window(qt_app, isolated_env, sample_snapshot)
    try:
        cand = win._pages["candidates"]
        win.navigate_to("candidates")
        cand.select_symbol("COMI")
        qt_app.processEvents()

        # COMI next_day_target is 87.20 -> live price 87.35 should show TARGET_HIT
        ctrl.liveQuotesUpdated.emit(
            {
                "COMI": {
                    "symbol": "COMI",
                    "lastTradePrice": 87.35,
                    "change_pct": 2.64,
                }
            }
        )
        qt_app.processEvents()
        assert "TARGET_HIT" in cand.live_status_badge._text
        assert "87.35" in cand.live_overlay_label.text()

        loaded: list[dict[str, Any]] = []
        ctrl.liveSecurityLoaded.connect(loaded.append)
        cand.terminal_jump_btn.click()
        _wait_until(qt_app, lambda: len(loaded) == 1)
        assert win._current_route == "terminal"
        assert loaded[0]["symbol"] == "COMI"
    finally:
        win.close()
        win.deleteLater()
        qt_app.processEvents()


def test_mode_a_ticket_dispatch_safety_cover_and_otc_block(
    qt_app, isolated_env, sample_snapshot, monkeypatch
):
    opened_urls: list[str] = []

    def _fake_open_url(url: QUrl) -> bool:
        opened_urls.append(url.toString())
        return True

    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(_fake_open_url))

    win, ctrl, _halan, blotter = _build_window(qt_app, isolated_env, sample_snapshot)
    try:
        term = win._pages["terminal"]
        loaded: list[dict[str, Any]] = []
        ctrl.liveSecurityLoaded.connect(loaded.append)

        # Load COMI
        win._open_symbol_in_terminal("COMI")
        _wait_until(qt_app, lambda: len(loaded) == 1)

        drawer = term.ticket_drawer
        # Closed safety cover keeps web dispatch disabled
        assert drawer.is_cover_open() is False
        assert drawer.web_btn.isEnabled() is False

        # Flip open safety cover and set affordable qty within 20,000 EGP cap
        drawer.qty_spin.setValue(100)
        drawer.safety_cover.set_cover_open(True, animate=False)
        qt_app.processEvents()
        assert drawer.web_btn.isEnabled() is True

        dispatched: list[dict[str, Any]] = []
        ctrl.ticketDispatched.connect(dispatched.append)
        drawer.web_btn.click()
        qt_app.processEvents()

        assert len(dispatched) == 1
        assert dispatched[0]["ok"] is True
        assert dispatched[0]["mode"] == "WEB"
        assert len(opened_urls) == 1
        assert opened_urls[0].startswith("https://claude.ai/new?q=")

        # Recorded as SENT_WEB in local blotter and rendered in tickets table
        saved = blotter.list_tickets()
        assert any(t.get("symbol") == "COMI" and t.get("status") == "SENT_WEB" for t in saved)
        assert term.tickets_table.rowCount() >= 1

        # OTC security must be unconditionally blocked (both UI cover & controller guard)
        win._open_symbol_in_terminal("OTCX")
        _wait_until(qt_app, lambda: len(loaded) == 2)
        assert drawer.safety_cover.is_cover_open() is False
        drawer.safety_cover.set_cover_open(True, animate=False)
        assert drawer.safety_cover.is_cover_open() is False
        assert drawer.web_btn.isEnabled() is False

        ctrl.dispatch_web_ticket(
            {
                "symbol": "OTCX",
                "isin": "EGS99999C019",
                "side": "BUY",
                "order_type": "LIMIT",
                "limit_price": 4.25,
                "quantity": 100,
                "is_otc": True,
                "t0_eligible": False,
            }
        )
        qt_app.processEvents()
        assert dispatched[-1]["ok"] is False
        assert "OTC_BLOCKED" in dispatched[-1]["message"]
        assert len(opened_urls) == 1  # never opened browser for OTC
    finally:
        win.close()
        win.deleteLater()
        qt_app.processEvents()


def test_settings_halan_claude_status_redaction_and_live_accents_toggle(
    qt_app, isolated_env, sample_snapshot
):
    win, ctrl, halan, _blotter = _build_window(qt_app, isolated_env, sample_snapshot)
    try:
        settings_page = win._pages["settings"]
        term = win._pages["terminal"]
        win.navigate_to("settings")
        qt_app.processEvents()

        # Secret-bearing error message must never leak raw token text into Settings or StatusBar
        secret = "access_token=eyJhbGciOiJSUzI1NiJ9.supersecretpayload"
        ctrl.halanAuthUpdated.emit(
            {
                "connected": False,
                "status": "BACKOFF",
                "message": f"WAF guard triggered ({secret})",
                "expires_at": None,
            }
        )
        qt_app.processEvents()
        assert "supersecretpayload" not in settings_page.halan_status_label.text()
        assert "supersecretpayload" not in win._status_left.text()
        assert win.live_tape_strip.halan_status() == "BACKOFF"

        # Disconnect button clears DPAPI token store and updates UI cleanly
        settings_page.halan_disconnect_btn.click()
        qt_app.processEvents()
        assert halan.clear_called is True
        assert win.live_tape_strip.halan_status() == "OFFLINE"
        assert "DISCONNECTED" in settings_page.halan_status_badge._text

        # Claude bridge probe update propagates to both SettingsPage and TerminalPage
        ctrl.claudeBridgeUpdated.emit(
            {
                "cli_found": True,
                "executable": "claude.exe",
                "logged_in": True,
                "mcp_servers": [{"name": "telda", "status": "connected"}],
                "telda_detected": True,
                "status": "READY",
                "message": "Telda MCP ready",
            }
        )
        qt_app.processEvents()
        assert "CLI + TELDA READY" in settings_page.claude_mode_b_badge._text
        assert term.ticket_drawer._cli_ready is True
        assert term.ticket_drawer._telda_detected is True

        # Copy Claude /login command copies isolated profile command to clipboard
        settings_page.claude_copy_login_btn.click()
        qt_app.processEvents()
        cb_text = QApplication.clipboard().text()
        assert "CLAUDE_CONFIG_DIR" in cb_text
        assert "claude auth login --claudeai" in cb_text

        # Toggling live_tick_accents propagates live to LiveTapeStrip & TerminalPage
        assert win.live_tape_strip.live_accents() is False
        assert term._live_accents is False
        settings_page.live_accents_check.setChecked(True)
        qt_app.processEvents()
        assert win.live_tape_strip.live_accents() is True
        assert term._live_accents is True
        assert term.orderbook._live_accents is True
    finally:
        win.close()
        win.deleteLater()
        qt_app.processEvents()


def test_minimize_pauses_live_poll_timer_and_fast_clean_shutdown(
    qt_app, isolated_env, sample_snapshot, monkeypatch
):
    # Temporarily allow live timer activation while keeping Halans mocked
    monkeypatch.delenv("PRAECURSOR_SKIP_INITIAL_FETCH", raising=False)
    win, ctrl, _halan, _blotter = _build_window(qt_app, isolated_env, sample_snapshot)
    win.show()
    qt_app.processEvents()
    try:
        ctrl._live_market_open = {"isOpen": True}
        ctrl._sync_live_timer()
        assert ctrl._live_poll_timer.isActive() is True

        # Minimizing MainWindow pauses live poll timer
        win.setWindowState(win.windowState() | Qt.WindowState.WindowMinimized)
        qt_app.processEvents()
        assert ctrl._live_poll_timer.isActive() is False

        # Clean close completes well under 2.5s
        t0 = perf_counter()
        win.close()
        close_ms = (perf_counter() - t0) * 1000.0
        assert close_ms < 2500.0
    finally:
        win.deleteLater()
        qt_app.processEvents()
