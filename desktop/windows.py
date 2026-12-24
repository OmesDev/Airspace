"""Top-level windows: list them, bring one to the front, minimize/maximize/close."""

from __future__ import annotations

import ctypes
import os
import sys
import time
from dataclasses import dataclass

_WIN = sys.platform == "win32"
if _WIN:
    import ctypes.wintypes as wt

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    dwmapi = ctypes.windll.dwmapi
    user32.SetForegroundWindow.argtypes = [wt.HWND]
    user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
    user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]

SKIP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow"}
SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE, SW_SHOW = 3, 6, 9, 5
WM_CLOSE = 0x0010


@dataclass
class Window:
    hwnd: int
    title: str
    app: str            # process name without .exe, e.g. "chrome", "Discord"
    minimized: bool = False

    def label(self) -> str:
        return f'"{self.title}" ({self.app}{", minimized" if self.minimized else ""})'


def _own(hwnd) -> bool:
    """Airspace's own windows (bar, bubble, settings) live in this process."""
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()


def _title(hwnd) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if not n:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _class(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, buf, 128)
    return buf.value


def _cloaked(hwnd) -> bool:
    """Windows on another virtual desktop or suspended UWP apps are 'cloaked'."""
    val = ctypes.c_int(0)
    dwmapi.DwmGetWindowAttribute(wt.HWND(hwnd), 14, ctypes.byref(val), ctypes.sizeof(val))
    return bool(val.value)


_proc_cache: dict[int, str] = {}


def app_name(hwnd) -> str:
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value in _proc_cache:
        return _proc_cache[pid.value]
    name = ""
    h = kernel32.OpenProcess(0x1000, False, pid.value)   # PROCESS_QUERY_LIMITED_INFORMATION
    if h:
        buf = ctypes.create_unicode_buffer(520)
        size = wt.DWORD(520)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            name = os.path.splitext(os.path.basename(buf.value))[0]
        kernel32.CloseHandle(h)
    if name == "ApplicationFrameHost":   # UWP apps (Settings, Calculator): the title says which
        name = ""
    _proc_cache[pid.value] = name
    return name


def list_windows() -> list[Window]:
    """Real app windows, front to back (the first is usually the active one)."""
    if not _WIN:
        return []
    out: list[Window] = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def each(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):   # GW_OWNER: dialogs' owners list them
            return True
        title = _title(hwnd)
        if (not title or _class(hwnd) in SKIP_CLASSES or _own(hwnd)
                or title == "Airspace" or title.startswith(("Airspace reply", "Airspace pointer", "Airspace Settings"))):
            return True
        ex = user32.GetWindowLongW(hwnd, -20)
        if ex & 0x80 and not ex & 0x40000:       # tool windows (no taskbar button)
            return True
        if _cloaked(hwnd):
            return True
        out.append(Window(int(hwnd), title, app_name(hwnd), bool(user32.IsIconic(hwnd))))
        return True

    user32.EnumWindows(each, 0)
    return out


def foreground() -> Window | None:
    if not _WIN:
        return None
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    title = _title(hwnd)
    if _own(hwnd):
        wins = list_windows()
        return wins[0] if wins else None
    return Window(int(hwnd), title, app_name(hwnd), bool(user32.IsIconic(hwnd)))


def reclaim_focus() -> None:
    """If Airspace's own bar has the keyboard (you typed there), give it back to the
    window you were using, so keys go to the right place."""
    if not _WIN:
        return
    fg = user32.GetForegroundWindow()
    if fg and _own(fg):
        wins = list_windows()
        if wins:
            focus(wins[0].hwnd)


def find(query: str, windows: list[Window] | None = None) -> Window | None:
    """Best match for a title or app name ("discord", "chrome", "notepad")."""
    q = query.strip().lower()
    if not q:
        return None
    wins = windows if windows is not None else list_windows()
    for test in (lambda w: w.app.lower() == q,
                 lambda w: w.title.lower() == q,
                 lambda w: w.title.lower().endswith(" - " + q) or w.title.lower().startswith(q + " - "),
                 lambda w: q in w.title.lower(),
                 lambda w: q in w.app.lower()):
        for w in wins:
            if test(w):
                return w
    return None


def focus(hwnd: int, timeout: float = 1.0) -> bool:
    """Bring a window to the front. Windows only lets the foreground app do this, so
    borrow the foreground thread's input queue (and fall back to an Alt tap)."""
    if not _WIN:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    if user32.GetForegroundWindow() == hwnd:
        return True
    fg = user32.GetForegroundWindow()
    me = kernel32.GetCurrentThreadId()
    other = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = bool(other and other != me and user32.AttachThreadInput(me, other, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(me, other, False)
    if user32.GetForegroundWindow() != hwnd:
        VK_MENU, KEYUP = 0x12, 0x2
        user32.keybd_event(VK_MENU, 0, 0, 0)
        user32.SetForegroundWindow(hwnd)
        user32.keybd_event(VK_MENU, 0, KEYUP, 0)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if user32.GetForegroundWindow() == hwnd:
            return True
        time.sleep(0.03)
    return False


def show(hwnd: int, how: str) -> None:
    if how == "close":
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    else:
        user32.ShowWindow(hwnd, {"minimize": SW_MINIMIZE, "maximize": SW_MAXIMIZE,
                                 "restore": SW_RESTORE}[how])


SPOTS = {"top_left": (0, 0), "top": (.5, 0), "top_right": (1, 0), "left": (0, .5), "center": (.5, .5),
         "right": (1, .5), "bottom_left": (0, 1), "bottom": (.5, 1), "bottom_right": (1, 1)}


def screen_size() -> tuple[int, int]:
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def _visible_rect(hwnd: int) -> tuple[int, int, int, int]:
    """What you see of a window: its rectangle without the invisible resize borders."""
    r = wt.RECT()
    if dwmapi.DwmGetWindowAttribute(wt.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)):
        return rect(hwnd)
    return r.left, r.top, r.right, r.bottom


def where(w: "Window") -> str:
    """" at 588,242 to 781,435": a window's place on the 0-999 grid the AI uses."""
    if not _WIN or w.minimized:
        return ""
    if user32.IsZoomed(w.hwnd):
        return " maximized"
    sw, sh = screen_size()
    l, t, r, b = _visible_rect(w.hwnd)
    return f" at {l * 1000 // sw},{t * 1000 // sh} to {r * 1000 // sw},{b * 1000 // sh}"


def placed(size: tuple[int, int], area: tuple[int, int, int, int], spot: str) -> tuple[int, int]:
    """Top-left corner that puts a window of this size at a spot in an area."""
    fx, fy = SPOTS[spot]
    l, t, r, b = area
    return round(l + (r - l - size[0]) * fx), round(t + (b - t - size[1]) * fy)


def move(hwnd: int, spot: str | None = None, xy: tuple[int, int] | None = None,
         size: tuple[int, int] | None = None) -> bool:
    """Put a window at a spot (above the taskbar) or a point, and/or resize it, in pixels.
    Sizes and places are of the part you see. True if it ended up there."""
    if user32.IsIconic(hwnd) or user32.IsZoomed(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
        time.sleep(0.25)
    outer, seen = rect(hwnd), _visible_rect(hwnd)
    w, h = size or (seen[2] - seen[0], seen[3] - seen[1])
    if spot:
        area = wt.RECT()
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)      # SPI_GETWORKAREA
        x, y = placed((w, h), (area.left, area.top, area.right, area.bottom), spot)
    else:
        x, y = xy or seen[:2]
    extra_w = (outer[2] - outer[0]) - (seen[2] - seen[0])
    extra_h = (outer[3] - outer[1]) - (seen[3] - seen[1])
    user32.SetWindowPos(wt.HWND(hwnd), None, x + outer[0] - seen[0], y + outer[1] - seen[1],
                        w + extra_w, h + extra_h, 0x4 | 0x10)             # same order, no focus
    time.sleep(0.1)
    now = _visible_rect(hwnd)
    return abs(now[0] - x) <= 3 and abs(now[1] - y) <= 3


def at(x: int, y: int) -> int:
    """The top-level window at a point."""
    user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [wt.POINT], wt.HWND
    user32.GetAncestor.argtypes, user32.GetAncestor.restype = [wt.HWND, wt.UINT], wt.HWND
    hwnd = user32.WindowFromPoint(wt.POINT(x, y))
    return (user32.GetAncestor(hwnd, 2) or 0) if hwnd else 0


def exists(hwnd: int) -> bool:
    return bool(user32.IsWindow(wt.HWND(hwnd)))


def rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def wait_for(query: str, timeout: float = 8.0, exclude: set[int] | None = None) -> Window | None:
    """Wait until a window matching query exists (e.g. after launching an app)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        wins = [w for w in list_windows() if not exclude or w.hwnd not in exclude]
        w = find(query, wins)
        if w:
            return w
        time.sleep(0.1)
    return None
