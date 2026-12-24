"""Windows focus helpers.

When you answer a confirmation in the terminal, the terminal takes keyboard focus,
so the agent's next keystrokes would land in the terminal. The session remembers
which window the agent was working in and brings it back before each action.
On other platforms these functions do nothing.
"""

from __future__ import annotations

import sys

_WIN = sys.platform == "win32"

if _WIN:
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.BringWindowToTop.argtypes = [wintypes.HWND]
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]


def enable_dpi_awareness() -> None:
    """Make screenshot pixels and mouse coordinates agree on scaled (125%, 150%) displays."""
    if not _WIN:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def current_window():
    return _user32.GetForegroundWindow() if _WIN else None


def restore_window(hwnd) -> None:
    if not _WIN or not hwnd or not _user32.IsWindow(hwnd):
        return
    foreground = _user32.GetForegroundWindow()
    if foreground == hwnd:
        return
    # Windows only lets the foreground thread change focus; borrow its input state.
    me = _kernel32.GetCurrentThreadId()
    fg_thread = _user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    attached = bool(fg_thread) and fg_thread != me and _user32.AttachThreadInput(me, fg_thread, True)
    try:
        _user32.BringWindowToTop(hwnd)
        _user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            _user32.AttachThreadInput(me, fg_thread, False)
