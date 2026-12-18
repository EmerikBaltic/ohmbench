# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller --onedir build specification for Ohmbench (Windows)."""

from pathlib import Path

ROOT_DIR = Path(SPECPATH).resolve().parent
SRC_DIR = ROOT_DIR / "src"
PKG_DIR = SRC_DIR / "circuitsim"

block_cipher = None

a = Analysis(
    [str(PKG_DIR / "main.py")],
    pathex=[str(SRC_DIR)],
    binaries=[],
    datas=[
        (str(PKG_DIR / "resources"), "circuitsim/resources"),
        (str(PKG_DIR / "templates"), "circuitsim/templates"),
    ],
    hiddenimports=[
        "scipy.linalg",
        "scipy.special",
        "circuitsim.components.oscilloscope",
        "circuitsim.components.rlc_meter",
        "circuitsim.components.dc_motor",
        "circuitsim.components.buzzer",
        "circuitsim.components.part_database",
        "circuitsim.components.chip_pin",
        "circuitsim.components.custom_chip",
        "circuitsim.scope.dso_engine",
        "circuitsim.engine.subcircuit_flattener",
        "circuitsim.engine.subcircuit_extractor",
        "circuitsim.engine.part_verifier",
        "circuitsim.engine.ngspice_driver",
        "circuitsim.engine.ngspice_netlist",
        "circuitsim.engine.ngspice_diagnostics",
        "circuitsim.engine.ngspice_analyses",
        "circuitsim.engine.spice_security",
        "circuitsim.ui.grapher_dialog",
        "circuitsim.ui.analysis_setup_dialog",
        "circuitsim.app.dso_panel",
        "circuitsim.app.pip_tray",
        "circuitsim.app.rlc_panel",
        "circuitsim.app.funcgen_panel",
        "circuitsim.app.curve_tracer_panel",
        "circuitsim.app.ui_icons",
        "circuitsim.dialogs.part_picker_dialog",
        "circuitsim.dialogs.custom_chip_dialog",
        "circuitsim.dialogs.spice_subckt_dialog",
        "circuitsim.io.spice_export",
        "circuitsim.io.spice_model_importer",
        "circuitsim.io.spice_subckt_importer",
        "circuitsim.io.chip_library",
        "circuitsim.io.autosave",
        "circuitsim.engine.teaching_helpers",
        "circuitsim.engine.examples_catalog",
        "circuitsim.engine.guided_labs",
        "circuitsim.engine.circuit_explainer",
        "circuitsim.canvas.schematic_qol",
        "circuitsim.canvas.probe_pin_item",
        "circuitsim.ui.examples_dialog",
        "circuitsim.ui.guided_labs_dock",
        "circuitsim.ui.explain_dialog",
        "circuitsim.ui.command_palette",
        "circuitsim.ui.export_dialog",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "pytest",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineQuick",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Ohmbench",
    icon=str(PKG_DIR / "resources" / "icons" / "ohmbench.ico"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Ohmbench",
)
