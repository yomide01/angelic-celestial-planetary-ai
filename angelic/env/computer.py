"""Angelic using the computer the way a person does: it looks at the screen, moves ITS OWN pointer there, then
clicks, double-clicks, drags, hovers, scrolls and types (at a human pace), and looks again to check.

Windows has one real mouse, so "Angelic's own mouse" works like this: Angelic's orange pointer (hud/overlay.py)
glides to the target so you can see where it is going; for a click the real pointer jumps there, clicks, and
jumps back to where YOU left it. Hover and drag need the real pointer to stay, so for those it moves with
Angelic's. While Angelic is in control the screen has an orange border and a banner, and pressing Esc stops it.
If you are moving the mouse yourself, Angelic waits for you to stop first.

Eyes: screenshot() returns the whole screen with a coordinate grid (0-1000 across and down) and numbered
boxes on the front window's controls (from UI Automation), plus a legend. The picture goes straight to the
model that is deciding (agent.py attaches it), so it sees the screen itself, not someone's description of it.
"""
from __future__ import annotations

import ctypes
import io
import json
import logging
import math
import random
import subprocess
import sys
import threading
import re
import time
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger("angelic.computer")
user32 = ctypes.windll.user32

ROOT = Path(__file__).resolve().parents[2]
VK_ESCAPE = 0x1B
_state = {"active": False, "last": 0.0, "injected_esc": 0.0, "ours": None, "marks": {}, "proc": None, "target": None}
_lock = threading.RLock()
on_stop = None          # set by the HUD: what Esc does while Angelic is in control (stops the task)
IDLE_HIDE = 45.0        # seconds without an action before the "Angelic is using your computer" sign goes away
# how fast the hand moves and types: "deliberate" is easy to follow, "fast" only shows where it went
SPEEDS = {"deliberate": (1.0, 0.075), "balanced": (0.5, 0.03), "fast": (0.2, 0.006)}       # (share of the full glide, seconds a character)
_speed = {"now": "balanced"}


def set_speed(name: str) -> str:
    name = {"slow": "deliberate", "slower": "deliberate", "normal": "balanced", "medium": "balanced", "quick": "fast", "faster": "fast", "fastest": "fast"}.get(
        str(name).strip().lower(), str(name).strip().lower())
    if name in SPEEDS:
        _speed["now"] = name
    return _speed["now"]


# ── the overlay (border, banner, Angelic's pointer) ────────────────────────────────────────────────────────
def _overlay_send(cmd: dict) -> None:
    with _lock:
        p = _state["proc"]
        if p is None or p.poll() is not None:
            exe = Path(sys.executable)
            pyw = exe.with_name("pythonw.exe") if exe.name.lower() == "python.exe" else exe
            try:
                p = subprocess.Popen([str(pyw if pyw.exists() else exe), "-m", "angelic.hud.overlay"], cwd=str(ROOT),
                                     stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=0x08000000)   # CREATE_NO_WINDOW
            except OSError as e:
                log.info("overlay unavailable: %s", e)
                return
            _state["proc"] = p
            time.sleep(0.6)       # let the window come up before the first glide
            if _signs and cmd.get("cmd") != "live":              # (a fresh overlay doesn't know yet that he is watching)
                p.stdin.write((json.dumps({"cmd": "live", "text": "   ".join(_signs.values())}) + "\n").encode())
        try:
            p.stdin.write((json.dumps(cmd) + "\n").encode())
            p.stdin.flush()
        except OSError:
            _state["proc"] = None


def begin(text: str = "") -> None:
    """Show that Angelic is in control (border + banner) and listen for Esc."""
    text = text or _state.get("banner") or "Angelic Celestial Planetary AI is using your computer - press Esc to stop"
    with _lock:
        _state["last"] = time.time()
        if not _state["active"]:
            _state["active"] = True
            _overlay_send({"cmd": "show", "text": text})
            threading.Thread(target=_watch, daemon=True, name="computer-esc").start()
        else:
            _overlay_send({"cmd": "text", "text": text})


def end() -> None:
    with _lock:
        if _state["active"]:
            _state["active"] = False
            _overlay_send({"cmd": "hide"})


def shutdown() -> None:
    end()
    p = _state.get("proc")
    if p is not None:
        try:
            p.stdin.close()
        except OSError:
            pass


def _watch():
    """While Angelic is in control: Esc (yours, not Angelic's own key presses) stops it; the sign goes away
    after a few quiet seconds."""
    was_down = False
    while _state["active"]:
        down = bool(user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)
        if down and not was_down and time.time() - _state["injected_esc"] > 0.6:
            log.info("Esc pressed while Angelic was in control: stopping")
            end()
            if on_stop:
                try:
                    on_stop()
                except Exception:
                    log.exception("stop handler failed")
            return
        was_down = down
        if time.time() - _state["last"] > (_state.get("hide_after") or IDLE_HIDE):
            end()
            return
        time.sleep(0.03)


# ── pointing things out on the screen ─────────────────────────────────────────────────────────────────────
def box_at(x: int, y: int) -> tuple[int, int, int, int]:
    """The box round the control at this point (a small one round the point when the app doesn't say)."""
    from . import desktop
    w, h = screen_size()

    @desktop.on_uia_thread
    def probe():
        with desktop.uia() as auto:
            c = auto.ControlFromPoint(x, y)
            r = c.BoundingRectangle if c is not None else None
            return (r.left, r.top, r.right, r.bottom) if r is not None else None
    try:
        r = probe()
    except Exception:
        r = None
    if r and 6 < r[2] - r[0] < w * 0.4 and 6 < r[3] - r[1] < h * 0.3:
        return r
    return max(0, x - 45), max(0, y - 20), min(w, x + 45), min(h, y + 20)


def point_out(items: list, seconds: float = 14.0) -> None:
    """Ring things on the screen, each with a few words: items = [{"box": (l, t, r, b), "text": "..."}]. It is only drawn: nothing is clicked."""
    _overlay_send({"cmd": "mark", "items": items, "seconds": seconds})


def clear_marks() -> None:
    if _state["proc"] is not None:
        _overlay_send({"cmd": "unmark"})


_signs: dict[str, str] = {}


def live_sign(text: str = "", which: str = "live") -> None:
    """A sign at the top of the screen for as long as he sees or films: which = live (live mode), camera, screen (reading along). "" = off."""
    with _lock:
        if _signs.get(which, "") == text:
            return
        if text:
            _signs[which] = text
        else:
            _signs.pop(which, None)
        if _signs or _state["proc"] is not None:
            _overlay_send({"cmd": "live", "text": "   ".join(_signs.values())})


# ── the real mouse, gently ─────────────────────────────────────────────────────────────────────────────────
def cursor() -> tuple[int, int]:
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def screen_size() -> tuple[int, int]:
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def _wait_for_user(max_wait: float = 1200.0) -> None:
    """If you're moving the mouse right now, wait until you stop (Angelic doesn't fight you for it), then carry on."""
    from ..core import runtime
    end_at = time.time() + max_wait
    try:
        while time.time() < end_at:
            a = cursor()
            time.sleep(0.12)
            b = cursor()
            if a == b or b == _state["ours"]:
                return
            runtime.user_busy.set()
            _state["last"] = time.time()
            runtime.sleep(0.6)
    finally:
        runtime.user_busy.clear()


def _path(x0, y0, x1, y1, n):
    """A slightly curved, eased path - how a hand moves a mouse (fast in the middle, slow at the ends)."""
    dist = math.hypot(x1 - x0, y1 - y0)
    bend = random.uniform(-1, 1) * min(60.0, dist * 0.12)
    nx, ny = -(y1 - y0), (x1 - x0)
    nn = math.hypot(nx, ny) or 1.0
    pts = []
    for i in range(1, n + 1):
        t = i / n
        e = t * t * (3 - 2 * t)
        b = math.sin(math.pi * e) * bend
        pts.append((round(x0 + (x1 - x0) * e + b * nx / nn), round(y0 + (y1 - y0) * e + b * ny / nn)))
    pts[-1] = (round(x1), round(y1))
    return pts


def _glide_ms(x0, y0, x1, y1) -> int:
    return int(min(750, max(220, 200 + math.hypot(x1 - x0, y1 - y0) * 0.45)) * SPEEDS[_speed["now"]][0])


def _check(x: int, y: int) -> None:
    w, h = screen_size()
    if not (0 <= x < w and 0 <= y < h):
        raise ValueError(f"({x}, {y}) is off the screen (it's {w}x{h})")


def glide(x: int, y: int) -> None:
    """Angelic's pointer moves there (visibly); the real one doesn't."""
    start = _state.get("pointer") or cursor()
    ms = _glide_ms(*start, x, y)
    _overlay_send({"cmd": "move", "x": x, "y": y, "ms": ms})
    time.sleep(ms / 1000)
    _state["pointer"] = (x, y)


def _move_real(x: int, y: int) -> None:
    sx, sy = cursor()
    ms = _glide_ms(sx, sy, x, y)
    pts = _path(sx, sy, x, y, max(8, ms // 16))
    _overlay_send({"cmd": "move", "x": x, "y": y, "ms": ms})
    for px, py in pts:
        _state["last"] = time.time()
        user32.SetCursorPos(px, py)
        time.sleep(ms / 1000 / len(pts))
    _state["ours"] = (x, y)
    _state["pointer"] = (x, y)


BUTTONS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}


def click(x: int, y: int, button: str = "left", count: int = 1, keep: bool = False) -> None:
    _check(x, y)
    begin()
    _wait_for_user()
    yours = cursor()
    glide(x, y)
    user32.SetCursorPos(x, y)
    time.sleep(0.05)
    down, up = BUTTONS[button]
    for i in range(count):
        _state["last"] = time.time()             # noted BEFORE the click, or for a moment it looks like yours (user_active)
        user32.mouse_event(down, 0, 0, 0, 0)
        time.sleep(random.uniform(0.05, 0.09))
        user32.mouse_event(up, 0, 0, 0, 0)
        if i + 1 < count:
            time.sleep(random.uniform(0.07, 0.11))
    _overlay_send({"cmd": "click", "x": x, "y": y})
    _state["ours"] = (x, y)
    time.sleep(0.08)
    if not keep and cursor() == (x, y) and yours != (x, y):
        user32.SetCursorPos(*yours)          # your pointer goes back where you left it
        _state["ours"] = yours
    _state["last"] = time.time()


def hover(x: int, y: int, seconds: float = 1.0) -> None:
    _check(x, y)
    begin()
    _wait_for_user()
    _move_real(x, y)
    time.sleep(max(0.2, min(10.0, seconds)))
    _state["last"] = time.time()


def drag(x1: int, y1: int, x2: int, y2: int, button: str = "left") -> None:
    _check(x1, y1)
    _check(x2, y2)
    begin()
    _wait_for_user()
    _move_real(x1, y1)
    down, up = BUTTONS[button]
    _state["last"] = time.time()
    user32.mouse_event(down, 0, 0, 0, 0)
    time.sleep(0.12)
    ms = _glide_ms(x1, y1, x2, y2) + 250
    pts = _path(x1, y1, x2, y2, max(12, ms // 15))
    _overlay_send({"cmd": "move", "x": x2, "y": y2, "ms": ms})
    for px, py in pts:
        _state["last"] = time.time()
        user32.SetCursorPos(px, py)
        user32.mouse_event(0x0001, 0, 0, 0, 0)       # a move event too, for apps that need one (charts, canvases)
        time.sleep(ms / 1000 / len(pts))
    time.sleep(0.1)
    _state["last"] = time.time()
    user32.mouse_event(up, 0, 0, 0, 0)
    _state["ours"] = _state["pointer"] = (x2, y2)
    _state["last"] = time.time()


def scroll(x: int, y: int, amount: int) -> None:
    """amount in notches: negative = down."""
    _check(x, y)
    begin()
    _wait_for_user()
    yours = cursor()
    glide(x, y)
    user32.SetCursorPos(x, y)
    for _ in range(min(30, abs(int(amount)))):
        _state["last"] = time.time()
        user32.mouse_event(0x0800, 0, 0, 120 if amount > 0 else -120, 0)
        time.sleep(random.uniform(0.03, 0.07))
    time.sleep(0.1)
    if cursor() == (x, y) and yours != (x, y):
        user32.SetCursorPos(*yours)
    _state["last"] = time.time()


# ── the keyboard, at a human pace ──────────────────────────────────────────────────────────────────────────
def type_human(text: str, pace: float | None = None) -> None:
    """Character by character as Unicode key events (any language), with a person's uneven rhythm. Long text
    goes faster, so nothing takes more than ~20 s."""
    from .desktop import type_text
    from ..core import runtime
    begin()
    text = text.replace("\r\n", "\n")
    base = min(pace or SPEEDS[_speed["now"]][1], 20.0 / max(1, len(text)))
    for ch in text:
        runtime.check()
        type_text(ch, delay=0)
        pause = random.gauss(base, base * 0.35)
        if ch in " .,;:!?\n":
            pause += random.uniform(0.0, base * 1.2)
        time.sleep(max(0.002, pause))
        _state["last"] = time.time()


NAMES = {"enter": "enter", "return": "enter", "esc": "esc", "escape": "esc", "tab": "tab", "space": "space",
         "backspace": "backspace", "delete": "delete", "del": "delete", "up": "up", "down": "down", "left": "left",
         "right": "right", "home": "home", "end": "end", "pageup": "pageup", "pagedown": "pagedown", "pgup": "pageup",
         "pgdn": "pagedown", "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "shift": "shift", "win": "win",
         "windows": "win", "cmd": "win", "insert": "insert", "printscreen": "printscreen", "menu": "apps"}


def key(combo: str) -> str:
    """'enter', 'ctrl+s', 'alt+f4', 'ctrl+shift+esc', 'f5'."""
    import pyautogui
    parts = [p.strip().lower() for p in combo.replace(" ", "").split("+") if p.strip()]
    if not parts:
        raise ValueError("no key given")
    keys = [NAMES.get(p, p) for p in parts]
    bad = [k for k in keys if k not in pyautogui.KEYBOARD_KEYS]
    if bad:
        raise ValueError(f"unknown key {bad[0]!r}")
    begin()
    if "esc" in keys:
        _state["injected_esc"] = time.time()     # Angelic's own Esc doesn't count as you stopping it
    pyautogui.PAUSE = 0.05
    if len(keys) == 1:
        pyautogui.press(keys[0])
    else:
        pyautogui.hotkey(*keys, interval=0.06)
    _state["last"] = time.time()
    return "+".join(keys)


# ── working in ONE app: never act on a window that isn't it ────────────────────────────────────────────────
class WrongWindow(ValueError):
    """The action would land in another app (or the user is using the computer): refused."""


class _LASTINPUT(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def user_active(within: float = 4.0) -> bool:
    """Has the USER touched the mouse/keyboard in the last few seconds? Input Angelic sent itself doesn't count."""
    li = _LASTINPUT(ctypes.sizeof(_LASTINPUT), 0)
    if not user32.GetLastInputInfo(ctypes.byref(li)):
        return False
    idle = ((ctypes.windll.kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000
    return idle < within and time.time() - idle > _state["last"] + 0.3


def _pid_of(h) -> int:
    from .desktop import _pid
    return _pid(user32.GetAncestor(h, 2) or h) if h else 0


def _label(h) -> str:
    from .desktop import _title
    return _title(user32.GetAncestor(h, 2) or h)[:60] or "another window"


def set_target(query: str):
    from . import desktop
    w = desktop.find_window(query)
    _state["target"] = (w.hwnd, w.pid, w.title)
    first = _state.setdefault("first", {})
    if w.hwnd not in first and w.process.lower() not in desktop.TRADING_EXES:
        try:                                    # how its document looked before Angelic touched it
            first[w.hwnd] = desktop.document_state(w.hwnd)
        except Exception as e:
            log.debug("no first look: %s", e)
            first[w.hwnd] = ""
    _state["shared_host"] = w.process.lower() == "applicationframehost.exe"
    return w


def aim(x: int | None = None, y: int | None = None) -> str:
    """Work in the window at this point, or in the one in front: for live mode, where you say what to do and look on. Returns its title."""
    from . import desktop
    h = user32.WindowFromPoint(wintypes.POINT(int(x), int(y))) if x is not None else user32.GetForegroundWindow()
    h = (user32.GetAncestor(h, 2) or h) if h else 0
    import os
    if not h or desktop._pid(h) == os.getpid():              # my own panel, or nothing: the app right behind it
        w = next((w for w in desktop.windows() if not w.minimized), None)
        if w is None:
            raise WrongWindow("no app window is open")
        h = w.hwnd
    import psutil
    pid = desktop._pid(h)
    try:
        shared = psutil.Process(pid).name().lower() == "applicationframehost.exe"
    except Exception:
        shared = False
    _state["target"], _state["shared_host"] = (int(h), pid, desktop._title(h)), shared
    if user32.GetForegroundWindow() != h and not in_target():
        w = next((w for w in desktop.windows() if w.hwnd == h), None)
        if w is not None:
            desktop.focus(w)
    return _state["target"][2]


# ── finding things by what they say ────────────────────────────────────────────────────────────────────────
def front_rect() -> tuple[int, int, int, int]:
    from . import desktop
    return desktop._rect(user32.GetForegroundWindow())


# what people (and models) call keys that their app names differently (the Calculator's buttons, mostly)
ALSO = {"0": "Zero", "1": "One", "2": "Two", "3": "Three", "4": "Four", "5": "Five", "6": "Six", "7": "Seven",
        "8": "Eight", "9": "Nine", "+": "Plus", "-": "Minus", "\u2212": "Minus", "*": "Multiply by", "x": "Multiply by",
        "\u00d7": "Multiply by", "multiply": "Multiply by", "/": "Divide by", "\u00f7": "Divide by", "divide": "Divide by",
        "=": "Equals", ".": "Decimal separator", "%": "Percent", "c": "Clear", "ce": "Clear entry"}


def locate(name: str, wait: float = 2.5, near: tuple[int, int] | None = None) -> tuple[int, int, str]:
    """Where `name` is in the app in front: an item of an open menu, a control with that name (UI Automation), or
    words printed on the screen (offline text reading). It may still be on its way (a dialog opening), so it looks
    again for a moment. Raises ValueError with what IS there when it can't be found."""
    from . import desktop, ocr
    from ..core import runtime
    name = str(name).strip()
    end_at = time.time() + wait
    texts: list = []
    while True:
        m = pick(_menu_marks(), name)
        if m is not None:
            if "disabled" in m.state:
                raise ValueError(f"'{name}' is greyed out")
            return (m.rect[0] + m.rect[2]) // 2, (m.rect[1] + m.rect[3]) // 2, f"menu item '{m.name[:50]}'"
        fg = user32.GetForegroundWindow()
        spots = []
        for hwnd in dict.fromkeys(h for h in (fg, (_state.get("target") or (0,))[0]) if h):
            try:
                spots = desktop.find_named(hwnd, name) if len(name) > 1 or name.isalpha() else []
                if name.lower() in ALSO and not any(s.name.lower() == name.lower() for s in spots):
                    other = [s for s in desktop.find_named(hwnd, ALSO[name.lower()])
                             if s.name.lower() == ALSO[name.lower()].lower()]
                    if other:
                        return *other[0].center, f"{desktop_short(other[0].ctype)} '{other[0].name}'"
            except Exception as e:
                log.debug("finding %r: %s", name, e)
            if spots:
                break
        exact = [s for s in spots if s.name.lower().replace("&", "").split("\t")[0].strip(". ") == name.lower().strip(". ")]
        if near and len(exact) > 1:                 # several with that name: the one closest to where it was seen
            exact.sort(key=lambda s: math.hypot(s.center[0] - near[0], s.center[1] - near[1]))
        for s in exact or spots[:1]:
            if s.enabled and (exact or s.ctype in desktop.INTERACTIVE):
                return *s.center, f"{desktop_short(s.ctype)} '{s.name[:50]}'"
        try:                                        # words in a document: exactly where the app says they are
            spot = desktop.text_spot(fg, name)
            if spot:
                return *spot, f"the text '{name[:50]}'"
        except Exception as e:
            log.debug("text spot: %s", e)
        try:
            texts = ocr.read_screen(front_rect())
            t = ocr.find(name, texts)
            if t is not None:
                return *t.center, f"the text '{t.text[:50]}'"
        except Exception as e:
            log.debug("reading the screen: %s", e)
        if exact:
            raise ValueError(f"'{name}' is there but greyed out")
        if spots:
            return *spots[0].center, f"{desktop_short(spots[0].ctype)} '{spots[0].name[:50]}'"
        if time.time() > end_at:
            break
        runtime.sleep(0.35)
    around = "; ".join(t.text[:30] for t in texts[:40])
    raise ValueError(f"nothing called '{name}' is showing in the app in front." +
                     (f" Words on it now: {around}" if around else ""))


def under(x: int, y: int) -> tuple[str, str]:
    """(kind, name) of the control under this point; ("", "") if it can't be told."""
    from . import desktop

    @desktop.on_uia_thread
    def probe():
        with desktop.uia() as auto:
            c = auto.ControlFromPoint(x, y)
            for _ in range(3):
                if c is None:
                    break
                kind, name = c.ControlTypeName, (c.Name or "").strip()
                if kind in ("ButtonControl", "SplitButtonControl", "MenuItemControl", "TabItemControl",
                            "CheckBoxControl", "RadioButtonControl", "HyperlinkControl", "ListItemControl") and name:
                    return kind, name
                if kind in ("DocumentControl", "EditControl"):
                    return kind, desktop.word_at(auto, c, x, y) or name
                if kind in ("PaneControl", "WindowControl", "CustomControl"):
                    return kind, name
                c = c.GetParentControl()
        return "", ""
    try:
        return probe()
    except Exception:
        return "", ""


def picture_of(hwnd: int):
    """A picture of one window, even if other windows cover it (None if the app doesn't allow it)."""
    from PIL import Image
    from . import desktop
    l, t, r, b = desktop._rect(hwnd)
    w, h = r - l, b - t
    if w < 40 or h < 40 or user32.IsIconic(hwnd):
        return None
    gdi = ctypes.windll.gdi32
    u = ctypes.WinDLL("user32")
    for fn, res, args in ((u.GetWindowDC, wintypes.HDC, [wintypes.HWND]),
                          (u.PrintWindow, wintypes.BOOL, [wintypes.HWND, wintypes.HDC, wintypes.UINT]),
                          (u.ReleaseDC, ctypes.c_int, [wintypes.HWND, wintypes.HDC])):
        fn.restype, fn.argtypes = res, args
    g = ctypes.WinDLL("gdi32")
    g.CreateCompatibleDC.restype, g.CreateCompatibleDC.argtypes = wintypes.HDC, [wintypes.HDC]
    g.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    g.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    g.SelectObject.restype, g.SelectObject.argtypes = wintypes.HGDIOBJ, [wintypes.HDC, wintypes.HGDIOBJ]
    g.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                            ctypes.c_void_p, wintypes.UINT]
    g.DeleteObject.argtypes, g.DeleteDC.argtypes = [wintypes.HGDIOBJ], [wintypes.HDC]
    del gdi
    wdc = u.GetWindowDC(hwnd)
    mdc = g.CreateCompatibleDC(wdc)
    bmp = g.CreateCompatibleBitmap(wdc, w, h)
    g.SelectObject(mdc, bmp)
    try:
        if not u.PrintWindow(hwnd, mdc, 2):               # 2 = also what the graphics card draws
            return None
        head = (ctypes.c_uint32 * 10)(40, w, ctypes.c_uint32(-h).value, 1 | (32 << 16), 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        if not g.GetDIBits(mdc, bmp, 0, h, buf, head, 0):
            return None
        img = Image.frombuffer("RGB", (w, h), buf.raw, "raw", "BGRX", 0, 1)
        return img if img.getextrema() != ((0, 0), (0, 0), (0, 0)) else None
    finally:
        g.DeleteObject(bmp)
        g.DeleteDC(mdc)
        u.ReleaseDC(hwnd, wdc)


def glimpse() -> dict:
    """A quick note of how the app looks now, to tell afterwards what an action changed."""
    from . import desktop, ocr
    out = {"title": "", "front": _label(user32.GetForegroundWindow()), "doc": "", "img": None}
    t = _state.get("target")
    try:
        if t:
            out["title"] = desktop._title(t[0])
            out["doc"] = desktop.document_state(t[0])
        out["img"] = ocr.grab(front_rect())[0].convert("L").resize((160, 100))
    except Exception as e:
        log.debug("glimpse: %s", e)
    return out


def what_changed(before: dict, after: dict) -> str:
    """In words, what is different since `before` - or that nothing is."""
    bits = []
    if before.get("front") != after.get("front"):
        bits.append(f"now in front: '{after.get('front')}'")
    if before.get("title") != after.get("title") and after.get("title"):
        bits.append(f"window title is now '{after['title'][:70]}'")
    if before.get("doc") != after.get("doc") and after.get("doc"):
        bits.append("the document is now -> " + after["doc"].replace("\n", " | "))
    a, b = before.get("img"), after.get("img")
    if a is not None and b is not None and a.size == b.size:
        from PIL import ImageChops
        diff = ImageChops.difference(a, b).point(lambda v: 255 if v > 14 else 0)
        share = sum(1 for v in diff.getdata() if v) / (a.size[0] * a.size[1])
        if not bits and share < 0.0004:
            return ("NOTHING VISIBLY CHANGED: that probably missed or did nothing. Find out why before going on; don't "
                    "repeat it.")
        if not bits:
            bits.append(f"about {max(1, round(share * 100))}% of the window looks different")
    return ("What changed: " + "; ".join(bits) + ".") if bits else ""


def name_at(x: int, y: int) -> str:
    """What the control under this point is called (empty if it doesn't say)."""
    from .trade_guard import _uia_name
    return _uia_name(x, y).split(" | ")[0]


def printed_at(x: int, y: int) -> str:
    """The words printed at this point (for apps that don't name their controls)."""
    from . import ocr
    try:
        for t in ocr.read_screen((x - 150, y - 24, x + 150, y + 24)):
            if t.rect[0] - 14 <= x <= t.rect[2] + 14 and t.rect[1] - 10 <= y <= t.rect[3] + 10:
                return t.text
    except Exception as e:
        log.debug("printed at: %s", e)
    return ""


def _asks_for(question: str, app: str) -> bool:
    """"Let Camera access your microphone?" is Windows' own window, but it's the app's question: it stands in the app's way until it is answered."""
    m = re.match(r"(?:let|allow|do you want to (?:let|allow)) (.{2,40}?) (?:to )?(?:access|use|send|run|make|open|connect)\b.*\?$", question or "", re.I)
    return bool(m) and m[1].lower() in (app or "").lower()


def _mine(h) -> bool:
    """Is this window (or the window this control is in) the app Angelic is working in? Its dialogs count too. Store
    apps (Calculator, Photos, Settings...) all live in one Windows host process, so there the window itself counts."""
    t = _state.get("target")
    if not t or not h:
        return False
    root = user32.GetAncestor(h, 2) or h
    if user32.GetAncestor(h, 3) == t[0] or _asks_for(_label(h), t[2]):       # a window the app put up, or Windows' question about the app
        return True
    if _pid_of(h) != t[1]:
        return False
    return root == t[0] or not _state.get("shared_host")


def in_target() -> bool:
    return _mine(user32.GetForegroundWindow())


def _to_main_screen(hwnd: int) -> bool:
    """My eyes see the main screen only. An app on a second one is brought over before I work in it (its size kept where it fits)."""
    from . import desktop
    if len(desktop.monitors()) < 2 or desktop._monitor_of(desktop._rect(hwnd)) == 1:
        return False
    w = next((x for x in desktop.windows() if x.hwnd == hwnd), None)
    if w is None:                                       # a dialog or menu of the app: its window has been brought over already
        return False
    big = bool(user32.IsZoomed(hwnd))
    desktop.window_action(w, "move_to_monitor", monitor=1)
    if big:
        user32.ShowWindow(hwnd, 3)
    time.sleep(0.3)
    if desktop._monitor_of(desktop._rect(hwnd)) != 1:
        raise WrongWindow(f"'{w.title[:60]}' is on the second screen, where I can't see, and it can't be moved. Ask the user to drag it to the main screen.")
    log.info("brought '%s' over from the second screen", w.title[:60])
    return True


def bring_target(max_wait: float = 1200.0) -> None:
    """The app Angelic is working in must be in front. If the USER switched away and is busy, Angelic pauses, and
    carries on by itself a few seconds after they stop: it never pulls the screen away from someone using it. Only
    when they stay busy for a very long time (20 minutes) does it hand the job back."""
    from ..core import runtime
    from . import desktop
    t = _state.get("target")
    if not t:
        raise WrongWindow("say which app you're working in: window='<its name>' (e.g. 'Notepad', 'Headway')")
    if not user32.IsWindow(t[0]):
        _state["target"] = None
        raise WrongWindow(f"the window you were working in ({t[2][:60]}) is closed. Open it again with open_app.")
    if in_target():
        _to_main_screen(t[0])
        return
    end_at = time.time() + max_wait
    told = False
    try:
        while user_active():
            if time.time() > end_at:
                raise WrongWindow(f"the user is using the computer (in '{_label(user32.GetForegroundWindow())}'). Don't "
                                  "take the screen from them: stop here and tell them what's left to do.")
            if not told:
                told = True
                runtime.user_busy.set()
                begin("You're using the computer: Angelic Celestial Planetary AI is waiting and carries on when you pause (Esc = stop)")
            _state["last"] = time.time()
            runtime.sleep(0.4)
    finally:
        runtime.user_busy.clear()
    if told:
        begin()
    for _ in range(3):                 # a window that is just opening can lose the front again: make sure it stays
        w = next((x for x in desktop.windows() if x.hwnd == t[0]), None)
        if w is not None and desktop.focus(w):
            time.sleep(0.3)
            if in_target():
                _to_main_screen(t[0])
                return
        time.sleep(0.3)
    raise WrongWindow(f"couldn't bring '{t[2][:60]}' to the front; '{_label(user32.GetForegroundWindow())}' is there.")


def require_point(x: int, y: int) -> None:
    """The window under this point must belong to the app Angelic is working in."""
    bring_target()
    h = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not _mine(h):
        raise WrongWindow(f"{pos(x, y)} is on '{_label(h)}', not on the app you're working in "
                          f"({_state['target'][2][:50]}). Nothing was clicked, and the same click will fail again. If that window belongs to your job, "
                          f"click with window='{_label(h)}'; else close it or move it away first.")


def require_focus() -> None:
    bring_target()
    if not in_target():
        raise WrongWindow("the keyboard focus isn't in the app you're working in. Nothing was typed.")


def _norm(name: str) -> str:
    return name.split("  ")[0].replace("&", "").replace("...", "").strip().lower()


def pick(marks: list, name: str):
    """The mark whose name is this menu item (exact, ignoring shortcuts like 'Ctrl+G'); None if there's none."""
    return next((m for m in marks if _norm(m.name.removeprefix("menu ")) == _norm(name)), None)


# ── eyes ───────────────────────────────────────────────────────────────────────────────────────────────────
def _font(size):
    from PIL import ImageFont
    try:
        return ImageFont.truetype("arialbd.ttf", size)
    except OSError:
        return ImageFont.load_default()


def to_px(x, y) -> tuple[int, int]:
    """A position as the models give it (0-1000 across and down the screen) in real screen pixels. One scale for every
    model: half of them answer on it whatever the picture's labels say, and a mix-up means clicking beside the target."""
    x, y = float(x), float(y)
    if not (0 <= x <= 1000 and 0 <= y <= 1000):
        raise ValueError(f"({x:g}, {y:g}) is off the screen: positions go from 0 to 1000 in both directions (0,0 = top left, "
                         "1000,1000 = bottom right), as on the grid labels")
    w, h = screen_size()
    return min(w - 1, round(x * w / 1000)), min(h - 1, round(y * h / 1000))


def pos(px: float, py: float) -> str:
    """Screen pixels written on the models' scale."""
    w, h = screen_size()
    return f"({round(px * 1000 / w)},{round(py * 1000 / h)})"


def _grid(img, ox: int = 0, oy: int = 0, zoom: float = 1.0, step: int = 100):
    """Light grid lines every `step` units, labelled on the 0-1000 scale of the whole screen."""
    from PIL import ImageDraw
    d = ImageDraw.Draw(img, "RGBA")
    f = _font(11)
    w, h = img.size
    sw, sh = screen_size()
    for u in range(step, 1000, step):
        px, py = (u * sw / 1000 - ox) * zoom, (u * sh / 1000 - oy) * zoom
        if 0 < px < w:
            d.line([(px, 0), (px, h)], fill=(255, 0, 200, 70), width=1)
            d.rectangle([px + 1, 0, px + 26, 13], fill=(0, 0, 0, 150))
            d.text((px + 3, 0), str(u), fill=(255, 230, 0, 255), font=f)
        if 0 < py < h:
            d.line([(0, py), (w, py)], fill=(255, 0, 200, 70), width=1)
            d.rectangle([0, py + 1, 26, py + 14], fill=(0, 0, 0, 150))
            d.text((2, py + 1), str(u), fill=(255, 230, 0, 255), font=f)


class _Mark:
    def __init__(self, ctype, name, rect, value="", state=None):
        self.ctype, self.name, self.rect, self.value, self.state = ctype, name, rect, value, state or []


TF_ORDER = ["M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1", "MN"]
LINE_STUDIES = ["Cursor", "Crosshair", "Vertical Line", "Horizontal Line", "Trend Line", "Equidistant Channel",
                "Fibonacci Retracement", "Text", "Shapes menu"]      # MT5's default Line Studies toolbar


def _trading_marks(w) -> list:
    """MetaTrader hides its controls' names, so its own toolbars get marks from their real positions: the
    Timeframes buttons (MT5's fixed order M1..MN - their labels are printed on them; zoom to confirm), the Line
    Studies drawing tools, and every chart's drawing area. The Standard toolbar gets none (it holds New Order
    and Algo Trading, and the guard refuses it)."""
    from . import desktop

    @desktop.on_uia_thread
    def collect():
        out = []
        with desktop.uia() as auto:
            root = auto.ControlFromHandle(w.hwnd)

            def walk(c, d):
                try:
                    kids = c.GetChildren()
                except Exception:
                    return
                for k in kids:
                    if k.ControlTypeName == "MenuBarControl":
                        for it in k.GetChildren():
                            r = it.BoundingRectangle
                            if it.Name in ("File", "View", "Insert", "Charts", "Tools", "Window", "Help") \
                                    and r.right - r.left > 4:
                                out.append(_Mark("Menu", f"menu {it.Name}", (r.left, r.top, r.right, r.bottom)))
                        continue
                    if k.ControlTypeName == "ToolBarControl" and k.Name in ("Timeframes", "Line Studies"):
                        buttons = [b for b in k.GetChildren() if b.ControlTypeName != "SeparatorControl"]
                        tb_hwnd = k.NativeWindowHandle
                        for i, b in enumerate(buttons):
                            r = b.BoundingRectangle
                            if r.right - r.left < 4:
                                continue          # hidden (toolbar cut off at the screen edge)
                            cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
                            if tb_hwnd and user32.WindowFromPoint(wintypes.POINT(cx, cy)) != tb_hwnd:
                                continue          # covered by something else (MT5's own top-right icons)
                            if k.Name == "Timeframes":
                                label = (f"timeframe {TF_ORDER[i]}" if len(buttons) == 9 else f"timeframe button {i + 1}")
                            else:
                                tool_name = LINE_STUDIES[i] if len(buttons) == len(LINE_STUDIES) else f"tool {i + 1}"
                                label = f"drawing tool: {tool_name} (zoom to check the icon)"
                            out.append(_Mark("Button", f"{k.Name}: {label}", (r.left, r.top, r.right, r.bottom)))
                    elif d < 4:
                        walk(k, d + 1)
            walk(root, 0)
        return out
    marks = []
    try:
        marks = collect()
    except Exception as e:
        log.debug("trading marks: %s", e)
    import re as _re
    from . import trade_guard as tg
    P = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    charts = []

    def cb(h, _):
        t = tg._title(h)
        if user32.IsWindowVisible(h) and _re.match(r"^[A-Za-z0-9._#&+-]+,((M|H|D|W|MN)\d*|Daily|Weekly|Monthly)$", t):
            charts.append((h, t))
        return True
    user32.EnumChildWindows(w.hwnd, P(cb), 0)
    # stacking order of the chart windows (front first): a chart fully covered by one in front of it isn't shown
    order = []
    if charts:
        mdi = user32.GetParent(charts[0][0])
        h = user32.GetWindow(mdi, 5)              # GW_CHILD: the front-most chart
        while h and len(order) < 60:
            order.append(h)
            h = user32.GetWindow(h, 2)            # GW_HWNDNEXT
    rank = {h: i for i, h in enumerate(order)}
    charts.sort(key=lambda c: rank.get(c[0], 999))
    shown = []
    for h, t in charts[:12]:
        l, tp, r, b = tg._rect(h)
        if any(sl <= l and st <= tp and sr >= r and sb >= b for sl, st, sr, sb in shown) or \
                (shown and user32.IsZoomed(charts[0][0])):
            continue                      # hidden behind a chart in front of it
        shown.append((l, tp, r, b))
        if r - l > 100 and b - tp > 80:
            # leave out the top-left corner (One Click Trading panel): the mark sits in the chart's middle
            marks.append(_Mark("Chart", f"chart {t} (drawing area)", (l + 300, tp + 100, r - 10, b - 10)))
    return marks


def _menu_marks() -> list:
    """Items of any open popup menu (right-click menus, File/Charts/... menus and their submenus), by name."""
    from . import desktop
    P = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    popups = []

    def cb(h, _):
        b = ctypes.create_unicode_buffer(32)
        user32.GetClassNameW(h, b, 32)
        if b.value == "#32768" and user32.IsWindowVisible(h):
            popups.append(int(h))
        return True
    user32.EnumWindows(P(cb), 0)
    if not popups:
        return []

    @desktop.on_uia_thread
    def collect():
        out = []
        with desktop.uia() as auto:
            for h in popups:
                try:
                    menu = auto.ControlFromHandle(h)
                    items = menu.GetChildren()
                except Exception:
                    continue
                for it in items:
                    try:
                        if it.ControlTypeName != "MenuItemControl" or not it.Name:
                            continue
                        r = it.BoundingRectangle
                        if r.right - r.left > 4:
                            state = [] if it.IsEnabled else ["disabled"]
                            out.append(_Mark("MenuItem", it.Name.replace("\t", "  "), (r.left, r.top, r.right, r.bottom),
                                             state=state))
                    except Exception:
                        continue
        return out
    try:
        return collect()
    except Exception:
        return []


def _front_marks(max_marks: int = 60) -> list:
    """Numbered boxes for the front window's controls (UI Automation). Trading terminals get their own (their
    controls' names aren't exposed, and the normal snapshot refuses them)."""
    from . import desktop
    if _state.get("target") and not in_target():
        return []                         # another app is in front: its controls are not Angelic's to click
    menus = _menu_marks()
    if menus:
        return menus[:max_marks]          # an open menu is what matters now
    try:
        w = desktop.find_window("")
        if w.process.lower() in ("terminal64.exe", "terminal.exe"):
            return _trading_marks(w)[:max_marks]
        nodes = desktop.snapshot(w, max_nodes=300)
    except Exception as e:
        log.debug("no marks: %s", e)
        return []
    sw, sh = screen_size()
    out = []
    for n in nodes:
        x0, y0, x1, y1 = n.rect
        if (n.ctype in desktop.INTERACTIVE and "off-screen" not in n.state and x1 - x0 > 4 and y1 - y0 > 4
                and x0 < sw and y0 < sh and x1 > 0 and y1 > 0 and (x1 - x0) * (y1 - y0) < sw * sh * 0.5):
            out.append(n)
        if len(out) >= max_marks:
            break
    return out


def screenshot(marks: bool = True) -> tuple[bytes, str]:
    """The whole screen as Angelic's eyes get it: grid + numbered controls. Returns (JPEG, legend)."""
    import mss
    from PIL import Image, ImageDraw
    begin()                   # looking at your screen counts too: the sign shows (it isn't in the picture)
    with mss.MSS() if hasattr(mss, "MSS") else mss.mss() as s:
        mon = s.monitors[1]
        shot = s.grab(mon)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    ox, oy = mon["left"], mon["top"]
    img_plain = img.copy()
    nodes = _front_marks() if marks else []
    d = ImageDraw.Draw(img, "RGBA")
    f = _font(12)
    legend, table = [], {}
    for i, n in enumerate(nodes, 1):
        x0, y0, x1, y1 = (n.rect[0] - ox, n.rect[1] - oy, n.rect[2] - ox, n.rect[3] - oy)
        d.rectangle([x0, y0, x1, y1], outline=(0, 200, 255, 220), width=2)
        tag = str(i)
        tw = d.textlength(tag, font=f) + 6
        d.rectangle([x0, y0, x0 + tw, y0 + 15], fill=(0, 200, 255, 230))
        d.text((x0 + 3, y0), tag, fill=(0, 0, 0), font=f)
        cx, cy = (n.rect[0] + n.rect[2]) // 2, (n.rect[1] + n.rect[3]) // 2
        table[i] = (cx, cy, f"{desktop_short(n.ctype)} '{n.name[:50]}'")
        legend.append(f"[{i}] {desktop_short(n.ctype)} '{n.name[:60]}'"
                      + (f" = {n.value[:40]!r}" if n.value else "") + (f" ({', '.join(n.state)})" if n.state else "")
                      + f" at {pos(cx, cy)}")
    tfs = [n.name.rsplit(" ", 1)[-1] for n in nodes if n.name.startswith("Timeframes: timeframe")]
    if any(n.name.startswith(("Line Studies", "chart ")) for n in nodes) and len(tfs) < 9:
        legend.append("NOTE: MT5's timeframe buttons " + ("other than " + ", ".join(tfs) + " " if tfs else "") +
                      "are hidden here (covered by MT5's own icons). To change timeframe: click 'menu Charts', then "
                      "'Timeframes', then the one you want (menu items get numbers). Drawing tools only arm a tool: "
                      "don't click them unless you are about to draw.")
    if marks and len([n for n in nodes if n.name]) < 12:
        words = _screen_words(img_plain, ox, oy)
        if words:
            legend.append("Words on it (click them with on='...'): " + words)
    if marks and nodes and in_target():
        try:
            from . import desktop
            said = desktop.document_state(_state["target"][0])
            if said:
                legend.append(said)
        except Exception as e:
            log.debug("no document state: %s", e)
    _grid(img, ox, oy)
    _state["marks"] = table
    if img.width > 1600:
        img = img.resize((1600, round(img.height * 1600 / img.width)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    data = buf.getvalue()
    try:
        from ..config import DATA
        (DATA / "captures").mkdir(parents=True, exist_ok=True)
        (DATA / "captures" / "computer_latest.jpg").write_bytes(data)
    except Exception:
        pass
    return data, "\n".join(legend)


def _screen_words(img, ox: int, oy: int, limit: int = 60) -> str:
    """The text in the front window with positions, for apps that don't name their controls."""
    from . import ocr
    try:
        l, t, r, b = front_rect()
        l, t, r, b = max(0, l - ox), max(0, t - oy), min(img.width, r - ox), min(img.height, b - oy)
        if r - l < 40 or b - t < 40:
            return ""
        return "; ".join(f"'{x.text[:40]}' {pos(*x.center)}"
                         for x in ocr.read_image(img.crop((l, t, r, b)), ox + l, oy + t)[:limit])
    except Exception as e:
        log.debug("no words: %s", e)
        return ""


def desktop_short(ctype: str) -> str:
    return ctype.replace("Control", "")


def zoom(x0: int, y0: int, x1: int, y1: int) -> bytes:
    """A close-up of part of the screen (enlarged); the grid labels keep the scale of the whole screen."""
    import mss
    from PIL import Image
    w, h = screen_size()
    x0, y0, x1, y1 = max(0, min(x0, x1)), max(0, min(y0, y1)), min(w, max(x0, x1)), min(h, max(y0, y1))
    if x1 - x0 < 20 or y1 - y0 < 20:
        raise ValueError("the zoom area is too small")
    with mss.MSS() if hasattr(mss, "MSS") else mss.mss() as s:
        shot = s.grab({"left": x0, "top": y0, "width": x1 - x0, "height": y1 - y0})
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    z = max(1.0, min(4.0, 1200 / img.width, 900 / img.height))
    img = img.resize((round(img.width * z), round(img.height * z)), Image.LANCZOS)
    step = 50 if (x1 - x0) > w * 0.4 else 20 if (x1 - x0) > w * 0.15 else 10
    _grid(img, x0, y0, zoom=z, step=step)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def mark(n: int) -> tuple[int, int, str]:
    t = _state["marks"].get(int(n))
    if not t:
        raise ValueError(f"there's no mark [{n}] in the last screenshot - take a new screenshot")
    return t


def password_at(x: int, y: int) -> bool:
    """Is the control at that point (or the one with the keyboard focus) a password box?"""
    from . import desktop

    @desktop.on_uia_thread
    def probe():
        with desktop.uia() as auto:
            for c in (auto.ControlFromPoint(x, y) if x is not None else None, auto.GetFocusedControl()):
                try:
                    if c is not None and c.IsPassword:
                        return True
                except Exception:
                    pass
        return False
    try:
        return bool(probe())
    except Exception:
        return False
