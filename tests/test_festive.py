"""Special days: the calendar, birthdays from memory, the looks, and how you talk about them."""
import datetime as dt
import re
import types
from pathlib import Path

import numpy as np
import pytest

from jarvis import festive as f
from jarvis import instant
from jarvis.core import when
from jarvis.hud import spirit

WEB = Path(f.__file__).parent / "hud" / "web"
FACTS = [(1, 0, "profile", "Birthday: 3 March 2001", "birthday:me"), (2, 0, "person", "Sister's birthday: 12th of June", "birthday:sister"),
         (3, 0, "person", "Babatunde was born on 29 February 2004", ""), (4, 0, "other", "Wants a birthday cake recipe on 3 May", "")]


def day(text, facts=()):
    return f.today(dt.date.fromisoformat(text), facts)


def test_easter_and_the_eids():
    assert [str(f.easter(y)) for y in range(2024, 2029)] == ["2024-03-31", "2025-04-20", "2026-04-05", "2027-03-28", "2028-04-16"]
    for real, name in (("2025-03-30", "Eid al-Fitr"), ("2026-03-20", "Eid al-Fitr"), ("2026-05-27", "Eid al-Adha"), ("2025-06-06", "Eid al-Adha")):
        real = dt.date.fromisoformat(real)
        assert any(abs((d - real).days) <= 1 for d, x in f.days(real.year).items() if x[0] == name), (real, name)


@pytest.mark.parametrize("d,look,wish", [("2026-12-25", "christmas", "Merry Christmas"), ("2026-12-26", "christmas", "Happy Boxing Day"), ("2026-12-28", "christmas", ""), ("2026-12-31", "newyear", "Happy New Year in advance"),
                                         ("2027-01-01", "newyear", "Happy New Year"), ("2027-02-14", "love", "Happy Valentine's Day"), ("2027-03-28", "easter", "Happy Easter"), ("2027-10-01", "nigeria", "Happy Independence Day")])
def test_the_days(d, look, wish):
    now = day(d)
    assert now["look"] == look and now["wish"] == wish and now["day"] == bool(wish)


def test_ordinary_days():
    assert day("2027-07-07") is None and day("2027-11-20") is None and f.for_him(d=dt.date(2027, 7, 7)) == ""


def test_birthdays():
    assert sorted(f.birthdays(FACTS)) == [("", 3, 3), ("Babatunde", 2, 29), ("sister", 6, 12)]
    assert day("2027-03-03", FACTS)["wish"] == "Happy birthday"
    his = day("2027-02-28", FACTS)
    assert his["people"] == ["Babatunde"] and not his["wish"]                  # not yours: no "happy birthday" to you
    assert "your sister's birthday" in f.for_him(FACTS, dt.date(2027, 6, 12))
    assert ("the user's birthday", 3) in f.coming(dt.date(2027, 2, 28), FACTS)


def test_every_look_is_drawn_everywhere():
    used = {x[2] for y in range(2025, 2031) for x in f.days(y).values()} | {"birthday"}
    assert used <= set(f.LOOKS) == set(f.SAMPLE)
    for file, name in (("cosmos.js", "DRESS"), ("dot.js", "DAYS")):
        block = re.search(rf"const {name} = \{{(.*?)\n\}};", (WEB / file).read_text(encoding="utf-8"), re.S)[1]
        assert set(re.findall(r"(\w+):\s*\[\[", block)) == set(f.LOOKS), file
    assert set(re.findall(r"data-look=(\w+)", (WEB / "panel.css").read_text(encoding="utf-8"))) == set(f.LOOKS)


def test_his_figure_wears_it():
    from jarvis.hud.pixel import REST
    him = spirit.Spirit()
    plain = him.draw(dict(REST), 3.0, 4, spirit.TINTS[""])
    for look in f.LOOKS:
        him.festive = look
        assert np.abs(him.draw(dict(REST), 3.0, 4, spirit.TINTS[""]).astype(int) - plain).sum() > 5000, look


def _hud():
    seen = []
    hud = types.SimpleNamespace(festive=None, try_look=lambda look, s=60: seen.append(look), set_festive=lambda on: seen.append(on))
    run = type("Run", (), {"text": "", "ctx": types.SimpleNamespace(extra={"hud": hud}, memory=None), "__call__": lambda self, tool, args: "My panel is dark now."})()
    return run, seen


def _say(text):
    run, seen = _hud()
    hit = instant.find(text)
    return (hit[0](run, hit[1]) if hit else None), seen


def test_spoken():
    for text, want in (("show me the valentine look", "love"), ("Show me your New Year theme", "newyear"), ("let me see the birthday look", "birthday"),
                       ("turn off the christmas decorations", False), ("turn on the festive look", True), ("remove the holiday theme", False)):
        assert _say(text)[1] == [want], text
    for text in ("turn off the lights", "turn on dark mode", "show me my christmas pictures", "turn off the effects"):
        assert not _say(text)[1], text
    assert "Merry Christmas" in _say("Merry Christmas Junior!")[0]
    assert "New Year" in _say("happy new year")[0]
    assert _say("what's the next holiday?")[0]
    assert _say("happy birthday to my sister, write her a message")[0] is None


def test_reminders_know_the_days():
    now = dt.datetime(2026, 12, 26, 12)
    for text, want in (("on valentine's day", (2027, 2, 14)), ("on easter monday", (2027, 3, 29)), ("on independence day", (2027, 10, 1)), ("on new year's eve", (2026, 12, 31))):
        d = when._named(text, now)
        assert (d.year, d.month, d.day) == want, text


def test_the_wish_is_said_once(monkeypatch):
    from jarvis.hud.app import Hud
    kept = {}
    me = types.SimpleNamespace(festive=f.today(dt.date(2026, 12, 25)), show_look=None, _state_get=lambda k, d=None: kept.get(k, d), _state_set=kept.__setitem__)
    assert Hud.wish(me) == "Merry Christmas" and Hud.wish(me) == ""
    me.festive = f.today(dt.date(2026, 12, 28))
    assert Hud.wish(me) == ""
