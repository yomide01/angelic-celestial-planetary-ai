"""The on-screen sign that Angelic is using the computer, and Angelic's own mouse pointer.

A separate small process (so it can never freeze or crash Angelic): a full-screen, transparent, click-through,
always-on-top window that draws
  - a thin border round the screen and a small banner "Angelic Celestial Planetary AI is using your computer - press Esc to stop",
  - Angelic's own pointer (an orange arrow) that glides to where Angelic is about to act, with a ripple on clicks.
It is excluded from screenshots (SetWindowDisplayAffinity), so Angelic's eyes see the apps, not the overlay.

Commands arrive as JSON lines on stdin; when stdin closes (Angelic quit), the overlay exits.
  {"cmd": "show", "text": "..."}   border + banner on (text = what Angelic is doing)
  {"cmd": "hide"}                  all off
  {"cmd": "move", "x": .., "y": .., "ms": 400}   glide the pointer
  {"cmd": "click", "x": .., "y": ..}             ripple
  {"cmd": "text", "text": "..."}   banner text
  {"cmd": "mark", "items": [{"box": [l, t, r, b], "text": ".."}], "seconds": 14}   rings with a few words, to point things out
  {"cmd": "unmark"}                rings off
  {"cmd": "live", "text": "..."}   the LIVE sign ("" = off)
Run:  pythonw -m angelic.hud.overlay
"""
from __future__ import annotations

import ctypes
import json
import math
import queue
import sys
import threading
import time

ACCENT = "#ff8a1f"
KEY = "#010203"          # the transparent colour


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)   # same pixels as Angelic's mouse
    except Exception:
        pass
    import tkinter as tk
    u = ctypes.windll.user32
    W, H = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    root = tk.Tk()
    root.overrideredirect(True)
    root.geometry(f"{W}x{H}+0+0")
    root.attributes("-topmost", True)
    root.attributes("-transparentcolor", KEY)
    root.configure(bg=KEY)
    cv = tk.Canvas(root, width=W, height=H, bg=KEY, highlightthickness=0)
    cv.pack()
    root.update_idletasks()
    hwnd = u.GetParent(root.winfo_id()) or root.winfo_id()
    GWL_EXSTYLE = -20
    ex = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
    # layered + click-through + not in Alt-Tab + never takes focus
    u.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | 0x80000 | 0x20 | 0x80 | 0x08000000)
    try:
        u.SetWindowDisplayAffinity(hwnd, 0x11)   # WDA_EXCLUDEFROMCAPTURE: invisible to screenshots
    except Exception:
        pass

    border = [cv.create_rectangle(1, 1, W - 2, H - 2, outline=ACCENT, width=3, state="hidden")]
    banner_bg = cv.create_rectangle(0, 0, 0, 0, fill="#1d1e1e", width=0, state="hidden")
    banner = cv.create_text(W / 2, 17, text="", fill="#ffffff", font=("Segoe UI", 10), state="hidden")

    from .. import naming
    from ..config import load_config
    load_config()                                      # (the name this owner chose)

    def say(text: str):
        cv.itemconfigure(banner, text=naming.out(text))
        x0, _, x1, _ = cv.bbox(banner) or (W / 2, 0, W / 2, 0)      # as wide as its words
        cv.coords(banner_bg, x0 - 16, 3, x1 + 16, 32)
    arrow_shape = [0, 0, 0, 22, 6, 17, 10, 26, 14, 24, 10, 16, 17, 16]
    pos = [W / 2, H / 2]
    arrow = cv.create_polygon(*arrow_shape, fill=ACCENT, outline="#ffffff", width=2, state="hidden")
    tag = cv.create_text(0, 0, text=naming.NAME, fill=ACCENT, font=("Segoe UI Semibold", 8), anchor="nw",
                         state="hidden")
    ripples: list = []
    live_bg = cv.create_rectangle(0, 0, 0, 0, fill="#7a1f1f", outline="#ff6a5a", state="hidden")
    live = cv.create_text(W / 2, 13, text="", fill="#ffffff", font=("Segoe UI Semibold", 9), state="hidden")
    marks = {"rings": [], "until": 0.0, "t0": 0.0}

    def live_sign(text: str | None = None):
        if text is not None:
            cv.itemconfigure(live, text=text)
        st = "normal" if cv.itemcget(live, "text") and not shown[0] else "hidden"      # (the banner has its place while he works)
        for item in (live_bg, live):
            cv.itemconfigure(item, state=st)
        x0, _, x1, _ = cv.bbox(live) or (W / 2, 0, W / 2, 0)      # (words that are hidden have no width)
        cv.coords(live_bg, x0 - 12, 2, x1 + 12, 24)
        if st == "normal":
            root.attributes("-topmost", True)

    def unmark():
        cv.delete("mark")
        marks["rings"], marks["until"] = [], 0.0

    def mark(items, seconds):
        unmark()
        for n, it in enumerate(items[:9], 1):
            l, t, r, b = (float(v) for v in it["box"])
            ring = cv.create_rectangle(l - 6, t - 6, r + 6, b + 6, outline=ACCENT, width=4, tags="mark")
            marks["rings"].append((ring, l, t, r, b))
            words = (f"{n}. " if len(items) > 1 else "") + str(it.get("text") or "")[:160]
            if not words.strip():
                continue
            below = b + 70 < H
            x = min(max(l - 6, 8), W - 340)
            note = cv.create_text(x + 10, b + 22 if below else t - 22, text=words, fill="#ffffff", width=310, font=("Segoe UI Semibold", 11),
                                  anchor="nw" if below else "sw", tags="mark")
            x0, y0, x1, y1 = cv.bbox(note)
            bg = cv.create_rectangle(x0 - 10, y0 - 6, x1 + 10, y1 + 6, fill="#1d1e1e", outline=ACCENT, width=1, tags="mark")
            cv.tag_lower(bg, note)
        marks["t0"], marks["until"] = time.time(), time.time() + seconds
        root.attributes("-topmost", True)
        root.lift()

    anim = {"from": pos[:], "to": pos[:], "t0": 0.0, "ms": 1.0}
    cmds: "queue.Queue" = queue.Queue()

    def place(x, y):
        pos[0], pos[1] = x, y
        cv.coords(arrow, *[v + (x if i % 2 == 0 else y) for i, v in enumerate(arrow_shape)])
        cv.coords(tag, x + 16, y + 20)

    shown = [False]

    def visible(on: bool):
        shown[0] = on
        st = "normal" if on else "hidden"
        for item in (*border, banner_bg, banner, arrow, tag):
            cv.itemconfigure(item, state=st)
        if on:
            root.attributes("-topmost", True)
            root.lift()
        live_sign()

    def reader():
        for line in sys.stdin:
            try:
                cmds.put(json.loads(line))
            except ValueError:
                pass
        cmds.put({"cmd": "quit"})
    threading.Thread(target=reader, daemon=True).start()
    place(*pos)

    def tick():
        try:
            while True:
                c = cmds.get_nowait()
                k = c.get("cmd")
                if k == "quit":
                    root.destroy()
                    return
                if k == "show":
                    visible(True)
                    say(c.get("text") or cv.itemcget(banner, "text"))
                elif k == "hide":
                    visible(False)
                elif k == "mark":
                    mark(c.get("items") or [], float(c.get("seconds") or 14))
                elif k == "unmark":
                    unmark()
                elif k == "live":
                    live_sign(str(c.get("text") or ""))
                elif k == "text":
                    say(c.get("text", ""))
                elif k == "move":
                    anim.update({"from": pos[:], "to": [float(c["x"]), float(c["y"])], "t0": time.time(),
                                 "ms": max(1.0, float(c.get("ms", 350)))})
                elif k == "click":
                    x, y = float(c.get("x", pos[0])), float(c.get("y", pos[1]))
                    ripples.append([cv.create_oval(x, y, x, y, outline=ACCENT, width=3), x, y, time.time()])
        except queue.Empty:
            pass
        # glide: ease-in-out along a slight curve, like a hand moving a mouse
        t = (time.time() - anim["t0"]) * 1000 / anim["ms"]
        if t <= 1.05 and anim["t0"]:
            t = min(1.0, t)
            e = t * t * (3 - 2 * t)
            (x0, y0), (x1, y1) = anim["from"], anim["to"]
            bend = math.sin(math.pi * e) * min(60.0, math.hypot(x1 - x0, y1 - y0) * 0.12)
            nx, ny = -(y1 - y0), (x1 - x0)
            n = math.hypot(nx, ny) or 1.0
            place(x0 + (x1 - x0) * e + bend * nx / n, y0 + (y1 - y0) * e + bend * ny / n)
        for r in ripples[:]:
            age = time.time() - r[3]
            if age > 0.45:
                cv.delete(r[0])
                ripples.remove(r)
                continue
            rad = 6 + age * 60
            cv.coords(r[0], r[1] - rad, r[2] - rad, r[1] + rad, r[2] + rad)
        if marks["rings"]:
            if time.time() > marks["until"]:
                unmark()
            else:                                           # they breathe for the first seconds, so the eye finds them
                age = time.time() - marks["t0"]
                pad = 6 + (4 * abs(math.sin(age * 4)) if age < 3 else 0)
                for ring, l, t, r, b in marks["rings"]:
                    cv.coords(ring, l - pad, t - pad, r + pad, b + pad)
        cv.tag_raise(arrow)
        cv.tag_raise(tag)
        root.after(15 if shown[0] or ripples else 40 if marks["rings"] else 80, tick)    # hidden: hardly any work
    root.after(15, tick)
    root.mainloop()


if __name__ == "__main__":
    main()
