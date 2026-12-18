"""Voltcraft DSO-1062D styled Benchtop Oscilloscope front-panel dialog (Qt 6)."""

from __future__ import annotations

from collections import deque
import csv
import math
from pathlib import Path
import time
from typing import Callable

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, QTimer, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QCloseEvent,
    QColor,
    QCursor,
    QFont,
    QImage,
    QMouseEvent,
    QMoveEvent,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QDial,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.themes import ThemeMode, get_theme_palette, resolve_theme_mode
from circuitsim.components.oscilloscope import Oscilloscope
from circuitsim.dialogs.value_parser import format_engineering_value
from circuitsim.engine.netlist import Circuit
from circuitsim.engine.simulation_session import SimulationFrame, SimulationState
from circuitsim.engine.solver import MNASolver
from circuitsim.scope.dso_engine import (
    DSO_AVG_COUNTS,
    DSO_HORIZONTAL_DIVS,
    DSO_MEM_DEPTHS,
    DSO_SEC_PER_DIV,
    DSO_VERTICAL_DIVS,
    DSO_VOLTS_PER_DIV,
    DSOFrame,
    DSORingBuffer,
    DSOState,
    _measure_dso_channel,
    auto_set_dso,
    compute_auto_set,
    compute_set_to_50_percent,
    decimate_xy_minmax,
    estimate_signal_frequency,
    format_dso_scale_value,
    process_dso_capture,
    recall_setup_json,
    reset_default_setup,
    save_setup_json,
    snap_dso_step,
)


def format_vdiv(volts_per_div: float) -> str:
    """Format DSO V/div label in clean engineering units."""
    return format_dso_scale_value(volts_per_div, "V")


def format_sdiv(sec_per_div: float) -> str:
    """Format DSO s/div label in clean engineering units."""
    return format_dso_scale_value(sec_per_div, "s")

DSO_MENU_NAMES: tuple[str, ...] = (
    "CH1",
    "CH2",
    "MATH",
    "ACQUIRE",
    "MEASURE",
    "CURSOR",
    "DISPLAY",
    "HORIZ",
    "TRIG",
    "SAVE/RECALL",
    "UTILITY",
)


def _step_table(current: float, table: tuple[float, ...], delta: int) -> float:
    snapped = snap_dso_step(current, table)
    idx = table.index(snapped)
    nxt = max(0, min(len(table) - 1, idx + int(delta)))
    return float(table[nxt])


def _cycle_choice(current: object, choices: tuple[object, ...]) -> object:
    try:
        idx = choices.index(current)
        return choices[(idx + 1) % len(choices)]
    except ValueError:
        return choices[0]


class _DSOScreenWidget(QWidget):
    """High-contrast 12x8 DSO LCD viewport with graticule, traces, cursors & softkey menu."""

    cursors_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(QSize(580, 380))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.state: DSOState = DSOState()
        self.frame: DSOFrame | None = None
        self.active_menu_title: str = "CH1"
        self.menu_rows: list[tuple[str, str]] = []
        self.menu_visible: bool = True
        self._dragging_cursor: int | None = None
        self._plot_rect: QRectF = QRectF()
        self.top_timebase_text: str = "M 5ms/div"
        self.last_rendered_point_counts: dict[str, int] = {"CH1": 0, "CH2": 0, "MATH": 0}
        self._graticule_cache: QPixmap | None = None
        self._graticule_cache_key: tuple[object, ...] | None = None
        self._graticule_build_count: int = 0
        self._phosphor_history: deque[
            tuple[
                list[tuple[np.ndarray, np.ndarray]],
                list[tuple[np.ndarray, np.ndarray]],
            ]
        ] = deque(maxlen=3)
        self._last_phosphor_key: tuple[object, ...] | None = None

    def clear_persistence(self) -> None:
        """Clear stored Digital Phosphor afterglow frames."""
        self._phosphor_history.clear()
        self._last_phosphor_key = None
        self.update()

    def resizeEvent(self, event: QResizeEvent) -> None:  # type: ignore[override]
        sz = event.size()
        if self._graticule_cache_key is None or (
            self._graticule_cache_key[0] != sz.width()
            or self._graticule_cache_key[1] != sz.height()
        ):
            self._graticule_cache = None
            self._graticule_cache_key = None
        super().resizeEvent(event)

    def _format_top_timebase_text(self) -> str:
        eff_sec_div = (
            self.state.horizontal.zoom_sec_per_div
            if self.state.horizontal.zoom_enabled
            else self.state.horizontal.sec_per_div
        )
        m_str = format_sdiv(eff_sec_div).replace(" ", "")
        return f"M {m_str}/div"

    def set_view_data(
        self,
        *,
        state: DSOState,
        frame: DSOFrame | None,
        menu_title: str,
        menu_rows: list[tuple[str, str]],
        menu_visible: bool,
    ) -> None:
        self.state = state
        self.frame = frame
        self.active_menu_title = menu_title
        self.menu_rows = list(menu_rows[:7])
        self.menu_visible = bool(menu_visible)
        self.top_timebase_text = self._format_top_timebase_text()
        self.update()

    def _compute_plot_rect(self) -> QRectF:
        w = float(self.width())
        h = float(self.height())
        top_h = 26.0
        bot_h = 26.0
        return QRectF(8.0, top_h + 4.0, max(120.0, w - 16.0), max(120.0, h - top_h - bot_h - 8.0))

    def _y_from_div(self, y_div: float, plot: QRectF) -> float:
        return plot.center().y() - (y_div / (DSO_VERTICAL_DIVS / 2.0)) * (plot.height() / 2.0)

    def _div_from_y(self, y_px: float, plot: QRectF) -> float:
        return -((y_px - plot.center().y()) / max(1.0, plot.height() / 2.0)) * (DSO_VERTICAL_DIVS / 2.0)

    def _cursor_ref_channel(self):
        return self.state.ch2 if self.state.cursors.cursor_source.upper() == "CH2" else self.state.ch1

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.state.cursors.cursor_mode != "OFF":
            plot = self._compute_plot_rect()
            if plot.contains(event.position()):
                mode = self.state.cursors.cursor_mode.upper()
                if mode == "VOLTAGE":
                    ch = self._cursor_ref_channel()
                    y1 = self._y_from_div(self.state.cursors.v1 / ch.volts_per_div + ch.position_div, plot)
                    y2 = self._y_from_div(self.state.cursors.v2 / ch.volts_per_div + ch.position_div, plot)
                    self._dragging_cursor = 1 if abs(event.position().y() - y1) <= abs(event.position().y() - y2) else 2
                elif mode == "TIME":
                    span_s = max(self.state.horizontal.sec_per_div * DSO_HORIZONTAL_DIVS, 1e-12)
                    t_min = -0.5 * span_s + self.state.horizontal.position_s
                    x1 = plot.left() + ((self.state.cursors.t1 - t_min) / span_s) * plot.width()
                    x2 = plot.left() + ((self.state.cursors.t2 - t_min) / span_s) * plot.width()
                    self._dragging_cursor = 1 if abs(event.position().x() - x1) <= abs(event.position().x() - x2) else 2
                self._update_cursor_from_pos(event.position(), plot)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging_cursor in (1, 2):
            plot = self._compute_plot_rect()
            self._update_cursor_from_pos(event.position(), plot)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._dragging_cursor = None
        super().mouseReleaseEvent(event)

    def _update_cursor_from_pos(self, pos: QPointF, plot: QRectF) -> None:
        mode = self.state.cursors.cursor_mode.upper()
        if mode == "VOLTAGE":
            ch = self._cursor_ref_channel()
            y_div = self._div_from_y(max(plot.top(), min(plot.bottom(), pos.y())), plot)
            val_v = (y_div - ch.position_div) * ch.volts_per_div
            if self._dragging_cursor == 1:
                self.state.cursors.v1 = val_v
            else:
                self.state.cursors.v2 = val_v
            self.cursors_changed.emit()
        elif mode == "TIME":
            span_s = max(self.state.horizontal.sec_per_div * DSO_HORIZONTAL_DIVS, 1e-12)
            t_min = -0.5 * span_s + self.state.horizontal.position_s
            frac = max(0.0, min(1.0, (pos.x() - plot.left()) / max(1.0, plot.width())))
            t_val = t_min + frac * span_s
            if self._dragging_cursor == 1:
                self.state.cursors.t1 = t_val
            else:
                self.state.cursors.t2 = t_val
            self.cursors_changed.emit()

    def _ensure_graticule_cache(self, plot: QRectF) -> QPixmap:
        w = max(1, int(self.width()))
        h = max(1, int(self.height()))
        dpr = max(1.0, float(self.devicePixelRatioF()))
        grid_b = round(float(self.state.display.grid_brightness), 3)
        key = (
            w,
            h,
            round(dpr, 3),
            round(plot.x(), 2),
            round(plot.y(), 2),
            round(plot.width(), 2),
            round(plot.height(), 2),
            grid_b,
        )
        if self._graticule_cache is not None and self._graticule_cache_key == key:
            return self._graticule_cache

        pm = QPixmap(max(1, int(round(w * dpr))), max(1, int(round(h * dpr))))
        pm.setDevicePixelRatio(dpr)
        pm.fill(QColor("#0F172A"))
        p = QPainter(pm)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            wf = float(w)
            hf = float(h)
            # Top & bottom static bezel strips
            p.fillRect(QRectF(0.0, 0.0, wf, 26.0), QColor("#141923"))
            p.setPen(QColor("#334155"))
            p.drawLine(QPointF(0.0, 26.0), QPointF(wf, 26.0))

            mem_box = QRectF(202.0, 7.0, 90.0, 12.0)
            p.setPen(QPen(QColor("#475569"), 1.0))
            p.setBrush(QColor("#0B1120"))
            p.drawRect(mem_box)
            p.fillRect(QRectF(mem_box.center().x() - 12.0, 8.0, 24.0, 10.0), QColor("#38BDF8"))
            p.setPen(QColor("#FACC15"))
            p.drawLine(QPointF(mem_box.center().x(), 6.0), QPointF(mem_box.center().x(), 20.0))

            y0 = hf - 26.0
            p.fillRect(QRectF(0.0, y0, wf, 26.0), QColor("#141923"))
            p.setPen(QColor("#334155"))
            p.drawLine(QPointF(0.0, y0), QPointF(wf, y0))

            # 12x8 graticule with sub-division ticks
            self._paint_graticule(p, plot)
        finally:
            p.end()

        self._graticule_cache = pm
        self._graticule_cache_key = key
        self._graticule_build_count += 1
        return pm

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            w = float(self.width())
            h = float(self.height())

            plot = self._compute_plot_rect()
            self._plot_rect = plot

            # Single blit of cached static chassis, bezel bars, and 12x8 graticule
            painter.drawPixmap(0, 0, self._ensure_graticule_cache(plot))

            # Dynamic status bar badges & text
            self._paint_top_bar(painter, w)
            self._paint_bottom_bar(painter, w, h)

            # Waveforms + markers inside plot area
            if self.frame is not None:
                self._paint_waveforms(painter, plot, self.frame)
                if self.state.auto_measure_enabled:
                    self._paint_auto_measure_strip(painter, plot, self.frame)
            self._paint_markers_and_cursors(painter, plot)

            # Right-edge blue softkey menu
            if self.menu_visible:
                self._paint_softkey_menu(painter, plot, w)
        except Exception:
            pass
        finally:
            painter.end()

    def _paint_top_bar(self, painter: QPainter, w: float) -> None:
        trig_st = self.frame.trigger_status if self.frame is not None else ("Auto" if self.state.running else "Stop")
        if trig_st == "Trig'd":
            pill_col = QColor("#16A34A")
        elif trig_st == "Wait":
            pill_col = QColor("#D97706")
        elif trig_st == "Stop":
            pill_col = QColor("#DC2626")
        else:
            pill_col = QColor("#2563EB")

        pill_rect = QRectF(8.0, 4.0, 58.0, 18.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(pill_col)
        painter.drawRoundedRect(pill_rect, 3.0, 3.0)
        painter.setPen(QColor("#FFFFFF"))
        f_bold = QFont("Segoe UI", 8)
        f_bold.setBold(True)
        painter.setFont(f_bold)
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, trig_st)

        # Main timebase
        tb_text = self._format_top_timebase_text()
        self.top_timebase_text = tb_text
        painter.setPen(QColor("#E2E8F0"))
        f_reg = QFont("Segoe UI", 8)
        painter.setFont(f_reg)
        painter.drawText(QRectF(72.0, 2.0, 124.0, 22.0), Qt.AlignmentFlag.AlignVCenter, tb_text)

        # Window zoom & trigger horizontal delay
        w_str = (
            f"W {format_sdiv(self.state.horizontal.zoom_sec_per_div)}"
            if self.state.horizontal.zoom_enabled
            else f"Acq {self.state.acquire.acq_mode[:4]}"
        )
        painter.setPen(QColor("#94A3B8"))
        painter.drawText(QRectF(300.0, 2.0, 100.0, 22.0), Qt.AlignmentFlag.AlignVCenter, w_str)

        delay_str = format_sdiv(self.state.horizontal.position_s)
        painter.setPen(QColor("#CBD5E1"))
        painter.drawText(QRectF(max(406.0, w - 190.0), 2.0, 180.0, 22.0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"Delay: {delay_str}")

    def _paint_bottom_bar(self, painter: QPainter, w: float, h: float) -> None:
        y0 = h - 26.0

        f_bold = QFont("Segoe UI", 8)
        f_bold.setBold(True)
        painter.setFont(f_bold)

        # CH1 badge
        c1_str = f"CH1 {'OFF' if not self.state.ch1.enabled else self.state.ch1.coupling + ' ' + format_vdiv(self.state.ch1.volts_per_div)}"
        c1_box = QRectF(8.0, y0 + 4.0, 118.0, 18.0)
        painter.fillRect(c1_box, QColor("#FACC15") if self.state.ch1.enabled else QColor("#334155"))
        painter.setPen(QColor("#0F172A") if self.state.ch1.enabled else QColor("#94A3B8"))
        painter.drawText(c1_box, Qt.AlignmentFlag.AlignCenter, c1_str)

        # CH2 badge
        c2_str = f"CH2 {'OFF' if not self.state.ch2.enabled else self.state.ch2.coupling + ' ' + format_vdiv(self.state.ch2.volts_per_div)}"
        c2_box = QRectF(132.0, y0 + 4.0, 118.0, 18.0)
        painter.fillRect(c2_box, QColor("#22D3EE") if self.state.ch2.enabled else QColor("#334155"))
        painter.setPen(QColor("#0F172A") if self.state.ch2.enabled else QColor("#94A3B8"))
        painter.drawText(c2_box, Qt.AlignmentFlag.AlignCenter, c2_str)

        # Trigger badge
        slope_icon = "↗" if self.state.trigger.slope == "RISING" else ("↘" if self.state.trigger.slope == "FALLING" else "⇅")
        lvl_str = format_vdiv(self.state.trigger.level_v)
        trig_txt = f"{self.state.trigger.source} {slope_icon} {lvl_str}"
        painter.setPen(QColor("#F8FAFC"))
        painter.drawText(QRectF(258.0, y0 + 2.0, 165.0, 22.0), Qt.AlignmentFlag.AlignVCenter, trig_txt)

        # Hardware trigger frequency counter
        freq = self.frame.trig_freq_hz if self.frame is not None else None
        if freq is None:
            freq_txt = "---- Hz"
        elif freq < 1.0:
            freq_txt = "< 1 Hz"
        elif freq < 1000.0:
            freq_txt = f"{freq:.3f}Hz"
        else:
            freq_txt = format_engineering_value(freq, "Hz", sig_figs=4)
        painter.setPen(QColor("#38BDF8"))
        painter.drawText(QRectF(max(430.0, w - 150.0), y0 + 2.0, 140.0, 22.0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, freq_txt)

    def _paint_graticule(self, painter: QPainter, plot: QRectF) -> None:
        alpha = int(max(40, min(220, round(self.state.display.grid_brightness * 180))))
        painter.setPen(QPen(QColor(71, 85, 105, alpha), 1.0))
        painter.drawRect(plot)

        grid_pen = QPen(QColor(71, 85, 105, max(30, alpha // 2)), 0.8, Qt.PenStyle.DotLine)
        painter.setPen(grid_pen)
        for i in range(1, DSO_HORIZONTAL_DIVS):
            x = plot.left() + i * plot.width() / DSO_HORIZONTAL_DIVS
            painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        for j in range(1, DSO_VERTICAL_DIVS):
            y = plot.top() + j * plot.height() / DSO_VERTICAL_DIVS
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))

        # Center crosshairs with sub-division tick marks
        axis_pen = QPen(QColor(148, 163, 184, alpha), 1.0)
        painter.setPen(axis_pen)
        cx = plot.center().x()
        cy = plot.center().y()
        painter.drawLine(QPointF(plot.left(), cy), QPointF(plot.right(), cy))
        painter.drawLine(QPointF(cx, plot.top()), QPointF(cx, plot.bottom()))

        sub_x = plot.width() / (DSO_HORIZONTAL_DIVS * 5.0)
        for k in range(DSO_HORIZONTAL_DIVS * 5 + 1):
            tx = plot.left() + k * sub_x
            painter.drawLine(QPointF(tx, cy - 2.5), QPointF(tx, cy + 2.5))
        sub_y = plot.height() / (DSO_VERTICAL_DIVS * 5.0)
        for k in range(DSO_VERTICAL_DIVS * 5 + 1):
            ty = plot.top() + k * sub_y
            painter.drawLine(QPointF(cx - 2.5, ty), QPointF(cx + 2.5, ty))

    def _draw_trace(
        self,
        painter: QPainter,
        pts: object,
        color: QColor,
        width: float = 1.7,
    ) -> None:
        if not pts:
            return
        segments: list[list[QPointF]] = []
        if isinstance(pts, tuple) and len(pts) == 2:
            raw_x = np.asarray(pts[0], dtype=np.float64)
            raw_y = np.asarray(pts[1], dtype=np.float64)
            valid = np.isfinite(raw_x) & np.isfinite(raw_y)
            if not bool(np.all(valid)):
                raw_x = raw_x[valid]
                raw_y = raw_y[valid]
            if len(raw_x) > 0:
                segments.append(list(map(QPointF, raw_x.tolist(), raw_y.tolist())))
        elif isinstance(pts, list):
            first = pts[0]
            if isinstance(first, tuple) and len(first) == 2:
                for x_a, y_a in pts:
                    raw_x = np.asarray(x_a, dtype=np.float64)
                    raw_y = np.asarray(y_a, dtype=np.float64)
                    valid = np.isfinite(raw_x) & np.isfinite(raw_y)
                    if not bool(np.all(valid)):
                        raw_x = raw_x[valid]
                        raw_y = raw_y[valid]
                    if len(raw_x) > 0:
                        segments.append(list(map(QPointF, raw_x.tolist(), raw_y.tolist())))
            elif isinstance(first, list):
                segments = [seg for seg in pts if seg]  # type: ignore[misc]
            else:
                segments = [pts]  # type: ignore[list-item]
        else:
            return
        if not segments:
            return

        is_dots = self.state.display.render_style.upper() == "DOTS"
        was_aa = bool(painter.renderHints() & QPainter.RenderHint.Antialiasing)
        std_pen = QPen(color, width)
        fast_pen = QPen(color, 0)
        fast_pen.setCosmetic(True)

        try:
            for seg in segments:
                n_seg = len(seg)
                if is_dots or n_seg == 1:
                    painter.setPen(std_pen)
                    for pt in seg:
                        painter.drawPoint(pt)
                elif n_seg > 256:
                    # Bypass Qt's O(V^2) wide-AA stroke tessellation on dense decimated envelopes
                    if was_aa:
                        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                    painter.setPen(fast_pen)
                    for k in range(0, n_seg - 1, 63):
                        painter.drawPolyline(QPolygonF(seg[k : k + 64]))
                else:
                    if was_aa:
                        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    painter.setPen(std_pen)
                    painter.drawPolyline(QPolygonF(seg))
        finally:
            if bool(painter.renderHints() & QPainter.RenderHint.Antialiasing) != was_aa:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, was_aa)

    def _map_yt_xy_arrays(
        self,
        t_rel: np.ndarray,
        vals: np.ndarray,
        v_div: float,
        pos_div: float,
        plot: QRectF,
    ) -> list[tuple[np.ndarray, np.ndarray]]:
        n = min(len(t_rel), len(vals))
        if n < 2:
            return []
        eff_sec_div = (
            self.state.horizontal.zoom_sec_per_div
            if self.state.horizontal.zoom_enabled
            else self.state.horizontal.sec_per_div
        )
        t_span = max(eff_sec_div * DSO_HORIZONTAL_DIVS, 1e-12)
        t_slice = np.asarray(t_rel[:n], dtype=np.float64)
        v_slice = np.asarray(vals[:n], dtype=np.float64)
        if self.frame is not None and len(self.frame.x_norm) == n:
            x_arr = np.asarray(self.frame.x_norm[:n], dtype=np.float64)
        else:
            x_arr = (t_slice + 0.5 * t_span) / t_span

        diffs = np.diff(t_slice)
        split_idxs = np.flatnonzero(diffs <= 0.0)
        bounds: list[tuple[int, int]] = []
        prev_start = 0
        for sp in split_idxs:
            end_i = int(sp) + 1
            if end_i - prev_start >= 1:
                bounds.append((prev_start, end_i))
            prev_start = end_i
        if n - prev_start >= 1:
            bounds.append((prev_start, n))

        max_bins = max(200, int(round(plot.width())))
        safe_vdiv = max(float(v_div), 1e-9)
        y_center = plot.center().y()
        y_half = plot.height() / 2.0
        half_vdivs = DSO_VERTICAL_DIVS / 2.0
        x_left = plot.left()
        x_width = plot.width()
        x_min_px = x_left - 50.0
        x_max_px = plot.right() + 50.0
        y_min_px = plot.top() - 200.0
        y_max_px = plot.bottom() + 200.0
        is_dots = self.state.display.render_style.upper() == "DOTS"

        xy_segments: list[tuple[np.ndarray, np.ndarray]] = []
        for s_idx, e_idx in bounds:
            x_dec, y_dec = decimate_xy_minmax(
                x_arr[s_idx:e_idx], v_slice[s_idx:e_idx], max_bins=max_bins
            )
            if len(x_dec) == 0:
                continue
            if not is_dots and len(y_dec) >= 4 and float(np.ptp(y_dec)) == 0.0:
                x_dec = np.array([float(x_dec[0]), float(x_dec[-1])], dtype=np.float64)
                y_dec = np.array([float(y_dec[0]), float(y_dec[-1])], dtype=np.float64)
            px_arr = np.clip(x_left + x_dec * x_width, x_min_px, x_max_px)
            y_divs = y_dec / safe_vdiv + pos_div
            py_raw = y_center - (y_divs / half_vdivs) * y_half
            py_arr = np.clip(py_raw, y_min_px, y_max_px)
            xy_segments.append((px_arr, py_arr))
        return xy_segments

    def _map_yt_segments(
        self,
        t_rel: np.ndarray,
        vals: np.ndarray,
        v_div: float,
        pos_div: float,
        plot: QRectF,
    ) -> list[list[QPointF]]:
        return [
            list(map(QPointF, px_arr.tolist(), py_arr.tolist()))
            for px_arr, py_arr in self._map_yt_xy_arrays(t_rel, vals, v_div, pos_div, plot)
        ]

    def _map_yt_points(
        self,
        t_rel: np.ndarray,
        vals: np.ndarray,
        v_div: float,
        pos_div: float,
        plot: QRectF,
    ) -> list[QPointF]:
        return [pt for seg in self._map_yt_segments(t_rel, vals, v_div, pos_div, plot) for pt in seg]

    def _paint_waveforms(self, painter: QPainter, plot: QRectF, frame: DSOFrame) -> None:
        painter.save()
        painter.setClipRect(plot)
        ch1_cnt = 0
        ch2_cnt = 0
        math_cnt = 0
        try:
            if self.state.horizontal.format_mode.upper() == "XY":
                n = min(len(frame.ch1_v), len(frame.ch2_v))
                if n > 0:
                    step = max(1, n // 900)
                    c1_xy = np.asarray(frame.ch1_v[:n:step], dtype=np.float64)
                    c2_xy = np.asarray(frame.ch2_v[:n:step], dtype=np.float64)
                    valid_xy = np.isfinite(c1_xy) & np.isfinite(c2_xy)
                    if bool(np.any(valid_xy)):
                        c1_xy = c1_xy[valid_xy]
                        c2_xy = c2_xy[valid_xy]
                        x_div = c1_xy / max(self.state.ch1.volts_per_div, 1e-9) + self.state.ch1.position_div
                        y_div = c2_xy / max(self.state.ch2.volts_per_div, 1e-9) + self.state.ch2.position_div
                        px_xy = np.clip(
                            plot.center().x() + (x_div / (DSO_HORIZONTAL_DIVS / 2.0)) * (plot.width() / 2.0),
                            plot.left() - 200.0,
                            plot.right() + 200.0,
                        )
                        py_xy = np.clip(
                            plot.center().y() - (y_div / (DSO_VERTICAL_DIVS / 2.0)) * (plot.height() / 2.0),
                            plot.top() - 200.0,
                            plot.bottom() + 200.0,
                        )
                        self._draw_trace(painter, (px_xy, py_xy), QColor("#38BDF8"), 1.6)
                        ch1_cnt = len(px_xy)
                return

            segs1: list[tuple[np.ndarray, np.ndarray]] = []
            if self.state.ch1.enabled:
                segs1 = self._map_yt_xy_arrays(frame.times_rel_s, frame.ch1_v, self.state.ch1.volts_per_div, self.state.ch1.position_div, plot)
                ch1_cnt = sum(len(s[0]) for s in segs1)

            segs2: list[tuple[np.ndarray, np.ndarray]] = []
            if self.state.ch2.enabled:
                segs2 = self._map_yt_xy_arrays(frame.times_rel_s, frame.ch2_v, self.state.ch2.volts_per_div, self.state.ch2.position_div, plot)
                ch2_cnt = sum(len(s[0]) for s in segs2)

            if self.state.display.persistence:
                p_key = (
                    id(frame),
                    round(plot.width(), 1),
                    round(plot.height(), 1),
                    self.state.ch1.enabled,
                    self.state.ch1.volts_per_div,
                    self.state.ch1.position_div,
                    self.state.ch2.enabled,
                    self.state.ch2.volts_per_div,
                    self.state.ch2.position_div,
                    self.state.horizontal.sec_per_div,
                    self.state.horizontal.zoom_enabled,
                )
                if p_key != self._last_phosphor_key:
                    self._last_phosphor_key = p_key
                    self._phosphor_history.append((segs1, segs2))
                prior_frames = list(self._phosphor_history)[:-1]
                # Paint up to 2 previous polylines at fading alpha (0.10, 0.22) behind live trace (1.0)
                if len(prior_frames) == 1:
                    alphas = (56,)
                else:
                    alphas = (26, 56)
                for alpha_p, (p_segs1, p_segs2) in zip(alphas, prior_frames[-2:]):
                    if self.state.ch1.enabled and p_segs1:
                        self._draw_trace(painter, p_segs1, QColor(250, 204, 21, alpha_p), 1.4)
                    if self.state.ch2.enabled and p_segs2:
                        self._draw_trace(painter, p_segs2, QColor(34, 211, 238, alpha_p), 1.4)
            elif self._phosphor_history:
                self._phosphor_history.clear()
                self._last_phosphor_key = None

            if self.state.ch1.enabled and segs1:
                self._draw_trace(painter, segs1, QColor("#FACC15"), 1.8)

            if self.state.ch2.enabled and segs2:
                self._draw_trace(painter, segs2, QColor("#22D3EE"), 1.8)

            if self.state.math.enabled:
                if self.state.math.operation.upper() == "FFT":
                    freqs = frame.fft_freqs_hz
                    db = frame.fft_mag_db
                    fft_obj = frame.fft
                    if len(freqs) >= 2:
                        f_max = max(float(freqs[-1]), 1.0)
                        f0_hz = fft_obj.fundamental_hz if fft_obj is not None else (frame.fft_peak_hz or 0.0)
                        if f0_hz > 0.0:
                            f_max = min(f_max, max(f0_hz * 6.0, 5000.0))
                        db_min, db_max = -100.0, 20.0
                        db_span = db_max - db_min
                        f_arr = np.asarray(freqs, dtype=np.float64)
                        db_arr = np.asarray(db, dtype=np.float64)
                        mask_f = (f_arr <= f_max) & np.isfinite(f_arr) & np.isfinite(db_arr)
                        f_vis = f_arr[mask_f]
                        db_vis = db_arr[mask_f]
                        px_fft = plot.left() + (f_vis / f_max) * plot.width()
                        py_fft = plot.bottom() - np.clip((db_vis - db_min) / db_span, 0.0, 1.0) * plot.height()
                        math_cnt = len(px_fft)

                        # Frequency / dBV axis grid tags & fundamental marker
                        painter.setPen(QColor("#94A3B8"))
                        painter.setFont(QFont("Consolas", 7))
                        for db_tick in (0.0, -40.0, -80.0):
                            ty = plot.bottom() - ((db_tick - db_min) / db_span) * plot.height()
                            painter.drawText(
                                QRectF(plot.left() + 4.0, ty - 7.0, 48.0, 14.0),
                                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                                f"{db_tick:+.0f}dBV",
                            )
                        painter.drawText(
                            QRectF(plot.left() + 4.0, plot.bottom() - 16.0, 80.0, 14.0),
                            Qt.AlignmentFlag.AlignLeft,
                            "0 Hz",
                        )
                        painter.drawText(
                            QRectF(plot.center().x() - 40.0, plot.bottom() - 16.0, 80.0, 14.0),
                            Qt.AlignmentFlag.AlignCenter,
                            format_engineering_value(0.5 * f_max, "Hz", sig_figs=3),
                        )
                        painter.drawText(
                            QRectF(plot.right() - 84.0, plot.bottom() - 16.0, 80.0, 14.0),
                            Qt.AlignmentFlag.AlignRight,
                            format_engineering_value(f_max, "Hz", sig_figs=3),
                        )

                        self._draw_trace(painter, (px_fft, py_fft), QColor("#E879F9"), 1.7)

                        if f0_hz > 0.0:
                            f0_dbv = fft_obj.fundamental_dbv if fft_obj is not None else 0.0
                            thd_pct = fft_obj.thd_percent if fft_obj is not None else 0.0
                            mx = plot.left() + min(1.0, max(0.0, f0_hz / f_max)) * plot.width()
                            my = plot.bottom() - max(0.0, min(1.0, (f0_dbv - db_min) / db_span)) * plot.height()
                            diamond = QPolygonF(
                                [
                                    QPointF(mx, my - 5.0),
                                    QPointF(mx + 5.0, my),
                                    QPointF(mx, my + 5.0),
                                    QPointF(mx - 5.0, my),
                                ]
                            )
                            painter.setPen(QPen(QColor("#FDE047"), 1.3))
                            painter.setBrush(QColor("#E879F9"))
                            painter.drawPolygon(diamond)

                            painter.setPen(QColor("#F0ABFC"))
                            painter.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
                            banner_txt = (
                                f"FFT  f0: {format_engineering_value(f0_hz, 'Hz', sig_figs=4)}"
                                f" | {f0_dbv:+.1f} dBV | THD: {thd_pct:.2f}%"
                            )
                            painter.drawText(
                                QRectF(plot.left() + 8.0, plot.top() + 6.0, plot.width() - 16.0, 18.0),
                                Qt.AlignmentFlag.AlignLeft,
                                banner_txt,
                            )
                else:
                    segs_m = self._map_yt_xy_arrays(frame.times_rel_s, frame.math_v, self.state.math.scale, self.state.math.position_div, plot)
                    math_cnt = sum(len(s[0]) for s in segs_m)
                    self._draw_trace(painter, segs_m, QColor("#E879F9"), 1.6)
        finally:
            self.last_rendered_point_counts = {"CH1": ch1_cnt, "CH2": ch2_cnt, "MATH": math_cnt}
            painter.restore()

    def _paint_auto_measure_strip(self, painter: QPainter, plot: QRectF, frame: DSOFrame) -> None:
        strip = QRectF(plot.left() + 4.0, plot.bottom() - 20.0, plot.width() - 8.0, 18.0)
        painter.fillRect(strip, QColor(15, 23, 42, 185))
        painter.setFont(QFont("Segoe UI", 7))
        m1 = frame.ch1_meas
        f1 = format_engineering_value(m1.freq_hz, "Hz", sig_figs=3) if m1.freq_hz else "--"
        txt1 = f"CH1 Vpp:{format_engineering_value(m1.v_pp, 'V', 3)}  Vrms:{format_engineering_value(m1.v_rms, 'V', 3)}  Vavg:{format_engineering_value(m1.v_avg, 'V', 3)}  f:{f1}"
        painter.setPen(QColor("#FDE047"))
        painter.drawText(strip.adjusted(4.0, 0.0, -4.0, 0.0), Qt.AlignmentFlag.AlignVCenter, txt1)

    def _paint_markers_and_cursors(self, painter: QPainter, plot: QRectF) -> None:
        f_tag = QFont("Segoe UI", 7)
        f_tag.setBold(True)
        painter.setFont(f_tag)

        # Left-edge CH1/CH2 ground reference markers
        for ch_cfg, lbl, col in (
            (self.state.ch1, "1", QColor("#FACC15")),
            (self.state.ch2, "2", QColor("#22D3EE")),
        ):
            if not ch_cfg.enabled:
                continue
            y_g = max(plot.top() + 8.0, min(plot.bottom() - 8.0, self._y_from_div(ch_cfg.position_div, plot)))
            painter.fillRect(QRectF(plot.left() + 1.0, y_g - 6.0, 13.0, 12.0), col)
            painter.setPen(QColor("#0F172A"))
            painter.drawText(QRectF(plot.left() + 1.0, y_g - 6.0, 13.0, 12.0), Qt.AlignmentFlag.AlignCenter, lbl)

        # Right-edge trigger level arrow
        trig_ch = self.state.ch2 if self.state.trigger.source.upper() == "CH2" else self.state.ch1
        y_trig = self._y_from_div(self.state.trigger.level_v / max(trig_ch.volts_per_div, 1e-9) + trig_ch.position_div, plot)
        y_trig = max(plot.top() + 6.0, min(plot.bottom() - 6.0, y_trig))
        arrow = QPolygonF(
            [
                QPointF(plot.right() - 12.0, y_trig),
                QPointF(plot.right() - 2.0, y_trig - 5.0),
                QPointF(plot.right() - 2.0, y_trig + 5.0),
            ]
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#F97316"))
        painter.drawPolygon(arrow)

        # Cursors
        cmode = self.state.cursors.cursor_mode.upper()
        if cmode == "VOLTAGE":
            ch = self._cursor_ref_channel()
            pen_c = QPen(QColor("#FDE047"), 1.2, Qt.PenStyle.DashLine)
            painter.setPen(pen_c)
            for v_val in (self.state.cursors.v1, self.state.cursors.v2):
                yc = max(plot.top(), min(plot.bottom(), self._y_from_div(v_val / max(ch.volts_per_div, 1e-9) + ch.position_div, plot)))
                painter.drawLine(QPointF(plot.left(), yc), QPointF(plot.right(), yc))
        elif cmode == "TIME":
            pen_c = QPen(QColor("#FDE047"), 1.2, Qt.PenStyle.DashLine)
            painter.setPen(pen_c)
            span_s = max(self.state.horizontal.sec_per_div * DSO_HORIZONTAL_DIVS, 1e-12)
            t_min = -0.5 * span_s + self.state.horizontal.position_s
            for t_val in (self.state.cursors.t1, self.state.cursors.t2):
                xc = max(plot.left(), min(plot.right(), plot.left() + ((t_val - t_min) / span_s) * plot.width()))
                painter.drawLine(QPointF(xc, plot.top()), QPointF(xc, plot.bottom()))

        if cmode != "OFF" and self.frame is not None:
            ro = self.frame.cursor_readout
            right_offset = 132.0 if self.menu_visible else 6.0
            box = QRectF(plot.right() - right_offset - 166.0, plot.top() + 6.0, 166.0, 38.0)
            painter.fillRect(box, QColor(15, 23, 42, 220))
            painter.setPen(QColor("#60A5FA"))
            painter.drawRect(box)
            painter.setPen(QColor("#F8FAFC"))
            painter.setFont(QFont("Segoe UI", 7))
            if cmode == "VOLTAGE":
                txt = f"V1:{format_engineering_value(ro.v1, 'V', 3)}  V2:{format_engineering_value(ro.v2, 'V', 3)}\nΔV:{format_engineering_value(ro.delta_v, 'V', 4)}"
            else:
                inv = format_engineering_value(ro.inv_delta_t_hz, "Hz", 4) if ro.inv_delta_t_hz else "--"
                txt = f"Δt:{format_engineering_value(ro.delta_t, 's', 3)}\n1/Δt:{inv}"
            painter.drawText(box.adjusted(4.0, 2.0, -4.0, -2.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt)

    def _paint_softkey_menu(self, painter: QPainter, plot: QRectF, w: float) -> None:
        menu_w = min(132.0, max(90.0, plot.width() * 0.24))
        menu_x = plot.right() - menu_w
        menu_rect = QRectF(menu_x, plot.top(), menu_w, plot.height())

        accent_map = {
            "CH1": ("#FACC15", "#111827"),
            "CH2": ("#22D3EE", "#0B1220"),
            "MATH": ("#F472B6", "#111827"),
        }
        accent_hex, hdr_fg_hex = accent_map.get(self.active_menu, ("#38BDF8", "#0B1220"))
        accent_col = QColor(accent_hex)

        painter.save()
        painter.fillRect(menu_rect, QColor(14, 19, 29, 226))
        painter.setPen(QPen(QColor("#334155"), 1.0))
        painter.drawRect(menu_rect)

        hdr = QRectF(menu_x, plot.top(), menu_w, 22.0)
        painter.fillRect(hdr, accent_col)
        f_hdr = QFont("Segoe UI", 8)
        f_hdr.setBold(True)
        painter.setFont(f_hdr)
        painter.setPen(QColor(hdr_fg_hex))
        painter.drawText(hdr, Qt.AlignmentFlag.AlignCenter, self.active_menu_title)

        row_h = (menu_rect.height() - 22.0) / 7.0
        f_lbl = QFont("Segoe UI", 7)
        f_val = QFont("Segoe UI", 8)
        f_val.setBold(True)
        for idx in range(7):
            ry = menu_rect.top() + 22.0 + idx * row_h
            cell = QRectF(menu_x + 3.0, ry + 1.5, menu_w - 6.0, row_h - 3.0)
            is_active_row = idx < len(self.menu_rows)
            bg_c = QColor(29, 39, 56, 238) if (is_active_row and idx % 2 == 0) else (
                QColor(22, 29, 41, 235) if is_active_row else QColor(18, 24, 34, 130)
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg_c)
            painter.drawRoundedRect(cell, 3.0, 3.0)
            if is_active_row:
                bar = QRectF(cell.left(), cell.top() + 1.5, 3.0, max(4.0, cell.height() - 3.0))
                painter.fillRect(bar, accent_col)
                opt_name, opt_val = self.menu_rows[idx]
                painter.setFont(f_lbl)
                painter.setPen(QColor("#94A3B8"))
                painter.drawText(
                    cell.adjusted(7.0, 2.0, -4.0, -cell.height() * 0.44),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    f"F{idx} {opt_name}",
                )
                painter.setFont(f_val)
                painter.setPen(QColor("#F8FAFC"))
                painter.drawText(
                    cell.adjusted(7.0, cell.height() * 0.40, -4.0, -2.0),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    opt_val,
                )
        painter.restore()


def _hex_to_srgb(hex_color: str) -> tuple[float, float, float]:
    c = QColor(hex_color)
    return (c.redF(), c.greenF(), c.blueF())


def _relative_luminance(hex_color: str) -> float:
    def _chan(u: float) -> float:
        return u / 12.92 if u <= 0.03928 else ((u + 0.055) / 1.055) ** 2.4

    r, g, b = _hex_to_srgb(hex_color)
    return 0.2126 * _chan(r) + 0.7152 * _chan(g) + 0.0722 * _chan(b)


def wcag_contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    """Return WCAG 2.1 contrast ratio (>= 4.5 for normal text, >= 3.0 for large/bold)."""
    l1 = _relative_luminance(fg_hex)
    l2 = _relative_luminance(bg_hex)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def get_dso_theme_tokens(theme: ThemeMode | str) -> dict[str, str]:
    """Return high-contrast DSO-1062D front-panel color tokens derived from `ThemePalette`."""
    resolved = resolve_theme_mode(theme)
    pal = get_theme_palette(resolved)
    if pal.is_dark:
        return {
            "is_dark": "1",
            "bezel_bg": "#141923",
            "card_bg": "#1B2230",
            "card_border": "#2E3A4F",
            "card_title": "#CBD5E1",
            "label_fg": "#E2E8F0",
            "readout_fg": "#F8FAFC",
            "btn_bg": "#232D3F",
            "btn_hover": "#2E3B52",
            "btn_pressed": "#384763",
            "btn_border": "#3B4961",
            "btn_fg": "#F1F5F9",
            "header_bg": "#0B1120",
            "header_border": "#1E293B",
            "header_fg": "#F8FAFC",
            "badge_fg": "#38BDF8",
            "bnc_bar_bg": "#18202E",
            "bnc_bar_border": "#2E3A4F",
            "bnc_chip_bg": "#0F172A",
            "bnc_chip_fg": "#F1F5F9",
            "status_bg": "#0F172A",
            "status_border": "#334155",
            "status_fg": "#E2E8F0",
            "pip_bg": "#1E293B",
            "pip_fg": "#38BDF8",
            "pip_border": "#38BDF8",
            "ch1_bg": "#FACC15",
            "ch1_fg": "#111827",
            "ch2_bg": "#22D3EE",
            "ch2_fg": "#0B1220",
            "math_bg": "#F472B6",
            "math_fg": "#111827",
            "auto_bg": "#FACC15",
            "auto_fg": "#111827",
            "run_bg": "#15803D",
            "run_fg": "#FFFFFF",
            "stop_bg": "#DC2626",
            "stop_fg": "#FFFFFF",
        }
    return {
        "is_dark": "0",
        "bezel_bg": "#EDF1F7",
        "card_bg": "#FFFFFF",
        "card_border": "#CBD5E1",
        "card_title": "#1E293B",
        "label_fg": "#0F172A",
        "readout_fg": "#0F172A",
        "btn_bg": "#F8FAFC",
        "btn_hover": "#E2E8F0",
        "btn_pressed": "#CBD5E1",
        "btn_border": "#94A3B8",
        "btn_fg": "#0F172A",
        "header_bg": "#0F172A",
        "header_border": "#1E293B",
        "header_fg": "#F8FAFC",
        "badge_fg": "#38BDF8",
        "bnc_bar_bg": "#E2E8F0",
        "bnc_bar_border": "#CBD5E1",
        "bnc_chip_bg": "#FFFFFF",
        "bnc_chip_fg": "#0F172A",
        "status_bg": "#FFFFFF",
        "status_border": "#94A3B8",
        "status_fg": "#0F172A",
        "pip_bg": "#1E293B",
        "pip_fg": "#38BDF8",
        "pip_border": "#0284C7",
        "ch1_bg": "#FACC15",
        "ch1_fg": "#111827",
        "ch2_bg": "#22D3EE",
        "ch2_fg": "#0B1220",
        "math_bg": "#F472B6",
        "math_fg": "#111827",
        "auto_bg": "#FACC15",
        "auto_fg": "#111827",
        "run_bg": "#15803D",
        "run_fg": "#FFFFFF",
        "stop_bg": "#DC2626",
        "stop_fg": "#FFFFFF",
    }


class _ModernRotaryKnob(QDial):
    """Crisp custom-painted benchtop rotary encoder preserving `QDial` interaction."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._dark_mode: bool = True

    def set_dark_mode(self, dark: bool) -> None:
        if self._dark_mode != bool(dark):
            self._dark_mode = bool(dark)
            self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        _ = event
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            w, h = float(self.width()), float(self.height())
            side = max(12.0, min(w, h))
            cx, cy = w * 0.5, h * 0.5
            r_outer = side * 0.45
            r_cap = side * 0.34

            tick_col = QColor("#475569") if self._dark_mode else QColor("#94A3B8")
            ring_col = QColor("#334155") if self._dark_mode else QColor("#94A3B8")
            cap_col = QColor("#253044") if self._dark_mode else QColor("#E2E8F0")
            cap_inner = QColor("#1A2232") if self._dark_mode else QColor("#F8FAFC")
            notch_col = QColor("#38BDF8") if self._dark_mode else QColor("#1D4ED8")

            p.setPen(QPen(tick_col, 1.3))
            if self.notchesVisible():
                for i in range(9):
                    ang = math.radians(135.0 + (270.0 * i / 8.0))
                    p.drawLine(
                        QPointF(cx + math.cos(ang) * (r_outer - 2.0), cy + math.sin(ang) * (r_outer - 2.0)),
                        QPointF(cx + math.cos(ang) * r_outer, cy + math.sin(ang) * r_outer),
                    )

            p.setPen(QPen(ring_col, 1.4))
            p.setBrush(cap_col)
            p.drawEllipse(QPointF(cx, cy), r_cap, r_cap)

            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(cap_inner)
            p.drawEllipse(QPointF(cx, cy), r_cap * 0.72, r_cap * 0.72)

            span = max(1, self.maximum() - self.minimum())
            frac = (self.value() - self.minimum()) / float(span)
            ang = math.radians(360.0 * frac if self.wrapping() else (135.0 + 270.0 * frac))
            p.setPen(QPen(notch_col, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(
                QPointF(cx + math.cos(ang) * (r_cap * 0.25), cy + math.sin(ang) * (r_cap * 0.25)),
                QPointF(cx + math.cos(ang) * (r_cap * 0.85), cy + math.sin(ang) * (r_cap * 0.85)),
            )
        finally:
            p.end()


class DSOOscilloscopeDialog(QDialog):
    """Voltcraft DSO-1062D Benchtop Oscilloscope dialog bound to an `Oscilloscope` item."""

    pip_minimize_requested = Signal(object)
    pip_restore_requested = Signal(object)
    pip_drag_moved = Signal(object, object)
    pip_drag_released = Signal(object, object)

    def __init__(
        self,
        osc_item_or_model: object,
        *,
        circuit_provider: Callable[[], Circuit] | None = None,
        nets_provider: Callable[[], dict[str, str]] | None = None,
        timebase_changed_callback: Callable[[], None] | None = None,
        is_simulation_running_provider: Callable[[], bool] | None = None,
        engine_mode_provider: Callable[[], str] | None = None,
        closed_callback: Callable[[DSOOscilloscopeDialog], None] | None = None,
        theme: ThemeMode | str = ThemeMode.DARK,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeMode = resolve_theme_mode(theme)
        self._dso_tokens: dict[str, str] = get_dso_theme_tokens(self._theme)
        self._rotary_knobs: list[_ModernRotaryKnob] = []
        if isinstance(osc_item_or_model, Oscilloscope):
            self.osc_item = None
            self.osc_component: Oscilloscope = osc_item_or_model
        else:
            self.osc_item = osc_item_or_model
            self.osc_component = osc_item_or_model.component  # type: ignore[attr-defined]

        self._circuit_provider = circuit_provider
        self._nets_provider = nets_provider
        self._timebase_changed_callback = timebase_changed_callback
        self._is_sim_running_provider = is_simulation_running_provider
        self._engine_mode_provider = engine_mode_provider
        self._closed_callback = closed_callback
        self.state: DSOState = recall_setup_json(self.osc_component.dso_state_json)
        self._latest_frame: DSOFrame | None = None
        self.active_menu: str = "CH1"
        self.menu_visible: bool = True
        self._saved_setup_slot: str = ""
        self._syncing_dials: bool = False

        self._ring_buffer: DSORingBuffer = DSORingBuffer(
            capacity=65536, sec_per_div=self.state.horizontal.sec_per_div
        )
        self._last_live_t: float | None = None
        self._last_readout_update_s: float = 0.0
        self._live_step_counter: int = 0
        self._received_sample_blocks: bool = False
        self._cached_nets: dict[str, str] = {}
        self._dirty: bool = False
        self._is_closed: bool = False
        self._single_trig_t: float | None = None
        self._single_hold_locked: bool = False
        self._pip_minimized: bool = False
        self._pip_card: object | None = None
        self._is_dragging_window: bool = False
        self._last_running_style: bool | None = None

        self.setWindowTitle(f"{self.osc_component.name} — DSO-1062D Benchtop Oscilloscope")
        self.setMinimumSize(980, 620)
        self.resize(1100, 680)
        self._build_ui()

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._refresh_timer.setInterval(16)
        self._refresh_timer.timeout.connect(self._on_refresh_timer)
        self._refresh_timer.start()

        self._sec_div_debounce_timer = QTimer(self)
        self._sec_div_debounce_timer.setSingleShot(True)
        self._sec_div_debounce_timer.setInterval(45)
        self._sec_div_debounce_timer.timeout.connect(self._on_sec_div_debounced)

        self._drag_release_timer = QTimer(self)
        self._drag_release_timer.setInterval(80)
        self._drag_release_timer.timeout.connect(self._poll_drag_release)

        self._sync_ui_from_state()
        self.refresh_net_labels()

    @property
    def is_pip_minimized(self) -> bool:
        return bool(self._pip_minimized)

    def attach_pip_card(self, card: object | None) -> None:
        self._pip_card = card
        self._pip_minimized = card is not None

    def detach_pip_card(self) -> None:
        self._pip_card = None
        self._pip_minimized = False

    def minimize_to_pip(self) -> None:
        """Collapse this full benchtop dialog into the floating PiP instrument tray."""
        if self._is_closed:
            return
        self._pip_minimized = True
        self.hide()
        self.pip_minimize_requested.emit(self)

    def restore_from_pip(self) -> None:
        """Restore this dialog from its PiP card back to the full benchtop window."""
        self._pip_minimized = False
        self._pip_card = None
        self.pip_restore_requested.emit(self)
        self.show()
        self.raise_()
        self.activateWindow()

    def moveEvent(self, event: QMoveEvent) -> None:  # type: ignore[override]
        super().moveEvent(event)
        if not self._is_closed and self.isVisible() and (QApplication.mouseButtons() & Qt.MouseButton.LeftButton):
            self._is_dragging_window = True
            self.pip_drag_moved.emit(self, QCursor.pos())
            if not self._drag_release_timer.isActive():
                self._drag_release_timer.start()

    def _poll_drag_release(self) -> None:
        if not (QApplication.mouseButtons() & Qt.MouseButton.LeftButton):
            self._drag_release_timer.stop()
            if self._is_dragging_window:
                self._is_dragging_window = False
                self.pip_drag_released.emit(self, QCursor.pos())

    @property
    def latest_frame(self) -> DSOFrame | None:
        if self._dirty and not self._is_closed:
            self._flush_dirty_frame(force_readouts=True)
        return self._latest_frame

    @latest_frame.setter
    def latest_frame(self, value: DSOFrame | None) -> None:
        self._latest_frame = value

    def _is_sim_currently_running(self) -> bool:
        if self._is_sim_running_provider is not None:
            try:
                return bool(self._is_sim_running_provider())
            except Exception:
                return False
        return False

    def load_ring_buffer(
        self,
        times: np.ndarray,
        ch1: np.ndarray,
        ch2: np.ndarray,
        ext: np.ndarray | None = None,
    ) -> None:
        """Populate the 65k NumPy circular buffer and mark the display dirty."""
        t_arr = np.asarray(times, dtype=np.float64)
        c1_arr = np.asarray(ch1, dtype=np.float64)
        c2_arr = np.asarray(ch2, dtype=np.float64)
        e_arr = np.asarray(ext, dtype=np.float64) if ext is not None else np.zeros_like(c1_arr)
        self._ring_buffer.set_arrays(t_arr, c1_arr, c2_arr, e_arr)
        self._last_live_t = self._ring_buffer.last_time()
        self._dirty = True

    def _on_refresh_timer(self) -> None:
        if self._is_closed or not self._dirty:
            return
        self._flush_dirty_frame(force_readouts=False)

    def _flush_dirty_frame(
        self,
        *,
        force_readouts: bool = False,
        skip_readouts: bool = False,
    ) -> None:
        if self._is_closed:
            return
        self._dirty = False
        t_arr, c1, c2, ext = self._raw_arrays_for_processing()
        if len(t_arr) >= 2:
            now = time.perf_counter()
            due_meas = False if skip_readouts else bool(
                force_readouts
                or (self._latest_frame is None)
                or (self.state.trigger.mode.upper() == "SINGLE")
                or ((now - self._last_readout_update_s) >= 0.125)
            )
            self._latest_frame = process_dso_capture(
                t_arr,
                c1,
                c2,
                ext,
                self.state,
                prev_frame=self._latest_frame,
                live_streaming=self._received_sample_blocks,
                compute_measurements=due_meas,
                compute_fft=due_meas,
            )
            if due_meas:
                self._last_readout_update_s = now
            if self.state.trigger.mode.upper() == "SINGLE" and not self.state.trigger.single_armed:
                self._single_hold_locked = False
            self._push_mini_preview(update_pip=False)
            self._sync_ui_from_state()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._is_closed = True
        self._dirty = False
        self._pip_minimized = False
        self._pip_card = None
        if hasattr(self, "_refresh_timer"):
            self._refresh_timer.stop()
        if hasattr(self, "_sec_div_debounce_timer"):
            self._sec_div_debounce_timer.stop()
        if hasattr(self, "_drag_release_timer"):
            self._drag_release_timer.stop()
        if self._closed_callback is not None:
            try:
                self._closed_callback(self)
            except Exception:
                pass
        super().closeEvent(event)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        # Top dark nameplate banner
        header = QFrame(self)
        self._header_frame = header
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(10, 5, 10, 5)
        name_lbl = QLabel(f"OHMBENCH DSO-1062D  |  {self.osc_component.name}  —  2 CHANNEL DIGITAL STORAGE OSCILLOSCOPE")
        self._header_title_lbl = name_lbl
        h_lay.addWidget(name_lbl)
        h_lay.addStretch(1)
        self.status_badge = QLabel("60MHz  1GSa/s")
        h_lay.addWidget(self.status_badge)
        self.btn_pip_minimize = QPushButton("⤓ Mini (PiP)", self)
        self.btn_pip_minimize.setObjectName("dso_btn_pip_minimize")
        self.btn_pip_minimize.setToolTip("Minimize to Floating Picture-in-Picture (PiP) card on canvas")
        self.btn_pip_minimize.clicked.connect(self.minimize_to_pip)
        h_lay.addWidget(self.btn_pip_minimize)
        root.addWidget(header)

        # Center split: Left LCD + Softkey F0..F7 column | Right chassis controls
        body = QHBoxLayout()
        body.setSpacing(8)

        # Left LCD + softkey column + bottom BNC strip
        left_col = QVBoxLayout()
        left_col.setSpacing(6)
        lcd_row = QHBoxLayout()
        lcd_row.setSpacing(4)

        self.screen_widget = _DSOScreenWidget(self)
        self.screen_widget.cursors_changed.connect(self._on_screen_cursors_changed)
        lcd_row.addWidget(self.screen_widget, 1)

        soft_col = QVBoxLayout()
        soft_col.setSpacing(4)
        self.multipurpose_dial = _ModernRotaryKnob(self)
        self.multipurpose_dial.setObjectName("dso_multipurpose_dial")
        self.multipurpose_dial.setFixedSize(36, 36)
        self.multipurpose_dial.setWrapping(True)
        self.multipurpose_dial.setRange(0, 23)
        self.multipurpose_dial.valueChanged.connect(self._on_multipurpose_dial)
        self._rotary_knobs.append(self.multipurpose_dial)
        soft_col.addWidget(self.multipurpose_dial, alignment=Qt.AlignmentFlag.AlignCenter)

        self.softkey_buttons: list[QPushButton] = []
        for idx in range(7):
            btn = QPushButton(f"F{idx}", self)
            btn.setObjectName(f"dso_softkey_f{idx}")
            btn.setFixedSize(36, 36)
            btn.clicked.connect(lambda _=False, k=idx: self.trigger_softkey(k))
            self.softkey_buttons.append(btn)
            soft_col.addWidget(btn)

        self.btn_menu_hide = QPushButton("F7\nHide", self)
        self.btn_menu_hide.setObjectName("dso_btn_menu_hide")
        self.btn_menu_hide.setFixedSize(36, 36)
        self.btn_menu_hide.clicked.connect(self._toggle_menu_visible)
        soft_col.addWidget(self.btn_menu_hide)
        lcd_row.addLayout(soft_col)
        left_col.addLayout(lcd_row, 1)

        # Bottom BNC jack visual strip
        bnc_bar = QFrame(self)
        self.bnc_bar = bnc_bar
        bnc_bar.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        bnc_lay = QHBoxLayout(bnc_bar)
        bnc_lay.setContentsMargins(10, 4, 10, 4)
        self.bnc_labels: dict[str, QLabel] = {}
        for pin_name, _ring_col, cap in (
            ("CH1", "#EAB308", "CH1"),
            ("CH2", "#06B6D4", "CH2"),
            ("GND", "#64748B", "GND (300V CAT II)"),
            ("EXT_TRIG", "#38BDF8", "EXT TRIG"),
        ):
            chip = QLabel(f"◉ {cap}: --", self)
            self.bnc_labels[pin_name] = chip
            bnc_lay.addWidget(chip)
        bnc_lay.addStretch(1)
        left_col.addWidget(bnc_bar)

        body.addLayout(left_col, 3)

        # Right front-panel matrix & rotary knobs
        right_panel = QVBoxLayout()
        right_panel.setSpacing(6)

        # Top control matrix + Run cluster
        top_grid = QGridLayout()
        top_grid.setSpacing(4)
        self.btn_save_recall = self._make_menu_btn("SAVE/\nRECALL", "SAVE/RECALL", top_grid, 0, 0)
        self.btn_measure = self._make_menu_btn("MEASURE", "MEASURE", top_grid, 0, 1)
        self.btn_acquire = self._make_menu_btn("ACQUIRE", "ACQUIRE", top_grid, 0, 2)
        self.btn_auto_set = QPushButton("AUTO\nSET", self)
        self.btn_auto_set.clicked.connect(self._on_auto_set)
        top_grid.addWidget(self.btn_auto_set, 0, 3)

        self.btn_utility = self._make_menu_btn("UTILITY", "UTILITY", top_grid, 1, 0)
        self.btn_cursor = self._make_menu_btn("CURSOR", "CURSOR", top_grid, 1, 1)
        self.btn_display = self._make_menu_btn("DISPLAY", "DISPLAY", top_grid, 1, 2)
        self.btn_run_stop = QPushButton("RUN /\nSTOP", self)
        self.btn_run_stop.clicked.connect(self._on_run_stop)
        top_grid.addWidget(self.btn_run_stop, 1, 3)

        self.btn_help = QPushButton("HELP", self)
        self.btn_help.clicked.connect(self._on_help)
        top_grid.addWidget(self.btn_help, 2, 0)
        self.btn_default_setup = QPushButton("DEFAULT\nSETUP", self)
        self.btn_default_setup.clicked.connect(self._on_default_setup)
        top_grid.addWidget(self.btn_default_setup, 2, 1)
        self.btn_save_usb = QPushButton("SAVE TO\nUSB", self)
        self.btn_save_usb.clicked.connect(self._on_save_to_usb)
        top_grid.addWidget(self.btn_save_usb, 2, 2)
        self.btn_single_seq = QPushButton("SINGLE\nSEQ", self)
        self.btn_single_seq.clicked.connect(self._on_single_seq)
        top_grid.addWidget(self.btn_single_seq, 2, 3)
        right_panel.addLayout(top_grid)

        # VERTICAL chassis group
        vert_grp = QGroupBox("VERTICAL", self)
        self._vert_grp = vert_grp
        v_grid = QGridLayout(vert_grp)
        v_grid.setSpacing(4)
        self.ch1_pos_dial = self._make_rotary(34, -40, 40, self._on_ch1_pos_dial)
        self.ch2_pos_dial = self._make_rotary(34, -40, 40, self._on_ch2_pos_dial)
        self.ch1_vdiv_dial = self._make_rotary(46, 0, len(DSO_VOLTS_PER_DIV) - 1, self._on_ch1_vdiv_dial)
        self.ch2_vdiv_dial = self._make_rotary(46, 0, len(DSO_VOLTS_PER_DIV) - 1, self._on_ch2_vdiv_dial)

        v_grid.addWidget(QLabel("CH1 Pos", self), 0, 0, alignment=Qt.AlignmentFlag.AlignCenter)
        v_grid.addWidget(QLabel("Math", self), 0, 1, alignment=Qt.AlignmentFlag.AlignCenter)
        v_grid.addWidget(QLabel("CH2 Pos", self), 0, 2, alignment=Qt.AlignmentFlag.AlignCenter)
        v_grid.addWidget(self.ch1_pos_dial, 1, 0, alignment=Qt.AlignmentFlag.AlignCenter)
        self.btn_math_menu = QPushButton("MATH\nMENU", self)
        self.btn_math_menu.clicked.connect(lambda: self.select_menu("MATH"))
        v_grid.addWidget(self.btn_math_menu, 1, 1)
        v_grid.addWidget(self.ch2_pos_dial, 1, 2, alignment=Qt.AlignmentFlag.AlignCenter)

        self.btn_ch1_menu = QPushButton("CH1\nMENU", self)
        self.btn_ch1_menu.clicked.connect(lambda: self.select_menu("CH1"))
        v_grid.addWidget(self.btn_ch1_menu, 2, 0)
        self.btn_ch2_menu = QPushButton("CH2\nMENU", self)
        self.btn_ch2_menu.clicked.connect(lambda: self.select_menu("CH2"))
        v_grid.addWidget(self.btn_ch2_menu, 2, 2)

        v_grid.addWidget(self.ch1_vdiv_dial, 3, 0, alignment=Qt.AlignmentFlag.AlignCenter)
        v_grid.addWidget(QLabel("VOLTS/DIV", self), 3, 1, alignment=Qt.AlignmentFlag.AlignCenter)
        v_grid.addWidget(self.ch2_vdiv_dial, 3, 2, alignment=Qt.AlignmentFlag.AlignCenter)
        self.ch1_vdiv_readout = QLabel("2 V/div", self)
        self.ch2_vdiv_readout = QLabel("2 V/div", self)
        v_grid.addWidget(self.ch1_vdiv_readout, 4, 0, alignment=Qt.AlignmentFlag.AlignCenter)
        v_grid.addWidget(self.ch2_vdiv_readout, 4, 2, alignment=Qt.AlignmentFlag.AlignCenter)
        right_panel.addWidget(vert_grp)

        # HORIZONTAL & TRIGGER side-by-side groups
        ht_row = QHBoxLayout()
        horiz_grp = QGroupBox("HORIZONTAL", self)
        self._horiz_grp = horiz_grp
        h_grid = QVBoxLayout(horiz_grp)
        self.horiz_pos_dial = self._make_rotary(34, -50, 50, self._on_horiz_pos_dial)
        h_grid.addWidget(QLabel("Position", self), alignment=Qt.AlignmentFlag.AlignCenter)
        h_grid.addWidget(self.horiz_pos_dial, alignment=Qt.AlignmentFlag.AlignCenter)
        self.btn_horiz_menu = QPushButton("HORIZ MENU", self)
        self.btn_horiz_menu.clicked.connect(lambda: self.select_menu("HORIZ"))
        h_grid.addWidget(self.btn_horiz_menu)
        self.sec_div_dial = self._make_rotary(46, 0, len(DSO_SEC_PER_DIV) - 1, self._on_sec_div_dial)
        h_grid.addWidget(self.sec_div_dial, alignment=Qt.AlignmentFlag.AlignCenter)
        self.sec_div_readout = QLabel("1 ms/div", self)
        h_grid.addWidget(self.sec_div_readout, alignment=Qt.AlignmentFlag.AlignCenter)
        ht_row.addWidget(horiz_grp)

        trig_grp = QGroupBox("TRIGGER", self)
        self._trig_grp = trig_grp
        t_grid = QVBoxLayout(trig_grp)
        self.trig_level_dial = self._make_rotary(40, -100, 100, self._on_trig_level_dial)
        t_grid.addWidget(QLabel("LEVEL", self), alignment=Qt.AlignmentFlag.AlignCenter)
        t_grid.addWidget(self.trig_level_dial, alignment=Qt.AlignmentFlag.AlignCenter)
        self.btn_trig_menu = QPushButton("TRIG MENU", self)
        self.btn_trig_menu.clicked.connect(lambda: self.select_menu("TRIG"))
        t_grid.addWidget(self.btn_trig_menu)
        self.btn_set_50 = QPushButton("SET TO 50%", self)
        self.btn_set_50.clicked.connect(self._on_set_to_50)
        t_grid.addWidget(self.btn_set_50)
        self.btn_force_trig = QPushButton("FORCE TRIG", self)
        self.btn_force_trig.clicked.connect(self._on_force_trig)
        t_grid.addWidget(self.btn_force_trig)
        self.trig_lvl_readout = QLabel("0.00 V", self)
        t_grid.addWidget(self.trig_lvl_readout, alignment=Qt.AlignmentFlag.AlignCenter)
        ht_row.addWidget(trig_grp)
        right_panel.addLayout(ht_row)

        self.knob_status_label = QLabel("Ready — DSO-1062D", self)
        right_panel.addWidget(self.knob_status_label)
        right_panel.addStretch(1)

        body.addLayout(right_panel, 2)
        root.addLayout(body, 1)
        self.set_theme(self._theme)

    def set_theme(self, theme: ThemeMode | str) -> None:
        """Apply theme-safe modern instrument bezel and WCAG AA contrast styling."""
        self._theme = resolve_theme_mode(theme)
        tok = get_dso_theme_tokens(self._theme)
        self._dso_tokens = tok
        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {tok['bezel_bg']};
                color: {tok['label_fg']};
                font-family: "Segoe UI", sans-serif;
            }}
            QGroupBox {{
                background-color: {tok['card_bg']};
                border: 1px solid {tok['card_border']};
                border-radius: 6px;
                margin-top: 10px;
                padding-top: 6px;
                font-weight: 700;
                font-size: 10px;
                color: {tok['card_title']};
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 8px;
                padding: 0 4px;
                color: {tok['card_title']};
                background-color: {tok['bezel_bg']};
            }}
            QLabel {{
                color: {tok['label_fg']};
                background-color: transparent;
                font-size: 10.5px;
                font-weight: 600;
            }}
            QPushButton {{
                background-color: {tok['btn_bg']};
                color: {tok['btn_fg']};
                border: 1px solid {tok['btn_border']};
                border-radius: 4px;
                padding: 4px 6px;
                font-size: 10px;
                font-weight: 600;
            }}
            QPushButton:hover {{ background-color: {tok['btn_hover']}; }}
            QPushButton:pressed {{ background-color: {tok['btn_pressed']}; }}
            """
        )
        if hasattr(self, "_header_frame"):
            self._header_frame.setStyleSheet(
                f"QFrame {{ background-color: {tok['header_bg']}; "
                f"border: 1px solid {tok['header_border']}; border-radius: 5px; }}"
            )
        if hasattr(self, "_header_title_lbl"):
            self._header_title_lbl.setStyleSheet(
                f"color: {tok['header_fg']}; background: transparent; font-weight: bold; font-size: 11px;"
            )
        if hasattr(self, "status_badge"):
            self.status_badge.setStyleSheet(
                f"color: {tok['badge_fg']}; background: transparent; font-weight: bold; font-size: 10px;"
            )
        if hasattr(self, "btn_pip_minimize"):
            self.btn_pip_minimize.setStyleSheet(
                f"QPushButton {{ background-color: {tok['pip_bg']}; color: {tok['pip_fg']}; "
                f"border: 1px solid {tok['pip_border']}; border-radius: 4px; padding: 3px 8px; font-weight: bold; }}"
                f"QPushButton:hover {{ background-color: #0284C7; color: #FFFFFF; }}"
            )
        if hasattr(self, "bnc_bar"):
            self.bnc_bar.setStyleSheet(
                f"QFrame {{ background-color: {tok['bnc_bar_bg']}; "
                f"border: 1px solid {tok['bnc_bar_border']}; border-radius: 5px; }}"
            )
        for lbl_readout in (
            getattr(self, "ch1_vdiv_readout", None),
            getattr(self, "ch2_vdiv_readout", None),
            getattr(self, "sec_div_readout", None),
            getattr(self, "trig_lvl_readout", None),
        ):
            if lbl_readout is not None:
                lbl_readout.setStyleSheet(
                    f"color: {tok['readout_fg']}; background: transparent; "
                    f"font-family: Consolas, monospace; font-size: 10.5px; font-weight: 700;"
                )
        if hasattr(self, "btn_auto_set"):
            self.btn_auto_set.setStyleSheet(
                f"QPushButton {{ background-color: {tok['auto_bg']}; color: {tok['auto_fg']}; "
                f"border: 1px solid #CA8A04; border-radius: 4px; font-weight: 700; }}"
            )
        if hasattr(self, "btn_math_menu"):
            self.btn_math_menu.setStyleSheet(
                f"QPushButton {{ background-color: {tok['math_bg']}; color: {tok['math_fg']}; "
                f"border: 1px solid #DB2777; border-radius: 4px; font-weight: 700; }}"
            )
        if hasattr(self, "btn_ch1_menu"):
            self.btn_ch1_menu.setStyleSheet(
                f"QPushButton {{ background-color: {tok['ch1_bg']}; color: {tok['ch1_fg']}; "
                f"border: 1px solid #CA8A04; border-radius: 4px; font-weight: 700; }}"
            )
        if hasattr(self, "btn_ch2_menu"):
            self.btn_ch2_menu.setStyleSheet(
                f"QPushButton {{ background-color: {tok['ch2_bg']}; color: {tok['ch2_fg']}; "
                f"border: 1px solid #0891B2; border-radius: 4px; font-weight: 700; }}"
            )
        if hasattr(self, "knob_status_label"):
            self.knob_status_label.setStyleSheet(
                f"color: {tok['status_fg']}; background-color: {tok['status_bg']}; "
                f"border: 1px solid {tok['status_border']}; border-radius: 4px; "
                f"padding: 4px 8px; font-size: 10px; font-weight: 600;"
            )
        dark_knobs = tok["is_dark"] == "1"
        for knob in getattr(self, "_rotary_knobs", ()):
            knob.set_dark_mode(dark_knobs)
        self._last_running_style = None
        if hasattr(self, "btn_run_stop"):
            run_state = bool(self.state.running)
            self._last_running_style = run_state
            if run_state:
                self.btn_run_stop.setStyleSheet(
                    f"QPushButton {{ background-color: {tok['run_bg']}; color: {tok['run_fg']}; "
                    f"border: 1px solid #16A34A; border-radius: 4px; font-weight: 700; }}"
                )
            else:
                self.btn_run_stop.setStyleSheet(
                    f"QPushButton {{ background-color: {tok['stop_bg']}; color: {tok['stop_fg']}; "
                    f"border: 1px solid #B91C1C; border-radius: 4px; font-weight: 700; }}"
                )
        if hasattr(self, "bnc_labels"):
            self.refresh_net_labels()

    def _make_menu_btn(self, text: str, menu_name: str, grid: QGridLayout, r: int, c: int) -> QPushButton:
        btn = QPushButton(text, self)
        btn.clicked.connect(lambda _=False, m=menu_name: self.select_menu(m))
        grid.addWidget(btn, r, c)
        return btn

    def _make_rotary(self, size: int, min_v: int, max_v: int, slot) -> _ModernRotaryKnob:
        d = _ModernRotaryKnob(self)
        d.setFixedSize(size, size)
        d.setRange(min_v, max_v)
        d.setNotchesVisible(True)
        d.valueChanged.connect(slot)
        self._rotary_knobs.append(d)
        return d

    def select_menu(self, menu_name: str) -> None:
        key = menu_name.strip().upper()
        if key not in DSO_MENU_NAMES:
            return
        self.active_menu = key
        self.menu_visible = True
        self._sync_ui_from_state()

    def _toggle_menu_visible(self) -> None:
        self.menu_visible = not self.menu_visible
        self._sync_ui_from_state()

    def _menu_options(self) -> list[tuple[str, str]]:
        m = self.active_menu
        s = self.state
        if m in ("CH1", "CH2"):
            ch = s.ch1 if m == "CH1" else s.ch2
            return [
                ("Channel", "ON" if ch.enabled else "OFF"),
                ("Coupling", ch.coupling),
                ("BW Limit", "20 MHz" if ch.bw_limit else "OFF"),
                ("Probe", f"{int(ch.probe_atten)}X"),
                ("Invert", "ON" if ch.invert else "OFF"),
                ("V/div +", format_vdiv(_step_table(ch.volts_per_div, DSO_VOLTS_PER_DIV, 1))),
                ("V/div -", format_vdiv(_step_table(ch.volts_per_div, DSO_VOLTS_PER_DIV, -1))),
            ]
        if m == "MATH":
            return [
                ("Math", "ON" if s.math.enabled else "OFF"),
                ("Operator", s.math.operation),
                ("FFT Src", s.math.fft_source),
                ("Window", s.math.fft_window),
                ("Scale +", format_vdiv(_step_table(s.math.scale, DSO_VOLTS_PER_DIV, 1))),
                ("Scale -", format_vdiv(_step_table(s.math.scale, DSO_VOLTS_PER_DIV, -1))),
                ("Zero Pos", f"{s.math.position_div:+.1f} div"),
            ]
        if m == "ACQUIRE":
            return [
                ("Acq Type", s.acquire.acq_type),
                ("Mode", s.acquire.acq_mode),
                ("Averages", str(s.acquire.avg_count)),
                ("MemDepth", f"{s.acquire.mem_depth // 1000}k"),
                ("Restore", "Defaults"),
            ]
        if m == "MEASURE":
            m1 = self._latest_frame.ch1_meas if self._latest_frame else None
            return [
                ("Show All", "ON" if s.auto_measure_enabled else "OFF"),
                ("Source", s.trigger.source if s.trigger.source in ("CH1", "CH2") else "CH1"),
                ("Vpp", format_engineering_value(m1.v_pp, "V", 3) if m1 else "--"),
                ("Vrms", format_engineering_value(m1.v_rms, "V", 3) if m1 else "--"),
                ("Freq", format_engineering_value(m1.freq_hz, "Hz", 3) if (m1 and m1.freq_hz) else "--"),
            ]
        if m == "CURSOR":
            return [
                ("Mode", s.cursors.cursor_mode),
                ("Source", s.cursors.cursor_source),
                ("C1 +", f"{s.cursors.v1:.2f}V" if s.cursors.cursor_mode == "VOLTAGE" else format_engineering_value(s.cursors.t1, "s", 3)),
                ("C1 -", "Step Down"),
                ("C2 +", f"{s.cursors.v2:.2f}V" if s.cursors.cursor_mode == "VOLTAGE" else format_engineering_value(s.cursors.t2, "s", 3)),
                ("C2 -", "Step Down"),
                ("Center", "Reset"),
            ]
        if m == "DISPLAY":
            return [
                ("Type", s.display.render_style),
                ("Persistence", "ON" if s.display.persistence else "OFF"),
                ("Grid", f"{int(round(s.display.grid_brightness * 100))}%"),
                ("Format", s.horizontal.format_mode),
                ("Clear", "Persist"),
            ]
        if m == "HORIZ":
            return [
                ("Format", s.horizontal.format_mode),
                ("Window", "ZOOM ON" if s.horizontal.zoom_enabled else "MAIN"),
                ("Sec/div -", format_sdiv(_step_table(s.horizontal.sec_per_div, DSO_SEC_PER_DIV, -1))),
                ("Sec/div +", format_sdiv(_step_table(s.horizontal.sec_per_div, DSO_SEC_PER_DIV, 1))),
                ("Delay 0", format_sdiv(s.horizontal.position_s)),
            ]
        if m == "TRIG":
            return [
                ("Source", s.trigger.source),
                ("Slope", s.trigger.slope),
                ("Mode", s.trigger.mode),
                ("Coupling", s.trigger.coupling),
                ("Set 50%", format_vdiv(s.trigger.level_v)),
                ("Force", "Trigger Now"),
                ("Holdoff", format_sdiv(s.trigger.holdoff_s)),
            ]
        if m == "SAVE/RECALL":
            return [
                ("Save PNG", "To File"),
                ("Save CSV", "Waveform"),
                ("Save Slot", "Slot 1"),
                ("Recall", "Slot 1" if self._saved_setup_slot else "Empty"),
                ("Factory", "Reset"),
            ]
        # UTILITY
        return [
            ("Net Sync", "Refresh"),
            ("Capture", "Burst Now"),
            ("SelfTest", "OK"),
            ("Defaults", "Reset"),
        ]

    def trigger_softkey(self, index: int) -> None:
        m = self.active_menu
        s = self.state
        if m in ("CH1", "CH2"):
            ch = s.ch1 if m == "CH1" else s.ch2
            if index == 0:
                ch.enabled = not ch.enabled
            elif index == 1:
                ch.coupling = str(_cycle_choice(ch.coupling, ("DC", "AC", "GND")))
            elif index == 2:
                ch.bw_limit = not ch.bw_limit
            elif index == 3:
                ch.probe_atten = float(_cycle_choice(ch.probe_atten, (1.0, 10.0)))
            elif index == 4:
                ch.invert = not ch.invert
                self.screen_widget.clear_persistence()
            elif index == 5:
                ch.volts_per_div = _step_table(ch.volts_per_div, DSO_VOLTS_PER_DIV, 1)
                self.screen_widget.clear_persistence()
            elif index == 6:
                ch.volts_per_div = _step_table(ch.volts_per_div, DSO_VOLTS_PER_DIV, -1)
                self.screen_widget.clear_persistence()
        elif m == "MATH":
            if index == 0:
                s.math.enabled = not s.math.enabled
            elif index == 1:
                s.math.operation = str(_cycle_choice(s.math.operation, ("CH1+CH2", "CH1-CH2", "CH1*CH2", "CH1/CH2", "FFT")))
                s.math.enabled = True
            elif index == 2:
                s.math.fft_source = "CH2" if s.math.fft_source == "CH1" else "CH1"
            elif index == 3:
                s.math.fft_window = str(_cycle_choice(s.math.fft_window, ("HANN", "HAMMING", "BLACKMAN", "RECT")))
            elif index == 4:
                s.math.scale = _step_table(s.math.scale, DSO_VOLTS_PER_DIV, 1)
            elif index == 5:
                s.math.scale = _step_table(s.math.scale, DSO_VOLTS_PER_DIV, -1)
            elif index == 6:
                s.math.position_div = 0.0
        elif m == "ACQUIRE":
            if index == 0:
                s.acquire.acq_type = "EQU_TIME" if s.acquire.acq_type == "REAL_TIME" else "REAL_TIME"
            elif index == 1:
                s.acquire.acq_mode = str(_cycle_choice(s.acquire.acq_mode, ("NORMAL", "PEAK", "AVERAGE")))
            elif index == 2:
                s.acquire.avg_count = int(_cycle_choice(s.acquire.avg_count, DSO_AVG_COUNTS))
            elif index == 3:
                s.acquire.mem_depth = int(_cycle_choice(s.acquire.mem_depth, DSO_MEM_DEPTHS))
            elif index == 4:
                s.acquire = reset_default_setup().acquire
        elif m == "MEASURE":
            if index == 0:
                s.auto_measure_enabled = not s.auto_measure_enabled
            elif index == 1:
                s.trigger.source = "CH2" if s.trigger.source == "CH1" else "CH1"
        elif m == "CURSOR":
            if index == 0:
                s.cursors.cursor_mode = str(_cycle_choice(s.cursors.cursor_mode, ("OFF", "VOLTAGE", "TIME")))
            elif index == 1:
                s.cursors.cursor_source = "CH2" if s.cursors.cursor_source == "CH1" else "CH1"
            elif index in (2, 3):
                sign = 1.0 if index == 2 else -1.0
                if s.cursors.cursor_mode == "TIME":
                    s.cursors.t1 += sign * s.horizontal.sec_per_div * 0.5
                else:
                    s.cursors.v1 += sign * s.ch1.volts_per_div * 0.25
            elif index in (4, 5):
                sign = 1.0 if index == 4 else -1.0
                if s.cursors.cursor_mode == "TIME":
                    s.cursors.t2 += sign * s.horizontal.sec_per_div * 0.5
                else:
                    s.cursors.v2 += sign * s.ch1.volts_per_div * 0.25
            elif index == 6:
                s.cursors.v1, s.cursors.v2 = -1.0, 1.0
                s.cursors.t1, s.cursors.t2 = -s.horizontal.sec_per_div, s.horizontal.sec_per_div
        elif m == "DISPLAY":
            if index == 0:
                s.display.render_style = "DOTS" if s.display.render_style == "VECTORS" else "VECTORS"
            elif index == 1:
                s.display.persistence = not s.display.persistence
                if not s.display.persistence:
                    self.screen_widget.clear_persistence()
            elif index == 2:
                s.display.grid_brightness = float(_cycle_choice(round(s.display.grid_brightness, 1), (0.8, 1.0, 0.4)))
            elif index == 3:
                s.horizontal.format_mode = "XY" if s.horizontal.format_mode == "YT" else "YT"
            elif index == 4:
                self.screen_widget.clear_persistence()
        elif m == "HORIZ":
            if index == 0:
                s.horizontal.format_mode = "XY" if s.horizontal.format_mode == "YT" else "YT"
            elif index == 1:
                s.horizontal.zoom_enabled = not s.horizontal.zoom_enabled
            elif index == 2:
                self._apply_interactive_sec_per_div(
                    _step_table(s.horizontal.sec_per_div, DSO_SEC_PER_DIV, -1)
                )
                return
            elif index == 3:
                self._apply_interactive_sec_per_div(
                    _step_table(s.horizontal.sec_per_div, DSO_SEC_PER_DIV, 1)
                )
                return
            elif index == 4:
                s.horizontal.position_s = 0.0
        elif m == "TRIG":
            if index == 0:
                s.trigger.source = str(_cycle_choice(s.trigger.source, ("CH1", "CH2", "EXT")))
            elif index == 1:
                s.trigger.slope = str(_cycle_choice(s.trigger.slope, ("RISING", "FALLING", "EITHER")))
                self.screen_widget.clear_persistence()
            elif index == 2:
                s.trigger.mode = str(_cycle_choice(s.trigger.mode, ("AUTO", "NORMAL", "SINGLE")))
                s.trigger.single_armed = s.trigger.mode == "SINGLE"
                if s.trigger.single_armed:
                    s.running = True
                    self._single_trig_t = None
                    self._single_hold_locked = False
            elif index == 3:
                s.trigger.coupling = "AC" if s.trigger.coupling == "DC" else "DC"
                self.screen_widget.clear_persistence()
            elif index == 4:
                self._on_set_to_50()
                return
            elif index == 5:
                self._on_force_trig()
                return
            elif index == 6:
                s.trigger.holdoff_s = float(_cycle_choice(s.trigger.holdoff_s, (0.0, 1e-4, 1e-3, 1e-2)))
        elif m == "SAVE/RECALL":
            if index == 0:
                self._on_save_to_usb()
                return
            if index == 1:
                path, _ = QFileDialog.getSaveFileName(self, "Save Waveform CSV", "dso_waveform.csv", "CSV (*.csv)")
                if path:
                    self.export_waveform_csv(path)
                return
            if index == 2:
                self._saved_setup_slot = save_setup_json(s)
                self.knob_status_label.setText("Setup saved to Slot 1")
            elif index == 3 and self._saved_setup_slot:
                self.state = recall_setup_json(self._saved_setup_slot)
                self.knob_status_label.setText("Recalled Slot 1 setup")
                self._notify_timebase_changed()
            elif index == 4:
                self._on_default_setup()
                return
        else:  # UTILITY
            if index in (0, 1):
                self.refresh_net_labels()
                if not self._is_sim_currently_running():
                    self.capture_from_scene()
                else:
                    self._flush_dirty_frame()
                return
            elif index == 2:
                self.knob_status_label.setText("DSO-1062D Self-Test: PASS")
            elif index == 3:
                self._on_default_setup()
                return

        self._persist_state_to_component()
        self._reprocess_or_capture()
        self._sync_ui_from_state()

    def _on_multipurpose_dial(self, val: int) -> None:
        if self._syncing_dials:
            return
        if self.active_menu == "CURSOR" and self.state.cursors.cursor_mode == "VOLTAGE":
            self.state.cursors.v1 = (val - 12) * self.state.ch1.volts_per_div * 0.25
        elif self.active_menu == "ACQUIRE":
            self.state.acquire.avg_count = DSO_AVG_COUNTS[val % len(DSO_AVG_COUNTS)]
        else:
            self.state.trigger.holdoff_s = (val % 10) * 1e-4
        self._reprocess_or_capture()
        self._sync_ui_from_state()

    def _on_ch1_pos_dial(self, val: int) -> None:
        if self._syncing_dials:
            return
        self.state.ch1.position_div = val / 10.0
        self.screen_widget.clear_persistence()
        self.knob_status_label.setText(f"CH1 Position: {self.state.ch1.position_div:+.1f} div")
        self._persist_state_to_component()
        self._sync_ui_from_state()

    def _on_ch2_pos_dial(self, val: int) -> None:
        if self._syncing_dials:
            return
        self.state.ch2.position_div = val / 10.0
        self.screen_widget.clear_persistence()
        self.knob_status_label.setText(f"CH2 Position: {self.state.ch2.position_div:+.1f} div")
        self._persist_state_to_component()
        self._sync_ui_from_state()

    def _on_ch1_vdiv_dial(self, idx: int) -> None:
        if self._syncing_dials:
            return
        self.state.ch1.volts_per_div = float(DSO_VOLTS_PER_DIV[max(0, min(len(DSO_VOLTS_PER_DIV) - 1, idx))])
        self.screen_widget.clear_persistence()
        self.knob_status_label.setText(f"CH1 Scale: {format_vdiv(self.state.ch1.volts_per_div)}/div")
        self._persist_state_to_component()
        self._sync_ui_from_state()

    def _on_ch2_vdiv_dial(self, idx: int) -> None:
        if self._syncing_dials:
            return
        self.state.ch2.volts_per_div = float(DSO_VOLTS_PER_DIV[max(0, min(len(DSO_VOLTS_PER_DIV) - 1, idx))])
        self.screen_widget.clear_persistence()
        self.knob_status_label.setText(f"CH2 Scale: {format_vdiv(self.state.ch2.volts_per_div)}/div")
        self._persist_state_to_component()
        self._sync_ui_from_state()

    def _on_horiz_pos_dial(self, val: int) -> None:
        if self._syncing_dials:
            return
        self.state.horizontal.position_s = (val / 10.0) * self.state.horizontal.sec_per_div
        self.screen_widget.clear_persistence()
        self.knob_status_label.setText(f"Horiz Pos: {format_sdiv(self.state.horizontal.position_s)}")
        self._persist_state_to_component()
        self._reprocess_or_capture()
        self._sync_ui_from_state()

    def _sync_ring_timebase(self) -> None:
        self._ring_buffer.set_timebase(self.state.horizontal.sec_per_div)

    def _notify_timebase_changed(self) -> None:
        self._sync_ring_timebase()
        if self._timebase_changed_callback is not None:
            try:
                self._timebase_changed_callback()
            except Exception:
                pass

    def _apply_interactive_sec_per_div(
        self, sec_per_div: float, *, status_prefix: bool = False
    ) -> None:
        self.state.horizontal.sec_per_div = float(sec_per_div)
        self.screen_widget.clear_persistence()
        self._sync_ring_timebase()
        if status_prefix:
            self.knob_status_label.setText(
                f"Timebase: {format_sdiv(self.state.horizontal.sec_per_div)}/div"
            )
        if len(self._ring_buffer) >= 4:
            self._flush_dirty_frame(skip_readouts=True)
        else:
            self._sync_ui_from_state()
        self._sec_div_debounce_timer.start()

    def _on_sec_div_dial(self, idx: int) -> None:
        if self._syncing_dials:
            return
        target_sd = float(DSO_SEC_PER_DIV[max(0, min(len(DSO_SEC_PER_DIV) - 1, idx))])
        self._apply_interactive_sec_per_div(target_sd, status_prefix=True)

    def _on_sec_div_debounced(self) -> None:
        if self._is_closed:
            return
        self._persist_state_to_component()
        self._notify_timebase_changed()
        self._last_readout_update_s = 0.0
        self._dirty = True
        if not self._is_sim_currently_running() and not self._received_sample_blocks:
            self.capture_from_scene()

    def _on_trig_level_dial(self, val: int) -> None:
        if self._syncing_dials:
            return
        ref_ch = self.state.ch2 if self.state.trigger.source == "CH2" else self.state.ch1
        lvl = (val / 20.0) * ref_ch.volts_per_div
        self.state.trigger.level_v = 0.0 if abs(lvl) < 1e-12 else lvl
        self.screen_widget.clear_persistence()
        self.knob_status_label.setText(f"Trigger Level: {format_engineering_value(self.state.trigger.level_v, 'V')}")
        self._persist_state_to_component()
        self._reprocess_or_capture()
        self._sync_ui_from_state()

    def _run_transient_for_dso(self, circuit: Circuit, duration: float, dt: float):
        """Run offline DSO capture using ngspice when required or selected, else MNA."""
        from circuitsim.engine.ngspice_driver import is_ngspice_available
        from circuitsim.engine.ngspice_netlist import run_ngspice_transient
        from circuitsim.engine.simulation_session import circuit_requires_ngspice

        mode_str = str(self._engine_mode_provider() if self._engine_mode_provider is not None else "auto").lower()
        use_ng = (
            mode_str != "ohmbench_live"
            and (circuit_requires_ngspice(circuit) or mode_str == "ngspice")
            and is_ngspice_available()
        )
        if use_ng:
            return run_ngspice_transient(
                circuit,
                duration_s=duration,
                dt_s=dt,
                max_step_s=dt,
                resample_uniform=True,
            )
        return MNASolver(circuit).solve_transient(duration=duration, dt=dt, max_wall_time_s=0.15)

    def _on_auto_set(self) -> None:
        if hasattr(self, "_sec_div_debounce_timer"):
            self._sec_div_debounce_timer.stop()
        self.screen_widget.clear_persistence()
        prev_sec_div = float(self.state.horizontal.sec_per_div)
        is_live = self._is_sim_currently_running() or self._received_sample_blocks
        t_arr, c1, c2, ext_arr = self._raw_arrays_for_processing()
        min_f: float | None = None
        probe_arrays: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray] | None = None

        circuit = None
        osc_in_circuit: Oscilloscope | None = None
        ac_freqs: list[float] = []
        if self._circuit_provider is not None:
            try:
                circuit = self._circuit_provider()
                circuit.validate_topology()
                for comp in circuit.flat_components():
                    if isinstance(comp, Oscilloscope) and comp.name == self.osc_component.name:
                        osc_in_circuit = comp
                    if not getattr(comp, "output_enabled", True):
                        continue
                    freq_val = getattr(comp, "frequency", None)
                    if isinstance(freq_val, (int, float)) and float(freq_val) > 0.0:
                        ac_freqs.append(float(freq_val))
                if ac_freqs:
                    min_f = min(ac_freqs)
            except Exception:
                circuit = None
                osc_in_circuit = None

        active = c1 if (self.state.ch1.enabled and len(c1) > 0 and np.ptp(c1) > 1e-6) else c2
        has_enough_cycles = False
        if len(t_arr) >= 16 and len(active) == len(t_arr):
            span = float(t_arr[-1] - t_arr[0])
            est_f = estimate_signal_frequency(t_arr, active)
            if min_f is not None:
                has_enough_cycles = (
                    est_f is not None
                    and est_f > 0.0
                    and span >= (2.0 / min_f)
                )
            else:
                has_enough_cycles = est_f is not None or span >= 0.02

        if not has_enough_cycles and circuit is not None and osc_in_circuit is not None:
            probe_dur = min(
                max((6.0 / min_f) if min_f is not None else 0.06, 1e-5 if min_f is not None else 0.06),
                0.5,
            )
            max_f = max(ac_freqs) if ac_freqs else 100.0
            dt = max(min(probe_dur / 2000.0, 1.0 / (64.0 * max(max_f, 50.0))), probe_dur / 2500.0, 1e-7)
            tr = self._run_transient_for_dso(circuit, probe_dur, dt)
            gnd_wired = circuit.is_oscilloscope_gnd_wired(osc_in_circuit)
            vg = (
                tr.node_voltages[osc_in_circuit.node_gnd]
                if (gnd_wired and osc_in_circuit.node_gnd in tr.node_voltages)
                else np.zeros_like(tr.times)
            )
            p_c1 = tr.node_voltages.get(osc_in_circuit.node_ch1, np.zeros_like(tr.times)) - vg
            p_c2 = tr.node_voltages.get(osc_in_circuit.node_ch2, np.zeros_like(tr.times)) - vg
            p_ext = tr.node_voltages.get(osc_in_circuit.node_ext_trig, np.zeros_like(tr.times)) - vg
            probe_arrays = (tr.times, p_c1, p_c2, p_ext)
            if not is_live:
                self._ring_buffer.set_arrays(tr.times, p_c1, p_c2, p_ext)
            t_arr, c1, c2, ext_arr = tr.times, p_c1, p_c2, p_ext

        if len(t_arr) >= 4:
            self.state = auto_set_dso(
                t_arr, c1, c2, self.state, source_freq_hint_hz=min_f
            )
        elif not self._is_sim_currently_running():
            self.capture_from_scene()
            t_arr, c1, c2, ext_arr = self._raw_arrays_for_processing()
            self.state = auto_set_dso(
                t_arr, c1, c2, self.state, source_freq_hint_hz=min_f
            )
        elif min_f is not None:
            self.state = auto_set_dso(
                t_arr, c1, c2, self.state, source_freq_hint_hz=min_f
            )

        if abs(self.state.trigger.level_v) < 1e-12:
            self.state.trigger.level_v = 0.0

        if is_live and float(self.state.horizontal.sec_per_div) < prev_sec_div - 1e-12:
            # Flush stale coarse samples so finer-dt live samples fill cleanly
            self._ring_buffer.clear()
            self._last_live_t = None

        self.knob_status_label.setText("AUTO SET complete")
        self._persist_state_to_component()
        self._notify_timebase_changed()
        if probe_arrays is not None and len(probe_arrays[0]) >= 4:
            self._latest_frame = process_dso_capture(
                probe_arrays[0],
                probe_arrays[1],
                probe_arrays[2],
                probe_arrays[3],
                self.state,
                prev_frame=self._latest_frame,
                live_streaming=False,
            )
            self._last_readout_update_s = time.perf_counter()
            self._push_mini_preview(update_pip=False)
        elif len(self._ring_buffer) >= 16 or self._latest_frame is not None:
            self._reprocess_or_capture()
        elif not self._is_sim_currently_running():
            self.capture_from_scene()
        self._sync_ui_from_state()

    def _on_run_stop(self) -> None:
        self.state.running = not self.state.running
        if self.state.running and self.state.trigger.mode == "SINGLE":
            self.state.trigger.single_armed = True
            self._single_trig_t = None
            self._single_hold_locked = False
        self.knob_status_label.setText("Running" if self.state.running else "Stopped (Hold)")
        self._persist_state_to_component()
        if not self.state.running:
            if self._latest_frame is not None or len(self._ring_buffer) >= 16:
                self._reprocess_or_capture()
        else:
            self._single_hold_locked = False
            self._single_trig_t = None
            self._last_live_t = None
            self.screen_widget.clear_persistence()
            is_live = self._is_sim_currently_running() or self._received_sample_blocks
            if is_live:
                # Discard stale pre-pause samples while holding _latest_frame cleanly until fresh samples arrive
                self._ring_buffer.clear()
            self._notify_timebase_changed()
            if hasattr(self, "_refresh_timer") and not self._refresh_timer.isActive():
                self._refresh_timer.start()
            self._dirty = True
            if not is_live:
                if len(self._ring_buffer) >= 16:
                    self._reprocess_or_capture()
                elif self._circuit_provider is not None:
                    self.capture_from_scene()
        self._sync_ui_from_state()

    def _on_single_seq(self) -> None:
        self.state.trigger.mode = "SINGLE"
        self.state.trigger.single_armed = True
        self.state.running = True
        self._single_trig_t = None
        self._single_hold_locked = False
        self.knob_status_label.setText("SINGLE SEQ armed")
        self._persist_state_to_component()
        if not self._is_sim_currently_running() and not self._received_sample_blocks:
            self.capture_from_scene()
        else:
            self._reprocess_or_capture()
        self._sync_ui_from_state()

    def _on_default_setup(self) -> None:
        self.state = reset_default_setup()
        self.screen_widget.clear_persistence()
        self._single_trig_t = None
        self._single_hold_locked = False
        self.knob_status_label.setText("Factory default setup restored")
        self._persist_state_to_component()
        self._notify_timebase_changed()
        if not self._is_sim_currently_running() and not self._received_sample_blocks:
            self.capture_from_scene()
        else:
            self._reprocess_or_capture()
        self._sync_ui_from_state()

    def _on_set_to_50(self) -> None:
        _, c1, c2, ext = self._raw_arrays_for_processing()
        src = c2 if self.state.trigger.source == "CH2" else (ext if self.state.trigger.source == "EXT" else c1)
        if len(src) > 0:
            self.state.trigger.level_v = compute_set_to_50_percent(src)
        elif self.latest_frame is not None:
            sig = self.latest_frame.ch2_v if self.state.trigger.source == "CH2" else self.latest_frame.ch1_v
            self.state.trigger.level_v = compute_set_to_50_percent(sig)
        if abs(self.state.trigger.level_v) < 1e-12:
            self.state.trigger.level_v = 0.0
        self.screen_widget.clear_persistence()
        self.knob_status_label.setText(f"Trigger set to 50%: {format_engineering_value(self.state.trigger.level_v, 'V')}")
        self._persist_state_to_component()
        self._reprocess_or_capture()
        self._sync_ui_from_state()

    def _on_force_trig(self) -> None:
        self.state.trigger.forced = True
        self.screen_widget.clear_persistence()
        self.knob_status_label.setText("Trigger forced")
        self._reprocess_or_capture()
        self._sync_ui_from_state()

    def _on_help(self) -> None:
        QMessageBox.information(
            self,
            "DSO-1062D Quick Guide",
            "• Connect CH1 (Yellow), CH2 (Cyan), EXT TRIG, and GND (optional) on the schematic.\n"
            "• Click AUTO SET to auto-scale V/div, timebase (~2–4 cycles), and 50% trigger.\n"
            "• Use CH1/CH2/MATH/CURSOR/MEASURE/DISPLAY/TRIG buttons + F0–F6 softkeys.\n"
            "• In CURSOR mode, drag the dashed cursor lines directly on the LCD.\n"
            "• Click SAVE TO USB to export a PNG screenshot and CSV waveform.",
        )

    def _on_save_to_usb(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Save DSO Screenshot (.png)", f"{self.osc_component.name}_screen.png", "PNG Image (*.png)"
        )
        if not path:
            return
        self.export_screen_png(path)
        csv_path = str(Path(path).with_suffix(".csv"))
        self.export_waveform_csv(csv_path)
        self.knob_status_label.setText(f"Saved PNG + CSV: {Path(path).name}")

    def _on_screen_cursors_changed(self) -> None:
        self._persist_state_to_component()
        self._reprocess_or_capture()
        self._sync_ui_from_state()

    def _persist_state_to_component(self) -> None:
        self.osc_component.dso_state_json = save_setup_json(self.state)

    def _raw_arrays_for_processing(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        if len(self._ring_buffer) >= 4:
            return self._ring_buffer.ordered_arrays()
        if self._latest_frame is not None and len(self._latest_frame.times_rel_s) >= 2:
            return (
                self._latest_frame.times_rel_s,
                self._latest_frame.ch1_v,
                self._latest_frame.ch2_v,
                np.zeros_like(self._latest_frame.ch1_v),
            )
        return tuple(np.empty(0, dtype=np.float64) for _ in range(4))  # type: ignore[return-value]

    def _reprocess_or_capture(self) -> None:
        t_arr, c1, c2, ext = self._raw_arrays_for_processing()
        if len(t_arr) >= 4:
            self._dirty = False
            self._latest_frame = process_dso_capture(
                t_arr,
                c1,
                c2,
                ext,
                self.state,
                prev_frame=self._latest_frame,
                live_streaming=self._received_sample_blocks,
            )
            self._last_readout_update_s = time.perf_counter()
            self._push_mini_preview()
        elif self._circuit_provider is not None and not self._is_sim_currently_running():
            self.capture_from_scene()

    def _push_mini_preview(self, *, update_pip: bool = True) -> None:
        if self._latest_frame is None:
            return
        for attr, arr, vdiv in (
            ("mini_preview_ch1", self._latest_frame.ch1_v, self.state.ch1.volts_per_div),
            ("mini_preview_ch2", self._latest_frame.ch2_v, self.state.ch2.volts_per_div),
        ):
            if len(arr) >= 2:
                idxs = np.linspace(0, len(arr) - 1, min(48, len(arr)), dtype=int)
                sub = arr[idxs]
                scale = max(float(np.max(np.abs(sub))), 2.0 * vdiv, 1e-6)
                setattr(self.osc_component, attr, tuple(float(v / scale) for v in sub))
        if self.osc_item is not None:
            self.osc_item.update()
        if update_pip and self._pip_card is not None and hasattr(self._pip_card, "sync_from_dialog"):
            self._pip_card.sync_from_dialog()  # type: ignore[attr-defined]

    def _resolve_active_nets(self) -> dict[str, str]:
        nets: dict[str, str] = {}
        if self._nets_provider is not None:
            try:
                provided = self._nets_provider()
                if provided:
                    nets = dict(provided)
                    self._cached_nets = dict(nets)
            except Exception:
                nets = {}
        if not nets and self._cached_nets:
            nets = dict(self._cached_nets)
        if not nets and len(self.osc_component.nodes) >= 4:
            nets = dict(zip(Oscilloscope.PIN_NAMES, self.osc_component.nodes))
        return nets

    def refresh_net_labels(self) -> None:
        """Update bottom BNC jack badges with active schematic node/net names."""
        nets = self._resolve_active_nets()

        tok = getattr(self, "_dso_tokens", get_dso_theme_tokens(getattr(self, "_theme", ThemeMode.DARK)))
        chip_fg = tok["bnc_chip_fg"]
        chip_bg = tok["bnc_chip_bg"]
        for pin_name, ring_col, cap in (
            ("CH1", "#EAB308", "CH1"),
            ("CH2", "#06B6D4", "CH2"),
            ("GND", "#64748B", "GND 300V"),
            ("EXT_TRIG", "#38BDF8", "EXT"),
        ):
            lbl = self.bnc_labels.get(pin_name)
            if lbl is not None:
                net_txt = nets.get(pin_name, "--")
                lbl.setText(f"◉ {cap}: {net_txt}")
                lbl.setStyleSheet(
                    f"color: {chip_fg}; background: {chip_bg}; border: 2px solid {ring_col}; border-radius: 10px; padding: 2px 8px; font-size: 10px; font-weight: 600;"
                )

    def capture_from_scene(self) -> DSOFrame | None:
        """Run a transient capture on the active schematic over the visible time window."""
        if self._circuit_provider is None:
            return self._latest_frame
        if self._is_sim_currently_running():
            if len(self._ring_buffer) >= 4:
                self._flush_dirty_frame()
            return self._latest_frame
        try:
            circuit = self._circuit_provider()
            circuit.validate_topology()
        except Exception as exc:
            self.knob_status_label.setText(f"Capture skipped: {exc}")
            return None

        osc_in_circuit: Oscilloscope | None = None
        ac_freqs: list[float] = []
        for comp in circuit.flat_components():
            if isinstance(comp, Oscilloscope) and comp.name == self.osc_component.name:
                osc_in_circuit = comp
            freq_val = getattr(comp, "frequency", None)
            if isinstance(freq_val, (int, float)) and float(freq_val) > 0.0:
                ac_freqs.append(float(freq_val))
        if osc_in_circuit is None:
            self.knob_status_label.setText(f"{self.osc_component.name} not wired to active circuit")
            return None

        sec_div = max(float(self.state.horizontal.sec_per_div), 1e-9)
        span = max(sec_div * DSO_HORIZONTAL_DIVS, 1e-7)
        max_steps = 2000
        if ac_freqs:
            min_f = min(ac_freqs)
            max_f = max(ac_freqs)
            duration = min(max(2.0 * span, 6.0 / max(min_f, 1.0)), 1.5)
            dt_target = min(sec_div / 50.0, 1.0 / (64.0 * max(max_f, 50.0)))
        else:
            duration = min(max(span, 1e-6), 1.0)
            dt_target = sec_div / 50.0
        dt = max(dt_target, duration / float(max_steps), 1e-8)

        tr = self._run_transient_for_dso(circuit, duration, dt)
        gnd_wired = circuit.is_oscilloscope_gnd_wired(osc_in_circuit)
        vg = tr.node_voltages[osc_in_circuit.node_gnd] if (gnd_wired and osc_in_circuit.node_gnd in tr.node_voltages) else np.zeros_like(tr.times)
        ch1 = tr.node_voltages.get(osc_in_circuit.node_ch1, np.zeros_like(tr.times)) - vg
        ch2 = tr.node_voltages.get(osc_in_circuit.node_ch2, np.zeros_like(tr.times)) - vg
        ext = tr.node_voltages.get(osc_in_circuit.node_ext_trig, np.zeros_like(tr.times)) - vg

        self._ring_buffer.set_arrays(tr.times, ch1, ch2, ext)
        self._last_live_t = None
        self._received_sample_blocks = False
        self._dirty = False

        self._latest_frame = process_dso_capture(
            tr.times,
            ch1,
            ch2,
            ext,
            self.state,
            prev_frame=self._latest_frame,
            live_streaming=False,
        )
        self._last_readout_update_s = time.perf_counter()
        self._push_mini_preview(update_pip=False)
        self._sync_ui_from_state()
        return self._latest_frame

    def __call__(self, block: object) -> None:
        """Allow direct registration as a `SimulationSession.attach_scope_sink` callable."""
        self.on_sample_block(block)

    def _detect_single_crossing_in_block(
        self,
        t_arr: np.ndarray,
        v_trig: np.ndarray,
        prev_sample: tuple[float, float, float, float] | None,
    ) -> float | None:
        lvl = float(self.state.trigger.level_v)
        slope = self.state.trigger.slope.upper()
        want_rise = slope in ("RISING", "EITHER")
        want_fall = slope in ("FALLING", "EITHER")
        if prev_sample is not None and len(t_arr) > 0:
            t_prev = prev_sample[0]
            trig_src = self.state.trigger.source.upper()
            v_prev = prev_sample[2] if trig_src == "CH2" else (prev_sample[3] if trig_src == "EXT" else prev_sample[1])
            v_cur = float(v_trig[0])
            if (want_rise and v_prev < lvl <= v_cur) or (want_fall and v_prev > lvl >= v_cur):
                dv = v_cur - v_prev
                frac = max(0.0, min(1.0, ((lvl - v_prev) / dv) if abs(dv) > 1e-18 else 0.0))
                return t_prev + frac * (float(t_arr[0]) - t_prev)
        if len(v_trig) >= 2:
            a = v_trig[:-1]
            b = v_trig[1:]
            idx = -1
            if want_rise:
                r_idx = np.flatnonzero((a < lvl) & (b >= lvl))
                if len(r_idx) > 0:
                    idx = int(r_idx[0])
            if idx < 0 and want_fall:
                f_idx = np.flatnonzero((a > lvl) & (b <= lvl))
                if len(f_idx) > 0:
                    idx = int(f_idx[0])
            if idx >= 0:
                av = float(v_trig[idx])
                bv = float(v_trig[idx + 1])
                dv = bv - av
                frac = max(0.0, min(1.0, ((lvl - av) / dv) if abs(dv) > 1e-18 else 0.0))
                return float(t_arr[idx]) + frac * (float(t_arr[idx + 1]) - float(t_arr[idx]))
        return None

    def on_sample_block(self, block: object) -> None:
        """Copy high-rate `SampleBlock` data into the 65k NumPy ring buffer cleanly at zero UI cost."""
        if self._is_closed:
            return
        if not self.state.running and not self.state.trigger.single_armed:
            return
        is_single = self.state.trigger.mode.upper() == "SINGLE"
        if is_single and self._single_hold_locked:
            return
        n_steps = int(getattr(block, "n_steps", 0))
        if n_steps <= 0:
            return
        t_arr = block.timestamps()  # type: ignore[attr-defined]
        if len(t_arr) == 0:
            return

        t_first = float(t_arr[0])
        t_last = float(t_arr[-1])
        if self._last_live_t is not None:
            if t_first < self._last_live_t - 1e-12 and (
                t_last < self._last_live_t - 1e-12 or t_first <= 1e-6
            ):
                self._ring_buffer.clear()
                self._last_live_t = None
                self._single_trig_t = None
                self._single_hold_locked = False
            elif t_last <= self._last_live_t + 1e-15:
                return

        slice_mask: np.ndarray | None = None
        if self._last_live_t is not None and t_first <= self._last_live_t + 1e-15:
            slice_mask = t_arr > (self._last_live_t + 1e-15)
            if not np.any(slice_mask):
                return
            t_arr = t_arr[slice_mask]

        nets = self._resolve_active_nets()
        ch1_n = nets.get("CH1", self.osc_component.node_ch1)
        ch2_n = nets.get("CH2", self.osc_component.node_ch2)
        ext_n = nets.get("EXT_TRIG", self.osc_component.node_ext_trig)
        gnd_n = nets.get("GND", self.osc_component.node_gnd)
        node_names = tuple(getattr(block, "node_names", ()))

        def _col_or_zero(name: str) -> np.ndarray:
            if name == "0" or name in node_names:
                arr = np.asarray(block.column(name), dtype=np.float64)  # type: ignore[attr-defined]
            else:
                arr = np.zeros(n_steps, dtype=np.float64)
            return arr[slice_mask] if slice_mask is not None else arr

        vg = _col_or_zero(gnd_n)
        v1 = _col_or_zero(ch1_n) - vg
        v2 = _col_or_zero(ch2_n) - vg
        ve = _col_or_zero(ext_n) - vg

        prev_sample = self._ring_buffer.last_sample()
        self._ring_buffer.append_chunk(t_arr, v1, v2, ve)
        self._last_live_t = float(t_arr[-1])
        self._received_sample_blocks = True
        self._live_step_counter += len(t_arr)

        if len(v1) > 0:
            self.osc_component.v_gnd = float(vg[-1])
            self.osc_component.v_ch1 = float(v1[-1])
            self.osc_component.v_ch2 = float(v2[-1])
            self.osc_component.v_ext = float(ve[-1])

        if is_single and self.state.trigger.single_armed:
            trig_src = self.state.trigger.source.upper()
            v_trig = v2 if trig_src == "CH2" else (ve if trig_src == "EXT" else v1)
            if self._single_trig_t is None:
                self._single_trig_t = self._detect_single_crossing_in_block(t_arr, v_trig, prev_sample)
            if self._single_trig_t is not None:
                eff_sd = (
                    self.state.horizontal.zoom_sec_per_div
                    if self.state.horizontal.zoom_enabled
                    else self.state.horizontal.sec_per_div
                )
                span_s = max(float(eff_sd) * float(DSO_HORIZONTAL_DIVS), 1e-12)
                t_right = self._single_trig_t - self.state.horizontal.position_s + 0.5 * span_s
                if float(t_arr[-1]) >= t_right - 1e-9:
                    self._single_hold_locked = True

        self._dirty = True

    def on_simulation_frame(self, frame: SimulationFrame) -> None:
        """Ingest live `SimulationFrame` telemetry cleanly without blocking the UI thread."""
        if self._is_closed:
            return
        if frame.state == SimulationState.STOPPED:
            self._last_live_t = None
            self._received_sample_blocks = False
            self._single_trig_t = None
            self._single_hold_locked = False
            return
        # When SampleBlock streaming is wired, never inject coarse once-per-tick frames or advance _last_live_t
        if self._received_sample_blocks or self._timebase_changed_callback is not None:
            return
        if not self.state.running and not self.state.trigger.single_armed:
            return
        if self.state.trigger.mode.upper() == "SINGLE" and self._single_hold_locked:
            return
        if not frame.node_voltages or frame.dt <= 0.0:
            return
        if self._last_live_t is not None and frame.sim_time <= self._last_live_t + 1e-15:
            return
        self._last_live_t = frame.sim_time

        nets = self._resolve_active_nets()
        ch1_n = nets.get("CH1", self.osc_component.node_ch1)
        ch2_n = nets.get("CH2", self.osc_component.node_ch2)
        ext_n = nets.get("EXT_TRIG", self.osc_component.node_ext_trig)
        gnd_n = nets.get("GND", self.osc_component.node_gnd)
        vg = float(frame.node_voltages.get(gnd_n, 0.0)) if gnd_n in frame.node_voltages else 0.0

        self._ring_buffer.append_sample(
            float(frame.sim_time),
            float(frame.node_voltages.get(ch1_n, 0.0)) - vg,
            float(frame.node_voltages.get(ch2_n, 0.0)) - vg,
            float(frame.node_voltages.get(ext_n, 0.0)) - vg,
        )
        self._live_step_counter += 1
        self._dirty = True

    def _sync_ui_from_state(self) -> None:
        self._syncing_dials = True
        try:
            s = self.state
            self.ch1_pos_dial.setValue(max(-40, min(40, int(round(s.ch1.position_div * 10.0)))))
            self.ch2_pos_dial.setValue(max(-40, min(40, int(round(s.ch2.position_div * 10.0)))))
            c1_idx = DSO_VOLTS_PER_DIV.index(snap_dso_step(s.ch1.volts_per_div, DSO_VOLTS_PER_DIV))
            c2_idx = DSO_VOLTS_PER_DIV.index(snap_dso_step(s.ch2.volts_per_div, DSO_VOLTS_PER_DIV))
            self.ch1_vdiv_dial.setValue(c1_idx)
            self.ch2_vdiv_dial.setValue(c2_idx)
            c1_txt = f"{format_vdiv(s.ch1.volts_per_div)}/div"
            if self.ch1_vdiv_readout.text() != c1_txt:
                self.ch1_vdiv_readout.setText(c1_txt)
            c2_txt = f"{format_vdiv(s.ch2.volts_per_div)}/div"
            if self.ch2_vdiv_readout.text() != c2_txt:
                self.ch2_vdiv_readout.setText(c2_txt)

            sd_idx = DSO_SEC_PER_DIV.index(snap_dso_step(s.horizontal.sec_per_div, DSO_SEC_PER_DIV))
            self.sec_div_dial.setValue(sd_idx)
            sd_txt = f"{format_sdiv(s.horizontal.sec_per_div)}/div"
            if self.sec_div_readout.text() != sd_txt:
                self.sec_div_readout.setText(sd_txt)
            self.horiz_pos_dial.setValue(
                max(-50, min(50, int(round((s.horizontal.position_s / max(s.horizontal.sec_per_div, 1e-12)) * 10.0))))
            )

            ref_ch = s.ch2 if s.trigger.source == "CH2" else s.ch1
            self.trig_level_dial.setValue(
                max(-100, min(100, int(round((s.trigger.level_v / max(ref_ch.volts_per_div, 1e-9)) * 20.0))))
            )
            tl_txt = format_vdiv(s.trigger.level_v)
            if self.trig_lvl_readout.text() != tl_txt:
                self.trig_lvl_readout.setText(tl_txt)

            run_state = bool(s.running)
            if self._last_running_style is not run_state:
                self._last_running_style = run_state
                tok = getattr(self, "_dso_tokens", get_dso_theme_tokens(getattr(self, "_theme", ThemeMode.DARK)))
                if run_state:
                    self.btn_run_stop.setStyleSheet(
                        f"QPushButton {{ background-color: {tok['run_bg']}; color: {tok['run_fg']}; "
                        f"border: 1px solid #16A34A; border-radius: 4px; font-weight: 700; }}"
                    )
                else:
                    self.btn_run_stop.setStyleSheet(
                        f"QPushButton {{ background-color: {tok['stop_bg']}; color: {tok['stop_fg']}; "
                        f"border: 1px solid #B91C1C; border-radius: 4px; font-weight: 700; }}"
                    )
        finally:
            self._syncing_dials = False

        opts = self._menu_options()
        self.screen_widget.set_view_data(
            state=self.state,
            frame=self._latest_frame,
            menu_title=self.active_menu,
            menu_rows=opts,
            menu_visible=self.menu_visible,
        )
        if self._pip_card is not None and hasattr(self._pip_card, "sync_from_dialog"):
            self._pip_card.sync_from_dialog()  # type: ignore[attr-defined]

    def export_screen_png(self, path: str | Path) -> Path:
        """Render the DSO-1062D LCD widget into a high-contrast PNG screenshot."""
        out_path = Path(path)
        if self.latest_frame is None:
            self.capture_from_scene()
        target_size = self.screen_widget.size()
        if target_size.width() < 580 or target_size.height() < 380:
            self.screen_widget.resize(640, 400)
            target_size = self.screen_widget.size()
        img = QImage(target_size, QImage.Format.Format_ARGB32)
        img.fill(QColor("#0F172A"))
        self.screen_widget.render(img)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(out_path), "PNG")
        return out_path

    def export_waveform_csv(self, path: str | Path) -> Path:
        """Export the active DSO frame (`time_s, ch1_v, ch2_v, math_v`) to CSV."""
        out_path = Path(path)
        if self.latest_frame is None:
            self.capture_from_scene()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["time_s", "ch1_v", "ch2_v", "math_v"])
            if self.latest_frame is not None:
                f = self.latest_frame
                n = min(len(f.times_rel_s), len(f.ch1_v), len(f.ch2_v), len(f.math_v))
                for idx in range(n):
                    writer.writerow([
                        f"{float(f.times_rel_s[idx]):.9g}",
                        f"{float(f.ch1_v[idx]):.9g}",
                        f"{float(f.ch2_v[idx]):.9g}",
                        f"{float(f.math_v[idx]):.9g}",
                    ])
        return out_path
