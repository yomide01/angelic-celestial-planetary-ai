"""Voice practice: what is learned from sentences whose right words are known."""
import types

import numpy as np
import pytest

from jarvis import heard
from jarvis.hud import practice as p


@pytest.fixture(autouse=True)
def own(monkeypatch, tmp_path):
    for k, v in dict(names=["Babatunde", "Kemi"], FILE=tmp_path / "h.json", MIXED=tmp_path / "m.json", _pairs=None, _told=None).items():
        monkeypatch.setattr(heard, k, v)
    monkeypatch.setattr(p, "FOLDER", tmp_path / "practice")


@pytest.mark.parametrize("text, yes", [("voice practice", 1), ("Junior, let's do voice practice", 1), ("train your ears", 1), ("learn my accent", 1), ("train my voice", 1), ("let's train you to understand me better", 1),
                                       ("learn my voice", 0), ("play training music", 0), ("open voice recorder", 0), ("practice maths with me", 0), ("", 0)])
def test_asked(text, yes):
    assert p.wanted(text) == bool(yes)


def test_compare():
    assert p.compare("Open the third folder.", "Open the tired folder.") == (3, 4, [("tired", "third")])
    assert p.compare("Abeg, play it.", "I beg, play it.") == (3, 3, [])


def test_learned():
    assert heard.teach([("AIDI", "are you there"), ("Bobby Tunde", "Babatunde"), ("tree", "three"), ("4.30", "four thirty")]) == 3
    assert heard.fix("Junior, my name is Bobby Tunde") == "Junior, my name is Babatunde"
    assert heard.fix("There is a tree") == "There is a tree"                 # sometimes it is one: only the brain is told
    assert "tree = three" in heard.note() and heard.teach([("tree", "three")]) == 0


def test_whole_practice(monkeypatch):
    from jarvis import voice
    from jarvis.hud import speak
    wrote = iter(["Junior, AIDI.", "I said, are you there? Talk to me.", "My name is Bobby Tunde."] + ["Open the tired folder on my desktop."] * 30)
    monkeypatch.setattr(voice, "transcribe", lambda wav, cfg, raw=False: next(wrote))
    monkeypatch.setattr(voice, "stt_left", lambda cfg: 90)
    monkeypatch.setattr(speak, "chime", lambda up=True: None)
    monkeypatch.setattr(p.time, "sleep", lambda s: None)
    rng = np.random.default_rng(1)
    monkeypatch.setattr(p, "record", lambda ears, n: np.concatenate([rng.normal(0, 30, 8000), rng.normal(0, 3000, 24000), rng.normal(0, 30, 8000)]).astype(np.int16))
    log = []
    ears = types.SimpleNamespace(mic_ok=True, vid=None, cap=None, pause=lambda: log.append("held"), resume=lambda: log.append("on"))
    hud = types.SimpleNamespace(listener=ears, cfg={}, agent=types.SimpleNamespace(cancel=types.SimpleNamespace(is_set=lambda: False)), show_panel=lambda focus: None, say_plain=log.append,
                                emit=lambda **k: None, show_words=lambda *a: None, set_state=lambda *a: None)
    said = p.run(hud)
    assert "percent" in said and "are you there" in said and "microphone is fine" in said and log[0] == "held" and log[-1] == "on"
    assert heard.fix("AIDI") in ("are you there", "Are you there?") and len(list(p.FOLDER.glob("*.wav"))) == len(p.sentences())


def test_nobody_reads(monkeypatch):
    from jarvis import voice
    from jarvis.hud import speak
    monkeypatch.setattr(voice, "stt_left", lambda cfg: 90)
    monkeypatch.setattr(speak, "chime", lambda up=True: None)
    monkeypatch.setattr(p.time, "sleep", lambda s: None)
    monkeypatch.setattr(p, "record", lambda ears, n: np.zeros(16000, np.int16))
    n = []
    hud = types.SimpleNamespace(listener=types.SimpleNamespace(mic_ok=True, vid=None, cap=None, pause=lambda: None, resume=lambda: None), cfg={}, agent=types.SimpleNamespace(cancel=types.SimpleNamespace(is_set=lambda: False)),
                                show_panel=lambda focus: None, say_plain=n.append, emit=lambda **k: None, show_words=lambda *a: None, set_state=lambda *a: None)
    assert "Come closer" in p.run(hud) and len(n) < 5


def test_two_models_disagree(monkeypatch):
    """The other speech model's version reaches the brain, but only for that very request."""
    import threading
    from jarvis import voice
    done = threading.Event()
    done.set()
    voice._compare("Where is my laptop pot?", "a", {"model": "b", "done": done, "text": "Why is my laptop hot?"})
    assert voice.other_hearing("Where is my laptop pot?") == "Why is my laptop hot?" and voice.other_hearing("open Chrome") == ""
    voice._compare("Open Chrome.", "a", {"model": "b", "done": done, "text": "open chrome"})
    assert voice.other_hearing("Open Chrome.") == ""
    voice._compare("Open Chrome.", "a", None)
    assert voice.other_hearing("Open Chrome.") == ""


def test_internet_gone_wakes_the_offline_brain():
    import time
    from jarvis.net import Net
    n, told = Net(), []
    n.on_gone.append(lambda: told.append(n.offline()))         # asks about the internet itself: must not lock up
    n.forced = True
    n.online()
    n.forced = False
    n.online()
    for _ in range(50):
        if told:
            break
        time.sleep(0.02)
    assert told == [True]
