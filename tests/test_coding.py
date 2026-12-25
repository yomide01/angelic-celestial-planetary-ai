"""Phase 5 checks: the coding workflow (plan first, check before done) and the VS Code bridge.

Projects are made in a throw-away Code folder. The agent part uses a fake AI provider. The VS Code part opens a
real VS Code window on a temp project (only with --desktop) and closes it afterwards.
Run:  .venv\\Scripts\\python tests\\test_coding.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_code_test_")

from test_offline import FakeWatcher, completion, make_brain  # noqa: E402

from jarvis import tools as toolreg  # noqa: E402
from jarvis.agent import Agent  # noqa: E402
from jarvis.brains import BrainRouter  # noqa: E402
from jarvis.config import DATA, load_config  # noqa: E402
from jarvis.core import orchestrator as orch  # noqa: E402
from jarvis.memory import Memory  # noqa: E402
from jarvis.tools import ToolContext  # noqa: E402
from jarvis.tools import coding  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok  " if ok else "  FAIL ") + name + (f"   ({str(detail)[:500]})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def j(o):
    return json.dumps(o)


toolreg.load_builtin_tools()
coding.CODE = Path(tempfile.mkdtemp(prefix="junior_Code_"))
cfg = load_config()
cfg["orchestrator"] = {"plan": False, "verify": False}
cfg["policy"] = {"ask_for": ["destructive", "external", "financial"], "workspace": str(coding.CODE), "approve_coding_plans": True}
mem = Memory(DATA / "code_mem.db")
answers = []


def new_ctx(router=None, ask=None):
    c = ToolContext(cfg=cfg, memory=mem, router=router, watcher=FakeWatcher(), confirm=lambda q: True)
    if ask:
        c.extra["ask_user"] = ask
    from jarvis.core.tasks_db import TaskDB
    c.extra["taskdb"] = TaskDB()
    c.extra["task_id"] = c.extra["taskdb"].new_task("test")
    return c


ctx = new_ctx()


def run(tool, **a):
    return toolreg.run_tool(tool, a, ctx)


print("code_check: compile, test, report")
calc = coding.CODE / "calc"
calc.mkdir()
(calc / "calc.py").write_text("def add(a, b):\n    return a + b\n\ndef half(x)\n    return x / 2\n", encoding="utf-8")
res = run("code_check", project="calc")
check("a syntax error fails, with the file and line", res.startswith("FAIL") and "calc.py" in res and "line 4" in res,
      res)
(calc / "calc.py").write_text("def add(a, b):\n    return a + b\n\n\ndef half(x):\n    return x / 2\n", encoding="utf-8")
res = run("code_check", project="calc")
check("no tests: passes the compile, but says tests didn't run", res.startswith("PASS") and "no test files" in res
      and "couldn't run" in res, res)
(calc / "test_calc.py").write_text("import unittest\nfrom calc import add, half\n\n\nclass T(unittest.TestCase):\n"
                                   "    def test_add(self):\n        self.assertEqual(add(2, 2), 5)\n\n"
                                   "    def test_half(self):\n        self.assertEqual(half(4), 2)\n", encoding="utf-8")
res = run("code_check", project="calc")
check("a failing test fails the check, with the assertion", res.startswith("FAIL") and "5" in res and "tests" in res,
      res)
(calc / "test_calc.py").write_text((calc / "test_calc.py").read_text().replace("5)", "4)"), encoding="utf-8")
res = run("code_check", project="calc")
check("fixed: PASS", res.startswith("PASS") and "[ok  ] tests" in res, res)
web = coding.CODE / "site"
web.mkdir()
(web / "app.js").write_text("function go( {\n  return 1;\n}\n", encoding="utf-8")
res = run("code_check", project="site")
check("JavaScript syntax errors are caught too", res.startswith("FAIL") and "app.js" in res, res)

print("show the plan before building")
ctx = new_ctx()
for i, name in enumerate(["a.py", "b.py"]):
    run("write_file", path=str(coding.CODE / "todo" / name), content=f"X = {i}\n")
res = run("write_file", path=str(coding.CODE / "todo" / "c.py"), content="X = 3\n")
check("a 3rd new file without a plan is held back", res.startswith("Not run") and "code_proposal" in res, res)
res = run("write_file", path=str(coding.CODE / "todo" / "a.py"), content="X = 10\n")
check("editing an existing file is never held back", not res.startswith("Not run"), res)
res = run("install", manager="pip", package="requests", project="todo")
check("installing dependencies mid-build needs the plan too", res.startswith("Not run"), res)
asked = []
ctx.extra["ask_user"] = lambda q, choices: asked.append(q) or "Go ahead"
res = run("code_proposal", project="todo", summary="a to-do list app",
          structure="todo.py - the app\nstore.py - saving to JSON\ntest_todo.py - tests",
          dependencies="none (standard library)", commands="python todo.py\npython -m unittest")
check("the plan is shown to the user (structure, dependencies, commands)",
      asked and "Structure:" in asked[0] and "Dependencies:" in asked[0] and "Commands:" in asked[0], asked)
check("'Go ahead' approves it", res.startswith("Approved"), res)
res = run("write_file", path=str(coding.CODE / "todo" / "c.py"), content="X = 3\n")
check("after the go-ahead, building continues", not res.startswith("Not run"), res)
ctx2 = new_ctx(ask=lambda q, choices: "Use SQLite instead of JSON")
res = toolreg.run_tool("code_proposal", {"project": "todo2", "structure": "x"}, ctx2)
check("asking for changes sends it back to revise", res.startswith("The user wants changes") and "SQLite" in res, res)

print("not done until the check passes (agent)")
proj = coding.CODE / "greet"
proj.mkdir()
main_py = str(proj / "greet.py")
brain = make_brain("main", "gemini", "gemini-4-helium", [
    completion("gemini-4-helium", tool_calls=[("write_file", j({"path": main_py,
                                                                 "content": "def hi(n)\n    return 'hi ' + n\n"}))]),
    completion("gemini-4-helium", "Done! greet.py works."),
    completion("gemini-4-helium", tool_calls=[("code_check", j({"project": "greet"}))]),
    completion("gemini-4-helium", tool_calls=[("write_file", j({"path": main_py,
                                                                 "content": "def hi(n):\n    return 'hi ' + n\n"}))]),
    completion("gemini-4-helium", tool_calls=[("code_check", j({"project": "greet"}))]),
    completion("gemini-4-helium", "Done: greet.py compiles (code_check PASS; no tests yet)."),
])
actx = new_ctx(router=BrainRouter([brain], FakeWatcher()))
agent = Agent(cfg, actx.router, mem, actx, FakeWatcher())
reply = agent.handle("write a greet function in my greet project")
calls = brain.client.calls
check("'done' without a check was sent back", any("haven't run code_check" in json.dumps(c["messages"])
                                                  for c in calls))
acts = agent.db.actions(agent.task_id)
checks = [a["result"][:4] for a in acts if a["tool"] == "code_check"]
check("it checked, fixed the failure and checked again", checks == ["FAIL", "PASS"], checks)
check("the final answer reports the real check", "PASS" in reply and "Not confirmed" not in reply, reply)
check("nothing left unchecked", orch.code_unchecked(acts) == [])

lazy = make_brain("main", "gemini", "gemini-4-helium", [
    completion("gemini-4-helium", tool_calls=[("write_file", j({"path": str(proj / "more.py"), "content": "X = 1\n"}))]),
    completion("gemini-4-helium", "Done!"), completion("gemini-4-helium", "Done!"), completion("gemini-4-helium", "Done!"),
])
lctx = new_ctx(router=BrainRouter([lazy], FakeWatcher()))
reply = Agent(cfg, lctx.router, mem, lctx, FakeWatcher()).handle("add more.py to greet")
check("a model that never checks can't claim it works", "Not confirmed" in reply and "greet" in reply, reply)

print("VS Code (the Junior extension)")
if "--desktop" not in sys.argv:
    print("  --  skipped (--no-ide)")
else:
    from jarvis.env import desktop, ide
    ts = coding.CODE / "tsdemo"
    ts.mkdir()
    bad = ts / "main.ts"
    # a syntax error: reported even in VS Code's Restricted Mode (type errors need a trusted folder)
    bad.write_text("const total: number = (5;\nexport { total };\n", encoding="utf-8")
    ctx = new_ctx()
    t0 = time.time()
    res = run("ide", action="info", project="tsdemo")
    check("opens the project in VS Code and connects", "folders:" in res and str(ts).lower() in res.lower(),
          res)
    print(f"   (connected in {time.time() - t0:.1f}s)")
    res = run("ide", action="problems", project="tsdemo", path="main.ts")
    if "Restricted Mode" in res and res.startswith("No problems"):
        # Known limit, not hidden: in an untrusted folder VS Code may not start its TypeScript checker at all
        # (seen here on VS Code 1.150). The bridge works; VS Code reported nothing. code_check doesn't rely on it.
        print("  WARN VS Code reported no problems: the folder is in Restricted Mode and its TypeScript checker "
              "didn't run (trust the folder in VS Code for language-server errors)")
        check("the Problems reply says the folder is in Restricted Mode", "Restricted Mode" in res, res)
    else:
        check("reads the Problems list from the language server", "error" in res and "main.ts:1" in res, res)
    res = run("ide", action="edit", project="tsdemo", path="main.ts", find="(5;", replace="5;")
    check("edits through VS Code and the change is on disk", "new text is in the file" in res
          and "= 5;" in bad.read_text(), res)
    time.sleep(1.5)
    res = run("ide", action="problems", project="tsdemo", path="main.ts")
    check("the error is gone after the fix", res.startswith("No problems"), res)
    res = run("ide", action="open", project="tsdemo", path="main.ts", line=2)
    check("opens a file at a line for the user", "line 2" in res, res)
    res = run("code_check", project="tsdemo")
    check("code_check includes VS Code's Problems list", "VS Code problems" in res, res)
    w = ide.find(ts)
    for win in desktop.windows():
        if "tsdemo" in win.title and "Visual Studio Code" in win.title:
            desktop.window_action(win, "close")
    time.sleep(2)
    check("the test's VS Code window is closed again", not any("tsdemo" in x.title for x in desktop.windows()))

print()
print("All checks passed." if not FAILS else f"{len(FAILS)} FAILED: " + ", ".join(FAILS))
os._exit(1 if FAILS else 0)
