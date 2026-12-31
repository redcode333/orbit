"""The bar at the top of the screen and the panel that drops down out of it.

The panel is put in its full size at once and uncovered from the pill outwards, so what is in it
never reflows while it moves. It has no frame of its own: it is moved by the empty part of its
header and resized by its very edge.
"""

import math
import time
from collections.abc import Callable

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
    QContextMenuEvent,
    QCursor,
    QGuiApplication,
    QImage,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QRegion,
)
from PySide6.QtWidgets import QMenu, QVBoxLayout, QWidget

from desktop.art import icon, planet

BLACK = QColor("#111214")
# The closed bar, and how near the top of the screen it is pulled flush.
WIDTH, HEIGHT = 224, 34
SNAP = 24
SUN = "#ffb648"
# How tall each sound bar stands when nothing is being said.
QUIET = (4, 8, 12, 8, 4)
# While words are being said the bar widens to hold them, and grows down for more lines.
WIDEST, MOST_LINES = 520, 4
ANSWER_LINES = 9
# The most room the picture of what was circled takes.
THUMB = (72, 48)
OPEN_MS, FOLD_MS = 420, 260
# How near the edge of the panel the mouse must be to resize it, and how tall its header is.
EDGE = 6
HEADER = 48
CORNER = 22.0
SMALLEST = (340, 480)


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


def bar_shape(width: float, height: float, docked: bool) -> QPainterPath:
    """Stuck to the top edge it is flat above and round below; away from it, round all over."""
    round_ = min(height / 2, CORNER)
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    path.addRoundedRect(QRectF(0, 0, width, height), round_, round_)
    if docked:
        path.addRect(QRectF(0, 0, width, round_))
    return path.simplified()


def docked(top: int, at: QPoint) -> bool:
    screen = QGuiApplication.screenAt(at) or QGuiApplication.primaryScreen()
    return top <= screen.availableGeometry().top() + SNAP


class Pill(QWidget):
    """Closed, Orbit is a small black bar: its planet, and sound bars that move while it listens.
    Click to open, drag to move, right-click for the rest."""

    def __init__(self) -> None:
        super().__init__()
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        # It never takes the keyboard from the app you are in.
        flags |= Qt.WindowType.WindowDoesNotAcceptFocus
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowFlags(Qt.WindowType.Window | flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Orbit")
        self.setWindowIcon(icon())
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(WIDTH, HEIGHT)
        self.clicked = lambda: None
        self.cancelled = lambda: None
        # A small copy of what was circled.
        self.picture: QImage | None = None
        self.listening = False
        self.words = ""
        self._lines: list[str] = []
        self._pressed: QPoint | None = None
        self.menu = QMenu(self)
        self.menu.addAction("Minimise", self.showMinimized)
        self.menu.addAction("Close Orbit", QGuiApplication.quit)
        screen = QGuiApplication.primaryScreen().availableGeometry()
        saved = settings().value("pill")
        middle = QPoint(screen.center().x(), screen.top())
        self.rest_at(saved if isinstance(saved, QPoint) else middle)
        self._moon = QTimer(self)
        self._moon.timeout.connect(self.update)
        self._moon.start(40)

    def rest_at(self, middle: QPoint) -> None:
        box = on_screen(QRect(middle.x() - WIDTH // 2, middle.y(), WIDTH, HEIGHT))
        if docked(box.y(), box.center()):
            screen = QGuiApplication.screenAt(box.center()) or QGuiApplication.primaryScreen()
            box.moveTop(screen.availableGeometry().top())
        self.move(box.topLeft())
        self.middle = QPoint(box.x() + WIDTH // 2, box.y())
        settings().setValue("pill", self.middle)

    def say(self, words: str, answer: bool = False) -> None:
        """Show what is being said, sized to fit. No words puts the bar back as it was.
        While you talk the newest words are kept; of an answer, its beginning."""
        if words == self.words:
            return
        self.words = words
        metrics = self.fontMetrics()
        room = WIDEST - 110
        lines: list[str] = []
        for part in words.split("\n"):
            fresh = True
            for word in part.split():
                if not fresh and metrics.horizontalAdvance(f"{lines[-1]} {word}") <= room:
                    lines[-1] += f" {word}"
                else:
                    lines.append(word)
                    fresh = False
        most = ANSWER_LINES if answer else MOST_LINES
        if len(lines) > most:
            if answer:
                lines = [*lines[: most - 1], lines[most - 1] + " \u2026"]
            else:
                lines = lines[-most:]
                lines[0] = "\u2026 " + lines[0]
        self._lines = lines
        self._fit()

    def show_picture(self, picture: QImage | None) -> None:
        self.picture = picture
        self._fit()

    def _left(self) -> int:
        """Where the words begin: after the planet, or after the picture."""
        return 56 if self.picture is None else THUMB[0] + 24

    def _fit(self) -> None:
        metrics = self.fontMetrics()
        longest = max((metrics.horizontalAdvance(line) for line in self._lines), default=0)
        width = max(WIDTH, min(WIDEST, longest + self._left() + 54))
        height = max(HEIGHT, len(self._lines) * metrics.lineSpacing() + 16)
        if self.picture is not None:
            height = max(height, THUMB[1] + 10)
        box = QRect(self.middle.x() - width // 2, self.y(), width, height)
        self.setFixedSize(width, height)
        self.move(on_screen(box).topLeft())
        self.update()

    def bars(self) -> list[float]:
        if not self.listening:
            return [float(tall) for tall in QUIET]
        now = time.monotonic() * 9
        return [6 + 14 * abs(math.sin(now + place * 1.3)) for place in range(len(QUIET))]

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        up = docked(self.y(), self.geometry().center())
        wide, high = self.width(), self.height()
        painter.fillPath(bar_shape(wide, high, up), BLACK)
        if self.picture is None:
            planet(painter, QRectF(10, 2, 30, 30), time.monotonic() * 1.1)
        else:
            keep = Qt.AspectRatioMode.KeepAspectRatio
            smooth = Qt.TransformationMode.SmoothTransformation
            small = self.picture.scaled(*THUMB, keep, smooth)
            painter.drawImage(QPoint(12, (high - small.height()) // 2), small)
            # The cross that throws it away.
            painter.setBrush(QColor("#111214"))
            painter.drawEllipse(QRectF(1, 0, 14, 14))
            painter.setPen(QColor("#ffffff"))
            painter.drawText(QRectF(1, 0, 14, 13), Qt.AlignmentFlag.AlignCenter, "\u00d7")
            painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(SUN))
        for place, tall in enumerate(self.bars()):
            at = QRectF(wide - 44 + place * 6, (HEIGHT - tall) / 2, 3, tall)
            painter.drawRoundedRect(at, 1.5, 1.5)
        painter.setPen(QColor("#ffffff"))
        space = self.fontMetrics().lineSpacing()
        for number, line in enumerate(self._lines):
            top = 8 + number * space
            painter.drawText(
                QRectF(self._left(), top, wide - self._left() - 52, space),
                Qt.AlignmentFlag.AlignLeft,
                line,
            )
        painter.end()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        self.menu.popup(event.globalPos())

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._pressed is None:
            return
        to = event.globalPosition().toPoint() - self._pressed
        dragging = self.cursor().shape() == Qt.CursorShape.ClosedHandCursor
        if dragging or (to - self.pos()).manhattanLength() > 4:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.move(to)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._pressed is None:
            return
        self._pressed = None
        if self.cursor().shape() == Qt.CursorShape.ClosedHandCursor:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.rest_at(QPoint(self.x() + self.width() // 2, self.y()))
        elif self.picture is not None and event.position().x() < 24 and event.position().y() < 24:
            self.cancelled()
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
        # See-through, so that the page's round corners are smooth and show what is behind.
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumSize(*SMALLEST)
        self.view = view
        # Where the header's buttons begin, as the page last said.
        self.header_end = 120.0
        self._pointing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(view)
        app = QGuiApplication.instance()
        assert app is not None
        app.installEventFilter(self)

    def size_wanted(self) -> tuple[int, int]:
        saved = settings().value("panel size")
        if isinstance(saved, QSize):
            return saved.width(), saved.height()
        room = QGuiApplication.primaryScreen().availableGeometry().height()
        return 400, min(620, room - 40)

    def place(self, under: QRect) -> QRect:
        """Hanging from where the pill is, at the size it was last left."""
        width, height = self.size_wanted()
        return on_screen(QRect(under.center().x() - width // 2, under.top(), width, height))

    def remember(self) -> None:
        settings().setValue("panel size", self.size())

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


class Island(QObject):
    """Folded it is the pill; open it is the panel."""

    def __init__(self, view: QWidget) -> None:
        super().__init__()
        self.pill = Pill()
        self.frame = Frame(view)
        self.open = False
        self.docked = True
        self.opening = lambda: None
        self._narrow = 400
        self.dock_changed: Callable[[], None] = lambda: None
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
        if not self.open:
            self.opening()
            self.pill.say("")
            self.pill.show_picture(None)
        if self.open:
            self.frame.showNormal()
            self.frame.raise_()
            self.frame.activateWindow()
            return
        self.open = True
        start = self.pill.geometry()
        target = self.frame.place(start)
        self.frame.setGeometry(target)
        self.dock()
        self._move(start.translated(-target.topLeft()), opening=True)
        self.frame.show()
        self.frame.raise_()
        self.frame.activateWindow()
        self.pill.hide()
        # Putting the panel on screen takes a moment, which would swallow the start of the movement.
        QTimer.singleShot(60, self.run.start)

    def dock(self) -> None:
        """A panel that touches the top is flat there, like the bar it came from."""
        now = docked(self.frame.y(), self.frame.geometry().center())
        if now != self.docked:
            self.docked = now
            self.dock_changed()

    def widen(self, wide: bool) -> None:
        """Room to stand several answers side by side, and back again after."""
        now = self.frame.geometry()
        if wide:
            self._narrow = now.width()
        width = 960 if wide else self._narrow
        box = QRect(now.center().x() - width // 2, now.y(), width, now.height())
        self.frame.setGeometry(on_screen(box))

    def fold(self) -> None:
        if not self.open or self.busy():
            return
        self.open = False
        if self.frame.width() > 700:
            self.widen(False)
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
        corner = mix(HEIGHT / 2, CORNER)
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.WindingFill)
        path.addRoundedRect(self.shape, corner, corner)
        if self.docked:
            path.addRect(QRectF(self.shape.x(), self.shape.y(), self.shape.width(), corner))
        path = path.simplified()
        self.frame.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def _arrived(self) -> None:
        if self.open:
            self.frame.clearMask()
        else:
            self.frame.hide()
            self.frame.clearMask()
            self.pill.show()
