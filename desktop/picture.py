"""Cut out what was circled. Everything outside the line is painted over before it goes anywhere."""

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPolygonF

LONGEST = 1600


def circled(shot: QImage, line: list[tuple[float, float]]) -> QImage:
    """`line` is in the shot's own pixels."""
    source = QImage(shot)
    source.setDevicePixelRatio(1)
    out = QImage(source.size(), QImage.Format.Format_RGB32)
    out.fill(QColor("white"))
    path = QPainterPath()
    path.addPolygon(QPolygonF([QPointF(x, y) for x, y in line]))
    path.closeSubpath()
    path.setFillRule(Qt.FillRule.WindingFill)
    painter = QPainter(out)
    painter.setClipPath(path)
    painter.drawImage(0, 0, source)
    painter.end()
    if max(out.width(), out.height()) > LONGEST:
        keep = Qt.AspectRatioMode.KeepAspectRatio
        smooth = Qt.TransformationMode.SmoothTransformation
        out = out.scaled(LONGEST, LONGEST, keep, smooth)
    return out


def png(image: QImage) -> bytes:
    """In memory only: a picture of the screen is never written to disk."""
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")  # pyright: ignore[reportCallIssue, reportArgumentType]
    return bytes(data.data())
