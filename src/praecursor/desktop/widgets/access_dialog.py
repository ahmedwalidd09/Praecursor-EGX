"""Native desktop access gate backed by hardware fingerprint + Telegram PIN approval."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.resources.icons import app_icon, nav_icon, nav_icon_size
from praecursor.desktop.services.settings import settings_dir
from praecursor.desktop.theme import COLORS
from praecursor.security.access_gate import (
    check_telegram_approval,
    get_machine_fingerprint,
    get_short_node_id,
    get_telegram_credentials,
    is_machine_whitelisted,
    send_telegram_access_request,
)


def desktop_license_path() -> Path:
    """Path where user-level desktop hardware authorization is persisted."""
    return settings_dir() / "whitelist.lic"


def check_desktop_access() -> bool:
    """Return True if this device is authorized in user settings or repo legacy path."""
    if os.environ.get("PRAECURSOR_BYPASS_GATE") == "1":
        return True
    lic_path = desktop_license_path()
    if is_machine_whitelisted(license_path=lic_path):
        return True
    if not os.environ.get("PRAECURSOR_DATA_DIR"):
        return is_machine_whitelisted()
    return False


class AccessGateDialog(QDialog):
    """Native monochrome authorization gate when running on an unverified machine."""

    def __init__(self, parent: QWidget | None = None, *, license_path: Path | None = None) -> None:
        super().__init__(parent)
        self._license_path = license_path or desktop_license_path()
        self.setWindowTitle("Praecursor — Device Authorization")
        self.setWindowIcon(app_icon())
        self.setModal(True)
        self.setMinimumWidth(460)
        self.setAccessibleName("Praecursor Device Authorization")

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        card = QFrame()
        card.setProperty("card", True)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 18, 20, 18)
        card_layout.setSpacing(10)

        header = QHBoxLayout()
        icon_lbl = QLabel()
        icon_lbl.setPixmap(nav_icon("lock", COLORS["silver"], 20).pixmap(20, 20))
        title = QLabel("Device Authorization Required")
        title.setProperty("role", "sectionTitle")
        header.addWidget(icon_lbl)
        header.addWidget(title, 1)
        card_layout.addLayout(header)

        desc = QLabel(
            "This workstation is not yet authorized for Praecursor. Request a one-time "
            "approval PIN via Telegram or enter an approved authorization PIN below."
        )
        desc.setProperty("role", "secondary")
        desc.setWordWrap(True)
        card_layout.addWidget(desc)

        node_id = get_short_node_id()
        fp = get_machine_fingerprint()
        id_row = QHBoxLayout()
        id_lbl = QLabel(f"Device ID: {node_id}  ({fp[:12]}...)")
        id_lbl.setProperty("mono", True)
        id_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        copy_btn = QPushButton("Copy Fingerprint")
        copy_btn.setIcon(nav_icon("copy", COLORS["text_secondary"]))
        copy_btn.setIconSize(nav_icon_size())
        copy_btn.clicked.connect(lambda: self._copy_fingerprint(fp))
        id_row.addWidget(id_lbl, 1)
        id_row.addWidget(copy_btn)
        card_layout.addLayout(id_row)

        self.request_btn = QPushButton("Send Approval Request via Telegram")
        self.request_btn.clicked.connect(self._request_pin)
        card_layout.addWidget(self.request_btn)

        pin_row = QHBoxLayout()
        self.pin_input = QLineEdit()
        self.pin_input.setPlaceholderText("Enter 6-digit Telegram approval PIN")
        self.pin_input.setAccessibleName("Approval PIN")
        self.pin_input.returnPressed.connect(self._verify_pin)
        pin_row.addWidget(self.pin_input, 1)

        self.verify_btn = QPushButton("Verify PIN")
        self.verify_btn.setProperty("variant", "primary")
        self.verify_btn.clicked.connect(self._verify_pin)
        pin_row.addWidget(self.verify_btn)
        card_layout.addLayout(pin_row)

        self.status_label = QLabel("")
        self.status_label.setProperty("role", "secondary")
        self.status_label.setWordWrap(True)
        card_layout.addWidget(self.status_label)

        root.addWidget(card)

        footer = QHBoxLayout()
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

    def _request_pin(self) -> None:
        token, chat_id = get_telegram_credentials()
        if not token or not chat_id:
            self.status_label.setText(
                "Telegram credentials are not configured on this device. "
                "Place config/telegram.json or whitelist.lic in settings first."
            )
            return
        self.request_btn.setEnabled(False)
        ok, msg = send_telegram_access_request(bot_token=token, chat_id=chat_id)
        self.request_btn.setEnabled(True)
        self.status_label.setText(msg if ok else f"Unable to send request: {msg}")

    def _verify_pin(self) -> None:
        pin = self.pin_input.text().strip()
        if not pin:
            self.status_label.setText("Enter the approval PIN first.")
            self.pin_input.setFocus()
            return
        token, chat_id = get_telegram_credentials()
        if not token or not chat_id:
            self.status_label.setText("Telegram credentials missing; cannot verify PIN remotely.")
            return
        self.verify_btn.setEnabled(False)
        approved, msg = check_telegram_approval(
            entered_pin=pin,
            bot_token=token,
            chat_id=chat_id,
            license_path=self._license_path,
        )
        self.verify_btn.setEnabled(True)
        self.status_label.setText(msg)
        if approved:
            self.accept()
