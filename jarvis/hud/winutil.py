"""Windows plumbing: global hotkey, lock-screen detection, window tweaks, the Jarvis icon."""
from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger("jarvis.win")
user32 = ctypes.WinDLL("user32", use_last_error=True)

MODS = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
MOD_NOREPEAT = 0x4000
NAMED_KEYS = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "f1": 0x70, "f2": 0x71, "f3": 0x72,
              "f4": 0x73, "f5": 0x74, "f6": 0x75, "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A,
              "f12": 0x7B}
WM_HOTKEY = 0x0312


def parse_hotkey(text: str) -> tuple[int, int]:
    mods, vk = 0, 0
    for part in text.lower().replace(" ", "").split("+"):
        if part in MODS:
            mods |= MODS[part]
        elif part in NAMED_KEYS:
            vk = NAMED_KEYS[part]
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
    if not vk:
        raise ValueError(f"can't understand hotkey {text!r}")
    return mods, vk


def pretty_hotkey(text: str) -> str:
    return "+".join(p.capitalize() if len(p) > 1 else p.upper() for p in text.replace(" ", "").split("+"))


def start_hotkey(text: str, callback) -> bool:
    """Register a system-wide hotkey; callback runs on a background thread."""
    mods, vk = parse_hotkey(text)
    ok = threading.Event()
    result = {"ok": False}

    def loop():
        if not user32.RegisterHotKey(None, 1, mods | MOD_NOREPEAT, vk):
            log.warning("hotkey %s is taken by another app (error %s)", text, ctypes.get_last_error())
            ok.set()
            return
        result["ok"] = True
        ok.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == WM_HOTKEY:
                try:
                    callback()
                except Exception:
                    log.exception("hotkey callback failed")

    threading.Thread(target=loop, name="hotkey", daemon=True).start()
    ok.wait(3)
    return result["ok"]


def is_locked() -> bool:
    """True while the Windows lock screen (or sign-in screen) is showing."""
    h = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
    if not h:
        return True
    try:
        return not user32.SwitchDesktop(h)
    finally:
        user32.CloseDesktop(h)


def find_window(title: str) -> int:
    """This process's top-level window with this title (falls back to a plain title search)."""
    import os
    pid, found = os.getpid(), []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if buf.value == title:
                found.append(hwnd)
        return True

    user32.EnumWindows(proto(each), 0)
    return found[0] if found else (user32.FindWindowW(None, title) or 0)


def show_window(hwnd: int, activate: bool):
    """Show without going through WinForms (keeps transparency, can skip stealing focus)."""
    user32.ShowWindowAsync(wintypes.HWND(hwnd), 5 if activate else 4)  # SW_SHOW / SW_SHOWNOACTIVATE


def hide_window(hwnd: int):
    user32.ShowWindowAsync(wintypes.HWND(hwnd), 0)


def sample_edges(hwnd: int) -> list[tuple[int, int, int]]:
    """Screen colours just inside the window's edges, where the face page draws nothing."""
    import mss
    r = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    pts = [(r.left + 4, r.top + 4), (r.left + 4, r.bottom - 5), (r.right - 5, (r.top + r.bottom) // 2)]
    with (mss.MSS() if hasattr(mss, "MSS") else mss.mss()) as s:
        return [tuple(s.grab({"left": x, "top": y, "width": 1, "height": 1}).pixel(0, 0)) for x, y in pts]


def make_tool_window(hwnd: int):
    """Keep the HUD out of the taskbar and Alt+Tab."""
    GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = -20, 0x80, 0x40000
    get = user32.GetWindowLongPtrW if hasattr(user32, "GetWindowLongPtrW") else user32.GetWindowLongW
    set_ = user32.SetWindowLongPtrW if hasattr(user32, "SetWindowLongPtrW") else user32.SetWindowLongW
    get.restype = ctypes.c_ssize_t
    get.argtypes = [wintypes.HWND, ctypes.c_int]
    set_.restype = ctypes.c_ssize_t
    set_.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    style = get(hwnd, GWL_EXSTYLE)
    set_(hwnd, GWL_EXSTYLE, (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW)


def bring_to_front(hwnd: int):
    if not hwnd:
        return
    try:
        # Tapping Alt lets a background app take focus legitimately after a hotkey press.
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def work_area() -> tuple[int, int, int, int]:
    """Screen area not covered by the taskbar (left, top, right, bottom) in physical pixels."""
    rect = wintypes.RECT()
    ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)  # SPI_GETWORKAREA
    return rect.left, rect.top, rect.right, rect.bottom


def scale_factor() -> float:
    try:
        return ctypes.windll.shcore.GetScaleFactorForDevice(0) / 100.0
    except Exception:
        return 1.0


def make_icon(size: int = 256):
    """Draw Junior's glowing dot (for the tray and shortcuts)."""
    from PIL import Image, ImageDraw, ImageFilter
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([s * .1, s * .1, s * .9, s * .9], fill=(40, 170, 255, 200))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(s * .08)))
    d = ImageDraw.Draw(img)
    d.ellipse([s * .24, s * .24, s * .76, s * .76], fill=(76, 201, 255, 255), outline=(220, 245, 255, 255),
              width=max(1, s // 48))
    d.ellipse([s * .32, s * .3, s * .54, s * .5], fill=(255, 255, 255, 190))
    return img


def set_rect(hwnd: int, x: int, y: int, w: int, h: int):
    """Place and size a window exactly (physical pixels), without activating it."""
    SWP_NOZORDER, SWP_NOACTIVATE = 0x4, 0x10
    user32.SetWindowPos(wintypes.HWND(hwnd), None, int(x), int(y), int(w), int(h), SWP_NOZORDER | SWP_NOACTIVATE)


def get_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def fullscreen_app_in_front(ignore: tuple[int, ...] = ()) -> bool:
    """True when a video, game or slideshow fills the whole screen."""
    fg = user32.GetForegroundWindow()
    if not fg or fg in ignore:
        return False
    cls = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(fg, cls, 64)
    if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd"):
        return False
    r = wintypes.RECT()
    user32.GetWindowRect(fg, ctypes.byref(r))
    mon = user32.MonitorFromWindow(fg, 2)

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        return False
    m = mi.rcMonitor
    return r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom


def ensure_icon(path: Path) -> Path:
    if not path.exists():
        img = make_icon(256)
        img.save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return path


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def idle_seconds() -> float:
    """Seconds since the user last touched the keyboard or mouse."""
    info = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO))
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 9999.0
    return max(0, ctypes.windll.kernel32.GetTickCount() - info.dwTime) / 1000.0


def cursor_pos() -> tuple[int, int]:
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def foreground() -> int:
    return user32.GetForegroundWindow() or 0


_SKIP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow",
                 "Windows.UI.Core.CoreWindow", "TopLevelWindowForOverflowXamlIsland", "XamlExplorerHostIslandWindow"}


def open_app_windows(ignore: tuple[int, ...] = ()) -> list[str]:
    """Titles of the app windows you can actually see (not minimised, not hidden/cloaked, not the desktop or
    taskbar). An empty list means the desktop is clear."""
    dwm = ctypes.WinDLL("dwmapi")
    out: list[str] = []
    GW_OWNER, GWL_EXSTYLE, WS_EX_TOOLWINDOW = 4, -20, 0x80

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if hwnd in ignore or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        if user32.GetWindow(hwnd, GW_OWNER) or user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
            return True
        cloaked = wintypes.DWORD()
        dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if cloaked.value:
            return True
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        if cls.value in _SKIP_CLASSES:
            return True
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        if (r.right - r.left) < 200 or (r.bottom - r.top) < 120:
            return True
        title = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title, 256)
        if title.value:
            out.append(title.value)
        return True

    user32.EnumWindows(each, 0)
    return out