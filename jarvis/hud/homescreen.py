"""Junior as the home screen, when you ask for it: a window over the whole desktop that stays behind every app, as a desktop does.

The taskbar stays (it is how you reach open programs). What was on the desktop is on it too: the same files, folders and shortcuts, opened
by a click. Nothing in Windows is changed: leaving it (or closing Junior) simply shows the normal desktop again."""
from __future__ import annotations

import base64
import ctypes
import logging
import os
import subprocess
import threading
import time
from ctypes import wintypes
from datetime import datetime, timedelta
from pathlib import Path

from . import winutil

log = logging.getLogger("junior.homescreen")
TITLE = "AAT Junior Home"
WEB = Path(__file__).parent / "web"
EVENTS = {"state", "config", "you", "hearing", "reply", "tool", "level"}          # (questions and permissions open the chat panel)
SPECIAL = [("This PC", "::{20D04FE0-3AEA-1069-A2D8-08002B30309D}"), ("Recycle Bin", "::{645FF040-5081-101B-9F08-00AA002F954E}")]
BOTTOM, TOP, KEEP = 1, 0, 0x1 | 0x2 | 0x10          # SWP_NOSIZE | NOMOVE | NOACTIVATE


# ── readings (the panel shows them too) ──
_seen: dict = {"at": 0.0, "out": None, "net": None, "slow_at": 0.0, "heat": None, "free": None}
_reading = threading.Lock()


def vitals(hud) -> dict:
    """What the laptop is doing now. Cheap: one reading a second at most, heat and disk every 20 seconds."""
    import psutil
    with _reading:
        now = time.time()
        if _seen["out"] is not None and now - _seen["at"] < 1:
            return _seen["out"]
        io, last = psutil.net_io_counters(), _seen["net"]
        total = io.bytes_recv + io.bytes_sent
        rate = max(0.0, (total - last[1]) / max(0.2, now - last[0]) / 1000) if last else 0.0
        _seen["net"] = (now, total)
        if now - _seen["slow_at"] > 20:
            _seen["slow_at"] = now
            try:
                from .. import cooling
                t = cooling.processor()
                _seen["heat"] = round(t) if t else None
            except Exception:
                _seen["heat"] = None
            try:
                _seen["free"] = round(psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\").free / 1e9)
            except OSError:
                _seen["free"] = None
        b = psutil.sensors_battery()
        out = {"cpu": psutil.cpu_percent(), "ram": psutil.virtual_memory().percent, "net": round(rate, 1), "battery": round(b.percent) if b else None,
               "plugged": bool(b and b.power_plugged), "heat": _seen["heat"], "free": _seen["free"], **brain(hud)}
        _seen.update(at=now, out=out)
        return out


def brain(hud) -> dict:
    """The model he thinks with and how long it takes, in a few words."""
    r = getattr(hud, "router", None)
    if r is None:
        return {"brain": "", "secs": None, "online": None}
    if r.mode != "online":
        return {"brain": "offline brain on this laptop", "secs": None, "online": False}
    b = next((b for b in r.brains if b.name == r.active_name), None)
    name = str(b.model).split("/")[-1].removesuffix(":free") if b is not None and b.model else ""
    return {"brain": name, "secs": round(b.avg_seconds, 1) if b is not None and b.avg_seconds else None, "online": True}


# ── what is on the desktop ──
class _FileInfo(ctypes.Structure):
    _fields_ = [("hIcon", wintypes.HANDLE), ("iIcon", ctypes.c_int), ("dwAttributes", wintypes.DWORD), ("szDisplayName", wintypes.WCHAR * 260), ("szTypeName", wintypes.WCHAR * 80)]


def picture(what: str) -> str:
    """The icon Windows shows for a file, a shortcut or a special folder, as a picture for the page. "" when it has none."""
    shell, ole, info, pidl = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32"), _FileInfo(), ctypes.c_void_p()
    shell.SHParseDisplayName.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), wintypes.ULONG, ctypes.c_void_p]
    shell.SHGetFileInfoW.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_FileInfo), wintypes.UINT, wintypes.UINT]
    shell.SHGetFileInfoW.restype = ctypes.c_size_t
    ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    if shell.SHParseDisplayName(what, None, ctypes.byref(pidl), 0, None) != 0:
        return ""
    try:
        if not shell.SHGetFileInfoW(pidl, 0, ctypes.byref(info), ctypes.sizeof(info), 0x100 | 0x8) or not info.hIcon:      # SHGFI_ICON | SHGFI_PIDL
            return ""
        import clr
        clr.AddReference("System.Drawing")
        from System import IntPtr
        from System.Drawing import Icon
        from System.Drawing.Imaging import ImageFormat
        from System.IO import MemoryStream
        ico = Icon.FromHandle(IntPtr(info.hIcon))
        out = MemoryStream()
        bmp = ico.ToBitmap()
        bmp.Save(out, ImageFormat.Png)
        bmp.Dispose()
        return "data:image/png;base64," + base64.b64encode(bytes(out.ToArray())).decode()
    except Exception:
        log.debug("no icon for %s", what, exc_info=True)
        return ""
    finally:
        if info.hIcon:
            destroy = ctypes.WinDLL("user32").DestroyIcon
            destroy.argtypes = [wintypes.HANDLE]
            destroy(info.hIcon)
        ole.CoTaskMemFree(pidl)


def desktop_folders() -> list[Path]:
    """Your desktop (wherever Windows keeps it, OneDrive too) and the one shared by everybody on this laptop."""
    out = []
    for csidl in (0x10, 0x19):
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.WinDLL("shell32").SHGetFolderPathW(None, csidl, None, 0, buf) == 0 and buf.value and Path(buf.value) not in out:
            out.append(Path(buf.value))
    return out


def on_desktop() -> list[tuple[str, str]]:
    """(name, path) of everything that can be seen on the desktop: folders first, then shortcuts and files by name."""
    rows = []
    for folder in desktop_folders():
        try:
            for p in os.scandir(folder):
                if p.stat(follow_symlinks=False).st_file_attributes & 0x6:             # hidden or system
                    continue
                shortcut = p.name.lower().endswith((".lnk", ".url"))
                rows.append((not p.is_dir(), not shortcut, p.name.rsplit(".", 1)[0] if shortcut else p.name, p.path))
        except OSError:
            continue
    rows.sort(key=lambda r: (r[0], r[1], r[2].casefold()))
    return SPECIAL + [(r[2], r[3]) for r in rows]


def agenda(scheduler, most: int = 6) -> list[dict]:
    """The next reminders, alarms and timers, with the time as you'd say it."""
    out, today = [], datetime.now().date()
    for r in (scheduler.pending() if scheduler is not None else [])[:most]:
        d = datetime.fromtimestamp(r["due"])
        day = "" if d.date() == today else "Tomorrow " if d.date() == today + timedelta(days=1) else d.strftime("%a ") if (d.date() - today).days < 7 else d.strftime("%d %b ")
        out.append({"when": f"{day}{d:%H:%M}", "text": str(r["text"] or r["kind"]).strip().capitalize()[:140]})
    return out


class HomeBridge:
    """What the home screen's page may ask for: only its own things, and to open what it lists itself."""

    def __init__(self, home: "HomeScreen"):
        self._home, self._hud = home, home.hud

    def ready(self):
        return self._hud.info()

    def ask(self, text):
        self._hud.submit(str(text)[:4000], voice=False)
        return True

    def listen(self):
        self._hud.start_listening()
        return True

    def cancel_listen(self):
        self._hud.cancel_listening()
        return True

    def stop(self):
        self._hud.stop()
        return True

    def chat(self):
        self._hud.show_panel(focus=True)
        return True

    def leave(self):
        threading.Thread(target=self._home.off, daemon=True).start()
        return True

    def vitals(self):
        return vitals(self._hud)

    def agenda(self):
        return agenda(getattr(self._hud, "scheduler", None))

    def items(self):
        return self._home.items()

    def open_item(self, n):
        return self._home.open_item(n)

    def apps(self):
        return self._home.apps()

    def open_app(self, n):
        return self._home.open_app(n)


class HomeScreen:
    def __init__(self, hud):
        self.hud, self.window, self.hwnd, self.lock = hud, None, 0, threading.Lock()
        self._items: list[tuple[str, str]] = []
        self._pictures: dict[tuple, str] = {}
        self._apps: list[dict] = []

    @property
    def shown(self) -> bool:
        return self.window is not None

    def on(self) -> bool:
        """Take the place of the desktop. False when it was there already."""
        import webview
        with self.lock:
            if self.window is not None:
                return False
            l, t, r, b = winutil.work_area()
            w = webview.create_window(TITLE, url=str(WEB / "home.html"), js_api=HomeBridge(self), x=l, y=t, width=r - l, height=b - t, frameless=True, easy_drag=False,
                                      resizable=False, hidden=True, focus=False, shadow=False, background_color="#070C12")
            if not w.events.loaded.wait(20):
                log.warning("the home screen is slow to load")
            self.hwnd = winutil.find_window(TITLE)
            if not self.hwnd:
                w.destroy()
                raise RuntimeError("the home screen's window didn't open")
            winutil.make_tool_window(self.hwnd)
            winutil.set_rect(self.hwnd, l, t, r - l, b - t)
            w.native.Activated += lambda *a: self._place(BOTTOM)          # a click on it never brings it over your apps
            self._place(BOTTOM)
            winutil.show_window(self.hwnd, activate=False)
            self.window = w
        self.hud._state_set("home_screen", True)
        threading.Thread(target=self._stay, args=(w,), name="homescreen", daemon=True).start()
        self.hud.update_dot()
        log.info("home screen on")
        return True

    def off(self) -> bool:
        """The normal desktop again."""
        with self.lock:
            w, self.window, self.hwnd = self.window, None, 0
        self.hud._state_set("home_screen", False)
        if w is None:
            return False
        try:
            w.destroy()                          # (its memory is given back)
        except Exception:
            log.exception("home screen")
        self.hud.update_dot()
        log.info("home screen off")
        return True

    def event(self, event: dict):
        if self.window is not None and event["type"] in EVENTS:
            self.hud._js(self.window, event)

    def _place(self, where: int):
        if self.hwnd:
            winutil.user32.SetWindowPos(wintypes.HWND(self.hwnd), wintypes.HWND(where), 0, 0, 0, 0, KEEP)

    def _stay(self, w):
        """Cover exactly the space above the taskbar, and come back over the Windows desktop when that is shown (Win+D)."""
        name = ctypes.create_unicode_buffer(64)
        while self.window is w:
            time.sleep(0.6)
            try:
                front = winutil.foreground()
                winutil.user32.GetClassNameW(wintypes.HWND(front), name, 64)
                if name.value in ("Progman", "WorkerW") and self.window is w:
                    self._place(TOP)
                l, t, r, b = winutil.work_area()
                if self.window is w and winutil.get_rect(self.hwnd) != (l, t, r, b):
                    winutil.set_rect(self.hwnd, l, t, r - l, b - t)
            except Exception:
                log.debug("home screen place", exc_info=True)

    # ── the desktop and the apps, by the number the page was given ──
    def items(self) -> list[dict]:
        ctypes.WinDLL("ole32").CoInitializeEx(None, 0)
        self._items = on_desktop()
        out = []
        for n, (name, path) in enumerate(self._items):
            try:
                key = (path, 0 if path.startswith("::") else os.stat(path).st_mtime)
            except OSError:
                key = (path, 0)
            if key not in self._pictures:
                self._pictures[key] = picture(path)
            out.append({"id": n, "name": name, "icon": self._pictures[key]})
        return out

    def open_item(self, n) -> bool:
        try:
            path = self._items[int(n)][1] if int(n) >= 0 else ""
        except (ValueError, IndexError, TypeError):
            return False
        if not path:
            return False
        if path.startswith("::"):
            subprocess.Popen(["explorer.exe", path])
            return True
        try:
            os.startfile(path)
            return True
        except OSError as e:
            log.info("couldn't open %s: %s", path, e)
            return False

    def apps(self) -> list[dict]:
        from ..tools.apps import start_apps
        self._apps = sorted(start_apps(), key=lambda a: a["Name"].casefold())
        return [{"id": n, "name": a["Name"]} for n, a in enumerate(self._apps)]

    def open_app(self, n) -> bool:
        try:
            app = self._apps[int(n)] if int(n) >= 0 else None
        except (ValueError, IndexError, TypeError):
            return False
        if app is None:
            return False
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app['AppID']}"])
        return True
