"""The offline brain run by Ollama (ollama.com), for owners who chose that at the setup. It is used exactly like local_brain.py's own engine: the
same short list of actions, the same answers by rule; only the thinking happens in Ollama, with any model that is installed there."""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import httpx

from . import local_tools
from .local_brain import LocalBrain, LocalUnavailable

log = logging.getLogger("angelic.local")
URL = "http://127.0.0.1:11434"


def program() -> str | None:
    there = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    return str(there) if there.is_file() else shutil.which("ollama")


def awake() -> bool:
    try:
        return httpx.get(f"{URL}/api/version", timeout=1.5, trust_env=False).status_code == 200
    except httpx.HTTPError:
        return False


def wake(wait: float = 25) -> bool:
    """Ollama's service, started when it isn't running."""
    if awake():
        return True
    exe = program()
    if not exe:
        return False
    from .core.redact import without_keys
    subprocess.Popen([exe, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=without_keys(), creationflags=0x08000000)
    end = time.time() + wait
    while time.time() < end:
        if awake():
            return True
        time.sleep(0.4)
    return False


def models() -> list[str]:
    try:
        return [m["name"] for m in httpx.get(f"{URL}/api/tags", timeout=5, trust_env=False).json().get("models", [])]
    except (httpx.HTTPError, ValueError, KeyError):
        return []


class OllamaBrain(LocalBrain):
    def __init__(self, cfg: dict):
        super().__init__(cfg)
        c = cfg.get("local_brain") or {}
        self.name = str(c.get("ollama_model") or "qwen3.5:4b")
        self.brain.provider, self.brain.model, self.brain.base_url = "ollama", self.name, URL
        self._there: tuple[float, bool] = (0.0, False)
        self._loaded = False

    @property
    def installed(self) -> bool:
        if time.time() - self._there[0] > 60:
            self._there = time.time(), self.enabled and program() is not None
        return self._there[1]

    @property
    def running(self) -> bool:
        return self._loaded and time.time() < self.stop_at

    def start(self, cancel: threading.Event | None = None):
        ok, why = self.fits()
        if not ok:
            raise LocalUnavailable(f"my offline side can't start: {why}")
        if not wake():
            raise LocalUnavailable("Ollama didn't start")
        if self.name not in models() and f"{self.name}:latest" not in models():
            raise LocalUnavailable(f"the model {self.name} isn't in Ollama yet: run \"ollama pull {self.name}\"")
        self._loaded, self.stop_at = True, time.time() + self.idle

    def stop(self):
        if self._loaded:
            self._loaded = False
            try:
                httpx.post(f"{URL}/api/generate", json={"model": self.name, "keep_alive": 0}, timeout=5, trust_env=False)
            except httpx.HTTPError:
                pass

    def is_warm(self, system: str, tools: list) -> bool:
        return True

    def prepare(self, system: str, tools: list):
        pass

    def _said(self, m: dict) -> dict:
        """One message as plain text: these models write their calls as lines (local_tools), whatever their own format is."""
        c = m["content"] if isinstance(m.get("content"), str) else json.dumps(m.get("content"), ensure_ascii=False) if m.get("content") else ""
        if m["role"] == "tool":
            return {"role": "user", "content": f"<tool_response>\n{c}\n</tool_response>"}
        if m["role"] == "assistant" and m.get("tool_calls"):
            first = self._wrote.get(m["tool_calls"][0]["id"])
            c = first if isinstance(first, str) else "\n".join(f"@{x['function']['name']}({x['function']['arguments']})" for x in m["tool_calls"])
        return {"role": m["role"], "content": c}

    def _chat(self, body: dict, cancel: threading.Event | None) -> str:
        text = ""
        with httpx.stream("POST", f"{URL}/api/chat", json=body, timeout=httpx.Timeout(600, connect=10), trust_env=False) as r:
            if r.status_code != 200:
                raise RuntimeError(r.read().decode("utf-8", "replace")[:300])
            for row in r.iter_lines():
                if cancel is not None and cancel.is_set():
                    raise LocalUnavailable("I stopped")
                if row:
                    text += (json.loads(row).get("message") or {}).get("content") or ""
                    if self.on_text is not None:
                        self.on_text(text)
        return text.strip()

    def complete(self, messages: list, tools: list | None, max_tokens: int | None = None, cancel: threading.Event | None = None, on_text=None):
        ask = messages[-1].get("ask") if messages else None
        if ask and tools:
            quick = self._at_once(ask, tools)
            if quick is not None:
                return quick
        system = messages[0]["content"] if messages and messages[0]["role"] == "system" else ""
        extra = list(next((m["more"] for m in reversed(messages) if m.get("more")), []))
        with self._lock:
            self.busy, self.on_text = True, on_text
            try:
                self.start(cancel)
                talk = [{"role": "system", "content": self._instructions(system, tools)}] + [self._said(m) for m in (messages[1:] if system else messages)]
                body = {"model": self.name, "messages": talk, "stream": True, "think": False, "keep_alive": f"{int(self.idle)}s",
                        "options": {"temperature": 0, "num_ctx": self.context, "num_predict": max_tokens or self.brain.max_output_tokens}}
                t0 = time.time()
                try:
                    text = self._chat(body, cancel)
                except RuntimeError as e:
                    if "think" not in str(e):
                        raise
                    body.pop("think")                         # a model that knows no such switch
                    text = self._chat(body, cancel)
                for _ in range(2):                            # it looked for another action: show what there is, and let it go on
                    asked = [a["words"] for n, a in local_tools.parse(text, tools) if n == "more_tools"] if tools else []
                    if not asked:
                        break
                    from .net import net
                    extra += [n for n in local_tools.look_up(" ".join(asked), net.state is not False) if n not in extra]
                    shown = local_tools.also(extra) or "There is no action for that."
                    talk += [{"role": "assistant", "content": text}, {"role": "user", "content": f"<tool_response>\n{shown}\n</tool_response>"}]
                    text = self._chat(body, cancel)
                calls = [c for c in local_tools.parse(text, tools, extra) if c[0] != "more_tools"] if tools else []
                log.info("Ollama (%s) answered in %.1fs", self.name, time.time() - t0)
                return self._reply(text, calls, text)
            except LocalUnavailable:
                raise
            except Exception as e:
                log.warning("Ollama failed: %s", str(e)[:300])
                raise LocalUnavailable("my offline mode had a problem. Please ask me again") from e
            finally:
                self.busy, self.stop_at = False, time.time() + self.idle


def build(cfg: dict) -> LocalBrain:
    """The offline brain this owner chose."""
    return OllamaBrain(cfg) if (cfg.get("local_brain") or {}).get("engine") == "ollama" else LocalBrain(cfg)
