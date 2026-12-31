"""Shortcuts to Orbit: one in the Start menu, and one that opens it when Windows starts.
Ctrl + Shift can only be heard by an Orbit that is already running."""

import os
import subprocess
import sys
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent
# Paths are handed over in variables, so that nothing in them is read as a command.
MAKE = (
    "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:ORBIT_LINK);"
    "$s.TargetPath = $env:ORBIT_RUN; $s.Arguments = '-m desktop';"
    "$s.WorkingDirectory = $env:ORBIT_HOME; $s.IconLocation = $env:ORBIT_ICON; $s.Save()"
)


def menu() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Orbit.lnk"


def at_sign_in() -> Path:
    return menu().parent / "Startup" / menu().name


def shortcut(link: Path, icon: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    paths = {
        "ORBIT_LINK": str(link),
        # The python without a console window.
        "ORBIT_RUN": str(Path(sys.executable).with_name("pythonw.exe")),
        "ORBIT_HOME": str(HOME),
        "ORBIT_ICON": str(icon),
    }
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", MAKE],
        env=os.environ | paths,
        check=True,
        capture_output=True,
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def with_windows(on: bool, icon: Path) -> None:
    if on:
        shortcut(at_sign_in(), icon)
    else:
        at_sign_in().unlink(missing_ok=True)
