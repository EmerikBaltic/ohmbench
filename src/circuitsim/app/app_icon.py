"""Application icon loading helpers for Ohmbench."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


def get_icons_dir() -> Path:
    """Return the packaged icons resource directory."""
    return Path(__file__).resolve().parents[1] / "resources" / "icons"


def get_app_icon_paths() -> dict[str, Path]:
    """Return paths for the vector SVG, 256px PNG, and multi-size ICO assets."""
    icons_dir = get_icons_dir()
    return {
        "svg": icons_dir / "ohmbench.svg",
        "png": icons_dir / "ohmbench_256.png",
        "ico": icons_dir / "ohmbench.ico",
    }


def load_app_icon() -> QIcon:
    """Load the Ohmbench `QIcon`, preferring multi-size `.ico` with PNG/SVG fallbacks."""
    paths = get_app_icon_paths()
    icon = QIcon()
    if paths["ico"].is_file():
        ico_icon = QIcon(str(paths["ico"]))
        if not ico_icon.isNull():
            icon = ico_icon
    if paths["png"].is_file():
        icon.addFile(str(paths["png"]))
    if icon.isNull() and paths["svg"].is_file():
        icon.addFile(str(paths["svg"]))
    return icon


def load_app_pixmap(size: int = 64) -> QPixmap:
    """Render a crisp HiDPI `QPixmap` of the Ohmbench emblem at `size` logical pixels."""
    paths = get_app_icon_paths()
    if paths["svg"].is_file():
        renderer = QSvgRenderer(str(paths["svg"]))
        if renderer.isValid():
            pm = QPixmap(size, size)
            pm.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pm)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            renderer.render(painter)
            painter.end()
            return pm
    if paths["png"].is_file():
        pm = QPixmap(str(paths["png"]))
        if not pm.isNull():
            return pm.scaled(
                size,
                size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
    return load_app_icon().pixmap(size, size)
