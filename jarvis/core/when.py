"""Turning spoken / typed times into a datetime: "in 10 minutes", "6:30pm", "tomorrow at 7", "friday 3pm",
"2026-12-24 09:00", "24/12 9am". Local time. Raises ValueError with a hint when it can't tell."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

UNITS = {"s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
         "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
         "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
         "d": 86400, "day": 86400, "days": 86400, "week": 604800, "weeks": 604800}
WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
         "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45, "fifty": 50,
         "half an": 0.5, "half a": 0.5}
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
# a number may touch its unit ("90s", "2h"); a number word needs a space ("a minute", not the "a" in "7am")
DURATION = re.compile(r"(?:\b|(?<=\d))(\d+(?:\.\d+)?(?=\s*[a-z])|(?<![\w-])(?:" +
                      "|".join(sorted(map(re.escape, WORDS), key=len, reverse=True)) +
                      r")(?=\s))\s*(" + "|".join(sorted(UNITS, key=len, reverse=True)) + r")\b", re.I)
CLOCK = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?(?=\b|$)", re.I)


ONES = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                                   "seventeen eighteen nineteen".split(), 1)}
TENS = {w: i * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_ONE = "|".join(sorted(ONES, key=len, reverse=True))
_UNIT = "|".join(sorted(UNITS, key=len, reverse=True))


def _digits(t: str) -> str:
    """Spoken amounts as figures: "forty five minutes" -> "45 minutes", "an hour and a half" -> "1.5 hour"."""
    t = re.sub(rf"\b({'|'.join(TENS)})(?:[\s-]+({_ONE}))?\b", lambda m: str(TENS[m.group(1)] + ONES.get(m.group(2) or "", 0)), t)
    t = re.sub(rf"\b({_ONE})\b(?=\s+(?:and a |{_UNIT}\b))", lambda m: str(ONES[m.group(1)]), t)
    t = re.sub(rf"\ba (?:couple(?: of)?|pair of)\s+(?=(?:{_UNIT})\b)", "2 ", t)
    t = re.sub(r"\b(?:three|3)[\s-]quarters of an hour\b", "45 minutes", t)
    t = re.sub(r"\b(?:a )?quarter of an hour\b", "15 minutes", t)
    t = re.sub(rf"\b(\d+) and a half\s+({_UNIT})\b", r"\1.5 \2", t)
    return re.sub(rf"\b(an?|\d+)\s+({_UNIT}) and a half\b", lambda m: f"{1 if m.group(1)[0] == 'a' else m.group(1)}.5 {m.group(2)}", t)


def duration(text: str) -> float | None:
    """Seconds in "1 hour 30 minutes", "90s", "half an hour" (None if there's no duration)."""
    total, found = 0.0, False
    for num, unit in DURATION.findall(_digits(text.lower())):
        n = WORDS.get(num.lower()) if num.lower() in WORDS else float(num)
        total += float(n) * UNITS[unit.lower()]
        found = True
    return total if found else None


def _clock(text: str) -> tuple[int, int] | None:
    t = text.lower()
    if re.search(r"\bnoon|midday\b", t):
        return 12, 0
    if "midnight" in t:
        return 0, 0
    best = None
    for m in CLOCK.finditer(t):
        h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").replace(".", "")
        if not m.group(2) and not ap and not re.search(r"\b(at|by|for|around)\s+" + re.escape(m.group(0).strip()), t):
            continue     # a bare number ("in 3 days", "the 24th") isn't a time unless it says "at 7"
        if h > 23 or mi > 59 or (ap and h > 12):
            continue
        if ap == "pm" and h < 12:
            h += 12
        elif ap == "am" and h == 12:
            h = 0
        elif not ap and h < 7 and re.search(r"\b(evening|tonight|afternoon)\b", t):
            h += 12
        elif not ap and 1 <= h <= 11 and re.search(r"\b(evening|tonight|afternoon)\b", t):
            h += 12
        best = (h, mi)
    return best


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


def _named(t: str, now: datetime) -> datetime | None:
    """"25th December", "Dec 25 2026", "the 28th", "Christmas": without this they were read as today."""
    m, n = MONTH_DAY.search(t), DAY_MONTH.search(t)
    if m or n:
        day, month, year = (int(m[2]), m[1], m[3]) if m else (int(n[1]), n[2], n[3])
        month = MONTHS.index(month[:3]) + 1
        return datetime(int(year), month, day) if year else _next(day, month, now)
    for words, month, day in FEASTS:
        if re.search(words, t):
            return _next(day, month, now)
    if re.search(r"\beaster\b", t):
        from ..festive import easter
        plus = timedelta(days=1 if "monday" in t else 0)
        d = datetime.combine(easter(now.year), datetime.min.time()) + plus
        return d if d.date() >= now.date() else datetime.combine(easter(now.year + 1), datetime.min.time()) + plus
    m = re.search(r"\bthe (\d{1,2})(?:st|nd|rd|th)\b", t)
    if m and 1 <= int(m[1]) <= 31:
        d = datetime.combine(now.date(), datetime.min.time())
        while d.day != int(m[1]):
            d += timedelta(days=1)
        return d
    return None


def _date(text: str, now: datetime) -> datetime | None:
    t = text.lower()
    named = _named(t, now)
    if named:
        return named
    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})", t)
    if m:
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", t)      # day/month (the way it's written here)
    if m:
        y = int(m.group(3)) if m.group(3) else now.year
        y += 2000 if y < 100 else 0
        d = datetime(y, int(m.group(2)), int(m.group(1)))
        if not m.group(3) and d.date() < now.date():
            d = d.replace(year=y + 1)
        return d
    if "day after tomorrow" in t:
        return datetime.combine((now + timedelta(days=2)).date(), datetime.min.time())
    if "tomorrow" in t:
        return datetime.combine((now + timedelta(days=1)).date(), datetime.min.time())
    if re.search(r"\b(today|tonight|this (morning|afternoon|evening))\b", t):
        return datetime.combine(now.date(), datetime.min.time())
    for i, name in enumerate(DAYS):
        if re.search(rf"\b{name}\b", t):
            ahead = (i - now.weekday()) % 7
            if ahead == 0 or "next" in t:
                ahead = ahead or 7
            return datetime.combine((now + timedelta(days=ahead)).date(), datetime.min.time())
    if "next week" in t:
        return datetime.combine((now + timedelta(days=7)).date(), datetime.min.time())
    return None


def parse(text: str, now: datetime | None = None) -> datetime:
    now = now or datetime.now()
    t = (text or "").strip().lower()
    if not t:
        raise ValueError("no time given")
    if re.search(r"\b(yesterday|ago|last (night|week|month|year))\b", t):         # "2 hours ago" isn't "in 2 hours"
        raise ValueError(f"'{text}' has already passed")
    t = re.sub(r"(\d)\s*([ap])\.?\s?m\b\.?", r"\1 \2m", re.sub(r"(\d)\s*e\.?\s?m\b\.?", r"\1 am", t))         # "251 E.M.": how a.m. is often heard
    t = re.sub(r"(?:^|(?<=\b(?:at|by) )|(?<=\bfor ))(\d{1,2})[. ]?([0-5]\d)(?= [ap]m\b|$)(?!\s*(?:%|minutes?|hours?|seconds?))",
               lambda m: f"{int(m[1])}:{m[2]}" if int(m[1]) < 24 else m[0], t)                       # "251", "2.51 am", "2 51": a clock time, no number of minutes
    if t.isdigit() and len(t) <= 4:      # a bare "10": minutes or o'clock? Guessing wrong is worse than asking
        raise ValueError(f"'{text}' is ambiguous: say 'in {t} minutes' or 'at {t}:00'")
    rel = re.search(r"\b(in|after)\s+(.+)", t)
    d = duration(rel.group(2) if rel else t) if (rel or not CLOCK.search(t) or DURATION.search(t)) else None
    if d is not None and (rel or not _date(t, now)):
        return now + timedelta(seconds=d)
    try:     # ISO with a time ("2026-12-24T09:00", "2026-12-24 09:00:00")
        iso = datetime.fromisoformat(t.replace("z", ""))
        if re.search(r"\d[t ]\d", t):
            return iso.replace(tzinfo=None)
    except ValueError:
        pass
    day, clock = _date(t, now), _clock(DAY_MONTH.sub(" ", MONTH_DAY.sub(" ", t)))        # the 12 in "by 12 december" is no clock time
    if day is None and clock is None:
        raise ValueError(f"couldn't tell when '{text}' is (try 'in 20 minutes', '6:30pm', 'tomorrow 7am' or "
                         "'2026-12-24 09:00')")
    if clock is None:
        clock = (9, 0) if not re.search(r"tonight|evening", t) else (20, 0)
    when = (day or datetime.combine(now.date(), datetime.min.time())).replace(hour=clock[0], minute=clock[1])
    if day is None and when <= now:
        when += timedelta(days=1)            # "at 7am" said in the evening means tomorrow
    return when


REPEATS = ("none", "hourly", "daily", "weekdays", "weekly")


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
