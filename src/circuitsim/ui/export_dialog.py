"""Export dialog for Vector SVG, Print-Ready PDF Lab Report, and Bill of Materials (BOM CSV)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from circuitsim.app.themes import ThemeMode, get_theme_palette, resolve_theme_mode


class SchematicExportDialog(QDialog):
    """Unified export options dialog for SVG, PDF Lab Report, and BOM CSV."""

    def __init__(
        self,
        *,
        default_format: str = "pdf",
        default_title: str = "Ohmbench Schematic",
        theme: ThemeMode = ThemeMode.DARK,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export Schematic & Documentation")
        self.setMinimumWidth(400)
        self._theme: ThemeMode = resolve_theme_mode(theme)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        root.addWidget(QLabel("Export Format:", self))
        self.rb_svg = QRadioButton("Vector SVG (.svg)", self)
        self.rb_pdf = QRadioButton("Print PDF Lab Report (.pdf) with Title Block", self)
        self.rb_bom = QRadioButton("Bill of Materials CSV (.csv)", self)
        fmt_grp = QButtonGroup(self)
        for rb in (self.rb_svg, self.rb_pdf, self.rb_bom):
            fmt_grp.addButton(rb)
            root.addWidget(rb)
        if default_format == "svg":
            self.rb_svg.setChecked(True)
        elif default_format == "bom":
            self.rb_bom.setChecked(True)
        else:
            self.rb_pdf.setChecked(True)

        root.addWidget(QLabel("Report / Sheet Title:", self))
        self.title_edit = QLineEdit(default_title or "Ohmbench Schematic", self)
        root.addWidget(self.title_edit)

        self.print_light_cb = QCheckBox(
            "Use print-friendly white paper background (recommended for reports)", self
        )
        self.print_light_cb.setChecked(True)
        root.addWidget(self.print_light_cb)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)
        self.set_theme(self._theme)

    def selected_format(self) -> str:
        if self.rb_svg.isChecked():
            return "svg"
        if self.rb_bom.isChecked():
            return "bom"
        return "pdf"

    def report_title(self) -> str:
        return self.title_edit.text().strip() or "Ohmbench Schematic"

    def use_print_light(self) -> bool:
        return bool(self.print_light_cb.isChecked())

    def set_theme(self, theme: ThemeMode | str) -> None:
        self._theme = resolve_theme_mode(theme)
        tp = get_theme_palette(self._theme)
        self.setStyleSheet(
            f"""
            QDialog {{ background-color: {tp.ui_bg_panel}; color: {tp.ui_text}; }}
            QLineEdit {{
                background-color: {tp.ui_bg_card};
                color: {tp.ui_text};
                border: 1px solid {tp.ui_border};
                border-radius: 6px;
                padding: 4px 8px;
            }}
            QPushButton {{
                background-color: {tp.ui_bg_card};
                color: {tp.ui_text};
                border: 1px solid {tp.ui_border};
                border-radius: 6px;
                padding: 5px 12px;
                font-weight: 600;
            }}
            """
        )
