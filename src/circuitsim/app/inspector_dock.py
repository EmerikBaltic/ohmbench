"""Right-hand card-based Properties dock (Phase T3, Qt 6, strictly zero QSlider — G2)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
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

from circuitsim.app.themes import (
    THEME_ORDER,
    THEME_REGISTRY,
    ThemeMode,
    get_theme_palette,
    resolve_theme_mode,
)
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


class _AutoHeightStackedWidget(QStackedWidget):
    """QStackedWidget sizing tightly to its current page so overview doesn't stretch to component height."""

    def sizeHint(self) -> QSize:  # type: ignore[override]
        cur = self.currentWidget()
        return cur.sizeHint() if cur is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:  # type: ignore[override]
        cur = self.currentWidget()
        return cur.minimumSizeHint() if cur is not None else super().minimumSizeHint()


class _CollapsibleEDASection(QWidget):
    """Structured rounded card (`QFrame#InspectorCard`) with collapsible body & hairline divider."""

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
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Maximum)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.card = QFrame(self)
        self.card.setObjectName("InspectorCard")
        self.card.setMinimumWidth(0)
        self.card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Maximum)
        outer.addWidget(self.card)

        root = QVBoxLayout(self.card)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        self.header_btn = QPushButton(self.card)
        self.header_btn.setObjectName("InspectorSectionHeader")
        self.header_btn.setCheckable(True)
        self.header_btn.setChecked(expanded)
        self.header_btn.setFlat(True)
        self.header_btn.setMinimumWidth(0)
        self.header_btn.setFixedHeight(22)
        self.header_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        root.addWidget(self.header_btn)

        self.body = QWidget(self.card)
        self.body.setMinimumWidth(0)
        self.body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 2, 0, 0)
        self.body_layout.setSpacing(5)
        root.addWidget(self.body)

        self.header_btn.toggled.connect(self._on_toggled)
        self._on_toggled(expanded)

    def _on_toggled(self, checked: bool) -> None:
        arrow = "▾" if checked else "▸"
        self.header_btn.setText(f"{arrow} {self._title_base}")
        self.body.setVisible(bool(checked))
        self.updateGeometry()
        p = self.parentWidget()
        if p is not None:
            p.updateGeometry()


class ResistorColorBandWidget(QWidget):
    """Crisp QPainter 4-band IEC axial resistor color-code preview."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._resistance_ohm: float = 1000.0
        self._bands: list[tuple[str, str]] = []
        self._theme: ThemeMode = ThemeMode.DARK
        self.setFixedHeight(26)
        self.setMinimumWidth(96)
        self.set_resistance(1000.0)

    def set_theme(self, theme: ThemeMode) -> None:
        self._theme = theme
        self.update()

    def set_resistance(self, ohms: float) -> None:
        from circuitsim.engine.teaching_helpers import resistance_to_color_bands

        self._resistance_ohm = float(ohms)
        self._bands = resistance_to_color_bands(self._resistance_ohm, bands=4, tolerance_pct=5.0)
        names = " · ".join(name for name, _ in self._bands)
        self.setToolTip(f"4-band IEC color code: {names}")
        self.update()

    @property
    def bands(self) -> list[tuple[str, str]]:
        return list(self._bands)

    def paintEvent(self, event) -> None:
        _ = event
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tp = get_theme_palette(self._theme)

        w = float(self.width())
        h = float(self.height())
        cy = h * 0.5
        body_x = 12.0
        body_w = max(48.0, w - 24.0)
        body_h = 16.0
        body_rect = QRectF(body_x, cy - body_h * 0.5, body_w, body_h)

        # Axial leads
        p.setPen(QPen(QColor(tp.ui_text_muted), 1.6))
        p.drawLine(2, int(round(cy)), int(round(body_x)), int(round(cy)))
        p.drawLine(int(round(body_rect.right())), int(round(cy)), int(round(w - 2.0)), int(round(cy)))

        # Tan/beige ceramic resistor body with theme-safe outline
        p.setPen(QPen(QColor(tp.ui_border), 1.0))
        p.setBrush(QBrush(QColor("#E7D3AD")))
        p.drawRoundedRect(body_rect, 4.0, 4.0)

        # 4 crisp color bands
        band_x_fracs = (0.16, 0.34, 0.52, 0.78)
        band_w = max(4.5, body_w * 0.085)
        for idx, (_name, hex_col) in enumerate(self._bands[:4]):
            bx = body_x + body_w * band_x_fracs[idx]
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(QColor(hex_col)))
            p.drawRect(QRectF(bx, body_rect.top() + 1.0, band_w, body_h - 2.0))
        p.end()


def _make_prop_grid_container(parent: QWidget) -> tuple[QFrame, QGridLayout]:
    frame = QFrame(parent)
    frame.setObjectName("InspectorCardBodyGrid")
    frame.setMinimumWidth(0)
    frame.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    grid = QGridLayout(frame)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(8)
    grid.setVerticalSpacing(5)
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
    k_lbl = QLabel(label_text, frame)
    k_lbl.setProperty("kvKey", True)
    k_lbl.setMinimumHeight(22)
    k_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    v_lbl = QLabel(initial_val, frame)
    v_lbl.setProperty("propValue", True)
    v_lbl.setProperty("mono", bool(monospace))
    v_lbl.setMinimumHeight(22)
    v_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    v_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    grid.addWidget(k_lbl, row, 0)
    if value_widget is not None:
        grid.addWidget(value_widget, row, 1)
        v_lbl.hide()
    else:
        grid.addWidget(v_lbl, row, 1)
    return v_lbl


def _make_theme_swatch(bg: str, stroke: str, accent: str) -> QIcon:
    from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPixmap

    pm = QPixmap(14, 14)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QBrush(QColor(bg)))
    p.setPen(QPen(QColor(stroke), 1.2))
    p.drawRoundedRect(1, 1, 12, 12, 3, 3)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(accent)))
    p.drawEllipse(8, 3, 4, 4)
    p.end()
    return QIcon(pm)


class WorkbenchInspectorWidget(QWidget):
    """Right-hand card-based Properties dock (strictly zero `QSlider` — G2)."""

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
    solver_mode_selected = Signal(str)
    theme_mode_selected = Signal(str)
    symbol_standard_changed = Signal(str)
    wire_color_changed = Signal(str)
    led_color_changed = Signal(str)
    reset_fuse_requested = Signal()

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
        self._last_accent_key: tuple[object, ...] | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        self.stack = _AutoHeightStackedWidget(self)
        self.stack.setMinimumWidth(0)
        self.stack.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.stack.currentChanged.connect(lambda _i: self.stack.updateGeometry())
        root.addWidget(self.stack)

        self._build_overview_page()
        self._build_component_page()
        self._build_persistent_workbench_cards(root)

        self.stack.setCurrentWidget(self.overview_page)
        self.set_theme(ThemeMode.DARK)

    # ------------------------------------------------------------------
    # Page & Card Construction
    # ------------------------------------------------------------------

    def _build_overview_page(self) -> None:
        self.overview_page = QWidget(self.stack)
        self.overview_page.setMinimumWidth(0)
        self.overview_page.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        ov_lay = QVBoxLayout(self.overview_page)
        ov_lay.setContentsMargins(0, 0, 0, 0)
        ov_lay.setSpacing(8)

        # 0. Selected Wire Card (shown only when wires are selected)
        self.sec_wire = _CollapsibleEDASection("Selected Wire", expanded=True, parent=self.overview_page)
        wire_frame, wire_grid = _make_prop_grid_container(self.sec_wire.body)
        self.wire_sel_val = _add_prop_row(wire_frame, wire_grid, 0, "Selection", initial_val="1 wire")
        self.wire_color_combo = QComboBox(wire_frame)
        self.wire_color_combo.setObjectName("WireColorInspectorCombo")
        from circuitsim.wiring.model import WIRE_COLOR_ORDER, WIRE_COLOR_PALETTE

        for ck in WIRE_COLOR_ORDER:
            self.wire_color_combo.addItem(WIRE_COLOR_PALETTE[ck].label, ck)
        self.wire_color_combo.currentIndexChanged.connect(self._on_wire_color_combo_changed)
        _add_prop_row(wire_frame, wire_grid, 1, "Color", value_widget=self.wire_color_combo)
        self.sec_wire.body_layout.addWidget(wire_frame)
        self.sec_wire.hide()
        ov_lay.addWidget(self.sec_wire)

        # 1. Circuit Card
        self.sec_document = _CollapsibleEDASection("Circuit", expanded=True, parent=self.overview_page)
        doc_grid_frame, doc_grid = _make_prop_grid_container(self.sec_document.body)
        self.doc_name_val = _add_prop_row(doc_grid_frame, doc_grid, 0, "Name", initial_val="Untitled", monospace=False)
        self.tile_components_val = _add_prop_row(doc_grid_frame, doc_grid, 1, "Components", initial_val="0")
        self.tile_wires_val = _add_prop_row(doc_grid_frame, doc_grid, 2, "Wires", initial_val="0")
        self.tile_nets_val = _add_prop_row(doc_grid_frame, doc_grid, 3, "Nets", initial_val="0")
        self.sec_document.body_layout.addWidget(doc_grid_frame)

        # Inline diagnostics link row inside Circuit card
        diag_row = QHBoxLayout()
        diag_row.setContentsMargins(0, 2, 0, 0)
        diag_lbl = QLabel("Diagnostics", self.sec_document.body)
        diag_lbl.setProperty("kvKey", True)
        self.health_btn = QPushButton("0 issues", self.sec_document.body)
        self.health_btn.setObjectName("InspectorHealthBtn")
        self.health_btn.setFlat(True)
        self.health_btn.setMinimumWidth(0)
        self.health_btn.setFixedHeight(20)
        self.health_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.health_btn.setToolTip("Open Problems / Circuit Doctor panel (F8)")
        self.health_btn.clicked.connect(self.open_problems_requested.emit)
        diag_row.addWidget(diag_lbl)
        diag_row.addWidget(self.health_btn, 1)
        self.sec_document.body_layout.addLayout(diag_row)
        ov_lay.addWidget(self.sec_document)

        # 2. Collapsed Shortcuts Card
        self.shortcuts_frame = QFrame(self.overview_page)
        self.shortcuts_frame.setObjectName("InspectorCard")
        self.shortcuts_frame.setMinimumWidth(0)
        self.shortcuts_frame.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        sh_lay = QVBoxLayout(self.shortcuts_frame)
        sh_lay.setContentsMargins(10, 6, 10, 6)
        sh_lay.setSpacing(4)

        self.btn_shortcuts_toggle = QPushButton("▸ Shortcuts", self.shortcuts_frame)
        self.btn_shortcuts_toggle.setObjectName("InspectorSectionHeader")
        self.btn_shortcuts_toggle.setCheckable(True)
        self.btn_shortcuts_toggle.setChecked(False)
        self.btn_shortcuts_toggle.setFlat(True)
        self.btn_shortcuts_toggle.setMinimumWidth(0)
        self.btn_shortcuts_toggle.setFixedHeight(20)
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

        self.stack.addWidget(self.overview_page)

    def _build_component_page(self) -> None:
        self.component_page = QWidget(self.stack)
        self.component_page.setMinimumWidth(0)
        self.component_page.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        cp_lay = QVBoxLayout(self.component_page)
        cp_lay.setContentsMargins(0, 0, 0, 0)
        cp_lay.setSpacing(8)

        # Selected Component Card
        self.sec_general = _CollapsibleEDASection("Selected Component", expanded=True, parent=self.component_page)

        self.comp_header_strip = QFrame(self.sec_general.body)
        self.comp_header_strip.setObjectName("InspectorHeaderStrip")
        self.comp_header_strip.setMinimumWidth(0)
        hs_lay = QHBoxLayout(self.comp_header_strip)
        hs_lay.setContentsMargins(0, 0, 0, 4)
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
        self.sec_general.body_layout.addWidget(self.comp_header_strip)

        self.alert_card = QFrame(self.sec_general.body)
        self.alert_card.setObjectName("InspectorAlertBar")
        al_lay = QVBoxLayout(self.alert_card)
        al_lay.setContentsMargins(6, 4, 6, 4)
        self.alert_label = QLabel("", self.alert_card)
        self.alert_label.setWordWrap(True)
        self.alert_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        al_lay.addWidget(self.alert_label)
        self.alert_card.hide()
        self.sec_general.body_layout.addWidget(self.alert_card)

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
        self.btn_pick_part.setFixedSize(24, 20)
        self.btn_pick_part.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pick_part.setToolTip("Pick real part from Component Database...")
        self.btn_pick_part.clicked.connect(self.pick_part_requested.emit)
        self.btn_pick_part.hide()
        mc_lay.addWidget(self.gen_model_val, 1)
        mc_lay.addWidget(self.btn_pick_part)
        _add_prop_row(gen_frame, gen_grid, 2, "Model / Part", value_widget=model_cell)
        self.gen_orient_val = _add_prop_row(gen_frame, gen_grid, 3, "Orientation", initial_val="0°")
        self.sec_general.body_layout.addWidget(gen_frame)

        self.btn_edit_chip_internals = QPushButton("Edit Chip Internals...", self.sec_general.body)
        self.btn_edit_chip_internals.setObjectName("InspectorFlatToolBtn")
        self.btn_edit_chip_internals.setFixedHeight(24)
        self.btn_edit_chip_internals.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_edit_chip_internals.clicked.connect(self.edit_chip_internals_requested.emit)
        self.btn_edit_chip_internals.hide()
        self.sec_general.body_layout.addWidget(self.btn_edit_chip_internals)

        # Inline-editable parameter grid
        self.sec_params = _CollapsibleEDASection("Parameters", expanded=True, parent=self.component_page)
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

        # Compact parameter nudge controls (STRICTLY zero QSlider — G2!)
        self.nudge_row_widget = QWidget(self.sec_params.body)
        nr_lay = QHBoxLayout(self.nudge_row_widget)
        nr_lay.setContentsMargins(0, 2, 0, 0)
        nr_lay.setSpacing(4)
        nudge_lbl = QLabel("Quick Step:", self.nudge_row_widget)
        nudge_lbl.setProperty("kvKey", True)
        self.btn_nudge_down = QPushButton("−", self.nudge_row_widget)
        self.btn_nudge_down.setObjectName("InspectorFlatToolBtn")
        self.btn_nudge_down.setFixedSize(28, 22)
        self.btn_nudge_down.setToolTip("Step primary parameter down")
        self.btn_nudge_up = QPushButton("+", self.nudge_row_widget)
        self.btn_nudge_up.setObjectName("InspectorFlatToolBtn")
        self.btn_nudge_up.setFixedSize(28, 22)
        self.btn_nudge_up.setToolTip("Step primary parameter up")
        self.btn_nudge_down.clicked.connect(lambda: self._nudge_primary_parameter(-1))
        self.btn_nudge_up.clicked.connect(lambda: self._nudge_primary_parameter(+1))
        nr_lay.addWidget(nudge_lbl)
        nr_lay.addStretch(1)
        nr_lay.addWidget(self.btn_nudge_down)
        nr_lay.addWidget(self.btn_nudge_up)
        self.nudge_row_widget.hide()
        self.sec_params.body_layout.addWidget(self.nudge_row_widget)

        # Resistor IEC Color-Code Preview + Snap E24 row (shown only for resistors)
        self.resistor_tools_widget = QWidget(self.sec_params.body)
        rt_lay = QHBoxLayout(self.resistor_tools_widget)
        rt_lay.setContentsMargins(0, 3, 0, 0)
        rt_lay.setSpacing(6)
        self.resistor_color_widget = ResistorColorBandWidget(self.resistor_tools_widget)
        self.btn_snap_e24 = QPushButton("Snap E24", self.resistor_tools_widget)
        self.btn_snap_e24.setObjectName("InspectorFlatToolBtn")
        self.btn_snap_e24.setFixedHeight(22)
        self.btn_snap_e24.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_snap_e24.setToolTip("Snap resistance to nearest standard IEC E24 value")
        self.btn_snap_e24.clicked.connect(self._on_snap_e24_clicked)
        rt_lay.addWidget(self.resistor_color_widget, 1)
        rt_lay.addWidget(self.btn_snap_e24)
        self.resistor_tools_widget.hide()
        self.sec_params.body_layout.addWidget(self.resistor_tools_widget)

        from circuitsim.components.led import LED_COLOUR_PRESETS

        self.led_tools_widget = QWidget(self.sec_params.body)
        lt_lay = QHBoxLayout(self.led_tools_widget)
        lt_lay.setContentsMargins(0, 3, 0, 0)
        lt_lay.setSpacing(6)
        lt_lbl = QLabel("LED Color", self.led_tools_widget)
        lt_lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.led_color_combo = QComboBox(self.led_tools_widget)
        self.led_color_combo.setMinimumHeight(24)
        for cname, cspec in LED_COLOUR_PRESETS.items():
            if cname == "Custom":
                continue
            hex_col = str(cspec.get("hex", "#FF3B30"))
            pm = QPixmap(12, 12)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(QPen(QColor("#64748B"), 1.0))
            p.setBrush(QBrush(QColor(hex_col)))
            p.drawEllipse(1, 1, 10, 10)
            p.end()
            self.led_color_combo.addItem(QIcon(pm), cname, cname)
        self.led_color_combo.currentIndexChanged.connect(self._on_led_color_combo_changed)
        lt_lay.addWidget(lt_lbl)
        lt_lay.addWidget(self.led_color_combo, 1)
        self.led_tools_widget.hide()
        self.sec_params.body_layout.addWidget(self.led_tools_widget)

        self.fuse_tools_widget = QWidget(self.sec_params.body)
        ft_lay = QHBoxLayout(self.fuse_tools_widget)
        ft_lay.setContentsMargins(0, 3, 0, 0)
        ft_lay.setSpacing(6)
        self.btn_reset_fuse = QPushButton("Reset Fuse", self.fuse_tools_widget)
        self.btn_reset_fuse.setObjectName("InspectorFlatToolBtn")
        self.btn_reset_fuse.setFixedHeight(24)
        self.btn_reset_fuse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset_fuse.setToolTip("Reset a blown fuse back to intact conduction")
        self.btn_reset_fuse.clicked.connect(self.reset_fuse_requested.emit)
        ft_lay.addWidget(self.btn_reset_fuse, 1)
        self.fuse_tools_widget.hide()
        self.sec_params.body_layout.addWidget(self.fuse_tools_widget)

        cp_lay.addWidget(self.sec_general)
        cp_lay.addWidget(self.sec_params)

        # Live Telemetry Card
        self.sec_op = _CollapsibleEDASection("Live Telemetry", expanded=True, parent=self.component_page)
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

        # Pin Voltages Card (for CustomChip)
        self.sec_pins = _CollapsibleEDASection("Pin Voltages", expanded=True, parent=self.component_page)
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

        # Collapsible Learn & Formulas Card (Item 15)
        self.sec_learn = _CollapsibleEDASection("Learn & Formulas", expanded=False, parent=self.component_page)
        self.learn_label = QLabel("", self.sec_learn.body)
        self.learn_label.setWordWrap(True)
        self.learn_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.sec_learn.body_layout.addWidget(self.learn_label)
        cp_lay.addWidget(self.sec_learn)

        self.stack.addWidget(self.component_page)

    def _build_persistent_workbench_cards(self, root: QVBoxLayout) -> None:
        # Simulation Card (Always visible — houses Status + Solver combo!)
        self.sec_simulation = _CollapsibleEDASection("Simulation", expanded=True, parent=self)
        sim_frame, sim_grid = _make_prop_grid_container(self.sec_simulation.body)
        self.tile_sim_status_val = _add_prop_row(sim_frame, sim_grid, 0, "Status", initial_val="Stopped")

        self.solver_combo = QComboBox(sim_frame)
        self.solver_combo.setObjectName("EngineModeCombo")
        self.solver_combo.setToolTip(
            "Select solver backend: Auto (Hybrid), Live MNA, or ngspice SPICE"
        )
        self.solver_combo.addItem("Auto Engine", "auto")
        self.solver_combo.addItem("Live MNA", "ohmbench_live")
        self.solver_combo.addItem("ngspice 47", "ngspice")
        self.solver_combo.currentIndexChanged.connect(
            lambda _i: self.solver_mode_selected.emit(str(self.solver_combo.currentData() or "auto"))
        )
        _add_prop_row(sim_frame, sim_grid, 1, "Solver", value_widget=self.solver_combo)
        self.sec_simulation.body_layout.addWidget(sim_frame)
        root.addWidget(self.sec_simulation)

        # View Card (Always visible — houses Show grid, Symbols, and Theme!)
        self.sec_view = _CollapsibleEDASection("View", expanded=True, parent=self)
        view_frame, view_grid = _make_prop_grid_container(self.sec_view.body)

        self.grid_visible_cb = QCheckBox("Show grid", view_frame)
        self.grid_visible_cb.setObjectName("InspectorGridCheck")
        self.grid_visible_cb.setChecked(True)
        self.grid_visible_cb.toggled.connect(self.grid_visible_toggled.emit)
        _add_prop_row(view_frame, view_grid, 0, "Grid", value_widget=self.grid_visible_cb)

        self.symbols_combo = QComboBox(view_frame)
        self.symbols_combo.setObjectName("SymbolsStandardCombo")
        self.symbols_combo.addItem("IEC", "IEC")
        self.symbols_combo.addItem("IEEE", "IEEE")
        self.symbols_combo.currentIndexChanged.connect(self._on_symbols_combo_changed)
        _add_prop_row(view_frame, view_grid, 1, "Symbols", value_widget=self.symbols_combo)

        self.theme_combo = QComboBox(view_frame)
        self.theme_combo.setObjectName("ThemePickerCombo")
        self.theme_combo.setToolTip("Choose workbench & schematic color theme (Cycle: Ctrl+T)")
        self.theme_combo.setIconSize(QSize(14, 14))
        for mode in THEME_ORDER:
            tp_item = THEME_REGISTRY[mode.value]
            self.theme_combo.addItem(
                _make_theme_swatch(tp_item.canvas_bg, tp_item.symbol_stroke, tp_item.accent),
                tp_item.display_name,
                mode.value,
            )
        self.theme_combo.currentIndexChanged.connect(
            lambda _i: self.theme_mode_selected.emit(str(self.theme_combo.currentData() or "dark"))
        )
        _add_prop_row(view_frame, view_grid, 2, "Theme", value_widget=self.theme_combo)

        # Compatibility mirror labels kept synced quietly
        self.view_theme_val = QLabel("Midnight", self.sec_view)
        self.view_theme_val.hide()
        self.view_symbols_val = QLabel("IEC", self.sec_view)
        self.view_symbols_val.hide()

        self.sec_view.body_layout.addWidget(view_frame)
        root.addWidget(self.sec_view)
        root.addStretch(1)

    # ------------------------------------------------------------------
    # Slots & Public Update API
    # ------------------------------------------------------------------

    def _on_symbols_combo_changed(self, _index: int) -> None:
        sym = str(self.symbols_combo.currentData() or "IEC")
        self.view_symbols_val.setText(sym)
        self.symbol_standard_changed.emit(sym)

    def set_symbol_standard(self, standard: str) -> None:
        norm = "IEEE" if str(standard).strip().upper() == "IEEE" else "IEC"
        self.view_symbols_val.setText(norm)
        idx = self.symbols_combo.findData(norm)
        if idx >= 0 and self.symbols_combo.currentIndex() != idx:
            blocked = self.symbols_combo.blockSignals(True)
            try:
                self.symbols_combo.setCurrentIndex(idx)
            finally:
                self.symbols_combo.blockSignals(blocked)

    def _on_shortcuts_toggled(self, checked: bool) -> None:
        arrow = "▾" if checked else "▸"
        self.btn_shortcuts_toggle.setText(f"{arrow} Shortcuts")
        self.shortcuts_label.setVisible(bool(checked))
        self.shortcuts_frame.updateGeometry()
        self.overview_page.updateGeometry()
        self.stack.updateGeometry()

    def set_shortcuts_text(self, text: str) -> None:
        self.shortcuts_label.setText(text)

    def show_overview(self) -> None:
        self._current_item = None
        self.stack.setCurrentWidget(self.overview_page)
        self.stack.updateGeometry()
        self.updateGeometry()

    def _on_wire_color_combo_changed(self, _index: int) -> None:
        ck = str(self.wire_color_combo.currentData() or "default")
        self.wire_color_changed.emit(ck)

    def update_wire_selection(self, wire_colors: list[str], *, fallback_hex: str = "#60A5FA") -> None:
        """Show/hide Selected Wire card and synchronize color swatches cleanly."""
        if not wire_colors:
            self.sec_wire.hide()
            return
        from circuitsim.app.ui_icons import make_wire_color_swatch_icon
        from circuitsim.wiring.model import WIRE_COLOR_ORDER, normalize_wire_color

        count = len(wire_colors)
        self.wire_sel_val.setText(f"{count} wire{'s' if count != 1 else ''}")
        norm_colors = [normalize_wire_color(c) for c in wire_colors]
        target_key = norm_colors[0] if len(set(norm_colors)) == 1 else "default"
        tp = get_theme_palette(self._theme)
        blocked = self.wire_color_combo.blockSignals(True)
        try:
            for idx, ck in enumerate(WIRE_COLOR_ORDER):
                self.wire_color_combo.setItemIcon(
                    idx,
                    make_wire_color_swatch_icon(
                        ck,
                        fallback_hex=fallback_hex or tp.wire_color,
                        border_hex=tp.ui_border,
                        size=12,
                    ),
                )
            sel_idx = self.wire_color_combo.findData(target_key)
            if sel_idx >= 0:
                self.wire_color_combo.setCurrentIndex(sel_idx)
        finally:
            self.wire_color_combo.blockSignals(blocked)
        self.sec_wire.show()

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
            blocked = self.grid_visible_cb.blockSignals(True)
            try:
                self.grid_visible_cb.setChecked(bool(grid_visible))
            finally:
                self.grid_visible_cb.blockSignals(blocked)

        if error_count > 0 and warning_count > 0:
            h_txt = f"{error_count} err, {warning_count} warn — View"
        elif error_count > 0:
            h_txt = f"{error_count} problem(s) found"
        elif warning_count > 0:
            h_txt = f"{warning_count} warning(s)"
        else:
            h_txt = "No problems found"
        self.health_btn.setText(h_txt)
        accent_key = (self._theme, self._sim_role, self._health_err_count > 0, self._health_warn_count > 0)
        if accent_key != self._last_accent_key:
            self._last_accent_key = accent_key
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
                show_nudge = comp.component_type in (
                    "potentiometer",
                    "dc_voltage",
                    "dc_current",
                    "ac_voltage",
                )
                self.nudge_row_widget.setVisible(show_nudge)
            else:
                self.sec_params.hide()
                self.nudge_row_widget.hide()
        finally:
            self._populating_params = False

    def _on_led_color_combo_changed(self, _index: int) -> None:
        if self._populating_params:
            return
        color_name = str(self.led_color_combo.currentData() or self.led_color_combo.currentText() or "").strip()
        if color_name:
            self.led_color_changed.emit(color_name)

    def _on_snap_e24_clicked(self) -> None:
        from circuitsim.engine.teaching_helpers import snap_to_e_series

        item = self._current_item
        if item is None or item.component.component_type != "resistor":
            return
        cur_r = float(getattr(item.component, "resistance", 1000.0))
        snapped = snap_to_e_series(cur_r, "E24")
        if snapped > 0.0:
            self.resistor_color_widget.set_resistance(snapped)
            self.parameter_edited.emit("resistance", snapped)

    def _nudge_primary_parameter(self, direction: int) -> None:
        item = self._current_item
        if item is None:
            return
        comp = item.component
        params = comp.get_editable_parameters()
        if not params:
            return
        target = next((p for p in params if p.key == "alpha"), params[0])
        cur = float(comp.get_parameter_value(target.key))
        if target.key == "alpha":
            nxt = cur + (0.05 * direction)
        elif abs(cur) > 1e-12:
            nxt = cur * (1.1 if direction > 0 else 0.9)
        else:
            nxt = float(direction) * 0.5
        valid = self._validate_param_value(target, nxt)
        if valid is not None:
            self.parameter_edited.emit(target.key, valid)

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
        if comp.component_type == "resistor":
            self.resistor_color_widget.set_resistance(float(getattr(comp, "resistance", 1000.0)))
            self.resistor_color_widget.set_theme(self._theme)
            self.resistor_tools_widget.show()
        else:
            self.resistor_tools_widget.hide()

        if comp.component_type == "led":
            self._populating_params = True
            try:
                cur_cname = str(getattr(comp, "color_name", "Red") or "Red")
                idx = self.led_color_combo.findData(cur_cname)
                if idx >= 0:
                    self.led_color_combo.setCurrentIndex(idx)
            finally:
                self._populating_params = False
            self.led_tools_widget.show()
        else:
            self.led_tools_widget.hide()

        if comp.component_type == "fuse":
            blown = bool(getattr(comp, "is_blown", False))
            self.btn_reset_fuse.setEnabled(blown)
            self.btn_reset_fuse.setText("Reset Fuse" if blown else "Fuse Intact")
            self.fuse_tools_widget.show()
        else:
            self.fuse_tools_widget.hide()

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

        from circuitsim.engine.teaching_helpers import get_component_learning_info

        learn_info = get_component_learning_info(comp)
        learn_lines = [learn_info.summary, ""]
        if learn_info.formulas:
            learn_lines.append("Key Formulas:")
            learn_lines.extend(f"  • {fm}" for fm in learn_info.formulas)
        if learn_info.live_facts:
            learn_lines.append("Live Values:")
            learn_lines.extend(f"  • {lf}" for lf in learn_info.live_facts)
        if learn_info.tip:
            learn_lines.append(f"Tip: {learn_info.tip}")
        self.learn_label.setText("\n".join(learn_lines))

        if comp.component_type == "fuse":
            blown = bool(getattr(comp, "is_blown", False))
            self.btn_reset_fuse.setEnabled(blown)
            self.btn_reset_fuse.setText("Reset Fuse" if blown else "Fuse Intact")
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
                f"border: 1px solid {border_c}; border-radius: 6px; }}"
            )
            self.alert_label.setStyleSheet(
                f"color: {border_c}; font-weight: 600; font-size: 8.5pt;"
            )
            self.alert_card.show()
        else:
            self.alert_card.hide()

    def update_component_live_telemetry(
        self,
        item: ComponentItem,
        *,
        v_text: str,
        i_text: str,
        p_text: str,
        extra_notes: list[str],
        value_summary: str = "",
    ) -> bool:
        """Fast live-telemetry refresh when the selected component and topology haven't changed."""
        if self._current_item is not item or self.stack.currentWidget() is not self.component_page:
            return False
        comp = item.component
        if self.val_v.text() != v_text:
            self.val_v.setText(v_text)
        if self.val_i.text() != i_text:
            self.val_i.setText(i_text)
        if self.val_p.text() != p_text:
            self.val_p.setText(p_text)
        if value_summary and hasattr(self, "gen_model_val"):
            model_txt = str(getattr(comp, "model_name", "") or "").strip() or value_summary
            if comp.component_type != "custom_chip" and self.gen_model_val.text() != model_txt:
                self.gen_model_val.setText(model_txt)
        if extra_notes:
            notes_txt = "\n".join(extra_notes)
            if self.notes_label.text() != notes_txt:
                self.notes_label.setText(notes_txt)
            if self.notes_label.isHidden():
                self.notes_label.show()
        elif not self.notes_label.isHidden():
            self.notes_label.clear()
            self.notes_label.hide()

        if comp.component_type == "fuse":
            blown = bool(getattr(comp, "is_blown", False))
            if self.btn_reset_fuse.isEnabled() != blown:
                self.btn_reset_fuse.setEnabled(blown)
            fuse_txt = "Reset Fuse" if blown else "Fuse Intact"
            if self.btn_reset_fuse.text() != fuse_txt:
                self.btn_reset_fuse.setText(fuse_txt)
        if comp.component_type == "custom_chip" and hasattr(comp, "pin_voltage_rows"):
            rows = comp.pin_voltage_rows()  # type: ignore[attr-defined]
            if self.chip_pin_table.rowCount() == len(rows):
                for r_idx, (_pnum, _pname, pvolt) in enumerate(rows):
                    v_str = "--" if pvolt is None else f"{float(pvolt):.3g} V"
                    cell = self.chip_pin_table.item(r_idx, 2)
                    if cell is not None and cell.text() != v_str:
                        cell.setText(v_str)
        return True

    def set_theme(self, theme: ThemeMode | str) -> None:
        self._theme = resolve_theme_mode(theme)
        self._last_accent_key = None
        tp = get_theme_palette(self._theme)
        muted = tp.ui_text_muted
        text_fg = tp.ui_text
        border = tp.ui_border
        panel_bg = tp.ui_bg_panel
        card_bg = tp.ui_bg_card

        self.setStyleSheet(
            f"""
            QFrame#InspectorCard {{
                background-color: {card_bg};
                border: 1px solid {border};
                border-radius: 8px;
            }}
            QPushButton#InspectorSectionHeader {{
                text-align: left;
                font-weight: 700;
                font-size: 9pt;
                padding: 2px 2px 4px 2px;
                border: none;
                border-bottom: 1px solid {border};
                border-radius: 0px;
                background: transparent;
                color: {text_fg};
            }}
            QPushButton#InspectorSectionHeader:hover {{
                color: {tp.accent};
            }}
            QLabel[kvKey="true"] {{
                color: {muted};
                font-size: 8.5pt;
                font-weight: 500;
                background: transparent;
            }}
            QLabel[propValue="true"] {{
                color: {text_fg};
                font-size: 9pt;
                font-weight: 600;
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
                border-radius: 6px;
                font-size: 8.5pt;
            }}
            QPushButton#InspectorFlatToolBtn, QPushButton#InspectorPickPartBtn {{
                background-color: {panel_bg};
                color: {text_fg};
                border: 1px solid {border};
                border-radius: 5px;
                padding: 1px 6px;
                font-size: 8.5pt;
            }}
            QPushButton#InspectorFlatToolBtn:hover, QPushButton#InspectorPickPartBtn:hover {{
                border: 1px solid {tp.hover_border};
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
        if hasattr(self, "resistor_color_widget"):
            self.resistor_color_widget.set_theme(self._theme)
        t_idx = self.theme_combo.findData(self._theme.value)
        if t_idx >= 0 and self.theme_combo.currentIndex() != t_idx:
            blocked = self.theme_combo.blockSignals(True)
            try:
                self.theme_combo.setCurrentIndex(t_idx)
            finally:
                self.theme_combo.blockSignals(blocked)
        self._refresh_dynamic_accents()

    def _refresh_dynamic_accents(self) -> None:
        tp = get_theme_palette(self._theme)
        is_dark = tp.is_dark
        green_fg = "#3FB950" if is_dark else "#1A7F37"
        amber_fg = "#D29922" if is_dark else "#9A6700"
        red_fg = tp.stop_accent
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
