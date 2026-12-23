"""How is this market behaving NOW, and what has changed? And: was Junior right?

profile()   measures the market's own recent behaviour: how wild and how one-directional it is compared with before, what
            happened lately after breaks, dips and range edges, its busy hours, how much of a normal day is used. Facts
            only: no strategy is attached to a market here. What to do with them is the analyst's own thinking.
remember()  keeps every analysis; score() looks later at what price really did, and says which were right and wrong.
"""
from __future__ import annotations

import json
import logging
import time

import numpy as np

from .trading import ema

log = logging.getLogger("junior.market_fit")

BEHAVIOUR = {"breakout": "went beyond the last 24 candles' range, following it",
             "failed break": "poked beyond that range and closed back inside, going the other way",
             "pullback": "dipped to its 20 average in a trend, going with the trend",
             "range edge": "turned at the edge of a sideways range, going back in"}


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
def _entries(o, h, l, c, a, fast, slow, look: int = 24):
    """(bar, way, direction) signals. Each only uses candles that were already closed at that moment."""
    out = []
    for i in range(210, len(c) - 1):
        top, low = h[i - look:i].max(), l[i - look:i].min()
        tall = (top - low) / a[i]
        moved = abs(c[i] - c[i - look]) / max(1e-12, np.abs(np.diff(c[i - look:i + 1])).sum())       # 0 = back and forth, 1 = straight
        up = fast[i] > slow[i] and slow[i] > slow[i - 12]
        down = fast[i] < slow[i] and slow[i] < slow[i - 12]
        if up and l[i] <= fast[i] < c[i] and c[i] > o[i]:
            out.append((i, "pullback", 1))
        elif down and h[i] >= fast[i] > c[i] and c[i] < o[i]:
            out.append((i, "pullback", -1))
        if c[i] > top and c[i - 1] <= top:
            out.append((i, "breakout", 1))
        elif c[i] < low and c[i - 1] >= low:
            out.append((i, "breakout", -1))
        if h[i] > top and c[i] < top and c[i] < o[i]:
            out.append((i, "failed break", -1))
        elif l[i] < low and c[i] > low and c[i] > o[i]:
            out.append((i, "failed break", 1))
        if moved < 0.2 and tall > 3:
            if c[i] < low + 0.15 * (top - low) and l[i] >= low and c[i] > o[i]:
                out.append((i, "range edge", 1))
            elif c[i] > top - 0.15 * (top - low) and h[i] <= top and c[i] < o[i]:
                out.append((i, "range edge", -1))
    return out


def how_ways_did(rates, spread: float, reward: float = 1.5, hold: int = 48) -> dict[str, dict]:
    """Per way of trading: how many times, how often it won, and the average result in R (1 = the amount risked). The stop is
    1.5 average candles away, the target 1.5 times that; when a candle touches both, it counts as a loss."""
    o, h, l, c = (rates[k].astype(float) for k in ("open", "high", "low", "close"))
    tr = np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])))
    a = ema(np.concatenate([[h[0] - l[0]], tr]), 27)
    fast, slow = ema(c, 20), ema(c, 50)
    got: dict[str, list] = {w: [] for w in BEHAVIOUR}
    free = dict.fromkeys(BEHAVIOUR, 0)
    for i, way, side in _entries(o, h, l, c, a, fast, slow):
        if i < free[way]:                        # one at a time, as a person would
            continue
        risk = 1.5 * a[i]
        e = o[i + 1]
        stop, goal = e - side * risk, e + side * risk * reward
        end, r = min(len(c) - 1, i + hold), None
        for j in range(i + 1, end + 1):
            if (l[j] <= stop) if side > 0 else (h[j] >= stop):
                r = -1.0
                break
            if (h[j] >= goal) if side > 0 else (l[j] <= goal):
                r = reward
                break
        else:
            j = end
            r = (c[end] - e) * side / risk
        free[way] = j
        got[way].append((i, r - spread / risk))
    out = {}
    for w, rs in got.items():
        old, new = ([x for i, x in rs if (i >= len(c) * 0.7) == late] for late in (False, True))
        if len(old) >= 10 and len(new) >= 6:
            out[w] = {"old": (len(old), float(np.mean(np.array(old) > 1)), float(np.mean(old))),
                      "new": (len(new), float(np.mean(np.array(new) > 1)), float(np.mean(new)))}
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
            past = [(n, v) for n, v in before if 0 <= (s["price"] - v) * side < 0.6 * E["atr"]]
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
    say = lambda x: f"{x:.{f['digits']}f}"
    E = f["tf"][tf]
    r = mt5.copy_rates_from_pos(sym, getattr(mt5, "TIMEFRAME_" + tf), 0, 4000)
    if r is not None and len(r) > 600:
        r = r[:-1]                                # closed candles only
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
    for g in p["pools"]:
        p["facts"].append(f"{g['n']} {g['kind']}s line up at {say(g['low'])}-{say(g['high'])} (other traders see that too).")
    f["fit"] = p
    return p


def as_text(f: dict) -> str:
    p = f.get("fit")
    if not p:
        return ""
    out = [f"\n== How {f['symbol']} ({p['kind']}) is behaving ==", *p["facts"]]
    if p["ways"]:
        out.append(f"What followed on {f['names'][2]} when price... (share that then ran 1.5x further than it went against; chance alone "
                   f"gives a little under 40%) in the {p['days'] * 0.7:.0f} days before -> in the latest {p['days'] * 0.3:.0f} days:")
        out += [f"- {BEHAVIOUR[w]}: {x['old'][1] * 100:.0f}% of {x['old'][0]} -> {x['new'][1] * 100:.0f}% of {x['new'][0]}"
                for w, x in p["ways"].items()]
        out.append("Behaviour shifts and small counts are mostly luck: evidence to weigh, not a rule to follow.")
    mine = record(f)
    if mine:
        out.append(mine)
    return "\n".join(out)


# ── was Junior right? ──────────────────────────────────────────────────────────────────────────────────────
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
    tmp.write_text(json.dumps(rows[-400:], indent=1), encoding="utf-8")
    tmp.replace(_file())


def remember(f: dict, view: dict, by: str, feed: str = "MT5") -> None:
    rows = _load()
    rows.append({"feed": feed, "at": int(time.time()), "t": f["server_time"], "symbol": f["symbol"], "tf": f["names"][2], "price": f["price"],
                 "digits": f["digits"], "atr": f["tf"][f["names"][2]]["atr"], "by": by, "spread": f["spread"],
                 "plans": [{k: q[k] for k in ("side", "entry", "stop", "target")} for q in view.get("plans") or []], "kind": (f.get("fit") or {}).get("kind"),
                 **{k: view.get(k) for k in ("decision", "bias", "approach", "order", "entry", "stop", "targets", "confidence", "strategies")}})
    _save(rows)


TF_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400, "W1": 604800}


def outcome(row: dict, h, l, c, seconds: float) -> dict:
    """What happened after an analysis, from the candles since. {"state": open|won|lost|missed|right|wrong|flat, "say"}"""
    p = lambda x: f"{x:.{row['digits']}f}"
    if not len(c):
        return {"state": "open", "say": "nothing has happened yet"}
    if row["decision"] == "wait":
        up, down = float(h.max()) - row["price"], row["price"] - float(l.min())
        far = 4 * row["atr"]
        if max(up, down) < far and seconds < 12 * TF_SECONDS.get(row["tf"], 3600):       # 12 candles of its own timeframe
            return {"state": "open", "say": "still too early to judge the wait"}
        if max(up, down) < far:
            return {"state": "right", "say": "price went nowhere much: nothing was missed"}
        return {"state": "flat", "say": f"price then moved {p(max(up, down))} {'up' if up > down else 'down'}: "
                                        f"{'its bias agreed' if row.get('bias') == ('up' if up > down else 'down') else 'it had not leaned that way'}"}
    side = 1 if row["decision"] == "buy" else -1
    if side < 0:                                 # candles show the bid; a sell is closed at the ask
        h, l, c = (x + float(row.get("spread") or 0) for x in (h, l, c))
    e, s, goals = row["entry"], row["stop"], row["targets"]
    risk, inside, best = abs(e - s), row.get("order") == "market", 0
    for i in range(len(c)):
        if not inside:
            if not l[i] <= e <= h[i]:
                ahead = (goals[0] - row["price"]) * side > 0       # (a target price was already past says nothing)
                if ahead and ((h[i] >= goals[0]) if side > 0 else (l[i] <= goals[0])):
                    return {"state": "missed", "say": "price reached the target without ever giving the entry"}
                continue
            inside = True
        if (l[i] <= s) if side > 0 else (h[i] >= s):
            if best:
                return {"state": "won", "r": abs(goals[best - 1] - e) / risk, "say": f"target {best} was hit, then it came back to the stop"}
            return {"state": "lost", "r": -1.0, "say": f"the stop {p(s)} was hit: wrong"}
        while best < len(goals) and ((h[i] >= goals[best]) if side > 0 else (l[i] <= goals[best])):
            best += 1
        if best == len(goals):
            return {"state": "won", "r": abs(goals[-1] - e) / risk, "say": f"every target was hit, up to {p(goals[-1])}: right"}
    if not inside:
        return {"state": "open", "say": f"the entry {p(e)} hasn't been reached yet"}
    now = (float(c[-1]) - e) * side / risk
    return {"state": "open", "say": f"{'target ' + str(best) + ' hit, ' if best else ''}still running, {now:+.1f}R now"}


def score(mt5, symbol: str = "") -> str:
    """Every analysis Junior made against what price did afterwards."""
    rows, out = _load(), []
    tick = mt5.symbol_info_tick("BTCUSD")                          # trades day and night: shows how far MT5's clock is ahead
    ahead = round((tick.time - time.time()) / 1800) * 1800 if tick is not None and tick.time else 0
    for row in rows:
        was = row.get("result") or {}
        if was.get("state") in (None, "open") or any(q["state"] == "open" for q in was.get("plans") or []):
            since = row["t"] + (ahead if row.get("feed") == "TradingView" else 0)      # TradingView's chart is on world time
            mt5.symbol_select(row["symbol"], True)
            r = mt5.copy_rates_range(row["symbol"], mt5.TIMEFRAME_M1, since, int(time.time()) + 86400)
            if r is None or not len(r):
                r = mt5.copy_rates_range(row["symbol"], mt5.TIMEFRAME_M15, since, int(time.time()) + 86400)
            if r is not None:
                r = r[r["time"] > since]
                row["result"] = outcome(row, *(r[k].astype(float) for k in ("high", "low", "close")),
                                        seconds=float(r["time"][-1] - since) if len(r) else 0.0)
                row["result"]["plans"] = [                                  # what waiting for its own plans would have given
                    {"side": q["side"], **outcome({**row, "decision": q["side"], "order": "stop", "entry": q["entry"], "stop": q["stop"],
                                                   "targets": [q["target"]]},
                                                  *(r[k].astype(float) for k in ("high", "low", "close")), seconds=0.0)}
                    for q in row.get("plans") or []]
    _save(rows)
    rows = [r for r in rows if not symbol or r["symbol"] == symbol]
    if not rows:
        return "I haven't kept any analyses" + (f" of {symbol}" if symbol else "") + " yet."
    for r in rows[-25:]:
        d = r["digits"]
        what = "WAIT" if r["decision"] == "wait" else (f"{r['decision'].upper()} {r['entry']:.{d}f}, stop {r['stop']:.{d}f}, "
                                                       f"targets {', '.join(f'{t:.{d}f}' for t in r['targets'])}")
        out.append(f"- {time.strftime('%d %b %H:%M', time.localtime(r['at']))} {r['symbol']} {r['tf']}{' (TradingView)' if r.get('feed') == 'TradingView' else ''} "
                   f"({r.get('approach') or 'no approach noted'}): {what} -> {r.get('result', {}).get('say', 'not checked')}")
        out += [f"    its plan to {q['side']}, taken when price reached the entry: {q['say']}" for q in r.get("result", {}).get("plans") or []]
    done = [r["result"] for r in rows if r.get("result", {}).get("state") in ("won", "lost")]
    ideas = [q for r in rows for q in r.get("result", {}).get("plans") or [] if q["state"] in ("won", "lost")]
    head = f"{len(rows)} analyses kept" + (f" of {symbol}" if symbol else "") + "; "
    if done:
        won = sum(x["state"] == "won" for x in done)
        head += (f"{len(done)} trades finished: {won} right, {len(done) - won} wrong, {sum(x['r'] for x in done):+.1f}R in total."
                 + (" Too few to mean anything yet." if len(done) < 30 else ""))
    else:
        head += "none of the trade ideas has finished yet."
    if ideas:
        head += f" Plans it was waiting for that triggered and finished: {sum(q['state'] == 'won' for q in ideas)} right, " \
                f"{sum(q['state'] == 'lost' for q in ideas)} wrong."
    return head + "\n" + "\n".join(out)


def record(f: dict) -> str:
    """Junior's own last view of this market and what price did since, so it can see what has changed."""
    rows = [r for r in _load() if r["symbol"] == f["symbol"]]
    if not rows:
        return ""
    r, p = rows[-1], lambda x: f"{x:.{f['digits']}f}"
    ago = (time.time() - r["at"]) / 3600
    what = "wait" if r["decision"] == "wait" else f"{r['decision']} at {p(r['entry'])} (stop {p(r['stop'])})"
    out = (f"Your own last view, {ago:.1f} hours ago on {r['tf']}: {what}, leaning {r.get('bias')}, price {p(r['price'])} then and "
           f"{p(f['price'])} now. Look afresh: don't defend it.")
    done = [x for x in rows if x.get("result", {}).get("state") in ("won", "lost")][-6:]
    if done:
        out += " How your ideas here ended: " + "; ".join(
            f"{x['decision']} ({x.get('approach') or '?'}) {'right' if x['result']['state'] == 'won' else 'wrong'}" for x in done) + "."
    return out
