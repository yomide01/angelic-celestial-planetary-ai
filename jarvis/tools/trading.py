"""Trading: MetaTrader 5 (via MetaQuotes' official Python package) and TradingView charts.

Analysis and execution are separate tools:
- `market` ANALYSES: prices, indicators on several timeframes, strategy setups drawn on the MT5 chart, chart
  pictures read by a vision model, written reports, platform discovery. It can't place, close or change orders.
- `trade_execute` places / closes / modifies orders - always with a stop-loss and a risk-based size. It is OFF
  unless the user switches it on in config.yaml (trading.execution: demo | live); Junior can't change that file,
  and every order asks the user first. There is no automatic trading.
"""
from __future__ import annotations

import datetime
import glob
import os
import threading

import numpy as np

from ..util import truncate
from . import tool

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
    bb = np.std(c[-20:]) * 4 / price * 100
    bb_avg = np.mean([np.std(c[i - 20:i]) * 4 / c[i] * 100 for i in range(len(c) - 100, len(c))])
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


def _focus_terminal():
    """Bring the MT5 window to the front (so the user sees the change)."""
    try:
        import ctypes
        from ctypes import wintypes

        import psutil
        u = ctypes.windll.user32
        pids = {p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() == "terminal64.exe"}
        found = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def each(h, _):
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if pid.value in pids and u.IsWindowVisible(h) and not u.GetWindow(h, 4) and u.GetWindowTextLengthW(h):
                found.append(h)
            return True
        u.EnumWindows(each, 0)
        if found:
            h = found[0]
            if u.IsIconic(h):
                u.ShowWindow(h, 9)
            fg = u.GetForegroundWindow()
            cur = u.GetWindowThreadProcessId(fg, None)
            me = ctypes.windll.kernel32.GetCurrentThreadId()
            u.AttachThreadInput(me, cur, True)
            u.SetForegroundWindow(h)
            u.AttachThreadInput(me, cur, False)
    except Exception:
        pass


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
      "setup: symbol + timeframe (the entry timeframe, e.g. M30) -> reads the market type on 3 timeframes, picks "
      "the fitting strategy (trend pullback / range reversal / squeeze breakout / no trade) and gives entry, stop, "
      "targets and R:R, and DRAWS it on the user's MT5 chart. Use it for 'analyse', 'give me a setup/signal', "
      "'draw your analysis'. report: a full written analysis report (setup + every timeframe's numbers + what the "
      "chart picture shows + position size for risk_percent), saved to Documents\\Trading\\Reports. discover: which "
      "trading platforms are installed / running and the account type. mt5_chart: switch the user's MT5 chart to "
      "symbol + timeframe (e.g. XAUUSD, M30). chart_picture: picture of the MT5 chart, then describe/analyse it "
      "(question). clear_drawings. bridge: install/check Junior's MT5 chart helper. analyse: raw indicator numbers "
      "per timeframe. account, quote, symbols, positions, orders, history (days). size: lots for risk_percent "
      "between entry and sl. chart: TradingView in your browser - ONLY when the user asks for TradingView. "
      "open_terminal: show MT5.",
      {"action": {"type": "string", "enum": ["setup", "report", "discover", "mt5_chart", "chart_picture",
                                             "clear_drawings", "bridge", "account", "analyse", "quote", "symbols",
                                             "positions", "orders", "history", "size", "chart", "open_terminal"]},
       "timeframe": {"type": "string", "description": "M1 M5 M15 M30 H1 H4 D1 W1"},
       "symbol": {"type": "string"}, "timeframes": {"type": "string", "description": "e.g. D1,H4,H1,M15"},
       "side": {"type": "string", "enum": ["buy", "sell"]},
       "risk_percent": {"type": "number"}, "sl": {"type": "number"},
       "entry": {"type": "number"}, "days": {"type": "integer"},
       "tv_symbol": {"type": "string"}, "interval": {"type": "string"}, "question": {"type": "string"}},
      ["action"], group="trading")
def market(ctx, action: str, symbol: str = "", timeframes: str = "D1,H4,H1,M15", side: str = "",
           risk_percent: float = 1.0, sl: float = 0, entry: float = 0, days: int = 7, tv_symbol: str = "",
           interval: str = "60", question: str = "", timeframe: str = ""):
    if action in EXEC_ACTIONS:
        return "Not run: market only analyses. Orders go through trade_execute (if the user has switched it on)."
    if action == "discover":
        return discover(ctx)
    if action == "report":
        return report(ctx, symbol, timeframe, risk_percent or 1.0)
    return _market(ctx, action, symbol=symbol, timeframes=timeframes, side=side, risk_percent=risk_percent, sl=sl,
                   entry=entry, days=days, tv_symbol=tv_symbol, interval=interval, question=question,
                   timeframe=timeframe)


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
        from .. import mt5_bridge as br
        st = br.status()
        lines.append("Junior's chart helper: " + (f"attached to {st.get('symbol')} {st.get('period')}" if st
                                                  else "not attached (needed to draw on charts and take pictures)"))
    mode = execution_mode(ctx.cfg)
    lines.append("Order execution: " + {"off": "OFF - analysis only (only you can switch it on in config.yaml)",
                                        "demo": "on for DEMO accounts only, each order asks you",
                                        "live": "ON including real money, each order asks you"}[mode])
    return "\n".join(lines)


def report(ctx, symbol: str, timeframe: str, risk_percent: float = 1.0) -> str:
    """A written analysis report: setup, every timeframe's readings, what the chart picture shows, position size.
    Saved as Markdown in Documents\\Trading\\Reports. Analysis only."""
    import re
    from pathlib import Path
    sym_in = (symbol or "").strip().upper() or "XAUUSD"
    setup = _market(ctx, "setup", symbol=sym_in, timeframe=timeframe)
    if setup.startswith(("Not enough", "Couldn't")) or "no symbol" in setup:
        return setup
    numbers = _market(ctx, "analyse", symbol=sym_in, timeframes="D1,H4,H1,M30,M15")
    try:
        picture = _market(ctx, "chart_picture", symbol=sym_in, question=(
            "This is the user's MetaTrader 5 chart with the setup Junior just drew (entry, stop, targets, zones). "
            "As a professional analyst: does the chart agree with the plan? Note trend, structure, key levels, "
            "candle patterns and anything that argues against the trade. Be specific and brief."))
    except Exception as e:
        picture = f"(no chart picture: {e})"
    size = "No trade suggested, so no position size."
    m = re.search(r"Setup \((\w) quality\): (BUY|SELL).*?Entry ([\d.]+).*?stop-loss ([\d.]+)", setup, re.S)
    if m:
        try:
            size = _market(ctx, "size", symbol=sym_in, side=m.group(2).lower(), entry=float(m.group(3)),
                           sl=float(m.group(4)), risk_percent=float(risk_percent))
        except Exception as e:
            size = f"(couldn't size it: {e})"
    now = datetime.datetime.now()
    tf = (timeframe or "auto").upper()
    folder = Path.home() / "Documents" / "Trading" / "Reports"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{re.sub(r'[^A-Z0-9]+', '', sym_in)}_{tf}_{now:%Y%m%d_%H%M}.md"
    verdict = (f"{m.group(2)} setup, grade {m.group(1)}" if m else "No trade")
    body = (f"# {sym_in} analysis ({tf}) - {now:%d %b %Y %H:%M}\n\n"
            f"> ANALYSIS ONLY: no order was placed. This is an automated technical read, not financial advice; "
            f"the decision and the risk are yours.\n\n"
            f"**Verdict:** {verdict}\n\n## Plan\n\n{setup}\n\n## Timeframe readings\n\n"
            + "\n".join(f"- {ln}" for ln in numbers.splitlines()) +
            f"\n\n## What the chart picture shows\n\n{picture}\n\n## Position size at {risk_percent}% risk\n\n{size}\n\n"
            f"## Order execution\n\n{'Off: analysis only.' if execution_mode(ctx.cfg) == 'off' else execution_mode(ctx.cfg)}\n")
    path.write_text(body, encoding="utf-8")
    return (f"Report saved: {path}\nVerdict: {verdict}. {size if m else ''}\n\n{truncate(setup, 1500)}\n\n"
            "(Analysis only - no order placed.)")


def _market(ctx, action: str, symbol: str = "", timeframes: str = "D1,H4,H1,M15", side: str = "", lots: float = 0,
            risk_percent: float = 1.0, sl: float = 0, tp: float = 0, type: str = "market", price: float = 0,
            entry: float = 0, ticket: int = 0, days: int = 7, tv_symbol: str = "", interval: str = "60",
            question: str = "", timeframe: str = "", _execute: bool = False):
    if action in EXEC_ACTIONS and not _execute:
        return "Not run: orders only go through trade_execute."
    from .. import mt5_bridge as br
    import re as _re
    tf_in = _re.sub(r"\s+|MINUTES?|MINS?|M$", "", (timeframe or "").strip().upper()) if \
        _re.fullmatch(r"\s*\d+\s*(MINUTES?|MINS?|M)?\s*", (timeframe or "").upper()) else \
        (timeframe or "").strip().upper().replace(" ", "")
    tf_in = {"30": "M30", "15": "M15", "5": "M5", "1": "M1", "60": "H1", "4H": "H4", "1H": "H1", "240": "H4",
             "4HOURS": "H4", "1HOUR": "H1", "HOURLY": "H1", "DAILY": "D1", "D": "D1", "WEEKLY": "W1"}.get(tf_in, tf_in)
    st0 = br.status()
    if st0 is not None and action in ("mt5_chart", "clear_drawings"):
        # the chart helper is running: no need for the (slow, first-time) Python connection to MT5
        if action == "clear_drawings":
            br.send(["clear"])
            return "Cleared my drawings from the chart."
        sym = (symbol or st0.get("symbol", "")).strip().upper().replace("/", "")
        tf = tf_in if tf_in in TF_NAMES else st0.get("period", "H1")
        r = br.send([f"chart|{sym}|{tf}"])
        if r.startswith("ok"):
            _focus_terminal()
            return f"Your MT5 chart is now {sym} {tf}."
        if "no symbol" not in r:
            return f"MT5: {r}"
        # the broker names it differently (e.g. XAUUSD.m): fall through and look the name up
    if action in ("mt5_chart", "setup", "chart_picture", "clear_drawings", "bridge"):
        with _lock:
            mt5 = connect(ctx)
            ti = mt5.terminal_info()
            if action == "bridge" or br.status() is None:
                ex5 = os.path.join(ti.data_path, "MQL5", "Experts", "AAT Junior", "JuniorBridge.ex5")
                src = os.path.join(os.path.dirname(os.path.dirname(__file__)), "mt5", "JuniorBridge.mq5")
                stale = not os.path.exists(ex5) or os.path.getmtime(ex5) < os.path.getmtime(src)
                if stale:
                    state = br.install(ti.data_path, ti.path)
                    if state != "ready":
                        return f"Couldn't set up my MT5 chart helper: {state}"
                if br.status() is None and action in ("bridge", "mt5_chart", "clear_drawings"):
                    return br.ATTACH_HELP
            if action == "bridge":
                st = br.status()
                return f"My MT5 chart helper is running on {st.get('symbol')} {st.get('period')}."
            if action == "clear_drawings":
                br.send(["clear"])
                return "Cleared my drawings from the chart."
            if action == "mt5_chart":
                st = br.status() or {}
                sym = _symbol(mt5, symbol) if symbol else st.get("symbol", "")
                tf = tf_in if tf_in in TF_NAMES else st.get("period", "H1")
                r = br.send([f"chart|{sym}|{tf}"])
                _focus_terminal()
                return f"Your MT5 chart is now {sym} {tf}." if r.startswith("ok") else f"MT5: {r}"
            if action == "chart_picture":
                if br.status() is None:
                    return br.ATTACH_HELP
                name = "junior_chart.png"
                r = br.send([f"shot|{name}|1280|720"], timeout=10)
                path = os.path.join(ti.data_path, "MQL5", "Files", name)
                if not r.startswith("ok") or not os.path.exists(path):
                    return f"Couldn't take the chart picture ({r})."
                from .helpers import helper_vision
                with open(path, "rb") as fh:
                    img = fh.read()
                st = br.status() or {}
                return helper_vision(ctx, question or (
                    f"This is the user's MetaTrader 5 chart ({st.get('symbol')} {st.get('period')}), with any lines "
                    "and zones Junior drew. Describe what the chart shows like a professional trader: trend, "
                    "structure, key levels, patterns, and whether price respects the drawn levels."), img)
            # setup: top-down read -> strategy -> plan (+ drawn on the chart when the helper runs)
            from .strategy import LADDER, plan, read_tf
            st = br.status() or {}
            sym = _symbol(mt5, symbol or st.get("symbol", "") or "XAUUSD")
            ent = tf_in if tf_in in LADDER else (st.get("period") if st.get("period") in LADDER else "H1")
            names = LADDER[ent]
            info, tick = mt5.symbol_info(sym), mt5.symbol_info_tick(sym)
            data = {}
            for n in dict.fromkeys(names):
                rates = mt5.copy_rates_from_pos(sym, getattr(mt5, "TIMEFRAME_" + n), 0, 400)
                if rates is None or len(rates) < 140:
                    return f"Not enough {n} price history for {sym} yet."
                data[n] = read_tf(rates, tick.bid if tick and tick.bid else None)
            text, draw = plan(sym, data, names, info.digits)
            drawn = ""
            if br.status() is not None:
                try:
                    st = br.status()
                    cmds = ["clear"]
                    if st.get("symbol") != sym or st.get("period") != ent:
                        br.send([f"chart|{sym}|{ent}"])
                        import time as _t
                        _t.sleep(1.5)   # the chart reloads with the new symbol/timeframe
                    r = br.send(cmds + draw, timeout=8)
                    drawn = f"\n(Drawn on your MT5 chart {sym} {ent}: {r}.)"
                    _focus_terminal()
                except Exception as e:
                    drawn = f"\n(Couldn't draw on the chart: {e})"
            else:
                drawn = "\n(" + br.ATTACH_HELP + ")"
            return (text + drawn + f"\nAccount: {_mode(mt5, mt5.account_info())}. This is analysis only: no "
                    f"order was placed.")
    if action == "chart":
        from .browser import browser
        tv = tv_symbol or symbol
        browser(ctx, "open", url=f"https://www.tradingview.com/chart/?symbol={tv}&interval={interval}")
        import time
        time.sleep(4)  # let the chart draw
        return browser(ctx, "look", question=question or (
            f"This is a TradingView chart of {tv} ({interval}). Analyse it like a professional trader: trend, "
            f"market structure, key support/resistance, patterns, indicators shown, and what a sensible plan "
            f"would be (entry, stop, target) or whether to stay out."))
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
        sym = _symbol(mt5, symbol) if symbol else ""
        if not sym:
            return "Which symbol?"
        info, tick = mt5.symbol_info(sym), mt5.symbol_info_tick(sym)
        if action == "quote":
            return (f"{sym}: bid {tick.bid} ask {tick.ask} spread {round((tick.ask - tick.bid) / info.point)} points, "
                    f"time {datetime.datetime.fromtimestamp(tick.time):%H:%M:%S}")
        if action == "analyse":
            tfs = [t.strip().upper() for t in timeframes.split(",") if t.strip().upper() in TF_NAMES] or ["H4", "H1"]
            out = [f"{sym} ({info.description}) - bid {tick.bid} ask {tick.ask}, spread "
                   f"{round((tick.ask - tick.bid) / info.point)} points. Account: {_mode(mt5, acc)}, balance "
                   f"{acc.balance:.2f} {acc.currency}."]
            out += [analyse_tf(mt5, sym, t) for t in tfs]
            return "\n".join(out)

        def lots_for(entry_p, stop_p, pct):
            pct = min(float(pct), max_risk)
            dist = abs(entry_p - stop_p)
            if dist <= 0:
                raise RuntimeError("the stop-loss must differ from the entry")
            money_per_lot = dist / info.trade_tick_size * info.trade_tick_value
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
                vol = lots
            else:
                vol, pct_, risk_ = lots_for(px, sl, risk_percent)
                if acc.balance <= 0 or risk_ / acc.balance * 100 > pct_ * 1.05:
                    return (f"Refused: even the smallest lot ({vol}) would risk {risk_:.2f} {acc.currency}, more than "
                            f"{pct_}% of the balance ({acc.balance:.2f}). Widen nothing - skip it or give lots "
                            "explicitly if the user insists.")
            req = {"action": act, "symbol": sym, "volume": float(vol), "type": otype, "price": px, "sl": float(sl),
                   "tp": float(tp or 0), "deviation": 20, "magic": 4721, "comment": "AAT Junior",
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
        if action in ("close", "modify"):
            pos = [p for p in (mt5.positions_get() or []) if (ticket and p.ticket == ticket) or
                   (not ticket and p.symbol == sym)]
            if not pos:
                return "No matching open position."
            done = []
            for p in pos:
                if action == "modify":
                    r = mt5.order_send({"action": mt5.TRADE_ACTION_SLTP, "position": p.ticket, "symbol": p.symbol,
                                        "sl": float(sl or p.sl), "tp": float(tp or p.tp)})
                else:
                    t = mt5.symbol_info_tick(p.symbol)
                    r = mt5.order_send({"action": mt5.TRADE_ACTION_DEAL, "position": p.ticket, "symbol": p.symbol,
                                        "volume": p.volume, "type": mt5.ORDER_TYPE_SELL if p.type == 0 else mt5.ORDER_TYPE_BUY,
                                        "price": t.bid if p.type == 0 else t.ask, "deviation": 20, "magic": 4721,
                                        "comment": "AAT Junior close", "type_filling": mt5.ORDER_FILLING_IOC})
                ok = r is not None and r.retcode == mt5.TRADE_RETCODE_DONE
                done.append(f"#{p.ticket}: {'done' if ok else 'failed - ' + str(getattr(r, 'comment', mt5.last_error()))}")
            return "; ".join(done)
    return "Unknown action."
