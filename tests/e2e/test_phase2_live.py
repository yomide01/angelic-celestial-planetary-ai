"""Phase 2, live: Junior itself (model-driven) operates Notepad through its controls and verifies the result.
Needs Junior running.  Run:  .venv\\Scripts\\python tests\\e2e\\test_phase2_live.py"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from junior_socket import Report, last_reply, send, tasks, wait_idle  # noqa: E402

r = Report("Phase 2 live checks")
target = Path.home() / "Documents" / "phase2_live.txt"
target.unlink(missing_ok=True)
before = {int(x) for x in subprocess.run(["powershell", "-NoProfile", "-Command",
                                          "(Get-Process notepad -ErrorAction SilentlyContinue).Id"],
                                         capture_output=True, text=True).stdout.split()}
wait_idle(120)
send("ask Open Notepad, type: Junior phase two works. Then save it as phase2_live.txt in my Documents folder "
     "and check that the file exists.")
wait_idle(420)
t = tasks(1)[0]
tools = [a["tool"] for a in t["actions"]]
print("   tools used:", ", ".join(tools))
r.check("the file exists with the text", target.exists() and "Junior phase two works" in target.read_text(
    encoding="utf-8", errors="replace"), target.read_text(errors="replace") if target.exists() else "no file")
r.check("it worked through the app's controls (ui_tree/ui_act)", "ui_act" in tools and "ui_tree" in tools)
blind = [a for a in t["actions"] if a["tool"] == "mouse_keyboard" and a["status"] == "ok"
         and any(k in a["args"] for k in ('"click"', '"double_click"', '"right_click"'))]
r.check("no blind pixel clicks", not blind, str(blind)[:300])
r.check("task finished and verified", t["status"] == "done", f"{t['status']} / {t['verified']}")
print("   reply:", last_reply()[:240].replace("\n", " "))
print("   steps:", json.dumps([(s["idx"], s["status"]) for s in t["steps"]]))
after = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-Process notepad -ErrorAction SilentlyContinue).Id"],
                       capture_output=True, text=True).stdout.split()
for pid in after:                    # close only the Notepad that this test made Junior open
    if int(pid) not in before:
        subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True)
target.unlink(missing_ok=True)
sys.exit(r.done())
