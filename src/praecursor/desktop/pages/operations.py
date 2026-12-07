"""Operations workspace: Sample 3 Missile Launch Console, Cairo schedules, and live telemetry log."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.resources.icons import nav_icon, nav_icon_size
from praecursor.desktop.services.news import safe_external_url
from praecursor.desktop.services.settings import DesktopSettings, read_log_tail
from praecursor.desktop.theme import COLORS, mono_font
from praecursor.desktop.widgets.fui_primitives import ChamferedFrame, LBracketSelectionDelegate
from praecursor.desktop.widgets.fui_wireframe import Wireframe3DWidget
from praecursor.desktop.widgets.scan_launcher import MissileLaunchConsole
from praecursor.desktop.widgets.session_strip import format_cairo_stamp
from praecursor.desktop.widgets.source_badge import SourceBadge


class _TelemetryLogFeed(QWidget):
    """Monochrome live telemetry stream with timestamped step lines and segmented progress bars."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._entries: list[dict[str, Any]] = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(180, 140)
        self.setAccessibleName("Live cloud scan telemetry log stream")

    def sizeHint(self) -> QSize:
        return QSize(360, 180)

    def set_entries(self, entries: list[dict[str, Any]] | None) -> None:
        self._entries = [dict(e) for e in (entries or [])][-5:]
        self.update()

    def entries(self) -> list[dict[str, Any]]:
        return [dict(e) for e in self._entries]

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        rect = QRectF(self.rect())
        if rect.width() < 24 or rect.height() < 24:
            return

        painter.fillRect(rect, QColor(COLORS["surface"]))
        entries = self._entries or [
            {
                "timestamp": "--:--:--",
                "tag": "STANDBY",
                "message": "AWAITING CLOUD DISPATCH OR ACTIVE RUN TELEMETRY",
                "status": "pending",
                "progress": 0.0,
            }
        ]

        row_h = min(42.0, max(28.0, (rect.height() - 8.0) / max(1, len(entries))))
        y = rect.top() + 4.0
        painter.setFont(mono_font(11))

        for entry in entries:
            if y + 20.0 > rect.bottom():
                break
            ts = str(entry.get("timestamp") or "--:--:--")
            msg = str(entry.get("message") or entry.get("tag") or "—")
            status = str(entry.get("status") or "pending").lower()
            prog = max(0.0, min(100.0, float(entry.get("progress") or 0.0)))

            text_rect = QRectF(rect.left() + 4.0, y, rect.width() - 8.0, 16.0)
            painter.setPen(QColor(COLORS["text_primary"] if status in ("active", "completed") else COLORS["text_secondary"]))
            line = f"[{ts}] {msg}"
            elided = painter.fontMetrics().elidedText(line, Qt.TextElideMode.ElideRight, int(text_rect.width()))
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

            bar_rect = QRectF(rect.left() + 4.0, y + 18.0, min(rect.width() - 16.0, 240.0), 8.0)
            painter.fillRect(bar_rect, QColor("#1A1A1A"))
            painter.setPen(QPen(QColor("#3A3A3A"), 1.0))
            painter.drawRect(bar_rect)
            if prog > 0.0:
                fill_w = max(2.0, (bar_rect.width() - 2.0) * (prog / 100.0))
                fill_col = COLORS["text_primary"] if status in ("active", "completed") else COLORS["text_secondary"]
                painter.fillRect(QRectF(bar_rect.left() + 1.0, bar_rect.top() + 1.0, fill_w, bar_rect.height() - 2.0), QColor(fill_col))

            y += row_h


class OperationsPage(QWidget):
    """Tactical 06_OPERATIONS cloud scan launch console, Cairo schedule table, and telemetry log."""

    refreshRequested = Signal()
    statusMessage = Signal(str)

    def __init__(self, parent: QWidget | None = None, *, pat_configured: bool = False) -> None:
        super().__init__(parent)
        self._ops: dict[str, Any] | None = None
        self._snapshot: dict[str, Any] | None = None
        self._scan_active: bool = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)

        body = QWidget(scroll)
        scroll.setWidget(body)

        root = QVBoxLayout(body)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        # Hero: Sample 3 Missile Launch Console
        self.launch_console = MissileLaunchConsole(pat_configured=pat_configured, reduced_motion=False, parent=body)
        self.launch_console.statusMessage.connect(self.statusMessage.emit)
        root.addWidget(self.launch_console)

        # Compact Telemetry & Freshness Utility Strip (badge + actions row, freshness row)
        util_bar = QFrame(body)
        util_bar.setObjectName("operationsUtilBar")
        util_bar.setStyleSheet(
            f"#operationsUtilBar {{ background-color: {COLORS['surface']}; "
            f"border: 1px solid {COLORS['divider']}; }}"
        )
        util_outer = QVBoxLayout(util_bar)
        util_outer.setContentsMargins(10, 6, 10, 6)
        util_outer.setSpacing(4)

        util_row1 = QHBoxLayout()
        util_row1.setContentsMargins(0, 0, 0, 0)
        util_row1.setSpacing(8)
        self.source_badge = SourceBadge("Schedule metadata", variant="neutral")
        self.source_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        util_row1.addWidget(self.source_badge)
        util_row1.addStretch(1)

        self.refresh_btn = QPushButton("Query Actions")
        self.refresh_btn.setProperty("variant", "primary")
        self.refresh_btn.setIcon(nav_icon("refresh", COLORS["on_silver"]))
        self.refresh_btn.setIconSize(nav_icon_size())
        self.refresh_btn.setAccessibleName("Query GitHub Actions")
        self.refresh_btn.clicked.connect(self.refreshRequested.emit)
        util_row1.addWidget(self.refresh_btn)

        self.copy_diag_btn = QPushButton("Copy Diag")
        self.copy_diag_btn.setIcon(nav_icon("copy", COLORS["text_secondary"]))
        self.copy_diag_btn.setIconSize(nav_icon_size())
        self.copy_diag_btn.setAccessibleName("Copy Diagnostic Summary")
        self.copy_diag_btn.clicked.connect(self._copy_diagnostics)
        util_row1.addWidget(self.copy_diag_btn)
        util_outer.addLayout(util_row1)

        util_row2 = QHBoxLayout()
        util_row2.setContentsMargins(0, 0, 0, 0)
        util_row2.setSpacing(14)
        self.market_freshness_label = QLabel("Market output freshness: awaiting snapshot...")
        self.market_freshness_label.setProperty("role", "muted")
        self.market_freshness_label.setWordWrap(True)
        self.market_freshness_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.device_sync_label = QLabel("Device snapshot sync: awaiting sync...")
        self.device_sync_label.setProperty("role", "muted")
        self.device_sync_label.setWordWrap(True)
        self.device_sync_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.meta_label = QLabel("All heavy scanning and model learning run in GitHub Actions (Africa/Cairo).")
        self.meta_label.setProperty("role", "secondary")
        self.meta_label.setWordWrap(True)
        self.meta_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        util_row2.addWidget(self.market_freshness_label, 1)
        util_row2.addWidget(self.device_sync_label, 1)
        util_row2.addWidget(self.meta_label, 1)
        util_outer.addLayout(util_row2)

        root.addWidget(util_bar)

        # Bottom Split matching Sample 3:
        # Left: WORKFLOW_SCHEDULE // AFRICA/CAIRO | Right: LIVE_TELEMETRY_LOG + Wireframe3DWidget("torus")
        bottom_split = QSplitter(Qt.Orientation.Horizontal, body)
        bottom_split.setChildrenCollapsible(False)

        self.schedule_frame = ChamferedFrame(
            "WORKFLOW_SCHEDULE // AFRICA/CAIRO",
            chamfer=10,
            header_strip=True,
            hazard_stripes=False,
            header_height=28,
            parent=bottom_split,
        )
        self.schedule_frame.setMinimumWidth(0)
        sched_l = QVBoxLayout(self.schedule_frame)
        sched_l.setContentsMargins(0, 0, 0, 0)
        sched_l.setSpacing(6)

        self.table = QTableWidget(0, 7, self.schedule_frame)
        self.table.setHorizontalHeaderLabels(
            ["WORKFLOW", "SCHEDULE CAIRO", "LAST RUN", "STATUS", "NEXT DUE", "RUN ID", "COMMIT"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setItemDelegate(LBracketSelectionDelegate(parent=self.table))
        self.table.setMinimumHeight(185)
        self.table.setAccessibleName("GitHub Actions workflow schedules table")
        self.table.cellDoubleClicked.connect(self._open_workflow_row)
        sched_l.addWidget(self.table, 1)

        self.telemetry_frame = ChamferedFrame(
            "LIVE_TELEMETRY_LOG",
            chamfer=10,
            header_strip=True,
            hazard_stripes=False,
            header_height=28,
            parent=bottom_split,
        )
        self.telemetry_frame.setMinimumWidth(0)
        tel_outer = QHBoxLayout(self.telemetry_frame)
        tel_outer.setContentsMargins(0, 0, 0, 0)
        tel_outer.setSpacing(10)

        log_col = QVBoxLayout()
        log_col.setContentsMargins(0, 0, 0, 0)
        log_col.setSpacing(6)

        tab_bar = QHBoxLayout()
        tab_bar.setContentsMargins(0, 0, 0, 0)
        tab_bar.setSpacing(6)
        self.stream_tab_btn = QPushButton("LIVE STREAM")
        self.stream_tab_btn.setCheckable(True)
        self.stream_tab_btn.setChecked(True)
        self.stream_tab_btn.clicked.connect(lambda: self._switch_telemetry_view(0))
        self.raw_log_tab_btn = QPushButton("DESKTOP LOG")
        self.raw_log_tab_btn.setCheckable(True)
        self.raw_log_tab_btn.clicked.connect(lambda: self._switch_telemetry_view(1))
        self.reload_log_btn = QPushButton("Reload Log")
        self.reload_log_btn.clicked.connect(self._reload_log)
        tab_bar.addWidget(self.stream_tab_btn)
        tab_bar.addWidget(self.raw_log_tab_btn)
        tab_bar.addStretch(1)
        tab_bar.addWidget(self.reload_log_btn)
        log_col.addLayout(tab_bar)

        self.telemetry_stack = QStackedWidget(self.telemetry_frame)
        self.telemetry_feed = _TelemetryLogFeed(self.telemetry_stack)
        self.log_view = QPlainTextEdit(self.telemetry_stack)
        self.log_view.setReadOnly(True)
        self.log_view.setProperty("mono", True)
        self.log_view.setMinimumHeight(140)
        self.log_view.setAccessibleName("Redacted desktop synchronization log")
        self.telemetry_stack.addWidget(self.telemetry_feed)
        self.telemetry_stack.addWidget(self.log_view)
        log_col.addWidget(self.telemetry_stack, 1)
        tel_outer.addLayout(log_col, 3)

        self.wireframe_torus = Wireframe3DWidget("torus", reduced_motion=False, parent=self.telemetry_frame)
        self.wireframe_torus.setMinimumSize(140, 150)
        self.wireframe_torus.setAccessibleName("3D scanner telemetry torus wireframe")
        tel_outer.addWidget(self.wireframe_torus, 2)

        bottom_split.addWidget(self.schedule_frame)
        bottom_split.addWidget(self.telemetry_frame)
        bottom_split.setStretchFactor(0, 11)
        bottom_split.setStretchFactor(1, 10)
        root.addWidget(bottom_split, 1)

        self._reload_log()

    def _switch_telemetry_view(self, index: int) -> None:
        idx = 1 if int(index) == 1 else 0
        self.telemetry_stack.setCurrentIndex(idx)
        self.stream_tab_btn.setChecked(idx == 0)
        self.raw_log_tab_btn.setChecked(idx == 1)

    def apply_settings(self, settings: DesktopSettings) -> None:
        rm = bool(settings.reduced_motion)
        self.launch_console.set_reduced_motion(rm)
        self.wireframe_torus.set_reduced_motion(rm)

    def update_scan_state(self, state: dict[str, Any] | None) -> None:
        self.launch_console.update_scan_state(state)
        if not state:
            return
        state_name = str(state.get("state") or "").lower()
        run_status = str(state.get("status") or "").lower()
        self._scan_active = state_name in ("dispatched", "queued", "running", "locked") and run_status != "completed"
        entries = state.get("telemetry_entries")
        if isinstance(entries, list) and entries:
            self.telemetry_feed.set_entries(entries)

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
        self.source_badge.set_badge(status_text, variant=variant, tooltip=status_text)
        if ops.get("error"):
            self.meta_label.setText(str(ops["error"]))
        else:
            self.meta_label.setText(
                "Scheduled windows are target UTC->Cairo times, distinct from observed GitHub Actions runs and this device's snapshot sync."
            )

        rows = ops.get("rows") or []
        self.table.setRowCount(len(rows))
        idle_entries: list[dict[str, Any]] = []
        for r_idx, row in enumerate(rows):
            st_raw = str(row.get("status") or "Unknown")
            vals = [
                str(row.get("workflow") or "—"),
                str(row.get("schedule") or "—"),
                str(row.get("last_run") or "—"),
                st_raw.upper(),
                str(row.get("next_due") or "—"),
                str(row.get("run_id") or "—"),
                str(row.get("commit") or "—"),
            ]
            purpose = str(row.get("purpose") or "")
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if purpose:
                    item.setToolTip(purpose)
                if c_idx == 0 and row.get("url"):
                    item.setData(Qt.ItemDataRole.UserRole, row.get("url"))
                self.table.setItem(r_idx, c_idx, item)
            if r_idx < 4:
                low_st = st_raw.lower()
                idle_entries.append(
                    {
                        "timestamp": str(row.get("last_run") or "--:--"),
                        "tag": str(row.get("file") or "").upper(),
                        "message": f"{row.get('workflow') or 'WORKFLOW'}: {st_raw.upper()} (RUN {row.get('run_id') or '—'})",
                        "status": "completed" if low_st == "success" else ("active" if low_st in ("in_progress", "queued") else "pending"),
                        "progress": 100.0 if low_st == "success" else (55.0 if low_st in ("in_progress", "queued") else 20.0),
                    }
                )
        if not self._scan_active and idle_entries and not self.telemetry_feed.entries():
            self.telemetry_feed.set_entries(idle_entries)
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
