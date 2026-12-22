"""code_agent (OpenCode inside a project), for real with a free model: the plan gate, a real build with tests,
live events for the Code tab, the done-gate counting its changes, and the safety rules.
Run:  .venv\\Scripts\\python tests\\test_code_agent.py   (needs internet; ~1-2 min)"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_agent_test_")

from test_offline import FakeWatcher  # noqa: E402

from jarvis import tools as toolreg  # noqa: E402
from jarvis.brains import BrainRouter  # noqa: E402
from jarvis.config import DATA, load_config  # noqa: E402
from jarvis.core import orchestrator as orch  # noqa: E402
from jarvis.core.tasks_db import TaskDB  # noqa: E402
from jarvis.memory import Memory  # noqa: E402
from jarvis.tools import ToolContext  # noqa: E402
from jarvis.tools import code_agent as ca  # noqa: E402
from jarvis.tools.coding import CODE  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok  " if ok else "  FAIL ") + name + (f"   ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


class FakeHud:
    def __init__(self):
        self.events = []

    def emit(self, **ev):
        self.events.append(ev)

    def project_files(self, name):
        return []


toolreg.load_builtin_tools()
cfg = load_config()
db = TaskDB()
tid = db.new_task("build a tiny project")
hud = FakeHud()
ctx = ToolContext(cfg=cfg, memory=Memory(DATA / "m.db"), router=BrainRouter([], FakeWatcher()),
                  watcher=FakeWatcher(), confirm=lambda q: True)
ctx.extra.update(taskdb=db, task_id=tid, hud=hud)

print("safety settings")
conf = json.loads(ca._config())
check("edits stay inside the project", conf["permission"]["external_directory"] == "deny")
check("git push / recursive deletes / Junior's settings denied",
      all(conf["permission"]["bash"].get(p) == "deny" for p in ("git push*", "rm -rf*", "*config.yaml*")))
check("OpenCode is installed", ca.opencode_exe() is not None)

name = "agenttest_tmp"
proj = CODE / name
if proj.exists():
    shutil.rmtree(proj, onexc=lambda fn, p, e: (os.chmod(p, stat.S_IWRITE), fn(p)))
try:
    print(toolreg.run_tool("code_project", {"action": "create", "name": name, "language": "python"}, ctx)[:120])
    task = ("Create textstats.py with word_count(text) (number of words, splitting on whitespace) and "
            "longest_word(text) (the longest word; '' for empty text). Add tests/test_textstats.py using unittest "
            "covering normal text and empty text. Run the tests until they pass.")
    out = toolreg.run_tool("code_agent", {"project": name, "task": task}, ctx)
    check("a new build without an approved plan is held back", out.startswith("Not run") and "code_proposal" in out,
          out[:200])
    db.add_action(tid, "code_proposal", {"project": name, "structure": "textstats.py, tests/"}, "read", "ok",
                  "Approved by the user. Go ahead.")
    out = toolreg.run_tool("code_agent", {"project": name, "task": task}, ctx)
    print("   " + out[:400].replace("\n", "\n   "))
    check("the agent finished", out.startswith("Coding agent finished"), out[:300])
    check("it wrote the code", (proj / "textstats.py").exists())
    tests = list(proj.rglob("test_textstats.py"))
    check("and the tests", bool(tests))
    check("its steps streamed live to the Code tab", sum(1 for e in hud.events if e.get("type") == "code") >= 3,
          str(len(hud.events)))
    py = proj / ".venv" / "Scripts" / "python.exe"
    r = subprocess.run([str(py if py.exists() else sys.executable), "-c",
                        "import textstats as t; print(t.word_count('a bb ccc'), repr(t.longest_word('a bb ccc')), "
                        "repr(t.longest_word('')))"], cwd=proj, capture_output=True, text=True, timeout=60)
    check("independently: the functions really work", r.stdout.strip() == "3 'ccc' ''", r.stdout + r.stderr)
    check("its changes count as unchecked until code_check passes", name in orch.code_unchecked(db.actions(tid)))
    res = toolreg.run_tool("code_check", {"project": name}, ctx)
    check("Junior's own code_check passes on the agent's work", res.startswith("PASS"), res[:300])
    check("then the project counts as checked", name not in orch.code_unchecked(db.actions(tid)))
finally:
    shutil.rmtree(proj, ignore_errors=False, onexc=lambda fn, p, e: (os.chmod(p, stat.S_IWRITE), fn(p))) \
        if proj.exists() else None

print()
print("All checks passed." if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
