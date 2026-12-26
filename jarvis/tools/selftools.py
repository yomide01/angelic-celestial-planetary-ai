"""Self-awareness and self-improvement."""
from __future__ import annotations

import datetime
import json
import pprint
import re

from .. import __version__, config
from . import TOOLS, tool


@tool("self_status", "Report on yourself: your brains (models, status, deprecation warnings), tools, skills, "
      "how well you know the owner's voice, memory size and version.", group="self")
def self_status(ctx):
    lines = [f"AAT Junior version {__version__}", "Brains (tried in this order):"]
    for b in ctx.router.brains:
        ctxw = f", reads up to {b.context_window:,} tokens" if b.context_window else ""
        lines.append(f"  - {b.name}: {b.provider}/{b.model or '-'} [{b.state()}]{ctxw}"
                     f"{', can see images' if b.vision else ''}")
    local = getattr(ctx.router, "local", None)
    if local is not None:
        lines.append(f"  - offline: {local.brain.model} on this laptop [{local.state()}], used only without internet or when "
                     f"every online model is used up for the day. In use now: "
                     f"{'yes, because the user chose it (they undo it with \"go back to automatic\")' if getattr(ctx.router, 'pinned', '') == 'local' else 'no' if ctx.router.mode == 'online' else 'yes'}")
    if hasattr(ctx.router, "standing"):
        lines.append(ctx.router.standing())
    warnings = ctx.watcher.recent_warnings(10, days=30) if ctx.watcher else []
    if warnings:
        lines.append("Recent notices about my brains:")
        lines += [f"  - {w}" for w in warnings]
    builtin = [n for n, t in TOOLS.items() if t.source == "built-in"]
    skills = [n for n, t in TOOLS.items() if t.source.startswith("skill:")]
    lines.append(f"Built-in tools ({len(builtin)}): {', '.join(builtin)}")
    lines.append(f"Skills I wrote ({len(skills)}): {', '.join(skills) or 'none yet'}")
    from .. import skills as installed
    names = [n + ("" if n in installed._ready else " (not in use: its files changed)") for n in installed.records()]
    lines.append(f"Skills from GitHub ({len(names)}): {', '.join(names) or 'none'}")
    ears = getattr(ctx.extra.get("hud"), "listener", None)
    if getattr(ears, "vid", None) is not None:
        lines.append(f"Ears: the owner's voice is {'known' if ears.vid.enrolled else 'not known yet (needs 3 samples)'}, {len(ears.vid.prints)} samples; this session "
                     f"{ears.stats.get('you', 0)} phrases in it, {ears.stats.get('others', 0)} in other voices (ignored)")
    st = ctx.memory.stats()
    lines.append(f"Memory: {st['facts']} facts, {st['messages']} messages, {st['bytes'] / 1024:.0f} KB on disk, compressed and encrypted")
    return "\n".join(lines)


_BODY = {"orb": "turn into the orb", "figure": "turn into the angel", "stay still": "stay still", "move again": "you can move freely", "leave me alone": "leave me alone",
         "wave": "wave", "fly around": "fly around", "sit": "sit down", "sit and read": "sit down reading", "sleep there": "stay there and sleep",
         "go to the left": "go to the left side", "go to the right": "go to the right side", "go to the middle": "go to the middle", "go to the top left corner": "go to the top left corner",
         "go to the top right corner": "go to the top right corner", "stand": "stand up", "dance": "dance", "stretch": "stretch", "come here": "come here", "go to the corner": "go to the corner",
         "do a trick": "do a trick", "loop": "do a loop", "spin": "spin", "bow": "bow", "laugh": "laugh", "clap": "clap", "salute": "salute", "flex": "flex", "magic": "do some magic", "meditate": "meditate",
         "fight": "fight", "guard your home": "guard your home", "act scared": "act scared", "stop watching the screen": "stop watching my screen", "watch the screen": "watch my screen"}


@tool("my_body", "Your own body on the user's screen: turn into the orb or back into the floating figure, move, hold still. Use it for anything they "
      "ask about how YOU look or move there (\"be an orb\", \"stop walking about\"). A place or a pose is KEPT until its time is up or they let you move; "
      "several calls add up (go to the corner, then meditate = meditating in the corner). Tell the user what the result says, nothing more.",
      {"do": {"type": "string", "enum": list(_BODY)}, "for_minutes": {"type": "number", "description": "for a place, a pose or staying still: how long, if they said so (2 hours = 120)"}}, ["do"])
def my_body(ctx, do: str, for_minutes: float = 0):
    he = ctx.extra.get("character")
    if he is None:
        return "Error: my figure isn't running right now, so I'm the orb."
    if do not in _BODY:
        return "Error: do is one of " + ", ".join(_BODY)
    if he.form != "man" and do not in ("orb", "figure", "leave me alone", "stop watching the screen", "watch the screen"):
        he.heard(_BODY["figure"])
    from .. import orders
    said = _BODY[do]
    if for_minutes and orders.parse(said):
        said += f" for {round(float(for_minutes) * 60)} seconds"
    return he.heard(said) or "That's how I am already."


def _skill_preview(a, ctx):
    return (f"Junior wants to add a new skill '{a.get('name')}': {a.get('description')}\n"
            f"--- code ---\n{a.get('code', '')}\n--- end ---\nSave and enable this skill?")


@tool("create_skill",
      "Give yourself a new ability by writing a Python skill. code must define run(...) returning a string; its "
      "keyword arguments must match parameters (a JSON-schema 'properties' object as a JSON string). Only standard "
      "library and installed packages (install more with `install` first). Saved skills are kept in skills/ and load at every start.",
      {"name": {"type": "string", "description": "snake_case"}, "description": {"type": "string"},
       "parameters": {"type": "string", "description": 'JSON, e.g. {"city": {"type": "string"}}'},
       "code": {"type": "string"},
       "ask_first": {"type": "boolean", "description": "True if running it should need the user's OK each time"}},
      ["name", "description", "code"], confirm=_skill_preview, group="self")
def create_skill(ctx, name: str, description: str, code: str, parameters: str = "{}", ask_first: bool = False):
    from ..skills import approve_own, load_skill
    from .skill_scan import BAD, Report, scan_python
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,40}", name):
        return "Error: name must be snake_case letters/numbers (3-40 chars)."
    if name in TOOLS and TOOLS[name].source == "built-in":
        return "Error: that name is taken by a built-in tool."
    if name in TOOLS and TOOLS[name].source.startswith("github:"):
        return "Error: that name is taken by a skill from GitHub; pick another one or remove that skill first."
    try:
        props = json.loads(parameters or "{}")
    except json.JSONDecodeError as e:
        return f"Error: parameters is not valid JSON: {e}"
    if "def run" not in code:
        return "Error: code must define a run(...) function."
    try:
        compile(code, name, "exec")
    except SyntaxError as e:
        return f"Error: syntax error in skill code: {e}"
    # Security scan every self-authored skill before writing or loading it
    rep = Report()
    scan_python(code, f"{name}.py", rep)
    bad = [f for f in rep.findings if f.level == BAD]
    if bad:
        reasons = "; ".join(f.say for f in bad[:4])
        return f"Refused: skill code failed security scan ({reasons})."
    spec = {"name": name, "description": description, "ask_first": bool(ask_first),
            "parameters": {"type": "object", "properties": props, "required": []}}
    path = config.SKILLS / f"{name}.py"
    path.write_text(f'"""Skill written by Junior on {datetime.date.today()}."""\n'
                    f"SPEC = {pprint.pformat(spec, sort_dicts=False)}\n\n{code.strip()}\n", encoding="utf-8")
    try:
        load_skill(path)
    except Exception as e:
        path.unlink(missing_ok=True)
        return f"Error: the skill didn't load ({e}); nothing was saved."
    approve_own(path)          # changed by anybody else after this, it isn't loaded
    return f"Skill '{name}' saved to {path} and ready to use."


@tool("your_day", "What the user has been doing on this laptop, from your own record: day = the day in order with times and totals per "
      "app (date YYYY-MM-DD or yesterday, up to 7 days back). screen = what you read on their screen in the last half hour. unfinished = what they began and left. quiet = say nothing on your own for some hours; speak = you may again.",
      {"action": {"type": "string", "enum": ["day", "screen", "unfinished", "quiet", "speak"]}, "date": {"type": "string"}, "hours": {"type": "number"}},
      ["action"], group="self")
def your_day(ctx, action: str, date: str = "", hours: float = 3):
    import time
    mind = ctx.extra.get("initiative")
    if mind is None:
        return "Not available right now."
    if action == "day":
        return mind.day.story(date)
    if action == "screen":
        eyes = ctx.extra.get("observer")
        return eyes.story() if eyes else "Not available right now."
    if action == "unfinished":
        return "\n".join(mind.unfinished()) or "Nothing that looks begun and left."
    try:
        hours = min(72.0, float(hours)) if float(hours) > 0 else 3.0
    except (TypeError, ValueError):
        hours = 3.0
    mind.quiet_until = time.time() + hours * 3600 if action == "quiet" else 0.0
    return f"I'll keep my thoughts to myself for {hours:g} hours." if action == "quiet" else "I'll speak up again when it's worth it."


@tool("laptop_care", "You look after this laptop by yourself twice a day (old temporary files; protection, disk health, crashes, start-up programs, space). report = what you did and found "
      "lately; now = make a round now (\"clean my laptop\", \"give my laptop a check-up\").", {"action": {"type": "string", "enum": ["report", "now"]}}, ["action"], group="windows")
def laptop_care(ctx, action: str = "report"):
    care = ctx.extra.get("care")
    if care is None:
        return "Not available right now."
    return care.round() if action == "now" else care.report()


@tool("my_manner", "Change how YOU sound, address the user, or think, when they ask (also when their words came out garbled by speech-to-text: \"speak bridge ish\" = British). "
      "accent: british, american, nigerian. call_them: sir, ma, boss, name. brain: a model's name, local, automatic. show: map = your live workflow / architecture / inner workings on the whole screen (\"show me your workflow\": never describe it in words instead).",
      {"accent": {"type": "string", "enum": ["british", "american", "nigerian"]}, "call_them": {"type": "string"}, "brain": {"type": "string"}, "show": {"type": "string", "enum": ["map"]}}, group="self")
def my_manner(ctx, accent: str = "", call_them: str = "", brain: str = "", show: str = ""):
    from .. import instant, manners, mind
    hud, said = ctx.extra.get("hud"), []
    if hud is None:
        return "Error: my voice and body aren't running."
    if accent:
        said.append(hud.set_accent(accent))
    if call_them:
        got = manners.parse(f"call me {call_them}")
        said.append(hud.set_title(*got) if got else "Error: call_them is sir, ma, boss or name.")
    if brain:
        said.append(mind.answer(hud, ctx.router, "go back to automatic" if brain.lower().startswith("auto") else "use your local brain" if brain.lower() in ("local", "offline") else
                                f"switch your brain to {brain}", instant._model_name) or f"Error: I have no brain called {brain}.")
    if show:
        said.append(mind.answer(hud, ctx.router, "show me your architecture", instant._model_name) or "Error: the map didn't open.")
    return " ".join(said) or "Error: say what to change."


@tool("self_control", "Close (quit) or restart yourself (AAT Junior) when the user explicitly asks you to close, quit, exit, shut down, or restart yourself.",
      {"action": {"type": "string", "enum": ["quit", "restart"]}}, ["action"], group="self")
def self_control(ctx, action: str):
    import threading
    import time

    def when_said(go):
        """He finishes his goodbye first (it is fetched and spoken after this answer)."""
        voice, end, heard = getattr(hud, "speaker", None), time.time() + 10, False
        while voice is not None and time.time() < end:
            time.sleep(0.2)
            heard |= bool(voice.speaking)
            if not voice.speaking and (heard or time.time() > end - 6):
                break
        go()
    hud = ctx.extra.get("hud")
    if hud is None:
        return "I am running without the HUD window here, so there is no background assistant window to close."
    if action == "quit":
        threading.Thread(target=when_said, args=(hud.quit,), daemon=True).start()
        return "Closing myself down now. Have a good rest."
    if action == "restart":
        threading.Thread(target=when_said, args=(lambda: hud.restart("you asked me to restart"),), daemon=True).start()
        return "Restarting myself now. I'll be right back."
    return "Error: action must be 'quit' or 'restart'."
