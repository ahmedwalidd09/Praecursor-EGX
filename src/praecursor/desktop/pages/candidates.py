"""Candidates workspace: high-density signal table, interactive OHLCV chart, and inspector."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QItemSelectionModel, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.models.candidates import (
    SYMBOL_ROLE,
    CandidatesFilterProxyModel,
    CandidatesTableModel,
    signal_currency,
)
from praecursor.desktop.services.settings import DesktopSettings
from praecursor.desktop.widgets.candidate_detail import CandidateDetailPanel
from praecursor.desktop.widgets.price_chart import PriceChartWidget


class CandidatesPage(QWidget):
    """Master-detail trading desk workspace for EGX candidates and chart verification."""

    openHistoryRequested = Signal(str)
    openOperationsRequested = Signal()
    statusMessage = Signal(str)
    splitterMoved = Signal(list)

    def __init__(self, settings: DesktopSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._snapshot: dict[str, Any] | None = None
        self._selected_symbol: str | None = None
        self._horizon: str = "next_day"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        # Filter Toolbar
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Filter by symbol, company, or reason... (Ctrl+F)")
        self.search_input.setAccessibleName("Filter candidates")
        self.search_input.textChanged.connect(self._on_search_changed)
        bar.addWidget(self.search_input, 1)

        self._bucket_group = QButtonGroup(self)
        self._bucket_btns: dict[str, QPushButton] = {}
        for key, label in (("shortlist", "Top 5 Shortlist"), ("eligible", "Eligible"), ("all", "All Signals")):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, k=key: self._set_bucket(k))
            self._bucket_group.addButton(btn)
            self._bucket_btns[key] = btn
            bar.addWidget(btn)
        self._bucket_btns["shortlist"].setChecked(True)

        self._horizon_group = QButtonGroup(self)
        self._horizon_btns: dict[str, QPushButton] = {}
        for key, label in (("next_day", "Next session"), ("swing", "20 sessions")):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, k=key: self._set_horizon(k))
            self._horizon_group.addButton(btn)
            self._horizon_btns[key] = btn
            bar.addWidget(btn)
        self._horizon_btns["next_day"].setChecked(True)

        self.count_label = QLabel("0 visible")
        self.count_label.setProperty("role", "muted")
        bar.addWidget(self.count_label)
        root.addLayout(bar)

        # Horizontal Splitter: Left Table | Right (Top Chart + Bottom Detail Drawer)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.splitterMoved.connect(lambda _pos, _idx: self.splitterMoved.emit(self.splitter.sizes()))
        root.addWidget(self.splitter, 1)

        table_card = QFrame()
        table_card.setProperty("card", True)
        table_card.setMinimumWidth(420)
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(8, 8, 8, 8)
        table_layout.setSpacing(6)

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
        self.table.selectionModel().currentRowChanged.connect(self._on_current_row_changed)
        self._proxy.modelReset.connect(self._reselect_or_first)
        self._proxy.layoutChanged.connect(self._reselect_or_first)
        table_layout.addWidget(self.table, 1)

        self.splitter.addWidget(table_card)

        right_pane = QSplitter(Qt.Orientation.Vertical)
        right_pane.setChildrenCollapsible(False)
        self.chart = PriceChartWidget(default_bars=settings.chart_bars, parent=self)
        self.chart.statusMessage.connect(self.statusMessage.emit)
        right_pane.addWidget(self.chart)

        self.detail = CandidateDetailPanel(self)
        self.detail.openHistoryRequested.connect(self.openHistoryRequested.emit)
        self.detail.openOperationsRequested.connect(self.openOperationsRequested.emit)
        self.detail.statusMessage.connect(self.statusMessage.emit)
        right_pane.addWidget(self.detail)
        right_pane.setSizes([360, 320])
        self.splitter.addWidget(right_pane)
        self.splitter.setStretchFactor(0, 5)
        self.splitter.setStretchFactor(1, 6)

        sizes = settings.candidate_splitter_sizes or [520, 620]
        if len(sizes) >= 2:
            self.splitter.setSizes([max(420, sizes[0]), max(460, sizes[1])])

    def apply_settings(self, settings: DesktopSettings) -> None:
        self._settings = settings
        row_h = 26 if settings.density == "compact" else (38 if settings.density == "comfortable" else 31)
        self.table.verticalHeader().setDefaultSectionSize(row_h)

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
            self.detail.set_candidate(None, self._snapshot)
            self.chart.set_chart_context(
                symbol="",
                bars=[],
                latest_close=None,
                target=None,
                stop_loss=None,
            )
            return
        if self._selected_symbol and self._select_symbol_in_proxy(self._selected_symbol):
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
        sym = str(row.get("symbol") or "")
        self._selected_symbol = sym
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
