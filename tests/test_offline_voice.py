"""The voice without internet: made silently (no sound is played). Run:  .venv\\Scripts\\python tests\\test_offline_voice.py"""
import sys
import threading
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jarvis.hud import offline_voice as ov  # noqa: E402
from jarvis.hud import speak  # noqa: E402


def tone(hz, seconds=1.0, amp=0.3):
    return amp * np.sin(2 * np.pi * hz * np.arange(int(ov.SR_IN * seconds)) / ov.SR_IN)


def speaker():
    """A Speaker that never touches the sound card: what it would play lands in .played."""
    s = object.__new__(speak.Speaker)
    s.offline_voice, s.offline_rate, s._engine, s._stop = "David", 185, None, threading.Event()
    s.played, s.on_level = [], lambda v: None
    s._play = lambda pcm, sr: s.played.append((pcm, sr))
    return s


class OldEngine:
    def __init__(self):
        self.said = []

    def say(self, t):
        self.said.append(t)

    def runAndWait(self):
        pass


def test_nothing_is_cut_off_and_edges_are_quiet():
    x = tone(150) + tone(900, amp=0.2) + tone(4200, amp=0.2)
    x[8000] = 1.0                                       # one hard peak
    y = ov.smooth(x, "Microsoft David").astype(float) / 32768
    assert np.abs(y).max() <= ov.TOP + 1e-3
    assert abs(y[0]) < 0.001 and abs(y[-1]) < 0.001


def test_always_equally_loud():
    quiet, loud = (ov.smooth(tone(300, amp=a), "David").astype(float) / 32768 for a in (0.1, 0.8))
    a, b = (20 * np.log10(np.sqrt(np.mean(v[4000:-4000] ** 2))) for v in (quiet, loud))
    assert abs(a - b) < 0.2 and abs(a + 18.5) < 0.5


def test_brought_to_48k_without_anything_new_on_top():
    y = ov._tone(tone(1000), (0,) * len(ov.HZ))
    assert len(y) == 3 * ov.SR_IN
    s = np.abs(np.fft.rfft(y[:ov.SR]))
    assert np.argmax(s) == 1000
    assert s[8001:].max() < s.max() * 1e-3
    assert abs(np.abs(y[5000:40000]).max() - 0.3) < 0.01


def test_silence_is_no_sound():
    assert len(ov.smooth(np.zeros(16000))) == 0


def test_the_real_voice():
    for name in ("David", "Mark", "Nobody"):
        pcm, sr = ov.make('Tom & Jerry said "5 < 6", didn\'t they?', name)
        assert sr == 48000 and pcm.dtype == np.int16 and 1 < len(pcm) / sr < 8, name


def test_every_thread_can_speak():
    got = []
    ts = [threading.Thread(target=lambda: got.append(ov.make("Yes?")), daemon=True) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(15)
    assert len(got) == 3 and all(len(g[0]) > 4000 for g in got)


def test_stop_is_at_once():
    old, ov.raw = ov.raw, lambda *a: time.sleep(3)
    try:
        t0, stop = time.time(), threading.Event()
        threading.Timer(0.2, stop.set).start()
        assert ov.make("A long story.", stopped=stop.is_set) is None
        assert time.time() - t0 < 0.6
    finally:
        ov.raw = old


def test_the_speaker_plays_it_and_stops():
    s = speaker()
    s._offline("Good evening, Ayomide.")
    assert len(s.played) == 1 and s.played[0][1] == 48000
    s._stop.set()
    s._offline("Never said.")
    assert len(s.played) == 1


def test_falls_back_to_the_plain_voice():
    s, old = speaker(), ov.raw
    s._engine = OldEngine()

    def broken(*a):
        raise OSError("no speech engine")
    ov.raw = broken
    try:
        s._offline("Hello there.")
    finally:
        ov.raw = old
    assert not s.played and s._engine.said == ["Hello there."]


if __name__ == "__main__":
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            f()
            print("ok ", name)
    print("all passed")
