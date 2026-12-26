"""Your words beside the orb, while you are saying them and the panel is closed.

One small see-through window (the same kind as his figure's, body.py) on a thread of its own, made the first time it's needed. Clicks go
through it, it never takes the focus, and it goes away by itself.
"""
from __future__ import annotations

import ctypes
import logging
import queue
import threading
import time
from ctypes import wintypes as wt

from . import body
from .. import naming

log = logging.getLogger("angelic.caption")


def spot(orb: tuple, size: tuple, area: tuple) -> tuple[int, int]:
    """Above the orb where there is room, otherwise below it; always inside the screen. (left, top, right, bottom)"""
    w, h = size
    x = min(max(area[0] + 4, (orb[0] + orb[2]) / 2 - w / 2), area[2] - w - 4)
    y = orb[1] - h - 4
    return int(x), int(y if y >= area[1] + 4 else min(orb[3] + 4, area[3] - h - 4))


class Caption:
    def __init__(self):
        self.notes: queue.Queue = queue.Queue()
        self.thread: threading.Thread | None = None
        self.text = ""

    def say(self, text: str, orb: tuple | None = None, seconds: float = 5.0):
        """Show these words beside the orb (its place on the screen) for so long; "" takes them away."""
        text = naming.out(" ".join(text.split()))
        if not text and not self.text:
            return
        self.text = text
        if not self.thread or not self.thread.is_alive():
            if not text:
                return
            self.thread = threading.Thread(target=self._live, name="caption", daemon=True)
            self.thread.start()
        words = text.split()
        self.notes.put((("... " if len(words) > 18 else "") + " ".join(words[-18:]), orb, seconds))

    def _live(self):
        """Ends after a minute without words (the next ones start it again)."""
        sheet = None
        try:
            u, _, k = dlls = body._dlls()
            name = f"AngelicCaption{id(self):x}{time.monotonic_ns():x}"
            proc = body.WNDPROC(lambda h, m, w, p: 3 if m == 0x21 else u.DefWindowProcW(h, m, w, p))
            if not u.RegisterClassW(ctypes.byref(body.WNDCLASS(proc=proc, inst=k.GetModuleHandleW(None), name=name))):
                raise ctypes.WinError(ctypes.get_last_error())
            sheet, msg, until, idle = body.Sheet(dlls, name, through=True), wt.MSG(), 0.0, time.monotonic() + 60
            area, dpi = wt.RECT(), max(96, getattr(u, "GetDpiForSystem", lambda: 96)())
            while time.monotonic() < idle or not self.notes.empty():
                while u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    u.TranslateMessage(ctypes.byref(msg))
                    u.DispatchMessageW(ctypes.byref(msg))
                try:
                    note = self.notes.get(timeout=0.05 if sheet.shown else 0.4)
                    while not self.notes.empty():           # only the newest words matter
                        note = self.notes.get_nowait()
                except queue.Empty:
                    if sheet.shown and time.monotonic() > until:
                        sheet.show(False)
                    continue
                text, orb, seconds = note
                if not text or not orb:
                    sheet.show(False)
                    continue
                u.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)
                picture = body.bubble(text, dpi / 96, body.dark_mode())
                sheet.put(*spot(orb, (picture.shape[1], picture.shape[0]), (area.left, area.top, area.right, area.bottom)), picture)
                sheet.show(True)
                until, idle = time.monotonic() + seconds, time.monotonic() + 60
        except Exception:
            log.exception("your words can't be shown beside the orb")
        finally:
            if sheet:
                sheet.close()
