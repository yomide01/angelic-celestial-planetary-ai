"""Telling Junior to go. On 26 December he closed Claude when he was told to switch HIMSELF off, and then said he had gone."""
import types

import pytest

from jarvis import instant, leave
from jarvis.tools import apps, selftools


@pytest.mark.parametrize("text", [
    "off yourself for the day. You are no longer needed.", "I mean switch yourself off. Like close your application", "Close yourself junior.I no longer need you for the day.",
    "shut yourself down", "turn yourself off", "close ur application", "I meant close AI assistant bot (you)", "switch off junior", "close AAT Junior", "Good night. Turn off yourself",
    "quit your own app please", "power off yourself junior", "can you close yourself", "close the AAT junior application", "you can now go off", "not claude, close yourself"])
def test_he_is_meant(text):
    assert leave.asked(text) == "quit"
    assert instant.find(text)[0] is instant._self_exit


@pytest.mark.parametrize("text", [
    "close yourself at 10pm", "close the app", "close this program", "close spotify", "shut down", "restart my laptop", "turn off the lights", "don't close yourself", "stop", "end",
    "close your panel", "close your browser", "turn off your voice", "Open chrome. Then close yourself", "send the mail to Tunde. close yourself", "stop talking", "close claude",
    "switch off the wifi", "close your eyes", "can you close yourself when the download ends", "off", "go off topic", "stop the music junior", "how do i close you"])
def test_something_else_is_meant(text):
    assert leave.asked(text) == ""


def test_restart():
    assert all(leave.asked(t) == "restart" for t in ("restart yourself", "reboot junior", "please restart yourself now"))


class DB:
    def __init__(self, *said):
        self.rows = [{"id": n, "request": t} for n, t in enumerate(said, 1)]

    def task(self, i):
        return self.rows[i - 1]

    def recent_tasks(self, n):
        return self.rows[::-1][:n]


def _ctx(*said):
    return types.SimpleNamespace(cfg={}, extra={"taskdb": DB(*said), "task_id": len(said), "hud": types.SimpleNamespace(quit=lambda: None, restart=lambda why: None)})


@pytest.fixture
def world(monkeypatch):
    done = []
    monkeypatch.setattr(selftools, "self_control", lambda ctx, action: done.append(action) or "Closing myself down now.")
    monkeypatch.setattr(apps, "running", lambda name: done.append("looked for " + name) or [])
    monkeypatch.setattr(apps, "_top_windows", lambda: [])
    return done


def test_the_app_in_front_is_never_closed_instead_of_him(world):
    assert "Closing myself" in apps.close_app(_ctx("i want you to switch your whole self off now, close your application"), "Junior")
    assert "Closing myself" in apps.close_app(_ctx("I mean switch yourself off. Like close your application"), "claude")
    assert world == ["quit", "quit"]


def test_an_app_nobody_mentioned_stays_open(world):
    assert "nothing was closed" in apps.close_app(_ctx("make the title of this document bold and bigger"), "claude")
    assert not world
    apps.close_app(_ctx("close the browser and the music"), "chrome")
    assert world == ["looked for chrome"]


def test_not_claude_i_mean_you():
    said = "Not claude, i mean AAT junior application which is you"
    fn, m = instant.find(said)
    ran = []
    run = types.SimpleNamespace(text=said, ctx=_ctx("I mean switch yourself off. Like close your application", said))
    call = type("Run", (), {"text": said, "ctx": run.ctx, "__call__": lambda self, tool, args: ran.append((tool, args)) or "Closing."})()
    assert fn(call, m) == "Closing." and ran == [("self_control", {"action": "quit"})]
    call.ctx = _ctx("who won the match?", said)
    assert fn(call, m) is None and len(ran) == 1


def test_he_finishes_his_goodbye():
    import threading
    import time
    gone, voice = threading.Event(), types.SimpleNamespace(speaking=False)
    ctx = types.SimpleNamespace(extra={"hud": types.SimpleNamespace(quit=gone.set, speaker=voice)})
    assert "Closing myself" in selftools.self_control(ctx, "quit")
    time.sleep(0.4)
    voice.speaking = True
    assert not gone.wait(1.2)
    voice.speaking = False
    assert gone.wait(1)
