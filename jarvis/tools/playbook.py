"""Junior's library of trading strategies (knowledge/trading_playbook.md): looked up like a book, never obeyed like a rule.

The analyst first reads the market, then picks which entries are worth consulting for what it saw (choose), and gets those
pages (pages) while it makes up its own mind: use one, mix some, or reject them all."""
from __future__ import annotations

import functools
import logging
import re
from pathlib import Path

log = logging.getLogger("junior.playbook")
FILE = Path(__file__).resolve().parent.parent / "knowledge" / "trading_playbook.md"


@functools.lru_cache(maxsize=1)
def library() -> dict[str, dict[str, str]]:
    """Strategy name -> {who, idea, suits, fails, look for, exit, evidence}."""
    out: dict[str, dict[str, str]] = {}
    for part in FILE.read_text(encoding="utf-8").split("\n## ")[1:]:
        name, _, body = part.partition("\n")
        out[name.strip()] = {k.strip().lower(): v.strip() for k, v in re.findall(r"^([A-Z][a-z ]+): (.+)$", body, re.M)}
    return out


def _plain(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower())


def find(words: str) -> list[str]:
    """The entries these words mean, best first."""
    want = {w for w in _plain(words).split() if len(w) > 2 and w not in ("the", "and", "for", "strategy", "strategies", "trading")}
    if not want:
        return []
    scored = []
    for name, e in library().items():
        title, who = set(_plain(name).split()), set(_plain(e.get("who", "")).split())
        body = set(_plain(" ".join(e.values())).split())
        n = 5 * len(want & title) + 3 * len(want & who) + len(want & body)
        if n:
            scored.append((n, name))
    top = max((n for n, _ in scored), default=0)
    return [name for n, name in sorted(scored, key=lambda x: -x[0]) if n >= 0.5 * top]


def pages(names: list[str], full: bool = False) -> str:
    keys = ("who", "idea", "suits", "fails", "look for", "exit", "evidence") if full else (
        "idea", "suits", "fails", "look for", "evidence")
    return "\n".join(f"* {n}. " + " ".join(f"{k.capitalize()}: {library()[n][k]}" for k in keys if k in library()[n])
                     for n in names if n in library())


def answer(question: str) -> str:
    """For the user's questions about strategies."""
    got = find(question)[:5]
    if got:
        return "From my playbook:\n" + pages(got, full=True)
    return f"My playbook has {len(library())} entries: " + "; ".join(library()) + "."


CHOOSE = """You are a trader about to analyse a market. First read its condition from the facts below. Then say which entries of \
your library are worth looking up for a market in THIS condition: 3 at most, including one that argues against the obvious \
idea. Reply with one JSON object only: {"reading": "the condition in one or two sentences", "consult": ["exact names"]}

Library: """


def choose(router, facts: str, cancel=None) -> tuple[str, list[str]]:
    """(its first reading of the market, the entries it wants to consult). Never fails: ("", []) when no model answers."""
    from ..core.orchestrator import _json_from
    msgs = [{"role": "system", "content": CHOOSE + "; ".join(library())}, {"role": "user", "content": facts}]
    try:
        brain, resp = router.complete(lambda _b: msgs, role="fast", max_tokens=1200, cancel=cancel)
        got = _json_from(resp.choices[0].message.content or "") or {}
    except Exception as e:                       # the library is a help, not a condition
        log.info("couldn't choose from the playbook: %s", e)
        return "", []
    names = []
    for x in got.get("consult") or []:
        hit = next((n for n in library() if n.lower() == str(x).strip().lower()), None) or next(iter(find(str(x))), None)
        if hit and hit not in names:
            names.append(hit)
    log.info("%s reads: %s; looks up %s", brain.name, got.get("reading"), names)
    return str(got.get("reading") or ""), names[:3]
