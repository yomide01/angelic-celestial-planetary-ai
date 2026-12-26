"""Junior in his browser: sees what is really on the page, notices what his actions do, and plays a game he has no engine for.
Everything in a headless Edge with pages from this laptop (tests/game_pages); no window, no internet, no model: `game_eyes` stands in for the one
that sees, and in the golf tests there is none at all. Run:  .venv\\Scripts\\python -m pytest tests/test_gameplay.py -q"""
import io
import logging
import math
import os
import sys
import threading
import time
from types import SimpleNamespace as N

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from headless_browser import HeadlessBrowser, pages  # noqa: E402
from PIL import Image  # noqa: E402

from jarvis import browser_pane  # noqa: E402
from jarvis.core import runtime  # noqa: E402
from jarvis.tools import TOOLS, groups_for, load_builtin_tools  # noqa: E402
from jarvis.tools import browser_effect as fx  # noqa: E402
from jarvis.tools import gameplay as gp  # noqa: E402

load_builtin_tools()


@pytest.fixture(scope="module")
def url():
    with pages() as u:
        yield u


@pytest.fixture(scope="module")
def b():
    with HeadlessBrowser() as x:
        yield x


def context(**extra):
    said = []
    return N(cfg={}, extra={"say_progress": said.append, "request": "play a golf game", **extra}, cancel=None, router=None, notify=said.append,
             confirm=lambda q: False, said=said)


def tool(ctx, b, name, **a):
    was, browser_pane.get_browser = browser_pane.get_browser, lambda: b
    try:
        return TOOLS[name].fn(ctx, **a)
    finally:
        browser_pane.get_browser = was


def html(b, body):
    b.open("about:blank")
    b.js("document.body.innerHTML = %r" % body)


def test_a_scrolled_page_is_seen_where_it_is(b):
    html(b, '<div style="height:3000px;position:relative"><div style="position:absolute;top:1200px;left:300px;width:60px;height:60px;background:#f00"></div></div>')
    b.js("scrollTo(0, 900)")
    img = Image.open(io.BytesIO(b.screenshot())).convert("RGB")
    top = b.js("document.querySelector('div div').getBoundingClientRect().top + 30")
    r, g, _ = img.getpixel((338, int(top)))
    assert r > 200 and g < 60


def test_play_button_in_a_frame_and_canvas_in_a_frame_in_a_frame(b, url):
    ctx = context()
    b.open(url("portal.html?tall=1"))
    b.click("Play now")
    time.sleep(1.0)
    top = b.surfaces()[0]
    canvas = next(d for d in b.surfaces() if d["tag"] == "canvas")
    assert b.js("window.played") == 1 and canvas["frame"] and top["frame"]
    said = tool(ctx, b, "browser", action="read")
    assert "mostly a drawn area (canvas in frame" in said


def test_the_same_dead_click_is_refused_the_third_time(b):
    html(b, '<h1>Nothing here does anything</h1><button onclick="document.body.append(\'yes!\')" style="position:absolute;left:700px;top:500px">Works</button>')
    ctx = context()
    fx.looked(b)
    got = [tool(ctx, b, "browser", action="click", x=362 + 4 * i, y=174) for i in range(3)]
    assert "NOTHING HAPPENED" in got[0] and "NOTHING HAPPENED" in got[1] and got[2].startswith("NOT DONE"), got
    assert "yes!" in tool(ctx, b, "browser", action="click", target="Works").split("Text:")[0]          # another one: done, and it says what is new
    assert not tool(ctx, b, "browser", action="click", x=362, y=174).startswith("NOT DONE")             # the page changed: tried again


def test_a_position_nobody_has_looked_at_is_not_clicked(b, monkeypatch):
    html(b, '<button onclick="window.hit=1" style="position:absolute;left:300px;top:200px;width:200px;height:80px">?</button>')
    b._looked = None
    from jarvis.tools import browser as br
    monkeypatch.setattr(br, "_look", lambda ctx, b, q="": fx.looked(b) or "(the picture)")
    ctx = context()
    assert tool(ctx, b, "browser", action="click", target="400,340").startswith("NOT CLICKED") and not b.js("window.hit")
    tool(ctx, b, "browser", action="click", target="400,340")
    assert b.js("window.hit") == 1


def test_drag_and_key_say_what_they_did(b):
    html(b, '<div id=d style="position:absolute;left:100px;top:100px;width:90px;height:90px;background:#00f"></div>')
    b.js("onmousemove = e => { if (e.buttons) d.style.left = e.clientX - 45 + 'px'; }; onkeydown = e => { if (e.key === 'ArrowDown') d.style.top = '400px'; }; 1")
    ctx = context()
    fx.looked(b)
    assert "PICTURE of the page changed" in tool(ctx, b, "browser", action="drag", x=145, y=207, dx=400)
    assert "PICTURE of the page changed" in tool(ctx, b, "browser", action="press", keys="Down")
    assert "NOTHING HAPPENED" in tool(ctx, b, "browser", action="press", keys="q")


@pytest.mark.parametrize("page, most", [("portal.html?popup=1&slow=2000", 20), ("golf.html?aim=push&text=0", 24)])
def test_golf_is_played_to_the_end_without_any_model(b, url, page, most, caplog):
    caplog.set_level(logging.INFO, "junior.games")
    ctx = context()
    t0 = time.time()
    said = tool(ctx, b, "play_game", game="mini golf", url=url(page), minutes=3)
    fr = next((f for f in b._live_frames() if "golf.html" in f.url), None)
    truth = b._frame_js(fr, "window.__golf") if fr else b.js("window.__golf")
    print(f"\n{page}: {time.time() - t0:.0f} s\n{said}\n{ctx.said}\n" + "\n".join(r.getMessage() for r in caplog.records))
    caplog.clear()
    assert truth["holed"] == 3 and truth["screen"] == "done" and truth["total"] <= most
    assert said.startswith("RESULT") and f"3 holes done, {truth['total']} shots" in said
    assert not b.js("window.clickedSubscribe") and any("starting" in x for x in ctx.said) and any(x.startswith("Hole 1") for x in ctx.said)


def test_way_goes_round_a_wall():
    import numpy as np
    img = np.zeros((300, 500, 3), np.uint8)
    img[20:280, 20:480] = (60, 170, 90)
    img[20:200, 240:256] = (100, 60, 30)
    (x, y), last = gp.way(img, (80, 100), (420, 100), 6, 9)
    assert not last and y > 200
    assert gp.way(img, (80, 250), (420, 250), 6, 9) == ((420, 250), True)


def test_swing_learns_strength_and_side():
    s = gp.Swing("pull_back", 600, 400)
    s.learn(s.pull((0, 0), (100, 0), 100), [(0, 0), (-60, 0), (-300, 0)], (100, 0))           # it went the other way, three times too far
    dx, dy = s.pull((0, 0), (100, 0), 100)
    assert dx > 0 and abs(dy) < 1 and math.hypot(dx, dy) < 20


def test_by_eye_a_dead_action_is_refused_and_he_stops_honestly(b, url):
    asked = []

    def eyes(prompt, jpg):
        asked.append(prompt)
        if "Work the game out" in prompt:
            return '{"screen": "playing", "press": null, "game": "a mystery", "goal": "unknown", "controls": "click", "pace": "turns", "aim": null}'
        return 'Sure: {"screen": "playing", "better": false, "score": "", "do": [{"act": "click", "x": 50, "y": 900}]}'
    said = tool(context(game_eyes=eyes), b, "play_game", game="mystery puzzle", url=url("golf.html"))
    assert said.startswith("NOT FINISHED") and "did nothing" in said and any("REFUSED" in p for p in asked) and len(asked) < 10, said


def test_only_a_page_with_the_game_they_named_is_opened(b, monkeypatch):
    from jarvis.tools import web
    monkeypatch.setattr(web, "web_search", lambda *a: "https://www.crazygames.com/game/desert-to-forest\nhttps://poki.com/en/g/mini-golf-world x")
    assert gp.find_page(context(), b, "play a mini golf game") == "https://poki.com/en/g/mini-golf-world"
    assert gp.asked_words("play the latest game online") == []


def test_a_runner_is_played_with_reflexes(b, url):
    """The stand-in for the model only says where to watch; the jumps come from the laptop itself."""
    def eyes(prompt, jpg):
        if "Work the game out" in prompt:
            return '{"screen": "playing", "press": null, "game": "a runner", "goal": "jump over blocks", "controls": "Space jumps", "pace": "fast", "aim": null}'
        time.sleep(1.5)
        on = b.js("window.__run.on")
        return ('{"screen": "%s", "press": null, "start_key": "Space", "score": "%s", "plan": "jump blocks", "script": [], '
                '"watch": {"box": [215, 720, 262, 820], "keys": ["Space"], "seconds": 0.05}}' % ("playing" if on else "over", b.js("window.__run.passed")))
    ctx = context(game_eyes=eyes)
    said = tool(ctx, b, "play_game", game="runner", url=url("runner.html"), minutes=1.1)
    truth = b.js("window.__run")
    print("\n" + said, ctx.said, truth["best"], "passed at best in", truth["tries"], "tries")
    assert truth["best"] >= 6, truth
    assert not b._down


def test_golf_with_a_moving_camera_is_aimed_by_eye(b, url):
    """No measuring here (the eyes say the target is elsewhere than any dark disc): one look per shot, strength corrected from the last."""
    n = []

    def eyes(prompt, jpg):
        g = b.js("window.__golf")
        if "Work the game out" in prompt:
            b.js("window.__golf.screen === 'menu' && start(0)")
            return '{"screen": "playing", "game": "3D golf", "controls": "drag back", "pace": "aim", "aim": {"ball": [500, 990], "target": [20, 20], "how": "pull_back"}}'
        n.append(1)
        if g["holed"] or g["screen"] != "play":
            return '{"screen": "won", "ball": null, "target": null, "score": "1 hole"}'
        left = 620 - g["x"]
        last = "none" if len(n) == 1 else "short" if left > 0 else "too far"
        return '{"screen": "playing", "press": null, "ball": [%d, %d], "target": [775, 460], "distance": null, "last": "%s", "side": "ok", "score": ""}' % (g["x"] / .8, g["y"] / .5, last)
    said = tool(context(game_eyes=eyes), b, "play_game", game="golf", url=url("golf.html"), minutes=1.5)
    print("\n" + said)
    assert said.startswith("RESULT: I WON") and len(n) <= 14


def test_stops_within_a_second(b, url):
    ctx, ev, box = context(game_eyes=lambda p, j: '{"screen": "playing", "pace": "turns", "do": [{"act": "wait", "seconds": 6}]}'), threading.Event(), {}
    ctx.cancel = ev
    was, browser_pane.get_browser = browser_pane.get_browser, lambda: b
    th = threading.Thread(target=lambda: box.update(r=runtime.execute(lambda: TOOLS["play_game"].fn(ctx, game="cards", url=url("golf.html")), timeout=60, cancel=ev)))
    th.start()
    time.sleep(6)
    t0 = time.time()
    ev.set()
    th.join(5)
    browser_pane.get_browser = was
    assert box["r"].status == "cancelled" and time.time() - t0 < 1.0


@pytest.mark.parametrize("text", ["play a golf game", "play the latest game online", "Play a game for me"])
def test_asking_for_a_game_brings_the_game_tools(text):
    assert "games" in groups_for(text), groups_for(text)
