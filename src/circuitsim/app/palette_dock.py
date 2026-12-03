"""Left-side Component Palette dock with search filter, categories, and drag-and-drop."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QMimeData, QPointF, QSize, Qt, Signal
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.themes import ThemeMode, resolve_theme_mode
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
    "Loads": ("lightbulb",),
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
        if icon_id.startswith("custom:"):
            parent_pal = self.parent()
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

    def __init__(
        self,
        symbol_library: SymbolLibrary,
        *,
        theme: ThemeMode = ThemeMode.DARK,
        user_library: object | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.symbol_library: SymbolLibrary = symbol_library
        self.theme: ThemeMode = theme
        self.user_library: object | None = user_library
        self._saved_expanded_states: dict[str, bool] | None = None
        self.setMinimumHeight(0)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search components (e.g. NPN, Op-Amp, 555)...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._apply_search_filter)
        layout.addWidget(self.search_input)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(4)
        self.btn_expand_all = QPushButton("Expand All", self)
        self.btn_expand_all.setToolTip("Expand all component categories")
        self.btn_expand_all.clicked.connect(self.expand_all)
        self.btn_collapse_all = QPushButton("Collapse All", self)
        self.btn_collapse_all.setToolTip("Collapse all component categories")
        self.btn_collapse_all.clicked.connect(self.collapse_all)
        btn_row.addWidget(self.btn_expand_all)
        btn_row.addWidget(self.btn_collapse_all)
        layout.addLayout(btn_row)

        self.tree = _PaletteTreeWidget(symbol_library, self)
        self.tree.theme = theme
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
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

    def _populate_tree(self) -> None:
        self.tree.clear()
        catalog = self.symbol_library.metadata_catalog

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

        self.tree.expandAll()

    def _apply_search_filter(self, query: str) -> None:
        needle = query.strip().lower()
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
                matches = (
                    not needle
                    or needle in label
                    or needle in comp_id
                    or needle in cat_name
                )
                child.setHidden(not matches)
                if matches:
                    visible_children += 1
            cat_item.setHidden(visible_children == 0)
            if needle and visible_children > 0:
                cat_item.setExpanded(True)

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
