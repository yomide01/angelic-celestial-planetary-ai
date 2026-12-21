"""Self-awareness and self-improvement."""
from __future__ import annotations

import datetime
import json
import re

from .. import __version__
from ..config import DATA, SKILLS
from . import TOOLS, tool


@tool("self_status", "Report on yourself: your brains (models, status, deprecation warnings), tools, skills, "
      "memory size and version.")
def self_status(ctx):
    lines = [f"AAT Junior version {__version__}", "Brains (tried in this order):"]
    for b in ctx.router.brains:
        ctxw = f", reads up to {b.context_window:,} tokens" if b.context_window else ""
        lines.append(f"  - {b.name}: {b.provider}/{b.model or '-'} [{b.state()}]{ctxw}"
                     f"{', can see images' if b.vision else ''}")
    warnings = ctx.watcher.recent_warnings(10, days=30) if ctx.watcher else []
    if warnings:
        lines.append("Recent notices about my brains:")
        lines += [f"  - {w}" for w in warnings]
    builtin = [n for n, t in TOOLS.items() if t.source == "built-in"]
    skills = [n for n, t in TOOLS.items() if t.source != "built-in"]
    lines.append(f"Built-in tools ({len(builtin)}): {', '.join(builtin)}")
    lines.append(f"Skills I wrote ({len(skills)}): {', '.join(skills) or 'none yet'}")
    st = ctx.memory.stats()
    lines.append(f"Memory: {st['facts']} facts, {st['messages']} messages")
    return "\n".join(lines)


def _skill_preview(a, ctx):
    from . import ask_if
    return ask_if(ctx, "ask_before_new_skills", f"Junior wants to add a new skill '{a.get('name')}': {a.get('description')}\n"
            f"--- code ---\n{a.get('code', '')}\n--- end ---\nSave and enable this skill?")


@tool("create_skill",
      "Give yourself a new ability by writing a Python skill. code must define run(...) returning a string; its "
      "keyword arguments must match parameters (a JSON-schema 'properties' object as a JSON string). Only standard "
      "library and installed packages (install more with `install` first). Saved skills are kept in skills/ and load at every start.",
      {"name": {"type": "string", "description": "snake_case"}, "description": {"type": "string"},
       "parameters": {"type": "string", "description": 'JSON, e.g. {"city": {"type": "string"}}'},
       "code": {"type": "string"},
       "ask_first": {"type": "boolean", "description": "True if running it should need the user's OK each time"}},
      ["name", "description", "code"], confirm=_skill_preview)
def create_skill(ctx, name: str, description: str, code: str, parameters: str = "{}", ask_first: bool = False):
    from ..skills import load_skill
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,40}", name):
        return "Error: name must be snake_case letters/numbers (3-40 chars)."
    if name in TOOLS and TOOLS[name].source == "built-in":
        return "Error: that name is taken by a built-in tool."
    try:
        props = json.loads(parameters or "{}")
    except json.JSONDecodeError as e:
        return f"Error: parameters is not valid JSON: {e}"
    if "def run" not in code:
        return "Error: code must define a run(...) function."
    compile(code, name, "exec")
    spec = {"name": name, "description": description, "ask_first": bool(ask_first),
            "parameters": {"type": "object", "properties": props, "required": []}}
    path = SKILLS / f"{name}.py"
    path.write_text(f'"""Skill written by Junior on {datetime.date.today()}."""\n'
                    f"SPEC = {json.dumps(spec, indent=4)}\n\n{code.strip()}\n", encoding="utf-8")
    try:
        load_skill(path)
    except Exception as e:
        path.unlink(missing_ok=True)
        return f"Error: the skill didn't load ({e}); nothing was saved."
    return f"Skill '{name}' saved to {path} and ready to use."


@tool("note_improvement", "Write down an idea for improving yourself (a missing feature, a bug you hit, a better "
      "way to do something) so the user can review it later.", {"idea": {"type": "string"}}, ["idea"])
def note_improvement(ctx, idea: str):
    with open(DATA / "improvement_ideas.md", "a", encoding="utf-8") as f:
        f.write(f"- {datetime.date.today()}: {idea.strip()}\n")
    return "Noted in data/improvement_ideas.md."
