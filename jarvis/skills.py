"""Skills: new tools Jarvis writes for itself (always with your approval).

Each skill is a file in skills/ with a SPEC dict and a run(**kwargs) function.
They load at startup and become tools like the built-in ones.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from .tools import TOOLS, Tool, register


def load_skill(path: Path) -> str:
    spec = importlib.util.spec_from_file_location(f"jarvis_skill_{path.stem}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    s = mod.SPEC
    run = mod.run
    name = s["name"]
    if name in TOOLS and TOOLS[name].source == "built-in":
        raise ValueError(f"skill name {name!r} clashes with a built-in tool")
    params = s.get("parameters") or {"type": "object", "properties": {}}
    ask = bool(s.get("ask_first"))
    register(Tool(name=name, description=s.get("description", ""), parameters=params,
                  fn=lambda ctx, **kw: run(**kw),
                  confirm=(lambda a, ctx, n=name: f"Run skill {n} with {a}?") if ask else None,
                  source=f"skill:{path.name}"))
    return name


def load_skills(folder: Path, notify=print) -> list[str]:
    loaded = []
    for f in sorted(folder.glob("*.py")):
        try:
            loaded.append(load_skill(f))
        except Exception as e:
            notify(f"Skill {f.name} didn't load: {e}")
    return loaded
