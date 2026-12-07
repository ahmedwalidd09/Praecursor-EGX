"""Settings & About workspace (07_CONFIG): Appearance, Motion, Chart Mode, DPAPI PAT, Sync, and Notices."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop import APP_NAME, app_version
from praecursor.desktop.resources.icons import nav_icon, nav_icon_size
from praecursor.desktop.services.settings import (
    DesktopSettings,
    app_data_dir,
    exports_dir,
    read_log_tail,
    redact_secrets,
)
from praecursor.desktop.services.updates import OFFLINE_STATUS_TEXT, validate_release_url
from praecursor.desktop.theme import COLORS, mono_font
from praecursor.desktop.widgets.fui_primitives import ChamferedFrame
from praecursor.desktop.widgets.source_badge import SourceBadge
from praecursor.security.access_gate import get_short_node_id


class SettingsPage(QWidget):
    """Tactical 07_CONFIG preferences, chart plot mode, reduced motion, DPAPI PAT, and About."""

    settingsApplied = Signal(object)
    clearCacheRequested = Signal()
    checkUpdatesRequested = Signal()
    patSaveRequested = Signal(str)
    patTestRequested = Signal()
    patClearRequested = Signal()
    statusMessage = Signal(str)

    def __init__(
        self,
        settings: DesktopSettings,
        parent: QWidget | None = None,
        *,
        pat_configured: bool = False,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._snapshot: dict[str, Any] | None = None
        self._release_url: str | None = None
        self._pat_configured = bool(pat_configured)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)

        body = QWidget()
        body.setMinimumWidth(0)
        root = QVBoxLayout(body)
        root.setContentsMargins(0, 0, 12, 8)
        root.setSpacing(12)
        scroll.setWidget(body)

        # ------------------------------------------------------------------
        # Card 1: 01_APPEARANCE_&_MOTION
        # ------------------------------------------------------------------
        app_card = ChamferedFrame(
            "01_APPEARANCE_&_MOTION",
            chamfer=10,
            header_strip=True,
            hazard_stripes=True,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        app_card.setMinimumWidth(0)
        app_l = QVBoxLayout(app_card)
        app_l.setContentsMargins(0, 0, 0, 0)
        app_l.setSpacing(10)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        row1.addWidget(QLabel("Layout density:"))
        self.density_combo = QComboBox()
        self.density_combo.setMinimumWidth(0)
        self.density_combo.addItems(["compact", "standard", "comfortable"])
        self.density_combo.setCurrentText(settings.density)
        self.density_combo.setAccessibleName("Layout density")
        row1.addWidget(self.density_combo)

        row1.addSpacing(8)
        row1.addWidget(QLabel("Text scale:"))
        self.scale_combo = QComboBox()
        self.scale_combo.setMinimumWidth(0)
        self._scales = [("85%", 0.85), ("100% (Default)", 1.0), ("115%", 1.15), ("130%", 1.30)]
        for lbl, _ in self._scales:
            self.scale_combo.addItem(lbl)
        best_idx = min(range(len(self._scales)), key=lambda i: abs(self._scales[i][1] - settings.text_scale))
        self.scale_combo.setCurrentIndex(best_idx)
        self.scale_combo.setAccessibleName("Text scale")
        row1.addWidget(self.scale_combo)
        row1.addStretch(1)
        app_l.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        row2.addWidget(QLabel("Chart plot mode:"))
        self.chart_theme_combo = QComboBox()
        self.chart_theme_combo.setMinimumWidth(0)
        self._chart_themes = [
            ("Tactical Obsidian (#050505)", "tactical_dark"),
            ("Paper Silver (#E5E5E5)", "paper_light"),
        ]
        for lbl, _key in self._chart_themes:
            self.chart_theme_combo.addItem(lbl)
        best_ct = next(
            (i for i, (_lbl, key) in enumerate(self._chart_themes) if key == settings.chart_theme),
            0,
        )
        self.chart_theme_combo.setCurrentIndex(best_ct)
        self.chart_theme_combo.setAccessibleName("Chart plot mode")
        self.chart_theme_combo.currentIndexChanged.connect(lambda _idx: self._emit_settings())
        row2.addWidget(self.chart_theme_combo)
        row2.addStretch(1)
        app_l.addLayout(row2)

        self.reduced_motion_check = QCheckBox(
            "Reduced motion (pause 3D wireframes & animated dials)"
        )
        self.reduced_motion_check.setChecked(bool(settings.reduced_motion))
        self.reduced_motion_check.setAccessibleName("Reduced motion")
        self.reduced_motion_check.toggled.connect(lambda _c: self._emit_settings())
        app_l.addWidget(self.reduced_motion_check)

        self.touch_check = QCheckBox("Larger hit targets (44px min height)")
        self.touch_check.setChecked(settings.touch_friendly)
        app_l.addWidget(self.touch_check)

        self.shadow_default_check = QCheckBox("Show shadow plans on charts by default")
        self.shadow_default_check.setChecked(settings.show_shadow_plans_default)
        app_l.addWidget(self.shadow_default_check)

        apply_btn = QPushButton("Apply && Save Appearance")
        apply_btn.setProperty("variant", "primary")
        apply_btn.clicked.connect(self._emit_settings)
        app_l.addWidget(apply_btn, 0, Qt.AlignmentFlag.AlignLeft)
        root.addWidget(app_card)

        # ------------------------------------------------------------------
        # Card 2: 02_CLOUD_DISPATCH_PAT
        # ------------------------------------------------------------------
        pat_card = ChamferedFrame(
            "02_CLOUD_DISPATCH_PAT",
            chamfer=10,
            header_strip=True,
            hazard_stripes=True,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        pat_card.setMinimumWidth(0)
        pat_l = QVBoxLayout(pat_card)
        pat_l.setContentsMargins(0, 0, 0, 0)
        pat_l.setSpacing(8)

        pat_hdr = QHBoxLayout()
        pat_hdr.setSpacing(8)
        self.pat_status_badge = SourceBadge(
            "PAT STORED (DPAPI)" if self._pat_configured else "NO PAT CONFIGURED",
            variant="silver" if self._pat_configured else "muted",
        )
        pat_scope = QLabel(
            "Fine-grained GitHub PAT (Actions: Read and write on ahmedwalidd09/Praecursor-EGX) — "
            "stored encrypted via Windows DPAPI, never echoed or exported."
        )
        pat_scope.setProperty("role", "secondary")
        pat_scope.setWordWrap(True)
        pat_scope.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        pat_hdr.addWidget(self.pat_status_badge)
        pat_hdr.addWidget(pat_scope, 1)
        pat_l.addLayout(pat_hdr)

        pat_row = QHBoxLayout()
        pat_row.setSpacing(8)
        self.pat_input = QLineEdit()
        self.pat_input.setMinimumWidth(0)
        self.pat_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.pat_input.setPlaceholderText("Paste GitHub PAT — encrypted via Windows DPAPI, never echoed")
        self.pat_input.setAccessibleName("GitHub dispatch PAT")
        self.pat_input.returnPressed.connect(self._on_save_pat_clicked)
        pat_row.addWidget(self.pat_input, 1)

        self.pat_save_btn = QPushButton("Save Encrypted PAT")
        self.pat_save_btn.setProperty("variant", "primary")
        self.pat_save_btn.setAccessibleName("Save encrypted GitHub dispatch PAT")
        self.pat_save_btn.clicked.connect(self._on_save_pat_clicked)
        pat_row.addWidget(self.pat_save_btn)

        self.pat_test_btn = QPushButton("Test PAT")
        self.pat_test_btn.setAccessibleName("Test stored GitHub dispatch PAT")
        self.pat_test_btn.clicked.connect(self._on_test_pat_clicked)
        pat_row.addWidget(self.pat_test_btn)

        self.pat_clear_btn = QPushButton("Clear PAT")
        self.pat_clear_btn.setAccessibleName("Clear stored GitHub dispatch PAT")
        self.pat_clear_btn.clicked.connect(self._on_clear_pat_clicked)
        pat_row.addWidget(self.pat_clear_btn)
        pat_l.addLayout(pat_row)

        self.pat_status_label = QLabel("")
        self.pat_status_label.setFont(mono_font(11))
        self.pat_status_label.setStyleSheet(f"color: {COLORS['text_secondary']}; background: transparent;")
        self.pat_status_label.setWordWrap(True)
        self.pat_status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.pat_status_label.setAccessibleName("GitHub dispatch PAT status")
        pat_l.addWidget(self.pat_status_label)
        self.set_pat_configured(self._pat_configured)
        root.addWidget(pat_card)

        # ------------------------------------------------------------------
        # Card 3: 03_DATA_SYNC_&_CACHE
        # ------------------------------------------------------------------
        data_card = ChamferedFrame(
            "03_DATA_SYNC_&_CACHE",
            chamfer=10,
            header_strip=True,
            hazard_stripes=False,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        data_card.setMinimumWidth(0)
        data_l = QVBoxLayout(data_card)
        data_l.setContentsMargins(0, 0, 0, 0)
        data_l.setSpacing(10)

        loc_lbl = QLabel(f"Local data directory: {app_data_dir()}")
        loc_lbl.setProperty("mono", True)
        loc_lbl.setWordWrap(True)
        loc_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        loc_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        data_l.addWidget(loc_lbl)

        sync_row = QHBoxLayout()
        sync_row.addWidget(QLabel("Background auto-refresh interval:"))
        self.refresh_combo = QComboBox()
        self.refresh_combo.setMinimumWidth(0)
        self._intervals = [
            ("Paused (Manual only)", 0),
            ("Every 5 minutes", 5),
            ("Every 15 minutes", 15),
            ("Every 30 minutes", 30),
            ("Every 60 minutes", 60),
        ]
        for lbl, _ in self._intervals:
            self.refresh_combo.addItem(lbl)
        best_r = min(range(len(self._intervals)), key=lambda i: abs(self._intervals[i][1] - settings.auto_refresh_minutes))
        self.refresh_combo.setCurrentIndex(best_r)
        self.refresh_combo.currentIndexChanged.connect(lambda _idx: self._emit_settings())
        sync_row.addWidget(self.refresh_combo)
        sync_row.addStretch(1)
        data_l.addLayout(sync_row)

        btn_row = QHBoxLayout()
        open_dir_btn = QPushButton("Open Data Folder")
        open_dir_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(app_data_dir()))))
        clear_btn = QPushButton("Clear Local Cache...")
        clear_btn.clicked.connect(self.clearCacheRequested.emit)
        btn_row.addWidget(open_dir_btn)
        btn_row.addWidget(clear_btn)
        btn_row.addStretch(1)
        data_l.addLayout(btn_row)
        root.addWidget(data_card)

        # ------------------------------------------------------------------
        # Card 4: 04_NOTIFICATIONS
        # ------------------------------------------------------------------
        notif_card = ChamferedFrame(
            "04_NOTIFICATIONS",
            chamfer=10,
            header_strip=True,
            hazard_stripes=False,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        notif_card.setMinimumWidth(0)
        n_l = QVBoxLayout(notif_card)
        n_l.setContentsMargins(0, 0, 0, 0)
        n_l.setSpacing(8)

        self.notif_enabled = QCheckBox("Enable local desktop notifications while open")
        self.notif_enabled.setChecked(settings.desktop_notifications)
        self.notif_enabled.toggled.connect(lambda _c: self._emit_settings())
        self.notif_shortlist = QCheckBox("Notify when a new session shortlist arrives")
        self.notif_shortlist.setChecked(settings.notify_new_shortlist)
        self.notif_shortlist.toggled.connect(lambda _c: self._emit_settings())
        self.notif_stale = QCheckBox("Notify if snapshot is stale after Cairo close")
        self.notif_stale.setChecked(settings.notify_stale_feed)
        self.notif_stale.toggled.connect(lambda _c: self._emit_settings())
        for cb in (self.notif_enabled, self.notif_shortlist, self.notif_stale):
            n_l.addWidget(cb)
        root.addWidget(notif_card)

        # ------------------------------------------------------------------
        # Card 5: 05_ACCESS_&_DIAGNOSTICS
        # ------------------------------------------------------------------
        sec_card = ChamferedFrame(
            "05_ACCESS_&_DIAGNOSTICS",
            chamfer=10,
            header_strip=True,
            hazard_stripes=False,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        sec_card.setMinimumWidth(0)
        s_l = QVBoxLayout(sec_card)
        s_l.setContentsMargins(0, 0, 0, 0)
        s_l.setSpacing(8)

        node_lbl = QLabel(
            f"Authorized Workstation Node ID: {get_short_node_id()} "
            "(raw tokens, DPAPI blobs & DBs excluded from support exports)"
        )
        node_lbl.setProperty("role", "secondary")
        node_lbl.setWordWrap(True)
        node_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        s_l.addWidget(node_lbl)

        bundle_btn = QPushButton("Preview && Export Redacted Support Bundle...")
        bundle_btn.clicked.connect(self._export_support_bundle)
        s_l.addWidget(bundle_btn, 0, Qt.AlignmentFlag.AlignLeft)
        root.addWidget(sec_card)

        # ------------------------------------------------------------------
        # Card 6: 06_ABOUT_&_UPDATES
        # ------------------------------------------------------------------
        about_card = ChamferedFrame(
            f"06_ABOUT_{APP_NAME.upper()}_&_UPDATES",
            chamfer=10,
            header_strip=True,
            hazard_stripes=False,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        about_card.setMinimumWidth(0)
        a_l = QVBoxLayout(about_card)
        a_l.setContentsMargins(0, 0, 0, 0)
        a_l.setSpacing(8)

        try:
            from PySide6 import __version__ as pyside_ver
        except Exception:
            pyside_ver = "6"
        about_body = QLabel(
            f"Version {app_version()} · Native Windows Qt Widgets (PySide6 {pyside_ver}, Python {sys.version.split()[0]})\n"
            f"Architecture: Offline-resilient read-only cloud projection. Never opens Chromium/WebEngine or triggers "
            f"heavy local model training on app launch.\n"
            f"Third-Party Notices: Qt / PySide6 components licensed under LGPLv3 (bundled alongside packaged distribution)."
        )
        about_body.setProperty("role", "secondary")
        about_body.setWordWrap(True)
        about_body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        a_l.addWidget(about_body)

        self.check_updates_launch_check = QCheckBox("Check GitHub Releases on launch (read-only)")
        self.check_updates_launch_check.setChecked(settings.check_updates_on_launch)
        self.check_updates_launch_check.setAccessibleName("Check GitHub Releases on launch")
        self.check_updates_launch_check.toggled.connect(lambda _c: self._emit_settings())
        a_l.addWidget(self.check_updates_launch_check)

        update_row = QHBoxLayout()
        update_row.setSpacing(8)
        self.check_updates_btn = QPushButton("Check for Updates")
        self.check_updates_btn.setAccessibleName("Check for desktop updates")
        self.check_updates_btn.clicked.connect(self.checkUpdatesRequested.emit)
        update_row.addWidget(self.check_updates_btn)

        self.open_release_btn = QPushButton("Open GitHub Release")
        self.open_release_btn.setIcon(nav_icon("external", COLORS["text_secondary"]))
        self.open_release_btn.setIconSize(nav_icon_size())
        self.open_release_btn.setAccessibleName("Open GitHub Release page")
        self.open_release_btn.clicked.connect(self._open_release_url)
        self.open_release_btn.hide()
        update_row.addWidget(self.open_release_btn)
        update_row.addStretch(1)
        a_l.addLayout(update_row)

        self.update_status_label = QLabel(
            f"Current version: v{app_version()} · Manual check only unless enabled above."
        )
        self.update_status_label.setProperty("role", "secondary")
        self.update_status_label.setWordWrap(True)
        self.update_status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.update_status_label.setAccessibleName("Desktop update status")
        a_l.addWidget(self.update_status_label)

        root.addWidget(about_card)
        root.addStretch(1)

    def apply_settings(self, settings: DesktopSettings) -> None:
        self._settings = settings
        for w in (
            self.density_combo,
            self.scale_combo,
            self.chart_theme_combo,
            self.reduced_motion_check,
            self.touch_check,
            self.shadow_default_check,
            self.refresh_combo,
            self.notif_enabled,
            self.notif_shortlist,
            self.notif_stale,
            self.check_updates_launch_check,
        ):
            w.blockSignals(True)
        try:
            self.density_combo.setCurrentText(settings.density)
            best_idx = min(range(len(self._scales)), key=lambda i: abs(self._scales[i][1] - settings.text_scale))
            self.scale_combo.setCurrentIndex(best_idx)
            best_ct = next(
                (i for i, (_lbl, key) in enumerate(self._chart_themes) if key == settings.chart_theme),
                0,
            )
            self.chart_theme_combo.setCurrentIndex(best_ct)
            self.reduced_motion_check.setChecked(bool(settings.reduced_motion))
            self.touch_check.setChecked(bool(settings.touch_friendly))
            self.shadow_default_check.setChecked(bool(settings.show_shadow_plans_default))
            best_r = min(
                range(len(self._intervals)),
                key=lambda i: abs(self._intervals[i][1] - settings.auto_refresh_minutes),
            )
            self.refresh_combo.setCurrentIndex(best_r)
            self.notif_enabled.setChecked(bool(settings.desktop_notifications))
            self.notif_shortlist.setChecked(bool(settings.notify_new_shortlist))
            self.notif_stale.setChecked(bool(settings.notify_stale_feed))
            self.check_updates_launch_check.setChecked(bool(settings.check_updates_on_launch))
        finally:
            for w in (
                self.density_combo,
                self.scale_combo,
                self.chart_theme_combo,
                self.reduced_motion_check,
                self.touch_check,
                self.shadow_default_check,
                self.refresh_combo,
                self.notif_enabled,
                self.notif_shortlist,
                self.notif_stale,
                self.check_updates_launch_check,
            ):
                w.blockSignals(False)

    def set_pat_configured(self, configured: bool) -> None:
        self._pat_configured = bool(configured)
        self.pat_status_badge.set_badge(
            "PAT STORED (DPAPI)" if self._pat_configured else "NO PAT CONFIGURED",
            variant="silver" if self._pat_configured else "muted",
        )
        self.pat_test_btn.setEnabled(self._pat_configured)
        self.pat_clear_btn.setEnabled(self._pat_configured)
        if not self._pat_configured:
            self.pat_status_label.setText(
                "STATUS: NO TOKEN STORED — PASTE A FINE-GRAINED PAT TO ENABLE 06_OPERATIONS CLOUD DISPATCH."
            )
        elif not self.pat_status_label.text() or "NO TOKEN STORED" in self.pat_status_label.text():
            self.pat_status_label.setText(
                "STATUS: DPAPI-ENCRYPTED PAT STORED LOCALLY (NEVER ECHOED OR LOGGED)."
            )

    def set_pat_testing(self, testing: bool) -> None:
        busy = bool(testing)
        self.pat_test_btn.setEnabled(not busy and self._pat_configured)
        self.pat_test_btn.setText("Testing..." if busy else "Test PAT")
        if busy:
            self.pat_status_label.setText("VERIFYING STORED DPAPI PAT AGAINST GITHUB ACTIONS API...")

    def update_pat_test_status(self, result: dict[str, Any]) -> None:
        self.pat_test_btn.setEnabled(self._pat_configured)
        self.pat_test_btn.setText("Test PAT")
        ok = bool(result.get("ok"))
        msg = redact_secrets(str(result.get("message") or ("PAT verified." if ok else "PAT check failed.")))
        self.pat_status_label.setText(f"{'VERIFIED' if ok else 'CHECK RESULT'}: {msg}")

    def _on_save_pat_clicked(self) -> None:
        token = self.pat_input.text().strip()
        if not token:
            self.pat_status_label.setText("ENTER A GITHUB PAT BEFORE SAVING.")
            self.pat_input.setFocus()
            return
        if any(ch.isspace() or ord(ch) < 32 for ch in token):
            self.pat_status_label.setText("GITHUB PAT CANNOT CONTAIN WHITESPACE OR CONTROL CHARACTERS.")
            self.pat_input.clear()
            return
        self.pat_input.clear()
        self.patSaveRequested.emit(token)

    def _on_test_pat_clicked(self) -> None:
        self.set_pat_testing(True)
        self.patTestRequested.emit()

    def _on_clear_pat_clicked(self) -> None:
        self.pat_input.clear()
        self.patClearRequested.emit()

    def update_snapshot(self, snapshot: dict[str, Any] | None) -> None:
        self._snapshot = snapshot

    def set_update_checking(self, checking: bool) -> None:
        self.check_updates_btn.setEnabled(not checking)
        self.check_updates_btn.setText("Checking..." if checking else "Check for Updates")
        if checking:
            self.update_status_label.setText("Checking GitHub Releases...")

    def update_release_status(self, result: dict[str, Any]) -> None:
        self.check_updates_btn.setEnabled(True)
        self.check_updates_btn.setText("Check for Updates")
        safe_url = validate_release_url(result.get("release_url"))
        self._release_url = safe_url

        status = result.get("status")
        if status == "update_available" and safe_url:
            latest_tag = str(result.get("latest_tag") or "").strip()
            installed = str(result.get("current_version") or app_version()).strip()
            self.update_status_label.setText(
                f"Update available: {latest_tag} (installed v{installed}). Manual download on GitHub."
            )
            self.open_release_btn.setText(f"Open {latest_tag} Release")
            self.open_release_btn.show()
        elif status == "up_to_date":
            self.update_status_label.setText(
                str(result.get("status_text") or f"Up to date (v{app_version()})")
            )
            if safe_url:
                self.open_release_btn.setText("View Latest Release")
                self.open_release_btn.show()
            else:
                self.open_release_btn.hide()
        else:
            self._release_url = None
            self.update_status_label.setText(OFFLINE_STATUS_TEXT)
            self.open_release_btn.hide()

    def _open_release_url(self) -> None:
        valid = validate_release_url(self._release_url)
        if valid:
            QDesktopServices.openUrl(QUrl(valid))

    def _emit_settings(self) -> None:
        self._settings.density = self.density_combo.currentText()
        idx_s = max(0, self.scale_combo.currentIndex())
        self._settings.text_scale = self._scales[idx_s][1]
        idx_ct = max(0, self.chart_theme_combo.currentIndex())
        self._settings.chart_theme = self._chart_themes[idx_ct][1]
        self._settings.reduced_motion = self.reduced_motion_check.isChecked()
        self._settings.touch_friendly = self.touch_check.isChecked()
        self._settings.show_shadow_plans_default = self.shadow_default_check.isChecked()
        self._settings.check_updates_on_launch = self.check_updates_launch_check.isChecked()
        idx_r = max(0, self.refresh_combo.currentIndex())
        self._settings.auto_refresh_minutes = self._intervals[idx_r][1]
        self._settings.desktop_notifications = self.notif_enabled.isChecked()
        self._settings.notify_new_shortlist = self.notif_shortlist.isChecked()
        self._settings.notify_stale_feed = self.notif_stale.isChecked()
        self.settingsApplied.emit(self._settings)

    def _export_support_bundle(self) -> None:
        bundle = {
            "app_version": app_version(),
            "node_id": get_short_node_id(),
            "settings": asdict(self._settings),
            "snapshot_provenance": {
                "source_mode": (self._snapshot or {}).get("source_mode"),
                "price_session": (self._snapshot or {}).get("price_session"),
                "verified_through": (self._snapshot or {}).get("verified_through"),
                "selection_policy": (self._snapshot or {}).get("selection_policy"),
            },
            "log_tail": read_log_tail(80),
        }
        redacted_text = redact_secrets(json.dumps(bundle, indent=2, ensure_ascii=False))

        dlg = QDialog(self)
        dlg.setWindowTitle("Preview Support Diagnostic Bundle (Secrets Redacted)")
        dlg.setMinimumSize(580, 440)
        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(12, 12, 12, 12)
        frame = ChamferedFrame(
            "SUPPORT_BUNDLE // SECRETS REDACTED",
            chamfer=10,
            header_strip=True,
            hazard_stripes=False,
            header_height=26,
            fill_color=COLORS["surface"],
            parent=dlg,
        )
        v = QVBoxLayout(frame)
        v.setContentsMargins(2, 2, 2, 2)
        v.setSpacing(8)
        v.addWidget(QLabel("Inspect the exact contents below before saving to disk:"))
        edit = QPlainTextEdit(redacted_text)
        edit.setReadOnly(True)
        edit.setProperty("mono", True)
        v.addWidget(edit, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(dlg.reject)
        save_btn = QPushButton("Save Bundle JSON...")
        save_btn.setProperty("variant", "primary")
        save_btn.clicked.connect(dlg.accept)
        row.addWidget(cancel_btn)
        row.addWidget(save_btn)
        v.addLayout(row)
        outer.addWidget(frame)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            chosen, _ = QFileDialog.getSaveFileName(
                self,
                "Save Support Bundle",
                str(exports_dir() / "praecursor_support_bundle.json"),
                "JSON Files (*.json)",
            )
            if chosen:
                Path(chosen).write_text(redacted_text, encoding="utf-8")
                self.statusMessage.emit(f"Saved redacted support bundle to {chosen}")
