"""Dockable Interactive Guided Mini-Labs widget for Ohmbench."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDockWidget,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.themes import ThemeMode, get_theme_palette, resolve_theme_mode
from circuitsim.engine.guided_labs import (
    GUIDED_LABS,
    LabCheckResult,
    get_guided_lab,
)


class GuidedLabsDock(QDockWidget):
    """Interactive step-by-step Guided Mini-Labs dock widget."""

    load_starter_requested = Signal(str)
    check_circuit_requested = Signal(str)

    def __init__(
        self,
        *,
        theme: ThemeMode = ThemeMode.DARK,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("Guided Labs", parent)
        self.setObjectName("GuidedLabsDock")
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea
            | Qt.DockWidgetArea.RightDockWidgetArea
            | Qt.DockWidgetArea.BottomDockWidgetArea
        )
        self._theme: ThemeMode = resolve_theme_mode(theme)
        self._hint_idx: int = 0

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        root_w = QWidget(scroll)
        root = QVBoxLayout(root_w)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        self.lab_combo = QComboBox(root_w)
        for lab in GUIDED_LABS:
            self.lab_combo.addItem(lab.title, lab.id)
        self.lab_combo.currentIndexChanged.connect(self._on_lab_changed)
        root.addWidget(self.lab_combo)

        self.objective_lbl = QLabel("", root_w)
        self.objective_lbl.setWordWrap(True)
        root.addWidget(self.objective_lbl)

        self.steps_lbl = QLabel("", root_w)
        self.steps_lbl.setWordWrap(True)
        root.addWidget(self.steps_lbl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.btn_load_starter = QPushButton("Load Starter Circuit", root_w)
        self.btn_load_starter.clicked.connect(
            lambda: self.load_starter_requested.emit(self.current_lab_id())
        )
        self.btn_show_hint = QPushButton("Show Hint", root_w)
        self.btn_show_hint.clicked.connect(self._reveal_next_hint)
        btn_row.addWidget(self.btn_load_starter)
        btn_row.addWidget(self.btn_show_hint)
        root.addLayout(btn_row)

        self.hint_lbl = QLabel("", root_w)
        self.hint_lbl.setWordWrap(True)
        self.hint_lbl.hide()
        root.addWidget(self.hint_lbl)

        self.btn_check = QPushButton("Check My Circuit", root_w)
        self.btn_check.setObjectName("GuidedLabCheckBtn")
        self.btn_check.clicked.connect(
            lambda: self.check_circuit_requested.emit(self.current_lab_id())
        )
        root.addWidget(self.btn_check)

        self.result_lbl = QLabel("", root_w)
        self.result_lbl.setWordWrap(True)
        self.result_lbl.hide()
        root.addWidget(self.result_lbl)
        root.addStretch(1)

        scroll.setWidget(root_w)
        self.setWidget(scroll)
        self._on_lab_changed(0)
        self.set_theme(self._theme)

    def current_lab_id(self) -> str:
        return str(self.lab_combo.currentData() or GUIDED_LABS[0].id)

    def _on_lab_changed(self, _index: int) -> None:
        lab = get_guided_lab(self.current_lab_id())
        self._hint_idx = 0
        self.objective_lbl.setText(f"[{lab.difficulty}] {lab.objective}")
        self.steps_lbl.setText("\n".join(lab.steps))
        self.hint_lbl.clear()
        self.hint_lbl.hide()
        self.result_lbl.clear()
        self.result_lbl.hide()

    def _reveal_next_hint(self) -> None:
        lab = get_guided_lab(self.current_lab_id())
        if not lab.hints:
            return
        self._hint_idx = min(len(lab.hints), self._hint_idx + 1)
        shown = "\n".join(f"Hint {i + 1}: {h}" for i, h in enumerate(lab.hints[: self._hint_idx]))
        self.hint_lbl.setText(shown)
        self.hint_lbl.show()

    def set_check_result(self, result: LabCheckResult) -> None:
        status_hdr = (
            f"PASSED ({result.score_pct}%) — {result.summary}"
            if result.passed
            else f"NEEDS WORK ({result.score_pct}%) — {result.summary}"
        )
        lines = [status_hdr]
        for ok, msg in result.checks:
            mark = "[PASS]" if ok else "[FAIL]"
            lines.append(f"  {mark} {msg}")
        self.result_lbl.setText("\n".join(lines))
        tp = get_theme_palette(self._theme)
        fg = "#3FB950" if result.passed else ("#FFA726" if tp.is_dark else "#B45309")
        self.result_lbl.setStyleSheet(f"color: {fg}; font-weight: 600; font-size: 8.5pt;")
        self.result_lbl.show()

    def set_theme(self, theme: ThemeMode | str) -> None:
        self._theme = resolve_theme_mode(theme)
        tp = get_theme_palette(self._theme)
        self.setStyleSheet(
            f"""
            QWidget {{ background-color: {tp.ui_bg_panel}; color: {tp.ui_text}; }}
            QComboBox {{
                background-color: {tp.ui_bg_card};
                color: {tp.ui_text};
                border: 1px solid {tp.ui_border};
                border-radius: 6px;
                padding: 4px 6px;
            }}
            QPushButton {{
                background-color: {tp.ui_bg_card};
                color: {tp.ui_text};
                border: 1px solid {tp.ui_border};
                border-radius: 6px;
                padding: 5px 10px;
                font-weight: 600;
            }}
            QPushButton#GuidedLabCheckBtn {{
                background-color: {tp.run_bg};
                border-color: {tp.run_bg};
                color: #FFFFFF;
            }}
            """
        )
        self.objective_lbl.setStyleSheet(f"color: {tp.accent}; font-weight: 600; font-size: 9pt;")
        self.steps_lbl.setStyleSheet(f"color: {tp.ui_text}; font-size: 8.5pt;")
        self.hint_lbl.setStyleSheet(f"color: {tp.ui_text_muted}; font-size: 8.5pt;")
