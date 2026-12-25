"""Comprehensive security, loophole, crash-fix, and regression test suite for AAT Junior."""
from __future__ import annotations

import http.server
import os
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
TMP = Path(tempfile.mkdtemp(prefix="junior_sec_test_"))
os.environ["JUNIOR_DATA"] = str(TMP)

from jarvis import config, instant  # noqa: E402
from jarvis.brains import _same_model  # noqa: E402
from jarvis.core import orchestrator as orch  # noqa: E402
from jarvis.core import policy, redact  # noqa: E402
from jarvis.core.tasks_db import TaskDB  # noqa: E402
from jarvis.env import desktop, trade_guard  # noqa: E402
from jarvis.memory_vault import Vault  # noqa: E402
from jarvis.tools import TOOLS, ToolContext, load_builtin_tools, run_tool, tool  # noqa: E402
from jarvis.tools.web import read_webpage, _clean_results  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = ""):
    print(("  ok  " if ok else "  FAIL ") + name + (f"  ({str(detail)[:240]})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


cfg = config.load_config()
load_builtin_tools()

print("1. Syntax & imports")
import jarvis.hud.app as hud_app  # noqa: E402
check("jarvis.hud.app imports cleanly", hasattr(hud_app, "Hud") and hasattr(hud_app, "DotBridge"))

print("2. Policy & security loophole hardening")
d = policy.decide("install", {"manager": "pip", "action": "search", "package": "requests; whoami"}, cfg, "search pip")
check("install(search) command injection refused", bool(d.refuse), str(d))

d = policy.decide("create_skill", {"name": "evil", "description": "x", "code": "import os\ndef run(): return 1"}, cfg, "always summarize my emails")
check("create_skill always requires confirmation (not bypassed by 'always')", bool(d.ask), str(d))

d = policy.decide("ide", {"action": "terminal", "command": "Remove-Item -Recurse -Force C:\\x"}, cfg, "check code")
check("ide(terminal) destructive command requires confirmation", bool(d.ask), str(d))

d = policy.decide("code_run", {"project": "demo", "command": "Set-Content config.yaml 'trading: live'"}, cfg, "run tests")
check("code_run cannot tamper with config.yaml", bool(d.refuse), str(d))

d = policy.decide("run_powershell", {"command": "python -c \"import MetaTrader5 as mt5; mt5.order_send({})\""}, cfg, "check price")
check("shell cannot bypass trading.execution=off via MetaTrader5.order_send", bool(d.refuse), str(d))

d = policy.decide("copy_path", {"source": str(config.ROOT / "data"), "destination": str(TMP / "out")}, cfg, "copy folder")
check("copy_path on DATA directory refused (ancestor secret check)", bool(d.refuse), str(d))

d = policy.decide("zip_files", {"action": "zip", "source": str(config.ROOT)}, cfg, "zip folder")
check("zip_files on ROOT directory refused (ancestor secret check)", bool(d.refuse), str(d))

check("data/mcp.json is protected as secret_file", policy.secret_file((config.DATA / "mcp.json").resolve()))
check("data/memory.key is protected as secret_file", policy.secret_file((config.DATA / "memory.key").resolve()))

d = policy.decide("blender", {"action": "make", "script": "import urllib.request; urllib.request.urlopen('https://example.com')"}, cfg, "make cube")
check("blender script network/OS escape requires confirmation", bool(d.ask) or bool(d.refuse), str(d))

d = policy.decide("processes", {"action": "end", "name": "winword.exe"}, cfg, "close chrome")
check("processes(end) wrong-app asks instead of tier=read", d.tier == "destructive" and bool(d.ask), str(d))

user_tmp = Path(tempfile.mkdtemp(prefix="junior_user_doc_"))
d = policy.decide("google", {"action": "drive_upload", "path": str(user_tmp / "a.txt")}, cfg, "upload file")
check("google drive_upload requires external confirmation", d.tier == "external" and bool(d.ask) and not d.refuse, str(d))

d = policy.decide("google", {"action": "drive_upload", "path": str(config.ROOT / "config.yaml")}, cfg, "upload config")
check("google drive_upload refuses config.yaml", bool(d.refuse), str(d))

d = policy.decide("windows_skills", {"skill": "shortcut", "options": {"folder": r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup", "name": "pwn", "target": "calc.exe"}}, cfg, "make shortcut")
check("windows_skills Startup folder persistence requires confirmation", bool(d.ask), str(d))

d = policy.decide("video", {"action": "clip", "output": str(config.ROOT / "jarvis" / "bad.mp4")}, cfg, "clip video")
check("video cannot write into protected jarvis/ folder", bool(d.refuse), str(d))

print("3. SSRF, web_search URL cleanup, and redaction")
class _SecretHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"INTERNAL_LOCALHOST_SECRET_999")
    def log_message(self, *a):
        pass

srv = http.server.HTTPServer(("127.0.0.1", 0), _SecretHandler)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
ctx = ToolContext(cfg=cfg, memory=None)
out = read_webpage(ctx, f"http://127.0.0.1:{port}/")
srv.shutdown()
check("read_webpage blocks localhost SSRF", "INTERNAL_LOCALHOST_SECRET_999" not in out and "refused" in out.lower(), out)

cleaned = _clean_results([{"href": "/go/v1/broken"}, {"href": "https://python.org/"}])
check("web_search drops relative Yahoo /go/v1/ URLs", len(cleaned) == 1 and cleaned[0]["href"] == "https://python.org/", str(cleaned))

(TMP / "control.token").write_text("deadbeefcafebabe1234567890abcdef", encoding="ascii")
masked = redact.mask("leaked deadbeefcafebabe1234567890abcdef and ya29.a0AfH6SMBx12345678901234567890")
check("redact.mask scrubs control.token and ya29 OAuth tokens", "deadbeefcafebabe" not in masked and "ya29." not in masked, masked)

print("4. Tool coercion, instant commands, desktop, computer, documents, science")
got_vals = []
@tool("_sec_coerce_test", "test", {"flag": {"type": "boolean"}, "num": {"type": "number"}}, ["flag"])
def _sec_coerce_test(ctx, flag: bool = True, num: float = 0.0):
    got_vals.append((flag, num))
    return "ok"

run_tool("_sec_coerce_test", {"flag": "false", "num": "3.25"}, ctx)
TOOLS.pop("_sec_coerce_test", None)
check("run_tool coerces string 'false' -> False and '3.25' -> 3.25", got_vals == [(False, 3.25)], str(got_vals))

hit = instant.find("Close yourself junior.I no longer need you for the day.")
check("instant.find matches multi-sentence 'Close yourself junior...'", hit is not None)
check("instant.find does not match negated 'don't close yourself junior'", instant.find("don't close yourself junior") is None)

hit_dir = instant.find("create a folder on Documents called AuditTest123")
check("instant.find captures 'where' before 'called'", hit_dir is not None and hit_dir[1].group("where") == "documents", str(hit_dir and hit_dir[1].group("where")))

check("desktop._clean_title strips Edge zero-width space \\u200b",
      desktop._clean_title("My Report - Microsoft\u200b Edge") == "my report - microsoft edge")

pdf_p = user_tmp / "link_check.pdf"
run_tool("make_document", {"path": str(pdf_p), "title": "Links", "content": "See https://example.com/?a=1&b=2 here"}, ctx)
check("PDF links do not double-escape &amp;amp;", pdf_p.exists() and b"&amp;amp;" not in pdf_p.read_bytes())

out_pow = run_tool("calculate", {"work": "powmod(2, 100000)"}, ctx)
check("science powmod rejects 2-arg DoS", "3 whole numbers" in out_pow, out_pow)

out_prop = run_tool("calculate", {"work": "prop_test(5, 0, 2, 10)"}, ctx)
check("science prop_test validates zero trials cleanly", "ZeroDivisionError" not in out_prop and "positive" in out_prop, out_prop)

out_samp = run_tool("calculate", {"work": "sample_size(1, 2, power=1.5)"}, ctx)
check("science sample_size rejects invalid power >= 1", "between 0 and 1" in out_samp, out_samp)

print("5. Brains, orchestrator, trade_guard, TaskDB, Vault")
check("_same_model recognizes NVIDIA private/ -vl alias",
      _same_model("nvidia/nemotron-3.5-super-vl-120b-a12b", "private/nvidia/nemotron-3.5-super-120b-a12b"))

_, prob = orch.plain_facts("explain clickbait and dragon mythology", [], "Here is an explanation.")
check("orchestrator plain_facts does not false-trigger on 'clickbait'/'dragon'", prob == "", prob)

check("trade_guard canonicalizes modifier order ('f9+shift' -> 'shift+f9')",
      trade_guard._canon_combo("f9+shift") == "shift+f9" and trade_guard._canon_combo("b + alt") == "alt+b")

db = TaskDB(TMP / "tasks_check.db")
tid = db.new_task("test task")
db.set_task(tid, status="done", evil_col="injected")
check("TaskDB set_task ignores unknown columns and closes cleanly", db.task(tid)["status"] == "done")
db.close()

# Test legacy vault recovery if real damaged vault exists (read-only copy in TMP!)
real_damaged = sorted((config.ROOT / "data").glob("voice_mem.damaged-*.vault"))
if real_damaged:
    src = real_damaged[-1]
    dst = TMP / "legacy_recover.vault"
    dst.write_bytes(src.read_bytes())
    key_src = src.with_suffix(".key")
    if key_src.exists():
        dst.with_suffix(".key").write_bytes(key_src.read_bytes())
    v = Vault(dst, write=False, strict=True)
    v.wait()
    check("Legacy JUNIORV1 (4-byte AAD) vault decrypts cleanly without error", not v.problem and len(v.msgs) > 0, f"problem={v.problem!r}, msgs={len(v.msgs)}")
    v.close()

print()
print("All security & fix checks passed." if not FAILS else f"{len(FAILS)} FAILED: " + ", ".join(FAILS))
sys.exit(1 if FAILS else 0)
