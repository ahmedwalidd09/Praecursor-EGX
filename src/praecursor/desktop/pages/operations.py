"""Operations workspace: cloud automation workflow health, Cairo schedules, and redacted logs."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.resources.icons import nav_icon, nav_icon_size
from praecursor.desktop.services.news import safe_external_url
from praecursor.desktop.services.settings import read_log_tail
from praecursor.desktop.theme import COLORS
from praecursor.desktop.widgets.session_strip import format_cairo_stamp
from praecursor.desktop.widgets.source_badge import SourceBadge


class OperationsPage(QWidget):
    """Read-only cloud workflow & local sync diagnostics view."""

    refreshRequested = Signal()
    statusMessage = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ops: dict[str, Any] | None = None
        self._snapshot: dict[str, Any] | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        top = QHBoxLayout()
        self.source_badge = SourceBadge("Schedule metadata", variant="neutral")
        self.meta_label = QLabel("All heavy scanning and model learning run in GitHub Actions (Africa/Cairo).")
        self.meta_label.setProperty("role", "secondary")
        self.meta_label.setWordWrap(True)
        top.addWidget(self.source_badge)
        top.addWidget(self.meta_label, 1)

        self.refresh_btn = QPushButton("Query GitHub Actions")
        self.refresh_btn.setProperty("variant", "primary")
        self.refresh_btn.setIcon(nav_icon("refresh", COLORS["on_silver"]))
        self.refresh_btn.setIconSize(nav_icon_size())
        self.refresh_btn.clicked.connect(self.refreshRequested.emit)
        top.addWidget(self.refresh_btn)

        self.copy_diag_btn = QPushButton("Copy Diagnostic Summary")
        self.copy_diag_btn.setIcon(nav_icon("copy", COLORS["text_secondary"]))
        self.copy_diag_btn.setIconSize(nav_icon_size())
        self.copy_diag_btn.clicked.connect(self._copy_diagnostics)
        top.addWidget(self.copy_diag_btn)
        root.addLayout(top)

        # Separate observed market output freshness from local device snapshot sync
        freshness_card = QFrame()
        freshness_card.setProperty("card", True)
        f_layout = QHBoxLayout(freshness_card)
        f_layout.setContentsMargins(12, 8, 12, 8)
        f_layout.setSpacing(16)
        self.market_freshness_label = QLabel("Market output freshness: awaiting snapshot...")
        self.market_freshness_label.setProperty("role", "secondary")
        self.market_freshness_label.setWordWrap(True)
        self.device_sync_label = QLabel("Device snapshot sync: awaiting sync...")
        self.device_sync_label.setProperty("role", "secondary")
        self.device_sync_label.setWordWrap(True)
        f_layout.addWidget(self.market_freshness_label, 1)
        f_layout.addWidget(self.device_sync_label, 1)
        root.addWidget(freshness_card)

        table_card = QFrame()
        table_card.setProperty("card", True)
        t_layout = QVBoxLayout(table_card)
        t_layout.setContentsMargins(10, 10, 10, 10)
        t_layout.setSpacing(6)

        t_title = QLabel("Cloud Workflows & Target Windows (Africa/Cairo)")
        t_title.setProperty("role", "sectionTitle")
        t_layout.addWidget(t_title)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["Workflow", "Target Window (Cairo)", "Next Due (Cairo)", "Observed Run", "Conclusion", "Run ID", "Commit", "Purpose"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAccessibleName("GitHub Actions workflow schedules table")
        self.table.cellDoubleClicked.connect(self._open_workflow_row)
        t_layout.addWidget(self.table, 1)
        root.addWidget(table_card, 2)

        log_card = QFrame()
        log_card.setProperty("card", True)
        l_layout = QVBoxLayout(log_card)
        l_layout.setContentsMargins(10, 10, 10, 10)
        l_layout.setSpacing(6)

        l_head = QHBoxLayout()
        l_title = QLabel("Desktop Sync & Diagnostic Log (Secrets Redacted)")
        l_title.setProperty("role", "sectionTitle")
        reload_log_btn = QPushButton("Reload Log")
        reload_log_btn.clicked.connect(self._reload_log)
        l_head.addWidget(l_title)
        l_head.addStretch(1)
        l_head.addWidget(reload_log_btn)
        l_layout.addLayout(l_head)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setProperty("mono", True)
        self.log_view.setMaximumHeight(190)
        self.log_view.setAccessibleName("Redacted desktop synchronization log")
        l_layout.addWidget(self.log_view)
        root.addWidget(log_card, 1)

        self._reload_log()

    def update_snapshot(self, snapshot: dict[str, Any] | None) -> None:
        self._snapshot = snapshot
        if not snapshot:
            self.market_freshness_label.setText("Market output freshness: no snapshot loaded.")
            self.device_sync_label.setText("Device snapshot sync: unqueried.")
        else:
            scan = snapshot.get("scan") or {}
            run_id = snapshot.get("run_id") or scan.get("run_id") or "—"
            self.market_freshness_label.setText(
                f"Market output freshness: Run {run_id} · Price {snapshot.get('price_session') or '—'} · "
                f"Feature {snapshot.get('feature_session') or '—'} · Target {snapshot.get('target_session') or '—'} · "
                f"Verified {snapshot.get('verified_through') or '—'}"
            )
            sync_err = snapshot.get("sync_error")
            err_txt = f" · Sync error [{snapshot.get('sync_error_stage') or 'sync'}]: {sync_err}" if sync_err else ""
            self.device_sync_label.setText(
                f"This device sync: {snapshot.get('source_mode') or 'Unknown'} · "
                f"Snapshot {format_cairo_stamp(snapshot.get('snapshot_at'))}{err_txt}"
            )
        self._reload_log()

    def update_operations(self, ops: dict[str, Any] | None) -> None:
        self._ops = ops
        if not ops:
            return
        status_text = str(ops.get("status") or "Schedule metadata")
        variant = "silver" if "Live" in status_text else "neutral"
        self.source_badge.set_badge(status_text, variant=variant)
        if ops.get("error"):
            self.meta_label.setText(str(ops["error"]))
        else:
            self.meta_label.setText(
                "Scheduled windows are target UTC->Cairo times, distinct from observed GitHub Actions runs and this device's snapshot sync."
            )

        rows = ops.get("rows") or []
        self.table.setRowCount(len(rows))
        for r_idx, row in enumerate(rows):
            vals = [
                str(row.get("workflow") or "—"),
                str(row.get("schedule") or "—"),
                str(row.get("next_due") or "—"),
                str(row.get("last_run") or "—"),
                str(row.get("status") or "Unknown"),
                str(row.get("run_id") or "—"),
                str(row.get("commit") or "—"),
                str(row.get("purpose") or "—"),
            ]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c_idx == 0 and row.get("url"):
                    item.setData(Qt.ItemDataRole.UserRole, row.get("url"))
                self.table.setItem(r_idx, c_idx, item)
        self.table.resizeColumnsToContents()
        self._reload_log()

    def _open_workflow_row(self, row: int, _col: int) -> None:
        item = self.table.item(row, 0)
        if not item:
            return
        url = safe_external_url(item.data(Qt.ItemDataRole.UserRole))
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def _reload_log(self) -> None:
        self.log_view.setPlainText(read_log_tail(120))

    def _copy_diagnostics(self) -> None:
        snap = self._snapshot or {}
        summary = (
            f"Praecursor Desktop Operations Summary\n"
            f"Source mode: {snap.get('source_mode', 'Unavailable')}\n"
            f"Price session: {snap.get('price_session', '—')} | Verified: {snap.get('verified_through', '—')}\n"
            f"Workflow inspection: {(self._ops or {}).get('status', 'Unqueried')}\n"
            f"---\n{read_log_tail(40)}"
        )
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(summary)
            self.statusMessage.emit("Copied redacted operations diagnostic summary.")
