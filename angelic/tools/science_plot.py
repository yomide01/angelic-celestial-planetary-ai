"""Figures as PNG files, drawn with Pillow (matplotlib isn't installed and isn't needed): lines, points, bands, bars, histograms and
box plots, with round-number axes, a legend, error bars and logarithmic scales. Everything is drawn twice as large and scaled down."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, S = 1500, 940, 2                       # final size, and how much larger it is drawn
PAPER, INK, SOFT, GRID, AXIS = "#ffffff", "#191919", "#666666", "#e6e6e6", "#a8a8a8"
COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
_SUP = str.maketrans("0123456789-", "\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207b")
_FONTS: dict = {}


class PlotError(ValueError):
    pass


def font(size: int, bold: bool = False):
    key = (size, bold)
    if key not in _FONTS:
        for name in (("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf") if bold else ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf")):
            try:
                _FONTS[key] = ImageFont.truetype(name, size * S)
                break
            except OSError:
                continue
        else:
            _FONTS[key] = ImageFont.load_default(size * S)
    return _FONTS[key]


def width(text: str, f) -> float:
    return f.getlength(text)


def wrapped(text: str, f, room: float, most: int = 2) -> list[str]:
    lines, cur = [], ""
    for w in str(text).split():
        if cur and width(f"{cur} {w}", f) > room:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    lines = [*lines, cur] if cur else lines
    if len(lines) > most:
        lines = [*lines[:most - 1], " ".join(lines[most - 1:])]
    return [short(ln, f, room) for ln in lines]


def short(text: str, f, room: float) -> str:
    if width(text, f) <= room:
        return text
    while text and width(text + "\u2026", f) > room:
        text = text[:-1]
    return text.rstrip() + "\u2026"


# ── axes ──
def nice_step(span: float, about: int) -> float:
    raw = span / max(1, about)
    ten = 10.0 ** math.floor(math.log10(raw))
    return ten * next(m for m in (1, 2, 2.5, 5, 10) if m * ten >= raw * (1 - 1e-9))


class Axis:
    """One scale: where a value lies between 0 and 1, and its ticks with their labels."""

    def __init__(self, lo: float, hi: float, log: bool = False, about: int = 6, tight: bool = False, whole: bool = False):
        self.log, self.power = log, 0
        if log:
            a, b = math.log10(lo), math.log10(hi)
            if b - a < 0.05:
                a, b = a - 0.5, b + 0.5
            if not tight:
                a, b = (math.floor(a + 0.02), math.ceil(b - 0.02)) if b - a > 0.8 else (a - 0.03, b + 0.03)
            self.a, self.b = a, b
            every = max(1, math.ceil((b - a) / 9))
            tens = [k for k in range(math.ceil(a - 1e-9), math.floor(b + 1e-9) + 1) if k % every == 0]
            self.ticks = [(float(k), self._ten(k)) for k in tens]
            self.minor = [k + math.log10(m) for k in range(math.floor(a), math.ceil(b)) for m in range(2, 10) if every == 1 and a <= k + math.log10(m) <= b]
            if len(tens) < 3:
                more = [(x, m, k) for k in range(math.floor(a), math.ceil(b) + 1) for m in ((2, 5) if b - a > 0.6 else range(2, 10)) if a <= (x := k + math.log10(m)) <= b]
                self.ticks = sorted(self.ticks + [(x, f"{m * 10.0 ** k:g}") for x, m, k in more])
                self.ticks = [(x, f"{10 ** x:.6g}") for x, _ in self.ticks]
            return
        if hi - lo <= 1e-12 * max(abs(lo), abs(hi), 1e-300):
            pad = abs(lo) * 0.1 or 1.0
            lo, hi = lo - pad, hi + pad
        step = nice_step(hi - lo, about)
        if whole:
            step = max(1.0, round(step))
        if not tight:
            lo, hi = math.floor(lo / step + 1e-9) * step, math.ceil(hi / step - 1e-9) * step
        self.a, self.b, self.minor = lo, hi, []
        big = max(abs(lo), abs(hi))
        if big >= 1e6 or big < 1e-3:
            self.power = 3 * math.floor(math.log10(big) / 3)
        scale = 10.0 ** self.power
        places = max(0, -math.floor(math.log10(step / scale) + 1e-9))
        if abs(step / scale * 10 ** places - round(step / scale * 10 ** places)) > 1e-6:
            places += 1
        n0, n1 = math.ceil(lo / step - 1e-9), math.floor(hi / step + 1e-9)
        self.ticks = [(k * step, self._number(k * step / scale, places)) for k in range(n0, n1 + 1)]

    @staticmethod
    def _ten(k: int) -> str:
        return {0: "1", 1: "10", 2: "100", 3: "1000", -1: "0.1", -2: "0.01", -3: "0.001"}.get(k) or "10" + str(k).translate(_SUP)

    @staticmethod
    def _number(v: float, places: int) -> str:
        t = f"{v:,.{places}f}" if abs(v) >= 10000 else f"{v:.{places}f}"
        return ("0" if float(t.replace(",", "")) == 0 else t).replace("-", "\u2212")

    def at(self, v):
        with np.errstate(all="ignore"):
            x = np.log10(np.asarray(v, float)) if self.log else np.asarray(v, float)
        return (x - self.a) / (self.b - self.a)

    def named(self, label: str) -> str:
        return label if not self.power else f"{label}  (\u00d710{str(self.power).translate(_SUP)})".strip()


def limits(arrays, log: bool, what: str) -> tuple[float, float]:
    v = np.concatenate([np.ravel(np.asarray(a, float)) for a in arrays]) if arrays else np.array([])
    v = v[np.isfinite(v)]
    if log:
        if len(v) and not (v > 0).any():
            raise PlotError(f"a logarithmic {what} axis needs values above zero")
        v = v[v > 0]
    if not len(v):
        raise PlotError(f"there are no numbers to draw on the {what} axis")
    return float(v.min()), float(v.max())


# ── the figure ──
class Figure:
    def __init__(self, title: str = "", subtitle: str = "", names=(), kinds=(), source: str = ""):
        self.im = Image.new("RGB", (W * S, H * S), PAPER)
        self.d = ImageDraw.Draw(self.im)
        y, room = 30 * S, (W - 90) * S
        for ln in wrapped(title, font(26, True), room):
            self.d.text((45 * S, y), ln, INK, font(26, True))
            y += 35 * S
        for ln in wrapped(subtitle, font(18), room):
            self.d.text((45 * S, y + 2 * S), ln, SOFT, font(18))
            y += 26 * S
        if len(names) > 1:
            y += 12 * S
            x, f = 45 * S, font(18)
            for i, n in enumerate(names):
                n = short(n, f, 420 * S)
                need = 38 * S + width(n, f) + 28 * S
                if x + need > (W - 45) * S and x > 45 * S:
                    x, y = 45 * S, y + 28 * S
                self.key(x, y + 13 * S, kinds[i] if i < len(kinds) else "line", COLORS[i % len(COLORS)])
                self.d.text((x + 36 * S, y), n, INK, f)
                x += need
            y += 30 * S
        self.top = y + 22 * S
        self.bottom = (H - 40) * S
        if source:
            self.d.text((45 * S, (H - 34) * S), short(source, font(14), room), SOFT, font(14))
            self.bottom -= 14 * S

    def key(self, x, y, kind, color):
        d = self.d
        if kind == "points":
            d.ellipse((x + 9 * S, y - 6 * S, x + 21 * S, y + 6 * S), color)
        elif kind in ("bars", "band"):
            d.rounded_rectangle((x + 7 * S, y - 8 * S, x + 23 * S, y + 8 * S), 3 * S, _light(color) if kind == "band" else color)
        else:
            d.line((x, y, x + 28 * S, y), color, 3 * S)

    def frame(self, ax: Axis, ay: Axis, x_label: str, y_label: str, x_names: list[str] | None = None, y_names: list[str] | None = None, x_grid: bool = True):
        """Room for the labels, then the grid, the axes and their numbers. Gives the drawing area."""
        d, f = self.d, font(17)
        ticks = [(n, t) for n, t in enumerate(y_names)] if y_names else ay.ticks
        wide = min(330 * S, max((width(t, f) for _, t in ticks), default=0))
        x0 = 45 * S + wide + 14 * S + (34 * S if y_label or ay and ay.power else 0)
        x1 = (W - 50) * S
        y1 = self.bottom - 28 * S - (36 * S if x_label or ax and ax.power else 6 * S)
        two = bool(x_names) and any(width(t, f) > (x1 - x0) / len(x_names) - 10 * S for t in x_names)
        y1 -= 22 * S * two
        y0 = self.top
        self.box = (int(x0), int(y0), int(x1), int(y1))
        if ay is not None and not y_names:
            for v, t in ay.ticks:
                y = y1 - float(ay.a + 0 == v and 0 or (v - ay.a) / (ay.b - ay.a)) * (y1 - y0)
                d.line((x0, y, x1, y), GRID, S)
                d.text((x0 - 12 * S, y), t, SOFT, f, anchor="rm")
        if y_names:
            step = (y1 - y0) / len(y_names)
            for n, t in enumerate(y_names):
                d.text((x0 - 12 * S, y0 + (n + 0.5) * step), short(t, f, wide), INK, f, anchor="rm")
        if ax is not None and not x_names:
            last = -1e9
            for v, t in ax.ticks:
                x = x0 + (v - ax.a) / (ax.b - ax.a) * (x1 - x0)
                if x_grid:
                    d.line((x, y0, x, y1), GRID, S)
                d.line((x, y1, x, y1 + 6 * S), AXIS, S)
                w = width(t, f)
                if x - w / 2 > last + 10 * S:
                    d.text((min(x, W * S - w / 2 - 6 * S), y1 + 12 * S), t, SOFT, f, anchor="ma")
                    last = x + w / 2
            for m in ax.minor:
                x = x0 + (m - ax.a) / (ax.b - ax.a) * (x1 - x0)
                d.line((x, y1, x, y1 + 4 * S), AXIS, S)
        if x_names:
            step = (x1 - x0) / len(x_names)
            for n, t in enumerate(x_names):
                for k, ln in enumerate(wrapped(t, f, step - 8 * S, 2)):
                    d.text((x0 + (n + 0.5) * step, y1 + (10 + 21 * k) * S), ln, INK, f, anchor="ma")
        if ay is not None and ay.log and not y_names:
            for m in ay.minor:
                y = y1 - (m - ay.a) / (ay.b - ay.a) * (y1 - y0)
                d.line((x0 - 4 * S, y, x0, y), AXIS, S)
        f2 = font(18)
        if x_label or ax is not None and ax.power:
            d.text(((x0 + x1) / 2, self.bottom - 26 * S), short(ax.named(x_label) if ax else x_label, f2, x1 - x0), INK, f2, anchor="ma")
        if y_label or ay is not None and ay.power:
            t = short(ay.named(y_label) if ay else y_label, f2, y1 - y0 + 40 * S)
            tag = Image.new("RGB", (int(width(t, f2)) + 8 * S, 28 * S), PAPER)
            ImageDraw.Draw(tag).text((4 * S, 0), t, INK, f2)
            tag = tag.rotate(90, expand=True)
            self.im.paste(tag, (int(36 * S), int((y0 + y1) / 2 - tag.height / 2)))
        return self.box

    def axes(self, zero_x=None, zero_y=None):
        x0, y0, x1, y1 = self.box
        self.d.line((x0, y1, x1, y1), AXIS, 2 * S)
        self.d.line((x0, y0, x0, y1), AXIS, S)
        for z in (zero_y,):
            if z is not None and y0 < z < y1:
                self.d.line((x0, z, x1, z), AXIS, 2 * S)
        if zero_x is not None and x0 < zero_x < x1:
            self.d.line((zero_x, y0, zero_x, y1), AXIS, 2 * S)

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.im.resize((W, H), Image.Resampling.LANCZOS).save(str(path), dpi=(200, 200), optimize=True)


def _light(color: str, a: float = 0.22) -> str:
    c = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(255 - (255 - v) * a):02x}" for v in c)


def _thin(px: np.ndarray, py: np.ndarray, room: int) -> tuple[np.ndarray, np.ndarray]:
    """A very long line, reduced to the first, lowest, highest and last point of every pixel column (it looks the same)."""
    if len(px) < 4 * room or np.any(np.diff(px) < 0):
        return px, py
    col = np.floor(px).astype(int)
    edge = np.nonzero(np.diff(col, prepend=col[0] - 1))[0]
    keep = []
    for a, b in zip(edge, [*edge[1:], len(px)], strict=True):
        part = py[a:b]
        keep += sorted({a, a + int(np.argmin(part)), a + int(np.argmax(part)), b - 1})
    return px[keep], py[keep]


def xy(path: Path, series: list[dict], title="", subtitle="", x_label="", y_label="", log_x=False, log_y=False, marks=(), source="", x_range=None, y_range=None):
    """Lines, points and bands against numbers. series: {name, x, y, kind: line/points/band/both, err, y2 (the band's upper edge)}."""
    if not series:
        raise PlotError("nothing to draw")
    if len(series) > 8:
        raise PlotError("at most 8 series in one figure: make several figures, or keep the important ones")
    clean = []
    for s in series:
        x, y = np.asarray(s["x"], float), np.asarray(s["y"], float)
        if len(x) != len(y):
            raise PlotError(f"{s.get('name') or 'the series'}: {len(x)} x values but {len(y)} y values")
        clean.append({**s, "x": x, "y": y})
    series = clean
    pts = any(s.get("kind") in ("points", "both") for s in series)
    lo, hi = x_range or limits([s["x"] for s in series], log_x, "x")
    if x_range is None and pts and not log_x and hi > lo:
        lo, hi = lo - 0.02 * (hi - lo), hi + 0.02 * (hi - lo)
    ax = Axis(lo, hi, log_x, 8, tight=not log_x or bool(x_range))
    ys = [s["y"] for s in series] + [s["y2"] for s in series if s.get("y2") is not None]
    ys += [s["y"] + k * np.asarray(s["err"], float) for s in series if s.get("err") is not None for k in ((-1, 1) if not log_y else (1,))]
    lo, hi = y_range or limits(ys, log_y, "y")
    if y_range is None and not log_y and hi > lo:
        pad = 0.04 * (hi - lo)
        lo, hi = (0.0 if 0 <= lo < 0.25 * hi else lo - pad), hi + pad
    ay = Axis(lo, hi, log_y, 6, tight=bool(y_range))
    listed = [s for s in series if s.get("name")]
    fig = Figure(title, subtitle, [s["name"] for s in listed], [s.get("kind", "line") if s.get("kind") != "both" else "line" for s in listed], source)
    color, k = {}, 0
    for n, s in enumerate(series):                # a band wears the colour of the line it belongs to
        if s.get("of") is not None:
            color[n] = color[s["of"]]
        else:
            color[n] = COLORS[k]
            k += 1
    x0, y0, x1, y1 = fig.frame(ax, ay, x_label, y_label)
    w, h = x1 - x0, y1 - y0
    layer = fig.im.crop((x0, y0, x1, y1))
    d = ImageDraw.Draw(layer, "RGBA")

    def px(s, y):
        return ax.at(s["x"]) * w, h - ay.at(y) * h
    order = sorted(range(len(series)), key=lambda n: {"band": 0, "line": 1}.get(series[n].get("kind", "line"), 2))
    notes = []
    for n in order:
        s, c = series[n], color[n]
        kind = s.get("kind", "line")
        a, b = px(s, s["y"])
        if kind == "band":
            _, b2 = px(s, np.asarray(s["y2"], float))
            ok = np.isfinite(a) & np.isfinite(b) & np.isfinite(b2)
            poly = [*zip(a[ok], b[ok], strict=True), *zip(a[ok][::-1], b2[ok][::-1], strict=True)]
            if len(poly) > 3:
                d.polygon([(float(p), float(q)) for p, q in poly], _rgba(c, 46))
            continue
        ok = np.isfinite(a) & np.isfinite(b)
        if kind in ("line", "both"):
            cut = np.nonzero(~ok)[0]
            for part in np.split(np.arange(len(a)), cut):
                part = part[ok[part]]
                if len(part) > 1:
                    q, r = _thin(a[part], np.clip(b[part], -4 * h, 5 * h), w)
                    d.line([(float(u), float(v)) for u, v in zip(q, r, strict=True)], c, (5 if s.get("bold") else 4) * S // 2 + S, joint="curve")
        if kind in ("points", "both"):
            idx = np.nonzero(ok)[0]
            if len(idx) > 20000:
                idx = np.random.default_rng(0).choice(idx, 20000, replace=False)
                notes.append(f"{s.get('name') or 'points'}: 20000 of {int(ok.sum())} points drawn")
            if s.get("err") is not None:
                e = np.asarray(s["err"], float)
                _, up = px(s, s["y"] + e)
                _, dn = px(s, s["y"] - e)
                for i in idx:
                    if math.isfinite(e[i]) and e[i] > 0:
                        q = dn[i] if math.isfinite(dn[i]) else h
                        d.line((a[i], up[i], a[i], q), c, S)
                        for z in (up[i], q):
                            d.line((a[i] - 5 * S, z, a[i] + 5 * S, z), c, S)
            r = (6 if len(idx) <= 60 else 5 if len(idx) <= 300 else 3.5 if len(idx) <= 3000 else 2.5) * S
            fill = _rgba(c, 255 if len(idx) <= 300 else 130 if len(idx) <= 3000 else 70)
            for i in idx:
                if len(idx) <= 300:
                    d.ellipse((a[i] - r - 1.5 * S, b[i] - r - 1.5 * S, a[i] + r + 1.5 * S, b[i] + r + 1.5 * S), PAPER)
                d.ellipse((a[i] - r, b[i] - r, a[i] + r, b[i] + r), fill)
    fig.im.paste(layer, (x0, y0))
    fig.axes(zero_y=None if log_y else y1 - float(ay.at(0.0)) * h)
    f = font(16)
    placed: list[tuple] = []
    for mx, my, text in marks:
        q, r = x0 + float(ax.at(mx)) * w, y1 - float(ay.at(my)) * h
        if not (x0 <= q <= x1 and y0 - 1 <= r <= y1 + 1):
            continue
        tw = width(text, f)
        for dx, dy in ((10, -26), (10, 8), (-10, -26), (-10, 8), (10, -50), (-10, -50)):
            tx = q + dx * S if dx > 0 else q + dx * S - tw
            box = (tx, r + dy * S, tx + tw, r + (dy + 22) * S)
            if box[0] > x0 and box[2] < W * S - 6 * S and box[1] > y0 - 30 * S and box[3] < y1 and not any(box[0] < o[2] and o[0] < box[2] and box[1] < o[3] and o[1] < box[3] for o in placed):
                placed.append(box)
                fig.d.ellipse((q - 5 * S, r - 5 * S, q + 5 * S, r + 5 * S), PAPER, INK, 2 * S)
                fig.d.text((box[0], box[1]), text, INK, f)
                break
    fig.save(path)
    return notes


def _rgba(color: str, a: int) -> tuple:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5)) + (a,)


def bars(path: Path, names: list[str], series: list[dict], title="", subtitle="", x_label="", y_label="", source="", unit=""):
    """Bars from zero, side by side for several series; lying down when the names are long or many."""
    if not names or not series:
        raise PlotError("nothing to draw")
    if len(names) > 40:
        raise PlotError(f"{len(names)} bars are too many to read: keep the largest 20 or group the rest")
    if len(series) > 6:
        raise PlotError("at most 6 groups of bars")
    vals = [np.asarray(s["y"], float) for s in series]
    errs = [np.asarray(s["err"], float) if s.get("err") is not None else np.zeros(len(names)) for s in series]
    lo = min(0.0, limits([v - e for v, e in zip(vals, errs, strict=True)], False, "y")[0])
    hi = max(0.0, limits([v + e for v, e in zip(vals, errs, strict=True)], False, "y")[1])
    if lo == hi:
        hi = 1.0
    lying = len(names) > 12 or max(map(len, names)) > 16 and len(names) > 3
    axis = Axis(lo * 1.04, hi * 1.06, about=6)
    fig = Figure(title, subtitle, [s.get("name", "") for s in series], ["bars"] * len(series), source)
    if lying:
        x0, y0, x1, y1 = fig.frame(axis, None, y_label, x_label, y_names=names)
        slot, z = (y1 - y0) / len(names), x0 + float(axis.at(0)) * (x1 - x0)
    else:
        x0, y0, x1, y1 = fig.frame(None, axis, x_label, y_label, x_names=names)
        slot, z = (x1 - x0) / len(names), y1 - float(axis.at(0)) * (y1 - y0)
    thick = min(90 * S, slot * 0.72) / len(series)
    f = font(16)
    one = len(series) == 1 and len(names) <= 20
    for j, (v, e) in enumerate(zip(vals, errs, strict=True)):
        for i, q in enumerate(v):
            if not math.isfinite(q):
                continue
            p = float(axis.at(q))
            mid = (y0 if lying else x0) + (i + 0.5) * slot + (j - (len(series) - 1) / 2) * thick
            a, b = mid - thick / 2 + S, mid + thick / 2 - S
            end = x0 + p * (x1 - x0) if lying else y1 - p * (y1 - y0)
            box = (min(z, end), a, max(z, end), b) if lying else (a, min(z, end), b, max(z, end))
            up = q >= 0
            corners = (not up, up, up, not up) if lying else (up, up, not up, not up)
            if box[2] - box[0] > 1 and box[3] - box[1] > 1:
                fig.d.rounded_rectangle(box, min(4 * S, (box[2] - box[0]) / 2, (box[3] - box[1]) / 2), COLORS[j], corners=corners)
            if e[i] > 0 and math.isfinite(e[i]):
                u = [float(axis.at(q + k * e[i])) for k in (-1, 1)]
                if lying:
                    g = [x0 + t * (x1 - x0) for t in u]
                    fig.d.line((g[0], mid, g[1], mid), INK, 2 * S)
                    for t in g:
                        fig.d.line((t, mid - 5 * S, t, mid + 5 * S), INK, 2 * S)
                    end = max(g) if up else min(g)
                else:
                    g = [y1 - t * (y1 - y0) for t in u]
                    fig.d.line((mid, g[0], mid, g[1]), INK, 2 * S)
                    for t in g:
                        fig.d.line((mid - 5 * S, t, mid + 5 * S, t), INK, 2 * S)
                    end = min(g) if up else max(g)
            if one:
                t = f"{q:,.4g}" if abs(q) < 1e4 else f"{q:,.0f}" if abs(q) < 1e9 else f"{q:.4g}"
                t = t.replace("-", "\u2212") + unit
                if lying:
                    fig.d.text((end + (8 if up else -8) * S, mid), t, INK, f, anchor="lm" if up else "rm")
                elif width(t, f) < slot - 4 * S:
                    fig.d.text((mid, end + (-8 if up else 8) * S), t, INK, f, anchor="mb" if up else "mt")
    fig.axes(zero_x=z if lying else None, zero_y=None if lying else z)
    fig.save(path)
    return []


def histogram(path: Path, values, title="", subtitle="", x_label="", source="", bins: int = 0, curve=None, whole: bool = False):
    v = np.asarray(values, float)
    v = v[np.isfinite(v)]
    if len(v) < 2:
        raise PlotError("a histogram needs at least two numbers")
    if v.min() == v.max():
        raise PlotError(f"all {len(v)} values are {v.min():g}: there is nothing to spread out")
    few = np.unique(v)
    if not bins and np.all(v == np.round(v)) and len(few) <= 30 and few[-1] - few[0] <= 40:
        edges = np.arange(few[0] - 0.5, few[-1] + 1)
    else:
        n = bins or min(60, max(5, len(np.histogram_bin_edges(v, "auto")) - 1))
        step = nice_step(float(v.max() - v.min()), n)
        edges = np.arange(math.floor(v.min() / step) * step, v.max() + step * 1.001, step)
    count, edges = np.histogram(v, edges)
    ax, ay = Axis(float(edges[0]), float(edges[-1]), about=9, tight=True), Axis(0, float(count.max()) * 1.05, about=6, whole=True)
    fig = Figure(title, subtitle, source=source)
    x0, y0, x1, y1 = fig.frame(ax, ay, x_label, "Count", x_grid=False)
    for c, a, b in zip(count, edges, edges[1:], strict=False):
        if c:
            p, q = x0 + float(ax.at(a)) * (x1 - x0), x0 + float(ax.at(b)) * (x1 - x0)
            gap = S if q - p > 8 * S else 0
            top = y1 - float(ay.at(c)) * (y1 - y0)
            fig.d.rounded_rectangle((p + gap, top, q - gap, y1), min(4 * S, (q - p) / 4, (y1 - top) / 2), COLORS[0], corners=(True, True, False, False))
    if curve is not None:
        t = np.linspace(edges[0], edges[-1], 300)
        u = curve(t) * len(v) * (edges[1] - edges[0])
        fig.d.line([(x0 + float(ax.at(a)) * (x1 - x0), y1 - float(ay.at(b)) * (y1 - y0)) for a, b in zip(t, u, strict=True)], COLORS[1], 3 * S, joint="curve")
    fig.axes()
    fig.save(path)
    return []


def boxes(path: Path, groups: dict, title="", subtitle="", x_label="", y_label="", source=""):
    """Box plots: the middle half as a box, the median, whiskers to 1.5 times its height, and every value outside as a point."""
    data = {k: np.asarray(v, float)[np.isfinite(np.asarray(v, float))] for k, v in groups.items()}
    data = {k: v for k, v in data.items() if len(v)}
    if not data:
        raise PlotError("there are no numbers to draw")
    if len(data) > 16:
        raise PlotError(f"{len(data)} groups are too many for one figure")
    lo, hi = limits(list(data.values()), False, "y")
    ay = Axis(lo - 0.04 * (hi - lo), hi + 0.04 * (hi - lo))
    fig = Figure(title, subtitle or "Box: middle half of the values; line: median; whiskers: 1.5 times the box; dots: values", source=source)
    x0, y0, x1, y1 = fig.frame(None, ay, x_label, y_label, x_names=[f"{k} (n={len(v)})" for k, v in data.items()])
    slot, Y = (x1 - x0) / len(data), lambda q: y1 - float(ay.at(q)) * (y1 - y0)
    rng = np.random.default_rng(1)
    for i, v in enumerate(data.values()):
        mid, half = x0 + (i + 0.5) * slot, min(60 * S, slot * 0.3)
        q1, med, q3 = np.percentile(v, [25, 50, 75])
        inside = v[(v >= q1 - 1.5 * (q3 - q1)) & (v <= q3 + 1.5 * (q3 - q1))]
        for a, b in ((inside.min(), q1), (q3, inside.max())):
            fig.d.line((mid, Y(a), mid, Y(b)), COLORS[0], 2 * S)
        for a in (inside.min(), inside.max()):
            fig.d.line((mid - half / 2, Y(a), mid + half / 2, Y(a)), COLORS[0], 2 * S)
        fig.d.rounded_rectangle((mid - half, Y(q3), mid + half, max(Y(q1), Y(q3) + 2)), 3 * S, _light(COLORS[0], 0.25), COLORS[0], 2 * S)
        fig.d.line((mid - half, Y(med), mid + half, Y(med)), INK, 3 * S)
        for q in v if len(v) <= 80 else v[(v < inside.min()) | (v > inside.max())][:200]:
            x = mid + rng.uniform(-0.35, 0.35) * half
            fig.d.ellipse((x - 4 * S, Y(q) - 4 * S, x + 4 * S, Y(q) + 4 * S), COLORS[0], PAPER, S)
    fig.axes()
    fig.save(path)
    return []
