"""Centralized monochrome design tokens, density scales, typography, and Qt styling."""
from dataclasses import dataclass
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette

COLORS = {
    "window_background": "#000000",
    "navigation_background": "#050505",
    "surface": "#070707",
    "surface_raised": "#0E0E0E",
    "surface_hover": "#1A1A1A",
    "surface_pressed": "#262626",
    "divider": "#2C2C2C",
    "control_border": "#555555",
    "text_primary": "#F5F5F5",
    "text_secondary": "#B8B8B8",
    "text_muted": "#8A8A8A",
    "text_disabled": "#5A5A5A",
    "silver": "#F5F5F5",
    "silver_hover": "#FFFFFF",
    "silver_pressed": "#CCCCCC",
    "on_silver": "#000000",
    "focus_ring": "#FFFFFF",
    "plot_background": "#E5E5E5",
    "plot_text": "#111111",
    "plot_grid": "#B8B8B8",
    "plot_secondary": "#555555",
    "panel_header_bg": "#F5F5F5",
    "panel_header_fg": "#000000",
    "border_bright": "#B8B8B8",
    "border_active": "#F5F5F5",
    "hazard_light": "#F5F5F5",
    "hazard_dark": "#070707",
    "chart_dark_bg": "#050505",
    "chart_dark_text": "#F5F5F5",
    "chart_dark_grid": "#242424",
    "chart_dark_secondary": "#9A9A9A",
}

LIVE_ACCENTS: dict[str, str] = {
    "up": "#39D98A",
    "down": "#F05454",
    "warn": "#F2C94C",
}

SPACING = (4, 8, 12, 16, 20, 24, 32)
RADII = {"control": 0, "panel": 0, "dialog": 0}


@dataclass(frozen=True)
class DensityMetrics:
    name: str
    page_padding: int
    section_gap: int
    control_gap: int
    row_height: int
    control_height: int
    cell_padding_x: int
    cell_padding_y: int


DENSITIES = {
    "compact": DensityMetrics("compact", 16, 16, 8, 34, 34, 10, 6),
    "standard": DensityMetrics("standard", 24, 24, 8, 40, 38, 12, 8),
    "comfortable": DensityMetrics("comfortable", 24, 24, 12, 46, 44, 12, 10),
}


def relative_luminance(hex_color: str) -> float:
    """Compute WCAG 2.1 relative luminance for #RRGGBB."""
    c = QColor(hex_color)
    channels = []
    for v in (c.redF(), c.greenF(), c.blueF()):
        channels.append(v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    """Return WCAG contrast ratio between two #RRGGBB hex colors."""
    l1 = relative_luminance(fg_hex)
    l2 = relative_luminance(bg_hex)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def is_windows_high_contrast() -> bool:
    """Detect whether Windows High Contrast mode is active."""
    if sys.platform == "win32":
        try:
            import ctypes

            class HIGHCONTRAST(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("dwFlags", ctypes.c_uint), ("lpszDefaultScheme", ctypes.c_wchar_p)]

            hc = HIGHCONTRAST()
            hc.cbSize = ctypes.sizeof(HIGHCONTRAST)
            if ctypes.windll.user32.SystemParametersInfoW(0x0042, hc.cbSize, ctypes.byref(hc), 0):
                return bool(hc.dwFlags & 0x00000001)
        except Exception:
            pass
    hints = QGuiApplication.styleHints() if QGuiApplication.instance() else None
    if hints is not None and hasattr(hints, "colorScheme"):
        return False
    return False


def os_reduced_motion() -> bool:
    """Detect Windows reduced animation / client-area animation preference."""
    if sys.platform == "win32":
        try:
            import ctypes
            enabled = ctypes.c_int(1)
            if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0):
                return not bool(enabled.value)
        except Exception:
            pass
    return False


def _pick_family(preferred: tuple[str, ...]) -> str:
    available = set(QFontDatabase.families()) if QGuiApplication.instance() else set()
    for name in preferred:
        if name in available:
            return name
    return preferred[-1]


def heading_font(pixel_size: int = 26, scale: float = 1.0, weight: QFont.Weight = QFont.Weight.DemiBold) -> QFont:
    family = _pick_family(("Bahnschrift", "Segoe UI Semibold", "Segoe UI"))
    font = QFont(family)
    font.setPixelSize(max(12, round(pixel_size * scale)))
    font.setWeight(weight)
    return font


def body_font(pixel_size: int = 14, scale: float = 1.0, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    family = _pick_family(("Segoe UI",))
    font = QFont(family)
    font.setPixelSize(max(12, round(pixel_size * scale)))
    font.setWeight(weight)
    return font


def mono_font(pixel_size: int = 13, scale: float = 1.0, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    family = _pick_family(("Consolas", "Courier New"))
    font = QFont(family)
    font.setPixelSize(max(11, round(pixel_size * scale)))
    font.setWeight(weight)
    return font


def build_palette() -> QPalette:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(COLORS["window_background"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(COLORS["text_primary"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(COLORS["surface"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(COLORS["surface_raised"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(COLORS["surface_raised"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(COLORS["text_primary"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(COLORS["text_primary"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(COLORS["surface_raised"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(COLORS["text_primary"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(COLORS["silver"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(COLORS["on_silver"]))
    palette.setColor(QPalette.ColorRole.Mid, QColor(COLORS["divider"]))
    palette.setColor(QPalette.ColorRole.Dark, QColor(COLORS["window_background"]))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(COLORS["text_muted"]))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(COLORS["text_disabled"]))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(COLORS["text_disabled"]))
    return palette


def build_stylesheet(density_name: str = "standard", text_scale: float = 1.0, touch_friendly: bool = False) -> str:
    d = DENSITIES.get(density_name, DENSITIES["standard"])
    ctrl_h = max(44, d.control_height) if touch_friendly else d.control_height
    fs_body = max(12, round(14 * text_scale))
    fs_table = max(12, round(13 * text_scale))
    fs_meta = max(12, round(12 * text_scale))
    fs_title = max(20, round(26 * text_scale))
    fs_section = max(15, round(18 * text_scale))
    c = COLORS
    r_ctrl, r_panel, r_dlg = RADII["control"], RADII["panel"], RADII["dialog"]
    return f"""
QMainWindow, QWidget#MainContent, QWidget#centralRoot, QDialog {{
    background-color: {c["window_background"]};
    color: {c["text_primary"]};
    font-family: "Segoe UI";
    font-size: {fs_body}px;
}}
QScrollArea, QScrollArea > QWidget > QWidget {{
    background-color: transparent;
    border: 0;
}}
QScrollBar:vertical {{
    width: 10px;
    background: {c["navigation_background"]};
    border: 0;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: #3A3A3A;
    border-radius: 0px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: {c["border_bright"]};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    height: 0px;
    background: transparent;
}}
QScrollBar:horizontal {{
    height: 10px;
    background: {c["navigation_background"]};
    border: 0;
    margin: 0;
}}
QScrollBar::handle:horizontal {{
    background: #3A3A3A;
    border-radius: 0px;
    min-width: 28px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {c["border_bright"]};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    width: 0px;
    background: transparent;
}}
QFrame#RailFrame {{
    background-color: {c["navigation_background"]};
    border-right: 1px solid {c["divider"]};
}}
QFrame#SurfaceFrame, QFrame[card="true"] {{
    background-color: {c["surface"]};
    border: 1px solid #3A3A3A;
    border-radius: {r_panel}px;
}}
QFrame#RaisedPanel {{
    background-color: {c["surface_raised"]};
    border: 1px solid {c["control_border"]};
    border-radius: {r_panel}px;
}}
QFrame#SessionStrip, QFrame#sessionStrip {{
    background-color: {c["surface"]};
    border: 1px solid {c["control_border"]};
    border-radius: {r_panel}px;
}}
QFrame#BannerFrame {{
    background-color: {c["surface_raised"]};
    border: 1px solid {c["border_bright"]};
    border-radius: {r_ctrl}px;
}}
QFrame#DividerLine {{
    background-color: {c["divider"]};
    max-height: 1px;
    min-height: 1px;
}}
QLabel#PageTitle, QLabel[role="pageTitle"] {{
    font-family: "Bahnschrift", "Segoe UI Semibold", "Segoe UI";
    font-size: {fs_title}px;
    font-weight: 700;
    color: {c["text_primary"]};
}}
QLabel#SectionTitle, QLabel[role="sectionTitle"] {{
    font-family: "Bahnschrift", "Segoe UI Semibold", "Segoe UI";
    font-size: {fs_section}px;
    font-weight: 700;
    color: {c["text_primary"]};
}}
QLabel#MetricValue, QLabel[role="kpi"] {{
    font-family: "Bahnschrift", "Segoe UI Semibold", "Segoe UI";
    font-size: {max(22, round(28 * text_scale))}px;
    font-weight: 700;
    color: {c["text_primary"]};
}}
QLabel#SecondaryText, QLabel[role="secondary"] {{
    color: {c["text_secondary"]};
    font-size: {fs_body}px;
}}
QLabel#MutedText, QLabel[role="muted"] {{
    color: {c["text_muted"]};
    font-size: {fs_meta}px;
}}
QLabel#MonoValue, QLabel[mono="true"] {{
    font-family: "Consolas", "Courier New";
    font-size: {fs_table}px;
    color: {c["text_primary"]};
}}
QLabel#SourceBadge {{
    font-family: "Consolas", "Courier New";
    font-size: {fs_meta}px;
    color: {c["text_primary"]};
    background-color: {c["surface_raised"]};
    border: 1px solid {c["control_border"]};
    border-radius: {r_ctrl}px;
    padding: 3px 8px;
}}
QPushButton, QToolButton {{
    background-color: {c["surface_raised"]};
    color: {c["text_primary"]};
    border: 1px solid {c["control_border"]};
    border-radius: {r_ctrl}px;
    min-height: {ctrl_h}px;
    padding: 4px 12px;
    font-family: "Bahnschrift", "Segoe UI Semibold", "Segoe UI";
    font-weight: 600;
    font-size: {fs_body}px;
}}
QPushButton:hover, QToolButton:hover {{
    background-color: {c["surface_hover"]};
    border-color: {c["border_active"]};
}}
QPushButton:pressed, QToolButton:pressed {{
    background-color: {c["surface_pressed"]};
}}
QPushButton:checked, QToolButton:checked {{
    background-color: {c["silver"]};
    color: {c["on_silver"]};
    border-color: {c["silver"]};
}}
QPushButton:focus, QToolButton:focus {{
    border: 2px solid {c["focus_ring"]};
}}
QPushButton:disabled, QToolButton:disabled {{
    background-color: {c["surface"]};
    color: {c["text_disabled"]};
    border-color: {c["divider"]};
}}
QPushButton#PrimaryButton, QPushButton[variant="primary"] {{
    background-color: {c["silver"]};
    color: {c["on_silver"]};
    border: 1px solid {c["silver"]};
    min-height: {max(36, ctrl_h)}px;
    padding: 4px 16px;
    font-weight: 700;
}}
QPushButton#PrimaryButton:hover, QPushButton[variant="primary"]:hover {{
    background-color: {c["silver_hover"]};
    border-color: {c["silver_hover"]};
}}
QPushButton#PrimaryButton:pressed, QPushButton[variant="primary"]:pressed {{
    background-color: {c["silver_pressed"]};
}}
QPushButton#PrimaryButton:focus, QPushButton[variant="primary"]:focus {{
    border: 2px solid {c["focus_ring"]};
}}
QPushButton#PrimaryButton:disabled, QPushButton[variant="primary"]:disabled {{
    background-color: {c["surface_raised"]};
    color: {c["text_disabled"]};
    border-color: {c["divider"]};
}}
QPushButton#NavItem {{
    background-color: transparent;
    color: {c["text_secondary"]};
    border: 1px solid transparent;
    border-radius: {r_ctrl}px;
    text-align: left;
    min-height: {max(38, ctrl_h)}px;
    padding: 6px 12px;
    font-weight: 600;
}}
QPushButton#NavItem:hover {{
    background-color: {c["surface_raised"]};
    color: {c["text_primary"]};
}}
QPushButton#NavItem:focus {{
    border: 2px solid {c["focus_ring"]};
}}
QPushButton#NavItem[active="true"] {{
    background-color: {c["silver"]};
    color: {c["on_silver"]};
    border: 1px solid {c["silver"]};
    font-weight: 700;
}}
QPushButton#NavItem[active="true"]:hover {{
    background-color: {c["silver_hover"]};
}}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextBrowser {{
    background-color: {c["surface"]};
    color: {c["text_primary"]};
    border: 1px solid {c["control_border"]};
    border-radius: {r_ctrl}px;
    min-height: {ctrl_h - 4}px;
    padding: 4px 10px;
    font-size: {fs_body}px;
    selection-background-color: {c["silver"]};
    selection-color: {c["on_silver"]};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus, QTextBrowser:focus {{
    border: 2px solid {c["focus_ring"]};
}}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    background-color: {c["surface_raised"]};
    border-left: 1px solid {c["divider"]};
    width: 18px;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover, QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
    background-color: {c["surface_hover"]};
}}
QComboBox::drop-down {{
    border: 0;
    width: 24px;
}}
QComboBox QAbstractItemView {{
    background-color: {c["surface_raised"]};
    color: {c["text_primary"]};
    border: 1px solid {c["border_bright"]};
    selection-background-color: {c["silver"]};
    selection-color: {c["on_silver"]};
}}
QTableView, QListWidget {{
    background-color: {c["surface"]};
    alternate-background-color: {c["surface_raised"]};
    color: {c["text_primary"]};
    border: 1px solid {c["divider"]};
    border-radius: {r_ctrl}px;
    gridline-color: {c["divider"]};
    font-family: "Consolas", "Courier New";
    font-size: {fs_table}px;
    selection-background-color: {c["surface_hover"]};
    selection-color: {c["text_primary"]};
    outline: 0;
}}
QTableView:focus, QListWidget:focus {{
    border: 2px solid {c["focus_ring"]};
}}
QTableView::item, QListWidget::item {{
    padding: 4px 8px;
}}
QTableView::item:selected, QListWidget::item:selected {{
    background-color: {c["surface_hover"]};
    color: {c["text_primary"]};
}}
QListView {{
    background-color: {c["surface"]};
    color: {c["text_primary"]};
    border: 1px solid {c["divider"]};
    border-radius: {r_ctrl}px;
    font-size: {fs_table}px;
    outline: 0;
}}
QListView::item {{
    padding: 8px 10px;
    border-bottom: 1px solid {c["divider"]};
}}
QListView::item:selected {{
    background-color: {c["surface_hover"]};
    color: {c["text_primary"]};
}}
QCheckBox {{
    color: {c["text_primary"]};
    spacing: 8px;
}}
QCheckBox::indicator {{
    width: 15px;
    height: 15px;
    border: 1px solid {c["control_border"]};
    border-radius: 0px;
    background-color: {c["surface"]};
}}
QCheckBox::indicator:hover {{
    border-color: {c["silver"]};
}}
QCheckBox::indicator:checked {{
    background-color: {c["silver"]};
    border-color: {c["silver"]};
}}
QHeaderView::section {{
    background-color: {c["surface_raised"]};
    color: {c["text_secondary"]};
    border: 0;
    border-bottom: 1px solid {c["divider"]};
    border-right: 1px solid {c["divider"]};
    padding: 6px 10px;
    font-family: "Consolas", "Courier New";
    font-size: {fs_meta}px;
    font-weight: 700;
}}
QTabWidget::pane {{
    border: 1px solid {c["divider"]};
    border-radius: {r_panel}px;
    background-color: {c["surface"]};
}}
QTabBar::tab {{
    background-color: {c["surface"]};
    color: {c["text_secondary"]};
    border: 1px solid {c["divider"]};
    border-bottom: 0;
    border-radius: 0px;
    padding: 8px 16px;
    margin-right: 4px;
    min-height: 24px;
    font-family: "Bahnschrift", "Segoe UI Semibold", "Segoe UI";
    font-weight: 600;
}}
QTabBar::tab:selected {{
    background-color: {c["silver"]};
    color: {c["on_silver"]};
    border-color: {c["silver"]};
    font-weight: 700;
}}
QTabBar::tab:focus {{
    border: 2px solid {c["focus_ring"]};
}}
QStatusBar {{
    background-color: {c["navigation_background"]};
    color: {c["text_secondary"]};
    border-top: 1px solid {c["divider"]};
    font-family: "Consolas", "Courier New";
    font-size: {fs_meta}px;
}}
QMenu {{
    background-color: {c["surface_raised"]};
    color: {c["text_primary"]};
    border: 1px solid {c["border_bright"]};
    border-radius: {r_ctrl}px;
    padding: 4px;
}}
QMenu::item:selected {{
    background-color: {c["surface_hover"]};
}}
QSplitter::handle {{
    background-color: {c["divider"]};
    width: 2px;
    height: 2px;
}}
QToolTip {{
    background-color: {c["surface_raised"]};
    color: {c["text_primary"]};
    border: 1px solid {c["border_bright"]};
    padding: 4px 8px;
}}
"""


def apply_theme(app, density_name: str = "standard", text_scale: float = 1.0, touch_friendly: bool = False) -> None:
    """Apply Praecursor palette and QSS, respecting Windows High Contrast when active."""
    if is_windows_high_contrast():
        app.setStyleSheet("")
        return
    app.setPalette(build_palette())
    app.setStyleSheet(build_stylesheet(density_name=density_name, text_scale=text_scale, touch_friendly=touch_friendly))
