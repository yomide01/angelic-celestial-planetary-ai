"""You talk over Junior, and your words on the screen while you say them. No microphone and no sound: his own offline voice goes
through a made-up small speaker and room into his ears, together with a second voice (the owner), noises, or a stranger, in real
time and with the real models on this laptop.   Quick checks: -m pytest -q tests\\test_barge.py
The numbers, before (the last commit) and after:   python tests\\test_barge.py over|alone|words [before]
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import threading
import time
import types
import wave
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from jarvis.config import DATA  # noqa: E402
from jarvis.hud import echo, listen  # noqa: E402
from jarvis.hud.listen import FRAME, SR, Captions, Listener  # noqa: E402

SPEAKER_MODEL = DATA / "models" / "speaker" / "wespeaker_en_voxceleb_resnet34_LM.onnx"
SAY = {"junior1": "Good evening sir. The weather in Lagos today is warm and cloudy, with a small chance of rain later tonight. I have also checked your calendar.",
       "junior2": "I found three results for you. The first one is a video about building small robots. Wait for the download to finish, and stop the player when you are done."}
OWNER = {"long": "Actually I want you to open the camera and take a picture of me, then send it to my brother before we leave the house this evening.",
         "mid": "No wait, I meant the other folder on the desktop.", "stop": "Stop!", "wait": "Junior, wait.",
         "ask": "Open my camera and take a picture of me."}
LEARN = ["My name is on the list and I will be there early in the morning with everybody.", "The food was very sweet yesterday, we should cook it again next week.",
         "Please tell me what is happening in the news today and how much the dollar is.", "I think the car needs to be washed before we travel on Friday."]
OUT, IN = 0.12, 0.10                                    # how long sound waits in the speaker's and in the microphone's buffers


def rms(x):
    return float(np.sqrt(np.mean(np.asarray(x, np.float64) ** 2)) + 1e-12)


def spoken(text: str, name: str) -> np.ndarray:
    """Windows' voices, made and kept (never played): 16 kHz for the owner, as it is really played (48 kHz) for Junior."""
    from jarvis.hud import offline_voice as ov
    folder = Path(tempfile.gettempdir()) / "junior_test_voices"
    folder.mkdir(exist_ok=True)
    path = folder / (name + "_" + re.sub(r"\W+", "", text)[:60] + ".wav")
    if not path.exists():
        x, about = ov.raw(text, name)
        assert name.lower() in about.lower(), f"this laptop has no {name}"
        x, sr = (ov.smooth(x, about), ov.SR) if name == "David" else ((ov._trim(x) * 32767).astype(np.int16), SR)
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(x.tobytes())
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16)


class Room:
    """A small speaker (no bass, loud sounds bent) and a room, block by block."""

    def __init__(self, seed: int = 1, bend: float = 4.0, fades: float = 0.25):
        rng = np.random.default_rng(seed)
        n = 4000
        h = rng.standard_normal(n) * 10 ** (-3 * np.arange(n) / SR / fades) * 0.12
        h[:30], h[30] = 0, 1.0
        H = np.fft.rfft(h) / np.sqrt(1 + (300 / np.maximum(np.fft.rfftfreq(n, 1 / SR), 1)) ** 4)
        self.h, self.bend, self.past = np.fft.irfft(H, n), bend, np.zeros(n - 1)
        self.h /= np.sqrt((self.h ** 2).sum())

    def __call__(self, x):
        x = np.tanh(x * self.bend) / self.bend if self.bend else x
        both = np.concatenate([self.past, x])
        self.past = both[len(x):]
        size = len(both) + len(self.h)
        return np.fft.irfft(np.fft.rfft(both, size) * np.fft.rfft(self.h, size), size)[len(self.h) - 1:len(self.h) - 1 + len(x)]


class Mouth(echo.Player):
    """Junior's speaker without a sound card; keeps when it was told what."""

    def __init__(self):
        super().__init__()
        self.told = []
        self.off = False

    def note(self, what):
        self.told.append((time.perf_counter(), what))

    def duck(self, on):
        super().duck(on)
        self.note("duck" if on else "unduck")

    def pause(self):
        super().pause()
        self.note("hold")

    def resume(self):
        super().resume()
        self.note("on")


class Hud:
    hcfg: dict = {}
    busy, singing, state = False, False, "idle"

    def __init__(self, speaker=None):
        self.speaker, self.words, self.states, self.heard = speaker, [], [], []

    def wake_allowed(self):
        return True

    wake_allowed_while_speaking = wake_allowed

    def now_saying(self):
        return self.saying

    saying = ""

    def on_barge_in(self):
        self.speaker.note("stop")
        self.speaker.off = True

    def set_state(self, state, text=None):
        self.states.append((time.perf_counter(), text or state))

    def on_words(self, text):
        self.words.append((time.perf_counter(), text))

    def on_heard(self, text):
        self.heard.append((time.perf_counter(), text))

    def meant_for_me(self, *a):
        return True

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None


_KEEP: dict = {}


def models():
    """The laptop's own small models, and a voiceprint of the test owner, in memory only (yours is never opened)."""
    if not _KEEP:
        from faster_whisper import WhisperModel

        from jarvis import instant, voice  # noqa: F401 - loaded beforehand, as in the app
        from jarvis.hud.voiceid import VoiceID
        _KEEP["tiny"] = WhisperModel("tiny.en", device="cpu", compute_type="int8", cpu_threads=1, download_root=str(DATA / "models"), local_files_only=True)
        vid = VoiceID(SPEAKER_MODEL, Path(tempfile.gettempdir()) / "junior_test_voices" / "nobody.npz", threshold=0.4)
        vid.learn = lambda emb: None                       # (nothing is written)
        room = Room(9, bend=0)
        vid.prints = [vid.embed((room(spoken(t, "Mark") / 32768.0) * 0.5).astype(np.float32)) for t in LEARN]
        _KEEP["vid"] = vid
    return _KEEP["tiny"], _KEEP["vid"]


def ears(module, hud):
    from jarvis.hud import vad
    tiny, vid = models()
    li = module.Listener(hud, {"hud": {"end_of_speech_seconds": 1.4}})
    li._trigger, li.vid, li.mic_ok, li.vad = tiny, vid, True, vad.load()
    module.chime = lambda up=True: None
    for what in (li._checker, li._barge_checker, li._live):
        threading.Thread(target=what, daemon=True).start()
    return li


def old():
    """The ears of the last commit."""
    src = subprocess.run(["git", "show", "HEAD:jarvis/hud/listen.py"], cwd=ROOT, capture_output=True, encoding="utf-8").stdout
    m = types.ModuleType("jarvis.hud.old_listen")
    m.__package__ = "jarvis.hud"
    sys.modules[m.__name__] = m
    exec(compile(src, "old_listen.py", "exec"), m.__dict__)
    return m


def live(module, junior: str | None, extra: np.ndarray, at: float, seconds: float, level: float = 0.03, bend: float = 4.0, mode: str = "barge", seed: int = 1,
         singing: bool = False, noise: float = 0.0015, pieces: int = 1):
    """Real time. `extra` (16 kHz, already as loud as wanted) is in the room from `at` seconds on. Returns (hud, mouth, listener, clock zero)."""
    rng, room = np.random.default_rng(seed), Room(seed, bend)
    mouth = Mouth()
    hud = Hud(mouth)
    hud.singing = singing
    li = ears(module, hud)
    pcm = spoken(SAY[junior], "David") if junior else np.zeros(0, np.int16)
    hud.saying = SAY.get(junior, "")
    more = [np.concatenate([np.zeros(4800, np.int16), p]) for p in np.array_split(pcm, pieces)]          # (sentence by sentence, each its own sound)
    fill = mouth.source(more.pop(0) if pieces > 1 else pcm, 48000) if junior else None
    scale = level / rms(Room(seed, bend)(echo.to16k(pcm, 48000))) if junior else 0
    n = int(seconds * SR) + SR
    air = np.zeros(n + SR)
    air[int(at * SR):int(at * SR) + len(extra)] += extra[:n + SR - int(at * SR)]
    out, step = np.zeros(3840, np.float32), 0
    if mode == "barge":
        li.barge()
    else:
        li.mode = "wake"
        li.keep_open()
    t0 = time.perf_counter() + 0.05
    mouth.reference.begin(t0 + OUT)
    ahead, back = int(OUT * SR), int(IN * SR)
    while step * FRAME < seconds * SR:
        time.sleep(max(0, t0 + step * FRAME / SR - time.perf_counter()))
        if fill and not mouth.off:
            if pieces > 1 and fill.state["out"] == 0:
                mouth.reference.begin(t0 + step * FRAME / SR + OUT + rng.uniform(0, 0.03))       # the clock is never quite right
            was = mouth.reference.end
            if not fill(out[:, None]):
                fill = mouth.source(more.pop(0), 48000) if pieces > 1 and more else None
            a = step * FRAME + ahead
            air[a:a + FRAME] += (room(mouth.reference.read(was, FRAME)) * scale)[:len(air[a:a + FRAME])]
        b = step * FRAME - back
        if b >= FRAME:
            mic = air[b - FRAME:b] + rng.standard_normal(FRAME) * noise
            li._process((np.clip(mic, -1, 1) * 32767).astype(np.int16))
        step += 1
    return hud, mouth, li, t0


def owner(what: str, db: float, level: float = 0.03) -> np.ndarray:
    x = Room(9, bend=0)(spoken(OWNER[what], "Mark") / 32768.0)
    return x * level * 10 ** (db / 20) / rms(x)


def stranger(db: float, level: float = 0.03) -> np.ndarray:
    """Somebody else in the room: a higher voice."""
    x = spoken(LEARN[1], "Mark") / 32768.0
    x = np.interp(np.arange(0, len(x) - 1, 1.28), np.arange(len(x)), x)
    return x * level * 10 ** (db / 20) / rms(x)


def noises(which: str) -> np.ndarray:
    rng = np.random.default_rng(5)
    x = np.zeros(SR * 5)
    if which == "typing":
        for i in range(24):
            a = int((0.2 + i * 0.19 + rng.uniform(0, .06)) * SR)
            x[a:a + 400] += rng.standard_normal(400) * np.exp(-np.arange(400) / 60) * 0.15
    elif which == "door":
        for a in (SR, SR * 3):
            t = np.arange(SR // 2) / SR
            x[a:a + SR // 2] += (np.sin(2 * np.pi * 90 * t) + rng.standard_normal(SR // 2) * 0.5) * np.exp(-t * 14) * 0.35
    elif which == "fan":
        x = np.convolve(rng.standard_normal(SR * 5), np.ones(12) / 12, "same") * 0.05
    return x


def told(mouth: Mouth, t0: float, at: float) -> dict:
    """Seconds after `at` until he is nearly silent, silent, and has stopped (heard in the room: with what still waits in the sound card)."""
    out = {}
    for t, what in mouth.told:
        out.setdefault(what, round(t - t0 - at + (OUT if what != "stop" or "hold" not in out else 0), 2))
    return out


def wrong(said: str, truth: str) -> float:
    """Word error rate."""
    a, b = (re.findall(r"[\w']+", s.lower()) for s in (said, truth))
    row = list(range(len(b) + 1))
    for i, w in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, v in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (w != v))
    return row[-1] / max(1, len(b))


# ── quick checks ──
real = pytest.mark.skipif(not SPEAKER_MODEL.exists() or sys.platform != "win32", reason="needs the laptop's own voices and models")


def test_the_reference_is_read_back_by_the_clock():
    r = echo.Reference(2)
    r.begin(100.0)
    x = np.arange(SR, dtype=np.float32) / SR
    for i in range(0, SR, 700):
        r.write(x[i:i + 700])
    assert np.allclose(r.read(100 * SR + 500, 800), x[500:1300])
    assert not r.read(99 * SR, 100).any() and not r.read(102 * SR, 100).any()


@pytest.mark.parametrize("sr", [24000, 48000, 22050, 16000])
def test_any_sound_as_the_ears_have_it(sr):
    t = np.arange(sr) / sr
    y = echo.to16k((np.sin(2 * np.pi * 440 * t) * 16000).astype(np.int16), sr)
    assert len(y) == SR and abs(rms(y) - 0.345) < 0.01
    assert abs(np.argmax(np.abs(np.fft.rfft(y))) - 440) <= 1


def test_duck_hold_and_carry_on_lose_no_word():
    p = echo.Player()
    p.reference.begin(0)
    x = (np.linspace(0.1, 0.9, 48000) * 32767).astype(np.int16)
    fill, out, got = p.source(x, 48000), np.zeros((2400, 1), np.float32), []

    def step():
        more = fill(out)
        got.append(out[:, 0].copy())
        return more
    step(), step()
    p.duck(True)
    step(), step()
    said = x[fill.state["at"] - 2400 * 1:fill.state["at"]] / 32768
    assert 0.3 < rms(got[-1]) / rms(said) < 0.5             # quieter, but never gone: it may be anybody in the room
    p.pause()
    step(), step(), step()
    place = fill.state["at"]
    assert not got[-1].any() and not got[-2].any()
    step()
    assert fill.state["at"] == place                    # the place is kept
    p.resume()
    n = len(got)
    while step():
        pass
    after = np.concatenate(got[n:])
    assert abs(after[2400] - x[place + 2400] / 32768) < 0.01 and fill.state["at"] == len(x)
    assert abs(p.reference.end - sum(map(len, got)) / 3) <= 1       # and the ears know all of it


def test_his_own_voice_is_taken_out():
    near = echo.to16k(spoken(SAY["junior1"], "David"), 48000)
    ref = echo.Reference()
    e = echo.Echo(ref)
    ref.begin(50.0)
    ref.write(near)
    delay = 3300
    mic = np.concatenate([np.zeros(delay), Room(3, bend=0)(near)]) * 0.3 + np.random.default_rng(1).standard_normal(len(near) + delay) * 1e-3
    left, was = [], []
    for i in range(0, len(mic) - FRAME, FRAME):
        f = (np.clip(mic[i:i + FRAME], -1, 1) * 32767).astype(np.int16)
        left.append(e.clean(f, 50 + (i + FRAME) / SR + (0.03 if i % 3 else 0)))
        was.append(f / 32768)
    a = 3 * SR // FRAME
    assert abs(e.shift - delay - 30) < 40 and rms(np.concatenate(was[a:a + 40])) > 7 * rms(np.concatenate(left[a:a + 40]))


def test_captions_keep_what_is_settled():
    c, asked = Captions(), []

    def words(a):
        asked.append(len(a) / SR)
        return f"w{len(a) // FRAME}."
    frames, loud = [], []
    for i in range(260):                                 # 20 seconds, a pause every 3
        frames.append(np.zeros(FRAME, np.int16))
        loud.append(i % 38 > 4)
        if i % 6 == 5:
            text = c.read(frames, loud, words)
    assert max(asked) < 9 and text.startswith("w") and len(text.split()) >= 4      # never the whole sentence again


def test_a_word_as_he_finishes_is_not_lost(monkeypatch):
    hud = Hud(types.SimpleNamespace())
    li = Listener(hud, {"hud": {}})
    li.mic_ok, li.mode = True, "barge"
    li._is_speech = lambda f, r, t: True
    for _ in range(3):
        li._process(np.full(FRAME, 900, np.int16))
    li.resume()                                          # his answer is over
    assert li.mode == "wake" and li.seg and li.seg_voiced >= 3


def test_no_reference_no_duck():
    """A speaker that can't say what it plays: the old way, only the voiceprint decides."""
    hud = Hud(types.SimpleNamespace(duck=lambda on: pytest.fail("ducked"), pause=lambda: pytest.fail("held")))
    li = Listener(hud, {"hud": {}})
    li.mode, li._is_speech = "barge", lambda f, r, t: True
    for _ in range(12):
        li._process(np.full(FRAME, 900, np.int16))
    assert li.echo is None and li.barge_q.qsize() == 1


def seen(says, owner=True, talking=True, busy=False, others=False, name_only=False):
    """What is on the screen while a phrase of a second is still being said, before it is settled whether it is for him."""
    hud = Hud(types.SimpleNamespace())
    hud.busy = busy
    li = Listener(hud, {"hud": {}})
    li.mode, li.name_only, li._trigger = "wake", name_only, types.SimpleNamespace(transcribe=lambda *a, **k: ([types.SimpleNamespace(text=says)], None))
    li.vid = types.SimpleNamespace(enrolled=True, threshold=0.4, is_owner=lambda a: (owner, 0.6 if owner else 0.15, None))
    li.convo_until = time.time() + 60 if talking else 0
    li.others_at = time.time() if others else 0
    li._is_speech = lambda f, r, t: True
    for _ in range(11):
        li._process(np.full(FRAME, 900, np.int16))
    li._live_once(Captions())
    return [w for _, w in hud.words]


@pytest.mark.parametrize("says,how,shown", [
    ("I went to the market", {}, True),                                 # we are talking: at once
    ("open the camera", {"talking": False}, True),
    ("Junior are you", {"talking": False}, True),
    ("I went to the market", {"talking": False}, False),                # your voice, but not to him as far as he can tell
    ("I went to the market", {"others": True}, False),                  # somebody else is in the room
    ("open the camera", {"owner": False}, False),                       # what others say is never put on the screen
    ("Junior open the camera", {"owner": False}, False),
    ("I went to the market", {"busy": True}, False),
    ("no wait the other", {"busy": True}, True),
    ("open the camera", {"name_only": True}, False),
])
def test_whose_words_are_shown(says, how, shown):
    assert bool(seen(says, **how)) is shown


def test_saying_it_once_is_enough():
    u = listen.unloop
    assert u("Open my camera and take a picture. Open my camera and take a picture. Open my") == "Open my camera and take a picture."
    assert u("Volume down. Volume down.") == "Volume down."
    assert u("No, no, not that one, the other one.") == "No, no, not that one, the other one."
    assert u("I want you to stop it now") == "I want you to stop it now"


def test_slow_internet_does_not_hold_the_words_back(monkeypatch):
    li = Listener(Hud(types.SimpleNamespace()), {"hud": {}})
    li._local = lambda a: "from the laptop"
    li._cloud = lambda a: pytest.fail("asked the internet twice")
    gone, li.cloud_off = {"done": threading.Event()}, time.time() + 9          # (as the failed one leaves it)
    gone["done"].set()
    assert li._exact(np.zeros(SR, np.int16), gone) == "from the laptop"
    assert li._exact(np.zeros(SR, np.int16), {"done": gone["done"], "text": "exact"}) == "exact"


@real
def test_he_never_interrupts_himself():
    hud, mouth, _, _ = live(listen, "junior2", np.zeros(1), 0, 7.5)      # he says "wait" and "stop" himself
    assert not [w for _, w in mouth.told if w in ("hold", "stop")], mouth.told


@real
def test_your_voice_stops_him():
    hud, mouth, li, t0 = live(listen, "junior1", owner("ask", 0), 3.5, 6.5)
    got = told(mouth, t0, 3.5)
    assert got.get("duck", 9) < 1.0 and got.get("stop", 9) < 2.2, got        # (heard in the room; 0.22 s of it is the sound card and the microphone)
    assert li.mode == "record" and li.barging


@real
def test_somebody_else_never_silences_him():
    hud, mouth, li, t0 = live(listen, "junior1", stranger(0), 3.5, 6.5)
    assert not [w for _, w in mouth.told if w in ("hold", "stop")], mouth.told


@real
def test_he_speaks_sentence_by_sentence():
    hud, mouth, li, t0 = live(listen, "junior1", owner("ask", 0), 5.2, 8.0, pieces=4)
    early = [w for t, w in mouth.told if t - t0 < 5.2 and w in ("hold", "stop")]
    assert not early and told(mouth, t0, 5.2).get("stop", 9) < 2.5, mouth.told


# ── the numbers ──
def report_over(module, which):
    print("talking over him: seconds until nearly silent / silent / stopped; what came of it", flush=True)
    for bend, seed, junior in ((0, 1, "junior1"), (4, 2, "junior2")) if which == "all" else ((4, 2, "junior2"),):
        for db in (-6, 0, 6):
            for what in ("ask", "stop", "mid"):
                hud, mouth, li, t0 = live(module, junior, owner(what, db), 3.5, 7.0, bend=bend, seed=seed)
                g = told(mouth, t0, 3.5)
                early = [w for t, w in mouth.told if t - t0 < 3.5 and w in ("hold", "stop")]
                print(f"  speaker bend {bend}  you {db:+d} dB  {what:5s} duck {g.get('duck', '-')}  hold {g.get('hold', '-')}  stop {g.get('stop', '-')}  {'EARLY ' + str(early) if early else ''}", flush=True)
                li.mode = "off"


def report_alone(module):
    print("nobody is talking to him: how often he went quiet (duck / hold / stop) in 8 s", flush=True)
    quiet = np.zeros(1)
    for name, extra, bend in (("himself", quiet, 0), ("himself, harsh speaker", quiet, 4), ("himself, broken speaker", quiet, 10), ("typing", noises("typing"), 4),
                              ("a door", noises("door"), 4), ("a fan", noises("fan"), 4), ("a stranger, 0 dB", stranger(0), 4)):
        hud, mouth, li, t0 = live(module, "junior2", extra, 1.5, 8.0, bend=bend, seed=3)
        n = [sum(1 for _, w in mouth.told if w == k) for k in ("duck", "hold", "stop")]
        print(f"  {name:26s} {n[0]} / {n[1]} / {n[2]}", flush=True)
        li.mode = "off"


def report_words(module):
    print("your words on the screen: first ones, how often new ones came, 'Understanding' and the exact text (seconds after you began)", flush=True)
    for what in ("ask", "mid", "long"):
        x = owner(what, 6)
        said = len(x) / SR
        with_cloud = lambda a, t=OWNER[what]: (time.sleep(1.3), t)[1]          # as long as Groq took in the log
        real_ears = module.Listener._cloud
        module.Listener._cloud = lambda self, a: with_cloud(a)
        try:
            hud, mouth, li, t0 = live(module, None, x, 0.5, 0.5 + said + 4.5, mode="wake")
        finally:
            module.Listener._cloud = real_ears
        z = t0 + 0.5 + IN
        ws = [(round(t - z, 2), w) for t, w in hud.words if w]
        und = next((round(t - z, 2) for t, w in hud.states if w == "Understanding"), None)
        end = [round(t - z, 2) for t, _ in hud.heard]
        while_ = [w for w in ws if w[0] <= said + 0.4]
        gaps = np.diff([w[0] for w in while_])
        print(f"  {what:5s} ({said:.1f} s): first words {ws[0][0] if ws else '-'}, {len(while_)} updates while talking"
              f" (every {np.mean(gaps) if len(gaps) else 0:.2f} s), 'Understanding' {und}, exact text {end[:1]}"
              f", last caption's word errors {wrong(ws[-1][1], OWNER[what]) * 100 if ws else 100:.0f}%", flush=True)
        for w in ws:
            print(f"      {w[0]:5.2f}  {w[1]}", flush=True)
        li.mode = "off"


if __name__ == "__main__":
    mod = old() if "before" in sys.argv else listen
    models()
    if "over" in sys.argv:
        report_over(mod, "all" if "all" in sys.argv else "one")
    if "alone" in sys.argv:
        report_alone(mod)
    if "words" in sys.argv:
        report_words(mod)
