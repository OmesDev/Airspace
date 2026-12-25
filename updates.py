"""New versions: finds them on GitHub's Releases page, offers them, and installs them if you say yes.

Only releases count (a pushed vX.Y.Z tag that GitHub built an installer for), not every code change.
A download is only opened if it matches the fingerprint GitHub publishes for it.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from paths import DATA, INSTALLED, VERSION

REPO = "OmesDev/Airspace"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
FILES = f"https://github.com/{REPO}/releases/download/"
PAGE = f"https://github.com/{REPO}/releases/latest"
INSTALLER = "AirspaceSetup.exe"
FOLDER = DATA / "updates"
FIRST_LOOK_SECONDS = 15
LOOK_EVERY_SECONDS = 6 * 3600
MAX_OFFERS = 3                 # you started talking over the question: ask again, but not forever


@dataclass(frozen=True)
class Update:
    version: str
    url: str
    size: int
    sha256: str


def number(version: str) -> tuple[int, ...]:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version or "")
    return tuple(map(int, m.groups())) if m else ()


def read_release(release: dict, current: str = VERSION) -> Update | None:
    """GitHub's description of a release -> the update, if it's newer and has a proper installer."""
    tag = release.get("tag_name") or ""
    if release.get("draft") or release.get("prerelease") or number(tag) <= number(current):
        return None
    for asset in release.get("assets") or []:
        url, digest = asset.get("browser_download_url") or "", asset.get("digest") or ""
        if (asset.get("name") == INSTALLER and url.startswith(FILES)
                and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
            return Update(tag.lstrip("v"), url, int(asset["size"]), digest[7:])
    return None


def find() -> Update | None:
    import requests

    r = requests.get(LATEST, timeout=15, headers={"User-Agent": "Airspace",
                                                  "Accept": "application/vnd.github+json"})
    r.raise_for_status()
    return read_release(r.json())


def download(update: Update, on_percent=lambda p: None, folder: Path = FOLDER) -> Path:
    import requests

    folder.mkdir(parents=True, exist_ok=True)
    path, part = folder / INSTALLER, folder / (INSTALLER + ".part")
    sha, got = hashlib.sha256(), 0
    with requests.get(update.url, stream=True, timeout=30, headers={"User-Agent": "Airspace"}) as r:
        r.raise_for_status()
        with open(part, "wb") as f:
            for piece in r.iter_content(256 * 1024):
                got += len(piece)
                if got > update.size:
                    break
                f.write(piece)
                sha.update(piece)
                on_percent(got * 100 // update.size)
    if got != update.size or sha.hexdigest() != update.sha256:
        part.unlink(missing_ok=True)
        raise ValueError("the download didn't match the one on GitHub")
    part.replace(path)
    return path


def open_installer(path: Path) -> subprocess.Popen:
    """Starts the installer, which closes Airspace, updates it and opens it again (/UPDATE=1)."""
    # The packed app's own variables and DLL folder mustn't leak into other programs.
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI_")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    kernel = None
    if INSTALLED:
        import ctypes

        kernel = ctypes.WinDLL("kernel32")
        kernel.SetDllDirectoryW(None)
    try:
        return subprocess.Popen([str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE=1"],
                                cwd=path.parent, env=env)
    finally:
        if kernel:
            kernel.SetDllDirectoryW(ctypes.c_wchar_p(sys._MEIPASS))


class Updater:
    """ui needs: idle, offer_update(version), show_note(text), say(text, kind)."""

    def __init__(self, ui) -> None:
        self.ui = ui
        self.new: Update | None = None
        self.state = ""             # "" | downloading | waiting | installing
        self.percent = 0
        self.error = ""
        self._offers = 0
        self._busy = threading.Lock()

    def start(self) -> None:
        if INSTALLED:               # run from the code, there's nothing to install over
            shutil.rmtree(FOLDER, ignore_errors=True)      # the last update's installer
            threading.Thread(target=self._watch, daemon=True).start()

    def info(self) -> dict:
        return {"version": VERSION, "new": self.new.version if self.new else "",
                "state": self.state, "percent": self.percent, "error": self.error}

    def check(self) -> dict:
        try:
            found = find()
            if found != self.new:
                self.new, self._offers = found, 0
            self.error = ""
        except Exception as exc:
            print(f"update check: {type(exc).__name__}: {exc}", flush=True)
            self.error = "Couldn't reach GitHub. Try again later."
        return self.info()

    def _watch(self) -> None:
        time.sleep(FIRST_LOOK_SECONDS)
        look_at = 0.0
        while True:
            if time.monotonic() >= look_at:
                self.check()
                look_at = time.monotonic() + LOOK_EVERY_SECONDS
            self.offer()
            time.sleep(30)

    def offer(self) -> None:
        """Ask, if there's something new and you're not in the middle of anything."""
        if not self.new or self.state or self._offers >= MAX_OFFERS or not self.ui.idle:
            return
        self._offers += 1
        answer = self.ui.offer_update(self.new.version)
        if answer == "Update":
            self.update()
        elif answer:                # "Later", or no answer: not again until Airspace is reopened
            self._offers = MAX_OFFERS

    def update(self) -> None:
        """Download it, wait until nothing is going on, and install it. Blocks."""
        update = self.new
        if not update or not self._busy.acquire(blocking=False):
            return
        try:
            if not INSTALLED:
                webbrowser.open(PAGE)
                return
            self.error, self.percent, self.state = "", 0, "downloading"
            path = download(update, self._progress)
            self.state = "waiting"
            self.ui.show_note("")
            while not self.ui.idle:
                time.sleep(0.5)
            self.state = "installing"
            self.ui.show_note("Updating")
            code = open_installer(path).wait()       # normally it closes us long before this
            raise RuntimeError(f"the installer stopped (code {code})")
        except Exception as exc:
            print(f"update failed: {type(exc).__name__}: {exc}", flush=True)
            self.error = "The update didn't work. You can download it from the website instead."
            self.ui.say(self.error, "error")
        finally:
            self.state = ""
            self.ui.show_note("")
            self._busy.release()

    def _progress(self, percent: int) -> None:
        if percent != self.percent:
            self.percent = percent
            self.ui.show_note(f"Downloading update {percent}%")
