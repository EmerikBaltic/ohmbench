"""Interactive Custom Chip Designer dialog (`NewCustomChipDialog`) for pinout & package config."""

from __future__ import annotations

import copy
from typing import Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.themes import ThemeMode, get_theme_palette
from circuitsim.canvas.symbol_geometry import build_custom_chip_metadata
from circuitsim.components.chip_pin import VALID_CHIP_PIN_SIDES
from circuitsim.components.custom_chip import (
    ChipPinSpec,
    CustomChipDefinition,
    make_default_dip_pins,
    slugify_chip_id,
)


class _MiniChipPreviewWidget(QWidget):
    """Live QPainter preview of the configured Custom Chip package and pinout."""

    def __init__(
        self,
        *,
        theme: ThemeMode = ThemeMode.DARK,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeMode = theme
        self._defn: CustomChipDefinition | None = None
        self.setMinimumSize(190, 210)

    def set_preview(self, defn: CustomChipDefinition | None, theme: ThemeMode | None = None) -> None:
        if theme is not None:
            self._theme = theme
        self._defn = copy.deepcopy(defn) if defn is not None else None
        self.update()

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tp = get_theme_palette(self._theme)
        painter.fillRect(self.rect(), QColor(tp.canvas_bg))

        if self._defn is None:
            painter.end()
            return

        meta = build_custom_chip_metadata(self._defn)
        w_px, h_px = meta.pixel_size
        avail_w = max(40.0, float(self.width()) - 28.0)
        avail_h = max(40.0, float(self.height()) - 28.0)
        scale = min(avail_w / max(float(w_px), 40.0), avail_h / max(float(h_px), 40.0), 1.3)

        painter.save()
        painter.translate(self.width() / 2.0, self.height() / 2.0)
        painter.scale(scale, scale)

        half_w = float(w_px) / 2.0
        half_h = float(h_px) / 2.0
        has_tb = any(abs(t.local_px[1]) >= half_h - 1.0 for t in meta.terminals)
        pad_x = 14.0
        pad_y = 14.0 if has_tb else 10.0
        bx = -half_w + pad_x
        by = -half_h + pad_y
        bw = max(40.0, float(w_px) - 2.0 * pad_x)
        bh = max(32.0, float(h_px) - 2.0 * pad_y)

        fill_s = str(tp.symbol_fill).strip()
        fill_ok = fill_s.lower() not in ("", "none", "transparent")
        painter.setPen(QPen(QColor(tp.symbol_stroke), 1.8))
        painter.setBrush(QBrush(QColor(fill_s)) if fill_ok else Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(bx, by, bw, bh, 3.0, 3.0)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(int(-7), int(by - 7), 14, 14, 180 * 16, 180 * 16)

        pin_by_num = {str(p.pin_number): p for p in self._defn.pins}
        n_pins = len(self._defn.pins)
        show_pin_names = n_pins <= 16
        pin_font = QFont("Segoe UI", 5 if n_pins > 16 else 6)
        pin_font.setBold(True)

        for term in meta.terminals:
            tx, ty = term.local_px
            painter.setPen(QPen(QColor(tp.symbol_stroke), 1.6))
            if abs(tx) >= half_w - 1.0:
                edge_x = bx if tx < 0.0 else (bx + bw)
                painter.drawLine(int(tx), int(ty), int(edge_x), int(ty))
            else:
                edge_y = by if ty < 0.0 else (by + bh)
                painter.drawLine(int(tx), int(ty), int(tx), int(edge_y))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(tp.symbol_pin))
            painter.drawEllipse(int(tx - 3), int(ty - 3), 6, 6)

            spec = pin_by_num.get(term.name)
            p_num_txt = term.name
            p_tag = (
                f"{p_num_txt}:{spec.name[:4]}"
                if (show_pin_names and spec is not None and spec.name)
                else p_num_txt
            )
            painter.setFont(pin_font)
            painter.setPen(QColor(tp.symbol_label))
            if abs(tx) >= half_w - 1.0:
                if tx < 0.0:
                    painter.drawText(
                        QRectF(bx + 3.0, ty - 7.0, bw * 0.44, 14.0),
                        int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                        p_tag,
                    )
                else:
                    painter.drawText(
                        QRectF(bx + bw * 0.56 - 3.0, ty - 7.0, bw * 0.44, 14.0),
                        int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                        p_tag,
                    )
            else:
                ty_box = (by + 2.0) if ty < 0.0 else (by + bh - 14.0)
                painter.drawText(
                    QRectF(tx - 16.0, ty_box, 32.0, 12.0),
                    int(Qt.AlignmentFlag.AlignCenter),
                    p_tag,
                )

        font = QFont("Segoe UI", 6 if n_pins > 16 else 7)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(tp.symbol_label))
        painter.drawText(
            QRectF(bx + 18.0, by + 6.0, max(20.0, bw - 36.0), max(14.0, bh - 12.0)),
            int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap),
            self._defn.name,
        )
        painter.restore()
        painter.end()


class NewCustomChipDialog(QDialog):
    """Configure Custom Chip name, package style, and pinout table with live preview."""

    def __init__(
        self,
        *,
        definition: CustomChipDefinition | None = None,
        theme: ThemeMode = ThemeMode.DARK,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._base_def: CustomChipDefinition | None = (
            copy.deepcopy(definition) if definition is not None else None
        )
        self._built_def: CustomChipDefinition | None = None
        self._syncing_table: bool = False
        self.setWindowTitle(
            f"Edit Pinout — {definition.name}"
            if definition is not None
            else "New Custom Chip"
        )
        self.setMinimumSize(680, 440)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(10)

        main_row = QHBoxLayout()
        main_row.setSpacing(12)
        outer.addLayout(main_row, 1)

        left_col = QVBoxLayout()
        left_col.setSpacing(8)
        main_row.addLayout(left_col, 1)

        form = QFormLayout()
        form.setSpacing(6)
        self.name_edit = QLineEdit(
            definition.name if definition is not None else "MyCustomIC",
            self,
        )
        self.name_edit.setObjectName("custom_chip_name_edit")
        form.addRow("Chip Name:", self.name_edit)

        self.desc_edit = QLineEdit(
            definition.description if definition is not None else "",
            self,
        )
        self.desc_edit.setPlaceholderText("Optional summary / datasheet note")
        form.addRow("Description:", self.desc_edit)

        self.style_combo = QComboBox(self)
        self.style_combo.setObjectName("custom_chip_style_combo")
        self.style_combo.addItem("Standard DIP", "dip")
        self.style_combo.addItem("Custom 4-Sided", "custom")
        if definition is not None:
            idx = self.style_combo.findData(definition.package_style)
            if idx >= 0:
                self.style_combo.setCurrentIndex(idx)
        form.addRow("Package Style:", self.style_combo)

        pin_cfg_row = QHBoxLayout()
        pin_cfg_row.setSpacing(4)
        self.pin_count_spin = QSpinBox(self)
        self.pin_count_spin.setObjectName("custom_chip_pin_count")
        self.pin_count_spin.setRange(2, 40)
        init_pins = (
            list(definition.sorted_pins())
            if definition is not None and definition.pins
            else list(make_default_dip_pins(4))
        )
        self.pin_count_spin.setValue(len(init_pins))
        pin_cfg_row.addWidget(self.pin_count_spin)
        self.preset_buttons: list[QPushButton] = []
        for preset_n in (4, 6, 8, 14, 16):
            pbtn = QPushButton(f"{preset_n}p", self)
            fm = pbtn.fontMetrics()
            pbtn.setMinimumWidth(max(44, fm.horizontalAdvance(pbtn.text()) + 20))
            pbtn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            pbtn.setStyleSheet("padding: 3px 8px;")
            pbtn.clicked.connect(lambda _c=False, n=preset_n: self._apply_pin_count_preset(n))
            pin_cfg_row.addWidget(pbtn)
            self.preset_buttons.append(pbtn)
        pin_cfg_row.addStretch(1)
        form.addRow("Pin Count:", pin_cfg_row)
        left_col.addLayout(form)

        self.pin_table = QTableWidget(0, 3, self)
        self.pin_table.setObjectName("custom_chip_pin_table")
        self.pin_table.setHorizontalHeaderLabels(["Pin #", "Name", "Edge Side"])
        self.pin_table.verticalHeader().setVisible(False)
        hdr = self.pin_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        left_col.addWidget(self.pin_table, 1)

        tbl_btns = QHBoxLayout()
        self.btn_add_pin = QPushButton("+ Add Pin", self)
        self.btn_remove_pin = QPushButton("- Remove Pin", self)
        self.btn_auto_dip = QPushButton("Auto-Number DIP", self)
        tbl_btns.addWidget(self.btn_add_pin)
        tbl_btns.addWidget(self.btn_remove_pin)
        tbl_btns.addWidget(self.btn_auto_dip)
        tbl_btns.addStretch(1)
        left_col.addLayout(tbl_btns)

        self.reposition_wired_cb: QCheckBox | None = None
        if self._base_def is not None:
            self.reposition_wired_cb = QCheckBox(
                "Reposition wired pins to match preview", self
            )
            self.reposition_wired_cb.setChecked(False)
            self.reposition_wired_cb.setToolTip(
                "When unchecked, existing wired pins keep their schematic positions "
                "while new/unwired pins align symmetrically."
            )
            left_col.addWidget(self.reposition_wired_cb)

        right_col = QVBoxLayout()
        right_col.addWidget(QLabel("Package Preview:", self))
        self.preview_widget = _MiniChipPreviewWidget(theme=theme, parent=self)
        right_col.addWidget(self.preview_widget, 1)
        main_row.addLayout(right_col)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText(
                "Update Pinout" if definition is not None else "Create & Edit Internals"
            )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

        self._load_pins_into_table(init_pins)
        self.name_edit.textChanged.connect(self._refresh_preview)
        self.style_combo.currentIndexChanged.connect(self._on_style_changed)
        self.pin_count_spin.valueChanged.connect(self._apply_pin_count_preset)
        self.pin_table.cellChanged.connect(lambda _r, _c: self._refresh_preview())
        self.btn_add_pin.clicked.connect(self._on_add_pin)
        self.btn_remove_pin.clicked.connect(self._on_remove_pin)
        self.btn_auto_dip.clicked.connect(self._on_auto_dip)
        self._refresh_preview()

    def _load_pins_into_table(self, pins: list[ChipPinSpec] | tuple[ChipPinSpec, ...]) -> None:
        self._syncing_table = True
        try:
            self.pin_table.setRowCount(len(pins))
            for r_idx, spec in enumerate(pins):
                self.pin_table.setItem(r_idx, 0, QTableWidgetItem(str(spec.pin_number)))
                self.pin_table.setItem(r_idx, 1, QTableWidgetItem(spec.name))
                side_cb = QComboBox(self.pin_table)
                for s in VALID_CHIP_PIN_SIDES:
                    side_cb.addItem(s, s)
                s_idx = side_cb.findData(spec.side)
                if s_idx >= 0:
                    side_cb.setCurrentIndex(s_idx)
                side_cb.currentIndexChanged.connect(lambda _i: self._refresh_preview())
                self.pin_table.setCellWidget(r_idx, 2, side_cb)
        finally:
            self._syncing_table = False

    def _collect_pins_lenient(self) -> list[ChipPinSpec]:
        pins: list[ChipPinSpec] = []
        used: set[int] = set()
        for r in range(self.pin_table.rowCount()):
            p_item = self.pin_table.item(r, 0)
            n_item = self.pin_table.item(r, 1)
            side_cb = self.pin_table.cellWidget(r, 2)
            try:
                pnum = max(1, int(p_item.text().strip())) if p_item else (r + 1)
            except ValueError:
                pnum = r + 1
            while pnum in used:
                pnum += 1
            used.add(pnum)
            pname = (n_item.text().strip() if n_item else "") or f"P{pnum}"
            side = (
                str(side_cb.currentData())
                if isinstance(side_cb, QComboBox)
                else ("left" if r < (self.pin_table.rowCount() + 1) // 2 else "right")
            )
            pins.append(ChipPinSpec(pin_number=pnum, name=pname, side=side, order=r))
        return pins

    def should_reposition_wired_pins(self) -> bool:
        """Return True if wired pins should be moved to match the preview on update."""
        return bool(self.reposition_wired_cb is not None and self.reposition_wired_cb.isChecked())

    def _on_style_changed(self) -> None:
        if self._syncing_table:
            return
        style = str(self.style_combo.currentData() or "dip").lower()
        if style == "dip":
            cur = self._collect_pins_lenient()
            changed = False
            n_left = (len(cur) + 1) // 2
            reassigned: list[ChipPinSpec] = []
            for idx, p in enumerate(cur):
                new_side = p.side
                if p.side not in ("left", "right"):
                    new_side = "left" if idx < n_left else "right"
                    changed = True
                reassigned.append(
                    ChipPinSpec(pin_number=p.pin_number, name=p.name, side=new_side, order=idx)
                )
            if changed:
                self._load_pins_into_table(reassigned)
        self._refresh_preview()

    def _apply_pin_count_preset(self, count: int) -> None:
        if self._syncing_table:
            return
        target_count = max(2, min(40, int(count)))
        cur_pins = self._collect_pins_lenient()

        if self._base_def is not None and cur_pins:
            # Preserve existing pin numbers, names, and Edge Sides when resizing
            if target_count <= len(cur_pins):
                merged = list(cur_pins[:target_count])
            else:
                merged = list(cur_pins)
                next_num = max((p.pin_number for p in merged), default=0) + 1
                target_left = (target_count + 1) // 2
                n_left = sum(1 for p in merged if p.side == "left")
                n_right = sum(1 for p in merged if p.side == "right")
                needed = target_count - len(merged)
                for _ in range(needed):
                    if n_left < target_left:
                        side = "left"
                        order = n_left
                        n_left += 1
                    else:
                        side = "right"
                        order = n_right
                        n_right += 1
                    merged.append(
                        ChipPinSpec(
                            pin_number=next_num,
                            name=f"P{next_num}",
                            side=side,
                            order=order,
                        )
                    )
                    next_num += 1
        else:
            by_num = {p.pin_number: p.name for p in cur_pins}
            default_pins = list(make_default_dip_pins(target_count))
            merged = [
                ChipPinSpec(
                    pin_number=dp.pin_number,
                    name=by_num.get(dp.pin_number, dp.name),
                    side=dp.side,
                    order=dp.order,
                )
                for dp in default_pins
            ]

        self._syncing_table = True
        try:
            self.pin_count_spin.setValue(target_count)
        finally:
            self._syncing_table = False
        self._load_pins_into_table(merged)
        self._refresh_preview()

    def _on_add_pin(self) -> None:
        cur = self._collect_pins_lenient()
        next_num = max((p.pin_number for p in cur), default=0) + 1
        cur.append(ChipPinSpec(pin_number=next_num, name=f"P{next_num}", side="right", order=len(cur)))
        self._syncing_table = True
        try:
            self.pin_count_spin.setValue(max(2, min(40, len(cur))))
        finally:
            self._syncing_table = False
        self._load_pins_into_table(cur)
        self._refresh_preview()

    def _on_remove_pin(self) -> None:
        if self.pin_table.rowCount() <= 2:
            return
        row = self.pin_table.currentRow()
        if row < 0:
            row = self.pin_table.rowCount() - 1
        cur = self._collect_pins_lenient()
        if 0 <= row < len(cur):
            cur.pop(row)
        self._syncing_table = True
        try:
            self.pin_count_spin.setValue(max(2, min(40, len(cur))))
        finally:
            self._syncing_table = False
        self._load_pins_into_table(cur)
        self._refresh_preview()

    def _on_auto_dip(self) -> None:
        cur = self._collect_pins_lenient()
        dip = list(make_default_dip_pins(len(cur)))
        re_named = [
            ChipPinSpec(
                pin_number=d.pin_number,
                name=cur[idx].name if idx < len(cur) else d.name,
                side=d.side,
                order=d.order,
            )
            for idx, d in enumerate(dip)
        ]
        self._load_pins_into_table(re_named)
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        if self._syncing_table:
            return
        name = self.name_edit.text().strip() or "CustomIC"
        style = str(self.style_combo.currentData() or "dip")
        pins = tuple(self._collect_pins_lenient())
        preview_def = CustomChipDefinition(
            chip_id=slugify_chip_id(name),
            name=name,
            description=self.desc_edit.text().strip(),
            package_style=style,
            pins=pins,
        )
        self.preview_widget.set_preview(preview_def)

    def _build_validated_definition(self) -> CustomChipDefinition:
        name = self.name_edit.text().strip()
        if not name:
            raise ValueError("Chip Name cannot be empty.")
        if self.pin_table.rowCount() < 2:
            raise ValueError("A custom chip requires at least 2 pins.")
        seen_nums: set[int] = set()
        pins: list[ChipPinSpec] = []
        for r in range(self.pin_table.rowCount()):
            p_item = self.pin_table.item(r, 0)
            n_item = self.pin_table.item(r, 1)
            side_cb = self.pin_table.cellWidget(r, 2)
            raw_p = p_item.text().strip() if p_item else ""
            try:
                pnum = int(raw_p)
            except ValueError as exc:
                raise ValueError(f"Row {r + 1}: Pin # must be a positive integer.") from exc
            if pnum < 1:
                raise ValueError(f"Row {r + 1}: Pin # must be >= 1.")
            if pnum in seen_nums:
                raise ValueError(f"Duplicate Pin #{pnum} in pinout table.")
            seen_nums.add(pnum)
            pname = (n_item.text().strip() if n_item else "") or f"P{pnum}"
            side = str(side_cb.currentData()) if isinstance(side_cb, QComboBox) else "left"
            pins.append(ChipPinSpec(pin_number=pnum, name=pname, side=side, order=r))

        internal_data: dict[str, Any] = (
            copy.deepcopy(self._base_def.internal_circuit_data)
            if self._base_def is not None and self._base_def.internal_circuit_data
            else {
                "format": "circuitsim",
                "schema_version": 2,
                "components": [],
                "junctions": [],
                "wires": [],
            }
        )
        chip_id = (
            self._base_def.chip_id
            if self._base_def is not None
            else slugify_chip_id(name)
        )
        return CustomChipDefinition(
            chip_id=chip_id,
            name=name,
            description=self.desc_edit.text().strip(),
            package_style=str(self.style_combo.currentData() or "dip"),
            pins=tuple(sorted(pins, key=lambda p: p.pin_number)),
            internal_circuit_data=internal_data,
        )

    def _on_accept(self) -> None:
        try:
            self._built_def = self._build_validated_definition()
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid Pinout", str(exc))
            return
        self.accept()

    def build_definition(self) -> CustomChipDefinition:
        """Build and return the configured `CustomChipDefinition`."""
        if self._built_def is not None:
            return copy.deepcopy(self._built_def)
        return self._build_validated_definition()


class PackageSelectionAsChipDialog(QDialog):
    """Compact confirmation dialog for `"Package Selection as Custom Chip..."`."""

    def __init__(
        self,
        initial_plan: object,
        *,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Package Selection as Custom Chip")
        self.setMinimumWidth(440)
        self._plan = initial_plan
        defn = getattr(initial_plan, "definition", None)

        root = QVBoxLayout(self)
        root.setSpacing(8)
        form = QFormLayout()
        root.addLayout(form)

        self.name_edit = QLineEdit(
            getattr(defn, "name", "SubcircuitIC") if defn else "SubcircuitIC",
            self,
        )
        form.addRow("Chip Name:", self.name_edit)

        self.desc_edit = QLineEdit(
            getattr(defn, "description", "") if defn else "",
            self,
        )
        self.desc_edit.setPlaceholderText("Optional description")
        form.addRow("Description:", self.desc_edit)

        self.style_combo = QComboBox(self)
        self.style_combo.addItem("Standard DIP", "dip")
        self.style_combo.addItem("Custom 4-Sided", "custom")
        form.addRow("Package Style:", self.style_combo)

        pins = list(defn.sorted_pins()) if defn is not None else []
        root.addWidget(QLabel(f"Detected Boundary Pins ({len(pins)}):", self))
        self.pin_table = QTableWidget(len(pins), 3, self)
        self.pin_table.setHorizontalHeaderLabels(["Pin #", "Pin Name", "Side"])
        self.pin_table.verticalHeader().setVisible(False)
        hdr = self.pin_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        for r_idx, spec in enumerate(pins):
            num_item = QTableWidgetItem(str(spec.pin_number))
            num_item.setFlags(num_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            side_item = QTableWidgetItem(spec.side)
            side_item.setFlags(side_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.pin_table.setItem(r_idx, 0, num_item)
            self.pin_table.setItem(r_idx, 1, QTableWidgetItem(spec.name))
            self.pin_table.setItem(r_idx, 2, side_item)
        self.pin_table.setMaximumHeight(180)
        root.addWidget(self.pin_table)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("Package Selection")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _on_accept(self) -> None:
        if not self.name_edit.text().strip():
            QMessageBox.warning(self, "Invalid Name", "Chip Name cannot be empty.")
            return
        self.accept()

    def chip_name(self) -> str:
        return self.name_edit.text().strip() or "SubcircuitIC"

    def description_text(self) -> str:
        return self.desc_edit.text().strip()

    def package_style(self) -> str:
        return str(self.style_combo.currentData() or "dip")

    def pin_name_overrides(self) -> dict[int, str]:
        overrides: dict[int, str] = {}
        for r in range(self.pin_table.rowCount()):
            n_item = self.pin_table.item(r, 0)
            lbl_item = self.pin_table.item(r, 1)
            if n_item and lbl_item:
                try:
                    pnum = int(n_item.text().strip())
                except ValueError:
                    continue
                pname = lbl_item.text().strip()
                if pname:
                    overrides[pnum] = pname
        return overrides
