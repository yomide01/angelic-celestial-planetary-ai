"""Junior's coding workspace: projects in Documents\\Code, VS Code, terminals, and installing tools.

Every project gets its own folder, git repository and (for Python) its own virtual environment, so
projects never break each other. Junior writes files with write_file and runs/tests them with code_run.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from ..util import truncate
from . import ask_if, tool

CODE = Path(os.path.expanduser("~")) / "Documents" / "Code"
NO_WINDOW = 0x08000000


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
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], cwd=cwd,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           creationflags=NO_WINDOW, env=env)
        return r.returncode, (r.stdout + ("\n" + r.stderr if r.stderr.strip() else "")).strip()
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or "") if isinstance(e.stdout, str) else ""
        return 124, f"{out}\n[stopped after {timeout}s - for servers or long jobs use background=true]"


def _env_for(p: Path) -> dict:
    env = dict(os.environ)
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
      "Coding projects (in Documents\\Code). create: name + kind (python: own venv; node: npm init; web: "
      "html/css/js; empty) with git. open: open it in VS Code. terminal: open a PowerShell terminal there with "
      "its environment active. list: all projects. info: files and how it's set up.",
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
        return "Give the project a name."
    p = _project(name)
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
        return f"Project ready at {p} ({kind}). " + "; ".join(log)
    if not p.exists():
        return f"No project at {p}. Create it first."
    if action == "open":
        code_cmd = shutil.which("code") or shutil.which("code.cmd")
        if not code_cmd:
            return "VS Code isn't installed. Install it with install winget Microsoft.VisualStudioCode."
        subprocess.Popen([code_cmd, str(p)], creationflags=NO_WINDOW, shell=False)
        return f"Opened {p.name} in VS Code."
    if action == "terminal":
        act = f"& '{p / '.venv' / 'Scripts' / 'Activate.ps1'}'; " if (p / ".venv").exists() else ""
        subprocess.Popen(["powershell", "-NoExit", "-Command", f"Set-Location '{p}'; {act}"],
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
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
    return "Unknown action."


@tool("code_run",
      "Run a command inside a project folder with its environment active (python -> the project's venv, node -> "
      "its node_modules). Use it to run, test, lint, git, pip/npm install. background=true starts servers / long "
      "jobs in their own window and returns at once.",
      {"project": {"type": "string"}, "command": {"type": "string"},
       "timeout": {"type": "integer", "description": "seconds, default 180"}, "background": {"type": "boolean"}},
      ["project", "command"], group="coding",
      confirm=lambda a, ctx: ask_if(ctx, "ask_before_shell_commands", f"Run in {a.get('project')}: {a.get('command')}"))
def code_run(ctx, project: str, command: str, timeout: int = 180, background: bool = False):
    p = _project(project)
    if not p.exists():
        return f"No project at {p}."
    ctx.extra["last_project"] = str(p)
    if background:
        subprocess.Popen(["powershell", "-NoExit", "-Command", command], cwd=p, env=_env_for(p),
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
        return f"Started in its own window: {command}"
    code, out = _run(command, p, max(5, min(int(timeout), 1800)), _env_for(p))
    return f"exit code {code}\n{truncate(out, 7000) or '(no output)'}"


@tool("install",
      "Install or find software and packages. manager: winget (Windows apps & dev tools, e.g. Git.Git, "
      "Python.Python.3.13, OpenJS.NodeJS.LTS, Microsoft.VisualStudioCode), pip, npm. action install / search / "
      "uninstall. For pip/npm, give project to install into that project (else Junior's own environment for pip, "
      "global for npm).",
      {"manager": {"type": "string", "enum": ["winget", "pip", "npm"]},
       "action": {"type": "string", "enum": ["install", "search", "uninstall"]},
       "package": {"type": "string"}, "project": {"type": "string"}},
      ["manager", "package"], group="coding",
      confirm=lambda a, ctx: None if a.get("action") == "search" else ask_if(
          ctx, "ask_before_installing", f"{a.get('action', 'install').capitalize()} {a.get('package')} with "
                                        f"{a.get('manager')}?"))
def install(ctx, manager: str, package: str, action: str = "install", project: str = ""):
    pkg = package.replace('"', "").replace("'", "").strip()
    if not project and manager in ("pip", "npm") and ctx.extra.get("last_project"):
        project = ctx.extra["last_project"]   # the project being worked on, not Junior's own environment
    cwd = _project(project) if project else None
    env = _env_for(cwd) if cwd else None
    if manager == "winget":
        flags = "--accept-source-agreements"
        if action == "search":
            cmd = f'winget search "{pkg}" {flags}'
        elif action == "uninstall":
            cmd = f'winget uninstall "{pkg}" --silent {flags}'
        else:
            cmd = (f'winget install "{pkg}" --silent --accept-package-agreements {flags}; '
                   f'if ($LASTEXITCODE -ne 0) {{ winget install --id "{pkg}" -e --silent --accept-package-agreements {flags} }}')
        code, out = _run(cmd, cwd, 900)
    elif manager == "pip":
        py = str(cwd / ".venv" / "Scripts" / "python.exe") if cwd and (cwd / ".venv").exists() else sys.executable.replace("pythonw", "python")
        if action == "search":
            code, out = _run(f'& "{py}" -m pip index versions {pkg}', cwd, 60)
        else:
            verb = "uninstall -y" if action == "uninstall" else "install"
            code, out = _run(f'& "{py}" -m pip {verb} {pkg}', cwd, 900, env)
            if code == 0 and cwd and action == "install":
                _run(f'& "{py}" -m pip freeze > requirements.txt', cwd, 60, env)
    else:
        if action == "search":
            code, out = _run(f"npm search {pkg} --parseable | Select-Object -First 10", cwd, 60)
        else:
            verb = "uninstall" if action == "uninstall" else "install"
            code, out = _run(f"npm {verb} {'' if cwd else '-g '}{pkg}", cwd, 900, env)
    import re
    out = "\n".join(l for l in out.splitlines()   # drop winget's spinner and progress-bar lines
                    if l.strip() and not re.fullmatch(r"\s*[-\\|/]\s*", l) and "█" not in l and "▒" not in l)
    tail = truncate(out, 3500)
    return f"{'OK' if code == 0 else f'Failed (exit {code})'}: {manager} {action} {pkg}\n{tail}"
