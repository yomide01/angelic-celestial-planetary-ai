"""Phase 2 checks on the REAL desktop (no AI models needed): the desktop tools are driven directly, the way the
executor drives them, and every outcome is verified independently.
  1. Notepad: type text, Save As into Documents through the dialog, confirm the file exists with the text.
  2. A dialog by its button names: change the text, close, answer "Don't Save" by name.
  3. A Settings toggle: switch it, read it back, put it back as it was.
  4. Windows: list across monitors, snap, restore; the trading-terminal guard.
Run:  .venv\\Scripts\\python tests\\test_desktop.py"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if "--desktop" not in sys.argv:      # it opens, moves and closes real windows: never while someone is working
    print("skipped: this suite uses the real desktop. Run it with --desktop when nobody is using the laptop.")
    sys.exit(0)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_desktop_test_")

from jarvis import tools as toolreg  # noqa: E402
from jarvis.config import load_config  # noqa: E402
from jarvis.env import desktop  # noqa: E402
from jarvis.memory import Memory  # noqa: E402
from jarvis.config import DATA  # noqa: E402
from jarvis.tools import ToolContext  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok  " if ok else "  FAIL ") + name + (f"   ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


toolreg.load_builtin_tools()
cfg = load_config()
asked = []
ctx = ToolContext(cfg=cfg, memory=Memory(DATA / "m.db"), confirm=lambda q: asked.append(q) or True)
run = lambda _tool, **a: toolreg.run_tool(_tool, a, ctx)  # noqa: E731


def ref_of(tree: str, pattern: str) -> int | None:
    m = re.search(r"\[(\d+)\][^\n]*" + pattern, tree, re.I)
    return int(m.group(1)) if m else None


print("1. Notepad: type, Save As, verify the file")
out_file = Path.home() / "Documents" / f"junior_desktop_test_{os.getpid()}.txt"
out_file.unlink(missing_ok=True)
np = subprocess.Popen(["notepad.exe"])
print("  ", run("ui_wait", window="Notepad", seconds=10))
tree = run("ui_tree", window="Notepad")
edit = ref_of(tree, r"(Edit|Document)")
check("Notepad's text area found by type", edit is not None, tree[:600])
res = run("ui_act", ref=edit, action="type", value="Hello from Junior's desktop test.\nSecond line.")
check("typing verified by reading the text back", "Hello from Junior's desktop test." in res and "Second line." in res,
      res)
title_dirty = desktop.find_window("Notepad").title
check("window title shows unsaved changes", title_dirty.startswith("*") or "Untitled" in title_dirty, title_dirty)
menu = ref_of(run("ui_tree", window="Notepad", find="File"), r"MenuItem \"File\"")
check("File menu found", menu is not None)
run("ui_act", ref=menu, action="click")
time.sleep(0.5)
sa = ref_of(run("ui_tree", window="Notepad", find="Save As"), r"\"Save As")
check("Save As menu item found", sa is not None)
run("ui_act", ref=sa, action="click")
print("  ", run("ui_wait", window="Save As", seconds=10))
dlg = run("ui_tree", window="Save As", find="File name")
name_box = ref_of(dlg, r"(Edit|ComboBox)[^\n]*File name")
check("File name box found by name", name_box is not None, dlg[:800])
res = run("ui_act", ref=name_box, action="set_value", value=str(out_file))
check("file name set and read back", out_file.name in res, res)
save_btn = ref_of(run("ui_tree", window="Save As", find="Save"), r"Button \"Save\"")
check("Save button found by name", save_btn is not None)
res = run("ui_act", ref=save_btn, action="click")
time.sleep(1.0)
check("the file exists with the typed text", out_file.exists() and "Second line." in out_file.read_text(
    encoding="utf-8", errors="replace"), res)
check("title no longer shows unsaved changes", out_file.stem in desktop.find_window("Notepad").title)

print("2. A dialog by its button names")
tree = run("ui_tree", window="Notepad")
edit = ref_of(tree, r"(Edit|Document)")
res = run("ui_act", ref=edit, action="type", value=" more")
check("second typing verified", "more" in res and "(changed)" in res, res)
res = run("windows", action="close", window=out_file.stem)
check("closing asks to save (dialog)", "still open" in res, res)
dlg = run("ui_tree", window="Notepad", find="Save")
dont = ref_of(dlg, r"Button \"Do(n'|n’)t Save")
check("\"Don't Save\" found by name", dont is not None, dlg[:600])
run("ui_act", ref=dont, action="click")
time.sleep(1.0)
gone = not any(out_file.stem in w.title for w in desktop.windows())
check("Notepad closed without saving the extra text", gone and " more" not in out_file.read_text(encoding="utf-8"))
out_file.unlink(missing_ok=True)
if np.poll() is None:
    np.kill()

print("3. A Settings toggle (Clipboard history), switched and put back")
os.startfile("ms-settings:clipboard")
print("  ", run("ui_wait", window="Settings", name="Clipboard history", seconds=15))
time.sleep(1.5)
tree = run("ui_tree", window="Settings", find="Clipboard history")
tog = ref_of(tree, r"(Button|CheckBox)[^\n]*\((on|off)")
check("the toggle and its state are readable", tog is not None, tree[:800])
if tog:
    was_on = bool(re.search(rf"\[{tog}\][^\n]*\(on", tree))
    res = run("ui_act", ref=tog, action="off" if was_on else "on")
    now_on = "(on" in res.split("After:")[1] if "After:" in res else None
    check("switched, and the read-back shows the new state", now_on is (not was_on), res)
    reg = subprocess.run(["reg", "query", r"HKCU\Software\Microsoft\Clipboard", "/v", "EnableClipboardHistory"],
                         capture_output=True, text=True).stdout
    reg_on = "0x1" in reg
    check("Windows itself agrees (registry)", reg_on is (not was_on), reg.strip()[-40:])
    res = run("ui_act", ref=tog, action="on" if was_on else "off")
    check("put back as it was", ("(on" in res.split("After:")[1]) is was_on, res)
run("windows", action="close", window="Settings")

print("4. Windows and monitors")
lst = run("windows", action="list")
check("windows listed with monitors", "monitor" in lst and "Windows (front first)" in lst, lst[:300])
calc = subprocess.Popen(["notepad.exe"])
run("ui_wait", window="Notepad", seconds=10)
res = run("windows", action="snap_left", window="Notepad")
w = desktop.find_window("Notepad")
m = desktop.monitors()[w.monitor - 1]
check("snapped to the left half", abs((w.rect[2] - w.rect[0]) - (m[2] - m[0]) // 2) < 40 and abs(w.rect[0] - m[0]) < 20,
      f"{w.rect} on {m}")
res = run("windows", action="minimize", window="Notepad")
check("minimised (verified)", "minimised" in res, res)
run("windows", action="close", window="Notepad")
time.sleep(0.5)
if calc.poll() is None:
    calc.kill()
fake = desktop.Win(0, "MetaTrader 5", "terminal64.exe", 0, (0, 0, 1, 1), False, False, False)
try:
    desktop.trading_guard(fake)
    check("trading terminal refused", False)
except desktop.DesktopError as e:
    check("trading terminal refused", "real money" in str(e))
check("risky button click asks first", toolreg.TOOLS["ui_act"].confirm is not None)

print()
print("All checks passed." if not FAILS else f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
sys.exit(1 if FAILS else 0)
