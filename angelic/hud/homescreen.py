"""Angelic as the home screen, when you ask for it: a window over the whole screen that stays behind every app, as a desktop does.

Nothing but him: no icons, no shortcuts. The taskbar slides out of sight while he is there (Windows' own "hide the taskbar automatically";
the mouse at the bottom edge brings it up), and is put back as it was when he leaves. Your files on the desktop are not touched."""
from __future__ import annotations

import ctypes
import logging
import os
import re
import threading
import time
from ctypes import wintypes
from datetime import datetime, timedelta
from pathlib import Path

from . import winutil

log = logging.getLogger("angelic.homescreen")
TITLE = "Angelic Celestial Planetary AI Home"
WEB = Path(__file__).parent / "web"
EVENTS = {"state", "config", "you", "hearing", "reply", "tool", "tool_done", "level"}          # (questions and permissions open the chat panel)
BOTTOM, TOP, KEEP = 1, 0, 0x1 | 0x2 | 0x10          # SWP_NOSIZE | NOMOVE | NOACTIVATE


# ── readings (the panel shows them too) ──
_seen: dict = {"at": 0.0, "out": None, "net": None, "cpu": None, "slow_at": 0.0, "heat": None, "free": None}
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
        b, times = psutil.sensors_battery(), psutil.cpu_times()      # (measured here: psutil's own percentage is reset by whoever else asks for it)
        busy, whole, was = sum(times) - times.idle, sum(times), _seen["cpu"]
        cpu = max(0.0, min(100.0, (busy - was[0]) / (whole - was[1]) * 100)) if was and whole > was[1] else psutil.cpu_percent(0.1)
        _seen["cpu"] = (busy, whole)
        out = {"cpu": round(cpu, 1), "ram": psutil.virtual_memory().percent, "net": round(rate, 1), "battery": round(b.percent) if b else None,
               "plugged": bool(b and b.power_plugged), "heat": _seen["heat"], "free": _seen["free"], **brain(hud)}
        _seen.update(at=time.time(), out=out)
        return out


def own_name(model: str) -> str:
    """"Qwen3.5-4B-Q4_K_M" -> "Qwen3.5-4B"."""
    return re.sub(r"[-_.]I?Q\d.*$|\.gguf$", "", str(model or "my own brain"), flags=re.I)


def brain(hud) -> dict:
    """The model he thinks with and how long it takes, in a few words."""
    r = getattr(hud, "router", None)
    if r is None:
        return {"brain": "", "secs": None, "online": None}
    if r.mode != "online":
        return {"brain": "offline brain on this laptop", "secs": None, "online": False}
    if getattr(r, "pinned", "") == "local" and getattr(r, "local", None) is not None:      # the one they chose, by its name
        return {"brain": f"{own_name(r.local.brain.model)}, on this laptop", "secs": None, "online": True}
    b = next((b for b in r.brains if b.name == r.active_name), None) or next(iter(r.usable()), None)      # before the first answer: the one that will be asked
    name = str(b.model).split("/")[-1].removesuffix(":free") if b is not None and b.model else ""
    name = re.sub(r"-\d+b\b.*$", "", name)                               # "nemotron-3.5-super-vl-120b-a12b": its size says nothing to a person
    return {"brain": name, "secs": round(b.avg_seconds, 1) if b is not None and b.avg_seconds else None, "online": True}


# ── the taskbar ──
class _Bar(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uCallbackMessage", wintypes.UINT), ("uEdge", wintypes.UINT), ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]


def taskbar(state: int | None = None) -> int:
    """How the taskbar behaves (bit 1 = hides by itself); with `state`: set it."""
    send, bar = ctypes.WinDLL("shell32").SHAppBarMessage, _Bar()
    send.argtypes, send.restype = [wintypes.DWORD, ctypes.POINTER(_Bar)], ctypes.c_size_t
    bar.cbSize = ctypes.sizeof(_Bar)
    if state is not None:
        bar.hWnd, bar.lParam = winutil.user32.FindWindowW("Shell_TrayWnd", None), state
        send(0xA, ctypes.byref(bar))                 # ABM_SETSTATE
        return state
    return int(send(0x4, ctypes.byref(bar)))         # ABM_GETSTATE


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

class HomeScreen:
    def __init__(self, hud):
        self.hud, self.window, self.hwnd, self.lock = hud, None, 0, threading.Lock()
        self.seen = False                    # is any of it to be seen now, or do your windows cover all of it?

    @property
    def shown(self) -> bool:
        return self.window is not None

    def on(self) -> bool:
        """Take the place of the desktop. False when it was there already."""
        import webview
        with self.lock:
            if self.window is not None:
                return False
            self._hide_taskbar()
            l, t, r, b = self._space()
            w = webview.create_window(TITLE, url=str(WEB / "home.html"), js_api=HomeBridge(self), x=l, y=t, width=r - l, height=b - t, frameless=True, easy_drag=False,
                                      resizable=False, hidden=True, focus=False, shadow=False, background_color="#02050A")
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
            self.window, self.seen = w, True
        self.hud._state_set("home_screen", True)
        threading.Thread(target=self._stay, args=(w,), name="homescreen", daemon=True).start()
        self.hud.update_dot()
        log.info("home screen on")
        return True

    def off(self) -> bool:
        """The normal desktop again."""
        with self.lock:
            w, self.window, self.hwnd, self.seen = self.window, None, 0, False
        self.hud._state_set("home_screen", False)
        self.show_taskbar()
        if w is None:
            return False
        try:
            w.destroy()                          # (its memory is given back)
        except Exception:
            log.exception("home screen")
        self.hud.update_dot()
        log.info("home screen off")
        return True

    @staticmethod
    def _space() -> tuple[int, int, int, int]:
        """The whole screen."""
        return 0, 0, winutil.user32.GetSystemMetrics(0), winutil.user32.GetSystemMetrics(1)

    def _hide_taskbar(self):
        was = taskbar()
        if self.hud._state_get("taskbar_was") is None:          # (still there after a crash: that is the real one)
            self.hud._state_set("taskbar_was", was)
        taskbar(was | 1)

    def show_taskbar(self):
        """As it was before he became the home screen. Also when Angelic closes, or was cut off before he could do it."""
        was = self.hud._state_get("taskbar_was")
        if was is not None:
            taskbar(int(was))
            self.hud._state_set("taskbar_was", None)

    def _covered(self) -> bool:
        """Do other windows lie over all of it? Then nothing needs to be drawn."""
        find, up = winutil.user32.WindowFromPoint, winutil.user32.GetAncestor
        find.argtypes, find.restype, up.argtypes, up.restype = [wintypes.POINT], wintypes.HWND, [wintypes.HWND, wintypes.UINT], wintypes.HWND
        l, t, r, b = self._space()
        return not any(up(find(wintypes.POINT(int(l + (r - l) * x), int(t + (b - t) * y))), 2) == self.hwnd for x in (.06, .3, .5, .7, .94) for y in (.08, .3, .5, .7, .9))

    def event(self, event: dict):
        if self.window is not None and event["type"] in EVENTS:
            self.hud._js(self.window, event)

    def _place(self, where: int):
        if self.hwnd:
            winutil.user32.SetWindowPos(wintypes.HWND(self.hwnd), wintypes.HWND(where), 0, 0, 0, 0, KEEP)

    def _stay(self, w):
        """Cover exactly the space above the taskbar, and come back over the Windows desktop when that is shown (Win+D)."""
        name, stuck = ctypes.create_unicode_buffer(64), 0
        while self.window is w:
            time.sleep(0.6)
            try:
                front = winutil.foreground()
                winutil.user32.GetClassNameW(wintypes.HWND(front), name, 64)
                if name.value in ("Progman", "WorkerW") and self.window is w:
                    self._place(TOP)
                l, t, r, b = self._space()
                # the taskbar stays up for as long as it has the keyboard, also when the mouse has long left it: he takes that over
                stuck = stuck + 1 if name.value == "Shell_TrayWnd" and winutil.cursor_pos()[1] < b - 80 and not winutil.open_app_windows(ignore=(self.hwnd,)) else 0
                if stuck >= 3 and self.window is w:
                    stuck = 0
                    winutil.bring_to_front(self.hwnd)
                    self._place(BOTTOM)
                if self.window is w and winutil.get_rect(self.hwnd) != (l, t, r, b):
                    winutil.set_rect(self.hwnd, l, t, r - l, b - t)
                seen = not (self._covered() or getattr(self.hud, "locked", False))
                if seen != self.seen and self.window is w:
                    self.seen = seen
                    self.hud._js(w, {"type": "seen", "on": seen})
                    self.hud.update_dot()
            except Exception:
                log.debug("home screen place", exc_info=True)
