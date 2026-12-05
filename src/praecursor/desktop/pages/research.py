"""Research workspace: Performance, Models, and Experiments (active vs shadow separation)."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.models.candidates import fmt_num, fmt_pct
from praecursor.desktop.widgets.state_panel import build_metric_card


def _fmt_interval(interval: Any, decimals: int = 2) -> str:
    if isinstance(interval, (list, tuple)) and len(interval) >= 2:
        lo, hi = interval[0], interval[1]
        if (
            isinstance(lo, (int, float))
            and isinstance(hi, (int, float))
            and not isinstance(lo, bool)
            and not isinstance(hi, bool)
            and math.isfinite(float(lo))
            and math.isfinite(float(hi))
        ):
            return f"[{float(lo):+.{decimals}f}%, {float(hi):+.{decimals}f}%]"
    return "—"


def _fmt_ratio_pct(value: Any, decimals: int = 1) -> str:
    if value is None or isinstance(value, bool):
        return "—"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(num):
        return "—"
    return f"{num * 100.0:.{decimals}f}%"


def _excess(a: Any, b: Any) -> float | None:
    if (
        isinstance(a, (int, float))
        and isinstance(b, (int, float))
        and not isinstance(a, bool)
        and not isinstance(b, bool)
        and math.isfinite(float(a))
        and math.isfinite(float(b))
    ):
        return float(a) - float(b)
    return None


class ResearchPage(QWidget):
    """Multi-tab research inspection without mixing active scoring, policies, or shadow studies."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        self.tabs = QTabWidget()
        self.tabs.setAccessibleName("Research sections")
        root.addWidget(self.tabs, 1)

        # Tab 1: Performance, Paper Summary, Disclosure Study & Event Cohorts
        perf_tab = QWidget()
        perf_scroll = QScrollArea()
        perf_scroll.setWidgetResizable(True)
        perf_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        perf_scroll.setFrameShape(QFrame.Shape.NoFrame)
        perf_wrap = QWidget()
        perf_wrap.setMinimumWidth(0)
        perf_layout = QVBoxLayout(perf_wrap)
        perf_layout.setContentsMargins(8, 12, 12, 8)
        perf_layout.setSpacing(12)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        c1, self._perf_total, self._perf_total_sub = build_metric_card(
            "Paired Evaluation", "—", "Policy cohort & resolved sessions"
        )
        c2, self._perf_ret, self._perf_ret_sub = build_metric_card(
            "Shortlist vs Universe", "—", "Mean net vs eligible baseline"
        )
        c3, self._perf_disc, self._perf_disc_sub = build_metric_card(
            "Disclosure Study", "—", "Matched pairs & maturity gate"
        )
        for card in (c1, c2, c3):
            kpi_row.addWidget(card, 1)
        perf_layout.addLayout(kpi_row)

        self._perf_basis_label = QLabel("Research performance waiting for snapshot...")
        self._perf_basis_label.setProperty("role", "secondary")
        self._perf_basis_label.setWordWrap(True)
        self._perf_basis_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        perf_layout.addWidget(self._perf_basis_label)

        mg_card = QFrame()
        mg_card.setProperty("card", True)
        mg_card.setMinimumWidth(0)
        mg_layout = QVBoxLayout(mg_card)
        mg_layout.setContentsMargins(12, 10, 12, 10)
        mg_layout.setSpacing(8)
        mg_title = QLabel("Maturity Gate Progress")
        mg_title.setProperty("role", "sectionTitle")
        mg_title.setWordWrap(True)
        mg_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        mg_layout.addWidget(mg_title)
        self._maturity_summary = QLabel("Maturity gate progress waiting for snapshot...")
        self._maturity_summary.setProperty("role", "secondary")
        self._maturity_summary.setWordWrap(True)
        self._maturity_summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        mg_layout.addWidget(self._maturity_summary)
        self._maturity_table = QTableWidget(0, 6)
        self._maturity_table.setHorizontalHeaderLabels(
            ["Gate", "Progress", "Status", "Remaining", "Earliest Unlock", "Scope / Notes"]
        )
        self._maturity_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._maturity_table.verticalHeader().setVisible(False)
        self._maturity_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._maturity_table.setMinimumWidth(0)
        self._maturity_table.setMinimumHeight(185)
        self._maturity_table.setAccessibleName("Maturity gate progress table")
        mg_layout.addWidget(self._maturity_table)
        perf_layout.addWidget(mg_card)

        self._policy_table = QTableWidget(0, 7)
        self._policy_table.setHorizontalHeaderLabels(
            ["Selection Policy", "Sessions", "Selections", "Mean Net", "Universe Net", "Stressed Net", "95% Excess CI"]
        )
        self._policy_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._policy_table.verticalHeader().setVisible(False)
        self._policy_table.setMinimumHeight(130)
        self._policy_table.setAccessibleName("Performance by selection policy cohort table")
        perf_layout.addWidget(self._policy_table)

        self._cohorts_table = QTableWidget(0, 5)
        self._cohorts_table.setHorizontalHeaderLabels(
            ["Disclosure Event Type", "Selections", "Sessions", "Mean Net Return", "Status"]
        )
        self._cohorts_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._cohorts_table.verticalHeader().setVisible(False)
        self._cohorts_table.setMinimumHeight(140)
        self._cohorts_table.setAccessibleName("Event cohorts performance table")
        perf_layout.addWidget(self._cohorts_table, 1)

        perf_scroll.setWidget(perf_wrap)
        perf_box = QVBoxLayout(perf_tab)
        perf_box.setContentsMargins(0, 0, 0, 0)
        perf_box.addWidget(perf_scroll)
        self.tabs.addTab(perf_tab, "Performance")

        # Tab 2: Models & Rolling Validation Gates
        models_tab = QWidget()
        models_layout = QVBoxLayout(models_tab)
        models_layout.setContentsMargins(8, 12, 8, 8)
        models_layout.setSpacing(10)

        self._models_summary = QLabel("Model validation status waiting for snapshot...")
        self._models_summary.setProperty("role", "secondary")
        self._models_summary.setWordWrap(True)
        models_layout.addWidget(self._models_summary)

        self._models_table = QTableWidget(0, 7)
        self._models_table.setHorizontalHeaderLabels(
            ["Horizon", "Gate Status", "Promoted", "P@5 / Net Exp.", "Resolved / Selected", "Coverage (Sess / Exec)", "Protocol / Reason"]
        )
        self._models_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._models_table.verticalHeader().setVisible(False)
        self._models_table.setAccessibleName("Model validation gates table")
        models_layout.addWidget(self._models_table, 1)
        self.tabs.addTab(models_tab, "Models")

        # Tab 3: Experiments, Adaptive Levels & Indicator Study
        exp_tab = QWidget()
        exp_scroll = QScrollArea()
        exp_scroll.setWidgetResizable(True)
        exp_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        exp_scroll.setFrameShape(QFrame.Shape.NoFrame)
        exp_wrap = QWidget()
        exp_wrap.setMinimumWidth(0)
        exp_layout = QVBoxLayout(exp_wrap)
        exp_layout.setContentsMargins(8, 12, 12, 8)
        exp_layout.setSpacing(12)

        banner = QFrame()
        banner.setProperty("card", True)
        b_layout = QVBoxLayout(banner)
        b_layout.setContentsMargins(14, 10, 14, 10)
        b_title = QLabel("Experimental Shadow Zone — Does Not Alter Active Production Scoring")
        b_title.setProperty("role", "sectionTitle")
        b_title.setWordWrap(True)
        b_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        b_desc = QLabel(
            "All metrics below reflect shadow studies (`indicator-study-v1`, adaptive excursion levels, "
            "and registered shadow experiments). Active Top-5 shortlist rankings remain unchanged."
        )
        b_desc.setProperty("role", "secondary")
        b_desc.setWordWrap(True)
        b_desc.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        b_layout.addWidget(b_title)
        b_layout.addWidget(b_desc)
        exp_layout.addWidget(banner)

        self._indicator_summary = QLabel("Indicator study metadata not present in current snapshot.")
        self._indicator_summary.setProperty("role", "secondary")
        self._indicator_summary.setWordWrap(True)
        self._indicator_summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        exp_layout.addWidget(self._indicator_summary)

        self._indicator_table = QTableWidget(0, 7)
        self._indicator_table.setHorizontalHeaderLabels(
            ["Cohort / Policy", "Provenance", "Sessions (Mature)", "P@5", "Mean Net", "Excess vs Univ.", "95% CI / Adopted"]
        )
        self._indicator_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._indicator_table.verticalHeader().setVisible(False)
        self._indicator_table.setMinimumHeight(190)
        self._indicator_table.setAccessibleName("Indicator study evaluation table")
        exp_layout.addWidget(self._indicator_table)

        self._adaptive_summary = QLabel("Adaptive level shadow study metadata not present in current snapshot.")
        self._adaptive_summary.setProperty("role", "secondary")
        self._adaptive_summary.setWordWrap(True)
        self._adaptive_summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        exp_layout.addWidget(self._adaptive_summary)

        self._adaptive_table = QTableWidget(0, 6)
        self._adaptive_table.setHorizontalHeaderLabels(
            ["Horizon", "Recorded / Paired", "Awaiting", "Baseline Slot %", "Adaptive Slot %", "Promotion / 95% CI"]
        )
        self._adaptive_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._adaptive_table.verticalHeader().setVisible(False)
        self._adaptive_table.setMinimumHeight(130)
        self._adaptive_table.setAccessibleName("Adaptive levels shadow trial table")
        exp_layout.addWidget(self._adaptive_table)

        self._shadow_table = QTableWidget(0, 5)
        self._shadow_table.setHorizontalHeaderLabels(
            ["Shadow Experiment", "Status", "Collected / Resolved", "Decision At", "Result / Notes"]
        )
        self._shadow_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._shadow_table.verticalHeader().setVisible(False)
        self._shadow_table.setMinimumHeight(140)
        self._shadow_table.setAccessibleName("Shadow experiments table")
        exp_layout.addWidget(self._shadow_table)
        exp_scroll.setWidget(exp_wrap)

        tab_box = QVBoxLayout(exp_tab)
        tab_box.setContentsMargins(0, 0, 0, 0)
        tab_box.addWidget(exp_scroll)
        self.tabs.addTab(exp_tab, "Experiments")

    def update_snapshot(self, snapshot: dict[str, Any] | None) -> None:
        if not snapshot:
            return
        research = snapshot.get("research") or {}
        perf = research.get("performance") or {}
        disc = research.get("disclosure_study") or {}
        paper = snapshot.get("paper") or {}

        # Tab 1: Performance & Disclosure Study
        sessions = perf.get("sessions")
        selections = perf.get("selections")
        pol = perf.get("selection_policy") or snapshot.get("selection_policy") or "—"
        self._perf_total.setText(str(sessions) if sessions is not None else "—")
        self._perf_total_sub.setText(
            f"Policy: {pol} · Selections: {selections if selections is not None else '—'} · "
            f"{perf.get('status') or 'Unavailable'}"
        )

        mean_net = perf.get("mean_net_return_pct")
        uni_net = perf.get("universe_mean_net_return_pct")
        edge = _excess(mean_net, uni_net)
        self._perf_ret.setText(fmt_pct(edge, 2))
        self._perf_ret_sub.setText(
            f"Shortlist {fmt_pct(mean_net, 2)} vs Univ {fmt_pct(uni_net, 2)} · "
            f"Stressed {fmt_pct(perf.get('stressed_net_return_pct'), 2)} · 95% CI {_fmt_interval(perf.get('excess_95pct_interval'))}"
        )

        self._perf_disc.setText(fmt_pct(disc.get("mean_excess_pct"), 2))
        pairs = disc.get("pairs")
        min_pairs = disc.get("minimum_pairs")
        resolved = disc.get("resolved")
        unresolved = disc.get("unresolved")
        self._perf_disc_sub.setText(
            f"{disc.get('version') or 'disclosure-study'} · Pairs {pairs if pairs is not None else '—'}/{min_pairs if min_pairs is not None else '—'} "
            f"(resolved {resolved if resolved is not None else '—'}, unresolved {unresolved if unresolved is not None else '—'}) · "
            f"Stressed {fmt_pct(disc.get('stressed_excess_pct'), 2)}"
        )

        self._perf_basis_label.setText(
            f"Basis: {perf.get('basis') or 'Unavailable'} | Cost scenario: {perf.get('cost_scenario') or '—'}\n"
            f"Disclosure interpretation: {disc.get('interpretation') or '—'} (sessions {disc.get('sessions') if disc.get('sessions') is not None else '—'}, "
            f"coverage {disc.get('coverage') or {}}) | "
            f"Paper portfolio: {paper.get('status') or 'Unavailable'} (sessions={paper.get('sessions') if paper.get('sessions') is not None else '—'}, "
            f"trades={paper.get('trades') if paper.get('trades') is not None else '—'}, net={fmt_pct(paper.get('net_return_pct'), 2)})\n"
            f"Limitations: {perf.get('limitations') or '—'} · Research updated: {research.get('updated_at') or '—'}"
        )

        mg = research.get("maturity_gates")
        if not isinstance(mg, dict) or not isinstance(mg.get("gates"), list):
            self._maturity_summary.setText(
                "Maturity gate progress unavailable in this snapshot (older snapshot or missing saved records)."
            )
            self._maturity_table.setRowCount(0)
        else:
            anchor_txt = mg.get("anchor_session") or "unresolved"
            cal_txt = mg.get("calendar_verified_through") or "unresolved"
            self._maturity_summary.setText(
                f"Anchor session: {anchor_txt} · EGX closures verified through: {cal_txt} · "
                "Calendar projection assumes 1 mature/resolved session per Sun–Thu trading day; "
                "55 scoring components and FEATURE_VERSION=3 remain frozen."
            )
            gate_rows = [g for g in mg["gates"] if isinstance(g, dict)]
            status_map = {
                "met": "Met",
                "accumulating": "Accumulating",
                "blocked": "Blocked",
                "unresolved": "Unresolved",
            }
            self._maturity_table.setRowCount(len(gate_rows))
            for r_idx, gate in enumerate(gate_rows):
                cur = gate.get("current")
                thr = gate.get("threshold")
                if cur is None or not isinstance(thr, int) or thr <= 0:
                    prog_txt = f"— / {thr if thr is not None else '—'}"
                else:
                    pct_val = min(100.0, (float(cur) / float(thr)) * 100.0)
                    prog_txt = f"{cur}/{thr} ({pct_val:.0f}%)"
                sec_thr = gate.get("secondary_threshold")
                if sec_thr is not None:
                    sec_cur = gate.get("secondary_current")
                    sec_txt = str(sec_cur) if sec_cur is not None else "—"
                    prog_txt = f"{prog_txt} · {sec_txt}/{sec_thr} splits"

                raw_status = str(gate.get("status") or "unresolved")
                status_txt = status_map.get(raw_status, raw_status.capitalize())

                rem = gate.get("remaining_sessions")
                if rem is None:
                    rem_txt = "Unresolved"
                elif rem == 0:
                    rem_txt = "0"
                else:
                    rem_txt = f"{rem} EGX sess."

                proj_status = gate.get("projection_status")
                earliest = gate.get("earliest_unlock_date")
                if proj_status == "unlocked":
                    unlock_txt = "Unlocked"
                elif earliest:
                    star = "*" if gate.get("exceeds_verified_calendar") else ""
                    unlock_txt = f">= {earliest}{star}"
                else:
                    unlock_txt = "Unresolved"

                scope = gate.get("policy_or_scope")
                note = gate.get("projection_note")
                notes_txt = f"{scope} · {note}" if scope and note else str(scope or note or "—")

                vals = [
                    str(gate.get("label") or gate.get("id") or "—"),
                    prog_txt,
                    status_txt,
                    rem_txt,
                    unlock_txt,
                    notes_txt,
                ]
                for c_idx, txt in enumerate(vals):
                    cell = QTableWidgetItem(txt)
                    cell.setToolTip(txt)
                    self._maturity_table.setItem(r_idx, c_idx, cell)

        by_pol = perf.get("by_selection_policy") or {}
        if not by_pol and perf:
            by_pol = {str(pol): perf}
        self._policy_table.setRowCount(len(by_pol))
        for r_idx, (p_name, p_info) in enumerate(by_pol.items()):
            if not isinstance(p_info, dict):
                continue
            vals = [
                str(p_name),
                str(p_info.get("sessions")) if p_info.get("sessions") is not None else "—",
                str(p_info.get("selections")) if p_info.get("selections") is not None else "—",
                fmt_pct(p_info.get("mean_net_return_pct"), 2),
                fmt_pct(p_info.get("universe_mean_net_return_pct"), 2),
                fmt_pct(p_info.get("stressed_net_return_pct"), 2),
                _fmt_interval(p_info.get("excess_95pct_interval"), 2),
            ]
            for c_idx, txt in enumerate(vals):
                self._policy_table.setItem(r_idx, c_idx, QTableWidgetItem(txt))

        cohorts = research.get("event_cohorts") or []
        self._cohorts_table.setRowCount(len(cohorts))
        for r_idx, item in enumerate(cohorts):
            if not isinstance(item, dict):
                continue
            vals = [
                str(item.get("event_type") or item.get("cohort") or "—"),
                str(item.get("selections")) if item.get("selections") is not None else "—",
                str(item.get("sessions")) if item.get("sessions") is not None else "—",
                fmt_pct(item.get("mean_net_return_pct"), 2),
                str(item.get("status") or "—"),
            ]
            for c_idx, txt in enumerate(vals):
                self._cohorts_table.setItem(r_idx, c_idx, QTableWidgetItem(txt))

        # Tab 2: Models & Rolling Validation Gates
        validation = snapshot.get("validation") or {}
        rows_v = list(validation.items())
        self._models_table.setRowCount(len(rows_v))
        for r_idx, (horizon, info) in enumerate(rows_v):
            if not isinstance(info, dict):
                continue
            metrics = info.get("metrics") if isinstance(info.get("metrics"), dict) else {}
            p_at_5 = metrics.get("precision_at_5")
            net_exp = metrics.get("net_expectancy_pct")
            resolved_sel = metrics.get("resolved_selected")
            selected = metrics.get("selected")
            unres = metrics.get("unresolved_selected")
            sess_cov = metrics.get("session_coverage")
            exec_cov = metrics.get("execution_coverage")
            promoted = info.get("promoted")
            promoted_txt = "Yes" if promoted is True else ("No" if promoted is False else "—")
            window_txt = (
                f"{info.get('test_start') or '—'} .. {info.get('test_end') or '—'}"
                if (info.get("test_start") or info.get("test_end"))
                else f"Cutoff {info.get('data_cutoff') or '—'}"
            )
            promo_reasons = "; ".join(str(x) for x in (info.get("promotion_reasons") or []))
            reason_txt = info.get("reason") or promo_reasons or "—"
            vals = [
                str(info.get("horizon") or horizon),
                str(info.get("status") or "Unavailable"),
                promoted_txt,
                f"P@5 {_fmt_ratio_pct(p_at_5, 1)} / Exp {fmt_pct(net_exp, 2)}",
                f"{resolved_sel if resolved_sel is not None else '—'} / {selected if selected is not None else '—'} (unres {unres if unres is not None else '—'})",
                f"{_fmt_ratio_pct(sess_cov, 0)} / {_fmt_ratio_pct(exec_cov, 0)}",
                f"{window_txt} · {reason_txt}",
            ]
            for c_idx, txt in enumerate(vals):
                self._models_table.setItem(r_idx, c_idx, QTableWidgetItem(txt))
        self._models_summary.setText(
            f"Active incumbent: {snapshot.get('model_status') or 'Technical scoring'} · "
            f"Validation horizons loaded: {len(rows_v)} · Plan policies: {snapshot.get('plan_versions') or {}}"
        )

        # Tab 3: Indicator Study, Adaptive Levels & Shadow Experiments
        ind = research.get("indicator_study") or {}
        if ind:
            ind_status = ind.get("status") or "unavailable"
            mature = ind.get("mature_sessions")
            elig = ind.get("eligible_sessions")
            min_s = ind.get("minimum_mature_sessions")
            self._indicator_summary.setText(
                f"Indicator Study ({ind.get('version') or 'indicator-study-v1'}): status={ind_status} · "
                f"active policy={ind.get('active_policy') or '—'} · selection cohort={ind.get('active_selection_policy') or '—'} · "
                f"mature/eligible sessions={mature if mature is not None else '—'}/{elig if elig is not None else '—'} "
                f"(gate >= {min_s if min_s is not None else '—'}) · adopted_change={ind.get('adopted_change')}\n"
                f"Basis: {ind.get('basis') or '—'} · Reason: {ind.get('reason') or 'Offline shadow comparison'}"
            )
            ind_rows: list[list[str]] = []
            by_sel = ind.get("by_selection_policy") or {}
            if not by_sel and isinstance(ind.get("policies"), dict):
                by_sel = {str(ind.get("active_selection_policy") or "default"): ind}
            for cohort_name, cohort_info in by_sel.items():
                if not isinstance(cohort_info, dict):
                    continue
                c_mature = cohort_info.get("mature_sessions")
                c_elig = cohort_info.get("eligible_sessions")
                c_min = cohort_info.get("minimum_mature_sessions")
                policies = cohort_info.get("policies") or {}
                for pol_name, p_info in policies.items():
                    if not isinstance(p_info, dict):
                        continue
                    sess_str = (
                        f"{p_info.get('complete_sessions') if p_info.get('complete_sessions') is not None else c_mature}/"
                        f"{p_info.get('sessions') if p_info.get('sessions') is not None else c_elig} (gate {c_min if c_min is not None else '—'})"
                    )
                    ind_rows.append([
                        f"{cohort_name} · {pol_name}",
                        str(p_info.get("provenance") or "—"),
                        sess_str,
                        _fmt_ratio_pct(p_info.get("precision_at_5"), 1),
                        fmt_pct(p_info.get("mean_net_return_pct"), 2),
                        fmt_pct(p_info.get("excess_vs_universe_pct"), 2),
                        f"{_fmt_interval(p_info.get('excess_95pct_interval'), 2)} · adopted={p_info.get('adopted')}",
                    ])
            self._indicator_table.setRowCount(len(ind_rows))
            for r_idx, vals in enumerate(ind_rows):
                for c_idx, txt in enumerate(vals):
                    self._indicator_table.setItem(r_idx, c_idx, QTableWidgetItem(txt))
        else:
            self._indicator_summary.setText(
                "Indicator study results unavailable in this snapshot (awaiting weekly run or snapshot sync)."
            )
            self._indicator_table.setRowCount(0)

        adaptive = research.get("adaptive_levels") or {}
        horizons = adaptive.get("horizons") or []
        if adaptive:
            self._adaptive_summary.setText(
                f"Adaptive Levels Shadow Study ({adaptive.get('version') or '—'}): {len(horizons)} horizon(s) tracked (shadow only)."
            )
            self._adaptive_table.setRowCount(len(horizons))
            for r_idx, h in enumerate(horizons):
                if not isinstance(h, dict):
                    continue
                base = h.get("baseline") or {}
                adap = h.get("adaptive") or {}
                vals = [
                    f"{h.get('horizon')} session(s)" if h.get("horizon") is not None else "—",
                    f"{h.get('recorded_sessions') if h.get('recorded_sessions') is not None else '—'} / "
                    f"{h.get('paired_sessions') if h.get('paired_sessions') is not None else '—'}",
                    str(h.get("awaiting_resolution")) if h.get("awaiting_resolution") is not None else "—",
                    f"{fmt_pct(base.get('mean_candidate_pct'), 2)} (elig {base.get('eligible', '—')}, fill {base.get('filled', '—')})",
                    f"{fmt_pct(adap.get('mean_candidate_pct'), 2)} (elig {adap.get('eligible', '—')}, fill {adap.get('filled', '—')})",
                    f"{h.get('promotion') or 'shadow only'} · CI {_fmt_interval(h.get('paired_excess_95pct_interval'), 2)}",
                ]
                for c_idx, txt in enumerate(vals):
                    self._adaptive_table.setItem(r_idx, c_idx, QTableWidgetItem(txt))
        else:
            self._adaptive_summary.setText("Adaptive level shadow study unavailable in current snapshot.")
            self._adaptive_table.setRowCount(0)

        shadows = research.get("shadow_experiments") or []
        self._shadow_table.setRowCount(len(shadows))
        for r_idx, exp in enumerate(shadows):
            if not isinstance(exp, dict):
                continue
            coll = exp.get("collected_sessions")
            res = exp.get("resolved_sessions")
            res_obj = exp.get("result")
            res_txt = str(res_obj) if res_obj is not None else (exp.get("summary") or exp.get("notes") or "Pending resolution")
            vals = [
                str(exp.get("name") or exp.get("id") or "Experiment"),
                str(exp.get("status") or "shadow"),
                f"{coll if coll is not None else '—'} / {res if res is not None else '—'}",
                str(exp.get("decision_at") or "—"),
                res_txt,
            ]
            for c_idx, txt in enumerate(vals):
                self._shadow_table.setItem(r_idx, c_idx, QTableWidgetItem(txt))
