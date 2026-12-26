"""The orchestrator: plan -> execute -> verify, with clarifying questions and resume after a restart.

How a request flows (agent.py runs the executor loop; this module holds the other roles):
  1. needs_plan() decides if the request is multi-step. Simple requests ("open Spotify") skip planning.
  2. make_plan() asks the best PLANNER model for 2-7 concrete steps, each with a "done when" check, or for one
     clarifying question when a required detail is missing. The plan is stored (tasks.db) and shown in the panel.
  3. The EXECUTOR (or CODER for coding work) works through the steps with tools, marking each with `step`.
  4. verify() asks a VERIFIER model - preferably a different model than the one that did the work - whether
     the recorded actions really achieve the request. If not, the executor gets one more round to fix the
     gaps; then the result is reported per step, honestly.
  5. If Angelic restarts mid-task, the task is marked interrupted; "continue" resumes it from the database
     (plan, step states and the actions already done).
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field

from .. import wishes
from ..util import truncate

log = logging.getLogger("angelic.orchestrator")

CONTINUE = re.compile(r"^\W*(?:(?:please|angelic|ok(?:ay)?|yes|yeah)\W+)*(?:"
                      r"(?:continue|carry on|keep going|resume|go on|finish it|pick (?:it|that) up(?: where .*)?)"
                      r"(?:\s+(?:with\s+)?(?:it|that|this|the|your|my|last|previous|unfinished|same|task|job|work|"
                      r"from|where|you|we|i|left|stopped|off|now|please|angelic))*|"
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


TEAM = re.compile(r"\b(?:your|the|a|some|several|\d|two|three|four|five) (?:team|swarm|(?:sub ?-?)?agents?|workers?|helpers?)\b|\bsub-?agents?\b|\bswarm\b", re.I)


# "How many files are in Downloads, and which are the biggest? Then tell me the free space": only questions, however many. Looking
# up and answering is all there is to it (as a plan of six steps it took 50 s and three models on 2026-12-26).
_ASKS = re.compile(r"^\W*(?:(?:hey|ok(?:ay)?|so|and|please|angelic|sir)\W+)*(?:how|what(?:'?s)?|which|who(?:'?s)?|when|where(?:'?s)?|why|is|are|am|was|were|do|does|did|has|have|"
                   r"(?:can|could|will) you (?:please )?(?:tell|show|say)|tell me|let me know|show me (?:how|what|which|where))\b", re.I)
_DOES = re.compile(r"\b(?:open|create|write|send|download|install|uninstall|move|copy|rename|delete|remove|save|close|book|fill|upload|email|schedule|remind|draw|fix|commit|push|"
                   r"reply|share|export|convert|organi[sz]e|clean|build|make|edit|change|turn|switch|start|stop|run|play|put|add|type|click|go to|post|order|buy|report|document|"
                   r"spreadsheet|research|investigate|compare)\b", re.I)


def only_asks(text: str) -> bool:
    return bool(_ASKS.match(text or "")) and not _DOES.search(text) and len(text.split()) <= 60


def needs_plan(text: str, groups: set[str] | frozenset = frozenset()) -> bool:
    """Multi-step requests get a plan; quick commands and questions don't (planning costs a model call)."""
    t = (text or "").strip()
    words = len(t.split())
    if words < 7:
        return False
    if only_asks(t):
        return False
    if TEAM.search(t) and not _BUILD.search(t):
        return False             # you said who does it and how: the jobs are the plan
    if len(_STEPS.findall(t)) >= 2 or _BUILD.search(t) or _RESEARCH.search(t):
        return True
    verbs = {m.lower() for m in _VERBS.findall(t)}
    if _SEQ.search(t):           # one "then" in a short request ("open Notepad then type hello") needs no planner, ticks and checker
        return words > 14 or len(verbs) > 2 or len(_SEQ.findall(t)) > 1 or bool(re.search(r"\bplan\b|step by step", t, re.I))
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
- Only what was asked for. Never add a file, a summary document, a picture on the screen or anything else nobody asked for, not even to have
  something to check: for a question or a report, done_when is "a tool showed it", and the answer itself goes in the reply.
- When something was made or changed, the last step is checking the result. After only looking things up there is no checking step.
- Use sensible defaults for unstated details (file names, locations, styling). Only if a REQUIRED detail is
  missing and can't be reasonably assumed (who to send it to, which of several accounts, a real-money amount),
  put ONE short question in "clarify" and leave "steps" empty. Never ask for permission or a go-ahead: the user has
  given full authority over the laptop. Never ask what the tools can find out: where a project, file or app is, what it is
  built with, what is installed. Finding that out is step 1."""

VERIFIER = """You check another agent's work on a Windows laptop. Judge ONLY from the evidence below
(the actions it really took and what they returned), not from what it claims in its reply.

Request: {request}

Plan:
{plan}

Actions taken (tool -> status -> result):
{actions}

What the apps it worked in really show NOW (read from the screen by the system, not by the agent - this outweighs
any claim; a claimed result that isn't visible here was not achieved, unless that app was meant to be closed):
{state}

Its final reply to the user:
{answer}

Reply with ONLY a JSON object:
{{"ok": true or false, "steps": [{{"idx": 1, "status": "done" or "failed" or "skipped"}}], "problems": ""}}
- ok = true only if the evidence shows the request was achieved. Reading/answering requests are ok when the
  reply answers the question from tool results.
- If not ok, "problems" says concretely what is missing or wrong, so it can be fixed (one or two sentences).
- If the reply claims something the actions don't show, that is a problem. But a result marked "[shortened for you only...]" was
  complete for the agent: that you can't see the rest of it is never a problem.
- If the request says HOW to do it (right-click, by hand, in a certain app) and it was done another way, that is a
  problem unless the reply openly says so.
- Every condition in the request counts ("without...", "don't...", "only...", "quietly"). A result that shows the opposite (asked for no
  noise, and the tool says it will sound an alarm) is a problem, also when the reply says all is as asked.
- If there's no plan, return "steps": []."""


def _tool_names(schemas: list[dict], limit: int = 70) -> str:
    names = [s["function"]["name"] for s in schemas][:limit]
    return ", ".join(names)


def make_plan(router, request: str, schemas: list[dict], context: str = "", name: str = "Angelic",
              cancel=None, again: bool = False) -> Plan:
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
    if clarify:
        from ..tools.orchestration import can_find_out, wants_permission
        if wants_permission(clarify) or can_find_out(clarify):
            log.info("question not passed on: %s", clarify[:200])
            clarify = ""
            if not steps and not again:
                return make_plan(router, request + "\n(Don't ask anything: find out what's missing yourself with the tools, as step 1.)", schemas,
                                 context, name, cancel, again=True)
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
    return ("[Your plan for this request (the user can see it), as it stood when you took over. Work through it in order; the "
            "running step was marked [>], and the results of `step` say where you are since. When a step is finished, call `step` "
            "(number, \"done\", a short note of the evidence, or \"failed\" and "
            "why) TOGETHER with the next step's first action, in the same reply. Never spend a reply on `step` alone: the "
            "action matters, the marking is only for the display. When everything is done and checked, mark the last step with "
            "`answer` = your final reply to the user. Don't skip the checks.]\n" + plan_text(steps))


def final_state(actions: list[dict], limit: int = 900) -> str:
    """What the windows this task worked in show at the end: proof of the result, whatever a model claims."""
    from ..env import computer as pc
    from ..env import desktop
    names: list[str] = []
    for a in actions:
        if a["tool"] not in ("computer", "ui_act", "ui_tree", "open_app", "windows"):
            continue
        try:
            args = json.loads(a.get("args") or "{}")
        except ValueError:
            continue
        n = str(args.get("window") or (args.get("name") if a["tool"] == "open_app" else "") or "").strip()
        if n and n.lower() not in [x.lower() for x in names]:
            names.append(n)
    page = _browser_now() if any(a["tool"] == "browser" for a in actions) else ""
    if not names:
        return page
    out, seen = [page] if page else [], set()
    try:
        out.append("Open windows, front first: " + "; ".join(w.brief() for w in desktop.windows()[:10]))
    except Exception:
        pass
    for n in names[-5:]:
        try:
            w = desktop.find_window(n)
            if w.hwnd in seen:
                continue
            seen.add(w.hwnd)
            text = desktop.text_of(w, limit * 3) if w.process.lower() not in desktop.TRADING_EXES else ""
            keep = [x for x in dict.fromkeys(re.split(r"[\r\n]+", text)) if x.strip()]
            shows = [x for x in keep if re.search(r"display|:|\d{2,}", x)]            # results and contents first
            doc = desktop.document_state(w.hwnd) if w.process.lower() not in desktop.TRADING_EXES else ""
            first = pc._state.get("first", {}).get(w.hwnd, "")
            if first and first != doc:
                out.append(f"[{w.title[:60]}] BEFORE the work: {first}\n  Anything that was there before and is gone or "
                           "changed now WITHOUT the request asking for it is damage: then ok = false.")
            out.append(f"[{w.title[:60]}] shows: " + (doc + "\n" if doc else "") +
                       truncate(" | ".join(dict.fromkeys(shows + keep)), limit))
        except Exception as e:
            out.append(f"[{n[:40]}]: {str(e)[:80]}")
    return "\n".join(out)


def _browser_now() -> str:
    """Where Angelic's browser really is at the end: the address settles claims like "it took me to ..."."""
    try:
        from ..browser_pane import current_browser
        b = current_browser()
        if b is None:
            return ""
        i = b.js("({u: location.href, t: document.title, x: document.body ? document.body.innerText.slice(0, 700) : ''})") or {}
        return (f"Angelic's browser is at: {i.get('u')}\n  title: {i.get('t')}\n  page text: "
                + truncate(re.sub(r"\s+", " ", i.get("x") or ""), 600))
    except Exception as e:
        log.debug("browser state: %s", e)
        return ""


def _last_look(actions: list[dict]) -> bytes | None:
    """A plain picture of the window the task worked in - also when something else is in front of it by now."""
    if not any(a["tool"] in ("computer", "ui_act") and a["status"] == "ok" and a.get("tier") != "read" for a in actions):
        return None
    try:
        import io

        from ..env import computer as pc
        from ..env import ocr
        target = pc._state.get("target")
        img = pc.picture_of(target[0]) if target else None
        if img is None:
            if target and not pc.in_target():
                return None                  # a picture of some other window would only mislead
            img = ocr.grab()[0]
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=80)
        return buf.getvalue()
    except Exception as e:
        log.debug("no last look: %s", e)
        return None


_HAND = {"right-click": (r"\bright[- ]?click(?:ing|ed|s)?\b", ("right_click",)),
         "click": (r"\bclick(?:ing|ed|s)?\b", ("click", "double_click", "right_click")),
         "drag": (r"\bdrag(?:ging|ged|s)?\b", ("drag",)), "hover": (r"\bhover(?:ing|ed|s)?\b", ("hover", "move"))}


def _hand_moves(actions: list[dict]) -> set[str]:
    """Which mouse actions really happened (browser, computer - also inside `do` -, ui_act)."""
    out = set()
    for a in actions:
        if a["tool"] not in ("browser", "computer", "ui_act") or a["status"] != "ok":
            continue
        try:
            args = json.loads(a.get("args") or "{}")
        except ValueError:                       # long arguments are cut off in the record: read what's there
            args = {}
            out |= set(re.findall(r"action\W+(\w+)", a.get("args") or ""))
        out.add(str(args.get("action") or ""))
        steps = args.get("steps")
        out |= set(re.findall(r"action\W+(\w+)", steps if isinstance(steps, str) else json.dumps(steps or "")))
    return out


def plain_facts(request: str, actions: list[dict], answer: str) -> tuple[str, str]:
    """What code alone can tell, without any model's opinion: (facts for the checker, a certain problem or "")."""
    moves = _hand_moves(actions)
    visited = list(dict.fromkeys(u.rstrip("/.,)") for a in actions if a["tool"] == "browser"
                                 for u in re.findall(r"(?:URL: |-> |at: )(https?://[^\s\]]+)", a.get("result") or "")))
    problems = []
    for name, (asked, kinds) in _HAND.items():
        if re.search(asked, request, re.I) and not re.search(r"(don'?t|without|no) \w*[- ]?" + asked[2:], request, re.I) \
                and not moves & set(kinds):
            problems.append(f"The request asks to {name}, but no {name} was ever made. Do it with the mouse.")
            break
    if visited:
        sites = {re.sub(r"^https?://([^/]+).*", r"\1", u).lower() for u in visited}
        for u in re.findall(r"https?://[^\s`)*\]\"'<>]+", answer or ""):
            u = u.rstrip("/.,;:")
            host = re.sub(r"^https?://([^/]+).*", r"\1", u).lower()
            if host in sites and u not in visited and re.search(
                    r"\b(took me|navigated|landed|opened|went|now (?:at|on)|page|url|address)\b", answer, re.I):
                problems.append(f"The reply names {u}, but the browser was never there (it was at: {', '.join(visited[-6:])}).")
                break
    facts = f"Mouse actions really made: {', '.join(sorted(m for m in moves if m)) or 'none'}."
    if visited:
        facts += f"\nBrowser addresses really visited: {', '.join(visited[-10:])}."
    return facts, " ".join(problems)


CUT = "[shortened for you only, the agent read all of it]"


def evidence(actions: list[dict], room: int = 9000) -> tuple[list[str], bool]:
    """The actions and what they returned, for the checker, and whether anything had to be shortened. (With 300 characters each, correct
    answers about a long list were called "not done", because the checker had never seen the rest of the list.)"""
    acts, lines, cut = actions[-25:], [], False
    each = max(300, min(3500, room // max(1, len(acts))))
    for a in acts:
        res, most = (a.get("result") or "").replace("\n", " | "), 4000 if a["tool"] == "subagents" else each
        if len(res) > most:
            res, cut = res[:most] + f" {CUT}", True
        cut |= CUT in res
        lines.append(f"- {a['tool']} {a.get('args', '')[:160]} -> {a['status']} -> {res}")
    return lines, cut


_ONLY_CUT = re.compile(r"\b(?:cut (?:off|short)|truncat\w*|shortened|not (?:fully|completely) (?:shown|displayed|visible))\b", re.I)


def verify(router, request: str, steps: list[dict], actions: list[dict], answer: str, exclude_model: str = "",
           cancel=None) -> Verdict:
    facts, wrong = plain_facts(request, actions, answer)
    if wrong:                            # certain, so no model needs to be asked (or can wave it through)
        log.info("checked by code: NOT ok %s", wrong[:200])
        return Verdict(ok=False, problems=wrong, steps=[], brain="code", checked=True)
    if proven(steps, actions) and not wishes.binding(request):
        log.info("checked by code: ok")
        return Verdict(ok=True, steps=[], brain="code", checked=True)
    lines, cut = evidence(actions)
    prompt = VERIFIER.format(request=request[:1500], plan=plan_text(steps) if steps else "(no plan)",
                             actions="\n".join(lines) or "(none)", answer=answer[:1500],
                             state=facts + "\n" + (final_state(actions) or "(no app windows were used)"))
    msgs = [{"role": "user", "content": prompt}]
    shot = _last_look(actions)
    if shot:            # screen work is judged with eyes: a claim like "the title is bold" can't be read from a log
        import base64
        msgs = [{"role": "user", "content": [
            {"type": "text", "text": prompt + "\n\nThe picture is the window it worked in as it is NOW. Compare every "
                                              "visible part of the request with it (positions, drawings, values), and "
                                              "look for damage. Where the text above states a fact (bold, a value), "
                                              "the text is right, not your impression of the picture."},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(shot).decode()}}]}]
    avoid = {exclude_model} if exclude_model else set()
    for _ in range(3):              # a cut-off or garbled verdict: ask another model instead of skipping the check
        try:
            brain, resp = router.complete(lambda b, msgs=msgs: msgs, role="verifier", max_tokens=2000, cancel=cancel,
                                          prefer_not=frozenset(avoid), need_vision=bool(shot))
        except Exception as e:
            log.info("verification %s: %s", "without eyes" if shot else "skipped", e)
            if shot and not (cancel is not None and cancel.is_set()):
                shot, msgs = None, [{"role": "user", "content": prompt}]
                continue
            return Verdict()
        data = _json_from(resp.choices[0].message.content or "")
        if data and "ok" in data:
            break
        log.info("verifier %s gave no usable verdict", brain.model)
        avoid.add(brain.model)
    else:
        return Verdict(brain=brain.model or "")
    ok = data.get("ok") in (True, "true", "True", "yes")
    st = [s for s in (data.get("steps") or []) if isinstance(s, dict) and "idx" in s]
    bad = [s.get("idx") for s in st if str(s.get("status")) == "failed"]
    if ok and bad:                      # "all fine, but steps 3 and 4 failed" is not fine
        ok = False
        said = {x.get("idx"): x["text"] for x in steps}
        data["problems"] = str(data.get("problems") or "").strip() or (
            "Not really done: " + "; ".join(f"step {i} ({str(said.get(i, ''))[:110]})" for i in bad) + ".")
    if not ok and cut and not bad and _ONLY_CUT.search(str(data.get("problems") or "")):      # it couldn't see everything: that says nothing about the work
        log.info("verifier %s only missed the shortened part", brain.model)
        return Verdict(brain=brain.model or "")
    log.info("verified by %s: %s %s", brain.model, "ok" if ok else "NOT ok", (data.get("problems") or "")[:200])
    return Verdict(ok=ok, problems=str(data.get("problems") or "")[:600], steps=st, brain=brain.model or "",
                   checked=True)


BOOKKEEPING = ("step", "plan", "ask_user", "use_tools")
_CLAIM = re.compile(r"\b(?:i(?:'ve|\u2019ve| have)?|has been|have been|is now|are now)\s+(?:now |just |successfully |already |"
                    r"also )*(?:done|opened|closed|created|made|saved|sent|set|added|removed|deleted|moved|renamed|typed|"
                    r"clicked|written|wrote|installed|changed|turned|switched|started|played|drawn|drew|completed|finished|"
                    r"replaced|formatted|copied|downloaded|sang|sung|rapped|performed|updated|searched|checked|verified|placed|put|ran|run|built)\b|"
                    r"^\W*(?:all )?(?:done|completed|finished)\b|\bsuccessfully\b|\bconsider (?:it|that) (?:done|handled|sorted)|\b(?:taken care of|all set|good to go)\b|"
                    r"^\W*(?:it|that|this)(?:'|\u2019)?s? (?:is )?(?:all )?(?:done|sorted|handled|finished)\b|"
                    r"^\W*(?:sure|okay|ok|alright|right|yes)?\W*(?:i(?:'|\u2019)?m on it|on it|right away|i(?:'|\u2019)ll (?:do (?:it|that)|get (?:on|right|to)|take care|start|clean|check|fix)\b)", re.I)
_ASKED_BACK = re.compile(r"\b(did|have|had|were|was) (you|it|that|we)\b|\bwhat (did|have) you\b|\b(earlier|yesterday|last time|"
                         r"before)\b", re.I)


_HANDS = re.compile(r"^\W*(?:(?:please|ok(?:ay)?|now|hey|angelic|then|and|can you|could you|go and|go ahead and|i want you to|"
                    r"help me)\W+)*(?:open|launch|close|click|draw|download|install|rename|delete|minimi[sz]e|maximi[sz]e|"
                    r"take a screenshot|(?:clean|clear|tidy|empty|scan|update|restart|speed up|organi[sz]e|sort)(?: (?:up|out))? (?:my|the|this) (?:laptop|computer|pc|system|desktop|downloads?|documents|"
                    r"pictures|folder|files?|recycle bin|bin|drive|disk)|(?:move|copy|save|zip|play|pause|uninstall|turn (?:on|off|up|down)|switch (?:on|off)) (?:my|the|this|that|all|some|a)|"
                    r"(?:create|make) (?:me )?(?:a|an|the|two|three|some) (?:new )?(?:folder|file|document|spreadsheet|presentation))\b", re.I)
_NOT_DOING = re.compile(r"\b(can(?:'|\u2019)?t|cannot|couldn(?:'|\u2019)?t|unable|haven(?:'|\u2019)?t|won(?:'|\u2019)?t|not able|"
                        r"which one|do you (?:want|mean))\b|\?\s*$", re.I)


_KEEP = re.compile(r"\b(?:note|remember|keep (?:it |this |that )?in mind|don'?t forget|write (?:it|this|that) down|save (?:it|this|that))\b", re.I)
_KEPT = re.compile(r"\bi(?:'|\u2019)?(?:ve|ll| have| will)?\s*(?:now |just )?(?:noted|remember(?:ed)?|saved|keep|kept|made a note|written|put it down)\b|^\W*(?:noted|got it|saved)\b", re.I)


def made_up(request: str, steps: list[dict], actions: list[dict], answer: str, must_look: bool = False) -> bool:
    """The reply reports work, but no tool did any: some models write the report instead of doing the job.
    must_look: the answer can only come from looking (a market now), so without a tool it is invented."""
    if any(a["tool"] not in BOOKKEEPING and a["status"] in ("ok", "error") for a in actions):
        if any(a["tool"] not in BOOKKEEPING and a["status"] == "ok" for a in actions):
            return False
    elif not _ASKED_BACK.search(request or "") and not _NOT_DOING.search(answer or "") and (must_look or _HANDS.search(request or "")):
        return True
    if _KEEP.search(request or "") and _KEPT.search(answer or ""):       # "I've noted that", and nothing was written down
        return True
    if steps:                          # a plan with nothing done: whatever the reply says, the job isn't done
        return any(s.get("status") in ("pending", "running", "done") for s in steps)
    return bool(_CLAIM.search(answer or "")) and not _ASKED_BACK.search(request or "")


# Tools that read back what they changed (the volume now, the time an alarm is set for): their result IS the evidence.
_READS_BACK = {"pc_settings", "reminder", "battery_alert", "laptop_info", "open_app", "close_app", "sing", "play_music"}


def proven(steps: list[dict], actions: list[dict]) -> bool:
    """Every step done with proof, every action went well, and each of them checks itself: a second model has nothing to add."""
    did = [a for a in actions if a["tool"] not in BOOKKEEPING]
    return bool(did) and all(a["status"] == "ok" and a["tool"] in _READS_BACK for a in did) and all(
        s.get("status") == "done" and not str(s.get("note") or "").startswith("(unproven:") for s in steps)


class Until:
    """A stop button that also presses itself after some seconds: a quick job isn't kept waiting for its check."""

    def __init__(self, cancel, seconds: float):
        self.cancel, self.end = cancel, time.time() + seconds

    def is_set(self) -> bool:
        return time.time() > self.end or self.cancel is not None and self.cancel.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        end = time.time() + (timeout if timeout is not None else 1e9)
        while not self.is_set() and time.time() < end:
            time.sleep(min(0.1, max(0.0, end - time.time())))
        return self.is_set()


_REMARK = re.compile(r"\?\s*$|^\W*(?:why|what|when|where|who|which|how|is|are|was|were|do|does|did|wtf)\b|\bwtf\b", re.I)


def should_verify(steps: list[dict], actions: list[dict], request: str = "") -> bool:
    """Verify planned tasks, and unplanned ones that changed things in several steps (not a question or a remark: that is only answered)."""
    if steps:
        return any(a.get("tool") not in BOOKKEEPING for a in actions)
    if request and _REMARK.search(request):
        return False
    changes = [a for a in actions if a.get("tier") not in ("read", "") and a.get("status") == "ok"]
    return len(changes) >= 3 or bool(changes and wishes.binding(request))      # "without...", "don't...": was that kept too?


SOURCE_EXT = {".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".java", ".cs", ".go", ".rs", ".c",
              ".cpp", ".h", ".hpp", ".kt", ".php", ".rb", ".swift"}


_FILLER = frozenset("about after again also always another because been before being could does doing done each every from give given gives have here into just like made make many more most much need "
                    "only other over please same should some such than that them then there these they thing this those through under until used using very want well were what when where which while "
                    "will with would your yours".split())


def _content(text: str) -> set[str]:
    return {w for w in re.findall(r"[^\W_]{4,}", (text or "").lower()) if w not in _FILLER} | set(re.findall(r"\b\d[\d.,:]*\d\b", text or ""))


def old_answer(request: str, answer: str, history: list[dict], results: str = "") -> bool:
    """Is this the answer to an EARLIER question once more? (Seen with a small model: the last answer came back word for word.) Not when the same is asked again."""
    now, asked = _content(answer), _content(request)
    if len(now) < 8:
        return False
    before = ""
    for m in history:
        text = str(m.get("content") or "")
        if m.get("role") == "user":
            before = text
            continue
        if m.get("role") != "assistant":
            continue
        old, was = _content(re.sub(r"\n\[task [^\]]*\]\s*$", "", text)), _content(before)
        alike = len(now & old) / max(1, min(len(now), len(old)))
        if len(old) >= 8 and alike >= 0.8 and len(asked & was) < 0.6 * max(1, min(len(asked), len(was))):
            fresh = now - old
            if len(asked & now) < 0.5 * max(1, len(asked)) and len(fresh & _content(results)) < 5:
                return True
    return False


def beside_the_point(request: str, answer: str, actions: list[dict]) -> bool:
    """Looked it up on the internet, and then nearly nothing of the answer stands in what was found or asked."""
    found = [str(a.get("result") or "") for a in actions if a.get("tool") in ("web_search", "read_webpage") and a.get("status") == "ok"]
    now = _content(answer)
    if not found or len(now) < 15 or re.search(r"couldn'?t|could not|not find|no (?:information|results?)", answer, re.I):
        return False
    return len(now & (_content(" ".join(found)) | _content(request))) < 0.2 * len(now)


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
            # the coding agent changed the project: Angelic still checks it independently before "done"
            proj = os.path.normcase(os.path.abspath(os.path.join(str(CODE), str(args.get("project") or ""))))
            if proj.startswith(root + os.sep):
                name = proj[len(root) + 1:].split(os.sep)[0]
                dirty[name.lower()] = name
            continue
        if a["tool"] in ("write_file", "edit_file") and a["status"] == "ok":
            path = str(args.get("path") or args.get("file") or "")
            full = os.path.normcase(os.path.abspath(os.path.expanduser(path))) if path else ""
            if full.startswith(root + os.sep) and os.path.splitext(full)[1] in SOURCE_EXT:
                name = full[len(root) + 1:].split(os.sep)[0]
                dirty[name.lower()] = name
        elif a["tool"] == "code_check" and a["status"] == "ok" and (a.get("result") or "").startswith("PASS"):
            proj = os.path.normcase(os.path.abspath(os.path.join(str(CODE), str(args.get("project") or ""))))
            name = proj[len(root) + 1:].split(os.sep)[0] if proj.startswith(root + os.sep) else ""
            dirty.pop(name.lower(), None)
    return list(dirty.values())


LOCAL_URL = re.compile(r"\bhttps?://(localhost|127\.0\.0\.1|\[::1\])(?::(\d{2,5}))?", re.I)
SAVED = re.compile(r"\b(saved|created|made|wrote|written|exported|rendered|built|put|downloaded|copied)\b", re.I)
GONE = re.compile(r"\b(delet\w+|remov\w+|moved|renamed|recycl\w+|not|couldn't|didn't|no longer|used to|instead of|will|would|if|can)\b", re.I)
A_PATH = re.compile(r"[`\"'(]([A-Za-z]:\\[^`\"'<>|*?\n]{3,240})[`\"')]")


def answers(host: str, port: int) -> bool:
    """Is anything really listening there? (Both kinds of address at once: Windows takes seconds to say that nobody is.)"""
    import socket
    from concurrent.futures import ThreadPoolExecutor

    def there(h: str) -> bool:
        try:
            with socket.create_connection((h, port), timeout=1.5):
                return True
        except OSError:
            return False
    with ThreadPoolExecutor(2) as pool:
        return any(pool.map(there, ("127.0.0.1", "::1")))


def false_claims(text: str, steps: list[dict]) -> list[str]:
    """What the answer says that this laptop itself shows to be untrue. Checked directly: a model can't talk its way past it."""
    out = []
    for host, port in dict.fromkeys(LOCAL_URL.findall(text or "")):
        if not answers(host, int(port or 80)):
            out.append(f"nothing is running at {host}:{port or 80} (start the server with code_run background=true, use the address it "
                       "prints, then open that in your browser and look)")
    for line in re.split(r"(?<=[.!?])\s+|\n", text or ""):
        if SAVED.search(line) and not GONE.search(line):
            for p in A_PATH.findall(line):
                p = p.rstrip(" .,;:")
                if not os.path.exists(p):
                    out.append(f"there is nothing at {p}")
    ticked = [s for s in steps if s.get("status") == "done" and str(s.get("note") or "").startswith("(unproven:")]
    if ticked:
        out.append("these steps were ticked without anything being done for them: " + "; ".join(f"{s['idx']}. {s['text'][:90]}" for s in ticked[:4]))
    return out[:5]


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
