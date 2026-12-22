"""The December upgrade, live against the running Junior (model-driven):
A. computer use: Junior opens Notepad and types into it with its own pointer and eyes
B. the alarm really RINGS (speaker level measured) until "stop"
C. a scheduled task (cron) runs by itself when due
D. MT5 by hand: Junior switches the front chart's timeframe with the mouse and reads it back (nothing that trades)
E. coding: Junior plans, builds with its coding engine (OpenCode), and finishes on a passing code_check
Run:  .venv\\Scripts\\python tests\\e2e\\test_upgrade_live.py [A B C D E]"""
import ctypes
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
ctypes.windll.shcore.SetProcessDpiAwareness(2)
from junior_socket import ROOT, Report, ask, last_reply, send, status, tasks, wait_idle  # noqa: E402

from jarvis.env import desktop  # noqa: E402

LOG = ROOT / "data" / "hud.log"
parts = set(sys.argv[1:]) or set("ABCDE")
r = Report("Upgrade live checks")


def log_size():
    return LOG.stat().st_size


def log_since(pos):
    with open(LOG, "rb") as f:
        f.seek(pos)
        return f.read().decode("utf-8", "replace")


def last_tools():
    t = tasks(1)[0]
    return t, [a["tool"] for a in t["actions"]]


wait_idle(180)

if "A" in parts:
    print("A. computer use in Notepad")
    before = {w.hwnd for w in desktop.windows() if w.process.lower() == "notepad.exe"}
    reply, secs = ask("Open Notepad, then using the screen with your own pointer, click into it and type: "
                      "Junior was here. Don't save it.", 300)
    t, tools = last_tools()
    print("   tools:", ", ".join(tools))
    print("   reply:", reply[:200])
    new = [w for w in desktop.windows() if w.process.lower() == "notepad.exe" and w.hwnd not in before]
    text = desktop.text_of(new[0]) if new else ""
    r.check("it used the computer tool (eyes + pointer)", "computer" in tools)
    r.check("the text really is in Notepad", "Junior was here" in text, text[:120] or "no new Notepad window")
    shots = [a for a in t["actions"] if a["tool"] == "computer"]
    r.check("it looked at the screen while working", any('"screenshot"' in a["args"] or "attached" in (a["result"] or "")
                                                          for a in shots))
    for w in new:
        desktop.window_action(w, "close")
        time.sleep(1)
        for d in desktop.windows():
            if d.process.lower() == "notepad.exe" and d.hwnd not in before:
                desktop.focus(d)
                from jarvis.env import computer as pc
                pc.key("alt+n")

if "B" in parts:
    print("B. alarm rings until stopped")
    from comtypes import CLSCTX_ALL
    from ctypes import POINTER, cast
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
    spk = AudioUtilities.GetSpeakers()
    meter = cast(spk._dev.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None), POINTER(IAudioMeterInformation))
    pos = log_size()
    ask("Set an alarm for 1 minute from now called upgrade check", 120)
    fired = None
    for _ in range(150):
        time.sleep(1)
        m = re.search(r"alarm (\d+): upgrade check", log_since(pos), re.I)
        if m:
            fired = time.time()
            break
    r.check("the alarm went off on time", fired is not None)
    peaks, quiet_after = [], None
    if fired:
        t_end = time.time() + 25
        while time.time() < t_end:
            peaks.append(meter.GetPeakValue())
            time.sleep(0.1)
        stopped_early = "alarm stopped" in log_since(pos) or "rang out" in log_since(pos)
        loud = sum(1 for p in peaks if p > 0.02) / max(1, len(peaks))
        r.check("it was still ringing after 25 s", not stopped_early)
        r.check("and really made sound most of that time (speaker meter)", loud > 0.5, f"{loud:.0%} of samples loud, "
                f"max {max(peaks):.2f}")
        send("ask stop")
        time.sleep(3)
        r.check("'stop' silenced it", "alarm stopped" in log_since(pos))
        time.sleep(1)
        quiet = [meter.GetPeakValue() for _ in range(10) if not time.sleep(0.1)]
        r.check("and the speakers went quiet", max(quiet) < 0.02, f"max {max(quiet):.3f}")
    wait_idle(60)

if "C" in parts:
    print("C. scheduled task (cron)")
    pos = log_size()
    reply, _ = ask("Schedule a task that runs in 2 minutes: tell me my battery percentage and whether it's "
                   "charging.", 120)
    t, tools = last_tools()
    sched = [a for a in t["actions"] if a["tool"] == "reminder"]
    r.check("it scheduled a task (kind task)", any('"task"' in a["args"] for a in sched), [a["args"] for a in sched])
    due = None
    for _ in range(200):
        time.sleep(1)
        if re.search(r"scheduled task \d+ due", log_since(pos)):
            due = True
            break
    r.check("it ran by itself when due", bool(due))
    if due:
        wait_idle(180)
        rep = last_reply()
        print("   its report:", rep[:200])
        r.check("and reported the result", "%" in rep, rep[:200])

if "D" in parts:
    print("D. MT5 by hand")
    mt5 = [w for w in desktop.windows() if w.process.lower() == "terminal64.exe"]
    if True:
        before_title = mt5[0].title if mt5 else ""
        m0 = re.search(r"\[([^,\]]+),(\w+)\]", before_title)
        target = "H4" if not m0 or m0.group(2) != "H4" else "H1"
        opener = "" if mt5 else "Open my Headway MT5 terminal yourself first (it isn't open). Then, "
        reply, _ = ask(f"{opener}In my MT5 terminal, use the mouse and your eyes: switch the front chart to the {target} "
                       "timeframe, then look at the chart and tell me which "
                       "symbol and timeframe it shows now. Don't change anything else.", 500)
        t, tools = last_tools()
        print("   tools:", ", ".join(tools))
        print("   reply:", reply[:250])
        title = next((w.title for w in desktop.windows() if w.process.lower() == "terminal64.exe"), "")
        r.check("it worked the terminal with the computer tool", "computer" in tools)
        r.check(f"the chart really is on {target} now", f",{target}]" in title, title[-40:])
        by_helper = [a for a in t["actions"] if a["tool"] == "market" and "mt5_chart" in a["args"]]
        r.check("by hand: not through the chart helper", not by_helper, [a["args"] for a in by_helper])
        r.check("no order was placed or attempted", "trade_execute" not in tools)
        refused = [a["result"][:120] for a in t["actions"] if (a["result"] or "").startswith("Refused in")]
        print("   guard refusals during the run:", refused or "none")
        if m0:       # put the user's chart back the way it was (chart helper: exact, and no mouse)
            from jarvis import mt5_bridge
            mt5_bridge.send([f"chart|{m0.group(1)}|{m0.group(2)}"])

if "E" in parts:
    print("E. coding with the coding engine")
    proj = Path.home() / "Documents" / "Code" / "upgrade_demo"
    if proj.exists():
        shutil.rmtree(proj, onexc=lambda fn, p, e: (os.chmod(p, stat.S_IWRITE), fn(p)))
    send("ask Build me a small Python project called upgrade_demo in my Code folder: textkit.py with "
         "is_palindrome(s) that ignores case, spaces and punctuation, and slugify(s) that lowercases and joins words "
         "with hyphens (\"Hello World!\" gives \"hello-world\"), plus unit tests. Make sure it works.")
    answered = 0
    end = time.time() + 1200
    while time.time() < end:
        time.sleep(3)
        q = json.loads(send("question") or "null")
        if q:
            print("   card:", q["question"][:160].replace("\n", " | "))
            send("ask Go ahead")
            answered += 1
            continue
        s = status()
        if not s.get("busy") and not s.get("queued_jobs") and answered:
            break
    wait_idle(120)
    t, tools = last_tools()
    print("   tools:", ", ".join(tools))
    checks = [a["result"][:4] for a in t["actions"] if a["tool"] == "code_check"]
    r.check("it showed the plan first", "code_proposal" in tools)
    r.check("it built with the coding engine (code_agent)", "code_agent" in tools)
    r.check("it finished on a passing code_check", bool(checks) and checks[-1] == "PASS", checks)
    py = proj / ".venv" / "Scripts" / "python.exe"
    out = subprocess.run([str(py if py.exists() else sys.executable), "-c",
                          "import textkit as t; print(t.is_palindrome('A man, a plan, a canal: Panama'), "
                          "t.slugify('Hello World!'))"], cwd=proj, capture_output=True, text=True, timeout=60)
    r.check("independently: it really works", out.stdout.strip() == "True hello-world", out.stdout + out.stderr[-300:])
    print("   reply:", last_reply()[:250])

sys.exit(r.done())
