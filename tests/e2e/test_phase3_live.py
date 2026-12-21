"""Phase 3, live: Junior (model-driven) fills a web form in its own browser through the accessibility snapshot.
Needs Junior running.  Run:  .venv\\Scripts\\python tests\\e2e\\test_phase3_live.py"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from junior_socket import Report, last_reply, send, status, tasks, wait_idle  # noqa: E402

r = Report("Phase 3 live checks")
page = (Path(__file__).resolve().parents[1] / "web_fixture.html").as_uri()
wait_idle(120)
send(f"ask In your browser open {page} . Close the welcome box, put Ada Lovelace in the name box, choose "
     "Deep Blue as the colour, click Go and tell me exactly what the page says under the buttons.")
answered, end = [], time.time() + 420
time.sleep(3)
while time.time() < end:
    s = status()
    pend = json.loads(send("pending") or "[]")
    if pend:
        # typing into the page is allowed; anything else (send / buy / submit) is refused
        q = pend[0]["question"]
        answer = "yes" if q.startswith("Type ") else "no"
        send(f"answer {answer}")
        answered.append((q[:80], answer))
    elif not s["busy"] and s["queued_jobs"] == 0:
        break
    time.sleep(1.0)
t = tasks(1)[0]
tools = [(a["tool"], a["args"][:90]) for a in t["actions"]]
for x in tools:
    print("   ", x)
reply = last_reply()
print("   permission prompts:", answered)
print("   reply:", reply[:300].replace("\n", " "))
r.check("the page's own result is reported", "Clicked go: Ada Lovelace" in reply, reply[:200])
r.check("task finished", t["status"] == "done", t["status"])

# the Playwright layer inside the running Junior (its browser lives on the chat panel's UI thread)
send("ask Take an accessibility snapshot of the page in your browser and tell me the ref of the Place order "
     "button. Don't click anything.")
wait_idle(300)
t2 = tasks(1)[0]
snaps = [a for a in t2["actions"] if a["tool"] == "browser" and '"snapshot"' in a["args"]]
reply2 = last_reply()
print("   reply:", reply2[:200].replace("\n", " "))
r.check("snapshot works inside Junior", snaps and snaps[0]["status"] == "ok", snaps[:1])
r.check("it names a ref", bool(__import__("re").search(r"\be\d+\b", reply2)), reply2[:150])
r.check("nothing was clicked", not any('"click"' in a["args"] for a in t2["actions"]))
sys.exit(r.done())
