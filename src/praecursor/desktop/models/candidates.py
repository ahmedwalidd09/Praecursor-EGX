"""Qt table and filter-proxy models for the Candidates workspace."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt

SORT_ROLE = Qt.ItemDataRole.UserRole + 10
SYMBOL_ROLE = Qt.ItemDataRole.UserRole + 11


def fmt_num(value: Any, decimals: int = 2, suffix: str = "") -> str:
    """Format finite numbers cleanly, returning an em-dash for missing values."""
    if value is None or isinstance(value, bool):
        return "—"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(num):
        return "—"
    return f"{num:.{decimals}f}{suffix}"


def _num_sort_key(value: Any, fallback: float = float("-inf")) -> float:
    if value is None or isinstance(value, bool):
        return fallback
    try:
        num = float(value)
        return num if math.isfinite(num) else fallback
    except (TypeError, ValueError):
        return fallback


class CandidatesTableModel(QAbstractTableModel):
    """High-density table model over verified daily scanner signals."""

    HEADERS = (
        "Rank",
        "Symbol",
        "Company",
        "Close",
        "ND Score",
        "ND Prob",
        "Target",
        "Stop",
        "Swing",
        "Trust / Policy",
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
            if col in (0, 3, 4, 5, 6, 7, 8):
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        if role == SORT_ROLE:
            if col == 0:
                rank = row.get("candidate_rank")
                return float(rank) if isinstance(rank, int) else 999999.0
            if col == 1:
                return str(row.get("symbol") or "")
            if col == 2:
                return str(row.get("company") or "")
            if col == 3:
                return _num_sort_key(row.get("latest_close"))
            if col == 4:
                return _num_sort_key(row.get("next_day_score"))
            if col == 5:
                return _num_sort_key(row.get("next_day_probability"))
            if col == 6:
                return _num_sort_key(row.get("next_day_target"))
            if col == 7:
                return _num_sort_key(row.get("next_day_stop_loss"))
            if col == 8:
                return _num_sort_key(row.get("swing_score"))
            return str(row.get("source_status") or "")

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                rank = row.get("candidate_rank")
                return f"#{rank}" if rank is not None else "—"
            if col == 1:
                return str(row.get("symbol") or "—")
            if col == 2:
                return str(row.get("company") or "—")
            if col == 3:
                return fmt_num(row.get("latest_close"), 2)
            if col == 4:
                return fmt_num(row.get("next_day_score"), 1)
            if col == 5:
                prob = row.get("next_day_probability")
                if prob is None or isinstance(prob, bool):
                    return "—"
                try:
                    val = float(prob)
                    return f"{val * 100.0:.0f}%" if math.isfinite(val) else "—"
                except (TypeError, ValueError):
                    return "—"
            if col == 6:
                return fmt_num(row.get("next_day_target"), 2)
            if col == 7:
                return fmt_num(row.get("next_day_stop_loss"), 2)
            if col == 8:
                return fmt_num(row.get("swing_score"), 1)
            if col == 9:
                src = str(row.get("source_status") or "Verified")
                shortlist = row.get("shortlist") or {}
                excl = shortlist.get("exclusion")
                return f"{src} ({excl})" if excl else src
        return None


class CandidatesFilterProxyModel(QSortFilterProxyModel):
    """Search and bucket filter ('shortlist', 'eligible', 'all') with numeric sorting."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._query = ""
        self._bucket = "all"
        self.setSortRole(SORT_ROLE)

    def set_search(self, text: str) -> None:
        if hasattr(self, "beginFilterChange"):
            self.beginFilterChange()
            self._query = (text or "").strip().lower()
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:
            self._query = (text or "").strip().lower()
            self.invalidateFilter()

    def set_bucket(self, bucket: str) -> None:
        if bucket in ("shortlist", "eligible", "all"):
            if hasattr(self, "beginFilterChange"):
                self.beginFilterChange()
                self._bucket = bucket
                self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
            else:
                self._bucket = bucket
                self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model = self.sourceModel()
        if not isinstance(model, CandidatesTableModel):
            return True
        row = model.row_at(source_row)
        if not row:
            return False

        if self._bucket == "shortlist" and row.get("candidate_rank") is None:
            return False
        if self._bucket == "eligible":
            shortlist = row.get("shortlist") or {}
            if row.get("candidate_rank") is None and shortlist.get("exclusion"):
                return False

        if self._query:
            hay = " ".join(
                [
                    str(row.get("symbol") or ""),
                    str(row.get("company") or ""),
                    " ".join(str(r) for r in (row.get("selection_reasons") or [])),
                ]
            ).lower()
            if self._query not in hay:
                return False
        return True
