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
        "circuitsim.components.part_database",
        "circuitsim.components.chip_pin",
        "circuitsim.components.custom_chip",
        "circuitsim.scope.dso_engine",
        "circuitsim.engine.subcircuit_flattener",
        "circuitsim.engine.subcircuit_extractor",
        "circuitsim.engine.part_verifier",
        "circuitsim.app.dso_panel",
        "circuitsim.dialogs.part_picker_dialog",
        "circuitsim.dialogs.custom_chip_dialog",
        "circuitsim.io.spice_export",
        "circuitsim.io.spice_model_importer",
        "circuitsim.io.chip_library",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "pytest"],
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
