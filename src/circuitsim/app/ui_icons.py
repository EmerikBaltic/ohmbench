"""Resolution-independent 3x HiDPI vector monochrome icon generator for Ohmbench."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF


def _qcolor(color: str | QColor) -> QColor:
    return QColor(color) if not isinstance(color, QColor) else QColor(color)


def make_theme_swatch_icon(
    canvas_hex: str,
    stroke_hex: str,
    accent_hex: str,
    size: int = 14,
) -> QIcon:
    """Render a crisp 3x DPR dual-tone circular swatch dot for theme selection."""
    dpr = 3.0
    px = max(1, int(round(size * dpr)))
    pm = QPixmap(px, px)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    r = size / 2.0 - 1.4
    center = QPointF(size / 2.0, size / 2.0)
    p.setPen(QPen(QColor(stroke_hex), 1.3))
    p.setBrush(QColor(canvas_hex))
    p.drawEllipse(center, r, r)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(accent_hex))
    p.drawEllipse(center, max(2.0, r * 0.44), max(2.0, r * 0.44))
    p.end()
    return QIcon(pm)


def make_ui_icon(
    name: str,
    color: str | QColor,
    size: int = 18,
    accent: str | QColor | None = None,
) -> QIcon:
    """Render a crisp 3x DPR monochrome vector icon via `QPainterPath`."""
    dpr = 3.0
    s = max(12, int(size))
    px = int(round(s * dpr))
    pm = QPixmap(px, px)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(s / 18.0, s / 18.0)

    fg = _qcolor(color)
    acc = _qcolor(accent) if accent is not None else QColor(fg)
    pen = QPen(fg, 1.55, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    acc_pen = QPen(acc, 1.55, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    key = str(name).strip().lower()
    if key == "new":
        page = QPainterPath(QPointF(4.0, 2.5))
        page.lineTo(QPointF(10.5, 2.5))
        page.lineTo(QPointF(14.0, 6.0))
        page.lineTo(QPointF(14.0, 15.5))
        page.lineTo(QPointF(4.0, 15.5))
        page.closeSubpath()
        p.drawPath(page)
        p.drawLine(QPointF(10.5, 2.5), QPointF(10.5, 6.0))
        p.drawLine(QPointF(10.5, 6.0), QPointF(14.0, 6.0))
        p.setPen(acc_pen)
        p.drawLine(QPointF(9.0, 8.2), QPointF(9.0, 12.8))
        p.drawLine(QPointF(6.7, 10.5), QPointF(11.3, 10.5))

    elif key == "open":
        folder = QPainterPath(QPointF(2.5, 5.0))
        folder.lineTo(QPointF(7.0, 5.0))
        folder.lineTo(QPointF(8.6, 6.8))
        folder.lineTo(QPointF(15.2, 6.8))
        folder.lineTo(QPointF(15.2, 14.5))
        folder.lineTo(QPointF(2.5, 14.5))
        folder.closeSubpath()
        p.drawPath(folder)
        p.setPen(acc_pen)
        p.drawLine(QPointF(4.2, 10.0), QPointF(15.8, 10.0))

    elif key == "save":
        body = QPainterPath(QPointF(3.0, 2.8))
        body.lineTo(QPointF(12.2, 2.8))
        body.lineTo(QPointF(15.0, 5.6))
        body.lineTo(QPointF(15.0, 15.2))
        body.lineTo(QPointF(3.0, 15.2))
        body.closeSubpath()
        p.drawPath(body)
        p.drawRect(QRectF(5.5, 2.8, 5.8, 4.2))
        p.setPen(acc_pen)
        p.drawRect(QRectF(5.3, 10.0, 7.4, 5.2))

    elif key == "undo":
        arc = QPainterPath(QPointF(5.0, 7.0))
        arc.lineTo(QPointF(10.8, 7.0))
        arc.cubicTo(QPointF(14.5, 7.0), QPointF(14.5, 13.5), QPointF(10.2, 13.5))
        arc.lineTo(QPointF(6.0, 13.5))
        p.drawPath(arc)
        p.drawLine(QPointF(6.8, 4.2), QPointF(3.8, 7.0))
        p.drawLine(QPointF(3.8, 7.0), QPointF(6.8, 9.8))

    elif key == "redo":
        arc = QPainterPath(QPointF(13.0, 7.0))
        arc.lineTo(QPointF(7.2, 7.0))
        arc.cubicTo(QPointF(3.5, 7.0), QPointF(3.5, 13.5), QPointF(7.8, 13.5))
        arc.lineTo(QPointF(12.0, 13.5))
        p.drawPath(arc)
        p.drawLine(QPointF(11.2, 4.2), QPointF(14.2, 7.0))
        p.drawLine(QPointF(14.2, 7.0), QPointF(11.2, 9.8))

    elif key == "rotate":
        arc = QPainterPath()
        arc.arcMoveTo(QRectF(3.5, 3.5, 11.0, 11.0), 40.0)
        arc.arcTo(QRectF(3.5, 3.5, 11.0, 11.0), 40.0, 275.0)
        p.drawPath(arc)
        p.drawLine(QPointF(13.8, 4.5), QPointF(13.5, 8.2))
        p.drawLine(QPointF(13.5, 8.2), QPointF(9.8, 7.6))

    elif key == "flip":
        p.setPen(acc_pen)
        p.drawLine(QPointF(9.0, 2.5), QPointF(9.0, 15.5))
        p.setPen(pen)
        left_tri = QPolygonF([QPointF(7.0, 5.0), QPointF(3.0, 9.0), QPointF(7.0, 13.0)])
        right_tri = QPolygonF([QPointF(11.0, 5.0), QPointF(15.0, 9.0), QPointF(11.0, 13.0)])
        p.drawPolygon(left_tri)
        p.setBrush(QBrush(fg))
        p.drawPolygon(right_tri)

    elif key == "wire":
        p.drawLine(QPointF(4.0, 13.5), QPointF(9.0, 13.5))
        p.drawLine(QPointF(9.0, 13.5), QPointF(9.0, 4.5))
        p.drawLine(QPointF(9.0, 4.5), QPointF(14.0, 4.5))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(acc))
        p.drawEllipse(QPointF(4.0, 13.5), 2.1, 2.1)
        p.drawEllipse(QPointF(14.0, 4.5), 2.1, 2.1)

    elif key == "junction":
        p.drawLine(QPointF(2.5, 9.0), QPointF(15.5, 9.0))
        p.drawLine(QPointF(9.0, 2.5), QPointF(9.0, 15.5))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(acc))
        p.drawEllipse(QPointF(9.0, 9.0), 3.0, 3.0)

    elif key == "delete":
        p.drawLine(QPointF(3.5, 5.2), QPointF(14.5, 5.2))
        p.drawLine(QPointF(7.0, 3.2), QPointF(11.0, 3.2))
        p.drawRect(QRectF(4.8, 5.2, 8.4, 9.8))
        p.drawLine(QPointF(7.5, 7.6), QPointF(7.5, 12.6))
        p.drawLine(QPointF(10.5, 7.6), QPointF(10.5, 12.6))

    elif key == "run":
        tri = QPolygonF([QPointF(5.0, 3.5), QPointF(14.5, 9.0), QPointF(5.0, 14.5)])
        p.setPen(QPen(fg, 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(QBrush(fg))
        p.drawPolygon(tri)

    elif key == "pause":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(fg))
        p.drawRoundedRect(QRectF(4.4, 3.8, 3.2, 10.4), 0.9, 0.9)
        p.drawRoundedRect(QRectF(10.4, 3.8, 3.2, 10.4), 0.9, 0.9)

    elif key == "stop":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(fg))
        p.drawRoundedRect(QRectF(4.2, 4.2, 9.6, 9.6), 1.4, 1.4)

    elif key == "probe":
        p.drawLine(QPointF(3.0, 15.0), QPointF(9.8, 8.2))
        p.drawLine(QPointF(9.8, 8.2), QPointF(13.2, 4.8))
        p.setPen(acc_pen)
        p.drawEllipse(QPointF(13.5, 4.5), 2.1, 2.1)
        wave = QPainterPath(QPointF(8.0, 14.0))
        wave.lineTo(QPointF(10.2, 14.0))
        wave.lineTo(QPointF(11.6, 11.4))
        wave.lineTo(QPointF(13.4, 15.6))
        wave.lineTo(QPointF(14.8, 13.5))
        wave.lineTo(QPointF(16.2, 13.5))
        p.drawPath(wave)

    elif key == "calculators":
        p.drawRoundedRect(QRectF(3.5, 2.5, 11.0, 13.0), 1.8, 1.8)
        p.setPen(acc_pen)
        p.drawRect(QRectF(5.3, 4.2, 7.4, 2.8))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(fg))
        for ry in (9.0, 11.4, 13.6):
            for cx in (6.1, 9.0, 11.9):
                p.drawEllipse(QPointF(cx, ry), 0.95, 0.95)

    elif key == "grapher":
        # Clean XY axes + accent frequency/response curve + cursor tick
        p.drawLine(QPointF(3.2, 2.8), QPointF(3.2, 14.8))
        p.drawLine(QPointF(3.2, 14.8), QPointF(15.2, 14.8))
        p.setPen(acc_pen)
        curve = QPainterPath(QPointF(4.2, 6.2))
        curve.lineTo(QPointF(8.6, 6.2))
        curve.cubicTo(QPointF(11.0, 6.2), QPointF(12.2, 9.2), QPointF(14.8, 13.0))
        p.drawPath(curve)
        p.setPen(QPen(fg, 1.0, Qt.PenStyle.DotLine))
        p.drawLine(QPointF(10.8, 3.4), QPointF(10.8, 14.4))

    elif key == "bom":
        for y in (4.5, 9.0, 13.5):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(acc))
            p.drawEllipse(QPointF(4.2, y), 1.2, 1.2)
            p.setPen(pen)
            p.drawLine(QPointF(7.0, y), QPointF(15.0, y))

    elif key == "theme":
        p.drawEllipse(QPointF(9.0, 9.0), 5.6, 5.6)
        p.setBrush(QBrush(acc))
        p.drawChord(QRectF(3.4, 3.4, 11.2, 11.2), 90 * 16, 180 * 16)

    elif key in ("quick_place", "search"):
        p.drawEllipse(QPointF(7.6, 7.6), 4.6, 4.6)
        p.setPen(acc_pen)
        p.drawLine(QPointF(11.0, 11.0), QPointF(15.2, 15.2))

    elif key == "report":
        p.drawRect(QRectF(4.0, 2.8, 10.0, 12.4))
        p.setPen(acc_pen)
        p.drawLine(QPointF(6.2, 6.2), QPointF(11.8, 6.2))
        p.drawLine(QPointF(6.2, 9.2), QPointF(11.8, 9.2))
        p.drawLine(QPointF(6.2, 12.2), QPointF(9.6, 12.2))

    elif key == "zoom_fit":
        for cx, cy, dx, dy in (
            (3.2, 3.2, 3.4, 3.4),
            (14.8, 3.2, -3.4, 3.4),
            (3.2, 14.8, 3.4, -3.4),
            (14.8, 14.8, -3.4, -3.4),
        ):
            p.drawLine(QPointF(cx, cy), QPointF(cx + dx, cy))
            p.drawLine(QPointF(cx, cy), QPointF(cx, cy + dy))

    else:
        f = QFont("Segoe UI", 8, QFont.Weight.Bold)
        p.setFont(f)
        p.drawText(QRectF(0.0, 0.0, 18.0, 18.0), Qt.AlignmentFlag.AlignCenter, key[:2].upper())

    p.end()
    return QIcon(pm)


def make_wire_color_swatch_icon(
    color_key: str,
    *,
    fallback_hex: str = "#60A5FA",
    border_hex: str = "#64748B",
    size: int = 14,
) -> QIcon:
    """Paint a crisp square wire-color swatch icon (supporting striped `green_yellow` PE)."""
    from circuitsim.wiring.model import WIRE_COLOR_PALETTE, normalize_wire_color

    norm = normalize_wire_color(color_key)
    spec = WIRE_COLOR_PALETTE[norm]
    px = max(10, int(size))
    dpr = 2
    pm = QPixmap(px * dpr, px * dpr)
    pm.setDevicePixelRatio(float(dpr))
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    r = QRectF(1.2, 1.2, float(px) - 2.4, float(px) - 2.4)
    primary = QColor(spec.hex) if spec.hex else QColor(fallback_hex)
    if spec.striped and spec.secondary_hex:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(primary)
        p.drawRoundedRect(r, 2.5, 2.5)
        p.setBrush(QColor(spec.secondary_hex))
        p.drawPolygon(
            QPolygonF(
                [
                    QPointF(r.left() + r.width() * 0.45, r.top()),
                    QPointF(r.right(), r.top()),
                    QPointF(r.left() + r.width() * 0.55, r.bottom()),
                    QPointF(r.left(), r.bottom()),
                ]
            )
        )
        p.setBrush(Qt.BrushStyle.NoBrush)
    else:
        p.setBrush(primary)
    outline_col = QColor(spec.light_outline or spec.dark_halo or border_hex)
    p.setPen(QPen(outline_col, 1.2))
    p.drawRoundedRect(r, 2.5, 2.5)
    p.end()
    return QIcon(pm)
