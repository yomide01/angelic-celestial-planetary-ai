"""`code_agent`: Junior's coding engine - OpenCode (open source, MIT) run headless inside a project.

Junior stays in charge: it plans with the user (code_proposal), hands a well-specified job to the agent, watches
every step live in its own Code tab (the files the agent writes, every command it runs and its output), and
then checks the result itself with code_check before calling anything done. The agent is just a stronger pair
of hands for writing and fixing code: it reads the whole project, edits many files, runs tests and iterates.

Big jobs go in parts: first a version that runs, then the rest, then the proof. After each part Junior starts the
app and runs the tests itself, and what it finds goes into the next part. A coder that is silent, repeats itself or
only looks around is stopped and carries on in the same session, so nothing it did is lost. A small fix doesn't
come here: edit_file does it in seconds. All its changes can be taken back at once (edit_file undo).

Models: OpenCode's own free models (no key; their allowance is separate from Junior's brains, so Junior's
quotas last longer), then Junior's Gemini / Groq keys if those are busy. Only the one key the chosen model needs goes
into the agent's process environment - never into logs, prompts or the Code tab.

Safety: the agent may edit files and run commands only inside the project folder (external_directory: deny);
pushing, deleting folders recursively, formatting disks, shutting down, and touching Junior's own settings are
denied outright.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from ..core.redact import without_keys
from . import code_edit, code_map, gate, tool
from . import code_text as ct

DEFAULT_MODELS = ["opencode/hy4-flash-free", "opencode/muse-ember-1.1-free", "opencode/mimo-v2.6-flash-free", "opencode/big-pickle",
                  "opencode/deepseek-v4.1-flash-free", "google/gemini-3.8-flash", "groq/openai/gpt-oss-120b"]   # measured 23 Dec 2026, fastest first
DENY = ["git push*", "git reset --hard*", "rm -rf*", "rm -r *", "rmdir /s*", "rd /s*", "del /s*", "del /q /s*",
        "Remove-Item*-Recurse*", "format *", "shutdown*", "Restart-Computer*", "Stop-Computer*", "reg delete*",
        "*config.yaml*", "*AI BOT*", "*\\.junior\\*", "curl*| *sh*", "iwr*|*iex*",
        # it never closes programs: "every Chrome" is the user's Chrome too. What it starts itself ends with it (_tie)
        "*Stop-Process*", "*spps *", "*taskkill*", "*tskill*", "kill *", "*| kill*", "*; kill*", "*pkill*", "*killall*", "*.Kill(*", "*.Terminate(*",
        "*Win32_Process*Terminate*", "*wmic*process*", "*Stop-Service*", "*process.kill*"]


CODE = {".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".html", ".css", ".json", ".java", ".c", ".cpp", ".cs", ".go", ".rs", ".php", ".sql",
        ".mq5", ".mqh", ".ps1", ".sh", ".vue", ".svelte", ".yaml", ".yml", ".toml", ".md"}
STALL = 210            # silent this long in the middle of its work
NO_START = 120         # not one word since it began
IN_COMMAND = 420       # a command it runs may take longer (an install, a long test)
LOOKING = 300          # reading and fetching for this long without writing a line
BUDGET = 3300          # everything together; the tool itself is given up on after 4000
WRITES = {"write", "edit", "multiedit", "patch", "apply_patch"}
SHELLS = {"bash.exe", "sh.exe", "cmd.exe", "powershell.exe", "pwsh.exe"}
ONLY_LOOKING = re.compile(r"^\W*(explain|review|describe|read|look|find|check|why|what|how|list|summari[sz]e)\b", re.I)
_offer: dict = {"at": 0.0, "models": []}


def opencode_exe() -> str | None:
    """The real program first: npm's opencode.cmd cuts the instructions off at the first line break."""
    found = shutil.which("opencode")
    roots = [Path(os.environ.get("APPDATA", "")) / "npm"] + ([Path(found).parent] if found else [])
    for r in roots:
        exe = r / "node_modules" / "opencode-ai" / "bin" / "opencode.exe"
        if exe.exists():
            return str(exe)
    return found


def _config() -> str:
    bash = {"*": "allow"}
    bash.update({p: "deny" for p in DENY})
    return json.dumps({"permission": {"edit": "allow", "bash": bash, "webfetch": "allow",
                                      "external_directory": "deny"}, "autoupdate": False, "share": "disabled"})


def _env(model: str = "") -> dict:
    env = without_keys()
    env["OPENCODE_CONFIG_CONTENT"] = _config()
    for firm, mine, theirs in (("google/", "GEMINI_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY"), ("groq/", "GROQ_API_KEY", "GROQ_API_KEY")):
        env.pop(mine, None)
        if model.startswith(firm) and os.getenv(mine):
            env[theirs] = os.environ[mine]
    return env


def _emit(ctx, proj: Path, title: str, out: str, ok: bool = True):
    hud = ctx.extra.get("hud")
    if hud is None:
        return
    try:
        hud.emit(type="code", title=("OpenCode: " + title)[:200], out=out[-4000:], project=str(proj),
                 files=hud.project_files(str(proj)) if hasattr(hud, "project_files") else [], ok=ok)
    except Exception:
        pass


def _command(exe: str, model: str, proj: Path, cont: bool, say: str) -> list[str]:
    return [exe, "run", "--format", "json", "--model", model, "--dir", str(proj), *(["--continue"] if cont else []), say]


def _in_command(pid: int) -> bool:
    """Is it silent because a command of its own is still running?"""
    import psutil
    try:
        return any(c.name().lower() in SHELLS for c in psutil.Process(pid).children(recursive=True))
    except psutil.Error:
        return False


def _run_once(ctx, exe: str, proj: Path, model: str, task: str, cont: bool, timeout: float, must_write: bool = True, where: str = "") -> dict:
    from ..core import runtime
    p = subprocess.Popen(_command(exe, model, proj, cont, task), cwd=proj, env=_env(model), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", creationflags=0x08000000)
    job = _tie(p)
    res = {"model": model, "text": [], "tools": [], "errors": [], "tests": "", "tokens": 0, "late": False, "closed": False, "stuck": "", "wrote": []}
    began = heard = told = runtime.awake()
    end = began + timeout
    lines: queue.Queue = queue.Queue()
    last, same, bad = None, 0, 0

    def pump():
        for ln in p.stdout:
            lines.put(ln)
        lines.put(None)
    threading.Thread(target=pump, name="opencode-output", daemon=True).start()

    def stop(why: str, kind: str = "stuck"):
        res["errors"].append(why)
        res["late"], res["stuck"] = True, kind
        _emit(ctx, proj, f"stopped: {why}", "It carries on from here.", ok=False)
    try:
        while True:                  # "stop" and the time limit work even while the agent is silent
            runtime.check()
            now = runtime.awake()
            if now > end:
                stop(f"stopped after {int(timeout)} s", "time")
                break
            if must_write and not res["wrote"] and len(res["tools"]) >= 8 and now - began > LOOKING:
                stop(f"{len(res['tools'])} steps in {int(now - began)} s and nothing written", "looking")
                break
            try:
                line = lines.get(timeout=0.5)
            except queue.Empty:
                quiet = now - heard
                if quiet > (STALL if heard > began else NO_START) and (quiet > IN_COMMAND or not _in_command(p.pid)):
                    stop(f"nothing came for {int(quiet)} s", "silent")      # one endless answer: it would be cut off anyway
                    break
                if now - max(heard, told) > 45:
                    told = now
                    _emit(ctx, proj, f"still working{where}: {int(now - began) // 60 + 1} min, {len(res['wrote'])} files written",
                          "Last step: " + (res["tools"][-1] if res["tools"] else "thinking"))
                continue
            if line is None:
                break
            line = line.strip()
            if not line.startswith("{"):
                if "error" in line.lower():
                    res["errors"].append(line[:300])
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            heard = runtime.awake()
            part = ev.get("part") or {}
            kind = ev.get("type")
            if kind == "tool_use":
                res["closed"] = False
                st = part.get("state") or {}
                name, inp = part.get("tool", "?"), st.get("input") or {}
                out = str(st.get("output") or st.get("error") or "")
                what = inp.get("command") or inp.get("filePath") or inp.get("path") or inp.get("pattern") or ""
                failed = st.get("status") == "error"
                res["tools"].append(f"{name} {str(what)[:120]}")
                if name in WRITES and not failed:
                    rel = _short(proj, str(what))
                    if rel not in res["wrote"]:
                        res["wrote"].append(rel)
                if name == "bash" and any(w in str(what).lower() for w in ("test", "pytest", "unittest", "npm run")):
                    res["tests"] = out[-1500:]
                _emit(ctx, proj, f"{name} {str(what)[:150]}", out or json.dumps(inp)[:1500], ok=not failed)
                this = hashlib.sha1(json.dumps([name, inp, out[:3000]], sort_keys=True, default=str).encode()).digest()
                same, last, bad = same + 1 if this == last else 1, this, bad + 1 if failed else 0
                if same >= 4 or bad >= 6:
                    stop(f"the same step {same} times with the same result: {res['tools'][-1]}" if same >= 4 else
                         f"{bad} steps in a row failed, the last: {out.strip()[-200:]}", "loop")
                    break
            elif kind == "text" and part.get("text"):
                res["text"].append(part["text"])
                res["closed"] = True             # it ended with words, not in the middle of the work
                _emit(ctx, proj, "says", part["text"])
            elif kind == "step_finish":
                res["tokens"] += int((part.get("tokens") or {}).get("total") or 0)
            elif kind == "error" or ev.get("error"):
                res["errors"].append(json.dumps(ev.get("error") or ev)[:400])
        if not res["late"]:
            p.wait(timeout=30)
    except subprocess.TimeoutExpired:
        pass                         # it finished talking but didn't exit: ended below
    finally:
        if p.poll() is None:
            _kill(p)
        if job is not None:
            job.Close()              # its test servers and test browsers end too, and nothing else
    res["code"] = p.returncode
    return res


def _short(proj: Path, path: str) -> str:
    try:
        return Path(path).resolve().relative_to(proj.resolve()).as_posix()
    except (ValueError, OSError):
        return path


def _sources(proj: Path) -> dict[str, tuple]:
    """The project's own code files with size and time: what really changed, whatever the agent says."""
    out = {}
    for f in ct.walk(proj, CODE):
        try:
            st = f.stat()
            out[f.relative_to(proj).as_posix()] = (st.st_size, st.st_mtime_ns)
        except OSError:
            pass
    return out


def _as_it_is(proj: Path, files: dict) -> dict[str, bytes]:
    """The files' contents before the coder starts, so that all it does can be undone."""
    out, room = {}, 60_000_000
    for rel, (size, _) in files.items():
        if size < 2_000_000 and size <= room:
            try:
                out[rel] = (proj / rel).read_bytes()
                room -= size
            except OSError:
                pass
    return out


def _what_changed(proj: Path, before: dict) -> list[str]:
    now = _sources(proj)
    return sorted({f for f, v in now.items() if before.get(f) != v} | {f for f in before if f not in now})


def _free_now(models: list[str]) -> list[str]:
    """OpenCode's free models come and go: drop the ones it no longer offers, add new ones at the end."""
    if time.time() - _offer["at"] > 6 * 3600:
        try:
            r = subprocess.run([opencode_exe(), "models", "opencode"], capture_output=True, text=True, timeout=40, creationflags=0x08000000,
                               env=without_keys())
            got = [ln.strip() for ln in r.stdout.splitlines() if re.fullmatch(r"opencode/\S+", ln.strip())]
            if got:
                _offer.update(at=time.time(), models=got)
        except (OSError, subprocess.SubprocessError):
            pass
    now = _offer["models"]
    if not now:
        return models
    free = [m for m in now if m.endswith("-free") or m == "opencode/big-pickle"]
    return [m for m in models if not m.startswith("opencode/") or m in now] + [m for m in free if m not in models]


log = logging.getLogger("junior.coder")


def _tie(p):
    """A group for the coder and everything it starts. It ends when the run does, or when Junior does, however that happens."""
    try:
        import win32job
        job = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
        win32job.AssignProcessToJobObject(job, int(p._handle))
        return job
    except Exception as e:
        log.info("coder not tied to me: %s", e)
        return None


def _kill(p):
    try:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True, timeout=15,
                       creationflags=0x08000000)
    except Exception:
        p.kill()


@gate("code_agent")
def _plan_first(args, ctx) -> str | None:
    """A new build still needs the plan shown first (structure, dependencies, commands)."""
    from .coding import _approved, _project, plans_first
    if not plans_first(ctx):
        return None
    proj = _project(str(args.get("project") or ""))
    if not proj.exists():
        return None
    sources = ct.walk(proj, {".py", ".js", ".ts", ".tsx", ".jsx", ".html"})
    if len(sources) < 3 and not _approved(ctx, proj):
        return ("Not run: this is a new build. First show the user the plan with code_proposal (structure, "
                "dependencies, install commands) and get the go-ahead, then hand the job to code_agent.")
    return None


BIG_JOB = re.compile(r"\b(build|create|from scratch|redesign|refactor|rewrite|migrate|convert|port|whole|entire|every (page|file|screen)|all (the )?(pages|files|screens)|"
                     r"new (app|site|website|page|game|feature|project)|full|complete|test suite|tests? for (all|every)|explain|codebase)\b", re.I)
_COMMON = set("this that with from have when where what then than them they there their should would could make change changed fix fixed bug wrong instead "
              "please into after before only does doesn work works working file files code project line lines says show shows user users page button text the "
              "test tests using some also still must need needs right correct error".split())


def likely(proj: Path, task: str, most: int = 5) -> list[str]:
    """Where in the project this is probably about: "file:line  code"."""
    quoted = [q for q in re.findall(r"[\"'`]([^\"'`\n]{3,60})[\"'`]", task)]
    words = {w for w in re.findall(r"[A-Za-z_][\w-]{3,}", task) if w.lower() not in _COMMON}
    index = code_map.index(proj)
    hits: list[tuple[float, str]] = []
    for rel, f in index.items():
        if code_map.is_test(rel):
            continue
        named = 6.0 if Path(rel).name.lower() in task.lower() else 0.0
        defs = {d[0].split(".")[-1].lower(): d[2] for d in f["defs"]}
        best = (0.0, 0, "")
        for n, x in enumerate(ct.text_of(proj / rel).split("\n"), 1):
            low = x.lower()
            score = 5.0 * sum(q.lower() in low for q in quoted) + sum(w.lower() in low for w in words) + 3.0 * sum(defs.get(w.lower()) == n for w in words)
            if score > best[0]:
                best = (score, n, x.strip())
        if best[0] + named >= 2:
            hits.append((best[0] + named, f"{rel}:{best[1] or 1}  {best[2][:110]}"))
    return [h for _, h in sorted(hits, key=lambda h: -h[0])[:most]]


@gate("code_agent")
def _small_things_directly(args, ctx) -> str | None:
    """A one-place fix takes edit_file seconds and the big coder minutes. Said once; asked again, the coder does it."""
    from .coding import _project
    task = str(args.get("task") or "").strip()
    if args.get("continue") or args.get("parts") or len(task) > 320 or BIG_JOB.search(task) or task.count("\n") > 4 or not task:
        return None
    proj = _project(str(args.get("project") or ""))
    if not proj.is_dir() or not code_map.index(proj.resolve()):
        return None
    seen = ctx.extra.setdefault("small_jobs", set())
    if str(proj).lower() in seen:
        return None
    seen.add(str(proj).lower())
    places = likely(proj.resolve(), task)
    return ("Not run: this is small, so do it yourself, it takes seconds: code_look (symbol or lines) -> edit_file -> code_check only=changed."
            + ("\nProbably here:\n  " + "\n  ".join(places) if places else "")
            + "\nIf it turns out bigger, call code_agent again and it will take it.")


def _here(ctx) -> str:
    """What the coder has to know about the person this is for."""
    from . import code_review
    name, money, dial, zone = code_review.COUNTRIES.get(code_review.country(ctx), ("", "", "", ""))
    return (f"The user lives in {name}: unless the job says otherwise, prices in {money}, phone numbers {dial} or 0..., postal code optional, times shown in "
            f"{zone} (never raw UTC).\n") if name else ""


RULES = """

How to work: write ONE file per step, under 250 lines each (split bigger ones): long answers get cut off. No pictures, fonts or research at the start: use SVG
or CSS until everything works. Change existing files with small edits, not by writing them again.
Forms: trim spaces; names, phone numbers, postcodes, card numbers, dates and prices each get their own check; a wrong one shows a clear message beside that box
and stops the form. The back end checks everything again itself.
Back end: read the port from the PORT setting; answer errors with the right status, never fall over; ? placeholders in SQL; passwords with scrypt or bcrypt; 5 wrong
sign-ins mean a wait; cookies HttpOnly and SameSite; send Content-Security-Policy and X-Content-Type-Options; no key or password in the code.
Pages: a label for every box, alt for every picture, works on a phone and with the keyboard, no dead link, no console.log left.
Pictures: look at each one before using it; its name, colour and description must match what it shows. Install only packages the code really uses.
{here}Never close or stop any program: the user is working on this laptop. For tests start your own server on a free port and your own headless browser with its own
profile folder; they end by themselves when you finish.
Work only inside this project folder, with its own environment (.venv for Python: .venv\\Scripts\\python.exe; npm for Node). Write tests for the logic and run them
until they pass. Don't push to git or delete folders. Reply at the end with: what you built or changed, the files, how to run it, and the exact test result."""

THREE = ["First a version that really runs: it starts with one command, every page and route that was asked for exists and opens, and the main path works from start to "
         "end. One test of the main path. Keep the rest for later parts, but leave no page that says it's coming.",
         "Now everything else that was asked for: go through the job line by line and write what's missing. Empty, wrong and failing cases too. Then make it look good.",
         "Now the proof, no new features: tests for the logic; every form box with nothing, only spaces, letters where numbers belong and good values; every link; "
         "a wrong address; two people at once. Fix what you find."]


def in_parts(task: str, given: list, fresh: bool) -> list[str]:
    """[""]: one go. A big job goes in parts that each end with something that can be tried."""
    if given:
        return [str(x) for x in given if str(x).strip()][:6] or [""]
    points = len(re.findall(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", task, re.M))
    return THREE if len(task) > 1100 or points >= 6 or fresh and len(task) > 450 else [""]


def _try(ctx, proj: Path) -> tuple[bool | None, str]:
    """My own look at what there is now. (True: works, False: it doesn't, None: I couldn't tell.)"""
    from .coding import code_check
    try:
        got = code_check(ctx, str(proj), run=True)
    except Exception as e:                    # my check failing says nothing about the work
        from ..core.runtime import Cancelled
        if isinstance(e, Cancelled):
            raise
        log.exception("the check after a part didn't work")
        return None, f"(my check couldn't run: {e})"
    return True if got.startswith("PASS") else False if got.startswith("FAIL") else None, got


@tool("code_agent",
      "Your big coder (OpenCode) for new apps and work across many files: 5 to 30 minutes. NOT for a fix or small feature: edit_file does that in seconds. `task` "
      "= complete: what to build, behaviour, edge cases, what must be tested. Big jobs go in parts by themselves, each tried out by me; `parts` = your own split. "
      "`continue` = carry on its last session. Then code_check run=true and code_look review.",
      {"project": {"type": "string"}, "task": {"type": "string"}, "parts": {"type": "array", "items": {"type": "string"}}, "model": {"type": "string"},
       "continue": {"type": "boolean"}},
      ["project", "task"], group="coding")
def code_agent(ctx, project: str, task: str, model: str = "", parts: list | None = None, **kw):
    from ..core import runtime
    from .coding import _project
    exe = opencode_exe()
    if not exe:
        return ("Error: the coding agent (OpenCode) isn't installed. Install it with: npm install -g opencode-ai "
                "(ask the user first).")
    proj = _project(project)
    if not proj.exists():
        return f"Error: {proj} doesn't exist. Create it first with code_project create."
    proj = proj.resolve()
    ctx.extra["last_project"] = str(proj)
    cfg = (ctx.cfg.get("coding") or {})
    models = [model] if model else list(cfg.get("agent_models") or DEFAULT_MODELS)
    each, end = float(cfg.get("agent_timeout", 1200)), runtime.awake() + float(cfg.get("agent_budget", BUDGET))
    before = _sources(proj)
    was = _as_it_is(proj, before)
    must_write = not ONLY_LOOKING.search(task) or bool(re.search(r"\b(fix|repair|correct|change|add|write|make|build|remove|replace|improve|update)\b", task, re.I))
    todo = in_parts(task, parts or [], len(before) < 3) if must_write else [""]
    rules = RULES.replace("{here}", _here(ctx)) if must_write else "\n\nOnly look and answer. Change nothing, and work only inside this project folder."
    team = _Team(ctx, exe, proj, _free_now(models)[:6], before, must_write, rules)
    works, seen, repairs, i = None, "", 0, 0
    try:
        while i < len(todo):
            part = todo[i]
            where = f" (part {i + 1} of {len(todo)})" if len(todo) > 1 else ""
            say = (task if not i or not part else "") + (f"\n\nPART {i + 1} of {len(todo)}. {part}\nStop after this part; I try it out before the next." if part else "")
            if seen and works is False:
                say = f"I tried what you have so far. This is wrong, fix it first:\n{seen[:3500]}\n\n{say}"
            ok = team.do(say, bool(kw.get("continue")) or i > 0, min(each, 900 if part else each), end, where)
            if not ok:
                break
            i += 1
            if must_write:
                works, seen = _try(ctx, proj)
                _emit(ctx, proj, f"my own check{where}", seen, ok=works is not False)
            while i == len(todo) and works is False and repairs < 2 and end - runtime.awake() > 240:       # it isn't done while my check fails
                repairs += 1
                if not team.do(f"I checked your work and it isn't right yet. Fix exactly this, with small edits, and run the tests:\n{seen[:4000]}", True,
                               min(each, 600), end, " (fixing what my check found)"):
                    break
                works, seen = _try(ctx, proj)
                _emit(ctx, proj, "my own check again", seen, ok=works is not False)
            if end - runtime.awake() < 120:
                break
    finally:                                  # stopped or not: what it did can be undone in one go
        changed = _what_changed(proj, before)
        code_edit.keep(proj, {f: was.get(f) for f in changed if f in was or f not in before}, "the big coder's work: " + task[:120])
    if not changed and must_write or not (team.text or team.tools):
        return (f"Error: the coding agent wrote nothing (tried {len(team.tried)} times): " + "; ".join(team.errors)[-600:]
                + ". Do the job yourself with edit_file, one small file at a time.")
    left = todo[i:] if len(todo) > 1 else []
    head = "Coding agent finished" if not left and team.closed else "NOT FINISHED: " + (
        f"part {i + 1} of {len(todo)} is still to do. " if left else "it was cut off. ") + "Call code_agent again with continue=true for the rest. Coding agent stopped"
    steps = team.tools
    shown = steps if len(steps) <= 16 else steps[:6] + [f"... {len(steps) - 14} more ..."] + steps[-8:]
    return (f"{head} ({len(steps)} actions" + (f", {len(todo)} parts" if len(todo) > 1 else "") + ").\n"
            f"Files written or changed: {', '.join(changed[:40]) or 'none'}" + (f" and {len(changed) - 40} more" if len(changed) > 40 else "")
            + "\n\nIts own report (not proof):\n" + ("\n".join(team.text)[-2000:] or "(none)")
            + "\n\nWhat it did:\n- " + "\n- ".join(shown or ["(nothing)"])
            + ("\n\nProblems on the way:\n" + "\n".join(team.errors)[-600:] if team.errors else "")
            + (f"\n\nMY OWN CHECK of the result:\n{seen[:3500]}" if seen else "")
            + ("\n\nNEXT: " + ("it does not work yet: fix the FAIL lines with edit_file and run code_check." if works is False else
                                "run code_check, then code_look review, before you say it works.") if must_write else ""))


class _Team:
    """One session of the coder, kept going: cut off, stuck or out of free answers, the next try carries on where it was."""

    def __init__(self, ctx, exe, proj, models, before, must_write, rules):
        self.ctx, self.exe, self.proj, self.models, self.before, self.must_write, self.rules = ctx, exe, proj, list(models), before, must_write, rules
        self.text, self.tools, self.errors, self.tried, self.closed, self.waits = [], [], [], [], False, 0

    def do(self, say: str, cont: bool, timeout: float, end: float, where: str) -> bool:
        """One part. True: it ended by itself with something to show."""
        from ..core import runtime
        _emit(self.ctx, self.proj, f"starting{where}", say[:1500])
        begin, rounds, start = say, 0, _sources(self.proj)
        while self.models:
            m, left = self.models[0], end - runtime.awake()
            if left < 60:
                self.errors.append("out of time")
                return False
            log.info("coder%s with %s", where, m)
            self.tried.append(m)
            res = _run_once(self.ctx, self.exe, self.proj, m, say + self.rules, cont, min(timeout, left), self.must_write, where)
            self.tools += res["tools"]
            self.errors += res["errors"]
            self.text = res["text"] or self.text
            self.closed = res["closed"] and not res["late"]
            changed = _what_changed(self.proj, self.before)
            now = bool(_what_changed(self.proj, start))
            said = " ".join(res["errors"]).lower()
            if self.closed and (now or not self.must_write or changed and cont):
                return True
            if not res["tools"] and self.waits < 3 and any(w in said for w in ("enotfound", "getaddrinfo", "econnreset", "econnrefused", "network", "etimedout")):
                self.waits += 1                # the internet dropped for a moment: wait and try again
                _emit(self.ctx, self.proj, "no internet - waiting to retry", "\n".join(res["errors"])[-500:], ok=False)
                runtime.sleep(15)
                continue
            rounds += 1
            if not res["tools"] or not now and rounds % 2 == 0:       # this one brings nothing: the next one takes over
                self.models.pop(0)
                _emit(self.ctx, self.proj, "that didn't work, trying it another way", "\n".join(res["errors"])[-1200:] or "no answer", ok=False)
            if rounds >= 7:
                return False
            started = cont or bool(res["tools"])
            if not started:
                continue
            why = {"loop": f"You were going in circles ({res['errors'][-1][:300] if res['errors'] else ''}). Don't repeat that step: find out why it fails and do something else.",
                   "looking": "You have looked around long enough and nothing is written yet. Write the first file now, from what you know.",
                   "silent": "Your last answer was too long and got lost. Shorter steps: one file at a time."}.get(res["stuck"], "You were cut off.")
            there = "Written so far: " + ", ".join(changed[:40]) if changed else "NOTHING is written yet"
            say, cont = f"{why} {there}. Carry on where you were; don't start again. The job:\n{begin}", True
        return False
