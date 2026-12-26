"""Angelic's figure on the desktop: one small see-through window of his own, on one thread of its own.

Windows itself does the hard part (UpdateLayeredWindow): only the cells he is painted on exist for the mouse, everything around him is
the app behind. The window never takes the focus. He floats, so he is always drawn anew: often when he does something, slowly at rest, and
not at all while he is hidden (locked, a full-screen app, Angelic working on the screen).

He stays inside the work area (a taskbar on any side), keeps off the line you are typing on and off Angelic's panel, and hides for a moment
when there is no room left. Whatever goes wrong here ends this thread only: `able` turns False and the orb takes his place again.
"""
from __future__ import annotations

import collections
import ctypes
import logging
import math
import queue
import random
import threading
import time
from ctypes import wintypes as wt

import numpy as np

from .. import festive
from . import dances, pixel, spirit
from .. import naming

log = logging.getLogger("angelic.body")
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
LOOKS = {"guard": "guard", "fight": "guard", "scared": "scared", "hide": "scared", "sweep": "care", "meditate": "calm", "magic": "think"}      # moves with a colour of their own
HOLDS = {"listening": "listen", "thinking": "think", "speaking": "talk", "asking": "ask"}
POSES = {"": ("stand", ""), "sit": ("sit", ""), "read": ("sit", "read"), "meditate": ("stand", "meditate"), "sleep": ("sleep", ""), "lean": ("lean", "")}      # an order: posture, gesture
MARGIN = 22                       # cells between his middle and the edge of the screen


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("proc", WNDPROC), ("a", ctypes.c_int), ("b", ctypes.c_int), ("inst", wt.HINSTANCE), ("icon", wt.HICON),
                ("cursor", wt.HANDLE), ("back", wt.HBRUSH), ("menu", wt.LPCWSTR), ("name", wt.LPCWSTR)]


class BLEND(ctypes.Structure):
    _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("format", ctypes.c_ubyte)]


class INFO(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("w", wt.LONG), ("h", wt.LONG), ("planes", wt.WORD), ("bits", wt.WORD), ("comp", wt.DWORD), ("image", wt.DWORD),
                ("xp", wt.LONG), ("yp", wt.LONG), ("used", wt.DWORD), ("imp", wt.DWORD), ("colours", wt.DWORD * 3)]


class GUI(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("flags", wt.DWORD), ("active", wt.HWND), ("focus", wt.HWND), ("capture", wt.HWND), ("menu", wt.HWND),
                ("move", wt.HWND), ("caret", wt.HWND), ("rc", wt.RECT)]


def _dlls():
    """Own copies of the libraries, with every argument's type said: no other module's settings can change them."""
    u, g, k = (ctypes.WinDLL(n, use_last_error=True) for n in ("user32", "gdi32", "kernel32"))
    P, H = ctypes.POINTER, wt.HWND
    for lib, name, res, args in (
            (u, "DefWindowProcW", LRESULT, (H, wt.UINT, wt.WPARAM, wt.LPARAM)), (u, "RegisterClassW", wt.ATOM, (P(WNDCLASS),)),
            (u, "CreateWindowExW", H, (wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, *[ctypes.c_int] * 4, H, wt.HMENU, wt.HINSTANCE, wt.LPVOID)),
            (u, "GetWindowLongW", wt.LONG, (H, ctypes.c_int)), (u, "SetWindowLongW", wt.LONG, (H, ctypes.c_int, wt.LONG)),
            (u, "DestroyWindow", wt.BOOL, (H,)), (u, "ShowWindow", wt.BOOL, (H, ctypes.c_int)), (u, "LoadCursorW", wt.HANDLE, (wt.HINSTANCE, wt.LPVOID)),
            (u, "UpdateLayeredWindow", wt.BOOL, (H, wt.HDC, P(wt.POINT), P(wt.SIZE), wt.HDC, P(wt.POINT), wt.DWORD, P(BLEND), wt.DWORD)),
            (u, "SetWindowPos", wt.BOOL, (H, H, *[ctypes.c_int] * 4, wt.UINT)), (u, "GetDC", wt.HDC, (H,)), (u, "ReleaseDC", ctypes.c_int, (H, wt.HDC)),
            (u, "PeekMessageW", wt.BOOL, (P(wt.MSG), H, wt.UINT, wt.UINT, wt.UINT)), (u, "TranslateMessage", wt.BOOL, (P(wt.MSG),)),
            (u, "DispatchMessageW", LRESULT, (P(wt.MSG),)), (u, "SetCapture", H, (H,)), (u, "ReleaseCapture", wt.BOOL, ()),
            (u, "MsgWaitForMultipleObjects", wt.DWORD, (wt.DWORD, P(wt.HANDLE), wt.BOOL, wt.DWORD, wt.DWORD)), (u, "GetCursorPos", wt.BOOL, (P(wt.POINT),)),
            (u, "GetForegroundWindow", H, ()), (u, "GetWindowRect", wt.BOOL, (H, P(wt.RECT))), (u, "GetWindowThreadProcessId", wt.DWORD, (H, P(wt.DWORD))),
            (u, "GetGUIThreadInfo", wt.BOOL, (wt.DWORD, P(GUI))), (u, "ClientToScreen", wt.BOOL, (H, P(wt.POINT))), (u, "GetClassNameW", ctypes.c_int, (H, wt.LPWSTR, ctypes.c_int)),
            (u, "SystemParametersInfoW", wt.BOOL, (wt.UINT, wt.UINT, wt.LPVOID, wt.UINT)), (u, "MonitorFromPoint", wt.HMONITOR, (wt.POINT, wt.DWORD)),
            (g, "CreateCompatibleDC", wt.HDC, (wt.HDC,)), (g, "SelectObject", wt.HGDIOBJ, (wt.HDC, wt.HGDIOBJ)), (g, "DeleteObject", wt.BOOL, (wt.HGDIOBJ,)),
            (g, "DeleteDC", wt.BOOL, (wt.HDC,)), (g, "CreateDIBSection", wt.HBITMAP, (wt.HDC, P(INFO), wt.UINT, P(ctypes.c_void_p), wt.HANDLE, wt.DWORD)),
            (k, "GetModuleHandleW", wt.HMODULE, (wt.LPCWSTR,)), (k, "CreateEventW", wt.HANDLE, (wt.LPVOID, wt.BOOL, wt.BOOL, wt.LPCWSTR)),
            (k, "SetEvent", wt.BOOL, (wt.HANDLE,)), (k, "CloseHandle", wt.BOOL, (wt.HANDLE,))):
        f = getattr(lib, name)
        f.restype, f.argtypes = res, args
    return u, g, k


def cell_size(dpi: int) -> int:
    """Whole screen pixels per cell, so he is sharp at every scaling: 2 at 100%, 3 at 125 and 150%, 4 at 200%."""
    return max(2, int(2 * dpi / 96 + 0.5))


class Sheet:
    """A window of the see-through kind and the picture it shows."""

    def __init__(self, dlls, cls: str, through: bool = False):
        self.u, self.g, self.k = dlls
        ex = 0x80000 | 0x8 | 0x80 | 0x08000000 | (0x20 if through else 0)       # layered, on top, not on the taskbar, never active (, not for the mouse)
        self.hwnd = self.u.CreateWindowExW(ex, cls, "Angelic Celestial Planetary AI (pixel)", 0x80000000, 0, 0, 1, 1, None, None, self.k.GetModuleHandleW(None), None)
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self.dc = self.g.CreateCompatibleDC(None)
        self.bmp = self.old = None
        self.size, self.shown = (0, 0), False
        self.view: np.ndarray | None = None

    def room(self, w: int, h: int):
        if (w, h) == self.size:
            return
        info, bits = INFO(size=40, w=w, h=-h, planes=1, bits=32), ctypes.c_void_p()
        bmp = self.g.CreateDIBSection(self.dc, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        if not bmp or not bits.value:
            raise MemoryError("no room for the picture")
        old = self.g.SelectObject(self.dc, bmp)
        self.old = self.old or old
        self.view = None
        if self.bmp:
            self.g.DeleteObject(self.bmp)
        self.bmp, self.size = bmp, (w, h)
        self.view = np.frombuffer((ctypes.c_ubyte * (w * h * 4)).from_address(bits.value), np.uint8).reshape(h, w, 4)

    def solid(self, on: bool):
        """For the mouse: is he there, or does it reach what is behind him?"""
        ex = self.u.GetWindowLongW(self.hwnd, -20)
        self.u.SetWindowLongW(self.hwnd, -20, ex & ~0x20 if on else ex | 0x20)

    def put(self, x: int, y: int, picture: np.ndarray | None = None, alpha: int = 255):
        """Show the picture at x, y (or move the last one there)."""
        if picture is not None:
            self.room(picture.shape[1], picture.shape[0])
            self.view[:] = picture
        at, size, zero = wt.POINT(int(x), int(y)), wt.SIZE(*self.size), wt.POINT(0, 0)
        if not self.u.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(at), ctypes.byref(size), self.dc, ctypes.byref(zero), 0,
                                          ctypes.byref(BLEND(0, 0, alpha, 1)), 2):
            raise ctypes.WinError(ctypes.get_last_error())

    def show(self, on: bool):
        if on != self.shown:
            self.shown = on
            self.u.ShowWindow(self.hwnd, 4 if on else 0)              # without activating it
        if on:
            self.u.SetWindowPos(self.hwnd, wt.HWND(-1), 0, 0, 0, 0, 0x13)

    def close(self):
        self.view = None
        if self.old:
            self.g.SelectObject(self.dc, self.old)
        if self.bmp:
            self.g.DeleteObject(self.bmp)
        self.g.DeleteDC(self.dc)
        self.u.DestroyWindow(self.hwnd)


def bubble(text: str, scale: float, dark: bool) -> np.ndarray:
    """A small quiet bubble: the panel's own colours and font."""
    from PIL import Image, ImageDraw, ImageFont
    size, pad, r = int(13 * scale + 0.5), int(10 * scale), int(8 * scale)
    font = ImageFont.load_default(size)
    for name in ("segoeui.ttf", "arial.ttf"):
        try:
            font = ImageFont.truetype(name, size)
            break
        except OSError:
            continue
    lines, room = [""], 230 * scale
    for w in text.split():
        t = f"{lines[-1]} {w}".strip()
        if font.getlength(t) <= room or not lines[-1]:
            lines[-1] = t
        else:
            lines.append(w)
    if len(lines) > 4:
        lines = [*lines[:3], lines[3].rstrip(".,;: ") + "..."]
    high, wide = int(size * 1.42), int(max(font.getlength(x) for x in lines)) + 1
    w, h, tail = wide + 2 * pad, high * len(lines) + int(1.4 * pad), int(7 * scale)
    bg, fg, line = ((38, 39, 39), (231, 231, 227), (74, 77, 77)) if dark else ((255, 255, 255), (29, 29, 27), (203, 203, 198))
    img = Image.new("RGBA", (w, h + tail), (*line, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w - 1, h - 1), r, fill=(*bg, 255), outline=(*line, 255))
    m = w // 2
    d.polygon([(m - tail, h - 2), (m + tail, h - 2), (m, h + tail - 1)], fill=(*bg, 255))
    d.line([(m - tail, h - 1), (m, h + tail - 1), (m + tail, h - 1)], fill=(*line, 255))
    for i, x in enumerate(lines):
        d.text((pad, int(0.6 * pad) + i * high), x, font=font, fill=(*fg, 255))
    a = np.asarray(img, dtype=np.uint16)
    out = np.empty(a.shape, np.uint8)
    out[..., :3] = a[..., 2::-1] * a[..., 3:4] // 255
    out[..., 3] = a[..., 3]
    return out


def dark_mode() -> bool:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def hits(a: tuple, b: tuple) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


class Body:
    """What the rest of Angelic talks to. Every call only leaves a note for the window's thread and returns at once."""

    def __init__(self, on_click=None, orb_at=None, changed=None, blocked=None, private=None, event=None, x: float | None = None, keep=None, dark=None):
        self.on_click = on_click or (lambda: None)
        self.orb_at = orb_at or (lambda: None)            # where the orb rests: the middle of it, on the screen
        self.changed = changed or (lambda: None)          # his form changed, or he can't be shown: the orb looks again whether it should be there
        self.blocked = blocked or (lambda: [])            # places that aren't his (Angelic's panel)
        self.private = private or (lambda: False)         # is the window in front private?
        self.event = event or (lambda kind: None)
        self.keep = keep or (lambda x: None)              # remembers where he stands
        self.dark = dark or (lambda: None)                # the panel's look, if one was chosen; else as Windows has it
        self.x, self.y = float(x or 0), 0.0
        self.able, self.on = True, False                  # can he be shown at all; is he Angelic's form now
        self.wanted, self.tucked = False, False
        self.soft, self.glow = False, 0.0                 # how clearly he is there: he fades in and out
        self.acting = False
        self.notes: queue.SimpleQueue = queue.SimpleQueue()
        self.wake = None
        self.actor = pixel.Actor()
        self.look = spirit.Spirit()
        self.high = 0.0                                   # how far above the taskbar he floats (px)
        self.tint, self.spread, self.wind, self.was_x = list(spirit.TINTS[""]), 0.6, 0.0, 0.0
        self.colour = ""                                  # what he is doing, as one of spirit.TINTS
        self.vx = self.vy = self.curl = 0.0               # how he is flying: px a second, and which way the arc bends
        self.free, self.roam_at, self.path = 0, 0.0, None  # 0 he keeps his place, 1 he drifts where he isn't in the way, 2 the whole screen is his
        self.plan: collections.deque = collections.deque()
        self.post: dict | None = None                     # an order he keeps: {"place", "pose"}; he goes back to it after everything else
        self.post_at, self.post_told = (0.0, 0.0), None
        self.frames = self.drawn = 0
        self.busy_ms = 0.0
        self.thread: threading.Thread | None = None

    @property
    def seen(self) -> bool:
        """Is he on the screen, for the user to see?"""
        return self.on and self.wanted and not self.tucked

    # ── from other threads ──
    def _tell(self, *note):
        self.notes.put(note)
        if self.wake and self.able:
            self.k.SetEvent(self.wake)

    def start(self, form: str = "man"):
        self.on = form == "man"
        self.thread = threading.Thread(target=self._life, name="body", daemon=True)
        self.thread.start()
        threading.Thread(target=self._watch, name="body-watch", daemon=True).start()

    def show(self, on: bool, soft: bool = False):
        """soft: he fades away; otherwise he is gone at once (Angelic is about to look at the screen)."""
        if on != self.wanted:
            self.wanted, self.soft = on, soft
            self._tell("show")

    def perform(self, steps: list, mood: float = 0.6, energy: float | None = None):
        self.acting = bool(steps)
        self._tell("plan", [dict(s) for s in steps], mood, energy)

    def become(self, form: str):
        self._tell("become", form)

    def say(self, text: str):
        self._tell("say", naming.out(text))

    def hold(self, state: str, tool: str = ""):
        """Angelic listens, thinks, works, speaks: his body does too, for as long as it lasts."""
        kind = "error" if state == "error" else tool or HOLDS.get(state, "")
        self._tell("hold", {"error": "", "sing": "talk"}.get(kind, kind), kind)

    def dance(self, style: str = "", bpm: float = 0.0, hold: bool = True):
        """He sings: he dances to it, until `dance("")`. hold=False only tells him the music, for a dance he was asked for."""
        self._tell("music", {"style": style, "bpm": float(bpm or dances.bpm(style))} if style else None)
        if hold:
            self._tell("hold", "dance" if style else "talk", "dance " + dances.family(style) if style else "talk")

    def level(self, v: float):
        self.actor.level = float(v)                       # (a plain number: read by the thread at its next frame)
        if v > 0.05:
            self._tell("level")

    def stay(self, post: dict | None):
        """An order: be there, like that, until told otherwise (None: free again)."""
        if post != self.post_told:
            self.post_told = post and dict(post)
            self._tell("post", post and dict(post))

    def keeps(self) -> tuple[bool, str]:
        """Is he really there and like that? And where he is, in words: from his body, not from what was asked."""
        if not self.seen or not hasattr(self, "area"):
            return False, "not on the screen"
        l, t, r, bottom = self.area
        k, up = (self.x - l) / max(1, r - l), (bottom - self.y) / max(1, bottom - t)
        side = "left" if k < 0.3 else "right" if k > 0.7 else "middle"
        where = f"in the {'top' if up > 0.55 else 'bottom'} {side} corner" if side != "middle" and (up > 0.55 or up < 0.2) else f"on the {side} side" if side != "middle" else "in the middle"
        there = bool(self.post) and self.target is None and math.hypot(self.x - self._inside(self.post_at[0]), self.high - self.post_at[1]) < 12 * self.px
        a = self.actor
        return there and (bool(self.hold_as) or (a.posture, a.gesture) == POSES[self.post["pose"]]), where

    def revive(self) -> bool:
        """He couldn't be drawn and gave up: once more, because they asked for him. False if he is still trying by himself."""
        if self.thread and self.thread.is_alive():
            return False
        self.able = True
        self.start("man")
        self._changed()
        return True

    def settle(self, corner: bool = False):
        self._tell("plan", ([{"do": "walk", "to": "corner", "for": 6}] if corner else []) + [{"do": "sit", "for": 1}], None, None)

    def close(self):
        self._tell("quit")

    # ── the thread ──
    def _life(self):
        """He may stumble (the screen driver restarts, Windows is out of room): the orb stands in, and he tries again a few times."""
        for attempt in range(4):
            try:
                self._live(f"AngelicPixel{id(self):x}{attempt}")
                self.able = self.on = False
                return
            except Exception:
                log.exception("his figure can't be shown: the orb stands in")
            was, self.able, self.on, self.acting, self.tucked = self.on, False, False, False, False
            self._changed()
            time.sleep(20 * (attempt + 1))
            if attempt < 3:
                self.able, self.on = True, was
                self._changed()

    def _changed(self):
        threading.Thread(target=self.changed, daemon=True).start()

    def _live(self, name: str):
        self.u, self.g, self.k = dlls = _dlls()
        self._proc = WNDPROC(self._message)                # (kept: Windows calls it as long as the window is there)
        inst = self.k.GetModuleHandleW(None)
        wc = WNDCLASS(proc=self._proc, inst=inst, cursor=self.u.LoadCursorW(None, ctypes.c_void_p(32649)), name=name)
        if not self.u.RegisterClassW(ctypes.byref(wc)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.names, self.me, self.talk, self.press, self.fold = name, None, None, None, None
        self.wake = self.wake or self.k.CreateEventW(None, False, False, None)
        try:
            self.me = Sheet(dlls, name, through=True)          # your clicks go through him, until your mouse rests on him (_watch)
            self._measure()
            self._home()
            self._loop()
        finally:
            for s in (self.me, self.talk):
                if s:
                    s.close()

    def _measure(self):
        """The screen as it is now: its scaling and the room the taskbar leaves."""
        rc = wt.RECT()
        self.u.SystemParametersInfoW(0x30, 0, ctypes.byref(rc), 0)
        self.area = (rc.left, rc.top, rc.right, rc.bottom)
        dpi = wt.UINT(96)
        try:
            ctypes.WinDLL("shcore").GetDpiForMonitor(wt.HMONITOR(self.u.MonitorFromPoint(wt.POINT(0, 0), 1)), 0, ctypes.byref(dpi), ctypes.byref(wt.UINT()))
        except OSError:
            pass
        self.dpi, self.px = dpi.value or 96, cell_size(dpi.value or 96)

    def _home(self):
        x = self.x or self.area[0] + (self.area[2] - self.area[0]) * 0.86
        self.high = min(self.high, self._top())
        self.x, self.y = self._inside(x), float(self.area[3]) - self.high

    def _inside(self, x: float) -> float:
        m = MARGIN * self.px
        return min(max(self.area[0] + m, x), max(self.area[0] + m, self.area[2] - m))

    def rect(self, x: float | None = None, high: float | None = None) -> tuple:
        """The space he takes at x, that high up."""
        x, w = self.x if x is None else x, 24 * self.px
        y = float(self.area[3]) - (self.high if high is None else high)
        return x - w, y - 74 * self.px, x + w, y

    def _loop(self):
        a, self.last = self.actor, time.perf_counter()
        self.drag, self.fold, self.fade, self.step_end, self.hold_as, self.until = 0.0, None, None, 0.0, "", 0.0
        self.target: float | None = None
        msg, handles, failures = wt.MSG(), (wt.HANDLE * 1)(self.wake), 0
        while True:
            while self.u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                self.u.TranslateMessage(ctypes.byref(msg))
                self.u.DispatchMessageW(ctypes.byref(msg))
            try:
                while True:
                    try:
                        note = self.notes.get_nowait()
                    except queue.Empty:
                        break
                    if note[0] == "quit":
                        return
                    self._note(*note)
                pause = self._frame(a)
                failures = 0
            except Exception:
                failures += 1
                log.exception("one frame went wrong")
                if failures >= 3:
                    raise
                pause = 0.2
            self.u.MsgWaitForMultipleObjects(1, handles, False, max(1, int(pause * 1000)), 0x04FF)

    # ── notes ──
    def _note(self, kind: str, *a):
        act = self.actor
        if kind == "post":
            was, self.post = self.post, a[0]
            self.plan.clear()
            self.acting, self.target, self.step_end = False, None, 0.0
            if self.post:
                at = self.post_at if was and was["place"] == self.post["place"] else (self.x, self.high) if not self.post["place"] else self._post_spot(self.post["place"])
                self.post_at = (at[0], 0.0) if self.post["pose"] == "sleep" else at
            elif not self.hold_as and not self.drag:
                act.set("stand", "", "")
                self.roam_at = time.perf_counter() + 1.5
        elif kind == "plan":
            steps, mood, energy = a
            act.mood = act.mood if mood is None else mood
            act.energy = act.energy if energy is None else energy
            if self.hold_as or self.drag or self.fold or not self.on:
                self.acting = False
                return
            self.plan = collections.deque(steps)
            self.step_end = 0.0
        elif kind == "music":
            act.song, act.beats, act.usual = a[0], 0.0, 0.0
        elif kind == "hold":
            self.colour = a[1]
            if a[0] == self.hold_as:
                return
            self.hold_as = a[0]
            if self.post and self.target is None and a[0] in ("", "listen", "think", "type") and self.post["pose"] in ("meditate", "sleep", "read") and act.gesture in ("", POSES[self.post["pose"]][1]):
                return                                    # he listens and thinks in his pose; only his colour shows it
            self.plan.clear()
            self.acting, self.target = False, None
            if act.posture in ("walk", "sleep", "lean") and a[0]:
                act.set("stand")
            act.set(gesture=a[0], face="ask" if a[0] == "ask" else "")
            act.beat, act.level = 0, act.level if a[0] in ("talk", "dance") else 0.0
            if a[0]:
                act.gaze = (0.0, 0.0)
        elif kind == "touch":
            self.me.solid(a[0])
        elif kind == "become":
            self._become(a[0])
        elif kind == "say" and self.on and self.wanted and not self.tucked:
            scale = self.dpi / 96
            if self.talk is None:
                self.talk = Sheet((self.u, self.g, self.k), self.names, through=True)
            look = self.dark()
            self.words = bubble(a[0], scale, dark_mode() if look is None else look)
            self.until = time.perf_counter() + min(9.0, 3.0 + 0.3 * len(a[0].split()))
            h, w = self.words.shape[:2]
            self.said_at = round(self.x), round(self.y)
            self._place_words(w, h, self.words)
            self.talk.show(True)
        elif kind == "aside" and not self.post:
            self.plan.clear()
            self.acting, self.step_end = False, 0.0
            self._walk_to(*a)
        elif kind == "gaze" and not (self.plan or self.hold_as or self.acting):
            act.gaze = a[0]

    def _place_words(self, w: int, h: int, picture=None):
        high = 52 if self.actor.p["hip"] < 14 else 76
        x = min(max(self.area[0] + 4, self.x - w / 2), self.area[2] - w - 4)
        self.talk.put(x, max(self.area[1] + 4, self.y - high * self.px - h), picture)

    def _quiet(self):
        self.until = 0.0
        if self.talk:
            self.talk.show(False)

    def _become(self, form: str):
        if form == "man" and not self.on:
            at = self.orb_at()
            self.on = True
            self.actor.set("stand", "", "")
            self.actor.p.update(pixel.REST)
            self.fold = {"to": 1, "at": self.last, "from": at}
            self._changed()                                 # the orb goes, I come
        elif form == "orb" and self.on:
            self._quiet()
            self.plan.clear()
            self.acting, self.target = False, None
            self.fold = {"to": 0, "at": self.last, "from": self.orb_at()}
            if not self.seen:
                self._folded()

    def _folded(self):
        fold, self.fold = self.fold, None
        if fold["to"] == 0:
            self.on = False
            self.me.show(False)
            self._changed()
        else:
            self.actor.landed = self.actor.t

    # ── one moment ──
    def _frame(self, a: pixel.Actor) -> float:
        """Move on, draw if something changed. Returns how long until the next look is needed."""
        now = time.perf_counter()
        dt, self.last = now - self.last, now
        if not self.seen and not (self.fold and self.on):
            if self.me.shown and self.soft and self.glow > 0.1 and not self.fold:
                self.glow -= min(dt, 0.1) * 2.5
                self._put(None)
                return 0.04
            self.glow = 0.0
            if self.me.shown:
                self.me.show(False)
                self._quiet()
                self.plan.clear()
                self.acting, self.target = False, None
                if a.posture == "walk":
                    a.set("stand")
            return 5.0
        self.frames += 1
        if self.fold:
            self.glow = 1.0
            return self._folding(now)
        self.glow = min(1.0, self.glow + min(dt, 0.1) * 2.5)
        if self.until and now > self.until:
            self._quiet()
        moving = self._travel(a, dt)
        if not moving:
            self._steps(a, now)
        a.step(dt)
        ease = 1 - math.exp(-dt * 4)
        asleep = a.posture == "sleep"
        danced = "dance " + dances.family(a.song["style"]) if a.gesture == "dance" and a.song else ""
        doing = self.colour or danced or ("sleep" if asleep else LOOKS.get(a.gesture, ""))
        want = festive.LOOKS[self.look.festive][0] if self.look.festive and not doing else spirit.TINTS.get(doing, spirit.TINTS[""])
        turning = max(abs(c - w) for c, w in zip(self.tint, want, strict=True)) > 4
        self.tint = [c + (w - c) * ease for c, w in zip(self.tint, want, strict=True)]
        wings = a.wings if a.gesture == "dance" else 1.0 if a.gesture in ("celebrate", "stretch", "guard", "fight", "loop", "spin", "flex") else 0.12 if a.gesture in ("scared", "hide") else 0.85 if moving or a.gesture in ("wave", "point") else 0.3 if asleep else 0.62
        self.spread += (wings - self.spread) * (1 - math.exp(-dt * 12) if a.gesture == "dance" else ease)
        speed = (self.x - self.was_x) / max(dt, 1e-3) / (26 * self.px)
        self.wind, self.was_x = self.wind + (max(-1.0, min(1.0, speed)) - self.wind) * ease, self.x
        self._put(self.look.draw(a.p, a.t, self.px, self.tint, self.spread, self.wind, a.voice, screen=a.gesture in ("type", "read"),
                                light_as=spirit.FX.get(a.gesture, ""), since=a.t - a.t_gesture, aim=a.aim, flow=a.flow, beats=a.beats))
        self.me.shown or self.me.show(True)
        spent = time.perf_counter() - now
        self.busy_ms += spent * 1000
        lively = self.glow < 1 or moving or turning or self.target is not None or a.gesture or a.t - a.landed < 1 or a.t - a.t_posture < 1.5
        if self.post and not moving and not turning and a.gesture == POSES[self.post["pose"]][1] and a.t - a.t_gesture > 3:
            lively = False                                # hours in one pose: half the pictures will do
        return max(0.004, (0.042 if lively else 0.2 if asleep else 0.083) - spent)     # 24, 5 or 12 pictures a second

    def _put(self, picture):
        self.drawn += picture is not None
        px = self.px
        self.me.put(round(self.x) - pixel.CX * px, round(self.y) - pixel.H * px, picture, alpha=int(255 * max(0.0, self.glow)))
        if self.until and self.talk and (round(self.x), round(self.y)) != self.said_at:      # his words fly along with him
            self.said_at = round(self.x), round(self.y)
            self._place_words(self.words.shape[1], self.words.shape[0])

    def _travel(self, a: pixel.Actor, dt: float) -> bool:
        """Flying to where he wants to be: he gathers speed, comes round on an arc and slows down as he arrives."""
        dt = min(dt, 0.1)
        if self.drag:
            self.vx = self.vy = 0.0
            self.path = None
            return True
        if self.path:
            return self._looping(a, dt)
        self.high = min(self.high, self._top())
        px = self.px
        dx, dy = (0.0 if self.target is None else self.target - self.x), float(self.area[3]) - self.high - self.y
        far, speed = math.hypot(dx, dy), math.hypot(self.vx, self.vy)
        if far < 3 and speed < 26 * px or far < 0.5:
            self.vx = self.vy = 0.0
            self.y += dy
            if self.target is not None:
                self.x, self.target = self.target, None
                a.set("stand")
                self.step_end = 0.0
                self.keep(self.x)
            return False
        want = min(a.pace or 40.0, 9 + far / px * 1.7) * px
        bend = self.curl * min(1.0, far / (150 * px))
        ux, uy = dx / far, dy / far
        k = 1 - math.exp(-dt * (3.4 if far > 40 * px else 9.0))
        self.vx += ((ux - uy * bend) * want - self.vx) * k
        self.vy += ((uy + ux * bend) * want - self.vy) * k
        if abs(self.vx) > 8 * px and a.posture == "walk":
            a.dir = 1 if self.vx > 0 else -1
        go = min(1.0, far / max(1e-6, math.hypot(self.vx, self.vy) * dt))
        self.x = self._inside(self.x + self.vx * dt * go)
        self.y = min(float(self.area[3]), max(float(self.area[3]) - self._top(), self.y + self.vy * dt * go))
        return True

    def _looping(self, a: pixel.Actor, dt: float) -> bool:
        """Once round in the air, back to where he began."""
        s = self.path
        s["k"] = min(1.0, s["k"] + dt / 2.1)
        w = 2 * math.pi * s["k"] * s["k"] * (3 - 2 * s["k"])
        self.x = self._inside(s["x"] + a.dir * s["r"] * math.sin(w))
        self.y = s["y"] - s["up"] * s["r"] * (1 - math.cos(w))
        if s["k"] >= 1:
            self.path, self.x, self.y = None, s["x"], s["y"]
            self.vx = self.vy = 0.0
        return True

    def _keep_post(self, a: pixel.Actor):
        """Where he was told to be, as he was told to be."""
        if self._walk_to(*self.post_at):
            return
        posture, gesture = POSES[self.post["pose"]]
        if (a.posture, a.gesture) != (posture, gesture):
            a.set(posture, gesture, "")
            a.gaze = (0.0, 0.0)

    def _post_spot(self, place: str) -> tuple:
        """(x, how high) for "corner", "top left corner", "right", "middle"... Without a side: the nearest corner that is free."""
        l, _, r, _ = self.area
        left, right, top = self._inside(l), self._inside(r), self._top()
        if "other" in place:
            return (right if self.x < (l + r) / 2 else left), 0.0
        x = left if "left" in place else right if "right" in place else None
        high = top if "top" in place else 0.0 if "corner" in place or "bottom" in place else min(self.high, top / 2)
        if x is not None:
            return x, high
        if "corner" not in place:
            return ((l + r) / 2 if "middle" in place else self.x), top * 0.45 if place == "middle" else high
        zones = [z for z in self.blocked() if z]
        spots = [(x, h) for h in ((top,) if "top" in place else (0.0,) if "bottom" in place else (0.0, top)) for x in (left, right)]
        return min(spots, key=lambda s: (any(hits(self.rect(*s), z) for z in zones), s[1] > 0 and "top" not in place, abs(s[0] - self.x)))

    def _roam(self, now: float):
        """Nothing to do: he drifts about, wherever he is welcome."""
        a = self.actor
        if not self.free or self.hold_as or self.until or a.gesture or a.posture != "stand" or now < self.roam_at:
            return
        first, self.roam_at = not self.roam_at, now + (random.uniform(5, 13) if self.free > 1 else random.uniform(14, 34))
        spot = None if first else self._somewhere()
        if spot and self._walk_to(*spot):
            a.pace = random.uniform(20, 34) + 8 * a.energy

    def _somewhere(self) -> tuple | None:
        """A place in the air to drift to. While you work: the edges of what you work in, well away from your mouse."""
        l, _, r, bottom = self.area
        away, best, most = MARGIN * self.px, None, -1e9
        front, (mx, my) = self._front(), self._cursor()
        zones = [z for z in self.blocked() if z]
        for _ in range(14):
            x, high = random.uniform(l + away, max(l + away, r - away)), random.uniform(0.0, self._top())
            box = self.rect(x, high)
            if any(hits(box, z) for z in zones):
                continue
            like = random.uniform(0, 160) + min(500.0, math.hypot(x - self.x, high - self.high)) * 0.4
            if self.free == 1:
                like += min(420.0, math.hypot(mx - x, my - (bottom - high - 40 * self.px))) * 1.6
                if front:
                    w, h = front[2] - front[0], front[3] - front[1]
                    middle = front[0] + 0.2 * w, front[1] + 0.12 * h, front[2] - 0.2 * w, front[3] - 0.12 * h
                    over = max(0.0, min(box[2], middle[2]) - max(box[0], middle[0])) * max(0.0, min(box[3], middle[3]) - max(box[1], middle[1]))
                    like -= 1500 * over / max(1.0, (box[2] - box[0]) * (box[3] - box[1]))
            if like > most:
                best, most = (x, high), like
        return best

    def _top(self) -> float:
        """The highest he can float and still be seen whole."""
        return max(0.0, float(self.area[3] - self.area[1]) - 80 * self.px)

    def _walk_to(self, x: float, high: float | None = None):
        x, a = self._inside(x), self.actor
        high = self.high if high is None else max(0.0, min(self._top(), high))
        far = math.hypot(x - self.x, float(self.area[3]) - high - self.y) / self.px
        if far < 6:
            return False
        self.high = high
        self.target, a.dir = x, 1 if x > self.x else -1
        a.pace = min(95.0, max(30 + 26 * a.energy, far / 2.6))        # tired he is slow; a long way goes faster
        self.curl = random.choice((-1, 1)) * random.uniform(0.15, 0.6)
        a.set("walk", "", "")
        return True

    def _steps(self, a: pixel.Actor, now: float):
        """The next step of what he set out to do."""
        if self.hold_as or now < self.step_end:
            return
        if not self.plan:
            if self.acting:                                           # done: hands down; he stays seated or asleep as he is
                self.acting = False
                a.set(gesture="", face="")
                if a.posture not in ("sit", "sleep", "lean"):
                    a.set("stand")
                a.gaze = (0.0, 0.0) if self.private() else tuple(v * 0.45 for v in self._towards("window"))
                self.roam_at = max(self.roam_at, now + 4)
            elif self.post:
                self._keep_post(a)
            else:
                self._roam(now)
            return
        s = self.plan.popleft()
        do, to = s["do"], s.get("to", "")
        self.step_end = now + s["for"]
        if do == "walk":
            if self._walk_to(self._spot(to), self._height(to)):
                self.step_end = now + 60                              # until he is there
            else:
                self.step_end = 0.0
        elif do in ("look", "turn"):
            a.set(gesture="", face="")
            if a.posture == "sleep":
                a.set("sit")
            a.gaze = self._towards(to)
        elif do in ("sit", "stand", "lean", "sleep"):
            if do == "lean":
                a.dir = 1 if self.x > sum(self.area[::2]) / 2 else -1
            if do == "sleep":
                self.high = 0.0                                       # he sinks down to sleep
            a.set(do, "", "")
            a.gaze = (0.0, 0.0)
        elif do in ("smile", "frown"):
            a.set(face=do)
        elif do == "loop":
            up = self.y - (float(self.area[3]) - self._top())
            down = float(self.area[3]) - self.y
            r = min(34.0 * self.px, max(up, down) / 2)
            a.set("stand", "loop", "")
            if r > 8 * self.px:
                self.path = {"x": self.x, "y": self.y, "r": r, "up": 1 if up >= down else -1, "k": 0.0}
        elif do == "meditate":
            a.gaze = (0.0, 0.0)
            a.set("stand", "meditate", "")
        elif do == "point":
            a.aim = self._ray(to)
            a.gaze = self._towards(to)
            a.set("stand", "point")
        elif do != "wait":
            if do in ("fight", "guard", "inspect"):
                a.aim = self._ray(to or "window")
                a.gaze = self._towards(to or "window")
            if do in ("wave", "celebrate", "stretch", "sway", "guard", "fight", "scared", "hide", "spin", "bow", "laugh", "clap", "salute", "flex", "read", "magic", "sweep", "inspect", "dance") and a.posture != "stand" and not (do == "wave" and a.posture == "sit"):
                a.set("stand")
            if do == "wave":
                a.gaze = (0.0, 0.0)
            elif do == "type" and a.posture == "sit":
                a.gaze = (-0.5 if self.x > sum(self.area[::2]) / 2 else 0.5, 0.4)
            if do == "dance" and not a.song:
                style = random.choice(list(dances.MOVES))
                a.song, a.beats = {"style": style, "bpm": dances.bpm(style)}, 0.0
            a.set(gesture=do)

    # ── places ──
    def _front(self) -> tuple | None:
        """The window you're in, as a rectangle (not Angelic's own, not the desktop)."""
        h = self.u.GetForegroundWindow()
        rc, pid, name = wt.RECT(), wt.DWORD(), ctypes.create_unicode_buffer(64)
        if not h or not self.u.GetWindowRect(h, ctypes.byref(rc)):
            return None
        self.u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        self.u.GetClassNameW(h, name, 64)
        if pid.value == ctypes.windll.kernel32.GetCurrentProcessId() or name.value in ("Progman", "WorkerW", "Shell_TrayWnd"):
            return None
        return rc.left, rc.top, rc.right, rc.bottom

    def _cursor(self) -> tuple:
        p = wt.POINT()
        self.u.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    def _spot(self, to: str) -> float:
        l, _, r, _ = self.area
        away = 34 * self.px
        if to == "window":                                            # beside your window rather than in the middle of it
            w = self._front() or self.area
            sides = [w[0] - away if w[0] - away > l + away else w[0] + away, w[2] + away if w[2] + away < r - away else w[2] - away]
            return min(sides, key=lambda x: abs(x - self.x))
        if to == "pointer":
            x = self._cursor()[0]
            return x + math.copysign(2 * away, self.x - x)
        if to == "top":
            return min(max(l, self.x + random.uniform(-0.3, 0.3) * (r - l)), r)
        if to == "corner":
            return l if self.x - l < r - self.x else r
        if to == "middle":
            return (l + r) / 2
        return self.x + (-1 if to == "left" else 1) * (r - l) * 0.24

    def _height(self, to: str) -> float:
        """How high he floats there: level with your mouse, low in his corner, else wherever he feels like, higher when he has the energy."""
        if to == "pointer":
            return self.area[3] - self._cursor()[1] - 40 * self.px
        return 0.0 if to == "corner" else self._top() if to == "top" else random.uniform(0.0, 0.25 + 0.5 * self.actor.energy) * self._top()

    def _point(self, to: str) -> tuple:
        if to == "pointer":
            return self._cursor()
        w = self._front() or self.area
        return (w[0] + w[2]) / 2, (w[1] + w[3]) / 2

    def _ray(self, to: str) -> tuple:
        if to == "up":
            return 0.35 if self.x < sum(self.area[::2]) / 2 else -0.35, -1.0
        x, y = self._point(to)
        return x - self.x, y - (self.y - 45 * self.px)

    def _towards(self, to: str) -> tuple:
        """Where his eyes go: right and down, each from -1 to 1."""
        fixed = {"user": (0, 0), "up": (0.2, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0), "middle": (0, 0)}
        if to in fixed:
            return fixed[to]
        x, y = self._ray("window" if to in ("away", "corner") else to)
        gx, gy = max(-1, min(1, x / (170 * self.px))), max(-1, min(1, y / (150 * self.px)))
        return (-1.0 if gx > 0 else 1.0, 0.3) if to in ("away", "corner") else (gx, gy)

    def _folding(self, now: float) -> float:
        """The orb comes down from its place and unfolds into him, or he folds into it and it goes back up."""
        f, a = self.fold, self.actor
        a.t += 0.03
        t, away, unfold = now - f["at"], 0.42, 0.85
        if t > away + unfold:
            if f["to"]:
                self.x = self._inside(self.x)
            self._folded()
            return 0.01
        k = (t - away) / unfold if f["to"] else 1 - t / unfold          # 0 the orb, 1 him
        fly = 1 - t / away if f["to"] else (t - unfold) / away            # 1 at the orb's place, 0 where he stands
        k, fly = min(1.0, max(0.0, k)), min(1.0, max(0.0, fly))
        fly = fly * fly * (3 - 2 * fly)
        px = self.px
        x, y = round(self.x) - pixel.CX * px, round(self.y) - pixel.H * px
        if f["from"]:
            ox, oy = f["from"]
            x += (ox - self.x) * fly
            y += (oy - (self.y - (pixel.H - pixel.ORB_Y) * px)) * fly
        self.drawn += 1
        self.me.put(round(x), round(y), self.look.folding(a.p, a.t, k, px, self.tint))
        self.me.shown or self.me.show(True)
        return 0.03

    # ── the mouse and the screen ──
    def _message(self, hwnd, msg, wp, lp):
        try:
            if msg == 0x21:                               # a click never makes this the active window
                return 3
            if msg == 0x201 and not self.fold:            # pressed on him
                self.u.SetCapture(hwnd)
                self.press = (*self._cursor(), self.x, self.y)
                return 0
            if msg == 0x200:
                press = self.press
                if press:
                    x, y = self._cursor()
                    if self.drag or abs(x - press[0]) + abs(y - press[1]) > 6 * self.dpi / 96:
                        if not self.drag:
                            self.drag = True
                            self.plan.clear()
                            self.acting, self.target, self.hold_was = False, None, self.hold_as
                            self._quiet()
                            self.actor.set("held", "", "")
                        self.x = self._inside(press[2] + x - press[0])
                        self.y = min(float(self.area[3]), max(self.area[1] + 70.0 * self.px, press[3] + y - press[1]))
                return 0
            if msg in (0x202, 0x215):                     # let go
                press, self.press = self.press, None
                if msg == 0x202:
                    self.u.ReleaseCapture()
                if self.drag:
                    self.drag, self.high = None, float(self.area[3]) - self.y      # he floats: he stays where he is put, for a good while
                    self.roam_at = time.perf_counter() + 180
                    self.post_at = (self.x, self.high)            # under an order: from now on there
                    self.actor.set("stand", self.hold_as)
                    self.keep(self.x)
                    threading.Thread(target=self.event, args=("carried",), daemon=True).start()
                elif press and msg == 0x202:
                    threading.Thread(target=self.on_click, daemon=True).start()
                return 0
            if msg in (0x7E, 0x1A, 0x2E0):                # another resolution, scaling or taskbar
                self._measure()
                self._home()
        except Exception:
            log.exception("a window message went wrong")
        return self.u.DefWindowProcW(hwnd, msg, wp, lp)

    # ── keeping out of the way ──
    def caret(self) -> tuple | None:
        """Where the text cursor is on the screen, if the app says so."""
        h = self.u.GetForegroundWindow()
        info = GUI(size=ctypes.sizeof(GUI))
        if not h or not self.u.GetGUIThreadInfo(self.u.GetWindowThreadProcessId(h, None), ctypes.byref(info)):
            return None
        rc = info.rc
        if info.caret and rc.bottom > rc.top:
            p = wt.POINT(rc.left, rc.top)
            self.u.ClientToScreen(info.caret, ctypes.byref(p))
            return p.x, p.y, p.x + rc.right - rc.left, p.y + rc.bottom - rc.top
        try:
            return self._caret_said(info.focus or h)
        except Exception as e:
            log.debug("no caret: %s", e)
            return None

    def _caret_said(self, hwnd) -> tuple | None:
        """Browsers and the like don't have a Windows caret but tell screen readers where theirs is."""
        import comtypes
        import comtypes.client
        if not getattr(self, "_oleacc", None):
            comtypes.CoInitialize()
            comtypes.client.GetModule("oleacc.dll")
            self._oleacc = ctypes.WinDLL("oleacc")
        from comtypes.automation import VARIANT
        from comtypes.gen.Accessibility import IAccessible
        ptr = ctypes.POINTER(IAccessible)()
        if self._oleacc.AccessibleObjectFromWindow(wt.HWND(hwnd), ctypes.c_long(-8), ctypes.byref(IAccessible._iid_), ctypes.byref(ptr)) or not ptr:
            return None
        x, y, w, h = ptr.accLocation(VARIANT(0))
        return (x, y, x + w, y + h) if h > 0 and (x or y) else None

    def _watch(self):
        """Twice a second, only while he is on the screen: is he in the way?"""
        from . import winutil
        was, at, typed, near, solid = 0.0, (0, 0), 0.0, False, False
        while self.able:
            time.sleep(0.5 if self.on and self.wanted else 2)
            if not (self.on and self.wanted and hasattr(self, "area")):
                self.tucked = False
                continue
            try:
                now = time.time()
                idle, pos = winutil.idle_seconds(), self._cursor()
                touched = now - idle
                if touched - was > 0.05 and pos == at:                # input, but the mouse stands still: typing
                    typed = now
                rests = math.hypot(pos[0] - at[0], pos[1] - at[1]) < 14       # half a second in the same place
                was, at = touched, pos
                if self.drag or self.fold:
                    continue
                l, t, r, b = self.rect()
                over = l - 6 < pos[0] < r + 6 and t < pos[1] < b
                if over and rests and not solid or solid and not over and not self.press:
                    solid = over
                    self._tell("touch", solid)
                zones = [z for z in self.blocked() if z]
                if now - typed < (8 if self.tucked else 4):
                    c, k = self.caret(), self.dpi / 96
                    if c:
                        zones.append((c[0] - 420 * k, c[1] - 34 * k, c[2] + 160 * k, c[3] + 34 * k))      # the line you write on
                    else:
                        zones += [z for z in (self._front(),) if z]
                self._keep_clear(zones)
                far = math.hypot(pos[0] - self.x, pos[1] - (self.y - 50 * self.px))
                if (far < 90 * self.px) != near:                      # the mouse comes near: he looks at it, and back when it goes
                    near = not near
                    self._tell("gaze", self._towards("pointer") if near else (0.0, 0.0))
            except Exception as e:
                log.debug("looking around: %s", e)

    def _keep_clear(self, zones: list):
        here = self.target if self.target is not None else self.x
        if self.post or not any(hits(self.rect(here), z) for z in zones):
            if self.tucked:
                self.tucked = False
                self._tell("show")
            return
        l, _, r, _ = self.area
        spots = [(float(x), h) for h in dict.fromkeys((self.high, 0.0, self._top() / 2, self._top())) for x in np.arange(l + MARGIN * self.px, r - MARGIN * self.px + 1, 24)]
        free = [s for s in spots if not any(hits(self.rect(*s), z) for z in zones)]
        best = min(free, key=lambda s: math.hypot(s[0] - self.x, s[1] - self.high)) if free else None
        if free and not self.tucked:
            self._tell("aside", *best)
        elif free:
            (self.x, self.high), self.tucked = best, False
            self.y = float(self.area[3]) - self.high
            self._tell("show")
        elif not self.tucked:
            self.tucked = True                                        # nowhere to go: out of sight until there is room
            self._tell("show")
