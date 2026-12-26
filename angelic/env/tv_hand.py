"""TradingView by hand, in Angelic's own browser: point at the candles, read what the chart says about them, draw.

The chart is TradingView's own embeddable one: it needs no sign-in, has the full drawing toolbar and saves nothing, so
the user's TradingView layouts and drawings are never touched. Everything is done with the browser's real mouse and
keyboard. Nothing here can trade.
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote

import numpy as np

log = logging.getLogger("angelic.tv_hand")

INTERVAL = {"M1": "1", "M5": "5", "M15": "15", "M30": "30", "H1": "60", "H4": "240", "D1": "D", "W1": "W", "MN1": "M"}
SECONDS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400, "W1": 604800, "MN1": 2592000}
SYMBOLS = {"XAUUSD": "OANDA:XAUUSD", "GOLD": "OANDA:XAUUSD", "XAGUSD": "OANDA:XAGUSD", "SILVER": "OANDA:XAGUSD",
           "NASDAQ-100": "OANDA:NAS100USD", "NASDAQ": "OANDA:NAS100USD", "NAS100": "OANDA:NAS100USD", "US100": "OANDA:NAS100USD",
           "US500": "OANDA:SPX500USD", "SPX": "OANDA:SPX500USD", "S&P500": "OANDA:SPX500USD", "DJ30": "OANDA:US30USD",
           "US30": "OANDA:US30USD", "BTCUSD": "COINBASE:BTCUSD", "BITCOIN": "COINBASE:BTCUSD", "ETHUSD": "COINBASE:ETHUSD",
           "ETHEREUM": "COINBASE:ETHUSD"}
MONEY = ("USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD")
COLOURS = {"DodgerBlue": "Blue", "Crimson": "Red", "LimeGreen": "Green", "Orange": "Orange", "Gray": "Gray, shade 4",
           "Gold": "Yellow", "DarkSlateBlue": "Deep blue"}
BAR = np.dtype([("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8"), ("tick_volume", "i8")])


class TVError(RuntimeError):
    """Something on the chart didn't go as it should."""


def symbol(name: str) -> str:
    """The name TradingView knows a market by."""
    s = (name or "").strip().upper().replace(" ", "")
    if ":" in s:
        return s
    bare = s.replace("/", "")
    if len(bare) == 6 and bare[:3] in MONEY and bare[3:] in MONEY:
        return "OANDA:" + bare
    return SYMBOLS.get(bare, bare or "OANDA:XAUUSD")


PANE = """(() => { const c = [...document.querySelectorAll('canvas')].map(e => e.getBoundingClientRect())
  .filter(r => r.width > 300 && r.height > 200)[0]; return c ? [c.x, c.y, c.width, c.height] : null })()"""
LEGEND = r"""(() => { const t = document.body.innerText.replace(/\s+/g, ' ').replace(/\u2212/g, '-');
  const m = t.match(/O ?(-?[\d,.]+) ?H ?(-?[\d,.]+) ?L ?(-?[\d,.]+) ?C ?(-?[\d,.]+)/); return m ? m.slice(1) : null })()"""
PAINTED = """(() => { if (window.__jt) return; window.__jt = []; const p = CanvasRenderingContext2D.prototype, f = p.fillText;
  p.fillText = function (s, x, y) { window.__jt.push([String(s), x, y, this.canvas.width]);
    if (window.__jt.length > 900) window.__jt.splice(0, 400); return f.apply(this, arguments); }; })()"""
CENTRE = """(() => { const e = [...document.querySelectorAll(%s)].filter(e => e.getBoundingClientRect().width > 5).pop();
  if (!e) return null; const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2] })()"""


class Chart:
    """One TradingView chart in the browser `b`."""

    def __init__(self, b, cancel=None):
        self.b, self.cancel = b, cancel
        self.symbol = self.tf = ""
        self.digits, self.step, self.last_x = 2, 0.0, 0.0
        self.bars = np.zeros(0, BAR)

    # ── the basics ──
    def _wait(self, seconds: float):
        if self.cancel is not None and self.cancel.is_set():
            raise TVError("stopped")
        time.sleep(seconds)

    def _until(self, script: str, seconds: float = 4.0):
        end = time.time() + seconds
        while not (got := self.b.js(script)) and time.time() < end:
            self._wait(0.15)
        return got

    def _press(self, css: str, seconds: float = 3.0) -> bool:
        """Click the button this selector names."""
        p = self._until(CENTRE % json.dumps(css), seconds)
        if p:
            self.b._mouse(p[0], p[1])
            self._wait(0.35)
        return bool(p)

    def _point(self, x: float, y: float):
        self.b.cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})

    def _read(self) -> tuple[float, ...] | None:
        got = self.b.js(LEGEND)
        try:
            return tuple(float(x.replace(",", "")) for x in got) if got else None
        except ValueError:
            return None

    def _painted(self) -> list:
        """The words the chart has painted on its axes since the last look: [text, x, y, canvas width], newest last."""
        return self.b.js("window.__jt ? window.__jt.splice(0) : []") or []

    def open(self, name: str, tf: str):
        self.symbol, self.tf = symbol(name), tf
        self.b.open(f"https://www.tradingview.com/widgetembed/?symbol={quote(self.symbol, safe='')}&interval={INTERVAL[tf]}"
                    "&hide_side_toolbar=0&hidesidetoolbar=0&theme=dark&style=1&timezone=Etc%2FUTC&withdateranges=1&locale=en"
                    "#%7B%22hide_side_toolbar%22%3Afalse%7D")
        got = self._until(LEGEND, 25)
        if not got:
            raise TVError(f"TradingView shows no prices for {self.symbol}")
        self.digits = max(len(x.partition(".")[2]) for x in got)
        end = time.time() + 15
        while time.time() < end:                                 # until the candles have stopped arriving
            self._wait(0.8)
            was, got = got, self.b.js(LEGEND)
            if got and got[0] == was[0]:
                break
        self.area = self.b.js(PANE)
        if not self.area:
            raise TVError("the chart didn't appear")
        self.b.js(PAINTED)
        self.bars = np.zeros(0, BAR)

    # ── reading the candles ──
    def _at(self, x: float) -> tuple[float, ...] | None:
        self._point(x, self.area[1] + self.area[3] * 0.45)
        return self._read()

    def _edge(self, near: float, span: int = 4) -> float | None:
        """Where, close to `near`, the pointer crosses from one candle to the next."""
        was = self._at(near - span)
        for k in range(-span + 1, span + 1):
            now = self._at(near + k)
            if now != was:
                return near + k - 0.5
        return None

    def _measure(self):
        """How far apart the candles are and where the last one is, from where the readings change."""
        left, _, width, _ = self.area
        right = left + width - 2
        newest = self._at(right)
        x = right
        while x > left + 40 and self._at(x - 6) == newest:       # the empty space right of the last candle
            x -= 6
        edges, was = [], self._at(x + 1)
        for px in range(int(x), int(x) - 90, -1):
            now = self._at(px)
            if now != was:
                edges.append(px + 0.5)
                was = now
        if len(edges) < 4:
            raise TVError("I can't tell the candles apart on this chart")
        gaps = np.diff(edges) * -1.0
        step = float(np.median(gaps))
        step = float(np.mean(gaps[np.abs(gaps - step) <= 1.01]))
        count = round((edges[0] - edges[-1]) / step)
        step = (edges[0] - edges[-1]) / count
        k = count * 2
        while edges[0] - k * step > left + 6:                    # a longer ruler each time
            e = self._edge(edges[0] - k * step)
            if e is not None:
                step = (edges[0] - e) / k
            k *= 2
        self.step, self.last_x = step, edges[0] + step / 2

    def zoom(self, bars: int):
        """Turn the wheel until about this many candles fit."""
        left, top, width, height = self.area
        for _ in range(9):
            try:
                self._measure()
            except TVError:                                      # still loading: look again
                self._wait(1.5)
                self._measure()
            fit = max(8.0, (self.last_x - left) / self.step)
            if 0.85 * bars <= fit <= 1.3 * bars:
                return
            turns = int(np.clip(round(np.log(fit / bars) / np.log(1.1)), -6, 6)) or (1 if fit > bars else -1)
            for _ in range(abs(turns)):
                self.b.cdp("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": left + width * 0.8, "y": top + height * 0.5,
                                                        "deltaX": 0, "deltaY": -100 if turns > 0 else 100})
                self._wait(0.12)
            self._wait(0.8)

    def candles(self, n: int = 200) -> np.ndarray:
        """Point at every candle, one after the other, and read its open, high, low and close."""
        self.zoom(n)
        want = min(int((self.last_x - self.area[0] - 2) / self.step), int(n * 1.3))
        stride = float(np.clip(self.step / 2.4, 1, 6))           # at least two looks at each candle, so none is skipped
        seen: list[list] = []                                    # [values, first x, last x]
        x, stop = self.last_x + self.step * 0.4, self.last_x - (want - 0.5) * self.step
        while x > stop:
            got = self._at(x)
            if got is None:
                raise TVError("the chart stopped showing prices")
            if seen and seen[-1][0] == got:
                seen[-1][2] = x
            else:
                seen.append([got, x, x])
                if len(seen) % 25 == 0:
                    self._wait(0)
            x -= stride
        seen = seen[:-1]                                         # (the last one may be half off the chart)
        rows, places = [], []
        for got, a, b in seen:
            same = max(1, round((a - b + stride) / self.step))   # quiet candles that are exactly alike
            for k in range(same):
                rows.append(got)
                places.append(a + stride / 2 - (a - b + stride) * (k + 0.5) / same)
        slope, start = np.polyfit(np.arange(len(places)), places, 1)
        self.step, self.last_x = -float(slope), float(start)
        rows.reverse()
        out = np.zeros(len(rows), BAR)
        for j, k in enumerate(("open", "high", "low", "close")):
            out[k] = [r[j] for r in rows]
        bad = (out["high"] < np.maximum(out["open"], out["close"]) - 1e-9) | (out["low"] > np.minimum(out["open"], out["close"]) + 1e-9)
        if bad.any():
            raise TVError(f"{int(bad.sum())} candles didn't read properly")
        out["time"] = self._times(len(out))
        self.bars = out
        return out

    def settle(self, bars: int):
        """Back to a comfortable zoom for drawing, with any candle that opened in the meantime counted in."""
        self.zoom(bars)
        n, size = len(self.bars), SECONDS[self.tf]
        now = self._label(n - 1, n)
        if now and self.tf not in ("D1", "W1", "MN1") and now > self.bars["time"][-1]:
            more = min(int((now - self.bars["time"][-1]) // size), 50)
            extra = np.zeros(more, BAR)
            extra["time"] = self.bars["time"][-1] + np.arange(1, more + 1) * size
            for k in ("open", "high", "low", "close"):
                extra[k] = self.bars["close"][-1]
            self.bars = np.concatenate([self.bars, extra])

    def live(self) -> float | None:
        """The price now."""
        got = self._at(self.last_x)
        return got[3] if got else None

    def _label(self, i: int, n: int) -> int | None:
        """The date under candle i, read off the time axis."""
        x, m, was = self.last_x - (n - 1 - i) * self.step, None, None
        self._at(x + self.step * 0.2)
        self._painted()
        self._at(x)
        for _ in range(12):                                      # the label follows a moment after the pointer
            self._wait(0.05)
            found = [q for w in self._painted() if (q := re.fullmatch(
                r"(?:[A-Z][a-z]{2} )?(\d{1,2}) ([A-Z][a-z]{2}) '(\d{2})(?:\s+(\d{1,2}):(\d{2}))?", w[0].strip()))]
            if found:
                m = found[-1]
            if m and not found or m and was == m[0]:
                break
            was = m[0] if m else None
        if not m:
            return None
        try:
            d = datetime.strptime(f"{m[1]} {m[2]} {m[3]}", "%d %b %y").replace(tzinfo=timezone.utc)
        except ValueError:
            return None
        if self.tf not in ("D1", "W1", "MN1"):
            if not m[4]:
                return None
            d = d.replace(hour=int(m[4]) % 24, minute=int(m[5]) % 60)
        return int(d.timestamp())

    def _times(self, n: int) -> np.ndarray:
        """When each candle opened: some dates read off the axis, the ones between filled in where nothing was closed."""
        size, t = SECONDS[self.tf], np.zeros(n, "i8")
        known: dict[int, int] = {}

        def date(i: int) -> int | None:
            if i not in known:
                got = self._label(i, n) or self._label(i, n)
                if got is None:
                    return None
                known[i] = got
            return known[i]

        now = int(time.time()) // size * size
        t[n - 1] = date(n - 1) or now
        t[0] = date(0) or t[n - 1] - (n - 1) * size
        if self.tf in ("D1", "W1", "MN1"):
            t[:] = np.linspace(t[0], t[n - 1], n)
            return t
        todo = [(0, n - 1)]
        while todo:
            a, b = todo.pop()
            if b - a < 2:
                continue
            mid = (a + b) // 2
            if t[b] - t[a] == (b - a) * size:
                t[a:b + 1] = t[a] + np.arange(b - a + 1) * size
                continue
            got = date(mid)
            if got is None or not t[a] < got < t[b]:             # unreadable: assume the closed hours came first
                got = int(t[b] - (b - mid) * size)
            t[mid] = got
            todo += [(a, mid), (mid, b)]
        return t

    # ── drawing ──
    def x_of(self, t: int) -> float:
        """Where on the page the candle of this moment is."""
        i = int(np.clip(np.searchsorted(self.bars["time"], t, side="right") - 1, 0, len(self.bars) - 1))
        return self.last_x - (len(self.bars) - 1 - i) * self.step

    def axis(self) -> tuple[float, float]:
        """The prices at the top and the bottom edge of the chart, worked out from the marks on its price axis."""
        left, top, width, height = self.area
        marks: dict[float, float] = {}
        self._painted()
        for k in range(40):                                      # the marks are painted again with every price change
            self._point(left + width * 0.5, top + height * (0.4 + 0.01 * (k % 9)))
            self._wait(0.1)
            new = {float(w[0].replace(",", "")): w[2] for w in self._painted()
                   if w[1] > 0 and w[3] < 250 and re.fullmatch(r"-?[\d,]+(\.\d+)?", w[0].strip())}
            marks = new if len(new) >= 3 else marks
            if len(marks) >= 3:
                per, zero = np.polyfit(list(marks.values()), list(marks), 1)
                if max(abs(zero + per * y - p) for p, y in marks.items()) < 2.5 * abs(per):
                    return float(zero), float(zero + per * height)
                marks = {}
        raise TVError("I can't read the price axis")

    def _clear(self):
        """No box, menu or half-finished drawing stays open."""
        for _ in range(3):
            self.b.key("Escape")
            self._wait(0.12)

    def _fields(self) -> list[dict]:
        return self.b.js("""(() => [...document.querySelectorAll('input[type=text], textarea')].map(e => ({e, r: e.getBoundingClientRect()}))
            .filter(o => o.r.width > 5).map(o => ({id: o.e.getAttribute('data-property-id') || o.e.name || o.e.id, value: o.e.value,
            x: o.r.x + o.r.width / 2, y: o.r.y + o.r.height / 2})))()""") or []

    def _type(self, field: dict, value: str):
        self.b._mouse(field["x"], field["y"], 3)
        self.b.key("ctrl+a")
        self.b.cdp("Input.insertText", {"text": value})
        self.b.key("Tab")
        self._wait(0.15)

    def _colour(self, colour: str):
        name = COLOURS.get(colour)
        for button in ("line-tool-color", "text-color") if name else ():
            if self._press(f"[data-name={button}]", 1.5) and not self._press(f"button[aria-label='{name}'], button[title='{name}']", 1.5):
                log.info("no colour %s", name)                   # (the next button closes the palette; Escape would let go of the line)

    def _finish(self, text: str, prices: list[float]):
        """The new drawing's settings: its label and exact prices, read back before OK."""
        if not self._press("[data-name=settings]"):
            raise TVError("the drawing didn't appear")
        if not self._until(CENTRE % json.dumps("[role=tab]"), 3):
            raise TVError("the settings box didn't open")
        if text and self._press("[role=tab]#text", 1):
            area = [f for f in self._fields() if f["id"] == "text-input"]
            if area:
                self.b._mouse(area[0]["x"], area[0]["y"])
                self.b.key("ctrl+a")
                self.b.cdp("Input.insertText", {"text": text})
                self._wait(0.15)
        if not self._press("[role=tab]#coordinates", 2):
            raise TVError("the settings box has no coordinates")
        want = [f"{p:.{self.digits}f}" for p in prices]
        for i, w in enumerate(want):
            boxes = [f for f in self._fields() if f["id"] == "y-input"]
            if len(boxes) <= i:
                raise TVError("a price field is missing")
            self._type(boxes[i], w)
        self._confirm([f["value"] for f in self._fields() if f["id"] == "y-input"], prices)

    def _confirm(self, got: list[str], prices: list[float]):
        half = 0.51 * 10 ** -self.digits
        try:
            ok = len(got) == len(prices) and all(abs(float(g.replace(",", "")) - p) <= half for g, p in zip(got, prices, strict=True))
        except ValueError:
            ok = False
        if not ok:
            self._clear()
            raise TVError(f"the box says {got}, not {prices}")
        if not self._press("button[name=submit], [data-name=submit-button]", 2):
            raise TVError("no OK button")

    def _tool(self, group: str, name: str):
        """Pick a tool from the toolbar's menu, by its name."""
        p = self._until(CENTRE % json.dumps(f"[data-name={group}]"), 3)
        if not p:
            raise TVError("the drawing toolbar isn't there")
        self.b._mouse(p[0] + 20, p[1])                           # the small arrow opens the list
        row = self._until("""(() => { const e = [...document.querySelectorAll('span, div')].filter(e => e.children.length === 0
            && e.textContent.trim() === %s && e.getBoundingClientRect().width > 5).pop(); if (!e) return null;
            const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2] })()""" % json.dumps(name), 3)
        if not row:
            raise TVError(f"{name} isn't in the toolbar")
        self.b._mouse(row[0], row[1])
        self._wait(0.35)

    def _free(self, k: int) -> float:
        """A height on the chart to put a new drawing at before its real price is typed in."""
        return self.area[1] + self.area[3] * (0.2 + 0.055 * (k % 11))

    def draw(self, d: dict, k: int = 0):
        """One drawing, with its exact prices typed in: line, trend, box or position."""
        self._clear()
        left, _, width, _ = self.area
        y, mid = self._free(k), left + width * 0.5
        if d["kind"] == "line":
            self.b.move(x=mid, y=y)
            self.b.key("alt+h")
            self._wait(0.5)
            self._colour(d.get("colour", ""))
            self._finish(d.get("text", ""), [d["p1"]])
        elif d["kind"] in ("trend", "box"):
            x1 = self.x_of(d["t1"]) if d.get("t1") else self.last_x - 30 * self.step
            x2 = self.x_of(d["t2"]) if d.get("t2") else min(self.last_x + 6 * self.step, left + width - 6)
            x1 = max(left + 4, x1)
            if d["kind"] == "trend":
                self._tool("linetool-group-trend-line", "Trendline")
            else:
                self.b.key("alt+shift+r")
                self._wait(0.35)
            self.b._mouse(x1, y)
            self._wait(0.35)
            self.b._mouse(x2, y + 40)
            self._wait(0.5)
            if d["kind"] == "trend":
                self._colour(d.get("colour", ""))
            self._finish(d.get("text", ""), [d["p1"], d["p2"]])
        elif d["kind"] == "position":
            self._tool("linetool-group-prediction-and-measurement", "Long position" if d["side"] == "buy" else "Short position")
            self.b._mouse(min(self.last_x + 2 * self.step, left + width - 130), y)
            self._wait(0.6)
            if not self._press("[data-name=settings]"):
                raise TVError("the position drawing didn't appear")
            self._press("[role=tab]#inputs", 3)
            goal = {"EntryPrice": d["entry"], "ProfitLevelPrice": d["target"], "StopLevelPrice": d["stop"]}
            say = lambda: {e: f for f in self._fields() for e in goal if str(f["id"]).endswith(e)}
            for _ in range(3):                                   # the box refuses an entry outside the old stop and target
                for end in ("StopLevelPrice", "ProfitLevelPrice", "EntryPrice"):
                    self.b.js(f"document.querySelector('[data-property-id$={end}]')?.scrollIntoView({{block: 'center'}})")
                    self._wait(0.12)
                    if end not in (now := say()):
                        raise TVError(f"no {end} field")
                    self._type(now[end], f"{goal[end]:.{self.digits}f}")
                if all(abs(float(say()[e]["value"].replace(",", "")) - p) < 10 ** -self.digits for e, p in goal.items()):
                    break
            now = say()
            self._confirm([now[e]["value"] for e in goal], list(goal.values()))
        else:
            raise TVError(f"I can't draw a {d['kind']}")
        self._clear()

    def fit(self, low: float, high: float):
        """Drag the price axis until these prices are all in view."""
        left, top, width, height = self.area
        for _ in range(7):
            a, b = self.axis()
            room = (a - b) * 0.04
            if a - room >= high and b + room <= low:
                return
            if (a - b) * 0.9 < high - low:                      # squeeze
                self.b.drag(x=left + width + 30, y=top + height * 0.4, dy=110)
            else:                                               # shift
                move = ((high + low) / 2 - (a + b) / 2) / ((a - b) / height)
                self.b.drag(x=left + width * 0.3, y=top + height * 0.5, dy=float(np.clip(move, -height * 0.4, height * 0.4)))
            self._wait(0.3)
        log.info("the axis shows %s to %s, wanted %s to %s", b, a, low, high)

    def picture(self) -> bytes:
        self._clear()
        self._point(self.area[0] + 3, self.area[1] + self.area[3] - 3)
        self._wait(0.2)
        return self.b.screenshot(quality=85)


class Prices:
    """What was read off the charts, handed out the way the analyst asks for it."""

    def __init__(self, chart: Chart, name: str):
        self.name, self.chart, self.read = name, chart, {}
        for tf in SECONDS:
            setattr(self, "TIMEFRAME_" + tf, tf)

    def add(self, tf: str, bars: np.ndarray):
        self.read[tf] = bars

    def symbol_info(self, s):
        from types import SimpleNamespace
        return SimpleNamespace(digits=self.chart.digits, path="") if s == self.name else None

    def symbol_info_tick(self, s):
        from types import SimpleNamespace
        if s != self.name or not self.read:
            return None
        last = min(self.read, key=lambda n: SECONDS[n])
        price = float(self.read[last]["close"][-1])
        return SimpleNamespace(bid=price, ask=price, time=int(time.time()))

    def copy_rates_from_pos(self, s, tf, start, count):
        if s != self.name:
            return None
        if tf == "W1" and "W1" not in self.read and "D1" in self.read:
            d = self.read["D1"]
            week = (d["time"] // 86400 + 3) // 7                 # weeks start on Monday
            out = np.zeros(len(np.unique(week)), BAR)
            for i, w in enumerate(np.unique(week)):
                g = d[week == w]
                out[i] = (g["time"][0], g["open"][0], g["high"].max(), g["low"].min(), g["close"][-1], 0)
            return out[-count:]
        got = self.read.get(tf)
        return None if got is None else got[-count:]
