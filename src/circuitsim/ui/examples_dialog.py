"""Searchable, category-filtered Curated Interactive Examples Gallery dialog."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.themes import ThemeMode, get_theme_palette, resolve_theme_mode
from circuitsim.engine.examples_catalog import (
    EXAMPLES_CATALOG,
    ExampleCircuitEntry,
    get_example_entry,
)


class ExamplesGalleryDialog(QDialog):
    """Browse, filter, and load Ohmbench's 12 curated interactive example circuits."""

    example_selected = Signal(str)

    def __init__(
        self,
        *,
        theme: ThemeMode = ThemeMode.DARK,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Interactive Examples Gallery")
        self.setMinimumSize(680, 440)
        self._theme: ThemeMode = resolve_theme_mode(theme)
        self._chosen_example_id: str = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # Search + Category Filter Row
        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("Search examples (e.g. RC, Divider, Op-Amp, LM7805, Counter)...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._refresh_list)
        top_row.addWidget(self.search_edit, 1)

        self.cat_combo = QComboBox(self)
        self.cat_combo.addItem("All Categories", "All")
        cats = list(dict.fromkeys(e.category for e in EXAMPLES_CATALOG))
        for cat in cats:
            self.cat_combo.addItem(cat, cat)
        self.cat_combo.currentIndexChanged.connect(self._refresh_list)
        top_row.addWidget(self.cat_combo)
        root.addLayout(top_row)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.list_widget = QListWidget(splitter)
        self.list_widget.currentItemChanged.connect(self._on_selection_changed)
        self.list_widget.itemDoubleClicked.connect(lambda _it: self._open_current())

        detail = QWidget(splitter)
        det_lay = QVBoxLayout(detail)
        det_lay.setContentsMargins(10, 4, 4, 4)
        det_lay.setSpacing(8)

        self.title_lbl = QLabel("", detail)
        self.title_lbl.setWordWrap(True)
        det_lay.addWidget(self.title_lbl)

        self.meta_lbl = QLabel("", detail)
        det_lay.addWidget(self.meta_lbl)

        self.desc_lbl = QLabel("", detail)
        self.desc_lbl.setWordWrap(True)
        det_lay.addWidget(self.desc_lbl)

        self.goals_lbl = QLabel("", detail)
        self.goals_lbl.setWordWrap(True)
        det_lay.addWidget(self.goals_lbl)
        det_lay.addStretch(1)

        splitter.addWidget(self.list_widget)
        splitter.addWidget(detail)
        splitter.setSizes([280, 380])
        root.addWidget(splitter, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_close = QPushButton("Cancel", self)
        self.btn_close.clicked.connect(self.reject)
        self.btn_open = QPushButton("Open Example", self)
        self.btn_open.setDefault(True)
        self.btn_open.clicked.connect(self._open_current)
        btn_row.addWidget(self.btn_close)
        btn_row.addWidget(self.btn_open)
        root.addLayout(btn_row)

        self._refresh_list()
        self.set_theme(self._theme)

    @property
    def chosen_example_id(self) -> str:
        return self._chosen_example_id

    def set_theme(self, theme: ThemeMode | str) -> None:
        self._theme = resolve_theme_mode(theme)
        tp = get_theme_palette(self._theme)
        self.setStyleSheet(
            f"""
            QDialog {{ background-color: {tp.ui_bg_panel}; color: {tp.ui_text}; }}
            QLineEdit, QComboBox, QListWidget {{
                background-color: {tp.ui_bg_card};
                color: {tp.ui_text};
                border: 1px solid {tp.ui_border};
                border-radius: 6px;
                padding: 4px 6px;
            }}
            QListWidget::item:selected {{
                background-color: {tp.selection_accent};
                color: #FFFFFF;
                border-radius: 4px;
            }}
            QPushButton {{
                background-color: {tp.ui_bg_card};
                color: {tp.ui_text};
                border: 1px solid {tp.ui_border};
                border-radius: 6px;
                padding: 5px 12px;
                font-weight: 600;
            }}
            QPushButton:default {{
                background-color: {tp.run_bg};
                border-color: {tp.run_bg};
                color: #FFFFFF;
            }}
            """
        )
        self.title_lbl.setStyleSheet(f"color: {tp.ui_text}; font-size: 12pt; font-weight: 700;")
        self.meta_lbl.setStyleSheet(f"color: {tp.accent}; font-size: 8.5pt; font-weight: 600;")
        self.desc_lbl.setStyleSheet(f"color: {tp.ui_text}; font-size: 9.5pt;")
        self.goals_lbl.setStyleSheet(f"color: {tp.ui_text_muted}; font-size: 9pt;")

    def _refresh_list(self) -> None:
        q = self.search_edit.text().strip().lower()
        cat = str(self.cat_combo.currentData() or "All")
        self.list_widget.clear()
        for entry in EXAMPLES_CATALOG:
            if cat != "All" and entry.category != cat:
                continue
            hay = f"{entry.title} {entry.category} {entry.difficulty} {entry.description}".lower()
            if q and q not in hay:
                continue
            it = QListWidgetItem(f"{entry.title}\n[{entry.category} · {entry.difficulty}]")
            it.setData(Qt.ItemDataRole.UserRole, entry.id)
            self.list_widget.addItem(it)
        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)
        else:
            self._show_entry(None)

    def _on_selection_changed(self, current: QListWidgetItem | None, _prev: QListWidgetItem | None) -> None:
        if current is None:
            self._show_entry(None)
            return
        ex_id = str(current.data(Qt.ItemDataRole.UserRole) or "")
        try:
            entry = get_example_entry(ex_id)
        except KeyError:
            entry = None
        self._show_entry(entry)

    def _show_entry(self, entry: ExampleCircuitEntry | None) -> None:
        if entry is None:
            self.title_lbl.setText("No matching examples")
            self.meta_lbl.setText("")
            self.desc_lbl.setText("")
            self.goals_lbl.setText("")
            self.btn_open.setEnabled(False)
            return
        self.btn_open.setEnabled(True)
        self.title_lbl.setText(entry.title)
        self.meta_lbl.setText(f"{entry.category}  ·  {entry.difficulty}")
        self.desc_lbl.setText(entry.description)
        if entry.learning_goals:
            goals = "\n".join(f"• {g}" for g in entry.learning_goals)
            self.goals_lbl.setText(f"What You'll Learn:\n{goals}")
        else:
            self.goals_lbl.setText("")

    def _open_current(self) -> None:
        it = self.list_widget.currentItem()
        if it is None:
            return
        ex_id = str(it.data(Qt.ItemDataRole.UserRole) or "")
        if not ex_id:
            return
        self._chosen_example_id = ex_id
        self.example_selected.emit(ex_id)
        self.accept()
