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


def _window_on_screen(name: str) -> bytes:
    """A picture of one window at its place on an otherwise empty screen - also when other windows cover it."""
    from PIL import Image

    from ..env import computer as pc
    from ..env import desktop
    w = desktop.find_window(name)
    img = pc.picture_of(w.hwnd)
    if img is None:
        raise ValueError(f"'{w.title[:60]}' is minimised or can't be pictured from behind; bring it to the front first")
    canvas = Image.new("RGB", pc.screen_size(), (40, 40, 40))
    canvas.paste(img, desktop._rect(w.hwnd)[:2])
    buf = io.BytesIO()
    canvas.save(buf, "JPEG", quality=82)
    return buf.getvalue()


@tool("look_at_screen", "Look at the user's screen and answer a question about it (what's open, what an error says, how "
      "something looks). window = part of a window's title: looks at that window even when it's behind others, without "
      "bringing it forward. Only when what is visible IS the question: not to see which windows are open (`windows` list) and not before a job another tool does by itself. To act on what you see use `computer`, by name.",
      {"question": {"type": "string"}, "window": {"type": "string"}}, ["question"])
def look_at_screen(ctx, question: str, window: str = ""):
    data = _window_on_screen(window) if window else grab_screen()[0]
    what = f"the window '{window}' on the user's Windows screen (the rest is left blank)" if window else \
        "the user's Windows screen"
    prompt = (f"This is a picture of {what}. {question}\n"
              "Say only what you can really see; if something isn't there, say so. If you mention where something is, give x,y "
              "on a 0-1000 scale of the whole picture, x first (0,0 = top left, 1000,1000 = bottom right).")
    answer, _ = ctx.router.vision(prompt, data)
    return answer
