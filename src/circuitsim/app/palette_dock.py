"""Left-side Component Palette dock with search filter, categories, and drag-and-drop."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QMimeData, QPoint, QPointF, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QDrag, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.themes import ThemeMode, get_theme_palette, resolve_theme_mode
from circuitsim.canvas.symbol_renderer import SymbolLibrary
from circuitsim.canvas.view import MIME_COMPONENT_ID

CATEGORY_ORDER: tuple[str, ...] = (
    "Sources",
    "Passive",
    "Switches",
    "Semiconductors",
    "Active",
    "Logic Gates",
    "Digital",
    "Mixed-Signal",
    "Loads",
    "Instruments",
)

# Explicit component ordering within each category (matching Section 3.1 of spec)
COMPONENT_ORDER_IN_CATEGORY: dict[str, tuple[str, ...]] = {
    "Sources": ("dc_voltage", "ac_voltage", "wav_voltage", "dc_current", "ground", "net_label"),
    "Passive": (
        "resistor",
        "capacitor",
        "inductor",
        "potentiometer",
        "transformer",
        "center_tap_transformer",
    ),
    "Switches": ("switch", "push_button", "spdt_switch", "spdt_relay", "fuse"),
    "Semiconductors": ("diode", "zener_diode", "led", "npn_bjt", "pnp_bjt", "nmos", "pmos"),
    "Active": ("opamp",),
    "Logic Gates": (
        "gate_not",
        "gate_and",
        "gate_or",
        "gate_nand",
        "gate_nor",
        "gate_xor",
        "gate_xnor",
    ),
    "Digital": ("d_flipflop", "jk_flipflop", "counter_4bit", "seven_seg_display"),
    "Mixed-Signal": ("ne555", "comparator", "mcu"),
    "Loads": ("lightbulb", "dc_motor", "buzzer"),
    "Instruments": ("voltmeter", "ammeter", "oscilloscope", "function_generator", "rlc_meter", "logic_probe"),
}


class _PaletteTreeWidget(QTreeWidget):
    """Tree widget starting a `QDrag` with `MIME_COMPONENT_ID` when a part is dragged."""

    def __init__(self, symbol_library: SymbolLibrary, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.symbol_library: SymbolLibrary = symbol_library
        self.theme: ThemeMode = ThemeMode.DARK
        self.setHeaderHidden(True)
        self.setIconSize(QSize(40, 22))
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setAnimated(True)
        self.setIndentation(12)
        self.setUniformRowHeights(False)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setMinimumHeight(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def startDrag(self, supported_actions: Qt.DropAction) -> None:
        _ = supported_actions
        item = self.currentItem()
        if item is None:
            return
        comp_id = item.data(0, Qt.ItemDataRole.UserRole)
        if not comp_id:
            return

        mime = QMimeData()
        mime.setData(MIME_COMPONENT_ID, QByteArray(str(comp_id).encode("utf-8")))

        drag = QDrag(self)
        drag.setMimeData(mime)
        icon_id = str(comp_id)
        parent_pal = self.parent()
        if icon_id.startswith("chip:"):
            chip_id = icon_id.removeprefix("chip:")
            chip_lib = getattr(parent_pal, "chip_library", None)
            defn = chip_lib.get_chip(chip_id) if chip_lib is not None else None
            if defn is not None:
                icon = self.symbol_library.create_custom_chip_palette_icon(
                    defn, theme=self.theme, size=(80, 40)
                )
            else:
                icon = self.symbol_library.create_palette_icon(
                    "custom_chip", theme=self.theme, size=(80, 40)
                )
        else:
            if icon_id.startswith("partdb:"):
                parts_tok = icon_id.removeprefix("partdb:").split(":", 1)
                icon_id = parts_tok[0].strip() if parts_tok else "resistor"
            elif icon_id.startswith("custom:"):
                user_lib = getattr(parent_pal, "user_library", None)
                icon_id = "custom_macro"
                if user_lib is not None:
                    entry = user_lib.get_part(str(comp_id).removeprefix("custom:"))
                    if entry is not None and entry.kind == "preset" and entry.base_component_type:
                        icon_id = entry.base_component_type
            icon = self.symbol_library.create_palette_icon(
                icon_id, theme=self.theme, size=(80, 40)
            )
        pixmap = icon.pixmap(80, 40)
        drag.setPixmap(pixmap)
        drag.setHotSpot(pixmap.rect().center())
        drag.exec(Qt.DropAction.CopyAction)


class ComponentPaletteWidget(QWidget):
    """Component palette containing a search bar and categorized draggable parts."""

    component_activated = Signal(str)  # Emits component_id on double-click
    new_custom_chip_requested = Signal()
    edit_custom_chip_requested = Signal(str)
    duplicate_custom_chip_requested = Signal(str)
    export_custom_chip_requested = Signal(str)
    import_custom_chip_requested = Signal()
    import_spice_subckt_requested = Signal()
    delete_custom_chip_requested = Signal(str)

    def __init__(
        self,
        symbol_library: SymbolLibrary,
        *,
        theme: ThemeMode = ThemeMode.DARK,
        user_library: object | None = None,
        chip_library: object | None = None,
        part_database: object | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.symbol_library: SymbolLibrary = symbol_library
        self.theme: ThemeMode = theme
        self.user_library: object | None = user_library
        self.chip_library: object | None = chip_library
        self.part_database: object | None = part_database
        self._part_search_group: QTreeWidgetItem | None = None
        self._chip_edit_mode: bool = False
        self._saved_expanded_states: dict[str, bool] | None = None
        self.setMinimumHeight(0)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search parts")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._apply_search_filter)
        layout.addWidget(self.search_input)

        # Keep compatibility references without taking vertical space in the sidebar
        self.btn_expand_all = QPushButton("Expand All", self)
        self.btn_expand_all.hide()
        self.btn_expand_all.clicked.connect(self.expand_all)
        self.btn_collapse_all = QPushButton("Collapse All", self)
        self.btn_collapse_all.hide()
        self.btn_collapse_all.clicked.connect(self.collapse_all)

        self.tree = _PaletteTreeWidget(symbol_library, self)
        self.tree.theme = theme
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._on_tree_context_menu)
        layout.addWidget(self.tree, 1)

        self._populate_tree()

    def expand_all(self) -> None:
        """Expand every category in the component palette tree."""
        self.tree.expandAll()

    def collapse_all(self) -> None:
        """Collapse every category in the component palette tree."""
        self.tree.collapseAll()

    def set_theme(self, theme: ThemeMode | str) -> None:
        """Rebuild palette icons for the active theme."""
        resolved = resolve_theme_mode(theme)
        self.theme = resolved
        self.tree.theme = resolved
        self._populate_tree()
        self._apply_search_filter(self.search_input.text())

    def set_user_library(self, user_library: object | None) -> None:
        """Attach a `UserLibraryStore` and refresh the `My Custom Parts` section."""
        self.user_library = user_library
        self.refresh_custom_parts()

    def refresh_custom_parts(self) -> None:
        """Rebuild the tree so `My Custom Parts` reflects saved presets and macros."""
        self._populate_tree()
        self._apply_search_filter(self.search_input.text())

    def set_chip_library(self, chip_library: object | None) -> None:
        """Attach a `CustomChipLibrary` and refresh the `Custom Chips` section."""
        self.chip_library = chip_library
        self.refresh_custom_chips()

    def refresh_custom_chips(self) -> None:
        """Rebuild the tree so `Custom Chips` reflects `.ohmchip.json` library items."""
        self._populate_tree()
        self._apply_search_filter(self.search_input.text())

    def set_chip_edit_mode(self, active: bool) -> None:
        """Reveal `"Chip Pin"` tool ONLY while editing a Custom Chip schematic."""
        flag = bool(active)
        if self._chip_edit_mode != flag:
            self._chip_edit_mode = flag
            self._populate_tree()
            self._apply_search_filter(self.search_input.text())

    def _get_part_database(self) -> object | None:
        if self.part_database is None:
            try:
                from circuitsim.components.part_database import get_default_part_database

                self.part_database = get_default_part_database()
            except Exception:
                return None
        return self.part_database

    def _populate_tree(self) -> None:
        self._part_search_group = None
        self.tree.clear()
        catalog = self.symbol_library.metadata_catalog
        tp = get_theme_palette(self.theme)
        cat_brush = QColor(tp.accent)
        cat_font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)

        if self._chip_edit_mode and "chip_pin" in catalog:
            pin_meta = catalog["chip_pin"]
            pin_cat = QTreeWidgetItem(self.tree, ["Chip Edit Tools"])
            pin_cat.setForeground(0, cat_brush)
            pin_cat.setFont(0, cat_font)
            pin_cat.setFlags(Qt.ItemFlag.ItemIsEnabled)
            pin_cat.setSizeHint(0, QSize(0, 26))
            pin_cat.setExpanded(True)
            pin_item = QTreeWidgetItem(pin_cat, [pin_meta.display_name])
            pin_item.setData(0, Qt.ItemDataRole.UserRole, "chip_pin")
            pin_item.setSizeHint(0, QSize(0, 30))
            pin_item.setToolTip(
                0,
                "External Package Pin (Chip Pin) — Drag into the subcircuit to expose a named chip pin.",
            )
            pin_item.setIcon(
                0,
                self.symbol_library.create_palette_icon(
                    "chip_pin", theme=self.theme, size=(40, 22)
                ),
            )

        if self.user_library is not None and hasattr(self.user_library, "list_parts"):
            custom_entries = list(self.user_library.list_parts())  # type: ignore[attr-defined]
            cat_item = QTreeWidgetItem(self.tree, ["My Custom Parts"])
            cat_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            cat_item.setSizeHint(0, QSize(0, 26))
            cat_item.setExpanded(True)
            for entry in custom_entries:
                comp_role = f"custom:{entry.part_id}"
                part_item = QTreeWidgetItem(cat_item, [entry.name])
                part_item.setData(0, Qt.ItemDataRole.UserRole, comp_role)
                part_item.setSizeHint(0, QSize(0, 30))
                kind_lbl = "Macro" if entry.kind == "macro" else f"Preset ({entry.base_component_type})"
                tip = f"{entry.name} [{kind_lbl}]"
                if entry.description:
                    tip += f"\n{entry.description}"
                tip += "\nDrag onto the canvas or double-click to place at center."
                part_item.setToolTip(0, tip)
                icon_id = (
                    entry.base_component_type
                    if (entry.kind == "preset" and entry.base_component_type in catalog)
                    else "custom_macro"
                )
                part_item.setIcon(
                    0,
                    self.symbol_library.create_palette_icon(
                        icon_id, theme=self.theme, size=(40, 22)
                    ),
                )

        grouped: dict[str, list[str]] = {cat: [] for cat in CATEGORY_ORDER}
        for comp_id, meta in catalog.items():
            if comp_id == "chip_pin":
                continue
            grouped.setdefault(meta.category, []).append(comp_id)

        for category, comp_ids in grouped.items():
            if not comp_ids:
                continue
            preferred = COMPONENT_ORDER_IN_CATEGORY.get(category, ())
            comp_ids.sort(
                key=lambda cid: (
                    preferred.index(cid) if cid in preferred else 999,
                    cid,
                )
            )
            cat_item = QTreeWidgetItem(self.tree, [category])
            cat_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            cat_item.setForeground(0, cat_brush)
            cat_item.setFont(0, cat_font)
            cat_item.setSizeHint(0, QSize(0, 26))
            cat_item.setExpanded(True)

            for comp_id in comp_ids:
                meta = catalog[comp_id]
                part_item = QTreeWidgetItem(cat_item, [meta.display_name])
                part_item.setData(0, Qt.ItemDataRole.UserRole, comp_id)
                part_item.setSizeHint(0, QSize(0, 30))
                if comp_id == "net_label":
                    tip_txt = (
                        "Net Label (Virtual Wire) — Connects all labels sharing the same name "
                        "without drawing wires. Double-click to rename."
                    )
                else:
                    tip_txt = (
                        f"{meta.display_name} ({comp_id})\n"
                        "Drag onto the canvas or double-click to place at center."
                    )
                part_item.setToolTip(0, tip_txt)
                part_item.setIcon(
                    0,
                    self.symbol_library.create_palette_icon(
                        comp_id, theme=self.theme, size=(40, 22)
                    ),
                )

        if self.chip_library is not None and hasattr(self.chip_library, "list_chips"):
            chips = list(self.chip_library.list_chips())  # type: ignore[attr-defined]
            chip_cat = QTreeWidgetItem(self.tree, ["Custom Chips"])
            chip_cat.setFlags(Qt.ItemFlag.ItemIsEnabled)
            chip_cat.setForeground(0, cat_brush)
            chip_cat.setFont(0, cat_font)
            chip_cat.setSizeHint(0, QSize(0, 26))
            chip_cat.setExpanded(True)
            for defn in chips:
                role_id = f"chip:{defn.chip_id}"
                is_spice = getattr(defn, "backend", "ohmbench") == "spice_subckt"
                label_txt = f"{defn.name} ({len(defn.pins)}p{' · SPICE' if is_spice else ''})"
                chip_item = QTreeWidgetItem(
                    chip_cat, [label_txt]
                )
                chip_item.setData(0, Qt.ItemDataRole.UserRole, role_id)
                chip_item.setSizeHint(0, QSize(0, 30))
                backend_tag = "SPICE .SUBCKT" if is_spice else defn.package_style.upper()
                tip = f"{defn.name} [{backend_tag}, {len(defn.pins)} pins]"
                if defn.description:
                    tip += f"\n{defn.description}"
                tip += "\nDrag onto canvas or double-click to place; right-click to edit."
                chip_item.setToolTip(0, tip)
                chip_item.setIcon(
                    0,
                    self.symbol_library.create_custom_chip_palette_icon(
                        defn, theme=self.theme, size=(40, 22)
                    ),
                )

        self.tree.expandAll()

    def _on_tree_context_menu(self, pos: QPoint) -> None:
        item = self.tree.itemAt(pos)
        menu = QMenu(self)
        act_exp_all = QAction("Expand All Categories", menu)
        act_exp_all.triggered.connect(self.expand_all)
        menu.addAction(act_exp_all)
        act_col_all = QAction("Collapse All Categories", menu)
        act_col_all.triggered.connect(self.collapse_all)
        menu.addAction(act_col_all)

        if item is None:
            menu.exec(self.tree.viewport().mapToGlobal(pos))
            return
        role = str(item.data(0, Qt.ItemDataRole.UserRole) or "")
        is_chip_item = role.startswith("chip:")
        is_chip_header = item.parent() is None and item.text(0) == "Custom Chips"
        if not is_chip_item and not is_chip_header:
            menu.exec(self.tree.viewport().mapToGlobal(pos))
            return
        menu.addSeparator()
        act_new = QAction("+ New Custom Chip...", menu)
        act_new.triggered.connect(self.new_custom_chip_requested.emit)
        menu.addAction(act_new)
        act_imp = QAction("Import .ohmchip.json...", menu)
        act_imp.triggered.connect(self.import_custom_chip_requested.emit)
        menu.addAction(act_imp)
        act_imp_subckt = QAction("Import SPICE .SUBCKT Chip...", menu)
        act_imp_subckt.triggered.connect(self.import_spice_subckt_requested.emit)
        menu.addAction(act_imp_subckt)
        if is_chip_item:
            chip_id = role.removeprefix("chip:")
            menu.addSeparator()
            act_edit = QAction("Edit Chip", menu)
            act_edit.triggered.connect(
                lambda _c=False, cid=chip_id: self.edit_custom_chip_requested.emit(cid)
            )
            menu.addAction(act_edit)
            act_dup = QAction("Duplicate", menu)
            act_dup.triggered.connect(
                lambda _c=False, cid=chip_id: self.duplicate_custom_chip_requested.emit(cid)
            )
            menu.addAction(act_dup)
            act_exp = QAction("Export .ohmchip.json...", menu)
            act_exp.triggered.connect(
                lambda _c=False, cid=chip_id: self.export_custom_chip_requested.emit(cid)
            )
            menu.addAction(act_exp)
            if self.chip_library is not None and hasattr(self.chip_library, "has_user_chip"):
                is_user = bool(self.chip_library.has_user_chip(chip_id))  # type: ignore[attr-defined]
                if is_user:
                    act_del = QAction("Delete", menu)
                    act_del.triggered.connect(
                        lambda _c=False, cid=chip_id: self.delete_custom_chip_requested.emit(cid)
                    )
                    menu.addAction(act_del)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _remove_part_search_group(self) -> None:
        if self._part_search_group is not None:
            idx = self.tree.indexOfTopLevelItem(self._part_search_group)
            if idx >= 0:
                self.tree.takeTopLevelItem(idx)
            self._part_search_group = None

    def _apply_search_filter(self, query: str) -> None:
        needle = query.strip().lower()
        self._remove_part_search_group()
        if needle and self._saved_expanded_states is None:
            self._saved_expanded_states = {
                self.tree.topLevelItem(i).text(0): self.tree.topLevelItem(i).isExpanded()
                for i in range(self.tree.topLevelItemCount())
                if self.tree.topLevelItem(i) is not None
            }

        for i in range(self.tree.topLevelItemCount()):
            cat_item = self.tree.topLevelItem(i)
            if cat_item is None:
                continue
            cat_name = cat_item.text(0).lower()
            visible_children = 0
            for j in range(cat_item.childCount()):
                child = cat_item.child(j)
                if child is None:
                    continue
                comp_id = str(child.data(0, Qt.ItemDataRole.UserRole) or "").lower()
                label = child.text(0).lower()
                tip_txt = child.toolTip(0).lower()
                matches = (
                    not needle
                    or needle in label
                    or needle in comp_id
                    or needle in cat_name
                    or needle in tip_txt
                )
                child.setHidden(not matches)
                if matches:
                    visible_children += 1
            cat_item.setHidden(visible_children == 0)
            if needle and visible_children > 0:
                cat_item.setExpanded(True)

        if needle:
            db = self._get_part_database()
            if db is not None and hasattr(db, "list_parts"):
                try:
                    hits = list(db.list_parts(query=needle))[:15]  # type: ignore[attr-defined]
                except Exception:
                    hits = []
                if hits:
                    tp = get_theme_palette(self.theme)
                    cat_brush = QColor(tp.accent)
                    cat_font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
                    grp = QTreeWidgetItem(self.tree, ["Part Catalog Matches"])
                    grp.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    grp.setForeground(0, cat_brush)
                    grp.setFont(0, cat_font)
                    grp.setSizeHint(0, QSize(0, 26))
                    grp.setExpanded(True)
                    catalog = self.symbol_library.metadata_catalog
                    for rec in hits:
                        tok = f"partdb:{rec.component_type}:{rec.part_number}"
                        item = QTreeWidgetItem(
                            grp, [f"{rec.part_number} ({rec.type_display_name})"]
                        )
                        item.setData(0, Qt.ItemDataRole.UserRole, tok)
                        item.setSizeHint(0, QSize(0, 30))
                        spec = rec.key_spec_text()
                        item.setToolTip(
                            0,
                            f"{rec.part_number} — {rec.summary or rec.type_display_name}\n"
                            f"Package: {rec.package or '—'} | {spec}\n"
                            "Drag onto canvas or double-click to place.",
                        )
                        icon_cid = rec.component_type if rec.component_type in catalog else "resistor"
                        item.setIcon(
                            0,
                            self.symbol_library.create_palette_icon(
                                icon_cid, theme=self.theme, size=(40, 22)
                            ),
                        )
                    self._part_search_group = grp

        if not needle and self._saved_expanded_states is not None:
            for i in range(self.tree.topLevelItemCount()):
                cat_item = self.tree.topLevelItem(i)
                if cat_item is None:
                    continue
                cat_item.setExpanded(self._saved_expanded_states.get(cat_item.text(0), True))
            self._saved_expanded_states = None

    def _on_item_double_clicked(self, item: QTreeWidgetItem, column: int) -> None:
        _ = column
        comp_id = item.data(0, Qt.ItemDataRole.UserRole)
        if comp_id:
            self.component_activated.emit(str(comp_id))
            _ = QPointF
