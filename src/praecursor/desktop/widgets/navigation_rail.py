"""Collapsible desktop navigation rail (224px expanded, 64px compact)."""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeyEvent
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
from praecursor.desktop.theme import COLORS


class _RailButton(QPushButton):
    """Single navigation button in the persistent left rail."""

    def __init__(self, key: str, title: str, icon_name: str, shortcut: str, parent=None) -> None:
        super().__init__(parent)
        self.route_key = key
        self.full_title = title
        self.icon_name = icon_name
        self.shortcut_hint = shortcut
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(38)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setIconSize(nav_icon_size())
        self.setAccessibleName(title)
        self.setToolTip(f"{title} ({shortcut})")
        self._apply_visual(active=False, collapsed=False)

    def _apply_visual(self, *, active: bool, collapsed: bool) -> None:
        self.setChecked(active)
        if collapsed:
            self.setText("")
            self.setIcon(nav_icon(self.icon_name, COLORS["on_silver"] if active else COLORS["text_secondary"]))
        else:
            self.setText(f"  {self.full_title}")
            self.setIcon(nav_icon(self.icon_name, COLORS["on_silver"] if active else COLORS["text_secondary"]))

        if active:
            self.setStyleSheet(
                f"QPushButton {{ background-color: {COLORS['silver']}; color: {COLORS['on_silver']}; "
                f"border: 1px solid {COLORS['silver']}; border-radius: 7px; "
                f"text-align: left; padding: 6px 10px; font-weight: 600; font-size: 13px; }}"
                f"QPushButton:hover {{ background-color: {COLORS['silver_hover']}; }}"
                f"QPushButton:focus {{ border: 2px solid {COLORS['focus_ring']}; }}"
            )
        else:
            self.setStyleSheet(
                f"QPushButton {{ background-color: transparent; color: {COLORS['text_secondary']}; "
                f"border: 1px solid transparent; border-radius: 7px; "
                f"text-align: left; padding: 6px 10px; font-weight: 500; font-size: 13px; }}"
                f"QPushButton:hover {{ background-color: {COLORS['surface_hover']}; color: {COLORS['text_primary']}; }}"
                f"QPushButton:pressed {{ background-color: {COLORS['surface_pressed']}; }}"
                f"QPushButton:focus {{ border: 2px solid {COLORS['focus_ring']}; }}"
            )


class NavigationRail(QFrame):
    """Persistent left navigation rail with expanded/collapsed modes and Up/Down nav."""

    routeSelected = Signal(str)
    collapseToggled = Signal(bool)

    EXPANDED_WIDTH = 224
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
            f"border-right: 1px solid {COLORS['divider']}; }}"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 14, 10, 12)
        root.setSpacing(6)

        header = QHBoxLayout()
        header.setContentsMargins(4, 0, 0, 8)
        header.setSpacing(6)

        brand_col = QVBoxLayout()
        brand_col.setContentsMargins(0, 0, 0, 0)
        brand_col.setSpacing(0)
        self._brand_title = QLabel("Praecursor")
        self._brand_title.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 15px; font-weight: 700; background: transparent;"
        )
        self._brand_sub = QLabel("EGX Market Workspace")
        self._brand_sub.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 11px; background: transparent;"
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

        for route in PRIMARY_ROUTES:
            btn = _RailButton(route.route_id, route.label, route.icon_name, route.shortcut, self)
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
            btn = _RailButton(route.route_id, route.label, route.icon_name, route.shortcut, self)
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
        height = 44 if enabled else 38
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
