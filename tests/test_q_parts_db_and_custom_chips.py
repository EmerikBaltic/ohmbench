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
