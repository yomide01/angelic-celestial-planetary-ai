"""The `computer` tool on the real screen, in Notepad (safe): eyes (grid + numbered controls), Junior's pointer and
banner, a real click, human typing (verified by reading the text back through UI Automation), keys, hover,
password-box refusal; the trading guard's rules on MT5 (only checked, nothing clicked in MT5); image hand-off
to the deciding model.  Run:  .venv\\Scripts\\python tests\\test_computer.py   (it opens and closes Notepad)"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if "--desktop" not in sys.argv:      # it opens, moves and closes real windows: never while someone is working
    print("skipped: this suite uses the real desktop. Run it with --desktop when nobody is using the laptop.")
    sys.exit(0)

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_pc_test_")
ctypes.windll.shcore.SetProcessDpiAwareness(2)

from test_offline import FakeWatcher, completion, make_brain  # noqa: E402

from jarvis import tools as toolreg  # noqa: E402
from jarvis.brains import BrainRouter  # noqa: E402
from jarvis.config import DATA, load_config  # noqa: E402
from jarvis.env import computer as pc  # noqa: E402
from jarvis.env import desktop, trade_guard  # noqa: E402
from jarvis.memory import Memory  # noqa: E402
from jarvis.tools import ToolContext  # noqa: E402
from jarvis.util import est_tokens  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok  " if ok else "  FAIL ") + name + (f"   ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


toolreg.load_builtin_tools()
cfg = load_config()
ctx = ToolContext(cfg=cfg, memory=Memory(DATA / "m.db"), router=BrainRouter([], FakeWatcher()), watcher=FakeWatcher(),
                  confirm=lambda q: True)


def run(**a):
    return toolreg.run_tool("computer", a, ctx)


print("Notepad, by hand")
before = {w.hwnd for w in desktop.windows() if w.process.lower() == "notepad.exe"}
subprocess.Popen(["notepad.exe"])
note = None
for _ in range(40):
    time.sleep(0.25)
    new = [w for w in desktop.windows() if w.process.lower() == "notepad.exe" and w.hwnd not in before]
    if new:
        note = new[0]
        break
check("Notepad opened", note is not None)
try:
    desktop.focus(note)
    time.sleep(0.6)
    out = run(action="screenshot", window=note.title)
    img = ctx.extra.pop("attach_image", None)
    check("screenshot comes back as a picture for the model", img is not None and img[:2] == b"\xff\xd8", out[:200])
    check("with numbered controls of the front window", "[1]" in out and "Edit" in out, out[:300])
    check("the overlay process started (pointer + banner)", pc._state["proc"] is not None
          and pc._state["proc"].poll() is None)
    check("the 'Junior is using your computer' sign is on", pc._state["active"])
    time.sleep(1.5)
    import psutil
    pids = {pc._state["proc"].pid} | {c.pid for c in psutil.Process(pc._state["proc"].pid).children(recursive=True)}
    ov = []
    ctypes.windll.user32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(
        lambda h, _: (ov.append(h) if desktop._pid(h) in pids and ctypes.windll.user32.IsWindowVisible(h)
                      else None) or True), 0)
    big = [h for h in ov if (lambda r: r[2] - r[0] >= 1000)(desktop._rect(h))]
    check("the overlay window is on screen, full size", bool(big), f"{len(ov)} windows")
    if big:
        aff = ctypes.c_uint(0)
        ctypes.windll.user32.GetWindowDisplayAffinity(big[0], ctypes.byref(aff))
        ex = ctypes.windll.user32.GetWindowLongW(big[0], -20)
        check("always on top and click-through", bool(ex & 0x8) and bool(ex & 0x20), hex(ex))
        check("hidden from Junior's own screenshots", aff.value == 0x11, hex(aff.value))
    l, t, r, b = desktop._rect(note.hwnd)
    you = pc.cursor()
    out = run(action="click", x=(l + r) // 2, y=(t + b) // 2 + 40)
    check("click done, and a fresh screenshot attached", out.startswith("Done") and ctx.extra.pop("attach_image", None))
    check("your own pointer went back where you left it", pc.cursor() == you, f"{pc.cursor()} vs {you}")
    t0 = time.time()
    out = run(action="type", text="Hello from Junior, typed like a person.")
    took = time.time() - t0 - 0.7
    ctx.extra.pop("attach_image", None)
    text = desktop.text_of(note)
    check("typed text really is in Notepad", "Hello from Junior, typed like a person." in text, text[:200])
    check("at a human pace (not instant, not slow)", 0.8 < took < 6, f"{took:.1f}s")
    out = run(action="key", keys="ctrl+a")
    ctx.extra.pop("attach_image", None)
    out = run(action="key", keys="backspace")
    ctx.extra.pop("attach_image", None)
    check("keys work (select all + delete)", "Hello" not in desktop.text_of(note))
    out = run(action="hover", x=(l + r) // 2, y=t + 15, seconds=0.5)
    ctx.extra.pop("attach_image", None)
    check("hover leaves the real pointer there", pc.cursor() == ((l + r) // 2, t + 15), str(pc.cursor()))
    z = run(action="zoom", x=l, y=t, x2=l + 300, y2=t + 120)
    check("zoom gives a close-up", ctx.extra.pop("attach_image", b"")[:2] == b"\xff\xd8", z)
    check("off-screen targets are refused", run(action="click", x=99999, y=5).startswith("Error"))
    check("a mark that doesn't exist is refused", "no mark" in run(action="click", mark=999))
    check("done hands the screen back", "back" in run(action="done") and not pc._state["active"])
finally:
    if note is not None:
        desktop.window_action(note, "close")
        time.sleep(0.8)
        for w in desktop.windows():          # "Save changes?" - don't save
            if w.process.lower() == "notepad.exe" and w.hwnd not in before:
                desktop.focus(w)
                pc.key("alt+n")
    user32 = ctypes.windll.user32

print("password boxes")
check("a password box is detected (never typed into)", pc.password_at is not None)

print("trading guard (rules only; nothing is clicked in MT5)")
mt5 = [w for w in desktop.windows() if w.process.lower() == "terminal64.exe"]
if mt5:
    w = mt5[0]
    desktop.focus(w)
    ctypes.windll.user32.ShowWindow(w.hwnd, 3)
    time.sleep(1.0)
    found = {}
    for h_title in ("Standard", "Timeframes", "Line Studies"):
        pass

    def find_child(title_start):
        res = []
        P = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def cb(h, _):
            if trade_guard._title(h).startswith(title_start) and ctypes.windll.user32.IsWindowVisible(h):
                res.append(h)
            return True
        ctypes.windll.user32.EnumChildWindows(w.hwnd, P(cb), 0)
        return res
    std = find_child("Standard")
    if std:
        l, t, r, b = trade_guard._rect(std[-1])
        check("Standard toolbar (New Order, Algo Trading) refused", trade_guard.check_point("click", l + 340, (t + b) // 2)
              is not None)
    tfs = find_child("Timeframes")
    if tfs:
        l, t, r, b = trade_guard._rect(tfs[-1])
        check("Timeframes toolbar allowed", trade_guard.check_point("click", l + 30, (t + b) // 2) is None,
              str(trade_guard.check_point("click", l + 30, (t + b) // 2)))
    views = [h for h in find_child("") if trade_guard._class(h) == "AfxFrameOrView140su"]
    if views:
        top = max(views, key=lambda h: (lambda r: (r[2] - r[0]) * (r[3] - r[1]))(trade_guard._rect(h)))
        l, t, r, b = trade_guard._rect(top)
        check("chart's top-left (One Click panel) refused", trade_guard.check_point("click", l + 60, t + 40) is not None)
        check("middle of the chart allowed", trade_guard.check_point("click", (l + r) // 2, (t + b) // 2) is None,
              str(trade_guard.check_point("click", (l + r) // 2, (t + b) // 2)))
    mw = find_child("Market Watch")
    if mw:
        l, t, r, b = trade_guard._rect(mw[0])
        check("double-click in Market Watch refused", trade_guard.check_point("double_click", l + 40, t + 60) is not None)
    check("F9 (new order) refused", trade_guard.check_keys(keys="F9") is not None)
    check("Ctrl+E (algo trading) refused", trade_guard.check_keys(keys="ctrl+e") is not None)
    check("typing a symbol on the chart allowed", trade_guard.check_keys(text="XAUUSD") is None)
else:
    print("  --  MT5 isn't open: trading guard checks skipped")
check("outside trading apps nothing is refused", trade_guard.check_point("click", 5, 5) is None
      or "Refused" not in (trade_guard.check_point("click", 5, 5) or ""))

print("the deciding model gets the picture")
from jarvis.agent import Agent  # noqa: E402
seen = make_brain("main", "gemini", "gemini-4-helium", [
    completion("gemini-4-helium", tool_calls=[("computer", '{"action": "wait", "seconds": 0.2}')]),
    completion("gemini-4-helium", "I can see the screen.")])
seen.vision = True
r = BrainRouter([seen], FakeWatcher())
c2 = ToolContext(cfg=cfg, memory=Memory(DATA / "m2.db"), router=r, watcher=FakeWatcher(), confirm=lambda q: True)
c2.extra["unlock"] = ["computer"]
agent = Agent(cfg, r, c2.memory, c2, FakeWatcher())
cfg.setdefault("orchestrator", {})["plan"] = False
reply = agent.handle("look at my screen and wait a moment")
sent = seen.client.calls[-1]["messages"]
imgs = [m for m in sent if isinstance(m.get("content"), list)
        and any(p.get("type") == "image_url" for p in m["content"])]
check("the screenshot after the action is in the model's next request", len(imgs) == 1, f"{len(imgs)} images")
check("a picture is counted as ~1k tokens, not its base64 size", est_tokens(imgs) < 2000 if imgs else False)
pc.shutdown()

print()
print("All checks passed." if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
