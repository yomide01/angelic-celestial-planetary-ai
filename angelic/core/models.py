"""Which model does which job: a capability registry for Angelic's roles.

Roles
  planner   breaks a request into steps (needs judgement and clean JSON)
  executor  runs the tool loop (needs reliable tool calls)
  coder     the executor for coding work (code quality matters most)
  verifier  checks whether the work really meets the request (judgement; ideally not the executor's own model)
  vision    reads screenshots and camera images
  fast      quick small jobs (speed matters most)

Scores (0-10) come from three places, later ones winning:
  1. PRIORS below: what is publicly known about each model family;
  2. data/model_bench.json: measured by scripts/bench_models.py on this machine (tool calls, JSON plans,
     verification judgement, speed);
  3. config.yaml: a brain's own `roles: {planner: 10, ...}`.
Models are chosen by capability; when the best one is resting the next best answers.
"""
from __future__ import annotations

import json
import re
import time

from ..config import DATA

ROLES = ("planner", "executor", "coder", "verifier", "vision", "fast")
BENCH_FILE = DATA / "model_bench.json"

# (model id pattern, scores). First match wins. Unknown models get DEFAULT.
PRIORS: list[tuple[str, dict]] = [
    (r"gemini-3\.[6-9]-flash$", dict(planner=8, executor=8, coder=7.5, verifier=8, vision=8, fast=8)),
    (r"gemini-3-flash", dict(planner=7.5, executor=7.5, coder=7.5, verifier=7.5, vision=8, fast=8)),
    (r"gemini-3\.5-flash$", dict(planner=7.5, executor=7.5, coder=7, verifier=7.5, vision=8, fast=8)),
    (r"gemini-3\.5-flash-lite", dict(planner=5.5, executor=8, coder=7, verifier=6, vision=8, fast=9.5)),    # first of all in the tests of 2026-12-26
    (r"gemini-.*flash-lite", dict(planner=5.5, executor=6, coder=5, verifier=6, vision=7, fast=9.5)),
    (r"gemini-2\.5-flash", dict(planner=6.5, executor=6.5, coder=6, verifier=6.5, vision=7, fast=7)),
    (r"gpt-oss-120b", dict(planner=8, executor=7.5, coder=8, verifier=8, vision=0, fast=8.5)),
    (r"gpt-oss-20b", dict(planner=6, executor=6, coder=6, verifier=6, vision=0, fast=9)),
    (r"qwen3", dict(planner=7, executor=7, coder=7.5, verifier=7, vision=6.5, fast=8)),
    (r"^nvidia/nemotron-3-ultra-550b-a55b$", dict(planner=8.3, executor=8.2, coder=8, verifier=8.3, vision=0, fast=6)),
    (r"^nvidia/nemotron-3-nano-omni\S*-reasoning$", dict(planner=9, executor=9, coder=9, verifier=9, vision=6, fast=7)),    # best of all in the tests of 2026-12-24
    (r"nemotron-3-ultra", dict(planner=8, executor=7, coder=7.5, verifier=8, vision=0, fast=4)),
    (r"nemotron-3\.5-super", dict(planner=7.5, executor=7, coder=7, verifier=7.5, vision=7.5, fast=6)),
    (r"nemotron.*(lightning|nano)", dict(planner=5, executor=5.5, coder=5, verifier=5, vision=5, fast=8)),
    (r"kimi-k3", dict(planner=8.5, executor=8.5, coder=9, verifier=8.5, vision=8, fast=5)),
    (r"gemma-4-31b", dict(planner=7, executor=7, coder=6.5, verifier=7, vision=7.5, fast=6)),
    (r"glm-5", dict(planner=8, executor=7.5, coder=8, verifier=7.5, vision=0, fast=5)),
    (r"openrouter/free", dict(planner=5, executor=5, coder=5, verifier=5, vision=0, fast=4)),
]
DEFAULT = dict(planner=5, executor=5, coder=5, verifier=5, vision=5, fast=5)

_bench: dict = {}
_bench_mtime = 0.0


def _load_bench() -> dict:
    global _bench, _bench_mtime
    try:
        m = BENCH_FILE.stat().st_mtime
    except OSError:
        return {}
    if m != _bench_mtime:
        try:
            _bench = json.loads(BENCH_FILE.read_text(encoding="utf-8")).get("models", {})
        except (OSError, ValueError):
            _bench = {}
        _bench_mtime = m
    return _bench


def prior(model: str) -> dict:
    for pat, scores in PRIORS:
        if re.search(pat, model or "", re.I):
            return dict(scores)
    return dict(DEFAULT)


def scores(brain) -> dict:
    """The brain's score for every role (0 = can't do it)."""
    s = prior(brain.model or brain.configured_model)
    measured = _load_bench().get(brain.model or "")
    if measured and time.time() - measured.get("time", 0) < 30 * 86400:
        for role, v in (measured.get("roles") or {}).items():
            if role in s and v is not None:
                s[role] = round(0.4 * s[role] + 0.6 * float(v), 2)   # measured beats reputation
    for role, v in (getattr(brain, "roles", None) or {}).items():
        if role in s:
            s[role] = float(v)
    if not (brain.vision or brain.vision_auto):
        s["vision"] = 0.0
    elif s["vision"] <= 0:
        s["vision"] = 5.0     # the provider says it can see, even if its family usually can't
    return s


def score(brain, role: str | None) -> float:
    if not role:
        return 0.0
    return scores(brain).get(role, 0.0)


def rank(brains: list, role: str | None) -> list:
    """Brains best-first for a role (ties keep the config order). No role: the config order."""
    if not role:
        return list(brains)
    order = {id(b): i for i, b in enumerate(brains)}
    return sorted(brains, key=lambda b: (-score(b, role), order[id(b)]))


def table(brains: list) -> str:
    """Which model serves which role, as a readable table (for the README / bench script / status)."""
    lines = ["model".ljust(44) + "".join(r[:8].rjust(9) for r in ROLES)]
    for b in brains:
        if not b.model:
            continue
        s = scores(b)
        lines.append(b.model[:43].ljust(44) + "".join(f"{s[r]:9.1f}" for r in ROLES))
    lines.append("")
    for r in ROLES:
        best = [b for b in rank([b for b in brains if b.model and b.disabled is None], r) if score(b, r) > 0][:3]
        lines.append(f"{r:9} -> " + ", ".join(b.model for b in best))
    return "\n".join(lines)


def seconds(brain) -> float:
    """How long this model usually took in the tests (scripts/bench_models.py); 0 = never timed."""
    got = _load_bench().get(brain.model or "") if brain.model else None
    return float((got or {}).get("median_seconds") or 0)
