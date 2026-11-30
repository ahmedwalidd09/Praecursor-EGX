"""Prediction history table model, filter proxy, and formula-safe CSV/JSON exports."""

from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt

from praecursor.desktop.models.candidates import SORT_ROLE, SYMBOL_ROLE, fmt_num

_PLAIN_SIGNED_NUM = re.compile(r"^[+-]\d+(?:\.\d+)?$")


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
        "session",
        "target_session",
        "candidate_rank",
        "symbol",
        "status",
        "horizon",
        "entry_price",
        "target_price",
        "stop_loss_price",
        "actual_close",
        "actual_high",
        "actual_low",
        "return_pct",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([escape_csv_cell(row.get(col)) for col in columns])


def export_history_json(rows: list[dict[str, Any]], path: Path) -> None:
    """Export filtered prediction history rows cleanly to JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")


class HistoryTableModel(QAbstractTableModel):
    """Frozen prediction history table compared against verified outcomes."""

    HEADERS = (
        "Session",
        "Rank",
        "Symbol",
        "Status",
        "Horizon",
        "Entry",
        "Target",
        "Stop",
        "Actual Close",
        "Actual High",
        "Return",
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

        if role == SYMBOL_ROLE:
            return str(row.get("symbol") or "")

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col in (1, 5, 6, 7, 8, 9, 10):
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        if role == SORT_ROLE:
            if col == 0:
                return str(row.get("session") or "")
            if col == 1:
                rank = row.get("candidate_rank")
                return float(rank) if isinstance(rank, int) else 999999.0
            if col == 2:
                return str(row.get("symbol") or "")
            if col == 3:
                return str(row.get("status") or "")
            if col == 4:
                return str(row.get("horizon") or "")
            keys = {5: "entry_price", 6: "target_price", 7: "stop_loss_price", 8: "actual_close", 9: "actual_high", 10: "return_pct"}
            val = row.get(keys.get(col, ""))
            return float(val) if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)) else float("-inf")

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return str(row.get("session") or "—")
            if col == 1:
                rank = row.get("candidate_rank")
                return f"#{rank}" if rank is not None else "—"
            if col == 2:
                return str(row.get("symbol") or "—")
            if col == 3:
                return str(row.get("status") or "—").capitalize()
            if col == 4:
                return str(row.get("horizon") or "next_day")
            if col == 5:
                return fmt_num(row.get("entry_price"), 2)
            if col == 6:
                return fmt_num(row.get("target_price"), 2)
            if col == 7:
                return fmt_num(row.get("stop_loss_price"), 2)
            if col == 8:
                return fmt_num(row.get("actual_close"), 2)
            if col == 9:
                return fmt_num(row.get("actual_high"), 2)
            if col == 10:
                ret = row.get("return_pct")
                return fmt_num(ret, 2, "%") if ret is not None else "—"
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
            hay = f"{row.get('symbol', '')} {row.get('session', '')} {row.get('horizon', '')}".lower()
            if self._query not in hay:
                return False
        return True
