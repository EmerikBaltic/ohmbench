"""Bill of Materials (BOM) viewer and Markdown/CSV exporter dialog."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from circuitsim.components.base import Component
from circuitsim.io.bom import BOMRow, bom_to_csv, bom_to_markdown, generate_bom


class BOMDialog(QDialog):
    """Displays grouped circuit BOM with CSV and Markdown export buttons."""

    def __init__(
        self,
        components: Iterable[Component],
        *,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Bill of Materials (BOM)")
        self.resize(700, 440)
        self._components: tuple[Component, ...] = tuple(components)
        self._rows: list[BOMRow] = []

        root = QVBoxLayout(self)
        root.setSpacing(8)

        top_row = QHBoxLayout()
        self.summary_label = QLabel("", self)
        self.summary_label.setObjectName("bom_summary_label")
        self.summary_label.setStyleSheet("font-weight: 600;")
        top_row.addWidget(self.summary_label)
        top_row.addStretch(1)

        self.include_instruments_cb = QCheckBox(
            "Include Virtual Instruments", self
        )
        self.include_instruments_cb.setObjectName("bom_include_instruments_cb")
        self.include_instruments_cb.toggled.connect(self.refresh)
        top_row.addWidget(self.include_instruments_cb)
        root.addLayout(top_row)

        self.table = QTableWidget(0, 5, self)
        self.table.setObjectName("bom_table")
        self.table.setHorizontalHeaderLabels(
            ["Qty", "Designators", "Type", "Value / Rating", "Part / Model"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table, stretch=1)

        btn_row = QHBoxLayout()
        self.btn_copy_md = QPushButton("Copy Markdown", self)
        self.btn_copy_md.setObjectName("bom_copy_markdown_btn")
        self.btn_copy_md.clicked.connect(self._on_copy_markdown)
        btn_row.addWidget(self.btn_copy_md)

        self.btn_copy_csv = QPushButton("Copy CSV", self)
        self.btn_copy_csv.setObjectName("bom_copy_csv_btn")
        self.btn_copy_csv.clicked.connect(self._on_copy_csv)
        btn_row.addWidget(self.btn_copy_csv)

        self.btn_save_csv = QPushButton("Save CSV...", self)
        self.btn_save_csv.setObjectName("bom_save_csv_btn")
        self.btn_save_csv.clicked.connect(self._on_save_csv)
        btn_row.addWidget(self.btn_save_csv)

        btn_row.addStretch(1)
        self.btn_close = QPushButton("Close", self)
        self.btn_close.setObjectName("bom_close_btn")
        self.btn_close.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_close)
        root.addLayout(btn_row)

        self.refresh()

    def current_rows(self) -> list[BOMRow]:
        return list(self._rows)

    def current_csv(self) -> str:
        return bom_to_csv(self._rows)

    def current_markdown(self) -> str:
        return bom_to_markdown(self._rows)

    def refresh(self) -> None:
        self._rows = generate_bom(
            self._components,
            include_instruments=self.include_instruments_cb.isChecked(),
        )
        self.table.setRowCount(len(self._rows))
        total_qty = sum(r.quantity for r in self._rows)
        self.summary_label.setText(
            f"Total: {total_qty} parts ({len(self._rows)} unique line(s))"
        )
        for r_idx, row in enumerate(self._rows):
            qty_item = QTableWidgetItem(str(row.quantity))
            qty_item.setTextAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            self.table.setItem(r_idx, 0, qty_item)
            self.table.setItem(r_idx, 1, QTableWidgetItem(", ".join(row.designators)))
            self.table.setItem(r_idx, 2, QTableWidgetItem(row.display_type))
            self.table.setItem(
                r_idx, 3, QTableWidgetItem(row.value_summary or "—")
            )
            self.table.setItem(r_idx, 4, QTableWidgetItem(row.part_number or "Generic"))

    def _on_copy_markdown(self) -> None:
        QApplication.clipboard().setText(self.current_markdown())

    def _on_copy_csv(self) -> None:
        QApplication.clipboard().setText(self.current_csv())

    def _on_save_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Bill of Materials CSV", "bom.csv", "CSV Files (*.csv)"
        )
        if not path:
            return
        try:
            Path(path).write_text(self.current_csv(), encoding="utf-8")
        except OSError as exc:
            QMessageBox.critical(self, "Save Error", f"Failed to write CSV:\n{exc}")
