"""The skills Angelic writes himself: looked over before the user is asked, tried out before they are kept, and run in a process of their own.

A skill is only kept when a real test run of it gave a real result. (On 26 Dec 2026 he had saved one that only printed what it would do, never
ended, and had a description that made two online services refuse every request.)
"""
from __future__ import annotations

import ast
import json
import logging
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from . import config
from .util import CREATE_NO_WINDOW, kill_tree

log = logging.getLogger("angelic.skills")
CHILD = Path(__file__).parent / "tools" / "own_child.py"
LIMIT = 110                    # seconds; the tool call itself gives up at 120
MOST = 400_000                 # characters of a result
# what a skill can't ask of him: more skills, his own steering, and money
NOT_FROM_A_SKILL = {"create_skill", "remove_skill", "trade_execute", "plan", "step", "ask_user", "use_tools", "subagents", "code_agent", "lesson", "remember", "forget", "mcp", "github_skills",
                    "use_skill", "listening", "clap_listening", "learn_my_voice", "guest_voice"}

_HOLLOW = re.compile(r"\bplace-?holder\b|\bin a real[- ](?:world )?(?:integration|implementation|version|app|scenario|system)\b|\b(?:we|this) (?:just |only |would |will )?simulates?\b|\bsimulated? (?:the |a )?(?:response|result|data|call)\b|"
                     r"\bnot (?:yet )?implemented\b|\bNotImplementedError\b|\bTODO\b|\bFIXME\b|\bactual (?:integration|implementation|logic|code) (?:would|goes|here)\b|\bwould (?:need|require) (?:communication|integration)\b|"
                     r"\b(?:dummy|mock|fake|hard-?coded) (?:data|response|result|value|implementation)s?\b|\byour[_ -]api[_ -]key\b", re.I)
_BODY = re.compile(r"\b(?:clap|snap)(?:s|ping)?\b.{0,40}\b(?:listen|detect|wake|hear)|\b(?:listen|detect|wake|hear)\w*\b.{0,40}\b(?:clap|snap)(?:s|ping)?\b|\bwake ?word\b", re.I)


# ── reading it, without running it ──
def spec_of(path: Path) -> dict:
    """The SPEC of a skill file. Only read: nothing in the file runs inside Angelic."""
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SPEC" for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError("it has no SPEC")


def _plain(parameters) -> dict:
    """The arguments as {name: {"type": ...}}, however the model wrote them down."""
    p = parameters
    if isinstance(p, str):
        p = json.loads(p or "{}")
    if isinstance(p, dict) and isinstance(p.get("properties"), dict):
        p = p["properties"]
    if isinstance(p, list):
        p = {(x if isinstance(x, str) else x.get("name")): (x if isinstance(x, dict) else {}) for x in p}
    if not isinstance(p, dict):
        raise ValueError("parameters must be a JSON object like {\"city\": {\"type\": \"string\"}}")
    from .tools import sound_schema
    out = {}
    for k, v in p.items():
        v = {"type": v} if isinstance(v, str) else dict(v) if isinstance(v, dict) else {}
        v.pop("name", None)
        v.pop("required", None)
        out[str(k)] = sound_schema(v)
    return out


def _run_function(tree: ast.Module) -> ast.FunctionDef | None:
    return next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run"), None)


def _own(fn):
    """What belongs to this function itself, not to functions inside it."""
    todo = list(ast.iter_child_nodes(fn))
    while todo:
        n = todo.pop()
        yield n
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            todo += ast.iter_child_nodes(n)


def look(name: str, description: str, code: str, parameters) -> tuple[str, dict]:
    """(what is wrong with it, or ""; its description for the models). Everything that can be seen without running it."""
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,40}", name or ""):
        return "name must be snake_case letters/numbers (3-40 chars).", {}
    try:
        props = _plain(parameters)
    except (ValueError, TypeError, AttributeError) as e:
        return f"parameters is not valid: {e}", {}
    try:
        tree = ast.parse(code or "")
    except SyntaxError as e:
        return f"syntax error in line {e.lineno}: {e.msg}", {}
    fn = _run_function(tree)
    if fn is None:
        return "code must define a plain function run(...).", {}
    if _BODY.search(f"{name.replace('_', ' ')} {description}"):
        return "hearing claps, snaps or a wake word is built into you: use the clap_listening tool. A skill can't reach your ears.", {}
    m = _HOLLOW.search(code)
    if m:
        return (f"this code doesn't do the job, it only pretends to (\"{m.group(0)}\"). Write code that really does it. If it can't be done, tell the user so plainly.", {})
    body = [n for n in fn.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    if not body or all(isinstance(n, ast.Pass) for n in body):
        return "run() is empty.", {}
    gives = [n for n in _own(fn) if isinstance(n, ast.Return) and n.value is not None]
    if not gives:
        return "run() never returns anything. It must return its result as text (print is not seen).", {}
    if len(body) == 1 and isinstance(body[0], ast.Return) and isinstance(body[0].value, ast.Constant):
        return "run() only returns a fixed sentence, so it does nothing.", {}
    for loop in (n for n in ast.walk(tree) if isinstance(n, ast.While)):
        if isinstance(loop.test, ast.Constant) and loop.test.value and not any(isinstance(n, (ast.Break, ast.Return, ast.Raise)) for n in ast.walk(loop)):
            return "the loop in it never ends. A skill does one thing and returns its result; use `reminder` or a schedule for things that repeat.", {}
    a = fn.args
    takes = [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs]
    free = len(a.posonlyargs + a.args) - len(a.defaults)
    must = [x.arg for x in (a.posonlyargs + a.args)[:free]] + [x.arg for x, d in zip(a.kwonlyargs, a.kw_defaults, strict=True) if d is None]
    if a.kwarg is None:
        stray = [k for k in props if k not in takes]
        if stray:
            return f"parameters names {', '.join(stray)}, but run() takes {', '.join(takes) or 'nothing'}.", {}
    missing = [k for k in takes if k not in props]
    if missing:
        return f"run() takes {', '.join(missing)}, which parameters doesn't describe.", {}
    used = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    idle = [k for k in takes if k not in used]
    if idle and "locals" not in used:
        return f"run() never uses {', '.join(idle)}. Use it or leave it out.", {}
    from .tools.skill_scan import BAD, Report, scan_python
    rep = Report()
    scan_python(code, f"{name}.py", rep)
    bad = [what for level, _, what in rep.findings if level == BAD]
    if bad:
        return "refused by my security check: " + "; ".join(bad[:4]) + ".", {}
    return "", {"type": "object", "properties": props, "required": must}


def example(test, params: dict) -> tuple[dict, str]:
    """The arguments of the test run, and what is wrong with them."""
    if isinstance(test, str):
        try:
            test = json.loads(test) if test.strip() else {}
        except ValueError:
            return {}, "test must be a JSON object with the arguments of a real example call."
    if not isinstance(test, dict):
        return {}, "test must be a JSON object with the arguments of a real example call."
    lacks = [k for k in params["required"] if k not in test]
    if lacks:
        return {}, f"test must have a real example for {', '.join(lacks)}, so I can try the skill before I keep it."
    stray = [k for k in test if k not in params["properties"]]
    if stray:
        return {}, f"test has {', '.join(stray)}, which run() doesn't take."
    return test, ""


# ── running it ──
def _python() -> str:
    p = Path(sys.executable)
    plain = p.with_name("python.exe")
    return str(plain if p.name.lower() == "pythonw.exe" and plain.exists() else p)


def run(path: Path, args: dict, ctx=None, limit: float = LIMIT, trying: bool = False) -> tuple[str, str]:
    """("ok" | "error" | "nothing" | "timeout" | "stopped", text). trying: his tools that change something are only noted, not used."""
    from .core import runtime
    from .core.redact import SECRET_ENV, without_keys
    work = config.DATA / "skill_work" / path.stem.lstrip("_")
    work.mkdir(parents=True, exist_ok=True)
    mark = uuid.uuid4().hex
    env = {**{k: v for k, v in without_keys().items() if not SECRET_ENV.search(k)}, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    with tempfile.TemporaryFile() as said:
        p = subprocess.Popen([_python(), "-X", "utf8", "-B", str(CHILD)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=said, cwd=str(work), env=env,
                             creationflags=CREATE_NO_WINDOW, encoding="utf-8", errors="replace")
        q: queue.Queue = queue.Queue()

        def read():
            for line in p.stdout:
                q.put(line)
            q.put(None)
        threading.Thread(target=read, name="skill-out", daemon=True).start()
        end = time.time() + limit
        try:
            p.stdin.write(json.dumps({"path": str(path), "args": args, "work": str(work), "mark": mark}) + "\n")
            p.stdin.flush()
            while True:
                if runtime.cancelled():
                    return "stopped", "Stopped: the user cancelled it."
                try:
                    line = q.get(timeout=0.1)
                except queue.Empty:
                    if time.time() > end:
                        return "timeout", f"it wasn't finished after {int(limit)} s, so I stopped it"
                    continue
                if line is None:
                    said.seek(0)
                    last = said.read()[-600:].decode("utf-8", "replace").strip()
                    return "error", "it broke off without a result" + (f": {last}" if last else "")
                if not line.startswith(mark):
                    continue
                got = json.loads(line[len(mark):])
                if "tool" in got:
                    t0 = time.time()
                    out = _tool(got["tool"], got["args"], ctx, trying)
                    end += time.time() - t0                    # (waiting for the user's yes isn't the skill's time)
                    p.stdin.write(json.dumps({"out": out}) + "\n")
                    p.stdin.flush()
                    continue
                if "error" in got:
                    return "error", got["error"]
                text = str(got["out"])[:MOST].strip()
                if not text:
                    said.seek(0)
                    printed = said.read()[:300].decode("utf-8", "replace").strip()
                    return "nothing", "run() gave nothing back" + (f" (it only printed: {printed[:200]})" if printed else "")
                return "ok", text
        except (OSError, ValueError) as e:
            return "error", f"{type(e).__name__}: {e}"
        finally:
            if p.poll() is None:
                kill_tree(p.pid)
            for f in (p.stdin, p.stdout):
                try:
                    f.close()
                except OSError:
                    pass


def _tool(name: str, args: dict, ctx, trying: bool) -> str:
    """One of Angelic's own tools for a skill, with every rule and question that holds for himself."""
    from .core import policy
    from .tools import TOOLS, run_tool
    if ctx is None:
        return "Error: his tools can't be used here."
    if name == "say":
        speaker = getattr(ctx.extra.get("hud"), "speaker", None)
        if trying or speaker is None:
            return "ok"
        speaker.say(str(args.get("text") or "")[:600])
        return "ok"
    t = TOOLS.get(name)
    if t is None:
        return f"Error: there is no tool named {name!r}."
    if name in NOT_FROM_A_SKILL or t.source != "built-in":
        return f"Error: a skill can't use {name}."
    if trying and policy.classify(name, args, ctx.cfg).tier != "read":
        return "ok (only a test run: not really done)"
    return run_tool(name, args, ctx)


# ── keeping it ──
def prove(name: str, code: str, args: dict, expect: str, ctx) -> tuple[bool, str]:
    """Really run it with the example. (True, its result), or (False, what to repair)."""
    with tempfile.TemporaryDirectory(prefix="skill_", ignore_cleanup_errors=True) as d:
        path = Path(d) / f"{name}.py"
        path.write_text(code, encoding="utf-8")
        how, out = run(path, args, ctx, limit=40, trying=True)
    if how == "stopped":
        return False, out
    if how != "ok":
        return False, f"the test run failed: {out}"
    if re.match(r"\W*(?:error|failed|failure|traceback|exception|could ?n[o']t|can ?n[o']t|unable to)\b", out, re.I):
        return False, f"the test run gave an error back: {out[:300]}"
    if expect and re.sub(r"\s+", " ", expect).lower() not in re.sub(r"\s+", " ", out).lower():
        return False, f"the test run gave \"{out[:300]}\", which doesn't contain what you said to expect (\"{expect[:100]}\"). Repair the code, or the expectation if that was wrong"
    return True, out


def remove(name: str) -> str:
    """Out of use at once; the file is kept in data/skills_removed."""
    from .tools import TOOLS
    path = config.SKILLS / f"{name}.py"
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,40}", name or "") or not path.is_file():
        return f"Error: I have no skill of my own called {name}."
    aside = config.DATA / "skills_removed"
    aside.mkdir(parents=True, exist_ok=True)
    os.replace(path, aside / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}.py")
    for n in [n for n, t in TOOLS.items() if t.source == f"skill:{path.name}"]:
        del TOOLS[n]
    return f"The skill '{name}' is gone. (Its file is kept in {aside} in case you want it back.)"
