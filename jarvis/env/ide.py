"""Talking to VS Code through the vscode-junior extension (vscode-junior/extension.js).

Every VS Code window with the extension runs a token-protected server on 127.0.0.1 and writes how to reach it
to ~/.junior/vscode/<pid>.json. This module picks the window that has the project open (opening the project
in VS Code if none does) and calls it.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

DIR = Path.home() / ".junior" / "vscode"
NO_WINDOW = 0x08000000


class IdeError(RuntimeError):
    pass


def _alive(pid: int) -> bool:
    import psutil
    try:
        return psutil.Process(pid).is_running()
    except Exception:
        return False


def windows() -> list[dict]:
    """The VS Code windows Junior can reach right now (stale entries are cleaned up)."""
    out = []
    for f in DIR.glob("*.json"):
        try:
            info = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not _alive(int(info.get("pid", 0))):
            f.unlink(missing_ok=True)
            continue
        out.append(info)
    return out


def _norm(p: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def find(path: str | Path | None = None) -> dict | None:
    """The window whose workspace holds `path` (the deepest match), else any window when path is None."""
    wins = windows()
    if path is None:
        return wins[0] if wins else None
    target = _norm(path)
    best, depth = None, -1
    for w in wins:
        for folder in w.get("folders") or []:
            f = _norm(folder)
            if (target == f or target.startswith(f + os.sep)) and len(f) > depth:
                best, depth = w, len(f)
    return best


def code_cli() -> str | None:
    return shutil.which("code") or shutil.which("code.cmd")


def ensure(project: str | Path, timeout: float = 30.0) -> dict:
    """A VS Code window with this project open (opens one if needed and waits for the extension)."""
    w = find(project)
    if w:
        return w
    cli = code_cli()
    if not cli:
        raise IdeError("VS Code isn't installed (or its `code` command isn't on PATH)")
    from ..core.redact import without_keys
    subprocess.Popen([cli, "--new-window", str(project)], creationflags=NO_WINDOW, env=without_keys(),
                     shell=cli.lower().endswith(".cmd"))
    from ..core import runtime
    end = time.time() + timeout
    while time.time() < end:
        runtime.sleep(0.5)
        w = find(project)
        if w:
            return w
    raise IdeError("VS Code opened but the Junior extension didn't connect (is it installed? run "
                   "scripts\\build_vsix.py --install)")


def call(w: dict, action: str, timeout: float = 30.0, **params) -> dict:
    req = urllib.request.Request(f"http://127.0.0.1:{w['port']}/{action}", data=json.dumps(params).encode(),
                                 headers={"X-Junior-Token": w["token"], "Content-Type": "application/json"},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        raise IdeError(f"VS Code didn't answer: {e}") from e
    if not data.get("ok"):
        raise IdeError(data.get("error") or "VS Code reported an error")
    return data.get("result") or {}


UNTRUSTED: set[str] = set()      # folders in Restricted Mode: only syntax is checked there (no type errors)


def restricted(project) -> bool:
    return _norm(project) in UNTRUSTED


def problems(project: str | Path, file: str | None = None, wait: float = 6.0) -> list[dict]:
    """The Problems list (errors / warnings from the language servers) for a project or one file."""
    w = ensure(project)
    res = call(w, "diagnostics", file=str(file) if file else None, wait=int(wait * 1000),
               timeout=wait + 20)
    (UNTRUSTED.add if res.get("trusted") is False else UNTRUSTED.discard)(_norm(project))
    root = _norm(project) + os.sep
    return [p for p in res.get("problems", []) if _norm(p["file"]).startswith(root)
            and os.sep + "node_modules" + os.sep not in p["file"] and os.sep + ".venv" + os.sep not in p["file"]]
