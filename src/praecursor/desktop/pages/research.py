"""Research workspace: Sample 3 FUI Performance, Maturity Gates, Models, and Shadow Experiments."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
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

from praecursor.desktop.models.candidates import fmt_pct
from praecursor.desktop.services.settings import DesktopSettings
from praecursor.desktop.theme import COLORS, mono_font
from praecursor.desktop.widgets.fui_primitives import (
    ChamferedFrame,
    HazardBadge,
    LBracketSelectionDelegate,
    RadialArcGauge,
    SegmentedBar,
)
from praecursor.desktop.widgets.fui_wireframe import Wireframe3DWidget
from praecursor.desktop.widgets.source_badge import SourceBadge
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


def _style_research_table(table: QTableWidget) -> None:
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    table.verticalHeader().setVisible(False)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setItemDelegate(LBracketSelectionDelegate(parent=table))
    table.setMinimumWidth(0)


class ResearchPage(QWidget):
    """Multi-tab tactical monochrome research inspection (active vs shadow cohorts strictly separated)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._reduced_motion = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        self.tabs = QTabWidget()
        self.tabs.setAccessibleName("Research sections")
        root.addWidget(self.tabs, 1)

        # ------------------------------------------------------------------
        # Tab 1: Performance, Evidence Terrain, Maturity Gates & Cohorts
        # ------------------------------------------------------------------
        perf_tab = QWidget()
        perf_scroll = QScrollArea()
        perf_scroll.setWidgetResizable(True)
        perf_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        perf_scroll.setFrameShape(QFrame.Shape.NoFrame)
        perf_wrap = QWidget()
        perf_wrap.setMinimumWidth(0)
        perf_layout = QVBoxLayout(perf_wrap)
        perf_layout.setContentsMargins(6, 10, 10, 8)
        perf_layout.setSpacing(10)

        hero_row = QHBoxLayout()
        hero_row.setSpacing(10)

        left_col = QVBoxLayout()
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(8)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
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
        left_col.addLayout(kpi_row)

        basis_frame = ChamferedFrame(
            "EVALUATION_BASIS // PAPER & DISCLOSURE",
            chamfer=8,
            header_strip=True,
            hazard_stripes=False,
            header_height=24,
            fill_color=COLORS["surface"],
        )
        basis_frame.setMinimumWidth(0)
        basis_l = QVBoxLayout(basis_frame)
        basis_l.setContentsMargins(0, 0, 0, 0)
        self._perf_basis_label = QLabel("Research performance waiting for snapshot...")
        self._perf_basis_label.setProperty("role", "secondary")
        self._perf_basis_label.setWordWrap(True)
        self._perf_basis_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        basis_l.addWidget(self._perf_basis_label)
        left_col.addWidget(basis_frame, 1)
        hero_row.addLayout(left_col, 3)

        terrain_frame = ChamferedFrame(
            "EVIDENCE_TERRAIN // SCORE SURFACE",
            chamfer=10,
            header_strip=True,
            hazard_stripes=True,
            corner_brackets=True,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        terrain_frame.setMinimumWidth(0)
        terrain_l = QVBoxLayout(terrain_frame)
        terrain_l.setContentsMargins(0, 0, 0, 0)
        terrain_l.setSpacing(6)
        self.terrain_mesh = Wireframe3DWidget("terrain_mesh", reduced_motion=False)
        self.terrain_mesh.setMinimumSize(140, 120)
        self.terrain_mesh.setMaximumHeight(195)
        self.terrain_mesh.setAccessibleName("3D research evidence terrain mesh")
        terrain_l.addWidget(self.terrain_mesh, 1)

        self._terrain_caption = QLabel("EVIDENCE SURFACE // AWAITING SNAPSHOT")
        self._terrain_caption.setFont(mono_font(10))
        self._terrain_caption.setStyleSheet(f"color: {COLORS['text_muted']}; background: transparent;")
        self._terrain_caption.setWordWrap(True)
        self._terrain_caption.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        terrain_l.addWidget(self._terrain_caption)
        hero_row.addWidget(terrain_frame, 2)
        perf_layout.addLayout(hero_row)

        # Maturity Gate Progress Card (40 / 60 / 140 visual cards + full 5-row table)
        mg_card = ChamferedFrame(
            "MATURITY_GATES // 40 / 60 / 140",
            chamfer=10,
            header_strip=True,
            hazard_stripes=True,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        mg_card.setMinimumWidth(0)
        mg_layout = QVBoxLayout(mg_card)
        mg_layout.setContentsMargins(0, 0, 0, 0)
        mg_layout.setSpacing(8)

        self._maturity_summary = QLabel("Maturity gate progress waiting for snapshot...")
        self._maturity_summary.setProperty("role", "secondary")
        self._maturity_summary.setWordWrap(True)
        self._maturity_summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        mg_layout.addWidget(self._maturity_summary)

        tier_row = QHBoxLayout()
        tier_row.setSpacing(8)
        self._gate_cards: dict[str, ChamferedFrame] = {}
        self._gate_gauges: dict[str, RadialArcGauge] = {}
        self._gate_bars: dict[str, SegmentedBar] = {}
        self._gate_status_labels: dict[str, QLabel] = {}
        for tier_key, tier_title, tier_cap in (
            ("holdout_40", "40_SESS // HOLDOUT", "GATE 40"),
            ("prospective_60", "60_SESS // PROSPECTIVE", "GATE 60"),
            ("ml_140", "140_SESS // ML PROMOTION", "GATE 140"),
        ):
            g_card = ChamferedFrame(
                tier_title,
                chamfer=8,
                header_strip=True,
                hazard_stripes=False,
                header_height=22,
                fill_color=COLORS["surface_raised"],
            )
            g_card.setMinimumWidth(0)
            g_l = QVBoxLayout(g_card)
            g_l.setContentsMargins(0, 0, 0, 0)
            g_l.setSpacing(6)

            gauge = RadialArcGauge(
                0.0,
                minimum=0.0,
                maximum=100.0,
                span_degrees=200.0,
                unit_suffix="%",
                caption=tier_cap,
                readout_text="—",
                reduced_motion=False,
            )
            gauge.setMinimumSize(88, 76)
            gauge.setMaximumHeight(104)
            g_l.addWidget(gauge)

            bar = SegmentedBar(segments=16, value=0.0, minimum=0.0, maximum=100.0, reduced_motion=False, show_frame=True)
            bar.setMinimumWidth(0)
            g_l.addWidget(bar)

            st_lbl = QLabel("Awaiting snapshot")
            st_lbl.setFont(mono_font(10))
            st_lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; background: transparent;")
            st_lbl.setWordWrap(True)
            st_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            g_l.addWidget(st_lbl)

            self._gate_cards[tier_key] = g_card
            self._gate_gauges[tier_key] = gauge
            self._gate_bars[tier_key] = bar
            self._gate_status_labels[tier_key] = st_lbl
            tier_row.addWidget(g_card, 1)
        mg_layout.addLayout(tier_row)

        self._maturity_table = QTableWidget(0, 6)
        self._maturity_table.setHorizontalHeaderLabels(
            ["Gate", "Progress", "Status", "Remaining", "Earliest Unlock", "Scope / Notes"]
        )
        _style_research_table(self._maturity_table)
        self._maturity_table.setMinimumHeight(185)
        self._maturity_table.setAccessibleName("Maturity gate progress table")
        mg_layout.addWidget(self._maturity_table)
        perf_layout.addWidget(mg_card)

        policy_frame = ChamferedFrame(
            "SELECTION_POLICY_COHORTS",
            chamfer=10,
            header_strip=True,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        policy_frame.setMinimumWidth(0)
        pol_l = QVBoxLayout(policy_frame)
        pol_l.setContentsMargins(0, 0, 0, 0)
        self._policy_table = QTableWidget(0, 7)
        self._policy_table.setHorizontalHeaderLabels(
            ["Selection Policy", "Sessions", "Selections", "Mean Net", "Universe Net", "Stressed Net", "95% Excess CI"]
        )
        _style_research_table(self._policy_table)
        self._policy_table.setMinimumHeight(130)
        self._policy_table.setAccessibleName("Performance by selection policy cohort table")
        pol_l.addWidget(self._policy_table)
        perf_layout.addWidget(policy_frame)

        cohorts_frame = ChamferedFrame(
            "DISCLOSURE_EVENT_COHORTS",
            chamfer=10,
            header_strip=True,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        cohorts_frame.setMinimumWidth(0)
        coh_l = QVBoxLayout(cohorts_frame)
        coh_l.setContentsMargins(0, 0, 0, 0)
        self._cohorts_table = QTableWidget(0, 5)
        self._cohorts_table.setHorizontalHeaderLabels(
            ["Disclosure Event Type", "Selections", "Sessions", "Mean Net Return", "Status"]
        )
        _style_research_table(self._cohorts_table)
        self._cohorts_table.setMinimumHeight(140)
        self._cohorts_table.setAccessibleName("Event cohorts performance table")
        coh_l.addWidget(self._cohorts_table)
        perf_layout.addWidget(cohorts_frame, 1)

        perf_scroll.setWidget(perf_wrap)
        perf_box = QVBoxLayout(perf_tab)
        perf_box.setContentsMargins(0, 0, 0, 0)
        perf_box.addWidget(perf_scroll)
        self.tabs.addTab(perf_tab, "Performance")

        # ------------------------------------------------------------------
        # Tab 2: Models & Rolling Validation Gates
        # ------------------------------------------------------------------
        models_tab = QWidget()
        models_scroll = QScrollArea()
        models_scroll.setWidgetResizable(True)
        models_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        models_scroll.setFrameShape(QFrame.Shape.NoFrame)
        models_wrap = QWidget()
        models_wrap.setMinimumWidth(0)
        models_layout = QVBoxLayout(models_wrap)
        models_layout.setContentsMargins(6, 10, 10, 8)
        models_layout.setSpacing(10)

        models_hdr = ChamferedFrame(
            "MODEL_VALIDATION // ROLLING GATES",
            chamfer=10,
            header_strip=True,
            hazard_stripes=True,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        models_hdr.setMinimumWidth(0)
        mh_l = QHBoxLayout(models_hdr)
        mh_l.setContentsMargins(0, 0, 0, 0)
        mh_l.setSpacing(10)
        self._models_summary = QLabel("Model validation status waiting for snapshot...")
        self._models_summary.setProperty("role", "secondary")
        self._models_summary.setWordWrap(True)
        self._models_summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._models_badge = SourceBadge("INCUMBENT: TECHNICAL", variant="neutral")
        mh_l.addWidget(self._models_summary, 1)
        mh_l.addWidget(self._models_badge)
        models_layout.addWidget(models_hdr)

        models_tbl_frame = ChamferedFrame(
            "HORIZON_VALIDATION_MATRIX",
            chamfer=10,
            header_strip=True,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        models_tbl_frame.setMinimumWidth(0)
        mt_l = QVBoxLayout(models_tbl_frame)
        mt_l.setContentsMargins(0, 0, 0, 0)
        self._models_table = QTableWidget(0, 7)
        self._models_table.setHorizontalHeaderLabels(
            ["Horizon", "Gate Status", "Promoted", "P@5 / Net Exp.", "Resolved / Selected", "Coverage (Sess / Exec)", "Protocol / Reason"]
        )
        _style_research_table(self._models_table)
        self._models_table.setMinimumHeight(240)
        self._models_table.setAccessibleName("Model validation gates table")
        mt_l.addWidget(self._models_table, 1)
        models_layout.addWidget(models_tbl_frame, 1)

        models_scroll.setWidget(models_wrap)
        models_box = QVBoxLayout(models_tab)
        models_box.setContentsMargins(0, 0, 0, 0)
        models_box.addWidget(models_scroll)
        self.tabs.addTab(models_tab, "Models")

        # ------------------------------------------------------------------
        # Tab 3: Experiments, Adaptive Levels & Indicator Study (Shadow Zone)
        # ------------------------------------------------------------------
        exp_tab = QWidget()
        exp_scroll = QScrollArea()
        exp_scroll.setWidgetResizable(True)
        exp_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        exp_scroll.setFrameShape(QFrame.Shape.NoFrame)
        exp_wrap = QWidget()
        exp_wrap.setMinimumWidth(0)
        exp_layout = QVBoxLayout(exp_wrap)
        exp_layout.setContentsMargins(6, 10, 10, 8)
        exp_layout.setSpacing(10)

        self.shadow_hazard_badge = HazardBadge(
            "SHADOW ZONE // ISOLATED FROM ACTIVE SCORING",
            "indicator-study-v1 · structure-excursion-shadow-1 · disclosure-event-study — TOP-5 UNCHANGED",
            show_icon=True,
        )
        self.shadow_hazard_badge.setMinimumWidth(0)
        self.shadow_hazard_badge.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        exp_layout.addWidget(self.shadow_hazard_badge)

        ind_frame = ChamferedFrame(
            "INDICATOR_STUDY // indicator-study-v1",
            chamfer=10,
            header_strip=True,
            hazard_stripes=False,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        ind_frame.setMinimumWidth(0)
        ind_l = QVBoxLayout(ind_frame)
        ind_l.setContentsMargins(0, 0, 0, 0)
        ind_l.setSpacing(8)
        self._indicator_summary = QLabel("Indicator study metadata not present in current snapshot.")
        self._indicator_summary.setProperty("role", "secondary")
        self._indicator_summary.setWordWrap(True)
        self._indicator_summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        ind_l.addWidget(self._indicator_summary)
        self._indicator_table = QTableWidget(0, 7)
        self._indicator_table.setHorizontalHeaderLabels(
            ["Cohort / Policy", "Provenance", "Sessions (Mature)", "P@5", "Mean Net", "Excess vs Univ.", "95% CI / Adopted"]
        )
        _style_research_table(self._indicator_table)
        self._indicator_table.setMinimumHeight(190)
        self._indicator_table.setAccessibleName("Indicator study evaluation table")
        ind_l.addWidget(self._indicator_table)
        exp_layout.addWidget(ind_frame)

        adap_frame = ChamferedFrame(
            "ADAPTIVE_LEVELS // structure-excursion-shadow-1",
            chamfer=10,
            header_strip=True,
            hazard_stripes=False,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        adap_frame.setMinimumWidth(0)
        adap_l = QVBoxLayout(adap_frame)
        adap_l.setContentsMargins(0, 0, 0, 0)
        adap_l.setSpacing(8)
        self._adaptive_summary = QLabel("Adaptive level shadow study metadata not present in current snapshot.")
        self._adaptive_summary.setProperty("role", "secondary")
        self._adaptive_summary.setWordWrap(True)
        self._adaptive_summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        adap_l.addWidget(self._adaptive_summary)
        self._adaptive_table = QTableWidget(0, 6)
        self._adaptive_table.setHorizontalHeaderLabels(
            ["Horizon", "Recorded / Paired", "Awaiting", "Baseline Slot %", "Adaptive Slot %", "Promotion / 95% CI"]
        )
        _style_research_table(self._adaptive_table)
        self._adaptive_table.setMinimumHeight(130)
        self._adaptive_table.setAccessibleName("Adaptive levels shadow trial table")
        adap_l.addWidget(self._adaptive_table)
        exp_layout.addWidget(adap_frame)

        shadow_frame = ChamferedFrame(
            "REGISTERED_SHADOW_EXPERIMENTS",
            chamfer=10,
            header_strip=True,
            hazard_stripes=False,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        shadow_frame.setMinimumWidth(0)
        sh_l = QVBoxLayout(shadow_frame)
        sh_l.setContentsMargins(0, 0, 0, 0)
        self._shadow_table = QTableWidget(0, 5)
        self._shadow_table.setHorizontalHeaderLabels(
            ["Shadow Experiment", "Status", "Collected / Resolved", "Decision At", "Result / Notes"]
        )
        _style_research_table(self._shadow_table)
        self._shadow_table.setMinimumHeight(140)
        self._shadow_table.setAccessibleName("Shadow experiments table")
        sh_l.addWidget(self._shadow_table)
        exp_layout.addWidget(shadow_frame)

        exp_scroll.setWidget(exp_wrap)
        tab_box = QVBoxLayout(exp_tab)
        tab_box.setContentsMargins(0, 0, 0, 0)
        tab_box.addWidget(exp_scroll)
        self.tabs.addTab(exp_tab, "Experiments")

    def apply_settings(self, settings: DesktopSettings) -> None:
        rm = bool(settings.reduced_motion)
        self._reduced_motion = rm
        self.terrain_mesh.set_reduced_motion(rm)
        for gauge in self._gate_gauges.values():
            gauge.set_reduced_motion(rm)
        for bar in self._gate_bars.values():
            bar.set_reduced_motion(rm)

    def _update_maturity_tier_cards(self, gate_rows: list[dict[str, Any]] | None) -> list[float]:
        animate = not self._reduced_motion
        if not gate_rows:
            for key in ("holdout_40", "prospective_60", "ml_140"):
                self._gate_gauges[key].set_readout_text("—")
                self._gate_gauges[key].set_value(0.0, animate=animate)
                self._gate_bars[key].set_value(0.0, animate=animate)
                self._gate_cards[key].set_active(False)
                self._gate_status_labels[key].setText("UNAVAILABLE IN SNAPSHOT")
            return [0.25, 0.25, 0.25, 0.25]

        by_id = {str(g.get("id") or ""): g for g in gate_rows}
        weights: list[float] = []

        # 1. 40-session Holdout
        g40 = by_id.get("indicator_study_holdout") or {}
        c40, t40 = g40.get("current"), g40.get("threshold") or 40
        if isinstance(c40, (int, float)) and not isinstance(c40, bool) and isinstance(t40, int) and t40 > 0:
            pct40 = min(100.0, max(0.0, (float(c40) / float(t40)) * 100.0))
            self._gate_gauges["holdout_40"].set_readout_text(f"{int(c40)}/{t40}")
            self._gate_gauges["holdout_40"].set_value(pct40, animate=animate)
            self._gate_bars["holdout_40"].set_value(pct40, animate=animate)
            st40 = str(g40.get("status") or "accumulating").upper()
            unlock40 = "UNLOCKED" if g40.get("projection_status") == "unlocked" else (g40.get("earliest_unlock_date") or "UNRESOLVED")
            self._gate_cards["holdout_40"].set_active(st40 == "MET")
            self._gate_status_labels["holdout_40"].setText(f"{st40} · {unlock40}")
            weights.append(pct40 / 100.0)
        else:
            self._gate_gauges["holdout_40"].set_readout_text("—/40")
            self._gate_gauges["holdout_40"].set_value(0.0, animate=animate)
            self._gate_bars["holdout_40"].set_value(0.0, animate=animate)
            self._gate_cards["holdout_40"].set_active(False)
            self._gate_status_labels["holdout_40"].setText("UNRESOLVED")
            weights.append(0.15)

        # 2. 60-session Prospective Shadow Cohorts
        prospective_ids = ("filter_shadow_trials", "adaptive_levels_shadow", "disclosure_study")
        p_ratios: list[float] = []
        p_parts: list[str] = []
        for pid, short in (("filter_shadow_trials", "FLT"), ("adaptive_levels_shadow", "ADP"), ("disclosure_study", "DSC")):
            pg = by_id.get(pid) or {}
            pc, pt = pg.get("current"), pg.get("threshold") or 60
            if isinstance(pc, (int, float)) and not isinstance(pc, bool) and isinstance(pt, int) and pt > 0:
                p_ratios.append(min(1.0, max(0.0, float(pc) / float(pt))))
                p_parts.append(f"{short}:{int(pc)}/{pt}")
            else:
                p_parts.append(f"{short}:—")
        if p_ratios:
            pct60 = (sum(p_ratios) / len(p_ratios)) * 100.0
            min_cur = min(
                int(by_id[pid]["current"])
                for pid in prospective_ids
                if pid in by_id and isinstance(by_id[pid].get("current"), (int, float)) and not isinstance(by_id[pid].get("current"), bool)
            )
            self._gate_gauges["prospective_60"].set_readout_text(f"{min_cur}/60")
            self._gate_gauges["prospective_60"].set_value(pct60, animate=animate)
            self._gate_bars["prospective_60"].set_value(pct60, animate=animate)
            all_met = len(p_ratios) == len(prospective_ids) and all(r >= 1.0 for r in p_ratios)
            self._gate_cards["prospective_60"].set_active(all_met)
            self._gate_status_labels["prospective_60"].setText(" · ".join(p_parts))
            weights.append(pct60 / 100.0)
        else:
            self._gate_gauges["prospective_60"].set_readout_text("—/60")
            self._gate_gauges["prospective_60"].set_value(0.0, animate=animate)
            self._gate_bars["prospective_60"].set_value(0.0, animate=animate)
            self._gate_cards["prospective_60"].set_active(False)
            self._gate_status_labels["prospective_60"].setText("UNRESOLVED")
            weights.append(0.15)

        # 3. 140-session + 3 splits ML Challenger Promotion
        g140 = by_id.get("ml_challenger_promotion") or {}
        c140, t140 = g140.get("current"), g140.get("threshold") or 140
        sc140, st140_req = g140.get("secondary_current"), g140.get("secondary_threshold") or 3
        splits_txt = f"{sc140 if sc140 is not None else '—'}/{st140_req} SPLITS"
        if isinstance(c140, (int, float)) and not isinstance(c140, bool) and isinstance(t140, int) and t140 > 0:
            pct140 = min(100.0, max(0.0, (float(c140) / float(t140)) * 100.0))
            self._gate_gauges["ml_140"].set_readout_text(f"{int(c140)}/{t140}")
            self._gate_gauges["ml_140"].set_value(pct140, animate=animate)
            self._gate_bars["ml_140"].set_value(pct140, animate=animate)
            st140 = str(g140.get("status") or "accumulating").upper()
            self._gate_cards["ml_140"].set_active(st140 == "MET")
            self._gate_status_labels["ml_140"].setText(f"{st140} · {splits_txt}")
            weights.append(pct140 / 100.0)
        else:
            self._gate_gauges["ml_140"].set_readout_text("—/140")
            self._gate_gauges["ml_140"].set_value(0.0, animate=animate)
            self._gate_bars["ml_140"].set_value(0.0, animate=animate)
            self._gate_cards["ml_140"].set_active(False)
            self._gate_status_labels["ml_140"].setText(f"UNRESOLVED · {splits_txt}")
            weights.append(0.15)

        return weights + [sum(weights) / max(1, len(weights))]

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
            terrain_weights = self._update_maturity_tier_cards(None)
            self.terrain_mesh.set_terrain_profile(terrain_weights, volatility=0.35)
            self._terrain_caption.setText("EVIDENCE SURFACE // MATURITY GATES UNAVAILABLE")
        else:
            anchor_txt = mg.get("anchor_session") or "unresolved"
            cal_txt = mg.get("calendar_verified_through") or "unresolved"
            self._maturity_summary.setText(
                f"Anchor session: {anchor_txt} · EGX closures verified through: {cal_txt} · "
                "Calendar projection assumes 1 mature/resolved session per Sun–Thu trading day; "
                "55 scoring components and FEATURE_VERSION=3 remain frozen."
            )
            gate_rows = [g for g in mg["gates"] if isinstance(g, dict)]
            terrain_weights = self._update_maturity_tier_cards(gate_rows)
            unresolved_cnt = sum(1 for g in gate_rows if str(g.get("status") or "").lower() == "unresolved")
            vol = min(1.0, 0.25 + 0.18 * unresolved_cnt)
            self.terrain_mesh.set_terrain_profile(terrain_weights, volatility=vol)
            self._terrain_caption.setText(
                f"ANCHOR {anchor_txt} · GATES {len(gate_rows)} · POLICY {pol}"
            )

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
        any_promoted = False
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
            if promoted is True:
                any_promoted = True
            promoted_txt = "Yes" if promoted is True else ("No" if promoted is False else "—")
            window_txt = (
                f"{info.get('test_start') or '—'} .. {info.get('test_end') or '—'}"
                if (info.get("test_start") or info.get('test_end'))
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
        self._models_badge.set_badge(
            "CHALLENGER PROMOTED" if any_promoted else "INCUMBENT: TECHNICAL",
            variant="silver" if any_promoted else "neutral",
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
