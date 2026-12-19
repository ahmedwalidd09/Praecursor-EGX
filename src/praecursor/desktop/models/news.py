"""Qt item model and filter proxy for the News workspace."""

from __future__ import annotations

from typing import Any
import unicodedata

from PySide6.QtCore import QAbstractListModel, QModelIndex, QSortFilterProxyModel, Qt

from praecursor.desktop.services.news import classify_summary_origin, contains_arabic

ITEM_ROLE = Qt.ItemDataRole.UserRole + 20


def _search_key(text: str) -> str:
    """Fold common Arabic search variants without changing displayed evidence."""
    text = unicodedata.normalize("NFKC", text).casefold()
    return "".join(
        char for char in text.translate(_ARABIC_VARIANTS)
        if not ("\u0600" <= char <= "\u06ff" and unicodedata.combining(char))
    )


_ARABIC_VARIANTS = str.maketrans("أإآٱ", "اااا", "ـ")


class NewsListModel(QAbstractListModel):
    """List model over collected EGX & Egyptian market headlines."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._items: list[dict[str, Any]] = []

    def set_items(self, items: list[dict[str, Any]]) -> None:
        self.beginResetModel()
        self._items = list(items or [])
        self.endResetModel()

    def item_at(self, row: int) -> dict[str, Any] | None:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        item = self._items[index.row()]
        if role == ITEM_ROLE:
            return item
        if role == Qt.ItemDataRole.DisplayRole:
            title = str(item.get("title") or item.get("title_ar") or "Untitled notice")
            org = str(item.get("organization") or item.get("source") or "Feed")
            origin = classify_summary_origin(item)
            stamp = str(item.get("published_at") or item.get("first_seen_at") or "")[:16]
            return f"[{org}]  {title}\n{stamp}  ·  {origin}"
        if role == Qt.ItemDataRole.TextAlignmentRole:
            title = str(item.get("title") or item.get("title_ar") or "")
            if contains_arabic(title) and not any("A" <= c <= "Z" or "a" <= c <= "z" for c in title[:12]):
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None


class NewsFilterProxyModel(QSortFilterProxyModel):
    """Filter news items by keyword or origin bucket."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._query = ""
        self._bucket = "all"

    def set_search(self, text: str) -> None:
        self._query = _search_key((text or "").strip())
        self.invalidateFilter()

    def set_bucket(self, bucket: str) -> None:
        self._bucket = bucket or "all"
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model = self.sourceModel()
        if not isinstance(model, NewsListModel):
            return True
        item = model.item_at(source_row)
        if not item:
            return False
        if self._bucket == "official":
            kind = str(item.get("source_kind") or "").lower()
            src = str(item.get("source") or "").lower()
            if kind not in ("official_disclosure", "official", "regulator", "exchange") and src != "egx":
                return False
        elif self._bucket in ("local_retained", "local_ai") and not item.get("local_enriched"):
            return False

        if self._query:
            hay = " ".join(
                [
                    str(item.get("title") or ""),
                    str(item.get("title_ar") or ""),
                    str(item.get("organization") or ""),
                    str(item.get("source") or ""),
                    str(item.get("summary") or ""),
                    str(item.get("summary_ar") or ""),
                    " ".join(str(s) for s in (item.get("symbols") or [])),
                ]
            )
            if self._query not in _search_key(hay):
                return False
        return True
