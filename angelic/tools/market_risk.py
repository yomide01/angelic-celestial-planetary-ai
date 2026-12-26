"""Risk the way professionals think about it: what can be lost comes first, and every number is shown as arithmetic.

Education and analysis for amounts the USER names. Nothing here places, changes or suggests an order.
"""
from __future__ import annotations

import math

from .market_facts import SECONDS, soon, span


def after_cost(entry: float, stop: float, target: float, spread: float) -> tuple[float, float]:
    """(reward to risk once the spread is paid, the share of trades that must work just to break even)."""
    risk, gain = abs(entry - stop) + spread, abs(target - entry) - spread
    return (gain / risk, risk / (risk + gain)) if gain > 0 and risk > 0 else (0.0, 1.0)


def size(amount: float, percent: float, entry: float, stop: float, money_per_price: float, step: float, smallest: float,
         currency: str = "", cap: float = 2.0, spread: float = 0.0) -> str:
    """The position size as arithmetic. `money_per_price`: what one lot gains or loses when price moves by 1.0."""
    if not all(map(math.isfinite, (amount, percent, entry, stop, money_per_price, step, smallest, spread))):
        return "I need real numbers for the amount, the percentage, the entry and the stop."
    if amount <= 0 or percent <= 0:
        return "Tell me the amount you'd set aside for trading and the percentage of it you can bear to lose on one idea."
    if entry <= 0 or stop <= 0 or entry == stop or money_per_price <= 0 or step <= 0 or smallest <= 0:
        return "I need an entry and a stop at different prices: the stop decides the size."
    pct, cur = min(percent, cap), f" {currency}" if currency else ""
    may, lot = amount * pct / 100, (abs(entry - stop) + spread) * money_per_price
    raw = may / lot
    lots = math.floor(raw / step + 1e-9) * step
    out = [f"1. What you may lose: {amount:,.2f}{cur} x {pct:g}% = {may:,.2f}{cur}."
           + (f" (You asked for {percent:g}%; {cap:g}% is the most I work with.)" if percent > cap else ""),
           f"2. What one lot loses at the stop: ({abs(entry - stop):g} to the stop{f' + {spread:g} spread' if spread else ''}) x "
           f"{money_per_price:g} = {lot:,.2f}{cur}.",
           f"3. Size: {may:,.2f} / {lot:,.2f} = {raw:.4f} lots."]
    if lots < smallest - 1e-12:
        need = smallest * lot
        out.append(f"4. That is below the smallest size ({smallest:g} lots), which would lose {need:,.2f}{cur} at the stop, "
                   f"{need / amount * 100:.2f}% of the amount. By this arithmetic the idea is too big for the amount: leave it out. Moving the "
                   "stop closer just to fit is not a fix.")
    else:
        out.append(f"4. Rounded down to {lots:g} lots: {lots * lot:,.2f}{cur} at risk ({lots * lot / amount * 100:.2f}%).")
    out.append(f"Ten losses in a row at {pct:g}% leave {(1 - pct / 100) ** 10 * 100:.0f}% of the amount. A gap or slippage can make a loss larger "
               "than planned.")
    return "\n".join(out)


def exposure(ideas: list[dict], links: dict[tuple[str, str], float]) -> str:
    """Several ideas at once: those on linked markets are one bigger bet. ideas: [{symbol, side, percent}]."""
    if len(ideas) < 2:
        return ""
    way = lambda x: 1 if x["side"] == "buy" else -1
    total, same, unknown = sum(x["percent"] for x in ideas), [], []
    varied = sum(x["percent"] ** 2 for x in ideas)
    for i, a in enumerate(ideas):
        for b in ideas[i + 1:]:
            k = 1.0 if a["symbol"] == b["symbol"] else links.get((a["symbol"], b["symbol"]), links.get((b["symbol"], a["symbol"])))
            if k is None:
                unknown.append(f"{a['symbol']}/{b['symbol']}")
                k = way(a) * way(b)                  # not known: count it as the same bet, the careful way round
            varied += 2 * k * way(a) * way(b) * a["percent"] * b["percent"]
            if k * way(a) * way(b) > 0.5:
                same.append(f"{a['side']} {a['symbol']} and {b['side']} {b['symbol']}")
    out = f"Together: if every stop is hit, {total:g}% is lost. Counting how these markets move together, it behaves like one bet of about " \
          f"{math.sqrt(max(0.0, varied)):.1f}%."
    if same:
        out += " Largely the same bet: " + "; ".join(same) + "."
    if unknown:
        out += " Link not measured (counted as the same bet): " + ", ".join(unknown) + "."
    return out


def day_limit(lost_percent: float, open_percent: float, limit: float = 3.0) -> str:
    """Where a day's losses stand against a limit chosen beforehand."""
    left = limit - max(0.0, lost_percent) - max(0.0, open_percent)
    if lost_percent >= limit:
        return f"The day's limit of {limit:g}% is reached ({lost_percent:.1f}% lost). Professionals stop here: the next idea is usually revenge."
    return f"Day's limit {limit:g}%: {max(0.0, lost_percent):.1f}% lost, {open_percent:.1f}% still at risk, so " + (
        f"{left:.1f}% is left for new ideas." if left > 0 else "there is no room for a new idea today.")


def stand_aside(f: dict) -> list[str]:
    """Plain reasons to leave this market alone right now. Reasons to weigh, except stale prices, which rule a trade out."""
    out, ent = [], f["names"][2]
    if not (f.get("health") or {"fresh": True})["fresh"]:
        out.append(f["health"]["why"])
    if f["spread"] and f["spread"] > 0.25 * f["tf"][ent]["atr"]:
        out.append(f"the spread eats {f['spread'] / f['tf'][ent]['atr'] * 100:.0f}% of an average {ent} candle")
    e = soon(f, max(3600, min(12 * SECONDS[ent], 43200)))
    if e:
        out.append(f"{e['cur']} {e['what']} is due soon: price can jump over a stop")
    if any("thin" in s for s in f.get("session") or []):
        out.append("holiday or weekend trading is thin")
    return out


def of_idea(v: dict, f: dict) -> dict:
    """The honest numbers behind a trade idea: after costs, what must be true, and how often this market did it before."""
    from .market_facts import HOLD, reached_first
    ent = f["names"][2]
    a, e, s, goals = f["tf"][ent]["atr"], v["entry"], v["stop"], v["targets"]
    rr, need = after_cost(e, s, goals[0], f["spread"])
    got = reached_first(f["long"], 1 if v["decision"] == "buy" else -1, (abs(e - s)) / a, (abs(goals[0] - e) + f["spread"]) / a) \
        if f.get("long") is not None else None
    return {"rr": rr, "far": after_cost(e, s, goals[-1], f["spread"])[0], "need": need, "past": got[0] if got else None,
            "times": got[1] if got else 0, "hold": span(ent, HOLD)}


def idea_text(k: dict, chance: float | None) -> str:
    out = f"After the spread the first target pays {k['rr']:.1f} times the risk, so it must work {k['need'] * 100:.0f}% of the time just to break even."
    if chance is not None:
        out += f" I give it {chance:.0f}%."
    if k["past"] is not None:
        out += (f" From any random moment in this market's past, a move that far came before a stop that close {k['past'] * 100:.0f}% of the time "
                f"(within {k['hold']}).")
    return out
