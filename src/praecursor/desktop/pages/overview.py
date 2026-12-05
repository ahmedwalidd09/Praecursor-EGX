"""Overview workspace: tactical command HUD, market regime, Top 5 shortlist, disclosures & launch bay."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.models.candidates import fmt_num, fmt_price, price_decimals, signal_currency
from praecursor.desktop.services.settings import DesktopSettings
from praecursor.desktop.theme import COLORS, heading_font, mono_font
from praecursor.desktop.widgets.fui_primitives import (
    ChamferedFrame,
    HazardBadge,
    RadialArcGauge,
    SegmentedBar,
    chamfer_polygon,
)
from praecursor.desktop.widgets.fui_wireframe import HarmonicWaveWidget, Wireframe3DWidget
from praecursor.desktop.widgets.state_panel import StatePanel


class _KpiPill(QFrame):
    """Compact chamfered monochrome KPI readout pill."""

    def __init__(self, title: str, value: str = "—", subtitle: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setFrameShape(QFrame.Shape.NoFrame)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(2)

        self.title_lbl = QLabel(title.upper())
        self.title_lbl.setFont(mono_font(10, weight=QFont.Weight.Bold))
        self.title_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; background: transparent;")
        self.title_lbl.setWordWrap(True)
        self.title_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.title_lbl)

        self.value_lbl = QLabel(value)
        self.value_lbl.setFont(heading_font(20, weight=QFont.Weight.Bold))
        self.value_lbl.setStyleSheet(f"color: {COLORS['text_primary']}; background: transparent;")
        self.value_lbl.setWordWrap(True)
        self.value_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.value_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.value_lbl)

        self.sub_lbl = QLabel(subtitle)
        self.sub_lbl.setProperty("role", "muted")
        self.sub_lbl.setWordWrap(True)
        self.sub_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.sub_lbl)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.width() <= 8 or rect.height() <= 8:
            return
        poly = chamfer_polygon(rect, 7.0)
        painter.setPen(QPen(QColor(COLORS["control_border"]), 1.0))
        painter.setBrush(QColor(COLORS["surface_raised"]))
        painter.drawPolygon(poly)


class _ShortlistCard(ChamferedFrame):
    """Clickable A1-A5 chamfered ticker card for the Original Top Five shortlist."""

    clicked = Signal(str)

    def __init__(self, row: dict[str, Any], parent: QWidget | None = None) -> None:
        rank = row.get("candidate_rank")
        slot_title = f"A{rank}" if rank is not None else "SIGNAL"
        super().__init__(
            slot_title,
            chamfer=8,
            header_strip=True,
            hazard_stripes=False,
            corner_brackets=False,
            active=False,
            header_height=22,
            fill_color=COLORS["surface_raised"],
            parent=parent,
        )
        self._symbol = str(row.get("symbol") or "")
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"Shortlist candidate {slot_title} {self._symbol}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)

        sym_lbl = QLabel(self._symbol or "—")
        sym_lbl.setFont(heading_font(17, weight=QFont.Weight.Bold))
        sym_lbl.setStyleSheet(f"color: {COLORS['text_primary']}; background: transparent;")
        sym_lbl.setWordWrap(True)
        sym_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(sym_lbl)

        comp = QLabel(str(row.get("company") or "EGX Equity"))
        comp.setProperty("role", "muted")
        comp.setWordWrap(True)
        comp.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(comp)

        opp_score = row.get("opportunity_score")
        nd_score = row.get("next_day_score")
        if isinstance(opp_score, (int, float)) and not isinstance(opp_score, bool):
            score_val = float(opp_score)
            score_max = 170.0
            score_txt = f"SCORE {fmt_num(score_val, 0)} / 170"
        else:
            score_val = float(nd_score) if isinstance(nd_score, (int, float)) and not isinstance(nd_score, bool) else 0.0
            score_max = 100.0
            score_txt = f"ND SCORE {fmt_num(nd_score, 1)} / 100"

        score_lbl = QLabel(score_txt)
        score_lbl.setFont(mono_font(11, weight=QFont.Weight.Bold))
        score_lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; background: transparent;")
        score_lbl.setWordWrap(True)
        score_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(score_lbl)

        self.score_bar = SegmentedBar(segments=12, value=score_val, minimum=0.0, maximum=score_max, show_frame=False)
        self.score_bar.setMinimumWidth(0)
        self.score_bar.setFixedHeight(10)
        layout.addWidget(self.score_bar)

        currency = signal_currency(row)
        dp = price_decimals(row.get("latest_close"))
        levels = QLabel(
            f"REF {fmt_price(row.get('latest_close'), currency, decimals=dp)}\n"
            f"TGT {fmt_price(row.get('next_day_target'), currency, decimals=dp)}\n"
            f"STP {fmt_price(row.get('next_day_stop_loss'), currency, decimals=dp)}"
        )
        levels.setFont(mono_font(11))
        levels.setStyleSheet(f"color: {COLORS['text_primary']}; background: transparent;")
        levels.setWordWrap(True)
        levels.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(levels)

        open_btn = QPushButton(f"INSPECT {self._symbol}")
        open_btn.setStyleSheet("min-height: 26px; padding: 2px 8px; font-size: 11px;")
        open_btn.clicked.connect(lambda: self.clicked.emit(self._symbol))
        layout.addWidget(open_btn)

    def enterEvent(self, event) -> None:
        self.set_active(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.set_active(False)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._symbol:
            self.clicked.emit(self._symbol)
        super().mousePressEvent(event)


class OverviewPage(QWidget):
    """Primary tactical desktop command HUD summarizing regime, Top 5 shortlist, disclosures, and launch bay."""

    openCandidateRequested = Signal(str)
    openRouteRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._shortlist_cards: list[_ShortlistCard] = []
        self._shortlist_fallback: StatePanel | None = None
        self._last_cols: int = 5

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(self._scroll)

        body = QWidget()
        body.setMinimumWidth(0)
        self._root = QVBoxLayout(body)
        self._root.setContentsMargins(0, 0, 12, 8)
        self._root.setSpacing(12)
        self._scroll.setWidget(body)

        # Empty / Offline State Panel
        self._empty_panel = StatePanel(
            "Waiting for market snapshot",
            "Cached cloud snapshots and local verified runs appear here automatically. Refresh view if offline.",
            action_label="Open Operations",
        )
        self._empty_panel.actionRequested.connect(lambda: self.openRouteRequested.emit("operations"))
        self._root.addWidget(self._empty_panel)

        # 001_MARKET_REGIME
        self.regime_frame = ChamferedFrame("001_MARKET_REGIME", hazard_stripes=True, chamfer=10, header_height=26)
        self.regime_frame.setMinimumWidth(0)
        regime_l = QVBoxLayout(self.regime_frame)
        regime_l.setContentsMargins(0, 0, 0, 0)
        regime_l.setSpacing(10)

        viewport = QFrame()
        viewport.setMinimumWidth(0)
        viewport.setStyleSheet(
            f"background-color: {COLORS['chart_dark_bg']}; border: 1px solid {COLORS['divider']};"
        )
        vp_l = QVBoxLayout(viewport)
        vp_l.setContentsMargins(8, 6, 8, 6)
        vp_l.setSpacing(4)

        self.regime_sphere = Wireframe3DWidget("sphere_grid", parent=viewport)
        self.regime_sphere.setMinimumWidth(0)
        self.regime_sphere.setFixedHeight(124)
        vp_l.addWidget(self.regime_sphere)

        self.regime_wave = HarmonicWaveWidget(strands=9, parent=viewport)
        self.regime_wave.setMinimumWidth(0)
        self.regime_wave.setFixedHeight(44)
        vp_l.addWidget(self.regime_wave)
        regime_l.addWidget(viewport)

        kpi_grid = QGridLayout()
        kpi_grid.setContentsMargins(0, 0, 0, 0)
        kpi_grid.setSpacing(8)
        self._kpi_universe = _KpiPill("UNIVERSE", "—", "Signals in active session")
        self._kpi_eligible = _KpiPill("ELIGIBLE", "—", "Policy-qualified & paper")
        self._kpi_breadth = _KpiPill("BREADTH", "—", "Eligible share & hit rate")
        self._kpi_session = _KpiPill("VERIFIED SESSION", "—", "Outcome & model gate")
        self._kpi_signals_val = self._kpi_universe.value_lbl
        self._kpi_signals_sub = self._kpi_universe.sub_lbl
        self._kpi_hits_val = self._kpi_breadth.value_lbl
        self._kpi_hits_sub = self._kpi_breadth.sub_lbl
        self._kpi_paper_val = self._kpi_eligible.value_lbl
        self._kpi_paper_sub = self._kpi_eligible.sub_lbl
        self._kpi_val_val = self._kpi_session.value_lbl
        self._kpi_val_sub = self._kpi_session.sub_lbl

        for idx, pill in enumerate((self._kpi_universe, self._kpi_eligible, self._kpi_breadth, self._kpi_session)):
            kpi_grid.addWidget(pill, 0, idx)
            kpi_grid.setColumnStretch(idx, 1)
        regime_l.addLayout(kpi_grid)
        self._root.addWidget(self.regime_frame)

        # 002_TOP_5_SHORTLIST
        self.shortlist_frame = ChamferedFrame("002_TOP_5_SHORTLIST", hazard_stripes=True, chamfer=10, header_height=26)
        self.shortlist_frame.setMinimumWidth(0)
        sl_l = QVBoxLayout(self.shortlist_frame)
        sl_l.setContentsMargins(0, 0, 0, 0)
        sl_l.setSpacing(8)

        sl_bar = QHBoxLayout()
        sl_bar.setSpacing(8)
        self._shortlist_meta = QLabel("RANKED A1-A5 // CLICK ANY CARD TO LOCK SIGNAL IN 02_CANDIDATES")
        self._shortlist_meta.setFont(mono_font(11))
        self._shortlist_meta.setStyleSheet(f"color: {COLORS['text_secondary']}; background: transparent;")
        self._shortlist_meta.setWordWrap(True)
        self._shortlist_meta.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        sl_all_btn = QPushButton("OPEN 02_CANDIDATES")
        sl_all_btn.setStyleSheet("min-height: 26px; padding: 2px 10px; font-size: 11px;")
        sl_all_btn.clicked.connect(lambda: self.openRouteRequested.emit("candidates"))
        sl_bar.addWidget(self._shortlist_meta, 1)
        sl_bar.addWidget(sl_all_btn)
        sl_l.addLayout(sl_bar)

        self._shortlist_container = QWidget()
        self._shortlist_container.setMinimumWidth(0)
        self._shortlist_layout = QGridLayout(self._shortlist_container)
        self._shortlist_layout.setContentsMargins(0, 0, 0, 0)
        self._shortlist_layout.setSpacing(8)
        sl_l.addWidget(self._shortlist_container)
        self._root.addWidget(self.shortlist_frame)

        # 003_DISCLOSURES_&_TELEMETRY
        self.telemetry_frame = ChamferedFrame(
            "003_DISCLOSURES_&_TELEMETRY", hazard_stripes=True, chamfer=10, header_height=26
        )
        self.telemetry_frame.setMinimumWidth(0)
        tel_grid = QGridLayout(self.telemetry_frame)
        tel_grid.setContentsMargins(0, 0, 0, 0)
        tel_grid.setSpacing(10)

        # Left: Disclosures + Headlines feed
        feed_box = QFrame()
        feed_box.setMinimumWidth(0)
        feed_box.setStyleSheet(f"background-color: {COLORS['surface_raised']}; border: 1px solid {COLORS['divider']};")
        feed_l = QVBoxLayout(feed_box)
        feed_l.setContentsMargins(10, 8, 10, 8)
        feed_l.setSpacing(6)

        feed_head = QHBoxLayout()
        feed_head.setSpacing(6)
        feed_cap = QLabel("DISCLOSURES & MARKET FEED")
        feed_cap.setFont(mono_font(11, weight=QFont.Weight.Bold))
        feed_cap.setStyleSheet(f"color: {COLORS['text_primary']}; border: none; background: transparent;")
        feed_cap.setWordWrap(True)
        feed_cap.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        disc_btn = QPushButton("RESEARCH")
        disc_btn.setStyleSheet("min-height: 24px; padding: 2px 8px; font-size: 11px;")
        disc_btn.clicked.connect(lambda: self.openRouteRequested.emit("research"))
        news_btn = QPushButton("NEWS")
        news_btn.setStyleSheet("min-height: 24px; padding: 2px 8px; font-size: 11px;")
        news_btn.clicked.connect(lambda: self.openRouteRequested.emit("news"))
        feed_head.addWidget(feed_cap, 1)
        feed_head.addWidget(disc_btn)
        feed_head.addWidget(news_btn)
        feed_l.addLayout(feed_head)

        self._disclosures_body = QLabel("No recent disclosure notices in snapshot.")
        self._disclosures_body.setFont(mono_font(11))
        self._disclosures_body.setStyleSheet(f"color: {COLORS['text_secondary']}; border: none; background: transparent;")
        self._disclosures_body.setWordWrap(True)
        self._disclosures_body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        feed_l.addWidget(self._disclosures_body)

        self._news_body = QLabel("News feed waiting for initial cloud read.")
        self._news_body.setFont(mono_font(11))
        self._news_body.setStyleSheet(f"color: {COLORS['text_muted']}; border: none; background: transparent;")
        self._news_body.setWordWrap(True)
        self._news_body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        feed_l.addWidget(self._news_body)
        feed_l.addStretch(1)
        tel_grid.addWidget(feed_box, 0, 0)

        # Center: Verified Coverage / Breadth Gauge
        gauge_box = QFrame()
        gauge_box.setMinimumWidth(0)
        gauge_box.setStyleSheet(f"background-color: {COLORS['surface_raised']}; border: 1px solid {COLORS['divider']};")
        gauge_l = QVBoxLayout(gauge_box)
        gauge_l.setContentsMargins(8, 8, 8, 8)
        gauge_l.setSpacing(4)
        gauge_cap = QLabel("COVERAGE // BREADTH")
        gauge_cap.setFont(mono_font(11, weight=QFont.Weight.Bold))
        gauge_cap.setStyleSheet(f"color: {COLORS['text_primary']}; border: none; background: transparent;")
        gauge_cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        gauge_l.addWidget(gauge_cap)

        self.coverage_gauge = RadialArcGauge(
            value=0.0,
            minimum=0.0,
            maximum=100.0,
            span_degrees=200.0,
            unit_suffix="%",
            caption="COVERAGE",
            parent=gauge_box,
        )
        self.coverage_gauge.setMinimumSize(110, 96)
        self.coverage_gauge.setFixedHeight(118)
        gauge_l.addWidget(self.coverage_gauge, 1)

        self._telemetry_meta = QLabel("Hit rate — · Pending — · Eq —")
        self._telemetry_meta.setFont(mono_font(10))
        self._telemetry_meta.setStyleSheet(f"color: {COLORS['text_secondary']}; border: none; background: transparent;")
        self._telemetry_meta.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._telemetry_meta.setWordWrap(True)
        self._telemetry_meta.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        gauge_l.addWidget(self._telemetry_meta)
        tel_grid.addWidget(gauge_box, 0, 1)

        # Right: Compact Launch Bay Card -> 06_OPERATIONS
        self.launch_bay_card = ChamferedFrame(
            "LAUNCH_BAY", hazard_stripes=True, chamfer=8, header_height=24, fill_color=COLORS["surface_raised"]
        )
        self.launch_bay_card.setMinimumWidth(0)
        lb_l = QVBoxLayout(self.launch_bay_card)
        lb_l.setContentsMargins(0, 0, 0, 0)
        lb_l.setSpacing(8)

        self.launch_status_badge = HazardBadge(
            "CLOUD SCAN // STANDBY", "06_OPERATIONS CONSOLE", show_icon=False, parent=self.launch_bay_card
        )
        self.launch_status_badge.setMinimumWidth(0)
        self.launch_status_badge.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        lb_l.addWidget(self.launch_status_badge)

        self.launch_progress_bar = SegmentedBar(segments=14, value=0.0, show_frame=False, parent=self.launch_bay_card)
        self.launch_progress_bar.setMinimumWidth(0)
        self.launch_progress_bar.setFixedHeight(12)
        lb_l.addWidget(self.launch_progress_bar)

        self.launch_bay_btn = QPushButton("OPEN LAUNCH BAY")
        self.launch_bay_btn.setProperty("variant", "primary")
        self.launch_bay_btn.setAccessibleName("Open 06 Operations Cloud Launch Console")
        self.launch_bay_btn.clicked.connect(lambda: self.openRouteRequested.emit("operations"))
        lb_l.addWidget(self.launch_bay_btn)
        lb_l.addStretch(1)
        tel_grid.addWidget(self.launch_bay_card, 0, 2)

        tel_grid.setColumnStretch(0, 4)
        tel_grid.setColumnStretch(1, 2)
        tel_grid.setColumnStretch(2, 3)
        self._root.addWidget(self.telemetry_frame)
        self._root.addStretch(1)

    def apply_settings(self, settings: DesktopSettings) -> None:
        rm = bool(settings.reduced_motion)
        self.regime_sphere.set_reduced_motion(rm)
        self.regime_wave.set_reduced_motion(rm)
        self.coverage_gauge.set_reduced_motion(rm)
        self.launch_progress_bar.set_reduced_motion(rm)
        for card in self._shortlist_cards:
            card.score_bar.set_reduced_motion(rm)

    def set_scan_telemetry(self, active: bool, status_text: str = "", progress: float = 0.0) -> None:
        """Update compact Launch Bay status from cloud scanner telemetry (wired in Prompt 3)."""
        if active:
            self.launch_status_badge.set_text(status_text or "SCAN // LIVE", "CLOUD DISPATCH ACTIVE")
        else:
            self.launch_status_badge.set_text(status_text or "CLOUD SCAN // STANDBY", "06_OPERATIONS CONSOLE")
        self.launch_progress_bar.set_value(max(0.0, min(100.0, float(progress))))

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        cols = 5 if self.width() >= 940 else 3
        if cols != self._last_cols and self._shortlist_cards:
            self._relayout_shortlist(cols)

    def _relayout_shortlist(self, cols: int) -> None:
        self._last_cols = cols
        while self._shortlist_layout.count():
            self._shortlist_layout.takeAt(0)
        for c in range(5):
            self._shortlist_layout.setColumnStretch(c, 1 if c < cols else 0)
        for idx, card in enumerate(self._shortlist_cards):
            self._shortlist_layout.addWidget(card, idx // cols, idx % cols)

    def update_snapshot(self, snapshot: dict[str, Any] | None) -> None:
        while self._shortlist_layout.count():
            item = self._shortlist_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._shortlist_cards.clear()
        self._shortlist_fallback = None

        if not snapshot or not snapshot.get("signals"):
            self._empty_panel.setVisible(True)
            self.shortlist_frame.setVisible(False)
            self.regime_sphere.set_regime_metrics(breadth_ratio=0.25, universe_ratio=0.2)
            self.regime_wave.set_metrics(breadth_ratio=0.25, eligible_ratio=0.2)
            self.coverage_gauge.set_value(0.0)
            if snapshot and snapshot.get("source_mode") == "Unavailable":
                err = snapshot.get("sync_error") or "Cloud release snapshot could not be retrieved."
                stage = snapshot.get("sync_error_stage") or "sync"
                self._empty_panel.set_state(
                    "Market snapshot unavailable",
                    f"Sync stopped at stage '{stage}': {err}. Check network access or inspect Operations.",
                )
            elif snapshot and snapshot.get("signals") == []:
                self._empty_panel.set_state(
                    "No signals published in snapshot",
                    f"Source mode: {snapshot.get('source_mode') or 'Unknown'}. No candidate rows were returned.",
                )
            return

        self._empty_panel.setVisible(False)
        self.shortlist_frame.setVisible(True)

        signals = snapshot.get("signals") or []
        shortlist = [r for r in signals if r.get("candidate_rank")]
        eligible_count = sum(
            1
            for r in signals
            if (isinstance(r.get("shortlist"), dict) and r["shortlist"].get("exclusion") is None)
            or (not isinstance(r.get("shortlist"), dict) and r.get("candidate_rank") is not None)
        )
        paper = snapshot.get("paper") or {}
        paper_orders = paper.get("orders") or []
        paper_eligible = sum(
            1 for o in paper_orders if isinstance(o, dict) and str(o.get("decision") or "").lower() == "eligible"
        )
        history = snapshot.get("history") or []
        unresolved_count = sum(1 for h in history if h.get("status") in ("pending", "unverified"))
        run_id = snapshot.get("run_id") or (snapshot.get("scan") or {}).get("run_id") or "—"

        total_n = len(signals)
        breadth_pct = (eligible_count / total_n * 100.0) if total_n > 0 else 0.0
        breadth_ratio = breadth_pct / 100.0
        universe_ratio = min(1.0, total_n / 120.0)
        self.regime_sphere.set_regime_metrics(breadth_ratio=breadth_ratio, universe_ratio=universe_ratio)
        self.regime_wave.set_metrics(breadth_ratio=breadth_ratio, eligible_ratio=breadth_ratio)

        self._kpi_universe.value_lbl.setText(f"{total_n}")
        self._kpi_universe.sub_lbl.setText(
            f"Run #{run_id} · Shortlist {len(shortlist)}/5 · Session {snapshot.get('price_session', '—')}"
        )

        self._kpi_eligible.value_lbl.setText(f"{eligible_count}")
        self._kpi_eligible.sub_lbl.setText(
            f"Shortlist {len(shortlist)} · Paper-eligible {paper_eligible}"
        )

        outcomes = snapshot.get("outcomes") or {}
        hit_rate = outcomes.get("target_hit_rate")
        hit_txt = f"{float(hit_rate) * 100.0:.1f}%" if isinstance(hit_rate, (int, float)) else "—"
        self._kpi_breadth.value_lbl.setText(f"{breadth_pct:.0f}%" if total_n > 0 else "—")
        self._kpi_breadth.sub_lbl.setText(
            f"Hit rate {hit_txt} ({outcomes.get('hits', 0)}/{outcomes.get('total', 0)})"
        )

        val = snapshot.get("validation") or {}
        nd_val = val.get("next_day") if isinstance(val.get("next_day"), dict) else {}
        val_status = nd_val.get("status") or ("Promoted" if nd_val.get("promoted") else ("Unavailable" if not val else "Pending"))
        verified_sess = str(snapshot.get("verified_through") or "—")
        self._kpi_session.value_lbl.setText(verified_sess)
        self._kpi_session.sub_lbl.setText(
            f"Gate: {str(val_status).replace('_', ' ').capitalize()} · {snapshot.get('selection_policy') or '—'}"
        )

        dh = (snapshot.get("research") or {}).get("data_health") or {}
        cov_count = dh.get("symbol_count")
        if isinstance(cov_count, (int, float)) and cov_count > 0:
            cov_pct = min(100.0, (total_n / float(cov_count)) * 100.0)
        else:
            corroborated = sum(1 for r in signals if "corroborat" in str(r.get("source_status") or "").lower() or (r.get("consensus_confidence") or 0) >= 0.8)
            cov_pct = (corroborated / total_n * 100.0) if total_n > 0 and corroborated > 0 else breadth_pct
        self.coverage_gauge.set_value(cov_pct)

        equity = paper.get("equity")
        eq_cur = next((signal_currency(r) for r in shortlist if signal_currency(r)), None)
        eq_txt = fmt_price(equity, eq_cur, decimals=0) if equity is not None else "—"
        self._telemetry_meta.setText(
            f"Hit {hit_txt} · Pending {unresolved_count} · Paper {eq_txt}"
        )

        cols = 5 if self.width() >= 940 else 3
        self._last_cols = cols
        for c in range(5):
            self._shortlist_layout.setColumnStretch(c, 1 if c < cols else 0)
        if shortlist:
            for idx, row in enumerate(shortlist[:5]):
                card = _ShortlistCard(row, self._shortlist_container)
                card.clicked.connect(self.openCandidateRequested.emit)
                self._shortlist_cards.append(card)
                self._shortlist_layout.addWidget(card, idx // cols, idx % cols)
        else:
            fallback = StatePanel(
                "No Top 5 shortlist promoted for this session",
                f"Source: {snapshot.get('source_mode') or '—'} · Policy: {snapshot.get('selection_policy') or '—'}. "
                "Zero qualifying names were ranked; inspect all tracked signals inside Candidates.",
                action_label="Open Candidates",
            )
            fallback.actionRequested.connect(lambda: self.openRouteRequested.emit("candidates"))
            self._shortlist_fallback = fallback
            self._shortlist_layout.addWidget(fallback, 0, 0, 1, cols)

        events = (snapshot.get("disclosures") or {}).get("events") or []
        if events:
            lines = [
                f"[{str(e.get('published_at') or e.get('published_date') or e.get('session') or '—')[:10]}] "
                f"EGX // {e.get('symbol') or 'EGX'} — {e.get('title') or e.get('event_type') or 'Notice'}"
                for e in events[:4]
            ]
            self._disclosures_body.setText("\n".join(lines))
        else:
            self._disclosures_body.setText(
                f"VERIFIED THROUGH {verified_sess} · "
                f"UPDATED {snapshot.get('verification_updated_at') or '—'} · "
                f"COVERAGE SYMBOLS: {dh.get('symbol_count', total_n)}"
            )

    def update_news(self, news: dict[str, Any] | None) -> None:
        if not news or not news.get("items"):
            self._news_body.setText("No cached or cloud news headlines available.")
            return
        lines = [
            f"[{it.get('organization') or it.get('source', 'FEED')}] {it.get('title') or it.get('title_ar', 'Untitled')}"
            for it in (news.get("items") or [])[:3]
        ]
        self._news_body.setText("\n".join(lines))
