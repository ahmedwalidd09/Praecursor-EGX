"""Tactical Claude -> Telda Limit Ticket Desk with animated hinged diagonal-striped safety cover."""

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
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QButtonGroup,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.theme import COLORS, build_palette, heading_font, mono_font
from praecursor.desktop.widgets.fui_primitives import HazardBadge, chamfer_polygon, draw_hazard_stripes
from praecursor.desktop.widgets.source_badge import SourceBadge

_LIVE_ACCENTS: dict[str, str] = {
    "up": "#39D98A",
    "down": "#F05454",
    "warn": "#F2C94C",
}

_EST_ROUNDTRIP_COST_PCT = 0.45
_DEFAULT_NET_TARGET_PCT = 3.50
_DEFAULT_STOP_PCT = 1.75


def _field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _finite_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


class _TicketSafetyCover(QWidget):
    """Animated hinged diagonal-striped safety cover mechanically interlocking Telda dispatch."""

    coverToggled = Signal(bool)

    def __init__(
        self,
        *,
        reduced_motion: bool = False,
        live_accents: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._cover_open = False
        self._cover_progress = 0.0  # 0.0 = closed/safe, 1.0 = flipped open/armed
        self._pulse_phase = 0.0
        self._otc_blocked = False
        self._symbol_ready = False
        self._cap_exceeded = False
        self._reduced_motion = bool(reduced_motion)
        self._live_accents = bool(live_accents)
        self._window_minimized = False
        self._watched_window: QWidget | None = None

        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumSize(0, 74)
        self.setFixedHeight(78)

        self._cover_anim = QVariantAnimation(self)
        self._cover_anim.setDuration(240)
        self._cover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._cover_anim.valueChanged.connect(self._on_cover_step)

        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(75)
        self._pulse_timer.timeout.connect(self._on_pulse_tick)

        self._sync_a11y()

    def sizeHint(self) -> QSize:
        return QSize(180, 78)

    def minimumSizeHint(self) -> QSize:
        return QSize(0, 74)

    def is_cover_open(self) -> bool:
        return self._cover_open

    def cover_progress(self) -> float:
        return self._cover_progress

    def is_armed(self) -> bool:
        return self._cover_open and (not self._otc_blocked) and self._symbol_ready and (not self._cap_exceeded)

    def is_animating(self) -> bool:
        return (
            self._cover_anim.state() == QVariantAnimation.State.Running
            or self._pulse_timer.isActive()
        )

    def set_live_accents(self, enabled: bool) -> None:
        val = bool(enabled)
        if val != self._live_accents:
            self._live_accents = val
            self.update()

    def set_guards(self, *, otc_blocked: bool, symbol_ready: bool, cap_exceeded: bool) -> None:
        self._otc_blocked = bool(otc_blocked)
        self._symbol_ready = bool(symbol_ready)
        self._cap_exceeded = bool(cap_exceeded)
        if (self._otc_blocked or not self._symbol_ready) and self._cover_open:
            self.set_cover_open(False, animate=False)
        else:
            self._sync_a11y()
            self._sync_pulse()
            self.update()
        self.setCursor(
            Qt.CursorShape.ForbiddenCursor
            if (self._otc_blocked or not self._symbol_ready)
            else Qt.CursorShape.PointingHandCursor
        )

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)
        if self._reduced_motion:
            self._cover_anim.stop()
            self._cover_progress = 1.0 if self._cover_open else 0.0
        self._sync_pulse()
        self.update()

    def set_window_minimized(self, minimized: bool) -> None:
        self._window_minimized = bool(minimized)
        if self._window_minimized:
            self._cover_anim.stop()
            self._cover_progress = 1.0 if self._cover_open else 0.0
        self._sync_pulse()

    def set_cover_open(self, open_: bool, *, animate: bool = True) -> None:
        target = bool(open_)
        if target and (self._otc_blocked or not self._symbol_ready):
            target = False
        if target == self._cover_open and abs(self._cover_progress - (1.0 if target else 0.0)) < 1e-3:
            return
        changed = target != self._cover_open
        self._cover_open = target
        target_val = 1.0 if self._cover_open else 0.0
        if not animate or self._reduced_motion or self._window_minimized or not self.isVisible():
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
        if changed:
            self.coverToggled.emit(self._cover_open)

    def toggle_cover(self, *, animate: bool = True) -> bool:
        self.set_cover_open(not self._cover_open, animate=animate)
        return self._cover_open

    def _sync_a11y(self) -> None:
        if self._otc_blocked:
            state = "OTC HARD-BLOCKED"
        elif not self._symbol_ready:
            state = "NO SECURITY LOADED"
        elif self._cover_open:
            state = "COVER OPEN ARMED"
        else:
            state = "TICKET SAFE CLOSED"
        self.setAccessibleName(f"Telda ticket safety cover interlock: {state}")

    def _on_cover_step(self, val: object) -> None:
        self._cover_progress = float(val)
        self.update()

    def _on_pulse_tick(self) -> None:
        self._pulse_phase = (self._pulse_phase + 0.24) % (2.0 * math.pi)
        self.update()

    def _sync_pulse(self) -> None:
        should_pulse = (
            self.isVisible()
            and self.is_armed()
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
        self._cover_progress = 1.0 if self._cover_open else 0.0
        self._sync_pulse()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.ParentChange:
            self._attach_window_filter()
            self._sync_pulse()

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._otc_blocked or not self._symbol_ready:
            return
        self.toggle_cover()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_C):
            if not self._otc_blocked and self._symbol_ready:
                self.toggle_cover()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        outer = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        if outer.width() < 40 or outer.height() < 36:
            return

        # Chamber recess sits in lower 68% so hinged cover flips up into top 32%
        chamber = QRectF(outer.left() + 3.0, outer.top() + 22.0, outer.width() - 6.0, outer.height() - 24.0)
        painter.fillRect(chamber, QColor("#0B0B0B"))
        focus_bd = COLORS["focus_ring"] if self.hasFocus() else COLORS["control_border"]
        painter.setPen(QPen(QColor(focus_bd), 1.5 if self.hasFocus() else 1.0))
        painter.drawRect(chamber)

        # Corner rivet screws
        for sx, sy in (
            (chamber.left() + 6.0, chamber.top() + 6.0),
            (chamber.right() - 6.0, chamber.top() + 6.0),
            (chamber.left() + 6.0, chamber.bottom() - 6.0),
            (chamber.right() - 6.0, chamber.bottom() - 6.0),
        ):
            painter.setBrush(QColor("#202020"))
            painter.setPen(QPen(QColor("#525252"), 1.0))
            painter.drawEllipse(QPointF(sx, sy), 2.0, 2.0)

        # Armed inner bay readout behind the hinged cover
        bay = chamber.adjusted(12.0, 8.0, -12.0, -8.0)
        bay_poly = chamfer_polygon(bay, 5.0)
        armed = self.is_armed()
        if armed:
            glow_alpha = round(65 + 75 * (0.5 + 0.5 * math.sin(self._pulse_phase)))
            accent_c = QColor(_LIVE_ACCENTS["up"]) if self._live_accents else QColor(245, 245, 245)
            glow_c = QColor(accent_c.red(), accent_c.green(), accent_c.blue(), glow_alpha)
            painter.setPen(QPen(glow_c, 2.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolygon(bay_poly)
            painter.setBrush(QColor("#0F241A") if self._live_accents else QColor(COLORS["silver"]))
            painter.setPen(QPen(accent_c if self._live_accents else QColor(COLORS["silver_hover"]), 1.2))
            fg_bay = accent_c if self._live_accents else QColor(COLORS["on_silver"])
            bay_txt = "COVER OPEN / ARMED"
        elif self._cover_open and self._cap_exceeded:
            warn_c = QColor(_LIVE_ACCENTS["warn"]) if self._live_accents else QColor(COLORS["text_primary"])
            painter.setBrush(QColor("#1A1A1A"))
            painter.setPen(QPen(warn_c, 1.2))
            fg_bay = warn_c
            bay_txt = "CAP EXCEEDED // DISPATCH HELD"
        else:
            painter.setBrush(QColor("#141414"))
            painter.setPen(QPen(QColor("#404040"), 1.0))
            fg_bay = QColor(COLORS["text_muted"])
            bay_txt = "INTERLOCK ENGAGED"

        painter.drawPolygon(bay_poly)
        painter.setPen(fg_bay)
        painter.setFont(heading_font(11, weight=QFont.Weight.Bold))
        painter.drawText(bay, Qt.AlignmentFlag.AlignCenter, bay_txt)

        # Animated Hinged Diagonal-Striped Safety Cover
        p = max(0.0, min(1.0, self._cover_progress))
        hinge_y = chamber.top() + 1.0
        closed_bottom = chamber.bottom() - 2.0
        open_top = outer.top() + 1.0

        if p < 0.5:
            frac = 1.0 - (p * 2.0)
            cur_bottom = hinge_y + (closed_bottom - hinge_y) * frac
            inset = (1.0 - frac) * 6.0
            visor_poly = QPolygonF(
                [
                    QPointF(chamber.left() + 3.0, hinge_y),
                    QPointF(chamber.right() - 3.0, hinge_y),
                    QPointF(chamber.right() - 3.0 - inset, cur_bottom),
                    QPointF(chamber.left() + 3.0 + inset, cur_bottom),
                ]
            )
        else:
            frac = (p - 0.5) * 2.0
            cur_top = hinge_y - (hinge_y - open_top) * frac
            flare = 6.0 * frac
            visor_poly = QPolygonF(
                [
                    QPointF(chamber.left() + 10.0 - flare, cur_top),
                    QPointF(chamber.right() - 10.0 + flare, cur_top),
                    QPointF(chamber.right() - 10.0, hinge_y),
                    QPointF(chamber.left() + 10.0, hinge_y),
                ]
            )

        clip_path = QPainterPath()
        clip_path.addPolygon(visor_poly)
        painter.save()
        painter.setClipPath(clip_path)
        bounds = visor_poly.boundingRect()
        stripe_light = (
            (_LIVE_ACCENTS["warn"] if self._live_accents else "#8C8C8C")
            if self._otc_blocked
            else "#E4E4E4"
        )
        draw_hazard_stripes(
            painter,
            bounds,
            stripe_width=7.0,
            gap_width=7.0,
            light_color=stripe_light,
            dark_color="#101010",
        )
        if p < 0.25:
            plate = bounds.adjusted(10.0, 9.0, -10.0, -9.0)
            painter.fillRect(plate, QColor("#070707"))
            painter.setPen(QPen(QColor(COLORS["border_bright"]), 1.0))
            painter.drawRect(plate)
            painter.setFont(mono_font(9, weight=QFont.Weight.Bold))
            if self._otc_blocked:
                msg = "OTC HARD-BLOCKED // LOCKED"
                painter.setPen(QColor(_LIVE_ACCENTS["warn"]) if self._live_accents else QColor(COLORS["text_primary"]))
            elif not self._symbol_ready:
                msg = "SELECT SECURITY TO ARM"
                painter.setPen(QColor(COLORS["text_muted"]))
            else:
                msg = "SAFE / CLOSED — CLICK TO ARM"
                painter.setPen(QColor(COLORS["text_primary"]))
            painter.drawText(plate, Qt.AlignmentFlag.AlignCenter, msg)
        elif p > 0.75:
            # Small label on open visor flap showing click to close
            plate = bounds.adjusted(14.0, 3.0, -14.0, -3.0)
            painter.fillRect(plate, QColor("#070707"))
            painter.setFont(mono_font(9, weight=QFont.Weight.Bold))
            painter.setPen(QColor(COLORS["text_secondary"]))
            painter.drawText(plate, Qt.AlignmentFlag.AlignCenter, "CLICK VISOR TO CLOSE")
        painter.restore()

        painter.setPen(QPen(QColor(COLORS["border_active"]), 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolygon(visor_poly)
        painter.fillRect(QRectF(chamber.left() + 8.0, hinge_y - 1.5, chamber.width() - 16.0, 3.0), QColor("#888888"))


def _mono_spin_style() -> str:
    c = COLORS
    return (
        f"QDoubleSpinBox, QSpinBox {{"
        f" background-color: {c['window_background']}; color: {c['text_primary']};"
        f" border: 1px solid {c['control_border']}; border-radius: 0px;"
        f" padding: 2px 6px; min-height: 24px;"
        f" font-family: 'Consolas', 'Courier New'; font-size: 12px;"
        f" selection-background-color: {c['silver']}; selection-color: {c['on_silver']};"
        f"}}"
        f"QDoubleSpinBox QLineEdit, QSpinBox QLineEdit {{"
        f" border: 0px; padding: 0px; margin: 0px; min-height: 0px;"
        f" background-color: transparent; color: {c['text_primary']};"
        f"}}"
        f"QDoubleSpinBox:focus, QSpinBox:focus {{ border: 1px solid {c['focus_ring']}; }}"
        f"QDoubleSpinBox:disabled, QSpinBox:disabled {{"
        f" background-color: {c['surface']}; color: {c['text_disabled']}; border-color: {c['divider']};"
        f"}}"
        f"QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{"
        f" background-color: {c['surface_raised']}; border-left: 1px solid {c['divider']}; width: 16px;"
        f"}}"
        f"QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{"
        f" background-color: {c['surface_hover']};"
        f"}}"
    )


class TeldaTicketDrawer(QFrame):
    """Tactical Claude -> Telda Limit Ticket Desk with hinged cover and Dual-Mode dispatch."""

    sendWebRequested = Signal(dict)
    sendCliRequested = Signal(dict)
    copyTicketRequested = Signal(dict)
    logShadowRequested = Signal(dict)

    def __init__(
        self,
        *,
        max_order_egp: float = 20_000.0,
        reduced_motion: bool = False,
        live_tick_accents: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("teldaTicketDrawer")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setPalette(build_palette())
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Claude to Telda limit ticket desk")

        self._symbol: str = ""
        self._isin: str = ""
        self._company: str = ""
        self._side: str = "BUY"
        self._is_t0_eligible: bool = True
        self._is_otc: bool = False
        self._max_spread_pct: float = 0.60
        self._rationale: str = ""
        self._scalp_score: float | None = None
        self._scalp_status: str = ""
        self._max_order_egp: float = max(500.0, float(max_order_egp))
        self._cli_ready: bool = False
        self._telda_detected: bool = False
        self._bridge_status_text: str = ""
        self._reduced_motion: bool = bool(reduced_motion)
        self._live_accents: bool = bool(live_tick_accents)
        self._updating_inputs: bool = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet(
            f"QScrollArea {{ background-color: {COLORS['surface']}; border: 0; }}"
            f"QScrollBar:vertical {{ width: 8px; background: {COLORS['navigation_background']}; }}"
            f"QScrollBar::handle:vertical {{ background: #3A3A3A; min-height: 24px; }}"
        )
        outer.addWidget(self.scroll)

        body = QWidget()
        body.setMinimumWidth(0)
        body.setStyleSheet(f"background-color: {COLORS['surface']}; color: {COLORS['text_primary']};")
        self._body_layout = QVBoxLayout(body)
        self._body_layout.setContentsMargins(6, 6, 8, 8)
        self._body_layout.setSpacing(7)
        self.scroll.setWidget(body)

        # 1. Security Identity & Compliance Strip
        id_box = QFrame(body)
        id_box.setMinimumWidth(0)
        id_box.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['surface_raised']}; border: 1px solid {COLORS['divider']}; }}"
        )
        id_l = QVBoxLayout(id_box)
        id_l.setContentsMargins(8, 6, 8, 6)
        id_l.setSpacing(4)

        self.symbol_label = QLabel("NO SECURITY LOADED")
        self.symbol_label.setFont(heading_font(15, weight=QFont.Weight.Bold))
        self.symbol_label.setWordWrap(True)
        self.symbol_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.symbol_label.setStyleSheet(f"color: {COLORS['text_primary']}; border: none; background: transparent;")
        id_l.addWidget(self.symbol_label)

        self.isin_label = QLabel("ISIN: —  ·  TELDA LIMIT ONLY")
        self.isin_label.setFont(mono_font(10))
        self.isin_label.setWordWrap(True)
        self.isin_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.isin_label.setStyleSheet(f"color: {COLORS['text_muted']}; border: none; background: transparent;")
        id_l.addWidget(self.isin_label)

        badge_row = QHBoxLayout()
        badge_row.setContentsMargins(0, 0, 0, 0)
        badge_row.setSpacing(6)
        self.t0_badge = SourceBadge("T+0 · LIMIT", variant="neutral", parent=id_box)
        self.t0_badge.setMaximumWidth(148)
        badge_row.addWidget(self.t0_badge)
        badge_row.addStretch(1)
        id_l.addLayout(badge_row)

        self.bridge_label = QLabel("CLAUDE WEB: READY  ·  CLI: OFFLINE")
        self.bridge_label.setFont(mono_font(10))
        self.bridge_label.setWordWrap(True)
        self.bridge_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.bridge_label.setStyleSheet(f"color: {COLORS['text_secondary']}; border: none; background: transparent;")
        id_l.addWidget(self.bridge_label)
        self._body_layout.addWidget(id_box)

        # OTC Hazard Warning Banner (visible only when is_otc=True)
        self.otc_hazard_badge = HazardBadge(
            "OTC HARD-BLOCKED",
            "EXECUTION PERMANENTLY DISABLED",
            show_icon=True,
            parent=body,
        )
        self.otc_hazard_badge.setMinimumWidth(0)
        self.otc_hazard_badge.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.otc_hazard_badge.hide()
        self._body_layout.addWidget(self.otc_hazard_badge)

        # 2. Side Toggle (Strictly BUY LIMIT / SELL LIMIT)
        side_row = QHBoxLayout()
        side_row.setContentsMargins(0, 0, 0, 0)
        side_row.setSpacing(6)
        self._side_group = QButtonGroup(self)
        self.buy_btn = QPushButton("BUY LIMIT")
        self.buy_btn.setCheckable(True)
        self.buy_btn.setChecked(True)
        self.buy_btn.setMinimumWidth(0)
        self.buy_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.buy_btn.setAccessibleName("Order side: Buy Limit")
        self.buy_btn.clicked.connect(lambda: self.set_side("BUY"))
        self.sell_btn = QPushButton("SELL LIMIT")
        self.sell_btn.setCheckable(True)
        self.sell_btn.setMinimumWidth(0)
        self.sell_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.sell_btn.setAccessibleName("Order side: Sell Limit")
        self.sell_btn.clicked.connect(lambda: self.set_side("SELL"))
        self._side_group.addButton(self.buy_btn)
        self._side_group.addButton(self.sell_btn)
        side_row.addWidget(self.buy_btn, 1)
        side_row.addWidget(self.sell_btn, 1)
        self._body_layout.addLayout(side_row)

        # 3. Parameter Inputs Grid (Limit Price, Quantity, Stop, Target +3.5% NET)
        param_frame = QFrame(body)
        param_frame.setMinimumWidth(0)
        param_frame.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['surface_raised']}; border: 1px solid {COLORS['divider']}; }}"
        )
        grid = QGridLayout(param_frame)
        grid.setContentsMargins(8, 6, 8, 8)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        spin_qss = _mono_spin_style()

        def _cap(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setFont(mono_font(9, weight=QFont.Weight.Bold))
            lbl.setWordWrap(True)
            lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            lbl.setStyleSheet(f"color: {COLORS['text_muted']}; border: none; background: transparent;")
            return lbl

        self.limit_spin = QDoubleSpinBox()
        self.limit_spin.setRange(0.0, 1_000_000.0)
        self.limit_spin.setDecimals(2)
        self.limit_spin.setSingleStep(0.05)
        self.limit_spin.setMinimumWidth(0)
        self.limit_spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.limit_spin.setStyleSheet(spin_qss)
        self.limit_spin.setAccessibleName("Limit order price in EGP")
        self.limit_spin.valueChanged.connect(self._recompute_metrics)

        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(1, 10_000_000)
        self.qty_spin.setSingleStep(10)
        self.qty_spin.setValue(100)
        self.qty_spin.setMinimumWidth(0)
        self.qty_spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.qty_spin.setStyleSheet(spin_qss)
        self.qty_spin.setAccessibleName("Order share quantity")
        self.qty_spin.valueChanged.connect(self._recompute_metrics)

        self.stop_spin = QDoubleSpinBox()
        self.stop_spin.setRange(0.0, 1_000_000.0)
        self.stop_spin.setDecimals(2)
        self.stop_spin.setSingleStep(0.05)
        self.stop_spin.setMinimumWidth(0)
        self.stop_spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.stop_spin.setStyleSheet(spin_qss)
        self.stop_spin.setAccessibleName("Stop loss price in EGP")
        self.stop_spin.valueChanged.connect(self._recompute_metrics)

        self.target_spin = QDoubleSpinBox()
        self.target_spin.setRange(0.0, 1_000_000.0)
        self.target_spin.setDecimals(2)
        self.target_spin.setSingleStep(0.05)
        self.target_spin.setMinimumWidth(0)
        self.target_spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.target_spin.setStyleSheet(spin_qss)
        self.target_spin.setAccessibleName("Target price for plus 3.5 percent net")
        self.target_spin.valueChanged.connect(self._recompute_metrics)

        grid.addWidget(_cap("LIMIT PRICE"), 0, 0)
        grid.addWidget(_cap("QUANTITY"), 0, 1)
        grid.addWidget(self.limit_spin, 1, 0)
        grid.addWidget(self.qty_spin, 1, 1)
        grid.addWidget(_cap("STOP PRICE"), 2, 0)
        grid.addWidget(_cap("TARGET (+3.5%)"), 2, 1)
        grid.addWidget(self.stop_spin, 3, 0)
        grid.addWidget(self.target_spin, 3, 1)
        self._body_layout.addWidget(param_frame)

        # 4. Live Est. EGP & Net R:R Telemetry Readout
        kpi_frame = QFrame(body)
        kpi_frame.setMinimumWidth(0)
        kpi_frame.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['window_background']}; border: 1px solid {COLORS['divider']}; }}"
        )
        kpi_grid = QGridLayout(kpi_frame)
        kpi_grid.setContentsMargins(8, 6, 8, 6)
        kpi_grid.setHorizontalSpacing(8)
        kpi_grid.setVerticalSpacing(2)
        kpi_grid.setColumnStretch(0, 1)
        kpi_grid.setColumnStretch(1, 1)

        kpi_grid.addWidget(_cap("EST. VALUE"), 0, 0)
        kpi_grid.addWidget(_cap("NET R:R"), 0, 1)

        self.est_value_label = QLabel("— EGP")
        self.est_value_label.setFont(mono_font(12, weight=QFont.Weight.Bold))
        self.est_value_label.setWordWrap(True)
        self.est_value_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.est_value_label.setStyleSheet(f"color: {COLORS['text_primary']}; border: none; background: transparent;")

        self.rr_label = QLabel("—")
        self.rr_label.setFont(mono_font(12, weight=QFont.Weight.Bold))
        self.rr_label.setWordWrap(True)
        self.rr_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.rr_label.setStyleSheet(f"color: {COLORS['text_primary']}; border: none; background: transparent;")

        kpi_grid.addWidget(self.est_value_label, 1, 0)
        kpi_grid.addWidget(self.rr_label, 1, 1)

        self.cap_warning_label = QLabel("")
        self.cap_warning_label.setFont(mono_font(10, weight=QFont.Weight.Bold))
        self.cap_warning_label.setWordWrap(True)
        self.cap_warning_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.cap_warning_label.setStyleSheet(f"color: {COLORS['text_primary']}; border: none; background: transparent;")
        self.cap_warning_label.hide()
        kpi_grid.addWidget(self.cap_warning_label, 2, 0, 1, 2)
        self._body_layout.addWidget(kpi_frame)

        # 5. Hinged Diagonal-Striped Safety Cover Interlock
        self.safety_cover = _TicketSafetyCover(
            reduced_motion=self._reduced_motion,
            live_accents=self._live_accents,
            parent=body,
        )
        self.safety_cover.coverToggled.connect(self._on_cover_toggled)
        self._body_layout.addWidget(self.safety_cover)

        # 6. Dual-Mode Dispatch Buttons (interlocked by safety cover)
        self.web_btn = QPushButton("OPEN IN CLAUDE.AI (TELDA)")
        self.web_btn.setMinimumWidth(0)
        self.web_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.web_btn.setAccessibleName("Mode A: Open Telda ticket in Claude web")
        self.web_btn.clicked.connect(self._on_web_clicked)
        self._body_layout.addWidget(self.web_btn)

        self.cli_btn = QPushButton("PIPE TO CLAUDE CLI")
        self.cli_btn.setMinimumWidth(0)
        self.cli_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.cli_btn.setAccessibleName("Mode B: Pipe Telda ticket to isolated Claude CLI")
        self.cli_btn.clicked.connect(self._on_cli_clicked)
        self._body_layout.addWidget(self.cli_btn)

        # 7. Secondary Utility Row: COPY TICKET + LOG SHADOW
        util_row = QHBoxLayout()
        util_row.setContentsMargins(0, 0, 0, 0)
        util_row.setSpacing(6)

        self.copy_btn = QPushButton("COPY TICKET")
        self.copy_btn.setMinimumWidth(0)
        self.copy_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.copy_btn.setAccessibleName("Copy structured Telda ticket brief")
        self.copy_btn.clicked.connect(self._on_copy_clicked)

        self.shadow_btn = QPushButton("LOG SHADOW")
        self.shadow_btn.setMinimumWidth(0)
        self.shadow_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.shadow_btn.setAccessibleName("Log intraday scalp shadow entry")
        self.shadow_btn.clicked.connect(self._on_shadow_clicked)

        util_row.addWidget(self.copy_btn, 1)
        util_row.addWidget(self.shadow_btn, 1)
        self._body_layout.addLayout(util_row)

        self._body_layout.addStretch(1)

        self._sync_controls()

    # -- Public API --

    def is_armed(self) -> bool:
        return self.safety_cover.is_armed()

    def is_cover_open(self) -> bool:
        return self.safety_cover.is_cover_open()

    def set_cover_open(self, open_: bool, *, animate: bool = True) -> None:
        self.safety_cover.set_cover_open(open_, animate=animate)
        self._sync_controls()

    def toggle_cover(self, *, animate: bool = True) -> bool:
        res = self.safety_cover.toggle_cover(animate=animate)
        self._sync_controls()
        return res

    def is_animating(self) -> bool:
        return self.safety_cover.is_animating()

    def can_dispatch_web(self) -> bool:
        return self.is_armed() and (not self._is_otc) and bool(self._symbol) and self._limit_valid()

    def can_dispatch_cli(self) -> bool:
        return self.can_dispatch_web() and self._cli_ready

    def set_side(self, side: str) -> None:
        norm = "SELL" if str(side or "").strip().upper() == "SELL" else "BUY"
        self._side = norm
        self.buy_btn.setChecked(norm == "BUY")
        self.sell_btn.setChecked(norm == "SELL")
        self._recompute_metrics()
        self._apply_button_styles()

    def set_max_order_egp(self, cap: float) -> None:
        val = _finite_float(cap)
        if val is not None and val > 0:
            self._max_order_egp = float(val)
            self._recompute_metrics()

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)
        self.safety_cover.set_reduced_motion(self._reduced_motion)

    def set_window_minimized(self, minimized: bool) -> None:
        self.safety_cover.set_window_minimized(bool(minimized))

    def set_live_accents(self, enabled: bool) -> None:
        val = bool(enabled)
        if val == self._live_accents:
            return
        self._live_accents = val
        self.safety_cover.set_live_accents(val)
        self._recompute_metrics()
        self._apply_button_styles()

    def set_bridge_status(self, cli_ready: bool, telda_detected: bool, status_text: str = "") -> None:
        self._cli_ready = bool(cli_ready)
        self._telda_detected = bool(telda_detected)
        self._bridge_status_text = str(status_text or "").strip()
        if self._bridge_status_text:
            self.bridge_label.setText(self._bridge_status_text.upper())
        else:
            cli_tag = "READY (TELDA)" if (self._cli_ready and self._telda_detected) else ("READY" if self._cli_ready else "OFFLINE")
            self.bridge_label.setText(f"CLAUDE WEB: READY  ·  CLI: {cli_tag}")
        self._sync_controls()

    def load_from_scalp(self, scalp_dict: dict[str, Any]) -> None:
        if not isinstance(scalp_dict, dict) and hasattr(scalp_dict, "to_dict"):
            scalp_dict = scalp_dict.to_dict()
        if not isinstance(scalp_dict, dict):
            return

        sym = str(_field(scalp_dict, "symbol", "") or "").strip().upper()
        isin = str(_field(scalp_dict, "isin", "") or "").strip().upper()
        company = str(_field(scalp_dict, "company", "") or "").strip()
        is_t0 = bool(_field(scalp_dict, "is_t0_eligible", True))
        is_otc = bool(_field(scalp_dict, "is_otc", False))

        entry = _finite_float(_field(scalp_dict, "limit_entry")) or _finite_float(_field(scalp_dict, "last_price")) or 0.0
        target = _finite_float(_field(scalp_dict, "target_price"))
        stop = _finite_float(_field(scalp_dict, "stop_price"))
        if entry > 0:
            if target is None or target <= 0:
                target = entry * (1.0 + (_DEFAULT_NET_TARGET_PCT + _EST_ROUNDTRIP_COST_PCT) / 100.0)
            if stop is None or stop <= 0:
                stop = entry * (1.0 - _DEFAULT_STOP_PCT / 100.0)

        pass_r = _field(scalp_dict, "pass_reasons", []) or []
        block_r = _field(scalp_dict, "block_reasons", []) or []
        parts = [str(x) for x in pass_r[:3]]
        if block_r:
            parts.append("FLAGS: " + ", ".join(str(x) for x in block_r[:2]))
        rationale = "; ".join(parts)

        self._scalp_score = _finite_float(_field(scalp_dict, "score"))
        self._scalp_status = str(_field(scalp_dict, "status", "") or "").upper()
        self._populate_security(
            symbol=sym,
            isin=isin,
            company=company,
            limit_price=entry,
            stop_price=stop or 0.0,
            target_price=target or 0.0,
            is_t0_eligible=is_t0,
            is_otc=is_otc,
            rationale=rationale,
        )

    def load_symbol_quote(
        self,
        symbol: str,
        isin: str,
        quote: dict[str, Any],
        *,
        is_t0_eligible: bool = True,
        is_otc: bool = False,
    ) -> None:
        sym = str(symbol or "").strip().upper()
        isin_clean = str(isin or "").strip().upper()
        px = (
            _finite_float(_field(quote, "lastTradePrice"))
            or _finite_float(_field(quote, "last_price"))
            or _finite_float(_field(quote, "closePrice"))
            or _finite_float(_field(quote, "refPrice"))
            or 0.0
        )
        stop = px * (1.0 - _DEFAULT_STOP_PCT / 100.0) if px > 0 else 0.0
        target = px * (1.0 + (_DEFAULT_NET_TARGET_PCT + _EST_ROUNDTRIP_COST_PCT) / 100.0) if px > 0 else 0.0
        self._scalp_score = None
        self._scalp_status = ""
        self._populate_security(
            symbol=sym,
            isin=isin_clean,
            company=str(_field(quote, "company", "") or ""),
            limit_price=px,
            stop_price=stop,
            target_price=target,
            is_t0_eligible=bool(is_t0_eligible),
            is_otc=bool(is_otc),
            rationale="Live quote limit setup",
        )

    def _populate_security(
        self,
        *,
        symbol: str,
        isin: str,
        company: str,
        limit_price: float,
        stop_price: float,
        target_price: float,
        is_t0_eligible: bool,
        is_otc: bool,
        rationale: str,
    ) -> None:
        prev_sym = self._symbol
        self._symbol = symbol
        self._isin = isin
        self._company = company
        self._is_t0_eligible = bool(is_t0_eligible)
        self._is_otc = bool(is_otc)
        self._rationale = rationale

        # Always re-safe safety cover when switching symbols OR loading OTC
        if self._is_otc or (symbol and symbol != prev_sym):
            self.safety_cover.set_cover_open(False, animate=False)

        dp = 4 if (0.0 < limit_price < 1.0) else 2
        step = 0.001 if dp == 4 else 0.05
        default_budget = min(self._max_order_egp * 0.4, max(1000.0, self._max_order_egp))
        default_qty = max(1, int(default_budget // limit_price)) if limit_price > 0 else 100
        if limit_price > 0 and default_qty * limit_price > self._max_order_egp:
            default_qty = max(1, int(self._max_order_egp // limit_price))

        self._updating_inputs = True
        try:
            for spin in (self.limit_spin, self.stop_spin, self.target_spin):
                spin.setDecimals(dp)
                spin.setSingleStep(step)
            self.limit_spin.setValue(max(0.0, limit_price))
            self.stop_spin.setValue(max(0.0, stop_price))
            self.target_spin.setValue(max(0.0, target_price))
            self.qty_spin.setValue(default_qty)
        finally:
            self._updating_inputs = False

        if self._symbol:
            head = f"{self._symbol}  //  {self._company}" if self._company else f"{self._symbol}  //  TELDA LIMIT DESK"
            self.symbol_label.setText(head)
            self.isin_label.setText(f"ISIN: {self._isin or '—'}  ·  TELDA LIMIT ONLY")
        else:
            self.symbol_label.setText("NO SECURITY LOADED")
            self.isin_label.setText("ISIN: —  ·  TELDA LIMIT ONLY")

        if self._is_otc:
            self.t0_badge.set_badge("OTC BLOCKED", variant="muted")
            self.otc_hazard_badge.show()
        elif self._is_t0_eligible:
            self.t0_badge.set_badge("T+0 · LIMIT", variant="silver")
            self.otc_hazard_badge.hide()
        else:
            self.t0_badge.set_badge("T+2 · LIMIT", variant="neutral")
            self.otc_hazard_badge.hide()

        self._recompute_metrics()

    def _limit_valid(self) -> bool:
        px = float(self.limit_spin.value())
        qty = int(self.qty_spin.value())
        return px > 0.0 and qty > 0 and (px * qty) <= self._max_order_egp + 1e-6

    def _compute_net_metrics(self) -> tuple[float, float | None, float | None]:
        px = float(self.limit_spin.value())
        qty = int(self.qty_spin.value())
        stop = float(self.stop_spin.value())
        target = float(self.target_spin.value())
        est_egp = px * qty

        if px <= 0:
            return est_egp, None, None
        if self._side == "BUY":
            gross_reward_pct = ((target - px) / px) * 100.0 if target > 0 else 0.0
            gross_risk_pct = ((px - stop) / px) * 100.0 if stop > 0 else 0.0
        else:
            gross_reward_pct = ((px - target) / px) * 100.0 if target > 0 else 0.0
            gross_risk_pct = ((stop - px) / px) * 100.0 if stop > 0 else 0.0

        net_reward_pct = gross_reward_pct - _EST_ROUNDTRIP_COST_PCT
        net_risk_pct = gross_risk_pct + _EST_ROUNDTRIP_COST_PCT
        net_rr = (net_reward_pct / net_risk_pct) if net_risk_pct > 1e-6 else None
        return est_egp, net_reward_pct, net_rr

    def current_ticket_payload(self) -> dict[str, Any]:
        px = float(self.limit_spin.value())
        qty = int(self.qty_spin.value())
        stop = float(self.stop_spin.value())
        target = float(self.target_spin.value())
        est_egp, net_target_pct, net_rr = self._compute_net_metrics()
        return {
            "symbol": self._symbol,
            "isin": self._isin,
            "company": self._company,
            "side": self._side,
            "order_type": "LIMIT",
            "limit_price": round(px, 4),
            "quantity": qty,
            "estimated_value_egp": round(est_egp, 2),
            "stop_price": round(stop, 4),
            "target_price": round(target, 4),
            "net_target_pct": round(net_target_pct, 2) if net_target_pct is not None else 0.0,
            "net_rr": round(net_rr, 2) if net_rr is not None else None,
            "t0_eligible": bool(self._is_t0_eligible),
            "is_otc": bool(self._is_otc),
            "max_spread_pct": float(self._max_spread_pct),
            "rationale": self._rationale,
            "broker": "Telda",
            "scalp_score": self._scalp_score,
            "scalp_status": self._scalp_status,
        }

    def _recompute_metrics(self) -> None:
        if self._updating_inputs:
            return
        est_egp, net_target_pct, net_rr = self._compute_net_metrics()
        cap_exceeded = est_egp > self._max_order_egp + 1e-6

        if est_egp > 0:
            self.est_value_label.setText(f"{est_egp:,.0f} EGP")
        else:
            self.est_value_label.setText("— EGP")

        if net_rr is not None and net_target_pct is not None:
            self.rr_label.setText(f"{net_rr:.2f}R  ({net_target_pct:+.1f}%)")
        elif net_target_pct is not None:
            self.rr_label.setText(f"—  ({net_target_pct:+.1f}%)")
        else:
            self.rr_label.setText("—")

        if cap_exceeded:
            self.cap_warning_label.setText(
                f"CAP EXCEEDED: {est_egp:,.0f} > {self._max_order_egp:,.0f} EGP"
            )
            self.cap_warning_label.show()
        else:
            self.cap_warning_label.hide()

        # Accent styling (strict monochrome when _live_accents=False)
        if self._live_accents:
            rr_col = (
                _LIVE_ACCENTS["up"]
                if (net_rr is not None and net_rr >= 1.5)
                else (_LIVE_ACCENTS["down"] if (net_rr is not None and net_rr < 1.0) else COLORS["text_primary"])
            )
            cap_col = _LIVE_ACCENTS["warn"]
        else:
            rr_col = COLORS["text_primary"]
            cap_col = COLORS["text_primary"]

        self.rr_label.setStyleSheet(f"color: {rr_col}; border: none; background: transparent;")
        self.cap_warning_label.setStyleSheet(f"color: {cap_col}; border: none; background: transparent;")

        self.safety_cover.set_guards(
            otc_blocked=self._is_otc,
            symbol_ready=bool(self._symbol) and float(self.limit_spin.value()) > 0.0,
            cap_exceeded=cap_exceeded,
        )
        self._sync_controls()

    def _on_cover_toggled(self, _is_open: bool) -> None:
        self._sync_controls()

    def _sync_controls(self) -> None:
        has_sym = bool(self._symbol)
        allow_inputs = not self._is_otc
        for w in (self.buy_btn, self.sell_btn, self.limit_spin, self.qty_spin, self.stop_spin, self.target_spin):
            w.setEnabled(allow_inputs)

        web_ok = self.can_dispatch_web()
        cli_ok = self.can_dispatch_cli()
        self.web_btn.setEnabled(web_ok)
        self.cli_btn.setEnabled(cli_ok)
        self.copy_btn.setEnabled(has_sym and (not self._is_otc))
        self.shadow_btn.setEnabled(has_sym and (not self._is_otc))
        self._apply_button_styles()

    def _apply_button_styles(self) -> None:
        c = COLORS
        # Side toggle buttons
        for btn, side in ((self.buy_btn, "BUY"), (self.sell_btn, "SELL")):
            checked = self._side == side
            if checked and self._live_accents:
                accent = _LIVE_ACCENTS["up"] if side == "BUY" else _LIVE_ACCENTS["down"]
                bg = "#0C1E15" if side == "BUY" else "#220E0E"
                fg = accent
                bd = accent
            elif checked:
                bg, fg, bd = c["silver"], c["on_silver"], c["silver"]
            else:
                bg, fg, bd = c["surface_raised"], c["text_secondary"], c["control_border"]
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
                f"min-height: 26px; padding: 2px 6px; font-family: 'Consolas', 'Courier New'; "
                f"font-size: 11px; font-weight: 700; border-radius: 0px; }}"
                f"QPushButton:disabled {{ background-color: {c['surface']}; color: {c['text_disabled']}; border-color: {c['divider']}; }}"
                f"QPushButton:focus {{ border: 2px solid {c['focus_ring']}; }}"
            )

        # Mode A (Web) button
        web_ok = self.web_btn.isEnabled()
        if web_ok:
            w_bg = c["silver"]
            w_fg = c["on_silver"]
            w_bd = _LIVE_ACCENTS["up"] if self._live_accents else c["silver"]
        else:
            w_bg, w_fg, w_bd = c["surface_raised"], c["text_disabled"], c["divider"]
        self.web_btn.setStyleSheet(
            f"QPushButton {{ background-color: {w_bg}; color: {w_fg}; border: 1px solid {w_bd}; "
            f"min-height: 32px; padding: 4px 8px; font-family: 'Bahnschrift', 'Segoe UI Semibold', 'Segoe UI'; "
            f"font-size: 12px; font-weight: 700; border-radius: 0px; }}"
            f"QPushButton:hover:enabled {{ background-color: {c['silver_hover']}; }}"
            f"QPushButton:focus {{ border: 2px solid {c['focus_ring']}; }}"
        )

        # Mode B (CLI) button
        cli_ok = self.cli_btn.isEnabled()
        if cli_ok:
            cli_bg = c["surface_hover"]
            cli_fg = _LIVE_ACCENTS["up"] if self._live_accents else c["text_primary"]
            cli_bd = _LIVE_ACCENTS["up"] if self._live_accents else c["border_active"]
        else:
            cli_bg, cli_fg, cli_bd = c["surface"], c["text_disabled"], c["divider"]
        self.cli_btn.setStyleSheet(
            f"QPushButton {{ background-color: {cli_bg}; color: {cli_fg}; border: 1px solid {cli_bd}; "
            f"min-height: 30px; padding: 3px 8px; font-family: 'Consolas', 'Courier New'; "
            f"font-size: 11px; font-weight: 700; border-radius: 0px; }}"
            f"QPushButton:hover:enabled {{ background-color: {c['surface_pressed']}; }}"
            f"QPushButton:focus {{ border: 2px solid {c['focus_ring']}; }}"
        )

        # Utility buttons (COPY / LOG SHADOW)
        util_qss = (
            f"QPushButton {{ background-color: {c['surface_raised']}; color: {c['text_primary']}; "
            f"border: 1px solid {c['control_border']}; min-height: 26px; padding: 2px 6px; "
            f"font-family: 'Consolas', 'Courier New'; font-size: 10px; font-weight: 700; border-radius: 0px; }}"
            f"QPushButton:hover:enabled {{ background-color: {c['surface_hover']}; border-color: {c['border_active']}; }}"
            f"QPushButton:disabled {{ background-color: {c['surface']}; color: {c['text_disabled']}; border-color: {c['divider']}; }}"
            f"QPushButton:focus {{ border: 2px solid {c['focus_ring']}; }}"
        )
        self.copy_btn.setStyleSheet(util_qss)
        self.shadow_btn.setStyleSheet(util_qss)

    def _on_web_clicked(self) -> None:
        if not self.can_dispatch_web():
            return
        self.sendWebRequested.emit(self.current_ticket_payload())

    def _on_cli_clicked(self) -> None:
        if not self.can_dispatch_cli():
            return
        self.sendCliRequested.emit(self.current_ticket_payload())

    def _on_copy_clicked(self) -> None:
        if not self._symbol or self._is_otc:
            return
        self.copyTicketRequested.emit(self.current_ticket_payload())

    def _on_shadow_clicked(self) -> None:
        if not self._symbol or self._is_otc:
            return
        self.logShadowRequested.emit(self.current_ticket_payload())
