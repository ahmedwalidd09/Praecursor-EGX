"""Prediction history workspace: frozen signals vs actual market outcomes + safe exports."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QItemSelectionModel, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QFileDialog,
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

from praecursor.desktop.models.candidates import fmt_num
from praecursor.desktop.models.history import (
    HistoryFilterProxyModel,
    HistoryTableModel,
    export_history_csv,
    export_history_json,
)
from praecursor.desktop.resources.icons import nav_icon, nav_icon_size
from praecursor.desktop.services.settings import exports_dir
from praecursor.desktop.theme import COLORS
from praecursor.desktop.widgets.price_chart import PriceChartWidget


class HistoryPage(QWidget):
    """Browse frozen published predictions compared against verified market outcomes."""

    openCandidateRequested = Signal(str)
    statusMessage = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._snapshot: dict[str, Any] | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        # Summary Scorecard Strip
        self.summary_card = QFrame()
        self.summary_card.setProperty("card", True)
        sum_layout = QHBoxLayout(self.summary_card)
        sum_layout.setContentsMargins(14, 10, 14, 10)
        sum_layout.setSpacing(16)
        self.summary_label = QLabel("Frozen history awaiting snapshot...")
        self.summary_label.setProperty("role", "secondary")
        self.summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sum_layout.addWidget(self.summary_label, 1)

        self.csv_btn = QPushButton("Export CSV")
        self.csv_btn.setIcon(nav_icon("export", COLORS["text_secondary"]))
        self.csv_btn.setIconSize(nav_icon_size())
        self.csv_btn.clicked.connect(self._export_csv)
        sum_layout.addWidget(self.csv_btn)

        self.json_btn = QPushButton("Export JSON")
        self.json_btn.clicked.connect(self._export_json)
        sum_layout.addWidget(self.json_btn)
        root.addWidget(self.summary_card)

        # Filters Row
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Filter history by symbol or session... (Ctrl+F)")
        self.search_input.setAccessibleName("Filter prediction history")
        self.search_input.textChanged.connect(self._on_search_changed)
        bar.addWidget(self.search_input, 1)

        self._status_group = QButtonGroup(self)
        self._status_btns: dict[str, QPushButton] = {}
        for key, label in (
            ("all", "All"),
            ("hit", "Hits"),
            ("miss", "Misses"),
            ("pending", "Pending"),
            ("unverified", "Unverified"),
        ):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, k=key: self._set_status(k))
            self._status_group.addButton(btn)
            self._status_btns[key] = btn
            bar.addWidget(btn)
        self._status_btns["all"].setChecked(True)
        root.addLayout(bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter, 1)

        table_card = QFrame()
        table_card.setProperty("card", True)
        table_card.setMinimumWidth(440)
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(8, 8, 8, 8)
        self._model = HistoryTableModel(self)
        self._proxy = HistoryFilterProxyModel(self)
        self._proxy.setSourceModel(self._model)

        self.table = QTableView()
        self.table.setModel(self._proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.SortOrder.DescendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setAccessibleName("Prediction history outcomes table")
        self.table.selectionModel().currentRowChanged.connect(self._on_row_selected)
        table_layout.addWidget(self.table, 1)
        splitter.addWidget(table_card)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(8)
        self.chart = PriceChartWidget(default_bars=60, parent=self)
        self.chart.later_bars_toggle.setChecked(True)
        self.chart.statusMessage.connect(self.statusMessage.emit)
        right_layout.addWidget(self.chart, 1)

        detail_card = QFrame()
        detail_card.setProperty("card", True)
        d_layout = QHBoxLayout(detail_card)
        d_layout.setContentsMargins(14, 10, 14, 10)
        self.detail_label = QLabel("Select a historical prediction row to inspect signal levels and outcomes.")
        self.detail_label.setProperty("role", "secondary")
        self.detail_label.setWordWrap(True)
        d_layout.addWidget(self.detail_label, 1)
        self.open_live_btn = QPushButton("Open Live Candidate")
        self.open_live_btn.setEnabled(False)
        self.open_live_btn.clicked.connect(self._jump_live)
        d_layout.addWidget(self.open_live_btn)
        right_layout.addWidget(detail_card)

        splitter.addWidget(right)
        splitter.setSizes([660, 540])
        self._selected_symbol = ""

    def focus_search(self) -> None:
        self.search_input.setFocus()
        self.search_input.selectAll()

    def filter_symbol(self, symbol: str) -> None:
        self.search_input.setText(symbol)

    def handle_escape(self) -> bool:
        if self.chart.handle_escape():
            return True
        if self.search_input.text():
            self.search_input.clear()
            return True
        return False

    def update_snapshot(self, snapshot: dict[str, Any] | None) -> None:
        self._snapshot = snapshot
        history = (snapshot or {}).get("history") or []
        self._model.set_rows(history)
        outcomes = (snapshot or {}).get("outcomes") or {}
        hit_rate = outcomes.get("target_hit_rate")
        hit_pct = f"{float(hit_rate) * 100.0:.1f}%" if isinstance(hit_rate, (int, float)) else "—"
        win_rate = outcomes.get("trade_win_rate")
        win_pct = f"{float(win_rate) * 100.0:.1f}%" if isinstance(win_rate, (int, float)) else "—"
        self.summary_label.setText(
            f"Verified predictions: {outcomes.get('total', len(history))}   ·   "
            f"Hits: {outcomes.get('hits', 0)} ({hit_pct})   ·   "
            f"Executable trades: {outcomes.get('executable_trades', 0)} (win rate {win_pct})   ·   "
            f"Verified through: {(snapshot or {}).get('verified_through', '—')}"
        )
        if self._proxy.rowCount() > 0:
            first = self._proxy.index(0, 0)
            self.table.selectionModel().setCurrentIndex(
                first, QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows
            )
            self._on_row_selected(first, None)

    def _on_search_changed(self, text: str) -> None:
        self._proxy.set_search(text)

    def _set_status(self, key: str) -> None:
        self._status_btns[key].setChecked(True)
        self._proxy.set_status(key)

    def _on_row_selected(self, current, _prev) -> None:
        if not current or not current.isValid():
            return
        row = self._model.row_at(self._proxy.mapToSource(current).row())
        if not row:
            return
        sym = str(row.get("symbol") or "")
        self._selected_symbol = sym
        self.open_live_btn.setEnabled(bool(sym))
        charts = (self._snapshot or {}).get("charts") or {}
        self.chart.set_chart_context(
            symbol=sym,
            bars=charts.get(sym) or [],
            latest_close=row.get("entry_price"),
            target=row.get("target_price"),
            stop_loss=row.get("stop_loss_price"),
            cutoff_session=row.get("session"),
            policy=str(row.get("horizon") or "next_day"),
            source_mode=str((self._snapshot or {}).get("source_mode") or ""),
        )
        self.detail_label.setText(
            f"{sym} ({row.get('session')}) -> Target {row.get('target_session', '—')} · "
            f"Status: {str(row.get('status') or '—').upper()} · "
            f"Entry {fmt_num(row.get('entry_price'), 2)} · "
            f"Target {fmt_num(row.get('target_price'), 2)} · "
            f"Stop {fmt_num(row.get('stop_loss_price'), 2)} · "
            f"Actual Close {fmt_num(row.get('actual_close'), 2)} ({fmt_num(row.get('return_pct'), 2, '%')})"
        )

    def _jump_live(self) -> None:
        if self._selected_symbol:
            self.openCandidateRequested.emit(self._selected_symbol)

    def _visible_rows(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for r in range(self._proxy.rowCount()):
            src = self._proxy.mapToSource(self._proxy.index(r, 0))
            item = self._model.row_at(src.row())
            if item:
                rows.append(item)
        return rows

    def _export_csv(self) -> None:
        rows = self._visible_rows()
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            "Export Prediction History CSV",
            str(exports_dir() / "prediction_history.csv"),
            "CSV Files (*.csv)",
        )
        if chosen:
            export_history_csv(rows, Path(chosen))
            self.statusMessage.emit(f"Exported {len(rows)} rows to CSV ({chosen})")

    def _export_json(self) -> None:
        rows = self._visible_rows()
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            "Export Prediction History JSON",
            str(exports_dir() / "prediction_history.json"),
            "JSON Files (*.json)",
        )
        if chosen:
            export_history_json(rows, Path(chosen))
            self.statusMessage.emit(f"Exported {len(rows)} rows to JSON ({chosen})")
