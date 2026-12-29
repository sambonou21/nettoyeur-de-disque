"""Generate assets/icon.ico (multi-size, PNG-compressed entries) and icon.png."""
from __future__ import annotations

import os
import struct
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication

SIZES = (16, 24, 32, 48, 64, 128, 256)


def render(size: int) -> QImage:
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    s = size / 256.0

    # Rounded dark tile with subtle vertical gradient
    tile = QPainterPath()
    tile.addRoundedRect(QRectF(8 * s, 8 * s, 240 * s, 240 * s), 56 * s, 56 * s)
    grad = QLinearGradient(0, 0, 0, 256 * s)
    grad.setColorAt(0.0, QColor("#16283c"))
    grad.setColorAt(1.0, QColor("#070e17"))
    p.fillPath(tile, grad)
    p.setPen(QPen(QColor("#2c4a66"), max(1.0, 4 * s)))
    p.drawPath(tile)

    # Drive body (rounded white/light rectangle)
    body = QRectF(48 * s, 86 * s, 160 * s, 62 * s)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#e8f1fa"))
    p.drawRoundedRect(body, 14 * s, 14 * s)

    # Drive slot line
    p.setBrush(QColor("#0b1624"))
    p.drawRoundedRect(QRectF(64 * s, 104 * s, 106 * s, 8 * s), 4 * s, 4 * s)
    # LED
    p.setBrush(QColor("#39d353"))
    p.drawEllipse(QPointF(182 * s, 108 * s), 6 * s, 6 * s)

    # Green progress / clean bar beneath
    p.setBrush(QColor("#1d3a22"))
    p.drawRoundedRect(QRectF(48 * s, 166 * s, 160 * s, 18 * s), 9 * s, 9 * s)
    p.setBrush(QColor("#b8ff3c"))
    p.drawRoundedRect(QRectF(48 * s, 166 * s, 108 * s, 18 * s), 9 * s, 9 * s)

    # Small sparkle / check mark
    pen = QPen(QColor("#b8ff3c"), max(2.0, 10 * s), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawLine(QPointF(86 * s, 46 * s), QPointF(99 * s, 59 * s))
    p.drawLine(QPointF(99 * s, 59 * s), QPointF(126 * s, 32 * s))
    p.end()
    return img


def png_bytes(img: QImage) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def main() -> int:
    _app = QApplication(sys.argv)
    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
    os.makedirs(out_dir, exist_ok=True)
    blobs = [png_bytes(render(size)) for size in SIZES]
    ico = os.path.join(out_dir, "icon.ico")
    header = struct.pack("<HHH", 0, 1, len(SIZES))
    offset = 6 + 16 * len(SIZES)
    entries = b""
    for size, blob in zip(SIZES, blobs):
        dim = 0 if size >= 256 else size
        entries += struct.pack(
            "<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset
        )
        offset += len(blob)
    with open(ico, "wb") as handle:
        handle.write(header + entries + b"".join(blobs))
    png_path = os.path.join(out_dir, "icon.png")
    with open(png_path, "wb") as handle:
        handle.write(blobs[-1])
    print("wrote", ico, os.path.getsize(ico), "bytes;", png_path, os.path.getsize(png_path), "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
