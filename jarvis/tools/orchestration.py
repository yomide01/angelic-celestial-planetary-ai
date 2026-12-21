"""Tools for the orchestrated way of working: marking plan steps, and asking the user a clarifying question."""
from __future__ import annotations

from . import tool


def _refresh(ctx):
    cb = ctx.extra.get("on_plan")
    if cb:
        try:
            cb()
        except Exception:
            pass


@tool("step", "Mark progress on your plan for this request: status 'running' when you start a step, then 'done' "
      "(note = the evidence, e.g. 'file exists, 2 tests passed') or 'failed' (note = why). Only when a plan was given.",
      {"number": {"type": "integer", "description": "The step number in the plan"},
       "status": {"type": "string", "enum": ["running", "done", "failed", "skipped"]},
       "note": {"type": "string", "description": "Short evidence or reason"}}, ["number", "status"])
def step(ctx, number: int, status: str, note: str = ""):
    db, tid = ctx.extra.get("taskdb"), ctx.extra.get("task_id")
    steps = db.steps(tid) if db and tid else []
    if not steps:
        return "There's no plan for this request; just carry on."
    try:
        n = int(number)
    except (TypeError, ValueError):
        return "Error: number must be a step number."
    if not any(s["idx"] == n for s in steps):
        return f"Error: the plan has steps 1 to {len(steps)}."
    if status not in ("running", "done", "failed", "skipped"):
        return "Error: status must be running, done, failed or skipped."
    cur = next(s for s in steps if s["idx"] == n)
    if cur["status"] == status:
        return f"Step {n} is already {status}. Don't mark it again: get on with the work."
    db.set_step(tid, n, status, note)
    if status == "running":
        ctx.extra["step_idx"] = n
    _refresh(ctx)
    nxt = next((s for s in db.steps(tid) if s["status"] in ("pending", "running") and s["idx"] != n), None)
    if status == "running":
        return f"Step {n} is running."
    return f"Step {n} marked {status}." + (f" Next: step {nxt['idx']}: {nxt['text']}" if nxt else
                                          " That was the last step: check the result, then answer.")


@tool("ask_user", "Ask the user ONE short clarifying question and wait for the answer, when a required detail is "
      "missing and can't be reasonably assumed (who to send to, which account, a real-money amount, which of "
      "several matches). Don't ask for things you can find out with tools or sensibly default.",
      {"question": {"type": "string"},
       "choices": {"type": "array", "items": {"type": "string"}, "description": "Optional answers to offer as buttons"}},
      ["question"])
def ask_user(ctx, question: str, choices: list | None = None):
    asker = ctx.extra.get("ask_user")
    if asker is None:
        return "There's no one to ask right now: choose a sensible default, and tell the user which you chose."
    db, tid = ctx.extra.get("taskdb"), ctx.extra.get("task_id")
    if db and tid:
        db.set_task(tid, status="waiting_user")
    _refresh(ctx)
    try:
        answer = asker(str(question)[:400], [str(c)[:80] for c in (choices or [])][:6])
    finally:
        if db and tid:
            db.set_task(tid, status="running")
        _refresh(ctx)
    if answer is None:
        return "Stopped: the user cancelled while the question was open."
    if not answer.strip():
        return ("No answer came. Choose a sensible default, carry on, and tell the user which you chose (they can "
                "correct it).")
    return f"The user answered: {answer.strip()}"
