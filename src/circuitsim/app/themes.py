"""Curated 6-theme community visual engine and color tokens for Ohmbench."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import os
from typing import Any


class ThemeMode(str, Enum):
    """Supported application visual themes."""

    DARK = "dark"
    LTSPICE = "ltspice"
    LIGHT = "light"
    CATPPUCCIN = "catppuccin"
    GRUVBOX = "gruvbox"
    RETRO_CRT = "retro_crt"


@dataclass(frozen=True)
class ThemePalette:
    """Complete color tokens used across UI chrome, canvas grid, wires, and schematic symbols."""

    mode: ThemeMode
    window_bg: str
    panel_bg: str
    canvas_bg: str
    grid_minor: str
    grid_major: str
    grid_origin: str
    symbol_stroke: str
    symbol_text: str
    symbol_label: str
    terminal_dot: str
    terminal_hover: str
    selection_accent: str
    ghost_tint: str
    border_color: str
    display_name: str
    is_dark: bool
    ui_bg_deep: str
    ui_bg_panel: str
    ui_bg_card: str
    ui_border: str
    ui_text: str
    ui_text_muted: str
    accent: str
    wire_color: str
    wire_junction: str
    symbol_fill: str
    symbol_pin: str
    label_text: str
    selection_color: str
    origin_cross: str
    grid_style: str  # "dot_line" | "ltspice_dots" | "lines"
    dock_title_bg: str
    hover_border: str = "#3B4A66"
    run_bg: str = "#1F883D"
    run_hover: str = "#26A148"
    run_pressed: str = "#196F32"
    stop_accent: str = "#D9383A"


DARK_PALETTE = ThemePalette(
    mode=ThemeMode.DARK,
    display_name="Midnight",
    is_dark=True,
    window_bg="#141923",
    panel_bg="#19202D",
    canvas_bg="#0F141C",
    grid_minor="#18202D",
    grid_major="#222D3F",
    grid_origin="#4C9AFF",
    symbol_stroke="#E6EDF7",
    symbol_text="#E6EDF7",
    symbol_label="#8B9BB4",
    terminal_dot="#38BDF8",
    terminal_hover="#FF7B72",
    selection_accent="#4C9AFF",
    ghost_tint="#60A5FA",
    border_color="#263042",
    ui_bg_deep="#141923",
    ui_bg_panel="#19202D",
    ui_bg_card="#19202D",
    ui_border="#263042",
    ui_text="#E6EDF7",
    ui_text_muted="#8B9BB4",
    accent="#4C9AFF",
    wire_color="#CBD5E1",
    wire_junction="#E6EDF7",
    symbol_fill="transparent",
    symbol_pin="#38BDF8",
    label_text="#E6EDF7",
    selection_color="#4C9AFF",
    origin_cross="#4C9AFF",
    grid_style="dot_line",
    dock_title_bg="#141923",
    hover_border="#3B4A66",
    run_bg="#1F883D",
    run_hover="#26A148",
    run_pressed="#196F32",
    stop_accent="#D9383A",
)

LTSPICE_PALETTE = ThemePalette(
    mode=ThemeMode.LTSPICE,
    display_name="Classic LTspice (Old Mode)",
    is_dark=False,
    window_bg="#E6E6E6",
    panel_bg="#E6E6E6",
    canvas_bg="#C8C8C8",
    grid_minor="#787878",
    grid_major="#505050",
    grid_origin="#000080",
    symbol_stroke="#000080",
    symbol_text="#000000",
    symbol_label="#000000",
    terminal_dot="#0000A0",
    terminal_hover="#C00000",
    selection_accent="#1D4ED8",
    ghost_tint="#2B59C3",
    border_color="#A0A0A0",
    ui_bg_deep="#DCDCDC",
    ui_bg_panel="#E6E6E6",
    ui_bg_card="#F2F2F2",
    ui_border="#A0A0A0",
    ui_text="#000000",
    ui_text_muted="#404040",
    accent="#0000A0",
    wire_color="#000080",
    wire_junction="#000080",
    symbol_fill="#FFFFC8",
    symbol_pin="#0000A0",
    label_text="#000000",
    selection_color="#1D4ED8",
    origin_cross="#404060",
    grid_style="ltspice_dots",
    dock_title_bg="#DCDCDC",
    hover_border="#707090",
    run_bg="#157347",
    run_hover="#198754",
    run_pressed="#115C38",
    stop_accent="#C00000",
)

LIGHT_PALETTE = ThemePalette(
    mode=ThemeMode.LIGHT,
    display_name="Classic light",
    is_dark=False,
    window_bg="#F5F7FA",
    panel_bg="#EDF1F5",
    canvas_bg="#FDFEFF",
    grid_minor="#EDF2F7",
    grid_major="#DCE4EE",
    grid_origin="#2563EB",
    symbol_stroke="#1E293B",
    symbol_text="#1E293B",
    symbol_label="#64748B",
    terminal_dot="#840000",
    terminal_hover="#DC2626",
    selection_accent="#1D4ED8",
    ghost_tint="#3B82F6",
    border_color="#DCE3EC",
    ui_bg_deep="#F5F7FA",
    ui_bg_panel="#EDF1F5",
    ui_bg_card="#FFFFFF",
    ui_border="#DCE3EC",
    ui_text="#1E293B",
    ui_text_muted="#64748B",
    accent="#2563EB",
    wire_color="#008400",
    wire_junction="#008400",
    symbol_fill="#FDFEFF",
    symbol_pin="#840000",
    label_text="#1E293B",
    selection_color="#2563EB",
    origin_cross="#64748B",
    grid_style="dot_line",
    dock_title_bg="#DCE2EA",
    hover_border="#B8C5D6",
    run_bg="#157347",
    run_hover="#198754",
    run_pressed="#115C38",
    stop_accent="#DC2626",
)

CATPPUCCIN_PALETTE = ThemePalette(
    mode=ThemeMode.CATPPUCCIN,
    display_name="Catppuccin Mocha",
    is_dark=True,
    window_bg="#181825",
    panel_bg="#181825",
    canvas_bg="#1E1E2E",
    grid_minor="#3B3D54",
    grid_major="#2B2C3D",
    grid_origin="#FAB387",
    symbol_stroke="#CDD6F4",
    symbol_text="#CDD6F4",
    symbol_label="#A6ADC8",
    terminal_dot="#A6E3A1",
    terminal_hover="#F38BA8",
    selection_accent="#FAB387",
    ghost_tint="#F9E2AF",
    border_color="#313244",
    ui_bg_deep="#181825",
    ui_bg_panel="#181825",
    ui_bg_card="#26263A",
    ui_border="#313244",
    ui_text="#CDD6F4",
    ui_text_muted="#A6ADC8",
    accent="#FAB387",
    wire_color="#89B4FA",
    wire_junction="#89B4FA",
    symbol_fill="transparent",
    symbol_pin="#A6E3A1",
    label_text="#CDD6F4",
    selection_color="#FAB387",
    origin_cross="#89B4FA",
    grid_style="dot_line",
    dock_title_bg="#212132",
    hover_border="#45475A",
)

GRUVBOX_PALETTE = ThemePalette(
    mode=ThemeMode.GRUVBOX,
    display_name="Gruvbox Warm Dark",
    is_dark=True,
    window_bg="#1D2021",
    panel_bg="#1D2021",
    canvas_bg="#282828",
    grid_minor="#45403D",
    grid_major="#363331",
    grid_origin="#FABD2F",
    symbol_stroke="#EBDBB2",
    symbol_text="#EBDBB2",
    symbol_label="#BDAE93",
    terminal_dot="#FABD2F",
    terminal_hover="#FB4934",
    selection_accent="#FE8019",
    ghost_tint="#FABD2F",
    border_color="#504945",
    ui_bg_deep="#1D2021",
    ui_bg_panel="#1D2021",
    ui_bg_card="#32302F",
    ui_border="#504945",
    ui_text="#EBDBB2",
    ui_text_muted="#BDAE93",
    accent="#FABD2F",
    wire_color="#B8BB26",
    wire_junction="#B8BB26",
    symbol_fill="transparent",
    symbol_pin="#FABD2F",
    label_text="#EBDBB2",
    selection_color="#FE8019",
    origin_cross="#FABD2F",
    grid_style="dot_line",
    dock_title_bg="#282828",
    hover_border="#665C54",
)

RETRO_CRT_PALETTE = ThemePalette(
    mode=ThemeMode.RETRO_CRT,
    display_name="Retro CRT / EAGLE Classic",
    is_dark=True,
    window_bg="#0B100C",
    panel_bg="#0F1410",
    canvas_bg="#090D0A",
    grid_minor="#1E3022",
    grid_major="#142017",
    grid_origin="#22C55E",
    symbol_stroke="#EF4444",
    symbol_text="#FBBF24",
    symbol_label="#FBBF24",
    terminal_dot="#22C55E",
    terminal_hover="#FBBF24",
    selection_accent="#34D399",
    ghost_tint="#4ADE80",
    border_color="#233326",
    ui_bg_deep="#0B100C",
    ui_bg_panel="#0F1410",
    ui_bg_card="#161E18",
    ui_border="#233326",
    ui_text="#E2ECE4",
    ui_text_muted="#94A89A",
    accent="#22C55E",
    wire_color="#22C55E",
    wire_junction="#22C55E",
    symbol_fill="transparent",
    symbol_pin="#22C55E",
    label_text="#FBBF24",
    selection_color="#34D399",
    origin_cross="#4ADE80",
    grid_style="dot_line",
    dock_title_bg="#141C16",
    hover_border="#2F4A36",
)


THEME_ORDER: tuple[ThemeMode, ...] = (
    ThemeMode.DARK,
    ThemeMode.LIGHT,
    ThemeMode.LTSPICE,
    ThemeMode.CATPPUCCIN,
    ThemeMode.GRUVBOX,
    ThemeMode.RETRO_CRT,
)

THEME_REGISTRY: dict[str, ThemePalette] = {
    ThemeMode.DARK.value: DARK_PALETTE,
    ThemeMode.LTSPICE.value: LTSPICE_PALETTE,
    ThemeMode.LIGHT.value: LIGHT_PALETTE,
    ThemeMode.CATPPUCCIN.value: CATPPUCCIN_PALETTE,
    ThemeMode.GRUVBOX.value: GRUVBOX_PALETTE,
    ThemeMode.RETRO_CRT.value: RETRO_CRT_PALETTE,
}


def resolve_theme_mode(mode: ThemeMode | str | None) -> ThemeMode:
    """Resolve a `ThemeMode`, canonical theme ID string, or display name cleanly."""
    if isinstance(mode, ThemeMode):
        return mode
    raw = str(mode or "").strip()
    if not raw:
        return ThemeMode.DARK
    lowered = raw.lower()
    if lowered in THEME_REGISTRY:
        return ThemeMode(lowered)
    aliases = {
        "ohmbench midnight": ThemeMode.DARK,
        "midnight": ThemeMode.DARK,
        "kicad paper light": ThemeMode.LIGHT,
        "classic light": ThemeMode.LIGHT,
        "old mode": ThemeMode.LTSPICE,
    }
    if lowered in aliases:
        return aliases[lowered]
    for key, pal in THEME_REGISTRY.items():
        if pal.display_name.lower() == lowered:
            return ThemeMode(key)
    raise ValueError(
        f"Unsupported theme {mode!r}; expected one of {', '.join(THEME_REGISTRY.keys())}."
    )


def get_theme_palette(mode: ThemeMode | str) -> ThemePalette:
    """Return the `ThemePalette` for any of the 6 supported theme IDs."""
    theme = resolve_theme_mode(mode)
    return THEME_REGISTRY[theme.value]


def next_theme_mode(current: ThemeMode | str) -> ThemeMode:
    """Return the next theme in `THEME_ORDER` after `current`."""
    cur = resolve_theme_mode(current)
    idx = THEME_ORDER.index(cur)
    return THEME_ORDER[(idx + 1) % len(THEME_ORDER)]


def load_saved_theme(
    default: ThemeMode = ThemeMode.DARK,
    *,
    qsettings: Any = None,
) -> ThemeMode:
    """Load persisted UI theme from `QSettings` (or injected settings store)."""
    if qsettings is None and os.environ.get("PYTEST_CURRENT_TEST"):
        return default
    try:
        store = qsettings
        if store is None:
            from PySide6.QtCore import QSettings

            store = QSettings("Ohmbench", "Ohmbench")
        raw = store.value("ui/theme", default.value)
        if not raw:
            return default
        return resolve_theme_mode(str(raw))
    except Exception:
        return default


def save_saved_theme(
    theme: ThemeMode | str,
    *,
    qsettings: Any = None,
) -> None:
    """Persist selected UI theme via `QSettings`."""
    if qsettings is None and os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        resolved = resolve_theme_mode(theme)
        store = qsettings
        if store is None:
            from PySide6.QtCore import QSettings

            store = QSettings("Ohmbench", "Ohmbench")
        store.setValue("ui/theme", resolved.value)
        store.sync()
    except Exception:
        pass


def load_saved_ui_prefs(*, qsettings: Any = None) -> dict[str, Any]:
    """Load persisted `show_grid` and `symbol_standard` UI preferences."""
    defaults: dict[str, Any] = {"show_grid": True, "symbol_standard": "IEC"}
    if qsettings is None and os.environ.get("PYTEST_CURRENT_TEST"):
        return defaults
    try:
        store = qsettings
        if store is None:
            from PySide6.QtCore import QSettings

            store = QSettings("Ohmbench", "Ohmbench")
        raw_grid = store.value("ui/show_grid", True)
        if isinstance(raw_grid, str):
            show_grid = raw_grid.strip().lower() not in ("0", "false", "no", "off")
        else:
            show_grid = bool(raw_grid)
        raw_sym = str(store.value("ui/symbol_standard", "IEC") or "IEC").strip().upper()
        sym = raw_sym if raw_sym in ("IEC", "IEEE") else "IEC"
        return {"show_grid": show_grid, "symbol_standard": sym}
    except Exception:
        return defaults


def save_saved_ui_prefs(
    *,
    show_grid: bool | None = None,
    symbol_standard: str | None = None,
    qsettings: Any = None,
) -> None:
    """Persist `show_grid` and `symbol_standard` preferences via `QSettings`."""
    if qsettings is None and os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        store = qsettings
        if store is None:
            from PySide6.QtCore import QSettings

            store = QSettings("Ohmbench", "Ohmbench")
        if show_grid is not None:
            store.setValue("ui/show_grid", bool(show_grid))
        if symbol_standard is not None:
            store.setValue("ui/symbol_standard", str(symbol_standard).upper())
        store.sync()
    except Exception:
        pass


def sync_native_window_title_bar(widget: Any, is_dark: bool) -> None:
    """Sync Windows DWM dark/light title bar & Qt ColorScheme safely (no-op offscreen)."""
    import sys

    if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen":
        return
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication

        hints = QGuiApplication.styleHints()
        if hasattr(hints, "setColorScheme"):
            hints.setColorScheme(
                Qt.ColorScheme.Dark if is_dark else Qt.ColorScheme.Light
            )
    except Exception:
        pass

    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import byref, c_int, sizeof

        if widget is None or not hasattr(widget, "winId"):
            return
        hwnd = int(widget.winId())
        if hwnd <= 0:
            return
        dwmapi = ctypes.WinDLL("dwmapi.dll", winmode=0x00000800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
        val = c_int(1 if is_dark else 0)
        # DWMWA_USE_IMMERSIVE_DARK_MODE (20 on Win11/20H1+, 19 on older Win10)
        for attr in (20, 19):
            dwmapi.DwmSetWindowAttribute(hwnd, attr, byref(val), sizeof(val))
    except Exception:
        pass


def build_stylesheet(palette: ThemePalette) -> str:
    """Build a 3-step tonal Qt Style Sheet (QSS) matching any of the 6 community themes."""
    if palette.is_dark:
        input_bg = palette.canvas_bg
        btn_bg = palette.ui_bg_card
        btn_hover = palette.ui_border
        tb_hover = palette.ui_bg_card
        checked_fg = "#0B0F14" if palette.accent in ("#38BDF8", "#FAB387", "#FABD2F", "#22C55E") else "#FFFFFF"
        menu_sel_fg = "#0B0F14" if palette.accent in ("#38BDF8", "#FAB387", "#FABD2F", "#22C55E") else "#FFFFFF"
        tree_sel_bg = palette.ui_border
    else:
        is_ltspice = palette.mode == ThemeMode.LTSPICE
        input_bg = palette.ui_bg_card if is_ltspice else "#FFFFFF"
        btn_bg = palette.ui_bg_card if is_ltspice else "#FFFFFF"
        btn_hover = "#D4DCF0" if is_ltspice else "#EEF2F7"
        tb_hover = "#D4DCF0" if is_ltspice else "#E8EFF8"
        checked_fg = "#FFFFFF"
        menu_sel_fg = "#FFFFFF"
        tree_sel_bg = "#CFD8EC" if is_ltspice else "#E0ECFF"

    qss_str = f"""
    QMainWindow, QDialog {{
        background-color: {palette.window_bg};
        color: {palette.ui_text};
        font-family: "Segoe UI", sans-serif;
        font-size: 9.5pt;
    }}
    QWidget {{
        background-color: {palette.window_bg};
        color: {palette.ui_text};
        font-family: "Segoe UI", sans-serif;
        font-size: 9.5pt;
    }}
    QLabel {{
        background-color: transparent;
    }}
    QToolTip {{
        background-color: {palette.ui_bg_card};
        color: {palette.ui_text};
        border: 1px solid {palette.hover_border};
        border-radius: 5px;
        padding: 4px 8px;
    }}
    QMenuBar {{
        background-color: {palette.window_bg};
        color: {palette.ui_text};
        border-bottom: 1px solid {palette.ui_border};
        padding: 2px 6px;
    }}
    QMenuBar::item {{
        padding: 4px 8px;
        border-radius: 4px;
        background: transparent;
    }}
    QMenuBar::item:selected {{
        background-color: {palette.selection_accent};
        color: {menu_sel_fg};
    }}
    QMenu {{
        background-color: {palette.ui_bg_panel};
        color: {palette.ui_text};
        border: 1px solid {palette.ui_border};
        border-radius: 6px;
        padding: 4px;
    }}
    QMenu::item {{
        padding: 5px 20px 5px 12px;
        border-radius: 4px;
    }}
    QMenu::item:selected {{
        background-color: {palette.selection_accent};
        color: {menu_sel_fg};
    }}
    QMenu::separator {{
        height: 1px;
        background-color: {palette.ui_border};
        margin: 4px 8px;
    }}
    QToolBar {{
        background-color: {palette.ui_bg_panel};
        border-bottom: 1px solid {palette.ui_border};
        spacing: 0px;
        padding: 2px 0px;
    }}
    QToolBar::separator {{
        background-color: {palette.ui_border};
        width: 1px;
        margin: 4px 0px;
    }}
    QToolBar QToolButton {{
        padding: 2px 1px;
        margin: 0px;
        font-size: 7pt;
    }}
    QToolButton {{
        background-color: transparent;
        color: {palette.ui_text};
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 4px 6px;
    }}
    QToolButton:hover {{
        background-color: {tb_hover};
        border: 1px solid {palette.hover_border};
    }}
    QToolButton:pressed {{
        background-color: {btn_hover};
    }}
    QToolButton:checked {{
        background-color: {palette.selection_accent};
        border: 1px solid {palette.selection_accent};
        color: {checked_fg};
    }}
    QToolButton:checked:hover {{
        background-color: {palette.ghost_tint};
        border: 1px solid {palette.selection_accent};
        color: {checked_fg};
    }}
    QFrame#SimTransportPill {{
        background-color: {palette.ui_bg_card};
        border: 1px solid {palette.ui_border};
        border-radius: 8px;
    }}
    QFrame#InspectorCard {{
        background-color: {palette.ui_bg_card};
        border: 1px solid {palette.ui_border};
        border-radius: 8px;
    }}
    QFrame#InspectorPropGrid, QFrame#InspectorCellKey, QFrame#InspectorCellVal {{
        background-color: {palette.ui_bg_card};
        border-color: {palette.ui_border};
        border-radius: 2px;
    }}
    QPushButton#InspectorHealthBtn {{
        background: transparent;
        border: none;
        padding: 1px 2px;
        text-align: right;
    }}
    QPushButton#InspectorHealthBtn:hover {{
        text-decoration: underline;
    }}
    QDockWidget {{
        titlebar-close-icon: url(none);
        font-weight: 600;
        color: {palette.ui_text};
    }}
    QDockWidget::title {{
        background-color: {palette.dock_title_bg};
        color: {palette.ui_text};
        padding: 7px 10px;
        border: 1px solid {palette.ui_border};
        font-weight: 600;
    }}
    QLineEdit, QTreeWidget, QListWidget, QTextEdit, QDoubleSpinBox, QSpinBox {{
        background-color: {input_bg};
        color: {palette.ui_text};
        border: 1px solid {palette.ui_border};
        border-radius: 6px;
        padding: 4px 6px;
    }}
    QLineEdit:hover, QDoubleSpinBox:hover, QSpinBox:hover {{
        border: 1px solid {palette.hover_border};
    }}
    QLineEdit:focus, QDoubleSpinBox:focus, QSpinBox:focus {{
        border: 1px solid {palette.accent};
    }}
    QComboBox {{
        background-color: {input_bg};
        color: {palette.ui_text};
        border: 1px solid {palette.ui_border};
        border-radius: 6px;
        padding: 3px 8px;
    }}
    QComboBox:hover {{
        border: 1px solid {palette.hover_border};
    }}
    QComboBox:focus {{
        border: 1px solid {palette.accent};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 18px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {palette.ui_bg_panel};
        color: {palette.ui_text};
        border: 1px solid {palette.ui_border};
        selection-background-color: {palette.selection_accent};
        selection-color: {menu_sel_fg};
    }}
    QGroupBox {{
        background-color: {palette.ui_bg_card};
        border: 1px solid {palette.ui_border};
        border-radius: 8px;
        margin-top: 10px;
        padding-top: 8px;
        font-weight: 600;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        padding: 0 6px;
        color: {palette.accent};
    }}
    QTabWidget::pane {{
        border: 1px solid {palette.ui_border};
        border-radius: 6px;
        background-color: {palette.ui_bg_panel};
    }}
    QTabBar::tab {{
        background-color: {palette.window_bg};
        color: {palette.ui_text_muted};
        border: 1px solid {palette.ui_border};
        padding: 5px 12px;
        border-top-left-radius: 6px;
        border-top-right-radius: 6px;
        margin-right: 2px;
    }}
    QTabBar::tab:selected {{
        background-color: {palette.ui_bg_card};
        color: {palette.ui_text};
        border-bottom-color: {palette.accent};
        font-weight: 600;
    }}
    QTableWidget, QHeaderView::section {{
        background-color: {palette.ui_bg_card};
        color: {palette.ui_text};
        gridline-color: {palette.ui_border};
        border: 1px solid {palette.ui_border};
    }}
    QHeaderView::section {{
        background-color: {palette.window_bg};
        padding: 4px 6px;
        font-weight: 600;
    }}
    QCheckBox {{
        spacing: 6px;
        background: transparent;
        color: {palette.ui_text};
    }}
    QTreeWidget::item {{
        min-height: 28px;
        padding: 2px 6px;
        border-radius: 4px;
    }}
    QTreeWidget::item:selected {{
        background-color: {tree_sel_bg};
        color: {palette.ui_text};
    }}
    QTreeWidget::item:hover {{
        background-color: {tb_hover};
    }}
    QPushButton {{
        background-color: {btn_bg};
        color: {palette.ui_text};
        border: 1px solid {palette.ui_border};
        border-radius: 6px;
        padding: 4px 10px;
    }}
    QPushButton:hover {{
        background-color: {btn_hover};
        border: 1px solid {palette.hover_border};
    }}
    QScrollBar:vertical {{
        background-color: {palette.ui_bg_panel};
        width: 8px;
        margin: 0px;
        border: none;
        border-radius: 4px;
    }}
    QScrollBar::handle:vertical {{
        background-color: {palette.ui_border};
        min-height: 24px;
        border-radius: 4px;
    }}
    QScrollBar::handle:vertical:hover {{
        background-color: {palette.accent};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: none;
    }}
    QStatusBar {{
        background-color: {palette.ui_bg_panel};
        color: {palette.ui_text};
        border-top: 1px solid {palette.ui_border};
    }}
    """
    return qss_str
