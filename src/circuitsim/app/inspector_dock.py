"""Native 2-column EDA Properties Manager dock (KiCad / Altium style, Qt 6, Zero QSlider)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.themes import THEME_REGISTRY, ThemeMode, get_theme_palette, resolve_theme_mode
from circuitsim.dialogs.value_parser import format_engineering_value, parse_engineering_expression

if TYPE_CHECKING:
    from circuitsim.canvas.component_item import ComponentItem
    from circuitsim.components.base import ComponentParameter

_PART_DB_ELIGIBLE_TYPES: frozenset[str] = frozenset(
    {
        "npn_bjt",
        "pnp_bjt",
        "nmos",
        "pmos",
        "diode",
        "zener_diode",
        "led",
        "opamp",
        "comparator",
    }
)


class _CollapsibleEDASection(QWidget):
    """Flat, collapsible native EDA section (`▾ SECTION NAME`) with zero heavy card borders."""

    def __init__(
        self,
        title: str,
        *,
        expanded: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._title_base = str(title)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(2)

        self.header_btn = QPushButton(self)
        self.header_btn.setObjectName("InspectorSectionHeader")
        self.header_btn.setCheckable(True)
        self.header_btn.setChecked(expanded)
        self.header_btn.setFlat(True)
        self.header_btn.setMinimumWidth(0)
        self.header_btn.setFixedHeight(22)
        self.header_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        root.addWidget(self.header_btn)

        self.body = QWidget(self)
        self.body.setMinimumWidth(0)
        self.body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 4)
        self.body_layout.setSpacing(0)
        root.addWidget(self.body)

        self.header_btn.toggled.connect(self._on_toggled)
        self._on_toggled(expanded)

    def _on_toggled(self, checked: bool) -> None:
        arrow = "▾" if checked else "▸"
        self.header_btn.setText(f"{arrow} {self._title_base}")
        self.body.setVisible(bool(checked))


def _make_prop_grid_container(parent: QWidget) -> tuple[QFrame, QGridLayout]:
    frame = QFrame(parent)
    frame.setObjectName("InspectorPropGrid")
    frame.setMinimumWidth(0)
    frame.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    grid = QGridLayout(frame)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(0)
    grid.setVerticalSpacing(0)
    grid.setColumnStretch(0, 4)
    grid.setColumnStretch(1, 5)
    return frame, grid


def _add_prop_row(
    frame: QFrame,
    grid: QGridLayout,
    row: int,
    label_text: str,
    *,
    value_widget: QWidget | None = None,
    initial_val: str = "—",
    monospace: bool = True,
) -> QLabel:
    k_cell = QFrame(frame)
    k_cell.setObjectName("InspectorCellKey")
    k_cell.setMinimumHeight(24)
    k_lay = QHBoxLayout(k_cell)
    k_lay.setContentsMargins(6, 2, 6, 2)
    k_lbl = QLabel(label_text, k_cell)
    k_lbl.setProperty("kvKey", True)
    k_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    k_lay.addWidget(k_lbl)

    v_cell = QFrame(frame)
    v_cell.setObjectName("InspectorCellVal")
    v_cell.setMinimumHeight(24)
    v_lay = QHBoxLayout(v_cell)
    v_lay.setContentsMargins(6, 2, 6, 2)
    v_lay.setSpacing(4)

    v_lbl = QLabel(initial_val, v_cell)
    v_lbl.setProperty("propValue", True)
    v_lbl.setProperty("mono", bool(monospace))
    v_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    v_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    if value_widget is not None:
        v_lay.addStretch(1)
        v_lay.addWidget(value_widget)
        v_lbl.hide()
    else:
        v_lay.addWidget(v_lbl, 1)

    grid.addWidget(k_cell, row, 0)
    grid.addWidget(v_cell, row, 1)
    return v_lbl


class WorkbenchInspectorWidget(QWidget):
    """Right-hand native 2-column EDA Properties Manager dock (strictly zero `QSlider` — G2)."""

    open_problems_requested = Signal()
    quick_place_requested = Signal()
    bom_requested = Signal()
    calculators_requested = Signal()
    report_requested = Signal()
    edit_requested = Signal()
    rotate_requested = Signal()
    flip_requested = Signal()
    edit_chip_internals_requested = Signal()
    grid_visible_toggled = Signal(bool)
    pick_part_requested = Signal()
    parameter_edited = Signal(str, float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("WorkbenchInspector")
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._theme: ThemeMode = ThemeMode.DARK
        self._health_err_count: int = 0
        self._health_warn_count: int = 0
        self._sim_role: str = "stopped"
        self._populating_params: bool = False
        self._param_defs_by_key: dict[str, ComponentParameter] = {}
        self._current_item: ComponentItem | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        self.stack = QStackedWidget(self)
        self.stack.setMinimumWidth(0)
        root.addWidget(self.stack)

        self._build_overview_page()
        self._build_component_page()
        self.stack.setCurrentWidget(self.overview_page)
        self.set_theme(ThemeMode.DARK)

    # ------------------------------------------------------------------
    # Page construction
    # ------------------------------------------------------------------

    def _build_overview_page(self) -> None:
        self.overview_page = QWidget(self.stack)
        self.overview_page.setMinimumWidth(0)
        ov_lay = QVBoxLayout(self.overview_page)
        ov_lay.setContentsMargins(0, 0, 0, 0)
        ov_lay.setSpacing(6)

        # 1. DOCUMENT section (flat 2-col table)
        self.sec_document = _CollapsibleEDASection("DOCUMENT", expanded=True, parent=self.overview_page)
        doc_grid_frame, doc_grid = _make_prop_grid_container(self.sec_document.body)
        self.doc_name_val = _add_prop_row(doc_grid_frame, doc_grid, 0, "Circuit", initial_val="Untitled")
        self.tile_components_val = _add_prop_row(doc_grid_frame, doc_grid, 1, "Components", initial_val="0")
        self.tile_wires_val = _add_prop_row(doc_grid_frame, doc_grid, 2, "Wires", initial_val="0")
        self.tile_nets_val = _add_prop_row(doc_grid_frame, doc_grid, 3, "Nets", initial_val="0")
        self.tile_sim_status_val = _add_prop_row(doc_grid_frame, doc_grid, 4, "Sim Status", initial_val="Stopped")
        self.sec_document.body_layout.addWidget(doc_grid_frame)
        ov_lay.addWidget(self.sec_document)

        # 2. VIEW & GRID section
        self.sec_view = _CollapsibleEDASection("VIEW & GRID", expanded=True, parent=self.overview_page)
        view_grid_frame, view_grid = _make_prop_grid_container(self.sec_view.body)
        self.view_theme_val = _add_prop_row(view_grid_frame, view_grid, 0, "Theme", initial_val="Dark", monospace=False)
        self.grid_visible_cb = QCheckBox("Visible", view_grid_frame)
        self.grid_visible_cb.setObjectName("InspectorGridCheck")
        self.grid_visible_cb.setChecked(True)
        self.grid_visible_cb.toggled.connect(self.grid_visible_toggled.emit)
        _add_prop_row(view_grid_frame, view_grid, 1, "Grid", value_widget=self.grid_visible_cb)
        self.view_symbols_val = _add_prop_row(view_grid_frame, view_grid, 2, "Symbols", initial_val="IEC")
        self.sec_view.body_layout.addWidget(view_grid_frame)
        ov_lay.addWidget(self.sec_view)

        # 3. DIAGNOSTICS section
        self.sec_diagnostics = _CollapsibleEDASection("DIAGNOSTICS", expanded=True, parent=self.overview_page)
        diag_frame, diag_grid = _make_prop_grid_container(self.sec_diagnostics.body)
        self.health_btn = QPushButton("0 issues", diag_frame)
        self.health_btn.setObjectName("InspectorHealthBtn")
        self.health_btn.setFlat(True)
        self.health_btn.setMinimumWidth(0)
        self.health_btn.setFixedHeight(22)
        self.health_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.health_btn.setToolTip("Open Problems / Circuit Doctor panel (F8)")
        self.health_btn.clicked.connect(self.open_problems_requested.emit)
        _add_prop_row(diag_frame, diag_grid, 0, "Status", value_widget=self.health_btn)
        self.sec_diagnostics.body_layout.addWidget(diag_frame)
        ov_lay.addWidget(self.sec_diagnostics)

        # 4. Flat hairline SHORTCUTS accordion (collapsed by default)
        self.shortcuts_frame = QFrame(self.overview_page)
        self.shortcuts_frame.setObjectName("InspectorShortcutsFrame")
        self.shortcuts_frame.setMinimumWidth(0)
        sh_lay = QVBoxLayout(self.shortcuts_frame)
        sh_lay.setContentsMargins(0, 2, 0, 0)
        sh_lay.setSpacing(4)

        self.btn_shortcuts_toggle = QPushButton("▸ SHORTCUTS", self.shortcuts_frame)
        self.btn_shortcuts_toggle.setObjectName("InspectorSectionHeader")
        self.btn_shortcuts_toggle.setCheckable(True)
        self.btn_shortcuts_toggle.setChecked(False)
        self.btn_shortcuts_toggle.setFlat(True)
        self.btn_shortcuts_toggle.setMinimumWidth(0)
        self.btn_shortcuts_toggle.setFixedHeight(22)
        self.btn_shortcuts_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_shortcuts_toggle.toggled.connect(self._on_shortcuts_toggled)
        sh_lay.addWidget(self.btn_shortcuts_toggle)

        self.shortcuts_label = QLabel("", self.shortcuts_frame)
        self.shortcuts_label.setWordWrap(True)
        self.shortcuts_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.shortcuts_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.shortcuts_label.setVisible(False)
        sh_lay.addWidget(self.shortcuts_label)
        ov_lay.addWidget(self.shortcuts_frame)

        ov_lay.addStretch(1)
        self.stack.addWidget(self.overview_page)

    def _build_component_page(self) -> None:
        self.component_page = QWidget(self.stack)
        self.component_page.setMinimumWidth(0)
        cp_lay = QVBoxLayout(self.component_page)
        cp_lay.setContentsMargins(0, 0, 0, 0)
        cp_lay.setSpacing(6)

        # 1. Flat Header Strip (Designator + Type + tiny flat actions)
        self.comp_header_strip = QFrame(self.component_page)
        self.comp_header_strip.setObjectName("InspectorHeaderStrip")
        self.comp_header_strip.setMinimumWidth(0)
        hs_lay = QHBoxLayout(self.comp_header_strip)
        hs_lay.setContentsMargins(2, 2, 2, 4)
        hs_lay.setSpacing(4)

        self.comp_icon_lbl = QLabel(self.comp_header_strip)
        self.comp_icon_lbl.setFixedSize(28, 18)
        self.comp_icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hs_lay.addWidget(self.comp_icon_lbl)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(0)
        self.comp_designator_lbl = QLabel("R1", self.comp_header_strip)
        self.comp_designator_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.comp_type_lbl = QLabel("Resistor", self.comp_header_strip)
        self.comp_type_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        title_col.addWidget(self.comp_designator_lbl)
        title_col.addWidget(self.comp_type_lbl)
        hs_lay.addLayout(title_col, 1)

        self.btn_rotate_comp = QPushButton("Rot", self.comp_header_strip)
        self.btn_rotate_comp.setToolTip("Rotate 90° (Ctrl+R)")
        self.btn_flip_comp = QPushButton("Flip", self.comp_header_strip)
        self.btn_flip_comp.setToolTip("Flip horizontally (F)")
        self.btn_edit_comp = QPushButton("Edit...", self.comp_header_strip)
        self.btn_edit_comp.setToolTip("Open full component Properties dialog")
        for btn, sig in (
            (self.btn_rotate_comp, self.rotate_requested),
            (self.btn_flip_comp, self.flip_requested),
            (self.btn_edit_comp, self.edit_requested),
        ):
            btn.setObjectName("InspectorFlatToolBtn")
            btn.setMinimumWidth(0)
            btn.setFixedHeight(22)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(sig.emit)
            hs_lay.addWidget(btn)
        cp_lay.addWidget(self.comp_header_strip)

        # 2. Compact 1-line Stress / Diagnostic Alert Bar
        self.alert_card = QFrame(self.component_page)
        self.alert_card.setObjectName("InspectorAlertBar")
        al_lay = QVBoxLayout(self.alert_card)
        al_lay.setContentsMargins(6, 4, 6, 4)
        self.alert_label = QLabel("", self.alert_card)
        self.alert_label.setWordWrap(True)
        self.alert_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        al_lay.addWidget(self.alert_label)
        self.alert_card.hide()
        cp_lay.addWidget(self.alert_card)

        # 3. GENERAL Section (2-column grid + Model '...' / Edit Internals)
        self.sec_general = _CollapsibleEDASection("GENERAL", expanded=True, parent=self.component_page)
        gen_frame, gen_grid = _make_prop_grid_container(self.sec_general.body)
        self.gen_designator_val = _add_prop_row(gen_frame, gen_grid, 0, "Designator", initial_val="R1")
        self.gen_type_val = _add_prop_row(gen_frame, gen_grid, 1, "Type", initial_val="Resistor", monospace=False)

        model_cell = QWidget(gen_frame)
        mc_lay = QHBoxLayout(model_cell)
        mc_lay.setContentsMargins(0, 0, 0, 0)
        mc_lay.setSpacing(4)
        self.gen_model_val = QLabel("—", model_cell)
        self.gen_model_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.gen_model_val.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.btn_pick_part = QPushButton("...", model_cell)
        self.btn_pick_part.setObjectName("InspectorPickPartBtn")
        self.btn_pick_part.setFixedSize(24, 18)
        self.btn_pick_part.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pick_part.setToolTip("Pick real part from Component Database...")
        self.btn_pick_part.clicked.connect(self.pick_part_requested.emit)
        self.btn_pick_part.hide()
        mc_lay.addWidget(self.gen_model_val, 1)
        mc_lay.addWidget(self.btn_pick_part)
        _add_prop_row(gen_frame, gen_grid, 2, "Model / Part", value_widget=model_cell)
        self.gen_orient_val = _add_prop_row(gen_frame, gen_grid, 3, "Rotation", initial_val="0°")
        self.sec_general.body_layout.addWidget(gen_frame)

        self.btn_edit_chip_internals = QPushButton("Edit Chip Internals...", self.sec_general.body)
        self.btn_edit_chip_internals.setObjectName("InspectorFlatToolBtn")
        self.btn_edit_chip_internals.setFixedHeight(24)
        self.btn_edit_chip_internals.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_edit_chip_internals.clicked.connect(self.edit_chip_internals_requested.emit)
        self.btn_edit_chip_internals.hide()
        self.sec_general.body_layout.addWidget(self.btn_edit_chip_internals)
        cp_lay.addWidget(self.sec_general)

        # 4. PARAMETERS Section (Direct inline-editable 2-column Property Grid!)
        self.sec_params = _CollapsibleEDASection("PARAMETERS", expanded=True, parent=self.component_page)
        self.params_table = QTableWidget(0, 2, self.sec_params.body)
        self.params_table.setObjectName("InspectorPropGrid")
        self.params_table.verticalHeader().setVisible(False)
        self.params_table.horizontalHeader().setVisible(False)
        self.params_table.setShowGrid(True)
        self.params_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.params_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.params_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        phdr = self.params_table.horizontalHeader()
        phdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        phdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.params_table.itemChanged.connect(self._on_param_item_changed)
        self.sec_params.body_layout.addWidget(self.params_table)
        cp_lay.addWidget(self.sec_params)

        # 5. OPERATING POINT Section (Clean monospace 2-column values)
        self.sec_op = _CollapsibleEDASection("OPERATING POINT", expanded=True, parent=self.component_page)
        op_frame, op_grid = _make_prop_grid_container(self.sec_op.body)
        self.val_v = _add_prop_row(op_frame, op_grid, 0, "Voltage", initial_val="0 V")
        self.val_i = _add_prop_row(op_frame, op_grid, 1, "Current", initial_val="0 A")
        self.val_p = _add_prop_row(op_frame, op_grid, 2, "Power", initial_val="0 W")
        self.sec_op.body_layout.addWidget(op_frame)

        self.notes_label = QLabel("", self.sec_op.body)
        self.notes_label.setWordWrap(True)
        self.notes_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.notes_label.hide()
        self.sec_op.body_layout.addWidget(self.notes_label)

        self.terminals_label = QLabel("", self.sec_op.body)
        self.terminals_label.setWordWrap(True)
        self.terminals_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.sec_op.body_layout.addWidget(self.terminals_label)
        cp_lay.addWidget(self.sec_op)

        # 6. PIN VOLTAGES Section (for CustomChip)
        self.sec_pins = _CollapsibleEDASection("PIN VOLTAGES", expanded=True, parent=self.component_page)
        self.chip_pin_table = QTableWidget(0, 3, self.sec_pins.body)
        self.chip_pin_table.setObjectName("InspectorChipPinTable")
        self.chip_pin_table.setHorizontalHeaderLabels(["Pin", "Name", "Voltage"])
        self.chip_pin_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.chip_pin_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.chip_pin_table.verticalHeader().setVisible(False)
        self.chip_pin_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.chip_pin_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.chip_pin_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.chip_pin_table.setMaximumHeight(160)
        self.sec_pins.body_layout.addWidget(self.chip_pin_table)
        self.sec_pins.hide()
        cp_lay.addWidget(self.sec_pins)

        cp_lay.addStretch(1)
        self.stack.addWidget(self.component_page)

    # ------------------------------------------------------------------
    # Slots & Public Update API
    # ------------------------------------------------------------------

    def _on_shortcuts_toggled(self, checked: bool) -> None:
        arrow = "▾" if checked else "▸"
        self.btn_shortcuts_toggle.setText(f"{arrow} SHORTCUTS")
        self.shortcuts_label.setVisible(bool(checked))

    def set_shortcuts_text(self, text: str) -> None:
        self.shortcuts_label.setText(text)

    def show_overview(self) -> None:
        self._current_item = None
        self.stack.setCurrentWidget(self.overview_page)

    def update_overview(
        self,
        *,
        component_count: int,
        wire_count: int,
        net_count: int,
        sim_state_label: str,
        sim_state_role: str,
        error_count: int,
        warning_count: int,
        circuit_name: str = "Untitled",
        theme_name: str = "",
        grid_visible: bool = True,
    ) -> None:
        self.doc_name_val.setText(circuit_name or "Untitled")
        self.tile_components_val.setText(str(component_count))
        self.tile_wires_val.setText(str(wire_count))
        self.tile_nets_val.setText(str(net_count))
        self.tile_sim_status_val.setText(sim_state_label)
        self._sim_role = sim_state_role
        self._health_err_count = int(error_count)
        self._health_warn_count = int(warning_count)

        t_meta = THEME_REGISTRY.get(self._theme)
        self.view_theme_val.setText(theme_name or (t_meta.display_name if t_meta else self._theme.value))
        if self.grid_visible_cb.isChecked() != bool(grid_visible):
            self.grid_visible_cb.blockSignals(True)
            self.grid_visible_cb.setChecked(bool(grid_visible))
            self.grid_visible_cb.blockSignals(False)

        if error_count > 0 and warning_count > 0:
            h_txt = f"{error_count} err, {warning_count} warn — View Problems"
        elif error_count > 0:
            h_txt = f"{error_count} error(s) — View Problems"
        elif warning_count > 0:
            h_txt = f"{warning_count} warning(s) — View Problems"
        else:
            h_txt = "0 issues"
        self.health_btn.setText(h_txt)
        self._refresh_dynamic_accents()

    def _populate_parameters_table(self, item: ComponentItem) -> None:
        comp = item.component
        params = comp.get_editable_parameters()
        self._param_defs_by_key = {p.key: p for p in params}
        self._populating_params = True
        try:
            self.params_table.setRowCount(len(params))
            mono_font = QFont("Consolas", 9)
            for row_idx, p in enumerate(params):
                self.params_table.setRowHeight(row_idx, 24)
                k_item = QTableWidgetItem(p.label)
                k_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                k_item.setData(Qt.ItemDataRole.UserRole, p.key)

                cur_val = comp.get_parameter_value(p.key)
                v_str = format_engineering_value(cur_val, p.unit)
                v_item = QTableWidgetItem(v_str)
                v_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                v_item.setFont(mono_font)
                v_item.setData(Qt.ItemDataRole.UserRole, p.key)
                v_item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsEditable
                )
                self.params_table.setItem(row_idx, 0, k_item)
                self.params_table.setItem(row_idx, 1, v_item)
            if params:
                self.params_table.setFixedHeight(len(params) * 24 + 2)
                self.sec_params.show()
            else:
                self.sec_params.hide()
        finally:
            self._populating_params = False

    def _validate_param_value(self, param: ComponentParameter, val: float) -> float | None:
        if not param.allow_zero and abs(val) < 1e-18:
            return None
        if not param.allow_negative and val < 0.0:
            return None
        if param.min_value is not None and val < float(param.min_value):
            return None
        if param.max_value is not None and val > float(param.max_value):
            return None
        return float(val)

    def _on_param_item_changed(self, item: QTableWidgetItem) -> None:
        if self._populating_params or item.column() != 1:
            return
        key = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if key:
            self.commit_inline_parameter_edit(key, item.text())

    def commit_inline_parameter_edit(self, key: str, raw_text: str) -> bool:
        """Parse engineering value / expression (`4.7k`, `1000 + 500`) and emit `parameter_edited`."""
        param = self._param_defs_by_key.get(key)
        comp_item = self._current_item
        if param is None or comp_item is None:
            return False

        row_idx = -1
        for r in range(self.params_table.rowCount()):
            c0 = self.params_table.item(r, 0)
            if c0 is not None and str(c0.data(Qt.ItemDataRole.UserRole) or "") == key:
                row_idx = r
                break

        def _revert() -> None:
            if row_idx >= 0:
                self._populating_params = True
                try:
                    cur = comp_item.component.get_parameter_value(key)
                    cell = self.params_table.item(row_idx, 1)
                    if cell is not None:
                        cell.setText(format_engineering_value(cur, param.unit))
                finally:
                    self._populating_params = False

        try:
            parsed = parse_engineering_expression(raw_text)
        except ValueError:
            _revert()
            return False

        valid = self._validate_param_value(param, parsed)
        if valid is None:
            _revert()
            return False

        if row_idx >= 0:
            self._populating_params = True
            try:
                cell = self.params_table.item(row_idx, 1)
                if cell is not None:
                    cell.setText(format_engineering_value(valid, param.unit))
            finally:
                self._populating_params = False

        self.parameter_edited.emit(key, valid)
        return True

    def update_component(
        self,
        item: ComponentItem,
        *,
        value_summary: str,
        v_text: str,
        i_text: str,
        p_text: str,
        extra_notes: list[str],
        terminal_rows: list[str],
        source_kind: str,
        icon: QIcon,
    ) -> None:
        self._current_item = item
        comp = item.component
        meta = item.metadata
        self.stack.setCurrentWidget(self.component_page)

        if not icon.isNull():
            self.comp_icon_lbl.setPixmap(icon.pixmap(QSize(28, 16), 2.0))
        else:
            self.comp_icon_lbl.clear()

        self.comp_designator_lbl.setText(comp.name)
        self.comp_type_lbl.setText(f"{meta.display_name} · {comp.component_type}")

        self.gen_designator_val.setText(comp.name)
        self.gen_type_val.setText(meta.display_name)
        model_txt = str(getattr(comp, "model_name", "") or "").strip() or (value_summary or "—")
        if comp.component_type == "custom_chip" and hasattr(comp, "definition"):
            is_spice = getattr(comp.definition, "backend", "ohmbench") == "spice_subckt"  # type: ignore[attr-defined]
            model_txt = f"{comp.definition.name}{' [SPICE]' if is_spice else ''}"  # type: ignore[attr-defined]
        self.gen_model_val.setText(model_txt)
        self.btn_pick_part.setVisible(comp.component_type in _PART_DB_ELIGIBLE_TYPES)

        flip_txt = "Flipped" if item.flipped_h else "Normal"
        self.gen_orient_val.setText(f"{item.rotation_deg}° · {flip_txt}")

        self._populate_parameters_table(item)

        self.val_v.setText(v_text)
        self.val_i.setText(i_text)
        self.val_p.setText(p_text)

        if extra_notes:
            self.notes_label.setText("\n".join(extra_notes))
            self.notes_label.show()
        else:
            self.notes_label.clear()
            self.notes_label.hide()

        if terminal_rows:
            self.terminals_label.setText("\n".join(terminal_rows))
            self.terminals_label.show()
        else:
            self.terminals_label.clear()
            self.terminals_label.hide()

        if comp.component_type == "custom_chip" and hasattr(comp, "pin_voltage_rows"):
            rows = comp.pin_voltage_rows()  # type: ignore[attr-defined]
            self.chip_pin_table.setRowCount(len(rows))
            for r_idx, (pnum, pname, pvolt) in enumerate(rows):
                self.chip_pin_table.setRowHeight(r_idx, 22)
                v_str = "--" if pvolt is None else f"{float(pvolt):.3g} V"
                self.chip_pin_table.setItem(r_idx, 0, QTableWidgetItem(str(pnum)))
                self.chip_pin_table.setItem(r_idx, 1, QTableWidgetItem(str(pname)))
                v_it = QTableWidgetItem(v_str)
                v_it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.chip_pin_table.setItem(r_idx, 2, v_it)
            is_spice = (
                hasattr(comp, "definition")
                and getattr(comp.definition, "backend", "ohmbench") == "spice_subckt"  # type: ignore[attr-defined]
            )
            self.btn_edit_chip_internals.setText(
                "View / Edit SPICE .SUBCKT..." if is_spice else "Edit Chip Internals..."
            )
            self.btn_edit_chip_internals.show()
            self.sec_pins.show()
            self.chip_pin_table.show()
        else:
            self.btn_edit_chip_internals.hide()
            self.sec_pins.hide()
            self.chip_pin_table.hide()
            self.chip_pin_table.setRowCount(0)

        # Compact 1-line Stress / Diagnostic Alert Bar
        tp = get_theme_palette(self._theme)
        is_dark = tp.is_dark
        red_fg = "#FF6B6B" if is_dark else "#CF222E"
        amber_fg = "#D29922" if is_dark else "#9A6700"

        alert_parts: list[str] = []
        severity = ""
        if item.stress_level == "overload" and item.stress_reason:
            alert_parts.append(f"⚠ {item.stress_reason}")
            severity = "error"
        elif item.stress_level == "warning" and item.stress_reason:
            alert_parts.append(f"⚠ {item.stress_reason}")
            severity = "warning"
        if item.diagnostic_message:
            alert_parts.append(item.diagnostic_message)
            if not severity:
                severity = "error"

        if alert_parts:
            self.alert_label.setText(" · ".join(alert_parts))
            border_c = red_fg if severity == "error" else amber_fg
            bg_rgba = "rgba(248, 81, 73, 0.12)" if severity == "error" else "rgba(210, 153, 34, 0.12)"
            self.alert_card.setStyleSheet(
                f"QFrame#InspectorAlertBar {{ background-color: {bg_rgba}; "
                f"border: 1px solid {border_c}; border-radius: 2px; }}"
            )
            self.alert_label.setStyleSheet(
                f"color: {border_c}; font-weight: 600; font-size: 8.5pt;"
            )
            self.alert_card.show()
        else:
            self.alert_card.hide()

    def set_theme(self, theme: ThemeMode | str) -> None:
        self._theme = resolve_theme_mode(theme)
        tp = get_theme_palette(self._theme)
        muted = tp.ui_text_muted
        text_fg = tp.ui_text
        border = tp.ui_border
        panel_bg = tp.ui_bg_panel
        card_bg = tp.ui_bg_card

        self.setStyleSheet(
            f"""
            QPushButton#InspectorSectionHeader {{
                text-align: left;
                font-weight: 700;
                font-size: 8pt;
                letter-spacing: 0.5px;
                padding: 2px 2px;
                border: none;
                border-bottom: 1px solid {border};
                border-radius: 0px;
                background: transparent;
                color: {muted};
            }}
            QPushButton#InspectorSectionHeader:hover {{
                color: {text_fg};
            }}
            QFrame#InspectorPropGrid {{
                background-color: {card_bg};
                border: 1px solid {border};
                border-radius: 2px;
            }}
            QFrame#InspectorCellKey {{
                background-color: {panel_bg};
                border-right: 1px solid {border};
                border-bottom: 1px solid {border};
            }}
            QFrame#InspectorCellVal {{
                background-color: {card_bg};
                border-bottom: 1px solid {border};
            }}
            QLabel[kvKey="true"] {{
                color: {muted};
                font-size: 8.5pt;
                font-weight: 600;
                background: transparent;
            }}
            QLabel[propValue="true"] {{
                color: {text_fg};
                font-size: 9pt;
                background: transparent;
            }}
            QLabel[mono="true"] {{
                font-family: Consolas, "Cascadia Mono", monospace;
            }}
            QTableWidget#InspectorPropGrid, QTableWidget#InspectorChipPinTable {{
                background-color: {card_bg};
                color: {text_fg};
                gridline-color: {border};
                border: 1px solid {border};
                border-radius: 2px;
                font-size: 8.5pt;
            }}
            QPushButton#InspectorFlatToolBtn, QPushButton#InspectorPickPartBtn {{
                background-color: {panel_bg};
                color: {text_fg};
                border: 1px solid {border};
                border-radius: 2px;
                padding: 1px 6px;
                font-size: 8.5pt;
            }}
            QPushButton#InspectorFlatToolBtn:hover, QPushButton#InspectorPickPartBtn:hover {{
                border: 1px solid {tp.accent};
            }}
            """
        )
        self.comp_designator_lbl.setStyleSheet(
            f"color: {text_fg}; font-size: 11pt; font-weight: 700; background: transparent;"
        )
        self.comp_type_lbl.setStyleSheet(
            f"color: {muted}; font-size: 8.5pt; background: transparent;"
        )
        self.gen_model_val.setStyleSheet(
            f"color: {tp.accent}; font-weight: 600; font-size: 8.5pt; background: transparent;"
        )
        self.notes_label.setStyleSheet(
            f"color: {muted}; font-size: 8pt; padding-top: 2px; background: transparent;"
        )
        self.terminals_label.setStyleSheet(
            f"color: {muted}; font-size: 8pt; padding-top: 2px; background: transparent;"
        )
        self.shortcuts_label.setStyleSheet(
            f"color: {muted}; font-size: 8pt; background: transparent;"
        )
        self._refresh_dynamic_accents()

    def _refresh_dynamic_accents(self) -> None:
        tp = get_theme_palette(self._theme)
        is_dark = tp.is_dark
        green_fg = "#3FB950" if is_dark else "#1A7F37"
        amber_fg = "#D29922" if is_dark else "#9A6700"
        red_fg = "#FF6B6B" if is_dark else "#CF222E"
        text_fg = tp.ui_text
        muted = tp.ui_text_muted

        if self._sim_role == "running":
            sim_c = green_fg
        elif self._sim_role == "paused":
            sim_c = amber_fg
        elif self._sim_role == "error":
            sim_c = red_fg
        else:
            sim_c = text_fg
        self.tile_sim_status_val.setStyleSheet(
            f"color: {sim_c}; font-weight: 700; font-size: 9pt; "
            "font-family: Consolas, monospace; background: transparent;"
        )

        for lbl in (self.val_v, self.val_i, self.val_p):
            lbl.setStyleSheet(
                f"color: {text_fg}; font-size: 9pt; font-weight: 600; "
                "font-family: Consolas, monospace; background: transparent;"
            )

        if self._health_err_count > 0:
            hc = red_fg
        elif self._health_warn_count > 0:
            hc = amber_fg
        else:
            hc = muted
        self.health_btn.setStyleSheet(
            f"QPushButton#InspectorHealthBtn {{ background: transparent; border: none; "
            f"padding: 1px 2px; text-align: right; color: {hc}; font-weight: 600; font-size: 8.5pt; }}"
            f"QPushButton#InspectorHealthBtn:hover {{ text-decoration: underline; color: {tp.accent}; }}"
        )
