"""Seeing the user's screen (acting on it is the job of `computer` and `ui_act`)."""
from __future__ import annotations

import io

from ..config import DATA
from . import tool


def grab_screen() -> tuple[bytes, tuple[int, int], float]:
    import mss
    from PIL import Image
    with mss.mss() as s:
        shot = s.grab(s.monitors[1])
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    scale = 1.0
    if img.width > 1920:
        scale = img.width / 1920
        img = img.resize((1920, round(img.height / scale)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=82)
    data = buf.getvalue()
    (DATA / "captures").mkdir(parents=True, exist_ok=True)
    (DATA / "captures" / "screen_latest.jpg").write_bytes(data)
    return data, img.size, scale


@tool("look_at_screen", "Take a screenshot of the user's screen and answer a question about it (what's open, "
      "what an error says, where a button is). Gives x,y coordinates when asked where things are.",
      {"question": {"type": "string"}}, ["question"])
def look_at_screen(ctx, question: str):
    data, (w, h), scale = grab_screen()
    prompt = (f"This is a screenshot of the user's Windows screen, {w}x{h} pixels. {question}\n"
              f"If anything needs clicking, give the x,y pixel coordinates of the centre of each relevant element "
              f"in this image.")
    answer, _ = ctx.router.vision(prompt, data)
    if scale != 1.0:
        answer += f"\n(Coordinates are in screenshot pixels; multiply by {scale:.3f} for real screen pixels.)"
    return answer
