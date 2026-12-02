"""Modeless 4-tab Interactive EE Pocket Calculators dialog."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from circuitsim.dialogs.value_parser import format_engineering_value, parse_engineering_value
from circuitsim.engine.calculators import (
    design_led_resistor,
    design_ne555_timer,
    design_rc_rlc_filter,
    design_voltage_divider,
)


class CalculatorsDialog(QDialog):
    """Modeless toolbox with LED Resistor, E24 Divider, RC/RLC Filter, and 555 Timer tabs."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("EE Pocket Calculators")
        self.setModal(False)
        self.resize(520, 400)

        root = QVBoxLayout(self)
        root.setSpacing(8)

        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("calculators_tabs")
        root.addWidget(self.tabs, stretch=1)

        self._build_led_tab()
        self._build_divider_tab()
        self._build_filter_tab()
        self._build_555_tab()

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        close_btn = QPushButton("Close", self)
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

        self._recalc_led()
        self._recalc_divider()
        self._recalc_filter()
        self._recalc_555()

    def _build_led_tab(self) -> None:
        tab = QWidget(self.tabs)
        form = QFormLayout(tab)
        form.setSpacing(8)
        self.led_vs_edit = QLineEdit("5", tab)
        self.led_vf_edit = QLineEdit("2.0", tab)
        self.led_it_edit = QLineEdit("20m", tab)
        self.led_series_combo = QComboBox(tab)
        self.led_series_combo.addItems(["E24", "E12"])
        self.led_result_label = QLabel("", tab)
        self.led_result_label.setObjectName("calc_led_result_label")
        self.led_result_label.setWordWrap(True)
        self.led_result_label.setStyleSheet(
            "background: rgba(56, 189, 248, 0.10); border: 1px solid rgba(56, 189, 248, 0.3); "
            "border-radius: 5px; padding: 8px; font-weight: 600;"
        )
        form.addRow("Supply Voltage V_cc (V):", self.led_vs_edit)
        form.addRow("LED Forward Drop V_f (V):", self.led_vf_edit)
        form.addRow("Target Current I_f (A):", self.led_it_edit)
        form.addRow("E-Series:", self.led_series_combo)
        form.addRow("Recommended:", self.led_result_label)
        for w in (self.led_vs_edit, self.led_vf_edit, self.led_it_edit):
            w.textChanged.connect(self._recalc_led)
        self.led_series_combo.currentTextChanged.connect(self._recalc_led)
        self.tabs.addTab(tab, "LED Resistor")

    def _recalc_led(self) -> None:
        try:
            res = design_led_resistor(
                parse_engineering_value(self.led_vs_edit.text().strip()),
                parse_engineering_value(self.led_vf_edit.text().strip()),
                parse_engineering_value(self.led_it_edit.text().strip()),
                series=self.led_series_combo.currentText(),
            )
            self.led_result_label.setText(
                f"Exact R: {format_engineering_value(res.r_exact_ohm, 'Ω', sig_figs=4)}\n"
                f"Nearest {res.series}: {format_engineering_value(res.r_standard_ohm, 'Ω', sig_figs=4)}  "
                f"(I_actual = {format_engineering_value(res.i_actual_a, 'A', sig_figs=3)})\n"
                f"Power: {format_engineering_value(res.power_w, 'W', sig_figs=3)}  "
                f"→  Use ≥ {res.recommended_rating_w:g} W resistor (2× derated)"
            )
        except Exception as exc:
            self.led_result_label.setText(f"Input error: {exc}")

    def _build_divider_tab(self) -> None:
        tab = QWidget(self.tabs)
        vbox = QVBoxLayout(tab)
        form = QFormLayout()
        self.div_vin_edit = QLineEdit("12", tab)
        self.div_vout_edit = QLineEdit("3.3", tab)
        self.div_scale_edit = QLineEdit("10k", tab)
        self.div_series_combo = QComboBox(tab)
        self.div_series_combo.addItems(["E24", "E12"])
        form.addRow("Input V_in (V):", self.div_vin_edit)
        form.addRow("Target V_out (V):", self.div_vout_edit)
        form.addRow("Impedance Scale (Ω):", self.div_scale_edit)
        form.addRow("E-Series:", self.div_series_combo)
        vbox.addLayout(form)

        self.div_table = QTableWidget(0, 5, tab)
        self.div_table.setObjectName("calc_divider_table")
        self.div_table.setHorizontalHeaderLabels(["R_top", "R_bot", "V_out", "Error %", "I_q"])
        self.div_table.verticalHeader().setVisible(False)
        self.div_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.div_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        vbox.addWidget(self.div_table, stretch=1)

        self.div_status_label = QLabel("", tab)
        vbox.addWidget(self.div_status_label)

        for w in (self.div_vin_edit, self.div_vout_edit, self.div_scale_edit):
            w.textChanged.connect(self._recalc_divider)
        self.div_series_combo.currentTextChanged.connect(self._recalc_divider)
        self.tabs.addTab(tab, "Voltage Divider")

    def _recalc_divider(self) -> None:
        try:
            opts = design_voltage_divider(
                parse_engineering_value(self.div_vin_edit.text().strip()),
                parse_engineering_value(self.div_vout_edit.text().strip()),
                r_scale_ohm=parse_engineering_value(self.div_scale_edit.text().strip()),
                series=self.div_series_combo.currentText(),
                top_n=3,
            )
            self.div_table.setRowCount(len(opts))
            for idx, opt in enumerate(opts):
                self.div_table.setItem(
                    idx, 0, QTableWidgetItem(format_engineering_value(opt.r_top_ohm, "Ω", sig_figs=4))
                )
                self.div_table.setItem(
                    idx, 1, QTableWidgetItem(format_engineering_value(opt.r_bottom_ohm, "Ω", sig_figs=4))
                )
                self.div_table.setItem(idx, 2, QTableWidgetItem(f"{opt.v_out_actual:.4f} V"))
                self.div_table.setItem(idx, 3, QTableWidgetItem(f"{opt.error_pct:.3f}%"))
                self.div_table.setItem(
                    idx, 4, QTableWidgetItem(format_engineering_value(opt.quiescent_current_a, "A", sig_figs=3))
                )
            self.div_status_label.setText(f"Best pair error: {opts[0].error_pct:.3f}%")
        except Exception as exc:
            self.div_table.setRowCount(0)
            self.div_status_label.setText(f"Input error: {exc}")

    def _build_filter_tab(self) -> None:
        tab = QWidget(self.tabs)
        form = QFormLayout(tab)
        self.flt_r_edit = QLineEdit("1k", tab)
        self.flt_c_edit = QLineEdit("100n", tab)
        self.flt_l_edit = QLineEdit("0", tab)
        self.flt_target_edit = QLineEdit("1k", tab)
        self.flt_solve_c_btn = QPushButton("Solve C for Target f_c", tab)
        self.flt_solve_c_btn.setObjectName("calc_filter_solve_c_btn")
        self.flt_result_label = QLabel("", tab)
        self.flt_result_label.setObjectName("calc_filter_result_label")
        self.flt_result_label.setWordWrap(True)
        self.flt_result_label.setStyleSheet(
            "background: rgba(56, 189, 248, 0.10); border: 1px solid rgba(56, 189, 248, 0.3); "
            "border-radius: 5px; padding: 8px; font-weight: 600;"
        )
        form.addRow("Resistance R (Ω):", self.flt_r_edit)
        form.addRow("Capacitance C (F):", self.flt_c_edit)
        form.addRow("Inductance L (H, 0 = RC):", self.flt_l_edit)
        target_row = QHBoxLayout()
        target_row.addWidget(self.flt_target_edit)
        target_row.addWidget(self.flt_solve_c_btn)
        form.addRow("Target Cutoff f_c (Hz):", target_row)
        form.addRow("Filter Response:", self.flt_result_label)

        for w in (self.flt_r_edit, self.flt_c_edit, self.flt_l_edit):
            w.textChanged.connect(self._recalc_filter)
        self.flt_solve_c_btn.clicked.connect(self._solve_filter_c)
        self.tabs.addTab(tab, "RC / RLC Filter")

    def _recalc_filter(self) -> None:
        try:
            l_val = parse_engineering_value(self.flt_l_edit.text().strip() or "0")
            res = design_rc_rlc_filter(
                r_ohm=parse_engineering_value(self.flt_r_edit.text().strip()),
                c_f=parse_engineering_value(self.flt_c_edit.text().strip()),
                l_h=l_val if l_val > 0.0 else None,
            )
            extra = (
                f"Z₀ = {format_engineering_value(res.z0_ohm, 'Ω', sig_figs=4)}  |  Q = {res.q_factor:.3g}"
                if res.z0_ohm is not None
                else f"τ = {format_engineering_value(res.tau_s, 's', sig_figs=4)}"
            )
            self.flt_result_label.setText(
                f"{res.kind} Cutoff f_c = {format_engineering_value(res.f_c_hz, 'Hz', sig_figs=4)}\n"
                f"Nearest E24 C = {format_engineering_value(res.c_standard_f, 'F', sig_figs=3)}  |  {extra}"
            )
        except Exception as exc:
            self.flt_result_label.setText(f"Input error: {exc}")

    def _solve_filter_c(self) -> None:
        try:
            l_val = parse_engineering_value(self.flt_l_edit.text().strip() or "0")
            res = design_rc_rlc_filter(
                r_ohm=parse_engineering_value(self.flt_r_edit.text().strip()),
                c_f=1e-9,
                l_h=l_val if l_val > 0.0 else None,
                f_target_hz=parse_engineering_value(self.flt_target_edit.text().strip()),
                solve_for="c",
            )
            self.flt_c_edit.setText(format_engineering_value(res.c_f, "", sig_figs=4).strip())
        except Exception as exc:
            self.flt_result_label.setText(f"Input error: {exc}")

    def _build_555_tab(self) -> None:
        tab = QWidget(self.tabs)
        form = QFormLayout(tab)
        self.t555_mode_combo = QComboBox(tab)
        self.t555_mode_combo.setObjectName("calc_555_mode_combo")
        self.t555_mode_combo.addItem("Astable Oscillator", "astable")
        self.t555_mode_combo.addItem("Monostable One-Shot", "monostable")
        self.t555_ra_edit = QLineEdit("10k", tab)
        self.t555_rb_edit = QLineEdit("10k", tab)
        self.t555_c_edit = QLineEdit("10u", tab)
        self.t555_result_label = QLabel("", tab)
        self.t555_result_label.setObjectName("calc_555_result_label")
        self.t555_result_label.setWordWrap(True)
        self.t555_result_label.setStyleSheet(
            "background: rgba(56, 189, 248, 0.10); border: 1px solid rgba(56, 189, 248, 0.3); "
            "border-radius: 5px; padding: 8px; font-weight: 600;"
        )
        form.addRow("Timer Mode:", self.t555_mode_combo)
        form.addRow("R_A (Ω):", self.t555_ra_edit)
        form.addRow("R_B (Ω):", self.t555_rb_edit)
        form.addRow("Timing Capacitor C (F):", self.t555_c_edit)
        form.addRow("Output Timing:", self.t555_result_label)
        self.t555_mode_combo.currentIndexChanged.connect(self._recalc_555)
        for w in (self.t555_ra_edit, self.t555_rb_edit, self.t555_c_edit):
            w.textChanged.connect(self._recalc_555)
        self.tabs.addTab(tab, "555 Timer")

    def _recalc_555(self) -> None:
        mode = str(self.t555_mode_combo.currentData() or "astable")
        self.t555_rb_edit.setEnabled(mode == "astable")
        try:
            res = design_ne555_timer(
                mode=mode,
                r_a_ohm=parse_engineering_value(self.t555_ra_edit.text().strip()),
                r_b_ohm=parse_engineering_value(self.t555_rb_edit.text().strip() or "10k"),
                c_f=parse_engineering_value(self.t555_c_edit.text().strip()),
            )
            if mode == "monostable":
                self.t555_result_label.setText(
                    f"One-Shot Pulse Width: {format_engineering_value(res.t_high_s, 's', sig_figs=4)} "
                    f"(= 1.1 · R_A · C)"
                )
            else:
                self.t555_result_label.setText(
                    f"Frequency: {format_engineering_value(res.freq_hz, 'Hz', sig_figs=4)}  |  "
                    f"Duty Cycle: {res.duty_pct:.1f}%\n"
                    f"t_high = {format_engineering_value(res.t_high_s, 's', sig_figs=3)}  |  "
                    f"t_low = {format_engineering_value(res.t_low_s, 's', sig_figs=3)}"
                )
        except Exception as exc:
            self.t555_result_label.setText(f"Input error: {exc}")
