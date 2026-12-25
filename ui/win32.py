"""Small Windows tweaks for our own windows. No-ops elsewhere."""

from __future__ import annotations

import os
import sys

_WIN = sys.platform == "win32"
if _WIN:
    import ctypes
    import ctypes.wintypes as _wt

    # Our own copy: declaring argument types on the shared ctypes.windll.user32 would change
    # them for pywebview too, and break dragging its windows.
    _user32 = ctypes.WinDLL("user32")
    # Declared so 64-bit handles and HWND_TOPMOST (-1) are passed intact.
    _SetWindowPos = _user32.SetWindowPos
    _SetWindowPos.argtypes = [_wt.HWND, _wt.HWND, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    _SetWindowPos.restype = _wt.BOOL
    _HWND_TOPMOST = _wt.HWND(-1)

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011


def set_capture_hidden(hwnd: int, hidden: bool) -> bool:
    """Hidden: invisible to every screenshot (the AI's and yours). Not hidden: normal."""
    if not _WIN or not hwnd:
        return False
    return bool(_user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE if hidden else 0))


def hide_hwnd_from_screenshots(hwnd: int) -> bool:
    """The window stays visible to you but invisible to screen capture, so the AI
    never sees (or tries to click) Airspace's own windows, or your API keys.
    Windows 10 2004+. Set AIRSPACE_SHOW_IN_CAPTURE=1 to turn off (debugging)."""
    if not _WIN or not hwnd or os.environ.get("AIRSPACE_SHOW_IN_CAPTURE"):
        return False
    return bool(_user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))


DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWCP_ROUND = 2


def round_window(hwnd: int, border: str = "#2a2a31") -> None:
    """Windows 11 rounded corners, dark frame and a thin border on a frameless window.
    Older Windows ignores these and keeps square corners."""
    if not _WIN or not hwnd:
        return
    dwm = ctypes.windll.dwmapi

    def setattr_(attr: int, value: int) -> None:
        v = ctypes.c_int(value)
        dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))

    setattr_(DWMWA_USE_IMMERSIVE_DARK_MODE, 1)
    setattr_(DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND)
    r, g, b = (int(border.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    setattr_(DWMWA_BORDER_COLOR, r | (g << 8) | (b << 16))


def set_size(hwnd: int, width: int, height: int) -> None:
    """Resize (physical pixels) without showing, moving or focusing the window."""
    if not _WIN or not hwnd:
        return
    SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE = 0x2, 0x4, 0x10
    _SetWindowPos(hwnd, None, 0, 0, width, height, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE)


def show_at(hwnd: int, x: int, y: int) -> None:
    """Show a window at x, y (physical pixels) on top, without taking focus."""
    if not _WIN or not hwnd:
        return
    SWP_NOSIZE, SWP_NOACTIVATE = 0x1, 0x10
    _SetWindowPos(hwnd, _HWND_TOPMOST, x, y, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)


def move_to(hwnd: int, x: int, y: int) -> None:
    """Move without resizing, reordering or taking focus."""
    if _WIN and hwnd:
        _SetWindowPos(hwnd, None, x, y, 0, 0, 0x1 | 0x4 | 0x10)


def set_click_through(hwnd: int, on: bool) -> None:
    """Let mouse clicks pass through one of our see-through windows, or take them again."""
    if not _WIN or not hwnd:
        return
    style = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    _user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                           style | WS_EX_TRANSPARENT if on else style & ~WS_EX_TRANSPARENT)


def hide(hwnd: int) -> None:
    if _WIN and hwnd:
        _user32.ShowWindow(hwnd, 0)  # SW_HIDE


def show(hwnd: int) -> None:
    if _WIN and hwnd:
        _user32.ShowWindow(hwnd, 5)  # SW_SHOW


def place(hwnd: int, x: int, y: int, width: int, height: int) -> None:
    """Move, size and show a window on top, without taking focus (physical pixels)."""
    if not _WIN or not hwnd:
        return
    SWP_NOACTIVATE = 0x10
    _SetWindowPos(hwnd, _HWND_TOPMOST, x, y, width, height, SWP_NOACTIVATE)


def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """(left, top, right, bottom) in physical pixels."""
    if not _WIN or not hwnd:
        return None
    import ctypes.wintypes as wt

    r = wt.RECT()
    if not _user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return r.left, r.top, r.right, r.bottom


def cursor_pos() -> tuple[int, int]:
    if not _WIN:
        return 0, 0
    import ctypes.wintypes as wt

    p = wt.POINT()
    _user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def is_visible(hwnd: int) -> bool:
    return bool(_WIN and hwnd and _user32.IsWindowVisible(hwnd))


PARK = -32000


def park(hwnd: int) -> None:
    """'Hide' by moving far off-screen. The window stays shown, so its web page keeps
    drawing and can reappear instantly without stealing focus."""
    if not _WIN or not hwnd:
        return
    SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE = 0x1, 0x4, 0x10
    _SetWindowPos(hwnd, None, PARK, PARK, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)


def foreground() -> int | None:
    return _user32.GetForegroundWindow() if _WIN else None


def activate(hwnd: int | None) -> None:
    """Give a window the keyboard."""
    if _WIN and hwnd:
        _user32.SetForegroundWindow(_wt.HWND(hwnd))


def make_tool_window(hwnd: int, focusable: bool = False) -> None:
    """No taskbar button or Alt+Tab entry, and (unless focusable) never takes focus."""
    if not _WIN or not hwnd:
        return
    WS_EX_APPWINDOW = 0x00040000   # Windows Forms sets this; it forces a taskbar button
    style = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    style = (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
    style = style & ~WS_EX_NOACTIVATE if focusable else style | WS_EX_NOACTIVATE
    _user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)


def make_app_window(hwnd: int) -> None:
    """Undo make_tool_window: a normal window with a taskbar button. Call it while hidden."""
    if _WIN and hwnd:
        style = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        _user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style & ~(WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE))


def drop_taskbar_button(hwnd: int, focusable: bool = False) -> None:
    """Make a shown window a tool window and re-show it (without focus) so the
    taskbar notices and removes its button."""
    if not _WIN or not hwnd:
        return
    make_tool_window(hwnd, focusable)
    _user32.ShowWindow(hwnd, 0)   # SW_HIDE
    _user32.ShowWindow(hwnd, 4)   # SW_SHOWNOACTIVATE


def close_other_instances(title: str = "Airspace") -> int:
    """Close any other running Airspace (found by its bar window's title), so a new
    launch replaces the old one instead of stacking up. Returns how many were closed."""
    if not _WIN:
        return 0
    import ctypes.wintypes as wt

    me = os.getpid()
    pids: set[int] = set()

    def visit(hwnd, _):
        n = _user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        _user32.GetWindowTextW(hwnd, buf, n + 1)
        cls = ctypes.create_unicode_buffer(64)
        _user32.GetClassNameW(hwnd, cls, 64)
        if buf.value == title and cls.value.startswith("WindowsForms"):
            pid = wt.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value != me:
                pids.add(pid.value)
        return True

    _user32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)(visit), 0)
    kernel = ctypes.windll.kernel32
    closed = 0
    for pid in pids:
        handle = kernel.OpenProcess(0x0001, False, pid)   # PROCESS_TERMINATE
        if handle:
            closed += bool(kernel.TerminateProcess(handle, 0))
            kernel.CloseHandle(handle)
    return closed
