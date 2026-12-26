"""Learning from being right and wrong, without fooling oneself.

Two things are scored separately: the odds Angelic gave (was price higher after 12 candles? Brier score, 0.25 = a coin flip,
lower is better) and the trade ideas (results in risks, R). Views of one market taken shortly after each other share the same
future, so only those far enough apart count. A lesson needs at least ENOUGH of them; below that it is shown as a small sample.
"""
from __future__ import annotations

import math

from .market_facts import AHEAD, SECONDS

ENOUGH = 30


def apart(rows: list[dict]) -> list[dict]:
    """Rows whose futures don't overlap: per market, one per look-ahead period."""
    last, out = {}, []
    for r in sorted(rows, key=lambda r: r["at"]):
        gap = AHEAD * SECONDS.get(r["tf"], 3600)
        if r["at"] - last.get(r["symbol"], -1e18) >= gap:
            last[r["symbol"]] = r["at"]
            out.append(r)
    return out


def forecasts(rows: list[dict]) -> list[tuple[float, float, dict]]:
    """(the chance given for "higher", what happened: 1 higher, 0 lower, the row)."""
    return [(r["prob_up"] / 100, r["result"]["up"], r) for r in rows
            if r.get("prob_up") is not None and (r.get("result") or {}).get("up") is not None]


def brier(pairs: list) -> float:
    return sum((p - y) ** 2 for p, y, *_ in pairs) / len(pairs) if pairs else float("nan")


def trades(rows: list[dict]) -> list[float]:
    return [r["result"]["r"] for r in rows if (r.get("result") or {}).get("state") in ("won", "lost") and "r" in r["result"]]


def _mean(x: list[float]) -> tuple[float, float]:
    """(average, how far it could be off)."""
    m = sum(x) / len(x)
    sd = math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1)) if len(x) > 1 else 0.0
    return m, 2.6 * sd / math.sqrt(len(x))           # wider than usual: many groups are looked at, so luck gets many tries


def groups(rows: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in rows:
        keys = [f"{r.get('kind') or 'other'} markets", r["symbol"]]
        if r.get("regime"):
            keys.append(f"{r['regime'].split()[0]} markets")
        keys += [f"strategy '{s['name'].split(' (')[0]}'" for s in r.get("strategies") or [] if s.get("verdict") == "used" and s.get("name")]
        for k in dict.fromkeys(keys):
            out.setdefault(k, []).append(r)
    return out


def calibration(rows: list[dict]) -> str:
    """"When I said 60-70%, it happened 52% of the time", for bands with enough in them."""
    got, out = forecasts(rows), []
    if len(got) < ENOUGH:
        return ""
    for lo, hi in ((0.5, 0.6), (0.6, 0.7), (0.7, 1.01)):
        band = [(p, y) if p >= 0.5 else (1 - p, 1 - y) for p, y, _ in got]
        band = [(p, y) for p, y in band if lo <= p < hi]
        if len(band) >= 10:
            out.append(f"{lo * 100:.0f}-{min(100, hi * 100):.0f}% -> right {sum(y for _, y in band) / len(band) * 100:.0f}% of {len(band)}")
    return "When you gave these odds: " + "; ".join(out) + "." if out else ""


def evidence(rows: list[dict], symbol: str = "", kind: str = "", regime: str = "") -> str:
    """What the past analyses teach for THIS one, for the model. Small samples are called small."""
    clear = apart(rows)
    got, done = forecasts(clear), trades(clear)
    if not got and not done:
        return ""
    out = []
    if got:
        b = brier(got)
        out.append(f"Your odds so far: Brier {b:.3f} over {len(got)} separate views (0.250 = coin flip, lower is better)" + (
            ": too few to mean anything, stay close to the base rate." if len(got) < ENOUGH else
            ": no better than a coin flip, so stay near the base rate." if b >= 0.245 else "."))
    if done:
        m, g = _mean(done)
        out.append(f"Your trade ideas: {m:+.2f}R on average over {len(done)}" + (" (small sample, mostly luck)." if len(done) < ENOUGH else
                   f", give or take {g:.2f}."))
    if (c := calibration(clear)):
        out.append(c)
    mine = {symbol, f"{kind} markets", f"{regime.split()[0]} markets" if regime else ""}
    for k, rs in groups(clear).items():
        if k not in mine and not k.startswith("strategy"):
            continue
        t = trades(rs)
        if len(t) >= ENOUGH:
            m, g = _mean(t)
            if abs(m) > g:                           # only what luck doesn't easily explain
                out.append(f"Lesson ({len(t)} ideas): {k} {'worked' if m > 0 else 'did not work'} for you, {m:+.2f}R each.")
    return " ".join(out)


def report(rows: list[dict]) -> str:
    """For the user: how good the analyses are, apart by market, condition and strategy."""
    clear = apart(rows)
    got, done, out = forecasts(clear), trades(clear), []
    if got:
        b = brier(got)
        right = sum((p > 0.5) == (y > 0.5) for p, y, _ in got if p != 0.5)
        n = sum(p != 0.5 for p, _, _ in got)
        out.append(f"Odds (would price be higher after {AHEAD} candles): Brier {b:.3f} over {len(got)} separate views, where 0.250 is a coin flip and "
                   f"lower is better; the lean was right {right} of {n} times.")
    leaned = [r for r in clear if r.get("prob_up") is None and r.get("bias") in ("up", "down") and (r.get("result") or {}).get("up") is not None]
    if leaned:
        ok = sum((r["bias"] == "up") == (r["result"]["up"] == 1) for r in leaned)
        out.append(f"Older views without odds: the lean was right {ok} of {len(leaned)} times.")
    if done:
        m, g = _mean(done)
        out.append(f"Trade ideas: {m:+.2f}R on average over {len(done)} separate ones" + (f", give or take {g:.2f}." if len(done) >= ENOUGH else "."))
    for k, rs in sorted(groups(clear).items()):
        t, p = trades(rs), forecasts(rs)
        if len(t) >= 5 or len(p) >= 10:
            out.append(f"  {k}: " + ", ".join(x for x in (
                f"{_mean(t)[0]:+.2f}R over {len(t)}" if len(t) >= 5 else "", f"Brier {brier(p):.3f} over {len(p)}" if len(p) >= 10 else "") if x)
                + (" (small sample)" if max(len(t), len(p)) < ENOUGH else ""))
    if out and max(len(got), len(done)) < ENOUGH:
        out.append(f"Under {ENOUGH} separate results: too few to call it skill or the lack of it.")
    return "\n".join(out)
