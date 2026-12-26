"""Running a GitHub skill in a process of its own: no keys, its own work folder, a time and memory limit, only what was granted."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from .. import config
from ..util import CREATE_NO_WINDOW, kill_tree

CHILD = Path(__file__).with_name("skill_child.py")
MEMORY = 600 * 1024 * 1024
OUTPUT = 20_000_000          # a skill that prints without end is stopped here
KEEP_ENV = ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS")


def base_python() -> str:
    """The plain Python underneath Angelic's own environment: skills don't see Angelic's packages."""
    return getattr(sys, "_base_executable", "") or sys.executable


def work_folder(name: str) -> Path:
    """The only place a skill can write to. Marked so for Windows itself, not just by agreement."""
    p = config.DATA / "skill_work" / name
    p.mkdir(parents=True, exist_ok=True)
    p = p.resolve()
    subprocess.run(["icacls", str(p), "/setintegritylevel", "(OI)(CI)low"], capture_output=True, creationflags=CREATE_NO_WINDOW)
    return p


def environment(work: Path) -> dict:
    """Only what Windows needs: none of the user's variables, no keys, and "home" is the work folder."""
    from ..core.redact import SECRET_ENV, without_keys
    env = {k: v for k, v in os.environ.items() if k.upper() in KEEP_ENV and not SECRET_ENV.search(k)}
    root = env.get("SYSTEMROOT") or env.get("SystemRoot") or r"C:\Windows"
    tmp = work / "tmp"
    tmp.mkdir(exist_ok=True)
    env.update(PATH=rf"{root}\System32;{root};{root}\System32\WindowsPowerShell\v1.0", TEMP=str(tmp), TMP=str(tmp), HOME=str(work),
               USERPROFILE=str(work), APPDATA=str(work), LOCALAPPDATA=str(work), PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    try:
        import certifi                # (with low rights Windows can't fetch the certificates it is missing)
        env["SSL_CERT_FILE"] = certifi.where()
    except ImportError:
        pass
    return without_keys(env)


def _job_object(programs: bool):
    """Windows ends everything the skill started when this is closed, and holds it to a memory limit and away from the clipboard."""
    import ctypes
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", w.DWORD), ("mn", ctypes.c_size_t), ("mx", ctypes.c_size_t),
                    ("processes", w.DWORD), ("affinity", ctypes.c_size_t), ("priority", w.DWORD), ("sched", w.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                    ("p1", ctypes.c_size_t), ("p2", ctypes.c_size_t)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    h = w.HANDLE(k.CreateJobObjectW(None, None))
    e = Extended()
    e.basic.flags = 0x2000 | 0x200 | 0x8 | 0x400       # end with me, memory limit, number of programs, no crash boxes
    e.basic.processes = 12 if programs else 1
    e.job_memory = MEMORY
    ui = w.DWORD(0x1 | 0x2 | 0x4 | 0x8 | 0x10 | 0x20 | 0x40 | 0x80)
    ok = (k.SetInformationJobObject(h, 9, ctypes.byref(e), ctypes.sizeof(e))
          and k.SetInformationJobObject(h, 4, ctypes.byref(ui), ctypes.sizeof(ui)))
    if not ok:
        k.CloseHandle(h)
        raise OSError("Windows wouldn't set the limits for the skill")
    return k, h


def node_command(script: Path, args: list, folder: Path, work: Path, grants: dict) -> list[str] | str:
    """JavaScript under Node's own permission rules. Returns a reason instead when this Node can't hold it to them."""
    node = shutil.which("node")
    if not node:
        return "it is JavaScript and Node.js isn't on this laptop"
    try:
        major = int(re.sub(r"\D.*", "", subprocess.run([node, "--version"], capture_output=True, text=True, timeout=20,
                                                        creationflags=CREATE_NO_WINDOW).stdout.strip().lstrip("v")) or 0)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        major = 0
    if major < 25 and grants.get("net") != "any":
        return "this Node.js is too old to keep a skill off the internet (it needs version 25 or newer)"
    folder, work = folder.resolve(), work.resolve()
    cmd = [node, "--permission", "--preserve-symlinks", "--preserve-symlinks-main", f"--allow-fs-read={folder}\\*", f"--allow-fs-read={work}\\*", f"--allow-fs-write={work}\\*"]
    if major >= 25 and grants.get("net") != "none":
        cmd.append("--allow-net")
    if grants.get("programs"):
        cmd.append("--allow-child-process")
    return [*cmd, str(script.resolve()), *args]


def run(name: str, folder: Path, grants: dict, mode: str, target, args=None, paths=(), timeout: float = 60) -> tuple[int, str, str | None]:
    """(exit code, what it printed, the text run() gave back or None). 124 = out of time, 130 = the user said stop."""
    from ..core import runtime
    work, folder = work_folder(name), folder.resolve()
    mark = uuid.uuid4().hex
    lib = [str(folder / "_packages")] if (folder / "_packages").is_dir() else []
    job = {"name": name, "mode": mode, "target": target if mode in ("code", "entry", "program") else str(target), "args": args if args is not None else [],
           "work": str(work), "skill": str(folder), "lib": lib, "paths": [str(p) for p in paths], "mark": mark,
           "net": grants.get("net") or "none", "programs": bool(grants.get("programs")), "native": bool(grants.get("native"))}
    k, h = _job_object(job["programs"] or mode == "program")
    code = None
    try:
        with tempfile.TemporaryFile() as out:
            p = subprocess.Popen([base_python(), "-I", "-S", "-X", "utf8", str(CHILD)], stdin=subprocess.PIPE, stdout=out,
                                 stderr=subprocess.STDOUT, cwd=str(work), env=environment(work), creationflags=CREATE_NO_WINDOW)
            if not k.AssignProcessToJobObject(h, int(p._handle)):
                p.kill()
                raise OSError("Windows wouldn't put the skill under its limits, so it wasn't run")
            try:
                p.stdin.write(json.dumps(job).encode("utf-8") + b"\n")
                p.stdin.close()
            except OSError:
                pass                   # it ended before reading: its own message says why
            end = time.time() + timeout
            while code is None:
                try:
                    code = p.wait(0.1)
                except subprocess.TimeoutExpired:
                    why = 130 if runtime.cancelled() else 124 if time.time() > end else 125 if os.fstat(out.fileno()).st_size > OUTPUT else 0
                    if why:
                        kill_tree(p.pid)
                        code = why
            out.seek(0)
            text = out.read(OUTPUT).decode("utf-8", errors="replace")
    finally:
        k.CloseHandle(h)
    given = None
    if mode == "spec" and "\n" + mark in text:
        text, _, rest = text.rpartition("\n" + mark)
        try:
            given = json.loads(rest.strip().splitlines()[0])
        except (ValueError, IndexError):
            pass
    note = {124: f"[stopped after {int(timeout)} s]", 125: "[stopped: it printed far too much]", 130: "[stopped: the user cancelled it]"}.get(code)
    return code, (text.strip() + (f"\n{note}" if note else "")).strip(), given
