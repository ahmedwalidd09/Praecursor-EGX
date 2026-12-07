"""News workspace: Sample 3 chamfered cards, provenance tags, and clean Arabic RTL rendering."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QItemSelectionModel, QPointF, QRect, QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QPainter, QPen, QTextOption
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStyle,
    QStyledItemDelegate,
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
from praecursor.desktop.theme import COLORS, body_font, mono_font
from praecursor.desktop.widgets.fui_primitives import ChamferedFrame, draw_corner_brackets
from praecursor.desktop.widgets.source_badge import SourceBadge


def _item_headline(item: dict[str, Any]) -> str:
    return str(item.get("title_ar") or item.get("title") or "Untitled notice").strip() or "Untitled notice"


class NewsItemDelegate(QStyledItemDelegate):
    """Pure QPainter monochrome news card delegate with dedicated RTL headline shaping."""

    _PAD_X = 12
    _PAD_Y = 10
    _GAP_Y = 6

    def _headline_font(self, selected: bool) -> QFont:
        return body_font(14, weight=QFont.Weight.Bold if selected else QFont.Weight.DemiBold)

    def _meta_font(self) -> QFont:
        return mono_font(11)

    def _tag_font(self) -> QFont:
        return mono_font(10, weight=QFont.Weight.Bold)

    def _available_width(self, option) -> int:
        if option.rect.width() > 40:
            return option.rect.width()
        view = self.parent()
        if view is not None and hasattr(view, "viewport") and view.viewport() is not None:
            vw = view.viewport().width()
            if vw > 40:
                return vw
        return 420

    def sizeHint(self, option, index) -> QSize:
        item = index.data(ITEM_ROLE)
        if not isinstance(item, dict):
            return super().sizeHint(option, index)

        total_w = self._available_width(option)
        inner_w = max(120, total_w - self._PAD_X * 2 - 8)
        headline = _item_headline(item)
        fm_head = QFontMetrics(self._headline_font(False))
        flags = int(Qt.TextFlag.TextWordWrap)
        head_rect = fm_head.boundingRect(QRect(0, 0, inner_w, 10000), flags, headline)

        # Extra vertical headroom prevents Arabic diacritics/descenders from ever clipping.
        head_h = max(fm_head.height() + 6, head_rect.height() + 10)
        meta_h = 18
        tag_h = 22
        total_h = self._PAD_Y * 2 + meta_h + 6 + head_h + 8 + tag_h + self._GAP_Y
        return QSize(total_w, total_h)

    def paint(self, painter: QPainter, option, index) -> None:
        item = index.data(ITEM_ROLE)
        if not isinstance(item, dict):
            super().paint(painter, option, index)
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        card_rect = QRectF(option.rect).adjusted(2.0, 2.0, -2.0, -(2.0 + self._GAP_Y * 0.5))
        if card_rect.width() <= 24 or card_rect.height() <= 24:
            painter.restore()
            return

        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        if selected:
            bg = QColor("#171717")
            border = QColor(COLORS["border_active"])
        elif hovered:
            bg = QColor(COLORS["surface_hover"])
            border = QColor(COLORS["control_border"])
        else:
            bg = QColor(COLORS["surface_raised"] if index.row() % 2 == 1 else COLORS["surface"])
            border = QColor(COLORS["divider"])

        painter.fillRect(card_rect, bg)
        painter.setPen(QPen(border, 1.2 if selected else 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(card_rect)

        if selected:
            draw_corner_brackets(painter, card_rect.adjusted(1.0, 1.0, -1.0, -1.0), length=8.0, thickness=1.8)

        inner_left = card_rect.left() + self._PAD_X
        inner_w = max(40.0, card_rect.width() - self._PAD_X * 2)

        # 1. Monospace metadata line (never mixed into RTL headline string)
        org = str(item.get("organization") or item.get("source") or "Feed").upper()
        stamp = str(item.get("published_at") or item.get("first_seen_at") or "")[:16]
        meta_txt = f"[{org}]  ·  {stamp}" if stamp else f"[{org}]"
        meta_rect = QRectF(inner_left, card_rect.top() + self._PAD_Y, inner_w, 18.0)
        painter.setFont(self._meta_font())
        painter.setPen(QColor(COLORS["text_muted"]))
        elided_meta = painter.fontMetrics().elidedText(meta_txt, Qt.TextElideMode.ElideRight, int(inner_w))
        painter.drawText(meta_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided_meta)

        # 2. Headline (explicit RTL alignment & layout direction for Arabic)
        headline = _item_headline(item)
        is_rtl = contains_arabic(headline)
        head_top = meta_rect.bottom() + 6.0
        tag_h = 22.0
        head_bottom = max(head_top + 20.0, card_rect.bottom() - self._PAD_Y - tag_h - 8.0)
        head_rect = QRectF(inner_left, head_top, inner_w, head_bottom - head_top)

        head_font = self._headline_font(selected)
        painter.setFont(head_font)
        painter.setPen(QColor(COLORS["text_primary"] if selected else COLORS["text_secondary"]))

        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapMode.WordWrap)
        if is_rtl:
            opt.setTextDirection(Qt.LayoutDirection.RightToLeft)
            opt.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        else:
            opt.setTextDirection(Qt.LayoutDirection.LeftToRight)
            opt.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        painter.drawText(head_rect, headline, opt)

        # 3. Bottom provenance tag pill (driven by summary_kind via classify_summary_origin)
        origin = classify_summary_origin(item)
        tag_txt = origin.upper()
        tag_font = self._tag_font()
        painter.setFont(tag_font)
        fm_tag = painter.fontMetrics()
        pill_w = min(inner_w, float(fm_tag.horizontalAdvance(tag_txt)) + 20.0)
        pill_top = card_rect.bottom() - self._PAD_Y - tag_h
        pill_x = (card_rect.right() - self._PAD_X - pill_w) if is_rtl else inner_left
        pill_rect = QRectF(pill_x, pill_top, pill_w, tag_h)

        is_official = bool(item.get("local_enriched") or origin.startswith("Official"))
        pill_bg = QColor(COLORS["silver"] if (selected and is_official) else COLORS["navigation_background"])
        pill_fg = QColor(COLORS["on_silver"] if (selected and is_official) else COLORS["text_secondary"])
        pill_border = QColor(COLORS["silver"] if is_official else COLORS["control_border"])
        painter.fillRect(pill_rect, pill_bg)
        painter.setPen(QPen(pill_border, 1.0))
        painter.drawRect(pill_rect)
        painter.setPen(pill_fg)
        elided_tag = fm_tag.elidedText(tag_txt, Qt.TextElideMode.ElideRight, int(max(10.0, pill_w - 10.0)))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, elided_tag)

        painter.restore()


class NewsPage(QWidget):
    """Master-detail EGX news reader with Sample 3 chamfered cards, provenance tags, and RTL support."""

    refreshRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._current_url: str | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        bar_frame = QFrame()
        bar_frame.setObjectName("newsFilterBar")
        bar_frame.setStyleSheet(
            f"#newsFilterBar {{ background-color: {COLORS['surface']}; border: 1px solid {COLORS['divider']}; }}"
        )
        bar = QHBoxLayout(bar_frame)
        bar.setContentsMargins(10, 8, 10, 8)
        bar.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setMinimumWidth(100)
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
        root.addWidget(bar_frame)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setMinimumWidth(0)
        root.addWidget(splitter, 1)

        list_card = ChamferedFrame(
            "INTEL_FEED // EGX NOTICES & HEADLINES",
            chamfer=10,
            header_strip=True,
            hazard_stripes=True,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        list_card.setMinimumWidth(0)
        list_layout = QVBoxLayout(list_card)
        list_layout.setContentsMargins(0, 0, 0, 0)
        self._model = NewsListModel(self)
        self._proxy = NewsFilterProxyModel(self)
        self._proxy.setSourceModel(self._model)
        self.list_view = QListView()
        self.list_view.setModel(self._proxy)
        self._delegate = NewsItemDelegate(self.list_view)
        self.list_view.setItemDelegate(self._delegate)
        self.list_view.setUniformItemSizes(False)
        self.list_view.setResizeMode(QListView.ResizeMode.Adjust)
        self.list_view.setWordWrap(True)
        self.list_view.setSpacing(2)
        self.list_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_view.setMinimumWidth(0)
        self.list_view.setAccessibleName("Market news headlines list")
        self.list_view.selectionModel().currentRowChanged.connect(self._on_selected)
        list_layout.addWidget(self.list_view, 1)
        splitter.addWidget(list_card)

        detail_card = ChamferedFrame(
            "DISPATCH_DETAIL // PROVENANCE & EXCERPT",
            chamfer=10,
            header_strip=True,
            hazard_stripes=False,
            corner_brackets=True,
            header_height=26,
            fill_color=COLORS["surface"],
        )
        detail_card.setMinimumWidth(0)
        detail_outer = QVBoxLayout(detail_card)
        detail_outer.setContentsMargins(0, 0, 0, 0)

        detail_scroll = QScrollArea()
        detail_scroll.setWidgetResizable(True)
        detail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        detail_scroll.setFrameShape(QFrame.Shape.NoFrame)
        detail_outer.addWidget(detail_scroll, 1)

        detail_body = QWidget()
        detail_body.setMinimumWidth(0)
        d_layout = QVBoxLayout(detail_body)
        d_layout.setContentsMargins(6, 6, 8, 6)
        d_layout.setSpacing(12)

        self.origin_badge = SourceBadge("Publisher headline", variant="neutral")
        self.origin_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.meta_label = QLabel("—")
        self.meta_label.setProperty("role", "muted")
        self.meta_label.setWordWrap(True)
        self.meta_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        d_layout.addWidget(self.origin_badge, 0, Qt.AlignmentFlag.AlignLeft)
        d_layout.addWidget(self.meta_label)

        self.title_label = QLabel("Select a headline to inspect full details")
        self.title_label.setFont(body_font(18, weight=QFont.Weight.Bold))
        self.title_label.setStyleSheet(f"color: {COLORS['text_primary']}; background: transparent; padding: 4px 2px;")
        self.title_label.setWordWrap(True)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.title_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        d_layout.addWidget(self.title_label)

        excerpt_box = QFrame()
        excerpt_box.setObjectName("newsExcerptBox")
        excerpt_box.setStyleSheet(
            f"#newsExcerptBox {{ background-color: {COLORS['surface_raised']}; border: 1px solid {COLORS['divider']}; }}"
        )
        excerpt_l = QVBoxLayout(excerpt_box)
        excerpt_l.setContentsMargins(14, 12, 14, 12)
        self.summary_label = QLabel(
            "Cloud Actions publish official EGX notices and public topic/link entries. "
            "Device-retained publisher headlines/excerpts stay strictly on this device."
        )
        self.summary_label.setFont(body_font(14))
        self.summary_label.setStyleSheet(f"color: {COLORS['text_secondary']}; background: transparent;")
        self.summary_label.setWordWrap(True)
        self.summary_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        excerpt_l.addWidget(self.summary_label)
        d_layout.addWidget(excerpt_box)

        self.boundary_label = QLabel("")
        self.boundary_label.setProperty("role", "muted")
        self.boundary_label.setWordWrap(True)
        self.boundary_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        d_layout.addWidget(self.boundary_label)

        btn_row = QHBoxLayout()
        self.open_link_btn = QPushButton("Open Publisher Link")
        self.open_link_btn.setProperty("variant", "primary")
        self.open_link_btn.setIcon(nav_icon("external", COLORS["on_silver"]))
        self.open_link_btn.setIconSize(nav_icon_size())
        self.open_link_btn.setAccessibleName("Open original publisher link")
        self.open_link_btn.setEnabled(False)
        self.open_link_btn.clicked.connect(self._open_link)
        btn_row.addWidget(self.open_link_btn)
        btn_row.addStretch(1)
        d_layout.addLayout(btn_row)
        d_layout.addStretch(1)

        detail_scroll.setWidget(detail_body)
        splitter.addWidget(detail_card)
        splitter.setSizes([520, 640])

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
            tooltip=origin,
        )

        title = str(item.get("title_ar") or item.get("title") or "Untitled notice")
        if item.get("title") and item.get("title_ar") and item.get("title") != item.get("title_ar"):
            title = f"{item['title']}\n{item['title_ar']}"
        self.title_label.setText(title)
        title_rtl = contains_arabic(title)
        self.title_label.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if title_rtl else Qt.LayoutDirection.LeftToRight
        )
        self.title_label.setAlignment(
            (Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            if title_rtl
            else (Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        )

        summary = str(item.get("summary_ar") or item.get("summary") or "No summary redistributed (publisher link only).")
        self.summary_label.setText(summary)
        summary_rtl = contains_arabic(summary)
        self.summary_label.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if summary_rtl else Qt.LayoutDirection.LeftToRight
        )
        self.summary_label.setAlignment(
            (Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            if summary_rtl
            else (Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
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
