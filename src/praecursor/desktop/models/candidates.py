"""Qt table and filter-proxy models for the Candidates workspace."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt

SORT_ROLE = Qt.ItemDataRole.UserRole + 10
SYMBOL_ROLE = Qt.ItemDataRole.UserRole + 11


def fmt_num(value: Any, decimals: int = 2, suffix: str = "", *, signed: bool = False) -> str:
    """Format finite numbers cleanly, preserving numeric zero and returning em-dash for missing."""
    if value is None or isinstance(value, bool):
        return "—"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(num):
        return "—"
    if num == 0.0:
        num = 0.0
    fmt = f"+.{decimals}f" if signed else f".{decimals}f"
    return f"{num:{fmt}}{suffix}"


def price_decimals(value: Any) -> int:
    """Choose saved display precision based on price magnitude (4dp sub-unit, else 2dp)."""
    if value is None or isinstance(value, bool):
        return 2
    try:
        num = abs(float(value))
    except (TypeError, ValueError):
        return 2
    if not math.isfinite(num) or num == 0.0:
        return 2
    return 4 if num < 1.0 else 2


def fmt_price(value: Any, currency: str | None = None, *, decimals: int | None = None) -> str:
    """Format a price with adaptive precision and explicit observed currency (never assumed)."""
    dp = price_decimals(value) if decimals is None else decimals
    base = fmt_num(value, dp)
    if base == "—":
        return base
    cur = str(currency).strip() if currency else ""
    return f"{base} {cur}" if cur else base


def fmt_pct(value: Any, decimals: int = 2, *, signed: bool = True) -> str:
    """Format percentage change preserving zero and explicit +/- sign."""
    return fmt_num(value, decimals, "%", signed=signed)


def signal_currency(row: dict[str, Any] | None) -> str | None:
    """Return observed quote currency from shortlist or row metadata without guessing EGP."""
    if not isinstance(row, dict):
        return None
    shortlist = row.get("shortlist")
    if isinstance(shortlist, dict) and shortlist.get("currency"):
        return str(shortlist["currency"])
    if row.get("quote_currency"):
        return str(row["quote_currency"])
    return None


def shortlist_eligibility_text(row: dict[str, Any]) -> str:
    """Describe saved engine shortlist decision separately from paper eligibility."""
    shortlist = row.get("shortlist")
    if isinstance(shortlist, dict):
        excl = shortlist.get("exclusion")
        status = shortlist.get("status")
        if excl:
            return f"Excluded ({excl})"
        if row.get("candidate_rank") is not None:
            repeat = shortlist.get("repeat")
            if isinstance(repeat, bool):
                return "Selected (repeat)" if repeat else "Selected (new)"
            return "Selected"
        if status == "verified":
            return "Eligible" if "exclusion" in shortlist and shortlist.get("currency") == "EGP" else "Currency verified"
        if status:
            return str(status).replace("_", " ").capitalize()
    if row.get("candidate_rank") is not None:
        return "Selected"
    return str(row.get("source_status") or "Tracked")


def paper_eligibility_map(snapshot: dict[str, Any] | None) -> dict[tuple[str, str], dict[str, Any]]:
    """Index snapshot paper orders by (session, symbol) and symbol fallback."""
    mapping: dict[tuple[str, str], dict[str, Any]] = {}
    orders = ((snapshot or {}).get("paper") or {}).get("orders") or []
    for order in orders:
        if not isinstance(order, dict):
            continue
        sym = str(order.get("symbol") or "").upper()
        sess = str(order.get("session") or "")
        if sym:
            mapping[(sess, sym)] = order
            mapping.setdefault(("", sym), order)
    return mapping


def paper_eligibility_text(row: dict[str, Any], paper_map: dict[tuple[str, str], dict[str, Any]], target_session: str | None = None) -> str:
    """Return explicit paper scenario decision distinct from shortlist selection."""
    sym = str(row.get("symbol") or "").upper()
    order = paper_map.get((str(target_session or ""), sym))
    if not order:
        return "—" if row.get("candidate_rank") is None else "Not in paper log"
    decision = str(order.get("decision") or "unknown").replace("_", " ").capitalize()
    qty = order.get("quantity")
    if isinstance(qty, (int, float)) and not isinstance(qty, bool) and qty > 0:
        return f"{decision} ({int(qty)} sh)"
    return decision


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
        "Reference",
        "Score",
        "Prob",
        "Target",
        "Stop",
        "Shortlist Status",
        "Paper Scenario",
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []
        self._horizon: str = "next_day"
        self._paper_map: dict[tuple[str, str], dict[str, Any]] = {}
        self._target_session: str | None = None

    def set_horizon(self, horizon: str) -> None:
        if horizon not in ("next_day", "swing") or horizon == self._horizon:
            return
        self.beginResetModel()
        self._horizon = horizon
        self.endResetModel()

    def horizon(self) -> str:
        return self._horizon

    def set_rows(
        self,
        rows: list[dict[str, Any]],
        *,
        paper_orders: list[dict[str, Any]] | None = None,
        target_session: str | None = None,
    ) -> None:
        self.beginResetModel()
        self._rows = list(rows or [])
        self._target_session = target_session
        self._paper_map = paper_eligibility_map({"paper": {"orders": paper_orders or []}})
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
                if section == 4:
                    return "ND Score" if self._horizon == "next_day" else "Swing Score"
                return self.HEADERS[section]
        return None

    def _horizon_keys(self) -> tuple[str, str, str, str]:
        if self._horizon == "swing":
            return ("swing_score", "swing_probability", "swing_target", "swing_stop_loss")
        return ("next_day_score", "next_day_probability", "next_day_target", "next_day_stop_loss")

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        col = index.column()
        score_k, prob_k, tgt_k, stop_k = self._horizon_keys()
        currency = signal_currency(row)
        dp = price_decimals(row.get("latest_close"))

        if role == SYMBOL_ROLE:
            return str(row.get("symbol") or "")

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col in (0, 3, 4, 5, 6, 7):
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
                return _num_sort_key(row.get(score_k))
            if col == 5:
                return _num_sort_key(row.get(prob_k))
            if col == 6:
                return _num_sort_key(row.get(tgt_k))
            if col == 7:
                return _num_sort_key(row.get(stop_k))
            if col == 8:
                return shortlist_eligibility_text(row)
            return paper_eligibility_text(row, self._paper_map, self._target_session)

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                rank = row.get("candidate_rank")
                return f"#{rank}" if rank is not None else "—"
            if col == 1:
                return str(row.get("symbol") or "—")
            if col == 2:
                return str(row.get("company") or "—")
            if col == 3:
                return fmt_price(row.get("latest_close"), currency, decimals=dp)
            if col == 4:
                return fmt_num(row.get(score_k), 1)
            if col == 5:
                prob = row.get(prob_k)
                if prob is None or isinstance(prob, bool):
                    return "—"
                try:
                    val = float(prob)
                    return f"{val * 100.0:.0f}%" if math.isfinite(val) else "—"
                except (TypeError, ValueError):
                    return "—"
            if col == 6:
                return fmt_price(row.get(tgt_k), currency, decimals=dp)
            if col == 7:
                return fmt_price(row.get(stop_k), currency, decimals=dp)
            if col == 8:
                return shortlist_eligibility_text(row)
            if col == 9:
                return paper_eligibility_text(row, self._paper_map, self._target_session)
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
            shortlist = row.get("shortlist")
            if isinstance(shortlist, dict):
                if shortlist.get("exclusion") is not None:
                    return False
            elif row.get("candidate_rank") is None:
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
