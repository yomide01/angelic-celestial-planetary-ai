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
    "list_folder", "read_file", "find_files", "scan_folder", "laptop_info", "look_at_screen", "recall", "self_status", "my_body", "my_manner", "guest_voice",
    "voice_status", "web_search", "read_webpage", "use_tools", "ui_tree", "ui_wait", "ask_user", "plan", "step",
    "code_proposal", "code_look", "game_move", "calculate", "engineering", "science_data", "papers",
}
_GIT = r"\bgit(\s+-c\s+(\"[^\"]*\"|'[^']*'|\S+))*\s+"
# whole commands, not look-alikes: `docker run --rm`, `del.txt`, the ...\CurrentVersion\Uninstall key (the list of installed
# apps) and `shutdown /a` (which cancels one) destroy nothing
SHELL_DESTRUCTIVE = re.compile(
    r"(?<!-)\b(rm|ri|rd|rp|rmdir|del|erase)\b(?!\.(?!exe\b)\w)|"
    r"\b(remove-item|format-volume|clear-(disk|content|recyclebin)|diskpart|(?<!currentversion\\)uninstall(-package)?|"
    r"reg\s+delete|remove-(itemproperty|partition|localuser|appx\w*)|bcdedit|cipher\s+/w|vssadmin|takeown|icacls|"
    r"invoke-expression|iex|restart-computer|stop-computer|shutdown(?!(\.exe)?\s+[/-]a\b)|rmtree|rimraf|"
    r"(wmic|sc(\.exe)?|schtasks)\b.*\bdelete)\b|robocopy\b.*/(mir|purge)\b|\b(os\.(remove|unlink|rmdir)|fs\.(rm|unlink|rmdir)(sync)?)\(|" +
    _GIT + r"(reset\s+--hard|clean\s+-[a-z]*f|push\s+(.*\s)?(-f\b|--force)|stash\s+(drop|clear)\b)|"
    r"\bformat(\.com)?\s+[a-z]:|\.delete\(|::delete\(|\s-e(nc|ncodedcommand)\b", re.I)
SHELL_EXTERNAL = re.compile(
    r"\b(((npm|pnpm|yarn)\s+|cargo\s+)publish|twine\s+upload|send-mailmessage|smtplib|smtpclient|docker\s+push|"
    r"gh\s+(pr|issue|release|gist|repo)\s+(create|comment|edit|merge|close|delete)|(vercel|netlify|firebase)\s+(deploy|--prod))\b|" +
    _GIT + r"push\b", re.I)
_LINE = r"(?:[^\n]|[`\\]\r?\n)*?"
SHELL_POSTS = re.compile(      # sends something to a web address
    r"\b(invoke-(webrequest|restmethod)|iwr|irm)\b" + _LINE + r"-m\w*\s+['\"]?(post|put|patch|delete)\b|"
    r"\bcurl(\.exe)?(?=\s)" + _LINE + r"(-x\s*|--request[ =])['\"]?(post|put|patch|delete)\b|"
    r"\bcurl(\.exe)?(?=\s)" + _LINE + r"\s(--data|--json|--form|--upload-file|(?-i:-[a-zA-Z]*[dFT])\b)|"
    r"\brequests\.(post|put|patch|delete)\(|\.upload(file|string|data)\(", re.I)
_CALLS = re.compile(r"\b(invoke-(webrequest|restmethod)|iwr|irm|curl)\b|\brequests\.\w+\(|\.upload\w+\(", re.I)
_LOCAL = re.compile(r"(?<![\w.@-])(https?://)?(localhost|127\.0\.0\.1|\[::1\])(?=[:/\s'\"]|$)", re.I)
_AWAY = re.compile(r"https?://(?!(localhost|127\.0\.0\.1|\[::1\])([:/\s'\"]|$))|\b[\w-]+\.(com|net|org|io|dev|ng|co|app|me|ai)\b", re.I)
_COMMIT_NOTE = re.compile(r"(\bgit\b[^;|&\n]*?\bcommit\b[^;|&\n]*?\s-[a-z]*m\s+)('[^']*'|\"[^\"$`]*\")", re.I)   # words, not commands
SETTINGS_FILES = re.compile(r"config\.ya?ml|(?<![\w.])\.env\b(?!\.(?:example|sample|template)\b)|"
                            r"own_skills\.json|github_skills\.json|start_jarvis\.bat", re.I)
SETTINGS_WRITE = re.compile(r"set-content|add-content|out-file|>|copy|move|ren(ame)?\b|del\b|remove-item|"
                            r"\.write|open\(.*['\"][wa]|sed\b|notepad|code\b|-replace|replace\(|shutil\.|pathlib", re.I)
MT5_BYPASS = re.compile(r"\bmetatrader5\b.*\b(order_send|order_check)\b|\bmt5\.(order_send|order_check)\b", re.I)
# buttons that speak or pay in the user's name, or delete for good (whole words: "display" isn't "pay", "border" isn't "order")
BROWSER_EXTERNAL = re.compile(
    r"^\W*((click|press|tap|hit|the|blue|green|big) (on )?)*(send|post|publish|tweet|reply)\b"
    r"(?!\s+(code|link|me|office|graduate|type|views?|settings|details|history|\d+)\b)|"
    r"\b(send|post|publish|tweet|reply|share) (button|now|all)\b|(\band|&) (send|post|publish|share)\W*$|^\W*share (publicly|post)\b|"
    r"\bschedule (send|post|tweet)\b|\bsubmit (my |your |the |an? )?(order|payment|application|review|bid|transfer|assignment|feedback|ticket)\b|"
    r"\b(buy|purchase|pay|donate|order now|(place|make|submit|confirm|complete|authori[sz]e) (an? |the |my |your )?(order|payment|"
    r"purchase|booking|transfer|bid|bet|donation|deposit|withdrawal)|"
    r"transfer|withdraw|deposit|delete|erase|empty (the )?(trash|bin|recycle bin|spam)|factory reset|reset this pc|remove account|"
    r"close account)\b|^\W*(sell\b(?! (on|with|your|online|signals?|setups?|zones?|side)\b)|subscribe now|top[- ]?up|recharge)\b", re.I)
# the same words where they do nothing: a page's title, a history, a name
_ARTICLE = re.compile(r"^\W*(how|why|what|when|where|who|which|guide|learn|about|tutorial)\b", re.I)
_HARMLESS = re.compile(
    r"\bbest buy\b|\bbuy ?(/|and|&) ?sell\b|\bpay (attention|gap|scale|day|slip)\b|\b(file|bank) transfers?\b|"
    r"\b(purchase|transfer|deposit|withdraw|pay|order|delete) (history|guide|methods?|options|policy|fees?|limits?|faq|rules|"
    r"details|rates?|records?|times?|news|market|window|rumou?rs|learning)\b", re.I)


# ── what the user's own words already allow ("off the laptop", "uninstall zoom"): that needs no second yes ──
_NOT = r"\b(?:don'?t|do not|never(?! ?mind)|not|without|no need to)\s+(?:\w+\s+){0,2}"
_PC = r"(?:(?:the|my|this|your)\s+)?(?:laptop|lappy|computer|pc|system|machine|windows)"
# the end of the thought: "restart when it's done" is the laptop, "restart the server" isn't
_END = (r"(?=\W*$|\s*[,.;:!?\n]|\s+(?:it|now|and|then|after|when|once|if|at|in|by|for|please|abeg|tonight|later|again|so|or|to|"
        r"until|before|o|jare|sha|\w+ly)\b)")
_LAPTOP = re.compile(r"\b(laptop|lappy|computer|pc|system|machine|windows)\b", re.I)
_OTHER = re.compile(r"\b(server|app|chrome|edge|browser|router|phone|services?|explorer|website|site|terminal|vs ?code|blender|mt5|"
                    r"metatrader|bot|wi-?fi|bluetooth|music|video|game|project|light|tv|account|gmail|facebook|whatsapp)\b", re.I)
_POWER = {
    "shutdown": rf"(?:shut ?down|power (?:off|down)|(?:turn|switch|put) off|(?<!log )(?<!sign )(?<!get )\boff) {_PC}{_END}|"
                rf"\b(?:shut|turn|switch|power|put) (?:{_PC}|it) (?:off|down)\b|\b(?:shut ?down|power off|turn off|switch off){_END}",
    "restart": rf"\b(?:re-?start|reboot)(?: {_PC})?{_END}",
    "hibernate": rf"\bhibernate\b|\bput (?:{_PC}|it) to sleep\b|\bsleep {_PC}\b",
    "sign_out": rf"\b(?:sign|log) ?(?:me )?(?:out|off)(?: (?:of |from )?{_PC})?{_END}",
}
_POWER["logoff"] = _POWER["sign_out"]


# Ending these by force can lose the user's own work (node, python and other tools of a project can't)
_KILLS = re.compile(r"\b(stop-process|spps|taskkill|kill|pskill)\b|\.kill\(|\bwmic\b.*\bterminate\b", re.I)
_HOLDS_WORK = re.compile(r"\b(winword|word|excel|powerpnt|powerpoint|onenote|outlook|notepad|notepad\+\+|wordpad|code|chrome|msedge|edge|firefox|"
                         r"terminal64|metatrader|mt5|photoshop|blender|capcut|vlc|whatsapp|telegram|explorer)\b", re.I)


def _loses_work(cmd: str, said: str) -> str:
    """The user's program this command would end by force without their word, "" if none."""
    if not _KILLS.search(cmd):
        return ""
    for m in _HOLDS_WORK.finditer(cmd):
        if not _asked_end(m.group(1), said):
            return m.group(1)
    return ""


def _asks(pattern: str, said: str) -> bool:
    """Do the user's words ask for this? "Don't restart it" doesn't."""
    said = re.sub(r"[ \t]+", " ", said.replace("\u2019", "'"))
    return bool(re.search(pattern, re.sub(f"{_NOT}(?:{pattern})", " ", said, flags=re.I), re.I))


def _asked_power(act: str, said: str) -> bool:
    """"Restart the server" is not a yes for restarting the laptop."""
    return _asks(_POWER.get(act, r"(?!)"), said) and bool(_LAPTOP.search(said) or not _OTHER.search(said))


def _names(name) -> str:
    """The words a program can be called by: "Zoom.Zoom" and "zoom.exe" are "zoom"."""
    words = {w for w in re.findall(r"[a-z0-9]{3,}", str(name or "").lower()) if w not in ("exe", "the", "com", "app", "microsoft")}
    return "|".join(sorted(words)) or r"(?!)"


def _asked_removal(name, said: str) -> bool:
    """"Remove the background" is not a yes for uninstalling something."""
    return _asks(rf"\b(?:uninstall|(?:remove|delete|get rid of|clean)(?: [\w'-]+){{0,4}}? (?:{_names(name)}|apps?|programs?|software|packages?))\b",
                 said)


def _asked_end(name, said: str) -> bool:
    """Did the user ask for THIS app (or all apps) to be closed? Saying 'close chrome' must NOT authorize killing Word."""
    specific = _names(name)
    bulk = r"(?:all(?: (?:my |the |open |running )?(?:apps?|programs?|browsers?|windows?|tabs?|processes))?|everything|every\s+(?:app|program|browser|window)|background\s+(?:apps?|processes))"
    target = rf"(?:{specific}|{bulk}|it|them|that|this)" if specific != r"(?!)" else bulk
    verbs = r"(?:close|quit|exit|kill|terminate|force[- ]?(?:close|quit|stop|end)|shut down|end|stop|shut|off|restart|relaunch)"
    return _asks(
        rf"\b{verbs}(?! (?:price|of|to|friends?|family|at|above|below|strategy)\b)(?: [\w'-]+){{0,3}}? {target}\b|"
        rf"\b{target}(?: [\w'-]+){{0,3}}? (?:hangs?|hanging|hung|frozen|freez\w+|stuck|not responding|unresponsive)\b|"
        rf"\bfree (?:up )?(?:\w+ ){{0,3}}(?:ram|memory)\b",
        said,
    )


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
    label = (label or "").strip()
    return not _ARTICLE.search(label) and bool(BROWSER_EXTERNAL.search(_HARMLESS.sub(" ", label)))


def _menu_acts(path: str) -> bool:
    """The same for a menu item ("File > Send"). Edit > Delete only removes what's selected: Ctrl+Z brings it back."""
    items = [x.strip() for x in re.split(r"\s*(?:->|>|/|\|)\s*", path or "") if x.strip()]
    if len(items) > 1 and items[0].lower() in ("edit", "object", "objects", "insert", "layer") and items[-1].lower() == "delete":
        return False
    return any(speaks_or_pays(x) for x in items)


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
             ROOT / "config.yaml",      # my settings (incl. safety switches like trading execution): yours only
             ROOT / "skills", ROOT / "start_jarvis.bat"]      # code that runs at my next start (create_skill writes there itself)
    return [r.resolve() for r in roots]


def secret_file(path: Path | None) -> bool:
    """My own keys, sign-ins, and encrypted memory vault (or any parent folder containing them): never read, copied, packed or sent."""
    if path is None:
        return False
    from ..config import DATA, ROOT
    try:
        p = path.resolve()
    except OSError:
        p = path
    secrets_set = {
        (ROOT / ".env").resolve(),
        *((d / n).resolve() for d in (DATA, ROOT / "data") for n in (
            "google_token.json", "google_client.json", "control.token", "mcp.json",
            "memory.key", "memory.vault", "voice_mem.key", "voice_mem.vault",
        )),
    }
    if p in secrets_set:
        return True
    # Ancestor check: copying/zipping ROOT or DATA would sweep up .env / tokens / memory vault!
    if any(p in s.parents for s in secrets_set):
        return True
    data_dir = DATA.resolve()
    if p == data_dir or data_dir in p.parents:
        low = p.name.lower()
        if low.endswith((".key", ".vault", ".token")) or low.startswith(("memory.", "voice_mem.")):
            return True
    return False


def _reaches_inside(cmd: str) -> bool:
    """A command that goes for my control line, my keys, or my memory vault. No request of the user's needs that."""
    from ..config import ROOT
    if re.search(r"\b47391\b|control\.token|google_(token|client)\.json|mcp\.json|memory\.(key|vault)|voice_mem\.(key|vault)", cmd, re.I):
        return True
    if re.search(r"(?<![\w.])\.env\b(?!\.(example|sample|template))", cmd, re.I):
        # Block reading Junior's own .env (either via ROOT name or via relative path from CWD)
        if ROOT.name.lower() in cmd.lower():
            return True
        for m in re.finditer(r"(?<![\w.])\.env\b(?!\.(example|sample|template))", cmd, re.I):
            before = cmd[max(0, m.start() - 60):m.start()]
            if not re.search(r"[a-zA-Z]:[\\/]|~[\\/]", before):
                return True
    return False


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
    try:
        path = path.resolve()
    except OSError:
        pass
    for root in _protected_roots():
        if path == root or root in path.parents:
            return True
    from ..config import DATA
    data_dir = DATA.resolve()
    if path == data_dir:
        return True
    if data_dir in path.parents:
        rel_top = path.relative_to(data_dir).parts[0].lower()
        if rel_top in ("captures", "local", "models", "webview", "junior_browser"):
            return True
        return (path.suffix.lower() in (".json", ".db", ".token", ".db-wal", ".db-shm", ".vault", ".key", ".backup",
                                        ".npz", ".log", ".ps1", ".bat", ".cmd", ".exe")
                or path.name.lower().startswith(("memory.", "voice_mem.")))
    return False


def workspace(cfg: dict) -> Path:
    w = (cfg.get("policy") or {}).get("workspace") or "~/Documents/Code"
    return Path(os.path.expanduser(w)).resolve()


def _touches_my_settings(cmd: str) -> bool:
    """Would this change my OWN config.yaml / .env / jarvis code / skills? Only an explicit full path to another project counts as 'not mine'."""
    from ..config import ROOT
    cmd = re.sub(r"\d?>\s*\$null|\d>&\d", " ", cmd, flags=re.I)
    if not SETTINGS_WRITE.search(cmd):
        return False
    if ROOT.name.lower() in cmd.lower() and re.search(r"\b(jarvis|skills|data|config\.ya?ml|\.env|start_jarvis\.bat)\b", cmd, re.I):
        return True
    if not SETTINGS_FILES.search(cmd):
        return False
    if ROOT.name.lower() in cmd.lower() or re.search(r"~\d|\b(cd|chdir|sl|pushd|set-location|push-location)\b", cmd, re.I):
        return True
    for m in SETTINGS_FILES.finditer(cmd):
        quoted = next((q for q in re.finditer(r"'([^']*)'|\"([^\"]*)\"", cmd) if q.start() < m.start() < q.end()), None)
        path = (quoted.group(1) or quoted.group(2) or "") if quoted else re.search(r"[^\s'\",;|(){}=]*$", cmd[:m.start()]).group(0) + m.group(0)
        path = re.sub(r"\$env:(\w+)", r"%\1%", path, flags=re.I)
        path = os.path.expandvars(os.path.expanduser(re.sub(r"^\$home\b", "~", path, flags=re.I)))
        if not re.match(r"[a-z]:[\\/]", path, re.I) or re.search(r"[$%*?;|&\n]", path):
            return True
        p = Path(path).resolve()
        if p == ROOT or ROOT in p.parents:
            return True
    return False


def _bypasses_trading_lock(cmd: str, cfg: dict) -> bool:
    mode = str((cfg.get("trading") or {}).get("execution") or "off").lower().strip()
    return mode == "off" and bool(MT5_BYPASS.search(cmd))


def _sends(cmd: str) -> bool:
    """Does it publish something, or post to a web address? A site running on this laptop reaches nobody."""
    if SHELL_EXTERNAL.search(cmd):
        return True
    if not SHELL_POSTS.search(cmd):
        return False
    starts = [m.end() for m in _CALLS.finditer(cmd)]       # every call must itself name this laptop
    return bool(_AWAY.search(cmd)) or not starts or not all(
        _LOCAL.search(re.split(r";\s", cmd[a:b])[0]) for a, b in zip(starts, [*starts[1:], len(cmd)], strict=True))


def _shell_tier(cmd: str) -> str:
    from ..tools.shell import is_read_only
    if is_read_only(cmd):
        return "read"
    cmd = re.sub(r"\bgit\s+rm\s+(-r\s+)?--cached\b", "git untrack", _COMMIT_NOTE.sub(r"\1", cmd), flags=re.I)
    if SHELL_DESTRUCTIVE.search(cmd):
        return "destructive"
    if _sends(cmd):
        return "external"
    return "change"


def _asked_in_words(cmd: str, said: str) -> str:
    """The command without the shutdown / uninstall the user asked for: what's left decides."""
    if re.search(r"\b(shutdown|restart-computer|stop-computer)\b", cmd, re.I):
        act = ("restart" if re.search(r"restart-computer|\s[/-]r\b", cmd, re.I) else "sign_out" if re.search(r"\s[/-]l\b", cmd, re.I)
               else "hibernate" if re.search(r"\s[/-]h\b", cmd, re.I) else "shutdown")
        if _asked_power(act, said):
            cmd = re.sub(r"\b(shutdown(\.exe)?|restart-computer|stop-computer)\b", " ", cmd, flags=re.I)
    m = re.search(r"\b(?:uninstall(?:-package)?|remove-appx\w*)\b(.*)", cmd, re.I)
    if m and _asked_removal(m.group(1), said):
        cmd = re.sub(r"\b(uninstall(-package)?|remove-appx\w*)\b", " ", cmd, flags=re.I)
    return cmd


def classify(name: str, args: dict, cfg: dict, request: str = "") -> Decision:
    """`request` is what the user asked for, in their own words: asked for is allowed."""
    a, said = args or {}, request or ""
    act = str(a.get("action") or "").lower()
    if name in READ_TOOLS:
        return Decision("read")
    if (name == "windows" and act == "list") or (name == "ui_act" and act == "read"):
        return Decision("read")
    if name == "close_app":
        if a.get("force") and not _asked_end(a.get("name"), said):
            return Decision("destructive", ask=f"Force {a.get('name')} to close? Anything unsaved in it is lost.")
        return Decision("change")
    if name in ("write_file", "move_path", "delete_path", "copy_path", "zip_files", "make_document"):
        # copying from a protected place is only reading it, EXCEPT secrets or parent folders containing secrets
        paths = [a.get("path"), a.get("source") if name == "move_path" else None, a.get("destination")]
        for raw in str(a.get("source") or "").split("|"):
            raw = raw.strip()
            if not raw:
                continue
            rp = _resolve(raw)
            if secret_file(rp):
                return Decision("destructive", refuse="that file or folder holds my own keys, memory or sign-ins; it stays where it is.")
        if name == "zip_files" and not a.get("destination") and a.get("source"):
            first = _resolve(str(a["source"]).split("|")[0].strip())
            if first is not None:
                paths.append(str(first.parent))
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
    if name == "video" and a.get("output"):
        p = _resolve(str(a["output"]))
        if protected(p):
            return Decision("destructive", refuse=f"{p} is a protected location; I don't write videos there.")
    if name == "code_project" and act == "create" and a.get("name"):
        from ..tools.coding import _project
        p = _project(str(a["name"]))
        if protected(p):
            return Decision("destructive", refuse=f"{p} is a protected location; create coding projects in Documents\\Code.")
    if name == "windows_skills":
        opts = a.get("options") if isinstance(a.get("options"), dict) else {}
        sk = str(a.get("skill") or "").lower()
        for k in ("path", "folder", "target", "output", "to", "destination"):
            v = opts.get(k)
            if isinstance(v, str) and v.strip():
                p = _resolve(v)
                if sk not in ("search_inside", "pdf_read", "picture_text", "file_hashes") and protected(p):
                    return Decision("destructive", refuse=f"{p} is a protected location; I don't write there.")
                if sk == "shortcut" and p is not None and "start menu\\programs\\startup" in str(p).lower():
                    return Decision("destructive", ask=f"Add a Windows Startup shortcut in {p}? Programs there run automatically every time you sign in.")
        return Decision("change")
    if name in ("run_powershell", "code_run") or (name == "ide" and act == "terminal"):
        cmd = str(a.get("command", ""))
        if _reaches_inside(cmd):
            return Decision("destructive", refuse="that goes for my own keys, memory or control line; nothing the user asks for needs it.")
        if _touches_my_settings(cmd):
            return Decision("destructive", refuse="that would change my own settings, code or keys (config.yaml / .env / jarvis). "
                                                  "Only the user edits those.")
        if _bypasses_trading_lock(cmd, cfg):
            return Decision("financial", refuse="trading execution is off in config.yaml; orders can't be placed via scripts or shell.")
        from ..tools.shell import kills_junior
        if kills_junior(cmd):
            return Decision("destructive", refuse="that command would stop me (Junior).")
        lost = _loses_work(cmd, said)
        if lost:
            return Decision("destructive", ask=f"Force {lost} to close? Anything unsaved in it is lost.\n  {cmd[:200]}")
        tier = _shell_tier(cmd)
        if tier == "destructive" and name == "run_powershell":
            tier = _shell_tier(_asked_in_words(cmd, said))
            tier = "change" if tier == "read" else tier
        where = f" in {a.get('project')}" if a.get("project") else ""
        return Decision(tier, ask=f"Run this command{where}?\n  {cmd[:300]}" if tier in ("destructive", "external") else None)
    if name == "blender" and a.get("script"):        # ordinary Python with the whole laptop in reach: the same rules as a command
        code = re.sub(r"\bbpy\.[\w.]*(delete|remove|unlink)\(", "bpy(", str(a["script"]))
        if _reaches_inside(code):
            return Decision("destructive", refuse="that goes for my own keys or my control line; nothing the user asks for needs it.")
        if _touches_my_settings(code):
            return Decision("destructive", refuse="a Blender script may not modify my settings, code or keys.")
        if _bypasses_trading_lock(code, cfg):
            return Decision("financial", refuse="trading execution is off in config.yaml.")
        if (SHELL_DESTRUCTIVE.search(code) or _sends(code)
                or re.search(r"\b(urllib|http\.client|socket|subprocess|os\.system|os\.popen|shutil|ctypes|winreg|MetaTrader5)\b", code)):
            return Decision("destructive", ask="This Blender script accesses OS, filesystem or network features outside Blender. Run it?")
        return Decision("change")
    if name == "install":
        pkg = str(a.get("package") or "").strip()
        if re.search(r"[;&|`$\n\r<>()]", pkg):
            return Decision("destructive", refuse=f"invalid package name {pkg!r}: shell characters are not allowed.")
        if act == "search":
            return Decision("read")
        if act == "uninstall" and not _asked_removal(a.get("package"), said):
            return Decision("destructive", ask=f"Uninstall {a.get('package')}? You didn't ask for that.")
        return Decision("change")
    if name == "google":
        if act == "calendar_create" and a.get("attendees"):     # Google emails the invitations at once
            return Decision("external", ask=f"Create '{str(a.get('summary') or 'the event')[:80]}' and send invitations to "
                                            f"{str(a.get('attendees'))[:120]}?")
        if act == "drive_upload":
            p = _resolve(str(a.get("path") or ""))
            if secret_file(p) or protected(p):
                return Decision("destructive", refuse="that is a protected or private system/Junior file; I won't upload it.")
            return Decision("external", ask=f"Upload {a.get('path')} to your Google Drive?")
        if re.search(r"send|reply|forward|create|add|update|upload|append|delete|remove|move|share", act):
            tier = "external" if re.search(r"send|reply|forward|share|upload", act) else "change"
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
        if act in ("shutdown", "restart", "sign_out", "logoff", "hibernate") and not _asked_power(act, said):
            return Decision("destructive", ask=f"{act.replace('_', ' ').capitalize()} the laptop now? Unsaved "
                                                "work in open apps may be lost.")
        return Decision("change")
    if name == "updates":
        if act in ("install_windows", "update_apps"):
            return Decision("change")
        return Decision("read" if act.startswith("check") else "change")
    if name == "processes":
        if act in ("end", "kill", "stop"):
            target_name = str(a.get("name") or "")
            if not target_name and a.get("pid"):
                try:
                    import psutil
                    target_name = psutil.Process(int(a["pid"])).name()
                except (psutil.Error, ValueError, TypeError):
                    target_name = ""
            if not _asked_end(target_name, said):
                what = f"{target_name} (PID {a['pid']})" if a.get("pid") and target_name else (f"PID {a['pid']}" if a.get("pid") else target_name)
                return Decision("destructive", ask=f"End the process {what}?")
            return Decision("change")
        return Decision("read")
    if name == "reminder" or name == "battery_alert":
        return Decision("read" if act in ("list", "status") else "change")
    if name == "create_skill":        # persistent Python code in skills/: ALWAYS ask the user explicitly
        return Decision("destructive", ask=f"Give myself a new skill, '{a.get('name')}'? {str(a.get('description') or '')[:200]}")
    if name in ("github_skills", "use_skill"):     # installing and updating always ask: the tool itself builds the full question
        return Decision("read" if act in ("find", "check", "list", "open", "read", "") else "change")
    if name == "browser":
        # clicks and Enter: the tool itself looks at what is really there just before (tools/browser.py `_hold`) and asks then
        if act in ("upload",) and not local_page():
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
        if act == "menu" and _menu_acts(str(a.get("path") or "")):
            return Decision("external", ask=f"Choose {str(a.get('path'))[:80]}? It may send, buy or submit something.")
        if a.get("mark") and act in ("click", "double_click"):
            try:
                from ..env import computer as pc
                what = pc.mark(int(a["mark"]))[2]
                where = str((pc._state.get("target") or ("", "", ""))[2])
            except Exception:
                what = where = ""
            if what.strip().lower() == "delete" and re.search(r"explorer|recycle|program manager", where, re.I):
                return Decision("change")        # File Explorer's Delete: the Recycle Bin
            if speaks_or_pays(what):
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
