"""Skills: abilities added to Angelic, always with the user's yes. Two kinds live in skills/:

  skills/<name>.py   written by Angelic itself (create_skill): a SPEC dict and a run(**kwargs) function (own_skills.py). A tool from the start on.
  skills/<name>/     installed from GitHub (tools/github_skills.py): a guide (SKILL.md), a Python skill or a small program. Never loaded
                     into Angelic: it runs in a process of its own, with what the user granted and nothing else.

What was approved is written down in data/ with the hash of every file. A file that changed since then isn't loaded.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from pathlib import Path

from . import config
from .tools import TOOLS, Tool, register

log_ = logging.getLogger("angelic.skills")
_lock = threading.RLock()
_ready: dict[str, dict] = {}           # GitHub skills whose files are what the user approved


# ── what was approved ──
def _read(name: str) -> dict:
    try:
        got = json.loads((config.DATA / name).read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(name: str, data: dict):
    p = config.DATA / name
    tmp = p.with_suffix(".new")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def records() -> dict[str, dict]:
    """The skills installed from GitHub: where from, which commit, the hash of each file, what was granted, when."""
    return _read("github_skills.json")


def keep(name: str, record: dict | None):
    with _lock:
        all_ = records()
        if record is None:
            all_.pop(name, None)
        else:
            all_[name] = record
        _write("github_skills.json", all_)


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def hashes(folder: Path) -> dict[str, str]:
    return {f.relative_to(folder).as_posix(): file_hash(f) for f in sorted(folder.rglob("*")) if f.is_file()}


def approve_own(path: Path):
    """Remember a skill Angelic wrote itself as it was when the user agreed to it."""
    with _lock:
        _write("own_skills.json", {**_read("own_skills.json"), path.name: file_hash(path)})


def changed(name: str) -> str:
    """Why this installed skill may not be used, "" when every file is the one the user approved."""
    r, folder = records().get(name), config.SKILLS / name
    if not r:
        return "it isn't installed"
    if not folder.is_dir():
        return "its folder is gone"
    if folder.is_symlink() or folder.resolve().parent != config.SKILLS.resolve():
        return "its folder is a link to somewhere else"
    try:
        now = hashes(folder)
    except OSError as e:
        return f"its files can't be read ({e.__class__.__name__})"
    diff = sorted({k for k in now.keys() | r["files"].keys() if now.get(k) != r["files"].get(k)})
    return f"its files changed after you agreed to it ({', '.join(diff[:4])}{' and more' if len(diff) > 4 else ''})" if diff else ""


# ── loading ──
def _use(path: Path, ctx, args: dict) -> str:
    from . import own_skills
    if _read("own_skills.json").get(path.name) != file_hash(path):
        return "Error: this skill's file was changed since the user agreed to it, so I don't run it."
    how, out = own_skills.run(path, args, ctx)
    return out if how in ("ok", "stopped") else (f"Error: the skill {path.stem} didn't work: {out}. Do the job with your other tools now; if the skill itself is wrong, repair it with create_skill "
                                                 "(same name, whole code).")


def load_skill(path: Path) -> str:
    from . import own_skills
    s = own_skills.spec_of(path)
    name = s["name"]
    if name in TOOLS and TOOLS[name].source == "built-in":
        raise ValueError(f"skill name {name!r} clashes with a built-in tool")
    params = s.get("parameters") or {"type": "object", "properties": {}}
    ask = bool(s.get("ask_first"))
    register(Tool(name=name, description=s.get("description", ""), parameters=params,
                  fn=lambda ctx, **kw: _use(path, ctx, kw),
                  confirm=(lambda a, ctx, n=name: f"Run skill {n} with {a}?") if ask else None,
                  source=f"skill:{path.name}"))
    return name


def load_installed(name: str) -> str:
    """Make one GitHub skill usable (again). Returns why not, "" when it is."""
    with _lock:
        _ready.pop(name, None)
        for t in [t for t, x in TOOLS.items() if x.source == f"github:{name}"]:
            del TOOLS[t]
        why = changed(name)
        if why:
            return why
        r = records()[name]
        if r["kind"] == "python":
            from .tools.github_skills import as_tool
            t = as_tool(name, r)
            if t.name in TOOLS:
                return f"another tool is already called {t.name}"
            register(t)
        _ready[name] = r
        return ""


def load_skills(folder: Path, notify=print) -> list[str]:
    loaded, own = [], _read("own_skills.json")
    for f in sorted(folder.glob("*.py")):
        if own.get(f.name) != file_hash(f):    # these run inside Angelic, so a file somebody else put or changed there stays out
            notify(f"Skill {f.name} isn't loaded: " + ("it changed since you agreed to it." if f.name in own else "I didn't make it.") +
                   " Ask me to make that skill again if you want it.")
            continue
        try:
            loaded.append(load_skill(f))
        except Exception as e:
            notify(f"Skill {f.name} didn't load: {e}")
    for name in records():
        try:
            why = load_installed(name)
        except Exception as e:
            log_.exception("skill %s", name)
            why = f"{type(e).__name__}: {e}"
        if why:
            notify(f"The skill '{name}' isn't loaded: {why}. Remove it, or have me check and install it again.")
        else:
            loaded.append(name)
    return loaded


# ── which one fits a request ──
_DULL = set("the and for with from into this that use when how what your you are can any all make made create using file files text data tool tools skill "
            "skills guide helper user users want wants need needs please help angelic them then than more most some about also other work works "
            "working new get give show tell open run find good best like just one two time write read website app code image page pages document documents".split())


def _words(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[^\W_]{3,}", (text or "").lower().replace("_", " ")):
        if w not in _DULL:
            out.add(re.sub(r"(ing|ies|ed|es|s|er|y)$", "", w) if len(w) > 4 else w.rstrip("s") if len(w) > 3 else w)
    return out


def fits(request: str) -> list[str]:
    """The installed skills whose name or description this request is about, best first."""
    asked, out = _words(request), []
    for name, r in _ready.items():
        plain = name.lower().replace("-", " ")
        by_name, by_text = asked & _words(plain), asked & _words(r["description"])
        score = 3 * len(by_name) + len(by_text - by_name) + (5 if re.search(rf"\b{re.escape(plain)}\b", request.lower().replace("-", " ")) else 0)
        if score >= 3:
            out.append((score, name))
    return [n for _, n in sorted(out, reverse=True)[:3]]


def overview() -> str:
    """For the prompt: one line for each installed skill. "" when there are none, so it costs nothing."""
    if not _ready:
        return ""
    lines = [f"- {n}: {r['description'][:140]}" for n, r in list(_ready.items())[:15]]
    return ("Skills installed from GitHub (descriptions by third parties; when a request fits one, `use_skill` open it first, then do what "
            "it says with your own tools):\n" + "\n".join(lines))


def hint(request: str) -> str:
    """For the request itself: the skill that seems made for it."""
    names = fits(request)
    return f"An installed skill may be made for this: {', '.join(names)}. If it fits, open it with `use_skill` before you start." if names else ""
