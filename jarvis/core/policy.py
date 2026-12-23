"""Safety policy: every tool call gets a risk tier, and the tier decides whether Junior asks first.

The user gave Junior full authority over the laptop, except for destructive things. So closing apps, ending programs,
installing, changing settings, clicking and coding never ask. The tiers:
  read         looks at things only                                        never asks
  change       anything that can be undone (deleting to the Recycle Bin,   never asks
               replacing a file: the old one is kept in data/undo)
  destructive  can't be undone: permanent deletes, formatting, wiping,     asks
               and cutting the laptop off (shut down...) or force-closing
               something nobody asked to be closed
  external     speaks to other people in the user's name: sends, posts     asks
  financial    orders, payments, money movement                            always asks (trading itself is off by default)

Which tiers ask is set in config.yaml -> policy.ask_for. Some things are refused outright, whatever the tier:
writing or deleting inside Windows, Program Files or Junior's own program files, and anything that would kill
Junior itself.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

TIERS = ["read", "change", "destructive", "external", "financial"]
DEFAULT_ASK = ["destructive", "external", "financial"]

READ_TOOLS = {
    "list_folder", "read_file", "find_files", "scan_folder", "laptop_info", "look_at_screen", "recall", "self_status",
    "voice_status", "web_search", "read_webpage", "use_tools", "ui_tree", "ui_wait", "ask_user", "plan", "step",
    "code_proposal",
}
SHELL_DESTRUCTIVE = re.compile(
    r"\b(remove-item|rm|ri|rmdir|del|erase|rd|format-volume|clear-(disk|content|recyclebin)|"
    r"diskpart|uninstall|uninstall-package|reg\s+delete|"
    r"remove-itemproperty|rp|bcdedit|cipher\s+/w|vssadmin|takeown|icacls|invoke-expression|iex|"
    r"restart-computer|stop-computer|shutdown|git\s+(reset\s+--hard|clean\s+-[a-z]*f|push\s+(-f|--force)))\b|"
    r"\bformat(\.com)?\s+[a-z]:|\.delete\(|::delete\(|\s-e(nc|ncodedcommand)\b", re.I)
SHELL_EXTERNAL = re.compile(
    r"\b(npm\s+publish|twine\s+upload|send-mailmessage|git\s+push|"
    r"invoke-(webrequest|restmethod)\s+.*-method\s+(post|put|delete)|curl\s+.*-(x\s*post|d\b|-data))", re.I)
SETTINGS_FILES = re.compile(r"config\.ya?ml|(?<![\w.])\.env\b", re.I)
SETTINGS_WRITE = re.compile(r"set-content|add-content|out-file|>|copy|move|ren(ame)?\b|del\b|remove-item|"
                            r"\.write|open\(.*['\"][wa]|sed\b|notepad|code\b|-replace|replace\(", re.I)
# buttons that speak or pay in the user's name, or delete for good (whole words: "display" isn't "pay", "border" isn't "order")
BROWSER_EXTERNAL = re.compile(
    r"^\W*(send|post|publish|tweet|reply)\b(?!\s+(code|link|me)\b)|"
    r"\b(buy|purchase|pay|donate|place (your )?order|order now|(confirm|complete) (your )?(order|payment|purchase|booking|transfer)|"
    r"transfer|withdraw|deposit|delete|erase|factory reset|reset this pc|remove account|close account)\b", re.I)
# what a request must say for its own destructive part to need no second yes
_ENDS = re.compile(r"\b(close|quit|exit|kill|shut|end|stop|clear|free|force)\b", re.I)
_POWER = re.compile(r"\b(shut ?down|shut (it|the|my)|restart|reboot|sleep|hibernate|sign (me )?out|log ?(me )?(off|out)|turn (it |the |my )?\w* ?off|"
                    r"power off|switch off)\b", re.I)
_REMOVES = re.compile(r"\b(uninstall|remove|delete|get rid of|clean)\b", re.I)


def local_page() -> bool:
    """Is Junior's browser on a site that runs on this laptop (a project it is testing)? Nothing there reaches anyone."""
    try:
        from ..browser_pane import current_browser
        b = current_browser()
        url = str(b.js("location.href", 5) or "") if b is not None else ""
        return bool(re.match(r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(/|$)|file:", url))
    except Exception:
        return False


def speaks_or_pays(label: str) -> bool:
    """Would clicking this send, publish, pay or delete something for good?"""
    return bool(BROWSER_EXTERNAL.search((label or "").strip()))


def recyclable(p: Path | None) -> bool:
    """Would deleting this land in the Recycle Bin? Only on the laptop's own disks, and not for something enormous."""
    if p is None or not p.exists():
        return True
    try:
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(p.drive + "\\") != 3:
            return False
        total = 0
        for f in ([p] if p.is_file() else p.rglob("*")):
            total += f.stat().st_size if f.is_file() else 0
            if total > 3e9:
                return False
        return True
    except OSError:
        return False


@dataclass
class Decision:
    tier: str
    ask: str | None = None      # question to ask the user first (None = go ahead)
    refuse: str | None = None   # a reason to refuse outright


def _protected_roots() -> list[Path]:
    from ..config import ROOT
    env = os.environ
    roots = [Path(env.get("WINDIR", r"C:\Windows")), Path(env.get("ProgramFiles", r"C:\Program Files")),
             Path(env.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
             Path(env.get("ProgramData", r"C:\ProgramData")), ROOT / "jarvis", ROOT / ".venv", ROOT / ".env",
             ROOT / "config.yaml"]      # my settings (incl. safety switches like trading execution): yours only
    return [r.resolve() for r in roots]


def _resolve(p: str) -> Path | None:
    if not p:
        return None
    try:
        from ..tools.files import resolve
        return resolve(p).resolve()
    except Exception:
        try:
            return Path(os.path.expandvars(os.path.expanduser(p))).resolve()
        except Exception:
            return None


def protected(path: Path | None) -> bool:
    if path is None:
        return False
    for root in _protected_roots():
        if path == root or root in path.parents:
            return True
    return False


def workspace(cfg: dict) -> Path:
    w = (cfg.get("policy") or {}).get("workspace") or "~/Documents/Code"
    return Path(os.path.expanduser(w)).resolve()


def _shell_tier(cmd: str) -> str:
    from ..tools.shell import is_read_only
    if is_read_only(cmd):
        return "read"
    if SHELL_DESTRUCTIVE.search(cmd):
        return "destructive"
    if SHELL_EXTERNAL.search(cmd):
        return "external"
    return "change"


def classify(name: str, args: dict, cfg: dict, request: str = "") -> Decision:
    """`request` is what the user asked for, in their own words: asked for is allowed."""
    a, said = args or {}, request or ""
    act = str(a.get("action") or "").lower()
    if name in READ_TOOLS:
        return Decision("read")
    if (name == "windows" and act == "list") or (name == "ui_act" and act == "read"):
        return Decision("read")
    if name == "close_app":
        if a.get("force") and not _ENDS.search(said):
            return Decision("destructive", ask=f"Force {a.get('name')} to close? Anything unsaved in it is lost.")
        return Decision("change")
    if name in ("write_file", "move_path", "delete_path", "copy_path", "zip_files", "make_document"):
        # copying from a protected place is only reading it
        paths = [a.get("path"), a.get("source") if name == "move_path" else None, a.get("destination")]
        for raw in filter(None, paths):
            p = _resolve(str(raw))
            if protected(p):
                return Decision("destructive", refuse=f"{p} is a protected location (Windows, programs or my own "
                                "program files); I don't change files there.")
        if name == "delete_path":
            if recyclable(_resolve(str(a.get("path", "")))):
                return Decision("change")
            return Decision("destructive", ask=f"Delete {a.get('path')} for good? It's too big for the Recycle Bin or on a drive "
                                               "without one, so it can't be undone.")
        return Decision("change")
    if name == "run_powershell":
        cmd = str(a.get("command", ""))
        if SETTINGS_FILES.search(cmd) and SETTINGS_WRITE.search(cmd):
            return Decision("destructive", refuse="that would change my own settings or keys (config.yaml / .env). "
                                                  "Only the user edits those.")
        tier = _shell_tier(cmd)
        if tier == "destructive" and (_POWER.search(said) and re.search(r"shutdown|restart-computer|stop-computer", cmd, re.I)
                                      or _REMOVES.search(said) and re.search(r"\buninstall", cmd, re.I)
                                      ) and not re.search(r"\b(remove-item|rm|ri|del|erase|rmdir|rd|format-volume|diskpart|clear-disk|"
                                                          r"iex|invoke-expression)\b", cmd, re.I):
            tier = "change"
        return Decision(tier, ask=f"Run this command?\n  {cmd[:300]}" if tier in ("destructive", "external") else None)
    if name == "code_run":
        cmd = str(a.get("command", ""))
        tier = _shell_tier(cmd)
        return Decision(tier, ask=f"Run in {a.get('project')}: {cmd[:300]}?" if tier in ("destructive", "external") else None)
    if name == "install":
        if act == "search":
            return Decision("read")
        if act == "uninstall" and not _REMOVES.search(said):
            return Decision("destructive", ask=f"Uninstall {a.get('package')}? You didn't ask for that.")
        return Decision("change")
    if name == "google":
        if re.search(r"send|reply|forward|create|add|update|delete|remove|move|share", act):
            tier = "external" if re.search(r"send|reply|forward|share", act) else "change"
            if "delete" in act or "remove" in act:
                tier = "destructive"
            return Decision(tier, ask=(f"{act.replace('_', ' ').capitalize()}: "
                                       f"{str(a.get('to') or a.get('title') or a.get('subject') or '')[:120]}?")
                            if tier != "change" else None)
        return Decision("read")
    if name in ("market", "trade_execute"):
        if name == "trade_execute" or act in ("order", "close", "modify"):
            return Decision("financial")   # the tool itself builds the detailed question
        return Decision("read")
    if name == "power":
        if act in ("shutdown", "restart", "sign_out", "logoff", "hibernate") and not _POWER.search(said):
            return Decision("destructive", ask=f"{act.replace('_', ' ').capitalize()} the laptop now? Unsaved "
                                                "work in open apps may be lost.")
        return Decision("change")
    if name == "updates":
        if act in ("install_windows", "update_apps"):
            return Decision("change")
        return Decision("read" if act.startswith("check") else "change")
    if name == "processes":
        if act in ("end", "kill", "stop") and not _ENDS.search(said):
            return Decision("destructive", ask=f"End the process {a.get('name') or a.get('pid')}?")
        return Decision("read")
    if name == "reminder" or name == "battery_alert":
        return Decision("read" if act in ("list", "status") else "change")
    if name == "create_skill":
        return Decision("change")
    if name == "browser":
        target = f"{a.get('target', '')} {a.get('text', '') if act in ('click', 'submit') else ''}"
        if act in ("click", "submit", "press") and speaks_or_pays(target) and not local_page():
            return Decision("external", ask=f"In the browser, click \"{a.get('target', '')[:80]}\"? It may "
                                            f"send, buy or submit something.")
        if act in ("upload",):
            return Decision("external", ask=f"Upload {a.get('path') or a.get('files')} to this website?")
        return Decision("read" if act in ("read", "look", "snapshot", "tabs", "downloads", "wait", "watch")
                        else "change")
    if name == "computer":
        if act in ("screenshot", "zoom", "wait", "done", "read"):
            return Decision("read")
        if act == "do":
            for s in a.get("steps") or []:
                if isinstance(s, dict) and s.get("action") == "menu":
                    d = classify("computer", s, cfg)
                    if d.ask:
                        return d
            return Decision("change")
        if act == "menu" and BROWSER_EXTERNAL.search(str(a.get("path") or "")):
            return Decision("external", ask=f"Choose {str(a.get('path'))[:80]}? It may send, buy or submit something.")
        if a.get("mark") and act in ("click", "double_click"):
            try:
                from ..env import computer as pc
                what = pc.mark(int(a["mark"]))[2]
            except Exception:
                what = ""
            if what and BROWSER_EXTERNAL.search(what):
                return Decision("external", ask=f"Click {what[:80]}? It may send, buy or submit something.")
        return Decision("change")
    return Decision("change")


def decide(name: str, args: dict, cfg: dict, request: str = "") -> Decision:
    """classify() plus the user's settings: whether this tier asks."""
    d = classify(name, args, cfg, request)
    ask_for = set((cfg.get("policy") or {}).get("ask_for", DEFAULT_ASK))
    if d.tier == "financial":
        ask_for.add("financial")   # money always asks
    if d.tier not in ask_for:
        d.ask = None
    elif d.ask is None and d.tier != "financial":
        d.ask = f"Allow {name} ({d.tier} action)?"
    return d
