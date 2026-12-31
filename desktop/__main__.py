"""`uv run python -m desktop` starts Orbit on Windows."""

import argparse
import ctypes
import sys

from PySide6.QtWidgets import QApplication

from desktop.app import Orbit, signed_in
from desktop.art import icon
from desktop.client import ADDRESS, Refused


def main() -> int:
    parser = argparse.ArgumentParser(prog="desktop", description="Orbit on Windows")
    parser.add_argument("--address", default=ADDRESS, help="where your Orbit is")
    args = parser.parse_args()
    if sys.platform != "win32":
        print("This app is for Windows.")
        return 1
    # Without this the taskbar files Orbit under Python, with Python's picture.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Orbit.Desktop")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Orbit")
    app.setWindowIcon(icon())
    # Closing the panel leaves the planet; the planet's cross ends it.
    app.setQuitOnLastWindowClosed(False)
    try:
        found = signed_in(args.address)
    except Refused as error:
        print(error)
        return 1
    if found is None:
        return 0
    orbit = Orbit(*found)
    code = app.exec()
    del orbit
    return code


if __name__ == "__main__":
    sys.exit(main())
