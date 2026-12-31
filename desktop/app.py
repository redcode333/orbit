"""The panel page, the sign-in box, the fading line, and the preview before anything is sent."""

import ctypes
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import (
    QObject,
    QPoint,
    QPointF,
    QRect,
    QStandardPaths,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QDesktopServices,
    QGuiApplication,
    QIcon,
    QImage,
    QKeyEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QScreen,
)
from PySide6.QtNetwork import QNetworkCookie
from PySide6.QtWebEngineCore import (
    QWebEngineNewWindowRequest,
    QWebEnginePage,
    QWebEnginePermission,
    QWebEngineProfile,
    QWebEngineSettings,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from desktop import gesture, picture, startup
from desktop.art import icon
from desktop.client import (
    ADDRESS,
    Client,
    Refused,
    Unreachable,
    save_address,
    save_key,
    saved_address,
    saved_key,
)
from desktop.island import Island, settings
from desktop.keys import escape, held, typed

# The one address the panel may have opened without a click: a file in your Box.
BOX_FILE = re.compile(r"orbit-app:open:(https://app\.box\.com/file/\d{1,20})")
FADE_SECONDS = 2.0
GREETING = re.compile(r"(?i)^\s*(hey|hi|hello|okay|ok)[,\s]+orbit\b[\s,.!?]*")
SIGN_IN_MS = 800
STYLE = """
QDialog { background: #111214; font-family: "Segoe UI"; }
QLabel { color: #ffffff; }
QLineEdit, QPlainTextEdit {
    background: #ffffff; color: #111214; border-radius: 10px; padding: 8px; }
QPushButton {
    background: #1f2125; color: #ffffff; border: 1px solid #3a3e47; border-radius: 14px;
    padding: 8px 16px; }
QPushButton#main { background: #ffb648; color: #111214; border-color: #ffb648; }
QPushButton#main:disabled { background: #6b7180; border-color: #6b7180; }
"""
SIGN_IN_STYLE = """
QLabel#title { font-size: 20px; font-weight: 600; }
QLabel#soft { color: #9aa0ab; font-size: 12px; }
QLabel#wrong { color: #ffb648; font-size: 12px; }
QLineEdit {
    background: #1a1c20; color: #ffffff; border: 1px solid #2b2e34; border-radius: 8px;
    padding: 0 10px; min-height: 36px; font-size: 13px; selection-background-color: #ffb648; }
QLineEdit:focus { border-color: #ffb648; }
QCheckBox { color: #c3c6ce; font-size: 12px; spacing: 8px; }
QCheckBox::indicator {
    width: 14px; height: 14px; border: 1px solid #3a3e47; border-radius: 4px; }
QCheckBox::indicator:checked {
    background: #ffb648; border-color: #ffb648; image: url("TICK"); }
QPushButton#main { min-height: 22px; border-radius: 8px; font-weight: 600; }
"""
# How long to wait for the internet when Orbit starts with Windows.
TRIES_AT_START = 20


class SignIn(QDialog):
    """Asked once. The key is checked, then kept by Windows with the address."""

    def __init__(self, address: str = ADDRESS) -> None:
        super().__init__()
        self.setWindowTitle("Orbit")
        tick = Path(__file__).with_name("tick.svg").as_posix()
        self.setStyleSheet(STYLE + SIGN_IN_STYLE.replace("TICK", tick))
        self.client: Client | None = None
        self.cookies: dict[str, str] = {}
        mark = QLabel()
        mark.setPixmap(icon().pixmap(48, 48))
        title = QLabel("Sign in to Orbit")
        title.setObjectName("title")
        under = QLabel("Once. Windows keeps your key safe.")
        under.setObjectName("soft")
        self.address = QLineEdit(address)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("Paste it here")
        self.key.textChanged.connect(self.quieten)
        show = QAction(eye(), "Show the key", self.key)
        show.setToolTip("Show the key")
        show.triggered.connect(self.peek)
        self.key.addAction(show, QLineEdit.ActionPosition.TrailingPosition)
        self.stay = QCheckBox("Start with Windows, so Ctrl + Shift always works")
        self.stay.setChecked(True)
        self.said = QLabel()
        self.said.setObjectName("wrong")
        self.said.setWordWrap(True)
        self.said.hide()
        go = QPushButton("Sign in")
        go.setObjectName("main")
        go.setDefault(True)
        go.clicked.connect(self.check)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 26, 32, 26)
        layout.setSpacing(6)
        for part in (mark, title, under):
            layout.addWidget(part, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(14)
        for name, field in (("Owner key", self.key), ("Your Orbit's address", self.address)):
            label = QLabel(name)
            label.setObjectName("soft")
            layout.addWidget(label)
            layout.addWidget(field)
            layout.addSpacing(8)
        layout.addWidget(self.stay)
        layout.addWidget(self.said)
        layout.addSpacing(10)
        layout.addWidget(go)
        self.setFixedWidth(400)

    def peek(self) -> None:
        hidden = self.key.echoMode() == QLineEdit.EchoMode.Password
        shown = QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password
        self.key.setEchoMode(shown)
        self.quieten()

    def quieten(self) -> None:
        """A long key is a fine row of small dots, not a wall of big ones."""
        dots = bool(self.key.text()) and self.key.echoMode() == QLineEdit.EchoMode.Password
        self.key.setStyleSheet("font-size: 7px; letter-spacing: 1px;" if dots else "")
        if dots:
            self.key.setCursorPosition(0)

    def check(self) -> None:
        try:
            client = Client(self.address.text(), self.key.text().strip())
            self.cookies = client.sign_in()
        except Refused as error:
            self.said.setText(str(error))
            self.said.show()
            self.adjustSize()
            return
        save_key(self.key.text().strip())
        save_address(client.address)
        self.client = client
        self.accept()


def signed_in(address: str = "") -> tuple[Client, dict[str, str]] | None:
    address = address or saved_address() or ADDRESS
    if key := saved_key():
        client = Client(address, key)
        # When Windows has only just started, the internet may not be up yet.
        for attempt in range(TRIES_AT_START):
            try:
                return client, client.sign_in()
            except Unreachable:
                time.sleep(3 if attempt + 1 < TRIES_AT_START else 0)
            except Refused:
                break
    dialog = SignIn(address)
    dark_title(dialog)
    if dialog.exec() != QDialog.DialogCode.Accepted or dialog.client is None:
        return None
    remember_start(dialog.stay.isChecked())
    return dialog.client, dialog.cookies


def eye() -> QIcon:
    image = QPixmap(32, 32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#9aa0ab"), 2.4))
    painter.drawEllipse(QPointF(16, 16), 13, 8)
    painter.setBrush(QColor("#9aa0ab"))
    painter.drawEllipse(QPointF(16, 16), 3.5, 3.5)
    painter.end()
    return QIcon(image)


def dark_title(window: QWidget) -> None:
    """A black title bar to go with the rest, where Windows offers one."""
    if sys.platform == "win32":
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            int(window.winId()), 20, ctypes.byref(on), ctypes.sizeof(on)
        )


def app_icon() -> Path:
    """The planet as a file, for the shortcuts."""
    place = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
    made = Path(place) / "orbit.ico"
    made.parent.mkdir(parents=True, exist_ok=True)
    icon().pixmap(256, 256).save(str(made), "ICO")  # pyright: ignore[reportCallIssue, reportArgumentType]
    return made


def remember_start(on: bool) -> None:
    """Puts Orbit in the Start menu, and opens it with Windows if wanted."""
    settings().setValue("startup", "1" if on else "0")
    try:
        picture_file = app_icon()
        startup.shortcut(startup.menu(), picture_file)
        desk = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)
        startup.shortcut(Path(desk) / startup.menu().name, picture_file)
        startup.with_windows(on, picture_file)
    except (OSError, subprocess.SubprocessError):
        pass  # Orbit works without its shortcuts


class Page(QWebEnginePage):
    """Only the Orbit site is shown here. Mail and other links open in their usual programs."""

    asked = Signal(str)

    def __init__(self, profile: QWebEngineProfile, address: str, parent: QObject) -> None:
        super().__init__(profile, parent)
        self._home = QUrl(address)
        self.permissionRequested.connect(self._asked)
        self.newWindowRequested.connect(self._elsewhere)

    def _elsewhere(self, request: QWebEngineNewWindowRequest) -> None:
        """A link the panel would open in a new tab opens in your usual browser."""
        if request.requestedUrl().scheme() in ("mailto", "https"):
            QDesktopServices.openUrl(request.requestedUrl())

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
        elif found := BOX_FILE.fullmatch(message):
            QDesktopServices.openUrl(QUrl(found[1]))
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
            painter.setPen(QPen(colour, 5, Qt.PenStyle.SolidLine, cap))
            painter.drawLine(a, b)
        painter.end()


class Typing(QWidget):
    """For when the microphone or the speech service fails: type it under the bar instead."""

    typed = Signal(str)
    closed = Signal()

    def __init__(self, under: QRect) -> None:
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None, flags | Qt.WindowType.Tool)
        self.setStyleSheet(STYLE.replace("QDialog", "Typing"))
        self.line = QLineEdit(self)
        self.line.setPlaceholderText("I could not hear you. Type it, then press Enter.")
        self.line.returnPressed.connect(lambda: self.typed.emit(self.line.text()))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.addWidget(self.line)
        self.setGeometry(under.center().x() - 210, under.bottom(), 420, 44)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.closed.emit()


class Orbit(QObject):
    answered = Signal(int, str, str)

    def __init__(self, client: Client, cookies: dict[str, str]) -> None:
        super().__init__()
        self.client = client
        self.panel = Panel(client, cookies)
        self.island = Island(self.panel)
        menu = self.island.pill.menu
        start = menu.addAction("Start with Windows")
        start.setCheckable(True)
        start.setChecked(settings().value("startup") == "1")
        start.toggled.connect(remember_start)
        menu.insertAction(menu.actions()[1], start)  # above "Close Orbit"
        self.panel.orbit_page.asked.connect(self.ask_window)
        self.island.dock_changed = self.dock
        self.panel.loadFinished.connect(self.loaded)
        self.gesture = gesture.Gesture()
        self.trails: list[Trail] = []
        # One exchange: talking, perhaps with a circle, then an answer under the bar.
        self.talking = False
        self.words: str | None = None
        self.picture: bytes | None = None
        self.capturing = False
        # The screen as it was when the drawing began, so that the line is not in the picture.
        self.before: tuple[QRect, QImage] | None = None
        self.typing: Typing | None = None
        self.turn = 0
        self._began = False
        self._esc = False
        self.island.opening = self.fresh
        self.answered.connect(self.show_answer)
        self._ticks = 0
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

    def js(self, code: str) -> None:
        self.panel.page().runJavaScript(code)

    def fresh(self) -> None:
        """The panel opens clean: what was done before stays tucked away until asked for."""
        self.js("window.orbitFresh?.()")

    def clear_bar(self) -> None:
        self.turn += 1
        if self.typing:
            self.typing.close()
            self.typing = None
        self.words, self.picture, self.talking = None, None, False
        self.island.pill.listening = False
        self.island.pill.say("")

    def cancel(self) -> None:
        self.js("window.orbitCancel?.()")
        self.clear_bar()

    def start_talk(self) -> None:
        """Open the microphone. The words show in the bar, and are sent when you stop."""
        if self.island.open:
            self.island.fold()
        self.clear_bar()
        self.talking, self._began = True, False
        self.island.pill.say("Listening\u2026")
        self.js("window.orbitListen?.()")
        turn = self.turn
        QTimer.singleShot(6000, lambda: self._never_started(turn))

    def _never_started(self, turn: int) -> None:
        if turn == self.turn and self.talking and not self._began:
            self.type_instead()

    def type_instead(self) -> None:
        if self.typing:
            return
        self.island.pill.listening = False
        self.island.pill.say("")
        self.typing = Typing(self.island.pill.geometry())
        self.typing.typed.connect(self._typed)
        self.typing.closed.connect(self.cancel)
        self.typing.show()
        self.typing.activateWindow()
        self.typing.line.setFocus()

    def _typed(self, text: str) -> None:
        if self.typing:
            self.typing.close()
            self.typing = None
        self.words = text.strip()
        self.send_when_ready()

    def heard(self, voice: str, words: str) -> None:
        """What the panel's microphone is doing."""
        pill = self.island.pill
        pill.listening = voice == "listening"
        if not self.talking or self.words is not None:
            return
        if voice == "listening":
            self._began = True
            pill.say(words or "Listening\u2026")
        elif voice == "done":
            self.js("document.body.dataset.voice=''")
            # A greeting is not part of what is asked.
            self.words = GREETING.sub("", words).strip()
            self.send_when_ready()
        elif voice == "failed":
            self.js("document.body.dataset.voice=''")
            self.type_instead()

    def send_when_ready(self) -> None:
        """Send once you have stopped talking and any circle is finished."""
        words = self.words
        if words is None or not self.talking:
            return
        if self.capturing or self.gesture.state == "drawing":
            return
        self.talking = False
        pill = self.island.pill
        if not words:
            pill.say("I heard nothing, so I sent nothing.", answer=True)
            self._linger(4000)
            return
        pill.say(f"{words}\nThinking\u2026")
        turn, picture_, client = self.turn, self.picture, self.client

        def work() -> None:
            try:
                answer, job = client.look(picture_, words)
            except Refused as error:
                answer, job = str(error), ""
            self.answered.emit(turn, answer, job)

        threading.Thread(target=work, daemon=True).start()

    def show_answer(self, turn: int, answer: str, job: str) -> None:
        if turn != self.turn:
            return  # thrown away, or something newer was asked
        self.island.pill.say(answer, answer=True)
        self.js(f"window.orbitSay?.({json.dumps(answer[:500])})")
        if job:
            QTimer.singleShot(2500, lambda: self._open_job(turn, job))
        else:
            self._linger(20000)

    def _open_job(self, turn: int, job: str) -> None:
        if turn == self.turn:
            self.clear_bar()
            self.island.unfold()
            self.js(f"window.orbitShow?.({json.dumps(job)})")

    def _linger(self, milliseconds: int) -> None:
        turn = self.turn
        QTimer.singleShot(milliseconds, lambda: turn == self.turn and self.clear_bar())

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
        self._ticks += 1
        if self._ticks % 15 == 0:
            self.look_and_listen()
            self.send_when_ready()
        esc = escape()
        if esc and (self.talking or self.island.pill.words):
            self.cancel()
        elif esc and not self._esc:
            self.js("window.orbitHush?.()")  # it may still be talking after the bar has gone
        self._esc = esc
        was = self.gesture.state
        # While listening or drawing, the mouse button is yours to hold. A typed key is a shortcut.
        if was in ("holding", "drawing") and other:
            other = typed()
        found = self.gesture.step(ctrl, shift, other, (at.x(), at.y()), time.monotonic())
        # The microphone opens as soon as the keys are held, so you can talk while you draw.
        if isinstance(found, gesture.Hold) and not self.talking:
            self.start_talk()
        if was != "drawing" and self.gesture.state == "drawing":
            if not self.talking:
                self.start_talk()
            self._clear()
            self.before = self.photograph(self.gesture.points[0])
        self._draw(at)
        if isinstance(found, gesture.Tap):
            if self.talking:
                self.js("window.orbitStop?.()")
            else:
                self.start_talk()
        elif isinstance(found, gesture.Circle):
            self.capture(found.points)  # the line stays, and fades by itself
        elif was in ("holding", "drawing") and self.gesture.state not in ("holding", "drawing"):
            self.before = None
            self._clear()
            if other:
                self.cancel()  # it was a shortcut after all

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

    def photograph(self, at: gesture.Point) -> tuple[QRect, QImage]:
        """The screen under the mouse. Held in memory only until the circle is finished."""
        screen = QGuiApplication.screenAt(QPoint(*at)) or QGuiApplication.primaryScreen()
        return screen.geometry(), screen.grabWindow(0).toImage()

    def capture(self, points: tuple[gesture.Point, ...]) -> None:
        before, self.before = self.before, None
        if before is None:
            return
        place, whole = before
        across = [x for x, _ in points]
        down = [y for _, y in points]
        box = QRect(QPoint(min(across), min(down)), QPoint(max(across), max(down))) & place
        if box.width() < 2 or box.height() < 2:
            return
        # The picture has more pixels than the screen has points when Windows enlarges things.
        ratio = whole.width() / place.width()
        shot = whole.copy(
            round((box.x() - place.x()) * ratio),
            round((box.y() - place.y()) * ratio),
            round(box.width() * ratio),
            round(box.height() * ratio),
        )
        line = [((x - box.x()) * ratio, (y - box.y()) * ratio) for x, y in points]
        circled = picture.circled(shot, line)
        self.picture = picture.png(circled)
        self.send_when_ready()
