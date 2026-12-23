"""Phase 1 checks (offline, fake AI providers): model roles, planning, clarifying questions, verification with
a fix-up round, and resuming an interrupted task.   Run:  .venv\\Scripts\\python tests\\test_orchestrator.py"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_orch_test_")

from test_offline import FakeWatcher, completion, make_brain  # noqa: E402

from jarvis import tools as toolreg  # noqa: E402
from jarvis.agent import Agent  # noqa: E402
from jarvis.brains import BrainRouter  # noqa: E402
from jarvis.config import DATA, load_config  # noqa: E402
from jarvis.core import models  # noqa: E402
from jarvis.core import orchestrator as orch  # noqa: E402
from jarvis.core.tasks_db import TaskDB  # noqa: E402
from jarvis.memory import Memory  # noqa: E402
from jarvis.tools import ToolContext  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok  " if ok else "  FAIL ") + name + (f"   ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def j(obj):
    return json.dumps(obj)


toolreg.load_builtin_tools()
cfg = load_config()
cfg["orchestrator"] = {"plan": True, "verify": True, "fix_rounds": 1, "plan_without_ui": True}
cfg["policy"] = {"ask_for": ["destructive", "external", "financial"]}

print("when to plan")
check("quick command: no plan", not orch.needs_plan("open spotify"))
check("question: no plan", not orch.needs_plan("what is the weather like in Lagos today?"))
check("build request: plan", orch.needs_plan("build me a small python app that tracks my expenses and has tests"))
check("sequence: plan", orch.needs_plan("download the report from my email, then summarise it and send it to Tunde"))
check("numbered list: plan", orch.needs_plan("please do this:\n1. clean my desktop\n2. empty downloads\n3. open notion"))
check("research + report: plan", orch.needs_plan("research the best free note apps for windows and write a summary"))
check("json inside prose is found", orch._json_from('Sure!\n```json\n{"ok": false, "problems": "x {y}"}\n```')
      == {"ok": False, "problems": "x {y}"})

print("model roles")
helium = make_brain("main", "gemini", "gemini-4-helium", [])
hydrogen = make_brain("main~h", "gemini", "gemini-4-hydrogen", [])
oss = make_brain("backup-1", "groq", "openai/gpt-oss-120b", [])
lite = make_brain("helper", "gemini", "gemini-3.5-flash-lite", [])
for b in (helium, hydrogen, lite):
    b.vision = True
brains = [oss, lite, helium, hydrogen]          # config order deliberately not best-first
check("executor: strongest model first", models.rank(brains, "executor")[0] is helium)
check("fast: the quick lite model first", models.rank(brains, "fast")[0] is lite)
check("vision: a model that can't see is never chosen",
      oss not in [b for b in models.rank(brains, "vision") if models.score(b, "vision") > 0])
r = BrainRouter(brains, FakeWatcher())
check("verifier avoids the model that did the work",
      r._next(False, set(), role="verifier", prefer_not=frozenset({"gemini-4-helium"})) is hydrogen)
oss.roles = {"planner": 10}
check("config roles override (e.g. a paid key for planning)", models.rank(brains, "planner")[0] is oss)
oss.roles = {}
models.BENCH_FILE.write_text(j({"models": {"openai/gpt-oss-120b": {"time": 9e12, "roles": {"verifier": 10}},
                                           "gemini-4-hydrogen": {"time": 9e12, "roles": {"verifier": 2}}}}))
models._bench_mtime = 0
ranked = models.rank([helium, hydrogen, oss], "verifier")
check("measured benchmark changes the ranking", ranked[0] is oss and ranked[-1] is hydrogen,
      str([b.model for b in ranked]))
models.BENCH_FILE.unlink()
models._bench_mtime = 0
check("table lists every role", all(role in models.table(brains) for role in models.ROLES))
spare = make_brain("reserve:helper", "gemini", "gemini-3.5-flash-lite", [])
spare.reserve = True
rr = BrainRouter([oss, spare], FakeWatcher())
check("a main brain beats a reserve helper even for 'fast'", rr._next(False, set(), role="fast") is oss)
oss.cooldown_until = 9e12
check("the reserve helper answers when every main brain is out", rr._next(False, set(), role="executor") is spare)
oss.cooldown_until = 0

print("plan -> execute -> verify -> fix -> verify")
tmp = Path(tempfile.mkdtemp())
cfg["policy"]["workspace"] = str(tmp)      # overwriting inside the workspace needs no OK
target = tmp / "notes.txt"
plan_json = j({"clarify": None, "steps": [
    {"text": "Write the note file", "done_when": "file exists"},
    {"text": "Check the file content", "done_when": "it reads 'buy milk'"}]})
main = make_brain("main", "gemini", "gemini-4-helium", [
    completion("gemini-4-helium", plan_json),
    completion("gemini-4-helium", tool_calls=[("step", j({"number": 1, "status": "running"})),
                                              ("write_file", j({"path": str(target), "content": "buy bread"})),
                                              ("step", j({"number": 1, "status": "done", "note": "written"}))]),
    completion("gemini-4-helium", "Done, the note says buy milk."),
    completion("gemini-4-helium", tool_calls=[("write_file", j({"path": str(target), "content": "buy milk"})),
                                              ("read_file", j({"path": str(target)})),
                                              ("step", j({"number": 2, "status": "done", "note": "reads buy milk"}))]),
    completion("gemini-4-helium", "Fixed: the note now says buy milk."),
])
checker = make_brain("main~h", "gemini", "gemini-4-hydrogen", [
    completion("gemini-4-hydrogen", j({"ok": False, "problems": "The file says 'buy bread', not 'buy milk'.",
                                       "steps": [{"idx": 1, "status": "failed"}]})),
    completion("gemini-4-hydrogen", j({"ok": True, "problems": "", "steps": [{"idx": 1, "status": "done"},
                                                                             {"idx": 2, "status": "done"}]})),
])
router = BrainRouter([main, checker], FakeWatcher())
router.band = 0          # scripted replies: keep the work on 'main' (load sharing is tested in test_brains_quota)
mem = Memory(DATA / "orch_mem.db")
ctx = ToolContext(cfg=cfg, memory=mem, router=router, watcher=FakeWatcher(), confirm=lambda q: False)
shown = []
ctx.extra["on_plan"] = lambda: shown.append([s["status"] for s in ctx.extra["taskdb"].steps(ctx.extra["task_id"])])
agent = Agent(cfg, router, mem, ctx, FakeWatcher())
reply = agent.handle("Write a note file at " + str(target) + " that says buy milk, then check what it says")
db = agent.db
tid = agent.task_id
check("final reply comes after the fix", reply.startswith("Fixed"), reply)
check("the file really is right", target.read_text() == "buy milk",
      f"{target.read_text()!r}; actions: {db.actions(tid)}")
check("plan stored with 2 steps", len(db.steps(tid)) == 2)
check("all steps done", [s["status"] for s in db.steps(tid)] == ["done", "done"], str(db.steps(tid)))
check("task verified ok", db.task(tid)["verified"] == "ok" and db.task(tid)["status"] == "done", str(db.task(tid)))
check("the planner was asked first, with the tools listed",
      "Tools available" in main.client.calls[0]["messages"][0]["content"])
fix_prompt = main.client.calls[3]["messages"]
check("the executor was told what the check found", any("buy bread" in str(m.get("content")) for m in fix_prompt))
check("the checker was a different model than the worker", len(checker.client.calls) == 2)
check("the panel saw the plan change", len(shown) >= 3 and shown[-1] == ["done", "done"], str(shown[-3:]))

print("clarifying question")
main2 = make_brain("main", "gemini", "gemini-4-helium", [
    completion("gemini-4-helium", j({"clarify": "Who should I send it to?", "steps": []})),
    completion("gemini-4-helium", j({"clarify": None, "steps": [{"text": "Draft the message", "done_when": "drafted"},
                                                                {"text": "Check it", "done_when": "checked"}]})),
    completion("gemini-4-helium", tool_calls=[("laptop_info", j({"section": "storage"}))]),
    completion("gemini-4-helium", "I drafted it for Tunde."),
])
checker2 = make_brain("main~h", "gemini", "gemini-4-hydrogen", [
    completion("gemini-4-hydrogen", j({"ok": True, "problems": "", "steps": []}))])
router2 = BrainRouter([main2, checker2], FakeWatcher())
router2.band = 0
asked = []
ctx2 = ToolContext(cfg=cfg, memory=mem, router=router2, watcher=FakeWatcher(), confirm=lambda q: False)
ctx2.extra["ask_user"] = lambda q, choices: asked.append(q) or "Tunde"
agent2 = Agent(cfg, router2, mem, ctx2, FakeWatcher())
reply2 = agent2.handle("Write a short thank-you message, then save it and send it to my colleague")
check("the question was asked", asked == ["Who should I send it to?"], str(asked))
check("re-planned with the answer", "The user answered: Tunde" in main2.client.calls[1]["messages"][1]["content"])
check("the executor got the answer", "Tunde" in json.dumps(main2.client.calls[2]["messages"]))
stopped = ToolContext(cfg=cfg, memory=mem, router=None, confirm=lambda q: False)
check("ask_user without a panel: use a default", "sensible default" in
      toolreg.run_tool("ask_user", {"question": "Which one?"}, stopped))

print("resume after a restart")
db3 = TaskDB()
t3 = db3.new_task("Organise my downloads folder into subfolders by file type, then report what moved")
db3.set_plan(t3, [{"text": "List the files", "done_when": "listed"}, {"text": "Move them", "done_when": "moved"},
                  {"text": "Report", "done_when": "reported"}])
db3.set_step(t3, 1, "done", "42 files")
db3.add_action(t3, "list_folder", {"path": "~/Downloads"}, "read", "ok", "42 files", 0.1, 1)
cut = db3.mark_interrupted()
check("running task marked interrupted at start-up", [t["id"] for t in cut] == [t3])
check("it is resumable", db3.resumable()["id"] == t3)
main3 = make_brain("main", "gemini", "gemini-4-helium", [
    completion("gemini-4-helium", tool_calls=[("laptop_info", j({"section": "storage"})),
                                              ("step", j({"number": 2, "status": "done", "note": "moved"})),
                                              ("step", j({"number": 3, "status": "done", "note": "reported"}))]),
    completion("gemini-4-helium", "All sorted: 42 files moved into 5 folders."),
])
checker3 = make_brain("main~h", "gemini", "gemini-4-hydrogen", [
    completion("gemini-4-hydrogen", j({"ok": True, "problems": "", "steps": []}))])
router3 = BrainRouter([main3, checker3], FakeWatcher())
router3.band = 0
ctx3 = ToolContext(cfg=cfg, memory=mem, router=router3, watcher=FakeWatcher(), confirm=lambda q: False)
ctx3.extra["taskdb"] = db3
agent3 = Agent(cfg, router3, mem, ctx3, FakeWatcher())
reply3 = agent3.handle("continue")
first = json.dumps(main3.client.calls[0]["messages"])
check("same task picked up", agent3.task_id == t3)
check("resume brief has the plan and done actions", "Resuming an interrupted task" in first and "42 files" in first)
check("no new plan was made (no planner call)", "Tools available" not in first)
check("task finished", db3.task(t3)["status"] == "done" and [s["status"] for s in db3.steps(t3)] == ["done"] * 3)

print("made-up reports (each one really happened on 2026-12-23)")
liar = make_brain("main", "gemini", "gemini-4-helium", [completion("gemini-4-helium", "Done! I've opened it and made it bold.")])
honest = make_brain("main~h", "gemini", "gemini-4-hydrogen", [
    completion("gemini-4-hydrogen", tool_calls=[("laptop_info", j({"section": "storage"}))]),
    completion("gemini-4-hydrogen", "It has plenty of space.")])
r4 = BrainRouter([liar, honest], FakeWatcher())
r4.band = 0
a4 = Agent(cfg, r4, mem, ToolContext(cfg=cfg, memory=mem, router=r4, watcher=FakeWatcher(), confirm=lambda q: False), FakeWatcher())
said = a4.handle("make the title bold for me")
check("a report without any action is thrown out and another model does the job", said == "It has plenty of space.", said)
act = lambda tool, args, res="", st="ok": {"tool": tool, "args": j(args), "status": st, "result": res}  # noqa: E731
home = act("browser", {"action": "open"}, "Page: Shelfmate\nURL: https://shelfmate-app.vercel.app/\n\nText:")
facts = lambda req, acts, ans: orch.plain_facts(req, acts, ans)[1]  # noqa: E731
check("'click it' without a click", "no click was ever made" in facts("open the site and click Browse courses", [home], "Done."))
check("a page it never visited", "never there" in facts(
    "open the site", [home], "It took me to https://shelfmate-app.vercel.app/oau."))
check("right-click asked, folder made another way", "right-click" in facts(
    "right-click the desktop, choose New, Folder", [act("run_powershell", {"command": "New-Item x"})], "Done."))
check("a right-click inside a `do` counts", not facts("right-click the number", [
    act("computer", {"action": "do", "steps": "[{'action': 'right_click', 'x': 5, 'y': 5}]"})], "The menu shows Cut."))
check("honest work passes", not facts("open the site and click Browse courses", [
    home, act("browser", {"action": "click", "target": "Browse courses"},
              "[Page changed: https://shelfmate-app.vercel.app/ -> https://shelfmate-app.vercel.app/oau]\nPage: x")],
    "It took me to https://shelfmate-app.vercel.app/oau."))

print("lessons apply only where they fit")
from jarvis import lessons  # noqa: E402
lessons.add("always tell me how many tests passed after coding", "told")
lessons.add("always answer me in British English", "told")
lessons.add("never draw on my gold chart without asking", "told")
desk = lessons.for_prompt({"desktop"})
check("a coding rule isn't shown for desktop work", "tests passed" not in desk and "British" in desk)
check("a trading rule isn't shown for desktop work", "gold chart" not in desk)
check("the coding rule is shown for coding work", "tests passed" in lessons.for_prompt({"coding"}))

print()
print("All checks passed." if not FAILS else f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
sys.exit(1 if FAILS else 0)
