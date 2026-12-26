"""Junior's coding workspace: projects in Documents\\Code, VS Code, terminals, and installing tools.

Every project gets its own folder, git repository and (for Python) its own virtual environment, so
projects never break each other. The rest of the workshop is next to this: code_map (understanding), code_edit
(exact changes, undo), code_prove (tests, starting the app), code_review (the second look), code_git, and code_agent
for big builds.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ..core.redact import without_keys
from ..util import run_process
from . import ask_if, gate, request_of, tool

log = logging.getLogger("junior.code")
CODE = Path(os.path.expanduser("~")) / "Documents" / "Code"
NO_WINDOW = 0x08000000
NEW_WINDOW = subprocess.CREATE_NEW_CONSOLE
# PowerShell 5.1 left alone garbles anything but plain English, blocks npm (a script) and turns every exit code into 1
SHELL = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass"]
UTF8 = ("[Console]::OutputEncoding=$OutputEncoding=New-Object Text.UTF8Encoding $false; "
        "$ProgressPreference='SilentlyContinue'; ")
# the real exit code of the last command; a program that only wrote warnings to 2>&1 and ended with 0 did work
EXIT = ("\n$junior = if ($?) { 0 } elseif ($LASTEXITCODE) { $LASTEXITCODE } elseif ($LASTEXITCODE -eq 0 -and "
        "$Error[0].FullyQualifiedErrorId -like 'NativeCommandError*') { 0 } else { 1 }\n")


def known_projects(most: int = 20) -> str:
    """The projects that are here, newest first, with what they hold: for planning without asking."""
    if not CODE.is_dir():
        return ""
    ps = sorted((p for p in CODE.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)[:most]
    return "; ".join(f"{p} ({', '.join(sorted(f.name for f in p.iterdir() if f.is_file() and not f.name.startswith('.'))[:7])})" for p in ps)


def _project(name: str) -> Path:
    p = Path(name)
    if not p.is_absolute():
        p = CODE / name
    return p


def _python() -> str:
    """A real Python to create venvs from (not Junior's own venv)."""
    base = getattr(sys, "_base_executable", None) or sys.executable
    return base.replace("pythonw.exe", "python.exe")


def _run(cmd: str, cwd: Path | None = None, timeout: int = 180, env: dict | None = None) -> tuple[int, str]:
    code, out, err = run_process([*SHELL, "-NonInteractive", "-Command", UTF8 + cmd + EXIT + "exit $junior"],
                                 timeout=timeout, cwd=cwd, env=env)
    text = (out + ("\n" + err if err.strip() else "")).strip()
    if code == 124:
        text += " - for servers or long jobs use background=true"
    return code, text


def _middle(text: str, limit: int) -> str:
    """Long output keeps its beginning and its end: the error and the test summary come last."""
    if len(text) <= limit:
        return text
    head = limit // 3
    return f"{text[:head]}\n...[cut: {len(text) - limit} characters in the middle]...\n{text[head - limit:]}"


def _start(p: Path, command: str) -> str:
    """Start a server or long job in its own window, and see whether it really runs before saying so."""
    from ..core import runtime
    from ..util import kill_tree
    fd, name = tempfile.mkstemp(prefix="junior_run_", suffix=".txt")
    os.close(fd)
    note = Path(name)
    script = (UTF8 + "Set-Content -LiteralPath $env:JUNIOR_NOTE 'started'; " + command + EXIT +
              "if (Test-Path -LiteralPath $env:JUNIOR_NOTE) { Set-Content -LiteralPath $env:JUNIOR_NOTE \"ended $junior\" }")
    w = subprocess.Popen([*SHELL, "-NoExit", "-Command", script], cwd=p, env={**_env_for(p), "JUNIOR_NOTE": name},
                         creationflags=NEW_WINDOW)
    said, since, end = "", None, time.time() + 30
    try:
        while w.poll() is None and time.time() < end:
            runtime.sleep(0.3)
            try:
                said = note.read_text(encoding="ascii", errors="replace").strip()
            except OSError:
                continue
            if said.startswith("ended"):
                break
            if said and since is None:
                since = time.time()
            if since and time.time() - since > 4:
                break
    except runtime.Cancelled:
        kill_tree(w.pid)
        raise
    finally:
        note.unlink(missing_ok=True)
    code = w.poll() if w.poll() is not None else int(said.split()[1]) if said.startswith("ended") else None
    if code is None and said:
        return (f"Started in its own window (process id {w.pid}) and still running after 4 s: {command}\n"
                f"Check that it answers before you say it works. To stop it: taskkill /T /F /PID {w.pid}")
    kill_tree(w.pid)          # nothing runs in that window any more
    if code == 0:
        return f"It already finished (exit code 0), so nothing is running in the background: {command}"
    why = f"it ended at once with exit code {code}" if code is not None else "PowerShell couldn't read the command"
    return f"Error: that didn't start: {why}. Run it without background to see its message: {command}"


def _env_for(p: Path) -> dict:
    env = without_keys()
    venv = p / ".venv" / "Scripts"
    if venv.exists():
        env["PATH"] = str(venv) + os.pathsep + env["PATH"]
        env["VIRTUAL_ENV"] = str(p / ".venv")
    nm = p / "node_modules" / ".bin"
    if nm.exists():
        env["PATH"] = str(nm) + os.pathsep + env["PATH"]
    env["PYTHONIOENCODING"] = "utf-8"
    return env


@tool("code_project",
      "Coding projects in Documents\\Code, with git. create: name + kind (python: own venv; node; web: html/css/js; empty). open: in VS Code. terminal: a "
      "PowerShell window there. list. info.",
      {"action": {"type": "string", "enum": ["create", "open", "terminal", "list", "info"]},
       "name": {"type": "string", "description": "project folder name (or a full path)"},
       "kind": {"type": "string", "enum": ["python", "node", "web", "empty"]}},
      ["action"], group="coding")
def code_project(ctx, action: str, name: str = "", kind: str = "python"):
    CODE.mkdir(parents=True, exist_ok=True)
    if action == "list":
        items = sorted(p.name for p in CODE.iterdir() if p.is_dir())
        return f"Projects in {CODE}: " + (", ".join(items) if items else "none yet")
    if not name:
        return "Error: give the project a name."
    p = _project(name)
    from ..core.policy import protected
    if action == "create" and protected(p):
        return f"Error: {p} is a protected location; create projects inside Documents\\Code."
    ctx.extra["last_project"] = str(p)   # later installs/runs without a project name go here
    if action == "create":
        p.mkdir(parents=True, exist_ok=True)
        log = []
        if kind == "python":
            if not (p / ".venv").exists():
                code, out = _run(f'& "{_python()}" -m venv .venv', p, 240)
                log.append("venv created" if code == 0 else f"venv failed: {out[-300:]}")
            if not (p / "main.py").exists():
                (p / "main.py").write_text('def main():\n    print("Hello from Junior")\n\n\nif __name__ == "__main__":\n'
                                           '    main()\n', encoding="utf-8")
            (p / "requirements.txt").touch()
            gi = ".venv/\n__pycache__/\n*.pyc\n.env\n"
        elif kind == "node":
            if not (p / "package.json").exists():
                code, out = _run("npm init -y", p, 120)
                log.append("npm project created" if code == 0 else f"npm init failed: {out[-300:]}")
            if not (p / "index.js").exists():
                (p / "index.js").write_text('console.log("Hello from Junior");\n', encoding="utf-8")
            gi = "node_modules/\n.env\n"
        elif kind == "web":
            for f, body in {"index.html": '<!DOCTYPE html>\n<html lang="en">\n<head>\n  <meta charset="utf-8">\n'
                            '  <title>' + p.name + '</title>\n  <link rel="stylesheet" href="style.css">\n</head>\n'
                            '<body>\n  <h1>' + p.name + '</h1>\n  <script src="script.js"></script>\n</body>\n</html>\n',
                            "style.css": "body { font-family: system-ui, sans-serif; margin: 2rem; }\n",
                            "script.js": "console.log('ready');\n"}.items():
                if not (p / f).exists():
                    (p / f).write_text(body, encoding="utf-8")
            gi = ".env\n"
        else:
            gi = ".env\n"
        if not (p / ".gitignore").exists():
            (p / ".gitignore").write_text(gi, encoding="utf-8")
        if not (p / "README.md").exists():
            (p / "README.md").write_text(f"# {p.name}\n", encoding="utf-8")
        if shutil.which("git") and not (p / ".git").exists():
            code, _ = _run("git init -q; git add -A; git -c user.name=Junior -c user.email=junior@localhost "
                           "commit -q -m 'Project created by Junior'", p, 60)
            log.append("git repository started" if code == 0 else "git init failed")
        nxt = (" NEXT: build it." if not plans_first(ctx) else "" if _approved(ctx, p) else
               " NEXT: before writing the code, show the user the plan with code_proposal (the files you'll create, "
               "the dependencies and the exact install/run/test commands) and wait for their go-ahead.")
        if any("failed" in x for x in log):
            return f"Error: the project folder {p} ({kind}) is there, but not everything worked: " + "; ".join(log)
        return f"Project ready at {p} ({kind}). " + "; ".join(log) + "." + nxt
    if not p.exists():
        return f"Error: no project at {p}. Create it first."
    if action == "open":
        code_cmd = shutil.which("code") or shutil.which("code.cmd")
        if not code_cmd:
            return "Error: VS Code isn't installed. Install it with install winget Microsoft.VisualStudioCode."
        subprocess.Popen([code_cmd, str(p)], creationflags=NO_WINDOW, shell=False, env=without_keys())
        return f"Opened {p.name} in VS Code."
    if action == "terminal":
        q = str(p).replace("'", "''")
        act = f"& '{q}\\.venv\\Scripts\\Activate.ps1'; " if (p / ".venv").exists() else ""
        subprocess.Popen(["powershell", "-ExecutionPolicy", "Bypass", "-NoExit", "-Command", f"Set-Location -LiteralPath '{q}'; {act}"],
                         creationflags=NEW_WINDOW, env=without_keys())
        return f"Opened a terminal in {p.name}" + (" with its Python environment active." if act else ".")
    if action == "info":
        files = []
        for f in sorted(p.rglob("*")):
            rel = f.relative_to(p)
            if any(part in (".venv", "node_modules", ".git", "__pycache__") for part in rel.parts):
                continue
            if f.is_file():
                files.append(f"{rel} ({f.stat().st_size} B)")
            if len(files) >= 80:
                break
        env = "python venv" if (p / ".venv").exists() else "node" if (p / "package.json").exists() else "plain"
        return f"{p} [{env}]\n" + "\n".join(files)
    return "Error: unknown action."


@tool("code_run",
      "Run a command inside a project folder with its environment active (python -> its venv, node -> its node_modules): scripts, tools, pip/npm install. "
      "Tests and starting the app: code_check. background=true: a server or long job in its own window.",
      {"project": {"type": "string"}, "command": {"type": "string"},
       "timeout": {"type": "integer", "description": "seconds, default 180"}, "background": {"type": "boolean"}},
      ["project", "command"], group="coding",
      confirm=lambda a, ctx: ask_if(ctx, "ask_before_shell_commands", f"Run in {a.get('project')}: {a.get('command')}"))
def code_run(ctx, project: str, command: str, timeout: int = 180, background: bool = False):
    from .shell import kills_junior
    if kills_junior(command):
        return "Not run: that command would stop me (Junior)."
    p = _project(project)
    if not p.exists():
        return f"Error: no project at {p}."
    ctx.extra["last_project"] = str(p)
    if background:
        return _start(p, command)
    code, out = _run(command, p, max(5, min(int(timeout), 1800)), _env_for(p))
    return f"{'Error: ' if code else ''}exit code {code}\n{_middle(out, 7000) or '(no output)'}"


_SAFE_PKG = re.compile(r"^[A-Za-z0-9@][A-Za-z0-9@._/+:\[\],=<>!~ \-]{0,119}$")


# Words after which putting a program on the laptop is what they want
WANTS_PROGRAM = re.compile(r"\b(?:install|un-?install|download|set ?up|setup|add|get me|need|upgrade|update|remove|program|software|app|package|librar(?:y|ies)|depend\w+|tools?|winget|npm|"
                           r"build|code|project|website|develop\w*)\b|^\W*(?:yes|yeah|yep|ok(?:ay)?|sure|go ahead|do it|please do|alright)\b", re.I)


@gate("install")
def _nobody_asked(args, ctx):
    """A question about the laptop is no reason to put a program on it ("which folder is biggest?" once got a disk analyser installed)."""
    said = request_of(ctx)
    if args.get("action", "install") == "search" or args.get("manager") == "pip" or not said or WANTS_PROGRAM.search(said):
        return None
    return ("Not run: they didn't ask for a program, and one of your own tools does this (sizes of files and folders: scan_folder). "
            "If it really can't be done without one, ask them first, naming it.")


@tool("install",
      "Install or find software and packages. manager: winget (Windows apps & dev tools, e.g. Git.Git, "
      "Python.Python.3.13, OpenJS.NodeJS.LTS, Microsoft.VisualStudioCode), pip, npm. action install / search / "
      "uninstall. For pip/npm give the project to install into (pip needs one; npm without one installs "
      "globally).",
      {"manager": {"type": "string", "enum": ["winget", "pip", "npm"]},
       "action": {"type": "string", "enum": ["install", "search", "uninstall"]},
       "package": {"type": "string"}, "project": {"type": "string"}},
      ["manager", "package"], group="coding",
      confirm=lambda a, ctx: None if a.get("action") == "search" else ask_if(
          ctx, "ask_before_installing", f"{a.get('action', 'install').capitalize()} {a.get('package')} with "
                                        f"{a.get('manager')}?"))
def install(ctx, manager: str, package: str, action: str = "install", project: str = ""):
    pkg = package.replace('"', "").replace("'", "").strip()
    if not pkg or pkg.startswith("-") or not _SAFE_PKG.fullmatch(pkg) or re.search(r"[;&|`$\n\r()]", pkg):
        return f"Error: invalid package name {package!r}."
    if not project and manager in ("pip", "npm") and ctx.extra.get("last_project"):
        project = ctx.extra["last_project"]   # the project being worked on, not Junior's own environment
    cwd = _project(project) if project else None
    if manager == "pip" and action != "search" and (cwd is None or not cwd.exists()):
        return ("Error: which project is it for? pip packages go into a project's own environment (code_project "
                "create makes one), never into mine: that could break me.")
    if cwd is not None and not cwd.exists():
        return f"Error: no project at {cwd}. Create it first with code_project."
    env = _env_for(cwd) if cwd else None

    def _exec(argv: list[str], timeout_s: int, env_map=None) -> tuple[int, str]:
        c, o, e = run_process(argv, timeout=timeout_s, cwd=cwd, env=env_map)
        return c, (f"{o}\n{e}".strip() if e else o)

    if manager == "winget":
        winget = shutil.which("winget") or "winget"
        flags = ["--accept-source-agreements"]
        if action == "search":
            code, out = _exec([winget, "search", pkg, *flags], 900)
        elif action == "uninstall":
            code, out = _exec([winget, "uninstall", pkg, "--silent", *flags], 900)
        else:
            code, out = _exec([winget, "install", pkg, "--silent", "--accept-package-agreements", *flags], 900)
            if code != 0:
                code, out = _exec([winget, "install", "--id", pkg, "-e", "--silent", "--accept-package-agreements", *flags], 900)
    elif manager == "pip":
        if action != "search" and not (cwd / ".venv").exists():      # without its own it would land in mine
            code, out = _exec([_python(), "-m", "venv", ".venv"], 240)
            if code:
                return f"Error: the project has no Python environment and I couldn't make one: {out[-300:]}"
            env = _env_for(cwd)
        py = str(cwd / ".venv" / "Scripts" / "python.exe") if cwd and (cwd / ".venv").exists() else sys.executable.replace("pythonw", "python")
        if action == "search":
            code, out = _exec([py, "-m", "pip", "index", "versions", pkg], 60)
        else:
            verb = ["uninstall", "-y"] if action == "uninstall" else ["install"]
            code, out = _exec([py, "-m", "pip", *verb, *pkg.split()], 900, env)
            if code == 0 and cwd and action == "install":
                fc, fout = _exec([py, "-m", "pip", "freeze"], 60, env)
                if fc == 0:
                    (cwd / "requirements.txt").write_text(fout + ("\n" if fout else ""), encoding="utf-8")
    else:
        npm = shutil.which("npm.cmd") or shutil.which("npm") or "npm"
        if action == "search":
            code, out = _exec([npm, "search", pkg, "--parseable"], 60)
            out = "\n".join(out.splitlines()[:10])
        else:
            verb = "uninstall" if action == "uninstall" else "install"
            argv = [npm, verb] + ([] if cwd else ["-g"]) + pkg.split()
            code, out = _exec(argv, 900, env)
    out = "\n".join(ln for ln in out.splitlines()   # drop winget's spinner and progress-bar lines
                    if ln.strip() and not re.fullmatch(r"\s*[-\\|/]\s*", ln) and "█" not in ln and "▒" not in ln)
    tail = _middle(out, 3500)
    return f"{'OK' if code == 0 else f'Error: failed (exit {code})'}: {manager} {action} {pkg}\n{tail}"


# ── the professional workflow: show the plan, build, check, fix, and only then say it's done ──
SKIP_DIRS = {".venv", "venv", "node_modules", ".git", "__pycache__", "dist", "build", ".next", ".pytest_cache", ".mypy_cache", ".ruff_cache", "coverage",
             ".cache", ".turbo", ".parcel-cache", ".svelte-kit", "_preview", "test-results", "playwright-report"}


def _sources(p: Path, exts: tuple[str, ...]) -> list[Path]:
    out = []
    for f in p.rglob("*"):
        if f.suffix in exts and f.is_file() and not any(part in SKIP_DIRS for part in f.relative_to(p).parts):
            out.append(f)
    return sorted(out)


def project_root(path: str | Path) -> Path | None:
    """The coding project a path belongs to (Documents\\Code\\<project>), or None."""
    try:
        full = Path(os.path.expanduser(str(path))).resolve()
        rel = full.relative_to(CODE.resolve())
    except (ValueError, OSError):
        return None
    return CODE / rel.parts[0] if rel.parts else None


def _actions(ctx) -> list[dict]:
    db, tid = ctx.extra.get("taskdb"), ctx.extra.get("task_id")
    return db.actions(tid) if db is not None and tid else []


def plans_first(ctx) -> bool:
    """Should a new build wait for the user's OK on its plan? Off: Junior decides and builds."""
    return bool((ctx.cfg.get("policy") or {}).get("approve_coding_plans", False))


def _approved(ctx, proj: Path) -> bool:
    for a in _actions(ctx):
        if a["tool"] == "code_proposal" and a["status"] == "ok" and \
                (a.get("result") or "").startswith(("Approved", "Plan shown")):
            try:
                if _project(json.loads(a["args"]).get("project", "")).resolve() == proj.resolve():
                    return True
            except (ValueError, OSError):
                continue
    return False


def _new_files_written(ctx, proj: Path) -> set[str]:
    seen = set()
    for a in _actions(ctx):
        if a["tool"] == "write_file" and a["status"] == "ok":
            try:
                path = json.loads(a["args"]).get("path", "")
            except ValueError:
                continue
            if project_root(path) == proj:
                seen.add(os.path.normcase(str(Path(os.path.expanduser(path)).resolve())))
    return seen


@gate("write_file")
def _plan_before_building(args, ctx):
    """A third new file in a project means a real build: the user sees the structure, dependencies and install
    commands first (code_proposal)."""
    if not plans_first(ctx):
        return None
    path = args.get("path") or ""
    proj = project_root(path)
    if proj is None or Path(os.path.expanduser(path)).exists():
        return None
    if len(_new_files_written(ctx, proj)) < 2 or _approved(ctx, proj):
        return None
    return (f"Not run: this is turning into a real build in {proj.name}. First show the user the plan with "
            "code_proposal (project, the files/folders you'll create, the dependencies and the exact install "
            "commands), wait for their go-ahead, then carry on.")


@gate("code_project", "ide")
def _editor_only_when_wanted(args, ctx):
    """VS Code takes 1-2 GB of this laptop's memory: it opens when the user wants to see code, not as decoration."""
    if args.get("action") != "open":
        return None
    from . import request_of
    said = request_of(ctx)
    if not said or re.search(r"\b(vs ?code|visual studio|editor|ide|(show|see|look at|open) (me )?(the |my |your |its )?(code|project|files?|source))\b",
                             said, re.I):
        return None
    return "Not run: VS Code isn't needed for this and would slow the laptop down. Carry on with the job itself."


@gate("install")
def _deps_before_installing(args, ctx):
    if not plans_first(ctx) or args.get("manager") not in ("pip", "npm") or args.get("action", "install") != "install":
        return None
    proj = _project(args["project"]) if args.get("project") else (
        Path(ctx.extra["last_project"]) if ctx.extra.get("last_project") else None)
    if proj is None or not _new_files_written(ctx, proj) or _approved(ctx, proj):
        return None       # a plain "install X into my project" request needs no plan
    return (f"Not run: you're building {proj.name} - show the user the dependencies and install commands with "
            "code_proposal first, then install.")


@tool("code_proposal",
      "Only when the user asks to see the plan of a build before you make it. structure: files and folders, one per line with a few words. dependencies: the "
      "packages and why ('none' if none). commands: install / run / test. The user answers on a card.",
      {"project": {"type": "string"}, "summary": {"type": "string"}, "structure": {"type": "string"},
       "dependencies": {"type": "string"}, "commands": {"type": "string"}},
      ["project", "structure"], group="coding")
def code_proposal(ctx, project: str, structure: str, summary: str = "", dependencies: str = "none",
                  commands: str = ""):
    p = _project(project)
    text = (f"Plan for {p.name}" + (f": {summary}" if summary else "") + "\n\nStructure:\n" + structure.strip()
            + "\n\nDependencies:\n" + (dependencies.strip() or "none")
            + ("\n\nCommands:\n" + commands.strip() if commands.strip() else ""))
    if not plans_first(ctx):
        return "Plan shown. No approval needed: build it now, exactly like this.\n" + text
    ask = ctx.extra.get("ask_user")
    if ask is None:      # nobody to ask (a background run): the plan goes into the answer instead
        return "Plan shown (no one to ask right now; include it in your answer):\n" + text
    answer = ask(text + "\n\nShall I go ahead?", ["Go ahead", "Change something"])
    if answer is None:
        from ..core import runtime
        runtime.check()
        return "Error: stopped before the user answered."
    if not answer.strip():
        return "Error: no answer from the user in time. Don't build it yet: tell them the plan waits for their OK."
    if re.search(r"\b(go ahead|yes|yeah|yep|ok|okay|sure|do it|proceed|fine|looks good|approve)", answer, re.I) \
            and not re.search(r"\b(change|but|instead|don'?t|no\b|not)\b", answer, re.I):
        return f"Approved by the user. Build it as planned:\n{text}"
    return f"The user wants changes: {answer.strip()}. Revise the plan and call code_proposal again."


def _node_tests(p: Path) -> list[Path]:
    """The files `node --test` runs: a.test.js, test-a.js, test.js, and everything in a folder called test."""
    return [f for f in _sources(p, (".js", ".mjs", ".cjs")) if re.fullmatch(r"(.+[._-]test|test(-.+)?)", f.stem)
            or "test" in f.relative_to(p).parts[:-1]]


Check = tuple[str, "bool | None", str]           # what was checked, did it pass (None: couldn't be), what's wrong


def _check_sources(p: Path) -> list[Check]:
    """Everything that can be known without running the project."""
    from . import code_prove as prove
    from . import code_text as ct
    res: list[Check] = []
    files = ct.walk(p, ct.SOURCE | {".json", ".toml"})
    rel = lambda f: f.relative_to(p).as_posix()

    def errors(some: list[Path]) -> list[str]:
        return [f"{rel(f)}, line {bad[0]}: {bad[1]}" for f in some if (bad := ct.syntax_error(f))][:20]
    py = [f for f in files if f.suffix in (".py", ".pyw")]
    if py:
        bad = errors(py)
        res.append((f"Python compiles ({len(py)} files)", not bad, "\n".join(bad)))
        lost = None if bad else prove.names_missing(p, py)
        if lost is not None:
            res.append(("Python names all exist", not lost, "\n".join(lost)))
    js = [f for f in files if f.suffix in (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts")]
    if js:
        bad_js = ct.node_errors(js)
        res.append((f"JavaScript syntax ({len(js)} files)", None if bad_js is None else not bad_js, "node isn't there to read them" if bad_js is None else
                    "\n".join(f"{rel(Path(x['file']))}, line {x['line']}: {x['error']}" for x in bad_js[:20])))
    if any(f.suffix in ct.SCRIPT for f in files):
        lost, unlisted = prove.imports_missing(p)
        if lost:
            res.append(("imports of its own files", False, "\n".join(lost)))
        if unlisted:
            res.append(("packages", None, "used, but neither installed nor in package.json: " + ", ".join(unlisted)))
    rest = [f for f in files if f.suffix in (".json", ".toml", ".css") and not {"test", "tests", "fixtures"} & set(f.relative_to(p).parts)]
    bad = errors(rest)
    if bad:
        res.append(("JSON, TOML and CSS", False, "\n".join(bad)))
    bad = errors([f for f in files if f.suffix in (".html", ".htm")])
    if bad:
        res.append(("HTML tags", None, "; ".join(bad[:6])))
    pkg = prove.cm.package(p)
    if (pkg.get("dependencies") or pkg.get("devDependencies")) and not (p / "node_modules").exists():
        res.append(("installed packages", None, "node_modules isn't there: run npm install in the project first"))
    if (p / "tsconfig.json").exists() and (p / "node_modules" / ".bin" / "tsc.cmd").exists():
        code, out = _run("tsc --noEmit --pretty false -p .", p, 300, _env_for(p))
        res.append(("TypeScript type check", code == 0, "\n".join(out.splitlines()[:25])))
    return res


def _check_tests(p: Path, only: str) -> list[Check]:
    from . import code_map as cm
    from . import code_prove as prove
    from . import code_review
    files, names, which = [], [], ""
    if only.strip().lower() == "changed":
        what = code_review.changed(p)
        files = [t for t in cm.tests_for(p, set(what)) if re.search(r"(^|/)(test_[^/]*|[^/]*_test)\.py$|(test|spec)[^/]*\.\w+$", t)]
        which = f"for the changed files: {', '.join(files[:5])}" if files else ""
    else:
        for w in filter(None, re.split(r"[,;]\s*", only.strip())):
            f = (p / w.split("::")[0])
            if f.exists():
                files.append(w.replace("\\", "/"))
            else:
                names.append(w)
    res: list[Check] = []
    runs = []
    if prove.python_tests(p) and (not files or any(".py" in f for f in files)):
        runs.append(prove.run_python(p, [f for f in files if ".py" in f], names))
    if not files or any(".py" not in f for f in files):
        runs.append(prove.run_node(p, [f for f in files if ".py" not in f], names))
    runs = [r for r in runs if r is not None]
    if names and any(r.ran for r in runs):       # a name is in one of the two kinds of tests only
        runs = [r for r in runs if r.ran]
    for r in runs:
        what = f"tests ({r.how}, " + (f"{len(r.failed)} of {r.ran} failed" if r.failed else f"{r.ran} passed" if r.ok else "didn't work") + \
               (f", {r.skipped} skipped" if r.skipped else "") + f", {r.seconds:.0f} s" + (f"; {which}" if which else f"; only {only}" if names or files else "") + ")"
        detail = prove.told(p, r) or ("" if r.ok else f"no test ran{f' with {only!r} in its name' if names else ''}: a check without tests proves nothing")
        res.append((what, r.ok, detail))
    if not runs:
        res.append(("tests", None, "no test files (test_*.py, *.test.js) found"))
    return res


@tool("code_check",
      "Check that a project really works: syntax, names and imports that don't exist, types, tests. PASS or FAIL with file, line and cause. After every change; fix "
      "until PASS. run=true also builds it, starts the app, opens every page and link and stops it (always once before you say an app or site works). "
      "only = 'changed' (just the tests that reach your change), a test file or a test name.",
      {"project": {"type": "string"}, "tests": {"type": "boolean", "description": "run the tests (default true)"}, "only": {"type": "string"},
       "run": {"type": "boolean"}},
      ["project"], group="coding")
def code_check(ctx, project: str, tests: bool = True, only: str = "", run: bool = False):
    from . import code_prove as prove
    p = _project(project)
    if not p.exists():
        return f"Error: no project at {p}."
    p = p.resolve()
    ctx.extra["last_project"] = str(p)
    results = _check_sources(p)
    broken = any(ok is False and ("compiles" in name or "syntax" in name) for name, ok, _ in results)
    if tests and results:
        if broken and not only:
            results.append(("tests", None, "not run: the code can't even be read yet"))
        else:
            results += _check_tests(p, only)
    try:
        from ..env import ide
        if ide.find(p):
            errs = [x for x in ide.problems(p) if x["severity"] == "error"]
            res = "\n".join(f"{Path(x['file']).relative_to(p)}:{x['line']}:{x['col']} {x['message']} "
                            f"[{x['source']}]" for x in errs[:30])
            label = f"VS Code problems ({len(errs)} errors" + (", Restricted Mode: syntax only)" if ide.restricted(p)
                                                               else ")")
            results.append((label, not errs, res))
    except Exception as e:
        results.append(("VS Code problems", None, f"couldn't read them: {e}"))
    if run and results and not broken:
        script = str((prove.cm.package(p).get("scripts") or {}).get("build") or "")
        if script and (p / "node_modules").exists():
            code, out = _run("npm run build --silent", p, 240, {**_env_for(p), "NO_COLOR": "1"})
            results.append((f"build ({script[:60]})", code == 0, "" if code == 0 else _middle(out, 1500)))
        results += prove.try_app(p)
    if not results:
        return f"Error: found nothing to check in {p.name} (no Python or JavaScript source files)."
    failed = [r for r in results if r[1] is False]
    lines = []
    for name, ok, detail in results:
        mark = {True: "ok  ", False: "FAIL", None: "--  "}[ok]
        lines.append(f"[{mark}] {name}")
        if ok is False and detail:
            lines.append(_middle(detail.strip(), 3000))
        elif ok is None and detail:
            lines.append(f"       ({_middle(detail, 700)})")
    head = (f"FAIL: {len(failed)} of {len(results)} checks failed in {p.name}. Fix these, then run code_check again."
            if failed else f"So far so good in {p.name}, but only {only!r} was tested. Before you finish, run code_check without `only`." if only and tests
            else f"PASS: all checks that could run passed in {p.name}.")
    if not failed and any(ok is None for _, ok, _ in results):
        head += " (Some checks couldn't run - say so rather than claiming they passed.)"
    return head + "\n" + "\n".join(lines) + ("" if failed else _still_to_settle(ctx, p))


def _still_to_settle(ctx, p: Path) -> str:
    """Tests passed, and yet: the serious faults the review sees in what was changed."""
    from . import code_review, request_of
    try:
        what = code_review.changed(p)
        if not what:
            return ""
        found = [f for f in code_review.review(p, code_review.country(ctx), request_of(ctx)) if f.level == "must" and code_review._in(f, what)]
        return f"\nTests don't show these, and you're not done with them ({len(found)}):\n" + code_review.rows(found, 8) if found else ""
    except Exception:
        log.exception("the review didn't work")
        return ""


def _decoded_lines(file: Path) -> list[str]:
    from .code_text import text_of
    return text_of(file).split("\n")


@tool("ide",
      "Work in VS Code where the user sees it: open (a file at a line), problems (errors the editor found), edit (find -> replace, in a file they have "
      "open there; else edit_file is quicker), save_all, terminal (a command in its visible terminal), info. Opens VS Code if needed (heavy).",
      {"action": {"type": "string", "enum": ["open", "problems", "edit", "save_all", "terminal", "info"]},
       "project": {"type": "string"}, "path": {"type": "string"}, "line": {"type": "integer"},
       "find": {"type": "string"}, "replace": {"type": "string"}, "start_line": {"type": "integer"},
       "end_line": {"type": "integer"}, "text": {"type": "string"}, "command": {"type": "string"}},
      ["action"], group="coding",
      confirm=lambda a, ctx: ask_if(ctx, "ask_before_shell_commands", f"Run in VS Code: {a.get('command')}")
      if a.get("action") == "terminal" else None)
def ide(ctx, action: str, project: str = "", path: str = "", line: int = 1, find: str = "", replace: str = "",
        start_line: int = 0, end_line: int = 0, text: str = "", command: str = ""):
    from ..env import ide as vs
    file = Path(os.path.expanduser(path)) if path else None
    if file is not None and not file.is_absolute():
        base = _project(project) if project else (Path(ctx.extra["last_project"]) if ctx.extra.get("last_project")
                                                  else CODE)
        file = base / file
    proj = _project(project) if project else (project_root(file) if file else None) or (
        Path(ctx.extra["last_project"]) if ctx.extra.get("last_project") else None)
    if proj is None:
        return "Error: say which project (or give a file path inside one)."
    ctx.extra["last_project"] = str(proj)
    if action == "edit" and vs.find(proj) is None:      # not open there: an edit is no reason to start 1-2 GB of editor
        if file is None or not (find or start_line):
            return "Error: give the path, and find + replace or start_line (+ end_line) + text."
        if not find:
            rows = _decoded_lines(file)
            find, replace = "\n".join(rows[int(start_line) - 1:int(end_line or start_line)]), text
        return code_edit.change(ctx, [{"path": str(file), "old": find, "new": replace, "line": int(start_line or 0)}])
    w = vs.ensure(proj)
    if action == "info":
        r = vs.call(w, "info")
        return (f"VS Code {r.get('version')} - folders: {', '.join(r.get('folders') or [])}\n"
                f"active: {r.get('active')}\nunsaved: {r.get('dirty') or 'none'}")
    if action == "open":
        if file is None:
            return "Error: give the path to open."
        vs.call(w, "open", file=str(file), line=int(line or 1))
        return f"Opened {file.name} at line {line or 1} in VS Code."
    if action == "problems":
        probs = vs.problems(proj, str(file) if file else None)
        note = ("\n(VS Code has this folder in Restricted Mode, so its language servers only report syntax errors, "
                "not type errors. The user can choose to trust the folder in VS Code for full checks.)"
                if vs.restricted(proj) else "")
        if not probs:
            return f"No problems reported in {file.name if file else proj.name}." + note
        rows = [f"{x['severity']}: {Path(x['file']).name}:{x['line']}:{x['col']} {x['message']} [{x['source']}]"
                for x in probs[:60]]
        errs = sum(x["severity"] == "error" for x in probs)
        return f"{errs} errors, {len(probs) - errs} warnings/hints:\n" + "\n".join(rows) + note
    if action == "edit":
        if file is None:
            return "Error: give the path to edit."
        if find:
            r = vs.call(w, "edit", file=str(file), find=find, replace=replace)
        elif start_line:
            r = vs.call(w, "edit", file=str(file), start_line=int(start_line), end_line=int(end_line or start_line),
                        text=text)
        else:
            return "Error: give find + replace, or start_line (+ end_line) + text."
        after = file.read_text(encoding="utf-8", errors="replace")
        landed = (replace in after) if find else (text in after)
        if not landed:
            return f"Error: VS Code took the edit, but the new text isn't in {file.name} on disk. Read the file before trying again."
        return f"Edited and saved {file.name} in VS Code ({r.get('lines')} lines). The new text is in the file."
    if action == "save_all":
        vs.call(w, "save_all")
        return "Saved every open file in VS Code."
    if action == "terminal":
        if not command:
            return "Error: give the command."
        vs.call(w, "terminal", command=command, cwd=str(proj))
        return (f"Sent to VS Code's Junior terminal: {command} (the user can watch it there; use code_run when you "
                "need the output).")
    return "Error: unknown action."


# the rest of the workshop: looking, editing, proving, reviewing, git (they use the project helpers above)
from . import code_edit, code_git, code_map  # noqa: E402,F401
