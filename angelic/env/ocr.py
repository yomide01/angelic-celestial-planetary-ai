"""Reading the words on the screen, with where they are: Windows' own offline text recognition (free, no internet,
about a quarter of a second for the whole screen). It gives Angelic something exact to point at in apps that don't
expose their controls (games, charts, Spotify, canvases), and lets it work when no AI model that can see is free."""
from __future__ import annotations

import difflib
import logging
import re
import threading
from dataclasses import dataclass

log = logging.getLogger("angelic.ocr")
_engine = None
_lock = threading.Lock()


@dataclass
class Text:
    text: str
    rect: tuple[int, int, int, int]      # real screen pixels
    words: list | None = None

    @property
    def center(self) -> tuple[int, int]:
        return (self.rect[0] + self.rect[2]) // 2, (self.rect[1] + self.rect[3]) // 2


def available() -> bool:
    try:
        return _get() is not None
    except Exception as e:
        log.info("screen reading unavailable: %s", e)
        return False


def _get():
    global _engine
    if _engine is None:
        from winrt.windows.media.ocr import OcrEngine
        _engine = OcrEngine.try_create_from_user_profile_languages()
    return _engine


def read_image(img, ox: int = 0, oy: int = 0, scale: float | None = None) -> list[Text]:
    """The lines of text in a picture whose top-left corner is at (ox, oy) on the screen."""
    from PIL import Image
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.storage.streams import DataWriter
    if scale is None:
        scale = 2.0 if img.width * img.height <= 1600 * 1000 else 1.0       # small interface text reads better enlarged
    scale = min(scale, 9000 / max(img.width, img.height))
    big = img if scale == 1 else img.resize((round(img.width * scale), round(img.height * scale)), Image.BICUBIC)
    big = big.convert("RGBA")
    writer = DataWriter()
    writer.write_bytes(big.tobytes("raw", "BGRA"))
    with _lock:
        bitmap = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8, big.width,
                                                        big.height)
        result = _get().recognize_async(bitmap).get()
    out = []
    for line in result.lines:
        words = []
        for w in line.words:
            r = w.bounding_rect
            words.append(Text(w.text, (round(ox + r.x / scale), round(oy + r.y / scale),
                                       round(ox + (r.x + r.width) / scale), round(oy + (r.y + r.height) / scale))))
        if words:
            out.extend(_split(words))
    return out


def _split(words: list[Text]) -> list[Text]:
    """One recognised line can run across separate buttons or columns: split it where the gap is wide."""
    parts, cur = [], [words[0]]
    for a, b in zip(words, words[1:], strict=False):
        height = max(8, a.rect[3] - a.rect[1])
        if b.rect[0] - a.rect[2] > height * 1.6:
            parts.append(cur)
            cur = []
        cur.append(b)
    parts.append(cur)
    return [Text(" ".join(w.text for w in p),
                 (min(w.rect[0] for w in p), min(w.rect[1] for w in p),
                  max(w.rect[2] for w in p), max(w.rect[3] for w in p)), p) for p in parts]


def grab(rect: tuple[int, int, int, int] | None = None):
    """(picture, left, top) of the screen or a part of it."""
    import mss
    from PIL import Image
    with mss.MSS() if hasattr(mss, "MSS") else mss.mss() as s:
        mon = s.monitors[1]
        if rect:
            l, t = max(mon["left"], rect[0]), max(mon["top"], rect[1])
            r, b = min(mon["left"] + mon["width"], rect[2]), min(mon["top"] + mon["height"], rect[3])
            if r - l < 8 or b - t < 8:
                l, t, r, b = mon["left"], mon["top"], mon["left"] + mon["width"], mon["top"] + mon["height"]
            mon = {"left": l, "top": t, "width": r - l, "height": b - t}
        shot = s.grab(mon)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX"), mon["left"], mon["top"]


def read_screen(rect: tuple[int, int, int, int] | None = None) -> list[Text]:
    img, l, t = grab(rect)
    return read_image(img, l, t)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9%+\-=.:/]+", " ", s.lower()).strip()


def find(name: str, texts: list[Text]) -> Text | None:
    """The text on the screen that says `name`: a whole line first, then words inside a line, then nearly (one
    misread letter in a longer word). None if it isn't there."""
    want = _norm(name)
    if not want:
        return None
    for t in texts:
        if _norm(t.text) == want:
            return t
    n = len(want.split())
    near, best = None, 0.0
    for t in texts:
        words = t.words or []
        for i in range(len(words) - n + 1):
            part = words[i:i + n]
            said = _norm(" ".join(w.text for w in part))
            box = Text(" ".join(w.text for w in part), (part[0].rect[0], min(w.rect[1] for w in part), part[-1].rect[2],
                                                        max(w.rect[3] for w in part)))
            if said == want:
                return box
            if len(want) >= 5:
                score = difflib.SequenceMatcher(None, said, want).ratio()
                if score > best:
                    near, best = box, score
    return near if best >= 0.86 else None
