"""Where Airspace finds its own files, and where it keeps yours.

Run from the code, both are the project folder. Installed, your key, choices and logs live in
%LOCALAPPDATA%\\Airspace, so updating or removing the app doesn't touch them.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

VERSION = "1.2.1"
INSTALLED = bool(getattr(sys, "frozen", False))      # packed into Airspace.exe
APP = Path(__file__).resolve().parent


def data_folder(installed: bool = INSTALLED) -> Path:
    if not installed:
        return APP
    base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    folder = Path(base) / "Airspace"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


DATA = data_folder()
