"""Quick workspace and action command palette (Ctrl+K)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from praecursor.desktop.navigation import ROUTES
from praecursor.desktop.theme import COLORS


@dataclass(frozen=True)
class PaletteEntry:
    """Selectable action inside the command palette."""

    kind: str  # "route" | "symbol" | "action"
    payload: str
    label: str
    hint: str
    search_text: str


class CommandPalette(QDialog):
    """Lightweight monochrome command palette for jumping to workspaces, symbols, or safe actions."""

    commandChosen = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Quick Switcher")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setMinimumWidth(520)
        self.setMaximumHeight(420)
        self.setAccessibleName("Quick Switcher command palette")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        card = QFrame()
        card.setObjectName("paletteCard")
        card.setStyleSheet(
            f"#paletteCard {{ background-color: {COLORS['surface_raised']}; "
            f"border: 1px solid {COLORS['control_border']}; border-radius: 10px; }}"
        )
        outer.addWidget(card)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 14, 14, 12)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Quick Switcher")
        title.setProperty("role", "sectionTitle")
        hint = QLabel("Enter to open · Esc to close")
        hint.setProperty("role", "muted")
        header.addWidget(title)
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
        self.results_list.itemActivated.connect(self._activate_item)
        layout.addWidget(self.results_list)

        self._entries: list[PaletteEntry] = []

    def populate(self, signals: list[dict[str, Any]] | None = None) -> None:
        entries: list[PaletteEntry] = []
        for route in ROUTES:
            entries.append(
                PaletteEntry(
                    kind="route",
                    payload=route.route_id,
                    label=f"Go to {route.label}",
                    hint=route.shortcut,
                    search_text=f"{route.label} {route.route_id} {route.description}".lower(),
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
        self._entries = entries
        self.query_input.clear()
        self._apply_filter("")

    def _apply_filter(self, text: str) -> None:
        needle = text.strip().lower()
        self.results_list.clear()
        matches = [e for e in self._entries if not needle or needle in e.search_text]
        for entry in matches[:40]:
            item = QListWidgetItem(f"{entry.label}   [{entry.hint}]")
            item.setData(Qt.ItemDataRole.UserRole, (entry.kind, entry.payload))
            self.results_list.addItem(item)
        if self.results_list.count() > 0:
            self.results_list.setCurrentRow(0)

    def _activate_item(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(data, tuple) and len(data) == 2:
            self.commandChosen.emit(str(data[0]), str(data[1]))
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
