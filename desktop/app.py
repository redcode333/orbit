"""The windows: the planet, the panel, the fading line, and the preview before anything is sent."""

import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QDesktopServices,
    QGuiApplication,
    QIcon,
    QImage,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QScreen,
)
from PySide6.QtNetwork import QNetworkCookie
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEnginePermission,
    QWebEngineProfile,
    QWebEngineSettings,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from desktop import gesture, picture
from desktop.client import ADDRESS, Client, Refused, save_key, saved_key
from desktop.keys import held

PLANET = str(Path(__file__).with_name("planet.svg"))
FADE_SECONDS = 2.0
SIGN_IN_MS = 800
STYLE = """
QDialog { background: #211d49; }
QLabel { color: #ffffff; }
QLineEdit, QPlainTextEdit {
    background: #ffffff; color: #1d1941; border-radius: 10px; padding: 8px; }
QPushButton {
    background: #ffb648; color: #1d1941; border: 0; border-radius: 14px; padding: 8px 16px; }
QPushButton:disabled { background: #6d6894; }
"""


def icon() -> QIcon:
    image = QPixmap(64, 64)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    QSvgRenderer(PLANET).render(painter)
    painter.end()
    return QIcon(image)


class SignIn(QDialog):
    """Asked once. The key is checked, then kept by Windows."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Orbit: sign in")
        self.setStyleSheet(STYLE)
        self.client: Client | None = None
        self.cookies: dict[str, str] = {}
        self.address = QLineEdit(ADDRESS)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.said = QLabel("Paste your owner key. Windows keeps it for you.")
        go = QPushButton("Sign in")
        go.clicked.connect(self.check)
        layout = QVBoxLayout(self)
        for part in (QLabel("Orbit address"), self.address, self.said, self.key, go):
            layout.addWidget(part)
        self.resize(420, 180)

    def check(self) -> None:
        try:
            client = Client(self.address.text(), self.key.text().strip())
            self.cookies = client.sign_in()
        except Refused as error:
            self.said.setText(str(error))
            return
        save_key(self.key.text().strip())
        self.client = client
        self.accept()


def signed_in(address: str) -> tuple[Client, dict[str, str]] | None:
    if key := saved_key():
        client = Client(address, key)
        try:
            return client, client.sign_in()
        except Refused:
            pass
    dialog = SignIn()
    if dialog.exec() != QDialog.DialogCode.Accepted or dialog.client is None:
        return None
    return dialog.client, dialog.cookies


class Page(QWebEnginePage):
    """Only the Orbit site is shown here. Mail and other links open in their usual programs."""

    def __init__(self, profile: QWebEngineProfile, address: str, parent: QObject) -> None:
        super().__init__(profile, parent)
        self._home = QUrl(address)
        self.permissionRequested.connect(self._asked)

    def _ours(self, url: QUrl) -> bool:
        home = self._home
        return (url.scheme(), url.host(), url.port()) == (home.scheme(), home.host(), home.port())

    def _asked(self, wanted: QWebEnginePermission) -> None:
        microphone = QWebEnginePermission.PermissionType.MediaAudioCapture
        if wanted.permissionType() == microphone and self._ours(wanted.origin()):
            wanted.grant()
        else:
            wanted.deny()

    def acceptNavigationRequest(
        self, url: QUrl | str, type: QWebEnginePage.NavigationType, isMainFrame: bool
    ) -> bool:
        url = QUrl(url)
        if self._ours(url) or not isMainFrame:
            return True
        if url.scheme() in ("mailto", "https"):
            QDesktopServices.openUrl(url)
        return False


class Panel(QWebEngineView):
    def __init__(self, client: Client, cookies: dict[str, str]) -> None:
        super().__init__()
        self.setWindowTitle("Orbit")
        self.setWindowIcon(icon())
        room = QGuiApplication.primaryScreen().availableGeometry().height()
        self.resize(420, min(820, room - 60))
        # Nothing from the panel is left on disk.
        self.profile = QWebEngineProfile(self)
        store = self.profile.cookieStore()
        for name, value in cookies.items():
            cookie = QNetworkCookie(name.encode(), value.encode())
            cookie.setHttpOnly(True)
            cookie.setSecure(client.address.startswith("https:"))
            cookie.setPath("/")
            store.setCookie(cookie, QUrl(client.address))
        unasked = QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture
        self.profile.settings().setAttribute(unasked, False)
        self.setPage(Page(self.profile, client.address, self))
        # The panel was drawn for a browser tab; a little smaller, all of it fits.
        self.setZoomFactor(0.85)
        self._ready = False
        self._talk_when_ready = False
        self.loadFinished.connect(self._loaded)
        # A moment for the cookie to be stored, or the page would open as a visitor's.
        home = QUrl(client.address + "/panel")
        QTimer.singleShot(SIGN_IN_MS, lambda: self.load(home))

    def _loaded(self, ok: bool) -> None:
        self._ready = ok
        if ok and self._talk_when_ready:
            # The mic button appears once the panel knows who is signed in.
            QTimer.singleShot(1500, self.talk)
        self._talk_when_ready = False

    def bring_up(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def talk(self) -> None:
        """The same as pressing the panel's mic button: once to start, once to stop."""
        self.bring_up()
        if not self._ready:
            self._talk_when_ready = True
            return
        self.page().runJavaScript("document.querySelector('#mic:not([hidden])')?.click()")


class Planet(QWidget):
    """Stays at the top of the screen. Click it for the panel."""

    def __init__(self, panel: Panel) -> None:
        super().__init__()
        self.panel = panel
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(Qt.WindowType.Window | flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Orbit")
        self.setWindowIcon(icon())
        self.setFixedSize(88, 64)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Orbit. Tap Ctrl + Shift to talk. Hold them and circle to ask.")
        self._art = QSvgRenderer(PLANET, self)
        small = "background:#211d49;color:#fff;border:0;border-radius:10px;font:bold 13px;"
        for y, text, tip, action in (
            (8, "\u2013", "Minimise", self.showMinimized),
            (34, "\u00d7", "Close Orbit", QGuiApplication.quit),
        ):
            button = QPushButton(text, self)
            button.setToolTip(tip)
            button.setStyleSheet(small)
            button.setGeometry(66, y, 20, 20)
            button.clicked.connect(action)
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.move(screen.center().x() - 32, screen.top() + 4)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        self._art.render(painter, QRect(0, 0, 64, 64))
        painter.end()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self.panel.isVisible() and not self.panel.isMinimized():
                self.panel.hide()
            else:
                self.panel.bring_up()


class Trail(QWidget):
    """The line that follows the mouse on one screen. Clicks pass straight through it."""

    def __init__(self, screen: QScreen) -> None:
        super().__init__()
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.Tool
        )
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setGeometry(screen.geometry())
        self.dots: list[tuple[QPoint, float]] = []

    def add(self, point: QPoint) -> None:
        self.dots.append((point - self.geometry().topLeft(), time.monotonic()))

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        now = time.monotonic()
        for (a, _), (b, born) in zip(self.dots, self.dots[1:], strict=False):
            left = max(0.0, 1 - (now - born) / FADE_SECONDS)
            colour = QColor(255, 182, 72, int(255 * left))
            cap = Qt.PenCapStyle.RoundCap
            painter.setPen(QPen(colour, 4, Qt.PenStyle.SolidLine, cap))
            painter.drawLine(a, b)
        painter.end()


class Preview(QDialog):
    """What was circled, shown before it is sent. Closing this sends nothing."""

    answered = Signal(str)

    def __init__(self, image: QImage, client: Client) -> None:
        super().__init__()
        self.setWindowTitle("Orbit: ask about this")
        self.setWindowIcon(icon())
        self.setStyleSheet(STYLE)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        self._png = picture.png(image)
        self._client = client
        shown = QLabel()
        view = QPixmap.fromImage(image)
        if view.width() > 560 or view.height() > 360:
            keep = Qt.AspectRatioMode.KeepAspectRatio
            view = view.scaled(560, 360, keep, Qt.TransformationMode.SmoothTransformation)
        shown.setPixmap(view)
        self.question = QLineEdit()
        self.question.setPlaceholderText("What is this?")
        self.question.returnPressed.connect(self.ask)
        self.said = QPlainTextEdit()
        self.said.setReadOnly(True)
        self.said.hide()
        self.button = QPushButton("Ask")
        cancel = QPushButton("Cancel")
        self.button.clicked.connect(self.ask)
        cancel.clicked.connect(self.close)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(cancel)
        row.addWidget(self.button)
        layout = QVBoxLayout(self)
        note = QLabel("Nothing is sent until you press Ask.")
        for part in (shown, note, self.question, self.said):
            layout.addWidget(part)
        layout.addLayout(row)
        self.answered.connect(self._show)

    def ask(self) -> None:
        if not self.button.isEnabled():
            return
        self.button.setEnabled(False)
        self.said.setPlainText("Looking\u2026")
        self.said.show()
        question = self.question.text()

        def work() -> None:
            try:
                said = self._client.look(self._png, question)
            except Refused as error:
                said = str(error)
            self.answered.emit(said)

        threading.Thread(target=work, daemon=True).start()

    def _show(self, said: str) -> None:
        self.said.setPlainText(said)
        self.button.setEnabled(True)


class Orbit(QObject):
    def __init__(self, client: Client, cookies: dict[str, str]) -> None:
        super().__init__()
        self.client = client
        self.panel = Panel(client, cookies)
        self.planet = Planet(self.panel)
        self.gesture = gesture.Gesture()
        self.trails: list[Trail] = []
        self.preview: Preview | None = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.tick)
        self._timer.start(15)
        self.planet.show()

    def tick(self) -> None:
        ctrl, shift, other = held()
        at = QCursor.pos()
        found = self.gesture.step(ctrl, shift, other, (at.x(), at.y()), time.monotonic())
        self._draw(at)
        if isinstance(found, gesture.Tap):
            self.panel.talk()
        elif isinstance(found, gesture.Circle):
            self._clear()
            # Give the screen a moment to repaint without our line on it.
            QTimer.singleShot(120, lambda: self.capture(found.points))

    def _draw(self, at: QPoint) -> None:
        now = time.monotonic()
        if self.gesture.state == "drawing":
            if not self.trails:
                self.trails = [Trail(screen) for screen in QGuiApplication.screens()]
                for trail in self.trails:
                    for x, y in self.gesture.points:
                        trail.add(QPoint(x, y))
                    trail.show()
            for trail in self.trails:
                trail.add(at)
        for trail in self.trails:
            trail.update()
        done = self.gesture.state != "drawing"
        if done and all(now - t.dots[-1][1] > FADE_SECONDS for t in self.trails if t.dots):
            self._clear()

    def _clear(self) -> None:
        for trail in self.trails:
            trail.hide()
            trail.deleteLater()
        self.trails = []

    def capture(self, points: tuple[gesture.Point, ...]) -> None:
        screen = QGuiApplication.screenAt(QPoint(*points[0])) or QGuiApplication.primaryScreen()
        place = screen.geometry()
        across = [x for x, _ in points]
        down = [y for _, y in points]
        box = QRect(QPoint(min(across), min(down)), QPoint(max(across), max(down))) & place
        if box.width() < 2 or box.height() < 2:
            return
        shot = screen.grabWindow(
            0, box.x() - place.x(), box.y() - place.y(), box.width(), box.height()
        ).toImage()
        ratio = shot.width() / box.width()
        line = [((x - box.x()) * ratio, (y - box.y()) * ratio) for x, y in points]
        if self.preview:
            self.preview.close()
        self.preview = Preview(picture.circled(shot, line), self.client)
        self.preview.show()
        self.preview.activateWindow()
        self.preview.question.setFocus()
