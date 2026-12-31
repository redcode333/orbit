"""The pill at the top of the screen, the panel it grows into, and the movement between them.

The growing is a plain rounded shape painted in the panel's own colour, so it stays smooth; the
panel fades in once the shape has arrived.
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
    QPropertyAnimation,
    QRect,
    QRectF,
    QSettings,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QColor,
    QEnterEvent,
    QFont,
    QGuiApplication,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QResizeEvent,
)
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from desktop.art import icon, planet

NAVY = QColor("#211d49")
RADIUS = 22.0
PILL_HEIGHT = 48
NARROW, WIDE = 132, 186
OPEN_MS, FOLD_MS, FADE_MS = 380, 260, 130
# Around the panel: what is grabbed to resize it.
EDGE = 6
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


class Bar(QWidget):
    """The strip above the panel: drag it to move the window."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setFixedHeight(22)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 0, 0, 0)
        row.addStretch()
        self.fold = button(self, "\u2013", "Fold back to the top")
        self.close_app = button(self, "\u00d7", "Close Orbit")
        self.close_app.clicked.connect(QGuiApplication.quit)
        for part in (self.fold, self.close_app):
            row.addWidget(part)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#4b4491"))
        painter.drawRoundedRect(QRectF(self.width() / 2 - 22, 8, 44, 5), 2.5, 2.5)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.window().windowHandle().startSystemMove()


class Frame(QWidget):
    """The open panel: moved by its top strip, resized by any edge or corner."""

    def __init__(self, view: QWidget) -> None:
        super().__init__()
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(Qt.WindowType.Window | flags)
        self.setWindowTitle("Orbit")
        self.setWindowIcon(icon())
        self.setStyleSheet(f"Frame {{ background: {NAVY.name()}; }}")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setMouseTracking(True)
        self.setMinimumSize(*SMALLEST)
        self.bar = Bar(self)
        self.view = view
        layout = QVBoxLayout(self)
        layout.setContentsMargins(EDGE, EDGE, EDGE, EDGE)
        layout.setSpacing(0)
        layout.addWidget(self.bar)
        layout.addWidget(view, 1)
        _round_corners(self)

    def place(self, under: QRect) -> QRect:
        """Where the panel was last left, or else just under the pill."""
        saved = settings().value("panel")
        if isinstance(saved, QRect):
            return on_screen(saved)
        room = QGuiApplication.primaryScreen().availableGeometry().height()
        box = QRect(under.center().x() - 210, under.top(), 420, min(760, room - 40))
        return on_screen(box)

    def remember(self) -> None:
        settings().setValue("panel", self.geometry())

    def _edges(self, at: QPoint) -> Qt.Edge:
        edges = Qt.Edge(0)
        if at.x() <= EDGE * 2:
            edges |= Qt.Edge.LeftEdge
        if at.x() >= self.width() - EDGE * 2:
            edges |= Qt.Edge.RightEdge
        if at.y() >= self.height() - EDGE * 2:
            edges |= Qt.Edge.BottomEdge
        if at.y() <= EDGE:
            edges |= Qt.Edge.TopEdge
        return edges

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        edges = self._edges(event.position().toPoint())
        left, right = bool(edges & Qt.Edge.LeftEdge), bool(edges & Qt.Edge.RightEdge)
        low, high = bool(edges & Qt.Edge.BottomEdge), bool(edges & Qt.Edge.TopEdge)
        if (left and low) or (right and high):
            shape = Qt.CursorShape.SizeBDiagCursor
        elif (right and low) or (left and high):
            shape = Qt.CursorShape.SizeFDiagCursor
        elif left or right:
            shape = Qt.CursorShape.SizeHorCursor
        elif low or high:
            shape = Qt.CursorShape.SizeVerCursor
        else:
            shape = Qt.CursorShape.ArrowCursor
        self.setCursor(shape)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        edges = self._edges(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and edges:
            self.windowHandle().startSystemResize(edges)

    def resizeEvent(self, event: QResizeEvent) -> None:
        self.update()


def _round_corners(window: QWidget) -> None:
    if sys.platform == "win32":
        # DWMWA_WINDOW_CORNER_PREFERENCE = round. Older Windows ignores it.
        wish = ctypes.c_int(2)
        handle = ctypes.c_void_p(int(window.winId()))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, 33, ctypes.byref(wish), 4)


class Morph(QWidget):
    """A shape that grows from the pill to the panel, or shrinks back. Clicks pass through."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.shape_now = QRectF()
        self._small = QRectF()
        self._big = QRectF()
        self.run = QVariantAnimation(self)
        self.run.valueChanged.connect(self._step)

    def go(self, start: QRect, end: QRect, opening: bool) -> None:
        room = start.united(end).adjusted(-40, -40, 40, 40)
        self.setGeometry(room)
        origin = room.topLeft()
        first, last = QRectF(start.translated(-origin)), QRectF(end.translated(-origin))
        self._small, self._big = (first, last) if opening else (last, first)
        curve = QEasingCurve(QEasingCurve.Type.OutBack if opening else QEasingCurve.Type.InOutCubic)
        curve.setOvershoot(0.9)
        self.run.stop()
        self.run.setDuration(OPEN_MS if opening else FOLD_MS)
        self.run.setEasingCurve(curve)
        self.run.setStartValue(0.0 if opening else 1.0)
        self.run.setEndValue(1.0 if opening else 0.0)
        self._step(0.0 if opening else 1.0)
        self.show()
        self.run.start()

    def _step(self, part: float) -> None:
        a, b = self._small, self._big

        def mix(x: float, y: float) -> float:
            return x + (y - x) * part

        self.shape_now = QRectF(
            mix(a.x(), b.x()),
            mix(a.y(), b.y()),
            mix(a.width(), b.width()),
            mix(a.height(), b.height()),
        )
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(NAVY)
        round_ = max(RADIUS, min(self.shape_now.height() / 2, PILL_HEIGHT / 2))
        painter.drawRoundedRect(self.shape_now, round_, round_)
        painter.end()


class Island(QObject):
    """Folded it is the pill; open it is the panel."""

    def __init__(self, view: QWidget) -> None:
        super().__init__()
        self.pill = Pill()
        self.frame = Frame(view)
        self.morph = Morph()
        self.open = False
        self._fade = QPropertyAnimation(self.frame, b"windowOpacity", self)
        self._fade.setDuration(FADE_MS)
        self.pill.clicked = self.unfold
        self.frame.bar.fold.clicked.connect(self.fold)
        self.morph.run.finished.connect(self._arrived)
        self._fade.finished.connect(self._faded)
        self.pill.show()

    def busy(self) -> bool:
        running = QAbstractAnimation.State.Running
        return self.morph.run.state() == running or self._fade.state() == running

    def unfold(self) -> None:
        if self.open:
            self.frame.showNormal()
            self.frame.raise_()
            self.frame.activateWindow()
            return
        self.open = True
        start = self.pill.geometry()
        target = self.frame.place(start)
        self._fade.stop()
        self.frame.setGeometry(target)
        self.morph.go(start, target, opening=True)
        self.pill.hide()

    def fold(self) -> None:
        if not self.open or self.busy():
            return
        self.open = False
        self.frame.remember()
        # The shape goes in behind the panel, then the panel fades away over it.
        box = self.frame.geometry()
        self.morph.go(box, box, opening=True)
        self.morph.run.stop()
        self.morph.shape_now = QRectF(box.translated(-self.morph.pos()))
        self.frame.raise_()
        self._fade_to(0.0)

    def _fade_to(self, opacity: float) -> None:
        self._fade.stop()
        self._fade.setStartValue(self.frame.windowOpacity())
        self._fade.setEndValue(opacity)
        self._fade.start()

    def _arrived(self) -> None:
        if self.open:
            self.frame.setWindowOpacity(0.0)
            self.frame.show()
            self.frame.raise_()
            self.frame.activateWindow()
            self._fade_to(1.0)
        else:
            self.morph.hide()
            self.pill.show()

    def _faded(self) -> None:
        if self.open:
            self.morph.hide()
        else:
            self.frame.hide()
            self.morph.go(self.frame.geometry(), self.pill.geometry(), opening=False)
