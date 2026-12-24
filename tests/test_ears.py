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

    def __getattr__(self, name):
        return lambda *a, **k: self.did.append(name)


def ear(monkeypatch, says, score, talking=False, others=False, busy=False, transcript=None):
    """One phrase arrives. Returns (was it taken as a request, what the app was told)."""
    monkeypatch.setattr(listen, "chime", lambda up: None)
    hud = Hud()
    hud.busy = busy
    li = Listener(hud, {"hud": {}})
    li.mode, li.mic_ok = "wake", True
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
    li.checks.put((PHRASE, 0))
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
