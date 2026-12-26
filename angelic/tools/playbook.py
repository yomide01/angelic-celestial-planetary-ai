"""Angelic's library of trading strategies (knowledge/trading_playbook.md): looked up like a book, never obeyed like a rule.

relevant() opens it at the pages whose own words fit the market's measured condition, and one that argues the other way; the
analyst uses one, mixes some, or rejects them all while it makes up its own mind."""
from __future__ import annotations

import functools
import logging
import re
from pathlib import Path

log = logging.getLogger("angelic.playbook")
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


# what a measured condition is called in the library's own words
WORDS = {"trending": "trend trends trending directional pullbacks corrections swings", "sideways": "range ranges ranging flat sideways edges balance",
         "mixed": "range trend reversal tired", "calm": "quiet tight small squeeze contraction", "wild": "stretched extreme exhaustion volatility violent sharp",
         "forex": "currency currencies pairs", "metal": "gold metals", "index": "indices index", "share": "shares", "crypto": "crypto",
         "energy": "markets", "open": "opens open session london york", "poke": "obvious poke equal extremes sweep", "news": "news reports banks",
         "edge": "edge edges touched top bottom", "level": "level swing defended"}
ALWAYS = ("Risk first", "Standing aside", "Grid and martingale (know it to avoid it)")      # in the analyst's instructions already


def condition(f: dict) -> set[str]:
    """What was measured, as keys of WORDS."""
    out, fit = set((f.get("regime") or "mixed").split()), f.get("fit") or {}
    out |= {fit.get("kind") or "", "news" if (f.get("news") or {}).get("events") else ""}
    out.add("edge" if not 0.15 < fit.get("place", 0.5) < 0.85 else "level")
    if any("past" in x for x in fit.get("facts", ())) or fit.get("pools"):
        out.add("poke")
    if any(re.search(r"opens in \d+ minutes", x) for x in f.get("session") or []):
        out.add("open")
    return out & set(WORDS)


def relevant(f: dict, n: int = 3) -> list[str]:
    """The n entries that suit this condition best by their own description, and the one that most plainly warns against it."""
    now = condition(f)
    # what the market is doing weighs more than which market it is
    want = [(3 if k in ("trending", "sideways", "mixed", "wild", "calm") else 2 if k in ("poke", "edge") else 1, set(WORDS[k].split()))
            for k in sorted(now)]                 # each fact counts once, however many of its words a page uses
    has = lambda e, key: sum(v for v, words in want if words & set(_plain(e.get(key, "")).split()))
    fit = {name: has({"title": name}, "title") + has(e, "suits") + 0.5 * has(e, "look for") - has(e, "fails")
           for name, e in library().items() if name not in ALWAYS}
    best = sorted(fit, key=lambda k: -fit[k])[:n]
    other = min((k for k in fit if k not in best), key=lambda k: has(library()[k], "suits") - 2 * has(library()[k], "fails"))
    return [*best, other]
