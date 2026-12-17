"""Main native desktop window shell for Praecursor."""

from __future__ import annotations

import logging
import os
from typing import Any

from PySide6.QtCore import QEvent, QRectF, QSize, QTimer, QUrl, Qt
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QDesktopServices,
    QFont,
    QKeySequence,
    QPainter,
    QPen,
    QResizeEvent,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.controllers.workspace import WorkspaceController
from praecursor.desktop.navigation import ROUTE_MAP, ROUTES
from praecursor.desktop.pages.terminal import TerminalPage
from praecursor.desktop.resources.icons import app_icon, nav_icon, nav_icon_size
from praecursor.desktop.services.claude_telda_bridge import (
    build_login_command,
    validate_claude_url,
)
from praecursor.desktop.services.scan_launcher import (
    ACTIVE_RUN_STATUSES,
    DAILY_SCAN_WORKFLOW,
    MODEL_LEARNING_WORKFLOW,
    compute_elapsed_seconds,
)
from praecursor.desktop.services.settings import (
    DesktopSettings,
    clamp_window_geometry,
    redact_secrets,
    save_settings,
)
from praecursor.desktop.services.updates import validate_release_url
from praecursor.desktop.theme import COLORS, apply_theme, heading_font, mono_font
from praecursor.desktop.widgets.command_palette import CommandPalette
from praecursor.desktop.widgets.fui_primitives import draw_hazard_stripes
from praecursor.desktop.widgets.live_tape_strip import LiveTapeStrip
from praecursor.desktop.widgets.navigation_rail import NavigationRail
from praecursor.desktop.widgets.scan_launcher import format_hms
from praecursor.desktop.widgets.session_strip import SessionStrip
from praecursor.desktop.widgets.state_panel import StatePanel

_LOG = logging.getLogger("praecursor.desktop.window")

_ROUTE_TELEMETRY_CODES: dict[str, str] = {
    "terminal": "00_TERMINAL",
    "overview": "01_OVERVIEW",
    "candidates": "02_CANDIDATES",
    "history": "03_HISTORY",
    "research": "04_RESEARCH",
    "news": "05_NEWS",
    "operations": "06_OPERATIONS",
    "settings": "07_CONFIG",
}


class _ArmLaunchButton(QPushButton):
    """Top-right tactical ARM / LAUNCH SCAN trigger framed by diagonal hazard stripes."""

    def __init__(self, label: str = "ARM / LAUNCH SCAN", parent: QWidget | None = None) -> None:
        super().__init__(label, parent)
        self._label = label
        self._live_active = False
        self._hovered = False
        self._pulse_on = True
        self._reduced_motion = False
        self._window_minimized = False
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(650)
        self._pulse_timer.timeout.connect(self._on_pulse_tick)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setMinimumSize(188, 36)
        self.setFixedHeight(36)

    def sizeHint(self) -> QSize:
        return QSize(196, 36)

    def _sync_pulse(self) -> None:
        should_run = (
            self.isVisible()
            and self._live_active
            and not self._reduced_motion
            and not self._window_minimized
        )
        if should_run and not self._pulse_timer.isActive():
            self._pulse_timer.start()
        elif not should_run and self._pulse_timer.isActive():
            self._pulse_timer.stop()
            self._pulse_on = True

    def _on_pulse_tick(self) -> None:
        self._pulse_on = not self._pulse_on
        self.update()

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)
        self._sync_pulse()
        self.update()

    def set_window_minimized(self, minimized: bool) -> None:
        self._window_minimized = bool(minimized)
        self._sync_pulse()

    def set_live_state(self, active: bool, label: str | None = None) -> None:
        self._live_active = bool(active)
        if label is not None:
            self._label = str(label)
        elif self._live_active:
            self._label = "SCAN // LIVE"
        else:
            self._label = "ARM / LAUNCH SCAN"
        self.setText(self._label)
        self._sync_pulse()
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_pulse()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._sync_pulse()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.width() <= 24 or rect.height() <= 12:
            return

        draw_hazard_stripes(painter, rect, stripe_width=6.0, gap_width=6.0)

        inner = rect.adjusted(12.0, 4.0, -12.0, -4.0)
        if self._live_active:
            bg = QColor(COLORS["silver_hover"] if (self._hovered or self._pulse_on) else COLORS["silver_pressed"])
            fg = QColor(COLORS["on_silver"])
            border = QColor(COLORS["silver_hover"] if self._pulse_on else COLORS["border_bright"])
        else:
            bg = QColor(COLORS["surface_hover"] if self._hovered else COLORS["surface"])
            fg = QColor(COLORS["text_primary"])
            border = QColor(COLORS["border_active"] if self._hovered else COLORS["border_bright"])

        painter.fillRect(inner, bg)
        painter.setPen(QPen(border, 1.5 if self._live_active else 1.2))
        painter.drawRect(inner)

        painter.setPen(fg)
        painter.setFont(heading_font(12, weight=QFont.Weight.Bold))
        painter.drawText(inner, Qt.AlignmentFlag.AlignCenter, self._label.upper())

        outer_border = QColor(COLORS["focus_ring"] if (self.hasFocus() or (self._live_active and self._pulse_on)) else COLORS["border_bright"])
        painter.setPen(QPen(outer_border, 2.0 if (self.hasFocus() or self._live_active) else 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)


class MainWindow(QMainWindow):
    """Frameless-free native Windows desktop shell for Praecursor."""

    def __init__(
        self,
        settings: DesktopSettings,
        controller: WorkspaceController,
        *,
        startup_notice: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.controller = controller
        self._snapshot: dict[str, Any] | None = None
        self._news: dict[str, Any] | None = None
        self._operations: dict[str, Any] | None = None
        self._live_market_open: dict[str, Any] | None = None
        self._live_activity: dict[str, Any] | None = None
        self._live_indices: list[dict[str, Any]] = []
        self._route_history: list[str] = []
        self._current_route = settings.last_route if settings.last_route in ROUTE_MAP else "overview"
        self._manual_rail_override: bool | None = None
        self._update_latest_tag: str = ""
        self._update_release_url: str | None = None
        self._scan_started_at: str | None = None
        self._scan_live_active: bool = False
        self._scan_progress: float = 0.0

        self.setWindowTitle("Praecursor — Market Workspace")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(720, 560)

        rect, maximized = clamp_window_geometry(settings.window_geometry)
        self.setGeometry(rect)
        if maximized:
            self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)

        central = QWidget()
        central.setObjectName("centralRoot")
        self.setCentralWidget(central)

        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.rail = NavigationRail(self)
        self.rail.set_touch_friendly(settings.touch_friendly)
        self.rail.set_collapsed(settings.rail_collapsed)
        self.rail.routeSelected.connect(self.navigate_to)
        self.rail.collapseToggled.connect(self._on_manual_rail_toggle)
        root_layout.addWidget(self.rail)

        content_host = QWidget()
        content_layout = QVBoxLayout(content_host)
        content_layout.setContentsMargins(16, 12, 16, 12)
        content_layout.setSpacing(10)
        root_layout.addWidget(content_host, 1)

        # Top Tactical Telemetry Header Bar
        header_bar = QFrame()
        header_bar.setObjectName("topTelemetryHeader")
        header_bar.setStyleSheet(
            f"#topTelemetryHeader {{ background-color: {COLORS['surface']}; "
            f"border: 1px solid {COLORS['divider']}; border-bottom: 1px solid {COLORS['control_border']}; }}"
        )
        header_row = QHBoxLayout(header_bar)
        header_row.setContentsMargins(12, 8, 12, 8)
        header_row.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)

        title_top = QHBoxLayout()
        title_top.setContentsMargins(0, 0, 0, 0)
        title_top.setSpacing(8)
        self.route_code_label = QLabel("01_OVERVIEW //")
        self.route_code_label.setFont(mono_font(12, weight=QFont.Weight.Bold))
        self.route_code_label.setStyleSheet(f"color: {COLORS['text_secondary']}; background: transparent;")
        self.page_title = QLabel("Overview")
        self.page_title.setProperty("role", "pageTitle")
        title_top.addWidget(self.route_code_label)
        title_top.addWidget(self.page_title)
        title_top.addStretch(1)

        self.page_subtitle = QLabel("Morning briefing, verified shortlist, and market trust status")
        self.page_subtitle.setProperty("role", "secondary")
        self.page_subtitle.setWordWrap(True)
        self.page_subtitle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        title_col.addLayout(title_top)
        title_col.addWidget(self.page_subtitle)
        header_row.addLayout(title_col, 1)

        self.search_trigger_btn = QPushButton("CMD  Ctrl+K")
        self.search_trigger_btn.setIcon(nav_icon("search", COLORS["text_secondary"]))
        self.search_trigger_btn.setIconSize(nav_icon_size())
        self.search_trigger_btn.setAccessibleName("Open Quick Switcher Ctrl+K")
        self.search_trigger_btn.clicked.connect(self.open_command_palette)
        header_row.addWidget(self.search_trigger_btn)

        self.refresh_btn = QPushButton("SYNC")
        self.refresh_btn.setProperty("variant", "primary")
        self.refresh_btn.setIcon(nav_icon("refresh", COLORS["on_silver"]))
        self.refresh_btn.setIconSize(nav_icon_size())
        self.refresh_btn.setAccessibleName("Refresh cloud snapshot and news view")
        self.refresh_btn.clicked.connect(lambda: self.controller.refresh_all(force=True))
        header_row.addWidget(self.refresh_btn)

        self.arm_launch_btn = _ArmLaunchButton("ARM / LAUNCH SCAN", self)
        self.arm_launch_btn.setAccessibleName("Arm and launch cloud scan")
        self.arm_launch_btn.setToolTip("Open 06_OPERATIONS Cloud Scan Launch Console (Ctrl+6)")
        self.arm_launch_btn.clicked.connect(lambda: self.navigate_to("operations"))
        header_row.addWidget(self.arm_launch_btn)

        content_layout.addWidget(header_bar)

        self.session_strip = SessionStrip(self)
        content_layout.addWidget(self.session_strip)

        self.live_tape_strip = LiveTapeStrip(
            live_tick_accents=bool(getattr(settings, "live_tick_accents", False)),
            parent=self,
        )
        self.live_tape_strip.tickerSubmitted.connect(self._open_symbol_in_terminal)
        self.live_tape_strip.connectHalanRequested.connect(self._on_live_tape_halan_clicked)
        self.live_tape_strip.terminalRequested.connect(lambda: self.navigate_to("terminal"))
        content_layout.addWidget(self.live_tape_strip)

        # Subtle dismissible monochrome banner shown only when a newer stable GitHub Release exists
        self.update_banner = QFrame()
        self.update_banner.setObjectName("BannerFrame")
        update_banner_layout = QHBoxLayout(self.update_banner)
        update_banner_layout.setContentsMargins(12, 6, 12, 6)
        update_banner_layout.setSpacing(8)
        self.update_banner_label = QLabel("")
        self.update_banner_label.setProperty("role", "secondary")
        self.update_banner_label.setWordWrap(True)
        self.update_banner_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.update_banner_open_btn = QPushButton("View Release")
        self.update_banner_open_btn.setIcon(nav_icon("external", COLORS["text_secondary"]))
        self.update_banner_open_btn.setIconSize(nav_icon_size())
        self.update_banner_open_btn.setAccessibleName("Open newer GitHub Release page")
        self.update_banner_open_btn.clicked.connect(self._open_update_release)
        self.update_banner_dismiss_btn = QPushButton("Dismiss")
        self.update_banner_dismiss_btn.setAccessibleName("Dismiss update banner")
        self.update_banner_dismiss_btn.clicked.connect(self._dismiss_update_banner)
        update_banner_layout.addWidget(self.update_banner_label, 1)
        update_banner_layout.addWidget(self.update_banner_open_btn)
        update_banner_layout.addWidget(self.update_banner_dismiss_btn)
        self.update_banner.hide()
        content_layout.addWidget(self.update_banner)

        # Non-blocking toast banner for copy/save/recovery notifications
        self.toast_banner = QFrame()
        self.toast_banner.setObjectName("toastBanner")
        self.toast_banner.setStyleSheet(
            f"#toastBanner {{ background-color: {COLORS['surface_raised']}; "
            f"border: 1px solid {COLORS['border_bright']}; border-radius: 0px; }}"
        )
        toast_layout = QHBoxLayout(self.toast_banner)
        toast_layout.setContentsMargins(12, 6, 12, 6)
        self.toast_label = QLabel("")
        self.toast_label.setProperty("role", "secondary")
        toast_dismiss = QPushButton("Dismiss")
        toast_dismiss.clicked.connect(self.toast_banner.hide)
        toast_layout.addWidget(self.toast_label, 1)
        toast_layout.addWidget(toast_dismiss)
        self.toast_banner.hide()
        content_layout.addWidget(self.toast_banner)

        self.stack = QStackedWidget()
        self.stack.setAccessibleName("Active workspace")
        content_layout.addWidget(self.stack, 1)

        self._pages: dict[str, QWidget] = {}
        self._build_pages()

        status = QStatusBar()
        self.setStatusBar(status)
        self._status_left = QLabel("Ready")
        self._status_right = QLabel("Read-only desktop workspace · No local scans triggered on open")
        self._status_right.setProperty("role", "muted")
        status.addWidget(self._status_left, 1)
        status.addPermanentWidget(self._status_right)

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self.toast_banner.hide)

        self._scan_elapsed_timer = QTimer(self)
        self._scan_elapsed_timer.setInterval(1000)
        self._scan_elapsed_timer.timeout.connect(self._on_scan_elapsed_tick)

        self.arm_launch_btn.set_reduced_motion(self.settings.reduced_motion)
        self._wire_controller()
        self._register_shortcuts()

        # Initialize offline live tape / Halan / Terminal indicators and load local blotter (zero network I/O)
        halan_connected = bool(
            hasattr(self.controller, "halan_client") and self.controller.halan_client.has_tokens()
        )
        init_halan_state = "CONNECTED" if halan_connected else "OFFLINE"
        self.live_tape_strip.set_market_state(None, None, [], halan_status=init_halan_state)
        term_page = self._pages.get("terminal")
        if term_page and hasattr(term_page, "set_live_overview"):
            term_page.set_live_overview(None, None, [], halan_status=init_halan_state)
        settings_page = self._pages.get("settings")
        if settings_page and hasattr(settings_page, "set_halan_status"):
            settings_page.set_halan_status(
                {
                    "connected": halan_connected,
                    "status": "CONNECTED" if halan_connected else "DISCONNECTED",
                    "message": "",
                    "expires_at": None,
                }
            )
        if hasattr(self.controller, "refresh_blotter"):
            self.controller.refresh_blotter()

        self.navigate_to(self._current_route, record_history=False)
        if startup_notice:
            self.show_toast(startup_notice, duration_ms=7000)

    def _build_pages(self) -> None:
        builders = {
            "terminal": self._make_terminal_page,
            "overview": self._make_overview_page,
            "candidates": self._make_candidates_page,
            "history": self._make_history_page,
            "research": self._make_research_page,
            "news": self._make_news_page,
            "operations": self._make_operations_page,
            "settings": self._make_settings_page,
        }
        for route in ROUTES:
            widget = builders[route.route_id]()
            self._pages[route.route_id] = widget
            self.stack.addWidget(widget)

    def _make_terminal_page(self) -> QWidget:
        page = TerminalPage(self.settings, self)
        page.tickerLookupRequested.connect(self.controller.lookup_live_security)
        page.refreshLiveRequested.connect(lambda: self.controller.refresh_live_market(force=True))
        page.connectHalanRequested.connect(self.controller.connect_halan_oauth)
        page.sendWebTicketRequested.connect(self.controller.dispatch_web_ticket)
        page.sendCliTicketRequested.connect(self.controller.dispatch_cli_ticket)
        page.logShadowRequested.connect(self.controller.log_shadow_signal)
        page.addPositionRequested.connect(self.controller.add_blotter_position)
        page.closePositionRequested.connect(self.controller.close_blotter_position)
        page.openCandidatesRequested.connect(self.open_candidate_symbol)
        page.statusMessage.connect(self.show_toast)
        return page

    def _make_overview_page(self) -> QWidget:
        try:
            from praecursor.desktop.pages.overview import OverviewPage

            page = OverviewPage(self)
            page.apply_settings(self.settings)
            page.openCandidateRequested.connect(self.open_candidate_symbol)
            page.openRouteRequested.connect(self.navigate_to)
            return page
        except ImportError:
            return StatePanel("Overview", "Initializing Overview workspace...")

    def _make_candidates_page(self) -> QWidget:
        try:
            from praecursor.desktop.pages.candidates import CandidatesPage

            page = CandidatesPage(self.settings, self)
            page.openHistoryRequested.connect(self.open_history_symbol)
            page.openOperationsRequested.connect(lambda: self.navigate_to("operations"))
            page.openTerminalRequested.connect(self._open_symbol_in_terminal)
            page.statusMessage.connect(self.show_toast)
            page.splitterMoved.connect(self._on_candidate_splitter_moved)
            return page
        except ImportError:
            return StatePanel("Candidates", "Initializing Candidates workspace...")

    def _make_history_page(self) -> QWidget:
        try:
            from praecursor.desktop.pages.history import HistoryPage

            page = HistoryPage(self, settings=self.settings)
            page.openCandidateRequested.connect(self.open_candidate_symbol)
            page.statusMessage.connect(self.show_toast)
            return page
        except ImportError:
            return StatePanel("Prediction History", "Initializing Prediction History workspace...")

    def _make_research_page(self) -> QWidget:
        try:
            from praecursor.desktop.pages.research import ResearchPage

            page = ResearchPage(self)
            page.apply_settings(self.settings)
            return page
        except ImportError:
            return StatePanel("Research", "Initializing Research workspace...")

    def _make_news_page(self) -> QWidget:
        try:
            from praecursor.desktop.pages.news import NewsPage

            page = NewsPage(self)
            page.refreshRequested.connect(lambda: self.controller.refresh_news(force=True))
            return page
        except ImportError:
            return StatePanel("News", "Initializing News workspace...")

    def _make_operations_page(self) -> QWidget:
        try:
            from praecursor.desktop.pages.operations import OperationsPage

            has_pat = bool(
                hasattr(self.controller, "scan_launcher_service")
                and self.controller.scan_launcher_service.has_pat()
            )
            page = OperationsPage(self, pat_configured=has_pat)
            page.apply_settings(self.settings)
            page.refreshRequested.connect(self.controller.refresh_operations)
            page.statusMessage.connect(self.show_toast)
            page.launch_console.launchRequested.connect(lambda dry: self.controller.fire_cloud_scan(dry_run=dry))
            page.launch_console.patSaveRequested.connect(self._save_dispatch_pat)
            page.launch_console.patClearRequested.connect(self._clear_dispatch_pat)
            return page
        except ImportError:
            return StatePanel("Operations", "Initializing Operations workspace...")

    def _make_settings_page(self) -> QWidget:
        try:
            from praecursor.desktop.pages.settings import SettingsPage

            has_pat = bool(
                hasattr(self.controller, "scan_launcher_service")
                and self.controller.scan_launcher_service.has_pat()
            )
            halan_connected = bool(
                hasattr(self.controller, "halan_client")
                and self.controller.halan_client.has_tokens()
            )
            page = SettingsPage(
                self.settings,
                self,
                pat_configured=has_pat,
                halan_connected=halan_connected,
            )
            page.settingsApplied.connect(self._apply_live_settings)
            page.clearCacheRequested.connect(self._clear_caches)
            page.checkUpdatesRequested.connect(self._check_for_updates)
            page.patSaveRequested.connect(self._save_dispatch_pat)
            page.patTestRequested.connect(self._test_dispatch_pat)
            page.patClearRequested.connect(self._clear_dispatch_pat)
            page.halanConnectRequested.connect(self.controller.connect_halan_oauth)
            page.halanTestRequested.connect(self.controller.test_halan_connection)
            page.halanDisconnectRequested.connect(self.controller.disconnect_halan)
            page.claudeProbeRequested.connect(self.controller.probe_claude_bridge)
            page.claudeCopyLoginRequested.connect(self._copy_claude_login_command)
            page.statusMessage.connect(self.show_toast)
            return page
        except ImportError:
            return StatePanel("Settings & About", "Initializing Settings workspace...")

    def _wire_controller(self) -> None:
        self.controller.workspaceLoaded.connect(self._on_workspace_loaded)
        self.controller.newsLoaded.connect(self._on_news_loaded)
        self.controller.operationsLoaded.connect(self._on_operations_loaded)
        self.controller.updatesChecked.connect(self._on_updates_checked)
        self.controller.patTested.connect(self._on_pat_tested)
        self.controller.scanStatusUpdated.connect(self._on_scan_status_updated)
        self.controller.scanCompleted.connect(self._on_scan_completed)
        self.controller.refreshStateChanged.connect(self._on_refresh_state)
        self.controller.refreshError.connect(self._on_refresh_error)
        self.controller.liveOverviewUpdated.connect(self._on_live_overview_updated)
        self.controller.sniperWatchlistUpdated.connect(self._on_sniper_watchlist_updated)
        self.controller.liveQuotesUpdated.connect(self._on_live_quotes_updated)
        self.controller.liveSecurityLoaded.connect(self._on_live_security_loaded)
        self.controller.halanAuthUpdated.connect(self._on_halan_auth_updated)
        self.controller.claudeBridgeUpdated.connect(self._on_claude_bridge_updated)
        self.controller.blotterUpdated.connect(self._on_blotter_updated)
        self.controller.ticketDispatched.connect(self._on_ticket_dispatched)
        self.controller.apply_settings(self.settings)

    def _register_shortcuts(self) -> None:
        palette_sc = QShortcut(QKeySequence("Ctrl+K"), self)
        palette_sc.activated.connect(self.open_command_palette)

        find_sc = QShortcut(QKeySequence("Ctrl+F"), self)
        find_sc.activated.connect(self._focus_active_search)

        terminal_sc = QShortcut(QKeySequence("Ctrl+T"), self)
        terminal_sc.activated.connect(lambda: self.navigate_to("terminal"))

        refresh_sc = QShortcut(QKeySequence("F5"), self)
        refresh_sc.activated.connect(lambda: self.controller.refresh_all(force=True))

        back_sc = QShortcut(QKeySequence("Alt+Left"), self)
        back_sc.activated.connect(self.navigate_back)

        esc_sc = QShortcut(QKeySequence("Escape"), self)
        esc_sc.activated.connect(self._handle_escape)

        for route in ROUTES:
            if route.shortcut:
                sc = QShortcut(QKeySequence(route.shortcut), self)
                sc.activated.connect(lambda r=route.route_id: self.navigate_to(r))

    def navigate_to(self, route_key: str, *, record_history: bool = True) -> None:
        if route_key not in self._pages:
            return
        if record_history and self._current_route != route_key:
            self._route_history.append(self._current_route)
            if len(self._route_history) > 25:
                self._route_history.pop(0)
        self._current_route = route_key
        self.settings.last_route = route_key
        route = ROUTE_MAP[route_key]
        code = _ROUTE_TELEMETRY_CODES.get(route_key, route_key.upper())
        self.route_code_label.setText(f"{code} //")
        self.page_title.setText(route.label)
        self.page_subtitle.setText(route.description)
        self.rail.set_active_route(route_key)
        self.stack.setCurrentWidget(self._pages[route_key])

        if route_key == "operations" and self._operations is None:
            self.controller.refresh_operations()

    def set_scan_live_state(self, active: bool, label: str | None = None) -> None:
        """Update the persistent ARM / LAUNCH SCAN trigger state (wired in Prompt 3)."""
        self.arm_launch_btn.set_live_state(active, label)

    def navigate_back(self) -> None:
        while self._route_history:
            prev = self._route_history.pop()
            if prev in self._pages and prev != self._current_route:
                self.navigate_to(prev, record_history=False)
                return

    def open_candidate_symbol(self, symbol: str) -> None:
        self.navigate_to("candidates")
        page = self._pages.get("candidates")
        if hasattr(page, "select_symbol"):
            page.select_symbol(symbol)

    def open_history_symbol(self, symbol: str) -> None:
        self.navigate_to("history")
        page = self._pages.get("history")
        if hasattr(page, "filter_symbol"):
            page.filter_symbol(symbol)

    def _open_symbol_in_terminal(self, query: str) -> None:
        clean = str(query or "").strip()
        self.navigate_to("terminal")
        if clean:
            self.controller.lookup_live_security(clean)

    def _on_live_tape_halan_clicked(self) -> None:
        if hasattr(self.controller, "halan_client") and self.controller.halan_client.has_tokens():
            self.navigate_to("terminal")
        else:
            self.controller.connect_halan_oauth()

    def _copy_claude_login_command(self) -> None:
        cmd = build_login_command()
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(cmd)
        self.show_toast("Copied isolated Claude /login PowerShell command to clipboard.")
        self._status_left.setText("Copied isolated Claude /login command to clipboard")

    def open_command_palette(self) -> None:
        palette = CommandPalette(self)
        palette.commandChosen.connect(self._on_palette_command)
        palette.terminalSymbolRequested.connect(self._open_symbol_in_terminal)
        signals = (self._snapshot or {}).get("signals") if self._snapshot else []
        palette.exec_palette(signals)

    def _on_palette_command(self, kind: str, payload: str) -> None:
        if kind == "route":
            self.navigate_to(payload)
        elif kind == "symbol":
            self.open_candidate_symbol(payload)
        elif kind == "action":
            if payload == "refresh":
                self.controller.refresh_all(force=True)
            elif payload == "toggle_rail":
                self._on_manual_rail_toggle(not self.rail.is_collapsed())
            elif payload == "copy_shortlist":
                self._copy_shortlist_summary()

    def _copy_shortlist_summary(self) -> None:
        if not self._snapshot:
            self.show_toast("No snapshot loaded to copy.")
            return
        signals = [r for r in (self._snapshot.get("signals") or []) if r.get("candidate_rank")]
        if not signals:
            self.show_toast("No ranked shortlist items in the current session.")
            return
        from praecursor.desktop.models.candidates import fmt_num, fmt_price, price_decimals, signal_currency

        lines = [
            f"Praecursor Shortlist — Run {self._snapshot.get('run_id', '—')} | "
            f"{self._snapshot.get('price_session', 'Unknown')} -> {self._snapshot.get('target_session', 'Unknown')}"
        ]
        for row in signals[:5]:
            cur = signal_currency(row)
            dp = price_decimals(row.get("latest_close"))
            lines.append(
                f"#{row.get('candidate_rank')} {row.get('symbol')} | "
                f"Ref {fmt_price(row.get('latest_close'), cur, decimals=dp)} | "
                f"Target {fmt_price(row.get('next_day_target'), cur, decimals=dp)} | "
                f"Stop {fmt_price(row.get('next_day_stop_loss'), cur, decimals=dp)} | "
                f"Score {fmt_num(row.get('next_day_score'), 1)}/100"
            )
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText("\n".join(lines))
            self.show_toast("Copied verified shortlist summary to clipboard.")

    def _focus_active_search(self) -> None:
        current = self.stack.currentWidget()
        if hasattr(current, "focus_search"):
            current.focus_search()

    def _handle_escape(self) -> None:
        current = self.stack.currentWidget()
        if hasattr(current, "handle_escape") and current.handle_escape():
            return
        if self.toast_banner.isVisible():
            self.toast_banner.hide()

    def _on_manual_rail_toggle(self, collapsed: bool) -> None:
        self._manual_rail_override = collapsed
        self.settings.rail_collapsed = collapsed
        self.rail.set_collapsed(collapsed)

    def _on_candidate_splitter_moved(self, sizes: list[int]) -> None:
        if len(sizes) >= 3:
            self.settings.candidate_splitter_sizes = [int(sizes[0]), int(sizes[1]), int(sizes[2])]
        elif len(sizes) >= 2:
            self.settings.candidate_splitter_sizes = [int(sizes[0]), int(sizes[1])]

    def _on_workspace_loaded(self, snapshot: dict[str, Any]) -> None:
        self._snapshot = snapshot
        self.session_strip.update_from_snapshot(snapshot)
        for page in self._pages.values():
            if hasattr(page, "update_snapshot"):
                page.update_snapshot(snapshot)
            elif hasattr(page, "set_snapshot"):
                page.set_snapshot(snapshot)
        source_mode = snapshot.get("source_mode") or "Loaded"
        count = len(snapshot.get("signals") or [])
        if source_mode == "Unavailable" and snapshot.get("sync_error"):
            stage = snapshot.get("sync_error_stage") or "sync"
            self._status_left.setText(f"Unavailable ({stage}) · {snapshot.get('sync_error')}")
        elif snapshot.get("sync_error"):
            self._status_left.setText(f"{source_mode} · {count} signals · Sync note: {snapshot.get('sync_error')}")
        else:
            self._status_left.setText(f"{source_mode} · {count} tracked signals")

    def _on_news_loaded(self, news: dict[str, Any]) -> None:
        self._news = news
        for page in self._pages.values():
            if hasattr(page, "update_news"):
                page.update_news(news)

    def _on_operations_loaded(self, ops: dict[str, Any]) -> None:
        self._operations = ops
        page = self._pages.get("operations")
        if page and hasattr(page, "update_operations"):
            page.update_operations(ops)
        if not os.environ.get("PRAECURSOR_SKIP_INITIAL_FETCH") and isinstance(ops, dict):
            for row in ops.get("rows") or []:
                wf = str(row.get("file") or "")
                st = str(row.get("status") or "").lower()
                raw_id = str(row.get("run_id") or "")
                if wf in (DAILY_SCAN_WORKFLOW, MODEL_LEARNING_WORKFLOW) and st in ACTIVE_RUN_STATUSES and raw_id.isdigit():
                    self.controller.attach_active_scan(
                        int(raw_id),
                        workflow=wf,
                        dry_run=False,
                        locked=(wf != DAILY_SCAN_WORKFLOW),
                    )
                    break

    def _save_dispatch_pat(self, token: str) -> None:
        try:
            self.controller.scan_launcher_service.save_pat(token)
        except Exception as exc:
            self.show_toast(f"Failed to encrypt PAT: {exc}", duration_ms=5000)
            return
        ops_page = self._pages.get("operations")
        if ops_page and hasattr(ops_page, "launch_console"):
            ops_page.launch_console.set_pat_configured(True)
        settings_page = self._pages.get("settings")
        if settings_page and hasattr(settings_page, "set_pat_configured"):
            settings_page.set_pat_configured(True)
        self.show_toast("GitHub dispatch token encrypted and saved via Windows DPAPI.")

    def _test_dispatch_pat(self) -> None:
        settings_page = self._pages.get("settings")
        if settings_page and hasattr(settings_page, "set_pat_testing"):
            settings_page.set_pat_testing(True)
        self.controller.test_dispatch_pat()

    def _on_pat_tested(self, result: dict[str, Any]) -> None:
        settings_page = self._pages.get("settings")
        if settings_page and hasattr(settings_page, "update_pat_test_status"):
            settings_page.update_pat_test_status(result)
        msg = str(result.get("message") or ("PAT verified." if result.get("ok") else "PAT check failed."))
        self.show_toast(msg, duration_ms=5000)

    def _clear_dispatch_pat(self) -> None:
        self.controller.scan_launcher_service.clear_pat()
        ops_page = self._pages.get("operations")
        if ops_page and hasattr(ops_page, "launch_console"):
            ops_page.launch_console.set_pat_configured(False)
        settings_page = self._pages.get("settings")
        if settings_page and hasattr(settings_page, "set_pat_configured"):
            settings_page.set_pat_configured(False)
        self.show_toast("Removed stored GitHub dispatch token.")

    def _on_scan_elapsed_tick(self) -> None:
        if not self._scan_live_active:
            self._scan_elapsed_timer.stop()
            return
        secs = compute_elapsed_seconds(self._scan_started_at)
        hms = format_hms(secs)
        self.set_scan_live_state(True, f"SCAN // {hms}")
        ops_page = self._pages.get("operations")
        if ops_page and hasattr(ops_page, "launch_console"):
            ops_page.launch_console.set_elapsed_seconds(secs)
        ov_page = self._pages.get("overview")
        if ov_page and hasattr(ov_page, "set_scan_telemetry"):
            ov_page.set_scan_telemetry(True, f"SCAN // {hms}", self._scan_progress)

    def _on_scan_status_updated(self, state: dict[str, Any]) -> None:
        ops_page = self._pages.get("operations")
        if ops_page and hasattr(ops_page, "update_scan_state"):
            ops_page.update_scan_state(state)

        state_name = str(state.get("state") or "").lower()
        run_status = str(state.get("status") or "").lower()
        active = state_name in ("dispatched", "queued", "running", "locked") and run_status != "completed"
        self._scan_live_active = active
        self._scan_progress = float(state.get("progress") or 0.0)

        if state.get("started_at"):
            self._scan_started_at = str(state["started_at"])

        if active:
            secs = compute_elapsed_seconds(self._scan_started_at)
            hms = format_hms(secs)
            self.set_scan_live_state(True, f"SCAN // {hms}")
            if ops_page and hasattr(ops_page, "launch_console"):
                ops_page.launch_console.set_elapsed_seconds(secs)
            ov_page = self._pages.get("overview")
            if ov_page and hasattr(ov_page, "set_scan_telemetry"):
                ov_page.set_scan_telemetry(True, f"SCAN // {hms}", self._scan_progress)
            if not self._scan_elapsed_timer.isActive():
                self._scan_elapsed_timer.start()
            if state_name == "dispatched":
                mode_txt = "DRY RUN" if state.get("dry_run") else "LIVE"
                self.show_toast(f"Cloud scan dispatched ({mode_txt}). Streaming GitHub Actions telemetry...")
            elif state.get("locked") and state.get("lock_reason"):
                self.show_toast(f"{state['lock_reason']} — attached to active run #{state.get('run_id', '—')}.")
        else:
            self._scan_elapsed_timer.stop()
            self.set_scan_live_state(False)
            ov_page = self._pages.get("overview")
            if ov_page and hasattr(ov_page, "set_scan_telemetry"):
                ov_page.set_scan_telemetry(False, "CLOUD SCAN // STANDBY", 0.0)
            if state_name == "error" and state.get("error"):
                self.show_toast(str(state["error"]), duration_ms=6000)

    def _on_scan_completed(self, state: dict[str, Any]) -> None:
        self._scan_live_active = False
        self._scan_elapsed_timer.stop()
        secs = compute_elapsed_seconds(self._scan_started_at)
        ops_page = self._pages.get("operations")
        if ops_page and hasattr(ops_page, "launch_console"):
            ops_page.launch_console.set_elapsed_seconds(secs)
        self.set_scan_live_state(False)
        ov_page = self._pages.get("overview")
        conclusion = str(state.get("conclusion") or "completed").lower()
        if ov_page and hasattr(ov_page, "set_scan_telemetry"):
            ov_page.set_scan_telemetry(False, "CLOUD SCAN // STANDBY", 100.0 if conclusion == "success" else 0.0)
        if conclusion == "success" and not state.get("dry_run"):
            self.show_toast("Cloud scan completed — refreshing workspace snapshot...", duration_ms=5000)
        elif conclusion == "success":
            self.show_toast("Cloud dry-run scan completed cleanly (no Telegram notifications sent).", duration_ms=5000)
        else:
            self.show_toast(f"Cloud scan ended with conclusion: {conclusion}", duration_ms=6000)

    def _on_refresh_state(self, busy: bool, text: str) -> None:
        self.refresh_btn.setEnabled(not busy)
        self._status_left.setText(text if busy else self._status_left.text())

    def _on_refresh_error(self, kind: str, error_text: str) -> None:
        self.show_toast(f"Refresh note ({kind}): {redact_secrets(error_text)}", duration_ms=6000)

    def _on_live_overview_updated(self, data: dict[str, Any]) -> None:
        d = data if isinstance(data, dict) else {}
        market_open = d.get("market_open")
        activity = d.get("activity")
        indices = list(d.get("indices") or [])
        halan_status = str(d.get("halan_status") or "OFFLINE")
        self._live_market_open = market_open if isinstance(market_open, dict) else None
        self._live_activity = activity if isinstance(activity, dict) else None
        self._live_indices = indices
        self.live_tape_strip.set_market_state(
            self._live_market_open,
            self._live_activity,
            self._live_indices,
            halan_status=halan_status,
        )
        term_page = self._pages.get("terminal")
        if term_page and hasattr(term_page, "set_live_overview"):
            term_page.set_live_overview(
                self._live_market_open,
                self._live_activity,
                self._live_indices,
                halan_status=halan_status,
            )

    def _on_sniper_watchlist_updated(self, rows: list[dict[str, Any]]) -> None:
        term_page = self._pages.get("terminal")
        if term_page and hasattr(term_page, "set_sniper_watchlist"):
            term_page.set_sniper_watchlist(rows)

    def _on_live_quotes_updated(self, quotes: dict[str, dict[str, Any]]) -> None:
        cand_page = self._pages.get("candidates")
        if cand_page and hasattr(cand_page, "set_live_quotes"):
            cand_page.set_live_quotes(quotes)

    def _on_live_security_loaded(self, bundle: dict[str, Any]) -> None:
        term_page = self._pages.get("terminal")
        if term_page and hasattr(term_page, "set_active_security"):
            term_page.set_active_security(bundle)
        sym = str((bundle or {}).get("symbol") or "").strip().upper()
        if sym:
            self._status_left.setText(f"00_TERMINAL · Loaded live L2 & tape for {sym}")

    def _on_halan_auth_updated(self, status: dict[str, Any]) -> None:
        d = status if isinstance(status, dict) else {}
        settings_page = self._pages.get("settings")
        if settings_page and hasattr(settings_page, "set_halan_status"):
            settings_page.set_halan_status(d)
        raw_st = str(d.get("status") or ("CONNECTED" if d.get("connected") else "OFFLINE"))
        self.live_tape_strip.set_market_state(
            self._live_market_open,
            self._live_activity,
            self._live_indices,
            halan_status=raw_st,
        )
        term_page = self._pages.get("terminal")
        if term_page and hasattr(term_page, "set_live_overview"):
            term_page.set_live_overview(
                self._live_market_open,
                self._live_activity,
                self._live_indices,
                halan_status=raw_st,
            )
        msg = redact_secrets(str(d.get("message") or "").strip())
        if msg:
            self._status_left.setText(f"Halan · {msg}")

    def _on_claude_bridge_updated(self, status: dict[str, Any]) -> None:
        d = status if isinstance(status, dict) else {}
        settings_page = self._pages.get("settings")
        if settings_page and hasattr(settings_page, "set_claude_bridge_status"):
            settings_page.set_claude_bridge_status(d)
        term_page = self._pages.get("terminal")
        if term_page and hasattr(term_page, "set_bridge_status"):
            term_page.set_bridge_status(
                bool(d.get("logged_in")),
                bool(d.get("telda_detected")),
                redact_secrets(str(d.get("message") or "")),
            )
        msg = redact_secrets(str(d.get("message") or "").strip())
        if msg:
            self._status_left.setText(f"Claude Bridge · {msg}")

    def _on_blotter_updated(self, data: dict[str, Any]) -> None:
        d = data if isinstance(data, dict) else {}
        term_page = self._pages.get("terminal")
        if term_page and hasattr(term_page, "set_blotter_state"):
            term_page.set_blotter_state(
                list(d.get("tickets") or []),
                list(d.get("positions") or []),
                dict(d.get("shadow_summary") or {}),
                list(d.get("shadow_entries") or []),
            )

    def _on_ticket_dispatched(self, result: dict[str, Any]) -> None:
        d = result if isinstance(result, dict) else {}
        mode = str(d.get("mode") or "").strip().lower()
        ok = bool(d.get("ok"))
        msg = redact_secrets(str(d.get("message") or "").strip())
        if mode == "web" and ok and d.get("url"):
            try:
                valid_url = validate_claude_url(str(d["url"]))
            except ValueError as exc:
                err_txt = f"Blocked unsafe Claude URL: {exc}"
                self.show_toast(err_txt, duration_ms=6000)
                self._status_left.setText(err_txt)
                return
            prompt = str(d.get("prompt") or "")
            if prompt:
                cb = QApplication.clipboard()
                if cb is not None:
                    cb.setText(prompt)
            QDesktopServices.openUrl(QUrl(valid_url))
            toast_txt = msg or "Opened Telda LIMIT ticket in Claude Web (prompt copied to clipboard)."
            self.show_toast(toast_txt, duration_ms=6000)
            self._status_left.setText(toast_txt)
            return
        if mode == "cli":
            summary = msg or ("Telda CLI ticket dispatched." if ok else "Telda CLI ticket dispatch failed.")
            self.show_toast(summary, duration_ms=6000)
            self._status_left.setText(summary)
            return
        err_msg = msg or "Telda ticket dispatch rejected."
        self.show_toast(err_msg, duration_ms=6000)
        self._status_left.setText(err_msg)

    def _check_for_updates(self) -> None:
        settings_page = self._pages.get("settings")
        if settings_page and hasattr(settings_page, "set_update_checking"):
            settings_page.set_update_checking(True)
        self.controller.check_for_updates()

    def _on_updates_checked(self, result: dict[str, Any]) -> None:
        settings_page = self._pages.get("settings")
        if settings_page and hasattr(settings_page, "update_release_status"):
            settings_page.update_release_status(result)

        latest_tag = str(result.get("latest_tag") or "").strip()
        valid_url = validate_release_url(result.get("release_url"))
        if (
            result.get("status") == "update_available"
            and result.get("update_available") is True
            and latest_tag
            and valid_url is not None
            and latest_tag != (self.settings.dismissed_release_tag or "")
        ):
            self._update_latest_tag = latest_tag
            self._update_release_url = valid_url
            installed = str(result.get("current_version") or "").strip()
            suffix = f" (installed v{installed})" if installed else ""
            self.update_banner_label.setText(
                f"Newer release available: {latest_tag}{suffix}. Open GitHub Releases to download manually."
            )
            self.update_banner.show()
        else:
            self._update_latest_tag = ""
            self._update_release_url = None
            self.update_banner.hide()

    def _open_update_release(self) -> None:
        valid = validate_release_url(self._update_release_url)
        if valid:
            QDesktopServices.openUrl(QUrl(valid))

    def _dismiss_update_banner(self) -> None:
        if self._update_latest_tag:
            self.settings.dismissed_release_tag = self._update_latest_tag
            try:
                save_settings(self.settings)
            except Exception as exc:
                _LOG.warning("Failed to persist dismissed release tag: %s", exc)
        self.update_banner.hide()

    def _apply_live_settings(self, updated: DesktopSettings) -> None:
        self.settings = updated
        app = QApplication.instance()
        if app is not None:
            apply_theme(
                app,
                density_name=updated.density,
                text_scale=updated.text_scale,
                touch_friendly=updated.touch_friendly,
            )
        self.rail.set_touch_friendly(updated.touch_friendly)
        self.controller.apply_settings(updated)
        self.live_tape_strip.set_live_accents(bool(getattr(updated, "live_tick_accents", False)))
        for page in self._pages.values():
            if hasattr(page, "apply_settings"):
                page.apply_settings(updated)
        for widget in self.findChildren(QWidget):
            if hasattr(widget, "set_reduced_motion"):
                widget.set_reduced_motion(updated.reduced_motion)
        save_settings(updated)
        self.show_toast("Appearance and desktop settings saved.")

    def _clear_caches(self) -> None:
        confirm = QMessageBox.question(
            self,
            "Clear Local Snapshot & News Caches",
            "Remove locally cached snapshots and news files? Next sync will reload from cloud release assets.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        self.controller.clear_caches()
        self.show_toast("Cleared local caches. Refreshing from cloud...", duration_ms=4000)
        self.controller.refresh_all(force=True)

    def show_toast(self, message: str, *, duration_ms: int = 4000) -> None:
        self.toast_label.setText(message)
        self.toast_banner.show()
        self._toast_timer.start(duration_ms)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        w = event.size().width()
        if self._manual_rail_override is None:
            if w < 1060 and not self.rail.is_collapsed():
                self.rail.set_collapsed(True)
            elif w > 1140 and self.rail.is_collapsed():
                self.rail.set_collapsed(False)
        else:
            # Release manual override once width crosses firmly into the opposite zone
            if self._manual_rail_override is False and w >= 1140:
                self._manual_rail_override = None
            elif self._manual_rail_override is True and w < 1060:
                self._manual_rail_override = None

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            minimized = bool(self.windowState() & Qt.WindowState.WindowMinimized)
            self.controller.set_window_minimized(minimized)
            for widget in self.findChildren(QWidget):
                if hasattr(widget, "set_window_minimized"):
                    widget.set_window_minimized(minimized)

    def closeEvent(self, event: QCloseEvent) -> None:
        if hasattr(self, "_scan_elapsed_timer"):
            self._scan_elapsed_timer.stop()
        if hasattr(self, "_toast_timer"):
            self._toast_timer.stop()
        if hasattr(self, "arm_launch_btn") and hasattr(self.arm_launch_btn, "_pulse_timer"):
            self.arm_launch_btn._pulse_timer.stop()
        geom = self.normalGeometry() if self.isMaximized() else self.geometry()
        self.settings.window_geometry = {
            "x": int(geom.x()),
            "y": int(geom.y()),
            "width": int(geom.width()),
            "height": int(geom.height()),
            "maximized": bool(self.isMaximized()),
        }
        if hasattr(self, "rail"):
            self.settings.rail_collapsed = self.rail.is_collapsed()
        self.settings.last_route = self._current_route
        try:
            save_settings(self.settings)
        except Exception as exc:
            _LOG.warning("Failed to save settings on close: %s", exc)
        if hasattr(self, "controller"):
            self.controller.shutdown(timeout_ms=2500)
        event.accept()
