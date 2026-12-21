"""Long jobs: Junior's work notebook (data/tasks.json).

For anything big - a project to code, a long research job, organising thousands of files - Junior writes
down the goal and a plan, ticks steps off and notes its progress as it goes. Because that notebook is on
disk, nothing is lost when a work round ends, when a different AI model takes over, or when the laptop
restarts: Junior reads it and carries on from where it stopped.
"""
from __future__ import annotations

import json
import threading
import time

from .config import DATA
from .tools import tool

PATH = DATA / "tasks.json"
_lock = threading.Lock()


def _load() -> dict:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"active": None, "done": []}


def _save(book: dict):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(book, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(PATH)


def active() -> dict | None:
    with _lock:
        return _load().get("active")


def summary(t: dict | None = None, notes: int = 8) -> str:
    """The notebook page Junior reads before every step of a long job."""
    t = t if t is not None else active()
    if not t:
        return ""
    lines = [f"Goal: {t['goal']}", f"Started: {time.strftime('%d %b %H:%M', time.localtime(t['started']))}"]
    for i, s in enumerate(t.get("plan", []), 1):
        lines.append(f"  [{'x' if s['done'] else ' '}] {i}. {s['text']}")
    if t.get("notes"):
        lines.append("Progress notes (latest last):")
        lines += [f"  - {n}" for n in t["notes"][-notes:]]
    return "\n".join(lines)


@tool("task",
      "Your work notebook for long or multi-step jobs (it survives restarts and long sessions). start: write "
      "the `goal` and a `plan` (list of steps) before a big job. note: after each milestone, record what you did, "
      "where files are, what's next (`text`), and tick off `done_step` (number). finish: when the whole job is "
      "done, with a `text` summary. status: read the notebook. drop: abandon the job.",
      {"action": {"type": "string", "enum": ["start", "note", "finish", "status", "drop"]},
       "goal": {"type": "string"}, "plan": {"type": "array", "items": {"type": "string"}},
       "text": {"type": "string"}, "done_step": {"type": "integer"}},
      ["action"])
def task(ctx, action: str, goal: str = "", plan: list | None = None, text: str = "", done_step: int = 0):
    with _lock:
        book = _load()
        t = book.get("active")
        if action == "start":
            if not goal:
                return "Give the goal."
            if t:
                book.setdefault("done", []).append({**t, "status": "replaced", "ended": time.time()})
            t = {"goal": goal, "plan": [{"text": str(s), "done": False} for s in (plan or [])][:40],
                 "notes": [], "started": time.time()}
            book["active"] = t
            _save(book)
            return "Notebook started.\n" + summary(t)
        if action == "status":
            return summary(t) if t else "No long job in progress."
        if not t:
            return "No long job in progress (use start first)."
        if action == "note":
            if text:
                t["notes"].append(f"{time.strftime('%H:%M')} {text[:600]}")
                t["notes"] = t["notes"][-60:]
            if done_step and 1 <= done_step <= len(t["plan"]):
                t["plan"][done_step - 1]["done"] = True
            _save(book)
            left = [i + 1 for i, s in enumerate(t["plan"]) if not s["done"]]
            return f"Noted. Steps left: {left or 'none'}."
        if action in ("finish", "drop"):
            t.update(status="finished" if action == "finish" else "dropped", ended=time.time(), result=text[:1000])
            book.setdefault("done", []).append(t)
            book["done"] = book["done"][-30:]
            book["active"] = None
            _save(book)
            return "Job marked finished." if action == "finish" else "Job dropped."
    return f"Unknown action {action}."
