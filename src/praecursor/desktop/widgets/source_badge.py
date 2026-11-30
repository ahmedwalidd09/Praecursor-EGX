"""Monochrome pill badges for provenance, status, and trust indicators."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy

from praecursor.desktop.theme import COLORS


class SourceBadge(QFrame):
    """Subtle monochrome status pill with neutral, silver, or outline styling."""

    def __init__(self, text: str = "", *, variant: str = "neutral", parent=None) -> None:
        super().__init__(parent)
        self._variant = variant
        self.setObjectName("sourceBadge")
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(22)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 0, 9, 0)
        layout.setSpacing(6)

        self._dot = QLabel("")
        self._dot.setFixedSize(6, 6)
        layout.addWidget(self._dot)

        self._label = QLabel(text)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._label)
        self.set_badge(text, variant=variant)

    def set_badge(self, text: str, *, variant: str | None = None, tooltip: str = "") -> None:
        if variant is not None:
            self._variant = variant
        self._label.setText(text)
        if tooltip:
            self.setToolTip(tooltip)
        self.setAccessibleName(f"Status: {text}")
        if self._variant == "silver":
            bg = COLORS["silver"]
            fg = COLORS["on_silver"]
            border = COLORS["silver"]
            dot_bg = COLORS["on_silver"]
        elif self._variant == "muted":
            bg = COLORS["navigation_background"]
            fg = COLORS["text_muted"]
            border = COLORS["divider"]
            dot_bg = COLORS["text_muted"]
        else:
            bg = COLORS["surface_raised"]
            fg = COLORS["text_secondary"]
            border = COLORS["control_border"]
            dot_bg = COLORS["silver"]
        self.setStyleSheet(
            f"#sourceBadge {{ background-color: {bg}; border: 1px solid {border}; border-radius: 11px; }}"
        )
        self._label.setStyleSheet(
            f"color: {fg}; background: transparent; font-size: 11px; font-weight: 600;"
        )
        self._dot.setStyleSheet(
            f"background-color: {dot_bg}; border-radius: 3px;"
        )
