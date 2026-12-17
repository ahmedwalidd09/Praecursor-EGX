"""00_TERMINAL live tactical workspace: Scalp Radar, Tactical Tape & L2, and Telda Ticket & Blotter."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.models.candidates import SORT_ROLE, fmt_num, price_decimals
from praecursor.desktop.services.news import contains_arabic
from praecursor.desktop.services.settings import DesktopSettings
from praecursor.desktop.theme import COLORS, build_palette, heading_font, mono_font
from praecursor.desktop.widgets.fui_primitives import ChamferedFrame, LBracketSelectionDelegate
from praecursor.desktop.widgets.orderbook_widget import OrderBookWidget
from praecursor.desktop.widgets.price_chart import PriceChartWidget
from praecursor.desktop.widgets.telda_ticket_drawer import TeldaTicketDrawer

_LIVE_ACCENTS: dict[str, str] = {
    "up": "#39D98A",
    "down": "#F05454",
    "warn": "#F2C94C",
}


def _field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _as_dict(obj: Any) -> dict[str, Any]:
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    return {}


def _finite_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


class _ElidedLabel(QLabel):
    """Single-line label that elides overflow with '...' while keeping full text and tooltip."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._full_text = str(text or "")

    def fullText(self) -> str:
        return self._full_text

    def setText(self, text: str) -> None:
        self._full_text = str(text or "")
        self._apply_elide()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_elide()

    def _apply_elide(self) -> None:
        avail = max(0, self.contentsRect().width())
        if avail <= 4:
            super().setText(self._full_text)
            return
        elided = QFontMetrics(self.font()).elidedText(
            self._full_text,
            Qt.TextElideMode.ElideRight,
            avail,
        )
        super().setText(elided)


def _terminal_base_stylesheet() -> str:
    c = COLORS
    return f"""
QWidget#terminalPage {{
    background-color: {c["window_background"]};
    color: {c["text_primary"]};
}}
QWidget#terminalPage QTabWidget::pane {{
    border: 1px solid {c["divider"]};
    background-color: {c["surface"]};
    border-radius: 0px;
}}
QWidget#terminalPage QTabBar::tab {{
    background-color: {c["surface"]};
    color: {c["text_secondary"]};
    border: 1px solid {c["divider"]};
    border-bottom: 0;
    border-radius: 0px;
    padding: 4px 10px;
    margin-right: 2px;
    min-height: 20px;
    font-family: "Consolas", "Courier New";
    font-size: 10px;
    font-weight: 700;
}}
QWidget#terminalPage QTabBar::tab:selected {{
    background-color: {c["silver"]};
    color: {c["on_silver"]};
    border-color: {c["silver"]};
}}
QWidget#terminalPage QTabBar::tab:focus {{
    border: 2px solid {c["focus_ring"]};
}}
QWidget#terminalPage QTableWidget {{
    background-color: {c["surface"]};
    alternate-background-color: {c["surface_raised"]};
    color: {c["text_primary"]};
    border: 1px solid {c["divider"]};
    gridline-color: {c["divider"]};
    font-family: "Consolas", "Courier New";
    font-size: 11px;
    selection-background-color: {c["surface_hover"]};
    selection-color: {c["text_primary"]};
    outline: 0;
}}
QWidget#terminalPage QTableWidget::item {{
    padding: 2px 4px;
}}
QWidget#terminalPage QTableWidget::item:selected {{
    background-color: {c["surface_hover"]};
    color: {c["text_primary"]};
}}
QWidget#terminalPage QHeaderView::section {{
    background-color: {c["surface_raised"]};
    color: {c["text_secondary"]};
    border: 0;
    border-bottom: 1px solid {c["divider"]};
    border-right: 1px solid {c["divider"]};
    padding: 3px 5px;
    font-family: "Consolas", "Courier New";
    font-size: 10px;
    font-weight: 700;
}}
QWidget#terminalPage QTableCornerButton::section {{
    background-color: {c["surface_raised"]};
    border: 0;
}}
QWidget#terminalPage QLineEdit, QWidget#terminalPage QDoubleSpinBox, QWidget#terminalPage QSpinBox {{
    background-color: {c["window_background"]};
    color: {c["text_primary"]};
    border: 1px solid {c["control_border"]};
    border-radius: 0px;
    padding: 2px 6px;
    min-height: 22px;
    font-family: "Consolas", "Courier New";
    font-size: 11px;
    selection-background-color: {c["silver"]};
    selection-color: {c["on_silver"]};
}}
QWidget#terminalPage QAbstractSpinBox QLineEdit {{
    border: 0px;
    padding: 0px;
    margin: 0px;
    min-height: 0px;
    background-color: transparent;
    color: {c["text_primary"]};
}}
QWidget#terminalPage QLineEdit:focus, QWidget#terminalPage QDoubleSpinBox:focus, QWidget#terminalPage QSpinBox:focus {{
    border: 1px solid {c["focus_ring"]};
}}
QWidget#terminalPage QPushButton {{
    background-color: {c["surface_raised"]};
    color: {c["text_primary"]};
    border: 1px solid {c["control_border"]};
    border-radius: 0px;
    min-height: 24px;
    padding: 2px 8px;
    font-family: "Consolas", "Courier New";
    font-size: 10px;
    font-weight: 700;
}}
QWidget#terminalPage QPushButton:hover {{
    background-color: {c["surface_hover"]};
    border-color: {c["border_active"]};
}}
QWidget#terminalPage QPushButton:checked {{
    background-color: {c["silver"]};
    color: {c["on_silver"]};
    border-color: {c["silver"]};
}}
QWidget#terminalPage QPushButton:disabled {{
    background-color: {c["surface"]};
    color: {c["text_disabled"]};
    border-color: {c["divider"]};
}}
QWidget#terminalPage QPushButton:focus {{
    border: 2px solid {c["focus_ring"]};
}}
QWidget#terminalPage QCheckBox {{
    color: {c["text_primary"]};
    spacing: 6px;
    font-size: 11px;
}}
QWidget#terminalPage QCheckBox::indicator {{
    width: 13px;
    height: 13px;
    border: 1px solid {c["control_border"]};
    background-color: {c["surface"]};
}}
QWidget#terminalPage QCheckBox::indicator:checked {{
    background-color: {c["silver"]};
    border-color: {c["silver"]};
}}
QWidget#terminalPage QSplitter::handle {{
    background-color: {c["divider"]};
    width: 2px;
    height: 2px;
}}
QWidget#terminalPage QScrollArea {{
    background-color: transparent;
    border: 0;
}}
QWidget#terminalPage QScrollBar:vertical {{
    width: 8px;
    background: {c["navigation_background"]};
    border: 0;
}}
QWidget#terminalPage QScrollBar::handle:vertical {{
    background: #3A3A3A;
    min-height: 24px;
}}
QWidget#terminalPage QScrollBar:horizontal {{
    height: 8px;
    background: {c["navigation_background"]};
    border: 0;
}}
QWidget#terminalPage QScrollBar::handle:horizontal {{
    background: #3A3A3A;
    min-width: 24px;
}}
QWidget#terminalPage QScrollBar::add-line, QWidget#terminalPage QScrollBar::sub-line,
QWidget#terminalPage QScrollBar::add-page, QWidget#terminalPage QScrollBar::sub-page {{
    width: 0px;
    height: 0px;
    background: transparent;
}}
"""


class TerminalPage(QWidget):
    """Full 00_TERMINAL live intraday workstation: Scalp Radar, Tape & L2, and Telda Desk."""

    tickerLookupRequested = Signal(str)
    refreshLiveRequested = Signal()
    connectHalanRequested = Signal()
    sendWebTicketRequested = Signal(dict)
    sendCliTicketRequested = Signal(dict)
    logShadowRequested = Signal(dict)
    addPositionRequested = Signal(dict)
    closePositionRequested = Signal(str, float)
    openCandidatesRequested = Signal(str)
    statusMessage = Signal(str)

    def __init__(
        self,
        settings: DesktopSettings | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("terminalPage")
        self.setPalette(build_palette())
        self.setAutoFillBackground(True)
        self.setStyleSheet(_terminal_base_stylesheet())
        self.setMinimumWidth(0)
        self.setAccessibleName("00_TERMINAL live intraday workspace")

        self._settings = settings or DesktopSettings()
        self._live_accents: bool = bool(getattr(self._settings, "live_tick_accents", False))
        self._reduced_motion: bool = bool(getattr(self._settings, "reduced_motion", False))
        self._chart_theme: str = str(getattr(self._settings, "chart_theme", "tactical_dark") or "tactical_dark")
        self._max_ticket_egp: float = float(getattr(self._settings, "max_ticket_egp", 20_000.0) or 20_000.0)

        self._snapshot: dict[str, Any] | None = None
        self._eod_by_symbol: dict[str, dict[str, Any]] = {}
        self._watchlist_rows: list[dict[str, Any]] = []
        self._status_filter: str = "ALL"
        self._active_bundle: dict[str, Any] = {}
        self._active_symbol: str = ""
        self._chart_mode: str = "5m_live"  # "5m_live" | "1d_halan" | "1d_eod"
        self._halan_status: str = "OFFLINE"
        self._positions: list[dict[str, Any]] = []
        self._populating_watchlist: bool = False

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(6)

        # ---- Top Command & Quote/Fundamentals Telemetry Bar ----
        top_bar = QFrame(self)
        top_bar.setObjectName("terminalTopBar")
        top_bar.setMinimumWidth(0)
        top_bar.setStyleSheet(
            f"QFrame#terminalTopBar {{ background-color: {COLORS['surface']}; border: 1px solid {COLORS['control_border']}; }}"
        )
        top_l = QVBoxLayout(top_bar)
        top_l.setContentsMargins(8, 5, 8, 5)
        top_l.setSpacing(5)

        # Row 1: Bloomberg-style ticker lookup + actions
        cmd_row = QHBoxLayout()
        cmd_row.setContentsMargins(0, 0, 0, 0)
        cmd_row.setSpacing(5)

        cmd_tag = QLabel("00_TERMINAL")
        cmd_tag.setFont(heading_font(12, weight=QFont.Weight.Bold))
        cmd_tag.setStyleSheet(
            f"background-color: {COLORS['silver']}; color: {COLORS['on_silver']}; padding: 2px 7px; border: none;"
        )
        cmd_row.addWidget(cmd_tag)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("COMI / Arabic name / ISIN...")
        self.search_input.setAccessibleName("Terminal security lookup input")
        self.search_input.setMinimumWidth(120)
        self.search_input.returnPressed.connect(self._on_lookup_submit)
        cmd_row.addWidget(self.search_input, 2)

        self.load_btn = QPushButton("LOAD")
        self.load_btn.setAccessibleName("Load typed ticker in Terminal")
        self.load_btn.clicked.connect(self._on_lookup_submit)
        cmd_row.addWidget(self.load_btn)

        self.sync_live_btn = QPushButton("SYNC LIVE")
        self.sync_live_btn.setAccessibleName("Sync live Halan market data")
        self.sync_live_btn.clicked.connect(self.refreshLiveRequested.emit)
        cmd_row.addWidget(self.sync_live_btn)

        self.halan_status_btn = QPushButton("HALAN: OFFLINE")
        self.halan_status_btn.setAccessibleName("Connect or inspect Halan live session")
        self.halan_status_btn.clicked.connect(self.connectHalanRequested.emit)
        cmd_row.addWidget(self.halan_status_btn)

        self.eod_jump_btn = QPushButton("EOD PLAN")
        self.eod_jump_btn.setAccessibleName("Open active symbol in Candidates workspace")
        self.eod_jump_btn.setEnabled(False)
        self.eod_jump_btn.clicked.connect(self._on_open_candidates)
        cmd_row.addWidget(self.eod_jump_btn)

        self.refresh_btn = QPushButton("REFRESH")
        self.refresh_btn.setAccessibleName("Refresh active security live data")
        self.refresh_btn.clicked.connect(self.refreshLiveRequested.emit)
        cmd_row.addWidget(self.refresh_btn)

        top_l.addLayout(cmd_row)

        # Row 2: Active Security Quote & Fundamentals Telemetry Strip
        strip_row = QHBoxLayout()
        strip_row.setContentsMargins(0, 0, 0, 0)
        strip_row.setSpacing(6)

        self._quote_cells: dict[str, QLabel] = {}
        strip_specs = (
            ("symbol", "SECURITY", 2),
            ("last", "LAST", 1),
            ("chg", "CHG%", 1),
            ("halt5", "HALT +5%", 1),
            ("pe", "P/E", 1),
            ("eps", "EPS", 1),
            ("yield", "YIELD", 1),
            ("range52", "52W", 2),
            ("t0", "T+0", 1),
            ("eod", "EOD", 1),
        )
        for idx, (key, cap, stretch) in enumerate(strip_specs):
            if idx > 0:
                vdiv = QFrame()
                vdiv.setFrameShape(QFrame.Shape.VLine)
                vdiv.setFixedWidth(1)
                vdiv.setFixedHeight(22)
                vdiv.setStyleSheet(f"background-color: {COLORS['divider']}; border: none;")
                strip_row.addWidget(vdiv)

            cell = QWidget(top_bar)
            cell.setMinimumWidth(0)
            cell_l = QVBoxLayout(cell)
            cell_l.setContentsMargins(0, 0, 0, 0)
            cell_l.setSpacing(0)
            cap_lbl = QLabel(cap)
            cap_lbl.setFont(mono_font(9, weight=QFont.Weight.Bold))
            cap_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; background: transparent; border: none;")
            cap_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            val_lbl = _ElidedLabel("—") if key == "symbol" else QLabel("—")
            val_lbl.setFont(mono_font(11, weight=QFont.Weight.Bold))
            val_lbl.setStyleSheet(f"color: {COLORS['text_primary']}; background: transparent; border: none;")
            val_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            cell_l.addWidget(cap_lbl)
            cell_l.addWidget(val_lbl)
            strip_row.addWidget(cell, stretch)
            self._quote_cells[key] = val_lbl

        top_l.addLayout(strip_row)
        root.addWidget(top_bar)

        # ---- Main 3-Pane Horizontal Splitter ----
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setChildrenCollapsible(False)
        root.addWidget(self.splitter, 1)

        # ==== LEFT PANE: 01_SCALP_RADAR ====
        self.left_frame = ChamferedFrame(
            "01_SCALP_RADAR",
            hazard_stripes=True,
            chamfer=10,
            header_height=24,
            parent=self.splitter,
        )
        self.left_frame.setMinimumWidth(205)
        left_l = QVBoxLayout(self.left_frame)
        left_l.setContentsMargins(0, 0, 0, 0)
        left_l.setSpacing(5)

        self.watchlist_filter = QLineEdit()
        self.watchlist_filter.setPlaceholderText("Filter radar symbol / reason...")
        self.watchlist_filter.setAccessibleName("Filter sniper watchlist")
        self.watchlist_filter.setMinimumWidth(0)
        self.watchlist_filter.textChanged.connect(self._render_watchlist_table)
        left_l.addWidget(self.watchlist_filter)

        filter_row = QHBoxLayout()
        filter_row.setContentsMargins(0, 0, 0, 0)
        filter_row.setSpacing(3)
        self._filter_group = QButtonGroup(self)
        self._filter_btns: dict[str, QPushButton] = {}
        for key, label in (("ALL", "ALL"), ("ACTIONABLE", "ACT"), ("WATCH", "WATCH"), ("BLOCKED", "BLK")):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setMinimumWidth(0)
            btn.setStyleSheet("min-height: 20px; padding: 1px 4px; font-size: 9px;")
            btn.setAccessibleName(f"Filter scalp radar by {key}")
            btn.clicked.connect(lambda _=False, k=key: self._set_status_filter(k))
            self._filter_group.addButton(btn)
            self._filter_btns[key] = btn
            filter_row.addWidget(btn, 1)
        self._filter_btns["ALL"].setChecked(True)
        left_l.addLayout(filter_row)

        self.left_vsplitter = QSplitter(Qt.Orientation.Vertical, self.left_frame)
        self.left_vsplitter.setChildrenCollapsible(False)
        left_l.addWidget(self.left_vsplitter, 1)

        # Sniper Watchlist Table
        self.watchlist_table = QTableWidget(0, 6, self.left_vsplitter)
        self.watchlist_table.setHorizontalHeaderLabels(["SYM", "LAST", "CHG%", "SPRD", "STAT", "SCR"])
        self.watchlist_table.setMinimumWidth(0)
        self.watchlist_table.setMinimumHeight(130)
        self.watchlist_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.watchlist_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.watchlist_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.watchlist_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.watchlist_table.setAlternatingRowColors(True)
        self.watchlist_table.verticalHeader().setVisible(False)
        self.watchlist_table.verticalHeader().setDefaultSectionSize(24)
        wl_hdr = self.watchlist_table.horizontalHeader()
        wl_hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        wl_hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        wl_hdr.setStretchLastSection(True)
        wl_hdr.setMinimumSectionSize(28)
        self.watchlist_table.setColumnWidth(0, 44)
        self.watchlist_table.setColumnWidth(1, 56)
        self.watchlist_table.setColumnWidth(2, 48)
        self.watchlist_table.setColumnWidth(3, 46)
        self.watchlist_table.setColumnWidth(4, 38)
        self.watchlist_table.setStyleSheet(
            "QTableWidget::item { padding: 0px 3px; font-size: 11px; }"
        )
        self.watchlist_table.setItemDelegate(
            LBracketSelectionDelegate(score_column=5, score_max=100.0, segments=6, parent=self.watchlist_table)
        )
        self.watchlist_table.setAccessibleName("Intraday scalp radar sniper watchlist table")
        self.watchlist_table.itemSelectionChanged.connect(self._on_watchlist_selected)
        self.left_vsplitter.addWidget(self.watchlist_table)

        # Lower Left Tabs: TIME & SALES | BULLETINS
        self.left_tabs = QTabWidget(self.left_vsplitter)
        self.left_tabs.setMinimumWidth(0)
        self.left_tabs.setMinimumHeight(110)
        self.left_tabs.setAccessibleName("Intraday time and sales and bulletins")

        self.tape_table = QTableWidget(0, 4)
        self.tape_table.setHorizontalHeaderLabels(["TIME", "PRICE", "VOL", "SIDE"])
        self.tape_table.setMinimumWidth(0)
        self.tape_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tape_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tape_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tape_table.setAlternatingRowColors(True)
        self.tape_table.verticalHeader().setVisible(False)
        self.tape_table.verticalHeader().setDefaultSectionSize(21)
        self.tape_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tape_table.horizontalHeader().setMinimumSectionSize(28)
        self.tape_table.setAccessibleName("Live intraday time and sales prints")
        self.left_tabs.addTab(self.tape_table, "TIME && SALES")

        # Bulletins scroll container (Arabic RTL safe, zero horizontal overflow)
        self.bulletins_scroll = QScrollArea()
        self.bulletins_scroll.setWidgetResizable(True)
        self.bulletins_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.bulletins_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.bulletins_scroll.setAccessibleName("EGX live market bulletins")
        self._bulletins_body = QWidget()
        self._bulletins_body.setMinimumWidth(0)
        self._bulletins_layout = QVBoxLayout(self._bulletins_body)
        self._bulletins_layout.setContentsMargins(4, 4, 6, 4)
        self._bulletins_layout.setSpacing(6)
        self.bulletins_scroll.setWidget(self._bulletins_body)
        self._render_bulletins([])
        self.left_tabs.addTab(self.bulletins_scroll, "BULLETINS")

        self.left_vsplitter.addWidget(self.left_tabs)
        self.left_vsplitter.setStretchFactor(0, 6)
        self.left_vsplitter.setStretchFactor(1, 4)
        self.splitter.addWidget(self.left_frame)

        # ==== CENTER PANE: 02_TACTICAL_TAPE_&_L2 ====
        self.center_frame = ChamferedFrame(
            "02_TACTICAL_TAPE_&_L2",
            hazard_stripes=True,
            chamfer=10,
            header_height=24,
            parent=self.splitter,
        )
        self.center_frame.setMinimumWidth(290)
        center_l = QVBoxLayout(self.center_frame)
        center_l.setContentsMargins(0, 0, 0, 0)
        center_l.setSpacing(5)

        mode_row = QHBoxLayout()
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.setSpacing(4)
        self._mode_group = QButtonGroup(self)
        self._mode_btns: dict[str, QPushButton] = {}
        for mode_key, label in (("5m_live", "5M LIVE"), ("1d_halan", "1D HALAN"), ("1d_eod", "1D EOD")):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setMinimumWidth(0)
            btn.setStyleSheet("min-height: 22px; padding: 1px 7px; font-size: 10px;")
            btn.setAccessibleName(f"Switch chart mode to {label}")
            btn.clicked.connect(lambda _=False, mk=mode_key: self._set_chart_mode(mk))
            self._mode_group.addButton(btn)
            self._mode_btns[mode_key] = btn
            mode_row.addWidget(btn)
        self._mode_btns["5m_live"].setChecked(True)

        self.vwap_readout = QLabel("VWAP —  ·  AGGR BUY —")
        self.vwap_readout.setFont(mono_font(10, weight=QFont.Weight.Bold))
        self.vwap_readout.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.vwap_readout.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.vwap_readout.setStyleSheet(f"color: {COLORS['text_secondary']}; background: transparent; border: none;")
        mode_row.addWidget(self.vwap_readout, 1)
        center_l.addLayout(mode_row)

        self.center_vsplitter = QSplitter(Qt.Orientation.Vertical, self.center_frame)
        self.center_vsplitter.setChildrenCollapsible(False)
        center_l.addWidget(self.center_vsplitter, 1)

        self.chart = PriceChartWidget(
            default_bars=60,
            chart_theme=self._chart_theme,
            reduced_motion=self._reduced_motion,
            embedded=True,
            parent=self.center_vsplitter,
        )
        self.chart.setMinimumWidth(0)
        self.chart.header_label.setVisible(False)
        self.chart.canvas.setMinimumHeight(165)
        self.chart.statusMessage.connect(self.statusMessage.emit)
        self.center_vsplitter.addWidget(self.chart)

        self.orderbook = OrderBookWidget(
            live_tick_accents=self._live_accents,
            max_levels=12,
            parent=self.center_vsplitter,
        )
        self.center_vsplitter.addWidget(self.orderbook)
        self.center_vsplitter.setStretchFactor(0, 6)
        self.center_vsplitter.setStretchFactor(1, 5)
        self.splitter.addWidget(self.center_frame)

        # ==== RIGHT PANE: 03_TELDA_DESK_&_BLOTTER ====
        self.right_frame = ChamferedFrame(
            "03_TELDA_DESK_&_BLOTTER",
            hazard_stripes=True,
            chamfer=10,
            header_height=24,
            parent=self.splitter,
        )
        self.right_frame.setMinimumWidth(235)
        right_l = QVBoxLayout(self.right_frame)
        right_l.setContentsMargins(0, 0, 0, 0)
        right_l.setSpacing(0)

        self.right_tabs = QTabWidget(self.right_frame)
        self.right_tabs.setMinimumWidth(0)
        self.right_tabs.setAccessibleName("Telda ticket desk and shadow blotter tabs")
        right_l.addWidget(self.right_tabs, 1)

        # Tab 0: TELDA TICKET
        self.ticket_drawer = TeldaTicketDrawer(
            max_order_egp=self._max_ticket_egp,
            reduced_motion=self._reduced_motion,
            live_tick_accents=self._live_accents,
            parent=self.right_tabs,
        )
        self.ticket_drawer.sendWebRequested.connect(self.sendWebTicketRequested.emit)
        self.ticket_drawer.sendCliRequested.connect(self.sendCliTicketRequested.emit)
        self.ticket_drawer.logShadowRequested.connect(self.logShadowRequested.emit)
        self.ticket_drawer.copyTicketRequested.connect(self._on_copy_ticket_payload)
        self.right_tabs.addTab(self.ticket_drawer, "TELDA TICKET")

        # Tab 1: SHADOW & BLOTTER
        self.blotter_scroll = QScrollArea(self.right_tabs)
        self.blotter_scroll.setWidgetResizable(True)
        self.blotter_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.blotter_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.blotter_scroll.setAccessibleName("Intraday shadow ledger and local Telda blotter")

        blotter_body = QWidget()
        blotter_body.setMinimumWidth(0)
        blotter_body.setStyleSheet(f"background-color: {COLORS['surface']}; color: {COLORS['text_primary']};")
        bl_l = QVBoxLayout(blotter_body)
        bl_l.setContentsMargins(6, 6, 8, 8)
        bl_l.setSpacing(8)
        self.blotter_scroll.setWidget(blotter_body)

        # Shadow Expectancy KPI Strip
        kpi_box = QFrame(blotter_body)
        kpi_box.setMinimumWidth(0)
        kpi_box.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['surface_raised']}; border: 1px solid {COLORS['divider']}; }}"
        )
        kpi_g = QGridLayout(kpi_box)
        kpi_g.setContentsMargins(6, 5, 6, 5)
        kpi_g.setHorizontalSpacing(6)
        kpi_g.setVerticalSpacing(3)
        kpi_g.setColumnStretch(0, 1)
        kpi_g.setColumnStretch(1, 1)

        self._shadow_kpis: dict[str, QLabel] = {}
        for idx, (k, caption) in enumerate(
            (
                ("logged", "SHADOW LOGGED"),
                ("win_rate", "WIN RATE"),
                ("mean_net", "MEAN NET %"),
                ("expectancy", "EXPECTANCY %"),
            )
        ):
            r, c = divmod(idx, 2)
            cap_l = QLabel(caption)
            cap_l.setFont(mono_font(9, weight=QFont.Weight.Bold))
            cap_l.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            cap_l.setStyleSheet(f"color: {COLORS['text_muted']}; border: none; background: transparent;")
            val_l = QLabel("—")
            val_l.setFont(mono_font(11, weight=QFont.Weight.Bold))
            val_l.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            val_l.setStyleSheet(f"color: {COLORS['text_primary']}; border: none; background: transparent;")
            kpi_g.addWidget(cap_l, r * 2, c)
            kpi_g.addWidget(val_l, r * 2 + 1, c)
            self._shadow_kpis[k] = val_l
        bl_l.addWidget(kpi_box)

        # Recent Dispatched Tickets
        tkt_hdr = QLabel("RECENT TELDA TICKETS")
        tkt_hdr.setFont(mono_font(10, weight=QFont.Weight.Bold))
        tkt_hdr.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        tkt_hdr.setStyleSheet(f"color: {COLORS['text_secondary']}; border: none; background: transparent;")
        bl_l.addWidget(tkt_hdr)

        self.tickets_table = QTableWidget(0, 5, blotter_body)
        self.tickets_table.setHorizontalHeaderLabels(["SYM", "SIDE", "PX", "QTY", "STAT"])
        self.tickets_table.setMinimumWidth(0)
        self.tickets_table.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.tickets_table.setFixedHeight(112)
        self.tickets_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tickets_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tickets_table.setAlternatingRowColors(True)
        self.tickets_table.verticalHeader().setVisible(False)
        self.tickets_table.verticalHeader().setDefaultSectionSize(21)
        self.tickets_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tickets_table.horizontalHeader().setMinimumSectionSize(24)
        self.tickets_table.setAccessibleName("Recent dispatched Telda tickets")
        bl_l.addWidget(self.tickets_table)

        # Local Telda Positions & Unrealized P&L
        pos_hdr = QLabel("LOCAL TELDA POSITIONS & P&L")
        pos_hdr.setFont(mono_font(10, weight=QFont.Weight.Bold))
        pos_hdr.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        pos_hdr.setStyleSheet(f"color: {COLORS['text_secondary']}; border: none; background: transparent;")
        bl_l.addWidget(pos_hdr)

        self.pnl_summary_label = QLabel("OPEN: 0  ·  UNRL P&L: —")
        self.pnl_summary_label.setFont(mono_font(10))
        self.pnl_summary_label.setWordWrap(True)
        self.pnl_summary_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.pnl_summary_label.setStyleSheet(f"color: {COLORS['text_muted']}; border: none; background: transparent;")
        bl_l.addWidget(self.pnl_summary_label)

        self.positions_table = QTableWidget(0, 5, blotter_body)
        self.positions_table.setHorizontalHeaderLabels(["SYM", "QTY", "AVG", "LAST", "P&L%"])
        self.positions_table.setMinimumWidth(0)
        self.positions_table.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.positions_table.setFixedHeight(112)
        self.positions_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.positions_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.positions_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.positions_table.setAlternatingRowColors(True)
        self.positions_table.verticalHeader().setVisible(False)
        self.positions_table.verticalHeader().setDefaultSectionSize(21)
        self.positions_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.positions_table.horizontalHeader().setMinimumSectionSize(24)
        self.positions_table.setAccessibleName("Local Telda open positions and unrealized PnL")
        bl_l.addWidget(self.positions_table)

        # Quick inline + ADD POSITION / CLOSE bar (compact 2-row grid for 980px zero overflow)
        add_box = QFrame(blotter_body)
        add_box.setMinimumWidth(0)
        add_box.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['surface_raised']}; border: 1px solid {COLORS['divider']}; }}"
        )
        add_g = QGridLayout(add_box)
        add_g.setContentsMargins(6, 5, 6, 5)
        add_g.setHorizontalSpacing(4)
        add_g.setVerticalSpacing(4)
        add_g.setColumnStretch(0, 2)
        add_g.setColumnStretch(1, 2)
        add_g.setColumnStretch(2, 2)

        self.pos_symbol_input = QLineEdit()
        self.pos_symbol_input.setPlaceholderText("SYM")
        self.pos_symbol_input.setMinimumWidth(0)
        self.pos_symbol_input.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.pos_symbol_input.setAccessibleName("New position ticker symbol")

        self.pos_qty_spin = QSpinBox()
        self.pos_qty_spin.setRange(1, 10_000_000)
        self.pos_qty_spin.setValue(100)
        self.pos_qty_spin.setMinimumWidth(0)
        self.pos_qty_spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.pos_qty_spin.setAccessibleName("New position share quantity")

        self.pos_price_spin = QDoubleSpinBox()
        self.pos_price_spin.setRange(0.01, 1_000_000.0)
        self.pos_price_spin.setDecimals(2)
        self.pos_price_spin.setValue(10.0)
        self.pos_price_spin.setMinimumWidth(0)
        self.pos_price_spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.pos_price_spin.setAccessibleName("New position entry price in EGP")

        self.add_position_btn = QPushButton("+ ADD POSITION")
        self.add_position_btn.setMinimumWidth(0)
        self.add_position_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.add_position_btn.setAccessibleName("Add local Telda position to blotter")
        self.add_position_btn.clicked.connect(self._on_add_position_clicked)

        self.close_position_btn = QPushButton("CLOSE SEL")
        self.close_position_btn.setMinimumWidth(0)
        self.close_position_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.close_position_btn.setAccessibleName("Close selected Telda position")
        self.close_position_btn.clicked.connect(self._on_close_position_clicked)

        add_g.addWidget(self.pos_symbol_input, 0, 0)
        add_g.addWidget(self.pos_qty_spin, 0, 1)
        add_g.addWidget(self.pos_price_spin, 0, 2)
        add_g.addWidget(self.add_position_btn, 1, 0, 1, 2)
        add_g.addWidget(self.close_position_btn, 1, 2)
        bl_l.addWidget(add_box)

        # Recent Shadow Entries
        sh_hdr = QLabel("SHADOW SCALP LOG")
        sh_hdr.setFont(mono_font(10, weight=QFont.Weight.Bold))
        sh_hdr.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        sh_hdr.setStyleSheet(f"color: {COLORS['text_secondary']}; border: none; background: transparent;")
        bl_l.addWidget(sh_hdr)

        self.shadow_table = QTableWidget(0, 4, blotter_body)
        self.shadow_table.setHorizontalHeaderLabels(["SYM", "STAT", "ENTRY", "NET%"])
        self.shadow_table.setMinimumWidth(0)
        self.shadow_table.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.shadow_table.setFixedHeight(96)
        self.shadow_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.shadow_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.shadow_table.setAlternatingRowColors(True)
        self.shadow_table.verticalHeader().setVisible(False)
        self.shadow_table.verticalHeader().setDefaultSectionSize(20)
        self.shadow_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.shadow_table.horizontalHeader().setMinimumSectionSize(24)
        self.shadow_table.setAccessibleName("Recent shadow scalp log entries")
        bl_l.addWidget(self.shadow_table)
        bl_l.addStretch(1)

        self.right_tabs.addTab(self.blotter_scroll, "SHADOW && BLOTTER")
        self.splitter.addWidget(self.right_frame)

        # Balanced 3-pane stretch factors & compact-safe initial sizes
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 5)
        self.splitter.setStretchFactor(2, 3)
        self.splitter.setSizes([340, 560, 310])

        self.apply_settings(self._settings)

    # -- Public API --

    def focus_search(self) -> None:
        self.search_input.setFocus()
        self.search_input.selectAll()

    def set_window_minimized(self, minimized: bool) -> None:
        self.ticket_drawer.set_window_minimized(bool(minimized))

    def apply_settings(self, settings: Any) -> None:
        self._settings = settings or self._settings
        chart_theme = str(getattr(self._settings, "chart_theme", "tactical_dark") or "tactical_dark")
        reduced_motion = bool(getattr(self._settings, "reduced_motion", False))
        live_accents = bool(getattr(self._settings, "live_tick_accents", False))
        max_egp = _finite_float(getattr(self._settings, "max_ticket_egp", None))

        self._chart_theme = chart_theme
        self._reduced_motion = reduced_motion
        self._live_accents = live_accents
        if max_egp is not None and max_egp > 0:
            self._max_ticket_egp = max_egp

        self.chart.set_chart_theme(chart_theme)
        self.chart.set_reduced_motion(reduced_motion)
        self.orderbook.set_live_accents(live_accents)
        self.ticket_drawer.set_reduced_motion(reduced_motion)
        self.ticket_drawer.set_live_accents(live_accents)
        self.ticket_drawer.set_max_order_egp(self._max_ticket_egp)

        density = str(getattr(self._settings, "density", "standard") or "standard")
        row_h = 22 if density == "compact" else (28 if density == "comfortable" else 24)
        self.watchlist_table.verticalHeader().setDefaultSectionSize(row_h)

        self._refresh_header_styles()
        self._refresh_active_quote_strip()
        self._render_tape_table(self._active_bundle.get("tape"))
        self._refresh_position_accents()

    def _refresh_position_accents(self) -> None:
        for r_idx, p in enumerate(self._positions):
            item = self.positions_table.item(r_idx, 4)
            if item is None:
                continue
            if self._live_accents:
                qty = _finite_float(p.get("quantity", p.get("qty"))) or 0.0
                avg = _finite_float(p.get("entry_price", p.get("avg_price", p.get("cost_basis")))) or 0.0
                last = _finite_float(p.get("last_price", p.get("current_price"))) or avg
                _ = qty
                unrl_pct = ((last - avg) / avg * 100.0) if avg > 0 else 0.0
                item.setForeground(QColor(_LIVE_ACCENTS["up"] if unrl_pct >= 0 else _LIVE_ACCENTS["down"]))
            else:
                item.setForeground(QColor(COLORS["text_primary"]))

    def set_snapshot(self, snapshot: dict[str, Any] | None) -> None:
        self._snapshot = snapshot
        self._eod_by_symbol = {}
        for row in (snapshot or {}).get("signals") or []:
            if isinstance(row, dict):
                sym = str(row.get("symbol") or "").strip().upper()
                if sym:
                    self._eod_by_symbol[sym] = row
        self._refresh_active_quote_strip()
        if self._chart_mode == "1d_eod" and self._active_symbol:
            self._refresh_chart()

    def set_live_overview(
        self,
        market_open: dict[str, Any] | None,
        activity: dict[str, Any] | None,
        indices: list[dict[str, Any]] | None,
        halan_status: str = "OFFLINE",
    ) -> None:
        raw = str(halan_status or "OFFLINE").strip().upper()
        if raw in ("OK", "LINKED", "ONLINE", "CONNECTED"):
            self._halan_status = "LINKED"
        elif raw in ("BACKOFF", "RATE_LIMITED"):
            self._halan_status = "BACKOFF"
        elif raw in ("AUTH_REQUIRED", "AUTH"):
            self._halan_status = "AUTH"
        else:
            self._halan_status = "OFFLINE"

        is_open = None
        if isinstance(market_open, dict):
            if "isOpen" in market_open:
                is_open = bool(market_open.get("isOpen"))
            elif "is_open" in market_open:
                is_open = bool(market_open.get("is_open"))
        mkt_tag = "OPEN" if is_open is True else ("CLOSED" if is_open is False else "STANDBY")
        self.halan_status_btn.setText(f"HALAN: {self._halan_status} · {mkt_tag}")
        self._refresh_header_styles()

    def set_sniper_watchlist(self, rows: list[dict[str, Any]]) -> None:
        normalized: list[dict[str, Any]] = []
        for item in rows or []:
            d = _as_dict(item)
            if d:
                normalized.append(d)
        self._watchlist_rows = normalized
        self._render_watchlist_table()

    def set_active_security(self, bundle: dict[str, Any]) -> None:
        self._active_bundle = dict(bundle or {})
        sym = str(self._active_bundle.get("symbol") or "").strip().upper()
        isin = str(self._active_bundle.get("isin") or "").strip().upper()
        self._active_symbol = sym
        self.eod_jump_btn.setEnabled(bool(sym))

        if sym:
            self.center_frame.set_title(f"02_TACTICAL_TAPE_&_L2 // {sym}")
            self.pos_symbol_input.setText(sym)
        else:
            self.center_frame.set_title("02_TACTICAL_TAPE_&_L2")

        quote = _as_dict(self._active_bundle.get("quote"))
        last_px = _finite_float(quote.get("lastTradePrice", quote.get("last_price", quote.get("closePrice"))))
        if last_px is not None and last_px > 0:
            self.pos_price_spin.setValue(last_px)

        self._refresh_active_quote_strip()

        # Order Book
        book = self._active_bundle.get("order_book")
        self.orderbook.set_symbol_label(sym)
        self.orderbook.set_order_book(book if isinstance(book, dict) else (_as_dict(book) or None))

        # Intraday Tape & VWAP readout
        tape = self._active_bundle.get("tape")
        self._render_tape_table(tape)
        self._update_vwap_readout(tape)

        # Bulletins (Arabic RTL safe)
        bulletins = self._active_bundle.get("bulletins") or []
        self._render_bulletins(bulletins)

        # Chart (choose best available bars cleanly if 5m_live is empty and daily exists)
        self._refresh_chart()

        # Telda Ticket Drawer
        scalp = self._active_bundle.get("scalp_signal")
        if scalp:
            self.ticket_drawer.load_from_scalp(_as_dict(scalp))
        elif sym:
            meta = _as_dict(self._active_bundle.get("meta") or self._active_bundle.get("fundamentals"))
            is_otc = bool(
                self._active_bundle.get("is_otc")
                or (isinstance(book, dict) and book.get("is_otc"))
                or meta.get("is_otc")
            )
            is_t0 = bool(self._active_bundle.get("is_t0_eligible", meta.get("is_t0_eligible", True)))
            self.ticket_drawer.load_symbol_quote(sym, isin, quote, is_t0_eligible=is_t0, is_otc=is_otc)

    def set_blotter_state(
        self,
        tickets: list[dict[str, Any]],
        positions: list[dict[str, Any]],
        shadow_summary: dict[str, Any],
        shadow_entries: list[dict[str, Any]],
    ) -> None:
        # 1. Shadow KPIs
        ss = _as_dict(shadow_summary)
        total = int(ss.get("total_logged", ss.get("total", len(shadow_entries or []))) or 0)
        resolved = int(ss.get("resolved", 0) or 0)
        win_rate = _finite_float(ss.get("win_rate"))
        mean_net = _finite_float(ss.get("mean_net_return_pct"))
        expectancy = _finite_float(ss.get("expectancy_pct"))

        self._shadow_kpis["logged"].setText(f"{total} ({resolved} RES)")
        self._shadow_kpis["win_rate"].setText(
            f"{win_rate * 100.0:.1f}%" if (win_rate is not None and win_rate <= 1.0) else (f"{win_rate:.1f}%" if win_rate is not None else "—")
        )
        self._shadow_kpis["mean_net"].setText(f"{mean_net:+.2f}%" if mean_net is not None else "—")
        self._shadow_kpis["expectancy"].setText(f"{expectancy:+.2f}%" if expectancy is not None else "—")

        # 2. Recent Dispatched Tickets
        tkts = [_as_dict(t) for t in (tickets or [])][:25]
        self.tickets_table.setRowCount(len(tkts))
        for r_idx, t in enumerate(tkts):
            px = _finite_float(t.get("limit_price"))
            qty = _finite_float(t.get("quantity"))
            vals = [
                str(t.get("symbol") or "—").upper(),
                str(t.get("side") or "BUY").upper(),
                f"{px:.{price_decimals(px)}f}" if px is not None else "—",
                f"{int(round(qty)):,}" if qty is not None else "—",
                str(t.get("status") or "DRAFT").upper()[:8],
            ]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c_idx in (2, 3):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.tickets_table.setItem(r_idx, c_idx, item)

        # 3. Local Telda Positions & Unrealized P&L
        pos_list = [_as_dict(p) for p in (positions or [])]
        self._positions = pos_list
        self.positions_table.setRowCount(len(pos_list))
        tot_cost = 0.0
        tot_unrl = 0.0
        for r_idx, p in enumerate(pos_list):
            sym = str(p.get("symbol") or "—").upper()
            qty = _finite_float(p.get("quantity", p.get("qty"))) or 0.0
            avg = _finite_float(p.get("entry_price", p.get("avg_price", p.get("cost_basis")))) or 0.0
            last = _finite_float(p.get("last_price", p.get("current_price"))) or avg
            cost = qty * avg
            unrl = (last - avg) * qty
            unrl_pct = ((last - avg) / avg * 100.0) if avg > 0 else 0.0
            tot_cost += cost
            tot_unrl += unrl

            dp = price_decimals(avg or last)
            vals = [
                sym,
                f"{int(round(qty)):,}",
                f"{avg:.{dp}f}",
                f"{last:.{dp}f}",
                f"{unrl_pct:+.2f}%",
            ]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c_idx > 0:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c_idx == 4 and self._live_accents:
                    item.setForeground(QColor(_LIVE_ACCENTS["up"] if unrl_pct >= 0 else _LIVE_ACCENTS["down"]))
                self.positions_table.setItem(r_idx, c_idx, item)

        tot_pct = (tot_unrl / tot_cost * 100.0) if tot_cost > 0 else 0.0
        self.pnl_summary_label.setText(
            f"OPEN: {len(pos_list)}  ·  COST: {tot_cost:,.0f}  ·  UNRL: {tot_unrl:+,.0f} ({tot_pct:+.2f}%)"
        )

        # 4. Recent Shadow Entries
        sh_rows = [_as_dict(e) for e in (shadow_entries or [])][:25]
        self.shadow_table.setRowCount(len(sh_rows))
        for r_idx, e in enumerate(sh_rows):
            entry_px = _finite_float(e.get("limit_entry", e.get("entry_price")))
            net_ret = _finite_float(e.get("net_return_pct", e.get("net_target_pct")))
            vals = [
                str(e.get("symbol") or "—").upper(),
                str(e.get("status") or e.get("outcome") or "LOGGED").upper()[:8],
                f"{entry_px:.{price_decimals(entry_px)}f}" if entry_px is not None else "—",
                f"{net_ret:+.2f}%" if net_ret is not None else "—",
            ]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c_idx in (2, 3):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.shadow_table.setItem(r_idx, c_idx, item)

    def set_bridge_status(self, cli_ready: bool, telda_detected: bool, status_text: str = "") -> None:
        self.ticket_drawer.set_bridge_status(cli_ready, telda_detected, status_text)

    # -- Internal Helpers --

    def _refresh_header_styles(self) -> None:
        if self._halan_status == "LINKED" and self._live_accents:
            self.halan_status_btn.setStyleSheet(
                f"background-color: #0C1E15; color: {_LIVE_ACCENTS['up']}; border: 1px solid {_LIVE_ACCENTS['up']}; "
                f"min-height: 24px; padding: 2px 8px; font-family: 'Consolas', 'Courier New'; font-size: 10px; font-weight: 700;"
            )
        elif self._halan_status == "BACKOFF" and self._live_accents:
            self.halan_status_btn.setStyleSheet(
                f"background-color: #1F1A0B; color: {_LIVE_ACCENTS['warn']}; border: 1px solid {_LIVE_ACCENTS['warn']}; "
                f"min-height: 24px; padding: 2px 8px; font-family: 'Consolas', 'Courier New'; font-size: 10px; font-weight: 700;"
            )
        else:
            self.halan_status_btn.setStyleSheet("")

    def _on_lookup_submit(self) -> None:
        q = self.search_input.text().strip()
        if not q:
            return
        self.tickerLookupRequested.emit(q)

    def _on_open_candidates(self) -> None:
        if self._active_symbol:
            self.openCandidatesRequested.emit(self._active_symbol)

    def _set_status_filter(self, key: str) -> None:
        self._status_filter = key
        for k, btn in self._filter_btns.items():
            btn.setChecked(k == key)
        self._render_watchlist_table()

    def _set_chart_mode(self, mode: str) -> None:
        if mode not in ("5m_live", "1d_halan", "1d_eod"):
            return
        self._chart_mode = mode
        for mk, btn in self._mode_btns.items():
            btn.setChecked(mk == mode)
        self._refresh_chart()

    def _render_watchlist_table(self) -> None:
        needle = self.watchlist_filter.text().strip().lower()
        filtered: list[dict[str, Any]] = []
        for row in self._watchlist_rows:
            st = str(row.get("status") or "WATCH").upper()
            if self._status_filter != "ALL" and st != self._status_filter:
                continue
            if needle:
                hay = " ".join(
                    [
                        str(row.get("symbol") or ""),
                        str(row.get("company") or ""),
                        st,
                        " ".join(str(r) for r in (row.get("pass_reasons") or [])),
                        " ".join(str(r) for r in (row.get("block_reasons") or [])),
                    ]
                ).lower()
                if needle not in hay:
                    continue
            filtered.append(row)

        self._populating_watchlist = True
        try:
            self.watchlist_table.setRowCount(len(filtered))
            for r_idx, row in enumerate(filtered):
                sym = str(row.get("symbol") or "—").upper()
                last = _finite_float(row.get("last_price"))
                chg = _finite_float(row.get("change_pct"))
                spr = _finite_float(row.get("spread_pct"))
                status = str(row.get("status") or "WATCH").upper()
                short_stat = "ACT" if status == "ACTIONABLE" else ("BLK" if status == "BLOCKED" else "WTC")
                score = _finite_float(row.get("score"))

                dp = price_decimals(last)
                vals = [
                    sym,
                    f"{last:.{dp}f}" if last is not None else "—",
                    f"{chg:+.1f}%" if chg is not None else "—",
                    f"{spr:.2f}%" if spr is not None else "—",
                    short_stat,
                    f"{score:.0f}" if score is not None else "—",
                ]
                for c_idx, txt in enumerate(vals):
                    item = QTableWidgetItem(txt)
                    item.setData(Qt.ItemDataRole.UserRole, sym)
                    if c_idx in (1, 2, 3):
                        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    elif c_idx == 4:
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    elif c_idx == 5:
                        item.setData(SORT_ROLE, score if score is not None else 0.0)
                    self.watchlist_table.setItem(r_idx, c_idx, item)
        finally:
            self._populating_watchlist = False

    def _on_watchlist_selected(self) -> None:
        if self._populating_watchlist:
            return
        rows = self.watchlist_table.selectionModel().selectedRows()
        if not rows:
            return
        item = self.watchlist_table.item(rows[0].row(), 0)
        if item is None:
            return
        sym = str(item.data(Qt.ItemDataRole.UserRole) or item.text() or "").strip().upper()
        if sym and sym != self._active_symbol:
            self.tickerLookupRequested.emit(sym)

    def _refresh_active_quote_strip(self) -> None:
        sym = self._active_symbol
        quote = _as_dict(self._active_bundle.get("quote"))
        meta = _as_dict(self._active_bundle.get("meta") or self._active_bundle.get("fundamentals"))
        scalp = _as_dict(self._active_bundle.get("scalp_signal"))
        book = _as_dict(self._active_bundle.get("order_book"))
        eod_row = self._eod_by_symbol.get(sym) if sym else None

        if not sym:
            for lbl in self._quote_cells.values():
                lbl.setText("—")
                lbl.setToolTip("")
                lbl.setStyleSheet(f"color: {COLORS['text_primary']}; background: transparent; border: none;")
            return

        comp = str(meta.get("engName") or meta.get("company") or (eod_row or {}).get("company") or "").strip()
        sec_full = f"{sym} · {comp}" if comp else sym
        self._quote_cells["symbol"].setText(sec_full)
        self._quote_cells["symbol"].setToolTip(sec_full)

        last = _finite_float(quote.get("lastTradePrice", quote.get("last_price", quote.get("closePrice"))))
        dp = price_decimals(last)
        self._quote_cells["last"].setText(f"{last:.{dp}f}" if last is not None else "—")

        chg = _finite_float(quote.get("change_pct", scalp.get("change_pct")))
        self._quote_cells["chg"].setText(f"{chg:+.2f}%" if chg is not None else "—")
        if chg is not None and self._live_accents:
            chg_col = _LIVE_ACCENTS["up"] if chg >= 0 else _LIVE_ACCENTS["down"]
        else:
            chg_col = COLORS["text_primary"]
        self._quote_cells["chg"].setStyleSheet(f"color: {chg_col}; background: transparent; border: none;")

        halt5 = _finite_float(quote.get("dist_to_halt_5pct", scalp.get("dist_to_halt_5pct")))
        self._quote_cells["halt5"].setText(f"{halt5:+.2f}%" if halt5 is not None else "—")
        if halt5 is not None and halt5 < 1.2 and self._live_accents:
            self._quote_cells["halt5"].setStyleSheet(f"color: {_LIVE_ACCENTS['warn']}; background: transparent; border: none;")
        else:
            self._quote_cells["halt5"].setStyleSheet(f"color: {COLORS['text_primary']}; background: transparent; border: none;")

        pe = _finite_float(meta.get("peRatio", meta.get("pe")))
        eps = _finite_float(meta.get("eps"))
        yld = _finite_float(meta.get("dividendYieldPct", meta.get("dividend_yield")))
        hi52 = _finite_float(meta.get("high52Week", meta.get("high_52w")))
        lo52 = _finite_float(meta.get("low52Week", meta.get("low_52w")))

        self._quote_cells["pe"].setText(fmt_num(pe, 1) if pe is not None else "—")
        self._quote_cells["eps"].setText(fmt_num(eps, 2) if eps is not None else "—")
        self._quote_cells["yield"].setText(f"{yld:.1f}%" if yld is not None else "—")
        if lo52 is not None and hi52 is not None:
            self._quote_cells["range52"].setText(f"{lo52:.1f}–{hi52:.1f}")
        else:
            self._quote_cells["range52"].setText("—")

        is_otc = bool(self._active_bundle.get("is_otc") or book.get("is_otc") or scalp.get("is_otc"))
        is_t0 = bool(self._active_bundle.get("is_t0_eligible", scalp.get("is_t0_eligible", meta.get("is_t0_eligible", True))))
        if is_otc:
            t0_txt = "OTC BLK"
            t0_col = _LIVE_ACCENTS["warn"] if self._live_accents else COLORS["text_primary"]
        elif is_t0:
            t0_txt = "T+0 OK"
            t0_col = _LIVE_ACCENTS["up"] if self._live_accents else COLORS["text_primary"]
        else:
            t0_txt = "T+2"
            t0_col = COLORS["text_secondary"]
        self._quote_cells["t0"].setText(t0_txt)
        self._quote_cells["t0"].setStyleSheet(f"color: {t0_col}; background: transparent; border: none;")

        if eod_row:
            rk = eod_row.get("candidate_rank")
            sc = _finite_float(eod_row.get("next_day_score"))
            eod_txt = f"#{rk} ({sc:.0f})" if (rk is not None and sc is not None) else (f"{sc:.0f}" if sc is not None else "TRACK")
        else:
            eod_sc = _finite_float(scalp.get("eod_score"))
            eod_txt = f"{eod_sc:.0f}" if eod_sc is not None else "—"
        self._quote_cells["eod"].setText(eod_txt)

    def _update_vwap_readout(self, tape: Any) -> None:
        tape_d = _as_dict(tape)
        scalp = _as_dict(self._active_bundle.get("scalp_signal"))
        vwap = _finite_float(tape_d.get("vwap", scalp.get("vwap")))
        aggr = _finite_float(tape_d.get("aggressor_buy_pct", scalp.get("aggressor_buy_pct")))
        net_d = _finite_float(tape_d.get("net_delta_pct"))
        dp = price_decimals(vwap)
        v_s = f"{vwap:.{dp}f}" if vwap is not None else "—"
        if aggr is not None:
            pct_val = aggr * 100.0 if aggr <= 1.0 else aggr
            a_s = f"{pct_val:.0f}%"
        else:
            a_s = "—"
        if net_d is not None:
            nd_pct = net_d * 100.0 if abs(net_d) <= 1.0 else net_d
            d_s = f" · Δ {nd_pct:+.1f}%"
        else:
            d_s = ""
        self.vwap_readout.setText(f"VWAP {v_s}  ·  BUY {a_s}{d_s}")

    def _render_tape_table(self, tape: Any) -> None:
        trades: list[dict[str, Any]] = []
        if isinstance(tape, dict):
            raw = tape.get("trades") or tape.get("prints") or tape.get("items") or []
            trades = [_as_dict(t) for t in raw]
        elif isinstance(tape, list):
            trades = [_as_dict(t) for t in tape]

        trades = trades[:80]
        self.tape_table.setRowCount(len(trades))
        for r_idx, tr in enumerate(trades):
            t_raw = str(tr.get("time_hhmmss") or tr.get("time") or tr.get("execTime") or "—")
            t_disp = t_raw[-8:] if len(t_raw) > 8 else t_raw
            px = _finite_float(tr.get("price"))
            vol = _finite_float(tr.get("volume", tr.get("qty")))
            side = str(tr.get("side") or tr.get("aggressor") or "NEUTRAL").upper()
            side_short = "BUY" if side.startswith("B") else ("SELL" if side.startswith("S") else "NEUT")

            vals = [
                t_disp,
                f"{px:.{price_decimals(px)}f}" if px is not None else "—",
                f"{int(round(vol)):,}" if vol is not None else "—",
                side_short,
            ]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c_idx in (1, 2):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                elif c_idx == 3:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if self._live_accents and c_idx in (1, 3):
                    if side_short == "BUY":
                        item.setForeground(QColor(_LIVE_ACCENTS["up"]))
                    elif side_short == "SELL":
                        item.setForeground(QColor(_LIVE_ACCENTS["down"]))
                self.tape_table.setItem(r_idx, c_idx, item)

    def _render_bulletins(self, bulletins: list[Any]) -> None:
        while self._bulletins_layout.count():
            child = self._bulletins_layout.takeAt(0)
            w = child.widget()
            if w is not None:
                w.deleteLater()

        items = [_as_dict(b) for b in (bulletins or [])][:30]
        if not items:
            empty = QLabel("NO LIVE BULLETINS // SELECT TICKER OR SYNC HALAN")
            empty.setFont(mono_font(10))
            empty.setWordWrap(True)
            empty.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            empty.setStyleSheet(f"color: {COLORS['text_muted']}; padding: 8px; background: transparent;")
            self._bulletins_layout.addWidget(empty)
            self._bulletins_layout.addStretch(1)
            return

        for b in items:
            heading = str(b.get("heading") or b.get("headingEn") or b.get("headingAr") or b.get("title") or "").strip()
            body_txt = str(b.get("content") or b.get("contentEn") or b.get("contentAr") or b.get("body") or "").strip()
            stamp = str(b.get("date") or b.get("published_at") or b.get("time") or "").strip()
            full_text = heading if (heading and not body_txt) else (f"{heading}\n{body_txt}" if heading else body_txt)
            if not full_text:
                full_text = "Market bulletin"

            card = QFrame(self._bulletins_body)
            card.setMinimumWidth(0)
            card.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['surface_raised']}; border: 1px solid {COLORS['divider']}; }}"
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(6, 4, 6, 4)
            cl.setSpacing(2)

            if stamp:
                st_lbl = QLabel(stamp[:19])
                st_lbl.setFont(mono_font(9, weight=QFont.Weight.Bold))
                st_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                st_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; border: none; background: transparent;")
                cl.addWidget(st_lbl)

            is_rtl = contains_arabic(full_text)
            txt_lbl = QLabel(full_text)
            txt_lbl.setWordWrap(True)
            txt_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            txt_lbl.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 11px; border: none; background: transparent;")
            if is_rtl:
                txt_lbl.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
                txt_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            else:
                txt_lbl.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
                txt_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            cl.addWidget(txt_lbl)
            self._bulletins_layout.addWidget(card)

        self._bulletins_layout.addStretch(1)

    def _refresh_chart(self) -> None:
        sym = self._active_symbol
        scalp = _as_dict(self._active_bundle.get("scalp_signal"))
        quote = _as_dict(self._active_bundle.get("quote"))
        tape = _as_dict(self._active_bundle.get("tape"))
        eod_row = self._eod_by_symbol.get(sym) if sym else None
        eod_charts = (self._snapshot or {}).get("charts") or {}

        if self._chart_mode == "5m_live":
            raw_bars = self._active_bundle.get("intraday_bars") or tape.get("bars") or tape.get("candles") or []
            bars = []
            for b in (raw_bars if isinstance(raw_bars, list) else []):
                if isinstance(b, (list, tuple)) and len(b) >= 6:
                    lbl = str(b[0])
                    if " " in lbl:
                        lbl = lbl.split(" ")[-1][:5]
                    bars.append([lbl, *b[1:]])
            entry = _finite_float(scalp.get("limit_entry")) or _finite_float(quote.get("lastTradePrice", quote.get("last_price")))
            target = _finite_float(scalp.get("target_price"))
            stop = _finite_float(scalp.get("stop_price"))
            source_mode = "Halan 5M Intraday"
        elif self._chart_mode == "1d_halan":
            bars = self._active_bundle.get("daily_bars") or []
            entry = _finite_float(scalp.get("limit_entry")) or _finite_float(quote.get("lastTradePrice", quote.get("last_price")))
            target = _finite_float(scalp.get("target_price"))
            stop = _finite_float(scalp.get("stop_price"))
            source_mode = "Halan 1D History"
        else:
            bars = eod_charts.get(sym) or self._active_bundle.get("daily_bars") or []
            entry = _finite_float((eod_row or {}).get("latest_close"))
            target = _finite_float((eod_row or {}).get("next_day_target"))
            stop = _finite_float((eod_row or {}).get("next_day_stop_loss"))
            source_mode = "Cloud EOD Snapshot"

        cur = str(quote.get("currency") or "EGP")
        self.chart.set_chart_context(
            symbol=sym,
            bars=list(bars) if isinstance(bars, list) else [],
            latest_close=entry,
            target=target,
            stop_loss=stop,
            adaptive_levels=(eod_row or {}).get("adaptive_levels") if self._chart_mode == "1d_eod" else None,
            currency=cur,
            policy="scalp-t0-net3.5" if self._chart_mode != "1d_eod" else str((self._snapshot or {}).get("selection_policy") or "eod"),
            source_mode=source_mode,
        )

    def _on_copy_ticket_payload(self, payload: dict[str, Any]) -> None:
        summary = (
            f"TELDA {payload.get('side', 'BUY')} LIMIT {payload.get('symbol', '')} ({payload.get('isin', '')}) | "
            f"QTY {payload.get('quantity', 0)} @ {payload.get('limit_price', 0)} EGP | "
            f"STOP {payload.get('stop_price', 0)} | TARGET {payload.get('target_price', 0)} | "
            f"EST {payload.get('estimated_value_egp', 0):,.0f} EGP"
        )
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(summary)
        self.statusMessage.emit(f"Copied Telda limit ticket for {payload.get('symbol', 'security')} to clipboard.")

    def _on_add_position_clicked(self) -> None:
        sym = self.pos_symbol_input.text().strip().upper() or self._active_symbol
        if not sym:
            self.statusMessage.emit("Enter a symbol before adding a Telda position.")
            return
        qty = int(self.pos_qty_spin.value())
        entry_px = float(self.pos_price_spin.value())
        payload = {
            "symbol": sym,
            "isin": str(self._active_bundle.get("isin") or "") if sym == self._active_symbol else "",
            "quantity": qty,
            "entry_price": round(entry_px, 4),
        }
        self.addPositionRequested.emit(payload)
        self.statusMessage.emit(f"Added Telda position {sym} ({qty} sh @ {entry_px:.2f} EGP).")

    def _on_close_position_clicked(self) -> None:
        rows = self.positions_table.selectionModel().selectedRows()
        if not rows:
            self.statusMessage.emit("Select an open position row to close.")
            return
        idx = rows[0].row()
        if idx < 0 or idx >= len(self._positions):
            return
        pos = self._positions[idx]
        pos_id = str(pos.get("position_id") or pos.get("id") or pos.get("symbol") or "")
        exit_px = _finite_float(pos.get("last_price")) or float(self.pos_price_spin.value())
        if pos_id:
            self.closePositionRequested.emit(pos_id, float(exit_px))
            self.statusMessage.emit(f"Closing position {pos.get('symbol', pos_id)} @ {exit_px:.2f} EGP.")
