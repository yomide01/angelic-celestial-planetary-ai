"""PowerShell: the catch-all for anything the other tools don't cover."""
from __future__ import annotations

import re

from ..util import run_powershell
from . import ask_if, gate, request_of, tool

# Every part of a pipeline must start with one of these for the command to count as "only looks".
READ_ONLY_PART = re.compile(
    r"^\s*\(?\s*(get-|test-|join-path\b|split-path\b|select-|measure-|resolve-|format-(table|list|wide|custom|hex)\b|where-object|where\b|\?|"
    r"sort-|sort\b|group-object|compare-object|convertto-|out-string|ls\b|dir\b|gci\b|gc\b|cat\b|type\b|gps\b|ps\b|"
    r"ft\b|fl\b|whoami\b|hostname\b|ipconfig\s*(/all)?\s*$|systeminfo\b|ping\b|tracert\b|nslookup\b|netstat\b|"
    r"tasklist\b|driverquery\b|nvidia-smi\b|wmic\b.*\bget\b|powercfg\s+/(list|query)|"
    r"winget\s+(list|search|show)\b|git\s+(status|log|diff|show)\b|\$psversiontable)", re.I)
# ...and nothing in it may chain, redirect, call methods or change things.
DANGER = re.compile(
    r"[;&`>\r\n]|\$\(|\.\w+\(|::|"
    r"\b(remove|set|stop|start|new|invoke|restart|clear|rename|move|copy|add|disable|enable|uninstall|install|"
    r"register|unregister|update|export|import|suspend|resume|reset|out)-(?!string)\w+|"
    r"\b(iex|del|rm|ri|rmdir|erase|shutdown|reg|takeown|icacls|bcdedit|diskpart|cipher|foreach|kill|spps)\b|\bwmic\b.*\b(call|create)\b|\s--(output|ext-diff)\b", re.I)


# Angelic runs as pythonw and draws its orb, panel and browser with Edge WebView2: killing those kills Angelic.
KILLS = re.compile(r"\b(stop-process|kill|spps|taskkill|tskill|pskill)\b|\.kill\(|wmic\b.*\bdelete\b|"
                   r"\bterminate\b", re.I)
SELF = re.compile(r"python|msedgewebview2|webview|angelic", re.I)


def kills_angelic(command: str) -> bool:
    if not KILLS.search(command):
        return False
    if SELF.search(command):
        return True
    import os
    return re.search(rf"\b{os.getpid()}\b", command) is not None


def _runs_inside(cmd: str) -> bool:
    """Does a { block } or ( bracket ) run a program of its own? "where { curl.exe ... }" is not only looking."""
    bare = re.sub(r"'[^']*'|\"[^\"]*\"", "''", cmd)
    if re.search(r"\(\s*(?!(?:get|test|resolve|join|split)-)[a-z][\w.-]*(?=[\s)])", bare, re.I):
        return True
    inside = " ".join(re.findall(r"\{([^{}]*)", bare))
    return any(w.lower() not in ("n", "e", "l", "name", "expression", "label") and not w.lower().startswith(("get-", "test-"))
               for w in re.findall(r"(?<![\w$.:@\\\[-])[a-z][\w.-]*", inside, re.I))


# @{Name='MB'; Expression={[math]::Round($_.WS/1MB, 1)}}: a column that is worked out, not a second command
_COLUMN = re.compile(r"@\{\s*(?:n|name|l|label)\s*=\s*(?:'[^']*'|\"[^\"$`]*\")\s*;\s*(?:e|expression)\s*=\s*\{([^{};`]*)\}\s*;?\s*\}", re.I)
_ROUND = re.compile(r"\[math\]::(?:round|floor|ceiling|truncate|abs|min|max)(?=\()", re.I)


def is_read_only(command: str) -> bool:
    from ..core import shellsafe
    cmd = re.sub(r"[\d*]?>\s*\$null\b", " ", command, flags=re.I).strip()
    cmd = _COLUMN.sub(lambda m: "{" + m.group(1) + "}", _ROUND.sub("", cmd))
    if shellsafe.joined(cmd) or shellsafe.prints_secrets(cmd) or re.search(r"(?<![\w:])\\\\[\w.$?-]", cmd):     # (\\server: Windows signs in there by itself)
        return False
    parts = shellsafe.statements(cmd)
    return bool(parts) and len(parts) == 1 and not DANGER.search(cmd) and not _runs_inside(cmd) and all(READ_ONLY_PART.match(part) for part in parts[0])


def _confirm(a, ctx):
    cmd = a.get("command", "")
    if is_read_only(cmd):
        return None
    return ask_if(ctx, "ask_before_shell_commands", f"Run this PowerShell command?\n  {cmd}")


# Jobs that have a tool of their own, which does them properly. (what the command does, what to use)
COVERED = [
    (re.compile(r"\bschtasks\b.*/create|\b(?:new|register)-scheduledtask|start-sleep\b.{0,60}(?:messagebox|beep|soundplayer|speak)", re.I | re.S),
     "`reminder` (action add; kind alarm to wake them, timer, reminder, or task for a job to do at a time). It rings and survives restarts"),
    (re.compile(r"\b(?:stop|restart)-computer\b|\bshutdown(?:\.exe)?\s+[/-][srhla]|setsuspendstate|lockworkstation", re.I), "`power` (now, or with delay_seconds)"),
    (re.compile(r"sendkeys|mouse_event|setcursorpos|sendinput", re.I), "`computer` (click, type and keys, by name)"),
    (re.compile(r"systemparametersinfo|control panel\\+desktop.{0,40}wallpaper", re.I | re.S), "`set_wallpaper`"),
    (re.compile(r"speechsynthesizer|sapi\.spvoice", re.I), "your own voice: your answer is spoken, `sing` sings"),
    (re.compile(r"wmimonitorbrightness|wmisetbrightness", re.I), "`pc_settings` (brightness)"),
    (re.compile(r"msacpi_thermalzone|hp_?bios\w*|instrumentedbios", re.I), "`pc_settings` (what=cooling for heat and the fan, what=keyboard_light for the light under the keys)"),
    (re.compile(r"\A\s*(?:start-process|start|saps|invoke-item|ii)\s+(?:-filepath\s+)?(?!.*-(?:verb|argumentlist|args|wait)\b)[\"']?[^;|\r\n]+\Z", re.I), "`open_app` for a program, `open_target` for a file, folder or address"),
    (re.compile(r"\A\s*(?:stop-process|spps|kill|taskkill)\b[^;|\r\n]*\Z", re.I), "`close_app`, or `processes` end for something without a window"),
]


def covered(command: str, request: str = "") -> str:
    """The tool made for what this command does, or "". Not when they asked for PowerShell or a command themselves."""
    if re.search(r"\b(?:power ?shell|command|cmd|terminal|schtasks|script)\b", request, re.I):
        return ""
    return next((use for what, use in COVERED if what.search(command)), "")


@gate("run_powershell")
def _own_tool_first(args, ctx):
    use = covered(str(args.get("command") or ""), request_of(ctx))
    return f"Not run: there is a tool for this. Use {use}." if use else None


@tool("run_powershell", "LAST RESORT: a PowerShell command, only when none of your other tools does the job. Not for alarms or timers (reminder), sums (calculate), opening or closing "
      "apps, sleep or shutdown (power), sound, brightness or keyboard light (pc_settings), the clipboard, windows, music, or files you can move, zip or delete with a tool; "
      "`windows_skills` has ready ones for Wi-Fi, Bluetooth, battery, viruses and more. A cmd.exe-only command: cmd /c '...'.",
      {"command": {"type": "string"}, "timeout_seconds": {"type": "integer", "description": "Default 60"}},
      ["command"], confirm=_confirm)
def run_powershell_tool(ctx, command: str, timeout_seconds: int = 60):
    if kills_angelic(command):
        return ("Not run: that command would also stop me (I run as Python and draw myself with Edge WebView2). "
                "To close an app use close_app; to close your own browser use browser action hide.")
    from ..core.redact import mask
    from .coding import _middle
    code, out = run_powershell(command, timeout=min(int(timeout_seconds or 60), 600))
    room = max(2000, int(ctx.cfg.get("assistant", {}).get("tool_output_chars", 12000)) - 300)     # the errors come last: keep the end
    return (f"Error: exit code {code}" if code else "(exit code 0)") + f"\n{_middle(mask(out), room) or '(no output)'}"
