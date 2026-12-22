"""Safety policy: every tool call gets a risk tier, and the tier decides whether Junior asks first.

Tiers (lowest to highest):
  read         looks at things only                          never asks
  change       ordinary, reversible changes                  doesn't ask (your "just do it" preference)
  destructive  deletes, overwrites outside the workspace,    asks
               ends processes, uninstalls, shuts down
  external     leaves the laptop or adds software: sends     asks
               email/messages, submits/publishes, installs
  financial    orders, payments, money movement              always asks (trading itself is off by default)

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
    "list_folder", "read_file", "find_files", "laptop_info", "look_at_screen", "list_open_apps", "recall",
    "self_status", "voice_status", "web_search", "read_webpage", "use_tools", "delegate", "look_through_camera",
    "ui_tree", "screen_marks", "list_windows", "reminders_list", "processes_list", "calendar_list",
    "analyse_market", "find_platforms", "ide_status", "ide_problems", "git_status", "git_diff", "ask_user",
    "terminal_read", "task", "step", "code_proposal",
}
SHELL_DESTRUCTIVE = re.compile(
    r"\b(remove-item|rm|rmdir|del|erase|rd|format(-volume)?|clear-disk|diskpart|stop-process|taskkill|kill|"
    r"stop-service|uninstall|uninstall-package|reg\s+delete|remove-itemproperty|bcdedit|cipher\s+/w|"
    r"restart-computer|stop-computer|shutdown|git\s+(reset\s+--hard|clean\s+-[a-z]*f|push\s+(-f|--force)))\b", re.I)
SHELL_EXTERNAL = re.compile(
    r"\b(winget\s+(install|upgrade)|choco\s+install|scoop\s+install|pip3?\s+install|python\s+-m\s+pip\s+install|"
    r"npm\s+(i|install|publish)|npx\s|yarn\s+add|pnpm\s+add|send-mailmessage|git\s+push|"
    r"invoke-(webrequest|restmethod)\s+.*-method\s+(post|put|delete)|curl\s+.*-(x\s*post|d\b|-data))", re.I)
SETTINGS_FILES = re.compile(r"config\.ya?ml|(?<![\w.])\.env\b", re.I)
SETTINGS_WRITE = re.compile(r"set-content|add-content|out-file|>|copy|move|ren(ame)?\b|del\b|remove-item|"
                            r"\.write|open\(.*['\"][wa]|sed\b|notepad|code\b|-replace|replace\(", re.I)
BROWSER_EXTERNAL = re.compile(
    r"\b(send|submit|post|publish|tweet|reply|buy|purchase|order|pay|checkout|place order|confirm|delete|"
    r"remove account|transfer|withdraw|deposit|sign up|register|subscribe)\b", re.I)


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


def classify(name: str, args: dict, cfg: dict) -> Decision:
    a = args or {}
    act = str(a.get("action") or "").lower()
    if name in READ_TOOLS:
        return Decision("read")
    if name in ("ui_wait", "screen_marks") or (name == "windows" and act == "list") or \
            (name == "ui_act" and act == "read"):
        return Decision("read")
    if name in ("write_file", "move_path", "delete_path"):
        paths = [a.get("path"), a.get("source"), a.get("destination")]
        for raw in filter(None, paths):
            p = _resolve(str(raw))
            if protected(p):
                return Decision("destructive", refuse=f"{p} is a protected location (Windows, programs or my own "
                                "program files); I don't change files there.")
        if name == "delete_path":
            return Decision("destructive", ask=f"Delete {a.get('path')}? (It goes to the Recycle Bin.)")
        if name == "write_file":
            p = _resolve(str(a.get("path", "")))
            ws = workspace(cfg)
            if p and p.exists() and not a.get("append") and not (p == ws or ws in p.parents):
                return Decision("destructive", ask=f"Overwrite the existing file {p}?")
        return Decision("change")
    if name in ("run_powershell", "run_cmd", "terminal_run"):
        cmd = str(a.get("command", ""))
        if SETTINGS_FILES.search(cmd) and SETTINGS_WRITE.search(cmd):
            return Decision("destructive", refuse="that would change my own settings or keys (config.yaml / .env). "
                                                  "Only the user edits those.")
    if name in ("run_powershell", "run_cmd", "terminal_run"):
        cmd = str(a.get("command", ""))
        tier = _shell_tier(cmd)
        if name == "run_cmd":
            from ..tools.productivity import cmd_read_only
            tier = "read" if cmd_read_only(cmd) else ("change" if tier == "read" else tier)
        return Decision(tier, ask=f"Run this command?\n  {cmd[:300]}" if tier in ("destructive", "external") else None)
    if name == "code_run":
        cmd = str(a.get("command", ""))
        tier = _shell_tier(cmd)
        if tier == "external" and re.search(r"\b(pip|npm|yarn|pnpm)\b", cmd, re.I):
            tier = "external"
        return Decision(tier, ask=f"Run in {a.get('project')}: {cmd[:300]}?" if tier in ("destructive", "external") else None)
    if name == "install":
        if act == "search":
            return Decision("read")
        return Decision("external", ask=f"{(act or 'install').capitalize()} {a.get('package')} with "
                                        f"{a.get('manager')}?")
    if name in ("google", "calendar"):
        if re.search(r"send|reply|forward|create|add|update|delete|remove|move|share|draft_send", act):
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
        if act in ("shutdown", "restart", "sign_out", "logoff", "hibernate"):
            return Decision("destructive", ask=f"{act.replace('_', ' ').capitalize()} the laptop now? Unsaved "
                                                "work in open apps may be lost.")
        return Decision("change")
    if name == "updates" and act in ("install", "install_all"):
        return Decision("external", ask="Install the available updates?")
    if name == "processes":
        if act in ("end", "kill", "stop"):
            return Decision("destructive", ask=f"End the process {a.get('name') or a.get('pid')}?")
        return Decision("read")
    if name == "reminder" or name == "battery_alert":
        return Decision("read" if act in ("list", "status") else "change")
    if name == "create_skill":
        return Decision("external", ask=f"Let me add a new ability to myself: {a.get('name')}?")
    if name in ("browser", "web_agent"):
        target = f"{a.get('target', '')} {a.get('text', '') if act in ('click', 'submit') else ''}"
        if act in ("click", "submit", "press") and BROWSER_EXTERNAL.search(target) and not re.search(
                r"\b(search|accept|reject|cookie|got it|ok)\b", target, re.I):
            return Decision("external", ask=f"In the browser, click \"{a.get('target', '')[:80]}\"? It may "
                                            f"send, buy or submit something.")
        if act in ("upload",):
            return Decision("external", ask=f"Upload {a.get('path') or a.get('files')} to this website?")
        return Decision("read" if act in ("read", "look", "snapshot", "tabs", "downloads", "wait", "watch")
                        else "change")
    if name == "computer":
        if act in ("screenshot", "zoom", "wait", "done"):
            return Decision("read")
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
    if name in ("ui_act", "mouse_keyboard"):
        target = f"{a.get('target', '')} {a.get('name', '')}"
        if BROWSER_EXTERNAL.search(target) and act in ("click", "invoke", ""):
            return Decision("external", ask=f"Click \"{target.strip()[:80]}\"? It may send or submit something.")
        return Decision("change")
    if name == "git" and act in ("push",):
        return Decision("external", ask=f"Push the commits to {a.get('remote') or 'the remote'}?")
    if name == "git" and act in ("reset_hard", "clean", "discard"):
        return Decision("destructive", ask=f"Git {act}: this throws away uncommitted work. Go ahead?")
    return Decision("change")


def decide(name: str, args: dict, cfg: dict) -> Decision:
    """classify() plus the user's settings: whether this tier asks."""
    d = classify(name, args, cfg)
    ask_for = set((cfg.get("policy") or {}).get("ask_for", DEFAULT_ASK))
    if d.tier == "financial":
        ask_for.add("financial")   # money always asks
    if d.tier not in ask_for:
        d.ask = None
    elif d.ask is None and d.tier != "financial":
        d.ask = f"Allow {name} ({d.tier} action)?"
    return d
