"""Guards for using a trading terminal (MetaTrader 5/4, cTrader) with the mouse and keyboard.

Angelic may open charts, change timeframes, scroll/zoom, add indicators and draw on charts by hand - that's
analysis. It must never be able to open, close or change a real trade by a stray click or key. Every pointer
action and key press in a trading terminal is checked here first. Refused:
  - anything whose name says it trades or changes trading (New Order, Buy, Sell, Close, Modify, One Click
    Trading, Algo Trading, Depth of Market, Options, Open an Account, Login, Attach...) - read from UI Automation;
  - any order/position/options/account dialog, and untitled dialogs (when in doubt, no);
  - the Toolbox panel (positions and orders: one click there can close a trade);
  - the Standard toolbar (it holds New Order and Algo Trading; use the menus, Timeframes and Line Studies);
  - the top-left corner of every chart (where the One Click Trading BUY/SELL panel sits);
  - double-clicks in Market Watch (they open a new order) and double-clicks/drags in the Navigator (that
    attaches Expert Advisors, which trade on their own);
  - dragging on a chart while positions or pending orders are open, or when that can't be checked (dragging
    their lines changes the trade);
  - keys: F9 (new order), Alt+B (depth of market), Alt+T (one-click panel), Ctrl+E (algo trading), Ctrl+O;
  - every click and nearly every key in a MetaTrader that isn't clearly in English. The names above are English, so
    in another language "Verkaufen" would look harmless. Looking, scrolling and the `market` tool still work there.
Placing orders stays with the trade_execute tool, which is off unless the user switches it on.
"""
from __future__ import annotations

import ctypes
import re
import time
from ctypes import wintypes

user32 = ctypes.windll.user32
TRADING_EXES = {"terminal64.exe": "MetaTrader 5", "terminal.exe": "MetaTrader 4", "ctrader.exe": "cTrader",
                "tradingview.exe": "TradingView", "ninjatrader.exe": "NinjaTrader", "thinkorswim.exe": "thinkorswim"}
DENY_NAME = re.compile(r"\b(new order|buy|sell|close( by| all| position)?|modify|one[- ]?click|algo ?trading|"
                       r"auto ?trading|depth of market|options|open an account|login|log in|password|deposit|"
                       r"withdraw|attach|expert|signal|subscribe|payment|trade|trading|order|position|stop loss|"
                       r"take profit|bulk|reverse)\b", re.I)
# the same in other languages, for the terminals whose menus can't be read (TradingView, cTrader ...): a second net, never the only one
DENY_FOREIGN = re.compile(r"\b(?:kaufen|verkaufen|neue order|acheter|vendre|ordres?|comprar|vender|[oó]rdene?s?|ordem|ordens|acquista(?:re)?|vendi|vendere|ordin[ei]|kup|sprzedaj|"
                          r"zlecenie|satın al|satış|emir|kopen|verkopen|beli|jual|mua|bán|lệnh|купить|покупка|продать|продажа|ордер|закрыть)\b|"
                          r"买入|卖出|買入|賣出|订单|訂單|平仓|平倉|買い|売り|注文|決済|매수|매도|주문|청산|شراء|بيع|ซื้อ|ขาย|खरीद|बेच", re.I)
ENGLISH_MENUS = {"file", "view", "charts", "tools", "help"}       # all of these on the menu bar = it is in English
LOOKING = ("scroll", "hover")
VIEW_KEYS = {"esc", "alt+tab", "left", "right", "home", "end", "pageup", "pagedown", "pgup", "pgdn"}     # they close a box or move a chart, in any language
DENY_DIALOG = re.compile(r"order|position|one[- ]?click|trade|trading|options|account|login|password|deposit|"
                         r"withdraw|depth of market|signal|market|payment|expert|algo|close|modify|confirm", re.I)
DENY_KEYS = {"f9", "alt+b", "alt+t", "ctrl+e", "ctrl+o", "shift+f9", "ctrl+f9", "f10", "shift+f10", "apps", "alt+f4"}
_MODS = {"ctrl": 0, "control": 0, "alt": 1, "shift": 2, "win": 3}
_pos_cache: dict = {"t": 0.0, "n": None}


def _canon_combo(keys: str) -> str:
    parts = [p.strip().lower() for p in (keys or "").replace(" ", "").split("+") if p.strip()]
    mods = sorted({("ctrl" if p == "control" else p) for p in parts if p in _MODS}, key=lambda k: _MODS[k])
    rest = [p for p in parts if p not in _MODS]
    return "+".join([*mods, *rest])


def _dpi_scale(h) -> float:
    try:
        dpi = user32.GetDpiForWindow(h)
        return max(1.0, float(dpi) / 96.0) if dpi else 1.0
    except Exception:
        return 1.0


def _class(h) -> str:
    b = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(h, b, 256)
    return b.value


def _title(h) -> str:
    n = user32.GetWindowTextLengthW(h)
    b = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(h, b, n + 1)
    return b.value


def _rect(h):
    r = wintypes.RECT()
    user32.GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _process(h) -> str:
    import os
    import psutil
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
    if not pid.value:
        return ""
    try:
        return psutil.Process(pid.value).name().lower()
    except Exception:
        # Fallback for elevated trading terminals via PROCESS_QUERY_LIMITED_INFORMATION
        try:
            k32 = ctypes.windll.kernel32
            ph = k32.OpenProcess(0x1000, False, pid.value)
            if ph:
                try:
                    buf = ctypes.create_unicode_buffer(520)
                    sz = wintypes.DWORD(520)
                    if k32.QueryFullProcessImageNameW(ph, 0, buf, ctypes.byref(sz)):
                        return os.path.basename(buf.value).lower()
                finally:
                    k32.CloseHandle(ph)
        except Exception:
            pass
        return ""


def _chain(h) -> list[int]:
    out = []
    while h and len(out) < 20:
        out.append(h)
        h = user32.GetParent(h)
    return out


def _uia_name(x: int, y: int) -> str:
    from . import desktop

    @desktop.on_uia_thread
    def probe():
        with desktop.uia() as auto:
            c = auto.ControlFromPoint(x, y)
            names = []
            for _ in range(3):           # the control and a couple of parents (a menu item inside a menu)
                if c is None:
                    break
                try:
                    if c.Name:
                        names.append(c.Name)
                    c = c.GetParentControl()
                except Exception:
                    break
            return " | ".join(names[:2])
    try:
        return probe() or ""
    except Exception:
        return ""


def _main_window(top) -> int:
    """The MetaTrader main window of the program this window belongs to (its boxes and menus are windows of their own). 0 = none found."""
    if _class(top).startswith("MetaQuotes::MetaTrader"):
        return int(top)
    pid, found = wintypes.DWORD(), []
    user32.GetWindowThreadProcessId(top, ctypes.byref(pid))

    def each(h, _):
        p = wintypes.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid.value and _class(h).startswith("MetaQuotes::MetaTrader"):
            found.append(int(h))
        return True
    if pid.value:
        user32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(each), 0)
    return found[0] if found else 0


def _menu_names(h) -> list[str]:
    """What is written on a window's menu bar: from Windows itself, else from UI Automation. [] = it can't be read."""
    u = ctypes.WinDLL("user32")                 # (its own copy: the shared one keeps its settings)
    u.GetMenu.restype, u.GetMenu.argtypes = wintypes.HMENU, [wintypes.HWND]
    u.GetMenuItemCount.argtypes = [wintypes.HMENU]
    u.GetMenuStringW.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.LPWSTR, ctypes.c_int, wintypes.UINT]
    names, bar = [], u.GetMenu(h)
    for i in range(max(0, u.GetMenuItemCount(bar)) if bar else 0):
        b = ctypes.create_unicode_buffer(80)
        u.GetMenuStringW(bar, i, b, 80, 0x400)  # MF_BYPOSITION
        names.append(b.value)
    names = [n.replace("&", "").split("\t")[0].strip() for n in names]
    if len([n for n in names if n]) >= 3:
        return [n for n in names if n]
    from . import desktop

    @desktop.on_uia_thread
    def probe():
        with desktop.uia() as auto:
            level = [auto.ControlFromHandle(h)]
            for _ in range(7):                  # the bar is near the top of the tree: level by level
                below = []
                for c in level:
                    try:
                        kids = c.GetChildren()
                    except Exception:
                        continue
                    if c.ControlTypeName == "MenuBarControl":
                        got = [(k.Name or "").replace("&", "").strip() for k in kids]
                        if len([n for n in got if n]) >= 3:          # (the little System menu has one)
                            return [n for n in got if n]
                    below += kids
                level = below[:400]
        return []
    try:
        return probe() or []
    except Exception:
        return []


_language: dict = {}             # main window -> (when it was looked at, its menu names, are they English?)


def _not_english(top) -> str:
    """"" when this MetaTrader is clearly in English, else why it isn't safe to click in. Unknown counts as not English."""
    main = _main_window(top)
    at, names, ok = _language.get(main, (0.0, [], False))
    if not main or not ok and time.time() - at > 5 or time.time() - at > 600:     # (changing the language takes a restart: a new window)
        names = _menu_names(main) if main else []
        ok = ENGLISH_MENUS <= {n.lower() for n in names}
        if len(_language) > 20:
            _language.clear()
        _language[main] = (time.time(), names, ok)
    if ok:
        return ""
    return ((f"its menus aren't in English ({', '.join(names[:4])})" if names else "I couldn't read its menus, so I can't tell that it is in English") +
            ", and I know the buy, sell and order buttons only by their English names. Nothing was pressed. Reading prices and analysing charts still works with "
            "the `market` tool. To let me work in it by hand, the user can choose English in its View > Languages menu and restart it.")


def _open_trades() -> int | None:
    """Open positions + pending orders (both have lines on the chart that a drag can move). None = can't tell."""
    if time.time() - _pos_cache["t"] < 5:
        return _pos_cache["n"]
    n = None
    try:
        import MetaTrader5 as mt5
        if mt5.terminal_info() is None:
            mt5.initialize(timeout=15000)       # attaches to the terminal that's already running
        positions, orders = mt5.positions_total(), mt5.orders_total()
        if mt5.terminal_info() is not None and positions is not None and orders is not None:
            n = int(positions) + int(orders)
    except Exception:
        n = None
    _pos_cache.update(t=time.time(), n=n)
    return n


def check_point(action: str, x: int, y: int) -> str | None:
    """None = fine; otherwise why it's refused (said to the model, which tells the user if it matters)."""
    h = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not h:
        return None
    top = user32.GetAncestor(h, 2) or h
    app = TRADING_EXES.get(_process(top))
    if not app:
        return None
    refuse = f"Refused in {app} (real money): "
    if app.startswith("MetaTrader") and action not in LOOKING:
        foreign = _not_english(top)
        if foreign:
            return refuse + foreign
    name = _uia_name(x, y)
    if name and (DENY_NAME.search(name) or DENY_FOREIGN.search(name)):
        return refuse + (f"that's '{name}', which places, closes or changes trades or trading settings. I only "
                         "analyse; orders go through trade_execute, which only the user can switch on.")
    top_cls, top_title = _class(top), _title(top)
    if top_cls == "#32768":                    # an open menu: fail-closed if UIA couldn't read the menu item name!
        if not name:
            return refuse + "couldn't read this menu item's label safely; refused to prevent accidental order clicks."
        return None
    if not top_cls.startswith("MetaQuotes::MetaTrader") and app in ("MetaTrader 5", "MetaTrader 4", "cTrader"):
        if not top_title or DENY_DIALOG.search(top_title):
            return refuse + (f"the '{top_title or 'untitled'}' window deals with orders, accounts or trading "
                             "settings. Close it with key esc.")
        return None
    chain = _chain(h)
    titles = [_title(c) for c in chain]
    classes = [_class(c) for c in chain]
    if any(t.startswith("Toolbox") for t in titles):
        return refuse + "the Toolbox (positions and orders) is off limits: one click there can close a trade."
    if "Standard" in titles:
        return refuse + ("the Standard toolbar holds New Order and Algo Trading. Use the menus (View, Insert, "
                         "Charts), the Timeframes and Line Studies toolbars, or keys instead.")
    if action in ("double_click", "drag", "right_click") and any(t.startswith("Navigator") for t in titles):
        return refuse + "clicking/dragging in the Navigator can attach Expert Advisors (they trade by themselves)."
    if action in ("double_click", "right_click") and any(t.startswith("Market Watch") for t in titles):
        return refuse + ("clicking in Market Watch can open a new order. Open charts through the MT5 Python/chart API instead.")
    views = [c for c, k in zip(chain, classes, strict=True) if k.startswith("AfxFrameOrView")]            # (the number in it changes from build to build)
    if views or any(re.match(r"^[A-Za-z0-9._#&+-]+,((M|H|D|W|MN)\d*|Daily|Weekly|Monthly)$", t) for t in titles):
        view = views[0] if views else chain[0]
        left, top_y, _, _ = _rect(view)
        scale = _dpi_scale(top)
        if action not in ("scroll", "hover") and x - left < int(320 * scale) and y - top_y < int(115 * scale):
            return refuse + ("that's the chart's top-left corner, where the One Click Trading BUY/SELL panel sits. "
                             "Click or draw further into the chart.")
        if action == "drag":
            n = _open_trades() if app == "MetaTrader 5" else None
            if n is None:
                return refuse + ("I can't confirm that no trades or pending orders are open, and dragging on the chart "
                                 "could move their lines.")
            if n:
                return refuse + ("the account has open positions or pending orders: dragging on the chart could move "
                                 "their price, stop-loss or take-profit lines. Draw only when none are open.")
    return None


def check_keys(keys: str = "", text: str = "") -> str | None:
    fg = user32.GetForegroundWindow()
    top = user32.GetAncestor(fg, 2) or fg
    app = TRADING_EXES.get(_process(top))
    if not app:
        return None
    combo = _canon_combo(keys)
    parts = set(combo.split("+")) if combo else set()
    if combo in DENY_KEYS or "f9" in parts or combo == "alt" or (combo.startswith("alt+") and combo not in ("alt+tab",)):
        return (f"Refused in {app} (real money): {combo} opens trading menus/dialogs (new order / depth of market / one-click "
                "panel / algo trading / options).")
    if app.startswith("MetaTrader") and (text or combo not in VIEW_KEYS):       # Enter in an order box places the order, whatever the box is called
        foreign = _not_english(top)
        if foreign:
            return f"Refused in {app} (real money): " + foreign
    title = _title(top)
    if not _class(top).startswith("MetaQuotes::MetaTrader") and app in ("MetaTrader 5", "MetaTrader 4", "cTrader") and combo != "esc":
        if not title or DENY_DIALOG.search(title):
            return (f"Refused in {app}: the '{title or 'untitled'}' window deals with orders, accounts or trading "
                    "settings - only key esc (to close it) is allowed there.")
    return None
