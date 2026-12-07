"""Tactical Missile-Firing Cloud Scan Launch Console widget matching Sample 3."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.services.news import safe_external_url
from praecursor.desktop.services.scan_launcher import ACTIONS_DISPATCH_WEB_URL, STAGE_DEFINITIONS
from praecursor.desktop.theme import COLORS, heading_font, mono_font
from praecursor.desktop.widgets.fui_primitives import (
    ChamferedFrame,
    ChevronFlowWidget,
    HazardBadge,
    SegmentedBar,
    chamfer_polygon,
    draw_hazard_stripes,
)


def format_hms(seconds: int) -> str:
    """Format non-negative whole seconds as ``HH:MM:SS``."""
    total = max(0, int(seconds))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}"


class _ElapsedStencilClock(QWidget):
    """Bold monochrome stencil HH:MM:SS elapsed timer on diagonal-striped backdrop."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._seconds = 0
        self._text = "00:00:00"
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumSize(130, 74)
        self.setFixedHeight(78)
        self.setAccessibleName("Elapsed cloud scan timer 00:00:00")

    def sizeHint(self) -> QSize:
        return QSize(270, 78)

    def elapsed_text(self) -> str:
        return self._text

    def set_elapsed_seconds(self, seconds: int) -> None:
        val = max(0, int(seconds))
        if val == self._seconds and self._text:
            return
        self._seconds = val
        self._text = format_hms(val)
        self.setAccessibleName(f"Elapsed cloud scan timer {self._text}")
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.width() <= 20 or rect.height() <= 20:
            return

        draw_hazard_stripes(
            painter,
            rect,
            stripe_width=9.0,
            gap_width=9.0,
            light_color="#141414",
            dark_color="#050505",
        )
        painter.setPen(QPen(QColor(COLORS["divider"]), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)

        px = max(24, min(52, int(rect.width() * 0.19)))
        font = heading_font(px, weight=QFont.Weight.Black)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.0)
        painter.setFont(font)

        # Crisp dark halo behind bright stencil digits
        painter.setPen(QColor("#000000"))
        painter.drawText(rect.adjusted(2.0, 2.0, 2.0, 2.0), Qt.AlignmentFlag.AlignCenter, self._text)
        painter.setPen(QColor(COLORS["text_primary"]))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._text)

        # Subtle horizontal stencil cut line across mid-height
        mid_y = rect.center().y()
        painter.setPen(QPen(QColor(0, 0, 0, 115), 1.4))
        painter.drawLine(QPointF(rect.left() + 8.0, mid_y), QPointF(rect.right() - 8.0, mid_y))


class _ModeRockerSwitch(QWidget):
    """Tactile vertical monochrome rocker switch toggling DRY RUN vs LIVE."""

    modeChanged = Signal(bool)

    def __init__(self, *, dry_run: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._dry_run = bool(dry_run)
        self._enabled = True
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(68, 102)
        self._sync_a11y()

    def _sync_a11y(self) -> None:
        mode = "DRY RUN" if self._dry_run else "LIVE"
        self.setAccessibleName(f"Dispatch mode rocker switch: {mode}")

    def is_dry_run(self) -> bool:
        return self._dry_run

    def set_dry_run(self, dry_run: bool, *, emit: bool = False) -> None:
        val = bool(dry_run)
        if val == self._dry_run:
            return
        self._dry_run = val
        self._sync_a11y()
        self.update()
        if emit:
            self.modeChanged.emit(self._dry_run)

    def set_interactive(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._enabled else Qt.CursorShape.ForbiddenCursor)
        self.update()

    def mousePressEvent(self, event) -> None:
        if not self._enabled or event.button() != Qt.MouseButton.LeftButton:
            return
        y = event.position().y()
        mid = self.height() * 0.5
        if y < mid - 4:
            self.set_dry_run(True, emit=True)
        elif y > mid + 4:
            self.set_dry_run(False, emit=True)
        else:
            self.set_dry_run(not self._dry_run, emit=True)

    def keyPressEvent(self, event) -> None:
        if not self._enabled:
            super().keyPressEvent(event)
            return
        key = event.key()
        if key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.set_dry_run(not self._dry_run, emit=True)
            event.accept()
            return
        if key == Qt.Key.Key_Up:
            self.set_dry_run(True, emit=True)
            event.accept()
            return
        if key == Qt.Key.Key_Down:
            self.set_dry_run(False, emit=True)
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        painter.fillRect(rect, QColor(COLORS["surface_raised"]))
        border = COLORS["focus_ring"] if self.hasFocus() else COLORS["control_border"]
        painter.setPen(QPen(QColor(border), 1.5 if self.hasFocus() else 1.0))
        painter.drawRect(rect)

        top_rect = QRectF(rect.left() + 2.0, rect.top() + 3.0, rect.width() - 4.0, 16.0)
        bot_rect = QRectF(rect.left() + 2.0, rect.bottom() - 19.0, rect.width() - 4.0, 16.0)
        painter.setFont(mono_font(10, weight=QFont.Weight.Bold))
        painter.setPen(QColor(COLORS["text_primary"] if self._dry_run else COLORS["text_muted"]))
        painter.drawText(top_rect, Qt.AlignmentFlag.AlignCenter, "DRY RUN")
        painter.setPen(QColor(COLORS["text_primary"] if not self._dry_run else COLORS["text_muted"]))
        painter.drawText(bot_rect, Qt.AlignmentFlag.AlignCenter, "LIVE")

        # Recessed switch housing + ▲ / ▼ marks
        well = QRectF(rect.left() + 14.0, rect.top() + 23.0, 32.0, rect.height() - 46.0)
        painter.fillRect(well, QColor("#040404"))
        painter.setPen(QPen(QColor(COLORS["divider"]), 1.0))
        painter.drawRect(well)

        # Up / Down triangle indicators right of well
        tri_x = well.right() + 10.0
        up_y = well.top() + 12.0
        dn_y = well.bottom() - 12.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS["text_primary"] if self._dry_run else "#383838"))
        painter.drawPolygon(
            QPolygonF(
                [
                    QPointF(tri_x, up_y - 5.0),
                    QPointF(tri_x + 5.0, up_y + 3.0),
                    QPointF(tri_x - 5.0, up_y + 3.0),
                ]
            )
        )
        painter.setBrush(QColor(COLORS["text_primary"] if not self._dry_run else "#383838"))
        painter.drawPolygon(
            QPolygonF(
                [
                    QPointF(tri_x, dn_y + 5.0),
                    QPointF(tri_x + 5.0, dn_y - 3.0),
                    QPointF(tri_x - 5.0, dn_y - 3.0),
                ]
            )
        )

        # Monochrome 3D rocker paddle
        paddle = well.adjusted(3.0, 3.0, -3.0, -3.0)
        mid_y = paddle.center().y()
        if self._dry_run:
            # Tilted UP: bright top cap, shaded bottom face
            top_face = QRectF(paddle.left(), paddle.top(), paddle.width(), paddle.height() * 0.44)
            bot_face = QRectF(paddle.left(), mid_y - 2.0, paddle.width(), paddle.height() * 0.56)
            painter.fillRect(bot_face, QColor("#363636"))
            painter.fillRect(top_face, QColor("#DADADA" if self._enabled else "#7A7A7A"))
        else:
            # Tilted DOWN: shaded top face, bright bottom cap
            top_face = QRectF(paddle.left(), paddle.top(), paddle.width(), paddle.height() * 0.56)
            bot_face = QRectF(paddle.left(), mid_y + 2.0, paddle.width(), paddle.height() * 0.44)
            painter.fillRect(top_face, QColor("#363636"))
            painter.fillRect(bot_face, QColor("#DADADA" if self._enabled else "#7A7A7A"))

        painter.setPen(QPen(QColor(COLORS["border_bright"]), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(paddle)


class _MissileTriggerUnit(QWidget):
    """Hinged diagonal-striped safety cover + chamfered FIRE NEW SCAN trigger button."""

    coverToggled = Signal(bool)
    fireTriggered = Signal()
    patSetupRequested = Signal()

    def __init__(self, *, reduced_motion: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cover_open = False
        self._cover_progress = 0.0  # 0.0 = closed/safe, 1.0 = flipped open upward
        self._detent_depth = 0.0  # 0.0..1.0 press animation
        self._pulse_phase = 0.0
        self._pat_configured = False
        self._locked = False
        self._busy = False
        self._reduced_motion = bool(reduced_motion)
        self._window_minimized = False
        self._watched_window: QWidget | None = None

        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(202, 118)

        self._cover_anim = QVariantAnimation(self)
        self._cover_anim.setDuration(260)
        self._cover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._cover_anim.valueChanged.connect(self._on_cover_step)

        self._detent_anim = QVariantAnimation(self)
        self._detent_anim.setDuration(150)
        self._detent_anim.setStartValue(0.0)
        self._detent_anim.setKeyValueAt(0.45, 1.0)
        self._detent_anim.setEndValue(0.0)
        self._detent_anim.valueChanged.connect(self._on_detent_step)

        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(75)
        self._pulse_timer.timeout.connect(self._on_pulse_tick)

        self._sync_a11y()

    def _sync_a11y(self) -> None:
        if not self._pat_configured:
            state = "PAT REQUIRED"
        elif self._locked:
            state = "LOCKED CLOUD WRITER ACTIVE"
        elif self._busy:
            state = "LAUNCH ACTIVE"
        elif self._cover_open:
            state = "COVER OPEN ARMED"
        else:
            state = "COVER CLOSED SAFE"
        self.setAccessibleName(f"Missile launch safety cover and fire trigger: {state}")

    def is_cover_open(self) -> bool:
        return self._cover_open

    def cover_progress(self) -> float:
        return self._cover_progress

    def can_fire(self) -> bool:
        return self._cover_open and self._pat_configured and (not self._locked) and (not self._busy)

    def set_pat_configured(self, configured: bool) -> None:
        self._pat_configured = bool(configured)
        if not self._pat_configured and self._cover_open:
            self.set_cover_open(False, animate=False)
        self._sync_a11y()
        self._sync_pulse()
        self.update()

    def set_locked(self, locked: bool) -> None:
        self._locked = bool(locked)
        if self._locked and self._cover_open:
            self.set_cover_open(False, animate=False)
        self._sync_a11y()
        self._sync_pulse()
        self.update()

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self._sync_a11y()
        self._sync_pulse()
        self.update()

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)
        if self._reduced_motion:
            self._cover_anim.stop()
            self._detent_anim.stop()
            self._cover_progress = 1.0 if self._cover_open else 0.0
            self._detent_depth = 0.0
        self._sync_pulse()
        self.update()

    def set_window_minimized(self, minimized: bool) -> None:
        self._window_minimized = bool(minimized)
        self._sync_pulse()

    def set_cover_open(self, open_: bool, *, animate: bool = True) -> None:
        target_open = bool(open_)
        if target_open and (self._locked or not self._pat_configured):
            if not self._pat_configured:
                self.patSetupRequested.emit()
            return
        if target_open == self._cover_open and abs(self._cover_progress - (1.0 if target_open else 0.0)) < 1e-3:
            return
        self._cover_open = target_open
        target_val = 1.0 if self._cover_open else 0.0
        if not animate or self._reduced_motion or not self.isVisible():
            self._cover_anim.stop()
            self._cover_progress = target_val
            self.update()
        else:
            self._cover_anim.stop()
            self._cover_anim.setStartValue(self._cover_progress)
            self._cover_anim.setEndValue(target_val)
            self._cover_anim.start()
        self._sync_a11y()
        self._sync_pulse()
        self.coverToggled.emit(self._cover_open)

    def toggle_cover(self, *, animate: bool = True) -> bool:
        self.set_cover_open(not self._cover_open, animate=animate)
        return self._cover_open

    def try_fire(self) -> bool:
        if not self.can_fire():
            if not self._pat_configured:
                self.patSetupRequested.emit()
            return False
        if not self._reduced_motion and self.isVisible():
            self._detent_anim.stop()
            self._detent_anim.start()
        self.fireTriggered.emit()
        return True

    def _on_cover_step(self, val: object) -> None:
        self._cover_progress = float(val)
        self.update()

    def _on_detent_step(self, val: object) -> None:
        self._detent_depth = float(val)
        self.update()

    def _on_pulse_tick(self) -> None:
        self._pulse_phase = (self._pulse_phase + 0.25) % (2.0 * math.pi)
        self.update()

    def _sync_pulse(self) -> None:
        should_pulse = (
            self.isVisible()
            and self.can_fire()
            and not self._reduced_motion
            and not self._window_minimized
        )
        if should_pulse and not self._pulse_timer.isActive():
            self._pulse_timer.start()
        elif not should_pulse and self._pulse_timer.isActive():
            self._pulse_timer.stop()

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

    def eventFilter(self, watched, event) -> bool:
        if watched is self._watched_window and event.type() == QEvent.Type.WindowStateChange:
            self.set_window_minimized(bool(watched.windowState() & Qt.WindowState.WindowMinimized))
        return super().eventFilter(watched, event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._attach_window_filter()
        self._sync_pulse()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._cover_anim.stop()
        self._detent_anim.stop()
        self._sync_pulse()

    def _visor_open_rect(self) -> QRectF:
        return QRectF(14.0, 2.0, self.width() - 28.0, 34.0)

    def _chamber_rect(self) -> QRectF:
        return QRectF(6.0, 36.0, self.width() - 12.0, self.height() - 40.0)

    def _trigger_rect(self) -> QRectF:
        ch = self._chamber_rect()
        return QRectF(ch.left() + 26.0, ch.top() + 24.0, ch.width() - 52.0, ch.height() - 32.0)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position()
        if not self._pat_configured:
            self.patSetupRequested.emit()
            return
        if self._locked:
            return
        if not self._cover_open:
            if self._chamber_rect().contains(pos) or self._visor_open_rect().contains(pos):
                self.set_cover_open(True)
            return
        if self._visor_open_rect().contains(pos):
            self.set_cover_open(False)
            return
        if self._trigger_rect().contains(pos):
            self.try_fire()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_C:
            self.toggle_cover()
            event.accept()
            return
        if key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not self._pat_configured:
                self.patSetupRequested.emit()
            elif not self._cover_open:
                self.set_cover_open(True)
            else:
                self.try_fire()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        ch = self._chamber_rect()
        # Outer dark housing recess
        painter.fillRect(ch, QColor("#0E0E0E"))
        painter.setPen(QPen(QColor(COLORS["border_bright"] if self.hasFocus() else COLORS["control_border"]), 1.5 if self.hasFocus() else 1.0))
        painter.drawRect(ch)

        # Corner screws
        for sx, sy in (
            (ch.left() + 7.0, ch.top() + 7.0),
            (ch.right() - 7.0, ch.top() + 7.0),
            (ch.left() + 7.0, ch.bottom() - 7.0),
            (ch.right() - 7.0, ch.bottom() - 7.0),
        ):
            painter.setBrush(QColor("#222222"))
            painter.setPen(QPen(QColor("#585858"), 1.0))
            painter.drawEllipse(QPointF(sx, sy), 2.5, 2.5)

        # Chamber status line
        if not self._pat_configured:
            status_txt = "PAT REQUIRED // CLICK TO SET"
        elif self._locked:
            status_txt = "LOCKED // CLOUD WRITER ACTIVE"
        elif self._busy:
            status_txt = "DISPATCH // ACTIVE"
        elif self._cover_open:
            status_txt = "COVER: OPEN / ARMED"
        else:
            status_txt = "COVER: CLOSED / SAFE"
        painter.setFont(mono_font(10, weight=QFont.Weight.Bold))
        painter.setPen(QColor(COLORS["text_primary"] if self.can_fire() else COLORS["text_secondary"]))
        painter.drawText(QRectF(ch.left() + 8.0, ch.top() + 4.0, ch.width() - 16.0, 16.0), Qt.AlignmentFlag.AlignCenter, status_txt)

        # Recessed trigger well + chamfered FIRE NEW SCAN button
        trig = self._trigger_rect()
        well = trig.adjusted(-4.0, -3.0, 4.0, 3.0)
        painter.fillRect(well, QColor("#050505"))
        painter.setPen(QPen(QColor("#444444"), 1.0))
        painter.drawRect(well)

        detent_px = self._detent_depth * 2.5
        btn_rect = trig.adjusted(detent_px, detent_px, -detent_px, -detent_px)
        btn_poly = chamfer_polygon(btn_rect, 7.0)
        armed = self.can_fire()
        if armed:
            pulse_glow = 0.55 + 0.45 * math.sin(self._pulse_phase)
            glow_alpha = round(60 + 80 * pulse_glow)
            painter.setPen(QPen(QColor(245, 245, 245, glow_alpha), 3.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolygon(btn_poly)
            painter.setBrush(QColor(COLORS["silver"]))
            painter.setPen(QPen(QColor(COLORS["silver_hover"]), 1.2))
            fg_btn = QColor(COLORS["on_silver"])
        else:
            painter.setBrush(QColor("#1A1A1A"))
            painter.setPen(QPen(QColor("#484848"), 1.0))
            fg_btn = QColor(COLORS["text_disabled"])
        painter.drawPolygon(btn_poly)

        painter.setPen(fg_btn)
        painter.setFont(heading_font(13, weight=QFont.Weight.Bold))
        painter.drawText(btn_rect, Qt.AlignmentFlag.AlignCenter, "FIRE NEW SCAN")

        # Subtle pulsing chevrons flanking the armed trigger
        if armed:
            alpha = round(110 + 140 * (0.5 + 0.5 * math.sin(self._pulse_phase)))
            painter.setPen(QColor(245, 245, 245, alpha))
            painter.setFont(mono_font(12, weight=QFont.Weight.Bold))
            painter.drawText(QRectF(ch.left() + 4.0, trig.top(), 20.0, trig.height()), Qt.AlignmentFlag.AlignCenter, ">>")
            painter.drawText(QRectF(ch.right() - 24.0, trig.top(), 20.0, trig.height()), Qt.AlignmentFlag.AlignCenter, "<<")

        # Animated Hinged Diagonal-Striped Safety Cover
        # p=0.0 covers the chamber; p=1.0 flips upward into _visor_open_rect() above the hinge
        p = max(0.0, min(1.0, self._cover_progress))
        hinge_y = ch.top() + 2.0
        closed_bottom = ch.bottom() - 4.0
        open_top = 3.0

        if p < 0.5:
            # Closing phase: cover lowers from hinge_y down to closed_bottom
            frac = 1.0 - (p * 2.0)
            cur_bottom = hinge_y + (closed_bottom - hinge_y) * frac
            inset_bot = (1.0 - frac) * 8.0
            visor_poly = QPolygonF(
                [
                    QPointF(ch.left() + 4.0, hinge_y),
                    QPointF(ch.right() - 4.0, hinge_y),
                    QPointF(ch.right() - 4.0 - inset_bot, cur_bottom),
                    QPointF(ch.left() + 4.0 + inset_bot, cur_bottom),
                ]
            )
        else:
            # Opening phase: flips upward from hinge_y to open_top with perspective trapezoid
            frac = (p - 0.5) * 2.0
            cur_top = hinge_y - (hinge_y - open_top) * frac
            flare = 8.0 * frac
            visor_poly = QPolygonF(
                [
                    QPointF(ch.left() + 12.0 - flare, cur_top),
                    QPointF(ch.right() - 12.0 + flare, cur_top),
                    QPointF(ch.right() - 12.0, hinge_y),
                    QPointF(ch.left() + 12.0, hinge_y),
                ]
            )

        clip_path = QPainterPath()
        clip_path.addPolygon(visor_poly)
        painter.save()
        painter.setClipPath(clip_path)
        visor_bounds = visor_poly.boundingRect()
        draw_hazard_stripes(
            painter,
            visor_bounds,
            stripe_width=8.0,
            gap_width=8.0,
            light_color="#EAEAEA" if not self._locked else "#5A5A5A",
            dark_color="#121212",
        )
        if p < 0.25:
            plate = visor_bounds.adjusted(18.0, 18.0, -18.0, -18.0)
            painter.fillRect(plate, QColor("#080808"))
            painter.setPen(QPen(QColor(COLORS["border_bright"]), 1.0))
            painter.drawRect(plate)
            painter.setPen(QColor(COLORS["text_primary"]))
            painter.setFont(mono_font(10, weight=QFont.Weight.Bold))
            closed_msg = "LOCKED // WRITER ACTIVE" if self._locked else ("PAT REQUIRED // SETUP" if not self._pat_configured else "COVER: CLOSED / SAFE\nCLICK TO ARM")
            painter.drawText(plate, Qt.AlignmentFlag.AlignCenter, closed_msg)
        painter.restore()

        painter.setPen(QPen(QColor(COLORS["border_active"]), 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolygon(visor_poly)

        # Hinge bar at chamber top edge
        painter.fillRect(QRectF(ch.left() + 10.0, hinge_y - 2.0, ch.width() - 20.0, 4.0), QColor("#888888"))


class _StageCircuitStrip(QWidget):
    """5 horizontal circuit-connected stage boxes matching Sample 3."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._stages: list[dict[str, Any]] = [
            {"key": k, "code": code, "label": lbl, "status": "pending", "detail": ""}
            for k, code, lbl in STAGE_DEFINITIONS
        ]
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumSize(0, 88)
        self.setFixedHeight(92)
        self.setAccessibleName("Cloud scan 5-stage pipeline circuit")

    def sizeHint(self) -> QSize:
        return QSize(900, 92)

    def stages(self) -> list[dict[str, Any]]:
        return [dict(s) for s in self._stages]

    def set_stages(self, stages: list[dict[str, Any]] | None) -> None:
        if not stages:
            self._stages = [
                {"key": k, "code": code, "label": lbl, "status": "pending", "detail": ""}
                for k, code, lbl in STAGE_DEFINITIONS
            ]
        else:
            self._stages = [dict(s) for s in stages[:5]]
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(4.0, 12.0, -4.0, -12.0)
        count = max(1, len(self._stages))
        gap = max(14.0, min(26.0, rect.width() * 0.025))
        box_w = (rect.width() - gap * (count - 1)) / count
        box_h = rect.height()
        if box_w <= 20.0 or box_h <= 20.0:
            return

        boxes: list[QRectF] = [
            QRectF(rect.left() + i * (box_w + gap), rect.top(), box_w, box_h)
            for i in range(count)
        ]

        # Top & bottom circuit bus traces matching Sample 3
        trace_pen = QPen(QColor("#6E6E6E"), 1.1)
        painter.setPen(trace_pen)
        if count >= 4:
            x1 = boxes[1].center().x()
            x3 = boxes[3].center().x()
            y_top = rect.top() - 7.0
            painter.drawLine(QPointF(x1, boxes[1].top()), QPointF(x1, y_top))
            painter.drawLine(QPointF(x1, y_top), QPointF(x3, y_top))
            painter.drawLine(QPointF(x3, y_top), QPointF(x3, boxes[3].top()))
            # Arrowhead into box 3
            painter.drawLine(QPointF(x3 - 3.5, boxes[3].top() - 4.5), QPointF(x3, boxes[3].top()))
            painter.drawLine(QPointF(x3 + 3.5, boxes[3].top() - 4.5), QPointF(x3, boxes[3].top()))
        if count >= 3:
            x1 = boxes[1].center().x()
            x2 = boxes[2].center().x()
            y_bot = rect.bottom() + 7.0
            painter.drawLine(QPointF(x1, boxes[1].bottom()), QPointF(x1, y_bot))
            painter.drawLine(QPointF(x1, y_bot), QPointF(x2, y_bot))
            painter.drawLine(QPointF(x2, y_bot), QPointF(x2, boxes[2].bottom()))

        # Horizontal arrows between consecutive boxes
        arrow_pen = QPen(QColor("#9A9A9A"), 1.2)
        painter.setPen(arrow_pen)
        for i in range(count - 1):
            ax0 = boxes[i].right() + 2.0
            ax1 = boxes[i + 1].left() - 2.0
            ay = boxes[i].center().y()
            painter.drawLine(QPointF(ax0, ay), QPointF(ax1, ay))
            painter.drawLine(QPointF(ax1 - 4.5, ay - 3.5), QPointF(ax1, ay))
            painter.drawLine(QPointF(ax1 - 4.5, ay + 3.5), QPointF(ax1, ay))

        # Draw each chamfered stage box
        for box, stage in zip(boxes, self._stages):
            st = str(stage.get("status") or "pending").lower()
            code = str(stage.get("code") or "")
            label = str(stage.get("label") or "")
            detail = str(stage.get("detail") or "")
            is_active = st == "active"
            is_done = st == "completed"
            is_fail = st == "failed"

            poly = chamfer_polygon(box, 8.0)
            clip_p = QPainterPath()
            clip_p.addPolygon(poly)

            if is_active:
                for w, alpha in ((6.0, 40), (3.5, 85), (2.0, 150)):
                    painter.setPen(QPen(QColor(245, 245, 245, alpha), w))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPolygon(poly)

            fill = QColor("#EFEFEF" if is_active else ("#161616" if is_done else "#090909"))
            painter.fillPath(clip_p, fill)

            # Top diagonal hazard accent strip inside stage box
            painter.save()
            painter.setClipPath(clip_p)
            top_strip = QRectF(box.left() + box.width() * 0.42, box.top(), box.width() * 0.58, 9.0)
            draw_hazard_stripes(
                painter,
                top_strip,
                stripe_width=5.0,
                gap_width=5.0,
                light_color="#B8B8B8" if is_active else ("#585858" if is_done else "#262626"),
                dark_color="#EFEFEF" if is_active else "#0E0E0E",
            )
            if is_active:
                # Bottom precision tick notches matching Sample 3
                painter.setPen(QPen(QColor("#111111"), 1.5))
                tx = box.right() - 48.0
                while tx < box.right() - 10.0:
                    painter.drawLine(QPointF(tx, box.bottom() - 5.0), QPointF(tx, box.bottom()))
                    tx += 5.0
            painter.restore()

            border_col = (
                COLORS["silver"]
                if is_active
                else ("#9A9A9A" if is_done else ("#D4D4D4" if is_fail else COLORS["control_border"]))
            )
            painter.setPen(QPen(QColor(border_col), 2.0 if is_active else 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolygon(poly)

            code_color = QColor("#000000" if is_active else (COLORS["text_primary"] if is_done else COLORS["text_muted"]))
            text_color = QColor("#000000" if is_active else (COLORS["text_primary"] if is_done else COLORS["text_secondary"]))

            code_rect = QRectF(box.left() + 8.0, box.top() + 10.0, 26.0, box.height() - 16.0)
            painter.setFont(mono_font(11, weight=QFont.Weight.Bold))
            painter.setPen(code_color)
            painter.drawText(code_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, f"[{code}]")

            suffix = f": {detail}]" if detail else "]"
            body_rect = QRectF(code_rect.right() + 2.0, box.top() + 10.0, max(10.0, box.right() - code_rect.right() - 8.0), box.height() - 16.0)
            painter.setFont(heading_font(11, weight=QFont.Weight.Bold if is_active else QFont.Weight.DemiBold))
            painter.setPen(text_color)
            painter.drawText(
                body_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
                f"{label}{suffix}",
            )


class MissileLaunchConsole(ChamferedFrame):
    """Tactical cloud scan launch console with hinged cover, rocker switch, and 5-stage telemetry."""

    launchRequested = Signal(bool)
    patSaveRequested = Signal(str)
    patClearRequested = Signal()
    statusMessage = Signal(str)

    def __init__(
        self,
        *,
        pat_configured: bool = False,
        reduced_motion: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            "DATA SCANNING // CLOUD LAUNCH CONTROL",
            chamfer=12,
            header_strip=True,
            hazard_stripes=True,
            corner_brackets=False,
            active=False,
            header_height=30,
            parent=parent,
        )
        self._reduced_motion = bool(reduced_motion)
        self._pat_configured = bool(pat_configured)
        self._locked = False
        self._busy = False
        self._progress = 0.0
        self._run_url: str | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(8)

        # Top control deck: Elapsed Stencil Clock | Hazard Warning Badge | Missile Trigger + Rocker Switch
        top_deck = QHBoxLayout()
        top_deck.setContentsMargins(0, 0, 0, 0)
        top_deck.setSpacing(12)

        self.clock_widget = _ElapsedStencilClock(self)
        top_deck.addWidget(self.clock_widget, 3)

        mid_col = QVBoxLayout()
        mid_col.setContentsMargins(0, 0, 0, 0)
        mid_col.setSpacing(6)
        self.warning_badge = HazardBadge(
            "WARNING // LIVE CLOUD DISPATCH",
            "GITHUB ACTIONS WORKFLOW",
            show_icon=True,
            parent=self,
        )
        self.warning_badge.setMinimumWidth(0)
        self.warning_badge.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.warning_badge.setMinimumHeight(52)
        mid_col.addWidget(self.warning_badge)

        token_bar = QHBoxLayout()
        token_bar.setContentsMargins(0, 0, 0, 0)
        token_bar.setSpacing(6)
        self.pat_toggle_btn = QPushButton("PAT: NOT SET")
        self.pat_toggle_btn.setAccessibleName("Configure encrypted GitHub dispatch PAT")
        self.pat_toggle_btn.clicked.connect(self._toggle_pat_bar)
        self.run_link_btn = QPushButton("ACTIONS")
        self.run_link_btn.setAccessibleName("Open GitHub Actions workflow page")
        self.run_link_btn.clicked.connect(self._open_actions_page)
        token_bar.addWidget(self.pat_toggle_btn, 1)
        token_bar.addWidget(self.run_link_btn)
        mid_col.addLayout(token_bar)
        top_deck.addLayout(mid_col, 3)

        console_plate = QFrame(self)
        console_plate.setObjectName("launchTriggerPlate")
        console_plate.setStyleSheet(
            f"#launchTriggerPlate {{ background-color: {COLORS['surface_raised']}; "
            f"border: 1px solid {COLORS['control_border']}; }}"
        )
        plate_l = QHBoxLayout(console_plate)
        plate_l.setContentsMargins(8, 4, 8, 4)
        plate_l.setSpacing(8)

        self.trigger_unit = _MissileTriggerUnit(reduced_motion=self._reduced_motion, parent=console_plate)
        self.trigger_unit.fireTriggered.connect(self._on_trigger_fired)
        self.trigger_unit.patSetupRequested.connect(self._on_pat_needed)
        self.mode_switch = _ModeRockerSwitch(dry_run=False, parent=console_plate)
        self.mode_switch.modeChanged.connect(self._on_mode_changed)

        plate_l.addWidget(self.trigger_unit)
        plate_l.addWidget(self.mode_switch)
        top_deck.addWidget(console_plate, 0)
        root.addLayout(top_deck)

        # Collapsible Inline PAT Setup Bar (hidden by default unless user clicks cover/trigger without PAT)
        self.pat_setup_bar = QFrame(self)
        self.pat_setup_bar.setObjectName("patSetupBar")
        self.pat_setup_bar.setStyleSheet(
            f"#patSetupBar {{ background-color: {COLORS['surface_raised']}; "
            f"border: 1px solid {COLORS['border_bright']}; }}"
        )
        pat_l = QHBoxLayout(self.pat_setup_bar)
        pat_l.setContentsMargins(10, 6, 10, 6)
        pat_l.setSpacing(8)
        pat_lbl = QLabel("PAT (Actions R/W):")
        pat_lbl.setFont(mono_font(11, weight=QFont.Weight.Bold))
        self.pat_input = QLineEdit()
        self.pat_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.pat_input.setPlaceholderText("Paste fine-grained GitHub PAT (stored DPAPI encrypted)")
        self.pat_input.setAccessibleName("GitHub fine-grained PAT input")
        self.pat_save_btn = QPushButton("SAVE ENCRYPTED")
        self.pat_save_btn.setProperty("variant", "primary")
        self.pat_save_btn.clicked.connect(self._submit_pat)
        self.pat_clear_btn = QPushButton("CLEAR")
        self.pat_clear_btn.clicked.connect(self._clear_pat)
        self.pat_actions_btn = QPushButton("GITHUB ACTIONS")
        self.pat_actions_btn.clicked.connect(self._open_actions_page)
        pat_l.addWidget(pat_lbl)
        pat_l.addWidget(self.pat_input, 1)
        pat_l.addWidget(self.pat_save_btn)
        pat_l.addWidget(self.pat_clear_btn)
        pat_l.addWidget(self.pat_actions_btn)
        self.pat_setup_bar.hide()
        root.addWidget(self.pat_setup_bar)

        # Middle telemetry headline + SegmentedBar + ChevronFlowWidget
        self.progress_heading = QLabel("CLOUD LAUNCH BAY // STANDBY — 0%")
        self.progress_heading.setFont(heading_font(22, weight=QFont.Weight.Bold))
        self.progress_heading.setStyleSheet(f"color: {COLORS['text_primary']}; background: transparent;")
        root.addWidget(self.progress_heading)

        bar_row = QHBoxLayout()
        bar_row.setContentsMargins(0, 0, 0, 0)
        bar_row.setSpacing(12)
        self.progress_bar = SegmentedBar(
            segments=34,
            value=0.0,
            reduced_motion=self._reduced_motion,
            show_frame=True,
            parent=self,
        )
        self.progress_bar.setFixedHeight(28)
        self.chevron_flow = ChevronFlowWidget(
            count=6,
            active=False,
            reduced_motion=self._reduced_motion,
            parent=self,
        )
        self.chevron_flow.setFixedHeight(26)
        bar_row.addWidget(self.progress_bar, 1)
        bar_row.addWidget(self.chevron_flow)
        root.addLayout(bar_row)

        # Bottom 5-stage horizontal circuit strip
        self.stage_strip = _StageCircuitStrip(self)
        root.addWidget(self.stage_strip)

        self.set_pat_configured(self._pat_configured)
        self._sync_mode_badge()

    def is_cover_open(self) -> bool:
        return self.trigger_unit.is_cover_open()

    def set_cover_open(self, open_: bool, *, animate: bool = True) -> None:
        self.trigger_unit.set_cover_open(open_, animate=animate)

    def toggle_cover(self, *, animate: bool = True) -> bool:
        return self.trigger_unit.toggle_cover(animate=animate)

    def is_dry_run(self) -> bool:
        return self.mode_switch.is_dry_run()

    def set_dry_run(self, dry_run: bool) -> None:
        self.mode_switch.set_dry_run(dry_run, emit=False)
        self._sync_mode_badge()

    def can_fire(self) -> bool:
        return self.trigger_unit.can_fire()

    def fire_if_armed(self) -> bool:
        return self.trigger_unit.try_fire()

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)
        self.trigger_unit.set_reduced_motion(self._reduced_motion)
        self.progress_bar.set_reduced_motion(self._reduced_motion)
        self.chevron_flow.set_reduced_motion(self._reduced_motion)

    def set_elapsed_seconds(self, seconds: int) -> None:
        self.clock_widget.set_elapsed_seconds(seconds)

    def set_pat_configured(self, configured: bool) -> None:
        self._pat_configured = bool(configured)
        self.trigger_unit.set_pat_configured(self._pat_configured)
        self.pat_clear_btn.setEnabled(self._pat_configured)
        if self._pat_configured:
            self.pat_toggle_btn.setText("PAT: ARMED")
            self.pat_setup_bar.hide()
        else:
            self.pat_toggle_btn.setText("PAT: NOT SET")

    def _toggle_pat_bar(self) -> None:
        self.pat_setup_bar.setVisible(not self.pat_setup_bar.isVisible())
        if self.pat_setup_bar.isVisible():
            self.pat_input.setFocus()

    def _on_pat_needed(self) -> None:
        self.pat_setup_bar.show()
        self.pat_input.setFocus()
        self.statusMessage.emit("Configure a GitHub Actions (Read & Write) PAT to arm cloud dispatch.")

    def _submit_pat(self) -> None:
        raw = self.pat_input.text().strip()
        self.pat_input.clear()
        if not raw:
            self.statusMessage.emit("Enter a fine-grained GitHub PAT before saving.")
            return
        self.patSaveRequested.emit(raw)

    def _clear_pat(self) -> None:
        self.pat_input.clear()
        self.patClearRequested.emit()

    def _open_actions_page(self) -> None:
        target = safe_external_url(self._run_url or ACTIONS_DISPATCH_WEB_URL)
        if target:
            QDesktopServices.openUrl(QUrl(target))

    def _on_mode_changed(self, dry_run: bool) -> None:
        self._sync_mode_badge()

    def _sync_mode_badge(self) -> None:
        if self._locked:
            self.warning_badge.set_text("LOCKED // CLOUD WRITER ACTIVE", "ATTACHED TO ACTIVE RUN STREAM")
        elif self.mode_switch.is_dry_run():
            self.warning_badge.set_text("DRY RUN // NO TELEGRAM SEND", "PIPELINE VALIDATION PREVIEW")
        else:
            self.warning_badge.set_text("WARNING // LIVE CLOUD DISPATCH", "GITHUB ACTIONS WORKFLOW")

    def _on_trigger_fired(self) -> None:
        self.set_busy_dispatching(True)
        self.launchRequested.emit(self.mode_switch.is_dry_run())

    def set_busy_dispatching(self, busy: bool) -> None:
        self._busy = bool(busy)
        self.trigger_unit.set_busy(self._busy)
        self.mode_switch.set_interactive(not self._busy and not self._locked)

    def update_scan_state(self, state: dict[str, Any] | None) -> None:
        """Render live cloud scan progress, collision lock, or completion state."""
        if not state:
            return
        state_name = str(state.get("state") or "idle").lower()
        run_status = str(state.get("status") or "").lower()
        conclusion = str(state.get("conclusion") or "").lower()
        is_locked = bool(state.get("locked"))
        if state.get("html_url"):
            self._run_url = str(state["html_url"])

        if state_name == "pat_required":
            self._busy = False
            self._locked = False
            self.trigger_unit.set_busy(False)
            self.trigger_unit.set_locked(False)
            self.mode_switch.set_interactive(True)
            self.chevron_flow.set_active(False)
            self.pat_setup_bar.show()
            self.progress_heading.setText("AUTH REQUIRED // ENTER GITHUB ACTIONS PAT")
            return

        if state_name == "error":
            self._busy = False
            self.trigger_unit.set_busy(False)
            self.mode_switch.set_interactive(not self._locked)
            self.chevron_flow.set_active(False)
            err = str(state.get("error") or "Cloud dispatch error")
            self.progress_heading.setText(f"SCAN LINK NOTE // {err.upper()[:64]}")
            return

        if state.get("dry_run") is not None and state_name in ("dispatched", "running", "queued"):
            self.set_dry_run(bool(state["dry_run"]))

        self._locked = is_locked
        active = state_name in ("dispatched", "queued", "running", "locked") and run_status != "completed"
        self._busy = active
        self.trigger_unit.set_locked(is_locked)
        self.trigger_unit.set_busy(active)
        self.mode_switch.set_interactive(not active and not is_locked)
        self.chevron_flow.set_active(active)
        self.set_active(active)

        pct = float(state.get("progress") or 0.0)
        self._progress = max(0.0, min(100.0, pct))
        self.progress_bar.set_value(self._progress)

        stages = state.get("stages")
        if isinstance(stages, list) and stages:
            self.stage_strip.set_stages(stages)

        if state_name == "completed" or run_status == "completed":
            self._locked = False
            self._busy = False
            self.trigger_unit.set_locked(False)
            self.trigger_unit.set_busy(False)
            self.trigger_unit.set_cover_open(False, animate=False)
            self.mode_switch.set_interactive(True)
            self.chevron_flow.set_active(False)
            self.set_active(False)
            if conclusion == "success":
                suffix = "DRY RUN COMPLETE" if state.get("dry_run") else "SNAPSHOT SYNCED"
                self.progress_heading.setText(f"CLOUD SCAN COMPLETE // {suffix} — 100%")
            else:
                self.progress_heading.setText(f"CLOUD SCAN ENDED // {(conclusion or 'FAILED').upper()} — {int(round(self._progress))}%")
        elif is_locked:
            wf = str(state.get("workflow") or "").replace(".yml", "").upper()
            self.progress_heading.setText(f"LOCKED // CLOUD WRITER ACTIVE ({wf}) — {int(round(self._progress))}%")
        elif active:
            self.progress_heading.setText(f"SCANNING EGX UNIVERSE — {int(round(self._progress))}%")
        else:
            self.progress_heading.setText(f"CLOUD LAUNCH BAY // STANDBY — {int(round(self._progress))}%")

        self._sync_mode_badge()
