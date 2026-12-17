"""Desktop settings, application directories, and redacted rotating logging."""

from __future__ import annotations

import json
import logging
import math
import os
import re
from dataclasses import asdict, dataclass, field
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from PySide6.QtCore import QRect, QStandardPaths
from PySide6.QtWidgets import QApplication

_REDACT_PATTERNS = (
    re.compile(r"(https://api\.telegram\.org/bot)[^/\s]+", re.IGNORECASE),
    re.compile(r"\b\d{8,12}:[A-Za-z0-9_-]{25,}\b"),
    re.compile(r"(Bearer\s+)[A-Za-z0-9._-]+", re.IGNORECASE),
    re.compile(r"(Authorization\s*:\s*(?:Bearer|token)\s+)[^\s,'\"]+", re.IGNORECASE),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(
        r'(["\'](?:access_token|refresh_token|client_secret|id_token|bot_token|token|password|secret|chat_id)["\']\s*:\s*["\'])[^"\'\r\n]+(["\'])',
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(access_token|refresh_token|client_secret|id_token|bot_token|token|password|secret|chat_id)\s*[:=]\s*['\"]?[^\s,'\"&}]+",
        re.IGNORECASE,
    ),
)

_SYMBOL_SANITIZE_RE = re.compile(r"[^A-Z0-9]")

_DEFAULT_GEOMETRY: dict[str, Any] = {
    "x": None,
    "y": None,
    "width": 1360,
    "height": 860,
    "maximized": False,
}


def redact_secrets(text: str) -> str:
    """Strip bot tokens, GitHub PATs, OAuth tokens, bearer headers, and secret key-value literals from text."""
    result = str(text or "")
    result = _REDACT_PATTERNS[0].sub(r"\1[REDACTED]", result)
    result = _REDACT_PATTERNS[1].sub("[REDACTED_BOT_TOKEN]", result)
    result = _REDACT_PATTERNS[2].sub(r"\1[REDACTED]", result)
    result = _REDACT_PATTERNS[3].sub(r"\1[REDACTED]", result)
    result = _REDACT_PATTERNS[4].sub("[REDACTED_GH_PAT]", result)
    result = _REDACT_PATTERNS[5].sub("[REDACTED_GH_PAT]", result)
    result = _REDACT_PATTERNS[6].sub(r"\1[REDACTED]\2", result)
    result = _REDACT_PATTERNS[7].sub(r"\1=[REDACTED]", result)
    return result


class _RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)
        record.msg = redact_secrets(rendered)
        record.args = ()
        return True


def app_data_dir() -> Path:
    """Return the user-writable Praecursor data directory (never inside Program Files)."""
    override = os.environ.get("PRAECURSOR_DATA_DIR", "").strip()
    if override:
        base = Path(override).expanduser()
    else:
        local = os.environ.get("LOCALAPPDATA", "").strip()
        if local:
            base = Path(local) / "Praecursor"
        else:
            qt_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
            base = Path(qt_dir) if qt_dir else Path.home() / ".praecursor"
    for sub in ("cache", "logs", "settings", "exports"):
        (base / sub).mkdir(parents=True, exist_ok=True)
    return base


def cache_dir() -> Path:
    return app_data_dir() / "cache"


def logs_dir() -> Path:
    return app_data_dir() / "logs"


def settings_dir() -> Path:
    return app_data_dir() / "settings"


def exports_dir() -> Path:
    return app_data_dir() / "exports"


def repo_root_if_present() -> Path | None:
    """Locate the Praecursor source repository when running from a checkout."""
    for candidate in (Path.cwd(), Path(__file__).resolve().parents[4]):
        if (candidate / "pyproject.toml").exists() and (candidate / "src" / "praecursor").exists():
            return candidate
    return None


def configure_logging() -> Path:
    """Configure rotating redacted desktop logs and return the primary log path."""
    log_path = logs_dir() / "desktop.log"
    logger = logging.getLogger("praecursor.desktop")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass
    handler = RotatingFileHandler(
        log_path,
        maxBytes=1_048_576,
        backupCount=3,
        encoding="utf-8",
    )
    handler.addFilter(_RedactingFilter())
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    logger.addHandler(handler)
    return log_path


def _default_reduced_motion() -> bool:
    from praecursor.desktop.theme import os_reduced_motion

    return os_reduced_motion()


def _clamp_int(value: Any, *, default: int, lo: int, hi: int) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = int(float(value)) if isinstance(value, str) else int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(lo, min(hi, num))


def _clamp_float(value: Any, *, default: float, lo: float, hi: float) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    return max(lo, min(hi, num))


def _sanitize_watchlist(raw: Any, *, max_items: int = 20) -> list[str]:
    if not isinstance(raw, (list, tuple, set)):
        return []
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        sym = item.strip().upper()
        if "." in sym:
            sym = sym.split(".", 1)[0].strip()
        sym = _SYMBOL_SANITIZE_RE.sub("", sym)
        if not sym or len(sym) > 12 or sym in seen:
            continue
        seen.add(sym)
        cleaned.append(sym)
        if len(cleaned) >= max_items:
            break
    return cleaned


@dataclass
class DesktopSettings:
    """Persisted user preferences and layout state for Praecursor Desktop."""

    density: str = "standard"
    text_scale: float = 1.0
    touch_friendly: bool = False
    rail_collapsed: bool = False
    rail_pinned: bool | None = None
    last_route: str = "overview"
    auto_refresh_minutes: int = 15
    desktop_notifications: bool = False
    notify_new_shortlist: bool = True
    notify_stale_feed: bool = True
    reduced_motion: bool = field(default_factory=_default_reduced_motion)
    reduced_motion_override: bool | None = None
    chart_theme: str = "tactical_dark"
    show_shadow_plans_default: bool = False
    check_updates_on_launch: bool = False
    dismissed_release_tag: str = ""
    window_geometry: dict[str, Any] = field(default_factory=lambda: dict(_DEFAULT_GEOMETRY))
    candidate_splitter_sizes: list[int] = field(default_factory=lambda: [780, 420])
    chart_bars: int = 60
    live_tick_accents: bool = False
    halan_poll_seconds: int = 45
    max_ticket_egp: float = 20000.0
    scalp_target_net_pct: float = 3.5
    scalp_stop_pct: float = 1.75
    custom_watchlist: list[str] = field(default_factory=list)
    excluded_symbols: list[str] = field(
        default_factory=lambda: [
            "APPC", "CID", "CPME", "DEIN", "EFAC", "EGSA", "FTNS", "GPIM", "IBCT",
            "IEEC", "IRAX", "IRON", "MEGM", "MENA", "MKIT", "NBKE", "POCO", "RAKT",
            "SEIG", "SEIGA", "SUCE", "TRTO", "UPMS", "UTOP", "VERT", "VLMR", "VLMRA",
        ]
    )

    def clamp_values(self) -> "DesktopSettings":
        if self.density not in ("compact", "standard", "comfortable"):
            self.density = "standard"
        self.text_scale = _clamp_float(self.text_scale, default=1.0, lo=0.85, hi=1.5)
        self.auto_refresh_minutes = _clamp_int(self.auto_refresh_minutes, default=15, lo=0, hi=120)
        self.reduced_motion = bool(self.reduced_motion)
        if self.chart_theme not in ("tactical_dark", "paper_light"):
            self.chart_theme = "tactical_dark"
        self.check_updates_on_launch = bool(self.check_updates_on_launch)
        self.dismissed_release_tag = str(self.dismissed_release_tag or "").strip()[:32]
        if self.chart_bars not in (20, 60, 120):
            self.chart_bars = 60
        if not isinstance(self.window_geometry, dict):
            self.window_geometry = dict(_DEFAULT_GEOMETRY)
        self.live_tick_accents = bool(self.live_tick_accents)
        self.halan_poll_seconds = _clamp_int(self.halan_poll_seconds, default=45, lo=30, hi=300)
        self.max_ticket_egp = _clamp_float(self.max_ticket_egp, default=20000.0, lo=500.0, hi=500000.0)
        self.scalp_target_net_pct = _clamp_float(self.scalp_target_net_pct, default=3.5, lo=1.0, hi=8.0)
        self.scalp_stop_pct = _clamp_float(self.scalp_stop_pct, default=1.75, lo=0.5, hi=5.0)
        self.custom_watchlist = _sanitize_watchlist(self.custom_watchlist, max_items=20)
        self.excluded_symbols = _sanitize_watchlist(self.excluded_symbols, max_items=250)
        return self


def settings_file_path() -> Path:
    return settings_dir() / "desktop_settings.json"


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def load_settings(path: Path | None = None) -> tuple[DesktopSettings, str | None]:
    """Load persisted desktop settings, backing up corrupt files without crashing."""
    target = path or settings_file_path()
    if not target.exists():
        return DesktopSettings(), None
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("Settings root is not an object")
        known = {k: v for k, v in raw.items() if k in DesktopSettings.__dataclass_fields__}
        if "reduced_motion" not in known and raw.get("reduced_motion_override") is not None:
            known["reduced_motion"] = bool(raw["reduced_motion_override"])
        return DesktopSettings(**known).clamp_values(), None
    except Exception as exc:
        backup = target.with_suffix(".corrupt.json")
        try:
            os.replace(target, backup)
        except OSError:
            pass
        logging.getLogger("praecursor.desktop").warning(
            "Resetting corrupt desktop settings (%s); backup at %s", exc, backup
        )
        return DesktopSettings(), f"Recovered default settings after corrupt file ({backup.name})."


def save_settings(settings: DesktopSettings, path: Path | None = None) -> None:
    """Persist settings atomically."""
    target = path or settings_file_path()
    settings.clamp_values()
    _atomic_write_text(target, json.dumps(asdict(settings), indent=2, sort_keys=True))


def clamp_window_geometry(geometry: dict[str, Any]) -> tuple[QRect, bool]:
    """Clamp remembered window bounds into the available desktop screen geometry."""
    width = max(720, min(3840, int(geometry.get("width") or 1360)))
    height = max(560, min(2160, int(geometry.get("height") or 860)))
    x = geometry.get("x")
    y = geometry.get("y")
    maximized = bool(geometry.get("maximized", False))

    screens = QApplication.screens()
    if not screens:
        return QRect(int(x or 80), int(y or 60), width, height), maximized

    if x is None or y is None:
        avail = QApplication.primaryScreen().availableGeometry()
        w = min(width, avail.width())
        h = min(height, avail.height())
        return QRect(
            avail.x() + max(0, (avail.width() - w) // 2),
            avail.y() + max(0, (avail.height() - h) // 2),
            w,
            h,
        ), maximized

    requested = QRect(int(x), int(y), width, height)
    target_screen = None
    best_area = -1
    for screen in screens:
        avail = screen.availableGeometry()
        inter = avail.intersected(requested)
        area = inter.width() * inter.height()
        if area > best_area:
            best_area = area
            target_screen = screen
    avail = (target_screen or QApplication.primaryScreen()).availableGeometry()
    w = max(720, min(width, avail.width()))
    h = max(560, min(height, avail.height()))
    clamped_x = max(avail.x(), min(int(x), avail.x() + avail.width() - w))
    clamped_y = max(avail.y(), min(int(y), avail.y() + avail.height() - h))
    return QRect(clamped_x, clamped_y, w, h), maximized


def read_log_tail(max_lines: int = 200) -> str:
    """Read the last redacted lines from the desktop log for Operations / diagnostics."""
    log_path = logs_dir() / "desktop.log"
    if not log_path.exists():
        return "No desktop log entries recorded yet."
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return f"Unable to read log file: {exc}"
    tail = lines[-max_lines:]
    return redact_secrets("\n".join(tail)) or "Log file is empty."
