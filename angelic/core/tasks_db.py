"""Persistent record of tasks, plan steps and every action Angelic takes (data/tasks.db).

This is what lets Angelic (and you) tell what was actually done, what failed, and what was abandoned when you
said stop or changed your mind. It survives restarts, so an interrupted task can be resumed.

It isn't kept for ever: once a day finished tasks and their actions older than `privacy: keep_days` in config.yaml (90 when it isn't
there, 0 = keep everything) are taken out, and the same goes for the activity log (data/audit.log). Unfinished tasks always stay;
reminders are in a database of their own (scheduler.py) that isn't touched.

The words in it (requests, results, steps, what the tools were given and answered) lie there encrypted, see atrest.py: such a column holds a
blob, and `self.box.text` makes words of it. Which tool ran, when and how it ended stays open, so sorting and searching by those is as quick
as before. Rows from before that are still read, and sealed in the background a few minutes after the start.
"""
from __future__ import annotations

import datetime
import json
import logging
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

from ..config import DATA, ROOT
from . import atrest
from .redact import redact as _redact
from .redact import redact_args

log = logging.getLogger("angelic.tasks")
ACTIVE = ("planned", "running", "waiting_user", "paused")
FINISHED = ("done", "failed", "cancelled", "dismissed")      # only these are ever cleared away; interrupted and incomplete ones can still be taken up
KEEP_DAYS = 90
DAY = 86400


def redact(text) -> str:
    """Without secrets, and without half emojis (SQLite refuses those, and the whole request would fail)."""
    return _redact(text).encode("utf-8", "replace").decode("utf-8")


def kept(text: str, most: int = 4000) -> str:
    """As much of a result as the record holds; where it was cut is said, so nobody takes the rest for missing."""
    return text if len(text) <= most else text[:most] + " [shortened for you only, the agent read all of it]"


def keep_days() -> int:
    """`privacy: keep_days:` in config.yaml; 0 = for ever. A number under a week is taken as a week."""
    try:
        import yaml
        got = ((yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")) or {}).get("privacy") or {}).get("keep_days", KEEP_DAYS)
        days = int(got)
    except Exception:                        # no such file or key, or no number
        return KEEP_DAYS
    return 0 if days <= 0 else max(7, days)


_AT = re.compile(r'"time": "(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)')


def _first_time(path: Path) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for _, line in zip(range(50), f):
                if m := _AT.search(line):
                    return m[1]
    except OSError:
        pass
    return ""


def _last_line(path: Path) -> bytes:
    try:
        with open(path, "rb") as f:
            f.seek(max(0, path.stat().st_size - 65536))
            return (f.read().rstrip().rsplit(b"\n", 1) or [b""])[-1]
    except OSError:
        return b""


def _lies_open(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return any(line.strip() and b'"sealed": "' not in line[:60] for line in f)
    except OSError:
        return False


_trimming = threading.Lock()


def trim_audit(days: int, now: float | None = None, folder: Path | None = None) -> int:
    """Take the entries older than that out of the activity log (0 = none), and seal what still lies open in it; how many went. Tools write to audit.log at any moment, so it is never rewritten: it
    is moved aside in one step (the next entry begins a new one) and joined to audit-old.log, which nobody else writes to. Whatever interrupts
    it, the next round goes on where it stopped."""
    with _trimming:
        return _trim(days, now, Path(folder or DATA))


def _trim(days: int, now: float | None, folder: Path) -> int:
    box = atrest.box(folder)
    live, part, old = folder / "audit.log", folder / "audit.part", folder / "audit-old.log"
    before = datetime.datetime.fromtimestamp((now or time.time()) - days * DAY).isoformat(timespec="seconds") if days else ""

    def due(p: Path) -> bool:
        return "" < _first_time(p) < before or box.on and _lies_open(p)
    if not part.exists() and due(live):
        for go in range(60):
            try:
                os.replace(live, part)
                break
            except PermissionError:          # an entry is being written just now
                if go == 59:
                    raise                    # (upkeep tries again in an hour)
                time.sleep(0.005 + go / 1000)
    if not part.exists() and not due(old):
        return 0
    sources = [p for p in (old, part) if p.exists()]
    if len(sources) == 2 and _last_line(part) and box.plain_line(_last_line(part)) == box.plain_line(_last_line(old)):
        sources = [old]                      # joined already, only the last step was missing
    gone, tmp, keeping = 0, folder / "audit-old.tmp", not before
    try:
        with open(tmp, "wb") as out:
            for p in sources:
                with open(p, "rb") as f:
                    for line in f:
                        m = _AT.search(line[:200].decode("utf-8", "replace"))
                        keeping = m[1] >= before if m else keeping       # (a line without a date goes with the one before it)
                        if keeping:
                            out.write(box.line(line) + b"\n")
                        else:
                            gone += 1
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, old)
    finally:
        tmp.unlink(missing_ok=True)
    part.unlink(missing_ok=True)
    if old.stat().st_size == 0:
        old.unlink()
    return gone


def wipe_audit(folder: Path | None = None) -> list[str]:
    """The whole activity log goes. The names of the files that wouldn't."""
    left = []
    with _trimming:
        for p in (Path(folder or DATA) / n for n in ("audit.log", "audit.part", "audit-old.log", "audit-old.tmp")):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                left.append(p.name)
    return left


SEALED = {"tasks": ("request", "goal", "result", "verified"), "steps": ("text", "done_when", "note"), "actions": ("args", "result")}
_TASK_COLS = ("id", "created", "updated", "request", "kind", "status", "goal", "result", "voice", "verified")
_UPDATABLE_TASK_COLS = frozenset({"updated", "request", "kind", "status", "goal", "result", "voice", "verified"})


class TaskDB:
    def __init__(self, path=None):
        self.path = path or DATA / "tasks.db"
        self.lock = threading.Lock()
        self.box = atrest.box(Path(self.path).parent)
        self.db = sqlite3.connect(str(self.path), check_same_thread=False, timeout=5.0)
        self.db.executescript("""
            PRAGMA busy_timeout=5000;
            PRAGMA journal_mode=WAL;       -- every step and action is saved: 0.1 ms instead of 20-400 ms on this disk
            PRAGMA synchronous=NORMAL;
            PRAGMA wal_autocheckpoint=200;
            PRAGMA journal_size_limit=1048576;
            CREATE TABLE IF NOT EXISTS tasks(
                id INTEGER PRIMARY KEY, created REAL, updated REAL, request TEXT, kind TEXT,
                status TEXT, goal TEXT, result TEXT, voice INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS steps(
                id INTEGER PRIMARY KEY, task_id INTEGER, idx INTEGER, text TEXT, done_when TEXT,
                status TEXT, note TEXT, updated REAL);
            CREATE TABLE IF NOT EXISTS actions(
                id INTEGER PRIMARY KEY, task_id INTEGER, step_idx INTEGER, ts REAL, tool TEXT, args TEXT,
                tier TEXT, status TEXT, result TEXT, seconds REAL);
            CREATE INDEX IF NOT EXISTS actions_task ON actions(task_id);
            CREATE INDEX IF NOT EXISTS steps_task ON steps(task_id);
            CREATE TABLE IF NOT EXISTS upkeep(what TEXT PRIMARY KEY, at REAL);
        """)
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(tasks)")}
        if "verified" not in cols:   # added in Phase 1: the verifier's verdict ("" = not checked)
            self.db.execute("ALTER TABLE tasks ADD COLUMN verified TEXT DEFAULT ''")
        self.db.commit()
        try:
            self.db.execute("PRAGMA wal_checkpoint(PASSIVE)")
        except sqlite3.Error:
            pass
        self._over = threading.Event()
        if path is None:                     # Angelic's own record: looked after in the background
            threading.Thread(target=self._look_after, name="tasks-upkeep", daemon=True).start()

    def _row(self, cols: tuple, row: tuple) -> dict:
        return {c: self.box.text(v) for c, v in zip(cols, row)}

    # ── what an older Angelic wrote open ──
    def seal_old(self) -> int:
        """Seal the words that still lie open; how many rows. A hundred rows at a time, each hundred whole or not at all, so whatever interrupts
        it, the next start does the rest, and nobody waits for it."""
        if not self.box.on:
            return 0
        n = 0
        for table, cols in SEALED.items():
            still, last = [f"typeof({c})='text' AND {c}<>''" for c in cols], 0
            ask = (f"SELECT id, {', '.join(f'CASE WHEN {s} THEN CAST({c} AS BLOB) END' for c, s in zip(cols, still))} FROM {table} "
                   f"WHERE id>? AND ({' OR '.join(still)}) ORDER BY id LIMIT 100")
            put = f"UPDATE {table} SET {', '.join(f'{c}=COALESCE(?, {c})' for c in cols)} WHERE id=?"
            while True:
                with self.lock:
                    if self.db is None:
                        return n
                    self.db.execute("PRAGMA secure_delete=ON")     # the open words are overwritten, not only marked as free
                    try:
                        self.db.execute("BEGIN IMMEDIATE")         # (nobody else writes between reading and writing back)
                        rows = self.db.execute(ask, (last,)).fetchall()
                        for i, *texts in rows:
                            shut = [self.box.cell(t) for t in texts]
                            if any(s is not None and self.box.text(s) != t.decode("utf-8", "replace") for s, t in zip(shut, texts)):
                                raise ValueError(f"{table} {i} didn't read back the same")
                            self.db.execute(put, (*shut, i))
                        self.db.commit()
                    except BaseException:
                        self.db.rollback()
                        raise
                if not rows:
                    break
                n, last = n + len(rows), rows[-1][0]
                time.sleep(0.005)                                  # (whoever waits for the list goes first)
        with self.lock:
            if self.db is None:
                return n
            if n or not self.db.execute("SELECT 1 FROM upkeep WHERE what='sealed'").fetchone():
                self._squeeze()                                    # open words may be left in pages that were free already
                self.db.execute("INSERT OR REPLACE INTO upkeep VALUES ('sealed', ?)", (time.time(),))
                self.db.commit()
        trim_audit(0, folder=Path(self.path).parent)
        if n:
            log.info("%d rows of the task list are encrypted now", n)
        return n

    def _squeeze(self):
        """The file written anew without its free pages, and the -wal emptied. (self.lock is held)"""
        self.db.execute("VACUUM")
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()

    def count(self) -> int:
        with self.lock:
            return self.db.execute("SELECT count(*) FROM tasks").fetchone()[0]

    def wipe(self, keep: int | None = None) -> int:
        """Every task, step and action goes; how many tasks there were. keep = the job that is doing this: it stays, without its words."""
        with self.lock:
            if self.db is None:
                raise RuntimeError("the task list is closed")
            self.db.execute("PRAGMA secure_delete=ON")
            n = self.db.execute("SELECT count(*) FROM tasks").fetchone()[0]
            try:
                self.db.execute("DELETE FROM steps")
                self.db.execute("DELETE FROM actions")
                self.db.execute("DELETE FROM tasks WHERE id IS NOT ?", (keep,))
                self.db.execute("UPDATE tasks SET request=?, goal='', result='', verified=''", (self.box.cell("Forget everything about me"),))
                self.db.commit()
            except sqlite3.Error:
                self.db.rollback()
                raise
            self._squeeze()
        return n

    # ── not for ever ──
    def _look_after(self):
        wait, sealed = 120, False            # not while everything is starting
        while not self._over.wait(wait):
            wait = 3600
            try:
                if not sealed:
                    self.seal_old()
                    sealed = True
                self.upkeep()
            except Exception:
                log.exception("clearing out old records failed; trying again in an hour")

    def upkeep(self, now: float | None = None) -> dict | None:
        """At most once a day: what is older than `keep_days` goes, here and in the activity log. None = not due, or set to keep everything."""
        now, days = now or time.time(), keep_days()
        with self.lock:
            if self.db is None or not days:
                return None
            row = self.db.execute("SELECT at FROM upkeep WHERE what='cleared'").fetchone()
        if row and 0 <= now - row[0] < DAY:
            return None
        got = self.clear_old(days, now)
        got["log"] = trim_audit(days, now, Path(self.path).parent)
        with self.lock:
            if self.db is not None:
                self.db.execute("INSERT OR REPLACE INTO upkeep VALUES ('cleared', ?)", (now,))
                self.db.commit()
        if any(got.values()):
            log.info("older than %d days and cleared: %s", days, got)
        return got

    def clear_old(self, days: int, now: float | None = None) -> dict:
        """Finished tasks last touched before that, with their steps and actions, and old actions that belong to no task."""
        before, got = (now or time.time()) - days * DAY, {}
        with self.lock:
            if self.db is None:
                return {}
            self.db.execute("PRAGMA secure_delete=ON")             # overwritten, not only marked as free
            try:
                # (the newest task stays whatever its age: its number would be given out again)
                old = f"SELECT id FROM tasks WHERE status IN ({','.join('?' * len(FINISHED))}) AND updated < ? AND id < (SELECT max(id) FROM tasks)"
                for table in ("steps", "actions"):
                    got[table] = self.db.execute(f"DELETE FROM {table} WHERE task_id IN ({old})", (*FINISHED, before)).rowcount
                got["tasks"] = self.db.execute(f"DELETE FROM tasks WHERE id IN ({old})", (*FINISHED, before)).rowcount
                got["actions"] += self.db.execute("DELETE FROM actions WHERE ts < ? AND task_id NOT IN (SELECT id FROM tasks)", (before,)).rowcount
                self.db.commit()
            except sqlite3.Error:
                self.db.rollback()
                raise
            free, size = (self.db.execute(f"PRAGMA {x}").fetchone()[0] for x in ("freelist_count", "page_size"))
            if free * size > 256 * 1024:                           # give the room back to the disk
                self.db.execute("VACUUM")
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        return got

    def close(self):
        self._over.set()
        with self.lock:
            if self.db is None:
                return
            try:
                self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
            try:
                self.db.close()
            except sqlite3.Error:
                pass
            self.db = None

    def mark_interrupted(self) -> list[dict]:
        """At start-up: tasks that were running when Angelic stopped become 'interrupted' (resumable)."""
        found = [t for t in self.unfinished(24) if t["status"] in ("running", "waiting_user", "planned")]
        for t in found:
            self.set_task(t["id"], status="interrupted")
            t["status"] = "interrupted"
        return found

    def resumable(self, max_age_hours: float = 24) -> dict | None:
        """The most recent task, if it was left unfinished (interrupted, paused, stopped or incomplete)."""
        # an instant answer in between ("what's the time?") doesn't make it forget the job
        t = next((x for x in self.recent_tasks(8) if x["kind"] != "instant"), None)
        if (t and t["status"] in ("interrupted", "paused", "cancelled", "incomplete", "failed")
                and time.time() - t["updated"] < max_age_hours * 3600):
            return t
        return None

    # ── tasks ──
    def new_task(self, request: str, kind: str = "task", voice: bool = False) -> int:
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO tasks(created, updated, request, kind, status, goal, result, voice) "
                "VALUES (?,?,?,?,?,?,?,?)", (time.time(), time.time(), self.box.cell(redact(request)[:4000]), kind, "running",
                                             "", "", int(voice)))
            self.db.commit()
            return cur.lastrowid

    def set_task(self, task_id: int, **fields):
        if not task_id or not fields:
            return
        fields = {k: v for k, v in fields.items() if k in _UPDATABLE_TASK_COLS}
        if not fields:
            return
        fields["updated"] = time.time()
        for k in ("goal", "result", "request"):
            if k in fields:
                fields[k] = redact(fields[k])[:4000]
        fields = {k: self.box.cell(v) if k in SEALED["tasks"] else v for k, v in fields.items()}
        cols = ", ".join(f"{k}=?" for k in fields)
        with self.lock:
            self.db.execute(f"UPDATE tasks SET {cols} WHERE id=?", (*fields.values(), task_id))
            self.db.commit()

    def task(self, task_id: int) -> dict | None:
        with self.lock:
            row = self.db.execute(f"SELECT {', '.join(_TASK_COLS)} FROM tasks WHERE id=?", (task_id,)).fetchone()
        return self._row(_TASK_COLS, row) if row else None

    def unfinished(self, max_age_hours: float = 12) -> list[dict]:
        cutoff = time.time() - max_age_hours * 3600
        with self.lock:
            rows = self.db.execute(
                f"SELECT {', '.join(_TASK_COLS)} FROM tasks WHERE status IN ({','.join('?' * len(ACTIVE))}) AND updated > ? "
                "ORDER BY id DESC", (*ACTIVE, cutoff)).fetchall()
        return [self._row(_TASK_COLS, r) for r in rows]

    def recent_tasks(self, n: int = 10) -> list[dict]:
        with self.lock:
            rows = self.db.execute(f"SELECT {', '.join(_TASK_COLS)} FROM tasks ORDER BY id DESC LIMIT ?", (n,)).fetchall()
        return [self._row(_TASK_COLS, r) for r in rows]

    # ── plan steps ──
    def set_plan(self, task_id: int, steps: list[dict]):
        with self.lock:
            self.db.execute("DELETE FROM steps WHERE task_id=?", (task_id,))
            for i, s in enumerate(steps, 1):
                self.db.execute("INSERT INTO steps(task_id, idx, text, done_when, status, note, updated) "
                                "VALUES (?,?,?,?,?,?,?)", (task_id, i, self.box.cell(redact(s.get("text", ""))[:500]),
                                                           self.box.cell(redact(s.get("done_when", ""))[:300]),
                                                           s.get("status", "pending"), "", time.time()))
            self.db.commit()

    def set_step(self, task_id: int, idx: int, status: str, note: str = ""):
        with self.lock:
            self.db.execute("UPDATE steps SET status=?, note=?, updated=? WHERE task_id=? AND idx=?",
                            (status, self.box.cell(redact(note)[:500]), time.time(), task_id, idx))
            self.db.commit()

    def steps(self, task_id: int) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT idx, text, done_when, status, note FROM steps WHERE task_id=? "
                                   "ORDER BY idx", (task_id,)).fetchall()
        return [self._row(("idx", "text", "done_when", "status", "note"), r) for r in rows]

    # ── actions ──
    def add_action(self, task_id: int | None, tool: str, args: dict, tier: str, status: str, result: str,
                   seconds: float = 0.0, step_idx: int = 0) -> int:
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO actions(task_id, step_idx, ts, tool, args, tier, status, result, seconds) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (task_id or 0, step_idx, time.time(), tool,
                 self.box.cell(json.dumps(redact_args(args), ensure_ascii=False, default=str).encode("utf-8", "replace").decode("utf-8")[:1500]), tier, status,
                 self.box.cell(kept(redact(result))), round(seconds, 2)))
            self.db.commit()
            return cur.lastrowid

    def actions(self, task_id: int) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT step_idx, tool, args, tier, status, result, seconds FROM actions "
                                   "WHERE task_id=? ORDER BY id", (task_id,)).fetchall()
        return [self._row(("step", "tool", "args", "tier", "status", "result", "seconds"), r) for r in rows]

    def summary(self, task_id: int, limit: int = 12) -> str:
        """One line per action: what Angelic did and how it ended (for history and reports)."""
        acts = [a for a in self.actions(task_id) if a["tool"] not in ("step", "plan", "use_tools")]
        mark = {"ok": "done", "error": "failed", "cancelled": "cancelled", "timeout": "timed out",
                "denied": "not allowed", "refused": "refused"}
        lines = []
        skip = len(acts) - limit
        if skip > 0:
            lines.append(f"({skip} earlier actions)")
        for a in acts[-limit:]:
            try:
                args = json.loads(a["args"])
            except ValueError:
                args = {}
            brief = ", ".join(f"{k}={str(v)[:40]}" for k, v in list(args.items())[:3])
            lines.append(f"{mark.get(a['status'], a['status'])}: {a['tool']}({brief})")
        return "; ".join(lines)
