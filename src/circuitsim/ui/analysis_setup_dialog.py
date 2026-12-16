"""Pro SPICE Analysis Setup dialog and background `AnalysisWorker` (Phase S3)."""

from __future__ import annotations

import copy
import threading
from typing import Any, Callable

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.themes import ThemeMode, resolve_theme_mode
from circuitsim.dialogs.value_parser import parse_engineering_value
from circuitsim.components.base import Component
from circuitsim.components.diode import Diode
from circuitsim.components.function_generator import FunctionGenerator
from circuitsim.components.ground import Ground
from circuitsim.components.net_label import NetLabel
from circuitsim.components.resistor import Resistor
from circuitsim.components.sources import ACVoltageSource, DCCurrentSource, DCVoltageSource
from circuitsim.engine.netlist import Circuit
from circuitsim.engine.ngspice_analyses import (
    AnalysisCancelledError,
    AnalysisResult,
    DCSweepConfig,
    FourierConfig,
    MonteCarloConfig,
    NoiseConfig,
    ParameterSweepConfig,
    TemperatureSweepConfig,
    run_dc_sweep_analysis,
    run_fourier_analysis,
    run_monte_carlo_analysis,
    run_noise_analysis,
    run_parameter_sweep_analysis,
    run_temperature_sweep_analysis,
)
from circuitsim.engine.ngspice_diagnostics import translate_ngspice_errors
from circuitsim.engine.ngspice_driver import NgspiceExecutionError
from circuitsim.engine.ngspice_netlist import _prepare_flat_components


TAB_KEYS: tuple[str, ...] = (
    "dc_sweep",
    "param_sweep",
    "temp_sweep",
    "fourier",
    "monte_carlo",
    "noise",
)


def _parse_probe_list(raw: str) -> tuple[str, ...]:
    items = [p.strip() for p in str(raw or "").split(",") if p.strip()]
    return tuple(items) or ("V(out)",)


def _parse_float_list(raw: str) -> tuple[float, ...]:
    vals: list[float] = []
    for tok in str(raw or "").replace(";", ",").split(","):
        s = tok.strip()
        if not s:
            continue
        vals.append(float(parse_engineering_value(s)))
    return tuple(vals)


class AnalysisWorker(QThread):
    """Background worker running Pro SPICE analyses cleanly off the GUI thread."""

    progress = Signal(int, int, str)
    finished_result = Signal(object)
    failed = Signal(str, list)
    cancelled = Signal()

    def __init__(
        self,
        circuit: Circuit,
        analysis_key: str,
        config: Any,
        *,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._circuit = copy.deepcopy(circuit)
        self._key = str(analysis_key)
        self._config = config
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:  # noqa: D401
        def _cb(step: int, total: int, msg: str) -> None:
            self.progress.emit(int(step), max(1, int(total)), str(msg))

        try:
            runners = {
                "dc_sweep": run_dc_sweep_analysis,
                "param_sweep": run_parameter_sweep_analysis,
                "temp_sweep": run_temperature_sweep_analysis,
                "fourier": run_fourier_analysis,
                "monte_carlo": run_monte_carlo_analysis,
                "noise": run_noise_analysis,
            }
            runner = runners.get(self._key)
            if runner is None:
                raise ValueError(f"Unsupported analysis key {self._key!r}.")
            res: AnalysisResult = runner(
                self._circuit,
                self._config,
                progress_cb=_cb,
                cancel_event=self._cancel_event,
            )
            if self._cancel_event.is_set():
                self.cancelled.emit()
                return
            self.finished_result.emit(res)
        except AnalysisCancelledError:
            self.cancelled.emit()
        except NgspiceExecutionError as exc:
            diags = translate_ngspice_errors(
                getattr(exc, "log_lines", ()) or [str(exc)],
                circuit=self._circuit,
            )
            self.failed.emit(str(exc), list(diags))
        except Exception as exc:
            self.failed.emit(str(exc), [])


class AnalysisSetupDialog(QDialog):
    """Tabbed Pro SPICE analysis configuration & non-blocking runner dialog."""

    analysis_ready = Signal(object)
    diagnostics_ready = Signal(list)
    open_grapher_requested = Signal()

    _SESSION_STATE: dict[str, dict[str, Any]] = {}

    def __init__(
        self,
        circuit_provider: Callable[[], Circuit] | None = None,
        *,
        before_run_hook: Callable[[], None] | None = None,
        theme: ThemeMode | str = ThemeMode.DARK,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Pro SPICE Analyses Setup")
        self.setObjectName("AnalysisSetupDialog")
        self.resize(620, 520)

        self._circuit_provider = circuit_provider
        self._before_run_hook = before_run_hook
        self._theme_mode = resolve_theme_mode(theme)
        self._worker: AnalysisWorker | None = None
        self._comp_params_map: dict[str, list[tuple[str, str, float]]] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        self.tabs = QTabWidget(self)
        self._build_dc_tab()
        self._build_param_tab()
        self._build_temp_tab()
        self._build_fourier_tab()
        self._build_mc_tab()
        self._build_noise_tab()
        root.addWidget(self.tabs, 1)

        # Progress & Action Row
        prog_box = QGroupBox("Execution Status", self)
        pg_layout = QVBoxLayout(prog_box)
        self.progress_bar = QProgressBar(prog_box)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label = QLabel("Configure an analysis tab and click Run Analysis.", prog_box)
        self.status_label.setWordWrap(True)
        pg_layout.addWidget(self.progress_bar)
        pg_layout.addWidget(self.status_label)
        root.addWidget(prog_box)

        btn_row = QHBoxLayout()
        self.btn_refresh = QPushButton("Refresh Circuit Nodes", self)
        self.btn_open_grapher = QPushButton("Open Grapher", self)
        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.setEnabled(False)
        self.btn_run = QPushButton("Run Analysis", self)
        self.btn_run.setDefault(True)
        btn_row.addWidget(self.btn_refresh)
        btn_row.addWidget(self.btn_open_grapher)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_run)
        root.addLayout(btn_row)

        self.btn_refresh.clicked.connect(self.refresh_from_provider)
        self.btn_open_grapher.clicked.connect(self.open_grapher_requested.emit)
        self.btn_run.clicked.connect(self.run_current_tab)
        self.btn_cancel.clicked.connect(self.cancel_running)

        self.refresh_from_provider()
        self._restore_session_defaults()

    # ------------------------------------------------------------------
    # Tab Builders
    # ------------------------------------------------------------------

    def _build_dc_tab(self) -> None:
        tab = QWidget(self.tabs)
        form = QFormLayout(tab)
        self.dc_source_combo = QComboBox(tab)
        self.dc_source_combo.setEditable(True)
        self.dc_start_spin = QDoubleSpinBox(tab)
        self.dc_start_spin.setRange(-1e5, 1e5)
        self.dc_start_spin.setDecimals(4)
        self.dc_start_spin.setValue(0.0)
        self.dc_stop_spin = QDoubleSpinBox(tab)
        self.dc_stop_spin.setRange(-1e5, 1e5)
        self.dc_stop_spin.setDecimals(4)
        self.dc_stop_spin.setValue(5.0)
        self.dc_step_spin = QDoubleSpinBox(tab)
        self.dc_step_spin.setRange(1e-6, 1e5)
        self.dc_step_spin.setDecimals(4)
        self.dc_step_spin.setValue(0.1)
        self.dc_probes_edit = QLineEdit("V(out)", tab)
        self.dc_probes_edit.setPlaceholderText("Comma-separated e.g. V(out), -I(V1), I(D1)")

        self.dc_sec_enable = QCheckBox("Nested Secondary Source Sweep", tab)
        self.dc_sec_source_combo = QComboBox(tab)
        self.dc_sec_source_combo.setEditable(True)
        self.dc_sec_start_spin = QDoubleSpinBox(tab)
        self.dc_sec_start_spin.setRange(-1e5, 1e5)
        self.dc_sec_start_spin.setValue(1.0)
        self.dc_sec_stop_spin = QDoubleSpinBox(tab)
        self.dc_sec_stop_spin.setRange(-1e5, 1e5)
        self.dc_sec_stop_spin.setValue(5.0)
        self.dc_sec_step_spin = QDoubleSpinBox(tab)
        self.dc_sec_step_spin.setRange(1e-6, 1e5)
        self.dc_sec_step_spin.setValue(1.0)

        for w in (
            self.dc_sec_source_combo,
            self.dc_sec_start_spin,
            self.dc_sec_stop_spin,
            self.dc_sec_step_spin,
        ):
            w.setEnabled(False)
        self.dc_sec_enable.toggled.connect(
            lambda on: [
                w.setEnabled(on)
                for w in (
                    self.dc_sec_source_combo,
                    self.dc_sec_start_spin,
                    self.dc_sec_stop_spin,
                    self.dc_sec_step_spin,
                )
            ]
        )

        form.addRow("Primary Source:", self.dc_source_combo)
        form.addRow("Start Value:", self.dc_start_spin)
        form.addRow("Stop Value:", self.dc_stop_spin)
        form.addRow("Step Size:", self.dc_step_spin)
        form.addRow("Output Probes:", self.dc_probes_edit)
        form.addRow(self.dc_sec_enable)
        form.addRow("Secondary Source:", self.dc_sec_source_combo)
        form.addRow("Sec. Start:", self.dc_sec_start_spin)
        form.addRow("Sec. Stop:", self.dc_sec_stop_spin)
        form.addRow("Sec. Step:", self.dc_sec_step_spin)
        self.tabs.addTab(tab, "DC Sweep")

    def _build_param_tab(self) -> None:
        tab = QWidget(self.tabs)
        form = QFormLayout(tab)
        self.pm_comp_combo = QComboBox(tab)
        self.pm_param_combo = QComboBox(tab)
        self.pm_scale_combo = QComboBox(tab)
        self.pm_scale_combo.addItem("Linear", "linear")
        self.pm_scale_combo.addItem("Logarithmic", "log")
        self.pm_scale_combo.addItem("List", "list")

        self.pm_start_spin = QDoubleSpinBox(tab)
        self.pm_start_spin.setRange(1e-12, 1e12)
        self.pm_start_spin.setDecimals(6)
        self.pm_start_spin.setValue(100.0)
        self.pm_stop_spin = QDoubleSpinBox(tab)
        self.pm_stop_spin.setRange(1e-12, 1e12)
        self.pm_stop_spin.setDecimals(6)
        self.pm_stop_spin.setValue(10000.0)
        self.pm_points_spin = QSpinBox(tab)
        self.pm_points_spin.setRange(2, 200)
        self.pm_points_spin.setValue(5)
        self.pm_list_edit = QLineEdit("1000, 4700, 10000", tab)
        self.pm_list_edit.setEnabled(False)
        self.pm_scale_combo.currentIndexChanged.connect(self._on_pm_scale_changed)

        self.pm_base_combo = QComboBox(tab)
        self.pm_base_combo.addItem("DC Operating Point (OP)", "op")
        self.pm_base_combo.addItem("AC Bode Sweep", "ac")
        self.pm_base_combo.addItem("Transient", "tran")
        self.pm_base_combo.addItem("DC Sweep", "dc")
        self.pm_probes_edit = QLineEdit("V(out)", tab)
        self.pm_ac_fstart_spin = QDoubleSpinBox(tab)
        self.pm_ac_fstart_spin.setRange(0.01, 1e9)
        self.pm_ac_fstart_spin.setValue(10.0)
        self.pm_ac_fstop_spin = QDoubleSpinBox(tab)
        self.pm_ac_fstop_spin.setRange(1.0, 1e9)
        self.pm_ac_fstop_spin.setValue(100000.0)
        self.pm_tran_dur_ms_spin = QDoubleSpinBox(tab)
        self.pm_tran_dur_ms_spin.setRange(0.01, 1e5)
        self.pm_tran_dur_ms_spin.setValue(2.0)
        self.pm_tran_dur_ms_spin.setSuffix(" ms")

        self.pm_comp_combo.currentIndexChanged.connect(self._on_pm_component_changed)

        form.addRow("Component:", self.pm_comp_combo)
        form.addRow("Parameter:", self.pm_param_combo)
        form.addRow("Sweep Scale:", self.pm_scale_combo)
        form.addRow("Start Value:", self.pm_start_spin)
        form.addRow("Stop Value:", self.pm_stop_spin)
        form.addRow("# Points:", self.pm_points_spin)
        form.addRow("Value List:", self.pm_list_edit)
        form.addRow("Base Analysis:", self.pm_base_combo)
        form.addRow("Probes:", self.pm_probes_edit)
        form.addRow("AC f_start (Hz):", self.pm_ac_fstart_spin)
        form.addRow("AC f_stop (Hz):", self.pm_ac_fstop_spin)
        form.addRow("Transient Dur.:", self.pm_tran_dur_ms_spin)
        self.tabs.addTab(tab, "Parameter Sweep")

    def _build_temp_tab(self) -> None:
        tab = QWidget(self.tabs)
        form = QFormLayout(tab)
        self.tm_start_spin = QDoubleSpinBox(tab)
        self.tm_start_spin.setRange(-200.0, 400.0)
        self.tm_start_spin.setValue(-40.0)
        self.tm_start_spin.setSuffix(" C")
        self.tm_stop_spin = QDoubleSpinBox(tab)
        self.tm_stop_spin.setRange(-200.0, 400.0)
        self.tm_stop_spin.setValue(125.0)
        self.tm_stop_spin.setSuffix(" C")
        self.tm_step_spin = QDoubleSpinBox(tab)
        self.tm_step_spin.setRange(0.5, 200.0)
        self.tm_step_spin.setValue(15.0)
        self.tm_step_spin.setSuffix(" C")
        self.tm_base_combo = QComboBox(tab)
        self.tm_base_combo.addItem("DC Operating Point (OP)", "op")
        self.tm_base_combo.addItem("Transient", "tran")
        self.tm_base_combo.addItem("AC Sweep", "ac")
        self.tm_probes_edit = QLineEdit("V(out)", tab)
        self.tm_tran_dur_ms_spin = QDoubleSpinBox(tab)
        self.tm_tran_dur_ms_spin.setRange(0.01, 1e5)
        self.tm_tran_dur_ms_spin.setValue(2.0)
        self.tm_tran_dur_ms_spin.setSuffix(" ms")

        form.addRow("Start Temp:", self.tm_start_spin)
        form.addRow("Stop Temp:", self.tm_stop_spin)
        form.addRow("Temp Step:", self.tm_step_spin)
        form.addRow("Base Analysis:", self.tm_base_combo)
        form.addRow("Probes:", self.tm_probes_edit)
        form.addRow("Transient Dur.:", self.tm_tran_dur_ms_spin)
        self.tabs.addTab(tab, "Temperature Sweep")

    def _build_fourier_tab(self) -> None:
        tab = QWidget(self.tabs)
        form = QFormLayout(tab)
        self.ft_probe_combo = QComboBox(tab)
        self.ft_probe_combo.setEditable(True)
        self.ft_fund_spin = QDoubleSpinBox(tab)
        self.ft_fund_spin.setRange(0.1, 1e8)
        self.ft_fund_spin.setDecimals(2)
        self.ft_fund_spin.setValue(1000.0)
        self.ft_fund_spin.setSuffix(" Hz")
        self.ft_harm_spin = QSpinBox(tab)
        self.ft_harm_spin.setRange(2, 64)
        self.ft_harm_spin.setValue(10)
        self.ft_cycles_spin = QSpinBox(tab)
        self.ft_cycles_spin.setRange(4, 128)
        self.ft_cycles_spin.setValue(8)
        self.ft_db_check = QCheckBox("Display Spectrum in dBV", tab)

        form.addRow("Output Probe:", self.ft_probe_combo)
        form.addRow("Fundamental f0:", self.ft_fund_spin)
        form.addRow("Harmonics:", self.ft_harm_spin)
        form.addRow("Cycles Simulated:", self.ft_cycles_spin)
        form.addRow(self.ft_db_check)
        self.tabs.addTab(tab, "Fourier / THD")

    def _build_mc_tab(self) -> None:
        tab = QWidget(self.tabs)
        form = QFormLayout(tab)
        self.mc_runs_spin = QSpinBox(tab)
        self.mc_runs_spin.setRange(2, 500)
        self.mc_runs_spin.setValue(30)
        self.mc_rtol_spin = QDoubleSpinBox(tab)
        self.mc_rtol_spin.setRange(0.0, 95.0)
        self.mc_rtol_spin.setValue(5.0)
        self.mc_rtol_spin.setSuffix(" %")
        self.mc_ctol_spin = QDoubleSpinBox(tab)
        self.mc_ctol_spin.setRange(0.0, 95.0)
        self.mc_ctol_spin.setValue(10.0)
        self.mc_ctol_spin.setSuffix(" %")
        self.mc_ltol_spin = QDoubleSpinBox(tab)
        self.mc_ltol_spin.setRange(0.0, 95.0)
        self.mc_ltol_spin.setValue(10.0)
        self.mc_ltol_spin.setSuffix(" %")
        self.mc_dist_combo = QComboBox(tab)
        self.mc_dist_combo.addItem("Gaussian (3-sigma)", "gaussian")
        self.mc_dist_combo.addItem("Uniform", "uniform")
        self.mc_base_combo = QComboBox(tab)
        self.mc_base_combo.addItem("AC Bode Sweep", "ac")
        self.mc_base_combo.addItem("DC Operating Point (OP)", "op")
        self.mc_base_combo.addItem("Transient", "tran")
        self.mc_probes_edit = QLineEdit("V(out)", tab)
        self.mc_seed_spin = QSpinBox(tab)
        self.mc_seed_spin.setRange(0, 9999999)
        self.mc_seed_spin.setValue(42)

        form.addRow("Number of Runs:", self.mc_runs_spin)
        form.addRow("Resistor Tolerance:", self.mc_rtol_spin)
        form.addRow("Capacitor Tolerance:", self.mc_ctol_spin)
        form.addRow("Inductor Tolerance:", self.mc_ltol_spin)
        form.addRow("Distribution:", self.mc_dist_combo)
        form.addRow("Base Analysis:", self.mc_base_combo)
        form.addRow("Probe:", self.mc_probes_edit)
        form.addRow("Random Seed:", self.mc_seed_spin)
        self.tabs.addTab(tab, "Monte Carlo")

    def _build_noise_tab(self) -> None:
        tab = QWidget(self.tabs)
        form = QFormLayout(tab)
        self.ns_out_combo = QComboBox(tab)
        self.ns_out_combo.setEditable(True)
        self.ns_src_combo = QComboBox(tab)
        self.ns_src_combo.setEditable(True)
        self.ns_fstart_spin = QDoubleSpinBox(tab)
        self.ns_fstart_spin.setRange(0.01, 1e8)
        self.ns_fstart_spin.setDecimals(2)
        self.ns_fstart_spin.setValue(1.0)
        self.ns_fstart_spin.setSuffix(" Hz")
        self.ns_fstop_spin = QDoubleSpinBox(tab)
        self.ns_fstop_spin.setRange(1.0, 1e9)
        self.ns_fstop_spin.setDecimals(1)
        self.ns_fstop_spin.setValue(100000.0)
        self.ns_fstop_spin.setSuffix(" Hz")
        self.ns_ppd_spin = QSpinBox(tab)
        self.ns_ppd_spin.setRange(5, 200)
        self.ns_ppd_spin.setValue(25)

        form.addRow("Output Node:", self.ns_out_combo)
        form.addRow("Input Reference Source:", self.ns_src_combo)
        form.addRow("f_start:", self.ns_fstart_spin)
        form.addRow("f_stop:", self.ns_fstop_spin)
        form.addRow("Points / Decade:", self.ns_ppd_spin)
        self.tabs.addTab(tab, "Noise")

    # ------------------------------------------------------------------
    # Schematic Auto-Population & Session Memory
    # ------------------------------------------------------------------

    def set_theme(self, theme: ThemeMode | str) -> None:
        self._theme_mode = resolve_theme_mode(theme)

    def open_tab(self, tab_key: str) -> None:
        if tab_key in TAB_KEYS:
            self.tabs.setCurrentIndex(TAB_KEYS.index(tab_key))

    def refresh_from_provider(self) -> None:
        if self._circuit_provider is None:
            return
        try:
            circ = self._circuit_provider()
        except Exception:
            return
        self.populate_from_circuit(circ)

    def populate_from_circuit(self, circuit: Circuit) -> None:
        """Inspect schematic sources, non-ground nodes, and sweepable parts."""
        flat = _prepare_flat_components(circuit)
        sources: list[str] = []
        node_names: list[str] = []
        seen_nodes: set[str] = set()
        gnd_nodes: set[str] = {
            c.node
            for c in flat
            if isinstance(c, Ground) or (isinstance(c, NetLabel) and c.is_ground_label)
        }
        gnd_nodes.add("0")

        self._comp_params_map.clear()
        default_freq: float | None = None

        for comp in flat:
            if isinstance(comp, (DCVoltageSource, DCCurrentSource, ACVoltageSource)):
                sources.append(comp.name)
            if default_freq is None and isinstance(comp, (ACVoltageSource, FunctionGenerator)):
                f_val = float(getattr(comp, "frequency", 0.0) or 0.0)
                if f_val > 0.0:
                    default_freq = f_val

            for nd in comp.nodes:
                if nd not in gnd_nodes and nd not in seen_nodes:
                    seen_nodes.add(nd)
                    node_names.append(nd)

            if not isinstance(comp, (Ground, NetLabel)):
                try:
                    ed = comp.get_editable_parameters()
                except Exception:
                    ed = ()
                p_list: list[tuple[str, str, float]] = []
                for p in ed:
                    val = getattr(comp, p.key, None)
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        p_list.append((p.key, p.label, float(val)))
                if p_list:
                    self._comp_params_map[comp.name] = p_list

        def _set_combo(cmb: QComboBox, items: list[str]) -> None:
            prev = cmb.currentText().strip()
            blocked = cmb.blockSignals(True)
            try:
                cmb.clear()
                for it in items:
                    cmb.addItem(it)
                if prev and prev in items:
                    cmb.setCurrentText(prev)
                elif items:
                    cmb.setCurrentIndex(0)
            finally:
                cmb.blockSignals(blocked)

        _set_combo(self.dc_source_combo, sources)
        _set_combo(self.dc_sec_source_combo, sources[1:] if len(sources) > 1 else sources)
        _set_combo(self.ns_src_combo, sources)
        _set_combo(self.ns_out_combo, node_names)

        v_probes = [f"V({n})" for n in node_names]
        _set_combo(self.ft_probe_combo, v_probes)

        preferred_probe = v_probes[-1] if v_probes else "V(out)"
        if "V(out)" in v_probes:
            preferred_probe = "V(out)"
        if node_names and "out" in node_names:
            self.ns_out_combo.setCurrentText("out")

        if self.dc_probes_edit.text().strip() in ("", "V(out)") and preferred_probe:
            self.dc_probes_edit.setText(preferred_probe)
        if self.pm_probes_edit.text().strip() in ("", "V(out)") and preferred_probe:
            self.pm_probes_edit.setText(preferred_probe)
        if self.tm_probes_edit.text().strip() in ("", "V(out)") and preferred_probe:
            self.tm_probes_edit.setText(preferred_probe)
        if self.mc_probes_edit.text().strip() in ("", "V(out)") and preferred_probe:
            self.mc_probes_edit.setText(preferred_probe)

        if default_freq is not None:
            self.ft_fund_spin.setValue(default_freq)

        comp_names = list(self._comp_params_map.keys())
        _set_combo(self.pm_comp_combo, comp_names)
        self._on_pm_component_changed()

    def _on_pm_component_changed(self) -> None:
        cname = self.pm_comp_combo.currentText().strip()
        params = self._comp_params_map.get(cname, [])
        self.pm_param_combo.clear()
        for key, label, val in params:
            self.pm_param_combo.addItem(f"{label} ({key})", (key, val))
        if params:
            _, _, v0 = params[0]
            if v0 > 0.0:
                self.pm_start_spin.setValue(max(1e-12, 0.2 * v0))
                self.pm_stop_spin.setValue(max(1e-12, 2.0 * v0))

    def _on_pm_scale_changed(self) -> None:
        is_list = self.pm_scale_combo.currentData() == "list"
        self.pm_list_edit.setEnabled(is_list)
        self.pm_start_spin.setEnabled(not is_list)
        self.pm_stop_spin.setEnabled(not is_list)
        self.pm_points_spin.setEnabled(not is_list)

    def _save_session_defaults(self, key: str) -> None:
        if key == "dc_sweep":
            self._SESSION_STATE[key] = {
                "start": self.dc_start_spin.value(),
                "stop": self.dc_stop_spin.value(),
                "step": self.dc_step_spin.value(),
                "probes": self.dc_probes_edit.text(),
            }
        elif key == "temp_sweep":
            self._SESSION_STATE[key] = {
                "start": self.tm_start_spin.value(),
                "stop": self.tm_stop_spin.value(),
                "step": self.tm_step_spin.value(),
            }
        elif key == "fourier":
            self._SESSION_STATE[key] = {
                "harmonics": self.ft_harm_spin.value(),
                "cycles": self.ft_cycles_spin.value(),
                "db": self.ft_db_check.isChecked(),
            }
        elif key == "monte_carlo":
            self._SESSION_STATE[key] = {
                "runs": self.mc_runs_spin.value(),
                "rtol": self.mc_rtol_spin.value(),
                "ctol": self.mc_ctol_spin.value(),
                "ltol": self.mc_ltol_spin.value(),
                "seed": self.mc_seed_spin.value(),
            }
        elif key == "noise":
            self._SESSION_STATE[key] = {
                "fstart": self.ns_fstart_spin.value(),
                "fstop": self.ns_fstop_spin.value(),
                "ppd": self.ns_ppd_spin.value(),
            }

    def _restore_session_defaults(self) -> None:
        dc = self._SESSION_STATE.get("dc_sweep")
        if dc:
            self.dc_start_spin.setValue(dc["start"])
            self.dc_stop_spin.setValue(dc["stop"])
            self.dc_step_spin.setValue(dc["step"])
        tm = self._SESSION_STATE.get("temp_sweep")
        if tm:
            self.tm_start_spin.setValue(tm["start"])
            self.tm_stop_spin.setValue(tm["stop"])
            self.tm_step_spin.setValue(tm["step"])
        ft = self._SESSION_STATE.get("fourier")
        if ft:
            self.ft_harm_spin.setValue(ft["harmonics"])
            self.ft_cycles_spin.setValue(ft["cycles"])
            self.ft_db_check.setChecked(ft["db"])
        mc = self._SESSION_STATE.get("monte_carlo")
        if mc:
            self.mc_runs_spin.setValue(mc["runs"])
            self.mc_rtol_spin.setValue(mc["rtol"])
            self.mc_ctol_spin.setValue(mc["ctol"])
            self.mc_ltol_spin.setValue(mc["ltol"])
            self.mc_seed_spin.setValue(mc["seed"])
        ns = self._SESSION_STATE.get("noise")
        if ns:
            self.ns_fstart_spin.setValue(ns["fstart"])
            self.ns_fstop_spin.setValue(ns["fstop"])
            self.ns_ppd_spin.setValue(ns["ppd"])

    # ------------------------------------------------------------------
    # Request Builder & Background Execution
    # ------------------------------------------------------------------

    def build_current_request(self) -> tuple[str, Any]:
        idx = self.tabs.currentIndex()
        key = TAB_KEYS[idx] if 0 <= idx < len(TAB_KEYS) else "dc_sweep"
        if key == "dc_sweep":
            sec_on = self.dc_sec_enable.isChecked()
            cfg = DCSweepConfig(
                source_name=self.dc_source_combo.currentText().strip(),
                start=float(self.dc_start_spin.value()),
                stop=float(self.dc_stop_spin.value()),
                step=float(self.dc_step_spin.value()),
                probes=_parse_probe_list(self.dc_probes_edit.text()),
                secondary_source=self.dc_sec_source_combo.currentText().strip() if sec_on else None,
                secondary_start=float(self.dc_sec_start_spin.value()) if sec_on else None,
                secondary_stop=float(self.dc_sec_stop_spin.value()) if sec_on else None,
                secondary_step=float(self.dc_sec_step_spin.value()) if sec_on else None,
            )
            return key, cfg

        if key == "param_sweep":
            data = self.pm_param_combo.currentData()
            param_key = data[0] if isinstance(data, tuple) else self.pm_param_combo.currentText().strip()
            scale = str(self.pm_scale_combo.currentData() or "linear")
            vals = _parse_float_list(self.pm_list_edit.text()) if scale == "list" else ()
            cfg = ParameterSweepConfig(
                component_name=self.pm_comp_combo.currentText().strip(),
                parameter=str(param_key),
                scale=scale,
                start=float(self.pm_start_spin.value()),
                stop=float(self.pm_stop_spin.value()),
                num_points=int(self.pm_points_spin.value()),
                values=vals,
                base_analysis=str(self.pm_base_combo.currentData() or "op"),
                probes=_parse_probe_list(self.pm_probes_edit.text()),
                ac_f_start=float(self.pm_ac_fstart_spin.value()),
                ac_f_stop=float(self.pm_ac_fstop_spin.value()),
                tran_duration=float(self.pm_tran_dur_ms_spin.value()) * 1e-3,
                tran_dt=max(1e-7, float(self.pm_tran_dur_ms_spin.value()) * 1e-3 / 250.0),
                dc_source_name=self.dc_source_combo.currentText().strip(),
                dc_start=float(self.dc_start_spin.value()),
                dc_stop=float(self.dc_stop_spin.value()),
                dc_step=float(self.dc_step_spin.value()),
            )
            return key, cfg

        if key == "temp_sweep":
            dur_s = float(self.tm_tran_dur_ms_spin.value()) * 1e-3
            cfg = TemperatureSweepConfig(
                temp_start_c=float(self.tm_start_spin.value()),
                temp_stop_c=float(self.tm_stop_spin.value()),
                temp_step_c=float(self.tm_step_spin.value()),
                base_analysis=str(self.tm_base_combo.currentData() or "op"),
                probes=_parse_probe_list(self.tm_probes_edit.text()),
                tran_duration=dur_s,
                tran_dt=max(1e-7, dur_s / 250.0),
            )
            return key, cfg

        if key == "fourier":
            cfg = FourierConfig(
                probe=self.ft_probe_combo.currentText().strip() or "V(out)",
                fundamental_hz=float(self.ft_fund_spin.value()),
                num_harmonics=int(self.ft_harm_spin.value()),
                cycles_to_simulate=int(self.ft_cycles_spin.value()),
                y_db=bool(self.ft_db_check.isChecked()),
            )
            return key, cfg

        if key == "monte_carlo":
            cfg = MonteCarloConfig(
                num_runs=int(self.mc_runs_spin.value()),
                resistor_tol_pct=float(self.mc_rtol_spin.value()),
                capacitor_tol_pct=float(self.mc_ctol_spin.value()),
                inductor_tol_pct=float(self.mc_ltol_spin.value()),
                distribution=str(self.mc_dist_combo.currentData() or "gaussian"),
                base_analysis=str(self.mc_base_combo.currentData() or "ac"),
                probes=_parse_probe_list(self.mc_probes_edit.text()),
                seed=int(self.mc_seed_spin.value()),
            )
            return key, cfg

        # key == "noise"
        cfg = NoiseConfig(
            output_node=self.ns_out_combo.currentText().strip() or "out",
            source_name=self.ns_src_combo.currentText().strip(),
            f_start_hz=float(self.ns_fstart_spin.value()),
            f_stop_hz=float(self.ns_fstop_spin.value()),
            points_per_decade=int(self.ns_ppd_spin.value()),
        )
        return key, cfg

    def run_current_tab(self, circuit_override: Circuit | None = None) -> AnalysisWorker | None:
        if self._worker is not None and self._worker.isRunning():
            return self._worker

        if self._before_run_hook is not None:
            try:
                self._before_run_hook()
            except Exception:
                pass

        if circuit_override is not None:
            circ = circuit_override
        elif self._circuit_provider is not None:
            circ = self._circuit_provider()
        else:
            self.status_label.setText("No circuit available.")
            return None

        key, cfg = self.build_current_request()
        self._save_session_defaults(key)
        self.progress_bar.setRange(0, 0)
        self.status_label.setText(f"Running {key} on ngspice...")
        self.btn_run.setEnabled(False)
        self.btn_cancel.setEnabled(True)

        worker = AnalysisWorker(circ, key, cfg, parent=self)
        self._worker = worker
        worker.progress.connect(self._on_worker_progress)
        worker.finished_result.connect(self._on_worker_finished)
        worker.failed.connect(self._on_worker_failed)
        worker.cancelled.connect(self._on_worker_cancelled)
        worker.finished.connect(worker.deleteLater)
        worker.start()
        return worker

    def cancel_running(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self.status_label.setText("Cancelling analysis...")
            self.btn_cancel.setEnabled(False)

    def _on_worker_progress(self, step: int, total: int, msg: str) -> None:
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(min(step, total))
        self.status_label.setText(msg)

    def _on_worker_finished(self, result: object) -> None:
        self._worker = None
        self.btn_run.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        if isinstance(result, AnalysisResult):
            self.status_label.setText(f"Complete: {result.title}")
            self.analysis_ready.emit(result)

    def _on_worker_failed(self, msg: str, diagnostics: list) -> None:
        self._worker = None
        self.btn_run.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setText(f"Failed: {msg}")
        if diagnostics:
            self.diagnostics_ready.emit(diagnostics)

    def _on_worker_cancelled(self) -> None:
        self._worker = None
        self.btn_run.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setText("Analysis cancelled.")

    def closeEvent(self, event) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(1500)
        super().closeEvent(event)
