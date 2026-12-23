"""Files and folders."""
from __future__ import annotations

import datetime
import fnmatch
import os
import re
import shutil
import time
import zipfile
from pathlib import Path

from ..util import truncate
from . import ask_if, tool

SKIP_DIRS = {"$recycle.bin", "system volume information", "windows", "appdata", "node_modules", ".git",
             "__pycache__", ".venv", "venv", "programdata", "$windows.~ws", "$winreagent"}


def resolve(path: str) -> Path:
    path = (path or "").strip().strip('"')
    home = Path.home()
    named = {"desktop": "Desktop", "documents": "Documents", "downloads": "Downloads", "pictures": "Pictures",
             "videos": "Videos", "music": "Music", "home": ""}
    if path.lower() in named:
        p = home / named[path.lower()]
        onedrive = home / "OneDrive" / named[path.lower()]
        return onedrive if not p.exists() and onedrive.exists() else p
    return Path(os.path.expandvars(os.path.expanduser(path or "~"))).resolve()


def _size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"


@tool("list_folder", "List what's inside a folder (names, sizes, dates). Accepts paths like ~, Desktop, "
      "Downloads, C:\\Users\\....",
      {"path": {"type": "string"}, "pattern": {"type": "string", "description": "Optional filter, e.g. *.pdf"}},
      ["path"])
def list_folder(ctx, path: str, pattern: str = ""):
    p = resolve(path)
    if not p.is_dir():
        return f"Not a folder: {p}"
    rows, pattern = [], (pattern or "").replace("\\", "/").strip().lower()
    deep = "**" in pattern or "/" in pattern              # "**/*.webp": look inside the folders too
    if deep:
        found = []
        for root, dirs, names in os.walk(p):
            dirs[:] = [d for d in dirs if d.lower() not in ("node_modules", ".git", ".venv", "__pycache__")]
            found += [Path(root) / n for n in names]
            if len(found) > 20000:
                break
        tail = pattern.replace("**/", "")
        items = [e for e in sorted(found, key=lambda x: str(x).lower())
                 if fnmatch.fnmatch(e.relative_to(p).as_posix().lower(), pattern.replace("**/", "*")) or
                 "/" not in tail and fnmatch.fnmatch(e.name.lower(), tail)]
    else:
        everything = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
        items = [e for e in everything if not pattern or fnmatch.fnmatch(e.name.lower(), pattern)]
    if pattern and not items:
        return f"Nothing in {p} matches {pattern!r}, but the folder isn't necessarily empty: list it without a pattern."
    for e in items:
        try:
            st = e.stat()
            when = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
            name = e.relative_to(p).as_posix() if deep else e.name
            rows.append(f"[folder] {name}  ({when})" if e.is_dir() else f"{name}  {_size(st.st_size)}  ({when})")
        except OSError:
            rows.append(e.name)
        if len(rows) >= 300:
            rows.append("...more items not shown")
            break
    return f"{p} ({len(rows)} items)\n" + "\n".join(rows)


@tool("read_file", "Read a file's text (plain text, code, PDF, Word, Excel, PowerPoint). Use start to read further into long files.",
      {"path": {"type": "string"}, "start": {"type": "integer", "description": "Character offset, default 0"},
       "max_chars": {"type": "integer", "description": "Default 10000"}},
      ["path"])
def read_file(ctx, path: str, start: int = 0, max_chars: int = 10000):
    p = resolve(path)
    if not p.is_file():
        return f"File not found: {p}"
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(str(p))
        text = "\n".join(f"--- page {i + 1} ---\n{page.extract_text() or ''}" for i, page in enumerate(reader.pages))
        if not re.sub(r"--- page \d+ ---|\s", "", text):
            return f"{p.name} is a scanned PDF ({len(reader.pages)} pages, pictures only): open it and look at the screen."
    elif suffix in (".docx", ".xlsx", ".xlsm", ".pptx"):
        from .documents import extract
        text = extract(p)
    else:
        with open(p, "rb") as f:
            head = f.read(4096)
        if b"\x00" in head:
            return f"{p.name} is a binary file ({_size(p.stat().st_size)}); I can't read it as text."
        text = p.read_text(encoding="utf-8", errors="replace")
    chunk = text[start:start + max_chars]
    more = len(text) - (start + len(chunk))
    note = f"\n...[{more} more characters; call again with start={start + len(chunk)}]" if more > 0 else ""
    return f"{p} ({len(text)} characters)\n{chunk}{note}"


@tool("find_files", "Search for files or folders by name (wildcards ok, e.g. *invoice*.pdf). Searches under root "
      "(default: your user folder).",
      {"name": {"type": "string"}, "root": {"type": "string"}, "max_results": {"type": "integer"}},
      ["name"])
def find_files(ctx, name: str, root: str = "~", max_results: int = 40):
    import difflib
    base = resolve(root)
    wild = any(c in name for c in "*?[")
    pattern = name.lower() if wild else f"*{name.lower()}*"
    q = _norm(name)

    def hit(n: str) -> bool:
        if fnmatch.fnmatch(n.lower(), pattern):
            return True
        if wild or not q:
            return False
        k = _norm(n)
        # forgiving: ignores spaces/case/punctuation ("saas 2.0" = "SaaS_2.0"), and a spoken request that
        # swallowed extra words ("open saas 2.0" still finds "SaaS 2.0")
        return q in k or (len(k) >= 4 and k in q and len(k) >= 0.4 * len(q))

    found, seen_dirs, deadline = [], [], time.time() + 25
    home = Path.home()
    first = [home / d for d in ("Desktop", "Documents", "Downloads", "OneDrive", "Pictures", "Videos", "Music")]
    roots = [p for p in first if p.exists() and str(p).lower().startswith(str(base).lower())] + [base]
    done: set[str] = set()
    for r in roots:
        for dirpath, dirnames, filenames in os.walk(r):
            if dirpath.lower() in done:
                dirnames[:] = []
                continue
            done.add(dirpath.lower())
            dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")]
            seen_dirs.extend((d, dirpath) for d in dirnames[:200])
            for n in dirnames + filenames:
                if hit(n):
                    p = os.path.join(dirpath, n)
                    if p not in found:
                        found.append(p)
                    if len(found) >= max_results:
                        return "\n".join(found) + "\n(stopped at max_results)"
            if time.time() > deadline:
                return "\n".join(found) + "\n(search stopped after 25 seconds; try a narrower root)"
    if found:
        return "\n".join(found)
    names = {}
    for d, parent in seen_dirs[:60000]:
        names.setdefault(_norm(d), os.path.join(parent, d))
    close = difflib.get_close_matches(q, list(names), n=6, cutoff=0.6) if q else []
    if close:
        return (f"No exact match for {name!r}. Closest folders (the name may have been misheard):\n"
                + "\n".join(names[c] for c in close))
    return f"No matches for {name!r} under {base}."


def _norm(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


@tool("write_file", "Create or overwrite a text file (or append to it).",
      {"path": {"type": "string"}, "content": {"type": "string"}, "append": {"type": "boolean"}},
      ["path", "content"],
      confirm=lambda a, ctx: ask_if(ctx, "ask_before_file_changes",
                                    f"{'Append to' if a.get('append') else 'Write'} file {resolve(a.get('path', ''))} "
                                    f"({len(a.get('content', ''))} characters)?\n{truncate(a.get('content', ''), 400)}"))
def write_file(ctx, path: str, content: str, append: bool = False):
    p = resolve(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a" if append else "w", encoding="utf-8", newline="") as f:
        f.write(content)
    return f"Saved {p} ({len(content)} characters)."


@tool("move_path", "Move or rename a file or folder.",
      {"source": {"type": "string"}, "destination": {"type": "string"}},
      ["source", "destination"],
      group="files", confirm=lambda a, ctx: ask_if(ctx, "ask_before_file_changes",
                                                   f"Move {resolve(a.get('source', ''))} -> {resolve(a.get('destination', ''))}?"))
def move_path(ctx, source: str, destination: str):
    src, dst = resolve(source), resolve(destination)
    if not src.exists():
        return f"Not found: {src}"
    if dst.is_dir():
        dst = dst / src.name             # "move it to Documents" = into that folder
    if dst.exists() and not (src.parent == dst.parent and src.name.lower() == dst.name.lower()):
        return f"Not run: {dst} already exists. Nothing was moved; ask whether to replace it or use another name."
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    return f"Moved {src} -> {dst}"


@tool("copy_path", "Copy a file or folder. An existing file is never replaced: the copy gets a number.",
      {"source": {"type": "string"}, "destination": {"type": "string", "description": "a folder, or the new path"}},
      ["source", "destination"], group="files")
def copy_path(ctx, source: str, destination: str):
    from .documents import free_name
    src, dst = resolve(source), resolve(destination)
    if not src.exists():
        return f"Not found: {src}"
    if dst.is_dir():
        dst = dst / src.name
    dst = free_name(dst)
    if src.is_dir() and (dst == src or src in dst.parents):
        return "Error: a folder can't be copied into itself."
    dst.parent.mkdir(parents=True, exist_ok=True)
    (shutil.copytree if src.is_dir() else shutil.copy2)(str(src), str(dst))
    return f"Copied {src} -> {dst}"


@tool("zip_files", "zip: pack files/folders into a .zip. unzip: unpack an archive (.zip, .tar, .gz) into a new folder.",
      {"action": {"type": "string", "enum": ["zip", "unzip"]},
       "source": {"type": "string", "description": "file or folder (for zip, several separated by |)"},
       "destination": {"type": "string", "description": "optional .zip path / folder"}},
      ["action", "source"], group="files")
def zip_files(ctx, action: str, source: str, destination: str = ""):
    from ..core import runtime
    from .documents import free_name
    items = [resolve(s) for s in source.split("|") if s.strip()]
    missing = [str(p) for p in items if not p.exists()]
    if missing or not items:
        return f"Not found: {', '.join(missing) or source}"
    first = items[0]
    if action == "unzip":
        name = re.sub(r"\.(tar\.\w+|\w+)$", "", first.name)
        dst = free_name(resolve(destination) if destination else first.with_name(name))
        try:
            shutil.unpack_archive(str(first), str(dst), **({"filter": "data"} if zipfile.is_zipfile(first) is False else {}))
        except (shutil.ReadError, ValueError) as e:
            return f"Error: can't unpack {first.name}: {e}"
        return f"Unpacked {first.name} into {dst} ({sum(1 for x in dst.rglob('*') if x.is_file())} files)."
    dst = resolve(destination) if destination else first.with_name(first.stem + ".zip")
    dst = free_name(dst if dst.suffix.lower() == ".zip" else dst.with_name(dst.name + ".zip"))
    dst.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for p in items:
            for f in ([p] if p.is_file() else [x for x in p.rglob("*") if x.is_file()]):
                runtime.check()
                if f != dst:
                    z.write(f, f.relative_to(p.parent))
                    count += 1
    return f"Zipped {count} file(s) into {dst} ({_size(dst.stat().st_size)})."


@tool("scan_folder", "Look through a folder and everything in it (nothing is changed). biggest: the largest files. "
      "duplicates: identical files (same content). types: space used per kind of file. old: files not changed for a year.",
      {"path": {"type": "string"}, "what": {"type": "string", "enum": ["biggest", "duplicates", "types", "old"]}},
      ["path", "what"], group="files")
def scan_folder(ctx, path: str, what: str):
    import hashlib

    from ..core import runtime
    root = resolve(path)
    if not root.is_dir():
        return f"Not a folder: {root}"
    files, end, cut = [], time.time() + 60, ""
    for folder, dirs, names in os.walk(root):
        runtime.check()
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS]
        for n in names:
            try:
                st = os.stat(os.path.join(folder, n))
                files.append((st.st_size, st.st_mtime, os.path.join(folder, n)))
            except OSError:
                pass
        if time.time() > end:
            cut = " (stopped after a minute: only part of it was scanned)"
            break
    head = f"{root}: {len(files)} files, {_size(sum(f[0] for f in files))}{cut}\n"
    if what == "biggest":
        return head + "\n".join(f"{_size(s)}  {p}" for s, _, p in sorted(files, reverse=True)[:30])
    if what == "old":
        old = sorted((f for f in files if time.time() - f[1] > 365 * 86400), reverse=True)
        return (head + f"{len(old)} files unchanged for a year, {_size(sum(f[0] for f in old))}:\n" +
                "\n".join(f"{_size(s)}  {datetime.date.fromtimestamp(m)}  {p}" for s, m, p in old[:40]))
    if what == "types":
        kinds: dict[str, list] = {}
        for s, _, p in files:
            k = kinds.setdefault(os.path.splitext(p)[1].lower() or "(none)", [0, 0])
            k[0] += s
            k[1] += 1
        return head + "\n".join(f"{k}: {n} files, {_size(s)}"
                                for k, (s, n) in sorted(kinds.items(), key=lambda x: -x[1][0])[:30])

    def digest(p: str, whole: bool) -> str:
        h = hashlib.blake2b()
        with open(p, "rb") as f:
            while block := f.read(1 << 20 if whole else 1 << 16):
                runtime.check()
                h.update(block)
                if not whole:
                    break
        return h.hexdigest()
    groups: dict = {}
    for s, _, p in files:
        if s > 0:
            groups.setdefault(s, []).append(p)
    for whole in (False, True):       # same size, then same beginning, then the same content all through
        finer: dict = {}
        for key, ps in groups.items():
            if len(ps) > 1:
                for p in ps:
                    try:
                        finer.setdefault((key if isinstance(key, int) else key[0], digest(p, whole)), []).append(p)
                    except OSError:
                        pass
        groups = finer
    dup = sorted(((k[0], ps) for k, ps in groups.items() if len(ps) > 1), key=lambda x: -x[0] * (len(x[1]) - 1))
    waste = sum(s * (len(ps) - 1) for s, ps in dup)
    return head + (f"{len(dup)} sets of identical files; the extra copies use {_size(waste)}:\n" + "\n".join(
        f"[{_size(s)} each]\n  " + "\n  ".join(ps[:8]) for s, ps in dup[:25]) if dup else "No duplicate files.")


@tool("delete_path", "Delete a file or folder by sending it to the Recycle Bin (recoverable).",
      {"path": {"type": "string"}}, ["path"], group="files",
      confirm=lambda a, ctx: ask_if(ctx, "ask_before_file_changes",
                                    f"Send {resolve(a.get('path', ''))} to the Recycle Bin?"))
def delete_path(ctx, path: str):
    from send2trash import send2trash
    p = resolve(path)
    if not p.exists():
        return f"Not found: {p}"
    send2trash(str(p))
    return f"Moved {p} to the Recycle Bin."
