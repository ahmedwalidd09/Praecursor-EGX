"""Tactical monochrome chamfered status badges for provenance and trust indicators."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QFrame, QSizePolicy

from praecursor.desktop.theme import COLORS, mono_font


class SourceBadge(QFrame):
    """High-contrast monochrome chamfered status badge (silver, neutral, or muted)."""

    def __init__(self, text: str = "", *, variant: str = "neutral", parent=None) -> None:
        super().__init__(parent)
        self._variant = variant
        self._text = str(text or "")
        self.setObjectName("sourceBadge")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(24)
        self.set_badge(text, variant=variant)

    def sizeHint(self) -> QSize:
        font = mono_font(11, weight=QFont.Weight.Bold)
        fm = QFontMetrics(font)
        text_w = max(fm.horizontalAdvance(self._text.upper()), len(self._text) * 8)
        w = max(76, text_w + 36)
        return QSize(w, 24)

    def minimumSizeHint(self) -> QSize:
        hint = self.sizeHint()
        return QSize(min(140, hint.width()), hint.height())

    def set_badge(self, text: str, *, variant: str | None = None, tooltip: str = "") -> None:
        if variant is not None:
            self._variant = variant
        self._text = str(text or "")
        if tooltip:
            self.setToolTip(tooltip)
        self.setAccessibleName(f"Status: {self._text}")
        self.updateGeometry()
        if self.parentWidget() is not None and self.parentWidget().layout() is not None:
            self.parentWidget().layout().invalidate()
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.width() <= 8 or rect.height() <= 8:
            return

        if self._variant == "silver":
            bg = QColor(COLORS["silver"])
            fg = QColor(COLORS["on_silver"])
            border = QColor(COLORS["silver"])
            dot = QColor(COLORS["on_silver"])
        elif self._variant == "muted":
            bg = QColor(COLORS["navigation_background"])
            fg = QColor(COLORS["text_muted"])
            border = QColor(COLORS["divider"])
            dot = QColor(COLORS["text_muted"])
        else:
            bg = QColor(COLORS["surface_raised"])
            fg = QColor(COLORS["text_secondary"])
            border = QColor(COLORS["control_border"])
            dot = QColor(COLORS["silver"])

        cut = 6.0
        poly = QPolygonF(
            [
                QPointF(rect.left() + cut, rect.top()),
                QPointF(rect.right(), rect.top()),
                QPointF(rect.right() - cut, rect.bottom()),
                QPointF(rect.left(), rect.bottom()),
            ]
        )
        painter.setPen(QPen(border, 1.0))
        painter.setBrush(bg)
        painter.drawPolygon(poly)

        # Sharp square status pip
        pip_size = 5.0
        pip_x = rect.left() + 11.0
        pip_y = rect.center().y() - pip_size * 0.5
        painter.fillRect(QRectF(pip_x, pip_y, pip_size, pip_size), dot)

        painter.setPen(fg)
        font = mono_font(11, weight=QFont.Weight.Bold)
        painter.setFont(font)
        text_left = pip_x + pip_size + 7.0
        text_w = max(10.0, rect.right() - cut - 6.0 - text_left)
        text_rect = QRectF(text_left, rect.top(), text_w, rect.height())
        elided = QFontMetrics(font).elidedText(self._text.upper(), Qt.TextElideMode.ElideRight, int(text_w))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
