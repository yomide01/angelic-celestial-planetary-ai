"""`code_agent`: Junior's coding engine - OpenCode (open source, MIT) run headless inside a project.

Junior stays in charge: it plans with the user (code_proposal), hands a well-specified job to the agent, watches
every step live in its own Code tab (the files the agent writes, every command it runs and its output), and
then checks the result itself with code_check before calling anything done. The agent is just a stronger pair
of hands for writing and fixing code: it reads the whole project, edits many files, runs tests and iterates.

Models: OpenCode's own free models (no key; their allowance is separate from Junior's brains, so Junior's
quotas last longer), then Junior's Gemini / Groq / OpenRouter keys if those are busy. The keys go only into the
agent's process environment - never into logs, prompts or the Code tab.

Safety: the agent may edit files and run commands only inside the project folder (external_directory: deny);
pushing, deleting folders recursively, formatting disks, shutting down, and touching Junior's own settings are
denied outright.
"""
from __future__ import annotations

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
from . import gate, tool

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
STALL = 210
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


def _env() -> dict:
    env = without_keys()
    env["OPENCODE_CONFIG_CONTENT"] = _config()
    if os.getenv("GEMINI_API_KEY"):
        env["GOOGLE_GENERATIVE_AI_API_KEY"] = os.environ["GEMINI_API_KEY"]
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


def _run_once(ctx, exe: str, proj: Path, model: str, task: str, cont: bool, timeout: float) -> dict:
    from ..core import runtime
    cmd = [exe, "run", "--format", "json", "--model", model, "--dir", str(proj)]
    if cont:
        cmd.append("--continue")
    cmd.append(task)
    p = subprocess.Popen(cmd, cwd=proj, env=_env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", creationflags=0x08000000)
    job = _tie(p)
    res = {"model": model, "text": [], "tools": [], "errors": [], "tests": "", "tokens": 0, "late": False, "closed": False, "stalled": False}
    end = runtime.awake() + timeout
    lines: queue.Queue = queue.Queue()
    heard = runtime.awake()

    def pump():
        for ln in p.stdout:
            lines.put(ln)
        lines.put(None)
    threading.Thread(target=pump, name="opencode-output", daemon=True).start()
    try:
        while True:                  # "stop" and the time limit work even while the agent is silent
            runtime.check()
            if runtime.awake() > end:
                res["errors"].append(f"stopped after {int(timeout)} s")
                res["late"] = True
                break
            try:
                line = lines.get(timeout=0.5)
            except queue.Empty:
                if runtime.awake() - heard > STALL:      # one endless answer: it would be cut off anyway, and nothing would be saved
                    res["errors"].append(f"nothing came for {STALL} s")
                    res["late"] = res["stalled"] = True
                    break
                continue
            if line is None:
                break
            heard = runtime.awake()
            line = line.strip()
            if not line.startswith("{"):
                if "error" in line.lower():
                    res["errors"].append(line[:300])
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            part = ev.get("part") or {}
            kind = ev.get("type")
            if kind == "tool_use":
                res["closed"] = False
                st = part.get("state") or {}
                name, inp = part.get("tool", "?"), st.get("input") or {}
                out = str(st.get("output") or st.get("error") or "")
                what = inp.get("command") or inp.get("filePath") or inp.get("path") or inp.get("pattern") or ""
                res["tools"].append(f"{name} {str(what)[:120]}")
                if name == "bash" and any(w in str(what).lower() for w in ("test", "pytest", "unittest", "npm run")):
                    res["tests"] = out[-1500:]
                _emit(ctx, proj, f"{name} {str(what)[:150]}", out or json.dumps(inp)[:1500],
                      ok=st.get("status") != "error")
            elif kind == "text" and part.get("text"):
                res["text"].append(part["text"])
                res["closed"] = True             # it ended with words, not in the middle of the work
                _emit(ctx, proj, "says", part["text"])
            elif kind == "step_finish":
                res["tokens"] += int((part.get("tokens") or {}).get("total") or 0)
            elif kind == "error" or ev.get("error"):
                res["errors"].append(json.dumps(ev.get("error") or ev)[:400])
        if runtime.awake() < end:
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


def _sources(proj: Path) -> dict:
    """The project's own code files with size and time: what really changed, whatever the agent says."""
    from .coding import SKIP_DIRS
    out = {}
    for f in proj.rglob("*"):
        if f.suffix.lower() in CODE and not any(p in SKIP_DIRS for p in f.relative_to(proj).parts):
            try:
                st = f.stat()
                out[str(f.relative_to(proj))] = (st.st_size, st.st_mtime)
            except OSError:
                pass
    return out


def _free_now(models: list[str]) -> list[str]:
    """OpenCode's free models come and go: drop the ones it no longer offers, add new ones at the end."""
    if time.time() - _offer["at"] > 6 * 3600:
        try:
            r = subprocess.run([opencode_exe(), "models", "opencode"], capture_output=True, text=True, timeout=40, creationflags=0x08000000)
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
    from .coding import SKIP_DIRS, _approved, _project, plans_first
    if not plans_first(ctx):
        return None
    proj = _project(str(args.get("project") or ""))
    if not proj.exists():
        return None
    sources = [f for f in proj.rglob("*") if f.is_file() and f.suffix in (".py", ".js", ".ts", ".tsx", ".jsx", ".html")
               and not any(part in SKIP_DIRS for part in f.relative_to(proj).parts)]
    if len(sources) < 3 and not _approved(ctx, proj):
        return ("Not run: this is a new build. First show the user the plan with code_proposal (structure, "
                "dependencies, install commands) and get the go-ahead, then hand the job to code_agent.")
    return None


@tool("code_agent",
      "Your coding engine: hand a coding job to OpenCode, a full coding agent that works INSIDE the project - it "
      "reads the whole codebase, writes and edits many files, runs commands and tests, and fixes until they pass. "
      "Use it to build features, fix bugs, refactor, write tests, explain a codebase. Progress shows live in your "
      "Code tab. `project` = name in Documents\\Code (create it first with code_project); `task` = complete, "
      "specific instructions (what to build, files, behaviour, edge cases, 'write tests and make them pass'); "
      "`continue` = carry on its previous session in this project (follow-up fixes). Afterwards ALWAYS run "
      "code_check yourself and read the key files before telling the user it works.",
      {"project": {"type": "string"}, "task": {"type": "string"}, "model": {"type": "string"},
       "continue": {"type": "boolean"}},
      ["project", "task"], group="coding")
def code_agent(ctx, project: str, task: str, model: str = "", **kw):
    from ..core import runtime
    from .coding import _project
    exe = opencode_exe()
    if not exe:
        return ("Error: the coding agent (OpenCode) isn't installed. Install it with: npm install -g opencode-ai "
                "(ask the user first).")
    proj = _project(project)
    if not proj.exists():
        return f"Error: {proj} doesn't exist. Create it first with code_project create."
    ctx.extra["last_project"] = str(proj)
    cfg = (ctx.cfg.get("coding") or {})
    models = [model] if model else list(cfg.get("agent_models") or DEFAULT_MODELS)
    timeout = float(cfg.get("agent_timeout", 1200))
    rules = ("\n\nOrder of work: first write a complete working version of everything asked for (every page and feature), then test "
             "it, and only then polish. Don't spend the first minutes on pictures, fonts or research: use simple ones (SVG or CSS) "
             "until it all works.\nForms: check the meaning of every box, not only that it's filled. Trim spaces; names, phone numbers, "
             "postcodes, card numbers, dates and prices each get their own check; a wrong one shows a clear message beside that box and "
             "stops the form. A back end checks everything again itself. Try each box with nothing, only spaces, letters where numbers "
             "belong, and good values.\nPictures: look at each one before using it; its name, colour and description must match what it "
             "shows. Install only packages the code really uses.\nNever close or stop "
             "any program: the user is working on this laptop. For tests start your own server on a free port and your own headless browser "
             "with its own profile folder; they end by themselves when you finish.\nRules: work only inside this project folder. Use the project's own environment (.venv for Python: "
             ".venv\\Scripts\\python.exe; npm for Node). Write ONE file per step and keep files under 300 lines (split bigger "
             "ones): long answers get cut off. Write tests for the logic and run them until they pass. "
             "Don't push to git or delete folders. When finished, reply with: what you built or changed, the files, "
             "how to run it, and the exact test result.")
    tried, done, before = [], [], _sources(proj)
    must_write = not ONLY_LOOKING.search(task)
    net_waits = 0
    for m in _free_now(models)[:6]:
        _emit(ctx, proj, f"starting ({m})", task[:1500])
        say, cont, rounds = task + rules, bool(kw.get("continue")), 0
        while True:
            res = _run_once(ctx, exe, proj, m, say, cont, timeout)
            done += res["tools"]
            offline = any(w in " ".join(res["errors"]).lower()
                          for w in ("enotfound", "getaddrinfo", "econnreset", "econnrefused", "network", "etimedout"))
            if offline and not res["tools"] and net_waits < 3:
                net_waits += 1           # the internet dropped for a moment: wait and try again, same model
                _emit(ctx, proj, "no internet - waiting to retry", "\n".join(res["errors"])[-500:], ok=False)
                runtime.sleep(15)
                continue
            changed = sorted(f for f, v in _sources(proj).items() if before.get(f) != v)
            # out of time, or its answer was cut off in the middle (free models drop long answers): it carries on
            if (res["late"] or not res["closed"]) and (res["tools"] or res["stalled"]) and rounds < (5 if changed else 1):
                rounds += 1
                _emit(ctx, proj, "carrying on", f"Cut off before the end; {len(changed)} files written so far.")
                say, cont = (("Written so far: " + ", ".join(changed) if changed else "You were cut off and NOTHING is written yet") +
                             ". Carry on: write ONE file per step, under 250 lines each (split bigger ones), starting now. Everything "
                             "asked for must exist and work before any polish." + rules), True
                continue
            break
        tried.append(m)
        if res["text"] or res["tools"]:
            if changed or not must_write:
                break
            res["errors"].append("it wrote nothing")
        _emit(ctx, proj, f"{m} didn't work", "\n".join(res["errors"])[-1500:] or "no output", ok=False)
    else:
        return ("Error: the coding agent wrote nothing with any model (" + ", ".join(tried) + "): " +
                "; ".join(res["errors"])[:600] + ". Do the job yourself with write_file, one file at a time.")
    res["tools"] = done
    summary = "\n".join(res["text"])[-3000:] or "(it gave no summary)"
    steps = res["tools"]
    shown = steps if len(steps) <= 25 else steps[:10] + [f"... {len(steps) - 20} more ..."] + steps[-10:]
    return (("" if res["closed"] and not res["late"] else "NOT FINISHED: it was cut off. Call code_agent again with continue=true for the "
             "rest.\n") + f"Files written or changed: {', '.join(changed[:40]) or 'none'}\n" + f"Coding agent finished (model {res['model']}, {len(steps)} actions"
            + (f", {res['tokens']} tokens" if res["tokens"] else "") + ").\n"
            f"Its report:\n{summary}\n\nWhat it did:\n- " + "\n- ".join(shown or ["(nothing)"]) +
            (f"\n\nLast test run it saw:\n{res['tests']}" if res["tests"] else "") +
            ("\n\nProblems:\n" + "\n".join(res["errors"])[:800] if res["errors"] else "") +
            "\n\nNEXT: run code_check on this project and look at the key files yourself before saying it works.")
