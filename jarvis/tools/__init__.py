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

    def audit(self, name: str, args: Any, out: str):
        line = json.dumps({"time": datetime.datetime.now().isoformat(timespec="seconds"), "tool": name,
                           "args": args, "result": (out or "")[:300]}, ensure_ascii=False, default=str)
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
    "control": ("mouse & keyboard control of any app, Windows/app updates",
                r"\b(click|mouse|keyboard|type into|scroll|press|drag|update|upgrade)\b"),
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
    ctx.extra.setdefault("unlock", []).append(set)  # the agent adds it to this request's tool sets
    names = [t.name for t in TOOLS.values() if t.group == set]
    return f"Unlocked '{set}': {', '.join(names) or '(nothing installed)'}. Use them now."


def run_tool(name: str, args: Any, ctx: ToolContext) -> str:
    t = TOOLS.get(name)
    if t is None:
        return f"Error: there is no tool named {name!r}."
    if not isinstance(args, dict):
        return "Error: the tool arguments must be a JSON object."
    try:
        question = t.confirm(args, ctx) if t.confirm else None
    except Exception:
        question = f"Run {name} with {json.dumps(args, ensure_ascii=False)[:400]}?"
    if question and not ctx.confirm(question):
        out = "The user said no to this action. Don't retry it; ask what they'd like instead."
        ctx.audit(name, args, out)
        return out
    ctx.on_tool(name, args)
    known = (t.parameters or {}).get("properties") or {}
    if known:  # brains sometimes invent extra settings (e.g. max_chars): drop them instead of failing
        dropped = [k for k in args if k not in known]
        args = {k: v for k, v in args.items() if k in known}
        if dropped:
            log_.debug("%s: ignored unknown arguments %s", name, dropped)
    try:
        out = t.fn(ctx, **args)
    except TypeError as e:
        out = f"Error: wrong arguments for {name}: {e}"
    except Exception as e:
        out = f"Error: {type(e).__name__}: {e}"
    out = "" if out is None else str(out)
    ctx.audit(name, args, out)
    return truncate(out, int(ctx.cfg.get("assistant", {}).get("tool_output_chars", 12000)))


def load_builtin_tools():
    # Importing the modules registers their tools.
    from . import apps, browser, files, memory_tools, power, screen, selftools, shell, system, web  # noqa: F401
    import importlib
    import logging
    from .. import tasks  # noqa: F401  (the long-job notebook)
    for mod in ("senses", "coding", "trading", "google", "eyes", "fun", "helpers", "pc_settings"):  # optional: a missing package mustn't stop Junior
        try:
            importlib.import_module(f"{__name__}.{mod}")
        except Exception as e:
            logging.getLogger("junior.tools").warning("tool set %s unavailable: %s", mod, e)
    # Group the existing advanced tools so they're only sent when needed.
    for name, group in {"mouse_keyboard": "control", "updates": "control", "self_status": "self",
                        "create_skill": "self", "note_improvement": "self", "forget": "self"}.items():
        if name in TOOLS:
            TOOLS[name].group = group
