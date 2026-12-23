"""Do the well-known ways of trading have any edge on this market? An honest test on its own past, read-only.

Rules of the test, fixed beforehand: textbook settings, one version of each way (nothing is tuned), a signal only uses candles
that had closed, entry at the next open, spread and slippage paid, a candle that touches stop and target counts as the stop, a
gap past the stop is filled at the worse price. Each way is compared with random entries that have the same number of trades,
the same share of buys and the same exits, and with doing nothing (0). `follow` asks the question that matters to a learner:
does trading whatever worked best so far do any better afterwards?
"""
from __future__ import annotations

import numpy as np

from .market_facts import atrs
from .trading import ema

START = 210                                              # candles every average needs first
EXITS = {"fixed": (1.5, 1.5, 48), "ride": (3.0, 4.0, 200)}   # stop in average ranges, target in risks, candles allowed
WAYS = {"pullback": ("fixed", "dipped to its 20 average in a trend, going with the trend"),
        "breakout": ("fixed", "went beyond the last 24 candles' range, following it"),
        "failed break": ("fixed", "poked beyond that range and closed back inside, going the other way"),
        "range edge": ("fixed", "turned at the edge of a sideways range, going back in"),
        "trend following": ("ride", "closed beyond the last 55 candles, riding it with a wide stop"),
        "average cross": ("ride", "20 average crossed the 50, riding it with a wide stop"),
        "stretched": ("fixed", "closed over 2.5 average ranges from its 20 average, going back to it"),
        "squeeze": ("fixed", "left the smallest range of 60 candles, following it")}


def signals(r: np.ndarray) -> dict[str, np.ndarray]:
    """+1 buy, -1 sell, 0 nothing, per way and candle, known at that candle's close."""
    o, h, l, c = (r[k].astype(float) for k in ("open", "high", "low", "close"))
    n, a, w = len(c), atrs(r), np.lib.stride_tricks.sliding_window_view

    def before(x, k, best):                              # the extreme of the k candles BEFORE this one
        out = np.full(n, np.nan)
        out[k:] = best(w(x, k), axis=1)[:n - k]
        return out
    ago = lambda x, k=1: np.concatenate([np.full(k, np.nan), x[:-k]])
    top, low, top55, low55 = before(h, 24, np.max), before(l, 24, np.min), before(h, 55, np.max), before(l, 55, np.min)
    fast, slow = ema(c, 20), ema(c, 50)
    path = np.concatenate([[0.0], np.cumsum(np.abs(np.diff(c)))])
    moved = np.abs(c - ago(c, 24)) / np.maximum(path - ago(path, 24), 1e-12)
    up, down = (fast > slow) & (slow > ago(slow, 12)), (fast < slow) & (slow < ago(slow, 12))
    flat = (moved < 0.2) & ((top - low) / a > 3)
    far = (c - fast) / a
    tight = (top - low) / a
    was_tight = ago(tight) <= ago(before(tight, 60, np.min))
    with np.errstate(invalid="ignore"):
        pair = {"pullback": (up & (l <= fast) & (c > fast) & (c > o), down & (h >= fast) & (c < fast) & (c < o)),
                "breakout": ((c > top) & (ago(c) <= top), (c < low) & (ago(c) >= low)),
                "failed break": ((l < low) & (c > low) & (c > o), (h > top) & (c < top) & (c < o)),
                "range edge": (flat & (c < low + 0.15 * (top - low)) & (l >= low) & (c > o),
                               flat & (c > top - 0.15 * (top - low)) & (h <= top) & (c < o)),
                "trend following": ((c > top55) & (ago(c) <= top55), (c < low55) & (ago(c) >= low55)),
                "average cross": ((fast > slow) & (ago(fast) <= ago(slow)), (fast < slow) & (ago(fast) >= ago(slow))),
                "stretched": ((far < -2.5) & (ago(far) >= -2.5), (far > 2.5) & (ago(far) <= 2.5)),
                "squeeze": (was_tight & (c > top), was_tight & (c < low))}
    out = {}
    for way, (b, s) in pair.items():
        x = b.astype(int) - s.astype(int)
        x[:START] = 0
        x[-1] = 0
        out[way] = x
    return out


def results(r: np.ndarray, spread: float, exit_: str = "fixed", slip: float = 0.1) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    """For a buy (+1) and a sell (-1) entered after EVERY candle: (result in risks after costs, the candle it ended on).
    Entries whose time isn't over yet when the data ends have no result (nan)."""
    o, h, l, c = (r[k].astype(float) for k in ("open", "high", "low", "close"))
    stop, reward, hold = EXITS[exit_]
    n, a, w = len(c), atrs(r), np.lib.stride_tricks.sliding_window_view
    out = {}
    m = n - 1 - hold
    for side in (1, -1):
        R, end = np.full(n, np.nan), np.full(n, n)
        for lo in range(0, max(m, 0), 2000):                 # in pieces: memory is short on this laptop
            i = np.arange(lo, min(m, lo + 2000))
            e, risk = o[i + 1], stop * a[i]
            O, H, L = w(o[1:], hold)[i], w(h[1:], hold)[i], w(l[1:], hold)[i]
            s, g = (e - side * risk)[:, None], (e + side * risk * reward)[:, None]
            bad, good = ((L <= s), (H >= g)) if side > 0 else ((H >= s), (L <= g))
            fb, fg = (np.where(x.any(axis=1), x.argmax(axis=1), hold) for x in (bad, good))
            j = np.minimum(np.minimum(fb, fg), hold - 1)
            k = np.arange(len(i))
            at_stop = np.where(side > 0, np.minimum(s[:, 0], O[k, j]), np.maximum(s[:, 0], O[k, j]))       # a gap is filled worse
            at_stop = np.where(j == 0, s[:, 0], at_stop)
            leave = np.where((fb < hold) & (fb <= fg), at_stop, np.where(fg < hold, g[:, 0], c[i + 1 + j]))
            R[i] = (leave - e) * side / risk - spread * (1 + slip) / risk
            end[i] = i + 1 + j
        out[side] = R, end
    return out


def take(sig: np.ndarray, res: dict, lo: int = 0, hi: int | None = None) -> np.ndarray:
    """The results of following these signals one at a time, as a person would, between two candles."""
    out, free = [], lo
    for i in np.flatnonzero(sig):
        if i < free or i < lo or (hi is not None and i >= hi):
            continue
        R, end = res[int(sig[i])]
        if np.isnan(R[i]):
            continue
        out.append(R[i])
        free = end[i]
    return np.array(out)


def by_chance(sig: np.ndarray, res: dict, count: int, rng, draws: int = 400) -> np.ndarray:
    """Average results of random entries: same number of trades, same share of buys, same exits, same costs."""
    if not count or not sig.any():
        return np.array([])
    ok = np.flatnonzero(~np.isnan(res[1][0]))
    ok = ok[ok >= START]
    if not len(ok):
        return np.array([])
    buys = rng.random((draws, count)) < (sig > 0).sum() / np.count_nonzero(sig)
    at = rng.choice(ok, (draws, count))
    return np.where(buys, res[1][0][at], res[-1][0][at]).mean(axis=1)


def examine(r: np.ndarray, spread: float, folds: int = 5, seed: int = 7) -> dict:
    """Every way against chance, and the walk-forward of "do what worked best so far"."""
    rng = np.random.default_rng(seed)
    sig, res = signals(r), {x: results(r, spread, x) for x in EXITS}
    out = {"candles": len(r), "tried": len(WAYS), "ways": {}, "follow": None}
    for way, (exit_, _) in WAYS.items():
        got = take(sig[way], res[exit_])
        luck = by_chance(sig[way], res[exit_], len(got), rng)
        row = {"n": len(got), "mean": float(got.mean()) if len(got) else 0.0,
               "give": float(1.96 * got.std(ddof=1) / np.sqrt(len(got))) if len(got) > 1 else 0.0,
               "won": float((got > 0).mean()) if len(got) else 0.0, "random": float(luck.mean()) if len(luck) else 0.0,
               "beats": float((luck < got.mean()).mean()) if len(luck) else 0.0}
        # several ways are tried at once, so a lucky one is expected: the bar is 1 in 20 for ALL of them together
        row["edge"] = bool(len(got) >= 100 and row["mean"] > row["give"] and row["beats"] > 1 - 0.05 / len(WAYS))
        out["ways"][way] = row
    cut = np.linspace(START, len(r), folds + 2).astype(int)
    follow, luck, picks = [], [], []
    for a, b in zip(cut[1:-1], cut[2:], strict=True):
        def past(way, a=a):                              # only trades that had ENDED before this part begins
            exit_ = WAYS[way][0]
            hold = EXITS[exit_][2]
            return take(sig[way], res[exit_], START, a - hold - 1)
        scored = {w: p.mean() for w in WAYS if len(p := past(w)) >= 20}
        if not scored:
            continue
        best = max(scored, key=scored.get)
        picks.append(best)
        got = take(sig[best], res[WAYS[best][0]], a, b)
        follow += list(got)
        if len(got):
            luck.append((by_chance(np.where((np.arange(len(r)) >= a) & (np.arange(len(r)) < b), sig[best], 0),
                                   {s: (np.where((np.arange(len(r)) >= a) & (np.arange(len(r)) < b), x, np.nan), e)
                                    for s, (x, e) in res[WAYS[best][0]].items()}, len(got), rng), len(got)))
    if follow:
        x, w = np.array(follow), [n for y, n in luck if len(y)]
        out["follow"] = {"n": len(x), "mean": float(x.mean()), "give": float(1.96 * x.std(ddof=1) / np.sqrt(len(x))) if len(x) > 1 else 0.0,
                         "random": float(np.average([y.mean() for y, _ in luck if len(y)], weights=w)) if w else 0.0, "picks": picks}
    return out


def as_text(sym: str, tf: str, got: dict, days: float) -> str:
    out = [f"{sym} {tf}, {got['candles']} candles ({days:.0f} days). {got['tried']} well-known ways, textbook settings, nothing tuned, spread paid. "
           "Average result per trade in risks (0 = doing nothing):"]
    for way, x in got["ways"].items():
        out.append(f"- {way} ({WAYS[way][1]}): " + ("no trades" if not x["n"] else
                   f"{x['mean']:+.2f} +/- {x['give']:.2f} over {x['n']} trades, random entries {x['random']:+.2f} -> " +
                   ("better than chance here" if x["edge"] else "too few to say" if x["n"] < 100 else "no edge shown")))
    if (x := got["follow"]):
        out.append(f"Walk-forward, always taking the way that had worked best so far: {x['mean']:+.2f} +/- {x['give']:.2f} over {x['n']} trades, "
                   f"random {x['random']:+.2f}. " + ("Following past winners helped here." if x["mean"] > x["give"] and x["n"] >= 100 else
                                                     "Following past winners showed no edge."))
    n = sum(x["edge"] for x in got["ways"].values())
    out.append("So: " + (f"{n} of {got['tried']} did better than chance on this past; that may not last." if n else
                         "none of them has a proven edge on this market by itself. They are ways to read a chart, not money machines."))
    return "\n".join(out)
