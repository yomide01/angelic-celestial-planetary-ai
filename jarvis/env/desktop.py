"""The Windows desktop through UI Automation: windows, the control tree of any app, and acting on controls
by their names - with the result read back, so Junior knows an action really worked.

Why UI Automation: it is the accessibility layer screen readers use. Every standard Windows control (buttons,
text boxes, checkboxes, menus, lists, Settings toggles, dialogs) reports its name, type, value and state, and can
be operated directly (invoke, set value, toggle, select, expand) - no guessing pixel coordinates from a picture.
A real mouse click on the element's centre is the fallback when a control offers no pattern.

Element references ("refs") are numbers from the latest ui_tree snapshot of a window. A ref is stored as the
window handle plus the path of child indexes, with the control's type/name/id to re-check it, so it stays valid
across threads and is re-found if the tree shifted slightly.
"""
from __future__ import annotations

import ctypes
import logging
import os
import re
import threading
import time
from contextlib import contextmanager
from ctypes import wintypes
from dataclasses import dataclass, field

log = logging.getLogger("junior.desktop")
user32 = ctypes.windll.user32

TRADING_EXES = {"terminal64.exe": "MetaTrader 5", "terminal.exe": "MetaTrader 4", "ctrader.exe": "cTrader"}
INTERACTIVE = {"ButtonControl", "EditControl", "CheckBoxControl", "RadioButtonControl", "ComboBoxControl",
               "ListItemControl", "MenuItemControl", "TabItemControl", "HyperlinkControl", "SliderControl",
               "TreeItemControl", "SpinnerControl", "SplitButtonControl", "DataItemControl", "DocumentControl",
               "MenuBarControl", "ScrollBarControl", "HeaderItemControl", "ToolBarControl"}
CONTEXT = {"TextControl", "GroupControl", "WindowControl", "PaneControl", "ListControl", "TreeControl",
           "TabControl", "MenuControl", "TableControl", "DataGridControl", "ToolBarControl", "StatusBarControl",
           "TitleBarControl", "HeaderControl", "CustomControl", "ImageControl"}
SHORT = {k: k.replace("Control", "") for k in INTERACTIVE | CONTEXT}

_lock = threading.RLock()
_snapshots: dict[int, dict[int, "Ref"]] = {}      # hwnd -> ref number -> Ref
_next_ref = [1]


class DesktopError(Exception):
    pass


class _UiaThread:
    """All UI Automation calls run on this one long-lived thread. UIA's COM objects belong to the thread (COM
    apartment) that created them: using them from short-lived tool threads crashes Python once the first thread
    exits. Callers block until their call is done; the caller's cancel event is carried over. An app that has
    hung can block UI Automation for good: that thread is then left behind and the next call gets a new one."""
    LIMIT = 120.0

    def __init__(self):
        import queue
        self.q: "queue.Queue" = queue.Queue()
        self.thread: threading.Thread | None = None
        self.start_lock = threading.Lock()

    def _loop(self, q):
        import uiautomation as auto
        from ..core import runtime
        with auto.UIAutomationInitializerInThread(debug=False):
            while True:
                fn, args, kwargs, cancel, box, done = q.get()
                runtime.bind(cancel)
                try:
                    box["value"] = fn(*args, **kwargs)
                except BaseException as e:   # noqa: BLE001 - handed back to the caller
                    box["error"] = e
                finally:
                    runtime.bind(None)
                    done.set()

    def call(self, fn, *args, **kwargs):
        from ..core import runtime
        if threading.current_thread() is self.thread:
            return fn(*args, **kwargs)
        with self.start_lock:
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._loop, args=(self.q,), name="uia", daemon=True)
                self.thread.start()
        box: dict = {}
        done = threading.Event()
        q = self.q
        q.put((fn, args, kwargs, runtime.current(), box, done))
        end = time.time() + self.LIMIT
        while not done.wait(0.1):
            try:
                runtime.check()
            except BaseException:        # "stop": the call sees it too; only a hung one doesn't come back
                if not done.wait(3):
                    self._abandon(q)
                raise
            if time.time() > end:
                self._abandon(q)
                raise DesktopError("that app isn't responding, so its controls can't be read right now")
        if "error" in box:
            raise box["error"]
        return box.get("value")


    def _abandon(self, q):
        import queue
        with self.start_lock:
            if self.q is q:
                self.q, self.thread = queue.Queue(), None
        log.warning("UI Automation was stuck: starting a fresh thread")


_UIA = _UiaThread()


def on_uia_thread(fn):
    import functools

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        return _UIA.call(fn, *args, **kwargs)
    return wrapper


@contextmanager
def uia():
    """The uiautomation module (only valid on the UIA thread: use inside on_uia_thread functions)."""
    import uiautomation as auto
    yield auto


# ── windows ────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Win:
    hwnd: int
    title: str
    process: str
    pid: int
    rect: tuple[int, int, int, int]
    minimized: bool
    maximized: bool
    foreground: bool
    monitor: int = 1

    def brief(self) -> str:
        state = "minimised" if self.minimized else "maximised" if self.maximized else "normal"
        fg = ", in front" if self.foreground else ""
        return f"\"{self.title}\" ({self.process}, {state}{fg}, monitor {self.monitor})"


def _title(h) -> str:
    n = user32.GetWindowTextLengthW(h)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(h, buf, n + 1)
    return buf.value


def _pid(h) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
    return pid.value


def _cloaked(h) -> bool:
    val = ctypes.c_int(0)
    try:
        ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        return False
    return bool(val.value)


def _rect(h) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    user32.GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def monitors() -> list[tuple[int, int, int, int]]:
    """Monitor rectangles (left, top, right, bottom), primary first."""
    found = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                              wintypes.LPARAM)

    def cb(hmon, hdc, lprect, lparam):
        r = lprect.contents
        found.append((r.left, r.top, r.right, r.bottom))
        return 1
    user32.EnumDisplayMonitors(0, 0, proc(cb), 0)
    found.sort(key=lambda r: (r[0] != 0 or r[1] != 0, r[0], r[1]))   # primary (at 0,0) first
    return found or [(0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))]


def work_area(m: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """The part of a monitor that isn't covered by the taskbar."""
    class INFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]
    info = INFO(cbSize=ctypes.sizeof(INFO))
    r = wintypes.RECT(*m)
    user32.MonitorFromRect.restype = wintypes.HMONITOR
    if not user32.GetMonitorInfoW(wintypes.HMONITOR(user32.MonitorFromRect(ctypes.byref(r), 2)), ctypes.byref(info)):
        return m
    k = info.rcWork
    return k.left, k.top, k.right, k.bottom


def _monitor_of(rect) -> int:
    cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
    for i, m in enumerate(monitors(), 1):
        if m[0] <= cx < m[2] and m[1] <= cy < m[3]:
            return i
    return 1


def windows(include_own: bool = False) -> list[Win]:
    """Visible top-level app windows, front-most first."""
    import psutil
    me = os.getpid()
    fg = user32.GetForegroundWindow()
    out: list[Win] = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def cb(h, _):
        if not user32.IsWindowVisible(h) or _cloaked(h):
            return True
        title = _title(h)
        if not title:                                       # untitled popups (menus, tooltips) aren't windows
            return True
        ex = user32.GetWindowLongW(h, -20)
        owned = bool(user32.GetWindow(h, 4))                # GW_OWNER: dialogs (Save As, "Save changes?")
        if ex & 0x80 and not ex & 0x40000 and not owned:    # WS_EX_TOOLWINDOW (floating tool palettes)
            return True
        pid = _pid(h)
        if pid == me and not include_own:
            return True
        try:
            pname = psutil.Process(pid).name()
        except Exception:
            pname = "?"
        if title in ("Program Manager",) or pname.lower() in ("textinputhost.exe", "shellexperiencehost.exe",
                                                              "searchui.exe", "searchapp.exe", "startmenuexperiencehost.exe"):
            return True
        r = _rect(h)
        out.append(Win(int(h), title, pname, pid, r, bool(user32.IsIconic(h)), bool(user32.IsZoomed(h)),
                       int(h) == int(fg or 0), _monitor_of(r)))
        return True
    user32.EnumWindows(proc(cb), 0)
    return out


def _clean_title(s: str) -> str:
    """Strip invisible zero-width Unicode chars (Microsoft Edge injects \\u200b into 'Microsoft\\u200b Edge')."""
    return re.sub(r"[\u200b\u200c\u200d\ufeff]", "", s or "").strip().lower()


def find_window(query: str = "") -> Win:
    """A window by (part of) its title or process name; empty = the front app window (never Junior's own)."""
    wins = windows()
    if not wins:
        raise DesktopError("no app windows are open")
    q = _clean_title(query)
    if not q or q in ("foreground", "front", "current", "active"):
        return next((w for w in wins if w.foreground), wins[0])
    exact = [w for w in wins if _clean_title(w.title) == q]
    part = [w for w in wins if q in _clean_title(w.title) or q == w.process.lower() or q + ".exe" == w.process.lower()
            or q in w.process.lower()]
    found = exact or part
    if not found:
        raise DesktopError(f"no open window matches {query!r}. Open windows: " +
                           "; ".join(w.brief() for w in wins[:12]))
    return found[0]


def trading_guard(w: Win):
    app = TRADING_EXES.get(w.process.lower())
    if app:
        raise DesktopError(f"that's the {app} trading terminal: I don't operate it by clicking (real money). Use the "
                           f"market tool for charts and analysis.")


def focus(w: Win) -> bool:
    """Bring a window to the front. Never taps Alt when it's already in front (that opens the app's menu bar
    and the next keys would go to the menu)."""
    h = w.hwnd
    if user32.IsIconic(h):
        user32.ShowWindow(h, 9)                    # SW_RESTORE
    if user32.GetForegroundWindow() == h:
        return True
    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, None)
    me = ctypes.windll.kernel32.GetCurrentThreadId()
    attached = bool(fg_thread and fg_thread != me and user32.AttachThreadInput(me, fg_thread, True))
    try:
        user32.BringWindowToTop(h)
        user32.SetForegroundWindow(h)
    finally:
        if attached:
            user32.AttachThreadInput(me, fg_thread, False)
    for _ in range(10):
        if user32.GetForegroundWindow() == h:
            return True
        time.sleep(0.05)
    # last resort: an Alt tap lets a background process take the focus (sent while the OTHER window is in front)
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(h)
    for _ in range(10):
        if user32.GetForegroundWindow() == h:
            return True
        time.sleep(0.05)
    return False


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def type_text(text: str, delay: float = 0.004):
    """Type text into whatever has the keyboard focus, character by character as Unicode key events (any
    language, no special-key parsing). Newlines press Enter."""
    from ..core import runtime
    KEYUP, UNICODE = 0x0002, 0x0004
    for ch in text.replace("\r\n", "\n"):
        runtime.check()
        if ch == "\n":
            seq = [(0x0D, 0, 0), (0x0D, 0, KEYUP)]
        elif ch == "\t":
            seq = [(0x09, 0, 0), (0x09, 0, KEYUP)]
        else:
            raw = ch.encode("utf-16-le")             # an emoji is two units, sent one after the other
            units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
            seq = [(0, u, UNICODE) for u in units] + [(0, u, UNICODE | KEYUP) for u in units]
        arr = (_INPUT * len(seq))()
        for i, (vk, scan, flags) in enumerate(seq):
            arr[i].type = 1
            arr[i].ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
        user32.SendInput(len(seq), arr, ctypes.sizeof(_INPUT))
        time.sleep(delay)


PLACES = {"left": (0, 0, .5, 1), "right": (.5, 0, .5, 1), "top": (0, 0, 1, .5), "bottom": (0, .5, 1, .5), "top_left": (0, 0, .5, .5), "top_right": (.5, 0, .5, .5),
          "bottom_left": (0, .5, .5, .5), "bottom_right": (.5, .5, .5, .5), "center": (.15, .1, .7, .8), "full": (0, 0, 1, 1)}
LAYOUTS = {1: ["full"], 2: ["left", "right"], 3: ["left", "top_right", "bottom_right"], 4: ["top_left", "top_right", "bottom_left", "bottom_right"]}


def place(w: Win, where: str) -> None:
    """Put a window in a half, a quarter or the middle of its monitor (its invisible borders not counted, so there are no gaps)."""
    fx, fy, fw, fh = PLACES[where]
    mons = monitors()
    m = work_area(mons[w.monitor - 1] if 1 <= w.monitor <= len(mons) else mons[0])
    mw, mh = m[2] - m[0], m[3] - m[1]
    if user32.IsIconic(w.hwnd) or user32.IsZoomed(w.hwnd):
        user32.ShowWindow(w.hwnd, 9)
    seen, whole = wintypes.RECT(), _rect(w.hwnd)
    pad = (0, 0, 0, 0)
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(w.hwnd, 9, ctypes.byref(seen), ctypes.sizeof(seen)) == 0:       # the frame you can see
        pad = tuple(max(0, min(16, v)) for v in (seen.left - whole[0], seen.top - whole[1], whole[2] - seen.right, whole[3] - seen.bottom))
    x, y, cw, ch = m[0] + mw * fx, m[1] + mh * fy, mw * fw, mh * fh
    user32.MoveWindow(w.hwnd, round(x - pad[0]), round(y - pad[1]), round(cw + pad[0] + pad[2]), round(ch + pad[1] + pad[3]), True)


def arrange(names: list[str]) -> str:
    """Two to four windows side by side, in the order given."""
    found: list[Win] = []
    for n in names[:4]:
        q = _clean_title(n)
        rest = [w for w in windows() if w.hwnd not in [f.hwnd for f in found] and (q in _clean_title(w.title) or q in w.process.lower())]
        found.append(rest[0] if rest else find_window(n))
    for w, where in zip(found, LAYOUTS[len(found)], strict=True):
        place(w, where)
    for w in reversed(found):
        focus(w)
    return "Done: " + "; ".join(f"{w.title[:40]} {where.replace('_', ' ')}" for w, where in zip(found, LAYOUTS[len(found)], strict=True)) + "."


def window_action(w: Win, action: str, x: int | None = None, y: int | None = None, width: int | None = None,
                  height: int | None = None, monitor: int | None = None) -> str:
    h = w.hwnd
    if action == "focus":
        ok = focus(w)
        return f"{w.title} is in front." if ok else f"Windows didn't let {w.title} come to the front."
    if action in ("minimize", "minimise"):
        user32.ShowWindow(h, 6)
    elif action in ("maximize", "maximise"):
        user32.ShowWindow(h, 3)
    elif action == "restore":
        user32.ShowWindow(h, 9)
    elif action == "close":
        user32.PostMessageW(h, 0x0010, 0, 0)       # WM_CLOSE: the app may ask to save first
        time.sleep(0.8)
        still = user32.IsWindow(h) and user32.IsWindowVisible(h)
        return (f"Asked {w.title} to close; it's still open (it may be asking to save - check its dialog)."
                if still else f"Closed {w.title}.")
    elif action in PLACES:
        place(w, action)
    elif action in ("snap_left", "snap_right", "move", "move_to_monitor"):
        mons = monitors()
        n = int(monitor or w.monitor)
        m = work_area(mons[n - 1] if 1 <= n <= len(mons) else mons[0])
        user32.ShowWindow(h, 9)
        cur = _rect(h)                     # after restoring: a minimised window reports -32000, -32000
        if action == "snap_left":
            x, y, width, height = m[0], m[1], (m[2] - m[0]) // 2, m[3] - m[1]
        elif action == "snap_right":
            x, y, width, height = m[0] + (m[2] - m[0]) // 2, m[1], (m[2] - m[0]) // 2, m[3] - m[1]
        elif action == "move_to_monitor":
            cw, ch = cur[2] - cur[0], cur[3] - cur[1]
            x, y, width, height = m[0] + 40, m[1] + 40, min(cw, m[2] - m[0] - 80), min(ch, m[3] - m[1] - 80)
        else:
            x = cur[0] if x is None else x
            y = cur[1] if y is None else y
            width = cur[2] - cur[0] if width is None else width
            height = cur[3] - cur[1] if height is None else height
        user32.MoveWindow(h, int(x), int(y), int(width), int(height), True)
    else:
        raise DesktopError(f"unknown window action {action!r}")
    time.sleep(0.3)
    now = next((v for v in windows() if v.hwnd == h), None)
    return f"Done. Now: {now.brief()} at {now.rect}." if now else "Done (the window is no longer listed)."


# ── the control tree ───────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Ref:
    hwnd: int
    path: tuple[int, ...]
    ctype: str
    name: str
    aid: str
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)


@dataclass
class Node:
    ref: int
    depth: int
    ctype: str
    name: str
    aid: str
    value: str = ""
    state: list[str] = field(default_factory=list)
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)

    def line(self) -> str:
        bits = [f"[{self.ref}]", SHORT.get(self.ctype, self.ctype.replace("Control", ""))]
        if self.name:
            bits.append(f"\"{self.name[:80]}\"")
        if self.aid and not self.name:
            bits.append(f"id={self.aid[:40]}")
        if self.value:
            bits.append(f"value=\"{self.value[:80]}\"")
        if self.state:
            bits.append("(" + ", ".join(self.state) + ")")
        return "  " * self.depth + " ".join(bits)


def _state(c, auto) -> tuple[str, list[str]]:
    value, state = "", []
    try:
        if not c.IsEnabled:
            state.append("disabled")
    except Exception:
        pass
    try:
        if c.IsPassword:
            state.append("password")
    except Exception:
        pass
    try:
        vp = c.GetPattern(auto.PatternId.ValuePattern)
        if vp is not None and "password" not in state:
            value = (vp.Value or "").replace("\n", " ")
    except Exception:
        pass
    try:
        tp = c.GetPattern(auto.PatternId.TogglePattern)
        if tp is not None:
            state.append({0: "off", 1: "on", 2: "mixed"}.get(tp.ToggleState, "?"))
    except Exception:
        pass
    try:
        sp = c.GetPattern(auto.PatternId.SelectionItemPattern)
        if sp is not None and sp.IsSelected:
            state.append("selected")
    except Exception:
        pass
    try:
        ep = c.GetPattern(auto.PatternId.ExpandCollapsePattern)
        if ep is not None:
            state.append({0: "collapsed", 1: "expanded", 2: "partly expanded"}.get(ep.ExpandCollapseState, ""))
    except Exception:
        pass
    return value, [s for s in state if s]


def _rect_of(c) -> tuple[int, int, int, int]:
    try:
        r = c.BoundingRectangle
        return r.left, r.top, r.right, r.bottom
    except Exception:
        return (0, 0, 0, 0)


@on_uia_thread
def snapshot(w: Win, max_depth: int = 25, max_nodes: int = 350, query: str = "") -> list[Node]:
    """Walk the window's control tree. Interactive controls (and named context like labels and groups) become
    numbered nodes. `query` keeps only nodes whose name/id/value contain it (plus their ancestors' context)."""
    trading_guard(w)
    q = (query or "").lower().strip()
    nodes: list[Node] = []
    refs: dict[int, Ref] = {}
    deadline = time.time() + 12
    with _lock:
        known = {(r.path, r.ctype, r.name, r.aid): n for n, r in _snapshots.get(w.hwnd, {}).items()}
    with uia() as auto:
        root = auto.ControlFromHandle(w.hwnd)
        if root is None:
            raise DesktopError("that window has no accessible controls")

        def walk(c, path, depth, shown_depth):
            if len(nodes) >= max_nodes or time.time() > deadline or depth > max_depth:
                return
            try:
                kids = c.GetChildren()
            except Exception:
                return
            for i, k in enumerate(kids):
                if len(nodes) >= max_nodes or time.time() > deadline:
                    return
                try:
                    ctype = k.ControlTypeName
                    name = (k.Name or "").strip().replace("\n", " ")
                    aid = k.AutomationId or ""
                    off = k.IsOffscreen
                except Exception:
                    continue
                p = path + (i,)
                show = ctype in INTERACTIVE or (ctype in CONTEXT and name and ctype != "PaneControl" or
                                                ctype in ("WindowControl",) and name)
                if off and ctype not in ("ListItemControl", "TreeItemControl", "MenuItemControl", "TabItemControl"):
                    show = False if ctype not in INTERACTIVE else show
                if show:
                    value, state = _state(k, auto)
                    if off:
                        state.append("off-screen")
                    if q and not (q in name.lower() or q in aid.lower() or q in value.lower()):
                        pass   # not shown, but its children may match
                    else:
                        rect = _rect_of(k)
                        ident = (p, ctype, name, aid)
                        with _lock:            # a control keeps its number from one look to the next
                            n = known.get(ident)
                            if n is None:
                                n = _next_ref[0]
                                _next_ref[0] += 1
                        nodes.append(Node(n, shown_depth, ctype, name, aid, value, state, rect))
                        refs[n] = Ref(w.hwnd, p, ctype, name, aid, rect)
                walk(k, p, depth + 1, shown_depth + (1 if show and not q else 0))
        walk(root, (), 0, 0)
    with _lock:
        # earlier looks stay valid (each number is re-checked before use): looking up "Four", then "Eight" keeps both
        old = _snapshots.pop(w.hwnd, {})
        merged = {**old, **refs}
        _snapshots[w.hwnd] = dict(list(merged.items())[-1500:])
        if len(_snapshots) > 12:
            _snapshots.pop(next(iter(_snapshots)))
    return nodes


def outline(w: Win, query: str = "", max_nodes: int = 350) -> str:
    nodes = snapshot(w, query=query, max_nodes=max_nodes)
    head = f"Window {w.brief()}. Controls (use the [number] with ui_act):"
    if not nodes:
        return head + "\n(no matching controls" + (f" for {query!r}" if query else "") + ")"
    more = "\n(… more controls not shown: narrow it with find=…)" if len(nodes) >= max_nodes else ""
    return head + "\n" + "\n".join(n.line() for n in nodes) + more


def _lookup(ref: int) -> Ref:
    with _lock:
        for refs in _snapshots.values():
            if ref in refs:
                return refs[ref]
    raise DesktopError(f"there's no control [{ref}] in my latest look at the window: run ui_tree again")


def _resolve(r: Ref, auto):
    """Find the element again: follow the child path, check it's the same control; else search the window."""
    root = auto.ControlFromHandle(r.hwnd)
    if root is None:
        raise DesktopError("that window has closed")
    c = root
    try:
        for i in r.path:
            kids = c.GetChildren()
            c = kids[i]
        if c.ControlTypeName == r.ctype and (c.Name or "").strip().replace("\n", " ") == r.name and \
                (c.AutomationId or "") == r.aid:
            return c
    except Exception:
        pass
    # the tree shifted (e.g. a list re-ordered): search by type + name + id
    cond = {"searchDepth": 30}
    if r.name:
        cond["Name"] = r.name
    if r.aid:
        cond["AutomationId"] = r.aid
    found = getattr(auto, r.ctype, auto.Control)(searchFromControl=root, **cond)
    if found.Exists(1, 0.1):
        return found
    raise DesktopError(f"the control \"{r.name or r.aid}\" isn't there any more: run ui_tree again")


@dataclass
class Spot:
    """Where a named control is."""
    name: str
    ctype: str
    rect: tuple[int, int, int, int]
    enabled: bool = True

    @property
    def center(self) -> tuple[int, int]:
        return (self.rect[0] + self.rect[2]) // 2, (self.rect[1] + self.rect[3]) // 2


@on_uia_thread
def find_named(hwnd: int, name: str) -> list[Spot]:
    """Controls of a window whose name is (or contains) `name`, best match first. One native search, so it takes
    milliseconds where walking the whole tree takes seconds."""
    want = name.strip().lower()
    if not want:
        return []
    out = []
    with uia() as auto:
        client = auto.uiautomation._AutomationClient.instance().IUIAutomation
        root = client.ElementFromHandle(hwnd)
        try:                                              # 1 = ignore case, 2 = match part of the name
            cond = client.CreatePropertyConditionEx(30005, name.strip(), 3)
            found = root.FindAll(4, cond)
        except Exception:                                 # Windows without substring matching
            found = root.FindAll(4, client.CreatePropertyConditionEx(30005, name.strip(), 1))
        for i in range(min(found.Length, 60)):
            e = found.GetElement(i)
            try:
                r = e.CurrentBoundingRectangle
                rect = (r.left, r.top, r.right, r.bottom)
                if rect[2] - rect[0] < 3 or rect[3] - rect[1] < 3 or e.CurrentIsOffscreen:
                    continue
                kind = auto.ControlTypeNames.get(e.CurrentControlType, "Control")
                out.append(Spot((e.CurrentName or "").strip(), kind, rect, bool(e.CurrentIsEnabled)))
            except Exception:
                continue

    def rank(s: Spot):
        said = s.name.lower().replace("&", "")
        words = re.split(r"\W+", said)
        return (said != want, said.split("\t")[0].strip(". ") != want, want not in words and not said.startswith(want),
                s.ctype not in INTERACTIVE, not s.enabled, len(said))
    return sorted(out, key=rank)


def word_at(auto, c, x: int, y: int) -> str:
    """What is printed at this point of a document: "the word 'Total'" or "empty space, no text there"."""
    try:
        p = c.GetPattern(auto.PatternId.TextPattern)
        r = p.RangeFromPoint(x, y) if p is not None else None
        if r is None:
            return ""
        r.ExpandToEnclosingUnit(auto.TextUnit.Word, waitTime=0)
        word = (r.GetText(60) or "").strip()
        hit = any(b.left - 3 <= x <= b.right + 3 and b.top - 3 <= y <= b.bottom + 3 for b in r.GetBoundingRectangles())
        return f"the word '{word}'" if word and hit else "empty space, no text there"
    except Exception:
        return ""


@on_uia_thread
def text_spot(hwnd: int, text: str) -> tuple[int, int] | None:
    """The middle of this text where it shows in the window's document (None if it isn't there)."""
    with uia() as auto:
        for c in _text_boxes(auto, hwnd, 4):
            try:
                p = c.GetPattern(auto.PatternId.TextPattern)
                hit = p.DocumentRange.FindText(text, False, True) if p is not None else None
                boxes = hit.GetBoundingRectangles() if hit is not None else []
                if boxes:
                    b = boxes[0]
                    return (b.left + b.right) // 2, (b.top + b.bottom) // 2
            except Exception as e:
                log.debug("text spot: %s", e)
    return None


@on_uia_thread
def format_of(hwnd: int, text: str) -> dict:
    """The formatting of exactly this text: bold / italic / underline / align (None where it's mixed or unknown)."""
    with uia() as auto:
        for c in _text_boxes(auto, hwnd):
            try:
                p = c.GetPattern(auto.PatternId.TextPattern)
                hit = p.DocumentRange.FindText(text, False, True) if p is not None else None
                if hit is None:
                    continue
                w, i, u, a = (hit.GetAttributeValue(n) for n in (40007, 40014, 40030, 40009))
                return {"bold": w >= 600 if isinstance(w, int) else None,
                        "italic": i if isinstance(i, bool) else None,
                        "underline": u != 0 if isinstance(u, int) else None,
                        "align": {0: "left", 1: "center", 2: "right", 3: "justify"}.get(a) if isinstance(a, int) else None}
            except Exception as e:
                log.debug("format: %s", e)
    return {}


def _text_boxes(auto, hwnd: int, limit: int = 12) -> list:
    """The documents and text boxes of a window (one native search instead of walking every control)."""
    client = auto.uiautomation._AutomationClient.instance().IUIAutomation
    root = client.ElementFromHandle(hwnd)
    out = []
    for kind in (50030, 50004):                    # Document, Edit
        found = root.FindAll(4, client.CreatePropertyCondition(30003, kind))
        for i in range(min(found.Length, limit)):
            c = auto.Control.CreateControlFromElement(found.GetElement(i))
            if c is not None:
                out.append(c)
    return out[:limit]


@on_uia_thread
def document_state(hwnd: int, limit: int = 14) -> str:
    """The lines of the document in a window with their real formatting, and what is selected: facts instead of
    squinting at a picture ("is it bold now?"). Empty if the window has no document that tells."""
    ALIGN = {0: "left", 1: "centred", 2: "right", 3: "justified"}
    with uia() as auto:
        doc = None
        for c in _text_boxes(auto, hwnd):
            r = c.BoundingRectangle
            if r.right - r.left > 200 and r.bottom - r.top > 80:
                doc = c
                break
        if doc is None or doc.IsPassword:
            return ""
        p = doc.GetPattern(auto.PatternId.TextPattern)
        if p is None:
            return ""
        lines = []
        for rng in p.GetVisibleRanges()[:60]:
            piece = rng.Clone()
            piece.ExpandToEnclosingUnit(auto.TextUnit.Paragraph, waitTime=0)
            for _ in range(limit):
                text = (piece.GetText(200) or "").strip()
                if text:
                    marks = []
                    try:
                        w = piece.GetAttributeValue(40007)                 # font weight
                        marks.append("bold" if isinstance(w, int) and w >= 600 else
                                     "not bold" if isinstance(w, int) else "partly bold")
                        a = ALIGN.get(piece.GetAttributeValue(40009))      # horizontal alignment
                        if a:
                            marks.append(a)
                        s = piece.GetAttributeValue(40006)                 # font size
                        if isinstance(s, (int, float)):
                            marks.append(f"size {s:g}")
                    except Exception:
                        pass
                    line = f"'{text[:80]}'" + (f" [{', '.join(marks)}]" if marks else "")
                    if not lines or lines[-1] != line:
                        lines.append(line)
                if len(lines) >= limit or not piece.Move(auto.TextUnit.Paragraph, 1, waitTime=0):
                    break
            if lines:
                break
        sel = ""
        try:
            s = p.GetSelection()
            sel = (s[0].GetText(120) or "").strip() if s else ""
        except Exception:
            pass
        out = "Document: " + " / ".join(lines) if lines else "Document: (empty)"
        return out + (f"\nSelected now: '{sel}'" if sel else "")


@on_uia_thread
def select_text(hwnd: int, text: str) -> bool:
    """Select exactly this text in the window's document or text box (as if dragged over it). False if the app
    doesn't offer its text that way."""
    with uia() as auto:
        focused = auto.GetFocusedControl()
        for c in ([focused] if focused is not None else []) + _text_boxes(auto, hwnd):
            try:
                p = c.GetPattern(auto.PatternId.TextPattern)
                hit = p.DocumentRange.FindText(text, False, True) if p is not None else None
                if hit is not None:
                    c.SetFocus()
                    hit.Select(waitTime=0.05)
                    return True
            except Exception as e:
                log.debug("select: %s", e)
    return False


def describe_ref(ref: int) -> str:
    try:
        r = _lookup(int(ref))
        return f"{SHORT.get(r.ctype, r.ctype)} \"{r.name or r.aid}\""
    except Exception:
        return f"control [{ref}]"


def _read(c, auto) -> str:
    value, state = _state(c, auto)
    name = (c.Name or "").strip()
    bits = [f"\"{name[:60]}\""] if name else []
    if value:
        bits.append(f"value=\"{value[:300]}\"")
    if state:
        bits.append("(" + ", ".join(state) + ")")
    return " ".join(bits) or "(no readable state)"


@on_uia_thread
def act(ref: int, action: str, value: str = "") -> str:
    """Operate a control from the latest snapshot, then read it back. Returns what changed."""
    r = _lookup(int(ref))
    w = next((v for v in windows(include_own=True) if v.hwnd == r.hwnd), None)
    if w is None:
        raise DesktopError("that window has closed")
    trading_guard(w)
    action = (action or "click").lower()
    with uia() as auto:
        c = _resolve(r, auto)
        try:
            if c.IsPassword and action in ("set_value", "type"):
                raise DesktopError("that's a password field: I never type passwords. Please type it yourself.")
        except DesktopError:
            raise
        except Exception:
            pass
        before = _read(c, auto)
        how = ""
        if action in ("click", "invoke", "press"):
            p = c.GetPattern(auto.PatternId.InvokePattern)
            if p is not None and action != "press":
                p.Invoke()
                how = "invoked"
            else:
                tp = c.GetPattern(auto.PatternId.TogglePattern)
                sp = c.GetPattern(auto.PatternId.SelectionItemPattern)
                if tp is not None and action != "press":
                    tp.Toggle()
                    how = "toggled"
                elif sp is not None and action != "press":
                    sp.Select()
                    how = "selected"
                else:
                    focus(w)
                    c.Click(simulateMove=False, waitTime=0.2)
                    how = "clicked with the mouse"
        elif action in ("double_click",):
            focus(w)
            c.DoubleClick(simulateMove=False, waitTime=0.2)
            how = "double-clicked"
        elif action in ("right_click",):
            focus(w)
            c.RightClick(simulateMove=False, waitTime=0.2)
            how = "right-clicked"
        elif action in ("set_value", "type"):
            vp = c.GetPattern(auto.PatternId.ValuePattern)
            if action == "set_value" and vp is not None and not vp.IsReadOnly:
                vp.SetValue(value)
                how = "set the value"
            else:
                focus(w)
                try:
                    c.SetFocus()
                except Exception:
                    c.Click(simulateMove=False, waitTime=0.1)
                time.sleep(0.12)
                if action == "set_value":
                    c.SendKeys("{Ctrl}a{Del}", waitTime=0.05)
                type_text(value)
                how = "typed"
        elif action in ("toggle", "check", "uncheck", "on", "off"):
            tp = c.GetPattern(auto.PatternId.TogglePattern)
            if tp is None:
                raise DesktopError("that control can't be switched on/off")
            want = {"check": 1, "on": 1, "uncheck": 0, "off": 0}.get(action)
            for _ in range(3):
                if want is not None and tp.ToggleState == want:
                    break
                tp.Toggle()
                if want is None:
                    break
                time.sleep(0.15)
            how = "toggled"
        elif action in ("select",):
            sp = c.GetPattern(auto.PatternId.SelectionItemPattern)
            if sp is not None:
                sp.Select()
                how = "selected"
            else:
                cp = c.GetPattern(auto.PatternId.ExpandCollapsePattern)
                if cp is not None and value:            # a combo box: open it and pick the item by name
                    cp.Expand()
                    time.sleep(0.3)
                    item = auto.ListItemControl(searchFromControl=c, Name=value, searchDepth=4)
                    if not item.Exists(1.5, 0.1):
                        item = auto.ListItemControl(Name=value, searchDepth=12)
                    if not item.Exists(1.0, 0.1):
                        raise DesktopError(f"no option named {value!r} in that list")
                    ip = item.GetPattern(auto.PatternId.SelectionItemPattern)
                    if ip is not None:
                        ip.Select()
                    else:
                        item.Click(simulateMove=False)
                    try:
                        cp.Collapse()
                    except Exception:
                        pass
                    how = f"chose {value!r}"
                else:
                    raise DesktopError("that control can't be selected")
        elif action in ("expand", "collapse"):
            cp = c.GetPattern(auto.PatternId.ExpandCollapsePattern)
            if cp is None:
                raise DesktopError("that control doesn't expand")
            cp.Expand() if action == "expand" else cp.Collapse()
            how = action + "ed"
        elif action == "focus":
            c.SetFocus()
            how = "focused"
        elif action in ("scroll_into_view", "show"):
            sp = c.GetPattern(auto.PatternId.ScrollItemPattern)
            if sp is not None:
                sp.ScrollIntoView()
            how = "scrolled into view"
        elif action == "read":
            return f"{SHORT.get(r.ctype, r.ctype)} {before}"
        else:
            raise DesktopError(f"unknown action {action!r}")
        time.sleep(0.35)
        try:
            after = _read(c, auto) if c.Exists(0.3, 0.1) else "(gone: the control closed or the view changed)"
        except Exception:
            after = "(gone: the control closed or the view changed)"
    title_now = _title(r.hwnd) if user32.IsWindow(r.hwnd) else "(window closed)"
    fg = user32.GetForegroundWindow()
    front = _title(fg) if fg else ""
    changed = "changed" if after != before else "unchanged"
    return (f"{how.capitalize()} {SHORT.get(r.ctype, r.ctype)} \"{r.name or r.aid}\". Before: {before}. "
            f"After: {after} ({changed}). Window now: \"{title_now}\"; in front: \"{front}\".")


@on_uia_thread
def wait_for(w_query: str, name: str = "", timeout: float = 10.0) -> str:
    """Wait until a window (and optionally a control named `name` in it) appears."""
    from ..core import runtime
    end = time.time() + timeout
    last = ""
    while time.time() < end:
        runtime.check()
        try:
            w = find_window(w_query)
            if not name:
                return f"Found {w.brief()}."
            with uia() as auto:
                root = auto.ControlFromHandle(w.hwnd)
                c = auto.Control(searchFromControl=root, Name=name, searchDepth=30)
                if c.Exists(0.2, 0.1):
                    return f"Found \"{name}\" in {w.brief()}."
        except DesktopError as e:
            last = str(e)
        runtime.sleep(0.4)
    return f"Not found within {timeout:.0f}s. {last}".strip()


@on_uia_thread
def text_of(w: Win, limit: int = 6000) -> str:
    """All the readable text of a window (labels, values, document text)."""
    out, seen = [], set()
    with uia() as auto:
        root = auto.ControlFromHandle(w.hwnd)
        for c, _ in auto.WalkControl(root, maxDepth=25):
            try:
                t = (c.Name or "").strip()
                vp = c.GetPattern(auto.PatternId.ValuePattern) if c.ControlTypeName in ("EditControl",
                                                                                         "DocumentControl") else None
                if vp is not None and not c.IsPassword:
                    t = (t + ": " if t else "") + (vp.Value or "")
            except Exception:
                continue
            if t and t not in seen:
                seen.add(t)
                out.append(t)
            if sum(map(len, out)) > limit:
                break
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out))[:limit]
