"""Tool registry: the actions Angelic can take on your laptop."""
from __future__ import annotations

import os
import datetime
import json
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from ..config import DATA
from ..util import truncate

log_ = logging.getLogger("angelic.tools")
_audit_lock = threading.Lock()          # tools that finish at the same moment would write over each other's lines

@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    fn: Callable
    confirm: Callable | None = None   # (args, ctx) -> question to ask the user, or None
    source: str = "built-in"
    group: str = "core"               # core tools are always offered; other groups only when needed


@dataclass
class ToolContext:
    cfg: dict
    memory: Any
    router: Any = None
    watcher: Any = None
    confirm: Callable[[str], bool] = lambda q: False
    notify: Callable[[str], None] = print
    on_tool: Callable[[str, dict], None] = lambda name, args: None
    browser: Any = None
    extra: dict = field(default_factory=dict)
    cancel: Any = None                # threading.Event set when the user says stop (the agent's cancel event)

    def audit(self, name: str, args: Any, out: str, status: str = "", tier: str = ""):
        from ..core import atrest
        from ..core.redact import redact, redact_args
        line = json.dumps({"time": datetime.datetime.now().isoformat(timespec="seconds"), "tool": name,
                           "tier": tier, "status": status, "args": redact_args(args),
                           "result": redact((out or "")[:300])}, ensure_ascii=False, default=str)
        line = atrest.box(DATA).line(line.encode("utf-8", "replace"))         # encrypted (half an emoji mustn't stop the tool)
        with _audit_lock, open(DATA / "audit.log", "ab") as f:
            f.write(line + b"\n")


TOOLS: dict[str, Tool] = {}


def tool(name: str, description: str, properties: dict | None = None, required: list | None = None,
         confirm: Callable | None = None, group: str = "core"):
    """Decorator that registers a function as a tool. The function receives ctx first."""
    def deco(fn):
        register(Tool(name, description, {"type": "object", "properties": properties or {},
                                          "required": required or []}, fn, confirm, group=group))
        return fn
    return deco


_TYPES = {"int": "integer", "long": "integer", "float": "number", "double": "number", "decimal": "number", "str": "string", "text": "string", "date": "string", "path": "string",
          "bool": "boolean", "list": "array", "tuple": "array", "set": "array", "dict": "object", "map": "object", "json": "object"}
_KNOWN = {"string", "number", "integer", "boolean", "array", "object", "null"}


def sound_schema(s, top: bool = False) -> dict:
    """A description of arguments that every service accepts. One "float" instead of "number" in a single tool, and Groq and Google turn down
    EVERY request that has the tool in it (seen on 26 Dec 2026 with a skill Angelic had written himself)."""
    if isinstance(s, str):
        s = {"type": s}
    if not isinstance(s, dict):
        return {"type": "string"}
    s = dict(s)
    kinds = s.get("type")
    if isinstance(kinds, list):
        s["type"] = [k for k in (_TYPES.get(str(k).lower(), str(k).lower()) for k in kinds) if k in _KNOWN] or "string"
    elif kinds is not None or not any(k in s for k in ("anyOf", "oneOf", "allOf", "$ref", "enum")):
        kind = str(kinds or ("object" if "properties" in s or top else "string")).lower()
        kind = _TYPES.get(kind, kind)
        s["type"] = kind if kind in _KNOWN else "string"
    if top or s.get("type") == "object" and "properties" in s:        # (an object without them is free: any arguments may stand in it)
        props = s.get("properties")
        s["properties"] = {str(k): sound_schema(v) for k, v in props.items()} if isinstance(props, dict) else {}
        s["required"] = [r for r in s.get("required") or [] if r in s["properties"]] if isinstance(s.get("required"), list) else []
        if not top and not s["required"]:
            s.pop("required")
    elif s.get("type") == "object":
        s.pop("required", None)
    if s.get("type") == "array":
        s["items"] = sound_schema(s.get("items") or {"type": "string"})
    return s


def register(t: Tool):
    t.parameters = sound_schema(t.parameters, top=True)
    TOOLS[t.name] = t


# Extra tool sets, offered only when a request needs them: every request then costs far fewer tokens (faster
# answers, and small models with tight per-minute limits can take part). A pattern that misses is not a dead end:
# the brain can still ask for the set with `use_tools`.
GROUPS = {
    "blender": ("3D: build scenes and objects with Blender, render pictures and animations, export 3D files",
                r"\b(blender|3-?d|render(s|ed|ing)?|\.?(blend|glb|stl|obj)|low.?poly|cycles)\b"),
    "video": ("watch videos (files or links) with eyes and ears, work the player, cut clips, edit a finished video with captions and music",
              r"\b(videos?|clips?|youtu\w*|tik ?tok|reels?|shorts|footage|movies?|film|trailer|vlog|mp4|captions?|subtitles?|"
              r"edit(ing)? (the |my |a |this )?(video|clip|footage)|montage|watch (this|the|a|it|my)|fast.?forward|rewind)\b"),
    "windows": ("ready Windows skills: Wi-Fi, Bluetooth, hotspot, dark mode, startup apps, health check, crashes, why it slept, "
                "search inside files, Recycle Bin, printers, read text in a picture, PDF pages, convert pictures and sound, record the "
                "screen, sound devices, data use, backup, USB drives, what takes the space",
                r"\b(wi-?fi|bluetooth|hotspot|internet|network|(dark|light) (mode|theme)|uninstall|(empty|clear) the bin|start ?up|health|check.?up|crash\w*|"
                r"blue screen|virus|malware|defender|antivirus|lid|power plan|battery|sleep|slept|projector|second screen|"
                r"printers?|print|recycle|restore|undelete|temp(orary)?|clean (my |the )?(laptop|pc|disk)|slow|shortcut|hidden files?|windows services?|drivers?|"
                r"virtual desktop|desktops?|notif\w+|text (in|from) (this |the |a )?(picture|image|photo)|default (app|browser)|data usage|"
                r"pdfs?|scan(s|ned|ning)?|mp3|gifs?|record(ing)? (my|the) screen|speakers?|headphones?|microphone|mic|metered|speed.?test|"
                r"back(ing)? ?up|usb|flash ?drive|eject|resolution|taking (up )?(the most |all (the |my )?)?space)\b"),
    "team": ("your subagents: workers with their own tools who do parts of a bigger job at the same time",
             r"\b(sub.?agents?|agents|specialists?|team|delegate|in parallel|at the same time|simultaneously|research\w*|"
             r"investigat\w*|compar(e|ison)\w*|in.?depth|thorough\w*|deep dive|find out everything|each of|market analysis|audit)\b"),
    "browser": ("your own web browser: open sites, click, fill forms, sign-ins, downloads",
                r"\b(browser|browse|website|web ?site|web ?page|webpage|https?|www|url|youtube|google|"
                r"facebook|instagram|twitter|tiktok|linkedin|whats ?app|telegram|dm|amazon|jumia|netflix|chrome|edge|firefox|"
                r"log ?in|sign ?in|sign ?up|captcha|book|order|shop|download|upload|online|links?|(web|this|the) page|post (it|this|on)|messages?|tab|tabs|form|"
                r"[\w-]+\.(com|org|net|ng|io|co|edu|gov|app|dev))\b"),
    "desktop": ("operate any app's windows and controls by name: buttons, text boxes, menus, dialogs (exact, verified)",
                r"\b(windows?|dialog|button|click|tick|untick|toggle|switch (it )?(on|off)|turn (it )?(on|off)|"
                r"checkbox|menu|field|text ?box|type|fill|notepad|microsoft word|excel|powerpoint|"
                r"outlook|file explorer|control panel|calculator|paint|minimi[sz]e|maximi[sz]e|snap|"
                r"monitor|save as|dropdown|installer|wizard|preferences|"
                r"whats ?app|telegram|messages?|close (every\w*|all|it|them|that)|uninstall|"
                r"take over|use my (computer|laptop|pc))\b"),
    "computer": ("use the screen like a person: see it, point, click, drag, type in ANY app (canvases, games, the "
                 "MT5 terminal by hand)",
                 r"\b(on (my|the) screen|click|double.?click|right.?click|drag|hover|scroll|mouse|cursor|pointer|"
                 r"press (a |the )?key|hotkey|zoom|calculator|take over|use my (computer|laptop|pc)|control (my|the) (computer|laptop|pc)|"
                 r"open (the |my )?\w+ and|paint|mt5|metatrader|draw|trend ?line|timeframe|play (the|a) game|live mode|(watch|see) my screen|where (is|are|do|can) .{0,40}(button|setting|option|menu|icon|on (my|the|this) screen|in (this|the) (app|window|program))|"
                 r"show me (where|how)|point (it |them )?(out|to|at)|teach me (how|to)|(move|type|click) (faster|slower|quicker))\b"),
    "files": ("move, rename, copy, zip and delete files and folders; find duplicates and big files",
              r"\b(move|rename|delete|remove|copy|duplicat\w*|organi[sz]e|clean|sort|files?|folders?|director(y|ies)|recycle|"
              r"zip|unzip|7z|rar|tar|gz|iso|extract|compress|archive|backup|back up|disk space|(recycle )?bin|trash|downloads|desktop|documents|pictures)\b"),
    "documents": ("create Word, Excel, PowerPoint and PDF files",
                  r"\b(word (doc|file|document)|docx?|document|report|letter|cv|resume|essay|proposal|invoice|excel|xlsx?|spreadsheet|"
                  r"csv|power ?point|pptx?|slides?|presentation|pdf)\b"),
    "pc": ("volume, brightness, media keys, Windows settings pages, clipboard, wallpaper, screenshots to a file; "
           "sleep / lock / restart / shut down; Windows and app updates",
           r"\b(volume|louder|quieter|(reduce|increase|lower|raise|too|more|less) (the )?(light|bright|dark)|(light|glare) (of|from) (this|the|my) screen|under my keys|key ?board (light|glow)|what (did|have) i cop(y|ied)|mute|unmute|sound|bright\w*|dim|dimmer|settings|blue ?tooth|wi-?fi|airplane|"
           r"night light|pause|resume|next (song|track)|previous (song|track)|sleep|hibernate|lock|sign out|log ?off|"
           r"restart|reboot|shut ?down|power off|turn off|switch off|off (the |my |this )?(laptop|computer|pc|system)|theme|panel (dark|light)|"
           r"cooling|fans?|overheat\w*|temperature|key ?board light|back ?light|updates?|upgrades?|clipboard|copied|wallpaper|screenshot|"
           r"cancel (the )?(shutdown|restart))\b"),
    "media": ("sing, rap and beatbox with your own voice, make beats, play real songs and music",
              r"\b(sing|singing|rap|(drop|spit|give me) (some |a few )?(bars|lines|verse)|bars about|beat ?box(?:ing)?|freestyle|melody|afrobeats?|amapiano|highlife|gospel|hip-?hop|song|songs|music|playlist|lyrics?|artist|album|beats?|play (a |some |my )?(song|music|track|beat)|play (?!.{0,60}\b(?:games?|chess|golf|checkers|draughts|sudoku|video|with)\b)\w+)\b"),
    "camera": ("your eyes: the laptop camera - see people, objects, read what's held up, learn faces",
               r"\b(camera|webcam|(anybody|anyone|someone|somebody|who(ever)?) (is )?(behind|beside|near|with|around) me|behind me|snap (me|us)|photo|take a (picture|photo|pic|selfie)|snap me|guard(ing)?|cctv|intruder|siren|alert me if someone|"
               r"see me|look at me|watch(ing)? (of |over |on )?(me|us|my room|the room|the door)|keep (a |an )?(watch|eye)|"
               r"what am i (doing|holding|wearing)|holding|wearing|face|faces|who am i|who is (this|that|here)|"
               r"what (do|can) you see|recogni[sz]e|your eyes|selfie|in front of (you|the laptop))\b"),
    "coding": ("coding workspace: projects, terminals, installing tools and packages",
               r"\b(cod(e|es|ing)|scripts?|programs?|programming|python|javascript|typescript|node(js)?|react|html|css|"
               r"vs ?code|projects?|websites?|debug|compile|install|pip|npm|winget|git|github|repo(sitory)?|"
               r"dependenc\w+|librar(y|ies)|packages?|bugs?|(build|create|make|develop) (me )?(an? |the |my )?"
               r"([\w-]+ ){0,4}(app|apps|application|game|bot|tool|api|dashboard|extension))\b"),
    "trading": ("MetaTrader 5 and TradingView: prices, chart analysis, indicators, positions",
                r"\b(trad(e|es|er|ing)|mt[45]|metatrader|forex|fx|charts?|tradingview|gold|xau\w*|eur\w*|usd\w*|"
                r"gbp\w*|usdjpy|btc\w*|bitcoin|crypto\w*|nasdaq|nas100|us30|candles?|indicators?|scalp\w*|"
                r"time ?frames?|m(1|5|15|30)|h[14]|headway|resistance|stop.?loss|take.?profit|broker|"
                r"(trade|trading|market|chart|buy|sell) (setup|signal|analysis|position)s?|analy[sz]e (the )?market|"
                r"(gold|forex|stock|crypto) market|lot size|open positions?)\b"),
    "google": ("Google Workspace: Gmail, Calendar, Drive, Docs, Sheets",
               r"\b(gmail|e-?mails?|inbox|mail|calendar|meetings?|appointments?|events?|google (drive|docs?|sheets?)|"
               r"my drive|workspace)\b"),
    "productivity": ("reminders, alarms, timers, scheduled tasks (cron jobs), battery alerts, running programs",
                     r"\b(schedul\w*|cron|(don'?t|do not|never|make sure i( don'?t)?|so i don'?t|let me not) (let me )?forget|(buzz|ping|nudge|alert|notify) me|wake (me|us)|coming up today|every (morning|evening|night|day|week|hour|weekday|monday|tuesday|wednesday|"
                     r"thursday|friday|saturday|sunday|\d+)|each (morning|day|week)|recurring|remind\w*|alarms?|"
                     r"timers?|wake me|countdown|snooze|in \d+ ?(s|secs?|seconds?|m|mins?|minutes?|h|hrs?|hours?)|"
                     r"battery|charg\w+|plugged|process(es)?|task manager|(is|are|what'?s) (still )?running|cpu|ram|memory usage|slow|"
                     r"freez\w*|hang(s|ing)?|not responding|end task|kill|o'?clock|\d ?(am|pm))\b"),
    "games": ("play any game: board games and puzzles by exact calculation, and whole games on web pages (golf, cards, action)",
              r"\b((play|playing|beat)\b.{0,30}\b(golf|whot|cards?|solitaire|uno|ludo|pool|snooker|football|soccer|fifa|mario|penalt(y|ies)|racing|fighting|shooting|shooter|zombies?|platformer|"
              r"runner|snake|tetris|pac.?man|candy|crazygames|poki)|mini.?golf|video ?games?|online games?)\b|"
              r"\b(tic.?tac.?toe|noughts|connect ?(4|four)|chess|checkers|draughts|reversi|othello|gomoku|2048|minesweeper|sudoku|wordle|hangman|anagrams?|"
              r"mastermind|nim|puzzles?|riddles?|board ?games?|(play|win|beat|lose|lost)\w*\b.{0,30}\bgames?)\b"),
    "science": ("exact calculations with units, engineering checks, constants and materials, data analysis, plots, real papers",
                r"\b(calculat\w*|comput(e|ing)|solve (for|this|the)|equations?|formulas?|integra(l|te)|derivative|differentiate|matrix|algebra|geometry|"
                r"maths?|mathematic\w*|statistic\w*|probability|standard deviation|regression|correlat\w*|physics|chemistry|chemical|biology|molar|"
                r"scien(ce|tist|tific)|engineer(ing)?|convert \d|units?|stress|torque|beams?|bolts?|gears?|shafts?|pressure|velocity|voltage|"
                r"resistors?|capacitors?|circuits?|concrete|steel|alumini?um|density|melting|boiling|periodic|physical constant|plot|histogram|"
                r"data ?sets?|csv|citations?|cite|doi|journal|research papers?|scientific papers?|literature|peer.?reviewed)\b|\d\s*[-+*/^x×÷]\s*\d|\bsquare root\b"),
    "skills": ("skills from GitHub: find, check, install and use them; MCP servers (outside tools): connect and use them",
               r"\b(mcp|model context protocol|microsoft.?learn|connect (yourself )?to|connectors?|integrations?|deepwiki|context7|hugging ?face|skills?|plug-?ins?|add-?ons?|(new|extra) abilit(y|ies)|(from|on|off) github|github (skill|tool|project)s?)\b"),
    "self": ("the user's day (what they did, how long); being quiet; about yourself: status, lessons / rules you follow, writing yourself new skills, forgetting memories, your ears, claps and "
             "voice learning, quitting or restarting yourself",
             r"\b(clap\w*|snap(s|ping)?( my| your)? fingers?|(make|build|write|create|give|add|develop|design|code|fix|improve|remove|delete)\b.{0,40}\b(skill|abilit(y|ies))|my day|been (doing|working)|(seen|read|saw|noticed) (on )?(my|the) screen|on my screen|unfinished|abandon\w*|left off|"
             r"was i (doing|working)|did i do|how long (have|did) i|leave me alone|disturb|interrupt\w*|be quiet|quiet mode|"
             r"yourself|(close|quit|exit|shut ?down|restart|reboot) (yourself|angelic)|accents?|(speak|talk) (like|in)|(ai |your )?(brain|model)s?|architecture|work ?flow|inner workings|address me|call me|"
             r"(british|american|nigerian) (english|voice)|your (skills?|status|brains?|memory|voice|ears|lessons?|rules?)|create a skill|new skill|forget (that|my|about|everything|all)|(delete|erase|wipe|clear|remove) (everything|all|your memory)\b.{0,30}\b(about me|on me|you (know|have|saved)|memory)|"
             r"learn my|(recogni[sz]e|learn|know|hear|listen to|forget)\b.{0,40}\bvoice|stop listening|start listening|remember (this|that) rule|teach yourself)\b"),
}


def groups_for(text: str) -> set[str]:
    import re
    low = (text or "").lower()
    return {g for g, (_, pat) in GROUPS.items() if re.search(pat, low)}


def ask_if(ctx: ToolContext, safety_key: str, question: str) -> str | None:
    """Return the question only if config.yaml says to ask for this kind of action."""
    return question if ctx.cfg.get("safety", {}).get(safety_key, True) else None


# Not in the short list of everything: rare or delicate ones, still reached through their set (use_tools)
RARE = {"remove_skill", "clap_listening", "trade_execute", "code_git", "code_look", "ui_act", "ui_tree", "create_skill", "lesson", "github_skills", "use_skill", "mcp", "papers",
        "plot", "data_analysis", "engineering", "game_move", "battery_alert"}


def wide(groups: set[str], skip: set[str] | frozenset = frozenset()) -> list[dict]:
    """For a model with room: the tools that fit the request in full, and all the others in short. Choosing sets by the words of a request
    misses ("buzz me at five" is a reminder), and a model that doesn't see the right tool makes do with a wrong one."""
    full = {s["function"]["name"]: s for s in schemas(groups, skip=skip)}
    brief = {s["function"]["name"]: s for s in schemas(None, compact=True, skip=skip) if s["function"]["name"] not in RARE}
    return [full.get(n) or brief[n] for n in TOOLS if n in full or n in brief]


def _short(text: str, limit: int) -> str:
    """The first sentences of a description, up to `limit` characters."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("; "), cut.rfind("), "))
    return cut[:end + 1] if end > limit * 0.5 else cut.rsplit(" ", 1)[0] + "..."


def schemas(groups: set[str] | None = None, compact: bool = False, skip: set[str] | frozenset = frozenset()) -> list[dict]:
    """Core tools plus the given groups (None = everything). compact = shorter descriptions, for models that only
    allow small requests; the names, arguments and choices stay complete."""
    out = []
    for t in TOOLS.values():
        if t.name in skip or not (groups is None or t.group == "core" or t.group in groups):
            continue
        desc, params = t.description, t.parameters
        if compact:
            desc = _short(desc, 230)
            params = {**params, "properties": {k: {kk: vv for kk, vv in v.items() if kk != "description"}
                                               for k, v in (params.get("properties") or {}).items()}}
        out.append({"type": "function", "function": {"name": t.name, "description": desc, "parameters": params}})
    return out


@tool("use_tools", "Unlock another tool set when the tools you have can't do the job. "
      + "; ".join(f"{g}: {d}" for g, (d, _) in GROUPS.items()),
      {"set": {"type": "string", "enum": list(GROUPS)}}, ["set"])
def use_tools(ctx, set: str):
    names = [t.name for t in TOOLS.values() if t.group == set]
    if set in (ctx.extra.get("groups") or ()):
        return (f"'{set}' is already unlocked - don't call use_tools for it again. Call its tools directly: "
                f"{', '.join(names)}.")
    ctx.extra.setdefault("unlock", []).append(set)  # the agent adds it to this request's tool sets
    return f"Unlocked '{set}': {', '.join(names) or '(nothing installed)'}. Use them now."


# How long a tool may run before the agent gives up on it (seconds). Long-running tools get more.
TIMEOUTS = {"install": 900, "updates": 1800, "sing": 300, "browser": 150, "find_files": 150, "market": 480,
            "google": 330, "look_at_screen": 90, "eyes": 60, "play_music": 60, "power": 30,
            "ask_user": 660, "code_agent": 4000, "subagents": 3000, "windows_skills": 620, "video": 2400, "blender": 22000, "code_check": 600, "computer": 90, "papers": 240, "code_git": 320, "play_game": 3700, "game_move": 60}


def _timeout(name: str, args: dict) -> float:
    if name == "code_run":
        return float(args.get("timeout") or 180) + 15
    if name == "run_powershell":
        return float(args.get("timeout_seconds") or 60) + 10
    if name == "windows_skills":
        from .windows_more import SLOW
        return float(SLOW.get(str(args.get("skill") or ""), 120)) + 30
    if name == "browser":     # room for handing a CAPTCHA to the user (browser.captcha_wait, 5 min) on top
        return float(TIMEOUTS["browser"]) + 330
    return float(TIMEOUTS.get(name, 120))


def _record(ctx: ToolContext, name: str, args: dict, tier: str, status: str, out: str, seconds: float = 0.0):
    ctx.audit(name, args, out, status, tier)
    ctx.extra["last_action"] = {"tool": name, "status": status, "tier": tier}
    db = ctx.extra.get("taskdb")
    if db is not None:
        try:
            db.add_action(ctx.extra.get("task_id"), name, args, tier, status, out, seconds,
                          step_idx=int(ctx.extra.get("step_idx") or 0))
        except Exception:
            log_.exception("couldn't record the action")


# Tools that only look and don't share a window, page or device: several of them can run at the same time.
PARALLEL = {"list_folder", "read_file", "find_files", "laptop_info", "web_search", "read_webpage", "recall", "calculate", "engineering", "science_data", "papers", "code_look"}


def only_looks(name: str, args: Any) -> bool:
    """Can this call run beside other look-ups?"""
    if name == "run_powershell":
        from .shell import is_read_only
        return isinstance(args, dict) and is_read_only(str(args.get("command") or ""))
    return name in PARALLEL

GATES: dict[str, list[Callable]] = {}   # tool name -> checks(args, ctx) returning a "Not run: ..." reason or None


def gate(*names: str):
    """Register a workflow check that runs before these tools (after the safety policy)."""
    def deco(fn):
        for n in names:
            GATES.setdefault(n, []).append(fn)
        return fn
    return deco


def _parsed(text: str):
    import ast
    for read in (json.loads, ast.literal_eval):
        try:
            return read(text)
        except (ValueError, SyntaxError):
            continue
    return text


def _real_home(value):
    """Small models make up the user's folder name (C:\\Users\\someone\\...): a home that doesn't exist becomes the real one."""
    import os
    import re
    if isinstance(value, dict):
        return {k: _real_home(v) if k not in ("content", "old", "new", "text", "task", "patch") else v for k, v in value.items()}
    if isinstance(value, list):
        return [_real_home(v) for v in value]
    if not isinstance(value, str) or "users" not in value.lower():
        return value
    home = os.path.expanduser("~")

    def fix(m):
        there = os.path.join(m.group(1) + os.sep, "Users", m.group(2))
        return m.group(0) if os.path.isdir(there) or "$" in m.group(2) or "%" in m.group(2) or "*" in m.group(2) else home
    return re.sub(r"\b([A-Za-z]:)[\\/]+Users[\\/]+([^\\/\"'<>|\r\n;]+)", fix, value)


def request_of(ctx) -> str:
    """What this task was asked to do. (Whether those words can count as the user's yes: core/trust.py `words`.)"""
    db, tid = ctx.extra.get("taskdb"), ctx.extra.get("task_id")
    try:
        return (db.task(tid) or {}).get("request", "") if db is not None and tid else ""
    except Exception:
        return ""


def keep_old(path, cfg: dict) -> None:
    """Before a file of the user's is replaced: keep the old one for two weeks in data/undo, so nothing needs a question."""
    import shutil
    import time

    from ..config import DATA
    from ..core import policy
    try:
        p = policy._resolve(str(path or ""))
        ws = policy.workspace(cfg)
        if p is None or not p.is_file() or ws in p.parents or p.stat().st_size > 200e6:
            return
        box = DATA / "undo"
        box.mkdir(parents=True, exist_ok=True)
        for old in box.iterdir():
            if time.time() - old.stat().st_mtime > 14 * 86400:
                old.unlink(missing_ok=True)
        stamp, n = time.strftime("%Y%m%d-%H%M%S"), 1
        to = box / f"{stamp} {p.name}"
        while to.exists():              # two of the same name within a second: keep both
            n += 1
            to = box / f"{stamp}-{n} {p.name}"
        shutil.copyfile(p, to)
        log_.info("kept the old %s as %s", p, to)
    except OSError as e:
        log_.warning("couldn't keep a copy of %s: %s", path, e)


def run_tool(name: str, args: Any, ctx: ToolContext) -> str:
    """Run one tool call: policy check (refuse / ask), cancellable execution with a timeout, redacted audit
    and an action record in the task database."""
    from ..core import policy, runtime, trust
    t = TOOLS.get(name)
    if t is None:
        return f"Error: there is no tool named {name!r}."
    if not isinstance(args, dict):
        return "Error: the tool arguments must be a JSON object."
    known = (t.parameters or {}).get("properties") or {}
    if known:  # brains sometimes invent extra settings (e.g. max_chars): drop them instead of failing
        dropped = [k for k in args if k not in known]
        args = {k: v for k, v in args.items() if k in known}
        if dropped:
            log_.debug("%s: ignored unknown arguments %s", name, dropped)
    for k, v in args.items():       # a list, bool, or number sent as text: coerce cleanly instead of failing or misbehaving
        kind = (known.get(k) or {}).get("type")
        if isinstance(v, str) and kind in ("array", "object") and v.strip()[:1] in "[{":
            args[k] = _parsed(v)
        elif isinstance(v, str) and kind == "integer" and v.strip().lstrip("-").isdigit():
            args[k] = int(v)
        elif isinstance(v, str) and kind == "number":
            try:
                args[k] = float(v.strip())
            except ValueError:
                pass
        elif isinstance(v, str) and kind == "boolean":
            low = v.strip().lower()
            if low in ("true", "1", "yes", "on"):
                args[k] = True
            elif low in ("false", "0", "no", "off", ""):
                args[k] = False
    args = _real_home(args)
    told = trust.of(ctx)
    decision = policy.decide(name, args, ctx.cfg, trust.words(ctx), told.tainted)
    if decision.grant and told.allows(decision.grant):
        decision.ask = None                      # the same sort of command has had its yes in this job
    if decision.refuse:
        out = f"Refused: {decision.refuse}"
        _record(ctx, name, args, decision.tier, "refused", out)
        return out
    no = "" if decision.tier == "read" else trust.refused(ctx, name, args)
    if no:
        _record(ctx, name, args, decision.tier, "refused", no)
        return no
    for rule in GATES.get(name, ()):   # workflow rules (e.g. coding: show the plan before building)
        try:
            why = rule(args, ctx)
        except Exception:
            log_.exception("gate for %s failed", name)
            why = None if decision.tier == "read" else "Not run: a safety check of mine broke down on this call. Try it another way."
        if why:
            _record(ctx, name, args, decision.tier, "error", why)
            return why
    try:   # the tool's own, more detailed question (e.g. the full order details) wins over the generic one
        question = t.confirm(args, ctx) if t.confirm else None
    except Exception:
        question = f"Run {name} with {json.dumps(args, ensure_ascii=False)[:400]}?"
    extra, key = trust.question(ctx, name, args)            # stricter once a page, a mail or a document has been read
    hear = ctx.extra.get("hear")                            # live mode: the action can be here before the words are written down
    if extra and hear is not None and not trust.words(ctx).strip() and hear():
        extra, key = trust.question(ctx, name, args)
    question = question or decision.ask or extra
    if question and told.tainted:
        question += "\n" + trust.why(ctx)
    if question and not trust.confirm(ctx, question):
        trust.said_no(ctx, name, args)
        if extra and told.noes:
            told.steered = told.noes[-1][2]
        out = "The user said no to this action. Don't retry it; ask what they'd like instead."
        _record(ctx, name, args, decision.tier, "denied", out)
        return out
    for k in (decision.grant if decision.ask else "", key):
        if question and k:
            told.grant(k)
    ctx.on_tool(name, args)
    if name in ("write_file", "make_document") and not args.get("append"):
        keep_old(args.get("path"), ctx.cfg)

    limit, sent = int(ctx.cfg.get("assistant", {}).get("tool_output_chars", 12000)), args
    if name == "read_file":
        # A part that fits, so the file's own "call again with start=..." is never cut off: without it a model asked for the
        # same file again and again, and never saw the end of it.
        big = bool(ctx.extra.get("roomy"))            # the model at work takes long texts: fewer calls for a long file
        limit = max(limit, 16000) if big else limit
        asked = args.get("max_chars")
        sent = {**args, "max_chars": max(200, min(asked if isinstance(asked, int) and asked > 0 else 16000 if big else 10000, limit - 400))}

    def call():
        try:
            return t.fn(ctx, **sent)
        except TypeError as e:
            if "argument" in str(e):
                return f"Error: wrong arguments for {name}: {e}"
            raise

    res = runtime.execute(call, timeout=_timeout(name, args), cancel=ctx.cancel, label=name)
    _record(ctx, name, args, decision.tier, res.status, res.value, res.seconds)
    trust.after(ctx, name, args, str(res.value or ""))
    if str(res.value or "").startswith("The user said no"):        # the tool itself had asked
        trust.said_no(ctx, name, args)
    from ..core.redact import hide_given, hide_quoted_lines, mask, mask_project, names_key_file, names_private_key
    # (Angelic's own keys never reach a model, whatever tool came across them, and neither do those of the user's projects)
    shown = hide_quoted_lines(str(res.value or ""))
    if name in ("run_powershell", "code_run") and names_key_file(str(args.get("command") or "")):
        shown = hide_given(shown)
    # a slice of a private key has no BEGIN/END pair for the masks to find: none of it goes to a model
    if name in ("run_powershell", "code_run") and names_private_key(str(args.get("command") or "")):
        shown = "[hidden: this command reads a private key file]"
    return truncate(mask_project(mask(shown), _key_places(ctx, args)), limit)


def _key_places(ctx: ToolContext, args: dict) -> list[str]:
    """The folders whose .env files a tool may just have shown something from."""
    import re
    from .coding import _project, project_root
    out = {str(ctx.extra.get("last_project") or "")}
    if args.get("project"):
        out.add(str(_project(str(args["project"]))))
    for k in ("path", "source", "cwd", "folder"):
        raw = args.get(k)
        if isinstance(raw, str) and raw:
            p = os.path.expandvars(os.path.expanduser(raw))
            out.add(str(project_root(p) or (os.path.dirname(p) if os.path.isabs(p) else "")))
    cmd = os.path.expandvars(re.sub(r"\$env:(\w+)|\$home\b", lambda m: f"%{m.group(1) or 'USERPROFILE'}%", str(args.get("command") or ""), flags=re.I))
    for raw in re.findall(r"(?:[A-Za-z]:|~)[\\/][^'\"|;<>\n]*", cmd)[:8]:          # the folders a command names
        p = os.path.expanduser(raw.strip())
        out |= {str(project_root(p) or ""), p, os.path.dirname(p), p.split(" -")[0].strip(), os.path.dirname(p.split(" ")[0])}
    return [x for x in out if x]


def load_builtin_tools():
    # Importing the modules registers their tools.
    from . import apps, browser, files, memory_tools, orchestration, power, screen, selftools, shell, system, web  # noqa: F401,E501
    import importlib
    for mod in ("senses", "coding", "trading", "google", "eyes", "fun", "pc_settings", "desktop", "productivity",
                "computer", "code_agent", "documents", "subagents", "windows_skills", "video", "blender", "github_skills", "connect", "science", "games"):  # optional: a missing package mustn't stop Angelic
        try:
            importlib.import_module(f"{__name__}.{mod}")
        except Exception as e:
            log_.warning("tool set %s unavailable: %s", mod, e)
