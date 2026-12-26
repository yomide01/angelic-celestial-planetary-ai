"""Going round in circles: the same call again and again, or A, B, A, B. First a warning, then the call isn't made any more.

After OpenJarvis' agents/loop_guard.py (github.com/open-jarvis/OpenJarvis, Apache-2.0), written anew. One difference: here a circle only counts when
the results are the same too. Scrolling down six times is work; clicking the same dead button six times is not.
"""
from __future__ import annotations

import hashlib
import json
import threading
from collections import deque


def _hash(*parts) -> str:
    return hashlib.sha256("\x00".join(map(str, parts)).encode("utf-8", "replace")).hexdigest()[:16]


class LoopGuard:
    SAME = 3                                     # so many identical calls with one result: warned; the next one is not made
    PERIODS = (2, 3)                             # A-B-A-B and A-B-C-A-B-C

    def __init__(self):
        self.seen: deque = deque(maxlen=12)      # (the call, the call with its result)
        self.counts: dict[str, int] = {}
        self.warned: set[str] = set()
        self.lock = threading.Lock()

    @staticmethod
    def _call(name: str, args) -> str:
        return _hash(name, json.dumps(args, sort_keys=True, default=str))

    def _circle(self) -> tuple[str, ...]:
        """The calls that go round, when the last ones do."""
        for p in self.PERIODS:
            last = list(self.seen)[-2 * p:]
            if len(last) == 2 * p and last[:p] == last[p:] and len({x[1] for x in last}) > 1:
                return tuple(x[0] for x in last[p:])
        return ()

    def before(self, name: str, args) -> str:
        """Why this call isn't made any more; "" = go ahead."""
        call = self._call(name, args)
        with self.lock:
            if f"same:{call}" in self.warned:
                return ("Not run: you have made exactly this call several times with the same result, and you were warned. Another tool, other words or another way is needed; "
                        "if there is none, tell the user what doesn't work.")
            ring = self._circle()
            if ring and call == ring[0] and "|".join(sorted(ring)) in self.warned:
                return ("Not run: you are going round in a circle between the same calls with the same results, and you were warned. Stop this way. Look at what is really there, "
                        "take a different way, or tell the user what doesn't work.")
        return ""

    def after(self, name: str, args, out: str) -> str:
        """A warning to put under the result; "" = none."""
        call = self._call(name, args)
        key = _hash(call, out[:600])
        with self.lock:
            self.seen.append((call, key))
            self.counts[key] = n = self.counts.get(key, 0) + 1
            if n >= (2 if out.startswith("Error") else self.SAME):
                if n >= self.SAME:
                    self.warned.add(f"same:{call}")
                return f"\n[This is the same call with the same result {n} times. Don't make it again: use what you have, or try a different way.]"
            ring = self._circle()
            if ring:
                mark = "|".join(sorted(ring))
                if mark not in self.warned:
                    self.warned.add(mark)
                    return "\n[You are going round in a circle: the same calls in turn, with the same results. Once more and they won't be run. Take a different way now.]"
        return ""

    def changed(self) -> None:
        """Something has really moved on (another page, a new word from the user): a call that failed may work now."""
        with self.lock:
            self.seen.clear()
            self.counts.clear()
            self.warned.clear()
