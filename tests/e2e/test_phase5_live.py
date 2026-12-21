"""Phase 5, live: Junior (model-driven) builds a small Python project the professional way: it shows the plan
(structure, dependencies, commands) and waits for the go-ahead, writes code and tests, runs code_check until PASS,
and only reports what the check showed.  Needs Junior running.
Run:  .venv\\Scripts\\python tests\\e2e\\test_phase5_live.py"""
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from junior_socket import Report, last_reply, send, status, tasks, wait_idle  # noqa: E402

r = Report("Phase 5 live checks")
proj = Path.home() / "Documents" / "Code" / "phase5demo"
if proj.exists():      # this test's own project from a previous run (git marks its objects read-only)
    import os
    import stat
    shutil.rmtree(proj, onexc=lambda fn, p, e: (os.chmod(p, stat.S_IWRITE), fn(p)))
wait_idle(120)
send("ask Build me a small Python project called phase5demo in my Code folder: a module wordtools.py with "
     "reverse_words(text), which returns the words in reverse order (\"a b c\" gives \"c b a\"), and "
     "count_vowels(text), plus a command-line main.py, plus unit tests. Make sure it works.")
plan_seen, answered = "", False
end = time.time() + 900
while time.time() < end:
    time.sleep(3)
    q = json.loads(send("question") or "null")
    if q and not answered:
        plan_seen = q["question"]
        print("   plan card:", plan_seen[:400].replace("\n", " | "))
        send("ask Go ahead")
        answered = True
        continue
    if q and answered:      # a second question (e.g. a revised plan): approve again
        send("ask Go ahead")
        continue
    s = status()
    if not s.get("busy") and not s.get("queued_jobs") and answered:
        break
    if not s.get("busy") and not s.get("queued_jobs") and time.time() > end - 840:
        break
wait_idle(60)
t = tasks(1)[0]
acts = t["actions"]
tools = [a["tool"] for a in acts]
print("   tools used:", ", ".join(tools))
r.check("it showed the plan first (structure, dependencies, commands)",
        "Structure:" in plan_seen and "Dependencies:" in plan_seen, plan_seen[:200] or "no plan card")
first_plan = next((i for i, a in enumerate(acts) if a["tool"] == "code_proposal"), None)
early = [a for a in acts[:first_plan or len(acts)] if a["tool"] == "write_file" and a["status"] == "ok"
         and a["args"].count(".py") and "phase5demo" in a["args"]]
r.check("the plan came before the build (at most 2 files first, the rule's allowance)",
        first_plan is not None and len(early) <= 2, f"plan at action {first_plan}, {len(early)} files before it")
checks = [a["result"][:4] for a in acts if a["tool"] == "code_check"]
r.check("it ran code_check and finished on PASS", checks and checks[-1] == "PASS", checks)
r.check("the project exists with code and tests", (proj / "wordtools.py").exists() and
        any(p.name.startswith("test") for p in proj.rglob("*.py")), str(list(proj.glob("*"))) if proj.exists() else "")
import subprocess  # noqa: E402
py = proj / ".venv" / "Scripts" / "python.exe"
py = str(py) if py.exists() else sys.executable
run = subprocess.run([py, "-c", "import wordtools as w; print(w.reverse_words('a b c'), w.count_vowels('Education'))"],
                     cwd=proj, capture_output=True, text=True, timeout=60) if proj.exists() else None
r.check("independently: the functions really work", run is not None and run.stdout.split()[:3] == ["c", "b", "a"]
        and run.stdout.split()[-1] == "5", (run.stdout + run.stderr)[:300] if run else "no project")
reply = last_reply()
print("   reply:", reply[:300].replace("\n", " "))
r.check("the answer doesn't claim an unchecked result", "Not confirmed" not in reply and t["status"] == "done",
        f"{t['status']}")
sys.exit(r.done())
