"""Phase N regression suite: Palette dedup, PiP instruments, Net Labels & Notes, DSO FFT/THD, Monte Carlo & E12/E24, Hover Probe & Circuit Doctor."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_n0_phase_n_scaffolding(qapp: QApplication) -> None:
    assert qapp is not None


def test_n1_palette_has_zero_duplicate_component_types(qapp: QApplication) -> None:
    from collections import Counter

    from PySide6.QtCore import Qt

    from circuitsim.app.palette_dock import (
        CATEGORY_ORDER,
        COMPONENT_ORDER_IN_CATEGORY,
        ComponentPaletteWidget,
    )
    from circuitsim.canvas.symbol_renderer import SymbolLibrary
    from circuitsim.dialogs.quick_place_dialog import QuickPlaceDialog

    # 1. Static category map has zero duplicate component IDs
    static_counts: Counter[str] = Counter()
    for cat in CATEGORY_ORDER:
        for cid in COMPONENT_ORDER_IN_CATEGORY.get(cat, ()):
            static_counts[cid] += 1
    dupes_static = {k: v for k, v in static_counts.items() if v > 1}
    assert not dupes_static, f"Duplicate IDs in COMPONENT_ORDER_IN_CATEGORY: {dupes_static}"

    # 2. Live ComponentPaletteWidget tree has zero duplicate component IDs across all categories
    lib = SymbolLibrary()
    palette = ComponentPaletteWidget(lib)
    try:
        cat_by_id: dict[str, list[str]] = {}
        for i in range(palette.tree.topLevelItemCount()):
            cat_item = palette.tree.topLevelItem(i)
            cat_name = cat_item.text(0)
            if cat_name == "My Custom Parts":
                continue
            for j in range(cat_item.childCount()):
                cid = str(cat_item.child(j).data(0, Qt.ItemDataRole.UserRole))
                cat_by_id.setdefault(cid, []).append(cat_name)

        dupes_tree = {cid: cats for cid, cats in cat_by_id.items() if len(cats) != 1}
        assert not dupes_tree, f"Duplicate IDs in live palette tree: {dupes_tree}"
        assert cat_by_id["function_generator"] == ["Instruments"]
        assert cat_by_id["logic_probe"] == ["Instruments"]
        assert cat_by_id["opamp"] == ["Active"]
        for semi_id in ("npn_bjt", "pnp_bjt", "nmos", "pmos"):
            assert cat_by_id[semi_id] == ["Semiconductors"]
    finally:
        palette.close()

    # 3. QuickPlaceDialog built-in catalog also has zero duplicates
    qp = QuickPlaceDialog(lib)
    try:
        qp_ids = [cid for cid, _disp, _cat, _blob in qp._entries if not cid.startswith("custom:")]
        assert len(qp_ids) == len(set(qp_ids))
        assert set(qp_ids) == set(cat_by_id.keys())
    finally:
        qp.close()

