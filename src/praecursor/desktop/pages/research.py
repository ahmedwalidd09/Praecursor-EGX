"""Research workspace: Performance, Models, and Experiments (active vs shadow separation)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.models.candidates import fmt_num
from praecursor.desktop.widgets.state_panel import build_metric_card


class ResearchPage(QWidget):
    """Multi-tab research inspection without mixing active scoring and experimental studies."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        self.tabs = QTabWidget()
        self.tabs.setAccessibleName("Research sections")
        root.addWidget(self.tabs, 1)

        # Tab 1: Performance & Paired Attribution
        perf_tab = QWidget()
        perf_layout = QVBoxLayout(perf_tab)
        perf_layout.setContentsMargins(8, 12, 8, 8)
        perf_layout.setSpacing(12)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        c1, self._perf_total, self._perf_total_sub = build_metric_card("Paired Evaluation", "—", "Sessions checked")
        c2, self._perf_ret, self._perf_ret_sub = build_metric_card("Mean Shortlist Edge", "—", "Excess vs baseline")
        c3, self._perf_disc, self._perf_disc_sub = build_metric_card("Disclosure Cohort Lift", "—", "Event study attribution")
        for card in (c1, c2, c3):
            kpi_row.addWidget(card, 1)
        perf_layout.addLayout(kpi_row)

        self._cohorts_table = QTableWidget(0, 4)
        self._cohorts_table.setHorizontalHeaderLabels(["Event / Cohort", "Sample Count", "Mean Return", "Hit Rate"])
        self._cohorts_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._cohorts_table.verticalHeader().setVisible(False)
        self._cohorts_table.setAccessibleName("Event cohorts performance table")
        perf_layout.addWidget(self._cohorts_table, 1)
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

        self._models_table = QTableWidget(0, 6)
        self._models_table.setHorizontalHeaderLabels(
            ["Horizon", "Model Version", "Gate Decision", "AUC / Precision", "Samples", "Calibration"]
        )
        self._models_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._models_table.verticalHeader().setVisible(False)
        self._models_table.setAccessibleName("Model validation gates table")
        models_layout.addWidget(self._models_table, 1)
        self.tabs.addTab(models_tab, "Models")

        # Tab 3: Experiments & Indicator Study (clearly separated from Active Production)
        exp_tab = QWidget()
        exp_scroll = QScrollArea()
        exp_scroll.setWidgetResizable(True)
        exp_scroll.setFrameShape(QFrame.Shape.NoFrame)
        exp_wrap = QWidget()
        exp_layout = QVBoxLayout(exp_wrap)
        exp_layout.setContentsMargins(8, 12, 8, 8)
        exp_layout.setSpacing(12)

        banner = QFrame()
        banner.setProperty("card", True)
        b_layout = QVBoxLayout(banner)
        b_layout.setContentsMargins(14, 10, 14, 10)
        b_title = QLabel("Experimental Shadow Zone — Does Not Alter Active Production Scoring")
        b_title.setProperty("role", "sectionTitle")
        b_desc = QLabel(
            "All metrics below reflect shadow studies (`indicator-study-v1`, adaptive level experiments, "
            "and paper alternatives) evaluated offline. Active Top-5 shortlist rankings remain isolated."
        )
        b_desc.setProperty("role", "secondary")
        b_desc.setWordWrap(True)
        b_layout.addWidget(b_title)
        b_layout.addWidget(b_desc)
        exp_layout.addWidget(banner)

        self._indicator_summary = QLabel("Indicator study metadata not present in current snapshot.")
        self._indicator_summary.setProperty("role", "secondary")
        self._indicator_summary.setWordWrap(True)
        exp_layout.addWidget(self._indicator_summary)

        self._indicator_table = QTableWidget(0, 5)
        self._indicator_table.setHorizontalHeaderLabels(
            ["Indicator Component", "Sample Pairs", "Excess Return", "CI Lower / Upper", "Status"]
        )
        self._indicator_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._indicator_table.verticalHeader().setVisible(False)
        self._indicator_table.setMinimumHeight(210)
        self._indicator_table.setAccessibleName("Indicator study experimental evaluation table")
        exp_layout.addWidget(self._indicator_table)

        self._shadow_table = QTableWidget(0, 4)
        self._shadow_table.setHorizontalHeaderLabels(["Shadow Experiment", "Status", "Key Metric", "Notes"])
        self._shadow_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._shadow_table.verticalHeader().setVisible(False)
        self._shadow_table.setMinimumHeight(160)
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

        self._perf_total.setText(str(perf.get("evaluated_sessions") or perf.get("sessions") or "—"))
        self._perf_total_sub.setText(f"Research updated: {research.get('updated_at') or '—'}")
        edge = perf.get("shortlist_excess_return_pct") or perf.get("mean_excess_return_pct")
        self._perf_ret.setText(fmt_num(edge, 2, "%"))
        self._perf_ret_sub.setText(f"Win rate: {fmt_num(perf.get('win_rate'), 2)}")
        self._perf_disc.setText(fmt_num(disc.get("mean_excess_return_pct") or disc.get("lift"), 2, "%"))
        self._perf_disc_sub.setText(f"Events studied: {disc.get('total_events', '—')}")

        cohorts = research.get("event_cohorts") or []
        self._cohorts_table.setRowCount(len(cohorts))
        for r_idx, item in enumerate(cohorts):
            vals = [
                str(item.get("cohort") or item.get("name") or item.get("event_type") or "—"),
                str(item.get("count") or item.get("n") or "—"),
                fmt_num(item.get("mean_return_pct") or item.get("mean_return"), 2, "%"),
                fmt_num(item.get("hit_rate"), 2),
            ]
            for c_idx, txt in enumerate(vals):
                self._cohorts_table.setItem(r_idx, c_idx, QTableWidgetItem(txt))

        validation = snapshot.get("validation") or {}
        rows_v = list(validation.items())
        self._models_table.setRowCount(len(rows_v))
        for r_idx, (horizon, info) in enumerate(rows_v):
            if not isinstance(info, dict):
                continue
            metrics = info.get("metrics") or {}
            auc = metrics.get("roc_auc") or metrics.get("auc") or info.get("auc")
            prec = metrics.get("precision_at_5") or metrics.get("precision")
            vals = [
                str(horizon),
                str(info.get("model_version") or info.get("version") or "—"),
                str(info.get("decision") or info.get("status") or "—"),
                f"AUC {fmt_num(auc, 3)} / P@5 {fmt_num(prec, 2)}",
                str(info.get("n_samples") or metrics.get("samples") or "—"),
                str(info.get("calibration_method") or info.get("calibration") or "isotonic"),
            ]
            for c_idx, txt in enumerate(vals):
                self._models_table.setItem(r_idx, c_idx, QTableWidgetItem(txt))
        self._models_summary.setText(
            f"Active validation bundle: {len(rows_v)} horizon(s) loaded · Plan policies: {snapshot.get('plan_versions') or {}}"
        )

        ind = research.get("indicator_study") or {}
        if ind:
            ind_status = ind.get("status") or "evaluated"
            self._indicator_summary.setText(
                f"Indicator Study ({ind.get('study_version', 'indicator-study-v1')}): status={ind_status} · "
                f"sessions={ind.get('session_count', '—')} · minimum threshold={ind.get('min_sessions', '—')} · "
                f"note={ind.get('reason') or ind.get('note') or 'Offline study only'}"
            )
            comps = ind.get("components") or ind.get("results") or []
            if isinstance(comps, dict):
                comps = [{"component": k, **(v if isinstance(v, dict) else {"value": v})} for k, v in comps.items()]
            self._indicator_table.setRowCount(len(comps))
            for r_idx, comp in enumerate(comps):
                if not isinstance(comp, dict):
                    continue
                vals = [
                    str(comp.get("component") or comp.get("name") or "—"),
                    str(comp.get("samples") or comp.get("sessions") or comp.get("n") or "—"),
                    fmt_num(comp.get("excess_return_pct") or comp.get("mean_excess_return"), 3),
                    f"[{fmt_num(comp.get('ci_low'), 3)}, {fmt_num(comp.get('ci_high'), 3)}]",
                    str(comp.get("status") or ind_status),
                ]
                for c_idx, txt in enumerate(vals):
                    self._indicator_table.setItem(r_idx, c_idx, QTableWidgetItem(txt))
        else:
            self._indicator_summary.setText(
                "Indicator study results not yet published in this snapshot (awaiting weekly run or sufficient history)."
            )
            self._indicator_table.setRowCount(0)

        shadows = research.get("shadow_experiments") or []
        self._shadow_table.setRowCount(len(shadows))
        for r_idx, exp in enumerate(shadows):
            if not isinstance(exp, dict):
                continue
            vals = [
                str(exp.get("name") or exp.get("id") or "Experiment"),
                str(exp.get("status") or "shadow"),
                fmt_num(exp.get("metric") or exp.get("delta"), 3),
                str(exp.get("summary") or exp.get("notes") or "—"),
            ]
            for c_idx, txt in enumerate(vals):
                self._shadow_table.setItem(r_idx, c_idx, QTableWidgetItem(txt))
