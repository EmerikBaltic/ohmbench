"""Theme-aware Multisim-style Simulation Grapher UI (Phase S2 & S4).

Provides `GrapherPlotWidget` (Linear / Log-X / Log-Y plotting, engineering ticks,
cursor-centered wheel zoom, left-drag pan, double/right-click auto-fit, dual
vertical cursors C1/C2, and 2x HiDPI light/dark PNG rendering), `GrapherTabPage`,
and non-modal `SimulationGrapherDialog` with multi-tab workspace, CSV/PNG export,
and clipboard measurement reporting.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
from typing import Sequence

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.themes import (
    DARK_PALETTE,
    LIGHT_PALETTE,
    ThemeMode,
    ThemePalette,
    get_theme_palette,
    resolve_theme_mode,
)
from circuitsim.engine.ngspice_analyses import (
    AnalysisResult,
    TraceSeries,
    export_analysis_result_csv,
    format_eng,
)


DARK_TRACE_COLORS: tuple[str, ...] = (
    "#38BDF8",
    "#F59E0B",
    "#34D399",
    "#F472B6",
    "#A78BFA",
    "#FB7185",
    "#2DD4BF",
    "#FBBF24",
)

LIGHT_TRACE_COLORS: tuple[str, ...] = (
    "#0284C7",
    "#D97706",
    "#059669",
    "#DB2777",
    "#7C3AED",
    "#DC2626",
    "#0F766E",
    "#B45309",
)


@dataclass(frozen=True)
class GrapherCursorReadout:
    """Instantaneous readout for dual vertical cursors C1 & C2."""

    x1: float
    y1: float
    x2: float
    y2: float
    dx: float
    dy: float
    inv_dx: float
    slope: float
    trace_label: str
    unit_x: str
    unit_y: str


def _nice_linear_ticks(v_min: float, v_max: float, max_ticks: int = 8) -> list[float]:
    span = v_max - v_min
    if not math.isfinite(span) or span <= 0.0:
        return [v_min]
    raw_step = span / max(2, max_ticks - 1)
    mag = 10.0 ** math.floor(math.log10(raw_step))
    norm = raw_step / mag
    if norm <= 1.5:
        step = 1.0 * mag
    elif norm <= 3.0:
        step = 2.0 * mag
    elif norm <= 7.0:
        step = 5.0 * mag
    else:
        step = 10.0 * mag
    first = math.ceil(v_min / step - 1e-9) * step
    ticks: list[float] = []
    val = first
    guard = 0
    while val <= v_max + 1e-9 * step and guard < 64:
        ticks.append(0.0 if abs(val) < 1e-12 * step else float(val))
        val += step
        guard += 1
    return ticks


def _nice_log_ticks(v_min: float, v_max: float) -> tuple[list[float], list[float]]:
    """Return `(major_decade_ticks, minor_subdecade_ticks)` in linear data units (>0)."""
    lo = max(v_min, 1e-30)
    hi = max(lo * 1.01, v_max)
    d_lo = int(math.floor(math.log10(lo)))
    d_hi = int(math.ceil(math.log10(hi)))
    majors: list[float] = []
    minors: list[float] = []
    for d in range(d_lo - 1, d_hi + 2):
        base = 10.0**d
        if lo * 0.999 <= base <= hi * 1.001:
            majors.append(base)
        for m in range(2, 10):
            mv = m * base
            if lo <= mv <= hi:
                minors.append(mv)
    if not majors:
        majors = [lo, hi]
    return majors, minors


def _interp_y_at_x(trace: TraceSeries, x_val: float) -> float:
    if len(trace.x) == 0:
        return 0.0
    if len(trace.x) == 1:
        return float(trace.y[0])
    # Handle sorted or unsorted X cleanly
    if trace.x[0] <= trace.x[-1]:
        return float(np.interp(x_val, trace.x, trace.y))
    return float(np.interp(x_val, trace.x[::-1], trace.y[::-1]))


class GrapherPlotWidget(QWidget):
    """High-DPI interactive X-Y engineering plot canvas with linear/log axes and dual cursors."""

    cursor_changed = Signal(object)

    def __init__(
        self,
        result: AnalysisResult | None = None,
        *,
        theme: ThemeMode | str = ThemeMode.DARK,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setMinimumSize(360, 260)
        self.setMouseTracking(True)
        self._theme_mode: ThemeMode = resolve_theme_mode(theme)
        self._tp: ThemePalette = get_theme_palette(self._theme_mode)

        self._result: AnalysisResult | None = result
        self._visible_flags: list[bool] = []
        self._x_log: bool = bool(result.x_log) if result else False
        self._y_log: bool = bool(result.y_log) if result else False

        # View bounds (linear space when not log; log10 space when *_log is True)
        self._vx_min: float = 0.0
        self._vx_max: float = 1.0
        self._vy_min: float = -1.0
        self._vy_max: float = 1.0

        self._cursors_enabled: bool = True
        self._active_trace_idx: int = 0
        self._c1_x: float = 0.25
        self._c2_x: float = 0.75

        self._drag_mode: str | None = None  # "pan" | "c1" | "c2"
        self._last_mouse_pos: QPointF | None = None

        if result is not None:
            self.set_result(result)

    def set_theme(self, theme: ThemeMode | str) -> None:
        self._theme_mode = resolve_theme_mode(theme)
        self._tp = get_theme_palette(self._theme_mode)
        self.update()

    def result(self) -> AnalysisResult | None:
        return self._result

    def set_result(self, result: AnalysisResult) -> None:
        self._result = result
        self._visible_flags = [bool(t.visible) for t in result.traces]
        self._x_log = bool(result.x_log)
        self._y_log = bool(result.y_log)
        # Prefer first non-mc_runs trace for cursor snapping (e.g. Mean), else 0
        self._active_trace_idx = 0
        for idx, tr in enumerate(result.traces):
            if tr.group != "mc_runs" and tr.visible:
                self._active_trace_idx = idx
                break
        self.auto_fit()
        self._reset_cursors_to_view()
        self.update()

    def set_log_axes(self, x_log: bool, y_log: bool) -> None:
        if self._x_log == bool(x_log) and self._y_log == bool(y_log):
            return
        self._x_log = bool(x_log)
        self._y_log = bool(y_log)
        self.auto_fit()
        self._emit_cursor_readout()
        self.update()

    def is_x_log(self) -> bool:
        return self._x_log

    def is_y_log(self) -> bool:
        return self._y_log

    def set_trace_visible(self, index: int, visible: bool) -> None:
        if 0 <= index < len(self._visible_flags):
            self._visible_flags[index] = bool(visible)
            if index == self._active_trace_idx and not visible:
                for i, flag in enumerate(self._visible_flags):
                    if flag:
                        self._active_trace_idx = i
                        break
            self._emit_cursor_readout()
            self.update()

    def set_all_traces_visible(self, visible: bool) -> None:
        self._visible_flags = [bool(visible)] * len(self._visible_flags)
        self._emit_cursor_readout()
        self.update()

    def set_cursors_enabled(self, enabled: bool) -> None:
        self._cursors_enabled = bool(enabled)
        self._emit_cursor_readout()
        self.update()

    def set_active_trace_index(self, index: int) -> None:
        if self._result and 0 <= index < len(self._result.traces):
            self._active_trace_idx = index
            self._emit_cursor_readout()
            self.update()

    def set_cursor_positions(self, x1: float, x2: float) -> None:
        self._c1_x = float(x1)
        self._c2_x = float(x2)
        self._emit_cursor_readout()
        self.update()

    def get_cursor_readout(self) -> GrapherCursorReadout | None:
        if self._result is None or not self._result.traces:
            return None
        idx = self._active_trace_idx
        if not (0 <= idx < len(self._result.traces)):
            idx = 0
        tr = self._result.traces[idx]
        if len(tr.x) == 0:
            return None
        y1 = _interp_y_at_x(tr, self._c1_x)
        y2 = _interp_y_at_x(tr, self._c2_x)
        dx = self._c2_x - self._c1_x
        dy = y2 - y1
        inv_dx = (1.0 / dx) if abs(dx) > 1e-18 else float("nan")
        slope = (dy / dx) if abs(dx) > 1e-18 else float("nan")
        return GrapherCursorReadout(
            x1=self._c1_x,
            y1=y1,
            x2=self._c2_x,
            y2=y2,
            dx=dx,
            dy=dy,
            inv_dx=inv_dx,
            slope=slope,
            trace_label=tr.label,
            unit_x=tr.unit_x or self._result.x_unit,
            unit_y=tr.unit_y or self._result.y_unit,
        )

    def _emit_cursor_readout(self) -> None:
        ro = self.get_cursor_readout()
        if ro is not None:
            self.cursor_changed.emit(ro)

    def _reset_cursors_to_view(self) -> None:
        if self._x_log:
            x1 = 10.0 ** (self._vx_min + 0.25 * (self._vx_max - self._vx_min))
            x2 = 10.0 ** (self._vx_min + 0.75 * (self._vx_max - self._vx_min))
        else:
            x1 = self._vx_min + 0.25 * (self._vx_max - self._vx_min)
            x2 = self._vx_min + 0.75 * (self._vx_max - self._vx_min)
        self._c1_x = float(x1)
        self._c2_x = float(x2)
        self._emit_cursor_readout()

    def auto_fit(self) -> None:
        if self._result is None or not self._result.traces:
            self._vx_min, self._vx_max = (-1.0, 1.0) if self._x_log else (0.0, 1.0)
            self._vy_min, self._vy_max = (-1.0, 1.0) if self._y_log else (-1.0, 1.0)
            self.update()
            return

        active_traces = [
            tr for i, tr in enumerate(self._result.traces) if i < len(self._visible_flags) and self._visible_flags[i]
        ]
        if not active_traces:
            active_traces = list(self._result.traces)

        xs_all: list[np.ndarray] = []
        ys_all: list[np.ndarray] = []
        for tr in active_traces:
            if len(tr.x) == 0:
                continue
            mask = np.isfinite(tr.x) & np.isfinite(tr.y)
            if self._x_log:
                mask &= tr.x > 0.0
            if self._y_log:
                mask &= tr.y > 0.0
            if np.any(mask):
                xs_all.append(np.log10(tr.x[mask]) if self._x_log else tr.x[mask])
                ys_all.append(np.log10(tr.y[mask]) if self._y_log else tr.y[mask])

        if not xs_all:
            self._vx_min, self._vx_max = (0.0, 1.0)
            self._vy_min, self._vy_max = (-1.0, 1.0)
            self.update()
            return

        x_lo = min(float(np.min(a)) for a in xs_all)
        x_hi = max(float(np.max(a)) for a in xs_all)
        y_lo = min(float(np.min(a)) for a in ys_all)
        y_hi = max(float(np.max(a)) for a in ys_all)

        if x_hi - x_lo < 1e-12:
            pad_x = max(0.5, abs(x_lo) * 0.1)
            x_lo -= pad_x
            x_hi += pad_x
        if y_hi - y_lo < 1e-12:
            pad_y = max(0.5, abs(y_lo) * 0.1)
            y_lo -= pad_y
            y_hi += pad_y
        else:
            pad_y = (y_hi - y_lo) * 0.08
            y_lo -= pad_y
            y_hi += pad_y

        self._vx_min, self._vx_max = x_lo, x_hi
        self._vy_min, self._vy_max = y_lo, y_hi
        self.update()

    def _plot_rect(self, w: float, h: float) -> QRectF:
        left = 74.0
        right = max(left + 60.0, w - 24.0)
        top = 34.0
        bottom = max(top + 60.0, h - 48.0)
        return QRectF(left, top, right - left, bottom - top)

    def _data_to_px(self, x_val: float, y_val: float, rect: QRectF) -> QPointF | None:
        if self._x_log:
            if x_val <= 0.0 or not math.isfinite(x_val):
                return None
            tx = (math.log10(x_val) - self._vx_min) / max(self._vx_max - self._vx_min, 1e-15)
        else:
            if not math.isfinite(x_val):
                return None
            tx = (x_val - self._vx_min) / max(self._vx_max - self._vx_min, 1e-15)

        if self._y_log:
            if y_val <= 0.0 or not math.isfinite(y_val):
                return None
            ty = (math.log10(y_val) - self._vy_min) / max(self._vy_max - self._vy_min, 1e-15)
        else:
            if not math.isfinite(y_val):
                return None
            ty = (y_val - self._vy_min) / max(self._vy_max - self._vy_min, 1e-15)

        px = rect.left() + tx * rect.width()
        py = rect.bottom() - ty * rect.height()
        return QPointF(px, py)

    def _px_to_data_x(self, px: float, rect: QRectF) -> float:
        tx = (px - rect.left()) / max(rect.width(), 1.0)
        vx = self._vx_min + tx * (self._vx_max - self._vx_min)
        return float(10.0**vx) if self._x_log else float(vx)

    def _trace_color(self, idx: int, trace: TraceSeries, tp: ThemePalette) -> QColor:
        if trace.color_hint:
            return QColor(trace.color_hint)
        if trace.label == "Mean":
            return QColor("#F59E0B" if tp.is_dark else "#D97706")
        if trace.label in ("Min Envelope", "Max Envelope"):
            return QColor("#94A3B8" if tp.is_dark else "#475569")
        cycle = DARK_TRACE_COLORS if tp.is_dark else LIGHT_TRACE_COLORS
        c = QColor(cycle[idx % len(cycle)])
        if trace.group == "mc_runs":
            c.setAlpha(75 if tp.is_dark else 85)
        return c

    def _paint_on(self, painter: QPainter, w: float, h: float, tp: ThemePalette) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(QRectF(0.0, 0.0, w, h), QColor(tp.canvas_bg))

        rect = self._plot_rect(w, h)
        # Plot background card subtle distinction
        painter.setPen(QPen(QColor(tp.ui_border), 1.0))
        painter.drawRect(rect)

        font_title = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        font_axis = QFont("Segoe UI", 8)
        painter.setFont(font_title)
        painter.setPen(QColor(tp.ui_text))
        title_str = self._result.title if self._result else "No Analysis Loaded"
        painter.drawText(
            QRectF(rect.left(), 6.0, rect.width(), 22.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title_str,
        )

        # Compute & draw Gridlines + Tick Labels
        painter.setFont(font_axis)
        fm = QFontMetrics(font_axis)
        minor_pen = QPen(QColor(tp.grid_minor), 1.0, Qt.PenStyle.DotLine)
        major_pen = QPen(QColor(tp.grid_major), 1.0)
        text_pen = QPen(QColor(tp.ui_text_muted))

        x_unit = self._result.x_unit if self._result else ""
        y_unit = self._result.y_unit if self._result else ""

        # X ticks
        if self._x_log:
            x_maj, x_min_ticks = _nice_log_ticks(10.0**self._vx_min, 10.0**self._vx_max)
            painter.setPen(minor_pen)
            for xv in x_min_ticks:
                pt = self._data_to_px(xv, 10.0**self._vy_min if self._y_log else self._vy_min, rect)
                if pt is not None and rect.left() <= pt.x() <= rect.right():
                    painter.drawLine(QPointF(pt.x(), rect.top()), QPointF(pt.x(), rect.bottom()))
        else:
            x_maj = _nice_linear_ticks(self._vx_min, self._vx_max, max_ticks=8)

        for xv in x_maj:
            pt = self._data_to_px(xv, 10.0**self._vy_min if self._y_log else self._vy_min, rect)
            if pt is None or not (rect.left() - 1.0 <= pt.x() <= rect.right() + 1.0):
                continue
            painter.setPen(major_pen)
            painter.drawLine(QPointF(pt.x(), rect.top()), QPointF(pt.x(), rect.bottom()))
            painter.setPen(text_pen)
            lbl = format_eng(xv, x_unit, sig_figs=3)
            tw = fm.horizontalAdvance(lbl)
            painter.drawText(
                QPointF(pt.x() - 0.5 * tw, rect.bottom() + 14.0),
                lbl,
            )

        # Y ticks
        if self._y_log:
            y_maj, y_min_ticks = _nice_log_ticks(10.0**self._vy_min, 10.0**self._vy_max)
            painter.setPen(minor_pen)
            for yv in y_min_ticks:
                pt = self._data_to_px(10.0**self._vx_min if self._x_log else self._vx_min, yv, rect)
                if pt is not None and rect.top() <= pt.y() <= rect.bottom():
                    painter.drawLine(QPointF(rect.left(), pt.y()), QPointF(rect.right(), pt.y()))
        else:
            y_maj = _nice_linear_ticks(self._vy_min, self._vy_max, max_ticks=7)

        for yv in y_maj:
            pt = self._data_to_px(10.0**self._vx_min if self._x_log else self._vx_min, yv, rect)
            if pt is None or not (rect.top() - 1.0 <= pt.y() <= rect.bottom() + 1.0):
                continue
            painter.setPen(major_pen)
            painter.drawLine(QPointF(rect.left(), pt.y()), QPointF(rect.right(), pt.y()))
            painter.setPen(text_pen)
            lbl = format_eng(yv, y_unit, sig_figs=3)
            painter.drawText(
                QRectF(4.0, pt.y() - 8.0, rect.left() - 10.0, 16.0),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                lbl,
            )

        # Axis Titles
        painter.setPen(QColor(tp.ui_text))
        if self._result:
            x_title = (
                f"{self._result.x_label} ({self._result.x_unit})"
                if self._result.x_unit
                else self._result.x_label
            )
            painter.drawText(
                QRectF(rect.left(), rect.bottom() + 24.0, rect.width(), 18.0),
                Qt.AlignmentFlag.AlignCenter,
                x_title,
            )

        # Traces clipped inside plot rect
        if self._result:
            painter.save()
            painter.setClipRect(rect)
            for idx, tr in enumerate(self._result.traces):
                if idx < len(self._visible_flags) and not self._visible_flags[idx]:
                    continue
                if len(tr.x) == 0:
                    continue
                color = self._trace_color(idx, tr, tp)
                width = 2.2 if tr.group == "mc_stats" else (1.0 if tr.group == "mc_runs" else 1.8)
                pen_style = (
                    Qt.PenStyle.DashLine
                    if tr.label in ("Min Envelope", "Max Envelope")
                    else Qt.PenStyle.SolidLine
                )
                painter.setPen(QPen(color, width, pen_style))

                if tr.label == "Harmonic Peaks":
                    # Draw lollipop stems for discrete harmonics
                    y_base = rect.bottom()
                    for xv, yv in zip(tr.x, tr.y):
                        pt = self._data_to_px(float(xv), float(yv), rect)
                        if pt is not None:
                            painter.drawLine(QPointF(pt.x(), y_base), pt)
                            painter.setBrush(QBrush(color))
                            painter.drawEllipse(pt, 3.0, 3.0)
                    continue

                path = QPainterPath()
                started = False
                for xv, yv in zip(tr.x, tr.y):
                    pt = self._data_to_px(float(xv), float(yv), rect)
                    if pt is None:
                        started = False
                        continue
                    if not started:
                        path.moveTo(pt)
                        started = True
                    else:
                        path.lineTo(pt)
                painter.drawPath(path)

            # Dual Cursors C1 & C2
            if self._cursors_enabled and self._result.traces:
                idx = min(self._active_trace_idx, len(self._result.traces) - 1)
                active_tr = self._result.traces[idx]
                for tag, cx_val, col_hex in (("C1", self._c1_x, "#38BDF8"), ("C2", self._c2_x, "#F59E0B")):
                    cy_val = _interp_y_at_x(active_tr, cx_val)
                    pt_top = self._data_to_px(cx_val, cy_val, rect)
                    if pt_top is None:
                        # Compute x px cleanly even if y fails log check
                        if self._x_log and cx_val > 0.0:
                            tx = (math.log10(cx_val) - self._vx_min) / max(self._vx_max - self._vx_min, 1e-15)
                        elif not self._x_log:
                            tx = (cx_val - self._vx_min) / max(self._vx_max - self._vx_min, 1e-15)
                        else:
                            continue
                        px_x = rect.left() + tx * rect.width()
                        pt_dot = None
                    else:
                        px_x = pt_top.x()
                        pt_dot = pt_top

                    if rect.left() - 2.0 <= px_x <= rect.right() + 2.0:
                        c_col = QColor(col_hex if tp.is_dark else ("#0284C7" if tag == "C1" else "#D97706"))
                        painter.setPen(QPen(c_col, 1.4, Qt.PenStyle.DashLine))
                        painter.drawLine(QPointF(px_x, rect.top()), QPointF(px_x, rect.bottom()))
                        if pt_dot is not None:
                            painter.setBrush(QBrush(c_col))
                            painter.setPen(QPen(QColor(tp.canvas_bg), 1.2))
                            painter.drawEllipse(pt_dot, 4.5, 4.5)
                        painter.setPen(c_col)
                        painter.drawText(QPointF(px_x + 4.0, rect.top() + 14.0), tag)

            painter.restore()

    def paintEvent(self, event) -> None:  # noqa: ARG002
        painter = QPainter(self)
        self._paint_on(painter, float(self.width()), float(self.height()), self._tp)
        painter.end()

    def render_to_image(self, scale: float = 2.0, print_light: bool = False) -> QImage:
        """Render the current plot into a crisp 2x HiDPI `QImage`."""
        w = max(720, self.width())
        h = max(460, self.height())
        img = QImage(int(round(w * scale)), int(round(h * scale)), QImage.Format.Format_ARGB32)
        tp = LIGHT_PALETTE if print_light else self._tp
        img.fill(QColor(tp.canvas_bg))
        painter = QPainter(img)
        painter.scale(scale, scale)
        self._paint_on(painter, float(w), float(h), tp)
        painter.end()
        return img

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        rect = self._plot_rect(float(self.width()), float(self.height()))
        pos = event.position()
        factor = 0.85 if delta > 0 else 1.18
        tx = min(1.0, max(0.0, (pos.x() - rect.left()) / max(rect.width(), 1.0)))
        ty = min(1.0, max(0.0, (rect.bottom() - pos.y()) / max(rect.height(), 1.0)))

        xc = self._vx_min + tx * (self._vx_max - self._vx_min)
        yc = self._vy_min + ty * (self._vy_max - self._vy_min)
        x_span = max(1e-12, (self._vx_max - self._vx_min) * factor)
        y_span = max(1e-12, (self._vy_max - self._vy_min) * factor)

        self._vx_min = xc - tx * x_span
        self._vx_max = xc + (1.0 - tx) * x_span
        self._vy_min = yc - ty * y_span
        self._vy_max = yc + (1.0 - ty) * y_span
        self.update()
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        rect = self._plot_rect(float(self.width()), float(self.height()))
        pos = event.position()
        if event.button() == Qt.MouseButton.RightButton:
            self.auto_fit()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and rect.contains(pos):
            self._last_mouse_pos = pos
            if self._cursors_enabled and self._result and self._result.traces:
                # Hit-test C1 / C2 within 9 px
                for tag, cx_val in (("c1", self._c1_x), ("c2", self._c2_x)):
                    pt = self._data_to_px(cx_val, _interp_y_at_x(self._result.traces[0], cx_val), rect)
                    if pt is not None and abs(pos.x() - pt.x()) <= 9.0:
                        self._drag_mode = tag
                        event.accept()
                        return
            self._drag_mode = "pan"
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_mode is None or self._last_mouse_pos is None:
            return
        rect = self._plot_rect(float(self.width()), float(self.height()))
        pos = event.position()
        if self._drag_mode in ("c1", "c2"):
            x_data = self._px_to_data_x(pos.x(), rect)
            if self._drag_mode == "c1":
                self._c1_x = x_data
            else:
                self._c2_x = x_data
            self._emit_cursor_readout()
            self.update()
        elif self._drag_mode == "pan":
            dx_px = pos.x() - self._last_mouse_pos.x()
            dy_px = pos.y() - self._last_mouse_pos.y()
            dx_v = -dx_px / max(rect.width(), 1.0) * (self._vx_max - self._vx_min)
            dy_v = dy_px / max(rect.height(), 1.0) * (self._vy_max - self._vy_min)
            self._vx_min += dx_v
            self._vx_max += dx_v
            self._vy_min += dy_v
            self._vy_max += dy_v
            self.update()
        self._last_mouse_pos = pos
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_mode = None
        self._last_mouse_pos = None
        event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: ARG002
        self.auto_fit()
        event.accept()


class GrapherTabPage(QWidget):
    """Single analysis tab pairing `GrapherPlotWidget` with axis/cursor/trace/measurements sidebar."""

    def __init__(
        self,
        result: AnalysisResult,
        *,
        theme: ThemeMode | str = ThemeMode.DARK,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.analysis_result = result
        self._trace_checks: list[QCheckBox] = []

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.plot_widget = GrapherPlotWidget(result, theme=theme, parent=splitter)
        splitter.addWidget(self.plot_widget)

        sidebar = QWidget(splitter)
        sidebar.setMinimumWidth(265)
        sidebar.setMaximumWidth(350)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(4, 4, 4, 4)
        sb_layout.setSpacing(6)

        # 1. Axis & Cursor Controls
        axis_grp = QGroupBox("Axes & Cursors", sidebar)
        ag_layout = QVBoxLayout(axis_grp)
        row_axes = QHBoxLayout()
        self.chk_log_x = QCheckBox("Log X", axis_grp)
        self.chk_log_y = QCheckBox("Log Y", axis_grp)
        self.chk_log_x.setChecked(result.x_log)
        self.chk_log_y.setChecked(result.y_log)
        self.btn_auto_fit = QPushButton("Auto-Fit", axis_grp)
        row_axes.addWidget(self.chk_log_x)
        row_axes.addWidget(self.chk_log_y)
        row_axes.addWidget(self.btn_auto_fit)
        ag_layout.addLayout(row_axes)

        self.chk_cursors = QCheckBox("Enable Dual Cursors (C1 / C2)", axis_grp)
        self.chk_cursors.setChecked(True)
        ag_layout.addWidget(self.chk_cursors)

        trace_sel_row = QHBoxLayout()
        trace_sel_row.addWidget(QLabel("Snap:", axis_grp))
        self.cmb_cursor_trace = QComboBox(axis_grp)
        for tr in result.traces:
            self.cmb_cursor_trace.addItem(tr.label)
        self.cmb_cursor_trace.setCurrentIndex(self.plot_widget._active_trace_idx)
        trace_sel_row.addWidget(self.cmb_cursor_trace, 1)
        ag_layout.addLayout(trace_sel_row)

        self.lbl_cursor_readout = QLabel("Drag C1/C2 on plot", axis_grp)
        self.lbl_cursor_readout.setWordWrap(True)
        self.lbl_cursor_readout.setStyleSheet("font-family: Consolas, monospace; font-size: 8.5pt;")
        ag_layout.addWidget(self.lbl_cursor_readout)
        sb_layout.addWidget(axis_grp)

        # 2. Trace Visibility Toggles
        tr_grp = QGroupBox(f"Traces ({len(result.traces)})", sidebar)
        tr_vlayout = QVBoxLayout(tr_grp)
        btn_row = QHBoxLayout()
        self.btn_show_all = QPushButton("Show All", tr_grp)
        self.btn_hide_all = QPushButton("Hide All", tr_grp)
        btn_row.addWidget(self.btn_show_all)
        btn_row.addWidget(self.btn_hide_all)
        tr_vlayout.addLayout(btn_row)

        scroll = QScrollArea(tr_grp)
        scroll.setWidgetResizable(True)
        scroll_inner = QWidget(scroll)
        sc_layout = QVBoxLayout(scroll_inner)
        sc_layout.setContentsMargins(2, 2, 2, 2)
        sc_layout.setSpacing(2)
        for idx, tr in enumerate(result.traces):
            cb = QCheckBox(tr.label, scroll_inner)
            cb.setChecked(tr.visible)
            cb.toggled.connect(lambda checked, i=idx: self.plot_widget.set_trace_visible(i, checked))
            self._trace_checks.append(cb)
            sc_layout.addWidget(cb)
        sc_layout.addStretch(1)
        scroll.setWidget(scroll_inner)
        tr_vlayout.addWidget(scroll, 1)
        sb_layout.addWidget(tr_grp, 1)

        # 3. Measurements Table
        meas_grp = QGroupBox("Measurements", sidebar)
        mg_layout = QVBoxLayout(meas_grp)
        self.meas_table = QTableWidget(len(result.measurements), 2, meas_grp)
        self.meas_table.setHorizontalHeaderLabels(["Metric", "Value"])
        self.meas_table.verticalHeader().setVisible(False)
        self.meas_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.meas_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for row_i, (k, v) in enumerate(result.measurements.items()):
            self.meas_table.setItem(row_i, 0, QTableWidgetItem(str(k)))
            self.meas_table.setItem(row_i, 1, QTableWidgetItem(str(v)))
        mg_layout.addWidget(self.meas_table)
        sb_layout.addWidget(meas_grp, 1)

        splitter.addWidget(sidebar)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        layout.addWidget(splitter)

        # Connect interactions
        self.chk_log_x.toggled.connect(self._on_axis_toggled)
        self.chk_log_y.toggled.connect(self._on_axis_toggled)
        self.btn_auto_fit.clicked.connect(self.plot_widget.auto_fit)
        self.chk_cursors.toggled.connect(self.plot_widget.set_cursors_enabled)
        self.cmb_cursor_trace.currentIndexChanged.connect(self.plot_widget.set_active_trace_index)
        self.btn_show_all.clicked.connect(lambda: self._set_all_traces(True))
        self.btn_hide_all.clicked.connect(lambda: self._set_all_traces(False))
        self.plot_widget.cursor_changed.connect(self._on_cursor_changed)
        ro = self.plot_widget.get_cursor_readout()
        if ro is not None:
            self._on_cursor_changed(ro)

    def set_theme(self, theme: ThemeMode | str) -> None:
        self.plot_widget.set_theme(theme)

    def _on_axis_toggled(self) -> None:
        self.plot_widget.set_log_axes(self.chk_log_x.isChecked(), self.chk_log_y.isChecked())

    def _set_all_traces(self, visible: bool) -> None:
        for cb in self._trace_checks:
            blocked = cb.blockSignals(True)
            try:
                cb.setChecked(visible)
            finally:
                cb.blockSignals(blocked)
        self.plot_widget.set_all_traces_visible(visible)

    def _on_cursor_changed(self, ro: GrapherCursorReadout) -> None:
        if not self.chk_cursors.isChecked():
            self.lbl_cursor_readout.setText("Cursors hidden")
            return
        inv_s = format_eng(ro.inv_dx, f"1/{ro.unit_x}".strip("/")) if math.isfinite(ro.inv_dx) else "inf"
        slope_s = format_eng(ro.slope, f"{ro.unit_y}/{ro.unit_x}".strip("/")) if math.isfinite(ro.slope) else "inf"
        self.lbl_cursor_readout.setText(
            f"C1: X={format_eng(ro.x1, ro.unit_x)}  Y={format_eng(ro.y1, ro.unit_y)}\n"
            f"C2: X={format_eng(ro.x2, ro.unit_x)}  Y={format_eng(ro.y2, ro.unit_y)}\n"
            f"dX={format_eng(ro.dx, ro.unit_x)}  dY={format_eng(ro.dy, ro.unit_y)}\n"
            f"1/dX={inv_s}  dY/dX={slope_s}"
        )


class SimulationGrapherDialog(QDialog):
    """Persistent multi-tab Simulation Grapher workspace (non-modal)."""

    new_analysis_requested = Signal()

    def __init__(
        self,
        *,
        theme: ThemeMode | str = ThemeMode.DARK,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ohmbench Simulation Grapher")
        self.setObjectName("SimulationGrapherDialog")
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.resize(1040, 660)
        self._theme_mode = resolve_theme_mode(theme)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)

        # Action Bar
        bar = QHBoxLayout()
        self.btn_new_analysis = QPushButton("New Analysis...", self)
        self.btn_export_csv = QPushButton("Export CSV...", self)
        self.btn_export_png = QPushButton("Export PNG (2x)...", self)
        self.chk_light_png = QCheckBox("Light Print Theme", self)
        self.btn_copy_meas = QPushButton("Copy Measurements", self)
        self.btn_clear_all = QPushButton("Clear All Tabs", self)

        bar.addWidget(self.btn_new_analysis)
        bar.addWidget(self.btn_export_csv)
        bar.addWidget(self.btn_export_png)
        bar.addWidget(self.chk_light_png)
        bar.addWidget(self.btn_copy_meas)
        bar.addStretch(1)
        bar.addWidget(self.btn_clear_all)
        root.addLayout(bar)

        self.tab_widget = QTabWidget(self)
        self.tab_widget.setTabsClosable(True)
        self.tab_widget.setMovable(True)
        self.tab_widget.tabCloseRequested.connect(self._close_tab)
        root.addWidget(self.tab_widget, 1)

        self.status_lbl = QLabel("Ready — run an analysis or send AC Bode results here.", self)
        root.addWidget(self.status_lbl)

        self.btn_new_analysis.clicked.connect(self.new_analysis_requested.emit)
        self.btn_export_csv.clicked.connect(lambda: self.export_current_csv())
        self.btn_export_png.clicked.connect(lambda: self.export_current_png())
        self.btn_copy_meas.clicked.connect(self.copy_current_measurements)
        self.btn_clear_all.clicked.connect(self.clear_all)

    def set_theme(self, theme: ThemeMode | str) -> None:
        self._theme_mode = resolve_theme_mode(theme)
        for i in range(self.tab_widget.count()):
            w = self.tab_widget.widget(i)
            if isinstance(w, GrapherTabPage):
                w.set_theme(self._theme_mode)

    def add_result(self, result: AnalysisResult) -> GrapherTabPage:
        page = GrapherTabPage(result, theme=self._theme_mode, parent=self.tab_widget)
        idx = self.tab_widget.addTab(page, result.title[:40])
        self.tab_widget.setTabToolTip(idx, result.title)
        self.tab_widget.setCurrentIndex(idx)
        self.status_lbl.setText(f"Displayed '{result.title}' ({len(result.traces)} trace(s)).")
        return page

    def current_page(self) -> GrapherTabPage | None:
        w = self.tab_widget.currentWidget()
        return w if isinstance(w, GrapherTabPage) else None

    def _close_tab(self, index: int) -> None:
        w = self.tab_widget.widget(index)
        self.tab_widget.removeTab(index)
        if w is not None:
            w.deleteLater()

    def clear_all(self) -> None:
        while self.tab_widget.count() > 0:
            self._close_tab(0)
        self.status_lbl.setText("Cleared all Grapher tabs.")

    def export_current_csv(self, path: str | Path | None = None) -> Path | None:
        page = self.current_page()
        if page is None:
            self.status_lbl.setText("No active tab to export.")
            return None
        if path is None:
            chosen, _ = QFileDialog.getSaveFileName(
                self,
                "Export Analysis CSV",
                "analysis.csv",
                "CSV Files (*.csv);;All Files (*)",
            )
            if not chosen:
                return None
            path = chosen
        dest = export_analysis_result_csv(page.analysis_result, path)
        self.status_lbl.setText(f"Exported CSV to {dest}")
        return dest

    def export_current_png(
        self,
        path: str | Path | None = None,
        *,
        print_light: bool | None = None,
    ) -> Path | None:
        page = self.current_page()
        if page is None:
            self.status_lbl.setText("No active tab to export.")
            return None
        if path is None:
            chosen, _ = QFileDialog.getSaveFileName(
                self,
                "Export Plot PNG (2x HiDPI)",
                "analysis.png",
                "PNG Images (*.png);;All Files (*)",
            )
            if not chosen:
                return None
            path = chosen
        dest = Path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        use_light = self.chk_light_png.isChecked() if print_light is None else bool(print_light)
        img = page.plot_widget.render_to_image(scale=2.0, print_light=use_light)
        img.save(str(dest), "PNG")
        self.status_lbl.setText(f"Exported 2x HiDPI PNG to {dest}")
        return dest

    def copy_current_measurements(self) -> str:
        page = self.current_page()
        if page is None:
            self.status_lbl.setText("No active tab to copy.")
            return ""
        res = page.analysis_result
        lines = [f"{res.title} [{res.analysis_type}]"]
        for k, v in res.measurements.items():
            lines.append(f"{k}\t{v}")
        ro = page.plot_widget.get_cursor_readout()
        if ro is not None:
            lines.append(f"Cursor C1\t{format_eng(ro.x1, ro.unit_x)}\t{format_eng(ro.y1, ro.unit_y)}")
            lines.append(f"Cursor C2\t{format_eng(ro.x2, ro.unit_x)}\t{format_eng(ro.y2, ro.unit_y)}")
            lines.append(f"Delta\tdX={format_eng(ro.dx, ro.unit_x)}\tdY={format_eng(ro.dy, ro.unit_y)}")
        payload = "\n".join(lines)
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(payload)
        self.status_lbl.setText("Copied measurements + cursors to clipboard.")
        return payload
