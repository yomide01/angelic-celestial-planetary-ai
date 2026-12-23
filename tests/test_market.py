"""Junior's market analysis, checked against numbers worked out by hand: stale and damaged prices, gaps, weekends, risk
arithmetic, how ideas and odds are judged afterwards, and that nothing looks ahead. Invented prices only: MetaTrader is never
opened, no model is called, no network is used.
Run:  .venv\\Scripts\\python tests\\test_market.py"""
from __future__ import annotations

import calendar
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_market_test_")

import numpy as np  # noqa: E402

from jarvis.tools import analyst, market_facts, market_fit, market_lab, market_learn, market_risk, playbook  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok  " if ok else "  FAIL ") + name + (f"   ({str(detail)[:300]})" if detail != "" and not ok else ""))
    if not ok:
        FAILS.append(name)


BAR = [("time", "<i8"), ("open", "<f8"), ("high", "<f8"), ("low", "<f8"), ("close", "<f8"), ("tick_volume", "<i8")]
SEC = market_facts.SECONDS
at = lambda *a: calendar.timegm((*a, 0, 0, 0)[:6])  # noqa: E731


def walk(n, seed, step=1800, start=at(2026, 1, 5), price=100.0, weekends=False, drift=0.0):
    rng = np.random.default_rng(seed)
    t = start + np.arange(n * 2) * step
    t = (t if weekends else t[(t // 86400 + 3) % 7 < 5])[:n]
    c = price * np.exp(np.cumsum(rng.standard_normal(n) * 0.001 + drift))
    r = np.zeros(n, BAR)
    r["time"], r["close"], r["open"] = t, c, np.concatenate([[price], c[:-1]])
    wick = price * 0.0006 * rng.random((2, n))
    r["high"], r["low"] = np.maximum(r["open"], c) + wick[0], np.minimum(r["open"], c) - wick[1]
    return r


class Stub:
    """MetaTrader's read-only side, standing still at one moment. Its clock is 2 hours ahead of world time."""

    def __init__(self, **data):
        self.data = data
        for n in SEC:
            setattr(self, "TIMEFRAME_" + n, n)

    def symbol_info(self, s):
        return NS(digits=3, path="") if s in self.data else None

    def symbol_select(self, s, on):
        return True

    def symbol_info_tick(self, s):
        r = self.data.get(s)
        return None if r is None else NS(bid=float(r["close"][-1]), ask=float(r["close"][-1]) + 0.01, time=int(r["time"][-1]) + 1799)

    def copy_rates_from_pos(self, s, tf, start, count):
        r = self.data.get(s)
        if r is None or SEC[tf] < 1800:
            return None
        key = r["time"] // SEC[tf]
        i = np.flatnonzero(np.concatenate([[True], key[1:] != key[:-1]]))
        out = np.zeros(len(i), BAR)
        out["time"], out["open"] = key[i] * SEC[tf], r["open"][i]
        out["high"], out["low"] = np.maximum.reduceat(r["high"], i), np.minimum.reduceat(r["low"], i)
        out["close"] = r["close"][np.concatenate([i[1:] - 1, [len(r) - 1]])]
        return out[-count:]

    def copy_rates_range(self, s, tf, a, b):
        r = self.data[s]
        return r[(r["time"] >= a) & (r["time"] <= b)]


market_facts._fetch = lambda: []
gold, coin = walk(9000, 1), walk(16000, 2, weekends=True, price=50000.0)
coin = coin[coin["time"] <= gold["time"][-1]]
NOW = int(gold["time"][-1]) + 1800 - 7200


def facts(mt5, sym="XAUUSD", now=NOW, tf="H1"):
    f = analyst.gather(mt5, sym, analyst.LADDER[tf])
    f["now"] = now
    market_fit.profile(mt5, f)
    return f


print("are the prices any good?")
live = facts(Stub(XAUUSD=gold, BTCUSD=coin))
check("live prices are called fresh, and the clock is 2 hours ahead", live["health"]["fresh"] and live["health"]["ahead"] == 7200, live["health"])
old = facts(Stub(XAUUSD=gold[:-6], BTCUSD=coin))
check("a price 3 hours old is not", not old["health"]["fresh"] and "3.0 hours" in old["health"]["why"], old["health"])
check("the model is told", "NOT LIVE" in analyst.as_text(old))
alone = facts(Stub(XAUUSD=gold[:-6]))
check("also when nothing else trades to compare with", not alone["health"]["fresh"], alone["health"])
sat = facts(Stub(XAUUSD=gold[:np.searchsorted(gold["time"], at(2026, 8, 1))], BTCUSD=coin[:np.searchsorted(coin["time"], at(2026, 8, 1, 12))]),
            now=at(2026, 8, 1, 10))
check("a Saturday is a closed market", not sat["health"]["fresh"] and any("weekend" in x for x in sat["session"]), (sat["health"], sat["session"]))
hole = np.delete(gold, np.arange(len(gold) - 60, len(gold) - 40))
got = facts(Stub(XAUUSD=hole, BTCUSD=coin))["health"]["notes"]
check("10 missing hours are counted, a weekend is not", any(x.startswith("10 of the last 200 H1") for x in got) and not live["health"]["notes"],
      (got, live["health"]["notes"]))
flat = gold.copy()
for k in ("open", "high", "low", "close"):
    flat[k][-30:] = gold["close"][-31]
check("a frozen feed is seen", "frozen" in facts(Stub(XAUUSD=flat, BTCUSD=coin))["health"]["why"])
early = gold[~(((gold["time"] // 86400 + 3) % 7 == 4) & (gold["time"] % 86400 >= 79200))]
check("a week that ends early on Friday isn't a hole", market_facts.missing(early[-1000:], "M30") == 0, market_facts.missing(early[-1000:], "M30"))
jump = gold.copy()
for k in ("open", "high", "low", "close"):
    jump[k][-10:] += 3.0
check("a price gap is named", any("jumped" in x for x in facts(Stub(XAUUSD=jump, BTCUSD=coin))["health"]["notes"]))
r = walk(100, 3)
r["low"][50], r["high"][60] = 0, 1
mended, said = market_facts.clean(np.concatenate([r, r[-3:]]))
check("impossible and doubled candles are taken out and told", len(mended) == 98 and len(said) == 2, (len(mended), said))
r["low"][:20] = -1
try:
    market_facts.clean(r)
    check("too much damage: no analysis at all", False)
except RuntimeError as e:
    check("too much damage: no analysis at all", "can't be trusted" in str(e), e)

print("nothing looks ahead")
long = gold[:4000]
seen = [market_facts.odds(long[:3000]), market_facts.odds(np.concatenate([long[:3000], long[3000:]])[:3000])]
twisted = long.copy()
for k in ("open", "high", "low", "close"):
    twisted[k][3000:] *= 3
check("odds are the same whatever comes later", seen[0] == market_facts.odds(twisted[:3000]) == seen[1])
a, b = market_lab.signals(long), market_lab.signals(twisted)
check("signals too", all((a[w][:2999] == b[w][:2999]).all() for w in a))
f1 = facts(Stub(XAUUSD=gold[:8000], BTCUSD=coin), now=int(gold["time"][7999]) + 1800 - 7200)
check("odds on a random walk stay near a coin flip", 0.4 < f1["odds"]["fair"] < 0.6, f1["odds"])

print("the test bench")
R, end = market_lab.results(long, 0.0, "fixed")[1]
i = 1500
o, h, l, c = (long[k] for k in ("open", "high", "low", "close"))
risk = 1.5 * market_facts.atrs(long)[i]
want = None
for j in range(i + 1, i + 49):
    if l[j] <= o[i + 1] - risk:
        want = (min(o[i + 1] - risk, o[j] if j > i + 1 else 9e9) - o[i + 1]) / risk
        break
    if h[j] >= o[i + 1] + 1.5 * risk:
        want = 1.5
        break
want = (c[i + 48] - o[i + 1]) / risk if want is None else want
check("one trade worked out by hand gives the same", abs(R[i] - want) < 1e-9, (R[i], want))
wins = [w for s in range(3) for w, x in market_lab.examine(walk(5000, 40 + s), 0.01)["ways"].items() if x["edge"]]
check("no way has an edge on random prices", len(wins) == 0, wins)
rise = market_lab.examine(walk(5000, 50, drift=0.0004), 0.0)["ways"]["trend following"]
check("following a strong invented trend does pay (the bench can see one)", rise["mean"] > rise["give"] > 0, rise)

print("risk arithmetic")
rr, need = market_risk.after_cost(100, 98, 103, 0.5)
check("2.5 won for 2.5 risked after a 0.5 spread: 1.0, needs 50%", abs(rr - 1) < 1e-9 and abs(need - 0.5) < 1e-9, (rr, need))
s = market_risk.size(1000, 1, 3600, 3590, 100, 0.01, 0.01, "USD")
check("1% of 1000 is 10; a lot loses 1000: 0.01 lots", "= 10.00 USD" in s and "0.01 lots: 10.00 USD at risk (1.00%)" in s, s)
s = market_risk.size(100, 1, 3600, 3590, 100, 0.01, 0.01, "USD")
check("too small an amount: leave it out", "too big for the amount" in s and "10.00% of the amount" in s, s)
check("never more than the cap", "2% is the most" in market_risk.size(1000, 10, 100, 99, 1, 0.01, 0.01))
check("rounds down, never up", "0.29 lots" in market_risk.size(1000, 1, 100, 99.66, 100, 0.01, 0.01))
check("nonsense is refused", all("need" in market_risk.size(1000, 1, *x, 100, 0.01, 0.01) for x in ((100, 100), (float("nan"), 99), (0, 1))))
two = [{"symbol": "EURUSD", "side": "buy", "percent": 1}, {"symbol": "GBPUSD", "side": "buy", "percent": 1}]
check("the same bet twice counts double, opposites cancel", "about 2.0%" in market_risk.exposure(two, {("EURUSD", "GBPUSD"): 1.0}) and
      "about 0.0%" in market_risk.exposure([two[0], {**two[1], "side": "sell"}], {("GBPUSD", "EURUSD"): 1.0}))
check("an unmeasured link is counted the careful way", "about 2.0%" in market_risk.exposure([two[0], {**two[1], "side": "sell"}], {}))
check("the day's limit", "stop here" in market_risk.day_limit(3, 0) and "1.0% is left" in market_risk.day_limit(1, 1))

print("judging ideas")
row = {"digits": 1, "atr": 1.0, "tf": "H1", "t": 0, "price": 100.0, "spread": 0.0, "decision": "buy", "order": "market", "entry": 100.0,
       "stop": 98.0, "targets": [102.0, 104.0], "bias": "up"}


def judge(h, l, c, o=None, t=None, **k):
    f = lambda x: np.array(x, float)  # noqa: E731
    return market_fit.outcome({**row, **k}, f(h), f(l), f(c), 36000, None if o is None else f(o), None if t is None else np.array(t))


x = judge([102.5, 101], [99.5, 97], [102, 97])
check("half out at the first target, half at the stop = 0R", abs(x["r"]) < 1e-9 and x["state"] == "lost", x)
check("both targets: (1 + 2) / 2 = 1.5R", abs(judge([102, 104], [100, 101], [102, 104])["r"] - 1.5) < 1e-9)
x = judge([101, 97], [99, 95], [100, 96], o=[100, 96])
check("a gap past the stop costs more than 1R", abs(x["r"] + 2) < 1e-9, x)
x = judge([104.5], [99], [104], order="limit", entry=99.5)
check("a target in the candle that filled a limit isn't counted", x["state"] == "open", x)
x = judge([100.5, 101], [99.5, 99], [100, 100.6], t=[3600, 3600 * 60], targets=[105.0])
check("an idea doesn't run for ever", "time was up" in x["say"], x)
x = judge([100.5, 100.6], [99.5, 99.6], [100, 100], t=[3600, 3600 * 60], order="limit", entry=99.0)
check("an entry never reached runs out", x["state"] == "expired", x)
x = judge([102.0], [100], [101], spread=0.5)
check("a buy pays the spread: filled at 100.5", x["state"] == "open" and "+0.4R" in x["say"], x)

print("judging odds, and what is learnt")
d = market_fit.direction({**row, "prob_up": 70}, np.array([3600, 3600 * 12, 3600 * 13]), np.array([101.0, 102, 90]), 100.0)
check("70% for higher and it was: Brier 0.09", d["up"] == 1 and abs(d["brier"] - 0.09) < 1e-9, d)
check("not judged before its time", market_fit.direction(row, np.array([3600]), np.array([101.0]), 100.0) == {})
rows = [{"at": k * 90000, "symbol": "XAUUSD", "tf": "H1", "kind": "metal", "regime": "trending wild", "prob_up": 60, "strategies":
         [{"name": "Pullback in a trend", "verdict": "used"}], "result": {"up": float(k % 2), "state": "lost" if k % 4 else "won", "r": -1.0 if k % 4 else 0.5}} for k in range(60)]
check("views close together count once", len(market_learn.apart([{**rows[0], "at": k * 600} for k in range(50)])) == 1)
e = market_learn.evidence(rows, "XAUUSD", "metal", "trending")
check("a clear loser becomes a lesson", "Lesson (60 ideas): metal markets did not work" in e, e)
check("odds that were no use are called that", "no better than a coin flip" in e, e)
e = market_learn.evidence(rows[:8], "XAUUSD", "metal", "trending")
check("eight cases teach nothing", "Lesson" not in e and "too few" in e and "small sample" in e, e)
path = market_fit._file()
path.write_text(json.dumps([{**row, "feed": "MT5", "symbol": "XAUUSD", "at": NOW - 86400 * 2, "t": int(gold["time"][-1]) - 86400 * 2, "digits": 3,
                             "price": 100.0, "prob_up": 60, "plans": []}]), encoding="utf-8")
n = market_fit.settle(Stub(XAUUSD=gold, BTCUSD=coin))
kept = json.loads(path.read_text(encoding="utf-8"))[0]
check("settle looks back and writes the result down", n == 1 and "brier" in kept["result"] and kept["result"]["v"] == 2, kept)
check("the scorecard tells it", "Brier" in market_fit.score(Stub(XAUUSD=gold, BTCUSD=coin)))

print("checking an answer")
f = live
E = f["tf"]["H1"]
v = lambda **k: analyst.tidy({"decision": "wait", "prob_up": 50, "why_not": "x", "invalid_if": "x", "wait_for": "x", **k})  # noqa: E731
p = f["price"]
trade = dict(decision="buy", entry=p, stop=round(p - 2 * E["atr"], 3), targets=[round(p + 5 * E["atr"], 3)], prob_up=60, chance=45)
check("odds without evidence are capped at 80", v(prob_up=97)["prob_up"] == 80 and v(prob_up=0.62)["prob_up"] == 62 and v(prob_up="55%")["prob_up"] == 55)
check("the lean follows the odds", v(prob_up=60, bias="sideways")["bias"] == "up")
check("a buy with odds for lower is questioned", any("disagree" in w for w in analyst.check(v(**{**trade, "prob_up": 40}), f)))
check("its own odds must pay for it", any("loses money" in w for w in analyst.check(v(**{**trade, "chance": 20}), f)))
w = analyst.check(v(**trade), old)
check("no trade on old prices", analyst.usable(v(**trade), w)["decision"] == "wait" and any("no trade can be taken" in x for x in w), w)
check("\"1 candle\", 12:30 and 50% aren't prices", analyst.prices_in("after 1 candle at 12:30, 50% of 1 range, the 1.0712 low", 1.07) == [("1.0712", 1.0712)])
check("an invented price is caught", any("aren't in the data" in w for w in analyst.check(v(answer=f"The level is {p * 1.1237:.3f}."), f)))
near = [{"side": "buy", "entry": p + 0.2 * E["atr"], "stop": p - 2 * E["atr"], "target": p + 8 * E["atr"]},
        {"side": "sell", "entry": p - 0.2 * E["atr"], "stop": p + 2 * E["atr"], "target": p - 8 * E["atr"]}]
check("buy and sell plans inside one candle are noise", any("noise would trigger both" in w for w in analyst.check(v(plans=near), f, again=True)))


class Router:
    def __init__(self, *says):
        self.says, self.calls = list(says), 0

    def complete(self, build, **k):
        self.calls += 1
        build(NS(vision=False))
        say = self.says.pop(0) if len(self.says) > 1 else self.says[0]
        return NS(name="stand-in", model="m", vision=False), NS(choices=[NS(message=NS(content=json.dumps(say, default=float)))])


small = {**trade, "why_not": "", "invalid_if": ""}
rt = Router(small, {"decision": "wait", "prob_up": 50, "wait_for": "x", "why_not": "x", "invalid_if": "x"})
check("a trade with only small remarks isn't swapped for a wait, and costs one call",
      analyst.think(rt, f)[0]["decision"] == "buy" and rt.calls == 1, rt.calls)
view, _, wrong = analyst.think(Router(trade), f)
view = analyst.usable(view, wrong)
said = analyst.spoken(view, f)
check("the user hears odds, the break-even and that nothing was ordered", all(x in said for x in ("**Odds:** 60%", "break even", "I placed no order")), said)
gone = analyst.drop(analyst.usable(v(**trade, answer="I would buy here.", story="It rose."), []), "price moved", "price moved past my stop")
check("a dropped trade isn't still spoken about", "I would buy" not in analyst.spoken(gone, f) and "No trade from me now" in analyst.spoken(gone, f)
      and "It rose" in analyst.spoken(gone, f))
check("old prices are said first", analyst.spoken(analyst.usable(v(), []), old).startswith("**Not live:**"))

print("news and library")
cal = [{"t": NOW + 7200, "what": "FOMC Statement", "cur": "USD", "impact": "High"}, {"t": NOW + 7200, "what": "CPI y/y", "cur": "JPY", "impact": "High"},
       {"t": NOW + 9 * 86400, "what": "Later", "cur": "USD", "impact": "High"}]
(market_facts_file := market_fit._file().with_name("news_calendar.json")).unlink(missing_ok=True)
n = market_facts.news("XAUUSD", "metal", NOW, lambda: cal)
check("the dollar's news reaches gold, the yen's doesn't", [e["what"] for e in n["events"]] == ["FOMC Statement"], n)
f["news"] = n
check("a trade over big news carries a warning", any("FOMC" in x for x in market_risk.stand_aside(f)) and any("FOMC" in w for w in analyst.check(v(**trade), f)))
market_facts_file.unlink()


def down():
    raise OSError("no internet")


n = market_facts.news("XAUUSD", "metal", NOW, down)
check("no calendar is unknown, not quiet", not n["known"] and "UNKNOWN" in market_facts.news_text(n))
trend, side = ({"regime": x, "fit": {"kind": "metal", "place": 0.5, "facts": []}} for x in ("trending", "sideways"))
check("the library opens at pages for this condition", playbook.relevant(trend)[0] != playbook.relevant(side)[0] and
      "Range trading (fade the edges)" in playbook.relevant(side) and len(playbook.relevant(side)) == 4, (playbook.relevant(trend), playbook.relevant(side)))

print()
print("All checks passed." if not FAILS else f"{len(FAILS)} FAILED: " + ", ".join(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
