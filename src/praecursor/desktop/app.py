"""Application bootstrap, Windows AppUserModelID, single-instance focus, and error boundary."""

from __future__ import annotations

import hashlib
import logging
import os
import sys
from typing import Callable, Sequence

from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

from praecursor.desktop import APP_ID, APP_NAME, app_version
from praecursor.desktop.controllers.workspace import WorkspaceController
from praecursor.desktop.main_window import MainWindow
from praecursor.desktop.resources.icons import app_icon
from praecursor.desktop.services.settings import (
    app_data_dir,
    configure_logging,
    load_settings,
    redact_secrets,
)
from praecursor.desktop.theme import apply_theme
from praecursor.desktop.widgets.access_dialog import AccessGateDialog, check_desktop_access


def _set_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def _instance_server_name() -> str:
    digest = hashlib.sha256(str(app_data_dir()).encode("utf-8")).hexdigest()[:16]
    return f"PraecursorEGX_Desktop_{digest}"


def _notify_running_instance(server_name: str) -> bool:
    sock = QLocalSocket()
    sock.connectToServer(server_name)
    if sock.waitForConnected(250):
        sock.write(b"RAISE\n")
        sock.flush()
        sock.waitForBytesWritten(250)
        sock.disconnectFromServer()
        return True
    return False


def _start_instance_server(server_name: str, window: MainWindow) -> QLocalServer:
    QLocalServer.removeServer(server_name)
    server = QLocalServer(window)
    server.listen(server_name)

    def _on_new_connection() -> None:
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()
            if conn is None:
                continue
            conn.waitForReadyRead(200)
            conn.close()
            if window.isMinimized():
                window.showNormal()
            window.raise_()
            window.activateWindow()

    server.newConnection.connect(_on_new_connection)
    return server


def main(
    argv: Sequence[str] | None = None,
    *,
    access_checker: Callable[[], bool] | None = None,
    gate_factory: Callable[[], object] | None = None,
) -> int:
    """Launch the native Praecursor Windows desktop application."""
    _set_windows_app_id()
    log_path = configure_logging()
    log = logging.getLogger("praecursor.desktop.app")

    args = list(argv) if argv is not None else sys.argv
    app = QApplication.instance()
    owns_app = app is None
    if app is None:
        app = QApplication(args)

    app.setApplicationName(APP_NAME)
    app.setOrganizationName("Praecursor")
    app.setApplicationVersion(app_version())
    app.setWindowIcon(app_icon())

    server_name = _instance_server_name()
    if os.environ.get("PRAECURSOR_ALLOW_MULTI") != "1" and _notify_running_instance(server_name):
        log.info("Focused existing Praecursor desktop window.")
        return 0

    settings, recovery_notice = load_settings()
    apply_theme(
        app,
        density_name=settings.density,
        text_scale=settings.text_scale,
        touch_friendly=settings.touch_friendly,
    )

    checker = access_checker or check_desktop_access
    if not checker():
        gate = gate_factory() if gate_factory is not None else AccessGateDialog()
        accepted = gate.exec()
        if hasattr(gate, "deleteLater"):
            gate.deleteLater()
        app.processEvents()
        del gate
        if accepted != AccessGateDialog.DialogCode.Accepted:
            return 0

    window = None
    _server = None
    controller = None
    try:
        controller = WorkspaceController()
        controller.apply_settings(settings)
        window = MainWindow(settings, controller, startup_notice=recovery_notice)
        _server = _start_instance_server(server_name, window)
        controller.load_cached_startup()
        window.show()
        if os.environ.get("PRAECURSOR_SKIP_INITIAL_FETCH") != "1":
            QTimer.singleShot(80, controller.refresh_all)
            if controller.halan_client.has_tokens():
                QTimer.singleShot(250, lambda: controller.refresh_live_market(force=False))
            if settings.check_updates_on_launch:
                QTimer.singleShot(1500, controller.check_for_updates)
    except Exception as exc:
        log.exception("Desktop startup failed")
        QMessageBox.critical(
            None,
            "Praecursor — Startup Error",
            f"Praecursor could not open the desktop workspace.\n\nDetails: {redact_secrets(str(exc))}\n"
            f"Logs: {log_path}",
        )
        return 1

    if owns_app:
        rc = app.exec()
        import gc

        from praecursor.desktop.resources.icons import clear_icon_caches

        if _server is not None:
            _server.close()
        if window is not None:
            window.deleteLater()
        if controller is not None:
            controller.deleteLater()
        clear_icon_caches()
        app.processEvents()
        del window, _server, controller
        gc.collect()
        return rc
    return 0
