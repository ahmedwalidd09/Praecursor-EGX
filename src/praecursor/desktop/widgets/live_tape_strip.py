"""Slim 32px persistent tactical live ticker, breadth, and Bloomberg-style command strip."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF, QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from praecursor.desktop.theme import COLORS, build_palette, mono_font
from praecursor.desktop.widgets.fui_primitives import draw_hazard_stripes

_LIVE_ACCENTS: dict[str, str] = {
    "up": "#39D98A",
    "down": "#F05454",
    "warn": "#F2C94C",
}


def _finite_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


class _BreadthPill(QWidget):
    """Compact ADV/DEC breadth pill with QPainter ratio micro-bar."""

    def __init__(self, *, live_accents: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._live_accents = bool(live_accents)
        self._advanced: int | None = None
        self._declined: int | None = None
        self._adv_ratio: float | None = None
        self.setFixedHeight(22)
        self.setMinimumWidth(142)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("EGX market breadth advance decline ratio")

    def sizeHint(self) -> QSize:
        return QSize(156, 22)

    def set_live_accents(self, enabled: bool) -> None:
        val = bool(enabled)
        if val != self._live_accents:
            self._live_accents = val
            self.update()

    def set_activity(self, activity: dict[str, Any] | None) -> None:
        if not activity:
            self._advanced = None
            self._declined = None
            self._adv_ratio = None
            self.setAccessibleName("EGX market breadth: unavailable")
            self.update()
            return
        adv = _finite_float(_field(activity, "advanced"))
        dec = _finite_float(_field(activity, "declined"))
        ratio = _finite_float(_field(activity, "adv_ratio"))
        self._advanced = int(round(adv)) if adv is not None else None
        self._declined = int(round(dec)) if dec is not None else None
        if ratio is None and self._advanced is not None and self._declined is not None:
            tot = self._advanced + self._declined
            ratio = (self._advanced / tot) if tot > 0 else None
        self._adv_ratio = max(0.0, min(1.0, ratio)) if ratio is not None else None
        if self._advanced is not None and self._declined is not None:
            pct = f" ({self._adv_ratio * 100:.0f}%)" if self._adv_ratio is not None else ""
            self.setAccessibleName(f"EGX breadth {self._advanced} advancing, {self._declined} declining{pct}")
        else:
            self.setAccessibleName("EGX market breadth: unavailable")
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.width() < 24 or rect.height() < 12:
            return

        painter.fillRect(rect, QColor(COLORS["surface_raised"]))
        painter.setPen(QPen(QColor(COLORS["divider"]), 1.0))
        painter.drawRect(rect)

        if self._advanced is None or self._declined is None:
            txt = "ADV/DEC —"
            ratio = None
        else:
            pct_s = f" {self._adv_ratio * 100:.0f}%" if self._adv_ratio is not None else ""
            txt = f"A/D {self._advanced}/{self._declined}{pct_s}"
            ratio = self._adv_ratio

        painter.setFont(mono_font(10, weight=QFont.Weight.Bold))
        painter.setPen(QColor(COLORS["text_primary"] if ratio is not None else COLORS["text_muted"]))
        painter.drawText(
            QRectF(rect.left() + 6.0, rect.top() + 1.0, rect.width() - 12.0, rect.height() - 6.0),
            Qt.AlignmentFlag.AlignCenter,
            txt,
        )

        # Bottom micro breadth ratio bar
        bar = QRectF(rect.left() + 5.0, rect.bottom() - 4.5, rect.width() - 10.0, 2.5)
        painter.fillRect(bar, QColor("#1D1D1D"))
        if ratio is not None:
            up_col = QColor(_LIVE_ACCENTS["up"]) if self._live_accents else QColor("#E5E5E5")
            dn_col = QColor(_LIVE_ACCENTS["down"]) if self._live_accents else QColor("#4A4A4A")
            up_w = bar.width() * ratio
            painter.fillRect(QRectF(bar.left(), bar.top(), up_w, bar.height()), up_col)
            painter.fillRect(QRectF(bar.left() + up_w, bar.top(), bar.width() - up_w, bar.height()), dn_col)


class _IndexPill(QFrame):
    """Compact mono pill displaying an EGX index value and signed percentage delta."""

    def __init__(self, code: str, *, live_accents: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._code = str(code).upper()
        self._live_accents = bool(live_accents)
        self._value: float | None = None
        self._change_pct: float | None = None
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFixedHeight(22)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['surface_raised']}; border: 1px solid {COLORS['divider']}; }}"
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(6, 0, 6, 0)
        row.setSpacing(5)

        self.code_lbl = QLabel(self._code)
        self.code_lbl.setFont(mono_font(10, weight=QFont.Weight.Bold))
        self.code_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; border: none; background: transparent;")
        row.addWidget(self.code_lbl)

        self.val_lbl = QLabel("—")
        self.val_lbl.setFont(mono_font(10, weight=QFont.Weight.Bold))
        self.val_lbl.setStyleSheet(f"color: {COLORS['text_primary']}; border: none; background: transparent;")
        row.addWidget(self.val_lbl)

        self.chg_lbl = QLabel("—")
        self.chg_lbl.setFont(mono_font(10, weight=QFont.Weight.Bold))
        self.chg_lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; border: none; background: transparent;")
        row.addWidget(self.chg_lbl)

        self.setAccessibleName(f"{self._code} index telemetry")

    def set_live_accents(self, enabled: bool) -> None:
        val = bool(enabled)
        if val != self._live_accents:
            self._live_accents = val
            self._refresh_styles()

    def set_quote(self, value: float | None, change_pct: float | None) -> None:
        self._value = value
        self._change_pct = change_pct
        if value is None:
            self.val_lbl.setText("—")
        else:
            self.val_lbl.setText(f"{value:,.0f}" if value >= 1000 else f"{value:,.2f}")
        if change_pct is None:
            self.chg_lbl.setText("—")
        else:
            self.chg_lbl.setText(f"{change_pct:+.2f}%")
        self.setAccessibleName(f"{self._code} {self.val_lbl.text()} {self.chg_lbl.text()}")
        self._refresh_styles()

    def _refresh_styles(self) -> None:
        if self._change_pct is None:
            col = COLORS["text_muted"]
        elif self._live_accents:
            if self._change_pct > 0.0001:
                col = _LIVE_ACCENTS["up"]
            elif self._change_pct < -0.0001:
                col = _LIVE_ACCENTS["down"]
            else:
                col = COLORS["text_secondary"]
        else:
            col = COLORS["text_primary"] if self._change_pct >= 0 else COLORS["text_secondary"]
        self.chg_lbl.setStyleSheet(f"color: {col}; border: none; background: transparent;")


class LiveTapeStrip(QFrame):
    """Slim 32px persistent live EGX tape, breadth, Halan link badge, and quick command input."""

    tickerSubmitted = Signal(str)
    connectHalanRequested = Signal()
    terminalRequested = Signal()

    _SECONDARY_HIDE_WIDTH = 1050

    def __init__(
        self,
        *,
        live_tick_accents: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("liveTapeStrip")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setPalette(build_palette())
        self.setFixedHeight(32)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Live EGX market tape and ticker command strip")

        self._live_accents = bool(live_tick_accents)
        self._halan_status = "OFFLINE"
        self._market_is_open: bool | None = None

        row = QHBoxLayout(self)
        row.setContentsMargins(8, 3, 22, 3)
        row.setSpacing(6)

        # 1. EGX OPEN / CLOSED badge (clicking opens 00_TERMINAL)
        self.market_btn = QPushButton("EGX CLOSED")
        self.market_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.market_btn.setFixedHeight(22)
        self.market_btn.setAccessibleName("EGX market session status — open Terminal")
        self.market_btn.setToolTip("Open 00_TERMINAL live workspace")
        self.market_btn.clicked.connect(self.terminalRequested.emit)
        row.addWidget(self.market_btn)

        # 2. Primary index pill (EGX30) + secondary index pill (EGX70, auto-hidden < 1050px)
        self.egx30_pill = _IndexPill("EGX30", live_accents=self._live_accents, parent=self)
        row.addWidget(self.egx30_pill)

        self.egx70_pill = _IndexPill("EGX70", live_accents=self._live_accents, parent=self)
        row.addWidget(self.egx70_pill)

        # 3. ADV/DEC breadth pill
        self.breadth_pill = _BreadthPill(live_accents=self._live_accents, parent=self)
        row.addWidget(self.breadth_pill)

        # 4. HALAN status button
        self.halan_btn = QPushButton("HALAN: OFFLINE")
        self.halan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.halan_btn.setFixedHeight(22)
        self.halan_btn.setAccessibleName("Halan live brokerage connection status")
        self.halan_btn.setToolTip("Connect or manage Halan live session")
        self.halan_btn.clicked.connect(self.connectHalanRequested.emit)
        row.addWidget(self.halan_btn)

        row.addStretch(1)

        # 5. Fast inline Bloomberg-style command input
        self.command_input = QLineEdit()
        self.command_input.setPlaceholderText("GO: COMI / ISIN...")
        self.command_input.setAccessibleName("Quick ticker lookup command input")
        self.command_input.setFixedHeight(22)
        self.command_input.setMinimumWidth(116)
        self.command_input.setMaximumWidth(210)
        self.command_input.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.command_input.returnPressed.connect(self._on_command_submit)
        row.addWidget(self.command_input)

        self.go_btn = QPushButton("GO")
        self.go_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.go_btn.setFixedSize(34, 22)
        self.go_btn.setAccessibleName("Load ticker in Terminal")
        self.go_btn.clicked.connect(self._on_command_submit)
        row.addWidget(self.go_btn)

        self._apply_styles()
        self._apply_responsive_visibility(self.width())

    def live_accents(self) -> bool:
        return self._live_accents

    def halan_status(self) -> str:
        return self._halan_status

    def set_live_accents(self, enabled: bool) -> None:
        val = bool(enabled)
        if val == self._live_accents:
            return
        self._live_accents = val
        self.egx30_pill.set_live_accents(val)
        self.egx70_pill.set_live_accents(val)
        self.breadth_pill.set_live_accents(val)
        self._apply_styles()
        self.update()

    def set_market_state(
        self,
        market_open: dict[str, Any] | None,
        activity: dict[str, Any] | None,
        indices: list[dict[str, Any]] | None,
        halan_status: str = "OFFLINE",
    ) -> None:
        # 1. Market open status
        if isinstance(market_open, dict) and "isOpen" in market_open:
            self._market_is_open = bool(market_open.get("isOpen"))
        elif isinstance(market_open, dict) and "is_open" in market_open:
            self._market_is_open = bool(market_open.get("is_open"))
        elif market_open is None:
            self._market_is_open = None
        else:
            self._market_is_open = bool(_field(market_open, "isOpen", _field(market_open, "is_open", False)))

        if self._market_is_open is True:
            self.market_btn.setText("EGX OPEN")
        elif self._market_is_open is False:
            self.market_btn.setText("EGX CLOSED")
        else:
            self.market_btn.setText("EGX STANDBY")

        # 2. Indices (EGX30 & EGX70)
        egx30_val: float | None = None
        egx30_chg: float | None = None
        egx70_val: float | None = None
        egx70_chg: float | None = None

        for item in indices or []:
            code = str(
                _field(item, "code")
                or _field(item, "indexCode")
                or _field(item, "symbol")
                or _field(item, "name")
                or ""
            ).upper()
            val = _finite_float(
                _field(item, "value", _field(item, "close", _field(item, "last", _field(item, "latest"))))
            )
            chg = _finite_float(
                _field(item, "change_pct", _field(item, "pct_change", _field(item, "changePct")))
            )
            if "EGX30" in code and egx30_val is None:
                egx30_val, egx30_chg = val, chg
            elif "EGX70" in code and egx70_val is None:
                egx70_val, egx70_chg = val, chg

        self.egx30_pill.set_quote(egx30_val, egx30_chg)
        self.egx70_pill.set_quote(egx70_val, egx70_chg)

        # 3. Breadth activity
        self.breadth_pill.set_activity(activity)

        # 4. Halan status normalized
        raw_st = str(halan_status or "OFFLINE").strip().upper()
        if raw_st in ("OK", "LINKED", "ONLINE", "CONNECTED"):
            self._halan_status = "LINKED"
        elif raw_st in ("BACKOFF", "RATE_LIMITED", "THROTTLED"):
            self._halan_status = "BACKOFF"
        elif raw_st in ("AUTH_REQUIRED", "AUTH", "LOGIN"):
            self._halan_status = "AUTH"
        else:
            self._halan_status = "OFFLINE"
        self.halan_btn.setText(f"HALAN: {self._halan_status}")

        self._apply_styles()
        self.update()

    def _on_command_submit(self) -> None:
        raw = self.command_input.text().strip()
        if not raw:
            self.terminalRequested.emit()
            return
        self.tickerSubmitted.emit(raw)
        self.command_input.selectAll()

    def _apply_responsive_visibility(self, width: int) -> None:
        # Auto-hide secondary index pill below 1050px so 980px compact layout never overflows
        if width <= 0:
            return
        show_secondary = width >= self._SECONDARY_HIDE_WIDTH
        self.egx70_pill.setVisible(show_secondary)
        self.breadth_pill.setVisible(width >= 760)
        self.egx30_pill.setVisible(width >= 600)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._apply_responsive_visibility(event.size().width())

    def _apply_styles(self) -> None:
        # Market button style
        if self._market_is_open is True:
            if self._live_accents:
                m_bg = "#0C1E15"
                m_fg = _LIVE_ACCENTS["up"]
                m_bd = _LIVE_ACCENTS["up"]
            else:
                m_bg = COLORS["silver"]
                m_fg = COLORS["on_silver"]
                m_bd = COLORS["silver"]
        else:
            m_bg = COLORS["surface_raised"]
            m_fg = COLORS["text_secondary"]
            m_bd = COLORS["control_border"]

        self.market_btn.setStyleSheet(
            f"QPushButton {{ background-color: {m_bg}; color: {m_fg}; border: 1px solid {m_bd}; "
            f"font-family: 'Consolas', 'Courier New'; font-size: 10px; font-weight: 700; "
            f"padding: 0px 8px; min-height: 20px; border-radius: 0px; }}"
            f"QPushButton:hover {{ border-color: {COLORS['border_active']}; }}"
            f"QPushButton:focus {{ border: 2px solid {COLORS['focus_ring']}; }}"
        )

        # Halan badge style
        if self._halan_status == "LINKED":
            if self._live_accents:
                h_bg, h_fg, h_bd = "#0C1E15", _LIVE_ACCENTS["up"], _LIVE_ACCENTS["up"]
            else:
                h_bg, h_fg, h_bd = COLORS["surface_raised"], COLORS["text_primary"], COLORS["border_bright"]
        elif self._halan_status == "BACKOFF":
            if self._live_accents:
                h_bg, h_fg, h_bd = "#1F1A0B", _LIVE_ACCENTS["warn"], _LIVE_ACCENTS["warn"]
            else:
                h_bg, h_fg, h_bd = COLORS["surface_hover"], COLORS["text_primary"], COLORS["border_active"]
        else:
            h_bg, h_fg, h_bd = COLORS["navigation_background"], COLORS["text_muted"], COLORS["divider"]

        self.halan_btn.setStyleSheet(
            f"QPushButton {{ background-color: {h_bg}; color: {h_fg}; border: 1px solid {h_bd}; "
            f"font-family: 'Consolas', 'Courier New'; font-size: 10px; font-weight: 700; "
            f"padding: 0px 8px; min-height: 20px; border-radius: 0px; }}"
            f"QPushButton:hover {{ border-color: {COLORS['border_active']}; color: {COLORS['text_primary']}; }}"
            f"QPushButton:focus {{ border: 2px solid {COLORS['focus_ring']}; }}"
        )

        self.command_input.setStyleSheet(
            f"QLineEdit {{ background-color: {COLORS['window_background']}; color: {COLORS['text_primary']}; "
            f"border: 1px solid {COLORS['control_border']}; padding: 0px 6px; min-height: 20px; "
            f"font-family: 'Consolas', 'Courier New'; font-size: 11px; border-radius: 0px; "
            f"selection-background-color: {COLORS['silver']}; selection-color: {COLORS['on_silver']}; }}"
            f"QLineEdit:focus {{ border: 1px solid {COLORS['focus_ring']}; }}"
        )
        self.go_btn.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS['silver']}; color: {COLORS['on_silver']}; "
            f"border: 1px solid {COLORS['silver']}; font-family: 'Consolas', 'Courier New'; "
            f"font-size: 10px; font-weight: 700; padding: 0px 4px; min-height: 20px; border-radius: 0px; }}"
            f"QPushButton:hover {{ background-color: {COLORS['silver_hover']}; }}"
            f"QPushButton:focus {{ border: 2px solid {COLORS['focus_ring']}; }}"
        )

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.width() <= 16 or rect.height() <= 8:
            return

        painter.fillRect(rect, QColor(COLORS["surface"]))

        # Subtle right-edge diagonal hazard ribbon matching SessionStrip
        stripe_w = 18.0
        if rect.width() > stripe_w + 48.0:
            stripe_rect = QRectF(rect.right() - stripe_w, rect.top(), stripe_w, rect.height())
            draw_hazard_stripes(painter, stripe_rect, stripe_width=4.0, gap_width=4.0)
            cut = QPolygonF(
                [
                    QPointF(stripe_rect.left() - 1.0, rect.top()),
                    QPointF(stripe_rect.left() + 7.0, rect.top()),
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
