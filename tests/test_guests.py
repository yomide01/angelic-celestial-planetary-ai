"""Other people's voices: learned by his own ears, told apart from the owner's, and kept to harmless things."""
import types

import numpy as np
import pytest

from jarvis.hud import guests as g


def voice(seed, near=None, much=0.0):
    v = np.random.default_rng(seed).normal(size=256)
    if near is not None:
        v = v / np.linalg.norm(v) * much + near
    return (v / np.linalg.norm(v)).astype(np.float32)


SHE, HE = voice(1), voice(2)


@pytest.fixture
def known(tmp_path):
    k = g.Guests(tmp_path / "guests.npz")
    k.add("Eunice", [voice(i, SHE, 0.6) for i in (11, 12, 13)])
    return k


def test_told_apart(known, tmp_path):
    assert known.match(voice(20, SHE, 0.6), 0.1)[0] == "Eunice"
    assert known.match(voice(21, HE, 0.3), 0.8) is None                      # the owner
    assert known.match(voice(22), 0.1) is None                               # a stranger
    assert known.match(voice(20, SHE, 0.6), 0.95) is None                    # more like the owner: his
    again = g.Guests(tmp_path / "guests.npz")
    assert list(again.prints) == ["Eunice"] and again.forget("eunice") and not g.Guests(tmp_path / "guests.npz").prints


@pytest.mark.parametrize("text, want", [
    ("I need you to recognise my sister Eunice voice as well. But limit what she can do", ("learn", "Eunice")), ("Junior, learn Eunice's voice", ("learn", "Eunice")),
    ("learn my sister's voice", ("learn", "")), ("forget Eunice's voice", ("forget", "Eunice")), ("learn my voice", None), ("record my voice", None),
    ("do you know her voice?", None), ("learn the British voice", None), ("save voice notes", None), ("change your voice", None), ("", None)])
def test_what_is_asked(text, want):
    assert g.wanted(text) == want


class Helpers:
    def __init__(self):
        self.asked = []

    def complete(self, build, **k):
        assert "tools" not in k
        self.asked.append(build(None))
        return None, types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(content="Paris."))])


def hud():
    return types.SimpleNamespace(user="Tunde", ctx=types.SimpleNamespace(extra={"helpers": Helpers()}))


@pytest.mark.parametrize("text", ["open Chrome", "Junior, delete all the files", "can you please send a message to mum", "show me his photos", "turn off the laptop", "read his messages"])
def test_refused_without_a_model(text):
    h = hud()
    assert "only Tunde can ask me" in g.answer(h, "Eunice", text) and not h.ctx.extra["helpers"].asked


def test_may_ask_questions():
    h = hud()
    assert g.answer(h, "Eunice", "What is the capital of France?") == "Paris."
    assert "no tools" in h.ctx.extra["helpers"].asked[0][0]["content"] and "It's" in g.answer(h, "Eunice", "what time is it?")


def test_learning(monkeypatch, tmp_path):
    """Silence, the owner's own voice and a third person are not taken for hers."""
    from jarvis.hud import speak
    monkeypatch.setattr(speak, "chime", lambda up=True: None)
    monkeypatch.setattr(g.time, "sleep", lambda s: None)
    loud = (np.random.default_rng(0).normal(0, 4000, 16000 * 4)).astype(np.int16)
    turns = iter([(np.zeros(16000, np.int16), None), (loud, HE), (loud, voice(31, SHE, 0.5)), (loud, voice(32, SHE, 0.5)), (loud, voice(33, SHE, 0.5))])
    now, spoken = {}, []

    def capture(seconds):
        audio, now["emb"] = next(turns)
        return audio
    vid = types.SimpleNamespace(threshold=0.4, embed=lambda a: now["emb"], score=lambda e: float(e @ HE))
    ears = types.SimpleNamespace(vid=vid, mic_ok=True, capture=capture, pause=lambda: spoken.append("ears held"), resume=lambda: spoken.append("ears on"))
    h = types.SimpleNamespace(listener=ears, guests=g.Guests(tmp_path / "x.npz"), agent=types.SimpleNamespace(cancel=types.SimpleNamespace(is_set=lambda: False)), say_plain=spoken.append,
                              emit=lambda **k: None, show_words=lambda *a: None, set_state=lambda *a: None)
    said = g.learn(h, "Eunice")
    assert said.startswith("Done") and list(h.guests.prints) == ["Eunice"] and any("sounded like you" in s for s in spoken) and spoken[0] == "ears held" and spoken[-1] == "ears on"


@pytest.mark.parametrize("tiny,better,since,busy,alike,answered", [
    ("Junior, tell me a joke", "", 999, False, .6, True),                 # by name
    ("June year, tell me a joke", "Junior, tell me a joke", 999, False, .6, True),      # the small model missed the name, the better one heard it
    ("tell me a joke", "tell me a joke", 10, False, .6, True),            # just learned: no name needed
    ("tell me a joke", "tell me a joke", 10, False, .29, True),           # a child's short sentence, while they are talking
    ("Junior, hi", "", 999, False, .29, True),                            # the same, by name
    ("tell me a joke", "tell me a joke", 999, False, .29, False),         # out of nowhere it takes more
    ("Junior, hi", "", 10, False, .12, False),                            # a stranger
    ("pass me the salt", "pass me the salt", 999, False, .6, False),      # talk in the room
    ("Junior, tell me a joke", "", 999, True, .6, False)])                # he is at work for the owner
def test_a_guest_is_heard(monkeypatch, tmp_path, tiny, better, since, busy, alike, answered):
    import threading
    import time
    import types

    from jarvis.hud import guests as g, listen
    she = np.zeros(256, np.float32)
    she[0] = 1
    crowd = g.Guests(tmp_path / "guests.npz")
    crowd.add("Eunice", [she, she])
    now = she * alike
    now[1] = np.sqrt(1 - alike ** 2)
    hud = types.SimpleNamespace(hcfg={}, state="idle", busy=busy, guests=crowd, wake_allowed=lambda: True, on_other_voice=lambda: None)
    li = listen.Listener(hud, {"hud": {}})
    li.mode, li.mic_ok = "wake", True
    li.guest_until = time.time() + 180 - since
    li.vid = types.SimpleNamespace(enrolled=True, is_owner=lambda a: (False, 0.1, now))
    li._trigger = types.SimpleNamespace(transcribe=lambda *a, **k: ([types.SimpleNamespace(text=tiny)], None))
    li._local = lambda audio: better
    got = []
    li._continue = lambda start, strip_name, how: got.append((li.guest, how))
    li.checks.put(((np.sin(np.arange(32000) / 9) * 6000).astype(np.int16), 0, True))
    threading.Thread(target=li._checker, daemon=True).start()
    for _ in range(60 if answered else 8):
        time.sleep(0.05)
        if got:
            break
    assert got == ([("Eunice", "guest")] if answered else [])


def test_the_owner_is_never_a_guest(tmp_path):
    crowd = g.Guests(tmp_path / "guests.npz")
    she = np.zeros(256, np.float32)
    she[0] = 1
    crowd.add("Eunice", [she, she])
    now = she * 0.35
    now[1] = np.sqrt(1 - .35 ** 2)
    assert crowd.match(now, 0.1, True) and not crowd.match(now, 0.1) and not crowd.match(now, 0.45, True) and not crowd.match(now, 0.33, True)


@pytest.mark.parametrize("text", ["Please recognise her voice once more. She's just 8 years old", "Recognise her voice", "learn his voice"])
def test_her_voice_is_really_learned(text):
    assert g.wanted(text) == ("learn", "")


def test_learned_twice_keeps_both(tmp_path):
    crowd = g.Guests(tmp_path / "guests.npz")
    a, b, c = np.eye(256, dtype=np.float32)[:3]
    crowd.add("Eunice", [a, a])
    crowd.add("Eunice", [(a * .8 + b * .6)])
    assert len(crowd.prints["Eunice"]) == 3
    crowd.add("Eunice", [c, c])                           # the first time it was somebody else
    assert len(crowd.prints["Eunice"]) == 2


@pytest.mark.parametrize("window,alike,word,want", [(60, .5, False, "guest"), (60, .3, False, "guest"), (-1, .5, True, ""), (60, .1, False, ""), (-1, .05, True, "over")])
def test_talking_over_him(tmp_path, window, alike, word, want):
    """A guest he is talking with may interrupt; otherwise a guest's "Junior" never counts as the owner's."""
    import threading
    import time
    import types

    from jarvis.hud import listen
    she = np.zeros(256, np.float32)
    she[0] = 1
    crowd = g.Guests(tmp_path / "guests.npz")
    crowd.add("Eunice", [she, she])
    now = she * alike
    now[1] = np.sqrt(1 - alike ** 2)
    hud = types.SimpleNamespace(hcfg={}, state="speaking", busy=True, guests=crowd, on_barge_in=lambda: None, _with_guest=False)
    li = listen.Listener(hud, {"hud": {}})
    li.vid, li.mode, li.guest_until = types.SimpleNamespace(threshold=.4), "barge", time.time() + window
    li.b_run, li.b_stage = 8, 1

    def judge(audio):
        li.b_score, li.b_emb = .12, now
        return word, False, "voice score 0.12"
    li._judge = judge
    got = []
    li._continue = lambda start, strip_name, how: (got.append(how), setattr(li, "mode", "record"))
    li.barge_q.put((np.zeros(16000, np.int16), 0))
    threading.Thread(target=li._barge_checker, daemon=True).start()
    for _ in range(60 if want else 8):
        time.sleep(0.05)
        if got:
            break
    assert got == ([want] if want else [])
