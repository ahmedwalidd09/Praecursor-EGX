"""Persistent market/snapshot provenance strip below the workspace header."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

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
    """Single-band provenance strip: source badge, price session, target, verified, updated."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sessionStrip")
        self.setProperty("card", True)
        self.setAccessibleName("Market session and snapshot provenance")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(14)

        self.source_badge = SourceBadge("Initializing", variant="neutral")
        layout.addWidget(self.source_badge)

        self._fields: dict[str, QLabel] = {}
        specs = (
            ("price_session", "Price session"),
            ("target_session", "Target session"),
            ("verified_through", "Verified through"),
            ("updated", "Snapshot updated"),
            ("policy", "Policy"),
        )
        for key, caption in specs:
            cell = QWidget()
            cell_layout = QVBoxLayout(cell)
            cell_layout.setContentsMargins(0, 0, 0, 0)
            cell_layout.setSpacing(1)
            cap = QLabel(caption)
            cap.setProperty("role", "muted")
            cap.setStyleSheet("font-size: 11px;")
            val = QLabel("—")
            val.setProperty("mono", True)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            cell_layout.addWidget(cap)
            cell_layout.addWidget(val)
            layout.addWidget(cell)
            self._fields[key] = val

        layout.addStretch(1)
        self.warning_label = QLabel("")
        self.warning_label.setProperty("role", "secondary")
        self.warning_label.setWordWrap(True)
        layout.addWidget(self.warning_label)

    def update_from_snapshot(self, snapshot: dict[str, Any] | None) -> None:
        if not snapshot:
            self.source_badge.set_badge("Offline / No data", variant="muted")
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
            self.source_badge.set_badge("Unavailable", variant="muted")
        elif stale and source_mode == "Cloud snapshot":
            self.source_badge.set_badge("Cloud snapshot (Stale)", variant="muted")
        elif stale:
            self.source_badge.set_badge(f"{source_mode} (Stale)", variant="muted")
        elif source_mode == "Cloud snapshot":
            self.source_badge.set_badge("Cloud snapshot", variant="silver")
        else:
            self.source_badge.set_badge(source_mode, variant="neutral")

        self._fields["price_session"].setText(str(snapshot.get("price_session") or "—"))
        self._fields["target_session"].setText(str(snapshot.get("target_session") or "—"))
        self._fields["verified_through"].setText(str(snapshot.get("verified_through") or "—"))
        raw_stamp = snapshot.get("snapshot_at") or (snapshot.get("scan") or {}).get("generated_at")
        self._fields["updated"].setText(format_cairo_stamp(raw_stamp))
        run_id = snapshot.get("run_id") or (snapshot.get("scan") or {}).get("run_id")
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
