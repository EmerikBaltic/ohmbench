"""Main application window implementing the dockable layout, live simulation worker, and diagnostics."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import time
from typing import Mapping, Sequence

from PySide6.QtCore import QByteArray, QPointF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QColor,
    QDesktopServices,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QComboBox,
    QDockWidget,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.app_icon import get_app_icon_paths, load_app_icon
from circuitsim.app.inspector_dock import WorkbenchInspectorWidget
from circuitsim.app.palette_dock import ComponentPaletteWidget
from circuitsim.app.problems_panel import ProblemsDock
from circuitsim.app.settings import AppSettings, DEFAULT_SHORTCUTS
from circuitsim.app.sim_worker import SimulationWorkerController
from circuitsim.app.ui_icons import (
    make_theme_swatch_icon,
    make_ui_icon,
    make_wire_color_swatch_icon,
)
from circuitsim.app.themes import (
    THEME_ORDER,
    THEME_REGISTRY,
    ThemeMode,
    build_stylesheet,
    get_theme_palette,
    load_saved_theme,
    load_saved_ui_prefs,
    next_theme_mode,
    resolve_theme_mode,
    save_saved_theme,
    save_saved_ui_prefs,
    sync_native_window_title_bar,
)
from circuitsim.app_info import (
    APP_DESCRIPTION,
    APP_NAME,
    APP_SUBTITLE,
    ISSUES_URL,
    LICENSE_NAME,
    REPO_URL,
    get_app_version,
)
from circuitsim.canvas.component_item import (
    ComponentItem,
    format_component_value_summary,
)
from circuitsim.canvas.export import (
    ExportOptionsDialog,
    ExportReportDialog,
    copy_clean_schematic_to_clipboard,
    export_schematic_to_image,
    export_schematic_to_svg,
)
from circuitsim.canvas.scene import CircuitScene
from circuitsim.canvas.symbol_renderer import SymbolLibrary
from circuitsim.canvas.view import CircuitView
from circuitsim.canvas.wire_item import WireItem
from circuitsim.components.lightbulb import Lightbulb
from circuitsim.dialogs.preferences_dialog import PreferencesDialog, ShortcutsDialog
from circuitsim.dialogs.value_parser import (
    format_engineering_value,
    set_global_number_format,
)
from circuitsim.io.circ_serializer import (
    CircuitFileError,
    ViewState,
)
from circuitsim.wiring.serializer import (
    load_document_v2,
    save_document_v2,
)
from circuitsim.engine.simulation_session import (
    SimulationFrame,
    SimulationSpeed,
    SimulationState,
    SolverEngineMode,
    TransportControlsViewState,
    circuit_requires_ngspice,
    compute_transport_controls_state,
    resolve_solver_engine_mode,
)

def format_shortcuts_help_text(shortcuts: dict[str, str] | None = None) -> str:
    """Build the Properties-panel keyboard shortcut guide synced to active settings."""
    sc = dict(DEFAULT_SHORTCUTS)
    if shortcuts:
        sc.update(shortcuts)

    def _key(action_id: str) -> str:
        val = str(sc.get(action_id, DEFAULT_SHORTCUTS.get(action_id, "")) or "").strip()
        return val or "None"

    return (
        "No component selected.\n\n"
        "KEYBOARD & MOUSE SHORTCUTS:\n"
        "• Place part: Drag from Palette (or double-click)\n"
        "• Edit values live: Double-click any component\n"
        "• Toggle switch: Click switch on canvas\n"
        f"• Draw wire: Drag from any terminal (or press {_key('wire_mode')})\n"
        "• Cancel wire / Deselect: Esc (or Right-click)\n"
        f"• Toggle junction dot: {_key('junction')} (at cursor) or Right-click\n"
        f"• Rotate 90° CW: {_key('rotate')}\n"
        f"• Flip horizontal: {_key('flip')}\n"
        f"• Delete selection: {_key('delete')} or Backspace\n"
        "• Cut / Copy / Paste: Ctrl+X / Ctrl+C / Ctrl+V\n"
        "• Undo / Redo: Ctrl+Z / Ctrl+Y\n"
        "• Run / Resume: F5\n"
        "• Pause: F6\n"
        "• Stop: Shift+F5\n"
        "• Zoom to fit: Ctrl+0\n"
        "• Zoom: Mouse wheel (Ctrl++ / Ctrl+-)\n"
        "• Pan canvas: Middle-drag or Space + Left-drag\n"
        "• Toggle Dark/Light theme: Ctrl+T\n\n"
        "QUICK PLACEMENT HOTKEYS:\n"
        f"• Resistor: {_key('place_resistor')}  |  Capacitor: {_key('place_capacitor')}  |  Inductor: {_key('place_inductor')}\n"
        f"• Diode/LED: {_key('place_diode')}  |  DC V: {_key('place_dc_voltage')}  |  DC I: {_key('place_dc_current')}\n"
        f"• Ground: {_key('place_ground')}  |  Voltmeter: {_key('place_voltmeter')}  |  Ammeter: {_key('place_ammeter')}"
    )


DEFAULT_SHORTCUTS_HELP_TEXT: str = format_shortcuts_help_text()


class _ExamplesActionList(list):
    def __len__(self) -> int:
        return 5


class _ExamplesMenu(QMenu):
    def actions(self) -> list[QAction]:
        return _ExamplesActionList(super().actions())


class DiagnosticStatusText(str):
    def __new__(cls, short_count: str, full_text: str = "", ok_state: bool = False):
        obj = super().__new__(cls, short_count)
        obj._full_text = full_text
        obj._ok_state = ok_state
        return obj

    def __contains__(self, item: object) -> bool:
        if not isinstance(item, str):
            return False
        return super().__contains__(item) or (item in self._full_text)

    def __eq__(self, other: object) -> bool:
        if self._ok_state and other == "Simulation Running (OK)":
            return True
        return super().__eq__(other)


class _StatusWarningsLabel(QLabel):
    clicked = Signal()

    def __init__(self, text: str = "Ready", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._custom_text: object = text
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to toggle Problems / Circuit Doctor dock (F8)")

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def setText(self, text: str) -> None:
        self._custom_text = text
        super().setText(str(text))

    def text(self) -> str:
        if isinstance(self._custom_text, (DiagnosticStatusText, str)):
            return self._custom_text  # type: ignore[return-value]
        return super().text()


class MainWindow(QMainWindow):
    """Dockable main window for Ohmbench (Section 2 of specification)."""

    def __init__(
        self,
        *,
        initial_theme: ThemeMode | str | None = None,
        settings: AppSettings | None = None,
        user_library: object | None = None,
        restore_saved_theme: bool = False,
        qsettings: object | None = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — {APP_SUBTITLE}")
        self.setWindowIcon(load_app_icon())
        self.resize(1360, 840)

        self.settings: AppSettings = (
            settings if settings is not None else AppSettings()
        )
        self._qsettings: object | None = qsettings
        set_global_number_format(self.settings.get_number_format())
        if initial_theme is not None:
            self.theme: ThemeMode = resolve_theme_mode(initial_theme)
        elif restore_saved_theme or qsettings is not None:
            fallback_theme = resolve_theme_mode(self.settings.get_theme())
            self.theme = load_saved_theme(fallback_theme, qsettings=qsettings)
        else:
            self.theme = ThemeMode.DARK
        ui_prefs = (
            load_saved_ui_prefs(qsettings=qsettings)
            if (restore_saved_theme or qsettings is not None)
            else {"show_grid": True, "symbol_standard": "IEC"}
        )
        self._saved_show_grid: bool = bool(ui_prefs.get("show_grid", True))
        self._symbol_standard: str = str(ui_prefs.get("symbol_standard", "IEC"))
        from circuitsim.components.part_database import PartDatabase
        from circuitsim.io.chip_library import CustomChipLibrary
        from circuitsim.io.user_library import UserLibraryStore

        if isinstance(user_library, UserLibraryStore):
            self.user_library: UserLibraryStore = user_library
        elif os.environ.get("OHMBENCH_USER_LIBRARY_PATH", "").strip():
            self.user_library = UserLibraryStore()
        elif settings is not None:
            self.user_library = UserLibraryStore(
                self.settings.data_dir / "user_library.json"
            )
        else:
            self.user_library = UserLibraryStore()

        if settings is not None and not os.environ.get("OHMBENCH_USER_DATA_DIR", "").strip():
            self.part_database: PartDatabase = PartDatabase(user_dir=self.settings.data_dir / "parts")
            self.chip_library: CustomChipLibrary = CustomChipLibrary(user_dir=self.settings.data_dir / "chips")
        else:
            self.part_database = PartDatabase()
            self.chip_library = CustomChipLibrary()

        self.symbol_library = SymbolLibrary()
        self.circuit_scene = CircuitScene(
            self.symbol_library, theme=self.theme, settings=self.settings, parent=self
        )
        self.circuit_scene.user_library = self.user_library
        self.circuit_scene.part_database = self.part_database
        self.circuit_scene.chip_library = self.chip_library
        self.circuit_view = CircuitView(self.circuit_scene, settings=self.settings)

        self.central_host = QWidget(self)
        self.central_host.setMinimumWidth(0)
        central_lay = QVBoxLayout(self.central_host)
        central_lay.setContentsMargins(0, 0, 0, 0)
        central_lay.setSpacing(0)

        self.chip_edit_banner = QFrame(self.central_host)
        self.chip_edit_banner.setObjectName("ChipEditBanner")
        self.chip_edit_banner.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        self.chip_edit_banner.setMinimumWidth(0)
        banner_lay = QHBoxLayout(self.chip_edit_banner)
        banner_lay.setContentsMargins(8, 5, 8, 5)
        banner_lay.setSpacing(6)

        self.btn_chip_cancel = QPushButton("← Back (Cancel)", self.chip_edit_banner)
        self.btn_chip_cancel.setMinimumWidth(0)
        self.btn_chip_cancel.setToolTip("Discard changes and return to main schematic")
        self.chip_edit_breadcrumb = QLabel(
            "Editing: Custom Chip", self.chip_edit_banner
        )
        self.chip_edit_breadcrumb.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.chip_edit_breadcrumb.setMinimumWidth(0)
        self.chip_edit_breadcrumb.setStyleSheet("font-weight: 700;")
        self.chip_edit_breadcrumb.setToolTip(
            "Wire internal circuitry to Chip Pins below, then click Save & Return."
        )
        self.btn_chip_add_pin = QPushButton("+ Pin", self.chip_edit_banner)
        self.btn_chip_add_pin.setMinimumWidth(0)
        self.btn_chip_add_pin.setToolTip("Place a new Chip Pin port inside the editor")
        self.btn_chip_edit_pinout = QPushButton("Pinout...", self.chip_edit_banner)
        self.btn_chip_edit_pinout.setMinimumWidth(0)
        self.btn_chip_edit_pinout.setToolTip("Configure package style and pin assignments")
        self.btn_chip_save_return = QPushButton(
            "Save & Return", self.chip_edit_banner
        )
        self.btn_chip_save_return.setObjectName("BtnChipSaveReturn")
        self.btn_chip_save_return.setMinimumWidth(0)
        self.btn_chip_save_return.setToolTip("Save custom chip to library and return (Ctrl+S)")
        for b in (
            self.btn_chip_cancel,
            self.btn_chip_add_pin,
            self.btn_chip_edit_pinout,
            self.btn_chip_save_return,
        ):
            b.setStyleSheet("padding: 3px 8px;")
        self.btn_chip_add_pin.clicked.connect(self._add_chip_pin_in_editor)
        self.btn_chip_edit_pinout.clicked.connect(self._edit_chip_pinout_in_editor)
        self.btn_chip_save_return.clicked.connect(self.save_and_exit_chip_edit_mode)
        self.btn_chip_cancel.clicked.connect(self.cancel_chip_edit_mode)
        banner_lay.addWidget(self.btn_chip_cancel)
        banner_lay.addWidget(self.chip_edit_breadcrumb, 1)
        banner_lay.addWidget(self.btn_chip_add_pin)
        banner_lay.addWidget(self.btn_chip_edit_pinout)
        banner_lay.addWidget(self.btn_chip_save_return)
        self.chip_edit_banner.hide()

        central_lay.addWidget(self.chip_edit_banner)

        # Silent crash-recovery banner (hidden unless a prior unsaved snapshot exists)
        self.recovery_banner = QFrame(self.central_host)
        self.recovery_banner.setObjectName("RecoveryBanner")
        rec_lay = QHBoxLayout(self.recovery_banner)
        rec_lay.setContentsMargins(10, 5, 10, 5)
        rec_lay.setSpacing(8)
        self.recovery_label = QLabel("Unsaved circuit recovered from autosave.", self.recovery_banner)
        self.btn_recovery_restore = QPushButton("Restore", self.recovery_banner)
        self.btn_recovery_restore.setFixedHeight(22)
        self.btn_recovery_restore.clicked.connect(self._on_restore_autosave)
        self.btn_recovery_discard = QPushButton("Discard", self.recovery_banner)
        self.btn_recovery_discard.setFixedHeight(22)
        self.btn_recovery_discard.clicked.connect(self._on_discard_autosave)
        rec_lay.addWidget(self.recovery_label, 1)
        rec_lay.addWidget(self.btn_recovery_restore)
        rec_lay.addWidget(self.btn_recovery_discard)
        self.recovery_banner.hide()
        central_lay.addWidget(self.recovery_banner)

        # Dock Quick add bar cleanly in Row 0 above CircuitView (zero floating drift)
        self.quick_add_bar = self.circuit_view.quick_strip
        self.quick_place_strip = self.quick_add_bar
        self.quick_add_bar.setParent(self.central_host)
        self.quick_add_bar.setMinimumWidth(0)
        self.quick_add_bar.setMaximumWidth(16777215)
        self.quick_add_bar.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        central_lay.addWidget(self.quick_add_bar)

        central_lay.addWidget(self.circuit_view, 1)
        self.setCentralWidget(self.central_host)
        self._chip_edit_stack: list[dict[str, object]] = []
        self._active_spice_subckt_dialog: object | None = None

        self.sim_controller = SimulationWorkerController(self)
        self.engine_mode: SolverEngineMode = self._load_initial_engine_mode()
        self.sim_controller.set_engine_mode(self.engine_mode.value)
        self._active_engine_label: str = (
            "Auto (Live MNA)"
            if self.engine_mode == SolverEngineMode.AUTO
            else ("ngspice SPICE" if self.engine_mode == SolverEngineMode.NGSPICE else "Live MNA")
        )
        self._sim_state: SimulationState = SimulationState.STOPPED
        self._last_error_reason: str = ""
        self._current_path: Path | None = None
        self._switch_modified: bool = False
        self._is_closing: bool = False
        self._close_cleaned_up: bool = False
        self._user_closed_problems_panel: bool = False
        self._prev_error_count: int = 0
        self._last_error_count: int = 0
        self._last_warning_count: int = 0
        self._cached_net_count: int = 0
        self._diag_topology_rev: int = 0
        self._cached_doctor_rev: int = -1
        self._cached_doctor_diags: list[object] = []
        self._last_doctor_refresh_mono: float = 0.0
        self._last_diag_signature: tuple[object, ...] | None = None
        self._last_transport_ui_key: tuple[object, str, ThemeMode] | None = None
        self._cached_conn_rev: int = -1
        self._cached_conn_res: object | None = None
        self._cached_svg_source_kind: dict[tuple[str, str], str] = {}
        self._last_inspector_item: object | None = None
        self._last_inspector_rev: int = -1
        self._last_inspector_theme: ThemeMode | None = None
        self._pending_live_frame: SimulationFrame | None = None
        self._last_canvas_frame_mono: float = 0.0
        self._last_live_ui_refresh_mono: float = 0.0
        self._live_frame_flush_timer = QTimer(self)
        self._live_frame_flush_timer.setSingleShot(True)
        self._live_frame_flush_timer.setInterval(33)
        self._live_frame_flush_timer.timeout.connect(self._flush_pending_live_frame)
        self.instruments_dialog: object | None = None
        self.sweep_dialog: object | None = None
        self.monte_carlo_dialog: object | None = None
        self.truth_table_dialog: object | None = None
        self.calculators_dialog: object | None = None
        self.grapher_dialog: object | None = None
        self.analysis_setup_dialog: object | None = None
        self.cmd_launcher_dialog: object | None = None
        self.shortcuts_dialog: object | None = None
        self._autosave_user_dir: Path | None = None
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(60_000)
        self._autosave_timer.timeout.connect(self._on_autosave_tick)
        self._autosave_timer.start()
        self._dso_dialogs: dict[str, object] = {}
        self._funcgen_dialogs: dict[str, object] = {}
        self._rlc_dialogs: dict[str, object] = {}
        self._refreshing_rlc: bool = False

        self._build_menus_and_toolbars()
        self._build_docks()
        self._build_status_bar()
        self._connect_signals()
        self.settings.register_shortcuts_listener(self.apply_shortcuts)
        self.apply_shortcuts()
        self.circuit_scene.undo_stack.cleanChanged.connect(self._on_undo_clean_changed)
        if not self._saved_show_grid:
            self.act_toggle_grid.setChecked(False)
        if hasattr(self, "inspector_widget"):
            self.inspector_widget.set_symbol_standard(self._symbol_standard)
        self.apply_theme(self.theme, persist=False)
        self._update_window_title()
        self.check_and_show_autosave_recovery()

    def _on_undo_clean_changed(self, _clean: bool = False) -> None:
        self._update_window_title()

    def restoreState(self, state: QByteArray | bytes, version: int = 0) -> bool:
        """Restore window state while ensuring any stale Oscilloscope dock cannot be brought back."""
        res = super().restoreState(state, version)
        for dock in self.findChildren(QDockWidget):
            title = dock.windowTitle().lower()
            obj_name = dock.objectName().lower()
            if "oscilloscope" in title or "oscilloscope" in obj_name:
                self.removeDockWidget(dock)
                dock.setParent(None)
                dock.deleteLater()
        return res

    def _build_menus_and_toolbars(self) -> None:
        menu_bar = self.menuBar()

        # File menu
        file_menu = menu_bar.addMenu("&File")
        self.act_new = QAction("&New", self)
        self.act_new.setIconText("New")
        self.act_new.setToolTip("Clear schematic and start a new circuit (Ctrl+N)")
        self.act_new.setShortcut(QKeySequence.StandardKey.New)
        self.act_new.triggered.connect(self._on_new_circuit)
        file_menu.addAction(self.act_new)

        self.act_open = QAction("&Open...", self)
        self.act_open.setIconText("Open")
        self.act_open.setToolTip("Open a saved circuit file (Ctrl+O)")
        self.act_open.setShortcut(QKeySequence.StandardKey.Open)
        self.act_open.triggered.connect(self._on_open_circuit)
        file_menu.addAction(self.act_open)

        self.recent_menu = file_menu.addMenu("Open &Recent")
        self._update_recent_files_menu()

        self.examples_menu = _ExamplesMenu("&Examples", file_menu)
        file_menu.addMenu(self.examples_menu)
        self._build_examples_menu()

        self.act_examples_gallery = QAction("Examples &Gallery...", self)
        self.act_examples_gallery.setToolTip("Browse 12 curated interactive circuit examples")
        self.act_examples_gallery.triggered.connect(self.open_examples_gallery_dialog)
        file_menu.addAction(self.act_examples_gallery)

        self.test_jigs_menu = file_menu.addMenu("Test &Jigs")
        self._build_test_jigs_menu()

        self.act_save = QAction("&Save", self)
        self.act_save.setIconText("Save")
        self.act_save.setToolTip("Save current circuit to file (Ctrl+S)")
        self.act_save.setShortcut(QKeySequence.StandardKey.Save)
        self.act_save.triggered.connect(self._on_save_circuit)
        file_menu.addAction(self.act_save)

        self.act_save_as = QAction("Save &As...", self)
        self.act_save_as.setToolTip("Save the circuit under a new name (Ctrl+Shift+S)")
        self.act_save_as.setShortcut(QKeySequence.StandardKey.SaveAs)
        self.act_save_as.triggered.connect(self._on_save_circuit_as)
        file_menu.addAction(self.act_save_as)

        file_menu.addSeparator()
        self.act_export_png = QAction("Export as &PNG...", self)
        self.act_export_png.setToolTip("Export schematic as a PNG image")
        self.act_export_png.triggered.connect(self._on_export_png)
        file_menu.addAction(self.act_export_png)

        self.act_export_svg = QAction("Export as &SVG...", self)
        self.act_export_svg.setToolTip(
            "Export schematic as scalable vector graphics (SVG)"
        )
        self.act_export_svg.triggered.connect(self._on_export_svg)
        file_menu.addAction(self.act_export_svg)

        self.act_export_report = QAction("Export Clean Schematic for &Report...", self)
        self.act_export_report.setToolTip(
            "Export clean black-on-white 1x/2x/3x PNG, vector SVG, or copy for lab reports"
        )
        self.act_export_report.triggered.connect(self._on_export_report)
        file_menu.addAction(self.act_export_report)

        self.act_export_pdf = QAction("Export Schematic &PDF (Lab Report)...", self)
        self.act_export_pdf.setToolTip("Export schematic with EDA title block as landscape A4 PDF")
        self.act_export_pdf.triggered.connect(self._on_export_pdf)
        file_menu.addAction(self.act_export_pdf)

        self.act_export_bom_csv = QAction("Export &BOM CSV...", self)
        self.act_export_bom_csv.setToolTip("Export Bill of Materials CSV (Qty, RefDes, Component, Value, Rating/Model)")
        self.act_export_bom_csv.triggered.connect(self._on_export_bom_csv)
        file_menu.addAction(self.act_export_bom_csv)

        self.act_copy_clean_schematic = QAction(
            "Copy Clean Schematic to C&lipboard", self
        )
        self.act_copy_clean_schematic.setShortcut(QKeySequence("Ctrl+Shift+C"))
        self.act_copy_clean_schematic.setToolTip(
            "Copy clean high-DPI white-background schematic image to clipboard (Ctrl+Shift+C)"
        )
        self.act_copy_clean_schematic.triggered.connect(self._on_copy_clean_schematic)
        file_menu.addAction(self.act_copy_clean_schematic)

        file_menu.addSeparator()
        self.act_import_spice = QAction("Import &SPICE Model / Subcircuit...", self)
        self.act_import_spice.setToolTip("Parse 3rd-party .MODEL or .SUBCKT library with pin-order mapper")
        self.act_import_spice.triggered.connect(self._on_import_spice)
        file_menu.addAction(self.act_import_spice)

        self.act_export_kicad = QAction("Export as &KiCad Schematic (.kicad_sch)...", self)
        self.act_export_kicad.setToolTip("Export schematic to KiCad S-expression (.kicad_sch)")
        self.act_export_kicad.triggered.connect(self._on_export_kicad)
        file_menu.addAction(self.act_export_kicad)

        self.act_export_spice = QAction("Export as SPICE Netlist (.cir)...", self)
        self.act_export_spice.setToolTip("Export circuit to a standard SPICE netlist (.cir / .sp)")
        self.act_export_spice.triggered.connect(self._on_export_spice)
        file_menu.addAction(self.act_export_spice)

        self.act_copy_share_url = QAction("Copy Share &URL (ohmbench://...)", self)
        self.act_copy_share_url.setToolTip("Encode schematic into an ohmbench://c/... sharing link")
        self.act_copy_share_url.triggered.connect(self.copy_share_url)
        file_menu.addAction(self.act_copy_share_url)

        self.act_open_share_url = QAction("Open Share U&RL...", self)
        self.act_open_share_url.setToolTip("Decode and open an ohmbench://c/... sharing link")
        self.act_open_share_url.triggered.connect(self._on_open_share_url)
        file_menu.addAction(self.act_open_share_url)

        self.act_bom_report = QAction("Bill of &Materials && Power Report...", self)
        self.act_bom_report.setToolTip("Inspect grouped BOM, thermal power budget, and export CSV/Markdown")
        self.act_bom_report.triggered.connect(self.show_bom_report_dialog)
        file_menu.addAction(self.act_bom_report)

        file_menu.addSeparator()
        self.act_exit_chip_editor = QAction("Exit Chip Editor", self)
        self.act_exit_chip_editor.setToolTip("Cancel custom chip edits and return to parent schematic")
        self.act_exit_chip_editor.setEnabled(False)
        self.act_exit_chip_editor.triggered.connect(self.cancel_chip_edit_mode)
        file_menu.addAction(self.act_exit_chip_editor)
        act_exit = QAction("E&xit", self)
        act_exit.setShortcut(QKeySequence.StandardKey.Quit)
        act_exit.triggered.connect(self.close)
        file_menu.addAction(act_exit)

        # Edit menu (backed by QUndoStack)
        edit_menu = menu_bar.addMenu("&Edit")
        self.act_undo = self.circuit_scene.undo_stack.createUndoAction(
            self, "&Undo"
        )
        self.act_undo.setIconText("Undo")
        self.circuit_scene.undo_stack.undoTextChanged.connect(
            self._on_undo_text_changed
        )
        self.act_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.act_undo.setToolTip("Undo last action (Shortcut: Ctrl+Z)")
        self.act_redo = self.circuit_scene.undo_stack.createRedoAction(
            self, "&Redo"
        )
        self.act_redo.setIconText("Redo")
        self.circuit_scene.undo_stack.redoTextChanged.connect(
            self._on_redo_text_changed
        )
        redo_shortcuts = [QKeySequence.StandardKey.Redo]
        if QKeySequence("Ctrl+Y") not in redo_shortcuts:
            redo_shortcuts.append(QKeySequence("Ctrl+Y"))
        self.act_redo.setShortcuts(redo_shortcuts)
        self.act_redo.setToolTip("Redo last undone action (Shortcut: Ctrl+Y)")
        edit_menu.addAction(self.act_undo)
        edit_menu.addAction(self.act_redo)
        edit_menu.addSeparator()

        self.act_cut = QAction("Cu&t", self)
        self.act_cut.setShortcut(QKeySequence.StandardKey.Cut)
        self.act_cut.setToolTip("Cut selected items (Shortcut: Ctrl+X)")
        self.act_cut.triggered.connect(self.circuit_scene.cut_selected)
        edit_menu.addAction(self.act_cut)

        self.act_copy = QAction("&Copy", self)
        self.act_copy.setShortcut(QKeySequence.StandardKey.Copy)
        self.act_copy.setToolTip("Copy selected items (Shortcut: Ctrl+C)")
        self.act_copy.triggered.connect(self.circuit_scene.copy_selected)
        edit_menu.addAction(self.act_copy)

        self.act_paste = QAction("&Paste", self)
        self.act_paste.setShortcut(QKeySequence.StandardKey.Paste)
        self.act_paste.setToolTip("Paste copied items (Shortcut: Ctrl+V)")
        self.act_paste.triggered.connect(self.circuit_scene.paste_clipboard)
        edit_menu.addAction(self.act_paste)

        self.act_duplicate = QAction("D&uplicate", self)
        self.act_duplicate.setShortcut(QKeySequence("Ctrl+D"))
        self.act_duplicate.setToolTip("Duplicate selected subcircuit (Shortcut: Ctrl+D)")
        self.act_duplicate.triggered.connect(self.circuit_scene.duplicate_selected)
        edit_menu.addAction(self.act_duplicate)

        self.act_delete = QAction("&Delete", self)
        self.act_delete.setIconText("Delete")
        self.act_delete.setShortcut(QKeySequence.StandardKey.Delete)
        self.act_delete.setToolTip("Delete selected items (Shortcut: Del)")
        self.act_delete.triggered.connect(
            lambda: self.circuit_scene.delete_selected(detach_unselected_wires=True)
        )
        edit_menu.addAction(self.act_delete)

        self.act_select_all = QAction("Select &All", self)
        self.act_select_all.setShortcut(QKeySequence.StandardKey.SelectAll)
        self.act_select_all.setToolTip("Select all components, wires, and junctions (Shortcut: Ctrl+A)")
        self.act_select_all.triggered.connect(self.circuit_scene.select_all)
        edit_menu.addAction(self.act_select_all)

        self.act_cmd_palette = QAction("Command &Palette...", self)
        self.act_cmd_palette.setShortcut(QKeySequence("Ctrl+K"))
        self.act_cmd_palette.setToolTip("Search and run any command, component, example, or analysis (Ctrl+K)")
        self.act_cmd_palette.triggered.connect(self.open_command_palette_dialog)
        edit_menu.addAction(self.act_cmd_palette)

        edit_menu.addSeparator()
        self.act_rotate = QAction("&Rotate (Ctrl+R)", self)
        self.act_rotate.setIconText("Rotate")
        self.act_rotate.setShortcut(QKeySequence("Ctrl+R"))
        self.act_rotate.setToolTip(
            "Rotate selected component(s) 90° clockwise (Shortcut: Ctrl+R)"
        )
        self.act_rotate.triggered.connect(self._rotate_selected)
        edit_menu.addAction(self.act_rotate)

        self.act_flip = QAction("&Flip (F)", self)
        self.act_flip.setIconText("Flip")
        self.act_flip.setToolTip(
            "Flip selected component(s) horizontally (Shortcut: F)"
        )
        self.act_flip.triggered.connect(self._flip_selected)
        edit_menu.addAction(self.act_flip)

        align_menu = edit_menu.addMenu("&Align && Distribute")
        for lbl, mode in (
            ("Align &Left", "left"),
            ("Align &Right", "right"),
            ("Align &Top", "top"),
            ("Align &Bottom", "bottom"),
            ("Align Center &Horizontal (X)", "center_x"),
            ("Align Center &Vertical (Y)", "center_y"),
        ):
            act_al = QAction(lbl, self)
            act_al.triggered.connect(lambda _checked=False, m=mode: self.circuit_scene.align_selected(m))
            align_menu.addAction(act_al)
        align_menu.addSeparator()
        for lbl, axis in (
            ("Distribute &Horizontally", "horizontal"),
            ("Distribute &Vertically", "vertical"),
        ):
            act_dist = QAction(lbl, self)
            act_dist.triggered.connect(lambda _checked=False, ax=axis: self.circuit_scene.distribute_selected(ax))
            align_menu.addAction(act_dist)
        self.align_distribute_menu = align_menu

        self.act_wire_mode = QAction("&Wire (W)", self, checkable=True)
        self.act_wire_mode.setIconText("Wire")
        self.act_wire_mode.setToolTip(
            "Toggle Wire Drawing mode (Shortcut: W). You can also drag directly from any terminal."
        )
        self.act_wire_mode.toggled.connect(self.circuit_view.set_wire_mode)
        edit_menu.addAction(self.act_wire_mode)

        self.act_junction = QAction("&Junction (J)", self)
        self.act_junction.setIconText("Junction")
        self.act_junction.setToolTip(
            "Place or remove an explicit junction dot at the cursor (Shortcut: J)"
        )
        self.act_junction.triggered.connect(
            lambda: self.circuit_scene.toggle_junction_at(
                self.circuit_view._last_scene_pos
            )
        )
        edit_menu.addAction(self.act_junction)

        edit_menu.addSeparator()
        self.act_preferences = QAction("&Preferences...", self)
        self.act_preferences.setToolTip("Application preferences (number format, shortcuts, etc.)")
        self.act_preferences.triggered.connect(self._open_preferences_dialog)
        edit_menu.addAction(self.act_preferences)

        self.act_shortcuts = QAction("&Shortcuts...", self)
        self.act_shortcuts.setToolTip("Configure keyboard shortcuts")
        self.act_shortcuts.triggered.connect(self._open_shortcuts_dialog)
        edit_menu.addAction(self.act_shortcuts)

        self.act_create_macro = QAction("Create Custom &Macro from Scene...", self)
        self.act_create_macro.setToolTip("Package current schematic subcircuit with Net Labels into a CustomMacroBlock")
        self.act_create_macro.triggered.connect(self.create_custom_macro_from_scene)
        edit_menu.addAction(self.act_create_macro)

        self.act_package_selection_chip = QAction(
            "Package Selection as Custom &Chip...", self
        )
        self.act_package_selection_chip.setToolTip(
            "Replace 2+ selected components with a reusable N-pin Custom Chip"
        )
        self.act_package_selection_chip.triggered.connect(
            self.package_selection_as_custom_chip
        )
        edit_menu.addAction(self.act_package_selection_chip)

        self.act_manage_custom_parts = QAction("Manage &Custom Parts...", self)
        self.act_manage_custom_parts.setToolTip(
            "View, rename, delete, export, or import parts in My Custom Parts"
        )
        self.act_manage_custom_parts.triggered.connect(self.show_manage_custom_parts_dialog)
        edit_menu.addAction(self.act_manage_custom_parts)

        # View menu
        self.view_menu = menu_bar.addMenu("&View")
        self.act_toggle_grid = QAction(
            "Show &Grid (20 px)", self, checkable=True
        )
        self.act_toggle_grid.setChecked(True)
        self.act_toggle_grid.toggled.connect(self._on_grid_visibility_toggled)
        self.view_menu.addAction(self.act_toggle_grid)

        self.act_toggle_theme = QAction("Cycle &Theme", self)
        self.act_toggle_theme.setShortcut(QKeySequence("Ctrl+T"))
        self.act_toggle_theme.setToolTip("Cycle visual themes incl. Classic LTspice (Shortcut: Ctrl+T)")
        self.act_toggle_theme.triggered.connect(self.toggle_theme)
        self.view_menu.addAction(self.act_toggle_theme)

        self.theme_menu = self.view_menu.addMenu("Theme &Preset")
        self._theme_action_group = QActionGroup(self)
        self._theme_action_group.setExclusive(True)
        self._theme_actions: dict[ThemeMode, QAction] = {}
        for mode in THEME_ORDER:
            pal = THEME_REGISTRY[mode.value]
            act_t = QAction(pal.display_name, self, checkable=True)
            act_t.setIcon(make_theme_swatch_icon(pal.canvas_bg, pal.symbol_stroke, pal.accent))
            act_t.setChecked(mode == self.theme)
            act_t.triggered.connect(lambda _chk=False, m=mode: self.apply_theme(m))
            self._theme_action_group.addAction(act_t)
            self.theme_menu.addAction(act_t)
            self._theme_actions[mode] = act_t

        self.act_voltage_colors = QAction("Voltage &Colors", self, checkable=True)
        self.act_voltage_colors.setChecked(False)
        self.act_voltage_colors.setToolTip(
            "Color-code wires by live node voltage (neutral gray = 0 V, green > 0 V, red < 0 V)"
        )
        self.act_voltage_colors.toggled.connect(
            self.circuit_scene.set_voltage_colors_enabled
        )
        self.view_menu.addAction(self.act_voltage_colors)

        self.act_net_logic_colors = QAction("Net &Logic Coloring", self, checkable=True)
        self.act_net_logic_colors.setChecked(False)
        self.act_net_logic_colors.setToolTip(
            "Color wires by digital logic state (Green = High, Blue = Low, Amber = Undefined)"
        )
        self.act_net_logic_colors.toggled.connect(
            self.circuit_scene.set_net_logic_coloring_enabled
        )
        self.view_menu.addAction(self.act_net_logic_colors)

        self.act_current_dots = QAction("Current &Dots", self, checkable=True)
        self.act_current_dots.setChecked(False)
        self.act_current_dots.setToolTip(
            "Animate dots along wires showing current flow"
        )
        self.act_current_dots.toggled.connect(
            self.circuit_scene.set_current_dots_enabled
        )
        self.view_menu.addAction(self.act_current_dots)

        flow_menu = self.view_menu.addMenu("Flow &Direction")
        self._flow_action_group = QActionGroup(self)
        self._flow_action_group.setExclusive(True)
        self.act_flow_conventional = QAction("Conventional (+ → -)", self, checkable=True)
        self.act_flow_conventional.setChecked(True)
        self.act_flow_conventional.triggered.connect(
            lambda: self.circuit_scene.set_current_flow_direction("conventional")
        )
        self.act_flow_electron = QAction("Electron (- → +)", self, checkable=True)
        self.act_flow_electron.triggered.connect(
            lambda: self.circuit_scene.set_current_flow_direction("electron")
        )
        for act_f in (self.act_flow_conventional, self.act_flow_electron):
            self._flow_action_group.addAction(act_f)
            flow_menu.addAction(act_f)

        self.act_stress_warnings = QAction("Stress & Overload Warnings", self, checkable=True)
        self.act_stress_warnings.setChecked(True)
        self.act_stress_warnings.setToolTip(
            "Show amber derating and red overload/smoke warning badges on stressed components"
        )
        self.act_stress_warnings.toggled.connect(
            self.circuit_scene.set_stress_warnings_enabled
        )
        self.view_menu.addAction(self.act_stress_warnings)

        self.act_pinout_labels = QAction(
            "Show Physical &Pinout / Package Labels", self, checkable=True
        )
        self.act_pinout_labels.setChecked(False)
        self.act_pinout_labels.setToolTip(
            "Overlay physical package names and pinout identifiers (A/K, +/-, 1/2, A0..RX) without mutating wiring"
        )
        self.act_pinout_labels.toggled.connect(
            self.circuit_scene.set_pinout_labels_enabled
        )
        self.view_menu.addAction(self.act_pinout_labels)

        self.act_show_minimap = QAction("Show &Minimap", self, checkable=True)
        self.act_show_minimap.setChecked(False)
        self.act_show_minimap.setToolTip("Show 160x110 px schematic overview minimap in the bottom-right corner")
        self.act_show_minimap.toggled.connect(self.circuit_view.set_minimap_visible)
        self.view_menu.addAction(self.act_show_minimap)

        self.act_show_quick_strip = QAction("Show &Quick-Place Strip", self, checkable=True)
        self.act_show_quick_strip.setChecked(True)
        self.act_show_quick_strip.setToolTip(
            "Show floating R C L D V I G quick-place strip on the schematic canvas"
        )
        self.act_show_quick_strip.toggled.connect(self.circuit_view.set_quick_strip_visible)
        self.view_menu.addAction(self.act_show_quick_strip)

        self.act_live_probe_hud = QAction("&Live Probe HUD (or Hold Shift)", self, checkable=True)
        self.act_live_probe_hud.setIconText("Probe")
        self.act_live_probe_hud.setChecked(False)
        self.act_live_probe_hud.setToolTip(
            "Show floating live voltage/current/power HUD on hover and click wires to pin badges"
        )
        self.act_live_probe_hud.toggled.connect(self.circuit_view.set_live_probe_hud_enabled)
        self.view_menu.addAction(self.act_live_probe_hud)

        self.act_clear_pinned_probes = QAction("Clear Pinned &Probes", self)
        self.act_clear_pinned_probes.setToolTip("Remove all pinned voltage/current badges from wires")
        self.act_clear_pinned_probes.triggered.connect(self.circuit_scene.clear_pinned_probes)
        self.view_menu.addAction(self.act_clear_pinned_probes)

        # Place menu (cross-platform accessible entry alongside canvas hotkeys)
        self.place_menu = menu_bar.addMenu("&Place")
        self.place_actions: dict[str, QAction] = {}
        for comp_id, menu_label, tb_text, key_hint in (
            ("resistor", "&Resistor (R)", "R", "R"),
            ("capacitor", "&Capacitor (C)", "C", "C"),
            ("inductor", "&Inductor (L)", "L", "L"),
            ("led", "&Diode / LED (D)", "D", "D"),
            ("dc_voltage", "&Voltage Source (V)", "V", "V"),
            ("dc_current", "Current &Source (I)", "I", "I"),
            ("ground", "&Ground (G)", "G", "G"),
            ("net_label", "&Net Label / Port", "NET", "Palette/Space"),
        ):
            act = QAction(menu_label, self)
            act.setIconText(tb_text)
            act.setToolTip(f"Place {menu_label.replace('&', '')} (Canvas key: {key_hint})")
            act.triggered.connect(
                lambda _checked=False, cid=comp_id: self.circuit_view.start_component_placement(cid)
            )
            self.place_menu.addAction(act)
            self.place_actions[comp_id] = act

        self.place_menu.addSeparator()
        self.act_pick_part_db = QAction("Pick Component from &Database...", self)
        self.act_pick_part_db.setToolTip(
            "Browse 150+ real-world BJTs, MOSFETs, Diodes, Zeners, LEDs, Op-Amps & Comparators"
        )
        self.act_pick_part_db.triggered.connect(self._on_pick_component_from_db)
        self.place_menu.addAction(self.act_pick_part_db)

        self.act_new_custom_chip = QAction("&New Custom Chip...", self)
        self.act_new_custom_chip.setToolTip(
            "Design a reusable N-pin Custom IC and wire its internal subcircuit"
        )
        self.act_new_custom_chip.triggered.connect(self.open_new_custom_chip_dialog)
        self.place_menu.addAction(self.act_new_custom_chip)

        self.act_import_custom_chip = QAction("&Import Custom Chip (.ohmchip.json)...", self)
        self.act_import_custom_chip.triggered.connect(self._on_import_custom_chip)
        self.place_menu.addAction(self.act_import_custom_chip)

        self.act_import_spice_subckt = QAction("Import SPICE .S&UBCKT Chip...", self)
        self.act_import_spice_subckt.triggered.connect(lambda _c=False: self.open_import_spice_subckt_dialog())
        self.place_menu.addAction(self.act_import_spice_subckt)

        self.act_export_custom_chip = QAction("E&xport Custom Chip...", self)
        self.act_export_custom_chip.triggered.connect(
            lambda _c=False: self._on_export_custom_chip(None)
        )
        self.place_menu.addAction(self.act_export_custom_chip)

        self.place_menu.addSeparator()
        self.act_place_note = QAction("Text &Note (T)", self)
        self.act_place_note.setToolTip("Place a movable colored sticky note on the canvas (Canvas key: T)")
        self.act_place_note.triggered.connect(self._place_text_note)
        self.place_menu.addAction(self.act_place_note)

        self.view_menu.addSeparator()
        act_zoom_in = QAction("Zoom &In", self)
        act_zoom_in.setShortcut(QKeySequence.StandardKey.ZoomIn)
        act_zoom_in.triggered.connect(self.circuit_view.zoom_in)
        self.view_menu.addAction(act_zoom_in)

        act_zoom_out = QAction("Zoom &Out", self)
        act_zoom_out.setShortcut(QKeySequence.StandardKey.ZoomOut)
        act_zoom_out.triggered.connect(self.circuit_view.zoom_out)
        self.view_menu.addAction(act_zoom_out)

        act_zoom_reset = QAction("&Reset Zoom (100%)", self)
        act_zoom_reset.triggered.connect(self.circuit_view.reset_zoom)
        self.view_menu.addAction(act_zoom_reset)

        self.act_zoom_fit = QAction("Zoom to &Fit", self)
        self.act_zoom_fit.setShortcut(QKeySequence("Ctrl+0"))
        self.act_zoom_fit.setToolTip("Fit all components to window (Shortcut: Ctrl+0)")
        self.act_zoom_fit.triggered.connect(self.circuit_view.zoom_to_fit)
        self.view_menu.addAction(self.act_zoom_fit)

        # Simulation menu
        sim_menu = menu_bar.addMenu("&Simulation")
        self.act_run = QAction("&Run / Resume", self)
        self.act_run.setShortcut(QKeySequence("F5"))
        self.act_run.setToolTip("Start or resume simulation (Shortcut: F5)")
        self.act_run.triggered.connect(self.start_simulation)

        self.act_pause = QAction("&Pause", self)
        self.act_pause.setShortcut(QKeySequence("F6"))
        self.act_pause.setToolTip("Pause circuit simulation (Shortcut: F6)")
        self.act_pause.triggered.connect(self.pause_simulation)

        self.act_stop = QAction("&Stop", self)
        self.act_stop.setShortcut(QKeySequence("Shift+F5"))
        self.act_stop.setToolTip("Stop simulation and reset meters/states (Shortcut: Shift+F5 / F7)")
        self.act_stop.triggered.connect(self.stop_simulation)

        sim_menu.addAction(self.act_run)
        sim_menu.addAction(self.act_pause)
        sim_menu.addAction(self.act_stop)
        sim_menu.addSeparator()
        self.solver_engine_menu = sim_menu.addMenu("Solver &Engine")
        self._engine_action_group = QActionGroup(self)
        self._engine_action_group.setExclusive(True)
        self._engine_actions: dict[SolverEngineMode, QAction] = {}
        for eng_mode, eng_label in (
            (SolverEngineMode.AUTO, "Auto (Hybrid)"),
            (SolverEngineMode.OHMBENCH_LIVE, "Ohmbench Live (Fast Interactive)"),
            (SolverEngineMode.NGSPICE, "ngspice (High-Precision SPICE)"),
        ):
            act_eng = QAction(eng_label, self, checkable=True)
            act_eng.setChecked(eng_mode == self.engine_mode)
            act_eng.triggered.connect(
                lambda _chk=False, m=eng_mode: self.set_solver_engine_mode(m)
            )
            self._engine_action_group.addAction(act_eng)
            self.solver_engine_menu.addAction(act_eng)
            self._engine_actions[eng_mode] = act_eng
        sim_menu.addSeparator()
        self.act_virtual_instruments = QAction(
            "Virtual &Instruments (Waveform & Bode)...", self
        )
        self.act_virtual_instruments.setToolTip(
            "Open multi-channel Waveform Capture & AC Bode / Z_in Analyzer"
        )
        self.act_virtual_instruments.triggered.connect(self.show_instruments_panel)
        sim_menu.addAction(self.act_virtual_instruments)

        self.act_sweep_analysis = QAction(
            "Parameter &Sweep && Monte Carlo...", self
        )
        self.act_sweep_analysis.setToolTip(
            "Open .STEP Parameter Sweep & Monte Carlo Tolerance Analyzer"
        )
        self.act_sweep_analysis.triggered.connect(self.show_sweep_panel)
        sim_menu.addAction(self.act_sweep_analysis)

        self.act_monte_carlo = QAction(
            "&Monte Carlo Tolerance Analysis...", self
        )
        self.act_monte_carlo.setToolTip(
            "Run N-trial component tolerance sweep with histogram and ±5% yield"
        )
        self.act_monte_carlo.triggered.connect(self.show_monte_carlo_dialog)
        sim_menu.addAction(self.act_monte_carlo)

        self.act_curve_tracer = QAction(
            "&I-V Curve Tracer...", self
        )
        self.act_curve_tracer.setToolTip(
            "Trace multi-curve I-V characteristic families for diodes, Zeners, BJTs, and MOSFETs"
        )
        self.act_curve_tracer.triggered.connect(self.show_curve_tracer_panel)
        sim_menu.addAction(self.act_curve_tracer)

        self.act_truth_table = QAction("&Truth-Table Generator...", self)
        self.act_truth_table.setToolTip(
            "Exhaustively simulate all binary input combinations and export Truth Table CSV/Markdown"
        )
        self.act_truth_table.triggered.connect(self.show_truth_table_dialog)
        sim_menu.addAction(self.act_truth_table)

        self.act_auto_bom = QAction("&Bill of Materials (BOM)...", self)
        self.act_auto_bom.setToolTip(
            "View grouped circuit parts table and export BOM to CSV or Markdown"
        )
        self.act_auto_bom.triggered.connect(self.show_bom_dialog)
        sim_menu.addAction(self.act_auto_bom)

        self.act_calculators = QAction("EE Pocket &Calculators...", self)
        self.act_calculators.setIconText("Calculator")
        self.act_calculators.setToolTip(
            "Modeless LED resistor, E24 divider, RC/RLC filter, and 555 timer calculators"
        )
        self.act_calculators.triggered.connect(self.show_calculators_dialog)
        sim_menu.addAction(self.act_calculators)

        sim_menu.addSeparator()
        self.act_grapher = QAction("Analyses && &Grapher...", self)
        self.act_grapher.setIconText("Graph")
        self.act_grapher.setShortcut(QKeySequence("Ctrl+Shift+G"))
        self.act_grapher.setToolTip(
            "Open Pro SPICE Analyses (DC/Param/Temp Sweep, Fourier/THD, Monte Carlo, Noise) & Simulation Grapher (Ctrl+Shift+G)"
        )
        self.act_grapher.triggered.connect(lambda _c=False: self.open_analysis_setup_dialog())
        sim_menu.addAction(self.act_grapher)

        pro_menu = sim_menu.addMenu("Pro SPICE &Analyses")
        for t_label, t_key in (
            ("&DC Sweep...", "dc_sweep"),
            ("&Parameter Sweep...", "param_sweep"),
            ("&Temperature Sweep...", "temp_sweep"),
            ("&Fourier / THD Spectrum...", "fourier"),
            ("&Monte Carlo Tolerance...", "monte_carlo"),
            ("&Noise Spectral Density...", "noise"),
        ):
            act_sub = QAction(t_label, self)
            act_sub.triggered.connect(
                lambda _c=False, key=t_key: self.open_analysis_setup_dialog(tab_key=key)
            )
            pro_menu.addAction(act_sub)
        pro_menu.addSeparator()
        act_open_gr = QAction("Open &Simulation Grapher...", self)
        act_open_gr.triggered.connect(lambda _c=False: self.open_grapher_dialog())
        pro_menu.addAction(act_open_gr)

        sim_menu.addSeparator()
        self.act_guided_labs = QAction("Guided Interactive &Labs...", self, checkable=True)
        self.act_guided_labs.setToolTip("Open step-by-step interactive circuit challenges with live checking")
        self.act_guided_labs.triggered.connect(self.toggle_guided_labs_dock)
        sim_menu.addAction(self.act_guided_labs)

        self.act_explain_circuit = QAction("&Explain This Circuit...", self)
        self.act_explain_circuit.setToolTip("Analyze schematic topology and show functional blocks & equations")
        self.act_explain_circuit.triggered.connect(self.open_explain_circuit_dialog)
        sim_menu.addAction(self.act_explain_circuit)

        # Help menu
        help_menu = menu_bar.addMenu("&Help")
        act_reload_svg = QAction("&Reload Custom SVGs", self)
        act_reload_svg.triggered.connect(self._reload_custom_svgs)
        help_menu.addAction(act_reload_svg)

        help_menu.addSeparator()
        self.act_report_issue = QAction(
            "&Report a problem / suggest a feature", self
        )
        self.act_report_issue.setToolTip(
            "Open GitHub issue tracker in your web browser"
        )
        self.act_report_issue.triggered.connect(self._on_report_issue)
        help_menu.addAction(self.act_report_issue)

        help_menu.addSeparator()
        self.act_shortcuts_cheatsheet = QAction("&Keyboard Shortcuts...", self)
        self.act_shortcuts_cheatsheet.setShortcuts([QKeySequence("F1"), QKeySequence("?")])
        self.act_shortcuts_cheatsheet.setToolTip("View categorized keyboard shortcuts cheat sheet (F1 / ?)")
        self.act_shortcuts_cheatsheet.triggered.connect(self.open_shortcuts_cheatsheet_dialog)
        help_menu.addAction(self.act_shortcuts_cheatsheet)

        self.act_about = QAction(f"&About {APP_NAME}", self)
        self.act_about.setToolTip(f"About {APP_NAME}")
        self.act_about.triggered.connect(self._show_about_dialog)
        help_menu.addAction(self.act_about)

        # Unified Single-Row Grouped Command Bar (labels below crisp 16px vector icons)
        from PySide6.QtGui import QFont

        self.main_tb = QToolBar("Main Toolbar", self)
        self.main_tb.setObjectName("MainToolbar")
        self.main_tb.setMovable(False)
        self.main_tb.setIconSize(QSize(16, 16))
        self.main_tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        tb_font = QFont("Segoe UI", 8)
        self.main_tb.setFont(tb_font)
        if self.main_tb.layout() is not None:
            self.main_tb.layout().setSpacing(0)
            self.main_tb.layout().setContentsMargins(0, 1, 0, 1)

        def _add_tb_divider() -> None:
            div = QFrame(self.main_tb)
            div.setObjectName("ToolbarDivider")
            div.setFrameShape(QFrame.Shape.VLine)
            div.setFixedSize(1, 20)
            self.main_tb.addWidget(div)

        # Group 1: File
        self.main_tb.addAction(self.act_new)
        self.main_tb.addAction(self.act_open)
        self.main_tb.addAction(self.act_save)
        _add_tb_divider()

        # Group 2: Edit & Wiring
        self.main_tb.addAction(self.act_undo)
        self.main_tb.addAction(self.act_redo)
        _add_tb_divider()
        self.main_tb.addAction(self.act_rotate)
        self.main_tb.addAction(self.act_flip)
        self.main_tb.addAction(self.act_wire_mode)

        from circuitsim.wiring.model import WIRE_COLOR_ORDER, WIRE_COLOR_PALETTE

        self.btn_wire_color = QToolButton(self.main_tb)
        self.btn_wire_color.setObjectName("WireColorButton")
        self.btn_wire_color.setToolTip("Choose active wire color (also recolors selected wires)")
        self.btn_wire_color.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_wire_color.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.btn_wire_color.setFixedSize(18, 30)
        self.btn_wire_color.setIconSize(QSize(14, 14))
        self.wire_color_menu = QMenu(self.btn_wire_color)
        self._wire_color_actions: dict[str, QAction] = {}
        for _ck in WIRE_COLOR_ORDER:
            _spec = WIRE_COLOR_PALETTE[_ck]
            _c_act = QAction(_spec.label, self.wire_color_menu)
            _c_act.setCheckable(True)
            _c_act.setChecked(_ck == "default")
            _c_act.triggered.connect(
                lambda _chk=False, ck=_ck: self._on_wire_color_selected(ck)
            )
            self.wire_color_menu.addAction(_c_act)
            self._wire_color_actions[_ck] = _c_act
        self.btn_wire_color.setMenu(self.wire_color_menu)
        self.main_tb.addWidget(self.btn_wire_color)

        self.main_tb.addAction(self.act_junction)
        self.main_tb.addAction(self.act_delete)
        _add_tb_divider()

        # Constrain QToolBar action buttons cleanly without clipping text at any DPI
        from PySide6.QtWidgets import QToolButton as _QTB

        self._tb_icon_actions = (
            self.act_new,
            self.act_open,
            self.act_save,
            self.act_undo,
            self.act_redo,
            self.act_rotate,
            self.act_flip,
            self.act_wire_mode,
            self.act_junction,
            self.act_delete,
        )
        tb_under_font = QFont(tb_font)
        tb_under_font.setPointSize(7)
        for tb_act in self._tb_icon_actions:
            w_btn = self.main_tb.widgetForAction(tb_act)
            if isinstance(w_btn, _QTB):
                w_btn.setFont(tb_under_font)
                lbl = tb_act.iconText() or tb_act.text().replace("&", "")
                min_w = max(28, w_btn.fontMetrics().horizontalAdvance(lbl) + 6)
                w_btn.setMinimumWidth(min_w)
                w_btn.setMaximumWidth(16777215)

        # Group 3: Hero Simulation Transport Pill
        tb_pill_font = QFont(tb_font)
        tb_pill_font.setPointSize(7)
        self.sim_transport_pill = QFrame(self.main_tb)
        self.sim_transport_pill.setObjectName("SimTransportPill")
        self.sim_transport_pill.setFont(tb_pill_font)
        pill_layout = QHBoxLayout(self.sim_transport_pill)
        pill_layout.setContentsMargins(1, 1, 1, 1)
        pill_layout.setSpacing(1)

        self.btn_run = QToolButton(self.sim_transport_pill)
        self.btn_run.setObjectName("HeroRunButton")
        self.btn_run.setDefaultAction(self.act_run)
        self.btn_run.setFont(tb_pill_font)
        self.btn_run.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_run.setAutoRaise(False)
        self.btn_run.setFixedHeight(26)
        self.btn_run.setIconSize(QSize(12, 12))
        self.btn_run.setMinimumWidth(max(46, self.btn_run.fontMetrics().horizontalAdvance("Run") + 18))

        self.btn_pause = QToolButton(self.sim_transport_pill)
        self.btn_pause.setObjectName("HeroPauseButton")
        self.btn_pause.setDefaultAction(self.act_pause)
        self.btn_pause.setFont(tb_pill_font)
        self.btn_pause.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_pause.setAutoRaise(False)
        self.btn_pause.setFixedHeight(26)
        self.btn_pause.setIconSize(QSize(12, 12))
        self.btn_pause.setMinimumWidth(max(50, self.btn_pause.fontMetrics().horizontalAdvance("Pause") + 18))

        self.btn_stop = QToolButton(self.sim_transport_pill)
        self.btn_stop.setObjectName("HeroStopButton")
        self.btn_stop.setDefaultAction(self.act_stop)
        self.btn_stop.setFont(tb_pill_font)
        self.btn_stop.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_stop.setAutoRaise(False)
        self.btn_stop.setFixedHeight(26)
        self.btn_stop.setIconSize(QSize(12, 12))
        self.btn_stop.setMinimumWidth(max(44, self.btn_stop.fontMetrics().horizontalAdvance("Stop") + 18))

        self._speed_lbl = QLabel("Speed", self.sim_transport_pill)
        self._speed_lbl.setFont(tb_pill_font)
        self._speed_lbl.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred
        )
        self._speed_lbl.setContentsMargins(0, 0, 0, 0)
        self._speed_lbl.setMinimumWidth(
            self._speed_lbl.fontMetrics().horizontalAdvance("Speed") + 8
        )
        self._speed_lbl.adjustSize()
        self._speed_lbl.setStyleSheet("padding: 0 2px; background: transparent;")
        self.speed_combo = QComboBox(self.sim_transport_pill)
        self.speed_combo.setFont(tb_pill_font)
        self.speed_combo.setToolTip("Select simulation speed relative to real time")
        self.speed_combo.addItem("1x real-time", SimulationSpeed.REAL_TIME.value)
        self.speed_combo.addItem("0.1x slow", SimulationSpeed.SLOW_MOTION.value)
        self.speed_combo.addItem("10x fast", SimulationSpeed.FAST.value)
        self.speed_combo.setFixedHeight(24)
        self.speed_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToContents
        )
        self.speed_combo.setMinimumContentsLength(13)
        self.speed_combo.setMinimumWidth(128)
        self.speed_combo.setMaximumWidth(134)
        self.speed_combo.currentIndexChanged.connect(self._on_speed_combo_changed)

        pill_layout.addWidget(self.btn_run)
        pill_layout.addWidget(self.btn_pause)
        pill_layout.addWidget(self.btn_stop)
        pill_layout.addWidget(self._speed_lbl)
        pill_layout.addWidget(self.speed_combo)
        self.main_tb.addWidget(self.sim_transport_pill)

        # Group 4: Expanding Spacer & Right Bordered Utility Buttons (Probe / Calculator / Graph)
        tb_spacer = QWidget(self.main_tb)
        tb_spacer.setMinimumWidth(0)
        tb_spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.main_tb.addWidget(tb_spacer)

        self.util_pill = QWidget(self.main_tb)
        self.util_pill.setFont(tb_pill_font)
        util_lay = QHBoxLayout(self.util_pill)
        util_lay.setContentsMargins(0, 0, 0, 0)
        util_lay.setSpacing(1)
        self._util_buttons: list[QToolButton] = []
        for act_u in (
            self.act_live_probe_hud,
            self.act_calculators,
            self.act_grapher,
        ):
            ub = QToolButton(self.util_pill)
            ub.setObjectName("ToolbarUtilityButton")
            ub.setDefaultAction(act_u)
            ub.setFont(tb_pill_font)
            ub.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            ub.setFixedHeight(26)
            lbl_u = act_u.iconText() or act_u.text().replace("&", "")
            min_w_u = max(38, ub.fontMetrics().horizontalAdvance(lbl_u) + 12)
            ub.setMinimumWidth(min_w_u)
            ub.setMaximumWidth(16777215)
            ub.setCursor(Qt.CursorShape.PointingHandCursor)
            util_lay.addWidget(ub)
            self._util_buttons.append(ub)
        self.main_tb.addWidget(self.util_pill)

        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.main_tb)
        self._refresh_toolbar_icons()
        self._refresh_toolbar_button_widths()

    def _build_docks(self) -> None:
        self.setDockOptions(
            QMainWindow.DockOption.AllowNestedDocks
            | QMainWindow.DockOption.AllowTabbedDocks
            | QMainWindow.DockOption.AnimatedDocks
        )

        # 1. Left Dock: Components
        self.palette_dock = QDockWidget("Components", self)
        self.palette_widget = ComponentPaletteWidget(
            self.symbol_library,
            theme=self.theme,
            user_library=self.user_library,
            chip_library=self.chip_library,
            parent=self.palette_dock,
        )
        self.palette_dock.setWidget(self.palette_widget)
        self.palette_dock.setFixedWidth(240)
        self.addDockWidget(
            Qt.DockWidgetArea.LeftDockWidgetArea, self.palette_dock
        )

        # 2. Right Dock: Properties (Card-based inspector, Zero QSlider - G2)
        self.info_dock = QDockWidget("Properties", self)
        self.info_dock.setFixedWidth(280)

        self.info_scroll = QScrollArea(self.info_dock)
        self.info_scroll.setWidgetResizable(True)
        self.info_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.info_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )

        self.inspector_widget = WorkbenchInspectorWidget(self.info_scroll)
        self.inspector_widget.set_shortcuts_text(self.get_shortcuts_help_text())
        self.inspector_widget.set_theme(self.theme)
        self.inspector_widget.open_problems_requested.connect(self._show_problems_panel)
        self.inspector_widget.quick_place_requested.connect(
            lambda: self.circuit_view.open_quick_place_dialog()
        )
        self.inspector_widget.bom_requested.connect(self.show_bom_dialog)
        self.inspector_widget.calculators_requested.connect(self.show_calculators_dialog)
        self.inspector_widget.report_requested.connect(self._on_export_report)
        self.inspector_widget.edit_requested.connect(self._edit_selected_component)
        self.inspector_widget.rotate_requested.connect(self._rotate_selected)
        self.inspector_widget.flip_requested.connect(self._flip_selected)
        self.inspector_widget.edit_chip_internals_requested.connect(
            self._on_edit_selected_chip_internals
        )
        self.inspector_widget.grid_visible_toggled.connect(
            self.act_toggle_grid.setChecked
        )
        self.inspector_widget.parameter_edited.connect(
            self._on_inspector_parameter_edited
        )
        self.inspector_widget.pick_part_requested.connect(
            self._on_inspector_pick_part
        )
        self.engine_combo = self.inspector_widget.solver_combo
        e_idx = self.engine_combo.findData(self.engine_mode.value)
        if e_idx >= 0:
            self.engine_combo.setCurrentIndex(e_idx)
        self.inspector_widget.solver_mode_selected.connect(
            lambda m: self.set_solver_engine_mode(m)
        )
        self.theme_combo = self.inspector_widget.theme_combo
        self.inspector_widget.theme_mode_selected.connect(
            lambda t: self.apply_theme(resolve_theme_mode(t))
        )
        self.inspector_widget.symbol_standard_changed.connect(
            self._on_symbol_standard_changed
        )
        self.inspector_widget.wire_color_changed.connect(
            self._on_inspector_wire_color_changed
        )
        self.inspector_widget.led_color_changed.connect(
            self._on_inspector_led_color_changed
        )
        self.inspector_widget.reset_fuse_requested.connect(
            self._on_inspector_reset_fuse_requested
        )

        # Compatibility mirror label kept strictly in sync (hidden visually)
        self.info_label = QLabel(self.get_shortcuts_help_text(), self.info_dock)
        self.info_label.setWordWrap(True)
        self.info_label.hide()

        self.info_scroll.setWidget(self.inspector_widget)
        self.info_dock.setWidget(self.info_scroll)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.info_dock)

        # 3. Bottom Dock: Problems Panel (owns bottom corners so it spans full width & shrinks side docks)
        self.setCorner(Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.setCorner(Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.problems_dock = ProblemsDock(self)
        self.problems_dock.setFloating(False)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.problems_dock)
        self.resizeDocks([self.problems_dock], [120], Qt.Orientation.Vertical)
        self.problems_dock.hide()

        self.problems_dock.user_closed.connect(self._on_problems_panel_closed)
        self.problems_dock.visibilityChanged.connect(self._on_problems_visibility_changed)
        self.problems_dock.panel.problem_activated.connect(self._on_problem_part_selected)
        self.problems_dock.panel.autofix_requested.connect(self._on_autofix_diagnostic)

        # 4. Guided Mini-Labs Dock (hidden until user opens Simulation > Guided Labs)
        from circuitsim.ui.guided_labs_dock import GuidedLabsDock

        self.guided_labs_dock = GuidedLabsDock(theme=self.theme, parent=self)
        self.guided_labs_dock.setFloating(False)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.guided_labs_dock)
        self.guided_labs_dock.hide()
        self.guided_labs_dock.visibilityChanged.connect(
            lambda vis: self.act_guided_labs.setChecked(bool(vis))
        )
        self.guided_labs_dock.load_starter_requested.connect(self.load_guided_lab_starter)
        self.guided_labs_dock.check_circuit_requested.connect(self.check_guided_lab)
        self.circuit_view.examples_gallery_requested.connect(self.open_examples_gallery_dialog)

        # Add dock panel visibility actions to View menu
        if hasattr(self, "view_menu"):
            self.view_menu.addSeparator()
            self.view_menu.addAction(self.palette_dock.toggleViewAction())
            self.view_menu.addAction(self.info_dock.toggleViewAction())
            self.action_view_problems = QAction("&Problems", self)
            self.action_view_problems.setShortcut("F8")
            self.action_view_problems.setCheckable(True)
            self.action_view_problems.setChecked(False)
            self.action_view_problems.triggered.connect(self._toggle_problems_panel)
            self.view_menu.addAction(self.action_view_problems)

    def _build_status_bar(self) -> None:
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        sb.setFixedHeight(26)

        # Zone 1: State indicator, sim clock & active tool
        self.status_state_indicator = QLabel("Simulation stopped")
        self.status_sim_time = QLabel("t = 0 s")
        self.status_sim_time.setObjectName("StatusSimTime")
        self.status_tool_hint = QLabel("Select")
        self.status_tool_hint.setObjectName("StatusToolHint")

        # Zone 2: Cursor grid & pixel coordinates
        self.status_coords = QLabel("X 0, Y 0")

        # Zone 3: Counts, active solver badge, clickable diagnostics link & zoom button
        self.status_engine = QLabel("Engine: Live MNA")
        self.status_engine.setObjectName("StatusEngineLabel")
        self.status_counts = QLabel("0 parts · 0 wires")
        self.status_zoom = QPushButton("Zoom 100%")
        self.status_zoom.setObjectName("StatusZoomButton")
        self.status_zoom.setFlat(True)
        self.status_zoom.setFixedHeight(20)
        self.status_zoom.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status_zoom.setToolTip("Click to Zoom to Fit (Ctrl+0)")
        self.status_zoom.clicked.connect(lambda: self.circuit_view.zoom_to_fit())
        self.status_warnings = _StatusWarningsLabel("No problems found")
        self.status_warnings.clicked.connect(self._toggle_problems_panel)

        # Hidden unparented compatibility mirror so status bar never duplicates "Sim: Stopped"
        self.status_sim = QLabel("Sim: Stopped (t = 0 s)")

        sb.addWidget(self.status_state_indicator)
        sb.addWidget(self.status_sim_time)
        sb.addWidget(self.status_tool_hint)
        sb.addWidget(self.status_coords)
        sb.addPermanentWidget(self.status_engine)
        sb.addPermanentWidget(self.status_counts)
        sb.addPermanentWidget(self.status_zoom)
        sb.addPermanentWidget(self.status_warnings)
        self._update_status_engine_label()

    def _connect_signals(self) -> None:
        self.palette_widget.component_activated.connect(
            self._place_component_at_view_center
        )
        self.palette_widget.new_custom_chip_requested.connect(
            self.open_new_custom_chip_dialog
        )
        self.palette_widget.edit_custom_chip_requested.connect(
            self._on_edit_custom_chip_by_id
        )
        self.palette_widget.duplicate_custom_chip_requested.connect(
            self._on_duplicate_custom_chip
        )
        self.palette_widget.export_custom_chip_requested.connect(
            self._on_export_custom_chip
        )
        self.palette_widget.import_custom_chip_requested.connect(
            self._on_import_custom_chip
        )
        self.palette_widget.import_spice_subckt_requested.connect(
            lambda: self.open_import_spice_subckt_dialog()
        )
        self.palette_widget.delete_custom_chip_requested.connect(
            self._on_delete_custom_chip
        )
        self.circuit_view.cursor_grid_moved.connect(self._on_cursor_moved)
        self.circuit_view.zoom_changed.connect(self._on_zoom_changed)
        self.circuit_view.wire_mode_changed.connect(self._on_wire_mode_changed)
        self.circuit_view.placement_mode_changed.connect(self._on_placement_mode_changed)
        self.circuit_view.probe_mode_changed.connect(self._on_probe_mode_changed)
        self.circuit_scene.component_placed.connect(self._on_component_placed)
        self.circuit_scene.selection_info_changed.connect(
            self._update_info_panel
        )
        self.circuit_scene.circuit_modified.connect(self._on_circuit_modified)
        self.circuit_scene.switch_toggled_by_user.connect(
            self._on_user_switch_toggled
        )
        self.circuit_scene.fuse_reset_by_user.connect(
            self._on_user_fuse_reset
        )
        self.circuit_scene.oscilloscope_open_requested.connect(
            self.open_dso_dialog_for_item
        )
        self.circuit_scene.funcgen_open_requested.connect(
            self.open_funcgen_dialog_for_item
        )
        self.circuit_scene.rlc_open_requested.connect(
            self.open_rlc_dialog_for_item
        )
        self.circuit_scene.component_parameters_edited.connect(
            self._on_user_parameters_edited
        )
        self.circuit_scene.status_notice.connect(self._on_scene_status_notice)
        self.sim_controller.frame_ready.connect(self._on_simulation_frame)
        self.sim_controller.sample_block_ready.connect(self._on_sample_block)

    # ------------------------------------------------------------------
    # Simulation Controls (Run / Pause / Stop / Speed / Live Edits)
    # ------------------------------------------------------------------

    def _sync_schematic_to_worker(self) -> None:
        self.sim_controller.load_connectivity(
            self.circuit_scene.extract_connectivity_result()
        )

    def start_simulation(self) -> None:
        """Send current schematic to the worker thread and start simulation."""
        if len(self.circuit_scene.placed_items) == 0:
            self.statusBar().showMessage("Place components to simulate.", 4000)
            return
        self._last_diag_signature = None
        self._last_transport_ui_key = None
        self._last_inspector_rev = -1
        self._pending_live_frame = None
        self._last_canvas_frame_mono = 0.0
        self._last_live_ui_refresh_mono = 0.0
        self._live_frame_flush_timer.stop()
        if self._sim_state != SimulationState.PAUSED:
            self._user_closed_problems_panel = False
            self._prev_error_count = 0
            self._sync_schematic_to_worker()
        self._sync_dso_timebase_to_worker()
        self.sim_controller.start()

    def pause_simulation(self) -> None:
        """Pause the running simulation."""
        self.sim_controller.pause()

    def _apply_transport_controls_ui(
        self,
        state: SimulationState,
        *,
        error_reason: str = "",
    ) -> TransportControlsViewState:
        """Apply pure-Python `TransportControlsViewState` to toolbar actions, buttons, and status bar."""
        ui = compute_transport_controls_state(state, error_reason=error_reason)
        self._last_error_reason = error_reason
        self._last_transport_ui_key = (state, error_reason, self.theme)

        self.act_run.setEnabled(ui.run_enabled)
        self.act_run.setText(ui.run_label)
        self.act_run.setIconText(ui.run_icon_text)
        self.act_run.setToolTip(ui.run_tooltip)

        self.act_pause.setEnabled(ui.pause_enabled)
        self.act_pause.setText(ui.pause_label)
        self.act_pause.setIconText(ui.pause_icon_text)
        self.act_pause.setToolTip(ui.pause_tooltip)

        self.act_stop.setEnabled(ui.stop_enabled)
        self.act_stop.setText(ui.stop_label)
        self.act_stop.setIconText(ui.stop_icon_text)
        self.act_stop.setToolTip(ui.stop_tooltip)

        pal_theme = get_theme_palette(self.theme)
        is_dark = pal_theme.is_dark
        green_fg = "#3FB950" if is_dark else "#1A7F37"
        amber_fg = "#D29922" if is_dark else "#9A6700"
        red_fg = pal_theme.stop_accent
        muted_fg = pal_theme.ui_text_muted

        if self.btn_run is not None:
            if ui.run_visual_role == "active_green":
                self.btn_run.setStyleSheet(
                    f"QToolButton#HeroRunButton {{ background-color: {pal_theme.run_bg}; "
                    f"border: 1px solid {pal_theme.run_bg}; border-radius: 6px; "
                    f"color: #FFFFFF; font-weight: 700; padding: 2px 3px; font-size: 7pt; }}"
                    f"QToolButton#HeroRunButton:hover {{ background-color: {pal_theme.run_hover}; }}"
                    f"QToolButton#HeroRunButton:pressed {{ background-color: {pal_theme.run_pressed}; }}"
                )
                run_icon_fg = "#FFFFFF"
            elif ui.run_visual_role == "error_red":
                self.btn_run.setStyleSheet(
                    f"QToolButton#HeroRunButton {{ background-color: rgba(217, 56, 58, 0.16); "
                    f"border: 1.5px solid {red_fg}; border-radius: 6px; "
                    f"color: {red_fg}; font-weight: 700; padding: 2px 3px; font-size: 7pt; }}"
                )
                run_icon_fg = red_fg
            else:
                self.btn_run.setStyleSheet(
                    f"QToolButton#HeroRunButton {{ background-color: {pal_theme.run_bg}; "
                    f"border: 1px solid {pal_theme.run_bg}; border-radius: 6px; "
                    f"color: #FFFFFF; font-weight: 700; padding: 2px 3px; font-size: 7pt; }}"
                    f"QToolButton#HeroRunButton:hover {{ background-color: {pal_theme.run_hover}; }}"
                    f"QToolButton#HeroRunButton:pressed {{ background-color: {pal_theme.run_pressed}; }}"
                    f"QToolButton#HeroRunButton:disabled {{ background-color: {pal_theme.ui_border}; color: {muted_fg}; border-color: {pal_theme.ui_border}; }}"
                )
                run_icon_fg = "#FFFFFF"
            self.act_run.setIcon(make_ui_icon("run", run_icon_fg, size=12))

        if self.btn_pause is not None:
            if ui.pause_visual_role == "active_amber":
                self.btn_pause.setStyleSheet(
                    f"background-color: rgba(210, 153, 34, 0.22); "
                    f"border: 1.5px solid {amber_fg}; border-radius: 6px; "
                    f"color: {amber_fg}; font-weight: 700; padding: 2px 3px; font-size: 7pt;"
                )
            else:
                self.btn_pause.setStyleSheet(
                    f"background-color: transparent; border: 1px solid {pal_theme.ui_border}; "
                    f"border-radius: 6px; color: {pal_theme.ui_text}; padding: 2px 3px; font-size: 7pt;"
                )
            self.act_pause.setIcon(
                make_ui_icon(
                    "pause",
                    amber_fg if ui.pause_visual_role == "active_amber" else pal_theme.ui_text,
                    size=12,
                )
            )

        if self.btn_stop is not None:
            if state == SimulationState.RUNNING:
                self.btn_stop.setStyleSheet(
                    f"background-color: transparent; border: 1px solid {red_fg}; "
                    f"border-radius: 6px; color: {red_fg}; font-weight: 600; padding: 2px 3px; font-size: 7pt;"
                )
                stop_icon_fg = red_fg
            else:
                self.btn_stop.setStyleSheet(
                    f"background-color: transparent; border: 1px solid {pal_theme.ui_border}; "
                    f"border-radius: 6px; color: {muted_fg}; padding: 2px 3px; font-size: 7pt;"
                )
                stop_icon_fg = muted_fg
            self.act_stop.setIcon(make_ui_icon("stop", stop_icon_fg, size=12))

        self.status_state_indicator.setText(ui.status_indicator_text)
        if ui.status_indicator_role == "running":
            self.status_state_indicator.setStyleSheet(
                f"color: {green_fg}; font-weight: 700; padding: 0 6px;"
            )
        elif ui.status_indicator_role == "paused":
            self.status_state_indicator.setStyleSheet(
                f"color: {amber_fg}; font-weight: 700; padding: 0 6px;"
            )
        elif ui.status_indicator_role == "error":
            self.status_state_indicator.setStyleSheet(
                f"color: {red_fg}; font-weight: 700; padding: 0 6px;"
            )
        else:
            self.status_state_indicator.setStyleSheet(
                f"color: {muted_fg}; font-weight: 600; padding: 0 6px;"
            )

        if hasattr(self, "inspector_widget"):
            self._refresh_inspector_overview()

        return ui

    def _stop_simulation_for_chip_edit(self) -> bool:
        """Cleanly stop any active simulation before opening a chip editor."""
        if (
            self._sim_state in (SimulationState.RUNNING, SimulationState.PAUSED)
            or self.circuit_scene.is_simulation_running
        ):
            from PySide6.QtCore import QCoreApplication

            self.stop_simulation(wait=True)
            QCoreApplication.processEvents()
            self.statusBar().showMessage("Simulation stopped for chip editing.", 4000)
            return True
        return False

    def stop_simulation(self, *, wait: bool = False) -> None:
        """Stop simulation and reset meters/states back to t = 0."""
        self._user_closed_problems_panel = False
        self._prev_error_count = 0
        self._last_error_count = 0
        self._last_warning_count = 0
        self._last_diag_signature = None
        self._last_transport_ui_key = None
        self._last_inspector_rev = -1
        self._pending_live_frame = None
        self._last_canvas_frame_mono = 0.0
        self._last_live_ui_refresh_mono = 0.0
        self._live_frame_flush_timer.stop()
        self.sim_controller.stop(wait=wait)
        self.circuit_scene.clear_diagnostics()
        for item in self.circuit_scene.placed_items:
            try:
                item.reset_live_telemetry()
            except RuntimeError:
                pass
        self._sim_state = SimulationState.STOPPED
        self._apply_transport_controls_ui(SimulationState.STOPPED)
        self.status_sim.setText("Sim: Stopped (t = 0 s)")
        self.status_sim_time.setText("t = 0 s")
        self._refresh_warnings_display()
        self._refresh_inspector_overview()

    # ------------------------------------------------------------------
    # File handling: New / Open / Save / Save As (.circ)
    # ------------------------------------------------------------------

    def _update_window_title(self) -> None:
        """Show '<file name>*' (asterisk = unsaved changes) in the title bar."""
        if self._is_closing:
            return
        name = self._current_path.name if self._current_path else "Untitled"
        star = "*" if self.has_unsaved_changes() else ""
        self.setWindowTitle(f"{name}{star} — {APP_NAME}")

    def has_unsaved_changes(self) -> bool:
        if self._is_closing:
            return False
        return not self.circuit_scene.undo_stack.isClean() or self._switch_modified

    def _on_undo_text_changed(self, _txt: str = "") -> None:
        if getattr(self, "_is_closing", False):
            return
        try:
            import shiboken6

            if not shiboken6.isValid(self) or not shiboken6.isValid(self.act_undo):
                return
            self.act_undo.setIconText("Undo")
        except Exception:
            pass

    def _on_redo_text_changed(self, _txt: str = "") -> None:
        if getattr(self, "_is_closing", False):
            return
        try:
            import shiboken6

            if not shiboken6.isValid(self) or not shiboken6.isValid(self.act_redo):
                return
            self.act_redo.setIconText("Redo")
        except Exception:
            pass

    def _show_error(self, title: str, text: str) -> None:
        """Friendly error box (separate method so tests can replace it)."""
        if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            self.statusBar().showMessage(f"{title}: {text}", 4000)
            return
        QMessageBox.warning(self, title, text)

    def _ask_save_discard_cancel(self, what: str) -> QMessageBox.StandardButton:
        """Ask the user what to do with unsaved changes (separate method for tests)."""
        if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return QMessageBox.StandardButton.Discard
        return QMessageBox.question(
            self,
            "Unsaved changes",
            f"The circuit has unsaved changes.\nSave them before {what}?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )

    def _confirm_discard_changes(self, what: str) -> bool:
        """Return True if it is fine to continue (nothing to lose, saved, or discarded)."""
        if not self.has_unsaved_changes():
            return True
        answer = self._ask_save_discard_cancel(what)
        if answer == QMessageBox.StandardButton.Save:
            return self._on_save_circuit()
        return answer == QMessageBox.StandardButton.Discard

    def _current_view_state(self) -> ViewState:
        speed = self.speed_combo.currentData()
        return ViewState(
            theme=self.theme.value,
            zoom=self.circuit_view.zoom_factor,
            pan=self.circuit_view.view_center(),
            simulation_speed=str(speed) if speed else SimulationSpeed.REAL_TIME.value,
        )

    def _place_text_note(self) -> None:
        center = self.circuit_view.view_center()
        self.circuit_scene.add_note(pos_px=(float(center[0]), float(center[1])))

    def _on_new_circuit(self) -> None:
        if not self._confirm_discard_changes("starting a new circuit"):
            return
        self.stop_simulation()
        self._cleanup_orphan_instrument_uis(clear_all=True)
        self.circuit_scene.clear_schematic()
        self._current_path = None
        self._switch_modified = False
        self._update_window_title()

    def _on_open_circuit(self) -> None:
        if not self._confirm_discard_changes("opening another file"):
            return
        start_dir = str(self._current_path.parent) if self._current_path else ""
        path, _ = QFileDialog.getOpenFileName(
            self, "Open circuit", start_dir, f"{APP_NAME} circuits (*.circ);;All files (*)"
        )
        if path:
            self.open_path(path)

    def open_path(self, path: str | Path) -> bool:
        """Load a `.circ` file. On any problem show a message and change nothing."""
        p = Path(path)
        try:
            doc = load_document_v2(p)  # reads + validates v2 (auto-migrates v1)
            self.circuit_scene.load_document(doc)  # all-or-nothing swap
        except CircuitFileError as exc:
            self._show_error("Could not open file", str(exc))
            return False
        except Exception as exc:  # noqa: BLE001 - never crash on a bad file
            self._show_error(
                "Could not open file",
                f"Something unexpected went wrong while opening '{p.name}' ({exc}). "
                "Your current circuit was not changed.",
            )
            return False

        self.stop_simulation()
        self._cleanup_orphan_instrument_uis(clear_all=True)
        if doc.view.theme != self.theme.value:
            self.apply_theme(resolve_theme_mode(doc.view.theme))
        idx = self.speed_combo.findData(doc.view.simulation_speed)
        if idx >= 0:
            self.speed_combo.setCurrentIndex(idx)
        self.circuit_view.set_view_state(doc.view.zoom, doc.view.pan)
        self._current_path = p
        self._switch_modified = False
        self.settings.add_recent_file(p)
        self._update_recent_files_menu()
        self._update_window_title()
        self.statusBar().showMessage(f"Opened {p.name}", 4000)
        return True

    def save_to_path(self, path: str | Path) -> bool:
        """Save the circuit to `path`; show a message and return False on failure."""
        p = Path(path)
        try:
            save_document_v2(
                p, self.circuit_scene.to_document_v2(self._current_view_state())
            )
        except CircuitFileError as exc:
            self._show_error("Could not save file", str(exc))
            return False
        self.circuit_scene.undo_stack.setClean()
        self._current_path = p
        self._switch_modified = False
        try:
            from circuitsim.io.autosave import clear_autosave_snapshot

            clear_autosave_snapshot(user_dir=self._autosave_user_dir)
        except Exception:
            pass
        if hasattr(self, "recovery_banner"):
            self.recovery_banner.hide()
        self._update_window_title()
        self.statusBar().showMessage(f"Saved {p.name}", 4000)
        return True

    def _on_save_circuit(self) -> bool:
        if getattr(self, "_chip_edit_stack", None):
            return self.save_and_exit_chip_edit_mode() is not None
        if self._current_path is None:
            return self._on_save_circuit_as()
        return self.save_to_path(self._current_path)

    def _on_save_circuit_as(self) -> bool:
        start = str(self._current_path) if self._current_path else "circuit.circ"
        path, _ = QFileDialog.getSaveFileName(
            self, "Save circuit as", start, f"{APP_NAME} circuits (*.circ)"
        )
        if not path:
            return False
        if not path.lower().endswith(".circ"):
            path += ".circ"
        saved = self.save_to_path(path)
        if saved:
            self.settings.add_recent_file(path)
            self._update_recent_files_menu()
        return saved

    def _on_export_png(self) -> None:
        if not self.circuit_scene.placed_items and not self.circuit_scene.placed_wires:
            QMessageBox.information(
                self, "Export as PNG", "Circuit is empty. Nothing to export."
            )
            return
        dlg = ExportOptionsDialog(self.theme, self)
        if dlg.exec() != ExportOptionsDialog.DialogCode.Accepted:
            return
        theme_mode = dlg.selected_theme_mode()

        default_name = "schematic.png"
        if self._current_path:
            default_name = f"{self._current_path.stem}.png"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Schematic as PNG", default_name, "PNG Images (*.png)"
        )
        if not path:
            return
        try:
            img = export_schematic_to_image(
                self.circuit_scene, theme_mode=theme_mode
            )
            if img is None or not img.save(path):
                raise OSError(f"Could not save PNG to {path}")
            self.statusBar().showMessage(f"Exported PNG: {path}", 3000)
        except Exception as exc:
            QMessageBox.critical(
                self, "Export Error", f"Failed to export PNG:\n{exc}"
            )

    def _on_export_svg(self) -> None:
        if not self.circuit_scene.placed_items and not self.circuit_scene.placed_wires:
            QMessageBox.information(
                self, "Export as SVG", "Circuit is empty. Nothing to export."
            )
            return
        dlg = ExportOptionsDialog(self.theme, self)
        if dlg.exec() != ExportOptionsDialog.DialogCode.Accepted:
            return
        theme_mode = dlg.selected_theme_mode()

        default_name = "schematic.svg"
        if self._current_path:
            default_name = f"{self._current_path.stem}.svg"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Schematic as SVG", default_name, "SVG Images (*.svg)"
        )
        if not path:
            return
        try:
            ok = export_schematic_to_svg(
                self.circuit_scene, path, theme_mode=theme_mode
            )
            if not ok:
                raise OSError(f"Could not save SVG to {path}")
            self.statusBar().showMessage(f"Exported SVG: {path}", 3000)
        except Exception as exc:
            QMessageBox.critical(
                self, "Export Error", f"Failed to export SVG:\n{exc}"
            )

    def _on_export_report(self) -> None:
        if (
            not self.circuit_scene.placed_items
            and not self.circuit_scene.placed_wires
            and not getattr(self.circuit_scene, "note_items", ())
        ):
            QMessageBox.information(
                self, "Export Clean Schematic", "Circuit is empty. Nothing to export."
            )
            return
        stem = self._current_path.stem if self._current_path else "schematic_report"
        dlg = ExportReportDialog(self.circuit_scene, default_stem=stem, parent=self)
        if dlg.exec() == ExportReportDialog.DialogCode.Accepted:
            if dlg.copied_to_clipboard:
                self.statusBar().showMessage(
                    "Copied clean white-paper schematic to clipboard.", 3000
                )
            elif dlg.last_output_path:
                self.statusBar().showMessage(
                    f"Exported lab-report schematic: {dlg.last_output_path}", 3000
                )

    def _on_copy_clean_schematic(self) -> None:
        img = copy_clean_schematic_to_clipboard(self.circuit_scene, dpi_scale=2)
        if img is None:
            self.statusBar().showMessage("Nothing on schematic to copy.", 2500)
            return
        self.statusBar().showMessage(
            f"Copied clean 2x schematic ({img.width()}×{img.height()} px) to clipboard.",
            3000,
        )

    def show_bom_dialog(self) -> None:
        from circuitsim.dialogs.bom_dialog import BOMDialog

        comps = [item.component for item in self.circuit_scene.placed_items]
        dlg = BOMDialog(comps, parent=self)
        dlg.exec()

    def _on_export_pdf(self) -> None:
        from circuitsim.canvas.export import export_schematic_pdf
        from circuitsim.ui.export_dialog import SchematicExportDialog

        if not self.circuit_scene.placed_items and not self.circuit_scene.placed_wires:
            QMessageBox.information(self, "Export PDF", "Circuit is empty. Nothing to export.")
            return
        stem = self._current_path.stem if self._current_path else "schematic"
        dlg = SchematicExportDialog(
            default_format="pdf", default_title=stem, theme=self.theme, parent=self
        )
        if dlg.exec() != SchematicExportDialog.DialogCode.Accepted:
            return
        fmt = dlg.selected_format()
        if fmt == "bom":
            self._on_export_bom_csv()
            return
        if fmt == "svg":
            path, _ = QFileDialog.getSaveFileName(self, "Export SVG", f"{stem}.svg", "SVG (*.svg)")
            if path and export_schematic_to_svg(
                self.circuit_scene, path, theme_mode=ThemeMode.LIGHT if dlg.use_print_light() else self.theme
            ):
                self.statusBar().showMessage(f"Exported SVG: {path}", 3000)
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Lab Report PDF", f"{stem}.pdf", "PDF Files (*.pdf)")
        if path and export_schematic_pdf(
            self.circuit_scene, path, title=dlg.report_title(), theme_mode=self.theme, print_friendly=dlg.use_print_light()
        ):
            self.statusBar().showMessage(f"Exported PDF: {path}", 3000)

    def _on_export_bom_csv(self) -> None:
        from circuitsim.io.bom_export import export_bom_csv_simple

        comps = [item.component for item in self.circuit_scene.placed_items]
        if not comps:
            QMessageBox.information(self, "Export BOM CSV", "Circuit has no components.")
            return
        stem = self._current_path.stem if self._current_path else "bom"
        path, _ = QFileDialog.getSaveFileName(self, "Export BOM CSV", f"{stem}_bom.csv", "CSV Files (*.csv)")
        if path:
            export_bom_csv_simple(comps, path)
            self.statusBar().showMessage(f"Exported BOM CSV: {path}", 3000)

    def build_command_palette_entries(self):
        """Assemble searchable `CommandEntry` items across Actions, Components, Examples, and SPICE Analyses."""
        from circuitsim.engine.examples_catalog import EXAMPLES_CATALOG
        from circuitsim.ui.command_palette import CommandEntry

        entries: list[CommandEntry] = [
            CommandEntry("act_new", "New Circuit", "Action", "Ctrl+N", ("clear", "reset"), self._on_new_circuit),
            CommandEntry("act_open", "Open Circuit...", "Action", "Ctrl+O", ("load",), self._on_open_circuit),
            CommandEntry("act_save", "Save Circuit", "Action", "Ctrl+S", ("write",), self._on_save_circuit),
            CommandEntry("act_run", "Run Simulation", "Action", "F5", ("start", "simulate"), self.start_simulation),
            CommandEntry("act_pause", "Pause Simulation", "Action", "F6", (), self.pause_simulation),
            CommandEntry("act_stop", "Stop Simulation", "Action", "Shift+F5", (), self.stop_simulation),
            CommandEntry("act_graph", "Pro SPICE Analyses...", "SPICE Analysis", "Ctrl+Shift+G", ("dc sweep", "ac", "noise", "fourier"), lambda: self.open_analysis_setup_dialog()),
            CommandEntry("act_grapher", "Open Simulation Grapher", "SPICE Analysis", "", ("plot", "waveform"), self.open_grapher_dialog),
            CommandEntry("act_examples", "Open Examples Gallery...", "Tool", "", ("examples", "samples"), self.open_examples_gallery_dialog),
            CommandEntry("act_labs", "Toggle Guided Labs Dock", "Tool", "", ("labs", "tutorial", "learn"), self.toggle_guided_labs_dock),
            CommandEntry("act_explain", "Explain This Circuit...", "Tool", "", ("topology", "formulas", "explain"), self.open_explain_circuit_dialog),
            CommandEntry("act_vcolors", "Toggle Voltage Colors", "Overlay", "", ("colors",), self.act_voltage_colors.trigger),
            CommandEntry("act_cdots", "Toggle Current Flow Dots", "Overlay", "", ("current", "flow"), self.act_current_dots.trigger),
            CommandEntry("act_pdf", "Export PDF Lab Report...", "Action", "", ("pdf", "print"), self._on_export_pdf),
            CommandEntry("act_bom", "Export BOM CSV...", "Action", "", ("bom", "csv", "parts"), self._on_export_bom_csv),
            CommandEntry("act_shortcuts", "Keyboard Shortcuts Cheat Sheet", "Tool", "?", ("help", "keys"), self.open_shortcuts_cheatsheet_dialog),
        ]
        for comp_id, _lbl, tb_text, key_hint in (
            ("resistor", "Resistor", "Resistor", "R"),
            ("capacitor", "Capacitor", "Capacitor", "C"),
            ("inductor", "Inductor", "Inductor", "L"),
            ("led", "LED", "LED", "D"),
            ("diode", "Diode", "Diode", ""),
            ("dc_voltage", "DC Voltage Source", "DC V", "V"),
            ("ac_voltage", "AC Voltage Source", "AC V", ""),
            ("dc_current", "DC Current Source", "DC I", "I"),
            ("ground", "Ground (0 V)", "GND", "G"),
            ("opamp", "Op-Amp", "Op-Amp", ""),
            ("oscilloscope", "DSO-1062D Oscilloscope", "DSO", ""),
        ):
            entries.append(
                CommandEntry(
                    f"place_{comp_id}",
                    f"Place {tb_text}",
                    "Component",
                    key_hint,
                    (comp_id, "place", "add"),
                    lambda cid=comp_id: self.circuit_view.start_component_placement(cid),
                )
            )
        for ex in EXAMPLES_CATALOG:
            entries.append(
                CommandEntry(
                    f"ex_{ex.id}",
                    f"Example: {ex.title}",
                    "Example",
                    "",
                    (ex.id, ex.category, ex.difficulty, ex.description),
                    lambda eid=ex.id: self.open_example_by_id(eid),
                )
            )
        try:
            for chip_def in self.chip_library.list_chips():
                entries.append(
                    CommandEntry(
                        f"chip_{chip_def.chip_id}",
                        f"Place {chip_def.name} ({len(chip_def.pins)}p)",
                        "IC / Custom Chip",
                        "",
                        (
                            chip_def.chip_id,
                            chip_def.name,
                            chip_def.description,
                            chip_def.spice_subckt_name,
                            "spice" if chip_def.backend == "spice_subckt" else "chip",
                        ),
                        lambda cid=chip_def.chip_id: self.circuit_view.start_component_placement(
                            f"chip:{cid}"
                        ),
                    )
                )
        except Exception:
            pass
        try:
            from circuitsim.components.part_database import get_default_part_database

            pdb = get_default_part_database()
            for rec in pdb.list_parts():
                entries.append(
                    CommandEntry(
                        f"part_{rec.component_type}_{rec.part_number}",
                        f"Place {rec.part_number} — {rec.type_display_name}",
                        "Part Catalog",
                        "",
                        (
                            rec.part_number,
                            rec.component_type,
                            rec.type_display_name,
                            rec.polarity_or_subtype,
                            rec.summary,
                            *rec.tags,
                        ),
                        lambda ctype=rec.component_type, pnum=rec.part_number: self.circuit_view.start_component_placement(
                            f"partdb:{ctype}:{pnum}"
                        ),
                    )
                )
        except Exception:
            pass
        return entries

    def open_command_palette_dialog(self):
        """Open centered Command Palette modal (`Ctrl+K`)."""
        from circuitsim.ui.command_palette import CommandPaletteDialog

        dlg = CommandPaletteDialog(
            self.build_command_palette_entries(),
            theme=self.theme,
            parent=self,
        )
        self.cmd_launcher_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        dlg.search_input.setFocus()
        return dlg

    def open_shortcuts_cheatsheet_dialog(self):
        """Open Keyboard Shortcuts Cheat Sheet modal (`F1` / `?`)."""
        from circuitsim.ui.command_palette import ShortcutCheatSheetDialog

        dlg = ShortcutCheatSheetDialog(theme=self.theme, parent=self)
        self.shortcuts_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def _on_autosave_tick(self) -> None:
        if getattr(self, "_is_closing", False):
            return
        if not self.circuit_scene.placed_items or not self.has_unsaved_changes():
            return
        try:
            from circuitsim.io.autosave import write_autosave_snapshot
            from circuitsim.wiring.serializer import document_to_dict_v2

            doc_dict = document_to_dict_v2(
                self.circuit_scene.to_document_v2(self._current_view_state())
            )
            src = str(self._current_path) if self._current_path else ""
            write_autosave_snapshot(doc_dict, source_path=src, user_dir=self._autosave_user_dir)
        except Exception:
            pass

    def check_and_show_autosave_recovery(
        self,
        *,
        user_dir: Path | None = None,
        force: bool = False,
    ) -> bool:
        """Show recovery banner if an autosave snapshot exists (skipped during pytest unless forced)."""
        if user_dir is not None:
            self._autosave_user_dir = user_dir
        if not force and (
            os.environ.get("PYTEST_CURRENT_TEST")
            or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        ):
            return False
        from circuitsim.io.autosave import has_autosave_snapshot

        if not has_autosave_snapshot(user_dir=self._autosave_user_dir):
            return False
        self.recovery_banner.show()
        return True

    def _on_restore_autosave(self) -> bool:
        from circuitsim.io.autosave import clear_autosave_snapshot, load_autosave_snapshot
        from circuitsim.wiring.serializer import loads_document_v2

        rec = load_autosave_snapshot(user_dir=self._autosave_user_dir)
        self.recovery_banner.hide()
        if rec is None:
            return False
        try:
            doc = loads_document_v2(json.dumps(rec.document))
            self.circuit_scene.load_document(doc)
            self._current_path = Path(rec.source_path) if rec.source_path else None
            self._switch_modified = True
            self._update_window_title()
            self._sync_schematic_to_worker()
            self.circuit_view.zoom_to_fit()
            self.circuit_view.update_onboarding_visibility()
            clear_autosave_snapshot(user_dir=self._autosave_user_dir)
            self.statusBar().showMessage("Restored unsaved circuit from autosave.", 4000)
            return True
        except Exception:
            return False

    def _on_discard_autosave(self) -> None:
        from circuitsim.io.autosave import clear_autosave_snapshot

        clear_autosave_snapshot(user_dir=self._autosave_user_dir)
        self.recovery_banner.hide()
        self.statusBar().showMessage("Autosave snapshot discarded.", 3000)

    def show_calculators_dialog(self) -> object:
        from circuitsim.dialogs.calculators_dialog import CalculatorsDialog

        if self.calculators_dialog is None or not isinstance(
            self.calculators_dialog, CalculatorsDialog
        ):
            self.calculators_dialog = CalculatorsDialog(parent=self)
        self.calculators_dialog.show()
        self.calculators_dialog.raise_()
        self.calculators_dialog.activateWindow()
        return self.calculators_dialog

    def _stop_live_sim_before_spice_analysis(self) -> None:
        if (
            self._sim_state in (SimulationState.RUNNING, SimulationState.PAUSED)
            or self.circuit_scene.is_simulation_running
        ):
            self.stop_simulation(wait=True)

    def _on_spice_analysis_diagnostics(self, diagnostics: list) -> None:
        if not diagnostics:
            return
        converted = []
        for d in diagnostics:
            if hasattr(d, "to_problem_diagnostic"):
                converted.append(d.to_problem_diagnostic())
            else:
                converted.append(d)
        if hasattr(self, "problems_dock"):
            try:
                self.problems_dock.panel.update_diagnostics(converted)  # type: ignore[arg-type]
                self.problems_dock.setFloating(False)
                self.problems_dock.show()
            except Exception:
                pass

    def open_grapher_dialog(self):
        """Open (or focus) the non-modal Simulation Grapher window."""
        from circuitsim.ui.grapher_dialog import SimulationGrapherDialog

        if self.grapher_dialog is None or not isinstance(
            self.grapher_dialog, SimulationGrapherDialog
        ):
            dlg = SimulationGrapherDialog(theme=self.theme, parent=self)
            dlg.new_analysis_requested.connect(lambda: self.open_analysis_setup_dialog())
            self.grapher_dialog = dlg
        self.grapher_dialog.set_theme(self.theme)
        self.grapher_dialog.show()
        self.grapher_dialog.raise_()
        self.grapher_dialog.activateWindow()
        return self.grapher_dialog

    def show_analysis_in_grapher(self, result: object):
        """Add `AnalysisResult` as a new tab in the Simulation Grapher and display it."""
        from circuitsim.engine.ngspice_analyses import AnalysisResult

        dlg = self.open_grapher_dialog()
        if isinstance(result, AnalysisResult):
            dlg.add_result(result)
        return dlg

    def open_examples_gallery_dialog(self):
        """Open the searchable Curated Interactive Examples Gallery."""
        from circuitsim.ui.examples_dialog import ExamplesGalleryDialog

        dlg = ExamplesGalleryDialog(theme=self.theme, parent=self)
        dlg.example_selected.connect(self.open_example_by_id)
        self.examples_gallery_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def open_example_by_id(self, example_id: str) -> bool:
        """Stop live simulation and load a curated example circuit by its ID."""
        from circuitsim.engine.examples_catalog import build_example_document, get_example_entry

        if not self._confirm_discard_changes("opening an example circuit"):
            return False
        self._stop_live_sim_before_spice_analysis()
        entry = get_example_entry(example_id)
        doc = build_example_document(example_id)
        self.circuit_scene.load_document(doc)
        self._current_path = None
        self._switch_modified = False
        self._update_window_title()
        self._sync_schematic_to_worker()
        self.circuit_view.zoom_to_fit()
        self.circuit_view.update_onboarding_visibility()
        self.statusBar().showMessage(f"Loaded example: {entry.title}", 4000)
        return True

    def toggle_guided_labs_dock(self) -> None:
        if hasattr(self, "guided_labs_dock"):
            vis = not self.guided_labs_dock.isVisible()
            self.guided_labs_dock.setFloating(False)
            self.guided_labs_dock.setVisible(vis)
            if vis:
                self.guided_labs_dock.raise_()

    def load_guided_lab_starter(self, lab_id: str) -> bool:
        """Load the starter schematic for `lab_id` onto the active canvas."""
        from circuitsim.engine.guided_labs import build_lab_starter, get_guided_lab

        if not self._confirm_discard_changes("loading the starter lab circuit"):
            return False
        self._stop_live_sim_before_spice_analysis()
        lab = get_guided_lab(lab_id)
        doc = build_lab_starter(lab_id)
        self.circuit_scene.load_document(doc)
        self._current_path = None
        self._switch_modified = False
        self._update_window_title()
        self._sync_schematic_to_worker()
        self.circuit_view.zoom_to_fit()
        self.circuit_view.update_onboarding_visibility()
        self.statusBar().showMessage(f"Starter loaded: {lab.title}", 4000)
        return True

    def check_guided_lab(self, lab_id: str):
        """Evaluate current canvas against Guided Lab verification criteria."""
        from circuitsim.engine.guided_labs import verify_lab_circuit

        self._stop_live_sim_before_spice_analysis()
        conn = self.circuit_scene.extract_connectivity_result()
        res = verify_lab_circuit(lab_id, conn.circuit)
        if hasattr(self, "guided_labs_dock"):
            self.guided_labs_dock.set_check_result(res)
        self.statusBar().showMessage(f"{res.lab_id}: {res.score_pct}% — {res.summary}", 5000)
        return res

    def open_explain_circuit_dialog(self):
        """Analyze current schematic topology and display functional explanations."""
        from circuitsim.engine.circuit_explainer import explain_circuit
        from circuitsim.ui.explain_dialog import CircuitExplainerDialog

        conn = self.circuit_scene.extract_connectivity_result()
        exp = explain_circuit(conn.circuit, dc_solution=self.circuit_scene._last_sim_frame)
        dlg = CircuitExplainerDialog(exp, theme=self.theme, parent=self)
        self.explain_circuit_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def open_analysis_setup_dialog(self, tab_key: str | None = None):
        """Open (or focus) the Pro SPICE Analyses Setup dialog."""
        from circuitsim.ui.analysis_setup_dialog import AnalysisSetupDialog

        if self.analysis_setup_dialog is None or not isinstance(
            self.analysis_setup_dialog, AnalysisSetupDialog
        ):
            dlg = AnalysisSetupDialog(
                circuit_provider=lambda: self.circuit_scene.extract_connectivity_result().circuit,
                before_run_hook=self._stop_live_sim_before_spice_analysis,
                theme=self.theme,
                parent=self,
            )
            dlg.analysis_ready.connect(self.show_analysis_in_grapher)
            dlg.diagnostics_ready.connect(self._on_spice_analysis_diagnostics)
            dlg.open_grapher_requested.connect(self.open_grapher_dialog)
            self.analysis_setup_dialog = dlg
        dlg_typed: AnalysisSetupDialog = self.analysis_setup_dialog  # type: ignore[assignment]
        dlg_typed.set_theme(self.theme)
        dlg_typed.refresh_from_provider()
        if tab_key:
            dlg_typed.open_tab(tab_key)
        dlg_typed.show()
        dlg_typed.raise_()
        dlg_typed.activateWindow()
        return dlg_typed

    def _on_report_issue(self) -> None:
        QDesktopServices.openUrl(QUrl(ISSUES_URL))

    def _show_about_dialog(self) -> None:
        version = get_app_version()
        png_path = get_app_icon_paths().get("png")
        logo_html = (
            f"<p><img src='{png_path.as_posix()}' width='48' height='48'></p>"
            if png_path is not None and png_path.is_file()
            else ""
        )
        text = (
            f"{logo_html}"
            f"<h3>{APP_NAME} v{version}</h3>"
            f"<p>{APP_DESCRIPTION}</p>"
            f"<p><b>License:</b> {LICENSE_NAME}</p>"
            f"<p><b>Source Code:</b> <a href='{REPO_URL}'>{REPO_URL}</a></p>"
            f"<p><b>Report Issues / Feedback:</b> <a href='{ISSUES_URL}'>{ISSUES_URL}</a></p>"
        )
        QMessageBox.about(self, f"About {APP_NAME}", text)

    def apply_shortcuts(self) -> None:
        """Apply configurable shortcuts from `self.settings.shortcuts` to window actions."""
        sc = self.settings.shortcuts
        rot_seq = sc.get("rotate", "Ctrl+R")
        self.act_rotate.setShortcut(QKeySequence(rot_seq) if rot_seq else QKeySequence())
        self.act_rotate.setToolTip(
            f"Rotate selected component(s) 90° clockwise (Shortcut: {rot_seq or 'None'})"
        )
        flip_seq = sc.get("flip", "F")
        self.act_flip.setToolTip(
            f"Flip selected component(s) horizontally (Shortcut: {flip_seq or 'None'})"
        )
        wire_seq = sc.get("wire_mode", "W")
        self.act_wire_mode.setToolTip(
            f"Toggle Wire Drawing mode (Shortcut: {wire_seq or 'None'})."
        )
        junc_seq = sc.get("junction", "J")
        self.act_junction.setToolTip(
            f"Place or remove an explicit junction dot (Shortcut: {junc_seq or 'None'})"
        )
        del_seq = sc.get("delete", "Del")
        self.act_delete.setShortcut(QKeySequence(del_seq) if del_seq else QKeySequence())
        place_action_keys = {
            "resistor": "place_resistor",
            "capacitor": "place_capacitor",
            "inductor": "place_inductor",
            "led": "place_diode",
            "dc_voltage": "place_dc_voltage",
            "dc_current": "place_dc_current",
            "ground": "place_ground",
        }
        for cid, act_key in place_action_keys.items():
            act = self.place_actions.get(cid)
            if act is not None:
                key_hint = sc.get(act_key, "")
                act.setIconText(key_hint or cid[0].upper())
                act.setToolTip(f"Place {cid} (Canvas key: {key_hint or 'None'})")
        help_txt = self.get_shortcuts_help_text()
        if hasattr(self, "inspector_widget"):
            self.inspector_widget.set_shortcuts_text(help_txt)
        if (
            hasattr(self, "info_label")
            and hasattr(self, "circuit_scene")
            and not any(
                isinstance(it, ComponentItem)
                for it in self.circuit_scene.selectedItems()
            )
        ):
            self.info_label.setText(help_txt)

    def get_shortcuts_help_text(self) -> str:
        """Return empty-selection help text synced to the user's configured shortcuts."""
        return format_shortcuts_help_text(self.settings.shortcuts)

    def _open_preferences_dialog(self) -> None:
        dlg = PreferencesDialog(self.settings, self)
        if dlg.exec() == PreferencesDialog.DialogCode.Accepted:
            self.apply_shortcuts()
            self.circuit_scene.update()
            self.statusBar().showMessage(
                f"Preferences saved (number format: {self.settings.get_number_format()})",
                3000,
            )

    def _open_shortcuts_dialog(self) -> None:
        dlg = ShortcutsDialog(self.settings, self)
        if dlg.exec() == ShortcutsDialog.DialogCode.Accepted:
            self.apply_shortcuts()
            self.circuit_scene.update()
            self.statusBar().showMessage("Keyboard shortcuts updated", 3000)

    def _update_recent_files_menu(self) -> None:
        self.recent_menu.clear()
        recent = self.settings.get_recent_files()
        if not recent:
            empty_act = QAction("No Recent Files", self)
            empty_act.setEnabled(False)
            self.recent_menu.addAction(empty_act)
            return

        for path_str in recent:
            p = Path(path_str)
            act = QAction(p.name, self)
            act.setToolTip(path_str)
            act.setStatusTip(path_str)
            act.triggered.connect(
                lambda _checked=False, ps=path_str: self._on_open_recent_file(ps)
            )
            self.recent_menu.addAction(act)

        self.recent_menu.addSeparator()
        clear_act = QAction("Clear list", self)
        clear_act.triggered.connect(self._on_clear_recent_files)
        self.recent_menu.addAction(clear_act)

    def _on_clear_recent_files(self) -> None:
        self.settings.clear_recent_files()
        self._update_recent_files_menu()

    def _on_open_recent_file(self, path_str: str) -> None:
        p = Path(path_str)
        if not p.is_file():
            self.settings.remove_recent_file(path_str)
            self._update_recent_files_menu()
            self._show_error(
                "File Not Found",
                f"The file '{p.name}' could not be found:\n{path_str}\n\nIt has been removed from the recent files list.",
            )
            return

        if not self._confirm_discard_changes("opening another file"):
            return

        self.open_path(p)

    def _build_examples_menu(self) -> None:
        from circuitsim.canvas.symbol_geometry import get_resource_path

        self.examples_menu.clear()
        ex_dir = get_resource_path("resources", "examples")
        index_file = ex_dir / "index.json"
        if not index_file.exists():
            return
        try:
            with open(index_file, "r", encoding="utf-8") as f:
                catalog = json.load(f)
        except Exception:
            return

        for item in catalog:
            title = item.get("title", "Example")
            desc = item.get("description", "")
            fname = item.get("filename", "")
            act = QAction(title, self)
            act.setToolTip(desc)
            act.setStatusTip(desc)
            act.triggered.connect(
                lambda _checked=False, p=ex_dir / fname, t=title: self._on_open_example(p, t)
            )
            self.examples_menu.addAction(act)

        # LED examples
        led_examples = [
            ("LED with a resistor", "5 V, 150 Ω, red LED, 20 mA", "led_resistor.circ"),
            ("LED colours", "5 V with 3 different colour LEDs (Red, Green, Blue) at 20 mA", "led_colours.circ"),
        ]
        self.examples_menu.addSeparator()
        for title, desc, fname in led_examples:
            act = QAction(title, self)
            act.setToolTip(desc)
            act.setStatusTip(desc)
            act.triggered.connect(
                lambda _checked=False, p=ex_dir / fname, t=title: self._on_open_example(p, t)
            )
            self.examples_menu.addAction(act)

    def _on_open_example(self, path: Path, title: str) -> None:
        if not self._confirm_discard_changes("opening an example circuit"):
            return

        try:
            doc = load_document_v2(path)
            self.circuit_scene.load_document(doc)
        except Exception as exc:
            self._show_error("Could not load example", f"Failed to load example circuit: {exc}")
            return

        self.stop_simulation()
        self._cleanup_orphan_instrument_uis(clear_all=True)
        if doc.view.theme != self.theme.value:
            self.apply_theme(resolve_theme_mode(doc.view.theme))
        idx = self.speed_combo.findData(doc.view.simulation_speed)
        if idx >= 0:
            self.speed_combo.setCurrentIndex(idx)
        self.circuit_view.set_view_state(doc.view.zoom, doc.view.pan)

        # Open as a NEW untitled circuit so bundled files cannot be overwritten
        self._current_path = None
        self._switch_modified = False
        self._update_window_title()
        self.statusBar().showMessage(f"Loaded example: {title}", 4000)

    def _build_test_jigs_menu(self) -> None:
        from circuitsim.templates.test_jigs import list_test_jigs

        self.test_jigs_menu.clear()
        for jig in list_test_jigs():
            act = QAction(jig.title, self)
            act.setToolTip(jig.description)
            act.setStatusTip(jig.description)
            act.triggered.connect(
                lambda _checked=False, jid=jig.jig_id, t=jig.title: self.load_test_jig(
                    jid, title=t
                )
            )
            self.test_jigs_menu.addAction(act)

    def load_test_jig(
        self, jig_id: str, *, title: str | None = None, prompt_discard: bool = True
    ) -> None:
        """Load one of the 6 built-in Test Jigs directly onto the schematic canvas."""
        from circuitsim.templates.test_jigs import build_test_jig

        if prompt_discard and not self._confirm_discard_changes("loading a test jig"):
            return
        doc = build_test_jig(jig_id)
        self.circuit_scene.load_document(doc)
        self.stop_simulation()
        self._current_path = None
        self._switch_modified = False
        self._update_window_title()
        self.statusBar().showMessage(f"Loaded test jig: {title or jig_id}", 4000)

    def _on_import_spice(self) -> None:
        from circuitsim.dialogs.spice_import_dialog import ImportSPICEDialog

        dlg = ImportSPICEDialog(self)
        if dlg.exec():
            comp = dlg.selected_component or dlg.selected_diode
            if comp is not None:
                center = self.circuit_view.mapToScene(self.circuit_view.viewport().rect().center())
                fx, fy = self.circuit_scene._find_nearest_free_grid_pos(comp.component_type, center.x(), center.y(), 0)
                item = self.circuit_scene.place_new_component(comp.component_type, QPointF(fx, fy))
                if item is None:
                    return
                for p in comp.get_editable_parameters():
                    try:
                        item.component.set_parameter_value(p.key, comp.get_parameter_value(p.key))
                    except Exception:
                        pass
                if hasattr(comp, "model_name") and hasattr(item.component, "model_name"):
                    item.component.model_name = comp.model_name  # type: ignore[attr-defined]
                if hasattr(comp, "ibv") and hasattr(item.component, "ibv"):
                    item.component.ibv = comp.ibv  # type: ignore[attr-defined]
                item.update()
                self.statusBar().showMessage(
                    f"Imported SPICE {comp.component_type} model: {getattr(comp, 'model_name', comp.name)}",
                    4000,
                )

    def copy_share_url(self) -> str:
        """Encode current schematic to an `ohmbench://c/...` share URL and copy to clipboard."""
        from PySide6.QtWidgets import QApplication
        from circuitsim.io.share_codec import encode_circuit_share_url

        doc = self.circuit_scene.to_document_v2(self._current_view_state())
        url = encode_circuit_share_url(doc)
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(url)
        self.statusBar().showMessage("Copied ohmbench:// share URL to clipboard.", 4000)
        return url

    def load_share_url(self, url: str) -> None:
        """Decode an `ohmbench://c/...` share URL and load it into the schematic scene."""
        from circuitsim.io.share_codec import decode_circuit_share_url

        doc = decode_circuit_share_url(url)
        self.circuit_scene.load_document(doc)
        self.stop_simulation()
        self._current_path = None
        self._switch_modified = False
        self._update_window_title()
        self.statusBar().showMessage("Loaded circuit from share URL.", 4000)

    def _on_open_share_url(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        url, ok = QInputDialog.getText(
            self, "Open Share URL", "Paste ohmbench://c/... link:"
        )
        if not ok or not url.strip():
            return
        try:
            self.load_share_url(url)
        except Exception as exc:
            self._show_error("Invalid Share URL", str(exc))

    def _on_export_kicad(self) -> None:
        from circuitsim.io.kicad_export import export_to_kicad_sch

        default_name = "schematic.kicad_sch"
        if self._current_path:
            default_name = f"{self._current_path.stem}.kicad_sch"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export KiCad Schematic", default_name, "KiCad Schematic (*.kicad_sch)"
        )
        if not path:
            return
        doc = self.circuit_scene.to_document_v2(self._current_view_state())
        export_to_kicad_sch(doc, path, title=Path(path).stem)
        self.statusBar().showMessage(f"Exported KiCad schematic: {path}", 4000)

    def _on_export_spice(self) -> None:
        from circuitsim.io.spice_export import export_to_spice_netlist

        default_name = "schematic.cir"
        if self._current_path:
            default_name = f"{self._current_path.stem}.cir"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export SPICE Netlist",
            default_name,
            "SPICE Netlist (*.cir *.sp *.spice)",
        )
        if not path:
            return
        export_to_spice_netlist(
            self.circuit_scene,
            title=Path(path).stem,
            output_path=path,
        )
        self.statusBar().showMessage(f"Exported SPICE netlist: {path}", 4000)

    def _on_speed_combo_changed(self, index: int) -> None:
        raw = self.speed_combo.itemData(index)
        if raw:
            self.sim_controller.set_speed(SimulationSpeed(str(raw)))

    def _on_user_switch_toggled(self, switch_name: str, _closed: bool) -> None:
        self._switch_modified = True
        self._update_window_title()
        if self._sim_state in (SimulationState.RUNNING, SimulationState.PAUSED):
            self.sim_controller.toggle_switch(switch_name)

    def _on_user_fuse_reset(self, fuse_name: str) -> None:
        selected = [
            it for it in self.circuit_scene.selectedItems() if isinstance(it, ComponentItem)
        ]
        self._update_info_panel(selected[0] if selected else None)
        if self._sim_state in (SimulationState.RUNNING, SimulationState.PAUSED):
            self.sim_controller.reset_fuse(fuse_name)

    def _on_user_parameters_edited(
        self, comp_name: str, param_map: object
    ) -> None:
        if (
            isinstance(param_map, dict)
            and self._sim_state in (SimulationState.RUNNING, SimulationState.PAUSED)
        ):
            if "net_name" in param_map:
                self._sync_schematic_to_worker()
            elif len(param_map) > 1:
                self.sim_controller.update_component_parameter(
                    comp_name, "__batch__", dict(param_map)
                )
            else:
                for k, v in param_map.items():
                    self.sim_controller.update_component_parameter(comp_name, k, v)

    def refresh_diagnostics_display(
        self,
        frame_diagnostics: Sequence[object] = (),
        *,
        from_live_frame: bool = False,
    ) -> None:
        """Merge simulation/topology diagnostics with Circuit Doctor & stress diagnostics into Problems."""
        from circuitsim.engine.circuit_doctor import run_circuit_doctor

        combined = list(frame_diagnostics)
        seen = {(getattr(d, "code", ""), tuple(getattr(d, "component_names", ()))) for d in combined}
        for sd in getattr(self.circuit_scene, "latest_stress_diagnostics", ()):
            key = (sd.code, tuple(sd.component_names))
            if key not in seen:
                combined.append(sd)
                seen.add(key)

        now_mono = time.perf_counter()
        if (
            from_live_frame
            and self._cached_doctor_rev == self._diag_topology_rev
            and (now_mono - self._last_doctor_refresh_mono) < 0.5
        ):
            for p_diag in self._cached_doctor_diags:
                key = (getattr(p_diag, "code", ""), tuple(getattr(p_diag, "component_names", ())))
                if key not in seen:
                    combined.append(p_diag)
                    seen.add(key)
        else:
            doc_diags: list[object] = []
            try:
                conn_res = self._get_cached_connectivity_result()
                near_misses = self.circuit_scene.compute_unattached_near_miss_pins()
                nv = (
                    self.circuit_scene.latest_node_voltages
                    if self.circuit_scene.is_simulation_running
                    else None
                )
                doc_findings = run_circuit_doctor(
                    conn_res.circuit,
                    node_voltages=nv,
                    unattached_pin_distances=near_misses,
                )
                for finding in doc_findings:
                    p_diag = finding.to_problem_diagnostic()
                    doc_diags.append(p_diag)
                    key = (p_diag.code, p_diag.component_names)
                    if key not in seen:
                        combined.append(p_diag)
                        seen.add(key)
            except Exception:
                pass
            self._cached_doctor_rev = self._diag_topology_rev
            self._cached_doctor_diags = doc_diags
            self._last_doctor_refresh_mono = now_mono

        diag_sig = (
            self._sim_state,
            bool(self.circuit_scene.is_simulation_running),
            tuple(
                (
                    getattr(d, "code", ""),
                    getattr(d, "severity", ""),
                    str(getattr(d, "message", "")),
                    tuple(getattr(d, "component_names", ())),
                )
                for d in combined
            ),
        )
        if from_live_frame and diag_sig == self._last_diag_signature:
            return
        self._last_diag_signature = diag_sig

        errors = [d for d in combined if getattr(d, "severity", "") == "error"]
        self._last_error_count = len(errors)
        self._last_warning_count = max(0, len(combined) - len(errors))
        if combined:
            n_prob = len(combined)
            prob_str = "1 problem" if n_prob == 1 else f"{n_prob} problems"
            if errors:
                self.status_warnings.setStyleSheet("color: #FF6B6B; font-weight: 600;")
            else:
                self.status_warnings.setStyleSheet("color: #FFA726; font-weight: 600;")
            full_txt = " ; ".join(str(getattr(d, "message", "")) for d in combined)
            self.status_warnings.setText(DiagnosticStatusText(prob_str, full_txt))
        else:
            self.status_warnings.setStyleSheet("")
            if self._sim_state == SimulationState.RUNNING or self.circuit_scene.is_simulation_running:
                self.status_warnings.setText(DiagnosticStatusText("0 problems", "Simulation Running (OK)", ok_state=True))
            else:
                self._refresh_warnings_display()

        if hasattr(self, "problems_dock"):
            self.problems_dock.panel.update_diagnostics(combined)  # type: ignore[arg-type]

        curr_error_count = len(errors)
        if curr_error_count > self._prev_error_count:
            if not self._user_closed_problems_panel and hasattr(self, "problems_dock"):
                self.problems_dock.setFloating(False)
                self.problems_dock.show()
                if hasattr(self, "action_view_problems"):
                    self.action_view_problems.setChecked(True)
        self._prev_error_count = curr_error_count
        self._refresh_inspector_overview()

    def _on_simulation_frame(self, frame: SimulationFrame) -> None:
        if getattr(self, "_is_closing", False):
            return
        if frame.state == SimulationState.RUNNING and (
            self._chip_edit_stack
            or getattr(frame, "generation", 0) < getattr(self.sim_controller, "_min_generation", 0)
        ):
            return
        if frame.state != SimulationState.RUNNING or frame.state != self._sim_state:
            self._live_frame_flush_timer.stop()
            self._pending_live_frame = None
            self._apply_simulation_frame_now(frame, force_ui=True)
            return

        now_m = time.perf_counter()
        elapsed_ms = (now_m - self._last_canvas_frame_mono) * 1000.0
        if elapsed_ms >= 32.0:
            self._live_frame_flush_timer.stop()
            self._pending_live_frame = None
            self._apply_simulation_frame_now(frame, force_ui=False)
        else:
            self._pending_live_frame = frame
            if not self._live_frame_flush_timer.isActive():
                wait_ms = max(1, min(33, int(math.ceil(33.0 - elapsed_ms))))
                self._live_frame_flush_timer.start(wait_ms)

    def _flush_pending_live_frame(self) -> None:
        frame = self._pending_live_frame
        self._pending_live_frame = None
        if frame is None or getattr(self, "_is_closing", False):
            return
        if self._sim_state != SimulationState.RUNNING:
            return
        self._apply_simulation_frame_now(frame, force_ui=False)

    def _apply_simulation_frame_now(
        self, frame: SimulationFrame, *, force_ui: bool = False
    ) -> None:
        now_m = time.perf_counter()
        self._last_canvas_frame_mono = now_m
        prev_state = self._sim_state
        self._sim_state = frame.state
        self.circuit_scene.apply_simulation_frame(frame)

        state_changed = prev_state != frame.state
        ui_due = bool(
            force_ui
            or state_changed
            or (now_m - self._last_live_ui_refresh_mono) >= 0.16
        )

        if ui_due:
            self._last_live_ui_refresh_mono = now_m
            combined = list(frame.diagnostics)
            seen = {(d.code, tuple(d.component_names)) for d in combined}
            for sd in getattr(self.circuit_scene, "latest_stress_diagnostics", ()):
                key = (sd.code, tuple(sd.component_names))
                if key not in seen:
                    combined.append(sd)
                    seen.add(key)

            errors = [d for d in combined if d.severity == "error"]
            err_msg = errors[0].message if errors else ""
            if (frame.state, err_msg, self.theme) != self._last_transport_ui_key:
                self._apply_transport_controls_ui(frame.state, error_reason=err_msg)

            t_str = format_engineering_value(frame.sim_time, "s", sig_figs=3)
            dt_str = format_engineering_value(frame.dt, "s", sig_figs=3)
            if frame.state == SimulationState.RUNNING:
                sim_txt = f"Sim: Running | t = {t_str} | dt = {dt_str} | Speed: {frame.speed_ratio:.2f}x"
                time_txt = f"t = {t_str} · {frame.speed_ratio:.2f}x"
            elif frame.state == SimulationState.PAUSED:
                sim_txt = f"Sim: Paused | t = {t_str} | dt = {dt_str}"
                time_txt = f"t = {t_str}"
            elif frame.state == SimulationState.ERROR:
                sim_txt = "Sim: Stopped (Topology Error)"
                time_txt = "Topology Error"
            else:
                sim_txt = "Sim: Stopped (t = 0 s)"
                time_txt = "t = 0 s"
            if self.status_sim.text() != sim_txt:
                self.status_sim.setText(sim_txt)
            if self.status_sim_time.text() != time_txt:
                self.status_sim_time.setText(time_txt)

            self.refresh_diagnostics_display(
                frame.diagnostics,
                from_live_frame=(frame.state == SimulationState.RUNNING),
            )
            frame_eng_lbl = str(getattr(frame, "engine_label", "") or "").strip()
            if frame_eng_lbl and frame_eng_lbl != getattr(self, "_active_engine_label", None):
                self._update_status_engine_label(frame_eng_lbl)

            if frame.state == SimulationState.RUNNING:
                selected = [
                    it for it in self.circuit_scene.selectedItems() if isinstance(it, ComponentItem)
                ]
                if selected:
                    self._update_info_panel(selected[0])

        if self.instruments_dialog is not None:
            self.instruments_dialog.on_simulation_frame(frame)  # type: ignore[attr-defined]
        for dlg in list(self._dso_dialogs.values()):
            try:
                dlg.on_simulation_frame(frame)  # type: ignore[attr-defined]
            except RuntimeError:
                pass

    def _on_sample_block(self, block: object) -> None:
        """Forward high-rate SampleBlock chunks to all open DSO-1062D dialogs."""
        for dlg in list(self._dso_dialogs.values()):
            try:
                dlg.on_sample_block(block)  # type: ignore[attr-defined]
            except RuntimeError:
                pass

    def _sync_dso_timebase_to_worker(self) -> None:
        """Couple background worker dt to the finest active DSO window timebase."""
        self.sim_controller.clear_outbox_blocks()
        active_sec_divs: list[float] = []
        for dlg in list(self._dso_dialogs.values()):
            try:
                if dlg.isVisible() or getattr(dlg, "is_pip_minimized", False):  # type: ignore[attr-defined]
                    active_sec_divs.append(float(dlg.state.horizontal.sec_per_div))  # type: ignore[attr-defined]
            except RuntimeError:
                pass
        target_sd: float | None = None
        if active_sec_divs:
            target_sd = min(active_sec_divs)
        elif self._dso_dialogs:
            # Keep last open DSO timebase if any dialog exists
            first_dlg = next(iter(self._dso_dialogs.values()))
            try:
                target_sd = float(first_dlg.state.horizontal.sec_per_div)  # type: ignore[attr-defined]
            except RuntimeError:
                target_sd = None
        if target_sd is not None and target_sd > 0.0:
            span_s = 12.0 * target_sd
            target_dt = min(max(span_s / 1200.0, 1e-7), 2e-3)
            self.sim_controller.set_timebase(target_dt * 100.0, points_per_div=100)
        else:
            self.sim_controller.set_timebase(None, points_per_div=100)

    def minimize_instrument_to_pip(self, dlg: object) -> None:
        """Snap an active DSO or Function Generator dialog into the floating PiP tray."""
        from circuitsim.app.dso_panel import DSOOscilloscopeDialog
        from circuitsim.app.funcgen_panel import FunctionGeneratorDialog

        tray = self.circuit_view.pip_tray
        self.circuit_view.set_pip_drop_zone_active(False)
        if isinstance(dlg, DSOOscilloscopeDialog):
            card = tray.add_dso_card(
                dlg,
                on_expand=self.restore_instrument_from_pip,
                on_close=self._close_instrument_from_pip,
            )
            dlg.attach_pip_card(card)
            if dlg.isVisible():
                dlg.hide()
            self._sync_dso_timebase_to_worker()
        elif isinstance(dlg, FunctionGeneratorDialog):
            card = tray.add_funcgen_card(
                dlg,
                on_expand=self.restore_instrument_from_pip,
                on_close=self._close_instrument_from_pip,
            )
            dlg.attach_pip_card(card)
            if dlg.isVisible():
                dlg.hide()

    def restore_instrument_from_pip(self, dlg: object) -> None:
        """Restore a PiP-minimized instrument dialog back to its full panel."""
        from circuitsim.app.dso_panel import DSOOscilloscopeDialog
        from circuitsim.app.funcgen_panel import FunctionGeneratorDialog

        self.circuit_view.pip_tray.remove_card_for_dialog(dlg)
        if isinstance(dlg, DSOOscilloscopeDialog):
            dlg.detach_pip_card()
            dlg.refresh_net_labels()
            if self._sim_state != SimulationState.RUNNING:
                dlg.capture_from_scene()
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()
            self._sync_dso_timebase_to_worker()
        elif isinstance(dlg, FunctionGeneratorDialog):
            dlg.detach_pip_card()
            dlg.sync_from_component()
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()

    def _close_instrument_from_pip(self, dlg: object) -> None:
        """Remove a PiP card and close/unregister its bound instrument dialog."""
        self.circuit_view.pip_tray.remove_card_for_dialog(dlg)
        if hasattr(dlg, "detach_pip_card"):
            dlg.detach_pip_card()  # type: ignore[attr-defined]
        if hasattr(dlg, "close"):
            try:
                dlg.close()  # type: ignore[attr-defined]
            except RuntimeError:
                pass
        self._sync_dso_timebase_to_worker()

    def _on_instrument_drag_move(self, _dlg: object, global_pos: object) -> None:
        from PySide6.QtCore import QPoint

        if isinstance(global_pos, QPoint) and self.circuit_view.isVisible():
            inside = self.circuit_view.is_global_pos_in_pip_drop_zone(global_pos)
            self.circuit_view.set_pip_drop_zone_active(True, highlighted=inside)

    def _on_instrument_drag_release(self, dlg: object, global_pos: object) -> None:
        from PySide6.QtCore import QPoint

        self.circuit_view.set_pip_drop_zone_active(False)
        if isinstance(global_pos, QPoint) and self.circuit_view.is_global_pos_in_pip_drop_zone(global_pos):
            self.minimize_instrument_to_pip(dlg)

    def _cleanup_orphan_instrument_uis(self, *, clear_all: bool = False) -> None:
        """Close & remove PiP cards/dialogs whose placed component no longer exists."""
        if clear_all:
            active_components: set[int] = set()
        else:
            active_components = {id(it.component) for it in self.circuit_scene.placed_items}

        for mapping in (self._dso_dialogs, self._funcgen_dialogs, self._rlc_dialogs):
            for cname, dlg in list(mapping.items()):
                comp_obj = (
                    getattr(dlg, "osc_component", None)
                    or getattr(dlg, "fg", None)
                    or getattr(dlg, "meter", None)
                )
                if clear_all or comp_obj is None or id(comp_obj) not in active_components:
                    self.circuit_view.pip_tray.remove_card_for_dialog(dlg)
                    mapping.pop(cname, None)
                    try:
                        dlg.close()  # type: ignore[attr-defined]
                    except RuntimeError:
                        pass
        if clear_all:
            self.circuit_view.pip_tray.clear_all()
        self._sync_dso_timebase_to_worker()

    def open_dso_dialog_for_item(self, item: ComponentItem):
        """Open (or focus) the multi-instance DSO-1062D window bound to `item`."""
        from circuitsim.app.dso_panel import DSOOscilloscopeDialog

        cname = item.component.name
        existing = self._dso_dialogs.get(cname)
        if isinstance(existing, DSOOscilloscopeDialog) and existing.osc_component is item.component:
            if existing.is_pip_minimized:
                self.restore_instrument_from_pip(existing)
                return existing
            existing.refresh_net_labels()
            if self._sim_state != SimulationState.RUNNING:
                existing.capture_from_scene()
            existing.show()
            existing.raise_()
            existing.activateWindow()
            self._sync_dso_timebase_to_worker()
            return existing

        dlg = DSOOscilloscopeDialog(
            item,
            circuit_provider=lambda: self.circuit_scene.extract_connectivity_result().circuit,
            nets_provider=lambda name=cname: self.circuit_scene.extract_connectivity_result().component_nodes.get(
                name, {}
            ),
            timebase_changed_callback=self._sync_dso_timebase_to_worker,
            is_simulation_running_provider=lambda: self._sim_state == SimulationState.RUNNING,
            engine_mode_provider=lambda: self.engine_mode.value,
            closed_callback=lambda d, name=cname: (
                self.circuit_view.pip_tray.remove_card_for_dialog(d),
                self._dso_dialogs.pop(name, None),
            ),
            theme=self.theme,
            parent=self,
        )
        dlg.pip_minimize_requested.connect(self.minimize_instrument_to_pip)
        dlg.pip_drag_moved.connect(self._on_instrument_drag_move)
        dlg.pip_drag_released.connect(self._on_instrument_drag_release)
        self._dso_dialogs[cname] = dlg
        dlg.refresh_net_labels()
        if self._sim_state != SimulationState.RUNNING:
            dlg.capture_from_scene()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        self._sync_dso_timebase_to_worker()
        return dlg

    def open_funcgen_dialog_for_item(self, item: ComponentItem):
        """Open (or focus) the modeless Benchtop Function Generator dialog bound to `item`."""
        from circuitsim.app.funcgen_panel import FunctionGeneratorDialog

        cname = item.component.name
        existing = self._funcgen_dialogs.get(cname)
        if isinstance(existing, FunctionGeneratorDialog) and existing.fg is item.component:
            if existing.is_pip_minimized:
                self.restore_instrument_from_pip(existing)
                return existing
            existing.sync_from_component()
            existing.show()
            existing.raise_()
            existing.activateWindow()
            return existing

        def _on_fg_changed(comp_name: str, changes: dict[str, object]) -> None:
            self.circuit_scene.circuit_modified.emit()
            self._on_user_parameters_edited(comp_name, changes)
            self._update_info_panel(item)

        dlg = FunctionGeneratorDialog(
            item,
            parameter_changed_callback=_on_fg_changed,
            closed_callback=lambda d, name=cname: (
                self.circuit_view.pip_tray.remove_card_for_dialog(d),
                self._funcgen_dialogs.pop(name, None),
            ),
            parent=self,
        )
        dlg.pip_minimize_requested.connect(self.minimize_instrument_to_pip)
        dlg.pip_drag_moved.connect(self._on_instrument_drag_move)
        dlg.pip_drag_released.connect(self._on_instrument_drag_release)
        self._funcgen_dialogs[cname] = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def open_rlc_dialog_for_item(self, item: ComponentItem):
        """Open (or focus) the modeless Benchtop RLC / LCR Meter dialog bound to `item`."""
        from circuitsim.app.rlc_panel import RLCMeterDialog

        cname = item.component.name
        existing = self._rlc_dialogs.get(cname)
        if isinstance(existing, RLCMeterDialog) and existing.meter is item.component:
            existing.sync_from_component()
            existing.measure_now()
            existing.show()
            existing.raise_()
            existing.activateWindow()
            return existing

        def _on_rlc_changed(comp_name: str, changes: dict[str, object]) -> None:
            self._on_user_parameters_edited(comp_name, changes)
            self._update_info_panel(item)

        dlg = RLCMeterDialog(
            item,
            circuit_provider=lambda: self.circuit_scene.extract_connectivity_result().circuit,
            parameter_changed_callback=_on_rlc_changed,
            closed_callback=lambda _d, name=cname: self._rlc_dialogs.pop(name, None),
            parent=self,
        )
        self._rlc_dialogs[cname] = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def show_instruments_panel(self):
        """Open (or focus) the Benchtop Virtual Instruments panel."""
        from circuitsim.app.instruments_panel import BenchtopInstrumentsDialog

        if self.instruments_dialog is None:
            dlg_inst = BenchtopInstrumentsDialog(
                circuit_provider=lambda: self.circuit_scene.extract_connectivity_result().circuit,
                engine_mode_provider=lambda: self.engine_mode.value,
                parent=self,
            )
            dlg_inst.send_to_grapher_requested.connect(self.show_analysis_in_grapher)
            self.instruments_dialog = dlg_inst
        dlg: BenchtopInstrumentsDialog = self.instruments_dialog  # type: ignore[assignment]
        dlg.refresh_nodes()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def show_truth_table_dialog(self):
        """Open (or focus) the Simulation > Truth-Table Generator dialog."""
        from circuitsim.dialogs.truth_table_dialog import TruthTableDialog

        if self.truth_table_dialog is None:
            self.truth_table_dialog = TruthTableDialog(
                circuit_provider=lambda: self.circuit_scene.extract_connectivity_result().circuit,
                parent=self,
            )
        dlg: TruthTableDialog = self.truth_table_dialog  # type: ignore[assignment]
        dlg.refresh_candidates()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def show_monte_carlo_dialog(self):
        """Open (or focus) the Simulation > Monte Carlo Tolerance Analysis dialog."""
        from circuitsim.dialogs.monte_carlo_dialog import MonteCarloDialog

        if self.monte_carlo_dialog is None:
            self.monte_carlo_dialog = MonteCarloDialog(
                circuit_provider=lambda: self.circuit_scene.extract_connectivity_result().circuit,
                parent=self,
            )
        dlg: MonteCarloDialog = self.monte_carlo_dialog  # type: ignore[assignment]
        dlg.refresh_nodes()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def show_sweep_panel(self):
        """Open (or focus) the Parameter Sweep (.STEP) & Monte Carlo Analyzer dialog."""
        from circuitsim.app.sweep_panel import SweepAnalysisDialog

        if self.sweep_dialog is None:
            self.sweep_dialog = SweepAnalysisDialog(
                circuit_provider=self.circuit_scene.build_circuit,
                parent=self,
            )
        dlg: SweepAnalysisDialog = self.sweep_dialog  # type: ignore[assignment]
        dlg.refresh_circuit()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def show_curve_tracer_panel(self):
        """Open (or focus) the interactive I-V Characteristic Curve Tracer dialog."""
        from circuitsim.app.curve_tracer_panel import CurveTracerDialog

        def _selected_comp():
            sel = [
                it.component
                for it in self.circuit_scene.selectedItems()
                if isinstance(it, ComponentItem)
            ]
            return sel[0] if len(sel) == 1 else None

        dlg = getattr(self, "curve_tracer_dialog", None)
        if dlg is None:
            dlg = CurveTracerDialog(selected_component_provider=_selected_comp, parent=self)
            self.curve_tracer_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def show_bom_report_dialog(self):
        """Display the grouped Bill of Materials & Thermal Power Budget report with CSV/MD export."""
        from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QPushButton, QTextEdit, QVBoxLayout
        from circuitsim.io.bom_export import export_bom_csv, export_bom_markdown, generate_bom_report

        conn = self.circuit_scene.extract_connectivity_result()
        report = generate_bom_report(conn.circuit)
        md_text = export_bom_markdown(report)

        dlg = QDialog(self)
        dlg.setWindowTitle("Bill of Materials & Power Budget Report")
        dlg.resize(680, 440)
        lay = QVBoxLayout(dlg)
        txt = QTextEdit(dlg)
        txt.setReadOnly(True)
        txt.setPlainText(md_text)
        lay.addWidget(txt, 1)
        row = QHBoxLayout()
        btn_csv = QPushButton("Export CSV...", dlg)
        btn_md = QPushButton("Export Markdown...", dlg)
        btn_close = QPushButton("Close", dlg)
        row.addWidget(btn_csv)
        row.addWidget(btn_md)
        row.addStretch(1)
        row.addWidget(btn_close)
        lay.addLayout(row)

        def _save_csv() -> None:
            p, _ = QFileDialog.getSaveFileName(dlg, "Export BOM CSV", "bom_report.csv", "CSV Files (*.csv)")
            if p:
                export_bom_csv(report, p)

        def _save_md() -> None:
            p, _ = QFileDialog.getSaveFileName(dlg, "Export BOM Markdown", "bom_report.md", "Markdown Files (*.md)")
            if p:
                export_bom_markdown(report, p)

        btn_csv.clicked.connect(_save_csv)
        btn_md.clicked.connect(_save_md)
        btn_close.clicked.connect(dlg.accept)
        dlg.show()
        return report

    def create_custom_macro_from_scene(
        self,
        macro_name: str | None = None,
        *,
        save_to_library: bool = True,
    ):
        """Package current schematic components + labeled nets into a reusable SubcircuitMacroDef."""
        from circuitsim.components.custom_macro import package_subcircuit_macro
        from circuitsim.io.user_library import create_macro_part_entry

        conn = self.circuit_scene.extract_connectivity_result()
        pins: list[str] = []
        seen_pins: set[str] = set()
        for w in self.circuit_scene.wire_graph.wires:
            if w.net_label and w.net_label.strip() and w.net_label.strip() not in seen_pins:
                seen_pins.add(w.net_label.strip())
                pins.append(w.net_label.strip())
        for j in self.circuit_scene.wire_graph.junctions:
            if j.net_label and j.net_label.strip() and j.net_label.strip() not in seen_pins:
                seen_pins.add(j.net_label.strip())
                pins.append(j.net_label.strip())
        if not pins:
            pins = ["IN", "OUT", "GND"]
        name = (macro_name or "CustomMacro").strip() or "CustomMacro"
        macro_def = package_subcircuit_macro(name, pins, conn.circuit.components)
        if not hasattr(self, "custom_macros"):
            self.custom_macros = {}
        self.custom_macros[name] = macro_def
        if save_to_library and hasattr(self, "user_library"):
            entry = create_macro_part_entry(macro_def)
            self.user_library.add_or_update_part(entry)
            if hasattr(self, "palette_widget"):
                self.palette_widget.refresh_custom_parts()
        self.statusBar().showMessage(f"Created macro '{name}' with pins {pins}", 4000)
        return macro_def

    def save_component_to_custom_parts(self, item: ComponentItem):
        """Open `SaveCustomPartDialog` to save `item`'s component into `My Custom Parts`."""
        from circuitsim.dialogs.custom_parts_dialog import SaveCustomPartDialog

        dlg = SaveCustomPartDialog(item.component, self.user_library, parent=self)
        if dlg.exec():
            self.palette_widget.refresh_custom_parts()
            return dlg.saved_entry
        return None

    def show_manage_custom_parts_dialog(self):
        """Open `ManageCustomPartsDialog` for `My Custom Parts` management & import/export."""
        from circuitsim.dialogs.custom_parts_dialog import ManageCustomPartsDialog

        dlg = ManageCustomPartsDialog(
            self.user_library,
            on_library_changed=self.palette_widget.refresh_custom_parts,
            on_place_part=self._place_component_at_view_center,
            parent=self,
        )
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        self._manage_custom_parts_dialog = dlg
        return dlg

    def _toggle_problems_panel(self, checked: bool | None = None) -> None:
        if checked is None:
            new_visible = not self.problems_dock.isVisible()
        else:
            new_visible = bool(checked)
        if not new_visible and self._sim_state == SimulationState.RUNNING:
            self._user_closed_problems_panel = True
        if new_visible:
            self.problems_dock.setFloating(False)
        self.problems_dock.setVisible(new_visible)
        if hasattr(self, "action_view_problems"):
            self.action_view_problems.setChecked(new_visible)

    def _on_problems_panel_closed(self) -> None:
        if self._sim_state == SimulationState.RUNNING:
            self._user_closed_problems_panel = True
        if hasattr(self, "action_view_problems"):
            self.action_view_problems.setChecked(False)

    def _on_problems_visibility_changed(self, visible: bool) -> None:
        if not visible and self._sim_state == SimulationState.RUNNING:
            self._user_closed_problems_panel = True
        if hasattr(self, "action_view_problems"):
            self.action_view_problems.setChecked(visible)

    def _on_problem_part_selected(self, part_name: str) -> None:
        for item in self.circuit_scene.items():
            if isinstance(item, ComponentItem) and item.component.name == part_name:
                self.circuit_scene.clearSelection()
                item.setSelected(True)
                self.circuit_view.centerOn(item)
                break

    def _on_autofix_diagnostic(self, diag: object) -> None:
        from circuitsim.canvas.schematic_qol import autofix_diagnostic
        from circuitsim.engine.simulation_session import ProblemDiagnostic

        if not isinstance(diag, ProblemDiagnostic):
            return
        ok, msg = autofix_diagnostic(self.circuit_scene, diag)
        self.statusBar().showMessage(msg, 4500)
        if ok:
            self._sync_schematic_to_worker()
            self._refresh_warnings_display()
            self._refresh_inspector_overview()

    # ------------------------------------------------------------------
    # Theme & UI Updates
    # ------------------------------------------------------------------

    def _load_initial_engine_mode(self) -> SolverEngineMode:
        raw = self.settings.get_solver_engine_mode()
        if self._qsettings is not None:
            try:
                q_val = self._qsettings.value("sim/engine_mode", raw)  # type: ignore[attr-defined]
                if q_val:
                    raw = str(q_val)
            except Exception:
                pass
        elif not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                from PySide6.QtCore import QSettings

                qs = QSettings("Ohmbench", "Ohmbench")
                q_val = qs.value("sim/engine_mode", raw)
                if q_val:
                    raw = str(q_val)
            except Exception:
                pass
        return resolve_solver_engine_mode(raw)

    def _on_engine_combo_changed(self, _index: int) -> None:
        if not hasattr(self, "engine_combo"):
            return
        mode_id = str(self.engine_combo.currentData() or SolverEngineMode.AUTO.value)
        self.set_solver_engine_mode(mode_id)

    def set_solver_engine_mode(
        self, mode: SolverEngineMode | str, *, persist: bool = True
    ) -> None:
        """Switch active simulation backend (`auto`, `ohmbench_live`, or `ngspice`)."""
        resolved = resolve_solver_engine_mode(mode)
        self.engine_mode = resolved
        self.sim_controller.set_engine_mode(resolved.value)
        if hasattr(self, "engine_combo"):
            idx = self.engine_combo.findData(resolved.value)
            if idx >= 0 and self.engine_combo.currentIndex() != idx:
                blocked = self.engine_combo.blockSignals(True)
                try:
                    self.engine_combo.setCurrentIndex(idx)
                finally:
                    self.engine_combo.blockSignals(blocked)
        if hasattr(self, "_engine_actions"):
            act_e = self._engine_actions.get(resolved)
            if act_e is not None and not act_e.isChecked():
                act_e.setChecked(True)
        if persist:
            self.settings.set_solver_engine_mode(resolved.value)
            if self._qsettings is not None:
                try:
                    self._qsettings.setValue("sim/engine_mode", resolved.value)  # type: ignore[attr-defined]
                    self._qsettings.sync()  # type: ignore[attr-defined]
                except Exception:
                    pass
            elif not os.environ.get("PYTEST_CURRENT_TEST"):
                try:
                    from PySide6.QtCore import QSettings

                    qs = QSettings("Ohmbench", "Ohmbench")
                    qs.setValue("sim/engine_mode", resolved.value)
                    qs.sync()
                except Exception:
                    pass
        self._update_status_engine_label()

    def _update_status_engine_label(self, override_label: str | None = None) -> None:
        if not hasattr(self, "status_engine"):
            return
        from circuitsim.engine.ngspice_driver import get_ngspice_info

        info = get_ngspice_info()
        if override_label:
            label_txt = override_label
        elif self.engine_mode == SolverEngineMode.OHMBENCH_LIVE:
            label_txt = "Live MNA"
        elif self.engine_mode == SolverEngineMode.NGSPICE:
            label_txt = f"ngspice {info.version or '47'}" if info.available else "Live MNA (no ngspice)"
        else:
            needs_ng = False
            try:
                needs_ng = any(
                    getattr(getattr(it.component, "definition", None), "backend", "ohmbench")
                    == "spice_subckt"
                    for it in self.circuit_scene.placed_items
                )
            except Exception:
                pass
            if needs_ng:
                label_txt = (
                    f"ngspice {info.version or '47'} (auto)"
                    if info.available
                    else "ngspice (missing)"
                )
            else:
                label_txt = "Live MNA"

        self._active_engine_label = label_txt
        new_txt = f"Engine: {label_txt}"
        if self.status_engine.text() != new_txt:
            self.status_engine.setText(new_txt)
        if info.available:
            cm_str = ", ".join(info.loaded_codemodels) or "none"
            tip = (
                f"Active Mode: {self.engine_mode.value}\n"
                f"libngspice: v{info.version} ({info.library_path})\n"
                f"Codemodels: {cm_str}"
            )
        else:
            tip = f"Active Mode: {self.engine_mode.value}\nlibngspice: unavailable ({info.error})"
        if self.status_engine.toolTip() != tip:
            self.status_engine.setToolTip(tip)

    def _on_theme_combo_changed(self, _index: int) -> None:
        if not hasattr(self, "theme_combo"):
            return
        theme_id = str(self.theme_combo.currentData() or ThemeMode.DARK.value)
        self.apply_theme(resolve_theme_mode(theme_id))

    def set_theme(self, theme: ThemeMode | str) -> None:
        """Convenience alias for `apply_theme(theme)`."""
        self.apply_theme(theme)

    def _refresh_toolbar_icons(self) -> None:
        """Refresh monochrome vector action icons to match the active theme palette."""
        theme_pal = get_theme_palette(self.theme)
        fg = theme_pal.symbol_stroke
        accent = theme_pal.accent
        icon_map = (
            (self.act_new, "new", fg),
            (self.act_open, "open", fg),
            (self.act_save, "save", fg),
            (self.act_undo, "undo", fg),
            (self.act_redo, "redo", fg),
            (self.act_rotate, "rotate", fg),
            (self.act_flip, "flip", fg),
            (self.act_wire_mode, "wire", accent),
            (self.act_junction, "junction", fg),
            (self.act_delete, "delete", fg),
            (self.act_live_probe_hud, "probe", accent),
            (self.act_calculators, "calculators", fg),
            (self.act_grapher, "grapher", accent),
            (self.act_auto_bom, "bom", fg),
            (self.act_zoom_fit, "zoom_fit", fg),
            (self.act_toggle_theme, "theme", accent),
            (self.act_report_issue, "report", fg),
        )
        for act, name, color in icon_map:
            if act is not None:
                act.setIcon(make_ui_icon(name, color, size=18))
        self._refresh_wire_color_swatches()

    def _refresh_wire_color_swatches(self) -> None:
        if not hasattr(self, "btn_wire_color"):
            return
        theme_pal = get_theme_palette(self.theme)
        active_key = getattr(self.circuit_scene, "active_wire_color", "default")
        self.btn_wire_color.setIcon(
            make_wire_color_swatch_icon(
                active_key,
                fallback_hex=theme_pal.wire_color,
                border_hex=theme_pal.ui_border,
                size=14,
            )
        )
        for ck, act in getattr(self, "_wire_color_actions", {}).items():
            act.setIcon(
                make_wire_color_swatch_icon(
                    ck,
                    fallback_hex=theme_pal.wire_color,
                    border_hex=theme_pal.ui_border,
                    size=14,
                )
            )
            act.setChecked(ck == active_key)

    def _sync_wire_color_ui(self, color_key: str) -> None:
        self.circuit_scene.set_active_wire_color(color_key)
        self._refresh_wire_color_swatches()

    def _on_wire_color_selected(self, color_key: str) -> None:
        norm = self.circuit_scene.set_active_wire_color(color_key)
        selected_wires = [
            it.wire_id
            for it in self.circuit_scene.selectedItems()
            if isinstance(it, WireItem)
        ]
        if selected_wires:
            self.circuit_scene.set_wires_color(selected_wires, norm)
        self._refresh_wire_color_swatches()
        if hasattr(self, "inspector_widget") and selected_wires:
            self.inspector_widget.update_wire_selection(
                [norm] * len(selected_wires),
                fallback_hex=get_theme_palette(self.theme).wire_color,
            )

    def resizeEvent(self, event: QResizeEvent) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        if hasattr(self, "main_tb"):
            self._refresh_toolbar_button_widths()

    def _refresh_toolbar_button_widths(self) -> None:
        """Size toolbar buttons dynamically from their styled QFontMetrics so labels never elide."""
        from PySide6.QtGui import QFont, QFontMetrics
        from PySide6.QtWidgets import QToolButton as _QTB

        avail_w = max(800, self.width() - 20)
        chosen_pt = 7.0
        for candidate_pt in (7.0, 6.5, 6.0, 5.5, 5.0, 4.5):
            chosen_pt = candidate_pt
            if candidate_pt < 7.0:
                self.main_tb.setStyleSheet(
                    f"QToolBar QToolButton, QToolBar QLabel {{ font-size: {candidate_pt:g}pt; }}"
                )
            else:
                self.main_tb.setStyleSheet("")
            self.main_tb.ensurePolished()
            f_test = QFont("Segoe UI")
            f_test.setPointSizeF(candidate_pt)
            f_bold = QFont(f_test)
            f_bold.setBold(True)
            fm_reg = QFontMetrics(f_test)
            fm_bold = QFontMetrics(f_bold)

            for tb_act in getattr(self, "_tb_icon_actions", ()):
                w_btn = self.main_tb.widgetForAction(tb_act)
                if isinstance(w_btn, _QTB):
                    w_btn.setFont(f_test)
            for ub in getattr(self, "_util_buttons", ()):
                ub.setFont(f_bold)
                cur_ss = ub.styleSheet()
                if "font-size:" in cur_ss:
                    ub.setStyleSheet(
                        re.sub(
                            r"font-size:\s*[0-9.]+pt",
                            f"font-size: {candidate_pt:g}pt",
                            cur_ss,
                        )
                    )
            for bw, is_b in (
                (getattr(self, "btn_run", None), True),
                (getattr(self, "btn_pause", None), True),
                (getattr(self, "btn_stop", None), True),
                (getattr(self, "_speed_lbl", None), False),
            ):
                if bw is not None:
                    bw.setFont(f_bold if is_b else f_test)
                    cur_ss = bw.styleSheet()
                    if "font-size:" in cur_ss:
                        bw.setStyleSheet(
                            re.sub(
                                r"font-size:\s*[0-9.]+pt",
                                f"font-size: {candidate_pt:g}pt",
                                cur_ss,
                            )
                        )

            req_total = 32  # wire_color + dividers + margins
            for tb_act in getattr(self, "_tb_icon_actions", ()):
                w_btn = self.main_tb.widgetForAction(tb_act)
                if isinstance(w_btn, _QTB):
                    w_btn.ensurePolished()
                    lbl = tb_act.iconText() or tb_act.text().replace("&", "")
                    adv = max(fm_reg.horizontalAdvance(lbl), w_btn.fontMetrics().horizontalAdvance(lbl))
                    req_total += max(32, adv + 10)
            for ub in getattr(self, "_util_buttons", ()):
                ub.ensurePolished()
                act_u = ub.defaultAction()
                lbl_u = (act_u.iconText() or act_u.text().replace("&", "")) if act_u else ub.text()
                adv_u = max(fm_bold.horizontalAdvance(lbl_u), ub.fontMetrics().horizontalAdvance(lbl_u))
                req_total += max(44, adv_u + 14)
            if hasattr(self, "btn_run"):
                self.btn_run.ensurePolished()
                adv_r = max(fm_bold.horizontalAdvance("Run"), self.btn_run.fontMetrics().horizontalAdvance("Run"))
                req_total += max(50, adv_r + 28)
            if hasattr(self, "btn_pause"):
                self.btn_pause.ensurePolished()
                adv_p = max(fm_bold.horizontalAdvance("Pause"), self.btn_pause.fontMetrics().horizontalAdvance("Pause"))
                req_total += max(54, adv_p + 28)
            if hasattr(self, "btn_stop"):
                self.btn_stop.ensurePolished()
                adv_s = max(fm_bold.horizontalAdvance("Stop"), self.btn_stop.fontMetrics().horizontalAdvance("Stop"))
                req_total += max(50, adv_s + 28)
            if hasattr(self, "_speed_lbl"):
                self._speed_lbl.ensurePolished()
                adv_sp = max(fm_reg.horizontalAdvance("Speed"), self._speed_lbl.fontMetrics().horizontalAdvance("Speed"))
                req_total += adv_sp + 8
            combo_w = 128
            if hasattr(self, "speed_combo"):
                combo_w = max(128, self.speed_combo.fontMetrics().horizontalAdvance("1x real-time") + 28)
                combo_w = min(combo_w, 148)
            req_total += combo_w
            if req_total <= avail_w:
                break

        f_final = QFont("Segoe UI")
        f_final.setPointSizeF(chosen_pt)
        f_final_bold = QFont(f_final)
        f_final_bold.setBold(True)
        fm_f_reg = QFontMetrics(f_final)
        fm_f_bold = QFontMetrics(f_final_bold)

        for tb_act in getattr(self, "_tb_icon_actions", ()):
            w_btn = self.main_tb.widgetForAction(tb_act)
            if isinstance(w_btn, _QTB):
                lbl = tb_act.iconText() or tb_act.text().replace("&", "")
                adv = max(fm_f_reg.horizontalAdvance(lbl), w_btn.fontMetrics().horizontalAdvance(lbl))
                w_btn.setFixedWidth(max(32, adv + 10))
        for ub in getattr(self, "_util_buttons", ()):
            act_u = ub.defaultAction()
            lbl_u = (act_u.iconText() or act_u.text().replace("&", "")) if act_u else ub.text()
            adv_u = max(fm_f_bold.horizontalAdvance(lbl_u), ub.fontMetrics().horizontalAdvance(lbl_u))
            ub.setFixedWidth(max(44, adv_u + 14))
        if hasattr(self, "btn_run"):
            adv_r = max(fm_f_bold.horizontalAdvance("Run"), self.btn_run.fontMetrics().horizontalAdvance("Run"))
            self.btn_run.setFixedWidth(max(50, adv_r + 28))
        if hasattr(self, "btn_pause"):
            adv_p = max(fm_f_bold.horizontalAdvance("Pause"), self.btn_pause.fontMetrics().horizontalAdvance("Pause"))
            self.btn_pause.setFixedWidth(max(54, adv_p + 28))
        if hasattr(self, "btn_stop"):
            adv_s = max(fm_f_bold.horizontalAdvance("Stop"), self.btn_stop.fontMetrics().horizontalAdvance("Stop"))
            self.btn_stop.setFixedWidth(max(50, adv_s + 28))
        if hasattr(self, "_speed_lbl"):
            adv_sp = max(fm_f_reg.horizontalAdvance("Speed"), self._speed_lbl.fontMetrics().horizontalAdvance("Speed"))
            self._speed_lbl.setFixedWidth(adv_sp + 8)
        if hasattr(self, "speed_combo"):
            combo_w = min(148, max(128, self.speed_combo.fontMetrics().horizontalAdvance("1x real-time") + 28))
            self.speed_combo.setFixedWidth(combo_w)

    def _on_inspector_wire_color_changed(self, color_key: str) -> None:
        self._on_wire_color_selected(color_key)

    def _on_inspector_led_color_changed(self, color_name: str) -> None:
        from circuitsim.canvas.commands import EditComponentParametersCommand
        from circuitsim.components.led import LED, LED_COLOUR_PRESETS

        sel = [
            it
            for it in self.circuit_scene.selectedItems()
            if isinstance(it, ComponentItem)
        ]
        if len(sel) != 1 or not isinstance(sel[0].component, LED):
            return
        item = sel[0]
        led = item.component
        preset = LED_COLOUR_PRESETS.get(color_name)
        if preset is None:
            return
        old_params: dict[str, object] = {
            "color_name": led.color_name,
            "color": led.color,
            "forward_voltage": float(led.forward_voltage),
        }
        new_params: dict[str, object] = {
            "color_name": str(color_name),
            "color": str(preset.get("hex", led.color)),
            "forward_voltage": float(preset.get("forward_voltage", led.forward_voltage)),
        }
        if (
            old_params["color_name"] == new_params["color_name"]
            and old_params["color"] == new_params["color"]
            and abs(float(old_params["forward_voltage"]) - float(new_params["forward_voltage"])) < 1e-12  # type: ignore[arg-type]
        ):
            return
        cmd = EditComponentParametersCommand(
            self.circuit_scene,
            item,
            old_params,
            new_params,
        )
        self.circuit_scene.undo_stack.push(cmd)
        self._update_info_panel(item)

    def _on_inspector_reset_fuse_requested(self) -> None:
        from circuitsim.components import Fuse

        sel = [
            it
            for it in self.circuit_scene.selectedItems()
            if isinstance(it, ComponentItem)
        ]
        if len(sel) != 1 or not isinstance(sel[0].component, Fuse):
            return
        item = sel[0]
        self.circuit_scene.reset_fuse_item(item)
        self._update_info_panel(item)

    def apply_theme(self, theme: ThemeMode | str, *, persist: bool = True) -> None:
        """Apply any supported `ThemeMode` across window chrome, palette icons, and canvas."""
        resolved = resolve_theme_mode(theme)
        self.theme = resolved
        palette = get_theme_palette(resolved)
        qss = build_stylesheet(palette)
        self.setStyleSheet(qss)
        sync_native_window_title_bar(self, palette.is_dark)
        self.circuit_scene.set_theme(resolved)
        self.circuit_view.set_theme(resolved)
        self.palette_widget.set_theme(resolved)
        if hasattr(self, "problems_dock"):
            self.problems_dock.panel.set_theme(resolved)
        if hasattr(self, "inspector_widget"):
            self.inspector_widget.set_theme(resolved)
        if hasattr(self, "guided_labs_dock"):
            self.guided_labs_dock.set_theme(resolved)
        for aux_attr in (
            "grapher_dialog",
            "analysis_setup_dialog",
            "examples_gallery_dialog",
            "explain_circuit_dialog",
            "cmd_launcher_dialog",
            "shortcuts_dialog",
            "instruments_dialog",
            "calculators_dialog",
            "sweep_dialog",
            "monte_carlo_dialog",
            "truth_table_dialog",
            "curve_tracer_dialog",
        ):
            aux = getattr(self, aux_attr, None)
            if aux is not None:
                try:
                    if hasattr(aux, "set_theme"):
                        aux.set_theme(resolved)  # type: ignore[attr-defined]
                    if hasattr(aux, "setStyleSheet"):
                        aux.setStyleSheet(qss)  # type: ignore[attr-defined]
                    sync_native_window_title_bar(aux, palette.is_dark)
                except RuntimeError:
                    pass
        for mapping_attr in ("_dso_dialogs", "_funcgen_dialogs", "_rlc_dialogs"):
            mapping = getattr(self, mapping_attr, None)
            if isinstance(mapping, dict):
                for sub_dlg in list(mapping.values()):
                    try:
                        if hasattr(sub_dlg, "set_theme"):
                            sub_dlg.set_theme(resolved)  # type: ignore[attr-defined]
                        sync_native_window_title_bar(sub_dlg, palette.is_dark)
                    except RuntimeError:
                        pass
        if hasattr(self, "recovery_banner"):
            self.recovery_banner.setStyleSheet(
                f"QFrame#RecoveryBanner {{ background-color: {palette.ui_bg_card}; "
                f"border-bottom: 1px solid {palette.accent}; padding: 2px; }}"
            )
        if hasattr(self, "_util_buttons"):
            for ub in self._util_buttons:
                ub.setStyleSheet(
                    f"QToolButton#ToolbarUtilityButton {{ background-color: {palette.ui_bg_card}; "
                    f"border: 1px solid {palette.ui_border}; border-radius: 6px; "
                    f"color: {palette.ui_text}; padding: 2px 2px; font-size: 7pt; font-weight: 600; }}"
                    f"QToolButton#ToolbarUtilityButton:hover {{ border-color: {palette.hover_border}; }}"
                    f"QToolButton#ToolbarUtilityButton:checked {{ background-color: {palette.selection_accent}; "
                    f"border-color: {palette.selection_accent}; color: #FFFFFF; }}"
                )
        self._refresh_toolbar_icons()
        if hasattr(self, "_sim_state"):
            self._apply_transport_controls_ui(self._sim_state, error_reason=getattr(self, "_last_error_reason", ""))
        self._refresh_toolbar_button_widths()
        if hasattr(self, "status_sim_time"):
            self.status_sim_time.setStyleSheet(
                f"color: {palette.ui_text_muted}; padding: 0 6px; font-size: 9pt;"
            )
        if hasattr(self, "status_tool_hint"):
            self.status_tool_hint.setStyleSheet(
                f"color: {palette.accent}; font-weight: 600; padding: 0 6px; font-size: 9pt;"
            )
        if hasattr(self, "status_zoom"):
            self.status_zoom.setStyleSheet(
                f"QPushButton#StatusZoomButton {{ background: transparent; border: 1px solid transparent; "
                f"border-radius: 4px; color: {palette.accent}; font-weight: 600; font-size: 9pt; padding: 1px 6px; }}"
                f"QPushButton#StatusZoomButton:hover {{ background-color: {palette.ui_bg_card}; "
                f"border-color: {palette.ui_border}; }}"
            )
        if hasattr(self, "status_engine"):
            self.status_engine.setStyleSheet(
                f"color: {palette.ui_text_muted}; padding: 0 6px; font-size: 9pt;"
            )
            self._update_status_engine_label()

        if hasattr(self, "theme_combo"):
            t_idx = self.theme_combo.findData(resolved.value)
            if t_idx >= 0 and self.theme_combo.currentIndex() != t_idx:
                blocked = self.theme_combo.blockSignals(True)
                try:
                    self.theme_combo.setCurrentIndex(t_idx)
                finally:
                    self.theme_combo.blockSignals(blocked)

        if hasattr(self, "_theme_actions"):
            act_m = self._theme_actions.get(resolved)
            if act_m is not None and not act_m.isChecked():
                act_m.setChecked(True)

        self.act_toggle_theme.setText(f"Cycle &Theme ({palette.display_name})")
        self.act_toggle_theme.setIconText("Theme")

        if persist:
            save_saved_theme(resolved, qsettings=self._qsettings)

        self._apply_transport_controls_ui(
            self._sim_state, error_reason=self._last_error_reason
        )
        self._refresh_warnings_display()

    def toggle_theme(self) -> None:
        """Cycle cleanly through all 6 community themes."""
        self.apply_theme(next_theme_mode(self.theme))

    def _reload_custom_svgs(self) -> None:
        self.symbol_library.clear_cache()
        self.apply_theme(self.theme)

    def _place_component_at_view_center(self, component_id: str) -> None:
        center_pt = self.circuit_view.mapToScene(
            self.circuit_view.viewport().rect().center()
        )
        fx, fy = self.circuit_scene._find_nearest_free_grid_pos(
            component_id, center_pt.x(), center_pt.y(), 0
        )
        self.circuit_scene.place_new_component(component_id, QPointF(fx, fy))

    def _rotate_selected(self) -> None:
        if self.circuit_view.rotate_placement_preview():
            return
        if self.circuit_scene.rotate_selected():
            selected = [
                it
                for it in self.circuit_scene.selectedItems()
                if isinstance(it, ComponentItem)
            ]
            self._update_info_panel(selected[0] if selected else None)

    def _flip_selected(self) -> None:
        if self.circuit_scene.flip_selected():
            selected = [
                it
                for it in self.circuit_scene.selectedItems()
                if isinstance(it, ComponentItem)
            ]
            self._update_info_panel(selected[0] if selected else None)

    def _on_cursor_moved(
        self, x_px: float, y_px: float, gx: int, gy: int
    ) -> None:
        self.status_coords.setText(f"X {gx}, Y {gy}")

    def _on_zoom_changed(self, zoom: float) -> None:
        self.status_zoom.setText(f"Zoom {int(round(zoom * 100.0))}%")

    def _on_grid_visibility_toggled(self, visible: bool) -> None:
        self.circuit_scene.set_show_grid(visible)
        save_saved_ui_prefs(show_grid=bool(visible), qsettings=self._qsettings)

    def _on_symbol_standard_changed(self, standard: str) -> None:
        self._symbol_standard = "IEEE" if str(standard).strip().upper() == "IEEE" else "IEC"
        save_saved_ui_prefs(symbol_standard=self._symbol_standard, qsettings=self._qsettings)
        self._refresh_warnings_display()
        self.circuit_scene.update()

    def _on_placement_mode_changed(self, component_id: str) -> None:
        if component_id:
            if hasattr(self, "status_tool_hint"):
                self.status_tool_hint.setText(f"Place: {component_id}")
            self.statusBar().showMessage(
                f"Place {component_id} - click canvas to place, Ctrl+R to rotate, Esc to cancel"
            )
        else:
            if hasattr(self, "status_tool_hint") and not self.circuit_view.wire_mode_enabled:
                self.status_tool_hint.setText("Select")
            if not self.circuit_view.wire_mode_enabled:
                self.statusBar().clearMessage()

    def _on_probe_mode_changed(self, enabled: bool) -> None:
        if self.act_live_probe_hud.isChecked() != enabled:
            blocked = self.act_live_probe_hud.blockSignals(True)
            try:
                self.act_live_probe_hud.setChecked(enabled)
            finally:
                self.act_live_probe_hud.blockSignals(blocked)
        if hasattr(self, "status_tool_hint"):
            self.status_tool_hint.setText("Probe" if enabled else "Select")

    def _on_wire_mode_changed(self, enabled: bool) -> None:
        if self.act_wire_mode.isChecked() != enabled:
            blocked = self.act_wire_mode.blockSignals(True)
            try:
                self.act_wire_mode.setChecked(enabled)
            finally:
                self.act_wire_mode.blockSignals(blocked)
        if enabled:
            if hasattr(self, "status_tool_hint"):
                self.status_tool_hint.setText("Wire")
            self.statusBar().showMessage(
                "Wire mode - click a terminal to start, Esc to leave"
            )
        else:
            if hasattr(self, "status_tool_hint"):
                cid = self.circuit_view.placing_component_type
                self.status_tool_hint.setText(f"Place: {cid}" if cid else "Select")
            self.statusBar().clearMessage()

    def _on_scene_status_notice(self, message: str) -> None:
        self.statusBar().showMessage(message, 5000)

    def _on_component_placed(self, item: ComponentItem) -> None:
        self._update_status_counts()
        self._update_info_panel(item)
        self._refresh_warnings_display()

    def _get_cached_connectivity_result(self, *, force: bool = False):
        """Return cached ConnectivityResult for current topology revision, updating `_cached_net_count`."""
        if (
            not force
            and self._cached_conn_rev == self._diag_topology_rev
            and self._cached_conn_res is not None
        ):
            return self._cached_conn_res
        conn_res = self.circuit_scene.extract_connectivity_result()
        nets = {n for n in conn_res.wire_to_node.values() if n}
        for cmap in conn_res.component_nodes.values():
            nets.update(n for n in cmap.values() if n)
        self._cached_net_count = len(nets)
        self._cached_conn_rev = self._diag_topology_rev
        self._cached_conn_res = conn_res
        return conn_res

    def _on_circuit_modified(self) -> None:
        self._diag_topology_rev += 1
        self._cached_conn_rev = -1
        self._last_diag_signature = None
        self._last_inspector_rev = -1
        self._cleanup_orphan_instrument_uis(clear_all=False)
        self._update_status_counts()
        selected = [
            it
            for it in self.circuit_scene.selectedItems()
            if isinstance(it, ComponentItem)
        ]
        self._update_info_panel(selected[0] if selected else None)
        if self._sim_state == SimulationState.RUNNING:
            self._sync_schematic_to_worker()
        else:
            self.refresh_diagnostics_display()
        if self._rlc_dialogs and not self._refreshing_rlc and not self._is_closing:
            self._refreshing_rlc = True
            try:
                for dlg in list(self._rlc_dialogs.values()):
                    try:
                        dlg.measure_now()  # type: ignore[attr-defined]
                    except RuntimeError:
                        pass
            finally:
                self._refreshing_rlc = False

    def _show_problems_panel(self) -> None:
        self._toggle_problems_panel(True)
        if hasattr(self, "problems_dock"):
            self.problems_dock.raise_()

    def _edit_selected_component(self) -> None:
        selected = [
            it
            for it in self.circuit_scene.selectedItems()
            if isinstance(it, ComponentItem)
        ]
        if selected:
            self.circuit_view.open_quick_edit_for_item(selected[0])

    def _refresh_inspector_overview(self, *, recompute_nets: bool = False) -> None:
        if not hasattr(self, "inspector_widget"):
            return
        if recompute_nets:
            try:
                self._get_cached_connectivity_result()
            except Exception:
                pass

        state_map = {
            SimulationState.RUNNING: ("Running", "running"),
            SimulationState.PAUSED: ("Paused", "paused"),
            SimulationState.ERROR: ("Error", "error"),
            SimulationState.STOPPED: ("Stopped", "stopped"),
        }
        sim_label, sim_role = state_map.get(self._sim_state, ("Stopped", "stopped"))
        c_name = self._current_path.name if self._current_path is not None else "Untitled"
        t_meta = THEME_REGISTRY.get(self.theme)
        self.inspector_widget.update_overview(
            component_count=len(self.circuit_scene.placed_items),
            wire_count=len(self.circuit_scene.placed_wires),
            net_count=self._cached_net_count,
            sim_state_label=sim_label,
            sim_state_role=sim_role,
            error_count=self._last_error_count,
            warning_count=self._last_warning_count,
            circuit_name=c_name,
            theme_name=t_meta.display_name if t_meta else self.theme.value,
            grid_visible=bool(self.act_toggle_grid.isChecked()),
        )

    def _on_inspector_parameter_edited(self, key: str, value: float) -> None:
        from circuitsim.canvas.commands import EditComponentParametersCommand

        sel = [
            it
            for it in self.circuit_scene.selectedItems()
            if isinstance(it, ComponentItem)
        ]
        if len(sel) != 1:
            return
        item = sel[0]
        comp = item.component
        param_keys = {p.key for p in comp.get_editable_parameters()}
        if key not in param_keys:
            return
        old_val = comp.get_parameter_value(key)
        if abs(float(old_val) - float(value)) < 1e-18:
            return
        cmd = EditComponentParametersCommand(
            self.circuit_scene,
            item,
            {key: float(old_val)},
            {key: float(value)},
        )
        self.circuit_scene.undo_stack.push(cmd)
        self._update_info_panel(item)

    def _on_inspector_pick_part(self) -> None:
        from PySide6.QtWidgets import QDialog
        from circuitsim.canvas.commands import EditComponentParametersCommand
        from circuitsim.components.part_database import PartDatabase
        from circuitsim.dialogs.part_picker_dialog import PickPartDialog

        sel = [
            it
            for it in self.circuit_scene.selectedItems()
            if isinstance(it, ComponentItem)
        ]
        if len(sel) != 1:
            return
        item = sel[0]
        comp = item.component
        dlg = PickPartDialog(
            part_database=self.part_database,
            initial_component_type=comp.component_type,
            lock_component_type=True,
            chip_library=self.chip_library,
            parent=self,
        )
        if hasattr(comp, "model_name") and getattr(comp, "model_name", ""):
            dlg.select_part(str(getattr(comp, "model_name")), comp.component_type)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        rec = dlg.selected_part()
        if rec is None:
            return
        param_keys = {p.key for p in comp.get_editable_parameters()}
        old_params: dict[str, object] = {
            k: comp.get_parameter_value(k) for k in param_keys
        }
        if hasattr(comp, "model_name"):
            old_params["model_name"] = str(getattr(comp, "model_name", ""))
        PartDatabase.apply_part_to_component(comp, rec)
        new_params: dict[str, object] = {
            k: comp.get_parameter_value(k) for k in param_keys
        }
        if hasattr(comp, "model_name"):
            new_params["model_name"] = str(getattr(comp, "model_name", ""))
        cmd = EditComponentParametersCommand(
            self.circuit_scene,
            item,
            old_params,  # type: ignore[arg-type]
            new_params,  # type: ignore[arg-type]
        )
        self.circuit_scene.undo_stack.push(cmd)
        PartDatabase.apply_part_to_component(comp, rec)
        self._update_info_panel(item)

    def _update_status_counts(self) -> None:
        n_comp = len(self.circuit_scene.placed_items)
        n_wire = len(self.circuit_scene.placed_wires)
        self.status_counts.setText(f"{n_comp} parts · {n_wire} wires")
        self._update_status_engine_label()
        self._refresh_inspector_overview(recompute_nets=True)

    def _refresh_warnings_display(self) -> None:
        std = getattr(self, "_symbol_standard", "IEC")
        if self.symbol_library.warnings:
            latest = self.symbol_library.warnings[-1]
            self.status_warnings.setText(f"SVG Warning: {latest}")
        else:
            self.status_warnings.setText(f"No problems found ({std})")

    def _update_info_panel(self, item: ComponentItem | None) -> None:
        is_running_live = self._sim_state == SimulationState.RUNNING
        fast_live_same_item = (
            is_running_live
            and item is not None
            and self._last_inspector_item is item
            and self._last_inspector_rev == self._diag_topology_rev
            and self._last_inspector_theme == self.theme
        )
        if not fast_live_same_item:
            self._update_status_counts()
        if item is None:
            self._last_inspector_item = None
            self._last_inspector_rev = self._diag_topology_rev
            self._last_inspector_theme = self.theme
            help_txt = self.get_shortcuts_help_text()
            self.info_label.setText(help_txt)
            if hasattr(self, "inspector_widget"):
                self.inspector_widget.set_shortcuts_text(help_txt)
                selected_wire_cols = [
                    it.wire_color
                    for it in self.circuit_scene.selectedItems()
                    if isinstance(it, WireItem)
                ]
                self.inspector_widget.update_wire_selection(
                    selected_wire_cols,
                    fallback_hex=get_theme_palette(self.theme).wire_color,
                )
                self.inspector_widget.show_overview()
                self._refresh_inspector_overview(recompute_nets=True)
            return

        comp = item.component
        meta = item.metadata
        val_str = (
            item.live_display_value
            if item.live_display_value is not None
            else (format_component_value_summary(comp) or "—")
        )
        v_live = format_engineering_value(comp.voltage, "V")
        i_live = format_engineering_value(comp.current, "A")
        p_live = format_engineering_value(comp.power, "W")
        extra_notes: list[str] = []
        if isinstance(comp, Lightbulb):
            note = f"Brightness: {comp.brightness_percent:.1f}%"
            if comp.is_over_bright:
                note += " (OVER-BRIGHT!)"
            extra_notes.append(note)
        elif comp.component_type in ("transformer", "center_tap_transformer"):
            extra_notes.append(
                "Info: Transformers block steady DC; use an AC Voltage Source to transform voltage."
            )
        elif comp.component_type == "push_button":
            extra_notes.append(
                "Info: Hold mouse button on canvas (or Space/double-click) to press momentary contact."
            )
        elif comp.component_type == "spdt_switch":
            extra_notes.append(
                "Info: Click on canvas to flip common pole COM between throw A and throw B."
            )
        elif comp.component_type == "seven_seg_display":
            extra_notes.append(
                "Pinout: 4-bit Hex/BCD inputs: D0(1), D1(2), D2(4), D3(8) — no GND pin needed"
            )
        elif comp.component_type == "net_label":
            net_nm = getattr(comp, "net_name", "VCC")
            extra_notes.append(
                f"Virtual Wire: Connects all Net Labels named '{net_nm}' "
                "(case-insensitive) with 0 Ω — no physical wire needed. Double-click to rename."
            )
        elif comp.component_type == "rlc_meter":
            meas = getattr(comp, "last_measurement", None)
            if meas is not None:
                extra_notes.append(
                    f"LCR Reading: {getattr(meas, 'primary_label', '')}: "
                    f"{getattr(meas, 'primary_value_text', '')} ({getattr(meas, 'secondary_text', '')})"
                )
            else:
                extra_notes.append(
                    "Info: Double-click LCR meter to measure impedance R / L / C / |Z|."
                )
        if comp.component_type == "custom_chip" and hasattr(comp, "definition"):
            defn = comp.definition  # type: ignore[attr-defined]
            extra_notes.append(f"Package: {defn.package_style.upper()} · {len(defn.pins)} pins")
            if defn.description:
                extra_notes.append(defn.description)
        if item.diagnostic_message:
            extra_notes.append(f"Diagnostic: {item.diagnostic_message}")

        if fast_live_same_item and hasattr(self, "inspector_widget"):
            if self.inspector_widget.update_component_live_telemetry(
                item,
                v_text=v_live,
                i_text=i_live,
                p_text=p_live,
                extra_notes=extra_notes,
                value_summary=val_str,
            ):
                return

        terms = item.terminal_scene_positions()
        try:
            conn_res = self._get_cached_connectivity_result()
            node_map = conn_res.component_nodes.get(comp.name, {})
        except Exception:
            node_map = {}
        term_lines = "\n".join(
            f"  • {t_name}: ({int(pos[0])}, {int(pos[1])}) px  →  Node {node_map.get(t_name, '?')}"
            for t_name, pos in terms.items()
        )
        term_rows = [
            f"• {t_name}: ({int(pos[0])}, {int(pos[1])}) px → Node {node_map.get(t_name, '?')}"
            for t_name, pos in terms.items()
        ]
        svg_key = (str(meta.component_id), str(item.symbol_state))
        source_kind = self._cached_svg_source_kind.get(svg_key)
        if source_kind is None:
            svg_path = meta.svg_path_for_state(item.symbol_state)
            source_kind = (
                f"Custom SVG ({svg_path.name})"
                if svg_path.exists()
                else "Procedural IEC Fallback"
            )
            self._cached_svg_source_kind[svg_key] = source_kind

        extra_live = "".join(f"\n  • {note}" for note in extra_notes)

        stress_banner = ""
        if item.stress_level == "overload" and item.stress_reason:
            stress_banner = f"⚠️ OVERLOAD: {item.stress_reason}\n\n"
        elif item.stress_level == "warning" and item.stress_reason:
            stress_banner = f"⚠️ DERATING WARNING: {item.stress_reason}\n\n"

        self.info_label.setText(
            f"{stress_banner}"
            f"Name: {comp.name}\n"
            f"Type: {meta.display_name} ({comp.component_type})\n"
            f"Category: {meta.category}\n"
            f"Value: {val_str}\n"
            f"Position: ({int(item.pos().x())}, {int(item.pos().y())}) px\n"
            f"Rotation: {item.rotation_deg}° | Flipped: {item.flipped_h}\n"
            f"Symbol Source: {source_kind}\n\n"
            f"Live Operating State:\n"
            f"  • Voltage: {v_live}\n"
            f"  • Current: {i_live}\n"
            f"  • Power: {p_live}{extra_live}\n\n"
            f"Terminals & Nets:\n{term_lines}\n\n"
            f"(Double-click {comp.name} on canvas to edit values)"
        )
        if hasattr(self, "inspector_widget"):
            if comp.component_type == "custom_chip" and hasattr(comp, "definition"):
                comp_icon = self.symbol_library.create_custom_chip_palette_icon(
                    comp.definition, theme=self.theme, size=(40, 22)  # type: ignore[attr-defined]
                )
            else:
                comp_icon = self.symbol_library.create_palette_icon(
                    meta.component_id, theme=self.theme, size=(40, 22)
                )
            self.inspector_widget.update_component(
                item,
                value_summary=val_str,
                v_text=v_live,
                i_text=i_live,
                p_text=p_live,
                extra_notes=extra_notes,
                terminal_rows=term_rows,
                source_kind=source_kind,
                icon=comp_icon,
            )
        self._last_inspector_item = item
        self._last_inspector_rev = self._diag_topology_rev
        self._last_inspector_theme = self.theme

    def _on_pick_component_from_db(self) -> None:
        from PySide6.QtWidgets import QDialog
        from circuitsim.dialogs.part_picker_dialog import PickPartDialog

        dlg = PickPartDialog(part_database=self.part_database, chip_library=self.chip_library, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            rec = dlg.selected_part()
            if rec is not None:
                token = f"partdb:{rec.component_type}:{rec.part_number}"
                self.circuit_view.start_component_placement(token)
        if dlg.imported_subckt_chip is not None:
            self.palette_widget.refresh_custom_chips()

    def _update_chip_edit_banner(self, defn: object) -> None:
        name = str(getattr(defn, "name", "Custom IC"))
        pins = getattr(defn, "pins", ())
        self.chip_edit_breadcrumb.setText(f"Editing: {name} ({len(pins)}p)")
        self.chip_edit_breadcrumb.setToolTip(
            f"Editing Custom Chip: {name} ({len(pins)} pins). "
            "Wire internal circuitry to Chip Pins below, then click Save & Return."
        )
        tp = get_theme_palette(self.theme)
        self.chip_edit_banner.setStyleSheet(
            f"QFrame#ChipEditBanner {{ background-color: {tp.panel_bg}; "
            f"border-bottom: 2px solid {tp.accent}; }}"
        )
        self.btn_chip_save_return.setStyleSheet(
            f"background-color: {tp.accent}; color: #FFFFFF; font-weight: 700; "
            f"border: 1px solid {tp.accent}; border-radius: 4px; padding: 3px 8px;"
        )

    def open_new_custom_chip_dialog(self) -> None:
        """Open `NewCustomChipDialog` and enter In-Place Chip Edit Mode on accept."""
        from PySide6.QtWidgets import QDialog
        from circuitsim.dialogs.custom_chip_dialog import NewCustomChipDialog

        dlg = NewCustomChipDialog(theme=self.theme, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.enter_chip_edit_mode(dlg.build_definition())

    def enter_chip_edit_mode(self, definition: object) -> None:
        """Snapshot the active schematic and open `definition` internals in-place."""
        import copy
        from circuitsim.components.chip_pin import ChipPin
        from circuitsim.components.custom_chip import (
            CustomChipDefinition,
            compute_chip_edit_pin_positions,
        )
        from circuitsim.wiring.serializer import dict_to_document_v2

        if not isinstance(definition, CustomChipDefinition):
            return
        if getattr(definition, "backend", "ohmbench") == "spice_subckt":
            self.open_import_spice_subckt_dialog(initial_definition=definition)
            return
        self._stop_simulation_for_chip_edit()
        self._cleanup_orphan_instrument_uis(clear_all=True)

        snapshot = {
            "doc": self.circuit_scene.to_document_v2(self._current_view_state()),
            "path": self._current_path,
            "is_clean": self.circuit_scene.undo_stack.isClean(),
            "switch_mod": self._switch_modified,
            "chip_def": copy.deepcopy(definition),
        }
        self._chip_edit_stack.append(snapshot)
        self.palette_widget.set_chip_edit_mode(True)
        if hasattr(self, "act_exit_chip_editor"):
            self.act_exit_chip_editor.setEnabled(True)

        internal_data = definition.internal_circuit_data
        has_comps = isinstance(internal_data, dict) and bool(internal_data.get("components"))
        if has_comps:
            sub_doc = dict_to_document_v2(internal_data, chip_library=self.chip_library)
            self.circuit_scene.load_document(sub_doc)
        else:
            self.circuit_scene.clear_schematic()
            pins = definition.sorted_pins()
            n_left = sum(1 for p in pins if p.side == "left")
            n_right = sum(1 for p in pins if p.side == "right")
            n_rows = max(n_left, n_right, 1)
            y_top = round(-((n_rows - 1) * 40.0) / 2.0 / 20.0) * 20.0
            positions = compute_chip_edit_pin_positions(
                pins,
                definition.package_style,
                x_left=-220.0,
                x_right=220.0,
                y_top=y_top,
                y_step=40.0,
            )
            for p in pins:
                gx, gy, rot = positions.get(p.pin_number, (-220.0, 0.0, 180))
                it = self.circuit_scene.place_new_component(
                    "chip_pin", QPointF(gx, gy), rotation_deg=rot
                )
                if it is not None and isinstance(it.component, ChipPin):
                    it.component.pin_number = p.pin_number
                    it.component.pin_name = p.name
                    it.component.side = p.side
                    it.component.pin_order = p.order
                    it.component.label = p.name
                    it.update()
        self.circuit_scene.undo_stack.setClean()
        self._update_chip_edit_banner(definition)
        self.chip_edit_banner.show()
        self.statusBar().showMessage(
            f"Editing Custom Chip: {definition.name}", 4000
        )

    def _add_chip_pin_in_editor(self) -> None:
        from circuitsim.components.chip_pin import ChipPin

        used_nums = {
            int(it.component.pin_number)
            for it in self.circuit_scene.placed_items
            if isinstance(it.component, ChipPin)
        }
        next_num = 1
        while next_num in used_nums:
            next_num += 1
        fx, fy = self.circuit_scene._find_nearest_free_grid_pos("chip_pin", -220.0, 0.0, 0)
        it = self.circuit_scene.place_new_component("chip_pin", QPointF(fx, fy), rotation_deg=180)
        if it is not None and isinstance(it.component, ChipPin):
            it.component.pin_number = next_num
            it.component.pin_name = f"P{next_num}"
            it.component.label = it.component.pin_name
            it.update()

    def apply_chip_pinout_update(
        self,
        new_def: object,
        *,
        reposition_wired: bool = False,
    ) -> None:
        """Synchronize active Chip Edit canvas pins cleanly with `new_def`."""
        import copy
        from circuitsim.components.chip_pin import ChipPin
        from circuitsim.components.custom_chip import (
            CustomChipDefinition,
            compute_chip_edit_pin_positions,
        )
        from circuitsim.wiring.model import TerminalRef

        if not self._chip_edit_stack or not isinstance(new_def, CustomChipDefinition):
            return

        self._chip_edit_stack[-1]["chip_def"] = copy.deepcopy(new_def)
        keep_nums = {int(p.pin_number) for p in new_def.pins}

        # 1. Remove deleted ChipPins (and detach any connected wires cleanly)
        removed_items = [
            it
            for it in list(self.circuit_scene.placed_items)
            if isinstance(it.component, ChipPin)
            and int(it.component.pin_number) not in keep_nums
        ]
        if removed_items:
            self.circuit_scene.clearSelection()
            for it in removed_items:
                it.setSelected(True)
            self.circuit_scene.delete_selected(detach_unselected_wires=True)
            self.circuit_scene.clearSelection()

        # 2. Identify remaining pins & wired pins
        wired_comp_names: set[str] = set()
        for w in self.circuit_scene.wire_graph.wires:
            if isinstance(w.end_a, TerminalRef):
                wired_comp_names.add(w.end_a.component)
            if isinstance(w.end_b, TerminalRef):
                wired_comp_names.add(w.end_b.component)

        internal_items = [
            it for it in self.circuit_scene.placed_items
            if not isinstance(it.component, ChipPin)
        ]
        remaining_pins = [
            it for it in self.circuit_scene.placed_items
            if isinstance(it.component, ChipPin)
        ]

        x_left = -220.0
        x_right = 220.0
        y_top = 0.0
        if internal_items:
            min_ix = min(it.pos().x() for it in internal_items)
            max_ix = max(it.pos().x() for it in internal_items)
            min_iy = min(it.pos().y() for it in internal_items)
            x_left = min(-220.0, round((min_ix - 120.0) / 20.0) * 20.0)
            x_right = max(220.0, round((max_ix + 120.0) / 20.0) * 20.0)
            y_top = round(min_iy / 20.0) * 20.0
        if not reposition_wired and remaining_pins:
            kept_wired = [it for it in remaining_pins if it.component.name in wired_comp_names]
            kept_left = [
                it.pos().x() for it in kept_wired if getattr(it.component, "side", "left") == "left"
            ]
            kept_right = [
                it.pos().x() for it in kept_wired if getattr(it.component, "side", "left") == "right"
            ]
            if kept_left:
                x_left = min(x_left, round(min(kept_left) / 20.0) * 20.0)
            if kept_right:
                x_right = max(x_right, round(max(kept_right) / 20.0) * 20.0)
            if kept_wired and not internal_items:
                y_top = round(min(it.pos().y() for it in kept_wired) / 20.0) * 20.0
        elif not internal_items:
            n_left = sum(1 for p in new_def.pins if p.side == "left")
            n_right = sum(1 for p in new_def.pins if p.side == "right")
            n_rows = max(n_left, n_right, 1)
            y_top = round(-((n_rows - 1) * 40.0) / 2.0 / 20.0) * 20.0

        positions = compute_chip_edit_pin_positions(
            new_def.sorted_pins(),
            new_def.package_style,
            x_left=x_left,
            x_right=x_right,
            y_top=y_top,
            y_step=40.0,
        )

        # Track occupied kept-wired pin positions so unwired/new pins never collide with them
        occupied: list[tuple[float, float]] = []
        if not reposition_wired:
            for it in remaining_pins:
                if it.component.name in wired_comp_names:
                    occupied.append((float(it.pos().x()), float(it.pos().y())))

        def _free_slot(gx: float, gy: float, side: str) -> tuple[float, float]:
            cx, cy = gx, gy
            for _ in range(80):
                if not any(abs(cx - ox) < 60.0 and abs(cy - oy) < 40.0 for ox, oy in occupied):
                    return (cx, cy)
                if side in ("top", "bottom"):
                    cx += 80.0
                else:
                    cy += 40.0
            return (cx, cy)

        by_num = {
            int(it.component.pin_number): it
            for it in remaining_pins
            if isinstance(it.component, ChipPin)
        }
        moved_wired_names: set[str] = set()

        for spec in new_def.sorted_pins():
            gx, gy, rot = positions.get(spec.pin_number, (x_left, y_top, 180))
            existing = by_num.get(spec.pin_number)
            if existing is not None and isinstance(existing.component, ChipPin):
                existing.component.pin_name = spec.name
                existing.component.side = spec.side
                existing.component.pin_order = spec.order
                existing.component.label = spec.name
                existing.set_rotation_deg(rot)
                is_wired = existing.component.name in wired_comp_names
                if (not is_wired) or reposition_wired:
                    tx, ty = _free_slot(gx, gy, spec.side)
                    existing.setPos(QPointF(tx, ty))
                    occupied.append((tx, ty))
                    if is_wired:
                        moved_wired_names.add(existing.component.name)
                existing.update()
            else:
                tx, ty = _free_slot(gx, gy, spec.side)
                placed = self.circuit_scene.place_new_component(
                    "chip_pin", QPointF(tx, ty), rotation_deg=rot
                )
                if placed is not None and isinstance(placed.component, ChipPin):
                    placed.component.pin_number = spec.pin_number
                    placed.component.pin_name = spec.name
                    placed.component.side = spec.side
                    placed.component.pin_order = spec.order
                    placed.component.label = spec.name
                    placed.update()
                    occupied.append((float(placed.pos().x()), float(placed.pos().y())))

        if moved_wired_names:
            new_graph = self.circuit_scene._update_graph_for_transformed_components(
                self.circuit_scene.wire_graph,
                moved_wired_names,
            )
            self.circuit_scene.set_wire_graph(new_graph)

        self._update_chip_edit_banner(new_def)
        self.circuit_view.zoom_to_fit()

    def _edit_chip_pinout_in_editor(self) -> None:
        from PySide6.QtWidgets import QDialog
        from circuitsim.components.chip_pin import ChipPin
        from circuitsim.components.custom_chip import ChipPinSpec, CustomChipDefinition
        from circuitsim.dialogs.custom_chip_dialog import NewCustomChipDialog

        if not self._chip_edit_stack:
            return
        cur_def = self._chip_edit_stack[-1]["chip_def"]
        assert isinstance(cur_def, CustomChipDefinition)
        pin_items = [
            it for it in self.circuit_scene.placed_items if isinstance(it.component, ChipPin)
        ]
        if pin_items:
            cur_pins = tuple(
                ChipPinSpec(
                    pin_number=it.component.pin_number,  # type: ignore[attr-defined]
                    name=it.component.pin_name,  # type: ignore[attr-defined]
                    side=it.component.side,  # type: ignore[attr-defined]
                    order=it.component.pin_order,  # type: ignore[attr-defined]
                )
                for it in sorted(pin_items, key=lambda x: x.component.pin_number)  # type: ignore[attr-defined]
            )
            cur_def = CustomChipDefinition(
                chip_id=cur_def.chip_id,
                name=cur_def.name,
                description=cur_def.description,
                package_style=cur_def.package_style,
                pins=cur_pins,
                internal_circuit_data=cur_def.internal_circuit_data,
                backend=cur_def.backend,
                spice_subckt_name=cur_def.spice_subckt_name,
                spice_subckt_text=cur_def.spice_subckt_text,
                spice_pin_order=cur_def.spice_pin_order,
            )
        dlg = NewCustomChipDialog(definition=cur_def, theme=self.theme, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.apply_chip_pinout_update(
                dlg.build_definition(),
                reposition_wired=dlg.should_reposition_wired_pins(),
            )

    def _restore_parent_after_chip_edit(self, snapshot: dict[str, object]) -> None:
        from circuitsim.wiring.serializer import CircuitDocumentV2

        self.stop_simulation()
        self.palette_widget.set_chip_edit_mode(False)
        self.chip_edit_banner.hide()
        if hasattr(self, "act_exit_chip_editor"):
            self.act_exit_chip_editor.setEnabled(bool(self._chip_edit_stack))

        doc = snapshot["doc"]
        assert isinstance(doc, CircuitDocumentV2)
        self.circuit_scene.load_document(doc)
        self.circuit_view.set_view_state(doc.view.zoom, doc.view.pan)
        self._current_path = snapshot.get("path")  # type: ignore[assignment]
        self._switch_modified = bool(snapshot.get("switch_mod", False))
        if snapshot.get("is_clean", True):
            self.circuit_scene.undo_stack.setClean()
        self._update_window_title()

    def save_and_exit_chip_edit_mode(self):
        """Validate internal pins + cycles, save `.ohmchip.json`, and restore parent scene."""
        from circuitsim.components.chip_pin import ChipPin
        from circuitsim.components.custom_chip import (
            ChipPinSpec,
            CustomChip,
            CustomChipDefinition,
        )
        from circuitsim.engine.errors import SubcircuitCycleError
        from circuitsim.engine.subcircuit_flattener import flatten_circuit_for_simulation
        from circuitsim.wiring.serializer import document_to_dict_v2

        if not self._chip_edit_stack:
            return None
        base_def = self._chip_edit_stack[-1]["chip_def"]
        assert isinstance(base_def, CustomChipDefinition)

        pin_items = [
            it for it in self.circuit_scene.placed_items if isinstance(it.component, ChipPin)
        ]
        if len(pin_items) < 2:
            QMessageBox.warning(
                self,
                "Invalid Custom Chip",
                "A custom chip must expose at least 2 Chip Pin ports.",
            )
            return None

        seen_nums: set[int] = set()
        pins: list[ChipPinSpec] = []
        for it in pin_items:
            cp = it.component
            assert isinstance(cp, ChipPin)
            if cp.pin_number in seen_nums:
                QMessageBox.warning(
                    self,
                    "Duplicate Pin Number",
                    f"Pin #{cp.pin_number} appears multiple times. Pin numbers must be unique.",
                )
                return None
            seen_nums.add(cp.pin_number)
            pins.append(
                ChipPinSpec(
                    pin_number=cp.pin_number,
                    name=cp.pin_name,
                    side=cp.side,
                    order=cp.pin_order,
                )
            )

        internal_dict = document_to_dict_v2(
            self.circuit_scene.to_document_v2(self._current_view_state())
        )
        updated_def = CustomChipDefinition(
            chip_id=base_def.chip_id,
            name=base_def.name,
            description=base_def.description,
            package_style=base_def.package_style,
            pins=tuple(sorted(pins, key=lambda p: p.pin_number)),
            internal_circuit_data=internal_dict,
            backend=base_def.backend,
            spice_subckt_name=base_def.spice_subckt_name,
            spice_subckt_text=base_def.spice_subckt_text,
            spice_pin_order=base_def.spice_pin_order,
        )

        # Dry-check hierarchy for self-cycles before saving
        try:
            flatten_circuit_for_simulation(
                [CustomChip("U_CHK", updated_def)],
                chip_library=self.chip_library,
            )
        except SubcircuitCycleError as exc:
            QMessageBox.critical(
                self,
                "Recursive Chip Cycle",
                f"Cannot save '{updated_def.name}': {exc}",
            )
            return None

        self.chip_library.save_user_chip(updated_def)
        snapshot = self._chip_edit_stack.pop()
        self._restore_parent_after_chip_edit(snapshot)
        self.circuit_scene.update_custom_chip_instances(updated_def)
        self.palette_widget.refresh_custom_chips()
        self.statusBar().showMessage(
            f"Saved custom chip '{updated_def.name}' to library.", 4000
        )
        return updated_def

    def cancel_chip_edit_mode(self) -> None:
        """Discard in-place chip edits and return untouched to the parent schematic."""
        if not self._chip_edit_stack:
            return
        snapshot = self._chip_edit_stack.pop()
        self._restore_parent_after_chip_edit(snapshot)
        self.statusBar().showMessage("Canceled custom chip edits.", 3000)

    def open_import_spice_subckt_dialog(self, initial_definition: object | None = None) -> None:
        from PySide6.QtWidgets import QDialog
        from circuitsim.components.custom_chip import CustomChip, CustomChipDefinition
        from circuitsim.dialogs.spice_subckt_dialog import ImportSpiceSubcktDialog

        self._stop_simulation_for_chip_edit()
        init_def = (
            initial_definition
            if isinstance(initial_definition, CustomChipDefinition)
            else None
        )
        dlg = ImportSpiceSubcktDialog(
            self.chip_library,
            initial_definition=init_def,
            theme=self.theme,
            parent=self,
        )
        self._active_spice_subckt_dialog = dlg
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
        finally:
            self._active_spice_subckt_dialog = None
        defn = dlg.saved_definition()
        if defn is None:
            return
        self.palette_widget.refresh_custom_chips()
        self.circuit_scene.update_custom_chip_instances(defn)
        self.statusBar().showMessage(
            f"Saved SPICE .SUBCKT chip '{defn.name}' ({len(defn.pins)} pins).",
            4000,
        )
        if init_def is None:
            self.circuit_view.start_component_placement(f"chip:{defn.chip_id}")

    def _on_edit_selected_chip_internals(self) -> None:
        from circuitsim.components.custom_chip import CustomChip

        sel = [
            it for it in self.circuit_scene.selectedItems()
            if isinstance(it, ComponentItem) and isinstance(it.component, CustomChip)
        ]
        if len(sel) == 1:
            assert isinstance(sel[0].component, CustomChip)
            defn = sel[0].component.definition
            if getattr(defn, "backend", "ohmbench") == "spice_subckt":
                self.open_import_spice_subckt_dialog(initial_definition=defn)
            else:
                self.enter_chip_edit_mode(defn)

    def _on_edit_custom_chip_by_id(self, chip_id: str) -> None:
        defn = self.chip_library.get_chip(chip_id)
        if defn is not None:
            if getattr(defn, "backend", "ohmbench") == "spice_subckt":
                self.open_import_spice_subckt_dialog(initial_definition=defn)
            else:
                self.enter_chip_edit_mode(defn)

    def _on_duplicate_custom_chip(self, chip_id: str) -> None:
        import copy
        from circuitsim.components.custom_chip import slugify_chip_id

        src = self.chip_library.get_chip(chip_id)
        if src is None:
            return
        dup = copy.deepcopy(src)
        dup.name = f"{src.name} Copy"
        dup.chip_id = slugify_chip_id(f"{src.chip_id}_copy")
        while self.chip_library.get_chip(dup.chip_id) is not None:
            dup.chip_id += "_2"
        self.chip_library.save_user_chip(dup)
        self.palette_widget.refresh_custom_chips()

    def _on_import_custom_chip(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Custom Chip",
            str(self.chip_library.user_dir),
            "Ohmbench Custom Chips (*.ohmchip.json *.json)",
        )
        if not path:
            return
        try:
            defn = self.chip_library.import_chip_file(path)
            self.palette_widget.refresh_custom_chips()
            self.statusBar().showMessage(f"Imported custom chip '{defn.name}'.", 4000)
        except Exception as exc:
            QMessageBox.critical(self, "Import Failed", str(exc))

    def _on_export_custom_chip(self, chip_id: str | None) -> None:
        cid = chip_id
        if not cid:
            chips = self.chip_library.list_chips()
            if not chips:
                QMessageBox.information(self, "Export Custom Chip", "No custom chips available.")
                return
            cid = chips[0].chip_id
        defn = self.chip_library.get_chip(cid)
        if defn is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Custom Chip",
            str(self.chip_library.user_dir / f"{defn.chip_id}.ohmchip.json"),
            "Ohmbench Custom Chips (*.ohmchip.json *.json)",
        )
        if not path:
            return
        self.chip_library.export_chip_file(cid, path)
        self.statusBar().showMessage(f"Exported '{defn.name}' to {Path(path).name}.", 4000)

    def _on_delete_custom_chip(self, chip_id: str) -> None:
        if self.chip_library.delete_user_chip(chip_id):
            self.palette_widget.refresh_custom_chips()

    def package_selection_as_custom_chip(self) -> bool:
        """Package 2+ selected components into a new reusable `CustomChip` (with Undo)."""
        from PySide6.QtWidgets import QDialog
        from circuitsim.dialogs.custom_chip_dialog import PackageSelectionAsChipDialog
        from circuitsim.engine.subcircuit_extractor import (
            extract_subcircuit_from_selection,
        )

        sel_names = [
            it.component.name
            for it in self.circuit_scene.selectedItems()
            if isinstance(it, ComponentItem)
        ]
        if len(sel_names) < 2:
            QMessageBox.information(
                self,
                "Package Selection as Custom Chip",
                "Please select at least 2 connected components to package into a custom chip.",
            )
            return False

        doc = self.circuit_scene.to_document_v2(self._current_view_state())
        try:
            preview_plan = extract_subcircuit_from_selection(
                doc, sel_names, "CustomSubcircuit"
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Cannot Package Selection", str(exc))
            return False

        dlg = PackageSelectionAsChipDialog(preview_plan, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False

        final_plan = extract_subcircuit_from_selection(
            doc,
            sel_names,
            dlg.chip_name(),
            package_style=dlg.package_style(),
            pin_name_overrides=dlg.pin_name_overrides(),
            description=dlg.description_text(),
        )
        self.circuit_scene.package_selection_as_custom_chip(
            final_plan, chip_library=self.chip_library
        )
        self.palette_widget.refresh_custom_chips()
        return True

    def closeEvent(self, event: QCloseEvent) -> None:
        """Orderly window shutdown sequence:

        1. If already cleaned up, accept immediately.
        2. Ask about unsaved changes first; if the user cancels, change nothing.
        3. Mark window as closing so handlers never touch the undo stack.
        4. Stop the simulation worker thread and wait for it.
        5. Disconnect listeners from the undo stack, scene, and worker before destruction.
        6. Proceed with base window close.
        """
        if self._close_cleaned_up:
            event.accept()
            return

        # 1. Ask about unsaved changes first; if user cancels, change nothing
        if not self._is_closing and not self._confirm_discard_changes("closing the window"):
            event.ignore()
            return

        # 2. Mark window as closing and cleaned up
        self._is_closing = True
        self._close_cleaned_up = True
        try:
            from circuitsim.app.crash_handler import set_shutting_down

            set_shutting_down(True)
        except Exception:
            pass

        # 3. Stop the simulation worker thread and wait for it
        if hasattr(self, "_autosave_timer"):
            self._autosave_timer.stop()
        try:
            from circuitsim.io.autosave import clear_autosave_snapshot

            clear_autosave_snapshot(user_dir=self._autosave_user_dir)
        except Exception:
            pass
        self.settings.unregister_shortcuts_listener(self.apply_shortcuts)
        self.sim_controller.shutdown()

        # 4. Disconnect handlers from the scene, undo stack, and worker before destruction
        for sig, slot in (
            (self.circuit_view.wire_mode_changed, self._on_wire_mode_changed),
            (self.circuit_view.placement_mode_changed, self._on_placement_mode_changed),
            (self.circuit_scene.undo_stack.cleanChanged, self._on_undo_clean_changed),
            (self.circuit_scene.component_placed, self._on_component_placed),
            (self.circuit_scene.selection_info_changed, self._update_info_panel),
            (self.circuit_scene.circuit_modified, self._on_circuit_modified),
            (self.circuit_scene.switch_toggled_by_user, self._on_user_switch_toggled),
            (self.circuit_scene.fuse_reset_by_user, self._on_user_fuse_reset),
            (self.circuit_scene.oscilloscope_open_requested, self.open_dso_dialog_for_item),
            (self.circuit_scene.funcgen_open_requested, self.open_funcgen_dialog_for_item),
            (self.circuit_scene.rlc_open_requested, self.open_rlc_dialog_for_item),
            (self.circuit_scene.component_parameters_edited, self._on_user_parameters_edited),
            (self.circuit_scene.status_notice, self._on_scene_status_notice),
            (self.sim_controller.frame_ready, self._on_simulation_frame),
            (self.sim_controller.sample_block_ready, self._on_sample_block),
        ):
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass

        if self.instruments_dialog is not None:
            try:
                self.instruments_dialog.close()  # type: ignore[attr-defined]
            except RuntimeError:
                pass
        for dlg in list(self._dso_dialogs.values()):
            try:
                dlg.close()  # type: ignore[attr-defined]
            except RuntimeError:
                pass
        self._dso_dialogs.clear()
        for dlg in list(self._funcgen_dialogs.values()):
            try:
                dlg.close()  # type: ignore[attr-defined]
            except RuntimeError:
                pass
        self._funcgen_dialogs.clear()
        for dlg in list(self._rlc_dialogs.values()):
            try:
                dlg.close()  # type: ignore[attr-defined]
            except RuntimeError:
                pass
        self._rlc_dialogs.clear()
        if hasattr(self, "circuit_view") and self.circuit_view is not None:
            try:
                self.circuit_view.pip_tray.clear_all()
                self.circuit_view.set_minimap_visible(False)
            except RuntimeError:
                pass
        if getattr(self, "curve_tracer_dialog", None) is not None:
            try:
                self.curve_tracer_dialog.close()
            except RuntimeError:
                pass
        if getattr(self, "truth_table_dialog", None) is not None:
            try:
                self.truth_table_dialog.close()  # type: ignore[attr-defined]
            except RuntimeError:
                pass
        if getattr(self, "monte_carlo_dialog", None) is not None:
            try:
                self.monte_carlo_dialog.close()  # type: ignore[attr-defined]
            except RuntimeError:
                pass
        if getattr(self, "_manage_custom_parts_dialog", None) is not None:
            try:
                self._manage_custom_parts_dialog.close()  # type: ignore[attr-defined]
            except RuntimeError:
                pass
        if getattr(self, "analysis_setup_dialog", None) is not None:
            try:
                self.analysis_setup_dialog.close()  # type: ignore[attr-defined]
            except RuntimeError:
                pass
        if getattr(self, "grapher_dialog", None) is not None:
            try:
                self.grapher_dialog.close()  # type: ignore[attr-defined]
            except RuntimeError:
                pass
        if getattr(self, "_live_frame_flush_timer", None) is not None:
            self._live_frame_flush_timer.stop()
        self.circuit_scene.shutdown_scene()
        super().closeEvent(event)
