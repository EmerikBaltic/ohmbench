"""Phase Q regression suite: extensible JSON Part Database + SOA, SPICE .model importer & Part Picker, CustomChip core/flattening/SPICE .SUBCKT, canvas rendering & .circ embedding, Chip Designer edit mode & Package Selection."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture()
def isolated_user_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate `OHMBENCH_USER_DATA_DIR` cleanly inside `tmp_path` so real %APPDATA% is untouched."""
    user_root = tmp_path / "ohmbench_user"
    (user_root / "parts").mkdir(parents=True, exist_ok=True)
    (user_root / "chips").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(user_root))
    return user_root


def test_q0_phase_q_scaffolding(qapp: QApplication, isolated_user_data_dir: Path) -> None:
    """Q0: Verify offscreen Qt scaffolding and user-dir isolation work cleanly."""
    assert qapp is not None
    assert isolated_user_data_dir.is_dir()
    assert os.environ.get("OHMBENCH_USER_DATA_DIR") == str(isolated_user_data_dir)


def test_q1_part_database_loads_140_plus_parts_validates_all_params_and_user_extensibility(
    tmp_path: Path,
) -> None:
    """Q1: Load 140+ US/EU parts, validate every parameter, user save/import/export/delete, and SOA stress."""
    from circuitsim.components import DCVoltageSource, Ground, NPNBJT, Resistor
    from circuitsim.components.factory import create_default_component_model
    from circuitsim.components.part_database import PartDatabase, PartRecord
    from circuitsim.engine import MNASolver, evaluate_component_stress
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.stress import StressLevel

    parts_dir = tmp_path / "parts"
    db = PartDatabase(user_dir=parts_dir)
    all_parts = db.list_parts()
    assert len(all_parts) >= 140

    # Verify US & EU coverage across all 6 families
    for expected_pn in (
        "BC547B",
        "BD139",
        "BZX55C5V1",
        "2N2222A",
        "IRLZ44N",
        "1N5819",
        "TL072",
        "Red 5mm",
        "LM393",
    ):
        assert db.get_part(expected_pn) is not None, f"Missing built-in part {expected_pn}"

    # Every single part applies cleanly without unknown parameters
    for idx, rec in enumerate(all_parts):
        comp = create_default_component_model(rec.component_type, f"DUT_{idx}")
        editable_keys = {p.key for p in comp.get_editable_parameters()}
        assert set(rec.parameters).issubset(editable_keys), (
            f"Unknown param keys on {rec.part_number}: {set(rec.parameters) - editable_keys}"
        )
        db.apply_part_to_component(comp, rec)
        expected_model = str(rec.extra_attrs.get("model_name", rec.part_number))
        assert getattr(comp, "model_name", "") == expected_model
        assert comp.ratings, f"Missing ratings on {rec.part_number}"

    # User extensibility: save, reload, export, import, delete
    custom_rec = PartRecord(
        part_number="MY_CUSTOM_NPN",
        component_type="npn_bjt",
        category="Semiconductors",
        manufacturer="LabCustom",
        package="TO-92",
        polarity_or_subtype="Custom High-Beta NPN",
        summary="Custom test transistor",
        tags=("custom", "npn"),
        parameters={"beta_f": 420.0, "beta_r": 5.0, "i_s": 1e-14, "v_af": 95.0, "max_power_w": 0.6},
        ratings={"v_ceo": 50.0, "v_max": 50.0, "i_c_max": 0.4, "i_max": 0.4, "p_max": 0.6},
    )
    saved_path = db.save_user_part(custom_rec)
    assert saved_path.is_file()

    db_reloaded = PartDatabase(user_dir=parts_dir)
    loaded_rec = db_reloaded.get_part("MY_CUSTOM_NPN", "npn_bjt")
    assert loaded_rec is not None
    assert loaded_rec.source == "user"
    assert loaded_rec.parameters["beta_f"] == pytest.approx(420.0)

    exported_path = tmp_path / "exported_pack.json"
    db_reloaded.export_parts_json([loaded_rec], exported_path)
    assert exported_path.is_file()
    assert db_reloaded.delete_user_part("MY_CUSTOM_NPN", "npn_bjt") is True
    assert db_reloaded.get_part("MY_CUSTOM_NPN", "npn_bjt") is None

    imported = db_reloaded.import_parts_json(exported_path)
    assert len(imported) == 1
    assert db_reloaded.get_part("MY_CUSTOM_NPN", "npn_bjt") is not None
    assert db_reloaded.delete_user_part("MY_CUSTOM_NPN", "npn_bjt") is True

    # SOA stress integration: 300 mA through BC547B (i_c_max = 0.1 A) vs BD139 (i_c_max = 1.5 A)
    def _run_bjt_stress(part_num: str):
        c = Circuit()
        c.add(Ground("GND1", "0"))
        c.add(DCVoltageSource("VCC", "vcc", "0", voltage=5.0))
        c.add(DCVoltageSource("VBB", "vbb", "0", voltage=5.0))
        c.add(Resistor("RC", "vcc", "c", resistance=15.0))
        c.add(Resistor("RB", "vbb", "b", resistance=1000.0))
        q = NPNBJT("Q1", "b", "c", "0")
        rec = db.get_part(part_num, "npn_bjt")
        assert rec is not None
        db.apply_part_to_component(q, rec)
        c.add(q)
        res = MNASolver(c).solve_dc()
        assert abs(q.i_c) > 0.25
        return evaluate_component_stress(c, res)["Q1"]

    rep_small = _run_bjt_stress("BC547B")
    rep_power = _run_bjt_stress("BD139")
    assert rep_small.level == StressLevel.OVERLOAD
    assert rep_power.level == StressLevel.NORMAL


def test_q2_spice_model_importer_picker_dialog_and_quick_place_integration(
    qapp: QApplication, tmp_path: Path, isolated_user_data_dir: Path
) -> None:
    """Q2: Parse SPICE .model cards, filter & import via PickPartDialog, and place from QuickPlaceDialog."""
    from PySide6.QtWidgets import QDialog
    from circuitsim.canvas.scene import CircuitScene
    from circuitsim.canvas.symbol_renderer import SymbolLibrary
    from circuitsim.components.bjt import NPNBJT
    from circuitsim.components.part_database import PartDatabase
    from circuitsim.dialogs.part_picker_dialog import PickPartDialog
    from circuitsim.dialogs.quick_edit_dialog import QuickValueDialog
    from circuitsim.dialogs.quick_place_dialog import QuickPlaceDialog
    from circuitsim.io.spice_model_importer import parse_spice_model_text, parse_spice_number

    assert parse_spice_number("1e-14") == pytest.approx(1e-14)
    assert parse_spice_number("200u") == pytest.approx(200e-6)
    assert parse_spice_number("1.5meg") == pytest.approx(1.5e6)

    spice_snippet = """
    * Sample SPICE models with multi-line continuations
    .model 2N5551 NPN(IS=1.8e-14 BF=180 VAF=120
    + BR=4)
    .model 1N4733A D(IS=1e-12 N=1.2 RS=7 BV=5.1 IBV=5m)
    .model IRF540_CUSTOM NMOS(VTO=3.5 KP=20 LAMBDA=15m)
    .model BS250_SPICE PMOS(VTO=-3.2 KP=0.5)
    """
    parsed = parse_spice_model_text(spice_snippet)
    assert len(parsed) == 4
    by_name = {r.part_number: r for r in parsed}
    assert by_name["2N5551"].component_type == "npn_bjt"
    assert by_name["2N5551"].parameters["beta_f"] == pytest.approx(180.0)
    assert by_name["1N4733A"].component_type == "zener_diode"
    assert by_name["1N4733A"].parameters["v_z"] == pytest.approx(5.1)
    assert by_name["IRF540_CUSTOM"].component_type == "nmos"
    assert by_name["IRF540_CUSTOM"].parameters["v_th"] == pytest.approx(3.5)
    assert by_name["IRF540_CUSTOM"].parameters["lambda_"] == pytest.approx(0.015)
    assert by_name["BS250_SPICE"].component_type == "pmos"
    assert by_name["BS250_SPICE"].parameters["v_th"] == pytest.approx(-3.2)

    parts_dir = tmp_path / "q2_parts"
    db = PartDatabase(user_dir=parts_dir)
    dlg = PickPartDialog(part_database=db)
    dlg.search_input.setText("IRLZ44N")
    assert dlg.table.rowCount() >= 1
    assert dlg.select_part("IRLZ44N", "nmos")
    dlg.accept()
    picked = dlg.selected_part()
    assert picked is not None and picked.part_number == "IRLZ44N"

    imported = dlg.import_spice_text(".model 2N5551_USER NPN(IS=2e-14 BF=210 VAF=110)")
    assert len(imported) == 1
    db_check = PartDatabase(user_dir=parts_dir)
    assert db_check.get_part("2N5551_USER", "npn_bjt") is not None

    # QuickValueDialog "Browse Part Database..." + QuickPlaceDialog integration
    lib = SymbolLibrary()
    scene = CircuitScene(lib)
    scene.part_database = db
    qp = QuickPlaceDialog(lib, part_database=db)
    qp.search_input.setText("BC547B")
    assert qp.results_list.count() >= 1
    qp.accept()
    chosen_tok = qp.selected_component_id()
    assert chosen_tok == "partdb:npn_bjt:BC547B"

    placed_item = scene.place_new_component(chosen_tok, scene.sceneRect().center())
    assert placed_item is not None
    assert isinstance(placed_item.component, NPNBJT)
    assert placed_item.component.model_name == "BC547B"
    assert placed_item.component.beta_f == pytest.approx(290.0)
    assert placed_item.component.ratings.get("i_c_max") == pytest.approx(0.1)

    qed = QuickValueDialog(placed_item.component, scene=scene, part_database=db)
    assert qed.btn_browse_part_db is not None
    pn2222 = db.get_part("2N2222A", "npn_bjt")
    assert pn2222 is not None
    qed.apply_part_record(pn2222)
    collected, err = qed.validate_inputs()
    assert err is None and collected is not None
    assert collected["model_name"] == "2N2222A"
    assert scene.edit_component_parameters(placed_item, collected)
    assert placed_item.component.model_name == "2N2222A"
    assert placed_item.component.beta_f == pytest.approx(200.0)
    scene.undo_stack.undo()
    assert placed_item.component.model_name == "BC547B"
    qed.close()
    dlg.close()
    qp.close()
    scene.shutdown_scene()
    assert QDialog is not None


def _make_divider_chip_def(chip_id: str = "rdiv_4pin", r_top: float = 1000.0, r_bot: float = 1000.0):
    from circuitsim.components.custom_chip import ChipPinSpec, CustomChipDefinition

    return CustomChipDefinition(
        chip_id=chip_id,
        name="ResDivider",
        description="2:1 Resistive Divider",
        package_style="dip",
        pins=(
            ChipPinSpec(1, "IN", "left", 0),
            ChipPinSpec(2, "GND", "left", 1),
            ChipPinSpec(3, "NC", "right", 1),
            ChipPinSpec(4, "OUT", "right", 0),
        ),
        internal_circuit_data={
            "format": "circuitsim",
            "schema_version": 2,
            "components": [
                {"type": "chip_pin", "name": "PIN1", "label": "IN", "show_value": True, "center_px": [-140, -40], "rotation_deg": 180, "flipped_h": False, "parameters": {"pin_number": 1, "pin_order": 0}, "settings": {"pin_name": "IN", "side": "left"}},
                {"type": "chip_pin", "name": "PIN2", "label": "GND", "show_value": True, "center_px": [-140, 40], "rotation_deg": 180, "flipped_h": False, "parameters": {"pin_number": 2, "pin_order": 1}, "settings": {"pin_name": "GND", "side": "left"}},
                {"type": "chip_pin", "name": "PIN3", "label": "NC", "show_value": True, "center_px": [140, 60], "rotation_deg": 0, "flipped_h": False, "parameters": {"pin_number": 3, "pin_order": 1}, "settings": {"pin_name": "NC", "side": "right"}},
                {"type": "chip_pin", "name": "PIN4", "label": "OUT", "show_value": True, "center_px": [140, -40], "rotation_deg": 0, "flipped_h": False, "parameters": {"pin_number": 4, "pin_order": 0}, "settings": {"pin_name": "OUT", "side": "right"}},
                {"type": "resistor", "name": "R1", "label": "R1", "show_value": True, "center_px": [-40, -40], "rotation_deg": 0, "flipped_h": False, "parameters": {"resistance": r_top}, "settings": {}},
                {"type": "resistor", "name": "R2", "label": "R2", "show_value": True, "center_px": [40, 40], "rotation_deg": 180, "flipped_h": False, "parameters": {"resistance": r_bot}, "settings": {}},
            ],
            "junctions": [{"id": "J1", "x": 40, "y": -40}],
            "wires": [
                {"id": "W1", "end_a": {"kind": "terminal", "component": "PIN1", "terminal": "p"}, "end_b": {"kind": "terminal", "component": "R1", "terminal": "a"}, "hints": []},
                {"id": "W2", "end_a": {"kind": "terminal", "component": "R1", "terminal": "b"}, "end_b": {"kind": "junction", "id": "J1"}, "hints": []},
                {"id": "W3", "end_a": {"kind": "junction", "id": "J1"}, "end_b": {"kind": "terminal", "component": "PIN4", "terminal": "p"}, "hints": []},
                {"id": "W4", "end_a": {"kind": "junction", "id": "J1"}, "end_b": {"kind": "terminal", "component": "R2", "terminal": "a"}, "hints": []},
                {"id": "W5", "end_a": {"kind": "terminal", "component": "R2", "terminal": "b"}, "end_b": {"kind": "terminal", "component": "PIN2", "terminal": "p"}, "hints": []},
            ],
        },
    )


def test_q3_custom_chip_flattening_nesting_ac_rlc_and_cycle_guard(
    tmp_path: Path, isolated_user_data_dir: Path
) -> None:
    """Q3: Test CustomChip library, showcase ICs, multi-instance flattening, nesting, cycle guard, AC/RLC, and SPICE .SUBCKT."""
    from circuitsim.components import (
        CustomChip,
        DCVoltageSource,
        Ground,
        RLCMeter,
        Resistor,
    )
    from circuitsim.components.custom_chip import ChipPinSpec, CustomChipDefinition
    from circuitsim.engine import MNASolver, measure_rlc_impedance, run_ac_sweep
    from circuitsim.engine.errors import SubcircuitCycleError
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.simulation_session import SimulationSession
    from circuitsim.io.chip_library import CustomChipLibrary
    from circuitsim.io.spice_export import export_to_spice_netlist

    lib = CustomChipLibrary(user_dir=tmp_path / "chips")
    chips = {c.chip_id: c for c in lib.list_chips()}
    assert "db107_bridge_4pin" in chips
    assert "opamp_gain2_8pin" in chips
    assert "half_adder_4pin" in chips

    # 1. Two independent divider instances on different voltage rails (DC + Transient + telemetry)
    div_def = _make_divider_chip_def()
    c_multi = Circuit()
    c_multi.add(Ground("GND1", "0"))
    c_multi.add(DCVoltageSource("V1", "in1", "0", voltage=10.0))
    c_multi.add(DCVoltageSource("V2", "in2", "0", voltage=6.0))
    u1 = CustomChip("U1", div_def, nodes=("in1", "0", "u1_nc", "out1"))
    u2 = CustomChip("U2", div_def, nodes=("in2", "0", "u2_nc", "out2"))
    c_multi.add(u1)
    c_multi.add(u2)
    c_multi.add(Resistor("RL1", "out1", "0", resistance=1e9))
    c_multi.add(Resistor("RL2", "out2", "0", resistance=1e9))

    solver_multi = MNASolver(c_multi)
    dc_multi = solver_multi.solve_dc()
    assert dc_multi.node_voltages["out1"] == pytest.approx(5.0, abs=1e-4)
    assert dc_multi.node_voltages["out2"] == pytest.approx(3.0, abs=1e-4)
    assert u1.pin_voltages["4"] == pytest.approx(5.0, abs=1e-4)
    assert u2.pin_voltages["4"] == pytest.approx(3.0, abs=1e-4)

    for _ in range(4):
        tr_res = solver_multi.step_transient(1e-4)
        assert tr_res.node_voltages["out1"] == pytest.approx(5.0, abs=1e-4)
        assert tr_res.node_voltages["out2"] == pytest.approx(3.0, abs=1e-4)

    # 2a. Showcase Chip 1: db107_bridge_4pin full-wave bridge rectifier
    c_br = Circuit()
    c_br.add(Ground("GND1", "0"))
    c_br.add(DCVoltageSource("VIN", "ac1", "ac2", voltage=10.0))
    c_br.add(DCVoltageSource("VREF", "ac2", "0", voltage=0.0))
    u_br = CustomChip("U_BR", chips["db107_bridge_4pin"], nodes=("ac1", "ac2", "0", "vpos"))
    c_br.add(u_br)
    c_br.add(Resistor("RL", "vpos", "0", resistance=1000.0))
    dc_br = MNASolver(c_br).solve_dc()
    assert 7.5 < dc_br.node_voltages["vpos"] < 9.5  # ~10V minus two 1N4007 drops

    # 2b. Showcase Chip 2: opamp_gain2_8pin (1V -> ~2V non-inverting)
    c_op = Circuit()
    c_op.add(Ground("GND1", "0"))
    c_op.add(DCVoltageSource("VIN", "vin", "0", voltage=1.0))
    u_op = CustomChip(
        "U_OP",
        chips["opamp_gain2_8pin"],
        nodes=("nc1", "vin", "0", "nc4", "nc5", "vout", "nc7", "nc8"),
    )
    c_op.add(u_op)
    c_op.add(Resistor("RL", "vout", "0", resistance=10_000.0))
    dc_op = MNASolver(c_op).solve_dc()
    assert dc_op.node_voltages["vout"] == pytest.approx(2.0, abs=1e-3)

    # 2c. Showcase Chip 3: half_adder_4pin full 4-row truth table
    for a_v, b_v, exp_sum, exp_carry in (
        (0.0, 0.0, 0.0, 0.0),
        (5.0, 0.0, 5.0, 0.0),
        (0.0, 5.0, 5.0, 0.0),
        (5.0, 5.0, 0.0, 5.0),
    ):
        c_ha = Circuit()
        c_ha.add(Ground("GND1", "0"))
        c_ha.add(DCVoltageSource("VA", "a", "0", voltage=a_v))
        c_ha.add(DCVoltageSource("VB", "b", "0", voltage=b_v))
        c_ha.add(CustomChip("U_HA", chips["half_adder_4pin"], nodes=("a", "b", "carry", "sum")))
        c_ha.add(Resistor("RC", "carry", "0", resistance=1e6))
        c_ha.add(Resistor("RS", "sum", "0", resistance=1e6))
        dc_ha = MNASolver(c_ha).solve_dc()
        assert dc_ha.node_voltages["sum"] == pytest.approx(exp_sum, abs=0.1)
        assert dc_ha.node_voltages["carry"] == pytest.approx(exp_carry, abs=0.1)

    # 3. Nested CustomChip (gain4 wraps two cascaded gain2 chips)
    gain4_def = CustomChipDefinition(
        chip_id="nested_gain4",
        name="Gain x4",
        package_style="dip",
        pins=(
            ChipPinSpec(1, "IN", "left", 0),
            ChipPinSpec(2, "GND", "left", 1),
            ChipPinSpec(3, "NC", "right", 1),
            ChipPinSpec(4, "OUT", "right", 0),
        ),
        internal_circuit_data={
            "format": "circuitsim",
            "schema_version": 2,
            "components": [
                {"type": "chip_pin", "name": "PIN1", "label": "IN", "show_value": True, "center_px": [-200, -40], "rotation_deg": 180, "flipped_h": False, "parameters": {"pin_number": 1, "pin_order": 0}, "settings": {"pin_name": "IN", "side": "left"}},
                {"type": "chip_pin", "name": "PIN2", "label": "GND", "show_value": True, "center_px": [-200, 40], "rotation_deg": 180, "flipped_h": False, "parameters": {"pin_number": 2, "pin_order": 1}, "settings": {"pin_name": "GND", "side": "left"}},
                {"type": "chip_pin", "name": "PIN3", "label": "NC", "show_value": True, "center_px": [200, 40], "rotation_deg": 0, "flipped_h": False, "parameters": {"pin_number": 3, "pin_order": 1}, "settings": {"pin_name": "NC", "side": "right"}},
                {"type": "chip_pin", "name": "PIN4", "label": "OUT", "show_value": True, "center_px": [200, -40], "rotation_deg": 0, "flipped_h": False, "parameters": {"pin_number": 4, "pin_order": 0}, "settings": {"pin_name": "OUT", "side": "right"}},
                {"type": "custom_chip", "name": "UA", "label": "UA", "show_value": True, "center_px": [-60, 0], "rotation_deg": 0, "flipped_h": False, "parameters": {}, "settings": {"chip_id": "opamp_gain2_8pin", "chip_definition": chips["opamp_gain2_8pin"].to_dict()}},
                {"type": "custom_chip", "name": "UB", "label": "UB", "show_value": True, "center_px": [60, 0], "rotation_deg": 0, "flipped_h": False, "parameters": {}, "settings": {"chip_id": "opamp_gain2_8pin", "chip_definition": chips["opamp_gain2_8pin"].to_dict()}},
            ],
            "junctions": [{"id": "JG", "x": -140, "y": 40}],
            "wires": [
                {"id": "W1", "end_a": {"kind": "terminal", "component": "PIN1", "terminal": "p"}, "end_b": {"kind": "terminal", "component": "UA", "terminal": "2"}, "hints": []},
                {"id": "W2", "end_a": {"kind": "terminal", "component": "PIN2", "terminal": "p"}, "end_b": {"kind": "junction", "id": "JG"}, "hints": []},
                {"id": "W3", "end_a": {"kind": "junction", "id": "JG"}, "end_b": {"kind": "terminal", "component": "UA", "terminal": "3"}, "hints": []},
                {"id": "W4", "end_a": {"kind": "junction", "id": "JG"}, "end_b": {"kind": "terminal", "component": "UB", "terminal": "3"}, "hints": []},
                {"id": "W5", "end_a": {"kind": "terminal", "component": "UA", "terminal": "6"}, "end_b": {"kind": "terminal", "component": "UB", "terminal": "2"}, "hints": []},
                {"id": "W6", "end_a": {"kind": "terminal", "component": "UB", "terminal": "6"}, "end_b": {"kind": "terminal", "component": "PIN4", "terminal": "p"}, "hints": []},
            ],
        },
    )
    c_nest = Circuit()
    c_nest.add(Ground("GND1", "0"))
    c_nest.add(DCVoltageSource("VIN", "vin", "0", voltage=1.0))
    c_nest.add(CustomChip("UG4", gain4_def, nodes=("vin", "0", "nc", "vout")))
    c_nest.add(Resistor("RL", "vout", "0", resistance=10_000.0))
    dc_nest = MNASolver(c_nest).solve_dc()
    assert dc_nest.node_voltages["vout"] == pytest.approx(4.0, abs=2e-3)

    # 4. Cycle guard (A -> B -> A) raises SubcircuitCycleError and converts to ProblemDiagnostic
    cyc_b = CustomChipDefinition(
        chip_id="cyc_b",
        name="CycleB",
        package_style="dip",
        pins=(ChipPinSpec(1, "A", "left", 0), ChipPinSpec(2, "B", "right", 0)),
        internal_circuit_data={
            "format": "circuitsim", "schema_version": 2,
            "components": [
                {"type": "chip_pin", "name": "PIN1", "label": "A", "show_value": True, "center_px": [-100, 0], "rotation_deg": 180, "flipped_h": False, "parameters": {"pin_number": 1, "pin_order": 0}, "settings": {"pin_name": "A", "side": "left"}},
                {"type": "chip_pin", "name": "PIN2", "label": "B", "show_value": True, "center_px": [100, 0], "rotation_deg": 0, "flipped_h": False, "parameters": {"pin_number": 2, "pin_order": 0}, "settings": {"pin_name": "B", "side": "right"}},
                {"type": "custom_chip", "name": "UA", "label": "UA", "show_value": True, "center_px": [0, 0], "rotation_deg": 0, "flipped_h": False, "parameters": {}, "settings": {"chip_id": "cyc_a"}},
            ],
            "junctions": [],
            "wires": [
                {"id": "W1", "end_a": {"kind": "terminal", "component": "PIN1", "terminal": "p"}, "end_b": {"kind": "terminal", "component": "UA", "terminal": "1"}, "hints": []},
                {"id": "W2", "end_a": {"kind": "terminal", "component": "UA", "terminal": "2"}, "end_b": {"kind": "terminal", "component": "PIN2", "terminal": "p"}, "hints": []},
            ],
        },
    )
    cyc_a = CustomChipDefinition(
        chip_id="cyc_a",
        name="CycleA",
        package_style="dip",
        pins=(ChipPinSpec(1, "A", "left", 0), ChipPinSpec(2, "B", "right", 0)),
        internal_circuit_data={
            "format": "circuitsim", "schema_version": 2,
            "components": [
                {"type": "chip_pin", "name": "PIN1", "label": "A", "show_value": True, "center_px": [-100, 0], "rotation_deg": 180, "flipped_h": False, "parameters": {"pin_number": 1, "pin_order": 0}, "settings": {"pin_name": "A", "side": "left"}},
                {"type": "chip_pin", "name": "PIN2", "label": "B", "show_value": True, "center_px": [100, 0], "rotation_deg": 0, "flipped_h": False, "parameters": {"pin_number": 2, "pin_order": 0}, "settings": {"pin_name": "B", "side": "right"}},
                {"type": "custom_chip", "name": "UB", "label": "UB", "show_value": True, "center_px": [0, 0], "rotation_deg": 0, "flipped_h": False, "parameters": {}, "settings": {"chip_id": "cyc_b"}},
            ],
            "junctions": [],
            "wires": [
                {"id": "W1", "end_a": {"kind": "terminal", "component": "PIN1", "terminal": "p"}, "end_b": {"kind": "terminal", "component": "UB", "terminal": "1"}, "hints": []},
                {"id": "W2", "end_a": {"kind": "terminal", "component": "UB", "terminal": "2"}, "end_b": {"kind": "terminal", "component": "PIN2", "terminal": "p"}, "hints": []},
            ],
        },
    )
    lib.save_user_chip(cyc_a)
    lib.save_user_chip(cyc_b)
    c_cyc = Circuit()
    c_cyc.chip_library = lib
    c_cyc.add(Ground("GND1", "0"))
    c_cyc.add(DCVoltageSource("V1", "a", "0", voltage=5.0))
    c_cyc.add(CustomChip("U1", cyc_a, nodes=("a", "0")))
    with pytest.raises(SubcircuitCycleError):
        c_cyc.flat_components()
    sess = SimulationSession(c_cyc)
    frame = sess.start()
    assert any(d.code == "subcircuit_cycle" for d in frame.diagnostics)

    # 5. AC Sweep & RLC impedance measurement on a custom series RC chip (1 kOhm + 1 uF)
    rc_def = CustomChipDefinition(
        chip_id="series_rc",
        name="SeriesRC",
        package_style="dip",
        pins=(ChipPinSpec(1, "A", "left", 0), ChipPinSpec(2, "B", "right", 0)),
        internal_circuit_data={
            "format": "circuitsim", "schema_version": 2,
            "components": [
                {"type": "chip_pin", "name": "PIN1", "label": "A", "show_value": True, "center_px": [-140, 0], "rotation_deg": 180, "flipped_h": False, "parameters": {"pin_number": 1, "pin_order": 0}, "settings": {"pin_name": "A", "side": "left"}},
                {"type": "chip_pin", "name": "PIN2", "label": "B", "show_value": True, "center_px": [140, 0], "rotation_deg": 0, "flipped_h": False, "parameters": {"pin_number": 2, "pin_order": 0}, "settings": {"pin_name": "B", "side": "right"}},
                {"type": "resistor", "name": "R1", "label": "R1", "show_value": True, "center_px": [-40, 0], "rotation_deg": 0, "flipped_h": False, "parameters": {"resistance": 1000.0}, "settings": {}},
                {"type": "capacitor", "name": "C1", "label": "C1", "show_value": True, "center_px": [40, 0], "rotation_deg": 0, "flipped_h": False, "parameters": {"capacitance": 1e-6, "initial_voltage": 0.0}, "settings": {}},
            ],
            "junctions": [],
            "wires": [
                {"id": "W1", "end_a": {"kind": "terminal", "component": "PIN1", "terminal": "p"}, "end_b": {"kind": "terminal", "component": "R1", "terminal": "a"}, "hints": []},
                {"id": "W2", "end_a": {"kind": "terminal", "component": "R1", "terminal": "b"}, "end_b": {"kind": "terminal", "component": "C1", "terminal": "a"}, "hints": []},
                {"id": "W3", "end_a": {"kind": "terminal", "component": "C1", "terminal": "b"}, "end_b": {"kind": "terminal", "component": "PIN2", "terminal": "p"}, "hints": []},
            ],
        },
    )
    c_rlc = Circuit()
    lcr = RLCMeter("LCR1", "hi", "lo", test_frequency_hz=1000.0)
    c_rlc.add(lcr)
    c_rlc.add(CustomChip("URC", rc_def, nodes=("hi", "lo")))
    meas = measure_rlc_impedance(c_rlc, lcr)
    assert meas.r_series_ohm == pytest.approx(1000.0, rel=1e-2)
    assert meas.c_series_f == pytest.approx(1e-6, rel=1e-2)

    c_ac = Circuit()
    c_ac.add(Ground("GND1", "0"))
    c_ac.add(DCVoltageSource("VAC", "in", "0", voltage=1.0))
    c_ac.add(CustomChip("UDIV", div_def, nodes=("in", "0", "nc", "out")))
    c_ac.add(Resistor("RL", "out", "0", resistance=1e9))
    ac_res = run_ac_sweep(c_ac, frequencies_hz=[100.0, 1000.0])
    assert abs(ac_res.node_phasors["out"][0]) == pytest.approx(0.5, abs=1e-3)

    # 6. Hierarchical SPICE export (.SUBCKT / .ENDS + XU1)
    spice_text = export_to_spice_netlist(c_multi, title="Hierarchy Check")
    assert ".SUBCKT RDIV_4PIN" in spice_text
    assert ".ENDS RDIV_4PIN" in spice_text
    assert "XU1" in spice_text
    assert "XU2" in spice_text


def test_q4_custom_chip_grid_snapped_rendering_palette_and_self_contained_circ(
    qapp: QApplication, tmp_path: Path, isolated_user_data_dir: Path
) -> None:
    """Q4: Verify CustomChip grid alignment, 6-theme 3x DPR palette icons, dynamic palette, inspector, and self-contained .circ."""
    import json
    from PySide6.QtCore import QPointF, QSize, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QSlider
    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.themes import THEME_ORDER
    from circuitsim.canvas.component_item import ComponentItem
    from circuitsim.canvas.scene import CircuitScene
    from circuitsim.canvas.symbol_geometry import build_custom_chip_metadata
    from circuitsim.canvas.symbol_renderer import SymbolLibrary
    from circuitsim.components.custom_chip import ChipPinSpec, CustomChip, CustomChipDefinition
    from circuitsim.engine import MNASolver
    from circuitsim.io.chip_library import CustomChipLibrary
    from circuitsim.wiring.serializer import load_document_v2, save_document_v2

    # 1. Exact grid snapping across DIP 4/8/14/16 and custom 4-sided chip under rotations & flips
    lib = SymbolLibrary()
    for n_pins in (4, 8, 14, 16):
        pins = tuple(
            ChipPinSpec(
                i,
                f"P{i}",
                "left" if i <= n_pins // 2 else "right",
                (i - 1) if i <= n_pins // 2 else (n_pins - i),
            )
            for i in range(1, n_pins + 1)
        )
        defn = CustomChipDefinition(chip_id=f"dip_{n_pins}", name=f"DIP{n_pins}", package_style="dip", pins=pins)
        chip = CustomChip("U1", defn)
        item = ComponentItem(chip, lib)
        item.setPos(QPointF(40.0, -60.0))
        for flipped in (False, True):
            item.set_flipped_h(flipped)
            for rot in (0, 90, 180, 270):
                item.set_rotation_deg(rot)
                tpos = item.terminal_scene_positions_px()
                assert len(tpos) == n_pins
                for px, py in tpos.values():
                    assert px % 20 == 0 and py % 20 == 0

    custom_4s = CustomChipDefinition(
        chip_id="custom_4s",
        name="Quad4Side",
        package_style="custom",
        pins=(
            ChipPinSpec(1, "L1", "left", 0),
            ChipPinSpec(2, "T1", "top", 0),
            ChipPinSpec(3, "R1", "right", 0),
            ChipPinSpec(4, "B1", "bottom", 0),
        ),
    )
    meta_4s = build_custom_chip_metadata(custom_4s)
    assert len(meta_4s.terminals) == 4
    item_4s = ComponentItem(CustomChip("U4", custom_4s), lib)
    item_4s.setPos(QPointF(100.0, 100.0))
    for px, py in item_4s.terminal_scene_positions_px().values():
        assert px % 20 == 0 and py % 20 == 0

    # 2. All 6 themes render crisp CustomChip paint + O2b 3x DPR palette icons with >= 9 px physical top/bottom margin
    div_def = _make_divider_chip_def(chip_id="user_div_portable")
    for mode in THEME_ORDER:
        item_t = ComponentItem(CustomChip("U1", div_def), lib, theme=mode)
        img_paint = QImage(220, 220, QImage.Format.Format_ARGB32_Premultiplied)
        img_paint.fill(Qt.GlobalColor.transparent)
        p = QPainter(img_paint)
        p.translate(110.0, 110.0)
        from PySide6.QtWidgets import QStyleOptionGraphicsItem

        item_t.paint(p, QStyleOptionGraphicsItem(), None)
        p.end()

        icon = lib.create_custom_chip_palette_icon(div_def, theme=mode, size=(40, 22))
        assert not icon.isNull()
        pm = icon.pixmap(QSize(40, 22), 3.0)
        assert pm.width() == 120 and pm.height() == 66
        qimg = pm.toImage()
        top_non_empty = next(
            (y for y in range(66) if any(qimg.pixelColor(x, y).alpha() > 0 for x in range(120))),
            66,
        )
        bot_non_empty = next(
            (y for y in range(65, -1, -1) if any(qimg.pixelColor(x, y).alpha() > 0 for x in range(120))),
            -1,
        )
        assert top_non_empty >= 9 and (65 - bot_non_empty) >= 9

    # 3. Dynamic palette ("Custom Chips" shown, "chip_pin" hidden, N1 built-ins unique) & Inspector ZERO QSlider
    win = MainWindow()
    try:
        tree = win.palette_widget.tree
        cat_names = [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]
        assert "Custom Chips" in cat_names
        assert "Chip Edit Tools" not in cat_names
        seen_builtins: dict[str, int] = {}
        for i in range(tree.topLevelItemCount()):
            cat_it = tree.topLevelItem(i)
            cname = cat_it.text(0)
            if cname in ("My Custom Parts", "Custom Chips"):
                continue
            for j in range(cat_it.childCount()):
                cid = str(cat_it.child(j).data(0, Qt.ItemDataRole.UserRole))
                assert cid != "chip_pin"
                seen_builtins[cid] = seen_builtins.get(cid, 0) + 1
        assert all(cnt == 1 for cnt in seen_builtins.values())

        assert not win.info_dock.findChildren(QSlider)
        assert not win.inspector_widget.findChildren(QSlider)

        win.chip_library.save_user_chip(div_def)
        win.palette_widget.refresh_custom_chips()
        placed_u = win.circuit_scene.place_new_component(
            "chip:user_div_portable", QPointF(0.0, 0.0)
        )
        assert placed_u is not None
        assert isinstance(placed_u.component, CustomChip)
        placed_u.component.pin_voltages = {"1": 10.0, "2": 0.0, "3": 0.0, "4": 5.0}
        placed_u.setSelected(True)
        win._update_info_panel(placed_u)
        assert not win.inspector_widget.chip_pin_table.isHidden()
        assert win.inspector_widget.chip_pin_table.rowCount() == 4
        assert win.inspector_widget.chip_pin_table.item(3, 2).text() == "5 V"
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._switch_modified = False
        win.close()

    # 4. Self-contained .circ embedding: save, delete .ohmchip.json from user_dir, reload & simulate!
    chip_lib_iso = CustomChipLibrary(user_dir=isolated_user_data_dir / "chips")
    chip_lib_iso.save_user_chip(div_def)
    sc = CircuitScene(lib)
    sc.chip_library = chip_lib_iso
    it_v = sc.place_new_component("dc_voltage", QPointF(-200.0, 0.0))
    it_g = sc.place_new_component("ground", QPointF(-200.0, 120.0))
    it_c = sc.place_new_component("chip:user_div_portable", QPointF(0.0, 0.0))
    assert it_v is not None and it_g is not None and it_c is not None
    it_v.component.set_parameter_value("dc_voltage", 10.0)
    v_terms = it_v.terminal_scene_positions_px()
    g_terms = it_g.terminal_scene_positions_px()
    c_terms = it_c.terminal_scene_positions_px()
    from circuitsim.wiring.model import TerminalRef

    sc.add_wire(TerminalRef(it_v.component.name, "pos"), TerminalRef(it_c.component.name, "1"))
    sc.add_wire(TerminalRef(it_v.component.name, "neg"), TerminalRef(it_g.component.name, "gnd"))
    sc.add_wire(TerminalRef(it_g.component.name, "gnd"), TerminalRef(it_c.component.name, "2"))

    circ_path = tmp_path / "self_contained_chip.circ"
    doc_v2 = sc.to_document_v2()
    save_document_v2(circ_path, doc_v2)
    sc.shutdown_scene()

    raw_saved = json.loads(circ_path.read_text(encoding="utf-8"))
    assert "custom_chips" in raw_saved
    assert "user_div_portable" in raw_saved["custom_chips"]

    # Delete user chip file completely before reloading .circ
    assert chip_lib_iso.delete_user_chip("user_div_portable") is True
    assert chip_lib_iso.get_chip("user_div_portable") is None

    reloaded = load_document_v2(circ_path)
    nl = reloaded.build_circuit()
    dc_reloaded = MNASolver(nl.circuit).solve_dc()
    u_reloaded = next(c for c in nl.circuit.components if isinstance(c, CustomChip))
    assert u_reloaded.pin_voltages["4"] == pytest.approx(5.0, abs=1e-4)
    _ = dc_reloaded


def test_q5_chip_designer_edit_mode_create_save_and_restore_parent_scene(
    qapp: QApplication, tmp_path: Path, isolated_user_data_dir: Path
) -> None:
    """Q5: Configure NewCustomChipDialog, enter in-place edit mode, save .ohmchip.json, restore parent scene, and test cancel."""
    from PySide6.QtCore import QPointF, Qt
    from circuitsim.app.main_window import MainWindow
    from circuitsim.components.chip_pin import ChipPin
    from circuitsim.dialogs.custom_chip_dialog import NewCustomChipDialog
    from circuitsim.wiring.model import TerminalRef

    # 1. Configure NewCustomChipDialog offscreen
    dlg = NewCustomChipDialog()
    dlg.name_edit.setText("TestAmp")
    dlg.desc_edit.setText("Test 4-Pin Bridge/Amp")
    dlg._apply_pin_count_preset(4)
    dlg.accept()
    defn = dlg.build_definition()
    assert defn.chip_id == "testamp"
    assert len(defn.pins) == 4
    dlg.close()

    # 2. Enter Chip Edit Mode in MainWindow, wire internal resistor, Save & Return
    win = MainWindow()
    try:
        r_parent = win.circuit_scene.place_new_component("resistor", QPointF(0.0, 0.0))
        assert r_parent is not None
        r_parent_name = r_parent.component.name
        win.circuit_scene.undo_stack.setClean()

        assert win.chip_edit_banner.isHidden()
        win.enter_chip_edit_mode(defn)
        assert not win.chip_edit_banner.isHidden()
        assert "TestAmp" in win.chip_edit_breadcrumb.text()

        # Verify "Chip Edit Tools" -> "chip_pin" is now visible ONLY in edit mode
        tree = win.palette_widget.tree
        cat_names = [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]
        assert "Chip Edit Tools" in cat_names
        pin_items = [
            it for it in win.circuit_scene.placed_items if isinstance(it.component, ChipPin)
        ]
        assert len(pin_items) == 4

        # Wire a 1 kOhm resistor internally between Pin 1 and Pin 4
        r_int = win.circuit_scene.place_new_component("resistor", QPointF(0.0, 0.0))
        assert r_int is not None
        p1_item = next(it for it in pin_items if it.component.pin_number == 1)
        p4_item = next(it for it in pin_items if it.component.pin_number == 4)
        win.circuit_scene.add_wire(TerminalRef(p1_item.component.name, "p"), TerminalRef(r_int.component.name, "a"))
        win.circuit_scene.add_wire(TerminalRef(r_int.component.name, "b"), TerminalRef(p4_item.component.name, "p"))

        saved_def = win.save_and_exit_chip_edit_mode()
        assert saved_def is not None
        assert win.chip_edit_banner.isHidden()

        # Confirm "Chip Pin" is hidden again and "TestAmp" saved to isolated user chips dir
        cat_names_after = [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]
        assert "Chip Edit Tools" not in cat_names_after
        assert (isolated_user_data_dir / "chips" / "testamp.ohmchip.json").is_file()
        assert win.chip_library.get_chip("testamp") is not None

        # Confirm parent schematic restored intact
        restored_names = [it.component.name for it in win.circuit_scene.placed_items]
        assert restored_names == [r_parent_name]

        # Test Export / Import round-trip
        exp_path = tmp_path / "testamp_export.ohmchip.json"
        win.chip_library.export_chip_file("testamp", exp_path)
        assert exp_path.is_file()
        assert win.chip_library.delete_user_chip("testamp") is True
        re_imp = win.chip_library.import_chip_file(exp_path)
        assert re_imp.chip_id == "testamp"

        # 3. Test Cancel leaves parent schematic untouched and discards subcircuit edits
        win.enter_chip_edit_mode(re_imp)
        assert not win.chip_edit_banner.isHidden()
        win.circuit_scene.place_new_component("capacitor", QPointF(0.0, -80.0))
        win.cancel_chip_edit_mode()
        assert win.chip_edit_banner.isHidden()
        assert [it.component.name for it in win.circuit_scene.placed_items] == [r_parent_name]
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._switch_modified = False
        win.close()


def test_q6_package_selection_as_custom_chip_with_undo_and_unified_quick_place(
    qapp: QApplication, tmp_path: Path, isolated_user_data_dir: Path
) -> None:
    """Q6: Package selected divider subcircuit into a CustomChip, verify identical DC + Undo/Redo + unified QuickPlaceDialog."""
    from PySide6.QtCore import QPointF
    from circuitsim.canvas.scene import CircuitScene
    from circuitsim.canvas.symbol_renderer import SymbolLibrary
    from circuitsim.components.custom_chip import CustomChip
    from circuitsim.components.part_database import PartDatabase
    from circuitsim.dialogs.custom_chip_dialog import PackageSelectionAsChipDialog
    from circuitsim.dialogs.quick_place_dialog import QuickPlaceDialog
    from circuitsim.engine import MNASolver
    from circuitsim.engine.subcircuit_extractor import extract_subcircuit_from_selection
    from circuitsim.io.chip_library import CustomChipLibrary
    from circuitsim.wiring.model import TerminalRef

    lib = SymbolLibrary()
    chip_lib = CustomChipLibrary(user_dir=tmp_path / "q6_chips")
    db = PartDatabase(user_dir=tmp_path / "q6_parts")
    sc = CircuitScene(lib)
    sc.chip_library = chip_lib

    # Build 10V divider (V1 -> R1(1k) -> out -> R2(1k) -> GND) feeding R_load(10k) -> GND
    it_v = sc.place_new_component("dc_voltage", QPointF(-240.0, 0.0))
    it_g = sc.place_new_component("ground", QPointF(-240.0, 140.0))
    it_r1 = sc.place_new_component("resistor", QPointF(-80.0, -40.0))
    it_r2 = sc.place_new_component("resistor", QPointF(0.0, 60.0), rotation_deg=90)
    it_rl = sc.place_new_component("resistor", QPointF(160.0, 60.0), rotation_deg=90)
    assert it_v and it_g and it_r1 and it_r2 and it_rl
    it_v.component.set_parameter_value("dc_voltage", 10.0)
    it_r1.component.set_parameter_value("resistance", 1000.0)
    it_r2.component.set_parameter_value("resistance", 1000.0)
    it_rl.component.set_parameter_value("resistance", 10000.0)

    r1_terms = it_r1.terminal_scene_positions_px()
    r2_terms = it_r2.terminal_scene_positions_px()
    rl_terms = it_rl.terminal_scene_positions_px()
    g_terms = it_g.terminal_scene_positions_px()

    # Wire topology via WireGraph with explicit junctions at out node & GND node
    sc.add_wire(TerminalRef(it_v.component.name, "pos"), TerminalRef(it_r1.component.name, "a"))
    sc.add_wire(TerminalRef(it_r1.component.name, "b"), TerminalRef(it_r2.component.name, "a"))
    # Split wire W2 at node out to feed R_load.a, creating shared junction J1
    w_mid = next(w for w in sc.wire_graph.wires if w.end_a == TerminalRef(it_r1.component.name, "b"))
    res_split = sc.wire_graph.split_wire_at(w_mid.id, r2_terms["a"])
    sc.set_wire_graph(res_split.graph)
    from circuitsim.wiring.model import JunctionRef

    j_out = JunctionRef(res_split.junction_id)
    sc.set_wire_graph(sc.wire_graph.add_wire(j_out, TerminalRef(it_rl.component.name, "a")))

    sc.add_wire(TerminalRef(it_v.component.name, "neg"), TerminalRef(it_g.component.name, "gnd"))
    sc.add_wire(TerminalRef(it_g.component.name, "gnd"), TerminalRef(it_r2.component.name, "b"))
    w_g = next(w for w in sc.wire_graph.wires if w.end_b == TerminalRef(it_r2.component.name, "b"))
    res_split_g = sc.wire_graph.split_wire_at(w_g.id, g_terms["gnd"])
    sc.set_wire_graph(res_split_g.graph)
    j_gnd = JunctionRef(res_split_g.junction_id)
    sc.set_wire_graph(sc.wire_graph.add_wire(j_gnd, TerminalRef(it_rl.component.name, "b")))

    # Expected loaded divider voltage on R_load: 10 * (1000||10000) / (1000 + 1000||10000) = 10/2.1 = 4.761905 V
    def _solve_vload() -> float:
        nl = sc.extract_connectivity_result()
        dc = MNASolver(nl.circuit).solve_dc()
        node_load = nl.component_nodes[it_rl.component.name]["a"]
        return dc.node_voltages[node_load]

    v_before = _solve_vload()
    assert v_before == pytest.approx(10.0 / 2.1, abs=1e-4)

    doc = sc.to_document_v2()
    preview_plan = extract_subcircuit_from_selection(
        doc, [it_r1.component.name, it_r2.component.name], "DivPack"
    )
    assert len(preview_plan.boundary_pins) >= 3
    pkg_dlg = PackageSelectionAsChipDialog(preview_plan)
    pkg_dlg.name_edit.setText("LoadedDivider")
    pkg_dlg.accept()
    assert pkg_dlg.chip_name() == "LoadedDivider"
    pkg_dlg.close()

    final_plan = extract_subcircuit_from_selection(
        doc,
        [it_r1.component.name, it_r2.component.name],
        pkg_dlg.chip_name(),
        package_style=pkg_dlg.package_style(),
        pin_name_overrides=pkg_dlg.pin_name_overrides(),
    )
    chip_item = sc.package_selection_as_custom_chip(final_plan, chip_library=chip_lib)
    assert isinstance(chip_item.component, CustomChip)
    names_now = {it.component.name for it in sc.placed_items}
    assert it_r1.component.name not in names_now and it_r2.component.name not in names_now
    assert chip_item.component.name in names_now

    v_after = _solve_vload()
    assert v_after == pytest.approx(v_before, abs=1e-5)

    # Undo restores original R1 + R2 and exact DC voltage; Redo re-applies CustomChip cleanly
    sc.undo_stack.undo()
    names_undo = {it.component.name for it in sc.placed_items}
    assert it_r1.component.name in names_undo and it_r2.component.name in names_undo
    assert _solve_vload() == pytest.approx(v_before, abs=1e-5)

    sc.undo_stack.redo()
    assert _solve_vload() == pytest.approx(v_before, abs=1e-5)

    # Unified Space QuickPlaceDialog searches Built-ins + Part DB + Custom Chips (including DB107 & LoadedDivider)
    qp = QuickPlaceDialog(lib, part_database=db, chip_library=chip_lib)
    qp.search_input.setText("resistor")
    assert any(
        qp.results_list.item(i).data(256) == "resistor"
        for i in range(qp.results_list.count())
    )
    qp.search_input.setText("BC547B")
    assert any(
        str(qp.results_list.item(i).data(256)).startswith("partdb:")
        for i in range(qp.results_list.count())
    )
    qp.search_input.setText("LoadedDivider")
    assert any(
        qp.results_list.item(i).data(256) == "chip:loadeddivider"
        for i in range(qp.results_list.count())
    )
    qp.search_input.setText("DB107")
    assert any(
        qp.results_list.item(i).data(256) == "chip:db107_bridge_4pin"
        for i in range(qp.results_list.count())
    )
    qp.close()
    sc.shutdown_scene()


def test_q7_chip_edit_banner_never_overflows_1024px_window_or_clips_inspector(
    qapp: QApplication, isolated_user_data_dir: Path
) -> None:
    """Q7 Part 1: Chip edit banner fits inside 1024x768 without clipping inspector or buttons."""
    from PySide6.QtCore import QPoint
    from circuitsim.app.main_window import MainWindow

    win = MainWindow()
    try:
        win.resize(1024, 768)
        win.show()
        qapp.processEvents()

        gain_def = win.chip_library.get_chip("opamp_gain2_8pin")
        assert gain_def is not None
        win.enter_chip_edit_mode(gain_def)
        qapp.processEvents()

        assert win.chip_edit_banner.isVisible()
        assert win.btn_chip_cancel.isVisible()
        assert win.btn_chip_save_return.isVisible()
        assert win.act_exit_chip_editor.isEnabled()

        cancel_left = win.btn_chip_cancel.mapTo(win, QPoint(0, 0)).x()
        save_right = win.btn_chip_save_return.mapTo(
            win, QPoint(win.btn_chip_save_return.width(), 0)
        ).x()
        assert cancel_left >= 0
        assert save_right <= win.width()

        dock_geom = win.info_dock.geometry()
        assert dock_geom.x() >= 0
        assert dock_geom.x() + dock_geom.width() <= win.width()

        win.act_exit_chip_editor.trigger()
        qapp.processEvents()
        assert win.chip_edit_banner.isHidden()
        assert not win.act_exit_chip_editor.isEnabled()
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._switch_modified = False
        win.close()


def test_q7_pinout_update_symmetric_dip_layout_and_unclipped_presets(
    qapp: QApplication, isolated_user_data_dir: Path
) -> None:
    """Q7 Part 2: Symmetric 34-pin DIP layout, non-destructive expansion, unclipped presets, and clear ChipPin dot."""
    from PySide6.QtCore import QPointF
    from circuitsim.app.main_window import MainWindow
    from circuitsim.components.chip_pin import ChipPin
    from circuitsim.components.custom_chip import (
        compute_chip_edit_pin_positions,
        make_default_dip_pins,
    )
    from circuitsim.dialogs.custom_chip_dialog import NewCustomChipDialog

    pos34 = compute_chip_edit_pin_positions(
        make_default_dip_pins(34),
        "dip",
        x_left=-220.0,
        x_right=220.0,
        y_top=-320.0,
        y_step=40.0,
    )
    assert len(pos34) == 34
    for pnum, (px, py, rot) in pos34.items():
        assert px % 20.0 == 0.0
        assert py % 20.0 == 0.0
        assert rot == (180 if pnum <= 17 else 0)
    assert [pos34[i][1] for i in range(1, 18)] == [pos34[35 - i][1] for i in range(1, 18)]
    assert pos34[18][1] == pos34[17][1]
    assert pos34[34][1] == pos34[1][1]

    win = MainWindow()
    try:
        half_adder = win.chip_library.get_chip("half_adder_4pin")
        assert half_adder is not None
        win.enter_chip_edit_mode(half_adder)

        dlg = NewCustomChipDialog(definition=half_adder, theme=win.theme, parent=win)
        dlg.show()
        qapp.processEvents()
        for btn in dlg.preset_buttons:
            assert btn.width() >= btn.fontMetrics().horizontalAdvance(btn.text()) + 10

        assert dlg.reposition_wired_cb is not None
        assert dlg.should_reposition_wired_pins() is False

        dlg.pin_count_spin.setValue(34)
        updated_def = dlg.build_definition()
        dlg.close()
        assert len(updated_def.pins) == 34
        # Original 4 pins preserved their exact Edge Side (1,2 left; 3,4 right)
        assert updated_def.pin_by_number(1).side == "left"
        assert updated_def.pin_by_number(2).side == "left"
        assert updated_def.pin_by_number(3).side == "right"
        assert updated_def.pin_by_number(4).side == "right"

        win.apply_chip_pinout_update(updated_def, reposition_wired=True)
        qapp.processEvents()

        pin_items = [
            it for it in win.circuit_scene.placed_items if isinstance(it.component, ChipPin)
        ]
        assert len(pin_items) == 34
        left_ys = sorted(it.pos().y() for it in pin_items if it.component.side == "left")
        right_ys = sorted(it.pos().y() for it in pin_items if it.component.side == "right")
        assert len(left_ys) == 17 and len(right_ys) == 17
        assert left_ys == right_ys
        for it in pin_items:
            assert it.pos().x() % 20.0 == 0.0
            assert it.pos().y() % 20.0 == 0.0
            # Verify ChipPin dot at (0, 0) stays >= 12 px clear of text box
            _ptxt, _geom, text_rect, _bounds = it._chip_pin_geometry()
            assert not text_rect.adjusted(-2.0, -2.0, 2.0, 2.0).contains(QPointF(0.0, 0.0))
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._switch_modified = False
        win.close()


def test_q7_native_eda_property_grid_inline_edit_and_zero_sliders(
    qapp: QApplication, isolated_user_data_dir: Path
) -> None:
    """Q7 Part 3: Native 2-col EDA inspector has zero QSliders, View&Grid toggle, and undoable inline math edits."""
    from PySide6.QtCore import QPointF
    from PySide6.QtWidgets import QSlider
    from circuitsim.app.main_window import MainWindow

    win = MainWindow()
    try:
        win.show()
        qapp.processEvents()
        insp = win.inspector_widget
        assert win.info_dock.findChildren(QSlider) == []
        assert insp.stack.currentWidget() is insp.overview_page
        assert insp.doc_name_val.text() == "Untitled"

        insp.grid_visible_cb.setChecked(False)
        qapp.processEvents()
        assert win.circuit_scene.show_grid is False
        insp.grid_visible_cb.setChecked(True)
        qapp.processEvents()
        assert win.circuit_scene.show_grid is True

        r1 = win.circuit_scene.place_new_component("resistor", QPointF(0.0, 0.0))
        q1 = win.circuit_scene.place_new_component("npn_bjt", QPointF(160.0, 0.0))
        assert r1 is not None and q1 is not None

        win.circuit_scene.clearSelection()
        r1.setSelected(True)
        qapp.processEvents()
        assert win.info_dock.findChildren(QSlider) == []
        assert insp.stack.currentWidget() is insp.component_page
        assert not insp.btn_pick_part.isVisible()

        # Inline cell edit with engineering suffix
        insp.params_table.item(0, 1).setText("4.7k")
        assert r1.component.resistance == pytest.approx(4700.0)

        # Inline arithmetic expression edit
        assert insp.commit_inline_parameter_edit("resistance", "1000 + 500") is True
        assert r1.component.resistance == pytest.approx(1500.0)

        win.circuit_scene.undo_stack.undo()
        assert r1.component.resistance == pytest.approx(4700.0)

        win.circuit_scene.clearSelection()
        q1.setSelected(True)
        qapp.processEvents()
        assert insp.btn_pick_part.isVisible()
        assert win.info_dock.findChildren(QSlider) == []
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._switch_modified = False
        win.close()


def test_q7_bulk_spice_library_importer_parses_multi_model_files(
    tmp_path: Path, isolated_user_data_dir: Path
) -> None:
    """Q7 Part 4: Bulk SPICE file importer parses multi-model vendor/LTspice libs and skips unsupported types."""
    from circuitsim.components.part_database import PartDatabase
    from circuitsim.engine.part_verifier import verify_part_record_physics
    from circuitsim.io.spice_model_importer import import_spice_library_file

    lib_text = """* Multi-vendor SPICE test library
.model BC547B_LIB NPN(IS=7.05e-15 BF=290 VAF=100
+ Vceo=45 Icrating=100m mfg="ON Semiconductor") ; European NPN
.model 1N5819_LIB D(IS=1.5e-5 N=1.2 RS=0.036 BV=40 Vpk=40 Iave=1 type=Schottky mfg=STMicro)
.model IRLZ44_LIB VDMOS(VTO=1.6 KP=25 Vds=55 Ron=22m Qg=48n mfg=Infineon)
.model BSS84_LIB PMOS(VTO=-1.8 KP=0.15 Vds=50 Id=130m mfg=Nexperia)
.model J201_SKIP NJF(Beta=1.6m Vto=-0.6)
"""
    lib_file = tmp_path / "vendor_combo.lib"
    lib_file.write_text(lib_text, encoding="utf-8")

    res = import_spice_library_file(lib_file)
    assert len(res.records) == 4
    assert res.skipped_count == 1

    by_pn = {r.part_number: r for r in res.records}
    assert by_pn["BC547B_LIB"].manufacturer == "ON Semiconductor"
    assert by_pn["BC547B_LIB"].ratings["v_ceo"] == pytest.approx(45.0)
    assert by_pn["BC547B_LIB"].ratings["i_c_max"] == pytest.approx(0.1)
    assert "vendor_combo.lib" in by_pn["BC547B_LIB"].source_ref

    assert by_pn["1N5819_LIB"].component_type == "diode"
    assert "schottky" in by_pn["1N5819_LIB"].tags
    assert by_pn["1N5819_LIB"].ratings["v_rrm"] == pytest.approx(40.0)

    assert by_pn["IRLZ44_LIB"].component_type == "nmos"
    assert by_pn["IRLZ44_LIB"].ratings["r_ds_on"] == pytest.approx(0.022)
    assert by_pn["IRLZ44_LIB"].ratings["q_g"] == pytest.approx(48e-9)

    assert by_pn["BSS84_LIB"].component_type == "pmos"
    assert by_pn["BSS84_LIB"].parameters["v_th"] == pytest.approx(-1.8)

    db = PartDatabase(user_dir=isolated_user_data_dir / "parts")
    db.save_user_parts_batch(res.records)
    for rec in res.records:
        loaded = db.get_part(rec.part_number, rec.component_type)
        assert loaded is not None
        ver = verify_part_record_physics(loaded)
        assert ver.passed, f"{loaded.part_number}: {ver.failure_reason}"


def test_q7_every_single_builtin_database_part_passes_solver_physics_audit(
    isolated_user_data_dir: Path,
) -> None:
    """Q7 Part 5: Built-in DB has >= 220 parts with source_ref and 100% pass MNA solver physics audit."""
    from circuitsim.components.part_database import PartDatabase
    from circuitsim.engine.part_verifier import verify_all_parts

    db = PartDatabase(user_dir=isolated_user_data_dir / "empty_user_parts")
    parts = db.list_parts()
    assert len(parts) >= 220
    assert all(bool(p.source_ref.strip()) for p in parts)

    results = verify_all_parts(db)
    failures = [r for r in results if not r.passed]
    assert failures == [], "\n".join(
        f"{r.part_number} ({r.component_type}): {r.failure_reason}" for r in failures
    )

