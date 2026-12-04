"""Prediction history table model, filter proxy, and formula-safe CSV/JSON exports."""

from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt

from praecursor.desktop.models.candidates import (
    SORT_ROLE,
    SYMBOL_ROLE,
    fmt_pct,
    fmt_price,
    price_decimals,
)

IDENTITY_ROLE = Qt.ItemDataRole.UserRole + 12
_PLAIN_SIGNED_NUM = re.compile(r"^[+-]\d+(?:\.\d+)?$")

_TARGET_TOUCH_LABELS = {
    "hit": "Target touched",
    "miss": "Target not touched",
    "pending": "Pending",
    "unverified": "Unresolved evidence",
}

_TRADE_CATEGORY_LABELS = {
    "profitable": "Profitable scenario",
    "loss": "Losing scenario",
    "breakeven": "Breakeven",
    "not_filled": "Unfilled",
    "unfilled": "Unfilled",
    "ambiguous": "Ambiguous",
    "ineligible": "Ineligible",
    "unresolved": "Unresolved",
    "unknown": "Unknown",
}


def target_touch_label(status: Any) -> str:
    key = str(status or "").strip().lower()
    if key in _TARGET_TOUCH_LABELS:
        return _TARGET_TOUCH_LABELS[key]
    return key.capitalize() if key else "—"


def trade_category_label(category: Any) -> str:
    key = str(category or "").strip().lower()
    if key in _TRADE_CATEGORY_LABELS:
        return _TRADE_CATEGORY_LABELS[key]
    return key.replace("_", " ").capitalize() if key else "—"


def history_row_identity(row: dict[str, Any] | None) -> tuple[Any, str, str, str] | None:
    """Stable unique identity for a saved historical prediction."""
    if not isinstance(row, dict):
        return None
    sym = str(row.get("symbol") or "")
    target_sess = str(row.get("session") or "")
    if not sym and not target_sess:
        return None
    return (
        row.get("run_id"),
        target_sess,
        sym,
        str(row.get("horizon") or "next_day"),
    )


def normalize_history_row(row: dict[str, Any]) -> dict[str, Any]:
    """Single explicit mapping from engine prediction_history schema to desktop view/export fields."""
    horizon = str(row.get("horizon") or "next_day")
    return {
        "run_id": row.get("run_id"),
        "feature_session": row.get("feature_session"),
        "target_session": row.get("session"),
        "resolved_session": row.get("resolved_session"),
        "session_confirmed": row.get("session_confirmed"),
        "published_at": row.get("published_at"),
        "candidate_rank": row.get("candidate_rank"),
        "symbol": row.get("symbol"),
        "company": row.get("company"),
        "horizon": horizon,
        "quote_currency": row.get("quote_currency"),
        "plan_version": row.get("plan_version"),
        "selection_policy": row.get("selection_policy"),
        "reference": row.get("reference"),
        "target": row.get("target"),
        "stop": row.get("stop"),
        "actual_high": row.get("actual_high"),
        "actual_close": row.get("actual_close"),
        "close_change_pct": row.get("close_change_pct"),
        "net_return_pct": row.get("net_return_pct"),
        "status": row.get("status"),
        "target_touch_label": target_touch_label(row.get("status")),
        "trade_category": row.get("trade_category"),
        "trade_category_label": trade_category_label(row.get("trade_category")),
        "outcome_status": row.get("outcome_status"),
    }


def escape_csv_cell(value: Any) -> str:
    """Neutralize CSV spreadsheet formula injection while keeping numeric negatives plain."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value) if math.isfinite(float(value)) else ""
    text = str(value)
    stripped = text.lstrip(" ")
    if text and (text[0] in ("=", "+", "-", "@", "\t", "\r") or (stripped and stripped[0] in ("=", "+", "-", "@"))):
        if _PLAIN_SIGNED_NUM.fullmatch(text):
            return text
        return "'" + text
    return text


def export_history_csv(rows: list[dict[str, Any]], path: Path) -> None:
    """Export filtered prediction history rows to a formula-safe UTF-8 CSV file."""
    columns = (
        "run_id",
        "feature_session",
        "target_session",
        "resolved_session",
        "candidate_rank",
        "symbol",
        "company",
        "horizon",
        "quote_currency",
        "plan_version",
        "selection_policy",
        "reference",
        "target",
        "stop",
        "actual_high",
        "actual_close",
        "close_change_pct",
        "net_return_pct",
        "status",
        "target_touch_label",
        "trade_category",
        "trade_category_label",
        "outcome_status",
        "session_confirmed",
        "published_at",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for row in rows:
            norm = normalize_history_row(row)
            writer.writerow([escape_csv_cell(norm.get(col)) for col in columns])


def export_history_json(rows: list[dict[str, Any]], path: Path) -> None:
    """Export filtered prediction history rows cleanly to JSON with normalized engine metadata."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [normalize_history_row(r) for r in rows]
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


class HistoryTableModel(QAbstractTableModel):
    """Frozen prediction history table compared against verified outcomes."""

    HEADERS = (
        "Target Session",
        "Decision",
        "Rank",
        "Symbol",
        "Horizon",
        "Reference",
        "Target",
        "Stop",
        "Actual High",
        "Actual Close",
        "Close Δ%",
        "Net Paper %",
        "Target Touch",
        "Trade Category",
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []

    def set_rows(self, rows: list[dict[str, Any]]) -> None:
        self.beginResetModel()
        self._rows = list(rows or [])
        self.endResetModel()

    def row_at(self, row: int) -> dict[str, Any] | None:
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            if 0 <= section < len(self.HEADERS):
                return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        col = index.column()
        currency = row.get("quote_currency")
        dp = price_decimals(row.get("reference"))

        if role == SYMBOL_ROLE:
            return str(row.get("symbol") or "")
        if role == IDENTITY_ROLE:
            return history_row_identity(row)

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col in (2, 5, 6, 7, 8, 9, 10, 11):
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        if role == SORT_ROLE:
            if col == 0:
                return str(row.get("session") or "")
            if col == 1:
                return str(row.get("feature_session") or "")
            if col == 2:
                rank = row.get("candidate_rank")
                return float(rank) if isinstance(rank, int) else 999999.0
            if col == 3:
                return str(row.get("symbol") or "")
            if col == 4:
                return str(row.get("horizon") or "next_day")
            if col == 12:
                return target_touch_label(row.get("status"))
            if col == 13:
                return trade_category_label(row.get("trade_category"))
            keys = {
                5: "reference",
                6: "target",
                7: "stop",
                8: "actual_high",
                9: "actual_close",
                10: "close_change_pct",
                11: "net_return_pct",
            }
            val = row.get(keys.get(col, ""))
            return (
                float(val)
                if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))
                else float("-inf")
            )

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return str(row.get("session") or "—")
            if col == 1:
                return str(row.get("feature_session") or "—")
            if col == 2:
                rank = row.get("candidate_rank")
                return f"#{rank}" if rank is not None else "—"
            if col == 3:
                return str(row.get("symbol") or "—")
            if col == 4:
                return "Next session" if (row.get("horizon") or "next_day") == "next_day" else str(row.get("horizon"))
            if col == 5:
                return fmt_price(row.get("reference"), currency, decimals=dp)
            if col == 6:
                return fmt_price(row.get("target"), currency, decimals=dp)
            if col == 7:
                return fmt_price(row.get("stop"), currency, decimals=dp)
            if col == 8:
                return fmt_price(row.get("actual_high"), currency, decimals=dp)
            if col == 9:
                return fmt_price(row.get("actual_close"), currency, decimals=dp)
            if col == 10:
                return fmt_pct(row.get("close_change_pct"), 2, signed=True)
            if col == 11:
                return fmt_pct(row.get("net_return_pct"), 2, signed=True)
            if col == 12:
                return target_touch_label(row.get("status"))
            if col == 13:
                return trade_category_label(row.get("trade_category"))
        return None


class HistoryFilterProxyModel(QSortFilterProxyModel):
    """Filter frozen history rows by symbol/text, outcome status, and rank."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._query = ""
        self._status = "all"
        self.setSortRole(SORT_ROLE)

    def set_search(self, text: str) -> None:
        if hasattr(self, "beginFilterChange"):
            self.beginFilterChange()
            self._query = (text or "").strip().lower()
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:
            self._query = (text or "").strip().lower()
            self.invalidateFilter()

    def set_status(self, status: str) -> None:
        if hasattr(self, "beginFilterChange"):
            self.beginFilterChange()
            self._status = status or "all"
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:
            self._status = status or "all"
            self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model = self.sourceModel()
        if not isinstance(model, HistoryTableModel):
            return True
        row = model.row_at(source_row)
        if not row:
            return False
        if self._status != "all" and str(row.get("status") or "").lower() != self._status:
            return False
        if self._query:
            hay = (
                f"{row.get('symbol', '')} {row.get('company', '')} "
                f"{row.get('session', '')} {row.get('feature_session', '')} "
                f"{row.get('horizon', '')} {row.get('trade_category', '')}"
            ).lower()
            if self._query not in hay:
                return False
        return True
