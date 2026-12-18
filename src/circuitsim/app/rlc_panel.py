"""Modeless Benchtop RLC / LCR Meter front-panel dialog (`LCR1` / `RLCMeter`)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from circuitsim.components.rlc_meter import RLCMeter, _format_clean_freq
from circuitsim.engine.netlist import Circuit
from circuitsim.engine.rlc_meter import (
    RLCMeasurement,
    format_rlc_engineering,
    measure_rlc_impedance,
    sweep_rlc_standard_frequencies,
)

if TYPE_CHECKING:
    from circuitsim.canvas.component_item import ComponentItem


class RLCMeterDialog(QDialog):
    """Interactive benchtop panel for configuring and measuring with `RLCMeter` (`LCR1`)."""

    measurement_updated = Signal(object)
    parameters_changed = Signal(str, dict)

    _ACTIVE_BTN_STYLE = (
        "background-color: #0284C7; color: #F8FAFC; border: 1px solid #38BDF8; "
        "border-radius: 4px; padding: 5px 8px; font-weight: bold;"
    )
    _IDLE_BTN_STYLE = (
        "background-color: #273244; color: #CBD5E1; border: 1px solid #3B4961; "
        "border-radius: 4px; padding: 5px 8px; font-weight: 600;"
    )

    def __init__(
        self,
        meter_or_item: RLCMeter | "ComponentItem",
        *,
        circuit_provider: Callable[[], Circuit] | None = None,
        parameter_changed_callback: Callable[[str, dict[str, object]], None] | None = None,
        closed_callback: Callable[["RLCMeterDialog"], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if hasattr(meter_or_item, "component"):
            self._item: "ComponentItem | None" = meter_or_item  # type: ignore[assignment]
            comp = meter_or_item.component
            if not isinstance(comp, RLCMeter):
                raise TypeError("RLCMeterDialog requires an RLCMeter component.")
            self.meter: RLCMeter = comp
        elif isinstance(meter_or_item, RLCMeter):
            self._item = None
            self.meter = meter_or_item
        else:
            raise TypeError("RLCMeterDialog requires an RLCMeter component.")

        self._circuit_provider = circuit_provider
        self._parameter_changed_callback = parameter_changed_callback
        self._closed_callback = closed_callback
        self._syncing: bool = False
        self._last_result: RLCMeasurement | None = None
        self._freq_unit_scale: float = 1000.0

        self.setWindowTitle(f"RLC / LCR Meter — {self.meter.name}")
        self.setMinimumWidth(520)
        self.setStyleSheet(
            """
            QDialog { background-color: #1A1F29; color: #E2E8F0; }
            QLabel { color: #CBD5E1; background: transparent; font-size: 11px; }
            QDoubleSpinBox, QComboBox {
                background-color: #0F172A;
                color: #F8FAFC;
                border: 1px solid #334155;
                border-radius: 4px;
                padding: 4px 6px;
                font-size: 12px;
            }
            QTableWidget {
                background-color: #0F172A;
                color: #E2E8F0;
                border: 1px solid #334155;
                gridline-color: #1E293B;
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #1E293B;
                color: #CBD5E1;
                border: 1px solid #334155;
                padding: 4px;
                font-weight: 600;
            }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # ------------------------------------------------------------------
        # Amber Warning Banner when External Active Source is Connected
        # ------------------------------------------------------------------
        self.ext_warning_banner = QLabel("")
        self.ext_warning_banner.setObjectName("rlc_ext_warning_banner")
        self.ext_warning_banner.setWordWrap(True)
        self.ext_warning_banner.setStyleSheet(
            "QLabel { background-color: #451A03; color: #FDE68A; border: 1px solid #F59E0B; "
            "border-radius: 5px; padding: 6px 10px; font-weight: 600; }"
        )
        self.ext_warning_banner.setVisible(False)
        root.addWidget(self.ext_warning_banner)

        # ------------------------------------------------------------------
        # High-Contrast Dark Benchtop LCD Display
        # ------------------------------------------------------------------
        lcd_frame = QFrame()
        lcd_frame.setStyleSheet(
            "QFrame { background-color: #0B1120; border: 2px solid #334155; border-radius: 6px; }"
        )
        lcd_layout = QVBoxLayout(lcd_frame)
        lcd_layout.setContentsMargins(12, 10, 12, 10)
        lcd_layout.setSpacing(4)

        top_row = QHBoxLayout()
        self.lcd_mode_badge = QLabel("AUTO (SER)")
        self.lcd_mode_badge.setObjectName("rlc_lcd_mode_badge")
        self.lcd_mode_badge.setFont(QFont("Consolas", 11, QFont.Weight.Bold))
        self.lcd_mode_badge.setStyleSheet("color: #22D3EE; border: none;")

        self.lcd_freq_badge = QLabel("1 kHz | 1 Vrms")
        self.lcd_freq_badge.setObjectName("rlc_lcd_freq_badge")
        self.lcd_freq_badge.setFont(QFont("Consolas", 10))
        self.lcd_freq_badge.setStyleSheet("color: #94A3B8; border: none;")

        self.lcd_status_badge = QLabel("READY")
        self.lcd_status_badge.setObjectName("rlc_lcd_status_badge")
        self.lcd_status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lcd_status_badge.setFixedWidth(92)

        top_row.addWidget(self.lcd_mode_badge)
        top_row.addStretch(1)
        top_row.addWidget(self.lcd_freq_badge)
        top_row.addSpacing(8)
        top_row.addWidget(self.lcd_status_badge)
        lcd_layout.addLayout(top_row)

        self.lcd_primary_label = QLabel("---")
        self.lcd_primary_label.setObjectName("rlc_lcd_primary_label")
        self.lcd_primary_label.setFont(QFont("Consolas", 20, QFont.Weight.Bold))
        self.lcd_primary_label.setStyleSheet("color: #4ADE80; border: none;")
        lcd_layout.addWidget(self.lcd_primary_label)

        self.lcd_secondary_label = QLabel("|Z|: --- | θ: ---")
        self.lcd_secondary_label.setObjectName("rlc_lcd_secondary_label")
        self.lcd_secondary_label.setFont(QFont("Consolas", 10))
        self.lcd_secondary_label.setStyleSheet("color: #CBD5E1; border: none;")
        lcd_layout.addWidget(self.lcd_secondary_label)

        self.lcd_detail_label = QLabel("Series / Parallel equivalent details")
        self.lcd_detail_label.setObjectName("rlc_lcd_detail_label")
        self.lcd_detail_label.setFont(QFont("Consolas", 9))
        self.lcd_detail_label.setStyleSheet("color: #94A3B8; border: none;")
        lcd_layout.addWidget(self.lcd_detail_label)
        root.addWidget(lcd_frame)

        # ------------------------------------------------------------------
        # Mode & Equivalent Circuit Model Selector Rows
        # ------------------------------------------------------------------
        mode_row = QHBoxLayout()
        mode_row.setSpacing(6)
        mode_row.addWidget(QLabel("Mode:"))
        self.mode_buttons: dict[str, QPushButton] = {}
        for m_key, caption in (
            ("AUTO", "AUTO"),
            ("L", "L"),
            ("C", "C"),
            ("R", "R"),
            ("Z", "Z / θ"),
        ):
            btn = QPushButton(caption)
            btn.setObjectName(f"rlc_mode_{m_key.lower()}")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _chk=False, mk=m_key: self.set_measurement_mode(mk))
            self.mode_buttons[m_key] = btn
            mode_row.addWidget(btn, 1)

        mode_row.addSpacing(8)
        mode_row.addWidget(QLabel("Model:"))
        self.model_buttons: dict[str, QPushButton] = {}
        for eq_key, caption in (("SER", "SER"), ("PAR", "PAR")):
            btn = QPushButton(caption)
            btn.setObjectName(f"rlc_model_{eq_key.lower()}")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _chk=False, ek=eq_key: self.set_equivalent_model(ek))
            self.model_buttons[eq_key] = btn
            mode_row.addWidget(btn)
        root.addLayout(mode_row)

        # ------------------------------------------------------------------
        # Test Frequency Presets & Custom Frequency Input
        # ------------------------------------------------------------------
        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        preset_row.addWidget(QLabel("Preset Freq:"))
        self.freq_buttons: dict[float, QPushButton] = {}
        for f_hz in RLCMeter.STANDARD_FREQUENCIES_HZ:
            btn = QPushButton(_format_clean_freq(f_hz))
            btn.setObjectName(f"rlc_freq_{int(f_hz)}")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _chk=False, f=f_hz: self.set_test_frequency(f))
            self.freq_buttons[f_hz] = btn
            preset_row.addWidget(btn, 1)
        root.addLayout(preset_row)

        ctrl_grid = QGridLayout()
        ctrl_grid.setSpacing(8)

        ctrl_grid.addWidget(QLabel("Custom Freq:"), 0, 0)
        freq_box = QHBoxLayout()
        freq_box.setSpacing(6)
        self.freq_spin = QDoubleSpinBox()
        self.freq_spin.setObjectName("rlc_freq_spin")
        self.freq_spin.setRange(0.001, 10_000_000.0)
        self.freq_spin.setDecimals(3)
        self.freq_spin.setSingleStep(1.0)
        self.freq_spin.valueChanged.connect(self._on_freq_spin_changed)

        self.freq_unit_combo = QComboBox()
        self.freq_unit_combo.setObjectName("rlc_freq_unit_combo")
        self.freq_unit_combo.addItem("Hz", 1.0)
        self.freq_unit_combo.addItem("kHz", 1_000.0)
        self.freq_unit_combo.addItem("MHz", 1_000_000.0)
        self.freq_unit_combo.currentIndexChanged.connect(self._on_freq_unit_changed)

        freq_box.addWidget(self.freq_spin, 1)
        freq_box.addWidget(self.freq_unit_combo)
        ctrl_grid.addLayout(freq_box, 0, 1)

        ctrl_grid.addWidget(QLabel("Test Level:"), 1, 0)
        level_row = QHBoxLayout()
        level_row.setSpacing(6)
        self.vrms_buttons: dict[float, QPushButton] = {}
        for v_lvl in (0.1, 0.5, 1.0):
            lbl = "1.0 Vrms" if v_lvl == 1.0 else f"{v_lvl:g} V"
            btn = QPushButton(lbl)
            btn.setObjectName(f"rlc_vrms_{str(v_lvl).replace('.', '_')}")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _chk=False, vv=v_lvl: self.set_test_voltage(vv))
            self.vrms_buttons[v_lvl] = btn
            level_row.addWidget(btn, 1)
        ctrl_grid.addLayout(level_row, 1, 1)
        root.addLayout(ctrl_grid)

        # ------------------------------------------------------------------
        # Action Bar & Expandable 5-Frequency Sweep Table
        # ------------------------------------------------------------------
        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self.btn_measure = QPushButton("Measure / Refresh")
        self.btn_measure.setObjectName("rlc_btn_measure")
        self.btn_measure.setStyleSheet(
            "QPushButton { background-color: #15803D; color: #F8FAFC; border: 1px solid #22C55E; "
            "border-radius: 4px; padding: 6px 12px; font-weight: bold; }"
            "QPushButton:hover { background-color: #16A34A; }"
        )
        self.btn_measure.clicked.connect(self.measure_now)

        self.btn_freq_table = QPushButton("Freq Table (100Hz–100kHz)")
        self.btn_freq_table.setObjectName("rlc_btn_freq_table")
        self.btn_freq_table.setCheckable(True)
        self.btn_freq_table.setStyleSheet(self._IDLE_BTN_STYLE)
        self.btn_freq_table.toggled.connect(self._on_freq_table_toggled)

        action_row.addWidget(self.btn_measure, 1)
        action_row.addWidget(self.btn_freq_table, 1)
        root.addLayout(action_row)

        self.freq_table = QTableWidget(len(RLCMeter.STANDARD_FREQUENCIES_HZ), 6, self)
        self.freq_table.setObjectName("rlc_freq_table")
        self.freq_table.setHorizontalHeaderLabels(
            ["Frequency", "|Z|", "Phase (°)", "Primary", "Q / D", "ESR"]
        )
        self.freq_table.verticalHeader().setVisible(False)
        self.freq_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.freq_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.freq_table.setMinimumHeight(168)
        self.freq_table.setVisible(False)
        root.addWidget(self.freq_table)

        self._choose_initial_freq_unit()
        self.sync_from_component()
        self.measure_now()

    def _choose_initial_freq_unit(self) -> None:
        freq = float(self.meter.test_frequency_hz)
        if freq >= 1e6:
            self._freq_unit_scale = 1e6
        elif freq >= 1e3:
            self._freq_unit_scale = 1e3
        else:
            self._freq_unit_scale = 1.0

    def _current_circuit(self) -> Circuit:
        if self._circuit_provider is not None:
            return self._circuit_provider()
        fallback = Circuit()
        fallback.add(self.meter)
        return fallback

    def set_measurement_mode(self, mode: str) -> None:
        self._apply_updates({"measurement_mode": str(mode)})

    def set_equivalent_model(self, model: str) -> None:
        self._apply_updates({"equivalent_model": str(model)})

    def set_test_frequency(self, freq_hz: float) -> None:
        self.meter.test_frequency_hz = RLCMeter._validate_freq(freq_hz)
        self._choose_initial_freq_unit()
        self._apply_updates({"test_frequency_hz": self.meter.test_frequency_hz})

    def set_test_voltage(self, vrms: float) -> None:
        self._apply_updates({"test_voltage_vrms": float(vrms)})

    def _on_freq_unit_changed(self, index: int) -> None:
        if self._syncing:
            return
        scale = float(self.freq_unit_combo.itemData(index) or 1.0)
        self._freq_unit_scale = scale
        hz = max(1.0, min(1e7, float(self.freq_spin.value()) * scale))
        self._apply_updates({"test_frequency_hz": hz})

    def _on_freq_spin_changed(self, value: float) -> None:
        if self._syncing:
            return
        hz = max(1.0, min(1e7, float(value) * self._freq_unit_scale))
        self._apply_updates({"test_frequency_hz": hz})

    def _on_freq_table_toggled(self, checked: bool) -> None:
        self.btn_freq_table.setStyleSheet(self._ACTIVE_BTN_STYLE if checked else self._IDLE_BTN_STYLE)
        self.freq_table.setVisible(bool(checked))
        if checked:
            self.refresh_frequency_table()

    def _apply_updates(self, updates: dict[str, object]) -> None:
        if self._syncing:
            return
        applied: dict[str, object] = {}
        for k, v in updates.items():
            self.meter.set_parameter_value(k, v)  # type: ignore[arg-type]
            applied[k] = getattr(self.meter, k)
        self.sync_from_component()
        self.measure_now()
        self.parameters_changed.emit(self.meter.name, applied)
        if self._parameter_changed_callback is not None:
            self._parameter_changed_callback(self.meter.name, applied)

    def sync_from_component(self) -> None:
        """Synchronize front-panel buttons & inputs from `self.meter`."""
        self._syncing = True
        try:
            for mk, btn in self.mode_buttons.items():
                active = mk == self.meter.measurement_mode
                btn.setChecked(active)
                btn.setStyleSheet(self._ACTIVE_BTN_STYLE if active else self._IDLE_BTN_STYLE)

            for ek, btn in self.model_buttons.items():
                active = ek == self.meter.equivalent_model
                btn.setChecked(active)
                btn.setStyleSheet(self._ACTIVE_BTN_STYLE if active else self._IDLE_BTN_STYLE)

            for f_hz, btn in self.freq_buttons.items():
                active = abs(self.meter.test_frequency_hz - f_hz) <= 1e-6 * max(1.0, f_hz)
                btn.setChecked(active)
                btn.setStyleSheet(self._ACTIVE_BTN_STYLE if active else self._IDLE_BTN_STYLE)

            for v_lvl, btn in self.vrms_buttons.items():
                active = abs(self.meter.test_voltage_vrms - v_lvl) <= 1e-6
                btn.setChecked(active)
                btn.setStyleSheet(self._ACTIVE_BTN_STYLE if active else self._IDLE_BTN_STYLE)

            idx = self.freq_unit_combo.findData(self._freq_unit_scale)
            if idx >= 0:
                self.freq_unit_combo.setCurrentIndex(idx)
            self.freq_spin.setValue(float(self.meter.test_frequency_hz) / self._freq_unit_scale)
        finally:
            self._syncing = False

    def measure_now(self) -> RLCMeasurement:
        """Run an active AC impedance measurement at `self.meter`'s configured settings."""
        circ = self._current_circuit()
        result = measure_rlc_impedance(circ, self.meter)
        self._last_result = result
        self._render_measurement(result)
        if self.freq_table.isVisible():
            self.refresh_frequency_table(circ)
        self._update_canvas_item()
        self.measurement_updated.emit(result)
        return result

    def refresh_frequency_table(self, circuit: Circuit | None = None) -> list[RLCMeasurement]:
        """Populate the 5-frequency sweep comparison table `(100Hz–100kHz)`."""
        circ = circuit if circuit is not None else self._current_circuit()
        rows = sweep_rlc_standard_frequencies(circ, self.meter)
        for row_idx, meas in enumerate(rows):
            f_str = _format_clean_freq(meas.test_frequency_hz)
            z_str = format_rlc_engineering(meas.z_mag_ohm, "Ω") if meas.valid else meas.status
            ph_str = f"{meas.phase_deg:+.1f}°" if meas.valid else "--"
            prim_str = (
                f"{meas.primary_label}: {meas.primary_value_text}"
                if meas.valid
                else meas.status
            )
            if not meas.valid:
                qd_str = "--"
            elif meas.detected_type == "C" and meas.d_factor is not None:
                qd_str = f"D={meas.d_factor:.4f}"
            elif meas.q_factor is not None:
                qd_str = f"Q={meas.q_factor:.2f}"
            else:
                qd_str = "D=0.0000"
            esr_str = format_rlc_engineering(meas.esr_ohm, "Ω") if meas.valid else "--"
            for col_idx, txt in enumerate((f_str, z_str, ph_str, prim_str, qd_str, esr_str)):
                cell = QTableWidgetItem(txt)
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.freq_table.setItem(row_idx, col_idx, cell)
        return rows

    def _render_measurement(self, res: RLCMeasurement) -> None:
        freq_txt = _format_clean_freq(res.test_frequency_hz)
        mode_tag = (
            f"AUTO → {res.detected_type}"
            if self.meter.measurement_mode == "AUTO"
            else self.meter.measurement_mode
        )
        self.lcd_mode_badge.setText(f"{mode_tag} ({res.equivalent_model})")
        self.lcd_freq_badge.setText(f"{freq_txt} | {res.test_voltage_vrms:g} Vrms")

        if res.external_sources_detected:
            srcs = ", ".join(res.external_sources_detected)
            self.ext_warning_banner.setText(
                f"⚠ External source detected ({srcs}) — turn off power or disconnect source for passive measurement."
            )
            self.ext_warning_banner.setVisible(True)
        else:
            self.ext_warning_banner.setVisible(False)
            self.ext_warning_banner.setText("")

        if res.status == "OK":
            self.lcd_status_badge.setText("LOCKED")
            self.lcd_status_badge.setStyleSheet(
                "background-color: #14532D; color: #4ADE80; border: 1px solid #22C55E; "
                "border-radius: 3px; font-weight: bold; padding: 2px;"
            )
            self.lcd_primary_label.setText(f"{res.primary_label}: {res.primary_value_text}")
            self.lcd_primary_label.setStyleSheet("color: #4ADE80; border: none;")
            self.lcd_secondary_label.setText(res.secondary_text)

            rs_txt = format_rlc_engineering(res.r_series_ohm, "Ω")
            xs_txt = format_rlc_engineering(res.x_series_ohm, "Ω")
            rp_txt = format_rlc_engineering(res.r_parallel_ohm, "Ω")
            detail_parts = [f"Rs: {rs_txt}", f"Xs: {xs_txt}", f"Rp: {rp_txt}"]
            if res.c_series_f is not None:
                detail_parts.append(f"Cs: {format_rlc_engineering(res.c_series_f, 'F')}")
            if res.l_series_h is not None:
                detail_parts.append(f"Ls: {format_rlc_engineering(res.l_series_h, 'H')}")
            self.lcd_detail_label.setText(" | ".join(detail_parts))
        elif res.status == "SHORT":
            self.lcd_status_badge.setText("SHORT")
            self.lcd_status_badge.setStyleSheet(
                "background-color: #78350F; color: #FCD34D; border: 1px solid #F59E0B; "
                "border-radius: 3px; font-weight: bold; padding: 2px;"
            )
            self.lcd_primary_label.setText("SHORT")
            self.lcd_primary_label.setStyleSheet("color: #FCD34D; border: none;")
            self.lcd_secondary_label.setText(res.secondary_text)
            self.lcd_detail_label.setText(f"|Z|: {format_rlc_engineering(res.z_mag_ohm, 'Ω')} ∠ 0.0°")
        else:
            self.lcd_status_badge.setText(res.status)
            self.lcd_status_badge.setStyleSheet(
                "background-color: #450A0A; color: #F87171; border: 1px solid #EF4444; "
                "border-radius: 3px; font-weight: bold; padding: 2px;"
            )
            self.lcd_primary_label.setText(res.status)
            self.lcd_primary_label.setStyleSheet("color: #F87171; border: none;")
            self.lcd_secondary_label.setText(res.secondary_text)
            self.lcd_detail_label.setText("Open circuit across HI and LO terminals")

    def _update_canvas_item(self) -> None:
        item = self._item
        if item is None:
            return
        try:
            item.live_display_value = self.meter.display_value
            item.setToolTip(item.get_live_tooltip(is_running=False))
            item.invalidate_geometry_cache()
            item.update()
        except RuntimeError:
            self._item = None

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._closed_callback is not None:
            cb = self._closed_callback
            self._closed_callback = None
            try:
                cb(self)
            except RuntimeError:
                pass
        super().closeEvent(event)


__all__ = ["RLCMeterDialog"]
