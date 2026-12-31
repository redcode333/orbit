"""Which keys are down, asked of Windows. Only whether they are down: nothing typed is kept."""

import sys

SHIFT, CONTROL = 0x10, 0x11
# The left and right forms of Shift and Ctrl report alongside the plain ones.
SAME = {SHIFT, CONTROL, 0xA0, 0xA1, 0xA2, 0xA3}


def held() -> tuple[bool, bool, bool]:
    """Ctrl, Shift, and whether any other key or mouse button is down."""
    assert sys.platform == "win32"
    import ctypes

    down = ctypes.windll.user32.GetAsyncKeyState
    ctrl = bool(down(CONTROL) & 0x8000)
    shift = bool(down(SHIFT) & 0x8000)
    # The other keys are only looked at while one of the two is down.
    other = (ctrl or shift) and any(down(key) & 0x8000 for key in range(1, 255) if key not in SAME)
    return ctrl, shift, other


def escape() -> bool:
    assert sys.platform == "win32"
    import ctypes

    return bool(ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000)


def typed() -> bool:
    """Whether a key other than Ctrl and Shift is down, leaving the mouse buttons out."""
    assert sys.platform == "win32"
    import ctypes

    down = ctypes.windll.user32.GetAsyncKeyState
    return any(down(key) & 0x8000 for key in range(7, 255) if key not in SAME)
