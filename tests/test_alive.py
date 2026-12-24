"""Junior on his own: flying, guarding his folder, reading along, looking after the laptop, what was left unfinished. No window, model or real file of yours."""
import math
import os
import time
import types

import pytest

from jarvis import caretaker, home, initiative, observer
from jarvis import character as C
from jarvis.hud import body, pixel
from tests.test_character import Clock, live


# ── flying ──
@pytest.fixture
def b():
    x = body.Body(x=300)
    x.area, x.px, x.dpi = (0, 0, 1366, 728), 2, 96
    x._front, x._cursor = (lambda: (0, 0, 1366, 728)), (lambda: (683, 300))
    x.drag, x.fold, x.fade, x.step_end, x.hold_as, x.until, x.target = 0.0, None, None, 0.0, "", 0.0, None
    x._home()
    x.on = x.wanted = True
    return x


def fly(b, seconds=20.0, dt=0.042):
    """Let him fly; the places he passes."""
    way = []
    for _ in range(int(seconds / dt)):
        moving = b._travel(b.actor, dt)
        b.actor.step(dt)
        way.append((b.x, b.y))
        if not moving:
            break
    return way


def test_he_arrives_on_an_arc_and_stays_on_the_screen(b):
    for x, high in ((1200, 400), (100, 0), (700, 560), (1300, 10)):
        b._walk_to(x, high)
        a = (b.x, b.y)
        way = fly(b)
        assert abs(b.x - b._inside(x)) < 1 and abs(b.y - (728 - high)) < 4 and len(way) * 0.042 < 15
        n = math.hypot(b.x - a[0], b.y - a[1])
        off = max(abs((p[0] - a[0]) * (b.y - a[1]) - (p[1] - a[1]) * (b.x - a[0])) / n for p in way)
        assert off > 6                                                       # not a straight line
        assert all(0 <= p[0] <= 1366 and 728 - b._top() - 1 <= p[1] <= 728 for p in way)


def test_a_loop_ends_where_it_began(b):
    b.high = 200
    b.y = 528.0
    b.plan.append({"do": "loop", "for": 2.3})
    b._steps(b.actor, 1.0)
    at, way = (b.x, b.y), fly(b, 4)
    assert (b.x, b.y) == at and max(math.hypot(x - at[0], y - at[1]) for x, y in way) > 60


def test_he_roams_but_not_in_the_way(b):
    b.free, inside = 1, 0
    for i in range(60):
        x, high = b._somewhere()
        l, t, r, bot = b.rect(x, high)
        inside += 0.2 * 1366 < (l + r) / 2 < 0.8 * 1366 and (t + bot) / 2 > 0.12 * 728
    assert inside <= 6                                                       # while you work: hardly ever over the middle
    b.free, b.roam_at = 0, 1.0
    b._roam(1e9)
    assert b.target is None
    b.free = 2
    b._roam(1e9)
    assert b.target is not None


def test_every_move_has_a_body():
    for m in set(C.MOVES) - {"walk", "look", "turn", "wait", "smile", "frown"}:
        a = pixel.Actor()
        assert hasattr(a, "_g_" + m) or hasattr(a, "_" + m) or m == "stand", m
        a.set("stand", m)
        for _ in range(60):
            a.step(0.05)
        assert all(math.isfinite(v) for v in a.p.values()), m


# ── his folder ──
def test_he_knows_his_folder(tmp_path):
    root = tmp_path / "AI BOT"
    (root / "jarvis").mkdir(parents=True)
    (root / "data").mkdir()
    (root / "jarvis" / "brains.py").write_text("x")
    (root / "config.yaml").write_text("a: 1")
    told = []
    h = home.Home(lambda *a: told.append(a), root=root)
    h.own_until = 0
    h.tick(1, "chrome.exe", "brains.py - GitHub - Google Chrome")
    h.tick(2, "notepad.exe", "config.yaml - Notepad")                        # any project has one
    assert told == []
    h.tick(3, "code.exe", "brains.py - AI BOT - Visual Studio Code")
    assert told == [("open", "jarvis/brains.py", True)]
    (root / "jarvis" / "brains.py").write_text("changed")
    (root / "data" / "hud.log").write_text("mine")
    h.tick(3, "code.exe", "brains.py - AI BOT - Visual Studio Code")
    (root / "config.yaml").unlink()
    h.tick(4, "winword.exe", "essay.docx - Word")
    assert [t[0] for t in told[1:]] == ["changed", "gone", "left"]
    h.busy = lambda: True                                                    # his own work is no news
    (root / "jarvis" / "brains.py").write_text("by himself this time")
    h.tick(4, "winword.exe", "essay.docx - Word")
    assert len(told) == 4
    assert home.inside(str(root / "jarvis"), root) and not home.inside(str(tmp_path / "AI BOTTLE"), root)


def test_the_news_reaches_him(tmp_path):
    """The whole way: folder watcher, app, character."""
    from jarvis.hud.app import Hud
    clock = Clock("2026-12-21T10:00")
    he = C.Character(clock=clock, file=tmp_path / "he.json")
    hud = types.SimpleNamespace(character=he)
    for kind in ("near", "open", "changed", "gone", "left"):
        clock.t += 300
        Hud.him(hud, "feel", "home", kind=kind, what="jarvis/a.py", front=True)
    Hud.him(hud, "feel", "cared", done=["cleared 3 files"], found=[])
    assert len([e for e in he.log if e["kind"] == "said"]) == 5 and he.to_tell


def test_he_defends_himself_more_and_more(tmp_path):
    clock = Clock("2026-12-21T10:00")
    he = C.Character(clock=clock, file=tmp_path / "he.json")
    live(he, clock, 2)
    did = []
    for kind, what in (("near", "folder"), ("open", "jarvis/a.py"), ("open", "jarvis/b.py"), ("changed", "jarvis/b.py"), ("gone", "jarvis/b.py")):
        he.feel("home", kind=kind, what=what)
        got = live(he, clock, 1.2)
        did.append(next(" ".join(s["do"] for s in d[1]) for d in got if d[0] == "home"))
    assert "guard" in did[0] and "inspect" in did[1] and "fight" in did[2] and did[3].startswith("scared") and "fight" in did[3] and "hide" in did[4]
    said = [e["text"] for e in he.log if e["kind"] == "said"]
    assert len(set(said)) == 5 and "b.py" in said[-1]
    he.heard("be still")
    he.feel("home", kind="open", what="jarvis/c.py")
    assert not [d for d in live(he, clock, 1) if d[0] == "home"]


def test_he_is_lively(tmp_path):
    clock = Clock("2026-12-21T10:00")
    he = C.Character(clock=clock, file=tmp_path / "he.json")
    did = [d for _ in range(12) for d in live(he, clock, 5, app="Word", title="cv.docx - Word", idle=5.0)]
    moves = {s["do"] for d in did for s in d[1]}
    assert 8 <= len(did) <= 40 and len(moves) >= 7


@pytest.mark.parametrize("text,mine", [("do a backflip", True), ("Junior, do a trick", True), ("fly around", True), ("stop watching my screen", False), ("bow", True), ("fight", True),
                                       ("flip the image", False), ("magic mouse price", False), ("clap for me", True), ("watch my screen recording", False), ("guard your folder", True)])
def test_moves_on_request(tmp_path, text, mine):
    he = C.Character(clock=Clock("2026-12-21T10:00"), file=tmp_path / "he.json")
    assert (he.heard(text) is not None) == mine


# ── reading along ──
def seer(cfg=None):
    told, clock = [], Clock("2026-12-21T10:00")
    mind = types.SimpleNamespace(notice=lambda kind, what, weight, again, still=None: told.append((kind, what, still)))
    kept = {}
    hud = types.SimpleNamespace(hcfg=cfg or {}, ctx=types.SimpleNamespace(extra={"initiative": mind}), locked=False, busy=False, _state_get=lambda k, d=None: kept.get(k, d),
                                _state_set=lambda k, v: kept.update({k: v}))
    return observer.Observer(hud, clock), clock, told, hud


def test_private_things_are_never_read():
    o, _, _, hud = seer()
    for app, title in (("Google Chrome", "Sign in - Google Accounts"), ("WhatsApp", "WhatsApp"), ("Google Chrome", "Inbox (3) - Gmail"), ("Google Chrome", "GTBank Internet Banking"), ("Microsoft Edge", "x - InPrivate")):
        hud.ctx.extra["screen"] = types.SimpleNamespace(current={"app": app, "title": title})
        assert o._window() is None, title
    hud.ctx.extra["screen"] = types.SimpleNamespace(current={"app": "Word", "title": "essay.docx - Word"})
    assert o._window()
    assert "stopped" in o.switch(False) and o._window() is None
    assert observer.Observer(hud).on is False                                # after a restart too


def test_an_error_that_stays_is_noticed_once():
    o, clock, told, _ = seer()
    for _ in range(12):
        clock.t += 15
        o.take("VS Code", "shop.py - Visual Studio Code", ["total = add(a, b)", "NameError: name 'ad' is not defined on line 14"])
    assert len(told) == 1 and "NameError" in told[0][1] and told[0][2]()
    for _ in range(4):
        clock.t += 15
        o.take("VS Code", "shop.py - Visual Studio Code", ["total = add(a, b)", "42"])
    assert not told[0][2]()


def test_he_wonders_whether_he_can_help_and_hides_secrets():
    o, clock, told, _ = seer({"help_every_minutes": 10})
    for i in range(50):
        clock.t += 15
        o.take("Excel", "sales.xlsx - Excel", [f"row {i}", "password: hunter22", "sum by hand"])
        o.maybe_offer()
    assert len(told) == 1 and "sales.xlsx" in told[0][1] and "hunter22" not in told[0][1]
    assert "sales.xlsx" in o.story() and "hunter22" not in o.story()


# ── looking after the laptop ──
def test_only_old_leftovers_go(tmp_path):
    old = time.time() + 5                                                    # everything here counts as older than this
    for p in ("a.tmp", "x/b.log", "x/y/c.dat", "essay.docx", "x/photo.jpg", "claude/session.tmp"):
        f = tmp_path / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("12345")
    n, size = caretaker.sweep(tmp_path, old)
    left = {str(p.relative_to(tmp_path)).replace(os.sep, "/") for p in tmp_path.rglob("*") if p.is_file()}
    assert (n, size) == (3, 15) and left == {"essay.docx", "x/photo.jpg", "claude/session.tmp"} and not (tmp_path / "x" / "y").exists()
    (tmp_path / "new.tmp").write_text("1")
    assert caretaker.sweep(tmp_path, time.time() - 60) == (0, 0)


def test_links_are_not_followed(tmp_path):
    there, here = tmp_path / "precious", tmp_path / "temp"
    there.mkdir()
    here.mkdir()
    (there / "keep.tmp").write_text("1")
    if os.system(f'mklink /J "{here / "link"}" "{there}" >nul 2>&1'):
        pytest.skip("no junctions here")
    caretaker.sweep(here, time.time() + 5)
    assert (there / "keep.tmp").exists()


@pytest.mark.parametrize("ask,answer,lie", [("clean my laptop", "Consider it done.", True), ("tidy up the desktop", "I'm on it.", True), ("sort the files", "All set!", True),
                                            ("play the next one", "Done.", True), ("what's a good name for a cat?", "Milo.", False), ("clean my laptop", "I can't do that right now.", False),
                                            ("how are you?", "I'm good. Yourself?", False), ("explain gravity", "Mass bends space.", False), ("make me a sentence", "The sun is up.", False)])
def test_no_done_without_doing(ask, answer, lie):
    from jarvis.core import orchestrator as o
    assert o.made_up(ask, [], [], answer) is lie


@pytest.mark.parametrize("text,name", [("clean my laptop", "_care"), ("Junior, please clean up my laptop and tell me what you did", "_care"), ("give my laptop a check-up", "_care"),
                                       ("what have you done for my laptop?", "_cared"), ("what have you seen on my screen in the last few minutes?", "_saw"), ("clean my laptop bag list", None),
                                       ("clean the data in sales.xlsx", None)])
def test_care_needs_no_model(text, name):
    from jarvis import instant
    hit = instant.find(text)
    assert (hit[0].__name__ if hit else None) == name


# ── left unfinished ──
def test_what_was_dropped():
    log, now = initiative.DayLog.__new__(initiative.DayLog), time.time()
    log.lock = __import__("threading").Lock()
    log.days = {"2026-12-20": [[now - 90000, now - 88000, "Word", "proposal.docx"], [now - 90000, now - 88000, "Google Chrome", "Funny cats - YouTube"],
                               [now - 90000, now - 89900, "Word", "short.docx"], [now - 80000, now - 78000, "VS Code", "shop.py"]],
                "2026-12-21": [[now - 600, now - 60, "VS Code", "shop.py"]]}
    assert [x["what"] for x in log.dropped(now)] == ["proposal.docx"]


def test_only_company_uses_the_chatty_rules():
    sent = []

    def complete(build, **k):
        sent.append((build(None)[0]["content"], k["only"]))
        return None, types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(content='{"say": null, "do": null}'))])
    mind = initiative.Initiative.__new__(initiative.Initiative)
    mind.lock, mind.said, mind.greeted = __import__("threading").RLock(), [], []
    mind.day = types.SimpleNamespace(brief=lambda: "")
    mem = types.SimpleNamespace(profile_facts=lambda: [], recent_messages=lambda n: [{"role": "user", "content": "hello"}])
    mind.hud = types.SimpleNamespace(name="Junior", user="", memory=mem, ctx=types.SimpleNamespace(extra={"helpers": types.SimpleNamespace(complete=complete)}))
    mind.ask("a download finished")
    mind.ask("say hello", talk=True, only=observer.ASKS)
    assert "mostly quiet" in sent[0][0] and "mostly quiet" not in sent[1][0] and sent[1][1] == {"groq"}


# ── his own model ──
@pytest.mark.parametrize("text,own", [("Overnight, rename the photos in my Pictures folder by date", True), ("sort my Downloads while I sleep", True), ("use your local brain to write a short poem", True),
                                      ("overnight, research the gold market", False), ("sort my Downloads", False), ("build me a website while I sleep", False)])
def test_when_the_laptops_own_model_works(text, own):
    from jarvis import tools
    from jarvis.agent import for_own_model
    assert for_own_model(text, tools.groups_for(text)) == own


def test_own_model_hands_over_what_needs_the_internet():
    from jarvis.brains import BrainRouter

    def answer(text):
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(tool_calls=None, content=text))])
    said = ["Sorted.", "That has to wait until you're back online."]
    r = BrainRouter([], None)
    r.local = types.SimpleNamespace(installed=True, brain=types.SimpleNamespace(name="offline", max_output_tokens=900), complete=lambda *a: answer(said.pop(0)))
    r.local_first = True
    assert r.complete(lambda b: [])[1].choices[0].message.content == "Sorted."
    assert r._own_model(lambda b: [], None, None, None) is None and r.local_first is False
