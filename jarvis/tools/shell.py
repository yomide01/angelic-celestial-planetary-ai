"""PowerShell: the catch-all for anything the other tools don't cover."""
from __future__ import annotations

import re

from ..util import run_powershell
from . import ask_if, tool

# Every part of a pipeline must start with one of these for the command to count as "only looks".
READ_ONLY_PART = re.compile(
    r"^\s*(get-|test-|select-|measure-|resolve-|format-(table|list|wide|custom|hex)\b|where-object|where\b|\?|"
    r"sort-|sort\b|group-object|compare-object|convertto-|out-string|ls\b|dir\b|gci\b|gc\b|cat\b|type\b|gps\b|ps\b|"
    r"ft\b|fl\b|whoami\b|hostname\b|ipconfig\s*(/all)?\s*$|systeminfo\b|ping\b|tracert\b|nslookup\b|netstat\b|"
    r"tasklist\b|driverquery\b|nvidia-smi\b|wmic\b.*\bget\b|powercfg\s+/(list|query|batteryreport)|"
    r"winget\s+(list|search|show)\b|git\s+(status|log|diff|show)\b|\$psversiontable)", re.I)
# ...and nothing in it may chain, redirect, call methods or change things.
DANGER = re.compile(
    r"[;&`>\r\n]|\$\(|\.\w+\(|::|"
    r"\b(remove|set|stop|start|new|invoke|restart|clear|rename|move|copy|add|disable|enable|uninstall|install|"
    r"register|unregister|update|export|import|suspend|resume|reset|out)-(?!string)\w+|"
    r"\b(iex|del|rm|ri|rmdir|erase|shutdown|reg|takeown|icacls|bcdedit|diskpart|cipher|foreach|kill|spps)\b|\bwmic\b.*\b(call|create)\b|\s--(output|ext-diff)\b", re.I)


# Junior runs as pythonw and draws its orb, panel and browser with Edge WebView2: killing those kills Junior.
KILLS = re.compile(r"\b(stop-process|kill|spps|taskkill|tskill|pskill)\b|\.kill\(|wmic\b.*\bdelete\b|"
                   r"\bterminate\b", re.I)
SELF = re.compile(r"python|msedgewebview2|webview|junior", re.I)


def kills_junior(command: str) -> bool:
    if not KILLS.search(command):
        return False
    if SELF.search(command):
        return True
    import os
    return re.search(rf"\b{os.getpid()}\b", command) is not None


def _runs_inside(cmd: str) -> bool:
    """Does a { block } or ( bracket ) run a program of its own? "where { curl.exe ... }" is not only looking."""
    bare = re.sub(r"'[^']*'|\"[^\"]*\"", "''", cmd)
    if re.search(r"\(\s*(?!(?:get|test|resolve)-)[a-z][\w.-]*(?=[\s)])", bare, re.I):
        return True
    inside = " ".join(re.findall(r"\{([^{}]*)", bare))
    return any(w.lower() not in ("n", "e", "l", "name", "expression", "label") and not w.lower().startswith(("get-", "test-"))
               for w in re.findall(r"(?<![\w$.:@\\\[-])[a-z][\w.-]*", inside, re.I))


def is_read_only(command: str) -> bool:
    cmd = command.strip()
    return (bool(cmd) and not DANGER.search(cmd) and not _runs_inside(cmd)
            and all(READ_ONLY_PART.match(part) for part in cmd.split("|")))


def _confirm(a, ctx):
    cmd = a.get("command", "")
    if is_read_only(cmd):
        return None
    return ask_if(ctx, "ask_before_shell_commands", f"Run this PowerShell command?\n  {cmd}")


@tool("run_powershell", "Run a PowerShell command on this laptop and get its output. Use for system details, "
      "settings, drivers, Wi-Fi and anything the other tools don't cover. A cmd.exe-only command: cmd /c '...'.",
      {"command": {"type": "string"}, "timeout_seconds": {"type": "integer", "description": "Default 60"}},
      ["command"], confirm=_confirm)
def run_powershell_tool(ctx, command: str, timeout_seconds: int = 60):
    if kills_junior(command):
        return ("Not run: that command would also stop me (I run as Python and draw myself with Edge WebView2). "
                "To close an app use close_app; to close your own browser use browser action hide.")
    from ..core.redact import mask
    from .coding import _middle
    code, out = run_powershell(command, timeout=min(int(timeout_seconds or 60), 600))
    room = max(2000, int(ctx.cfg.get("assistant", {}).get("tool_output_chars", 12000)) - 300)     # the errors come last: keep the end
    return (f"Error: exit code {code}" if code else "(exit code 0)") + f"\n{_middle(mask(out), room) or '(no output)'}"
