"""Native QPainter monochrome OHLCV financial chart widget on the #E5E5E5 plot surface."""

from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.models.candidates import price_decimals
from praecursor.desktop.resources.icons import nav_icon, nav_icon_size
from praecursor.desktop.theme import COLORS


def compute_price_domain(
    bars: list[list[Any]],
    ref_levels: list[float | None],
) -> tuple[float, float]:
    """Compute a padded min/max price domain from visible OHLC bars and reference lines."""
    lows: list[float] = []
    highs: list[float] = []
    for bar in bars:
        if len(bar) >= 5:
            lo = float(bar[3])
            hi = float(bar[2])
            if math.isfinite(lo) and math.isfinite(hi):
                lows.append(lo)
                highs.append(hi)
    for lvl in ref_levels:
        if lvl is not None and not isinstance(lvl, bool) and math.isfinite(float(lvl)):
            lows.append(float(lvl))
            highs.append(float(lvl))
    if not lows or not highs:
        return 0.0, 1.0
    p_min = min(lows)
    p_max = max(highs)
    span = p_max - p_min
    if span <= 1e-6:
        pad = max(0.25, abs(p_max) * 0.02)
    else:
        pad = span * 0.08
    return p_min - pad, p_max + pad


def detect_gap_indices(bars: list[list[Any]]) -> set[int]:
    """Identify indices i > 0 where missing EGX trading sessions occurred between bars."""
    gaps: set[int] = set()
    prev_dt: date | None = None
    for idx, bar in enumerate(bars):
        try:
            cur_dt = date.fromisoformat(str(bar[0]))
        except ValueError:
            prev_dt = None
            continue
        if prev_dt is not None:
            # Count expected EGX trading days (Sun-Thu, weekdays Mon=0..Thu=3, Sun=6) strictly between
            missing = 0
            probe = prev_dt + timedelta(days=1)
            while probe < cur_dt:
                if probe.weekday() in (6, 0, 1, 2, 3):
                    missing += 1
                probe += timedelta(days=1)
            if missing >= 1:
                gaps.add(idx)
        prev_dt = cur_dt
    return gaps


class _PlotCanvas(QWidget):
    """High-contrast pale-field (#E5E5E5) native QPainter candlestick + volume canvas."""

    cursorChanged = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(250)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName("Price and volume candlestick chart")

        self._all_bars: list[list[Any]] = []
        self._window_count: int = 60
        self._pan_offset: int = 0
        self._cursor_idx: int | None = None
        self._cutoff_session: str | None = None
        self._empty_message: str = "No OHLCV history stored for this symbol."
        self._price_dp: int = 2
        self._active_levels: list[tuple[str, float, Qt.PenStyle, str]] = []
        self._shadow_levels: list[tuple[str, float, str]] = []
        self._show_shadow: bool = False
        self._drag_start_x: float | None = None
        self._drag_start_pan: int = 0

    def set_data(
        self,
        bars: list[list[Any]],
        *,
        window_count: int,
        cutoff_session: str | None,
        active_levels: list[tuple[str, float, Qt.PenStyle, str]],
        shadow_levels: list[tuple[str, float, str]],
        show_shadow: bool,
        reset_view: bool = False,
        price_dp: int = 2,
        empty_message: str = "No OHLCV history stored for this symbol.",
    ) -> None:
        self._all_bars = list(bars or [])
        self._window_count = max(5, min(120, int(window_count)))
        self._cutoff_session = cutoff_session
        self._price_dp = max(2, min(4, int(price_dp)))
        self._empty_message = empty_message
        self._active_levels = active_levels
        self._shadow_levels = shadow_levels
        self._show_shadow = show_shadow
        if reset_view:
            self._pan_offset = 0
            self._cursor_idx = len(self.visible_bars()) - 1 if self.visible_bars() else None
        else:
            max_pan = max(0, len(self._all_bars) - self._window_count)
            self._pan_offset = max(0, min(self._pan_offset, max_pan))
        self._update_a11y_description()
        self.update()

    def set_window_count(self, count: int) -> None:
        self._window_count = max(10, min(120, int(count)))
        self._pan_offset = 0
        vis = self.visible_bars()
        self._cursor_idx = len(vis) - 1 if vis else None
        self._update_a11y_description()
        self.update()

    def set_show_shadow(self, show: bool) -> None:
        self._show_shadow = bool(show)
        self.update()

    def reset_view(self) -> None:
        self._pan_offset = 0
        vis = self.visible_bars()
        self._cursor_idx = len(vis) - 1 if vis else None
        self.update()

    def visible_bars(self) -> list[list[Any]]:
        if not self._all_bars:
            return []
        end = len(self._all_bars) - self._pan_offset
        end = max(0, min(len(self._all_bars), end))
        start = max(0, end - self._window_count)
        return self._all_bars[start:end]

    def current_bar(self) -> list[Any] | None:
        vis = self.visible_bars()
        if not vis:
            return None
        if self._cursor_idx is not None and 0 <= self._cursor_idx < len(vis):
            return vis[self._cursor_idx]
        return vis[-1]

    def clear_cursor(self) -> bool:
        if self._cursor_idx is not None:
            self._cursor_idx = None
            self.update()
            self.cursorChanged.emit(-1)
            return True
        return False

    def _update_a11y_description(self) -> None:
        bar = self.current_bar()
        if not bar:
            self.setAccessibleDescription("No chart bars available for this symbol.")
            return
        self.setAccessibleDescription(
            f"Session {bar[0]}: open {bar[1]}, high {bar[2]}, low {bar[3]}, close {bar[4]}, volume {bar[5]}."
        )

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        self.render_chart(painter, self.rect(), footer_caption=None)
        painter.end()

    def render_chart(
        self,
        painter: QPainter,
        bounds,
        *,
        footer_caption: str | None = None,
    ) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bg = QColor(COLORS["plot_background"])
        ink = QColor(COLORS["plot_text"])
        grid_color = QColor(COLORS["plot_grid"])
        secondary = QColor(COLORS["plot_secondary"])
        painter.fillRect(bounds, bg)

        # Border & outer margins
        painter.setPen(QPen(QColor("#BDBDBD"), 1))
        painter.drawRect(bounds.adjusted(0, 0, -1, -1))

        footer_h = 24 if footer_caption else 0
        left_m, top_m, right_m, bottom_m = 14, 14, 96, 26 + footer_h
        plot_w = max(80, bounds.width() - left_m - right_m)
        plot_h = max(80, bounds.height() - top_m - bottom_m)
        price_h = int(plot_h * 0.74)
        vol_top = top_m + price_h + 10
        vol_h = max(24, plot_h - price_h - 10)
        price_rect = QRectF(bounds.x() + left_m, bounds.y() + top_m, plot_w, price_h)
        vol_rect = QRectF(bounds.x() + left_m, bounds.y() + vol_top, plot_w, vol_h)

        vis = self.visible_bars()
        if not vis:
            painter.setPen(ink)
            font = QFont("Segoe UI", 11)
            font.setWeight(QFont.Weight.Medium)
            painter.setFont(font)
            painter.drawText(
                bounds,
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                self._empty_message,
            )
            return

        ref_vals = [lvl[1] for lvl in self._active_levels]
        if self._show_shadow:
            ref_vals.extend(lvl[1] for lvl in self._shadow_levels)
        p_min, p_max = compute_price_domain(vis, ref_vals)

        def y_price(px: float) -> float:
            ratio = (px - p_min) / max(1e-9, p_max - p_min)
            return float(price_rect.bottom() - ratio * price_rect.height())

        # Horizontal price gridlines & right-axis labels
        grid_font = QFont("Cascadia Mono", 8)
        painter.setFont(grid_font)
        for step in range(5):
            frac = step / 4.0
            val = p_min + (p_max - p_min) * (1.0 - frac)
            gy = float(price_rect.top() + price_rect.height() * frac)
            painter.setPen(QPen(grid_color, 1))
            painter.drawLine(QPointF(price_rect.left(), gy), QPointF(price_rect.right(), gy))
            painter.setPen(secondary)
            painter.drawText(
                QRectF(price_rect.right() + 6, gy - 8, right_m - 10, 16),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"{val:.{self._price_dp}f}",
            )

        n = len(vis)
        slot_w = price_rect.width() / max(1, n)
        body_w = max(2.5, min(12.0, slot_w * 0.62))
        gaps = detect_gap_indices(vis)

        vols = [float(b[5]) for b in vis if len(b) >= 6 and math.isfinite(float(b[5]))]
        v_max = max(vols) if vols and max(vols) > 0 else 1.0

        # Missing-session vertical gap markers + optional post-cutoff verification wash
        for idx, bar in enumerate(vis):
            cx = float(price_rect.left() + (idx + 0.5) * slot_w)
            is_later = bool(self._cutoff_session and str(bar[0]) > self._cutoff_session)
            if idx in gaps:
                gap_pen = QPen(QColor("#B3B3B3"), 1, Qt.PenStyle.DotLine)
                painter.setPen(gap_pen)
                painter.drawLine(
                    QPointF(price_rect.left() + idx * slot_w, price_rect.top()),
                    QPointF(price_rect.left() + idx * slot_w, vol_rect.bottom()),
                )

            o, h, l, c, v = float(bar[1]), float(bar[2]), float(bar[3]), float(bar[4]), float(bar[5])
            candle_ink = QColor("#666666") if is_later else ink
            painter.setPen(QPen(candle_ink, 1.25))
            painter.drawLine(QPointF(cx, y_price(h)), QPointF(cx, y_price(l)))

            top_y = y_price(max(o, c))
            bot_y = y_price(min(o, c))
            box_h = max(1.5, bot_y - top_y)
            box = QRectF(cx - body_w / 2.0, top_y, body_w, box_h)
            if c >= o:
                painter.fillRect(box, bg)
                painter.setPen(QPen(candle_ink, 1.35))
                painter.drawRect(box)
            else:
                painter.fillRect(box, candle_ink)

            # Volume bar
            vh = (max(0.0, v) / v_max) * vol_rect.height()
            v_box = QRectF(cx - body_w / 2.0, vol_rect.bottom() - vh, body_w, vh)
            vol_color = QColor("#9C9C9C") if is_later else (QColor("#757575") if c >= o else QColor("#242424"))
            painter.fillRect(v_box, vol_color)

        # Horizontal Reference Lines (with right-margin label collision avoidance)
        drawn_labels: list[float] = []

        def _draw_level(label: str, price_val: float, style: Qt.PenStyle, color_hex: str, width: float = 1.4) -> None:
            if not math.isfinite(price_val):
                return
            ly = y_price(price_val)
            if ly < price_rect.top() - 4 or ly > price_rect.bottom() + 4:
                return
            pen = QPen(QColor(color_hex), width, style)
            painter.setPen(pen)
            painter.drawLine(QPointF(price_rect.left(), ly), QPointF(price_rect.right(), ly))

            # Non-colliding label tag in right margin
            label_y = ly
            for prev_y in drawn_labels:
                if abs(label_y - prev_y) < 15:
                    label_y = prev_y + 15
            drawn_labels.append(label_y)
            tag_rect = QRectF(price_rect.right() + 4, label_y - 8, right_m - 6, 16)
            painter.fillRect(tag_rect, QColor("#1A1A1A") if color_hex == "#111111" else QColor("#555555"))
            painter.setPen(QColor("#F4F4F4"))
            painter.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, f"{label} {price_val:.{self._price_dp}f}")

        for title, val, style, hex_c in self._active_levels:
            _draw_level(title, val, style, hex_c, 1.4)

        if self._show_shadow:
            for title, val, hex_c in self._shadow_levels:
                _draw_level(f"{title} (Shadow)", val, Qt.PenStyle.DashDotDotLine, hex_c, 1.1)

        # Cutoff vertical marker if outcome review bars are present
        if self._cutoff_session:
            for idx, bar in enumerate(vis):
                if str(bar[0]) > self._cutoff_session:
                    cut_x = float(price_rect.left() + idx * slot_w)
                    painter.setPen(QPen(QColor("#222222"), 1.2, Qt.PenStyle.DashLine))
                    painter.drawLine(QPointF(cut_x, price_rect.top()), QPointF(cut_x, vol_rect.bottom()))
                    painter.drawText(
                        QRectF(cut_x + 4, price_rect.top() + 2, 110, 14),
                        Qt.AlignmentFlag.AlignLeft,
                        "Later outcome bars",
                    )
                    break

        # Bottom x-axis session ticks
        painter.setPen(secondary)
        tick_indices = sorted({0, max(0, n // 2), n - 1})
        for idx in tick_indices:
            cx = float(price_rect.left() + (idx + 0.5) * slot_w)
            lbl = str(vis[idx][0])
            align = Qt.AlignmentFlag.AlignLeft if idx == 0 else (Qt.AlignmentFlag.AlignRight if idx == n - 1 else Qt.AlignmentFlag.AlignCenter)
            tx = cx - 40 if align == Qt.AlignmentFlag.AlignCenter else (price_rect.left() if idx == 0 else cx - 76)
            painter.drawText(QRectF(tx, vol_rect.bottom() + 4, 80, 16), align, lbl)

        # Crosshair cursor
        if self._cursor_idx is not None and 0 <= self._cursor_idx < n:
            cx = float(price_rect.left() + (self._cursor_idx + 0.5) * slot_w)
            painter.setPen(QPen(QColor("#111111"), 1, Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(cx, price_rect.top()), QPointF(cx, vol_rect.bottom()))

        if n < 5:
            painter.setPen(secondary)
            painter.drawText(
                QRectF(price_rect.left() + 8, price_rect.top() + 6, price_rect.width() - 16, 18),
                Qt.AlignmentFlag.AlignLeft,
                f"Limited history: only {n} session bar(s) cached.",
            )

        if footer_caption:
            painter.setPen(secondary)
            painter.drawText(
                QRectF(bounds.x() + 14, bounds.bottom() - 22, bounds.width() - 28, 18),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                footer_caption,
            )

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        vis = self.visible_bars()
        if not vis:
            return
        left_m, right_m = 14, 96
        plot_w = max(80, self.width() - left_m - right_m)
        if self._drag_start_x is not None:
            dx = event.position().x() - self._drag_start_x
            slot_w = plot_w / max(1, len(vis))
            bars_shift = int(round(dx / max(4.0, slot_w)))
            max_pan = max(0, len(self._all_bars) - self._window_count)
            self._pan_offset = max(0, min(max_pan, self._drag_start_pan + bars_shift))
            self.update()
            return

        rel_x = event.position().x() - left_m
        if 0 <= rel_x <= plot_w:
            idx = int((rel_x / plot_w) * len(vis))
            idx = max(0, min(len(vis) - 1, idx))
            if idx != self._cursor_idx:
                self._cursor_idx = idx
                self._update_a11y_description()
                self.cursorChanged.emit(idx)
                self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_x = event.position().x()
            self._drag_start_pan = self._pan_offset
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_start_x = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        self.reset_view()
        self.cursorChanged.emit(-1)
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta > 0:
            self.set_window_count(max(15, self._window_count - 10))
        elif delta < 0:
            self.set_window_count(min(120, self._window_count + 10))
        self.cursorChanged.emit(-1)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        vis = self.visible_bars()
        if not vis:
            super().keyPressEvent(event)
            return
        cur = len(vis) - 1 if self._cursor_idx is None else self._cursor_idx
        if event.key() == Qt.Key.Key_Left:
            self._cursor_idx = max(0, cur - 1)
        elif event.key() == Qt.Key.Key_Right:
            self._cursor_idx = min(len(vis) - 1, cur + 1)
        elif event.key() == Qt.Key.Key_Home:
            self._cursor_idx = 0
        elif event.key() == Qt.Key.Key_End:
            self._cursor_idx = len(vis) - 1
        elif event.key() == Qt.Key.Key_Escape:
            self.clear_cursor()
            return
        else:
            super().keyPressEvent(event)
            return
        self._update_a11y_description()
        self.cursorChanged.emit(self._cursor_idx)
        self.update()


class PriceChartWidget(QFrame):
    """Complete interactive chart instrument: toolbar, pale canvas, readout, PNG export, accessible table."""

    statusMessage = Signal(str)

    def __init__(self, *, default_bars: int = 60, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self._symbol = ""
        self._session_meta = ""
        self._policy = ""
        self._source_mode = ""
        self._currency: str | None = None
        self._target_session: str | None = None
        self._cutoff_missing = False
        self._price_dp = 2
        self._raw_bars: list[list[Any]] = []
        self._cutoff_session: str | None = None
        self._bars_window = default_bars

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        # Toolbar (two compact rows so controls never truncate in narrow splitters)
        top_row1 = QHBoxLayout()
        top_row1.setSpacing(8)
        self.header_label = QLabel("Select a candidate to inspect price history")
        self.header_label.setProperty("role", "sectionTitle")
        top_row1.addWidget(self.header_label, 1)

        self.shadow_toggle = QCheckBox("Shadow plan")
        self.shadow_toggle.setToolTip("Show experimental adaptive target/stop alongside active levels")
        self.shadow_toggle.toggled.connect(self._on_shadow_toggled)
        top_row1.addWidget(self.shadow_toggle)

        self.later_bars_toggle = QCheckBox("Outcome review")
        self.later_bars_toggle.setToolTip("Include sessions after signal date for outcome inspection")
        self.later_bars_toggle.toggled.connect(self._apply_bars_filter)
        self.later_bars_toggle.setVisible(False)
        top_row1.addWidget(self.later_bars_toggle)
        root.addLayout(top_row1)

        top_row2 = QHBoxLayout()
        top_row2.setSpacing(6)
        self._range_btns: dict[int, QPushButton] = {}
        for bars_n in (20, 60, 120):
            btn = QPushButton(f"{bars_n}D")
            btn.setCheckable(True)
            btn.setChecked(bars_n == self._bars_window)
            btn.setStyleSheet("padding: 3px 10px; min-height: 26px;")
            btn.clicked.connect(lambda _=False, n=bars_n: self._on_range_clicked(n))
            top_row2.addWidget(btn)
            self._range_btns[bars_n] = btn

        top_row2.addStretch(1)

        self.table_toggle = QPushButton("Table")
        self.table_toggle.setCheckable(True)
        self.table_toggle.setStyleSheet("padding: 3px 10px; min-height: 26px;")
        self.table_toggle.toggled.connect(self._toggle_table)
        top_row2.addWidget(self.table_toggle)

        self.reset_btn = QPushButton("Reset")
        self.reset_btn.setStyleSheet("padding: 3px 10px; min-height: 26px;")
        self.reset_btn.clicked.connect(self._on_reset_view)
        top_row2.addWidget(self.reset_btn)

        self.export_btn = QPushButton("PNG")
        self.export_btn.setIcon(nav_icon("export", COLORS["text_secondary"]))
        self.export_btn.setIconSize(nav_icon_size())
        self.export_btn.setStyleSheet("padding: 3px 10px; min-height: 26px;")
        self.export_btn.clicked.connect(self._export_png)
        top_row2.addWidget(self.export_btn)
        root.addLayout(top_row2)

        self.readout_label = QLabel("Hover or use Left/Right keys on the chart to inspect OHLCV values.")
        self.readout_label.setProperty("mono", True)
        self.readout_label.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12px;")
        root.addWidget(self.readout_label)

        self.canvas = _PlotCanvas(self)
        self.canvas.cursorChanged.connect(self._refresh_readout)
        root.addWidget(self.canvas, 1)

        self.ohlcv_table = QTableWidget(0, 6)
        self.ohlcv_table.setHorizontalHeaderLabels(["Session", "Open", "High", "Low", "Close", "Volume"])
        self.ohlcv_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.ohlcv_table.verticalHeader().setVisible(False)
        self.ohlcv_table.setMaximumHeight(160)
        self.ohlcv_table.setVisible(False)
        self.ohlcv_table.setAccessibleName("Accessible OHLCV bar table")
        root.addWidget(self.ohlcv_table)

        self._active_levels: list[tuple[str, float, Qt.PenStyle, str]] = []
        self._shadow_levels: list[tuple[str, float, str]] = []

    def set_chart_context(
        self,
        *,
        symbol: str,
        bars: list[list[Any]],
        latest_close: float | None,
        target: float | None,
        stop_loss: float | None,
        adaptive_levels: Any = None,
        cutoff_session: str | None = None,
        cutoff_missing: bool = False,
        target_session: str | None = None,
        currency: str | None = None,
        policy: str = "",
        source_mode: str = "",
    ) -> None:
        self._symbol = symbol
        self._raw_bars = list(bars or [])
        self._cutoff_session = cutoff_session
        self._cutoff_missing = bool(cutoff_missing)
        self._target_session = target_session
        self._currency = str(currency).strip() if currency else None
        self._policy = policy
        self._source_mode = source_mode
        cur_tag = self._currency or "Unknown currency"
        self.header_label.setText(f"{symbol} · OHLCV & Plan Levels ({cur_tag})" if symbol else "Select a candidate to inspect price history")

        sample_px = latest_close
        if sample_px is None and self._raw_bars:
            sample_px = self._raw_bars[-1][4]
        self._price_dp = price_decimals(sample_px)

        active: list[tuple[str, float, Qt.PenStyle, str]] = []
        if latest_close is not None and not isinstance(latest_close, bool) and math.isfinite(float(latest_close)):
            active.append(("Close", float(latest_close), Qt.PenStyle.DotLine, "#555555"))
        if target is not None and not isinstance(target, bool) and math.isfinite(float(target)):
            active.append(("Target", float(target), Qt.PenStyle.DashLine, "#111111"))
        if stop_loss is not None and not isinstance(stop_loss, bool) and math.isfinite(float(stop_loss)):
            active.append(("Stop", float(stop_loss), Qt.PenStyle.DashDotLine, "#2D2D2D"))
        self._active_levels = active

        shadows: list[tuple[str, float, str]] = []
        if isinstance(adaptive_levels, dict):
            nd = adaptive_levels.get("next_day") if isinstance(adaptive_levels.get("next_day"), dict) else adaptive_levels
            if isinstance(nd, dict):
                st = nd.get("target")
                ss = nd.get("stop_loss")
                if isinstance(st, (int, float)) and not isinstance(st, bool) and math.isfinite(float(st)):
                    shadows.append(("Target", float(st), "#6B6B6B"))
                if isinstance(ss, (int, float)) and not isinstance(ss, bool) and math.isfinite(float(ss)):
                    shadows.append(("Stop", float(ss), "#6B6B6B"))
        self._shadow_levels = shadows
        self.shadow_toggle.setEnabled(bool(shadows))

        has_later = bool(
            (cutoff_session and any(str(b[0]) > cutoff_session for b in self._raw_bars))
            or (self._cutoff_missing and self._raw_bars)
        )
        self.later_bars_toggle.setVisible(has_later)
        if not has_later:
            self.later_bars_toggle.setChecked(False)

        self._apply_bars_filter(reset_view=True)

    def _apply_bars_filter(self, _checked: bool = False, *, reset_view: bool = False) -> None:
        bars = self._raw_bars
        empty_msg = "No OHLCV history stored for this symbol."
        if self._cutoff_missing and not self.later_bars_toggle.isChecked():
            bars = []
            empty_msg = (
                "Decision-time cutoff session unavailable in saved historical record. "
                "Enable 'Outcome review' to inspect stored bars with later-evidence labeling."
            )
        elif self._cutoff_session and not self.later_bars_toggle.isChecked():
            bars = [b for b in bars if str(b[0]) <= self._cutoff_session]
            if not bars and self._raw_bars:
                empty_msg = f"No decision-time bars on or before {self._cutoff_session} cached."
        self.canvas.set_data(
            bars,
            window_count=self._bars_window,
            cutoff_session=self._cutoff_session if self.later_bars_toggle.isChecked() else None,
            active_levels=self._active_levels,
            shadow_levels=self._shadow_levels,
            show_shadow=self.shadow_toggle.isChecked(),
            reset_view=reset_view,
            price_dp=self._price_dp,
            empty_message=empty_msg,
        )
        self._populate_accessible_table(self.canvas.visible_bars())
        self._refresh_readout(-1)

    def _on_range_clicked(self, count: int) -> None:
        self._bars_window = count
        for n, btn in self._range_btns.items():
            btn.setChecked(n == count)
        self.canvas.set_window_count(count)
        self._populate_accessible_table(self.canvas.visible_bars())
        self._refresh_readout(-1)

    def _on_shadow_toggled(self, checked: bool) -> None:
        self.canvas.set_show_shadow(checked)

    def _on_reset_view(self) -> None:
        self.canvas.reset_view()
        self._refresh_readout(-1)

    def _toggle_table(self, checked: bool) -> None:
        self.ohlcv_table.setVisible(checked)

    def _populate_accessible_table(self, vis_bars: list[list[Any]]) -> None:
        recent = list(reversed(vis_bars))
        dp = self._price_dp
        self.ohlcv_table.setRowCount(len(recent))
        for r_idx, bar in enumerate(recent):
            vals = [
                str(bar[0]),
                f"{float(bar[1]):.{dp}f}",
                f"{float(bar[2]):.{dp}f}",
                f"{float(bar[3]):.{dp}f}",
                f"{float(bar[4]):.{dp}f}",
                f"{float(bar[5]):,.0f}",
            ]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c_idx > 0:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.ohlcv_table.setItem(r_idx, c_idx, item)

    def _refresh_readout(self, _idx: int) -> None:
        bar = self.canvas.current_bar()
        if not bar:
            if self._cutoff_missing and not self.later_bars_toggle.isChecked():
                self.readout_label.setText(f"{self._symbol or 'Chart'}: decision-time cutoff unavailable.")
            else:
                self.readout_label.setText(f"{self._symbol or 'Chart'}: no bars stored.")
            return
        dp = self._price_dp
        cur = self._currency or "Unknown currency"
        src_note = ""
        if len(bar) > 6:
            raw_src = bar[6]
            if isinstance(raw_src, int) and not isinstance(raw_src, bool):
                src_note = f"  [{raw_src} agreeing source{'s' if raw_src != 1 else ''}]"
            elif isinstance(raw_src, list) and raw_src:
                src_note = f"  [{', '.join(str(s) for s in raw_src)}]"
        later_note = ""
        if self._cutoff_session and str(bar[0]) > self._cutoff_session:
            later_note = "  [Later outcome bar]"
        elif self._cutoff_missing and self.later_bars_toggle.isChecked():
            later_note = "  [Cutoff unverified]"
        self.readout_label.setText(
            f"{bar[0]} ({cur})   O {float(bar[1]):.{dp}f}   H {float(bar[2]):.{dp}f}   "
            f"L {float(bar[3]):.{dp}f}   C {float(bar[4]):.{dp}f}   V {float(bar[5]):,.0f}{src_note}{later_note}"
        )

    def export_png_to_path(self, path: Path) -> None:
        """Render the current chart and provenance footer to a clean PNG file."""
        width = max(920, self.canvas.width())
        height = max(460, self.canvas.height() + 28)
        pixmap = QPixmap(width, height)
        painter = QPainter(pixmap)
        cur = self._currency or "Unknown currency"
        mode = "Outcome review" if self.later_bars_toggle.isChecked() else "Decision-time"
        caption = (
            f"{self._symbol} ({cur})  |  Policy: {self._policy or 'active'}  |  "
            f"Mode: {mode}  |  Source: {self._source_mode or 'Snapshot'}  |  Range: {self._bars_window}D"
        )
        self.canvas.render_chart(painter, pixmap.rect(), footer_caption=caption)
        painter.end()
        path.parent.mkdir(parents=True, exist_ok=True)
        pixmap.save(str(path), "PNG")

    def _export_png(self) -> None:
        if not self._symbol:
            return
        from praecursor.desktop.services.settings import exports_dir

        default_path = exports_dir() / f"{self._symbol}_chart.png"
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            "Export Chart PNG",
            str(default_path),
            "PNG Image (*.png)",
        )
        if chosen:
            self.export_png_to_path(Path(chosen))
            self.statusMessage.emit(f"Saved chart PNG to {chosen}")

    def handle_escape(self) -> bool:
        return self.canvas.clear_cursor()
