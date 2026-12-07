"""Double-click Quick Value Editing Dialog built from `ComponentParameter` metadata."""

from __future__ import annotations

from typing import Callable
import math

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from circuitsim.components.base import (
    Component,
    ComponentParameter,
    coerce_component_parameter_value,
)
from circuitsim.components.capacitor import Capacitor
from circuitsim.components.center_tap_transformer import CenterTapTransformer
from circuitsim.components.inductor import Inductor
from circuitsim.components.led import LED, LED_COLOUR_PRESETS
from circuitsim.components.lightbulb import Lightbulb
from circuitsim.components.logic_gate import LOGIC_FAMILY_PRESETS, LogicGate
from circuitsim.components.meters import Ammeter, Voltmeter
from circuitsim.components.net_label import NET_LABEL_PRESETS, NetLabel, normalize_net_label_name
from circuitsim.components.part_database import (
    PartDatabase,
    PartRecord,
    get_default_part_database,
)
from circuitsim.components.part_presets import find_part_preset, get_presets_for_type
from circuitsim.components.power import Transformer
from circuitsim.components.push_button import PushButton
from circuitsim.components.resistor import Resistor
from circuitsim.components.sources import ACVoltageSource, DCVoltageSource
from circuitsim.components.spdt_switch import SPDTSwitch
from circuitsim.components.switch import Switch
from circuitsim.dialogs.value_parser import (
    analyze_engineering_input,
    format_engineering_value,
    parse_engineering_value,
)
from circuitsim.engine.tolerance import snap_to_e_series


def compute_inductor_reactance(l_h: float, f_hz: float) -> float:
    """Return inductive reactance `X_L = 2 * pi * f * L` in Ohms."""
    if not (math.isfinite(l_h) and math.isfinite(f_hz)) or l_h < 0.0 or f_hz < 0.0:
        raise ValueError("Inductance and frequency must be non-negative finite values.")
    return 2.0 * math.pi * float(f_hz) * float(l_h)


def compute_inductor_tau(l_h: float, r_total_ohm: float) -> float:
    """Return RL time constant `tau = L / R_total` in seconds."""
    if not (math.isfinite(l_h) and math.isfinite(r_total_ohm)) or l_h < 0.0 or r_total_ohm <= 0.0:
        raise ValueError("Inductance must be >= 0 and total resistance must be > 0 Ohm.")
    return float(l_h) / float(r_total_ohm)


def compute_inductance_from_reactance(xl_ohm: float, f_hz: float) -> float:
    """Reverse-calculate inductance `L = X_L / (2 * pi * f)` in Henries."""
    if not (math.isfinite(xl_ohm) and math.isfinite(f_hz)) or xl_ohm <= 0.0 or f_hz <= 0.0:
        raise ValueError("Target reactance X_L and frequency f must be > 0.")
    return float(xl_ohm) / (2.0 * math.pi * float(f_hz))


_PART_DB_SUPPORTED_TYPES: tuple[str, ...] = (
    "diode",
    "zener_diode",
    "led",
    "npn_bjt",
    "pnp_bjt",
    "nmos",
    "pmos",
    "opamp",
    "comparator",
)


class QuickValueDialog(QDialog):
    """Compact parameter editor opened when double-clicking a schematic component.

    Features:
        - Dynamically builds input rows from `component.get_editable_parameters()`
          so Milestone 3 can extend it into the full multi-tab properties dialog.
        - Validates all inputs using `parse_engineering_value` (case-sensitive
          engineering notation: `m` = milli, `M`/`meg` = mega, `u`/`µ` = micro).
        - Displays a readable inline error message when an entry is invalid
          without closing or crashing.
        - Supports live application (`Apply` or `OK`) while the simulation runs.
    """

    def __init__(
        self,
        component: Component,
        *,
        on_apply: Callable[[dict[str, float], bool], None] | None = None,
        scene: object | None = None,
        part_database: object | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.component: Component = component
        self._on_apply = on_apply
        self._scene = scene
        if isinstance(part_database, PartDatabase):
            self._part_database: PartDatabase = part_database
        elif scene is not None and isinstance(getattr(scene, "part_database", None), PartDatabase):
            self._part_database = getattr(scene, "part_database")
        else:
            self._part_database = get_default_part_database()
        self._param_specs: tuple[ComponentParameter, ...] = (
            component.get_editable_parameters()
        )
        self.inputs: dict[str, QLineEdit] = {}
        self.preview_labels: dict[str, QLabel] = {}
        self.snap_buttons: dict[str, QPushButton] = {}
        self.applied_values: dict[str, float] = {}

        if isinstance(component, NetLabel):
            self.setWindowTitle(f"Net Label Properties — {component.name}")
        else:
            self.setWindowTitle(f"Edit {component.name} ({component.component_type})")
        self.setMinimumWidth(380)

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(14, 14, 14, 14)
        root_layout.setSpacing(10)

        header_text = (
            f"<b>{component.name}</b> — Enter a virtual net name (case-insensitive) or choose a preset:"
            if isinstance(component, NetLabel)
            else (
                f"<b>{component.name}</b> — Enter values using engineering prefixes "
                "(`p`, `n`, `u`, `m`, `k`/`K`, `M`/`meg`, `G`):"
            )
        )
        header = QLabel(header_text)
        header.setWordWrap(True)
        root_layout.addWidget(header)

        self.live_edit_note_label = QLabel(
            "Changes apply immediately while the simulation is running."
        )
        self.live_edit_note_label.setWordWrap(True)
        self.live_edit_note_label.setStyleSheet(
            "color: #58A6FF; font-size: 11px; font-style: italic;"
        )
        root_layout.addWidget(self.live_edit_note_label)

        self._updating_color: bool = False
        self._updating_vf: bool = False
        self._updating_meter: bool = False
        self._updating_gate_family: bool = False
        self._updating_gate_thresholds: bool = False
        self.led_color_combo: QComboBox | None = None
        self.led_datasheet_lbl: QLabel | None = None
        self.led_datasheet_hint_lbl: QLabel | None = None
        self.led_burnout_cb: QCheckBox | None = None
        self.led_burnout_current_edit: QLineEdit | None = None
        self.meter_preset_combo: QComboBox | None = None
        self.meter_loading_notice_label: QLabel | None = None
        self.meter_ideal_hint_lbl: QLabel | None = None
        self.transformer_ideal_cb: QCheckBox | None = None
        self.ct_transformer_ideal_cb: QCheckBox | None = None
        self.push_button_contact_combo: QComboBox | None = None
        self.push_button_pressed_cb: QCheckBox | None = None
        self.spdt_position_combo: QComboBox | None = None
        self.net_label_name_edit: QLineEdit | None = None
        self.net_label_preset_buttons: dict[str, QPushButton] = {}
        self.net_label_peer_count_label: QLabel | None = None
        self.net_label_explanation_label: QLabel | None = None
        self.part_preset_combo: QComboBox | None = None
        self.btn_browse_part_db: QPushButton | None = None
        self._selected_part_preset_number: str | None = None
        self._selected_part_record: PartRecord | None = None
        self._updating_part_preset: bool = False
        self.gate_family_combo: QComboBox | None = None
        self.gate_initial_combo: QComboBox | None = None
        self.gate_family_hint_lbl: QLabel | None = None
        self.source_mode_tabs: QTabWidget | None = None
        self.source_dc_voltage_edit: QLineEdit | None = None
        self.source_dc_r_internal_edit: QLineEdit | None = None
        self.source_ac_amp_edit: QLineEdit | None = None
        self.source_ac_freq_edit: QLineEdit | None = None
        self.source_ac_offset_edit: QLineEdit | None = None
        self.source_ac_phase_edit: QLineEdit | None = None
        self.source_pulse_v1_edit: QLineEdit | None = None
        self.source_pulse_v2_edit: QLineEdit | None = None
        self.source_pulse_freq_edit: QLineEdit | None = None
        self.source_pulse_duty_edit: QLineEdit | None = None
        self.spice_preview_edit: QLineEdit | None = None
        self.max_power_edit: QLineEdit | None = None
        self.max_voltage_edit: QLineEdit | None = None
        self.max_current_edit: QLineEdit | None = None
        self.warning_label: QLabel | None = None
        self.tab_widget = QTabWidget(self)
        self.tab_widget.setObjectName("component_dialog_tabs")

        params_tab = QWidget(self.tab_widget)
        params_tab_layout = QVBoxLayout(params_tab)
        params_tab_layout.setContentsMargins(6, 6, 6, 6)
        params_tab_layout.setSpacing(6)

        self.live_vip_label = QLabel("", params_tab)
        self.live_vip_label.setObjectName("live_vip_label")
        self.live_vip_label.setStyleSheet(
            "background: rgba(88, 166, 255, 0.12); border: 1px solid rgba(88, 166, 255, 0.35); "
            "border-radius: 4px; padding: 4px 8px; font-weight: 600; font-size: 11px;"
        )
        params_tab_layout.addWidget(self.live_vip_label)
        self.refresh_live_vip_label()

        form = QFormLayout()
        form.setSpacing(8)

        part_presets = get_presets_for_type(component.component_type)
        has_part_db = component.component_type in _PART_DB_SUPPORTED_TYPES
        if part_presets or has_part_db:
            lib_row_widget = QWidget(self)
            lib_row_layout = QHBoxLayout(lib_row_widget)
            lib_row_layout.setContentsMargins(0, 0, 0, 0)
            lib_row_layout.setSpacing(6)
            if part_presets:
                self.part_preset_combo = QComboBox(lib_row_widget)
                self.part_preset_combo.setObjectName("part_preset_combo")
                self.part_preset_combo.addItem("Custom / Manual", None)
                existing_model = str(getattr(component, "model_name", "") or "").strip()
                selected_idx = 0
                for idx, preset in enumerate(part_presets, start=1):
                    self.part_preset_combo.addItem(
                        f"{preset.part_number} — {preset.description}",
                        preset.part_number,
                    )
                    alias = str(preset.extra_attrs.get("model_name", "") or "").strip()
                    if existing_model and existing_model in (preset.part_number, alias):
                        selected_idx = idx
                        self._selected_part_preset_number = alias or preset.part_number
                self.part_preset_combo.setCurrentIndex(selected_idx)
                self.part_preset_combo.currentIndexChanged.connect(
                    self._on_part_preset_changed
                )
                lib_row_layout.addWidget(self.part_preset_combo, 1)
            if has_part_db:
                self.btn_browse_part_db = QPushButton("Browse Part Database...", lib_row_widget)
                self.btn_browse_part_db.setObjectName("btn_browse_part_db")
                self.btn_browse_part_db.clicked.connect(self._on_browse_part_db)
                lib_row_layout.addWidget(self.btn_browse_part_db)
            form.addRow("Part Library:", lib_row_widget)

        if isinstance(component, (Voltmeter, Ammeter)):
            self.meter_preset_combo = QComboBox(self)
            self.meter_preset_combo.setObjectName("meter_preset_combo")
            if isinstance(component, Voltmeter):
                self.meter_preset_combo.addItem("Ideal", "ideal")
                self.meter_preset_combo.addItem("10 Mohm (typical multimeter)", "10M")
                self.meter_preset_combo.addItem("1 Mohm", "1M")
                self.meter_preset_combo.addItem("Custom", "custom")
                if component.is_ideal:
                    self.meter_preset_combo.setCurrentText("Ideal")
                elif math.isclose(component.r_internal, 10e6, rel_tol=1e-3):
                    self.meter_preset_combo.setCurrentText("10 Mohm (typical multimeter)")
                elif math.isclose(component.r_internal, 1e6, rel_tol=1e-3):
                    self.meter_preset_combo.setCurrentText("1 Mohm")
                else:
                    self.meter_preset_combo.setCurrentText("Custom")
            else:
                self.meter_preset_combo.addItem("Ideal (0 V branch)", "ideal")
                self.meter_preset_combo.addItem("1 mohm", "1m")
                self.meter_preset_combo.addItem("Custom", "custom")
                if component.is_ideal:
                    self.meter_preset_combo.setCurrentText("Ideal (0 V branch)")
                elif math.isclose(component.r_internal, 1e-3, rel_tol=1e-3):
                    self.meter_preset_combo.setCurrentText("1 mohm")
                else:
                    self.meter_preset_combo.setCurrentText("Custom")

            self.meter_preset_combo.currentTextChanged.connect(self._on_meter_preset_changed)

            self.meter_mode_combo = QComboBox(self)
            self.meter_mode_combo.setObjectName("meter_mode_combo")
            self.meter_mode_combo.addItem("DC (Instantaneous)", "DC")
            self.meter_mode_combo.addItem("AC RMS", "AC_RMS")
            mm_idx = self.meter_mode_combo.findData(getattr(component, "measurement_mode", "DC"))
            self.meter_mode_combo.setCurrentIndex(mm_idx if mm_idx >= 0 else 0)
            form.addRow("Measurement Mode:", self.meter_mode_combo)

        if isinstance(component, LED):
            self.led_color_combo = QComboBox(self)
            self.led_color_combo.setObjectName("led_color_combo")
            for cname, cinfo in LED_COLOUR_PRESETS.items():
                pix = QPixmap(16, 16)
                pix.fill(QColor(str(cinfo["hex"])))
                self.led_color_combo.addItem(QIcon(pix), cname)

            self.led_color_combo.setCurrentText(component.color_name)
            self.led_color_combo.currentTextChanged.connect(self._on_led_color_changed)
            form.addRow("Colour:", self.led_color_combo)

        if isinstance(component, LogicGate):
            self.gate_family_combo = QComboBox(self)
            self.gate_family_combo.setObjectName("gate_family_combo")
            for label, key in (
                ("5V CMOS", "5V_CMOS"),
                ("5V TTL", "5V_TTL"),
                ("3.3V LVCMOS", "3V3_LVCMOS"),
                ("Custom", "Custom"),
            ):
                self.gate_family_combo.addItem(label, key)
            fam_idx = self.gate_family_combo.findData(component.family)
            if fam_idx >= 0:
                self.gate_family_combo.setCurrentIndex(fam_idx)
            self.gate_family_combo.currentIndexChanged.connect(
                self._on_gate_family_changed
            )

            fam_box = QWidget(self)
            fam_vbox = QVBoxLayout(fam_box)
            fam_vbox.setContentsMargins(0, 0, 0, 0)
            fam_vbox.setSpacing(2)
            fam_vbox.addWidget(self.gate_family_combo)

            self.gate_family_hint_lbl = QLabel(
                self._format_gate_family_hint(component.family), self
            )
            self.gate_family_hint_lbl.setObjectName("gate_family_hint_lbl")
            self.gate_family_hint_lbl.setWordWrap(True)
            self.gate_family_hint_lbl.setStyleSheet(
                "color: #58A6FF; font-size: 11px;"
            )
            fam_vbox.addWidget(self.gate_family_hint_lbl)
            form.addRow("Logic Family:", fam_box)

        if isinstance(component, Transformer):
            self.transformer_ideal_cb = QCheckBox(
                "Ideal Transformer (lossless, k=1)", self
            )
            self.transformer_ideal_cb.setObjectName("transformer_ideal_cb")
            self.transformer_ideal_cb.setChecked(bool(component.is_ideal))
            self.transformer_ideal_cb.toggled.connect(
                self._on_transformer_ideal_toggled
            )
            form.addRow("Mode:", self.transformer_ideal_cb)

        if isinstance(component, CenterTapTransformer):
            self.ct_transformer_ideal_cb = QCheckBox(
                "Ideal Center-Tap Transformer (k=1)", self
            )
            self.ct_transformer_ideal_cb.setObjectName("ct_transformer_ideal_cb")
            self.ct_transformer_ideal_cb.setChecked(bool(component.is_ideal))
            form.addRow("Mode:", self.ct_transformer_ideal_cb)

        if isinstance(component, PushButton):
            self.push_button_contact_combo = QComboBox(self)
            self.push_button_contact_combo.setObjectName("push_button_contact_combo")
            self.push_button_contact_combo.addItem("Normally Open (NO)", "NO")
            self.push_button_contact_combo.addItem("Normally Closed (NC)", "NC")
            cidx = self.push_button_contact_combo.findData(component.contact_type)
            self.push_button_contact_combo.setCurrentIndex(cidx if cidx >= 0 else 0)
            form.addRow("Contact Type:", self.push_button_contact_combo)

            self.push_button_pressed_cb = QCheckBox("Latched / Held Pressed", self)
            self.push_button_pressed_cb.setObjectName("push_button_pressed_cb")
            self.push_button_pressed_cb.setChecked(bool(component.is_pressed))
            form.addRow("Button State:", self.push_button_pressed_cb)

        if isinstance(component, SPDTSwitch):
            self.spdt_position_combo = QComboBox(self)
            self.spdt_position_combo.setObjectName("spdt_position_combo")
            self.spdt_position_combo.addItem("Position A (COM ↔ A)", "A")
            self.spdt_position_combo.addItem("Position B (COM ↔ B)", "B")
            pidx = self.spdt_position_combo.findData(component.position)
            self.spdt_position_combo.setCurrentIndex(pidx if pidx >= 0 else 0)
            form.addRow("Throw Position:", self.spdt_position_combo)

        if isinstance(component, NetLabel):
            nl_container = QWidget(self)
            nl_vbox = QVBoxLayout(nl_container)
            nl_vbox.setContentsMargins(0, 0, 0, 0)
            nl_vbox.setSpacing(6)
            self.net_label_name_edit = QLineEdit(component.net_name, nl_container)
            self.net_label_name_edit.setObjectName("net_label_name_edit")
            self.net_label_name_edit.setPlaceholderText("e.g. VCC, VOUT, CLK, GND...")
            nl_vbox.addWidget(self.net_label_name_edit)

            preset_row = QHBoxLayout()
            preset_row.setContentsMargins(0, 0, 0, 0)
            preset_row.setSpacing(4)
            for preset in NET_LABEL_PRESETS:
                pbtn = QPushButton(preset, nl_container)
                pbtn.setObjectName(f"net_preset_{preset}")
                pbtn.setStyleSheet("padding: 2px 6px; font-size: 10px; font-weight: bold;")
                pbtn.clicked.connect(
                    lambda _chk=False, lbl=preset: self.net_label_name_edit.setText(lbl)  # type: ignore[union-attr]
                )
                self.net_label_preset_buttons[preset] = pbtn
                preset_row.addWidget(pbtn)
            nl_vbox.addLayout(preset_row)

            self.net_label_peer_count_label = QLabel("", nl_container)
            self.net_label_peer_count_label.setObjectName("net_label_peer_count_label")
            self.net_label_peer_count_label.setStyleSheet(
                "color: #38BDF8; font-size: 11px; font-weight: 600;"
            )
            self.net_label_peer_count_label.setWordWrap(True)
            nl_vbox.addWidget(self.net_label_peer_count_label)

            self.net_label_explanation_label = QLabel(
                "<b>What is a Net Label?</b> A Net Label acts like an invisible wire. "
                "Any Net Labels with the same name (case-insensitive) are electrically "
                "connected together with zero resistance — no physical wire needed.<br>"
                "<i>Tip: Naming a label <b>GND</b> or <b>0</b> connects it directly to Ground.</i>",
                nl_container,
            )
            self.net_label_explanation_label.setObjectName("net_label_explanation_label")
            self.net_label_explanation_label.setWordWrap(True)
            self.net_label_explanation_label.setStyleSheet(
                "background: rgba(56, 189, 248, 0.10); "
                "border: 1px solid rgba(56, 189, 248, 0.35); "
                "border-radius: 5px; padding: 8px; font-size: 11px;"
            )
            nl_vbox.addWidget(self.net_label_explanation_label)
            form.addRow("Net Name:", nl_container)

            self.net_label_name_edit.textChanged.connect(self._update_net_label_peer_counter)
            self.net_label_name_edit.returnPressed.connect(self._on_ok_clicked)
            self._update_net_label_peer_counter(component.net_name)
            self.net_label_name_edit.selectAll()
            self.net_label_name_edit.setFocus()
            QTimer.singleShot(0, self._focus_net_label_input)

        for spec in self._param_specs:
            field_container = QWidget(self)
            field_vbox = QVBoxLayout(field_container)
            field_vbox.setContentsMargins(0, 0, 0, 0)
            field_vbox.setSpacing(2)

            row_widget = QWidget(field_container)
            row_layout = QHBoxLayout(row_widget)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(6)

            line_edit = QLineEdit(component.format_parameter_value(spec.key))
            line_edit.setPlaceholderText(f"e.g. 4.7k, 5,65 G ({spec.unit})")
            self.inputs[spec.key] = line_edit
            row_layout.addWidget(line_edit, stretch=1)

            unit_lbl = QLabel(spec.unit)
            unit_lbl.setMinimumWidth(24)
            row_layout.addWidget(unit_lbl)
            if (isinstance(component, Resistor) and spec.key == "resistance") or (
                isinstance(component, Capacitor) and spec.key == "capacitance"
            ):
                for series_name in ("E12", "E24"):
                    s_btn = QPushButton(f"Snap {series_name}", row_widget)
                    s_btn.setObjectName(f"snap_{series_name.lower()}_{spec.key}")
                    s_btn.setToolTip(f"Round value to nearest standard {series_name} value")
                    s_btn.setStyleSheet("padding: 2px 6px; font-size: 10px;")
                    s_btn.clicked.connect(
                        lambda _chk=False, k=spec.key, s=series_name: self.snap_parameter_to_e_series(k, s)
                    )
                    self.snap_buttons[f"{series_name}_{spec.key}"] = s_btn
                    row_layout.addWidget(s_btn)
            field_vbox.addWidget(row_widget)

            preview_lbl = QLabel("")
            preview_lbl.setStyleSheet("color: #8B949E; font-size: 11px;")
            self.preview_labels[spec.key] = preview_lbl
            field_vbox.addWidget(preview_lbl)

            if isinstance(component, Switch) and spec.key == "v_breakdown":
                arc_hint_lbl = QLabel(
                    "Contact arc is a simplified model: a switch with more "
                    "than this voltage across it can arc. Set to 0 for an ideal contact."
                )
                arc_hint_lbl.setObjectName("switch_arc_hint_label")
                arc_hint_lbl.setWordWrap(True)
                arc_hint_lbl.setStyleSheet(
                    "color: #8B949E; font-size: 11px; font-style: italic;"
                )
                field_vbox.addWidget(arc_hint_lbl)

            if isinstance(component, (Voltmeter, Ammeter)) and spec.key == "r_internal":
                if self.meter_preset_combo is not None:
                    field_vbox.insertWidget(0, self.meter_preset_combo)

                if isinstance(component, Voltmeter):
                    self.meter_ideal_hint_lbl = QLabel(
                        "Reads the voltage between its nets without loading the circuit.", self
                    )
                    self.meter_ideal_hint_lbl.setObjectName("meter_ideal_hint_lbl")
                    self.meter_ideal_hint_lbl.setWordWrap(True)
                    self.meter_ideal_hint_lbl.setStyleSheet("color: #58A6FF; font-size: 11px;")
                    self.meter_ideal_hint_lbl.setVisible(component.is_ideal)
                    field_vbox.addWidget(self.meter_ideal_hint_lbl)

                    if component.loading_error_message:
                        self.meter_loading_notice_label = QLabel(component.loading_error_message, self)
                        self.meter_loading_notice_label.setObjectName("meter_loading_notice_label")
                        self.meter_loading_notice_label.setWordWrap(True)
                        self.meter_loading_notice_label.setStyleSheet(
                            "color: #E3B341; font-size: 11px; font-weight: 500; padding: 4px; "
                            "background: rgba(227, 179, 65, 0.1); border: 1px solid #E3B341; border-radius: 4px;"
                        )
                        field_vbox.addWidget(self.meter_loading_notice_label)
                elif isinstance(component, Ammeter):
                    self.meter_ideal_hint_lbl = QLabel(
                        "0 V branch: keeps parallel and loop diagnostics.", self
                    )
                    self.meter_ideal_hint_lbl.setObjectName("meter_ideal_hint_lbl")
                    self.meter_ideal_hint_lbl.setWordWrap(True)
                    self.meter_ideal_hint_lbl.setStyleSheet("color: #58A6FF; font-size: 11px;")
                    self.meter_ideal_hint_lbl.setVisible(component.is_ideal)
                    field_vbox.addWidget(self.meter_ideal_hint_lbl)

                if component.is_ideal:
                    line_edit.setEnabled(False)
                    line_edit.setText("Ideal")
                    preview_lbl.setText(
                        "Ideal (no loading)" if isinstance(component, Voltmeter) else "Ideal (0 V branch)"
                    )

            if isinstance(component, LED) and spec.key == "forward_voltage":
                cname = component.color_name
                preset = LED_COLOUR_PRESETS.get(cname, LED_COLOUR_PRESETS["Red"])
                vf_val = preset["forward_voltage"]
                vf_text = (
                    f"Forward voltage at 20 mA: {vf_val:.1f} V "
                    f"(datasheet range {preset['datasheet_range']})"
                    if cname != "Custom"
                    else "Forward voltage: user defined (Custom)"
                )
                self.led_datasheet_lbl = QLabel(vf_text, self)
                self.led_datasheet_lbl.setObjectName("led_datasheet_lbl")
                self.led_datasheet_lbl.setWordWrap(True)
                self.led_datasheet_lbl.setStyleSheet("color: #58A6FF; font-size: 11px;")
                field_vbox.addWidget(self.led_datasheet_lbl)

                self.led_datasheet_hint_lbl = QLabel(
                    "typical datasheet values; real LEDs vary by about +-0.3 V", self
                )
                self.led_datasheet_hint_lbl.setObjectName("led_datasheet_hint_lbl")
                self.led_datasheet_hint_lbl.setWordWrap(True)
                self.led_datasheet_hint_lbl.setStyleSheet(
                    "color: #8B949E; font-size: 11px; font-style: italic;"
                )
                field_vbox.addWidget(self.led_datasheet_hint_lbl)

            line_edit.textChanged.connect(
                lambda _text, s=spec: self._on_field_text_changed(s)
            )
            self._update_field_preview(spec)

            if isinstance(component, Voltmeter) and spec.key == "r_internal":
                row_label = "Input resistance:"
            elif isinstance(component, Ammeter) and spec.key == "r_internal":
                row_label = "Series resistance:"
            else:
                row_label = f"{spec.label}:"
            form.addRow(row_label, field_container)

        self.switch_closed_cb: QCheckBox | None = None
        if isinstance(component, Switch):
            self.switch_closed_cb = QCheckBox("Switch Closed (ON)")
            self.switch_closed_cb.setChecked(component.closed)
            form.addRow("State:", self.switch_closed_cb)

        self.bulb_burnout_cb: QCheckBox | None = None
        self.burnout_ratio_edit: QLineEdit | None = None
        self.burnout_time_edit: QLineEdit | None = None
        self.lightbulb_r_hot_label: QLabel | None = None
        if isinstance(component, Lightbulb):
            self.lightbulb_r_hot_label = QLabel("", self)
            self.lightbulb_r_hot_label.setObjectName("lightbulb_r_hot_label")
            self.lightbulb_r_hot_label.setStyleSheet("color: #3FB950; font-weight: 600; font-size: 11px;")
            form.addRow("Hot Resistance (R_hot):", self.lightbulb_r_hot_label)
            self._refresh_lightbulb_r_hot()

            self.bulb_burnout_cb = QCheckBox("Enable burn-out on overload")
            self.bulb_burnout_cb.setObjectName("bulb_burnout_cb")
            self.bulb_burnout_cb.setChecked(component.burnout_enabled)
            form.addRow("Burn-out:", self.bulb_burnout_cb)

            burnout_hint_lbl = QLabel(
                "Simplified burn-out model: if dissipated power exceeds "
                "rated power by this ratio for the specified duration, "
                "the filament burns out and becomes an open circuit."
            )
            burnout_hint_lbl.setObjectName("bulb_burnout_hint_label")
            burnout_hint_lbl.setWordWrap(True)
            burnout_hint_lbl.setStyleSheet(
                "color: #8B949E; font-size: 11px; font-style: italic;"
            )
            form.addRow("", burnout_hint_lbl)

            self.burnout_ratio_edit = QLineEdit(str(component.burnout_power_ratio))
            self.burnout_ratio_edit.setObjectName("burnout_ratio_edit")
            form.addRow("Burn-out Power Ratio:", self.burnout_ratio_edit)

            self.burnout_time_edit = QLineEdit(
                format_engineering_value(component.burnout_time, "s")
            )
            self.burnout_time_edit.setObjectName("burnout_time_edit")
            form.addRow("Burn-out Duration:", self.burnout_time_edit)

        if isinstance(component, LED):
            self.led_burnout_cb = QCheckBox("Enable burn-out on overload")
            self.led_burnout_cb.setObjectName("led_burnout_cb")
            self.led_burnout_cb.setChecked(component.burnout_enabled)
            form.addRow("Burn-out:", self.led_burnout_cb)

            burnout_thresh = format_engineering_value(component.burnout_current, "A")
            self.led_burnout_current_edit = QLineEdit(burnout_thresh)
            self.led_burnout_current_edit.setObjectName("led_burnout_current_edit")
            form.addRow("Burn-out Current Threshold:", self.led_burnout_current_edit)

        if isinstance(component, LogicGate):
            self.gate_initial_combo = QComboBox(self)
            self.gate_initial_combo.setObjectName("gate_initial_combo")
            self.gate_initial_combo.addItem("Low (L)", False)
            self.gate_initial_combo.addItem("High (H)", True)
            init_idx = self.gate_initial_combo.findData(bool(component.initial_state))
            if init_idx >= 0:
                self.gate_initial_combo.setCurrentIndex(init_idx)
            form.addRow("Initial Output (t = 0):", self.gate_initial_combo)

        self.show_value_cb = QCheckBox("Show value on schematic canvas")
        self.show_value_cb.setChecked(component.show_value)
        form.addRow("Display:", self.show_value_cb)

        if isinstance(component, Transformer) and self.transformer_ideal_cb is not None:
            self._on_transformer_ideal_toggled(bool(component.is_ideal))

        params_tab_layout.addLayout(form)

        if isinstance(component, (DCVoltageSource, ACVoltageSource)):
            self.source_mode_tabs = QTabWidget(params_tab)
            self.source_mode_tabs.setObjectName("source_mode_tabs")

            dc_page = QWidget(self.source_mode_tabs)
            dc_form = QFormLayout(dc_page)
            init_dc_v = (
                component.format_parameter_value("dc_voltage")
                if isinstance(component, DCVoltageSource)
                else component.format_parameter_value("dc_offset")
            )
            init_dc_r = format_engineering_value(component.r_internal, "")
            self.source_dc_voltage_edit = QLineEdit(init_dc_v)
            self.source_dc_voltage_edit.setObjectName("source_dc_voltage_edit")
            self.source_dc_r_internal_edit = QLineEdit(init_dc_r)
            self.source_dc_r_internal_edit.setObjectName("source_dc_r_internal_edit")
            dc_form.addRow("DC Voltage (V):", self.source_dc_voltage_edit)
            dc_form.addRow("Series R_int (Ohm):", self.source_dc_r_internal_edit)
            self.source_mode_tabs.addTab(dc_page, "DC")

            ac_page = QWidget(self.source_mode_tabs)
            ac_form = QFormLayout(ac_page)
            self.source_ac_amp_edit = QLineEdit(
                component.format_parameter_value("amplitude")
                if isinstance(component, ACVoltageSource)
                else "5"
            )
            self.source_ac_amp_edit.setObjectName("source_ac_amp_edit")
            self.source_ac_freq_edit = QLineEdit(
                component.format_parameter_value("frequency")
                if isinstance(component, ACVoltageSource)
                else "1k"
            )
            self.source_ac_freq_edit.setObjectName("source_ac_freq_edit")
            self.source_ac_offset_edit = QLineEdit(
                component.format_parameter_value("dc_offset")
                if isinstance(component, ACVoltageSource)
                else "0"
            )
            self.source_ac_offset_edit.setObjectName("source_ac_offset_edit")
            self.source_ac_phase_edit = QLineEdit(
                f"{getattr(component, 'phase_deg', 0.0):g}"
            )
            self.source_ac_phase_edit.setObjectName("source_ac_phase_edit")
            ac_form.addRow("Amplitude (V):", self.source_ac_amp_edit)
            ac_form.addRow("Frequency (Hz):", self.source_ac_freq_edit)
            ac_form.addRow("DC Offset (V):", self.source_ac_offset_edit)
            ac_form.addRow("Phase (deg):", self.source_ac_phase_edit)
            self.source_mode_tabs.addTab(ac_page, "Sine AC")

            pulse_page = QWidget(self.source_mode_tabs)
            pulse_form = QFormLayout(pulse_page)
            self.source_pulse_v1_edit = QLineEdit(
                component.format_parameter_value("dc_offset")
                if isinstance(component, ACVoltageSource)
                else "0"
            )
            self.source_pulse_v1_edit.setObjectName("source_pulse_v1_edit")
            self.source_pulse_v2_edit = QLineEdit(
                component.format_parameter_value("amplitude")
                if isinstance(component, ACVoltageSource)
                else "5"
            )
            self.source_pulse_v2_edit.setObjectName("source_pulse_v2_edit")
            self.source_pulse_freq_edit = QLineEdit(
                component.format_parameter_value("frequency")
                if isinstance(component, ACVoltageSource)
                else "1k"
            )
            self.source_pulse_freq_edit.setObjectName("source_pulse_freq_edit")
            self.source_pulse_duty_edit = QLineEdit(
                f"{getattr(component, 'duty_cycle', 0.5):g}"
            )
            self.source_pulse_duty_edit.setObjectName("source_pulse_duty_edit")
            pulse_form.addRow("Low Level V1 (V):", self.source_pulse_v1_edit)
            pulse_form.addRow("Pulse Amp V2 (V):", self.source_pulse_v2_edit)
            pulse_form.addRow("Frequency (Hz):", self.source_pulse_freq_edit)
            pulse_form.addRow("Duty Cycle (0-1):", self.source_pulse_duty_edit)
            self.source_mode_tabs.addTab(pulse_page, "Pulse")

            if isinstance(component, ACVoltageSource):
                wf = str(getattr(component.waveform, "value", component.waveform)).lower()
                self.source_mode_tabs.setCurrentIndex(2 if wf == "pulse" else 1)
            else:
                self.source_mode_tabs.setCurrentIndex(0)

            self.source_mode_tabs.currentChanged.connect(self._update_spice_preview)
            for src_edit in (
                self.source_dc_voltage_edit,
                self.source_dc_r_internal_edit,
                self.source_ac_amp_edit,
                self.source_ac_freq_edit,
                self.source_ac_offset_edit,
                self.source_ac_phase_edit,
                self.source_pulse_v1_edit,
                self.source_pulse_v2_edit,
                self.source_pulse_freq_edit,
                self.source_pulse_duty_edit,
            ):
                src_edit.textChanged.connect(self._on_source_tab_field_changed)
            params_tab_layout.addWidget(self.source_mode_tabs)

        self.inductor_freq_input: QLineEdit | None = None
        self.inductor_r_total_input: QLineEdit | None = None
        self.inductor_xl_label: QLabel | None = None
        self.inductor_tau_label: QLabel | None = None
        self.inductor_target_xl_input: QLineEdit | None = None
        self.inductor_reverse_calc_btn: QPushButton | None = None
        if isinstance(component, Inductor):
            ind_grp = QGroupBox("Inductor Reactance, Time Constant & Reverse Calculator", params_tab)
            ind_form = QFormLayout(ind_grp)
            self.inductor_freq_input = QLineEdit("1000", ind_grp)
            self.inductor_freq_input.setObjectName("inductor_freq_input")
            self.inductor_r_total_input = QLineEdit(
                format_engineering_value(max(component.dcr, 100.0), ""), ind_grp
            )
            self.inductor_r_total_input.setObjectName("inductor_r_total_input")
            self.inductor_xl_label = QLabel("--", ind_grp)
            self.inductor_xl_label.setObjectName("inductor_xl_label")
            self.inductor_xl_label.setStyleSheet("color: #3FB950; font-weight: 600;")
            self.inductor_tau_label = QLabel("--", ind_grp)
            self.inductor_tau_label.setObjectName("inductor_tau_label")
            self.inductor_tau_label.setStyleSheet("color: #58A6FF; font-weight: 600;")
            self.inductor_target_xl_input = QLineEdit("", ind_grp)
            self.inductor_target_xl_input.setObjectName("inductor_target_xl_input")
            self.inductor_target_xl_input.setPlaceholderText("Target X_L (e.g. 314.159)")
            self.inductor_reverse_calc_btn = QPushButton("Calculate L from X_L && f", ind_grp)
            self.inductor_reverse_calc_btn.setObjectName("inductor_reverse_calc_btn")
            rev_row = QHBoxLayout()
            rev_row.addWidget(self.inductor_target_xl_input, 1)
            rev_row.addWidget(self.inductor_reverse_calc_btn)

            ind_form.addRow("Reference f (Hz):", self.inductor_freq_input)
            ind_form.addRow("Total Loop R (Ω):", self.inductor_r_total_input)
            ind_form.addRow("X_L = 2πfL:", self.inductor_xl_label)
            ind_form.addRow("τ = L / R_total:", self.inductor_tau_label)
            ind_form.addRow("Reverse Calc:", rev_row)
            params_tab_layout.addWidget(ind_grp)

            self.inductor_freq_input.textChanged.connect(lambda _t: self._refresh_inductor_helper())
            self.inductor_r_total_input.textChanged.connect(lambda _t: self._refresh_inductor_helper())
            self.inductor_reverse_calc_btn.clicked.connect(self._on_inductor_reverse_calc)
            self._refresh_inductor_helper()

        # Read-only SPICE Preview line
        spice_row = QHBoxLayout()
        spice_row.addWidget(QLabel("SPICE Preview:"))
        self.spice_preview_edit = QLineEdit(self)
        self.spice_preview_edit.setObjectName("spice_preview_edit")
        self.spice_preview_edit.setReadOnly(True)
        spice_row.addWidget(self.spice_preview_edit, stretch=1)
        params_tab_layout.addLayout(spice_row)

        self.tab_widget.addTab(params_tab, "Parameters")

        # Max Ratings tab (used by F4 stress & derating checks)
        ratings_tab = QWidget(self.tab_widget)
        ratings_form = QFormLayout(ratings_tab)
        ratings_map = component.get_max_ratings()
        self.max_power_edit = QLineEdit(
            format_engineering_value(ratings_map["max_power"], "")
        )
        self.max_power_edit.setObjectName("max_power_edit")
        self.max_voltage_edit = QLineEdit(
            format_engineering_value(ratings_map["max_voltage"], "")
        )
        self.max_voltage_edit.setObjectName("max_voltage_edit")
        self.max_current_edit = QLineEdit(
            format_engineering_value(ratings_map["max_current"], "")
        )
        self.max_current_edit.setObjectName("max_current_edit")
        ratings_form.addRow("Max Power (W):", self.max_power_edit)
        ratings_form.addRow("Max Voltage (V):", self.max_voltage_edit)
        ratings_form.addRow("Max Current (A):", self.max_current_edit)
        for r_edit in (self.max_power_edit, self.max_voltage_edit, self.max_current_edit):
            r_edit.textChanged.connect(self._refresh_warnings)
        self.tab_widget.addTab(ratings_tab, "Max Ratings")

        root_layout.addWidget(self.tab_widget)

        self.warning_label = QLabel("")
        self.warning_label.setObjectName("engineering_warning_label")
        self.warning_label.setWordWrap(True)
        self.warning_label.setStyleSheet(
            "color: #E3B341; font-size: 8pt; font-weight: 500; padding: 3px;"
        )
        self.warning_label.setVisible(False)
        root_layout.addWidget(self.warning_label)
        self._update_spice_preview()

        # Readable error banner (hidden until an invalid input is entered)
        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(
            "color: #FF6B6B; font-weight: 600; padding: 4px;"
        )
        self.error_label.setVisible(False)
        root_layout.addWidget(self.error_label)

        btn_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Apply
            | QDialogButtonBox.StandardButton.Cancel,
            Qt.Orientation.Horizontal,
            self,
        )
        btn_box.accepted.connect(self._on_ok_clicked)
        btn_box.rejected.connect(self.reject)
        apply_btn = btn_box.button(QDialogButtonBox.StandardButton.Apply)
        if apply_btn is not None:
            apply_btn.clicked.connect(self._on_apply_clicked)
        root_layout.addWidget(btn_box)

    def _clear_error(self) -> None:
        if self.error_label.isVisible():
            self.error_label.clear()
            self.error_label.setVisible(False)

    def _on_led_color_changed(self, color_name: str) -> None:
        if self._updating_color or not isinstance(self.component, LED):
            return
        if color_name in LED_COLOUR_PRESETS and color_name != "Custom":
            preset = LED_COLOUR_PRESETS[color_name]
            self._updating_vf = True
            vf_val = float(preset["forward_voltage"])
            if "forward_voltage" in self.inputs:
                self.inputs["forward_voltage"].setText(str(vf_val))
            if self.led_datasheet_lbl is not None:
                self.led_datasheet_lbl.setText(
                    f"Forward voltage at 20 mA: {vf_val:.1f} V "
                    f"(datasheet range {preset['datasheet_range']})"
                )
            self._updating_vf = False
        elif color_name == "Custom" and self.led_datasheet_lbl is not None:
            self.led_datasheet_lbl.setText("Forward voltage: user defined (Custom)")

    @staticmethod
    def _format_gate_family_hint(family_key: str) -> str:
        if family_key == "Custom" or family_key not in LOGIC_FAMILY_PRESETS:
            return "User-defined input thresholds and output rails (Custom)."
        preset = LOGIC_FAMILY_PRESETS[family_key]
        return (
            f"Preset rails/thresholds: V_IL={preset['v_il']} V, V_IH={preset['v_ih']} V, "
            f"V_OL={preset['v_ol']} V, V_OH={preset['v_oh']} V"
        )

    def _on_gate_family_changed(self, _index: int) -> None:
        if (
            self._updating_gate_family
            or not isinstance(self.component, LogicGate)
            or self.gate_family_combo is None
        ):
            return
        family_key = str(self.gate_family_combo.currentData() or "Custom")
        if family_key in LOGIC_FAMILY_PRESETS and family_key != "Custom":
            preset = LOGIC_FAMILY_PRESETS[family_key]
            self._updating_gate_thresholds = True
            for k in ("v_il", "v_ih", "v_ol", "v_oh"):
                if k in self.inputs:
                    self.inputs[k].setText(str(preset[k]))
            self._updating_gate_thresholds = False
        if self.gate_family_hint_lbl is not None:
            self.gate_family_hint_lbl.setText(self._format_gate_family_hint(family_key))

    def _on_meter_preset_changed(self, text: str) -> None:
        if self._updating_meter or not isinstance(self.component, (Voltmeter, Ammeter)):
            return
        self._updating_meter = True
        low = text.lower()
        line_edit = self.inputs.get("r_internal")
        is_ideal = "ideal" in low

        if self.meter_ideal_hint_lbl is not None:
            self.meter_ideal_hint_lbl.setVisible(is_ideal)

        if line_edit is not None:
            if is_ideal:
                line_edit.setEnabled(False)
                line_edit.setText("Ideal")
            else:
                line_edit.setEnabled(True)
                if "10" in text:
                    line_edit.setText("10M")
                elif isinstance(self.component, Voltmeter) and ("1m" in low or "1 mohm" in low or "1 meg" in low):
                    line_edit.setText("1M")
                elif isinstance(self.component, Ammeter) and ("1m" in low or "1 mohm" in low):
                    line_edit.setText("1m")
                elif "custom" in low:
                    if line_edit.text() in ("Ideal", ""):
                        line_edit.setText(
                            self.component.format_parameter_value("r_internal")
                        )
            spec = next((s for s in self._param_specs if s.key == "r_internal"), None)
            if spec is not None:
                self._update_field_preview(spec)

        self._updating_meter = False

    def _on_field_text_changed(self, spec: ComponentParameter) -> None:
        self._clear_error()
        self._update_field_preview(spec)

        if (
            isinstance(self.component, (Voltmeter, Ammeter))
            and spec.key == "r_internal"
            and not self._updating_meter
            and self.meter_preset_combo is not None
        ):
            curr_text = self.inputs[spec.key].text().strip()
            curr_preset = self.meter_preset_combo.currentText().lower()
            if "ideal" not in curr_preset and curr_preset != "custom":
                try:
                    val = parse_engineering_value(curr_text)
                    if isinstance(self.component, Voltmeter):
                        if "10" in curr_preset and not math.isclose(val, 10e6, rel_tol=1e-3):
                            self._updating_meter = True
                            self.meter_preset_combo.setCurrentText("Custom")
                            self._updating_meter = False
                        elif "1 m" in curr_preset and not math.isclose(val, 1e6, rel_tol=1e-3):
                            self._updating_meter = True
                            self.meter_preset_combo.setCurrentText("Custom")
                            self._updating_meter = False
                    elif isinstance(self.component, Ammeter):
                        if "1 m" in curr_preset and not math.isclose(val, 1e-3, rel_tol=1e-3):
                            self._updating_meter = True
                            self.meter_preset_combo.setCurrentText("Custom")
                            self._updating_meter = False
                except Exception:
                    pass

        if (
            isinstance(self.component, LED)
            and spec.key == "forward_voltage"
            and not self._updating_vf
            and self.led_color_combo is not None
        ):
            try:
                typed_val = parse_engineering_value(self.inputs[spec.key].text().strip())
                curr_color = self.led_color_combo.currentText()
                if curr_color in LED_COLOUR_PRESETS and curr_color != "Custom":
                    expected_vf = float(LED_COLOUR_PRESETS[curr_color]["forward_voltage"])
                    if not math.isclose(typed_val, expected_vf, abs_tol=1e-3):
                        self._updating_color = True
                        self.led_color_combo.setCurrentText("Custom")
                        if self.led_datasheet_lbl is not None:
                            self.led_datasheet_lbl.setText("Forward voltage: user defined (Custom)")
                        self._updating_color = False
            except ValueError:
                pass

        if (
            isinstance(self.component, LogicGate)
            and spec.key in ("v_il", "v_ih", "v_ol", "v_oh")
            and not self._updating_gate_thresholds
            and self.gate_family_combo is not None
        ):
            curr_family = str(self.gate_family_combo.currentData() or "Custom")
            if curr_family in LOGIC_FAMILY_PRESETS and curr_family != "Custom":
                preset = LOGIC_FAMILY_PRESETS[curr_family]
                try:
                    typed_val = parse_engineering_value(
                        self.inputs[spec.key].text().strip()
                    )
                    if not math.isclose(typed_val, preset[spec.key], abs_tol=1e-6):
                        custom_idx = self.gate_family_combo.findData("Custom")
                        if custom_idx >= 0:
                            self._updating_gate_family = True
                            self.gate_family_combo.setCurrentIndex(custom_idx)
                            if self.gate_family_hint_lbl is not None:
                                self.gate_family_hint_lbl.setText(
                                    self._format_gate_family_hint("Custom")
                                )
                            self._updating_gate_family = False
                except ValueError:
                    pass

    def _on_transformer_ideal_toggled(self, checked: bool) -> None:
        """Enable Non-Ideal winding parameters when unchecked; dim them when Ideal."""
        for key in ("l_primary_h", "coupling_k", "r_primary_ohm", "r_secondary_ohm"):
            le = self.inputs.get(key)
            if le is not None:
                le.setEnabled(not checked)
        self._refresh_warnings()

    def _refresh_warnings(self) -> None:
        if self.warning_label is None:
            return
        warnings: list[str] = []
        fields = list(self.inputs.values())
        for extra in (self.max_power_edit, self.max_voltage_edit, self.max_current_edit):
            if extra is not None:
                fields.append(extra)
        for le in fields:
            if not le.isEnabled():
                continue
            txt = le.text().strip()
            if not txt or txt.lower() == "ideal":
                continue
            _v, warn, _err = analyze_engineering_input(txt)
            if warn and warn not in warnings:
                warnings.append(warn)
        if warnings:
            self.warning_label.setText(" ".join(warnings))
            self.warning_label.setVisible(True)
        else:
            self.warning_label.clear()
            self.warning_label.setVisible(False)

    def _on_source_tab_field_changed(self, _text: str = "") -> None:
        if getattr(self, "_syncing_source_tabs", False):
            return
        self._syncing_source_tabs = True
        try:
            if isinstance(self.component, DCVoltageSource):
                if self.source_dc_voltage_edit is not None and "dc_voltage" in self.inputs:
                    self.inputs["dc_voltage"].setText(self.source_dc_voltage_edit.text())
                if self.source_dc_r_internal_edit is not None and "r_internal" in self.inputs:
                    self.inputs["r_internal"].setText(self.source_dc_r_internal_edit.text())
            elif isinstance(self.component, ACVoltageSource) and self.source_mode_tabs is not None:
                tab_idx = self.source_mode_tabs.currentIndex()
                if tab_idx == 1:
                    if self.source_ac_amp_edit is not None and "amplitude" in self.inputs:
                        self.inputs["amplitude"].setText(self.source_ac_amp_edit.text())
                    if self.source_ac_freq_edit is not None and "frequency" in self.inputs:
                        self.inputs["frequency"].setText(self.source_ac_freq_edit.text())
                    if self.source_ac_offset_edit is not None and "dc_offset" in self.inputs:
                        self.inputs["dc_offset"].setText(self.source_ac_offset_edit.text())
                elif tab_idx == 2:
                    if self.source_pulse_v2_edit is not None and "amplitude" in self.inputs:
                        self.inputs["amplitude"].setText(self.source_pulse_v2_edit.text())
                    if self.source_pulse_freq_edit is not None and "frequency" in self.inputs:
                        self.inputs["frequency"].setText(self.source_pulse_freq_edit.text())
                    if self.source_pulse_v1_edit is not None and "dc_offset" in self.inputs:
                        self.inputs["dc_offset"].setText(self.source_pulse_v1_edit.text())
        finally:
            self._syncing_source_tabs = False
        self._update_spice_preview()
        self._refresh_warnings()

    def _update_spice_preview(self, _tab_index: int = 0) -> None:
        if self.spice_preview_edit is None:
            return
        comp = self.component
        n0 = comp.nodes[0] if len(comp.nodes) > 0 else "n1"
        n1 = comp.nodes[1] if len(comp.nodes) > 1 else "0"
        if isinstance(comp, (DCVoltageSource, ACVoltageSource)) and self.source_mode_tabs is not None:
            idx = self.source_mode_tabs.currentIndex()
            if idx == 0:
                v_txt = (
                    self.source_dc_voltage_edit.text().strip()
                    if self.source_dc_voltage_edit is not None
                    else "12"
                )
                expr = f"{comp.name} {n0} {n1} DC {v_txt or '0'}"
            elif idx == 1:
                off = (self.source_ac_offset_edit.text().strip() if self.source_ac_offset_edit else "0") or "0"
                amp = (self.source_ac_amp_edit.text().strip() if self.source_ac_amp_edit else "5") or "5"
                freq = (self.source_ac_freq_edit.text().strip() if self.source_ac_freq_edit else "1k") or "1k"
                ph = (self.source_ac_phase_edit.text().strip() if self.source_ac_phase_edit else "0") or "0"
                expr = f"{comp.name} {n0} {n1} SIN({off} {amp} {freq} 0 0 {ph})"
            else:
                v1 = (self.source_pulse_v1_edit.text().strip() if self.source_pulse_v1_edit else "0") or "0"
                v2 = (self.source_pulse_v2_edit.text().strip() if self.source_pulse_v2_edit else "5") or "5"
                freq = (self.source_pulse_freq_edit.text().strip() if self.source_pulse_freq_edit else "1k") or "1k"
                duty = (self.source_pulse_duty_edit.text().strip() if self.source_pulse_duty_edit else "0.5") or "0.5"
                val_f, _, _ = analyze_engineering_input(freq)
                period_str = format_engineering_value(1.0 / val_f, "") if (val_f and val_f > 0) else "1m"
                try:
                    d_f = min(max(float(duty), 0.01), 0.99)
                except ValueError:
                    d_f = 0.5
                pw_str = format_engineering_value(d_f / val_f, "") if (val_f and val_f > 0) else "500u"
                expr = f"{comp.name} {n0} {n1} PULSE({v1} {v2} 0 1n 1n {pw_str} {period_str})"
            self.spice_preview_edit.setText(expr)
            return

        if self._param_specs:
            first_key = self._param_specs[0].key
            first_txt = self.inputs[first_key].text().strip() if first_key in self.inputs else ""
            self.spice_preview_edit.setText(f"{comp.name} {n0} {n1} {first_txt}")
        else:
            self.spice_preview_edit.setText(f"{comp.name} ({comp.component_type})")

    def _update_field_preview(self, spec: ComponentParameter) -> None:
        lbl = self.preview_labels.get(spec.key)
        if lbl is None:
            return
        if isinstance(self.component, (Voltmeter, Ammeter)) and spec.key == "r_internal":
            if self.meter_preset_combo is not None and "ideal" in self.meter_preset_combo.currentText().lower():
                lbl.setText("Ideal (no loading)" if isinstance(self.component, Voltmeter) else "Ideal (0 V branch)")
                self._update_spice_preview()
                return
        raw_text = self.inputs[spec.key].text().strip()
        val, _warn, err = analyze_engineering_input(raw_text)
        if err is not None or val is None:
            lbl.setText(err or "Invalid input")
            self._refresh_warnings()
            self._update_spice_preview()
            return

        if not spec.allow_negative and not spec.allow_zero and val <= 0.0:
            lbl.setText(f"{spec.label} must be > 0 {spec.unit}")
            self._refresh_warnings()
            return
        if not spec.allow_negative and spec.allow_zero and val < 0.0:
            lbl.setText(f"{spec.label} cannot be negative")
            self._refresh_warnings()
            return

        preview_text = f"= {format_engineering_value(val, spec.unit)}"
        if not spec.live_editable:
            preview_text += " (applies at t = 0 after Stop + Run)"
        lbl.setText(preview_text)
        if not getattr(self, "_syncing_source_tabs", False):
            self._syncing_source_tabs = True
            try:
                if isinstance(self.component, DCVoltageSource):
                    if spec.key == "dc_voltage" and self.source_dc_voltage_edit is not None:
                        self.source_dc_voltage_edit.setText(raw_text)
                    elif spec.key == "r_internal" and self.source_dc_r_internal_edit is not None:
                        self.source_dc_r_internal_edit.setText(raw_text)
                elif isinstance(self.component, ACVoltageSource) and self.source_mode_tabs is not None:
                    if spec.key == "amplitude":
                        if self.source_ac_amp_edit is not None:
                            self.source_ac_amp_edit.setText(raw_text)
                        if self.source_pulse_v2_edit is not None:
                            self.source_pulse_v2_edit.setText(raw_text)
                    elif spec.key == "frequency":
                        if self.source_ac_freq_edit is not None:
                            self.source_ac_freq_edit.setText(raw_text)
                        if self.source_pulse_freq_edit is not None:
                            self.source_pulse_freq_edit.setText(raw_text)
                    elif spec.key == "dc_offset":
                        if self.source_ac_offset_edit is not None:
                            self.source_ac_offset_edit.setText(raw_text)
                        if self.source_pulse_v1_edit is not None:
                            self.source_pulse_v1_edit.setText(raw_text)
            finally:
                self._syncing_source_tabs = False
        self._refresh_warnings()
        self._update_spice_preview()
        self._refresh_inductor_helper()
        self._refresh_lightbulb_r_hot()

    def refresh_live_vip_label(self) -> None:
        """Update the live solved Voltage / Current / Power readout inside the dialog."""
        c = self.component
        v_txt = format_engineering_value(float(getattr(c, "voltage", 0.0)), "V", sig_figs=4)
        i_txt = format_engineering_value(float(getattr(c, "current", 0.0)), "A", sig_figs=4)
        p_txt = format_engineering_value(float(getattr(c, "power", 0.0)), "W", sig_figs=4)
        self.live_vip_label.setText(f"Live Operating Point:  V = {v_txt}   |   I = {i_txt}   |   P = {p_txt}")

    def _refresh_lightbulb_r_hot(self) -> None:
        if not isinstance(self.component, Lightbulb) or getattr(self, "lightbulb_r_hot_label", None) is None:
            return
        try:
            p_raw = self.inputs["rated_power"].text().strip() if "rated_power" in self.inputs else str(self.component.rated_power)
            v_raw = self.inputs["rated_voltage"].text().strip() if "rated_voltage" in self.inputs else str(self.component.rated_voltage)
            p_val = parse_engineering_value(p_raw)
            v_val = parse_engineering_value(v_raw)
            if p_val <= 0.0 or v_val <= 0.0:
                self.lightbulb_r_hot_label.setText("--")
                return
            r_hot = (v_val * v_val) / p_val
            self.lightbulb_r_hot_label.setText(f"{format_engineering_value(r_hot, 'Ω', sig_figs=4)}  (= V² / P)")
        except Exception:
            self.lightbulb_r_hot_label.setText("--")

    def _refresh_inductor_helper(self) -> None:
        if not isinstance(self.component, Inductor) or getattr(self, "inductor_xl_label", None) is None:
            return
        try:
            l_raw = self.inputs["inductance"].text().strip() if "inductance" in self.inputs else str(self.component.inductance)
            l_val = parse_engineering_value(l_raw)
            f_val = parse_engineering_value(self.inductor_freq_input.text().strip()) if self.inductor_freq_input else 1000.0
            r_val = parse_engineering_value(self.inductor_r_total_input.text().strip()) if self.inductor_r_total_input else 100.0
            xl = compute_inductor_reactance(l_val, f_val)
            tau = compute_inductor_tau(l_val, r_val)
            assert self.inductor_xl_label is not None and self.inductor_tau_label is not None
            self.inductor_xl_label.setText(format_engineering_value(xl, "Ω", sig_figs=4))
            self.inductor_tau_label.setText(format_engineering_value(tau, "s", sig_figs=4))
        except Exception:
            if self.inductor_xl_label is not None:
                self.inductor_xl_label.setText("--")
            if self.inductor_tau_label is not None:
                self.inductor_tau_label.setText("--")

    def _on_inductor_reverse_calc(self) -> None:
        if self.inductor_target_xl_input is None or self.inductor_freq_input is None:
            return
        try:
            xl_val = parse_engineering_value(self.inductor_target_xl_input.text().strip())
            f_val = parse_engineering_value(self.inductor_freq_input.text().strip())
            l_val = compute_inductance_from_reactance(xl_val, f_val)
            if "inductance" in self.inputs:
                self.inputs["inductance"].setText(format_engineering_value(l_val, "", sig_figs=6))
            self._clear_error()
            self._refresh_inductor_helper()
        except Exception as exc:
            self._show_error(f"Reverse calculator: {exc}")

    def validate_inputs(self) -> tuple[dict[str, object] | None, str | None]:
        """Validate all parameter fields and return `(parsed_dict, error_message)`."""
        parsed_map: dict[str, object] = {}
        for spec in self._param_specs:
            if isinstance(self.component, (Voltmeter, Ammeter)) and spec.key == "r_internal":
                if self.meter_preset_combo is not None and "ideal" in self.meter_preset_combo.currentText().lower():
                    parsed_map["is_ideal"] = True
                    parsed_map["r_internal"] = self.component.r_internal
                    continue
                else:
                    parsed_map["is_ideal"] = False

            raw_text = self.inputs[spec.key].text().strip()
            try:
                val = parse_engineering_value(raw_text)
            except ValueError as exc:
                return None, f"{spec.label}: {exc}"

            if not spec.allow_negative and not spec.allow_zero and val <= 0.0:
                return (
                    None,
                    f"{spec.label} must be greater than 0 {spec.unit} (got {raw_text!r}).",
                )
            if not spec.allow_negative and spec.allow_zero and val < 0.0:
                return (
                    None,
                    f"{spec.label} cannot be negative (got {raw_text!r}).",
                )
            parsed_map[spec.key] = coerce_component_parameter_value(
                self.component, spec.key, val
            )

        if isinstance(self.component, NetLabel) and self.net_label_name_edit is not None:
            raw_nl = self.net_label_name_edit.text().strip()
            if not raw_nl:
                return None, "Net Name cannot be empty."
            parsed_map["net_name"] = normalize_net_label_name(raw_nl)

        if isinstance(self.component, (Voltmeter, Ammeter)):
            mode_combo = getattr(self, "meter_mode_combo", None)
            if mode_combo is not None:
                parsed_map["measurement_mode"] = str(mode_combo.currentData())

        if isinstance(self.component, Lightbulb):
            if self.bulb_burnout_cb is not None:
                parsed_map["burnout_enabled"] = bool(self.bulb_burnout_cb.isChecked())
            if self.burnout_ratio_edit is not None:
                try:
                    ratio = float(self.burnout_ratio_edit.text().strip())
                    if ratio <= 1.0:
                        return None, "Burn-out power ratio must be greater than 1.0."
                    parsed_map["burnout_power_ratio"] = ratio
                except ValueError:
                    return None, f"Invalid burn-out power ratio: {self.burnout_ratio_edit.text()!r}"
            if self.burnout_time_edit is not None:
                try:
                    t_burn = parse_engineering_value(self.burnout_time_edit.text().strip())
                    if t_burn <= 0.0:
                        return None, "Burn-out duration must be greater than 0 s."
                    parsed_map["burnout_time"] = t_burn
                except ValueError as exc:
                    return None, f"Invalid burn-out duration: {exc}"

        if isinstance(self.component, LED):
            if self.led_burnout_cb is not None:
                parsed_map["burnout_enabled"] = self.led_burnout_cb.isChecked()
            if self.led_burnout_current_edit is not None:
                try:
                    i_b = parse_engineering_value(self.led_burnout_current_edit.text().strip())
                    if i_b <= 0.0:
                        return None, "Burn-out threshold must be greater than 0 A."
                    parsed_map["burnout_current"] = i_b
                except ValueError as exc:
                    return None, f"Invalid burn-out threshold: {exc}"
            if self.led_color_combo is not None:
                cname = self.led_color_combo.currentText()
                parsed_map["color_name"] = cname
                if cname in LED_COLOUR_PRESETS:
                    parsed_map["color"] = str(LED_COLOUR_PRESETS[cname]["hex"])

        if isinstance(self.component, LogicGate):
            v_il = float(parsed_map.get("v_il", self.component.v_il))
            v_ih = float(parsed_map.get("v_ih", self.component.v_ih))
            v_ol = float(parsed_map.get("v_ol", self.component.v_ol))
            v_oh = float(parsed_map.get("v_oh", self.component.v_oh))
            if v_il >= v_ih:
                return (
                    None,
                    f"Low input threshold V_IL ({v_il:g} V) must be strictly less than High input threshold V_IH ({v_ih:g} V).",
                )
            if v_ol >= v_oh:
                return (
                    None,
                    f"Low output voltage V_OL ({v_ol:g} V) must be strictly less than High output voltage V_OH ({v_oh:g} V).",
                )
            if self.gate_family_combo is not None:
                parsed_map["family"] = str(
                    self.gate_family_combo.currentData() or self.component.family
                )
            if self.gate_initial_combo is not None:
                parsed_map["initial_state"] = bool(
                    self.gate_initial_combo.currentData()
                )

        if isinstance(self.component, Transformer):
            if self.transformer_ideal_cb is not None:
                parsed_map["is_ideal"] = bool(self.transformer_ideal_cb.isChecked())
            np_val = float(parsed_map.get("primary_turns", self.component.primary_turns))
            ns_val = float(parsed_map.get("secondary_turns", self.component.secondary_turns))
            k_val = float(parsed_map.get("coupling_k", self.component.coupling_k))
            if np_val < 1.0 or ns_val < 1.0:
                return None, "Primary and secondary windings must each be >= 1 turn."
            if not (0.0 < k_val <= 1.0):
                return None, f"Coupling Factor (k) must be in (0, 1] (got {k_val:g})."

        if isinstance(self.component, CenterTapTransformer):
            if self.ct_transformer_ideal_cb is not None:
                parsed_map["is_ideal"] = bool(self.ct_transformer_ideal_cb.isChecked())
            k_val = float(parsed_map.get("coupling_k", self.component.coupling_k))
            if not (0.0 < k_val <= 1.0):
                return None, f"Coupling Factor (k) must be in (0, 1] (got {k_val:g})."

        if isinstance(self.component, PushButton):
            if self.push_button_contact_combo is not None:
                parsed_map["contact_type"] = str(self.push_button_contact_combo.currentData())
            if self.push_button_pressed_cb is not None:
                parsed_map["is_pressed"] = bool(self.push_button_pressed_cb.isChecked())

        if isinstance(self.component, SPDTSwitch) and self.spdt_position_combo is not None:
            parsed_map["position"] = str(self.spdt_position_combo.currentData())

        if self.max_power_edit is not None and self.max_voltage_edit is not None and self.max_current_edit is not None:
            for key, label, edit in (
                ("max_power", "Max Power", self.max_power_edit),
                ("max_voltage", "Max Voltage", self.max_voltage_edit),
                ("max_current", "Max Current", self.max_current_edit),
            ):
                txt = edit.text().strip()
                val, _warn, err = analyze_engineering_input(txt)
                if err is not None or val is None:
                    return None, f"{label}: {err}"
                if val <= 0.0:
                    return None, f"{label} must be greater than 0 (got {txt!r})."
                parsed_map[key] = val
                if key == "max_power" and isinstance(self.component, Resistor):
                    parsed_map["power_rating"] = val

        if self._selected_part_record is not None:
            rec = self._selected_part_record
            if isinstance(self.component, LED) and "color" in rec.extra_attrs:
                parsed_map["color_name"] = str(
                    rec.extra_attrs.get("color_name", "Custom")
                )
                parsed_map["color"] = str(rec.extra_attrs["color"])
            parsed_map["ratings"] = dict(rec.ratings)  # type: ignore[assignment]
            parsed_map["model_name"] = str(
                rec.extra_attrs.get("model_name", rec.part_number)
            )  # type: ignore[assignment]
        elif self.part_preset_combo is not None:
            part_num = self.part_preset_combo.currentData()
            if part_num:
                preset = find_part_preset(self.component.component_type, str(part_num))
                if preset is not None:
                    if isinstance(self.component, LED) and "color" in preset.extra_attrs:
                        parsed_map["color_name"] = str(
                            preset.extra_attrs.get("color_name", "Custom")
                        )
                        parsed_map["color"] = str(preset.extra_attrs["color"])
                    db_match = self._part_database.get_part(
                        preset.part_number, self.component.component_type
                    )
                    if db_match is not None and db_match.ratings:
                        parsed_map["ratings"] = dict(db_match.ratings)  # type: ignore[assignment]
                    parsed_map["model_name"] = str(
                        preset.extra_attrs.get("model_name", preset.part_number)
                    )  # type: ignore[assignment]

        return parsed_map, None

    def snap_parameter_to_e_series(self, key: str, series: str = "E24") -> float | None:
        """Snap parameter `key` input field to the nearest E12/E24 standard value."""
        edit = self.inputs.get(key)
        if edit is None:
            return None
        try:
            raw_val = parse_engineering_value(edit.text().strip())
            snapped = snap_to_e_series(raw_val, series=series)
        except ValueError as exc:
            self._show_error(str(exc))
            return None
        formatted = format_engineering_value(snapped, "", sig_figs=4).strip()
        edit.setText(formatted)
        self._clear_error()
        return snapped

    @staticmethod
    def _format_part_param(val: float) -> str:
        return (
            f"{val:.4g}"
            if (val != 0.0 and (abs(val) < 1e-12 or abs(val) >= 1e12))
            else format_engineering_value(val, "", sig_figs=4).strip()
        )

    def _on_browse_part_db(self) -> None:
        from circuitsim.dialogs.part_picker_dialog import PickPartDialog

        dlg = PickPartDialog(
            part_database=self._part_database,
            initial_component_type=self.component.component_type,
            lock_component_type=True,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            rec = dlg.selected_part()
            if rec is not None:
                self.apply_part_record(rec)

    def apply_part_record(self, rec: PartRecord) -> None:
        """Populate dialog fields from a `PartDatabase` `PartRecord`."""
        self._updating_part_preset = True
        try:
            self._selected_part_record = rec
            self._selected_part_preset_number = str(
                rec.extra_attrs.get("model_name", rec.part_number)
            )
            if self.part_preset_combo is not None:
                idx = self.part_preset_combo.findData(rec.part_number)
                self.part_preset_combo.setCurrentIndex(idx if idx >= 0 else 0)
            if self.led_color_combo is not None and "color_name" in rec.extra_attrs:
                self.led_color_combo.setCurrentText(str(rec.extra_attrs["color_name"]))
            for k, val in rec.parameters.items():
                formatted = self._format_part_param(float(val))
                if k in self.inputs:
                    self.inputs[k].setText(formatted)
                if k in ("max_power", "max_power_w") and self.max_power_edit is not None:
                    self.max_power_edit.setText(formatted)
                if k == "max_current" and self.max_current_edit is not None:
                    self.max_current_edit.setText(formatted)
            vmax = rec.vmax_value()
            imax = rec.imax_value()
            pmax = rec.pmax_value()
            if pmax > 0.0 and self.max_power_edit is not None and "max_power" not in rec.parameters and "max_power_w" not in rec.parameters:
                self.max_power_edit.setText(self._format_part_param(pmax))
            if vmax > 0.0 and self.max_voltage_edit is not None:
                self.max_voltage_edit.setText(self._format_part_param(vmax))
            if imax > 0.0 and self.max_current_edit is not None and "max_current" not in rec.parameters:
                self.max_current_edit.setText(self._format_part_param(imax))
            self._clear_error()
        finally:
            self._updating_part_preset = False

    def _on_part_preset_changed(self, _index: int = 0) -> None:
        if self._updating_part_preset or self.part_preset_combo is None:
            return
        part_num = self.part_preset_combo.currentData()
        if not part_num:
            self._selected_part_preset_number = None
            return
        preset = find_part_preset(self.component.component_type, str(part_num))
        if preset is None:
            return
        self._updating_part_preset = True
        try:
            self._selected_part_record = None
            self._selected_part_preset_number = str(
                preset.extra_attrs.get("model_name", preset.part_number)
            )
            if self.led_color_combo is not None and "color_name" in preset.extra_attrs:
                self.led_color_combo.setCurrentText(str(preset.extra_attrs["color_name"]))
            for k, val in preset.parameters.items():
                formatted = self._format_part_param(float(val))
                if k in self.inputs:
                    self.inputs[k].setText(formatted)
                if k in ("max_power", "max_power_w") and self.max_power_edit is not None:
                    self.max_power_edit.setText(formatted)
                if k == "max_current" and self.max_current_edit is not None:
                    self.max_current_edit.setText(formatted)
            self._clear_error()
        finally:
            self._updating_part_preset = False

    def _focus_net_label_input(self) -> None:
        if self.net_label_name_edit is not None:
            self.net_label_name_edit.setFocus()
            self.net_label_name_edit.selectAll()

    def _update_net_label_peer_counter(self, text: str) -> None:
        if self.net_label_peer_count_label is None:
            return
        raw = str(text or "").strip()
        norm = raw.upper()
        if not raw:
            self.net_label_peer_count_label.setText("Enter a non-empty net name.")
            return
        peers = 0
        if self._scene is not None and hasattr(self._scene, "placed_items"):
            for it in getattr(self._scene, "placed_items", ()):
                c = getattr(it, "component", None)
                if (
                    isinstance(c, NetLabel)
                    and c is not self.component
                    and c.normalized_net_name == norm
                ):
                    peers += 1
        if norm in ("GND", "0") and peers == 0:
            self.net_label_peer_count_label.setText(
                f"Connects '{raw}' directly to Ground (0 V)."
            )
        elif peers == 1:
            self.net_label_peer_count_label.setText(
                f"Connects to 1 other '{raw}' label in this circuit."
            )
        elif peers > 1:
            self.net_label_peer_count_label.setText(
                f"Connects to {peers} other '{raw}' labels in this circuit."
            )
        else:
            self.net_label_peer_count_label.setText(
                f"Place another '{raw}' label anywhere to connect wirelessly."
            )

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(True)

    def _apply_current_inputs(self) -> bool:
        parsed_map, err_msg = self.validate_inputs()
        if err_msg is not None or parsed_map is None:
            self.error_label.setText(err_msg or "Invalid input.")
            self.error_label.setVisible(True)
            return False

        self._clear_error()
        self.applied_values = dict(parsed_map)
        show_val = self.show_value_cb.isChecked()

        if self._on_apply is not None:
            self._on_apply(parsed_map, show_val)
        elif isinstance(self.component, LogicGate):
            self.component.set_parameters_batch(parsed_map)  # type: ignore[arg-type]
            self.component.show_value = show_val
        else:
            param_keys = {p.key for p in self.component.get_editable_parameters()}
            for k, v in parsed_map.items():
                if k in param_keys:
                    self.component.set_parameter_value(k, v)
                elif hasattr(self.component, k):
                    setattr(
                        self.component,
                        k,
                        coerce_component_parameter_value(self.component, k, v),
                    )
            self.component.show_value = show_val

        if (
            self.switch_closed_cb is not None
            and isinstance(self.component, Switch)
        ):
            self.component.set_closed(self.switch_closed_cb.isChecked())

        return True

    def _on_apply_clicked(self) -> None:
        self._apply_current_inputs()
        self.refresh_live_vip_label()

    def _on_ok_clicked(self) -> None:
        if self._apply_current_inputs():
            self.accept()
