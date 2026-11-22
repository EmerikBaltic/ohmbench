"""Live Hover-Probe HUD overlay and directional conventional-current arrows."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget


def directional_current_arrow(
    p0: tuple[float, float],
    p1: tuple[float, float],
    signed_current_a: float,
) -> tuple[float, str]:
    """Return `(positive_magnitude_a, arrow)` showing conventional current flow (`→`/`←`/`↑`/`↓`).

    Always returns a non-negative current magnitude paired with a directional
    arrow so UI overlays never combine a negative number with a flow arrow.
    """
    i_val = float(signed_current_a)
    mag = abs(i_val)
    if i_val >= 0.0:
        dx = float(p1[0]) - float(p0[0])
        dy = float(p1[1]) - float(p0[1])
    else:
        dx = float(p0[0]) - float(p1[0])
        dy = float(p0[1]) - float(p1[1])

    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        return mag, "→"
    if abs(dx) >= abs(dy):
        return mag, ("→" if dx >= 0.0 else "←")
    return mag, ("↓" if dy >= 0.0 else "↑")


class ProbeHUDWidget(QFrame):
    """Translucent floating telemetry pill tracking cursor inside `CircuitView.viewport()`."""

    def __init__(self, parent_viewport: QWidget) -> None:
        super().__init__(parent_viewport)
        self.setObjectName("live_hover_probe_hud")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setStyleSheet(
            """
            QFrame#live_hover_probe_hud {
                background-color: rgba(15, 23, 42, 236);
                border: 1.5px solid #38BDF8;
                border-radius: 8px;
            }
            QLabel { color: #F8FAFC; border: none; background: transparent; }
            """
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(2)

        self.title_label = QLabel("", self)
        self.title_label.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.title_label.setStyleSheet("color: #38BDF8;")
        lay.addWidget(self.title_label)

        self.details_label = QLabel("", self)
        self.details_label.setFont(QFont("Consolas", 9))
        self.details_label.setStyleSheet("color: #E2E8F0;")
        lay.addWidget(self.details_label)

        self.hide()

    def show_probe(self, title: str, details: str, viewport_pos: QPoint) -> None:
        """Update HUD telemetry text and anchor smoothly near `viewport_pos` inside parent bounds."""
        self.title_label.setText(title)
        self.details_label.setText(details)
        self.adjustSize()

        parent = self.parentWidget()
        if parent is not None:
            pw, ph = parent.width(), parent.height()
            x = int(viewport_pos.x()) + 16
            y = int(viewport_pos.y()) + 16
            if x + self.width() > pw - 8:
                x = max(8, int(viewport_pos.x()) - self.width() - 12)
            if y + self.height() > ph - 8:
                y = max(8, int(viewport_pos.y()) - self.height() - 12)
            self.move(x, y)
        self.show()
        self.raise_()
