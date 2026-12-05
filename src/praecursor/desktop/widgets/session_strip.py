"""Persistent market/snapshot tactical telemetry strip below the workspace header."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from praecursor.desktop.theme import COLORS
from praecursor.desktop.widgets.fui_primitives import draw_hazard_stripes
from praecursor.desktop.widgets.source_badge import SourceBadge

CAIRO = ZoneInfo("Africa/Cairo")


def format_cairo_stamp(iso_value: str | None) -> str:
    """Format an ISO timestamp in Africa/Cairo human-readable form (EET/EEST)."""
    if not iso_value:
        return "Unknown"
    try:
        dt = datetime.fromisoformat(str(iso_value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=CAIRO)
        else:
            dt = dt.astimezone(CAIRO)
        tz_label = dt.tzname() or "Cairo"
        return f"{dt.strftime('%d %b %Y %H:%M')} {tz_label}"
    except ValueError:
        return str(iso_value)[:16]


class SessionStrip(QFrame):
    """Tactical telemetry provenance strip: EGX online badge, run ID, sessions, and warnings."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sessionStrip")
        self.setProperty("card", True)
        self.setAccessibleName("Market session and snapshot provenance")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 7, 26, 7)
        layout.setSpacing(12)

        self.source_badge = SourceBadge("EGX // INITIALIZING", variant="neutral")
        layout.addWidget(self.source_badge)

        self.run_badge = SourceBadge("RUN #—", variant="neutral")
        layout.addWidget(self.run_badge)

        self._fields: dict[str, QLabel] = {}
        specs = (
            ("price_session", "PRICE"),
            ("target_session", "TARGET"),
            ("verified_through", "VERIFIED"),
            ("updated", "SYNCED"),
            ("policy", "POLICY"),
        )
        for idx, (key, caption) in enumerate(specs):
            if idx > 0:
                vdiv = QFrame()
                vdiv.setFrameShape(QFrame.Shape.VLine)
                vdiv.setFixedWidth(1)
                vdiv.setFixedHeight(26)
                vdiv.setStyleSheet(f"background-color: {COLORS['divider']}; border: none;")
                layout.addWidget(vdiv)

            cell = QWidget()
            cell_layout = QVBoxLayout(cell)
            cell_layout.setContentsMargins(0, 0, 0, 0)
            cell_layout.setSpacing(1)
            cap = QLabel(caption)
            cap.setProperty("role", "muted")
            cap.setStyleSheet("font-family: 'Consolas', 'Courier New'; font-size: 10px; font-weight: 700;")
            val = QLabel("—")
            val.setProperty("mono", True)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            cell_layout.addWidget(cap)
            cell_layout.addWidget(val)
            layout.addWidget(cell)
            self._fields[key] = val

        self.warning_label = QLabel("")
        self.warning_label.setProperty("role", "secondary")
        self.warning_label.setWordWrap(True)
        self.warning_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.warning_label, 1)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.width() <= 16 or rect.height() <= 8:
            return

        painter.fillRect(rect, QColor(COLORS["surface"]))

        # Sample 3 diagonal hazard ribbon accent at right edge
        stripe_w = 24.0
        if rect.width() > stripe_w + 40.0:
            stripe_rect = QRectF(rect.right() - stripe_w, rect.top(), stripe_w, rect.height())
            draw_hazard_stripes(painter, stripe_rect, stripe_width=5.0, gap_width=5.0)
            cut = QPolygonF(
                [
                    QPointF(stripe_rect.left() - 1.0, rect.top()),
                    QPointF(stripe_rect.left() + 9.0, rect.top()),
                    QPointF(stripe_rect.left(), rect.bottom()),
                    QPointF(stripe_rect.left() - 1.0, rect.bottom()),
                ]
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS["surface"]))
            painter.drawPolygon(cut)

        painter.setPen(QPen(QColor(COLORS["control_border"]), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)

    def update_from_snapshot(self, snapshot: dict[str, Any] | None) -> None:
        if not snapshot:
            self.source_badge.set_badge("EGX // OFFLINE", variant="muted")
            self.run_badge.set_badge("RUN #—", variant="muted")
            for lbl in self._fields.values():
                lbl.setText("—")
            self.warning_label.setText("No cached or cloud snapshot available yet.")
            return

        source_mode = str(snapshot.get("source_mode") or "Cached data")
        stale = bool(snapshot.get("stale"))
        partial = snapshot.get("partial_failures") or []
        sync_error = snapshot.get("sync_error")
        sync_stage = snapshot.get("sync_error_stage")

        if source_mode == "Unavailable":
            self.source_badge.set_badge("EGX // UNAVAILABLE", variant="muted")
        elif stale and source_mode == "Cloud snapshot":
            self.source_badge.set_badge("EGX // SNAPSHOT STALE", variant="muted")
        elif stale:
            self.source_badge.set_badge(f"EGX // {source_mode.upper()} STALE", variant="muted")
        elif source_mode == "Cloud snapshot":
            self.source_badge.set_badge("EGX // SNAPSHOT ONLINE", variant="silver")
        else:
            self.source_badge.set_badge(f"EGX // {source_mode.upper()}", variant="neutral")

        run_id = snapshot.get("run_id") or (snapshot.get("scan") or {}).get("run_id")
        self.run_badge.set_badge(
            f"RUN #{run_id}" if run_id is not None and str(run_id).strip() else "RUN #—",
            variant="neutral",
        )

        self._fields["price_session"].setText(str(snapshot.get("price_session") or "—"))
        self._fields["target_session"].setText(str(snapshot.get("target_session") or "—"))
        self._fields["verified_through"].setText(str(snapshot.get("verified_through") or "—"))
        raw_stamp = snapshot.get("snapshot_at") or (snapshot.get("scan") or {}).get("generated_at")
        self._fields["updated"].setText(format_cairo_stamp(raw_stamp))
        self._fields["updated"].setToolTip(
            f"Snapshot: {raw_stamp or 'Unknown'} | Run ID: {run_id or '—'} | Feature session: {snapshot.get('feature_session') or '—'}"
        )
        self._fields["policy"].setText(str(snapshot.get("selection_policy") or "—"))

        notes: list[str] = []
        if source_mode == "Unavailable":
            notes.append("Market snapshot unavailable")
        elif stale:
            notes.append(f"Older session (expected {snapshot.get('expected_session') or 'latest'})")
        if partial:
            notes.append(f"Partial feed: {', '.join(str(x) for x in partial)}")
        if sync_error:
            stage_tag = f"[{sync_stage}] " if sync_stage else ""
            notes.append(f"Sync issue {stage_tag}{sync_error}")
        self.warning_label.setText(" · ".join(notes))
