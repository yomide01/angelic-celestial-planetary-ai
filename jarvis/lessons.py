"""Junior's "training": lessons learned from the user's corrections.

The AI models behind Junior can't be retrained (they're hosted by Google, Groq and OpenRouter, and their free tiers
offer no fine-tuning). What does make an assistant better over time is what the best agents do: keep a short,
pruned list of rules learned from mistakes (OpenAI's Codex AGENTS.md idea, Claude's CLAUDE.md memory) and read
it before every request. That's this file: data/lessons.json.

- A lesson is saved automatically when the user corrects Junior ("no, I meant my MT5 chart, not TradingView").
- "Junior, remember this rule: ..." saves one directly (the `lesson` tool), and lessons can be listed or removed.
- The newest lessons go into Junior's instructions for every request; duplicates are merged, old ones fade out.
"""
from __future__ import annotations

import json
import re
import threading
import time

from .config import DATA

FILE = DATA / "lessons.json"
MAX = 40          # kept on disk
SHOWN = 12        # put in the instructions (newest first)
_lock = threading.Lock()

CORRECTION = re.compile(
    r"^\s*(no\b[ ,.]+(?!problem|thanks|thank)|nope\b|wrong\b|that'?s (wrong|not (it|what|right))|not that\b|"
    r"i (meant|mean)\b|instead\b|you (shouldn'?t|didn'?t|forgot|did it wrong)|stop (doing|using)|why did you)", re.I)
RULE = re.compile(r"^\s*(?:(?:please|junior|and|also)\W+)*(always|never|from now on|next time|in future|remember to|"
                  r"whenever i|when i (?:say|ask))\b", re.I)      # a standing rule, told directly
SECRET = re.compile(r"pass(word|code)|\bpin\b|otp|cvv|card number|one-time code", re.I)


COMMON = set("the and you your for that this not was but with what how can did does from have are open close make want "
             "meant mean said please junior should would could just then".split())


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


def from_correction(previous_request: str, correction: str):
    """Learn from the user's message when it states a standing rule, or corrects the request just before it (the two
    must be about the same thing: "no, open YouTube" after a question about HDDs is a new request, not a lesson)."""
    correction = correction.strip()
    if len(correction.split()) < 4:
        return   # a bare "no" is usually an answer to a question
    if RULE.search(correction):
        add(correction, source="told")
        return
    if not previous_request or not CORRECTION.search(correction):
        return
    shared = (_words(previous_request) & _words(correction)) - COMMON
    if shared:
        add(f'When asked "{previous_request[:160]}", the user corrected me: "{correction[:220]}". '
            f"Do it their way next time.")


def remove(index: int) -> str:
    with _lock:
        items = _load()
        if not 1 <= index <= len(items):
            return f"There's no lesson #{index}."
        gone = items.pop(len(items) - index)
        _save(items)
    return f"Forgot: {gone['text'][:120]}"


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


def for_prompt(groups: set[str] | frozenset | None = None) -> str:
    """The lessons that apply to this request: general ones always, coding/trading ones only when the request
    is that kind of work (so a weaker model can't apply "report the tests" to a note in Notepad)."""
    items = list(reversed(_load()))
    if groups is not None:
        items = [it for it in items if (it.get("scope") or scope_of(it["text"])) in ("", *groups)]
    items = items[:SHOWN]
    if not items:
        return ""
    return ("Lessons from the user's past corrections (newest first). Follow each one only in the situation it "
            "describes (a rule about coding applies to coding work only), and never state something untrue to "
            "satisfy one - e.g. don't report test results when no tests ran:\n" +
            "\n".join(f"- {it['text']}" for it in items))
