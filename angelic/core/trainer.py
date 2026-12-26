"""A small model of Angelic's own, trained on this laptop from this user's requests: which sets of tools does a request need?

OpenJarvis trains (LoRA) the language model itself from its traces. That needs a graphics card with far more memory than this laptop has (measured on
26 Dec 2026: Intel HD 520, 341 GFLOP/s at best, sharing 8 GB of RAM). What can be trained here, in seconds, is a small model for one question that
fixed word lists answer badly: "buzz me at five" is a reminder, though the word isn't in it. The teacher is what really happened: the tools that did
the job. As in OpenJarvis' learning_orchestrator.py a new model is only taken when it does better on newer jobs it has not seen.

It keeps numbers only, no words, and nothing leaves the laptop.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import zlib
from pathlib import Path

import numpy as np

log = logging.getLogger("angelic.trainer")
DIM = 4096
LEAST, EVERY = 60, 25                 # so many jobs before the first training, and so many new ones before the next
GAIN, STRAY = 0.02, 0.25              # it must find so much more of what was needed, with at most so many needless sets per request, and be right 3 times in 4
MOST = 2                              # sets it may add to one request


def features(text: str) -> np.ndarray:
    """The request as numbers: its words, pairs of words and pieces of words, each at a place of its own (hashed)."""
    w = re.findall(r"[a-z]+|\d+", (text or "").lower())[:80]
    w = ["#" if x.isdigit() else x for x in w]
    got = [f"w{x}" for x in w] + [f"p{a} {b}" for a, b in zip(w, w[1:], strict=False)] + [f"c{x[i: i + 4]}" for x in w if len(x) > 4 for i in range(len(x) - 3)]
    v = np.zeros(DIM, np.float32)
    for x in got:
        v[zlib.crc32(x.encode()) % DIM] += 1.0 if x[0] != "c" else 0.4
    v = np.sqrt(v)
    n = float(np.linalg.norm(v))
    return v / n if n else v


def fit(X: np.ndarray, Y: np.ndarray, rounds: int = 250, decay: float = 2e-3) -> tuple[np.ndarray, np.ndarray]:
    """One yes/no question per set of tools, all at once (logistic regression, trained with Adam)."""
    W, b = np.zeros((X.shape[1], Y.shape[1]), np.float32), np.log((Y.mean(0) + 0.01) / (1.01 - Y.mean(0))).astype(np.float32)
    weigh = np.where(Y > 0, np.clip(0.5 / (Y.mean(0) + 1e-3), 1, 6), 1.0).astype(np.float32)         # (a set that is needed seldom counts for more)
    m, s = np.zeros_like(W), np.zeros_like(W)
    for i in range(1, rounds + 1):
        e = (1 / (1 + np.exp(-(X @ W + b))) - Y) * weigh / len(X)
        g = X.T @ e + decay * W / 10
        m, s = 0.9 * m + 0.1 * g, 0.999 * s + 0.001 * g * g
        W -= 0.05 * (m / (1 - 0.9 ** i)) / (np.sqrt(s / (1 - 0.999 ** i)) + 1e-8)
        b -= 0.5 * e.sum(0)
    return W, b


class Trainer:
    def __init__(self, path: Path | None = None):
        if path is None:
            from ..config import DATA
            path = DATA / "own_model.npz"
        self.path, self.lock = Path(path), threading.Lock()
        self.names: list[str] = []
        self.W = self.b = None
        self.seen = 0                  # how many jobs there were at the last training
        self.report = ""
        try:
            with np.load(self.path, allow_pickle=False) as d:
                self.names, self.seen, self.report = [str(x) for x in d["names"]], int(d["seen"]), str(d["report"])
                if d["W"].shape == (DIM, len(self.names)) and len(self.names):
                    self.W, self.b = d["W"].astype(np.float32), d["b"].astype(np.float32)
        except (OSError, ValueError, KeyError):
            pass

    @staticmethod
    def _pick(p: np.ndarray, names: list[str], have: set[str]) -> set[str]:
        best = [i for i in np.argsort(-p) if p[i] >= 0.6 and names[i] not in have][:MOST]
        return {names[i] for i in best}

    def guess(self, text: str, have: set[str] = frozenset()) -> set[str]:
        """The sets of tools this request needs besides those the word lists found."""
        if self.W is None or len((text or "").split()) < 2:
            return set()
        p = 1 / (1 + np.exp(-(features(text) @ self.W + self.b)))
        return self._pick(p, self.names, set(have))

    def train(self, jobs: list[tuple[str, set[str]]], lists) -> bool:
        """jobs: (request, the sets whose tools did it), oldest first. lists(text) = what the word lists say. True = the new model is taken."""
        self.seen = len(jobs)
        names = sorted({g for _, gs in jobs for g in gs})
        cut = int(len(jobs) * 0.75)
        names = [n for n in names if sum(n in gs for _, gs in jobs[:cut]) >= 3]
        if len(jobs) < LEAST or not names:
            self.report = f"not trained: {len(jobs)} jobs so far, {LEAST} are needed"
            return False
        t = time.time()
        X = np.stack([features(q) for q, _ in jobs])
        Y = np.array([[float(n in gs) for n in names] for _, gs in jobs], np.float32)
        W, b = fit(X[:cut], Y[:cut])
        asked = {q.strip().lower() for q, _ in jobs[:cut]}                  # (what it has learned by heart proves nothing)
        test = [i for i in range(cut, len(jobs)) if jobs[i][0].strip().lower() not in asked]

        def tally(W, b, names):
            need = found = stray = hits = 0
            for i in test:
                want, have = jobs[i][1], set(lists(jobs[i][0]))
                add = self._pick(1 / (1 + np.exp(-(X[i] @ W + b))), names, have) if W is not None else set()
                need, found, stray, hits = need + len(want), found + len(want & (have | add)), stray + len(add - want), hits + len(add & want)
            return found / max(1, need), stray, need, hits
        old, _, need, _ = tally(self.W, self.b, self.names)
        new, stray, _, hits = tally(W, b, names)
        ok = len(test) >= 10 and need >= 5 and new >= old + GAIN and stray <= STRAY * len(test) and hits >= 3 * stray
        self.report = (f"{'taken' if ok else 'thrown away'}: found {new:.0%} of the tool sets that {len(test)} newer requests needed (before: {old:.0%}), "
                       f"{hits} added rightly and {stray} needlessly; learned from {cut} jobs in {time.time() - t:.1f} s")
        log.info("own model %s", self.report)
        if ok:
            self.W, self.b, self.names = W, b, names
        self._save()
        return ok

    def _save(self):
        try:
            tmp = self.path.with_name(self.path.stem + ".new.npz")
            np.savez_compressed(tmp, names=np.array(self.names, dtype="U40"), seen=self.seen, report=np.array(self.report), W=(self.W if self.W is not None else np.zeros((0, 0))).astype(np.float16),
                                b=self.b if self.b is not None else np.zeros(0))
            tmp.replace(self.path)
        except OSError as e:
            log.info("couldn't keep my own model: %s", e)

    def forget(self):
        with self.lock:
            self.W = self.b = None
            self.names, self.seen, self.report = [], 0, ""
            self.path.unlink(missing_ok=True)


_own: Trainer | None = None


def own() -> Trainer:
    global _own
    if _own is None:
        _own = Trainer()
    return _own


def jobs_of(db, groups: dict[str, str], most: int = 2000) -> list[tuple[str, set[str]]]:
    """(request, the sets of tools that did it), oldest first, from the jobs that ended well. groups: tool -> its set."""
    out = []
    for t in reversed(db.recent_tasks(most)):
        q = str(t.get("request") or "")
        if t.get("status") != "done" or t.get("kind") == "instant" or not 2 <= len(q.split()) <= 120 or str(t.get("verified") or "").lower().startswith(("fail", "no")):
            continue
        out.append((q, {groups[a["tool"]] for a in db.actions(t["id"]) if a.get("status") == "ok" and a.get("tool") in groups} - {"core"}))
    return out


def maybe_train(db) -> bool:
    """After a job, in the background: is there enough new to learn from? One training at a time."""
    from ..tools import TOOLS, groups_for
    me = own()
    if not me.lock.acquire(blocking=False):
        return False
    try:
        jobs = jobs_of(db, {n: t.group for n, t in TOOLS.items() if t.source == "built-in"})
        if len(jobs) < LEAST or 0 <= len(jobs) - me.seen < EVERY:
            return False
        return me.train(jobs, groups_for)
    except Exception:
        log.exception("training my own model failed")
        return False
    finally:
        me.lock.release()


def later(db):
    threading.Thread(target=maybe_train, args=(db,), name="own-model", daemon=True).start()


def standing() -> str:
    me = own()
    return "My own small model (which tools a request needs, trained on this laptop): " + ("in use; " if me.W is not None else "not in use yet; ") + (me.report or f"it needs {LEAST} jobs to learn from")


def _numbers(db) -> str:
    """For a check from outside: numbers only, never a request."""
    from ..tools import TOOLS
    jobs = jobs_of(db, {n: t.group for n, t in TOOLS.items()})
    count: dict[str, int] = {}
    for _, gs in jobs:
        for g in gs:
            count[g] = count.get(g, 0) + 1
    return json.dumps({"jobs": len(jobs), "sets": count})
