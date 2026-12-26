"""The days worth celebrating, and what Angelic wears and says on them.

today()    what day it is, if it is a special one: its name, the wish, and the look (colours and what falls or flies, drawn by
           hud/web/cosmos.js on the screen and by hud/spirit.py round his figure)
coming()   what comes next
birthdays()  yours, and those of the people you told him about, from his memory only

Everything is worked out on the laptop. The Eids follow the moon: the date here is the calendar's, the real one can be a day off,
and he says so.
"""
from __future__ import annotations

import datetime as dt
import math
import re

D = dt.timedelta
# look: the light of his figure while he rests, and the colours of what flies round him
LOOKS = {
    "christmas": ((120, 235, 170), ((255, 70, 70), (90, 230, 130), (255, 205, 90))),
    "newyear": ((255, 214, 130), ((255, 214, 120), (130, 215, 255), (255, 130, 210))),
    "love": ((255, 150, 185), ((255, 80, 130), (255, 150, 180), (255, 205, 215))),
    "easter": ((245, 225, 160), ((255, 190, 215), (255, 245, 215), (200, 180, 255))),
    "nigeria": ((95, 230, 145), ((60, 215, 120), (245, 255, 248), (60, 215, 120))),
    "eid": ((120, 225, 200), ((255, 214, 120), (120, 235, 200), (255, 236, 180))),
    "birthday": ((255, 165, 215), ((255, 95, 170), (255, 210, 90), (110, 205, 255))),
    "family": ((255, 190, 170), ((255, 170, 160), (255, 235, 210), (255, 205, 130))),
}
SAMPLE = {"christmas": ("Christmas", "Merry Christmas"), "newyear": ("New Year", "Happy New Year"), "love": ("Valentine's Day", "Happy Valentine's Day"),
          "easter": ("Easter", "Happy Easter"), "nigeria": ("Independence Day", "Happy Independence Day"), "eid": ("Eid", "Eid Mubarak"),
          "birthday": ("Your birthday", "Happy birthday"), "family": ("Family day", "To all of you at home")}
# how people call them when they want to see one
CALLED = ((r"christ?mas|xmas|santa|boxing", "christmas"), (r"new ?year", "newyear"), (r"valentine|\bval\b|love", "love"), (r"easter", "easter"),
          (r"independence|democracy|nigeria", "nigeria"), (r"\beid\b|sallah|ramadan|salah", "eid"), (r"birthday", "birthday"), (r"mother|father|famil|children", "family"))


def easter(year: int) -> dt.date:
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    month, day = divmod(h + k - 7 * m + 114, 31)
    return dt.date(year, month, day + 1)


def _moon(year: int, month: int, day: int) -> list[dt.date]:
    """That day of the Islamic calendar, whenever it falls in this year (by the calendar, not by the moon somebody saw)."""
    out, first = [], int((year - 622) * 33 / 32)
    for y in range(first - 1, first + 3):
        n = day + math.ceil(29.5 * (month - 1)) + (y - 1) * 354 + (3 + 11 * y) // 30 + 1948439 - 1721425
        d = dt.date.fromordinal(n)
        if d.year == year:
            out.append(d)
    return out


def _nth(year: int, month: int, weekday: int, n: int) -> dt.date:
    d = dt.date(year, month, 1)
    return d + D((weekday - d.weekday()) % 7 + 7 * (n - 1))


def days(year: int) -> dict[dt.date, tuple[str, str, str]]:
    """Every special day of a year: (name, wish, look)."""
    e, on = easter(year), dt.date
    out = {}
    out.update({
        e - D(21): ("Mother's Day", "Happy Mother's Day to your mum", "family"), _nth(year, 6, 6, 3): ("Father's Day", "Happy Father's Day to your dad", "family"),
        on(year, 5, 1): ("Workers' Day", "Happy Workers' Day", "nigeria"), on(year, 5, 27): ("Children's Day", "Happy Children's Day", "family"),
        on(year, 6, 12): ("Democracy Day", "Happy Democracy Day", "nigeria"), on(year, 10, 1): ("Independence Day", "Happy Independence Day", "nigeria"),
        on(year, 2, 14): ("Valentine's Day", "Happy Valentine's Day", "love"),
        e - D(2): ("Good Friday", "Have a blessed Good Friday", "easter"), e: ("Easter Sunday", "Happy Easter", "easter"), e + D(1): ("Easter Monday", "Happy Easter Monday", "easter"),
        on(year, 12, 24): ("Christmas Eve", "Merry Christmas in advance", "christmas"), on(year, 12, 25): ("Christmas Day", "Merry Christmas", "christmas"),
        on(year, 12, 26): ("Boxing Day", "Happy Boxing Day", "christmas"),
        on(year, 12, 31): ("New Year's Eve", "Happy New Year in advance", "newyear"), on(year, 1, 1): ("New Year's Day", "Happy New Year", "newyear")})
    for name, month, day in (("Eid al-Fitr", 10, 1), ("Eid al-Adha", 12, 10)):
        for d in _moon(year, month, day):
            out[d] = (name, "Eid Mubarak", "eid")
            out.setdefault(d + D(1), (name + " holiday", "Eid Mubarak", "eid"))
    return out


def _season(d: dt.date) -> tuple[str, str] | None:
    """The days round a feast that belong to it: (name, look)."""
    if d.month == 12 and d.day >= 10:
        return ("Christmas season" if d.day < 27 else "Between Christmas and New Year"), "christmas"
    if d.month == 1 and d.day <= 5:
        return "The new year", "newyear"
    if d == dt.date(d.year, 2, 13):
        return "Valentine's Day is tomorrow", "love"
    if d == easter(d.year) - D(1):
        return "Holy Saturday", "easter"
    return None


# ── birthdays ──
def _when(text: str) -> tuple[int, int] | None:
    """(month, day) in "3 March", "March 3rd 2001", "3/3", "Christmas"."""
    from .core import when as w
    t = text.lower()
    m, n = w.MONTH_DAY.search(t), w.DAY_MONTH.search(t)
    if m or n:
        month, day = (m[1], m[2]) if m else (n[2], n[1])
        month, day = w.MONTHS.index(month[:3]) + 1, int(day)
    elif x := re.search(r"\b\d{4}-(\d{1,2})-(\d{1,2})\b", t):
        month, day = int(x[1]), int(x[2])
    elif x := re.search(r"\b(\d{1,2})[/-](\d{1,2})\b", t):                    # day/month, the way it's written here
        month, day = int(x[2]), int(x[1])
    else:
        return next(((month, day) for words, month, day in w.FEASTS if re.search(words, t)), None)
    try:
        dt.date(2024, month, day)
    except ValueError:
        return None
    return month, day


def birthdays(facts) -> list[tuple[str, int, int]]:
    """(whose, month, day) from what he remembers; "" is you."""
    from .memory import _RELS
    out = {}
    for f in facts or ():
        text, key = str(f[3]), str(f[4] if len(f) > 4 and f[4] else "").lower()
        if not (key.startswith("birthday:") or re.search(r"\bbirth ?day\b|\bborn\b", text, re.I)):
            continue
        if not key.startswith("birthday:") and re.search(r"\b(?:party|gift|present|cake|card|song|wish)", text, re.I):
            continue
        at = _when(text)
        if not at:
            continue
        m = re.match(r"(?:the |my )?([A-Z][\w' -]{0,30}?)['\u2019]s? (?:birth ?day|date of birth)|([A-Z][\w-]+)(?: \w+)?(?:'s birthday)? (?:was|is) born", text, re.I)
        who = key[9:] if key.startswith("birthday:") else (m[1] or m[2]) if m else ""
        who = "" if who.lower() in ("me", "user", "the user", "owner", "their", "his", "her", "he", "she", "they") else who
        if who and m and m[1] and m[1].lower() == who.lower():
            who = m[1]                                                      # (as it was written, not as the key has it)
        if who and who.split()[-1].lower() in _RELS:                          # "Sister": yours, not somebody of that name
            who = who.lower()
        out[who.lower()] = (who, *at)
    return list(out.values())


def _on(d: dt.date, month: int, day: int) -> bool:
    return (d.month, d.day) == ((2, 28) if (month, day) == (2, 29) and d.year % 4 else (month, day))


def today(d: dt.date | None = None, facts=()) -> dict | None:
    """What today is, or None on an ordinary day. `day`: the day itself, with a wish; False in the season round it.
    `people`: whose birthday it is, besides yours."""
    d = d or dt.date.today()
    born = birthdays(facts)
    people = [w for w, m, n in born if w and _on(d, m, n)]
    if any(not w and _on(d, m, n) for w, m, n in born):
        return {"look": "birthday", "name": "Your birthday", "wish": "Happy birthday", "day": True, "people": people}
    if d in (all_days := days(d.year)):
        name, wish, look = all_days[d]
        return {"look": look, "name": name, "wish": wish, "day": True, "people": people}
    if people:
        return {"look": "birthday", "name": _big(f"{_and(people)}'s birthday"), "wish": "", "day": False, "people": people}
    if s := _season(d):
        return {"look": s[1], "name": s[0], "wish": "", "day": False, "people": people}
    return None


def coming(d: dt.date | None = None, facts=(), within: int = 60) -> list[tuple[str, int]]:
    """What comes next: (name, in how many days), the nearest first."""
    d = d or dt.date.today()
    out = [(name, (x - d).days) for y in (d.year, d.year + 1) for x, (name, _, _) in days(y).items() if 0 < (x - d).days <= within and "holiday" not in name]
    for who, month, day in birthdays(facts):
        for n in range(1, within + 1):
            if _on(d + D(n), month, day):
                out.append((f"{who}'s birthday" if who else "the user's birthday", n))
                break
    return sorted(out, key=lambda x: x[1])


def _big(t: str) -> str:
    return t[:1].upper() + t[1:]


def _and(names: list[str]) -> str:
    names = [n if n[:1].isupper() else "your " + n for n in names]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def for_him(facts=(), d: dt.date | None = None) -> str:
    """One line for the model: what today is and what is near."""
    now, next_ = today(d, facts), coming(d, facts, 14)[:3]
    out = []
    if now:
        out.append(f"Today is {now['name'] if now['name'] != 'Your birthday' else 'the user' + chr(39) + 's own birthday'}" if now["day"] or now["people"] else f"The season: {now['name']}")
        if now["people"] and not now["name"].startswith(_big(_and(now["people"]))):
            out.append(f"it is also {_and(now['people'])}'s birthday")
    if next_:
        out.append("coming up: " + ", ".join(f"{n} {'tomorrow' if k == 1 else f'in {k} days'}" for n, k in next_))
    if any("Eid" in x for x in out):
        out.append("the Eid date is the calendar's; the moon can move it by a day")
    return ("; ".join(out) + ".") if out else ""


def look_for(text: str) -> str:
    """Which look somebody means ("the valentine look")."""
    return next((look for words, look in CALLED if re.search(words, text or "", re.I)), "")


GREETS = re.compile(r"\W*(?:(?:hey|hi|hello|angelic|and|i wish you|wishing you)\W+)*(?:a )?(?P<wish>(?:merry|happy) (?:christ?mas|xmas|new year|boxing day|easter(?: monday| sunday)?|val(?:entine'?s?)?(?: day)?|"
                    r"independence(?: day)?|democracy day|workers'? day|children'?s day|holidays)|compliments? of the season|eid mubarak|barka da sallah|season'?s greetings|happy eid)"
                    r"(?: to you(?: too)?| in advance| too| (?:my )?(?:angelic|friend|bro|guy))*\W*", re.I)


def answer(said: str, d: dt.date | None = None) -> str:
    """Somebody wishes HIM a merry Christmas."""
    t = said.lower()
    if "new year" in t:
        return "Happy New Year! May it bring you and your family good health, peace and everything you're working for."
    if re.search(r"christ?mas|xmas|season", t):
        return "Merry Christmas to you and your family! I'm glad to spend it with you."
    if re.search(r"\bval", t):
        return "Happy Valentine's Day to you! I hope somebody makes you smile today."
    if re.search(r"eid|sallah", t):
        return "Eid Mubarak to you and your family!"
    return f"{said.strip()[:1].upper()}{said.strip()[1:]} to you too, and to your family!"
