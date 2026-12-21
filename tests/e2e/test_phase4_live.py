"""Phase 4, live: "wait", "go on" and "stop" in the middle of a real task, through Junior's own input path
(the same as typing in the panel or saying it). Needs Junior running.
Run:  .venv\\Scripts\\python tests\\e2e\\test_phase4_live.py"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from junior_socket import Report, last_reply, send, status, tasks, wait_for, wait_idle  # noqa: E402

r = Report("Phase 4 live checks")
out = Path.home() / "Documents" / "phase4_live.txt"
out.unlink(missing_ok=True)
wait_idle(120)
LOG = Path(__file__).resolve().parents[2] / "data" / "hud.log"
mark = LOG.stat().st_size
send("ask Run this PowerShell command: Start-Sleep -Seconds 40 . After it finishes, write the word done into "
     f"{out}")


def command_started():   # actions are recorded when they finish; the log shows a tool the moment it starts
    with open(LOG, "rb") as f:
        f.seek(mark)
        return b"tool: run_powershell" in f.read() or b"tool: run_cmd" in f.read()


r.check("the long command started", bool(wait_for(command_started, 120, 0.5)))
time.sleep(5)                      # let the command get going
send("ask wait")
time.sleep(1.5)
s = status()
r.check("'wait' pauses the task", s["state"] == "asking" and s["busy"], s["state"])
time.sleep(4)
send("ask go on")
time.sleep(1.5)
s = status()
r.check("'go on' carries on", s["state"] != "asking" and s["busy"], s["state"])
time.sleep(4)
send("ask stop")
t0 = time.time()
wait_idle(30)
stop_secs = time.time() - t0
reply = last_reply()
t = tasks(1)[0]
print("   reply:", reply[:400].replace("\n", " "))
print("   actions:", [(a["tool"], a["status"]) for a in t["actions"]])
r.check("'stop' ends it quickly", stop_secs < 8, f"{stop_secs:.1f}s")
r.check("the reply says what was cut off", "Cut off midway" in reply or "Finished before" in reply, reply[:200])
r.check("the sleeping command is recorded as cut off, not done",
        any(a["tool"] in ("run_powershell", "run_cmd") and a["status"] == "cancelled" for a in t["actions"]))
r.check("the next step never ran (no file)", not out.exists())
r.check("task recorded as stopped", t["status"] == "cancelled", t["status"])
sys.exit(r.done())
