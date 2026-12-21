"""Small shared helpers."""
from __future__ import annotations

import json
import subprocess

CREATE_NO_WINDOW = 0x08000000


def run_powershell(script: str, timeout: int = 60) -> tuple[int, str]:
    """Run a PowerShell script and return (exit code, combined output)."""
    full = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "$ProgressPreference='SilentlyContinue'; " + script
    )
    p = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", full],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, creationflags=CREATE_NO_WINDOW,
    )
    out = (p.stdout or "").strip()
    err = (p.stderr or "").strip()
    if err:
        out = f"{out}\n[errors]\n{err}" if out else f"[errors]\n{err}"
    return p.returncode, out


def truncate(text: str, limit: int) -> str:
    if text is None:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n...[cut: {len(text) - limit} more characters]"


def est_tokens(obj) -> int:
    """Rough token estimate (about 3.5 characters per token)."""
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, default=str)
    return int(len(s) / 3.5) + 1


def fmt_seconds(s: float) -> str:
    s = int(max(0, s))
    if s < 90:
        return f"{s}s"
    if s < 5400:
        return f"{s // 60}m"
    return f"{s // 3600}h{(s % 3600) // 60:02d}m"
