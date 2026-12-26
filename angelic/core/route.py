"""Which model for which request, and what has worked before.

Three ideas from OpenJarvis (github.com/open-jarvis/OpenJarvis, Apache-2.0; its learning/routing/complexity.py, router.py, learned_router.py and
learning_orchestrator.py), written anew for Angelic's free cloud models:

  difficulty   a request is given a mark from 0 to 1: easy ones go to the quickest model, hard ones to the most capable.
  learning     how each model did with each sort of request is counted. From that a table is made: which model does better at what.
  a gate       a new table is only taken when it does better on jobs it has not seen than the one in use. Otherwise it is thrown away.

And the way that worked: the tools that did a request like this one before, for the prompt. The counts hold no words of the user's.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path

log = logging.getLogger("angelic.route")

EASY, HARD = 0.2, 0.3        # (OpenJarvis has 0.55, but sends anything with "why" or "compare" to its largest model as well)
_CODE = re.compile(r"```|\b(?:code|coding|script|function|class|debug|bug|python|javascript|html|css|sql|api|refactor|compile|repo)\b", re.I)
_MATH = re.compile(r"\b(?:solve|integral|equation|proof|prove|derivative|matrix|theorem|probability|simultaneous|differentiate|integrate)\b", re.I)
_REASON = re.compile(r"\b(?:explain|analy[sz]e|analysis|compare|why|reason|evaluate|pros and cons|trade-?offs?|step by step|strateg\w+|plan|research|investigate)\b", re.I)
_STEPS = re.compile(r"\bstep\s*\d|\b(?:and also|additionally|furthermore|after that|and then|when (?:you're|you are) done)\b|\bfirst\b.*\b(?:next|then)\b|^\s*(?:\d+[.)]|[-*])\s", re.I | re.M | re.S)
_MAKE = re.compile(r"\b(?:create|design|draft|compose|build)\b|\b(?:write|make|generate)\b.*\b(?:essay|story|article|report|poem|app|website|game|program|document|presentation|slides?)\b", re.I)
_KINDS = [("code", _CODE), ("maths", _MATH),
          ("market", re.compile(r"\b(?:chart|trad(?:e|ing)|market|gold|xau\w*|forex|mt5|setup|tradingview)\b", re.I)),
          ("web", re.compile(r"\b(?:search|look up|google|news|latest|website|web|online|price of)\b", re.I)),
          ("writing", _MAKE),
          ("files", re.compile(r"\b(?:file|folder|pdf|document|docx?|picture|photo|download\w*|desktop|zip|save|rename|copy|move)\b", re.I)),
          ("screen", re.compile(r"\b(?:open|close|click|type|scroll|window|tab|app|screen|maximi[sz]e|minimi[sz]e|play)\b", re.I)),
          ("plans", re.compile(r"\b(?:remind\w*|alarm|timer|schedule|calendar)\b", re.I)),
          ("reasoning", _REASON)]


def difficulty(text: str) -> float:
    """0 = trivial, 1 = very hard: from its length, what it is about, and how many parts it has."""
    t = (text or "").strip()
    n = len(t)
    mark = 0.20 * (0 if n < 20 else 0.3 if n < 100 else 0.6 if n < 300 else 0.8 if n < 800 else 1.0)
    code, maths = _CODE.search(t), _MATH.search(t)
    mark += 0.25 * (1.0 if code and maths else 0.8 if maths else 0.7 if code else 0.0)
    think, steps = _REASON.search(t), _STEPS.search(t)
    mark += 0.25 * (1.0 if think and steps else 0.8 if steps else 0.6 if think else 0.0)
    parts = t.count("?") + len(re.findall(r"^\s*(?:\d+[.)]|[-*])\s", t, re.M))
    mark += 0.15 * (0.0 if parts <= 1 else 0.5 if parts <= 3 else 1.0)
    mark += 0.15 * (0.7 if _MAKE.search(t) else 0.0)
    return round(min(1.0, mark), 3)


def kind(text: str) -> str:
    return next((name for name, rx in _KINDS if rx.search(text or "")), "talk")


def pace(mark: float) -> float:
    """How much a second of waiting counts when a model is chosen: more for easy requests, less for hard ones (1 = as before)."""
    return 2.0 if mark <= EASY else 0.5 if mark >= HARD else 1.0


def _mark(r: list) -> float:
    """One job: did it work, and how long did it take? [kind, model, ok, seconds]"""
    return (1.0 if r[2] else 0.0) - min(0.3, float(r[3]) / 200)


class Book:
    """data/routes.json: the last jobs as [kind, model, worked, seconds], and the table learned from them."""
    KEEP, EVERY, LEAST, GAIN = 600, 20, 5, 0.02

    def __init__(self, path: Path | None = None):
        if path is None:
            from ..config import DATA
            path = DATA / "routes.json"
        self.path, self.lock = Path(path), threading.Lock()
        self.jobs: list[list] = []
        self.table: dict[str, dict[str, float]] = {}
        self.new = 0
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            self.jobs, self.table = [j for j in d["jobs"] if len(j) == 4], dict(d["table"])
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def note(self, what: str, model: str, ok: bool, seconds: float) -> None:
        if not model:
            return
        with self.lock:
            self.jobs = [*self.jobs, [what, model, bool(ok), round(seconds, 1)]][-self.KEEP:]
            self.new += 1
            if self.new >= self.EVERY:
                self.new = 0
                self._learn()
            self._save()

    def complained(self) -> None:
        """They came back because it was no good: the last job doesn't count as one that worked."""
        with self.lock:
            if self.jobs:
                self.jobs[-1][2] = False
                self._save()

    def bonus(self, what: str, model: str) -> float:
        """What the table says for this model with this sort of request, in points of skill (-1.5 to 1.5)."""
        return self.table.get(what, {}).get(model or "", 0.0)

    @classmethod
    def _made_from(cls, jobs: list) -> dict[str, dict[str, float]]:
        seen: dict[str, dict[str, list]] = {}
        for r in jobs:
            seen.setdefault(r[0], {}).setdefault(r[1], []).append(_mark(r))
        out: dict[str, dict[str, float]] = {}
        for what, by in seen.items():
            enough = {m: v for m, v in by.items() if len(v) >= cls.LEAST}
            every = [x for v in enough.values() for x in v]
            usual = sum(every) / len(every) if every else 0.0             # (few jobs prove little: drawn towards what is usual, so luck isn't taken for skill)
            by = {m: (sum(v) + 12 * usual) / (len(v) + 12) for m, v in enough.items()}
            if len(by) >= 2:                                  # one model alone says nothing about which is better
                mid = sum(by.values()) / len(by)
                out[what] = {m: round(max(-1.5, min(1.5, 3 * (v - mid))), 2) for m, v in by.items()}
        return out

    @staticmethod
    def _worth(table: dict, jobs: list) -> float | None:
        """How well the models that this table likes best did in these jobs."""
        got = []
        for what in {r[0] for r in jobs}:
            by: dict[str, list] = {}
            for r in jobs:
                if r[0] == what:
                    by.setdefault(r[1], []).append(_mark(r))
            likes = {m: table.get(what, {}).get(m, 0.0) for m in by}
            top = max(likes.values())
            best = [x for m, v in by.items() if likes[m] == top for x in v]
            got.append((sum(best) / len(best), sum(map(len, by.values()))))
        n = sum(w for _, w in got)
        return sum(v * w for v, w in got) / n if n else None

    def _learn(self) -> bool:
        """Made from the older jobs, tried on the newer ones. True = taken."""
        cut = int(len(self.jobs) * 0.7)
        made = self._made_from(self.jobs[:cut])
        if not made or made == self.table or len(self.jobs) - cut < 5:
            return False
        was, now = self._worth(self.table, self.jobs[cut:]), self._worth(made, self.jobs[cut:])
        none = self._worth({}, self.jobs[cut:])
        if self.table and was is not None and none is not None and none > was and not (now is not None and now >= none + self.GAIN):
            log.info("what I had learned about the models no longer holds (%.3f, without it %.3f): dropped", was, none)
            self.table = {}
            return False
        ok = was is not None and now is not None and now >= was + self.GAIN
        log.info("learning which model does what best: %s (%.3f -> %.3f on jobs it hadn't seen)", "taken" if ok else "thrown away", was or 0, now or 0)
        if ok:
            self.table = made
        return ok

    def _save(self) -> None:
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"jobs": self.jobs, "table": self.table}), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as e:
            log.info("couldn't keep the counts: %s", e)

    def forget(self) -> None:
        with self.lock:
            self.jobs, self.table = [], {}
            self.path.unlink(missing_ok=True)


_book: Book | None = None


def book() -> Book:
    global _book
    if _book is None:
        _book = Book()
    return _book


_SMALL = frozenset("the a an my me you your please angelic can could would for to of in on and or is are it this that with now just i want need do".split())
_INNER = frozenset({"step", "plan", "ask_user", "use_tools", "recall", "remember", "forget", "lesson", "verify"})


def _words(t: str) -> set[str]:
    return set(re.findall(r"[^\W_]{2,}", (t or "").lower())) - _SMALL


def way(text: str, tasks: list[dict], actions) -> str:
    """The tools with which a request like this one worked before, for the prompt; "" = nothing to go by. tasks: newest first."""
    want = _words(text)
    if len(want) < 2:
        return ""
    for t in tasks:
        had = _words(t.get("request") or "")
        if not had or len(want & had) < 0.7 * len(want | had):
            continue
        if t.get("status") != "done" or str(t.get("verified") or "").lower().startswith(("fail", "no")):
            return ""                                         # the last time it did not work: nothing to copy
        good, bad = [], []
        for a in actions(t["id"]):
            name = a.get("tool")
            if name in _INNER:
                continue
            into = good if a.get("status") == "ok" else bad
            if not into or into[-1] != name:
                into.append(name)
        if not good or len(good) > 8:
            return ""
        return (f"A request like this one worked before with: {' -> '.join(good)}." +
                (f" These failed then: {', '.join(sorted(set(bad) - set(good)))}." if set(bad) - set(good) else "") + " Go straight there if it still fits.")
    return ""


def since(t0: float) -> float:
    return max(0.0, time.time() - t0)
