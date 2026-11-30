"""Candidate Inspector Drawer / Detail Pane (Sections A through F)."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.models.candidates import fmt_num
from praecursor.desktop.resources.icons import nav_icon, nav_icon_size
from praecursor.desktop.theme import COLORS
from praecursor.desktop.widgets.source_badge import SourceBadge


class CandidateDetailPanel(QFrame):
    """Structured Sections A-F inspector for a selected EGX signal row."""

    openHistoryRequested = Signal(str)
    openOperationsRequested = Signal()
    statusMessage = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self._row: dict[str, Any] | None = None
        self._snapshot: dict[str, Any] | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(self.scroll)

        body = QWidget()
        self._layout = QVBoxLayout(body)
        self._layout.setContentsMargins(16, 14, 16, 14)
        self._layout.setSpacing(12)
        self.scroll.setWidget(body)

        # Section A: Header + Identity + Provenance
        head_row = QHBoxLayout()
        head_col = QVBoxLayout()
        head_col.setSpacing(2)
        self.symbol_label = QLabel("No candidate selected")
        self.symbol_label.setProperty("role", "pageTitle")
        self.company_label = QLabel("Choose a row in the table to inspect signal evidence and levels.")
        self.company_label.setProperty("role", "secondary")
        self.company_label.setWordWrap(True)
        head_col.addWidget(self.symbol_label)
        head_col.addWidget(self.company_label)
        head_row.addLayout(head_col, 1)
        self.rank_badge = SourceBadge("Unranked", variant="neutral")
        head_row.addWidget(self.rank_badge, 0, Qt.AlignmentFlag.AlignTop)
        self._layout.addLayout(head_row)

        # Quick action strip
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.copy_btn = QPushButton("Copy Plan")
        self.copy_btn.setIcon(nav_icon("copy", COLORS["text_secondary"]))
        self.copy_btn.setIconSize(nav_icon_size())
        self.copy_btn.clicked.connect(self._copy_plan)
        self.history_btn = QPushButton("View History")
        self.history_btn.setIcon(nav_icon("history", COLORS["text_secondary"]))
        self.history_btn.setIconSize(nav_icon_size())
        self.history_btn.clicked.connect(self._emit_history)
        self.ops_btn = QPushButton("Sync Status")
        self.ops_btn.setIcon(nav_icon("operations", COLORS["text_secondary"]))
        self.ops_btn.setIconSize(nav_icon_size())
        self.ops_btn.clicked.connect(self.openOperationsRequested.emit)
        actions.addWidget(self.copy_btn)
        actions.addWidget(self.history_btn)
        actions.addWidget(self.ops_btn)
        actions.addStretch(1)
        self._layout.addLayout(actions)

        # Section B: Active Plan Levels Grid
        self.plan_title = QLabel("Active Plan Levels (Verified Policy)")
        self.plan_title.setProperty("role", "sectionTitle")
        self._layout.addWidget(self.plan_title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        self._kv: dict[str, QLabel] = {}
        fields = [
            ("close", "Latest Close (EGP)"),
            ("target", "Next-Day Target"),
            ("stop", "Next-Day Stop"),
            ("rr", "Net Reward / Risk"),
            ("swing_target", "Swing Target"),
            ("swing_stop", "Swing Stop"),
            ("atr14", "ATR (14)"),
            ("cost_bps", "Scenario Cost (bps)"),
        ]
        for idx, (key, title) in enumerate(fields):
            r, c = divmod(idx, 2)
            k_lbl = QLabel(title)
            k_lbl.setProperty("role", "muted")
            v_lbl = QLabel("—")
            v_lbl.setProperty("mono", True)
            v_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(k_lbl, r * 2, c)
            grid.addWidget(v_lbl, r * 2 + 1, c)
            self._kv[key] = v_lbl
        self._layout.addLayout(grid)

        # Section C: Model Scores & Calibration
        self.scores_title = QLabel("Scores & Model Calibration")
        self.scores_title.setProperty("role", "sectionTitle")
        self._layout.addWidget(self.scores_title)
        self.scores_body = QLabel("—")
        self.scores_body.setProperty("role", "secondary")
        self.scores_body.setWordWrap(True)
        self.scores_body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._layout.addWidget(self.scores_body)

        # Section D: Selection & Exclusion Rationale
        self.reasons_title = QLabel("Selection Evidence & Eligibility")
        self.reasons_title.setProperty("role", "sectionTitle")
        self._layout.addWidget(self.reasons_title)
        self.reasons_body = QLabel("—")
        self.reasons_body.setProperty("role", "secondary")
        self.reasons_body.setWordWrap(True)
        self.reasons_body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._layout.addWidget(self.reasons_body)

        # Section E: Shadow / Experimental Adaptive Plan Comparison
        self.shadow_title = QLabel("Experimental Shadow Levels (Unpromoted)")
        self.shadow_title.setProperty("role", "sectionTitle")
        self._layout.addWidget(self.shadow_title)
        self.shadow_body = QLabel("—")
        self.shadow_body.setProperty("role", "secondary")
        self.shadow_body.setWordWrap(True)
        self._layout.addWidget(self.shadow_body)

        # Section F: Data Quality & Session Audit
        self.audit_title = QLabel("Data Quality & Session Provenance")
        self.audit_title.setProperty("role", "sectionTitle")
        self._layout.addWidget(self.audit_title)
        self.audit_body = QLabel("—")
        self.audit_body.setProperty("role", "muted")
        self.audit_body.setWordWrap(True)
        self._layout.addWidget(self.audit_body)
        self._layout.addStretch(1)

    def set_candidate(self, row: dict[str, Any] | None, snapshot: dict[str, Any] | None) -> None:
        self._row = row
        self._snapshot = snapshot
        has_row = row is not None
        self.copy_btn.setEnabled(has_row)
        self.history_btn.setEnabled(has_row)
        if not row:
            self.symbol_label.setText("No candidate selected")
            self.company_label.setText("Choose a row in the table to inspect signal evidence and levels.")
            self.rank_badge.set_badge("Unselected", variant="muted")
            for lbl in self._kv.values():
                lbl.setText("—")
            self.scores_body.setText("—")
            self.reasons_body.setText("—")
            self.shadow_body.setText("—")
            self.audit_body.setText("—")
            return

        sym = str(row.get("symbol") or "—")
        comp = str(row.get("company") or "")
        rank = row.get("candidate_rank")
        self.symbol_label.setText(sym)
        self.company_label.setText(comp or "EGX listed equity")
        if rank is not None:
            self.rank_badge.set_badge(f"Shortlist #{rank}", variant="silver")
        else:
            self.rank_badge.set_badge("Tracked Signal", variant="neutral")

        plans = row.get("plans") or {}
        nd_plan = plans.get("next_day") or {}
        self._kv["close"].setText(fmt_num(row.get("latest_close"), 2))
        self._kv["target"].setText(fmt_num(row.get("next_day_target"), 2))
        self._kv["stop"].setText(fmt_num(row.get("next_day_stop_loss"), 2))
        self._kv["rr"].setText(fmt_num(nd_plan.get("net_reward_risk"), 2, "x"))
        self._kv["swing_target"].setText(fmt_num(row.get("swing_target"), 2))
        self._kv["swing_stop"].setText(fmt_num(row.get("swing_stop_loss"), 2))
        self._kv["atr14"].setText(fmt_num(nd_plan.get("atr14"), 2))
        self._kv["cost_bps"].setText(fmt_num(nd_plan.get("scenario_cost_bps"), 0))

        nd_prob = row.get("next_day_probability")
        nd_prob_txt = f"{float(nd_prob) * 100.0:.1f}%" if isinstance(nd_prob, (int, float)) and math.isfinite(float(nd_prob)) else "—"
        sw_prob = row.get("swing_probability")
        sw_prob_txt = f"{float(sw_prob) * 100.0:.1f}%" if isinstance(sw_prob, (int, float)) and math.isfinite(float(sw_prob)) else "—"
        self.scores_body.setText(
            f"Next-Day: score {fmt_num(row.get('next_day_score'), 1)} ({row.get('next_day_label') or '—'}) · "
            f"prob {nd_prob_txt} · model {row.get('model_version') or '—'}\n"
            f"Swing (5D): score {fmt_num(row.get('swing_score'), 1)} ({row.get('swing_label') or '—'}) · "
            f"prob {sw_prob_txt} · model {row.get('swing_model_version') or '—'}\n"
            f"Consensus Confidence: {fmt_num(row.get('consensus_confidence'), 2)}"
        )

        reasons = list(row.get("selection_reasons") or []) + list(row.get("next_day_reasons") or [])
        shortlist = row.get("shortlist") or {}
        excl = shortlist.get("exclusion")
        reason_lines = [f"• {r}" for r in reasons[:6]] if reasons else ["• No textual signal reasons attached."]
        if excl:
            reason_lines.insert(0, f"Shortlist exclusion: {excl}")
        if nd_plan.get("target_reason") or nd_plan.get("stop_reason"):
            reason_lines.append(
                f"Plan sizing: {nd_plan.get('target_reason') or '—'} / {nd_plan.get('stop_reason') or '—'}"
            )
        self.reasons_body.setText("\n".join(reason_lines))

        adaptive = row.get("adaptive_levels")
        if isinstance(adaptive, dict) and adaptive:
            nd_sh = adaptive.get("next_day") if isinstance(adaptive.get("next_day"), dict) else adaptive
            self.shadow_body.setText(
                f"Adaptive candidate levels (non-promoted experiment): "
                f"Target {fmt_num(nd_sh.get('target'), 2)} · Stop {fmt_num(nd_sh.get('stop_loss'), 2)} · "
                f"Source: {nd_sh.get('method') or 'experimental'}"
            )
        else:
            self.shadow_body.setText("No unpromoted adaptive shadow levels stored for this symbol.")

        self.audit_body.setText(
            f"Feature session: {row.get('feature_session') or '—'}   |   "
            f"Data quality: {fmt_num(row.get('data_quality_score'), 2)}   |   "
            f"Feed status: {row.get('source_status') or 'Verified'}   |   "
            f"Policy: {shortlist.get('policy') or (snapshot or {}).get('selection_policy') or 'active'}"
        )

    def _copy_plan(self) -> None:
        if not self._row:
            return
        r = self._row
        text = (
            f"{r.get('symbol')} ({r.get('company', '')}) | Session {r.get('feature_session')}\n"
            f"Close: {fmt_num(r.get('latest_close'), 2)} | Target: {fmt_num(r.get('next_day_target'), 2)} | "
            f"Stop: {fmt_num(r.get('next_day_stop_loss'), 2)} | ND Score: {fmt_num(r.get('next_day_score'), 1)}"
        )
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
            self.statusMessage.emit(f"Copied {r.get('symbol')} plan summary to clipboard.")

    def _emit_history(self) -> None:
        if self._row and self._row.get("symbol"):
            self.openHistoryRequested.emit(str(self._row["symbol"]))
