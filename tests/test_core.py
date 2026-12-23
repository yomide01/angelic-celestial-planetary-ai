"""Phase 0 checks: redaction, safety policy, cancellable execution, action records, test isolation.
Run:  .venv\\Scripts\\python tests\\test_core.py"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
TMP = tempfile.mkdtemp(prefix="junior_core_test_")
os.environ["JUNIOR_DATA"] = TMP
os.environ["FAKE_TEST_API_KEY"] = "zzTESTsecretVALUE123456"

from jarvis import tools as toolreg  # noqa: E402
from jarvis.config import DATA, ROOT, load_config  # noqa: E402
from jarvis.core import policy, runtime  # noqa: E402
from jarvis.core.redact import redact, redact_args  # noqa: E402
from jarvis.core.tasks_db import TaskDB  # noqa: E402
from jarvis.memory import Memory  # noqa: E402
from jarvis.tools import ToolContext, tool  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok  " if ok else "  FAIL ") + name + (f"   ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


print("isolation")
check("DATA is the temporary folder", str(DATA) == TMP, str(DATA))

print("redaction")
check("env secret value", "zzTESTsecretVALUE123456" not in redact("key=zzTESTsecretVALUE123456 ok"))
check("groq-style key", "[secret]" in redact("use gsk_" + "a" * 40))
check("google-style key", "[secret]" in redact("AIza" + "B" * 35))
check("openrouter-style key", "[secret]" in redact("sk-or-v1-" + "c" * 40))
check("spoken password", "hunter22" not in redact("my password is hunter22 thanks"))
check("password without 'is'", "hunter22" not in redact("password hunter22"))
check("ordinary words stay", redact("open my password manager and pin the tab") == "open my password manager and pin the tab")
check("pin keeps its label", redact("pin: 4455").startswith("pin: [hidden]"))
check("card number (Luhn valid)", "[card number]" in redact("card 4111 1111 1111 1111 exp"))
check("ordinary long number untouched", "12345678901234" in redact("order 12345678901234"))
check("bulky args shortened", redact_args({"content": "x" * 500})["content"] == "<500 characters>")

print("policy")
cfg = load_config()
cfg["policy"] = {"ask_for": ["destructive", "external", "financial"]}
D = lambda n, a: policy.decide(n, a, cfg)  # noqa: E731
check("read: list_folder", D("list_folder", {"path": "~"}).tier == "read")
check("read-only shell", D("run_powershell", {"command": "Get-Process | Select-Object -First 3"}).tier == "read")
d = D("run_powershell", {"command": "Remove-Item C:\\temp\\x -Recurse"})
check("destructive shell asks", d.tier == "destructive" and d.ask)
d = D("run_powershell", {"command": "winget install Git.Git"})
check("install via shell doesn't ask", not d.ask)
check("install tool doesn't ask, uninstalling unasked does", D("install", {"manager": "pip", "package": "rich"}).ask is None
      and D("install", {"action": "uninstall", "package": "rich"}).ask)
check("install search doesn't ask", D("install", {"manager": "pip", "action": "search", "package": "x"}).ask is None)
check("delete to the Recycle Bin doesn't ask", D("delete_path", {"path": "~/Desktop/x.txt"}).ask is None)
check("write in Windows refused", D("write_file", {"path": r"C:\Windows\x.txt", "content": "x"}).refuse is not None)
check("write in Junior's code refused",
      D("write_file", {"path": str(Path(__file__).parent.parent / "jarvis" / "x.py"), "content": "x"}).refuse)
check("new file outside workspace doesn't ask",
      D("write_file", {"path": str(Path(TMP) / "new.txt"), "content": "x"}).ask is None)
existing = Path(TMP) / "existing.txt"
existing.write_text("old")
check("overwrite outside workspace doesn't ask (the old one is kept)", not D("write_file", {"path": str(existing), "content": "x"}).ask)
from jarvis.tools.browser import sends  # noqa: E402  (the browser tool looks at what is really there, then asks)
_page = {"typed": False, "text": "Send", "link": False, "label": "", "written": "hi", "form": None, "host": "web.chat.test"}
check("browser Send asks", sends(_page, "click") == "Send")
check("browser 'Next page' doesn't", sends({**_page, "text": "Next page"}, "click") == "")
check("Enter in a chat box asks", sends({**_page, "typed": True, "text": "", "label": "Type a message", "kind": "", "multi": True, "area": False}, "enter") == "Send")
check("browser cookie Accept doesn't ask", D("browser", {"action": "click", "target": "Accept cookies"}).ask is None)
check("market order is financial", D("market", {"action": "order"}).tier == "financial")
check("trade_execute is financial", D("trade_execute", {"action": "close"}).tier == "financial")
check("my config.yaml is protected", D("write_file", {"path": str(ROOT / "config.yaml"), "content": "x"}).refuse)
check("...also from the shell", D("run_powershell", {"command": "Set-Content config.yaml 'x'"}).refuse)
check("...reading it is fine", not D("run_powershell", {"command": "Get-Content config.yaml"}).refuse)
check("market analyse is read", D("market", {"action": "analyse"}).tier == "read")
check("open_app just happens", D("open_app", {"name": "notepad"}).ask is None)
check("shutdown asks", D("power", {"action": "shutdown"}).ask is not None)
check("lock doesn't ask", D("power", {"action": "lock"}).ask is None)
cfg2 = dict(cfg, policy={"ask_for": []})
check("financial always asks", policy.decide("trade_execute", {}, cfg2).tier == "financial")

print("cancellable execution")
ev = threading.Event()
t0 = time.time()
threading.Timer(0.5, ev.set).start()
r = runtime.execute(lambda: (runtime.sleep(30), "never")[1], timeout=60, cancel=ev, label="slow")
check("cooperative tool stops on cancel", r.status == "cancelled" and time.time() - t0 < 2, f"{r.status} {time.time()-t0:.1f}s")
r = runtime.execute(lambda: time.sleep(5) or "late", timeout=1, cancel=None, label="hang")
check("timeout ends the wait", r.status == "timeout" and r.seconds < 2.5, f"{r.status} {r.seconds:.1f}")
from jarvis.util import run_powershell  # noqa: E402
ev = threading.Event()
marker = f"junior_cancel_test_{os.getpid()}"
threading.Timer(1.5, ev.set).start()
t0 = time.time()
r = runtime.execute(lambda: run_powershell(f"$x='{marker}'; Start-Sleep 30", timeout=60)[1], timeout=60,
                    cancel=ev, label="shell")
took = time.time() - t0
time.sleep(1.0)
import psutil  # noqa: E402
alive = [p for p in psutil.process_iter(["cmdline"]) if marker in " ".join(p.info["cmdline"] or [])]
check("shell command stopped within 2 s of cancel", took < 3.6, f"{took:.1f}s")
check("cancelled shell process really ended", not alive, f"{len(alive)} still running")
r = runtime.execute(lambda: 1 / 0, timeout=5, cancel=None, label="boom")
check("exceptions become errors", r.status == "error" and "ZeroDivisionError" in r.value)

print("run_tool: policy, audit, records")
asked = []


@tool("t_delete_thing", "test", {"path": {"type": "string"}})
def t_delete(ctx, path=""):
    return "deleted"


policy.READ_TOOLS.add("t_read_thing")


@tool("t_read_thing", "test", {"content": {"type": "string"}})
def t_read(ctx, content=""):
    return "ok " + str(len(content))


db = TaskDB()
ctx = ToolContext(cfg=cfg, memory=Memory(DATA / "memory.db"), confirm=lambda q: asked.append(q) or False)
ctx.extra["taskdb"] = db
ctx.extra["task_id"] = db.new_task("test request")
out = toolreg.run_tool("run_powershell", {"command": "Remove-Item C:\\nothing-here -Recurse"}, ctx)
check("deleting for good asked and denied", asked and "said no" in out)
out = toolreg.run_tool("write_file", {"path": r"C:\Windows\junior_test.txt", "content": "x"}, ctx)
check("protected write refused", out.startswith("Refused"))
secret_body = "password is hunter22 " + "y" * 300
out = toolreg.run_tool("t_read_thing", {"content": secret_body}, ctx)
check("read tool ran", out.startswith("ok"))
audit = (DATA / "audit.log").read_text(encoding="utf-8")
check("audit has no file content", "yyyyyyyyyy" not in audit and "hunter22" not in audit)
acts = db.actions(ctx.extra["task_id"])
check("actions recorded with status", [a["status"] for a in acts] == ["denied", "refused", "ok"], str(acts))
check("summary readable", "not allowed: run_powershell" in db.summary(ctx.extra["task_id"]))
m = Memory(DATA / "memory2.db")
m.add_message("user", "my password is hunter22")
check("memory stores redacted text", "hunter22" not in m.recent_messages(1)[0]["content"])

print()
print("All checks passed." if not FAILS else f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
sys.exit(1 if FAILS else 0)
