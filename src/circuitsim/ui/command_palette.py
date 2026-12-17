"""Command Palette (`Ctrl+K`) fuzzy search modal and Keyboard Shortcuts Cheat Sheet (`?` / `F1`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.themes import ThemeMode, get_theme_palette, resolve_theme_mode


@dataclass(frozen=True)
class CommandEntry:
    """Searchable command entry displayed inside `CommandPaletteDialog`."""

    id: str
    title: str
    category: str
    shortcut: str = ""
    keywords: tuple[str, ...] = ()
    callback: Callable[[], None] | None = None


def _fuzzy_score(query: str, text: str) -> int:
    """Return >0 relevance score if `query` matches `text` cleanly (exact, substring, or ordered subsequence)."""
    q = query.strip().lower()
    if not q:
        return 1
    t = text.lower()
    if t == q:
        return 1000
    if t.startswith(q):
        return 800
    if q in t:
        return 600 - t.index(q)
    # Ordered subsequence match across characters
    ti = 0
    matched = 0
    gaps = 0
    for ch in q:
        if ch.isspace():
            continue
        pos = t.find(ch, ti)
        if pos < 0:
            return 0
        gaps += pos - ti
        ti = pos + 1
        matched += 1
    if matched == 0:
        return 1
    return max(10, 300 - gaps)


def filter_command_entries(
    entries: Sequence[CommandEntry],
    query: str,
) -> list[CommandEntry]:
    """Filter and rank `entries` for `query` cleanly in pure Python."""
    q = query.strip()
    if not q:
        return list(entries)
    scored: list[tuple[int, int, CommandEntry]] = []
    for idx, entry in enumerate(entries):
        kw = " ".join(entry.keywords)
        hay = f"{entry.title} {entry.category} {kw}"
        s = max(
            _fuzzy_score(q, entry.title) * 2,
            _fuzzy_score(q, hay),
        )
        if s > 0:
            if entry.category in ("IC / Custom Chip", "Part Catalog"):
                s = max(1, s - 20)
            scored.append((s, -idx, entry))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [item[2] for item in scored]


class _CommandSearchLineEdit(QLineEdit):
    """QLineEdit forwarding Up/Down arrow navigation to the command palette list."""

    up_pressed = Signal()
    down_pressed = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        if event.key() == Qt.Key.Key_Up:
            self.up_pressed.emit()
            return
        if event.key() == Qt.Key.Key_Down:
            self.down_pressed.emit()
            return
        super().keyPressEvent(event)


class CommandPaletteDialog(QDialog):
    """Centered floating fuzzy-search Command Palette (`Ctrl+K`)."""

    command_executed = Signal(str)

    def __init__(
        self,
        entries: Sequence[CommandEntry],
        *,
        theme: ThemeMode = ThemeMode.DARK,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Command Palette")
        self.setMinimumSize(560, 380)
        self._entries: list[CommandEntry] = list(entries)
        self._filtered: list[CommandEntry] = []
        self._theme: ThemeMode = resolve_theme_mode(theme)
        self._last_executed_id: str = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        self.search_input = _CommandSearchLineEdit(self)
        self.search_input.setPlaceholderText("Type a command, component, example, or SPICE analysis...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._refresh_results)
        self.search_input.returnPressed.connect(self.execute_selected)
        self.search_input.up_pressed.connect(lambda: self._move_selection(-1))
        self.search_input.down_pressed.connect(lambda: self._move_selection(+1))
        root.addWidget(self.search_input)

        self.results_list = QListWidget(self)
        self.results_list.itemActivated.connect(lambda _it: self.execute_selected())
        self.results_list.itemDoubleClicked.connect(lambda _it: self.execute_selected())
        root.addWidget(self.results_list, 1)

        self.hint_lbl = QLabel("Enter to run  ·  ↑/↓ to navigate  ·  Esc to close", self)
        root.addWidget(self.hint_lbl)

        self._refresh_results()
        self.set_theme(self._theme)

    @property
    def last_executed_id(self) -> str:
        return self._last_executed_id

    def set_theme(self, theme: ThemeMode | str) -> None:
        self._theme = resolve_theme_mode(theme)
        tp = get_theme_palette(self._theme)
        self.setStyleSheet(
            f"""
            QDialog {{ background-color: {tp.ui_bg_panel}; color: {tp.ui_text}; }}
            QLineEdit, QListWidget {{
                background-color: {tp.ui_bg_card};
                color: {tp.ui_text};
                border: 1px solid {tp.ui_border};
                border-radius: 6px;
                padding: 5px 8px;
                font-size: 9.5pt;
            }}
            QListWidget::item {{
                padding: 5px 6px;
            }}
            QListWidget::item:selected {{
                background-color: {tp.selection_accent};
                color: #FFFFFF;
                border-radius: 4px;
            }}
            """
        )
        self.hint_lbl.setStyleSheet(f"color: {tp.ui_text_muted}; font-size: 8pt;")

    def _move_selection(self, delta: int) -> None:
        count = self.results_list.count()
        if count <= 0:
            return
        row = self.results_list.currentRow()
        nxt = max(0, min(count - 1, (row if row >= 0 else 0) + delta))
        self.results_list.setCurrentRow(nxt)

    def _refresh_results(self) -> None:
        self._filtered = filter_command_entries(self._entries, self.search_input.text())[:80]
        self.results_list.clear()
        for entry in self._filtered:
            sc_txt = f"   [{entry.shortcut}]" if entry.shortcut else ""
            item = QListWidgetItem(f"[{entry.category}]  {entry.title}{sc_txt}")
            item.setData(Qt.ItemDataRole.UserRole, entry.id)
            self.results_list.addItem(item)
        if self.results_list.count() > 0:
            self.results_list.setCurrentRow(0)

    def execute_selected(self) -> bool:
        row = self.results_list.currentRow()
        if row < 0 or row >= len(self._filtered):
            return False
        entry = self._filtered[row]
        self._last_executed_id = entry.id
        self.accept()
        if entry.callback is not None:
            entry.callback()
        self.command_executed.emit(entry.id)
        return True


SHORTCUT_SECTIONS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "File & Project",
        (
            ("Ctrl+N", "New Circuit"),
            ("Ctrl+O", "Open Circuit (.circ / .ohm)"),
            ("Ctrl+S", "Save Circuit"),
            ("Ctrl+K", "Open Command Palette"),
        ),
    ),
    (
        "Editing & Wiring",
        (
            ("Space", "Quick Place Search"),
            ("W", "Toggle Wire Tool (or drag directly from any pin)"),
            ("R / Ctrl+R", "Rotate 90° CW"),
            ("F", "Flip Horizontal"),
            ("Ctrl+D / Alt+Drag", "Duplicate Selection / Clone-Drag"),
            ("N", "Set Net Label"),
            ("T", "Add Schematic Text Note / Annotation"),
            ("Esc", "Cancel Active Tool / Mode"),
        ),
    ),
    (
        "Simulation & Probing",
        (
            ("F5", "Run / Resume Simulation"),
            ("F6", "Pause Simulation"),
            ("Shift+F5 / F7", "Stop Simulation"),
            ("Shift + MouseWheel", "Live Nudge Hovered Component Value"),
            ("Alt + Click (Probe)", "Set Differential Probe ΔV Reference"),
            ("Ctrl+Shift+G", "Pro SPICE Analyses Setup"),
        ),
    ),
    (
        "View & Navigation",
        (
            ("Ctrl+0", "Zoom to Fit"),
            ("F8", "Toggle Problems Dock"),
            ("? / F1", "Keyboard Shortcuts Cheat Sheet"),
        ),
    ),
)


class ShortcutCheatSheetDialog(QDialog):
    """Categorized keyboard shortcut reference dialog (`?` / `F1`)."""

    def __init__(
        self,
        *,
        theme: ThemeMode = ThemeMode.DARK,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Keyboard Shortcuts Cheat Sheet")
        self.setMinimumSize(540, 420)
        self._theme: ThemeMode = resolve_theme_mode(theme)
        self._cards: list[tuple[QFrame, QLabel, list[tuple[QLabel, QLabel]]]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget(scroll)
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(8)

        for sec_title, rows in SHORTCUT_SECTIONS:
            card = QFrame(body)
            card.setObjectName("ShortcutCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(4)
            hdr = QLabel(sec_title, card)
            cl.addWidget(hdr)
            pair_labels: list[tuple[QLabel, QLabel]] = []
            for key_str, desc_str in rows:
                r = QHBoxLayout()
                k_lbl = QLabel(key_str, card)
                k_lbl.setMinimumWidth(145)
                d_lbl = QLabel(desc_str, card)
                d_lbl.setWordWrap(True)
                r.addWidget(k_lbl)
                r.addWidget(d_lbl, 1)
                cl.addLayout(r)
                pair_labels.append((k_lbl, d_lbl))
            bl.addWidget(card)
            self._cards.append((card, hdr, pair_labels))

        bl.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_close = QPushButton("Close", self)
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        root.addLayout(btn_row)
        self.set_theme(self._theme)

    def set_theme(self, theme: ThemeMode | str) -> None:
        self._theme = resolve_theme_mode(theme)
        tp = get_theme_palette(self._theme)
        self.setStyleSheet(
            f"""
            QDialog {{ background-color: {tp.ui_bg_panel}; color: {tp.ui_text}; }}
            QFrame#ShortcutCard {{
                background-color: {tp.ui_bg_card};
                border: 1px solid {tp.ui_border};
                border-radius: 8px;
            }}
            QPushButton {{
                background-color: {tp.ui_bg_card};
                color: {tp.ui_text};
                border: 1px solid {tp.ui_border};
                border-radius: 6px;
                padding: 5px 14px;
                font-weight: 600;
            }}
            """
        )
        for _card, hdr, pairs in self._cards:
            hdr.setStyleSheet(f"color: {tp.accent}; font-weight: 700; font-size: 9.5pt; border: none;")
            for k_lbl, d_lbl in pairs:
                k_lbl.setStyleSheet(f"color: {tp.ui_text}; font-family: Consolas, monospace; font-weight: 600; font-size: 8.5pt; border: none;")
                d_lbl.setStyleSheet(f"color: {tp.ui_text_muted}; font-size: 8.5pt; border: none;")
