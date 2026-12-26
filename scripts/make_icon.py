"""Draws Angelic's icon (angelic/hud/web/angelic.ico): his orb as web/dot.js shows it, a galaxy in a dark globe with rings round it.

    .venv\\Scripts\\python.exe scripts\\make_icon.py [where.ico]

Every size is drawn for itself: the big ones have both rings, ticks and stars; from 48 px down there is one ring, and at 16 to 24 px
only what can still be told apart, in thicker lines."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
WHERE = Path(__file__).resolve().parents[1] / "angelic" / "hud" / "web" / "angelic.ico"
MAIN, SECOND, THIRD, NIGHT = (92, 214, 240), (74, 138, 235), (110, 235, 200), (8, 16, 42)
LEAN = -0.42


def _over(base: np.ndarray, colour, a: np.ndarray):
    """Light of one colour (or one for each pixel) over the picture: straight colours, alpha from 0 to 1."""
    was = base[..., 3:]
    a = a[..., None]
    out = a + was * (1 - a)
    base[..., :3] = (np.asarray(colour, np.float32) * a + base[..., :3] * was * (1 - a)) / np.maximum(out, 1e-6)
    base[..., 3:] = out


def _galaxy(u, v, small: bool):
    """How much light, and how white it is, at (u, v) in the globe (its edge is at 1)."""
    c, s = math.cos(LEAN), math.sin(LEAN)
    x, y = u * c + v * s, (-u * s + v * c) / 0.72
    r, a = np.hypot(x, y) / 0.93, np.arctan2(y, x) + 0.5
    arm = (0.5 + 0.5 * np.cos(a * 2 - (4.4 if small else 5.4) * np.log(r + 0.10))) ** (1.6 if small else 3.0)
    core, bulge = np.exp(-r * r / (0.045 if small else 0.018)), np.exp(-r * r / 0.085)
    edge = np.clip((1 - r) / 0.26, 0, 1)
    light = arm * 1.25 * np.exp(-r * 0.7) * edge + 0.12 * edge
    return np.clip(light + bulge * 0.7 + core, 0, 1), np.clip(core * 1.1 + bulge * 0.5 + arm ** 2 * 0.35 * (1 - r), 0, 1), np.clip((r - 0.15) / 0.7, 0, 1)


def draw(n: int) -> Image.Image:
    """The orb at n x n pixels."""
    k = 4 if n > 64 else 8                                                     # drawn this much bigger, then made smaller
    big, tiny, z = n >= 64, n <= 24, n * k
    r = z * (0.285 if big else 0.31 if not tiny else 0.36)
    wide = {16: 1.35, 20: 1.4, 24: 1.5, 32: 1.5, 40: 1.6, 48: 1.7}.get(n, 1.6 * (n / 64) ** 0.62) * k      # a line, in the big picture's pixels
    q = np.arange(z, dtype=np.float32) + 0.5 - z / 2
    u, v = np.meshgrid(q / r, q / r)
    far = np.hypot(u, v)
    soft = 1 / r                                                              # one of the big picture's pixels
    pic = np.zeros((z, z, 4), np.float32)
    rings = [(z * (0.49 if tiny else 0.47) / r, 0.42 if tiny else 0.27, LEAN, SECOND)] + ([(z * 0.385 / r, 0.33, 0.72, MAIN)] if big else [])

    def ring(front: bool):
        lay = Image.new("RGBA", (z, z), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        for i, (size, flat, lean, colour) in enumerate(rings):
            a = np.linspace(0, math.pi, 90) + (0 if front else math.pi)
            x, y = np.cos(a) * size * r, np.sin(a) * size * r * flat
            pts = [(z / 2 + p * math.cos(lean) - q * math.sin(lean), z / 2 + p * math.sin(lean) + q * math.cos(lean)) for p, q in zip(x, y, strict=True)]
            bright = tuple(int(c + (255 - c) * (0.30 if front else 0.0)) for c in colour)
            for line, ink in ((wide * (1.0 if i else 1.25) + k * (0.9 if n > 24 else 0.7), (*NIGHT, 150)), (wide * (0.75 if i else 1.1), (*bright, 255 if front else 190))):
                d.line(pts, fill=ink, width=round(line), joint="curve")
            if n >= 128 and i == 0:                                           # fine ticks outside the wide ring
                for t in np.linspace(0, math.pi, 25)[1:-1] + (0 if front else math.pi):
                    one, two = ((math.cos(t) * size * r * m, math.sin(t) * size * r * flat * m) for m in (0.93, 0.965))
                    d.line([(z / 2 + p * math.cos(lean) - q * math.sin(lean), z / 2 + p * math.sin(lean) + q * math.cos(lean)) for p, q in (one, two)], fill=(*bright, 200), width=round(wide * 0.6))
        return lay

    def light(x, y, size, colour):
        """A travelling light on a ring."""
        for m, c in ((size * 1.7, colour), (size, (255, 255, 255))):
            _over(pic, c, np.clip((m - np.hypot(u - x, v - y)) / soft / k + 0.5, 0, 1))

    def paste(lay):
        a = np.asarray(lay, np.float32)
        _over(pic, a[..., :3], a[..., 3] / 255)

    if n >= 32:
        _over(pic, MAIN, np.clip(1.62 - far, 0, 0.62) ** 2 * 0.75 * (far > 0.9))          # a breath of light round it
    paste(ring(False))
    inside = np.clip((1 - far) / soft + 0.5, 0, 1)
    dark = np.array([6, 12, 32], np.float32) + np.array([10, 24, 44], np.float32) * np.clip(1 - np.hypot(u + 0.25, v + 0.3), 0, 1)[..., None]
    _over(pic, dark, inside)
    a, white, out = _galaxy(u, v, n <= 32)
    colour = (np.array(MAIN, np.float32) * (1 - out[..., None]) + np.array(SECOND, np.float32) * out[..., None])
    _over(pic, colour + (255 - colour) * white[..., None], a * (far < 0.95))
    if n >= 128:
        stars = np.random.default_rng(5)
        for _ in range(60):
            t, m = stars.random() * 2 * math.pi, 0.92 * math.sqrt(stars.random())
            x, y, one = int(z / 2 + m * math.cos(t) * r), int(z / 2 + m * math.sin(t) * r), 0.6 + stars.random()
            piece = np.s_[y - 6:y + 7, x - 6:x + 7]
            _over(pic[piece], (225, 245, 255), np.clip((0.011 * one - np.hypot(u[piece] - m * math.cos(t), v[piece] - m * math.sin(t))) / soft, 0, 1) * 0.8)
    _over(pic, MAIN, np.clip((far - 0.74) / 0.26, 0, 1) ** 2 * 0.6 * inside)                # glass gathers light at its edge
    rim = wide * (0.75 if big else 0.95) / r
    _over(pic, (64, 186, 232) if tiny else [c + (255 - c) * 0.35 for c in MAIN], np.clip(np.minimum(1 - far, far - 1 + rim) / soft + 0.5, 0, 1))
    if n >= 32:                                                               # a reflection
        t = np.abs((np.arctan2(v, u) + 2.35 + math.pi) % (2 * math.pi) - math.pi)
        _over(pic, (255, 255, 255), np.clip((0.030 + 0.010 * (n < 64) - np.abs(far - 0.85)) / soft + 0.5, 0, 1) * np.clip((0.62 - t) / 0.12, 0, 1) * 0.9)
    paste(ring(True))
    size, flat, lean, _ = rings[0]
    if n >= 32:
        x, y = math.cos(0.62) * size, math.sin(0.62) * size * flat
        light(x * math.cos(lean) - y * math.sin(lean), x * math.sin(lean) + y * math.cos(lean), 1.25 * wide / r, MAIN)
    if big:
        size, flat, lean, _ = rings[1]
        x, y = math.cos(2.2) * size, math.sin(2.2) * size * flat
        light(x * math.cos(lean) - y * math.sin(lean), x * math.sin(lean) + y * math.cos(lean), 0.95 * wide / r, THIRD)

    pic[..., :3] *= pic[..., 3:]                                              # made smaller with the colours multiplied: no dark or grey seams
    small = pic.reshape(n, k, n, k, 4).mean((1, 3))
    small[..., :3] /= np.maximum(small[..., 3:], 1e-6)
    small[..., 3] *= 255
    out = Image.fromarray(np.clip(small + 0.5, 0, 255).astype(np.uint8), "RGBA")
    return out.filter(ImageFilter.UnsharpMask(0.6, 45, 0)) if n <= 48 else out


def save(where: Path = WHERE) -> Path:
    pictures = {n: draw(n) for n in SIZES}
    pictures[256].save(where, format="ICO", sizes=[(n, n) for n in SIZES], append_images=[pictures[n] for n in SIZES[:-1]])
    return where


if __name__ == "__main__":
    print(save(Path(sys.argv[1]) if len(sys.argv) > 1 else WHERE))
