"""Small shared helpers."""
from __future__ import annotations

import json
import re
import subprocess

CREATE_NO_WINDOW = 0x08000000


def kill_tree(pid: int):
    """End a process and everything it started (used when a command is cancelled or times out)."""
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, creationflags=CREATE_NO_WINDOW)


def run_process(args, timeout: float = 60, cwd=None, env=None, shell: bool = False) -> tuple[int, str, str]:
    """Run a command, return (exit code, stdout, stderr). Stops early - killing the whole process tree - when
    the user cancels the task (core.runtime) or the timeout passes (exit code 124 / 130)."""
    import tempfile
    import time

    from .core import runtime
    # output goes to temp files, not pipes: a long chatty command can't fill a pipe and hang
    with tempfile.TemporaryFile() as fo, tempfile.TemporaryFile() as fe:
        p = subprocess.Popen(args, stdout=fo, stderr=fe, stdin=subprocess.DEVNULL, cwd=cwd, env=env, shell=shell,
                             creationflags=CREATE_NO_WINDOW)
        end = time.time() + timeout
        code = None
        while code is None:
            try:
                code = p.wait(0.2)
            except subprocess.TimeoutExpired:
                if runtime.cancelled():
                    kill_tree(p.pid)
                    code = 130
                elif time.time() > end:
                    kill_tree(p.pid)
                    code = 124
        fo.seek(0)
        fe.seek(0)
        out = fo.read().decode("utf-8", errors="replace").strip()
        err = fe.read().decode("utf-8", errors="replace").strip()
    if code == 130:
        err = (err + "\n" if err else "") + "[stopped: the user cancelled it]"
    elif code == 124:
        err = (err + "\n" if err else "") + f"[stopped after {int(timeout)}s]"
    return code, out, err


def run_powershell(script: str, timeout: int = 60, cwd=None, env=None) -> tuple[int, str]:
    """Run a PowerShell script and return (exit code, combined output). Cancellable."""
    full = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "$ProgressPreference='SilentlyContinue'; " + script
    )
    code, out, err = run_process(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", full],
        timeout=timeout, cwd=cwd, env=env)
    if err:
        out = f"{out}\n[errors]\n{err}" if out else f"[errors]\n{err}"
    return code, out


def truncate(text: str, limit: int) -> str:
    if text is None:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n...[cut: {len(text) - limit} more characters]"


def est_tokens(obj) -> int:
    """Rough token estimate (about 3.5 characters per token)."""
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, default=str)
    if "data:image/" in s:     # a picture costs about 1,100 tokens, not its base64 length
        s = re.sub(r"data:image/[^\"']+", "x" * 3800, s)
    return int(len(s) / 3.5) + 1


def fmt_seconds(s: float) -> str:
    s = int(max(0, s))
    if s < 90:
        return f"{s}s"
    if s < 5400:
        return f"{s // 60}m"
    return f"{s // 3600}h{(s % 3600) // 60:02d}m"
