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
