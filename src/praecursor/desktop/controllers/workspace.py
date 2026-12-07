"""Coalesced background refresh controller for Praecursor Desktop."""

from __future__ import annotations

import logging
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from praecursor.desktop.services.news import NewsDataService
from praecursor.desktop.services.operations import OperationsService
from praecursor.desktop.services.scan_launcher import (
    DAILY_SCAN_WORKFLOW,
    POLL_INTERVAL_MS,
    ScanLauncherService,
)
from praecursor.desktop.services.settings import redact_secrets
from praecursor.desktop.services.updates import OFFLINE_STATUS_TEXT, ReleaseUpdateService
from praecursor.desktop.services.workspace import WorkspaceDataService

_LOG = logging.getLogger("praecursor.desktop.controller")


class _WorkerSignals(QObject):
    finished = Signal(int, str, object)
    failed = Signal(int, str, str)


class _FetchTask(QRunnable):
    def __init__(self, request_id: int, kind: str, fn: Callable[[], Any]) -> None:
        super().__init__()
        self.request_id = request_id
        self.kind = kind
        self.fn = fn
        self.signals = _WorkerSignals()

    def run(self) -> None:
        try:
            result = self.fn()
            self.signals.finished.emit(self.request_id, self.kind, result)
        except Exception as exc:
            _LOG.exception("Background %s task failed", self.kind)
            self.signals.failed.emit(self.request_id, self.kind, f"{exc}")


class WorkspaceController(QObject):
    """Coordinates coalesced background refreshes and auto-refresh scheduling."""

    workspaceLoaded = Signal(dict)
    newsLoaded = Signal(dict)
    operationsLoaded = Signal(dict)
    updatesChecked = Signal(dict)
    patTested = Signal(dict)
    scanStatusUpdated = Signal(dict)
    scanCompleted = Signal(dict)
    refreshStateChanged = Signal(bool, str)
    refreshError = Signal(str, str)

    def __init__(
        self,
        workspace_service: WorkspaceDataService | None = None,
        news_service: NewsDataService | None = None,
        operations_service: OperationsService | None = None,
        parent: QObject | None = None,
        *,
        update_service: ReleaseUpdateService | None = None,
        scan_launcher_service: ScanLauncherService | None = None,
    ) -> None:
        super().__init__(parent)
        self.workspace_service = workspace_service or WorkspaceDataService()
        self.news_service = news_service or NewsDataService()
        self.operations_service = operations_service or OperationsService()
        self.update_service = update_service or ReleaseUpdateService()
        self.scan_launcher_service = scan_launcher_service or ScanLauncherService()

        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(3)
        self._closing = False
        self._minimized = False
        self._latest_id = {
            "workspace": 0,
            "news": 0,
            "operations": 0,
            "updates": 0,
            "pat_test": 0,
            "scan_dispatch": 0,
            "scan_poll": 0,
        }
        self._in_flight = {
            "workspace": False,
            "news": False,
            "operations": False,
            "updates": False,
            "pat_test": False,
            "scan_dispatch": False,
            "scan_poll": False,
        }
        self._queued_force = {
            "workspace": False,
            "news": False,
            "operations": False,
            "updates": False,
            "pat_test": False,
            "scan_dispatch": False,
            "scan_poll": False,
        }

        self._auto_timer = QTimer(self)
        self._auto_timer.timeout.connect(self._on_auto_refresh)
        self._auto_minutes = 15

        self._scan_poll_timer = QTimer(self)
        self._scan_poll_timer.setInterval(POLL_INTERVAL_MS)
        self._scan_poll_timer.timeout.connect(self._poll_active_scan)
        self._tracked_scan_run_id: int | None = None
        self._tracked_scan_workflow: str = DAILY_SCAN_WORKFLOW
        self._tracked_scan_dry_run: bool = False
        self._tracked_scan_dispatched_at: str | None = None
        self._tracked_scan_locked: bool = False
        self._scan_consecutive_errors: int = 0

    def load_cached_startup(self) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any]]:
        """Read locally cached snapshot, news, and operations synchronously (<50ms)."""
        snap = self.workspace_service.read_cached_only()
        if snap is not None:
            self.workspaceLoaded.emit(snap)
        news = self.news_service.read_cached_only()
        if news is not None:
            self.newsLoaded.emit(news)
        ops = self.operations_service.read_cached_only()
        self.operationsLoaded.emit(ops)
        return snap, news, ops

    def set_auto_refresh_minutes(self, minutes: int) -> None:
        self._auto_minutes = max(0, min(120, int(minutes)))
        self._sync_timer()

    def set_window_minimized(self, minimized: bool) -> None:
        self._minimized = bool(minimized)
        self._sync_timer()

    def _sync_timer(self) -> None:
        self._auto_timer.stop()
        if self._closing or self._minimized or self._auto_minutes <= 0:
            return
        self._auto_timer.start(self._auto_minutes * 60 * 1000)

    def _on_auto_refresh(self) -> None:
        if not self._closing and not self._minimized:
            self.refresh_all(force=False)

    def refresh_all(self, *, force: bool = False) -> None:
        self.refresh_workspace(force=force)
        self.refresh_news(force=force)

    def refresh_workspace(self, *, force: bool = False) -> None:
        if not self._closing and hasattr(self.workspace_service, "reset_cancel"):
            self.workspace_service.reset_cancel()
        self._start_task("workspace", force, lambda: self.workspace_service.fetch_snapshot(force=force))

    def refresh_news(self, *, force: bool = False) -> None:
        self._start_task("news", force, lambda: self.news_service.fetch_news(force=force))

    def refresh_operations(self) -> None:
        self._start_task("operations", True, self.operations_service.fetch_runs)

    def check_for_updates(self) -> None:
        if not self._closing and hasattr(self.update_service, "reset_cancel"):
            self.update_service.reset_cancel()
        self._start_task("updates", False, self.update_service.check_for_updates, quiet=True)

    def test_dispatch_pat(self) -> None:
        if self._closing:
            return
        if hasattr(self.scan_launcher_service, "reset_cancel"):
            self.scan_launcher_service.reset_cancel()
        self._start_task("pat_test", False, self.scan_launcher_service.test_pat, quiet=True)

    def fire_cloud_scan(self, *, dry_run: bool = False) -> None:
        if self._closing:
            return
        if hasattr(self.scan_launcher_service, "reset_cancel"):
            self.scan_launcher_service.reset_cancel()
        self._start_task(
            "scan_dispatch",
            False,
            lambda dr=bool(dry_run): self.scan_launcher_service.dispatch_daily_scan(dry_run=dr),
            quiet=True,
        )

    def check_active_cloud_scan(self) -> None:
        if self._closing or self._scan_poll_timer.isActive():
            return
        if hasattr(self.scan_launcher_service, "reset_cancel"):
            self.scan_launcher_service.reset_cancel()
        self._start_task("scan_poll", False, self.scan_launcher_service.check_active_db_writers, quiet=True)

    def attach_active_scan(
        self,
        run_id: int,
        *,
        workflow: str = DAILY_SCAN_WORKFLOW,
        dry_run: bool = False,
        locked: bool = True,
    ) -> None:
        if self._closing:
            return
        run_int = int(run_id)
        if self._tracked_scan_run_id == run_int and self._scan_poll_timer.isActive():
            return
        if hasattr(self.scan_launcher_service, "reset_cancel"):
            self.scan_launcher_service.reset_cancel()
        self._tracked_scan_run_id = run_int
        self._tracked_scan_workflow = str(workflow or DAILY_SCAN_WORKFLOW)
        self._tracked_scan_dry_run = bool(dry_run)
        self._tracked_scan_dispatched_at = None
        self._tracked_scan_locked = bool(locked)
        self._scan_consecutive_errors = 0
        self._scan_poll_timer.start(POLL_INTERVAL_MS)
        self._poll_active_scan()

    def _poll_active_scan(self) -> None:
        if self._closing or not self._scan_poll_timer.isActive():
            return
        run_id = self._tracked_scan_run_id
        workflow = self._tracked_scan_workflow
        dispatched_after = self._tracked_scan_dispatched_at
        dry_run = self._tracked_scan_dry_run
        self._start_task(
            "scan_poll",
            False,
            lambda: self.scan_launcher_service.poll_run_progress(
                run_id=run_id,
                workflow=workflow,
                dispatched_after=dispatched_after,
                dry_run=dry_run,
            ),
            quiet=True,
        )

    def _start_task(self, kind: str, force: bool, fn: Callable[[], Any], *, quiet: bool = False) -> None:
        if self._closing:
            return
        if self._in_flight[kind]:
            if force:
                self._queued_force[kind] = True
            return
        self._in_flight[kind] = True
        self._latest_id[kind] += 1
        req_id = self._latest_id[kind]
        if not quiet:
            self.refreshStateChanged.emit(True, f"Refreshing {kind}...")

        task = _FetchTask(req_id, kind, fn)
        task.signals.finished.connect(self._handle_finished)
        task.signals.failed.connect(self._handle_failed)
        self._pool.start(task)

    def _handle_finished(self, req_id: int, kind: str, payload: Any) -> None:
        self._in_flight[kind] = False
        if self._closing:
            return
        if req_id == self._latest_id[kind] and isinstance(payload, dict):
            if kind == "workspace":
                self.workspaceLoaded.emit(payload)
            elif kind == "news":
                self.newsLoaded.emit(payload)
            elif kind == "operations":
                self.operationsLoaded.emit(payload)
            elif kind == "updates":
                self.updatesChecked.emit(payload)
            elif kind == "pat_test":
                self.patTested.emit(payload)
            elif kind == "scan_dispatch":
                self._handle_scan_dispatch_result(payload)
            elif kind == "scan_poll":
                self._handle_scan_poll_result(payload)

        if self._queued_force[kind]:
            self._queued_force[kind] = False
            if kind == "workspace":
                self.refresh_workspace(force=True)
            elif kind == "news":
                self.refresh_news(force=True)
            elif kind == "operations":
                self.refresh_operations()
        self._emit_idle_if_done()

    def _handle_scan_dispatch_result(self, payload: dict[str, Any]) -> None:
        self.scanStatusUpdated.emit(payload)
        if payload.get("dispatched"):
            self._tracked_scan_run_id = None
            self._tracked_scan_workflow = str(payload.get("workflow") or DAILY_SCAN_WORKFLOW)
            self._tracked_scan_dry_run = bool(payload.get("dry_run"))
            self._tracked_scan_dispatched_at = payload.get("dispatched_at")
            self._tracked_scan_locked = False
            self._scan_consecutive_errors = 0
            self._scan_poll_timer.start(POLL_INTERVAL_MS)
            QTimer.singleShot(1500, self._poll_active_scan)
        elif payload.get("locked") and payload.get("run_id"):
            self.attach_active_scan(
                int(payload["run_id"]),
                workflow=str(payload.get("workflow") or DAILY_SCAN_WORKFLOW),
                dry_run=bool(payload.get("dry_run")),
                locked=True,
            )

    def _handle_scan_poll_result(self, payload: dict[str, Any]) -> None:
        if "stages" not in payload and "active_run" in payload:
            active = payload.get("active_run")
            if payload.get("locked") and isinstance(active, dict) and active.get("run_id"):
                self.attach_active_scan(
                    int(active["run_id"]),
                    workflow=str(active.get("workflow") or DAILY_SCAN_WORKFLOW),
                    dry_run=False,
                    locked=True,
                )
            return

        state_name = str(payload.get("state") or "").lower()
        if state_name == "cancelled":
            self._scan_poll_timer.stop()
            return
        if state_name == "error":
            self._scan_consecutive_errors += 1
            self.scanStatusUpdated.emit(payload)
            if self._scan_consecutive_errors >= 5:
                self._scan_poll_timer.stop()
            return

        self._scan_consecutive_errors = 0
        if payload.get("run_id") is not None:
            self._tracked_scan_run_id = int(payload["run_id"])
        self.scanStatusUpdated.emit(payload)

        if str(payload.get("status") or "").lower() == "completed":
            self._scan_poll_timer.stop()
            self._tracked_scan_run_id = None
            self._tracked_scan_dispatched_at = None
            self._tracked_scan_locked = False
            self.scanCompleted.emit(payload)
            self.refresh_operations()
            if str(payload.get("conclusion") or "").lower() == "success" and not bool(payload.get("dry_run")):
                self.refresh_all(force=True)

    def _handle_failed(self, req_id: int, kind: str, error_text: str) -> None:
        self._in_flight[kind] = False
        self._queued_force[kind] = False
        if self._closing:
            return
        if req_id == self._latest_id[kind]:
            if kind == "updates":
                self.updatesChecked.emit(
                    {
                        "status": "unavailable",
                        "update_available": False,
                        "current_version": None,
                        "latest_tag": None,
                        "release_url": None,
                        "published_at": None,
                        "status_text": OFFLINE_STATUS_TEXT,
                        "detail": redact_secrets(error_text),
                    }
                )
            elif kind == "pat_test":
                self.patTested.emit(
                    {
                        "ok": False,
                        "status": "error",
                        "message": redact_secrets(error_text),
                    }
                )
            elif kind in ("scan_dispatch", "scan_poll"):
                self.scanStatusUpdated.emit(
                    {
                        "state": "error",
                        "error": redact_secrets(error_text),
                    }
                )
            else:
                self.refreshError.emit(kind, error_text)
        self._emit_idle_if_done()

    def _emit_idle_if_done(self) -> None:
        if not any(self._in_flight[k] for k in ("workspace", "news", "operations")):
            self.refreshStateChanged.emit(False, "Ready")

    def clear_caches(self) -> None:
        self.workspace_service.clear_cache()
        self.news_service.clear_cache()
        if self.operations_service.cache_path.exists():
            self.operations_service.cache_path.unlink(missing_ok=True)

    def shutdown(self, timeout_ms: int = 2500) -> None:
        """Stop timers, cancel active downloads, and wait cleanly for worker pool tasks before exit."""
        self._closing = True
        self._auto_timer.stop()
        self._scan_poll_timer.stop()
        if hasattr(self.workspace_service, "cancel"):
            self.workspace_service.cancel()
        if hasattr(self.update_service, "cancel"):
            self.update_service.cancel()
        if hasattr(self.scan_launcher_service, "cancel"):
            self.scan_launcher_service.cancel()
        self._pool.waitForDone(timeout_ms)
