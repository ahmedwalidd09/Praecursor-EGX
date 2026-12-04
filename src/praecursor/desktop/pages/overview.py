"""Overview workspace: morning briefing, Original Top Five shortlist, and trust health."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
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
from praecursor.desktop.theme import COLORS
from praecursor.desktop.widgets.source_badge import SourceBadge
from praecursor.desktop.widgets.state_panel import StatePanel, build_metric_card


class _ShortlistCard(QFrame):
    """Clickable monochrome card for a single Original Top Five shortlist candidate."""

    clicked = Signal(str)

    def __init__(self, row: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._symbol = str(row.get("symbol") or "")
        self.setProperty("card", True)
        self.setMinimumWidth(0)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"Shortlist candidate {self._symbol}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        top = QHBoxLayout()
        sym = QLabel(f"#{row.get('candidate_rank')}  {self._symbol}")
        sym.setStyleSheet(f"font-size: 16px; font-weight: 700; color: {COLORS['text_primary']};")
        sym.setWordWrap(True)
        sym.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        score_badge = SourceBadge(f"Score {fmt_num(row.get('next_day_score'), 1)}", variant="silver")
        top.addWidget(sym, 1)
        top.addWidget(score_badge)
        layout.addLayout(top)

        comp = QLabel(str(row.get("company") or "EGX Equity"))
        comp.setProperty("role", "secondary")
        comp.setWordWrap(True)
        comp.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(comp)

        currency = signal_currency(row)
        dp = price_decimals(row.get("latest_close"))
        levels = QLabel(
            f"Ref {fmt_price(row.get('latest_close'), currency, decimals=dp)}   ·   "
            f"Target {fmt_price(row.get('next_day_target'), currency, decimals=dp)}   ·   "
            f"Stop {fmt_price(row.get('next_day_stop_loss'), currency, decimals=dp)}"
        )
        levels.setProperty("mono", True)
        levels.setWordWrap(True)
        levels.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(levels)

        reasons = row.get("selection_reasons") or row.get("next_day_reasons") or []
        reason_text = str(reasons[0]) if reasons else "Verified top-ranked signal"
        r_lbl = QLabel(reason_text)
        r_lbl.setProperty("role", "muted")
        r_lbl.setWordWrap(True)
        r_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(r_lbl)

        open_btn = QPushButton(f"Inspect {self._symbol}")
        open_btn.clicked.connect(lambda: self.clicked.emit(self._symbol))
        layout.addWidget(open_btn)


class OverviewPage(QWidget):
    """Primary desktop home workspace summarizing session readiness and shortlist."""

    openCandidateRequested = Signal(str)
    openRouteRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)

        body = QWidget()
        body.setMinimumWidth(0)
        self._root = QVBoxLayout(body)
        self._root.setContentsMargins(0, 0, 12, 8)
        self._root.setSpacing(14)
        scroll.setWidget(body)

        # KPI Summary Row
        kpi_row = QGridLayout()
        kpi_row.setContentsMargins(0, 0, 0, 0)
        kpi_row.setSpacing(10)
        c1, self._kpi_signals_val, self._kpi_signals_sub = build_metric_card(
            "Tracked Universe", "—", "Signals in active session"
        )
        c2, self._kpi_hits_val, self._kpi_hits_sub = build_metric_card(
            "Verified Outcome Hit Rate", "—", "Executable trades & hit count"
        )
        c3, self._kpi_paper_val, self._kpi_paper_sub = build_metric_card(
            "Paper Portfolio Equity", "—", "Net return & max drawdown"
        )
        c4, self._kpi_val_val, self._kpi_val_sub = build_metric_card(
            "Model Readiness Gate", "—", "Rolling validation & promotion"
        )
        for idx, card in enumerate((c1, c2, c3, c4)):
            kpi_row.addWidget(card, 0, idx)
            kpi_row.setColumnStretch(idx, 1)
        self._root.addLayout(kpi_row)

        # Original Top Five Section
        sl_head = QHBoxLayout()
        sl_title = QLabel("Original Top Five Shortlist")
        sl_title.setProperty("role", "sectionTitle")
        sl_title.setWordWrap(True)
        sl_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        sl_all_btn = QPushButton("Open Full Candidates Workspace")
        sl_all_btn.clicked.connect(lambda: self.openRouteRequested.emit("candidates"))
        sl_head.addWidget(sl_title, 1)
        sl_head.addWidget(sl_all_btn)
        self._root.addLayout(sl_head)

        self._shortlist_container = QWidget()
        self._shortlist_layout = QGridLayout(self._shortlist_container)
        self._shortlist_layout.setContentsMargins(0, 0, 0, 0)
        self._shortlist_layout.setSpacing(10)
        self._shortlist_layout.setColumnStretch(0, 1)
        self._shortlist_layout.setColumnStretch(1, 1)
        self._root.addWidget(self._shortlist_container)

        self._empty_panel = StatePanel(
            "Waiting for market snapshot",
            "Cached cloud snapshots and local verified runs appear here automatically. Refresh view if offline.",
            action_label="Open Operations",
        )
        self._empty_panel.actionRequested.connect(lambda: self.openRouteRequested.emit("operations"))
        self._root.addWidget(self._empty_panel)

        # Two-column bottom briefing: Disclosures & News Highlights
        lower_row = QHBoxLayout()
        lower_row.setSpacing(12)

        disc_card = QFrame()
        disc_card.setProperty("card", True)
        disc_card.setMinimumWidth(0)
        disc_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        disc_layout = QVBoxLayout(disc_card)
        disc_layout.setContentsMargins(16, 14, 16, 14)
        disc_layout.setSpacing(6)
        disc_head = QHBoxLayout()
        dt = QLabel("Recent Disclosures & Market Notices")
        dt.setProperty("role", "sectionTitle")
        dt.setWordWrap(True)
        dt.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        disc_btn = QPushButton("Research && Disclosures")
        disc_btn.clicked.connect(lambda: self.openRouteRequested.emit("research"))
        disc_head.addWidget(dt, 1)
        disc_head.addWidget(disc_btn)
        disc_layout.addLayout(disc_head)
        self._disclosures_body = QLabel("No recent disclosure notices in snapshot.")
        self._disclosures_body.setProperty("role", "secondary")
        self._disclosures_body.setWordWrap(True)
        self._disclosures_body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        disc_layout.addWidget(self._disclosures_body)
        disc_layout.addStretch(1)
        lower_row.addWidget(disc_card, 1)

        news_card = QFrame()
        news_card.setProperty("card", True)
        news_card.setMinimumWidth(0)
        news_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        news_layout = QVBoxLayout(news_card)
        news_layout.setContentsMargins(16, 14, 16, 14)
        news_layout.setSpacing(6)
        news_head = QHBoxLayout()
        nt = QLabel("Latest Market News Feed")
        nt.setProperty("role", "sectionTitle")
        nt.setWordWrap(True)
        nt.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        news_btn = QPushButton("Open News")
        news_btn.clicked.connect(lambda: self.openRouteRequested.emit("news"))
        news_head.addWidget(nt, 1)
        news_head.addWidget(news_btn)
        news_layout.addLayout(news_head)
        self._news_body = QLabel("News feed waiting for initial cloud read.")
        self._news_body.setProperty("role", "secondary")
        self._news_body.setWordWrap(True)
        self._news_body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        news_layout.addWidget(self._news_body)
        news_layout.addStretch(1)
        lower_row.addWidget(news_card, 1)

        self._root.addLayout(lower_row)
        self._root.addStretch(1)

    def update_snapshot(self, snapshot: dict[str, Any] | None) -> None:
        while self._shortlist_layout.count():
            item = self._shortlist_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not snapshot or not snapshot.get("signals"):
            self._empty_panel.setVisible(True)
            self._shortlist_container.setVisible(False)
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
        self._shortlist_container.setVisible(True)

        signals = snapshot.get("signals") or []
        shortlist = [r for r in signals if r.get("candidate_rank")]
        paper = snapshot.get("paper") or {}
        paper_orders = paper.get("orders") or []
        paper_eligible = sum(
            1 for o in paper_orders if isinstance(o, dict) and str(o.get("decision") or "").lower() == "eligible"
        )
        history = snapshot.get("history") or []
        unresolved_count = sum(1 for h in history if h.get("status") in ("pending", "unverified"))
        run_id = snapshot.get("run_id") or (snapshot.get("scan") or {}).get("run_id") or "—"

        self._kpi_signals_val.setText(f"{len(shortlist)} / {len(signals)}")
        self._kpi_signals_sub.setText(
            f"Run {run_id} · {paper_eligible} paper-eligible · price session {snapshot.get('price_session', '—')}"
        )

        outcomes = snapshot.get("outcomes") or {}
        hit_rate = outcomes.get("target_hit_rate")
        hit_txt = f"{float(hit_rate) * 100.0:.1f}%" if isinstance(hit_rate, (int, float)) else "—"
        self._kpi_hits_val.setText(hit_txt)
        self._kpi_hits_sub.setText(
            f"{outcomes.get('hits', 0)} hits / {outcomes.get('total', 0)} resolved · "
            f"{unresolved_count} pending/unverified"
        )

        equity = paper.get("equity")
        eq_cur = next((signal_currency(r) for r in shortlist if signal_currency(r)), None)
        self._kpi_paper_val.setText(fmt_price(equity, eq_cur, decimals=0) if equity is not None else "—")
        self._kpi_paper_sub.setText(
            f"Net {fmt_num(paper.get('net_return_pct'), 2, '%', signed=True)} · "
            f"Max DD {fmt_num(paper.get('max_drawdown_pct'), 2, '%')}"
        )

        val = snapshot.get("validation") or {}
        nd_val = val.get("next_day") if isinstance(val.get("next_day"), dict) else {}
        status = nd_val.get("status") or ("Promoted" if nd_val.get("promoted") else ("Unavailable" if not val else "Pending"))
        self._kpi_val_val.setText(str(status).replace("_", " ").capitalize())
        self._kpi_val_sub.setText(f"Policy: {snapshot.get('selection_policy') or '—'}")

        if shortlist:
            for idx, row in enumerate(shortlist[:5]):
                card = _ShortlistCard(row, self._shortlist_container)
                card.clicked.connect(self.openCandidateRequested.emit)
                self._shortlist_layout.addWidget(card, idx // 2, idx % 2)
        else:
            fallback = StatePanel(
                "No Top 5 shortlist promoted for this session",
                f"Source: {snapshot.get('source_mode') or '—'} · Policy: {snapshot.get('selection_policy') or '—'}. "
                "Zero qualifying names were ranked; inspect all tracked signals inside Candidates.",
                action_label="Open Candidates",
            )
            fallback.actionRequested.connect(lambda: self.openRouteRequested.emit("candidates"))
            self._shortlist_layout.addWidget(fallback, 0, 0)

        events = (snapshot.get("disclosures") or {}).get("events") or []
        if events:
            lines = [
                f"• {e.get('symbol') or 'EGX'} ({str(e.get('published_at') or e.get('published_date') or e.get('session') or '—')[:10]}): "
                f"{e.get('title') or e.get('event_type') or 'Notice'}"
                for e in events[:5]
            ]
            self._disclosures_body.setText("\n".join(lines))
        else:
            dh = (snapshot.get("research") or {}).get("data_health") or {}
            self._disclosures_body.setText(
                f"Verified through {snapshot.get('verified_through') or '—'} · "
                f"Active research updated {snapshot.get('verification_updated_at') or '—'} · "
                f"Coverage symbols: {dh.get('symbol_count', len(signals))}"
            )

    def update_news(self, news: dict[str, Any] | None) -> None:
        if not news or not news.get("items"):
            self._news_body.setText("No cached or cloud news headlines available.")
            return
        lines = [
            f"• [{it.get('organization') or it.get('source', 'Feed')}] {it.get('title') or it.get('title_ar', 'Untitled')}"
            for it in (news.get("items") or [])[:5]
        ]
        self._news_body.setText("\n".join(lines))
