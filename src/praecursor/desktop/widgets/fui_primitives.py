"""Pure PySide6 tactical FUI primitives: chamfered frames, LED bars, chevrons, gauges, and hazard badges."""

from __future__ import annotations

import math

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QModelIndex,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QFrame, QSizePolicy, QStyle, QStyledItemDelegate, QWidget

from praecursor.desktop.models.candidates import SORT_ROLE
from praecursor.desktop.theme import COLORS, heading_font, mono_font


def chamfer_polygon(rect: QRectF, chamfer: float) -> QPolygonF:
    """Return an 8-vertex 45-degree chamfered octagon polygon for ``rect``."""
    c = max(0.0, min(float(chamfer), rect.width() * 0.45, rect.height() * 0.45))
    x0, y0, x1, y1 = rect.left(), rect.top(), rect.right(), rect.bottom()
    return QPolygonF(
        [
            QPointF(x0 + c, y0),
            QPointF(x1 - c, y0),
            QPointF(x1, y0 + c),
            QPointF(x1, y1 - c),
            QPointF(x1 - c, y1),
            QPointF(x0 + c, y1),
            QPointF(x0, y1 - c),
            QPointF(x0, y0 + c),
        ]
    )


def draw_corner_brackets(
    painter: QPainter,
    rect: QRectF,
    *,
    length: float = 10.0,
    color: str | None = None,
    thickness: float = 2.0,
) -> None:
    """Paint crisp L-bracket corner highlights around ``rect``."""
    pen = QPen(QColor(color or COLORS["border_active"]), thickness)
    pen.setCapStyle(Qt.PenCapStyle.SquareCap)
    pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    painter.save()
    painter.setPen(pen)
    x0, y0, x1, y1 = rect.left(), rect.top(), rect.right(), rect.bottom()
    arm = min(length, rect.width() * 0.35, rect.height() * 0.35)
    for cx, cy, dx, dy in (
        (x0, y0, 1.0, 1.0),
        (x1, y0, -1.0, 1.0),
        (x1, y1, -1.0, -1.0),
        (x0, y1, 1.0, -1.0),
    ):
        painter.drawLine(QPointF(cx, cy), QPointF(cx + dx * arm, cy))
        painter.drawLine(QPointF(cx, cy), QPointF(cx, cy + dy * arm))
    painter.restore()


def draw_hazard_stripes(
    painter: QPainter,
    rect: QRectF,
    *,
    stripe_width: float = 8.0,
    gap_width: float = 8.0,
    light_color: str | None = None,
    dark_color: str | None = None,
) -> None:
    """Fill ``rect`` with crisp 45-degree monochrome diagonal hazard stripes."""
    painter.save()
    painter.setClipRect(rect)
    painter.fillRect(rect, QColor(dark_color or COLORS["hazard_dark"]))
    light = QColor(light_color or COLORS["hazard_light"])
    period = max(4.0, stripe_width + gap_width)
    h = rect.height()
    start_x = rect.left() - h - period
    end_x = rect.right() + h + period
    x = start_x
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(light)
    while x < end_x:
        poly = QPolygonF(
            [
                QPointF(x, rect.bottom()),
                QPointF(x + stripe_width, rect.bottom()),
                QPointF(x + stripe_width + h, rect.top()),
                QPointF(x + h, rect.top()),
            ]
        )
        painter.drawPolygon(poly)
        x += period
    painter.restore()


def _lerp_gray(c_low: QColor, c_high: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    val = round(c_low.red() + (c_high.red() - c_low.red()) * t)
    return QColor(val, val, val)


class ChamferedFrame(QFrame):
    """Tactical FUI container with 45-degree chamfered corners, white header strip, hazard bars, and L-brackets."""

    def __init__(
        self,
        title: str = "",
        *,
        chamfer: int = 10,
        header_strip: bool | None = None,
        hazard_stripes: bool = False,
        corner_brackets: bool = False,
        active: bool = False,
        header_height: int = 28,
        fill_color: str | None = None,
        border_color: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._title = str(title or "")
        self._chamfer = max(2, int(chamfer))
        self._header_strip = bool(self._title) if header_strip is None else bool(header_strip)
        self._hazard_stripes = bool(hazard_stripes)
        self._corner_brackets = bool(corner_brackets)
        self._active = bool(active)
        self._header_height = max(20, int(header_height))
        self._fill_color = fill_color
        self._border_color = border_color
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self._sync_margins()

    def _sync_margins(self) -> None:
        pad = 12 + (4 if (self._corner_brackets or self._active) else 0)
        top = (self._header_height + 10 + (4 if (self._corner_brackets or self._active) else 0)) if self._header_strip else pad
        self.setContentsMargins(pad, top, pad, pad)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_margins()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.Polish, QEvent.Type.PolishRequest):
            self._sync_margins()

    def title(self) -> str:
        return self._title

    def set_title(self, title: str) -> None:
        self._title = str(title or "")
        if self._title and not self._header_strip:
            self._header_strip = True
            self._sync_margins()
        self.update()

    def is_active(self) -> bool:
        return self._active

    def set_active(self, active: bool) -> None:
        if self._active == bool(active):
            return
        self._active = bool(active)
        self._sync_margins()
        self.update()

    def set_hazard_stripes(self, enabled: bool) -> None:
        self._hazard_stripes = bool(enabled)
        self.update()

    def set_corner_brackets(self, enabled: bool) -> None:
        if self._corner_brackets == bool(enabled):
            return
        self._corner_brackets = bool(enabled)
        self._sync_margins()
        self.update()

    def header_height(self) -> int:
        return self._header_height

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        inset = 4.5 if (self._corner_brackets or self._active) else 1.0
        frame_rect = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)
        if frame_rect.width() <= 4 or frame_rect.height() <= 4:
            return

        poly = chamfer_polygon(frame_rect, self._chamfer)
        clip_path = QPainterPath()
        clip_path.addPolygon(poly)

        if self._active:
            for width, alpha in ((6.0, 35), (3.5, 75), (2.0, 125)):
                glow_pen = QPen(QColor(245, 245, 245, alpha), width)
                glow_pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
                painter.setPen(glow_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPolygon(poly)

        body_fill = QColor(self._fill_color or COLORS["surface"])
        painter.fillPath(clip_path, QBrush(body_fill))

        if self._header_strip:
            painter.save()
            painter.setClipPath(clip_path)
            hh = min(float(self._header_height), frame_rect.height())
            header_rect = QRectF(frame_rect.left(), frame_rect.top(), frame_rect.width(), hh)
            painter.fillRect(header_rect, QColor(COLORS["panel_header_bg"]))

            font_px = 11 if hh <= 24 else 12
            font = heading_font(font_px, weight=QFont.Weight.Bold)
            painter.setFont(font)
            fm = QFontMetrics(font)
            title_upper = self._title.upper()
            text_left = frame_rect.left() + max(12.0, float(self._chamfer) + 4.0)
            text_w = fm.horizontalAdvance(title_upper) if title_upper else 0

            if self._hazard_stripes:
                stripe_start = min(frame_rect.right() - 28.0, text_left + text_w + 18.0)
                if stripe_start < frame_rect.right() - 12.0:
                    stripe_rect = QRectF(
                        stripe_start,
                        frame_rect.top(),
                        frame_rect.right() - stripe_start,
                        hh,
                    )
                    draw_hazard_stripes(painter, stripe_rect, stripe_width=8.0, gap_width=8.0)
                    # Clean 45-degree slanted white transition cap into the hazard band
                    cap = QPolygonF(
                        [
                            QPointF(stripe_start - 2.0, frame_rect.top()),
                            QPointF(stripe_start + hh * 0.65, frame_rect.top()),
                            QPointF(stripe_start, frame_rect.top() + hh),
                            QPointF(stripe_start - 2.0, frame_rect.top() + hh),
                        ]
                    )
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(COLORS["panel_header_bg"]))
                    painter.drawPolygon(cap)

            if title_upper:
                painter.setPen(QColor(COLORS["panel_header_fg"]))
                text_rect = QRectF(text_left, frame_rect.top(), max(0.0, frame_rect.right() - text_left - 8.0), hh)
                painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, title_upper)
            painter.restore()

        border_hex = COLORS["border_active"] if self._active else (self._border_color or COLORS["control_border"])
        border_pen = QPen(QColor(border_hex), 1.5 if self._active else 1.0)
        border_pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        painter.setPen(border_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolygon(poly)

        if self._corner_brackets:
            outer_rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
            draw_corner_brackets(painter, outer_rect, length=10.0, thickness=2.0)


class SegmentedBar(QWidget):
    """Chunky high-contrast monochrome LED progress/score bar with smooth animated fill."""

    def __init__(
        self,
        segments: int = 24,
        value: float = 0.0,
        *,
        minimum: float = 0.0,
        maximum: float = 100.0,
        reduced_motion: bool = False,
        show_frame: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._segments = max(4, int(segments))
        self._minimum = float(minimum)
        self._maximum = max(self._minimum + 1e-6, float(maximum))
        self._value = self._clamp(float(value))
        self._display_value = self._value
        self._reduced_motion = bool(reduced_motion)
        self._show_frame = bool(show_frame)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(20 if self._show_frame else 14)

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(240)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_step)

    def sizeHint(self) -> QSize:
        return QSize(220, 22 if self._show_frame else 16)

    def _clamp(self, value: float) -> float:
        return max(self._minimum, min(self._maximum, float(value)))

    def _on_anim_step(self, val: object) -> None:
        self._display_value = float(val)
        self.update()

    def value(self) -> float:
        return self._value

    def display_value(self) -> float:
        return self._display_value

    def reduced_motion(self) -> bool:
        return self._reduced_motion

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)
        if self._reduced_motion:
            self._anim.stop()
            self._display_value = self._value
            self.update()

    def is_animating(self) -> bool:
        return self._anim.state() == QVariantAnimation.State.Running

    def set_segments(self, count: int) -> None:
        self._segments = max(4, int(count))
        self.update()

    def set_range(self, minimum: float, maximum: float) -> None:
        self._minimum = float(minimum)
        self._maximum = max(self._minimum + 1e-6, float(maximum))
        self._value = self._clamp(self._value)
        self._display_value = self._clamp(self._display_value)
        self.update()

    def set_value(self, value: float, *, animate: bool = True) -> None:
        target = self._clamp(value)
        self._value = target
        if not animate or self._reduced_motion or not self.isVisible():
            self._anim.stop()
            self._display_value = target
            self.update()
            return
        self._anim.stop()
        self._anim.setStartValue(self._display_value)
        self._anim.setEndValue(target)
        self._anim.start()

    def hideEvent(self, event) -> None:
        self._anim.stop()
        self._display_value = self._value
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.width() <= 6 or rect.height() <= 4:
            return

        if self._show_frame:
            painter.fillRect(rect, QColor(COLORS["surface"]))
            painter.setPen(QPen(QColor(COLORS["control_border"]), 1.0))
            painter.drawRect(rect)
            inner = rect.adjusted(4.0, 4.0, -4.0, -4.0)
        else:
            inner = rect

        if inner.width() <= 4 or inner.height() <= 2:
            return

        ratio = (self._display_value - self._minimum) / (self._maximum - self._minimum)
        ratio = max(0.0, min(1.0, ratio))
        filled_units = ratio * self._segments

        gap = max(2.0, min(4.0, inner.width() / (self._segments * 4.5)))
        cell_w = (inner.width() - gap * (self._segments - 1)) / self._segments
        if cell_w < 1.5:
            gap = 1.0
            cell_w = max(1.0, (inner.width() - gap * (self._segments - 1)) / self._segments)

        off_color = QColor("#1F1F1F")
        on_color = QColor(COLORS["text_primary"])
        painter.setPen(Qt.PenStyle.NoPen)
        for idx in range(self._segments):
            x = inner.left() + idx * (cell_w + gap)
            cell_rect = QRectF(x, inner.top(), cell_w, inner.height())
            fill_amt = max(0.0, min(1.0, filled_units - idx))
            painter.setBrush(_lerp_gray(off_color, on_color, fill_amt))
            painter.drawRect(cell_rect)


class ChevronFlowWidget(QWidget):
    """Animated scrolling monochrome `>>>>>>` chevron stream matching Sample 3 telemetry."""

    def __init__(
        self,
        count: int = 6,
        *,
        active: bool = True,
        reduced_motion: bool = False,
        interval_ms: int = 50,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._count = max(2, int(count))
        self._active = bool(active)
        self._reduced_motion = bool(reduced_motion)
        self._window_minimized = False
        self._phase = 0.0
        self._watched_window: QWidget | None = None
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setMinimumSize(self._count * 16 + 8, 22)

        self._timer = QTimer(self)
        self._timer.setInterval(max(16, int(interval_ms)))
        self._timer.timeout.connect(self._on_tick)

    def sizeHint(self) -> QSize:
        return QSize(self._count * 18 + 8, 24)

    def _on_tick(self) -> None:
        self.step_phase(0.18)

    def step_phase(self, delta: float = 0.1) -> float:
        self._phase = (self._phase + float(delta)) % float(self._count)
        self.update()
        return self._phase

    def phase(self) -> float:
        return self._phase

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self._sync_timer()
        self.update()

    def reduced_motion(self) -> bool:
        return self._reduced_motion

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)
        self._sync_timer()
        self.update()

    def set_window_minimized(self, minimized: bool) -> None:
        self._window_minimized = bool(minimized)
        self._sync_timer()

    def is_animating(self) -> bool:
        return self._timer.isActive()

    def _attach_window_filter(self) -> None:
        win = self.window()
        if win is self or win is None:
            return
        if self._watched_window is not win:
            if self._watched_window is not None:
                try:
                    self._watched_window.removeEventFilter(self)
                except RuntimeError:
                    pass
            self._watched_window = win
            win.installEventFilter(self)
            self._window_minimized = bool(win.windowState() & Qt.WindowState.WindowMinimized)

    def _sync_timer(self) -> None:
        should_run = (
            self.isVisible()
            and self._active
            and not self._reduced_motion
            and not self._window_minimized
        )
        if should_run and not self._timer.isActive():
            self._timer.start()
        elif not should_run and self._timer.isActive():
            self._timer.stop()

    def eventFilter(self, watched, event) -> bool:
        if watched is self._watched_window and event.type() == QEvent.Type.WindowStateChange:
            self.set_window_minimized(bool(watched.windowState() & Qt.WindowState.WindowMinimized))
        return super().eventFilter(watched, event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._attach_window_filter()
        self._sync_timer()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._sync_timer()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.ParentChange:
            self._attach_window_filter()
            self._sync_timer()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0)
        if rect.width() <= 8 or rect.height() <= 6:
            return

        step_x = rect.width() / float(self._count)
        chev_w = min(step_x * 0.72, rect.height() * 0.65)
        thickness = max(2.5, chev_w * 0.42)
        mid_y = rect.center().y()
        half_h = rect.height() * 0.46

        off_color = QColor("#2E2E2E")
        on_color = QColor(COLORS["text_primary"])
        painter.setPen(Qt.PenStyle.NoPen)

        for idx in range(self._count):
            if not self._active:
                intensity = 0.25
            elif self._reduced_motion:
                intensity = 0.9 if idx < max(1, self._count - 1) else 0.45
            else:
                dist = (idx - self._phase) % float(self._count)
                # Leading bright crest decaying behind the wave
                if dist <= 1.2:
                    intensity = 1.0 - dist * 0.25
                else:
                    intensity = max(0.15, 1.0 - (dist / float(self._count)) * 0.95)
            painter.setBrush(_lerp_gray(off_color, on_color, intensity))
            x0 = rect.left() + idx * step_x
            tip_x = x0 + chev_w
            poly = QPolygonF(
                [
                    QPointF(x0, mid_y - half_h),
                    QPointF(x0 + thickness, mid_y - half_h),
                    QPointF(tip_x, mid_y),
                    QPointF(x0 + thickness, mid_y + half_h),
                    QPointF(x0, mid_y + half_h),
                    QPointF(tip_x - thickness, mid_y),
                ]
            )
            painter.drawPolygon(poly)


class RadialArcGauge(QWidget):
    """180-220 degree radial arc dial (25%/50%/100%) with spring-eased animated needle."""

    def __init__(
        self,
        value: float = 0.0,
        *,
        minimum: float = 0.0,
        maximum: float = 100.0,
        span_degrees: float = 200.0,
        unit_suffix: str = "%",
        caption: str = "",
        readout_text: str | None = None,
        reduced_motion: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._minimum = float(minimum)
        self._maximum = max(self._minimum + 1e-6, float(maximum))
        self._span_degrees = max(90.0, min(270.0, float(span_degrees)))
        self._unit_suffix = str(unit_suffix or "")
        self._caption = str(caption or "")
        self._readout_text: str | None = str(readout_text) if readout_text is not None else None
        self._reduced_motion = bool(reduced_motion)
        self._value = self._clamp(float(value))
        self._display_value = self._value
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(110, 88)

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(360)
        self._anim.setEasingCurve(QEasingCurve.Type.OutBack)
        self._anim.valueChanged.connect(self._on_anim_step)

    def sizeHint(self) -> QSize:
        return QSize(180, 126)

    def _clamp(self, value: float) -> float:
        return max(self._minimum, min(self._maximum, float(value)))

    def _on_anim_step(self, val: object) -> None:
        self._display_value = float(val)
        self.update()

    def value(self) -> float:
        return self._value

    def display_value(self) -> float:
        return self._display_value

    def reduced_motion(self) -> bool:
        return self._reduced_motion

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)
        if self._reduced_motion:
            self._anim.stop()
            self._display_value = self._value
            self.update()

    def is_animating(self) -> bool:
        return self._anim.state() == QVariantAnimation.State.Running

    def set_range(self, minimum: float, maximum: float) -> None:
        self._minimum = float(minimum)
        self._maximum = max(self._minimum + 1e-6, float(maximum))
        self._value = self._clamp(self._value)
        self._display_value = self._clamp(self._display_value)
        self.update()

    def set_span_degrees(self, span: float) -> None:
        self._span_degrees = max(90.0, min(270.0, float(span)))
        self.update()

    def set_caption(self, text: str) -> None:
        self._caption = str(text or "")
        self.update()

    def set_readout_text(self, text: str | None) -> None:
        self._readout_text = str(text) if text is not None else None
        self.update()

    def set_value(self, value: float, *, animate: bool = True) -> None:
        target = self._clamp(value)
        self._value = target
        if not animate or self._reduced_motion or not self.isVisible():
            self._anim.stop()
            self._display_value = target
            self.update()
            return
        self._anim.stop()
        self._anim.setStartValue(self._display_value)
        self._anim.setEndValue(target)
        self._anim.start()

    def hideEvent(self, event) -> None:
        self._anim.stop()
        self._display_value = self._value
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect())
        if rect.width() < 40 or rect.height() < 40:
            return

        radius = min(rect.width() * 0.38, rect.height() * 0.62)
        cx = rect.center().x()
        cy = rect.bottom() - max(22.0, rect.height() * 0.22)
        arc_rect = QRectF(cx - radius, cy - radius, radius * 2.0, radius * 2.0)

        # Top-centered arc: 90 deg in Qt polar coords is straight up.
        start_deg = 90.0 + self._span_degrees / 2.0
        ratio = (self._display_value - self._minimum) / (self._maximum - self._minimum)
        clamped_ratio = max(0.0, min(1.0, ratio))

        track_pen = QPen(QColor("#262626"), max(5.0, radius * 0.14))
        track_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(track_pen)
        painter.drawArc(arc_rect, round(start_deg * 16), round(-self._span_degrees * 16))

        if clamped_ratio > 0.0:
            active_pen = QPen(QColor(COLORS["text_primary"]), max(5.0, radius * 0.14))
            active_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            painter.setPen(active_pen)
            painter.drawArc(
                arc_rect,
                round(start_deg * 16),
                round(-self._span_degrees * clamped_ratio * 16),
            )

        # Radial tick marks
        tick_outer = radius + radius * 0.14
        tick_inner = radius + radius * 0.05
        painter.setPen(QPen(QColor(COLORS["text_muted"]), 1.2))
        for i in range(13):
            t = i / 12.0
            ang = math.radians(start_deg - self._span_degrees * t)
            p1 = QPointF(cx + math.cos(ang) * tick_inner, cy - math.sin(ang) * tick_inner)
            p2 = QPointF(cx + math.cos(ang) * tick_outer, cy - math.sin(ang) * tick_outer)
            painter.drawLine(p1, p2)

        # Scale markers (25%, 50%, 100% on percentage scale, or min/mid/max)
        painter.setFont(mono_font(10))
        painter.setPen(QColor(COLORS["text_secondary"]))
        if abs(self._minimum) < 1e-6 and abs(self._maximum - 100.0) < 1e-6 and self._unit_suffix == "%":
            markers = ((0.25, "25%"), (0.50, "50%"), (1.0, "100%"))
        else:
            mid = (self._minimum + self._maximum) * 0.5
            markers = (
                (0.0, f"{self._minimum:.0f}{self._unit_suffix}"),
                (0.5, f"{mid:.0f}{self._unit_suffix}"),
                (1.0, f"{self._maximum:.0f}{self._unit_suffix}"),
            )
        label_r = radius + max(14.0, radius * 0.28)
        for frac, text in markers:
            ang = math.radians(start_deg - self._span_degrees * frac)
            lx = cx + math.cos(ang) * label_r
            ly = cy - math.sin(ang) * label_r
            box = QRectF(lx - 22.0, ly - 8.0, 44.0, 16.0)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

        # Spring-eased needle (may briefly overshoot slightly during OutBack easing)
        needle_ang = math.radians(start_deg - self._span_degrees * max(-0.04, min(1.04, ratio)))
        tip_len = radius * 0.78
        tail_len = radius * 0.14
        perp = needle_ang + math.pi * 0.5
        base_half = max(2.2, radius * 0.055)
        needle_poly = QPolygonF(
            [
                QPointF(cx + math.cos(needle_ang) * tip_len, cy - math.sin(needle_ang) * tip_len),
                QPointF(cx + math.cos(perp) * base_half, cy - math.sin(perp) * base_half),
                QPointF(cx - math.cos(needle_ang) * tail_len, cy + math.sin(needle_ang) * tail_len),
                QPointF(cx - math.cos(perp) * base_half, cy + math.sin(perp) * base_half),
            ]
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS["text_primary"]))
        painter.drawPolygon(needle_poly)
        painter.setBrush(QColor(COLORS["surface"]))
        painter.setPen(QPen(QColor(COLORS["text_primary"]), 1.8))
        painter.drawEllipse(QPointF(cx, cy), max(4.0, radius * 0.09), max(4.0, radius * 0.09))

        # Center readout
        painter.setPen(QColor(COLORS["text_primary"]))
        val_font = heading_font(15)
        painter.setFont(val_font)
        readout = self._readout_text if self._readout_text is not None else f"{self._value:.0f}{self._unit_suffix}"
        painter.drawText(
            QRectF(cx - 72.0, cy + 6.0, 144.0, 20.0),
            Qt.AlignmentFlag.AlignCenter,
            readout,
        )
        if self._caption:
            painter.setFont(mono_font(10))
            painter.setPen(QColor(COLORS["text_muted"]))
            painter.drawText(
                QRectF(cx - 64.0, cy - radius * 0.42, 128.0, 16.0),
                Qt.AlignmentFlag.AlignCenter,
                self._caption.upper(),
            )


class HazardBadge(QWidget):
    """Diagonal monochrome hazard-striped status/warning badge with optional triangle alert icon."""

    def __init__(
        self,
        text: str = "",
        subtext: str = "",
        *,
        inverted: bool = False,
        show_icon: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._text = str(text or "")
        self._subtext = str(subtext or "")
        self._inverted = bool(inverted)
        self._show_icon = bool(show_icon)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(44 if self._subtext else 34)
        self.setAccessibleName(f"Warning: {self._text} {self._subtext}".strip())

    def sizeHint(self) -> QSize:
        return QSize(220, 52 if self._subtext else 38)

    def text(self) -> str:
        return self._text

    def subtext(self) -> str:
        return self._subtext

    def set_text(self, text: str, subtext: str = "") -> None:
        self._text = str(text or "")
        self._subtext = str(subtext or "")
        self.setAccessibleName(f"Warning: {self._text} {self._subtext}".strip())
        self.setMinimumHeight(44 if self._subtext else 34)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if outer.width() <= 16 or outer.height() <= 12:
            return

        draw_hazard_stripes(painter, outer, stripe_width=8.0, gap_width=8.0)

        inset = 5.0
        inner = outer.adjusted(inset, inset, -inset, -inset)
        bg = QColor(COLORS["panel_header_bg"] if self._inverted else COLORS["surface"])
        fg = QColor(COLORS["panel_header_fg"] if self._inverted else COLORS["text_primary"])
        sub_fg = QColor(COLORS["panel_header_fg"] if self._inverted else COLORS["text_secondary"])

        painter.fillRect(inner, bg)
        painter.setPen(QPen(QColor(COLORS["border_active"]), 1.0))
        painter.drawRect(inner)

        content_left = inner.left() + 10.0
        if self._show_icon:
            tri_size = min(22.0, inner.height() - 10.0)
            cx = content_left + tri_size * 0.5
            cy = inner.center().y()
            tri = QPolygonF(
                [
                    QPointF(cx, cy - tri_size * 0.48),
                    QPointF(cx + tri_size * 0.52, cy + tri_size * 0.44),
                    QPointF(cx - tri_size * 0.52, cy + tri_size * 0.44),
                ]
            )
            painter.setPen(QPen(fg, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolygon(tri)
            painter.drawLine(QPointF(cx, cy - tri_size * 0.16), QPointF(cx, cy + tri_size * 0.14))
            painter.drawPoint(QPointF(cx, cy + tri_size * 0.28))
            content_left += tri_size + 10.0

        text_rect = QRectF(content_left, inner.top() + 3.0, max(10.0, inner.right() - content_left - 8.0), inner.height() - 6.0)
        painter.setPen(fg)
        painter.setFont(heading_font(12))
        if self._subtext:
            top_rect = QRectF(text_rect.left(), text_rect.top(), text_rect.width(), text_rect.height() * 0.52)
            bot_rect = QRectF(text_rect.left(), text_rect.top() + text_rect.height() * 0.5, text_rect.width(), text_rect.height() * 0.5)
            painter.drawText(top_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._text.upper())
            painter.setFont(mono_font(11))
            painter.setPen(sub_fg)
            painter.drawText(bot_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._subtext.upper())
        else:
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._text.upper())


class LBracketSelectionDelegate(QStyledItemDelegate):
    """Monochrome table item delegate painting inline segmented score bars and L-bracket row selection."""

    def __init__(
        self,
        *,
        score_column: int | None = None,
        score_max: float = 100.0,
        segments: int = 10,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._score_column = score_column
        self._score_max = max(1.0, float(score_max))
        self._segments = max(4, int(segments))

    def _visual_edge_flags(self, index) -> tuple[bool, bool]:
        view = self.parent()
        header = view.horizontalHeader() if view is not None and hasattr(view, "horizontalHeader") else None
        if header is None:
            model = index.model()
            try:
                col_count = model.columnCount(QModelIndex()) if model is not None else 1
            except TypeError:
                col_count = 1
            return index.column() == 0, index.column() == max(0, col_count - 1)
        vis_indices = [
            header.visualIndex(c)
            for c in range(header.count())
            if not header.isSectionHidden(c)
        ]
        if not vis_indices:
            return True, True
        cur_vis = header.visualIndex(index.column())
        return cur_vis == min(vis_indices), cur_vis == max(vis_indices)

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        rect = QRectF(option.rect)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        if selected:
            bg = QColor("#181818")
        elif hovered:
            bg = QColor(COLORS["surface_hover"])
        elif index.row() % 2 == 1:
            bg = QColor(COLORS["surface_raised"])
        else:
            bg = QColor(COLORS["surface"])
        painter.fillRect(rect, bg)

        if self._score_column is not None and index.column() == self._score_column:
            text = str(index.data(Qt.ItemDataRole.DisplayRole) or "—")
            raw_val = index.data(SORT_ROLE)
            ratio = 0.0
            if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool) and math.isfinite(float(raw_val)):
                ratio = max(0.0, min(1.0, float(raw_val) / self._score_max))

            painter.setFont(mono_font(12, weight=QFont.Weight.Bold if selected else QFont.Weight.Normal))
            painter.setPen(QColor(COLORS["text_primary"] if selected else COLORS["text_secondary"]))
            text_w = min(46.0, rect.width() * 0.45)
            text_rect = QRectF(rect.left() + 6.0, rect.top(), text_w, rect.height())
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)

            bar_left = text_rect.right() + 6.0
            bar_right = rect.right() - 8.0
            if bar_right - bar_left >= 24.0:
                bar_h = min(10.0, max(6.0, rect.height() * 0.38))
                bar_top = rect.center().y() - bar_h * 0.5
                gap = 2.0
                cell_w = (bar_right - bar_left - gap * (self._segments - 1)) / self._segments
                if cell_w >= 1.5:
                    filled = ratio * self._segments
                    off_c = QColor("#1F1F1F")
                    on_c = QColor(COLORS["text_primary"])
                    painter.setPen(Qt.PenStyle.NoPen)
                    for seg_idx in range(self._segments):
                        sx = bar_left + seg_idx * (cell_w + gap)
                        amt = max(0.0, min(1.0, filled - seg_idx))
                        painter.setBrush(_lerp_gray(off_c, on_c, amt))
                        painter.drawRect(QRectF(sx, bar_top, cell_w, bar_h))
        else:
            text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
            align_data = index.data(Qt.ItemDataRole.TextAlignmentRole)
            align = Qt.AlignmentFlag(align_data) if align_data is not None else (Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            painter.setFont(mono_font(12, weight=QFont.Weight.Bold if selected else QFont.Weight.Normal))
            painter.setPen(QColor(COLORS["text_primary"] if selected else COLORS["text_secondary"]))
            painter.drawText(rect.adjusted(8.0, 2.0, -8.0, -2.0), align, text)

        if selected:
            line_pen = QPen(QColor(COLORS["border_active"]), 1.0)
            painter.setPen(line_pen)
            painter.drawLine(QPointF(rect.left(), rect.top() + 0.5), QPointF(rect.right(), rect.top() + 0.5))
            painter.drawLine(QPointF(rect.left(), rect.bottom() - 0.5), QPointF(rect.right(), rect.bottom() - 0.5))
            is_left, is_right = self._visual_edge_flags(index)
            arm = min(8.0, rect.height() * 0.35)
            bracket_pen = QPen(QColor(COLORS["border_active"]), 2.0)
            bracket_pen.setCapStyle(Qt.PenCapStyle.SquareCap)
            painter.setPen(bracket_pen)
            if is_left:
                x0 = rect.left() + 1.0
                painter.drawLine(QPointF(x0, rect.top() + 1.0), QPointF(x0 + arm, rect.top() + 1.0))
                painter.drawLine(QPointF(x0, rect.top() + 1.0), QPointF(x0, rect.top() + 1.0 + arm))
                painter.drawLine(QPointF(x0, rect.bottom() - 1.0), QPointF(x0 + arm, rect.bottom() - 1.0))
                painter.drawLine(QPointF(x0, rect.bottom() - 1.0), QPointF(x0, rect.bottom() - 1.0 - arm))
            if is_right:
                x1 = rect.right() - 1.0
                painter.drawLine(QPointF(x1, rect.top() + 1.0), QPointF(x1 - arm, rect.top() + 1.0))
                painter.drawLine(QPointF(x1, rect.top() + 1.0), QPointF(x1, rect.top() + 1.0 + arm))
                painter.drawLine(QPointF(x1, rect.bottom() - 1.0), QPointF(x1 - arm, rect.bottom() - 1.0))
                painter.drawLine(QPointF(x1, rect.bottom() - 1.0), QPointF(x1, rect.bottom() - 1.0 - arm))

        painter.restore()
