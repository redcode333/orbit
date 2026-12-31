"""The planet, drawn from the same shapes as the panel's, with its small moon going round."""

import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

PLANET = str(Path(__file__).with_name("planet.svg"))
# Where the moon rests when it is not going round: low on the ring, to the left.
RESTING = 3 * math.pi / 4


def planet(painter: QPainter, box: QRectF, moon: float = RESTING) -> None:
    QSvgRenderer(PLANET).render(painter, box)
    # The panel's own path for the moon, in the drawing's units.
    across, down = math.cos(moon), math.sin(moon)
    if down < 0 and abs(across) < 0.6:
        return  # behind the planet
    unit = box.width() / 56
    at = QPointF(across * 28, down * 6 - across * 6)
    size = 3.2 * (1 + down * 0.2)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#ffb648"))
    painter.drawEllipse(box.center() + at * unit, size * unit, size * unit)
    painter.restore()


def icon() -> QIcon:
    """Drawn at each size Windows asks for, so it is never a blurred blow-up."""
    made = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        image = QPixmap(size, size)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        planet(painter, QRectF(0, 0, size, size))
        painter.end()
        made.addPixmap(image)
    return made
