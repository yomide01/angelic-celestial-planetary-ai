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
    rows = []
    for e in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
        if pattern and not fnmatch.fnmatch(e.name.lower(), pattern.lower()):
            continue
        try:
            st = e.stat()
            when = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
            rows.append(f"[folder] {e.name}  ({when})" if e.is_dir() else f"{e.name}  {_size(st.st_size)}  ({when})")
        except OSError:
            rows.append(e.name)
        if len(rows) >= 300:
            rows.append("...more items not shown")
            break
    return f"{p} ({len(rows)} items)\n" + "\n".join(rows)


def _docx_text(p: Path) -> str:
    with zipfile.ZipFile(p) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    xml = re.sub(r"</w:p>", "\n", xml)
    return re.sub(r"<[^>]+>", "", xml)


@tool("read_file", "Read a file's text (plain text, code, PDF, Word .docx). Use start to read further into long files.",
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
    elif suffix == ".docx":
        text = _docx_text(p)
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
    with open(p, "a" if append else "w", encoding="utf-8") as f:
        f.write(content)
    return f"Saved {p} ({len(content)} characters)."


@tool("move_path", "Move or rename a file or folder.",
      {"source": {"type": "string"}, "destination": {"type": "string"}},
      ["source", "destination"],
      confirm=lambda a, ctx: ask_if(ctx, "ask_before_file_changes",
                                    f"Move {resolve(a.get('source', ''))} -> {resolve(a.get('destination', ''))}?"))
def move_path(ctx, source: str, destination: str):
    src, dst = resolve(source), resolve(destination)
    if not src.exists():
        return f"Not found: {src}"
    shutil.move(str(src), str(dst))
    return f"Moved {src} -> {dst}"


@tool("delete_path", "Delete a file or folder by sending it to the Recycle Bin (recoverable).",
      {"path": {"type": "string"}}, ["path"],
      confirm=lambda a, ctx: ask_if(ctx, "ask_before_file_changes",
                                    f"Send {resolve(a.get('path', ''))} to the Recycle Bin?"))
def delete_path(ctx, path: str):
    from send2trash import send2trash
    p = resolve(path)
    if not p.exists():
        return f"Not found: {p}"
    send2trash(str(p))
    return f"Moved {p} to the Recycle Bin."
