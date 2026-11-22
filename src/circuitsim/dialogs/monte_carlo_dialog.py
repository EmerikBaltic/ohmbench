"""1-Click Monte Carlo Tolerance Analyzer & Histogram dialog (Qt 6)."""

from __future__ import annotations

from typing import Callable

import numpy as np
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from circuitsim.dialogs.value_parser import format_engineering_value
from circuitsim.engine.netlist import Circuit
from circuitsim.engine.tolerance import (
    MonteCarloConfig,
    MonteCarloResult,
    run_monte_carlo,
)


class MonteCarloHistogramWidget(QWidget):
    """Lightweight QPainter histogram displaying Monte Carlo dispersion and nominal/percentile lines."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(420, 210)
        self._result: MonteCarloResult | None = None

    def set_result(self, result: MonteCarloResult | None) -> None:
        self._result = result
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        _ = event
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        p.fillRect(0, 0, int(w), int(h), QColor("#0F172A"))
        p.setPen(QPen(QColor("#334155"), 1.0))
        p.drawRect(0, 0, int(w) - 1, int(h) - 1)

        if self._result is None or len(self._result.samples) == 0:
            p.setPen(QColor("#94A3B8"))
            p.setFont(QFont("Segoe UI", 10))
            p.drawText(
                QRectF(0.0, 0.0, w, h),
                Qt.AlignmentFlag.AlignCenter,
                "Click 'Run Monte Carlo' to compute tolerance histogram",
            )
            return

        res = self._result
        samples = res.samples
        plot = QRectF(36.0, 22.0, max(40.0, w - 54.0), max(40.0, h - 52.0))

        lo = float(min(np.min(samples), res.nominal_value))
        hi = float(max(np.max(samples), res.nominal_value))
        if hi - lo < 1e-9:
            pad = max(abs(lo) * 0.05, 0.1)
            lo -= pad
            hi += pad
        bins = min(18, max(6, int(np.sqrt(len(samples))) + 2))
        counts, edges = np.histogram(samples, bins=bins, range=(lo, hi))
        max_c = max(int(np.max(counts)), 1)

        bar_gap = 2.0
        n_bars = len(counts)
        bar_w = max(2.0, (plot.width() - bar_gap * (n_bars - 1)) / n_bars)
        p.setPen(Qt.PenStyle.NoPen)
        for i, cnt in enumerate(counts):
            bh = (float(cnt) / float(max_c)) * plot.height()
            bx = plot.left() + i * (bar_w + bar_gap)
            by = plot.bottom() - bh
            p.setBrush(QColor("#0EA5E9"))
            p.drawRoundedRect(QRectF(bx, by, bar_w, bh), 2.0, 2.0)

        def _x_for(v: float) -> float:
            frac = max(0.0, min(1.0, (v - lo) / max(hi - lo, 1e-12)))
            return plot.left() + frac * plot.width()

        # Nominal line (dashed yellow)
        nx = _x_for(res.nominal_value)
        p.setPen(QPen(QColor("#FACC15"), 1.6, Qt.PenStyle.DashLine))
        p.drawLine(int(nx), int(plot.top()), int(nx), int(plot.bottom()))

        # P5 / P95 bracket lines (amber)
        p.setPen(QPen(QColor("#F97316"), 1.2, Qt.PenStyle.DotLine))
        for pv in (res.p5, res.p95):
            px = _x_for(pv)
            p.drawLine(int(px), int(plot.top() + 4), int(px), int(plot.bottom()))

        # Legend & axis range labels
        p.setFont(QFont("Consolas", 8))
        p.setPen(QColor("#CBD5E1"))
        p.drawText(
            QRectF(plot.left(), plot.bottom() + 4.0, 120.0, 18.0),
            Qt.AlignmentFlag.AlignLeft,
            format_engineering_value(lo, "V", sig_figs=4),
        )
        p.drawText(
            QRectF(plot.center().x() - 60.0, plot.bottom() + 4.0, 120.0, 18.0),
            Qt.AlignmentFlag.AlignCenter,
            f"μ={format_engineering_value(res.mean, 'V', sig_figs=4)}",
        )
        p.drawText(
            QRectF(plot.right() - 120.0, plot.bottom() + 4.0, 120.0, 18.0),
            Qt.AlignmentFlag.AlignRight,
            format_engineering_value(hi, "V", sig_figs=4),
        )
        p.setPen(QColor("#FACC15"))
        p.drawText(
            QRectF(plot.left(), 4.0, plot.width(), 16.0),
            Qt.AlignmentFlag.AlignLeft,
            f"Nominal: {format_engineering_value(res.nominal_value, 'V', 4)} (yellow dash)  |  P5/P95 (orange dot)",
        )


class MonteCarloDialog(QDialog):
    """Interactive Monte Carlo Tolerance Analysis dialog."""

    def __init__(
        self,
        circuit_provider: Callable[[], Circuit],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._circuit_provider = circuit_provider
        self.last_result: MonteCarloResult | None = None

        self.setWindowTitle("Monte Carlo Tolerance Analyzer")
        self.setMinimumSize(520, 480)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        cfg_box = QGroupBox("Tolerance Settings", self)
        form = QFormLayout(cfg_box)

        self.target_node_combo = QComboBox(cfg_box)
        self.target_node_combo.setObjectName("mc_target_node_combo")
        form.addRow("Target Node:", self.target_node_combo)

        self.runs_spin = QSpinBox(cfg_box)
        self.runs_spin.setObjectName("mc_runs_spin")
        self.runs_spin.setRange(10, 2000)
        self.runs_spin.setValue(100)
        form.addRow("Number of Runs (N):", self.runs_spin)

        self.r_tol_spin = QDoubleSpinBox(cfg_box)
        self.r_tol_spin.setObjectName("mc_r_tol_spin")
        self.r_tol_spin.setRange(0.0, 50.0)
        self.r_tol_spin.setDecimals(2)
        self.r_tol_spin.setValue(5.0)
        self.r_tol_spin.setSuffix(" %")
        form.addRow("Resistor Tolerance (±):", self.r_tol_spin)

        self.c_tol_spin = QDoubleSpinBox(cfg_box)
        self.c_tol_spin.setObjectName("mc_c_tol_spin")
        self.c_tol_spin.setRange(0.0, 50.0)
        self.c_tol_spin.setDecimals(2)
        self.c_tol_spin.setValue(10.0)
        self.c_tol_spin.setSuffix(" %")
        form.addRow("Capacitor Tolerance (±):", self.c_tol_spin)

        self.dist_combo = QComboBox(cfg_box)
        self.dist_combo.setObjectName("mc_dist_combo")
        self.dist_combo.addItem("Gaussian (3σ = tolerance)", "gaussian")
        self.dist_combo.addItem("Uniform (±tolerance)", "uniform")
        form.addRow("Distribution:", self.dist_combo)

        self.seed_spin = QSpinBox(cfg_box)
        self.seed_spin.setObjectName("mc_seed_spin")
        self.seed_spin.setRange(0, 999999)
        self.seed_spin.setValue(42)
        form.addRow("PRNG Seed:", self.seed_spin)

        root.addWidget(cfg_box)

        btn_row = QHBoxLayout()
        self.refresh_btn = QPushButton("Refresh Nodes", self)
        self.refresh_btn.clicked.connect(self.refresh_nodes)
        self.run_btn = QPushButton("▶ Run Monte Carlo", self)
        self.run_btn.setObjectName("mc_run_button")
        self.run_btn.setStyleSheet(
            "background-color: #0284C7; color: #FFFFFF; font-weight: bold; padding: 6px 14px;"
        )
        self.run_btn.clicked.connect(self.run_analysis)
        btn_row.addWidget(self.refresh_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.run_btn)
        root.addLayout(btn_row)

        self.histogram = MonteCarloHistogramWidget(self)
        root.addWidget(self.histogram, 1)

        stats_box = QGroupBox("Summary Statistics", self)
        stats_lay = QFormLayout(stats_box)
        self.stats_summary_label = QLabel("No simulation run yet.", stats_box)
        self.stats_summary_label.setObjectName("mc_stats_summary")
        self.stats_summary_label.setWordWrap(True)
        stats_lay.addRow(self.stats_summary_label)
        root.addWidget(stats_box)

        self.refresh_nodes()

    def refresh_nodes(self) -> None:
        cur = self.target_node_combo.currentText()
        self.target_node_combo.clear()
        try:
            circuit = self._circuit_provider()
            nodes = circuit.non_ground_nodes()
        except Exception:
            nodes = []
        for n in nodes:
            self.target_node_combo.addItem(n)
        if cur and self.target_node_combo.findText(cur) >= 0:
            self.target_node_combo.setCurrentText(cur)

    def run_analysis(self) -> MonteCarloResult | None:
        """Execute Monte Carlo analysis synchronously and update histogram & stats."""
        target = self.target_node_combo.currentText().strip()
        if not target:
            self.refresh_nodes()
            target = self.target_node_combo.currentText().strip()
        if not target:
            self.stats_summary_label.setText("Error: No non-ground nodes available in circuit.")
            return None

        try:
            circuit = self._circuit_provider()
            cfg = MonteCarloConfig(
                target_node=target,
                n_runs=int(self.runs_spin.value()),
                resistor_tol_pct=float(self.r_tol_spin.value()),
                capacitor_tol_pct=float(self.c_tol_spin.value()),
                distribution=str(self.dist_combo.currentData() or "gaussian"),
                seed=int(self.seed_spin.value()),
            )
            res = run_monte_carlo(circuit, cfg)
        except Exception as exc:
            self.stats_summary_label.setText(f"Monte Carlo failed: {exc}")
            return None

        self.last_result = res
        self.histogram.set_result(res)
        self.stats_summary_label.setText(
            f"Nominal: {format_engineering_value(res.nominal_value, 'V', 4)} | "
            f"Mean: {format_engineering_value(res.mean, 'V', 4)} | "
            f"Std: {format_engineering_value(res.std, 'V', 4)}\n"
            f"Min: {format_engineering_value(res.min_val, 'V', 4)} | "
            f"Max: {format_engineering_value(res.max_val, 'V', 4)} | "
            f"P5..P95: {format_engineering_value(res.p5, 'V', 4)} .. {format_engineering_value(res.p95, 'V', 4)} | "
            f"±5% Yield: {res.within_5pct_yield:.1f}%"
        )
        return res
