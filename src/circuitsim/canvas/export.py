"""Schematic export utilities for rendering to PNG images and SVG vector files."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPdfWriter,
    QPen,
)
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.themes import ThemeMode, get_theme_palette
from circuitsim.canvas.scene import CircuitScene


def compute_schematic_bounds(
    scene: CircuitScene, margin_px: float = 20.0
) -> QRectF | None:
    """Compute the combined bounding rectangle of all placed components and wires plus margin."""
    has_content = False
    rect = QRectF()
    for item in scene.placed_items:
        rect = rect.united(item.sceneBoundingRect())
        has_content = True
    for wire in scene.placed_wires:
        if len(wire.points) < 2:
            continue
        rect = rect.united(wire.sceneBoundingRect())
        has_content = True
    for junc in scene.junction_items:
        rect = rect.united(junc.sceneBoundingRect())
        has_content = True
    for note in getattr(scene, "note_items", ()):
        rect = rect.united(note.sceneBoundingRect())
        has_content = True

    if not has_content or rect.isEmpty():
        return None
    return rect.adjusted(-margin_px, -margin_px, margin_px, margin_px)


class _ExportSceneGuard:
    """Context manager to ensure clean schematic rendering without selection handles or hover dots."""

    def __init__(
        self,
        scene: CircuitScene,
        target_theme: ThemeMode,
        *,
        publication: bool = False,
    ) -> None:
        self.scene: CircuitScene = scene
        self.target_theme: ThemeMode = ThemeMode.LIGHT if publication else target_theme
        self.publication: bool = bool(publication)
        self.prev_selected: list = []
        self.prev_hovered_items: list = []
        self.prev_hover = None
        self.prev_ghost_visible: bool = False
        self.prev_theme: ThemeMode = scene.theme
        self.prev_bg_brush: QBrush = scene.backgroundBrush()
        self.prev_bg_override = getattr(scene, "_export_bg_override", None)
        self.prev_grid: bool = scene.show_grid
        self.prev_voltage_colors: bool = bool(getattr(scene, "voltage_colors_enabled", False))
        self.prev_current_dots: bool = bool(getattr(scene, "current_dots_enabled", False))
        self.prev_stress_warnings: bool = bool(getattr(scene, "stress_warnings_enabled", True))
        self.prev_suppress_chrome: bool = bool(getattr(scene, "_suppress_export_chrome", False))

    def __enter__(self) -> _ExportSceneGuard:
        self.prev_selected = list(self.scene.selectedItems())
        self.scene.clearSelection()
        self.prev_hovered_items = [
            it for it in self.scene.placed_items if getattr(it, "_is_hovered", False)
        ]
        for it in self.prev_hovered_items:
            it._is_hovered = False
            it.update()
        self.prev_hover = self.scene._hovered_terminal_pt
        self.scene._hovered_terminal_pt = None
        if self.scene._ghost_item is not None:
            self.prev_ghost_visible = self.scene._ghost_item.isVisible()
            self.scene._ghost_item.setVisible(False)
        self.prev_grid = self.scene.show_grid
        self.scene.show_grid = False
        if self.publication:
            self.scene._suppress_export_chrome = True  # type: ignore[attr-defined]
            if hasattr(self.scene, "set_voltage_colors_enabled"):
                self.scene.set_voltage_colors_enabled(False)
            if hasattr(self.scene, "set_current_dots_enabled"):
                self.scene.set_current_dots_enabled(False)
            if hasattr(self.scene, "set_stress_warnings_enabled"):
                self.scene.set_stress_warnings_enabled(False)
        if self.target_theme != self.prev_theme:
            self.scene.set_theme(self.target_theme)
        if self.publication or self.target_theme == ThemeMode.LIGHT:
            self.scene.setBackgroundBrush(QBrush(Qt.GlobalColor.white))
            self.scene._export_bg_override = "#FFFFFF"  # type: ignore[attr-defined]
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.scene._export_bg_override = self.prev_bg_override  # type: ignore[attr-defined]
        if self.target_theme != self.prev_theme:
            self.scene.set_theme(self.prev_theme)
        self.scene.setBackgroundBrush(self.prev_bg_brush)
        if self.publication:
            self.scene._suppress_export_chrome = self.prev_suppress_chrome  # type: ignore[attr-defined]
            if hasattr(self.scene, "set_voltage_colors_enabled"):
                self.scene.set_voltage_colors_enabled(self.prev_voltage_colors)
            if hasattr(self.scene, "set_current_dots_enabled"):
                self.scene.set_current_dots_enabled(self.prev_current_dots)
            if hasattr(self.scene, "set_stress_warnings_enabled"):
                self.scene.set_stress_warnings_enabled(self.prev_stress_warnings)
        self.scene.show_grid = self.prev_grid
        self.scene._hovered_terminal_pt = self.prev_hover
        for it in self.prev_hovered_items:
            it._is_hovered = True
            it.update()
        if self.scene._ghost_item is not None:
            self.scene._ghost_item.setVisible(self.prev_ghost_visible)
        for it in self.prev_selected:
            it.setSelected(True)


def export_schematic_to_image(
    scene: CircuitScene,
    *,
    margin_px: float = 20.0,
    theme_mode: ThemeMode = ThemeMode.LIGHT,
    publication: bool = False,
    scale: float = 1.0,
) -> QImage | None:
    """Render the schematic to a `QImage` tightly fitted to content plus margin."""
    bounds = compute_schematic_bounds(scene, margin_px=margin_px)
    if bounds is None:
        return None

    scale_eff = max(0.5, float(scale))
    w = max(1, int(round(bounds.width() * scale_eff)))
    h = max(1, int(round(bounds.height() * scale_eff)))
    image = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)

    effective_theme = ThemeMode.LIGHT if publication else theme_mode
    with _ExportSceneGuard(scene, effective_theme, publication=publication):
        if effective_theme == ThemeMode.LIGHT:
            bg_color = Qt.GlobalColor.white
        else:
            palette = get_theme_palette(effective_theme)
            bg_color = QColor(palette.canvas_bg)
        image.fill(bg_color)

        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        scene.render(painter, target=QRectF(0, 0, w, h), source=bounds)
        painter.end()

    return image


def export_schematic_to_svg(
    scene: CircuitScene,
    output_path: str | Path,
    *,
    margin_px: float = 20.0,
    theme_mode: ThemeMode = ThemeMode.LIGHT,
    publication: bool = False,
) -> bool:
    """Render the schematic to an SVG file tightly fitted to content plus margin."""
    bounds = compute_schematic_bounds(scene, margin_px=margin_px)
    if bounds is None:
        return False

    w = max(1, int(round(bounds.width())))
    h = max(1, int(round(bounds.height())))
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    effective_theme = ThemeMode.LIGHT if publication else theme_mode
    with _ExportSceneGuard(scene, effective_theme, publication=publication):
        generator = QSvgGenerator()
        generator.setFileName(str(out_file))
        generator.setSize(QSize(w, h))
        generator.setViewBox(QRectF(0, 0, w, h))

        painter = QPainter(generator)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        if effective_theme == ThemeMode.LIGHT:
            bg_color = Qt.GlobalColor.white
        else:
            palette = get_theme_palette(effective_theme)
            bg_color = QColor(palette.canvas_bg)
        painter.fillRect(QRectF(0, 0, w, h), bg_color)
        scene.render(painter, target=QRectF(0, 0, w, h), source=bounds)
        painter.end()

    return True


def export_publication_png(
    scene: CircuitScene,
    output_path: str | Path,
    *,
    scale: float = 2.0,
    margin_px: float = 24.0,
) -> bool:
    """Render a high-contrast light-background PNG without UI chrome, grid, or overlays."""
    img = export_schematic_to_image(
        scene,
        margin_px=margin_px,
        theme_mode=ThemeMode.LIGHT,
        publication=True,
        scale=scale,
    )
    if img is None:
        return False
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    return bool(img.save(str(out_file)))


def export_publication_svg(
    scene: CircuitScene,
    output_path: str | Path,
    *,
    margin_px: float = 24.0,
) -> bool:
    """Render a high-contrast light-background vector SVG without UI chrome or overlays."""
    return export_schematic_to_svg(
        scene,
        output_path,
        margin_px=margin_px,
        theme_mode=ThemeMode.LIGHT,
        publication=True,
    )


class ExportOptionsDialog(QDialog):
    """Dialog allowing user to choose export appearance (White background vs Current theme)."""

    def __init__(
        self, current_theme: ThemeMode, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export Schematic Appearance")
        self.setModal(True)
        layout = QVBoxLayout(self)

        lbl = QLabel("Choose schematic export appearance:", self)
        layout.addWidget(lbl)

        self.radio_white = QRadioButton(
            "White background with dark lines (recommended for printing & documents)",
            self,
        )
        self.radio_white.setChecked(True)
        layout.addWidget(self.radio_white)

        theme_name = current_theme.name.title()
        self.radio_current = QRadioButton(
            f"Current theme ({theme_name})", self
        )
        layout.addWidget(self.radio_current)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

        self.current_theme: ThemeMode = current_theme

    def selected_theme_mode(self) -> ThemeMode:
        if self.radio_white.isChecked():
            return ThemeMode.LIGHT
        return self.current_theme


def copy_clean_schematic_to_clipboard(
    scene: CircuitScene,
    *,
    dpi_scale: int = 2,
    margin_px: float = 24.0,
) -> QImage | None:
    """Render a clean light-paper `#FFFFFF` PNG image and copy it to the system clipboard."""
    from PySide6.QtWidgets import QApplication

    img = export_schematic_to_image(
        scene,
        margin_px=margin_px,
        theme_mode=ThemeMode.LIGHT,
        publication=True,
        scale=float(max(1, int(dpi_scale))),
    )
    if img is not None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setImage(img)
    return img


class ExportReportDialog(QDialog):
    """Lab-report clean schematic exporter supporting 1x/2x/3x PNG, SVG, and Clipboard."""

    def __init__(
        self,
        scene: CircuitScene,
        *,
        default_stem: str = "schematic_report",
        parent: QWidget | None = None,
    ) -> None:
        from PySide6.QtWidgets import (
            QCheckBox,
            QComboBox,
            QFileDialog,
            QHBoxLayout,
            QMessageBox,
            QPushButton,
        )

        self._qfiledialog = QFileDialog
        self._qmessagebox = QMessageBox
        super().__init__(parent)
        self.setWindowTitle("Export Clean Schematic for Lab Report")
        self.resize(400, 190)
        self.scene = scene
        self.default_stem = default_stem
        self.last_output_path: str = ""
        self.copied_to_clipboard: bool = False

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        info = QLabel(
            "Exports publication-ready black-on-white vector or high-DPI artwork "
            "(grid, selection halos, and simulation overlays automatically hidden).",
            self,
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        row_scale = QHBoxLayout()
        row_scale.addWidget(QLabel("Resolution / DPI Scale:", self))
        self.dpi_combo = QComboBox(self)
        self.dpi_combo.setObjectName("export_report_dpi_combo")
        self.dpi_combo.addItem("1x (Standard 96 DPI)", 1)
        self.dpi_combo.addItem("2x (High-Res 192 DPI)", 2)
        self.dpi_combo.addItem("3x (Print 288 DPI)", 3)
        self.dpi_combo.setCurrentIndex(1)
        row_scale.addWidget(self.dpi_combo)
        layout.addLayout(row_scale)

        self.light_paper_cb = QCheckBox(
            "Force Pure White Lab-Paper Background (#FFFFFF)", self
        )
        self.light_paper_cb.setObjectName("export_report_light_paper_cb")
        self.light_paper_cb.setChecked(True)
        layout.addWidget(self.light_paper_cb)

        btns = QHBoxLayout()
        self.btn_export_png = QPushButton("Save PNG...", self)
        self.btn_export_png.setObjectName("export_report_png_btn")
        self.btn_export_png.clicked.connect(self._on_save_png)
        btns.addWidget(self.btn_export_png)

        self.btn_export_svg = QPushButton("Save SVG...", self)
        self.btn_export_svg.setObjectName("export_report_svg_btn")
        self.btn_export_svg.clicked.connect(self._on_save_svg)
        btns.addWidget(self.btn_export_svg)

        self.btn_copy_clip = QPushButton("Copy to Clipboard", self)
        self.btn_copy_clip.setObjectName("export_report_clipboard_btn")
        self.btn_copy_clip.clicked.connect(self._on_copy_clipboard)
        btns.addWidget(self.btn_copy_clip)

        btns.addStretch(1)
        self.btn_close = QPushButton("Close", self)
        self.btn_close.clicked.connect(self.reject)
        btns.addWidget(self.btn_close)
        layout.addLayout(btns)

    def selected_dpi_scale(self) -> int:
        return int(self.dpi_combo.currentData() or 2)

    def _on_save_png(self) -> None:
        path, _ = self._qfiledialog.getSaveFileName(
            self,
            "Save Clean Lab-Report PNG",
            f"{self.default_stem}.png",
            "PNG Images (*.png)",
        )
        if not path:
            return
        scale = float(self.selected_dpi_scale())
        if self.light_paper_cb.isChecked():
            ok = export_publication_png(self.scene, path, scale=scale)
        else:
            img = export_schematic_to_image(
                self.scene,
                theme_mode=self.scene.theme,
                publication=False,
                scale=scale,
            )
            ok = img is not None and img.save(path)
        if ok:
            self.last_output_path = path
            self.accept()
        else:
            self._qmessagebox.warning(
                self, "Export Failed", "Schematic is empty or file could not be written."
            )

    def _on_save_svg(self) -> None:
        path, _ = self._qfiledialog.getSaveFileName(
            self,
            "Save Clean Lab-Report SVG",
            f"{self.default_stem}.svg",
            "SVG Vector Graphics (*.svg)",
        )
        if not path:
            return
        if self.light_paper_cb.isChecked():
            ok = export_publication_svg(self.scene, path)
        else:
            ok = export_schematic_to_svg(self.scene, path, theme_mode=self.scene.theme)
        if ok:
            self.last_output_path = path
            self.accept()
        else:
            self._qmessagebox.warning(
                self, "Export Failed", "Schematic is empty or SVG could not be written."
            )

    def _on_copy_clipboard(self) -> None:
        img = copy_clean_schematic_to_clipboard(
            self.scene, dpi_scale=self.selected_dpi_scale()
        )
        if img is not None:
            self.copied_to_clipboard = True
            self.accept()
        else:
            self._qmessagebox.warning(
                self, "Copy Failed", "Schematic is empty; nothing copied."
            )


def export_schematic_pdf(
    scene: CircuitScene,
    output_path: str | Path,
    *,
    title: str = "Ohmbench Schematic",
    author: str = "Ohmbench",
    theme_mode: ThemeMode | None = None,
    print_friendly: bool = True,
    margin_px: float = 24.0,
) -> bool:
    """Export vector schematic + EDA title block header to a landscape A4 PDF report."""
    from datetime import date

    bounds = compute_schematic_bounds(scene, margin_px=margin_px)
    if bounds is None or bounds.isEmpty():
        return False

    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    target_theme = ThemeMode.LIGHT if print_friendly else (theme_mode or scene.theme)
    tp = get_theme_palette(target_theme)

    writer = QPdfWriter(str(out_p))
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageOrientation(QPageLayout.Orientation.Landscape)
    writer.setResolution(300)
    writer.setTitle(title or "Ohmbench Schematic")
    writer.setCreator("Ohmbench")

    painter = QPainter(writer)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        page_w = float(writer.width())
        page_h = float(writer.height())
        pad = 120.0
        header_h = 220.0

        # Background fill
        bg_col = QColor("#FFFFFF") if print_friendly else QColor(tp.canvas_bg)
        painter.fillRect(QRectF(0.0, 0.0, page_w, page_h), bg_col)

        # Title-block header band
        fg_col = QColor("#0F172A") if print_friendly else QColor(tp.ui_text)
        muted_col = QColor("#475569") if print_friendly else QColor(tp.ui_text_muted)
        bd_col = QColor("#CBD5E1") if print_friendly else QColor(tp.ui_border)

        hdr_rect = QRectF(pad, pad, page_w - 2.0 * pad, header_h)
        painter.setPen(QPen(bd_col, 4.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(hdr_rect)

        t_font = QFont("Segoe UI", 14)
        t_font.setBold(True)
        painter.setFont(t_font)
        painter.setPen(fg_col)
        painter.drawText(
            hdr_rect.adjusted(45.0, 18.0, -45.0, -90.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            title or "Ohmbench Schematic",
        )

        m_font = QFont("Segoe UI", 9)
        painter.setFont(m_font)
        painter.setPen(muted_col)
        meta_txt = (
            f"Author: {author}   |   Date: {date.today().isoformat()}   |   "
            f"Parts: {len(scene.placed_items)}   |   Wires: {len(scene.placed_wires)}"
        )
        painter.drawText(
            hdr_rect.adjusted(45.0, 95.0, -45.0, -18.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            meta_txt,
        )

        # Schematic area inside border below title block
        schem_rect = QRectF(
            pad,
            pad + header_h + 60.0,
            page_w - 2.0 * pad,
            max(200.0, page_h - 2.0 * pad - header_h - 60.0),
        )
        painter.setPen(QPen(bd_col, 3.0))
        painter.drawRect(schem_rect)

        with _ExportSceneGuard(scene, target_theme, publication=print_friendly):
            scene.render(
                painter,
                target=schem_rect.adjusted(40.0, 40.0, -40.0, -40.0),
                source=bounds,
                aspectRatioMode=Qt.AspectRatioMode.KeepAspectRatio,
            )
    finally:
        painter.end()

    return out_p.exists() and out_p.stat().st_size > 200
