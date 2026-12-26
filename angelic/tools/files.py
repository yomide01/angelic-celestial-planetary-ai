"""Files and folders."""
from __future__ import annotations

import datetime
import fnmatch
import os
import re
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

from ..util import truncate
from . import ask_if, tool

SKIP_DIRS = {"$recycle.bin", "system volume information", "windows", "appdata", "node_modules", ".git",
             "__pycache__", ".venv", "venv", "programdata", "$windows.~ws", "$winreagent"}


NAMED = {"desktop": "Desktop", "documents": "Documents", "downloads": "Downloads", "pictures": "Pictures",
         "videos": "Videos", "music": "Music", "home": ""}


def place(path: str) -> Path:
    """The full path, exactly as named: a link stays the link (not what it points to), capitals stay as typed.
    "Desktop\\Trip" is on the user's Desktop, and a new relative name goes to the user's folder, never into Angelic's own."""
    path = (path or "").strip().strip('"')
    home = Path.home()
    first, *rest = re.split(r"[\\/]+", path, maxsplit=1)
    if first.lower() in NAMED:
        p = home / NAMED[first.lower()]
        onedrive = home / "OneDrive" / NAMED[first.lower()]
        p = onedrive if not p.exists() and onedrive.exists() else p
        return Path(os.path.abspath(p / rest[0])) if rest and rest[0] else p
    p = Path(os.path.expandvars(os.path.expanduser(path or "~")))
    if not p.drive and not p.root and not Path(p.parts[0] if p.parts else ".").exists():
        p = home / p
    return Path(os.path.abspath(p))


def resolve(path: str) -> Path:
    p = place(path)
    return p if (path or "").strip().strip('"').lower() in NAMED else p.resolve()


def meant(p: Path) -> Path:
    """"My Report.doc" when the folder has only "My Report.docx.pdf": that one (nothing else fits), so a name said without its ending is no error."""
    if p.exists() or not p.parent.is_dir():
        return p
    from ..reader import bones
    want = bones(p.name)
    try:
        same = [e for e in p.parent.iterdir() if want and bones(e.name) == want]
    except OSError:
        return p
    return same[0] if len(same) == 1 else p


def _bad_name(p: Path) -> str:
    """Why Windows can't have a file or folder with this name ('' = it can). "a: b.txt" would silently make an empty "a"."""
    for part in p.parts[1:]:
        if re.search(r'[<>:"|?*\x00-\x1f]', part):
            return f"Error: Windows doesn't allow < > : \" | ? * in names, so {part!r} can't be made. Pick another name."
        if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", part.strip(), re.I):
            return f"Error: {part!r} is a name Windows keeps for itself. Pick another name."
    return ""


def _decode(raw: bytes) -> str:
    """Text from bytes: UTF-8, UTF-16 (what PowerShell's > makes) or old Windows text."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16", errors="replace")
    else:
        text = raw.decode("utf-8-sig", errors="replace")
        if (bad := text.count("\ufffd")) and bad * 4 >= sum(c > "\x7f" for c in text):
            text = raw.decode("cp1252", errors="replace")
    return text.replace("\r\n", "\n")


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
        return f"Error: {'that is a file, not a folder' if p.exists() else 'there is no folder'}: {p}"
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
        items = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
        if pattern:
            plain = not re.search(r"[*?]", pattern)
            items = [e for e in items if fnmatch.fnmatch(e.name.lower(), pattern) or plain and pattern in e.name.lower()]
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
    return f"{p} ({len(items)} items{', the first 300 shown' if len(items) > 300 else ''})\n" + "\n".join(rows)


@tool("read_file", "Read a file's text (plain text, code, PDF, Word, Excel, PowerPoint). Use start to read further into long files.",
      {"path": {"type": "string"}, "start": {"type": "integer", "description": "Character offset, default 0"},
       "max_chars": {"type": "integer", "description": "Default 10000"}},
      ["path"])
def read_file(ctx, path: str, start: int = 0, max_chars: int = 10000):
    p = meant(resolve(path))
    from ..core.policy import secret_file
    if secret_file(p):
        return "Error: that file holds my own keys or sign-ins; I don't read it out."
    if not p.is_file():
        return f"Error: {'that is a folder, not a file (use list_folder)' if p.is_dir() else 'file not found'}: {p}"
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(str(p))
        text = "\n".join(f"--- page {i + 1} ---\n{page.extract_text() or ''}" for i, page in enumerate(reader.pages))
        if not re.sub(r"--- page \d+ ---|\s", "", text):
            from ..reader import _scan
            first = int(start) if 1 <= int(start) <= len(reader.pages) else 1
            last = min(len(reader.pages), first + 4)
            text = "\n".join(f"--- page {k} ---\n{v}" for k, v in _scan(p, first, last).items())
            if not text:
                return f"{p.name} is a scanned PDF ({len(reader.pages)} pages) and no words could be read on pages {first}-{last}."
            return (f"{p.name}: a scanned PDF of {len(reader.pages)} pages, read by text recognition (small mistakes are possible). Pages {first}-{last}:\n{truncate(text, max(2000, max_chars))}"
                    + (f"\n[For the next pages call again with start={last + 1} (here start is the page number)]" if last < len(reader.pages) else ""))
    elif suffix in (".docx", ".xlsx", ".xlsm", ".pptx"):
        from .documents import extract
        text = extract(p)
    else:
        with open(p, "rb") as f:
            head = f.read(4096)
        if b"\x00" in head and head[:2] not in (b"\xff\xfe", b"\xfe\xff"):
            return f"Error: {p.name} is a binary file ({_size(p.stat().st_size)}); I can't read it as text."
        if p.stat().st_size > 60e6:
            return (f"Error: {p.name} is too big to read whole ({_size(p.stat().st_size)}). Look at parts with run_powershell: "
                    "Get-Content -TotalCount / -Tail, or Select-String.")
        text = _decode(p.read_bytes())
    from ..core.redact import hide_values, key_file
    if key_file(p):
        text = "[A file with keys or passwords: I see which are set, never what they are. No other tool shows the values either, so don't try. If the user wants to see one, open this file ONCE on the screen for them (open_target, with_app notepad), leave it open, and say that it is there.]\n" + hide_values(text, p.name)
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
    if not base.is_dir():
        return f"Error: there is no folder {base} to search in."
    wild = any(c in name for c in "*?")
    pattern = re.sub(r"\[", "[[]", name.lower())       # brackets in names are just brackets
    pattern = pattern if wild else f"*{pattern}*"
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

    found, seen_dirs, seen_files, deadline = [], [], [], time.time() + 25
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
            if len(seen_files) < 20000:
                seen_files.extend((n, dirpath) for n in filenames[:200])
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
    for n, parent in seen_files:                       # "shoping list" is "Shopping list.txt": the ending wasn't said
        names.setdefault(_norm(n if "." in name else os.path.splitext(n)[0]), os.path.join(parent, n))
    close = difflib.get_close_matches(q, list(names), n=6, cutoff=0.6) if q else []
    if close:
        return (f"No exact match for {name!r}. Closest names (it may have been misheard):\n"
                + "\n".join(names[c] for c in close))
    return f"No matches for {name!r} under {base}."


def _norm(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


def _new_line(p: Path, enc: str) -> str:
    """What must stand between the end of this file and text added to it: "add yam" to a list without a line break at its end
    made "garriyam"."""
    size, unit = p.stat().st_size, 2 if enc.startswith("utf-16") else 1
    if size <= (2 if unit == 2 else 0):
        return ""
    with open(p, "rb") as f:
        f.seek(max(0, size - 4096 * unit))
        tail = f.read()
    text = tail.decode(enc, "ignore")
    if text.endswith(("\n", "\r")):
        return ""
    return "\r\n" if "\r\n" in text else "\n"


@tool("write_file", "Create or overwrite a text file (or append to it: added text starts on a new line).",
      {"path": {"type": "string"}, "content": {"type": "string"}, "append": {"type": "boolean"}},
      ["path", "content"],
      confirm=lambda a, ctx: ask_if(ctx, "ask_before_file_changes",
                                    f"{'Append to' if a.get('append') else 'Write'} file {resolve(a.get('path', ''))} "
                                    f"({len(a.get('content', ''))} characters)?\n{truncate(a.get('content', ''), 400)}"))
def write_file(ctx, path: str, content: str, append: bool = False):
    p = resolve(path)
    if why := _bad_name(p):
        return why
    if p.is_dir():
        return f"Error: {p} is a folder; give the file a name inside it."
    enc, before = "utf-8", 0
    if append and p.is_file():
        before = p.stat().st_size
        with open(p, "rb") as f:
            enc = {b"\xff\xfe": "utf-16-le", b"\xfe\xff": "utf-16-be"}.get(f.read(2), "utf-8")
        if content and not content.startswith(("\n", "\r")):
            content = _new_line(p, enc) + content
    try:                   # turned into bytes before the file is opened: a bad character mustn't empty the old file
        data = content.encode(enc)
    except UnicodeEncodeError:          # an emoji that came in two halves is joined again
        data = content.encode("utf-16", "surrogatepass").decode("utf-16", "replace").encode(enc)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "ab" if append else "wb") as f:
        f.write(data)
    if not p.is_file() or p.stat().st_size != before + len(data):
        return f"Error: {p} wasn't saved completely."
    return f"Saved {p} ({len(content)} characters{' added at the end' if append else ''})."


@tool("move_path", "Move or rename a file or folder.",
      {"source": {"type": "string"}, "destination": {"type": "string"}},
      ["source", "destination"],
      group="files", confirm=lambda a, ctx: ask_if(ctx, "ask_before_file_changes",
                                                   f"Move {place(a.get('source', ''))} -> {place(a.get('destination', ''))}?"))
def move_path(ctx, source: str, destination: str):
    src, dst = place(source), place(destination)
    if not os.path.lexists(src):
        return f"Error: not found: {src}"
    same = os.path.normcase(src) == os.path.normcase(dst)          # only the capitals change
    if same and dst.name in os.listdir(src.parent):
        return f"Error: nothing to do: {dst} already has that name and place."
    if not same and (dst.is_dir() or src.is_file() and destination.strip().strip('"').endswith(("/", "\\"))):
        dst = dst / src.name             # "move it to Documents" = into that folder
    if why := _bad_name(dst):
        return why
    if not same and src in dst.parents:
        return "Error: a folder can't be moved into itself."
    if not same and os.path.lexists(dst):
        return f"Not run: {dst} already exists. Nothing was moved; ask whether to replace it or use another name."
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    if not os.path.lexists(dst) or not same and os.path.lexists(src):
        return f"Error: {src} wasn't moved completely to {dst}."
    return f"Moved {src} -> {dst}"


@tool("copy_path", "Copy a file or folder. An existing file is never replaced: the copy gets a number.",
      {"source": {"type": "string"}, "destination": {"type": "string", "description": "a folder, or the new path"}},
      ["source", "destination"], group="files")
def copy_path(ctx, source: str, destination: str):
    from .documents import free_name
    src, dst = resolve(source), resolve(destination)
    if not src.exists():
        return f"Error: not found: {src}"
    if dst != src and (dst.is_dir() or src.is_file() and destination.strip().strip('"').endswith(("/", "\\"))):
        dst = dst / src.name
    if why := _bad_name(dst):
        return why
    dst = free_name(dst)
    if src.is_dir() and (dst == src or src in dst.parents):
        return "Error: a folder can't be copied into itself."
    dst.parent.mkdir(parents=True, exist_ok=True)
    (shutil.copytree if src.is_dir() else shutil.copy2)(str(src), str(dst))      # says so itself if any file fails
    if not dst.exists() or src.is_file() and dst.stat().st_size != src.stat().st_size:
        return f"Error: {src} wasn't copied completely to {dst}."
    return f"Copied {src} -> {dst}"


SEVEN = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "7-Zip"


def _seven(src: Path, dst: Path) -> str:
    """Unpack with 7-Zip what Python can't (.7z, .rar, .iso, locked ones). Returns what to tell the user, '' = done."""
    from ..util import run_process
    if not (SEVEN / "7z.exe").is_file():
        return f"Error: {src.name} needs 7-Zip, which isn't on this laptop."
    # -p- : never wait for a password; -aou: never write over a file
    code, out, err = run_process([str(SEVEN / "7z.exe"), "x", str(src), f"-o{dst}", "-p-", "-y", "-aou", "-bd", "-bso0"], timeout=1800)
    if code in (0, 1):
        return ""
    said = " ".join((err or out).split())
    if dst.is_dir():
        shutil.rmtree(dst, ignore_errors=True)
    if re.search(r"wrong password|encrypted", said, re.I):       # typed into 7-Zip itself: a password never goes to a model
        subprocess.Popen([str(SEVEN / "7zG.exe"), "x", str(src), f"-o{dst}"])
        return (f"Not unpacked yet: {src.name} has a password. 7-Zip's window is open on the screen: the user types it there, "
                f"and the files go into {dst}.")
    return f"Error: can't unpack {src.name}: {said[:300] or f'7-Zip stopped with code {code}'}"


@tool("zip_files", "zip: pack files/folders into a .zip. unzip: unpack an archive (.zip, .7z, .rar, .iso, .tar, .gz ...) into a "
      "new folder; one with a password opens a window where the user types it.",
      {"action": {"type": "string", "enum": ["zip", "unzip"]},
       "source": {"type": "string", "description": "file or folder (for zip, several separated by |)"},
       "destination": {"type": "string", "description": "optional .zip path / folder"}},
      ["action", "source"], group="files")
def zip_files(ctx, action: str, source: str, destination: str = ""):
    from ..core import runtime
    from .documents import free_name
    action = str(action or "").strip().lower()
    action = {"extract": "unzip", "unpack": "unzip", "decompress": "unzip", "compress": "zip", "pack": "zip"}.get(action, action)
    if action not in ("zip", "unzip"):               # ("extract" used to zip the archive once more)
        return f"Error: there's no action {action!r}: use zip or unzip."
    items = list(dict.fromkeys(resolve(s) for s in source.split("|") if s.strip()))
    missing = [str(p) for p in items if not p.exists()]
    if missing or not items:
        return f"Error: not found: {', '.join(missing) or source}"
    first = items[0]
    if action == "unzip":
        import gzip
        import tarfile
        if not first.is_file():
            return f"Error: {first} is a folder, not an archive."
        name = re.sub(r"\.(tar\.\w+|\w+)$", "", first.name)
        dst = resolve(destination) if destination else first.with_name(name)
        if destination and dst.is_dir() and any(dst.iterdir()):
            dst = dst / name                       # "unzip it to Documents" = into a new folder in there
        if not dst.is_dir() or any(dst.iterdir()):
            dst = free_name(dst)
        is_zip, new = zipfile.is_zipfile(first), not dst.exists()
        want = 0
        try:
            if is_zip:
                with zipfile.ZipFile(first) as z:
                    want = len({n.lower() for n in z.namelist() if not n.endswith("/")})
                    locked = any(x.flag_bits & 1 for x in z.infolist())
                if locked:
                    return _seven(first, dst if new else dst / name) or f"Unpacked {first.name} into {dst}."
                shutil.unpack_archive(str(first), str(dst), "zip")
            elif first.suffix.lower() == ".gz" and not tarfile.is_tarfile(first):      # one packed file, not an archive
                dst.mkdir(parents=True, exist_ok=True)
                with gzip.open(first, "rb") as f, open(dst / name, "wb") as g:
                    shutil.copyfileobj(f, g, 1 << 20)
            elif tarfile.is_tarfile(first):
                shutil.unpack_archive(str(first), str(dst), filter="data")
            elif said := _seven(first, dst if new else dst / name):
                return said
        except Exception as e:
            if new and dst.is_dir():
                shutil.rmtree(dst, ignore_errors=True)       # half an archive is no use
            why = "it needs a password" if "password" in str(e) else str(e)
            return f"Error: can't unpack {first.name}: {why}"
        got = sum(1 for x in dst.rglob("*") if x.is_file()) if dst.is_dir() else 0
        if got < want:
            return f"Error: only {got} of the {want} files in {first.name} were unpacked into {dst} (the others have unsafe names)."
        return f"Unpacked {first.name} into {dst} ({got} files)."
    own = first.name if first.is_dir() else first.stem
    dst = resolve(destination) if destination else first.with_name(own + ".zip")
    if dst.is_dir():
        dst = dst / (own + ".zip")
    dst = dst if dst.suffix.lower() == ".zip" else dst.with_name(dst.name + ".zip")
    if why := _bad_name(dst):
        return why
    dst = free_name(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    count, tops = 0, set()
    try:
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:
            for p in items:
                top, n = p.name, 2
                while top.lower() in tops:           # two files with the same name from different folders: both go in
                    top, n = f"{p.stem} ({n}){p.suffix}", n + 1
                tops.add(top.lower())
                for f in ([p] if p.is_file() else [p, *p.rglob("*")]):
                    runtime.check()
                    if f == dst or f.is_dir() and any(f.iterdir()):
                        continue                     # an empty folder goes in as itself
                    z.write(f, Path(top) / f.relative_to(p))
                    count += f.is_file()
    except BaseException:
        dst.unlink(missing_ok=True)                  # never leave half a zip behind
        raise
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
        return f"Error: there is no folder {root}."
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
                                    f"Send {place(a.get('path', ''))} to the Recycle Bin?"))
def delete_path(ctx, path: str):
    from send2trash import send2trash
    p = place(path)
    if not os.path.lexists(p):
        return f"Error: not found: {p}"
    home = Path.home()
    if p == home or p in home.parents or p.parent in (home, home / "OneDrive") and p.name.lower() in NAMED:
        return f"Not run: {p} is one of the laptop's main folders. Say which things inside it should go."
    if p.is_symlink() or p.is_junction():      # only the link goes; what it points to stays where it is
        os.unlink(p)
        return f"Error: {p} is still there." if os.path.lexists(p) else f"Removed the link {p}; what it points to is untouched."
    send2trash(str(p))
    if os.path.lexists(p):
        return f"Error: {p} is still there: Windows didn't move it to the Recycle Bin."
    return f"Moved {p} to the Recycle Bin."
