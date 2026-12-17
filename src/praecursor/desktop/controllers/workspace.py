"""Coalesced background refresh controller for Praecursor Desktop."""

from __future__ import annotations

import logging
import os
import threading
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from praecursor.desktop.services.claude_telda_bridge import (
    LocalBlotterStore,
    TradeTicket,
    build_claude_deeplink,
    build_telda_claude_prompt,
    dispatch_ticket_via_cli,
    probe_claude_bridge as _probe_claude_bridge_fn,
    validate_claude_url,
    validate_ticket,
)
from praecursor.desktop.services.halan_live import (
    HalanAuthError,
    HalanLiveClient,
    HalanLiveError,
    HalanRateLimitError,
    HalanWafBackoffError,
    is_symbol_otc,
)
from praecursor.desktop.services.intraday_scalp import (
    IntradayShadowLedger,
    ScalpConfig,
    build_sniper_watchlist,
    evaluate_intraday_scalp,
)
from praecursor.desktop.services.news import NewsDataService
from praecursor.desktop.services.operations import OperationsService
from praecursor.desktop.services.scan_launcher import (
    DAILY_SCAN_WORKFLOW,
    POLL_INTERVAL_MS,
    ScanLauncherService,
)
from praecursor.desktop.services.settings import DesktopSettings, redact_secrets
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
    liveOverviewUpdated = Signal(dict)
    sniperWatchlistUpdated = Signal(list)
    liveQuotesUpdated = Signal(dict)
    liveSecurityLoaded = Signal(dict)
    halanAuthUpdated = Signal(dict)
    claudeBridgeUpdated = Signal(dict)
    blotterUpdated = Signal(dict)
    ticketDispatched = Signal(dict)

    def __init__(
        self,
        workspace_service: WorkspaceDataService | None = None,
        news_service: NewsDataService | None = None,
        operations_service: OperationsService | None = None,
        parent: QObject | None = None,
        *,
        update_service: ReleaseUpdateService | None = None,
        scan_launcher_service: ScanLauncherService | None = None,
        halan_client: HalanLiveClient | None = None,
        shadow_ledger: IntradayShadowLedger | None = None,
        blotter_store: LocalBlotterStore | None = None,
    ) -> None:
        super().__init__(parent)
        self.workspace_service = workspace_service or WorkspaceDataService()
        self.news_service = news_service or NewsDataService()
        self.operations_service = operations_service or OperationsService()
        self.update_service = update_service or ReleaseUpdateService()
        self.scan_launcher_service = scan_launcher_service or ScanLauncherService()
        self.halan_client = halan_client or HalanLiveClient()
        self.shadow_ledger = shadow_ledger or IntradayShadowLedger()
        self.blotter_store = blotter_store or LocalBlotterStore()

        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(4)
        self._closing = False
        self._minimized = False
        self._halan_cancel_event = threading.Event()
        self._latest_snapshot: dict[str, Any] | None = None
        self._settings: DesktopSettings = DesktopSettings()
        self._live_market_open: dict[str, Any] | None = None
        self._live_activity: dict[str, Any] | None = None
        self._live_indices: list[dict[str, Any]] | None = None
        self._live_quotes_by_symbol: dict[str, dict[str, Any]] = {}
        self._live_quotes_by_isin: dict[str, dict[str, Any]] = {}
        self._pending_security_query: str | None = None

        task_kinds = (
            "workspace",
            "news",
            "operations",
            "updates",
            "pat_test",
            "scan_dispatch",
            "scan_poll",
            "halan_oauth",
            "halan_test",
            "halan_market",
            "halan_security",
            "claude_probe",
            "claude_dispatch",
        )
        self._latest_id = {k: 0 for k in task_kinds}
        self._in_flight = {k: False for k in task_kinds}
        self._queued_force = {k: False for k in task_kinds}

        self._auto_timer = QTimer(self)
        self._auto_timer.timeout.connect(self._on_auto_refresh)
        self._auto_minutes = 15

        self._live_poll_seconds = 45
        self._live_poll_timer = QTimer(self)
        self._live_poll_timer.setInterval(self._live_poll_seconds * 1000)
        self._live_poll_timer.timeout.connect(self._on_live_poll_timer)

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
            self._latest_snapshot = snap
            self.workspaceLoaded.emit(snap)
        news = self.news_service.read_cached_only()
        if news is not None:
            self.newsLoaded.emit(news)
        ops = self.operations_service.read_cached_only()
        self.operationsLoaded.emit(ops)
        return snap, news, ops

    def apply_settings(self, settings: DesktopSettings) -> None:
        self._settings = settings
        self.set_auto_refresh_minutes(getattr(settings, "auto_refresh_minutes", 15))
        self.set_live_poll_seconds(getattr(settings, "halan_poll_seconds", 45))

    def set_auto_refresh_minutes(self, minutes: int) -> None:
        self._auto_minutes = max(0, min(120, int(minutes)))
        self._sync_timer()

    def set_live_poll_seconds(self, seconds: int) -> None:
        self._live_poll_seconds = max(30, min(300, int(seconds)))
        self._live_poll_timer.setInterval(self._live_poll_seconds * 1000)
        self._sync_live_timer()

    def set_window_minimized(self, minimized: bool) -> None:
        self._minimized = bool(minimized)
        self._sync_timer()
        self._sync_live_timer()

    def _sync_timer(self) -> None:
        self._auto_timer.stop()
        if self._closing or self._minimized or self._auto_minutes <= 0:
            return
        self._auto_timer.start(self._auto_minutes * 60 * 1000)

    def _sync_live_timer(self) -> None:
        self._live_poll_timer.stop()
        if self._closing or self._minimized:
            return
        if os.environ.get("PRAECURSOR_SKIP_INITIAL_FETCH") == "1":
            return
        if not self.halan_client.has_tokens():
            return
        if not bool((self._live_market_open or {}).get("isOpen")):
            return
        self._live_poll_timer.start(self._live_poll_seconds * 1000)

    def _on_auto_refresh(self) -> None:
        if not self._closing and not self._minimized:
            self.refresh_all(force=False)

    def _on_live_poll_timer(self) -> None:
        if self._closing or self._minimized:
            return
        if os.environ.get("PRAECURSOR_SKIP_INITIAL_FETCH") == "1":
            return
        if not self.halan_client.has_tokens():
            self._sync_live_timer()
            return
        if not bool((self._live_market_open or {}).get("isOpen")):
            self._sync_live_timer()
            return
        self.refresh_live_market(force=False)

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

    # ------------------------------------------------------------------
    # Wave-2A: Live Halan Borsa, Intraday Scalp & Claude->Telda Bridge
    # ------------------------------------------------------------------

    def _build_scalp_config(self) -> ScalpConfig:
        return ScalpConfig(
            target_net_pct=float(getattr(self._settings, "scalp_target_net_pct", 3.5)),
            stop_pct=float(getattr(self._settings, "scalp_stop_pct", 1.75)),
        )

    def _current_market_open_flag(self, default: bool = True) -> bool:
        if isinstance(self._live_market_open, dict) and "isOpen" in self._live_market_open:
            return bool(self._live_market_open.get("isOpen"))
        return default

    def _find_eod_signal(self, symbol: str) -> dict[str, Any] | None:
        snap = self._latest_snapshot
        if not isinstance(snap, dict):
            return None
        target = str(symbol or "").strip().split(".")[0].upper()
        for row in snap.get("signals") or ():
            if isinstance(row, dict):
                sym = str(row.get("symbol") or "").strip().split(".")[0].upper()
                if sym == target:
                    return row
        return None

    def connect_halan_oauth(self) -> None:
        if self._closing:
            return
        self._halan_cancel_event.clear()
        self._start_task(
            "halan_oauth",
            True,
            lambda: self.halan_client.start_oauth_login(
                timeout_seconds=180.0,
                cancel_event=self._halan_cancel_event,
            ),
            quiet=True,
        )

    def test_halan_connection(self) -> None:
        if self._closing:
            return
        if not self.halan_client.has_tokens():
            self.halanAuthUpdated.emit(
                {
                    "connected": False,
                    "status": "DISCONNECTED",
                    "message": "No Halan OAuth session stored. Click Connect Halan OAuth.",
                    "expires_at": None,
                }
            )
            return

        def _probe() -> dict[str, Any]:
            ts = self.halan_client.token_status()
            try:
                mkt = self.halan_client.is_market_open()
                return {
                    "connected": True,
                    "status": "CONNECTED",
                    "message": f"Halan live feed OK (EGX {'OPEN' if mkt.get('isOpen') else 'CLOSED'}).",
                    "expires_at": ts.get("expires_at"),
                    "market_open": mkt,
                }
            except HalanWafBackoffError as exc:
                return {
                    "connected": bool(ts.get("connected")),
                    "status": "BACKOFF",
                    "message": redact_secrets(str(exc)),
                    "expires_at": ts.get("expires_at"),
                }
            except HalanAuthError as exc:
                return {
                    "connected": False,
                    "status": "AUTH_REQUIRED",
                    "message": redact_secrets(str(exc)),
                    "expires_at": ts.get("expires_at"),
                }
            except (HalanLiveError, Exception) as exc:
                return {
                    "connected": False,
                    "status": "OFFLINE",
                    "message": redact_secrets(str(exc)),
                    "expires_at": ts.get("expires_at"),
                }

        self._start_task("halan_test", True, _probe, quiet=True)

    def disconnect_halan(self) -> None:
        self.halan_client.clear_tokens()
        if hasattr(self.halan_client, "waf") and hasattr(self.halan_client.waf, "reset"):
            self.halan_client.waf.reset()
        self._live_poll_timer.stop()
        self._live_market_open = None
        self._live_activity = None
        self._live_indices = None
        self.halanAuthUpdated.emit(
            {
                "connected": False,
                "status": "DISCONNECTED",
                "message": "Halan OAuth session cleared from DPAPI vault.",
                "expires_at": None,
            }
        )
        self.liveOverviewUpdated.emit(
            {
                "market_open": None,
                "activity": None,
                "indices": [],
                "halan_status": "OFFLINE",
            }
        )

    def refresh_live_market(self, force: bool = False) -> None:
        if self._closing:
            return
        if not self.halan_client.has_tokens():
            self._live_market_open = None
            self._sync_live_timer()
            self.liveOverviewUpdated.emit(
                {
                    "market_open": None,
                    "activity": None,
                    "indices": [],
                    "halan_status": "OFFLINE",
                }
            )
            self.halanAuthUpdated.emit(
                {
                    "connected": False,
                    "status": "DISCONNECTED",
                    "message": "Halan OAuth not connected.",
                    "expires_at": None,
                }
            )
            return
        if not force and os.environ.get("PRAECURSOR_SKIP_INITIAL_FETCH") == "1":
            return

        def _fetch_market() -> dict[str, Any]:
            if self._halan_cancel_event.is_set() or self._closing:
                return {"cancelled": True}
            ts = self.halan_client.token_status()
            try:
                market_open = self.halan_client.is_market_open()
                if self._halan_cancel_event.is_set() or self._closing:
                    return {"cancelled": True}
                activity = self.halan_client.get_market_activity()
                if self._halan_cancel_event.is_set() or self._closing:
                    return {"cancelled": True}
                indices = self.halan_client.get_index_snapshot()

                try:
                    t0_isins = self.halan_client.get_t0_eligible_isins()
                except (HalanAuthError, HalanWafBackoffError):
                    raise
                except Exception:
                    t0_isins = frozenset()

                symbol_cache = (
                    self.halan_client.get_cached_symbols()
                    if hasattr(self.halan_client, "get_cached_symbols")
                    else {}
                )
                watchlist_meta = build_sniper_watchlist(
                    self._latest_snapshot,
                    custom_symbols=getattr(self._settings, "custom_watchlist", ()),
                    t0_isins=t0_isins,
                    symbol_cache=symbol_cache,
                    excluded_symbols=getattr(self._settings, "excluded_symbols", None) or (),
                    max_size=20,
                )

                # Resolve missing ISINs strictly from local cache + seed map (no bulk WAF calls)
                isin_to_symbol: dict[str, str] = {}
                isins_to_fetch: list[str] = []
                for item in watchlist_meta:
                    sym = str(item.get("symbol") or "").strip().upper()
                    isin = str(item.get("isin") or "").strip().upper()
                    if not isin and sym and hasattr(self.halan_client, "resolve_symbol"):
                        resolved = self.halan_client.resolve_symbol(sym, allow_network=False)
                        if isinstance(resolved, dict) and resolved.get("isin"):
                            isin = str(resolved["isin"]).strip().upper()
                            item["isin"] = isin
                            if not item.get("company"):
                                item["company"] = str(
                                    resolved.get("company") or resolved.get("engName") or ""
                                ).strip()
                            if resolved.get("is_otc"):
                                item["is_otc"] = True
                            if t0_isins:
                                item["is_t0_eligible"] = (not item["is_otc"]) and (isin in t0_isins)
                    if isin and not item.get("is_otc"):
                        isin_to_symbol.setdefault(isin, sym)
                        if isin not in isins_to_fetch:
                            isins_to_fetch.append(isin)

                quotes_by_isin: dict[str, dict[str, Any]] = {}
                if isins_to_fetch:
                    try:
                        quotes_by_isin = self.halan_client.get_stock_quotes(isins_to_fetch[:20])
                    except HalanRateLimitError:
                        quotes_by_isin = dict(self._live_quotes_by_isin)

                quotes_by_symbol: dict[str, dict[str, Any]] = {}
                for isin_code, quote in quotes_by_isin.items():
                    if not isinstance(quote, dict):
                        continue
                    sym = isin_to_symbol.get(isin_code, "").upper()
                    if sym:
                        q_copy = dict(quote)
                        q_copy.setdefault("symbol", sym)
                        quotes_by_symbol[sym] = q_copy

                scalp_cfg = self._build_scalp_config()
                is_open_bool = bool((market_open or {}).get("isOpen"))
                sniper_watchlist: list[dict[str, Any]] = []
                for item in watchlist_meta:
                    sym = str(item.get("symbol") or "").upper()
                    isin_code = str(item.get("isin") or "").upper()
                    quote = quotes_by_isin.get(isin_code) or quotes_by_symbol.get(sym)
                    sig = evaluate_intraday_scalp(
                        sym,
                        isin_code,
                        quote,
                        order_book=None,
                        tape=None,
                        market_activity=activity,
                        company=str(item.get("company") or ""),
                        is_open=is_open_bool,
                        is_t0_eligible=bool(item.get("is_t0_eligible", True)),
                        is_otc=bool(item.get("is_otc", False)),
                        eod_score=item.get("eod_score"),
                        config=scalp_cfg,
                    )
                    sniper_watchlist.append(sig.to_dict())

                return {
                    "ok": True,
                    "market_open": market_open,
                    "activity": activity,
                    "indices": indices,
                    "halan_status": "CONNECTED",
                    "quotes_by_symbol": quotes_by_symbol,
                    "quotes_by_isin": quotes_by_isin,
                    "sniper_watchlist": sniper_watchlist,
                    "token_status": ts,
                }
            except HalanWafBackoffError as exc:
                return {
                    "ok": False,
                    "status": "BACKOFF",
                    "message": redact_secrets(str(exc)),
                    "token_status": self.halan_client.token_status(),
                }
            except HalanAuthError as exc:
                return {
                    "ok": False,
                    "status": "AUTH_REQUIRED",
                    "message": redact_secrets(str(exc)),
                    "token_status": self.halan_client.token_status(),
                }
            except (HalanLiveError, Exception) as exc:
                return {
                    "ok": False,
                    "status": "OFFLINE",
                    "message": redact_secrets(str(exc)),
                    "token_status": self.halan_client.token_status(),
                }

        self._start_task("halan_market", force, _fetch_market, quiet=True)

    def lookup_live_security(self, query: str) -> None:
        if self._closing:
            return
        clean_q = str(query or "").strip()
        if not clean_q:
            return
        if not self.halan_client.has_tokens():
            self.halanAuthUpdated.emit(
                {
                    "connected": False,
                    "status": "DISCONNECTED",
                    "message": "Halan OAuth not connected.",
                    "expires_at": None,
                }
            )
            self.refreshError.emit("halan_security", "Halan OAuth not connected.")
            return
        if self._in_flight["halan_security"]:
            self._pending_security_query = clean_q
            self._queued_force["halan_security"] = True
            return

        def _fetch_security(q: str = clean_q) -> dict[str, Any]:
            if self._halan_cancel_event.is_set() or self._closing:
                return {"cancelled": True}
            eod_row = self._find_eod_signal(q)
            eod_company = str(eod_row.get("company") or "").strip() if isinstance(eod_row, dict) else None
            eod_score = (
                eod_row.get("next_day_score", eod_row.get("opportunity_score"))
                if isinstance(eod_row, dict)
                else None
            )

            meta = self.halan_client.resolve_symbol(q, company_name=eod_company or None)
            if not isinstance(meta, dict) or not meta.get("isin"):
                raise HalanLiveError(f"Symbol '{q}' could not be resolved on Halan.")

            symbol = str(meta.get("symbol") or q.split(".")[0]).strip().upper()
            isin = str(meta.get("isin") or "").strip().upper()

            try:
                quote = self.halan_client.get_stock_quote(isin, allow_cache=True)
            except HalanRateLimitError:
                quote = self._live_quotes_by_isin.get(isin)

            order_book = self.halan_client.get_order_book(isin)
            tape = self.halan_client.get_intraday_tape(isin)
            daily_bars = self.halan_client.get_daily_history(isin)

            try:
                bulletins = self.halan_client.get_bulletins(isin=isin)
            except (HalanAuthError, HalanWafBackoffError):
                raise
            except Exception:
                bulletins = []

            try:
                t0_isins = self.halan_client.get_t0_eligible_isins()
            except (HalanAuthError, HalanWafBackoffError):
                raise
            except Exception:
                t0_isins = frozenset()

            is_otc = is_symbol_otc(meta, order_book, tape)
            is_t0_eligible = (not is_otc) and ((isin in t0_isins) if t0_isins else True)
            intraday_bars = list((tape or {}).get("bars") or [])
            scalp_signal = evaluate_intraday_scalp(
                symbol,
                isin,
                quote,
                order_book=order_book,
                tape=tape,
                market_activity=self._live_activity,
                company=str(meta.get("company") or meta.get("engName") or eod_company or ""),
                is_open=self._current_market_open_flag(default=True),
                is_t0_eligible=is_t0_eligible,
                is_otc=is_otc,
                eod_score=eod_score,
                excluded_symbols=getattr(self._settings, "excluded_symbols", None),
                config=self._build_scalp_config(),
            ).to_dict()

            quote_copy = dict(quote) if isinstance(quote, dict) else {}
            if quote_copy:
                quote_copy.setdefault("symbol", symbol)

            return {
                "symbol": symbol,
                "isin": isin,
                "meta": meta,
                "quote": quote_copy,
                "order_book": order_book,
                "tape": tape,
                "intraday_bars": intraday_bars,
                "daily_bars": daily_bars,
                "bulletins": bulletins,
                "scalp_signal": scalp_signal,
                "is_otc": is_otc,
                "is_t0_eligible": is_t0_eligible,
            }

        self._start_task("halan_security", True, _fetch_security, quiet=True)

    def probe_claude_bridge(self) -> None:
        if self._closing:
            return
        self._start_task("claude_probe", True, _probe_claude_bridge_fn, quiet=True)

    def dispatch_web_ticket(self, payload: dict[str, Any]) -> None:
        ticket = TradeTicket.from_dict(payload or {})
        max_egp = float(getattr(self._settings, "max_ticket_egp", 20000.0))
        market_open = bool(payload.get("market_open", self._current_market_open_flag(default=True)))
        require_t0 = bool(payload.get("require_t0_for_scalp", True))
        excluded_syms = getattr(self._settings, "excluded_symbols", None)

        valid, errors = validate_ticket(
            ticket,
            max_order_egp=max_egp,
            market_open=market_open,
            require_t0_for_scalp=require_t0,
            excluded_symbols=excluded_syms,
        )
        if not valid:
            ticket.status = "REJECTED"
            ticket.dispatch_mode = "WEB"
            msg = redact_secrets("; ".join(errors))
            self.ticketDispatched.emit(
                {
                    "mode": "WEB",
                    "ok": False,
                    "message": msg,
                    "url": "",
                    "prompt": "",
                    "ticket": ticket.to_dict(),
                }
            )
            return

        prompt = build_telda_claude_prompt(ticket)
        url = validate_claude_url(build_claude_deeplink(ticket))
        ticket.status = "SENT_WEB"
        ticket.dispatch_mode = "WEB"
        saved = self.blotter_store.save_ticket(ticket)
        self.ticketDispatched.emit(
            {
                "mode": "WEB",
                "ok": True,
                "message": f"Prepared {ticket.side} LIMIT {ticket.symbol} for Claude Web.",
                "url": url,
                "prompt": prompt,
                "ticket": saved,
            }
        )
        self.refresh_blotter()

    def dispatch_cli_ticket(self, payload: dict[str, Any]) -> None:
        if self._closing:
            return
        ticket = TradeTicket.from_dict(payload or {})
        max_egp = float(getattr(self._settings, "max_ticket_egp", 20000.0))
        market_open = bool((payload or {}).get("market_open", self._current_market_open_flag(default=True)))
        require_t0 = bool((payload or {}).get("require_t0_for_scalp", True))
        excluded_syms = getattr(self._settings, "excluded_symbols", None)

        valid, errors = validate_ticket(
            ticket,
            max_order_egp=max_egp,
            market_open=market_open,
            require_t0_for_scalp=require_t0,
            excluded_symbols=excluded_syms,
        )
        if not valid:
            ticket.status = "REJECTED"
            ticket.dispatch_mode = "CLI"
            msg = redact_secrets("; ".join(errors))
            self.ticketDispatched.emit(
                {
                    "mode": "CLI",
                    "ok": False,
                    "message": msg,
                    "url": "",
                    "prompt": "",
                    "ticket": ticket.to_dict(),
                }
            )
            return

        def _dispatch() -> dict[str, Any]:
            return dispatch_ticket_via_cli(
                ticket,
                max_order_egp=max_egp,
                market_open=market_open,
                require_t0_for_scalp=require_t0,
            )

        self._start_task("claude_dispatch", True, _dispatch, quiet=True)

    def log_shadow_signal(self, payload: dict[str, Any]) -> None:
        self.shadow_ledger.record_signal(payload)
        self.refresh_blotter()

    def add_blotter_position(self, payload: dict[str, Any]) -> None:
        self.blotter_store.add_position(payload)
        self.refresh_blotter()

    def close_blotter_position(self, pos_id: str, exit_price: float) -> None:
        self.blotter_store.close_position(pos_id, exit_price)
        self.refresh_blotter()

    def refresh_blotter(self) -> None:
        tickets = self.blotter_store.list_tickets()
        quotes_map = {**self._live_quotes_by_symbol, **self._live_quotes_by_isin}
        pnl = self.blotter_store.compute_portfolio_pnl(quotes_map)
        positions = list(pnl.get("positions") or [])
        shadow_summary = self.shadow_ledger.summary_stats()
        shadow_entries = self.shadow_ledger.list_entries(limit=50)
        self.blotterUpdated.emit(
            {
                "tickets": tickets,
                "positions": positions,
                "pnl": pnl,
                "shadow_summary": shadow_summary,
                "shadow_entries": shadow_entries,
            }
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
                self._latest_snapshot = payload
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
            elif kind == "halan_oauth":
                self._handle_halan_oauth_result(payload)
            elif kind == "halan_test":
                self._handle_halan_test_result(payload)
            elif kind == "halan_market":
                self._handle_halan_market_result(payload)
            elif kind == "halan_security":
                self._handle_halan_security_result(payload)
            elif kind == "claude_probe":
                self.claudeBridgeUpdated.emit(payload)
            elif kind == "claude_dispatch":
                self._handle_claude_dispatch_result(payload)

        if self._queued_force[kind]:
            self._queued_force[kind] = False
            if kind == "workspace":
                self.refresh_workspace(force=True)
            elif kind == "news":
                self.refresh_news(force=True)
            elif kind == "operations":
                self.refresh_operations()
            elif kind == "halan_market":
                self.refresh_live_market(force=True)
            elif kind == "halan_security" and self._pending_security_query:
                next_q = self._pending_security_query
                self._pending_security_query = None
                self.lookup_live_security(next_q)
        self._emit_idle_if_done()

    def _handle_halan_oauth_result(self, payload: dict[str, Any]) -> None:
        ok = bool(payload.get("ok"))
        tok = payload.get("token_status") if isinstance(payload.get("token_status"), dict) else {}
        raw_status = str(payload.get("status") or ("CONNECTED" if ok else "ERROR")).upper()
        if ok:
            status = "CONNECTED"
        elif raw_status == "BACKOFF":
            status = "BACKOFF"
        elif not tok.get("connected"):
            status = "DISCONNECTED"
        else:
            status = raw_status
        msg = redact_secrets(
            str(payload.get("error") or ("Halan OAuth connected." if ok else f"Halan OAuth {raw_status.lower()}."))
        )
        self.halanAuthUpdated.emit(
            {
                "connected": ok,
                "status": status,
                "message": msg,
                "expires_at": tok.get("expires_at"),
            }
        )
        if ok:
            self.refresh_live_market(force=True)

    def _handle_halan_test_result(self, payload: dict[str, Any]) -> None:
        if "market_open" in payload and isinstance(payload["market_open"], dict):
            self._live_market_open = payload["market_open"]
            self._sync_live_timer()
        self.halanAuthUpdated.emit(
            {
                "connected": bool(payload.get("connected")),
                "status": str(payload.get("status") or "OFFLINE"),
                "message": redact_secrets(str(payload.get("message") or "")),
                "expires_at": payload.get("expires_at"),
            }
        )

    def _handle_halan_market_result(self, payload: dict[str, Any]) -> None:
        if payload.get("cancelled"):
            return
        if not payload.get("ok"):
            st = str(payload.get("status") or "OFFLINE")
            ts = payload.get("token_status") if isinstance(payload.get("token_status"), dict) else {}
            self.liveOverviewUpdated.emit(
                {
                    "market_open": self._live_market_open,
                    "activity": self._live_activity,
                    "indices": self._live_indices or [],
                    "halan_status": st,
                }
            )
            self.halanAuthUpdated.emit(
                {
                    "connected": bool(ts.get("connected")) and st != "AUTH_REQUIRED",
                    "status": st,
                    "message": redact_secrets(str(payload.get("message") or st)),
                    "expires_at": ts.get("expires_at"),
                }
            )
            self._sync_live_timer()
            return

        self._live_market_open = payload.get("market_open")
        self._live_activity = payload.get("activity")
        self._live_indices = list(payload.get("indices") or [])
        q_sym = payload.get("quotes_by_symbol")
        if isinstance(q_sym, dict):
            self._live_quotes_by_symbol.update(q_sym)
        q_isin = payload.get("quotes_by_isin")
        if isinstance(q_isin, dict):
            self._live_quotes_by_isin.update(q_isin)

        ts = payload.get("token_status") if isinstance(payload.get("token_status"), dict) else {}
        is_open = bool((self._live_market_open or {}).get("isOpen"))
        self.liveOverviewUpdated.emit(
            {
                "market_open": self._live_market_open,
                "activity": self._live_activity,
                "indices": self._live_indices,
                "halan_status": "CONNECTED",
            }
        )
        self.sniperWatchlistUpdated.emit(list(payload.get("sniper_watchlist") or []))
        self.liveQuotesUpdated.emit(dict(self._live_quotes_by_symbol))
        self.halanAuthUpdated.emit(
            {
                "connected": True,
                "status": "CONNECTED",
                "message": f"Halan live feed active (EGX {'OPEN' if is_open else 'CLOSED'}).",
                "expires_at": ts.get("expires_at"),
            }
        )
        self._sync_live_timer()
        self.refresh_blotter()

    def _handle_halan_security_result(self, payload: dict[str, Any]) -> None:
        if payload.get("cancelled"):
            return
        sym = str(payload.get("symbol") or "").strip().upper()
        isin = str(payload.get("isin") or "").strip().upper()
        quote = payload.get("quote")
        if isinstance(quote, dict) and quote:
            if sym:
                self._live_quotes_by_symbol[sym] = dict(quote)
            if isin:
                self._live_quotes_by_isin[isin] = dict(quote)
        self.liveSecurityLoaded.emit(payload)
        if isinstance(quote, dict) and quote:
            self.liveQuotesUpdated.emit(dict(self._live_quotes_by_symbol))
            self.refresh_blotter()

    def _handle_claude_dispatch_result(self, payload: dict[str, Any]) -> None:
        raw_ticket = payload.get("ticket")
        saved_ticket: dict[str, Any] = {}
        if isinstance(raw_ticket, dict) and raw_ticket:
            saved_ticket = self.blotter_store.save_ticket(raw_ticket)
        ok = bool(payload.get("ok"))
        errors = payload.get("errors") or []
        msg = redact_secrets(
            str(payload.get("response") or "; ".join(errors) or payload.get("status") or "")
        )
        self.ticketDispatched.emit(
            {
                "mode": "CLI",
                "ok": ok,
                "message": msg,
                "url": "",
                "prompt": "",
                "ticket": saved_ticket or (raw_ticket if isinstance(raw_ticket, dict) else {}),
            }
        )
        self.refresh_blotter()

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
            elif kind in ("halan_oauth", "halan_test"):
                self.halanAuthUpdated.emit(
                    {
                        "connected": False,
                        "status": "OFFLINE",
                        "message": redact_secrets(error_text),
                        "expires_at": None,
                    }
                )
            elif kind == "halan_market":
                self.liveOverviewUpdated.emit(
                    {
                        "market_open": self._live_market_open,
                        "activity": self._live_activity,
                        "indices": self._live_indices or [],
                        "halan_status": "OFFLINE",
                    }
                )
                self.refreshError.emit(kind, redact_secrets(error_text))
            elif kind == "halan_security":
                self.refreshError.emit(kind, redact_secrets(error_text))
            elif kind == "claude_probe":
                self.claudeBridgeUpdated.emit(
                    {
                        "cli_found": False,
                        "executable": None,
                        "logged_in": False,
                        "mcp_servers": [],
                        "telda_detected": False,
                        "status": "ERROR",
                        "message": redact_secrets(error_text),
                    }
                )
            elif kind == "claude_dispatch":
                self.ticketDispatched.emit(
                    {
                        "mode": "CLI",
                        "ok": False,
                        "message": redact_secrets(error_text),
                        "url": "",
                        "prompt": "",
                        "ticket": {},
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

    def cancel_all(self) -> None:
        """Cancel all active background tasks and Halan OAuth/live operations."""
        self._halan_cancel_event.set()
        self._pending_security_query = None
        for kind in self._queued_force:
            self._queued_force[kind] = False
        if hasattr(self.workspace_service, "cancel"):
            self.workspace_service.cancel()
        if hasattr(self.update_service, "cancel"):
            self.update_service.cancel()
        if hasattr(self.scan_launcher_service, "cancel"):
            self.scan_launcher_service.cancel()

    def shutdown(self, timeout_ms: int = 2500) -> None:
        """Stop timers, cancel active downloads, and wait cleanly for worker pool tasks before exit."""
        self._closing = True
        self._auto_timer.stop()
        self._live_poll_timer.stop()
        self._scan_poll_timer.stop()
        self.cancel_all()
        self._pool.waitForDone(timeout_ms)
