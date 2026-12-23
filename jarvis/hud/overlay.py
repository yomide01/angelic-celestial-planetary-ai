"""The on-screen sign that Junior is using the computer, and Junior's own mouse pointer.

A separate small process (so it can never freeze or crash Junior): a full-screen, transparent, click-through,
always-on-top window that draws
  - a glowing border round the screen and a banner "AAT Junior is using your computer - press Esc to stop",
  - Junior's own pointer (an orange arrow) that glides to where Junior is about to act, with a ripple on clicks.
It is excluded from screenshots (SetWindowDisplayAffinity), so Junior's eyes see the apps, not the overlay.

Commands arrive as JSON lines on stdin; when stdin closes (Junior quit), the overlay exits.
  {"cmd": "show", "text": "..."}   border + banner on (text = what Junior is doing)
  {"cmd": "hide"}                  all off
  {"cmd": "move", "x": .., "y": .., "ms": 400}   glide the pointer
  {"cmd": "click", "x": .., "y": ..}             ripple
  {"cmd": "text", "text": "..."}   banner text
Run:  pythonw -m jarvis.hud.overlay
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
        ctypes.windll.shcore.SetProcessDpiAwareness(2)   # same pixels as Junior's mouse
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

    border = [cv.create_rectangle(2 + i * 3, 2 + i * 3, W - 3 - i * 3, H - 3 - i * 3,
                                  outline=c, width=3, state="hidden")
              for i, c in enumerate((ACCENT, "#ffb066", "#ffd2a3"))]
    bw = 520
    banner_bg = cv.create_rectangle(W / 2 - bw / 2, 0, W / 2 + bw / 2, 30, fill="#1d1d1f", outline=ACCENT,
                                    width=2, state="hidden")
    banner = cv.create_text(W / 2, 15, text="", fill="#ffffff", font=("Segoe UI", 10, "bold"), state="hidden")
    arrow_shape = [0, 0, 0, 22, 6, 17, 10, 26, 14, 24, 10, 16, 17, 16]
    pos = [W / 2, H / 2]
    arrow = cv.create_polygon(*arrow_shape, fill=ACCENT, outline="#ffffff", width=2, state="hidden")
    tag = cv.create_text(0, 0, text="Junior", fill=ACCENT, font=("Segoe UI", 8, "bold"), anchor="nw",
                         state="hidden")
    ripples: list = []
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
                    if c.get("text"):
                        cv.itemconfigure(banner, text=c["text"])
                elif k == "hide":
                    visible(False)
                elif k == "text":
                    cv.itemconfigure(banner, text=c.get("text", ""))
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
        cv.tag_raise(arrow)
        cv.tag_raise(tag)
        root.after(15 if shown[0] or ripples else 80, tick)    # hidden: hardly any work
    root.after(15, tick)
    root.mainloop()


if __name__ == "__main__":
    main()
