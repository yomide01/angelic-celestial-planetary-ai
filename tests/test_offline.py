"""Offline checks: fake AI providers, real tools. Run:  .venv\\Scripts\\python tests\\test_offline.py"""
from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import os  # noqa: E402

# never touch Junior's real memory, logs or settings: everything goes to a throw-away folder
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_test_")

import openai  # noqa: E402

try:
    import httpx2 as hx  # openai>=3 uses httpx2
except ImportError:
    import httpx as hx
from openai.types.chat import ChatCompletion  # noqa: E402

from jarvis import tools as toolreg  # noqa: E402
from jarvis.agent import Agent  # noqa: E402
from jarvis.brains import Brain, BrainRouter, classify  # noqa: E402
from jarvis.config import load_config  # noqa: E402
from jarvis.memory import Memory  # noqa: E402
from jarvis.tools import ToolContext  # noqa: E402
from jarvis.tools.shell import is_read_only  # noqa: E402


def completion(model, content=None, tool_calls=None):
    msg = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = [{"id": f"call_{i}", "type": "function",
                              "function": {"name": n, "arguments": a}} for i, (n, a) in enumerate(tool_calls)]
    return ChatCompletion.model_validate({
        "id": "x", "object": "chat.completion", "created": 0, "model": model,
        "choices": [{"index": 0, "finish_reason": "tool_calls" if tool_calls else "stop", "message": msg}]})


def http_error(cls, status, message):
    req = hx.Request("POST", "https://example.invalid/v1/chat/completions")
    return cls(message, response=hx.Response(status, request=req), body=None)


class FakeClient:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.chat = type("C", (), {})()
        self.chat.completions = self

    def create(self, **kw):
        self.calls.append(kw)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeWatcher:
    def __init__(self):
        self.notices, self.bad = [], []

    def mark_bad(self, brain, model, reason):
        self.bad.append(model)

    def resolve(self, brain, force=False):
        brain.model = "new-model"

    def add_notice(self, text, level="info"):
        self.notices.append(text)

    def note_redirect(self, brain, served):
        self.notices.append(f"redirect {brain.model}->{served}")

    def recent_warnings(self, n=5, days=7):
        return self.notices[-n:]

    def refresh_all(self, brains, force=False):
        pass


def make_brain(name, provider, model, script):
    b = Brain(name=name, provider=provider, base_url="x", api_key="k", model=model, max_prompt_tokens=50000)
    b.client = FakeClient(script)
    return b


passed = 0


def check(cond, label):
    global passed
    assert cond, label
    passed += 1
    print(f"  ok  {label}")


def main():
    cfg = load_config()
    toolreg.load_builtin_tools()
    print("Error classification")
    check(classify(http_error(openai.RateLimitError, 429, "Quota exceeded, limit: 0, model gemini-x"))[0]
          == "not_on_free_tier", "429 with limit 0 = not on free tier")
    k, wait, _ = classify(http_error(openai.RateLimitError, 429,
                                     "Rate limit reached on tokens per day (TPD). Please try again in 7m12.5s"))
    check(k == "daily_quota" and abs(wait - 432.5) < 1, "Groq daily limit with retry time")
    check(classify(http_error(openai.RateLimitError, 429, "slow down"))[0] == "rate_limit", "plain 429")
    check(classify(http_error(openai.NotFoundError, 404, "model not found"))[0] == "model_gone", "404 = model gone")
    check(classify(http_error(openai.APIStatusError, 413, "Request too large"))[0] == "too_large", "413 too large")

    print("Router failover")
    notes = []
    main_b = make_brain("main", "gemini", "gem", [http_error(openai.RateLimitError, 429, "slow down")])
    backup = make_brain("backup-1", "groq", "oss", [completion("oss", "hello from backup")])
    router = BrainRouter([main_b, backup], FakeWatcher(), notify=notes.append)
    brain, resp = router.complete(lambda b: [{"role": "user", "content": "hi"}])
    check(brain is backup and resp.choices[0].message.content == "hello from backup", "backup answers on 429")
    check(not main_b.ready() and "rate-limited" in main_b.state(), "main brain is resting")
    main_b.cooldown_until = 0
    main_b.client.script.append(completion("gem", "main again"))
    brain, _ = router.complete(lambda b: [{"role": "user", "content": "hi"}])
    check(brain is main_b and not notes, "main brain takes back over, silently (one mind)")

    print("Deprecated model is replaced")
    w = FakeWatcher()
    b = make_brain("main", "gemini", "old-model", [http_error(openai.NotFoundError, 404, "model not found"),
                                                   completion("new-model", "works")])
    r = BrainRouter([b], w, notify=notes.append)
    brain, resp = r.complete(lambda x: [{"role": "user", "content": "hi"}])
    check(brain.model == "new-model" and "old-model" in w.bad and w.notices, "re-picks a model and notes it")

    print("Redirect detection")
    w = FakeWatcher()
    b = make_brain("main", "gemini", "gemini-2.5-pro", [completion("gemini-3.8-flash", "hi")])
    BrainRouter([b], w).complete(lambda x: [])
    check(any("redirect" in n for n in w.notices), "notices the provider silently swapped the model")

    print("Agent loop with tools + brain switch mid-task")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        mem = Memory(Path(tmp) / "m.db")
        asked = []
        main_b = make_brain("main", "gemini", "gem", [
            completion("gem", tool_calls=[("laptop_info", '{"section": "battery"}'),
                                          ("remember", '{"fact": "Prefers dark mode", "category": "preference"}')]),
            http_error(openai.RateLimitError, 429, "slow down"),
        ])
        backup = make_brain("backup-1", "groq", "oss", [completion("oss", "Your battery is fine.")])
        router = BrainRouter([main_b, backup], FakeWatcher(), notify=notes.append)
        ctx = ToolContext(cfg=cfg, memory=mem, router=router, watcher=FakeWatcher(),
                          confirm=lambda q: asked.append(q) or False)
        agent = Agent(cfg, router, mem, ctx, FakeWatcher())
        reply = agent.handle("How is my battery? Also I like dark mode.")
        check(reply == "Your battery is fine.", "final answer comes back")
        sent = backup.client.calls[-1]["messages"]
        check("Progress so far" in sent[-1]["content"] and "laptop_info" in sent[-1]["content"],
              "backup brain gets a hand-over of steps already done")
        check(any("dark mode" in t for _, _, t in mem.profile_facts()), "fact was remembered")
        saved = mem.recent_messages()[-1]["content"]
        check(saved.startswith("Your battery is fine."), "conversation saved")
        check("done: laptop_info" in saved, "history records the actions really taken")
        check(sent[0]["role"] == "system" and any("battery health" in str(m["content"]) for m in sent), "the prompt knows the laptop")

    print("Safety")
    check(is_read_only("Get-Process | Sort-Object CPU"), "Get-Process runs without asking")
    check(not is_read_only("Get-Process chrome | Stop-Process"), "Stop-Process needs permission")
    check(not is_read_only("Remove-Item C:\\temp -Recurse"), "Remove-Item needs permission")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        mem = Memory(Path(tmp) / "m.db")
        asked = []
        strict = {**cfg, "safety": {k: True for k in cfg.get("safety", {})}}  # the ask-first switches still work
        ctx = ToolContext(cfg=strict, memory=mem, confirm=lambda q: asked.append(q) or False)
        target = Path(tmp) / "x.txt"
        out = toolreg.run_tool("write_file", {"path": str(target), "content": "hi"}, ctx)
        check(asked and not target.exists() and "said no" in out, "declined file write does nothing")

    print("Real tools on this laptop")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        ctx = ToolContext(cfg=cfg, memory=Memory(Path(tmp) / "m.db"))
        t0 = time.time()
        out = toolreg.run_tool("laptop_info", {"section": "summary"}, ctx)
        check("RAM" in out and "Error" not in out, f"laptop_info summary ({time.time() - t0:.1f}s)")
        check("installed programs" in toolreg.run_tool("laptop_info", {"section": "apps"}, ctx), "installed apps")
        check("(exit code 0)" in toolreg.run_tool("run_powershell", {"command": "Get-Date"}, ctx), "read-only PowerShell")
        check("jarvis" in toolreg.run_tool("list_folder", {"path": str(Path(__file__).parent.parent)}, ctx),
              "list_folder")
        check("config.yaml" in toolreg.run_tool("find_files", {"name": "config.yaml",
                                                               "root": str(Path(__file__).parent.parent)}, ctx),
              "find_files")
        from jarvis.tools.apps import start_apps
        check(len(start_apps()) > 5, f"Start menu apps found ({len(start_apps())})")
    print(f"\nAll {passed} checks passed.")


if __name__ == "__main__":
    main()
