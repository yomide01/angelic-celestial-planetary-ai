"""He says what he is doing, answers from the quicker model, and doesn't answer talk that isn't for him."""
import sys
import threading
import time
import types
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis import brains as B  # noqa: E402
from jarvis.hud import butler, forme  # noqa: E402


# ── reports ──
def test_a_long_job_is_announced_and_a_quick_one_is_not(monkeypatch):
    monkeypatch.setattr(butler, "FIRST", 0.15)
    monkeypatch.setattr(butler, "GAPS", (0.3,))
    said = []
    r = butler.Reporter(said.append)
    r.begin()
    r.done()
    time.sleep(0.3)
    assert said == []
    r.begin()
    r.on_tool("browser", {"action": "open", "url": "https://www.crazygames.com/game/x"})
    time.sleep(0.25)
    assert said == ["I'm opening crazygames.com, sir."]
    r.on_tool("play_game", {})
    time.sleep(0.45)
    r.done()
    assert said[1] == "Still on it, sir: I'm playing the game."
    n = len(said)
    time.sleep(0.4)
    assert len(said) == n


def test_small_actions_are_not_worth_a_word():
    assert butler.doing("use_tools", {}) == "" and butler.doing("open_app", {"name": "Notepad"}) == "opening Notepad"


# ── who is meant ──
@pytest.mark.parametrize("text,want", [("Junior, open Chrome", True), ("what time is it, Junior?", True), ("okay Junior", True), ("I told Junior to play a game", None),
                                       ("Junior is so slow", None), ("Junior's voice is nice", None), ("open Chrome", False), ("Junior is it raining?", None)])
def test_called_or_only_mentioned(text, want):
    assert forme.called(text) is want or (text.endswith("raining?") and forme.called(text) in (True, None))


def test_far_away_talk_is_not_for_him():
    from jarvis.hud import listen
    hud = types.SimpleNamespace(hcfg={}, state="idle", busy=False)
    li = listen.Listener(hud, {"hud": {}})
    t = np.arange(16000) / 16000
    near, far = ((np.sin(2 * np.pi * 200 * t) * 32767 * a).astype(np.int16) for a in (0.03, 0.0012))
    assert not li._far(near) and li._far(far)
    li.usual_db = -20.0
    assert li._far((np.sin(2 * np.pi * 200 * t) * 32767 * 0.008).astype(np.int16))


# ── the quicker model ──
def _brain(name, seconds, provider="nvidia", **kw):
    b = B.Brain(name=name, provider=provider, base_url="http://x/" + provider, api_key="k", model=kw.pop("model", "nvidia/nemotron-3.5-super-vl-120b-a12b"), **kw)
    b.group = kw.get("group", "main")
    b.seconds = seconds
    return b


def _reply(text="hi"):
    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(content=text, tool_calls=None), finish_reason="stop")], usage=None, model=None)


def test_a_sister_without_a_limit_is_raced(monkeypatch):
    slow = _brain("main", 5.0, model="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning")
    quick = _brain("main~super", 0.1)
    r = B.BrainRouter([slow, quick], notify=lambda m: None)
    r.free_hedge = 0.2
    monkeypatch.setattr(B.net, "offline", lambda: False)
    monkeypatch.setattr(B.net, "online", lambda *a, **k: True)
    asked = []

    def call(b, *a, **k):
        asked.append(b.name)
        time.sleep(b.seconds)
        return _reply(b.name)
    monkeypatch.setattr(r, "_call", call)
    monkeypatch.setattr(r, "_next", lambda *a, **k: slow)
    t = time.time()
    b, resp = r.complete(lambda b: [{"role": "user", "content": "hi"}], role="executor", cancel=threading.Event())
    assert b.name == "main~super" and time.time() - t < 1.5 and asked == ["main", "main~super"]


def test_an_overloaded_model_is_not_the_first_choice_for_a_while():
    good, bad = _brain("a", 0), _brain("b", 0)
    r = B.BrainRouter([good, bad], notify=lambda m: None)
    before = r._worth(bad, "executor", time.time())
    r._handle_failure(bad, "server", 5, "503", set(), {})
    assert r._worth(bad, "executor", time.time()) < before - 2
    bad.timed_at -= 7300
    assert r._worth(bad, "executor", time.time()) == before


def test_search_takes_the_first_good_answer(monkeypatch):
    import ddgs

    from jarvis.tools import web

    class Fake:
        def __init__(self, *a, **k):
            pass

        def text(self, q, max_results, backend):
            if backend == "brave":
                return [{"title": "x", "href": "/go/v1/abc", "body": ""}] * 5       # broken links don't count
            if backend == "yahoo":
                time.sleep(0.2)
                return [{"title": f"r{i}", "href": f"https://e.com/{i}", "body": "b"} for i in range(5)]
            raise AssertionError("not needed")
    monkeypatch.setattr(ddgs, "DDGS", Fake)
    t = time.time()
    out = web.web_search(types.SimpleNamespace(extra={}), "golf")
    assert "https://e.com/0" in out and "/go/v1" not in out and time.time() - t < 2
