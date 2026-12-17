"""Monochrome vector icons and application icon loaders for Praecursor."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from praecursor.desktop.theme import COLORS

_ICON_PATHS: dict[str, str] = {
    "terminal": (
        '<rect x="3" y="4" width="18" height="16" rx="1.5"/>'
        '<polyline points="7 10 10.5 13 7 16"/>'
        '<line x1="12.5" y1="16" x2="17" y2="16"/>'
    ),
    "overview": (
        '<rect x="3" y="3" width="7" height="7" rx="1"/>'
        '<rect x="14" y="3" width="7" height="7" rx="1"/>'
        '<rect x="3" y="14" width="7" height="7" rx="1"/>'
        '<rect x="14" y="14" width="7" height="7" rx="1"/>'
    ),
    "candidates": (
        '<line x1="8" y1="6" x2="21" y2="6"/>'
        '<line x1="8" y1="12" x2="21" y2="12"/>'
        '<line x1="8" y1="18" x2="21" y2="18"/>'
        '<circle cx="4" cy="6" r="1"/>'
        '<circle cx="4" cy="12" r="1"/>'
        '<circle cx="4" cy="18" r="1"/>'
    ),
    "history": (
        '<circle cx="12" cy="12" r="9"/>'
        '<polyline points="12 7 12 12 15.5 14"/>'
    ),
    "research": (
        '<line x1="4" y1="19" x2="20" y2="19"/>'
        '<polyline points="5 15 9.5 10.5 13.5 13 19 6.5"/>'
        '<polyline points="15 6.5 19 6.5 19 10.5"/>'
    ),
    "news": (
        '<rect x="3" y="4" width="18" height="16" rx="1.5"/>'
        '<line x1="7" y1="9" x2="17" y2="9"/>'
        '<line x1="7" y1="13" x2="17" y2="13"/>'
        '<line x1="7" y1="17" x2="13" y2="17"/>'
    ),
    "operations": (
        '<rect x="3" y="4" width="18" height="5" rx="1"/>'
        '<rect x="3" y="11" width="18" height="5" rx="1"/>'
        '<line x1="6" y1="19" x2="18" y2="19"/>'
    ),
    "settings": (
        '<line x1="4" y1="7" x2="20" y2="7"/>'
        '<circle cx="9" cy="7" r="2" fill="{bg}"/>'
        '<line x1="4" y1="13" x2="20" y2="13"/>'
        '<circle cx="15" cy="13" r="2" fill="{bg}"/>'
        '<line x1="4" y1="19" x2="20" y2="19"/>'
        '<circle cx="10" cy="19" r="2" fill="{bg}"/>'
    ),
    "collapse": (
        '<polyline points="15 6 9 12 15 18"/>'
    ),
    "expand": (
        '<polyline points="9 6 15 12 9 18"/>'
    ),
    "refresh": (
        '<path d="M20 11a8 8 0 1 0-2.3 5.6"/>'
        '<polyline points="20 5 20 11 14 11"/>'
    ),
    "search": (
        '<circle cx="11" cy="11" r="7"/>'
        '<line x1="16.5" y1="16.5" x2="21" y2="21"/>'
    ),
    "copy": (
        '<rect x="9" y="9" width="11" height="11" rx="1.5"/>'
        '<path d="M5 15V5a1.5 1.5 0 0 1 1.5-1.5H15"/>'
    ),
    "lock": (
        '<rect x="5" y="11" width="14" height="9" rx="1.5"/>'
        '<path d="M8 11V7.5a4 4 0 0 1 8 0V11"/>'
    ),
    "external": (
        '<path d="M14 5h5v5"/>'
        '<line x1="10" y1="14" x2="19" y2="5"/>'
        '<path d="M19 14v5H5V5h5"/>'
    ),
    "export": (
        '<path d="M12 15V4"/>'
        '<polyline points="8 8 12 4 16 8"/>'
        '<path d="M5 16v3h14v-3"/>'
    ),
    "launch": (
        '<circle cx="12" cy="12" r="7"/>'
        '<circle cx="12" cy="12" r="2.5"/>'
        '<line x1="12" y1="2" x2="12" y2="6"/>'
        '<line x1="12" y1="18" x2="12" y2="22"/>'
        '<line x1="2" y1="12" x2="6" y2="12"/>'
        '<line x1="18" y1="12" x2="22" y2="12"/>'
    ),
    "hazard": (
        '<polygon points="12 3 22 20 2 20"/>'
        '<line x1="12" y1="9" x2="12" y2="14"/>'
        '<line x1="12" y1="17" x2="12.01" y2="17"/>'
    ),
}


def resource_path(filename: str) -> Path:
    """Resolve a bundled desktop resource path in source or frozen builds."""
    import sys

    candidates = [Path(__file__).resolve().parent / filename]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.insert(0, Path(meipass) / "praecursor" / "desktop" / "resources" / filename)
        candidates.append(Path(meipass) / "resources" / filename)
    env_dir = os.environ.get("PRAECURSOR_RESOURCES_DIR", "").strip()
    if env_dir:
        candidates.insert(0, Path(env_dir) / filename)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


@lru_cache(maxsize=4)
def app_icon() -> QIcon:
    """Return the multi-size native Praecursor application icon."""
    ico = resource_path("praecursor.ico")
    if ico.exists():
        icon = QIcon(str(ico))
        if not icon.isNull():
            return icon
    return nav_icon("overview", color=COLORS["text_primary"])


@lru_cache(maxsize=64)
def nav_icon(name: str, color: str = COLORS["text_secondary"], size: int = 16) -> QIcon:
    """Render a monochrome 1.5px stroke SVG icon into a crisp QIcon."""
    body = _ICON_PATHS.get(name, _ICON_PATHS["overview"]).format(bg=COLORS["navigation_background"])
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="none" stroke="{color}" stroke-width="1.65" '
        f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    icon = QIcon()
    for scale in (1, 2):
        px = QPixmap(size * scale, size * scale)
        px.fill(Qt.GlobalColor.transparent)
        px.setDevicePixelRatio(float(scale))
        painter = QPainter(px)
        renderer.render(painter, QRectF(0, 0, float(size), float(size)))
        painter.end()
        icon.addPixmap(px)
    return icon


def nav_icon_size() -> QSize:
    """Standard icon size used across controls and navigation."""
    return QSize(16, 16)


def clear_icon_caches() -> None:
    """Release cached Qt QIcon/QPixmap instances before QApplication destruction."""
    app_icon.cache_clear()
    nav_icon.cache_clear()
