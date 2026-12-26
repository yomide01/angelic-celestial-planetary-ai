"""`code_git`: the history of a project, used the way a professional does. Small commits that say why, only when the user wants
them, never a key or a pile of generated files in them; branches; reading who changed what. Pushing always asks.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from ..core.redact import SHAPES
from . import code_text as ct
from . import coding, gate, request_of, tool

VAGUE = re.compile(r"^\W*(?:(?:update[ds]?|change[ds]?|fix(?:e[ds])?|wip|misc|stuff|edit(?:ed|s)?|commit|save[ds]?|work|minor|small|some|more|new|the|and|"
                   r"files?|code|things?|bugs?|changes)\W*)+$", re.I)
NEVER = re.compile(r"(^|/)(\.env(\.(?!example|sample|template)[\w.]+)?|id_rsa|id_ed25519|.*\.(pem|pfx|p12|key)|credentials\.json|node_modules/.*|\.venv/.*|__pycache__/.*)$")


def git(root: Path, *args: str, limit: int = 60, keep: bool = False) -> tuple[int, str]:
    """`keep`: only what git printed, without its complaints."""
    exe = shutil.which("git")
    if not exe:
        return 127, "git isn't installed"
    from ..util import run_process
    code, out, err = run_process([exe, "-c", "core.quotepath=false", "-c", "color.ui=false", "-c", "core.pager=cat", *args], timeout=limit, cwd=root,
                                 env={**coding._env_for(root), "GIT_TERMINAL_PROMPT": "0", "GIT_EDITOR": "true"})
    return code, out if keep else (out + ("\n" + err if err and code else "")).strip()


def own_repo(root: Path) -> bool:
    """Is the project its own repository? (Not a folder inside somebody else's: committing there would be a surprise.)"""
    code, top = git(root, "rev-parse", "--show-toplevel")
    try:
        return code == 0 and Path(top).resolve() == root.resolve()
    except OSError:
        return False


def has_commit(root: Path) -> bool:
    return git(root, "rev-parse", "--verify", "-q", "HEAD")[0] == 0


def status(root: Path) -> list[tuple[str, str]]:
    """[(kind, path)] of everything that isn't committed. Kinds: M changed, A new, D deleted, U in conflict."""
    out = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", keep=True)[1]
    parts, got, i = out.split("\0"), [], 0
    while i < len(parts):
        x = parts[i]
        i += 1
        x = " " + x if len(x) > 2 and x[1] == " " and x[0] in "MADU" and x[2] != " " else x       # (a stripped first row)
        if len(x) < 4:
            continue
        kind, path = x[:2], x[3:]
        if "R" in kind or "C" in kind:
            i += 1                           # the old name follows
        got.append(("U" if "U" in kind or kind in ("AA", "DD") else "A" if "?" in kind or "A" in kind else "D" if "D" in kind else "M", path))
    return got


def changed_lines(root: Path) -> dict[str, set[int] | None] | None:
    """What differs from the last commit: file -> its new lines (None: all of it is new). None: there's no history to compare with.
    A project whose only commit is the empty start Angelic made has everything as new."""
    if not own_repo(root) or not has_commit(root):
        return None
    out: dict[str, set[int] | None] = {}
    for kind, path in status(root):
        if kind == "A":
            out[path] = None
        elif kind in "MU":
            out[path] = set()
    text = git(root, "diff", "HEAD", "--unified=0", "--no-color", "--no-ext-diff")[1]
    now = ""
    for x in text.split("\n"):
        if x.startswith("+++ "):
            now = x[6:].strip().strip('"') if x.startswith("+++ b/") else ""
        elif x.startswith("@@") and now and out.get(now, set()) is not None:
            m = re.search(r"\+(\d+)(?:,(\d+))?", x)
            a, n = int(m.group(1)), int(m.group(2) or 1)
            out.setdefault(now, set()).update(range(a, a + max(n, 1)))
    return out


def _keys_in(root: Path, paths: list[str]) -> list[str]:
    bad = []
    for rel in paths:
        if NEVER.search(rel):
            bad.append(rel)
            continue
        p = root / rel
        if p.is_file() and p.stat().st_size < 1_000_000 and any(rx.search(ct.text_of(p)) for rx in SHAPES):
            bad.append(f"{rel} (a key is in it)")
    return bad


def _identity(root: Path) -> list[str]:
    """The user's own name in their history; Angelic's only when git knows none."""
    return [] if git(root, "config", "user.email")[1] else ["-c", "user.name=Angelic", "-c", "user.email=angelic@localhost"]


def commit(root: Path, message: str, files: list[str]) -> str:
    message = message.strip()
    first = message.split("\n")[0]
    if not first or VAGUE.match(first) or len(first) < 10:
        return ("Error: nothing committed. The message must say what this does and why, e.g. \"Cart: keep items after a refresh\". "
                "What changed:\n" + _overview(root))
    if len(first) > 90:
        return "Error: nothing committed. Keep the first line under 72 characters; details go below it after an empty line."
    here = status(root)
    if any(k == "U" for k, _ in here):
        return "Error: nothing committed: there is a merge conflict in " + ", ".join(p for k, p in here if k == "U")
    if not here:
        return "Nothing to commit: everything is already saved in git."
    want = [f.replace("\\", "/").strip("./") if not f.startswith(".") else f.replace("\\", "/") for f in files]
    pick = [p for _, p in here if not want or any(p == w or p.startswith(w.rstrip("/") + "/") for w in want)]
    missing = [w for w in want if not any(p == w or p.startswith(w.rstrip("/") + "/") for _, p in here)]
    if missing:
        return f"Error: nothing committed: {', '.join(missing)} has no changes. Changed: {', '.join(p for _, p in here[:20])}"
    bad = _keys_in(root, pick)
    if bad:
        return ("Error: nothing committed: " + "; ".join(bad[:6]) + " must not go into git. Put it in .gitignore, or name the other files in `files`.")
    if len(pick) > 60 and not want:
        return (f"Error: nothing committed: that's {len(pick)} files at once. Name the ones that belong together in `files`, or add generated folders to "
                f".gitignore. First ones: {', '.join(pick[:12])}")
    broken = [f"{p}, line {bad_[0]}: {bad_[1]}" for p in pick if (root / p).is_file() and Path(p).suffix in ct.SOURCE and (bad_ := ct.syntax_error(root / p))]
    if broken:
        return "Error: nothing committed: " + "; ".join(broken[:4]) + ". Fix that first."
    # exactly these files: what the user put on the list themselves stays on it, untouched
    code, out = git(root, "add", "-A", "--", *pick)
    if code == 0:
        code, out = git(root, *_identity(root), "commit", "-q", "-m", message, "--", *pick, limit=180)
    if code:
        return f"Error: git didn't commit: {out[-600:]}"
    left = status(root)
    return (f"Committed {git(root, 'log', '-1', '--format=%h %s')[1]} ({len(pick)} file{'s' if len(pick) != 1 else ''})."
            + (f" Still not committed: {', '.join(p for _, p in left[:8])}." if left else " Everything is saved."))


def _overview(root: Path) -> str:
    rows = {"M": "changed", "A": "new", "D": "deleted", "U": "IN CONFLICT"}
    here = status(root)
    stat = git(root, "diff", "HEAD", "--stat=100", "--no-color")[1].split("\n")[-1].strip() if has_commit(root) else ""
    return "\n".join(f"  {rows[k]:9} {p}" for k, p in here[:40]) + (f"\n  ... {len(here) - 40} more" if len(here) > 40 else "") + (f"\n  {stat}" if stat else "") or "  nothing"


@gate("code_git")
def _only_when_wanted(args, ctx):
    """Commits, branches and pushes are the user's history: they are made when the user asked for them."""
    if args.get("action") not in ("commit", "branch", "push"):
        return None
    said = request_of(ctx)
    if not said or re.search(r"\b(commit\w*|git(hub)?|branch\w*|push\w*|version control|check(ed)? in|repo(sitory)?|save (a |this )?(version|point)|history)\b", said, re.I):
        return None
    return "Not run: the user didn't ask for a commit. Their files are saved, and edit_file undo takes changes back. Go on with the job."


@tool("code_git",
      "Git in a project. status, diff, log (recent, or the history of `path`), show. Only when the user asks: commit (small; message = what and why, files = those "
      "that belong together), branch (make or switch to `name`), push (always asks the user).",
      {"project": {"type": "string"}, "action": {"type": "string", "enum": ["status", "diff", "log", "show", "commit", "branch", "push"]},
       "message": {"type": "string"}, "files": {"type": "array", "items": {"type": "string"}}, "path": {"type": "string"}, "name": {"type": "string"}},
      ["project", "action"], group="coding",
      confirm=lambda a, ctx: _push_question(a) if a.get("action") == "push" else None)
def code_git(ctx, project: str, action: str, message: str = "", files: list | None = None, path: str = "", name: str = ""):
    root = coding._project(project)
    if not root.is_dir():
        return f"Error: no project at {root}."
    root = root.resolve()
    ctx.extra["last_project"] = str(root)
    if not shutil.which("git"):
        return "Error: git isn't installed (install winget Git.Git)."
    if not own_repo(root):
        if action not in ("commit", "branch"):
            return f"{root.name} has no git history of its own."
        code, out = git(root, "init", "-q")
        if code:
            return f"Error: git init failed: {out[-300:]}"
    if path.startswith("-") or name.startswith("-"):
        return "Error: that isn't a file or branch name."
    where = ["--", path] if path else []
    if action == "status":
        return f"{root.name}, branch {git(root, 'branch', '--show-current')[1] or '(none)'}, not committed:\n{_overview(root)}"
    if action == "diff":
        new = [p for k, p in status(root) if k == "A" and (not path or p == path.replace("\\", "/"))]
        text = git(root, "diff", *(["HEAD"] if has_commit(root) else []), "--no-color", *where)[1]
        return coding._middle(text, 7000) + (f"\nNew files: {', '.join(new[:30])}" if new else "") or "Nothing changed since the last commit."
    if action == "log":
        return git(root, "log", "-15", "--date=format-local:%d %b %Y %H:%M", "--format=%h  %ad  %an  %s", *(["--follow"] if path else []), *where)[1] or "No commits yet."
    if action == "show":
        code, out = git(root, "show", "--no-color", "--stat", "-p", "--end-of-options", name or "HEAD", *where)
        return coding._middle(out, 7000) if code == 0 else f"Error: {out[-300:]}"
    if action == "commit":
        return commit(root, message, [str(f) for f in files or []])
    if action == "branch":
        if not name:
            return git(root, "branch", "-a", "--format=%(HEAD) %(refname:short)  %(contents:subject)")[1] or "No branches yet."
        if git(root, "check-ref-format", "--branch", name)[0]:
            return f"Error: git doesn't allow {name!r} as a branch name."
        there = git(root, "rev-parse", "--verify", "-q", f"refs/heads/{name}")[0] == 0
        code, out = git(root, "switch", *([] if there else ["-c"]), name)
        return f"Error: {out[-400:]}" if code else f"{'Switched to' if there else 'Made and switched to'} branch {name}. Uncommitted changes came along."
    if action == "push":
        code, out = git(root, "remote")
        if not out:
            return "Error: this project has no place to push to. The user makes the repository on GitHub first and gives the address."
        now = git(root, "branch", "--show-current")[1]
        code, out = git(root, "push", "-u", out.split()[0], now, limit=300)
        return f"Error: not pushed: {out[-500:]}" if code else f"Pushed {now}."
    return "Error: unknown action."


def _push_question(a: dict) -> str:
    root = coding._project(str(a.get("project") or ""))
    code, to = git(root, "remote", "get-url", (git(root, "remote")[1].split() or ["origin"])[0]) if root.is_dir() else (1, "")
    to = re.sub(r"//[^/@]+@", "//", to) if code == 0 else "its remote"
    n = git(root, "log", "--oneline", "@{upstream}..HEAD")[1] if root.is_dir() else ""
    return f"Push {root.name} to {to}? Others who can see it there will see these commits." + (f"\n{n[:400]}" if n and "fatal" not in n else "")
