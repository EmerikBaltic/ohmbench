"""Phone-style Floating Picture-in-Picture (PiP) Instrument Tray for CircuitView."""

from __future__ import annotations

from typing import Any

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPen, QPolygonF, QWheelEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.ui_icons import make_ui_icon
from circuitsim.components.sources import WaveformType
from circuitsim.dialogs.value_parser import format_engineering_value
from circuitsim.scope.dso_engine import (
    DSO_HORIZONTAL_DIVS,
    DSO_SEC_PER_DIV,
    DSO_VOLTS_PER_DIV,
    DSOFrame,
    DSOState,
    decimate_xy_minmax,
    format_dso_scale_value,
    snap_dso_step,
)

_MINIMAP_RESERVE_RIGHT_PX = 215


class _ClickableDisplayFrame(QFrame):
    """Clickable container frame emitting `clicked` when left-clicked."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class _DropZoneBanner(QFrame):
    """Translucent bottom drop-zone prompt shown while dragging an instrument panel."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pip_drop_zone_banner")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedSize(390, 44)
        self._highlighted: bool = False

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 6, 14, 6)
        self._label = QLabel("⤓ Drop here to minimize to Floating PiP Tray", self)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        lay.addWidget(self._label)
        self.set_highlighted(False)

    def set_highlighted(self, active: bool) -> None:
        self._highlighted = bool(active)
        if self._highlighted:
            self.setStyleSheet(
                """
                QFrame#pip_drop_zone_banner {
                    background-color: rgba(14, 116, 144, 232);
                    border: 2px solid #38BDF8;
                    border-radius: 12px;
                }
                QLabel { color: #F8FAFC; background: transparent; border: none; }
                """
            )
        else:
            self.setStyleSheet(
                """
                QFrame#pip_drop_zone_banner {
                    background-color: rgba(15, 23, 42, 212);
                    border: 1.5px dashed #64748B;
                    border-radius: 12px;
                }
                QLabel { color: #CBD5E1; background: transparent; border: none; }
                """
            )


class _MiniWaveformCanvas(QWidget):
    """Compact live OLED oscilloscope preview inside `MiniOscilloscopeCard`."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click display to restore full DSO-1062D window")
        self._state: DSOState | None = None
        self._frame: DSOFrame | None = None

    def set_view_data(self, state: DSOState | None, frame: DSOFrame | None) -> None:
        self._state = state
        self._frame = frame
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        _ = event
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            w, h = float(self.width()), float(self.height())
            rect = QRectF(0.5, 0.5, max(1.0, w - 1.0), max(1.0, h - 1.0))

            p.fillRect(rect, QColor("#060D1A"))
            p.setPen(QPen(QColor("#1E293B"), 1.0))
            p.drawRoundedRect(rect, 5.0, 5.0)

            plot = rect.adjusted(4.0, 4.0, -4.0, -4.0)
            # 8x4 graticule
            p.setPen(QPen(QColor(51, 65, 85, 110), 0.7))
            for i in range(1, 8):
                x = plot.left() + (plot.width() * i) / 8.0
                p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
            for j in range(1, 4):
                y = plot.top() + (plot.height() * j) / 4.0
                p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))

            if self._state is None or self._frame is None or len(self._frame.times_rel_s) < 2:
                p.setPen(QColor("#64748B"))
                p.setFont(QFont("Consolas", 8))
                p.drawText(plot, Qt.AlignmentFlag.AlignCenter, "NO TRACE\nClick to Expand")
                return

            s = self._state
            f = self._frame
            t_arr = np.asarray(f.times_rel_s, dtype=np.float64)
            span_s = max(float(DSO_HORIZONTAL_DIVS) * max(float(s.horizontal.sec_per_div), 1e-12), 1e-12)
            if len(f.x_norm) == len(t_arr):
                x_norm = np.asarray(f.x_norm, dtype=np.float64)
            else:
                x_norm = np.clip((t_arr + 0.5 * span_s) / span_s, 0.0, 1.0)
            max_bins = max(120, int(round(plot.width())))

            def _draw_channel(arr: np.ndarray, enabled: bool, vdiv: float, pos_div: float, color: str) -> None:
                if not enabled or len(arr) != len(x_norm) or len(arr) < 2:
                    return
                x_dec, y_dec = decimate_xy_minmax(x_norm, arr, max_bins=max_bins)
                if len(x_dec) < 2:
                    return
                valid = np.isfinite(x_dec) & np.isfinite(y_dec)
                if not bool(np.all(valid)):
                    x_dec = x_dec[valid]
                    y_dec = y_dec[valid]
                    if len(x_dec) < 2:
                        return
                y_divs = (y_dec / max(float(vdiv), 1e-12)) + float(pos_div)
                y_norm = np.clip(0.5 - y_divs / 8.0, 0.02, 0.98)
                px_arr = np.clip(plot.left() + x_dec * plot.width(), plot.left(), plot.right())
                py_arr = np.clip(plot.top() + y_norm * plot.height(), plot.top(), plot.bottom())
                pts_list = list(map(QPointF, px_arr.tolist(), py_arr.tolist()))
                n_pts = len(pts_list)
                if n_pts > 256:
                    # Avoid Qt wide-AA tessellation stall on dense switching waveforms
                    fast_pen = QPen(QColor(color), 0)
                    fast_pen.setCosmetic(True)
                    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                    p.setPen(fast_pen)
                    for k in range(0, n_pts - 1, 63):
                        p.drawPolyline(QPolygonF(pts_list[k : k + 64]))
                    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                else:
                    p.setPen(QPen(QColor(color), 1.5))
                    p.drawPolyline(QPolygonF(pts_list))

            _draw_channel(f.ch2_v, s.ch2.enabled, s.ch2.volts_per_div, s.ch2.position_div, "#38BDF8")
            _draw_channel(f.ch1_v, s.ch1.enabled, s.ch1.volts_per_div, s.ch1.position_div, "#FACC15")

            # Tiny status indicator top-right
            p.setPen(QColor("#22C55E" if s.running else "#F87171"))
            p.setFont(QFont("Consolas", 7, QFont.Weight.Bold))
            p.drawText(
                plot.adjusted(0, 0, -2, 0),
                Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight,
                "RUN" if s.running else "STOP",
            )
        except Exception:
            pass
        finally:
            p.end()


class _DraggablePipCard(QFrame):
    """Base PiP card providing smooth title-bar dragging and full mouse/wheel event consumption."""

    expand_requested = Signal(object)
    close_requested = Signal(object)

    def __init__(self, dialog: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.dialog = dialog
        self._drag_active: bool = False
        self._drag_moved: bool = False
        self._drag_start_global: QPoint = QPoint()
        self._tray_start_pos: QPoint = QPoint()
        self.header_bar: QWidget | None = None
        self.title_btn: QPushButton | None = None

    def _install_header_drag(self, header_bar: QWidget, title_btn: QPushButton) -> None:
        self.header_bar = header_bar
        self.title_btn = title_btn
        header_bar.setCursor(Qt.CursorShape.OpenHandCursor)
        title_btn.setCursor(Qt.CursorShape.OpenHandCursor)
        header_bar.installEventFilter(self)
        title_btn.installEventFilter(self)

    def eventFilter(self, watched: object, event: QEvent) -> bool:  # type: ignore[override]
        if watched in (self.header_bar, self.title_btn):
            etype = event.type()
            if etype == QEvent.Type.MouseButtonPress:
                me = event  # type: ignore[assignment]
                if me.button() == Qt.MouseButton.LeftButton:
                    tray = self.parentWidget()
                    self._drag_active = True
                    self._drag_moved = False
                    self._drag_start_global = me.globalPosition().toPoint()
                    self._tray_start_pos = tray.pos() if tray is not None else self.pos()
                    if self.header_bar is not None:
                        self.header_bar.setCursor(Qt.CursorShape.ClosedHandCursor)
                    if self.title_btn is not None:
                        self.title_btn.setCursor(Qt.CursorShape.ClosedHandCursor)
                    me.accept()
                    return True
            elif etype == QEvent.Type.MouseMove and self._drag_active:
                me = event  # type: ignore[assignment]
                delta = me.globalPosition().toPoint() - self._drag_start_global
                if delta.manhattanLength() >= 4:
                    self._drag_moved = True
                if self._drag_moved:
                    tray = self.parentWidget()
                    if tray is not None and hasattr(tray, "move_user_to"):
                        tray.move_user_to(self._tray_start_pos + delta)
                me.accept()
                return True
            elif etype == QEvent.Type.MouseButtonRelease and self._drag_active:
                me = event  # type: ignore[assignment]
                was_moved = self._drag_moved
                self._drag_active = False
                self._drag_moved = False
                if self.header_bar is not None:
                    self.header_bar.setCursor(Qt.CursorShape.OpenHandCursor)
                if self.title_btn is not None:
                    self.title_btn.setCursor(Qt.CursorShape.OpenHandCursor)
                if not was_moved and watched is self.title_btn:
                    self.expand_requested.emit(self.dialog)
                me.accept()
                return True
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        event.accept()

    def wheelEvent(self, event: QWheelEvent) -> None:  # type: ignore[override]
        event.accept()


class MiniOscilloscopeCard(_DraggablePipCard):
    """Floating PiP card (~350x175 px) controlling a live `DSOOscilloscopeDialog`."""

    def __init__(self, dialog: Any, parent: QWidget | None = None) -> None:
        super().__init__(dialog, parent)
        self.comp_name: str = str(dialog.osc_component.name)
        self.setObjectName(f"pip_dso_card_{self.comp_name}")
        self.setFixedSize(350, 175)
        self.setStyleSheet(
            """
            QFrame[pipCard="true"] {
                background-color: rgba(15, 23, 42, 240);
                border: 1.5px solid #334155;
                border-radius: 10px;
            }
            QLabel { color: #E2E8F0; border: none; background: transparent; }
            QPushButton {
                background-color: #1E293B;
                color: #E2E8F0;
                border: 1px solid #475569;
                border-radius: 4px;
                padding: 1px 4px;
                font-size: 9px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #334155; border-color: #38BDF8; }
            """
        )
        self.setProperty("pipCard", True)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        root.setSpacing(4)

        # Draggable header row
        header_bar = QWidget(self)
        header_bar.setObjectName(f"pip_dso_header_{self.comp_name}")
        header_bar.setStyleSheet("background: transparent; border: none;")
        hdr = QHBoxLayout(header_bar)
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(4)
        self.title_btn = QPushButton(f"{self.comp_name} — DSO-1062D", header_bar)
        self.title_btn.setFlat(True)
        self.title_btn.setToolTip("Drag to move Mini PiP • Click to expand full DSO-1062D")
        self.title_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #F8FAFC; font-weight: bold; font-size: 10px; text-align: left; padding: 0; }"
            "QPushButton:hover { color: #38BDF8; }"
        )
        hdr.addWidget(self.title_btn, 1)

        self.status_pill = QLabel("RUN", header_bar)
        self.status_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_pill.setFixedSize(36, 16)
        hdr.addWidget(self.status_pill)

        self.btn_expand = QPushButton("⤢", header_bar)
        self.btn_expand.setObjectName(f"pip_expand_{self.comp_name}")
        self.btn_expand.setToolTip("Expand to full DSO-1062D panel")
        self.btn_expand.setFixedSize(22, 18)
        self.btn_expand.clicked.connect(lambda: self.expand_requested.emit(self.dialog))
        hdr.addWidget(self.btn_expand)

        self.btn_close = QPushButton("×", header_bar)
        self.btn_close.setObjectName(f"pip_close_{self.comp_name}")
        self.btn_close.setToolTip("Close instrument panel")
        self.btn_close.setFixedSize(20, 18)
        self.btn_close.clicked.connect(lambda: self.close_requested.emit(self.dialog))
        hdr.addWidget(self.btn_close)
        root.addWidget(header_bar)
        self._install_header_drag(header_bar, self.title_btn)

        # Body: left live waveform canvas, right interactive compact controls
        body = QHBoxLayout()
        body.setSpacing(6)

        self.canvas = _MiniWaveformCanvas(self)
        self.canvas.setFixedSize(198, 108)
        self.canvas.clicked.connect(lambda: self.expand_requested.emit(self.dialog))
        body.addWidget(self.canvas)

        ctrl = QVBoxLayout()
        ctrl.setSpacing(4)

        # Row 1: RUN/STOP + AUTO + SNGL
        row1 = QHBoxLayout()
        row1.setSpacing(3)
        self.btn_run_stop = QPushButton("", self)
        self.btn_run_stop.setObjectName("pip_dso_run_stop")
        self.btn_run_stop.setToolTip("Run / Stop acquisition")
        self.btn_run_stop.setFixedHeight(22)
        self.btn_run_stop.setIconSize(QSize(12, 12))
        self.btn_run_stop.setIcon(make_ui_icon("pause", "#E2E8F0", size=12))
        self.btn_run_stop.clicked.connect(self._on_run_stop_clicked)
        row1.addWidget(self.btn_run_stop, 1)

        self.btn_auto = QPushButton("AUTO", self)
        self.btn_auto.setObjectName("pip_dso_auto")
        self.btn_auto.setToolTip("Auto Set scales and trigger")
        self.btn_auto.setFixedHeight(22)
        self.btn_auto.setStyleSheet(
            "background-color: #EAB308; color: #0F172A; border: 1px solid #CA8A04; font-weight: bold;"
        )
        self.btn_auto.clicked.connect(self._on_auto_clicked)
        row1.addWidget(self.btn_auto, 1)

        self.btn_single = QPushButton("SNGL", self)
        self.btn_single.setObjectName("pip_dso_single")
        self.btn_single.setToolTip("Arm Single Sequence")
        self.btn_single.setFixedHeight(22)
        self.btn_single.clicked.connect(self._on_single_clicked)
        row1.addWidget(self.btn_single, 1)
        ctrl.addLayout(row1)

        # Row 2: Sec/div stepper
        sdiv_lbl_hdr = QLabel("TIMEBASE", self)
        sdiv_lbl_hdr.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        sdiv_lbl_hdr.setStyleSheet("color: #94A3B8;")
        ctrl.addWidget(sdiv_lbl_hdr)

        row_t = QHBoxLayout()
        row_t.setSpacing(2)
        self.btn_sdiv_dec = QPushButton("−", self)
        self.btn_sdiv_dec.setObjectName("pip_dso_sdiv_dec")
        self.btn_sdiv_dec.setFixedSize(22, 20)
        self.btn_sdiv_dec.clicked.connect(lambda: self._step_timebase(-1))
        self.lbl_sdiv = QLabel("1 ms/div", self)
        self.lbl_sdiv.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sdiv.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
        self.lbl_sdiv.setStyleSheet("color: #E2E8F0;")
        self.btn_sdiv_inc = QPushButton("+", self)
        self.btn_sdiv_inc.setObjectName("pip_dso_sdiv_inc")
        self.btn_sdiv_inc.setFixedSize(22, 20)
        self.btn_sdiv_inc.clicked.connect(lambda: self._step_timebase(1))
        row_t.addWidget(self.btn_sdiv_dec)
        row_t.addWidget(self.lbl_sdiv, 1)
        row_t.addWidget(self.btn_sdiv_inc)
        ctrl.addLayout(row_t)

        # Row 3: CH1 V/div stepper
        vdiv_lbl_hdr = QLabel("CH1 V/DIV", self)
        vdiv_lbl_hdr.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        vdiv_lbl_hdr.setStyleSheet("color: #FACC15;")
        ctrl.addWidget(vdiv_lbl_hdr)

        row_v = QHBoxLayout()
        row_v.setSpacing(2)
        self.btn_ch1_dec = QPushButton("−", self)
        self.btn_ch1_dec.setObjectName("pip_dso_ch1_dec")
        self.btn_ch1_dec.setFixedSize(22, 20)
        self.btn_ch1_dec.clicked.connect(lambda: self._step_ch1_vdiv(-1))
        self.lbl_ch1_vdiv = QLabel("2 V/div", self)
        self.lbl_ch1_vdiv.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_ch1_vdiv.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
        self.lbl_ch1_vdiv.setStyleSheet("color: #FACC15;")
        self.btn_ch1_inc = QPushButton("+", self)
        self.btn_ch1_inc.setObjectName("pip_dso_ch1_inc")
        self.btn_ch1_inc.setFixedSize(22, 20)
        self.btn_ch1_inc.clicked.connect(lambda: self._step_ch1_vdiv(1))
        row_v.addWidget(self.btn_ch1_dec)
        row_v.addWidget(self.lbl_ch1_vdiv, 1)
        row_v.addWidget(self.btn_ch1_inc)
        ctrl.addLayout(row_v)

        ctrl.addStretch(1)
        body.addLayout(ctrl, 1)
        root.addLayout(body)

        # Bottom compact telemetry line
        self.meas_label = QLabel("CH1: --  |  CH2: --", self)
        self.meas_label.setFont(QFont("Consolas", 8))
        self.meas_label.setStyleSheet("color: #CBD5E1;")
        root.addWidget(self.meas_label)

        self.sync_from_dialog()

    def _on_run_stop_clicked(self) -> None:
        self.dialog._on_run_stop()
        self.sync_from_dialog()

    def _on_auto_clicked(self) -> None:
        self.dialog._on_auto_set()
        self.sync_from_dialog()

    def _on_single_clicked(self) -> None:
        self.dialog._on_single_seq()
        self.sync_from_dialog()

    def _step_timebase(self, delta: int) -> None:
        cur = snap_dso_step(self.dialog.state.horizontal.sec_per_div, DSO_SEC_PER_DIV)
        idx = DSO_SEC_PER_DIV.index(cur)
        nxt = max(0, min(len(DSO_SEC_PER_DIV) - 1, idx + delta))
        if nxt != idx:
            self.dialog._on_sec_div_dial(nxt)
        self.sync_from_dialog()

    def _step_ch1_vdiv(self, delta: int) -> None:
        cur = snap_dso_step(self.dialog.state.ch1.volts_per_div, DSO_VOLTS_PER_DIV)
        idx = DSO_VOLTS_PER_DIV.index(cur)
        nxt = max(0, min(len(DSO_VOLTS_PER_DIV) - 1, idx + delta))
        if nxt != idx:
            self.dialog._on_ch1_vdiv_dial(nxt)
        self.sync_from_dialog()

    def sync_from_dialog(self) -> None:
        """Refresh waveform preview, scale labels, and telemetry strip from `dialog`."""
        s: DSOState = self.dialog.state
        f: DSOFrame | None = self.dialog._latest_frame
        self.canvas.set_view_data(s, f)

        if s.running:
            self.status_pill.setText("RUN")
            self.status_pill.setStyleSheet(
                "background-color: #16A34A; color: #FFFFFF; border-radius: 4px; font-weight: bold; font-size: 8px;"
            )
            self.btn_run_stop.setText("")
            self.btn_run_stop.setIcon(make_ui_icon("pause", "#E2E8F0", size=12))
            self.btn_run_stop.setIconSize(QSize(12, 12))
        else:
            self.status_pill.setText("STOP")
            self.status_pill.setStyleSheet(
                "background-color: #DC2626; color: #FFFFFF; border-radius: 4px; font-weight: bold; font-size: 8px;"
            )
            self.btn_run_stop.setText("")
            self.btn_run_stop.setIcon(make_ui_icon("play", "#E2E8F0", size=12))
            self.btn_run_stop.setIconSize(QSize(12, 12))

        self.lbl_sdiv.setText(f"{format_dso_scale_value(s.horizontal.sec_per_div, 's')}/d")
        self.lbl_ch1_vdiv.setText(f"{format_dso_scale_value(s.ch1.volts_per_div, 'V')}/d")

        if f is not None:
            parts: list[str] = []
            for ch, m, en in (
                ("CH1", f.ch1_meas, s.ch1.enabled),
                ("CH2", f.ch2_meas, s.ch2.enabled),
            ):
                if not en or m is None:
                    continue
                vpp_s = format_engineering_value(m.v_pp, "V", sig_figs=3)
                freq_s = (
                    format_engineering_value(m.freq_hz, "Hz", sig_figs=3)
                    if (m.freq_hz is not None and m.freq_hz > 0.0)
                    else "--"
                )
                parts.append(f"{ch}:{vpp_s}pp {freq_s}")
            self.meas_label.setText(" | ".join(parts) if parts else f.trigger_status)
        else:
            self.meas_label.setText(f"Trig: {s.trigger.source} {s.trigger.mode}")


class MiniFunctionGeneratorCard(_DraggablePipCard):
    """Floating PiP card (~290x128 px) controlling a live `FunctionGeneratorDialog`."""

    def __init__(self, dialog: Any, parent: QWidget | None = None) -> None:
        super().__init__(dialog, parent)
        self.comp_name: str = str(dialog.fg.name)
        self.setObjectName(f"pip_fg_card_{self.comp_name}")
        self.setFixedSize(290, 128)
        self.setStyleSheet(
            """
            QFrame[pipCard="true"] {
                background-color: rgba(15, 23, 42, 240);
                border: 1.5px solid #334155;
                border-radius: 10px;
            }
            QLabel { color: #E2E8F0; border: none; background: transparent; }
            QPushButton {
                background-color: #1E293B;
                color: #E2E8F0;
                border: 1px solid #475569;
                border-radius: 4px;
                padding: 1px 4px;
                font-size: 9px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #334155; border-color: #38BDF8; }
            """
        )
        self.setProperty("pipCard", True)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        root.setSpacing(4)

        # Draggable header
        header_bar = QWidget(self)
        header_bar.setObjectName(f"pip_fg_header_{self.comp_name}")
        header_bar.setStyleSheet("background: transparent; border: none;")
        hdr = QHBoxLayout(header_bar)
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(4)
        self.title_btn = QPushButton(f"{self.comp_name} — FuncGen", header_bar)
        self.title_btn.setFlat(True)
        self.title_btn.setToolTip("Drag to move Mini PiP • Click to expand Function Generator")
        self.title_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #F8FAFC; font-weight: bold; font-size: 10px; text-align: left; padding: 0; }"
            "QPushButton:hover { color: #38BDF8; }"
        )
        hdr.addWidget(self.title_btn, 1)

        self.btn_output = QPushButton("OUT ON", header_bar)
        self.btn_output.setObjectName("pip_fg_output")
        self.btn_output.setCheckable(True)
        self.btn_output.setFixedSize(58, 18)
        self.btn_output.clicked.connect(self._on_output_clicked)
        hdr.addWidget(self.btn_output)

        self.btn_expand = QPushButton("⤢", header_bar)
        self.btn_expand.setObjectName(f"pip_expand_{self.comp_name}")
        self.btn_expand.setToolTip("Expand full Function Generator panel")
        self.btn_expand.setFixedSize(22, 18)
        self.btn_expand.clicked.connect(lambda: self.expand_requested.emit(self.dialog))
        hdr.addWidget(self.btn_expand)

        self.btn_close = QPushButton("×", header_bar)
        self.btn_close.setObjectName(f"pip_close_{self.comp_name}")
        self.btn_close.setToolTip("Close instrument panel")
        self.btn_close.setFixedSize(20, 18)
        self.btn_close.clicked.connect(lambda: self.close_requested.emit(self.dialog))
        hdr.addWidget(self.btn_close)
        root.addWidget(header_bar)
        self._install_header_drag(header_bar, self.title_btn)

        # Clickable dark LCD frame
        self.lcd_frame = _ClickableDisplayFrame(self)
        self.lcd_frame.setStyleSheet(
            "QFrame { background-color: #060D1A; border: 1px solid #1E293B; border-radius: 6px; }"
        )
        self.lcd_frame.setToolTip("Click display to restore full Function Generator panel")
        self.lcd_frame.clicked.connect(lambda: self.expand_requested.emit(self.dialog))
        lcd_lay = QVBoxLayout(self.lcd_frame)
        lcd_lay.setContentsMargins(8, 4, 8, 4)
        lcd_lay.setSpacing(1)

        lcd_top = QHBoxLayout()
        self.lbl_wave = QLabel("SINE", self.lcd_frame)
        self.lbl_wave.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
        self.lbl_wave.setStyleSheet("color: #22D3EE;")
        self.lbl_freq = QLabel("100 Hz", self.lcd_frame)
        self.lbl_freq.setFont(QFont("Consolas", 12, QFont.Weight.Bold))
        self.lbl_freq.setStyleSheet("color: #4ADE80;")
        self.lbl_freq.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lcd_top.addWidget(self.lbl_wave)
        lcd_top.addWidget(self.lbl_freq, 1)
        lcd_lay.addLayout(lcd_top)

        self.lbl_sub = QLabel("5 Vpk | Offset 0 V | Hi-Z", self.lcd_frame)
        self.lbl_sub.setFont(QFont("Consolas", 8))
        self.lbl_sub.setStyleSheet("color: #94A3B8;")
        lcd_lay.addWidget(self.lbl_sub)
        root.addWidget(self.lcd_frame)

        # Quick controls row: waveform cycle + Freq /10 *10 + Amp -/+ + 50Ohm
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(3)

        self.wave_btns: dict[WaveformType, QPushButton] = {}
        for wf, sym in (
            (WaveformType.SINE, "~"),
            (WaveformType.SQUARE, "⊓"),
            (WaveformType.TRIANGLE, "∧"),
            (WaveformType.SAWTOOTH, "⊿"),
        ):
            btn = QPushButton(sym, self)
            btn.setObjectName(f"pip_fg_wave_{wf.value}")
            btn.setFixedSize(24, 22)
            btn.setCheckable(True)
            btn.clicked.connect(lambda _c=False, w=wf: self._set_wave(w))
            self.wave_btns[wf] = btn
            ctrl_row.addWidget(btn)

        self.btn_freq_div10 = QPushButton("÷10", self)
        self.btn_freq_div10.setObjectName("pip_fg_freq_div10")
        self.btn_freq_div10.setFixedHeight(22)
        self.btn_freq_div10.clicked.connect(lambda: self._scale_freq(0.1))
        ctrl_row.addWidget(self.btn_freq_div10)

        self.btn_freq_mul10 = QPushButton("×10", self)
        self.btn_freq_mul10.setObjectName("pip_fg_freq_mul10")
        self.btn_freq_mul10.setFixedHeight(22)
        self.btn_freq_mul10.clicked.connect(lambda: self._scale_freq(10.0))
        ctrl_row.addWidget(self.btn_freq_mul10)

        self.btn_zout = QPushButton("50Ω", self)
        self.btn_zout.setObjectName("pip_fg_zout")
        self.btn_zout.setCheckable(True)
        self.btn_zout.setFixedHeight(22)
        self.btn_zout.clicked.connect(self._toggle_zout)
        ctrl_row.addWidget(self.btn_zout)

        root.addLayout(ctrl_row)
        self.sync_from_dialog()

    def _on_output_clicked(self, checked: bool) -> None:
        self.dialog._apply_updates({"output_enabled": bool(checked)})
        self.sync_from_dialog()

    def _set_wave(self, wf: WaveformType) -> None:
        self.dialog.set_waveform(wf)
        self.sync_from_dialog()

    def _scale_freq(self, factor: float) -> None:
        new_hz = max(0.1, min(1e7, float(self.dialog.fg.frequency) * factor))
        self.dialog._apply_updates({"frequency": new_hz})
        self.sync_from_dialog()

    def _toggle_zout(self, checked: bool) -> None:
        self.dialog._apply_updates({"output_impedance": 50.0 if checked else 0.0})
        self.sync_from_dialog()

    def sync_from_dialog(self) -> None:
        """Refresh mini LCD readout and toggle styles from `dialog.fg`."""
        fg = self.dialog.fg
        wf = fg.waveform
        wf_names = {
            WaveformType.SINE: "~ SINE",
            WaveformType.SQUARE: "⊓ SQUARE",
            WaveformType.TRIANGLE: "∧ TRIANGLE",
            WaveformType.SAWTOOTH: "⊿ SAWTOOTH",
            WaveformType.PULSE: "⎍ PULSE",
        }
        self.lbl_wave.setText(wf_names.get(wf, wf.value.upper()))
        self.lbl_freq.setText(format_engineering_value(fg.frequency, "Hz", sig_figs=4))
        amp_s = format_engineering_value(fg.amplitude, "V", sig_figs=3)
        off_s = format_engineering_value(fg.dc_offset, "V", sig_figs=3)
        z_s = "50 Ω" if float(fg.output_impedance) >= 1.0 else "Hi-Z"
        self.lbl_sub.setText(f"{amp_s}pk | Off:{off_s} | {z_s}")

        out_on = bool(fg.output_enabled)
        self.btn_output.setChecked(out_on)
        self.btn_output.setText("OUT ON" if out_on else "OUT OFF")
        self.btn_output.setStyleSheet(
            "background-color: #16A34A; color: #FFFFFF; border: 1px solid #4ADE80; font-weight: bold;"
            if out_on
            else "background-color: #DC2626; color: #FFFFFF; border: 1px solid #F87171; font-weight: bold;"
        )

        is_50 = float(fg.output_impedance) >= 1.0
        self.btn_zout.setChecked(is_50)
        self.btn_zout.setText("50Ω" if is_50 else "Hi-Z")

        for w, btn in self.wave_btns.items():
            active = w == wf
            btn.setChecked(active)
            btn.setStyleSheet(
                "background-color: #0284C7; color: #FFFFFF; border: 1px solid #38BDF8; font-weight: bold;"
                if active
                else ""
            )


class FloatingInstrumentTray(QWidget):
    """Viewport-fixed, freely draggable PiP instrument tray parented to `CircuitView`.

    Places minimized DSO (`~350x175 px`) and Function Generator (`~290x128 px`)
    cards cleanly along bottom-left/center by default while reserving >= 210 px
    at the bottom-right so the optional `160x110 px` overview minimap never
    collides. Users can drag any card's title bar freely within view bounds,
    and zooming or panning the schematic never moves or scales the tray.
    """

    def __init__(self, parent_view: QWidget) -> None:
        super().__init__(parent_view)
        self.setObjectName("floating_instrument_tray")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._cards: dict[str, MiniOscilloscopeCard | MiniFunctionGeneratorCard] = {}
        self._user_positioned: bool = False

        self._layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(10)
        self._layout.setAlignment(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft)
        self.hide()

    def _bounds_rect(self) -> QRect:
        parent = self.parentWidget()
        if parent is None:
            return QRect(0, 0, 0, 0)
        vp = parent.viewport() if hasattr(parent, "viewport") else None
        if vp is not None:
            return vp.geometry()
        return parent.rect()

    def move_user_to(self, pos: QPoint) -> None:
        """Move the tray to user-dragged `pos`, clamped inside parent viewport bounds."""
        b = self._bounds_rect()
        min_x = b.left() + 4
        min_y = b.top() + 4
        max_x = max(min_x, b.left() + b.width() - self.width() - 4)
        max_y = max(min_y, b.top() + b.height() - self.height() - 4)
        cx = max(min_x, min(int(pos.x()), max_x))
        cy = max(min_y, min(int(pos.y()), max_y))
        self._user_positioned = True
        self.move(cx, cy)
        self.raise_()

    def clamp_to_bounds(self) -> None:
        """Keep the tray within visible parent viewport bounds without resetting user position."""
        b = self._bounds_rect()
        min_x = b.left() + 4
        min_y = b.top() + 4
        max_x = max(min_x, b.left() + b.width() - self.width() - 4)
        max_y = max(min_y, b.top() + b.height() - self.height() - 4)
        cur = self.pos()
        cx = max(min_x, min(cur.x(), max_x))
        cy = max(min_y, min(cur.y(), max_y))
        if cx != cur.x() or cy != cur.y():
            self.move(cx, cy)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        event.accept()

    def wheelEvent(self, event: QWheelEvent) -> None:  # type: ignore[override]
        event.accept()

    def card_count(self) -> int:
        return len(self._cards)

    def active_cards(self) -> dict[str, MiniOscilloscopeCard | MiniFunctionGeneratorCard]:
        return dict(self._cards)

    def get_card(self, key: str) -> MiniOscilloscopeCard | MiniFunctionGeneratorCard | None:
        return self._cards.get(key)

    def add_dso_card(
        self,
        dialog: Any,
        *,
        on_expand,
        on_close,
    ) -> MiniOscilloscopeCard:
        key = str(dialog.osc_component.name)
        existing = self._cards.get(key)
        if isinstance(existing, MiniOscilloscopeCard) and existing.dialog is dialog:
            existing.sync_from_dialog()
            self.reposition()
            return existing
        if existing is not None:
            self.remove_card_by_name(key)

        card = MiniOscilloscopeCard(dialog, self)
        card.expand_requested.connect(on_expand)
        card.close_requested.connect(on_close)
        self._cards[key] = card
        self._layout.addWidget(card, 0, Qt.AlignmentFlag.AlignBottom)
        self.show()
        self.reposition()
        return card

    def add_funcgen_card(
        self,
        dialog: Any,
        *,
        on_expand,
        on_close,
    ) -> MiniFunctionGeneratorCard:
        key = str(dialog.fg.name)
        existing = self._cards.get(key)
        if isinstance(existing, MiniFunctionGeneratorCard) and existing.dialog is dialog:
            existing.sync_from_dialog()
            self.reposition()
            return existing
        if existing is not None:
            self.remove_card_by_name(key)

        card = MiniFunctionGeneratorCard(dialog, self)
        card.expand_requested.connect(on_expand)
        card.close_requested.connect(on_close)
        self._cards[key] = card
        self._layout.addWidget(card, 0, Qt.AlignmentFlag.AlignBottom)
        self.show()
        self.reposition()
        return card

    def remove_card_for_dialog(self, dialog: Any) -> bool:
        for key, card in list(self._cards.items()):
            if card.dialog is dialog:
                return self.remove_card_by_name(key)
        return False

    def remove_card_by_name(self, comp_name: str) -> bool:
        card = self._cards.pop(str(comp_name), None)
        if card is None:
            return False
        self._layout.removeWidget(card)
        card.hide()
        card.deleteLater()
        if not self._cards:
            self._user_positioned = False
        self.reposition()
        return True

    def clear_all(self) -> None:
        for key in list(self._cards.keys()):
            card = self._cards.pop(key)
            self._layout.removeWidget(card)
            card.hide()
            card.deleteLater()
        self._user_positioned = False
        self.hide()

    def reposition(self) -> None:
        """Anchor tray cleanly at bottom-left by default, or clamp user-dragged position inside view."""
        if not self._cards:
            self.hide()
            return
        b = self._bounds_rect()
        if b.width() <= 0 or b.height() <= 0:
            return
        # Decide row vs stacked column so cards stay inside [14, b.width() - 215]
        cards = list(self._cards.values())
        row_w = sum(c.width() for c in cards) + max(0, len(cards) - 1) * self._layout.spacing()
        max_avail_w = max(350, b.width() - _MINIMAP_RESERVE_RIGHT_PX - 14)

        if row_w <= max_avail_w:
            self._layout.setDirection(QBoxLayout.Direction.LeftToRight)
            tray_w = row_w
            tray_h = max(c.height() for c in cards)
        else:
            self._layout.setDirection(QBoxLayout.Direction.TopToBottom)
            tray_w = max(c.width() for c in cards)
            tray_h = sum(c.height() for c in cards) + max(0, len(cards) - 1) * self._layout.spacing()

        self.setFixedSize(tray_w, tray_h)
        if self._user_positioned:
            self.clamp_to_bounds()
        else:
            # Center subtly within available left/center zone without ever crossing into right 215px reserve
            usable_zone_w = max(tray_w, b.width() - _MINIMAP_RESERVE_RIGHT_PX - 14)
            x = max(14, 14 + (usable_zone_w - tray_w) // 3)
            x = min(x, max(14, b.width() - _MINIMAP_RESERVE_RIGHT_PX - tray_w))
            y = max(12, b.height() - tray_h - 14)
            self.move(b.left() + x, b.top() + y)
        self.show()
        self.raise_()
