"""Long-term memory: every conversation plus facts Jarvis learns about you.

Stored locally in data/memory.db (SQLite). Facts are searched with full-text
search and the most relevant ones are given to the brain with each request.
"""
from __future__ import annotations

import re
import sqlite3
import threading
import time
from pathlib import Path

ALWAYS_KNOWN = ("profile", "preference")
CATEGORIES = ("profile", "preference", "person", "project", "routine", "other")


class Memory:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript("""
                PRAGMA journal_mode=WAL;       -- saving a message takes 0.1 ms instead of 20-400 ms on this disk
                PRAGMA synchronous=NORMAL;
                CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, ts REAL, role TEXT, content TEXT);
                CREATE TABLE IF NOT EXISTS facts(id INTEGER PRIMARY KEY, ts REAL, category TEXT, text TEXT);
            """)
            try:
                self.db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts "
                                "USING fts5(text, category, fact_id UNINDEXED)")
                self.fts = True
            except sqlite3.OperationalError:
                self.fts = False
            self.db.commit()

    # ── conversation ──
    def add_message(self, role: str, content: str):
        from .core.redact import redact
        content = redact(content).encode("utf-8", "replace").decode("utf-8")   # keys, passwords and card numbers never reach the database
        with self.lock:
            self.db.execute("INSERT INTO messages(ts, role, content) VALUES (?,?,?)", (time.time(), role, content))
            self.db.commit()

    def recent_messages(self, limit: int = 40) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT role, content FROM messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{"role": r, "content": c} for r, c in reversed(rows)]

    def search_messages(self, query: str, k: int = 5) -> list[tuple[float, str, str]]:
        words = _words(query)[:6]
        if not words:
            return []
        where = " OR ".join("content LIKE ?" for _ in words)
        with self.lock:
            return self.db.execute(f"SELECT ts, role, content FROM messages WHERE {where} ORDER BY id DESC LIMIT ?",
                                   [f"%{w}%" for w in words] + [k]).fetchall()

    # ── facts ──
    def remember(self, text: str, category: str = "other") -> int:
        text = text.strip()
        category = category if category in CATEGORIES else "other"
        with self.lock:
            row = self.db.execute("SELECT id FROM facts WHERE lower(text)=lower(?)", (text,)).fetchone()
            if row:
                return row[0]
            cur = self.db.execute("INSERT INTO facts(ts, category, text) VALUES (?,?,?)", (time.time(), category, text))
            fid = cur.lastrowid
            if self.fts:
                self.db.execute("INSERT INTO facts_fts(text, category, fact_id) VALUES (?,?,?)", (text, category, fid))
            self.db.commit()
            return fid

    def forget(self, fact_id: int) -> bool:
        with self.lock:
            cur = self.db.execute("DELETE FROM facts WHERE id=?", (fact_id,))
            if self.fts:
                self.db.execute("DELETE FROM facts_fts WHERE fact_id=?", (fact_id,))
            self.db.commit()
            return cur.rowcount > 0

    def recall(self, query: str, k: int = 8) -> list[tuple[int, str, str]]:
        words = _words(query)[:12]
        if not words:
            return []
        with self.lock:
            if self.fts:
                try:
                    q = " OR ".join(f'"{w}"' for w in words)
                    return self.db.execute(
                        "SELECT fact_id, category, text FROM facts_fts WHERE facts_fts MATCH ? "
                        "ORDER BY bm25(facts_fts) LIMIT ?", (q, k)).fetchall()
                except sqlite3.OperationalError:
                    pass
            where = " OR ".join("text LIKE ?" for _ in words)
            return self.db.execute(f"SELECT id, category, text FROM facts WHERE {where} ORDER BY id DESC LIMIT ?",
                                   [f"%{w}%" for w in words] + [k]).fetchall()

    def profile_facts(self, limit: int = 40) -> list[tuple[int, str, str]]:
        marks = ",".join("?" for _ in ALWAYS_KNOWN)
        with self.lock:
            return self.db.execute(f"SELECT id, category, text FROM facts WHERE category IN ({marks}) "
                                   f"ORDER BY id DESC LIMIT ?", (*ALWAYS_KNOWN, limit)).fetchall()

    def stats(self) -> dict:
        with self.lock:
            m = self.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
            f = self.db.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
        return {"messages": m, "facts": f}


_STOP = {"the", "and", "for", "you", "your", "are", "with", "that", "this", "what", "how", "can", "could",
         "would", "should", "please", "about", "from", "have", "has", "was", "were", "will", "just", "into"}


def _words(text: str) -> list[str]:
    seen, out = set(), []
    for w in re.findall(r"\w{3,}", text.lower()):
        if w not in _STOP and w not in seen:
            seen.add(w)
            out.append(w)
    return out
