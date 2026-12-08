"""Spacebar Quick-Place searchable component picker popup."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from circuitsim.canvas.symbol_renderer import SymbolLibrary

_SEARCH_ALIASES: dict[str, str] = {
    "function_generator": "fg funcgen wave sine square triangle sawtooth generator",
    "rlc_meter": "rlc lcr impedance meter esr capacitance inductance resistance q d",
    "oscilloscope": "scope dso 1062 waveform",
    "potentiometer": "pot trim wiper divider",
    "ne555": "555 timer astable monostable",
    "logic_probe": "probe digital high low logic",
    "gate_not": "inverter not",
    "gate_nand": "nand logic gate",
    "gate_and": "and logic gate",
    "gate_or": "or logic gate",
    "gate_nor": "nor logic gate",
    "gate_xor": "xor logic gate",
    "gate_xnor": "xnor logic gate",
    "dc_voltage": "battery vdc supply source",
    "ac_voltage": "vac sine source",
    "net_label": "net label port vcc vdd vout vin clk data flag tag",
    "push_button": "button momentary pb no nc tactile switch",
    "spdt_switch": "spdt toggle switch 3-pin single pole double throw",
    "spdt_relay": "relay coil switch",
    "center_tap_transformer": "center tap transformer ct full wave split secondary",
}


class QuickPlaceDialog(QDialog):
    """Compact searchable popup invoked via `Space` to place parts at the cursor."""

    def __init__(
        self,
        symbol_library: SymbolLibrary,
        *,
        user_library: Any = None,
        part_database: Any = None,
        chip_library: Any = None,
        include_chip_pin: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.symbol_library = symbol_library
        self.user_library = user_library
        self.part_database = part_database
        self.chip_library = chip_library
        self.include_chip_pin: bool = bool(include_chip_pin)
        self._entries: list[tuple[str, str, str, str]] = []  # (id, display, category, search_blob)
        self._match_keys: dict[str, str] = {}
        self._selected_id: str | None = None

        self.setWindowTitle("Quick Place Component")
        self.setMinimumSize(QSize(420, 380))

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        hint = QLabel("Type to filter built-in or custom parts, then press Enter to place:")
        root.addWidget(hint)

        self.search_input = QLineEdit(self)
        self.search_input.setObjectName("quick_place_search")
        self.search_input.setPlaceholderText("e.g. nand, resistor, BC547B, IRLZ44N, 555...")
        self.search_input.installEventFilter(self)
        root.addWidget(self.search_input)

        self.results_list = QListWidget(self)
        self.results_list.setObjectName("quick_place_results")
        self.results_list.setIconSize(QSize(32, 18))
        root.addWidget(self.results_list, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._load_catalog()
        self._populate_list("")

        self.search_input.textChanged.connect(self._populate_list)
        self.results_list.itemDoubleClicked.connect(lambda _it: self.accept())
        self.search_input.returnPressed.connect(self.accept)
        self.search_input.setFocus()

    def _load_catalog(self) -> None:
        self._entries.clear()
        self._match_keys.clear()
        if self.user_library is not None and hasattr(self.user_library, "list_parts"):
            for entry in self.user_library.list_parts():
                part_id = f"custom:{entry.part_id}"
                blob = " ".join(
                    (
                        entry.name,
                        entry.part_id,
                        entry.base_component_type,
                        entry.description,
                        "my custom parts",
                    )
                ).lower()
                self._entries.append((part_id, entry.name, "My Custom Parts", blob))
                self._match_keys[part_id] = entry.name.lower()

        for comp_id, meta in sorted(
            self.symbol_library.metadata_catalog.items(),
            key=lambda kv: (kv[1].display_name.lower(), kv[0]),
        ):
            if comp_id == "chip_pin" and not self.include_chip_pin:
                continue
            aliases = _SEARCH_ALIASES.get(comp_id, "")
            blob = f"{meta.display_name} {comp_id} {meta.category} {aliases}".lower()
            self._entries.append((comp_id, meta.display_name, meta.category, blob))
            self._match_keys[comp_id] = meta.display_name.lower()

        if self.part_database is not None and hasattr(self.part_database, "list_parts"):
            for rec in self.part_database.list_parts():
                tok = f"partdb:{rec.component_type}:{rec.part_number}"
                disp = f"{rec.part_number} — {rec.key_spec_text()}"
                cat = f"Part DB · {rec.type_display_name}"
                blob = " ".join(
                    (
                        rec.part_number,
                        rec.component_type,
                        rec.type_display_name,
                        rec.manufacturer,
                        rec.package,
                        rec.polarity_or_subtype,
                        rec.summary,
                        " ".join(rec.tags),
                        "part db datasheet",
                    )
                ).lower()
                self._entries.append((tok, disp, cat, blob))
                self._match_keys[tok] = rec.part_number.lower()

        if self.chip_library is not None and hasattr(self.chip_library, "list_chips"):
            for defn in self.chip_library.list_chips():
                tok = f"chip:{defn.chip_id}"
                is_spice = getattr(defn, "backend", "ohmbench") == "spice_subckt"
                disp = f"{defn.name} ({len(defn.pins)}-Pin {defn.package_style.upper()}{' · SPICE' if is_spice else ''})"
                pin_names = " ".join(p.name for p in defn.sorted_pins())
                blob = (
                    f"{defn.name} {defn.chip_id} {defn.description} {pin_names} "
                    f"custom chip ic subcircuit {'spice subckt ngspice' if is_spice else ''}"
                ).lower()
                self._entries.append((tok, disp, "Custom Chip", blob))
                self._match_keys[tok] = defn.name.lower()

    def _populate_list(self, query: str) -> None:
        needle = query.strip().lower()
        tokens = [tok for tok in needle.split() if tok]
        self.results_list.clear()

        matched: list[tuple[int, tuple[str, str, str, str]]] = []
        for entry in self._entries:
            comp_id, disp_name, category, blob = entry
            if tokens and not all(tok in blob for tok in tokens):
                continue
            match_key = self._match_keys.get(comp_id, disp_name.lower())
            if not needle:
                rank = 1 if comp_id.startswith("partdb:") else 0
            elif match_key == needle:
                rank = 0
            elif match_key.startswith(needle):
                rank = 1
            elif comp_id.startswith("partdb:"):
                rank = 3
            else:
                rank = 2
            matched.append((rank, entry))

        matched.sort(key=lambda pair: (pair[0], pair[1][1].lower()))
        visible = matched[:160] if not needle else matched[:200]
        for _rank, (comp_id, disp_name, category, _blob) in visible:
            badge = f"[{category}]"
            if comp_id.startswith("chip:"):
                badge = "[Custom Chip]"
            elif comp_id.startswith("partdb:"):
                badge = f"[Part DB · {category.removeprefix('Part DB · ')}]"
            item = QListWidgetItem(f"{disp_name}  {badge}  ({comp_id})")
            item.setData(Qt.ItemDataRole.UserRole, comp_id)
            icon_id = comp_id
            if comp_id.startswith("chip:") and self.chip_library is not None and hasattr(self.symbol_library, "create_custom_chip_palette_icon"):
                defn = self.chip_library.get_chip(comp_id.removeprefix("chip:"))
                if defn is not None:
                    item.setIcon(
                        self.symbol_library.create_custom_chip_palette_icon(
                            defn, size=(32, 18)
                        )
                    )
                    self.results_list.addItem(item)
                    continue
            if comp_id.startswith("partdb:"):
                parts = comp_id.split(":", 2)
                if len(parts) == 3:
                    icon_id = parts[1]
            elif comp_id.startswith("custom:") and self.user_library is not None:
                entry = self.user_library.get_part(comp_id.removeprefix("custom:"))
                if entry is not None and entry.base_component_type:
                    icon_id = entry.base_component_type
                else:
                    icon_id = "opamp"
            if icon_id in self.symbol_library.metadata_catalog:
                item.setIcon(self.symbol_library.create_palette_icon(icon_id, size=(32, 18)))
            self.results_list.addItem(item)

        if self.results_list.count() > 0:
            self.results_list.setCurrentRow(0)

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        if watched is self.search_input and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self.results_list.count() > 0:
                cur = self.results_list.currentRow()
                nxt = (
                    min(self.results_list.count() - 1, cur + 1)
                    if key == Qt.Key.Key_Down
                    else max(0, cur - 1)
                )
                self.results_list.setCurrentRow(nxt)
                return True
        return super().eventFilter(watched, event)

    def accept(self) -> None:
        cur = self.results_list.currentItem()
        if cur is not None:
            self._selected_id = str(cur.data(Qt.ItemDataRole.UserRole))
        elif self.results_list.count() > 0:
            self._selected_id = str(self.results_list.item(0).data(Qt.ItemDataRole.UserRole))
        else:
            self._selected_id = None
        super().accept()

    def selected_component_id(self) -> str | None:
        cur = self.results_list.currentItem()
        if self._selected_id is not None:
            return self._selected_id
        if cur is not None:
            return str(cur.data(Qt.ItemDataRole.UserRole))
        return None
