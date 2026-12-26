"""Long-term memory: every conversation, word for word, plus the facts Angelic learns about you.

It all lies in data/memory.vault, compressed and encrypted (memory_vault.py says how); only Angelic, under this Windows
account, can read it. Here is what he does with it: search it by words and by dates, pick up lasting facts from what you
say (no AI needed), and really forget what you want forgotten. The search knows forms of a word, everyday words for the same thing
("nuts" finds "groundnuts") and small spelling mistakes; it doesn't understand meaning.

  python -m angelic.memory backup <file>     a copy that opens on any computer with a passphrase you choose
  python -m angelic.memory restore <file>    bring it back (close Angelic first)
  python -m angelic.memory check             can everything be read? how big is it?
"""
from __future__ import annotations

import functools
import logging
import math
import re
import threading
import time
from bisect import bisect_right
from collections import Counter
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from . import memory_vault as mv

log = logging.getLogger("angelic.memory")

ALWAYS_KNOWN = ("profile", "preference")
CATEGORIES = ("profile", "preference", "person", "project", "routine", "other")
CHUNK = 512                    # messages searched as one long text
COMMON = 4000
WORD = re.compile(r"[^\W_]*")
PAUSE = 30 * 60_000            # half an hour of silence ends a conversation


class Memory:
    def __init__(self, path: Path):
        """`path` is where the old open database was (data/memory.db): if it is still there it is moved into the vault first."""
        path = Path(path)
        self.vault = mv.open_shared(path.with_suffix(".vault"))
        self.problem = self.vault.problem          # something the owner should know about ("" = all is well)
        self.on_learn = None                       # called with the texts of facts just picked up
        self._chunks: list[tuple] = []
        self._vocab: dict[int, tuple[int, frozenset]] = {}
        self._version = -1
        self._search_lock = threading.Lock()
        self._stems: dict[str, frozenset] = {}
        self.sweep = None                          # set by the `forget` tool: cleans the task list once the answer is given
        self._masked: tuple[float, list[str]] = (0.0, [])
        threading.Thread(target=_rules, name="memory-rules", daemon=True).start()       # 30 ms that neither the start nor a reply has to wait for
        if path.exists():
            try:
                before = self.vault.meta.get("old_db")
                mv.migrate(path, self.vault)
                if not before:
                    self._learn_from_the_past()
            except Exception as e:                 # the old one stays where it is; the next start tries again
                self.problem = f"I couldn't move my old memory into the encrypted file yet: {e}. Nothing is lost."
                log.exception("memory: the move of %s didn't finish", path.name)

    # ── conversation ──
    def add_message(self, role: str, content: str) -> int:
        content = _clean(content)                  # keys, passwords and card numbers never reach the disk
        until, words = self._masked
        if role == "assistant" and time.time() < until:        # "I've forgotten everything about X" mustn't write X down again
            for w in words:
                content = _whole(w).sub("[forgotten]", content)
            sweep, self.sweep = self.sweep, None
            if sweep:
                sweep()                            # the request and the answer were written to the task list after the forgetting
        i = self.vault.add_message(role, content)
        if role == "user":
            try:
                self.learn(content)
            except Exception:
                log.exception("memory: learning from a message failed")
        return i

    def recent_messages(self, limit: int = 40) -> list[dict]:
        if limit <= 0:
            return []
        v = self.vault
        if len(v.msgs) < limit:
            v.wait()
        with v.lock:
            return [{"role": m[2], "content": m[3]} for m in v.msgs[-limit:]]

    def find(self, query: str = "", since: int | None = None, until: int | None = None, k: int = 8, skip=()) -> list[tuple]:
        """The messages (number, ms, role, text) that fit best: rare words count most, then how many of the words are there,
        then how recent it is. `since` / `until` in ms. Without a date of its own the query is read for one ("yesterday")."""
        if since is None and until is None and (p := period(query)):
            got = self.find(p[2] or "", p[0], p[1], k, skip)
            if got:
                return got                         # (nothing in those days: "Tuesday" may just be a word in it)
        words = _words(query)
        words += [w for w in _words(_plainer(query)) if w not in words][:2]
        v = self.vault
        v.wait()
        with self._search_lock:
            msgs, chunks = self._index()
            lo, hi = since or 0, until or 1 << 62
            if not words:
                return [m for m in msgs if lo <= m[1] < hi and m[0] not in skip][-k:] if since or until else []
            hits: dict[int, dict[str, float]] = {}
            for w in words:
                for n, c in _places(_stem(w), msgs, chunks, lo, hi).items():
                    hits.setdefault(n, {})[w] = c
            other: dict[int, dict[str, float]] = {}
            if max(map(len, hits.values()), default=0) < len(words):       # nothing has all the words themselves: other words for the same thing count too, but less
                has = [self._stems_in(base, low) for base, low, _ in chunks]
                for w in words:
                    for stem, near in _akin(_stem(w)).items():
                        for n in _places(stem, msgs, [c for c, there in zip(chunks, has) if stem in there], lo, hi):
                            if w not in hits.get(n, ()) and other.setdefault(n, {}).get(w, 0) < near:
                                other[n][w] = near
                for n in [n for n, near in other.items() if n not in hits and (sum(near.values()) < 0.6 or sum(near.values()) < 0.3 * len(words))]:
                    del other[n]                   # too thin to be about the same thing
        if not hits and not other:
            return []
        seen_in = Counter(w for found in (hits, other) for one in found.values() for w in one)
        now, asked = time.time() * 1000, query.lower()
        mine = bool(re.search(r"\b(?:i|we) (?:said|say|told|tell|asked|ask|want)|\b(?:did|have) (?:i|we)\b", asked))
        yours = bool(re.search(r"\b(?:did|have) you\b|\byou (?:said|told|say)\b", asked))
        phrase, scored = " ".join(words), []
        rare = {w: 2.2 * math.log(1 + len(msgs) / n) for w, n in seen_in.items()}
        for n in hits.keys() | other.keys():
            one, near = hits.get(n, {}), other.get(n, {})
            i, ms, role, text = msgs[n]
            if i in skip:
                continue
            long = 0.48 + 0.0024 * min(len(text), 4000)
            s = sum([rare[w] * c / (c + long) for w, c in one.items()]) + sum([rare[w] * c * 0.6 / (1 + long) for w, c in near.items()])
            s *= (0.4 + 0.6 * (len(one) + sum(near.values())) / len(words)) * (1 + 0.35 * math.exp(-max(0, now - ms) / 86400_000 / 30))
            s *= 1.3 if (role == "user" and mine) or (role == "assistant" and yours) else 1
            if len(words) > 1 and phrase in text.lower():
                s *= 1.4
            scored.append((s, n))
        out, told = [], set()
        for _, n in sorted(scored, reverse=True):
            text = msgs[n][3].strip().lower()
            if text not in told:                   # the same order given twenty times is one answer
                told.add(text)
                out.append(msgs[n])
                if len(out) >= k:
                    break
        return out

    def _stems_in(self, base: int, low: str) -> frozenset:
        """The words of one long piece, each once: most of the other words for a thing are nowhere in it, so it needn't be looked through for them."""
        size, stems = self._vocab.get(base, (0, frozenset()))
        if size != len(low):
            stems = frozenset(map(_stem, set(re.findall(r"[^\W_]+", low))))
            self._vocab[base] = len(low), stems
        return stems

    def _index(self):
        """All messages in small letters, in long pieces: looking through 10,000 of them takes a few ms, so no other index is needed."""
        v = self.vault
        with v.lock:
            msgs, version = v.msgs[:], v.version
        if version != self._version:
            self._chunks, self._vocab, self._version = [], {}, version
        if self._chunks and len(self._chunks[-1][2]) < CHUNK:
            self._chunks.pop()                     # the last piece was still growing
        for base in range(len(self._chunks) * CHUNK, len(msgs), CHUNK):
            starts, pos, low = [], 0, []
            for m in msgs[base:base + CHUNK]:
                t = m[3].lower()
                starts.append(pos)
                low.append(t)
                pos += len(t) + 1
            self._chunks.append((base, "\n".join(low), starts))
        return msgs, self._chunks

    def conversation(self, number: int) -> list[tuple]:
        """The whole talk message `number` belongs to, up to half an hour of silence on either side."""
        self.vault.wait()
        with self.vault.lock:
            msgs = self.vault.msgs[:]
        n = next((i for i, m in enumerate(msgs) if m[0] == number), None)
        if n is None:
            return []
        a = b = n
        while a > 0 and msgs[a][1] - msgs[a - 1][1] < PAUSE:
            a -= 1
        while b + 1 < len(msgs) and msgs[b + 1][1] - msgs[b][1] < PAUSE:
            b += 1
        return msgs[a:b + 1]

    def around(self, number: int, n: int = 1) -> list[tuple]:
        talk = self.conversation(number)
        at = next((i for i, m in enumerate(talk) if m[0] == number), 0)
        return talk[max(0, at - n):at + n + 1]

    def hint(self, text: str, room: int = 1200) -> str:
        """When the user talks about the past, the exact words that fit, for the situation block: then even a model that
        doesn't think of calling `recall` knows. "" for every other request."""
        if not PAST.search(text or ""):
            return ""
        with self.vault.lock:
            last = {m[0] for m in self.vault.msgs[-2:] if m[3].strip() == text.strip()}
        p = period(text)
        if p and not _words(p[2]):
            found = self.find("", p[0], p[1], 4000, last)
            return f"From {p[3]} (cut short; `recall` gives every word):\n" + outline(found, room)[0] if found else ""
        found = self.find(text, k=4, skip=last)
        lines, used = [], 0
        for m in found:
            for x in self.around(m[0], 1 if m[2] == "assistant" else 0) if used == 0 else [m]:
                line = say(x, 260)
                if x[0] in last or line in lines or used + len(line) > room:
                    continue
                lines.append(line)
                used += len(line)
        return "Said earlier (exact words; `recall` gives the rest):\n" + "\n".join(lines) if lines else ""

    # ── facts ──
    def remember(self, text: str, category: str = "other", key: str = "", ms: int | None = None) -> int:
        """Keep a fact; its number. One that says the same is kept once, one about the same thing is replaced. 0 = not kept (a secret)."""
        return self.save_fact(text, category, key, ms)[0]

    def save_fact(self, text: str, category: str = "other", key: str = "", ms: int | None = None) -> tuple[int, str, list[tuple[int, str]]]:
        """(its number, the words it replaces or "", other facts that look like it: (number, words))."""
        text = re.sub(r"\s+", " ", _clean(text)).strip()
        category = category if category in CATEGORIES else "other"
        if not text or SECRET.search(text):
            return 0, "", []
        same = []
        if not key:                                # "The user's sister's name is Ada", written by a model, is the same fact
            same = catch(_as_said(text))
            key = same[0].key if len(same) == 1 else ""
        v = self.vault
        with v.lock:
            facts = list(v.facts.values())
            if key:
                old = next((f for f in facts if f[4] == key), None)
                if old:
                    if old[3].lower() in (text.lower(), same[0].text.lower() if same else ""):
                        return old[0], "", []
                    return self._replace(old, category, text, key, ms), old[3], []
            said = claim(text)                     # "test colour is maroon" after "test colour is turquoise"
            for f in sorted(facts, key=lambda f: -f[1]) if said else ():
                if key and f[4] and f[4].replace("color", "colour") != key:
                    continue                       # known to be two different things
                if (was := claim(f[3])) and was[:2] == said[:2] and f[3].lower() != text.lower():
                    if was[2] == said[2]:
                        return f[0], "", []
                    return self._replace(f, category if category != "other" else f[2], text, key or f[4], ms), f[3], []
            mine, no = self._stemmed(text), bool(NOT.search(text))
            for f in facts:
                theirs = self._stemmed(f[3])
                if f[3].lower() == text.lower():
                    return f[0], "", []
                if bool(NOT.search(f[3])) != no or min(len(mine), len(theirs)) < 2:
                    continue
                if mine <= theirs:
                    return f[0], "", []            # nothing new in it
                if theirs < mine and (not f[4] or not key):
                    return v.put_fact(category if category != "other" else f[2], text, key or f[4], ms, f[0]), "", []
            like = [(len(mine & t) / len(mine | t), f) for f in facts if (t := self._stemmed(f[3]) if mine else None)]
            like = [(f[0], f[3]) for near, f in sorted(like, key=lambda x: -x[0]) if near >= 0.5][:3]
            return v.put_fact(category, text, key, ms), "", like

    def _replace(self, old: tuple, category: str, text: str, key: str, ms: int | None) -> int:
        """The new words in the old one's place. What it said before stays in its history (vault.meta "was"), the last five."""
        v = self.vault
        with v.lock:
            if old[3].lower() != text.lower():
                was = {i: x for i, x in (v.meta.get("was") or {}).items() if int(i) in v.facts}
                was[str(old[0])] = [*was.get(str(old[0]), []), [old[1], old[3]]][-5:]
                v.set_meta(was=was)
            return v.put_fact(category, text, key, ms, old[0])

    def before(self, fact_id: int) -> list[tuple[int, str]]:
        """What a fact said earlier: (since when, words), the newest last."""
        with self.vault.lock:
            return [tuple(x) for x in (self.vault.meta.get("was") or {}).get(str(fact_id), [])]

    def forget_history(self, words: str = "", fact_ids=()) -> int:
        """Earlier words of facts go too: those with all these words in them, and everything of these facts. How many went."""
        rx, v, n, left = [_whole(w) for w in _words(words)], self.vault, 0, {}
        with v.lock:
            was = v.meta.get("was") or {}
            for i, olds in was.items():
                stay = [] if int(i) in fact_ids else [x for x in olds if not (rx and all(r.search(x[1]) for r in rx))]
                n += len(olds) - len(stay)
                if stay:
                    left[i] = stay
            if n:
                v.set_meta(was=left)
        return n

    def forget(self, fact_id: int) -> bool:
        self.forget_history(fact_ids=(fact_id,))   # (before the drop: that writes the file anew)
        return self.vault.drop((), (fact_id,))[1] > 0

    def recall(self, query: str, k: int = 8) -> list[tuple[int, str, str]]:
        """The facts that fit, best first. A word itself counts most, another word for the same thing less, one of the same field little;
        without any of the words themselves a fact needs enough of the others, so a question about something else finds nothing."""
        want = {_same(_stem(w)) for w in _words(query) + _words(_plainer(query))}
        hints = [fits for asks, fits in _hints() if asks.search(query or "")]
        if not want and not hints:
            return []
        with self.vault.lock:
            facts = [(f, self._stemmed(f[3])) for f in self.vault.facts.values()]
        common = Counter(w for _, s in facts for w in s & want)
        akin = {w: {_same(x): near for x, near in _akin(w, True).items()} for w in want}
        known = frozenset().union(*(s for _, s in facts)) if facts else frozenset()
        typo = {w: {x: 0.8 * near for x in known if len(x) > 3 and x[0] == w[0] and (near := _alike(w, x)) >= 0.66} for w in want if len(w) > 4 and w not in common}
        found = []
        for f, s in facts:
            near = {}
            for w in want - s:
                n = max([akin[w].get(x, 0) for x in s] + [typo.get(w, {}).get(x, 0) for x in s], default=0)
                if n:
                    near[w] = n
            hinted = any(h.search(f"{f[4]} | {f[3]}") for h in hints)
            if s & want or hinted or sum(near.values()) >= (0.5 if len(want) <= 5 else 0.9):
                found.append((f, s & want, near, hinted))
        soft = Counter(w for _, _, near, _ in found for w in near)
        scored = [(sum(math.log(1.5 + len(facts) / common[w]) for w in own) + sum(n * math.log(1.5 + len(facts) / soft[w]) for w, n in near.items())
                   + (1.2 if hinted else 0), f[1], f) for f, own, near, hinted in found]
        return [(f[0], f[2], f[3]) for _, _, f in sorted(scored, reverse=True)[:k]]

    def profile_facts(self, limit: int = 40) -> list[tuple[int, str, str]]:
        """What Angelic always has in mind, the newest first; your name and how to call you before everything."""
        with self.vault.lock:
            facts = [f for f in self.vault.facts.values() if f[2] in ALWAYS_KNOWN]
        facts.sort(key=lambda f: (f[4] not in ("callme", "name:me"), -f[1], -f[0]))
        return [(f[0], f[2], f[3]) for f in facts[:limit]]

    def facts(self) -> list[tuple[int, str, str]]:
        with self.vault.lock:
            return [(f[0], f[2], f[3]) for f in self.vault.facts.values()]

    def _stemmed(self, text: str) -> frozenset:
        got = self._stems.get(text)
        if got is None:
            if len(self._stems) > 2000:
                self._stems.clear()
            got = self._stems[text] = frozenset(_same(_stem(w)) for w in _words(text)) - {"user", "nam", "call"}       # (stems: these say nothing about whom)
        return got

    def learn(self, text: str, ms: int | None = None) -> list[int]:
        """Lasting things the owner says about themself become facts, without a model."""
        out, v = [], self.vault
        told = []
        m = SWAP.search(text) if len(text) < 200 else None
        if m:                                      # "no, it's Adaeze, not Ada": the last fact with that in it is put right
            new, was = _value(m[1], 3), _value(m[2], 3)
            with v.lock:
                fact = max((f for f in v.facts.values() if was and _whole(was).search(f[3]) and abs((ms or time.time() * 1000) - f[1]) < 86400_000),
                           key=lambda f: f[1], default=None)
            if fact and new and not SECRET.search(new):
                fixed = _whole(was).sub(lambda _: new, fact[3])
                key = fact[4].replace(was.lower(), new.lower())
                told.append(fixed)
                out.append(v.put_fact(fact[2], fixed, key, ms, fact[0]))
        fixing = bool(CORRECTING.search(text))
        for f in catch(text, ms):
            if f.gone:
                with v.lock:
                    ids = [x[0] for x in v.facts.values() if x[4] == f.key]
                v.drop((), ids)
                continue
            key = f.key
            if f.several:                          # you can have two brothers; but a name put right, or heard a little differently, is the same one
                with v.lock:
                    others = sorted((x for x in v.facts.values() if x[4].startswith(f.group + ":")), key=lambda x: -x[1])
                same = next((x for x in others if x[4] == f.key), None) or next(
                    (x for x in others if SequenceMatcher(None, x[4].rsplit(":", 1)[-1], f.key.rsplit(":", 1)[-1]).ratio() >= 0.8), None)
                if same is None and fixing and others:
                    same = others[0]
                if same is not None and same[4] != f.key:
                    out.append(v.put_fact(f.category, f.text, f.key, ms, same[0]))
                    told.append(f.text)
                    continue
            with v.lock:
                n = v.next_fact
                was_text = {x[0]: x[3] for x in v.facts.values()}
            i = self.remember(f.text, f.category, key, ms)
            if i and (i >= n or was_text.get(i) != f.text and v.facts[i][3] == f.text):
                out.append(i)
                told.append(f.text)
        for i, words in self._news(text, ms) if not told else ():
            out.append(i)
            told.append(words)
        if told:
            log.info("memory: picked up %d fact(s)", len(told))
            if self.on_learn:
                self.on_learn(told)
        return out

    def _news(self, text: str, ms: int | None = None) -> list[tuple[int, str]]:
        """"My test colour is maroon now", where the test colour was already known: the fact is brought up to date, without being asked to remember."""
        if len(text) > 700 or text.startswith("[") or _MADE_UP.search(text) or _WRITES.match(_FILL.sub("", text, 1)):
            return []
        out = []
        for s in re.findall(r"[^.!?;\n]+(?:[.](?=\S)[^.!?;\n]*)*[.!?;]*", text.replace("’", "'")):
            s = _FILL.sub("", s.strip(), 1)
            said = None if s.endswith("?") or _ASKS.match(s) or SECRET.search(s) or not re.match(r"my\b", s, re.I) else claim(s)
            if said is None:
                continue
            with self.vault.lock:
                facts = sorted(self.vault.facts.values(), key=lambda f: -f[1])
            old = next((f for f in facts if (was := claim(f[3])) and was[:2] == said[:2]), None)
            if old and claim(old[3])[2] != said[2]:
                words = f"\"{s.strip(' .!')}\" (told me on {_when(ms):%d %b %Y})"
                out.append((self._replace(old, old[2], words, old[4], ms), words))
        return out

    def _learn_from_the_past(self):
        """Once, after the move: what you had told Angelic all along, and nobody wrote down."""
        n = 0
        for m in [m for m in self.vault.msgs if m[2] == "user"]:
            n += len(self.learn(m[3], m[1]))
        log.info("memory: %d facts found in the old conversations", n)

    # ── forgetting ──
    def about(self, words: str) -> tuple[list[int], list[int]]:
        """The numbers of the messages and facts in which all these words stand, with the answers to those questions: "Maroon, boss." names nothing by itself."""
        rx = [_whole(w) for w in _words(words)]
        if not rx:
            return [], []
        self.vault.wait()
        with self.vault.lock:
            msgs, facts = self.vault.msgs[:], list(self.vault.facts.values())
        got, answers = [], False
        for m in msgs:
            fits = all(r.search(m[3]) for r in rx)
            answers = fits if m[2] == "user" else answers
            if fits or answers:
                got.append(m[0])
        return got, [f[0] for f in facts if all(r.search(f[3]) for r in rx)]

    def last_exchange(self) -> tuple[list[int], list[int]]:
        """What was said just before the present request ("forget that"), with that request, and the facts taken from it."""
        with self.vault.lock:
            msgs, facts = self.vault.msgs[-40:], list(self.vault.facts.values())
        asked = [i for i, m in enumerate(msgs) if m[2] == "user"][-2:]
        if not asked:
            return [], []
        return [m[0] for m in msgs[asked[0]:]], [f[0] for f in facts if f[1] >= msgs[asked[0]][1]]

    def forget_these(self, msg_ids: list[int], fact_ids: list[int], words: str = "") -> tuple[int, int]:
        """Out of the file, not only out of sight."""
        self._masked = (time.time() + 180, _words(words))
        history = self.forget_history(words, set(fact_ids))
        got = self.vault.drop(msg_ids, fact_ids)
        if history and got == (0, 0):
            self.vault.renew()
        self._stems.clear()
        with self._search_lock:
            self._chunks, self._vocab = [], {}
        return got

    def wipe(self) -> tuple[int, int, list[str]]:
        """Everything he ever remembered: (messages, facts, files that couldn't be deleted)."""
        got = self.vault.wipe()
        self.sweep, self._masked = None, (0.0, [])
        self._stems.clear()
        with self._search_lock:
            self._chunks, self._vocab = [], {}
        return got

    def stats(self) -> dict:
        v = self.vault
        v.wait()
        return {"messages": len(v.msgs), "facts": len(v.facts), "bytes": v.size()}

    def close(self):
        self.vault.close()


# ── words ──
_STOP = set("""the and for you your yours are with that this these those what whats which who whom how can could would should please about from have
has had was were will just into did does do done is am be been being it its of to in on at as an or if so we us our me my mine he she him her his
they them their there here then than when where why say said says tell told ask asked talk talked talking remember recall angelic angelic any all some
not no yes okay ok im ive ill dont didnt know thing things something anything everything ever again also up out by get got""".split())


def _words(text: str) -> list[str]:
    """The words that say what it is about (names and numbers too), each once."""
    out = []
    for w in re.findall(r"[^\W_]+", re.sub(r"['’](?:s|m|re|ve|ll|d|t)\b", "", text.lower())):
        if len(w) > 1 and w not in _STOP and w not in out:
            out.append(w)
    return out[:16]


def _stem(w: str) -> str:
    """trades, traded, trading -> trad; studies, study -> studi. Rough, but the same for all forms."""
    if len(w) <= 3 or not w.isascii():
        return w
    if w.endswith("ies") or w.endswith("ied"):
        return w[:-3] + "i"
    for end in ("ingly", "ing", "edly", "ed"):
        if w.endswith(end) and len(w) - len(end) >= 3 and re.search(r"[aeiouy]", w[:-len(end)]):
            w = w[:-len(end)]
            if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "lsz":
                w = w[:-1]
            break
    else:
        if w.endswith("s") and w[-2] not in "sui":
            w = w[:-1]
    if len(w) > 3 and w.endswith("e"):
        w = w[:-1]
    return w[:-1] + "i" if len(w) > 3 and w.endswith("y") else w


SAME = {a: words[0] for words in (("mother", "mum", "mom", "mama", "mummy", "mommy"), ("father", "dad", "daddi", "papa"), ("born", "birthday", "birthdai"),
        ("home", "liv", "hous", "stay", "stai", "resid"), ("studi", "school", "universiti", "uni", "colleg"), ("favourit", "favorit"),
        ("work", "job"), ("lik", "lov", "prefer", "enjoi"), ("wif", "spous"), ("sister", "sis"), ("brother", "bro")) for a in words}


def _same(stem: str) -> str:
    return SAME.get(stem, stem)


# Other words for the same thing, as people here say them (British, American, Nigerian). A line is one thing; "a: b c" means that b and c are
# kinds of a: asked for one, the other is found, but a question about cashews doesn't find groundnuts.
AKIN = """groundnut peanut
nut: groundnut peanut cashew almond walnut hazelnut tigernut
food: rice jollof bean yam eba garri amala fufu semo bread meat chicken fish beef egg spaghetti noodle indomie suya plantain dodo akara moimoi soup stew egusi ogbono okro efo pizza shawarma burger salad vegetarian vegan
food meal dish cuisine eat
eat chop
swallow: eba amala fufu semo
drink: tea coffee juice beer wine malt zobo coke fanta milk alcohol soda
fruit: mango orange banana apple pineapple pawpaw watermelon guava
meat: beef chicken goat pork turkey suya
seafood: fish shrimp prawn crab crayfish
allergic allergy react reaction intolerant
sick ill unwell
medicine drug medication tablet pill prescription
illness condition: asthma diabetes malaria ulcer hypertension migraine epilepsy sickle
doctor physician hospital clinic
dentist tooth teeth
glasses spectacle eyesight lens
gym exercise workout fitness
pet animal: dog cat parrot rabbit puppy kitten goat fish
dog puppy
cat kitten
family relative: mother father sister brother wife husband son daughter uncle aunt cousin nephew niece grandmother grandfather
sibling: brother sister twin
parent: mother father
child: son daughter baby
child kid pikin
grandmother grandma granny
grandfather grandpa
wife husband spouse partner marry marriage wedding
girlfriend boyfriend babe
friend buddy pal paddy padi
job work occupation profession career employ employer office company
boss oga manager supervisor
colleague coworker teammate
salary wage income earn stipend pay
money cash naira fund
bank account
owe debt loan borrow
buy purchase
rent landlord landlady tenant
home house apartment flat accommodation hostel address reside live
town city hometown village
car vehicle automobile
car: toyota honda camry corolla mercedes benz lexus kia hyundai nissan
bike motorcycle motorbike okada
bus danfo brt
tricycle keke
traffic holdup gridlock
petrol fuel diesel
electricity nepa phcn disco power light
generator gen inverter
phone handset mobile smartphone cellphone
phone: iphone samsung tecno infinix itel redmi xiaomi nokia
laptop computer pc
laptop: hp dell lenovo macbook thinkpad asus acer
airtime recharge
school university college campus polytechnic study course degree
course: mathematics physics chemistry biology engineering law economics accounting history
lecturer teacher professor tutor
exam test jamb waec neco
graduate graduation convocation
language: yoruba igbo hausa english french pidgin spanish arabic german
language speak
religion: christian christianity muslim islam church mosque
church parish worship
trip travel journey vacation holiday visit
flight plane airport fly
film movie cinema
music song
music: afrobeat gospel highlife amapiano rap hiphop jazz reggae fuji
instrument: guitar piano drum violin saxophone keyboard trumpet
sport: football basketball tennis swimming volleyball athletics boxing
football soccer
team club
team club football: arsenal chelsea barcelona liverpool manchester madrid eagles
support follow fan
colour: red blue green yellow purple pink black white brown grey maroon turquoise teal
hobby pastime
trouser pant jean
shoe sneaker footwear trainer
clothes outfit wear cloth
fridge refrigerator
television tv
shop store
gift present
problem issue wahala trouble
angry vex annoy
scare afraid fear phobia
dislike hate
favourite like
begin start resume
finish end
appointment meeting meet
birthday born birth
wake rise alarm
sleep bed bedtime
deadline due submit submission
weight heavy weigh
book novel
read study
beverage drink
breakfast morning
lunch afternoon
dinner supper
shoe foot
size big
owner own landlord
hair barber salon
name surname nickname
country nationality
nigeria: lagos abuja ibadan kano enugu jos benin owerri ilorin abeokuta kaduna calabar uyo warri akure
ghana: accra kumasi
england britain uk: london manchester birmingham
america usa: york texas california houston atlanta chicago
insect: spider mosquito cockroach ant bee"""
# Words of one field: two of them together say as much as one good one.
FIELDS = """eat food diet avoid allergic cook taste hungry ingredient
health sick doctor hospital medicine allergic asthma pain blood genotype
home live address street estate area neighbourhood rent
work job office boss salary client staff business colleague
money salary bank save budget debt spend price cost
school exam lecturer course level semester student
travel flight visa passport airport trip abroad country
family wife husband child parent sibling
church pastor pray service sunday
electricity power light nepa generator inverter
tall height metre
morning wake alarm early
night sleep late bed
car drive petrol mechanic driver"""
IRREGULAR = {a: b for b, all_ in {"buy": "bought", "eat": "ate eaten", "drive": "drove driven drives", "teach": "taught", "child": "children", "wife": "wives", "tooth": "teeth", "pay": "paid", "spend": "spent",
             "fly": "flew flown flies", "sleep": "slept asleep", "wake": "woke woken", "wear": "wore worn", "sell": "sold", "sing": "sang sung", "run": "ran", "write": "wrote written", "drink": "drank drunk",
             "swim": "swam", "speak": "spoke spoken", "meet": "met", "owe": "owing", "feel": "felt", "break": "broke broken", "colour": "color colors", "favourite": "favorite",
             "marry": "married marries", "neighbour": "neighbor", "sick": "sickness", "foot": "feet", "allergic": "allergies allergy"}.items() for a in all_.split()}


# Two words that are one thing, before the question is taken apart
PHRASES = ((r"\bwork(?:ing|s)? out\b", "workout"), (r"\b(?:get|got|gets|getting) paid\b", "salary"), (r"\b(?:get|got|gets|getting) up\b", "wake"), (r"\b(?:go|goes|going|went) to bed\b", "sleep"),
           (r"\bgo[- ]slow\b", "traffic"), (r"\bmobile number\b", "phone number"), (r"\bhold[- ]?up\b", "traffic"), (r"\bwell known as\b", "called"))


def _plainer(query: str) -> str:
    for rx, word in PHRASES:
        query = re.sub(rx, word, query or "", flags=re.I)
    return query


@functools.lru_cache(1)
def _table() -> tuple[dict, dict, dict]:
    """(stem: {stem of another word for it: how near}, the same for fields, odd form: its stem)."""
    near: dict[str, dict[str, float]] = {}
    fields: dict[str, dict[str, float]] = {}
    odd = {_stem(a): _stem(b) for a, b in IRREGULAR.items()}

    def put(table, a, b, how):
        for x, y in ((a, b), (b, a)):
            if x != y:
                table.setdefault(x, {})[y] = max(how, table.get(x, {}).get(y, 0))
    for line in AKIN.splitlines():
        heads, _, kinds = line.rpartition(":")
        heads, kinds = [_stem(w) for w in heads.split()], [_stem(w) for w in kinds.split()]
        for i, a in enumerate(heads or kinds):
            for b in kinds if heads else kinds[i + 1:]:
                put(near, a, b, 0.7)
    for a, b in odd.items():
        put(near, a, b, 0.95)
        for x, how in list(near.get(b, {}).items()):
            if odd.get(x) != b:
                put(near, a, x, how)
    for a, b in SAME.items():                      # (what counts as one word among the facts is that in the messages too)
        put(near, a, b, 0.8)
    for line in FIELDS.splitlines():
        words = [_stem(w) for w in line.split()]
        for i, a in enumerate(words):
            for b in words[i + 1:]:
                put(fields, a, b, 0.3)
    return near, fields, odd


@functools.lru_cache(512)
def _akin(stem: str, field: bool = False) -> dict[str, float]:
    """The stems that mean (nearly) the same as this one, the nearest first; with field=True also those that only belong to the same field."""
    near, fields, _ = _table()
    alike = {stem} | ({a for a, b in SAME.items() if b == stem} if field else set())       # (a fact's words come as the first of their line in SAME)
    out: dict[str, float] = {}
    for a in alike:
        for table in (near, fields) if field else (near,):
            for b, how in table.get(a, {}).items():
                out[b] = max(how, out.get(b, 0))
    out.pop(stem, None)
    return dict(sorted(out.items(), key=lambda x: -x[1]))


def _alike(a: str, b: str) -> float:
    """How much two words look alike, by their groups of three letters: a name spelled a little differently is about 0.7-0.9."""
    if abs(len(a) - len(b)) > 3:
        return 0.0
    x, y = ({w[i:i + 3] for i in range(len(w) - 2)} for w in (f"^{a}$", f"^{b}$"))
    return 2 * len(x & y) / (len(x) + len(y))


# What a question is after, when its words don't stand in the fact: (the question, what the fact's key and words look like)
HINTS = (
    (r"\bwho am i\b|\bmy (?:full |first )?name\b", r"^(?:name:me|callme)\b"),
    (r"\bhow old am i\b|\bmy age\b", r"^(?:age|birthday:me)\b"),
    (r"\bwhere (?:do|am) i (?:\w+ )?(?:live|living|stay|staying|based|from)\b|\bmy (?:address|city|town|hometown)\b", r"^(?:home|from)\b"),
    (r"\b(?:do i do|i do) (?:for (?:a )?(?:living|work|money)|to earn)\b|\bmy (?:job|profession|career|occupation)\b|\bwhere do i work\b", r"^(?:job:|job |work |my:(?:job|occupation|profession|company|business))"),
    (r"\b(?:can'?t|cannot|shouldn'?t|should|must|can) i (?:not |never )?(?:eat|avoid|drink)\b|\bi (?:can'?t|cannot|shouldn'?t|mustn'?t|should avoid) (?:eat|drink|eating)\b|\bsafe for me to eat\b|\bbad for me\b",
     r"^(?:allergy|noeat|nodrink)|\ballerg|\bintoleran"),
    (r"\bmy (?:hobb(?:y|ies)|interests)\b|\bi (?:do|like) for fun\b|\bmy (?:free|spare) time\b", r"^(?:like:|fav:|fan:)"),
    (r"\bmy (?:family|relatives|people)\b", r"^name:(?!me\b)"),
    (r"\bmy (?:daily )?(?:routine|habits?)\b|\bmy (?:usual|normal) day\b", r"^habit:"),
    (r"\b(?:am i|i am|i'm) (?:studying|reading in school)\b|\bdo i (?:study|school)\b", r"^(?:study|school|my:(?:course|department|faculty|school|university|major|level))\b"),
)


@functools.lru_cache(1)
def _hints() -> list:
    return [(re.compile(a, re.I), re.compile(b, re.I)) for a, b in HINTS]


def _places(stem: str, msgs: list, chunks: list, lo: int, hi: int) -> dict[int, int]:
    """Which messages have this word in any form, and how often."""
    met, out = 0, {}
    head = stem[:-1] if stem[-1] in "iy" and len(stem) > 3 else stem
    fits: dict[str, bool] = {}                     # every form of the word is judged once
    for base, low, starts in reversed(chunks):
        if met > COMMON:                           # a word that is everywhere says little: its newest places are enough
            break
        if msgs[base + len(starts) - 1][1] < lo or msgs[base][1] >= hi:
            continue
        end = 0
        while (pos := low.find(head, end)) >= 0:   # (str.find is ten times quicker here than a regex)
            end = WORD.match(low, pos).end()
            form = low[pos:end]
            ok = fits.get(form)
            if ok is None:
                ok = fits[form] = _stem(form) == stem
            if ok and (pos == 0 or not low[pos - 1].isalnum()):
                n = base + bisect_right(starts, pos) - 1
                if lo <= msgs[n][1] < hi:
                    met += 1
                    out[n] = out.get(n, 0) + 1
    return out


_OUR = re.compile(r"^((?:dis|un|mis|re|multi)?(?:colo|favo|neighbo|behavio|flavo|hono|labo|humo|harbo|rumo|vapo|armo|odo|parlo|endeavo|savio))u?r", re.I)


def _spelt(word: str) -> str:
    """The word in British and American spelling: he writes "color" about your "colour", and forgetting means both."""
    w = re.escape(word)
    if _OUR.match(word):
        return _OUR.sub(r"\1u?r", w)
    if re.fullmatch(r"gr[ae]y\w*", word, re.I):
        return "gr[ae]y" + w[4:]
    if re.fullmatch(r"(?:kilo|centi|milli)?(?:cent|theat|met|lit|fib)(?:re|er)", word, re.I):
        return w[:-2] + "(?:re|er)"
    return re.sub(r"i[sz](?=(?:e[drs]?|ing|ations?|ers?)$)", "i[sz]", w, flags=re.I) if len(word) > 6 else w


def _whole(word: str) -> re.Pattern:
    return re.compile(rf"(?<!\w){_spelt(word)}(?=(?:['’]?s)?(?!\w))", re.I)


def _clean(text) -> str:
    from .core.redact import redact
    return redact(text).encode("utf-8", "replace").decode("utf-8")


# ── days ──
PAST = re.compile(
    r"\b(?:yesterday|last (?:night|week|month|year|time|mon|tues|wednes|thurs|fri|satur|sun)\w*|(?:days?|weeks?|months?|hours?|minutes) ago|the other day|"
    r"earlier (?:today|on)|(?:did|have|had) (?:i|we|you) (?:ever |already )?(?:say|said|tell|told|ask|asked|do|done|talk|talked|discuss|discussed|mention|mentioned|promise|promised)|"
    r"(?:i|we|you) (?:said|told|asked|talked|discussed|mentioned|promised)|(?:do|can) you (?:still )?(?:remember|recall)|remind me (?:what|who|when|where)|"
    r"(?:last|previous|past|old|earlier) (?:chats?|conversations?|talks?)|what (?:did|have) (?:i|we)\b)", re.I)
NUMBER = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)} | {
    "a": 1, "an": 1, "couple of": 2, "a couple of": 2, "few": 3, "a few": 3, "several": 5}
_N = r"(\d{1,3}|" + "|".join(sorted(NUMBER, key=len, reverse=True)) + ")"
_DAY = r"(mon|tues|wednes|thurs|fri|satur|sun)day"
_PART = r"(?:\s+(?:in the\s+)?(morning|afternoon|evening|night))?"
HOURS = {"morning": (0, 12), "afternoon": (12, 18), "evening": (17, 24), "night": (18, 29)}


def _day_of(t: str, now: datetime):
    """(first moment, moment after, where it stands in t) of one day or stretch of days in the past; None = none is named."""
    from .core.when import DAY_MONTH, FEASTS, MONTH_DAY, MONTHS
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    one = timedelta(days=1)

    def day(d, m, part=None):
        a, b = HOURS.get(part or "", (0, 24))
        return d + timedelta(hours=a), d + timedelta(hours=b), m.span()

    def latest(month, dom, year=None):
        for y in [int(year)] if year else [now.year, *range(now.year - 1, now.year - 5, -1)]:
            try:
                d = datetime(y, month, dom)
            except ValueError:
                continue
            if year or d <= now:
                return d
        return None
    if m := re.search(r"\b(?:the )?day before yesterday" + _PART, t):
        return day(today - 2 * one, m, m[1])
    if m := re.search(r"\blast night\b", t):
        return day(today - one, m, "night")
    if m := re.search(r"\byesterday" + _PART, t):
        return day(today - one, m, m[1])
    if m := re.search(rf"\b(?:about |around )?{_N} (minute|hour|day|week|month|year)s? (?:ago|back)\b", t):
        n, u = NUMBER.get(m[1]) or int(m[1]), m[2]
        if u in ("minute", "hour"):
            at = now - timedelta(**{u + "s": n})
            wide = timedelta(minutes=15 if u == "minute" else 45)
            return at - wide, at + wide, m.span()
        d = today - timedelta(days=n * {"day": 1, "week": 7, "month": 30, "year": 365}[u])
        wide = {"day": 0, "week": 3, "month": 15, "year": 60}[u]
        return d - wide * one, d + (wide + 1) * one, m.span()
    if m := re.search(rf"\b(?:(?:in|over|for|during|within) )?(?:the |these )?(?:last|past) (?:{_N} )?(minute|hour|day|week|month|year)s\b", t):
        n = (NUMBER.get(m[1]) or int(m[1])) if m[1] else 3
        return now - timedelta(minutes=n * {"minute": 1, "hour": 60, "day": 1440, "week": 10080, "month": 43200, "year": 525600}[m[2]]), now + one, m.span()
    if m := re.search(r"\b(last|this|past) (week|month|year)\b", t):
        a = {"week": today - now.weekday() * one, "month": today.replace(day=1), "year": today.replace(month=1, day=1)}[m[2]]
        if m[1] == "this":
            return a, now + one, m.span()
        b = {"week": a - 7 * one, "month": (a - one).replace(day=1), "year": a.replace(year=a.year - 1)}[m[2]]
        return b, a, m.span()
    if m := re.search(rf"\b(?:on |last |this past )*{_DAY}{_PART}\b", t):
        back = (now.weekday() - ["mon", "tues", "wednes", "thurs", "fri", "satur", "sun"].index(m[1])) % 7 or 7
        return day(today - back * one, m, m[2])
    if m := re.search(r"\b(?:earlier )?(?:today|(this) (morning|afternoon|evening)|tonight)\b", t):
        return day(today, m, m[2])
    if m := re.search(r"\b(?:on )?(20\d\d)-(\d{1,2})-(\d{1,2})\b", t):
        d = latest(int(m[2]), int(m[3]), m[1]) if 1 <= int(m[2]) <= 12 else None
        return day(d, m) if d else None
    for rx, dom, mon, yr in ((MONTH_DAY, 2, 1, 3), (DAY_MONTH, 1, 2, 3)):
        if m := rx.search(t):
            d = latest(MONTHS.index(m[mon][:3]) + 1, int(m[dom]), m[yr])
            return day(d, m) if d else None
    if m := re.search(r"\b(?:on )?(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", t):           # day/month, the way it's written here
        y = m[3] and (int(m[3]) + 2000 if len(m[3]) == 2 else int(m[3]))
        d = latest(int(m[2]), int(m[1]), y) if 1 <= int(m[2]) <= 12 else None
        return day(d, m) if d else None
    if m := re.search(r"\b(?:on )?the (\d{1,2})(?:st|nd|rd|th)" + _PART, t):
        d = today
        for _ in range(62):
            if d.day == int(m[1]):
                return day(d, m, m[2])
            d -= one
        return None
    for words, month, dom in FEASTS:
        if m := re.search(words, t):
            return day(latest(month, dom), m)
    if m := re.search(r"\b(?:in|during|last|back in) (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*(?:,? (20\d\d))?\b", t):
        a = latest(MONTHS.index(m[1]) + 1, 1, m[2])
        return (a, (a + 32 * one).replace(day=1), m.span()) if a else None
    return None


def period(text: str, now: datetime | None = None) -> tuple[int, int, str, str] | None:
    """(from, until, the text without the date, the date in plain words); ms. None = the text names no time in the past."""
    now, t = now or datetime.now(), (text or "").lower()
    if len(t) != len(text or ""):
        text = t
    got = None
    if m := re.search(r"\b(?:from|between) (.{3,30}?) (?:to|and|until|till|-) (.{3,30})", t):
        a, b = _day_of(m[1], now), _day_of(m[2], now)
        if a and b and a[0] < b[1]:
            got = a[0], b[1], (m.start(), m.start(2) + b[2][1])
    if got is None:
        got = _day_of(t, now)
        if got and (m := re.search(r"\bsince\s+(?:the\s+)?$", t[:got[2][0]])):
            got = got[0], now + timedelta(days=1), (m.start(), got[2][1])
    if got is None:
        return None
    a, b, (i, j) = got
    last = b - timedelta(seconds=1)
    words = f"{a:%a %d %b %Y}" + ("" if last.date() == a.date() else f" to {min(last, now):%a %d %b %Y}")
    return int(a.timestamp() * 1000), int(b.timestamp() * 1000), re.sub(r"\s+", " ", text[:i] + " " + text[j:]).strip(), words


# ── showing it ──
def say(m: tuple, room: int = 0) -> str:
    """One message as a line: its number, when, who, and the words."""
    text = m[3] if not room or len(m[3]) <= room else m[3][:room].rstrip() + " ..."
    return f"#{m[0]} {datetime.fromtimestamp(m[1] / 1000):%d %b %H:%M} {'User' if m[2] == 'user' else 'You'}: {text}"


def outline(msgs: list[tuple], room: int = 6000) -> tuple[str, int]:
    """Many messages in little room: what was asked, and how each ended. (text, how many requests didn't fit)"""
    pairs: list[list] = []
    for m in msgs:
        if m[2] == "user" or not pairs:
            pairs.append([m, None])
        else:
            pairs[-1][1] = m
    each = max(90, min(400, room // max(1, len(pairs)) - 4))
    lines, used, day = [], 0, ""
    for i, (a, b) in enumerate(pairs):
        at = datetime.fromtimestamp(a[1] / 1000)
        flat = re.sub(r"\s+", " ", a[3]).strip()
        line = f"#{a[0]} {at:%H:%M} {'' if a[2] == 'user' else 'You: '}{flat[:each * 3 // 5]}"
        if b and each - len(line) > 20:
            line += " -> " + re.sub(r"\s+", " ", b[3].split("\n[task ")[0])[:each - len(line)].strip()
        if f"{at:%a %d %b}" != day:
            day = f"{at:%a %d %b}"
            line = f"-- {day} --\n{line}"
        if used + len(line) + 1 > room:
            return "\n".join(lines), len(pairs) - i
        lines.append(line)
        used += len(line) + 1
    return "\n".join(lines), 0


# ── what the owner says about themself ──
SECRET = re.compile(r"pass ?(?:word|code|phrase)|\bpwd\b|\bpin\b|\botp\b|\bcv[vc]\b|\bbvn\b|\bnin\b|account number|\b(?:atm|credit|debit|bank|sim) card|card number|"
                    r"\bapi\b|\bsecret|\btokens?\b|private key|(?:seed|recovery) phrase|\[hidden|\[secret|\[card|one[- ]time code|security (?:code|question)", re.I)
NOT = re.compile(r"\b(?:not|never|no longer|doesn'?t|don'?t|hates?|dislikes?|can'?t|isn'?t|aren'?t)\b", re.I)
CORRECTING = re.compile(r"^\W*(?:(?:angelic)\W+)?(?:no+|nah|nope|wrong|actually|sorry|correction|i meant?)\b|\bnot\b|\bi meant\b|\bchanged? (?:it|that|my)\b|\bthat'?s wrong\b", re.I)
SWAP = re.compile(r"\b(?:it'?s|it is|that'?s|(?:his|her|the) name(?: is|'?s)|i said|i meant|spelled|called) ([^\W\d_][\w'’ -]{1,40}?),? (?:and )?not ([^\W\d_][\w'’ -]{1,40}?)[.! ]*$", re.I)
_FILL = re.compile(r"^\W*(?:(?:angelic|hey|hi|hello|please|pls|okay|ok|well|so|and|also|but|then|actually|no+|nah|nope|yes|yeah|oh|sorry|sir|by the way|btw|fyi|for your information|"
         r"just so you know|you should know|for the record|(?:can|could|will) you (?:please )?remember|remember|(?:please )?(?:take )?note|know|keep in mind|don'?t forget|"
         r"i (?:already )?(?:told|said)(?: you)?|i meant?|because|cause|as for me|personally|honestly|to be honest|me)\b(?:\s+that\b)?[\s,.:!-]*)*", re.I)
_ASKS = re.compile(r"(?:who|whose|what|when|where|why|how|which|do|does|did|is|are|am|was|can|could|would|will|should|shall|if|unless|suppose|let|let's|lets)\b", re.I)
_MADE_UP = re.compile(r"\b(?:pretend|imagine|role.?play|act as|act like|story|poem|for example|as if)\b", re.I)
_WRITES = re.compile(r"(?:write|compose|draft|type|translate|reply|send|post|email|message|text|say|tell|create|generate|read|summari[sz]e|fix|correct)\b", re.I)
_RELS = {"sister": 1, "brother": 1, "mother": 0, "mum": 0, "mom": 0, "father": 0, "dad": 0, "wife": 0, "husband": 0, "girlfriend": 0, "boyfriend": 0, "fiancee": 0,
         "fiance": 0, "son": 1, "daughter": 1, "uncle": 1, "aunt": 1, "aunty": 1, "auntie": 1, "cousin": 1, "nephew": 1, "niece": 1, "grandmother": 0, "grandma": 0,
         "grandfather": 0, "grandpa": 0, "friend": 1, "best friend": 0, "boss": 0, "manager": 0, "lecturer": 1, "supervisor": 0, "teacher": 1, "pastor": 0, "roommate": 1,
         "neighbour": 1, "neighbor": 1, "business partner": 0, "partner": 0, "child": 1, "baby": 1, "dog": 1, "cat": 1, "pet": 1}      # 1 = there can be several
_REL = r"((?:(?:little|younger|small|big|bigger|older|elder|twin|only|baby|first|second|last|late|step|immediate) )*)(" + "|".join(sorted(_RELS, key=len, reverse=True)) + ")"
_NOT_NAMES = set("""i i'm im i'll angelic angelic god jesus christmas easter monday tuesday wednesday thursday friday saturday sunday january february march april may june july august
september october november december whatsapp facebook instagram youtube google chrome windows telegram spotify netflix is a an the not very so and or who that he she they in on at to
from for with has have was will wants want needs said says called calls just now here there also always never still about because when if merry happy birthday it this my""".split())
_CUT = r"\s*(?:[,;:!?()\n\"]|\.(?:\s|$)|\s(?:but|because|cause|so that|please|can you|could you|then|okay|ok|not|instead of|by the way|thanks|thank you|though|sir|angelic|now|you know|abeg|if|since|which|who)\b)"
_JOBS = (r"student|engineer|developer|trader|teacher|lecturer|doctor|nurse|lawyer|designer|programmer|coder|writer|author|musician|singer|rapper|producer|pastor|graduate|founder|"
         r"entrepreneur|business ?(?:man|woman|owner)|accountant|driver|artist|photographer|videographer|fresher|freelancer|scientist|researcher|analyst|christian|muslim|vegetarian|"
         r"vegan|barber|tailor|chef|cook|farmer|banker|architect|pharmacist|electrician|mechanic|technician|marketer|manager|consultant|corper|undergraduate|footballer|gamer")
_TONGUES = r"yoruba|igbo|hausa|english|french|pidgin|spanish|german|arabic|chinese|portuguese|edo|efik|ibibio|tiv|urhobo|fulani|swahili"
_NOTHING = re.compile(r"^(?:it|this|that|these|those|them|you|your|u|him|her|how|what|when|where|the way|one|to (?:know|see|ask|say|tell|do (?:it|that|this))|"
                      r"(?:the |a )?(?:first|second|third|last|other|next|new|old|former|latter|previous)(?: one)?$|.*\bones?$|.*\b(?:your|you|u)\b)", re.I)


class Found:
    __slots__ = ("key", "category", "text", "several", "gone", "group")

    def __init__(self, key, category, text, several=False, gone=False):
        self.key, self.category, self.text, self.several, self.gone = key.lower(), category, text, several, gone
        self.group = self.key.rsplit(":", 1)[0]


def _value(s: str, words: int = 12, end: str = "") -> str:
    """The part that is the answer: up to the next clause, at most so many words."""
    s = re.split(_CUT + (f"|\\s(?:{end})\\b" if end else ""), s.strip(" '\"“”‘’:-"), maxsplit=1, flags=re.I)[0].strip(" .'\"“”‘’-")
    return s if s and len(s.split()) <= words else ""


def _name(s: str) -> str:
    s = _value(s, 4, "and|is|was|he|she|they|i|we|my|has|have|will|from|in|at|on|for|to|with|as|or|when|sing|said|says|wants|loves|likes")
    w = s.split()
    if not w or len(w) > 4 or w[0].lower() in _NOT_NAMES or re.search(r"\d", s) or NOT.search(s) or len(s) < 2:
        return ""
    return " ".join(x[:1].upper() + x[1:] for x in w)


def _place(s: str) -> str:
    s = re.sub(r"^the\s+(?=[A-Z])", "", _value(s, 7, "and|with|for|i|my|we|as|while|when|until|right"))
    if not s or re.match(r"(?:bed|my|a|an|the|this|that|here|there|your|his|her|touch|shape|fear|peace|front|love|trouble|school|class|charge|need|it|between|home|one|\d)\b", s, re.I):
        return ""
    return s[:1].upper() + s[1:]


_THEIRS = re.compile(r"^(?:(?:the )?user|he|she|they) (is|are|has|have|doesn't|does not|don't|(?:really |also |now |currently )?(?:like|love|hate|enjoy|prefer|dislike|live|work|study|studie|speak|support|come|stay|own)s?)\b", re.I)


def _as_said(text: str) -> str:
    """A fact in a model's words ("The user's favorite color is now teal", "User lives in Jos") the way its owner would say it."""
    t = text.replace("’", "'").strip()
    if m := re.match(r"^\"(.+)\" \(told me on [^)]*\)$", t, re.S):
        t = m[1]
    if m := re.match(r"^(?!https?\b)([A-Za-z][\w' -]{1,40}): (\S.*)$", t):
        t = f"my {m[1]} is {m[2]}"
    t = re.sub(r"^(?:(?:the )?user(?:'s|s'|(?= name is))|his|her|their)\b", "my", t, flags=re.I)
    if m := _THEIRS.match(t):
        verb = m[1].lower()
        verb = {"is": "am", "are": "am", "has": "have", "doesn't": "don't", "does not": "don't"}.get(verb) or re.sub(r"studies$", "study", verb).removesuffix("s")
        t = f"i {verb}{t[m.end():]}"
    t = re.sub(r"\bfavorite\b", "favourite", re.sub(r"\bcolor\b", "colour", t, flags=re.I), flags=re.I)
    t = re.sub(r"^my (.{2,50}?) (?:has |have )?(?:now )?(?:been )?changed (?:from .{1,40}? )?to\b", r"my \1 is", t, flags=re.I)
    return re.sub(r"^(my .{2,50}?) (?:now (is|are)|(is|are) (?:now|currently|actually))\b", lambda m: f"{m[1]} {m[2] or m[3]}", t, flags=re.I)


# things one has one of: a new value takes the place of the old one
_ONE = re.compile(r"\b(?:colour|name|nickname|number|address|size|username|handle|e-?mail|model|brand|goal|team|bank|network|course|level|title|budget|price|salary|height|weight|age|deadline|date|time|birthday|"
                  r"job|school|church|hometown|time ?zone|genotype|type|group|theme|target|version|status|language|car|phone|laptop|computer|tv|bike|city|country|department|employer|company|hostel|room|gym)$|"
                  r"\bfavourite\b", re.I)


def claim(text: str) -> tuple[frozenset, str, str] | None:
    """(what it is about, which side of it, the value) of "my X is Y" when there can be one Y at a time; None = not such a statement."""
    m = re.match(r"^(my |the )?(.{2,50}?) (?:is|are) (.+)$", _as_said(text).strip(" .!"), re.I | re.S)
    if not m:
        return None
    own, m = (m[1] or "").lower() == "my ", {1: m[2], 2: m[3]}
    if NOT.search(m[2]) or len(m[1].split()) > 6 or re.search(r"\b(?:who|that|which|and|is|when|if)\b", m[1], re.I):
        return None
    what, value = m[1].strip().lower(), re.sub(r"^(?:now|currently|actually)\s+|\s+(?:now|these days|at the moment)$", "", _value(m[2], 10), flags=re.I).lower()
    about = frozenset(_stem(w) for w in re.findall(r"[^\W_]+", re.sub(r"'s\b", "", what)))
    if not value or not about or _NOTHING.match(value) or any(_RELS.get(w) for w in re.findall(r"[a-z]+", re.sub(r"'s\b", "", what))):      # (one can have two sisters)
        return None
    where = re.match(r"(on|at|in|by)\b", value)
    if re.fullmatch(r"boss|manager|supervisor|landlord|landlady|pastor|roommate", what) and re.match(r"(?:Mr|Mrs|Ms|Miss|Dr|Prof|Pastor)\b|[A-Z][a-z]+(?: [A-Z][a-z]+)*$", m[2]):
        return about, "who", value
    if where and not own:                          # ("Chike is in Lagos", "Chike is in the kitchen")
        return None
    if where:                                      # "my exam is on Monday" and "... is in the big hall" don't contradict each other
        when = re.search(r"\d|(?:mon|tues|wednes|thurs|fri|satur|sun)day|to(?:day|morrow|night)|week|month|january|february|march|april|\bmay\b|june|july|august|september|october|november|december|noon|morning|evening", value)
        return (about, "when" if when else "where", value) if what.split()[-1] not in _RELS else None
    return (about, "what", value) if _ONE.search(what) else None


def _likes(m, _) -> list:
    how, verb, what = (m[1] or "").lower().strip(), m[2].lower(), _value(m[3], 14)
    if not what or _NOTHING.match(what) or len(what) < 3:
        return []
    bad = bool(re.search(r"hate|dislike|can'?t stand|don'?t|do not|never", f"{how} {verb}"))
    over = bool(re.search(r"\b(?:any ?more|any longer)$", what)) or "no longer" in how
    what = re.sub(r"\s*\b(?:any ?more|any longer|a lot|so much|very much|too|as well|well well)$", "", what).strip()
    if verb.startswith("prefer"):
        core = re.split(r"\s(?:to|over|than|rather|when|for|in|on|instead)\b", what)[0].split()
        key = "prefer:" + (core[-1] if 1 < len(core) <= 3 else " ".join(core))
        return [Found(key, "preference", f"Prefers {what}" if not bad else f"Doesn't prefer {what}")]
    key = "like:" + " ".join(_stem(w) for w in _words(what)[:5])
    if over:
        return [Found(key, "preference", "", gone=True)]
    word = {"hate": "Hates", "dislike": "Dislikes", "can't stand": "Can't stand", "cant stand": "Can't stand"}.get(verb, "Doesn't like" if bad else {"love": "Loves", "enjoy": "Enjoys"}.get(verb, "Likes"))
    return [Found(key, "preference", f"{word} {what}")] if key != "like:" else []


def _birthday(m, _):
    whose, what, value = m[1] or "", "anniversary" if "anni" in m[3].lower() else "birthday", _value(m[4], 6)
    value = re.sub(r"^(?:on|the)\s+", "", value, flags=re.I)
    if not re.search(r"\d|christmas|new year", value, re.I) or not re.search(r"[a-z]{3}|/|-", value, re.I) or re.search(r"\b(?:days?|weeks?|months?|hours?)\b", value):
        return []
    if not whose:
        return [Found(f"{what}:me", "profile", f"{what.capitalize()}: {value}")]
    whose = whose.strip()
    return [Found(f"{what}:{whose}", "person", f"{whose[:1].upper()}{whose[1:]}'s {what}: {value}")]


def _call(m, _):
    who = _value(m[2], 3, "and|when|from|because|whenever|or|at")
    if not who or re.match(r"(?:a|an|the|back|later|when|at|on|in|tomorrow|today|tonight|if|by|up|out|again|once|for|with|it|that|this|crazy|to|and|using|through|via|anytime|whenever|every|\d)\b", who, re.I):
        return []
    if m[1]:
        return [Found("notcall:" + who, "profile", f"Doesn't want to be called \"{who}\"")]
    return [Found("callme", "profile", f"Wants to be called \"{who}\"")]


def _relative(m, _):
    adj, rel, name = m[1].strip().lower(), m[2].lower(), _name(m[3])
    if not name:
        return []
    who = f"{adj} {rel}".strip()
    several = bool(_RELS[rel]) and not re.search(r"twin|only", adj)
    return [Found(f"name:{rel}" + (f":{name.split()[0]}" if several else ""), "person", f"{who[:1].upper()}{who[1:]}'s name: {name}", several)]


def _at(key, category, text, pick, group=1):
    """A rule whose value is a name or a place: {} in `text`."""
    def do(m, _):
        v = pick(m[group])
        return [Found(key.format(v), category, text.format(v))] if v else []
    return do


def _upto(n: int):
    return lambda s: "" if _NOTHING.match(v := _value(s, n)) else v


def _study(m, _):
    what, where = _value(m[1] or "", 6, "at|in the|and|for|with|on"), _place(m[2] or "")
    if re.match(r"(?:for|now|my|the|a|an|hard|with|this|that|it|about|at|in|on|all|today|tonight|right)\b", what, re.I):
        what = ""
    out = [Found("study", "profile", f"Studies {what}")] if what else []
    return out + ([Found("school", "profile", f"School: {where}")] if where else [])


def _job(m, _):
    what = _value(m[1], 9, "and|who|at the moment")
    return [Found("job:" + re.search(_JOBS, what, re.I)[0].lower(), "profile", f"Is {what}")] if what and re.search(_JOBS, what, re.I) else []


def _project(m, _):
    name = _value(m[3], 5, "and|for|with|in|that")
    return [Found("project:" + name, "project", f"Working on {m[1].strip()} called {name}")] if name else []


def _mine(m, _):
    what, v = m[1].lower(), re.sub(r"^(?:now|currently|actually)\s+", "", _value(m[2], 7), flags=re.I)
    return [Found("my:" + what, "profile", f"{what[:1].upper()}{what[1:]}: {v}")] if v and not re.match(r"(?:not|very|too|so|slow|bad|good|the|on|at|in|over|closed|boring|hard|far|that|it|to)\b", v, re.I) else []


def _favourite(m, _):
    what = re.sub(r"\s+(?:now|currently|these days)$", "", _value(m[1], 5).lower()).replace("color", "colour")
    v = re.sub(r"^(?:now|currently|actually)\s+", "", _value(m[2], 10), flags=re.I)
    return [Found("fav:" + what, "preference", f"Favourite {what}: {v}")] if what and v and not _NOTHING.match(v) else []


def _abstains(m, _):
    verb, v = m[1].lower(), _value(m[2] or "", 6)
    if v and _NOTHING.match(v) or not v and verb == "eat":
        return []
    return [Found(f"no{verb}:{v}", "preference", f"Doesn't {verb} {v}".strip())]


def _habit(m, _):
    said = _value(m[0].strip(), 18)
    return [Found("habit:" + " ".join(sorted(_stem(w) for w in _words(re.sub(r"\d\S*(?: ?[ap]\.?m)?", "", said))[:4])), "routine", f"Their routine: \"{said}\"")] if len(said.split()) > 3 else []


_I = r"i(?:'| a)?m"
RULES = (
    (r"my (?:full |real |first |sur|last )?name(?:'s| is|s) (?!is\b)(.+)", _at("name:me", "profile", "Name: {}", _name)),
    (r"(?:you (?:can|should|may|must) |just |always |from now on,? )*(don'?t |do not |never |stop )?(?:call(?:ing)?|address(?:ing)?) me (?:as )?(.+)", _call),
    (r"i (?:want|would like|'d like|prefer) (?:you )?(don'?t )?(?:to (?:be called|call me)|being called) (.+)", _call),
    (r"my " + _REL + r"(?:['’]?s)? name(?:'s| is|s) (.+)", _relative),
    (r"my " + _REL + r"(?:['’]s| is) (?:called|named) (.+)", _relative),
    (r"i have (?:a|an|one) " + _REL + r" (?:called|named|whose name is) (.+)", _relative),
    (r"my (?:((?:\w+ )?(?:" + "|".join(sorted(_RELS, key=len, reverse=True)) + r"))['’]?s )?((?:wedding )?)(birthday|birth date|date of birth|anniversary)(?:'s| is|s)(?: on)? (.+)", _birthday),
    (r"(?:i was|i'm|i am) born (?:on|in) (?=[^,.]*\d)(.+)", _at("birthday:me", "profile", "Born: {}", _upto(6))),
    (r"i (?:currently |now )?(?:live|stay|reside|moved) (?:in|at|to) (.+)", _at("home", "profile", "Lives in {}", _place)),
    (rf"(?:i (?:come|am|'m)|{_I}) from (.+)", _at("from", "profile", "From {}", _place)),
    (rf"(?:i study|{_I} studying|i (?:school|go to school)|{_I} (?:a|an) (?:[\w-]+ ){{0,3}}student) ?((?:(?!at\b|in\b)[\w&-]+ ?){{0,6}})(?:(?:at|in) (.+))?", _study),
    (rf"{_I} ((?:a|an) .+)", _job),
    (r"i work (?:at|for|with|in) (.+)", _at("work", "profile", "Works at {}", _place)),
    (r"i work as (?:a |an )?(.+)", _at("job", "profile", "Works as {}", _upto(6))),
    (rf"{_I} (\d{{1,2}})(?: years? old|yrs? old)\b", lambda m, ms: [Found("age", "profile", f"Was {m[1]} years old in {_when(ms):%B %Y}")]),
    (r"my favou?rite (.{2,40}?) (?:is|are|has always been|(?:has |have )?(?:now )?changed to) (.+)", _favourite),
    (rf"(?:{_I}) allergic to (.+)", _at("allergy:{}", "profile", "Allergic to {}", _upto(8))),
    (r"i (?:don'?t|do not|never|can'?t) (eat|drink|smoke)(?: (.+))?$", _abstains),
    (rf"i (?:can )?speak ((?:{_TONGUES})\b.*)", _at("speaks", "profile", "Speaks {}", _upto(8))),
    (r"i (?:support|am a fan of|'m a fan of) (.+)", _at("fan:{}", "preference", "Supports {}", _upto(5))),
    (r"i ((?:really |always |usually |normally |generally |just |also |do |don'?t (?:really )?|do not (?:really )?|never |no longer )*)(prefer|like|love|enjoy|hate|dislike|can'?t stand) (?!to be called|being called|you to|me\b)(.+)", _likes),
    (rf"(?:{_I} (?:building|working on|developing|creating|writing|making)|i (?:have|run|own|started)) ((a|an|my) (?:[\w-]+ ){{1,4}}?)(?:called|named) (.+)",
     _project),
    (r"my (course|department|faculty|school|university|major|job|occupation|profession|religion|tribe|state of origin|nationality|goal|dream|level|church|company|brand|business|shoe size|height|blood group|time ?zone)(?: name)? is (?:called |named )?(.+)", _mine),
    (r"(?:(?:on |every |each )(?:day|morning|evening|night|week|weekday|weekend|(?:mon|tues|wednes|thurs|fri|satur|sun)days?),? i (?!want|need|will)|i (?:usually|normally|always|often|mostly) (?!want|need|say|tell|told|ask|said)|"
     r"i (?:wake up|get up|go to bed|sleep|resume|close(?: from work)?) (?:at|by|around) ).+", _habit),
)


@functools.lru_cache(1)
def _rules() -> list:
    return [(re.compile(rx, re.I), do) for rx, do in RULES]


_NAMED = re.compile(r"\b[Mm]y " + _REL + r"(?: is called| is named|,? (?:his|her|their|whose|the) name is|,)? ([A-Z][a-z'’]+(?: [A-Z][a-z]+)?)")
_KEEP = re.compile(r"^\W*(?:(?:angelic|hey|please|pls|ok(?:ay)?|and|also|so|now|i want you to|i need you to|(?:can|could|will) you(?: please)?)\W+)*"
                   r"(?:remember|note|keep in mind|don'?t forget|memori[sz]e|save (?:it )?in your memory)\s*(?:that\b|this\s*[:,]|:|(?=(?:my|i|i'm|we|our)\b))[\s:,]*(.+)", re.I | re.S)
_NO_FACT = re.compile(r"(?:to|when|whenever|always|never|this rule|the rule|how|what|why|who|where|it|one|time|day|me|from now on|next time|song|part)\b", re.I)


def _when(ms) -> datetime:
    return datetime.fromtimestamp(ms / 1000) if ms else datetime.now()


def catch(text: str, ms: int | None = None) -> list[Found]:
    """The lasting facts in one message of the owner's. Rules, not guesses: a sentence counts when it begins as a statement about
    themself; questions, made-up things, texts to be written and anything near a secret don't."""
    text = (text or "").replace("’", "'").strip()
    if not text or text.startswith("[") or _MADE_UP.search(text):
        return []
    out: dict[str, Found] = {}
    keep = _KEEP.match(text) if len(text) < 1500 else None
    talk = "" if len(text) > 700 or _WRITES.match(_FILL.sub("", text, 1)) and not keep else text
    for s in re.findall(r"[^.!?;\n]+(?:[.](?=\S)[^.!?;\n]*)*[.!?;]*", talk):
        s = s.strip()
        if not s or SECRET.search(s) or not _KEEP.match(s) and (s.endswith("?") or _ASKS.match(_FILL.sub("", s, 1))):
            continue
        for part in re.split(r",?\s+(?:and|but|because|while)\s+(?=(?:i|i'm|my)\b)", s, flags=re.I):
            part = _FILL.sub("", part, 1)          # "Angelic, please remember that my ..." -> "my ..."
            for rx, do in _rules():
                m = rx.match(part)
                if m and (got := do(m, ms)):
                    out.update((f.key, f) for f in got)
                    break
    words = re.findall(r"[^\W\d_]+", text)
    if words and sum(w[0].isupper() for w in words) < 0.6 * len(words) or len(words) < 6:       # (not a Title Where Every Word Is Big)
        for m in _NAMED.finditer(text[:1500]):
            for f in _relative(m, ms):
                out.setdefault(f.key, f)
    if keep and not out and not SECRET.search(keep[1]):
        clause = re.split(r"\n\n|(?<=[.!])\s+(?=(?:now|then|please|open|also)\b)", keep[1].strip(), maxsplit=1, flags=re.I)[0].strip(" .!?")
        if not _NO_FACT.match(clause) and 3 <= len(clause.split()) <= 80:
            f = Found("", "other", f"\"{clause}\" (told me on {_when(ms):%d %b %Y})")
            out[clause] = f
    return list(out.values())


# ── from the terminal ──
def _passphrase(twice: bool) -> str:
    """Typed by the owner, never shown, kept or logged."""
    import getpass
    import sys
    if not sys.stdin.isatty():
        raise SystemExit("Type this command yourself in a terminal window: it asks you for a passphrase.")
    one = getpass.getpass("Passphrase (nothing shows while you type): ")
    if twice:
        if len(one) < 10:
            raise SystemExit("Too short: use at least 10 characters, best a few words you won't forget.")
        if getpass.getpass("The same again: ") != one:
            raise SystemExit("The two weren't the same. Nothing was saved.")
    return one


def backup(path: Path, to: Path, passphrase: str) -> tuple[int, int]:
    """A copy of the memory at `path`, locked with a passphrase. Works while Angelic runs."""
    if Path(to).exists():
        raise FileExistsError(f"{to} is already there; choose another name")
    return mv.Vault(Path(path).with_suffix(".vault"), write=False).save_copy(Path(to), passphrase)


def restore(path: Path, source: Path, passphrase: str) -> tuple[int, int]:
    """Everything in the backup that isn't in the memory at `path` any more. What is there now stays."""
    old = mv.Vault(Path(source), passphrase, write=False, strict=True)
    v = mv.open_shared(Path(path).with_suffix(".vault"))
    try:
        if v.path != Path(path).with_suffix(".vault"):
            raise mv.VaultBusy("Angelic is running. Close him first (tray menu, Quit), then do this again")
        return v.merge(old.msgs, list(old.facts.values()), old.meta)
    finally:
        v.close()


def main(args: list[str]) -> int:
    from .config import DATA
    here = DATA / "memory.db"
    what = args[0] if args else ""
    try:
        if what == "backup" and len(args) == 2:
            to = Path(args[1]).expanduser().resolve()
            if to.exists():
                raise FileExistsError(f"{to} is already there; choose another name")
            m, f = backup(here, to, _passphrase(True))
            print(f"Saved {m} messages and {f} facts to {to} ({to.stat().st_size / 1024:.0f} KB), and checked it.\n"
                  "Keep it on a USB stick or another computer. Without the passphrase nobody can open it, not even you.")
        elif what == "restore" and len(args) == 2:
            source = Path(args[1]).expanduser().resolve()
            if not source.exists():
                raise FileNotFoundError(f"there is no file {source}")
            m, f = restore(here, source, _passphrase(False))
            print(f"Brought back {m} messages and {f} facts. What Angelic already had is untouched.")
        elif what == "check":
            v = mv.Vault(here.with_suffix(".vault"), write=False, strict=True)
            print(f"All readable: {len(v.msgs)} messages, {len(v.facts)} facts, {v.size() / 1024:.0f} KB on the disk.")
        else:
            print(__doc__.split("\n\n")[-1])
            return 2
    except (mv.VaultError, OSError) as e:
        print(f"Not done: {e}.")
        return 1
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
