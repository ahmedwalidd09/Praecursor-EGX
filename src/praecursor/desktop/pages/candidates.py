"""Candidates workspace: 3-pane SIGNAL_MATRIX, Tactical Price HUD, and Sections A-F Inspector."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QItemSelectionModel, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.models.candidates import (
    SYMBOL_ROLE,
    CandidatesFilterProxyModel,
    CandidatesTableModel,
    price_decimals,
    signal_currency,
)
from praecursor.desktop.services.intraday_scalp import evaluate_eod_plan_live
from praecursor.desktop.services.settings import DesktopSettings
from praecursor.desktop.theme import COLORS, mono_font
from praecursor.desktop.widgets.candidate_detail import CandidateDetailPanel
from praecursor.desktop.widgets.fui_primitives import ChamferedFrame, LBracketSelectionDelegate
from praecursor.desktop.widgets.price_chart import PriceChartWidget
from praecursor.desktop.widgets.source_badge import SourceBadge

_LIVE_ACCENTS: dict[str, str] = {
    "up": "#39D98A",
    "down": "#F05454",
    "warn": "#F2C94C",
}


class CandidatesPage(QWidget):
    """Master-detail tactical trading desk workspace for EGX candidates and chart verification."""

    openHistoryRequested = Signal(str)
    openOperationsRequested = Signal()
    openTerminalRequested = Signal(str)
    statusMessage = Signal(str)
    splitterMoved = Signal(list)

    def __init__(self, settings: DesktopSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._snapshot: dict[str, Any] | None = None
        self._selected_symbol: str | None = None
        self._current_row: dict[str, Any] | None = None
        self._live_quotes: dict[str, dict[str, Any]] = {}
        self._horizon: str = "next_day"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # 3-Pane Horizontal Splitter: SIGNAL_MATRIX | TACTICAL PRICE HUD | INSPECTOR A-F
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.splitterMoved.connect(lambda _pos, _idx: self.splitterMoved.emit(self.splitter.sizes()))
        root.addWidget(self.splitter, 1)

        # Left Pane: SIGNAL_MATRIX
        matrix_card = ChamferedFrame("SIGNAL_MATRIX", hazard_stripes=True, chamfer=10, header_height=26)
        matrix_card.setMinimumWidth(230)
        matrix_layout = QVBoxLayout(matrix_card)
        matrix_layout.setContentsMargins(0, 0, 0, 0)
        matrix_layout.setSpacing(6)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Filter symbol / reason... (Ctrl+F)")
        self.search_input.setAccessibleName("Filter candidates")
        self.search_input.setStyleSheet("min-height: 26px; padding: 2px 8px; font-size: 12px;")
        self.search_input.textChanged.connect(self._on_search_changed)
        matrix_layout.addWidget(self.search_input)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(4)
        btn_style = "min-height: 24px; padding: 2px 6px; font-size: 11px;"

        self._bucket_group = QButtonGroup(self)
        self._bucket_btns: dict[str, QPushButton] = {}
        for key, label in (("shortlist", "TOP 5"), ("eligible", "ELIGIBLE"), ("all", "ALL")):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setStyleSheet(btn_style)
            btn.clicked.connect(lambda _=False, k=key: self._set_bucket(k))
            self._bucket_group.addButton(btn)
            self._bucket_btns[key] = btn
            ctrl_row.addWidget(btn)
        self._bucket_btns["shortlist"].setChecked(True)

        ctrl_row.addStretch(1)

        self._horizon_group = QButtonGroup(self)
        self._horizon_btns: dict[str, QPushButton] = {}
        for key, label in (("next_day", "1D"), ("swing", "20D")):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setStyleSheet(btn_style)
            btn.clicked.connect(lambda _=False, k=key: self._set_horizon(k))
            self._horizon_group.addButton(btn)
            self._horizon_btns[key] = btn
            ctrl_row.addWidget(btn)
        self._horizon_btns["next_day"].setChecked(True)
        matrix_layout.addLayout(ctrl_row)

        self.count_label = QLabel("0 visible")
        self.count_label.setProperty("role", "muted")
        self.count_label.setWordWrap(True)
        self.count_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        matrix_layout.addWidget(self.count_label)

        self._model = CandidatesTableModel(self)
        self._proxy = CandidatesFilterProxyModel(self)
        self._proxy.setSourceModel(self._model)
        self._proxy.set_bucket("shortlist")

        self.table = QTableView()
        self.table.setModel(self._proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.setAccessibleName("EGX candidate signals table")
        self.table.setItemDelegate(
            LBracketSelectionDelegate(score_column=4, score_max=100.0, segments=10, parent=self.table)
        )
        # Surface Rank -> Symbol -> Score [|||||||| ] first while preserving logical columns 0..9
        self.table.horizontalHeader().moveSection(4, 2)
        self.table.setColumnWidth(0, 42)
        self.table.setColumnWidth(1, 64)
        self.table.setColumnWidth(4, 128)
        self.table.selectionModel().currentRowChanged.connect(self._on_current_row_changed)
        self._proxy.modelReset.connect(self._reselect_or_first)
        self._proxy.layoutChanged.connect(self._reselect_or_first)
        matrix_layout.addWidget(self.table, 1)

        self.splitter.addWidget(matrix_card)

        # Center Pane: TACTICAL PRICE HUD
        self.chart_frame = ChamferedFrame("TACTICAL PRICE HUD", hazard_stripes=True, chamfer=10, header_height=26)
        self.chart_frame.setMinimumWidth(290)
        chart_layout = QVBoxLayout(self.chart_frame)
        chart_layout.setContentsMargins(0, 0, 0, 0)
        chart_layout.setSpacing(4)

        # Compact LIVE TAPE OVERLAY bar (EOD plan vs. live Halan quote + Terminal jump)
        self.live_tape_bar = QFrame(self.chart_frame)
        self.live_tape_bar.setObjectName("candidatesLiveOverlayBar")
        self.live_tape_bar.setMinimumWidth(0)
        self.live_tape_bar.setStyleSheet(
            f"QFrame#candidatesLiveOverlayBar {{ background-color: {COLORS['surface_raised']}; "
            f"border: 1px solid {COLORS['divider']}; }}"
        )
        overlay_l = QHBoxLayout(self.live_tape_bar)
        overlay_l.setContentsMargins(6, 3, 6, 3)
        overlay_l.setSpacing(6)

        self.live_overlay_label = QLabel("LIVE TAPE: STANDBY")
        self.live_overlay_label.setFont(mono_font(10, weight=QFont.Weight.Bold))
        self.live_overlay_label.setMinimumWidth(0)
        self.live_overlay_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.live_overlay_label.setStyleSheet(
            f"color: {COLORS['text_secondary']}; background: transparent; border: none;"
        )
        overlay_l.addWidget(self.live_overlay_label, 1)

        self.live_status_badge = SourceBadge("LIVE TAPE: OFFLINE", variant="muted", parent=self.live_tape_bar)
        overlay_l.addWidget(self.live_status_badge, 0)

        self.terminal_jump_btn = QPushButton("TERMINAL")
        self.terminal_jump_btn.setAccessibleName("Open selected symbol in Terminal")
        self.terminal_jump_btn.setEnabled(False)
        self.terminal_jump_btn.setStyleSheet("min-height: 22px; padding: 2px 8px; font-size: 10px;")
        self.terminal_jump_btn.clicked.connect(self._on_open_terminal_clicked)
        overlay_l.addWidget(self.terminal_jump_btn, 0)

        chart_layout.addWidget(self.live_tape_bar, 0)

        self.chart = PriceChartWidget(
            default_bars=settings.chart_bars,
            chart_theme=settings.chart_theme,
            reduced_motion=settings.reduced_motion,
            embedded=True,
            parent=self,
        )
        self.chart.statusMessage.connect(self.statusMessage.emit)
        chart_layout.addWidget(self.chart, 1)
        self.splitter.addWidget(self.chart_frame)

        # Right Pane: INSPECTOR // SECTIONS A-F
        self.detail = CandidateDetailPanel(self)
        self.detail.setMinimumWidth(240)
        self.detail.openHistoryRequested.connect(self.openHistoryRequested.emit)
        self.detail.openOperationsRequested.connect(self.openOperationsRequested.emit)
        self.detail.statusMessage.connect(self.statusMessage.emit)
        self.splitter.addWidget(self.detail)

        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 5)
        self.splitter.setStretchFactor(2, 3)

        sizes = settings.candidate_splitter_sizes or []
        if len(sizes) >= 3:
            self.splitter.setSizes([max(230, int(sizes[0])), max(290, int(sizes[1])), max(240, int(sizes[2]))])
        else:
            self.splitter.setSizes([300, 500, 300])

        self.apply_settings(settings)

    def apply_settings(self, settings: DesktopSettings) -> None:
        self._settings = settings
        row_h = 26 if settings.density == "compact" else (38 if settings.density == "comfortable" else 31)
        self.table.verticalHeader().setDefaultSectionSize(row_h)
        self.chart.set_chart_theme(settings.chart_theme)
        self.chart.set_reduced_motion(settings.reduced_motion)
        self.detail.set_reduced_motion(settings.reduced_motion)
        self._refresh_live_overlay()

    def set_live_quotes(self, quotes_by_symbol: dict[str, dict[str, Any]] | None) -> None:
        """Store live Halan quotes keyed by uppercase ticker and refresh the candidate overlay."""
        normalized: dict[str, dict[str, Any]] = {}
        if isinstance(quotes_by_symbol, dict):
            for key, quote in quotes_by_symbol.items():
                sym = str(key or "").strip().upper().split(".", 1)[0]
                if sym and isinstance(quote, dict):
                    normalized[sym] = dict(quote)
        self._live_quotes = normalized
        self._refresh_live_overlay()

    def focus_search(self) -> None:
        self.search_input.setFocus()
        self.search_input.selectAll()

    def handle_escape(self) -> bool:
        if self.chart.handle_escape():
            return True
        if self.search_input.text():
            self.search_input.clear()
            return True
        return False

    def select_symbol(self, symbol: str) -> None:
        target = symbol.strip().upper()
        if not target:
            return
        self._selected_symbol = target
        if not self._select_symbol_in_proxy(target):
            # If filtered out (e.g. shortlist bucket), switch to All Signals
            self._set_bucket("all")
            self.search_input.clear()
            self._select_symbol_in_proxy(target)

    def update_snapshot(self, snapshot: dict[str, Any] | None) -> None:
        self._snapshot = snapshot
        signals = (snapshot or {}).get("signals") or []
        orders = ((snapshot or {}).get("paper") or {}).get("orders") or []
        self._model.set_rows(
            signals,
            paper_orders=orders,
            target_session=(snapshot or {}).get("target_session"),
        )
        has_shortlist = any(r.get("candidate_rank") is not None for r in signals)
        if signals and not has_shortlist and self._bucket_btns["shortlist"].isChecked():
            self._set_bucket("all")
        self._update_count()
        self._reselect_or_first()

    def _set_horizon(self, key: str) -> None:
        if key not in ("next_day", "swing"):
            return
        self._horizon = key
        self._horizon_btns[key].setChecked(True)
        self._model.set_horizon(key)
        self._load_row_details(self.table.selectionModel().currentIndex())

    def _set_bucket(self, key: str) -> None:
        self._bucket_btns[key].setChecked(True)
        self._proxy.set_bucket(key)
        self._update_count()
        self._reselect_or_first()

    def _on_search_changed(self, text: str) -> None:
        self._proxy.set_search(text)
        self._update_count()
        self._reselect_or_first()

    def _update_count(self) -> None:
        self.count_label.setText(f"{self._proxy.rowCount()} of {self._model.rowCount()} signals")

    def _select_symbol_in_proxy(self, target_symbol: str) -> bool:
        for proxy_row in range(self._proxy.rowCount()):
            idx = self._proxy.index(proxy_row, 1)
            if str(idx.data(SYMBOL_ROLE) or "").upper() == target_symbol:
                self.table.selectionModel().setCurrentIndex(
                    idx, QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows
                )
                self.table.scrollTo(idx)
                return True
        return False

    def _reselect_or_first(self) -> None:
        if self._proxy.rowCount() == 0:
            self._current_row = None
            self.terminal_jump_btn.setEnabled(False)
            self.chart_frame.set_title("TACTICAL PRICE HUD")
            self.detail.set_candidate(None, self._snapshot)
            self.chart.set_chart_context(
                symbol="",
                bars=[],
                latest_close=None,
                target=None,
                stop_loss=None,
            )
            self._refresh_live_overlay()
            return
        if self._selected_symbol and self._select_symbol_in_proxy(self._selected_symbol):
            self._load_row_details(self.table.selectionModel().currentIndex())
            return
        first = self._proxy.index(0, 0)
        self.table.selectionModel().setCurrentIndex(
            first, QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows
        )
        self._load_row_details(first)

    def _on_current_row_changed(self, current, _previous) -> None:
        self._load_row_details(current)

    def _load_row_details(self, proxy_index) -> None:
        if not proxy_index or not proxy_index.isValid():
            return
        src = self._proxy.mapToSource(proxy_index)
        row = self._model.row_at(src.row())
        if not row:
            return
        sym = str(row.get("symbol") or "").strip().upper()
        self._selected_symbol = sym
        self._current_row = row
        self.terminal_jump_btn.setEnabled(bool(sym))
        self.chart_frame.set_title(f"{sym} // TACTICAL PRICE HUD" if sym else "TACTICAL PRICE HUD")
        self.detail.set_candidate(row, self._snapshot, horizon=self._horizon)
        charts = (self._snapshot or {}).get("charts") or {}
        bars = charts.get(sym) or []
        shortlist = row.get("shortlist") or {}
        plans = row.get("plans") or {}
        active_plan = plans.get(self._horizon) if isinstance(plans.get(self._horizon), dict) else {}
        tgt_key = "next_day_target" if self._horizon == "next_day" else "swing_target"
        stop_key = "next_day_stop_loss" if self._horizon == "next_day" else "swing_stop_loss"
        policy = str(active_plan.get("policy") or shortlist.get("policy") or (self._snapshot or {}).get("selection_policy") or "")
        self.chart.set_chart_context(
            symbol=sym,
            bars=bars,
            latest_close=row.get("latest_close"),
            target=row.get(tgt_key),
            stop_loss=row.get(stop_key),
            adaptive_levels=row.get("adaptive_levels"),
            cutoff_session=row.get("feature_session"),
            target_session=(self._snapshot or {}).get("target_session"),
            currency=signal_currency(row),
            policy=policy,
            source_mode=str((self._snapshot or {}).get("source_mode") or ""),
        )
        self._refresh_live_overlay()

    def _on_open_terminal_clicked(self) -> None:
        sym = str(self._selected_symbol or "").strip().upper()
        if sym:
            self.openTerminalRequested.emit(sym)

    def _refresh_live_overlay(self) -> None:
        sym = str(self._selected_symbol or "").strip().upper()
        row = self._current_row
        live_quote = self._live_quotes.get(sym) if sym else None
        use_accents = bool(getattr(self._settings, "live_tick_accents", False))

        if not sym or not row or not live_quote:
            self.live_overlay_label.setText(
                f"{sym} // NO LIVE QUOTE" if sym else "SELECT CANDIDATE FOR LIVE TAPE OVERLAY"
            )
            self.live_overlay_label.setToolTip("")
            self.live_overlay_label.setStyleSheet(
                f"color: {COLORS['text_muted']}; background: transparent; border: none;"
            )
            self.live_status_badge.set_badge(
                "LIVE TAPE: OFFLINE",
                variant="muted",
                tooltip="Connect Halan Live Feed to overlay intraday ticks onto saved EOD plans.",
            )
            return

        overlay = evaluate_eod_plan_live(row, live_quote, horizon=self._horizon)
        live_px = overlay.get("live_price")
        status = str(overlay.get("intraday_status") or "UNAVAILABLE").upper()
        if live_px is None or status == "UNAVAILABLE":
            self.live_overlay_label.setText(f"{sym} // LIVE QUOTE UNAVAILABLE")
            self.live_overlay_label.setToolTip("")
            self.live_overlay_label.setStyleSheet(
                f"color: {COLORS['text_muted']}; background: transparent; border: none;"
            )
            self.live_status_badge.set_badge("LIVE TAPE: OFFLINE", variant="muted")
            return

        dp = price_decimals(live_px)
        chg = overlay.get("change_pct")
        dt = overlay.get("dist_to_target_pct")
        ds = overlay.get("dist_to_stop_pct")
        chg_s = f"{float(chg):+.2f}%" if chg is not None else "—"
        tgt_s = f"{float(dt):+.2f}%" if dt is not None else "—"
        stop_s = f"{float(ds):+.2f}%" if ds is not None else "—"
        summary = f"LIVE {float(live_px):.{dp}f} ({chg_s}) · TGT {tgt_s} · STOP {stop_s}"

        self.live_overlay_label.setText(summary)
        self.live_overlay_label.setToolTip(f"{sym} ({self._horizon}) — {summary} [{status}]")
        if use_accents and chg is not None:
            col = _LIVE_ACCENTS["up"] if float(chg) >= 0 else _LIVE_ACCENTS["down"]
        else:
            col = COLORS["text_primary"]
        self.live_overlay_label.setStyleSheet(f"color: {col}; background: transparent; border: none;")

        if status in ("TARGET_HIT", "TRIGGERED"):
            variant = "silver"
        elif status in ("APPROACHING", "WATCHING"):
            variant = "neutral"
        else:
            variant = "muted"
        self.live_status_badge.set_badge(
            status,
            variant=variant,
            tooltip=f"Intraday status vs saved EOD plan: {status}",
        )
