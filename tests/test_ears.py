"""Who Junior listens to, and when, without its name. No microphone, model or internet: only the decisions. Run with -m pytest."""
import threading
import time
import types

import numpy as np
import pytest

from jarvis import voice
from jarvis.hud import listen
from jarvis.hud.listen import SR, Listener, addressed, voice_part

PHRASE = (np.sin(np.arange(SR * 2) / 9) * 6000).astype(np.int16)


class Hud:
    hcfg: dict = {}
    state, busy = "idle", False

    def __init__(self):
        self.did = []

    def wake_allowed(self):
        return True

    def meant_for_me(self, text, how, since, others):              # the last word on it is tested in test_asked.py
        self.did.append(f"asked:{how}")
        return self.for_me

    for_me = True

    def __getattr__(self, name):
        return lambda *a, **k: self.did.append(name)


def ear(monkeypatch, says, score, talking=False, others=False, busy=False, transcript=None, ended=True, name_only=False, for_me=True):
    """One phrase arrives. Returns (was it taken as a request, what the app was told)."""
    monkeypatch.setattr(listen, "chime", lambda up: None)
    hud = Hud()
    hud.busy, hud.for_me = busy, for_me
    li = Listener(hud, {"hud": {}})
    li.mode, li.mic_ok, li.name_only = "wake", True, name_only
    owner = None if score is None else score >= 0.4
    li.vid = types.SimpleNamespace(enrolled=True, is_owner=lambda a: (owner, score, None), learn=lambda e: None)
    li._trigger = types.SimpleNamespace(transcribe=lambda *a, **k: ([types.SimpleNamespace(text=says)], None))
    if talking:
        li.keep_open()
    if others:
        li.others_at = time.time()
    li._local = lambda audio: transcript or says            # what may be for somebody else is judged on the laptop...
    sent = []
    li._cloud = lambda audio: sent.append(1) or says       # ...and only what is for Junior goes out
    li.checks.put((PHRASE, 0, ended))
    threading.Thread(target=li._checker, daemon=True).start()
    for _ in range(40):
        time.sleep(0.01)
        if li.mode == "record":
            break
    if li.mode != "record":
        assert not sent
        return False, hud.did
    li._finish(PHRASE, True, False, li.strip_name, None)
    return "on_heard" in hud.did, hud.did


@pytest.mark.parametrize("says,score,more,taken", [
    ("open chrome", 0.6, {}, True),                                              # a request in your voice: no name needed
    ("I went to the market", 0.6, {"talking": True}, True),                      # we are talking: everything counts
    ("yes", None, {"talking": True}, True),                                      # too short for the voiceprint
    ("yes", None, {}, False),
    ("are you hearing me", 0.45, {}, True),                                      # not a listed request, but said to Junior
    ("my brother is coming later", 0.6, {}, False),                              # your voice, to somebody else
    ("my brother is coming later", 0.6, {"talking": True, "others": True}, False),   # somebody else is in the room
    ("open chrome", 0.2, {}, False),                                             # another voice
    ("open chrome", 0.2, {"talking": True}, False),
    ("Junior open chrome", 0.45, {}, True),
    ("I went to the market", 0.6, {"talking": True, "busy": True}, False),       # at work, only a correction or a stop
    ("no wait, the other one", 0.6, {"busy": True}, True),
    ("a mumble a mumble", 0.6, {"transcript": "can you see me"}, True),           # the smallest model misheard the start: the whole phrase decides
])
def test_who_is_heard(monkeypatch, says, score, more, taken):
    assert ear(monkeypatch, says, score, **more)[0] is taken


def test_two_seconds_in_only_what_is_clear_counts(monkeypatch):
    """You are still talking: a clear request is taken at once (your words then show live), the rest waits for the whole phrase."""
    assert ear(monkeypatch, "open chrome", 0.6, ended=False)[0]
    assert not ear(monkeypatch, "my friend said you", 0.45, ended=False)[0]


def test_only_by_name_when_you_ask_for_it(monkeypatch):
    assert not ear(monkeypatch, "open chrome", 0.6, name_only=True)[0]
    assert ear(monkeypatch, "Junior open chrome", 0.6, name_only=True)[0]


def test_what_was_not_for_him_goes_nowhere(monkeypatch):
    taken, did = ear(monkeypatch, "I went to the market", 0.6, talking=True, for_me=False)
    assert not taken and "on_not_for_me" in did and "asked:talk" in did


def test_another_voice_saying_the_name_is_told(monkeypatch):
    taken, did = ear(monkeypatch, "Junior open chrome", 0.2)
    assert not taken and "on_other_voice" in did


def test_talking_to_somebody_else_shows_nothing(monkeypatch):
    _, did = ear(monkeypatch, "my brother is coming later", 0.6)
    assert "set_state" not in did


def test_silence_around_the_voice_is_cut():
    a = np.concatenate([np.zeros(SR, np.int16), PHRASE, np.zeros(SR, np.int16)])
    assert SR * 1.9 < len(voice_part(a)) < SR * 2.4
    assert len(voice_part(np.concatenate([PHRASE[:SR // 4], np.zeros(SR, np.int16)]))) >= SR * 0.9


@pytest.mark.parametrize("heard,meant", [("set an alarm for 251 E.M.", "set an alarm for 2:51 a.m."), ("Set an alarm for 2.51.", "Set an alarm for 2:51."),
                                         ("I paid 251 naira", "I paid 251 naira"), ("gold is at 2.51", "gold is at 2.51")])
def test_times(heard, meant):
    assert voice.tidy(heard) == meant


def test_addressed():
    assert addressed("is it raining?") and not addressed("that food was sweet")


def test_talk_in_the_room_does_not_end_a_song_but_stop_does():
    import queue
    import threading
    from types import SimpleNamespace as N

    import numpy as np
    from jarvis.hud import listen

    def heard(words, singing, score=0.6):
        cut, ear = [], object.__new__(listen.Listener)
        ear.barge_q, ear.mode, ear.barging = queue.Queue(), "barge", False
        ear.vid = N(is_owner=lambda a: (score > 0.4, score, None))
        ear._trigger = N(transcribe=lambda *a, **k: ([N(text=words)], None))
        ear.hud = N(singing=singing, now_saying=lambda: "merry christmas to the family", on_barge_in=lambda: cut.append(1))
        done = threading.Event()
        ear._reset_barge = done.set
        ear._continue = lambda *a, **k: done.set()
        threading.Thread(target=ear._barge_checker, daemon=True).start()
        ear.barge_q.put((np.zeros(1600, np.int16), 0))
        assert done.wait(3)
        ear.mode = "off"
        return bool(cut)
    assert heard("did you see the food", singing=False)
    assert not heard("did you see the food", singing=True) and not heard("no no", singing=True)
    assert heard("stop", singing=True) and heard("Junior wait", singing=True)
