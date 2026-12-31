"""The pill at the top of the screen and the panel that drops down out of it.

The panel is put in its full size at once and uncovered from the pill outwards, so what is in it
never reflows while it moves. It has no frame of its own: it is moved by the empty part of its
header and resized by its very edge.
"""

import ctypes
import sys
import time

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QRect,
    QRectF,
    QSettings,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QEnterEvent,
    QFont,
    QGuiApplication,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QRegion,
)
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from desktop.art import icon, planet

NAVY = QColor("#211d49")
PILL_HEIGHT = 48
NARROW, WIDE = 132, 186
OPEN_MS, FOLD_MS = 420, 260
# How near the edge of the panel the mouse must be to resize it, and how tall its header is.
EDGE = 6
HEADER = 48
CORNER = 18.0
SMALLEST = (340, 480)
BUTTON = """
QPushButton { background: transparent; color: #c9c6ef; border: 0; border-radius: 12px;
    font: bold 15px; }
QPushButton:hover { background: #312c62; color: #ffffff; }
"""


def settings() -> QSettings:
    return QSettings("Orbit", "Desktop")


def on_screen(box: QRect) -> QRect:
    """A remembered place is brought back if the screen it was on has gone or shrunk."""
    screen = QGuiApplication.screenAt(box.center()) or QGuiApplication.primaryScreen()
    room = screen.availableGeometry()
    width, height = min(box.width(), room.width()), min(box.height(), room.height())
    x = max(room.left(), min(box.x(), room.right() - width + 1))
    y = max(room.top(), min(box.y(), room.bottom() - height + 1))
    return QRect(x, y, width, height)


def button(parent: QWidget, text: str, tip: str) -> QPushButton:
    made = QPushButton(text, parent)
    made.setToolTip(tip)
    made.setFixedSize(24, 24)
    made.setStyleSheet(BUTTON)
    made.setCursor(Qt.CursorShape.PointingHandCursor)
    return made


class Pill(QWidget):
    """Rests at the top of the screen. Click to open, drag to move."""

    def __init__(self) -> None:
        super().__init__()
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(Qt.WindowType.Window | flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Orbit")
        self.setWindowIcon(icon())
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Orbit. Tap Ctrl + Shift to talk. Hold them and circle to ask.")
        self.clicked = lambda: None
        self._pressed: QPoint | None = None
        self.minimise = button(self, "\u2013", "Minimise")
        self.close_app = button(self, "\u00d7", "Close Orbit")
        self.minimise.clicked.connect(self.showMinimized)
        self.close_app.clicked.connect(QGuiApplication.quit)
        screen = QGuiApplication.primaryScreen().availableGeometry()
        middle = QPoint(screen.center().x(), screen.top() + 6)
        saved = settings().value("pill")
        self.middle = saved if isinstance(saved, QPoint) else middle
        self._grow = QVariantAnimation(self)
        self._grow.setDuration(220)
        self._grow.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._grow.valueChanged.connect(self._width)
        self._width(NARROW)
        self._moon = QTimer(self)
        self._moon.timeout.connect(self.update)
        self._moon.start(40)

    def rest_at(self, middle: QPoint) -> None:
        self.middle = middle
        self._width(NARROW)
        self.middle = QPoint(self.x() + self.width() // 2, self.y())
        settings().setValue("pill", self.middle)

    def _width(self, width: int) -> None:
        box = QRect(self.middle.x() - width // 2, self.middle.y(), width, PILL_HEIGHT)
        self.setGeometry(on_screen(box))
        shown = width > (NARROW + WIDE) // 2
        for place, part in ((60, self.minimise), (32, self.close_app)):
            part.move(width - place, 12)
            part.setVisible(shown)

    def _to(self, width: int) -> None:
        if self._pressed is not None:
            return  # being dragged: changing width now would make it jump
        self._grow.stop()
        self._grow.setStartValue(self.width())
        self._grow.setEndValue(width)
        self._grow.start()

    def enterEvent(self, event: QEnterEvent) -> None:
        self._to(WIDE)

    def leaveEvent(self, event: QEvent) -> None:
        self._to(NARROW)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(NAVY)
        painter.drawRoundedRect(QRectF(self.rect()), PILL_HEIGHT / 2, PILL_HEIGHT / 2)
        planet(painter, QRectF(8, 2, 44, 44), time.monotonic() * 1.1)
        font = QFont("Segoe UI")
        font.setPixelSize(16)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(QRect(60, 0, 60, PILL_HEIGHT), Qt.AlignmentFlag.AlignVCenter, "Orbit")
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._grow.stop()
            self._pressed = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._pressed is None:
            return
        to = event.globalPosition().toPoint() - self._pressed
        if (to - self.pos()).manhattanLength() > 4 or self.cursor().shape() == (
            Qt.CursorShape.ClosedHandCursor
        ):
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.move(to)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._pressed is None:
            return
        self._pressed = None
        if self.cursor().shape() == Qt.CursorShape.ClosedHandCursor:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.move(on_screen(self.geometry()).topLeft())
            self.middle = QPoint(self.x() + self.width() // 2, self.y())
            settings().setValue("pill", self.middle)
        else:
            self.clicked()


def zone(x: float, y: float, width: int, height: int, header_end: float) -> Qt.Edge | str:
    """What a press at this place on the panel does: resize by these edges, "move", or "" for the
    page's own business. `header_end` is where the header's buttons begin."""
    edges = Qt.Edge(0)
    if x <= EDGE:
        edges |= Qt.Edge.LeftEdge
    if x >= width - EDGE:
        edges |= Qt.Edge.RightEdge
    if y <= EDGE:
        edges |= Qt.Edge.TopEdge
    if y >= height - EDGE:
        edges |= Qt.Edge.BottomEdge
    if edges:
        return edges
    return "move" if y <= HEADER and x < header_end else ""


def cursor_for(edges: Qt.Edge) -> Qt.CursorShape:
    left, right = bool(edges & Qt.Edge.LeftEdge), bool(edges & Qt.Edge.RightEdge)
    high, low = bool(edges & Qt.Edge.TopEdge), bool(edges & Qt.Edge.BottomEdge)
    if (left and low) or (right and high):
        return Qt.CursorShape.SizeBDiagCursor
    if (right and low) or (left and high):
        return Qt.CursorShape.SizeFDiagCursor
    return Qt.CursorShape.SizeHorCursor if left or right else Qt.CursorShape.SizeVerCursor


class Frame(QWidget):
    """The open panel. The page fills it to the edge."""

    def __init__(self, view: QWidget) -> None:
        super().__init__()
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(Qt.WindowType.Window | flags)
        self.setWindowTitle("Orbit")
        self.setWindowIcon(icon())
        self.setStyleSheet(f"Frame {{ background: {NAVY.name()}; }}")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setMinimumSize(*SMALLEST)
        self.view = view
        # Where the header's buttons begin, as the page last said.
        self.header_end = 120.0
        self._pointing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(view)
        _soft_corners(self)
        app = QGuiApplication.instance()
        assert app is not None
        app.installEventFilter(self)

    def size_wanted(self) -> tuple[int, int]:
        saved = settings().value("size")
        if isinstance(saved, QSize):
            return saved.width(), saved.height()
        room = QGuiApplication.primaryScreen().availableGeometry().height()
        return 400, min(720, room - 40)

    def place(self, under: QRect) -> QRect:
        """Hanging from where the pill is, at the size it was last left."""
        width, height = self.size_wanted()
        return on_screen(QRect(under.center().x() - width // 2, under.top(), width, height))

    def remember(self) -> None:
        settings().setValue("size", self.size())

    def _point(self, shape: Qt.CursorShape | None) -> None:
        if self._pointing:
            QGuiApplication.restoreOverrideCursor()
        if shape is not None:
            QGuiApplication.setOverrideCursor(QCursor(shape))
        self._pointing = shape is not None

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        # The page covers the whole panel, so its mouse events are looked at on their way in.
        kind = event.type()
        if not isinstance(watched, QWidget) or watched.window() is not self:
            return False
        if kind == QEvent.Type.Leave and watched is self:
            self._point(None)
        if not isinstance(event, QMouseEvent) or event.buttons() & Qt.MouseButton.RightButton:
            return False
        at = self.mapFromGlobal(event.globalPosition().toPoint())
        found = zone(at.x(), at.y(), self.width(), self.height(), self.header_end)
        if kind == QEvent.Type.MouseMove and not event.buttons():
            self._point(cursor_for(found) if isinstance(found, Qt.Edge) else None)
        if kind != QEvent.Type.MouseButtonPress or event.button() != Qt.MouseButton.LeftButton:
            return False
        if isinstance(found, Qt.Edge):
            self.windowHandle().startSystemResize(found)
            return True
        if found == "move":
            self.windowHandle().startSystemMove()
            return True
        return False


def _soft_corners(window: QWidget) -> None:
    if sys.platform == "win32":
        # Round corners, and a quiet edge in the panel's own colour. Older Windows ignores both.
        handle = ctypes.c_void_p(int(window.winId()))
        for attribute, value in ((33, 2), (34, 0x00622C31)):
            wish = ctypes.c_int(value)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, attribute, ctypes.byref(wish), 4)


class Island(QObject):
    """Folded it is the pill; open it is the panel."""

    def __init__(self, view: QWidget) -> None:
        super().__init__()
        self.pill = Pill()
        self.frame = Frame(view)
        self.open = False
        self.shape = QRectF()
        self._pill = QRectF()
        self.run = QVariantAnimation(self)
        self.run.valueChanged.connect(self._step)
        self.run.finished.connect(self._arrived)
        self.pill.clicked = self.unfold
        self.pill.show()

    def busy(self) -> bool:
        running = self.run.state() == QAbstractAnimation.State.Running
        return running or (self.open and not self.frame.mask().isEmpty())

    def unfold(self) -> None:
        if self.open:
            self.frame.showNormal()
            self.frame.raise_()
            self.frame.activateWindow()
            return
        self.open = True
        start = self.pill.geometry()
        target = self.frame.place(start)
        self.frame.setGeometry(target)
        self._move(start.translated(-target.topLeft()), opening=True)
        self.frame.show()
        self.frame.raise_()
        self.frame.activateWindow()
        self.pill.hide()
        # Putting the panel on screen takes a moment, which would swallow the start of the movement.
        QTimer.singleShot(60, self.run.start)

    def fold(self) -> None:
        if not self.open or self.busy():
            return
        self.open = False
        self.frame.remember()
        # The pill goes to where the panel is now, so that it drops down from there next time.
        box = self.frame.geometry()
        self.pill.rest_at(QPoint(box.center().x(), box.top()))
        self._move(self.pill.geometry().translated(-box.topLeft()), opening=False)

    def _move(self, pill: QRect, opening: bool) -> None:
        self._pill = QRectF(pill)
        self.run.stop()
        self.run.setDuration(OPEN_MS if opening else FOLD_MS)
        curve = QEasingCurve.Type.OutCubic if opening else QEasingCurve.Type.InOutCubic
        self.run.setEasingCurve(QEasingCurve(curve))
        self.run.setStartValue(0.0 if opening else 1.0)
        self.run.setEndValue(1.0 if opening else 0.0)
        self._step(0.0 if opening else 1.0)
        if not opening:
            self.run.start()

    def _step(self, part: float) -> None:
        a, b = self._pill, QRectF(self.frame.rect())

        def mix(x: float, y: float) -> float:
            return x + (y - x) * part

        self.shape = QRectF(
            mix(a.x(), b.x()),
            mix(a.y(), b.y()),
            mix(a.width(), b.width()),
            mix(a.height(), b.height()),
        )
        corner = mix(PILL_HEIGHT / 2, CORNER)
        path = QPainterPath()
        path.addRoundedRect(self.shape, corner, corner)
        self.frame.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def _arrived(self) -> None:
        if self.open:
            self.frame.clearMask()
        else:
            self.frame.hide()
            self.frame.clearMask()
            self.pill.show()
