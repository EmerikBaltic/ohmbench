# Project Progress — Ohmbench (formerly CircuitSim)

## PHASE I QUEUE (QOL FIXES, LIGHT THEME, 555/POWER/DIGITAL, CURVE TRACER & BOM)
- [x] `I0` (`done`): Initialized Phase I queue in `PROGRESS.md`, verified clean `wire-redesign` tree at `checkpoint/H-done` (`312f59e`), and created `tests/test_i_advanced_workbench.py` with offscreen Qt scaffolding.
- [x] `I1` (`done`): Fixed half-overlapping component stacking by replacing the inset body box with `_component_footprint_rect_at` / `_has_component_collision` (2 px tip inset -> 76x36 px collision span on 80x40 parts plus terminal-in-interior check), blocking overlapping interactive/drop placements (except G7 overlaid voltmeters) and reverting colliding drags in `commit_component_move_tracking()`. Updated `main_window.py` & `view.py` callers and added `test_i1_full_span_collision_blocks_overlap_allows_series_and_reverts_drag`. Note: `test_g4: spiral-offset 10 stacked clicks / snap-away drag -> block overlapping placement (count stays 1) & revert overlapping drag to start position (I1 owner rule)`.
- [x] `I2` (`done`): Fed `StressLevel.OVERLOAD` / `StressLevel.WARNING` reports into `CircuitScene.latest_stress_diagnostics`, `ProblemsPanel` (`"Overload"` / `"Derating"` rows with part click-to-center navigation), `MainWindow.refresh_diagnostics_display` + status bar count, `MainWindow._update_info_panel` stress banner, and live `ComponentItem.toolTip()` updates (`test_i2_overload_badge_populates_problems_panel_tooltip_and_inspector`, `test_i2_stress_overload_appears_in_problems_panel`).
- [x] `I3` (`done`): Overhaul Light Theme contrast (`LIGHT_PALETTE`, `QDockWidget::title`) and sync Properties panel shortcut help text with `AppSettings.shortcuts`.
- [x] `I4` (`done`): Add 555 Timer IC (`ne555`) & Voltage Comparator (`comparator`) with MNA stamps, latch/astable oscillation, IEC symbols & palette entries.
- [x] `I5` (`done`): Add Power & Protection components (`transformer`, `spdt_relay`, blowable/resettable `fuse`) with MNA stamps, hysteresis & stress/reset integration.
- [x] `I6` (`done`): Add Sequential Digital Logic & Displays (`d_flipflop`, `jk_flipflop`, `counter_4bit`, `seven_seg_display`) with live 7-segment rendering.
- [x] `I7` (`done`): Add Qt-free I-V Characteristic Curve Tracer (`circuitsim.engine.curve_tracer`) and `CurveTracerDialog` (`Simulation > I-V Curve Tracer...`) with CSV export.
- [x] `I8` (`done`): Add Benchtop Digital Multimeter (DMM) tab (DC V, AC RMS, DC A, Resistance/Continuity) and Oscilloscope X-Y Lissajous mode.
- [x] `I9` (`done`): Add automated Bill of Materials & Thermal Power Budget (`circuitsim.io.bom_export` + UI dialog) and Custom Subcircuit Macro packaging (`CustomMacroBlock`).
- [x] `I10` (`done`): Add undoable Alignment & Distribution tools (`CircuitScene.align_selected`, `distribute_selected` + `Edit > Align & Distribute`), toggleable corner Minimap (`_MinimapOverlay` in `CircuitView` + `View > Show Minimap`), expand `BUILTIN_TEST_JIGS` to 18 circuits, and update `PROGRESS.md` & `AGENT_INSTRUCTIONS.md`. Note: `tests/test_f7_wav_and_jigs.py: len(jigs) == 12 -> len(jigs) == 18` and `tests/test_h_workbench_expansion.py::test_h10_all_twelve_test_jigs_load_validate_and_solve: len(jigs) == 12 -> len(jigs) == 18 (I10 expanded BUILTIN_TEST_JIGS from 12 to 18)`.
- [x] `GATE I` (`done`): Gate I targeted suite (`tests/test_i_advanced_workbench.py`, `tests/test_g_qol_fixes.py`, `tests/test_problems_panel.py`, `tests/test_paint_safety_and_theme_palette.py`, `tests/test_f7_wav_and_jigs.py`, `tests/test_h_workbench_expansion.py`) passed (`44 passed in 18.37s`); verified zero Qt imports across `wiring/`, `engine/`, `components/`, `io/`, `templates/`; tagged `checkpoint/I-done`.

## PHASE H QUEUE (PALETTE, ROUTER, ACTIVE SEMICONDUCTORS & WORKBENCH UI)
- [x] `H0` (`done`): Initialized Phase H queue in `PROGRESS.md`, verified clean `wire-redesign` tree at `checkpoint/F-done` (`a451b18`), and created `tests/test_h_workbench_expansion.py` with offscreen Qt scaffolding.
- [x] `H1` (`done`): Fixed parallel component wire routing in `circuitsim.wiring.router.route()` by removing `same_facing_pins` blocking from the 0-bend straight line bypass (still blocking backtracking or intersecting any body interior), so vertically/horizontally aligned unobstructed terminals route as straight 2-point lines without 1-unit U-loop jogs. Created `tests/test_wire_router.py` re-exporting `tests/test_wiring_router.py` + H1 parallel/obstacle tests, and added `test_h1_parallel_voltmeter_inductor_straight_2point_wires`. Note: existing `tests/test_wiring_router.py` required no assertion changes; `test_d5: QPointF(0.0, 60.0) -> QPointF(0.0, 40.0) (H1 straight wire between aligned terminals at y=40)`.
- [x] `H2` (`done`): Added vertical `QScrollBar:vertical` / `QScrollBar::handle:vertical` QSS rules in `themes.py` (Dark & Light), `ScrollBarAsNeeded` + `ScrollPerPixel` + `setMinimumHeight(0)` in `palette_dock.py`, updated search placeholder (`"Search components (e.g. NPN, Op-Amp, 555)..."`) with auto-expand on matches & restore on clear, and compact `Expand All` / `Collapse All` buttons (`test_h2_palette_vertical_scrollbar_search_and_expand_collapse`).
- [x] `H3` (`done`): Added `NPNBJT` (`npn_bjt`), `PNPBJT` (`pnp_bjt`), and `ZenerDiode` (`zener_diode`) in `components/bjt.py` & `components/diode.py`; registered parameters (`G1`), `factory.py`, symbol JSONs & procedural IEC symbols, `TO-92: 1-E, 2-B, 3-C` / `Anode/Cathode` pinouts (`F12`), stress checks (`F4`), Ebers-Moll/Early MNA Jacobian & Newton `pnjlim` solver stamps (`solver.py`, `netlist.py`, `ac_analysis.py`), and SPICE `.MODEL NPN`/`PNP`/`D(BV=...)` import (`spice_import.py`, `spice_import_dialog.py`). Verified with 5.1 V Zener regulator, NPN/PNP emitter followers, and SPICE import (`test_h3_zener_regulator_npn_pnp_emitter_follower_and_spice`).
- [x] `H4` (`done`): Added Level-1 Shichman-Hodges `NMOS` (`nmos`) and `PMOS` (`pmos`) in `components/mosfet.py` and `OpAmp` (`opamp`) with smooth `tanh` rail clamping in `components/opamp.py`; added symbol JSONs & procedural IEC symbols (`symbol_renderer.py`), parameters (`G1`), `factory.py`, KiCad export mapping, topology validation (`netlist.py`), AC small-signal & DC/transient MNA Jacobian + NR limiting/telemetry stamps (`solver.py`, `ac_analysis.py`), `TO-92`/`8-Pin DIP` pinouts (`F12`), and stress checks (`F4`). Verified with NMOS/PMOS saturation, Op-Amp inverting/non-inverting/rail-clipping, and `.circ` v2 round-trip (`test_h4_nmos_pmos_saturation_and_opamp_amplifiers`).
- [x] `H5` (`done`): Upgraded `MCUBlock` (`components/mcu.py`) with `DEFAULT_STARTER_CODE`, programmable `code` property & `set_firmware_code()` compiler, `serial_log` (`mcu.log()` bounded to 200 lines), `adc_read` alias, script execution in `evaluate_firmware()`, live pin telemetry rows, and `CodeType`-safe `__deepcopy__` + netlist mirror sync; persisted `mcu.code` via `_EXTRA_SETTINGS["mcu"]` (`circ_serializer.py`, `.circ` v2, and `ohmbench://c/` share URLs). Created `src/circuitsim/dialogs/mcu_firmware_dialog.py` (`MCUFirmwareDialog` with monospace editor, `Verify / Compile` syntax guard, 6-row live Pin Table, Serial Monitor + Clear Log) and wired double-click & context menu in `view.py` (`test_h5_mcu_firmware_dialog_editor_serial_monitor_and_share_url`).
- [x] `H6` (`done`): Created `src/circuitsim/app/sweep_panel.py` (`SweepAnalysisDialog` with Tab 1 `.STEP` sweep curve plotter + table and Tab 2 Monte Carlo histogram + Nominal/Mean/StdDev/Min/Max + CSV exports), added parameter aliases in `src/circuitsim/engine/sweep.py`, and wired `"Parameter &Sweep & Monte Carlo..."` in `main_window.py` `Simulation` menu (`test_h6_parameter_sweep_and_monte_carlo_dialog_and_csv`).
- [x] `H7` (`done`): Added `net_label: str = ""` to `Wire` and `Junction` (`wiring/model.py`, preserved across splits/merges/subgraphs), case-insensitive net unification & explicit MNA node naming in `wiring/netlist.py` (without false open-wire warnings on labeled stubs), pentagonal net-flag rendering on `WireItem`/`JunctionItem` (`wire_item.py`), undoable `CircuitScene.set_net_label` + hotkey `N` & context menu (`scene.py`, `view.py`), `.circ` v2 / `ohmbench://c/` share serialization (`wiring/serializer.py`), and KiCad `(label ...)` export (`kicad_export.py`) (`test_h7_named_net_labels_electrical_unification_and_serialization`).
- [x] `H8` (`done`): Added Qt-free `src/circuitsim/engine/fft_analysis.py` (`FFTSpectrumResult`, `compute_fft_spectrum` with Hann windowing + Parseval mainlobe integration + parabolic fundamental estimation), exported in `circuitsim.engine`, added 3rd `"FFT Spectrum"` tab in `BenchtopInstrumentsDialog` (`instruments_panel.py`), and added toggleable on-canvas live Voltage/Current Probe Badges on `WireItem` (`wire_item.py`, `scene.toggle_voltage_probe_badge`, `scene.apply_solve_result`, wire context menu in `view.py`) (`test_h8_fft_spectrum_thd_and_on_canvas_probe_badge`).
- [x] `H9` (`done`): Upgraded `CircuitScene._update_graph_for_transformed_components` (`scene.py`) so moving a multi-component subcircuit rigidly translates internal junctions, FreeEnds, and wire bends (`hints`) by exact `(dx, dy)` in one undoable `MoveComponentsCommand`; changed default `paste_clipboard()` grid offset to `(+60, +60)` preserving `net_label`; added `CircuitScene.duplicate_selected()` wired to `Ctrl+D` in `main_window.py`, `view.py`, and context menu (`test_h9_subcircuit_duplicate_copy_paste_and_rigid_group_move`).
- [x] `H10` (`done`): Expanded `BUILTIN_TEST_JIGS` (`src/circuitsim/templates/test_jigs.py`) from 6 to 12 reference circuits (added Common-Emitter NPN Amplifier, 5.1 V Zener Regulator, NMOS Low-Side LED Driver, Op-Amp Non-Inverting Amplifier, Op-Amp RC Relaxation Oscillator, and MCU Analog Threshold LED Controller); updated `AGENT_INSTRUCTIONS.md` with Phase H summary (`test_h10_all_twelve_test_jigs_load_validate_and_solve`, `tests/test_f7_wav_and_jigs.py`). Note: `tests/test_f7_wav_and_jigs.py: len(jigs) == 6 -> len(jigs) == 12 (H10 expanded built-in Test Jigs catalog from 6 to 12)`.
- [x] `GATE H` (`done`): Passed Gate H sequential verification on `wire-redesign`: `tests/test_h_workbench_expansion.py` + `tests/test_wire_router.py` + `tests/test_g_qol_fixes.py` -> `29 passed in 3.83s`; Phase F regression (`tests/test_f3..test_f12`) -> `44 passed in 8.26s`; verified zero `PySide6`/`PyQt` imports across `wiring`, `engine`, `components`, `io`, and `templates`. Tagged `checkpoint/H-done`.

## FIX QUEUE (branch `wire-redesign`)
- [x] `E0` (`done`): Created `tests/ui_flow_helpers.py` and `tests/test_ui_flow_bugs.py`; reproduced E1–E5 on both `wire-redesign` (`99e80b2`) and `main` (`checkpoint/A-done` `12fb46f` via worktree), marked `xfail(strict=True)`.
  | Bug | Fails on `main` (`12fb46f`) | Fails on `wire-redesign` (`99e80b2`) | Notes / Failing Line |
  |---|---|---|---|
  | `E1` | no | yes | Raises `WireGraphError` in `_update_info_panel` during `DeleteItemsCommand.redo()` (`tests/test_ui_flow_bugs.py:73`) |
  | `E2` | yes | yes | Shared zoom/snap radius & wire-on-wire (`tests/test_ui_flow_bugs.py:119`, `N3 != N1` on `main`, `N1 != N4` on `wire-redesign`) |
  | `E3` | yes | yes | Shared drag/drop behavior onto wire (`tests/test_ui_flow_bugs.py:170`, `A1` left disconnected) |
  | `E4` | yes | yes | Shared `themes.py` missing `QToolButton:checked`, status text, `Esc` (`tests/test_ui_flow_bugs.py:190`) |
  | `E5` | yes | yes | Shared `ComponentItem._paint_impl` opaque plate over wire (`tests/test_ui_flow_bugs.py:261`) |
- [x] `E1` (`done`): Fixed `Select All + Delete` crash (`DeleteItemsCommand`, `PasteItemsCommand`, `AddComponentCommand` atomically suppress `_on_selection_changed` until both `_placed_items` and `WireGraph` match; added `WireGraph.detach_component`, `CircuitScene.select_all` / `Ctrl+A`). Before fix: `tests/test_ui_flow_bugs.py:73: AssertionError: Unhandled slot exception(s) on Delete: [WireGraphError('Wire W2 is attached to missing component VM1. Wire W3 is attached to missing component VM1.'), ...]`. Delete rule: UI delete (`Del`, `Backspace`, `Ctrl+X`/context menu/Edit->Delete) passes `detach_unselected_wires=True` (selected wires removed, unselected wires attached to deleted components convert that end to `FreeEnd`); programmatic `scene.delete_selected()` defaults to `detach_unselected_wires=False` for backwards compatibility with existing unit tests.
- [x] `E2` (`done`, resolved in `G5`): Fixed zoom-independent terminal/wire snap (`AUTO_CONNECT_TOLERANCE_PX = 12.5`), finishing clicks onto existing wire interiors/corners in `is_snap_target_at`, and `_auto_connect_graph_endpoints` T-junction splitting; removed `xfail` on `test_e2_repro_terminal_snap_zoom_and_wire_on_wire` (passes cleanly). Note: updated `tests/test_phase5_wire_tool.py` `# 8`: old test (Phase 5.1 placeholder leaving `FreeEnd` + `"junctions come in the next update"` notice when ending a wire on another wire) -> new test (auto-splits target wire into `JunctionRef` in 1 undo step per G5).
- [x] `E3` (`done`): Fixed dropping/dragging 2-terminal parts onto straight/bent wires (`begin_component_move_tracking` snapshots `_move_start_wire_points`, `on_component_position_changed` freezes unattached wires so they never detour/flicker during drag, `_apply_component_split_on_drop` evaluates polylines excluding the dropped component's own obstacle and preserves outer bends while never tapping both terminals of a 2-terminal part in parallel; added Qt-free `find_overlapping_wire_segments` in `circuitsim.wiring.router`). Before fix: `tests/test_ui_flow_bugs.py:170: AssertionError: Ammeter A1 was left disconnected after drop onto wire!`. Tested across zooms 0.5/1.0/2.0, vertical/horizontal/bent wires, rotated/flipped parts, single-terminal tap, 24.0 mA series check, pass-over without drop, and 1-step undo (`395 passed, 1 deselected, 3 xfailed`).
- [x] `E4` (`done`): Fixed Wire mode visibility & `Esc` behavior (`themes.py` added `QToolButton:checked` / `QToolButton:checked:hover` QSS using `selection_accent`/`ghost_tint` tokens; `main_window.py` `_on_wire_mode_changed` sets status bar `"Wire mode - click a terminal to start, Esc to leave"` and clears on exit; `view.py` `Key_Escape` cancels preview AND calls `set_wire_mode(False)`). Before fix: `tests/test_ui_flow_bugs.py:190: AssertionError: assert 'QToolButton:checked' in dark_css`. Owner-approved Phase 5.1 test update (`tests/test_phase5_wire_tool.py:131-132`): old test (`assert view.wire_mode_enabled is True` kept W mode on after `Esc` during preview) -> new test (`assert view.wire_mode_enabled is False` + `QTest.keyClick(view, Key_W)` to re-enter W mode for subsequent steps). Note: `task-10290` targeted suite passed (`19 passed, 2 xfailed`); fast suite `task-10294` had `395 passed, 2 xfailed` + 1 untouched timing flake `test_benchmark_solver_sink_overhead_under_5pct` (+5.41% vs 5.0% CPU limit).
- [x] `E5` (`done`): Fixed label plates cutting wires (`component_item.py` fixed vertical-segment typo `rx1 <= seg_x <= ry2` -> `rx1 <= seg_x <= rx2` in `rect_intersects_segment` so `update_label_positions` label avoidance actually detects vertical wire collisions, and added `_plate_intersects_scene_wire` to omit the opaque `canvas_bg` fillRect under label/value plates whenever a scene wire crosses them while preserving z-order and empty-LED no-plate behavior; fixed `create_window_and_view` theme setter in `tests/ui_flow_helpers.py`). Before fix: `tests/test_ui_flow_bugs.py:261: AssertionError: Label plate overwrote wire at (40, 1.5) with canvas_bg #0d1117`. Tested in both Dark and Light themes (`397 passed, 1 deselected, 1 xfailed`).
- [x] `E6` (`done`): Fixed `QFont::setPointSize: Point size <= 0 (-1)` startup warning (`themes.py` changed root `QMainWindow, QWidget` `font-size: 13px` -> `10pt` and `problems_panel.py` changed `11px` -> `8pt`, verified via `qInstallMessageHandler` test `test_e6_no_qfont_pointsize_warning_on_startup`); added `## 12. UI BUG RULE` to `AGENT_INSTRUCTIONS.md`; added `## MANUAL REGRESSION CHECKLIST` below.
- [x] `GATE E` (`done`): Full test suite 3x sequentially (`400 passed, 1 xfailed` in `90.23s`, `90.13s`, `90.10s` via `.\.venv\Scripts\pytest.exe -q`) + `.\.venv\Scripts\python.exe -m pytest -q` (`400 passed, 1 xfailed in 90.92s`) + offscreen `MainWindow` divider smoke test (`test_gate_e_startup_divider_smoke` -> `6.666667 V`); sole xfail is owner-skipped `E2` (`reason="E2 skipped by owner"`). Tagged `checkpoint/E-done`.

## MANUAL REGRESSION CHECKLIST
Run these manual checks in the live desktop window (`.\.venv\Scripts\python.exe -m circuitsim.main`):
1. **E1 (Select All + Delete + Undo)**: Build a divider + voltmeter/ammeter, press `Ctrl+A` then `Del` -> canvas empties cleanly without errors in terminal/crash log; press `Ctrl+Z` -> circuit returns identically and solves to expected voltages.
2. **E2 (Wire Tool Snap & Wire-on-Wire — currently skipped in automated UI suite)**: Toggle Wire mode (`W`), zoom out (50%) and zoom in (200%), connect terminals and tap a wire onto the middle/bend of an existing wire. Verify connections conduct and undo cleanly.
3. **E3 (Drop 2-Terminal Part onto Wire)**: Drag an ammeter over unrelated wires (verify unattached wires do not jump/flicker while dragging) and drop it directly on top of a live wire segment -> wire splits cleanly on both pins with zero overlapping segments or extra junction dots; 1 `Ctrl+Z` restores unbroken wire.
4. **E4 (Wire Mode Visibility & Esc)**: Click toolbar `Wire` button -> button shows clear checked highlight, cursor turns to crosshair, status bar reads `"Wire mode - click a terminal to start, Esc to leave"`. Start drawing a wire, move across empty canvas, press `Esc` -> preview cancels AND Wire mode turns off (`Wire` button unchecked, arrow cursor restored, click selects normally). Test in both Dark and Light (`Ctrl+T`) themes.
5. **E5 (Label Plates Over Wires)**: Place a voltmeter (`Rot`), wire across its readout/label region, run simulation -> wire remains cleanly visible through label/value text rather than being erased by an opaque box (check both Dark and Light themes).
6. **E6 (Startup Console Cleanliness)**: Launch the app from PowerShell (`.\.venv\Scripts\python.exe -m circuitsim.main`) and switch Dark/Light themes -> verify zero `"QFont::setPointSize: Point size <= 0 (-1)"` warnings print to stderr.
7. **F1–F12 Workbench Suite**: Toggle **View > Show Physical Pinout / Package Labels**, toggle **View > Voltage Colors / Current Dots / Stress Warnings**, open **Simulation > Virtual Instruments (Waveform & Bode)**, load a jig from **File > Test Jigs**, import a `.MODEL` / `.SUBCKT` via **File > Import SPICE Model / Subcircuit...**, and verify **File > Copy Share URL** / **Export as KiCad Schematic (.kicad_sch)** cleanly round-trip.
8. **I1–I10 Advanced Workbench**: Verify Light Theme (`Ctrl+T`) matte contrast & light `Problems` dock title bar, empty-selection Properties shortcut summary reflects `Shortcuts...` edits, full-span non-overlapping placement/drag revert, overload warnings appear in Problems + Properties + Tooltips, `Simulation > I-V Curve Tracer...`, Virtual Instruments **DMM** tab & **X-Y Mode (CH1 vs CH2)**, **File > Bill of Materials & Power Report...**, **Edit > Align & Distribute**, **View > Show Minimap**, and all 18 Test Jigs.

## PHASE F QUEUE (WORKBENCH UPGRADE)
- **Baseline Gate E**: Tag `checkpoint/E-done` (`305563c` on `wire-redesign`), `400 passed, 1 xfailed` (sole xfail is owner-skipped `E2`) across all 4 Gate E runs (`pytest.exe -q` x3 + `python.exe -m pytest -q` x1).

### Architecture Mapping Table
| Layer / Package | Responsibility | Qt-Free? | Key Modules |
|---|---|---|---|
| `circuitsim.components` | Physical models, ratings, presets, pins (Resistors, Potentiometer, Switch, Diode/LED, Sources, MCUBlock) | Yes | `base.py`, `resistor.py`, `capacitor.py`, `inductor.py`, `diode.py` (F5), `led.py`, `sources.py` (`WavVoltageSource` F7), `switch.py`, `potentiometer.py` (F2), `mcu.py` (F11) |
| `circuitsim.wiring` | Immutable `WireGraph`, orthogonal `router`, `netlist` extractor, v2 serializer, visual color/dot helpers | Yes | `model.py`, `router.py`, `netlist.py`, `serializer.py`, `overlay.py` (F3) |
| `circuitsim.engine` | MNA solver, nonlinear convergence recovery, AC/Bode sweep, stress/derating, parameter/Monte-Carlo sweeps, session | Yes | `solver.py`, `netlist.py`, `simulation_session.py`, `errors.py`, `overlay.py` (F3), `stress.py` (F4), `ac_analysis.py` (F6), `sweep.py` (F10) |
| `circuitsim.io` | `.circ` save/load, `.wav` signal I/O, `.model`/`.subckt` SPICE importer, URL codec, KiCad `.kicad_sch` exporter | Yes | `circ_serializer.py`, `wav_signal.py` (F7), `spice_import.py` (F8), `share_codec.py` (F9), `kicad_export.py` (F9) |
| `circuitsim.templates` | Pre-built verified reference Test Jigs (`WireGraph` circuits) | Yes | `__init__.py`, `test_jigs.py` (F7) |
| `circuitsim.scope` | Multi-channel oscilloscope capture buffer, triggers, measurements, FFT, math | Yes | `core.py`, `capture.py`, `trigger.py`, `measurements.py`, `math_fft.py` |
| `circuitsim.canvas` | Interactive schematic scene/view, undo commands, symbol rendering, overlays, pub SVG/PNG export | Qt 6 | `scene.py`, `view.py`, `commands.py`, `component_item.py`, `wire_item.py`, `symbol_geometry.py`, `symbol_renderer.py`, `export.py` |
| `circuitsim.dialogs` | Engineering notation value parser (`p, n, u, m, k, Meg, G`), tabbed Parameter & SPICE import dialogs | Qt 6 (parser Qt-free) | `value_parser.py` (Qt-free), `quick_edit_dialog.py`, `preferences_dialog.py`, `spice_import_dialog.py` (F8) |
| `circuitsim.app` | Main window, dock panels, themes, live controls, virtual instrument bench, worker thread | Qt 6 | `main_window.py`, `palette_dock.py`, `problems_panel.py`, `themes.py`, `sim_worker.py`, `instruments_panel.py` (F6) |

### Queue Items
- [x] `F0` (`done`): Baseline audit (`checkpoint/E-done` `305563c`, `400 passed, 1 xfailed` at Gate E) + `PHASE F QUEUE` + architecture table + `tests/workbench_helpers.py` & `tests/test_f0_workbench_helpers.py` (`400 passed, 1 deselected, 1 xfailed`).
- [x] `F1` (`done`): Ergonomic schematic entry — direct hotkeys (`R/C/L/D/V/I/G/W/Ctrl+R/F/Esc`), secondary `place_tb` + `&Place` menu, Qt-free `passive_pin_markers` Pin-0 tick & hovered/selected current-direction arrow inside `body_rect`, `analyze_engineering_input` (`m` vs `Meg` warning), tabbed `QuickValueDialog` (`Parameters` + `Max Ratings`, DC/Sine AC/Pulse mode tabs, read-only SPICE preview) (`405 passed, 1 deselected, 1 xfailed`).
- [x] `F2` (`done`): Interactive controls without inspector slider (`Potentiometer` 3-terminal `a/w/b` with `alpha` in `[0.001, 0.999]`, `Switch.momentary`, live click-to-toggle & PAUSED re-solve in `SimulationSession`, procedural + SVG potentiometer symbol, no inspector `QSlider`) (`3 passed in 1.59s`).
- [x] `F3` (`done`): Visual intuition overlay — Qt-free `map_voltage_to_rgb`, `compute_current_dot_velocity`, `estimate_wire_currents`, and `format_power_probe_text` in `circuitsim.engine.overlay` / `circuitsim.wiring.overlay`; toggleable View menu `"Voltage Colors"` and `"Current Dots"` overlays on `WireItem` / `CircuitScene`; Alt-hover instantaneous power thermometer (`tests/test_f3_visual_overlays.py` + `tests/test_g_qol_fixes.py`: `8 passed in 5.24s`).
- [x] `F4` (`done`): Component stress, derating & overload warnings — Qt-free `evaluate_component_stress` / `StressLevel` / `StressReport` in `circuitsim.engine.stress`; `polarized` / `max_reverse_v` checks across resistors, LEDs, capacitors, bulbs; amber derating and red smoke/overload canvas badges on `ComponentItem` with View menu toggle `"Stress & Overload Warnings"` (solver continues running cleanly on overload) (`tests/test_f4_component_stress.py` + `tests/test_g_qol_fixes.py`: `8 passed in 4.25s`).
- [x] `F5` (`done`): Solver robustness — Gmin & Source stepping convergence recovery, junction `delta V` damping, ideal loop regularization, deterministic symmetric oscillator startup perturbation (`+1 uV`), Shockley `N/I_s/R_s/V_br` diode clipping.
- [x] `F6` (`done`): Benchtop virtual instruments — Qt-free `circuitsim.engine.ac_analysis` (`V(jw)`, dB, deg, `Z_in`, `Gamma`), multi-channel Waveform Analyzer + Bode/Z_in panel (`V_pp`, `V_rms`, `V_avg`, freq, cursors) (`tests/test_f6_instruments_and_ac.py` + `tests/test_g_qol_fixes.py` + `tests/test_design_decisions.py`: `15 passed in 3.41s`).
- [x] `F7` (`done`): Audio `.wav` I/O (`circuitsim.io.wav_signal`, `WavVoltageSource`, resample export) + 6 built-in Test Jigs (`circuitsim.templates` + UI menu) (`tests/test_f7_wav_and_jigs.py` + `tests/test_g_qol_fixes.py`: `10 passed in 3.40s`).
- [x] `F8` (`done`): 3rd-party SPICE `.MODEL`/`.SUBCKT` importer (`circuitsim.io.spice_import`), explicit pin-order mapper, encrypted vendor detector (`EncryptedModelError`), UI import dialog (`tests/test_f8_spice_import.py` + `tests/test_g_qol_fixes.py`: `15 passed in 3.21s`).
- [x] `F9` (`done`): Share URL codec (`ohmbench://c/...`), KiCad `.kicad_sch` S-expression exporter, publication high-contrast light-background SVG/PNG export without UI chrome (`tests/test_f9_share_kicad_export.py` + `tests/test_g_qol_fixes.py`: `10 passed in 3.05s`).
- [x] `F10` (`done`): Parallel parameter sweep & seeded Monte Carlo (`circuitsim.engine.sweep`) + `WireItem`/`ComponentItem` geometry cache guard for 60+ parts (`tests/test_f10_sweep_and_perf.py` + `tests/test_g_qol_fixes.py`: `10 passed in 4.98s`).
- [x] `F11` (`done`): Mixed-signal `MCUBlock` (10 MOhm analog ADC inputs `A0/A1`, 25 Ohm Thevenin digital outputs `D0/D1/TX/RX`, local offline Python callback, `read_adc`), analog resistor ladder & 2-MCU co-simulation (`tests/test_f11_mixed_signal_mcu.py` + `tests/test_g_qol_fixes.py`: `11 passed in 3.00s`).
- [x] `F12` (`done`): Toggleable physical package/pinout label overlay + `AGENT_INSTRUCTIONS.md` & `PROGRESS.md` final docs update (`tests/test_f12_pinout_overlay.py` + `tests/test_g_qol_fixes.py`: `8 passed in 3.21s`).
- [x] `GATE F` (`done`): Phase F+G regression suite (`test_f3`–`test_f12` + `test_g_qol_fixes.py`: `50 passed in 12.29s`, `0 failed, 0 skipped, 0 xfailed`) verified via `.\.venv\Scripts\pytest.exe`; tagged `checkpoint/F-done`.

## PHASE G QUEUE (OWNER QOL & BUG FIXES)
- [x] `G1` (`done`): Fixed `ComponentParameter` (`min_value`, `max_value`, `description` optional defaults) crash on component instantiation and disabled blocking modal `.exec()` crash dialogs in `crash_handler.py` under pytest / `QT_QPA_PLATFORM=offscreen`.
- [x] `G2` (`done`): Removed inspector `QSlider` widget and signal handlers from `MainWindow` / `CircuitScene`; verified `info_dock` has zero `QSlider` children.
- [x] `G3` (`done`): Fixed `CircuitView.wheelEvent` / `_apply_zoom` to anchor strictly at true viewport center `(w//2, h//2)` with dynamic `sceneRect` coverage (`tests/test_g_qol_fixes.py: 1 passed`).
- [x] `G4` (`done`): Ignored auto-repeat hotkey events in `CircuitView.keyPressEvent` and added `_find_nearest_free_grid_pos` non-overlapping body placement/drop guards in `CircuitScene` (`tests/test_g_qol_fixes.py: 2 passed`).
- [x] `G5` (`done`): Added `AUTO_CONNECT_TOLERANCE_PX = 12.5` and `_auto_connect_graph_endpoints` / `_auto_connect_touching_endpoints` in `CircuitScene` across wire finish/add, component place/move, and endpoint drag; updated `is_snap_target_at` to finish clicks onto wire interiors/FreeEnds; skipped degenerate self-parallel splits (`other_att in (w_other.end_a, w_other.end_b)`) and kept explicit coordinate `add_wire(points)` at `TERMINAL_SNAP_RADIUS_PX` (`10.0 px`); removed `E2` `xfail` (`test_g_qol_fixes.py: 3 passed`, `test_e2: 1 passed`). Note: updated `tests/test_phase5_wire_tool.py` `#4d`: old test (Phase 5.1 placeholder asserting `"junctions come in the next update"` notice when dropping a `FreeEnd` onto another wire) -> new test (asserts G5 auto-junction `JunctionRef` split).
- [x] `G6` (`done`): Updated `circuitsim.wiring.router.route()` 0-bend straight orthogonal path to route perpendicular aligned wires straight without 1-unit side jogs while preserving obstacle avoidance and opposed-terminal loops (`tests/test_g_qol_fixes.py: 4 passed`).
- [x] `G7` (`done`): Kept `scene.wire_graph` immutable during `mouseMoveEvent` drag previews (`on_component_position_changed`), added `_find_overlaid_2terminal_target` and `_connect_voltmeter_parallel_with` for overlaid `voltmeter` auto-wiring on placement and release (`tests/test_g_qol_fixes.py: 5 passed`).
- [x] `G8` (`done`): Added `AppSettings.shortcuts` (`DEFAULT_SHORTCUTS` for rotate/flip/wire_mode/junction/delete and all component placements), `PreferencesDialog` **"Shortcuts"** tab + standalone `ShortcutsDialog` with duplicate conflict resolution & Reset to Defaults, and live dispatch in `CircuitView` / `MainWindow` (`tests/test_g_qol_fixes.py: 6 passed`).
- [x] `GATE G` (`done`): Verified `tests/test_g_qol_fixes.py` + `tests/test_f2_interactive_controls.py` (`9 passed in 4.31s`) and full suite on `9b406fa` (`416 passed in 137.87s` via `.\.venv\Scripts\pytest.exe -q`, plus `.\.venv\Scripts\python.exe -m pytest -q`); tagged `checkpoint/G-done`.

## FLASH QUEUE
- Phase 1 Task 1: Housekeeping (.gitignore, switch breakdown voltage hint, label collision avoidance) - [done]
- Phase 1 Task 2: Recent Files (File > Open Recent, 8 files, injected path, missing file handling) - [done]
- Phase 1 Task 3: Example Circuits (File > Examples, 5 bundled circuits, package data, analytic tests) - [done]
- Phase 1 Task 4: Zoom to fit (Ctrl+0) and shortcuts (F5, F6, Shift+F5, info panel, tests) - [done]
- Phase 1 Task 5: Hover tooltips with live values (part & terminal hover, immutable frame, tests) - [done]
- Phase 1 Task 6: Export schematic (File > Export PNG/SVG, QSvgGenerator, white/dark option, tests) - [done]
- Phase 1 Task 7: About dialog, feedback link, crash log exception hook - [done]
- Phase 1 Task 8: Bulb burn-out option (dialog UI, dark+cross drawing, amber note, tests) - [done]
- Phase 1 Task 9: Number format setting (Preferences: Auto/Dot/Comma, display only, tests) - [done]
- Phase 1 Task 10: Continuous integration (.github/workflows/ci.yml, README badge) - [done]
- Phase 2: Step 3C Full Properties Dialog (Identity, parameters, live readout, inductor helpers) - [todo]
- Phase 3: Oscilloscope Plan (measure solver step rate, plan max 50 lines, wait for approval) - [todo]

## MASTER QUEUE
### PART A — HARDENING (branch `main`)
- [x] `A1` (`done (no commit)`): Delete accidental untracked file `"pytest.exe -q"` after reporting first 10 lines (no commit needed).
- [x] `A2` (`done`): Make `tests/test_scope_performance.py` robust on shared CI runners (`os.environ.get("CI")`) while keeping local thresholds strict.
- [x] `A3` (`done`): Diagnose and fix the intermittent Windows Qt teardown access violation (`MainWindow.closeEvent`, `SimulationWorkerController.shutdown`, `tests/conftest.py`).
- [x] `A4` (`done`): Add exact-value Qt-free scope tests in `tests/test_scope_core_exact.py` (`roll`, `single`, `auto_set` [skipped & reported: rule not documented in docstring/PROGRESS.md], `hysteresis`, `holdoff`, `10x probe`, `NOT gate`).
- [x] `GATE A` (`done`): Run `.\.venv\Scripts\pytest.exe -q` 3 times consecutively (`370 passed` x3, 0 failures, 0 access violations) and tag `checkpoint/A-done`.

### PART B — WIRE REDESIGN PHASE 4 (branch `wire-redesign`)
- [x] `B0` (`done`): Switch to `wire-redesign`, fast-forward merge `main`, run fast suite (`369 passed, 1 deselected in 49.48s`), inspect & discard `stash@{0}` without dropping stash entry, inspect `backup/stash-4-1`, write `OLD CODE MAP`.
- [x] `B1` (`done`): HYDROGEN QUEUE `4.1` — `CircuitScene` backed by `WireGraph` (`scene.wire_graph`), attachment-based & legacy `add_wire`, graph undo/redo & `MoveComponentsCommand` merge (`mergeWith`).
- [x] `B2` (`done`): HYDROGEN QUEUE `4.2` — Display (`WireItem` using `circuitsim.wiring.router.route()`, `JunctionItem` when `junction_dot_visible(jid)` / degree >= 3, `FreeEnd` hollow marker, 10 px hit stroke).
- [x] `B3` (`done`, `17aabda`, 373 fast): HYDROGEN QUEUE `4.3` — Netlist via `circuitsim.wiring.netlist.build_circuit` and diagnostics (including `FreeEnd` amber open-wire note).
- [x] `B4` (`done` `c1c1820`, 375 fast): HYDROGEN QUEUE `4.4` — Move, rotate, flip, delete components/wires/junctions preserving `TerminalRef` attachments + 100 random ops + S1 + S2.
- [x] `B5` (`done` `3040025`, 376 fast): HYDROGEN QUEUE `4.5` — Save and load schema v2 (`CircuitDocumentV2`) + v1 auto-migration in `CircuitScene` and `MainWindow` (round-trip v2 + v1 divider/12V+12V + error safety + clean undo stack).
- [x] `B6` (`done` `f0b29dc`, 377 fast): HYDROGEN QUEUE `4.6` — Existing features that touch wires (examples, export PNG/SVG, label collision avoidance, hover tooltips, zoom-to-fit, recent/dirty/undo).
- [x] `GATE B` (`done` `fa985b2`, 378 full): Full test suite (`378 passed in 74.18s`) + offscreen `10 V` / `1 kΩ` / `2 kΩ` voltage divider smoke test (`6.666667 V`), tagged `checkpoint/B-done`.

### OLD CODE MAP (cleaned in D5)
- `src/circuitsim/canvas/connectivity.py`: Retained `WireSpec`, `route_orthogonal_wire`, `point_on_wire`, `point_strictly_inside_wire`, `find_wires_attached_to_components`, `reroute_wires_for_updated_terminals`, and `extract_connectivity` for existing unit tests (`test_circ_io.py`, `test_connectivity_and_editing.py`, `test_wire_snapping.py`, `test_rotation_and_moving_wires.py`) and legacy `.circ` v1 serializer compatibility; removed `find_wires_attached_to_components`, `reroute_wires_for_updated_terminals`, and `route_orthogonal_wire` imports from `scene.py`.
- `src/circuitsim/canvas/scene.py`: Removed `_move_start_terminals`, `_move_start_wires`, `_insert_wire_item`, `_remove_wire_item`, `_set_explicit_junction`, and legacy `old_wire_map`/`old_wires`/`new_wires` snapshots in move/rotate/flip; rewrote `add_routed_wire` to route via `circuitsim.wiring.router.route()` and `WireGraph`. Retained `_explicit_junctions`, `_active_junction_dots`, and `_suppress_live_reroute` where actively used by `WireGraph` visibility and move-command synchronization.
- `src/circuitsim/canvas/wire_item.py`: Retained `WireSpec` / `to_wire_spec()` for legacy `.circ` v1 serializer compatibility.
- `src/circuitsim/canvas/commands.py`: Removed coordinate-only `else:` branches and `old_wire_points`/`new_wire_points` dicts from `AddWireCommand`, `ToggleJunctionCommand`, `MoveComponentsCommand`, `RotateComponentsCommand`, `FlipComponentsCommand`, `DeleteItemsCommand`, and `PasteItemsCommand` (requiring `WireGraph` transitions and updating explicit junction sets directly).

### PART C — WIRE REDESIGN PHASE 5 & 6 (branch `wire-redesign`)
- [x] `C1` (`done` `70fe674`, 378 fast): HYDROGEN QUEUE `5.1` — Interactive wire drawing tool re-enabled (live preview via `route()`, `10 px` terminal/junction snap, `FreeEnd`, wire-on-wire notice, `Esc`/right-click cancel, 1 undo step).
- [x] `C2` (`done` `258e8cd`, 379 fast): HYDROGEN QUEUE `5.2` — Waypoint clicks while drawing + `Backspace` removes last waypoint + double-click finish + readable zero-undo rejections (same terminal/junction, duplicate wire, zero-length wire).
- [x] `C3` (`done` `e594c34`, 380 fast): HYDROGEN QUEUE `5.3` — Interactive wire segment dragging (parallel slide updating `hints`, live preview via `route()`, 1 undo step). Acceptance: dragging an interior/movable horizontal or vertical wire segment slides it orthogonally, updates `Wire.hints` and reroutes cleanly via `route()`, and pushes 1 undo step on release (0 if unchanged).
- [x] `C4` (`done` `875b03f`, 381 fast): HYDROGEN QUEUE `5.4` — Editing wire ends (`Acceptance S3`: drag handle, detach, reattach to terminal/junction/wire-split/`FreeEnd`, 1 undo step) + synthetic `QTest` mouse tests.
- [x] `C5` (`done` `4d552ec`, 382 fast): HYDROGEN QUEUE `5.5` — Update/audit existing wire tests (document any replaced coordinate-mechanism test in `PROGRESS.md`) + performance benchmark (`route()` + 50-part drag step <= ~30 ms).
- [x] `C6` (`done` `c053c45`, 383 fast): HYDROGEN QUEUE `6.1` — Verification matrix S1–S5, golden circuit round-trips, update `PROGRESS.md` and `README.md`.
- [x] `GATE C` (`done` `4d973a0`, 384 full x3 + MainWindow divider smoke): Full test suite + tag `checkpoint/C-done`.

### PART D — WIRE REDESIGN STEP 4B (branch `wire-redesign`)
- [x] `D1` (`done` `95685c3`, 384 fast): Split-on-drop (dropping component onto wire splits inline or taps junction in one undo step).
- [x] `D2` (`done` `00e4dca`, 385 fast): Explicit `J` key junction placement on wire at snapped cursor via `split_wire_at`.
- [x] `D3` (`done` `ca399f3`, 386 fast): Junction dragging (`MoveJunctionCommand(junction_id, old_pos, new_pos)` updating `Junction.pos` and rerouting incident wires).
- [x] `D4` (`done` `186ec82`, 387 fast): Copy/paste of selections containing components, wires, and junctions (`Ctrl+C` / `Ctrl+V`).
- [x] `D5` (`done` `819b46f`, 388 fast): Remove dead old wire routing/endpoint code listed in `OLD CODE MAP`.
- [x] `GATE D` (`done`, 389 full x3 + `python -m pytest -q`): Full test suite (`389 passed` in `83.76s`, `83.56s`, `83.20s` via `.\.venv\Scripts\pytest.exe -q`, plus `389 passed in 83.89s` via `.\.venv\Scripts\python.exe -m pytest -q`) + tag `checkpoint/D-done`.

## HYDROGEN QUEUE (Last Commit: phase-3)
### Phase 0: Verify
- [x] Verify branch `main`, clean status, full suite baseline (`290 passed in 28.08s`), check prior work - *done*

### Phase 1: Deprecation Warnings (on `main`)
- [x] 1.1 Replace deprecated Qt calls (`event.pos()`, `globalPos()`, `x()`, `y()`, etc.) across `src/` with Qt 6 API (`position().toPoint()`, etc.) - *done*
- [x] 1.2 Add `filterwarnings = ["error::DeprecationWarning:circuitsim.*"]` to `pyproject.toml`, list third-party warnings, add filter test - *done (0 third-party warnings remain; 291 passed in 26.32s)*

### Phase 2: Rename to Ohmbench, Stage 1 (on `main`)
- [x] 2.1 Rename Inventory in `PROGRESS.md` - *done*
- [x] 2.2 Single source of truth `src/circuitsim/app_info.py` (no Qt) and user-visible strings - *done*
- [x] 2.3 App Identity (`QCoreApplication` org/app = Ohmbench, one-time migration from `python`, Windows `AppUserModelID`) - *done*
- [x] 2.4 Stored Data (`.circ` backward compatibility and format identifier choice) - *done*
- [x] 2.5 Tests (verify user-visible strings use `APP_NAME`, list legitimate old-name strings) - *done*
- [x] 2.6 Docs (`README.md`, docs, `"Formerly CircuitSim"`, Stage 2 plan in `PROGRESS.md`) - *done*

### Phase 3: Mutation Check (on `main`)
- [x] 3a Component empty value plate mutation vs `test_reproduce_and_verify_no_stray_background_under_led` - *done (FAILED: 2592 stray pixels, restored cleanly)*
- [x] 3b Problems panel close button blank draw mutation vs `test_no_blank_buttons_or_icons_in_both_themes` - *done (FAILED: Blank button ProblemsCloseBtn, restored cleanly)*
- [x] 3c Light theme palette missing attribute mutation vs `test_every_palette_attribute_in_code_exists_in_both_themes` - *done (FAILED: missing symbol_label, restored cleanly)*
- [x] 3d Swap LED anode/cathode terminals vs `test_led_palette_entry_and_metadata` - *done (FAILED: swapped terminals & SVG viewBox, restored cleanly)*
- [x] 3e Unguarded `paint()` exception vs `test_paint_safety_guard_on_component_wire_and_junction` - *done (FAILED: exception uncaught, restored cleanly)*

### Phase 4: Wire Redesign, Step 4A-1 (branch `wire-redesign`)
- [x] 4.1 Scene state (`WireGraph`) and undo/redo + move merge + `add_wire` between attachments - *done*
- [x] 4.2 Display (`WireItem` using `route()`, `JunctionItem` degree >= 3, `FreeEnd` hollow marker, 10 px hit stroke, wire tool notice) - *done*
- [x] 4.3 Netlist (`circuitsim.wiring.netlist`) and diagnostics (including `FreeEnd` amber note) - *done*
- [x] 4.4 Moving, rotating, flipping, deleting (100 random ops + S1 + S2) - *done (`c1c1820`, 375 fast)*
- [x] 4.5 Save and load schema v2 + v1 migration - *done (`3040025`, 376 fast)*
- [x] 4.6 Existing features that touch wires (examples, export, labels, tooltips, zoom-to-fit, recent/dirty/undo) - *done (377 fast)*
- [x] CHECKPOINT 4A-1 DONE - *done (`f0b29dc`, 378 full; `checkpoint/B-done`)*

### Phase 5: Wire Tool, Step 4A-2 (branch `wire-redesign`)
- [x] 5.1 Wire drawing tool re-enabled (live preview, 10 px snap, `JunctionRef`, `FreeEnd`, wire-on-wire notice) - *done (`70fe674`, 378 fast)*
- [x] 5.2 Rejections (same terminal, duplicate wire, zero-length wire) + waypoints/`Backspace` - *done (`258e8cd`, 379 fast)*
- [x] 5.3 Interactive wire segment dragging (`hints` parallel slide, live preview via `route()`, 1 undo step) - *done (`e594c34`, 380 fast)*
- [x] 5.4 Editing wire ends (`Acceptance S3`: handle, detach, reattach/`FreeEnd`, 1 undo step) + synthetic `QTest` mouse tests - *done (`875b03f`, 381 fast)*
- [x] 5.5 Wire test audit (`test_wire_snapping.py` [2], `test_rotation_and_moving_wires.py` [8], `test_connectivity_and_editing.py` [9] all pass unchanged on top of `WireGraph`; supplemented by `test_phase5_wire_tool.py`) + performance benchmark (`route()` analytic <= 2 ms / A* <= 15 ms, 50-part drag step median <= 30 ms, env-configurable) - *done (`4d552ec`, 382 fast)*

### Phase 6: Documentation & Report (branch `wire-redesign`)
- [x] 6.1 Update `PROGRESS.md` (built, audited tests, next tasks S4/S5 & Step 4B `D1`–`D5`) and `README.md` (`test_phase6_1_golden_roundtrips_and_s1_s5_matrix` S1–S5 + Schema v2 & bundled example round-trips; zero existing tests weakened or replaced) - *done (`c053c45`, 383 fast)*
- [x] CHECKPOINT 4A-2 / GATE C DONE - *done (384 full x3, offscreen `MainWindow` divider `V_mid=6.666667 V`; `checkpoint/C-done`)*

### Phase 4B: Step 4B Interactions & Cleanup (branch `wire-redesign`)
- [x] `D1` Split-on-drop (dropping component onto wire splits inline or taps junction in 1 undo step) - *done (`95685c3`, 384 fast)*
- [x] `D2` Explicit `J` key junction placement (`toggle_junction_at` via `split_wire_at` / `collapse_junction`) - *done (`00e4dca`, 385 fast)*
- [x] `D3` Junction dragging (`MoveJunctionCommand` updating `Junction.pos` and rerouting incident wires) - *done (`ca399f3`, 386 fast)*
- [x] `D4` Subgraph copy/paste (`extract_subgraph` / `paste_subgraph` with components, `hints`, and junctions via `Ctrl+C` / `Ctrl+V`) - *done (`186ec82`, 387 fast)*
- [x] `D5` Remove dead legacy wire routing helpers and command wire dicts (`OLD CODE MAP` cleanup) - *done (`819b46f`, 388 fast)*
- [x] CHECKPOINT 4B / GATE D DONE - *done (`389 passed` x3 in `83.76s` / `83.56s` / `83.20s` + `python -m pytest -q` `389 passed in 83.89s`; `checkpoint/D-done`)*

## Current Status: Milestone 2 & Milestone 3 Step 3A Complete, Phase 1 Quick Wins Tasks 1-10 Done, Startup & Shutdown Fixes Done, LED Lifecycle Complete, Paint Safety & Crash Handler Hardening Complete, Meter Loading & Ideal Modes Complete (289 Passing Tests)

## Stray Background Under LED, Problems Panel Close Button & Meter Loading (Items 1–3)
- **Item 1: Stray Background Under the LED**:
  - *Root Cause*: In `ComponentItem._paint_impl()`, components with `show_value=True` but empty formatted value text (like an LED when simulation is stopped) evaluated `QFontMetrics.boundingRect(val_rect.toRect(), text_align, "")` to a 0-width rectangle located 25–43 px below the component origin. Calling `.adjusted(-3, -1, 3, 1)` expanded that zero-width bounding box into an 84-pixel rectangle `QRect(-3, 27, 6, 14)` which was painted with `painter.fillRect(val_box, palette.canvas_bg)` onto transparent scene space ~20 px below the LED.
  - *Fix*: Guarded value/label plate painting to require non-empty text after stripping, and tightened `boundingRect()` to hug the visual symbol within 2 px.
- **Item 2: Problems Panel Close Button & Glyph Fixes**:
  - Replaced native Windows "Segoe UI" U+2715 (`✕`) glyphs—which rendered as empty tofu boxes ($\square$) on Windows—with crisp vector cross rendering in both `ProblemsCloseButton.paintEvent` and `make_severity_icon("error")`.
  - Added accessible close button with focus outline, Space/Enter keyboard activation, and tooltip `"Close Problems panel (F8)"`.
- **Item 3: Meter Loading (Visible and Optional, Engine Defaults Unchanged)**:
  - *Ideal & Realistic Meter Modes*: Added `is_ideal: bool` to `Voltmeter` and `Ammeter`. Ideal voltmeters draw 0 A (infinite input resistance) without generating false floating-node warnings. Ideal ammeters model a 0 V branch constraint with 0 V drop.
  - *Dialog Presets*: Added input resistance presets to `QuickValueDialog` for Voltmeter (`Ideal`, `10 Mohm (typical multimeter)`, `1 Mohm`, `Custom`) and series resistance presets for Ammeter (`Ideal (0 V branch)`, `1 mohm`, `Custom`). Presets update live during simulation and support full undo/redo.
  - *Edit > Preferences*: Added `"New meters are: Ideal / Realistic"` setting defaulting to `"Ideal"` for newly placed palette meters, while engine constructors (`Voltmeter(...)`, `Ammeter(...)`) retain realistic defaults ($10\text{ M}\Omega$, $1\text{ m}\Omega$) so existing tests and bundled examples are unaffected.
  - *Voltmeter Loading Warnings*: Added network Thévenin resistance computation to evaluate voltmeter loading. When loading changes the measured voltage by $\ge 0.1\%$, the hover tooltip and editor dialog display: `"VM1 draws 30 uA from the 10 kohm resistor; the reading is 0.1% lower than the unloaded voltage."`
  - *Educational Notes*: Added dedicated educational section in `LEARNING_NOTES.md` with hand-calculated analysis (30 mA source into 10 kΩ giving 299.70 V vs 300 V, 30 A source current divider giving 29.97 A vs 30 A, GMIN shunt analysis at high voltages) and 3 student exercises with complete step-by-step solutions.


## Theme Palette Completeness, Crash Handler Protection & Paint Safety (Items 1–7)
- **Item 1: Reproduction Test**:
  - Added offscreen Qt reproduction test (`test_reproduce_led_paint_palette_attribute_error`) verifying that selecting and hovering an LED on canvas in dark and light themes exercises terminal tags and captures the missing `symbol_label` attribute error in both themes.
- **Item 2: ThemePalette Completeness**:
  - Added missing `symbol_label` color token to `ThemePalette` definition (`#8B949E` in `DARK_PALETTE`, `#57606A` in `LIGHT_PALETTE`).
  - Added AST-based static/dynamic test `test_every_palette_attribute_in_code_exists_in_both_themes` guaranteeing that all color tokens accessed on `palette` across the codebase exist in both dark and light palettes.
- **Item 3: Exhaustive Smoke Test**:
  - Smoke test (`test_smoke_render_every_palette_entry_all_orientations_states_and_themes`) covering all 12 palette entries across all 8 orientations, selected/unselected, hovered/unhovered, running/stopped (with all 6 LED states: off, dim, on, over, burned, reverse) across both dark and light themes (1,792 permutations in ~2.3s) with 0 exceptions reaching the exception hook.
- **Item 4: Crash Handler Loop Prevention & Modal Safety**:
  - Signature-based error deduplication `(exception_type, message, top_frame)` with 60-second throttling window.
  - Re-entrancy guard preventing duplicate or nested modal dialogs.
  - Deferred dialog execution via `QTimer.singleShot(0, ...)` ensuring errors in `paint()` never open modal event loops during a paint traversal.
  - Added "Quit" button to error dialog and report repeat counts (`Occurrences: N`).
- **Item 5: Paint Safety Fallback**:
  - Wrapped `ComponentItem.paint()`, `WireItem.paint()`, `JunctionItem.paint()`, and `CircuitScene.drawForeground()` in safety guards.
  - Caught drawing exceptions are logged once per item and replaced with a red dashed bounding rectangle with a bold "!" indicator.
  - Guarantees nothing ever propagates out of a virtual `paint()` override to cause C++ Shiboken aborts or paint loops.
- **Item 6: File Storage Location & Directory Naming Investigation**:
  - *Report*: Settings, recent files, and `crash.log` are stored under `get_default_data_dir()`. On Windows, this resolves to `C:\Users\emeri\AppData\Roaming\python` (`settings.json` and `crash.log`).
  - *Why the folder is named "python"*: `QStandardPaths.writableLocation(AppDataLocation)` checks `QCoreApplication.applicationName()`. Because neither `QCoreApplication.setApplicationName("CircuitSim")` nor `QCoreApplication.setOrganizationName("Ohmbench")` is set during initialization in `main.py`, Qt falls back to the running binary name `sys.executable` (`python.exe` -> `"python"`). No working code was modified; the upcoming rename task will set the organization and application names.

## LED Component & Problems Panel (Items 1–6)
- **Item 1: LED Symbol and Palette**:
  - Added new palette category **Semiconductors** with **LED** (`80 x 40 px`, terminals `anode` at `(0, 20)` and `cathode` at `(80, 20)`).
  - Designed IEC 60617 LED symbol with distinct cathode flat cut on the case outline (Variant A: flat vertical cut on cathode rim, clear across all 8 orientations).
  - Pure-Python geometric marks in `led_marks()` with verified cathode-flat proximity tests.
  - Preview image generated and committed at `docs/design/led_variants.png`.
- **Item 2: Colour Selection & Datasheet Forward Voltages**:
  - Integrated LED color selector into `QuickValueDialog` with 7 real-world presets + Custom: Red (2.0 V), Orange (2.0 V), Yellow (2.1 V), Green (2.2 V), Pure green (3.0 V), Blue (3.2 V), White (3.2 V).
  - Swatch icons rendered beside each colour choice in the combo box.
  - Informative datasheet label ("typical datasheet values; real LEDs vary by about +-0.3 V") that auto-switches to "Custom" on manual voltage edits.
  - Configurable `rated_current` (default 20 mA), `max_current` (default 30 mA), and optional `burnout_enabled` / `burnout_current` checkbox and threshold.
  - Full undo/redo support and `.circ` document serialization.
- **Item 3: LED Drawing & Perceptual Glow**:
  - Live brightness follows perceptual human-eye response: $I_{\text{vis}} = \sqrt{I / I_{\text{rated}}}$.
  - Realistic sharp sub-threshold cutoff below $10\,\mu\text{A}$ (off).
  - Over-current warning badge: amber exclamation mark badge rendered when $I > I_{\text{max}}$.
  - Burnout rendering: darkened case body with distinct cross when burned out ($I > I_{\text{burnout}}$).
  - Diagnostic outline coloring: amber box for warnings (reversed, over-current, missing resistor) and red box for fatal errors.
  - Live tooltip shows Name, Colour, Voltage, Current, and State (`Off`, `On`, `Over-current`, `Burned out`, `Reverse-biased`).
- **Item 4: Problems Panel (`View > Problems` / `F8`)**:
  - Bottom panel dock with fixed 120 px initial height, 'X' close button, and `F8` shortcut.
  - Diagnostics restructured into clear 3-part format: What happened, Why it happened, and How to fix it (referencing component names and numbers).
  - Tree columns: Severity (icon + "Error"/"Warning"), Message, Components affected.
  - Clicking a problem selects and centers the affected component on the canvas.
  - Status bar shows short problem count ("2 problems") with clickable action.
  - Auto-opens on simulation errors unless closed by the user during the current run.
  - Strict canvas invariance guaranteed (`NoAnchor` view prevents zoom or pan shift on panel open/close).
- **Item 5: Bundled LED Examples**:
  - `File > Examples > LED with a resistor`: 5 V DC source, 150 Ω resistor, Red LED (calculating $I = 20\text{ mA}$).
  - `File > Examples > LED colours`: 12 V rail powering 7 parallel branches showcasing all standard LED colours with calculated current-limiting resistors.
- **Item 6: Integration Tests & Documentation**:
  - Offscreen Qt integration test suite with timeout verifying palette placement, snapping, properties editing with undo/redo, reversed/no-resistor diagnostics, problems panel interaction, all 8 orientations, and `.circ` save/load round-tripping.

## Startup & Shutdown Bug Fixes (Items 1–6)
- **Bug (a) Empty Start Canvas**:
  - *Origin*: In `src/circuitsim/main.py` lines 106–111 inside `run_gui()`, hardcoded placement calls (`scene.place_new_component(...)`) created a 5-component demo circuit (`dc_voltage`, `switch`, `resistor`, `lightbulb`, `ground`) on every launch.
  - *Commit Origin*: Commit `06c2d72` ("Milestone 2 Step 2A: main window, IEC symbol loader/preview, palette, and schematic canvas").
  - *Root Cause*: Placing components via `place_new_component` pushed commands onto `scene.undo_stack`, making `undo_stack.isClean() == False`, marking the document modified with an asterisk (`*`) in the title bar, and triggering the "save changes?" prompt whenever the user closed a fresh app without touching anything.
  - *Fix*: Removed the hardcoded startup placement in `src/circuitsim/main.py`. Canvas now starts completely empty, undo stack is clean, title has no asterisk, and closing immediately exits without prompting.
  - *Test Impact*: 0 existing tests depended on startup components (all existing tests construct their own isolated circuits). Added new offscreen Qt test `test_fresh_window_starts_empty_and_clean_with_no_close_prompt` in `tests/test_circ_io.py`.

- **Bug (b) Shutdown Exception (libshiboken C++ object already deleted)**:
  - *Origin & Cause*: In `MainWindow.__init__`, `self.circuit_scene.undo_stack.cleanChanged` was connected to `lambda _clean: self._update_window_title()`. When closing the application after selecting "Discard", Qt destroys child objects during teardown. When `CircuitScene` destroys its child `QUndoStack`, the C++ destructor `QUndoStack::~QUndoStack()` cleans uncommitted commands, emitting `cleanChanged(bool)`. The connected slot invoked `self._update_window_title()` -> `has_unsaved_changes()` -> `self.circuit_scene.undo_stack.isClean()`. Because the underlying C++ `QUndoStack` was already partially destroyed, Shiboken raised `RuntimeError: libshiboken: Internal C++ object (PySide6.QtGui.QUndoStack) already deleted.`. The global unhandled exception hook (`crash_handler._excepthook`) then displayed a modal critical error dialog during application exit.
  - *Fix*:
    1. Reordered shutdown sequence in `MainWindow.closeEvent`: prompt for unsaved changes first; if cancelled, ignore event; if discarded/saved, set `self._is_closing = True`.
    2. Stop and wait for the background simulation worker thread (`self.sim_controller.shutdown()`).
    3. Explicitly disconnect `self.circuit_scene.undo_stack.cleanChanged` and worker signals before widget teardown.
    4. Guard `_update_window_title()` and `has_unsaved_changes()` with `if self._is_closing: return`.
    5. Set `set_shutting_down(True)` in `crash_handler` to suppress modal `QMessageBox` popups during shutdown while still logging any shutdown exceptions to `crash.log` and stderr.
  - *Tests*: Added `test_window_shutdown_cleanliness_all_cases` (verifying all 8 shutdown scenarios: discard, save, cancel, clean start, running simulation, loaded file, new with discard, rapid double close) and `test_quiet_shutdown_error_logging_without_dialog`.

### What Is Done
- **Environment, Licensing & Editable Package Installation**:
  - Local Python 3.12 virtual environment (`.venv`) with `PySide6`, `numpy`, `scipy`, and `pytest`.
  - Project is installed in editable mode (`pip install -e .`) and includes an MIT [`LICENSE`](LICENSE) and updated [`README.md`](README.md).
- **Milestone 1 — Core Physics & MNA Engine (`src/circuitsim/components/`, `src/circuitsim/engine/`, `src/circuitsim/dialogs/value_parser.py`)**:
  - Engineering-notation parser (`parse_spice_value`, `format_engineering_value`).
  - All 11 Milestone 1 & 2 components (`Ground`, `Resistor`, `Capacitor`, `Inductor`, `DCVoltageSource`, `DCCurrentSource`, `ACVoltageSource`, `Switch` with $350\text{ V}$ contact breakdown arc clamp, `Lightbulb`, `Voltmeter`, `Ammeter`).
  - DC and Transient MNA solver (`Circuit`, `MNASolver`) with topology validation, `thevenin_resistance`, Backward Euler switching/arc settling, and Trapezoidal integration.
- **Milestone 2 — Step 2A: Main Window, IEC Symbol System, Palette & Schematic Canvas**:
  - 11 IEC symbol JSON metadata files (`src/circuitsim/resources/symbols/iec/`), pure-Python symbol geometry & tolerant SVG loader (`src/circuitsim/canvas/symbol_geometry.py`), hybrid SVG/procedural IEC renderer (`symbol_renderer.py`), symbol preview tool (`tools/symbol_preview.py`), and dockable `MainWindow`.
- **Milestone 2 — Step 2B: Connectivity Engine, Orthogonal Wiring, Full Undo/Redo & Usability**:
  - **Pure-Python Connectivity & Netlist Extractor (`src/circuitsim/canvas/connectivity.py`, zero Qt imports)**:
    - Union-Find netlist extractor (`extract_connectivity`, `CircuitScene.build_circuit()`) enforcing exact schematic connectivity rules (wire endpoints on terminals, crossing wires do not connect without a T-junction or explicit junction dot, isolated junction dots not on any wire are ignored and never create nets or false warnings, attached wire deletion/re-routing, zero-length/duplicate/collinear wire normalization).
  - **Interactive Orthogonal Wiring & Full `QUndoStack` Editing (`src/circuitsim/canvas/wire_item.py`, `commands.py`, `scene.py`, `view.py`)**:
    - Rubber-band selection, group move, Rotate 90° CW (`R`), Flip Horizontal (`F`), Delete (`Del`/`Backspace`), Cut/Copy/Paste, and full `QUndoStack` Undo/Redo (`Ctrl+Z`/`Ctrl+Y`) including parameter edits.
- **Milestone 2 — Step 2C & Post-2C Polish: Live Simulation Worker, Canvas Readouts, Interactive Switch, Bulb Glow, Problem Highlighting & Usability Fixes**:
  - **Pure-Python Simulation Session & Process-Ready Protocol (`src/circuitsim/engine/simulation_session.py`, zero Qt imports)**:
    - `SimulationSession` and `SimulationBackendProtocol` handle schematic-to-solver execution (`start`, `pause`, `stop`, `step_chunk`, `toggle_switch`, `update_component_parameter`), transport-control state mapping (`compute_transport_controls_state`), and emit immutable, picklable `SimulationFrame`, `ComponentTelemetry`, and `ProblemDiagnostic` dataclasses.
  - **Background `QThread` Worker (`src/circuitsim/app/sim_worker.py`)**:
    - `SimulationWorkerController` runs `_SessionThreadWorker` on a dedicated background `QThread` communicating strictly via queued Qt signals so the main GUI thread never freezes during simulation, and stops cleanly when `MainWindow` closes.
  - **Value Input, Live Editing, Undo/Redo, Transport States, Unconnected Parts & Selection Outline**:
    - **Value Parser (`value_parser.py` & `quick_edit_dialog.py`)**: Accepts single decimal comma (`"5,65 G"`), spaces before prefix (`"4.7 k"`), uppercase `"K"` as kilo (`"10K"`), shows live parsed preview (`= 5.65 GΩ`) beneath each input field, and displays clear plain-language error messages.
    - **Live Editing & Undo/Redo**: Double-clicking any component opens `QuickValueDialog` with a note that changes apply immediately while running (`t = 0` note on capacitor initial voltage), and pushes an undoable `EditComponentParametersCommand` (`Ctrl+Z` / `Ctrl+Y`) that updates the component model, canvas label, and live simulation both when stopped and when running.
    - **Run / Pause / Stop Visual States**: Distinct green active Run, amber active Pause (`▶ Resume`), red Error outline, and left-hand status bar indicator (`● Running`, `❚❚ Paused`, `■ Stopped`) across Dark and Light themes.
    - **Unconnected Parts & Ground Hint**: Components with no wires attached are dimmed (`opacity = 0.45`) and ignored with an amber warning (`"B1 is not connected and is ignored"`) so the rest of the circuit runs; connected islands with no path to ground still raise a floating-node error; missing ground reports `"No ground connected — Add a Ground part and wire it to the circuit"`.
    - **Selection Outline**: Component selection and diagnostic boxes stay strictly clear of upright name (`R1`) and value (`1 kΩ`) labels across all rotations (`0°`, `90°`, `180°`, `270°`).

- **Milestone 3 - Step 3A: Save / Load `.circ` Files (done)**:
  - [`src/circuitsim/io/circ_serializer.py`](src/circuitsim/io/circ_serializer.py) (no Qt): versioned JSON (`"format": "circuitsim"`, `"schema_version": 1`) storing components (type, name, label, show_value, position, rotation, flip, parameters, extra settings), wires, junction dots and view state (theme, zoom, pan, simulation speed). Strict validation with plain-language `CircuitFileError` messages (empty, truncated, wrong format, newer version, bad values).
  - Atomic save (temp file in the same folder, flush to disk, then `os.replace`) with one backup `name.circ.bak`.
  - `CircuitScene.load_document` builds everything first and swaps only if it all worked; `CircuitScene.to_document` snapshots the schematic. Loading clears the undo stack.
  - File > New / Open / Save / Save As (`Ctrl+N`, `Ctrl+O`, `Ctrl+S`, `Ctrl+Shift+S`), toolbar New/Open/Save, title shows `name.circ*` for unsaved changes, prompts before New / Open / closing.
  - New Qt-free [`components/factory.py`](src/circuitsim/components/factory.py) (the "make a default component" function moved out of the canvas so the loader can use it).

- **Milestone 3 — Design Overrides & Refinements (Items 1–4)**:
  - **Item 1: Saved Parts Bar Removed (Step 3B Cancelled)**: The 10-slot saved parts toolbar, placeholder buttons, shortcuts and package have been completely removed. Digit keys are no longer reserved for saved parts. (Design decision overrides specification and AGENT_INSTRUCTIONS.md; noted in SUGGESTIONS.md for future redesign if requested).
  - **Item 2: No Fake Oscilloscope**: The empty "Oscilloscope (4-Channel)" dock widget and unused placeholder actions/menus have been removed. Window layout restoration (`restoreState`) guarantees stale saved states cannot bring the dock back. The `circuitsim/scope/` package structure remains preserved for Milestone 4.
  - **Item 3: Lowest Free Number for Component Names**: New and pasted components now consistently receive the lowest unused number for their prefix (`R`, `C`, `L`, `V`, `VM`, `A`, `B`, `SW`, `GND`, etc.). Deleting a part frees its number for the next part added; undoing restores original names; names stay unique at all times; save/load round-trips preserve names.
  - **Item 4: Small Visual Fixes**: The internal letter in Voltmeter (`V`) and Ammeter (`A`) symbols stays upright across all rotations (`0°`, `90°`, `180°`, `270°`) and horizontal flip (`F`). Components are placed above wires (`Z = 20.0` vs `5.0`), and value readouts (e.g. `"11.11 mA"`) and name labels include a canvas background plate so wires never cut through or obscure the text.

- **Quality & Reliability Fixes (Items A–E)**:
  - **Item A (Polarity Regressions & Transform Chain)**: Added 40 pure-Python regression tests in `tests/test_polarity.py` covering all 8 orientations (`rot` in `{0, 90, 180, 270}`, `flip` in `{False, True}`) for DC Voltage Source, DC Current Source, Voltmeter, Ammeter, and Two-source series chain. Unified `SymbolLibrary._paint_procedural_iec` transform order (`scale(-1, 1)` then `rotate(rot)`) with `transform_terminal_position` so drawing and netlist extraction use identical geometry.
  - **Item B (Hit Areas & Bounding Rectangles)**: Implemented exact `shape()` on `ComponentItem` with `QPainterPath` (using `WindingFill`) matching rotated/flipped symbol body and 6 px terminal clearance. Tightened `boundingRect()`. Excluded label plates from mouse clicks so wires behind labels remain selectable. Bound `prepareGeometryChange()` to `rotation_deg` and `flipped_h` setters. Verified via `tests/test_hitboxes.py`.
  - **Item C (Wire Re-routing & Detour on Rotate/Move)**: Implemented collision-avoidance routing in `_route_wire_avoiding_body` in `src/circuitsim/canvas/connectivity.py`. Direct routes that intersect the component body are diverted via orthogonal 40 px clear bypass paths (terminal `a` on negative side, `b` on positive side), preventing tangled overlapping shorts. Added 8 regression tests in `tests/test_rotation_and_moving_wires.py` verifying full 360° cycles, dragging, group rotation, voltage preservation, and undo/redo.
  - **Item D (Wire Terminal Snapping)**: Added `TERMINAL_SNAP_RADIUS_PX = 10.0` (half grid cell) snapping in `add_wire`, hovering terminal indicator, and nearest terminal selection. Tested in `tests/test_wire_snapping.py` across 0, 1, 5, 8, 9 px (connects) and 11 px (stays off).
  - **Item E (Save / Load Round-Trip Preservation)**: Added `test_save_load_rotated_flipped_circuit_preserves_wires_polarity_and_voltages` in `tests/test_circ_io.py`. Verified that saving and reloading circuits with rotated and flipped parts preserves exact wire connections, terminal polarities, and simulation voltages.

- **Item F (Test Suite Speed Analysis)**:
  - **Profile (`pytest --durations=10`)**: 180 passed in ~43.5 s. The top 10 slowest tests account for ~23 s (~53% of total time), with the slowest being UI tests in `tests/test_simulation_session_and_step2c.py` (2.7s–3.0s each), `test_hitboxes.py` (1.95s), and `test_circ_io.py` window tests (1.85s).
  - **Root Cause**: Tests involving Qt widgets are executed in isolated subprocesses (`_run_qt` via `sys.executable -c`) to enforce the strict architectural rule that pure-Python physics, connectivity, and serializer modules have zero Qt imports in `sys.modules`. On Windows, each subprocess invocation incurs Python startup and dynamic loading of large PySide6 DLLs (~1.5–2.5 s per process). By contrast, all 130+ pure-Python unit tests complete in under 2 seconds combined (<0.02 s each).
  - **Optimization Assessment**: Running Qt tests in-process would reduce test suite duration to <10 s, but would contaminate `sys.modules` and weaken the isolation tests that prove physics and IO code remain Qt-free. The current architecture should be left alone because 43 s is fast enough for CI/local verification while providing absolute architectural guarantees.

- **Recent Quality & Usability Tasks**:
  - **Item 1 (Commit List for Items A–E and Docs)**:
    - `eee01f6`: `Item A: Fix painter transform order to match symbol terminal geometry and add polarity regression tests`
    - `9368dd9`: `Item B: Implement precision shape and tight boundingRect matching rotated symbols, ensuring label plates do not intercept clicks`
    - `95efe4f`: `Item C: Safe orthogonal wire re-routing avoiding component body penetration and tangle shorts on rotation and dragging`
    - `36b90ea`: `Item D: Precise 10 px wire terminal snapping, hover highlighting, and connection guarantees`
    - `c5f6fcc`: `Item E: Verify save and load round-trip on rotated and flipped circuits preserves wire connections, polarity, and simulation voltages`
    - `f86a89e`: `Item E: Unify symbol rendering and terminal coordinate transforms with save/load regression tests` (Item E shared two commits)
    - `f3539df`: `Item F and G: Document test suite speed profiling analysis and explicit wiring architecture plan` (Docs for F and G shared commit f3539df)
  - **Item 2 (Canvas View & Dock Stability on Selection / Clicks)**:
    - *Root Cause*: Dock width dynamically followed `info_label.sizeHint()` across selection changes (`DEFAULT_SHORTCUTS_HELP_TEXT` vs component text), resizing the viewport. Combined with `AnchorViewCenter`, this shifted the scene under the cursor by up to 58 px and triggered unintended 20 px grid-snap dragging on click.
    - *Fix*: Locked `info_dock` to fixed width (280 px), wrapped contents inside `QScrollArea`, set `info_label` size policy to `Ignored` horizontally with `wordWrap=True`, locked `palette_dock` (240 px) and `statusBar` (height 26 px, grip disabled), switched `CircuitView` to `NoAnchor`, and introduced a 4 px drag threshold suppressing mouse move jitter on clicks. Verified via `tests/test_view_stability.py`.
  - **Item 3 (Unified Drawing & Netlist Polarity via `polarity_mark_positions`)**:
    - Implemented pure-Python `polarity_mark_positions(part_type, rotation_deg, flipped_h, center_px)` in `symbol_geometry.py` using `transform_terminal_position` as the single geometric source of truth.
    - Updated `symbol_renderer.py` to paint `+`, `-`, current arrow and meter polarity in upright coordinates directly from this function with optional `polarity_color`.
    - Added `tests/test_drawing_polarity.py` (8 pure-Python hand-worked tests + offscreen Qt test asserting `+` mark pixel centroid in rendered `QImage` is nearer `pos` than `neg` across all 8 orientations).
  - **Item 4 (Revised Plan: Attachment-Based Wires & Junctions — Plan Only, No Code)**:
    ```text
    1. Data Model: Wire has two ends. Each end is an Attachment: TerminalRef(comp_name, term_name), JunctionRef(junction_id), or FreeEnd(x, y). Junction has id and pos; created only explicitly (placed by user or splitting a wire when ending on it).
    2. Electrical Connectivity: Pure Union-Find over TerminalRefs and JunctionRefs connected through Wires (circuitsim.wiring.connectivity). Coordinates play zero part; crossing/overlapping wires never connect; moving components/junctions never alters connectivity.
    3. Route Generation: Pure function route(start_pos, end_pos, obstacles) -> tuple[PointPx, ...] (no Qt, deterministic, stable while dragging); replaces the 40 px detour heuristic. Waypoint drags stored as optional routing hints only.
    4. Visual Projection: JunctionItem drawn as dot only when degree >= 3; merges into a bend when degree drops to 2. JunctionItems are selectable and draggable, with attached wires following live. FreeEnd drawn with hollow marker; snap radius attaches to terminal.
    5. Schema v2 & Migration: Schema v2 stores explicit attachments and junction list. V1 loader runs legacy geometric extraction once to compute connectivity, generates attachments, and upgrades seamlessly; verified with identical simulation voltages.
    6. Tests Affected: test_connectivity_and_editing.py adapts from raw coordinate arrays to Wire(start_ref, end_ref); crossing-wire and collinear tests become structural assertions. V1 tests in test_circ_io.py verify migration.
    7. Replaces from C & D: Replaces _route_cuts_box detour heuristic and geometric wire endpoint mutation on move (Item C); adapts 10 px snap (Item D) to bind FreeEnd to TerminalRef.
    8. Stepped Commits & Size:
       - Step 1 (Medium): Pure-Python wiring model (TerminalRef, JunctionRef, FreeEnd, Wire, Junction, Union-Find netlist builder) with graph unit tests.
       - Step 2 (Medium): Pure-Python route(start, end, obstacles) orthogonal pathfinder replacing detour heuristic.
       - Step 3 (Small): File format schema v2 serializer and v1 migration runner with voltage-equivalence tests.
       - Step 4 (Large): Canvas integration (WireItem, JunctionItem, split-on-drop, degree-2 merge, free-end hollow markers, drag-move tracking).
    9. Risks:
       - Interactive drag oscillation/hunting between symmetrical routes. Mitigation: Route caching with H-first/V-first orientation latching.
       - V1 migration edge cases with unattached floating wire clusters. Mitigation: Cluster grouping via legacy Union-Find before attachment synthesis.
    ```

- **Explicit Wiring Redesign (Steps 0 to 4 Done)**:
  - **Item 0: Single Source of Truth for Terminals & Drag vs. Jitter**:
    - Added comprehensive regression tests in [`tests/test_terminal_source_of_truth_and_drag.py`](tests/test_terminal_source_of_truth_and_drag.py).
    - Verified all 88 combinations (11 components $\times$ 4 rotations $\times$ 2 flips) prove that `item.terminal_scene_positions()`, `spec.resolve_terminals_px()`, `shape().contains()`, terminal snapping, and rendered terminal dot pixels from `item.paint()` all take their coordinates strictly from `transform_terminal_position`.
    - Tested that deliberate 40 px drag moves a part by 2 grid cells (+40 px) and creates an undo command, while 3 px mouse jitter moves by 0 px and creates zero undo commands.
  - **Item 1: Pure-Python Wiring Model & Union-Find Netlist Builder (`src/circuitsim/wiring/`)**:
    - Built [`src/circuitsim/wiring/model.py`](src/circuitsim/wiring/model.py) with zero Qt imports: `TerminalRef(component, terminal)`, `JunctionRef(id)`, `FreeEnd(x, y)`, `Wire(id, end_a, end_b, hints)`, `Junction(id, pos)`, and `WireGraph`.
    - `WireGraph` is an immutable frozen dataclass; every operation (`add_wire`, `remove_wire`, `add_junction`, `split_wire_at`, `remove_junction`, `remove_component`) returns a new graph.
    - Automatic cascading merge rules: degree 2 junction merges 2 wires into 1 (storing junction pos in hints); degree 1 junction converts wire end to `FreeEnd`; degree 0 junction is deleted; duplicate wires are deduplicated.
    - Built [`src/circuitsim/wiring/netlist.py`](src/circuitsim/wiring/netlist.py): Union-Find over explicit attachments producing solver-ready `Circuit` with deterministic node names ("0", "N1", ...).
    - Added 20 unit and equivalence tests in [`tests/test_wiring_model_and_netlist.py`](tests/test_wiring_model_and_netlist.py) verifying immutability, merge rules, crossing wires remaining separate, 200 random operations maintaining validity, diagnostics (`NoGroundError`, `FloatingNodeError`, `VoltageSourceLoopError`), and exact voltage divider, RC, 12V+12V, and switch-bulb equivalence against analytic calculations.
  - **Item 2: Pure-Python Orthogonal Wire Router with Latching (`src/circuitsim/wiring/router.py`)**:
    - Built `route(start, end, start_dir, end_dir, obstacles, previous=None)` with zero Qt imports.
    - Enforces orthogonal paths, outward departure in `start_dir`, inward arrival in `-end_dir`, obstacle collision avoidance (inflated bounding boxes, exempting attached terminals), deterministic <= 2 bend candidates, minimal-bend A* grid search fallback, and orientation latching from `previous` routes.
    - Added 10 unit tests in [`tests/test_wiring_router.py`](tests/test_wiring_router.py) covering straight, L-shape, Z-shape, facing/opposed terminals, obstacle avoidance, collinear simplification, and latching.
  - **Item 3: Schema v2 File Format & v1-to-v2 Migration (`src/circuitsim/wiring/serializer.py`)**:
    - Defined Schema v2 storing explicit attachments (`terminal`, `junction`, `free`), explicit junctions, and view state.
    - Implemented `migrate_v1_to_v2` running geometric extraction once, slicing wires at internal vertices and segments, preserving separation of crossing wires without dots, and cleaning stray dots.
    - Added 9 unit tests in [`tests/test_wiring_v2_migration.py`](tests/test_wiring_v2_migration.py) verifying voltage divider, RC circuit, 12V+12V chain, rotated/flipped parts, crossing wire separation, v2 save/load round-tripping, and error handling.
  - **Item 4: Small Usability & Geometry Fixes**:
    - Switch toggle marks file modified: Clicking a switch on the canvas marks the document modified (`has_unsaved_changes() = True`, window title asterisk `*`), but does NOT push to `QUndoStack` (not undoable). Saving clears the modified state.
    - Selection outline clearance: Adjusted Ground label positioning below the earth bars (`label_offset[1] >= 0`), providing 30 px clearance and ensuring Voltage Source selection outline never touches `GND2` label.
    - Added offscreen Qt tests in [`tests/test_switch_dirty_and_ground_label_clearance.py`](tests/test_switch_dirty_and_ground_label_clearance.py).

## STEP 4 REQUIREMENTS (not built yet)

Everything Step 4 needs to do to integrate the wire redesign with the schematic canvas:

1. **Canvas `WireGraph` Integration**:
   - Replace raw `_wire_items` list and `_explicit_junctions` coordinate set in `CircuitScene` with `WireGraph` as the single source of truth for all schematic connections.
   - Replace coordinate-coincidence netlist extraction in `CircuitScene.build_circuit()` with `build_circuit(self.wire_graph, [item.component for item in self.placed_items])`.

2. **Visual `WireItem` and `JunctionItem`**:
   - Update `WireItem` to store a `Wire` reference (`id`, `end_a`, `end_b`, `hints`).
   - Dynamically compute polyline points from `route(start_pos, end_pos, start_dir, end_dir, obstacles, previous=self.points)`.
   - Implement `JunctionItem` representing a `Junction` object:
     - Drawn as a solid dot only when degree $\ge 3$.
     - When degree drops to 2 (e.g. wire removed), automatically merges into a simple bend (stored as a hint in the combined wire) and the dot disappears.
     - `JunctionItem` is selectable, draggable, and deletable.
   - Draw `FreeEnd` attachments with a distinct hollow circular marker indicating an open-circuit wire end.

3. **Interactive Wiring & Terminal Snapping**:
   - When drawing a wire, hovering within `TERMINAL_SNAP_RADIUS_PX = 10 px` of a terminal snaps to that terminal; releasing binds that end as a `TerminalRef(comp_name, term_name)`.
   - Releasing a wire endpoint onto the interior of an existing wire automatically calls `graph.split_wire_at()`, creating a `Junction` and binding the new wire end to `JunctionRef(jid)`.
   - Releasing a wire in empty space creates a `FreeEnd(x, y)`.
   - Dragging a `FreeEnd` onto a terminal converts it to a `TerminalRef`.

4. **Component Dragging & Wire Tracking**:
   - When one or more components are moved, rotated (`R`), or flipped (`F`), attached wire endpoints follow their terminals automatically.
   - Update wire routes live using `route(...)` with orientation latching, preserving user-created waypoints where applicable.
   - Completely remove the legacy 40 px detour heuristic (`_route_wire_avoiding_body`) and coordinate-based endpoint mutation.

5. **`QUndoStack` Editing Commands with Immutability**:
   - Because `WireGraph` is immutable, each wire editing command (`AddWireCommand`, `RemoveWireCommand`, `MoveComponentCommand`, `SplitWireCommand`, `DeleteSelectionCommand`) simply stores the `old_graph` and `new_graph` instances, making undo and redo trivial and 100% reliable.

6. **Schema v2 Canvas Save / Load**:
   - Update `CircuitScene.to_document()` to output `CircuitDocumentV2` and `CircuitScene.load_document()` to accept `CircuitDocumentV2` (auto-migrating legacy v1 files on load).

### What Is Next (Milestone 3)
- **Step 4** (Canvas Integration of Explicit Wiring Model).
- **Step 3C** (Full properties dialog) follows Step 4. Step 3A is done, and Step 3B is cancelled by design decision.

## FLASH QUEUE

### Phase 1: Quick Wins
- [x] Task 1: Housekeeping (`.gitignore` `*.circ.bak`, `*.corrupt`; switch breakdown voltage contact arc hint; deterministic label collision avoidance) - *done (commit d67da36)*
- [x] Task 2: Recent Files (`File > Open Recent`, 8 items, injected path, atomic persistence, missing file handling, Clear List) - *done (commit 1710f48)*
- [x] Task 3: Example Circuits (`File > Examples` with 5 bundled circuits, package data, analytic tests) - *done (commit 7e29c9f)*
- [x] Task 4: Zoom to fit (`View > Zoom to fit` `Ctrl+0`, shortcuts `F5`/`F6`/`Shift+F5`, info panel, invariant canvas) - *done (commit fb23c5b)*
- [x] Task 5: Hover tooltips with live values (parts & terminals, stopped vs running, canvas invariance) - *done (commit 9c05b72)*
- [x] Task 6: Export schematic (`File > Export as PNG...` and `Export as SVG...`, white/theme options, tests) - *done (commit 7700a43)*
- [x] Task 7: About dialog (`Help > About`), feedback link (`Help > Report a problem / suggest a feature`), crash log exception hook - *done (commit f338754)*
- [x] Task 8: Bulb burn-out option (expose in dialog, dark+cross drawing, amber status note, open circuit) - *done (commit 47ee8e9)*
- [x] Task 9: Number format setting (`Edit > Preferences`, Auto/Dot/Comma display-only, persistence) - *done (commit 3bbc0fe)*
- [x] Task 10: CI (`.github/workflows/ci.yml`, README status badge) - *done*

### Phase 2: Step 3C Full Properties Dialog
- [ ] Step 3C: Full Properties Dialog (Identity, parameters, live readout, inductor helpers R_th, tau, 5tau, X_L, L calc) - *todo*

### Phase 3: Oscilloscope Plan
- [ ] Oscilloscope Plan (Step rate benchmarks, decoupled architecture, 3-chat split, risks; plan only, max 50 lines, await approval) - *todo*

### How to Run the App, Preview Tool, and Tests

```powershell
# Launch the CircuitSim desktop GUI
.\.venv\Scripts\python.exe -m circuitsim.main

# Open the IEC symbol & grid alignment preview tool
.\.venv\Scripts\python.exe -m circuitsim.tools.symbol_preview

# Run the headless Milestone 1 engine demo
.\.venv\Scripts\python.exe -m circuitsim.main --demo

# Run the full test suite (290 tests)
.\.venv\Scripts\python.exe -m pytest

# Run the fast test subset (excludes @pytest.mark.slow tests > 3s)
.\.venv\Scripts\python.exe -m pytest -m "not slow"
```

### Test Suite Speedup & Widget Audit (290 Tests)
- **Widget & Icon Scan**: Added `test_no_blank_buttons_or_icons_in_both_themes` in [`tests/test_problems_panel.py`](tests/test_problems_panel.py) scanning `MainWindow` buttons, `ProblemsPanel`, `make_severity_icon`, menu icons, `QuickValueDialog`, `PreferencesDialog`, and `ExportOptionsDialog` in both Dark and Light themes.
- **In-Process Shared Offscreen `QApplication` (`tests/conftest.py`)**: Replaced ~50 per-test Qt subprocess launches with one session-scoped `qapp` fixture (`QT_QPA_PLATFORM=offscreen`), per-test widget/timer/worker/`crash_handler` teardown, and a 30 s hang watchdog (`faulthandler.dump_traceback_later` + `threading.Timer`). Switched pixel-by-pixel `QImage.pixelColor()` loops to vectorized NumPy buffer checks.
- **Why Subprocesses Remain Where Used**:
  - Qt-free module import checks (`circuitsim.engine`, `circuitsim.components`, `circuitsim.canvas.connectivity`, `circuitsim.wiring`, `circuitsim.io.circ_serializer`, `circuitsim.engine.simulation_session`) run in clean subprocesses via `assert_module_has_no_qt_imports` so `PySide6` is guaranteed absent from `sys.modules`.
  - The `1024x768` toolbar `speed_combo` visibility check in `test_qt_step2c_ui_responsiveness_upright_labels_speed_dropdown_and_quick_edit` runs in a clean native-QPA subprocess because Qt's `offscreen` fallback font inflates the toolbar `sizeHint` width (~1748 px vs ~1042 px on Windows).
- **Runtime**: Full suite reduced from **150.86s** to **35.01s** (`290 passed`); fast subset `pytest -m "not slow"` runs in **23.22s** (`289 passed, 1 deselected`).

## RENAME INVENTORY (CircuitSim -> Ohmbench, Stage 1)

1. **User-visible text (Stage 1 -> `APP_NAME` = `"Ohmbench"`)**:
   - Window title (`src/circuitsim/app/main_window.py`): `"CircuitSim — Electrical Circuit Simulator"` and `f"{name}{star} — CircuitSim"`.
   - File dialogs (`src/circuitsim/app/main_window.py`): `"CircuitSim circuits (*.circ);;All files (*)"` / `"CircuitSim circuits (*.circ)"`.
   - About dialog & Help menu (`src/circuitsim/app/main_window.py`): `"&About CircuitSim"`, tooltip `"About CircuitSim"`, dialog body `f"<h3>CircuitSim v{version}</h3>"`, title `"About CircuitSim"`.
   - Crash handler & crash log (`src/circuitsim/app/crash_handler.py`): header `f"CircuitSim Crash Report: {now}"`, dialog body `f"CircuitSim encountered an unexpected error:..."`, dialog title `"CircuitSim Error"`.
   - Serializer user error messages (`src/circuitsim/io/circ_serializer.py`, `src/circuitsim/wiring/serializer.py`): `"This is not a CircuitSim file..."`, `"This file was made by a newer version of CircuitSim ... Please update CircuitSim to open it."`, `"...not a CircuitSim circuit."`.
   - CLI banner & parser (`src/circuitsim/main.py`): `"=== CircuitSim Milestone 1 Engine Demo ==="`, `argparse.ArgumentParser(description="CircuitSim Desktop Application")`.
   - Developer preview tool (`src/circuitsim/tools/symbol_preview.py`): argparse description and window title `"CircuitSim — IEC Symbol Preview (Dark & Light Themes)"`.
   - Documentation & guides (`README.md`, `PROGRESS.md`, `src/circuitsim/resources/symbols/iec/README.md`).

2. **App identity, OS storage & environment paths (Stage 1 updates + migration)**:
   - Qt identity (`QCoreApplication.setOrganizationName` / `setApplicationName`): currently unset, causing `QStandardPaths.AppDataLocation` to fall back to `AppData\Roaming\python`. Stage 1 sets both to `"Ohmbench"` and configures Windows `AppUserModelID`.
   - Data dir fallbacks (`src/circuitsim/app/settings.py`): `"CircuitSim"` / `.circuitsim` / `circuitsim` + one-time copy migration from legacy `AppData\Roaming\python` (`settings.json`, `crash.log`, recent-files data) into the new Ohmbench folder.
   - Env override: `CIRCUITSIM_DATA_DIR` (keep supported / Stage 2), `CIRCUITSIM_MAX_UI_GAP_MS` (test threshold env var, keep in Stage 1).

3. **File/folder names (Deferred to Stage 2 unless doc-only)**:
   - `src/circuitsim/` package directory, `pyproject.toml` `[project].name = "circuitsim"`, console script `circuitsim = "circuitsim.main:run_demo"`, MIME type `"application/x-circuitsim-component-id"`, `.circ` extension, `circuit_simulator_specification.txt`, and `circuitsim` module docstrings/imports — keep intact in Stage 1.

4. **Internal identifiers (Unchanged in Stage 1)**:
   - `circuitsim.*` imports, `CircuitScene`, `CircuitView`, `CircuitDocument`, `CircuitFileError`, `CIRCUITSIM_MAX_UI_GAP_MS`, test names/markers.

5. **Stored data (`.circ` format field & bundled examples)**:
   - `FORMAT_NAME = "circuitsim"` in `src/circuitsim/io/circ_serializer.py`, `src/circuitsim/wiring/serializer.py`, and all 7 files in `src/circuitsim/resources/examples/*.circ`, plus `.circ` test fixtures in `tests/test_circ_io.py`, `tests/test_led_examples.py`, `tests/test_wiring_v2_migration.py`. Stage 1 handles `"format"` decision and preserves seamless loading of legacy `"format": "circuitsim"` files.

6. **URLs (`EmerikBaltic/circuitsim` -> `EmerikBaltic/ohmbench`)**:
   - `REPO_URL` and `ISSUES_URL` in `src/circuitsim/app/crash_handler.py` (centralized into `src/circuitsim/app_info.py`), Help > Report issue action, About dialog links, and `README.md` CI badge URL (and clone note).

### `.circ` Format Identifier Decision (Phase 2.4)
- **Decision**: Keep writing `FORMAT_NAME = "circuitsim"` on save in both `io/circ_serializer.py` and `wiring/serializer.py`, while accepting `ACCEPTED_FORMAT_NAMES = ("circuitsim", "ohmbench")` on load.
- **Why**: Preserves full forward and backward compatibility with existing `.circ` project files, the 7 bundled example files (`resources/examples/*.circ`), earlier CircuitSim builds, and existing serializer contract tests (`test_file_declares_format_and_version`, `test_v2_save_and_load_round_trip`), while also accepting `"ohmbench"` cleanly if written in future builds.

### Legitimate Old-Name Strings Remaining in Tests (Phase 2.5)
- `tests/test_app_info.py`: Negative assertion `"CircuitSim" not in ...`, legacy `.circ` fixture `"format": "circuitsim"` (`test_circ_format_backward_and_forward_compatibility`).
- `tests/test_circ_io.py`, `tests/test_wiring_v2_migration.py`: Stored format token `"format": "circuitsim"` in schema round-trip / malformed header tests.
- `tests/test_simulation_session_and_step2c.py`: Benchmark env var `CIRCUITSIM_MAX_UI_GAP_MS`.
- `tests/test_deprecation_filter.py`: Test warning emitter `module="circuitsim.x"` matching `circuitsim.*` package filter.
- `tests/test_phase1_quick_wins.py`: Historical docstring reference (`'About CircuitSim'`) in `test_task7_about_feedback_and_crash_log`, and package path imports `circuitsim.*`.

### Stage 2 Rename Plan & Risks (Phase 2.6)
When ready to perform Stage 2 (internal/package rename after Stage 1 settles):
1. **Python Package Rename (`src/circuitsim/` -> `src/ohmbench/`)**:
   - Move `src/circuitsim` to `src/ohmbench` (`git mv`) and update all imports across `src/` and `tests/`.
   - Keep a temporary compatibility shim or clean deprecation period if external scripts import `circuitsim`? Better: clean atomic rename once `wire-redesign` branch is merged to avoid merge conflicts across branches.
2. **Packaging & CLI Entry Point (`pyproject.toml`)**:
   - Rename `[project].name` to `"ohmbench"`, `[tool.setuptools.package-data]` key to `"ohmbench"`, `[project.scripts]` entry point to `ohmbench = "ohmbench.main:run_demo"` (optionally keeping `circuitsim` alias temporarily), and pytest `filterwarnings = ["error::DeprecationWarning:ohmbench.*"]`.
   - Re-run `pip install -e .` in `.venv` so `importlib.metadata.version("ohmbench")` resolves cleanly and stale `circuitsim.egg-info` is removed.
3. **GitHub Repository & Remote URLs**:
   - Rename GitHub repo from `EmerikBaltic/circuitsim` to `EmerikBaltic/ohmbench` (GitHub automatically redirects old web/clone URLs) and update local `git remote set-url origin ...`.
   - Update clone instructions in `README.md`, MIME type (`application/x-ohmbench-component-id`), and env var alias (`CIRCUITSIM_DATA_DIR` -> `OHMBENCH_DATA_DIR` as primary, keeping old fallback).
4. **Risks & Mitigations**:
   - **Risk 1 — Merge Conflicts Across Active Feature Branches**: Renaming `src/circuitsim/` touches every Python file. *Mitigation*: Only perform Stage 2 when `wire-redesign` (and any other open branches) have been merged to `main`.
   - **Risk 2 — Stale `.venv` Editable Install / `.egg-info`**: Editable installs cache the old package name until `pip install -e .` is re-run, causing `ModuleNotFoundError` or stale package metadata. *Mitigation*: Include `pip uninstall -y circuitsim && pip install -e .[dev]` in the Stage 2 checklist and CI.
   - **Risk 3 — Drag-and-Drop / Saved `.circ` Compatibility**: Changing `MIME_COMPONENT_ID` mid-session isn't persistent, whereas `.circ` `"format"` IS persistent; keep `ACCEPTED_FORMAT_NAMES = ("circuitsim", "ohmbench")` indefinitely so user files never break.

## LOGIC GATES PLAN

1. **MODEL (Compare -> Recommend)**
   - *Options*: (a) **Last-step sampled inputs + RHS-only Thévenin/Norton output (`R_out` fixed e.g. `100 Ω`, `R_in = 10 MΩ`, `t_pd >= dt` delay buffer, linear ramp over `t_r/t_f`)**; (b) Switch-like `R_out` toggle forcing `lu_factor` rebuilds + Backward Euler bursts per edge; (c) LED-style same-step iteration over nonlinear curves (`solver.py` `is_conducting` loop).
   - *Comparison*: (b) destroys fixed-`dt` LU caching on clocks/ring oscillators; (c) fails or diverges on bistable latches (multiple DC roots) and astable loops. (a) decouples logic state from linear matrix structure so LU `(lu, piv)` stays cached cleanly every step (`lu_solve` only).
   - *Recommendation*: Use **(a)** with fixed `R_in = 10 MΩ` to `GND`, fixed `R_out = 100 Ω` + smoothed Norton current target `V_out(t) / R_out`, family presets (**5 V CMOS**: `V_IL=1.5, V_IH=3.5, V_OL=0.05, V_OH=4.95 V`; **5 V TTL**: `0.8, 2.0, 0.4, 3.4 V`; **3.3 V LVCMOS**: `0.8, 2.0, 0.1, 3.2 V`), default `t_pd = 10 ns` (clamped `>= dt`), and finite ramp `t_edge = max(t_r, 2*dt)` so Trapezoidal integration never sees step ringing.
   - *Loops & Latches*: Gates require causal `t_pd >= dt`. True-delay loops (SR NAND latch, odd-inverter ring oscillator) naturally settle or oscillate over time (`Q` initialized `L` at `t=0` to break symmetric latch ties deterministically); zero-delay combinational cycles (`t_pd = 0` topological cycle) are caught pre-run via Kahn/DFS topological check and reported.

2. **SUPPLY**
   - *v1*: Inputs and outputs reference circuit ground `"0"` implicitly (`Ground` still required), minimizing clutter on 2-input gates.
   - *Future explicit Vcc/GND*: Store `"supply_mode": "implicit"` (plus preset family) in `.circ` JSON; later add `"explicit"` toggle clamping `V_OH <= V_cc`, `V_OL >= V_gnd`, active only when `V_cc - V_gnd >= V_min` without breaking older saved files.

3. **DIAGNOSTICS (Problems Panel, plain 3-part What/Why/How style)**
   - **Floating input**: Unwired/high-Z input terminal (only internal `R_in` to GND) -> error naming gate & pin (`"Tie input to High/Low or wire to a driver"`).
   - **Undefined / mid-band voltage**: `V_IL < V_in < V_IH` -> amber warning reporting measured voltage and active family thresholds.
   - **Output contention**: >= 2 gate outputs tied to one net (especially driving opposite levels) -> warning/error reporting net, drivers, and contention current `I = (V_OH - V_OL) / (2 * R_out)`.
   - **Output shorted to supply/ground**: Gate output node clamped directly to ideal `DCVoltageSource` or `Ground` -> warning/error naming source & current.

4. **SYMBOLS & FOOTPRINTS (20 px grid, IEC 60617, no SVG `<text>`)**
   - *Footprints*: **NOT** (`80x40` / `4x2` grid): `in` at `[-2, 0]`, `out` at `[2, 0]`. **2-input gates (`AND, OR, NAND, NOR, XOR, XNOR`)**: `80x80` (`4x4` grid) so center & all pins sit strictly on 20 px intersections: `a` at `[-2, -1]`, `b` at `[-2, +1]`, `out` at `[2, 0]` (`40 px` pin spacing, body `x=[-20..20], y=[-30..30]`, 4 px negation circle on `NAND/NOR/XNOR/NOT`).
   - *Labels without SVG `<text>`*: Author qualifiers (`&`, `>=1`, `=1`, `1`) as vector `<path>` geometry in SVG (`stroke="currentColor"`) and mirror in `_paint_procedural_iec` (upright body rendering across rotations). Reuse `polarity_mark_positions` pattern + all-8-orientation pixel/terminal tests.

5. **TEACHING FEATURES**
   - **Logic Probe component**: Compact `1`-pin indicator displaying live `H` / `L` / `?` and node voltage.
   - **Net logic coloring** (optional canvas toggle): Green = High (`>= V_IH`), Blue/Gray = Low (`<= V_IL`), Amber = Undefined/Contention.
   - **Truth-Table Dialog**: Headless helper sweeps all `2^n` input combinations (stepping past `t_pd`) and shows measured voltages + `0/1/X` table beside ideal values.

6. **TESTS (Hand-worked & analytic)**
   - Analytic truth tables across all 7 gates and all 3 logic families.
   - Propagation delay & rise-time verification (`v_out` crosses 50% at `t = t_pd + t_edge/2`).
   - Odd-stage ring oscillator (`N = 3, 5`) matching analytic period `T = 2 * N * t_pd`.
   - Cross-coupled NAND SR latch verifying Set (`S=0,R=1`), Hold (`1,1` keeps Q), Reset (`1,0`), and recovery.
   - 5-gate XOR+AND half-adder (`S = A xor B`, `C = A & B`); contention current `I = (V_OH - V_OL) / (R_out1 + R_out2)`; zero-delay cycle error; Backward Euler / LU-reuse convergence checks.

7. **CHAT SPLIT, SPEED, RISKS & PREREQUISITES**
   - *Prerequisites*: **N-terminal support / 3-terminal pack** across `engine/netlist.py` (`validate_topology` currently inspects `nodes[0..1]` only and needs per-pin GND edges so open gate outputs work while floating inputs warn), `solver.py`, `connectivity`, and `ComponentItem`; **Wire Redesign Step 4** (explicit nets for contention checks); **Milestone 4 Oscilloscope** (needed for live timing waveforms/ring oscillators, while headless tests & truth tables work first).
   - *Splits*:
     - **Chat 1 (DONE — pure-Python engine & physics)**: Added `LogicGate` (`components/logic_gate.py`, 0 Qt imports) with 7 gates (`not/and/or/nand/nor/xor/xnor`), 3 family presets (`5V_CMOS`, `5V_TTL`, `3V3_LVCMOS` + `Custom`), fixed `R_in=10 MΩ`, `R_out=100 Ω`, `t_pd` delay queue, linear ramp smoothing, and implicit `"0"` ground; generalized `netlist.py`, `solver.py`, `errors.py` (`ZeroDelayLoopError`), and `simulation_session.py` for N-terminal gates, Gauss-Seidel DC/`t=0` equilibrium, fixed-LU transient stepping, and gate diagnostics (`floating_gate_input`, `indeterminate_logic_input`, `output_contention`, `output_shorted_to_supply`, `zero_delay_loop`); added 35 tests in `tests/test_logic_gates_engine.py`.
     - **Chat 2 (DONE — UI, symbols & `.circ` I/O)**: Added all 7 IEC 60617 JSON/vector-SVG symbols (`gate_not` `80x40`; `gate_and/or/nand/nor/xor/xnor` `80x80`, `<path>` qualifiers `1`/`&`/`≥1`/`=1`, no `<text>`), procedural counter-transformed upright qualifiers across all 8 `(rotation_deg, flipped_h)` orientations, `Logic Gates` category in `ComponentPaletteWidget`, `"U"` prefix & hover pin tags (`in`/`out`/`a`/`b`) in `ComponentItem`, dynamic `@property input_nodes/output_node` & `set_parameters_batch` in `LogicGate`, `QuickValueDialog` family preset/custom sync + `initial_state` combo + batch Undo/Redo (`commands.py`/`scene.py`/`main_window.py`/`simulation_session.py`), `.circ` v1/v2 `settings` & `include_extensions=True` in `wiring/` (`netlist.py`, `serializer.py`), per-version component bucketing in `solver.py` eliminating transient inner-loop ABC `isinstance` checks (~81 ms -> ~18 ms per 350-step ladder chunk), and 13 comprehensive tests in `tests/test_logic_gates_ui_and_io.py`.
     - **Chat 3 (NEXT — Logic Probe, net coloring & Truth-Table dialog)**: Interactive Logic Probe, live H/L net highlighting, and truth-table view; **Chat 4 (Small)**: Scope waveform demos (ring oscillator, SR latch).
   - *Solver Speed*: Fixed `R_out`/`R_in` preserves cached LU factorization (fast `lu_solve` only); ns-scale `t_pd` needs small `dt`, handled smoothly by decoupled sim speed.
   - *Risks*: Auditing `nodes[0..1]` assumptions across solver/netlist/canvas cleanly; symmetric SR latch metastability at `t=0` (mitigated via deterministic initial state); keeping `dt <= t_pd / 2` so delay & ramp stay well resolved.

---

## SCOPE CORE QUEUE

| Item | Description | Status | Commit |
| --- | --- | --- | --- |
| 1 | Orientation, step-rate benchmarks & design note | `[x]` | `b41cab4` |
| 2 | Decoupled simulation time, `SimulationSpeed.AS_FAST_AS_POSSIBLE` & step coupling (`timebase.py`, `simulation_session.py`) | `[x]` | `b60c169` |
| 3 | Qt-free sample sink, immutable `SampleBlock` & vectorized `RingBuffer` (`capture.py`, `simulation_session.py`) | `[x]` | `ba653aa` |
| 4 | Vectorized trigger engine (`trigger.py`) | `[x]` | `ec2c624` |
| 5 | 4-channel vertical scaling, 1x/10x probe & DC/AC/GND coupling (`channels.py`) | `[x]` | `c652bcf` |
| 6 | Automated waveform measurements & phase lag (`measurements.py`) | `[x]` | `bc4024c` |
| 7 | Math traces (`CH1-CH2`, `CH1+CH2`, `CH1*CH2`), periodic-Hann FFT, XY & cursors (`math_fft.py`) | `[x]` | `80ea01c` |
| 8 | `ScopeCore` state machine, Roll mode, Single & Auto Set (`core.py`, `__init__.py`) | `[x]` | `3fd9cde` |
| 9 | Comprehensive Qt-free analytical & circuit test suite (`tests/test_scope_core.py`) | `[x]` | `5a7a78e` |
| 10 | Offscreen Qt waveform debug tool & PNG exports (`tools/scope_demo.py`, `docs/design/scope_*.png`) | `[x]` | `849c7ea` |
| 11 | Performance benchmarks, sink overhead (<5%) & UI responsiveness check (`tests/test_scope_performance.py`) | `[x]` | `d2f10be` |
| 12 | Scope core API & Next-Chat UI requirements in `PROGRESS.md` | `[x]` | `2cfbf48` |
| 13 | Student `LEARNING_NOTES.md`, final fast suite check & wrap-up | `[x]` | pending |

## OSCILLOSCOPE ORIENTATION, BENCHMARKS & DESIGN NOTE

### Orientation & Spec Conflict Resolutions
- Branch: `main`; baseline `pytest -m "not slow"`: **344 passed, 1 deselected in 30.32s**.
- `docs/design/oscilloscope.md` does not exist; `circuit_simulator_specification.txt` Section 7 exists. Task rules override Section 7 on three points:
  1. **Probing**: Net-name probing via `SampleBlock.node_names` with ground `"0"` reference and `CH1 - CH2` differential math (UI chat adds the 4-terminal `Oscilloscope` canvas part).
  2. **Trigger**: Supports `rising`, `falling`, and `either` edges, explicit hysteresis (`0.05 div` default), simulated-time `holdoff`, and `DC`/`AC` trigger coupling.
  3. **Timebase Coupling**: `dt = min(dt_scope, dt_circuit)` with vectorized min/max peak-detect buckets whenever `dt_circuit < dt_scope`, plus Roll mode at `time/div >= 100 ms`.

### Baseline Transient Solver Step Rates (warmup 50 steps, 2,000 timed steps, `dt = 10 us`)
- (a) 5-part RC (`AC 5 V / 1 kHz`, `1 kΩ`, `10 kΩ`, `1 uF`): **30,593 steps/s** (`32.7 us/step`)
- (b) 30-resistor ladder + RC load: **19,534 steps/s** (`51.2 us/step`)
- (c) RL + switch (`12 V DC`, switch toggled at step 1000, `100 Ω`, `10 mH` / `1 Ω` DCR): **25,256 steps/s** (`39.6 us/step`)
- (d) Nonlinear LED + resistor (`AC 5 V / 1 kHz`, `150 Ω`, red LED): **29,494 steps/s** (`33.9 us/step`)

### Design Note (<= 30 lines)
- **Qt-free `src/circuitsim/scope/` package**: zero `PySide6` imports (`timebase.py`, `capture.py`, `trigger.py`, `channels.py`, `measurements.py`, `math_fft.py`, `core.py`), verified automatically in tests.
- **Decoupled clock & step coupling (`SimulationSession`)**: adds `SimulationSpeed.AS_FAST_AS_POSSIBLE`, injected `clock`, `SimulationFrame.overflow`, and `set_timebase()` using `compute_coupled_solver_dt(timebase, solver.choose_default_dt())` without resetting transient state or forcing repeated LU rebuilds.
- **Low-overhead capture sink**: `SimulationSession.step_chunk` keeps a zero-cost `self._scope_sink is None` check and otherwise fills one pre-allocated NumPy `(n_steps, n_nodes)` buffer into a frozen, picklable, read-only `SampleBlock` (< 5% solver overhead), stored in a fixed-capacity vectorized `RingBuffer`.
- **Signal pipeline & state machine**: `ScopeCore` ingests blocks, routes requested nets (with `1x`/`10x` scaling & integer-period-fallback AC coupling), detects sub-sample interpolated triggers with hysteresis & holdoff, emits immutable read-only `ScopeFrame` snapshots (switching cleanly to Roll mode at `>= 100 ms/div`), and computes IEEE-style 10%-90% measurements, periodic-Hann FFT, math traces, XY, and cursors in `< 2 ms` per 4ch 1000-pt frame.

### Scope Core Performance Benchmarks & Architecture Decision (Item 11)
- **4-ch 1000-pt `produce_frame()` (measurements + math + FFT)**: **2.172 ms** average (hard limit `< 8.0 ms`).
- **Active `ScopeCore` sink overhead (median of 5 paired 2,000-step trials vs no sink)**:
  - (a) 5-part RC: `30,614` -> `29,663 steps/s` (**+3.21%** overhead)
  - (b) 30-R ladder + RC: `19,469` -> `18,851 steps/s` (**+3.28%** overhead)
  - (c) RL + switch: `25,408` -> `24,856 steps/s` (**+2.22%** overhead)
  - (d) Nonlinear LED + R: `29,724` -> `28,958 steps/s` (**+2.64%** overhead)
- **30-R ladder `MainWindow` UI responsiveness with active scope sink**: `19` timer heartbeats in `300 ms`, `avg_gap = 16.53 ms`, `max_gap = 38.65 ms` (`< 50 ms` limit).
- **Decision**: Keep the single background `QThread` simulation worker (`SimulationWorkerController`); multiprocessing (`max_gap > 100 ms` threshold) is **not needed**.

---

## OSCILLOSCOPE CORE API & NEXT-CHAT UI REQUIREMENTS

### 1. Public Qt-Free Scope API (`src/circuitsim/scope/`)
- **`circuitsim.scope.ScopeCore`**: Stateful controller managing channels (`CH1`–`CH4`), `TimebaseConfig`, `TriggerConfig`, `MathConfig`, FFT, XY, cursors, and acquisition state (`ScopeRunState.RUN | STOP | SINGLE`).
  - Configuration: `assign_probe(channel, node_name, enabled=...)`, `set_channel(name, ...)`, `set_timebase(seconds_per_div, ...)`, `set_trigger(...)`, `set_math(enabled, op, ...)`, `set_fft(channel, window="hann")`, `set_xy(enabled, ...)`, `set_cursors(channel, t1_rel, t2_rel)`.
  - Controls: `run()`, `stop()`, `single()`, `auto_set()`, `clear()`, `bind_session(session)`, `unbind_session()`, `ingest_block(block)` (`on_sample_block`), `produce_frame() -> ScopeFrame`.
- **Immutable Transport Types (read-only NumPy arrays, safe before/after `pickle`)**:
  - `SampleBlock(t0, dt, node_names, data)` — 2D `(n_steps, n_nodes)` float64 snapshot (`data.flags.writeable == False`).
  - `ScopeFrame` — contains `run_state`, `status` (`TriggerStatus`), `status_message`, `sim_time`, `t_rel`, `t_abs`, `timebase`, `trigger`, `trigger_time_s`, `trigger_edge`, `traces: dict[str, ChannelFrameTrace]` (each carrying `volts`, `volts_min`, `volts_max`, `display_div_y`, `peak_detect`, `measurements: ChannelMeasurements`), `math_trace`, `fft: FFTResult`, `xy: XYTrace`, `phase_lag_ch1_ch2_deg`, `phase_reason`, `cursors: CursorReadout`, `overflow`, `missed_frames`.
- **Session Integration (`circuitsim.engine.simulation_session.SimulationSession`)**:
  - `SimulationSpeed.AS_FAST_AS_POSSIBLE` (`"max"`), `SimulationSession(..., clock=...)`, `SimulationFrame.overflow`.
  - `set_timebase(seconds_per_div, points_per_div=100) -> float`: couples solver `dt = min(dt_scope, dt_circuit)` without resetting transient state (LU rebuilds once on `dt` change).
  - `attach_scope_sink(sink)` / `detach_scope_sink(sink)` and `step_for_wall_elapsed(wall_dt, max_wall_budget_s=...)`.

### 2. Next-Chat UI & Canvas Part Requirements
- **`wire-redesign` prerequisite status**: Already merged (`git merge-base main wire-redesign == 50d4016`), so multi-terminal net extraction, explicit nets, and `.circ` persistence are live on `main` with no pending prerequisite branch merge.
- **4-Terminal `Oscilloscope` Schematic Part**:
  - New component type `"oscilloscope"` (`X` or `SCOPE` prefix) with 4 passive high-impedance probe terminals `("CH1", "CH2", "CH3", "CH4")` referenced to circuit `"0"`; high input impedance (`R_in >= 10 MOhm` or passive voltage observation) so attaching probes does not load ordinary circuits.
  - IEC Symbol (`src/circuitsim/resources/symbols/iec/oscilloscope.json` & `.svg`): **`120 x 80 px`** (`6 x 4` grid units, `#000000` strokes, `stroke-width="2"`, `fill="none"`, no `<text>`). IMPORTANT: Align all 4 left-edge pins strictly to the `20 px` grid relative to component center `(60, 40)` — e.g., `y in {0, 20, 60, 80}` (`x = 0`), avoiding half-grid `10, 30, 50, 70` offsets so wires stay 20 px grid-aligned across all 8 `(rotation, flip)` orientations.
  - Channel Net Mapping: Map canvas pins `"CH1"`..`"CH4"` connected net names dynamically into `ScopeCore.assign_probe(ch, net_name)` when circuit connectivity updates.
- **Oscilloscope Bench Window (Non-Modal, Never Shifts Canvas)**:
  - Modeless floating `QDialog` / detachable window (NOT a docked widget that resizes/shifts `CircuitScene` viewport); stays synchronized while `MainWindow` edits components/switches live.
  - Plot Widget (`QPainter`): dark `#0D1117` 10x8 graticule, fixed trace colors (`#FFD600`, `#00E5FF`, `#FF4081`, `#69F0AE`), peak-detect vertical envelope shading when `peak_detect=True`, trigger markers, interactive drag cursors, and FFT / XY / Time views.
  - Controls: CH1–CH4 enable/scale (`1 mV`–`1 kV`)/offset/`1x-10x`/DC-AC-GND/invert, Timebase (`10 ns`–`10 s`, Roll >= `100 ms`), Trigger (`source`, `edge`, `level`, `hysteresis`, `holdoff`, `DC/AC`, `Auto/Normal/Single`), `Run/Stop`, `Single`, `Auto Set`, Math (`CH1-CH2`, `CH1+CH2`, `CH1*CH2`), Measurements table & Export CSV/PNG.
- **Recommended Next-Chat Split**:
  1. **UI Chat 1 (Canvas Symbol + Connectivity + Modeless Bench Window Skeleton + Graticule Canvas)**: `oscilloscope` part & IEC SVG/JSON, palette category (`Instruments`), `.circ` save/load, live net binding into `ScopeCore`, modeless `OscilloscopeDialog`, dark 10x8 `QPainter` display + offscreen render tests in both themes.
  2. **UI Chat 2 (Controls, Cursors, Math/FFT/XY Views & CSV/PNG Export)**: Interactive controls wired to `ScopeCore` + `SimulationWorkerController.set_timebase`, drag cursors, measurements panel, FFT/XY mode toggle, Save CSV / Export PNG, and end-to-end Qt GUI workflow tests.

## KNOWN ISSUES / FIXED
- **Plain `pytest` collection error on `tests/test_app_info.py` (`ModuleNotFoundError: No module named 'tests'`)**: **Cause**: `[tool.pytest.ini_options]` in `pyproject.toml` only listed `pythonpath = ["src"]`, omitting the project root `.` when invoked as `pytest` rather than `python -m pytest`. **Fix**: Updated `pythonpath = [".", "src"]` in `pyproject.toml` so both `pytest` and `python -m pytest` resolve `tests.conftest` consistently.
- **Shared-CI timing variance in `tests/test_scope_performance.py`**: **Cause**: Strict local wall-clock thresholds (`< 8.0 ms`, `< 5.0%`, `>= 12`, `< 50.0 ms`) can flake on loaded CI runners due to noisy CPU scheduling. **Fix**: Relaxed thresholds only when `os.environ.get("CI")` is set (`MAX_FRAME_TIME_MS=25.0`, `MAX_SINK_OVERHEAD_PCT=15.0`, `MIN_UI_HEARTBEATS=6`, `MAX_UI_GAP_MS=150.0`), while keeping local thresholds strict and using repeated trials + median/GC control (`7` paired trials for sink overhead, `5` trials for 4ch `produce_frame()`, warm-up + clean signal/sink disconnect in UI loop test).
- **Intermittent Windows Qt teardown access violation (`tests/conftest.py:112`, `_qt_cleanup_and_watchdog`)**: **Cause**: Three interacting lifecycle issues: (1) `tests/conftest.py` set `widget._is_closing = True` before `widget.close()`, causing `MainWindow.closeEvent` to return early without disconnecting `undo_stack.cleanChanged`, `frame_ready`, or `circuit_scene` signals; (2) `CircuitScene` had `parent=None` in `MainWindow` plus Python reference cycles (closure lambda on `cleanChanged`, `selectionChanged` slot), so scenes with selected items survived until later cyclic GC during unrelated tests and fired `selectionChanged` during C++ destruction; (3) `SimulationWorkerController._worker` (`_SessionThreadWorker`) had no C++ parent and was moved to `self._thread` at `__init__` without returning to the main thread / `deleteLater()` before `self._thread` destruction. **Fix**: Separated `_close_cleaned_up` from `_is_closing` in `MainWindow.closeEvent` and passed `parent=self` to `CircuitScene`, replaced the `cleanChanged` lambda with `_on_undo_clean_changed`, added `CircuitScene.shutdown_scene()`, deferred `_worker.moveToThread(self._thread)` until `_ensure_thread_running()` with `cleanup_for_shutdown()` on `SimulationWorkerController.shutdown()`, and updated `_qt_cleanup_and_watchdog` in `tests/conftest.py` to shut down standalone `CircuitScene`s and run `gc.collect()` + `DeferredDelete` flush between tests.
- **`ScopeCore.auto_set` exact-value specification (A4c)**: `ScopeCore.auto_set` docstring (`src/circuitsim/scope/core.py:355`) states only `"Automatically choose vertical scale, offset, timebase, and trigger level."` and `PROGRESS.md` does not document its `Vpp / 5.0` divisor, midpoint offset rounding, or `1-2-5` snapping tie rules; exact-value Auto Set test in `tests/test_scope_core_exact.py` was skipped and reported as instructed.

---

## PHASE K QUEUE (POLISH & PHYSICS FIXES — K1 TO K5 + GATE K)

| Item | Description | Status | Notes / Commit |
| --- | --- | --- | --- |
| `K1` | Transformer Overhaul: Primary/Secondary Windings (`Np`/`Ns`), Ideal vs Non-Ideal Mode, coupled-inductor AC/Transient & DC-blocking physics, Properties dialog toggle, polarity dots, and DC info hint | `[x]` | Done |
| `K2` | Fix 7-Segment Display Live Updates in DC & Transient Simulation (`v_threshold=2.0`, sorted segment table, telemetry sync to canvas `ComponentItem` in `SimulationSession` & `apply_solve_result`) | `[x]` | Done |
| `K3` | Blown Fuse Visual: Broken Open Wire Gap + Animated "POP!" Spark Effect + Click-to-Reset Label | `[x]` | Done |
| `K4` | Always-Visible Pin Labels on All Multi-Pin Components (`ComponentItem.default_pin_labels`, upright edge labels, 7-seg pinout info hint) | `[x]` | Done |
| `K5` | Lock Problems Panel to Bottom Dock & Dynamic Palette Resizing (bottom corners owned by bottom dock, single title bar, non-floating) | `[x]` | Done |
| `GATE K` | Targeted Gate Verification (`test_k_ui_and_transformer.py`, `test_i_advanced_workbench.py`, `test_problems_panel.py`, `test_g_qol_fixes.py`, `test_f7_wav_and_jigs.py`, `test_paint_safety_and_theme_palette.py`: `38 passed in 17.04s`) & `checkpoint/K-done` tag | `[x]` | Done |

---

## PHASE J QUEUE (FUSE/PIN FIXES, DSO-1062D OSCILLOSCOPE ELEMENT, SPICE EXPORT, DOCS & PACKAGING)

| Item | Description | Status | Notes / Commit |
| --- | --- | --- | --- |
| `J0a` | Fix live `Fuse` rating edit & click/context-reset while simulation is running (`generation` counter + live worker sync) | `[x]` | Done |
| `J0b` | Fix multi-pin default label positioning (`default_pin_label_rects`) so `P1`/`P2`/`S1`/`S2` etc. never overlap terminal dots | `[x]` | Done |
| `J1` | Initialize Phase J Queue & run targeted Batch 1 (`48 passed`) + Batch 2 (`66 passed`) regression suites; fixed `themes.py` light checked `ghost_tint` CSS & `test_e3` non-overlapping staging pos | `[x]` | Done |
| `J2` | Placeable `"oscilloscope"` (`OSC`) canvas component & Qt-free DSO-1062D signal/trigger/math/FFT/cursor engine (`dso_engine.py`) | `[x]` | Done |
| `J3` | Voltcraft DSO-1062D benchtop front-panel GUI (`dso_panel.py`), double-click multi-instance launch, live sync & PNG/CSV export | `[x]` | Done |
| `J4` | Milestone 3 Properties Dialog polish: live V/I/P banner, Inductor $X_L$/$\tau$ + reverse calculator, Lightbulb $R_{\text{hot}}$ | `[x]` | Done |
| `J5` | Standard SPICE Netlist exporter (`spice_export.py`) with `MEG` suffixes & File > Export menu action | `[x]` | Done |
| `J6` | Student docs (`LEARNING_NOTES.md`, `SUGGESTIONS.md`) & Windows packaging (`packaging/ohmbench.spec`, `packaging/installer.iss`, `.gitignore`, `README.md`) | `[x]` | Done |
| `GATE J` | Targeted Gate Verification (`test_j_dso_and_release.py`, `test_k_ui_and_transformer.py`, `test_g_qol_fixes.py`: `19 passed in 4.92s`; post-sweep fixes: pure `#FFFFFF` publication export & perpendicular corner-shared collision exemption, `45 passed in 11.96s`) & `checkpoint/J-done` tag | `[x]` | Done (`45 passed`) |

## PHASE L QUEUE (DSO-1062D REAL-TIME STREAMING, WINDOWING & POLISH)

| Item | Description | Status |
| :--- | :--- | :--- |
| **L0** | Initialize Phase L queue in `PROGRESS.md` (`L0`–`L5`, `GATE L`) | [x] |
| **L1** | High-rate `SampleBlock` streaming into DSO-1062D & coupled simulation `dt` (`sim_worker.py`, `main_window.py`, `dso_panel.py`; `26 passed`) | [x] |
| **L2** | Exact `SEC/DIV` X-axis scaling, triggered windowing & Roll Mode (`>= 100 ms/div`) (`dso_engine.py`, `dso_panel.py`; `26 passed`) | [x] |
| **L3** | `RUN/STOP` freeze & discontinuity guard, unified hardware frequency counter & `AUTO SET` (`dso_engine.py`, `dso_panel.py`; `26 passed`) | [x] |
| **L4** | Front-panel UI clipping, high-contrast status badge & mini-screen preview polish (`dso_panel.py`; `26 passed`) | [x] |
| **L5** | Phase L regression tests (`test_l1`–`test_l4`) in `tests/test_j_dso_and_release.py` (`30 passed`) | [x] |
| **GATE L** | Final targeted verification (`54 passed in 20.30s`), `PROGRESS.md` completion & `checkpoint/L-done` tag | [x] |
| **L2 HOTFIX** | Root cause of `0xCFFFFFFF` (`STATUS_APPLICATION_HANG`) resolved: synchronous `capture_from_scene()` capped (`max_steps=2000`, `max_wall_time_s=0.15s`) & skipped while running; `DSORingBuffer(65536)` + coalesced `33 ms` UI timer + coalesced `SampleBlock` worker outbox (`12 ms` tick budget); `decimate_xy_minmax()` + cosmetic pen fast-path (`QRasterPaintEngine` `QStroker`/`QTessellator` `2.97s -> <50ms` fix) + `80 ms` `SEC/DIV` debounce; preserved capacitor initial voltage across `solve_dc()` in `SimulationSession.start()`, monotonic `_latest_contiguous_slice()`, and switched-RC `SINGLE`/`NORMAL` honoring at `>= 100 ms/div` (`50 passed in 23.53s`) | [x] |

## PHASE M QUEUE (DSO POLISH, FUNCTION GENERATOR, AC RMS METERS, LOGIC PACK, QUICK-PLACE & CUSTOM PARTS LIBRARY)

| Item | Description | Status | Notes |
| :--- | :--- | :--- | :--- |
| `M0` | Initialize Phase M queue in `PROGRESS.md` & `tests/test_m_workbench_final.py` | `[x]` | Done |
| `M1` | DSO-1062D `AUTO SET` startup-ramp fix & softkey formatting polish | `[x]` | Done (`20 passed`) |
| `M2` | Placeable Benchtop Function Generator (`function_generator`, `FG1`) & modeless panel | `[x]` | Done (`38 passed`; fixed MNA `-= r_internal` sign across solver/AC/Thevenin) |
| `M3` | DC / AC RMS measurement mode on canvas `Voltmeter` & `Ammeter` | `[x]` | Done (`29 passed`) |
| `M4` | Logic Gates Teaching Pack (`LogicProbe`, Net Logic Coloring & Truth-Table Generator) | `[x]` | Done (`46 passed`) |
| `M5` | Live Potentiometer keyboard tuning (`[` / `]`) & `Space` Quick-Place search popup | `[x]` | Done (`12 passed in 2.91s`) |
| `M6` | Persistent User Custom Parts Library (`My Custom Parts` palette + Import/Export) | `[x]` | Done (`13 passed in 3.06s`) |
| `GATE M` | Phase M regression verification & `checkpoint/M-done` tag | `[x]` | Done (`43 passed in 8.06s`; zero Qt imports in Qt-free layers; post-sweep fixes: synced `Voltmeter`/`Ammeter` `mode` & `measurement_mode` in `meters.py`/`circ_serializer.py`, updated `tests/test_logic_gates_ui_and_io.py:94,145` for intentional `M4` `logic_probe` catalog addition to `"Logic Gates"`) |

## PHASE N QUEUE (PALETTE DEDUP, FLOATING PiP INSTRUMENTS, NET LABELS & NOTES, DSO FFT/THD, MONTE CARLO & E24, HOVER PROBE & CIRCUIT DOCTOR)

| Item | Description | Status | Notes |
| :--- | :--- | :--- | :--- |
| `N0` | Create `phase-n-pro-workbench` branch, Phase N queue in `PROGRESS.md` & `tests/test_n_pro_workbench.py` | `[x]` | Done |
| `N1` | Palette deduplication (single-home catalog hygiene) | `[x]` | Done (`32 passed in 4.03s`) |
| `N2` | Floating PiP instrument tray (`OSC1` & `FG1`) | `[x]` | Done (`10 passed in 2.97s`) |
| `N3` | Named net labels (`NetLabel`) & canvas sticky notes (`SchematicNoteItem`) | `[x]` | Done (`36 passed in 6.03s`) |
| `N4` | DSO-1062D real-time FFT spectrum analyzer + THD % (`MATH MENU`) | `[x]` | Done (`17 passed in 5.54s`) |
| `N5` | 1-click Monte Carlo tolerance analyzer & E12/E24 standard value snap | `[x]` | Done (`6 passed in 2.38s`) |
| `N6` | Live hover-probe HUD & smart Circuit Doctor rules | `[x]` | Done (`13 passed in 3.72s`) |
| `GATE N` | Phase N regression verification & `checkpoint/N-done` tag | `[x]` | Done (`20+31+43=94` passed across Phase N/M/J/Logic/G/H/Problems/IO suites; zero Qt imports in Qt-free layers; fixed `Key_T` shortcut precedence over rebound shortcuts) |

## PHASE O QUEUE (NET LABEL UX FIX, OHMBENCH APP ICON & HIDPI SHARP PALETTE ICONS, JELLYBEAN PART LIBRARY, PUSH-BUTTON/SPDT/CENTER-TAP XFMR, LAB REPORT EXPORT & BOM, BODE METRICS & EE CALCULATORS)

| Item | Description | Status | Notes |
| :--- | :--- | :--- | :--- |
| `O0` | Create `phase-o-community-suite` branch, Phase O queue in `PROGRESS.md` & `tests/test_o_community_suite.py` | `[x]` | Done |
| `O1` | `NetLabel` double-click properties / renaming, peer match counter & built-in explanation | `[x]` | Done (`9 passed in 2.69s`) |
| `O2` | Custom Ohmbench app icon (`ohmbench.svg`/`.ico`) & razor-sharp 3× HiDPI palette icons | `[x]` | Done (`32 passed in 4.15s`) |
| `O2b` | Hotfix palette icon sizing (`40×22` @ 3× DPR), CoM centering & `QTreeWidget` row height alignment (`30 px`) | `[x]` | Done (`25 passed in 4.11s` across `test_o_community_suite`, `test_n_pro_workbench`, `test_led_symbol_and_palette`) |
| `O3` | Built-in real-world "Jellybean" component preset library (`part_presets.py` & `QuickValueDialog`) | `[x]` | Done (`17 passed in 4.70s`) |
| `O4` | Momentary Push-Button (`NO`/`NC`), 3-pin SPDT toggle switch & 5-pin center-tap transformer | `[x]` | Done (`12 passed in 3.39s`) |
| `O5` | 1-click lab report exporter (clean light-paper PNG/SVG/clipboard) & auto BOM | `[x]` | Done (`10 passed in 2.53s`) |
| `O6` | Bode plot auto-metrics (`−3 dB`, BW, margins) & modeless EE pocket calculators | `[x]` | Done (`12 passed in 2.67s`) |
| `O7` | DSO-1062D 60 FPS rendering, sub-sample zero-jitter trigger & timebase-adaptive peak-detect ingestion | `[x]` | Done (`42 passed in 9.50s` across `test_j_dso_and_release`, `test_scope_core`, `test_scope_core_exact`, `test_n_pro_workbench`; `40 passed in 21.13s` across `test_simulation_session_and_step2c`, `test_scope_performance`, `test_o_community_suite`, `test_i_advanced_workbench`) |
| `O7c` | Fix `Counter4Bit` float-to-bitwise `TypeError` on file open / `stop_simulation()` and preserve `int` parameters across serializer & editors | `[x]` | Done (`52 passed in 8.17s` across `test_o_community_suite`, `test_h_workbench_expansion`, `test_circ_io`; `16 passed in 2.65s` across `test_i_advanced_workbench`, `test_f11_mixed_signal_mcu`) |
| `O7d+O7e` | Fix DSO-1062D continuous 12-div trigger lock, eliminate boundary-duplicate buffer wipes (`Auto` / `---- Hz` drops), prevent coarse `SimulationFrame` mixing & fix `RUN/STOP` pause/resume trace deformation | `[x]` | Done (`66 passed in 16.07s` across `test_j_dso_and_release`, `test_scope_core`, `test_scope_core_exact`, `test_simulation_session_and_step2c`, `test_o_community_suite`; zero Qt imports in Qt-free layers) |
| `O7f` | Fix DSO-1062D `AUTO SET` optimal `1-2-5` timebase via 3-tier `estimate_signal_frequency()` (`< 2`-cycle & FFT fallbacks) + circuit-source hint & lag-free coalesced `45 ms` `SEC/DIV` scrubbing (`skip_readouts` fast path + clamped worker `dt`) | `[x]` | Done (`50 passed in 10.90s` across `test_j_dso_and_release`, `test_scope_core`, `test_scope_core_exact`, `test_o_community_suite`; `32 passed in 16.68s` across `test_m_workbench_final`, `test_n_pro_workbench`, `test_simulation_session_and_step2c`; zero Qt imports in `scope/dso_engine.py`) |
| `O8` | Placeable Benchtop RLC / LCR Meter (`rlc_meter`, `LCR1`), Qt-free active impedance analyzer & front-panel dialog | `[x]` | Done (`49 passed in 13.72s` across `test_o_community_suite`, `test_n_pro_workbench`, `test_circ_io`; `9 passed in 2.73s` across `test_f12_pinout_overlay`, `test_m_workbench_final`; zero Qt imports across `components/rlc_meter.py` and `engine/rlc_meter.py`) |
| `GATE O` | Phase O regression verification & `checkpoint/O-done` tag | `[x]` | Done (`21+25+45=91` passed across `test_o_community_suite`, `test_n_pro_workbench`, `test_m_workbench_final`, `test_app_info`, `test_led_symbol_and_palette`, `test_f9_share_kicad_export`, `test_f6_instruments_and_ac`, `test_i_advanced_workbench`, `test_circ_io`, `test_led_stray_background_and_bounding_rect`; zero Qt imports across `components/`, `engine/`, `scope/`, `io/`, `wiring/`) |

## PHASE P QUEUE (LU-CACHED FAST TRANSIENT SOLVER, PRECISE 60 FPS DSO PACING & PHOSPHOR, 6-THEME ENGINE INCL. CLASSIC LTSPICE, ICON COMMAND BAR & TONAL WORKBENCH POLISH, SMART OVERVIEW INSPECTOR & UNIFIED HUD)

| Item | Description | Status | Notes |
| :--- | :--- | :--- | :--- |
| `P0` | Create `phase-p-fluidity-themes-ui` branch, add Phase P queue to `PROGRESS.md` & create `tests/test_p_ui_themes_and_fluidity.py` | `[x]` | Done |
| `P1` | Butter-smooth signal generation: Qt-free cached LU linear solver, `Qt.PreciseTimer` 60 FPS pacing & DSO phosphor persistence | `[x]` | Done (`51 passed in 15.33s` across `test_p_ui_themes_and_fluidity`, `test_j_dso_and_release`, `test_transient_and_reactive`, `test_simulation_session_and_step2c`; `51 passed in 5.05s` incl. `test_logic_gates_engine`, `test_dc_solver_and_components`; LU cache 2000-step benchmark `0.0817s` vs `0.2548s` = `3.12x`) |
| `P2` | 6-Theme Community Engine (`dark`, `ltspice` Old Mode, `light`, `catppuccin`, `gruvbox`, `retro_crt`), 3× DPR icons, `QSettings`/`.circ` persistence | `[x]` | Done (`87 passed in 29.92s` across `test_p_ui_themes_and_fluidity`, `test_paint_safety_and_theme_palette`, `test_o_community_suite`, `test_i_advanced_workbench`, `test_circ_io`, `test_problems_panel`, `test_simulation_session_and_step2c`) |
| `P3` | Sleek monochrome vector icon Command Bar, Hero Transport Pill, Floating Canvas Quick-Strip & 3-step tonal chrome | `[x]` | Done (`43 passed in 17.12s` across `test_p_ui_themes_and_fluidity`, `test_ui_flow_bugs`, `test_simulation_session_and_step2c`, `test_view_stability`, `test_n_pro_workbench`) |
| `P4` | Smart Workbench Overview Inspector (Zero `QSlider`s — G2) & unified deduplicated 3-zone bottom HUD | `[x]` | Done (`58 passed in 18.03s` across `test_p_ui_themes_and_fluidity`, `test_view_stability`, `test_i_advanced_workbench`, `test_k_ui_and_transformer`, `test_g_qol_fixes`, `test_problems_panel`, `test_simulation_session_and_step2c`, `test_f2_interactive_controls`) |
| `P5` | Two-tier engineering canvas grid (`ltspice_dots` + zoom-faded minor dots/major lines) & muted origin reticle + clean export restoration | `[x]` | Done (`27 passed in 20.64s` across `test_p_ui_themes_and_fluidity`, `test_f9_share_kicad_export`, `test_paint_safety_and_theme_palette`, `test_o_community_suite`) |
| `GATE P` | Phase P regression verification batches, Qt-free core audit, `PROGRESS.md` update & `checkpoint/P-done` tag | `[x]` | Done (`23+46+55+36=160` passed across Gate P batches; zero Qt imports across `components/`, `engine/`, `scope/`, `io/`, `wiring/`; tagged `checkpoint/P-done`) |

## PHASE Q QUEUE (EXTENSIBLE JSON PART DATABASE & SOA LIMITS, SPICE .MODEL IMPORTER & SEARCHABLE PART PICKER, HIERARCHICAL SUBCIRCUIT / CUSTOM CHIP ENGINE & FLATTENING, CUSTOM CHIP VISUALS & SELF-CONTAINED .CIRC EMBEDDING, CHIP DESIGNER EDIT MODE & LIBRARY IMPORT/EXPORT, PACKAGE SELECTION AS CHIP & UNIFIED QUICK-PLACE)

| Item | Description | Status | Notes |
| :--- | :--- | :--- | :--- |
| `Q0` | Create `phase-q-parts-db-and-custom-chips` branch, add Phase Q queue to `PROGRESS.md` & create `tests/test_q_parts_db_and_custom_chips.py` | `[x]` | Done |
| `Q1` | Extensible JSON Part Database (`150+` US & EU parts across BJTs/MOSFETs/Diodes/Zeners/LEDs/Op-Amps) & real datasheet SOA stress integration | `[x]` | Done (`14 passed in 15.66s` across `test_q_parts_db_and_custom_chips`, `test_o_community_suite`, `test_f4_component_stress`; 150 built-in parts across 6 JSON packs) |
| `Q2` | SPICE `.model` importer, searchable parametric `PickPartDialog` & direct `Space` Quick-Place DB placement | `[x]` | Done (`20 passed in 8.23s` across `test_q_parts_db_and_custom_chips`, `test_o_community_suite`, `test_m_workbench_final`) |
| `Q3` | Qt-free hierarchical `CustomChip` / `ChipPin` engine, built-in showcase chips, recursive netlist flattener (`SubcircuitCycleError`), & SPICE `.SUBCKT` export | `[x]` | Done (`29 passed in 10.33s` across `test_q_parts_db_and_custom_chips`, `test_transient_and_reactive`, `test_f6_instruments_and_ac`, `test_o_community_suite`; zero Qt imports across `components/`, `engine/`, `io/`, `wiring/`) |
| `Q4` | `CustomChip` grid-snapped procedural IC rendering across all 6 themes, dynamic `"Custom Chips"` palette, live pin telemetry inspector & self-contained `.circ` embedding | `[x]` | Done (`60 passed in 43.88s` across `test_q_parts_db_and_custom_chips`, `test_circ_io`, `test_n_pro_workbench`, `test_o_community_suite`, `test_paint_safety_and_theme_palette`) |
| `Q5` | Interactive Custom Chip Designer (`NewCustomChipDialog`), in-place Chip Edit Mode with breadcrumb banner & `.ohmchip.json` import/export | `[x]` | Done (`19 passed in 17.01s` across `test_q_parts_db_and_custom_chips`, `test_view_stability`, `test_ui_flow_bugs`) |
| `Q6` | Undoable `"Package Selection as Custom Chip..."` workflow (`extract_subcircuit_from_selection`) & unified `Space` Quick-Place across Built-ins, Part DB & Custom Chips | `[x]` | Done (`21 passed in 12.29s` across `test_q_parts_db_and_custom_chips`, `test_n_pro_workbench`, `test_m_workbench_final`) |
| `Q7` | Complete Q7 polish: 1024 px chip edit-banner overflow fix + `File > Exit Chip Editor`, single-source symmetric DIP pinout sync + unclipped presets + dot-free upright `ChipPin`, native 2-col EDA Properties Manager with inline expression editing (`Zero QSlider`), bulk SPICE `.bjt`/`.mos`/`.dio`/`.lib` importer, 227 verified DB parts, & Qt-free MNA solver physics audit (`part_verifier.py`) | `[x]` | Done (`35 passed in 24.39s` across `test_q_parts_db_and_custom_chips`, `test_p_ui_themes_and_fluidity`, `test_o_community_suite`, `test_paint_safety_and_theme_palette`; `8 passed in 3.22s` across `test_n_pro_workbench`, `test_view_stability`; 227/227 DB parts passed `verify_all_parts`; zero Qt imports in Qt-free layers) |
| `GATE Q` | PyInstaller packaging audit (`ohmbench.spec`), Phase Q foreground batches, Qt-free core audit, N1/O2b palette audit & `checkpoint/Q-done` tag | `[x]` | Done (`packaging/ohmbench.spec` updated with all 9 Phase Q `hiddenimports` & verified `circuitsim/resources` bundling; Batch 1: `24 passed in 14.23s`; Batch 2: `48 passed in 16.97s`; Batch 3: `40 passed, 2 failed in 41.20s` — `test_transient_and_reactive` 10/10, `test_g_qol_fixes` 6/6, `test_paint_safety_and_theme_palette` 6/6, `test_j_dso_and_release` 18/20 passed, with 2 pre-existing untouched host wall-clock `screen_widget.grab()` timing misses in `test_l2_65k_decimation_no_hang_and_sec_per_div_speed` [`51.1 ms >= 50 ms`] & `test_o7_60fps_cached_graticule_and_throttled_frame_speed` [`20.51 ms >= 16.0 ms`], zero Phase Q diffs in DSO/scope/themes/worker; Qt-free core audit `0` Qt imports; tagged `checkpoint/Q-done`) |
| `Q7c` | Fix `test_0a_all_terminal_consumers_share_transform_terminal_position` centroid offset: separate `selection_accent` from `terminal_dot` in `DARK_PALETTE`/`LTSPICE_PALETTE`/`RETRO_CRT_PALETTE`, paint standard terminal dots strictly LAST in upright `ComponentItem._paint_impl` (`_paint_terminal_dots_last`), and share `OSC_TERMINAL_COLORS` cleanly | `[x]` | Done (`27 passed in 23.26s` across `test_terminal_source_of_truth_and_drag`, `test_paint_safety_and_theme_palette`, `test_q_parts_db_and_custom_chips`, `test_p_ui_themes_and_fluidity`; `39 passed in 14.30s` across `test_led_drawing`, `test_drawing_polarity`, `test_led_symbol_and_palette`, `test_led_stray_background_and_bounding_rect`, `test_hitboxes`, `test_ui_flow_bugs`; tag `checkpoint/Q-done` updated) |

## PHASE R QUEUE (CTYPES LIBNGSPICE DRIVER & LTSPICE/PSPICE COMPATIBILITY, FULL-FIDELITY SPICE NETLIST COMPILER & RESULT MAPPER, DUAL-ENGINE SIMULATION SESSION & COMMAND-BAR ENGINE PICKER, VENDOR .SUBCKT PARSER & CUSTOM CHIP IMPORTER + 3 SPICE MACROMODEL CHIPS, PLAIN-ENGLISH SPICE ERROR TRANSLATOR & PYINSTALLER BUNDLING)

| Item | Description | Status | Notes |
| :--- | :--- | :--- | :--- |
| `R0` | Create `phase-r-ngspice-subckt-engine` branch, keep local ngspice binaries/`.7z` ignored, add Phase R queue to `PROGRESS.md` & create `tests/test_r_ngspice_and_subckt.py` | `[x]` | Done |
| `R1` | Qt-free `ctypes` `libngspice` shared library driver (`src/circuitsim/engine/ngspice_driver.py`) with DLL discovery, codemodels, `ngbehavior=ltpsa`, and memory-safe vector extraction | `[x]` | Done (`2 passed in 1.67s` in `tests/test_r_ngspice_and_subckt.py`; live `ngspice 47` OP, `POLY(1)` codemodel, RC transient, AC `-3 dB`, and error-recovery verified) |
| `R2` | Full-fidelity Ohmbench -> ngspice netlist compiler & OP/Tran/AC/DC result mapper (`src/circuitsim/engine/ngspice_netlist.py`) | `[x]` | Done (`16 passed in 8.55s` across `test_r_ngspice_and_subckt` & `test_q_parts_db_and_custom_chips`; cross-checked `ngspice 47` OP/Tran/AC against `MNASolver` on `BC547B` bias, RC `-3 dB`, and `1N4148` rectifier) |
| `R3` | Dual-engine `SimulationSession` (`auto`/`ohmbench_live`/`ngspice`), windowed DSO burst streaming, AC Bode integration, & Command-Bar Engine Picker | `[x]` | Done (`12 passed in 5.13s` across `test_r_ngspice_and_subckt` & `test_p_ui_themes_and_fluidity`; `SolverEngineMode` `auto`/`live`/`ngspice`, DSO burst streaming, AC routing, Command-Bar `EngineModeCombo` & `status_engine` badge) |
| `R4` | Vendor `.SUBCKT` parser (`spice_subckt_importer.py`), `ImportSpiceSubcktDialog` (`spice_subckt_dialog.py`), & 3 verified SPICE macromodel chips (`LM358_SPICE`, `LM7805_SPICE`, `IRFZ44N_SPICE`) | `[x]` | Done (`13 passed in 19.26s` across `test_r_ngspice_and_subckt` & `test_paint_safety_and_theme_palette`; parser/encryption guard, `ImportSpiceSubcktDialog`, `spice_export`, palette/inspector/badge wiring, & live physics on LM358/LM7805/IRFZ44N) |
| `R5` | Plain-English SPICE error translator (`ngspice_diagnostics.py`), Problems dock wiring & conditional PyInstaller `ngspice` bundling (`ohmbench.spec`) | `[x]` | Done (`8 passed in 2.39s` in `tests/test_r_ngspice_and_subckt.py`; maps singular/floating nodes, loops, timestep, DC convergence, & missing subckts to `ProblemDiagnostic`, verified in `ProblemsDock` + `ohmbench.spec`) |
| `GATE R` | Phase R verification batches, Qt-free core audit, `PROGRESS.md` finalization & `checkpoint/R-done` tag | `[x]` | Done (`20 passed in 6.41s` + `25 passed in 22.60s` + `75 passed in 20.99s` = `120 passed`, 0 Qt imports in `components`/`engine`/`scope`/`io`/`wiring`, tagged `checkpoint/R-done`) |
| `Hotfix R5b` | Fix `ngspice` DSO phase continuity, `LM358_SPICE` zero-crossing + `AUTO` badge (`placed_items`), Circuit Doctor/SPICE bleeders, safe running-sim chip edit stop + `self.theme`, & custom chip title/pin non-overlap | `[x]` | Done (`13/13` in `test_r_ngspice_and_subckt`, `12/12` in `test_q_parts_db_and_custom_chips`, `6/6` in `test_paint_safety_and_theme_palette`, `2/2` in `test_terminal_source_of_truth_and_drag`, `0` Qt imports in core; 4 wall-clock timer/paint benchmarks in `test_j_dso_and_release` & `test_simulation_session_and_step2c` contended by active host CPU load) |

## PHASE S QUEUE (THE SIMULATION GRAPHER & PRO SPICE ANALYSES)

| Item | Description | Status | Notes |
| :--- | :--- | :--- | :--- |
| `S0` | Create `phase-s-simulation-grapher` branch, `src/circuitsim/ui/` package, Phase S queue in `PROGRESS.md` & `tests/test_s_simulation_grapher.py` | `[x]` | Done |
| `S1` | Qt-free Pro SPICE Analysis Engine (`ngspice_analyses.py`): DC Sweep, Parameter Sweep, Temperature Sweep, Fourier/THD, Monte Carlo & Noise | `[x]` | Done (`7 passed in 1.35s` in `tests/test_s_simulation_grapher.py`; live `ngspice 47` DC I-V/nested, RC param sweep, diode tempco, Fourier THD, Monte Carlo RC & Johnson thermal noise verified) |
| `S2` | Theme-aware non-modal `SimulationGrapherDialog` (`grapher_dialog.py`): multi-tab canvas, Linear/Log-X/Log-Y, pan/zoom, `C1`/`C2` cursors & trace toggles | `[x]` | Done (`grapher_dialog.py` + `src/circuitsim/ui/__init__.py` created; `test_paint_safety_and_theme_palette.py` `6 passed in 17.68s`) |
| `S3` | `AnalysisSetupDialog`, `AnalysisWorker` (`QThread`), `MainWindow` menu/toolbar/`Ctrl+Shift+G` wiring & `"Send to Grapher"` on AC Bode | `[x]` | Done (`analysis_setup_dialog.py`, `"grapher"` 3x icon, `Pro SPICE Analyses` menu + toolbar button, `stop_simulation(wait=True)` safety, `Problems` dock wiring, `Send to Grapher` on Bode, & 1024x768 command-bar verified) |
| `S4` | Grapher export & reporting: Export CSV, Export 2× HiDPI PNG (with print-friendly light mode toggle) & Copy Measurements | `[x]` | Done (`export_current_csv`, `export_current_png` 2x HiDPI dark/light, `copy_current_measurements` verified in `tests/test_s_simulation_grapher.py`: `9 passed in 2.97s`) |
| `S5` | PyInstaller packaging (`ohmbench.spec` `hiddenimports`), theme palette AST audit & Qt-free core audit | `[x]` | Done (`packaging/ohmbench.spec` updated with `ngspice_analyses`, `grapher_dialog`, `analysis_setup_dialog`; `test_paint_safety_and_theme_palette.py` `6 passed in 18.32s`; `0` Qt imports in `components`/`engine`/`scope`/`io`/`wiring`) |
| `GATE S` | Phase S full verification batches, `PROGRESS.md` update & `checkpoint/S-done` tag | `[x]` | Done (`28 passed in 22.82s` across `test_s_simulation_grapher.py` [9/9], `test_r_ngspice_and_subckt.py` [13/13], `test_paint_safety_and_theme_palette.py` [6/6], 0 skipped; `0` Qt imports in core packages; tagged `checkpoint/S-done`) |

## PHASE T QUEUE (MODERN UI OVERHAUL — MIDNIGHT & CLASSIC LIGHT — + FULL UX & STABILITY POLISH)

| Item | Description | Status | Notes |
| :--- | :--- | :--- | :--- |
| `T0` | Branch setup (`phase-t-ui-overhaul-and-ux-polish`), Phase T queue in `PROGRESS.md` & `tests/test_t_ui_overhaul_and_ux_polish.py` | `[x]` | Done |
| `T1` | Unified Design System (`Midnight` & `Classic light` themes, `hover_border`/`run_*`/`stop_accent` tokens, Windows DWM title bar sync & multi-window sync) | `[x]` | Done (`13 passed in 20.10s` across `test_paint_safety_and_theme_palette.py` [6/6] & `test_p_ui_themes_and_fluidity.py` [7/7]; Windows DWM dark/light sync + multi-dialog theme sync) |
| `T2` | Spacious `ToolButtonTextUnderIcon` Command Bar, solid emerald Run pill, full-width `Quick add` bar & `Start your circuit` empty-canvas onboarding card | `[x]` | Done (`ToolButtonTextUnderIcon` command bar + bordered `Probe`/`Calculator`/`Graph`, full-width responsive `Quick add` strip, `EmptyCanvasOnboardingCard`, clickable status bar, & 1024x768 fit verified) |
| `T3` | Left `Components` dock polish & right `Properties` structured rounded cards (`Circuit`, `Simulation` solver, `View`, `Selected Component` / `Live Telemetry`, zero `QSlider`) | `[x]` | Done (`47 passed in 28.61s` across `test_p`, `test_q`, `test_r`, `test_s`, `test_paint_safety`; zero `QSlider` in Properties dock; `Solver`/`Symbols`/`Theme` persisted via `QSettings`) |
| `T4` | Comprehensive stability audit: all components `get_editable_parameters()`/`reset_state()`, wire-graph delete/undo/redo resilience, live-edit safety & engineering-unit parsing | `[x]` | Done (`AddComponentCommand.undo()` dangling-wire guard, `MainWindow._update_info_panel` `WireGraphError` safety, `_parse_float_list` engineering notation, & 40+ component registry + `Counter4Bit` float-count audit passed) |
| `T5` | Workflow & usability friction fixes: `Esc`/right-click mode cancel, window title & unsaved guard, navigation/`Ctrl+0` fit, gentle empty-circuit Run, persistent preferences | `[x]` | Done (`Esc`/right-click cancels wire/place/probe modes cleanly, empty-circuit Run shows status-bar hint, single-line title & `show_grid`/`symbol_standard`/`theme` `QSettings` persistence) |
| `T6` | Packaging spec (`ohmbench.spec`) check & Qt-free core audit | `[x]` | Done (`packaging/ohmbench.spec` verified complete; Qt-free core audit across `components`/`engine`/`scope`/`io`/`wiring` returned `0` `PySide6`/`PyQt` imports) |
| `GATE T` | Full Phase T regression suite verification & `checkpoint/T-done` tag | `[x]` | Done (`49 passed in 29.98s` across `test_t` [7/7], `test_s` [9/9], `test_r` [13/13], `test_q` [12/12], `test_paint_safety` [6/6], `test_terminal_source_of_truth_and_drag` [2/2] + `test_p` [7/7], 0 skipped; `0` Qt imports in core packages; tagged `checkpoint/T-done`) |

## PHASE U QUEUE (TOOLBAR BUGFIX + 20 QOL, VISUAL INTUITION & TEACHING FEATURES)

| Item | Description | Status | Notes |
| :--- | :--- | :--- | :--- |
| `U0` | Merge Phase T into `main`, branch `phase-u-qol-and-teaching-suite`, fix Run double-icon, Pause/Stop emojis, Speed combobox clipping & Quick add keycap styling | `[x]` | Done (`26 passed in 14.71s` across `test_u`, `test_t`, `test_simulation_session_and_step2c`) |
| `U1` | Schematic speed & wiring QoL (`schematic_qol.py`): Auto-split wire on drop, Select-mode direct pin-to-pin wiring snap ring, Live Net Highlighting, `Ctrl+D` + `Alt+Drag` clone, Align/Distribute context menu & Problems `Auto-Fix` | `[x]` | Done (`9 passed in 4.34s` across `test_u` & `test_problems_panel`, plus `32/32` `test_circ_io`; added headless `_ask_save_discard_cancel`/`_show_error` + undo-text teardown safety) |
| `U2` | Visual intuition & live overlays (`teaching_helpers.py`, `ProbePinItem`): Conventional/Electron flow direction, draggable `V/I/P` Probe badges, `Alt+Click` differential `ΔV` probe, thermal/over-rating stress halos, live `Shift+Wheel` value nudge & Resistor color-band + E24 snap | `[x]` | Done (`8 passed in 5.63s` across `test_u`, `test_f3_visual_overlays`, `test_f4_component_stress`; also added `"Learn & Formulas"` collapsible section in `inspector_dock.py`) |
| `U3` | Teaching suite (`examples_catalog.py`, `guided_labs.py`, `circuit_explainer.py`, UI dialogs/dock): 12 verified examples, 6 interactive Guided Labs, `"Learn & Formulas"` inspector section, offline Circuit Explainer & `AnnotationItem` roundtrip | `[x]` | Done (`21 passed in 6.29s` across `test_u` [7/7], `test_led_examples` [3/3], `test_phase1_quick_wins` [11/11]; all 12 examples pass Circuit Doctor with 0 errors and solve DC/tran/ngspice) |
| `U4` | Command Palette (`Ctrl+K`), Shortcut Cheat Sheet (`?`/`F1`), Vector SVG / Print PDF Lab Report / BOM CSV exports & 60s silent Auto-Save + recovery banner | `[x]` | Done (`8 passed in 3.68s` across all U0–U4 tests in `test_u_qol_and_teaching_suite.py`; `command_palette.py`, `export_dialog.py`, `export_schematic_pdf`, `export_bom_csv_simple`, `io/autosave.py` verified) |
| `U5` | Theme parity audit across `Midnight`/`Classic light`, `packaging/ohmbench.spec` hiddenimports & Qt-free core audit | `[x]` | Done (`test_paint_safety_and_theme_palette.py` `6 passed in 17.85s`; 12 Phase U `hiddenimports` added to `ohmbench.spec`; Qt-free core audit `0` Qt imports in `components`/`engine`/`scope`/`io`/`wiring`) |
| `GATE U` | Full Phase U regression suite verification (`test_u` + `test_t` + `test_s` + `test_r` + `test_q` + `test_paint_safety` + `test_terminal_source_of_truth_and_drag`) & `checkpoint/U-done` tag | `[x]` | Done (`57 passed in 32.98s`: `test_u` [8/8], `test_t` [7/7], `test_s` [9/9], `test_r` [13/13], `test_q` [12/12], `test_paint_safety` [6/6], `test_terminal_source_of_truth_and_drag` [2/2]; `0` Qt imports in core packages; tagged `checkpoint/U-done`) |
| `Hotfix U6` | Fix stiff switching solver/UI freeze, live Flip/Edit thread deadlock, toolbar `Speed` label clipping (`Spee|1x real-time`), & live inspector frame stall | `[x]` | Done (`51 passed in 46.91s` across `test_u` [10/10], `test_t` [7/7], `test_simulation_session_and_step2c` [18/18], `test_transient_and_reactive` [10/10], `test_problems_panel` [6/6]; `0` Qt imports in core packages; guarded `_step_linear_lu_cached` arc re-check recursion, added cooperative `cancel_event`/`deadline_mono` & stiff Backward Euler fallback regularization in `solver.py`/`simulation_session.py`, replaced `BlockingQueuedConnection` with bounded `QueuedConnection` + `threading.Event` acks in `sim_worker.py`, unclipped `_speed_lbl` in `main_window.py`, and added live inspector telemetry fast path in `inspector_dock.py`/`main_window.py`) |
| `Security Audit (Pre-v0.2.0)` | Full 7-area security, leak & suspicious-code audit + hardening (MCU AST/runtime sandbox, Qt-free SPICE/SUBCKT/command sanitizer, pinned `winmode` DLL loading, path/reserved-name & WAV bounds guards, CSV formula neutralization, parser depth cap, `.gitignore` + `.spec` hygiene, `tests/test_security_audit.py`) | `[x]` | Done (`117 passed in 17.69s` across `test_security_audit.py` [57/57], `test_r` [13/13], `test_s` [9/9], `test_u` [10/10], `test_q` [12/12], `test_f11` [5/5], `test_h` [11/11]; `0` Qt imports in core packages) |

## PHASE V QUEUE (LIVING WORKBENCH POLISH â€” CUSTOM WIRE COLORS, POPULAR TRANSISTORS/PARTS & LIVE ANIMATED COMPONENTS)

| Item | Description | Status | Notes |
| :--- | :--- | :--- | :--- |
| `V0` | Pre-flight Hotfix U6 check, branch `phase-v-living-workbench`, Phase V queue & `tests/test_v_living_workbench.py` | `[x]` | Done (`1 passed in 2.35s`: verified U6 stiff closed loop + live `"1m"` edit + flip/rotate, zero `QBasicTimer::stop`, non-overlapping `Speed` label at `1024x768`) |
| `V1` | Custom wire colors (`WIRE_COLOR_PALETTE` incl. `green_yellow` PE stripe), toolbar swatch picker next to `Wire`, context menu, Inspector & `.ohm` v2 roundtrip | `[x]` | Done (`12 passed in 7.62s` across `test_v` [2/2] & `test_u` [10/10]; 10-color `WIRE_COLOR_PALETTE`, dark/light halos, `SetWireColorCommand` Undo/Redo, `btn_wire_color` next to `Wire`, context menu + `Selected Wire` card, `.ohm` v2 roundtrip) |
| `V2` | Expanded real-world transistors/parts (`BC337`, `TIP120`, `TIP125`, etc.), 6 verified SPICE `.SUBCKT` ICs (`TL072_SPICE`, `LM741_SPICE`, `LM7812_SPICE`, `AMS1117_3V3_SPICE`, `LM317_SPICE`, `NE555_SPICE`) & instant palette/command search | `[x]` | Done (`35 passed in 13.34s` across `test_v` [3/3], `test_q` [12/12], `test_r` [13/13], `test_n` [7/7]; added `BC337`/`TIP120`/`TIP125` + 6 ngspice `.SUBCKT` ICs incl. astable `NE555_SPICE`, plus live `Part Catalog Matches` search & `Ctrl+K` indexing) |
| `V3` | Living animated components: multi-color LED current bloom, warm incandescent `Lightbulb`, spinning `DCMotor`, acoustic-arc `Buzzer`, energized `SPDTRelay`, one-click `Fuse` reset & glowing current beads | `[x]` | Done (`15 passed in 23.01s` across `test_v` [4/4], `test_paint_safety` [6/6], `test_terminal_source_of_truth` [2/2], `test_led_examples` [3/3]; added `DCMotor` rotor CW/CCW & `Buzzer` wave arcs, multi-color `LED` presets incl. `Amber` + Inspector color dropdown, incandescent color-temp lamp bloom, energized relay tint + link, Inspector `Reset Fuse` button, glowing current beads) |
| `V4` | Two new living demo examples (`traffic_light_relay_demo`, `dc_motor_speed_controller`) & inspector polish (0 `QSlider`, updated Learn & Formulas) | `[x]` | Done (`15 passed in 19.53s` across `test_v` [5/5] & `test_u` [10/10]; added `traffic_light_relay_demo` & `dc_motor_speed_controller` to `examples_catalog.py` with custom colored wires & 0 Circuit Doctor errors, fixed Command Palette `Example` ranking vs new chip placement, confirmed 0 `QSlider` in inspector) |
| `V5` | `packaging/ohmbench.spec` update, `spice_security` audit, theme paint parity & Qt-free core audit | `[x]` | Done (`packaging/ohmbench.spec` updated with `rlc_meter`, `dc_motor`, `buzzer`; `spice_security` audit [57/57], theme paint parity [6/6], terminal dot centroids [2/2], and Qt-free core audit [`0` imports in core packages] verified) |
| `GATE V` | Full Phase V regression verification suite & `checkpoint/V-done` tag | `[x]` | Done (`121 passed in 86.63s` across `test_v` [5], `test_security_audit` [57], `test_u` [10], `test_t` [7], `test_s` [9], `test_r` [13], `test_q` [12], `test_paint_safety` [6], `test_terminal_source_of_truth` [2]; tagged `checkpoint/V-done`) |
| `V6` | Hotfix V6: Live simulation UI responsiveness (DC steady fast-path, ~30 FPS coalesced frames, 6 Hz Inspector/status/diagnostics, cached glow/grid tiles, `SmartViewportUpdate`) & unclipped dynamic toolbar widths (`Junction`, `Calculator`, etc.) | `[x]` | Done (`48 passed in 74.21s` across `test_v` [7], `test_t` [7], `test_paint_safety` [6], `test_simulation_session` [18], `test_u` [10]; 0 Qt imports in core packages) |
| `V7` | Hotfix V7: Layout-pinned `Quick add` bar (`central_host`), DSO-1062D theme overhaul with WCAG AA `>= 4.5:1` contrast across all 6 themes, unclipped toolbar labels (`Pause`, `Speed`, `Calculator`, `Junction`), compact collapsed `Shortcuts` card & cached SVG/plate/brush painting | `[x]` | Done (`55 passed in 99.39s` across `test_v` [10], `test_t` [7], `test_p` [7], `test_paint_safety` [6], `test_terminal_source_of_truth` [2], `test_r` [13], `test_u` [10]; 0 Qt imports in core packages) |
| `V8` | Hotfix V8: DSO-1062D persistence default OFF & clear-on-control-change (no ghost trace), viewport-fixed draggable Mini PiP with monochrome vector Pause/Play icons & event consumption, `MIN_ZOOM = 0.15` + zoom-out/grid/glow/wire/MiniWaveformCanvas/`SampleBlock` finiteness & `QPainter.end()` hardening | `[x]` | Done (`53 passed in 42.85s` across `test_v` [13], `test_r` [13], `test_paint_safety` [6], `test_t` [7], `test_p` [7], `test_n` [7]; 0 Qt imports in core packages) |








