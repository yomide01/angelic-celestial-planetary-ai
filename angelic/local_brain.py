"""Angelic's offline brain: a small open model (Qwen3.5-4B) run on this laptop by llama.cpp.

It answers ONLY when there is no internet, or when every online model has used up its free allowance for the day
(brains.BrainRouter decides). It must never slow the laptop down:
  - nothing is loaded until it is needed, and it is unloaded again after a few idle minutes;
  - two of the four processor threads (all four for the few seconds it reads a question), at below-normal priority:
    whatever the user does comes first;
  - the model file is mapped, not copied, so Windows can take most of that memory back when other apps want it;
  - it doesn't start when memory is already short.
Reading its instructions takes this processor a minute or more, so that is done once and kept on disk; after that a cold
start takes a few seconds.

What makes it answer fast on a processor that reads 20 and writes 5 words a second: plain requests don't reach the model at
all (local_tools.direct), its tools and calls are one short line each, and nothing it has read once is read again."""
from __future__ import annotations

import concurrent.futures as cf
import ctypes
import hashlib
import itertools
import json
import logging
import os
import re
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path

import httpx
from openai.types.chat import ChatCompletion

from . import local_tools
from .brains import Brain
from .config import DATA, ROOT

log = logging.getLogger("angelic.local")
_POOL = cf.ThreadPoolExecutor(max_workers=2, thread_name_prefix="local-brain")


class LocalUnavailable(RuntimeError):
    """The offline brain can't answer; the message is meant for the user."""


class _Limits(ctypes.Structure):
    _fields_ = [("times", ctypes.c_int64 * 2), ("flags", ctypes.c_uint32), ("min_ws", ctypes.c_size_t),
                ("max_ws", ctypes.c_size_t), ("active", ctypes.c_uint32), ("affinity", ctypes.c_size_t),
                ("priority", ctypes.c_uint32), ("sched", ctypes.c_uint32), ("io", ctypes.c_uint64 * 6),
                ("memory", ctypes.c_size_t * 4)]


def _starving() -> bool:
    import psutil
    return psutil.virtual_memory().available / 1e9 < 0.4


def heaviest() -> str:
    """"Close chrome (2.1 GB)": the open program that takes the most memory. Never Windows' own parts, nor me."""
    import psutil
    mine, much = {os.getpid(), os.getppid()}, {}
    for p in psutil.process_iter(["pid", "name", "memory_info"]):
        name = re.sub(r"\.exe$", "", p.info["name"] or "", flags=re.I)
        if p.info["memory_info"] and p.info["pid"] not in mine and not re.match(r"(?:system|registry|memory compression|memcompression|svchost|dwm|explorer|msmpeng|csrss|lsass|"
                                                                                r"services|searchindexer|pythonw?|llama-server|vmmem|idle)\b", name or "system", re.I):
            much[name] = much.get(name, 0) + p.info["memory_info"].rss
    if not much:
        return "Close an app"
    name = max(much, key=much.get)
    return f"Close {name} ({much[name] / 1e9:.1f} GB)"


def _dies_with_me(proc: subprocess.Popen):
    """Tie the model's process to Angelic's: if Angelic ends in any way, even a crash, Windows ends it too.
    Returns the job handle (it must stay open)."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = ctypes.c_void_p
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    job = k.CreateJobObjectW(None, None)
    info = _Limits(flags=0x2000)               # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (job and k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
            and k.AssignProcessToJobObject(job, int(proc._handle))):
        log.warning("couldn't tie the offline brain to Angelic (error %s)", ctypes.get_last_error())
    return job


class LocalBrain:
    def __init__(self, cfg: dict):
        c = cfg.get("local_brain") or {}
        self.enabled = bool(c.get("enabled", True))
        self.exe = self._path(c.get("program", "data/local/llama/llama-server.exe"))
        self.model = self._path(c.get("model", "data/local/models/Qwen3.5-4B-Q4_K_M.gguf"))
        self.threads = int(c.get("threads", 2))
        self.reading = int(c.get("reading_threads", self.threads))
        self.context = int(c.get("context", 6144))
        self.idle = float(c.get("idle_minutes", 5)) * 60
        self.min_free = float(c.get("min_free_ram_gb", 1.8))
        self.early_free = float(c.get("load_early_free_ram_gb", 3.5))     # with this much free it is loaded before it's needed, and stays
        self.flags = [str(x) for x in c.get("flags") or []]
        self.cache = DATA / "local" / "warm"
        self.token = secrets.token_hex(16)     # only Angelic can talk to it
        self.brain = Brain(name="offline", provider="llama.cpp", base_url="http://127.0.0.1", api_key=None,
                           model=self.model.stem, max_prompt_tokens=self.context - 1100, max_output_tokens=900, local=True)
        self.proc: subprocess.Popen | None = None
        self._job = None
        self._lock = threading.RLock()
        self._warm = ""                        # which instructions the running model has read
        self._frame: dict | None = None        # the marks this model wants between the turns of a conversation
        self._ids: dict[str, list[int]] = {}   # instructions as the model's own numbers
        self._wrote: dict[str, list] = {}      # its own calls exactly as it wrote them: only then they needn't be read again
        self._found: list[str] = []            # actions it looked up for this request
        self._number = itertools.count(1)
        self._http: httpx.Client | None = None
        self.stop_at = 0.0
        self.busy = False
        self.on_text = None                    # gets the answer so far while it is being written (brains.Drafts)

    @staticmethod
    def _path(p: str) -> Path:
        q = Path(os.path.expandvars(os.path.expanduser(str(p))))
        return q if q.is_absolute() else ROOT / q

    @property
    def installed(self) -> bool:
        return self.enabled and self.exe.is_file() and self.model.is_file()

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def fits(self) -> tuple[bool, str]:
        """Can this laptop carry my offline side right now? (yes or no, the reason in plain words)"""
        import psutil
        free = psutil.virtual_memory().available / 1e9
        if self.running:
            return True, f"loaded, {free:.1f} GB of memory still free"
        if free < self.min_free:
            return False, f"only {free:.1f} GB of memory free, it needs {self.min_free:.1f}"
        return True, f"{free:.1f} GB of memory free, enough for it"

    def state(self) -> str:
        if not self.installed:
            return "not installed" if self.enabled else "switched off"
        return "loaded" if self.running else "ready (not loaded)"

    # ── the process ──
    def _url(self, path: str) -> str:
        return self.brain.base_url.removesuffix("/v1") + path

    def _post(self, path: str, body: dict, timeout: float = 900.0) -> dict:
        r = httpx.post(self._url(path), json=body, timeout=timeout, trust_env=False,
                       headers={"Authorization": f"Bearer {self.token}"})
        r.raise_for_status()
        return r.json()

    def start(self, cancel: threading.Event | None = None):
        with self._lock:
            if self.running:
                return
            import psutil
            free = psutil.virtual_memory().available / 1e9
            if free < self.min_free:
                raise LocalUnavailable(f"my offline side needs {self.min_free:.1f} GB of free memory and there is only {free:.1f}. "
                                       f"{heaviest()}, or some browser tabs, and ask me again")
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            self.cache.mkdir(parents=True, exist_ok=True)
            t0 = time.time()
            from .core.redact import without_keys
            env = {**without_keys(), "LLAMA_API_KEY": self.token}
            self.proc = subprocess.Popen(
                [str(self.exe), "-m", str(self.model), "--host", "127.0.0.1", "--port", str(port), "-t", str(self.threads),
                 "-tb", str(self.reading), "-c", str(self.context), "-np", "1", "-ub", "256", "-cram", "0", "--no-repack",
                 "--no-webui", "--reasoning", "off", "--slot-save-path", str(self.cache), *self.flags],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
                cwd=str(self.exe.parent), creationflags=0x08000000 | 0x00004000)      # no window, below-normal priority
            self._job = _dies_with_me(self.proc)
            self._warm = ""
            self.brain.base_url = f"http://127.0.0.1:{port}/v1"
            while True:
                if cancel is not None and cancel.is_set():
                    self.stop()
                    raise LocalUnavailable("I stopped")
                if self.proc.poll() is not None or time.time() - t0 > 90:
                    self.stop()
                    raise LocalUnavailable("my offline mode didn't start")
                try:
                    if httpx.get(self._url("/health"), timeout=2, trust_env=False).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.15)
            self.stop_at = time.time() + self.idle
            threading.Thread(target=self._reaper, args=(self.proc,), name="local-idle", daemon=True).start()
            log.info("offline brain loaded in %.1fs (%.1f GB was free)", time.time() - t0, free)

    def stop(self):
        with self._lock:
            p, self.proc, self._warm = self.proc, None, ""
            if p is not None and p.poll() is None:
                p.kill()
                p.wait(10)
                log.info("offline brain unloaded")
            if self._job:
                k = ctypes.WinDLL("kernel32")
                k.CloseHandle.argtypes = [ctypes.c_void_p]
                k.CloseHandle(self._job)
                self._job = None

    def _reaper(self, mine: subprocess.Popen):
        while self.proc is mine and mine.poll() is None:
            time.sleep(5)
            if not self.busy and self.proc is mine and _starving():      # your apps come first: it loads again when it's needed
                log.info("the laptop is nearly out of memory: my offline side makes room")
                self.stop()
                break
            if not self.busy and time.time() > self.stop_at and self.proc is mine:
                if self._worth_keeping():
                    self.stop_at = time.time() + 60
                else:
                    self.stop()

    def _worth_keeping(self) -> bool:
        """Still no internet and nobody else needs the memory (its own share counts as taken here)."""
        import psutil

        from .net import net
        return net.state is False and psutil.virtual_memory().available / 1e9 > 1.5

    def preload(self, system: str = "", tools: list | None = None):
        """The internet just went away: get ready in the background, so the first question doesn't wait for the loading. Only with
        plenty of memory free, and never in anyone's way."""
        def go():
            import psutil
            if not self._lock.acquire(blocking=False):       # it is at work already
                return
            try:
                power = psutil.sensors_battery()
                low = power is not None and not power.power_plugged and power.percent < 15        # then only when it is really needed
                from .cooling import watch
                if not self.running and not low and not watch.easy and psutil.virtual_memory().available / 1e9 >= self.early_free:
                    self.start()
                    if system:
                        self.prepare(system, tools or [])
            except Exception as e:
                log.info("not loaded ahead: %s", e)
            finally:
                self._lock.release()
        if self.installed and not self.running:
            threading.Thread(target=go, name="local-preload", daemon=True).start()

    def release(self):
        """The online models are back: give the memory back soon (not at once, in case the connection flickers)."""
        self.stop_at = min(self.stop_at, time.time() + 45)

    # ── instructions, read once and kept ──
    @staticmethod
    def _instructions(system: str, tools: list | None) -> str:
        how = local_tools.manual(tools or [])
        return f"{system}\n\n{how}" if how else system

    def _file(self, system: str, tools: list) -> str:
        st = self.model.stat()
        key = json.dumps([self._instructions(system, tools), local_tools.VERSION, self.model.name, st.st_size, self.context, self.flags, self.exe.stat().st_mtime])
        return hashlib.sha256(key.encode()).hexdigest()[:24] + ".bin"

    def is_warm(self, system: str, tools: list) -> bool:
        return (self.cache / self._file(system, tools)).is_file()

    def _marks(self) -> dict:
        """How this model's conversations are written down, asked from the model file itself."""
        if self._frame is None:
            ask = lambda *m: self._post("/apply-template", {"messages": [{"role": r, "content": c} for r, c in m]})["prompt"]      # noqa: E731
            whole = ask(("system", "@S@"), ("user", "@U@"), ("assistant", "@A@"), ("user", "@V@"))
            alone = ask(("user", "@U@"))
            self._frame = {"start": whole[:whole.index("@S@")], "bare": alone[:alone.index("@U@")], "user": whole[whole.index("@S@") + 3:whole.index("@U@")],
                           "next": whole[whole.index("@A@") + 3:whole.index("@V@")], "answer": whole[whole.index("@V@") + 3:]}
        return self._frame

    def _beginning(self, system: str, tools: list | None) -> list[int]:
        """The instructions as numbers: the same ones each time, or everything would be read again."""
        f, text = self._marks(), self._instructions(system, tools)
        text = f["start"] + text + f["user"] if text else f["bare"]
        if text not in self._ids:
            self._ids = {text: self._post("/tokenize", {"content": text, "add_special": True, "parse_special": True})["tokens"]}
        return self._ids[text]

    def _prompt(self, system: str, messages: list, tools: list | None) -> list:
        """The whole conversation: numbers for what the model has read or written itself, text for what is new."""
        f, out, text, turn = self._marks(), list(self._beginning(system, tools)), "", "user"
        fresh = True
        for m in messages:
            if m["role"] == "assistant":
                calls = m.get("tool_calls") or []
                said = self._wrote.get(calls[0]["id"]) if calls else None
                if turn == "user":
                    text += f["answer"]
                if isinstance(said, list):
                    out += [text, *said]
                    text = ""
                else:
                    text += said or m.get("content") or "\n".join(f"@{c['function']['name']}({c['function']['arguments']})" for c in calls)
                turn, fresh = "assistant", False
                continue
            if turn == "assistant":
                text += f["next"]
                fresh = True
            c = m["content"] if isinstance(m["content"], str) else json.dumps(m["content"], ensure_ascii=False)
            text += ("" if fresh else "\n") + (f"<tool_response>\n{c}\n</tool_response>" if m["role"] == "tool" else c)
            turn, fresh = "user", False
        return [*out, text + f["answer"]]

    def prepare(self, system: str, tools: list):
        """Put the model right after its instructions: from disk (under a second), or by reading them once (a minute or more)."""
        name = self._file(system, tools)
        saved = self.cache / name
        if saved.is_file():
            try:
                self._post("/slots/0?action=restore", {"filename": name})
                os.utime(saved)                              # the ones in use are the ones that are kept
                self._warm = name
                return
            except httpx.HTTPError as e:
                log.info("saved instructions unusable (%s): reading them again", e)
                saved.unlink(missing_ok=True)
        t0 = time.time()
        self._post("/completion", {"prompt": self._beginning(system, tools), "n_predict": 0, "cache_prompt": True})
        try:
            self._post("/slots/0?action=save", {"filename": name})
            for old in sorted(self.cache.glob("*.bin"), key=lambda f: f.stat().st_mtime, reverse=True)[2:]:
                old.unlink(missing_ok=True)
        except (httpx.HTTPError, OSError) as e:
            log.info("couldn't keep the instructions on disk: %s", e)
        self._warm = name
        log.info("offline brain read its instructions in %.0fs", time.time() - t0)

    # ── answering ──
    def _reply(self, text: str, calls: list, wrote: list | str | None = None, cut: bool = False, timings: dict | None = None) -> ChatCompletion:
        msg: dict = {"role": "assistant", "content": text or None}
        if calls:
            ids = [f"local_{next(self._number)}" for _ in calls]
            self._wrote[ids[0]] = wrote if wrote is not None else text
            while len(self._wrote) > 60:
                self._wrote.pop(next(iter(self._wrote)))
            msg = {"role": "assistant", "content": None, "tool_calls": [
                {"id": i, "type": "function", "function": {"name": n, "arguments": json.dumps(a, ensure_ascii=False)}} for i, (n, a) in zip(ids, calls, strict=True)]}
        return ChatCompletion.model_validate({"id": "local", "object": "chat.completion", "created": int(time.time()), "model": self.brain.model, "timings": timings or {},
                                              "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls" if calls else "length" if cut else "stop"}]})

    def _at_once(self, ask: str, tools: list) -> ChatCompletion | None:
        """What needs no model: a plain request becomes its call by rule, and what needs the internet is said straight away."""
        from .net import net
        try:
            if net.state is False and local_tools.needs_net(ask):
                return self._reply(local_tools.NO_NET, [])
            short, _ = local_tools.direct(ask)
            calls = local_tools.calls_of(short, tools)
        except Exception:
            log.exception("working %r out by rule failed", ask[:60])
            return None
        if not calls:
            return None
        log.info("worked out without the model: %s", ", ".join(c[0] for c in short))
        return self._reply("\n".join(map(local_tools.line, short)), calls)

    def _stream(self, body: dict) -> dict:
        """One answer, piece by piece, so that hanging up stops it."""
        text, ids, last = "", [], {}
        with self._http.stream("POST", self._url("/completion"), json=body, headers={"Authorization": f"Bearer {self.token}"}) as r:
            if r.status_code != 200:
                raise RuntimeError(r.read().decode("utf-8", "replace")[:300])
            for row in r.iter_lines():
                if row.startswith("data: ") and row[6:7] == "{":
                    last = json.loads(row[6:])
                    text += last.get("content") or ""
                    ids += last.get("tokens") or []
                    if self.on_text is not None:
                        self.on_text(text)
        return {**last, "content": text, "tokens": ids}

    def _answer(self, body: dict, cancel: threading.Event | None) -> dict:
        if self._http is not None:
            self._http.close()
        self._http = httpx.Client(trust_env=False, timeout=httpx.Timeout(600, connect=10))
        job = _POOL.submit(self._stream, body)
        while True:
            done, _ = cf.wait([job], timeout=0.2)
            if done:
                return job.result()
            if cancel is not None and cancel.is_set():
                self._http.close()                           # hanging up makes it stop thinking; it stays loaded for what you say next
                self._warm = ""
                raise LocalUnavailable("I stopped")

    def complete(self, messages: list, tools: list | None, max_tokens: int | None = None,
                 cancel: threading.Event | None = None, on_text=None):
        """One reply. Raises LocalUnavailable with a message for the user if it can't.
        A user message may carry "ask" (the bare request: then it is first tried without the model), "plain" (no tool fits) and
        "more" (names of local_tools.MORE that this request may need besides the everyday ones)."""
        system = messages[0]["content"] if messages and messages[0]["role"] == "system" else ""
        ask, plain = messages[-1].get("ask") if messages else None, any(m.get("plain") for m in messages)
        extra = list(next((m["more"] for m in reversed(messages) if m.get("more")), []))       # actions added for this request
        if ask and tools:
            quick = self._at_once(ask, tools)
            if quick is not None:
                from .net import net
                if net.state is False:
                    self.preload(system, tools)              # the next one may need it
                return quick
        with self._lock:
            self.busy, self.on_text = True, on_text
            try:
                self.start(cancel)
                fresh = not any(m["role"] == "tool" for m in messages)
                self._found = [] if fresh else self._found
                if system and (fresh or self._warm != self._file(system, tools or [])):
                    self.prepare(system, tools or [])
                elif not system:
                    self._warm = ""                          # (other work pushes the instructions out)
                body = {"prompt": self._prompt(system, messages[1:] if system else messages, tools), "n_predict": max_tokens or self.brain.max_output_tokens,
                        "temperature": 0, "cache_prompt": True, "stream": True, "return_tokens": True}
                if tools:
                    user_text = next((m.get("ask") or m.get("content") or "" for m in reversed(messages) if m.get("role") == "user"), "")
                    single = not bool(re.search(r"\b(?:and|then|also|after|plus)\b|[,;&\n]|[.!?]\s+\S", str(user_text).strip(), re.I))
                    body["grammar"] = local_tools.WORDS if plain else local_tools.grammar(tools, extra + self._found, single=single)
                t0, before = time.time(), []
                got = self._answer(body, cancel)
                for _ in range(2):                           # it looked for another action: show what there is, and let it go on
                    asked = [a["words"] for n, a in local_tools.parse(got["content"], tools) if n == "more_tools"] if tools else []
                    if not asked:
                        break
                    from .net import net
                    self._found += [n for n in local_tools.look_up(" ".join(asked), net.state is not False) if n not in self._found + extra]
                    shown = local_tools.also(self._found) or "There is no action for that."
                    f = self._marks()
                    before += [*(got["tokens"] or [got["content"]]), f"{f['next']}<tool_response>\n{shown}\n</tool_response>{f['answer']}"]
                    log.info("looked up more actions for %s: %s", asked, ", ".join(self._found) or "none")
                    got = self._answer({**body, "prompt": [*body["prompt"], *before], "grammar": local_tools.grammar(
                        [x for x in tools if x["function"]["name"] != "more_tools"], extra + self._found)}, cancel)
                t = got.get("timings") or {}
                log.info("offline brain answered in %.1fs (read %s new tokens, wrote %s)", time.time() - t0,
                         t.get("prompt_n"), t.get("predicted_n"))
                text, cut = got["content"].strip(), got.get("stop_type") == "limit"
                calls = [c for c in local_tools.parse(text, tools, extra + self._found) if c[0] != "more_tools"] if tools else []
                if tools and not calls and text.startswith("@"):         # cut off in the middle of a call: not something to show
                    text, cut = "", True
                return self._reply(text, calls, [*before, *(got["tokens"] or [text])], cut, t)
            except LocalUnavailable:
                raise
            except Exception as e:
                log.warning("offline brain failed: %s", str(e)[:300])
                self.stop()
                raise LocalUnavailable("my offline mode had a problem. Please ask me again") from e
            finally:
                if self._http is not None:
                    self._http.close()
                    self._http = None
                self.busy = False
                self.stop_at = time.time() + self.idle
