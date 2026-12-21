"""PowerShell: the catch-all for anything the other tools don't cover."""
from __future__ import annotations

import re

from ..util import run_powershell
from . import ask_if, tool

READ_ONLY_START = re.compile(
    r"^\s*(get-|test-|select-|measure-|resolve-|format-|where-|sort-|ls\b|dir\b|whoami\b|hostname\b|ipconfig\b|"
    r"systeminfo\b|ping\b|tracert\b|nslookup\b|netstat\b|tasklist\b|driverquery\b|nvidia-smi\b|wmic\b.*\bget\b|"
    r"powercfg\s+/(list|query|batteryreport)|winget\s+(list|search|show)\b|\$psversiontable)", re.I)
DANGER = re.compile(
    r"(;|&&|\|\||`|\$\(|>|\b(remove|set|stop|start|new|invoke|restart|clear|format-volume|rename|move|copy|"
    r"add|disable|enable|uninstall|install|out-file|del|rm|rmdir|erase|shutdown|reg|takeown|icacls|"
    r"bcdedit|diskpart|cipher)\b)", re.I)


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


def is_read_only(command: str) -> bool:
    return bool(READ_ONLY_START.match(command)) and not DANGER.search(command)


def _confirm(a, ctx):
    cmd = a.get("command", "")
    if is_read_only(cmd):
        return None
    return ask_if(ctx, "ask_before_shell_commands", f"Run this PowerShell command?\n  {cmd}")


@tool("run_powershell", "Run a PowerShell command on this laptop and get its output. Use for system details, "
      "settings, drivers, Wi-Fi, installing apps with winget, etc. Prefer read-only commands; changes need approval.",
      {"command": {"type": "string"}, "timeout_seconds": {"type": "integer", "description": "Default 60"}},
      ["command"], confirm=_confirm)
def run_powershell_tool(ctx, command: str, timeout_seconds: int = 60):
    if kills_junior(command):
        return ("Not run: that command would also stop me (I run as Python and draw myself with Edge WebView2). "
                "To close an app use close_app; to close your own browser use browser action hide.")
    code, out = run_powershell(command, timeout=min(int(timeout_seconds or 60), 600))
    return f"(exit code {code})\n{out}" if out else f"(exit code {code}, no output)"
