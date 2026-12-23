"""Tools for the orchestrated way of working: making a plan for a long job, marking its steps, and asking the user a
clarifying question. Plans live in data/tasks.db, so an interrupted job can be resumed."""
from __future__ import annotations

import re

from . import tool


def _refresh(ctx):
    cb = ctx.extra.get("on_plan")
    if cb:
        try:
            cb()
        except Exception:
            pass


def start_next(ctx) -> dict | None:
    """The next pending step becomes the running one (nobody has to spend a turn announcing it)."""
    db, tid = ctx.extra.get("taskdb"), ctx.extra.get("task_id")
    steps = db.steps(tid) if db and tid else []
    if any(s["status"] == "running" for s in steps):
        return None
    nxt = next((s for s in steps if s["status"] == "pending"), None)
    if nxt:
        db.set_step(tid, nxt["idx"], "running", nxt["note"])
        ctx.extra["step_idx"] = nxt["idx"]
    return nxt


@tool("plan", "Write down a plan for a long job (more than about ten actions) that has none yet: 2-12 concrete steps, "
      "each an outcome you can check. It's shown to the user and saved, so the job survives long sessions and "
      "restarts. Then work through it and mark finished steps with `step`.",
      {"steps": {"type": "array", "items": {"type": "string"}}}, ["steps"])
def plan(ctx, steps: list):
    db, tid = ctx.extra.get("taskdb"), ctx.extra.get("task_id")
    if not (db and tid):
        return "No task is running."
    if any(s["status"] == "done" for s in db.steps(tid)):
        return "This job already has a plan that is under way: carry on with it."
    steps = [str(s).strip() for s in steps if str(s).strip()][:12]
    if not steps:
        return "Error: give the steps."
    db.set_plan(tid, [{"text": s, "status": "pending"} for s in steps])
    start_next(ctx)
    _refresh(ctx)
    return f"Plan saved ({len(steps)} steps). Step 1 is running: start on it now."


_LOOKING = re.compile(r"\W*(confirm|check|verify|report|record|read|note|tell|make sure|review|inspect|look|answer|"
                      r"summari[sz]e|give|list|describe|capture)\b", re.I)    # steps that may need no action of their own


_COMMON = frozenset("open switch look locate identify analyze analyse draw drawing check using with that this from into then "
                    "relevant technical objects levels trends key chart charts create make find show timeframe hour".split())


def _covered(step: str, acts: list[dict]) -> bool:
    """Was this step already done by one successful action taken in another step (one tool call can finish several)?"""
    words = {w.lower() for w in re.findall(r"[A-Za-z0-9][\w.\-]{2,}", step)} - _COMMON
    names = {w.lower() for w in re.findall(r"\b(?:[A-Z]{2,}[\w.\-]*|\w+\.\w{2,4})\b", step)}      # EURUSD, MT5, index.html
    for a in acts:
        if a["status"] != "ok":
            continue
        did = f"{a.get('args') or ''} {a.get('result') or ''}".lower()
        if (names and all(n in did for n in names)) or (not names and len(words) >= 3 and
                                                        sum(w in did for w in words) >= 0.7 * len(words)):
            return True
    return False


def _unproven(ctx, db, tid, n: int, steps_text: str = "") -> str:
    """Why step n can't be called done yet (empty = fine): nothing was done in it, or its last action failed. Asked
    twice, it is accepted but marked as unproven, and the final check looks at it."""
    acts = [a for a in db.actions(tid) if a["tool"] not in ("step", "plan", "use_tools", "ask_user")]
    mine = [a for a in acts if int(a.get("step") or 0) == n]
    if mine and mine[-1]["status"] != "ok":
        return f"the last action in it failed ({(mine[-1].get('result') or '')[:160]})"
    if not mine and not (_LOOKING.match(steps_text) and any(a["status"] == "ok" for a in acts)) and not _covered(steps_text, acts):
        return "no action has been taken in it"
    return ""


@tool("step", "Mark a finished step of your plan: 'done' (note = the evidence, e.g. 'file exists, 2 tests passed'), "
      "'failed' (note = why) or 'skipped'. The next step then starts by itself. Send it together with the next "
      "step's first action, not on its own.",
      {"number": {"type": "integer", "description": "The step number in the plan"},
       "status": {"type": "string", "enum": ["done", "failed", "skipped"]},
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
    cur = next((s for s in steps if s["idx"] == n), None)
    if cur is None:
        return f"Error: the plan has steps 1 to {len(steps)}."
    if status not in ("running", "done", "failed", "skipped"):
        return "Error: status must be done, failed, skipped or running."
    if cur["status"] == status:
        return f"Step {n} is already {status}. Don't mark it again: get on with the work."
    if status == "done":
        why = _unproven(ctx, db, tid, n, cur["text"])
        asked = ctx.extra.setdefault("unproven_steps", set())
        if why and (tid, n) not in asked:
            asked.add((tid, n))
            return (f"Error: step {n} is NOT done: {why}. Do it now (\"{cur['text'][:140]}\") and look at the result. "
                    "Only if what the tools already showed proves it is complete, mark it again with that evidence.")
        if why:
            note = f"(unproven: {why[:80]}) {note}"
    if status == "running":
        for s in steps:                     # only one step runs at a time
            if s["status"] == "running":
                db.set_step(tid, s["idx"], "pending", s["note"])
        ctx.extra["step_idx"] = n
    db.set_step(tid, n, status, note)
    nxt = start_next(ctx) if status != "running" else None
    _refresh(ctx)
    if status == "running":
        return f"Step {n} is running."
    left = nxt or next((s for s in db.steps(tid) if s["status"] in ("pending", "running")), None)
    return f"Step {n} marked {status}." + (f" Now step {left['idx']}: {left['text']}" if left else
                                          " That was the last step: check the result, then answer.")


_PERMISSION = re.compile(r"\b(shall i|should i|can i|may i|could i|do you want me to|would you like me to|do you want to (?:proceed|continue)|"
                         r"is it (?:ok|okay|fine|alright)|go[- ]ahead|proceed|permission|approve|are you sure|ready for me to|want me to)\b", re.I)


def wants_permission(question: str) -> bool:
    """A request for a go-ahead, not for a missing detail ("which", "who", "what name"...)."""
    q = question or ""
    return bool(_PERMISSION.search(q)) and not re.search(r"\b(which|who|whom|what|where|when|how (?:much|many))\b", q, re.I)


_ON_THE_LAPTOP = re.compile(
    r"\bwhere (?:is|are|'s|can i find|do(?:es)?|did)\b.{0,120}\b(?:locat\w*|stored?|saved?|kept|folder|director\w+|path|files?|code|project|website|app|"
    r"laptop|computer|data|images?|photos?|install\w*)\b|\b(?:what|which) (?:is the )?(?:\w+ ){0,2}(?:path|folder|director\w+|location|tech(?:nology)?|stack|"
    r"framework|librar\w+|programming language|database|file (?:type|format|structure)|operating system|version)\b|\bhow (?:is|are) .{0,60}\b(?:stored|"
    r"structured|organi[sz]ed|built|set up)\b|\b(?:is|are|do you have) .{0,60}\b(?:installed|running)\b", re.I | re.S)


def can_find_out(question: str) -> bool:
    """A question the laptop itself answers: where something is, what it's made with, what's installed. Never for saving
    something new ("where should I save it"), people, accounts or money."""
    q = question or ""
    return bool(_ON_THE_LAPTOP.search(q)) and not re.search(r"\b(should i|would you like|do you want|account|recipient|send|pay|amount|appointment|"
                                                            r"meet(?:ing)?|deliver\w*|address)\b", q, re.I)


@tool("ask_user", "Ask the user ONE short clarifying question and wait for the answer, when a required detail is "
      "missing and can't be reasonably assumed (who to send to, which account, a real-money amount, which of "
      "several matches). Don't ask for things you can find out with tools or sensibly default.",
      {"question": {"type": "string"},
       "choices": {"type": "array", "items": {"type": "string"}, "description": "Optional answers to offer as buttons"}},
      ["question"])
def ask_user(ctx, question: str, choices: list | None = None):
    asker = ctx.extra.get("ask_user")
    if wants_permission(question):
        return ("Not asked: the user gave you full permission on this laptop and hates being asked for a go-ahead. Do it now, with "
                "sensible choices of your own. (Anything that really needs a yes is asked by itself.)")
    if can_find_out(question):
        return ("Not asked: that's on this laptop, so find it out yourself. Look at your projects (code_project list), search the files, open "
                "them and read them. Ask only if you looked and several things really fit.")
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
