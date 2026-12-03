"""Modern card-based Workbench Inspector & Empty-State Circuit Overview dock (Qt 6, Zero QSlider)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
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

from circuitsim.app.themes import ThemeMode, get_theme_palette, resolve_theme_mode
from circuitsim.app.ui_icons import make_ui_icon

if TYPE_CHECKING:
    from circuitsim.canvas.component_item import ComponentItem


def _make_section_title(text: str, parent: QWidget) -> QLabel:
    lbl = QLabel(text, parent)
    lbl.setObjectName("InspectorSectionTitle")
    lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return lbl


def _make_metric_tile(
    title: str, initial_val: str, parent: QWidget
) -> tuple[QFrame, QLabel]:
    tile = QFrame(parent)
    tile.setObjectName("InspectorMetricTile")
    lay = QVBoxLayout(tile)
    lay.setContentsMargins(8, 6, 8, 6)
    lay.setSpacing(2)

    t_lbl = QLabel(title, tile)
    t_lbl.setProperty("metricTitle", True)
    t_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    v_lbl = QLabel(initial_val, tile)
    v_lbl.setProperty("metricValue", True)
    v_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    lay.addWidget(t_lbl)
    lay.addWidget(v_lbl)
    return tile, v_lbl


class WorkbenchInspectorWidget(QWidget):
    """Right-hand dock body alternating between Circuit Overview and Selected Component Inspector.

    Invariant G2: strictly NO `QSlider` anywhere inside the inspector dock.
    """

    open_problems_requested = Signal()
    quick_place_requested = Signal()
    bom_requested = Signal()
    calculators_requested = Signal()
    report_requested = Signal()
    edit_requested = Signal()
    rotate_requested = Signal()
    flip_requested = Signal()
    edit_chip_internals_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("WorkbenchInspector")
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._theme: ThemeMode = ThemeMode.DARK
        self._health_err_count: int = 0
        self._health_warn_count: int = 0
        self._sim_role: str = "stopped"

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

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
        ov_lay.setSpacing(8)

        # 1. Circuit Summary Card (2x2 tiles)
        self.summary_card = QFrame(self.overview_page)
        self.summary_card.setObjectName("InspectorCard")
        sc_lay = QVBoxLayout(self.summary_card)
        sc_lay.setContentsMargins(10, 8, 10, 10)
        sc_lay.setSpacing(6)
        sc_lay.addWidget(_make_section_title("CIRCUIT OVERVIEW", self.summary_card))

        grid = QGridLayout()
        grid.setSpacing(6)
        self.tile_components, self.tile_components_val = _make_metric_tile(
            "Components", "0", self.summary_card
        )
        self.tile_wires, self.tile_wires_val = _make_metric_tile(
            "Wires", "0", self.summary_card
        )
        self.tile_nets, self.tile_nets_val = _make_metric_tile(
            "Nets", "0", self.summary_card
        )
        self.tile_sim_status, self.tile_sim_status_val = _make_metric_tile(
            "Sim Status", "Stopped", self.summary_card
        )
        grid.addWidget(self.tile_components, 0, 0)
        grid.addWidget(self.tile_wires, 0, 1)
        grid.addWidget(self.tile_nets, 1, 0)
        grid.addWidget(self.tile_sim_status, 1, 1)
        sc_lay.addLayout(grid)
        ov_lay.addWidget(self.summary_card)

        # 2. Live Circuit Health Button
        self.health_btn = QPushButton("✓ 0 problems — Circuit Ready", self.overview_page)
        self.health_btn.setObjectName("InspectorHealthBtn")
        self.health_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.health_btn.setToolTip("Open Problems / Circuit Doctor panel (F8)")
        self.health_btn.setMinimumHeight(32)
        self.health_btn.clicked.connect(self.open_problems_requested.emit)
        ov_lay.addWidget(self.health_btn)

        # 3. Quick Actions 2x2 Card
        self.actions_card = QFrame(self.overview_page)
        self.actions_card.setObjectName("InspectorCard")
        ac_lay = QVBoxLayout(self.actions_card)
        ac_lay.setContentsMargins(10, 8, 10, 10)
        ac_lay.setSpacing(6)
        ac_lay.addWidget(_make_section_title("QUICK ACTIONS", self.actions_card))

        btn_grid = QGridLayout()
        btn_grid.setSpacing(6)
        self.btn_quick_place = QPushButton("Quick Place", self.actions_card)
        self.btn_bom = QPushButton("Auto BOM", self.actions_card)
        self.btn_calculators = QPushButton("Calculators", self.actions_card)
        self.btn_report = QPushButton("Clean Report", self.actions_card)
        for btn, sig in (
            (self.btn_quick_place, self.quick_place_requested),
            (self.btn_bom, self.bom_requested),
            (self.btn_calculators, self.calculators_requested),
            (self.btn_report, self.report_requested),
        ):
            btn.setMinimumWidth(0)
            btn.setMinimumHeight(28)
            btn.setIconSize(QSize(14, 14))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(sig.emit)

        self.btn_quick_place.setToolTip("Open Quick Place search popup (Space)")
        self.btn_bom.setToolTip("Open Bill of Materials table")
        self.btn_calculators.setToolTip("Open EE Pocket Calculators")
        self.btn_report.setToolTip("Export clean white-paper schematic for lab reports")

        btn_grid.addWidget(self.btn_quick_place, 0, 0)
        btn_grid.addWidget(self.btn_bom, 0, 1)
        btn_grid.addWidget(self.btn_calculators, 1, 0)
        btn_grid.addWidget(self.btn_report, 1, 1)
        ac_lay.addLayout(btn_grid)
        ov_lay.addWidget(self.actions_card)

        # 4. Collapsible Shortcuts Accordion (collapsed by default)
        self.shortcuts_card = QFrame(self.overview_page)
        self.shortcuts_card.setObjectName("InspectorCard")
        sh_lay = QVBoxLayout(self.shortcuts_card)
        sh_lay.setContentsMargins(8, 6, 8, 6)
        sh_lay.setSpacing(6)

        self.btn_shortcuts_toggle = QPushButton(
            "▸ Keyboard & Mouse Shortcuts", self.shortcuts_card
        )
        self.btn_shortcuts_toggle.setObjectName("InspectorAccordionBtn")
        self.btn_shortcuts_toggle.setCheckable(True)
        self.btn_shortcuts_toggle.setChecked(False)
        self.btn_shortcuts_toggle.setFlat(True)
        self.btn_shortcuts_toggle.setMinimumWidth(0)
        self.btn_shortcuts_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_shortcuts_toggle.toggled.connect(self._on_shortcuts_toggled)
        sh_lay.addWidget(self.btn_shortcuts_toggle)

        self.shortcuts_label = QLabel("", self.shortcuts_card)
        self.shortcuts_label.setWordWrap(True)
        self.shortcuts_label.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
        )
        self.shortcuts_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.shortcuts_label.setVisible(False)
        sh_lay.addWidget(self.shortcuts_label)
        ov_lay.addWidget(self.shortcuts_card)

        ov_lay.addStretch(1)
        self.stack.addWidget(self.overview_page)

    def _build_component_page(self) -> None:
        self.component_page = QWidget(self.stack)
        self.component_page.setMinimumWidth(0)
        cp_lay = QVBoxLayout(self.component_page)
        cp_lay.setContentsMargins(0, 0, 0, 0)
        cp_lay.setSpacing(8)

        # 1. Header Card + Action Strip (Edit..., Rotate, Flip - zero QSlider)
        self.comp_header_card = QFrame(self.component_page)
        self.comp_header_card.setObjectName("InspectorCard")
        hd_lay = QVBoxLayout(self.comp_header_card)
        hd_lay.setContentsMargins(10, 8, 10, 10)
        hd_lay.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.comp_icon_lbl = QLabel(self.comp_header_card)
        self.comp_icon_lbl.setFixedSize(42, 26)
        self.comp_icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top_row.addWidget(self.comp_icon_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self.comp_designator_lbl = QLabel("R1", self.comp_header_card)
        self.comp_designator_lbl.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.comp_type_lbl = QLabel("Resistor", self.comp_header_card)
        self.comp_type_lbl.setWordWrap(True)
        self.comp_type_lbl.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        title_col.addWidget(self.comp_designator_lbl)
        title_col.addWidget(self.comp_type_lbl)
        top_row.addLayout(title_col, 1)
        hd_lay.addLayout(top_row)

        act_row = QHBoxLayout()
        act_row.setSpacing(5)
        self.btn_edit_comp = QPushButton("Edit...", self.comp_header_card)
        self.btn_rotate_comp = QPushButton("Rotate", self.comp_header_card)
        self.btn_flip_comp = QPushButton("Flip", self.comp_header_card)
        for btn, sig in (
            (self.btn_edit_comp, self.edit_requested),
            (self.btn_rotate_comp, self.rotate_requested),
            (self.btn_flip_comp, self.flip_requested),
        ):
            btn.setMinimumWidth(0)
            btn.setMinimumHeight(25)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(sig.emit)
            act_row.addWidget(btn)
        hd_lay.addLayout(act_row)
        cp_lay.addWidget(self.comp_header_card)

        # 2. Stress / Diagnostic Alert Card
        self.alert_card = QFrame(self.component_page)
        self.alert_card.setObjectName("InspectorAlertCard")
        al_lay = QVBoxLayout(self.alert_card)
        al_lay.setContentsMargins(10, 8, 10, 8)
        self.alert_label = QLabel("", self.alert_card)
        self.alert_label.setWordWrap(True)
        self.alert_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        al_lay.addWidget(self.alert_label)
        self.alert_card.hide()
        cp_lay.addWidget(self.alert_card)

        # 3. Parameters Card (read-only metadata & values)
        self.params_card = QFrame(self.component_page)
        self.params_card.setObjectName("InspectorCard")
        pm_lay = QVBoxLayout(self.params_card)
        pm_lay.setContentsMargins(10, 8, 10, 10)
        pm_lay.setSpacing(6)
        pm_lay.addWidget(_make_section_title("PARAMETERS", self.params_card))

        pgrid = QGridLayout()
        pgrid.setHorizontalSpacing(8)
        pgrid.setVerticalSpacing(4)
        pgrid.setColumnStretch(1, 1)

        def _add_kv(row: int, label_text: str) -> QLabel:
            k_lbl = QLabel(label_text, self.params_card)
            k_lbl.setProperty("kvKey", True)
            v_lbl = QLabel("—", self.params_card)
            v_lbl.setWordWrap(True)
            v_lbl.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
            )
            pgrid.addWidget(k_lbl, row, 0, Qt.AlignmentFlag.AlignTop)
            pgrid.addWidget(v_lbl, row, 1)
            return v_lbl

        self.param_value_lbl = _add_kv(0, "Value")
        self.param_category_lbl = _add_kv(1, "Category")
        self.param_pos_lbl = _add_kv(2, "Position")
        self.param_orient_lbl = _add_kv(3, "Transform")
        self.param_symbol_lbl = _add_kv(4, "Symbol")
        pm_lay.addLayout(pgrid)
        cp_lay.addWidget(self.params_card)

        # 4. Live Telemetry & Terminals Card
        self.telemetry_card = QFrame(self.component_page)
        self.telemetry_card.setObjectName("InspectorCard")
        tm_lay = QVBoxLayout(self.telemetry_card)
        tm_lay.setContentsMargins(10, 8, 10, 10)
        tm_lay.setSpacing(6)
        tm_lay.addWidget(_make_section_title("LIVE TELEMETRY", self.telemetry_card))

        metrics_row = QGridLayout()
        metrics_row.setSpacing(5)
        self.tile_v, self.val_v = _make_metric_tile("Voltage", "0 V", self.telemetry_card)
        self.tile_i, self.val_i = _make_metric_tile("Current", "0 A", self.telemetry_card)
        self.tile_p, self.val_p = _make_metric_tile("Power", "0 W", self.telemetry_card)
        metrics_row.addWidget(self.tile_v, 0, 0)
        metrics_row.addWidget(self.tile_i, 0, 1)
        metrics_row.addWidget(self.tile_p, 1, 0, 1, 2)
        tm_lay.addLayout(metrics_row)

        self.notes_label = QLabel("", self.telemetry_card)
        self.notes_label.setWordWrap(True)
        self.notes_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.notes_label.hide()
        tm_lay.addWidget(self.notes_label)

        self.terminals_label = QLabel("", self.telemetry_card)
        self.terminals_label.setWordWrap(True)
        self.terminals_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        tm_lay.addWidget(self.terminals_label)

        self.btn_edit_chip_internals = QPushButton("Edit Chip Internals...", self.telemetry_card)
        self.btn_edit_chip_internals.setObjectName("InspectorEditChipBtn")
        self.btn_edit_chip_internals.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_edit_chip_internals.clicked.connect(self.edit_chip_internals_requested.emit)
        self.btn_edit_chip_internals.hide()
        tm_lay.addWidget(self.btn_edit_chip_internals)

        self.chip_pin_table = QTableWidget(0, 3, self.telemetry_card)
        self.chip_pin_table.setObjectName("InspectorChipPinTable")
        self.chip_pin_table.setHorizontalHeaderLabels(["Pin", "Name", "Voltage"])
        self.chip_pin_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.chip_pin_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.chip_pin_table.verticalHeader().setVisible(False)
        self.chip_pin_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.chip_pin_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.chip_pin_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.chip_pin_table.setMaximumHeight(160)
        self.chip_pin_table.hide()
        tm_lay.addWidget(self.chip_pin_table)
        cp_lay.addWidget(self.telemetry_card)

        cp_lay.addStretch(1)
        self.stack.addWidget(self.component_page)

    # ------------------------------------------------------------------
    # Slots & Public Update API
    # ------------------------------------------------------------------

    def _on_shortcuts_toggled(self, checked: bool) -> None:
        arrow = "▾" if checked else "▸"
        self.btn_shortcuts_toggle.setText(f"{arrow} Keyboard & Mouse Shortcuts")
        self.shortcuts_label.setVisible(bool(checked))

    def set_shortcuts_text(self, text: str) -> None:
        self.shortcuts_label.setText(text)

    def show_overview(self) -> None:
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
    ) -> None:
        self.tile_components_val.setText(str(component_count))
        self.tile_wires_val.setText(str(wire_count))
        self.tile_nets_val.setText(str(net_count))
        self.tile_sim_status_val.setText(sim_state_label)
        self._sim_role = sim_state_role
        self._health_err_count = int(error_count)
        self._health_warn_count = int(warning_count)

        if error_count > 0 and warning_count > 0:
            h_txt = f"⛔ {error_count} error(s) · {warning_count} warning(s)"
        elif error_count > 0:
            h_txt = f"⛔ {error_count} error(s) — Open Problems"
        elif warning_count > 0:
            h_txt = f"⚠ {warning_count} warning(s) — Review"
        else:
            h_txt = "✓ 0 problems — Circuit Ready"
        self.health_btn.setText(h_txt)
        self._refresh_dynamic_accents()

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
        comp = item.component
        meta = item.metadata
        self.stack.setCurrentWidget(self.component_page)

        if not icon.isNull():
            self.comp_icon_lbl.setPixmap(icon.pixmap(QSize(40, 22), 2.0))
        else:
            self.comp_icon_lbl.clear()

        self.comp_designator_lbl.setText(comp.name)
        self.comp_type_lbl.setText(f"{meta.display_name} ({comp.component_type})")

        flip_txt = "Flipped" if item.flipped_h else "Normal"
        self.param_value_lbl.setText(value_summary or "—")
        self.param_category_lbl.setText(meta.category)
        self.param_pos_lbl.setText(
            f"({int(item.pos().x())}, {int(item.pos().y())}) px"
        )
        self.param_orient_lbl.setText(f"{item.rotation_deg}° · {flip_txt}")
        self.param_symbol_lbl.setText(source_kind)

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
            self.terminals_label.setText("Terminals & Nets:\n" + "\n".join(terminal_rows))
            self.terminals_label.show()
        else:
            self.terminals_label.clear()
            self.terminals_label.hide()

        if comp.component_type == "custom_chip" and hasattr(comp, "pin_voltage_rows"):
            rows = comp.pin_voltage_rows()  # type: ignore[attr-defined]
            self.chip_pin_table.setRowCount(len(rows))
            for r_idx, (pnum, pname, pvolt) in enumerate(rows):
                v_str = "--" if pvolt is None else f"{float(pvolt):.3g} V"
                self.chip_pin_table.setItem(r_idx, 0, QTableWidgetItem(str(pnum)))
                self.chip_pin_table.setItem(r_idx, 1, QTableWidgetItem(str(pname)))
                self.chip_pin_table.setItem(r_idx, 2, QTableWidgetItem(v_str))
            self.btn_edit_chip_internals.show()
            self.chip_pin_table.show()
        else:
            self.btn_edit_chip_internals.hide()
            self.chip_pin_table.hide()
            self.chip_pin_table.setRowCount(0)

        # Stress / diagnostic banner
        tp = get_theme_palette(self._theme)
        is_dark = tp.is_dark
        red_fg = "#FF6B6B" if is_dark else "#CF222E"
        amber_fg = "#D29922" if is_dark else "#9A6700"

        alert_parts: list[str] = []
        severity = ""
        if item.stress_level == "overload" and item.stress_reason:
            alert_parts.append(f"⚠️ OVERLOAD: {item.stress_reason}")
            severity = "error"
        elif item.stress_level == "warning" and item.stress_reason:
            alert_parts.append(f"⚠️ DERATING WARNING: {item.stress_reason}")
            severity = "warning"
        if item.diagnostic_message:
            alert_parts.append(f"Diagnostic: {item.diagnostic_message}")
            if not severity:
                severity = "error"

        if alert_parts:
            self.alert_label.setText("\n".join(alert_parts))
            border_c = red_fg if severity == "error" else amber_fg
            bg_rgba = (
                "rgba(248, 81, 73, 0.14)"
                if severity == "error"
                else "rgba(210, 153, 34, 0.14)"
            )
            self.alert_card.setStyleSheet(
                f"QFrame#InspectorAlertCard {{ background-color: {bg_rgba}; "
                f"border: 1px solid {border_c}; border-radius: 8px; }}"
            )
            self.alert_label.setStyleSheet(
                f"color: {border_c}; font-weight: 600; font-size: 9pt;"
            )
            self.alert_card.show()
        else:
            self.alert_card.hide()

    def set_theme(self, theme: ThemeMode | str) -> None:
        self._theme = resolve_theme_mode(theme)
        tp = get_theme_palette(self._theme)
        fg = tp.symbol_stroke
        self.btn_quick_place.setIcon(make_ui_icon("search", tp.accent, size=14))
        self.btn_bom.setIcon(make_ui_icon("bom", fg, size=14))
        self.btn_calculators.setIcon(make_ui_icon("calculators", fg, size=14))
        self.btn_report.setIcon(make_ui_icon("report", fg, size=14))

        muted = tp.ui_text_muted
        text_fg = tp.ui_text
        self.setStyleSheet(
            f"""
            QLabel#InspectorSectionTitle {{
                color: {muted};
                font-size: 8pt;
                font-weight: 700;
                letter-spacing: 0.6px;
                background: transparent;
            }}
            QLabel[metricTitle="true"] {{
                color: {muted};
                font-size: 8pt;
                background: transparent;
            }}
            QLabel[metricValue="true"] {{
                color: {text_fg};
                font-size: 11pt;
                font-weight: 700;
                background: transparent;
            }}
            QLabel[kvKey="true"] {{
                color: {muted};
                font-size: 9pt;
                font-weight: 600;
                background: transparent;
            }}
            QPushButton#InspectorAccordionBtn {{
                text-align: left;
                font-weight: 600;
                font-size: 9pt;
                padding: 4px 2px;
                border: none;
                background: transparent;
                color: {text_fg};
            }}
            QPushButton#InspectorAccordionBtn:hover {{
                color: {tp.accent};
            }}
            """
        )
        self.comp_designator_lbl.setStyleSheet(
            f"color: {text_fg}; font-size: 12pt; font-weight: 700; background: transparent;"
        )
        self.comp_type_lbl.setStyleSheet(
            f"color: {muted}; font-size: 9pt; background: transparent;"
        )
        self.param_value_lbl.setStyleSheet(
            f"color: {tp.accent}; font-weight: 700; background: transparent;"
        )
        self.notes_label.setStyleSheet(
            f"color: {muted}; font-size: 8.5pt; background: transparent;"
        )
        self.terminals_label.setStyleSheet(
            f"color: {text_fg}; font-size: 8.5pt; background: transparent;"
        )
        self.shortcuts_label.setStyleSheet(
            f"color: {muted}; font-size: 8.5pt; background: transparent;"
        )
        for btn in (
            self.btn_quick_place,
            self.btn_bom,
            self.btn_calculators,
            self.btn_report,
        ):
            btn.setStyleSheet("padding: 4px 4px; font-size: 9pt;")
        for btn in (self.btn_edit_comp, self.btn_rotate_comp, self.btn_flip_comp):
            btn.setStyleSheet("padding: 3px 6px; font-size: 9pt;")
        self._refresh_dynamic_accents()

    def _refresh_dynamic_accents(self) -> None:
        tp = get_theme_palette(self._theme)
        is_dark = tp.is_dark
        green_fg = "#3FB950" if is_dark else "#1A7F37"
        amber_fg = "#D29922" if is_dark else "#9A6700"
        red_fg = "#FF6B6B" if is_dark else "#CF222E"
        blue_fg = tp.accent
        muted = tp.ui_text_muted

        # Sim status tile
        if self._sim_role == "running":
            sim_c = green_fg
        elif self._sim_role == "paused":
            sim_c = amber_fg
        elif self._sim_role == "error":
            sim_c = red_fg
        else:
            sim_c = muted
        self.tile_sim_status_val.setStyleSheet(
            f"color: {sim_c}; font-size: 10pt; font-weight: 700; background: transparent;"
        )

        # Telemetry accents
        self.val_v.setStyleSheet(
            f"color: {blue_fg}; font-size: 10.5pt; font-weight: 700; background: transparent;"
        )
        self.val_i.setStyleSheet(
            f"color: {green_fg}; font-size: 10.5pt; font-weight: 700; background: transparent;"
        )
        self.val_p.setStyleSheet(
            f"color: {amber_fg}; font-size: 10.5pt; font-weight: 700; background: transparent;"
        )

        # Health button border/text accent
        if self._health_err_count > 0:
            hc = red_fg
            h_bg = "rgba(248, 81, 73, 0.12)"
        elif self._health_warn_count > 0:
            hc = amber_fg
            h_bg = "rgba(210, 153, 34, 0.12)"
        else:
            hc = green_fg
            h_bg = tp.ui_bg_card
        self.health_btn.setStyleSheet(
            f"QPushButton#InspectorHealthBtn {{ background-color: {h_bg}; "
            f"border: 1px solid {hc if (self._health_err_count + self._health_warn_count) > 0 else tp.ui_border}; "
            f"border-radius: 6px; padding: 6px 8px; text-align: left; "
            f"color: {hc}; font-weight: 600; font-size: 9pt; }}"
        )
