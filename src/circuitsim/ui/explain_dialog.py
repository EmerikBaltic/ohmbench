"""Theme-aware 'Explain This Circuit' offline topology analysis dialog."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.themes import ThemeMode, get_theme_palette, resolve_theme_mode
from circuitsim.engine.circuit_explainer import CircuitExplanation


class CircuitExplainerDialog(QDialog):
    """Display structured plain-English topology stages and key equations."""

    def __init__(
        self,
        explanation: CircuitExplanation,
        *,
        theme: ThemeMode = ThemeMode.DARK,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Explain This Circuit")
        self.setMinimumSize(540, 400)
        self._theme: ThemeMode = resolve_theme_mode(theme)
        self._cards: list[tuple[QFrame, QLabel, QLabel, QLabel]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        self.summary_lbl = QLabel(explanation.summary, self)
        self.summary_lbl.setWordWrap(True)
        root.addWidget(self.summary_lbl)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget(scroll)
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(8)

        for blk in explanation.blocks:
            card = QFrame(body)
            card.setObjectName("ExplainerBlockCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(4)
            parts = ", ".join(blk.components)
            hdr = QLabel(f"{blk.title}  [{blk.category}]  —  {parts}", card)
            hdr.setWordWrap(True)
            exp = QLabel(blk.explanation, card)
            exp.setWordWrap(True)
            fm = QLabel(f"Formula: {blk.formula}" if blk.formula else "", card)
            fm.setWordWrap(True)
            fm.setVisible(bool(blk.formula))
            cl.addWidget(hdr)
            cl.addWidget(exp)
            cl.addWidget(fm)
            body_lay.addWidget(card)
            self._cards.append((card, hdr, exp, fm))

        if explanation.operating_notes:
            self.notes_lbl = QLabel("\n".join(explanation.operating_notes), body)
            self.notes_lbl.setWordWrap(True)
            body_lay.addWidget(self.notes_lbl)
        else:
            self.notes_lbl = QLabel("", body)
            self.notes_lbl.hide()

        body_lay.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_close = QPushButton("Close", self)
        self.btn_close.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_close)
        root.addLayout(btn_row)

        self.set_theme(self._theme)

    def set_theme(self, theme: ThemeMode | str) -> None:
        self._theme = resolve_theme_mode(theme)
        tp = get_theme_palette(self._theme)
        self.setStyleSheet(
            f"""
            QDialog {{ background-color: {tp.ui_bg_panel}; color: {tp.ui_text}; }}
            QFrame#ExplainerBlockCard {{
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
        self.summary_lbl.setStyleSheet(f"color: {tp.ui_text}; font-size: 10pt; font-weight: 700;")
        self.notes_lbl.setStyleSheet(f"color: {tp.ui_text_muted}; font-size: 8.5pt;")
        for _card, hdr, exp, fm in self._cards:
            hdr.setStyleSheet(f"color: {tp.accent}; font-weight: 700; font-size: 9pt; border: none;")
            exp.setStyleSheet(f"color: {tp.ui_text}; font-size: 9pt; border: none;")
            fm.setStyleSheet(f"color: {tp.ui_text_muted}; font-family: Consolas, monospace; font-size: 8.5pt; border: none;")
