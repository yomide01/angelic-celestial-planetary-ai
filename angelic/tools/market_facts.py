"""What a professional checks before having an opinion, worked out by code so no model has to guess it.

health()   how fresh and complete the prices are: closed market, weekend, late feed, missing or impossible candles
session()  which trading centres are open, what opens or closes soon, holidays and the weekend gap
measure()  structure per timeframe, volatility regime, levels with their distance, what this market usually does in the next
           candles (the odds to start from), and how related markets move with it
news()     scheduled economic news from a free public calendar (no key). Unknown is said as unknown, never as "none"

Facts only. Nothing here says buy or sell.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import time

import numpy as np

from .trading import ema

log = logging.getLogger("angelic.market_facts")

SECONDS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400, "W1": 604800, "MN1": 2592000}
AHEAD = 12          # odds are always about the price this many entry candles from now, so they can be scored later
HOLD = 48           # a trade idea is given this many entry candles to work out
RELATED = ("EURUSD", "USDJPY", "XAUUSD", "US500", "BTCUSD")


def span(tf: str, candles: int = AHEAD) -> str:
    """"12 hours", "6 hours", "12 days"."""
    s = SECONDS[tf] * candles
    n, unit = (s / 86400, "day") if s >= 172800 else (s / 3600, "hour") if s >= 3600 else (s / 60, "minute")
    return f"{n:.0f} {unit}{'' if round(n) == 1 else 's'}"


# ── are these prices any good? ─────────────────────────────────────────────────────────────────────────────
def clean(r: np.ndarray) -> tuple[np.ndarray, list[str]]:
    """The candles in order, without doubles or impossible ones, and what had to be taken out."""
    n, out = len(r), []
    o, h, l, c = (r[k].astype(float) for k in ("open", "high", "low", "close"))
    good = np.isfinite(o + h + l + c) & (l > 0) & (h >= np.maximum(o, c)) & (l <= np.minimum(o, c))
    if not good.all():
        out.append(f"{int((~good).sum())} impossible candles were left out")
        r = r[good]
    _, first = np.unique(r["time"], return_index=True)
    if len(first) != len(r) or (np.diff(first) < 0).any():
        out.append("candles were doubled or out of order and have been put right")
        r = r[first]
    if n and len(r) < 0.95 * n:
        raise RuntimeError(f"{n - len(r)} of {n} candles are damaged, so this price history can't be trusted")
    return r, out


def missing(r: np.ndarray, tf: str) -> int:
    """Candles that aren't there although this market normally trades at that hour (nights and weekends don't count)."""
    step = SECONDS[tf]
    if step > 14400 or len(r) < 50:
        return 0
    t = r["time"].astype(np.int64)
    day, slot = t // 86400, t % 86400 // step
    week = (day + 3) % 7                                     # 0 = Monday
    always = (week >= 5).mean() > 0.15                       # trades at weekends too
    days = max(1, len(np.unique(day[week < 5] if not always else day)))
    usual = np.bincount(slot[week < 5] if not always else slot, minlength=86400 // step) / days >= 0.6
    lost = 0
    for i in np.flatnonzero(np.diff(t) > step):
        gone = np.arange(t[i] + step, t[i + 1], step)[:2000]
        if not always and t[i + 1] - t[i] < 280000 and ((gone // 86400 + 3) % 7 == 5).any():
            continue                                         # an ordinary weekend, whatever hour it starts and ends
        ok = usual[gone % 86400 // step]
        lost += int((ok if always else ok & ((gone // 86400 + 3) % 7 < 5)).sum())
    return lost


_ahead: dict[int, int] = {}         # this terminal's clock, once it has been seen on a live market


def clock_ahead(mt5, now: float | None = None, known: int | None = None) -> int | None:
    """Seconds the chart clock is ahead of world time, read off a market that is trading right now (None: none is). `known`:
    what it was at earlier analyses."""
    now, me = now or time.time(), id(type(mt5))
    if known is not None:
        _ahead.setdefault(me, known)
    utc = time.gmtime(now)
    shut = utc.tm_wday == 5 or (utc.tm_wday == 4 and utc.tm_hour >= 22) or (utc.tm_wday == 6 and utc.tm_hour < 21)
    newest = 0
    for s in ("BTCUSD", "ETHUSD") + (() if shut else RELATED):
        k = mt5.symbol_info_tick(s)
        newest = max(newest, int(getattr(k, "time", 0) or 0))
    gap = newest - now
    whole = round(gap / 1800) * 1800
    # a clock only moves by the summer-time hour: a bigger step back means the newest price itself is hours old
    if newest and abs(gap - whole) < 240 and -18000 <= whole <= 14400 and whole >= _ahead.get(me, -18000) - 3600:
        _ahead[me] = whole
        return whole
    return _ahead.get(me)


def health(mt5, f: dict, now: float | None = None) -> dict:
    """{"fresh": may a price be called "now", "why", "notes"}: a professional looks at this before the chart."""
    now, ent = now or time.time(), f["names"][2]
    step, last = SECONDS[ent], int(f["tf"][ent]["rates"]["time"][-1])
    notes = list(dict.fromkeys(f.get("repairs") or []))
    ahead = clock_ahead(mt5, now)
    tick, why = f["server_time"], ""
    if ahead is None:
        why = "nothing is trading that I could read the time from, so I can't tell how old the price is"
    elif (age := now + ahead - tick) > max(600, min(step, 3600)):
        why = f"the last price is {_long(age)} old: this market is closed or the feed has stopped"
    if not why and tick - last > 2 * step and step < 604800:
        why = f"the newest {ent} candle began {_long(tick - last)} ago: this market is closed, or this feed is late"
    E = f["tf"][ent]["rates"][-30:]
    if not why and len(E) == 30 and np.ptp(E["close"][-8:]) == 0 and (E["high"][-8:] == E["low"][-8:]).all():
        why = "the last 8 candles are one flat line: the feed looks frozen"
    for n, d in f["tf"].items():
        lost = missing(d["rates"][-200:], n)
        if lost:
            notes.append(f"{lost} of the last 200 {n} candles are missing, so averages and turning points there are less exact")
    r = f["tf"][ent]["rates"][-60:]
    jump = np.abs(r["open"][1:].astype(float) - r["close"][:-1].astype(float)) / f["tf"][ent]["atr"]
    if len(jump) and jump.max() > 1.5:
        i = int(jump.argmax())
        p = lambda x: f"{x:.{f['digits']}f}"
        notes.append(f"price jumped from {p(r['close'][i])} to {p(r['open'][i + 1])} without trading in between "
                     f"({time.strftime('%a %d %b %H:%M', time.gmtime(int(r['time'][i + 1])))}): a stop there would have been filled late")
    f["health"] = {"fresh": not why, "why": why, "notes": notes, "ahead": ahead}
    return f["health"]


def _long(s: float) -> str:
    return f"{s / 86400:.1f} days" if s >= 172800 else f"{s / 3600:.1f} hours" if s >= 5400 else f"{s / 60:.0f} minutes"


# ── what time is it for this market? ───────────────────────────────────────────────────────────────────────
CENTRES = (("Tokyo", "Asia/Tokyo", 9, 15), ("London", "Europe/London", 8, 16.5), ("New York", "America/New_York", 9.5, 16))
THIN = {(12, 24): "Christmas Eve", (12, 25): "Christmas Day", (12, 26): "Boxing Day", (12, 31): "New Year's Eve", (1, 1): "New Year's Day"}


def session(kind: str, now: float | None = None) -> list[str]:
    from zoneinfo import ZoneInfo
    utc = dt.datetime.fromtimestamp(now or time.time(), dt.timezone.utc)
    out, on, soon = [], [], []
    for name, zone, start, end in CENTRES:
        here = utc.astimezone(ZoneInfo(zone))
        hour = here.hour + here.minute / 60
        if here.weekday() < 5 and start <= hour < end:
            on.append(f"{name} (closes in {_long((end - hour) * 3600)})")
        elif here.weekday() < 5 and 0 < start - hour <= 4:
            soon.append(f"{name} opens in {_long((start - hour) * 3600)}")
    out.append("Main trading hours: " + (", ".join(on) or "none of Tokyo, London or New York is open") +
               ("; " + ", ".join(soon) if soon else "") + ".")
    for day, when in ((utc, "Today"), (utc + dt.timedelta(days=1), "Tomorrow")):
        if (what := THIN.get((day.month, day.day))):
            out.append(f"{when} is {what}: trading is thin, moves can be odd and spreads wide.")
            break
    if kind != "crypto" and utc.weekday() == 4 and utc.hour >= 12:
        out.append(f"The week closes in about {max(0, 22 - utc.hour)} hours: what is held over the weekend can open past its stop.")
    if utc.weekday() >= 5:
        out.append("It's the weekend" + (": crypto trades, but thinly." if kind == "crypto" else ": this market is closed."))
    return out


# ── the measurements ───────────────────────────────────────────────────────────────────────────────────────
def atrs(r: np.ndarray) -> np.ndarray:
    """The average range at every candle, using only that candle and earlier ones."""
    h, l, c = (r[k].astype(float) for k in ("high", "low", "close"))
    tr = np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])))
    return ema(np.concatenate([[h[0] - l[0]], tr]), 27)


def structure(d: dict, price: float) -> str:
    """The order of the real turns, in words: the part models read wrong most often."""
    done = [s for s in d["turns"] if not s.get("running")]
    hi, lo = ([s["price"] for s in done if s["kind"] == k] for k in ("high", "low"))
    if len(hi) < 2 or len(lo) < 2:
        return "too few turns to call"
    up, dn = hi[-1] > hi[-2], lo[-1] > lo[-2]
    say = {(True, True): "rising: higher high and higher low", (False, False): "falling: lower high and lower low",
           (True, False): "widening: higher high but lower low", (False, True): "narrowing: lower high but higher low"}[up, dn]
    return say + (", and price has gone above the last high" if price > hi[-1] else
                  ", and price has gone below the last low" if price < lo[-1] else "")


def _state(c, h, l, a, f20, f50):
    """Three plain facts about every past candle (trend side, place in its range, size of the moves), known at that candle."""
    n = len(c)
    side = np.where((f20 > f50) & (c > f50), 1, np.where((f20 < f50) & (c < f50), -1, 0))
    w = np.lib.stride_tricks.sliding_window_view
    top, low = np.full(n, np.nan), np.full(n, np.nan)
    top[47:], low[47:] = w(h, 48).max(axis=1), w(l, 48).min(axis=1)
    where = np.digitize((c - low) / np.maximum(top - low, 1e-12), [1 / 3, 2 / 3])
    slow = np.full(n, np.nan)
    cum = np.cumsum(np.insert(a, 0, 0.0))
    slow[199:] = (cum[200:] - cum[:-200]) / 200
    size = np.digitize(a / slow, [0.85, 1.15])
    return side, where, size, np.isfinite(top) & np.isfinite(slow)


def odds(r: np.ndarray, ahead: int = AHEAD) -> dict | None:
    """What this market did in the next `ahead` candles: always, and at moments like this one. Closed candles only, and only
    moments whose future is already known, so nothing looks ahead."""
    if len(r) < 600:
        return None
    h, l, c = (r[k].astype(float) for k in ("high", "low", "close"))
    a = atrs(r)
    side, where, size, ok = _state(c, h, l, a, ema(c, 20), ema(c, 50))
    n = len(c) - ahead
    w = np.lib.stride_tricks.sliding_window_view
    up = c[ahead:] > c[:n]
    most = (w(h[1:], ahead).max(axis=1)[:n] - c[:n]) / a[:n]
    least = (c[:n] - w(l[1:], ahead).min(axis=1)[:n]) / a[:n]
    ok_n = ok[:n]
    raw_base, many = float(up[ok_n].mean()), ok_n.sum() / ahead
    base = (raw_base * many + 0.5 * 200) / (many + 200)      # a past rise or fall says little about the next one: pulled to even
    like = ok_n & (side[:n] == side[-1]) & (where[:n] == where[-1]) & (size[:n] == size[-1])
    k = int(like.sum())
    apart = k / ahead                                    # neighbouring moments share their future: this many really count
    raw = float(up[like].mean()) if k else base
    return {"base": raw_base, "n": int(ok_n.sum()), "like": raw, "like_n": k, "apart": apart,
            "fair": (raw * apart + base * 60) / (apart + 60),          # pulled to the long-run rate until there is enough of it
            "up": [float(x) for x in np.quantile(most[ok_n], (0.5, 0.8))],
            "down": [float(x) for x in np.quantile(least[ok_n], (0.5, 0.8))],
            "state": (int(side[-1]), int(where[-1]), int(size[-1]))}


def reached_first(r: np.ndarray, side: int, stop: float, goal: float, hold: int = HOLD) -> tuple[float, int] | None:
    """How often this market's past went `goal` average ranges the right way before `stop` the wrong way, starting anywhere.
    A candle that did both counts as the stop; out of time counts as not reached."""
    if len(r) < 600 or stop <= 0 or goal <= 0:
        return None
    h, l, c = (r[k].astype(float) for k in ("high", "low", "close"))
    a, n = atrs(r), len(c) - hold
    w = np.lib.stride_tricks.sliding_window_view
    at = np.arange(200, n)
    H, L = w(h[1:], hold)[at], w(l[1:], hold)[at]
    good = (H >= (c[at] + goal * a[at])[:, None]) if side > 0 else (L <= (c[at] - goal * a[at])[:, None])
    bad = (L <= (c[at] - stop * a[at])[:, None]) if side > 0 else (H >= (c[at] + stop * a[at])[:, None])
    first = lambda m: np.where(m.any(axis=1), m.argmax(axis=1), hold + 1)
    return float((first(good) < first(bad)).mean()), len(at)


def places(f: dict) -> list[dict]:
    """Every price that turned the market or is a reference, those close together joined, nearest first."""
    a, all_ = f["tf"][f["names"][2]]["atr"], []
    for n, d in f["tf"].items():
        all_ += [(s["price"], n) for s in d["turns"] if not s.get("running")]
    all_ += [(v, k) for k, v in f["marks"].items() if k.endswith(("high", "low"))]
    groups: list[list] = []
    for x in sorted(all_, key=lambda x: x[0]):
        if groups and x[0] - groups[-1][0][0] <= 0.4 * a:
            groups[-1].append(x)
        else:
            groups.append([x])
    out = [{"low": g[0][0], "high": g[-1][0], "n": len(g), "from": list(dict.fromkeys(w for _, w in g))} for g in groups]
    for g in out:
        g["far"] = (g["low"] - f["price"] if g["low"] > f["price"] else g["high"] - f["price"] if g["high"] < f["price"] else 0) / a
    return sorted(out, key=lambda g: abs(g["far"]))


def link(mt5, a: str, b: str) -> float | None:
    """The correlation of two markets' daily moves over the last 60 finished days (None: can't be measured)."""
    if a == b:
        return 1.0
    x, y = (mt5.copy_rates_from_pos(s, mt5.TIMEFRAME_D1, 0, 61) for s in (a, b))
    if x is None or y is None or min(len(x), len(y)) < 30:
        return None
    _, i, j = np.intersect1d(x["time"] // 86400, y["time"] // 86400, return_indices=True)
    if len(i) < 25:
        return None
    u, v = (np.diff(np.log(z["close"].astype(float)))[:-1] for z in (x[i], y[j]))
    return float(np.corrcoef(u, v)[0, 1]) if u.std() > 0 and v.std() > 0 else None


def related(mt5, f: dict) -> list[str]:
    """How other markets have really moved with this one, and what they do today."""
    out = []
    for o in RELATED:
        k = link(mt5, f["symbol"], o) if o != f["symbol"] else None
        if k is None:
            continue
        d = mt5.copy_rates_from_pos(o, mt5.TIMEFRAME_D1, 0, 2)
        today = (float(d["close"][-1]) / float(d["close"][-2]) - 1) * 100
        how = "moves with it" if k > 0.5 else "moves against it" if k < -0.5 else "loosely linked" if abs(k) > 0.25 else "no real link"
        out.append(f"{o} {today:+.2f}% today ({how}, correlation {k:+.2f} over 60 days)")
    return out


def measure(mt5, f: dict) -> dict:
    """Adds the measurements to the analyst's material."""
    big, mid, ent = f["names"]
    E, price = f["tf"][ent], f["price"]
    f["structure"] = {n: structure(d, price) for n, d in f["tf"].items()}
    long = mt5.copy_rates_from_pos(f["symbol"], getattr(mt5, "TIMEFRAME_" + ent), 0, 4000)
    long = clean(long.copy())[0][:-1] if long is not None and len(long) > 600 else None
    f["long"] = long
    f["odds"] = odds(long) if long is not None else None
    r = long if long is not None else E["rates"][:-1]
    a = atrs(r)
    f["wild"] = float((a[max(0, len(a) - 1500):] < a[-1]).mean()) if len(a) > 100 else 0.5
    c = f["tf"][mid]["rates"]["close"][-31:].astype(float)
    straight = abs(c[-1] - c[0]) / max(1e-12, np.abs(np.diff(c)).sum())
    words = f["structure"][mid]
    f["regime"] = ("trending" if words.startswith(("rising", "falling")) and straight > 0.2 else
                   "sideways" if straight < 0.12 else "mixed") + (" calm" if f["wild"] < 0.25 else " wild" if f["wild"] > 0.8 else "")
    f["places"] = places(f)
    f["related"] = related(mt5, f)
    return f


# ── scheduled news ─────────────────────────────────────────────────────────────────────────────────────────
CALENDAR = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"       # free, public, no key; asks to be read rarely
_news_lock = threading.Lock()


def currencies(sym: str, kind: str) -> set[str]:
    s = sym.upper()
    if kind == "forex":
        return {s[:3], s[3:6]}
    if kind == "index":
        for keys, cur in ((("GER", "DE30", "DE40", "EU50", "FR40"), "EUR"), (("UK100",), "GBP"), (("JP225",), "JPY"), (("AUS200",), "AUD"),
                          (("HK50",), "CNY")):
            if any(k in s for k in keys):
                return {cur, "USD"}
    return {"USD"}


def _fetch() -> list[dict]:
    import httpx
    r = httpx.get(CALENDAR, headers={"User-Agent": "Mozilla/5.0"}, timeout=6, follow_redirects=True)
    r.raise_for_status()
    return [{"t": dt.datetime.fromisoformat(x["date"]).timestamp(), "what": str(x["title"])[:60], "cur": str(x["country"])[:4],
             "impact": str(x["impact"])[:8]} for x in r.json() if isinstance(x, dict) and x.get("date") and x.get("title")]


def news(sym: str, kind: str, now: float | None = None, fetch=None) -> dict:
    """{"known": could the calendar be read, "events": [...]} for this market: the last 2 hours and the next 24."""
    from ..config import DATA
    now, path = now or time.time(), DATA / "news_calendar.json"
    with _news_lock:
        try:
            kept = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept = {}
        week = lambda t: int((t // 86400 + 4) // 7)                  # the feed's week starts on Sunday
        age = now - kept.get("at", 0)
        same = week(kept.get("at", 0)) == week(now)
        if not (0 <= age < 6 * 3600 and same) and not (0 <= now - kept.get("tried", 0) < 600):      # after a failure, 10 minutes' rest
            kept["tried"] = now
            try:
                kept = {"at": now, "tried": now, "events": (fetch or _fetch)()}
            except Exception as e:                   # a missing calendar is "unknown", never "nothing is due"
                log.info("news calendar: %s", e)
            try:
                path.write_text(json.dumps(kept), encoding="utf-8")
            except OSError as e:
                log.info("couldn't keep the news calendar: %s", e)
    until = ((week(now) + 1) * 7 - 4) * 86400                    # where this week's calendar ends
    if week(kept.get("at", 0)) != week(now) or not kept.get("events") or (
            until - now > 172800 and max(e["t"] for e in kept["events"]) < now):          # last week's list, still up on a Sunday
        return {"known": False, "events": []}
    mine = currencies(sym, kind)
    rank = {"High": 0, "Holiday": 1, "Medium": 2}
    got = [e for e in kept["events"] if e["cur"] in mine | {"All"} and e["impact"] in rank and -7200 <= e["t"] - now <= 86400]
    got.sort(key=lambda e: (rank[e["impact"]], e["t"]))
    return {"known": True, "events": sorted(got[:6], key=lambda e: e["t"]), "until": until}


def news_text(n: dict, now: float | None = None) -> str:
    now = now or time.time()
    if not n.get("known"):
        return "Scheduled news: the calendar couldn't be read, so what is due is UNKNOWN. Say so; don't assume it's quiet."
    if not n["events"]:
        return "Scheduled news: nothing of weight for this market in the next 24 hours, by the calendar (surprises are never in it)" + (
            "; it ends with this week, so what comes after the weekend is unknown." if n.get("until", now + 1e9) < now + 86400 else ".")
    said = [f"{e['cur']} {e['what']} ({e['impact'].lower()}{' impact' if e['impact'] != 'Holiday' else ''}) " +
            (f"in {_long(e['t'] - now)}" if e["t"] > now else f"{_long(now - e['t'])} ago") for e in n["events"]]
    return "Scheduled news: " + "; ".join(said) + "."


def soon(f: dict, seconds: float) -> dict | None:
    """The first high-impact event within this time, if one is known."""
    now = f.get("now") or time.time()
    return next((e for e in (f.get("news") or {}).get("events", []) if e["impact"] == "High" and 0 < e["t"] - now <= seconds), None)


# ── all of it, for the model ───────────────────────────────────────────────────────────────────────────────
def as_text(f: dict) -> str:
    p = lambda x: f"{x:.{f['digits']}f}"
    ent, o, out = f["names"][2], f.get("odds"), []
    H = f.get("health") or {}
    out.append("DATA: " + ("fresh." if H.get("fresh") else f"NOT LIVE - {H.get('why')}. Prepare for the open; no trade can be taken at this price.")
               + (" Note: " + "; ".join(H["notes"]) + "." if H.get("notes") else ""))
    out += f.get("session") or []
    if f.get("news"):
        out.append(news_text(f["news"], f.get("now")))
    if f.get("structure"):
        out.append("Order of the turns: " + "; ".join(f"{n} {s}" for n, s in f["structure"].items()) + ".")
    if "wild" in f:
        out.append(f"Moves are {'small' if f['wild'] < 0.25 else 'large' if f['wild'] > 0.8 else 'ordinary in size'} for this market: larger than "
                   f"{f['wild'] * 100:.0f}% of its recent past.")
    if f.get("places"):
        a = lambda g: f"{p(g['low'])}{'-' + p(g['high']) if g['high'] - g['low'] > 10 ** -f['digits'] else ''} ({'+'.join(g['from'][:3])}, " \
                      f"{g['n']}x, {abs(g['far']):.1f} ranges away)"
        for word, side in (("above", 1), ("below", -1)):
            near = [g for g in f["places"] if g["far"] * side > 0][:3]
            out.append(f"Nearest places {word}: " + ("; ".join(map(a, near)) or f"none: price is at the {'top' if side > 0 else 'bottom'} of "
                                                                                 "everything I can see") + ".")
    if o:
        out.append(f"Odds to start from, {ent}, next {AHEAD} candles ({span(ent)}): price ended higher {o['base'] * 100:.0f}% of {o['n']} times; at "
                   f"moments like now (same trend side, place and size of moves) {o['like'] * 100:.0f}% of {o['like_n']}, of which only about "
                   f"{o['apart']:.0f} are independent, so honestly about {o['fair'] * 100:.0f}%. Usual furthest move up {o['up'][0]:.1f} average "
                   f"candle ranges (1 time in 5 over {o['up'][1]:.1f}), down {o['down'][0]:.1f} ({o['down'][1]:.1f}).")
    if f.get("related"):
        out.append("Related markets: " + "; ".join(f["related"]) + ".")
    return "\n".join(out)
