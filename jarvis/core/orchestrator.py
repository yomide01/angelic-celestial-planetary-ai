"""The orchestrator: plan -> execute -> verify, with clarifying questions and resume after a restart.

How a request flows (agent.py runs the executor loop; this module holds the other roles):
  1. needs_plan() decides if the request is multi-step. Simple requests ("open Spotify") skip planning.
  2. make_plan() asks the best PLANNER model for 2-7 concrete steps, each with a "done when" check, or for one
     clarifying question when a required detail is missing. The plan is stored (tasks.db) and shown in the panel.
  3. The EXECUTOR (or CODER for coding work) works through the steps with tools, marking each with `step`.
  4. verify() asks a VERIFIER model - preferably a different model than the one that did the work - whether
     the recorded actions really achieve the request. If not, the executor gets one more round to fix the
     gaps; then the result is reported per step, honestly.
  5. If Junior restarts mid-task, the task is marked interrupted; "continue" resumes it from the database
     (plan, step states and the actions already done).
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field

log = logging.getLogger("junior.orchestrator")

CONTINUE = re.compile(r"^\W*(?:(?:please|junior|ok(?:ay)?|yes|yeah)\W+)*(?:"
                      r"(?:continue|carry on|keep going|resume|go on|finish it|pick (?:it|that) up(?: where .*)?)"
                      r"(?:\s+(?:with\s+)?(?:it|that|this|the|your|my|last|previous|unfinished|same|task|job|work|"
                      r"from|where|you|we|i|left|stopped|off|now|please|junior))*|"
                      r"finish (?:the|that|your) (?:task|job|work))\W*$", re.I)
_STEPS = re.compile(r"(^|\n)\s*(\d+[.)]|[-*\u2022])\s+\S", re.M)
_SEQ = re.compile(r"\b(then|after that|afterwards|next,|finally|once (that'?s|it'?s|you'?re) done|"
                  r"step by step|make a plan|plan (it|this) out)\b", re.I)
_BUILD = re.compile(r"\b(build|create|make|write|develop|set up|scaffold|implement)\b.{0,60}\b(app|application|"
                    r"project|script|website|site|program|game|api|bot|tool|extension|dashboard|server)\b", re.I)
_RESEARCH = re.compile(r"\b(research|compare|investigate|find out|look into|analy[sz]e)\b.{0,120}\b(report|summary|"
                       r"table|document|doc|write.?up|list|spreadsheet|recommend)", re.I)
_VERBS = re.compile(r"\b(open|create|write|send|download|install|move|copy|rename|delete|search|find|save|"
                    r"close|book|fill|upload|summari[sz]e|email|schedule|set|change|run|test|fix|commit|draw|"
                    r"analy[sz]e|take|read|reply|share|export|convert|organi[sz]e|clean)\b", re.I)


@dataclass
class Plan:
    steps: list[dict] = field(default_factory=list)
    clarify: str = ""
    brain: str = ""


@dataclass
class Verdict:
    ok: bool = True
    problems: str = ""
    steps: list[dict] = field(default_factory=list)
    brain: str = ""
    checked: bool = False     # False when no verifier could answer (then nothing is claimed either way)


def needs_plan(text: str, groups: set[str] | frozenset = frozenset()) -> bool:
    """Multi-step requests get a plan; quick commands and questions don't (planning costs a model call)."""
    t = (text or "").strip()
    words = len(t.split())
    if words < 7:
        return False
    if len(_STEPS.findall(t)) >= 2 or _SEQ.search(t):
        return True
    if _BUILD.search(t) or _RESEARCH.search(t):
        return True
    verbs = {m.lower() for m in _VERBS.findall(t)}
    return len(verbs) >= 3 and words >= 12


def _json_from(text: str) -> dict | None:
    """The first JSON object in a model's reply (models sometimes wrap it in prose or code fences)."""
    if not text:
        return None
    text = re.sub(r"```(?:json)?", "", text)
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            c = text[i]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    try:
                        v = json.loads(text[start:i + 1])
                        if isinstance(v, dict):
                            return v
                    except ValueError:
                        break
        start = text.find("{", start + 1)
    return None


PLANNER = """You are the planning part of {name}, an assistant that controls a Windows laptop with tools.
Turn the user's request into a short plan of concrete steps that the tools can carry out.

Tools available: {tools}
{context}
Reply with ONLY a JSON object, no prose:
{{"clarify": null, "steps": [{{"text": "what to do", "done_when": "how to check it is really done"}}]}}

Rules:
- 2 to 7 steps, in order. Each step is an outcome ("Create the project folder with a virtual environment"),
  not a tool name. done_when must be observable (a file exists, a command printed X, the page shows Y).
- The last step is always checking the whole result.
- Use sensible defaults for unstated details (file names, locations, styling). Only if a REQUIRED detail is
  missing and can't be reasonably assumed (who to send it to, which of several accounts, a real-money amount),
  put ONE short question in "clarify" and leave "steps" empty."""

VERIFIER = """You check another agent's work on a Windows laptop. Judge ONLY from the evidence below
(the actions it really took and what they returned), not from what it claims in its reply.

Request: {request}

Plan:
{plan}

Actions taken (tool -> status -> result):
{actions}

Its final reply to the user:
{answer}

Reply with ONLY a JSON object:
{{"ok": true or false, "steps": [{{"idx": 1, "status": "done" or "failed" or "skipped"}}], "problems": ""}}
- ok = true only if the evidence shows the request was achieved. Reading/answering requests are ok when the
  reply answers the question from tool results.
- If not ok, "problems" says concretely what is missing or wrong, so it can be fixed (one or two sentences).
- If the reply claims something the actions don't show, that is a problem.
- If there's no plan, return "steps": []."""


def _tool_names(schemas: list[dict], limit: int = 70) -> str:
    names = [s["function"]["name"] for s in schemas][:limit]
    return ", ".join(names)


def make_plan(router, request: str, schemas: list[dict], context: str = "", name: str = "Junior",
              cancel=None) -> Plan:
    msgs = [{"role": "system", "content": PLANNER.format(name=name, tools=_tool_names(schemas),
                                                         context=("Context:\n" + context + "\n") if context else "")},
            {"role": "user", "content": request}]
    try:
        brain, resp = router.complete(lambda b: msgs, role="planner", max_tokens=1500, cancel=cancel)
    except Exception as e:
        log.info("planning skipped: %s", e)
        return Plan()
    data = _json_from(resp.choices[0].message.content or "") or {}
    steps = []
    for s in (data.get("steps") or [])[:8]:
        if isinstance(s, dict) and str(s.get("text", "")).strip():
            steps.append({"text": str(s["text"]).strip()[:300], "done_when": str(s.get("done_when") or "").strip()[:200],
                          "status": "pending"})
        elif isinstance(s, str) and s.strip():
            steps.append({"text": s.strip()[:300], "done_when": "", "status": "pending"})
    clarify = data.get("clarify")
    clarify = str(clarify).strip() if clarify and str(clarify).strip().lower() not in ("null", "none") else ""
    log.info("plan by %s: %d steps%s", brain.model, len(steps), f", asks: {clarify}" if clarify else "")
    return Plan(steps=steps, clarify=clarify[:300], brain=brain.model or "")


def plan_text(steps: list[dict]) -> str:
    marks = {"done": "[x]", "failed": "[!]", "running": "[>]", "skipped": "[-]"}
    out = []
    for s in steps:
        line = f"{marks.get(s.get('status'), '[ ]')} {s.get('idx', '?')}. {s['text']}"
        if s.get("done_when"):
            line += f"  (done when: {s['done_when']})"
        if s.get("note"):
            line += f"  - {s['note']}"
        out.append(line)
    return "\n".join(out)


def executor_brief(steps: list[dict]) -> str:
    return ("[Your plan for this request (the user can see it). Work through it in order; the running step is marked "
            "[>]. When a step is finished, call `step` with its number, \"done\" and a short note of the evidence (or "
            "\"failed\" and why) IN THE SAME reply as the next step's first action: several tool calls at once are "
            "fine and faster. Don't skip the checks.]\n" + plan_text(steps))


def verify(router, request: str, steps: list[dict], actions: list[dict], answer: str, exclude_model: str = "",
           cancel=None) -> Verdict:
    lines = []
    for a in actions[-25:]:
        res = (a.get("result") or "").replace("\n", " ")
        lines.append(f"- {a['tool']} {a.get('args', '')[:160]} -> {a['status']} -> {res[:300]}")
    prompt = VERIFIER.format(request=request[:1500], plan=plan_text(steps) if steps else "(no plan)",
                             actions="\n".join(lines) or "(none)", answer=answer[:1500])
    msgs = [{"role": "user", "content": prompt}]
    try:
        brain, resp = router.complete(lambda b: msgs, role="verifier", max_tokens=800, cancel=cancel,
                                      prefer_not=frozenset({exclude_model}) if exclude_model else frozenset())
    except Exception as e:
        log.info("verification skipped: %s", e)
        return Verdict()
    data = _json_from(resp.choices[0].message.content or "")
    if not data or "ok" not in data:
        log.info("verifier %s gave no usable verdict", brain.model)
        return Verdict(brain=brain.model or "")
    ok = data.get("ok") in (True, "true", "True", "yes")
    st = [s for s in (data.get("steps") or []) if isinstance(s, dict) and "idx" in s]
    log.info("verified by %s: %s %s", brain.model, "ok" if ok else "NOT ok", (data.get("problems") or "")[:200])
    return Verdict(ok=ok, problems=str(data.get("problems") or "")[:600], steps=st, brain=brain.model or "",
                   checked=True)


def should_verify(steps: list[dict], actions: list[dict]) -> bool:
    """Verify planned tasks, and unplanned ones that changed things in several steps."""
    if steps:
        return any(a.get("tool") not in ("step", "plan", "ask_user", "use_tools") for a in actions)
    changes = [a for a in actions if a.get("tier") not in ("read", "") and a.get("status") == "ok"]
    return len(changes) >= 3


SOURCE_EXT = {".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".java", ".cs", ".go", ".rs", ".c",
              ".cpp", ".h", ".hpp", ".kt", ".php", ".rb", ".swift"}


def code_unchecked(actions: list[dict]) -> list[str]:
    """Projects whose source code this task changed after their last passing code_check (empty = all checked).
    Only code inside a coding project counts (Documents\\Code\\<project>), not scripts written elsewhere."""
    from ..tools.coding import CODE
    root = os.path.normcase(str(CODE))
    dirty: dict[str, str] = {}
    for a in actions:
        try:
            args = json.loads(a.get("args") or "{}")
        except ValueError:
            continue
        if a["tool"] == "code_agent" and a["status"] == "ok":
            # the coding agent changed the project: Junior still checks it independently before "done"
            proj = os.path.normcase(os.path.abspath(os.path.join(str(CODE), str(args.get("project") or ""))))
            if proj.startswith(root + os.sep):
                name = proj[len(root) + 1:].split(os.sep)[0]
                dirty[name.lower()] = name
            continue
        if a["tool"] in ("write_file", "ide") and a["status"] == "ok":
            path = str(args.get("path") or args.get("file") or "")
            if a["tool"] == "ide" and args.get("action") != "edit":
                continue
            full = os.path.normcase(os.path.abspath(os.path.expanduser(path))) if path else ""
            if full.startswith(root + os.sep) and os.path.splitext(full)[1] in SOURCE_EXT:
                name = full[len(root) + 1:].split(os.sep)[0]
                dirty[name.lower()] = name
        elif a["tool"] == "code_check" and a["status"] == "ok" and (a.get("result") or "").startswith("PASS"):
            proj = os.path.normcase(os.path.abspath(os.path.join(str(CODE), str(args.get("project") or ""))))
            name = proj[len(root) + 1:].split(os.sep)[0] if proj.startswith(root + os.sep) else ""
            dirty.pop(name.lower(), None)
    return list(dirty.values())


def _act_label(a: dict) -> str:
    try:
        args = json.loads(a.get("args") or "{}")
    except ValueError:
        args = {}
    key = next((str(args[k]) for k in ("path", "name", "command", "url", "target", "query", "package", "window")
                if args.get(k)), "")
    act = args.get("action")
    return " ".join(x for x in (a["tool"], str(act) if act else "", key[:70]) if x)


def stop_report(db, task_id: int | None) -> str:
    """After "stop": what was finished, what was cut off midway, and what never started - so neither the user
    nor a later "carry on" mistakes an abandoned action for a done one."""
    if not task_id:
        return "Okay, I stopped."
    acts = [a for a in db.actions(task_id) if a["tool"] not in ("step", "plan", "ask_user", "use_tools")]
    done = [_act_label(a) for a in acts if a["status"] == "ok"]
    cut = [_act_label(a) for a in acts if a["status"] in ("cancelled", "timeout")]
    failed = [_act_label(a) for a in acts if a["status"] == "error"]
    pending = [s for s in db.steps(task_id) if s.get("status") in ("pending", "running")]
    parts = ["Okay, I stopped."]
    if done:
        parts.append("Finished before you stopped me: " + "; ".join(done[-8:]) + ".")
    if cut:
        parts.append("Cut off midway (not finished, may be partly done): " + "; ".join(cut) + ".")
    if failed:
        parts.append("Tried but failed: " + "; ".join(failed[-4:]) + ".")
    if pending:
        parts.append("Not done: " + "; ".join(f"step {s['idx']} ({s['text'][:60]})" for s in pending[:6]) + ".")
    if len(parts) == 1:
        parts.append("Nothing had been done yet.")
    return " ".join(parts)


def resume_brief(db, task: dict) -> str:
    """What an interrupted task had done, so the executor picks up where it stopped."""
    steps = db.steps(task["id"])
    lines = [f"[Resuming an interrupted task. The original request was: \"{task['request'][:1500]}\""]
    if steps:
        lines.append("Plan and progress so far:\n" + plan_text(steps))
    acts = [a for a in db.actions(task["id"]) if a["tool"] not in ("step", "plan", "use_tools")]
    if acts:
        lines.append("Actions already completed before the interruption - their effects are real, DON'T repeat "
                     "them:")
        for a in acts[-25:]:
            try:
                args = json.loads(a["args"])
            except ValueError:
                args = {}
            key = {k: v for k, v in args.items() if k in ("path", "command", "url", "name", "action", "target",
                                                          "query", "package", "src", "dest")}
            res = (a.get("result") or "").replace("\n", " ")[:140]
            lines.append(f"- {a['status']}: {a['tool']} {json.dumps(key, ensure_ascii=False)[:260]} -> {res}")
    lines.append("Do only what is still missing (check the current state first if unsure), then answer.]")
    return "\n".join(lines)
