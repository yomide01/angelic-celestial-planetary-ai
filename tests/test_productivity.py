"""Phase 6 checks: time parsing, the reminder scheduler (firing, repeats, snooze, restarts, missed ones), battery
alerts, and the reminder and processes tools. Offline; it starts and ends one throw-away process of its own.
Run:  .venv\\Scripts\\python tests\\test_productivity.py"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_prod_test_")

from test_offline import FakeWatcher  # noqa: E402

from jarvis import tools as toolreg  # noqa: E402
from jarvis.config import DATA, load_config  # noqa: E402
from jarvis.core import when as W  # noqa: E402
from jarvis.core.scheduler import Scheduler  # noqa: E402
from jarvis.memory import Memory  # noqa: E402
from jarvis.tools import ToolContext  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok  " if ok else "  FAIL ") + name + (f"   ({str(detail)[:400]})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


print("times")
now = datetime(2026, 12, 21, 17, 30)          # a Monday, 17:30
cases = {
    "in 10 minutes": now + timedelta(minutes=10),
    "in 1 hour 30 minutes": now + timedelta(minutes=90),
    "in half an hour": now + timedelta(minutes=30),
    "in 90 seconds": now + timedelta(seconds=90),
    "6:30pm": now.replace(hour=18, minute=30),
    "7am": (now + timedelta(days=1)).replace(hour=7, minute=0),
    "at 5": (now + timedelta(days=1)).replace(hour=5, minute=0),
    "tomorrow 7am": (now + timedelta(days=1)).replace(hour=7, minute=0),
    "tomorrow at 6:15 pm": (now + timedelta(days=1)).replace(hour=18, minute=15),
    "tonight at 9": now.replace(hour=21, minute=0),
    "friday 3pm": datetime(2026, 12, 25, 15, 0),
    "next monday 9am": datetime(2026, 12, 28, 9, 0),
    "2026-12-24 09:00": datetime(2026, 12, 24, 9, 0),
    "24/12 8am": datetime(2026, 12, 24, 8, 0),
    "noon": (now + timedelta(days=1)).replace(hour=12, minute=0),
    # a date with the month's name was once taken for today
    "25th December 3pm": datetime(2026, 12, 25, 15, 0),
    "december 25 at 9": datetime(2026, 12, 25, 9, 0),
    "3pm on the 25th of december 2027": datetime(2027, 12, 25, 15, 0),
    "by 12 december": datetime(2027, 12, 12, 9, 0),
    "may 5, 10:30": datetime(2027, 5, 5, 10, 30),
    "christmas 8am": datetime(2026, 12, 25, 8, 0),
    "new year's day 10am": datetime(2027, 1, 1, 10, 0),
    "the 28th at 7pm": datetime(2026, 12, 28, 19, 0),
    "next week 3pm": datetime(2026, 12, 28, 15, 0),
}
bad = {k: (W.parse(k, now), v) for k, v in cases.items() if W.parse(k, now) != v}
check(f"{len(cases)} ways of saying a time", not bad, bad)
for vague in ("10", "later", "soon", "yesterday 5pm", "2 hours ago"):
    try:
        W.parse(vague, now)
        check(f"'{vague}' is refused as unclear", False)
    except ValueError:
        check(f"'{vague}' is refused as unclear", True)
due = datetime(2026, 12, 25, 8, 0)    # a Friday
check("weekdays skip the weekend", W.next_repeat(due, "weekdays", due) == datetime(2026, 12, 28, 8, 0))
check("'every 30 minutes' repeats", W.next_repeat(due, "every 30 minutes", due) == due + timedelta(minutes=30))
check("no repeat -> None", W.next_repeat(due, "none", due) is None)

print("scheduler")
fired = []
db = DATA / "sched_test.db"
s = Scheduler(db, on_fire=lambda i, missed: fired.append((i["text"], missed)))
a = s.add("reminder", "drink water", datetime.now() + timedelta(seconds=1))
b = s.add("alarm", "stand up", datetime.now() + timedelta(seconds=1), repeat="hourly")
c = s.add("reminder", "call mum", datetime.now() + timedelta(hours=3))
s.tick()
check("nothing fires early", not fired)
time.sleep(1.2)
s.tick()
check("due ones fire (on time, not 'missed')", ("drink water", False) in fired and ("stand up", False) in fired, fired)
check("a one-off is done after it fires", s.get(a["id"])["status"] == "fired")
nb = s.get(b["id"])
check("a repeating one moves to its next time", nb["status"] == "pending" and nb["due"] > time.time() + 3500)
fired.clear()
s.tick()
check("nothing fires twice", not fired, fired)
sn = s.snooze(None, 0.02)   # the last one that went off, ~1 second
check("snooze brings back the one that just went off", sn and sn["text"] in ("drink water", "stand up"))
check("cancel", s.cancel(c["id"]) and s.get(c["id"])["status"] == "cancelled")
s.add("timer", "pasta", datetime.now() + timedelta(seconds=5))
s.add("reminder", "old one", datetime.now() - timedelta(days=2))
s.add("reminder", "while off", datetime.now() - timedelta(hours=2))
s2 = Scheduler(db, on_fire=lambda i, missed: fired.append((i["text"], missed)))     # a restart
check("reminders survive a restart", any(i["text"] == "pasta" for i in s2.pending()))
fired.clear()
s2.catch_up()
check("one due while Junior was off fires as missed", ("while off", True) in fired, fired)
check("one over a day late is marked missed, not fired", not any(t == "old one" for t, _ in fired) and
      any(r["text"] == "old one" for r in [dict(x) for x in s2._db.execute("select * from items where status='missed'")]))

sat = s.add("alarm", "work", datetime(2027, 1, 2, 6, 0), repeat="weekdays")
check("a weekdays alarm never starts on a Saturday", datetime.fromtimestamp(sat["due"]) == datetime(2027, 1, 4, 6, 0))

print("battery")
alerts = []
s.on_battery = lambda level, p, plugged: alerts.append(level)
seq = [(50, False), (21, False), (20, False), (19, False), (12, False), (10, False), (9, False), (30, True),
       (100, True), (100, True), (60, False), (18, False)]
for p, pl in seq:
    s.check_battery(p, pl)
check("low, critical, full each once, and again after charging", alerts == ["low", "critical", "full", "low"], alerts)
s.set_setting("battery_low", 40)
check("alert levels can be changed", s.battery_levels()["low"] == 40)

print("tools")
toolreg.load_builtin_tools()
cfg = load_config()
cfg["policy"] = {"ask_for": ["destructive", "external", "financial"]}
asked = []
ctx = ToolContext(cfg=cfg, memory=Memory(DATA / "pmem.db"), router=None, watcher=FakeWatcher(),
                  confirm=lambda q: asked.append(q) or True)
ctx.extra["scheduler"] = Scheduler(DATA / "tool_sched.db")


def run(tool, **a):
    return toolreg.run_tool(tool, a, ctx)


res = run("reminder", action="add", text="check the oven", when="in 20 minutes")
check("add a reminder", res.startswith("Set:") and "check the oven" in res and "in 19 min" in res or "in 20 min" in res,
      res)
res = run("reminder", action="add", text="x", when="10")
check("an unclear time is sent back to ask", res.startswith("Error") and "ambiguous" in res, res)
run("reminder", action="add", kind="alarm", text="wake up", when="tomorrow 6am", repeat="weekdays")
res = run("reminder", action="list")
check("list shows them", "check the oven" in res and "wake up" in res and "weekdays" in res, res)
res = run("reminder", action="cancel", text="oven")
check("cancel by words", res.startswith("Cancelled") and "oven" in res, res)
check("reminders don't ask permission", not asked, asked)
check("groups: reminders route to productivity", "productivity" in toolreg.groups_for("remind me in 10 minutes "
                                                                                       "to call mum"))
check("groups: 'my laptop is slow' too", "productivity" in toolreg.groups_for("why is my laptop so slow"))

res = run("processes", action="list", sort="memory", limit=5)
check("list running programs", "memory" in res and "MB" in res, res)
res = run("processes", action="list", sort="cpu", limit=3)
check("list by CPU", "CPU" in res, res)
dummy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], creationflags=0x08000000)
time.sleep(0.5)
asked.clear()
res = run("processes", action="info", pid=dummy.pid)
check("info on one", str(dummy.pid) in res and "python" in res.lower(), res)
res = run("processes", action="end", pid=dummy.pid)
check("ending asks first, with the program named", asked and "python" in asked[0].lower() and str(dummy.pid) in asked[0],
      asked)
check("then ends it", res.startswith("Ended") and dummy.poll() is not None, res)
res = run("processes", action="end", pid=os.getpid())
check("never ends Junior itself", res.startswith("Not run") and "me" in res, res)
res = run("processes", action="end", name="csrss")
check("never ends a core Windows process", res.startswith("Not run") and "core" in res, res)
ctx.confirm = lambda q: False
d2 = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], creationflags=0x08000000)
time.sleep(0.3)
res = run("processes", action="end", pid=d2.pid)
check("'no' leaves it running", "said no" in res and d2.poll() is None, res)
d2.kill()
ctx.confirm = lambda q: asked.append(q) or True

ctx.extra["groups"] = {"productivity"}
res = run("use_tools", set="productivity")
check("use_tools on a set that's already there says so (no wasted steps)", "already unlocked" in res, res)
res = run("use_tools", set="coding")
check("use_tools still unlocks a new set", res.startswith("Unlocked") and "coding" in ctx.extra.get("unlock", []), res)
res = run("battery_alert", action="status")
check("battery status", "Battery" in res and "warn at" in res, res)

print()
print("All checks passed." if not FAILS else f"{len(FAILS)} FAILED: " + ", ".join(FAILS))
sys.stdout.flush()              # os._exit throws away what a pipe hasn't got yet
os._exit(1 if FAILS else 0)
