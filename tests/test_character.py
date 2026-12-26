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


class Hud:
    """As much of the app as decides whether he shows."""
    from jarvis.hud.app import Hud as _A
    keeps_away, visit, _he_shows, keep_away = _A.keeps_away, _A.visit, _A._he_shows, _A.keep_away

    def __init__(self):
        self.hcfg, self.ctx, self.router = {}, types.SimpleNamespace(extra={}), None
        self.locked = self.stealth = self.user_hid_dot = self.fullscreen = self.busy = self._was_active = False
        self.home = types.SimpleNamespace(shown=False)
        self.apps_open, self.state, self.visit_until, self.kept, self.visits = True, "idle", 0.0, {}, 0

    def _state_set(self, k, v):
        self.kept[k] = v

    def update_dot(self):
        self.visits += 1


def test_out_of_sight_while_an_app_is_open():
    h = Hud()
    assert not h._he_shows()
    h.apps_open = False
    assert h._he_shows()                                  # an empty desktop is his
    h.apps_open, h.state = True, "listening"
    assert h._he_shows()                                  # you talk to him
    h.state = "idle"
    assert h._he_shows() and h.visit_until - time.time() < 5      # he doesn't vanish on the last word
    h.visit_until = 0
    assert not h._he_shows()
    h.visit(5)
    assert h._he_shows()
    h.home.shown, h.state = True, "speaking"
    assert not h._he_shows()                              # as the home screen he needs no second figure, whatever he does
    h.home.shown = False
    h.fullscreen = h.stealth = True
    assert not h._he_shows()


def test_with_an_app_open_only_curiosity_brings_him_out(tmp_path):
    clock, hud = Clock("2026-12-21T10:00"), Hud()
    c = C.Character(hud=hud, clock=clock, file=tmp_path / "he.json")
    c.cfg = {"character_thoughts": False}
    did = []
    for i in range(12):
        did += [(clock.t, d[0]) for d in live(c, clock, 10, app="Word", title=f"chapter {i} - Word", away=True, idle=5.0)]
    assert did and {d for _, d in did} <= C.CURIOUS | C.COMES           # no tricks, no wandering, no waving
    assert len(did) <= 8 and hud.visits >= len(did)                    # two hours of work: a handful of visits
    assert not live(c, clock, 30, app="Excel", title="new sheet - Excel", away=True, idle=0.5)       # never into your typing


def test_told_to_hide_or_to_stay(tmp_path):
    hud = Hud()
    c = C.Character(hud=hud, clock=Clock("2026-12-21T10:00"), file=tmp_path / "he.json")
    assert c.heard("Junior, keep me company") and hud.kept == {"only_when_curious": False} and not hud.keeps_away()
    for text in ("stop flying around while I work", "stop appearing when applications are open", "hide while I work", "only appear when you are curious", "don't fly around when I'm working"):
        hud.keep_away(False)
        said = c.heard(text)
        assert said and hud.keeps_away(), text
    for text in ("stop the music when I leave", "hide the taskbar", "don't show my password if someone asks"):
        assert c.heard(text) is None, text


def test_his_halo_is_an_atom_that_moves():
    he, a, seen = spirit.Spirit(), pixel.Actor(), []
    for t in np.arange(0, 12, 0.5):
        *_, at = he.place(a.p, float(t))
        o = complex(*at["halo"])
        for i, (_, r, speed) in enumerate(spirit._ATOM):
            z, near = spirit.ring(i, np.array([t * speed]), float(t))
            assert abs(z[0]) <= r + 0.01 and -1.01 < near[0] < 1.01
            seen.append((round(float(z[0].real), 1), round(float(z[0].imag), 1)))
            assert (o + spirit.ring(i, spirit._RA, float(t))[0]).imag.min() > 0      # never cut off at the top of his picture
    assert len(set(seen)) > 50
