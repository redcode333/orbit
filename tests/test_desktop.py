"""The Windows app's rules: what the two keys mean, what is cut out, and where the key may go."""

import re
import sys
from pathlib import Path

import pytest

from desktop import startup
from desktop.client import Refused, safe
from desktop.gesture import Circle, Gesture, Hold, Tap

AT = (100, 100)
UP = (False, False, False)
BOTH = (True, True, False)


def play(*steps: tuple[tuple[bool, bool, bool], tuple[int, int], float]) -> list[object]:
    gesture = Gesture()
    found = [gesture.step(*keys, mouse, when) for keys, mouse, when in steps]
    return [event for event in found if event is not None]


def test_a_quick_tap_of_both_keys_talks() -> None:
    assert play((BOTH, AT, 0.0), (BOTH, AT, 0.2), (UP, AT, 0.3)) == [Tap()]
    # One key let go a little before the other is still one tap.
    one = (True, False, False)
    assert play((one, AT, 0.0), (BOTH, AT, 0.05), (one, AT, 0.2), (UP, AT, 0.3)) == [Tap()]


def test_holding_too_long_is_not_a_tap() -> None:
    assert play((BOTH, AT, 0.0), (BOTH, AT, 0.6), (UP, AT, 0.7)) == [Hold()]


@pytest.mark.parametrize("ctrl_first", [True, False])
def test_any_other_key_cancels_so_shortcuts_still_work(ctrl_first: bool) -> None:
    first = (ctrl_first, not ctrl_first, False)
    with_key = (True, True, True)
    # Ctrl + Shift + T: nothing happens, even while the two are still held afterwards.
    steps = (first, BOTH, with_key, BOTH, UP)
    assert play(*((keys, AT, i * 0.05) for i, keys in enumerate(steps))) == []
    # A key pressed before the second of the two also cancels.
    early = (first, (ctrl_first, not ctrl_first, True), BOTH, UP)
    assert play(*((keys, AT, i * 0.05) for i, keys in enumerate(early))) == []


def test_holding_and_moving_draws_a_circle() -> None:
    line = [(100, 100), (200, 100), (200, 200), (100, 200)]
    steps = [(BOTH, point, i * 0.3) for i, point in enumerate(line)]
    assert play(*steps, (UP, line[-1], 2.0)) == [Circle(tuple(line))]


def test_a_key_while_drawing_throws_the_line_away() -> None:
    steps = ((BOTH, AT, 0.0), (BOTH, (300, 300), 0.1), ((True, True, True), (300, 300), 0.2))
    assert play(*steps, (UP, AT, 0.3)) == []


def test_a_tiny_line_is_not_a_circle() -> None:
    assert play((BOTH, AT, 0.0), (BOTH, (130, 101), 0.1), (UP, AT, 0.2)) == []


def test_the_key_only_travels_safely() -> None:
    assert safe("https://orbit.example/ ") == "https://orbit.example"
    assert safe("http://127.0.0.1:8377") == "http://127.0.0.1:8377"
    for bad in ("http://orbit.example", "orbit.example", "file:///c:/x"):
        with pytest.raises(Refused):
            safe(bad)


def test_only_what_is_inside_the_line_is_kept() -> None:
    from PySide6.QtGui import QColor, QImage

    from desktop.picture import circled, png
    from orbit.look import PNG

    shot = QImage(100, 100, QImage.Format.Format_RGB32)
    shot.fill(QColor("red"))
    cut = circled(shot, [(0.0, 0.0), (99.0, 0.0), (0.0, 99.0)])
    assert cut.pixelColor(10, 10) == QColor("red")
    assert cut.pixelColor(90, 90) == QColor("white")
    assert png(cut).startswith(PNG)


def test_the_app_logo_is_drawn_from_the_panels_own_shapes() -> None:
    root = Path(__file__).parents[1]
    panel = (root / "orbit" / "static" / "panel.js").read_text(encoding="utf-8")
    logo = (root / "desktop" / "planet.svg").read_text(encoding="utf-8")
    shapes = re.findall(r' d="([^"]+)"', logo)
    assert len(shapes) == 5  # shade, two eyes, mouth, ring
    for shape in shapes:
        assert shape in panel


def test_where_a_press_on_the_panel_moves_resizes_or_is_left_to_the_page() -> None:
    from PySide6.QtCore import Qt

    from desktop.island import zone

    def at(x: int, y: int) -> object:
        return zone(x, y, 400, 700, header_end=120)

    assert at(60, 24) == "move"  # the name in the header
    assert at(200, 24) == ""  # the header's buttons
    assert at(60, 300) == ""  # the page
    assert at(2, 300) == Qt.Edge.LeftEdge
    assert at(398, 698) == Qt.Edge.RightEdge | Qt.Edge.BottomEdge
    assert at(200, 1) == Qt.Edge.TopEdge


def test_the_wordmark_is_drawn_shapes_not_typed_text() -> None:
    static = Path(__file__).parents[1] / "orbit" / "static"
    logo = (static / "logo.svg").read_text(encoding="utf-8")
    assert "<text" not in logo
    assert logo.count('fill="#ffffff"') == 4  # r, b, i, t


@pytest.mark.parametrize(
    "pasted",
    ["A1b2" * 30, "https://" + "A1b2" * 30, "https://Ab3_" + "x" * 40, "https://a.b/c", ""],
)
def test_a_key_in_the_address_box_is_refused_before_it_is_looked_up(pasted: str) -> None:
    from desktop.client import Refused, safe

    with pytest.raises(Refused, match="second box"):
        safe(pasted)


@pytest.mark.parametrize(
    ("heard", "asked"),
    [
        ("Hey Orbit, what is this?", "what is this?"),
        ("hey, orbit. save this", "save this"),
        ("Orbit the sun", "Orbit the sun"),
    ],
)
def test_a_greeting_is_left_out(heard: str, asked: str) -> None:
    pytest.importorskip("PySide6")
    from desktop.app import GREETING

    assert GREETING.sub("", heard) == asked


@pytest.mark.skipif(sys.platform != "win32", reason="Windows shortcuts")
def test_the_shortcut_that_starts_orbit_with_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "a folder's name"))
    startup.with_windows(True, tmp_path / "orbit.ico")
    assert startup.at_sign_in().stat().st_size > 0
    startup.with_windows(False, tmp_path / "orbit.ico")
    assert not startup.at_sign_in().exists()


def test_holding_the_keys_still_starts_listening() -> None:
    assert play((BOTH, AT, 0.0), (BOTH, AT, 0.31), (BOTH, AT, 1.0), (UP, AT, 1.2)) == [Hold()]
    # A shortcut pressed quickly opens nothing.
    assert play((BOTH, AT, 0.0), ((True, True, True), AT, 0.2), (UP, AT, 0.3)) == []


def test_drawing_after_holding_is_still_a_circle() -> None:
    steps = [(BOTH, AT, 0.0), (BOTH, AT, 0.4), (BOTH, (200, 100), 0.6), (BOTH, (200, 200), 0.8)]
    found = play(*steps, (UP, (200, 200), 1.0))
    assert [type(event) for event in found] == [Hold, Circle]
