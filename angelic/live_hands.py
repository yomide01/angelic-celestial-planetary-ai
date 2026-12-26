"""The quick hands of live mode: one step at a time, found by its real name where the app gives one.

The live model sees a picture and says "click Export at (373, 300)". Pictures blur and models miss by a few pixels, so the spot is checked
first: what does the app itself call the thing there? Is it the right name, the click lands; if not, the name is looked for in the app (its
own controls, then the printed words). Only a thing without any name is clicked by sight.

Every step still goes through tools/computer.py `_one`: the trading guard, no typing in password boxes, and the question before anything
is sent, bought or deleted for good.

And a step counts as done when its result is there, not when the mouse has clicked: a closed window is gone, an opened one is there, a
maximised one fills the screen. If a click changed nothing, that is said.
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


# ── did it really happen? ──
def _until(test, most: float) -> bool:
    """Is it so, now or within this many seconds?"""
    end = time.time() + most
    while not test():
        if time.time() > end:
            return False
        runtime.sleep(0.12)
    return True


def _listed(hwnd: int):
    """That window as it is now; None when it isn't on the screen or in the taskbar any more."""
    from .env import desktop
    return next((w for w in desktop.windows() if w.hwnd == hwnd), None)


def _in_front(w) -> bool:
    """Is it the window in front, or is a box of its own there?"""
    import ctypes

    from .env import desktop
    return any(v.foreground and (v.hwnd == w.hwnd or ctypes.windll.user32.GetWindow(v.hwnd, 4) == w.hwnd) for v in desktop.windows())


def _gone(w, there: set, most: float = 3.0) -> str:
    """After a window was asked to close: "Done: ..." only when it is gone. there: the windows that were open before."""
    from .env import desktop
    if _until(lambda: _listed(w.hwnd) is None, most):
        return f"Done: closed {w.title[:60]} (checked: it is gone)."
    asks = next((v.title for v in desktop.windows() if v.pid == w.pid and v.hwnd not in there), "")
    return (f"Error: {w.title[:60]} is still open. " + (f"It is asking something first ('{asks[:60]}'), probably whether to save changes: tell them, and let them choose."
            if asks else "It may be asking whether to save changes. Look before you try again; don't just repeat it."))


def _in_place(w, where: str) -> bool:
    """Is the window's corner where that half or quarter of the screen begins? (Its size may differ: some windows can't be made small.)"""
    from .env import desktop
    now = _listed(w.hwnd)
    if now is None or now.minimized:
        return False
    mons = desktop.monitors()
    l, t, r, b = desktop.work_area(mons[now.monitor - 1] if 1 <= now.monitor <= len(mons) else mons[0])
    fx, fy, _, _ = desktop.PLACES[where]
    return abs(now.rect[0] - (l + (r - l) * fx)) <= 24 and abs(now.rect[1] - (t + (b - t) * fy)) <= 24


def _find(name: str):
    """The window they mean. File Explorer's windows are called after their folder, and "my browser" is whichever one they use."""
    from .env import desktop
    from .everyday import BROWSERS
    from .tools.apps import EXPLORER, _folder_windows
    if EXPLORER.fullmatch(name):
        ids = {w[0] for w in _folder_windows()}
        w = next((w for w in desktop.windows() if w.hwnd in ids), None)
        if w is None:
            raise ValueError("no File Explorer window is open")
        return w
    if re.fullmatch(r"\W*(?:(?:the|that|this|my|web|internet)\s+)*browser(?:\s+window)?\W*", name, re.I):
        w = next((w for w in desktop.windows() if w.process.lower().removesuffix(".exe") in BROWSERS), None)
        if w is None:
            raise ValueError("none of their browsers is open")
        return w
    return desktop.find_window(name)


def _front() -> int:
    import ctypes
    return ctypes.windll.user32.GetForegroundWindow()


def _shut(w) -> str:
    """Closing a window the way its X does, by a message to that window alone: quick, and in a trading terminal no key or click is involved."""
    from .env import desktop
    there = {v.hwnd for v in desktop.windows()}
    desktop.window_action(w, "close")
    return _gone(w, there)


def _window(ctx, s: dict) -> str:
    from .env import desktop
    where = str(s.get("where") or "focus").lower().replace("-", "_").replace(" ", "_")
    where = {"snap_left": "left", "snap_right": "right", "maximise": "maximize", "minimise": "minimize", "full": "maximize", "front": "focus"}.get(where, where)
    name = str(s.get("name") or s.get("on") or "")
    if where == "side_by_side" or s.get("names"):
        if not s.get("names"):
            return "Error: give names = the windows, 2 to 4."
        out = desktop.arrange([str(n) for n in s["names"]])
        hidden = [str(n) for n in s["names"][:4] if desktop.find_window(str(n)).minimized]
        return f"Error: {', '.join(hidden)} is still minimised, so they aren't side by side." if hidden else out
    if where == "close" and re.search(r"\b(?:your|angelic'?s?|own)\b.*\bbrowser\b", name, re.I):        # his own window isn't in the list of apps
        from .tools import run_tool
        out = run_tool("close_app", {"name": name}, ctx)
        return f"Done: {out}" if out.startswith("Closed") else f"Error: {out}"
    w = _find(name)
    title = w.title[:60]
    if where == "close":
        there = {v.hwnd for v in desktop.windows()}
        desktop.window_action(w, where)
        return _gone(w, there)
    said = desktop.window_action(w, where)
    if where == "maximize":
        ok = _until(lambda: getattr(_listed(w.hwnd), "maximized", False), 1.5)
    elif where == "minimize":
        ok = _until(lambda: (_listed(w.hwnd) or w).minimized, 1.5)
    elif where == "restore":
        ok = _until(lambda: (v := _listed(w.hwnd)) is not None and not v.minimized and not v.maximized, 1.5)
    elif where == "focus":
        ok = _until(lambda: _in_front(w), 1.0)
    elif where in desktop.PLACES:
        ok = _until(lambda: _in_place(w, where), 1.5)
    else:
        return "Done: " + said
    how = {"maximize": "maximised", "minimize": "minimised", "restore": "back at its normal size", "focus": "in front"}.get(where, f"at the {where.replace('_', ' ')}")
    if ok:
        return f"Done: {title} is {how} now."
    return f"Error: {title} is not {how}: Windows or the app didn't do it. Don't just repeat it; look first, and tell them if it can't be done."


def _shows(title: str, name: str) -> bool:
    """Does a window's title speak of this app, file or site? ("https://www.bbc.com/news" and "BBC News - Google Chrome")"""
    from .env import desktop
    t = desktop._clean_title(title)
    key = re.sub(r"^(?:https?://)?(?:www\.)?", "", name.strip().lower())
    key = key.split("/")[0].split(".")[0] if SITE.fullmatch(name.strip()) else re.split(r"[\\/]", key)[-1]
    return len(key) >= 3 and key in t


def _opened(name: str, before: list, out: str) -> str:
    """"Opened" counts when there is something to see: a new window, another one in front, or a page or title that changed."""
    from .env import desktop
    from .everyday import BROWSERS
    was, front = {w.hwnd: w.title for w in before}, next((w.hwnd for w in before if w.foreground), 0)
    site = SITE.fullmatch(name.strip()) is not None

    def there() -> bool:
        now = desktop.windows()
        if any(w.hwnd not in was for w in now):
            return True
        head = next((w for w in now if w.foreground), None)
        if head is None:
            return False
        browser = head.process.lower().removesuffix(".exe") in BROWSERS
        if site:
            return browser and (head.hwnd != front or head.title != was.get(head.hwnd) or _shows(head.title, name))
        return head.hwnd != front or _shows(head.title, name)
    if _until(there, 6.0):
        return f"Done: {out}"
    if site and any(w.foreground and w.process.lower().removesuffix(".exe") in BROWSERS for w in desktop.windows()):
        return f"Done: {out} The browser is in front, but I couldn't see its page change: check that it is the right one."
    return f"Error: I started {name[:60]}, but no window of it has come up. It may still be loading: look again before you try once more, and don't say it is open."


def _open(ctx, name: str) -> str:
    from .env import desktop
    from .tools import run_tool
    if not name:
        return "Error: say what to open (name)."
    before = desktop.windows()
    if SITE.fullmatch(name.strip()):
        out = run_tool("open_target", {"target": name if "://" in name else f"https://{name}"}, ctx)
    else:
        out = run_tool("open_app", {"name": name}, ctx)
        if out.startswith("I couldn't find an app") and re.search(r"[\\/]|\.\w{2,5}$", name):
            out = run_tool("open_target", {"target": name}, ctx)
    if out.startswith(("Error", "Refused", "I couldn't", "The user said no", "Stopped", "Not found")):
        return out if not out.startswith("Not found") else f"Error: {out}"
    _ready()
    if "already open" in out:                   # it was there: is it really in front now?
        shown = re.search(r"in front now \((['\"])(.*)\1\)", out)
        w = next((w for w in desktop.windows() if shown and w.title == shown[2]), None)
        if w is None or _until(lambda: _in_front(w), 1.0):
            return f"Done: {out}"
        return f"Error: {name[:60]} is open, but Windows didn't let it come to the front."
    return _opened(name, before, out)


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


NOTHING = "but nothing on the screen changed"
HAND_OVER = (" Don't try it another way here. If it is about a chart (opening one, analysing, drawing), hand this over: call `angelic` with the whole task, "
             "your other half does that in MetaTrader and TradingView. Orders are the user's own: never hand over a click on buy, sell or close.")


def _refused(out: str) -> str:
    """The money guard said no in a trading terminal: who can do it then?"""
    return out + HAND_OVER if re.search(r"^(?:Error: )?(?:Refused in (?:MetaTrader|cTrader|TradingView|NinjaTrader|thinkorswim)|that's the .{3,20} trading terminal)", out) else out


def _target():
    """The window the last step worked in."""
    from .env import computer as pc
    t = pc._state.get("target")
    return _listed(t[0]) if t else None


def _checked(ctx, a: dict, closes=None) -> str:
    """A click or a key, and what came of it. closes(window) -> is this the kind that closes the window it is in?"""
    from .env import desktop
    from .tools.computer import _one
    there, before = {w.hwnd for w in desktop.windows()}, glance()
    w = _target() if closes else None
    closing = w is not None and closes(w)
    out = _one(ctx, a)
    if not out.startswith("Done"):
        return out
    if closing:
        said = _gone(w, there, 2.5)
        return f"{out[:-1]}, and {w.title[:60]} is gone." if said.startswith("Done") else said
    if a["action"] in ("click", "double_click", "right_click") and before is not None and not _until(lambda: not unchanged(before, glance()), 0.7):
        return f"{out.rstrip('.')}, {NOTHING}."
    return out


def step(ctx, s: dict) -> str:
    """One step. Returns "Done: ..." or why it wasn't done."""
    return _refused(_step(ctx, s))


def _step(ctx, s: dict) -> str:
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
            return _window(ctx, s)
        if act in ("click", "double_click", "right_click", "hover"):
            x, y, what = spot(str(s.get("on") or ""), s.get("x"), s.get("y"))
            a = {"action": act, "x": x, "y": y, "sure": True, "label": what if not s.get("on") else str(s["on"]), "seconds": s.get("seconds")}
            if act == "hover":
                return _one(ctx, a)
            # the X in the corner of the window, not a "Close" somewhere inside it
            corner = act == "click" and re.fullmatch(r"(?:the )?(?:close|x|[\u00d7\u2715\u2716])(?: (?:button|window))?", str(s.get("on") or what).strip(), re.I) is not None
            if corner and (top := _target() or _listed(_front())) is not None and 0 <= top.rect[2] - x < 80 and -8 <= y - top.rect[1] < 34:
                return _shut(top)
            return _checked(ctx, a, (lambda w: 0 <= w.rect[2] - x < 80 and -8 <= y - w.rect[1] < 60) if corner else None)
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
        if act == "key" and str(s.get("keys") or s.get("text") or "").lower().replace(" ", "") == "alt+f4":
            top = _target() or _listed(_front())
            return _shut(top) if top is not None else _checked(ctx, a, lambda w: True)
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
