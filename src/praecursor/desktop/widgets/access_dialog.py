"""Native desktop access gate backed by hardware fingerprint + Telegram PIN approval."""

from __future__ import annotations

import logging
import os
import shutil
import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.resources.icons import app_icon, nav_icon, nav_icon_size
from praecursor.desktop.services.settings import repo_root_if_present, settings_dir
from praecursor.desktop.theme import COLORS, mono_font
from praecursor.desktop.widgets.fui_primitives import ChamferedFrame, HazardBadge
from praecursor.desktop.widgets.source_badge import SourceBadge
from praecursor.security.access_gate import (
    check_telegram_approval,
    get_machine_fingerprint,
    get_short_node_id,
    get_telegram_credentials,
    is_machine_whitelisted,
    send_telegram_access_request,
)

_LOG = logging.getLogger("praecursor.desktop.access")
REQUEST_COOLDOWN_SECONDS = 30.0


class _AuthSignals(QObject):
    finished = Signal(bool, str)


class _AuthTask(QRunnable):
    def __init__(self, fn: Callable[[], tuple[bool, str]]) -> None:
        super().__init__()
        self.fn = fn
        self.signals = _AuthSignals()

    def run(self) -> None:
        try:
            ok, msg = self.fn()
        except Exception as exc:
            _LOG.warning("Authorization check failed: %s", exc)
            ok, msg = False, "Verification service is temporarily unavailable."
        self.signals.finished.emit(bool(ok), str(msg or ""))


def desktop_license_path() -> Path:
    """Path where user-level desktop hardware authorization is persisted."""
    return settings_dir() / "whitelist.lic"


def _validated_legacy_license_paths() -> list[Path]:
    paths: list[Path] = []
    root = repo_root_if_present()
    if root is not None:
        paths.append(root / "data" / "whitelist.lic")
    return paths


def migrate_validated_legacy_license(target: Path | None = None) -> bool:
    """Validate an existing legacy license before migrating it into user settings."""
    dest = Path(target) if target is not None else desktop_license_path()
    if dest.exists():
        return is_machine_whitelisted(license_path=dest)
    for candidate in _validated_legacy_license_paths():
        if candidate.is_file() and is_machine_whitelisted(license_path=candidate):
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(candidate, dest)
            return True
    return False


def check_desktop_access(license_path: Path | None = None) -> bool:
    """Enforce hardware-signed desktop authorization without test bypasses in production."""
    target = Path(license_path) if license_path is not None else desktop_license_path()
    if is_machine_whitelisted(license_path=target):
        return True
    if license_path is None and not os.environ.get("PRAECURSOR_DATA_DIR"):
        return migrate_validated_legacy_license(target)
    return False


class AccessGateDialog(QDialog):
    """Sample 3 monochrome hardware authorization terminal when running on an unverified machine."""

    def __init__(self, parent: QWidget | None = None, *, license_path: Path | None = None) -> None:
        super().__init__(parent)
        self._license_path = license_path or desktop_license_path()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._busy = False
        self._last_request_at = 0.0
        self._cooldown_timer = QTimer(self)
        self._cooldown_timer.setInterval(1000)
        self._cooldown_timer.timeout.connect(self._update_cooldown_ui)

        self.setWindowTitle("Praecursor — Device Authorization")
        self.setWindowIcon(app_icon())
        self.setModal(True)
        self.setMinimumWidth(520)
        self.setAccessibleName("Praecursor Device Authorization")

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        card = ChamferedFrame(
            "PRAECURSOR // DEVICE AUTHORIZATION TERMINAL",
            chamfer=12,
            header_strip=True,
            hazard_stripes=True,
            corner_brackets=True,
            active=True,
            header_height=28,
            fill_color=COLORS["surface"],
            parent=self,
        )
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(4, 4, 4, 4)
        card_layout.setSpacing(10)

        self.hazard_banner = HazardBadge(
            "ACCESS RESTRICTED // HARDWARE LICENSE REQUIRED",
            "VERIFY WORKSTATION NODE VIA TELEGRAM APPROVAL PIN",
            show_icon=True,
        )
        card_layout.addWidget(self.hazard_banner)

        desc = QLabel(
            "This device is not yet authorized to open Praecursor research data. "
            "Request an owner approval PIN via Telegram or verify an existing approval PIN below."
        )
        desc.setProperty("role", "secondary")
        desc.setWordWrap(True)
        desc.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        card_layout.addWidget(desc)

        node_id = get_short_node_id()
        fp = get_machine_fingerprint()
        id_box = QFrame()
        id_box.setObjectName("accessNodeBox")
        id_box.setStyleSheet(
            f"#accessNodeBox {{ background-color: {COLORS['surface_raised']}; "
            f"border: 1px solid {COLORS['control_border']}; }}"
        )
        id_box_layout = QVBoxLayout(id_box)
        id_box_layout.setContentsMargins(10, 8, 10, 8)
        id_box_layout.setSpacing(6)

        node_top = QHBoxLayout()
        icon_lbl = QLabel()
        icon_lbl.setPixmap(nav_icon("lock", COLORS["silver"], 18).pixmap(18, 18))
        node_title = QLabel("WORKSTATION_IDENTITY // HARDWARE FINGERPRINT")
        node_title.setFont(mono_font(11))
        node_title.setStyleSheet(f"color: {COLORS['text_muted']}; background: transparent;")
        self.node_badge = SourceBadge("UNVERIFIED NODE", variant="neutral")
        node_top.addWidget(icon_lbl)
        node_top.addWidget(node_title, 1)
        node_top.addWidget(self.node_badge)
        id_box_layout.addLayout(node_top)

        id_row = QHBoxLayout()
        id_lbl = QLabel(f"Device ID: {node_id}  ({fp[:8]}...)")
        id_lbl.setProperty("mono", True)
        id_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        copy_btn = QPushButton("Copy Fingerprint")
        copy_btn.setIcon(nav_icon("copy", COLORS["text_secondary"]))
        copy_btn.setIconSize(nav_icon_size())
        copy_btn.clicked.connect(lambda: self._copy_fingerprint(fp))
        id_row.addWidget(id_lbl, 1)
        id_row.addWidget(copy_btn)
        id_box_layout.addLayout(id_row)
        card_layout.addWidget(id_box)

        self.request_btn = QPushButton("Send Approval Request via Telegram")
        self.request_btn.clicked.connect(self._request_pin)
        card_layout.addWidget(self.request_btn)

        pin_row = QHBoxLayout()
        pin_row.setSpacing(8)
        self.pin_input = QLineEdit()
        self.pin_input.setPlaceholderText("Enter Telegram approval PIN")
        self.pin_input.setAccessibleName("Approval PIN")
        self.pin_input.returnPressed.connect(self._verify_pin)
        pin_row.addWidget(self.pin_input, 1)

        self.verify_btn = QPushButton("Verify PIN")
        self.verify_btn.setProperty("variant", "primary")
        self.verify_btn.clicked.connect(self._verify_pin)
        pin_row.addWidget(self.verify_btn)
        card_layout.addLayout(pin_row)

        status_box = QFrame()
        status_box.setObjectName("accessStatusBox")
        status_box.setStyleSheet(
            f"#accessStatusBox {{ background-color: {COLORS['navigation_background']}; "
            f"border: 1px solid {COLORS['divider']}; }}"
        )
        status_box_l = QVBoxLayout(status_box)
        status_box_l.setContentsMargins(10, 6, 10, 6)
        self.status_label = QLabel("Awaiting authorization PIN or Telegram request.")
        self.status_label.setFont(mono_font(12))
        self.status_label.setStyleSheet(f"color: {COLORS['text_secondary']}; background: transparent;")
        self.status_label.setWordWrap(True)
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        status_box_l.addWidget(self.status_label)
        card_layout.addWidget(status_box)

        root.addWidget(card)

        footer = QHBoxLayout()
        footer_note = QLabel("STRICT HARDWARE WHITELIST ENFORCEMENT // WHITELIST.LIC")
        footer_note.setFont(mono_font(10))
        footer_note.setStyleSheet(f"color: {COLORS['text_muted']}; background: transparent;")
        footer.addWidget(footer_note)
        footer.addStretch(1)
        exit_btn = QPushButton("Exit")
        exit_btn.clicked.connect(self.reject)
        footer.addWidget(exit_btn)
        root.addLayout(footer)

    def _copy_fingerprint(self, fp: str) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(fp)
            self.status_label.setText("Machine fingerprint copied to clipboard.")

    def _missing_credentials_message(self) -> str:
        return (
            "Approval service credentials are unavailable on this installation. "
            "Configure TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID or install a pre-approved "
            "whitelist license generated on this device before reopening."
        )

    def _remaining_cooldown(self) -> int:
        if self._last_request_at <= 0:
            return 0
        rem = REQUEST_COOLDOWN_SECONDS - (time.monotonic() - self._last_request_at)
        return max(0, int(round(rem)))

    def _update_cooldown_ui(self) -> None:
        rem = self._remaining_cooldown()
        if rem > 0 and not self._busy:
            self.request_btn.setEnabled(False)
            self.request_btn.setText(f"Wait {rem}s before re-requesting")
        else:
            self._cooldown_timer.stop()
            self.request_btn.setText("Send Approval Request via Telegram")
            self.request_btn.setEnabled(not self._busy)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.verify_btn.setEnabled(not busy)
        if busy:
            self.request_btn.setEnabled(False)
        else:
            self._update_cooldown_ui()

    def _request_pin(self) -> None:
        if self._busy:
            return
        rem = self._remaining_cooldown()
        if rem > 0:
            self.status_label.setText(f"Please wait {rem}s before sending another approval request.")
            return
        token, chat_id = get_telegram_credentials()
        if not token or not chat_id:
            self.status_label.setText(self._missing_credentials_message())
            return

        self._set_busy(True)
        self.status_label.setText("Sending authorization request...")
        task = _AuthTask(lambda: send_telegram_access_request(bot_token=token, chat_id=chat_id))
        task.signals.finished.connect(self._on_request_finished)
        self._pool.start(task)

    def _on_request_finished(self, ok: bool, msg: str) -> None:
        if ok:
            self._last_request_at = time.monotonic()
            self._cooldown_timer.start()
        self._set_busy(False)
        self.status_label.setText(msg if ok else f"Unable to send request: {msg}")

    def _verify_pin(self) -> None:
        if self._busy:
            return
        pin = self.pin_input.text().strip()
        if not pin:
            self.status_label.setText("Enter the approval PIN first.")
            self.pin_input.setFocus()
            return
        token, chat_id = get_telegram_credentials()
        if not token or not chat_id:
            self.status_label.setText(self._missing_credentials_message())
            return

        self._set_busy(True)
        self.status_label.setText("Verifying approval PIN...")
        lic = self._license_path
        task = _AuthTask(
            lambda: check_telegram_approval(
                entered_pin=pin,
                bot_token=token,
                chat_id=chat_id,
                license_path=lic,
            )
        )
        task.signals.finished.connect(self._on_verify_finished)
        self._pool.start(task)

    def _on_verify_finished(self, approved: bool, msg: str) -> None:
        self._set_busy(False)
        self.status_label.setText(msg)
        if approved:
            self.accept()

    def done(self, result: int) -> None:
        self._cooldown_timer.stop()
        self._pool.waitForDone(1500)
        super().done(result)

    def closeEvent(self, event) -> None:
        self._cooldown_timer.stop()
        self._pool.waitForDone(1500)
        super().closeEvent(event)
