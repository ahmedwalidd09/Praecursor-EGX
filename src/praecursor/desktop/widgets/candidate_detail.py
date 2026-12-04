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
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.models.candidates import (
    fmt_num,
    fmt_price,
    paper_eligibility_map,
    paper_eligibility_text,
    price_decimals,
    shortlist_eligibility_text,
    signal_currency,
)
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
        self._horizon: str = "next_day"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(self.scroll)

        body = QWidget()
        body.setMinimumWidth(0)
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
        self.company_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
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
        self.plan_title.setWordWrap(True)
        self.plan_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._layout.addWidget(self.plan_title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self._kv: dict[str, QLabel] = {}
        self._key_labels: dict[str, QLabel] = {}
        fields = [
            ("close", "Reference Close"),
            ("target", "Active Target"),
            ("stop", "Active Stop"),
            ("plan_status", "Plan Status / Version"),
            ("gross_rr", "Gross Reward / Risk"),
            ("rr", "Net Reward / Risk"),
            ("atr14", "ATR (14)"),
            ("cost_bps", "Scenario Cost (bps)"),
        ]
        for idx, (key, title) in enumerate(fields):
            r, c = divmod(idx, 2)
            k_lbl = QLabel(title)
            k_lbl.setProperty("role", "muted")
            k_lbl.setWordWrap(True)
            k_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            v_lbl = QLabel("—")
            v_lbl.setProperty("mono", True)
            v_lbl.setWordWrap(True)
            v_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            v_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(k_lbl, r * 2, c)
            grid.addWidget(v_lbl, r * 2 + 1, c)
            self._key_labels[key] = k_lbl
            self._kv[key] = v_lbl
        self._layout.addLayout(grid)

        # Section C: Model Scores & Calibration
        self.scores_title = QLabel("Scores & Model Calibration")
        self.scores_title.setProperty("role", "sectionTitle")
        self.scores_title.setWordWrap(True)
        self.scores_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._layout.addWidget(self.scores_title)
        self.scores_body = QLabel("—")
        self.scores_body.setProperty("role", "secondary")
        self.scores_body.setWordWrap(True)
        self.scores_body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.scores_body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._layout.addWidget(self.scores_body)

        # Section D: Selection & Exclusion Rationale
        self.reasons_title = QLabel("Selection Evidence & Eligibility")
        self.reasons_title.setProperty("role", "sectionTitle")
        self.reasons_title.setWordWrap(True)
        self.reasons_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._layout.addWidget(self.reasons_title)
        self.reasons_body = QLabel("—")
        self.reasons_body.setProperty("role", "secondary")
        self.reasons_body.setWordWrap(True)
        self.reasons_body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.reasons_body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._layout.addWidget(self.reasons_body)

        # Section E: Shadow / Experimental Adaptive Plan Comparison
        self.shadow_title = QLabel("Experimental Shadow Levels (Unpromoted)")
        self.shadow_title.setProperty("role", "sectionTitle")
        self.shadow_title.setWordWrap(True)
        self.shadow_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._layout.addWidget(self.shadow_title)
        self.shadow_body = QLabel("—")
        self.shadow_body.setProperty("role", "secondary")
        self.shadow_body.setWordWrap(True)
        self.shadow_body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._layout.addWidget(self.shadow_body)

        # Section F: Data Quality & Session Audit
        self.audit_title = QLabel("Data Quality & Session Provenance")
        self.audit_title.setProperty("role", "sectionTitle")
        self.audit_title.setWordWrap(True)
        self.audit_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._layout.addWidget(self.audit_title)
        self.audit_body = QLabel("—")
        self.audit_body.setProperty("role", "muted")
        self.audit_body.setWordWrap(True)
        self.audit_body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._layout.addWidget(self.audit_body)
        self._layout.addStretch(1)

    def set_candidate(
        self,
        row: dict[str, Any] | None,
        snapshot: dict[str, Any] | None,
        *,
        horizon: str = "next_day",
    ) -> None:
        self._row = row
        self._snapshot = snapshot
        self._horizon = horizon if horizon in ("next_day", "swing") else "next_day"
        has_row = row is not None
        self.copy_btn.setEnabled(has_row)
        self.history_btn.setEnabled(has_row)
        if not row:
            self.symbol_label.setText("No candidate selected")
            self.company_label.setText("Choose a row in the table to inspect signal evidence and levels.")
            self.rank_badge.set_badge("Unselected", variant="muted")
            self._key_labels["close"].setText("Reference Close")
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
        currency = signal_currency(row)
        cur_display = currency or "Unknown currency"
        dp = price_decimals(row.get("latest_close"))
        h_label = "Next session" if self._horizon == "next_day" else "20 sessions (Swing)"

        self.symbol_label.setText(sym)
        self.company_label.setText(f"{comp or 'EGX listed equity'} · Horizon: {h_label}")
        if rank is not None:
            self.rank_badge.set_badge(f"Shortlist #{rank}", variant="silver")
        else:
            self.rank_badge.set_badge("Tracked Signal", variant="neutral")

        plans = row.get("plans") or {}
        active_plan = plans.get(self._horizon) if isinstance(plans.get(self._horizon), dict) else {}
        tgt_key = "next_day_target" if self._horizon == "next_day" else "swing_target"
        stop_key = "next_day_stop_loss" if self._horizon == "next_day" else "swing_stop_loss"
        plan_ver = active_plan.get("policy") or ((snapshot or {}).get("plan_versions") or {}).get(self._horizon) or "—"
        plan_status = active_plan.get("status") or ("Available" if row.get(tgt_key) is not None else "Unavailable")

        self.plan_title.setText(f"Active Plan Levels ({h_label} · {plan_ver})")
        self._key_labels["close"].setText(f"Reference Close ({cur_display})")
        self._key_labels["target"].setText(f"{'Next-Day' if self._horizon == 'next_day' else 'Swing (20D)'} Target")
        self._key_labels["stop"].setText(f"{'Next-Day' if self._horizon == 'next_day' else 'Swing (20D)'} Stop")
        self._kv["close"].setText(fmt_price(row.get("latest_close"), currency, decimals=dp))
        self._kv["target"].setText(fmt_price(row.get(tgt_key), currency, decimals=dp))
        self._kv["stop"].setText(fmt_price(row.get(stop_key), currency, decimals=dp))
        self._kv["plan_status"].setText(f"{str(plan_status).replace('_', ' ').capitalize()} · {plan_ver}")
        self._kv["gross_rr"].setText(fmt_num(active_plan.get("gross_reward_risk"), 2, "x"))
        self._kv["rr"].setText(fmt_num(active_plan.get("net_reward_risk"), 2, "x"))
        self._kv["atr14"].setText(fmt_price(active_plan.get("atr14"), currency, decimals=dp))
        self._kv["cost_bps"].setText(fmt_num(active_plan.get("scenario_cost_bps"), 0))

        nd_prob = row.get("next_day_probability")
        nd_prob_txt = f"{float(nd_prob) * 100.0:.1f}%" if isinstance(nd_prob, (int, float)) and not isinstance(nd_prob, bool) and math.isfinite(float(nd_prob)) else "—"
        sw_prob = row.get("swing_probability")
        sw_prob_txt = f"{float(sw_prob) * 100.0:.1f}%" if isinstance(sw_prob, (int, float)) and not isinstance(sw_prob, bool) and math.isfinite(float(sw_prob)) else "—"
        self.scores_body.setText(
            f"Next-Day: score {fmt_num(row.get('next_day_score'), 1)}/100 ({row.get('next_day_label') or '—'}) · "
            f"prob {nd_prob_txt} · model {row.get('model_version') or '—'}\n"
            f"Swing (20D): score {fmt_num(row.get('swing_score'), 1)}/100 ({row.get('swing_label') or '—'}) · "
            f"prob {sw_prob_txt} · model {row.get('swing_model_version') or '—'}\n"
            f"Source Agreement / Consensus: {fmt_num(row.get('consensus_confidence'), 2)}"
        )

        reasons = list(row.get("selection_reasons") or []) + list(row.get("next_day_reasons") or [])
        shortlist = row.get("shortlist") or {}
        shortlist_txt = shortlist_eligibility_text(row)
        target_session = (snapshot or {}).get("target_session")
        p_map = paper_eligibility_map(snapshot)
        paper_order = p_map.get((str(target_session or ""), sym.upper())) or p_map.get(("", sym.upper()))
        paper_txt = paper_eligibility_text(row, p_map, target_session)
        paper_reasons = ", ".join(str(x) for x in (paper_order or {}).get("reasons") or [])
        paper_line = f"Paper scenario: {paper_txt}" + (f" ({paper_reasons})" if paper_reasons else "")

        reason_lines = [
            f"Shortlist eligibility: {shortlist_txt}",
            paper_line,
        ]
        if active_plan.get("target_reason") or active_plan.get("stop_reason"):
            reason_lines.append(
                f"Plan sizing: {active_plan.get('target_reason') or '—'} / {active_plan.get('stop_reason') or '—'}"
            )
        reason_lines.extend(f"• {r}" for r in reasons[:6])
        if not reasons:
            reason_lines.append("• No textual signal reasons attached.")
        self.reasons_body.setText("\n".join(reason_lines))

        adaptive = row.get("adaptive_levels")
        if isinstance(adaptive, list) and adaptive:
            self.shadow_body.setText("\n".join(f"• {note}" for note in adaptive))
        elif isinstance(adaptive, dict) and adaptive:
            nd_sh = adaptive.get(self._horizon) if isinstance(adaptive.get(self._horizon), dict) else adaptive.get("next_day") if isinstance(adaptive.get("next_day"), dict) else adaptive
            self.shadow_body.setText(
                f"Adaptive candidate levels (Shadow — non-promoted): "
                f"Target {fmt_price(nd_sh.get('target'), currency, decimals=dp)} · "
                f"Stop {fmt_price(nd_sh.get('stop_loss'), currency, decimals=dp)} · "
                f"Source: {nd_sh.get('method') or 'experimental'}"
            )
        else:
            self.shadow_body.setText("No unpromoted adaptive shadow levels stored for this symbol.")

        run_id = (snapshot or {}).get("run_id") or ((snapshot or {}).get("scan") or {}).get("run_id") or "—"
        self.audit_body.setText(
            f"Run ID: {run_id}   |   Decision session: {row.get('feature_session') or '—'}   |   "
            f"Target session: {target_session or '—'}\n"
            f"Currency: {cur_display}   |   Data quality: {fmt_num(row.get('data_quality_score'), 2)}   |   "
            f"Feed status: {row.get('source_status') or 'Verified'}   |   "
            f"Policy: {shortlist.get('policy') or (snapshot or {}).get('selection_policy') or 'active'}"
        )

    def _copy_plan(self) -> None:
        if not self._row:
            return
        r = self._row
        currency = signal_currency(r)
        dp = price_decimals(r.get("latest_close"))
        tgt_key = "next_day_target" if self._horizon == "next_day" else "swing_target"
        stop_key = "next_day_stop_loss" if self._horizon == "next_day" else "swing_stop_loss"
        score_key = "next_day_score" if self._horizon == "next_day" else "swing_score"
        text = (
            f"{r.get('symbol')} ({r.get('company', '')}) | Session {r.get('feature_session')} | "
            f"Horizon {self._horizon} | Currency {currency or 'Unknown'}\n"
            f"Close: {fmt_price(r.get('latest_close'), currency, decimals=dp)} | "
            f"Target: {fmt_price(r.get(tgt_key), currency, decimals=dp)} | "
            f"Stop: {fmt_price(r.get(stop_key), currency, decimals=dp)} | "
            f"Score: {fmt_num(r.get(score_key), 1)}/100"
        )
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
            self.statusMessage.emit(f"Copied {r.get('symbol')} plan summary to clipboard.")

    def _emit_history(self) -> None:
        if self._row and self._row.get("symbol"):
            self.openHistoryRequested.emit(str(self._row["symbol"]))
