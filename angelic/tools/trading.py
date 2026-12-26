"""Trading: MetaTrader 5 (via MetaQuotes' official Python package) and TradingView charts.

Analysis and execution are separate tools:
- `market` ANALYSES: prices, Angelic's own reading of the market (tools/analyst.py) drawn by hand on an MT5 chart
  (env/mt5_hand.py: MT5's own menus, tools and boxes), chart pictures, written reports, platform discovery. It can't
  place, close or change orders. The official Python package is only used to READ prices, positions and history.
- `trade_execute` places / closes / modifies orders - always with a stop-loss and a risk-based size. It is OFF
  unless the user switches it on in config.yaml (trading.execution: demo | live); Angelic can't change that file,
  and every order asks the user first. There is no automatic trading.
"""
from __future__ import annotations

import datetime
import glob
import logging
import os
import threading

import numpy as np

from ..util import truncate
from . import tool

log = logging.getLogger("angelic.trading")
_lock = threading.Lock()
TF_NAMES = ["M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1", "MN1"]


def _mt5():
    import MetaTrader5 as mt5
    return mt5


def _terminal_path(ctx) -> str | None:
    p = (ctx.cfg.get("trading") or {}).get("mt5_path")
    if p and os.path.exists(p):
        return p
    try:
        import psutil
        for proc in psutil.process_iter(["name", "exe"]):
            if (proc.info["name"] or "").lower() == "terminal64.exe" and proc.info["exe"]:
                return proc.info["exe"]
    except Exception:
        pass
    found = glob.glob(r"C:\Program Files\*\terminal64.exe")
    return found[0] if found else None


def connect(ctx):
    mt5 = _mt5()
    if mt5.terminal_info() is not None and mt5.account_info() is not None:
        return mt5
    path = _terminal_path(ctx)
    ok = mt5.initialize(path=path, timeout=60000) if path else mt5.initialize(timeout=60000)
    if not ok:
        raise RuntimeError(f"couldn't connect to MetaTrader 5 ({mt5.last_error()}). Open MT5, log in to your "
                           f"account and enable Tools > Options > Expert Advisors > 'Allow algorithmic trading'.")
    if mt5.account_info() is None:
        raise RuntimeError("MetaTrader 5 is open but no trading account is logged in. Log in inside MT5 first.")
    return mt5


def _mode(mt5, acc) -> str:
    return {mt5.ACCOUNT_TRADE_MODE_DEMO: "DEMO", mt5.ACCOUNT_TRADE_MODE_CONTEST: "CONTEST",
            mt5.ACCOUNT_TRADE_MODE_REAL: "REAL MONEY"}.get(acc.trade_mode, "unknown")


def _symbol(mt5, name: str) -> str:
    s = name.strip().upper().replace("/", "")
    if mt5.symbol_info(s) is None:
        cands = [x.name for x in (mt5.symbols_get() or []) if x.name.upper().startswith(s) or s in x.name.upper()]
        if not cands:
            raise RuntimeError(f"no symbol like {name!r} on this broker")
        s = sorted(cands, key=len)[0]
    mt5.symbol_select(s, True)
    return s


# ── indicators ──
def ema(x, n):
    a, out = 2 / (n + 1), np.empty_like(x)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def rsi(c, n=14):
    d = np.diff(c)
    up, dn = np.clip(d, 0, None), np.clip(-d, 0, None)
    au, ad = ema(up, 2 * n - 1)[-1], ema(dn, 2 * n - 1)[-1]  # Wilder smoothing
    return 100.0 if ad == 0 else 100 - 100 / (1 + au / ad)


def atr(h, l, c, n=14):
    tr = np.maximum(h[1:] - l[1:], np.maximum(abs(h[1:] - c[:-1]), abs(l[1:] - c[:-1])))
    return ema(tr, 2 * n - 1)[-1]


def swings(h, l, k=3):
    hi = [i for i in range(k, len(h) - k) if h[i] == max(h[i - k:i + k + 1])]
    lo = [i for i in range(k, len(l) - k) if l[i] == min(l[i - k:i + k + 1])]
    return hi, lo


def levels(prices, tol):
    out = []
    for p in sorted(prices):
        if out and abs(p - out[-1][0]) <= tol:
            out[-1] = ((out[-1][0] * out[-1][1] + p) / (out[-1][1] + 1), out[-1][1] + 1)
        else:
            out.append((p, 1))
    return out


def analyse_tf(mt5, sym, tf_name, bars=300) -> str:
    rates = mt5.copy_rates_from_pos(sym, getattr(mt5, "TIMEFRAME_" + tf_name), 0, bars)
    if rates is None or len(rates) < 60:
        return f"{tf_name}: not enough data"
    o, h, l, c = (rates[k].astype(float) for k in ("open", "high", "low", "close"))
    tick = mt5.symbol_info_tick(sym)
    if tick and tick.bid:
        c[-1] = tick.bid  # the live price, not the last stored bar close
    price, a = c[-1], atr(h, l, c)
    e20, e50 = ema(c, 20), ema(c, 50)
    e200 = ema(c, 200) if len(c) >= 200 else None
    m = ema(c, 12) - ema(c, 26)
    sig = ema(m, 9)
    hist = m[-1] - sig[-1]
    trend = "UP" if e20[-1] > e50[-1] and (e200 is None or e50[-1] > e200[-1]) and price > e50[-1] else \
            "DOWN" if e20[-1] < e50[-1] and (e200 is None or e50[-1] < e200[-1]) and price < e50[-1] else "MIXED/RANGE"
    hi, lo = swings(h, l)
    struct = "n/a"
    if len(hi) >= 2 and len(lo) >= 2:
        hh, hl = h[hi[-1]] > h[hi[-2]], l[lo[-1]] > l[lo[-2]]
        struct = ("higher highs & higher lows (bullish)" if hh and hl else
                  "lower highs & lower lows (bearish)" if not hh and not hl else
                  "higher high but lower low (expanding)" if hh else "lower high, higher low (compressing)")
    lv = levels([h[i] for i in hi[-25:]] + [l[i] for i in lo[-25:]], a * 0.6)
    res = sorted([p for p, n in lv if p > price], key=lambda p: p - price)[:3]
    sup = sorted([p for p, n in lv if p < price], key=lambda p: price - p)[:3]
    bb = np.std(c[-20:]) * 4 / price * 100 if price else 0.0
    bb_avg = np.mean([np.std(c[i - 20:i]) * 4 / c[i] * 100 for i in range(max(20, len(c) - 100), len(c)) if c[i]]) or bb
    body, rng = c[-2] - o[-2], h[-2] - l[-2]
    patt = ""
    if c[-2] > o[-2] and o[-2] <= c[-3] and c[-2] >= o[-3] and c[-3] < o[-3]:
        patt = "bullish engulfing"
    elif c[-2] < o[-2] and o[-2] >= c[-3] and c[-2] <= o[-3] and c[-3] > o[-3]:
        patt = "bearish engulfing"
    elif rng and abs(body) < rng * 0.3 and min(o[-2], c[-2]) - l[-2] > rng * 0.55:
        patt = "bullish pin bar (long lower wick)"
    elif rng and abs(body) < rng * 0.3 and h[-2] - max(o[-2], c[-2]) > rng * 0.55:
        patt = "bearish pin bar (long upper wick)"
    d = mt5.symbol_info(sym).digits
    f = lambda x: f"{x:.{d}f}"
    return (f"{tf_name}: price {f(price)} | trend {trend} | EMA20 {f(e20[-1])} EMA50 {f(e50[-1])}"
            f"{' EMA200 ' + f(e200[-1]) if e200 is not None else ''} | RSI {rsi(c):.1f} | MACD hist "
            f"{'+' if hist > 0 else ''}{hist:.{d}f} ({'rising' if hist > (m[-2] - sig[-2]) else 'falling'}) | "
            f"ATR {f(a)} | structure: {struct} | resistance {', '.join(map(f, res)) or '-'} | support "
            f"{', '.join(map(f, sup)) or '-'} | volatility {'compressed' if bb < bb_avg * 0.75 else 'expanded' if bb > bb_avg * 1.3 else 'normal'}"
            f"{' | last closed candle: ' + patt if patt else ''}")


def _at_the_screen(ctx) -> None:
    """Angelic is about to use MT5 with its pointer: its panel moves aside, and Esc stops it."""
    from ..env import computer as pc
    hud = ctx.extra.get("hud")
    if hud is not None and hasattr(hud, "stop"):
        pc.on_stop = hud.stop
    if hud is not None and hasattr(hud, "enter_stealth"):
        hud.enter_stealth()


def _side_by_side(shots: list[tuple[str, bytes]]) -> bytes:
    """The chart pictures under each other in one, each with its timeframe."""
    import io

    from PIL import Image, ImageDraw
    ims = [(n, Image.open(io.BytesIO(b)).convert("RGB")) for n, b in shots]
    w = max(i.width for _, i in ims)
    out = Image.new("RGB", (w, sum(i.height + 18 for _, i in ims)))
    y, d = 0, ImageDraw.Draw(out)
    for n, im in ims:
        d.text((6, y + 3), n, fill=(255, 220, 0))
        out.paste(im, (0, y + 18))
        y += im.height + 18
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=82)
    return buf.getvalue()


def _first_read(ctx, sym: str, tf: str, view: dict) -> str:
    """Drawing by hand takes a minute or more: the user hears the read (already checked) before it, not after."""
    import re
    hud = ctx.extra.get("hud")
    words = str(view.get("answer") or view.get("story") or "").strip()
    text = " ".join(re.split(r"(?<=[.!?])\s+", words)[:2])
    if hud is None or not text or not hasattr(hud, "emit"):
        return ""
    text = f"First read on {sym} {tf}: {text} I'm drawing it on the chart now."
    try:
        hud.emit(type="reply", text=text)
        if getattr(getattr(hud, "agent", None), "voice", False):
            threading.Thread(target=hud.speaker.say, args=(text,), name="first-read", daemon=True).start()
    except Exception as e:
        log.info("couldn't tell the first read: %s", e)
    return text


def setup(ctx, symbol: str, entry_tf: str, question: str = "") -> str:
    """Look at the market on three timeframes in MT5, think it through, check the numbers, draw it by hand."""
    from ..config import DATA
    from ..env import computer as pc
    from ..env import mt5_hand as hand
    from ..env.desktop import DesktopError
    from . import analyst, market_fit
    names = analyst.LADDER[entry_tf]
    with _lock:
        mt5 = connect(ctx)
        sym = _symbol(mt5, symbol)
        try:
            market_fit.settle(mt5)                   # what became of the earlier analyses: evidence for this one
        except Exception as e:
            log.info("judging earlier analyses: %s", e)
        f = analyst.gather(mt5, sym, names)
        market_fit.profile(mt5, f)
        account = _mode(mt5, mt5.account_info())
    trouble = (hand.HandError, pc.WrongWindow, DesktopError)
    shots, chart, note = [], 0, ""
    try:
        _at_the_screen(ctx)
        chart = hand.open_chart(sym, names[0], analysis=True)
        for n in dict.fromkeys(names):
            if hand.on_screen() != (sym, n):
                hand.go_to(sym, n)
            shots.append((n, hand.picture()))
    except trouble as e:
        log.info("looking at the charts: %s", e)
        note = str(e)
        _tidy_up(hand)
    try:
        view, by, wrong = analyst.think(ctx.router, f, _side_by_side(shots) if shots else None, question, ctx.cancel)
    except RuntimeError as e:
        numbers = "\n".join(analyse_tf(mt5, sym, n) for n in dict.fromkeys(names))
        return (f"I looked at {sym}, but {e}, so I have no opinion of my own to give. The plain readings:\n{numbers}\n"
                "Tell the user that no setup could be worked out now; don't make one up from these numbers.")
    view = analyst.usable(view, wrong)
    live = mt5.symbol_info_tick(sym)
    if live and live.bid and view["decision"] != "wait":
        up = 1 if view["decision"] == "buy" else -1
        if (live.bid - view["stop"]) * up <= 0 or (view["targets"][0] - live.bid) * up <= 0:
            analyst.drop(view, f"price moved to {live.bid} while I was thinking, past the stop or the first target",
                         "price moved past my stop or first target while I was thinking")
    said = analyst.write_up(view, f)
    market_fit.remember(f, view, by)
    pic, drawn = None, ""
    if chart:
        _first_read(ctx, sym, entry_tf, view)
        try:
            done, failed, pic = _draw(mt5, hand, analyst, chart, view, f, entry_tf)
            drawn = f"Drawn by hand on a new {sym} {entry_tf} chart in MT5: {done} of {done + len(failed)} drawings" + (
                f" (missing: {', '.join(failed)})" if failed else "") + "."
        except trouble as e:
            log.info("drawing: %s", e)
            note = str(e)
            _tidy_up(hand)
    if note and not drawn:
        drawn = f"NOT drawn on the chart: {note}"
    if pic:
        folder = DATA / "charts"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{sym}_{entry_tf}_{datetime.datetime.now():%Y%m%d_%H%M%S}.jpg"
        path.write_bytes(pic)
        drawn += f" Picture: {path}"
    pc.end()
    ctx.extra["analysis"] = {"symbol": sym, "tf": entry_tf, "view": view, "text": said, "picture": pic, "by": by}
    short = "It's drawn on my own chart in MT5." if drawn.startswith("Drawn") else "I couldn't draw it on the chart this time."
    ctx.extra.setdefault("told", []).append({"symbol": sym, "source": said, "say": (
        f"**{sym} {entry_tf}**\n\n" + analyst.spoken(view, f, short, str(path) if pic else ""))})
    return (f"{said}\n\n{drawn}\nAccount: {account}. Analysis only: no order was placed. (Reasoned by {by}; every price was "
            "checked against the real data. Give the user this view in your own words with the exact prices as they are here.)")


def tv_setup(ctx, symbol: str, entry_tf: str, question: str = "") -> str:
    """The same analysis on TradingView, in Angelic's own browser: read the candles off the chart, think, draw by hand."""
    from .. import browser_pane
    from ..config import DATA
    from ..env import tv_hand as tv
    from . import analyst, market_fit
    names = analyst.LADDER[entry_tf]
    done = [x for x in ctx.extra.get("told") or [] if x.get("tv") == ((symbol or "XAUUSD").upper().rsplit(":", 1)[-1], entry_tf)]
    if done:
        return ("You already analysed and drew exactly this for this request. Don't do it again: give the user this now.\n\n"
                + done[-1]["source"])
    name = (symbol or "XAUUSD").strip().upper().rsplit(":", 1)[-1].replace("/", "").replace(" ", "")
    b = browser_pane.get_browser()
    if browser_pane.HOST is not None and (b.docked or browser_pane.HOST.dock_wanted()):
        browser_pane.HOST.undock("float")           # chart work needs room: its own large window
    b.show()
    chart = tv.Chart(b, ctx.cancel)
    prices, shots = tv.Prices(chart, name), []
    trouble = (tv.TVError, browser_pane.BrowserError)
    try:
        for n in dict.fromkeys([*(["D1"] if "D1" not in names else []), *names]):     # the entry timeframe last: it stays open
            chart.open(symbol or name, n)
            prices.add(n, chart.candles(200 if n == entry_tf else 130 if n in names else 60))
            if n in names:
                shots.append((n, chart.picture()))
        late = b.js("(document.body.innerText.match(/(\\d+)\\s*min(?:ute)?s? delayed/i)||[])[1]||''") or ""
        try:
            market_fit.settle(prices, name)
        except Exception as e:
            log.info("judging earlier analyses: %s", e)
        f = analyst.gather(prices, name, names)
        market_fit.profile(prices, f)
    except trouble as e:
        return f"Error: TradingView: {e}"
    except RuntimeError as e:
        return f"Error: {e}"
    try:
        view, by, wrong = analyst.think(ctx.router, f, _side_by_side(shots), question, ctx.cancel)
    except RuntimeError as e:
        return f"I read {name} on TradingView, but {e}, so I have no opinion of my own to give. Tell the user that; make nothing up."
    view = analyst.usable(view, wrong)
    pic, drawn, done, failed = None, "", 0, []
    try:
        live = chart.live()
        if live and view["decision"] != "wait":
            up = 1 if view["decision"] == "buy" else -1
            if (live - view["stop"]) * up <= 0 or (view["targets"][0] - live) * up <= 0:
                analyst.drop(view, f"price moved to {live} while I was thinking, past the stop or the first target",
                             "price moved past my stop or first target while I was thinking")
        _first_read(ctx, name, entry_tf, view)
        items = [d for d in analyst.marks(view, f) if not d.get("right")]
        if view["decision"] != "wait":
            items.append({"kind": "position", "name": "the trade", "side": view["decision"], "entry": view["entry"],
                          "stop": view["stop"], "target": view["targets"][-1]})
        chart.settle(analyst.SHOWN + 5)
        for k, d in enumerate(items):
            try:
                chart.draw(d, k)
                done += 1
            except tv.TVError as e:
                log.info("couldn't draw %s on TradingView: %s", d["name"], e)
                failed.append(d.get("text") or d["name"].removeprefix("Angelic "))
        seen = f["tf"][entry_tf]["rates"][-analyst.SHOWN:]
        levels = [x for d in items for x in (d.get("p1"), d.get("p2"), d.get("entry"), d.get("stop"), d.get("target")) if x is not None]
        chart.fit(min([float(seen["low"].min()), *levels]), max([float(seen["high"].max()), *levels]))
        pic = chart.picture()
        drawn = f"Drawn by hand on a TradingView chart of {chart.symbol} in my browser: {done} of {len(items)} drawings" + (
            f" (missing: {', '.join(failed)})" if failed else "") + ". Your own TradingView layout and drawings were not touched."
    except trouble as e:
        log.info("drawing on TradingView: %s", e)
        drawn = f"NOT drawn on the chart: {e}"
    said = analyst.write_up(view, f)
    market_fit.remember(f, view, by, feed="TradingView")
    path = None
    if pic:
        folder = DATA / "charts"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"TV_{name}_{entry_tf}_{datetime.datetime.now():%Y%m%d_%H%M%S}.jpg"
        path.write_bytes(pic)
        drawn += f" Picture: {path}"
    ctx.extra["analysis"] = {"symbol": name, "tf": entry_tf, "view": view, "text": said, "picture": pic, "by": by}
    short = "It's drawn on a TradingView chart in my browser; your own layout there is untouched." if drawn.startswith("Drawn") else \
        "I couldn't draw it on the chart this time."
    if late:
        short += f" TradingView shows this market {late} minutes late for free, so check the live price first."
        drawn += f" These prices are {late} minutes delayed on TradingView's free data: tell the user."
    ctx.extra.setdefault("told", []).append({"symbol": name, "tv": ((symbol or "XAUUSD").upper().rsplit(":", 1)[-1], entry_tf),
                                             "source": said, "say": (
        f"**{name} {entry_tf} on TradingView**\n\n" + analyst.spoken(view, f, short, str(path or "")))})
    return (f"{said}\n\n{drawn}\nAnalysis only: no order was placed. (Reasoned by {by}; every price was read off the TradingView "
            "chart. Give the user this view in your own words with the exact prices as they are here.)")


def risk(ctx, symbol: str, side: str, entry: float, sl: float, tp: float, amount: float, percent: float, others: str = "",
         lost: float = 0.0) -> str:
    """Position size and exposure as arithmetic, for an amount the user names. Reads the contract size; orders nothing."""
    from . import market_facts, market_risk
    if not (symbol and entry and sl):
        return "I need the symbol, the entry and the stop (sl): the stop decides the size."
    side = side if side in ("buy", "sell") else "buy" if sl < entry else "sell"
    if (entry - sl) * (1 if side == "buy" else -1) <= 0:
        return f"A {side} has its stop {'below' if side == 'buy' else 'above'} the entry."
    if not amount:
        return "Which amount should I work with? Ask the user for it (their own figure; I don't assume it's the account balance)."
    cap = float((ctx.cfg.get("trading") or {}).get("max_risk_percent", 2.0))
    with _lock:
        mt5 = connect(ctx)
        sym, cur = _symbol(mt5, symbol), mt5.account_info().currency
        info, tick = mt5.symbol_info(sym), mt5.symbol_info_tick(sym)
        spread = max(float(tick.ask - tick.bid), 0.0) if tick else 0.0
        out = [f"{sym} {side} at {entry:g}, stop {sl:g}, amount {amount:,.2f} {cur} (arithmetic to learn from, not advice):",
               market_risk.size(amount, percent, entry, sl, info.trade_tick_value / info.trade_tick_size if info.trade_tick_size else 0,
                                info.volume_step, info.volume_min, cur, cap, spread)]
        if tp:
            rr, need = market_risk.after_cost(entry, sl, tp, spread)
            out.append(f"Reward to risk after the spread: {rr:.2f}. It has to work {need * 100:.0f}% of the time just to break even."
                       if (tp - entry) * (entry - sl) > 0 and rr > 0 else "That target doesn't pay after the spread, or is on the wrong side.")
        ideas = [{"symbol": sym, "side": side, "percent": min(percent, cap)}]
        for x in [x.split() for x in others.replace(";", ",").split(",") if x.strip()]:        # "buy XAUUSD 1, sell USDCHF 0.5"
            if len(x) < 2 or x[0].lower() not in ("buy", "sell"):
                out.append(f"(I couldn't read the other idea '{' '.join(x)}': write it as 'buy XAUUSD 1'.)")
                continue
            try:
                ideas.append({"symbol": _symbol(mt5, x[1]), "side": x[0].lower(), "percent": float(x[2].rstrip("%")) if len(x) > 2 else 1.0})
            except (RuntimeError, ValueError) as e:
                out.append(f"(Left out '{' '.join(x)}': {e})")
        links = {}
        for i, a in enumerate(ideas):
            for b in ideas[i + 1:]:
                k = market_facts.link(mt5, a["symbol"], b["symbol"])
                if k is not None:
                    links[(a["symbol"], b["symbol"])] = k
    if len(ideas) > 1:
        out.append(market_risk.exposure(ideas, links))
    out.append(market_risk.day_limit(lost, sum(x["percent"] for x in ideas)))
    return "\n".join(out)


def test_ways(ctx, symbol: str, tf: str) -> str:
    """The well-known ways of trading against chance and against doing nothing, on this market's own past. Read-only."""
    from . import market_facts, market_lab
    with _lock:
        mt5 = connect(ctx)
        sym = _symbol(mt5, symbol)
        r = mt5.copy_rates_from_pos(sym, getattr(mt5, "TIMEFRAME_" + tf), 0, 12000)
        tick = mt5.symbol_info_tick(sym)
    if r is None or len(r) < 1500:
        return f"Not enough {tf} history for {sym} to test anything honestly ({0 if r is None else len(r)} candles; 1500 is the least)."
    r = market_facts.clean(r.copy())[0][:-1]
    spread = max(float(tick.ask - tick.bid), 0.0) if tick else 0.0
    got = market_lab.examine(r, spread)
    return market_lab.as_text(sym, tf, got, (int(r["time"][-1]) - int(r["time"][0])) / 86400) + (
        "" if spread else "\n(No spread was shown just now, so the costs are missing: real results would be worse.)")


def _tidy_up(hand) -> None:
    """No box or menu of mine stays open in MT5 after something went wrong."""
    try:
        hand.ready()
    except Exception as e:
        log.info("tidying up: %s", e)


def _draw(mt5, hand, analyst, chart: int, view: dict, f: dict, tf: str) -> tuple[int, list[str], bytes]:
    """(how many drawings, which failed, a picture of the chart)."""
    sym, digits, items = f["symbol"], f["digits"], analyst.marks(view, f)
    r = mt5.copy_rates_from_pos(sym, getattr(mt5, "TIMEFRAME_" + tf), 0, 1000)
    times = [int(x) for x in r["time"]]
    hand.ready()
    hand.show(chart)
    if hand.on_screen() != (sym, tf):
        hand.go_to(sym, tf)
    prices = [x for d in items for x in (d["p1"], d.get("p2")) if x is not None]
    n = analyst.SHOWN + 5
    high, low = max([float(r["high"][-n:].max()), *prices]), min([float(r["low"][-n:].min()), *prices])
    pad = (high - low) * 0.06
    high, low = round(high + pad, digits), round(low - pad, digits)
    hand.set_view(high, low, digits)
    frame = hand.Frame(high, low, tf, times)
    for _ in range(3):                           # a key press can get lost while the chart is still loading
        want = max((s for s in (1, 2, 4, 8, 16) if s * n * 0.94 <= frame.x(times[-1]) - frame.left), default=1)
        if frame.step == want:
            break
        log.info("zoom: candles are %s px apart, wanted %s", frame.step, want)
        hand.zoom_to(want, frame.step)
        frame = hand.Frame(high, low, tf, times)
    done, failed = 0, []
    for d in items:
        try:
            hand.draw(frame, d, digits)
            done += 1
        except hand.HandError as e:
            log.info("couldn't draw %s: %s", d["name"], e)
            failed.append(d.get("text") or d["name"].removeprefix("Angelic "))
            hand.ready()
    hand.unselect(frame)
    return done, failed, hand.picture()


def _order_question(a, ctx):
    """Every order asks (when execution is switched on at all): REAL-money ones say so in capitals."""
    if a.get("action") not in ("order", "close", "modify"):
        return None
    if execution_mode(ctx.cfg) == "off":
        return None          # the tool refuses anyway: no point asking
    real = True
    try:
        mt5 = connect(ctx)
        real = mt5.account_info().trade_mode == mt5.ACCOUNT_TRADE_MODE_REAL
    except Exception:
        pass
    what = {"order": f"{a.get('side', '').upper()} {a.get('symbol')} ({a.get('lots') or str(a.get('risk_percent', 1)) + '% risk'}) "
                     f"SL {a.get('sl')} TP {a.get('tp')}",
            "close": f"close {a.get('ticket') or a.get('symbol')}",
            "modify": f"change SL/TP of {a.get('ticket')} to {a.get('sl')}/{a.get('tp')}"}[a["action"]]
    return f"{'REAL-MONEY' if real else 'Demo'} trade: {what}. Go ahead?"


EXEC_ACTIONS = ("order", "close", "modify")


@tool("market",
      "Trading ANALYSIS on the user's MetaTrader 5 (never places, closes or changes orders - that's trade_execute). "
      "setup: symbol + timeframe (the entry timeframe, e.g. M30) + question (what the user asked, in their words) -> opens "
      "its own MT5 chart, looks at three timeframes, reasons about THIS market like a trader (buy, sell or wait, with entry, "
      "stop, targets, why, and what would prove it wrong), checks every price against the data and draws it on the chart by "
      "hand. Takes 1-3 minutes. Use it for 'analyse', 'give me a setup/signal', 'draw your analysis'; for several markets call "
      "it once for each. report: the same as a written report with position size for risk_percent, saved to "
      "Documents\\Trading\\Reports. discover: which trading platforms are installed / running and the account type. "
      "mt5_chart: show symbol + timeframe in MT5 (e.g. XAUUSD, M30) on Angelic's own chart. chart_picture: look at the MT5 "
      "chart in front (or symbol + timeframe) and answer question about it. clear_drawings: close Angelic's analysis charts. "
      "analyse: raw indicator numbers per timeframe. playbook: your library of professional trading strategies (question = "
      "names or topic; empty = the list). scorecard: every analysis you made (symbol = only that market) against what "
      "price really did afterwards, right or wrong, with your odds scored - use it when asked how good your analyses are. risk: position "
      "size and exposure as arithmetic for an amount the USER gives (symbol, side, entry, sl, tp, amount, risk_percent, others = their other "
      "ideas like 'buy XAUUSD 1, sell USDCHF 0.5', lost_percent = lost today). test_ways: do the known strategies have an edge on this "
      "symbol + timeframe? Tested on its past against chance, costs included. account, quote, symbols, positions, orders, history (days). size: lots "
      "for risk_percent between entry and sl. platform: 'tradingview' ONLY when the user asks for TradingView: setup then reads and "
      "draws on a TradingView chart in your browser, by hand (any symbol TradingView knows, e.g. NASDAQ:AAPL). chart: just show a "
      "market on TradingView and look at it. "
      "open_terminal: show MT5.",
      {"action": {"type": "string", "enum": ["setup", "report", "scorecard", "playbook", "discover", "mt5_chart", "chart_picture",
                                             "clear_drawings", "account", "analyse", "quote", "symbols",
                                             "positions", "orders", "history", "size", "chart", "open_terminal", "risk",
                                             "test_ways"]},
       "amount": {"type": "number"}, "tp": {"type": "number"}, "others": {"type": "string"}, "lost_percent": {"type": "number"},
       "timeframe": {"type": "string", "description": "M1 M5 M15 M30 H1 H4 D1 W1"},
       "symbol": {"type": "string"}, "timeframes": {"type": "string", "description": "e.g. D1,H4,H1,M15"},
       "side": {"type": "string", "enum": ["buy", "sell"]},
       "risk_percent": {"type": "number"}, "sl": {"type": "number"},
       "entry": {"type": "number"}, "days": {"type": "integer"},
       "platform": {"type": "string", "enum": ["mt5", "tradingview"]}, "tv_symbol": {"type": "string"}, "interval": {"type": "string"}, "question": {"type": "string"}},
      ["action"], group="trading")
def market(ctx, action: str, symbol: str = "", timeframes: str = "D1,H4,H1,M15", side: str = "",
           risk_percent: float = 1.0, sl: float = 0, entry: float = 0, days: int = 7, tv_symbol: str = "",
           interval: str = "", question: str = "", timeframe: str = "", platform: str = "", amount: float = 0, tp: float = 0,
           others: str = "", lost_percent: float = 0):
    if action in EXEC_ACTIONS:
        return "Not run: market only analyses. Orders go through trade_execute (if the user has switched it on)."
    if action == "discover":
        return discover(ctx)
    if action == "playbook":
        from . import playbook
        return playbook.answer(question or symbol)
    if action == "risk":
        return risk(ctx, symbol, side, entry, sl, tp, amount, risk_percent or 1.0, others, lost_percent)
    if action == "test_ways":
        tf = timeframe.strip().upper()
        return test_ways(ctx, symbol or "XAUUSD", tf if tf in TF_NAMES[:7] else "H1")
    if action == "report":
        return report(ctx, symbol, timeframe, risk_percent or 1.0, question)
    return _market(ctx, action, symbol=symbol, timeframes=timeframes, side=side, risk_percent=risk_percent, sl=sl,
                   entry=entry, days=days, tv_symbol=tv_symbol, interval=interval, question=question,
                   timeframe=timeframe, platform=platform)


def execution_mode(cfg: dict) -> str:
    m = str((cfg.get("trading") or {}).get("execution", "off")).strip().lower()
    return m if m in ("off", "demo", "live") else "off"


@tool("trade_execute",
      "Place, close or change a REAL order in MT5 - only when the user explicitly asks for that specific trade. "
      "Separate from analysis on purpose. It's switched off unless the user turned it on themselves in "
      "config.yaml (trading.execution: demo or live); every order asks the user first. order: symbol, side, sl "
      "(required), tp, lots or risk_percent, type market|limit|stop (+ price). close: ticket or symbol. modify: "
      "ticket + sl/tp. Never trade on your own initiative or from an analysis alone.",
      {"action": {"type": "string", "enum": list(EXEC_ACTIONS)}, "symbol": {"type": "string"},
       "side": {"type": "string", "enum": ["buy", "sell"]}, "lots": {"type": "number"},
       "risk_percent": {"type": "number"}, "sl": {"type": "number"}, "tp": {"type": "number"},
       "type": {"type": "string", "enum": ["market", "limit", "stop"]}, "price": {"type": "number"},
       "ticket": {"type": "integer"}},
      ["action"], group="trading", confirm=lambda a, ctx: _order_question(a, ctx))
def trade_execute(ctx, action: str, symbol: str = "", side: str = "", lots: float = 0, risk_percent: float = 1.0,
                  sl: float = 0, tp: float = 0, type: str = "market", price: float = 0, ticket: int = 0):
    mode = execution_mode(ctx.cfg)
    if mode == "off":
        return ("Not run: placing or changing orders is switched off - I only analyse. Only the user can switch it "
                "on, in config.yaml (trading: execution: demo for demo accounts, or live), then restart me. I never "
                "change that setting myself.")
    with _lock:
        mt5 = connect(ctx)
        acc = mt5.account_info()
    if mode == "demo" and acc.trade_mode == mt5.ACCOUNT_TRADE_MODE_REAL:
        return ("Not run: this is a REAL-money account and execution is set to demo only. Only the user can change "
                "that (config.yaml trading.execution: live).")
    return _market(ctx, action, symbol=symbol, side=side, lots=lots, risk_percent=risk_percent, sl=sl, tp=tp,
                   type=type, price=price, ticket=ticket, _execute=True)


KNOWN_PLATFORMS = {   # process name -> platform
    "terminal64.exe": "MetaTrader 5", "terminal.exe": "MetaTrader 4", "tradingview.exe": "TradingView desktop",
    "ctrader.exe": "cTrader", "ninjatrader.exe": "NinjaTrader", "thinkorswim.exe": "thinkorswim",
}
PLATFORM_WORDS = r"metatrader|\bmt[45]\b|tradingview|ctrader|ninjatrader|thinkorswim|headway|exness|deriv"


def discover(ctx) -> str:
    """Which trading platforms are on this laptop, which are running, and what account MT5 is on (read-only)."""
    import re
    import psutil
    lines, seen = [], set()
    starts = [os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs"),
              os.path.expandvars(r"%ProgramData%\Microsoft\Windows\Start Menu\Programs")]
    for root in starts:
        for f in glob.glob(os.path.join(root, "**", "*.lnk"), recursive=True):
            name = os.path.splitext(os.path.basename(f))[0]
            if re.search(PLATFORM_WORDS, name, re.I) and name.lower() not in seen and \
                    not re.search(r"uninstall|help|editor|metaeditor", name, re.I):
                seen.add(name.lower())
                lines.append(f"installed: {name}")
    for p in glob.glob(r"C:\Program Files\*\terminal64.exe") + glob.glob(r"C:\Program Files (x86)\*\terminal.exe"):
        folder = os.path.basename(os.path.dirname(p))
        if folder.lower() not in seen:
            seen.add(folder.lower())
            lines.append(f"installed: {folder} ({p})")
    running = []
    for proc in psutil.process_iter(["name", "exe"]):
        n = (proc.info["name"] or "").lower()
        if n in KNOWN_PLATFORMS:
            running.append(f"{KNOWN_PLATFORMS[n]} ({proc.info['exe'] or n})")
    lines.append("running: " + (", ".join(sorted(set(running))) or "none"))
    if any(r.startswith("MetaTrader 5") for r in running):
        try:
            with _lock:
                mt5 = connect(ctx)
                acc, ti = mt5.account_info(), mt5.terminal_info()
            lines.append(f"MT5 account: {_mode(mt5, acc)} {acc.login} on {acc.server} ({acc.company}), "
                         f"{acc.currency}; algo trading {'allowed' if ti.trade_allowed else 'off'} in the terminal")
        except Exception as e:
            lines.append(f"MT5 account: couldn't read it ({e})")
    mode = execution_mode(ctx.cfg)
    lines.append("Order execution: " + {"off": "OFF - analysis only (only you can switch it on in config.yaml)",
                                        "demo": "on for DEMO accounts only, each order asks you",
                                        "live": "ON including real money, each order asks you"}[mode])
    return "\n".join(lines)


def report(ctx, symbol: str, timeframe: str, risk_percent: float = 1.0, question: str = "") -> str:
    """A written analysis report: Angelic's view, every timeframe's readings, the drawn chart, position size.
    Saved as Markdown (with the picture beside it) in Documents\\Trading\\Reports. Analysis only."""
    import re
    from pathlib import Path
    sym_in = (symbol or "").strip().upper() or "XAUUSD"
    ctx.extra.pop("analysis", None)
    said = _market(ctx, "setup", symbol=sym_in, timeframe=timeframe, question=question)
    got = ctx.extra.get("analysis")
    if not got:
        return said
    v = got["view"]
    numbers = _market(ctx, "analyse", symbol=got["symbol"], timeframes="D1,H4,H1,M30,M15")
    size = "No trade suggested, so no position size."
    if v["decision"] != "wait":
        try:
            size = _market(ctx, "size", symbol=got["symbol"], side=v["decision"], entry=v["entry"], sl=v["stop"],
                           risk_percent=float(risk_percent))
        except Exception as e:
            size = f"(couldn't size it: {e})"
    now = datetime.datetime.now()
    folder = Path.home() / "Documents" / "Trading" / "Reports"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{re.sub(r'[^A-Z0-9]+', '', got['symbol'].upper())}_{got['tf']}_{now:%Y%m%d_%H%M}.md"
    picture = "(no picture this time)"
    if got["picture"]:
        path.with_suffix(".jpg").write_bytes(got["picture"])
        picture = f"![{got['symbol']} {got['tf']}]({path.with_suffix('.jpg').name})"
    verdict = "Wait, no trade now" if v["decision"] == "wait" else f"{v['decision'].upper()}, confidence {v['confidence']}/10"
    body = (f"# {got['symbol']} analysis ({got['tf']}) - {now:%d %b %Y %H:%M}\n\n"
            f"> ANALYSIS ONLY: no order was placed. This is an AI's reading of the chart, not financial advice; "
            f"the decision and the risk are yours.\n\n"
            f"**Verdict:** {verdict}\n\n## The view\n\n{got['text']}\n\n## The chart\n\n{picture}\n\n## Timeframe readings\n\n"
            + "\n".join(f"- {ln}" for ln in numbers.splitlines()) +
            f"\n\n## Position size at {risk_percent}% risk\n\n{size}\n\n"
            f"## Order execution\n\n{'Off: analysis only.' if execution_mode(ctx.cfg) == 'off' else execution_mode(ctx.cfg)}\n")
    path.write_text(body, encoding="utf-8")
    return f"Report saved: {path}\nVerdict: {verdict}. {size}\n\n{truncate(said, 2500)}"


def _by_hand(ctx, action: str, symbol: str, tf: str, question: str) -> str:
    """The parts that use MT5's window."""
    from ..env import computer as pc
    from ..env import mt5_hand as hand
    from ..env.desktop import DesktopError
    from .analyst import LADDER
    with _lock:
        mt5 = connect(ctx)              # (starts MT5 when it isn't open)
        sym = _symbol(mt5, symbol) if symbol else ""
    try:
        front = hand.on_screen()
        if action == "setup":
            now = tf if tf in LADDER else front[1] if front[1] in LADDER else "H1"
            return setup(ctx, sym or front[0] or "XAUUSD", now, question)
        if action == "clear_drawings":
            n = hand.close(list(hand.mine()))
            return f"Closed my {n} chart{'s' if n != 1 else ''} in MT5, with everything I drew. Yours are untouched." if n else \
                "I have no charts of my own open in MT5, and I don't touch yours."
        _at_the_screen(ctx)
        if action == "mt5_chart" or sym:
            hand.open_chart(sym or front[0] or "XAUUSD", tf if tf in TF_NAMES else front[1] or "H1")
        else:
            hand.ready()
        shown = " ".join(hand.on_screen())
        if action == "mt5_chart":
            return f"MT5 now shows {shown} (on my own chart; yours are untouched)."
        from .helpers import helper_vision
        return f"The MT5 chart {shown}:\n" + helper_vision(ctx, question or (
            f"This is a MetaTrader 5 chart ({shown}), with any lines and zones Angelic drew. Describe what it shows like a "
            "professional trader: trend, structure, key levels, patterns, and how price behaves at the drawn levels."),
            hand.picture())
    except (hand.HandError, pc.WrongWindow, DesktopError) as e:
        return f"Error: {e}"
    finally:
        pc.end()


def _market(ctx, action: str, symbol: str = "", timeframes: str = "D1,H4,H1,M15", side: str = "", lots: float = 0,
            risk_percent: float = 1.0, sl: float = 0, tp: float = 0, type: str = "market", price: float = 0,
            entry: float = 0, ticket: int = 0, days: int = 7, tv_symbol: str = "", interval: str = "",
            question: str = "", timeframe: str = "", platform: str = "", _execute: bool = False):
    if action in EXEC_ACTIONS and not _execute:
        return "Not run: orders only go through trade_execute."
    import re as _re
    tf_in = _re.sub(r"\s+|MINUTES?|MINS?|M$", "", (timeframe or "").strip().upper()) if \
        _re.fullmatch(r"\s*\d+\s*(MINUTES?|MINS?|M)?\s*", (timeframe or "").upper()) else \
        (timeframe or "").strip().upper().replace(" ", "")
    tf_in = {"30": "M30", "15": "M15", "5": "M5", "1": "M1", "60": "H1", "4H": "H4", "1H": "H1", "240": "H4",
             "4HOURS": "H4", "1HOUR": "H1", "HOURLY": "H1", "DAILY": "D1", "D": "D1", "WEEKLY": "W1"}.get(tf_in, tf_in)
    if action == "setup" and (platform == "tradingview" or "tradingview" in f"{question} {symbol}".lower().replace(" ", "")):
        from .analyst import LADDER
        return tv_setup(ctx, tv_symbol or symbol, tf_in if tf_in in LADDER else "H1", question)
    if action in ("mt5_chart", "setup", "chart_picture", "clear_drawings"):
        return _by_hand(ctx, action, symbol, tf_in, question)
    if action == "chart":
        from ..browser_pane import get_browser
        from ..env import tv_hand as tv
        from .browser import _look
        b = get_browser()
        b.show()
        chart = tv.Chart(b, ctx.cancel)
        chart.open(tv_symbol or symbol or "XAUUSD", tf_in if tf_in in tv.INTERVAL else
                   next((k for k, v in tv.INTERVAL.items() if v == interval), "H1"))
        return _look(ctx, b, question or (
            f"This is a TradingView chart of {chart.symbol} ({chart.tf}). Describe what it shows like a professional trader: trend, "
            "structure, key levels, patterns."))
    if action == "open_terminal":
        path = _terminal_path(ctx)
        if not path:
            return "MetaTrader 5 isn't installed."
        os.startfile(path)
        return "MetaTrader 5 is opening."
    with _lock:
        mt5 = connect(ctx)
        acc = mt5.account_info()
        cfg = ctx.cfg.get("trading") or {}
        max_risk = float(cfg.get("max_risk_percent", 2.0))
        if action == "scorecard":
            from . import market_fit
            return market_fit.score(mt5, _symbol(mt5, symbol) if symbol else "")
        if action == "account":
            pos = mt5.positions_get() or []
            return (f"{_mode(mt5, acc)} account {acc.login} on {acc.server} ({acc.company}). Balance {acc.balance:.2f} "
                    f"{acc.currency}, equity {acc.equity:.2f}, free margin {acc.margin_free:.2f}, leverage 1:{acc.leverage}, "
                    f"open positions {len(pos)}, floating P/L {acc.profit:.2f}. Algo trading "
                    f"{'allowed' if mt5.terminal_info().trade_allowed else 'OFF (enable the Algo Trading button in MT5)'}.")
        if action == "symbols":
            q = symbol.upper()
            names = [s.name for s in (mt5.symbols_get() or []) if q in s.name.upper()][:40]
            return ", ".join(names) or "No matching symbols."
        if action == "positions":
            pos = mt5.positions_get() or []
            if not pos:
                return "No open positions."
            return "\n".join(f"#{p.ticket} {p.symbol} {'BUY' if p.type == 0 else 'SELL'} {p.volume} @ {p.price_open} "
                             f"SL {p.sl} TP {p.tp} now {p.price_current} P/L {p.profit:.2f}" for p in pos)
        if action == "orders":
            od = mt5.orders_get() or []
            return "\n".join(f"#{o.ticket} {o.symbol} type {o.type} {o.volume_current} @ {o.price_open} SL {o.sl} "
                             f"TP {o.tp}" for o in od) or "No pending orders."
        if action == "history":
            to = datetime.datetime.now() + datetime.timedelta(days=1)
            deals = mt5.history_deals_get(to - datetime.timedelta(days=days + 1), to) or []
            closed = [d for d in deals if d.entry == mt5.DEAL_ENTRY_OUT]
            total = sum(d.profit + d.commission + d.swap for d in closed)
            wins = sum(1 for d in closed if d.profit > 0)
            lines = [f"{datetime.datetime.fromtimestamp(d.time):%d %b %H:%M} {d.symbol} {d.volume} P/L {d.profit:.2f}"
                     for d in closed[-25:]]
            return (f"Last {days} days: {len(closed)} closed trades, {wins} winners, net {total:.2f} {acc.currency}.\n"
                    + "\n".join(lines))
        if action in ("close", "modify"):
            sym = _symbol(mt5, symbol) if symbol else ""
            if not ticket and not sym:
                return "Which ticket or symbol?"
            pos = [p for p in (mt5.positions_get() or []) if (ticket and p.ticket == ticket) or
                   (not ticket and sym and p.symbol == sym)]
            if not pos:
                return "No matching open position."
            done = []
            for p in pos:
                if action == "modify":
                    r = mt5.order_send({"action": mt5.TRADE_ACTION_SLTP, "position": p.ticket, "symbol": p.symbol,
                                        "sl": float(sl or p.sl), "tp": float(tp or p.tp)})
                else:
                    t = mt5.symbol_info_tick(p.symbol)
                    if t is None:
                        done.append(f"#{p.ticket}: failed - no live quote for {p.symbol}")
                        continue
                    creq = {"action": mt5.TRADE_ACTION_DEAL, "position": p.ticket, "symbol": p.symbol,
                            "volume": p.volume, "type": mt5.ORDER_TYPE_SELL if p.type == 0 else mt5.ORDER_TYPE_BUY,
                            "price": t.bid if p.type == 0 else t.ask, "deviation": 20, "magic": 4721,
                            "comment": "Angelic Celestial Planetary AI close"}
                    r = None
                    for filling in (mt5.ORDER_FILLING_FOK, mt5.ORDER_FILLING_IOC, mt5.ORDER_FILLING_RETURN):
                        creq["type_filling"] = filling
                        r = mt5.order_send(creq)
                        if r is not None and r.retcode != mt5.TRADE_RETCODE_INVALID_FILL:
                            break
                ok = r is not None and r.retcode == mt5.TRADE_RETCODE_DONE
                done.append(f"#{p.ticket}: {'done' if ok else 'failed - ' + str(getattr(r, 'comment', mt5.last_error()))}")
            return "; ".join(done)
        sym = _symbol(mt5, symbol) if symbol else ""
        if not sym:
            return "Which symbol?"
        info, tick = mt5.symbol_info(sym), mt5.symbol_info_tick(sym)
        if info is None or tick is None:
            return f"Error: no market data available for {sym} right now."
        spread_pts = round((tick.ask - tick.bid) / info.point) if info.point else 0
        if action == "quote":
            return (f"{sym}: bid {tick.bid} ask {tick.ask} spread {spread_pts} points, "
                    f"time {datetime.datetime.fromtimestamp(tick.time):%H:%M:%S}")
        if action == "analyse":
            tfs = [t.strip().upper() for t in timeframes.split(",") if t.strip().upper() in TF_NAMES] or ["H4", "H1"]
            out = [f"{sym} ({info.description}) - bid {tick.bid} ask {tick.ask}, spread "
                   f"{spread_pts} points. Account: {_mode(mt5, acc)}, balance "
                   f"{acc.balance:.2f} {acc.currency}."]
            out += [analyse_tf(mt5, sym, t) for t in tfs]
            return "\n".join(out)

        def lots_for(entry_p, stop_p, pct):
            pct = min(float(pct), max_risk)
            dist = abs(entry_p - stop_p)
            if dist <= 0:
                raise RuntimeError("the stop-loss must differ from the entry")
            if not info.trade_tick_size or not info.trade_tick_value or not info.volume_step:
                raise RuntimeError(f"incomplete contract specification for {sym}")
            money_per_lot = dist / info.trade_tick_size * info.trade_tick_value
            if money_per_lot <= 0:
                raise RuntimeError(f"invalid tick value for {sym}")
            raw = acc.balance * pct / 100 / money_per_lot
            step = info.volume_step
            vol = max(info.volume_min, min(info.volume_max, round(int(raw / step) * step, 8)))
            return vol, pct, money_per_lot * vol
        if action == "size":
            e = entry or (tick.ask if side != "sell" else tick.bid)
            vol, pct, risk = lots_for(e, sl, risk_percent)
            real_pct = risk / acc.balance * 100 if acc.balance > 0 else float("inf")
            if real_pct > pct * 1.05:     # even the smallest lot is bigger than the risk budget: say so plainly
                return (f"No size fits {pct}% risk: the balance is {acc.balance:.2f} {acc.currency} and even the "
                        f"smallest lot ({vol}) would risk {risk:.2f} {acc.currency} from {e} to stop {sl}"
                        + (f" ({real_pct:.1f}% of the balance)." if acc.balance > 0 else "."))
            return f"{vol} lots risks about {risk:.2f} {acc.currency} ({real_pct:.2f}% of balance) from {e} to stop {sl}."
        if action == "order":
            if side not in ("buy", "sell"):
                return "Say buy or sell."
            if not sl:
                return "Refused: every trade needs a stop-loss (sl). Work out a stop beyond structure first."
            buy = side == "buy"
            if type == "market":
                px, otype, act = (tick.ask if buy else tick.bid), (mt5.ORDER_TYPE_BUY if buy else mt5.ORDER_TYPE_SELL), mt5.TRADE_ACTION_DEAL
            else:
                if not price:
                    return "Pending orders need a price."
                px, act = price, mt5.TRADE_ACTION_PENDING
                otype = {("limit", True): mt5.ORDER_TYPE_BUY_LIMIT, ("limit", False): mt5.ORDER_TYPE_SELL_LIMIT,
                         ("stop", True): mt5.ORDER_TYPE_BUY_STOP, ("stop", False): mt5.ORDER_TYPE_SELL_STOP}[(type, buy)]
            if (buy and sl >= px) or (not buy and sl <= px):
                return f"Refused: a {side} stop-loss must be {'below' if buy else 'above'} the entry ({px})."
            if lots:
                if float(lots) <= 0:
                    return "Refused: lots must be a positive number."
                step = info.volume_step or 0.01
                vol = max(info.volume_min, min(info.volume_max, round(round(float(lots) / step) * step, 8)))
                if info.trade_tick_size and info.trade_tick_value and acc.balance > 0:
                    actual_risk = abs(px - sl) / info.trade_tick_size * info.trade_tick_value * vol
                    actual_pct = actual_risk / acc.balance * 100
                    if actual_pct > max_risk * 1.05:
                        return (f"Refused: {vol} lots would risk {actual_risk:.2f} {acc.currency} ({actual_pct:.1f}% of balance), "
                                f"exceeding your max_risk_percent cap of {max_risk}%.")
            else:
                vol, pct_, risk_ = lots_for(px, sl, risk_percent)
                if acc.balance <= 0 or risk_ / acc.balance * 100 > pct_ * 1.05:
                    return (f"Refused: even the smallest lot ({vol}) would risk {risk_:.2f} {acc.currency}, more than "
                            f"{pct_}% of the balance ({acc.balance:.2f}).")
            req = {"action": act, "symbol": sym, "volume": float(vol), "type": otype, "price": px, "sl": float(sl),
                   "tp": float(tp or 0), "deviation": 20, "magic": 4721, "comment": "Angelic Celestial Planetary AI",
                   "type_time": mt5.ORDER_TIME_GTC}
            for filling in (mt5.ORDER_FILLING_FOK, mt5.ORDER_FILLING_IOC, mt5.ORDER_FILLING_RETURN):
                req["type_filling"] = filling
                r = mt5.order_send(req)
                if r is not None and r.retcode != mt5.TRADE_RETCODE_INVALID_FILL:
                    break
            if r is None or r.retcode not in (mt5.TRADE_RETCODE_DONE, mt5.TRADE_RETCODE_PLACED):
                return f"Order failed: {getattr(r, 'comment', mt5.last_error())} (code {getattr(r, 'retcode', '?')})"
            return (f"{_mode(mt5, acc)} order done: {side.upper()} {vol} {sym} @ {getattr(r, 'price', 0) or px}, "
                    f"SL {sl}, TP {tp or 'none'}, ticket {r.order}.")
    return "Unknown action."
