"""Orders about himself: the user's own words from the log of 24 December, when none of this was obeyed. No window, no model."""
import types

import pytest

from jarvis import character as C
from jarvis import instant, orders
from jarvis.core import when
from tests.test_alive import b, fly  # noqa: F401
from tests.test_character import Clock, live

LONG = "i said go to a corner, stay put and meditate for 2hours before you can stand or move freely."


def settle(b, seconds=30.0, dt=0.042):  # noqa: F811
    """Let his body live for a while, as its own thread would."""
    t = 1000.0
    while not b.notes.empty():
        b._note(*b.notes.get())
    for _ in range(int(seconds / dt)):
        t += dt
        if not b._travel(b.actor, dt):
            b._steps(b.actor, t)
        b.actor.step(dt)


@pytest.fixture
def he(tmp_path, b):  # noqa: F811
    clock = Clock("2026-12-21T10:00")
    x = C.Character(clock=clock, file=tmp_path / "he.json", body=b)
    x.at_clock = clock
    return x


@pytest.mark.parametrize("text,place,pose,seconds", [
    ("stay one place", "", "", None), ("go to the corner", "corner", "", None), ("sit", "", "sit", None), ("meditate", "", "meditate", None), (LONG, "corner", "meditate", 7200),
    ("go back to a corner and stay put for 2 hours", "corner", "", 7200), ("Go and sit down junior", "", "sit", None), ("Junior, go and sit down.", "", "sit", None),
    ("Go and sit down reading a pdf from the screen", "", "read", None), ("go to the top left corner and sleep for half an hour", "top left corner", "sleep", 1800)])
def test_his_users_words(text, place, pose, seconds):
    o = orders.parse(text)
    assert o and (o.place, o.pose, o.seconds) == (place, pose, seconds)


@pytest.mark.parametrize("text", ["read a pdf", "sleep", "move the file to the corner of my desktop", "open notepad and stay there", "stay on this page and read it to me", "set a timer for 2 hours",
                                  "remind me to meditate for 2 hours", "put my laptop to sleep", "wait", "left", "move this window to the left", "go back", "sit tight, i will explain the project"])
def test_other_requests_are_left_alone(he, text):
    assert orders.parse(text) is None and he.heard(text) is None


def test_two_hours_in_the_corner(he, b):  # noqa: F811
    said = he.heard(LONG)
    assert "corner" in said and "meditating" in said and "12:00" in said
    b.free = 2
    settle(b, 40)
    assert b.x == b._inside(1366) or b.x == b._inside(0)
    assert b.high == 0 and b.actor.gesture == "meditate" and he.truth()[0]
    at = b.x
    live(he, he.at_clock, 90, app="Word", title="cv.docx - Word", idle=60.0)             # an hour and a half of life around him
    he.heard("wave")
    for note in ("listening", "speaking"):
        b.hold(note)
        settle(b, 3)
    b.hold("")
    settle(b, 60)
    assert b.x == at and b.actor.gesture == "meditate" and he.truth()[0]
    assert "corner, meditating, until 12:00" in he.brief()
    assert he.heard("how long is left?") and "min)" in he.heard("how much time is left")
    b._keep_clear([b.rect()])                                                            # in the way or not: he was told to stay
    assert not b.tucked and b.notes.empty()
    live(he, he.at_clock, 31)
    assert he.order is None and not he.still and b.post_told is None


def test_one_after_the_other_adds_up(he, b):  # noqa: F811
    for text in ("stay one place", "go to the corner", "sit", "meditate"):
        assert "you can move" in he.heard(text)
    assert he.order["place"] == "corner" and he.order["pose"] == "meditate" and he.order["until"] is None
    assert he.heard("you can move freely") and he.order is None
    assert "Say" not in he.heard("fly around")


def test_no_you_are_not(he, b):  # noqa: F811
    assert he.heard("you are lying") is None                                             # about nothing he was told: a brain's
    he.heard(LONG)
    assert "right" in he.heard("no you are not")                                         # still on his way
    settle(b, 40)
    assert "my body reports" in he.heard("you are lying") and "bottom" in he.truth()[1]
    b.x, b.target = 683.0, None
    assert "right" in he.heard("then do it")
    settle(b, 40)
    assert he.truth()[0]


def test_a_brain_can_give_the_order_too(he, b):  # noqa: F811
    from jarvis.tools.selftools import _BODY, my_body
    ctx = types.SimpleNamespace(extra={"character": he})
    my_body(ctx, "go to the corner", for_minutes=120)
    said = my_body(ctx, "meditate", for_minutes=120)
    assert "12:00" in said and he.order["place"] == "corner" and he.order["pose"] == "meditate"
    assert "min)" in my_body(ctx, "sit", for_minutes=2.5) and he.order["until"] == he.clock() + 150
    for do in _BODY:                                                                     # every option is something he understands
        he.order = None if do != "move again" else he.order or {"place": "", "pose": "", "until": None, "at": 0}
        assert not my_body(ctx, do).startswith("Error"), do
        he.form = "man"


def test_kept_over_a_restart(he, b, tmp_path):  # noqa: F811
    he.heard(LONG)
    again = C.Character(clock=he.at_clock, file=tmp_path / "he.json")
    assert again.order == he.order and again.still


def test_misspelt_and_misheard(he, b):  # noqa: F811
    he.form, b.on = "orb", False
    assert he.heard("change tp an angel") == "Here I am."
    b.on = True
    assert he.heard("I said turn back to the hub.") == "Back to the orb."


def test_closing_himself(he, monkeypatch):
    done = []
    monkeypatch.setattr(C.threading, "Timer", lambda s, fn: types.SimpleNamespace(start=fn))
    he.hud = types.SimpleNamespace(quit=lambda: done.append("quit"), restart=lambda why: done.append("restart"), ctx=types.SimpleNamespace(extra={}))
    for text in ("close ur application", "I meant close AI assistant bot (you)", "close yourself", "restart yourself"):
        assert he.heard(text), text
    assert done == ["quit", "quit", "quit", "restart"]
    for text in ("close the app", "close this program", "close spotify", "shut down", "restart my laptop"):
        assert he.heard(text) is None
    assert len(done) == 4


@pytest.mark.parametrize("text,lie", [("Staying put.", True), ("I'm in the corner, meditating as you asked.", True), ("Turning back to orb now.", True), ("I can't stay put for two hours.", False),
                                      ("Understood. I'm on high alert. If anyone comes near I will make a very loud noise.", True), ("The capital is Nairobi.", False)])
def test_no_claims_without_doing(text, lie):
    from jarvis.agent import Agent
    me = types.SimpleNamespace(ctx=types.SimpleNamespace(extra={}))
    assert Agent._posing(me, text) == lie
    me.ctx.extra["character"] = types.SimpleNamespace(order={"place": "corner"})
    assert not Agent._posing(me, text)


@pytest.mark.parametrize("text,at", [("251", "02:51"), ("251 am", "02:51"), ("251 E.M.", "02:51"), ("2.51 am", "02:51"), ("at 1430", "14:30"), ("2:51 pm", "14:51"), ("in 20 minutes", "02:11")])
def test_times_as_they_are_said(text, at):
    assert f"{when.parse(text, when.datetime(2026, 12, 24, 1, 51)):%H:%M}" == at


def test_alarm_and_guard_need_no_model():
    assert instant.find("Set an alarm for 251 E.M.")[0].__name__ == "_alarm"
    assert instant.find("Alert me when someone else comes close to my laptop. Sound up a very loud noise capable of waking me up. ok?")[0].__name__ == "_guard"
    assert instant.find("alert me when the build is done") is None


def test_who_is_a_stranger():
    from jarvis.tools.eyes import someone_else
    f = lambda name, score, w=90: {"name": name, "score": score, "box": (0, 0, w, w)}  # noqa: E731
    assert not someone_else([]) and not someone_else([f("owner", 0.6)]) and someone_else([f("owner", 0.6), f("unknown", 0.3)])
    assert someone_else([f("unknown", 0.1)]) and not someone_else([f("unknown", 0.32)])   # the owner from an odd side
    assert not someone_else([f("owner", 0.6), f("unknown", 0.1, 20)])                     # far behind
