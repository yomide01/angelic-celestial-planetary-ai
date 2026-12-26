"""Angelic's "training": lessons learned from the user's corrections.

The AI models behind Angelic can't be retrained (they're hosted by Google, Groq and OpenRouter, and their free tiers
offer no fine-tuning). What does make an assistant better over time is what the best agents do: keep a short,
pruned list of rules learned from mistakes (OpenAI's Codex AGENTS.md idea, Claude's CLAUDE.md memory) and read
it before every request. That's this file: data/lessons.json.

- A lesson is saved automatically only when the user clearly says how it should always be ("no, always use my MT5 chart, not TradingView").
  A plain correction or remark ("no, I meant the other one", "I never liked Mondays") counts for that moment and is no rule.
- "Angelic, remember this rule: ..." saves one directly (the `lesson` tool), and lessons can be listed or removed.
- The newest lessons go into Angelic's instructions for every request; duplicates are merged, old ones fade out.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time

from .config import DATA

log = logging.getLogger(__name__)
FILE = DATA / "lessons.json"
MAX = 40          # kept on disk
SHOWN = 12        # always put in the instructions (newest first)...
ROOM = 2500       # ...and older ones too while they fit in this many characters
_lock = threading.Lock()

# what an instruction begins with ("always USE ...", not "always wanted to ...")
_DO = (r"(?:use|open|give|show|tell|say|speak|call|write|send|ask|check|answer|reply|respond|make|keep|put|close|start|stop|play|read|save|add|include|explain|do|be|confirm|run|avoid|skip|turn|set|look|talk|"
       r"address|format|round|begin|end|type|click|search|find|create|draw|place|test|finish|summari[sz]e|translate|try|take|go|bring|let|leave|mention|greet|wake|remind|warn|delete|move|touch|share|post|trade|buy|"
       r"sell|wait|repeat|shorten|pronounce|spell|sing|interrupt|assume|guess|follow|switch|update|install|record|list|treat|refer|prefer|pick|choose|report|commit|log|sign|apologi[sz]e|swear|joke|lie|forget|change)\b")
_YOU = rf"(?:you\b|please\b|just\b|then\b|it means\b|i mean\b|(?:don'?t|do not|never|always)\b|{_DO})"
LASTING = re.compile(
    rf"^(?:always|never)\s+(?:ever\s+)?(?:please\s+)?{_DO}|"                                       # Always use Celsius
    rf"\b(?:you (?:should|must|have to|need to|can|could)|please|and|but|so|to|remember|,)[\s,]+(?:always|never)\s+{_DO}|"      # you must always ask, remember to never...
    rf"\b(?:from now on|from today on|going forward|henceforth|in (?:the )?future|every ?time|each time|any ?time|next time)\b[\s,:]*{_YOU}|"
    rf"\b(?:next time|every ?time|each time|any ?time|when(?:ever)?) (?:i|you)\b(?:(?!\b(?:i|we|he|she|they)\b)[^.!?\n]){{2,120}}?[\s,]{_YOU}|"        # when I say "chart", open MT5
    rf"^(?:please )?{_DO}[^.!?\n]{{2,160}}\b(?:from now on|going forward|in (?:the )?future|every time|next time|at all times)$|"
    r"\b(?:new|my|the|a|this) rule(?: is)?\s*:|\bmake (?:it|this|that) a rule\b|\b(?:this|here) is (?:a|the|my) (?:new )?rule\b", re.I)
# Plain do's and don'ts, the way people say them: "don't open YouTube", "no more jokes", "I prefer short answers"
PLAIN = re.compile(
    r"^(?:(?:don'?t|do not)\s+(?!worry\b|mind\b|forget\b|bother\b|know\b|think\b)[a-z]+|"
    r"(?:stop|quit)\s+(?:calling me|saying|telling me|asking me|using|interrupting|joking|swearing|repeating|apologi[sz]ing)\b|"
    r"no more\s+\w+|use\s+(?:celsius|fahrenheit|metric|imperial)\b|keep (?:your|the) (?:answers?|replies)\b|remember (?:not )?to\b|"
    r"i (?:don'?t|do not) (?:want|like) you (?:to\b|\w+ing\b)|i (?:told|asked) you (?:not )?to\b|i prefer\b)", re.I)
# ...unless it points at something in front of them: that is for this moment only
ONE_OFF = re.compile(r"\b(?:it|that|this|these|those|them|one|yet|now|the|here|there)\b", re.I)
PASSING = re.compile(r"\b(?:today|tonight|for now|this (?:time|once|morning|afternoon|evening|week)|just now|right now|at the moment|for the moment|until|only once)\b|\bnever ?mind\b|"
                     r"\b(?:every|each|any) ?time (?:i|we|you) (?:\w+ )?(?:feel|think|remember|get|am|laugh|cry)\b", re.I)
_LEAD = re.compile(r"^\W*(?:(?:angelic|hey|please|pls|ok(?:ay)?|and|also|so|but|no+(?!\s+more\b)|nope|yes|yeah|well|wrong|actually|sorry|listen|look)\b\W*)*", re.I)
SECRET = re.compile(r"pass(word|code)|\bpin\b|otp|cvv|card number|one-time code", re.I)


def lasting(text: str) -> str:
    """The sentence in which the user clearly says how something should always be done, "" = none: a remark, a question or something for now."""
    for s in re.split(r"(?<=[.!?])\s+|\n+", (text or "").replace("’", "'")[:1500]):
        s = _LEAD.sub("", s.strip(), 1).rstrip(" .!")
        if s and not s.endswith("?") and PLAIN.match(s) and not ONE_OFF.search(s) and not PASSING.search(s):
            return s
        if s and not s.endswith("?") and not re.match(r"(?:i|we|he|she|they|it|there|people|my \w+)\b(?! (?:want|need|would like|'d like|prefer) you\b)(?! said\b)", s, re.I) \
                and LASTING.search(s) and not PASSING.search(s):
            return s
    return ""


def _load() -> list[dict]:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _save(items: list[dict]):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items[-MAX:], ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(FILE)


def _words(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", s.lower()))


def add(text: str, source: str = "correction") -> str:
    text = re.sub(r"\s+", " ", text).strip()[:400]
    if not text or SECRET.search(text):
        return "Not saved (empty, or it looked like a secret)."
    with _lock:
        items = _load()
        w = _words(text)
        for it in items:   # same lesson again: refresh it instead of adding a copy
            ow = _words(it["text"])
            if w and ow and len(w & ow) / len(w | ow) > 0.6:
                it.update(text=text, at=time.time(), times=it.get("times", 1) + 1)
                items.remove(it)
                items.append(it)
                _save(items)
                return "Updated a lesson I already had."
        items.append({"text": text, "at": time.time(), "source": source, "times": 1})
        _save(items)
    return "Lesson saved."


def from_correction(previous_request: str, correction: str) -> str:
    """Learn from the user's message when it states a standing rule, on its own or while correcting what was just done. Everything else counts
    for that moment only. Returns the rule that was kept, "" = none."""
    from . import manners
    if manners.parse(correction):      # how to address them is a setting of its own: a kept rule would fight a later change
        return ""
    rule = lasting(correction)
    if not rule or len(rule.split()) < 2:
        return ""
    return rule if add(rule[:1].upper() + rule[1:], source="told").startswith(("Lesson saved", "Updated")) else ""


# Only messages that could be a rule are put to a model, so that most cost nothing extra
_MAYBE = re.compile(r"\b(?:don'?t|do not|never|always|stop|quit|no more|prefer|please|remember|keep|instead|from now|when(?:ever)?|i (?:like|hate|want|need)|"
                    r"you|your|me|my|use|answers?|replies|shorter|longer)\b", re.I)
_JUDGE = ("Someone said this to their computer assistant. Is it a LASTING instruction about how the assistant should behave from now on "
          "(a do, a don't or a preference)? A question, a remark, a job to do now, or something meant only for this moment is not.\n"
          "Message: {said}\nAnswer with one word: YES or NO.")


def worth_asking(text: str) -> bool:
    from . import manners
    t = (text or "").replace("\u2019", "'").strip()
    return (2 <= len(t.split()) <= 60 and not t.endswith("?") and bool(_MAYBE.search(t)) and not PASSING.search(t)
            and not SECRET.search(t) and not manners.parse(t))


def judge(router, text: str) -> str:
    """For a rule the patterns don't know: a model says whether it is one. Their own words are kept, never the model's. "" = none."""
    if not worth_asking(text):
        return ""
    try:
        ask = _JUDGE.format(said=json.dumps(text.strip(), ensure_ascii=False))
        _, resp = router.complete(lambda b: [{"role": "user", "content": ask}], role="fast", max_tokens=300, background=True)   # never wakes the offline model
        if not re.match(r"\W*yes\b", resp.choices[0].message.content or "", re.I):
            return ""
    except Exception as e:                    # no model free: the patterns have already had their say
        log.info("could not judge a possible rule: %s", e)
        return ""
    return text.strip() if add(text, source="told").startswith(("Lesson saved", "Updated")) else ""


def remove(index: int) -> str:
    with _lock:
        items = _load()
        if not 1 <= index <= len(items):
            return f"There's no lesson #{index}."
        gone = items.pop(len(items) - index)
        _save(items)
    return f"Forgot: {gone['text'][:120]}"


def wipe() -> int:
    """All of them go; how many there were."""
    with _lock:
        n = len(_load())
        for p in (FILE, FILE.with_suffix(".tmp")):
            p.unlink(missing_ok=True)
    return n


def listing() -> str:
    items = list(reversed(_load()))
    if not items:
        return "No lessons yet: I learn them when you correct me, or when you tell me a rule to remember."
    return "\n".join(f"{i}. {it['text']}" for i, it in enumerate(items, 1))


SCOPES = {   # a lesson about one kind of work is only shown while doing that kind of work
    "coding": re.compile(r"\b(cod(e|ing)|tests?|pytest|program|script|project|compile|debug|commit|repo|"
                         r"function|bug)\b", re.I),
    "trading": re.compile(r"\b(trad(e|ing)|chart|mt5|metatrader|tradingview|setup|timeframe|gold|xau|forex|"
                          r"entry|stop.?loss|take.?profit|candle)\b", re.I),
}


def scope_of(text: str) -> str:
    for name, pat in SCOPES.items():
        if pat.search(text):
            return name
    return ""


def brief(groups: set[str] | frozenset | None = None, most: int = 600) -> str:
    """The newest rules that apply, on one line, whole ones only, for the small offline model."""
    out = ""
    for it in reversed(_load()):
        if groups is not None and (it.get("scope") or scope_of(it["text"])) not in ("", *groups):
            continue
        more = f"{out}; {it['text']}" if out else it["text"]
        if len(more) > most:
            break
        out = more
    return out


def for_prompt(groups: set[str] | frozenset | None = None) -> str:
    """The lessons that apply to this request: general ones always, coding/trading ones only when the request
    is that kind of work (so a weaker model can't apply "report the tests" to a note in Notepad)."""
    items = list(reversed(_load()))
    if groups is not None:
        items = [it for it in items if (it.get("scope") or scope_of(it["text"])) in ("", *groups)]
    size = 0
    for n, it in enumerate(items):
        size += len(it["text"])
        if n >= SHOWN and size > ROOM:
            items = items[:n]
            break
    if not items:
        return ""
    return ("Lessons from the user's past corrections (newest first). Follow each one only in the situation it "
            "describes (a rule about coding applies to coding work only), and never state something untrue to "
            "satisfy one - e.g. don't report test results when no tests ran:\n" +
            "\n".join(f"- {it['text']}" for it in items))
