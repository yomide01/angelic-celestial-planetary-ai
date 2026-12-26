"""Angelic reading a market the way a discretionary trader does: with its own reasoning, not fixed rules.

  gather()  the raw material on three timeframes: candles, the real turning points, averages, yesterday's and this
            week's highs and lows. market_facts adds how fresh it is, structure, levels, odds, session and news.
  think()   a strong model argues both sides, gives odds and decides. It studies that (and pictures of the charts, when a model that can see is free) and forms its
            own view: what the market is doing, whether there is a trade at all, where, why, and what would prove it wrong.
  check()   code compares its numbers with the real prices: sides, a stop behind a real turning point, targets at real
            levels, honest reward-to-risk, no invented prices. It never supplies an idea; mistakes go back to the model once.
  marks()   what to draw on the chart for that view.
"""
from __future__ import annotations

import json
import logging
import re
import time

import numpy as np

from . import market_facts, market_fit, market_risk, playbook
from .trading import atr, ema, rsi

log = logging.getLogger("angelic.analyst")

LADDER = {  # entry timeframe -> (big picture, structure, entry)
    "M1": ("M15", "M5", "M1"), "M5": ("H1", "M15", "M5"), "M15": ("H4", "H1", "M15"),
    "M30": ("H4", "H1", "M30"), "H1": ("D1", "H4", "H1"), "H4": ("W1", "D1", "H4"),
    "D1": ("MN1", "W1", "D1"), "W1": ("MN1", "MN1", "W1"),
}
CANDLES = 14        # entry-timeframe candles written out for the model (the turning points tell the rest)
SHOWN = 90          # entry-timeframe candles the drawing chart shows: turning points come from these
MOST = 80           # nobody knows the next candles better than this many percent: stronger claims are read as this


def turning_points(rates, size: float) -> list[dict]:
    """The market's real turns: highs and lows after which price moved at least `size` the other way."""
    h, l, t = rates["high"].astype(float), rates["low"].astype(float), rates["time"]
    out: list[dict] = []
    hi = lo = 0
    way = 0
    for i in range(1, len(h)):
        if h[i] > h[hi]:
            hi = i
        if l[i] < l[lo]:
            lo = i
        if way >= 0 and h[hi] - l[i] >= size and i > hi:
            out.append({"kind": "high", "i": hi, "price": float(h[hi]), "t": int(t[hi])})
            way, lo = -1, hi + 1 + int(np.argmin(l[hi + 1:i + 1]))
            hi = i
        elif way <= 0 and h[i] - l[lo] >= size and i > lo:
            out.append({"kind": "low", "i": lo, "price": float(l[lo]), "t": int(t[lo])})
            way, hi = 1, lo + 1 + int(np.argmax(h[lo + 1:i + 1]))
            lo = i
    if way > 0 and out and h[hi] > 0:           # the leg still running
        out.append({"kind": "high", "i": hi, "price": float(h[hi]), "t": int(t[hi]), "running": True})
    elif way < 0 and out:
        out.append({"kind": "low", "i": lo, "price": float(l[lo]), "t": int(t[lo]), "running": True})
    return out


def when(t: int, daily: bool = False) -> str:
    return time.strftime("%d %b %Y" if daily else "%a %d %b %H:%M", time.gmtime(t))


def gather(mt5, sym: str, names: tuple[str, str, str]) -> dict:
    def wait_for(get, good):                     # a market MT5 has only just been asked for arrives in a few seconds
        end = time.time() + 12
        while not good(got := get()) and time.time() < end:
            time.sleep(0.4)
        return got
    info = mt5.symbol_info(sym)
    tick = wait_for(lambda: mt5.symbol_info_tick(sym), lambda k: k is not None and k.bid)
    price = float(tick.bid or 0) if tick is not None else 0.0
    if not price:
        raise RuntimeError(f"no live price for {sym} right now (is the market closed?)")
    f = {"symbol": sym, "digits": info.digits, "price": price, "spread": max(float(tick.ask - tick.bid), 0.0),
         "names": names, "tf": {}, "repairs": []}
    for n in dict.fromkeys(names):
        r = wait_for(lambda n=n: mt5.copy_rates_from_pos(sym, getattr(mt5, "TIMEFRAME_" + n), 0, 400),
                     lambda x: x is not None and len(x) >= 40)
        if r is None or len(r) < 40:
            raise RuntimeError(f"not enough {n} price history for {sym} yet")
        r, mended = market_facts.clean(r.copy())
        f["repairs"] += [f"{n}: {x}" for x in mended]
        if len(r) < 40:
            raise RuntimeError(f"not enough {n} price history for {sym} yet")
        h, l, c = (r[k].astype(float) for k in ("high", "low", "close"))
        a = float(atr(h[:-1], l[:-1], c[:-1]))    # finished candles: one that has just begun would make the market look calm
        if not a > 0:
            raise RuntimeError(f"{sym} hasn't moved at all on {n}: this price history can't be read")
        last = SHOWN if n == names[2] else 120
        part = r[-last:]
        turns = turning_points(part, a * (1.6 if n == names[2] else 1.8))[-16:]
        f["tf"][n] = {"rates": r, "atr": a, "turns": turns, "rsi": float(rsi(c)),
                      "ema": {k: float(ema(c, k)[-1]) for k in (20, 50, 200) if len(c) >= 2 * k}}      # (shorter: still leaning on its first value)
    for i, s in enumerate(f["tf"][names[2]]["turns"], 1):
        s["id"] = f"s{i}"
    day = mt5.copy_rates_from_pos(sym, mt5.TIMEFRAME_D1, 0, 6)
    week = mt5.copy_rates_from_pos(sym, mt5.TIMEFRAME_W1, 0, 2)
    f["marks"] = {}
    if day is not None and len(day) > 1:
        f["marks"] = {"today open": float(day[-1]["open"]), "today high": float(day[-1]["high"]),
                      "today low": float(day[-1]["low"]), "yesterday high": float(day[-2]["high"]),
                      "yesterday low": float(day[-2]["low"]), "yesterday close": float(day[-2]["close"])}
    if week is not None and len(week) > 1:
        f["marks"].update({"this week high": float(week[-1]["high"]), "this week low": float(week[-1]["low"]),
                           "last week high": float(week[-2]["high"]), "last week low": float(week[-2]["low"])})
    f["server_time"] = int(tick.time)
    return f


def as_text(f: dict, candles: bool = True) -> str:
    """The raw material, compactly, for the model."""
    p = lambda x: f"{x:.{f['digits']}f}"
    utc = time.gmtime(f.get("now"))
    out = [f"{f['symbol']}: live price {p(f['price'])}, spread {p(f['spread']) if f['spread'] else 'not shown on this chart'}. Chart clock now "
           f"{when(f['server_time'])}; real time {time.strftime('%a %d %b %Y %H:%M', utc)} UTC.",
           "Reference prices: " + ", ".join(f"{k} {p(v)}" for k, v in f["marks"].items()) + "."]
    out.append(market_facts.as_text(f))
    big, mid, ent = f["names"]
    for n in dict.fromkeys((big, mid, ent)):
        d, daily = f["tf"][n], n in ("D1", "W1", "MN1")
        out.append(f"\n== {n} ({'big picture' if n == big else 'structure' if n == mid else 'entry timeframe'}) == "
                   f"average candle range (ATR) {p(d['atr'])}; RSI14 {d['rsi']:.0f}; "
                   + ", ".join(f"EMA{k} {p(v)}" for k, v in d["ema"].items()))
        before: dict = {}
        turns = []
        for s in d["turns"][-(14 if n == ent else 7):]:
            was = before.get(s["kind"])
            order = "" if was is None else "higher " if s["price"] > was else "lower "       # plain fact, so it isn't misread
            before[s["kind"]] = s["price"]
            turns.append(f"{s.get('id', '') + ' ' if s.get('id') else ''}{order}{s['kind']} {p(s['price'])} "
                         f"({when(s['t'], daily)}{', leg still running' if s.get('running') else ''})")
        out.append("Turning points, oldest first (each compared with the one before of its kind): " + "; ".join(turns))
        k = CANDLES if n == ent else 3
        if not candles:
            continue
        out.append("Last candles, open high low close (the last one is still forming):\n" + "\n".join(
            f"{when(int(b['time']), daily)} {p(b['open'])} {p(b['high'])} {p(b['low'])} {p(b['close'])}"
            for b in d["rates"][-k:]))
    return "\n".join(out) + market_fit.as_text(f)


TASK = """You are a trader with your own mind, looking at one market for one person. You know how the great traders work, but \
that is knowledge, not a rulebook: no fixed strategy, no indicator that decides. Markets change, so work it out from the evidence \
in front of you. Fill the JSON in its order: argue BOTH sides before you decide.

- Odds: say how likely it is that price is HIGHER than now after {ahead} {tf} candles ({time}). Start from the measured odds in the data and move away \
from them only as far as today's evidence carries you; 50 is a coin flip, honest odds are nearly always between 35 and 65, and you will be \
scored on them. Always lean one way or say what makes it even; "sideways" is a finding (both edges hold), not a way out.
- Then decide. A trade needs: a place to be wrong that is outside normal noise, a target price can usually reach, and odds that pay after the \
spread. If that is there, take it; waiting has a cost too. If it isn't, wait, and say what is missing. Not every market offers something.
- Numbers: only prices from the data, exact. The stop goes where the idea is proven wrong. Targets go a little in front of where you expect \
price to be stopped; the first must pay at least its risk after the spread, or it isn't a trade yet. Old prices or a closed market: only plans. Everything is an idea to study: nothing is ordered.

Reply with ONE JSON object and nothing else:
{{"timeframes": {{"<tf>": "one sentence: what it is doing, with its key prices"}},
 "up_case": "the best honest case for higher prices, from the data",
 "down_case": "the best honest case for lower prices, from the data",
 "story": "2-4 plain sentences: how price got here, what is different now, which case is stronger and why",
 "other_view": "what would happen if the weaker case is the true one",
 "prob_up": 0-100,
 "condition": "the market's condition now, in one sentence",
 "strategies": [{{"name": "...", "verdict": "used" | "mixed in" | "rejected", "why": "max 12 words, from this chart"}}],
 "approach": "your way to trade this market now, in a few words of your own",
 "decision": "buy" | "sell" | "wait",
 "why_now": "why act now, or what is missing for a trade",
 "why_not": "the best argument against your decision: why not wait, or why not trade",
 "invalid_if": "what would prove your lean wrong, with a price",
 "order": "market" | "limit" | "stop", "entry": number, "stop": number, "targets": [number, number],
 "chance": 0-100 that the first target comes before the stop,
 "why_entry": "...", "why_stop": "...", "why_targets": "...",
 "wait_for": "if waiting: exactly what you want to see",
 "plans": [{{"side": "buy" | "sell", "when": "what must happen first", "entry": number, "stop": number, "target": number}}],
 "answer": "what you say to the person: 4-7 plain spoken sentences answering exactly what they asked - what you see, which way you lean and how \
sure you are, your trade or what you're waiting for with the exact prices, and what would prove you wrong. No headings, no lists, no jargon, no \
promise of profit",
 "levels": [{{"price": number, "why": "max 4 words"}}],
 "zones": [{{"low": number, "high": number, "from": "s4", "why": "max 4 words"}}],
 "trendlines": [{{"from": "s3", "to": "s7", "why": "max 4 words"}}]}}
For "wait", leave out order, entry, stop, targets, chance and their reasons, and give 1-2 plans near enough to matter (none is better than a \
poor one; its stop outside noise, its target paying more than its risk). For a trade, leave out plans and wait_for. levels: the 1-2 that matter \
most. zones, trendlines: at most 1 each, only if they add something; a trendline joins two highs or two lows of the entry timeframe by id."""


def task(f: dict) -> str:
    ent = f["names"][2]
    return TASK.format(ahead=market_facts.AHEAD, tf=ent, time=market_facts.span(ent))


def serious(wrong: list[str]) -> list[str]:
    """What is worth asking the model again for. Code deals with the rest: a bad drawing goes, a note is added."""
    return [w for w in wrong if not w.startswith(("soft:", "level", "trendline", "zone", "a zone", "plan to"))]


def think(router, f: dict, charts: bytes | None = None, question: str = "", cancel=None) -> tuple[dict, str, list[str]]:
    """(the view, which model, anything code still disagrees with). Raises RuntimeError when no model gives a usable one."""
    import base64

    from ..core.orchestrator import _json_from
    names = playbook.relevant(f)
    books = (f"\n\n== From your library, opened at this condition ==\n{playbook.pages(names)}\nThe last one is there to argue. Use one, mix "
             "them, take another you know, or reject them all: they are other people's ideas, and this market decides.")
    f["consulted"] = names
    first = f"The person asked: {question}\n\n" if question else ""
    history: list[dict] = []

    def messages(brain):
        # corrections leave out the candles and the library: the free models that are left often take only small requests
        ask = first + (as_text(f, candles=False) if history else as_text(f) + books)
        content: object = ask
        if charts and brain.vision:
            content = [{"type": "text", "text": ask + "\n\nThe charts I just looked at, from the biggest timeframe to the "
                        "entry timeframe, are attached. Use them for the shape of the move; take prices from the data."},
                       {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," +
                                                           base64.b64encode(charts).decode()}}]
        return [{"role": "system", "content": task(f)}, {"role": "user", "content": content}, *history]

    best, best_wrong, name = None, None, ""
    avoid: set[str] = set()
    for _ in range(4):
        try:
            brain, resp = router.complete(messages, role="planner", effort="medium", max_tokens=2200 if history else 3000, cancel=cancel,
                                          prefer_not=frozenset(avoid))
        except RuntimeError as e:
            if best is None or (cancel is not None and cancel.is_set()):
                raise RuntimeError(str(e).rstrip(". ")) from e
            log.info("no model free for corrections (%s): keeping what holds up", e)
            break
        said = resp.choices[0].message.content or ""
        log.info("%s used %s tokens", brain.name, getattr(getattr(resp, "usage", None), "total_tokens", "?"))
        view = _json_from(said)
        if not view or view.get("decision") not in ("buy", "sell", "wait"):
            log.info("%s gave no usable analysis", brain.name)
            avoid.add(brain.model)
            continue
        view = tidy(view)
        wrong = check(view, f, again=bool(history))
        bad = serious(wrong)
        if view["decision"] == "wait" and view["plans"] and all(q.get("bad") for q in view["plans"]) and not history:
            bad += [w for w in wrong if w.startswith("plan to")]             # a wait without one good plan helps nobody: ask once
        log.info("analysis by %s: %s, %s%% up, %d thing(s) to correct %s", brain.name, view["decision"], view.get("prob_up"), len(bad), wrong)
        # judged by its serious mistakes only: a "wait" has less in it to get wrong, which doesn't make it the better reading
        if best is None or len(serious(wrong)) < len(serious(best_wrong)) or (bad == [] and history):
            best, best_wrong, name = view, wrong, brain.model
        if not bad or len(history) >= 4:
            break
        history += [{"role": "assistant", "content": json.dumps({k: x for k, x in view.items() if k not in ("numbers", "said_up")})},
                    {"role": "user", "content": "I compared that with the real prices. Correct these points and send the whole JSON again. "
                     "Keep your reading if only a number was off; change the decision only if the point really takes the idea away. The person "
                     "never saw the first version: write every text, \"answer\" too, without mentioning a correction or an earlier idea:\n- "
                     + "\n- ".join(bad)}]
    if best is None:
        raise RuntimeError("no model gave a usable analysis just now")
    return best, name, best_wrong


def _num(v) -> float | None:
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def tidy(v: dict) -> dict:
    """The same view with its numbers as numbers and its lists as lists."""
    v = dict(v)
    for k in ("entry", "stop"):
        v[k] = _num(v.get(k))
    t = v.get("targets")
    v["targets"] = [x for x in (_num(i) for i in (t if isinstance(t, list) else [t])) if x is not None][:3]
    if isinstance(v.get("wait_for"), dict):      # some models split it by side
        v["wait_for"] = " ".join(f"For a {k}: {x}" for k, x in v["wait_for"].items())
    for k in ("levels", "zones", "trendlines", "plans", "strategies"):
        v[k] = [x for x in v.get(k) or [] if isinstance(x, dict)] if isinstance(v.get(k), list) else []
    v["timeframes"] = v["timeframes"] if isinstance(v.get("timeframes"), dict) else {}
    for k, x in v.items():                       # code works out the reward itself; odd dashes don't speak well
        if isinstance(x, str):
            v[k] = re.sub(r"[ ]*\(?[~\u2248]?\s*\d+(\.\d+)?\s?R\b\)?", "", x.translate({0x2011: "-", 0x202F: " "})) \
                if k.startswith("why") else x.translate({0x2011: "-", 0x202F: " "})
    for x in v["trendlines"]:                    # "s6 lower low 1.0662" -> s6
        for k in ("from", "to"):
            x[k] = m.group(0).lower() if (m := re.search(r"\bs\d+\b", str(x.get(k) or ""), re.I)) else x.get(k)
    for k in ("prob_up", "chance"):
        x = _num(str(v.get(k)).rstrip("% ")) if v.get(k) is not None else None
        if x is not None and 0 < x < 1:           # 0.62 for 62
            x *= 100
        v[k] = x if x is not None and 0 <= x <= 100 else None
    if v["prob_up"] is not None:
        v["said_up"], v["prob_up"] = v["prob_up"], max(100 - MOST, min(MOST, v["prob_up"]))
        v["bias"] = "up" if v["prob_up"] >= 55 else "down" if v["prob_up"] <= 45 else "sideways"
    if v["chance"] is not None:
        v["chance"] = min(v["chance"], 90.0)
    v["against"] = v.get("against") or v.get("why_not") or ""
    sure = v["chance"] if v.get("decision") != "wait" and v["chance"] is not None else None if v["prob_up"] is None else \
        max(v["prob_up"], 100 - v["prob_up"])
    try:                                         # the same thing out of ten; its own number only when it gave no odds
        v["confidence"] = max(1, min(10, round(sure / 10) if sure is not None else int(float(v.get("confidence") or 5))))
    except (TypeError, ValueError):
        v["confidence"] = 5
    return v


def prices_in(text: str, price: float) -> list[tuple[str, float]]:
    """The prices named in a text (not the "1" of "1 candle", the 50 of "50 average", a percentage or a time)."""
    out = []
    for m in re.finditer(r"(?<![\w.,:])\d[\d,]*(?:\.\d+)?(k\b)?(?![\w%:])(?!\.\d)", text):
        said = m.group(0).rstrip(",")
        x = _num(said.rstrip("k"))
        x = x * 1000 if x and m.group(1) else x
        places = len(said.partition(".")[2])
        if not x or not 0.8 * price < x < 1.25 * price or (price < 20 and places < 2) or (
                not places and price < 1000 and re.match(r"\s*-?\s*(?:%|percent|candle|day|hour|minute|average|period|EMA|times|out of|point|pip|to 1)",
                                                         text[m.end():], re.I)):
            continue
        out.append((said, x))
    return out


def known_prices(f: dict) -> np.ndarray:
    got = [f["price"], *f["marks"].values()]
    for n, d in f["tf"].items():
        k = 20 if n == f["names"][2] else 6
        got += [float(x) for g in f.get("places") or [] for x in (g["low"], g["high"])] if n == f["names"][2] else []
        got += [s["price"] for s in d["turns"]] + list(d["ema"].values())
        for c in ("open", "high", "low", "close"):
            got += [float(x) for x in d["rates"][c][-k:]]
    return np.array(got)


def line_breaks(rates, a: dict, b: dict, room: float) -> int:
    """How many candles between two turning points closed clearly through the line that joins them."""
    t = rates["time"].astype(np.int64)
    i, j = int(np.searchsorted(t, a["t"])), int(np.searchsorted(t, b["t"]))
    if j - i < 2:
        return 0
    line = np.linspace(a["price"], b["price"], j - i + 1)
    c = rates["close"][i:j + 1].astype(float)
    return int(((line - c if a["kind"] == "low" else c - line) > room).sum())


def trade_trouble(v: dict, f: dict, places: np.ndarray, turns: list[dict]) -> list[str]:
    """What is wrong with the trade itself: sides, noise, costs, its own odds."""
    p = lambda x: f"{x:.{f['digits']}f}"
    mid, ent = f["names"][1:]
    E, M = f["tf"][ent], f["tf"][mid]
    a, price, side, wrong = E["atr"], f["price"], v["decision"], []
    if not (f.get("health") or {"fresh": True})["fresh"]:
        return [f"no trade can be taken now: {f['health']['why']}. Decide \"wait\", with a plan for when it trades again"]
    up = 1 if side == "buy" else -1
    e, s, t = v["entry"], v["stop"], v["targets"]
    if e is None or s is None or not t:
        return [f"a {side} needs entry, stop and targets as numbers"]
    if (e - s) * up <= 0:
        wrong.append(f"a {side} has its stop {'below' if up > 0 else 'above'} the entry; yours is entry {p(e)}, stop {p(s)}")
    if any((x - e) * up <= 0 for x in t) or any((y - x) * up <= 0 for x, y in zip(t, t[1:], strict=False)):
        wrong.append(f"a {side} has its targets {'above' if up > 0 else 'below'} the entry, nearest first; yours are "
                     f"{', '.join(map(p, t))}")
    if wrong:
        return wrong
    risk = abs(e - s)
    need = max(3 * f["spread"], 0.7 * a)
    if risk < need:
        wrong.append(f"the stop is only {p(risk)} from the entry, inside normal noise (spread {p(f['spread'])}, ATR {p(a)})")
    edge = [x["price"] for x in turns if x["kind"] == ("low" if up > 0 else "high") and not x.get("running")]
    edge += [E["rates"]["low" if up > 0 else "high"][-6:].astype(float).min() if up > 0 else
             E["rates"]["high"][-6:].astype(float).max()]
    if not any((x - s) * up >= 0 and (e - x) * up >= -0.1 * a for x in edge):
        wrong.append(f"soft: no real {'low' if up > 0 else 'high'} sits between the entry {p(e)} and the stop {p(s)}, so the stop "
                     "isn't behind anything")
    for z in v["zones"]:                     # a stop inside the very zone the trade leans on gets hit by an ordinary retest
        lo, hi = _num(z.get("low")), _num(z.get("high"))
        if lo is not None and hi is not None and lo < s < hi and ((lo + hi) / 2 - e) * up < 0:
            wrong.append(f"soft: your stop {p(s)} is inside your own zone {p(lo)}-{p(hi)}: price may test that zone without "
                         f"breaking it. Put the stop beyond {p(lo if up > 0 else hi)}, or say why not, and work out the reward again")
    for x in t:
        if np.abs(places - x).min() > 0.8 * a:
            wrong.append(f"soft: target {p(x)} isn't near anything price has reacted to: why there?")
        elif ((places - e) * up > 0.5 * risk).any() and (0 <= (x - places) * up).any() and \
                ((x - places)[(x - places) * up >= 0] * up).min() < 0.12 * a:
            wrong.append(f"soft: target {p(x)} is just past the level it aims at: put it a little in front, where price "
                         "gets to first")
    n = v["numbers"] = market_risk.of_idea(v, f)
    if n["far"] < 0.98:
        wrong.append(f"even the last target pays less than the risk once the spread is paid ({n['far']:.2f} times)")
    elif n["rr"] < 0.8:
        wrong.append(f"soft: the first target pays only {n['rr']:.2f} times the risk after the spread")
    if v.get("chance") is None:
        wrong.append("chance is missing: how likely (0-100) is the first target before the stop?")
    elif v["chance"] / 100 < n["need"] - 0.005:
        wrong.append(f"by your own odds this loses money: you give the first target {v['chance']:.0f}%, but after the spread it must work "
                     f"{n['need'] * 100:.0f}% of the time to break even. Is there a better entry, stop or target, or no trade?")
    if n["past"] is not None and v.get("chance") is not None and v["chance"] / 100 > n["past"] + 0.2:
        wrong.append(f"soft: {v['chance']:.0f}% for the first target is a lot: from any moment in this market's past that happened "
                     f"{n['past'] * 100:.0f}% of the time")
    if v.get("prob_up") is not None and (v["prob_up"] - 50) * up < 0:
        wrong.append(f"you say {side}, but give {v['prob_up']:.0f}% for higher prices: the decision and the odds disagree")
    due = market_facts.soon(f, market_facts.HOLD * market_facts.SECONDS[ent] / 4)
    if due and str(due["what"]).split()[0].lower() not in " ".join(str(v.get(k) or "") for k in ("answer", "why_not", "story")).lower():
        wrong.append(f"soft: {due['cur']} {due['what']} is due while this idea runs: price can jump over the stop then")
    gap = (e - price) * up
    if abs(e - price) > 3 * M["atr"]:
        wrong.append(f"the entry {p(e)} is far from the live price {p(price)}")
    if abs(gap) <= 0.15 * a:
        v["order"] = "market"
    else:                                    # only a matter of naming: which order type that entry is
        v["order"] = "stop" if gap > 0 else "limit"
    return wrong


def check(v: dict, f: dict, again: bool = False) -> list[str]:
    """What in this view doesn't agree with the real prices (empty = nothing)."""
    p = lambda x: f"{x:.{f['digits']}f}"
    big, mid, ent = f["names"]
    E, M = f["tf"][ent], f["tf"][mid]
    a, price, wrong = E["atr"], f["price"], []
    turns = E["turns"] + M["turns"] + f["tf"][big]["turns"]
    places = np.array([s["price"] for s in turns] + list(f["marks"].values()))
    ids = {s["id"]: s for s in E["turns"]}
    side = v["decision"]
    if v.get("prob_up") is None:
        wrong.append("prob_up is missing: give the chance (0-100) that price is higher later")
    elif f.get("odds") and abs(v["said_up"] - f["odds"]["fair"] * 100) > 20:
        wrong.append(f"soft: {v['said_up']:.0f}% for higher is far from what this market usually does from here (about "
                     f"{f['odds']['fair'] * 100:.0f}%)")
    if side in ("buy", "sell"):
        wrong += trade_trouble(v, f, places, turns)
    elif not v.get("wait_for"):
        wrong.append("you're waiting, but wait_for doesn't say what for")
    if not str(v.get("against") or "").strip() or not str(v.get("invalid_if") or "").strip():
        wrong.append("soft: against and invalid_if are missing")
    lean = {"buy": 1, "sell": -1}.get(side) or {"up": 1, "down": -1}.get(str(v.get("bias")).lower(), 0)
    at = next((x for _, x in prices_in(str(v.get("invalid_if") or ""), price)), None)
    if lean and at and (at - price) * lean > 0:
        wrong.append(f"soft: you lean {'up' if lean > 0 else 'down'}, but {p(at)} in invalid_if is where you'd be RIGHT, not wrong")
    if side == "wait":
        for q in v["plans"]:
            q["asked"] = again
            q["entry"], q["stop"], q["target"] = _num(q.get("entry")), _num(q.get("stop")), _num(q.get("target"))
            said = plan_trouble(q, f)
            if said:
                q["bad"] = True
                wrong.append(f"plan to {q.get('side')}: {said}")
        ok = [q for q in v["plans"] if not q.get("bad")]
        if len({q["side"] for q in ok}) == 2 and max(q["entry"] for q in ok) - min(q["entry"] for q in ok) < a:
            lean = "" if v.get("prob_up") is None or abs(v["prob_up"] - 50) < 5 else "buy" if v["prob_up"] > 50 else "sell"
            for q in (q for q in ok if q["side"] != lean):               # the one it leans to may stay
                q["bad"] = True
                wrong.append(f"plan to {q['side']}: the buy and the sell start within one average candle of each other, so noise would trigger both")
    wrong += fits(v, f)
    for x in list(v["levels"]):
        x["price"] = _num(x.get("price"))
        if x["price"] is None or np.abs(places - x["price"]).min() > 0.6 * a:
            wrong.append(f"level {x['price']} isn't at a turning point or reference price")
    for z in v["zones"]:
        z["low"], z["high"] = _num(z.get("low")), _num(z.get("high"))
        if z["low"] is None or z["high"] is None or z["low"] >= z["high"]:
            wrong.append("a zone needs low < high")
        elif z["high"] - z["low"] > 4 * a or min(np.abs(places - z["low"]).min(), np.abs(places - z["high"]).min(),
                                                 0 if ((places >= z["low"]) & (places <= z["high"])).any() else 9e9) > 0.6 * a:
            wrong.append(f"zone {p(z['low'])}-{p(z['high'])} isn't around a real turning point, or is too tall")
    for tl in v["trendlines"]:
        i, j = ids.get(str(tl.get("from"))), ids.get(str(tl.get("to")))
        if not i or not j or i["t"] >= j["t"] or i["kind"] != j["kind"]:
            wrong.append(f"trendline {tl.get('from')}-{tl.get('to')} must join two highs or two lows of the entry timeframe, "
                         "earlier to later")
        elif line_breaks(E["rates"], i, j, 0.35 * a) > 0:
            wrong.append(f"trendline {tl['from']}-{tl['to']}: candles closed straight through it, so it isn't respected")
        else:
            says = str(tl.get("why") or "").lower()
            rising = j["price"] > i["price"]
            if re.search(r"down|descend|fall|lower" if rising else r"up|ascend|ris|higher", says):
                wrong.append(f"soft: trendline {tl['from']}-{tl['to']} is {'rising' if rising else 'falling'}, but you call it '{says}'")
                tl["why"] = f"{'rising' if rising else 'falling'} {i['kind']}s"
    wrong += misread(v, f)
    known = np.concatenate([known_prices(f), np.array([x for x in [v["entry"], v["stop"], *v["targets"],
                            *(x["price"] for x in v["levels"]), *(z["low"] for z in v["zones"]),
                            *(z["high"] for z in v["zones"])] if x is not None])])
    words = " ".join(str(v.get(k) or "") for k in ("story", "why_entry", "why_stop", "why_targets", "invalid_if", "wait_for",
                                                   "against", "answer", "up_case", "down_case", "why_now")) + " " + " ".join(map(str, v["timeframes"].values()))
    odd = []
    tidy_step = 10 ** np.floor(np.log10(price)) / 20          # 3550, 46500, 1.05: round numbers people watch, not claims about the chart
    for m, x in prices_in(words, price):
        exact = 0.5 * 10 ** -len(m.rstrip("k").partition(".")[2]) * (1000 if m.endswith("k") else 1)          # "1.065" may be a rounded 1.06538
        if np.abs(known - x).min() > max(0.5 * a, exact) and abs(x / tidy_step - round(x / tidy_step)) > 1e-6:
            odd.append(m)
    if odd:
        wrong.append("these prices in your text aren't in the data: " + ", ".join(dict.fromkeys(odd)))
    return wrong


def plan_trouble(q: dict, f: dict) -> str:
    """Why an "if this happens" plan can't be right (empty = fine)."""
    p, a = (lambda x: f"{x:.{f['digits']}f}"), f["tf"][f["names"][2]]["atr"]
    if q.get("side") not in ("buy", "sell") or None in (q["entry"], q["stop"], q["target"]):
        return "it needs side, entry, stop and target as numbers"
    up = 1 if q["side"] == "buy" else -1
    risk, gain = (q["entry"] - q["stop"]) * up, (q["target"] - q["entry"]) * up
    if risk <= 0 or gain <= 0:
        return f"entry {p(q['entry'])}, stop {p(q['stop'])}, target {p(q['target'])} are on the wrong sides of each other"
    if risk < max(3 * f["spread"], 0.7 * a):
        return f"its stop is only {p(risk)} away, inside normal noise (ATR {p(a)})"
    if (pays := market_risk.after_cost(q["entry"], q["stop"], q["target"], f["spread"])[0]) < 0.98:
        return f"it pays only {pays:.2f} times the risk after the spread"
    if abs(q["entry"] - f["price"]) > 5 * a:
        return f"its entry {p(q['entry'])} is {abs(q['entry'] - f['price']) / a:.0f} average candles away: too far to matter soon"
    places = np.array([s["price"] for d in f["tf"].values() for s in d["turns"]] + list(f["marks"].values()))
    if np.abs(places - q["target"]).min() > 1.2 * a:
        q["projected"] = True
        if not q.get("asked"):
            return f"price has never turned near your target {p(q['target'])} (nearest: {p(places[np.abs(places - q['target']).argmin()])}): a slip?"
    return ""


def fits(v: dict, f: dict) -> list[str]:
    """Statements about averages and RSI that the numbers contradict. (Which strategy to use is never judged here.)"""
    p, out, small = (lambda x: f"{x:.{f['digits']}f}"), [], f["names"][2]
    said = [(n, str(t)) for n, t in v["timeframes"].items() if n in f["tf"]] + [
        (small, str(v.get(k) or "")) for k in ("why_entry", "story", "condition", "answer")]
    for n, text in said:
        d = f["tf"][n]
        for how, k in re.findall(r"price[^.;,]{0,30}\b(above|below)\s+(?:both\s+|the\s+|its\s+)*EMA\s?(20|50|200)\b", text, re.I):
            e = d["ema"].get(int(k))
            if e and abs(f["price"] - e) > 0.1 * d["atr"] and (f["price"] > e) != (how.lower() == "above"):
                out.append(f"soft: on {n} price {p(f['price'])} is {'above' if f['price'] > e else 'below'} EMA{k} ({p(e)})")
        for k, role in re.findall(r"EMA\s?(20|50|200)\b[^.;,]{0,50}\b(support|resistance)\b", text, re.I):
            e = d["ema"].get(int(k))
            if e and abs(f["price"] - e) > 0.1 * d["atr"] and (f["price"] > e) != (role.lower() == "support"):
                out.append(f"soft: EMA{k} on {n} ({p(e)}) is {'below' if f['price'] > e else 'above'} price, so it can't be {role.lower()} now")
        if re.search(r"(?<!not )(?<!no )(?<!n't )(?<!lack of )\boversold\b", text, re.I) and min(x["rsi"] for x in f["tf"].values()) > 31:
            out.append(f"soft: nothing is oversold: RSI on {n} is {d['rsi']:.0f}")
        if re.search(r"(?<!not )(?<!no )(?<!n't )(?<!lack of )\boverbought\b", text, re.I) and max(x["rsi"] for x in f["tf"].values()) < 69:
            out.append(f"soft: nothing is overbought: RSI on {n} is {d['rsi']:.0f}")
    return list(dict.fromkeys(out))


def misread(v: dict, f: dict) -> list[str]:
    """"lower low 3582.33" when that low was higher than the one before it: said wrong about the chart."""
    real: dict = {}
    for d in f["tf"].values():
        last: dict = {}
        for s in d["turns"]:
            if s["kind"] in last:
                real.setdefault((s["kind"], round(s["price"], f["digits"])), set()).add(
                    "higher" if s["price"] > last[s["kind"]] else "lower")
            last[s["kind"]] = s["price"]
    words = " ".join(str(v.get(k) or "") for k in ("story", "why_entry", "why_stop", "against", "answer")) + " " + " ".join(
        map(str, v["timeframes"].values()))
    out = []
    for how, kind, num in re.findall(r"\b(higher|lower)[\s\u2011-]+(high|low)\b[^.;,\d]{0,14}(\d[\d,]*\.?\d*k?)", words, re.I):
        rough = num.lower().endswith("k")        # "46.7k"
        x = _num(num.lower().rstrip("k.,"))
        x = x * 1000 if x and rough else x
        was = next((o for (k, p), o in real.items() if k == kind.lower() and x and abs(p - x) < (0.15 if rough else 0.05) * f["tf"][f["names"][2]]["atr"]),
                   None)
        if was and how.lower() not in was:
            out.append(f"soft: {num} is a {next(iter(was))} {kind.lower()} than the one before it, not a {how.lower()} {kind.lower()}")
    return out


def drop(v: dict, why: str, say: str) -> dict:
    """The view without its trade. Its own words argued for that trade, so code says what is left of it."""
    v.update(dropped=why, decision="wait", entry=None, stop=None, targets=[], chance=None, numbers=None,
             answer=f"No trade from me now: {say}. {v.get('story') or ''}".strip())
    return v


def usable(v: dict, wrong: list[str]) -> dict:
    """The view with whatever still disagrees with the real prices taken out: a drawing goes, a broken trade becomes "wait"."""
    v = dict(v)
    bad = " ".join(wrong)
    v["levels"] = [x for x in v["levels"] if x.get("price") is not None and f"level {x['price']} " not in bad]
    v["trendlines"] = [x for x in v["trendlines"] if f"trendline {x.get('from')}-{x.get('to')}" not in bad]
    if "zone" in bad:
        v["zones"] = []
    v["plans"] = [q for q in v["plans"] if not q.get("bad")][:2] if v["decision"] == "wait" else []
    trade = [w for w in serious(wrong) if not w.startswith(("these prices", "you're waiting", "prob_up", "chance is"))]
    if v["decision"] != "wait" and trade:
        shut = next((w for w in trade if w.startswith("no trade can be taken")), "")
        drop(v, f"{v['decision']} at {v['entry']}: " + "; ".join(trade),
             "this market isn't live, so there is no price to trade at" if shut else
             "I had an idea, but its numbers didn't hold up against the real prices")
    return v


def spoken(v: dict, f: dict, drawn: str = "", picture: str = "") -> str:
    """What the user hears and reads: the analyst's own words, with the numbers added by code. No other model retells it."""
    p = lambda x: f"{x:.{f['digits']}f}"
    out = [str(v.get("answer") or "").strip() or " ".join(str(v.get(k) or "") for k in ("story", "why_fits", "wait_for")).strip()]
    if not (f.get("health") or {"fresh": True})["fresh"]:
        out.insert(0, f"**Not live:** {f['health']['why']}. This is preparation, not a price you can trade at.")
    chosen = [s for s in v["strategies"] if s.get("name") and s.get("why")]
    if chosen:
        out.append("**Strategies:** " + " ".join(f"{str(s.get('verdict') or 'weighed').capitalize()}: {s['name']} - "
                                                 f"{str(s['why']).rstrip('.')}." for s in chosen[:4]))
    if v["decision"] != "wait":
        risk = abs(v["entry"] - v["stop"])
        out.append(f"**{v['decision'].upper()} idea:** entry {p(v['entry'])}, stop {p(v['stop'])}, " + ", ".join(
            f"target {i} {p(t)} ({abs(t - v['entry']) / risk:.1f} times the risk)" for i, t in enumerate(v["targets"], 1)) + ".")
        if v.get("numbers"):
            out.append("**Is it worth it?** " + market_risk.idea_text(v["numbers"], v.get("chance")))
    for q in v["plans"]:
        r = abs(q["target"] - q["entry"]) / abs(q["entry"] - q["stop"])
        out.append(f"**Plan to {q['side']}, only if {str(q.get('when') or 'it triggers').rstrip('.')}:** entry {p(q['entry'])}, stop "
                   f"{p(q['stop'])}, target {p(q['target'])} ({r:.1f} times the risk).")
    only = {**v, **dict.fromkeys(("story", "why_entry", "why_stop", "against", "condition"), ""), "timeframes": {}}
    slips = [w.removeprefix("soft: ") for w in fits(only, f) + misread(only, f)]      # what it says here that isn't so
    if slips:
        out.append("Correction, from the data: " + "; ".join(slips[:3]) + ".")
    if (said := odds_text(v, f)):
        out.append("**Odds:** " + said)
    if (care := market_risk.stand_aside(f)[0 if (f.get("health") or {"fresh": True})["fresh"] else 1:]):
        out.append("**Careful:** " + "; ".join(care) + ".")
    out.append(f"{drawn} An idea to study, not advice; I placed no order.".replace("  ", " ").strip())
    if picture:
        out.append(f"Picture: {picture}")
    return "\n\n".join(x for x in out if x)


def odds_text(v: dict, f: dict) -> str:
    """How sure, as odds that will be scored, next to what this market usually does."""
    if v.get("prob_up") is None:
        return ""
    ent, x = f["names"][2], v["prob_up"]
    side = "higher" if x >= 50 else "lower"
    out = f"{max(x, 100 - x):.0f}% that price is {side} in {market_facts.span(ent)} (a coin flip is 50%"
    if f.get("odds"):
        usual = f["odds"]["fair"] * 100
        out += f"; from moments like this it was {side} about {usual if x >= 50 else 100 - usual:.0f}% of the time"
    return out + "). I'll check this one against what happens."


def honest(text: str, source: str) -> bool:
    """Does a retelling only use prices and claims that are in the analyses it's based on?"""
    nums = lambda s: {x.replace(",", "").rstrip("0").rstrip(".") if "." in x else x.replace(",", "")
                      for x in re.findall(r"(?<![\w.])\d[\d,]*(?:\.\d+)?", s)}
    have = nums(source)
    if any(x not in have for x in nums(text) if len(x.replace(".", "")) >= 4):
        return False
    return all(w not in text.lower() or w in source.lower() for w in (
        "oversold", "overbought", "channel", "rsi", "macd", "ema", "divergence", "order block", "fair value gap", "head and shoulders"))


def write_up(v: dict, f: dict) -> str:
    """The view in words, with the numbers worked out by code."""
    p = lambda x: f"{x:.{f['digits']}f}"
    out = [f"{f['symbol']} at {p(f['price'])}. My read: {v.get('bias', '?')}. {v.get('story', '')}"]
    out += [f"- {n}: {t}" for n, t in v["timeframes"].items()]
    out += [f"Condition now: {v.get('condition') or ''}", f"My way to trade it now: {v.get('approach') or ''}",
            f"Why that suits it: {v.get('why_fits') or ''}",
            "Strategies I weighed: " + "; ".join(f"{s.get('name')} ({s.get('verdict')}): {s.get('why')}" for s in v["strategies"][:5]),
            f"The case for up: {v.get('up_case') or ''}", f"The case for down: {v.get('down_case') or ''}",
            f"The other explanation: {v.get('other_view') or ''}", f"Odds: {odds_text(v, f)}"]
    if not (f.get("health") or {"fresh": True})["fresh"]:
        out.insert(1, f"NOT LIVE: {f['health']['why']}. Preparation only.")
    if v["decision"] == "wait":
        out.append(f"Decision: WAIT, no trade now. {v.get('why_now') or ''} {v.get('wait_for') or ''}")
        for q in v["plans"]:
            r = abs(q["target"] - q["entry"]) / abs(q["entry"] - q["stop"])
            out.append(f"Plan to {q['side']} only if {q.get('when') or 'it triggers'}: entry "
                       f"{p(q['entry'])}, stop {p(q['stop'])}, target {p(q['target'])} ({r:.1f}R).")
        if v.get("dropped"):
            out.append(f"(I dropped an idea that didn't hold up against the real prices: {v['dropped']}.)")
    else:
        risk = abs(v["entry"] - v["stop"])
        out.append(f"Decision: {v['decision'].upper()} ({v.get('setup', 'setup')}), {v.get('order')} order at {p(v['entry'])}. "
                   f"Stop {p(v['stop'])} ({p(risk)} away). " + ", ".join(
                       f"TP{i} {p(t)} ({abs(t - v['entry']) / risk:.1f}R)" for i, t in enumerate(v["targets"], 1)) + ".")
        out += [f"Why there: {v.get('why_entry', '')}", f"Why that stop: {v.get('why_stop', '')}",
                f"Why those targets: {v.get('why_targets', '')}", f"Why now: {v.get('why_now') or ''}",
                f"Worth it?: {market_risk.idea_text(v['numbers'], v.get('chance')) if v.get('numbers') else ''}"]
    out += [f"Against it: {v.get('against', '')}", f"Wrong if: {v.get('invalid_if', '')}",
            f"Careful: {'; '.join(market_risk.stand_aside(f))}"]
    return "\n".join(x for x in out if x.split(": ", 1)[-1].strip())


def marks(v: dict, f: dict) -> list[dict]:
    """The drawings for this view: lines, then trend lines, then the boxes (which go behind the candles)."""
    p = lambda x: f"{x:.{f['digits']}f}"
    E = f["tf"][f["names"][2]]
    ids = {s["id"]: s for s in E["turns"]}
    lines, slopes, boxes = [], [], []
    if v["decision"] != "wait":
        risk = abs(v["entry"] - v["stop"])
        lines = [{"kind": "line", "name": "Angelic entry", "text": f"{v['decision'].upper()} {v['order']} {p(v['entry'])}",
                  "colour": "DodgerBlue", "p1": v["entry"]},
                 {"kind": "line", "name": "Angelic out", "text": f"Stop {p(v['stop'])}", "colour": "Crimson", "p1": v["stop"]}]
        lines += [{"kind": "line", "name": f"Angelic target {i}", "text": f"TP{i} {p(t)} ({abs(t - v['entry']) / risk:.1f}R)",
                   "colour": "LimeGreen", "p1": t} for i, t in enumerate(v["targets"], 1)]
    for i, q in enumerate(v["plans"][:2], 1):
        lines.append({"kind": "line", "name": f"Angelic plan {i}", "colour": "Orange", "p1": q["entry"],
                      "text": f"Plan: {q['side'].upper()} {p(q['entry'])}, stop {p(q['stop'])}, target {p(q['target'])}"})
    taken = [x["p1"] for x in lines]
    for i, x in enumerate(v["levels"][:2], 1):
        if all(abs(x["price"] - y) > 0.25 * E["atr"] for y in taken):
            taken.append(x["price"])
            lines.append({"kind": "line", "name": f"Angelic level {i}", "colour": "Gray", "p1": x["price"],
                          "text": f"{re.sub(r'[ ]*[0-9][0-9.,]*$', '', str(x.get('why') or 'level'))[:32]} {p(x['price'])}"})
    for i, t in enumerate(v["trendlines"][:1], 1):
        a, b = ids[str(t["from"])], ids[str(t["to"])]
        slopes.append({"kind": "trend", "name": f"Angelic trend {i}", "text": str(t.get("why") or "")[:32], "colour": "Gold",
                       "p1": a["price"], "p2": b["price"], "t1": a["t"], "t2": b["t"]})
    for i, z in enumerate(v["zones"][:1], 1):
        start = next((s for s in E["turns"] if z["low"] - 0.2 * E["atr"] <= s["price"] <= z["high"] + 0.2 * E["atr"]),
                     ids.get(str(z.get("from"))))           # from the first time price turned there
        boxes.append({"kind": "box", "name": f"Angelic zone {i}", "text": str(z.get("why") or "zone")[:40],
                      "colour": "DarkSlateBlue", "p1": z["high"], "p2": z["low"], "t1": start["t"] if start else None,
                      "fill": True})
    if v["decision"] != "wait":
        boxes += [{"kind": "box", "name": "Angelic risk", "colour": "Maroon", "p1": v["entry"], "p2": v["stop"], "right": True,
                   "fill": True},
                  {"kind": "box", "name": "Angelic reward", "colour": "DarkGreen", "p1": v["entry"], "p2": v["targets"][-1],
                   "right": True, "fill": True}]
    return lines + slopes + boxes
