"""Junior's trading playbook: read the market type, pick the strategy that fits it, and build a concrete plan.

Top-down like a discretionary trader:
  1. Higher timeframe = bias (trend up / down / range).
  2. Middle timeframe = structure and the levels that matter.
  3. Entry timeframe (the one you asked for) = where and how to get in.

Market types -> strategies
  trending (ADX >= 23, EMAs stacked, higher highs/lows)  -> trend pullback: buy the dip / sell the rally into the
                                                            EMA20-50 band or the last broken level
  ranging  (ADX < 20, flat EMAs, price between clear S/R) -> range reversal: fade the edges, target the middle/other side
  squeezed (Bollinger width in its lowest 20%)           -> breakout: stop orders beyond the squeeze, target its height
  choppy / conflicting timeframes                        -> no trade, with the levels to wait for
Stops always go beyond structure plus a volatility buffer (ATR); targets come from real levels, and a plan under
1.5 reward-to-risk is downgraded or skipped. This is analysis, not a promise: Junior never places a trade from it.
"""
from __future__ import annotations

import numpy as np

from .trading import atr, ema, levels, rsi, swings

LADDER = {  # entry timeframe -> (bias, structure, entry)
    "M1": ("M15", "M5", "M1"), "M5": ("H1", "M15", "M5"), "M15": ("H4", "H1", "M15"),
    "M30": ("H4", "H1", "M30"), "H1": ("D1", "H4", "H1"), "H4": ("W1", "D1", "H4"),
    "D1": ("MN1", "W1", "D1"), "W1": ("MN1", "MN1", "W1"),
}
SECONDS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400, "W1": 604800,
           "MN1": 2592000}


def _wilder(x, n):
    return ema(x, 2 * n - 1)


def adx(h, l, c, n=14):
    up, dn = h[1:] - h[:-1], l[:-1] - l[1:]
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    ndm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = np.maximum(h[1:] - l[1:], np.maximum(abs(h[1:] - c[:-1]), abs(l[1:] - c[:-1])))
    a = np.maximum(_wilder(tr, n), 1e-12)
    pdi, ndi = 100 * _wilder(pdm, n) / a, 100 * _wilder(ndm, n) / a
    dx = 100 * abs(pdi - ndi) / np.maximum(pdi + ndi, 1e-12)
    return float(_wilder(dx, n)[-1]), float(pdi[-1]), float(ndi[-1])


def read_tf(rates, live: float | None = None) -> dict:
    """Everything the playbook needs about one timeframe."""
    o, h, l, c = (rates[k].astype(float) for k in ("open", "high", "low", "close"))
    t = rates["time"].astype(np.int64)
    if live:
        c[-1] = live
    price, a = c[-1], float(atr(h, l, c))
    e20, e50 = ema(c, 20), ema(c, 50)
    e200 = ema(c, 200) if len(c) >= 200 else None
    ax, pdi, ndi = adx(h, l, c)
    width = np.array([np.std(c[i - 20:i]) * 4 / c[i] for i in range(max(20, len(c) - 120), len(c))])
    # 0 = narrowest of the last 120 bars (a young symbol has few monthly bars: then it's not judged)
    squeeze_pct = float((width < width[-1]).mean()) if len(width) >= 20 else 0.5
    hi, lo = swings(h, l)
    hh = len(hi) >= 2 and h[hi[-1]] > h[hi[-2]]
    hl = len(lo) >= 2 and l[lo[-1]] > l[lo[-2]]
    slope = (e50[-1] - e50[-10]) / max(a, 1e-12)
    stacked_up = e20[-1] > e50[-1] and (e200 is None or e50[-1] > e200[-1])
    stacked_dn = e20[-1] < e50[-1] and (e200 is None or e50[-1] < e200[-1])
    if ax >= 23 and stacked_up and price > e50[-1] and slope > 0.3:
        kind = "trend_up"
    elif ax >= 23 and stacked_dn and price < e50[-1] and slope < -0.3:
        kind = "trend_down"
    elif squeeze_pct <= 0.2:
        kind = "squeeze"
    elif ax < 20 and abs(slope) < 0.6:
        kind = "range"
    else:
        kind = "choppy"
    lv = levels([h[i] for i in hi[-30:]] + [l[i] for i in lo[-30:]], a * 0.6)
    strong = sorted(lv, key=lambda x: -x[1])
    res = sorted([p for p, n in lv if p > price + a * 0.15], key=lambda p: p - price)
    sup = sorted([p for p, n in lv if p < price - a * 0.15], key=lambda p: price - p)
    win = min(60, len(c))
    return {"price": price, "atr": a, "e20": float(e20[-1]), "e50": float(e50[-1]),
            "e200": None if e200 is None else float(e200[-1]), "adx": ax, "pdi": pdi, "ndi": ndi,
            "rsi": float(rsi(c)), "squeeze": squeeze_pct, "kind": kind, "hh": hh, "hl": hl,
            "last_high": float(h[hi[-1]]) if hi else float(h.max()), "last_low": float(l[lo[-1]]) if lo else float(l.min()),
            "last_high_t": int(t[hi[-1]]) if hi else int(t[-1]), "last_low_t": int(t[lo[-1]]) if lo else int(t[-1]),
            "range_hi": float(h[-win:].max()), "range_lo": float(l[-win:].min()), "range_t0": int(t[-win]),
            "res": res[:3], "sup": sup[:3], "key": [p for p, n in strong[:6]], "t_last": int(t[-1]),
            "sq_hi": float(h[-20:].max()), "sq_lo": float(l[-20:].min()), "sq_t0": int(t[-20])}


KIND_TEXT = {"trend_up": "trending up", "trend_down": "trending down", "range": "ranging", "squeeze": "squeezed (quiet, breakout coming)",
             "choppy": "choppy / transitioning"}


def plan(sym: str, tfs: dict[str, dict], names: tuple[str, str, str], digits: int) -> tuple[str, list[str]]:
    """Returns (the analysis text, drawing commands for the bridge)."""
    bias_n, mid_n, ent_n = names
    B, M, E = tfs[bias_n], tfs[mid_n], tfs[ent_n]
    f = lambda x: f"{x:.{digits}f}"
    px, a = E["price"], E["atr"]
    up = lambda d: d["kind"] == "trend_up" or (d["kind"] in ("choppy", "squeeze") and d["hh"] and d["hl"] and d["price"] > d["e50"])
    dn = lambda d: d["kind"] == "trend_down" or (d["kind"] in ("choppy", "squeeze") and not d["hh"] and not d["hl"] and d["price"] < d["e50"])
    bias = "up" if up(B) and not dn(M) else "down" if dn(B) and not up(M) else "none"
    lines = [f"{sym} top-down ({bias_n} bias -> {mid_n} structure -> {ent_n} entry). Price {f(px)}."]
    for n in names:
        d = tfs[n]
        lines.append(f"- {n}: {KIND_TEXT[d['kind']]} (ADX {d['adx']:.0f}, RSI {d['rsi']:.0f}, EMA20 {f(d['e20'])}, "
                     f"EMA50 {f(d['e50'])}{', EMA200 ' + f(d['e200']) if d['e200'] else ''}); "
                     f"{'higher highs/lows' if d['hh'] and d['hl'] else 'lower highs/lows' if not d['hh'] and not d['hl'] else 'mixed swings'}; "
                     f"support {', '.join(map(f, d['sup'][:2])) or '-'} | resistance {', '.join(map(f, d['res'][:2])) or '-'}")
    draw: list[str] = []
    for i, p in enumerate(M["key"][:5]):
        draw.append(f"hline|lvl{i}|{p}|140,140,140|1|{mid_n} level {f(p)}")
    side = strategy = entry_type = None
    zone = None
    if bias in ("up", "down") and E["kind"] != ("trend_down" if bias == "up" else "trend_up"):
        strategy = "Trend pullback"
        lean = "trending" if B["kind"] in ("trend_up", "trend_down") else "leaning"
        why = (f"{bias_n} is {lean} {bias} and {ent_n} isn't fighting it, so the edge is joining that move on a "
               f"pullback, not chasing")
        band_lo, band_hi = min(E["e20"], E["e50"]), max(E["e20"], E["e50"])
        if bias == "up":
            side = "BUY"
            if px >= band_lo:                       # above / inside the EMA band: buy the dip into it
                z_lo, z_hi = band_lo, min(band_hi, px)
            else:                                   # already below the band: the nearest support is the zone
                s = E["sup"][0] if E["sup"] else E["last_low"]
                z_lo, z_hi = s - 0.2 * a, min(s + 0.3 * a, px)
            entry = px if z_lo <= px <= z_hi + 0.15 * a else z_hi
            swing = E["last_low"] if 0 < z_lo - E["last_low"] < 1.5 * a else z_lo
            sl = min(swing, z_lo) - 0.5 * a
            sl = min(sl, entry - 0.8 * a)
            targets = sorted({p for p in E["res"] + M["res"] if p > entry})
        else:
            side = "SELL"
            if px <= band_hi:                       # below / inside the band: sell the rally into it
                z_lo, z_hi = max(band_lo, px), band_hi
            else:                                   # already above the band: the nearest resistance is the zone
                r = E["res"][0] if E["res"] else E["last_high"]
                z_lo, z_hi = max(r - 0.3 * a, px), r + 0.2 * a
            entry = px if z_lo - 0.15 * a <= px <= z_hi else z_lo
            swing = E["last_high"] if 0 < E["last_high"] - z_hi < 1.5 * a else z_hi
            sl = max(swing, z_hi) + 0.5 * a
            sl = max(sl, entry + 0.8 * a)
            targets = sorted({p for p in E["sup"] + M["sup"] if p < entry}, reverse=True)
        entry_type = "market (price is in the zone)" if entry == px else "limit order in the zone"
        zone = (min(z_lo, z_hi), max(z_lo, z_hi))
    elif E["kind"] == "squeeze" or M["kind"] == "squeeze":
        strategy = "Squeeze breakout"
        why = "volatility is at its lowest in a long while; quiet markets break out, so trade the break, not the middle"
        hi_, lo_ = E["sq_hi"], E["sq_lo"]
        height = hi_ - lo_
        if bias == "down":
            side, entry, sl = "SELL", lo_ - 0.2 * a, (hi_ + lo_) / 2 + 0.3 * a
            targets = [entry - height, entry - 2 * height]
        else:
            side, entry, sl = "BUY", hi_ + 0.2 * a, (hi_ + lo_) / 2 - 0.3 * a
            targets = [entry + height, entry + 2 * height]
        entry_type = "stop order beyond the squeeze (also watch the other side if it breaks that way)"
        zone = (lo_, hi_)
    elif E["kind"] == "range" or M["kind"] == "range":
        strategy = "Range reversal"
        R = E if E["kind"] == "range" else M
        hi_, lo_ = R["range_hi"], R["range_lo"]
        third = (hi_ - lo_) / 3
        why = "no trend and flat averages: price keeps bouncing between the edges, so fade the edges"
        if px <= lo_ + third:
            side, entry, sl = "BUY", max(px, lo_ + 0.1 * a), lo_ - 0.6 * a
            targets = [(hi_ + lo_) / 2, hi_ - 0.2 * a]
        elif px >= hi_ - third:
            side, entry, sl = "SELL", min(px, hi_ - 0.1 * a), hi_ + 0.6 * a
            targets = [(hi_ + lo_) / 2, lo_ + 0.2 * a]
        else:
            side = None
            lines.append(f"Range {f(lo_)} - {f(hi_)}: price is in the middle, where ranges give no edge.")
        entry_type = "limit order at the edge"
        zone = (lo_, hi_)
        draw.append(f"rect|range|{R['range_t0']}|{hi_}|{E['t_last'] + SECONDS[ent_n] * 10}|{lo_}|40,70,110|range")
    else:
        why = "the timeframes disagree or the market is choppy"
    if side is None:
        lines.append(f"Plan: NO TRADE right now - {why if strategy is None else 'wait for an edge'}. "
                     f"Levels to watch: {', '.join(map(f, sorted(set(E['sup'][:2] + E['res'][:2]))))}.")
        return "\n".join(lines), draw
    if (side == "BUY" and not sl < entry) or (side == "SELL" and not sl > entry):   # never a stop on the wrong side
        sl = entry - a if side == "BUY" else entry + a
    risk = abs(entry - sl)
    targets = [t for t in targets if abs(t - entry) >= 1.0 * risk] or [entry + (2 if side == "BUY" else -2) * risk]
    tp1 = targets[0]
    tp2 = targets[1] if len(targets) > 1 and abs(targets[1] - entry) > abs(tp1 - entry) else \
        entry + (3 if side == "BUY" else -3) * risk
    rr1, rr2 = abs(tp1 - entry) / risk, abs(tp2 - entry) / risk
    score = sum([bias != "none", E["kind"] != "choppy", rr1 >= 2,
                 (side == "BUY" and E["rsi"] < 65) or (side == "SELL" and E["rsi"] > 35),
                 M["kind"] in ("trend_up", "trend_down") and (M["kind"] == "trend_up") == (side == "BUY")])
    grade = "A" if score >= 5 else "B" if score >= 3 else "C"
    lines.append(f"Market type -> strategy: {strategy} ({why}).")
    lines.append(f"Setup ({grade} quality): {side} via {entry_type}. Entry {f(entry)}"
                 f"{f' (zone {f(zone[0])}-{f(zone[1])})' if zone and strategy == 'Trend pullback' else ''}, "
                 f"stop-loss {f(sl)} ({risk / a:.1f} ATR, beyond structure), TP1 {f(tp1)} ({rr1:.1f}R), "
                 f"TP2 {f(tp2)} ({rr2:.1f}R).")
    lines.append(f"Invalidation: a {ent_n} close {'below' if side == 'BUY' else 'above'} {f(sl)}. "
                 f"{'Skip it if price runs to TP1 without you.' if strategy == 'Trend pullback' else ''}"
                 f"{' Low reward-to-risk: only for a small size or skip.' if rr1 < 1.5 else ''}")
    t_now, t_end = E["t_last"], E["t_last"] + SECONDS[ent_n] * 15
    if zone and strategy == "Trend pullback":
        draw.append(f"rect|zone|{t_now - SECONDS[ent_n] * 20}|{zone[1]}|{t_end}|{zone[0]}|"
                    f"{'30,90,60' if side == 'BUY' else '100,40,40'}|{strategy} zone")
    if strategy == "Squeeze breakout":
        draw.append(f"rect|squeeze|{E['sq_t0']}|{zone[1]}|{t_end}|{zone[0]}|60,60,90|squeeze")
    draw += [f"hline|entry|{entry}|60,140,230|2|{side} entry {f(entry)}",
             f"hline|sl|{sl}|220,60,60|2|stop {f(sl)}",
             f"hline|tp1|{tp1}|40,180,90|2|TP1 {f(tp1)} ({rr1:.1f}R)",
             f"hline|tp2|{tp2}|40,180,90|1|TP2 {f(tp2)} ({rr2:.1f}R)",
             f"text|title|{t_now - SECONDS[ent_n] * 40}|{max(entry, sl, tp1, tp2) + a * 0.5}|240,150,40|"
             f"Junior: {strategy} {side} ({grade})"]
    swing_t, swing_p = (E["last_low_t"], E["last_low"]) if side == "BUY" else (E["last_high_t"], E["last_high"])
    draw.append(f"trend|swing|{swing_t}|{swing_p}|{t_now}|{px}|240,150,40|last swing")
    return "\n".join(lines), draw
