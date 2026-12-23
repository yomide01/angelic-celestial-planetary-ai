"""Junior reading a market the way a discretionary trader does: with its own reasoning, not fixed rules.

  gather()  the raw material on three timeframes: candles, the real turning points, averages, yesterday's and this
            week's highs and lows, other markets. No verdicts: nothing here says "trend" or "buy".
  think()   a strong model studies that (and pictures of the charts, when a model that can see is free) and forms its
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

from . import market_fit, playbook
from .trading import atr, ema, rsi

log = logging.getLogger("junior.analyst")

LADDER = {  # entry timeframe -> (big picture, structure, entry)
    "M1": ("M15", "M5", "M1"), "M5": ("H1", "M15", "M5"), "M15": ("H4", "H1", "M15"),
    "M30": ("H4", "H1", "M30"), "H1": ("D1", "H4", "H1"), "H4": ("W1", "D1", "H4"),
    "D1": ("MN1", "W1", "D1"), "W1": ("MN1", "MN1", "W1"),
}
SHOWN = 90          # entry-timeframe candles the drawing chart shows: turning points come from these
OTHERS = ("EURUSD", "USDJPY", "XAUUSD", "US500", "BTCUSD")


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
         "names": names, "tf": {}, "tick_age": 0}
    for n in dict.fromkeys(names):
        r = wait_for(lambda n=n: mt5.copy_rates_from_pos(sym, getattr(mt5, "TIMEFRAME_" + n), 0, 400),
                     lambda x: x is not None and len(x) >= 40)
        if r is None or len(r) < 40:
            raise RuntimeError(f"not enough {n} price history for {sym} yet")
        r = r.copy()
        h, l, c = (r[k].astype(float) for k in ("high", "low", "close"))
        a = float(atr(h, l, c))
        last = SHOWN if n == names[2] else 120
        part = r[-last:]
        turns = turning_points(part, a * (1.6 if n == names[2] else 1.8))[-16:]
        f["tf"][n] = {"rates": r, "atr": a, "turns": turns, "rsi": float(rsi(c)),
                      "ema": {k: float(ema(c, k)[-1]) for k in (20, 50, 200) if len(c) >= k}}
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
    f["others"] = {}
    for o in OTHERS:
        d = mt5.copy_rates_from_pos(o, mt5.TIMEFRAME_D1, 0, 2) if o != sym else None
        if d is not None and len(d) == 2 and d[0]["close"]:
            f["others"][o] = (float(d[1]["close"]) / float(d[0]["close"]) - 1) * 100
    f["server_time"] = int(tick.time)
    return f


def as_text(f: dict, candles: bool = True) -> str:
    """The raw material, compactly, for the model."""
    p = lambda x: f"{x:.{f['digits']}f}"
    utc = time.gmtime()
    out = [f"{f['symbol']}: live price {p(f['price'])}, spread {p(f['spread']) if f['spread'] else 'not shown on this chart'}. Chart clock now "
           f"{when(f['server_time'])}; real time {time.strftime('%a %d %b %Y %H:%M', utc)} UTC.",
           "Reference prices: " + ", ".join(f"{k} {p(v)}" for k, v in f["marks"].items()) + "."]
    if f["others"]:
        out.append("Other markets today: " + ", ".join(f"{k} {v:+.2f}%" for k, v in f["others"].items()) + ".")
    big, mid, ent = f["names"]
    for n in dict.fromkeys((big, mid, ent)):
        d, daily = f["tf"][n], n in ("D1", "W1", "MN1")
        out.append(f"\n== {n} ({'big picture' if n == big else 'structure' if n == mid else 'entry timeframe'}) == "
                   f"average candle range (ATR) {p(d['atr'])}; RSI14 {d['rsi']:.0f}; "
                   + ", ".join(f"EMA{k} {p(v)}" for k, v in d["ema"].items()))
        before: dict = {}
        turns = []
        for s in d["turns"][-(16 if n == ent else 9):]:
            was = before.get(s["kind"])
            order = "" if was is None else "higher " if s["price"] > was else "lower "       # plain fact, so it isn't misread
            before[s["kind"]] = s["price"]
            turns.append(f"{s.get('id', '') + ' ' if s.get('id') else ''}{order}{s['kind']} {p(s['price'])} "
                         f"({when(s['t'], daily)}{', leg still running' if s.get('running') else ''})")
        out.append("Turning points, oldest first (each compared with the one before of its kind): " + "; ".join(turns))
        k = 20 if n == ent else 6
        if not candles:
            continue
        out.append("Last candles, open high low close (the last one is still forming):\n" + "\n".join(
            f"{when(int(b['time']), daily)} {p(b['open'])} {p(b['high'])} {p(b['low'])} {p(b['close'])}"
            for b in d["rates"][-k:]))
    return "\n".join(out) + market_fit.as_text(f)


TASK = """You are a trader with your own mind, looking at one market for one person. You know how the great \
traders work, but that is knowledge, not a rulebook: no fixed strategy, no pattern to match, no indicator that decides. Markets change and each is different, so what worked \
yesterday or somewhere else proves nothing here. Work it out from the evidence in front of you.

Think it through before you answer:
1. What has price really been doing, on each timeframe, and what is DIFFERENT now from before (size of the moves, \
direction, how it behaves at its highs and lows, the time of day, the other markets)?
2. Who is probably in control, who is stuck in a bad position, and where would they have to act?
3. Give at least two honest explanations of what is going on. What would each one make price do next, and which fits the \
evidence better? Say which facts disagree with you.
4. Only then find the strategy that fits THIS chart, structure and condition: one from your library, a mix, or your own. \
Say which you rejected and why. Or stand aside if you'd not put \
your own money on it. What would tell you that the condition has changed and your way no longer applies?

About the numbers: use only prices from the data, exact. The stop goes where your explanation would be proven wrong, \
outside normal noise. Targets go where you actually expect price to be stopped, a little in front. Judge honestly whether \
the reward is worth the risk. Any trade is an idea to study, not advice: nothing is ordered.

Reply with ONE JSON object and nothing else:
{"decision": "buy" | "sell" | "wait",
 "bias": "up" | "down" | "sideways",
 "timeframes": {"<tf>": "one sentence on what this timeframe is doing, with its key prices"},
 "story": "3-5 plain sentences: how price got here, what matters now, and why this decision",
 "condition": "the market's condition now, and what changed, in one sentence",
 "other_view": "the second explanation you considered, and why it's less likely",
 "strategies": [{"name": "...", "verdict": "used" | "mixed in" | "rejected", "why": "max 15 words, from this chart"}],
 "approach": "your way to trade this market now, in a few words of your own",
 "why_fits": "why that suits THIS market at this moment, from the evidence",
 "setup": "short name in your own words",
 "order": "market" | "limit" | "stop",
 "entry": number, "stop": number, "targets": [number, number],
 "why_entry": "...", "why_stop": "...", "why_targets": "...",
 "against": "the best argument AGAINST your view",
 "invalid_if": "what would prove it wrong, with a price",
 "wait_for": "if waiting: exactly what you want to see, in one or two sentences",
 "plans": [{"side": "buy" | "sell", "when": "what must happen first", "entry": number, "stop": number, "target": number}],
 "confidence": 1-10,
 "answer": "what you say to the person: 4-8 plain spoken sentences answering exactly what they asked - what you see, the \
strategy that fits now and why, your trade or what you're waiting for with the exact prices, and what would prove you wrong. \
No headings, no lists, no jargon they'd have to look up, no promise of profit",
 "levels": [{"price": number, "why": "max 4 words"}],
 "zones": [{"low": number, "high": number, "from": "s4", "why": "max 4 words"}],
 "trendlines": [{"from": "s3", "to": "s7", "why": "max 4 words"}]}
For "wait", leave out setup, order, entry, stop, targets and their reasons, and give 1-2 plans: what you'd do if price \
does what you're waiting for (none is better than a poor one). For a trade, \
leave out plans and wait_for. levels: 1-3 that matter most. zones: 0-2. \
trendlines: 0-2, only through turning points of the entry timeframe by their id (two highs or two lows), and only when \
the line is really respected."""


def think(router, f: dict, charts: bytes | None = None, question: str = "", cancel=None) -> tuple[dict, str, list[str]]:
    """(the view, which model, anything code still disagrees with). Raises RuntimeError when no model gives a usable one."""
    import base64

    from ..core.orchestrator import _json_from
    reading, names = playbook.choose(router, as_text(f, candles=False), cancel)
    books = (f"\n\n== From your library, looked up for this condition ==\n{playbook.pages(names)}\nUse one, mix them, or reject "
             "them all: they are other people's ideas, and this market decides.") if names else ""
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
        return [{"role": "system", "content": TASK}, {"role": "user", "content": content}, *history]

    best, best_wrong, name = None, None, ""
    avoid: set[str] = set()
    for _ in range(4):
        try:
            brain, resp = router.complete(messages, role="planner", max_tokens=2200 if history else 3000, cancel=cancel,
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
        log.info("analysis by %s: %s, %d thing(s) to correct %s", brain.name, view["decision"], len(wrong), wrong)
        if best is None or len(wrong) < len(best_wrong):
            best, best_wrong, name = view, wrong, brain.model
        if not wrong or len(history) >= 4 or wrong == ["soft: against and invalid_if are missing"]:       # (not worth another round)
            break
        history += [{"role": "assistant", "content": json.dumps(view)},
                    {"role": "user", "content": "I compared that with the real prices. Fix these, rethinking the idea if it "
                     "doesn't hold up any more (\"wait\" is fine), and send the whole JSON again:\n- " + "\n- ".join(wrong)}]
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
    try:
        v["confidence"] = max(1, min(10, int(float(v.get("confidence") or 5))))
    except (TypeError, ValueError):
        v["confidence"] = 5
    return v


def known_prices(f: dict) -> np.ndarray:
    got = [f["price"], *f["marks"].values()]
    for n, d in f["tf"].items():
        k = 20 if n == f["names"][2] else 6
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
    if side in ("buy", "sell"):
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
        r1, r2 = abs(t[0] - e) / risk, abs(t[-1] - e) / risk
        if r2 < 0.98:
            wrong.append(f"even the last target pays less than the risk ({r2:.2f} times)")
        elif r1 < 0.8:
            wrong.append(f"soft: the first target pays only {r1:.2f} times the risk: is that worth it?")
        gap = (e - price) * up
        if abs(e - price) > 3 * M["atr"]:
            wrong.append(f"the entry {p(e)} is far from the live price {p(price)}")
        if abs(gap) <= 0.15 * a:
            v["order"] = "market"
        else:                                    # only a matter of naming: which order type that entry is
            v["order"] = "stop" if gap > 0 else "limit"
    elif not v.get("wait_for"):
        wrong.append("you're waiting, but wait_for doesn't say what for")
    if not str(v.get("against") or "").strip() or not str(v.get("invalid_if") or "").strip():
        wrong.append("soft: against and invalid_if are missing")
    lean = {"buy": 1, "sell": -1}.get(side) or {"up": 1, "down": -1}.get(str(v.get("bias")).lower(), 0)
    at = next((x for x in map(_num, re.findall(r"(?<![\w.])\d[\d,]*\.?\d*", str(v.get("invalid_if") or "").replace(". ", " ")))
               if x and 0.8 * price < x < 1.25 * price), None)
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
                                                   "against", "answer")) + " " + " ".join(map(str, v["timeframes"].values()))
    odd = []
    for m in re.findall(r"(?<![\w.])\d[\d,]*\.?\d*(?![\w%])", words):
        x = _num(m.rstrip(".,"))
        if x and 0.8 * price < x < 1.25 * price and np.abs(known - x).min() > max(0.5 * a, 10 ** -f["digits"]):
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
    if gain < 0.98 * risk:
        return f"it pays only {gain / risk:.2f} times the risk"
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


def usable(v: dict, wrong: list[str]) -> dict:
    """The view with whatever still disagrees with the real prices taken out: a drawing goes, a broken trade becomes "wait"."""
    v = dict(v)
    bad = " ".join(wrong)
    v["levels"] = [x for x in v["levels"] if x.get("price") is not None and f"level {x['price']} " not in bad]
    v["trendlines"] = [x for x in v["trendlines"] if f"trendline {x.get('from')}-{x.get('to')}" not in bad]
    if "zone" in bad:
        v["zones"] = []
    v["plans"] = [q for q in v["plans"] if not q.get("bad")][:2] if v["decision"] == "wait" else []
    trade = [w for w in wrong if not w.startswith(("soft:", "level", "trendline", "zone", "a zone", "these prices", "you're waiting", "plan to"))]
    if v["decision"] != "wait" and trade:
        v["dropped"] = f"{v['decision']} at {v['entry']}: " + "; ".join(trade)
        v["decision"], v["entry"], v["stop"], v["targets"] = "wait", None, None, []
        v["answer"] = ""                         # it argued for the trade that was just dropped
    return v


def spoken(v: dict, f: dict, drawn: str = "", picture: str = "") -> str:
    """What the user hears and reads: the analyst's own words, with the numbers added by code. No other model retells it."""
    p = lambda x: f"{x:.{f['digits']}f}"
    out = [str(v.get("answer") or "").strip() or " ".join(str(v.get(k) or "") for k in ("story", "why_fits", "wait_for")).strip()]
    chosen = [s for s in v["strategies"] if s.get("name") and s.get("why")]
    if chosen:
        out.append("**Strategies:** " + " ".join(f"{str(s.get('verdict') or 'weighed').capitalize()}: {s['name']} - "
                                                 f"{str(s['why']).rstrip('.')}." for s in chosen[:4]))
    if v["decision"] != "wait":
        risk = abs(v["entry"] - v["stop"])
        out.append(f"**{v['decision'].upper()} idea:** entry {p(v['entry'])}, stop {p(v['stop'])}, " + ", ".join(
            f"target {i} {p(t)} ({abs(t - v['entry']) / risk:.1f} times the risk)" for i, t in enumerate(v["targets"], 1)) + ".")
    for q in v["plans"]:
        r = abs(q["target"] - q["entry"]) / abs(q["entry"] - q["stop"])
        out.append(f"**Plan to {q['side']}, only if {str(q.get('when') or 'it triggers').rstrip('.')}:** entry {p(q['entry'])}, stop "
                   f"{p(q['stop'])}, target {p(q['target'])} ({r:.1f} times the risk).")
    if v.get("dropped"):
        out.append("I dropped a trade idea because its numbers didn't hold up against the real prices.")
    only = {**v, **dict.fromkeys(("story", "why_entry", "why_stop", "against", "condition"), ""), "timeframes": {}}
    slips = [w.removeprefix("soft: ") for w in fits(only, f) + misread(only, f)]      # what it says here that isn't so
    if slips:
        out.append("Correction, from the data: " + "; ".join(slips[:3]) + ".")
    out.append(f"Confidence {v['confidence']}/10. {drawn} An idea to study, not advice; I placed no order.".replace("  ", " "))
    if picture:
        out.append(f"Picture: {picture}")
    return "\n\n".join(x for x in out if x)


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
            f"The other explanation: {v.get('other_view') or ''}"]
    if v["decision"] == "wait":
        out.append(f"Decision: WAIT, no trade now. {v.get('wait_for') or ''}")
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
                f"Why those targets: {v.get('why_targets', '')}"]
    out += [f"Against it: {v.get('against', '')}", f"Wrong if: {v.get('invalid_if', '')}", f"Confidence: {v['confidence']}/10."]
    return "\n".join(x for x in out if x.split(": ", 1)[-1].strip())


def marks(v: dict, f: dict) -> list[dict]:
    """The drawings for this view: lines, then trend lines, then the boxes (which go behind the candles)."""
    p = lambda x: f"{x:.{f['digits']}f}"
    E = f["tf"][f["names"][2]]
    ids = {s["id"]: s for s in E["turns"]}
    lines, slopes, boxes = [], [], []
    if v["decision"] != "wait":
        risk = abs(v["entry"] - v["stop"])
        lines = [{"kind": "line", "name": "Junior entry", "text": f"{v['decision'].upper()} {v['order']} {p(v['entry'])}",
                  "colour": "DodgerBlue", "p1": v["entry"]},
                 {"kind": "line", "name": "Junior out", "text": f"Stop {p(v['stop'])}", "colour": "Crimson", "p1": v["stop"]}]
        lines += [{"kind": "line", "name": f"Junior target {i}", "text": f"TP{i} {p(t)} ({abs(t - v['entry']) / risk:.1f}R)",
                   "colour": "LimeGreen", "p1": t} for i, t in enumerate(v["targets"], 1)]
    for i, q in enumerate(v["plans"][:2], 1):
        lines.append({"kind": "line", "name": f"Junior plan {i}", "colour": "Orange", "p1": q["entry"],
                      "text": f"Plan: {q['side'].upper()} {p(q['entry'])}, stop {p(q['stop'])}, target {p(q['target'])}"})
    taken = [x["p1"] for x in lines]
    for i, x in enumerate(v["levels"][:3], 1):
        if all(abs(x["price"] - y) > 0.25 * E["atr"] for y in taken):
            taken.append(x["price"])
            lines.append({"kind": "line", "name": f"Junior level {i}", "colour": "Gray", "p1": x["price"],
                          "text": f"{re.sub(r'[ ]*[0-9][0-9.,]*$', '', str(x.get('why') or 'level'))[:32]} {p(x['price'])}"})
    for i, t in enumerate(v["trendlines"][:2], 1):
        a, b = ids[str(t["from"])], ids[str(t["to"])]
        slopes.append({"kind": "trend", "name": f"Junior trend {i}", "text": str(t.get("why") or "")[:32], "colour": "Gold",
                       "p1": a["price"], "p2": b["price"], "t1": a["t"], "t2": b["t"]})
    for i, z in enumerate(v["zones"][:2], 1):
        start = next((s for s in E["turns"] if z["low"] - 0.2 * E["atr"] <= s["price"] <= z["high"] + 0.2 * E["atr"]),
                     ids.get(str(z.get("from"))))           # from the first time price turned there
        boxes.append({"kind": "box", "name": f"Junior zone {i}", "text": str(z.get("why") or "zone")[:40],
                      "colour": "DarkSlateBlue", "p1": z["high"], "p2": z["low"], "t1": start["t"] if start else None,
                      "fill": True})
    if v["decision"] != "wait":
        boxes += [{"kind": "box", "name": "Junior risk", "colour": "Maroon", "p1": v["entry"], "p2": v["stop"], "right": True,
                   "fill": True},
                  {"kind": "box", "name": "Junior reward", "colour": "DarkGreen", "p1": v["entry"], "p2": v["targets"][-1],
                   "right": True, "fill": True}]
    return lines + slopes + boxes
