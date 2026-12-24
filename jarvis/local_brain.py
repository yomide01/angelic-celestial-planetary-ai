"""Junior's offline brain: a small open model (Qwen3.5-4B) run on this laptop by llama.cpp.

It answers ONLY when there is no internet, or when every online model has used up its free allowance for the day
(brains.BrainRouter decides). It must never slow the laptop down:
  - nothing is loaded until it is needed, and it is unloaded again after a few idle minutes;
  - two of the four processor threads (all four for the few seconds it reads a question), at below-normal priority:
    whatever the user does comes first;
  - the model file is mapped, not copied, so Windows can take most of that memory back when other apps want it;
  - it doesn't start when memory is already short.
Reading its instructions takes this processor three or four minutes, so that is done once and kept on disk; after that a
cold start takes a few seconds."""
from __future__ import annotations

import concurrent.futures as cf
import ctypes
import hashlib
import json
import logging
import os
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path

import httpx
from openai import OpenAI

from .brains import Brain
from .config import DATA, ROOT

log = logging.getLogger("junior.local")
_POOL = cf.ThreadPoolExecutor(max_workers=2, thread_name_prefix="local-brain")
MARK = "@@USER@@"


class LocalUnavailable(RuntimeError):
    """The offline brain can't answer; the message is meant for the user."""


class _Limits(ctypes.Structure):
    _fields_ = [("times", ctypes.c_int64 * 2), ("flags", ctypes.c_uint32), ("min_ws", ctypes.c_size_t),
                ("max_ws", ctypes.c_size_t), ("active", ctypes.c_uint32), ("affinity", ctypes.c_size_t),
                ("priority", ctypes.c_uint32), ("sched", ctypes.c_uint32), ("io", ctypes.c_uint64 * 6),
                ("memory", ctypes.c_size_t * 4)]


def _dies_with_me(proc: subprocess.Popen):
    """Tie the model's process to Junior's: if Junior ends in any way, even a crash, Windows ends it too.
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
        log.warning("couldn't tie the offline brain to Junior (error %s)", ctypes.get_last_error())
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
        self.cache = DATA / "local" / "warm"
        self.token = secrets.token_hex(16)     # only Junior can talk to it
        self.brain = Brain(name="offline", provider="llama.cpp", base_url="http://127.0.0.1", api_key=None,
                           model=self.model.stem, max_prompt_tokens=self.context - 1100, max_output_tokens=900, local=True)
        self.proc: subprocess.Popen | None = None
        self._job = None
        self._lock = threading.RLock()
        self._warm = ""                        # which instructions the running model has read
        self.stop_at = 0.0
        self.busy = False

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
                raise LocalUnavailable(f"my offline mode needs more free memory than there is ({free:.1f} GB). Close an app "
                                       "or some browser tabs and ask me again")
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            self.cache.mkdir(parents=True, exist_ok=True)
            t0 = time.time()
            env = {**os.environ, "LLAMA_API_KEY": self.token}
            self.proc = subprocess.Popen(
                [str(self.exe), "-m", str(self.model), "--host", "127.0.0.1", "--port", str(port), "-t", str(self.threads),
                 "-tb", str(self.reading), "-c", str(self.context), "-np", "1", "-ub", "256", "-cram", "0", "--no-repack",
                 "--no-webui", "--reasoning", "off", "--slot-save-path", str(self.cache)],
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
            self.brain.client = OpenAI(api_key=self.token, base_url=self.brain.base_url, max_retries=0, timeout=300,
                                       http_client=httpx.Client(trust_env=False, timeout=300))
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
            if not self.busy and time.time() > self.stop_at and self.proc is mine:
                self.stop()

    def release(self):
        """The online models are back: give the memory back soon (not at once, in case the connection flickers)."""
        self.stop_at = min(self.stop_at, time.time() + 45)

    # ── instructions, read once and kept ──
    def _file(self, system: str, tools: list) -> str:
        st = self.model.stat()
        key = json.dumps([system, tools, self.model.name, st.st_size, self.context, self.exe.stat().st_mtime])
        return hashlib.sha256(key.encode()).hexdigest()[:24] + ".bin"

    def is_warm(self, system: str, tools: list) -> bool:
        return (self.cache / self._file(system, tools)).is_file()

    def prepare(self, system: str, tools: list):
        """Put the model right after its instructions: from disk (0.2 s), or by reading them once (minutes)."""
        name = self._file(system, tools)
        saved = self.cache / name
        if saved.is_file():
            try:
                self._post("/slots/0?action=restore", {"filename": name})
                self._warm = name
                return
            except httpx.HTTPError as e:
                log.info("saved instructions unusable (%s): reading them again", e)
                saved.unlink(missing_ok=True)
        t0 = time.time()
        full = self._post("/apply-template", {"messages": [{"role": "system", "content": system},
                                                           {"role": "user", "content": MARK}], "tools": tools})["prompt"]
        self._post("/completion", {"prompt": full[:full.index(MARK)], "n_predict": 0, "cache_prompt": True})
        try:
            self._post("/slots/0?action=save", {"filename": name})
            for old in sorted(self.cache.glob("*.bin"), key=lambda f: f.stat().st_mtime, reverse=True)[2:]:
                old.unlink(missing_ok=True)
        except (httpx.HTTPError, OSError) as e:
            log.info("couldn't keep the instructions on disk: %s", e)
        self._warm = name
        log.info("offline brain read its instructions in %.0fs", time.time() - t0)

    # ── answering ──
    def complete(self, messages: list, tools: list | None, max_tokens: int | None = None,
                 cancel: threading.Event | None = None):
        """One reply. Raises LocalUnavailable with a message for the user if it can't."""
        with self._lock:
            self.busy = True
            try:
                self.start(cancel)
                system = messages[0]["content"] if messages and messages[0]["role"] == "system" else ""
                fresh = not any(m["role"] == "tool" for m in messages)
                if system and (fresh or self._warm != self._file(system, tools or [])):
                    self.prepare(system, tools or [])
                kw = {"tools": tools} if tools else {}
                t0 = time.time()
                job = _POOL.submit(self.brain.client.chat.completions.create, model=self.brain.model, messages=messages,
                                   max_tokens=max_tokens or self.brain.max_output_tokens, temperature=0.3, **kw)
                while True:
                    done, _ = cf.wait([job], timeout=0.3)
                    if done:
                        break
                    if cancel is not None and cancel.is_set():
                        self.brain.client.close()          # hanging up makes it stop thinking
                        self.stop()
                        raise LocalUnavailable("I stopped")
                resp = job.result()
                t = (resp.model_extra or {}).get("timings") or {}
                log.info("offline brain answered in %.1fs (read %s new tokens, wrote %s)", time.time() - t0,
                         t.get("prompt_n"), t.get("predicted_n"))
                return resp
            except LocalUnavailable:
                raise
            except Exception as e:
                log.warning("offline brain failed: %s", str(e)[:300])
                self.stop()
                raise LocalUnavailable("my offline mode had a problem. Please ask me again") from e
            finally:
                self.busy = False
                self.stop_at = time.time() + self.idle
