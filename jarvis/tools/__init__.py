"""Tool registry: the actions Jarvis can take on your laptop."""
from __future__ import annotations

import datetime
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable

from ..config import DATA
from ..util import truncate

log_ = logging.getLogger("junior.tools")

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
        from ..core.redact import redact, redact_args
        line = json.dumps({"time": datetime.datetime.now().isoformat(timespec="seconds"), "tool": name,
                           "tier": tier, "status": status, "args": redact_args(args),
                           "result": redact((out or "")[:300])}, ensure_ascii=False, default=str)
        with open(DATA / "audit.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")


TOOLS: dict[str, Tool] = {}


def tool(name: str, description: str, properties: dict | None = None, required: list | None = None,
         confirm: Callable | None = None, group: str = "core"):
    """Decorator that registers a function as a tool. The function receives ctx first."""
    def deco(fn):
        register(Tool(name, description, {"type": "object", "properties": properties or {},
                                          "required": required or []}, fn, confirm, group=group))
        return fn
    return deco


def register(t: Tool):
    TOOLS[t.name] = t


# Extra tool sets, offered only when a request needs them: every request then costs far fewer tokens,
# which is what keeps the free brains from hitting their per-minute limits.
GROUPS = {
    "desktop": ("operate any app's windows and controls by name: buttons, text boxes, toggles, menus, dialogs, "
                "Settings (read the controls, act, verify)",
                r"\b(window|app\b|apps\b|dialog|button|click|tick|untick|toggle|switch (it )?(on|off)|turn (it )?(on|off)|"
                r"checkbox|menu|field|text ?box|form|type (in|into)|fill|settings|notepad|word\b|excel|powerpoint|"
                r"outlook|explorer|file explorer|control panel|calculator|paint|minimi[sz]e|maximi[sz]e|snap|"
                r"monitor|screen|save (it|the|as)|dropdown|tab\b|install(er)?|wizard|setup|preferences|options)"),
    "control": ("mouse & keyboard control of any app, Windows/app updates",
                r"\b(click|mouse|keyboard|type into|scroll|press|drag|update|upgrade)\b"),
    "computer": ("use the screen like a person: see it, your own pointer, click, drag, hover, type, in ANY app "
                 "(desktop apps, the MT5 terminal by hand, canvases, games)",
                 r"\b(screen|click|double.?click|right.?click|drag|hover|scroll|mouse|cursor|pointer|type (in|into|it)|"
                 r"take over|use my (computer|laptop|pc)|control (my|the) (computer|laptop|pc)|desktop|window|"
                 r"app\b|apps\b|application|open (the |my )?\w+ and|notepad|paint|excel|word\b|powerpoint|"
                 r"explorer|settings|mt5|metatrader|terminal|chart|draw|trend ?line|timeframe|navigate|look at|"
                 r"what('?s| is) on)"),
    "coding": ("coding workspace: projects, VS Code, terminals, installing tools and packages",
               r"\b(code|coding|script|program|python|javascript|typescript|node|vs ?code|project|app\b|website|"
               r"debug|compile|install|pip|npm|winget|git|repo|terminal|dependenc|library|package)"),
    "trading": ("MetaTrader 5 and TradingView: prices, chart analysis, indicators, positions, orders",
                r"\b(trade|trading|trader|mt5|metatrader|forex|fx|chart|tradingview|gold|xau|eur|usd|gbp|jpy|btc|"
                r"crypto|stock|index|nas|us30|buy|sell|position|candle|indicator|signal|pip|lot|scalp|swing|"
                r"timeframe|time frame|\d+ ?min|minute|hour|daily|m\d+\b|h[14]\b|setup|analy[sz]|headway|draw|"
                r"support|resistance|entry|stop.?loss|take.?profit|market|broker)"),
    "google": ("Google Workspace: Gmail, Calendar, Drive, Docs, Sheets",
               r"\b(gmail|e-?mail|inbox|mail|calendar|meeting|event|schedule|drive|google|docs?\b|sheets?|"
               r"spreadsheet|slides|workspace)"),
    "productivity": ("reminders, alarms, timers, scheduled tasks (cron jobs), battery alerts, running programs "
                     "(processes), Command Prompt",
                     r"\b(schedul|cron|every (morning|evening|night|day|week|hour|monday|tuesday|wednesday|thursday|"
                     r"friday|saturday|sunday|\d+)|each (morning|day|week)|recurring|"
                     r"remind|reminder|alarm|timer|wake me|countdown|snooze|in \d+ ?(s|sec|secs|seconds|m|min|mins|"
                     r"minutes?|h|hrs?|hours?)\b|battery|charg|plugged|process|task manager|running|cpu|ram\b|"
                     r"memory usage|slow|freez|hang|not responding|end task|kill|cmd\b|command prompt|batch file|"
                     r"\.bat\b|every (day|morning|evening|hour|week|\d+ ?min)|o'?clock|\d ?(am|pm)\b)"),
    "self": ("about yourself: status, new skills, improvement notes, forgetting memories, voice/face learning",
             r"\b(yourself|your (skill|status|brain|memory|voice)|improve|skill|forget|learn my)"),
}


def groups_for(text: str) -> set[str]:
    import re
    low = (text or "").lower()
    return {g for g, (_, pat) in GROUPS.items() if re.search(pat, low)}


def ask_if(ctx: ToolContext, safety_key: str, question: str) -> str | None:
    """Return the question only if config.yaml says to ask for this kind of action."""
    return question if ctx.cfg.get("safety", {}).get(safety_key, True) else None


def schemas(groups: set[str] | None = None) -> list[dict]:
    """Core tools plus the given groups (None = everything)."""
    return [{"type": "function", "function": {"name": t.name, "description": t.description,
                                              "parameters": t.parameters}}
            for t in TOOLS.values() if groups is None or t.group == "core" or t.group in groups]


@tool("use_tools", "Unlock an extra tool set for this request when you need it. Sets: "
      + "; ".join(f"{g} = {d}" for g, (d, _) in GROUPS.items()),
      {"set": {"type": "string", "enum": list(GROUPS)}}, ["set"])
def use_tools(ctx, set: str):
    names = [t.name for t in TOOLS.values() if t.group == set]
    if set in (ctx.extra.get("groups") or ()):
        return (f"'{set}' is already unlocked - don't call use_tools for it again. Call its tools directly: "
                f"{', '.join(names)}.")
    ctx.extra.setdefault("unlock", []).append(set)  # the agent adds it to this request's tool sets
    return f"Unlocked '{set}': {', '.join(names) or '(nothing installed)'}. Use them now."


# How long a tool may run before the agent gives up on it (seconds). Long-running tools get more.
TIMEOUTS = {"install": 900, "updates": 1800, "sing": 300, "delegate": 180, "web_agent": 180, "browser": 150,
            "find_files": 150, "market": 120, "analyse_market": 180, "google": 90, "calendar": 90,
            "look_at_screen": 90, "screen_marks": 90, "eyes": 60, "play_music": 60, "power": 30, "ide": 120,
            "ask_user": 660, "code_agent": 1500, "computer": 90}


def _timeout(name: str, args: dict) -> float:
    if name in ("code_run", "terminal_run"):
        return float(args.get("timeout") or 180) + 15
    if name in ("run_powershell", "run_cmd"):
        return float(args.get("timeout_seconds") or 60) + 10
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


GATES: dict[str, list[Callable]] = {}   # tool name -> checks(args, ctx) returning a "Not run: ..." reason or None


def gate(*names: str):
    """Register a workflow check that runs before these tools (after the safety policy)."""
    def deco(fn):
        for n in names:
            GATES.setdefault(n, []).append(fn)
        return fn
    return deco


def run_tool(name: str, args: Any, ctx: ToolContext) -> str:
    """Run one tool call: policy check (refuse / ask), cancellable execution with a timeout, redacted audit
    and an action record in the task database."""
    from ..core import policy, runtime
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
    decision = policy.decide(name, args, ctx.cfg)
    if decision.refuse:
        out = f"Refused: {decision.refuse}"
        _record(ctx, name, args, decision.tier, "refused", out)
        return out
    for gate in GATES.get(name, ()):   # workflow rules (e.g. coding: show the plan before building)
        try:
            why = gate(args, ctx)
        except Exception:
            log_.exception("gate for %s failed", name)
            why = None
        if why:
            _record(ctx, name, args, decision.tier, "error", why)
            return why
    try:   # the tool's own, more detailed question (e.g. the full order details) wins over the generic one
        question = t.confirm(args, ctx) if t.confirm else None
    except Exception:
        question = f"Run {name} with {json.dumps(args, ensure_ascii=False)[:400]}?"
    question = question or decision.ask
    if question and not ctx.confirm(question):
        out = "The user said no to this action. Don't retry it; ask what they'd like instead."
        _record(ctx, name, args, decision.tier, "denied", out)
        return out
    ctx.on_tool(name, args)

    def call():
        try:
            return t.fn(ctx, **args)
        except TypeError as e:
            if "argument" in str(e):
                return f"Error: wrong arguments for {name}: {e}"
            raise

    res = runtime.execute(call, timeout=_timeout(name, args), cancel=ctx.cancel, label=name)
    _record(ctx, name, args, decision.tier, res.status, res.value, res.seconds)
    return truncate(res.value, int(ctx.cfg.get("assistant", {}).get("tool_output_chars", 12000)))


def load_builtin_tools():
    # Importing the modules registers their tools.
    from . import apps, browser, files, memory_tools, orchestration, power, screen, selftools, shell, system, web  # noqa: F401,E501
    import importlib
    import logging
    from .. import tasks  # noqa: F401  (the long-job notebook)
    for mod in ("senses", "coding", "trading", "google", "eyes", "fun", "helpers", "pc_settings", "desktop",
                "productivity", "computer", "code_agent"):  # optional: a missing package mustn't stop Junior
        try:
            importlib.import_module(f"{__name__}.{mod}")
        except Exception as e:
            logging.getLogger("junior.tools").warning("tool set %s unavailable: %s", mod, e)
    # Group the existing advanced tools so they're only sent when needed.
    for name, group in {"mouse_keyboard": "control", "updates": "control", "self_status": "self",
                        "create_skill": "self", "note_improvement": "self", "forget": "self"}.items():
        if name in TOOLS:
            TOOLS[name].group = group
