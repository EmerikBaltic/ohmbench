"""Phase T verification: Modern UI Overhaul (Midnight & Classic light) + UX & Stability Polish."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture(autouse=True)
def isolated_user_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    user_root = tmp_path / "ohmbench_user"
    (user_root / "parts").mkdir(parents=True, exist_ok=True)
    (user_root / "chips").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(user_root))
    monkeypatch.setenv("OHMBENCH_DATA_DIR", str(user_root))
    return user_root


def test_t0_phase_t_scaffolding(qapp: QApplication, isolated_user_data_dir: Path) -> None:
    """T0: Offscreen Qt fixture and isolated user dir are ready."""
    assert qapp is not None
    assert isolated_user_data_dir.is_dir()


def test_t4_all_components_editable_params_and_reset_state_safety() -> None:
    """T4: Every registered component exposes valid parameters and survives reset_state/edge cases."""
    from circuitsim.components.chip_pin import ChipPin
    from circuitsim.components.custom_chip import CustomChip, ChipPinSpec, CustomChipDefinition
    from circuitsim.components.factory import KNOWN_COMPONENT_TYPES, create_default_component_model
    from circuitsim.components.sequential import Counter4Bit

    for idx, ctype in enumerate(KNOWN_COMPONENT_TYPES, start=1):
        comp = create_default_component_model(ctype, f"U_AUDIT_{idx}")
        params = comp.get_editable_parameters()
        for p in params:
            val = comp.get_parameter_value(p.key)
            assert val is not None, f"{ctype}.{p.key} returned None"
        comp.reset_state()

    # CustomChip + ChipPin sanity
    cp = ChipPin("CP1", "n1", pin_number=1, pin_name="IN", side="left")
    for p in cp.get_editable_parameters():
        assert cp.get_parameter_value(p.key) is not None
    cp.reset_state()

    defn = CustomChipDefinition(
        chip_id="audit_chip",
        name="AUDIT_CHIP",
        pins=[
            ChipPinSpec(pin_number=1, name="A", side="left"),
            ChipPinSpec(pin_number=2, name="Y", side="right"),
        ],
    )
    cc = CustomChip("IC1", defn, nodes=("n1", "n2"))
    for p in cc.get_editable_parameters():
        assert cc.get_parameter_value(p.key) is not None
    cc.reset_state()

    # Counter4Bit float-count edge case resilience
    cnt = Counter4Bit("CTR1", "clk", "rst", "q0", "q1", "q2", "q3")
    cnt.count = 3.7  # type: ignore[assignment]
    cnt.initial_count = 2.4  # type: ignore[assignment]
    _ = cnt._sync_outputs()
    _ = cnt.display_value
    cnt.step_sequential({"clk": 5.0, "rst": 0.0})
    cnt.reset_state()
    assert cnt.count == 2


def test_t4_bulk_delete_undo_redo_no_wire_graph_error(
    qapp: QApplication, tmp_path: Path
) -> None:
    """T4: Selecting/deleting multiple wired parts and running undo/redo repeatedly never raises WireGraphError."""
    from PySide6.QtCore import QPointF
    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.settings import AppSettings

    win = MainWindow(settings=AppSettings(data_dir=tmp_path / "app_data"))
    try:
        win.show()
        qapp.processEvents()
        sc = win.circuit_scene

        v1 = sc.place_new_component("dc_voltage", QPointF(-120.0, 0.0))
        r1 = sc.place_new_component("resistor", QPointF(0.0, -40.0))
        r2 = sc.place_new_component("resistor", QPointF(0.0, 40.0))
        g1 = sc.place_new_component("ground", QPointF(-120.0, 80.0))

        t_vp = v1.terminal_scene_positions_px()["pos"]
        t_vn = v1.terminal_scene_positions_px()["neg"]
        t_r1a = r1.terminal_scene_positions_px()["a"]
        t_r1b = r1.terminal_scene_positions_px()["b"]
        t_r2a = r2.terminal_scene_positions_px()["a"]
        t_g = g1.terminal_scene_positions_px()["gnd"]

        sc.add_wire([t_vp, t_r1a])
        sc.add_wire([t_r1b, t_r2a])
        sc.add_wire([t_vn, t_g])
        qapp.processEvents()

        # Delete R1 & R2, inspect, undo/redo 3x rapidly
        sc.clearSelection()
        r1.setSelected(True)
        r2.setSelected(True)
        assert sc.delete_selected(detach_unselected_wires=True)
        qapp.processEvents()
        win._update_info_panel(v1)

        for _ in range(3):
            sc.undo_stack.undo()
            qapp.processEvents()
            win._update_info_panel(r1)
            sc.undo_stack.redo()
            qapp.processEvents()
            win._update_info_panel(v1)

        conn = sc.extract_connectivity_result()
        assert conn is not None
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._is_closing = True
        win.close()
        qapp.processEvents()
