"""Collapsible tactical monochrome FUI navigation rail (188px expanded, 64px compact)."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeyEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.navigation import BOTTOM_ROUTES, PRIMARY_ROUTES, ROUTES
from praecursor.desktop.resources.icons import nav_icon, nav_icon_size
from praecursor.desktop.theme import COLORS, heading_font, mono_font
from praecursor.desktop.widgets.fui_primitives import chamfer_polygon, draw_corner_brackets

_TACTICAL_NAV_CODES: dict[str, tuple[str, str]] = {
    "terminal": ("00", "TERMINAL"),
    "overview": ("01", "OVERVIEW"),
    "candidates": ("02", "CANDIDATES"),
    "history": ("03", "HISTORY"),
    "research": ("04", "RESEARCH"),
    "news": ("05", "NEWS"),
    "operations": ("06", "OPS"),
    "settings": ("07", "CONFIG"),
}


class _RailButton(QPushButton):
    """Sample 3 chamfered numbered nav tile with inverted solid-white active state & L-brackets."""

    def __init__(
        self,
        key: str,
        title: str,
        icon_name: str,
        shortcut: str,
        index_code: str,
        short_code: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.route_key = key
        self.full_title = title
        self.icon_name = icon_name
        self.shortcut_hint = shortcut
        self.index_code = index_code
        self.short_code = short_code
        self._active = False
        self._collapsed = False
        self._hovered = False
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(46)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setIconSize(nav_icon_size())
        self.setAccessibleName(title)
        self.setToolTip(f"{index_code} {short_code} — {title} ({shortcut})")
        self._apply_visual(active=False, collapsed=False)

    def _apply_visual(self, *, active: bool, collapsed: bool) -> None:
        self._active = bool(active)
        self._collapsed = bool(collapsed)
        self.setChecked(self._active)
        self.setText("")
        self.setIcon(nav_icon(self.icon_name, COLORS["on_silver"] if self._active else COLORS["text_secondary"]))
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        outer = QRectF(self.rect())
        tile_rect = outer.adjusted(3.5, 2.5, -3.5, -2.5)
        if tile_rect.width() <= 8 or tile_rect.height() <= 8:
            return

        poly = chamfer_polygon(tile_rect, 7.0)
        clip = QPainterPath()
        clip.addPolygon(poly)

        if self._active:
            bg = QColor(COLORS["silver_hover"] if self._hovered else COLORS["silver"])
            border = QColor(COLORS["silver_hover"])
            fg = QColor(COLORS["on_silver"])
            idx_fg = QColor(COLORS["on_silver"])
            border_w = 1.5
        elif self._hovered:
            bg = QColor(COLORS["surface_hover"])
            border = QColor(COLORS["border_bright"])
            fg = QColor(COLORS["text_primary"])
            idx_fg = QColor(COLORS["text_secondary"])
            border_w = 1.0
        else:
            bg = QColor(COLORS["surface_raised"])
            border = QColor("#3D3D3D")
            fg = QColor(COLORS["text_secondary"])
            idx_fg = QColor(COLORS["text_muted"])
            border_w = 1.0

        painter.fillPath(clip, bg)
        pen = QPen(border, border_w)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolygon(poly)

        if self._active:
            draw_corner_brackets(
                painter,
                outer.adjusted(1.0, 0.5, -1.0, -0.5),
                length=8.0,
                color=COLORS["border_active"],
                thickness=2.0,
            )

        if self.hasFocus():
            focus_pen = QPen(QColor(COLORS["focus_ring"]), 2.0)
            focus_pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
            painter.setPen(focus_pen)
            painter.drawRect(outer.adjusted(1.0, 1.0, -1.0, -1.0))

        icon = nav_icon(self.icon_name, COLORS["on_silver"] if self._active else (COLORS["text_primary"] if self._hovered else COLORS["text_secondary"]))
        if self._collapsed:
            pix_size = 16
            pm = icon.pixmap(pix_size, pix_size)
            ix = tile_rect.center().x() - pix_size * 0.5
            iy = tile_rect.top() + 5.0
            painter.drawPixmap(QPointF(ix, iy), pm)
            painter.setFont(mono_font(10, weight=QFont.Weight.Bold))
            painter.setPen(idx_fg)
            painter.drawText(
                QRectF(tile_rect.left(), tile_rect.bottom() - 16.0, tile_rect.width(), 14.0),
                Qt.AlignmentFlag.AlignCenter,
                self.index_code,
            )
        else:
            pm = icon.pixmap(16, 16)
            ix = tile_rect.left() + 10.0
            iy = tile_rect.center().y() - 8.0
            painter.drawPixmap(QPointF(ix, iy), pm)

            text_x = ix + 24.0
            top_rect = QRectF(text_x, tile_rect.top() + 4.0, max(10.0, tile_rect.right() - text_x - 8.0), 15.0)
            bot_rect = QRectF(text_x, tile_rect.top() + 18.0, max(10.0, tile_rect.right() - text_x - 8.0), 20.0)

            painter.setFont(mono_font(10, weight=QFont.Weight.Bold))
            painter.setPen(idx_fg)
            painter.drawText(top_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.index_code)

            painter.setFont(heading_font(12, weight=QFont.Weight.Bold))
            painter.setPen(fg)
            painter.drawText(bot_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.short_code)


class NavigationRail(QFrame):
    """Persistent left tactical navigation rail with expanded/collapsed modes and Up/Down nav."""

    routeSelected = Signal(str)
    collapseToggled = Signal(bool)

    EXPANDED_WIDTH = 196
    COLLAPSED_WIDTH = 64

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("navigationRail")
        self.setAccessibleName("Workspace navigation rail")
        self._collapsed = False
        self._active_key = "overview"
        self._buttons: dict[str, _RailButton] = {}
        self._ordered_buttons: list[_RailButton] = []

        self.setFixedWidth(self.EXPANDED_WIDTH)
        self.setStyleSheet(
            f"#navigationRail {{ background-color: {COLORS['navigation_background']}; "
            f"border-right: 1px solid {COLORS['control_border']}; }}"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 12, 8, 10)
        root.setSpacing(5)

        header = QHBoxLayout()
        header.setContentsMargins(4, 0, 0, 8)
        header.setSpacing(6)

        brand_col = QVBoxLayout()
        brand_col.setContentsMargins(0, 0, 0, 0)
        brand_col.setSpacing(1)
        self._brand_title = QLabel("PRAECURSOR")
        self._brand_title.setFont(heading_font(15, weight=QFont.Weight.Bold))
        self._brand_title.setStyleSheet(
            f"color: {COLORS['text_primary']}; background: transparent; letter-spacing: 1px;"
        )
        self._brand_sub = QLabel("EGX // HUD TERMINAL")
        self._brand_sub.setFont(mono_font(10))
        self._brand_sub.setStyleSheet(
            f"color: {COLORS['text_muted']}; background: transparent;"
        )
        brand_col.addWidget(self._brand_title)
        brand_col.addWidget(self._brand_sub)
        header.addLayout(brand_col, 1)

        self.collapse_btn = QPushButton("")
        self.collapse_btn.setFixedSize(28, 28)
        self.collapse_btn.setIconSize(nav_icon_size())
        self.collapse_btn.setToolTip("Collapse navigation rail")
        self.collapse_btn.setAccessibleName("Toggle navigation rail")
        self.collapse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.collapse_btn.clicked.connect(lambda: self.collapseToggled.emit(not self._collapsed))
        header.addWidget(self.collapse_btn)
        root.addLayout(header)

        for idx, route in enumerate(PRIMARY_ROUTES, start=0):
            code, short = _TACTICAL_NAV_CODES.get(route.route_id, (f"{idx:02d}", route.label.upper()))
            btn = _RailButton(route.route_id, route.label, route.icon_name, route.shortcut, code, short, self)
            btn.clicked.connect(lambda checked=False, k=route.route_id: self.routeSelected.emit(k))
            btn.installEventFilter(self)
            root.addWidget(btn)
            self._buttons[route.route_id] = btn
            self._ordered_buttons.append(btn)

        root.addStretch(1)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background-color: {COLORS['divider']}; border: none;")
        root.addWidget(sep)

        for route in BOTTOM_ROUTES:
            code, short = _TACTICAL_NAV_CODES.get(route.route_id, ("07", route.label.upper()))
            btn = _RailButton(route.route_id, route.label, route.icon_name, route.shortcut, code, short, self)
            btn.clicked.connect(lambda checked=False, k=route.route_id: self.routeSelected.emit(k))
            btn.installEventFilter(self)
            root.addWidget(btn)
            self._buttons[route.route_id] = btn
            self._ordered_buttons.append(btn)

        self._sync_visuals()

    def set_active_route(self, key: str) -> None:
        if key not in self._buttons:
            return
        self._active_key = key
        self._sync_visuals()

    def set_collapsed(self, collapsed: bool) -> None:
        if self._collapsed == collapsed:
            return
        self._collapsed = collapsed
        self.setFixedWidth(self.COLLAPSED_WIDTH if collapsed else self.EXPANDED_WIDTH)
        self._sync_visuals()

    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_touch_friendly(self, enabled: bool) -> None:
        height = 50 if enabled else 46
        for btn in self._ordered_buttons:
            btn.setMinimumHeight(height)

    def _sync_visuals(self) -> None:
        self._brand_title.setVisible(not self._collapsed)
        self._brand_sub.setVisible(not self._collapsed)
        self.collapse_btn.setIcon(
            nav_icon("expand" if self._collapsed else "collapse", COLORS["text_secondary"])
        )
        self.collapse_btn.setToolTip(
            "Expand navigation rail" if self._collapsed else "Collapse navigation rail"
        )
        for key, btn in self._buttons.items():
            btn._apply_visual(active=(key == self._active_key), collapsed=self._collapsed)

    def focus_active(self) -> None:
        btn = self._buttons.get(self._active_key)
        if btn:
            btn.setFocus()

    def route_titles(self) -> list[str]:
        return [r.label for r in ROUTES]

    def eventFilter(self, watched, event) -> bool:
        if isinstance(watched, _RailButton) and event.type() == QEvent.Type.KeyPress:
            key_event = event
            if isinstance(key_event, QKeyEvent):
                idx = self._ordered_buttons.index(watched)
                if key_event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Right):
                    nxt = self._ordered_buttons[(idx + 1) % len(self._ordered_buttons)]
                    nxt.setFocus()
                    return True
                if key_event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Left):
                    prv = self._ordered_buttons[(idx - 1) % len(self._ordered_buttons)]
                    prv.setFocus()
                    return True
        return super().eventFilter(watched, event)
