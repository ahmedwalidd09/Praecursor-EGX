"""Explicit empty, loading, stale, and error state panels."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout


class StatePanel(QFrame):
    """Consistent monochrome state card with explicit reason and recovery action."""

    actionRequested = Signal()

    def __init__(
        self,
        title: str,
        body: str,
        *,
        action_label: str | None = None,
        secondary_label: str | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self.setAccessibleName(title)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(8)

        self.title_label = QLabel(title)
        self.title_label.setProperty("role", "sectionTitle")
        self.title_label.setWordWrap(True)
        root.addWidget(self.title_label)

        self.body_label = QLabel(body)
        self.body_label.setProperty("role", "secondary")
        self.body_label.setWordWrap(True)
        root.addWidget(self.body_label)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 4, 0, 0)
        btn_row.setSpacing(8)

        self.action_btn = QPushButton(action_label or "Retry")
        self.action_btn.setProperty("variant", "primary")
        self.action_btn.clicked.connect(self.actionRequested.emit)
        self.action_btn.setVisible(bool(action_label))
        btn_row.addWidget(self.action_btn)

        self.secondary_btn = QPushButton(secondary_label or "")
        self.secondary_btn.setVisible(bool(secondary_label))
        btn_row.addWidget(self.secondary_btn)
        btn_row.addStretch(1)
        root.addLayout(btn_row)

    def set_state(self, title: str, body: str, *, action_label: str | None = None) -> None:
        self.title_label.setText(title)
        self.body_label.setText(body)
        if action_label is not None:
            self.action_btn.setText(action_label)
            self.action_btn.setVisible(bool(action_label))
        self.setAccessibleName(f"{title}. {body}")


def build_metric_card(title: str, value: str, subtitle: str = "") -> tuple[QFrame, QLabel, QLabel]:
    """Build a crisp KPI card returning (frame, value_label, subtitle_label)."""
    card = QFrame()
    card.setProperty("card", True)
    card.setMinimumWidth(0)
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(4)

    title_lbl = QLabel(title)
    title_lbl.setProperty("role", "muted")
    title_lbl.setWordWrap(True)
    title_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    layout.addWidget(title_lbl)

    value_lbl = QLabel(value)
    value_lbl.setProperty("role", "kpi")
    value_lbl.setWordWrap(True)
    value_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    value_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    layout.addWidget(value_lbl)

    sub_lbl = QLabel(subtitle)
    sub_lbl.setProperty("role", "secondary")
    sub_lbl.setWordWrap(True)
    sub_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    layout.addWidget(sub_lbl)
    return card, value_lbl, sub_lbl
