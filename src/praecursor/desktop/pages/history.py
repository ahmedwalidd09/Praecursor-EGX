"""Prediction history workspace: tactical FUI outcome telemetry, ledger, and decision-cutoff chart."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QItemSelectionModel, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.models.candidates import fmt_pct, fmt_price, price_decimals
from praecursor.desktop.models.history import (
    IDENTITY_ROLE,
    HistoryFilterProxyModel,
    HistoryTableModel,
    export_history_csv,
    export_history_json,
    history_row_identity,
    target_touch_label,
    trade_category_label,
)
from praecursor.desktop.resources.icons import nav_icon, nav_icon_size
from praecursor.desktop.services.settings import DesktopSettings, exports_dir
from praecursor.desktop.theme import COLORS, mono_font
from praecursor.desktop.widgets.fui_primitives import (
    ChamferedFrame,
    LBracketSelectionDelegate,
    SegmentedBar,
)
from praecursor.desktop.widgets.price_chart import PriceChartWidget


class HistoryPage(QWidget):
    """Browse frozen published predictions compared against verified market outcomes."""

    openCandidateRequested = Signal(str)
    statusMessage = Signal(str)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        settings: DesktopSettings | None = None,
    ) -> None:
        super().__init__(parent)
        self._snapshot: dict[str, Any] | None = None
        chart_theme = settings.chart_theme if settings else "tactical_dark"
        reduced_motion = settings.reduced_motion if settings else False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # Summary Telemetry Header Strip
        self.summary_card = ChamferedFrame(
            "03_HISTORY // OUTCOME TELEMETRY", hazard_stripes=True, chamfer=10, header_height=24
        )
        sum_outer = QVBoxLayout(self.summary_card)
        sum_outer.setContentsMargins(0, 0, 0, 0)
        sum_outer.setSpacing(6)

        sum_top = QHBoxLayout()
        sum_top.setSpacing(10)
        self.summary_label = QLabel("Frozen history awaiting snapshot...")
        self.summary_label.setProperty("role", "secondary")
        self.summary_label.setWordWrap(True)
        self.summary_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sum_top.addWidget(self.summary_label, 1)

        btn_style = "min-height: 26px; padding: 2px 10px; font-size: 11px;"
        self.csv_btn = QPushButton("Export CSV")
        self.csv_btn.setStyleSheet(btn_style)
        self.csv_btn.setIcon(nav_icon("export", COLORS["text_secondary"]))
        self.csv_btn.setIconSize(nav_icon_size())
        self.csv_btn.clicked.connect(self._export_csv)
        sum_top.addWidget(self.csv_btn)

        self.json_btn = QPushButton("Export JSON")
        self.json_btn.setStyleSheet(btn_style)
        self.json_btn.clicked.connect(self._export_json)
        sum_top.addWidget(self.json_btn)
        sum_outer.addLayout(sum_top)

        # Segmented Target-Touch Summary Strip (strictly separate from outcome_category)
        strip_row = QHBoxLayout()
        strip_row.setSpacing(8)
        strip_cap = QLabel("TARGET TOUCH")
        strip_cap.setFont(mono_font(10, weight=QFont.Weight.Bold))
        strip_cap.setStyleSheet(f"color: {COLORS['text_muted']}; background: transparent;")
        strip_row.addWidget(strip_cap)

        self.outcome_bar = SegmentedBar(
            segments=20,
            value=0.0,
            minimum=0.0,
            maximum=100.0,
            reduced_motion=reduced_motion,
            show_frame=False,
            parent=self.summary_card,
        )
        self.outcome_bar.setMinimumWidth(80)
        self.outcome_bar.setFixedHeight(10)
        strip_row.addWidget(self.outcome_bar, 1)

        self._outcome_pills: dict[str, QLabel] = {}
        for key, label in (
            ("hit", "TOUCHED"),
            ("miss", "NOT TOUCHED"),
            ("pending", "PENDING"),
            ("unverified", "UNRESOLVED"),
        ):
            pill = QLabel(f"{label} 0")
            pill.setFont(mono_font(10, weight=QFont.Weight.Bold))
            pill.setStyleSheet(
                f"color: {COLORS['text_secondary']}; background-color: {COLORS['surface_raised']}; "
                f"border: 1px solid {COLORS['divider']}; padding: 2px 6px;"
            )
            strip_row.addWidget(pill)
            self._outcome_pills[key] = pill
        sum_outer.addLayout(strip_row)
        root.addWidget(self.summary_card)

        # Filters Row
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Filter history by symbol or session... (Ctrl+F)")
        self.search_input.setAccessibleName("Filter prediction history")
        self.search_input.setStyleSheet("min-height: 28px; padding: 2px 8px;")
        self.search_input.textChanged.connect(self._on_search_changed)
        bar.addWidget(self.search_input, 1)

        self._status_group = QButtonGroup(self)
        self._status_btns: dict[str, QPushButton] = {}
        for key, label in (
            ("all", "ALL"),
            ("hit", "TOUCHED"),
            ("miss", "NOT TOUCHED"),
            ("pending", "PENDING"),
            ("unverified", "UNRESOLVED"),
        ):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setStyleSheet(btn_style)
            btn.clicked.connect(lambda _=False, k=key: self._set_status(k))
            self._status_group.addButton(btn)
            self._status_btns[key] = btn
            bar.addWidget(btn)
        self._status_btns["all"].setChecked(True)
        root.addLayout(bar)

        # Horizontal Splitter: Left PREDICTION_LEDGER | Right Decision-Cutoff Chart & Outcome Inspector
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter, 1)

        table_card = ChamferedFrame("PREDICTION_LEDGER", hazard_stripes=True, chamfer=10, header_height=24)
        table_card.setMinimumWidth(310)
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(0, 0, 0, 0)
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
        self.table.setItemDelegate(LBracketSelectionDelegate(score_column=None, parent=self.table))
        self.table.selectionModel().currentRowChanged.connect(self._on_row_selected)
        table_layout.addWidget(self.table, 1)
        splitter.addWidget(table_card)

        right = QWidget()
        right.setMinimumWidth(310)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(8)

        self.chart_frame = ChamferedFrame(
            "DECISION_CUTOFF_CHART", hazard_stripes=True, chamfer=10, header_height=24
        )
        chart_l = QVBoxLayout(self.chart_frame)
        chart_l.setContentsMargins(0, 0, 0, 0)
        chart_l.setSpacing(0)
        self.chart = PriceChartWidget(
            default_bars=60,
            chart_theme=chart_theme,
            reduced_motion=reduced_motion,
            embedded=True,
            parent=self,
        )
        self.chart.later_bars_toggle.setChecked(False)
        self.chart.statusMessage.connect(self.statusMessage.emit)
        chart_l.addWidget(self.chart, 1)
        right_layout.addWidget(self.chart_frame, 1)

        detail_card = ChamferedFrame("OUTCOME_INSPECTOR", header_strip=True, chamfer=8, header_height=22)
        d_layout = QHBoxLayout(detail_card)
        d_layout.setContentsMargins(0, 0, 0, 0)
        d_layout.setSpacing(8)
        self.detail_label = QLabel("Select a historical prediction row to inspect signal levels and outcomes.")
        self.detail_label.setProperty("role", "secondary")
        self.detail_label.setWordWrap(True)
        self.detail_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.detail_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        d_layout.addWidget(self.detail_label, 1)
        self.open_live_btn = QPushButton("Open Live Candidate")
        self.open_live_btn.setStyleSheet(btn_style)
        self.open_live_btn.setEnabled(False)
        self.open_live_btn.clicked.connect(self._jump_live)
        d_layout.addWidget(self.open_live_btn)
        right_layout.addWidget(detail_card)

        splitter.addWidget(right)
        splitter.setSizes([580, 480])
        self._selected_symbol = ""
        self._selected_identity: tuple[Any, str, str, str] | None = None

        self._proxy.modelReset.connect(self._reselect_or_handle_missing)
        self._proxy.layoutChanged.connect(self._reselect_or_handle_missing)
        if settings is not None:
            self.apply_settings(settings)

    def apply_settings(self, settings: DesktopSettings) -> None:
        row_h = 26 if settings.density == "compact" else (38 if settings.density == "comfortable" else 31)
        self.table.verticalHeader().setDefaultSectionSize(row_h)
        self.chart.set_chart_theme(settings.chart_theme)
        self.chart.set_reduced_motion(settings.reduced_motion)
        self.outcome_bar.set_reduced_motion(settings.reduced_motion)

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

        counts = {"hit": 0, "miss": 0, "pending": 0, "unverified": 0}
        for row in history:
            st = str(row.get("status") or "").strip().lower()
            if st in counts:
                counts[st] += 1
            else:
                counts["unverified"] += 1
        labels = {"hit": "TOUCHED", "miss": "NOT TOUCHED", "pending": "PENDING", "unverified": "UNRESOLVED"}
        for key, pill in self._outcome_pills.items():
            pill.setText(f"{labels[key]} {counts[key]}")

        resolved = counts["hit"] + counts["miss"]
        touch_pct = (counts["hit"] / resolved * 100.0) if resolved > 0 else 0.0
        self.outcome_bar.set_value(touch_pct)

        outcomes = (snapshot or {}).get("outcomes") or {}
        hit_rate = outcomes.get("target_hit_rate")
        hit_pct = f"{float(hit_rate) * 100.0:.1f}%" if isinstance(hit_rate, (int, float)) else "—"
        win_rate = outcomes.get("trade_win_rate")
        win_pct = f"{float(win_rate) * 100.0:.1f}%" if isinstance(win_rate, (int, float)) else "—"
        self.summary_label.setText(
            f"Verified next-session predictions: {outcomes.get('total', len(history))}   ·   "
            f"Hits: {outcomes.get('hits', 0)} ({hit_pct})   ·   "
            f"Executable trades: {outcomes.get('executable_trades', 0)} (win rate {win_pct})   ·   "
            f"Horizon coverage: Next session only   ·   "
            f"Verified through: {(snapshot or {}).get('verified_through', '—')}"
        )
        self._reselect_or_handle_missing(initial=True)

    def _on_search_changed(self, text: str) -> None:
        self._proxy.set_search(text)
        self._reselect_or_handle_missing()

    def _set_status(self, key: str) -> None:
        self._status_btns[key].setChecked(True)
        self._proxy.set_status(key)
        self._reselect_or_handle_missing()

    def _find_proxy_row_by_identity(self, target_id: tuple[Any, str, str, str]) -> int | None:
        for r in range(self._proxy.rowCount()):
            idx = self._proxy.index(r, 0)
            if idx.data(IDENTITY_ROLE) == target_id:
                return r
        return None

    def _reselect_or_handle_missing(self, *_args, initial: bool = False) -> None:
        if self._proxy.rowCount() == 0:
            self.table.selectionModel().clearSelection()
            self._clear_detail(
                "No historical predictions match the current filter."
                if self._model.rowCount() > 0
                else "No historical predictions stored in this snapshot."
            )
            return

        if self._selected_identity is not None:
            matched_row = self._find_proxy_row_by_identity(self._selected_identity)
            if matched_row is not None:
                idx = self._proxy.index(matched_row, 0)
                self.table.selectionModel().setCurrentIndex(
                    idx, QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows
                )
                self.table.scrollTo(idx)
                self._on_row_selected(idx, None)
                return
            if not initial:
                # Never silently substitute another symbol, date, or horizon when the selected item disappears
                prev_run, prev_sess, prev_sym, prev_hor = self._selected_identity
                self.table.selectionModel().clearSelection()
                self._clear_detail(
                    f"Previously selected prediction {prev_sym} (target {prev_sess or '—'}, {prev_hor}, run {prev_run or '—'}) "
                    f"is no longer present in the current filter/snapshot. Select a row to inspect."
                )
                return

        first = self._proxy.index(0, 0)
        self.table.selectionModel().setCurrentIndex(
            first, QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows
        )
        self._on_row_selected(first, None)

    def _clear_detail(self, message: str) -> None:
        self._selected_symbol = ""
        self.open_live_btn.setEnabled(False)
        self.chart_frame.set_title("DECISION_CUTOFF_CHART")
        self.detail_label.setText(message)
        self.chart.set_chart_context(
            symbol="",
            bars=[],
            latest_close=None,
            target=None,
            stop_loss=None,
            source_mode=str((self._snapshot or {}).get("source_mode") or ""),
        )

    def _on_row_selected(self, current, _prev) -> None:
        if not current or not current.isValid():
            return
        row = self._model.row_at(self._proxy.mapToSource(current).row())
        if not row:
            return
        sym = str(row.get("symbol") or "")
        self._selected_symbol = sym
        self._selected_identity = history_row_identity(row)
        self.open_live_btn.setEnabled(bool(sym))

        feature_sess = row.get("feature_session")
        target_sess = row.get("session")
        currency = row.get("quote_currency")
        dp = price_decimals(row.get("reference"))
        charts = (self._snapshot or {}).get("charts") or {}
        self.chart_frame.set_title(
            f"{sym} // CUTOFF {feature_sess or 'UNVERIFIED'}" if sym else "DECISION_CUTOFF_CHART"
        )

        self.chart.set_chart_context(
            symbol=sym,
            bars=charts.get(sym) or [],
            latest_close=row.get("reference"),
            target=row.get("target"),
            stop_loss=row.get("stop"),
            cutoff_session=feature_sess,
            cutoff_missing=(feature_sess is None),
            target_session=target_sess,
            currency=currency,
            policy=str(row.get("plan_version") or row.get("horizon") or "next_day"),
            source_mode=str((self._snapshot or {}).get("source_mode") or ""),
        )

        touch_txt = target_touch_label(row.get("status"))
        cat_txt = trade_category_label(row.get("trade_category"))
        cur_txt = currency or "Unknown currency"
        ver_note = f"Verified {row.get('resolved_session')}" if row.get("session_confirmed") else (row.get("outcome_status") or "Pending")
        self.detail_label.setText(
            f"{sym} · Decision {feature_sess or 'Unavailable'} → Target {target_sess or '—'} "
            f"(Run {row.get('run_id') or '—'} · Plan {row.get('plan_version') or '—'} · {cur_txt})\n"
            f"Target Touch: {touch_txt} · Trade Category: {cat_txt} ({ver_note})\n"
            f"Ref {fmt_price(row.get('reference'), currency, decimals=dp)} · "
            f"Target {fmt_price(row.get('target'), currency, decimals=dp)} · "
            f"Stop {fmt_price(row.get('stop'), currency, decimals=dp)} · "
            f"Actual High {fmt_price(row.get('actual_high'), currency, decimals=dp)} · "
            f"Actual Close {fmt_price(row.get('actual_close'), currency, decimals=dp)} · "
            f"Close Δ {fmt_pct(row.get('close_change_pct'), 2)} · "
            f"Net Paper {fmt_pct(row.get('net_return_pct'), 2)}"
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
