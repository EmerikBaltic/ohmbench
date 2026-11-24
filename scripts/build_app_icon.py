"""Build rasterized PNG and multi-size Windows ICO assets from ohmbench.svg."""

from __future__ import annotations

import os
from pathlib import Path
import struct
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer


ICO_SIZES: tuple[int, ...] = (16, 24, 32, 48, 64, 128, 256)


def _render_svg_to_image(renderer: QSvgRenderer, size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter)
    painter.end()
    return img


def _image_to_png_bytes(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not img.save(buf, "PNG"):
        raise RuntimeError("Failed to encode QImage to PNG bytes.")
    buf.close()
    return bytes(ba)


def write_multi_size_ico(frames: list[tuple[int, bytes]], out_path: Path) -> None:
    """Write a standard Windows .ico container embedding PNG-encoded icon frames."""
    count = len(frames)
    header = struct.pack("<HHH", 0, 1, count)
    offset = 6 + 16 * count
    entries: list[bytes] = []
    payloads: list[bytes] = []
    for size, png_data in frames:
        dim = 0 if size >= 256 else size
        entry = struct.pack(
            "<BBBBHHII",
            dim,
            dim,
            0,
            0,
            1,
            32,
            len(png_data),
            offset,
        )
        entries.append(entry)
        payloads.append(png_data)
        offset += len(png_data)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(header + b"".join(entries) + b"".join(payloads))


def build_icons(repo_root: Path | None = None) -> tuple[Path, Path]:
    if repo_root is None:
        repo_root = Path(__file__).resolve().parents[1]
    icons_dir = repo_root / "src" / "circuitsim" / "resources" / "icons"
    svg_path = icons_dir / "ohmbench.svg"
    if not svg_path.exists():
        raise FileNotFoundError(f"Missing vector source: {svg_path}")

    app = QGuiApplication.instance()
    if app is None:
        app = QGuiApplication(sys.argv[:1])

    renderer = QSvgRenderer(str(svg_path))
    if not renderer.isValid():
        raise RuntimeError(f"Invalid SVG icon: {svg_path}")

    frames: list[tuple[int, bytes]] = []
    png_256_path = icons_dir / "ohmbench_256.png"
    for sz in ICO_SIZES:
        img = _render_svg_to_image(renderer, sz)
        png_bytes = _image_to_png_bytes(img)
        frames.append((sz, png_bytes))
        if sz == 256:
            png_256_path.write_bytes(png_bytes)

    ico_path = icons_dir / "ohmbench.ico"
    write_multi_size_ico(frames, ico_path)
    return png_256_path, ico_path


def main() -> int:
    png_path, ico_path = build_icons()
    print(f"Built {png_path} and {ico_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
