"""News workspace: cloud feed headlines, Arabic RTL handling, provenance labels, safe links."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QItemSelectionModel, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.models.news import ITEM_ROLE, NewsFilterProxyModel, NewsListModel
from praecursor.desktop.resources.icons import nav_icon, nav_icon_size
from praecursor.desktop.services.news import (
    classify_summary_origin,
    contains_arabic,
    safe_external_url,
)
from praecursor.desktop.theme import COLORS
from praecursor.desktop.widgets.source_badge import SourceBadge


class NewsPage(QWidget):
    """Master-detail EGX news reader keeping publisher/local AI boundaries explicit."""

    refreshRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._current_url: str | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Filter news headlines by keyword, symbol, or organization... (Ctrl+F)")
        self.search_input.setAccessibleName("Filter market news")
        self.search_input.textChanged.connect(self._on_search_changed)
        bar.addWidget(self.search_input, 1)

        self._bucket_group = QButtonGroup(self)
        self._bucket_btns: dict[str, QPushButton] = {}
        for key, label in (("all", "All Feeds"), ("official", "Official / Exchange"), ("local_retained", "Device-Retained")):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, k=key: self._set_bucket(k))
            self._bucket_group.addButton(btn)
            self._bucket_btns[key] = btn
            bar.addWidget(btn)
        self._bucket_btns["all"].setChecked(True)

        self.status_badge = SourceBadge("No feed yet", variant="muted")
        bar.addWidget(self.status_badge)
        root.addLayout(bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter, 1)

        list_card = QFrame()
        list_card.setProperty("card", True)
        list_layout = QVBoxLayout(list_card)
        list_layout.setContentsMargins(8, 8, 8, 8)
        self._model = NewsListModel(self)
        self._proxy = NewsFilterProxyModel(self)
        self._proxy.setSourceModel(self._model)
        self.list_view = QListView()
        self.list_view.setModel(self._proxy)
        self.list_view.setWordWrap(True)
        self.list_view.setSpacing(4)
        self.list_view.setAccessibleName("Market news headlines list")
        self.list_view.selectionModel().currentRowChanged.connect(self._on_selected)
        list_layout.addWidget(self.list_view, 1)
        splitter.addWidget(list_card)

        detail_card = QFrame()
        detail_card.setProperty("card", True)
        d_layout = QVBoxLayout(detail_card)
        d_layout.setContentsMargins(18, 16, 18, 16)
        d_layout.setSpacing(10)

        meta_row = QHBoxLayout()
        self.origin_badge = SourceBadge("Publisher headline", variant="neutral")
        self.meta_label = QLabel("—")
        self.meta_label.setProperty("role", "muted")
        meta_row.addWidget(self.origin_badge)
        meta_row.addWidget(self.meta_label, 1)
        d_layout.addLayout(meta_row)

        self.title_label = QLabel("Select a headline to inspect full details")
        self.title_label.setProperty("role", "sectionTitle")
        self.title_label.setWordWrap(True)
        self.title_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        d_layout.addWidget(self.title_label)

        self.summary_label = QLabel(
            "Cloud Actions publish official EGX notices and public topic/link entries. "
            "Device-retained publisher headlines/excerpts stay strictly on this device."
        )
        self.summary_label.setProperty("role", "secondary")
        self.summary_label.setWordWrap(True)
        self.summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        d_layout.addWidget(self.summary_label)

        self.boundary_label = QLabel("")
        self.boundary_label.setProperty("role", "muted")
        self.boundary_label.setWordWrap(True)
        d_layout.addWidget(self.boundary_label)

        btn_row = QHBoxLayout()
        self.open_link_btn = QPushButton("Open Original Publisher Link")
        self.open_link_btn.setProperty("variant", "primary")
        self.open_link_btn.setIcon(nav_icon("external", COLORS["on_silver"]))
        self.open_link_btn.setIconSize(nav_icon_size())
        self.open_link_btn.setEnabled(False)
        self.open_link_btn.clicked.connect(self._open_link)
        btn_row.addWidget(self.open_link_btn)
        btn_row.addStretch(1)
        d_layout.addLayout(btn_row)
        d_layout.addStretch(1)

        splitter.addWidget(detail_card)
        splitter.setSizes([540, 620])

    def focus_search(self) -> None:
        self.search_input.setFocus()
        self.search_input.selectAll()

    def handle_escape(self) -> bool:
        if self.search_input.text():
            self.search_input.clear()
            return True
        return False

    def update_news(self, news: dict[str, Any] | None) -> None:
        if not news:
            self.status_badge.set_badge("Unavailable", variant="muted")
            self._model.set_items([])
            return
        status = str(news.get("status") or "ok")
        items = news.get("items") or []
        variant = "silver" if status == "ok" else ("neutral" if status == "cached" else "muted")
        self.status_badge.set_badge(f"{status.capitalize()} ({len(items)})", variant=variant)
        self._model.set_items(items)
        if self._proxy.rowCount() > 0:
            first = self._proxy.index(0, 0)
            self.list_view.selectionModel().setCurrentIndex(
                first, QItemSelectionModel.SelectionFlag.ClearAndSelect
            )
            self._on_selected(first, None)

    def _on_search_changed(self, text: str) -> None:
        self._proxy.set_search(text)

    def _set_bucket(self, key: str) -> None:
        self._bucket_btns[key].setChecked(True)
        self._proxy.set_bucket(key)

    def _on_selected(self, current, _prev) -> None:
        if not current or not current.isValid():
            return
        item = current.data(ITEM_ROLE)
        if not isinstance(item, dict):
            return

        origin = classify_summary_origin(item)
        self.origin_badge.set_badge(
            origin,
            variant="silver" if (item.get("local_enriched") or origin.startswith("Official")) else "neutral",
        )

        title = str(item.get("title_ar") or item.get("title") or "Untitled notice")
        if item.get("title") and item.get("title_ar") and item.get("title") != item.get("title_ar"):
            title = f"{item['title']}\n{item['title_ar']}"
        self.title_label.setText(title)
        self.title_label.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if contains_arabic(title) else Qt.LayoutDirection.LeftToRight
        )

        summary = str(item.get("summary_ar") or item.get("summary") or "No summary redistributed (publisher link only).")
        self.summary_label.setText(summary)
        self.summary_label.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if contains_arabic(summary) else Qt.LayoutDirection.LeftToRight
        )

        org = str(item.get("organization") or item.get("source") or "Unknown source")
        pub = str(item.get("published_at") or item.get("first_seen_at") or "Unknown time")
        syms = ", ".join(str(s) for s in (item.get("symbols") or [])) or "Market-wide"
        self.meta_label.setText(f"{org}   ·   {pub}   ·   Symbols: {syms}")

        if item.get("local_enriched"):
            self.boundary_label.setText(
                f"Provenance ({origin}): Retained locally on this device from publisher RSS; not uploaded to cloud."
            )
        elif origin.startswith("Official"):
            self.boundary_label.setText(
                f"Provenance ({origin}): Official exchange notice / deterministic disclosure facts."
            )
        elif origin == "Cloud topic / link index":
            self.boundary_label.setText(
                "Provenance (Cloud topic / link index): Cloud release index topic & link only; full article stays on publisher site."
            )
        else:
            self.boundary_label.setText("Provenance (Summary unavailable): Publisher attribution and link only.")

        self._current_url = safe_external_url(item.get("url"))
        self.open_link_btn.setEnabled(bool(self._current_url))

    def _open_link(self) -> None:
        if self._current_url:
            QDesktopServices.openUrl(QUrl(self._current_url))
