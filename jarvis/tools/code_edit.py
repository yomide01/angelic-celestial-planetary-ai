"""`edit_file`: change exactly what has to change in one or several files, all of it or nothing.

A model rarely quotes a file perfectly: the indentation is off, a line has moved on, line numbers were copied along. What it
wants is still clear, so an edit is read as a CHANGE (from `old` to `new`) and that change is carried over to what the file
really says there; the lines around it stay as they are in the file, never as the model remembered them. Unclear is
refused, with the real text shown.

After the change every file is checked for syntax. A file that was fine and would now be broken is put back. Every set of
changes can be undone (kept two weeks in data/code_undo).
"""
from __future__ import annotations

import difflib
import hashlib
import json
import math
import os
import re
import shutil
import threading
import time
from pathlib import Path

from . import ask_if, coding, gate, tool
from . import code_text as ct

BIG = 3_000_000
# "... the rest stays the same": a promise to a reader, a hole in a file
_MARK = r"(?:#|//|/\*+|<!--|--|\{/\*)\s*"
_PART = r"(?:code|file|functions?|methods?|content|styles?|imports?|routes?|logic|class|implementation|html|markup)"
ELIDED = re.compile(rf"^\s*(?:{_MARK}(?:\.\.\.|\u2026)|(?:\.\.\.|\u2026)\s+\(?(?:the )?(?:rest|remaining|existing|same|previous|unchanged)\b|"
                    rf"{_MARK}\(?(?:the |your )?(?:rest of (?:the|your|this) {_PART}|(?:existing|remaining|previous) {_PART})\b.{{0,30}}?"
                    r"(?:unchanged|same|here|remains?|stays?|as (?:is|before)|\.\.\.|\u2026|[\s)*/}>-]*$))", re.I)
_NUMBERS = re.compile(r"^\s*>?\s*(\d{1,6})(?:\t|\u2192| ?\| ?|: ?| |$)")
_lock = threading.RLock()


class Unclear(ValueError):
    """The edit can't be placed with certainty. The message says what is really there."""


# ── placing one change ──
def _unnumber(block: list[str]) -> list[str]:
    """Without line numbers copied from a listing: only when every line has one and they count up."""
    ms = [_NUMBERS.match(x) for x in block]
    if not all(ms) or len(block) < 2 and not re.match(r"\s*\d+(\t|\u2192| ?\|)", block[0]):
        return block
    nums = [int(m.group(1)) for m in ms]
    if nums != list(range(nums[0], nums[0] + len(nums))):
        return block
    return [x[m.end():] for x, m in zip(block, ms, strict=True)]


_SAME = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u00a0": " ", "\u2011": "-", "\u2026": "..."})


def _key(line: str) -> str:
    """What a line says, whatever its spacing and kind of quotes."""
    return re.sub(r"\s+", " ", line.translate(_SAME)).strip()


def _indent(line: str) -> str:
    return line[:len(line) - len(line.lstrip(" \t"))]


def _trim(block: list[str]) -> list[str]:
    a, b = 0, len(block)
    while a < b and not block[a].strip():
        a += 1
    while b > a and not block[b - 1].strip():
        b -= 1
    return block[a:b]


def _pairs(old: list[str], there: list[str]) -> dict[int, int]:
    """Which line of `old` is which line of the file's piece: the same text first, then lines that only drifted a little."""
    ka, kb = [_key(x) for x in old], [_key(x) for x in there]
    got: dict[int, int] = {}
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ka, kb, autojunk=False).get_opcodes():
        if tag == "equal":
            got.update(zip(range(i1, i2), range(j1, j2), strict=True))
        elif tag == "replace":
            j = j1
            for i in range(i1, i2):
                best = max(range(j, j2), key=lambda k: difflib.SequenceMatcher(None, ka[i], kb[k], autojunk=False).ratio(), default=None)
                if best is not None and difflib.SequenceMatcher(None, ka[i], kb[best], autojunk=False).ratio() >= 0.6:
                    got[i], j = best, best + 1
    return got


def _reindent(new: list[str], old: list[str], there: list[str], pairs: dict[int, int]) -> list[str]:
    """New lines get the file's own indentation: the shift is learnt from the lines both have."""
    shift: dict[str, str] = {}
    for i, j in sorted(pairs.items()):
        if old[i].strip():
            shift.setdefault(_indent(old[i]), _indent(there[j]))
    if all(a == b for a, b in shift.items()):
        return new
    known = sorted(shift, key=len, reverse=True)
    tabs = any("\t" in v for v in shift.values()) and not any("\t" in k for k in shift)
    steps = [len(_indent(x)) for x in old + new if _indent(x)]
    grow = (1 / (math.gcd(*steps) or 1)) if tabs else 1.0           # how much one more step to the right is in the file's own way
    if len(known) > 1 and len(known[0]) > len(known[-1]) and len(shift[known[0]]) > len(shift[known[-1]]):
        grow = (len(shift[known[0]]) - len(shift[known[-1]])) / (len(known[0]) - len(known[-1]))
    out = []
    for x in new:
        ind = _indent(x)
        if not x.strip():
            out.append("")
            continue
        base = next((k for k in known if ind.startswith(k)), None)
        if base is None:                       # less indented than anything quoted: take off what the file has less
            have, less = shift[known[-1]], round((len(known[-1]) - len(ind)) * grow)
            out.append(have[:max(0, len(have) - less)] + x[len(ind):])
        else:
            deeper = ind[len(base):]
            if tabs or grow != 1.0:
                deeper = ("\t" if tabs else " ") * round(len(deeper) * grow)
            out.append(shift[base] + deeper + x[len(ind):])
    return out


def _carry(old: list[str], new: list[str], there: list[str]) -> list[str]:
    """The change old -> new, made to the lines that are really there."""
    pairs = _pairs(old, there)
    shifted = _reindent(new, old, there, pairs)
    ka, kn = [_key(x) for x in old], [_key(x) for x in new]
    out: list[str] = []
    done = 0                                    # lines of `there` already dealt with
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ka, kn, autojunk=False).get_opcodes():
        if tag == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2), strict=True):
                if i in pairs:
                    out += there[done:pairs[i]]     # lines the model didn't know about stay
                    # the same words with another indentation is a change too (a block moved into an `if`)
                    moved = _indent(old[i]) != _indent(new[j]) and new[j].strip()
                    out.append(_indent(shifted[j]) + there[pairs[i]].lstrip() if moved else there[pairs[i]])
                    done = pairs[i] + 1
            continue
        mine = [pairs[i] for i in range(i1, i2) if i in pairs]
        lost = [old[i] for i in range(i1, i2) if i not in pairs and old[i].strip()]
        if lost:
            raise Unclear(f"the line to change isn't there: {lost[0].strip()[:120]!r}")
        other = next((i for i in range(i1, i2) if i in pairs and ka[i] != _key(there[pairs[i]])), None)
        if other is not None:                   # never overwrite a line that says something else than the model thinks
            raise Unclear(f"the line to change reads differently: {there[pairs[other]].strip()[:140]!r}")
        if mine:
            between = [k for k in range(mine[0], mine[-1] + 1) if k not in mine and there[k].strip()]
            if between:
                raise Unclear(f"there is a line in between that `old` doesn't have: {there[between[0]].strip()[:120]!r}")
            out += there[done:mine[0]]
            done = mine[-1] + 1
        elif j2 > j1:
            if not any(i in pairs and ka[i] == _key(there[pairs[i]]) for i in (i1 - 1, i2)):
                raise Unclear("the lines around the new ones read differently")
            nxt = next((pairs[i] for i in range(i2, len(old)) if i in pairs), None)      # added before the line it comes before
            if nxt is not None and i1 == 0:
                out += there[done:nxt]
                done = nxt
        out += shifted[j1:j2]
    return out + there[done:]


def _windows(lines: list[str], old: list[str]) -> list[tuple[float, int, int]]:
    """Places that look like `old`, best first: (likeness, first line, end)."""
    keys, want = [_key(x) for x in lines], [_key(x) for x in old]
    solid = [k for k in want if len(k) > 3]
    if not solid:
        return []
    where: dict[str, list[int]] = {}
    for i, k in enumerate(keys):
        where.setdefault(k, []).append(i)
    starts: dict[int, int] = {}
    for n, k in enumerate(want):
        if len(k) > 3:
            for i in where.get(k, ())[:200]:
                starts[i - n] = starts.get(i - n, 0) + 1
    if not starts or max(starts.values()) < 2:       # few lines are word for word the same: look for near ones
        for n, k in enumerate(want):
            if len(k) > 8:
                sm = difflib.SequenceMatcher(None, autojunk=False)
                sm.set_seq2(k)
                for i, x in enumerate(keys):
                    if abs(len(x) - len(k)) <= max(12, len(k) // 2):
                        sm.set_seq1(x)
                        if sm.real_quick_ratio() > .72 and sm.quick_ratio() > .72 and sm.ratio() > .72:
                            starts[i - n] = starts.get(i - n, 0) + 1
    found = []
    joined = "\n".join(want)
    for s in sorted(starts, key=lambda s: -starts[s])[:60]:
        best = (0.0, 0, 0)
        for a in {max(0, s), max(0, s - 1), max(0, s - 2), max(0, s + 1)}:
            for size in {len(want), len(want) + 1, len(want) + 2, len(want) + 3, max(1, len(want) - 1)}:
                b = min(len(keys), a + size)
                if a < b:
                    r = difflib.SequenceMatcher(None, joined, "\n".join(keys[a:b]), autojunk=False).ratio()
                    best = max(best, (r, a, b), key=lambda x: (round(x[0], 4), -(x[2] - x[1])))
        found.append(best)
    out: list[tuple[float, int, int]] = []
    for w in sorted(found, reverse=True):
        if all(w[2] <= o[1] or w[1] >= o[2] for o in out):
            out.append(w)
    return out


def _in_order(keys: list[str], want: list[str]) -> list[tuple[float, int, int]]:
    """Places that hold every quoted line, in order, with only a few others in between: the model left some out."""
    want = [k for k in want if k]
    if len(want) < 2 or sum(len(k) > 3 for k in want) < 2:
        return []
    out = []
    for i, k in enumerate(keys):
        if k != want[0]:
            continue
        j, n, end = i + 1, 1, i + len(want) + max(2, len(want) // 2) + 1
        while n < len(want) and j < min(len(keys), end):
            n += keys[j] == want[n]
            j += 1
        if n == len(want):
            out.append((0.99, i, j))
    return out


def _show(lines: list[str], a: int, b: int) -> str:
    return "\n".join(lines[max(0, a):min(len(lines), b)])


def _put(text: str, at: int, old: str, new: str) -> str:
    """`new` where `old` is. When `old` lost its first indentation in copying and `new` kept its own, it isn't indented twice."""
    a = text.rfind("\n", 0, at) + 1
    if text[a:at] and not text[a:at].strip() and old[0] not in " \t\n" and new[:1] in (" ", "\t"):
        return text[:a] + new + text[at + len(old):]
    return text[:at] + new + text[at + len(old):]


def place(text: str, old: str, new: str, every: bool = False, near: int = 0) -> tuple[str, int, int, str]:
    """`text` with one change made: (text, first line changed, how many times, a note when it wasn't word for word).
    Raises Unclear when it can't be placed with certainty."""
    old, new = ct.plain(old), ct.plain(new)
    if not old.strip():
        raise Unclear("`old` is empty. To add lines, quote the line before them in `old` and repeat it in `new`.")
    if old == new:
        raise Unclear("`old` and `new` are the same: nothing to change.")
    for x in new.split("\n"):
        if ELIDED.match(x) and _key(x) not in [_key(o) for o in old.split("\n")] and _key(x) not in ("...", "\u2026"):
            raise Unclear(f"`new` holds a placeholder instead of code: {x.strip()[:100]!r}. Only quote the lines that change; the rest stays by itself.")
    n = text.count(old)
    if n and "\n" not in old and not every and n > 1:        # one short piece in several lines: whole words may settle it
        whole = [m.start() for m in re.finditer(r"(?<!\w)" + re.escape(old) + r"(?!\w)", text)]
        if len(whole) == 1:
            return _put(text, whole[0], old, new), text.count("\n", 0, whole[0]) + 1, 1, ""
    if n == 1 or n and every:
        at = text.index(old)
        return _put(text, at, old, new) if n == 1 else text.replace(old, new), text.count("\n", 0, at) + 1, n, ""
    if n > 1:
        spots, at = [], text.find(old)
        while at >= 0:
            spots.append((text.count("\n", 0, at) + 1, at))
            at = text.find(old, at + len(old))
        if near:
            close = sorted(spots, key=lambda s: abs(s[0] - near))
            if abs(close[0][0] - near) < abs(close[1][0] - near):
                ln, at = close[0]
                return _put(text, at, old, new), ln, 1, ""
        raise Unclear(f"`old` is there {n} times (lines {', '.join(str(s[0]) for s in spots[:12])}). Quote a line or two more around the one "
                      "you mean, give its `line`, or say every=true to change them all.")
    lines = text.split("\n")
    o, w = _trim(_unnumber(old.split("\n"))), _trim(_unnumber(new.split("\n")))
    keys, want = [_key(x) for x in lines], [_key(x) for x in o]
    size = len(want)
    same = [i for i in range(len(keys) - size + 1) if keys[i] == want[0] and keys[i:i + size] == want]
    if len(same) > 1 and near:
        same.sort(key=lambda i: abs(i + 1 - near))
        if abs(same[0] + 1 - near) < abs(same[1] + 1 - near):
            same = same[:1]
    if len(same) > 1 and not every:
        raise Unclear(f"`old` fits {len(same)} places (lines {', '.join(str(i + 1) for i in same[:12])}). Quote a line or two more, give its `line`, "
                      "or say every=true.")
    if same:
        for i in reversed(same):
            lines[i:i + size] = _carry(o, w, lines[i:i + size])
        return "\n".join(lines), same[0] + 1, len(same), "spacing differed; the file's own was kept"
    if size == 1 and len(want[0]) > 3:             # a piece of a line, only the spacing in it differs
        bits = re.findall(r"\w+|[^\w\s]", o[0])
        loose = "".join(re.escape(x) + ("" if y is None else "[ \t]+" if x[-1:].isalnum() and y[:1].isalnum() else "[ \t]*")
                        for x, y in zip(bits, [*bits[1:], None], strict=True))
        hits = list(re.finditer(loose, text))
        if len(hits) == 1:
            m = hits[0]
            return text[:m.start()] + "\n".join(w).strip() + text[m.end():], text.count("\n", 0, m.start()) + 1, 1, "spacing differed"
    spots = _in_order(keys, want) or _windows(lines, o)
    if spots and spots[0][0] >= 0.8 and (len(spots) < 2 or spots[0][0] - spots[1][0] > 0.05):
        r, a, b = spots[0]
        try:
            lines[a:b] = _carry(o, w, lines[a:b])
            return "\n".join(lines), a + 1, 1, "the file had moved on a little; the change was carried over to what is there now"
        except Unclear as e:
            raise Unclear(f"{e}. Lines {a + 1}-{b} really say:\n{_show(lines, a - 1, b + 1)}\nCopy `old` from there.") from None
    if spots and spots[0][0] >= 0.45:
        _, a, b = spots[0]
        raise Unclear(f"`old` isn't in the file. The closest is lines {a + 1}-{b}, which really say:\n{_show(lines, a - 1, b + 1)}\nCopy `old` from there.")
    raise Unclear(f"`old` isn't in the file, and nothing like it ({len(lines)} lines). Look first (code_look), then quote the real lines.")


# ── reading what a model sends: a list of edits, a unified diff, or search/replace blocks ──
def from_patch(patch: str, path: str = "") -> list[dict]:
    """A unified diff, a "*** Begin Patch" block or SEARCH/REPLACE blocks as a list of edits. Line numbers in it are hints."""
    out: list[dict] = []
    lines = ct.plain(patch).split("\n")
    if re.search(r"^<{5,}", patch, re.M):
        name, i = path, 0
        while i < len(lines):
            if re.match(r"<{5,}", lines[i]):
                old, new, side = [], [], 0
                i += 1
                while i < len(lines) and not re.match(r">{5,}", lines[i]):
                    if re.match(r"={5,}\s*$", lines[i]):
                        side = 1
                    else:
                        (new if side else old).append(lines[i])
                    i += 1
                out.append({"path": name, "old": "\n".join(old), "new": "\n".join(new)})
            elif re.match(r"^[\w./\\ -]+\.\w{1,8}:?$", lines[i].strip("`# ")):
                name = lines[i].strip("`#: ")
            i += 1
        return out
    name, old, new, near, inside = path, [], [], 0, False

    def close():
        nonlocal old, new
        while old and new and not old[-1].strip() and old[-1] == new[-1]:      # the empty line after a pasted diff
            old, new = old[:-1], new[:-1]
        if old != new:
            out.append({"path": name, "old": "\n".join(old), "new": "\n".join(new), "line": near})
        old, new = [], []
    for i, x in enumerate(lines):
        after = lines[i + 1] if i + 1 < len(lines) else ""
        head = re.match(r"^\*\*\* (?:Update|Add) File:\s*(.+)$", x) or (re.match(r"^\+\+\+ (?:b/)?([^\t]+)", x) if i and lines[i - 1].startswith("--- ") else None)
        if head:
            close()
            name, inside, near = head.group(1).strip(), x.startswith("*** Add"), 0
        elif x.startswith("--- ") and after.startswith("+++ "):
            close()
            inside = False
        elif x.startswith("@@"):
            close()
            h = re.match(r"@@ -(\d+)", x)
            near, inside = int(h.group(1)) if h else 0, True
        elif x.startswith(("*** ", "diff --git", "index ", "```")):
            close()
            inside = False
        elif x.startswith("\\ No newline"):
            continue
        elif inside or x[:1] in ("+", "-"):
            inside = True
            if x[:1] != "+":
                old.append(x[1:] if x[:1] in ("-", " ") else x)
            if x[:1] != "-":
                new.append(x[1:] if x[:1] in ("+", " ") else x)
    close()
    return out


# ── undo ──
def _box(proj: Path) -> Path:
    from ..config import DATA
    return DATA / "code_undo" / f"{re.sub(r'[^A-Za-z0-9._-]+', '_', proj.name)[:40]}-{hashlib.sha1(os.path.normcase(str(proj)).encode()).hexdigest()[:8]}"


def _sha(raw: bytes | None) -> str:
    return hashlib.sha1(raw).hexdigest() if raw is not None else ""


def keep(proj: Path, before: dict[str, bytes | None], why: str) -> int:
    """Remember a set of changes: `before` holds each file as it was (None: it wasn't there). Returns how many files."""
    files, box = [], _box(proj)
    for rel, was in before.items():
        try:
            now = (proj / rel).read_bytes() if (proj / rel).is_file() else None
        except OSError:
            continue
        if now != was:
            files.append((rel, was, now))
    if not files:
        return 0
    with _lock:
        box.mkdir(parents=True, exist_ok=True)
        for old in sorted(box.iterdir())[:-59] + [x for x in box.iterdir() if time.time() - x.stat().st_mtime > 14 * 86400]:
            shutil.rmtree(old, ignore_errors=True)
        stamp, n = time.strftime("%Y%m%d-%H%M%S"), 0
        while (here := box / f"{stamp}-{n:03}").exists():
            n += 1
        here.mkdir()
        note = {"project": str(proj), "why": why[:200], "at": time.time(), "files": []}
        for i, (rel, was, now) in enumerate(files):
            if was is not None:
                (here / f"{i}.old").write_bytes(was)
            note["files"].append({"path": rel, "old": f"{i}.old" if was is not None else None, "now": _sha(now)})
        (here / "set.json").write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")
    return len(files)


def last_set(proj: Path) -> tuple[Path, dict] | None:
    box = _box(proj)
    for d in sorted(box.iterdir(), reverse=True) if box.is_dir() else []:
        try:
            return d, json.loads((d / "set.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return None


def undo_last(proj: Path) -> str:
    """Put the last set of changes back, all of it. A file that somebody changed since is not touched, and then nothing is."""
    with _lock:
        got = last_set(proj)
        if got is None:
            return f"Error: there is nothing of mine to undo in {proj.name}."
        here, note = got
        changed = []
        for f in note["files"]:
            p = proj / f["path"]
            if _sha(p.read_bytes() if p.is_file() else None) != f["now"]:
                changed.append(f["path"])
        if changed:
            return (f"Error: nothing undone: {', '.join(changed[:8])} changed after that edit, and undoing would lose those changes. "
                    "Make the change back by hand with edits.")
        for f in note["files"]:
            p = proj / f["path"]
            if f["old"] is None:
                p.unlink(missing_ok=True)
            else:
                ct.write_whole(p, (here / f["old"]).read_bytes())
        shutil.rmtree(here, ignore_errors=True)
        more = last_set(proj)
    names = ", ".join(f["path"] for f in note["files"][:12])
    return (f"Undone: {note['why']} ({names}). The files are exactly as they were before it."
            + (f" The one before that: {more[1]['why']}." if more else ""))


# ── the tool ──
def _where(ctx, project: str, path: str) -> tuple[Path, Path]:
    """(project folder, file). Raises Unclear for places that aren't Junior's to change."""
    from ..core import policy
    p = Path(os.path.expandvars(os.path.expanduser(str(path).strip().strip('"'))))
    proj = coding._project(project) if project else None
    if not p.is_absolute():
        proj = proj or (Path(ctx.extra["last_project"]) if ctx.extra.get("last_project") else None)
        if proj is None:
            raise Unclear("say which project it is in, or give the full path")
        full = (proj / p).resolve()
        if proj.resolve() not in full.parents:
            raise Unclear(f"{path} is outside the project {proj.name}")
    else:
        full = p.resolve()
        proj = coding.project_root(full) or (proj if proj and proj.resolve() in full.parents else full.parent)
    if policy.protected(full):
        raise Unclear(f"{full} is a protected place (Windows, programs or my own program files); I don't change files there")
    if policy.secret_file(full):
        raise Unclear("that file holds my own keys or sign-ins; it stays as it is")
    if ".git" in (x.lower() for x in full.parts):
        raise Unclear("files inside .git are git's own; use code_git")
    return proj, full


def unsaved(proj: Path) -> set[str]:
    """Files with unsaved typing in an open VS Code window: an edit on disk would clash with it."""
    try:
        from ..env import ide
        w = ide.find(proj)
        dirty = (ide.call(w, "info", timeout=3).get("dirty") or []) if w else []
        return {os.path.normcase(str(x)) for x in dirty} if isinstance(dirty, list) else set()
    except Exception:
        return set()


def change(ctx, edits: list[dict], project: str = "", why: str = "") -> str:
    """Make all the edits, or none."""
    plan: dict[Path, dict] = {}
    roots: list[Path] = []
    for n, e in enumerate(edits, 1):
        who = f"edit {n} of {len(edits)}: " if len(edits) > 1 else ""
        if not isinstance(e, dict):
            return f"Error: nothing changed. {who}an edit needs path, old and new."
        old, new = (str(e.get(k) if e.get(k) is not None else "") for k in ("old", "new"))
        try:
            proj, p = _where(ctx, project, e.get("path") or "")
            roots.append(proj)
            f = plan.get(p)
            if f is None:
                there = p.is_file()
                if p.is_dir():
                    raise Unclear(f"{p} is a folder")
                if there and p.stat().st_size > BIG:
                    raise Unclear(f"{p.name} is too big to edit here")
                raw = p.read_bytes() if there else None
                text, enc = ct.decode(raw) if raw else ("", "utf-8")
                f = plan[p] = {"raw": raw, "was": text, "text": ct.plain(text), "enc": enc, "proj": proj, "lines": [], "notes": []}
            if f["raw"] is None and not f["text"]:
                if old.strip():
                    near = difflib.get_close_matches(p.name, [x.name for x in ct.walk(proj)] if proj.is_dir() else [], 3, 0.6)
                    raise Unclear(f"there is no file {e.get('path')}" + (f". Did you mean {', '.join(near)}?" if near else ""))
                hole = next((x for x in new.split("\n") if ELIDED.match(x) and _key(x) not in ("...", "\u2026")), None)
                if hole:
                    raise Unclear(f"`new` holds a placeholder instead of code: {hole.strip()[:100]!r}. Write the whole file")
                f["text"], ln = ct.plain(new) + ("" if new.endswith("\n") or not new else "\n"), 1
                f["notes"].append("new file")
            elif not old.strip() and f["raw"] is not None and not f["text"].strip():      # an empty file is filled
                f["text"], ln = ct.plain(new), 1
            else:
                line = e.get("line")
                f["text"], ln, times, note = place(f["text"], old, new, bool(e.get("every")), int(line) if str(line or "").isdigit() else 0)
                if note:
                    f["notes"].append(note)
                if times > 1:
                    f["notes"].append(f"{times} places")
            f["lines"].append(ln)
        except Unclear as e2:
            return f"Error: nothing changed. {who}{Path(str(e.get('path') or '')).name}: {e2}"
        except (ct.NotText, UnicodeError):
            return f"Error: nothing changed. {who}{e.get('path')} isn't a text file."
    root = next(iter(roots))
    ctx.extra["last_project"] = str(root)
    typing = unsaved(root) if any(f["raw"] is not None for f in plan.values()) else set()
    clash = [p.name for p in plan if os.path.normcase(str(p)) in typing]
    if clash:
        return f"Error: nothing changed. {', '.join(clash)} has unsaved changes in VS Code. Save there first (ide save_all), then edit."
    before = {}
    for p, f in plan.items():
        try:
            f["new"] = ct.encode(ct.with_old_ends(f["was"], f["text"]), f["enc"])
        except UnicodeEncodeError as e:
            if f["enc"] != "cp1252":
                raise
            return f"Error: nothing changed. {p.name} is an old Windows text file (cp1252) that can't hold {e.object[e.start:e.end]!r}."
        f["broken_before"] = ct.syntax_error(p, f["was"]) if f["raw"] else None
        before[p] = f["raw"]
    with _lock:
        for p, f in plan.items():               # nobody else changed it meanwhile
            if (p.read_bytes() if p.is_file() else None) != f["raw"]:
                return f"Error: nothing changed. {p.name} changed on disk just now. Read it again."
        try:
            for p, f in plan.items():
                ct.write_whole(p, f["new"])
        except OSError as e:
            _put_back(before)
            return f"Error: nothing changed. {p.name} couldn't be written: {e.strerror or e}."
        broken, still = [], []
        for p, f in plan.items():
            bad = ct.syntax_error(p, f["text"])
            if bad and not f["broken_before"]:
                broken.append((p, f, bad))
            elif bad:
                still.append((p, f, bad))
        if broken:
            _put_back(before)
            p, f, (ln, what) = broken[0]
            return (f"Error: nothing changed: with this edit {p.name} would be broken, line {ln}: {what}\n"
                    f"{ct.numbered(f['text'].split(chr(10)), ln - 3, ln + 2, ln)}\nThe file is as it was. Correct the edit and send it again.")
        said = why or "edit of " + ", ".join(p.name for p in plan)
        by_root: dict[Path, dict[str, bytes | None]] = {}
        for p, f in plan.items():
            by_root.setdefault(f["proj"].resolve(), {})[os.path.relpath(p, f["proj"].resolve()).replace("\\", "/")] = f["raw"]
        for r, was in by_root.items():
            keep(r, was, said)
    out = []
    for p, f in plan.items():
        now, then = f["text"].split("\n"), ct.plain(f["was"]).split("\n")
        rows = _changed_rows(then, now)
        state = ("syntax ok" if ct.checkable(p) else "syntax not checkable here") if not any(p == s[0] for s in still) else ""
        for sp, _, (ln, what) in still:
            if sp == p:
                state = f"it still has a syntax error from before, line {ln}: {what}"
        try:
            name = str(p.relative_to(f["proj"].resolve())).replace("\\", "/")
        except ValueError:
            name = str(p)
        notes = "; ".join(dict.fromkeys(f["notes"]))
        out.append(f"{name}: {_say(rows)}; {state}" + (f" ({notes})" if notes else ""))
        if rows and f["raw"] is not None and len(plan) <= 3:
            a, b = rows[0][0], rows[-1][1]
            if b - a <= 30:
                out.append(ct.numbered(now, a - 1, b + 1))
    return "Edited, and nothing else changed. " + "\n".join(out) + "\n(edit_file undo=true takes this set back.) Now run code_check."


def _put_back(before: dict[Path, bytes | None]):
    for p, raw in before.items():
        if raw is None:
            p.unlink(missing_ok=True)
        elif not p.is_file() or p.read_bytes() != raw:
            ct.write_whole(p, raw)


def _changed_rows(a: list[str], b: list[str]) -> list[tuple[int, int]]:
    """Line ranges (from 1) of `b` that are new or different."""
    s = 0
    while s < min(len(a), len(b)) and a[s] == b[s]:
        s += 1
    e = 0
    while e < min(len(a), len(b)) - s and a[-1 - e] == b[-1 - e]:
        e += 1
    am, bm = a[s:len(a) - e], b[s:len(b) - e]
    if len(am) * len(bm) > 4_000_000:
        return [(s + 1, len(b) - e)]
    return [(s + j1 + 1, s + max(j2, j1 + 1)) for t, _, _, j1, j2 in difflib.SequenceMatcher(None, am, bm, autojunk=False).get_opcodes() if t != "equal"]


def _say(rows: list[tuple[int, int]]) -> str:
    if not rows:
        return "no line changed"
    return ("line " if len(rows) == 1 and rows[0][0] == rows[0][1] else "lines ") + ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in rows[:10])


@tool("edit_file",
      "Change part of files that exist: every fix and small feature (never rewrite a whole file for that). edits = [{path, old, new}]: `old` = a few exact lines "
      "now there, `new` = what they become. All or none; syntax is checked at once. New file: old empty. every=true: all places; `line` picks one. `patch` = "
      "a unified diff instead. undo=true takes the last set back.",
      {"project": {"type": "string"},
       "edits": {"type": "array", "items": {"type": "object", "properties": {
           "path": {"type": "string"}, "old": {"type": "string"}, "new": {"type": "string"}, "line": {"type": "integer"},
           "every": {"type": "boolean"}}, "required": ["path", "old", "new"]}},
       "patch": {"type": "string"}, "path": {"type": "string", "description": "for a single edit with old and new, or for patch"},
       "old": {"type": "string"}, "new": {"type": "string"}, "why": {"type": "string", "description": "a few words, for the undo list"},
       "undo": {"type": "boolean"}},
      [], group="coding",
      confirm=lambda a, ctx: None if a.get("undo") else ask_if(ctx, "ask_before_file_changes", f"Change {a.get('path') or a.get('project') or 'files'}?"))
def edit_file(ctx, project: str = "", edits: list | None = None, patch: str = "", path: str = "", old: str = "", new: str = "", why: str = "",
              undo: bool = False):
    if undo:
        name = project or ctx.extra.get("last_project") or ""
        if not name:
            return "Error: undo in which project?"
        root = coding._project(name)
        return undo_last(root.resolve())
    if isinstance(edits, dict):
        edits = [edits]
    todo = [{**e, "path": e.get("path") or path} if isinstance(e, dict) else e for e in (edits or [])]
    if patch.strip():
        todo += from_patch(patch, path)
        if not todo:
            return "Error: nothing changed. I can't read that patch: send edits=[{path, old, new}] instead."
    if not todo and (old or new):
        todo = [{"path": path, "old": old, "new": new}]
    if not todo:
        return "Error: nothing to change: give edits=[{path, old, new}]."
    return change(ctx, todo, project, why)


@gate("edit_file")
def _editing_is_not_planning(args, ctx):
    """With plans shown first, a build can't be slipped in as a pile of new files either. (The first file's full path goes on
    record too: that is how the panel shows it and how "changed but not checked yet" is known.)"""
    if not args.get("undo"):
        first = args.get("path") or next((e["path"] for e in args.get("edits") or [] if isinstance(e, dict) and e.get("path")), "") or next(
            (e["path"] for e in from_patch(str(args.get("patch") or "")) if e.get("path")), "")
        base = args.get("project") or ctx.extra.get("last_project")
        if first and base and not Path(os.path.expanduser(str(first))).is_absolute():
            first = coding._project(str(base)) / str(first)
        if first and Path(str(first)).is_absolute():
            alone = not any(isinstance(e, dict) and not e.get("path") for e in args.get("edits") or [])
            if alone or args.get("path"):
                args["path"] = str(first)
    if not coding.plans_first(ctx):
        return None
    for e in args.get("edits") or []:
        if isinstance(e, dict) and not str(e.get("old") or "").strip():
            why = coding._plan_before_building({"path": str(coding._project(str(args.get("project") or "")) / str(e.get("path") or ""))}, ctx)
            if why:
                return why
    return None


@gate("write_file")
def _whole_files_stay_whole(args, ctx):
    """Rewriting a file in a project: "... the rest stays the same" would delete the rest, and a small change to a long file
    is an edit. What is written keeps the file's own line endings and byte order mark."""
    p = Path(os.path.expanduser(str(args.get("path") or "")))
    text = args.get("content")
    if args.get("append") or not isinstance(text, str) or coding.project_root(p) is None or not p.is_file():
        return None
    try:
        was, enc = ct.decode(p.read_bytes())
    except (OSError, UnicodeError, ct.NotText):
        return None
    old, new = ct.plain(was).split("\n"), ct.plain(text).split("\n")
    known = {_key(x) for x in old}
    hole = next((x.strip() for x in new if ELIDED.match(x) and _key(x) not in known and _key(x) not in ("...", "\u2026")), "")
    if hole and len(new) < len(old):
        return (f"Not run: {p.name} has {len(old)} lines and this would replace all of them with {len(new)}, with {hole[:80]!r} where the rest "
                "was. Use edit_file with only the lines that change.")
    if len(old) > 150 and len(new) < len(old) * 0.5 and sum(_key(x) in known for x in new if x.strip()) > len(new) * 0.5:
        return (f"Not run: this would cut {p.name} from {len(old)} to {len(new)} lines. If only a part changes, use edit_file. If the rest should "
                "really go, delete those parts with edit_file.")
    args["content"] = ("\ufeff" if enc == "utf-8-sig" and not text.startswith("\ufeff") else "") + ct.with_old_ends(was, ct.plain(text))
    return None
