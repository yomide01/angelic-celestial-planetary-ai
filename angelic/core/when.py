"""Turning spoken / typed times into a datetime: "in 10 minutes", "6:30pm", "tomorrow at 7", "half past 6", "friday 3pm",
"every weekday at 7:15", "2026-12-24 09:00", "24/12 9am". Local time. Every piece that is understood is taken out of the text; when a piece
that looks like part of a time is left over, it raises ValueError with a hint instead of guessing."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import NamedTuple

UNITS = {"s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
         "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
         "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
         "d": 86400, "day": 86400, "days": 86400, "week": 604800, "weeks": 604800}
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
ONES = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                                   "seventeen eighteen nineteen".split(), 1)}
TENS = {w: i * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
NTHS = {**{w: i for i, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth "
                                      "sixteenth seventeenth eighteenth nineteenth twentieth".split(), 1)}, "thirtieth": 30}
_ONE = "|".join(sorted(ONES, key=len, reverse=True))
_UNIT = "|".join(sorted(UNITS, key=len, reverse=True))
_NTH = "|".join(sorted(NTHS, key=len, reverse=True))
# a number may touch its unit ("90s", "2h", "1h45m"); a word needs a space ("a minute", not the "a" in "7am")
DURATION = re.compile(rf"(?<![\d.:])(\d+(?:\.\d+)?|\bhalf an?(?=\s)|\ban?(?=\s))\s*({_UNIT})(?![a-z])", re.I)


def _digits(t: str) -> str:
    """Spoken amounts as figures: "forty five minutes" -> "45 minutes", "an hour and a half" -> "1.5 hour", "1h45" -> "1h 45 minutes"."""
    t = re.sub(rf"\b({'|'.join(TENS)})(?:[\s-]+({_ONE}))?\b", lambda m: str(TENS[m.group(1)] + ONES.get(m.group(2) or "", 0)), t)
    t = re.sub(rf"\b({_ONE})\b(?=\s+(?:and (?:a|three) |{_UNIT}\b))", lambda m: str(ONES[m.group(1)]), t)
    t = re.sub(rf"\b(?:a )?(?:couple(?: of)?|pair of)\s+(?=(?:{_UNIT}|months)\b)", "2 ", t)
    t = re.sub(r"\b(?:three|3)[\s-]quarters of an hour\b|\b3/4 (?:of )?(?:an )?hour\b", "45 minutes", t)
    t = re.sub(r"\b(?:a )?quarter (?:of )?(?:an )?hour\b|\b1/4 (?:of )?(?:an )?hour\b", "15 minutes", t)
    t = re.sub(r"\b1/2 (?:of )?(?:an )?hour\b|\bhalf[\s-]hour\b", "30 minutes", t)
    part = r"and (?:a (half|quarter)|(?:three|3) quarters)"
    share = {"half": ".5", "quarter": ".25", None: ".75"}
    t = re.sub(rf"\b(\d+) {part}\s+({_UNIT})\b", lambda m: f"{m[1]}{share[m[2]]} {m[3]}", t)
    t = re.sub(rf"\b(?:(an?|\d+)\s+)?({_UNIT}) {part}\b", lambda m: f"{m[1] if (m[1] or 'a')[0] != 'a' else 1}{share[m[3]]} {m[2]}", t)
    return re.sub(rf"(?<![\d.:])(\d+|\ban?(?=\s))\s*(h|hrs?|hours?)\s*(?:and\s+)?({_ONE}|[0-5]?\d)(?=\s*(?:$|from now|(?:has|have|is|are) ))",
                  lambda m: f"{m[1]} {m[2]} {ONES.get(m[3], m[3])} minutes", t)


def duration(text: str) -> float | None:
    """Seconds in "1 hour 30 minutes", "90s", "1h45m", "half an hour" (None if there's no duration)."""
    found = DURATION.findall(_digits(text.lower()))
    return float(sum(_amount(num) * UNITS[unit.lower()] for num, unit in found)) if found else None


def _amount(num: str) -> float:
    return 0.5 if num.lower().startswith("half") else 1.0 if num.lower() in ("a", "an") else float(num)


MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MONTH = (r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_YEAR = r"(?:,?\s+(20\d\d))?\b"
MONTH_DAY = re.compile(rf"\b{_MONTH}\.?\s+(?:the\s+)?(\d{{1,2}})(?:st|nd|rd|th)?(?!\d|:|\s*[ap]m\b){_YEAR}")            # "december 25"
DAY_MONTH = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?:\s+of)?\s+{_MONTH}\b\.?{_YEAR}")                                # "25th of december 2026"
FEASTS = ((r"\bchristmas eve\b", 12, 24), (r"\bboxing day\b", 12, 26), (r"\b(?:christmas|xmas)\b", 12, 25),
          (r"\bvalentine'?s?\b|\bval(?:'s)? day\b", 2, 14), (r"\bindependence day\b", 10, 1), (r"\bchildren'?s day\b", 5, 27), (r"\bdemocracy day\b", 6, 12), (r"\bworkers'? day\b", 5, 1),
          (r"\bnew year'?s? eve\b", 12, 31), (r"\bnew year\b|\bnew year'?s day\b", 1, 1))


def _next(day: int, month: int, now: datetime) -> datetime:
    """This day of the year, the next time it comes round (today counts)."""
    d = datetime(now.year, month, day)
    return d if d.date() >= now.date() else d.replace(year=now.year + 1)


def _midnight(d: datetime, days: int = 0) -> datetime:
    return datetime.combine((d + timedelta(days=days)).date(), datetime.min.time())


def _months_on(d: datetime, months: int) -> datetime:
    """The same day so many months later (31 January + 1 month = 28 February)."""
    y, mo = divmod(d.month - 1 + months, 12)
    for day in range(d.day, 27, -1):
        try:
            return d.replace(year=d.year + y, month=mo + 1, day=day)
        except ValueError:
            continue
    return d.replace(year=d.year + y, month=mo + 1)


class _Text:
    """What is still to be understood. A piece that is taken leaves a mark, so the words on either side of it never join up."""
    def __init__(self, t: str):
        self.t = t

    def take(self, pattern) -> re.Match | None:
        m = re.search(pattern, self.t)
        if m:
            self.t = f"{self.t[:m.start()]} | {self.t[m.end():]}"
        return m


class _Clock(NamedTuple):
    h: int
    m: int
    ap: str = ""            # am | pm | "" = not said
    word: str = ""          # "midnight" / "noon" when said as a word


class _Read(NamedTuple):
    day: datetime | None    # midnight of the day that was named
    clock: _Clock | None
    part: str               # morning | afternoon | evening | night | ""
    secs: float | None      # "in 20 minutes"
    months: int             # "in 2 months"
    whole: bool             # that length is in whole days: an o'clock can go with it
    repeat: str             # one of REPEATS, "every N minutes/hours" or ""
    today: bool             # the day is today because they said so
    soon: bool              # the day is today's own weekday: today counts if the time is still to come


def _plain(text: str) -> str:
    """Lower case, a.m. as am, number words as figures, and the words that change nothing gone."""
    t = " ".join((text or "").replace("\u2019", "'").replace("\u2018", "'").replace("\u202f", " ").lower().split()).rstrip(".!?")
    t = re.sub(r"(\d)\s*([ap])\.?\s?m\b\.?", r"\1 \2m", re.sub(r"(\d)\s*e\.?\s?m\b\.?", r"\1 am", t))         # "251 E.M.": how a.m. is often heard
    t = re.sub(rf"\b(?:(twenty|thirty)[\s-]+)?(?<!in a )(?<!a )({_NTH})\b(?! thing)",
               lambda m: m[0] if m[2] == "second" and not m[1] and not re.search(r"\bthe $", t[:m.start()]) else f"{TENS.get(m[1] or '', 0) + NTHS[m[2]]}th", t)
    t = _digits(t)
    t = re.sub(rf"\b({_ONE})\b", lambda m: str(ONES[m[1]]), t)
    t = re.sub(r"(\d) (?:oh|o) (\d)\b", r"\1:0\2", t)                                                         # "six oh five"
    t = re.sub(r"\b(\d{1,2}) ?o'? ?clock\b", r"\1:00", t)
    t = re.sub(r"(\d) ([ap]) ?\.?m\b\.?", r"\1 \2m", re.sub(r"(\d)\s*([ap])\.\s?m\b\.?", r"\1 \2m", t))        # "seven p.m." has its figure only now
    t = re.sub(r"\b([01]\d|2[0-3]):?([0-5]\d) ?(?:hours|hrs)\b", r"\1:\2", t)                                 # "1830 hours"
    t = re.sub(r"\b(?:tomm?orr?ow|tmrw?|tmrow|tomoro)\b", "tomorrow", t)
    return re.sub(r"\b(?:please|sharp|exactly|precisely|approximately|roughly|about|just|maybe|or so|on the dot|(?:the )?next(?= \d+(?:\.\d+)? ?[a-z])|another(?= \d))\b ?", "", t).strip()


_DAY = r"(mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?"
_PREP = r"(?:\b(?:at|by|for|around|before|after|from|until|till|on)\s+|@\s*)"
# Left over after everything else, these mean that part of the time was NOT understood
_TIMELY = re.compile(rf"\d[\d:./]*|\b(?:{_UNIT}|{'|'.join(DAYS)}|{_MONTH[1:-1]}|months?|years?|fortnights?|weekends?|weekdays?|half|quarters?|past|before|until|till|between|noon|midday|midnight|[ap]m|"
                     r"every|each|other|alternate|next|last|first|few|several|couple|some ?time|later|soon|end|daily|weekly|hourly|monthly|yearly|annually|twice|"
                     r"morning|mornings|evening|evenings|afternoon|afternoons|night|nights|yesterday|today|tonight|tomorrow)\b")


def _take_repeat(r: _Text) -> tuple[str, float | None]:
    """("weekdays", None) from "every weekday", ("every 30 minutes", 1800) from "every half an hour". The day or part of the day stays in the text."""
    m = r.take(r"\b(?:every|each) (?:(\d+) ?)?(minutes?|mins?|m|hours?|hrs?|h)\b|\b(hourly)\b")
    if m:
        n, unit = int(m[1] or 1), 3600 if (m[2] or "h")[0] == "h" else 60
        if n:
            return ("hourly" if n * unit == 3600 else f"every {n} {'hours' if unit == 3600 else 'minutes'}"), float(n * unit)
    if r.take(r"\b(?:every|each) half an hour\b"):
        return "every 30 minutes", 1800.0
    if r.take(r"\b(?:(?:on )?(?:every|each|all) )?(?:single )?(?:week ?days?|work(?:ing)? ?days?)\b|\b(?:from )?mon(?:day)?s? ?(?:to|through|-|till|until) ?fri(?:day)?s?\b"):
        return "weekdays", None
    if r.take(r"\b(?:every|each) (?:single )?day\b|\beveryday\b|\bdaily\b|\bonce a day\b"):
        return "daily", None
    m = re.search(r"\b(?:every|each) (?:single )?(?=(?:morning|afternoon|evening|night)\b)", r.t) or re.search(r"\b(?=(?:mornings|afternoons|evenings|nights)\b)", r.t)
    if m:
        r.t = r.t[:m.start()] + re.sub(r"^(morning|afternoon|evening|night)s", r"\1", r.t[m.end():])
        return "daily", None
    m = re.search(rf"\b(?:every|each) (?:week (?:on )?)?(?={_DAY}\b)|\b(?:weekly|(?:every|each) week|once a week)\b", r.t)
    if m:
        r.t = r.t[:m.start()] + r.t[m.end():]
        return "weekly", None
    m = re.search(r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)day(s)\b", r.t)
    if m:                                     # "on mondays"
        r.t = r.t[:m.start(1)] + r.t[m.end(1):]
        return "weekly", None
    return "", None


def _take_day(r: _Text, now: datetime, repeats: bool) -> tuple[datetime | None, bool, bool]:
    """(the day, they said "today", it is today's own weekday)"""
    next_week = bool(r.take(r"\bnext week\b"))
    day, today = None, False
    if r.take(r"\b(?:the )?day after tomorrow\b"):
        day = _midnight(now, 2)
    elif r.take(r"\btomorrow\b"):
        day = _midnight(now, 1)
    elif m := r.take(r"\b(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)"):
        day = datetime(int(m[1]), int(m[2]), int(m[3]))
    elif m := r.take(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?(?![\d/])"):      # day/month (the way it's written here)
        y = int(m[3] or 0)
        day = datetime(y + 2000 if y < 100 else y, int(m[2]), int(m[1])) if m[3] else _next(int(m[1]), int(m[2]), now)
    if day is None:
        n, m = DAY_MONTH.search(r.t), MONTH_DAY.search(r.t)
        if n and m and n.start(2) == m.start(1) and re.search(r"\b(?:at|by) $", r.t[:n.start()]) and not re.match(r"\d+(?:st|nd|rd|th)", n[0]):
            n = None                                   # "at 9 december 25": the 9 is the hour
        if n:
            r.take(DAY_MONTH)
            num, month, year = int(n[1]), n[2], n[3]
        elif m:
            r.take(MONTH_DAY)
            num, month, year = int(m[2]), m[1], m[3]
        if n or m:
            month = MONTHS.index(month[:3]) + 1
            day = datetime(int(year), month, num) if year else _next(num, month, now)
    if day is None:
        for words, month, num in FEASTS:
            if r.take(rf"(?:{words})(?:'?s)?(?: day)?"):
                day = _next(num, month, now)
                break
    if day is None and (m := r.take(r"\beaster(?: (monday|sunday))?\b")):
        from ..festive import easter
        plus = 1 if m[1] == "monday" else 0
        day = _midnight(datetime.combine(easter(now.year), datetime.min.time()), plus)
        if day.date() < now.date():
            day = _midnight(datetime.combine(easter(now.year + 1), datetime.min.time()), plus)
    if day is None and (m := re.search(r"\b(\d{1,2})(?:st|nd|rd|th)\b", r.t)) and 1 <= int(m[1]) <= 31:
        r.take(r"\b(?:the )?\d{1,2}(?:st|nd|rd|th)\b(?: of(?= (?:this|next) month))?")
        d = _midnight(now)
        if r.take(r"\bnext month\b"):
            d = _months_on(d.replace(day=1), 1)
        r.take(r"\b(?:of )?this month\b")
        while d.day != int(m[1]):
            d += timedelta(days=1)
        day = d
    if r.take(r"\btoday\b") or re.search(r"\btonight\b|\bthis (?:morning|afternoon|evening|night)\b", r.t):
        if day is not None and day.date() != now.date():
            raise ValueError("two different days are named")
        day, today = _midnight(now), True
    m = re.search(rf"\b(?:(this|next|coming) )?(?:coming )?{_DAY}\b", r.t)
    if m:
        r.t = f"{r.t[:m.start()]} | {r.t[m.end():]}"
        i = next(k for k, name in enumerate(DAYS) if name.startswith(m[2][:3]))
        if day is not None:
            if day.weekday() != i:
                raise ValueError(f"{day:%d %B %Y} is a {day:%A}, not a {DAYS[i].capitalize()}")
        elif next_week:
            day = _midnight(now, 7 - now.weekday() + i)
        else:
            ahead = (i - now.weekday()) % 7
            if ahead == 0 and (repeats or m[1] == "this"):
                return _midnight(now), False, True
            day = _midnight(now, ahead or 7)
    elif next_week:
        if day is not None:
            raise ValueError("two different days are named")
        day = _midnight(now, 7)
    return day, today, False


def _hour(h: str, mi: str | None, ap: str | None) -> _Clock | None:
    n, m = int(h), int(mi or 0)
    if n > 23 or ap == "am" and n > 12:
        return None
    return _Clock(n, m, "" if n > 12 or h.startswith("0") and n and not ap else ap or "")


def _take_clock(r: _Text, now: datetime, near: bool) -> _Clock | None:
    """The o'clock. `near`: a day or a part of the day is named too, so a bare number ("tomorrow 7") can only be the hour."""
    if r.take(r"\b(?:at )?(?:this|(?:the )?same) time\b"):
        return _Clock(now.hour, now.minute, "am" if now.hour < 12 else "pm")
    # "half past 6", "quarter to 7", "ten to nine", "20 minutes past 4 pm"
    m = re.search(rf"{_PREP}?\b(?<!from )(?:a )?(half|quarter|\d{{1,2}})( ?(?:minutes?|mins?))? (past|after|to|till?|until|before|of) (\d{{1,2}}|noon|midday|midnight)(?::00)?(?![\d:.]\d)\b\s*([ap]m)?", r.t)
    if m:
        back = m[3] in ("to", "til", "till", "until", "before", "of")
        n = {"half": 30, "quarter": 15}.get(m[1]) or int(m[1])
        named = {"noon": 12, "midday": 12, "midnight": 0}.get(m[4])
        h = named if named is not None else int(m[4])
        ok = n < 60 and h < 24 and not (m[1] == "half" and back) and not (back and not m[2] and m[1] != "quarter" and (n % 5 or n > 30)) and not (m[3] == "of" and not m[2])
        if ok:
            r.t = f"{r.t[:m.start()]} | {r.t[m.end():]}"
            pm = m[5] or ("pm" if m[4] in ("noon", "midday") else "am" if m[4] == "midnight" else "")
            h = h % 12 + (12 if pm == "pm" else 0) if pm else h
            at = (h * 60 + (-n if back else n)) % 1440
            h, mi = divmod(at, 60)
            if pm:
                return _Clock(h, mi, "am" if h < 12 else "pm", "midnight" if m[4] == "midnight" and not back else "")
            return _Clock(h or (12 if int(m[4]) == 1 else 0), mi)            # "quarter to 1" is 12:45
    m = r.take(rf"{_PREP}?\bhalf (\d{{1,2}})\b(?!:)\s*([ap]m)?")                                              # "half 7" is 7:30
    if m:
        return _hour(m[1], "30", m[2])
    m = r.take(rf"{_PREP}?(?:\b12(?::00)? )?\b(noon|midday|midnight)\b")
    if m:
        return _Clock(0, 0, "am", "midnight") if m[1] == "midnight" else _Clock(12, 0, "pm", "noon")
    sep = r"(?= *(?:$|\||[ap]m\b|in the\b|at night\b|tonight\b))"
    looks = [rf"{_PREP}?(?<![\d.:])\b(\d{{1,2}})(?::([0-5]\d)(?::\d\d(?:\.\d+)?)?(?![\d:])\s*([ap]m\b)?|()\s*([ap]m)\b)",      # 6:30, 6:30 pm, 18:30, 7 pm
             rf"{_PREP}?\b(\d{{1,2}})[. ]([0-5]\d)(?![\d.:%]){sep}\s*([ap]m)?",                                # 6.30, "7 30"
             rf"{_PREP}?\b([0-2]?\d)([0-5]\d)\b{sep}\s*([ap]m)?",                                              # "251 am", "at 1830"
             rf"{_PREP}(\d{{1,2}})\b(?![.:]\d)()()"]                                                           # "at 7"
    if near:
        looks.append(r"\b(\d{1,2})\b(?![.:]\d)()()")
    got = None
    for k, look in enumerate(looks):
        for _ in range(3):
            m = re.search(look, r.t)
            if not m or got and k > 0 or k == 2 and not (near or m[3] or re.match(_PREP, m[0]) or m.start() == 0):
                break
            c = _hour(m[1], m[2], m[3] or (m[5] if k == 0 else None))
            if c is None:
                break
            if got and _at(got, "") != _at(c, ""):
                raise ValueError("two different times are named")
            r.t = f"{r.t[:m.start()]} | {r.t[m.end():]}"
            got = c if got is None or c.ap else got
    return got


def _at(c: _Clock, part: str) -> tuple[int, int, int]:
    """(hour, minute, days to add): "at 7" in the evening is 19:00, "at 12 tonight" is the midnight that ends today."""
    h, late = c.h, 0
    if c.ap:
        h = h % 12 + (12 if c.ap == "pm" else 0)
    elif part == "morning" and h == 12:
        h = 0
    elif part == "afternoon" and 1 <= h <= 11 or part in ("evening", "night") and 5 <= h <= 11 or part == "evening" and 1 <= h <= 4:
        h += 12
    elif part in ("evening", "night") and h == 12:
        h = 0
    if part in ("evening", "night") and h < 5:
        late = 1
    return h, c.m, late


def _read(text: str, now: datetime) -> _Read:
    t = _plain(text)
    if re.search(r"\b(yesterday|ago|last (night|week|month|year))\b", t):         # "2 hours ago" isn't "in 2 hours"
        raise ValueError("it has already passed")
    if re.search(r"\b(?:in|within) \d{1,2}[:.]\d\d$", t):
        raise ValueError("it could be a length of time or a time of day")
    t = re.sub(r"(?:^(?=1[3-9]|2[0-3])|\b(?:at|by|from) )(\d{1,2}) ?h(?: ?([0-5]?\d)(?: minutes)?)?\b", lambda m: f"at {m[1]}:{int(m[2] or 0):02d}", t)      # "at 18h30", "at 18h"
    r = _Text(t)
    repeat, step = _take_repeat(r)
    day, today, soon = _take_day(r, now, bool(repeat))
    part = ""
    m = r.take(r"\b(?:(?:in the|at|this|during the|the) )?(?:(?:early|late) )?(morning|afternoon|evening|night|tonight)\b")
    if m:
        part = "night" if m[1] == "tonight" else m[1]
        again = r.take(r"\b(?:(?:in the|at|this) )?(morning|afternoon|evening|night|tonight)\b")
        if again and not {m[1], again[1]} <= {"evening", "night", "tonight"}:
            raise ValueError("two different parts of the day are named")
    clock = None
    minutes_to = re.search(r"\d ?(?:minutes?|mins?) (?:past|after|to|till?|until|before) (?:\d|noon|mid)", r.t)
    if minutes_to:
        clock = _take_clock(r, now, True)
    secs, whole, months = None, True, 0
    while m := r.take(rf"(?:\b(?:in|after|within|for) )?(?:the )?{DURATION.pattern}(?:'?s?'? time\b)?(?: (?:from now|later|and(?= \|| \d| an? ))\b)?"):
        secs = (secs or 0) + _amount(m[1]) * UNITS[m[2]]
        whole = whole and UNITS[m[2]] >= 86400
    m = r.take(r"(?:\b(?:in|after) )?\b(\d+|an?) (month|year|fortnight)s?\b(?:'?s?'? time\b)?(?: (?:from now|later)\b)?")
    if m:
        n = int(m[1]) if m[1].isdigit() else 1
        if m[2] == "fortnight":
            secs = (secs or 0) + n * 14 * 86400
        else:
            months = n * (12 if m[2] == "year" else 1)
    if clock is None:
        clock = _take_clock(r, now, day is not None or bool(part) or repeat in ("daily", "weekdays", "weekly"))
    r.take(r"\bfirst thing\b")
    left = _TIMELY.search(r.t)
    if left:
        raise ValueError(f"I didn't understand '{left[0]}' in it")
    if secs is None and not months and step and day is None and clock is None and not part:
        secs, whole = step, False                                     # "every 30 minutes": the first one in 30 minutes
    return _Read(day, clock, part, secs, months, whole, repeat, today, soon)


HINT = "try 'in 20 minutes', '6:30pm', 'tomorrow 7am', 'half past 6' or '2026-12-24 09:00'"


def parse(text: str, now: datetime | None = None) -> datetime:
    return _parse(text, now or datetime.now(), None)


def _parse(text: str, now: datetime, old: datetime | None, repeat: str = "none") -> datetime:
    """The moment that is meant. `old`: an item is being moved from there, so what isn't said (the day, the time of day) stays as it was."""
    t = (text or "").strip().lower()
    if not t:
        raise ValueError("no time given")
    if t.isdigit() and len(t) <= 4:      # a bare "10": minutes or o'clock? Guessing wrong is worse than asking
        raise ValueError(f"'{text}' is ambiguous: say 'in {t} minutes' or 'at {t}:00'" if len(t) < 3 and int(t) < 24 else f"'{text}' is ambiguous: say 'in {t} minutes' or a time like '6:30pm'")
    if re.match(r"\d{4}-\d\d-\d\d[t ]\d", t):     # ISO with a time ("2026-12-24T09:00", "2026-12-24 09:00:00")
        try:
            return datetime.fromisoformat(t.replace("z", "")).replace(tzinfo=None)
        except ValueError:
            pass
    try:
        g = _read(t, now)
        return _moment(g, now, old, repeat)
    except (ValueError, OverflowError) as e:
        why = str(e)
        if why == "it has already passed":
            raise ValueError(f"'{text}' has already passed") from None
        if "day is out of range" in why or "month must be" in why or "day " in why and "must be in range" in why:
            why = "there is no such date"
        raise ValueError(f"couldn't tell when '{text}' is ({why}; {HINT})") from None


def _moment(g: _Read, now: datetime, old: datetime | None, repeat: str) -> datetime:
    day, clock, add = g.day, g.clock, 0
    if g.secs is not None or g.months:
        if (day is not None and not g.today) or not g.whole and (clock or g.part):
            raise ValueError("it names a length of time and a time of day")
        then = _months_on(now, g.months) + timedelta(seconds=g.secs or 0)
        if clock is None and not g.part:
            return then
        day = _midnight(then)
    if day is None and clock is None and not g.part:
        raise ValueError("no time of day in it")
    if clock is None:
        if g.today and not g.part:
            raise ValueError("no time of day in it")
        h, mi = {"afternoon": (15, 0), "evening": (20, 0), "night": (20, 0)}.get(g.part, (old.hour, old.minute) if old and not g.part else (9, 0))
    elif clock.word == "midnight" and day is not None:
        if not g.today and g.part != "night":        # the midnight before that day, or the one after it?
            raise ValueError(f"midnight can be either end of that day: say '{day:%Y-%m-%d} 00:00' or '{_midnight(day, 1):%Y-%m-%d} 00:00'")
        h, mi, add = clock.h, clock.m, 1
    else:
        h, mi, add = _at(clock, g.part)
    if g.today and add and now.hour < 5 and (h, mi) > (now.hour, now.minute):
        add = 0                                      # "tonight at 2", said at half past midnight
    weekly = (g.repeat or repeat) == "weekly"
    kept = False
    if day is None and old is not None and (weekly or (g.repeat or repeat or "none") == "none"):
        day, kept = _midnight(old), True             # "make it 8 am": the same day as before
        add = 0 if weekly else -1 if old.hour < 5 and h >= 18 else 1 if old.hour >= 18 and h < 5 else 0      # 1 am and 11 pm belong to the same night
    when = (day or _midnight(now)).replace(hour=h, minute=mi) + timedelta(days=add if day is not None else 0)
    if when <= now:
        if day is None or kept and not weekly:
            while when <= now:
                when += timedelta(days=1)            # "at 7am" said in the evening means tomorrow
            if kept:
                when = _midnight(now).replace(hour=h, minute=mi)
                when += timedelta(days=when <= now)
        elif g.soon or kept:
            while when <= now:
                when += timedelta(days=7)
        elif g.today and clock is None:
            raise ValueError(f"this {g.part or 'day'} is already under way, so say the time")
        elif g.today and not clock.ap and not g.part and 1 <= h <= 11 and when + timedelta(hours=12) > now:
            when += timedelta(hours=12)              # "at 3 today", said at ten in the morning
    while (g.repeat or repeat) == "weekdays" and when.weekday() >= 5:
        when += timedelta(days=1)
    return when


def move(old: datetime, text: str, repeat: str = "none", now: datetime | None = None) -> datetime:
    """The new moment for something set for `old`: "8 am" keeps its day, "friday" keeps its time of day."""
    return _parse(text, now or datetime.now(), old, (repeat or "none").lower().strip())


REPEATS = ("none", "hourly", "daily", "weekdays", "weekly")


def repeat_in(text: str) -> str:
    """How often, in the words of `text`: "every weekday at 7:15" -> "weekdays", "every monday" -> "weekly"; "" = it says nothing about it."""
    return _take_repeat(_Text(_plain(text)))[0]


def names_day(text: str) -> bool:
    """Is a weekday named in it ("every monday")?"""
    return bool(re.search(rf"\b{_DAY}s?\b", (text or "").lower()))


def next_repeat(due: datetime, repeat: str, now: datetime | None = None) -> datetime | None:
    """The next time a repeating reminder is due after `now` (None = it doesn't repeat)."""
    now = now or datetime.now()
    r = (repeat or "none").lower().strip()
    m = re.match(r"every\s+(0*[1-9]\d*)\s*(m|min|minutes?|h|hours?)$", r)
    if m:
        step = timedelta(minutes=int(m.group(1)) * (60 if m.group(2).startswith("h") else 1))
    elif r == "hourly":
        step = timedelta(hours=1)
    elif r in ("daily", "weekdays"):
        step = timedelta(days=1)
    elif r == "weekly":
        step = timedelta(days=7)
    else:
        return None
    nxt = due + step
    while nxt <= now or (r == "weekdays" and nxt.weekday() >= 5):
        nxt += step
    return nxt


def valid_repeat(repeat: str) -> bool:
    r = (repeat or "none").lower().strip()
    return r in REPEATS or bool(re.match(r"every\s+0*[1-9]\d*\s*(m|min|minutes?|h|hours?)$", r))


def say_time(when: datetime, now: datetime | None = None) -> str:
    """"at 18:30 today", "at 07:00 tomorrow", "on Fri 24 Dec at 09:00"."""
    now = now or datetime.now()
    hm = when.strftime("%H:%M")
    if when.date() == now.date():
        return f"at {hm} today"
    if when.date() == (now + timedelta(days=1)).date():
        return f"at {hm} tomorrow"
    return f"on {when.strftime('%a %d %b')} at {hm}"
