"""The window lock of the `computer` tool, with simulated windows and input: nothing here moves the real mouse or
types. It replays the 2026-12-22 fault, where the user's own app came to the front during an MT5 job and Junior
clicked links in it.   Run:  .venv\\Scripts\\python tests\\test_window_lock.py"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_lock_test_")

from test_offline import FakeWatcher  # noqa: E402

from jarvis import tools as toolreg  # noqa: E402
from jarvis.brains import BrainRouter  # noqa: E402
from jarvis.config import DATA, load_config  # noqa: E402
from jarvis.core import policy  # noqa: E402
from jarvis.env import computer as pc  # noqa: E402
from jarvis.env import desktop, trade_guard  # noqa: E402
from jarvis.memory import Memory  # noqa: E402
from jarvis.tools import ToolContext  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok  " if ok else "  FAIL ") + name + (f"   ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


toolreg.load_builtin_tools()
MT5 = NS(hwnd=100, pid=1, title="17169275 - [USDJPY,M30]", process="terminal64.exe", foreground=True)
CLAUDE = NS(hwnd=200, pid=2, title="Claude", process="claude.exe", foreground=False)
world = {"front": 100, "under": 100, "user": False, "menus": []}
did = []

MENUBAR = [pc._Mark("Menu", f"menu {n}", (i * 50, 20, i * 50 + 40, 40)) for i, n in enumerate(("File", "Charts"))]
CHARTS = [pc._Mark("MenuItem", "Depth Of Market  Alt+B", (50, 50, 150, 70)),
          pc._Mark("MenuItem", "Timeframes", (50, 80, 150, 100)),
          pc._Mark("MenuItem", "Indicator List  Ctrl+I", (50, 110, 150, 130), state=["disabled"])]
TFS = [pc._Mark("MenuItem", n, (160, 80 + i * 20, 260, 98 + i * 20)) for i, n in enumerate(("M30", "H1", "H4"))]


class User32:
    """Stands in for the real user32: answers about windows, and records - never performs - input."""

    def GetForegroundWindow(self):
        return world["front"]

    def WindowFromPoint(self, _pt):
        return world["under"]

    def GetAncestor(self, h, _flag):
        return h

    def IsWindow(self, h):
        return h in (100, 200)

    def GetSystemMetrics(self, _i):
        return 1000                     # so the models' 0-1000 scale equals pixels here

    def __getattr__(self, name):
        raise AssertionError(f"the test must not call the real user32.{name}")


def fake_click(x, y, button="left", count=1, keep=False):
    did.append(("click", x, y))
    if world["menus"] is not None:       # clicking a menu item opens the next level
        world["menus"] = {30: CHARTS, 90: TFS}.get(y, []) if world["front"] == 100 else []


pc.user32 = User32()
pc._pid_of = lambda h: {100: 1, 200: 2}.get(h, 0)
pc._label = lambda h: {100: "MT5", 200: "Claude"}.get(h, "?")
pc.user_active = lambda within=4.0: world["user"]
pc.click = fake_click
pc.key = lambda k: did.append(("key", k)) or k
pc.type_human = lambda t: did.append(("type", t))
pc.screenshot = lambda marks=True: (b"\xff\xd8", "")
pc.password_at = lambda x, y: False
pc._menu_marks = lambda: world["menus"]
pc._trading_marks = lambda w: MENUBAR
pc.begin = lambda text="": None
pc.glimpse = lambda: {}
pc.under = lambda x, y: ("Button", world["name"]) if world.get("name") else ("", "")
pc.time = NS(time=__import__("time").time, sleep=lambda s: None)
desktop.windows = lambda include_own=False: [MT5, CLAUDE]
desktop.find_window = lambda q="": CLAUDE if "claude" in q.lower() else MT5
desktop.focus = lambda w: world.update(front=w.hwnd, under=w.hwnd) or True
real_guard = trade_guard.check_point
trade_guard.check_point = lambda act, x, y: "Refused in MetaTrader 5: Depth Of Market" if y == 60 else None
trade_guard.check_keys = lambda keys="", text="": None

cfg = load_config()
ctx = ToolContext(cfg=cfg, memory=Memory(DATA / "m.db"), router=BrainRouter([], FakeWatcher()), watcher=FakeWatcher(),
                  confirm=lambda q: True)


def run(**a):
    did.clear()
    return toolreg.run_tool("computer", a, ctx)


print("an app must be named first")
out = run(action="click", x=10, y=10)
check("a click with no app named is refused", out.startswith("Error") and not did, out)

print("clicks stay in that app")
out = run(action="click", x=10, y=300, window="Headway")
check("a click inside the app works", out.startswith("Done") and did == [("click", 10, 300)], out)
world["under"] = 200
out = run(action="click", x=10, y=300)
check("a click that would land on another app is refused", "Nothing was clicked" in out and not did, out)

print("the fault itself: the user switches to Claude mid-job and keeps using it")
world.update(front=200, under=200, user=True)
pc.bring_target.__defaults__ = (0.0,)          # don't really wait 20 s here
out = run(action="click", x=10, y=300)
check("no click in the user's app", "user is using the computer" in out and not did, out)
check("the screen isn't taken back from them", world["front"] == 200)
out = run(action="type", text="H1")
check("no typing in the user's app", not did, out)
out = run(action="key", keys="enter")
check("no keys in the user's app", not did, out)
check("the other app's controls are never numbered", pc._front_marks() == [])

print("the user is done: Junior goes back to its own app")
world["user"] = False
out = run(action="click", x=10, y=300)
check("its app is brought back, then clicked", world["front"] == 100 and did == [("click", 10, 300)], out)

print("menus by name")
world.update(menus=[])
out = run(action="menu", path="Charts > Timeframes > H4")
check("opens each level and picks the item", out.startswith("Done: chose") and len(did) == 3, f"{out} {did}")
world["menus"] = []
out = run(action="menu", path="Charts > Timeframes > H8")
check("an item that isn't there: said so, menus closed", "no 'H8'" in out and did.count(("key", "esc")) == 2, f"{out} {did}")
world["menus"] = []
out = run(action="menu", path="Charts > Depth Of Market")
check("the trading guard applies to every item", out.startswith("Refused") and ("click", 100, 60) not in did, f"{out} {did}")
world["menus"] = []
out = run(action="menu", path="Charts > Indicator List")
check("greyed-out items are reported", "greyed out" in out, out)

print("no blind clicks")
world.update(menus=[], name="Insert Paint drawing")
out = run(action="click", x=10, y=300)
check("a guessed spot that turns out to be a named button is refused, by name", "not clicked" in out
      and "Insert Paint drawing" in out and not did, out)
world["name"] = ""
out = run(action="click", x=1300, y=300)
check("a position off the 0-1000 scale is refused", out.startswith("Error") and "0 to 1000" in out and not did, out)
real = pc.screen_size
pc.screen_size = lambda: (1366, 768)
check("0-1000 becomes the right pixels (the 2026-12-23 blind right-click)", pc.to_px(304, 218) == (415, 167),
      str(pc.to_px(304, 218)))
check("and back", pc.pos(683, 100) == "(500,130)", pc.pos(683, 100))
pc.screen_size = real

print("other rules")
ctx.extra["task_id"] = 999
out = run(action="click", x=10, y=300)
check("a new request doesn't inherit the last one's app", out.startswith("Error") and not did, out)
check("a menu item that sends/buys asks first",
      policy.classify("computer", {"action": "menu", "path": "File > Send"}, cfg).tier == "external")

print()
print("All checks passed." if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
