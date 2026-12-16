"""Draggable, removable on-schematic pinned probe badge (`V`, `I`, or `P`)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsSceneMouseEvent,
    QStyleOptionGraphicsItem,
    QWidget,
)

from circuitsim.app.themes import ThemeMode, ThemePalette, get_theme_palette


class ProbePinItem(QGraphicsObject):
    """Draggable, removable floating live telemetry badge pinned to a node or component."""

    remove_requested = Signal(object)

    def __init__(
        self,
        target_kind: str,  # "node" or "component"
        target_id: str,
        *,
        anchor_pos: QPointF = QPointF(0.0, 0.0),
        title: str = "",
        value_text: str = "--",
        theme: ThemeMode = ThemeMode.DARK,
        parent: QGraphicsItem | None = None,
    ) -> None:
        super().__init__(parent)
        self.target_kind: str = str(target_kind)
        self.target_id: str = str(target_id)
        self.anchor_pos: QPointF = QPointF(anchor_pos)
        self.title: str = str(title or target_id)
        self.value_text: str = str(value_text or "--")
        self.theme: ThemeMode = theme
        self._rect: QRectF = QRectF(0.0, 0.0, 118.0, 24.0)
        self._close_rect: QRectF = QRectF(98.0, 3.0, 16.0, 18.0)

        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
        )
        self.setZValue(90.0)
        self.setPos(anchor_pos + QPointF(10.0, -32.0))
        self._recompute_bounds()

    def set_theme(self, theme: ThemeMode) -> None:
        self.theme = theme
        self.update()

    def set_reading(self, value_text: str, *, title: str | None = None) -> None:
        changed = False
        if title is not None and title != self.title:
            self.title = str(title)
            changed = True
        new_txt = str(value_text or "--")
        if new_txt != self.value_text:
            self.value_text = new_txt
            changed = True
        if changed:
            self._recompute_bounds()
            self.update()

    def _recompute_bounds(self) -> None:
        self.prepareGeometryChange()
        f = QFont("Consolas", 8)
        f.setBold(True)
        fm = QFontMetricsF(f)
        full = f"{self.title}: {self.value_text}"
        w = max(88.0, fm.horizontalAdvance(full) + 32.0)
        h = 22.0
        self._rect = QRectF(0.0, 0.0, w, h)
        self._close_rect = QRectF(w - 18.0, 2.0, 16.0, h - 4.0)

    def boundingRect(self) -> QRectF:
        return self._rect.adjusted(-2.0, -2.0, 2.0, 2.0)

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self.remove_requested.emit(self)
            event.accept()
            return
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._close_rect.adjusted(-2.0, -2.0, 2.0, 2.0).contains(event.pos())
        ):
            self.remove_requested.emit(self)
            event.accept()
            return
        super().mousePressEvent(event)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        _ = (option, widget)
        tp: ThemePalette = get_theme_palette(self.theme)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        bg = QColor(tp.ui_bg_card)
        bd = QColor(tp.selection_accent if self.isSelected() else tp.accent)
        painter.setPen(QPen(bd, 1.3))
        painter.setBrush(QBrush(bg))
        painter.drawRoundedRect(self._rect, 5.0, 5.0)

        f = QFont("Consolas", 8)
        f.setBold(True)
        painter.setFont(f)
        painter.setPen(QColor(tp.ui_text))
        txt_rect = QRectF(7.0, 0.0, max(10.0, self._close_rect.left() - 9.0), self._rect.height())
        painter.drawText(
            txt_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            f"{self.title}: {self.value_text}",
        )

        # Draw crisp subtle close 'x'
        painter.setPen(QPen(QColor(tp.ui_text_muted), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        cx, cy = self._close_rect.center().x(), self._close_rect.center().y()
        painter.drawLine(QPointF(cx - 3.0, cy - 3.0), QPointF(cx + 3.0, cy + 3.0))
        painter.drawLine(QPointF(cx + 3.0, cy - 3.0), QPointF(cx - 3.0, cy + 3.0))
        painter.restore()
