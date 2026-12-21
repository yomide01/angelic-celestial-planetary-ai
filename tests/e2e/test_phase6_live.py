"""Phase 6, live: Junior (model-driven) sets a reminder and an alarm from plain words; they fire on time (panel,
Windows notification, speech); the alarm rings until "stop", and "stop" silences only the alarm; snooze works;
Junior lists what's running.  Needs Junior running.  It pops two Windows notifications and rings briefly.
Run:  .venv\\Scripts\\python tests\\e2e\\test_phase6_live.py"""
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from junior_socket import Report, last_reply, send, tasks, wait_idle  # noqa: E402

LOG = Path(__file__).resolve().parents[2] / "data" / "hud.log"
r = Report("Phase 6 live checks")


def log_since(pos: int) -> str:
    with open(LOG, "rb") as f:
        f.seek(pos)
        return f.read().decode("utf-8", "replace")


wait_idle(120)
start = LOG.stat().st_size
send("ask Remind me in 2 minutes to stretch my legs, and set an alarm in 3 minutes called phase six alarm.")
wait_idle(300)
t = tasks(1)[0]
adds = [a for a in t["actions"] if a["tool"] == "reminder" and a["status"] == "ok" and '"add"' in a["args"]]
print("   reply:", last_reply()[:200].replace("\n", " "))
r.check("it set both with the reminder tool", len(adds) >= 2, [a["args"][:120] for a in adds])
send("ask What reminders and alarms do I have?")
wait_idle(200)
r.check("it can list them", "stretch" in last_reply().lower() and "alarm" in last_reply().lower(), last_reply()[:300])

deadline = time.time() + 200
while time.time() < deadline and not re.search(r"reminder \d+: .*stretch", log_since(start), re.I):
    time.sleep(2)
r.check("the reminder went off on time", re.search(r"reminder \d+: .*stretch", log_since(start), re.I) is not None)

while time.time() < deadline + 120 and not re.search(r"alarm \d+: .*phase six", log_since(start), re.I):
    time.sleep(1)
fired = re.search(r"alarm \d+: .*phase six", log_since(start), re.I) is not None
r.check("the alarm went off", fired)
time.sleep(6)
ringing = "alarm stopped" not in log_since(start) and "alarm rang out" not in log_since(start)
r.check("it keeps ringing until told", ringing)
send("ask stop")
time.sleep(3)
r.check("'stop' silences it", "alarm stopped" in log_since(start))
send("ask snooze for 1 minute")
time.sleep(3)
r.check("snooze works right after", "Snoozed for 1 minutes" in last_reply() or "Snoozed" in last_reply(),
        last_reply()[:200])
t0 = time.time()
while time.time() < t0 + 100 and len(re.findall(r"alarm \d+: .*phase six", log_since(start), re.I)) < 2:
    time.sleep(1)
r.check("the snoozed alarm comes back", len(re.findall(r"alarm \d+: .*phase six", log_since(start), re.I)) >= 2)
time.sleep(3)
send("stop")       # same as Esc
time.sleep(2)
r.check("Esc silences it too", log_since(start).count("alarm stopped") >= 2)

wait_idle(60)
send("ask Which programs are using the most memory right now? Just the top 3.")
wait_idle(240)
t = tasks(1)[0]
r.check("it checks running programs with a real tool (processes, or laptop_info processes)",
        any(a["tool"] == "processes" or (a["tool"] == "laptop_info" and "processes" in a["args"])
            for a in t["actions"]), [a["tool"] for a in t["actions"]])
print("   reply:", last_reply()[:240].replace("\n", " "))
sys.exit(r.done())
