"""Interactive QGraphicsView with zoom, pan, wire routing preview, switch click, and quick edit."""

from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QKeyCombination, QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QContextMenuEvent,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QFont,
    QFontMetrics,
    QHelpEvent,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPen,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.settings import DEFAULT_SHORTCUTS, AppSettings
from circuitsim.app.themes import ThemeMode, get_theme_palette, resolve_theme_mode
from circuitsim.app.ui_icons import make_ui_icon
from circuitsim.canvas.component_item import ComponentItem
from circuitsim.canvas.probe_hud import ProbeHUDWidget
from circuitsim.canvas.scene import CircuitScene
from circuitsim.canvas.symbol_geometry import GRID_PITCH_PX, snap_to_grid
from circuitsim.canvas.wire_item import JunctionItem, WireItem
from circuitsim.components.mcu import MCUBlock
from circuitsim.components.function_generator import FunctionGenerator
from circuitsim.components.net_label import NetLabel
from circuitsim.components.oscilloscope import Oscilloscope
from circuitsim.components.potentiometer import Potentiometer
from circuitsim.components.power import Fuse
from circuitsim.components.push_button import PushButton
from circuitsim.components.rlc_meter import RLCMeter
from circuitsim.components.spdt_switch import SPDTSwitch
from circuitsim.components.switch import Switch
from circuitsim.dialogs.mcu_firmware_dialog import MCUFirmwareDialog
from circuitsim.dialogs.quick_edit_dialog import QuickValueDialog

MIME_COMPONENT_ID = "application/x-circuitsim-component-id"


class _QuickAddPillButton(QToolButton):
    """Quick-add pill button drawing label text and a crisp inline keycap badge."""

    def __init__(self, full_name: str, key_hint: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.full_name: str = full_name
        self.key_hint: str = key_hint
        self._compact: bool = False
        self._tp = get_theme_palette(ThemeMode.DARK)
        self._hovered: bool = False
        self.setText(full_name)
        self.setFixedHeight(26)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_compact(self, compact: bool) -> None:
        self._compact = bool(compact)
        self.setText(self.key_hint if self._compact else self.full_name)
        self.updateGeometry()
        self.update()

    def set_theme_palette(self, tp: object) -> None:
        self._tp = tp
        self.update()

    def sizeHint(self) -> QSize:
        fm = QFontMetrics(self.font())
        if self._compact:
            w = max(28, fm.horizontalAdvance(self.key_hint) + 16)
            return QSize(w, 26)
        lbl_w = fm.horizontalAdvance(self.full_name)
        key_w = max(16, fm.horizontalAdvance(self.key_hint) + 8)
        return QSize(lbl_w + key_w + 22, 26)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        _ = event
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tp = self._tp
        checked = self.isChecked()
        rect = QRectF(0.5, 0.5, max(1.0, self.width() - 1.0), max(1.0, self.height() - 1.0))

        if checked:
            bg_col = QColor(tp.selection_accent)
            bd_col = QColor(tp.selection_accent)
            fg_col = QColor("#0B0F14") if (
                tp.is_dark and tp.accent in ("#38BDF8", "#FAB387", "#FABD2F", "#22C55E")
            ) else QColor("#FFFFFF")
            key_bg = QColor(0, 0, 0, 48) if fg_col == QColor("#FFFFFF") else QColor(255, 255, 255, 70)
            key_bd = QColor(fg_col.red(), fg_col.green(), fg_col.blue(), 110)
        else:
            bg_col = QColor(tp.ui_bg_deep if self._hovered else tp.ui_bg_card)
            bd_col = QColor(tp.hover_border if self._hovered else tp.ui_border)
            fg_col = QColor(tp.ui_text)
            key_bg = QColor(tp.ui_bg_panel if tp.is_dark else tp.ui_bg_deep)
            key_bd = QColor(tp.ui_border)

        p.setPen(QPen(bd_col, 1.0))
        p.setBrush(QBrush(bg_col))
        p.drawRoundedRect(rect, 6.0, 6.0)

        lbl_font = QFont(self.font())
        lbl_font.setPointSizeF(8.5)
        lbl_font.setWeight(QFont.Weight.DemiBold)
        p.setFont(lbl_font)
        p.setPen(fg_col)

        if self._compact:
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.key_hint)
            p.end()
            return

        key_w = max(16.0, float(QFontMetrics(lbl_font).horizontalAdvance(self.key_hint) + 8))
        key_rect = QRectF(rect.right() - key_w - 6.0, rect.center().y() - 8.0, key_w, 16.0)
        text_rect = QRectF(rect.left() + 8.0, rect.top(), max(4.0, key_rect.left() - rect.left() - 12.0), rect.height())

        p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.full_name)

        p.setPen(QPen(key_bd, 1.0))
        p.setBrush(QBrush(key_bg))
        p.drawRoundedRect(key_rect, 4.0, 4.0)

        key_font = QFont(self.font())
        key_font.setPointSizeF(7.5)
        key_font.setWeight(QFont.Weight.Bold)
        p.setFont(key_font)
        p.setPen(fg_col if checked else QColor(tp.ui_text_muted))
        p.drawText(key_rect, Qt.AlignmentFlag.AlignCenter, self.key_hint)
        p.end()


class FloatingQuickPlaceStrip(QFrame):
    """Full-width docked `Quick add` bar anchored across the top edge of CircuitView viewport."""

    place_requested = Signal(str)
    search_requested = Signal()

    QUICK_ITEMS: tuple[tuple[str, str, str, str], ...] = (
        ("Resistor", "R", "resistor", "Place Resistor (R)"),
        ("Capacitor", "C", "capacitor", "Place Capacitor (C)"),
        ("Inductor", "L", "inductor", "Place Inductor (L)"),
        ("Diode", "D", "led", "Place Diode / LED (D)"),
        ("Voltage", "V", "dc_voltage", "Place DC Voltage Source (V)"),
        ("Current", "I", "dc_current", "Place DC Current Source (I)"),
        ("Ground", "G", "ground", "Place Ground (G)"),
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("FloatingQuickStrip")
        self._theme: ThemeMode = ThemeMode.DARK
        self._active_cid: str = ""
        self._buttons: dict[str, _QuickAddPillButton] = {}
        self._compact_mode: bool = False
        self.setFixedHeight(38)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 4)
        lay.setSpacing(6)

        self._lbl_title = QLabel("Quick add", self)
        self._lbl_title.setObjectName("QuickAddTitle")
        lay.addWidget(self._lbl_title)

        for full_name, short_txt, cid, tip in self.QUICK_ITEMS:
            btn = _QuickAddPillButton(full_name, short_txt, self)
            btn.setObjectName(f"quick_strip_{cid}")
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _chk=False, comp_id=cid: self.place_requested.emit(comp_id))
            lay.addWidget(btn)
            self._buttons[cid] = btn

        self._spacer = lay.addStretch(1)

        self._sep = QFrame(self)
        self._sep.setFrameShape(QFrame.Shape.VLine)
        self._sep.setFixedWidth(1)
        self._sep.setFixedHeight(18)
        lay.addWidget(self._sep)

        self.search_btn = QToolButton(self)
        self.search_btn.setObjectName("quick_strip_search")
        self.search_btn.setToolTip("Quick Place Search (Space)")
        self.search_btn.setFixedSize(28, 26)
        self.search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.search_btn.clicked.connect(self.search_requested.emit)
        lay.addWidget(self.search_btn)

        self.set_theme(ThemeMode.DARK)

    @property
    def buttons(self) -> dict[str, QToolButton]:
        return self._buttons  # type: ignore[return-value]

    def update_responsive_labels(self, available_width: int) -> None:
        compact = available_width < 660
        if compact == self._compact_mode:
            return
        self._compact_mode = compact
        for btn in self._buttons.values():
            btn.set_compact(compact)

    def resizeEvent(self, event: QResizeEvent) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self.update_responsive_labels(self.width())

    def set_active_component(self, component_id: str) -> None:
        """Highlight whichever quick-place button matches active placement mode."""
        self._active_cid = str(component_id or "")
        for cid, btn in self._buttons.items():
            blocked = btn.blockSignals(True)
            try:
                btn.setChecked(cid == self._active_cid)
            finally:
                btn.blockSignals(blocked)

    def set_theme(self, theme: ThemeMode | str) -> None:
        """Restyle quick-add bar, borders, and icons for `theme`."""
        resolved = resolve_theme_mode(theme)
        self._theme = resolved
        tp = get_theme_palette(resolved)
        self.setStyleSheet(
            f"""
            QFrame#FloatingQuickStrip {{
                background-color: {tp.ui_bg_panel};
                border: none;
                border-bottom: 1px solid {tp.ui_border};
                border-radius: 0px;
            }}
            QLabel#QuickAddTitle {{
                color: {tp.ui_text_muted};
                font-size: 8.5pt;
                font-weight: 600;
                padding-right: 4px;
                background: transparent;
            }}
            """
        )
        for btn in self._buttons.values():
            btn.set_theme_palette(tp)
        self._sep.setStyleSheet(f"background-color: {tp.ui_border}; border: none;")
        self.search_btn.setIcon(make_ui_icon("search", tp.ui_text, size=14, accent=tp.accent))
        self.search_btn.setIconSize(QSize(14, 14))


class EmptyCanvasOnboardingCard(QFrame):
    """Non-blocking centered onboarding card shown on an empty schematic canvas."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("EmptyCanvasOnboardingCard")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setMinimumWidth(290)
        self.setMaximumWidth(350)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(6)

        self.title_lbl = QLabel("Start your circuit", self)
        self.title_lbl.setObjectName("OnboardingTitle")
        lay.addWidget(self.title_lbl)

        self.steps_lbl = QLabel(
            "1. Pick a part from the left.\n"
            "2. Click the grid to place it.\n"
            "3. Join the pins with Wire, then press Run.",
            self,
        )
        self.steps_lbl.setObjectName("OnboardingBody")
        self.steps_lbl.setWordWrap(True)
        lay.addWidget(self.steps_lbl)

        self.adjustSize()
        self.set_theme(ThemeMode.DARK)

    def set_theme(self, theme: ThemeMode | str) -> None:
        resolved = resolve_theme_mode(theme)
        tp = get_theme_palette(resolved)
        c_bg = QColor(tp.ui_bg_card)
        rgba_bg = f"rgba({c_bg.red()}, {c_bg.green()}, {c_bg.blue()}, 238)"
        self.setStyleSheet(
            f"""
            QFrame#EmptyCanvasOnboardingCard {{
                background-color: {rgba_bg};
                border: 1px solid {tp.ui_border};
                border-radius: 10px;
            }}
            QLabel#OnboardingTitle {{
                color: {tp.ui_text};
                font-size: 11pt;
                font-weight: 700;
                background: transparent;
            }}
            QLabel#OnboardingBody {{
                color: {tp.ui_text_muted};
                font-size: 9pt;
                line-height: 1.4;
                background: transparent;
            }}
            """
        )


class _MinimapOverlay(QWidget):
    """Lightweight 160x110 px corner overview minimap displaying components, wires, and viewport."""

    def __init__(self, view: CircuitView) -> None:
        super().__init__(view)
        self._view = view
        self.setFixedSize(160, 110)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        _ = event
        if not self.isVisible():
            return
        painter: QPainter | None = None
        try:
            import shiboken6

            if not shiboken6.isValid(self) or not shiboken6.isValid(self._view):
                return
            scene = self._view.circuit_scene
            if scene is None or not shiboken6.isValid(scene):
                return
            items = list(scene.placed_items)

            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            w, h = self.width(), self.height()
            painter.fillRect(0, 0, w, h, QColor(18, 24, 31, 210))
            painter.setPen(QPen(QColor("#3E5063"), 1.2))
            painter.drawRect(0, 0, w - 1, h - 1)

            vp_scene = self._view.mapToScene(self._view.viewport().rect()).boundingRect()
            if not (
                math.isfinite(vp_scene.left())
                and math.isfinite(vp_scene.top())
                and math.isfinite(vp_scene.width())
                and math.isfinite(vp_scene.height())
            ):
                return
            bounds = vp_scene
            for it in items:
                bounds = bounds.united(it.scene_body_rect())
            pad = 60.0
            bounds = bounds.adjusted(-pad, -pad, pad, pad)
            bw = max(bounds.width(), 1.0)
            bh = max(bounds.height(), 1.0)
            scale = min((w - 12.0) / bw, (h - 12.0) / bh)
            if not math.isfinite(scale) or scale <= 0.0:
                return
            ox = 6.0 + (w - 12.0 - bw * scale) * 0.5 - bounds.left() * scale
            oy = 6.0 + (h - 12.0 - bh * scale) * 0.5 - bounds.top() * scale
            if not (math.isfinite(ox) and math.isfinite(oy)):
                return

            def to_mini(x: float, y: float) -> QPointF:
                return QPointF(x * scale + ox, y * scale + oy)

            painter.setPen(QPen(QColor("#58A6FF"), 1.0))
            for wire in scene.wire_graph.wires:
                pts = wire.points
                for a, b in zip(pts, pts[1:]):
                    painter.drawLine(to_mini(a[0], a[1]), to_mini(b[0], b[1]))

            painter.setPen(QPen(QColor("#E6EDF3"), 1.0))
            for it in items:
                r = it.scene_body_rect()
                tl = to_mini(r.left(), r.top())
                br = to_mini(r.right(), r.bottom())
                painter.fillRect(QRectF(tl, br), QColor("#2D3748"))
                painter.drawRect(QRectF(tl, br))

            vtl = to_mini(vp_scene.left(), vp_scene.top())
            vbr = to_mini(vp_scene.right(), vp_scene.bottom())
            painter.setPen(QPen(QColor("#FBBF24"), 1.3))
            painter.drawRect(QRectF(vtl, vbr))
        except Exception:
            return
        finally:
            if painter is not None and painter.isActive():
                painter.end()


class CircuitView(QGraphicsView):
    """Schematic viewport supporting zoom, pan, wiring, switch click, and double-click value editing."""

    cursor_grid_moved = Signal(float, float, int, int)  # (x_px, y_px, gx, gy)
    zoom_changed = Signal(float)  # Zoom factor (1.0 = 100%)
    wire_mode_changed = Signal(bool)  # Synced with toolbar Wire button
    placement_mode_changed = Signal(str)  # Active placement component_id or ""
    probe_mode_changed = Signal(bool)  # Synced with toolbar Probe toggle
    examples_gallery_requested = Signal()  # Emitted when user clicks Open an Example link

    MIN_ZOOM: float = 0.15
    MAX_ZOOM: float = 4.0
    ZOOM_STEP: float = 1.15
    _PLACEMENT_HOTKEYS: dict[Qt.Key, str] = {
        Qt.Key.Key_R: "resistor",
        Qt.Key.Key_C: "capacitor",
        Qt.Key.Key_L: "inductor",
        Qt.Key.Key_D: "led",
        Qt.Key.Key_V: "dc_voltage",
        Qt.Key.Key_I: "dc_current",
        Qt.Key.Key_G: "ground",
    }
    _PLACEMENT_ACTION_MAP: dict[str, str] = {
        "place_resistor": "resistor",
        "place_capacitor": "capacitor",
        "place_inductor": "inductor",
        "place_diode": "led",
        "place_dc_voltage": "dc_voltage",
        "place_dc_current": "dc_current",
        "place_ground": "ground",
        "place_voltmeter": "voltmeter",
        "place_ammeter": "ammeter",
    }

    def __init__(
        self, circuit_scene: CircuitScene, settings: AppSettings | None = None
    ) -> None:
        super().__init__(circuit_scene)
        self.circuit_scene: CircuitScene = circuit_scene
        self._settings: AppSettings | None = settings
        self._zoom_factor: float = 1.0
        self._is_panning: bool = False
        self._space_held: bool = False
        self._pan_start: QPoint = QPoint()
        self._last_scene_pos: QPointF = QPointF(0.0, 0.0)
        self._wire_drag_active: bool = False
        self._wire_mode_enabled: bool = False
        self._placing_component_type: str | None = None
        self._placing_rotation_deg: int = 0
        self._suppress_next_context_menu: bool = False
        self._pressed_switch_item: ComponentItem | None = None
        self._pressed_switch_pos: QPointF = QPointF()
        self._pressed_fuse_item: ComponentItem | None = None
        self._pressed_fuse_pos: QPointF = QPointF()
        self.quick_place_dialog: object | None = None

        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setViewportUpdateMode(
            QGraphicsView.ViewportUpdateMode.SmartViewportUpdate
        )
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setTransformationAnchor(
            QGraphicsView.ViewportAnchor.AnchorViewCenter
        )
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.centerOn(0.0, 0.0)
        self._minimap: _MinimapOverlay = _MinimapOverlay(self)
        self._minimap_enabled: bool = False
        self._minimap.hide()

        from circuitsim.app.pip_tray import FloatingInstrumentTray, _DropZoneBanner

        self.pip_tray: FloatingInstrumentTray = FloatingInstrumentTray(self)
        self._pip_drop_banner: _DropZoneBanner = _DropZoneBanner(self)
        self._pip_drop_banner.hide()
        self.live_probe_hud_enabled: bool = False
        self.probe_hud: ProbeHUDWidget = ProbeHUDWidget(self.viewport())
        self.quick_strip: FloatingQuickPlaceStrip = FloatingQuickPlaceStrip(self.viewport())
        self._quick_strip_enabled: bool = True
        self.quick_strip.place_requested.connect(self.start_component_placement)
        self.quick_strip.search_requested.connect(lambda: self.open_quick_place_dialog())
        self.placement_mode_changed.connect(self.quick_strip.set_active_component)
        self.onboarding_card: EmptyCanvasOnboardingCard = EmptyCanvasOnboardingCard(self.viewport())
        self.onboarding_example_btn: QPushButton = QPushButton("Open an Example...", self.viewport())
        self.onboarding_example_btn.setObjectName("OnboardingExampleLink")
        self.onboarding_example_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.onboarding_example_btn.clicked.connect(self.examples_gallery_requested.emit)
        self.circuit_scene.component_placed.connect(lambda _item: self.update_onboarding_visibility())
        self.circuit_scene.circuit_modified.connect(self.update_onboarding_visibility)
        self.circuit_scene.undo_stack.indexChanged.connect(lambda _idx: self.update_onboarding_visibility())
        self.update_onboarding_visibility()
        self._reposition_minimap()

    @property
    def quick_place_strip(self) -> FloatingQuickPlaceStrip:
        """Compatibility alias for `quick_strip`."""
        return self.quick_strip

    def set_quick_strip_visible(self, visible: bool) -> None:
        """Show or hide the top docked `Quick add` bar."""
        self._quick_strip_enabled = bool(visible)
        self.quick_strip.setVisible(self._quick_strip_enabled)
        self._reposition_minimap()

    def update_onboarding_visibility(self) -> None:
        """Show onboarding card strictly when the canvas has zero components outside chip edit mode."""
        if not hasattr(self, "onboarding_card"):
            return
        in_chip_edit = bool(getattr(self.circuit_scene, "chip_edit_active", False))
        is_empty = len(self.circuit_scene.placed_items) == 0 and len(self.circuit_scene.note_items) == 0
        vis = bool(is_empty and not in_chip_edit)
        self.onboarding_card.setVisible(vis)
        if hasattr(self, "onboarding_example_btn"):
            self.onboarding_example_btn.setVisible(vis)
        self._reposition_minimap()

    def set_theme(self, theme: ThemeMode | str) -> None:
        """Propagate active theme styling to viewport overlays."""
        if hasattr(self, "quick_strip"):
            self.quick_strip.set_theme(theme)
        if hasattr(self, "onboarding_card"):
            self.onboarding_card.set_theme(theme)
        if hasattr(self, "onboarding_example_btn"):
            tp = get_theme_palette(resolve_theme_mode(theme))
            self.onboarding_example_btn.setStyleSheet(
                f"QPushButton#OnboardingExampleLink {{ "
                f"background-color: {tp.ui_bg_card}; color: {tp.accent}; "
                f"border: 1px solid {tp.ui_border}; border-radius: 7px; "
                f"padding: 5px 14px; font-weight: 600; font-size: 9pt; }}"
                f"QPushButton#OnboardingExampleLink:hover {{ border: 1px solid {tp.accent}; }}"
            )

    def set_live_probe_hud_enabled(self, enabled: bool) -> None:
        """Enable or disable sticky Live Hover-Probe HUD overlay mode."""
        flag = bool(enabled)
        if self.live_probe_hud_enabled != flag:
            self.live_probe_hud_enabled = flag
            if not self.live_probe_hud_enabled:
                self.probe_hud.hide()
                self.circuit_scene.clear_differential_probe()
            self.probe_mode_changed.emit(self.live_probe_hud_enabled)
        elif not self.live_probe_hud_enabled:
            self.probe_hud.hide()
            self.circuit_scene.clear_differential_probe()

    def set_minimap_visible(self, visible: bool) -> None:
        """Toggle the 160x110 px corner schematic overview minimap."""
        self._minimap_enabled = bool(visible)
        self._minimap.setVisible(self._minimap_enabled)
        self._reposition_minimap()
        if visible:
            self._minimap.update()

    def is_minimap_visible(self) -> bool:
        return bool(self._minimap_enabled)

    def _reposition_minimap(self) -> None:
        vp = self.viewport().rect()
        top_offset = 0
        if hasattr(self, "quick_strip"):
            if self.quick_strip.parent() is self.viewport():
                self.quick_strip.update_responsive_labels(vp.width())
                self.quick_strip.setFixedWidth(max(120, vp.width()))
                self.quick_strip.move(0, 0)
                if self.quick_strip.isVisible():
                    top_offset = self.quick_strip.height()
            else:
                self.quick_strip.update_responsive_labels(self.quick_strip.width() or vp.width())
        if hasattr(self, "onboarding_card"):
            self.onboarding_card.adjustSize()
            cx = max(8, (vp.width() - self.onboarding_card.width()) // 2)
            cy = max(top_offset + 12, top_offset + (vp.height() - top_offset - self.onboarding_card.height()) // 2)
            self.onboarding_card.move(cx, cy)
            if hasattr(self, "onboarding_example_btn"):
                self.onboarding_example_btn.adjustSize()
                bx = max(8, (vp.width() - self.onboarding_example_btn.width()) // 2)
                by = min(vp.height() - self.onboarding_example_btn.height() - 10, cy + self.onboarding_card.height() + 10)
                self.onboarding_example_btn.move(bx, by)
        vp_geo = self.viewport().geometry()
        self._minimap.move(
            vp_geo.left() + max(8, vp.width() - self._minimap.width() - 10),
            vp_geo.top() + max(top_offset + 8, vp.height() - self._minimap.height() - 10),
        )
        if hasattr(self, "pip_tray"):
            self.pip_tray.reposition()
        if hasattr(self, "_pip_drop_banner"):
            bx = vp_geo.left() + max(8, (vp.width() - self._pip_drop_banner.width()) // 2)
            by = vp_geo.top() + max(8, vp.height() - self._pip_drop_banner.height() - 14)
            self._pip_drop_banner.move(bx, by)

    def pip_bottom_drop_zone_viewport_rect(self) -> QRect:
        """Bottom viewport strip (~76 px tall) where dragged instruments snap into PiP."""
        vp = self.viewport().rect()
        zone_h = min(76, max(1, vp.height()))
        return QRect(0, max(0, vp.height() - zone_h), vp.width(), zone_h)

    def is_global_pos_in_pip_drop_zone(self, global_pos: QPoint) -> bool:
        """Return True when `global_pos` lies within the bottom viewport PiP drop zone."""
        if not self.viewport().isVisible():
            return False
        local = self.viewport().mapFromGlobal(global_pos)
        return self.pip_bottom_drop_zone_viewport_rect().contains(local)

    def set_pip_drop_zone_active(self, visible: bool, highlighted: bool = False) -> None:
        """Show/highlight or hide the floating PiP drop-zone banner."""
        self._reposition_minimap()
        self._pip_drop_banner.set_highlighted(highlighted)
        self._pip_drop_banner.setVisible(bool(visible))
        if visible:
            self._pip_drop_banner.raise_()

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._reposition_minimap()

    @property
    def zoom_factor(self) -> float:
        return self._zoom_factor

    @property
    def wire_mode_enabled(self) -> bool:
        return self._wire_mode_enabled

    @property
    def placing_component_type(self) -> str | None:
        return self._placing_component_type

    def start_component_placement(self, component_id: str) -> None:
        """Activate LTspice-style click-to-place ghost mode for `component_id`."""
        if self._wire_mode_enabled:
            self.set_wire_mode(False)
        self._placing_component_type = component_id
        self._placing_rotation_deg = 0
        self.circuit_scene.show_ghost_preview(
            component_id,
            self._last_scene_pos,
            rotation_deg=self._placing_rotation_deg,
        )
        self._update_cursor_for_scene_pos(self._last_scene_pos)
        self.placement_mode_changed.emit(component_id)

    def cancel_component_placement(self) -> None:
        """Leave active component placement mode and return to normal pointer."""
        if self._placing_component_type is None:
            return
        self._placing_component_type = None
        self._placing_rotation_deg = 0
        self.circuit_scene.hide_ghost_preview()
        self._update_cursor_for_scene_pos(self._last_scene_pos)
        self.placement_mode_changed.emit("")

    def rotate_placement_preview(self) -> bool:
        """Rotate active placement ghost 90 deg CW if placing a part; return True if handled."""
        if self._placing_component_type is None:
            return False
        self._placing_rotation_deg = (self._placing_rotation_deg + 90) % 360
        self.circuit_scene.show_ghost_preview(
            self._placing_component_type,
            self._last_scene_pos,
            rotation_deg=self._placing_rotation_deg,
        )
        return True

    def set_wire_mode(self, enabled: bool) -> None:
        """Toggle dedicated Wire Drawing mode."""
        new_val = bool(enabled)
        if new_val and self._placing_component_type is not None:
            self.cancel_component_placement()
        if new_val != self._wire_mode_enabled:
            self._wire_mode_enabled = new_val
            if (
                self.live_probe_hud_enabled
                and not self._wire_mode_enabled
                and self._placing_component_type is None
            ):
                if event.modifiers() & Qt.KeyboardModifier.AltModifier:
                    ref = self.circuit_scene.set_differential_probe_ref(scene_pt)
                    if ref is not None:
                        self.circuit_scene.status_notice.emit(
                            f"Diff Probe Ref set to {ref[0]} — hover any node to read ΔV"
                        )
                    else:
                        self.circuit_scene.clear_differential_probe()
                    event.accept()
                    return
                conn = self.circuit_scene.extract_connectivity_result()
                resolved_node = self.circuit_scene._resolve_probe_node_at(scene_pt, conn)
                if resolved_node is not None:
                    nid, rpt = resolved_node
                    self.circuit_scene.pin_probe_badge(
                        "node", nid, QPointF(float(rpt[0]), float(rpt[1])), title=nid
                    )
                    event.accept()
                    return
                comp_hit = self.circuit_scene.itemAt(scene_pt, self.transform())
                while (
                    comp_hit is not None
                    and not isinstance(comp_hit, ComponentItem)
                    and comp_hit.parentItem() is not None
                ):
                    comp_hit = comp_hit.parentItem()
                if isinstance(comp_hit, ComponentItem):
                    self.circuit_scene.pin_probe_badge(
                        "component",
                        comp_hit.component.name,
                        comp_hit.pos(),
                        title=comp_hit.component.name,
                    )
                    event.accept()
                    return

            if not self._wire_mode_enabled:
                self._wire_drag_active = False
                self.circuit_scene.cancel_wire_preview()
            self._update_cursor_for_scene_pos(self._last_scene_pos)
            self.wire_mode_changed.emit(self._wire_mode_enabled)

    def reset_zoom(self) -> None:
        """Reset viewport zoom to 100% and center on `(0, 0)`."""
        self.resetTransform()
        self._zoom_factor = 1.0
        self.zoom_changed.emit(self._zoom_factor)

    def zoom_to_fit(self, margin_px: float = 40.0) -> None:
        """Fit all components and wires into the viewport with a margin; reset to 100% if empty."""
        items = self.circuit_scene.placed_items
        if not items:
            self.reset_zoom()
            self.centerOn(0.0, 0.0)
            return

        rect = items[0].sceneBoundingRect()
        for it in items[1:]:
            rect = rect.united(it.sceneBoundingRect())
        for w in self.circuit_scene.placed_wires:
            if len(w.points) >= 2:
                rect = rect.united(w.sceneBoundingRect())
        for jitem in self.circuit_scene.junction_items:
            rect = rect.united(jitem.sceneBoundingRect())

        rect = rect.adjusted(-margin_px, -margin_px, margin_px, margin_px)
        vp_size = self.viewport().size()
        if vp_size.width() <= 10 or vp_size.height() <= 10:
            return

        scale_x = vp_size.width() / max(rect.width(), 1.0)
        scale_y = vp_size.height() / max(rect.height(), 1.0)
        target_zoom = min(scale_x, scale_y)
        target_zoom = min(max(target_zoom, self.MIN_ZOOM), self.MAX_ZOOM)

        self.resetTransform()
        self.scale(target_zoom, target_zoom)
        self._zoom_factor = target_zoom
        self.centerOn(rect.center())
        self.zoom_changed.emit(self._zoom_factor)

    def view_center(self) -> tuple[float, float]:
        """Return the scene point shown in the middle of the viewport (saved as 'pan')."""
        c = self.mapToScene(self.viewport().rect().center())
        return (c.x(), c.y())

    def set_view_state(self, zoom: float, center: tuple[float, float]) -> None:
        """Restore a saved zoom level (clamped to the allowed range) and view centre."""
        zoom = min(max(float(zoom), self.MIN_ZOOM), self.MAX_ZOOM)
        self.resetTransform()
        self.scale(zoom, zoom)
        self._zoom_factor = zoom
        self.centerOn(float(center[0]), float(center[1]))
        self.zoom_changed.emit(self._zoom_factor)

    def zoom_in(self) -> None:
        self._apply_zoom(self.ZOOM_STEP)

    def zoom_out(self) -> None:
        self._apply_zoom(1.0 / self.ZOOM_STEP)

    def _ensure_scene_rect_covers(self, center_scene: QPointF, zoom: float) -> None:
        """Ensure `sceneRect` is large enough around `center_scene` so scrollbars do not clamp."""
        cx = float(center_scene.x())
        cy = float(center_scene.y())
        if not (math.isfinite(cx) and math.isfinite(cy) and math.isfinite(zoom)):
            return
        vp_size = self.viewport().size()
        half_w = min(25000.0, max(2000.0, (vp_size.width() / max(zoom, 0.05)) * 1.5))
        half_h = min(25000.0, max(2000.0, (vp_size.height() / max(zoom, 0.05)) * 1.5))
        needed = QRectF(cx - half_w, cy - half_h, 2.0 * half_w, 2.0 * half_h)
        max_bounds = QRectF(-50000.0, -50000.0, 100000.0, 100000.0)
        cur = self.circuit_scene.sceneRect()
        if not cur.contains(needed):
            united = cur.united(needed).intersected(max_bounds)
            if united.isValid() and united.width() > 0.0 and united.height() > 0.0:
                self.circuit_scene.setSceneRect(united)

    def _apply_zoom(self, factor: float) -> None:
        new_zoom = min(max(self._zoom_factor * factor, self.MIN_ZOOM), self.MAX_ZOOM)
        actual_factor = new_zoom / max(self._zoom_factor, 1e-12)
        if abs(actual_factor - 1.0) < 1e-9:
            return
        vp_rect = self.viewport().rect()
        center_scene = self.mapToScene(
            QPoint(vp_rect.width() // 2, vp_rect.height() // 2)
        )
        self._ensure_scene_rect_covers(center_scene, new_zoom)
        old_anchor = self.transformationAnchor()
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        try:
            self._zoom_factor = new_zoom
            self.scale(actual_factor, actual_factor)
            self.centerOn(center_scene)
        finally:
            self.setTransformationAnchor(old_anchor)
        self.zoom_changed.emit(self._zoom_factor)

    def _item_at_is_component_or_junction(self, scene_pt: QPointF) -> bool:
        curr = self.circuit_scene.itemAt(scene_pt, self.transform())
        while curr is not None:
            if isinstance(curr, (ComponentItem, JunctionItem)):
                return True
            curr = curr.parentItem()
        return False

    def _update_cursor_for_scene_pos(self, scene_pt: QPointF) -> None:
        if self._is_panning:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if self._space_held:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            return
        if self.circuit_scene.is_dragging_junction:
            self.setCursor(Qt.CursorShape.SizeAllCursor)
            return
        if self.circuit_scene.is_dragging_wire_endpoint:
            self.setCursor(Qt.CursorShape.CrossCursor)
            return
        if self.circuit_scene.is_dragging_wire_segment:
            orient = self.circuit_scene.active_wire_segment_orientation
            self.setCursor(
                Qt.CursorShape.SizeVerCursor
                if orient == "H"
                else Qt.CursorShape.SizeHorCursor
            )
            return
        if self._placing_component_type is not None:
            self.setCursor(Qt.CursorShape.CrossCursor)
            return
        hovered_pt = self.circuit_scene.update_hover_highlight(scene_pt)
        if (
            self._wire_mode_enabled
            or self.circuit_scene.is_drawing_wire
            or hovered_pt is not None
            or self.circuit_scene.hovered_wire_end_pt is not None
        ):
            self.setCursor(Qt.CursorShape.CrossCursor)
            return
        if not self._item_at_is_component_or_junction(scene_pt):
            seg_hit = self.circuit_scene.find_wire_segment_near(scene_pt)
            if seg_hit is not None:
                self.setCursor(
                    Qt.CursorShape.SizeVerCursor
                    if seg_hit[2] == "H"
                    else Qt.CursorShape.SizeHorCursor
                )
                return
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def open_mcu_firmware_dialog(self, item: ComponentItem) -> bool:
        """Open the interactive `MCUFirmwareDialog` for an `MCUBlock` item."""
        if not isinstance(item.component, MCUBlock):
            return False
        dlg = MCUFirmwareDialog(item, scene=self.circuit_scene, parent=self.window())
        dlg.exec()
        return True

    def open_oscilloscope_dialog(self, item: ComponentItem) -> bool:
        """Open the live DSO-1062D Benchtop Oscilloscope dialog for an `Oscilloscope` item."""
        if not isinstance(item.component, Oscilloscope):
            return False
        self.circuit_scene.oscilloscope_open_requested.emit(item)
        win = self.window()
        if win is None or not hasattr(win, "open_dso_dialog_for_item"):
            from circuitsim.app.dso_panel import DSOOscilloscopeDialog

            dlg = DSOOscilloscopeDialog(
                item,
                circuit_provider=lambda: self.circuit_scene.extract_connectivity_result().circuit,
                nets_provider=lambda: self.circuit_scene.extract_connectivity_result().component_nodes.get(
                    item.component.name, {}
                ),
                parent=win,
            )
            dlg.capture_from_scene()
            dlg.show()
            holder = getattr(self, "_standalone_dso_dialogs", None)
            if holder is None:
                holder = []
                setattr(self, "_standalone_dso_dialogs", holder)
            holder.append(dlg)
        return True

    def save_component_to_custom_parts(self, item: ComponentItem):
        """Prompt to save `item`'s component into the persistent `My Custom Parts` library."""
        win = self.window()
        if win is not None and hasattr(win, "save_component_to_custom_parts"):
            return win.save_component_to_custom_parts(item)
        user_lib = getattr(self.circuit_scene, "user_library", None)
        if user_lib is None:
            return None
        from circuitsim.dialogs.custom_parts_dialog import SaveCustomPartDialog

        dlg = SaveCustomPartDialog(item.component, user_lib, parent=win)
        if dlg.exec():
            return dlg.saved_entry
        return None

    def open_function_generator_dialog(self, item: ComponentItem) -> bool:
        """Open the modeless Benchtop Function Generator dialog for a `FunctionGenerator` item."""
        if not isinstance(item.component, FunctionGenerator):
            return False
        self.circuit_scene.funcgen_open_requested.emit(item)
        win = self.window()
        if win is None or not hasattr(win, "open_funcgen_dialog_for_item"):
            from circuitsim.app.funcgen_panel import FunctionGeneratorDialog

            dlg = FunctionGeneratorDialog(
                item,
                parameter_changed_callback=lambda cname, pmap: (
                    self.circuit_scene.circuit_modified.emit(),
                    self.circuit_scene.component_parameters_edited.emit(cname, pmap),
                ),
                parent=win,
            )
            dlg.show()
            holder = getattr(self, "_standalone_funcgen_dialogs", None)
            if holder is None:
                holder = []
                setattr(self, "_standalone_funcgen_dialogs", holder)
            holder.append(dlg)
        return True

    def open_rlc_meter_dialog(self, item: ComponentItem) -> bool:
        """Open the modeless Benchtop RLC / LCR Meter dialog for an `RLCMeter` item."""
        if not isinstance(item.component, RLCMeter):
            return False
        self.circuit_scene.rlc_open_requested.emit(item)
        win = self.window()
        if win is None or not hasattr(win, "open_rlc_dialog_for_item"):
            from circuitsim.app.rlc_panel import RLCMeterDialog

            dlg = RLCMeterDialog(
                item,
                circuit_provider=lambda: self.circuit_scene.extract_connectivity_result().circuit,
                parameter_changed_callback=lambda cname, pmap: (
                    self.circuit_scene.circuit_modified.emit(),
                    self.circuit_scene.component_parameters_edited.emit(cname, pmap),
                ),
                parent=win,
            )
            dlg.show()
            holder = getattr(self, "_standalone_rlc_dialogs", None)
            if holder is None:
                holder = []
                setattr(self, "_standalone_rlc_dialogs", holder)
            holder.append(dlg)
        return True

    def open_quick_edit_for_item(self, item: ComponentItem) -> bool:
        """Open the double-click `QuickValueDialog` (or `MCUFirmwareDialog` / DSO / FG / RLC panel) and apply changes live."""
        comp = item.component
        if isinstance(comp, MCUBlock):
            return self.open_mcu_firmware_dialog(item)
        if isinstance(comp, Oscilloscope):
            return self.open_oscilloscope_dialog(item)
        if isinstance(comp, FunctionGenerator):
            return self.open_function_generator_dialog(item)
        if isinstance(comp, RLCMeter):
            return self.open_rlc_meter_dialog(item)
        if comp.component_type == "custom_chip":
            return self._open_chip_editor_for_item(item)
        if not comp.get_editable_parameters() and not isinstance(comp, (Switch, NetLabel)):
            return False

        def _on_apply(parsed_map: dict[str, float], show_val: bool) -> None:
            self.circuit_scene.edit_component_parameters(
                item, parsed_map, show_value=show_val
            )

        win = self.window()
        part_db = getattr(win, "part_database", None) or getattr(
            self.circuit_scene, "part_database", None
        )
        dlg = QuickValueDialog(
            comp,
            on_apply=_on_apply,
            scene=self.circuit_scene,
            part_database=part_db,
            parent=win,
        )
        dlg.exec()
        if isinstance(comp, Switch):
            item.animate_switch_state(comp.closed)
            self.circuit_scene.switch_toggled_by_user.emit(
                comp.name, comp.closed
            )
        elif isinstance(comp, PushButton):
            item.update()
            self.circuit_scene.switch_toggled_by_user.emit(comp.name, comp.is_closed)
        elif isinstance(comp, SPDTSwitch):
            item.update()
            self.circuit_scene.switch_toggled_by_user.emit(comp.name, comp.position == "A")
        return True

    def adjust_selected_potentiometer_wiper(self, delta: float) -> bool:
        """Adjust `alpha` on selected `Potentiometer` item(s) live in `[0.001, 0.999]`."""
        pot_items = [
            it
            for it in self.circuit_scene.selectedItems()
            if isinstance(it, ComponentItem) and isinstance(it.component, Potentiometer)
        ]
        if not pot_items:
            return False
        notices: list[str] = []
        for item in pot_items:
            pot = item.component
            assert isinstance(pot, Potentiometer)
            new_alpha = max(0.001, min(0.999, round(float(pot.alpha) + float(delta), 4)))
            if abs(new_alpha - float(pot.alpha)) > 1e-6:
                self.circuit_scene.edit_component_parameters(item, {"alpha": new_alpha})
            notices.append(f"{pot.name} wiper: {new_alpha * 100.0:.0f}%")
        if notices:
            self.circuit_scene.status_notice.emit(" | ".join(notices))
        return True

    def open_package_selection_dialog(self) -> bool:
        """Delegate to `MainWindow.package_selection_as_custom_chip()` or run directly."""
        win = self.window()
        if win is not None and hasattr(win, "package_selection_as_custom_chip"):
            return bool(win.package_selection_as_custom_chip())
        from PySide6.QtWidgets import QDialog, QMessageBox
        from circuitsim.dialogs.custom_chip_dialog import PackageSelectionAsChipDialog
        from circuitsim.engine.subcircuit_extractor import (
            extract_subcircuit_from_selection,
        )

        sel_names = [
            it.component.name
            for it in self.circuit_scene.selectedItems()
            if isinstance(it, ComponentItem)
        ]
        doc = self.circuit_scene.to_document_v2()
        try:
            preview_plan = extract_subcircuit_from_selection(
                doc, sel_names, "CustomSubcircuit"
            )
        except ValueError as exc:
            QMessageBox.warning(win or self, "Cannot Package Selection", str(exc))
            return False
        dlg = PackageSelectionAsChipDialog(preview_plan, parent=win or self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        final_plan = extract_subcircuit_from_selection(
            doc,
            sel_names,
            dlg.chip_name(),
            package_style=dlg.package_style(),
            pin_name_overrides=dlg.pin_name_overrides(),
            description=dlg.description_text(),
        )
        self.circuit_scene.package_selection_as_custom_chip(final_plan)
        return True

    def _open_chip_editor_for_item(self, item: ComponentItem) -> bool:
        """Open In-Place Chip Edit Mode or SPICE `.SUBCKT` Editor (if hosted in `MainWindow`)."""
        from circuitsim.components.custom_chip import CustomChip

        if not isinstance(item.component, CustomChip):
            return False
        win = self.window()
        defn = item.component.definition
        if (
            getattr(defn, "backend", "ohmbench") == "spice_subckt"
            and win is not None
            and hasattr(win, "open_import_spice_subckt_dialog")
        ):
            win.open_import_spice_subckt_dialog(initial_definition=defn)
            return True
        if win is not None and hasattr(win, "enter_chip_edit_mode"):
            win.enter_chip_edit_mode(defn)
            return True
        return False

    def _save_embedded_chip_to_library(self, item: ComponentItem) -> bool:
        """Save an embedded `.circ` `CustomChip` definition to user `CustomChipLibrary`."""
        from circuitsim.components.custom_chip import CustomChip
        from circuitsim.io.chip_library import CustomChipLibrary, get_default_chip_library

        if not isinstance(item.component, CustomChip):
            return False
        win = self.window()
        raw_lib = getattr(win, "chip_library", None) or getattr(
            self.circuit_scene, "chip_library", None
        )
        lib = raw_lib if isinstance(raw_lib, CustomChipLibrary) else get_default_chip_library()
        lib.save_user_chip(item.component.definition)
        if win is not None and hasattr(win, "palette_widget"):
            pal_w = getattr(win, "palette_widget", None)
            if pal_w is not None and hasattr(pal_w, "refresh_custom_chips"):
                pal_w.refresh_custom_chips()
        self.circuit_scene.status_notice.emit(
            f"Saved '{item.component.definition.name}' to My Custom Chips library."
        )
        return True

    def open_part_picker_for_item(self, item: ComponentItem) -> bool:
        """Open `PickPartDialog` locked to `item.component.component_type` and apply undoably."""
        from circuitsim.components.part_database import (
            PartDatabase,
            get_default_part_database,
        )
        from circuitsim.dialogs.part_picker_dialog import PickPartDialog

        win = self.window()
        raw_db = getattr(win, "part_database", None) or getattr(
            self.circuit_scene, "part_database", None
        )
        db = raw_db if isinstance(raw_db, PartDatabase) else get_default_part_database()
        ctype = item.component.component_type
        if ctype not in db.supported_component_types():
            return False

        dlg = PickPartDialog(
            part_database=db,
            initial_component_type=ctype,
            lock_component_type=True,
            parent=win,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        rec = dlg.selected_part()
        if rec is None:
            return False
        updates: dict[str, object] = dict(rec.parameters)
        if rec.extra_attrs:
            for k, v in rec.extra_attrs.items():
                if hasattr(item.component, k):
                    updates[k] = v
        updates["ratings"] = dict(rec.ratings)
        updates["model_name"] = str(rec.extra_attrs.get("model_name", rec.part_number))
        return self.circuit_scene.edit_component_parameters(item, updates)

    def open_quick_place_dialog(
        self,
        *,
        initial_query: str = "",
        auto_accept: bool = False,
    ) -> ComponentItem | None:
        """Open the non-blocking `Space` Quick-Place popup and place chosen part near cursor."""
        from circuitsim.dialogs.quick_place_dialog import QuickPlaceDialog

        win = self.window()
        user_lib = getattr(win, "user_library", None) or getattr(
            self.circuit_scene, "user_library", None
        )
        part_db = getattr(win, "part_database", None) or getattr(
            self.circuit_scene, "part_database", None
        )
        chip_lib = getattr(win, "chip_library", None) or getattr(
            self.circuit_scene, "chip_library", None
        )
        in_chip_edit = bool(getattr(win, "_chip_edit_stack", None))
        dlg = QuickPlaceDialog(
            self.circuit_scene.symbol_library,
            user_library=user_lib,
            part_database=part_db,
            chip_library=chip_lib,
            include_chip_pin=in_chip_edit,
            parent=win,
        )
        self.quick_place_dialog = dlg
        target_pt = QPointF(self._last_scene_pos)
        placed_holder: list[ComponentItem | None] = [None]

        def _on_accepted() -> None:
            comp_id = dlg.selected_component_id()
            if not comp_id:
                return
            fx, fy = self.circuit_scene._find_nearest_free_grid_pos(
                comp_id, target_pt.x(), target_pt.y(), 0
            )
            placed_holder[0] = self.circuit_scene.place_new_component(
                comp_id, QPointF(fx, fy)
            )

        def _on_finished(_code: int = 0) -> None:
            if self.quick_place_dialog is dlg:
                self.quick_place_dialog = None

        dlg.accepted.connect(_on_accepted)
        dlg.finished.connect(_on_finished)
        if initial_query:
            dlg.search_input.setText(initial_query)
        if auto_accept:
            dlg.accept()
            return placed_holder[0]

        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return None

    def viewportEvent(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            if isinstance(event, QHelpEvent):
                scene_pt = self.mapToScene(event.pos())
                term_hit = self.circuit_scene.find_terminal_near(scene_pt)
                if term_hit is not None:
                    item, tname, _ = term_hit
                    tip = self.circuit_scene.get_terminal_tooltip(item, tname)
                    QToolTip.showText(event.globalPos(), tip, self.viewport())
                    return True
                hit = self.itemAt(event.pos())
                curr = hit
                while curr is not None and not isinstance(curr, ComponentItem) and curr.parentItem() is not None:
                    curr = curr.parentItem()
                if isinstance(curr, ComponentItem):
                    if QApplication.keyboardModifiers() & Qt.KeyboardModifier.AltModifier:
                        tip = self.circuit_scene.get_alt_power_probe_text(curr)
                    else:
                        tip = self.circuit_scene.get_component_tooltip(curr)
                    QToolTip.showText(event.globalPos(), tip, self.viewport())
                    return True
        return super().viewportEvent(event)

    def _nudge_hovered_component_value(self, scene_pt: QPointF, direction: int) -> bool:
        """Nudge primary parameter of hovered component with Shift+MouseWheel without stopping live sim."""
        from circuitsim.dialogs.value_parser import format_engineering_value
        from circuitsim.engine.teaching_helpers import E12_MANTISSAS

        hit = self.circuit_scene.itemAt(scene_pt, self.transform())
        while hit is not None and not isinstance(hit, ComponentItem) and hit.parentItem() is not None:
            hit = hit.parentItem()
        if not isinstance(hit, ComponentItem):
            return False
        comp = hit.component
        params = comp.get_editable_parameters()
        if not params:
            return False
        primary = params[0]
        cur = float(comp.get_parameter_value(primary.key))
        if primary.key == "alpha":
            nxt = cur + (0.05 * direction)
        elif comp.component_type in ("dc_voltage", "ac_voltage", "function_generator", "dc_current"):
            step = 0.5 if abs(cur) <= 15.0 else max(0.5, abs(cur) * 0.1)
            nxt = cur + step * direction
        elif cur > 0.0:
            import math

            exp = int(math.floor(math.log10(cur)))
            cands = [m * (10.0 ** d) for d in (exp - 1, exp, exp + 1) for m in E12_MANTISSAS]
            if direction > 0:
                above = [c for c in cands if c > cur * (1.0 + 1e-6)]
                nxt = min(above) if above else cur * 1.2
            else:
                below = [c for c in cands if c < cur * (1.0 - 1e-6)]
                nxt = max(below) if below else cur / 1.2
            nxt = float(f"{nxt:.6g}")
        else:
            return False

        if primary.min_value is not None:
            nxt = max(float(primary.min_value), nxt)
        if primary.max_value is not None:
            nxt = min(float(primary.max_value), nxt)
        if not primary.allow_zero and abs(nxt) < 1e-18:
            return False
        ok = self.circuit_scene.edit_component_parameters(hit, {primary.key: nxt})
        if ok:
            val_txt = format_engineering_value(nxt, primary.unit)
            self.circuit_scene.status_notice.emit(f"{comp.name} {primary.label}: {val_txt}")
        return ok

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Zoom smoothly anchored at the viewport center, or nudge component value with Shift+Wheel."""
        delta = event.angleDelta().y()
        if delta == 0:
            delta = event.pixelDelta().y()
        if delta != 0 and (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            scene_pt = self.mapToScene(event.position().toPoint())
            if self._nudge_hovered_component_value(scene_pt, 1 if delta > 0 else -1):
                event.accept()
                return
        if delta > 0:
            self._apply_zoom(self.ZOOM_STEP)
        elif delta < 0:
            self._apply_zoom(1.0 / self.ZOOM_STEP)
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        event_pos = event.position().toPoint()
        scene_pt: QPointF = self.mapToScene(event_pos)
        self._last_scene_pos = scene_pt
        self._pressed_switch_item = None

        # 1. Middle-click or Space + Left-click panning
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and self._space_held
        ):
            self._is_panning = True
            self._pan_start = event_pos
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        # 2. Right-click cancels active placement, active wire drawing, or active wire segment drag
        if event.button() == Qt.MouseButton.RightButton:
            if self._placing_component_type is not None:
                self._suppress_next_context_menu = True
                self.cancel_component_placement()
                event.accept()
                return
            if self.circuit_scene.is_drawing_wire:
                self._wire_drag_active = False
                self._suppress_next_context_menu = True
                self.circuit_scene.cancel_wire_preview()
                self._update_cursor_for_scene_pos(scene_pt)
                event.accept()
                return
            if self.circuit_scene.is_dragging_junction:
                self._suppress_next_context_menu = True
                self.circuit_scene.cancel_junction_drag()
                self._update_cursor_for_scene_pos(scene_pt)
                event.accept()
                return
            if self.circuit_scene.is_dragging_wire_endpoint:
                self._suppress_next_context_menu = True
                self.circuit_scene.cancel_wire_endpoint_drag()
                self._update_cursor_for_scene_pos(scene_pt)
                event.accept()
                return
            if self.circuit_scene.is_dragging_wire_segment:
                self._suppress_next_context_menu = True
                self.circuit_scene.cancel_wire_segment_drag()
                self._update_cursor_for_scene_pos(scene_pt)
                event.accept()
                return
            if self._wire_mode_enabled:
                self._suppress_next_context_menu = True
                self.set_wire_mode(False)
                self._update_cursor_for_scene_pos(scene_pt)
                event.accept()
                return

        # 3. Left-click placement / wire drawing / endpoint drag / segment drag / component selection
        if event.button() == Qt.MouseButton.LeftButton:
            if self._placing_component_type is not None:
                placed = self.circuit_scene.place_new_component(
                    self._placing_component_type,
                    scene_pt,
                    rotation_deg=self._placing_rotation_deg,
                )
                if placed is not None:
                    self.circuit_scene.clearSelection()
                    placed.setSelected(True)
                self.circuit_scene.show_ghost_preview(
                    self._placing_component_type,
                    scene_pt,
                    rotation_deg=self._placing_rotation_deg,
                )
                event.accept()
                return
            if self.circuit_scene.is_drawing_wire:
                self._wire_drag_active = False
                if self.circuit_scene.is_snap_target_at(scene_pt):
                    self.circuit_scene.finish_wire_preview(scene_pt)
                elif not self.circuit_scene.add_wire_preview_waypoint(scene_pt):
                    self.circuit_scene.finish_wire_preview(scene_pt)
                self._update_cursor_for_scene_pos(scene_pt)
                event.accept()
                return

            if (
                self.live_probe_hud_enabled
                and not self._wire_mode_enabled
                and self._placing_component_type is None
            ):
                if event.modifiers() & Qt.KeyboardModifier.AltModifier:
                    ref = self.circuit_scene.set_differential_probe_ref(scene_pt)
                    if ref is not None:
                        self.circuit_scene.status_notice.emit(
                            f"Diff Probe Ref set to {ref[0]} — hover any node to read ΔV"
                        )
                    else:
                        self.circuit_scene.clear_differential_probe()
                    event.accept()
                    return
                conn = self.circuit_scene.extract_connectivity_result()
                resolved_node = self.circuit_scene._resolve_probe_node_at(scene_pt, conn)
                if resolved_node is not None:
                    nid, rpt = resolved_node
                    self.circuit_scene.pin_probe_badge(
                        "node", nid, QPointF(float(rpt[0]), float(rpt[1])), title=nid
                    )
                    event.accept()
                    return
                comp_hit = self.circuit_scene.itemAt(scene_pt, self.transform())
                while (
                    comp_hit is not None
                    and not isinstance(comp_hit, ComponentItem)
                    and comp_hit.parentItem() is not None
                ):
                    comp_hit = comp_hit.parentItem()
                if isinstance(comp_hit, ComponentItem):
                    self.circuit_scene.pin_probe_badge(
                        "component",
                        comp_hit.component.name,
                        comp_hit.pos(),
                        title=comp_hit.component.name,
                    )
                    event.accept()
                    return

            if not self._wire_mode_enabled:
                jitem = self.circuit_scene.find_junction_item_near(
                    scene_pt, tolerance_px=self.circuit_scene.TERMINAL_SNAP_RADIUS_PX
                )
                if jitem is not None and jitem.junction_id is not None:
                    if not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                        self.circuit_scene.clearSelection()
                    jitem.setSelected(True)
                    self.circuit_scene.begin_junction_drag(jitem.junction_id)
                    self._update_cursor_for_scene_pos(scene_pt)
                    event.accept()
                    return
                end_hit = self.circuit_scene.find_wire_endpoint_near(
                    scene_pt, tolerance_px=self.circuit_scene.TERMINAL_SNAP_RADIUS_PX
                )
                if end_hit is not None:
                    wire_item, which_end, _end_pt = end_hit
                    if not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                        self.circuit_scene.clearSelection()
                    wire_item.setSelected(True)
                    self.circuit_scene.begin_wire_endpoint_drag(wire_item, which_end)
                    self._update_cursor_for_scene_pos(scene_pt)
                    event.accept()
                    return

            term_hit = self.circuit_scene.find_terminal_near(scene_pt)
            if term_hit is not None or self._wire_mode_enabled:
                self._wire_drag_active = True
                self.circuit_scene.start_wire_preview(scene_pt)
                self._update_cursor_for_scene_pos(scene_pt)
                event.accept()
                return

            if not self._item_at_is_component_or_junction(scene_pt):
                seg_hit = self.circuit_scene.find_wire_segment_near(scene_pt)
                if seg_hit is not None:
                    wire_item, seg_idx, orient = seg_hit
                    if self.live_probe_hud_enabled or bool(
                        event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                    ):
                        self.circuit_scene.toggle_voltage_probe_badge(wire_item.wire_id)
                        event.accept()
                        return
                    if not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                        self.circuit_scene.clearSelection()
                    wire_item.setSelected(True)
                    self.circuit_scene.begin_wire_segment_drag(
                        wire_item, seg_idx, orient
                    )
                    self._update_cursor_for_scene_pos(scene_pt)
                    event.accept()
                    return

            # Alt + Left-Click/Drag on a ComponentItem clones it 1 grid step and readies drag
            alt_hit = self.circuit_scene.itemAt(scene_pt, self.transform())
            while (
                alt_hit is not None
                and not isinstance(alt_hit, ComponentItem)
                and alt_hit.parentItem() is not None
            ):
                alt_hit = alt_hit.parentItem()
            if (
                bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
                and not self._wire_mode_enabled
                and not self.live_probe_hud_enabled
                and isinstance(alt_hit, ComponentItem)
            ):
                if not alt_hit.isSelected():
                    self.circuit_scene.clearSelection()
                    alt_hit.setSelected(True)
                self.circuit_scene.duplicate_selected(offset_px=(20.0, 20.0))
                self.circuit_scene.begin_component_move_tracking()
                self._left_press_pos = event_pos
                self._drag_threshold_reached = False
                event.accept()
                return

            # Check if clicking a Switch component body (to toggle on release if not dragged,
            # or hold closed for momentary pushbuttons)
            hit_item = self.circuit_scene.itemAt(scene_pt, self.transform())
            if isinstance(hit_item, ComponentItem) and isinstance(
                hit_item.component, Switch
            ):
                self._pressed_switch_item = hit_item
                self._pressed_switch_pos = hit_item.pos()
                if hit_item.component.momentary:
                    self.circuit_scene.set_switch_item_state(hit_item, True)
            elif isinstance(hit_item, ComponentItem) and isinstance(
                hit_item.component, PushButton
            ):
                self._pressed_switch_item = hit_item
                self._pressed_switch_pos = hit_item.pos()
                self.circuit_scene.set_push_button_pressed(hit_item, True)
            elif isinstance(hit_item, ComponentItem) and isinstance(
                hit_item.component, SPDTSwitch
            ):
                self._pressed_switch_item = hit_item
                self._pressed_switch_pos = hit_item.pos()
            elif (
                isinstance(hit_item, ComponentItem)
                and isinstance(hit_item.component, Fuse)
                and hit_item.component.is_blown
            ):
                self._pressed_fuse_item = hit_item
                self._pressed_fuse_pos = hit_item.pos()

            # Prepare for component selection / drag-move
            self.circuit_scene.begin_component_move_tracking()
            self._left_press_pos = event_pos
            self._drag_threshold_reached = False

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        event_pos = event.position().toPoint()
        scene_pt: QPointF = self.mapToScene(event_pos)
        self._last_scene_pos = scene_pt
        sx, sy = snap_to_grid(scene_pt.x(), scene_pt.y(), GRID_PITCH_PX)
        gx = int(round(sx / GRID_PITCH_PX))
        gy = int(round(sy / GRID_PITCH_PX))
        self.cursor_grid_moved.emit(sx, sy, gx, gy)

        if self._is_panning:
            delta = event_pos - self._pan_start
            self._pan_start = event_pos
            self.horizontalScrollBar().setValue(
                self.horizontalScrollBar().value() - delta.x()
            )
            self.verticalScrollBar().setValue(
                self.verticalScrollBar().value() - delta.y()
            )
            event.accept()
            return

        if self._placing_component_type is not None:
            self.circuit_scene.show_ghost_preview(
                self._placing_component_type,
                scene_pt,
                rotation_deg=self._placing_rotation_deg,
            )
            self._update_cursor_for_scene_pos(scene_pt)
            event.accept()
            return

        if self.circuit_scene.is_drawing_wire:
            self.circuit_scene.update_wire_preview(scene_pt)
            self._update_cursor_for_scene_pos(scene_pt)
            event.accept()
            return

        if self.circuit_scene.is_dragging_junction:
            self.circuit_scene.update_junction_drag(scene_pt)
            self._update_cursor_for_scene_pos(scene_pt)
            event.accept()
            return

        if self.circuit_scene.is_dragging_wire_endpoint:
            self.circuit_scene.update_wire_endpoint_drag(scene_pt)
            self._update_cursor_for_scene_pos(scene_pt)
            event.accept()
            return

        if self.circuit_scene.is_dragging_wire_segment:
            self.circuit_scene.update_wire_segment_drag(scene_pt)
            self._update_cursor_for_scene_pos(scene_pt)
            event.accept()
            return

        if (
            event.buttons() & Qt.MouseButton.LeftButton
            and not self._is_panning
            and not self.circuit_scene.is_drawing_wire
            and hasattr(self, "_left_press_pos")
            and not self._drag_threshold_reached
        ):
            if (event_pos - self._left_press_pos).manhattanLength() < 4:
                event.accept()
                return
            self._drag_threshold_reached = True

        if (
            event.modifiers() & Qt.KeyboardModifier.AltModifier
            and not (event.buttons() & Qt.MouseButton.LeftButton)
            and self._placing_component_type is None
        ):
            probe = self.circuit_scene.query_alt_power_probe_at(scene_pt)
            if probe is not None:
                QToolTip.showText(
                    self.viewport().mapToGlobal(event_pos), probe, self.viewport()
                )

        if (
            (
                self.live_probe_hud_enabled
                or bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            )
            and not (event.buttons() & Qt.MouseButton.LeftButton)
            and self._placing_component_type is None
        ):
            hud_data = (
                self.circuit_scene.query_differential_probe_at(scene_pt)
                if (self.live_probe_hud_enabled and self.circuit_scene._diff_probe_ref is not None)
                else None
            )
            if hud_data is None:
                hud_data = self.circuit_scene.query_live_probe_at(scene_pt)
            if hud_data is not None:
                self.probe_hud.show_probe(hud_data[0], hud_data[1], event_pos)
            else:
                self.probe_hud.hide()
        else:
            self.probe_hud.hide()

        self._update_cursor_for_scene_pos(scene_pt)
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            self.circuit_scene.update_net_highlight_at(scene_pt)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        scene_pt: QPointF = self.mapToScene(event.position().toPoint())
        self._last_scene_pos = scene_pt

        if hasattr(self, "_left_press_pos"):
            del self._left_press_pos
        self._drag_threshold_reached = False

        if self._is_panning and event.button() in (
            Qt.MouseButton.MiddleButton,
            Qt.MouseButton.LeftButton,
        ):
            self._is_panning = False
            self._update_cursor_for_scene_pos(scene_pt)
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            if self._wire_drag_active and self.circuit_scene.is_drawing_wire:
                self._wire_drag_active = False
                pts = self.circuit_scene.update_wire_preview(scene_pt)
                if len(pts) >= 2:
                    self.circuit_scene.finish_wire_preview(scene_pt)
                self._update_cursor_for_scene_pos(scene_pt)
                event.accept()
                return

            if self.circuit_scene.is_dragging_junction:
                self.circuit_scene.commit_junction_drag(scene_pt)
                self._update_cursor_for_scene_pos(scene_pt)
                event.accept()
                return

            if self.circuit_scene.is_dragging_wire_endpoint:
                self.circuit_scene.commit_wire_endpoint_drag(scene_pt)
                self._update_cursor_for_scene_pos(scene_pt)
                event.accept()
                return

            if self.circuit_scene.is_dragging_wire_segment:
                self.circuit_scene.commit_wire_segment_drag()
                self._update_cursor_for_scene_pos(scene_pt)
                event.accept()
                return

            super().mouseReleaseEvent(event)
            moved = self.circuit_scene.commit_component_move_tracking()
            if self._pressed_switch_item is not None and isinstance(
                self._pressed_switch_item.component, Switch
            ):
                if self._pressed_switch_item.component.momentary:
                    self.circuit_scene.set_switch_item_state(
                        self._pressed_switch_item, False
                    )
                elif (
                    not moved
                    and self._pressed_switch_item.pos() == self._pressed_switch_pos
                ):
                    self.circuit_scene.toggle_switch_item(self._pressed_switch_item)
            elif self._pressed_switch_item is not None and isinstance(
                self._pressed_switch_item.component, PushButton
            ):
                self.circuit_scene.set_push_button_pressed(
                    self._pressed_switch_item, False
                )
            elif (
                self._pressed_switch_item is not None
                and isinstance(self._pressed_switch_item.component, SPDTSwitch)
                and not moved
                and self._pressed_switch_item.pos() == self._pressed_switch_pos
            ):
                self.circuit_scene.toggle_spdt_switch_item(self._pressed_switch_item)
            self._pressed_switch_item = None
            if (
                self._pressed_fuse_item is not None
                and isinstance(self._pressed_fuse_item.component, Fuse)
                and self._pressed_fuse_item.component.is_blown
                and not moved
                and self._pressed_fuse_item.pos() == self._pressed_fuse_pos
            ):
                self.circuit_scene.reset_fuse_item(self._pressed_fuse_item)
            self._pressed_fuse_item = None
            return

        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """Finish wire on double-click while drawing, otherwise open Quick Value Dialog."""
        if event.button() == Qt.MouseButton.LeftButton:
            scene_pt = self.mapToScene(event.position().toPoint())
            if self.circuit_scene.is_drawing_wire:
                self._wire_drag_active = False
                self.circuit_scene.finish_wire_preview(scene_pt)
                self._update_cursor_for_scene_pos(scene_pt)
                event.accept()
                return
            self._pressed_switch_item = None
            hit_item = self.circuit_scene.itemAt(scene_pt, self.transform())
            if isinstance(hit_item, ComponentItem):
                if self.open_quick_edit_for_item(hit_item):
                    event.accept()
                    return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """Show right-click context menu on components, wires, or canvas (Requirement 7)."""
        if self._suppress_next_context_menu:
            self._suppress_next_context_menu = False
            event.accept()
            return
        scene_pt = self.mapToScene(event.pos())
        self._last_scene_pos = scene_pt

        clicked_item = self.circuit_scene.itemAt(scene_pt, self.transform())
        if isinstance(clicked_item, (ComponentItem, WireItem, JunctionItem)) and not clicked_item.isSelected():
            self.circuit_scene.clearSelection()
            clicked_item.setSelected(True)

        selected_comps = [
            it
            for it in self.circuit_scene.selectedItems()
            if isinstance(it, ComponentItem)
        ]
        has_comp = bool(selected_comps)
        has_sel = bool(self.circuit_scene.selectedItems())

        menu = QMenu(self)

        if len(selected_comps) >= 2:
            act_pkg_chip = QAction("Package Selection as Custom Chip...", menu)
            act_pkg_chip.triggered.connect(self.open_package_selection_dialog)
            menu.addAction(act_pkg_chip)
            menu.addSeparator()

        if len(selected_comps) == 1:
            target_comp = selected_comps[0]
            edit_caption = (
                "Rename / Properties...\tDouble-Click"
                if isinstance(target_comp.component, NetLabel)
                else "Properties...\tDouble-Click"
            )
            act_edit = QAction(edit_caption, menu)
            act_edit.triggered.connect(
                lambda: self.open_quick_edit_for_item(target_comp)
            )
            menu.addAction(act_edit)
            if target_comp.component.component_type == "custom_chip":
                is_spice_chip = (
                    hasattr(target_comp.component, "definition")
                    and getattr(target_comp.component.definition, "backend", "ohmbench") == "spice_subckt"
                )
                act_edit_chip = QAction(
                    "View / Edit SPICE .SUBCKT..." if is_spice_chip else "Edit Chip Internals...",
                    menu,
                )
                act_edit_chip.triggered.connect(
                    lambda: self._open_chip_editor_for_item(target_comp)
                )
                menu.addAction(act_edit_chip)
                act_save_chip = QAction("Save Embedded Chip to My Library", menu)
                act_save_chip.triggered.connect(
                    lambda: self._save_embedded_chip_to_library(target_comp)
                )
                menu.addAction(act_save_chip)
            if target_comp.component.component_type in (
                "diode",
                "zener_diode",
                "led",
                "npn_bjt",
                "pnp_bjt",
                "nmos",
                "pmos",
                "opamp",
                "comparator",
            ):
                act_pick_part = QAction("Pick Part from Database...", menu)
                act_pick_part.triggered.connect(
                    lambda: self.open_part_picker_for_item(target_comp)
                )
                menu.addAction(act_pick_part)
            if isinstance(target_comp.component, MCUBlock):
                act_mcu_fw = QAction("Edit MCU Firmware / Serial Monitor...", menu)
                act_mcu_fw.triggered.connect(
                    lambda: self.open_mcu_firmware_dialog(target_comp)
                )
                menu.addAction(act_mcu_fw)
            if isinstance(target_comp.component, Oscilloscope):
                act_dso = QAction("Open DSO-1062D Oscilloscope...\tDouble-Click", menu)
                act_dso.triggered.connect(
                    lambda: self.open_oscilloscope_dialog(target_comp)
                )
                menu.addAction(act_dso)
            if isinstance(target_comp.component, FunctionGenerator):
                act_fg = QAction("Open Function Generator...\tDouble-Click", menu)
                act_fg.triggered.connect(
                    lambda: self.open_function_generator_dialog(target_comp)
                )
                menu.addAction(act_fg)
            if isinstance(target_comp.component, RLCMeter):
                act_rlc = QAction("Open RLC / LCR Meter...\tDouble-Click", menu)
                act_rlc.triggered.connect(
                    lambda: self.open_rlc_meter_dialog(target_comp)
                )
                menu.addAction(act_rlc)
            if isinstance(target_comp.component, Switch):
                act_toggle_sw = QAction("Toggle Switch (ON/OFF)\tClick", menu)
                act_toggle_sw.triggered.connect(
                    lambda: self.circuit_scene.toggle_switch_item(target_comp)
                )
                menu.addAction(act_toggle_sw)
            if isinstance(target_comp.component, SPDTSwitch):
                act_toggle_spdt = QAction("Flip Throw (A ↔ B)\tClick", menu)
                act_toggle_spdt.triggered.connect(
                    lambda: self.circuit_scene.toggle_spdt_switch_item(target_comp)
                )
                menu.addAction(act_toggle_spdt)
            if isinstance(target_comp.component, Fuse):
                act_reset_fuse = QAction("Reset Fuse", menu)
                act_reset_fuse.setEnabled(bool(target_comp.component.is_blown))
                act_reset_fuse.triggered.connect(
                    lambda: self.circuit_scene.reset_fuse_item(target_comp)
                )
                menu.addAction(act_reset_fuse)
            win = self.window()
            if (
                win is not None
                and hasattr(win, "save_component_to_custom_parts")
            ) or getattr(self.circuit_scene, "user_library", None) is not None:
                act_save_custom = QAction("Save to My Custom Parts...", menu)
                act_save_custom.triggered.connect(
                    lambda: self.save_component_to_custom_parts(target_comp)
                )
                menu.addAction(act_save_custom)
            menu.addSeparator()

        selected_wires = [
            it for it in self.circuit_scene.selectedItems() if isinstance(it, WireItem)
        ]
        selected_juncs = [
            it
            for it in self.circuit_scene.selectedItems()
            if isinstance(it, JunctionItem) and it.junction_id
        ]
        if len(selected_wires) == 1 or len(selected_juncs) == 1:
            target_id = (
                selected_wires[0].wire_id
                if len(selected_wires) == 1
                else str(selected_juncs[0].junction_id)
            )
            act_net_lbl = QAction("Set Net Label...\tN", menu)
            act_net_lbl.triggered.connect(
                lambda tid=target_id: self.circuit_scene.prompt_set_net_label(
                    tid, parent=self.window()
                )
            )
            menu.addAction(act_net_lbl)
            if len(selected_wires) >= 1:
                from circuitsim.app.ui_icons import make_wire_color_swatch_icon
                from circuitsim.wiring.model import WIRE_COLOR_ORDER, WIRE_COLOR_PALETTE

                target_wids = [w.wire_id for w in selected_wires]
                color_menu = menu.addMenu("Wire Color")
                pal_menu = get_theme_palette(self.circuit_scene.theme)
                for c_key in WIRE_COLOR_ORDER:
                    spec = WIRE_COLOR_PALETTE[c_key]
                    act_col = QAction(spec.label, color_menu)
                    act_col.setIcon(
                        make_wire_color_swatch_icon(
                            c_key,
                            fallback_hex=pal_menu.wire_color,
                            border_hex=pal_menu.ui_border,
                            size=14,
                        )
                    )
                    act_col.setCheckable(True)
                    act_col.setChecked(all(w.wire_color == c_key for w in selected_wires))
                    act_col.triggered.connect(
                        lambda _chk=False, ck=c_key, wids=target_wids: self._apply_wire_color_selection(
                            wids, ck
                        )
                    )
                    color_menu.addAction(act_col)

            if len(selected_wires) == 1:
                wid_probe = selected_wires[0].wire_id
                act_probe = QAction("Toggle Voltage Probe Badge", menu)
                act_probe.triggered.connect(
                    lambda wp=wid_probe: self.circuit_scene.toggle_voltage_probe_badge(wp)
                )
                menu.addAction(act_probe)
            menu.addSeparator()

        if len(selected_comps) >= 2:
            align_menu = menu.addMenu("Align && Distribute")
            for mode_key, lbl in (
                ("left", "Align Left Edges"),
                ("center_x", "Align Horizontal Centers"),
                ("right", "Align Right Edges"),
                ("top", "Align Top Edges"),
                ("center_y", "Align Vertical Centers"),
                ("bottom", "Align Bottom Edges"),
            ):
                act_al = QAction(lbl, align_menu)
                act_al.triggered.connect(
                    lambda _chk=False, mk=mode_key: self.circuit_scene.align_selected(mk)
                )
                align_menu.addAction(act_al)
            align_menu.addSeparator()
            act_dh = QAction("Distribute Horizontally", align_menu)
            act_dh.setEnabled(len(selected_comps) >= 3)
            act_dh.triggered.connect(
                lambda: self.circuit_scene.distribute_selected("horizontal")
            )
            align_menu.addAction(act_dh)
            act_dv = QAction("Distribute Vertically", align_menu)
            act_dv.setEnabled(len(selected_comps) >= 3)
            act_dv.triggered.connect(
                lambda: self.circuit_scene.distribute_selected("vertical")
            )
            align_menu.addAction(act_dv)
            menu.addSeparator()

        act_rotate = QAction("Rotate 90° CW\tR", menu)
        act_rotate.setShortcut(QKeySequence("R"))
        act_rotate.setEnabled(has_comp)
        act_rotate.triggered.connect(self.circuit_scene.rotate_selected)
        menu.addAction(act_rotate)

        act_flip = QAction("Flip Horizontal\tF", menu)
        act_flip.setShortcut(QKeySequence("F"))
        act_flip.setEnabled(has_comp)
        act_flip.triggered.connect(self.circuit_scene.flip_selected)
        menu.addAction(act_flip)

        menu.addSeparator()

        act_cut = QAction("Cut\tCtrl+X", menu)
        act_cut.setShortcut(QKeySequence.StandardKey.Cut)
        act_cut.setEnabled(has_sel)
        act_cut.triggered.connect(self.circuit_scene.cut_selected)
        menu.addAction(act_cut)

        act_copy = QAction("Copy\tCtrl+C", menu)
        act_copy.setShortcut(QKeySequence.StandardKey.Copy)
        act_copy.setEnabled(has_sel)
        act_copy.triggered.connect(self.circuit_scene.copy_selected)
        menu.addAction(act_copy)

        act_paste = QAction("Paste\tCtrl+V", menu)
        act_paste.setShortcut(QKeySequence.StandardKey.Paste)
        act_paste.setEnabled(self.circuit_scene._clipboard is not None)
        act_paste.triggered.connect(self.circuit_scene.paste_clipboard)
        menu.addAction(act_paste)

        act_dup = QAction("Duplicate\tCtrl+D", menu)
        act_dup.setShortcut(QKeySequence("Ctrl+D"))
        act_dup.setEnabled(has_sel)
        act_dup.triggered.connect(self.circuit_scene.duplicate_selected)
        menu.addAction(act_dup)

        act_delete = QAction("Delete\tDel", menu)
        act_delete.setShortcut(QKeySequence.StandardKey.Delete)
        act_delete.setEnabled(has_sel)
        act_delete.triggered.connect(
            lambda: self.circuit_scene.delete_selected(detach_unselected_wires=True)
        )
        menu.addAction(act_delete)

        menu.addSeparator()

        act_junction = QAction("Toggle Junction Dot Here\tJ", menu)
        act_junction.setShortcut(QKeySequence("J"))
        act_junction.triggered.connect(
            lambda: self.circuit_scene.toggle_junction_at(scene_pt)
        )
        menu.addAction(act_junction)

        menu.exec(event.globalPos())

    def _apply_wire_color_selection(self, wire_ids: list[str], color_key: str) -> None:
        self.circuit_scene.set_active_wire_color(color_key)
        self.circuit_scene.set_wires_color(wire_ids, color_key)
        win = self.window()
        if win is not None and hasattr(win, "_sync_wire_color_ui"):
            win._sync_wire_color_ui(color_key)  # type: ignore[attr-defined]
        event.accept()

    def set_settings(self, settings: AppSettings | None) -> None:
        self._settings = settings

    def _active_shortcuts(self) -> dict[str, str]:
        settings = self._settings or getattr(self.circuit_scene, "settings", None)
        if settings is not None and hasattr(settings, "shortcuts"):
            return dict(settings.shortcuts)
        return dict(DEFAULT_SHORTCUTS)

    @staticmethod
    def _event_matches_shortcut(event: QKeyEvent, seq_str: str) -> bool:
        clean = seq_str.strip()
        if not clean:
            return False
        key_val = event.key()
        if key_val in (
            int(Qt.Key.Key_Control),
            int(Qt.Key.Key_Shift),
            int(Qt.Key.Key_Alt),
            int(Qt.Key.Key_Meta),
        ):
            return False
        relevant_mods = event.modifiers() & (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.ShiftModifier
            | Qt.KeyboardModifier.MetaModifier
        )
        combo = QKeyCombination(relevant_mods, Qt.Key(key_val))
        pressed = QKeySequence(combo).toString(
            QKeySequence.SequenceFormat.PortableText
        ).strip().lower()
        target = QKeySequence(clean).toString(
            QKeySequence.SequenceFormat.PortableText
        ).strip().lower()
        return bool(target) and pressed == target

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.isAutoRepeat():
            event.accept()
            return
        if event.key() in (Qt.Key.Key_BracketRight, Qt.Key.Key_BraceRight):
            fine = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier) or (
                event.key() == Qt.Key.Key_BraceRight
            )
            if self.adjust_selected_potentiometer_wiper(0.01 if fine else 0.05):
                event.accept()
                return
        if event.key() in (Qt.Key.Key_BracketLeft, Qt.Key.Key_BraceLeft):
            fine = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier) or (
                event.key() == Qt.Key.Key_BraceLeft
            )
            if self.adjust_selected_potentiometer_wiper(-0.01 if fine else -0.05):
                event.accept()
                return
        if event.key() == Qt.Key.Key_Space and not self._is_panning and not event.modifiers():
            self._space_held = False
            self.open_quick_place_dialog()
            self._update_cursor_for_scene_pos(self._last_scene_pos)
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            if self._placing_component_type is not None:
                self.cancel_component_placement()
            elif self.circuit_scene.is_dragging_junction:
                self.circuit_scene.cancel_junction_drag()
            elif self.circuit_scene.is_dragging_wire_endpoint:
                self.circuit_scene.cancel_wire_endpoint_drag()
            elif self.circuit_scene.is_dragging_wire_segment:
                self.circuit_scene.cancel_wire_segment_drag()
            elif self.circuit_scene.is_drawing_wire:
                self._wire_drag_active = False
                self.circuit_scene.cancel_wire_preview()
                if self._wire_mode_enabled:
                    self.set_wire_mode(False)
            elif self._wire_mode_enabled:
                self.set_wire_mode(False)
            elif self.live_probe_hud_enabled:
                self.set_live_probe_hud_enabled(False)
            else:
                self.circuit_scene.clearSelection()
            self._update_cursor_for_scene_pos(self._last_scene_pos)
            event.accept()
            return
        if event.key() == Qt.Key.Key_Backspace and self.circuit_scene.is_drawing_wire:
            self.circuit_scene.pop_wire_preview_waypoint(self._last_scene_pos)
            self._update_cursor_for_scene_pos(self._last_scene_pos)
            event.accept()
            return
        if (
            event.key() == Qt.Key.Key_A
            and (event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            and not (event.modifiers() & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier))
        ):
            self.circuit_scene.select_all()
            event.accept()
            return

        if (
            event.key() == Qt.Key.Key_D
            and (event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            and not (event.modifiers() & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier))
        ):
            self.circuit_scene.duplicate_selected()
            event.accept()
            return

        shortcuts = self._active_shortcuts()
        if self._event_matches_shortcut(event, shortcuts.get("rotate", DEFAULT_SHORTCUTS["rotate"])):
            if not self.rotate_placement_preview():
                self.circuit_scene.rotate_selected()
            event.accept()
            return
        if self._event_matches_shortcut(event, shortcuts.get("flip", DEFAULT_SHORTCUTS["flip"])):
            self.circuit_scene.flip_selected()
            event.accept()
            return
        if self._event_matches_shortcut(event, shortcuts.get("junction", DEFAULT_SHORTCUTS["junction"])):
            self.circuit_scene.toggle_junction_at(self._last_scene_pos)
            event.accept()
            return
        if (
            event.key() == Qt.Key.Key_N
            and not event.modifiers()
            and self.circuit_scene.prompt_set_net_label(parent=self.window())
        ):
            event.accept()
            return
        if self._event_matches_shortcut(event, shortcuts.get("wire_mode", DEFAULT_SHORTCUTS["wire_mode"])):
            self.set_wire_mode(not self._wire_mode_enabled)
            event.accept()
            return
        for action_id, comp_id in self._PLACEMENT_ACTION_MAP.items():
            if self._event_matches_shortcut(
                event, shortcuts.get(action_id, DEFAULT_SHORTCUTS[action_id])
            ):
                self.start_component_placement(comp_id)
                event.accept()
                return
        del_seq = shortcuts.get("delete", DEFAULT_SHORTCUTS["delete"])
        if self._event_matches_shortcut(event, del_seq) or (
            event.key() == Qt.Key.Key_Backspace
            and not event.modifiers()
            and "backspace" not in {v.strip().lower() for v in shortcuts.values()}
        ):
            self.circuit_scene.delete_selected(detach_unselected_wires=True)
            event.accept()
            return
        if (
            event.key() == Qt.Key.Key_T
            and not event.modifiers()
            and "t" not in {v.strip().lower() for v in shortcuts.values()}
        ):
            pt = self._last_scene_pos
            self.circuit_scene.add_note(pos_px=(float(pt.x()), float(pt.y())))
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_held = False
            self._update_cursor_for_scene_pos(self._last_scene_pos)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasFormat(MIME_COMPONENT_ID):
            comp_id = bytes(event.mimeData().data(MIME_COMPONENT_ID)).decode("utf-8")
            scene_pos = self.mapToScene(event.position().toPoint())
            self.circuit_scene.show_ghost_preview(comp_id, scene_pos)
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.mimeData().hasFormat(MIME_COMPONENT_ID):
            comp_id = bytes(event.mimeData().data(MIME_COMPONENT_ID)).decode("utf-8")
            scene_pos = self.mapToScene(event.position().toPoint())
            self.circuit_scene.show_ghost_preview(comp_id, scene_pos)
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self.circuit_scene.hide_ghost_preview()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if event.mimeData().hasFormat(MIME_COMPONENT_ID):
            comp_id = bytes(event.mimeData().data(MIME_COMPONENT_ID)).decode("utf-8")
            scene_pos = self.mapToScene(event.position().toPoint())
            self.circuit_scene.hide_ghost_preview()
            placed = self.circuit_scene.place_new_component(comp_id, scene_pos)
            if placed is not None:
                self.circuit_scene.clearSelection()
                placed.setSelected(True)
            event.acceptProposedAction()
            self.setFocus()
            return
        super().dropEvent(event)
