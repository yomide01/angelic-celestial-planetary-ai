"""Set-of-marks screenshots: a picture of a window with a numbered box on every control UI Automation knows.

The numbers are the same refs ui_act uses, so a vision model can say "click [14]" and Junior acts on the real
control - no pixel guessing. The boxes come from UI Automation, not from the model.
"""
from __future__ import annotations

import io

from . import desktop

COLORS = [(255, 80, 80), (60, 200, 255), (255, 190, 40), (120, 230, 120), (220, 120, 255), (255, 140, 200)]


def marked_window(w: desktop.Win, max_marks: int = 80) -> tuple[bytes, str, float]:
    """Returns (JPEG bytes, legend text, scale). Only visible, interactive controls get marks."""
    import mss
    from PIL import Image, ImageDraw, ImageFont

    desktop.focus(w)
    nodes = [n for n in desktop.snapshot(w, max_nodes=400)
             if n.ctype in desktop.INTERACTIVE and "off-screen" not in n.state
             and n.rect[2] - n.rect[0] > 3 and n.rect[3] - n.rect[1] > 3][:max_marks]
    left, top, right, bottom = desktop._rect(w.hwnd)
    with mss.mss() as s:
        shot = s.grab({"left": left, "top": top, "width": max(1, right - left), "height": max(1, bottom - top)})
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arialbd.ttf", 13)
    except OSError:
        font = ImageFont.load_default()
    legend = []
    for i, n in enumerate(nodes):
        x0, y0, x1, y1 = n.rect[0] - left, n.rect[1] - top, n.rect[2] - left, n.rect[3] - top
        col = COLORS[i % len(COLORS)]
        draw.rectangle([x0, y0, x1, y1], outline=col, width=2)
        tag = str(n.ref)
        tw = draw.textlength(tag, font=font) + 6
        draw.rectangle([x0, y0, x0 + tw, y0 + 16], fill=col)
        draw.text((x0 + 3, y0 + 1), tag, fill=(0, 0, 0), font=font)
        legend.append(n.line().strip())
    scale = 1.0
    if img.width > 1600:
        scale = img.width / 1600
        img = img.resize((1600, round(img.height / scale)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue(), "\n".join(legend), scale
