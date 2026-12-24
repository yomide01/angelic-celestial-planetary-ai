"""Junior's character: his state comes from events, his acts from his state, and his words stay honest. No window, model or camera."""
import datetime
import time
import types

import numpy as np
import pytest

from jarvis import character as C
from jarvis.hud import pixel, spirit


class Clock:
    def __init__(self, at):
        self.t = datetime.datetime.fromisoformat(at).timestamp()

    def __call__(self):
        return self.t


def live(he, clock, minutes, **situation):
    """Let him live for some minutes in one situation; returns what he did."""
    did, s = [], {"idle": 5.0, "app": "", "title": "", "locked": False, "online": True, "busy": False, "state": "idle", "stretch": 0, "quiet": False,
                  "hidden": False, "talking": False, "panel": False, **situation}
    for _ in range(int(minutes * 30)):
        clock.t += 2
        r = he.tick({**s, "now": clock.t})
        if r:
            did.append(r)
    return did


@pytest.fixture
def he(tmp_path):
    clock = Clock("2026-12-21T10:00")
    return C.Character(clock=clock, file=tmp_path / "he.json"), clock


def test_waves_once_per_arrival(he):
    he, clock = he
    assert [d[0] for d in live(he, clock, 1)].count("wave") == 1
    for _ in range(5):
        he.feel("seen", away=30)
        assert "wave" not in [d[0] for d in live(he, clock, 1)]
    live(he, clock, 10, idle=600)
    back = live(he, clock, 1)
    assert back[0][0] == "wave" and "came back" in back[0][2]


def test_events_change_what_he_does(tmp_path):
    a, b = [], []
    for out, ok in ((a, True), (b, False)):
        clock = Clock("2026-12-21T10:00")
        c = C.Character(clock=clock, file=tmp_path / f"{ok}.json")
        for _ in range(3):
            c.job("deploy the shop", 200, ok)
            out += live(c, clock, 15, app="VS Code", title="app.py - Visual Studio Code")
        out.append(c.mood)
    assert a[-1] > b[-1] + 0.15
    assert {d[0] for d in a[:-1]} != {d[0] for d in b[:-1]}


def test_private_windows_leave_no_trace(he):
    he, clock = he
    live(he, clock, 1)
    did = live(he, clock, 1, app="Google Chrome", title="GTBank Internet Banking - Google Chrome")
    assert did[0][0] == "look away"
    live(he, clock, 1, app="Google Chrome", title="Something - InPrivate")
    left = str([*he.log, he.known, he.wonders, he.question(he.last)])
    assert "bank" not in left.lower() and "Something" not in left


def test_remembers_and_explains(he):
    he, clock = he
    while not any(d[0] == "inspect" for d in live(he, clock, 0.1, app="Word", title="cv.docx - Word")):
        pass
    assert "cv.docx" in he.why()
    he.save()
    again = C.Character(clock=clock, file=he.file)
    assert again.why() == he.why() and again.known == he.known


@pytest.mark.parametrize("text,mine", [("Junior, turn into the orb", True), ("turn yourself into an orb", True), ("I said turn to the orb.", True),
                                       ("change back to your orb form", True), ("draw an orb in blender", False), ("switch to chrome", False), ("be still", True), ("leave me alone", True), ("what are you thinking?", True),
                                       ("turn into a pdf", False), ("go to sleep", False), ("don't move the file", False), ("stop", False)])
def test_only_what_is_about_him(he, text, mine):
    assert (he[0].heard(text) is not None) == mine


def test_model_answers_are_checked(he):
    he, clock = he
    live(he, clock, 2, app="VS Code", title="cart.py - Visual Studio Code")
    assert C.compose([{"do": "fly"}, {"do": "walk", "to": "mars", "for": 900}, "wave", {"do": "say", "text": "x"}]) == [
        {"do": "walk", "for": 8.0, "to": "window"}, {"do": "wave", "for": 2.4}]
    for bad in ("I'm a real human and I like cart.py", "cart.py looks longer than yesterday", "Have a nice day"):
        he.take({"thought": "hm", "remark": bad, "steps": []}, he.last)
    assert not he.said
    he.take({"thought": "hm", "remark": "cart.py and you again.", "steps": []}, he.last)
    assert [x for _, x in he.said] == ["cart.py and you again."]


def test_thoughts_have_a_budget(tmp_path):
    clock, asked = Clock("2026-12-21T08:00"), []
    mind = types.SimpleNamespace(may_think=lambda: True, think_for=lambda m: asked.append(m) or {"thought": "hm", "steps": []}, quiet_until=0,
                                 _fit=lambda x: x)
    hud = types.SimpleNamespace(hcfg={}, ctx=types.SimpleNamespace(extra={"initiative": mind}), router=types.SimpleNamespace(local=None), busy=False)
    he = C.Character(hud, clock=clock, file=tmp_path / "he.json")
    for i in range(40):
        he.job(f"job {i}", 200, i % 3 > 0)
        live(he, clock, 20, app="VS Code", title=f"file{i}.py - Visual Studio Code")
        for _ in range(100):
            if not he.reflecting:
                break
            time.sleep(0.01)
    assert 3 <= len(asked) <= he.THOUGHTS_A_DAY


def test_he_draws_floats_and_folds():
    he, a, looks = spirit.Spirit(), pixel.Actor(), []
    for gesture in ("", "wave", "think", "shrug", "type", "stretch"):
        a.set("stand", gesture)
        for _ in range(30):
            a.step(1 / 30)
        looks.append(he.draw(a.p, 1.0, 2, spirit.TINTS[""]))
    assert all(not np.array_equal(x, looks[0]) for x in looks[1:])
    assert looks[0].shape == (pixel.H * 2, pixel.W * 2, 4) and (looks[0][..., :3] <= looks[0][..., 3:]).all()      # as Windows wants it
    assert not np.array_equal(he.draw(a.p, 1.0, 2, spirit.TINTS[""]), he.draw(a.p, 2.0, 2, spirit.TINTS[""]))        # he floats
    blue, amber = (he.draw(a.p, 1.0, 2, spirit.TINTS[c]).reshape(-1, 4).sum(0) for c in ("listen", "ask"))
    assert blue[0] > blue[2] and amber[2] > amber[0]                                                                # his colour follows the work
    orb = he.folding(a.p, 1.0, 0.0, 2, spirit.TINTS[""])
    ys, xs = np.nonzero(orb[..., 3] > 128)
    assert np.ptp(xs) < 60 and np.ptp(ys) < 60
