"""The quick hands of live mode: one step at a time, found by its real name where the app gives one.

The live model sees a picture and says "click Export at (373, 300)". Pictures blur and models miss by a few pixels, so the spot is checked
first: what does the app itself call the thing there? Is it the right name, the click lands; if not, the name is looked for in the app (its
own controls, then the printed words). Only a thing without any name is clicked by sight.

Every step still goes through tools/computer.py `_one`: the trading guard, no typing in password boxes, and the question before anything
is sent, bought or deleted for good.
"""
from __future__ import annotations

import difflib
import re
import time

from .core import runtime

DO = ["open", "click", "double_click", "right_click", "hover", "type", "key", "scroll", "drag", "select", "format", "menu", "window", "wait"]
WHERE = ["left", "right", "top_left", "top_right", "bottom_left", "bottom_right", "center", "maximize", "minimize", "restore", "focus", "close", "side_by_side"]
ALIAS = {"press": "key", "hotkey": "key", "shortcut": "key", "tap": "click", "launch": "open", "goto": "open", "go": "open", "write": "type", "move": "hover",
         "doubleclick": "double_click", "rightclick": "right_click", "pause": "wait"}
SITE = re.compile(r"(?:https?://)?(?:[\w-]+\.)+(?:com|org|net|ng|io|co|edu|gov|app|dev|ai|tv|me|info|uk|us)(?:[/?#:]\S*)?", re.I)
NAMED = ("ButtonControl", "SplitButtonControl", "MenuItemControl", "TabItemControl", "CheckBoxControl", "RadioButtonControl", "HyperlinkControl", "ListItemControl")
STEPS = {
    "type": "array", "description": "What to do, in order. Give everything you can already foresee in ONE call.", "items": {"type": "object", "properties": {
        "do": {"type": "string", "enum": DO},
        "on": {"type": "string", "description": "The words on it or its name: 'Save', 'Search box'. Always give it for click, double_click, right_click, hover."},
        "x": {"type": "integer", "description": "Where its middle is, 0-1000 across the screen"}, "y": {"type": "integer", "description": "0-1000 down the screen"},
        "x2": {"type": "integer"}, "y2": {"type": "integer"},
        "text": {"type": "string", "description": "type: the text. format: the look, e.g. 'bold, center'"},
        "enter": {"type": "boolean", "description": "type: press Enter afterwards"},
        "clear": {"type": "boolean", "description": "type: replace what is in the box"},
        "keys": {"type": "string", "description": "key: 'ctrl+s', 'enter', 'alt+left'"},
        "path": {"type": "string", "description": "menu: 'File > Save as'"},
        "amount": {"type": "integer", "description": "scroll: negative = down"},
        "name": {"type": "string", "description": "open: an app, a website or a file. window: part of its title"},
        "names": {"type": "array", "items": {"type": "string"}, "description": "window side_by_side: 2 to 4 titles"},
        "where": {"type": "string", "enum": WHERE, "description": "window: where to put it or what to do with it"},
        "seconds": {"type": "number"}}, "required": ["do"]}}


def _norm(s: str) -> str:
    return re.sub(r"[^\w+%=.\-]+", " ", (s or "").replace("&", "").lower()).strip()


def _core(s: str) -> str:
    """The name without the kind of thing it is and without its shortcut: "the Save button", "Save (Ctrl+S)" -> "save"."""
    s = _norm(re.sub(r"\([^)]*\)|\t.*|\b(?:ctrl|alt|shift)\+\S+", " ", s or "", flags=re.I))
    return " ".join(re.sub(r"\b(?:the|a|button|icon|link|tab|box|field|menu|checkbox|bar|item)\b", " ", s).split()) or s


def same(a: str, b: str) -> bool:
    """Do these two names certainly mean the same thing? ("Search box" and "Search", "Save" and "Save (Ctrl+S)", but not "Save" and "Save as")"""
    return bool(_core(a)) and _core(a) == _core(b)


def alike(a: str, b: str) -> bool:
    """Could they? One has the other in it, or a letter differs: good enough only when nothing here has exactly that name."""
    a, b = _core(a), _core(b)
    if not a or not b:
        return False
    short, long = sorted((a, b), key=len)
    return len(short) >= 3 and re.search(rf"(?:^|\s){re.escape(short)}(?:\s|$)", long) is not None or \
        len(short) >= 5 and difflib.SequenceMatcher(None, a, b).ratio() > 0.8


def glance():
    """The screen as a small grey picture, only to see whether something moved."""
    import numpy as np

    from .env import ocr
    try:
        return np.asarray(ocr.grab()[0].convert("L").resize((228, 128)), np.int16)
    except Exception:
        return None


def unchanged(a, b) -> bool:
    import numpy as np
    return a is not None and b is not None and float((np.abs(a - b) > 12).mean()) < 0.0002


def settle(most: float = 1.6, still: int = 1) -> None:
    """Until the screen stops moving (a page loading, a window opening), but not for long."""
    end, last, calm = time.time() + most, glance(), 0
    while time.time() < end:
        runtime.sleep(0.13)
        now = glance()
        calm = calm + 1 if unchanged(last, now) else 0
        if calm >= still or now is None:
            return
        last = now


def spot(on: str, x=None, y=None, exact: bool = True) -> tuple[int, int, str]:
    """Where to act, in screen pixels, and what it is called. ValueError if it isn't there. exact=False: only to point at it, so what is there will do."""
    from .env import computer as pc
    px = pc.to_px(x, y) if x is not None and y is not None else None
    if px is None and not on:
        raise ValueError("say what to act on: its name (on), and where you see it (x, y)")
    if px is None:
        pc.aim()
        return pc.locate(on, wait=2.0)
    pc.aim(*px)
    kind, _ = pc.under(*px)
    said = pc.name_at(*px)
    if not on:
        if not said and not pc.printed_at(*px):
            raise ValueError("I can't tell what is there. Say what it is (on) as well")
        return *px, said
    if same(on, said) and kind not in ("DocumentControl", "PaneControl", "WindowControl"):
        return *px, said
    # "\u00b2\u221ax", "\u00d7", "\u2699": a sign, not a name. Looking for it elsewhere finds any "x" on the screen (the one that closes the window), so the
    # place where it was seen counts. (Digits and + - = have a name the app knows them by: pc.ALSO.)
    sign = not re.search(r"[^\W\d_]{2}", on) and on.strip().lower() not in pc.ALSO
    if sign and kind in NAMED and said:
        return *px, said
    try:
        found = pc.locate(on, wait=0.2, near=px)
        if sign and max(abs(found[0] - px[0]), abs(found[1] - px[1])) > 60:
            raise ValueError("another one, somewhere else")
        return found
    except ValueError:
        # ("2\u221ax", "\u00d7", "\u2699": that is what it looks like, and the app has a word for it)
        if exact and kind in NAMED and said and not alike(on, said) and re.search(r"[^\W\d_]{3}", on):
            raise ValueError(f"at that spot is '{said[:60]}', and nothing here is called '{on}'") from None
        return *px, on if kind not in NAMED or not said else said                        # an icon, a picture, a canvas: by sight


def _window(s: dict) -> str:
    from .env import desktop
    where = str(s.get("where") or "focus").lower().replace("-", "_").replace(" ", "_")
    where = {"snap_left": "left", "snap_right": "right", "maximise": "maximize", "minimise": "minimize", "full": "maximize", "front": "focus"}.get(where, where)
    if where == "side_by_side" or s.get("names"):
        return desktop.arrange([str(n) for n in s.get("names") or []]) if s.get("names") else "Error: give names = the windows, 2 to 4."
    return "Done: " + desktop.window_action(desktop.find_window(str(s.get("name") or s.get("on") or "")), where)


def _open(ctx, name: str) -> str:
    from .tools import run_tool
    if not name:
        return "Error: say what to open (name)."
    if SITE.fullmatch(name.strip()):
        out = run_tool("open_target", {"target": name if "://" in name else f"https://{name}"}, ctx)
    else:
        out = run_tool("open_app", {"name": name}, ctx)
        if out.startswith("I couldn't find an app") and re.search(r"[\\/]|\.\w{2,5}$", name):
            out = run_tool("open_target", {"target": name}, ctx)
    if out.startswith(("Error", "Refused", "I couldn't", "The user said no", "Stopped", "Not found")):
        return out if not out.startswith("Not found") else f"Error: {out}"
    _ready()
    return f"Done: {out}"


def _ready(most: float = 5.0) -> None:
    """A window that has just appeared doesn't take keys yet: until it is in front, has the keyboard and has finished drawing itself."""
    import ctypes
    from ctypes import wintypes

    class GUI(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), *((n, wintypes.HWND) for n in ("active", "focus", "capture", "menu", "move", "caret")), ("rc", wintypes.RECT)]
    u = ctypes.windll.user32
    end = time.time() + most
    settle(2.5, still=2)
    while time.time() < end:
        g = GUI(cbSize=ctypes.sizeof(GUI))
        front = u.GetForegroundWindow()
        if front and u.GetGUIThreadInfo(u.GetWindowThreadProcessId(front, None), ctypes.byref(g)) and g.focus:
            return
        runtime.sleep(0.1)


def step(ctx, s: dict) -> str:
    """One step. Returns "Done: ..." or why it wasn't done."""
    from .env import computer as pc
    from .env.desktop import DesktopError
    from .tools.computer import _one
    runtime.check()
    act = str(s.get("do") or s.get("action") or "").strip().lower().replace(" ", "_").replace("-", "_")
    act = ALIAS.get(act, act)
    try:
        if act == "open":
            return _open(ctx, str(s.get("name") or s.get("on") or s.get("text") or ""))
        if act == "window":
            return _window(s)
        if act in ("click", "double_click", "right_click", "hover"):
            x, y, what = spot(str(s.get("on") or ""), s.get("x"), s.get("y"))
            return _one(ctx, {"action": act, "x": x, "y": y, "sure": True, "label": what if not s.get("on") else str(s["on"]), "seconds": s.get("seconds")})
        if act == "type":
            text = str(s.get("text") or "")
            if s.get("on") or s.get("x") is not None:
                x, y, what = spot(str(s.get("on") or ""), s.get("x"), s.get("y"))
                out = _one(ctx, {"action": "click", "x": x, "y": y, "sure": True, "label": what})
                if not out.startswith("Done"):
                    return out
                runtime.sleep(0.12)
            else:
                pc.aim()
            if s.get("clear"):
                out = _one(ctx, {"action": "key", "keys": "ctrl+a"})
                if not out.startswith("Done"):
                    return out
            out = _one(ctx, {"action": "type", "text": text})
            if out.startswith("Done") and s.get("enter"):
                sent = _one(ctx, {"action": "key", "keys": "enter"})
                return f"{out[:-1]} and pressed enter." if sent.startswith("Done") else sent
            return out
        if act not in DO:
            return f"Error: '{act}' isn't something I can do; use one of {', '.join(DO)}."
        a = {k: v for k, v in s.items() if k in ("on", "text", "keys", "path", "amount", "seconds")} | {"action": act}
        if act == "wait":
            return _one(ctx, {**a, "seconds": min(6.0, float(s.get("seconds") or 1))})
        if act in ("scroll", "drag") and s.get("x") is not None and s.get("y") is not None:
            a.pop("on", None)
            a["x"], a["y"] = pc.to_px(s["x"], s["y"])
            if act == "drag" and s.get("x2") is not None and s.get("y2") is not None:
                a["x2"], a["y2"] = pc.to_px(s["x2"], s["y2"])
            pc.aim(a["x"], a["y"])
            a["sure"] = True
        else:
            pc.aim()
        return _one(ctx, a)
    except DesktopError as e:
        return f"Error: {e}"
    except ValueError as e:                    # (not found, another window in the way, off the screen)
        return f"Error: {e}"


def words(s: dict) -> str:
    """The step in a few words, for the record (never what was typed)."""
    act = str(s.get("do") or "")
    if act == "type":
        return f"type {len(str(s.get('text') or ''))} characters" + (f" in {s['on']}" if s.get("on") else "")
    return " ".join(str(v)[:60] for v in (act, s.get("on") or s.get("name") or s.get("keys") or s.get("path") or "", s.get("where") or "") if v)
