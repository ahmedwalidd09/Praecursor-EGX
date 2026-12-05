"""Pure PySide6 + NumPy 3D monochrome wireframe and harmonic interference canvases."""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from praecursor.desktop.theme import COLORS
from praecursor.desktop.widgets.fui_primitives import draw_corner_brackets

_DEPTH_PENS: tuple[QPen, ...] = tuple(
    QPen(QColor(hex_code), 1.0)
    for hex_code in ("#343434", "#686868", "#A8A8A8", "#EAEAEA")
)


class _AnimatedFuiCanvas(QWidget):
    """Shared lifecycle base that pauses QTimer automatically when hidden, minimized, or reduced-motion."""

    def __init__(
        self,
        *,
        reduced_motion: bool = False,
        interval_ms: int = 33,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._reduced_motion = bool(reduced_motion)
        self._running = True
        self._window_minimized = False
        self._watched_window: QWidget | None = None
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._timer = QTimer(self)
        self._timer.setInterval(max(16, int(interval_ms)))
        self._timer.timeout.connect(self._on_tick)

    def _on_tick(self) -> None:
        raise NotImplementedError

    def reduced_motion(self) -> bool:
        return self._reduced_motion

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)
        self._sync_timer()
        self.update()

    def set_running(self, running: bool) -> None:
        self._running = bool(running)
        self._sync_timer()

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
            and self._running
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


def _build_torus_mesh(
    major_r: float = 1.0,
    minor_r: float = 0.42,
    u_steps: int = 28,
    v_steps: int = 14,
) -> tuple[np.ndarray, np.ndarray]:
    u = np.linspace(0.0, 2.0 * math.pi, u_steps, endpoint=False)
    v = np.linspace(0.0, 2.0 * math.pi, v_steps, endpoint=False)
    uu, vv = np.meshgrid(u, v, indexing="ij")
    x = (major_r + minor_r * np.cos(vv)) * np.cos(uu)
    y = minor_r * np.sin(vv)
    z = (major_r + minor_r * np.cos(vv)) * np.sin(uu)
    verts = np.stack([x.ravel(), y.ravel(), z.ravel()], axis=1)

    edges: list[tuple[int, int]] = []
    for i in range(u_steps):
        ni = (i + 1) % u_steps
        for j in range(v_steps):
            nj = (j + 1) % v_steps
            idx = i * v_steps + j
            edges.append((idx, ni * v_steps + j))
            edges.append((idx, i * v_steps + nj))
    return verts, np.asarray(edges, dtype=np.int32)


def _build_sphere_grid_mesh(lat_steps: int = 10, lon_steps: int = 18) -> tuple[np.ndarray, np.ndarray]:
    verts_list: list[tuple[float, float, float]] = []
    edges: list[tuple[int, int]] = []

    lat_angles = np.linspace(-math.pi * 0.44, math.pi * 0.44, lat_steps)
    lon_angles = np.linspace(0.0, 2.0 * math.pi, lon_steps, endpoint=False)
    radius = 1.05
    for phi in lat_angles:
        c_phi = math.cos(phi)
        s_phi = math.sin(phi)
        for theta in lon_angles:
            verts_list.append((radius * c_phi * math.cos(theta), radius * s_phi, radius * c_phi * math.sin(theta)))

    for i in range(lat_steps):
        for j in range(lon_steps):
            nj = (j + 1) % lon_steps
            idx = i * lon_steps + j
            edges.append((idx, i * lon_steps + nj))
            if i + 1 < lat_steps:
                edges.append((idx, (i + 1) * lon_steps + j))

    # Perspective ground plane below sphere
    base_idx = len(verts_list)
    grid_n = 7
    coords = np.linspace(-1.7, 1.7, grid_n)
    y_floor = -1.25
    for gz in coords:
        for gx in coords:
            verts_list.append((float(gx), y_floor, float(gz)))
    for i in range(grid_n):
        for j in range(grid_n):
            idx = base_idx + i * grid_n + j
            if j + 1 < grid_n:
                edges.append((idx, idx + 1))
            if i + 1 < grid_n:
                edges.append((idx, idx + grid_n))

    return np.asarray(verts_list, dtype=np.float64), np.asarray(edges, dtype=np.int32)


def _build_terrain_mesh_from_profile(
    weights: Sequence[float] | None = None,
    volatility: float = 0.5,
    grid_n: int = 18,
) -> tuple[np.ndarray, np.ndarray]:
    xs = np.linspace(-1.5, 1.5, grid_n)
    zs = np.linspace(-1.5, 1.5, grid_n)
    xx, zz = np.meshgrid(xs, zs, indexing="xy")

    w_list = [max(0.0, min(1.0, float(v))) for v in (weights or ())]
    vol = max(0.05, min(1.0, float(volatility)))
    if not w_list:
        peak1 = 0.85 * np.exp(-((xx - 0.35) ** 2 + (zz + 0.15) ** 2) * 1.9)
        peak2 = 0.55 * np.exp(-((xx + 0.55) ** 2 + (zz - 0.45) ** 2) * 2.4)
        ripple = 0.12 * np.cos(xx * 3.1) * np.sin(zz * 2.6)
        yy = peak1 + peak2 + ripple - 0.35
    else:
        anchors = (
            (-0.55, -0.45, 2.0),
            (0.45, -0.35, 1.9),
            (-0.35, 0.52, 2.2),
            (0.52, 0.45, 2.1),
        )
        yy = np.full_like(xx, -0.42, dtype=np.float64)
        for idx, (ax, az, spread) in enumerate(anchors):
            w_val = w_list[idx % len(w_list)]
            yy += (0.25 + 0.95 * w_val) * np.exp(-((xx - ax) ** 2 + (zz - az) ** 2) * spread)
        yy += (0.04 + 0.14 * vol) * np.cos(xx * (2.6 + vol * 1.6)) * np.sin(zz * (2.4 + vol * 1.4))

    verts = np.stack([xx.ravel(), yy.ravel(), zz.ravel()], axis=1)

    edges: list[tuple[int, int]] = []
    for i in range(grid_n):
        for j in range(grid_n):
            idx = i * grid_n + j
            if j + 1 < grid_n:
                edges.append((idx, idx + 1))
            if i + 1 < grid_n:
                edges.append((idx, idx + grid_n))
    return verts, np.asarray(edges, dtype=np.int32)


def _build_terrain_mesh(grid_n: int = 18) -> tuple[np.ndarray, np.ndarray]:
    return _build_terrain_mesh_from_profile(None, 0.5, grid_n=grid_n)


_MESH_CACHE: dict[str, tuple[np.ndarray, np.ndarray]] = {}


def _get_mesh(mode: str) -> tuple[np.ndarray, np.ndarray]:
    if mode not in _MESH_CACHE:
        if mode == "sphere_grid":
            _MESH_CACHE[mode] = _build_sphere_grid_mesh()
        elif mode == "terrain_mesh":
            _MESH_CACHE[mode] = _build_terrain_mesh()
        else:
            _MESH_CACHE[mode] = _build_torus_mesh()
    return _MESH_CACHE[mode]


class Wireframe3DWidget(_AnimatedFuiCanvas):
    """Pure QPainter + NumPy 3D monochrome wireframe canvas (torus, sphere_grid, terrain_mesh)."""

    SUPPORTED_MODES = ("torus", "sphere_grid", "terrain_mesh")

    def __init__(
        self,
        mode: str = "torus",
        *,
        reduced_motion: bool = False,
        interval_ms: int = 33,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(reduced_motion=reduced_motion, interval_ms=interval_ms, parent=parent)
        self._mode = mode if mode in self.SUPPORTED_MODES else "torus"
        self._angle = 0.45
        self._custom_terrain: tuple[np.ndarray, np.ndarray] | None = None
        self._terrain_weights: tuple[float, ...] = ()
        self._breadth_ratio = 0.5
        self._universe_ratio = 0.5
        self.setMinimumSize(120, 90)

    def sizeHint(self) -> QSize:
        return QSize(220, 150)

    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        resolved = mode if mode in self.SUPPORTED_MODES else "torus"
        if resolved != self._mode:
            self._mode = resolved
            self.update()

    def set_terrain_profile(
        self,
        weights: Sequence[float] | None,
        *,
        volatility: float = 0.5,
    ) -> None:
        """Sculpt the terrain_mesh wireframe from real normalized component/score weights."""
        if not weights:
            self._custom_terrain = None
            self._terrain_weights = ()
            self.update()
            return
        clamped = tuple(max(0.0, min(1.0, float(v))) for v in weights)
        self._terrain_weights = clamped
        self._custom_terrain = _build_terrain_mesh_from_profile(clamped, volatility=volatility)
        self.update()

    def terrain_profile(self) -> tuple[float, ...]:
        return self._terrain_weights

    def set_regime_metrics(self, *, breadth_ratio: float = 0.5, universe_ratio: float = 0.5) -> None:
        """Modulate sphere_grid telemetry scale and spin from observed breadth/universe ratios."""
        self._breadth_ratio = max(0.0, min(1.0, float(breadth_ratio)))
        self._universe_ratio = max(0.0, min(1.0, float(universe_ratio)))
        self.update()

    def rotation_angle(self) -> float:
        return self._angle

    def step_angle(self, delta_rad: float = 0.05) -> float:
        self._angle = (self._angle + float(delta_rad)) % (2.0 * math.pi)
        self.update()
        return self._angle

    def _on_tick(self) -> None:
        step = 0.018 + 0.024 * self._breadth_ratio if self._mode == "sphere_grid" else 0.032
        self.step_angle(step)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect())
        if rect.width() < 24 or rect.height() < 24:
            return

        painter.fillRect(rect, QColor(COLORS["surface"]))
        draw_corner_brackets(painter, rect.adjusted(2.0, 2.0, -2.0, -2.0), length=8.0, color=COLORS["control_border"], thickness=1.0)

        if self._mode == "terrain_mesh" and self._custom_terrain is not None:
            verts, edges = self._custom_terrain
        else:
            verts, edges = _get_mesh(self._mode)
        yaw = self._angle
        pitch = 0.48 if self._mode == "torus" else (0.36 if self._mode == "sphere_grid" else 0.58)

        cy, sy = math.cos(yaw), math.sin(yaw)
        cp, sp = math.cos(pitch), math.sin(pitch)

        # Rotate around Y (yaw) then X (pitch)
        x = verts[:, 0] * cy + verts[:, 2] * sy
        z0 = -verts[:, 0] * sy + verts[:, 2] * cy
        y = verts[:, 1] * cp - z0 * sp
        z = verts[:, 1] * sp + z0 * cp

        cam_dist = 4.2
        denom = np.maximum(0.6, cam_dist - z)
        mode_scale = 0.98 if self._mode == "torus" else ((0.84 + 0.12 * self._universe_ratio) if self._mode == "sphere_grid" else 0.88)
        scale = min(rect.width(), rect.height()) * mode_scale
        cx_px = rect.center().x()
        cy_px = rect.center().y() + (rect.height() * 0.04 if self._mode == "sphere_grid" else 0.0)

        px = cx_px + (x / denom) * scale
        py = cy_px - (y / denom) * scale

        edge_z = 0.5 * (z[edges[:, 0]] + z[edges[:, 1]])
        z_min = float(edge_z.min())
        z_span = max(1e-6, float(edge_z.max() - z_min))
        buckets = np.clip(((edge_z - z_min) / z_span * len(_DEPTH_PENS)).astype(np.int32), 0, len(_DEPTH_PENS) - 1)

        p0x = px[edges[:, 0]]
        p0y = py[edges[:, 0]]
        p1x = px[edges[:, 1]]
        p1y = py[edges[:, 1]]

        for b_idx, pen in enumerate(_DEPTH_PENS):
            mask = np.flatnonzero(buckets == b_idx)
            if mask.size == 0:
                continue
            painter.setPen(pen)
            for idx in mask:
                painter.drawLine(QPointF(float(p0x[idx]), float(p0y[idx])), QPointF(float(p1x[idx]), float(p1y[idx])))


class HarmonicWaveWidget(_AnimatedFuiCanvas):
    """Animated multi-strand monochrome sine interference ribbon via NumPy + QPainter."""

    def __init__(
        self,
        strands: int = 9,
        *,
        reduced_motion: bool = False,
        interval_ms: int = 33,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(reduced_motion=reduced_motion, interval_ms=interval_ms, parent=parent)
        self._strands = max(3, int(strands))
        self._phase = 0.0
        self._breadth_ratio = 0.5
        self._eligible_ratio = 0.5
        self._xs = np.linspace(0.0, 1.0, 120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumSize(120, 48)

    def sizeHint(self) -> QSize:
        return QSize(320, 68)

    def phase(self) -> float:
        return self._phase

    def step_phase(self, delta: float = 0.08) -> float:
        self._phase = (self._phase + float(delta)) % (2.0 * math.pi * 4.0)
        self.update()
        return self._phase

    def set_strands(self, count: int) -> None:
        self._strands = max(3, int(count))
        self.update()

    def set_metrics(self, *, breadth_ratio: float = 0.5, eligible_ratio: float = 0.5) -> None:
        """Modulate wave amplitude and beat frequency from real snapshot breadth metrics."""
        self._breadth_ratio = max(0.0, min(1.0, float(breadth_ratio)))
        self._eligible_ratio = max(0.0, min(1.0, float(eligible_ratio)))
        self.update()

    def _on_tick(self) -> None:
        self.step_phase(0.045 + 0.055 * self._breadth_ratio)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0)
        if rect.width() <= 20 or rect.height() <= 12:
            return

        painter.setPen(QPen(QColor(COLORS["divider"]), 1.0))
        mid_y = rect.center().y()
        painter.drawLine(QPointF(rect.left(), mid_y), QPointF(rect.right(), mid_y))

        t = self._xs
        # Tapered ends + beat envelope matching Sample 1's harmonic ribbon
        beat_freq = 1.8 + 1.6 * self._eligible_ratio
        envelope = np.sin(math.pi * t) * (0.45 + 0.55 * np.abs(np.cos(beat_freq * math.pi * t + self._phase * 0.2)))
        amp = rect.height() * (0.24 + 0.22 * self._breadth_ratio)
        px_x = rect.left() + t * rect.width()

        for s_idx in range(self._strands):
            frac = s_idx / max(1, self._strands - 1)
            gray = round(68 + frac * 176)
            pen = QPen(QColor(gray, gray, gray), 1.05)
            painter.setPen(pen)

            freq = 4.0 * math.pi + frac * 1.4
            shift = self._phase + frac * 0.9
            ys = mid_y + np.sin(freq * t + shift) * envelope * amp * (0.55 + 0.45 * frac)

            path = QPainterPath(QPointF(float(px_x[0]), float(ys[0])))
            for i in range(1, px_x.size):
                path.lineTo(QPointF(float(px_x[i]), float(ys[i])))
            painter.drawPath(path)
