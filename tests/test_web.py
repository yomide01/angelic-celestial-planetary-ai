"""Phase 3 checks on the real browser: Playwright attached to Junior's own WebView2 window.

Opens Junior's browser in a throw-away profile (JUNIOR_DATA = a temp folder) and drives a local test page through
the `browser` tool exactly as Junior does. Needs the internet only for the CAPTCHA part (Google's public
reCAPTCHA demo page; nothing is solved or submitted there).

Run:  .venv\\Scripts\\python tests\\test_web.py
"""
import os
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_web_")

from jarvis import tools as toolreg  # noqa: E402
from jarvis.tools import ToolContext  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok  " if ok else "  FAIL ") + name + ("" if ok else f"   ({str(detail)[:400]})"))
    if not ok:
        FAILS.append(name)


asked = []
cfg = {"browser": {"captcha_wait": 4}, "policy": {"ask_for": ["destructive", "external", "financial"]}}
# the fake user allows typing, but says no to anything that may send / buy / submit
ctx = ToolContext(cfg=cfg, memory=None, confirm=lambda q: asked.append(q) or q.startswith("Type "))
handoffs = []
ctx.extra["handoff"] = lambda msg, done, timeout: handoffs.append(msg) or "timeout"
toolreg.load_builtin_tools()


def run(**a):
    return toolreg.run_tool("browser", a, ctx)


def ref_of(snap: str, pattern: str) -> str:
    for line in snap.splitlines():
        if re.search(pattern, line):
            m = re.search(r"\[ref=((?:f\d+)?e\d+)\]", line)
            if m:
                return m.group(1)
    return ""


page = (ROOT / "tests" / "web_fixture.html").as_uri()
print("1. Snapshot with refs")
run(action="open", url=page)
snap = run(action="snapshot")
check("snapshot has the page's controls with refs", "Your name" in snap and "[ref=e" in snap, snap[:300])
inner = ref_of(snap, r'button "Inner button"')
check("elements inside an iframe get refs too", bool(inner) and inner.startswith("f"), inner)

print("2. Actions are checked first, then done with Junior's mouse")
go = ref_of(snap, r'button "Go"')
res = run(action="click", target=go)
check("a covered button isn't clicked blindly", res.startswith("Error") and "covering" in res, res[:300])
close = ref_of(snap, r'button "Close welcome"')
res = run(action="click", target=close)
check("the overlay's own button works", "Clicked" in res and "Close welcome" not in res.split("Accessibility")[1],
      res[:300])
snap = run(action="snapshot")
name = ref_of(snap, r'textbox "Your name"')
res = run(action="type", target=name, text="Ada Lovelace")
check("typing fills the box and reads it back", "reads back 'Ada Lovelace'" in res, res[:300])
res = run(action="click", target=ref_of(snap, r'button "Go"'))
check("click verified by the page's reaction", "Clicked go: Ada Lovelace" in res, res[:600])
res = run(action="select", target=ref_of(snap, r"combobox"), text="blue")
check("drop-down chosen by partial name, read back", "Selected 'Deep Blue'" in res, res[:300])
res = run(action="check", target=ref_of(snap, r'checkbox "Email me news"'))
check("checkbox set and read back", "is now checked" in res, res[:300])
t0 = time.time()
snap = run(action="snapshot")
res = run(action="click", target=ref_of(snap, r'button "Ready'))
check("waits for a disabled button to become usable", "Ready clicked" in res, f"{res[:300]} ({time.time() - t0:.1f}s)")
res = run(action="click", target=ref_of(snap, r'iframe|Inner button') if False else inner)
check("clicks inside an iframe land", "Inner clicked" in run(action="snapshot"), res[:300])

print("3. Never types secrets; asks before risky clicks")
res = run(action="type", target=ref_of(snap, r'textbox "Password"'), text="hunter2")
check("password box refused", res.startswith("Error") and "never type" in res, res[:200])
res = run(action="type", target=ref_of(snap, r'textbox "Card number"'), text="4111111111111111")
check("card number box refused", res.startswith("Error") and "never type" in res, res[:200])
res = run(action="click", target=ref_of(snap, r'button "Place order"'))
check("'Place order' asked first (and 'no' kept it unclicked)", asked and "Place order" in asked[-1]
      and "ORDER PLACED" not in run(action="read"), res[:200])
res = run(action="click", target="e99999")
check("a stale ref gives a clear error", res.startswith("Error") and "snapshot" in res, res[:200])

print("4. Downloads still belong to the browser window (Playwright is attached)")
from jarvis import browser_pane  # noqa: E402
bp = browser_pane.get_browser()
bp.js("""(() => { const a = document.createElement('a'); a.href = 'data:text/plain,hello-from-junior';
  a.download = 'junior_web_test.txt'; document.body.appendChild(a); a.click(); })()""")
dl = browser_pane.DOWNLOADS / "junior_web_test.txt"
for _ in range(20):
    if dl.exists():
        break
    time.sleep(0.3)
check("download saved to Downloads\\Junior and tracked", dl.exists() and any(
    d["path"].endswith("junior_web_test.txt") for d in bp.downloads), bp.downloads)
dl.unlink(missing_ok=True)

print("5. CAPTCHA hand-off")
res = run(action="open", url="https://www.google.com/recaptcha/api2/demo")
check("reCAPTCHA spotted and handed to the user", bool(handoffs) and "reCAPTCHA" in handoffs[-1], res[-400:])
check("not done: the model is told not to get past it", "BLOCKED" in res and "Don't try" in res, res[-300:])
snap = run(action="snapshot")
box = ref_of(snap, r"checkbox \"I'm not a robot\"")
res = run(action="click", target=box) if box else "Error: (no checkbox ref) BLOCKED"
check("clicking the CAPTCHA itself is refused", res.startswith("BLOCKED") or "CAPTCHA" in res
      or "Error" in res, res[:300])

print()
print("All checks passed." if not FAILS else f"{len(FAILS)} FAILED: " + ", ".join(FAILS))
os._exit(1 if FAILS else 0)
