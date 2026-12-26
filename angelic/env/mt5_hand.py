"""Working MetaTrader 5 by hand, the way a trader does: open a chart, type the symbol and timeframe on it, set its price
range, pick a drawing tool, draw, and put exact numbers in the drawing's own Properties box. Only MT5's normal menus,
toolbars and dialogs, with Angelic's visible pointer and keyboard: nothing is installed in MT5.

Angelic works on a chart it opened itself, so the user's charts (and any Expert Advisor running on them) are left alone.
Every click goes through trade_guard first; nothing here can place, change or close a trade.
"""
from __future__ import annotations

import ctypes
import io
import logging
import math
import re
import time
from ctypes import wintypes

from ..core import runtime
from . import computer as pc
from . import desktop, ocr, trade_guard

log = logging.getLogger("angelic.mt5")
user32 = ctypes.windll.user32
_own: dict[int, str] = {}            # chart windows Angelic opened -> "plain", or "SYMBOL" when its analysis is on it
TITLE = re.compile(r"^([^,\[\]]+),(M\d+|H\d+|D1|W1|MN1?|Daily|Weekly|Monthly)$")
NAMES = {"Daily": "D1", "Weekly": "W1", "Monthly": "MN1", "MN": "MN1"}      # how MT5 writes them in a chart's title
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
SECONDS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400, "W1": 604800,
           "MN1": 2592000}


class HandError(RuntimeError):
    pass


def _text_of(h) -> str:
    """A control's text, also in another program (GetWindowText can't read those)."""
    b = ctypes.create_unicode_buffer(512)
    user32.SendMessageTimeoutW(wintypes.HWND(h), 0x000D, ctypes.c_size_t(512), b, 2, 1500, None)
    return b.value


def _children(h) -> list[int]:
    out = []
    cb = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(lambda c, _: out.append(int(c)) or True)
    user32.EnumChildWindows(wintypes.HWND(h), cb, 0)
    return out


# ── the terminal and its charts ────────────────────────────────────────────────────────────────────────────
def terminal():
    w = next((x for x in desktop.windows() if x.process.lower() == "terminal64.exe"
              and trade_guard._class(x.hwnd) != "#32770"), None)          # its main window, not a box it has open
    if w is None:
        raise HandError("MetaTrader 5 isn't open")
    return w


def charts() -> dict[int, tuple[str, str]]:
    """Open chart windows: handle -> (symbol, timeframe)."""
    out = {}
    for h in _children(terminal().hwnd):
        m = TITLE.match(trade_guard._title(h))
        if m and user32.IsWindowVisible(h) and trade_guard._class(h).startswith("Afx:"):
            out[h] = (m.group(1), NAMES.get(m.group(2), m.group(2)))
    return out


def active() -> int:
    """The chart in front inside MT5 (0 = none)."""
    c = charts()
    if not c:
        return 0
    mdi = user32.GetParent(wintypes.HWND(next(iter(c))))
    return int(user32.SendMessageW(wintypes.HWND(mdi), 0x0229, 0, 0) or 0)      # WM_MDIGETACTIVE


def on_screen() -> tuple[str, str]:
    return charts().get(active(), ("", ""))


def _key(combo: str) -> None:
    """A key for MT5 only: if another app is in front (the user switched), it waits for MT5 instead of pressing it there."""
    runtime.check()
    pc.require_focus()
    refusal = trade_guard.check_keys(keys=combo)
    if refusal:
        raise HandError(refusal)
    pc.key(combo)


def _type(text: str, pace: float = 0.04) -> None:
    """Typing for MT5 only, a word at a time so it stops the moment another app comes to the front."""
    refusal = trade_guard.check_keys(text=text)
    if refusal:
        raise HandError(refusal)
    for part in re.findall(r"\S+\s*|\s+", text):
        runtime.check()
        pc.require_focus()
        pc.type_human(part, pace=pace)


def ready() -> None:
    """MT5 in front, no menu or box left open."""
    pc.set_target(terminal().title or "Headway")
    pc.bring_target()
    for _ in range(3):
        fg = user32.GetForegroundWindow()
        if not pc._menu_marks() and trade_guard._class(fg) != "#32770":
            return
        _key("esc")
        time.sleep(0.2)


def _click(x: int, y: int, action: str = "click", **kw) -> None:
    runtime.check()
    for attempt in range(4):
        pc.require_point(x, y)
        refusal = trade_guard.check_point(action, x, y)
        if not refusal:
            break
        top = user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(int(x), int(y))), 2)
        kind = trade_guard._class(top)
        log.info("at (%d, %d) on a %s: %s", x, y, kind, refusal[:90])
        if attempt == 3 or trade_guard._title(top) or kind == "#32770":
            raise HandError(refusal)
        if kind == "ComboLBox":                  # a list that dropped open over the field: Esc closes just that
            _key("esc")
        time.sleep(0.5)                          # a passing tip or list: never clicked, only waited out
    pc.click(x, y, **kw)


def _mid(r) -> tuple[int, int]:
    return (r[0] + r[2]) // 2, (r[1] + r[3]) // 2


_seen: dict = {}


def _toolbar() -> list:
    """MT5's menu bar and drawing tools. Finding them takes seconds, so they're remembered until the window moves."""
    w = terminal()
    where = (w.hwnd, trade_guard._rect(w.hwnd))
    if _seen.get("where") != where or time.time() - _seen["at"] > 900:
        _seen.update(where=where, at=time.time(), marks=pc._trading_marks(w))
    return _seen["marks"]


def menu(*names: str) -> None:
    """Choose File > New Chart and the like. A menu sometimes closes itself again as it opens, so it gets a second go."""
    try:
        _menu(names)
    except HandError as e:
        log.info("%s; once more", e)
        ready()
        time.sleep(0.5)
        _seen.clear()                            # the toolbar's place is looked up afresh
        _menu(names)


def _menu(names: tuple[str, ...]) -> None:
    for i, n in enumerate(names):
        end = time.time() + 2.5
        while True:
            m = pc.pick(_toolbar() if i == 0 else pc._menu_marks(), n)
            if m is not None or time.time() > end:
                break
            time.sleep(0.15)
        if m is None or "disabled" in m.state:
            for _ in range(i + 1):
                _key("esc")
            raise HandError(f"MT5's menu has no '{' > '.join(names[:i + 1])}' to choose now")
        _click(*_mid(m.rect), keep=True)
        time.sleep(0.35)


def _new_chart() -> int:
    before = set(charts())
    menu("File", "New Chart")
    first = next((m for m in pc._menu_marks() if re.fullmatch(r"[A-Z]{6}[\w.#]*", m.name.strip())), None)
    if first is None:
        _key("esc")
        raise HandError("MT5's New Chart menu lists no symbol")
    _click(*_mid(first.rect))
    end = time.time() + 8
    while time.time() < end:
        new = set(charts()) - before
        if new:
            h = new.pop()
            _own[h] = "plain"
            _remember()                          # at once: a chart of mine must never look like the user's later
            return h
        time.sleep(0.2)
    raise HandError("MT5 didn't open a new chart")


def mine() -> dict[int, str]:
    """Angelic's charts that are still open (remembered on disk too, in case Angelic was restarted)."""
    import json

    from ..config import DATA
    f, pid = DATA / "mt5_charts.json", terminal().pid
    if not _own:
        try:
            was = json.loads(f.read_text(encoding="utf-8"))
            if was.get("mt5") == pid:            # the same run of MT5: its windows are the same ones
                _own.update({int(h): k for h, k in was["charts"].items()})
        except (OSError, ValueError, KeyError):
            pass
    alive = charts()
    for h in [h for h in _own if h not in alive]:
        del _own[h]
    return _own


def _remember() -> None:
    import json

    from ..config import DATA
    (DATA / "mt5_charts.json").write_text(json.dumps({"mt5": terminal().pid, "charts": _own}), encoding="utf-8")


def show(h: int) -> None:
    if active() != h:
        user32.SendMessageW(user32.GetParent(wintypes.HWND(h)), 0x0222, ctypes.c_size_t(h), 0)      # as clicking its tab
        time.sleep(0.3)


def open_chart(symbol: str, tf: str, analysis: bool = False) -> int:
    """This symbol and timeframe on a chart of Angelic's own. For an analysis: a clean chart, replacing its earlier one of the
    same symbol; analyses of other symbols stay open (the newest four)."""
    ready()
    own = mine()
    if analysis:
        old = [h for h, k in own.items() if k == symbol]
        rest = [h for h, k in own.items() if k not in ("plain", symbol)]
        close(old + rest[:-3])
        h = _new_chart()
        own[h] = symbol
    else:
        h = next((x for x, k in own.items() if charts().get(x) == (symbol, tf)), 0) or \
            next((x for x, k in own.items() if k == "plain"), 0)
        if h:
            show(h)
        else:
            h = _new_chart()
    if charts().get(h) != (symbol, tf):
        go_to(symbol, tf)
    _remember()
    return h


def go_to(symbol: str, tf: str) -> None:
    """Type SYMBOL,TIMEFRAME on the chart in front, as traders do."""
    h = active()
    pc.require_focus()
    _key("enter")
    time.sleep(0.35)
    _type(f"{symbol},{tf}")
    _key("enter")
    end = time.time() + 10
    while time.time() < end:
        if charts().get(h) == (symbol, tf):
            time.sleep(0.8)                      # the candles come in
            return
        time.sleep(0.2)
    _key("esc")
    raise HandError(f"MT5's chart didn't change to {symbol} {tf} (it shows {' '.join(charts().get(h, ('?',)))})")


def close(which: list[int]) -> int:
    """Close these charts of Angelic's (its drawings go with them). Never one of the user's."""
    n = 0
    for h in which:
        if h in _own and h in charts():
            user32.PostMessageW(wintypes.HWND(h), 0x0010, 0, 0)
            n += 1
            time.sleep(0.4)
        _own.pop(h, None)
    _remember()
    return n


# ── MT5's dialogs ──────────────────────────────────────────────────────────────────────────────────────────
class Dialog:
    """An MT5 box with tabs (chart or drawing properties): fields are found by MT5's own control numbers, and acted on
    with the pointer and keyboard."""

    def __init__(self, wait: float = 4.0):
        end = time.time() + wait
        pid = terminal().pid
        while time.time() < end:
            h = user32.GetForegroundWindow()
            if trade_guard._class(h) == "#32770" and pc._pid_of(h) == pid:
                self.h = h
                self.title = trade_guard._title(h)
                if trade_guard.DENY_DIALOG.search(self.title):
                    raise HandError(f"MT5 opened '{self.title}', which I don't touch")
                while time.time() < end and not any(        # its fields come a moment after the box itself
                        trade_guard._class(c) == "Edit" and user32.IsWindowVisible(wintypes.HWND(c)) for c in _children(h)):
                    time.sleep(0.05)
                time.sleep(0.1)
                return
            time.sleep(0.1)
        raise HandError("MT5 didn't open the box I asked for")

    def control(self, cid: int, inside: int = 0) -> int:
        for c in _children(self.h):
            if user32.GetDlgCtrlID(wintypes.HWND(c)) == cid and user32.IsWindowVisible(wintypes.HWND(c)):
                if not inside or user32.GetDlgCtrlID(user32.GetParent(wintypes.HWND(c))) == inside:
                    return c
        return 0

    def tab(self, has: int) -> None:
        """Go through the tabs until the one with this control shows."""
        for i in range(12):
            end = time.time() + (0.3 if i < 6 else 0.8)          # a busy laptop shows the next tab late
            while time.time() < end:
                if self.control(has):
                    return
                time.sleep(0.04)
            _key("ctrl+tab")
        raise HandError(f"'{self.title}' doesn't have the setting I need")

    def tick(self, cid: int, on: bool) -> None:
        c = self.control(cid)
        if not c:
            raise HandError(f"'{self.title}' has no such box ({cid})")
        for _ in range(2):
            if bool(user32.SendMessageW(wintypes.HWND(c), 0x00F0, 0, 0) & 1) == on:      # BM_GETCHECK (reading only)
                return
            r = trade_guard._rect(c)
            _click(r[0] + 7, (r[1] + r[3]) // 2)
            time.sleep(0.15)

    def write(self, cid: int, text: str, inside: int = 0) -> None:
        """Replace what's in a field, and make sure it took."""
        c = self.control(cid, inside)
        if not c:
            raise HandError(f"'{self.title}' has no such field ({cid})")
        r = trade_guard._rect(c)
        for i in range(3):
            if _text_of(c) == text:
                return
            if i or not self._focused(c):
                _click(r[0] + 12, (r[1] + r[3]) // 2)
            _key("end")
            _key("shift+home")
            _type(text, pace=0.02)
            time.sleep(0.05)
        if _text_of(c) != text:
            raise HandError(f"'{self.title}': the field shows '{_text_of(c)}' instead of '{text}'")

    def next_to(self, cid: int, inside: int = 0) -> None:
        """Move on to a field with Tab (faster than the mouse); `write` clicks into it if that didn't get there."""
        for _ in range(4):
            c = self.control(cid, inside)
            if not c or self._focused(c):
                return
            _key("tab")

    def _focused(self, c: int) -> bool:
        class Info(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("flags", wintypes.DWORD), ("active", wintypes.HWND),
                        ("focus", wintypes.HWND), ("capture", wintypes.HWND), ("menu", wintypes.HWND),
                        ("move", wintypes.HWND), ("caret", wintypes.HWND), ("rect", wintypes.RECT)]
        i = Info(size=ctypes.sizeof(Info))
        user32.GetGUIThreadInfo(user32.GetWindowThreadProcessId(wintypes.HWND(self.h), None), ctypes.byref(i))
        return i.focus == c

    def ok(self) -> None:
        _key("enter")
        end = time.time() + 3
        while time.time() < end:
            if user32.GetForegroundWindow() != self.h:
                return
            time.sleep(0.1)
        said = trade_guard._title(user32.GetForegroundWindow())
        _key("esc")
        raise HandError(f"MT5 didn't accept the values ({said})")


def set_view(high: float, low: float, digits: int) -> None:
    """The chart's own settings (F8): this exact price range, space on the right, labels on, no grid."""
    pc.require_focus()
    _key("f8")
    d = Dialog()
    d.tab(10171)
    d.tick(10157, True)          # chart shift
    d.tick(10158, True)          # auto scroll
    d.tick(10171, True)          # scale fix
    for cid, v in ((10172, high), (10173, low)):
        d.write(cid, f"{v:.{digits}f}")
    d.tab(10165)
    d.tick(10165, True)          # object descriptions
    d.tick(10163, False)         # grid
    d.tick(10164, False)         # tick volumes
    d.ok()
    time.sleep(0.5)


# ── where prices and times are on the chart ────────────────────────────────────────────────────────────────
class Frame:
    """The chart's drawing area with its scales. `times`: the bar times (server time, seconds), oldest first."""

    def __init__(self, high: float, low: float, tf: str, times: list[int]):
        import numpy as np
        h = active()
        view = next((c for c in _children(h) if trade_guard._class(c).startswith("AfxFrameOrView")), h)
        self.view, self.tf, self.times = trade_guard._rect(view), tf, times
        self.high, self.low = high, low
        for attempt in range(6):                 # MT5 may still be drawing the chart, or a box is just closing over it
            img, ox, oy = ocr.grab(self.view)
            a = np.asarray(img.convert("L")).astype(int)
            bright = a > 200
            cols = [x for x in range(a.shape[1] // 2, a.shape[1]) if bright[10:-60, x].mean() > 0.95]
            rows = [y for y in range(a.shape[0] // 2, a.shape[0]) if bright[y, 10:-90].mean() > 0.95]
            if cols and rows:
                break
            time.sleep(0.5)
        else:
            raise HandError("I can't make out the chart's scales (is something covering it?)")
        self.right, self.bottom = ox + cols[-1], oy + rows[-1]
        self.left, self.top = ox + 3, oy + 3
        self._times_axis(img.crop((0, rows[-1] + 1, cols[-1] + 60, a.shape[0])), ox, oy + rows[-1] + 1)

    def _times_axis(self, strip, ox: int, oy: int) -> None:
        """MT5 prints each date starting exactly at its candle: match the ones that can be read to the candles."""
        import datetime as dt
        index = {t: i for i, t in enumerate(self.times)}
        daily = SECONDS[self.tf] >= 86400
        spots = []
        year = dt.datetime.fromtimestamp(self.times[-1], dt.UTC).year
        for line in ocr.read_image(strip, ox, oy, scale=3.0):
            ws = line.words or []
            for i in range(len(ws) - 2):
                d, mon, last = ws[i].text, ws[i + 1].text[:3].title(), ws[i + 2].text
                if not d.isdigit() or mon not in MONTHS:
                    continue
                try:
                    if daily or re.fullmatch(r"20\d\d", last):
                        when = dt.datetime(int(last), MONTHS.index(mon) + 1, int(d), tzinfo=dt.UTC)
                    else:
                        m = re.fullmatch(r"(\d\d):(\d\d)", last)
                        if not m:
                            continue
                        when = dt.datetime(year, MONTHS.index(mon) + 1, int(d), int(m[1]), int(m[2]), tzinfo=dt.UTC)
                        if when.timestamp() > self.times[-1] + 86400:
                            when = when.replace(year=year - 1)
                except ValueError:
                    continue
                k = index.get(int(when.timestamp()))
                if k is not None:
                    spots.append((ws[i].rect[0], k))
        best = None
        for step in (1, 2, 4, 8, 16, 32, 64):                 # MT5's candle widths
            for x0, k0 in spots:
                hits = [(x, k) for x, k in spots if abs(x0 + (k - k0) * step - x) <= 2.5]
                if best is None or len(hits) > best[0]:
                    best = (len(hits), step, sum(x - k * step for x, k in hits) / len(hits))
        if best is None or best[0] < 3:
            raise HandError("I can't read the chart's time scale")
        self.step, self.off = best[1], best[2]

    def y(self, price: float) -> int:
        y = self.top + (self.high - price) / (self.high - self.low) * (self.bottom - self.top)
        return round(min(self.bottom - 3, max(self.top + 3, y)))

    def x(self, t: float) -> int:
        """Where a time is; times after the last candle count on in candles."""
        import bisect
        if t > self.times[-1]:
            k = len(self.times) - 1 + (t - self.times[-1]) / SECONDS[self.tf]
        else:
            k = max(0, bisect.bisect_right(self.times, int(t)) - 1)
        return round(self.off + k * self.step)

    def first_visible(self) -> int:
        k = max(0, math.ceil((self.left + 4 - self.off) / self.step))
        return self.times[min(k, len(self.times) - 1)]

    def spare_bars(self) -> int:
        """Empty candle places between the last candle and the price scale."""
        return max(0, int((self.right - 6 - self.x(self.times[-1])) / self.step))


# ── drawing ────────────────────────────────────────────────────────────────────────────────────────────────
TOOLS = {"line": "Horizontal Line", "trend": "Trend Line", "box": "Shapes menu"}


def _tool(kind: str) -> None:
    """Pick the drawing tool: its button on the Line Studies toolbar, or the Insert menu when that isn't showing."""
    b = next((m for m in _toolbar() if m.name.startswith(f"Line Studies: drawing tool: {TOOLS[kind]}")), None)
    if b is not None and kind != "box":
        _click(*_mid(b.rect))
        time.sleep(0.15)
    elif kind == "box":
        menu("Insert", "Objects", "Shapes", "Rectangle")
    else:
        menu("Insert", "Objects", "Horizontal Line" if kind == "line" else "Trendline")


def _drag(x1, y1, x2, y2) -> None:
    runtime.check()
    for x, y in ((x1, y1), (x2, y2)):
        pc.require_point(x, y)
        refusal = trade_guard.check_point("drag", x, y)
        if refusal:
            raise HandError(refusal)
    pc.drag(x1, y1, x2, y2)


def _properties(points: list[tuple[int, int]], what: str) -> Dialog:
    """Right-click the new drawing > Properties. It has to be selected first (a dragged one is; else a double-click does it)."""
    first = what == "Horizontal Line"
    for x, y in points:
        for select in ((True,) if first else (False, True)):
            if select:
                _click(x, y, "double_click", count=2)
                time.sleep(0.2)
            _click(x, y, "right_click", button="right")
            time.sleep(0.35)
            m = next((m for m in pc._menu_marks() if m.name.startswith("Properties of") and what in m.name
                      and "Angelic" not in m.name), None)
            if m is not None:
                _seen["last"] = (x, y)
                _click(*_mid(m.rect))
                return Dialog()
            _key("esc")
            time.sleep(0.15)
    raise HandError(f"I couldn't get hold of the {what} I just drew")


def draw(frame: Frame, d: dict, digits: int) -> str:
    """One drawing: {"kind": line|box|trend, "name", "text", "colour", "p1", "p2", "t1", "t2"}. Drawn with the mouse, then
    named, coloured and set to the exact prices in its Properties box."""
    kind = d["kind"]
    p1, p2 = float(d["p1"]), float(d["p2"] if d.get("p2") is not None else d["p1"])
    now, bar, spare = frame.times[-1], SECONDS[frame.tf], frame.spare_bars()
    _tool(kind)
    if kind == "line":                           # in the empty space right of the candles: MT5's magnet pulls to candles
        x = frame.x(now + bar * max(2, spare // 2))
        _click(x, frame.y(p1))
        what, points = "Horizontal Line", [(x, frame.y(p1)), (x, frame.y(p1) + 1), (x - frame.step * 2, frame.y(p1))]
    else:
        t1, t2 = d.get("t1") or frame.first_visible(), d.get("t2") or now + bar * 2
        if d.get("right"):
            t1, t2 = now + bar * 3, now + bar * max(5, spare - 1)
        x1, x2 = max(frame.left + 6, frame.x(t1)), min(frame.right - 6, frame.x(t2))
        y1, y2 = frame.y(p1), frame.y(p2)
        _drag(x1, y1, x2, y2)
        what = "Rectangle" if kind == "box" else "Trend"
        at = (0.5, 0.3, 0.7, 0.4)
        points = [(x2, round(y1 + (y2 - y1) * k)) if kind == "box" else
                  (round(x1 + (x2 - x1) * k), round(y1 + (y2 - y1) * k)) for k in at]
    time.sleep(0.3)
    for attempt in range(3):
        try:
            _fill_in(_properties(points, what), d, kind, p1, p2, digits)
            return d["name"]
        except HandError as e:
            log.info("%s, try %d: %s", d["name"], attempt + 1, e)
            ready()                              # closes a box that stayed open
            if attempt == 2:
                _remove(points, what)
                raise
    return ""


def _fill_in(box: Dialog, d: dict, kind: str, p1: float, p2: float, digits: int) -> None:
    if d.get("text"):
        box.next_to(10216)
        box.write(10216, d["text"][:60])
    box.next_to(100, inside=10217)
    box.write(100, d.get("colour", "DodgerBlue"), inside=10217)
    if kind == "box":
        box.tick(10275, True)                    # behind the candles
    box.write(10022, d["name"])                  # its name last: until then it's recognisable as unfinished
    box.tab(10280)
    values = {10280: p1}
    if kind != "line":                           # which end comes first depends on how it was dragged: keep MT5's order
        a = _number(_text_of(box.control(10280)))
        values = {10280: p1, 10282: p2} if abs(a - p1) <= abs(a - p2) else {10280: p2, 10282: p1}
    for cid, v in values.items():
        box.next_to(cid)
        box.write(cid, f"{v:.{digits}f}")
    if kind == "box":
        box.tick(10285, bool(d.get("fill")))
    box.ok()
    time.sleep(0.2)


def _remove(points: list[tuple[int, int]], what: str) -> None:
    """Take an unfinished drawing off the chart again (only one that has no name of Angelic's yet)."""
    try:
        for x, y in points:
            _click(x, y, "right_click", button="right")
            time.sleep(0.35)
            marks = pc._menu_marks()
            if any(m.name.startswith("Properties of") and what in m.name and "Angelic" not in m.name for m in marks):
                m = next((m for m in marks if m.name.strip() == "Delete"), None)
                if m is not None:
                    _click(*_mid(m.rect))
                    return
            _key("esc")
    except HandError as e:
        log.info("an unfinished drawing stayed on the chart: %s", e)


def _number(s: str) -> float:
    try:
        return float(s.replace(" ", "").replace(",", "."))
    except ValueError:
        return float("nan")


def unselect(frame: Frame) -> None:
    """Leave no handles showing: a drawing's own right-click menu has "Unselect All"."""
    if "last" not in _seen:
        return
    _click(*_seen.pop("last"), "right_click", button="right")
    time.sleep(0.3)
    m = next((m for m in pc._menu_marks() if m.name.startswith("Unselect All")), None)
    if m is not None and "disabled" not in m.state:
        _click(*_mid(m.rect))
    else:
        _key("esc")
    time.sleep(0.2)


def picture() -> bytes:
    """The chart as it looks now (JPEG)."""
    pc.require_focus()
    h = active()
    view = next((c for c in _children(h) if trade_guard._class(c).startswith("AfxFrameOrView")), h)
    img, _, _ = ocr.grab(trade_guard._rect(view))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def zoom_to(step: int, now: int) -> None:
    """Zoom with + and - until the candles are `step` pixels apart (MT5 has 1, 2, 4, 8, 16, 32)."""
    n = round(math.log2(step / max(1, now)))
    for _ in range(abs(n)):
        _key("add" if n > 0 else "subtract")
        time.sleep(0.2)
    time.sleep(0.4)
