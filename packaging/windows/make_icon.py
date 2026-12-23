"""gearshift.svg -> build/windows/gearshift.ico, with a sharp picture for every size."""
import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

app = QGuiApplication([])
svg = QSvgRenderer("gearshift/gui/gearshift.svg")
if not svg.isValid():
    raise SystemExit("Could not load Gearshift's icon")
pictures = []
for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
    image = QImage(size, size, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    svg.render(painter)
    painter.end()
    png = QBuffer()
    png.open(QBuffer.WriteOnly)
    image.save(png, "PNG")
    pictures.append((size, bytes(png.data())))
header, body, offset = struct.pack("<HHH", 0, 1, len(pictures)), b"", 6 + 16 * len(pictures)
for size, png in pictures:
    header += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset + len(body))
    body += png
out = Path("build/windows/gearshift.ico")
out.parent.mkdir(parents=True, exist_ok=True)
out.write_bytes(header + body)
