"""Phase 4 checks (offline): speech detection, barge-in, "wait" / "go on", and the stop report.

Real audio frames go through Junior's ears (Listener) exactly as the microphone delivers them; the chat panel,
the voiceprint and speech-to-text are stand-ins so the result doesn't depend on who is in the room. The agent
parts use a fake AI provider.   Run:  .venv\\Scripts\\python tests\\test_voice.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_voice_test_")

import numpy as np  # noqa: E402
from test_offline import FakeWatcher, completion, make_brain  # noqa: E402

from jarvis import tools as toolreg  # noqa: E402
from jarvis.agent import Agent  # noqa: E402
from jarvis.brains import BrainRouter  # noqa: E402
from jarvis.config import DATA, load_config  # noqa: E402
from jarvis.core import orchestrator as orch  # noqa: E402
from jarvis.core import runtime  # noqa: E402
from jarvis.hud import vad as vadmod  # noqa: E402
from jarvis.hud.app import GO_ON, STOP_NOW, WAIT_NOW  # noqa: E402
from jarvis.hud.listen import FRAME, Listener  # noqa: E402
from jarvis.memory import Memory  # noqa: E402
from jarvis.tools import ToolContext  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok  " if ok else "  FAIL ") + name + (f"   ({str(detail)[:300]})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def wait_until(pred, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


with wave.open(str(Path(__file__).parent / "fixtures" / "speech16k.wav")) as w:
    SPEECH = np.frombuffer(w.readframes(w.getnframes()), np.int16)
rng = np.random.default_rng(7)
NOISE = (rng.normal(0, 0.04, 16000 * 3) * 32768).astype(np.int16)
SILENCE = np.zeros(16000 * 3, np.int16)


def frames(audio):
    return [audio[i:i + FRAME] for i in range(0, len(audio) - FRAME + 1, FRAME)]


print("speech detection (Silero, bundled with faster-whisper)")
v = vadmod.load()
check("the model loads without downloading anything", v is not None)
v.reset()
check("noise isn't speech", max(v.feed(f) for f in frames(NOISE)) < 0.5)
v.reset()
probs = [v.feed(f) for f in frames(SPEECH)]
check("speech is speech", sum(p > 0.5 for p in probs) > len(probs) // 3, f"{sum(p > 0.5 for p in probs)}/{len(probs)}")

print("what you say mid-task")
for s in ("wait", "hold on", "hang on a second", "junior wait", "one moment please", "pause"):
    check(f"'{s}' pauses", bool(WAIT_NOW.match(s)))
for s in ("wait, use the blue one", "wait for the download then open it"):
    check(f"'{s}' is a correction, not a pause", not WAIT_NOW.match(s))
for s in ("go on", "ok carry on", "continue", "you can continue now", "keep going"):
    check(f"'{s}' carries on", bool(GO_ON.match(s)))
for s in ("stop", "cancel that", "junior stop", "never mind", "forget it"):
    check(f"'{s}' stops", bool(STOP_NOW.match(s)))


class FakeHud:
    hcfg: dict = {}

    def __init__(self):
        self.events, self.heard, self.state = [], [], "idle"

    def wake_allowed(self):
        return True

    def wake_allowed_while_speaking(self):
        return True

    def on_barge_in(self):
        self.events.append("barge-in")

    def set_state(self, s, text=None):
        self.state = s

    def level(self, v):
        pass

    def notice(self, t):
        pass

    def config_changed(self):
        pass

    def on_heard(self, text):
        self.heard.append(text)

    def on_heard_nothing(self, follow_up):
        self.heard.append("")

    def now_saying(self):
        return self.saying


class FakeVoiceID:
    def __init__(self, owner, score):
        self.owner, self.score, self.enrolled, self.prints = owner, score, True, [0, 0, 0]

    def is_owner(self, audio):
        return self.owner, self.score, None

    def learn(self, emb):
        pass


class Seg:
    def __init__(self, text):
        self.text = text


class FakeWordSpotter:          # the offline tiny Whisper that checks short words
    def __init__(self, text):
        self.text = text

    def transcribe(self, audio, **kw):
        return [Seg(self.text)], None


def ears(owner, score=None, heard="", saying="Here is the weather for today."):
    hud = FakeHud()
    hud.saying = saying
    li = Listener(hud, {"hud": {}})
    li.mic_ok, li.vad, li.vid = True, vadmod.load(), FakeVoiceID(owner, score)
    li._trigger = FakeWordSpotter(heard)
    li.transcribe = lambda audio: "stop"
    threading.Thread(target=li._barge_checker, daemon=True).start()
    return hud, li


def play(li, audio, realtime=False):
    for f in frames(audio):
        li._process(f)
        if realtime:
            time.sleep(0.005)


print("barge-in: talking over Junior")
hud, li = ears(owner=False, score=0.05, heard="Here is the weather")
li.barge()
check("while I talk, the ears listen for your voice", li.mode == "barge")
play(li, SPEECH, realtime=True)
time.sleep(0.5)
check("my own voice from the speakers doesn't interrupt me", not hud.events and li.mode == "barge", hud.events)

hud, li = ears(owner=False, score=0.05, heard="No.", saying="No problem, I have done it.")
li.barge()
play(li, SPEECH[: 16000 * 2], realtime=True)
time.sleep(0.6)
check("...not even when I say 'no' myself", not hud.events, hud.events)

hud, li = ears(owner=None, score=None, heard="Stop!")
li.barge()
play(li, SPEECH[: int(16000 * 1.2)], realtime=True)
play(li, SILENCE[:8000], realtime=True)
check("a short 'stop!' (too short for the voiceprint) interrupts", wait_until(lambda: "barge-in" in hud.events, 3),
      hud.events)

hud, li = ears(owner=True, score=0.7)
li.barge()
play(li, SPEECH[: 16000 * 2], realtime=True)
check("your voice interrupts at once", wait_until(lambda: "barge-in" in hud.events, 3), hud.events)
check("...and what you say is recorded", li.mode == "record" and li.barging)
li.resume()
check("the reply ending doesn't cut your recording off", li.mode == "record")
play(li, SPEECH[16000 * 2:])
play(li, SILENCE)
check("when you finish, it's understood as a request", wait_until(lambda: hud.heard == ["stop"], 5), hud.heard)
check("barge-in state cleared afterwards", not li.barging)

hud, li = ears(owner=True, score=0.7)
li.vid.enrolled = False
li.barge()
check("no voiceprint yet: no barge-in (my own voice could trigger it)", li.mode == "busy")

print("the ears with speech detection")
hud, li = ears(owner=True, score=0.7)
li._trigger = object()            # pretend the name-spotting model is loaded
li.wake_enabled, li.mode = True, "wake"
play(li, NOISE)
play(li, SILENCE[:16000])
check("noise never starts a phrase", li.checks.empty())
play(li, SPEECH)
play(li, SILENCE[:16000])
check("speech is sent to the name check", not li.checks.empty())

print("wait / go on / stop in the middle of a task")
toolreg.load_builtin_tools()
cfg = load_config()
cfg["orchestrator"] = {"plan": True, "verify": False, "fix_rounds": 0, "plan_without_ui": True}
tmp = Path(tempfile.mkdtemp())
cfg["policy"] = {"ask_for": ["destructive", "external", "financial"], "workspace": str(tmp)}
a_txt, b_txt = tmp / "a.txt", tmp / "b.txt"


def j(o):
    return json.dumps(o)


brain = make_brain("main", "gemini", "gemini-4-helium", [
    completion("gemini-4-helium", tool_calls=[("write_file", j({"path": str(a_txt), "content": "a"}))]),
    completion("gemini-4-helium", tool_calls=[("write_file", j({"path": str(b_txt), "content": "b"}))]),
    completion("gemini-4-helium", "Both files are written."),
])
mem = Memory(DATA / "voice_mem.db")
ctx = ToolContext(cfg=cfg, memory=mem, router=BrainRouter([brain], FakeWatcher()), watcher=FakeWatcher(),
                  confirm=lambda q: True)
agent = Agent(cfg, ctx.router, mem, ctx, FakeWatcher())
runtime.pause()                                # "wait" said just as the work starts
out = {}
th = threading.Thread(target=lambda: out.update(reply=agent.handle("write a.txt and b.txt")), daemon=True)
th.start()
time.sleep(1.5)
check("paused: nothing is done while you've said wait", not a_txt.exists() and th.is_alive())
runtime.resume()                               # "go on"
th.join(15)
check("after 'go on' it finishes the job", a_txt.exists() and b_txt.exists() and "Both files" in out.get("reply", ""),
      out)

plan = j({"clarify": None, "steps": [{"text": "Write a.txt", "done_when": "exists"},
                                     {"text": "Wait for the export", "done_when": "export done"},
                                     {"text": "Write b.txt", "done_when": "exists"}]})
a_txt.unlink()
b_txt.unlink()
brain2 = make_brain("main", "gemini", "gemini-4-helium", [
    completion("gemini-4-helium", plan),
    completion("gemini-4-helium", tool_calls=[
        ("step", j({"number": 1, "status": "running"})),
        ("write_file", j({"path": str(a_txt), "content": "a"})),
        ("step", j({"number": 1, "status": "done", "note": "written"})),
        ("step", j({"number": 2, "status": "running"})),
        ("run_powershell", j({"command": "Start-Sleep -Seconds 20", "timeout_seconds": 40}))]),
    completion("gemini-4-helium", "should never get here"),
])
ctx2 = ToolContext(cfg=cfg, memory=mem, router=BrainRouter([brain2], FakeWatcher()), watcher=FakeWatcher(),
                   confirm=lambda q: True)
started = threading.Event()
ctx2.on_tool = lambda name, args: name == "run_powershell" and started.set()
agent2 = Agent(cfg, ctx2.router, mem, ctx2, FakeWatcher())
out2 = {}
th2 = threading.Thread(target=lambda: out2.update(
    reply=agent2.handle("write a.txt, then wait for the export, then write b.txt")), daemon=True)
th2.start()
check("the long command started", started.wait(15))
time.sleep(0.8)
t0 = time.time()
agent2.cancel.set()                            # "stop"
th2.join(10)
rep = out2.get("reply", "")
print("   stop report:", rep)
check("stopped quickly", time.time() - t0 < 3, f"{time.time() - t0:.1f}s")
check("says what was finished", "Finished before you stopped me" in rep and "a.txt" in rep)
check("says what was cut off midway", "Cut off midway" in rep and "run_powershell" in rep)
check("says what never started", "Not done" in rep and "step 3" in rep and "step 2" in rep)
check("b.txt was never written", not b_txt.exists())
acts = agent2.db.actions(agent2.task_id)
check("history keeps the cut-off action as cancelled, not done",
      any(a["tool"] == "run_powershell" and a["status"] == "cancelled" for a in acts),
      [(a["tool"], a["status"]) for a in acts])
check("the task is recorded as stopped", agent2.db.task(agent2.task_id)["status"] == "cancelled")
check("stop report with no task at all", orch.stop_report(agent2.db, None) == "Okay, I stopped.")

print()
print("All checks passed." if not FAILS else f"{len(FAILS)} FAILED: " + ", ".join(FAILS))
os._exit(1 if FAILS else 0)
