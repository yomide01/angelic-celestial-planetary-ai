"""Junior as the home screen: what you say to get it and to leave it, what it lists, and what its page may open. No window is opened here."""
import sys
import time
import types
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis import instant  # noqa: E402
from jarvis.hud import homescreen as H  # noqa: E402


@pytest.mark.parametrize("text,off", [("be my home screen", False), ("Junior, replace my home screen completely and act like my home screen", False), ("act like my home screen", False),
                                      ("open home screen", False), ("bring back my normal home screen", True), ("stop being my home screen", True), ("leave home screen", True)])
def test_what_you_say(text, off):
    fn, m = instant.find(text)
    assert fn is instant._home_screen and bool(m.group("off")) is off


@pytest.mark.parametrize("text", ["show me the desktop", "open my desktop folder", "go to my desktop", "what is on my home screen?", "change my desktop background"])
def test_other_requests_are_not_it(text):
    hit = instant.find(text)
    assert hit is None or hit[0] is not instant._home_screen


def _hud(shown):
    calls = []
    home = types.SimpleNamespace(shown=shown, on=lambda: calls.append("on") or not shown, off=lambda: calls.append("off") or shown)
    return types.SimpleNamespace(home=home), calls


def test_the_setting_and_leaving_when_it_is_not_there():
    from jarvis.tools.pc_settings import pc_settings
    hud, calls = _hud(False)
    ctx = types.SimpleNamespace(extra={"hud": hud})
    assert pc_settings(ctx, "home_screen", "on").startswith("I'm your home screen now") and calls == ["on"]
    assert pc_settings(ctx, "home_screen", "sideways").startswith("Error")
    run = lambda name, args: pc_settings(ctx, **args)
    run.ctx = ctx
    fn, m = instant.find("bring back my normal desktop")
    assert fn(run, m) is None                        # it isn't there: a brain works out what you mean


def test_the_desktop_is_listed_and_only_that_can_be_opened(tmp_path, monkeypatch):
    for n in ("Zeta.lnk", "notes.txt"):
        (tmp_path / n).write_text("x")
    (tmp_path / "Work").mkdir()
    monkeypatch.setattr(H, "desktop_folders", lambda: [tmp_path])
    monkeypatch.setattr(H, "picture", lambda what: "")
    opened = []
    monkeypatch.setattr(H.os, "startfile", opened.append, raising=False)
    monkeypatch.setattr(H.subprocess, "Popen", lambda a, **k: opened.append(a[-1]))
    h = H.HomeScreen(None)
    assert [i["name"] for i in h.items()] == ["This PC", "Recycle Bin", "Work", "Zeta", "notes.txt"]
    assert h.open_item(4) and opened == [str(tmp_path / "notes.txt")]
    assert h.open_item(1) and opened[-1].startswith("::{645FF040")
    for bad in (99, -1, "C:\\Windows\\System32\\cmd.exe", None):
        assert not h.open_item(bad) and not h.open_app(bad)
    assert len(opened) == 2


def test_the_agenda_says_the_day():
    now = datetime.now()
    rows = [{"due": now.timestamp(), "text": "call home", "kind": "reminder"}, {"due": (now + timedelta(days=1)).timestamp(), "text": "", "kind": "alarm"}]
    out = H.agenda(types.SimpleNamespace(pending=lambda: rows))
    assert out[0] == {"when": f"{now:%H:%M}", "text": "Call home"} and out[1]["when"].startswith("Tomorrow ") and out[1]["text"] == "Alarm"
    assert H.agenda(None) == []


def test_readings_are_shared_not_repeated():
    a = H.vitals(types.SimpleNamespace(router=None))
    t = time.time()
    assert H.vitals(types.SimpleNamespace(router=None)) is a and time.time() - t < 0.05
    assert 0 <= a["cpu"] <= 100 and 0 < a["ram"] <= 100


def test_only_what_the_page_needs_is_sent_to_it():
    sent = []
    h = H.HomeScreen(types.SimpleNamespace(_js=lambda w, e: sent.append(e["type"])))
    h.event({"type": "reply", "text": "x"})
    assert sent == []                                # not shown: nothing is sent
    h.window = object()
    for kind in ("reply", "permission", "question", "setup", "state"):
        h.event({"type": kind})
    assert sent == ["reply", "state"]
