"""Junior's orb: every state has its own picture and moves, it rests when nothing happens, and the icon and the orb he folds into are the same thing."""
import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from jarvis.hud import pixel, spirit

WEB = Path(__file__).resolve().parents[1] / "jarvis" / "hud" / "web"
CLOCK = """(() => { let t = 1000, id = 1; const q = new Map(), T = new Map(); window.frames_ = 0;
 performance.now = () => t; window.requestAnimationFrame = f => (q.set(++id, f), id); window.cancelAnimationFrame = i => q.delete(i);
 window.setTimeout = (f, w) => (T.set(++id, [t + (w || 0), f]), id); window.clearTimeout = i => T.delete(i);
 window.play = s => { const end = t + s * 1000; while (t < end) { t += 1000 / 60; for (const [i, [w, f]] of [...T]) if (w <= t) { T.delete(i); f(); }
   const now = [...q.values()]; q.clear(); for (const f of now) { f(t); window.frames_++; } } const n = window.frames_; window.frames_ = 0; return n; }; })();"""


@pytest.fixture(scope="module")
def edge():
    api = pytest.importorskip("playwright.sync_api")
    with api.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="msedge", headless=True)
        except api.Error as e:
            pytest.skip(f"no Edge to draw with: {e}")
        yield b
        b.close()


@pytest.fixture
def orb(edge):
    """An orb on a clock of its own: tell(event), play(seconds) -> frames drawn, see() -> picture."""
    c = edge.new_context(viewport={"width": 210, "height": 210})
    page, wrong = c.new_page(), []
    page.on("pageerror", lambda e: wrong.append(str(e)))
    page.add_init_script(CLOCK)
    page.goto((WEB / "dot.html").as_uri())

    class Orb:
        tell = staticmethod(lambda **e: page.evaluate("e => window.junior.onEvent(e)", e))
        play = staticmethod(lambda s: page.evaluate("s => window.play(s)", s))
        see = staticmethod(lambda: np.asarray(Image.open(io.BytesIO(page.screenshot(omit_background=True))).convert("RGBA")).astype(int))
        size = staticmethod(lambda n: page.set_viewport_size({"width": n, "height": n}))
    yield Orb
    c.close()
    assert not wrong


def test_every_state_looks_different_and_moves(orb):
    looks = {}
    for state in ("idle", "listening", "thinking", "working", "speaking", "song", "asking", "error", "offline"):
        orb.tell(type="state", state=state)
        orb.play(2)
        looks[state] = orb.see()
        orb.play(1)
        assert np.abs(orb.see() - looks[state]).sum() > 0, state
        assert looks[state][2, 2, 3] == 0 and looks[state][105, 60, 3] > 200, state        # see-through outside, solid glass inside
    names = list(looks)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            assert (np.abs(looks[a] - looks[b]).sum(2) > 60).mean() > 0.02, (a, b)


@pytest.mark.parametrize("state", ["listening", "speaking"])
def test_loudness_shows(orb, state):
    orb.tell(type="state", state=state)
    orb.play(2)
    soft = orb.see()[..., 3].sum()
    orb.tell(type="level", v=0.9)
    orb.play(0.5)
    assert orb.see()[..., 3].sum() > soft * 1.02


def test_it_spares_the_laptop(orb):
    orb.play(2)
    assert orb.play(5) <= 5 * 15                                               # at rest: slow
    orb.tell(type="state", state="thinking")
    assert 5 * 24 <= orb.play(5) <= 5 * 33                                     # at work: about 30 a second
    orb.tell(type="state", state="idle")
    orb.play(110)
    assert orb.play(5) == 0                                                    # left alone: nothing at all
    orb.tell(type="state", state="listening")
    assert orb.play(1) > 20                                                    # and it wakes at once
    orb.tell(type="vanish")
    orb.tell(type="state", state="thinking")
    assert orb.play(2) == 0                                                    # hidden
    orb.tell(type="appear")
    assert orb.play(1) > 20


def test_tools_make_it_work_and_answers_end_it(orb):
    def green(pic):
        return pic[..., 1].sum() / pic[..., 2].sum()
    orb.tell(type="state", state="thinking")
    orb.play(2)
    thinking = green(orb.see())
    orb.tell(type="tool", label="Reading a file")
    orb.play(2)
    assert green(orb.see()) > thinking * 1.2
    orb.tell(type="tool_done")
    orb.play(2)
    assert green(orb.see()) < thinking * 1.1


def test_the_small_window(orb):
    orb.size(56)
    orb.play(2)
    pic = orb.see()
    assert pic.shape[:2] == (56, 56) and pic[28, 28, :3].sum() > 450 and pic[2, 2, 3] == 0


def test_the_orb_he_folds_into():
    he, pose = spirit.Spirit(), dict(pixel.REST)
    for px in (1, 2, 3):
        pic = he.folding(pose, 1.0, 0.0, px, spirit.TINTS[""])
        assert pic.dtype == np.uint8 and pic.shape == (pixel.H * px, pixel.W * px, 4) and (pic[..., :3] <= pic[..., 3:]).all()
    cx, cy, r = pixel.CX * 3, pixel.ORB_Y * 3, 21
    ball = pic[cy - r:cy + r, cx - r:cx + r].astype(int)
    lit = ball[..., :3].sum(2)
    assert ((lit < 200) & (ball[..., 3] > 200)).mean() > 0.1 and (lit > 600).mean() > 0.05       # dark glass, and light in it
    assert not np.array_equal(pic, he.folding(pose, 1.6, 0.0, 3, spirit.TINTS[""]))              # it turns


def test_the_icon_has_every_size():
    with Image.open(WEB / "junior.ico") as i:
        assert i.info["sizes"] == {(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)}
        for n in (16, 32, 256):
            a = np.asarray(i.ico.getimage((n, n)).convert("RGBA"))
            assert a.shape == (n, n, 4) and a[0, 0, 3] == 0 and a[n // 2, n // 2, 3] > 240
