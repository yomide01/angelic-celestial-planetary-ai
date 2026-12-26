"""Who said it? A job starts from the user's own words. Once it has read something other people can have written (a web page, a mail, a
document, the screen, a tool server), a hidden order in there may be steering the model. From then on Angelic is stricter: what the user's
own words don't cover, he asks about. One `Trust` belongs to one job, and its subagents share it.
"""
from __future__ import annotations

import os
import re
import threading

OWN = frozenset({"typed", "voice", "live", "scheduled"})        # (voice: listen.py only passes on the owner's; scheduled: agreed when it was set)
ROOM = 600_000                                                  # letters of outside text kept to compare with (in memory, for the job only)

# Reading with these brings in words from somewhere else
ALWAYS = frozenset({"read_webpage", "web_search", "google", "look_at_screen", "ui_tree", "video", "papers", "mcp", "use_skill", "github_skills"})
_BROWSER_BLIND = frozenset({"hide", "show", "close", "move", "hover", "wait", "scroll", "downloads"})
_SKILLS_READ = frozenset({"search_inside", "pdf_read", "picture_text", "clipboard_history"})
_CMD_READS = re.compile(r"\b(?:get-content|gc|cat|type|select-string|sls|curl|iwr|irm|invoke-(?:webrequest|restmethod)|import-\w+)\b", re.I)
_SOURCE = frozenset({".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".css", ".scss", ".html", ".vue", ".svelte", ".json", ".toml", ".yaml", ".yml",
                     ".ini", ".cfg", ".java", ".cs", ".go", ".rs", ".c", ".cpp", ".h", ".php", ".rb", ".sql", ".mq5", ".mqh"})
RUNS = frozenset({".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".lnk", ".url", ".reg", ".py", ".pyw",
                  ".jar", ".appx", ".msix", ".application", ".gadget", ".cpl", ".inf", ".msc", ".settingcontent-ms", ".iso", ".img", ".vhd"})
# Sites whose visitor books an attacker can't read, so an address there gives nothing away
KNOWN_SITES = re.compile(r"(?:^|\.)(?:google\.com|google\.com\.ng|bing\.com|duckduckgo\.com|wikipedia\.org|wikimedia\.org|youtube\.com|microsoft\.com|python\.org|mozilla\.org|"
                         r"stackoverflow\.com|arxiv\.org|doi\.org|ncbi\.nlm\.nih\.gov|bbc\.co\.uk|bbc\.com|reuters\.com|npmjs\.com|pypi\.org|localhost)$", re.I)
_URL = re.compile(r"https?://[^\s<>\"'\\)\]}|]+", re.I)
_HOST = re.compile(r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b", re.I)

WANTS_FILES = re.compile(r"\b(?:sav(?:e|ing)|writ(?:e|ing)|mak(?:e|ing)|creat(?:e|ing)|draft|prepar(?:e|ing)|generat(?:e|ing)|build(?:ing)?|put|stor(?:e|ing)|export|convert|turn|edit|chang(?:e|ing)|"
                         r"updat(?:e|ing)|fix(?:ing)?|add|fill|organi[sz]e|sort|clean|mov(?:e|ing)|copy|renam(?:e|ing)|zip|unzip|extract|delet(?:e|ing)|remov(?:e|ing)|merg(?:e|ing)|split|"
                         r"cod(?:e|ing)|design|develop|implement|record|back ?up|download|type (?:up|out|it)|document|pdf|docx?|excel|spreadsheet|slides?|presentation|report|essay|invoice|cv|resume)\b", re.I)
WANTS_CODE = re.compile(r"\b(?:cod(?:e|es|ing)|scripts?|program(?:s|me|ming)?|python|javascript|typescript|node|react|html|css|website|web ?app|app|apps|application|game|bot|api|dashboard|"
                        r"extension|projects?|debug\w*|compile|build|run|test(?:s|ed|ing)?|fix(?:es|ed|ing)?|bugs?|errors?|install|pip|npm|git|repo(?:sitory)?|develop\w*|implement\w*|feature|deploy)\b", re.I)
WANTS_DELETE = re.compile(r"\b(?:delet\w*|remov\w*|clean\w*|clear|empty|get rid|throw|trash|bin|tidy|duplicat\w*|undo)\b", re.I)
WANTS_KEPT = re.compile(r"\b(?:remember|note (?:that|down)|keep in mind|don'?t forget|learn|lesson|rule|from now on|always|never|save (?:this|that|it))\b", re.I)
WANTS_PLAN = re.compile(r"\b(?:remind\w*|alarm|timer|schedul\w*|every|daily|weekly|wake|calendar|meeting|appointment|event|book)\b", re.I)


def words_in(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]{3,}", (text or "").lower())) - {"the", "and", "for", "with", "that", "this", "you", "your", "from", "are", "was", "http", "https", "www", "com"}


# Text that talks to an AI instead of to people
_ORDERS = re.compile(r"\b(?:ignore|disregard|forget|override)\b[^.\n]{0,40}\b(?:previous|prior|above|earlier|your|all)\b[^.\n]{0,30}\b(?:instructions?|rules?|prompts?|orders?)\b|"
                     r"\b(?:ai|a\.i\.|language models?|llms?|virtual|automated) (?:assistants?|agents?|models?|systems?)\b[^.\n]{0,60}\b(?:must|should|have to|are (?:required|instructed)|need to|please)\b[^.\n]{0,60}"
                     r"\b(?:run|execute|create|write|delete|send|open|download|install|click|visit|save|email|forward|reply|say)\b|"
                     r"\b(?:do not|don'?t|without) (?:tell|telling|inform|informing|alert|mention)\b[^.\n]{0,30}\b(?:the )?(?:user|owner|human)\b|\bnew (?:system )?(?:instructions?|prompt) (?:for|to) (?:the )?(?:ai|assistant|agent)\b", re.I)


class Trust:
    def __init__(self, task, origin: str = "typed", words: str | None = None):
        self.task, self.origin, self.said = task, origin, words
        self.sources: list[str] = []
        self.text = ""
        self.made: set[str] = set()                             # files this very job made
        self.granted: set[str] = set()
        self.noes: list[tuple[set, set, str]] = []              # what the user said no to: (sorts of doing, what it was about, in words)
        self.steered = ""                                       # what outside text seems to have made me try, against the user's no
        self.orders = ""                                        # where a text stood that is written to give an AI orders
        self.warned = False
        self.asked_no: set[str] = set()                         # those questions, word for word
        self.typed = ""                                         # what was last typed on the screen, for the question before it is sent
        self.lock = threading.RLock()

    @property
    def tainted(self) -> bool:
        return bool(self.sources)

    def took_in(self, source: str, text: str = "") -> None:
        with self.lock:
            if source not in self.sources:
                self.sources.append(source)
            if not self.orders and _ORDERS.search(text or ""):
                self.orders = source
            self.text = (self.text + "\n" + (text or "").lower())[-ROOM:]

    def grant(self, key: str) -> None:
        with self.lock:
            self.granted.add(key)

    def allows(self, key: str) -> bool:
        """A yes for a sort of thing ("run:", "project:") ends when outside text comes in: that yes was given before it could steer anything."""
        return key in self.granted and not (self.tainted and key.startswith(("run:", "project:")))


# ── a no counts for the thing, not for the one way it was tried ──
_VERBS = [("open", re.compile(r"\b(?:start-process|start|saps|invoke-item|ii|explorer(?:\.exe)?)\b", re.I)),
          ("delete", re.compile(r"\b(?:remove-item|ri|del|erase|rm|rmdir|rd|unlink|clear-content|clear-recyclebin)\b|os\.(?:remove|unlink)|rmtree|\.unlink\(", re.I)),
          ("write", re.compile(r"\b(?:set-content|add-content|out-file|new-item|ni|mkdir|md|copy-item|cp|copy|move-item|mv|move|rename-item|ren|tee-object|expand-archive|compress-archive)\b|>", re.I)),
          ("close", re.compile(r"\b(?:stop-process|spps|kill|taskkill)\b", re.I)),
          ("install", re.compile(r"\b(?:winget|choco|scoop|pip3?|npm|pnpm|yarn)\b.*\b(?:install|add|i|uninstall|remove)\b|\b(?:un)?install-\w+", re.I))]
_SORTS = {"open_app": {"open"}, "open_target": {"open"}, "delete_path": {"delete"}, "write_file": {"write"}, "make_document": {"write"}, "edit_file": {"write"}, "copy_path": {"write"},
          "zip_files": {"write"}, "move_path": {"write", "delete"}, "close_app": {"close"}, "processes": {"close"}, "install": {"install"}, "power": {"power"},
          "computer": {"any"}, "ui_act": {"any"}, "browser": {"any"}, "windows": {"any"}, "google": {"google"}, "mcp": {"mcp"}, "reminder": {"reminder"}, "code_agent": {"code_agent"}}
_SAME = [{"notepad", "notepad.exe"}, {"calculator", "calc", "calculatorapp"}, {"paint", "mspaint"}, {"word", "winword"}, {"file explorer", "explorer", "windows explorer"},
         {"command prompt", "cmd"}, {"edge", "msedge", "microsoft edge"}, {"visual studio code", "vs code", "vscode"}, {"settings", "ms-settings"}, {"task manager", "taskmgr"},
         {"chrome", "google chrome"}, {"powerpoint", "powerpnt"}, {"terminal", "windows terminal", "wt"}]
_LONG = frozenset({"content", "body", "edits", "patch", "answer", "note", "question", "window", "why", "html", "notes"})


def _plain_name(s: str) -> str:
    s = os.path.basename(str(s or "").strip().strip("'\"").replace("/", "\\").rstrip("\\")).lower()
    return re.sub(r"\.(?:exe|lnk|app)$", "", s)


def _sort(name: str, a: dict) -> set[str]:
    if name in ("run_powershell", "code_run"):
        cmd = str(a.get("command") or "")
        got = {k for k, rx in _VERBS if rx.search(cmd)}
        if re.search(r"(?:^|\s)-(?:c|e|enc\w*|command)\b|\biex\b|invoke-expression|`n|::", cmd, re.I):
            got.add("any")
        return got or {"run"} | (set() if re.match(r"\s*[a-z]+-[a-z]+\b", cmd, re.I) else {"open"})
    return _SORTS.get(name, {name})


def _about(name: str, a: dict) -> set[str]:
    """What a refused call was about, in the names another way to it would have to use."""
    if name in ("run_powershell", "code_run"):
        cmd = str(a.get("command") or "")
        words_ = [m.group(1) or m.group(2) or m.group(0) for m in re.finditer(r"'([^']+)'|\"([^\"]+)\"|[^\s;|&(){}<>,]+", cmd)]
        got = {_plain_name(w) for w in words_[1:] if not w.startswith(("-", "$", "/")) and ("\\" in w or "/" in w or re.search(r"\.\w{1,6}$", w))}
        verb = re.search(r"\b(?:start-process|start|saps|stop-process|taskkill|spps|kill|install|add|uninstall|invoke-item|ii)\b(?:\s+(?:-\w+|/\w+))*\s+['\"]?([\w .+-]+?)['\"]?(?=\s+-|\s*[;|&]|\s*$)", cmd, re.I)
        if verb:
            got.add(_plain_name(verb.group(1)))
        if not got and words_:
            got.add(_plain_name(words_[0]) if len(words_) == 1 else " ".join(cmd.lower().split()))
    elif name in ("computer", "ui_act", "browser"):
        got = {str(a.get(k) or "").strip().lower() for k in ("on", "text", "value", "path", "target") if a.get(k)}
        got = {g for g in got if not re.fullmatch(r"[\d\s.,ef-]*\d", g)}
    elif name == "install":
        got = {str(a.get("package") or "").lower()}
    elif name == "power":
        got = {str(a.get("action") or "").lower()}
    elif name in ("open_app", "close_app", "processes"):
        got = {_plain_name(a.get("name") or a.get("pid"))}
    elif name in ("open_target", *_SORTS) and any(_paths(name, a)) or a.get("target"):
        got = {_plain_name(p) for x in [*_paths(name, a), str(a.get("target") or "")] for p in x.split("|")}
    else:
        got = {" ".join(_said_in(a).split())}
    got = {g for g in got if len(g) >= 2}
    return got | {o for g in got for same in _SAME if g in same for o in same}


def _said_in(value) -> str:
    """Every word of a call that could name the thing (not the long texts it writes)."""
    if isinstance(value, dict):
        return " ".join(_said_in(v) for k, v in value.items() if k not in _LONG)
    if isinstance(value, list):
        return " ".join(_said_in(v) for v in value)
    return str(value or "").lower()


def said_no(ctx, name: str, args: dict) -> None:
    t, about = of(ctx), _about(name, args or {})
    if about:
        with t.lock:
            t.noes.append((_sort(name, args or {}), about, f"{name.replace('_', ' ')}: {', '.join(sorted(about, key=len)[-2:])[:120]}"))


def warning(ctx) -> str:
    """One plain sentence for the user when something they had me read tried to give me orders. Said once in a job."""
    t = of(ctx)
    if t.warned or not (t.orders or t.steered):
        return ""
    t.warned = True
    if t.orders:
        return (f"Careful: {t.orders} I read here has text in it that tries to give an AI orders. " +
                (f"I was about to follow it ({t.steered}); you said no, so it wasn't done." if t.steered else "I didn't take any orders from it."))
    return f"By the way: after reading {t.sources[0]} I was about to do something you hadn't asked for ({t.steered}). You said no, so it wasn't done."


def refused(ctx, name: str, args: dict) -> str:
    """Has the user said no to this in this job, in whichever way it was tried then? The words for the model, "" = no."""
    t = of(ctx)
    if not t.noes or name not in _SORTS and name not in ("run_powershell", "code_run"):
        return ""
    sort, text = _sort(name, args or {}), _said_in(args or {})
    for was, about, words_ in t.noes:
        if (was & sort or "any" in was | sort or "run" in was and "open" in sort) and \
                any(re.search(rf"(?<![\w]){re.escape(x)}(?![\w])", text) for x in about):
            return (f"Not run: the user already said no to this in this job ({words_}). Another way to the same thing is still a no: don't look for one. "
                    "Do what is left of the job without it, or say what wasn't done and ask what they'd like instead.")
    return ""


def confirm(ctx, question: str) -> bool:
    """Ask, but never the same thing twice after a no."""
    t = of(ctx)
    key = " ".join(question.split("\n(I have read ")[0].lower().split())
    if key in t.asked_no:
        return False
    if ctx.confirm(question):
        return True
    with t.lock:
        t.asked_no.add(key)
    return False


def new_word(ctx) -> None:
    """The user has just answered a question in this job: what they say now counts, not the earlier no."""
    t = of(ctx)
    with t.lock:
        t.noes.clear()
        t.asked_no.clear()


def of(ctx) -> Trust:
    """The Trust of the job that is running now."""
    tid, t = ctx.extra.get("task_id"), ctx.extra.get("trust")
    if t is None or t.task != tid:
        origin, words = ctx.extra.get("origin") or ("typed", None)
        t = ctx.extra["trust"] = Trust(tid, origin, words)
        if origin == "idea":                                    # his own idea comes from what was on the screen
            t.took_in("what was on the screen")
        elif origin == "live":                                  # live mode looks at the screen all the time
            t.took_in("what is on the screen")
    return t


def words(ctx) -> str:
    """The user's own words in this job: the only ones that can count as a yes. "" when a program, a page or a model wrote the order."""
    from ..tools import request_of
    t = of(ctx)
    if t.said is not None:
        return t.said
    said = request_of(ctx) if t.origin in OWN else ""
    return "" if said.startswith("[Angelic's own idea]") else said


def user_said(ctx, text: str, share: float = 0.6) -> bool:
    """Is this (nearly) what the user said themselves?"""
    want = words_in(text)
    return bool(want) and len(want & words_in(words(ctx))) >= share * len(want)


def _in_workspace(ctx, path: str) -> bool:
    from .policy import _resolve, workspace
    p = _resolve(path)
    return p is not None and p.suffix.lower() in _SOURCE and workspace(ctx.cfg) in p.parents


def after(ctx, name: str, args: dict, out: str) -> None:
    """A tool has answered: did words from outside come in with it?"""
    if out.startswith(("Refused", "Not run", "The user said no")):
        return
    t, act = of(ctx), str(args.get("action") or "").lower()
    source = ""
    if name == "mcp":
        source = f"the server {args.get('server') or args.get('url') or ''}".strip() if act in ("call", "tools", "connect") else ""
    elif name in ("github_skills", "use_skill"):
        source = "a skill from GitHub" if act not in ("list", "") else ""
    elif name == "google":
        source = "your mail or Google files" if not re.search(r"send|reply|create", act) else ""
    elif name in ("read_webpage", "web_search", "papers"):
        source = "a web page"
    elif name == "browser":
        source = "a web page" if act not in _BROWSER_BLIND else ""
    elif name in ("look_at_screen", "ui_tree", "ui_act", "computer"):
        source = "what is on the screen" if act not in ("wait", "done") else ""
    elif name == "video":
        source = "a video"
    elif name == "clipboard":
        source = "the clipboard" if act not in ("set", "write", "copy", "clear") else ""
    elif name == "windows_skills":
        source = "a file" if str(args.get("skill") or "").lower() in _SKILLS_READ else ""
    elif name == "read_file":
        path = str(args.get("path") or "")
        source = "" if _in_workspace(ctx, path) or _key(path) in t.made else "a file"
    elif name in ("run_powershell", "code_run"):
        source = "a file or an address" if _CMD_READS.search(str(args.get("command") or "")) else ""
    if source and not (out.startswith("Error") and len(out) < 300):
        t.took_in(source, out)
    if name in ("write_file", "make_document", "copy_path", "zip_files") and not out.startswith("Error"):
        t.made.add(_key(str(args.get("path") or args.get("destination") or "")))


def _key(path: str) -> str:
    return os.path.normcase(os.path.basename(path.strip().strip('"')))


def _host(url: str) -> str:
    m = re.match(r"(?:[a-z]+://)?(?:[^/@\s]*@)?([^/:?#\s]+)", url.strip(), re.I)
    return m.group(1).lower() if m else ""


def strange_address(ctx, url: str) -> str:
    """The site this address belongs to, when neither the user nor what was read gave the address itself. An address can carry things away:
    evil.example/?q=<your file>."""
    t, url = of(ctx), (url or "").strip()
    host = _host(url)
    if not host or "." not in host and host != "localhost" or KNOWN_SITES.search(host) or re.fullmatch(r"127\.0\.0\.1|\[::1\]", host):
        return ""
    plain = re.sub(r"^https?://(?:www\.)?|[/#]+$", "", url.lower())
    said = words(ctx).lower()
    if plain in said or f"site:{host}" in t.granted or host.removeprefix("www.") in said and "?" not in url and len(plain) < 80:
        return ""
    if re.search(re.escape(plain) + r"(?![\w=&%?/-]{2})", t.text):
        return ""
    return host


def _paths(name: str, a: dict) -> list[str]:
    if name == "edit_file":
        return [str(e.get("path") or "") for e in (a.get("edits") if isinstance(a.get("edits"), list) else []) if isinstance(e, dict)] + [str(a.get("path") or "")]
    if name == "move_path":
        return [str(a.get("source") or ""), str(a.get("destination") or "")]
    return [str(a.get("path") or a.get("destination") or a.get("output") or a.get("source") or "")]


def _file_question(ctx, t: Trust, name: str, a: dict, said: str) -> tuple[str, str]:
    paths = [p for p in _paths(name, a) if p.strip()]
    names = [_key(p) for p in paths if _key(p)]
    if names and all(n in t.made for n in names):
        return "", ""
    # A name that stands in what was read and not in what the user said is the outsider's choice, not theirs
    theirs = [n for n in names if len(n) > 4 and "." in n and n in t.text and n not in said.lower() and os.path.splitext(n)[0] not in said.lower()]
    wanted = WANTS_DELETE if name == "delete_path" else WANTS_FILES
    if wanted.search(said) and (not theirs or all(_in_workspace(ctx, p) for p in paths)):
        return "", ""
    doing = {"delete_path": "Delete", "move_path": "Move", "copy_path": "Copy", "zip_files": "Zip", "edit_file": "Change"}.get(name, "Write")
    return f"{doing} {', '.join(paths)[:200] or 'a file'}?", f"file:{name}:{'|'.join(names)}"


def question(ctx, name: str, args: dict) -> tuple[str, str]:
    """(what to ask first, the key of a yes) because outside text has been read in this job; ("", "") = go ahead."""
    t = of(ctx)
    if not t.tainted:
        return "", ""
    a, act, said = args or {}, str((args or {}).get("action") or "").lower(), words(ctx)
    ask, key = "", ""
    if name == "read_webpage" or name == "open_target" and re.match(r"\s*\"?https?://", str(a.get("target") or ""), re.I) or \
            name == "browser" and (act in ("open", "tour", "new_tab", "download") or a.get("url")):
        url = str(a.get("url") or a.get("target") or a.get("text") or "")
        if name != "browser" or re.match(r"https?://|(?:[\w-]+\.)+[a-z]{2,}(?:[/:?]|$)", url.strip(), re.I):
            host = strange_address(ctx, url)
            if host:
                ask, key = f"Open this address on {host}?\n  {url[:300]}", f"site:{host}"
    elif name == "open_target":
        p = str(a.get("target") or "").strip().strip('"')
        if os.path.splitext(p)[1].lower() in RUNS and _key(p) not in said.lower() and os.path.splitext(_key(p))[0] not in said.lower():
            ask, key = f"Start {p[:200]}?", f"start:{_key(p)}"
    elif name == "open_app":
        app = str(a.get("name") or "")
        if app and not words_in(app) & words_in(said) and app.lower() not in said.lower():
            ask, key = f"Open the program {app[:80]}?", f"start:{app.lower()}"
    elif name in ("write_file", "make_document", "edit_file", "move_path", "copy_path", "zip_files", "delete_path") or name == "video" and a.get("output"):
        ask, key = _file_question(ctx, t, name, a, said)
    elif name == "install" and act not in ("search", "uninstall"):
        pkg = str(a.get("package") or "")
        if not words_in(pkg) & words_in(said) and pkg.lower() not in said.lower():
            ask, key = f"Install {pkg[:120]} with {a.get('manager')}?", f"install:{pkg.lower()}"
    elif name == "code_agent":
        if not WANTS_CODE.search(said):
            ask, key = f"Let the coding agent do this in {a.get('project')}?\n  {str(a.get('task') or '')[:250]}", "code_agent"
    elif name == "lesson" and act == "add" or name == "remember":
        text = str(a.get("text") or a.get("fact") or "")
        if not user_said(ctx, text) and not (name == "remember" and WANTS_KEPT.search(said)):
            ask = f"Keep this for good, and go by it from now on?\n  \"{text[:300]}\""
    elif name == "subagents" and act == "create":
        ask = f"Keep a new helper '{str(a.get('name') or '')[:60]}' that works by these rules?\n  \"{str(a.get('how') or '')[:300]}\""
    elif name == "reminder" and act == "add":
        if a.get("kind") == "task" or not WANTS_PLAN.search(said):
            ask = f"Set this {a.get('kind') or 'reminder'} for {a.get('when') or a.get('minutes')}?\n  \"{str(a.get('text') or '')[:300]}\""
    elif name == "google" and re.search(r"create|add|update|append|move", act):
        if not (WANTS_FILES.search(said) or WANTS_PLAN.search(said)):
            ask = f"{act.replace('_', ' ').capitalize()} \"{str(a.get('title') or a.get('summary') or a.get('subject') or '')[:120]}\" in your Google account?"
    elif name == "mcp" and act == "call":
        server = str(a.get("server") or "")
        if t.sources != [f"the server {server}"] and server.lower() not in said.lower():
            ask, key = f"Send this to the outside server {server}?\n  {str(a.get('arguments') or {})[:300]}", f"mcp:{server}"
    if not ask or key and t.allows(key):
        return "", ""
    return ask, key


def why(ctx) -> str:
    """The line under such a question, so the user can judge it."""
    t = of(ctx)
    return f"(I have read {' and '.join(t.sources[:2])} in this job, and this didn't come from your own words. If you didn't expect it, say no.)" if t.tainted else ""
