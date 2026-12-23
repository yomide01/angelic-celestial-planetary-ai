"""Phase 7 checks: analysis is separate from execution, execution is off unless the user switched it on, every
order asks, and the analyst's discover / report work. NEVER places a trade: with execution on, the fake user
always answers "no", and MetaTrader is replaced by a stub that fails the test if order_send is ever called.
The report part reads the real MT5 (read-only) if it's running, else it's skipped.
Run:  .venv\\Scripts\\python tests\\test_trading.py"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_trade_test_")

from test_offline import FakeWatcher  # noqa: E402

from jarvis import tools as toolreg  # noqa: E402
from jarvis.config import DATA, load_config  # noqa: E402
from jarvis.memory import Memory  # noqa: E402
from jarvis.tools import ToolContext  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok  " if ok else "  FAIL ") + name + (f"   ({str(detail)[:400]})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


toolreg.load_builtin_tools()
from jarvis.tools import trading  # noqa: E402

cfg = load_config()
cfg["policy"] = {"ask_for": ["destructive", "external", "financial"]}
asked = []
ctx = ToolContext(cfg=cfg, memory=Memory(DATA / "tmem.db"), router=None, watcher=FakeWatcher(),
                  confirm=lambda q: asked.append(q) or False)       # the user always says NO


def run(tool, **a):
    return toolreg.run_tool(tool, a, ctx)


print("analysis and execution are separate")
m = toolreg.TOOLS["market"].parameters["properties"]["action"]["enum"]
check("the analysis tool has no order actions", not set(m) & {"order", "close", "modify"}, m)
res = run("market", action="order", symbol="XAUUSD", side="buy", sl=1)
check("asking the analysis tool to trade is refused", res.startswith("Error") or "Not run" in res, res)
check("the shipped setting is off", trading.execution_mode(load_config()) == "off")

print("execution off (the default)")
real_send = []


class StubMT5:     # stands in for MetaTrader: any order_send is a test failure
    ACCOUNT_TRADE_MODE_DEMO, ACCOUNT_TRADE_MODE_CONTEST, ACCOUNT_TRADE_MODE_REAL = 0, 1, 2

    def __init__(self, mode):
        self.mode = mode

    def terminal_info(self):
        return object()

    def account_info(self):
        return type("A", (), {"trade_mode": self.mode, "balance": 1000, "currency": "USD"})()

    def order_send(self, req):
        real_send.append(req)
        raise AssertionError("order_send called in a test")


orig_connect = trading.connect
trading.connect = lambda c: StubMT5(StubMT5.ACCOUNT_TRADE_MODE_REAL)
cfg.setdefault("trading", {})["execution"] = "off"
asked.clear()
res = run("trade_execute", action="order", symbol="XAUUSD", side="buy", sl=1900, risk_percent=1)
check("off: refused, and it says only the user can switch it on", res.startswith("Not run") and "config.yaml" in res
      and "never change" in res, res)
check("off: nobody was even asked", not asked, asked)

print("execution 'demo' on a REAL account")
cfg["trading"]["execution"] = "demo"
res = run("trade_execute", action="order", symbol="XAUUSD", side="buy", sl=1900)
check("real-money order refused in demo mode", "REAL-money account" in res and "Not run" in res or
      "said no" in res, res)

print("execution 'live'")
cfg["trading"]["execution"] = "live"
asked.clear()
res = run("trade_execute", action="close", ticket=123)
check("every order asks first, marked REAL-MONEY", asked and asked[0].startswith("REAL-MONEY"), asked)
check("'no' means nothing is sent", "said no" in res and not real_send, res)
trading.connect = lambda c: StubMT5(StubMT5.ACCOUNT_TRADE_MODE_DEMO)
asked.clear()
res = run("trade_execute", action="modify", ticket=5, sl=1, tp=2)
check("demo orders ask too", asked and asked[0].startswith("Demo"), asked)
check("no order was ever sent", not real_send)
trading.connect = orig_connect
cfg["trading"]["execution"] = "off"

print("guards on the settings file")
from jarvis.core import policy  # noqa: E402
D = lambda n, a: policy.decide(n, a, cfg)  # noqa: E731
check("Junior can't switch execution on itself (write_file)",
      D("write_file", {"path": str(Path(__file__).resolve().parents[1] / "config.yaml"), "content": "x"}).refuse)
check("...nor through PowerShell", D("run_powershell", {"command": "(gc config.yaml) -replace 'execution: off',"
                                                                    "'execution: live' | Set-Content config.yaml"}).refuse)

print("discover")
res = run("market", action="discover")
check("lists platforms, running state and the execution switch", "running:" in res and "Order execution: OFF" in res,
      res)
print("   " + res.replace("\n", "\n   "))

print("drawing on a chart by hand: open trades, pending orders, or no answer = no dragging")
from types import SimpleNamespace as NS  # noqa: E402
from jarvis.env import trade_guard as tg  # noqa: E402
_real_mt5 = sys.modules.get("MetaTrader5")
def trades_with(**k):
    tg._pos_cache.update(t=0.0, n=None)
    sys.modules["MetaTrader5"] = NS(initialize=lambda **a: True, **k)
    return tg._open_trades()
check("nothing open: 0", trades_with(terminal_info=lambda: 1, positions_total=lambda: 0, orders_total=lambda: 0) == 0)
check("pending orders count too", trades_with(terminal_info=lambda: 1, positions_total=lambda: 0, orders_total=lambda: 2) == 2)
check("MT5 not answering = unknown, not 'none'",
      trades_with(terminal_info=lambda: None, positions_total=lambda: None, orders_total=lambda: None) is None)
tg._pos_cache.update(t=0.0, n=None)
if _real_mt5 is not None:
    sys.modules["MetaTrader5"] = _real_mt5
else:
    sys.modules.pop("MetaTrader5", None)

print("playbook, and judging an analysis afterwards")
import numpy as np  # noqa: E402
from jarvis.tools import analyst, market_fit, playbook  # noqa: E402
check("every library entry is complete", all(len(e) == 7 for e in playbook.library().values()) and len(playbook.library()) > 40)
check("it finds an entry by its short name", playbook.find("fvg")[:1] == ["Fair value gap (FVG, imbalance)"], playbook.find("fvg"))
row = {"digits": 1, "atr": 1.0, "tf": "H1", "price": 100.0, "decision": "sell", "order": "market", "entry": 100.0, "stop": 102.0,
       "targets": [97.0, 95.0], "bias": "down"}
judge = lambda h, l, c, **k: market_fit.outcome({**row, **k}, np.array(h, float), np.array(l, float), np.array(c, float), 36000)["state"]  # noqa: E731
check("a stop that was hit is a loss", judge([101, 103], [99, 100], [100, 102]) == "lost")
check("all targets hit is a win", judge([101, 99], [98, 94], [99, 95]) == "won")
check("stop and target in one candle counts as a loss", judge([103], [94], [99]) == "lost")
check("a limit that never filled is a miss", judge([100, 99], [98, 96], [99, 97], order="limit", entry=101.0) == "missed")
check("a wait is not judged too early", judge([100.5], [99.5], [100], decision="wait") == "open")

print("report (real MT5, read-only)")
import psutil  # noqa: E402
if any((p.info["name"] or "").lower() == "terminal64.exe" for p in psutil.process_iter(["name"])):
    res = run("market", action="report", symbol="XAUUSD", timeframe="H1")        # on a chart of Junior's own
    path = res.split("Report saved: ")[1].splitlines()[0] if "Report saved: " in res else ""
    check("writes a report file", path and Path(path).exists(), res)
    body = Path(path).read_text(encoding="utf-8") if path else ""
    check("it's labelled analysis only", "ANALYSIS ONLY" in body and "no order was placed" in body)
    check("it has the view and the timeframe readings", "## The view" in body and "H4:" in body and "H1:" in body, body[:500])
    check("no order was ever sent", not real_send)
    print("   " + res[:400].replace("\n", "\n   "))
else:
    print("  --  skipped (MT5 isn't running)")

print()
print("All checks passed." if not FAILS else f"{len(FAILS)} FAILED: " + ", ".join(FAILS))
os._exit(1 if FAILS else 0)
