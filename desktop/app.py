"""The panel page, the sign-in box, the fading line, and the preview before anything is sent."""

import threading
import time

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QDesktopServices,
    QGuiApplication,
    QImage,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QScreen,
)
from PySide6.QtNetwork import QNetworkCookie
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
from desktop.art import icon
from desktop.client import ADDRESS, Client, Refused, save_key, saved_key
from desktop.island import Island, settings
from desktop.keys import held

FADE_SECONDS = 2.0
SIGN_IN_MS = 800
STYLE = """
QDialog { background: #0d1736; font-family: "Segoe UI"; }
QLabel { color: #ffffff; }
QLineEdit, QPlainTextEdit {
    background: #ffffff; color: #0d1736; border-radius: 10px; padding: 8px; }
QPushButton {
    background: #182650; color: #ffffff; border: 1px solid #32487f; border-radius: 14px;
    padding: 8px 16px; }
QPushButton#main { background: #ffb648; color: #0d1736; border-color: #ffb648; }
QPushButton#main:disabled { background: #6d86c4; border-color: #6d86c4; }
"""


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
        go.setObjectName("main")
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

    asked = Signal(str)

    def __init__(self, profile: QWebEngineProfile, address: str, parent: QObject) -> None:
        super().__init__(profile, parent)
        self._home = QUrl(address)
        self.permissionRequested.connect(self._asked)

    def javaScriptConsoleMessage(
        self,
        level: QWebEnginePage.JavaScriptConsoleMessageLevel,
        message: str,
        lineNumber: int,
        sourceID: str,
    ) -> None:
        # How the panel's fold and close buttons reach the window. Only our page is loaded here.
        if message in ("orbit-app:aloud", "orbit-app:silent"):
            settings().setValue("aloud", "1" if message.endswith("aloud") else "0")
        elif message in ("orbit-app:fold", "orbit-app:quit", "orbit-app:wide", "orbit-app:narrow"):
            self.asked.emit(message.removeprefix("orbit-app:"))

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
        self.orbit_page = Page(self.profile, client.address, self)
        self.setPage(self.orbit_page)
        self.page().setBackgroundColor(Qt.GlobalColor.transparent)
        self._ready = False
        self._talk_when_ready = False
        self.loadFinished.connect(self._loaded)
        # A moment for the cookie to be stored, or the page would open as a visitor's.
        aloud = "0" if settings().value("aloud") == "0" else "1"
        home = QUrl(client.address + "/panel?app&aloud=" + aloud)
        QTimer.singleShot(SIGN_IN_MS, lambda: self.load(home))

    def _loaded(self, ok: bool) -> None:
        self._ready = ok
        if ok and self._talk_when_ready:
            # The mic button appears once the panel knows who is signed in.
            QTimer.singleShot(1500, self.talk)
        self._talk_when_ready = False

    def talk(self) -> None:
        """The same as pressing the panel's mic button: once to start, once to stop."""
        if not self._ready:
            self._talk_when_ready = True
            return
        self.page().runJavaScript("document.querySelector('#mic:not([hidden])')?.click()")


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
        self.button.setObjectName("main")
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
        self.island = Island(self.panel)
        self.panel.orbit_page.asked.connect(self.ask_window)
        self.island.dock_changed = self.dock
        self.panel.loadFinished.connect(self.loaded)
        self.gesture = gesture.Gesture()
        self.trails: list[Trail] = []
        self.preview: Preview | None = None
        self._ticks = 0
        self.in_bar = False
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.tick)
        self._timer.start(15)

    def ask_window(self, what: str) -> None:
        if what == "quit":
            QGuiApplication.quit()
        elif what in ("wide", "narrow"):
            self.island.widen(what == "wide")
        else:
            self.island.fold()

    def loaded(self, ok: bool) -> None:
        if ok:
            self.dock()

    def dock(self) -> None:
        on = "true" if self.island.docked else "false"
        code = f"document.documentElement.classList.toggle('docked', {on})"
        self.panel.page().runJavaScript(code)

    def speak_in_bar(self) -> None:
        """Talking while closed: the bar shows the words, and the panel drops down after."""
        self.in_bar = True
        self.panel.talk()
        # No microphone, or no voice here: open the panel, which says why.
        QTimer.singleShot(4000, self._nothing_heard)

    def _nothing_heard(self) -> None:
        if self.in_bar and not self.island.pill.listening and not self.island.pill.words:
            self.in_bar = False
            self.island.unfold()

    def heard(self, voice: str, words: str) -> None:
        pill = self.island.pill
        was = pill.listening or bool(pill.words)
        pill.listening = voice == "listening"
        if self.island.open:
            self.in_bar = False
            pill.say("")
        elif voice:
            pill.say(words)
        elif self.in_bar and was:
            # Finished: the words are in the panel's box, waiting for Enter.
            self.in_bar = False
            pill.say("")
            self.island.unfold()

    def look_and_listen(self) -> None:
        """The bar follows the panel's mic: its waves, and the words as they arrive."""

        def found(seen: object) -> None:
            voice, _, words = str(seen or "").partition("\n")
            self.heard(voice, words)

        code = "(document.body.dataset.voice||'')+'\\n'+(document.body.dataset.heard||'')"
        self.panel.page().runJavaScript(code, 0, found)
        if self.island.open:
            self.island.dock()
            self.header()

    def header(self) -> None:
        """Where the header's buttons begin, so that the empty part left of them moves the panel."""

        def found(at: object) -> None:
            if isinstance(at, int | float):
                self.island.frame.header_end = at * self.panel.zoomFactor()

        code = "document.querySelector('.seg')?.getBoundingClientRect().left"
        self.panel.page().runJavaScript(code, 0, found)

    def tick(self) -> None:
        ctrl, shift, other = held()
        at = QCursor.pos()
        if self.gesture.state == "idle":
            self._ticks += 1
            if self._ticks % 15 == 0:
                self.look_and_listen()
        found = self.gesture.step(ctrl, shift, other, (at.x(), at.y()), time.monotonic())
        self._draw(at)
        if isinstance(found, gesture.Tap):
            if self.island.open:
                self.panel.talk()
            else:
                self.speak_in_bar()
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
