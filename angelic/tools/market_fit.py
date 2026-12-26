"""How is this market behaving NOW, and what has changed? And: was Angelic right?

profile()   measures the market's own recent behaviour: how wild and how one-directional it is compared with before, what
            happened lately after breaks, dips and range edges, its busy hours, how much of a normal day is used. Facts
            only: no strategy is attached to a market here. What to do with them is the analyst's own thinking.
remember()  keeps every analysis with its odds; settle() looks later at what price really did, and score() says which were
            right and wrong. What that teaches is worked out in market_learn.
"""
from __future__ import annotations

import json
import logging
import threading
import time

import numpy as np

from . import market_facts, market_learn
from .market_facts import AHEAD, HOLD

log = logging.getLogger("angelic.market_fit")

LATELY = ("breakout", "failed break", "pullback", "range edge")


def kind_of(sym: str, info=None) -> str:
    s, path = sym.upper(), (getattr(info, "path", "") or "").lower()
    if s.startswith(("XAU", "XAG", "XPT", "XPD")) or "metal" in path:
        return "metal"
    if "crypto" in path or s.startswith(("BTC", "ETH", "XRP", "SOL", "LTC", "DOGE", "ADA", "BNB")):
        return "crypto"
    if any(k in path for k in ("oil", "energ")) or any(k in s for k in ("OIL", "BRENT", "WTI", "NGAS")):
        return "energy"
    if any(k in s for k in ("NAS", "US30", "DJ30", "US500", "SPX", "GER", "DE30", "DE40", "UK100", "JP225", "HK50", "AUS200",
                            "EU50", "FR40")) or "indic" in path or "index" in path:
        return "index"
    money = ("USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD", "SEK", "NOK", "ZAR", "TRY", "MXN", "SGD", "PLN", "CNH")
    if s[:3] in money and s[3:6] in money:
        return "forex"
    return "share"


# ── how four ways of trading did on this market ────────────────────────────────────────────────────────────
def how_ways_did(rates, spread: float) -> dict[str, dict]:
    """Per way of trading, before and lately: how many times, how often it won, the average result after costs in R (1 = the
    amount risked), and what entering at random with the same exits gave. (The test itself: market_lab.)"""
    from . import market_lab as lab
    sig, res, out, cut = lab.signals(rates), lab.results(rates, spread), {}, int(len(rates) * 0.7)
    luck = float(np.nanmean(np.concatenate([res[1][0][lab.START:], res[-1][0][lab.START:]])))
    for w in LATELY:
        old, new = lab.take(sig[w], res, 0, cut), lab.take(sig[w], res, cut)
        if len(old) >= 10 and len(new) >= 6:
            out[w] = {k: (len(x), float((x > 1).mean()), float(x.mean())) for k, x in (("old", old), ("new", new))} | {"luck": luck}
    return out


def pokes(f: dict) -> list[str]:
    """Plain facts about the last hours: price went a little past an earlier obvious high or low, and where it is now."""
    from .analyst import when
    say = lambda x: f"{x:.{f['digits']}f}"
    E, out = f["tf"][f["names"][2]], []
    known = [(k, v) for k, v in f["marks"].items() if k.startswith(("yesterday", "last week")) and k.endswith(("high", "low"))]
    for kind, side in (("high", 1), ("low", -1)):
        turns = [s for s in E["turns"] if s["kind"] == kind]
        for s in turns[-2:]:
            before = [(f"the {kind} of {when(x['t'])}", x["price"]) for x in turns if x["t"] < s["t"]] + [
                (k, v) for k, v in known if k.endswith(kind)]
            past = [(n, v) for n, v in before if 0.03 * E["atr"] < (s["price"] - v) * side < 0.6 * E["atr"]]
            if past:
                n, v = max(past, key=lambda x: x[1] * side)
                back = (v - f["price"]) * side
                out.append(f"At {when(s['t'])} price reached {say(s['price'])}, {say(abs(s['price'] - v))} past {n} ({say(v)}); it is now "
                           + (f"back on the other side, {back / E['atr']:.1f} average candles away." if back > 0 else "still beyond it."))
    return out


def profile(mt5, f: dict) -> dict:
    """Adds what is measured about this market to the analyst's material."""
    sym, tf = f["symbol"], f["names"][2]
    info = mt5.symbol_info(sym)
    p = {"kind": kind_of(sym, info), "ways": {}, "facts": []}
    f.setdefault("now", time.time())
    paper = threading.Thread(target=lambda: f.update(news=market_facts.news(sym, p["kind"], f["now"])), name="news-calendar", daemon=True)
    paper.start()                                 # looked up while the measuring is done
    f["session"] = market_facts.session(p["kind"], f["now"]) if tf not in ("D1", "W1") else []
    market_facts.measure(mt5, f)
    if hasattr(mt5, "copy_rates_range"):          # (a chart read in the browser is on world time anyway)
        market_facts.clock_ahead(mt5, f["now"], _clock(_load()))
    market_facts.health(mt5, f, f["now"])
    say = lambda x: f"{x:.{f['digits']}f}"
    E = f["tf"][tf]
    r = f["long"]                                 # closed candles only
    if r is not None:
        p["ways"] = how_ways_did(r, f["spread"])
        p["days"] = (int(r["time"][-1]) - int(r["time"][0])) / 86400
        if tf in ("M1", "M5", "M15", "M30", "H1"):
            hour = (r["time"].astype(np.int64) // 3600) % 24
            size = (r["high"] - r["low"]).astype(float)
            by = {int(x): float(size[hour == x].mean()) for x in np.unique(hour)}
            avg, now = float(size.mean()), int(f["server_time"] // 3600 % 24)
            busy = sorted(sorted(by, key=by.get, reverse=True)[:5])
            p["facts"].append(f"Busiest hours (chart clock): {', '.join(f'{x:02d}:00' for x in busy)}. This hour is normally "
                              f"{by.get(now, avg) / avg:.1f}x the average, the next {by.get((now + 1) % 24, avg) / avg:.1f}x.")
    size, c = (E["rates"]["high"] - E["rates"]["low"]).astype(float), E["rates"]["close"].astype(float)
    if len(c) > 200:
        straight = lambda x: abs(x[-1] - x[0]) / max(1e-12, np.abs(np.diff(x)).sum())
        moved = lambda x: f"{'+' if x[-1] >= x[0] else '-'}{say(abs(x[-1] - x[0]))}"
        p["facts"].append(
            f"Candles are now {size[-24:].mean() / size[-200:-24].mean():.1f}x the size they were before (last 24 against the 176 "
            f"before). Last 24 candles: net {moved(c[-25:])}, directness {straight(c[-25:]):.2f}; the 24 before: net "
            f"{moved(c[-49:-24])}, directness {straight(c[-49:-24]):.2f}; the 96 before that: net {moved(c[-145:-48])}, "
            f"{straight(c[-145:-48]):.2f} (0 = back and forth, 1 = straight line).")
    if f["spread"]:
        p["facts"].append(f"The spread is {f['spread'] / E['atr'] * 100:.0f}% of an average {tf} candle.")
    day = mt5.copy_rates_from_pos(sym, mt5.TIMEFRAME_D1, 0, 21)
    if day is not None and len(day) > 10:
        usual = float((day["high"][:-1] - day["low"][:-1]).mean())
        used = float(day["high"][-1] - day["low"][-1])
        p["facts"].append(f"Today has moved {say(used)}, {used / usual * 100:.0f}% of a normal day ({say(usual)}).")
    n = min(48, len(E["rates"]))
    top, low = float(E["rates"]["high"][-n:].max()), float(E["rates"]["low"][-n:].min())
    p["place"] = (f["price"] - low) / max(1e-12, top - low)
    p["facts"].append(f"In the last {n} {tf} candles price ranged {say(low)}-{say(top)} and is now {p['place'] * 100:.0f}% of the way "
                      "up it.")
    p["facts"] += pokes(f)
    p["pools"] = []
    for kind in ("high", "low"):
        pts = sorted(s["price"] for s in E["turns"] if s["kind"] == kind)
        group: list[float] = []
        for x in [*pts, None]:
            if group and (x is None or x - group[0] > 0.6 * E["atr"]):
                if len(group) > 1:
                    p["pools"].append({"kind": kind, "low": group[0], "high": group[-1], "n": len(group)})
                group = []
            if x is not None:
                group.append(x)
    for g in (g for g in p["pools"] if g["n"] > 2):
        p["facts"].append(f"{g['n']} {g['kind']}s line up at {say(g['low'])}-{say(g['high'])} (other traders see that too).")
    f["fit"] = p
    paper.join(7)
    f.setdefault("news", {"known": False, "events": []})
    return p


def as_text(f: dict) -> str:
    p = f.get("fit")
    if not p:
        return ""
    out = [f"\n== How {f['symbol']} ({p['kind']}) is behaving ==", *p["facts"]]
    if p["ways"]:
        luck = next(iter(p["ways"].values()))["luck"]
        out.append(f"What came of it on {f['names'][2]} (stop 1.5 average candles, target 1.5x that, spread paid; average result in risks, random "
                   f"entries {luck:+.2f}), the {p['days'] * 0.7:.0f} days before -> the latest {p['days'] * 0.3:.0f}:")
        out += [f"- {w}: {x['old'][2]:+.2f} over {x['old'][0]} -> {x['new'][2]:+.2f} over {x['new'][0]}" for w, x in p["ways"].items()]
        out.append("Under 100 cases that is mostly luck: evidence to weigh, not a rule to follow.")
    mine = record(f)
    if mine:
        out.append(mine)
    return "\n".join(out)


# ── was Angelic right? ──────────────────────────────────────────────────────────────────────────────────────
def _file():
    from ..config import DATA
    return DATA / "analyses.json"


def _load() -> list[dict]:
    try:
        got = json.loads(_file().read_text(encoding="utf-8"))
        return got if isinstance(got, list) else []
    except (OSError, ValueError):
        return []


def _save(rows: list[dict]) -> None:
    tmp = _file().with_suffix(".tmp")
    tmp.write_text(json.dumps(rows[-2000:], indent=1), encoding="utf-8")
    tmp.replace(_file())


def remember(f: dict, view: dict, by: str, feed: str = "MT5") -> None:
    rows = _load()
    rows.append({"feed": feed, "at": int(time.time()), "t": f["server_time"], "symbol": f["symbol"], "tf": f["names"][2], "price": f["price"],
                 "digits": f["digits"], "atr": f["tf"][f["names"][2]]["atr"], "by": by, "spread": f["spread"],
                 "plans": [{k: q.get(k) for k in ("side", "when", "entry", "stop", "target")} for q in view.get("plans") or []],
                 "kind": (f.get("fit") or {}).get("kind"), "regime": f.get("regime"), "fresh": (f.get("health") or {}).get("fresh"),
                 "base": round(f["odds"]["fair"] * 100) if f.get("odds") else None,
                 **{k: view.get(k) for k in ("decision", "bias", "prob_up", "chance", "approach", "order", "entry", "stop", "targets", "confidence",
                                             "strategies")}})
    _save(rows)


TF_SECONDS = market_facts.SECONDS


def outcome(row: dict, h, l, c, seconds: float, o=None, t=None) -> dict:
    """What happened after an analysis, from the candles since. {"state": open|won|lost|missed|expired|right|flat, "r", "say"}
    Told the careful way: a market order is filled at the real price of that moment, an equal part leaves at each target and
    the stop stays where it was, a candle that touches both counts as the stop, a gap past the stop is a bigger loss, and an
    idea gets HOLD candles, no more."""
    p = lambda x: f"{x:.{row['digits']}f}"
    if not len(c):
        return {"state": "open", "say": "nothing has happened yet"}
    if row["decision"] == "wait":
        up, down = float(h.max()) - row["price"], row["price"] - float(l.min())
        far = 4 * row["atr"]
        if max(up, down) < far and seconds < AHEAD * TF_SECONDS.get(row["tf"], 3600):
            return {"state": "open", "say": "still too early to judge the wait"}
        if max(up, down) < far:
            return {"state": "right", "say": "price went nowhere much: nothing was missed"}
        return {"state": "flat", "say": f"price then moved {p(max(up, down))} {'up' if up > down else 'down'}: "
                                        f"{'its bias agreed' if row.get('bias') == ('up' if up > down else 'down') else 'it had not leaned that way'}"}
    side = 1 if row["decision"] == "buy" else -1
    cost = float(row.get("spread") or 0)
    opens, o = o is not None, c if o is None else o
    ask = lambda x: x + cost                     # candles show the bid: a buy enters at the ask, a sell leaves at the ask
    iH, iL, iO = (ask(x) if side > 0 else x for x in (h, l, o))
    H, L, O, C = (x if side > 0 else ask(x) for x in (h, l, o, c))
    e, s, goals = float(row["entry"]), float(row["stop"]), row["targets"]
    now = ask(row["price"]) if side > 0 else row["price"]
    inside = row.get("order") == "market"
    e = now if inside else e
    breaks = (e - now) * side > 0                # a stop order: price has to go on that way first (else a limit)
    risk, best, banked, first, over = abs(e - s), 0, 0.0, -1, False
    if (e - s) * side <= 0:
        return {"state": "missed", "say": "price was already past the stop when it was given"}
    part = 1 / len(goals)
    for i in range(len(c)):
        if t is not None and t[i] - row["t"] > HOLD * TF_SECONDS.get(row["tf"], 3600):
            over = True
            break
        if not inside:
            if not ((iH[i] >= e) if (side > 0) == breaks else (iL[i] <= e)):
                ahead = not breaks and (goals[0] - row["price"]) * side > 0       # (a target price was already past says nothing)
                if ahead and ((H[i] >= goals[0]) if side > 0 else (L[i] <= goals[0])):
                    return {"state": "missed", "say": "price reached the target without ever giving the entry"}
                continue
            inside, first = True, i
            if breaks and opens:                 # it opened beyond the order: filled there, worse
                e = max(e, float(iO[i])) if side > 0 else min(e, float(iO[i]))
                risk = abs(e - s)
        if (L[i] <= s) if side > 0 else (H[i] >= s):
            out = float(O[i]) if opens and i > max(first, 0) and (O[i] - s) * side < 0 else s
            r = banked + (len(goals) - best) * part * (out - e) * side / risk
            if best:
                return {"state": "won" if r > 0 else "lost", "r": r, "say": f"target {best} was hit, then it came back to the stop ({r:+.1f}R in all)"}
            return {"state": "lost", "r": r, "say": f"the stop {p(s)} was hit: wrong"}
        if i == first and not breaks:            # a limit: whether the target came before or after the fill can't be seen
            continue
        while best < len(goals) and ((H[i] >= goals[best]) if side > 0 else (L[i] <= goals[best])):
            banked += part * abs(goals[best] - e) / risk
            best += 1
        if best == len(goals):
            return {"state": "won", "r": banked, "say": f"every target was hit, up to {p(goals[-1])}: right"}
    if not inside:
        return {"state": "expired", "say": f"the entry {p(e)} was never reached in time"} if over else {
            "state": "open", "say": f"the entry {p(e)} hasn't been reached yet"}
    last = float(C[i - 1 if over else -1])
    run = banked + (len(goals) - best) * part * (last - e) * side / risk
    if over:
        return {"state": "won" if run > 0 else "lost", "r": run, "say": f"its time was up at {run:+.1f}R"}
    return {"state": "open", "say": f"{'target ' + str(best) + ' hit, ' if best else ''}still running, {run:+.1f}R now"}


def direction(row: dict, t, c, base: float) -> dict:
    """Was price higher AHEAD candles later? {} while that time isn't over."""
    due = row["t"] + AHEAD * TF_SECONDS.get(row["tf"], 3600)
    if not len(t) or t[-1] < due:
        return {}
    then = float(c[max(0, int(np.searchsorted(t, due)) - 1)])
    got = {"up": 1.0 if then > base else 0.0 if then < base else 0.5, "then": then}
    if row.get("prob_up") is not None:
        got["brier"] = round((row["prob_up"] / 100 - got["up"]) ** 2, 4)
    return got


def _since(mt5, sym: str, since: int):
    """Candles after that moment, the finest that reach back to it."""
    if not hasattr(mt5, "copy_rates_range"):     # read off a chart: only what was read
        got = [r for r in (mt5.copy_rates_from_pos(sym, tf, 0, 400) for tf in ("M1", "M5", "M15", "M30", "H1")) if r is not None and len(r)]
        return next((r[r["time"] > since] for r in got if r["time"][0] <= since), None)
    mt5.symbol_select(sym, True)
    for tf in ("TIMEFRAME_M1", "TIMEFRAME_M15", "TIMEFRAME_H1"):
        r = mt5.copy_rates_range(sym, getattr(mt5, tf), since, int(time.time()) + 86400)
        if r is not None and len(r) and r["time"][0] - since < 5 * 86400:
            return r[r["time"] > since]
    return None


def _clock(rows: list[dict]) -> int | None:
    """How far MT5's clock was ahead of world time at the last analyses made on live prices."""
    got = [round((r["t"] - r["at"]) / 1800) * 1800 for r in rows if r.get("feed") != "TradingView" and r.get("fresh") is not False][-20:]
    return max(got) if got else None


def _judged(row: dict) -> bool:
    was = row.get("result") or {}
    return was.get("v") == 2 and was.get("state") not in (None, "open") and was.get("up") is not None and \
        not any(q["state"] == "open" for q in was.get("plans") or [])


def settle(mt5, symbol: str = "", most: int = 40) -> int:
    """Look at what price did after every analysis that isn't fully judged yet. How many were looked at."""
    rows, n = _load(), 0
    ahead = market_facts.clock_ahead(mt5, None, _clock(rows)) if hasattr(mt5, "copy_rates_range") else 0
    for row in rows:
        if _judged(row) or (symbol and row["symbol"] != symbol) or n >= most:
            continue
        tv = row.get("feed") == "TradingView"
        if tv and ahead is None:
            continue                                                 # can't line the two clocks up now
        since = row["t"] + (ahead if tv else 0)                      # TradingView's chart is on world time
        try:
            r = _since(mt5, row["symbol"], since)
        except Exception as e:
            log.info("couldn't look back at %s: %s", row["symbol"], e)
            continue
        if r is None or not len(r):
            continue
        n += 1
        o, h, l, c = (r[k].astype(float) for k in ("open", "high", "low", "close"))
        t, seen = r["time"].astype(np.int64), {**row, "t": since}
        if tv and hasattr(mt5, "copy_rates_range"):                  # another feed: the same idea at this feed's prices
            off = o[0] - row["price"]
            if abs(off) > 3 * row["atr"]:
                continue
            move = lambda x, off=off: None if x is None else x + off
            seen.update(price=row["price"] + off, entry=move(row.get("entry")), stop=move(row.get("stop")),
                        targets=[x + off for x in row.get("targets") or []],
                        plans=[{**q, **{k: q[k] + off for k in ("entry", "stop", "target")}} for q in row.get("plans") or []])
        long = float(t[-1] - since)
        got = {"v": 2, **outcome(seen, h, l, c, long, o, t), **direction(seen, t, c, seen["price"])}
        got["plans"] = [{"side": q["side"], **outcome({**seen, "decision": q["side"], "order": "plan", "entry": q["entry"], "stop": q["stop"],
                                                       "targets": [q["target"]]}, h, l, c, long, o, t)}       # had it waited for its own plans
                        for q in seen.get("plans") or []]
        row["result"] = got
    if n:
        _save(rows)
    return n


def score(mt5, symbol: str = "") -> str:
    """Every analysis Angelic made against what price did afterwards."""
    out = []
    settle(mt5, most=400)
    rows = [r for r in _load() if not symbol or r["symbol"] == symbol]
    if not rows:
        return "I haven't kept any analyses" + (f" of {symbol}" if symbol else "") + " yet."
    for r in rows[-25:]:
        d, res = r["digits"], r.get("result") or {}
        what = "WAIT" if r["decision"] == "wait" else (f"{r['decision'].upper()} {r['entry']:.{d}f}, stop {r['stop']:.{d}f}, "
                                                       f"targets {', '.join(f'{t:.{d}f}' for t in r['targets'])}")
        lean = f", {r['prob_up']:.0f}% for higher" if r.get("prob_up") is not None else f", leaning {r['bias']}" if r.get("bias") else ""
        after = "" if res.get("up") is None else f"; {AHEAD} candles later price was {'higher' if res['up'] == 1 else 'lower' if res['up'] == 0 else 'the same'}"
        out.append(f"- {time.strftime('%d %b %H:%M', time.localtime(r['at']))} {r['symbol']} {r['tf']}{' (TradingView)' if r.get('feed') == 'TradingView' else ''} "
                   f"({r.get('approach') or 'no approach noted'}): {what}{lean} -> {res.get('say', 'not checked')}{after}")
        out += [f"    its plan to {q['side']}, taken when price reached the entry: {q['say']}" for q in res.get("plans") or []]
    done = [r["result"] for r in rows if (r.get("result") or {}).get("state") in ("won", "lost")]
    ideas = [q for r in rows for q in (r.get("result") or {}).get("plans") or [] if q["state"] in ("won", "lost")]
    head = f"{len(rows)} analyses kept" + (f" of {symbol}" if symbol else "") + "; "
    if done:
        won = sum(x["state"] == "won" for x in done)
        head += (f"{len(done)} trades finished: {won} right, {len(done) - won} wrong, {sum(x['r'] for x in done):+.1f}R in total."
                 + (" Too few to mean anything yet." if len(done) < market_learn.ENOUGH else ""))
    else:
        head += "none of the trade ideas has finished yet."
    if ideas:
        head += f" Plans it was waiting for that triggered and finished: {sum(q['state'] == 'won' for q in ideas)} right, " \
                f"{sum(q['state'] == 'lost' for q in ideas)} wrong."
    learnt = market_learn.report(rows)
    return head + ("\n" + learnt if learnt else "") + "\n" + "\n".join(out)


def record(f: dict) -> str:
    """Angelic's own last view of this market and what price did since, so it can see what has changed."""
    kept = _load()
    learnt = market_learn.evidence(kept, f["symbol"], (f.get("fit") or {}).get("kind") or "", f.get("regime") or "")
    rows = [r for r in kept if r["symbol"] == f["symbol"]]
    if not rows:
        return learnt
    r, p = rows[-1], lambda x: f"{x:.{f['digits']}f}"
    ago = (time.time() - r["at"]) / 3600
    what = "wait" if r["decision"] == "wait" else f"{r['decision']} at {p(r['entry'])} (stop {p(r['stop'])})"
    out = (f"Your own last view, {ago:.1f} hours ago on {r['tf']}: {what}, leaning {r.get('bias')}, price {p(r['price'])} then and "
           f"{p(f['price'])} now. Look afresh: don't defend it.")
    then = (r.get("result") or {}).get("up")
    if then is not None and r.get("bias") in ("up", "down"):
        out += f" That lean was {'right' if (then == 1) == (r['bias'] == 'up') else 'wrong'}."
    done = [x for x in rows if (x.get("result") or {}).get("state") in ("won", "lost")][-6:]
    if done:
        out += " How your last ideas here ended (a few cases teach little): " + "; ".join(
            f"{x['decision']} ({x.get('approach') or '?'}) {'right' if x['result']['state'] == 'won' else 'wrong'}" for x in done) + "."
    return "\n".join(x for x in (out, learnt) if x)
