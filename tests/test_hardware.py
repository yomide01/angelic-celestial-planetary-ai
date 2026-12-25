"""Heat, the light under the keys, and whether the laptop is standing, held or carried."""
import types

import cv2
import numpy as np
import pytest

from jarvis import cooling, instant, motion
from jarvis.tools import pc_settings as pc


@pytest.mark.parametrize("text,fn", [
    ("switch off my keyboard light", "_keys_light"), ("turn off the keyboard backlight", "_keys_light"), ("Turn my keyboard back light on, please.", "_keys_light"),
    ("switch the light on my keyboard off", "_keys_light"), ("cool down my laptop", "go"), ("turn on the laptop fan", "go"), ("run the laptop fan to cool it off", "go"),
    ("how hot is my laptop?", "go"), ("is my laptop overheating", "go"), ("turn the cooling off", "go"), ("is my laptop tilted?", "_motion"), ("is my laptop on a desk", "_motion"),
    ("are you online or offline right now?", "_standing")])
def test_asked_for(text, fn):
    hit = instant.find(text)
    assert hit and hit[0].__name__ == fn, hit


@pytest.mark.parametrize("text", ["buy me a keyboard with lights", "why is my keyboard light off", "turn off the light", "write that my laptop is on the table and then email it", "what keyboard should I buy"])
def test_not_that(text):
    hit = instant.find(text)
    assert not hit or hit[0].__name__ not in ("_keys_light", "_motion", "_standing")


def test_keyboard_light_never_touches_the_screen(monkeypatch):
    monkeypatch.setattr(pc, "_set_brightness", lambda v: pytest.fail("the screen was changed"))
    said = pc.pc_settings(types.SimpleNamespace(extra={}), "keyboard_light", "off")
    assert "F3" in said and "didn't change" in said


@pytest.fixture
def plan(monkeypatch, tmp_path):
    now = {"plan": "p", "SYSCOOLPOL": [1, 0], "PROCTHROTTLEMAX": [100, 70]}
    monkeypatch.setattr(cooling, "KEPT", tmp_path / "cooling.json")
    monkeypatch.setattr(cooling, "_read", lambda: {k: list(v) if isinstance(v, list) else v for k, v in now.items()})
    monkeypatch.setattr(cooling, "_write", lambda plan, v: now.update({n: list(v[n]) for n in cooling.NAMES}))
    monkeypatch.setattr(cooling, "busiest", lambda seconds=1.5: ("chrome", 40.0))
    return now


def test_cooling_and_back(plan):
    assert cooling.cool() and plan["SYSCOOLPOL"] == [1, 1] and plan["PROCTHROTTLEMAX"] == [80, 70]       # a lower limit of yours stays lower
    assert not cooling.cool()                                   # twice doesn't forget what was there first
    assert cooling.normal() and plan["SYSCOOLPOL"] == [1, 0] and plan["PROCTHROTTLEMAX"] == [100, 70]
    assert not cooling.normal()


def test_by_himself(plan):
    t, clock, said = [60.0], [0.0], []
    w = cooling.Watch(lambda text, urgent: said.append(urgent), lambda: t[0], lambda: clock[0])

    def looks(n, heat):
        t[0] = heat
        for _ in range(n):
            clock[0] += 30
            w.look()
    looks(3, 60)
    looks(1, 90)
    assert not cooling.cooling()                               # a short peak is nothing
    looks(1, 90)
    assert cooling.cooling() and said == [False] and w.easy
    looks(30, 96)
    assert True in said and len(said) <= 3                     # said, not repeated all the time
    looks(3, 60)
    assert cooling.cooling()
    looks(5, 60)
    assert not cooling.cooling() and plan["PROCTHROTTLEMAX"] == [100, 70]
    cooling.cool()                                             # you asked for it: it stays until you say so
    looks(20, 50)
    assert cooling.cooling()


def room(n, camera, person=False):
    """Pictures of a furnished room: camera(i) = (x, y, degrees) of the laptop, and perhaps somebody moving in the middle."""
    rng = np.random.default_rng(3)
    wall = np.full((600, 800), 120, np.uint8)
    for _ in range(140):
        x, y, w, h = rng.integers(0, 760), rng.integers(0, 560), rng.integers(12, 70), rng.integers(12, 70)
        cv2.rectangle(wall, (int(x), int(y)), (int(x + w), int(y + h)), int(rng.integers(30, 230)), -1)
    wall, out = cv2.GaussianBlur(wall, (5, 5), 0), []
    for i in range(n):
        x, y, deg = camera(i)
        m = cv2.getRotationMatrix2D((400, 300), deg, 1)
        m[:, 2] += (x, y)
        f = cv2.warpAffine(wall, m, (800, 600))[60:540, 80:720].copy()
        if person:
            cv2.ellipse(f, (int(320 + 60 * np.sin(i)), 300), (90, 170), 0, 0, 360, 200, -1)
            cv2.circle(f, (int(300 + 60 * np.sin(i)), 200), 14, 40, -1)
        out.append(np.clip(f + rng.normal(0, 3, f.shape), 0, 255).astype(np.uint8))
    return out


def test_desk_lap_or_carried():
    rng = np.random.default_rng(1)
    assert motion.judge(room(14, lambda i: (0, 0, 0)))[0] == "still"
    assert motion.judge(room(14, lambda i: (0, 0, 0), person=True))[0] == "still"              # you move, the laptop doesn't
    assert motion.judge(room(14, lambda i: (*rng.normal(0, 1.6, 2), rng.normal(0, .15))))[0] == "held"
    kind, said = motion.judge(room(14, lambda i: (14 * np.sin(i * .9), 10 * np.cos(i * 1.3), i * 1.2)))
    assert kind == "carried" and "turned" in said
    assert motion.judge([np.zeros((480, 640), np.uint8)] * 14)[0] == "unknown"
