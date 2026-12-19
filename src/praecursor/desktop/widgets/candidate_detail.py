"""Candidate Inspector Drawer / Detail Pane (Sections A through F) in Tactical FUI HUD."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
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
from praecursor.desktop.theme import COLORS, mono_font
from praecursor.desktop.widgets.fui_primitives import ChamferedFrame, RadialArcGauge, SegmentedBar
from praecursor.desktop.widgets.fui_wireframe import Wireframe3DWidget
from praecursor.desktop.widgets.source_badge import SourceBadge


def _num_or_none(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)):
        return float(val)
    return None


class CandidateDetailPanel(ChamferedFrame):
    """Structured Sections A-F tactical HUD inspector for a selected EGX signal row."""

    openHistoryRequested = Signal(str)
    openOperationsRequested = Signal()
    statusMessage = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            "INSPECTOR // SECTIONS A-F",
            chamfer=10,
            header_strip=True,
            hazard_stripes=True,
            header_height=26,
            parent=parent,
        )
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
        self._layout.setContentsMargins(2, 2, 6, 6)
        self._layout.setSpacing(10)
        self.scroll.setWidget(body)

        # Section A: Header + Identity + Provenance + Gauge
        sec_a = QFrame()
        sec_a.setMinimumWidth(0)
        sec_a.setStyleSheet(f"background-color: {COLORS['surface_raised']}; border: 1px solid {COLORS['divider']};")
        sec_a_l = QVBoxLayout(sec_a)
        sec_a_l.setContentsMargins(8, 8, 8, 8)
        sec_a_l.setSpacing(6)

        head_col = QVBoxLayout()
        head_col.setSpacing(4)
        self.symbol_label = QLabel("No candidate selected")
        self.symbol_label.setProperty("role", "pageTitle")
        self.symbol_label.setStyleSheet("font-size: 20px;")
        self.symbol_label.setWordWrap(True)
        self.symbol_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.rank_badge = SourceBadge("Unranked", variant="neutral")
        self.company_label = QLabel("Choose a row in the table to inspect signal evidence and levels.")
        self.company_label.setProperty("role", "secondary")
        self.company_label.setWordWrap(True)
        self.company_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head_col.addWidget(self.symbol_label)
        head_col.addWidget(self.rank_badge, 0, Qt.AlignmentFlag.AlignLeft)
        head_col.addWidget(self.company_label)
        sec_a_l.addLayout(head_col)

        self.score_gauge = RadialArcGauge(
            value=0.0,
            minimum=0.0,
            maximum=170.0,
            span_degrees=200.0,
            unit_suffix="",
            caption="SCORE",
            readout_text="— / 170",
            parent=sec_a,
        )
        self.score_gauge.setMinimumSize(110, 88)
        self.score_gauge.setFixedHeight(108)
        sec_a_l.addWidget(self.score_gauge)

        # Quick action strip (compact grid so narrow compact splitters never overflow)
        actions = QGridLayout()
        actions.setSpacing(4)
        act_style = "min-height: 24px; padding: 2px 5px; font-size: 11px;"
        self.copy_btn = QPushButton("Copy Plan")
        self.copy_btn.setStyleSheet(act_style)
        self.copy_btn.setMinimumWidth(0)
        self.copy_btn.clicked.connect(self._copy_plan)
        self.history_btn = QPushButton("History")
        self.history_btn.setStyleSheet(act_style)
        self.history_btn.setMinimumWidth(0)
        self.history_btn.clicked.connect(self._emit_history)
        self.ops_btn = QPushButton("Sync")
        self.ops_btn.setStyleSheet(act_style)
        self.ops_btn.setMinimumWidth(0)
        self.ops_btn.clicked.connect(self.openOperationsRequested.emit)
        actions.addWidget(self.copy_btn, 0, 0, 1, 2)
        actions.addWidget(self.history_btn, 1, 0)
        actions.addWidget(self.ops_btn, 1, 1)
        actions.setColumnStretch(0, 1)
        actions.setColumnStretch(1, 1)
        sec_a_l.addLayout(actions)
        self._layout.addWidget(sec_a)

        # Section B (Visual Terrain + Active Plan Levels)
        sec_b = QFrame()
        sec_b.setMinimumWidth(0)
        sec_b.setStyleSheet(f"background-color: {COLORS['surface_raised']}; border: 1px solid {COLORS['divider']};")
        sec_b_l = QVBoxLayout(sec_b)
        sec_b_l.setContentsMargins(8, 8, 8, 8)
        sec_b_l.setSpacing(6)

        self.terrain_mesh = Wireframe3DWidget("terrain_mesh", parent=sec_b)
        self.terrain_mesh.setMinimumSize(110, 84)
        self.terrain_mesh.setFixedHeight(104)
        sec_b_l.addWidget(self.terrain_mesh)

        self.plan_title = QLabel("Active Plan Levels (Verified Policy)")
        self.plan_title.setProperty("role", "sectionTitle")
        self.plan_title.setWordWrap(True)
        self.plan_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.plan_title.setStyleSheet("border: none; background: transparent;")
        sec_b_l.addWidget(self.plan_title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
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
            k_lbl.setStyleSheet("border: none; background: transparent;")
            k_lbl.setWordWrap(True)
            k_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            v_lbl = QLabel("—")
            v_lbl.setProperty("mono", True)
            v_lbl.setStyleSheet("border: none; background: transparent;")
            v_lbl.setWordWrap(True)
            v_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            v_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(k_lbl, r * 2, c)
            grid.addWidget(v_lbl, r * 2 + 1, c)
            self._key_labels[key] = k_lbl
            self._kv[key] = v_lbl
        sec_b_l.addLayout(grid)
        self._layout.addWidget(sec_b)

        # Section C: Group Segmented Meters + Model Calibration
        sec_c = QFrame()
        sec_c.setMinimumWidth(0)
        sec_c.setStyleSheet(f"background-color: {COLORS['surface_raised']}; border: 1px solid {COLORS['divider']};")
        sec_c_l = QVBoxLayout(sec_c)
        sec_c_l.setContentsMargins(8, 8, 8, 8)
        sec_c_l.setSpacing(6)

        self.scores_title = QLabel("Scores & Model Calibration")
        self.scores_title.setProperty("role", "sectionTitle")
        self.scores_title.setStyleSheet("border: none; background: transparent;")
        self.scores_title.setWordWrap(True)
        self.scores_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        sec_c_l.addWidget(self.scores_title)

        self.group_bars: dict[str, SegmentedBar] = {}
        self.group_vals: dict[str, QLabel] = {}
        for key, label in (
            ("next_day", "NEXT-DAY"),
            ("swing", "SWING 20D"),
            ("consensus", "CONSENSUS"),
            ("quality", "DATA QUALITY"),
        ):
            m_row = QHBoxLayout()
            m_row.setSpacing(6)
            m_cap = QLabel(label)
            m_cap.setFont(mono_font(10, weight=QFont.Weight.Bold))
            m_cap.setMinimumWidth(0)
            m_cap.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            m_cap.setStyleSheet(f"color: {COLORS['text_secondary']}; border: none; background: transparent;")
            m_val = QLabel("—")
            m_val.setFont(mono_font(10))
            m_val.setStyleSheet(f"color: {COLORS['text_primary']}; border: none; background: transparent;")
            m_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            m_row.addWidget(m_cap, 1)
            m_row.addWidget(m_val)
            sec_c_l.addLayout(m_row)

            sbar = SegmentedBar(segments=14, value=0.0, minimum=0.0, maximum=100.0, show_frame=False, parent=sec_c)
            sbar.setMinimumWidth(0)
            sbar.setFixedHeight(10)
            sec_c_l.addWidget(sbar)
            self.group_bars[key] = sbar
            self.group_vals[key] = m_val

        self.scores_body = QLabel("—")
        self.scores_body.setProperty("role", "secondary")
        self.scores_body.setStyleSheet("border: none; background: transparent;")
        self.scores_body.setWordWrap(True)
        self.scores_body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.scores_body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sec_c_l.addWidget(self.scores_body)
        self._layout.addWidget(sec_c)

        # Section D: Selection & Exclusion Rationale
        self.reasons_title = QLabel("Selection Evidence & Eligibility")
        self.reasons_title.setProperty("role", "sectionTitle")
        self.reasons_title.setWordWrap(True)
        self.reasons_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._layout.addWidget(self.reasons_title)
        self.reasons_body = QLabel("—")
        self.reasons_body.setProperty("role", "secondary")
        self.reasons_body.setWordWrap(True)
        self.reasons_body.setTextFormat(Qt.TextFormat.PlainText)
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

    def set_reduced_motion(self, enabled: bool) -> None:
        rm = bool(enabled)
        self.score_gauge.set_reduced_motion(rm)
        self.terrain_mesh.set_reduced_motion(rm)
        for sbar in self.group_bars.values():
            sbar.set_reduced_motion(rm)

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
            self.score_gauge.set_value(0.0)
            self.score_gauge.set_readout_text("— / 170")
            self.terrain_mesh.set_terrain_profile(None)
            for key, sbar in self.group_bars.items():
                sbar.set_value(0.0)
                self.group_vals[key].setText("—")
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

        # Update Gauge & Terrain Mesh from real scores / component metrics
        opp_val = _num_or_none(row.get("opportunity_score"))
        nd_val = _num_or_none(row.get("next_day_score"))
        sw_val = _num_or_none(row.get("swing_score"))
        cons_val = _num_or_none(row.get("consensus_confidence"))
        dq_val = _num_or_none(row.get("data_quality_score"))

        if opp_val is not None:
            self.score_gauge.set_value(opp_val)
            self.score_gauge.set_readout_text(f"{opp_val:.0f} / 170")
        elif nd_val is not None:
            scaled = nd_val * 1.7
            self.score_gauge.set_value(scaled)
            self.score_gauge.set_readout_text(f"{nd_val:.1f} / 100")
        else:
            self.score_gauge.set_value(0.0)
            self.score_gauge.set_readout_text("— / 170")

        cons_pct = (cons_val * 100.0 if cons_val <= 1.0 else cons_val) if cons_val is not None else None
        dq_pct = (dq_val * 100.0 if dq_val <= 1.0 else dq_val) if dq_val is not None else None
        self.group_bars["next_day"].set_value(nd_val or 0.0)
        self.group_vals["next_day"].setText(f"{nd_val:.1f}" if nd_val is not None else "—")
        self.group_bars["swing"].set_value(sw_val or 0.0)
        self.group_vals["swing"].setText(f"{sw_val:.1f}" if sw_val is not None else "—")
        self.group_bars["consensus"].set_value(cons_pct or 0.0)
        self.group_vals["consensus"].setText(f"{cons_pct:.0f}%" if cons_pct is not None else "—")
        self.group_bars["quality"].set_value(dq_pct or 0.0)
        self.group_vals["quality"].setText(f"{dq_pct:.0f}%" if dq_pct is not None else "—")

        # Sculpt terrain mesh from score_components if present, else normalized signal profile + volatility
        raw_comps = row.get("score_components")
        weights: list[float] = []
        if isinstance(raw_comps, list) and raw_comps:
            for item in raw_comps[:8]:
                if isinstance(item, dict):
                    sc = _num_or_none(item.get("score"))
                    mx = _num_or_none(item.get("max_score")) or 10.0
                    if sc is not None and mx > 0:
                        weights.append(max(0.0, min(1.0, sc / mx)))
        if not weights:
            for w in (
                (opp_val / 170.0) if opp_val is not None else None,
                (nd_val / 100.0) if nd_val is not None else None,
                (sw_val / 100.0) if sw_val is not None else None,
                (cons_pct / 100.0) if cons_pct is not None else None,
            ):
                if w is not None:
                    weights.append(w)
        atr_num = _num_or_none(active_plan.get("atr14"))
        close_num = _num_or_none(row.get("latest_close"))
        volatility = (atr_num / close_num * 10.0) if (atr_num is not None and close_num and close_num > 0) else 0.35
        self.terrain_mesh.set_terrain_profile(weights or [0.3, 0.3, 0.3, 0.3], volatility=volatility)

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

        nd_prob = _num_or_none(row.get("next_day_probability"))
        nd_prob_txt = f"{nd_prob * 100.0:.1f}%" if nd_prob is not None else "—"
        sw_prob = _num_or_none(row.get("swing_probability"))
        sw_prob_txt = f"{sw_prob * 100.0:.1f}%" if sw_prob is not None else "—"
        self.scores_body.setText(
            f"Next-Day: score {fmt_num(row.get('next_day_score'), 1)}/100 ({row.get('next_day_label') or '—'}) · "
            f"prob {nd_prob_txt} · model {row.get('model_version') or '—'}\n"
            f"Swing (20D): score {fmt_num(row.get('swing_score'), 1)}/100 ({row.get('swing_label') or '—'}) · "
            f"prob {sw_prob_txt} · model {row.get('swing_model_version') or '—'}\n"
            f"Source Agreement / Consensus: {fmt_num(row.get('consensus_confidence'), 2)}"
        )

        reasons = []
        for key in ("selection_reasons", "next_day_reasons"):
            value = row.get(key)
            if isinstance(value, str):
                reasons.extend(part.strip() for part in value.split("; ") if part.strip())
            elif isinstance(value, (list, tuple)):
                reasons.extend(value)
        shortlist = row.get("shortlist") or {}
        shortlist_txt = shortlist_eligibility_text(row)
        target_session = (snapshot or {}).get("target_session")
        p_map = paper_eligibility_map(snapshot)
        paper_order = p_map.get((str(target_session or ""), sym.upper()))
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
