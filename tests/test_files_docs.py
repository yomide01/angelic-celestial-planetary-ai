"""Office files, file tools, web page reading and closing apps politely. Works in a temporary folder; opens and closes
one Notepad of its own.   Run:  .venv\\Scripts\\python tests\\test_files_docs.py"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_docs_test_")

from jarvis import tools as toolreg  # noqa: E402
from jarvis.config import DATA, load_config  # noqa: E402
from jarvis.memory import Memory  # noqa: E402
from jarvis.tools import ToolContext  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok  " if ok else "  FAIL ") + name + (f"   ({str(detail)[:500]})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


toolreg.load_builtin_tools()
ctx = ToolContext(cfg=load_config(), memory=Memory(DATA / "m.db"), confirm=lambda q: True)
T = Path(tempfile.mkdtemp(prefix="junior_docs_"))


def run(tool, **a):
    return toolreg.run_tool(tool, a, ctx)


MD = """Intro with **bold**, *italic* and `code`, naira \u20a65,000.

## Costs
- First point
  - Sub point
1. One
2. Two

| Item | Cost |
|---|---|
| Rent | 500 |
| Food | 1,200 |

---

# Next page
Closing words.
Notes: say thanks"""

print("documents")
for ext in ("docx", "pdf", "pptx"):
    out = run("make_document", path=str(T / f"report.{ext}"), title="My Report", content=MD)
    check(f"{ext} created", out.startswith("Created"), out)
    text = run("read_file", path=str(T / f"report.{ext}"))
    check(f"{ext} reads back: title, bold text, table, bullets",
          all(w in text for w in ("My Report", "bold", "Rent", "Sub point")) and "**" not in text, text)
check("the naira sign survives in the PDF", "\u20a6" in run("read_file", path=str(T / "report.pdf")))
check("speaker notes are kept", "say thanks" in run("read_file", path=str(T / "report.pptx")))
out = run("make_document", path=str(T / "budget.xlsx"), sheets=[
    {"name": "Budget", "rows": [["Item", "Cost"], ["Rent", "500"], ["Food", 1200.5], ["Phone", "08031234567"],
                                ["Total", "=SUM(B2:B3)"]]}])
check("xlsx created", out.startswith("Created"), out)
from openpyxl import load_workbook  # noqa: E402
ws = load_workbook(T / "budget.xlsx")["Budget"]
check("typed numbers are real numbers, phone numbers stay text", ws["B2"].value == 500 and ws["B4"].value == "08031234567")
check("formulas are kept", ws["B5"].value == "=SUM(B2:B3)")
out = run("make_document", path=str(T / "report.docx"), content="# Second")
check("an existing file is never replaced silently", "report (2).docx" in out, out)

print("files")
(T / "a").mkdir()
run("write_file", path=str(T / "a" / "one.txt"), content="line1\r\nline2\r\n")
check("line endings are written as given", (T / "a" / "one.txt").read_bytes() == b"line1\r\nline2\r\n")
out = run("copy_path", source=str(T / "a" / "one.txt"), destination=str(T / "a"))
check("a copy gets its own name", (T / "a" / "one (2).txt").exists(), out)
(T / "b.txt").write_text("other")
out = run("move_path", source=str(T / "b.txt"), destination=str(T / "a" / "one.txt"))
check("moving never replaces another file", out.startswith("Not run") and (T / "b.txt").exists(), out)
out = run("scan_folder", path=str(T / "a"), what="duplicates")
check("identical files are found", "1 sets" in out and "one (2).txt" in out, out)
check("biggest files listed", "report" in run("scan_folder", path=str(T), what="biggest"))
out = run("zip_files", action="zip", source=str(T / "a"))
check("folder zipped", (T / "a.zip").exists() and len(zipfile.ZipFile(T / "a.zip").namelist()) == 2, out)
out = run("zip_files", action="unzip", source=str(T / "a.zip"))
check("unzipped next to it without overwriting", (T / "a (2)" / "a" / "one.txt").exists(), out)

print("web pages")
from jarvis.tools.web import _readable  # noqa: E402
html = ("<html><head><title>T</title></head><body><nav>Home Shop Login</nav><article><h1>Big news</h1>" +
        "".join(f"<p>Paragraph {i} says something of real substance about the story at hand, at length.</p>" for i in range(8))
        + "</article><footer>Cookie policy</footer></body></html>")
title, text = _readable(html, "https://example.com/x")
check("the article is kept, menus are not", "Paragraph 7" in text and "Home Shop" not in text and title == "T", text)

print("closing apps politely")
import ctypes  # noqa: E402
import subprocess  # noqa: E402

from jarvis.tools import apps  # noqa: E402
if apps.running("notepad"):
    print("  --  Notepad is already open: left alone, skipped")
else:
    p = subprocess.Popen(["notepad.exe"])
    time.sleep(1.5)
    own = apps._own_tree
    apps._own_tree = lambda: own() - {p.pid}          # started by this test, so it counts as "mine" otherwise
    hwnd = next((h for h, pid, _ in apps._top_windows() if pid == p.pid), 0)
    edit = ctypes.windll.user32.FindWindowExW(hwnd, 0, "Edit", None)
    for ch in "unsaved":
        ctypes.windll.user32.PostMessageW(edit, 0x0102, ord(ch), 0)
    time.sleep(0.5)
    out = run("close_app", name="notepad")
    check("unsaved work: Notepad asks, nothing is lost", "still open" in out and p.poll() is None, out)
    out = run("close_app", name="notepad", force=True)
    check("force closes it", out.startswith("Forced") and p.poll() is not None, out)

print()
print("All checks passed." if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
