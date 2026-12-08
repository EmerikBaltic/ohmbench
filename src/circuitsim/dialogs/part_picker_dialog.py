"""Searchable parametric Part Picker dialog with SPICE `.model` & JSON extensibility."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from circuitsim.components.factory import create_default_component_model
from circuitsim.components.part_database import (
    PartDatabase,
    PartRecord,
    get_default_part_database,
)
from circuitsim.dialogs.value_parser import format_engineering_value, parse_engineering_value
from circuitsim.io.spice_model_importer import (
    import_spice_library_file,
    parse_spice_model_text,
)

_TYPE_FILTER_OPTIONS: tuple[tuple[str, str | None], ...] = (
    ("All Families", None),
    ("NPN BJT", "npn_bjt"),
    ("PNP BJT", "pnp_bjt"),
    ("N-MOSFET", "nmos"),
    ("P-MOSFET", "pmos"),
    ("Diode", "diode"),
    ("Zener Diode", "zener_diode"),
    ("LED", "led"),
    ("Op-Amp", "opamp"),
    ("Comparator", "comparator"),
)


class _NumericTableItem(QTableWidgetItem):
    """Sortable numeric cell storing float sort key in UserRole."""

    def __init__(self, text: str, sort_val: float) -> None:
        super().__init__(text)
        self.setData(Qt.ItemDataRole.UserRole + 1, float(sort_val))

    def __lt__(self, other: QTableWidgetItem) -> bool:
        a = self.data(Qt.ItemDataRole.UserRole + 1)
        b = other.data(Qt.ItemDataRole.UserRole + 1)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return float(a) < float(b)
        return super().__lt__(other)


class ImportSpiceModelDialog(QDialog):
    """Paste any SPICE `.model` snippet, live-preview parameters, and save to user DB."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Import SPICE .model")
        self.setMinimumSize(520, 340)
        self._records: list[PartRecord] = []

        root = QVBoxLayout(self)
        root.setSpacing(8)
        hint = QLabel(
            "Paste one or more SPICE <code>.model</code> declarations "
            "(<code>D</code>, <code>NPN</code>, <code>PNP</code>, <code>NMOS</code>, "
            "<code>PMOS</code>, <code>VDMOS</code>, incl. <code>+</code> continuation lines):"
        )
        hint.setWordWrap(True)
        root.addWidget(hint)

        self.spice_edit = QTextEdit(self)
        self.spice_edit.setObjectName("spice_model_input")
        self.spice_edit.setPlaceholderText(
            ".model 2N5551 NPN(IS=1.8e-14 BF=180 VAF=120 BR=4)\n"
            ".model 1N4733A D(IS=1e-12 N=1.2 RS=7 BV=5.1 IBV=5m)"
        )
        root.addWidget(self.spice_edit, 1)

        self.preview_label = QLabel("Paste a .model statement above to preview.", self)
        self.preview_label.setWordWrap(True)
        root.addWidget(self.preview_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        save_btn = buttons.button(QDialogButtonBox.StandardButton.Save)
        if save_btn is not None:
            save_btn.setText("Save to Library")
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self.spice_edit.textChanged.connect(self._refresh_preview)

    def _refresh_preview(self) -> None:
        raw = self.spice_edit.toPlainText().strip()
        if not raw:
            self._records = []
            self.preview_label.setText("Paste a .model statement above to preview.")
            return
        try:
            recs = parse_spice_model_text(raw)
        except ValueError as exc:
            self._records = []
            self.preview_label.setText(f"Parse note: {exc}")
            return
        self._records = recs
        summary_lines = [
            f"✓ {r.part_number} [{r.type_display_name}]: {r.key_spec_text()}"
            for r in recs[:6]
        ]
        if len(recs) > 6:
            summary_lines.append(f"… and {len(recs) - 6} more")
        self.preview_label.setText("\n".join(summary_lines))

    def _on_save(self) -> None:
        self._refresh_preview()
        if not self._records:
            QMessageBox.warning(
                self,
                "Invalid SPICE Model",
                "Please enter a valid SPICE `.model` statement before saving.",
            )
            return
        self.accept()

    def parsed_records(self) -> list[PartRecord]:
        return list(self._records)


class NewCustomPartDialog(QDialog):
    """Create a brand-new or duplicated custom `PartRecord` cleanly."""

    def __init__(
        self,
        *,
        template: PartRecord | None = None,
        component_type: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(
            f"Duplicate {template.part_number}" if template else "New Custom Part"
        )
        self.setMinimumWidth(420)
        self._record: PartRecord | None = None

        ctype = (
            template.component_type
            if template is not None
            else (component_type or "npn_bjt")
        )
        root = QVBoxLayout(self)
        form = QFormLayout()
        root.addLayout(form)

        self.part_number_edit = QLineEdit(self)
        self.part_number_edit.setText(
            f"{template.part_number}_CUSTOM" if template is not None else "CUSTOM_PART"
        )
        form.addRow("Part Number:", self.part_number_edit)

        self.type_combo = QComboBox(self)
        for label, ct in _TYPE_FILTER_OPTIONS:
            if ct is not None:
                self.type_combo.addItem(label, ct)
        idx = self.type_combo.findData(ctype)
        if idx >= 0:
            self.type_combo.setCurrentIndex(idx)
        self.type_combo.setEnabled(template is None)
        form.addRow("Family:", self.type_combo)

        self.package_edit = QLineEdit(template.package if template else "TO-92", self)
        form.addRow("Package:", self.package_edit)

        self.summary_edit = QLineEdit(
            template.summary if template else "User-defined parametric part", self
        )
        form.addRow("Description:", self.summary_edit)

        self.param_edits: dict[str, QLineEdit] = {}
        self._param_container = QWidget(self)
        self._param_form = QFormLayout(self._param_container)
        self._param_form.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self._param_container)

        ratings_form = QFormLayout()
        self.vmax_edit = QLineEdit(
            str(template.vmax_value() if template and template.vmax_value() else 50.0),
            self,
        )
        self.imax_edit = QLineEdit(
            str(template.imax_value() if template and template.imax_value() else 0.5),
            self,
        )
        self.pmax_edit = QLineEdit(
            str(template.pmax_value() if template and template.pmax_value() else 0.5),
            self,
        )
        ratings_form.addRow("SOA Vmax (V):", self.vmax_edit)
        ratings_form.addRow("SOA Imax (A):", self.imax_edit)
        ratings_form.addRow("SOA Pmax (W):", self.pmax_edit)
        root.addLayout(ratings_form)

        self._rebuild_param_fields(template)
        self.type_combo.currentIndexChanged.connect(lambda _i: self._rebuild_param_fields(None))

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _rebuild_param_fields(self, template: PartRecord | None) -> None:
        while self._param_form.rowCount() > 0:
            self._param_form.removeRow(0)
        self.param_edits.clear()
        ctype = str(self.type_combo.currentData() or "npn_bjt")
        dummy = create_default_component_model(ctype, "TMP1")
        for p in dummy.get_editable_parameters():
            val = (
                template.parameters[p.key]
                if template is not None and p.key in template.parameters
                else dummy.get_parameter_value(p.key)
            )
            le = QLineEdit(f"{float(val):.6g}", self._param_container)
            self.param_edits[p.key] = le
            lbl = f"{p.label} ({p.unit}):" if p.unit else f"{p.label}:"
            self._param_form.addRow(lbl, le)

    def _on_save(self) -> None:
        pn = self.part_number_edit.text().strip()
        if not pn:
            QMessageBox.warning(self, "Invalid Part Number", "Part Number cannot be empty.")
            return
        ctype = str(self.type_combo.currentData() or "npn_bjt")
        params: dict[str, float] = {}
        try:
            for k, le in self.param_edits.items():
                params[k] = float(parse_engineering_value(le.text().strip()))
            vmax = float(parse_engineering_value(self.vmax_edit.text().strip()))
            imax = float(parse_engineering_value(self.imax_edit.text().strip()))
            pmax = float(parse_engineering_value(self.pmax_edit.text().strip()))
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid Value", str(exc))
            return

        self._record = PartRecord(
            part_number=pn,
            component_type=ctype,
            category="Mixed-Signal" if ctype == "comparator" else ("Active" if ctype == "opamp" else "Semiconductors"),
            manufacturer="User Custom",
            package=self.package_edit.text().strip(),
            polarity_or_subtype="User Custom",
            summary=self.summary_edit.text().strip(),
            tags=("user", "custom", ctype),
            parameters=params,
            ratings={"v_max": vmax, "i_max": imax, "p_max": pmax},
            source="user",
        )
        self.accept()

    def build_record(self) -> PartRecord | None:
        return self._record


class PickPartDialog(QDialog):
    """Searchable, sortable LTspice-style parametric Part Picker + SPICE/JSON importer."""

    def __init__(
        self,
        part_database: PartDatabase | None = None,
        *,
        initial_component_type: str | None = None,
        lock_component_type: bool = False,
        chip_library: object | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.part_database: PartDatabase = (
            part_database if part_database is not None else get_default_part_database()
        )
        self.chip_library = chip_library
        self.imported_subckt_chip: object | None = None
        self._lock_type: bool = bool(lock_component_type and initial_component_type)
        self._selected: PartRecord | None = None
        self._displayed: list[PartRecord] = []

        self.setWindowTitle("Pick Component from Part Database")
        self.setMinimumSize(820, 520)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # Top search + filter bar
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)
        self.search_input = QLineEdit(self)
        self.search_input.setObjectName("part_picker_search")
        self.search_input.setPlaceholderText(
            "Search e.g. BC547, IRLZ44N, Schottky, 5.1V, TL072..."
        )
        self.search_input.setClearButtonEnabled(True)
        top_bar.addWidget(self.search_input, 1)

        self.category_combo = QComboBox(self)
        self.category_combo.setObjectName("part_picker_category")
        for label, ct in _TYPE_FILTER_OPTIONS:
            self.category_combo.addItem(label, ct)
        if initial_component_type:
            idx = self.category_combo.findData(initial_component_type)
            if idx >= 0:
                self.category_combo.setCurrentIndex(idx)
        if self._lock_type:
            self.category_combo.setEnabled(False)
        top_bar.addWidget(self.category_combo)

        self.user_only_cb = QCheckBox("User Parts Only", self)
        self.user_only_cb.setObjectName("part_picker_user_only")
        top_bar.addWidget(self.user_only_cb)
        root.addLayout(top_bar)

        # Center sortable table
        self.table = QTableWidget(0, 7, self)
        self.table.setObjectName("part_picker_table")
        self.table.setHorizontalHeaderLabels(
            ["Part Number", "Type", "Vmax", "Imax", "Key Spec", "Package", "Source"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        root.addWidget(self.table, 1)

        # Bottom preview box
        self.preview_label = QLabel("Select a part to inspect solver parameters & SOA limits.", self)
        self.preview_label.setWordWrap(True)
        self.preview_label.setMinimumHeight(46)
        root.addWidget(self.preview_label)

        # Extensibility action bar + OK / Cancel
        action_bar = QHBoxLayout()
        action_bar.setSpacing(6)
        self.btn_import_spice = QPushButton("+ Import SPICE .model...", self)
        self.btn_bulk_import_spice = QPushButton(
            "Bulk Import SPICE File (.bjt/.mos/.dio/.lib)...", self
        )
        self.btn_import_subckt = QPushButton("+ Import .SUBCKT IC...", self)
        self.btn_new_part = QPushButton("+ New / Duplicate...", self)
        self.btn_import_json = QPushButton("Import JSON...", self)
        self.btn_export_json = QPushButton("Export User Parts...", self)
        self.btn_delete_part = QPushButton("Delete", self)
        self.btn_delete_part.setEnabled(False)

        for b in (
            self.btn_import_spice,
            self.btn_bulk_import_spice,
            self.btn_import_subckt,
            self.btn_new_part,
            self.btn_import_json,
            self.btn_export_json,
            self.btn_delete_part,
        ):
            action_bar.addWidget(b)
        action_bar.addStretch(1)

        self.btn_apply = QPushButton("Apply / Place Part", self)
        self.btn_apply.setDefault(True)
        self.btn_cancel = QPushButton("Cancel", self)
        action_bar.addWidget(self.btn_apply)
        action_bar.addWidget(self.btn_cancel)
        root.addLayout(action_bar)

        # Wire signals
        self.search_input.textChanged.connect(self._refresh_table)
        self.category_combo.currentIndexChanged.connect(self._refresh_table)
        self.user_only_cb.toggled.connect(self._refresh_table)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.table.itemDoubleClicked.connect(lambda _it: self.accept())
        self.btn_import_spice.clicked.connect(self._on_import_spice_clicked)
        self.btn_bulk_import_spice.clicked.connect(self._on_bulk_import_spice_clicked)
        self.btn_import_subckt.clicked.connect(self._on_import_subckt_clicked)
        self.btn_new_part.clicked.connect(self._on_new_or_duplicate_clicked)
        self.btn_import_json.clicked.connect(self._on_import_json_clicked)
        self.btn_export_json.clicked.connect(self._on_export_json_clicked)
        self.btn_delete_part.clicked.connect(self._on_delete_clicked)
        self.btn_apply.clicked.connect(self.accept)
        self.btn_cancel.clicked.connect(self.reject)

        self._refresh_table()

    def _active_component_type_filter(self) -> str | None:
        raw = self.category_combo.currentData()
        return str(raw) if raw else None

    def _refresh_table(self) -> None:
        ctype = self._active_component_type_filter()
        query = self.search_input.text().strip()
        user_only = self.user_only_cb.isChecked()
        rows = self.part_database.list_parts(
            component_type=ctype,
            query=query,
            user_only=user_only,
        )
        self._displayed = rows

        sorting_was = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(rows))
        for r_idx, rec in enumerate(rows):
            vmax = rec.vmax_value()
            imax = rec.imax_value()
            vmax_txt = format_engineering_value(vmax, "V") if vmax is not None else "—"
            imax_txt = format_engineering_value(imax, "A") if imax is not None else "—"

            it_name = QTableWidgetItem(rec.part_number)
            it_name.setData(Qt.ItemDataRole.UserRole, (rec.component_type, rec.part_number))
            it_type = QTableWidgetItem(rec.type_display_name)
            it_v = _NumericTableItem(vmax_txt, vmax if vmax is not None else -1.0)
            it_i = _NumericTableItem(imax_txt, imax if imax is not None else -1.0)
            it_spec = QTableWidgetItem(rec.key_spec_text())
            it_pkg = QTableWidgetItem(rec.package or "—")
            it_src = QTableWidgetItem("User" if rec.source == "user" else "Built-in")

            self.table.setItem(r_idx, 0, it_name)
            self.table.setItem(r_idx, 1, it_type)
            self.table.setItem(r_idx, 2, it_v)
            self.table.setItem(r_idx, 3, it_i)
            self.table.setItem(r_idx, 4, it_spec)
            self.table.setItem(r_idx, 5, it_pkg)
            self.table.setItem(r_idx, 6, it_src)

        self.table.setSortingEnabled(sorting_was)
        if rows:
            self.table.selectRow(0)
        self._on_selection_changed()

    def _current_row_record(self) -> PartRecord | None:
        sel = self.table.selectionModel().selectedRows()
        if not sel:
            return None
        it = self.table.item(sel[0].row(), 0)
        if it is None:
            return None
        key = it.data(Qt.ItemDataRole.UserRole)
        if isinstance(key, tuple) and len(key) == 2:
            return self.part_database.get_part(str(key[1]), component_type=str(key[0]))
        return None

    def _on_selection_changed(self) -> None:
        rec = self._current_row_record()
        if rec is None:
            self.btn_delete_part.setEnabled(False)
            self.preview_label.setText(
                f"Showing 0 matching parts ({len(self.part_database.list_parts())} in library)."
            )
            return
        self.btn_delete_part.setEnabled(rec.source == "user")
        p_str = ", ".join(f"{k}={v:.4g}" for k, v in rec.parameters.items())
        r_str = ", ".join(f"{k}={v:.4g}" for k, v in rec.ratings.items())
        self.preview_label.setText(
            f"<b>{rec.part_number}</b> ({rec.type_display_name}, {rec.package or 'Generic'}) — "
            f"{rec.summary or rec.polarity_or_subtype}<br>"
            f"<b>Params:</b> {p_str}<br>"
            f"<b>SOA Limits:</b> {r_str or 'Standard defaults'}"
        )

    def import_spice_text(self, text: str) -> list[PartRecord]:
        """Parse SPICE `.model` text, save to user DB, and refresh the table."""
        recs = parse_spice_model_text(text)
        target_ctype = self._active_component_type_filter() if self._lock_type else None
        saved: list[PartRecord] = []
        for rec in recs:
            self.part_database.save_user_part(rec)
            saved.append(rec)
        if target_ctype and any(r.component_type != target_ctype for r in saved):
            self.search_input.clear()
        self._refresh_table()
        if saved:
            self.select_part(saved[-1].part_number, saved[-1].component_type)
        return saved

    def select_part(self, part_number: str, component_type: str | None = None) -> bool:
        """Programmatically select a matching row by `part_number`."""
        for row in range(self.table.rowCount()):
            it = self.table.item(row, 0)
            if it is None:
                continue
            key = it.data(Qt.ItemDataRole.UserRole)
            if isinstance(key, tuple) and len(key) == 2:
                ct, pn = str(key[0]), str(key[1])
                if pn == part_number and (component_type is None or ct == component_type):
                    self.table.selectRow(row)
                    self._on_selection_changed()
                    return True
        return False

    def _on_import_spice_clicked(self) -> None:
        dlg = ImportSpiceModelDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            recs = dlg.parsed_records()
            if recs:
                self.part_database.save_user_parts_batch(recs)
            self._refresh_table()
            if recs:
                self.select_part(recs[-1].part_number, recs[-1].component_type)

    def _on_import_subckt_clicked(self) -> None:
        from circuitsim.dialogs.spice_subckt_dialog import ImportSpiceSubcktDialog
        from circuitsim.io.chip_library import CustomChipLibrary

        lib = self.chip_library if isinstance(self.chip_library, CustomChipLibrary) else CustomChipLibrary()
        dlg = ImportSpiceSubcktDialog(chip_library=lib, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            defn = dlg.saved_definition()
            if defn is not None:
                self.imported_subckt_chip = defn
                self.preview_label.setText(
                    f"<b>Imported SPICE IC:</b> {defn.name} ({len(defn.pins)} pins) — "
                    f"added to <i>Custom Chips</i> palette category."
                )

    def _on_bulk_import_spice_clicked(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Bulk Import SPICE Model Library",
            str(self.part_database.user_dir),
            "SPICE Libraries (*.bjt *.mos *.dio *.lib *.mod *.txt *.cir);;All Files (*)",
        )
        if not path:
            return
        try:
            res = import_spice_library_file(Path(path))
        except Exception as exc:
            QMessageBox.critical(self, "Bulk SPICE Import Failed", str(exc))
            return
        if res.records:
            self.part_database.save_user_parts_batch(res.records)
            self._refresh_table()
            self.select_part(res.records[-1].part_number, res.records[-1].component_type)
        summary_msg = (
            f"Imported {len(res.records)} parts into user library "
            f"(skipped {res.skipped_count} unsupported entries)."
        )
        self.preview_label.setText(summary_msg)
        if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() != "offscreen":
            QMessageBox.information(self, "Bulk SPICE Import Complete", summary_msg)

    def _on_new_or_duplicate_clicked(self) -> None:
        curr = self._current_row_record()
        ctype = self._active_component_type_filter()
        dlg = NewCustomPartDialog(template=curr, component_type=ctype, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            rec = dlg.build_record()
            if rec is not None:
                self.part_database.save_user_part(rec)
                self._refresh_table()
                self.select_part(rec.part_number, rec.component_type)

    def _on_import_json_clicked(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Parts JSON Pack",
            str(self.part_database.user_dir),
            "JSON Part Packs (*.json)",
        )
        if not path:
            return
        try:
            imported = self.part_database.import_parts_json(Path(path))
            self._refresh_table()
            if imported:
                self.select_part(imported[0].part_number, imported[0].component_type)
        except Exception as exc:
            QMessageBox.critical(self, "Import Failed", str(exc))

    def _on_export_json_clicked(self) -> None:
        user_recs = self.part_database.list_parts(user_only=True)
        if not user_recs:
            QMessageBox.information(
                self,
                "Export User Parts",
                "You have not created or imported any user parts yet.",
            )
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export User Parts JSON",
            str(self.part_database.user_dir / "user_parts_export.json"),
            "JSON Part Packs (*.json)",
        )
        if not path:
            return
        self.part_database.export_parts_json(user_recs, Path(path))

    def _on_delete_clicked(self) -> None:
        rec = self._current_row_record()
        if rec is None or rec.source != "user":
            return
        if self.part_database.delete_user_part(rec.part_number, rec.component_type):
            self._refresh_table()

    def accept(self) -> None:
        self._selected = self._current_row_record()
        super().accept()

    def selected_part(self) -> PartRecord | None:
        return self._selected if self._selected is not None else self._current_row_record()
