"""Self-awareness and self-improvement."""
from __future__ import annotations

import datetime
import json
import pprint
import re

from .. import __version__, config
from . import TOOLS, gate, tool


@tool("self_status", "Report on yourself: your brains (models, status, deprecation warnings), tools, skills, "
      "how well you know the owner's voice, memory size and version.", group="self")
def self_status(ctx):
    lines = [f"Angelic Celestial Planetary AI version {__version__}", "Brains (tried in this order):"]
    for b in ctx.router.brains:
        ctxw = f", reads up to {b.context_window:,} tokens" if b.context_window else ""
        lines.append(f"  - {b.name}: {b.provider}/{b.model or '-'} [{b.state()}]{ctxw}"
                     f"{', can see images' if b.vision else ''}")
    local = getattr(ctx.router, "local", None)
    if local is not None:
        lines.append(f"  - offline: {local.brain.model} on this laptop [{local.state()}], used only without internet or when "
                     f"every online model is used up for the day. In use now: "
                     f"{'yes, because the user chose it (they undo it with \"go back to automatic\")' if getattr(ctx.router, 'pinned', '') == 'local' else 'no' if ctx.router.mode == 'online' else 'yes'}")
    from ..core import trainer
    lines.append(trainer.standing())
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
    if do == "watch the screen":                              # only the user switches on what watches them, in their own words
        from ..core import trust
        said = trust.words(ctx)
        if not re.search(r"\b(watch|read|observe|look at|keep an eye on)\w*\b.{0,40}\b(screen|laptop|work)", said, re.I | re.S) or re.search(r"\b(don'?t|do not|stop|never|quit|no longer)\b", said, re.I):
            return "Not switched on: reading along on the screen needs the user's own words. Tell them to say \"watch my screen\" if they want it."
    if he.form != "man" and do not in ("orb", "figure", "leave me alone", "stop watching the screen", "watch the screen"):
        he.heard(_BODY["figure"])
    from .. import orders
    said = _BODY[do]
    if for_minutes and orders.parse(said):
        said += f" for {round(float(for_minutes) * 60)} seconds"
    return he.heard(said) or "That's how I am already."


def _skill_preview(a, ctx):
    return (f"Angelic wants to add a new skill '{a.get('name')}': {a.get('description')}\n"
            f"--- code ---\n{a.get('code', '')}\n--- end ---\nTry it out with {str(a.get('test') or 'no arguments')[:200]}, and keep it if it works?")


@tool("create_skill",
      "Give yourself a new ability by writing a REAL, working Python skill. ONLY use this when the user explicitly asks you to create/save a reusable skill, "
      "or for a genuinely recurring workflow that NO existing tool, command, or combination of tools can do. NEVER create a skill for one-off tasks or things you can already do normally. "
      "code defines run(...), which does the whole job and RETURNS the result as text (print isn't seen). "
      "It is tried out at once with `test`, and only kept if that gives a real result: no placeholders, no pretending. You are told what to repair when it doesn't work; repair it and call this again. "
      "Installed packages may be used (install more with `install` first), and your own tools: import angelic; angelic.tool(\"web_search\", query=\"...\") gives that tool's text. "
      "A skill runs when it is called and then ends: nothing that waits or listens in the background. The same name again = a new version.",
      {"name": {"type": "string", "description": "snake_case"}, "description": {"type": "string", "description": "what it does and when to use it"},
       "parameters": {"type": "string", "description": 'JSON, one entry for each argument of run, e.g. {"city": {"type": "string"}}; types: string, number, integer, boolean, array, object'},
       "code": {"type": "string"},
       "test": {"type": "string", "description": 'JSON with the arguments of a real, harmless example call, e.g. {"city": "Lagos"}'},
       "expect": {"type": "string", "description": "a few words or a number that must be in the result of that call, when you know it for sure"},
       "ask_first": {"type": "boolean", "description": "True if running it should need the user's OK each time (it deletes, sends, or changes settings)"}},
      ["name", "description", "code", "parameters", "test"], confirm=_skill_preview, group="self")
def create_skill(ctx, name: str, description: str, code: str, parameters: str = "{}", test: str = "{}", expect: str = "", ask_first: bool = False):
    from .. import own_skills
    from ..skills import approve_own, load_skill
    why, params = own_skills.look(name, description, code, parameters)
    args, wrong = own_skills.example(test, params) if not why else ({}, "")
    if why or wrong:
        return f"Error: not saved: {why or wrong}"
    good, out = own_skills.prove(name, code, args, expect, ctx)
    if not good:
        return f"Error: not saved: {out}. Repair the code and call create_skill again."
    spec = {"name": name, "description": description, "ask_first": bool(ask_first), "parameters": params}
    path = config.SKILLS / f"{name}.py"
    old = path.read_text(encoding="utf-8") if path.is_file() else None
    path.write_text(f'"""Skill written by Angelic on {datetime.date.today()}."""\n'
                    f"SPEC = {pprint.pformat(spec, sort_dicts=False)}\n\n{code.strip()}\n", encoding="utf-8")
    try:
        load_skill(path)
    except Exception as e:
        path.unlink(missing_ok=True) if old is None else path.write_text(old, encoding="utf-8")
        return f"Error: the skill didn't load ({e}); nothing was saved."
    approve_own(path)          # changed by anybody else after this, it isn't loaded
    return (f"Skill '{name}' is saved and works: tried with {json.dumps(args, ensure_ascii=False)[:200]} it gave: {out[:600]}\n"
            f"It is a tool of yours now, called {name}. If the user's request needs it, call it now with their own values; then tell them in one sentence what it can do.")


@gate("create_skill")
def _seen_before_asking(args: dict, ctx) -> str | None:
    """What can be seen to be wrong with a skill is sent back before the user is bothered with a question."""
    from .. import own_skills
    name = str(args.get("name") or "")
    if name in TOOLS and TOOLS[name].source == "built-in":
        return "Error: that name is taken by a built-in tool. Use that tool, or pick another name."
    if name in TOOLS and TOOLS[name].source.startswith("github:"):
        return "Error: that name is taken by a skill from GitHub; pick another one or remove that skill first."
    why, params = own_skills.look(name, str(args.get("description") or ""), str(args.get("code") or ""), args.get("parameters"))
    if not why:
        why = own_skills.example(args.get("test") or "{}", params)[1]
    return f"Error: not saved: {why} Repair it and call create_skill again." if why else None


@tool("remove_skill", "Remove a skill you wrote yourself (its file is kept aside).", {"name": {"type": "string"}}, ["name"], group="self")
def remove_skill(ctx, name: str):
    from .. import own_skills
    return own_skills.remove(name)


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


@tool("my_manner", "Your own settings: change how YOU sound, address the user, listen, guard or think, when they ask, in whatever words (also when their words came out garbled by speech-to-text: \"speak bridge ish\" = British, \"Jarvis female voice\" = female voice). "
      "voice: male or female (changes YOUR own voice online and offline — never touch Windows Narrator, Cortana, or the registry). "
      "accent: british, american, nigerian. call_them: sir, ma, boss, name. brain: a model's name, local, automatic. needs_name: must they say your name before you listen? speak_typed: also say answers aloud when they type. "
      "guard_quietly: true = on guard you make no noise at all, only take pictures and report later; false = warn and siren. show: map = your live workflow / architecture / inner workings on the whole screen (\"show me your workflow\": never describe it in words instead).",
      {"voice": {"type": "string", "enum": ["male", "female"]}, "accent": {"type": "string", "enum": ["british", "american", "nigerian"]}, "call_them": {"type": "string"}, "brain": {"type": "string"}, "needs_name": {"type": "boolean"}, "speak_typed": {"type": "boolean"}, "guard_quietly": {"type": "boolean"}, "live_voice": {"type": "string", "enum": ["fast", "own"], "description": "in live mode: fast = answers at once in the live model's voice; own = your usual voice, some seconds later"}, "show": {"type": "string", "enum": ["map"]}}, group="self")
def my_manner(ctx, voice: str = "", accent: str = "", call_them: str = "", brain: str = "", show: str = "", needs_name: bool | None = None, speak_typed: bool | None = None, guard_quietly: bool | None = None, live_voice: str = ""):
    from .. import instant, lessons, manners, mind
    hud, said = ctx.extra.get("hud"), []
    if hud is None:
        return "Error: my voice and body aren't running."
    if voice:
        said.append(hud.set_voice_gender(voice))
    if accent:
        said.append(hud.set_accent(accent))
    if call_them:
        got = manners.parse(f"call me {call_them}")
        said.append(hud.set_title(*got) if got else "Error: call_them is sir, ma, boss or name.")
    if brain:
        said.append(mind.answer(hud, ctx.router, "go back to automatic" if brain.lower().startswith("auto") else "use your local brain" if brain.lower() in ("local", "offline") else
                                f"switch your brain to {brain}", instant._model_name) or f"Error: I have no brain called {brain}.")
    if needs_name is not None:
        said.append(hud.set_needs_name(needs_name))
    if speak_typed is not None:
        said.append(hud.set_speak_typed(speak_typed))
    if live_voice in ("fast", "own"):
        hud._state_set("live_voice", live_voice)
        said.append("In live mode I speak in my usual voice from the next time live mode starts, a few seconds later than the fast one." if live_voice == "own" else "In live mode I answer in the fast voice from the next time live mode starts.")
    if guard_quietly is not None:                 # kept as a rule, so there is one place that says it (wishes.guard_quiet)
        lessons.add("When you keep guard: make no noise, just take the person's picture and report to me when I'm back." if guard_quietly else "When you keep guard: warn them out loud and sound the siren.", source="told")
        said.append("On guard I make no noise from now on: I take their picture and tell you when you're back." if guard_quietly else "On guard I warn out loud and sound the siren from now on.")
    if show:
        import re as _re
        req = str(getattr(hud, "last_request", "") or ctx.extra.get("request") or "")
        if req and not _re.search(r"\b(map|work ?flow|walk ?flow|architecture|blueprint|diagram|chart|inner|inside|how you work|under the hood)\b", req, _re.I):
            said.append("Skipped opening the workflow chart because the user didn't ask to see it.")
        else:
            said.append(mind.answer(hud, ctx.router, "show me your architecture", instant._model_name) or "Error: the map didn't open.")
    return " ".join(said) or "Error: say what to change."


@tool("self_control", "Close (quit) or restart yourself (Angelic Celestial Planetary AI) when the user explicitly asks you to close, quit, exit, shut down, or restart yourself.",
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
