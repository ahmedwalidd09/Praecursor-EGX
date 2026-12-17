"""Quick workspace and action command palette (Ctrl+K) in tactical FUI style."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.navigation import ROUTES
from praecursor.desktop.theme import COLORS, mono_font
from praecursor.desktop.widgets.fui_primitives import ChamferedFrame, LBracketSelectionDelegate


@dataclass(frozen=True)
class PaletteEntry:
    """Selectable action inside the command palette."""

    kind: str  # "route" | "symbol" | "action"
    payload: str
    label: str
    hint: str
    search_text: str


class CommandPalette(QDialog):
    """Tactical monochrome chamfered command palette for jumping to workspaces, symbols, or safe actions."""

    commandChosen = Signal(str, str)
    terminalSymbolRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Quick Switcher")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setMinimumWidth(560)
        self.setMaximumHeight(440)
        self.setAccessibleName("Quick Switcher command palette")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        card = ChamferedFrame(
            "CMD_PALETTE // QUICK SWITCHER",
            chamfer=10,
            header_strip=True,
            hazard_stripes=True,
            corner_brackets=True,
            active=True,
            header_height=28,
            fill_color=COLORS["surface_raised"],
            parent=self,
        )
        card.setObjectName("paletteCard")
        outer.addWidget(card)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        scope_lbl = QLabel("WORKSPACE // SYMBOL // COMMAND")
        scope_lbl.setFont(mono_font(11))
        scope_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; background: transparent;")
        hint = QLabel("ENTER TO OPEN · ESC TO CLOSE")
        hint.setFont(mono_font(11))
        hint.setStyleSheet(f"color: {COLORS['text_secondary']}; background: transparent;")
        header.addWidget(scope_lbl)
        header.addStretch(1)
        header.addWidget(hint)
        layout.addLayout(header)

        self.query_input = QLineEdit()
        self.query_input.setPlaceholderText("Jump to workspace, EGX symbol, or action...")
        self.query_input.setAccessibleName("Command palette search")
        self.query_input.textChanged.connect(self._apply_filter)
        self.query_input.installEventFilter(self)
        layout.addWidget(self.query_input)

        self.results_list = QListWidget()
        self.results_list.setAccessibleName("Command palette matches")
        self.results_list.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.results_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.results_list.setItemDelegate(LBracketSelectionDelegate(parent=self.results_list))
        self.results_list.itemActivated.connect(self._activate_item)
        layout.addWidget(self.results_list, 1)

        self._entries: list[PaletteEntry] = []

    def populate(self, signals: list[dict[str, Any]] | None = None) -> None:
        entries: list[PaletteEntry] = []
        seen_routes = {r.route_id for r in ROUTES}
        if "terminal" not in seen_routes:
            entries.append(
                PaletteEntry(
                    kind="route",
                    payload="terminal",
                    label="Go to Terminal (00_TERMINAL)",
                    hint="Ctrl+0",
                    search_text="terminal 00_terminal live l2 intraday telda scalp order book",
                )
            )
        for route in ROUTES:
            if route.route_id == "terminal":
                extra = " 00_terminal live l2 intraday telda scalp order book"
            elif route.route_id == "operations":
                extra = " arm launch scan missile console"
            else:
                extra = ""
            entries.append(
                PaletteEntry(
                    kind="route",
                    payload=route.route_id,
                    label=f"Go to {route.label}",
                    hint=route.shortcut,
                    search_text=f"{route.label} {route.route_id} {route.description}{extra}".lower(),
                )
            )
        entries.extend(
            [
                PaletteEntry("action", "refresh", "Refresh view", "F5", "refresh view sync cloud cache"),
                PaletteEntry("action", "toggle_rail", "Toggle navigation rail", "Rail", "collapse expand sidebar rail"),
                PaletteEntry("action", "copy_shortlist", "Copy today's shortlist summary", "Clipboard", "copy shortlist summary"),
            ]
        )
        for row in signals or []:
            sym = str(row.get("symbol") or "").strip()
            comp = str(row.get("company") or "").strip()
            rank = row.get("candidate_rank")
            rank_txt = f"Rank #{rank}" if rank is not None else "Signal"
            if sym:
                entries.append(
                    PaletteEntry(
                        kind="symbol",
                        payload=sym,
                        label=f"{sym} — {comp or 'Candidate'}",
                        hint=rank_txt,
                        search_text=f"{sym} {comp} candidate chart {rank_txt}".lower(),
                    )
                )
                entries.append(
                    PaletteEntry(
                        kind="terminal_symbol",
                        payload=sym,
                        label=f"{sym} — Open in Terminal (Live L2)",
                        hint="00_TERMINAL",
                        search_text=f"{sym} {comp} terminal live l2 order book scalp telda".lower(),
                    )
                )
        self._entries = entries
        self.query_input.clear()
        self._apply_filter("")

    def _apply_filter(self, text: str) -> None:
        tokens = [tok for tok in text.strip().lower().split() if tok]
        self.results_list.clear()
        matches = [
            e for e in self._entries if not tokens or all(tok in e.search_text for tok in tokens)
        ]
        for entry in matches[:40]:
            item = QListWidgetItem(f"{entry.label}   [{entry.hint}]")
            item.setData(Qt.ItemDataRole.UserRole, (entry.kind, entry.payload))
            self.results_list.addItem(item)
        if self.results_list.count() > 0:
            self.results_list.setCurrentRow(0)

    def _activate_item(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(data, tuple) and len(data) == 2:
            kind, payload = str(data[0]), str(data[1])
            if kind == "terminal_symbol":
                self.terminalSymbolRequested.emit(payload)
            else:
                self.commandChosen.emit(kind, payload)
            self.accept()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.query_input and event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if event.key() == Qt.Key.Key_Down:
                row = self.results_list.currentRow()
                if row + 1 < self.results_list.count():
                    self.results_list.setCurrentRow(row + 1)
                return True
            if event.key() == Qt.Key.Key_Up:
                row = self.results_list.currentRow()
                if row > 0:
                    self.results_list.setCurrentRow(row - 1)
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                current = self.results_list.currentItem()
                if current is not None:
                    self._activate_item(current)
                return True
        return super().eventFilter(watched, event)

    def exec_palette(self, signals: list[dict[str, Any]] | None = None) -> None:
        self.populate(signals)
        self.query_input.setFocus()
        self.exec()
