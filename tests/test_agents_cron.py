"""Sub-agents doing real work + scheduled tasks (cron), offline with fake providers.
Run:  .venv\\Scripts\\python tests\\test_agents_cron.py"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_cron_test_")

from test_offline import FakeWatcher, completion, make_brain  # noqa: E402

from jarvis import tools as toolreg  # noqa: E402
from jarvis.brains import BrainRouter  # noqa: E402
from jarvis.config import DATA, load_config  # noqa: E402
from jarvis.core.scheduler import Scheduler  # noqa: E402
from jarvis.memory import Memory  # noqa: E402
from jarvis.tools import ToolContext  # noqa: E402
from jarvis.tools.helpers import digest  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok  " if ok else "  FAIL ") + name + (f"   ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


toolreg.load_builtin_tools()
cfg = load_config()
mem = Memory(DATA / "m.db")

print("sub-agent digest of long results")
helper = make_brain("helper", "gemini", "gemini-3.5-flash-lite",
                    [completion("gemini-3.5-flash-lite", "Gold (XAU/USD) 3512.40, up 0.8% today; Fed meeting Wed.")])
ctx = ToolContext(cfg=cfg, memory=mem, router=BrainRouter([], FakeWatcher()), watcher=FakeWatcher(),
                  confirm=lambda q: False)
ctx.extra["helpers"] = BrainRouter([helper], FakeWatcher())
page = "Menu Home Login " * 300 + " Gold (XAU/USD) 3512.40 +0.8% ... Fed meeting Wednesday " + "footer " * 400
out = digest(ctx, "what is gold doing today?", "read_webpage", {"url": "https://x"}, page)
check("a long page is condensed by the helper", "3512.40" in out and len(out) < 2500, f"{len(out)} chars")
check("and says so (the main brain knows it's a summary)", "helper condensed" in out)
check("the helper really was asked (one request on ITS allowance)", len(helper.client.calls) == 1)
code = "def f():\n    return 1\n" * 600
check("code files are never condensed (exact text needed)",
      digest(ctx, "fix my code", "read_file", {"path": "C:/p/app.py"}, code) == code)
check("short results pass straight through", digest(ctx, "x", "read_webpage", {}, "short") == "short")
ctx.extra["helpers"] = BrainRouter([make_brain("h2", "groq", "openai/gpt-oss-20b", [])], FakeWatcher())
ctx.extra["helpers"].brains[0].cooldown_until = 9e12
check("helpers all busy: the original comes back unchanged", digest(ctx, "x", "read_webpage", {}, page) == page)

print("scheduled tasks (cron)")
fired = []
s = Scheduler(DATA / "sched.db", on_fire=lambda item, missed: fired.append((item, missed)), on_battery=None)
due = datetime.now() + timedelta(seconds=1)
item = s.add("task", "check the gold market and give me a report", due, "daily")
check("a task can be scheduled", item["kind"] == "task")
time.sleep(1.3)
s.tick()
check("when due, it fires as a task", fired and fired[0][0]["kind"] == "task" and fired[0][0]["text"].startswith("check"))
nxt = [i for i in s.pending() if i["kind"] == "task"]
check("a daily task is put back for tomorrow", nxt and abs(nxt[0]["due"] - (due + timedelta(days=1)).timestamp()) < 5,
      str(nxt))
ctx.extra["scheduler"] = s
res = toolreg.run_tool("reminder", {"action": "add", "kind": "task", "text": "summarise my unread email",
                                    "when": "8am", "repeat": "weekdays"}, ctx)
check("the reminder tool takes kind task", res.startswith("Set:") and "task" in res, res)
check("and lists it", "summarise my unread email" in toolreg.run_tool("reminder", {"action": "list"}, ctx))
check("the request words unlock the scheduling tools",
      "productivity" in toolreg.groups_for("every weekday at 8am check the gold market for me"))

print()
print("All checks passed." if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
