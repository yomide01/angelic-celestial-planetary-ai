"""Phase 1, live: a multi-step task is planned, executed, verified and reported per step; a clarifying question
pauses the task until answered; a restart mid-task resumes from the database.
Needs Junior running.  Run:  .venv\\Scripts\\python tests\\e2e\\test_phase1_live.py [1|2|3]"""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from junior_socket import Report, last_reply, send, status, tasks, wait_for, wait_idle  # noqa: E402

LNK = Path.home() / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup/AAT Junior.lnk"
BASE = Path.home() / "Documents" / "junior_e2e"
r = Report("Phase 1 live checks")


def latest():
    return tasks(1)[0]


def task_by_id(tid):
    return next(x for x in tasks(10) if x["id"] == tid)


def new_task_id(before: int, timeout=60):
    return wait_for(lambda: latest()["id"] if latest()["id"] > before else None, timeout=timeout, every=0.3)


def plan_execute_verify():
    send(f"ask Create a folder called {BASE.name} in my Documents folder, then write a file plan_test.txt in it "
         f"containing exactly: phase one works. Then read the file back to check it.")
    wait_idle(300)
    t = latest()
    f = BASE / "plan_test.txt"
    r.check("a plan was made", len(t["steps"]) >= 2, f"{len(t['steps'])} steps")
    r.check("the file exists with the right text", f.exists() and "phase one works" in f.read_text(errors="replace"))
    r.check("every step reported done", all(s["status"] == "done" for s in t["steps"]),
            json.dumps([(s["idx"], s["status"], s["note"]) for s in t["steps"]]))
    r.check("the result was verified", t["verified"] == "ok", t["verified"])
    r.check("task finished as done", t["status"] == "done", t["status"])
    print("   reply:", last_reply()[:200].replace("\n", " "))


def clarifying_question():
    BASE.mkdir(parents=True, exist_ok=True)
    send(f"ask Write a short note into a new file note.txt in {BASE}, then read it back to check. Ask me first what "
         f"the note should say.")
    q = wait_for(lambda: json.loads(send("question")), timeout=200)
    r.check("Junior asked a question and is waiting", bool(q), str(q))
    if not q:
        return
    r.check("state shows it's waiting for me", status()["state"] == "asking", status()["state"])
    r.check("task is marked waiting for the user", latest()["status"] == "waiting_user", latest()["status"])
    send("ask The note should say: answered by voice of the user")
    wait_idle(300)
    n = BASE / "note.txt"
    r.check("the answer was used", n.exists() and "answered by voice of the user" in n.read_text(errors="replace"),
            n.read_text(errors="replace") if n.exists() else "no file")
    r.check("task finished", latest()["status"] == "done", latest()["status"])


def junior_processes() -> int:
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "(Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | Where-Object "
                          "{ $_.CommandLine -like '*jarvis.hud*' } | Measure-Object).Count"],
                         capture_output=True, text=True).stdout.strip()
    return int(out or 0)


def restart_and_resume():
    BASE.mkdir(parents=True, exist_ok=True)
    for p in BASE.glob("?.txt"):
        p.unlink()
    before = latest()["id"]
    send(f"ask In {BASE}, create three files one at a time, a.txt then b.txt then c.txt, each containing just its "
         f"own letter. After that, list the folder to check all three are there.")
    tid = new_task_id(before)
    r.check("a new task started", bool(tid))
    first = wait_for(lambda: any(a["tool"] == "write_file" and a["status"] == "ok"
                                 for a in task_by_id(tid)["actions"]), timeout=240, every=0.3)
    r.check("it got going (first file written)", bool(first))
    try:
        send("quit")
    except Exception:
        pass
    r.check("Junior really stopped", bool(wait_for(lambda: junior_processes() == 0, timeout=30)))
    subprocess.run(["explorer.exe", str(LNK)])

    def up():
        try:
            return status()
        except Exception:
            return None
    r.check("Junior came back after the restart", bool(wait_for(up, timeout=90, every=1)))
    time.sleep(3)
    t = task_by_id(tid)
    r.check("the cut-off task is marked interrupted", t["status"] == "interrupted", t["status"])
    done_before = [a["args"] for a in t["actions"] if a["tool"] == "write_file" and a["status"] == "ok"]
    wait_idle(120)
    send("ask continue")
    wait_idle(300)
    t = task_by_id(tid)
    r.check("the same task was resumed and finished", t["status"] == "done", t["status"])
    files = sorted(p.name for p in BASE.glob("?.txt"))
    r.check("all three files exist", files == ["a.txt", "b.txt", "c.txt"], str(files))
    writes = [a["args"] for a in t["actions"] if a["tool"] == "write_file" and a["status"] == "ok"]
    redone = [w for w in done_before if writes.count(w) > 1]
    r.check("files written before the restart weren't written again", not redone,
            f"{len(done_before)} before, {len(writes)} total")
    print("   reply:", last_reply()[:200].replace("\n", " "))


ONLY = sys.argv[1] if len(sys.argv) > 1 else ""
wait_idle(120)
if ONLY in ("", "1"):
    shutil.rmtree(BASE, ignore_errors=True)
    plan_execute_verify()
if ONLY in ("", "2"):
    clarifying_question()
if ONLY in ("", "3"):
    restart_and_resume()
shutil.rmtree(BASE, ignore_errors=True)
sys.exit(r.done())
