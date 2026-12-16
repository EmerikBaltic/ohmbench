"""Movable, editable Schematic Sticky Note item (`T` / Place > Text Note)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGraphicsItem,
    QGraphicsObject,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from circuitsim.io.circ_serializer import NoteSpec

NOTE_COLORS: dict[str, tuple[str, str, str, str]] = {
    # key: (label, bg_hex, border_hex, text_hex)
    "amber": ("Amber", "#FEF3C7", "#D97706", "#78350F"),
    "blue": ("Blue", "#DBEAFE", "#2563EB", "#1E3A8A"),
    "green": ("Green", "#DCFCE7", "#16A34A", "#14532D"),
    "slate": ("Slate", "#E2E8F0", "#475569", "#0F172A"),
}


class NoteEditDialog(QDialog):
    """Compact modal editor for a `SchematicNoteItem`."""

    def __init__(
        self,
        text: str,
        color_key: str = "amber",
        font_size: int = 11,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit Schematic Note")
        self.setMinimumSize(360, 240)

        root = QVBoxLayout(self)
        form = QFormLayout()

        self.color_combo = QComboBox(self)
        self.color_combo.setObjectName("note_color_combo")
        for key, (label, _bg, _bd, _fg) in NOTE_COLORS.items():
            self.color_combo.addItem(label, key)
        c_idx = self.color_combo.findData(color_key.lower())
        self.color_combo.setCurrentIndex(c_idx if c_idx >= 0 else 0)
        form.addRow("Color:", self.color_combo)

        self.font_size_spin = QSpinBox(self)
        self.font_size_spin.setObjectName("note_font_size_spin")
        self.font_size_spin.setRange(8, 24)
        self.font_size_spin.setValue(max(8, min(24, int(font_size))))
        self.font_size_spin.setSuffix(" pt")
        form.addRow("Font Size:", self.font_size_spin)
        root.addLayout(form)

        self.text_edit = QPlainTextEdit(text, self)
        self.text_edit.setObjectName("note_text_edit")
        root.addWidget(self.text_edit, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def values(self) -> tuple[str, str, int]:
        return (
            self.text_edit.toPlainText().strip() or "Note",
            str(self.color_combo.currentData() or "amber"),
            int(self.font_size_spin.value()),
        )


class SchematicNoteItem(QGraphicsObject):
    """Draggable, selectable colored annotation note on `CircuitScene`."""

    note_changed = Signal()

    def __init__(
        self,
        text: str = "Double-click to edit note",
        *,
        color_key: str = "amber",
        font_size: int = 11,
        pos_px: tuple[float, float] = (0.0, 0.0),
        parent: QGraphicsItem | None = None,
    ) -> None:
        super().__init__(parent)
        self.text: str = str(text or "Note")
        norm_color = str(color_key or "amber").strip().lower()
        self.color_key: str = norm_color if norm_color in NOTE_COLORS else "amber"
        self.font_size: int = max(8, min(24, int(font_size)))
        self._rect = QRectF(0.0, 0.0, 160.0, 54.0)
        self.setPos(float(pos_px[0]), float(pos_px[1]))
        self.setZValue(15.0)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self._recompute_bounds()

    def _recompute_bounds(self) -> None:
        self.prepareGeometryChange()
        font = QFont("Segoe UI", self.font_size)
        fm = QFontMetricsF(font)
        lines = (self.text or "Note").splitlines() or ["Note"]
        max_w = max(fm.horizontalAdvance(line) for line in lines)
        w = max(140.0, min(360.0, max_w + 30.0))
        h = max(48.0, len(lines) * fm.lineSpacing() + 20.0)
        self._rect = QRectF(0.0, 0.0, w, h)

    def apply_edit(self, text: str, color_key: str = "amber", font_size: int = 11) -> None:
        """Update note contents and appearance (usable non-blockingly in tests)."""
        self.text = str(text).strip() or "Note"
        c = str(color_key or "amber").strip().lower()
        self.color_key = c if c in NOTE_COLORS else "amber"
        self.font_size = max(8, min(24, int(font_size)))
        self._recompute_bounds()
        self.update()
        self.note_changed.emit()

    def to_note_spec(self) -> NoteSpec:
        p = self.pos()
        return NoteSpec(
            text=self.text,
            pos_px=(float(p.x()), float(p.y())),
            color=self.color_key,
            font_size=int(self.font_size),
        )

    def boundingRect(self) -> QRectF:  # type: ignore[override]
        return self._rect.adjusted(-3.0, -3.0, 3.0, 3.0)

    def paint(self, painter: QPainter, option: Any, widget: QWidget | None = None) -> None:  # type: ignore[override]
        _ = (option, widget)
        _lbl, bg_hex, bd_hex, fg_hex = NOTE_COLORS.get(self.color_key, NOTE_COLORS["amber"])
        r = self._rect

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        fold = 12.0
        path = QPainterPath()
        path.moveTo(r.left(), r.top())
        path.lineTo(r.right() - fold, r.top())
        path.lineTo(r.right(), r.top() + fold)
        path.lineTo(r.right(), r.bottom())
        path.lineTo(r.left(), r.bottom())
        path.closeSubpath()

        painter.setBrush(QBrush(QColor(bg_hex)))
        pen_color = QColor("#38BDF8") if self.isSelected() else QColor(bd_hex)
        painter.setPen(QPen(pen_color, 2.2 if self.isSelected() else 1.4))
        painter.drawPath(path)

        # Left color bar + corner fold triangle
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(bd_hex))
        painter.drawRect(QRectF(r.left(), r.top(), 4.5, r.height()))
        fold_poly = QPainterPath()
        fold_poly.moveTo(r.right() - fold, r.top())
        fold_poly.lineTo(r.right() - fold, r.top() + fold)
        fold_poly.lineTo(r.right(), r.top() + fold)
        fold_poly.closeSubpath()
        painter.setBrush(QColor(bd_hex).lighter(125))
        painter.drawPath(fold_poly)

        painter.setPen(QColor(fg_hex))
        painter.setFont(QFont("Segoe UI", self.font_size))
        painter.drawText(
            r.adjusted(12.0, 8.0, -10.0, -8.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            self.text,
        )
        painter.restore()

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value: Any) -> Any:  # type: ignore[override]
        res = super().itemChange(change, value)
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and self.scene() is not None:
            sc = self.scene()
            if hasattr(sc, "circuit_modified"):
                sc.circuit_modified.emit()  # type: ignore[attr-defined]
        return res

    def mouseDoubleClickEvent(self, event) -> None:  # type: ignore[override]
        dlg = NoteEditDialog(self.text, self.color_key, self.font_size)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            txt, col, fs = dlg.values()
            self.apply_edit(txt, col, fs)
        event.accept()


AnnotationItem = SchematicNoteItem
