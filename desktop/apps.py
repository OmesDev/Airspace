"""Open apps by name, the way Start does, without clicking through Start.

The list comes from Windows itself (Get-StartApps: every app in Start, including
Store apps), loaded once in the background. Launching goes through
shell:AppsFolder, which works for both kinds of app.
"""

from __future__ import annotations

import difflib
import json
import subprocess
import threading

from desktop import windows

_apps: dict[str, str] = {}          # lowercased name -> AppID
_names: dict[str, str] = {}         # lowercased name -> display name
_loaded = threading.Event()
_loading = threading.Lock()
NO_WINDOW = 0x08000000

# Spoken names -> what Start calls them.
ALIASES = {
    "chrome": "google chrome", "browser": "google chrome", "edge": "microsoft edge",
    "explorer": "file explorer", "files": "file explorer", "file manager": "file explorer",
    "settings": "settings", "cmd": "command prompt", "terminal": "terminal",
    "word": "word", "excel": "excel", "powerpoint": "powerpoint", "vs code": "visual studio code",
    "vscode": "visual studio code", "calculator": "calculator", "spotify": "spotify",
}
# Apps you can open directly by command (faster than looking them up).
COMMANDS = {"file explorer": "explorer.exe", "notepad": "notepad.exe", "paint": "mspaint.exe",
            "command prompt": "cmd.exe", "task manager": "taskmgr.exe", "settings": "ms-settings:",
            "control panel": "control.exe"}


def load(block: bool = False) -> None:
    def work() -> None:
        if not _loading.acquire(blocking=False):
            return
        try:
            out = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command",
                 "Get-StartApps | ConvertTo-Json -Compress"],
                capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW).stdout
            items = json.loads(out or "[]")
            if isinstance(items, dict):
                items = [items]
            for it in items:
                name, app_id = it.get("Name") or "", it.get("AppID") or ""
                if name and app_id:
                    _apps[name.lower()] = app_id
                    _names[name.lower()] = name
        except Exception:
            pass
        finally:
            _loaded.set()
            _loading.release()

    if _loaded.is_set():
        return
    if block:
        work()
    else:
        threading.Thread(target=work, daemon=True).start()


def match(name: str) -> str | None:
    """The Start entry (lowercased) best matching a spoken app name."""
    q = ALIASES.get(name.strip().lower(), name.strip().lower())
    if not _loaded.wait(timeout=6):
        return None
    if q in _apps:
        return q
    starts = sorted((n for n in _apps if n.startswith(q)), key=len)
    if starts:
        return starts[0]
    words = sorted((n for n in _apps if q in n.split() or f" {q}" in n or q in n), key=len)
    if words:
        return words[0]
    close = difflib.get_close_matches(q, list(_apps), n=1, cutoff=0.75)
    return close[0] if close else None


def open_app(name: str) -> str:
    """Focus the app if it's already open, otherwise start it. Returns what happened."""
    q = ALIASES.get(name.strip().lower(), name.strip().lower())
    running = windows.find(q) or windows.find(name)
    if running:
        windows.focus(running.hwnd)
        return f"Switched to {running.title}."
    before = {w.hwnd for w in windows.list_windows()}
    if q in COMMANDS:
        subprocess.Popen(["cmd", "/c", "start", "", COMMANDS[q]], creationflags=NO_WINDOW)
        label = q
    else:
        entry = match(name)
        if not entry:
            raise LookupError(f'No app called "{name}" in Start.')
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{_apps[entry]}"])
        label = _names[entry]
    # Wait for its window so the next step sees it (apps already running in the
    # tray just reshow their window).
    w = windows.wait_for(name, timeout=8, exclude=before) or windows.wait_for(label, timeout=2)
    if w:
        windows.focus(w.hwnd)
        return f"Opened {label}: {w.title}."
    return f"Started {label}; its window hasn't appeared yet."
