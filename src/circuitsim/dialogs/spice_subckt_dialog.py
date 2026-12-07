"""Qt6 dialog for importing vendor SPICE ``.SUBCKT`` macromodels as CustomChips."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.themes import ThemeMode
from circuitsim.components.custom_chip import CustomChipDefinition, slugify_chip_id
from circuitsim.dialogs.custom_chip_dialog import _MiniChipPreviewWidget
from circuitsim.io.chip_library import CustomChipLibrary
from circuitsim.io.spice_import import SpiceImportError
from circuitsim.io.spice_subckt_importer import (
    EncryptedSpiceSubcktError,
    ParsedSpiceSubckt,
    parse_spice_subcircuits,
    subckt_to_custom_chip_definition,
)


class ImportSpiceSubcktDialog(QDialog):
    """Paste or open a vendor `.SUBCKT` file, customize pins, preview, and save."""

    def __init__(
        self,
        chip_library: Optional[CustomChipLibrary] = None,
        *,
        initial_definition: Optional[CustomChipDefinition] = None,
        theme: ThemeMode = ThemeMode.DARK,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.chip_library = chip_library
        self._theme = theme
        self._initial_definition = initial_definition
        self._parsed_list: List[ParsedSpiceSubckt] = []
        self._saved_definition: Optional[CustomChipDefinition] = None
        self.last_error: str = ""
        self._populating = False

        self.setWindowTitle("Import SPICE .SUBCKT IC Macromodel")
        self.setMinimumSize(860, 580)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # Top file / subcircuit picker row
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)
        self.btn_open_file = QPushButton("Open SPICE File (.lib/.sub/.cir)...", self)
        self.btn_open_file.clicked.connect(self._on_open_file)
        top_bar.addWidget(self.btn_open_file)

        top_bar.addWidget(QLabel("Detected .SUBCKT:", self))
        self.subckt_combo = QComboBox(self)
        self.subckt_combo.setMinimumWidth(200)
        self.subckt_combo.currentIndexChanged.connect(self._on_subckt_selected)
        top_bar.addWidget(self.subckt_combo, 1)
        root.addLayout(top_bar)

        # Main horizontal splitter: SPICE editor on left, chip config + preview on right
        splitter = QSplitter(Qt.Orientation.Horizontal, self)

        left_panel = QWidget(splitter)
        left_lay = QVBoxLayout(left_panel)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(6)
        left_lay.addWidget(QLabel("SPICE .SUBCKT Model Netlist:", left_panel))
        self.text_edit = QPlainTextEdit(left_panel)
        self.text_edit.setObjectName("spice_subckt_editor")
        self.text_edit.setPlaceholderText(
            "* Paste unencrypted vendor .SUBCKT ... .ENDS text here\n"
            ".SUBCKT MY_IC INP INN VCC VEE OUT\n"
            "...\n"
            ".ENDS MY_IC"
        )
        self.text_edit.textChanged.connect(self._on_text_changed)
        left_lay.addWidget(self.text_edit, 1)

        self.status_label = QLabel(
            "Paste or open an unencrypted vendor SPICE .SUBCKT model.", left_panel
        )
        self.status_label.setWordWrap(True)
        self.status_label.setObjectName("spice_subckt_status")
        left_lay.addWidget(self.status_label)

        right_panel = QWidget(splitter)
        right_lay = QVBoxLayout(right_panel)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(8)

        form = QFormLayout()
        self.name_edit = QLineEdit(right_panel)
        self.name_edit.setPlaceholderText("Display name e.g. OPA2134")
        self.name_edit.textChanged.connect(lambda _t: self._update_preview())
        form.addRow("Chip Name:", self.name_edit)

        self.package_combo = QComboBox(right_panel)
        self.package_combo.addItem("DIP (Dual In-Line Left/Right)", "dip")
        self.package_combo.addItem("Custom (Top/Bottom/Left/Right)", "custom")
        self.package_combo.currentIndexChanged.connect(self._on_package_changed)
        form.addRow("Package Style:", self.package_combo)

        self.desc_edit = QLineEdit(right_panel)
        self.desc_edit.setPlaceholderText("Optional description for Part Picker / Quick Place")
        form.addRow("Description:", self.desc_edit)
        right_lay.addLayout(form)

        right_lay.addWidget(QLabel("Pin Mapping (SPICE order -> Schematic package):", right_panel))
        self.pin_table = QTableWidget(0, 4, right_panel)
        self.pin_table.setHorizontalHeaderLabels(["#", "SPICE Pin", "Schematic Label", "Side"])
        self.pin_table.verticalHeader().setVisible(False)
        hdr = self.pin_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.pin_table.itemChanged.connect(lambda _it: self._update_preview())
        right_lay.addWidget(self.pin_table, 1)

        right_lay.addWidget(QLabel("Symbol Preview:", right_panel))
        self.preview_widget = _MiniChipPreviewWidget(theme=theme, parent=right_panel)
        self.preview_widget.setMinimumHeight(130)
        right_lay.addWidget(self.preview_widget)

        splitter.addWidget(left_panel)
        splitter.addWidget(right_panel)
        splitter.setSizes([410, 430])
        root.addWidget(splitter, 1)

        # Bottom action buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_save = QPushButton("Save to Custom Chips", self)
        self.btn_save.setObjectName("btn_save_spice_subckt")
        self.btn_save.setDefault(True)
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(self._on_save_clicked)

        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_save)
        btn_row.addWidget(self.btn_cancel)
        root.addLayout(btn_row)

        if initial_definition is not None and initial_definition.spice_subckt_text.strip():
            self._load_initial_definition(initial_definition)

    def _load_initial_definition(self, defn: CustomChipDefinition) -> None:
        self._populating = True
        try:
            self.text_edit.setPlainText(defn.spice_subckt_text)
        finally:
            self._populating = False
        self._parse_and_populate(defn.spice_subckt_text)
        self.name_edit.setText(defn.name)
        self.desc_edit.setText(defn.description)
        pkg_idx = self.package_combo.findData(defn.package_style)
        if pkg_idx >= 0:
            self.package_combo.setCurrentIndex(pkg_idx)
        for row, spec in enumerate(defn.sorted_pins()):
            if row < self.pin_table.rowCount():
                lbl_item = self.pin_table.item(row, 2)
                if lbl_item is not None:
                    lbl_item.setText(spec.name)
                combo = self.pin_table.cellWidget(row, 3)
                if isinstance(combo, QComboBox):
                    s_idx = combo.findData(spec.side)
                    if s_idx >= 0:
                        combo.setCurrentIndex(s_idx)
        self._update_preview()

    def set_spice_text(self, text: str) -> bool:
        """Load SPICE text programmatically and parse it cleanly."""
        self.text_edit.setPlainText(text)
        return len(self._parsed_list) > 0 and not self.last_error

    def load_file(self, path: str | Path) -> bool:
        """Read a SPICE `.lib`/`.sub`/`.cir` file and parse its subcircuits."""
        content = Path(path).read_text(encoding="utf-8", errors="replace")
        return self.set_spice_text(content)

    def saved_definition(self) -> Optional[CustomChipDefinition]:
        return self._saved_definition

    def _on_open_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open SPICE .SUBCKT File",
            "",
            "SPICE Models (*.lib *.sub *.mod *.cir *.spice *.txt);;All Files (*)",
        )
        if path:
            self.load_file(path)

    def _on_text_changed(self) -> None:
        if self._populating:
            return
        self._parse_and_populate(self.text_edit.toPlainText())

    def _parse_and_populate(self, text: str) -> None:
        self.last_error = ""
        self._parsed_list = []
        self.subckt_combo.blockSignals(True)
        self.subckt_combo.clear()

        if not text.strip():
            self.subckt_combo.blockSignals(False)
            self.pin_table.setRowCount(0)
            self.btn_save.setEnabled(False)
            self.status_label.setText("Paste or open an unencrypted vendor SPICE .SUBCKT model.")
            self.status_label.setStyleSheet("")
            self.preview_widget.set_preview(None, theme=self._theme)
            return

        try:
            parsed = parse_spice_subcircuits(text)
        except EncryptedSpiceSubcktError as exc:
            self.subckt_combo.blockSignals(False)
            self.last_error = str(exc)
            self.pin_table.setRowCount(0)
            self.btn_save.setEnabled(False)
            self.status_label.setText(self.last_error)
            self.status_label.setStyleSheet("color: #f87171; font-weight: bold;")
            self.preview_widget.set_preview(None, theme=self._theme)
            return
        except SpiceImportError as exc:
            self.subckt_combo.blockSignals(False)
            self.last_error = str(exc)
            self.pin_table.setRowCount(0)
            self.btn_save.setEnabled(False)
            self.status_label.setText(self.last_error)
            self.status_label.setStyleSheet("color: #fbbf24;")
            self.preview_widget.set_preview(None, theme=self._theme)
            return

        self._parsed_list = parsed
        for entry in parsed:
            self.subckt_combo.addItem(
                f"{entry.name} ({entry.pin_count} pins)", entry.name
            )
        self.subckt_combo.setCurrentIndex(0)
        self.subckt_combo.blockSignals(False)
        self._populate_from_parsed(parsed[0])

    def _on_subckt_selected(self, idx: int) -> None:
        if 0 <= idx < len(self._parsed_list):
            self._populate_from_parsed(self._parsed_list[idx])

    def _current_parsed(self) -> Optional[ParsedSpiceSubckt]:
        idx = self.subckt_combo.currentIndex()
        if 0 <= idx < len(self._parsed_list):
            return self._parsed_list[idx]
        return self._parsed_list[0] if self._parsed_list else None

    def _populate_from_parsed(self, subckt: ParsedSpiceSubckt) -> None:
        self._populating = True
        try:
            self.name_edit.setText(subckt.name)
            pkg_idx = self.package_combo.findData(subckt.recommended_package)
            if pkg_idx >= 0:
                self.package_combo.setCurrentIndex(pkg_idx)
            self.desc_edit.setText(
                f"Imported SPICE .SUBCKT {subckt.name} ({subckt.pin_count} pins)"
            )
            defn = subckt_to_custom_chip_definition(subckt, package_style=subckt.recommended_package)
            self._populate_pin_table(subckt, defn)
            self.status_label.setText(
                f"Parsed `.SUBCKT {subckt.name}` with {subckt.pin_count} pins "
                f"({', '.join(subckt.pins)})."
            )
            self.status_label.setStyleSheet("color: #34d399;")
            self.btn_save.setEnabled(True)
        finally:
            self._populating = False
        self._update_preview()

    def _populate_pin_table(self, subckt: ParsedSpiceSubckt, defn: CustomChipDefinition) -> None:
        self.pin_table.blockSignals(True)
        self.pin_table.setRowCount(len(defn.pins))
        for row, (spice_pin, spec) in enumerate(zip(subckt.pins, defn.pins)):
            num_item = QTableWidgetItem(str(spec.pin_number))
            num_item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
            spice_item = QTableWidgetItem(spice_pin)
            spice_item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
            lbl_item = QTableWidgetItem(spec.name)

            side_combo = QComboBox(self.pin_table)
            for s in ("left", "right", "top", "bottom"):
                side_combo.addItem(s, s)
            s_idx = side_combo.findData(spec.side)
            if s_idx >= 0:
                side_combo.setCurrentIndex(s_idx)
            side_combo.currentIndexChanged.connect(lambda _i: self._update_preview())

            self.pin_table.setItem(row, 0, num_item)
            self.pin_table.setItem(row, 1, spice_item)
            self.pin_table.setItem(row, 2, lbl_item)
            self.pin_table.setCellWidget(row, 3, side_combo)
        self.pin_table.blockSignals(False)

    def _on_package_changed(self) -> None:
        if self._populating:
            return
        subckt = self._current_parsed()
        if subckt is None:
            return
        pkg = str(self.package_combo.currentData() or "dip")
        defn = subckt_to_custom_chip_definition(subckt, package_style=pkg)
        self._populate_pin_table(subckt, defn)
        self._update_preview()

    def _collect_pin_overrides(self) -> List[Tuple[str, str]]:
        overrides: List[Tuple[str, str]] = []
        for row in range(self.pin_table.rowCount()):
            lbl_item = self.pin_table.item(row, 2)
            label = lbl_item.text().strip() if lbl_item is not None else f"PIN{row + 1}"
            combo = self.pin_table.cellWidget(row, 3)
            side = str(combo.currentData() or "left") if isinstance(combo, QComboBox) else "left"
            overrides.append((label or f"PIN{row + 1}", side))
        return overrides

    def build_definition(self) -> Optional[CustomChipDefinition]:
        """Build the configured ``CustomChipDefinition`` from current UI state."""
        subckt = self._current_parsed()
        if subckt is None:
            return None
        display_name = self.name_edit.text().strip() or subckt.name
        pkg = str(self.package_combo.currentData() or "dip")
        chip_id = (
            self._initial_definition.chip_id
            if self._initial_definition is not None
            else slugify_chip_id(f"{display_name}_spice_{subckt.pin_count}pin")
        )
        return subckt_to_custom_chip_definition(
            subckt,
            chip_id=chip_id,
            display_name=display_name,
            package_style=pkg,
            description=self.desc_edit.text().strip(),
            pin_overrides=self._collect_pin_overrides(),
        )

    def _update_preview(self) -> None:
        if self._populating:
            return
        defn = self.build_definition()
        self.preview_widget.set_preview(defn, theme=self._theme)

    def save_to_library(self) -> Optional[CustomChipDefinition]:
        """Validate, save to ``chip_library`` (if present), and return the saved definition."""
        defn = self.build_definition()
        if defn is None:
            return None
        if self.chip_library is not None:
            self.chip_library.save_user_chip(defn)
        self._saved_definition = defn
        return defn

    def _on_save_clicked(self) -> None:
        defn = self.save_to_library()
        if defn is None:
            QMessageBox.warning(
                self,
                "Cannot Import SPICE .SUBCKT",
                self.last_error or "Please provide a valid `.SUBCKT` definition first.",
            )
            return
        self.accept()


__all__ = ["ImportSpiceSubcktDialog"]
