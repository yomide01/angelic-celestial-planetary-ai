"""What the panel's Code view can do with a project: list, open, save and search its files, show what changed, find
problems and run commands.

Everything stays inside Documents\\Code\\<project>. The page names a project and a path; `inside()` works out where that
really is (following links) and refuses anything that ends up somewhere else.
"""
from __future__ import annotations

import base64
import codecs
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from ..core.redact import without_keys
from ..tools import coding

log = logging.getLogger("angelic.workbench")
NO_WINDOW = 0x08000000
SKIP = coding.SKIP_DIRS | {".mypy_cache", ".ruff_cache", ".idea", ".turbo", ".cache", "coverage"}
MAX_FILES, MAX_OPEN, MAX_SAVE = 4000, 3_000_000, 5_000_000
PICTURES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif", ".webp": "webp", ".ico": "x-icon", ".bmp": "bmp"}
_DEVICE = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d|conin\$|conout\$)(\..*)?$", re.I)


class Outside(ValueError):
    """The path isn't in the project."""


def root_of(project: str) -> Path:
    """The real folder of a project, by its name (never a path)."""
    name = str(project or "")
    if not name or name != name.strip(" .") or re.search(r'[\\/:*?"<>|\x00-\x1f]', name) or _DEVICE.match(name):
        raise Outside("That isn't one of your projects.")
    home = coding.CODE.resolve()
    real = (coding.CODE / name).resolve()
    if real.parent != home or not real.is_dir():          # a project that is a link to somewhere else isn't one
        raise Outside("That isn't one of your projects.")
    return real


def inside(project: str, rel: str, writing: bool = False) -> Path:
    """The real path of a file in a project. Refuses .., other drives, network paths, named streams and links that leave."""
    root = root_of(project)
    rel = str(rel or "").replace("\\", "/")
    parts = rel.split("/")
    if (not rel or len(rel) > 1000 or re.search(r'[:*?"<>|\x00-\x1f]', rel)
            or any(p in ("", ".", "..") or p != p.rstrip(" .") or _DEVICE.match(p) for p in parts)):
        raise Outside("That path isn't inside the project.")
    real = root.joinpath(*parts).resolve()
    if root not in real.parents:
        raise Outside("That path isn't inside the project.")
    if writing and ".git" in (p.lower() for p in real.relative_to(root).parts):
        raise Outside("Files inside .git are git's own; I don't change them here.")
    return real


def empty_folders(root: Path, limit: int = 500) -> list[str]:
    """Folders with nothing in them (a file list alone wouldn't show them)."""
    out = []
    for here, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP]
        if not dirs and not files and Path(here) != root:
            out.append(os.path.relpath(here, root).replace("\\", "/"))
            if len(out) >= limit:
                break
    return out


def walk(root: Path, limit: int = MAX_FILES) -> tuple[list[str], bool]:
    """The project's files (relative, with /), folders that hold only generated things left out."""
    out: list[str] = []
    for here, dirs, files in os.walk(root):
        dirs[:] = sorted((d for d in dirs if d not in SKIP), key=str.lower)
        base = os.path.relpath(here, root).replace("\\", "/")
        for f in sorted(files, key=str.lower):
            out.append(f if base == "." else f"{base}/{f}")
            if len(out) >= limit:
                return out, True
    return out, False


def _digest(raw: bytes) -> str:
    return hashlib.sha1(raw).hexdigest()


def _decode(raw: bytes) -> tuple[str, str]:
    for bom, enc in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF16_BE, "utf-16-be")):
        if raw.startswith(bom):
            return (raw if enc == "utf-8-sig" else raw[2:]).decode(enc), enc
    if b"\0" in raw[:8000]:
        raise UnicodeError("binary")
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("cp1252"), "cp1252"


def _encode(text: str, enc: str) -> bytes:
    if enc == "utf-16-le":
        return codecs.BOM_UTF16_LE + text.encode(enc)
    if enc == "utf-16-be":
        return codecs.BOM_UTF16_BE + text.encode(enc)
    return text.encode(enc if enc in ("utf-8", "utf-8-sig", "cp1252") else "utf-8")


def _shown(raw: bytes) -> str:
    """A file's text for a comparison (nothing for pictures and programs)."""
    try:
        return _decode(raw)[0].replace("\r\n", "\n")
    except UnicodeError:
        return "(not a text file)"


def answer(fn):
    """Bridge calls always come back as a dict: {"ok": True, ...} or {"ok": False, "error": why}."""
    def run(*a, **k):
        try:
            return {"ok": True, **(fn(*a, **k) or {})}
        except (Outside, UnicodeError) as e:
            return {"ok": False, "error": str(e)}
        except OSError as e:
            return {"ok": False, "error": e.strerror or str(e)}
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "That took too long."}
        except Exception as e:
            log.exception("%s failed", fn.__name__)
            return {"ok": False, "error": f"Something went wrong: {e}"}
    run.__name__ = fn.__name__
    return run


class Workbench:
    def __init__(self, ctx, emit, ask):
        self.ctx, self.emit, self.ask = ctx, emit, ask     # emit(**event) to the page; ask(question) -> bool (the yes/no card)
        self._before: dict[tuple[str, str], bytes | None] = {}      # what a file held before Angelic touched it (None: it wasn't there)
        self._seen: dict[tuple[str, str], tuple[int, int]] = {}     # (time, size) when it was last known to be unchanged
        self._whole: dict[str, set[str]] = {}                       # projects looked at in full, and files left out of that
        self._kept = 0
        self._runs: dict[str, subprocess.Popen] = {}
        self._cwd: dict[str, str] = {}
        self._checked: dict[str, tuple] = {}
        self._lock = threading.RLock()

    # ── projects and files ──
    @answer
    def state(self):
        now = coding.project_root(self.ctx.extra.get("last_project") or "")
        found = []
        if coding.CODE.is_dir():
            for p in coding.CODE.iterdir():
                try:
                    found.append((p.stat().st_mtime, root_of(p.name).name))
                except (OSError, Outside):
                    continue
        names = [n for _, n in sorted(found, reverse=True)][:100]
        return {"projects": names, "project": now.name if now and now.name in names else "",
                "coder": self.ctx.extra.get("coder") or ""}

    @answer
    def choose(self, project):
        self.ctx.extra["last_project"] = str(coding.CODE / root_of(project).name)

    @answer
    def tree(self, project):
        root = root_of(project)
        files, more = walk(root)
        return {"files": files, "empty": empty_folders(root), "more": more, "branch": self.branch(root)}

    @staticmethod
    def branch(root: Path) -> str:
        try:
            head = (root / ".git" / "HEAD").read_text(encoding="utf-8").strip()
        except OSError:
            return ""
        return head.split("refs/heads/", 1)[1] if "refs/heads/" in head else head[:7]

    @answer
    def read(self, project, rel):
        p = inside(project, rel)
        size = p.stat().st_size
        if p.suffix.lower() in PICTURES and size <= 4_000_000:
            data = base64.b64encode(p.read_bytes()).decode()
            return {"image": f"data:image/{PICTURES[p.suffix.lower()]};base64,{data}", "size": size}
        if size > MAX_OPEN:
            raise Outside(f"This file is {size / 1e6:.1f} MB, too big to edit here. Open it in VS Code instead.")
        raw = p.read_bytes()
        try:
            text, enc = _decode(raw)
        except UnicodeError:
            raise Outside("This isn't a text file, so there's nothing to edit.") from None
        crlf = text.count("\r\n") * 2 > text.count("\n")
        return {"text": text.replace("\r\n", "\n"), "id": _digest(raw), "encoding": enc, "eol": "crlf" if crlf else "lf", "size": size}

    @answer
    def save(self, project, rel, text, known="", encoding="utf-8", eol="lf", force=False):
        """`known` is the version the page opened: if the file is a different one by now, nothing is written."""
        p = inside(project, rel, writing=True)
        text = str(text)
        if len(text) > MAX_SAVE:
            raise Outside("That's too big to save here.")
        body = text.replace("\r\n", "\n")
        try:
            raw = _encode(body.replace("\n", "\r\n") if eol == "crlf" else body, str(encoding))
        except UnicodeEncodeError:
            encoding, raw = "utf-8", _encode(body.replace("\n", "\r\n") if eol == "crlf" else body, "utf-8")
        old = p.read_bytes() if p.is_file() else None
        if not force and (_digest(old) if old is not None else "") != str(known or ""):
            return {"ok": False, "conflict": True, "error": "This file changed on disk since you opened it."}
        self._write(p, raw)
        self._mine(root_of(project).name, p.relative_to(root_of(project)).as_posix(), old, raw, p)
        return {"id": _digest(raw), "encoding": encoding}

    @staticmethod
    def _write(p: Path, raw: bytes):
        """Whole or not at all (and a hard link to a file elsewhere is cut, not written through)."""
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex[:6]}.tmp")
        try:
            tmp.write_bytes(raw)
            os.replace(tmp, p)
        finally:
            tmp.unlink(missing_ok=True)

    @answer
    def new_file(self, project, rel):
        p = inside(project, rel, writing=True)
        if p.exists():
            raise Outside("There's already something with that name.")
        self._write(p, b"")
        self._mine(root_of(project).name, p.relative_to(root_of(project)).as_posix(), None, b"", p)

    @answer
    def new_folder(self, project, rel):
        p = inside(project, rel, writing=True)
        if p.exists():
            raise Outside("There's already something with that name.")
        p.mkdir(parents=True)

    @answer
    def rename(self, project, rel, to):
        """Give a file or folder another name or place inside the project. Never over something that is there."""
        root, p, q = root_of(project), inside(project, rel, writing=True), inside(project, to, writing=True)
        if not p.exists():
            raise Outside("It isn't there any more.")
        if q.exists() and not (p.parent == q.parent and p.name.lower() == q.name.lower()):       # (only big and small letters: allowed)
            raise Outside("There's already something with that name.")
        if p in q.parents:
            raise Outside("A folder can't go inside itself.")
        q.parent.mkdir(parents=True, exist_ok=True)
        os.rename(p, q)
        self._moved(root.name, rel, q.relative_to(root).as_posix())
        return {"path": q.relative_to(root).as_posix()}

    @answer
    def delete(self, project, rel):
        """To the Recycle Bin, never for good."""
        from send2trash import send2trash
        p = inside(project, rel, writing=True)
        if not p.exists():
            raise Outside("It isn't there any more.")
        try:
            send2trash(str(p))
        except OSError:
            raise Outside("Windows wouldn't move it to the Recycle Bin (it may be open in a program). Nothing was deleted.") from None
        if p.exists():
            raise Outside("Windows didn't move it to the Recycle Bin.")
        self._moved(root_of(project).name, rel, "")

    def _moved(self, project: str, old: str, new: str):
        """The user renamed or deleted this: that isn't Angelic's change."""
        old = old.replace("\\", "/")
        with self._lock:
            for key in [k for k in self._before if k[0] == project and (k[1] == old or k[1].startswith(old + "/"))]:
                was = self._before.pop(key)
                self._seen.pop(key, None)
                if new:
                    self._before[(project, new + key[1][len(old):])] = was
            if new and project in self._whole:
                root = root_of(project)
                known = {k[1] for k in self._before if k[0] == project}
                self._whole[project] |= {f for f in walk(root)[0] if (f == new or f.startswith(new + "/")) and f not in known}

    @answer
    def coder(self, who):
        """Who writes the code: "angelic" (his own edits), "opencode" (the big coder) or "" (he chooses by the size of the job)."""
        if who not in ("", "angelic", "opencode"):
            raise Outside("I don't know that coder.")
        from ..tools.code_agent import opencode_exe
        if who == "opencode" and not opencode_exe():
            raise Outside("OpenCode isn't installed on this laptop, so Angelic writes the code himself.")
        self.ctx.extra["coder"] = who

    @answer
    def search(self, project, query, case=False, word=False):
        root, query = root_of(project), str(query or "")[:200]
        if not query:
            return {"files": [], "count": 0}
        rx = re.compile((r"(?<!\w)%s(?!\w)" if word else "%s") % re.escape(query), 0 if case else re.I)
        found, count, end = [], 0, time.time() + 8
        for rel in walk(root)[0]:
            if count >= 500 or time.time() > end:
                return {"files": found, "count": count, "more": True}
            try:
                p = inside(project, rel)
                if p.stat().st_size > 1_000_000:
                    continue
                text = _decode(p.read_bytes())[0]
            except (OSError, UnicodeError, Outside):
                continue
            hits = []
            for i, line in enumerate(text.splitlines(), 1):
                m = rx.search(line)
                if m:
                    at = max(0, m.start() - 40)
                    hits.append({"line": i, "col": m.start() + 1, "len": m.end() - m.start(), "at": m.start() - at, "text": line[at:at + 200]})
                    if len(hits) >= 100 or count + len(hits) >= 500:
                        break
            if hits:
                found.append({"path": rel, "hits": hits})
                count += len(hits)
        return {"files": found, "count": count}

    # ── what changed: Angelic's work since it started, and git ──
    def before_tool(self, name: str, args: dict):
        """Angelic is about to change files: remember how they were."""
        try:
            if name == "edit_file" and (args.get("undo") or args.get("patch") or len(args.get("edits") or []) > 1):
                root = coding.project_root(coding._project(str(args.get("project") or self.ctx.extra.get("last_project") or "")))
                if root and root.is_dir():
                    self._keep_all(root)
            elif name in ("write_file", "edit_file", "move_path", "delete_path"):
                for raw in (args.get("path"), args.get("source"), args.get("destination")):
                    root = coding.project_root(raw) if raw else None
                    if root:
                        full = Path(os.path.expanduser(str(raw))).resolve()
                        self._keep(root, full.relative_to(root.resolve()).as_posix())
            elif name in ("code_agent", "install", "subagents"):
                root = coding.project_root(coding._project(str(args.get("project") or self.ctx.extra.get("last_project") or "")))
                if root and root.is_dir():
                    self._keep_all(root)
        except Exception as e:
            log.info("couldn't note the files before %s: %s", name, e)

    def _keep(self, root: Path, rel: str):
        key = (root.name, rel)
        with self._lock:
            if rel in (".", "") or key in self._before or root.name in self._whole:
                return
            p = root / rel
            try:
                if p.is_file():
                    if p.stat().st_size > 2_000_000 or self._kept > 40_000_000:
                        return
                    self._before[key] = p.read_bytes()
                    self._kept += len(self._before[key])
                elif not p.exists():
                    self._before[key] = None
            except OSError:
                pass

    def _keep_all(self, root: Path):
        with self._lock:
            if root.name in self._whole:
                return
            left, total, end = set(), 0, time.time() + 3
            for rel in walk(root)[0]:
                p, key = root / rel, (root.name, rel)
                if key in self._before:
                    continue
                try:
                    st = p.stat()
                    if st.st_size > 400_000 or total > 12_000_000 or time.time() > end:
                        left.add(rel)
                        continue
                    self._before[key] = p.read_bytes()
                    self._seen[key] = (st.st_mtime_ns, st.st_size)
                    total += st.st_size
                except OSError:
                    left.add(rel)
            self._kept += total
            self._whole[root.name] = left

    def _mine(self, project: str, rel: str, old: bytes | None, new: bytes, p: Path):
        """The user saved this file: if Angelic hadn't changed it, it still counts as untouched by Angelic."""
        with self._lock:
            key = (project, rel)
            if key in self._before and self._before[key] == old or key not in self._before and project in self._whole and old is None:
                self._before[key] = new
                st = p.stat()
                self._seen[key] = (st.st_mtime_ns, st.st_size)

    def _angelic(self, root: Path) -> list[dict]:
        out = []
        with self._lock:
            keys = [k for k in self._before if k[0] == root.name]
            known = {k[1] for k in keys}
            for key in keys:
                rel, was, p = key[1], self._before[key], root / key[1]
                try:
                    st = p.stat() if p.is_file() else None
                    if st and self._seen.get(key) == (st.st_mtime_ns, st.st_size):
                        continue
                    now = p.read_bytes() if st else None
                except OSError:
                    continue
                if now == was:
                    if st:
                        self._seen[key] = (st.st_mtime_ns, st.st_size)
                    continue
                out.append({"path": rel, "status": "A" if was is None else "D" if now is None else "M"})
            if root.name in self._whole:
                skip = known | self._whole[root.name]
                out += [{"path": rel, "status": "A"} for rel in walk(root)[0] if rel not in skip]
        return sorted(out, key=lambda x: x["path"].lower())

    @staticmethod
    def _git(root: Path, *args, timeout: float = 20) -> tuple[int, bytes]:
        exe = shutil.which("git")
        if not exe or not (root / ".git").exists():
            return 1, b""
        env = {**without_keys(), "GIT_OPTIONAL_LOCKS": "0", "GIT_CEILING_DIRECTORIES": str(root.parent), "GIT_TERMINAL_PROMPT": "0"}
        r = subprocess.run([exe, "-c", "core.fsmonitor=false", "-c", "core.quotepath=off", "-C", str(root), *args], capture_output=True,
                           stdin=subprocess.DEVNULL, env=env, creationflags=NO_WINDOW, timeout=timeout)
        return r.returncode, r.stdout if r.returncode == 0 else r.stdout + r.stderr

    @answer
    def changes(self, project):
        root = root_of(project)
        code, out = self._git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
        git = []
        if code == 0:
            for row in out.decode("utf-8", "replace").split("\0"):
                if len(row) > 3:
                    mark = "U" if row[:2] == "??" else "D" if "D" in row[:2] else "A" if "A" in row[:2] else "M"
                    git.append({"path": row[3:], "status": mark})
        return {"angelic": self._angelic(root), "git": git[:1000], "repo": code == 0, "branch": self.branch(root)}

    @answer
    def diff(self, project, rel, base="git"):
        root, p = root_of(project), inside(project, rel)
        rel = p.relative_to(root).as_posix()
        if p.is_file() and p.stat().st_size > MAX_OPEN:
            raise Outside("This file is too big to compare here.")
        new = _shown(p.read_bytes()) if p.is_file() else ""
        if base == "angelic":
            with self._lock:
                was = self._before.get((root.name, rel))
            old = _shown(was) if was is not None else ""
        else:
            code, out = self._git(root, "cat-file", "blob", f"HEAD:{rel}")
            old = _shown(out) if code == 0 else ""
        return {"old": old, "new": new, "gone": not p.is_file()}

    @answer
    def commit(self, project, message):
        root, message = root_of(project), str(message or "").strip()[:2000]
        if not message:
            raise Outside("Write a short message first.")
        code, out = self._git(root, "add", "-A", timeout=60)
        if code == 0:
            who = [] if self._git(root, "config", "user.email")[0] == 0 else ["-c", "user.name=Angelic", "-c", "user.email=angelic@localhost"]
            code, out = self._git(root, *who, "commit", "-m", message, timeout=60)
        if code:
            raise Outside(out.decode("utf-8", "replace").strip()[-400:] or "Git couldn't commit this.")
        return {"said": out.decode("utf-8", "replace").strip()[:300]}

    # ── problems ──
    @answer
    def problems(self, project, rel=""):
        """Real errors only: ruff for Python (syntax, undefined and unused names), node --check for JavaScript, broken JSON."""
        root, out, notes = root_of(project), [], []
        files = walk(root)[0]
        py = [f for f in files if f.endswith((".py", ".pyw"))]
        if py:
            out += self._python(root, py)
        js = [f for f in files if f.endswith((".js", ".mjs", ".cjs"))]
        js.sort(key=lambda f: (f != rel, -(root / f).stat().st_mtime if (root / f).exists() else 0))
        if js and shutil.which("node"):
            end = time.time() + 12
            for f in js[:25]:
                if time.time() > end:
                    break
                out += self._cached(root, f, self._node)
            if len(js) > 25:
                notes.append("Only the 25 newest JavaScript files are checked.")
        for f in [f for f in files if f.endswith(".json")][:60]:
            out += self._cached(root, f, self._json)
        out.sort(key=lambda x: (x["severity"] != "error", x["path"].lower(), x["line"]))
        return {"problems": out[:500], "note": " ".join(notes)}

    def _cached(self, root: Path, rel: str, check) -> list[dict]:
        p = root / rel
        try:
            st = p.stat()
            if st.st_size > 1_000_000 or not p.resolve().is_relative_to(root):
                return []
            key, stamp = str(p), (st.st_mtime_ns, st.st_size)
            if self._checked.get(key, (None,))[0] != stamp:
                self._checked[key] = (stamp, check(root, rel, p))
            return self._checked[key][1]
        except (OSError, subprocess.SubprocessError):
            return []

    @staticmethod
    def _python(root: Path, files: list[str]) -> list[dict]:
        ruff = Path(sys.executable).with_name("ruff.exe")
        if ruff.exists():
            r = subprocess.run([str(ruff), "check", "--isolated", "--no-cache", "--quiet", "--select", "E9,F", "--output-format", "json",
                                "--exclude", ",".join(sorted(SKIP)), "."], cwd=root, capture_output=True, creationflags=NO_WINDOW,
                               stdin=subprocess.DEVNULL, env=without_keys(), timeout=30)
            try:
                rows = json.loads(r.stdout or b"[]")
            except ValueError:
                rows = []
            out = []
            for x in rows:
                try:
                    rel = Path(x["filename"]).resolve().relative_to(root).as_posix()
                except ValueError:
                    continue
                code = x.get("code") or ""
                a, b = x["location"], x.get("end_location") or x["location"]
                out.append({"path": rel, "line": a["row"], "col": a["column"], "end": b["column"] if b["row"] == a["row"] else 0,
                            "severity": "warning" if code in ("F401", "F841", "F541", "F811") else "error", "message": x["message"][:300],
                            "source": f"Python {code}".strip()})
            return out
        out = []
        for f in files[:300]:
            try:
                compile((root / f).read_bytes(), f, "exec", dont_inherit=True)
            except SyntaxError as e:
                out.append({"path": f, "line": e.lineno or 1, "col": e.offset or 1, "end": 0, "severity": "error", "message": str(e.msg), "source": "Python"})
            except (OSError, ValueError):
                continue
        return out

    @staticmethod
    def _node(root: Path, rel: str, p: Path) -> list[dict]:
        body = p.read_bytes()
        module = rel.endswith(".mjs") or not rel.endswith(".cjs") and re.search(rb"^\s*(?:import\b[^(]|export\b)", body, re.M)
        r = subprocess.run([shutil.which("node"), "--check", *(["--input-type=module"] if module else []), "-"], input=body, capture_output=True,
                           creationflags=NO_WINDOW, env=without_keys(), timeout=15, cwd=root)
        if r.returncode == 0:
            return []
        said = r.stderr.decode("utf-8", "replace")
        at, what = re.search(r"^\S*:(\d+)\r?\n.*\r?\n( *)\^", said, re.M), re.search(r"^(\w*Error: .+)$", said, re.M)
        return [{"path": rel, "line": int(at.group(1)) if at else 1, "col": len(at.group(2)) + 1 if at else 1, "end": 0, "severity": "error",
                 "message": what.group(1).strip()[:300] if what else "This file doesn't parse.", "source": "JavaScript"}]

    @staticmethod
    def _json(root: Path, rel: str, p: Path) -> list[dict]:
        try:
            text = _decode(p.read_bytes())[0]
            if text.strip() and not (p.name.startswith("tsconfig") or ".vscode" in rel):     # those may hold comments
                json.loads(text)
        except json.JSONDecodeError as e:
            return [{"path": rel, "line": e.lineno, "col": e.colno, "end": 0, "severity": "error", "message": e.msg, "source": "JSON"}]
        except UnicodeError:
            pass
        return []

    # ── the terminal ──
    def _env(self, root: Path) -> dict:
        """The project's own environment, without Angelic's API keys: a project has no business with them."""
        env, names = without_keys(coding._env_for(root)), set()

        def look(x):
            if isinstance(x, dict):
                for k, v in x.items():
                    if isinstance(v, str) and str(k).endswith("_env"):
                        names.add(v)
                    look(v)
            elif isinstance(x, list):
                for v in x:
                    look(v)
        look(self.ctx.cfg)
        for k in list(env):
            if k in names or re.fullmatch(r"(GEMINI|GROQ|OPENROUTER|NVIDIA|SAMBANOVA)_API_KEY\w*", k):
                env.pop(k)
        env.update(NO_COLOR="1", FORCE_COLOR="0", TERM="dumb", PYTHONUNBUFFERED="1")
        return env

    @answer
    def run(self, project, command):
        """Run what the user typed, in the project. The same rules as Angelic's own commands: destructive ones ask first."""
        from ..core import policy
        from ..tools.shell import kills_angelic
        root, command = root_of(project), str(command or "").strip()[:4000]
        cwd = root / self._cwd.get(root.name, ".")
        if not cwd.is_dir():
            cwd = root
        if not command:
            return {}
        cd = re.fullmatch(r"(?:cd|chdir|set-location|sl)(?:\s+(.+?))?", command, re.I)
        if cd and ";" not in command:
            to = (cwd / (cd.group(1) or str(root)).strip("\"' ")).resolve()
            if to != root and root not in to.parents:
                raise Outside("The terminal stays inside this project.")
            if not to.is_dir():
                raise Outside(f"There's no folder {cd.group(1)} here.")
            self._cwd[root.name] = to.relative_to(root).as_posix()
            return {"cwd": self._cwd[root.name]}
        if kills_angelic(command):
            raise Outside("That would close me (Angelic), so I won't run it.")
        shell = policy.decide("run_powershell", {"command": command}, self.ctx.cfg)
        if shell.refuse:
            raise Outside(shell.refuse)
        d = policy.decide("code_run", {"project": root.name, "command": command}, self.ctx.cfg)
        if d.ask and d.tier != "unclear" and not self.ask(d.ask):        # (the user typed it themselves: only what destroys or publishes is asked again)
            self._audit(root, command, "the user said no", "denied", d.tier)
            return {"denied": True}
        with self._lock:
            if len(self._runs) >= 4:
                raise Outside("Four commands are running already. Stop one first.")
            rid = uuid.uuid4().hex[:8]
            p = subprocess.Popen([*coding.SHELL, "-NonInteractive", "-Command", coding.UTF8 + command + coding.EXIT + "exit $angelic"], cwd=cwd,
                                 env=self._env(root), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 creationflags=NO_WINDOW)
            self._runs[rid] = p
        threading.Thread(target=self._pump, args=(rid, p, root, command, d.tier), name="terminal", daemon=True).start()
        return {"id": rid}

    def _pump(self, rid: str, p: subprocess.Popen, root: Path, command: str, tier: str):
        """Send its output to the page a few times a second, never faster (a chatty command mustn't freeze the panel)."""
        from ..tools.code_agent import _tie
        job, began = _tie(p), time.time()                  # its servers end with it, or with Angelic
        dec = codecs.getincrementaldecoder("utf-8")("replace")
        buf: list[str] = []
        more, tail, lock = threading.Event(), [""], threading.Lock()

        def reader():
            for chunk in iter(lambda: p.stdout.read1(65536), b""):
                with lock:
                    buf.append(dec.decode(chunk))
                more.set()
            more.set()
        t = threading.Thread(target=reader, name="terminal-read", daemon=True)
        t.start()

        def flush():
            with lock:
                text = "".join(buf)
                buf.clear()
            if len(text) > 60_000:
                text = f"...[{len(text) - 60_000} characters skipped]...\n" + text[-60_000:]
            if text:
                tail[0] = (tail[0] + text)[-2000:]
                self.emit(type="term", id=rid, text=self._hide(text))
        while t.is_alive():
            more.wait(1.0)
            more.clear()
            flush()
            time.sleep(0.12)
            if p.poll() is not None:
                t.join(1.0)                # something it left behind may hold the output open: don't wait for that
                break
        code = p.wait()
        flush()
        with self._lock:
            stopped = self._runs.pop(rid, None) is None
        if job is not None:
            job.Close()
        self._audit(root, command, tail[0], "cancelled" if stopped else "error" if code else "ok", tier)
        self.emit(type="term_done", id=rid, code=code, stopped=stopped, seconds=round(time.time() - began, 1))

    @staticmethod
    def _hide(text: str) -> str:
        from ..core.redact import _known_secrets
        for value, name in _known_secrets().items():
            text = text.replace(value, f"[secret:{name}]")
        return text

    def _audit(self, root, command, out, status, tier):
        try:
            self.ctx.audit("terminal", {"project": root.name, "command": command}, out, status, tier)
        except Exception as e:
            log.info("not audited: %s", e)

    @answer
    def stop(self, rid):
        from ..util import kill_tree
        with self._lock:
            p = self._runs.pop(str(rid), None)
        if p is not None and p.poll() is None:
            kill_tree(p.pid)

    def close(self):
        for rid in list(self._runs):
            self.stop(rid)
