"""Pure QPainter L2 order-book depth visualizer with strict monochrome default and opt-in live accents."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QFrame, QSizePolicy, QWidget

from praecursor.desktop.models.candidates import price_decimals
from praecursor.desktop.theme import COLORS, build_palette, heading_font, mono_font
from praecursor.desktop.widgets.fui_primitives import draw_hazard_stripes

_LIVE_ACCENTS: dict[str, str] = {
    "up": "#39D98A",
    "down": "#F05454",
    "warn": "#F2C94C",
}


def _field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _finite_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _fmt_qty(val: float) -> str:
    if not math.isfinite(val) or val <= 0:
        return "0"
    if val >= 1_000_000:
        return f"{val / 1_000_000:.2f}M"
    if val >= 100_000:
        return f"{val / 1_000:.0f}K"
    if val >= 10_000:
        return f"{val / 1_000:.1f}K"
    return f"{int(round(val)):,}"


def _normalize_levels(raw_levels: Any, *, descending: bool, max_levels: int = 12) -> list[dict[str, Any]]:
    if not isinstance(raw_levels, (list, tuple)):
        return []
    cleaned: list[dict[str, Any]] = []
    for item in raw_levels:
        px = _finite_float(_field(item, "price"))
        qty = _finite_float(_field(item, "qty", _field(item, "quantity", _field(item, "volume"))))
        if px is None or px <= 0 or qty is None or qty <= 0:
            continue
        orders_raw = _field(item, "orders", _field(item, "order_count", _field(item, "count", 1)))
        try:
            orders = max(1, int(orders_raw)) if orders_raw is not None else 1
        except (TypeError, ValueError):
            orders = 1
        cum_raw = _finite_float(_field(item, "cum_qty"))
        cleaned.append(
            {
                "price": px,
                "qty": qty,
                "orders": orders,
                "cum_qty": cum_raw,
            }
        )
    cleaned.sort(key=lambda r: r["price"], reverse=descending)
    sliced = cleaned[:max_levels]
    running = 0.0
    for row in sliced:
        running += row["qty"]
        if row["cum_qty"] is None or row["cum_qty"] < row["qty"]:
            row["cum_qty"] = running
    return sliced


class OrderBookWidget(QFrame):
    """Pure QPainter L2 order-book ladder with mirrored cumulative depth bars and top-5 imbalance."""

    def __init__(
        self,
        *,
        live_tick_accents: bool = False,
        max_levels: int = 12,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setPalette(build_palette())
        self.setAutoFillBackground(False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(0, 170)

        self._live_accents: bool = bool(live_tick_accents)
        self._max_levels: int = max(5, min(15, int(max_levels)))
        self._symbol_label: str = ""
        self._raw_book: dict[str, Any] | None = None
        self._bids: list[dict[str, Any]] = []
        self._asks: list[dict[str, Any]] = []
        self._best_bid: float | None = None
        self._best_ask: float | None = None
        self._spread_pct: float | None = None
        self._spread_egp: float | None = None
        self._imbalance_ratio: float | None = None
        self._bid_depth_top5: float = 0.0
        self._ask_depth_top5: float = 0.0
        self._is_otc: bool = False
        self._price_dp: int = 2
        self._sync_a11y()

    def sizeHint(self) -> QSize:
        return QSize(440, 260)

    def minimumSizeHint(self) -> QSize:
        return QSize(200, 170)

    def live_accents(self) -> bool:
        return self._live_accents

    def set_live_accents(self, enabled: bool) -> None:
        val = bool(enabled)
        if val != self._live_accents:
            self._live_accents = val
            self.update()

    def symbol_label(self) -> str:
        return self._symbol_label

    def set_symbol_label(self, text: str) -> None:
        self._symbol_label = str(text or "").strip().upper()
        self._sync_a11y()
        self.update()

    def is_otc(self) -> bool:
        return self._is_otc

    def order_book(self) -> dict[str, Any] | None:
        return dict(self._raw_book) if isinstance(self._raw_book, dict) else None

    def set_order_book(self, book: dict[str, Any] | None) -> None:
        if book is None:
            self._raw_book = None
            self._bids = []
            self._asks = []
            self._best_bid = None
            self._best_ask = None
            self._spread_pct = None
            self._spread_egp = None
            self._imbalance_ratio = None
            self._bid_depth_top5 = 0.0
            self._ask_depth_top5 = 0.0
            self._is_otc = False
            self._price_dp = 2
            self._sync_a11y()
            self.update()
            return

        if not isinstance(book, dict) and hasattr(book, "to_dict"):
            book = book.to_dict()
        self._raw_book = dict(book) if isinstance(book, dict) else {}

        self._is_otc = bool(_field(book, "is_otc", False))
        sym_hint = str(_field(book, "symbol", "") or "").strip().upper()
        if sym_hint and not self._symbol_label:
            self._symbol_label = sym_hint

        self._bids = _normalize_levels(_field(book, "bids", []), descending=True, max_levels=self._max_levels)
        self._asks = _normalize_levels(_field(book, "asks", []), descending=False, max_levels=self._max_levels)

        best_bid = _finite_float(_field(book, "best_bid"))
        if best_bid is None and self._bids:
            best_bid = self._bids[0]["price"]
        best_ask = _finite_float(_field(book, "best_ask"))
        if best_ask is None and self._asks:
            best_ask = self._asks[0]["price"]
        self._best_bid = best_bid
        self._best_ask = best_ask

        spread_egp = _finite_float(_field(book, "spread_egp"))
        if spread_egp is None and best_bid is not None and best_ask is not None:
            spread_egp = max(0.0, best_ask - best_bid)
        self._spread_egp = spread_egp

        spread_pct = _finite_float(_field(book, "spread_pct"))
        if spread_pct is None and best_bid is not None and best_ask is not None and best_bid > 0:
            mid = (best_bid + best_ask) * 0.5
            spread_pct = ((best_ask - best_bid) / mid) * 100.0 if mid > 0 else 0.0
        self._spread_pct = spread_pct

        bid5 = _finite_float(_field(book, "bid_depth_top5"))
        if bid5 is None:
            bid5 = sum(r["qty"] for r in self._bids[:5])
        ask5 = _finite_float(_field(book, "ask_depth_top5"))
        if ask5 is None:
            ask5 = sum(r["qty"] for r in self._asks[:5])
        self._bid_depth_top5 = max(0.0, bid5)
        self._ask_depth_top5 = max(0.0, ask5)

        imb = _finite_float(_field(book, "imbalance_ratio"))
        if imb is None:
            denom = self._bid_depth_top5 + self._ask_depth_top5
            imb = ((self._bid_depth_top5 - self._ask_depth_top5) / denom) if denom > 0 else None
        self._imbalance_ratio = max(-1.0, min(1.0, imb)) if imb is not None else None

        sample_px = best_bid or best_ask or (self._bids[0]["price"] if self._bids else None)
        self._price_dp = price_decimals(sample_px)
        self._sync_a11y()
        self.update()

    def _sync_a11y(self) -> None:
        sym = self._symbol_label or "Unselected"
        if self._is_otc:
            self.setAccessibleName(f"L2 order book {sym}: OTC blocked")
            return
        if not self._bids and not self._asks:
            self.setAccessibleName(f"L2 order book {sym}: offline or empty")
            return
        dp = self._price_dp
        bid_s = f"{self._best_bid:.{dp}f}" if self._best_bid is not None else "n/a"
        ask_s = f"{self._best_ask:.{dp}f}" if self._best_ask is not None else "n/a"
        spr_s = f"{self._spread_pct:.2f}%" if self._spread_pct is not None else "n/a"
        imb_s = f"{self._imbalance_ratio * 100:+.1f}%" if self._imbalance_ratio is not None else "n/a"
        self.setAccessibleName(
            f"L2 order book {sym}: best bid {bid_s}, best ask {ask_s}, spread {spr_s}, top-5 imbalance {imb_s}"
        )

    def _colors(self) -> dict[str, QColor]:
        if self._live_accents:
            up = QColor(_LIVE_ACCENTS["up"])
            dn = QColor(_LIVE_ACCENTS["down"])
            warn = QColor(_LIVE_ACCENTS["warn"])
            bid_cum = QColor(up.red(), up.green(), up.blue(), 40)
            bid_lvl = QColor(up.red(), up.green(), up.blue(), 86)
            ask_cum = QColor(dn.red(), dn.green(), dn.blue(), 40)
            ask_lvl = QColor(dn.red(), dn.green(), dn.blue(), 86)
            return {
                "bid_px": up,
                "ask_px": dn,
                "bid_cum": bid_cum,
                "bid_lvl": bid_lvl,
                "ask_cum": ask_cum,
                "ask_lvl": ask_lvl,
                "imb_bid": up,
                "imb_ask": dn,
                "warn": warn,
                "warn_bg": QColor(242, 201, 76, 26),
            }
        return {
            "bid_px": QColor(COLORS["text_primary"]),
            "ask_px": QColor("#CCCCCC"),
            "bid_cum": QColor("#202020"),
            "bid_lvl": QColor("#383838"),
            "ask_cum": QColor("#171717"),
            "ask_lvl": QColor("#2B2B2B"),
            "imb_bid": QColor("#E5E5E5"),
            "imb_ask": QColor("#555555"),
            "warn": QColor(COLORS["text_primary"]),
            "warn_bg": QColor("#141414"),
        }

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.width() < 40 or rect.height() < 40:
            return

        pal = self._colors()

        # Frame background + crisp monochrome tactical border
        painter.fillRect(rect, QColor("#050505"))
        painter.setPen(QPen(QColor(COLORS["control_border"]), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)

        # Top sub-header strip
        top_bar_h = 20.0
        top_bar = QRectF(rect.left() + 1.0, rect.top() + 1.0, rect.width() - 2.0, top_bar_h)
        painter.fillRect(top_bar, QColor(COLORS["surface_raised"]))
        painter.setPen(QPen(QColor(COLORS["divider"]), 1.0))
        painter.drawLine(QPointF(top_bar.left(), top_bar.bottom()), QPointF(top_bar.right(), top_bar.bottom()))

        title_text = f"{self._symbol_label} // L2 DEPTH" if self._symbol_label else "L2 ORDER BOOK // DEPTH"
        painter.setFont(heading_font(11, weight=QFont.Weight.Bold))
        painter.setPen(QColor(COLORS["text_primary"]))
        painter.drawText(
            QRectF(top_bar.left() + 8.0, top_bar.top(), max(60.0, top_bar.width() - 120.0), top_bar.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            title_text,
        )

        # Right badge on sub-header (OTC BLOCKED or NOPL LIVE / STANDBY)
        badge_w = min(116.0, top_bar.width() * 0.42)
        badge_rect = QRectF(top_bar.right() - badge_w - 4.0, top_bar.top() + 2.0, badge_w, top_bar_h - 4.0)
        if self._is_otc:
            draw_hazard_stripes(
                painter,
                badge_rect,
                stripe_width=5.0,
                gap_width=5.0,
                light_color=_LIVE_ACCENTS["warn"] if self._live_accents else "#D0D0D0",
                dark_color="#121212",
            )
            inner_b = badge_rect.adjusted(3.0, 2.0, -3.0, -2.0)
            painter.fillRect(inner_b, QColor("#080808"))
            painter.setPen(pal["warn"])
            painter.setFont(mono_font(9, weight=QFont.Weight.Bold))
            painter.drawText(inner_b, Qt.AlignmentFlag.AlignCenter, "OTC // BLOCKED")
        else:
            lvl_count = max(len(self._bids), len(self._asks))
            tag = f"NOPL // {lvl_count}L" if lvl_count > 0 else "STANDBY"
            painter.setFont(mono_font(10, weight=QFont.Weight.Bold))
            painter.setPen(QColor(COLORS["text_muted"] if lvl_count == 0 else COLORS["text_secondary"]))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, tag)

        # Telemetry Header Band (4 KPI cells: BEST BID, BEST ASK, SPREAD %, TOP-5 IMBALANCE)
        telem_top = top_bar.bottom() + 1.0
        telem_h = 36.0
        telem_rect = QRectF(rect.left() + 1.0, telem_top, rect.width() - 2.0, telem_h)
        painter.fillRect(telem_rect, QColor(COLORS["surface"]))
        painter.setPen(QPen(QColor(COLORS["divider"]), 1.0))
        painter.drawLine(QPointF(telem_rect.left(), telem_rect.bottom()), QPointF(telem_rect.right(), telem_rect.bottom()))

        dp = self._price_dp
        bid_txt = f"{self._best_bid:.{dp}f}" if self._best_bid is not None else "—"
        ask_txt = f"{self._best_ask:.{dp}f}" if self._best_ask is not None else "—"
        spr_txt = f"{self._spread_pct:.2f}%" if self._spread_pct is not None else "—"
        imb_txt = f"{self._imbalance_ratio * 100.0:+.1f}%" if self._imbalance_ratio is not None else "—"

        cell_w = telem_rect.width() / 4.0
        imb_cap = "TOP-5 IMBAL" if cell_w >= 92.0 else "IMBAL 5L"
        cells = [
            ("BEST BID", bid_txt, pal["bid_px"] if self._best_bid is not None else QColor(COLORS["text_muted"])),
            ("BEST ASK", ask_txt, pal["ask_px"] if self._best_ask is not None else QColor(COLORS["text_muted"])),
            ("SPREAD %", spr_txt, QColor(COLORS["text_primary"] if self._spread_pct is not None else COLORS["text_muted"])),
            (
                imb_cap,
                imb_txt,
                (
                    pal["bid_px"]
                    if (self._imbalance_ratio is not None and self._imbalance_ratio > 0.05)
                    else (
                        pal["ask_px"]
                        if (self._imbalance_ratio is not None and self._imbalance_ratio < -0.05)
                        else QColor(COLORS["text_secondary"])
                    )
                ),
            ),
        ]

        cap_font = mono_font(9, weight=QFont.Weight.Bold)
        val_font = mono_font(12 if rect.width() >= 340 else 11, weight=QFont.Weight.Bold)
        for idx, (cap, val, val_col) in enumerate(cells):
            cx0 = telem_rect.left() + idx * cell_w
            if idx > 0:
                painter.setPen(QPen(QColor(COLORS["divider"]), 1.0))
                painter.drawLine(QPointF(cx0, telem_rect.top() + 4.0), QPointF(cx0, telem_rect.bottom() - 4.0))
            painter.setFont(cap_font)
            painter.setPen(QColor(COLORS["text_muted"]))
            painter.drawText(
                QRectF(cx0 + 6.0, telem_rect.top() + 2.0, cell_w - 10.0, 12.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                cap,
            )
            painter.setFont(val_font)
            painter.setPen(val_col)
            val_h = 14.0 if idx == 3 else 19.0
            painter.drawText(
                QRectF(cx0 + 6.0, telem_rect.top() + 14.0, cell_w - 10.0, val_h),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                val,
            )
            # Imbalance split micro-bar inside TOP-5 IMBALANCE cell
            if idx == 3:
                bar_r = QRectF(cx0 + 6.0, telem_rect.bottom() - 6.0, max(16.0, cell_w - 12.0), 3.5)
                painter.fillRect(bar_r, QColor("#1E1E1E"))
                denom = self._bid_depth_top5 + self._ask_depth_top5
                if denom > 0:
                    bid_frac = max(0.0, min(1.0, self._bid_depth_top5 / denom))
                    bw = bar_r.width() * bid_frac
                    painter.fillRect(QRectF(bar_r.left(), bar_r.top(), bw, bar_r.height()), pal["imb_bid"])
                    painter.fillRect(
                        QRectF(bar_r.left() + bw, bar_r.top(), bar_r.width() - bw, bar_r.height()),
                        pal["imb_ask"],
                    )

        body_top = telem_rect.bottom() + 1.0

        # Optional OTC warning strip right above ladder/empty area
        if self._is_otc:
            otc_h = 26.0
            otc_rect = QRectF(rect.left() + 6.0, body_top + 4.0, rect.width() - 12.0, otc_h)
            draw_hazard_stripes(
                painter,
                otc_rect,
                stripe_width=6.0,
                gap_width=6.0,
                light_color=_LIVE_ACCENTS["warn"] if self._live_accents else "#CCCCCC",
                dark_color="#111111",
            )
            inner_otc = otc_rect.adjusted(4.0, 3.0, -4.0, -3.0)
            painter.fillRect(inner_otc, QColor("#080808"))
            painter.setPen(QPen(pal["warn"], 1.0))
            painter.drawRect(inner_otc)
            painter.setFont(mono_font(10, weight=QFont.Weight.Bold))
            painter.setPen(pal["warn"])
            painter.drawText(
                inner_otc,
                Qt.AlignmentFlag.AlignCenter,
                "OTC MARKET DETECTED // NON-NOPL BOOK — TICKET DISPATCH HARD-BLOCKED",
            )
            body_top = otc_rect.bottom() + 4.0

        body_rect = QRectF(rect.left() + 1.0, body_top, rect.width() - 2.0, max(10.0, rect.bottom() - body_top - 1.0))

        # Empty / Offline State
        if not self._bids and not self._asks:
            painter.setFont(mono_font(11, weight=QFont.Weight.Bold))
            painter.setPen(QColor(COLORS["text_muted"]))
            painter.drawText(
                body_rect.adjusted(14.0, 8.0, -14.0, -8.0),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                "NO L2 ORDER BOOK // CONNECT HALAN OR SELECT TICKER",
            )
            return

        # Mirrored L2 Ladder Column Headers
        col_h = 18.0
        col_rect = QRectF(body_rect.left(), body_rect.top(), body_rect.width(), col_h)
        painter.fillRect(col_rect, QColor("#0B0B0B"))
        painter.setPen(QPen(QColor(COLORS["divider"]), 1.0))
        painter.drawLine(QPointF(col_rect.left(), col_rect.bottom()), QPointF(col_rect.right(), col_rect.bottom()))

        mid_x = body_rect.center().x()
        half_w = body_rect.width() * 0.5
        compact = half_w < 175.0
        ord_w = 0.0 if compact else min(34.0, half_w * 0.18)
        px_w = min(74.0, half_w * (0.46 if compact else 0.38))
        qty_w = max(24.0, half_w - ord_w - px_w - 10.0)

        painter.setFont(mono_font(9, weight=QFont.Weight.Bold))
        painter.setPen(QColor(COLORS["text_muted"]))
        # Left header: [ORD] QTY BID
        lx = body_rect.left() + 4.0
        if not compact:
            painter.drawText(QRectF(lx, col_rect.top(), ord_w, col_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "ORD")
        painter.drawText(
            QRectF(lx + ord_w, col_rect.top(), qty_w, col_h),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            "QTY",
        )
        painter.drawText(
            QRectF(mid_x - px_w - 4.0, col_rect.top(), px_w, col_h),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            "BID",
        )

        # Right header: ASK QTY [ORD]
        painter.drawText(
            QRectF(mid_x + 5.0, col_rect.top(), px_w, col_h),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "ASK",
        )
        painter.drawText(
            QRectF(mid_x + 5.0 + px_w, col_rect.top(), qty_w, col_h),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            "QTY",
        )
        if not compact:
            painter.drawText(
                QRectF(body_rect.right() - ord_w - 4.0, col_rect.top(), ord_w, col_h),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                "ORD",
            )

        # Ladder rows
        ladder_top = col_rect.bottom() + 1.0
        ladder_h = max(16.0, body_rect.bottom() - ladder_top - 2.0)
        avail_rows = max(len(self._bids), len(self._asks))
        fit_rows = max(1, min(self._max_levels, int(ladder_h // 15.0)))
        row_count = min(avail_rows, max(1, fit_rows))
        row_h = max(14.0, min(22.0, ladder_h / max(1, row_count)))

        max_cum = 1.0
        for r in self._bids[:row_count]:
            max_cum = max(max_cum, float(r.get("cum_qty") or r["qty"]))
        for r in self._asks[:row_count]:
            max_cum = max(max_cum, float(r.get("cum_qty") or r["qty"]))

        row_font = mono_font(11 if row_h >= 18 else 10)
        row_font_bold = mono_font(11 if row_h >= 18 else 10, weight=QFont.Weight.Bold)
        fm = QFontMetrics(row_font)

        # Center spine divider
        painter.setPen(QPen(QColor(COLORS["divider"]), 1.0))
        painter.drawLine(QPointF(mid_x, col_rect.top()), QPointF(mid_x, body_rect.bottom()))

        for idx in range(row_count):
            ry = ladder_top + idx * row_h
            row_rect = QRectF(body_rect.left(), ry, body_rect.width(), row_h - 1.0)
            if idx % 2 == 1:
                painter.fillRect(row_rect, QColor("#090909"))

            # Bid side (Left, mirrored growing right-to-left from mid_x)
            if idx < len(self._bids):
                b = self._bids[idx]
                cum_ratio = max(0.02, min(1.0, float(b["cum_qty"]) / max_cum))
                lvl_ratio = max(0.01, min(1.0, float(b["qty"]) / max_cum))
                bar_max_w = max(8.0, half_w - 3.0)
                cum_w = bar_max_w * cum_ratio
                lvl_w = bar_max_w * lvl_ratio
                painter.fillRect(QRectF(mid_x - 1.0 - cum_w, ry + 1.0, cum_w, row_h - 2.0), pal["bid_cum"])
                painter.fillRect(QRectF(mid_x - 1.0 - lvl_w, ry + 1.0, lvl_w, row_h - 2.0), pal["bid_lvl"])

                if not compact:
                    painter.setFont(row_font)
                    painter.setPen(QColor(COLORS["text_muted"]))
                    painter.drawText(
                        QRectF(lx, ry, ord_w, row_h),
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        f"#{b['orders']}",
                    )
                painter.setFont(row_font)
                painter.setPen(QColor(COLORS["text_secondary"]))
                qty_txt = fm.elidedText(_fmt_qty(b["qty"]), Qt.TextElideMode.ElideRight, int(qty_w))
                painter.drawText(
                    QRectF(lx + ord_w, ry, qty_w, row_h),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    qty_txt,
                )
                painter.setFont(row_font_bold if idx == 0 else row_font)
                painter.setPen(pal["bid_px"])
                painter.drawText(
                    QRectF(mid_x - px_w - 4.0, ry, px_w, row_h),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    f"{b['price']:.{dp}f}",
                )

            # Ask side (Right, mirrored growing left-to-right from mid_x)
            if idx < len(self._asks):
                a = self._asks[idx]
                cum_ratio = max(0.02, min(1.0, float(a["cum_qty"]) / max_cum))
                lvl_ratio = max(0.01, min(1.0, float(a["qty"]) / max_cum))
                bar_max_w = max(8.0, half_w - 3.0)
                cum_w = bar_max_w * cum_ratio
                lvl_w = bar_max_w * lvl_ratio
                painter.fillRect(QRectF(mid_x + 1.0, ry + 1.0, cum_w, row_h - 2.0), pal["ask_cum"])
                painter.fillRect(QRectF(mid_x + 1.0, ry + 1.0, lvl_w, row_h - 2.0), pal["ask_lvl"])

                painter.setFont(row_font_bold if idx == 0 else row_font)
                painter.setPen(pal["ask_px"])
                painter.drawText(
                    QRectF(mid_x + 5.0, ry, px_w, row_h),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    f"{a['price']:.{dp}f}",
                )
                painter.setFont(row_font)
                painter.setPen(QColor(COLORS["text_secondary"]))
                qty_txt = fm.elidedText(_fmt_qty(a["qty"]), Qt.TextElideMode.ElideRight, int(qty_w))
                painter.drawText(
                    QRectF(mid_x + 5.0 + px_w, ry, qty_w, row_h),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    qty_txt,
                )
                if not compact:
                    painter.setFont(row_font)
                    painter.setPen(QColor(COLORS["text_muted"]))
                    painter.drawText(
                        QRectF(body_rect.right() - ord_w - 4.0, ry, ord_w, row_h),
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                        f"#{a['orders']}",
                    )
