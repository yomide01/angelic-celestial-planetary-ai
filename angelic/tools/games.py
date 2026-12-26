"""Games and puzzles, computed instead of guessed.

Why this exists: Angelic once lost tic-tac-toe because a language model picked each move from a picture. A board game is
an exact problem, so code looks ahead here and the model only says which game it is.

- `game_move`: a position goes in, the best move and the reason come out. Every move is checked against the rules.
- `play_game`: plays a whole game in Angelic's browser by itself: read the board, think, click, check that the move
  landed, wait for the answer, until the game is really over. No model call per move; "stop" ends it at once.
"""
from __future__ import annotations

import logging
import math
import random
import re
import time
from functools import lru_cache
from itertools import combinations, product

from . import request_of, tool

log = logging.getLogger("angelic.games")


class GameError(ValueError):
    """A position or move that can't be: said to the model in plain words."""


class _TimeUp(Exception):
    pass


def spot(r: int, c: int) -> str:
    return f"r{r + 1}c{c + 1}"


def _spot_of(text: str) -> tuple[int, int] | None:
    m = re.fullmatch(r"\W*r(?:ow)?\W*(\d+)\W*c(?:ol(?:umn)?)?\W*(\d+)\W*", str(text).strip(), re.I) or \
        re.fullmatch(r"\W*(\d+)\s*[,;x ]\s*(\d+)\W*", str(text).strip())
    return (int(m.group(1)) - 1, int(m.group(2)) - 1) if m else None


def _rows(board) -> list[list[str]]:
    """A board as the models write it (lines, a list, 'X.O/...', with | and - drawn in) as rows of cells."""
    if isinstance(board, (list, tuple)):
        lines = [r if isinstance(r, str) else " ".join(str(x or ".") for x in r) for r in board]
    else:
        text = str(board or "").replace("\\n", "\n").strip("\n")
        lines = re.split(r"\n|/|;", text) if re.search(r"\n|/|;", text) else [text]
    out = []
    for ln in lines:
        if re.fullmatch(r"[\s\-+=|]*", ln) and re.search(r"[-+=]{3}", ln) and not re.fullmatch(r"(\s*-){3,}\s*", ln):
            continue                                     # a ruled line between the rows
        if "|" in ln:
            cells = [x.strip() or "." for x in ln.strip().strip("|").split("|")]
        elif "," in ln:
            cells = [x.strip() or "." for x in ln.split(",")]
        elif len(ln.split()) > 1:
            cells = ln.split()
        else:
            cells = list(ln.strip())
        if cells:
            out.append(cells)
    if out and len({len(r) for r in out}) != 1:
        raise GameError("the rows of the board don't have the same length: " + ", ".join(str(len(r)) for r in out))
    return out


# ───────────────────────── games for two ─────────────────────────
class TwoPlayer:
    """What every two-player game here offers. A state is (cells, turn, ...): one character per cell, '.' = empty."""
    name, rows, cols, first, second = "", 0, 0, "X", "O"
    aka: dict[str, str] = {}

    def start(self):
        raise NotImplementedError

    def moves(self, s) -> list:
        raise NotImplementedError

    def play(self, s, m):
        raise NotImplementedError

    def result(self, s) -> str | None:
        """The winner's symbol, 'draw', or None while the game goes on."""
        raise NotImplementedError

    def best(self, s, seconds: float = 3.0) -> tuple:
        """(move, reason)"""
        raise NotImplementedError

    def other(self, p: str) -> str:
        return self.second if p == self.first else self.first

    def clicks(self, m) -> list[int]:
        """The cells to click, in order, to make this move."""
        return [m]

    def say(self, s, m) -> str:
        return spot(*divmod(m, self.cols))

    def read_move(self, s, text: str):
        rc = _spot_of(text)
        if rc is None and str(text).strip().isdigit():
            rc = divmod(int(text) - 1, self.cols)
        if rc is None or not (0 <= rc[0] < self.rows and 0 <= rc[1] < self.cols):
            raise GameError(f"I can't read the move {text!r}: write it like r1c3 (row 1, column 3)")
        return rc[0] * self.cols + rc[1]

    def show(self, s) -> str:
        return "\n".join(" ".join(s[0][r * self.cols:(r + 1) * self.cols]) for r in range(self.rows))

    def parse(self, board, turn: str = ""):
        rows = _rows(board)
        if len(rows) != self.rows or len(rows[0]) != self.cols:
            raise GameError(f"{self.name} here needs {self.rows} rows of {self.cols}, got {len(rows)} of {len(rows[0]) if rows else 0}")
        cells = "".join(self._symbol(x) for r in rows for x in r)
        return (cells, self._turn(cells, turn))

    def _symbol(self, x: str) -> str:
        x = str(x).strip()
        if x in ("", ".", "_", "-", "*", "?", "~", "·", " ") or x.lower() in ("empty", "e", "none", "null"):
            return "."
        if x.isdigit() and x not in ("0",) and not (set("12") & set(self.aka)):
            return "."                                       # a numbered empty cell
        up = self.aka.get(x.lower(), x.upper())
        if up not in (self.first, self.second):
            raise GameError(f"{x!r} isn't a piece in {self.name}: use {self.first}, {self.second} and . for empty")
        return up

    def _turn(self, cells: str, turn: str) -> str:
        a, b = cells.count(self.first), cells.count(self.second)
        if str(turn or "").strip():
            t = self._symbol(str(turn).split()[0])
            if t == ".":
                raise GameError(f"whose turn is it: {self.first} or {self.second}?")
            if abs(a - b) > 1 or (a - b == 1 and t == self.first) or (b - a == 1 and t == self.second):
                raise GameError(f"the board has {a} {self.first} and {b} {self.second}: it can't be {t}'s turn, so a piece was "
                                "read wrongly. Look at the board again.")
            return t
        if a - b not in (0, 1):
            raise GameError(f"the board has {a} {self.first} and {b} {self.second}: that can't happen in turns. Look at the board "
                            "again, or say whose turn it is.")
        return self.first if a == b else self.second


@lru_cache(None)
def _lines(rows: int, cols: int, k: int) -> tuple:
    out = []
    for r in range(rows):
        for c in range(cols):
            for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
                if 0 <= r + dr * (k - 1) < rows and 0 <= c + dc * (k - 1) < cols:
                    out.append(tuple((r + dr * i) * cols + c + dc * i for i in range(k)))
    return tuple(out)


@lru_cache(None)
def _through(rows: int, cols: int, k: int) -> tuple:
    at = [[] for _ in range(rows * cols)]
    for n, ln in enumerate(_lines(rows, cols, k)):
        for i in ln:
            at[i].append(n)
    return tuple(map(tuple, at))


class KRow(TwoPlayer):
    """k in a row on any board: tic-tac-toe (solved outright), gomoku and everything between (searched)."""
    aka = {"0": "O", "x": "X", "o": "O", "×": "X", "✕": "X", "✖": "X", "❌": "X", "○": "O", "⭕": "O", "◯": "O", "●": "X", "b": "X", "w": "O"}

    def __init__(self, rows: int = 3, cols: int = 3, k: int = 3):
        self.rows, self.cols, self.k = rows, cols, k
        self.name = "tic-tac-toe" if k < 5 else "gomoku"
        self.lines, self.at = _lines(rows, cols, k), _through(rows, cols, k)
        self._value: dict = {}
        self._hope: dict = {}

    def start(self):
        return ("." * (self.rows * self.cols), "X")

    def moves(self, s):
        return [] if self.result(s) else [i for i, x in enumerate(s[0]) if x == "."]

    def play(self, s, m):
        if not 0 <= m < len(s[0]) or s[0][m] != ".":
            raise GameError(f"{spot(*divmod(m, self.cols))} isn't free")
        return (s[0][:m] + s[1] + s[0][m + 1:], self.other(s[1]))

    def result(self, s):
        cells = s[0]
        for ln in self.lines:
            a = cells[ln[0]]
            if a != "." and all(cells[i] == a for i in ln):
                return a
        return None if "." in cells else "draw"

    # small boards: every line of play to the end
    def value(self, s) -> int:
        """For the side to move: >0 it wins (more = sooner), 0 a draw with best play, <0 it loses."""
        got = self._value.get(s)
        if got is None:
            res = self.result(s)
            if res:
                got = 0 if res == "draw" else -100 if res != s[1] else 100
            else:
                got = max(-self.value(self.play(s, m)) for m in self.moves(s))
                got -= (got > 0) - (got < 0)
            self._value[s] = got
        return got

    def hope(self, s, me: str) -> float:
        """How well `me` does from here against someone who plays anything: separates moves that are equal in theory."""
        key = (s, me)
        if key not in self._hope:
            res = self.result(s)
            if res:
                got = 0.5 if res == "draw" else float(res == me)
            elif s[1] == me:
                got = max(self.hope(self.play(s, m), me) for m in self._good(s))
            else:
                ms = self.moves(s)
                got = sum(self.hope(self.play(s, m), me) for m in ms) / len(ms)
            self._hope[key] = got
        return self._hope[key]

    def _good(self, s) -> list:
        vals = [(-self.value(self.play(s, m)), m) for m in self.moves(s)]
        top = max(vals)[0]
        if top > 0:
            return [m for v, m in vals if v == top]
        return [m for v, m in vals if (v < 0) == (top < 0) and (top == 0 or v == top)]

    def best(self, s, seconds=3.0):
        me, them = s[1], self.other(s[1])
        if self.result(s):
            raise GameError("the game is already over")
        wins = [m for m in self.moves(s) if self.result(self.play(s, m)) == me]
        if wins:
            return wins[0], f"it wins now: {self.k} in a row"
        blocks = [m for m in self.moves(s) if self.result((s[0][:m] + them + s[0][m + 1:], me)) == them]
        if len(s[0]) <= 9:
            m = max(self._good(s), key=lambda m: (self.hope(self.play(s, m), me), m == len(s[0]) // 2))
            v = -self.value(self.play(s, m))
            what = ("wins by force" if v > 0 else "can't be beaten from here (a draw at worst)" if v == 0 else
                    "the position is lost against perfect play; this holds out longest")
            return m, ("it stops their win; " if m in blocks else "") + what + " (every line of play was checked)"
        return self._deep(s, seconds, blocks)

    # bigger boards: threats first, then a search
    def _deep(self, s, seconds, blocks):
        k, at, nlines = self.k, self.at, len(self.lines)
        cells = [0 if x == "." else 1 if x == s[1] else -1 for x in s[0]]
        mine, theirs = [0] * nlines, [0] * nlines
        for i, v in enumerate(cells):
            for ln in at[i] if v else ():
                (mine if v > 0 else theirs)[ln] += 1
        near = [[j for j in range(len(cells)) if j != i and max(abs(i // self.cols - j // self.cols),
                                                                 abs(i % self.cols - j % self.cols)) <= 2] for i in range(len(cells))]
        if not any(cells):
            return (self.rows // 2) * self.cols + self.cols // 2, "the centre is part of the most lines"
        worth = [0] + [7 ** n for n in range(1, k + 1)]
        end, nodes = time.time() + max(0.3, seconds), [0]
        total = [sum(worth[a] if not b else -worth[b] if not a else 0 for a, b in zip(mine, theirs))]

        def put(i, v):
            cells[i] = v
            side, opp = (mine, theirs) if v > 0 else (theirs, mine)
            for ln in at[i]:
                o, n = opp[ln], side[ln]
                if not o:
                    total[0] += v * (worth[n + 1] - worth[n])
                elif not n:
                    total[0] += v * worth[o]
                side[ln] = n + 1

        def take(i):
            v, cells[i] = cells[i], 0
            side, opp = (mine, theirs) if v > 0 else (theirs, mine)
            for ln in at[i]:
                o = opp[ln]
                side[ln] = n = side[ln] - 1
                if not o:
                    total[0] -= v * (worth[n + 1] - worth[n])
                elif not n:
                    total[0] -= v * worth[o]

        def ranked(v, width):
            """The moves worth trying for side v: a win, else the only answers to a win, else the best attack / defence."""
            side, opp = (mine, theirs) if v > 0 else (theirs, mine)
            seen, out, must = set(), [], []
            for i, x in enumerate(cells):
                if not x:
                    continue
                for j in near[i]:
                    if cells[j] or j in seen:
                        continue
                    seen.add(j)
                    a = d = 0
                    for ln in at[j]:
                        if not opp[ln]:
                            n = side[ln]
                            if n == k - 1:
                                return [(1e9, j)], True
                            a += worth[n + 1]
                        if not side[ln]:
                            n = opp[ln]
                            if n == k - 1:
                                must.append(j)
                            d += worth[n + 1]
                    out.append((a * 1.1 + d, j))
            if must:
                return [(1e8, j) for j in dict.fromkeys(must)], False
            out.sort(reverse=True)
            return out[:width], False

        def forced(v, depth):
            """Can v win by threats that must be answered each time? The first move of it, or None."""
            nodes[0] += 1
            if nodes[0] % 64 == 0 and time.time() > end:
                raise _TimeUp
            side, opp = (mine, theirs) if v > 0 else (theirs, mine)
            tries, now = ranked(v, 14)
            if now:
                return tries[0][1]
            if depth == 0:
                return None
            for _, j in tries:
                put(j, v)
                try:
                    holes = {i for ln in at[j] if side[ln] == k - 1 and not opp[ln] for i in self.lines[ln] if not cells[i]}
                    if len(holes) >= 2:
                        theirs_first = any(opp[ln] == k - 1 and not side[ln] for ln in range(nlines))
                        if not theirs_first:
                            return j
                    if len(holes) == 1:
                        h = holes.pop()
                        put(h, -v)
                        try:
                            if forced(v, depth - 1) is not None:
                                return j
                        finally:
                            take(h)
                finally:
                    take(j)
            return None

        def search(v, depth, alpha, beta):
            nodes[0] += 1
            if nodes[0] % 64 == 0 and time.time() > end:
                raise _TimeUp
            tries, now = ranked(v, 9 if depth > 2 else 7)
            if now:
                return 1e9 + depth
            if not tries:
                return 0
            if depth <= 0:
                return total[0] * v + tries[0][0] * 0.5
            top = -9e18
            for _, j in tries:
                put(j, v)
                got = -search(-v, depth - 1, -beta, -alpha)
                take(j)
                if got > top:
                    top = got
                alpha = max(alpha, got)
                if alpha >= beta:
                    break
            return top

        first, _ = ranked(1, 14)
        if not first:
            first = [(0, i) for i, x in enumerate(cells) if not x]
        choice, why = first[0][1], "it builds the most lines and breaks the most of theirs"
        if len(blocks) == 1:
            return blocks[0], f"it stops their {k} in a row, the only way to stay in the game"
        try:
            snap = (cells[:], mine[:], theirs[:], total[0])
            got = None
            for d in range(1, 7):
                got = forced(1, d)
                if got is not None:
                    return got, "it wins by force: every threat after it must be answered until one can't be"
            depth = 1
            while depth < 12:
                scored = []
                alpha = -9e18
                for _, j in sorted(first, key=lambda t: t[1] != choice):
                    put(j, 1)
                    v = -search(-1, depth, -9e18, -alpha)
                    take(j)
                    scored.append((v, j))
                    alpha = max(alpha, v)
                top, choice = max(scored, key=lambda t: t[0])
                why = f"the strongest of {len(first)} good moves, looking {depth + 1} moves ahead"
                if abs(top) > 5e8:
                    why = "it wins by force" if top > 0 else "it holds out longest; the position is lost against best play"
                    break
                depth += 1
        except _TimeUp:
            cells[:], mine[:], theirs[:], total[0] = snap[0], snap[1], snap[2], snap[3]
        return choice, ("it stops their win; " if choice in blocks else "") + why


class ConnectFour(TwoPlayer):
    """Bit boards and a search that gets deeper until its time is up."""
    name, first, second = "Connect Four", "X", "O"
    aka = {"r": "X", "red": "X", "y": "O", "yellow": "O", "🔴": "X", "🟡": "O", "x": "X", "o": "O", "0": "O", "1": "X", "2": "O"}

    def __init__(self, rows: int = 6, cols: int = 7):
        self.rows, self.cols, self.h = rows, cols, rows + 1
        self.bottom = sum(1 << (c * self.h) for c in range(cols))
        self.full = self.bottom * ((1 << rows) - 1)
        self.colmask = [((1 << rows) - 1) << (c * self.h) for c in range(cols)]
        self.order = sorted(range(cols), key=lambda c: abs(2 * c - cols + 1))
        self.centre = [(self.colmask[c], 3 - min(3, int(abs(c - (cols - 1) / 2)))) for c in range(cols)]

    def start(self):
        return ("." * (self.rows * self.cols), "X")

    def _turn(self, cells, turn):
        for i, x in enumerate(cells[:-self.cols]):
            if x != "." and cells[i + self.cols] == ".":
                raise GameError(f"a disc at {spot(*divmod(i, self.cols))} hangs in the air (row 1 is the top row): look at the board again")
        return super()._turn(cells, turn)

    def moves(self, s):
        return [] if self.result(s) else [c for c in range(self.cols) if s[0][c] == "."]

    def landing(self, s, c) -> int:
        for r in range(self.rows - 1, -1, -1):
            if s[0][r * self.cols + c] == ".":
                return r * self.cols + c
        raise GameError(f"column {c + 1} is full")

    def play(self, s, m):
        if not 0 <= m < self.cols:
            raise GameError(f"there is no column {m + 1}")
        i = self.landing(s, m)
        return (s[0][:i] + s[1] + s[0][i + 1:], self.other(s[1]))

    def result(self, s):
        for p in "XO":
            if self._won(self._bits(s[0], p)):
                return p
        return None if "." in s[0] else "draw"

    def clicks(self, m):
        return [m]                              # the top cell of the column

    def say(self, s, m):
        return f"column {m + 1}"

    def read_move(self, s, text):
        m = re.search(r"\d+", str(text).lower().split("c")[-1])
        if not m:
            raise GameError(f"I can't read the move {text!r}: give the column's number, 1 = left")
        return int(m.group()) - 1

    def _bits(self, cells, p):
        out = 0
        for i, x in enumerate(cells):
            if x == p:
                r, c = divmod(i, self.cols)
                out |= 1 << (c * self.h + self.rows - 1 - r)
        return out

    def _won(self, b):
        for d in (1, self.h, self.h - 1, self.h + 1):
            m = b & (b >> d)
            if m & (m >> 2 * d):
                return True
        return False

    def _threats(self, b, mask):
        """Empty cells that would complete four for b."""
        out = (b << 1) & (b << 2) & (b << 3)
        for d in (self.h, self.h - 1, self.h + 1):
            p = (b << d) & (b << 2 * d)
            out |= p & (b << 3 * d) | p & (b >> d)
            p = (b >> d) & (b >> 2 * d)
            out |= p & (b << d) | p & (b >> 3 * d)
        return out & (self.full ^ mask)

    def best(self, s, seconds=3.0):
        if self.result(s):
            raise GameError("the game is already over")
        me, them = self._bits(s[0], s[1]), self._bits(s[0], self.other(s[1]))
        end, nodes, seen = time.time() + max(0.2, seconds), [0], {}
        cells_n, cols = self.rows * self.cols, self.order
        odd = sum(1 << (c * self.h + r) for c in range(self.cols) for r in range(0, self.rows, 2))

        def guess(b, o, mask):
            tb, to = self._threats(b, mask), self._threats(o, mask)
            v = 6 * (tb.bit_count() - to.bit_count()) + 5 * ((tb & odd).bit_count() - (to & odd).bit_count())
            for m, w in self.centre:
                v += w * ((b & m).bit_count() - (o & m).bit_count())
            return v

        def search(b, o, mask, n, depth, alpha, beta):
            """Value for the side whose stones are b, about to move; a win = 1000 minus the moves until then."""
            nodes[0] += 1
            if nodes[0] % 512 == 0 and time.time() > end:
                raise _TimeUp
            free = (mask + self.bottom) & self.full
            if self._threats(b, mask) & free:
                return 1000 - n - 1
            if n >= cells_n:
                return 0
            danger = self._threats(o, mask)
            force = danger & free
            if force:
                if force & (force - 1):
                    return -(1000 - n - 2)
                free = force
            safe = free & ~(danger >> 1)
            if not safe:
                return -(1000 - n - 2) if n + 2 <= cells_n else 0
            if n + 2 >= cells_n:
                return 0
            if depth <= 0:
                return guess(b, o, mask)
            key = (b, mask)
            hit = seen.get(key)
            tried = -1
            if hit:
                hd, hv, hf, tried = hit
                if hd >= depth or abs(hv) > 900:
                    if hf == 0 or (hf == 1 and hv >= beta) or (hf == 2 and hv <= alpha):
                        return hv
            order = [(c != tried, -self._threats(b | m, mask | m).bit_count(), i, c, m)
                     for i, c in enumerate(cols) if (m := safe & self.colmask[c])]
            order.sort()
            top, pick, a0 = -5000, -1, alpha
            for *_, c, m in order:
                v = -search(o, b | m, mask | m, n + 1, depth - 1, -beta, -alpha)
                if v > top:
                    top, pick = v, c
                    if v > alpha:
                        alpha = v
                        if alpha >= beta:
                            break
            seen[key] = (depth, top, 1 if top >= beta else 2 if top <= a0 else 0, pick)
            return top

        mask, n = me | them, (me | them).bit_count()
        free = (mask + self.bottom) & self.full
        legal = [(c, free & self.colmask[c]) for c in cols if free & self.colmask[c]]
        for c, m in legal:
            if self._won(me | m):
                return c, "it makes four in a row now"
        for c, m in legal:
            if self._won(them | m):
                return c, "it stops their four in a row"
        choice, why, scores, reached = legal[0][0], "the centre column is part of the most fours", {}, 0
        try:
            for depth in range(1, cells_n - n + 1):
                alpha, now = -5000, []
                for c, m in sorted(legal, key=lambda t: -scores.get(t[0], 0)):
                    v = -search(them, me | m, mask | m, n + 1, depth - 1, -5000, -alpha)
                    now.append((v, c))
                    alpha = max(alpha, v)
                scores = {c: v for v, c in now}
                top = max(v for v, _ in now)
                choice, reached = next(c for v, c in now if v == top), depth
                if abs(top) > 900:
                    break
        except _TimeUp:
            pass
        v = scores.get(choice, 0)
        if v > 900:
            why = f"it wins by force in {(1000 - v - n + 1) // 2} of my moves at most"
        elif v < -900:
            why = "every column loses against best play; this one holds out longest"
        elif reached:
            why = f"the best of {len(legal)} columns, looking {reached + 2} moves ahead"
        return choice, why


class Reversi(TwoPlayer):
    name, rows, cols, first, second = "Reversi", 8, 8, "B", "W"
    aka = {"b": "B", "black": "B", "w": "W", "white": "W", "x": "B", "o": "W", "●": "B", "○": "W", "⚫": "B", "⚪": "W", "0": "W", "1": "B", "2": "W"}
    FULL = (1 << 64) - 1
    NOT_A, NOT_H = 0xFEFEFEFEFEFEFEFE, 0x7F7F7F7F7F7F7F7F
    DIRS = ((1, NOT_A), (-1, NOT_H), (8, FULL), (-8, FULL), (9, NOT_A), (7, NOT_H), (-7, NOT_A), (-9, NOT_H))
    CORNERS = 0x8100000000000081
    XC = ((0, 0x0302), (7, 0xC040), (56, 0x0203000000000000), (63, 0x40C0000000000000))

    def start(self):
        cells = ["."] * 64
        cells[27], cells[36], cells[28], cells[35] = "W", "W", "B", "B"
        return ("".join(cells), "B")

    def _turn(self, cells, turn):
        if not str(turn or "").strip():
            raise GameError("say whose turn it is in Reversi: black (B) or white (W)")
        return self._symbol(str(turn).split()[0])

    def _bits(self, cells, p):
        return sum(1 << i for i, x in enumerate(cells) if x == p)

    def _legal(self, me, them):
        out, empty = 0, ~(me | them) & self.FULL
        for d, edge in self.DIRS:
            if d > 0:
                x = (me << d) & edge & them
                for _ in range(5):
                    x |= (x << d) & edge & them
                out |= (x << d) & edge & empty
            else:
                x = (me >> -d) & edge & them
                for _ in range(5):
                    x |= (x >> -d) & edge & them
                out |= (x >> -d) & edge & empty
        return out & self.FULL

    def _flips(self, me, them, bit):
        out = 0
        for d, edge in self.DIRS:
            line, x = 0, bit
            while True:
                x = ((x << d) if d > 0 else (x >> -d)) & edge & self.FULL
                if not x & them:
                    break
                line |= x
            if x & me:
                out |= line
        return out

    def _sides(self, s):
        return self._bits(s[0], s[1]), self._bits(s[0], self.other(s[1]))

    def moves(self, s):
        me, them = self._sides(s)
        legal = self._legal(me, them)
        if legal:
            return [i for i in range(64) if legal >> i & 1]
        return ["pass"] if self._legal(them, me) else []

    def play(self, s, m):
        if m == "pass":
            if self.moves(s) != ["pass"]:
                raise GameError("passing is only allowed when there is no other move")
            return (s[0], self.other(s[1]))
        me, them = self._sides(s)
        if not (isinstance(m, int) and self._legal(me, them) >> m & 1):
            raise GameError(f"{self.say(s, m)} takes no disc, so it isn't allowed")
        took = self._flips(me, them, 1 << m) | 1 << m
        return ("".join(s[1] if took >> i & 1 else x for i, x in enumerate(s[0])), self.other(s[1]))

    def result(self, s):
        me, them = self._sides(s)
        if self._legal(me, them) or self._legal(them, me):
            return None
        a, b = s[0].count("B"), s[0].count("W")
        return "draw" if a == b else "B" if a > b else "W"

    def clicks(self, m):
        return [] if m == "pass" else [m]

    def say(self, s, m):
        return "pass" if m == "pass" else f"{spot(*divmod(m, 8))} ({'abcdefgh'[m % 8]}{m // 8 + 1})"

    def read_move(self, s, text):
        t = str(text).strip().lower()
        if t == "pass":
            return "pass"
        m = re.fullmatch(r"([a-h])([1-8])", t)
        return (int(m.group(2)) - 1) * 8 + "abcdefgh".index(m.group(1)) if m else super().read_move(s, text)

    def _judge(self, me, them):
        a, b = self._legal(me, them).bit_count(), self._legal(them, me).bit_count()
        v = 9 * (a - b) + 60 * ((me & self.CORNERS).bit_count() - (them & self.CORNERS).bit_count())
        for corner, beside in self.XC:
            if not (me | them) >> corner & 1:
                v -= 14 * ((me & beside).bit_count() - (them & beside).bit_count())
        empty = ~(me | them) & self.FULL                     # discs next to empty cells can be taken: fewer is better
        edge = ((empty & self.NOT_H) << 1 | (empty & self.NOT_A) >> 1 | empty << 8 | empty >> 8) & self.FULL
        return v - 3 * ((me & edge).bit_count() - (them & edge).bit_count())

    def best(self, s, seconds=3.0):
        legal = self.moves(s)
        if not legal:
            raise GameError("the game is already over")
        if len(legal) == 1:
            return legal[0], "there is no disc to take, so the turn passes" if legal == ["pass"] else "it's the only move allowed"
        me, them = self._sides(s)
        empties = 64 - (me | them).bit_count()
        end, nodes, seen = time.time() + max(0.2, seconds), [0], {}

        def options(a, b):
            bits, out = self._legal(a, b), []
            while bits:
                bit = bits & -bits
                bits ^= bit
                out.append(bit)
            return out

        def search(a, b, depth, alpha, beta, passed=False):
            nodes[0] += 1
            if nodes[0] % 128 == 0 and time.time() > end:
                raise _TimeUp
            if depth <= 0:
                return self._judge(a, b)
            ms = options(a, b)
            if not ms:
                if passed:
                    diff = a.bit_count() - b.bit_count()
                    return 10000 * ((diff > 0) - (diff < 0)) + diff
                return -search(b, a, depth, -beta, -alpha, True)
            tried = seen.get((a, b), 0)
            if depth > 1 and len(ms) > 1:
                ms.sort(key=lambda m: (m != tried, not m & self.CORNERS))
                if depth > 2:
                    first, rest = ms[:1] if ms[0] == tried else [], ms[1:] if ms[0] == tried else ms

                    def replies(m):
                        f = self._flips(a, b, m)
                        return self._legal(b ^ f, a | f | m).bit_count() - 9 * bool(m & self.CORNERS)
                    ms = first + sorted(rest, key=replies)
            top = -99999
            for m in ms:
                f = self._flips(a, b, m)
                v = -search(b ^ f, a | f | m, depth - 1, -beta, -alpha)
                if v > top:
                    top = v
                    seen[(a, b)] = m
                    if v > alpha:
                        alpha = v
                        if alpha >= beta:
                            break
            return top

        choice, reached, top, order = legal[0], 0, 0, legal[:]
        try:
            for depth in range(1, empties + 1):
                alpha, now = -99999, []
                for m in order:
                    f = self._flips(me, them, 1 << m)
                    v = -search(them ^ f, me | f | 1 << m, depth - 1, -99999, -alpha)
                    now.append((v, m))
                    alpha = max(alpha, v)
                now.sort(key=lambda t: -t[0])
                order = [m for _, m in now]
                top, choice, reached = now[0][0], order[0], depth
        except _TimeUp:
            pass
        if reached >= empties:
            end_says = "a win" if top > 5000 else "a draw" if abs(top) < 5000 else "a loss at best, but the closest one"
            return choice, f"played out to the end it gives {end_says}"
        corner = " and it takes a corner, which can never be taken back" if choice in (0, 7, 56, 63) else ""
        return choice, f"the best of {len(legal)} moves, looking {reached} moves ahead{corner}"


class Checkers(TwoPlayer):
    """English draughts (American checkers): men go and take forwards only, taking is a must, kings step one square."""
    name, rows, cols, first, second = "checkers", 8, 8, "b", "w"
    aka = {"b": "b", "w": "w", "r": "b", "red": "b", "black": "b", "white": "w", "B": "B", "W": "W", "x": "b", "o": "w"}
    # state = (cells, turn, quiet): b men start at the top (rows 1-3) and move down; capitals are kings; quiet = moves without progress

    def start(self):
        cells = "".join(("b" if r < 3 else "w" if r > 4 else ".") if (r + c) % 2 else "." for r in range(8) for c in range(8))
        return (cells, "b", 0)

    def parse(self, board, turn=""):
        rows = _rows(board)
        if len(rows) != 8 or len(rows[0]) != 8:
            raise GameError("checkers needs 8 rows of 8: b, w = men, B, W = kings, . = empty; b starts at the top")
        cells = ""
        for r in rows:
            for x in r:
                x = str(x).strip()
                got = "." if x in (".", "_", "-", "", "#", " ") else {"R": "B", "r": "b"}.get(x, x)
                if got not in (".", "b", "w", "B", "W"):
                    raise GameError(f"{x!r} isn't a checkers piece: use b, w, B, W and .")
                cells += got
        light = [i for i, x in enumerate(cells) if x != "." and (i // 8 + i % 8) % 2 == 0]
        if light:
            raise GameError(f"there is a piece on {spot(*divmod(light[0], 8))}, a square nobody plays on (r1c2 is the first dark one): "
                            "look at the board again")
        t = str(turn or "").strip().lower()[:1].replace("r", "b")
        if t not in ("b", "w"):
            raise GameError("say whose turn it is: b (starts at the top) or w")
        return (cells, t, 0)

    def _steps(self, p):
        return ((1, -1), (1, 1)) if p == "b" else ((-1, -1), (-1, 1)) if p == "w" else ((1, -1), (1, 1), (-1, -1), (-1, 1))

    def moves(self, s):
        cells, turn = s[0], s[1]
        jumps, plain = [], []
        foe = "wW" if turn == "b" else "bB"

        def leap(board, i, p, path):
            more, (r, c) = False, divmod(i, 8)
            for dr, dc in self._steps(p):
                r2, c2 = r + 2 * dr, c + 2 * dc
                if 0 <= r2 < 8 and 0 <= c2 < 8:
                    mid, to = (r + dr) * 8 + c + dc, r2 * 8 + c2
                    if board[mid] in foe and board[to] == ".":
                        more = True
                        crowned = p in "bw" and r2 in (0, 7)
                        after = board[:]
                        after[mid], after[i], after[to] = ".", ".", p
                        if crowned:
                            jumps.append((*path, to))
                        else:
                            leap(after, to, p, (*path, to))
            if not more and len(path) > 1:
                jumps.append(path)
        board = list(cells)
        for i, p in enumerate(cells):
            if p.lower() == turn and p != ".":
                leap(board, i, p, (i,))
                r, c = divmod(i, 8)
                for dr, dc in self._steps(p):
                    if 0 <= r + dr < 8 and 0 <= c + dc < 8 and cells[(r + dr) * 8 + c + dc] == ".":
                        plain.append((i, (r + dr) * 8 + c + dc))
        return list(dict.fromkeys(jumps)) or plain

    def play(self, s, m):
        if m not in self.moves(s):
            must = any(abs(x[0] // 8 - x[1] // 8) == 2 for x in self.moves(s))
            raise GameError(f"{self.say(s, m)} isn't allowed here" + (": a piece can be taken, and taking is a must" if must else ""))
        return self._do(s, m)

    def _do(self, s, m):
        cells = list(s[0])
        p, took = cells[m[0]], False
        cells[m[0]] = "."
        for a, b in zip(m, m[1:]):
            if abs(a // 8 - b // 8) == 2:
                cells[(a + b) // 2], took = ".", True
        cells[m[-1]] = p.upper() if m[-1] // 8 in (0, 7) and p in "bw" else p
        return ("".join(cells), self.other(s[1]), 0 if took or p in "bw" else s[2] + 1)

    def result(self, s):
        if s[2] >= 80:
            return "draw"
        return None if self.moves(s) else self.other(s[1])

    def clicks(self, m):
        return list(m)

    def say(self, s, m):
        return "-".join(spot(*divmod(i, 8)) for i in m)

    def read_move(self, s, text):
        got = tuple((int(r) - 1) * 8 + int(c) - 1 for r, c in re.findall(r"r\D*(\d)\D*c\D*(\d)", str(text), re.I))
        if len(got) < 2:
            raise GameError("write a checkers move like r3c2-r4c3 (every square it lands on)")
        whole = [m for m in self.moves(s) if m[0] == got[0] and m[-1] == got[-1]]
        return whole[0] if len(whole) == 1 else got

    def _judge(self, cells, turn):
        v, b, w = 0, 0, 0
        for i, p in enumerate(cells):
            if p == ".":
                continue
            r, c = divmod(i, 8)
            mid = 3 if 2 <= c <= 5 else 0
            if p == "b":
                v, b = v + 100 + 3 * r + mid + (7 if r == 0 else 0), b + 1
            elif p == "w":
                v, w = v - 100 - 3 * (7 - r) - mid - (7 if r == 7 else 0), w + 1
            else:
                k = 155 + (5 if 2 <= r <= 5 else 0) + mid
                v, b, w = (v + k, b + 1, w) if p == "B" else (v - k, b, w + 1)
        if b != w and v:
            v += (12 if v > 0 else -12) * 12 // max(2, b + w)       # ahead: swapping pieces off helps
        return v if turn == "b" else -v

    def best(self, s, seconds=3.0):
        legal = self.moves(s)
        if not legal:
            raise GameError("the game is already over")
        if len(legal) == 1:
            return legal[0], "it's the only move allowed" + (" (taking is a must)" if len(legal[0]) > 2 or abs(legal[0][0] - legal[0][1]) > 9 else "")
        end, nodes, seen = time.time() + max(0.2, seconds), [0], {}

        def search(st, depth, alpha, beta, ply):
            nodes[0] += 1
            if nodes[0] % 64 == 0 and time.time() > end:
                raise _TimeUp
            ms = self.moves(st)
            if not ms:
                return -9000 + ply
            if st[2] >= 80:
                return 0
            taking = abs(ms[0][0] // 8 - ms[0][1] // 8) == 2
            if depth <= 0 and not taking:                    # never stop in the middle of an exchange
                return self._judge(st[0], st[1])
            key, tried = (st[0], st[1]), None
            hit = seen.get(key)
            if hit:
                hd, hv, hf, tried = hit
                if hd >= depth and (hf == 0 or (hf == 1 and hv >= beta) or (hf == 2 and hv <= alpha)):
                    return hv
            ms.sort(key=lambda m: (m != tried, -len(m)))
            top, pick, a0 = -99999, None, alpha
            for m in ms:
                v = -search(self._do(st, m), depth - 1, -beta, -alpha, ply + 1)
                if v > top:
                    top, pick = v, m
                    alpha = max(alpha, v)
                    if alpha >= beta:
                        break
            seen[key] = (depth, top, 1 if top >= beta else 2 if top <= a0 else 0, pick)
            return top

        choice, reached, top, order = legal[0], 0, 0, legal[:]
        try:
            for depth in range(1, 40):
                alpha, now = -99999, []
                for m in order:
                    v = -search(self._do(s, m), depth - 1, -99999, -alpha, 1)
                    now.append((v, m))
                    alpha = max(alpha, v)
                now.sort(key=lambda t: -t[0])
                order = [m for _, m in now]
                top, choice, reached = now[0][0], order[0], depth
                if abs(top) > 8000:
                    break
        except _TimeUp:
            pass
        why = "it wins by force" if top > 8000 else f"the best of {len(legal)} moves, looking {reached} moves ahead"
        return choice, why


# ── chess ──
_N, _B, _R = (-21, -19, -12, -8, 8, 12, 19, 21), (-11, -9, 9, 11), (-10, -1, 1, 10)
_STEPS = {2: _N, 3: _B, 4: _R, 5: _B + _R, 6: _B + _R}
_WORTH = {1: 100, 2: 320, 3: 335, 4: 500, 5: 950, 6: 0}
_LETTER = {".": 0, "P": 1, "N": 2, "B": 3, "R": 4, "Q": 5, "K": 6, "p": -1, "n": -2, "b": -3, "r": -4, "q": -5, "k": -6}
_NAME = {v: k for k, v in _LETTER.items()}
_GLYPH = dict(zip("♔♕♖♗♘♙♚♛♜♝♞♟", "KQRBNPkqrbnp"))


def _sq(name: str) -> int:
    return 21 + "abcdefgh".index(name[0]) + 10 * (8 - int(name[1]))


def _sqname(i: int) -> str:
    return "abcdefgh"[i % 10 - 1] + str(10 - i // 10)


def _place(p: int, r: int, f: int) -> int:
    """What a white piece is worth for standing on row r (0 = far side) and file f, in the middle game."""
    mid = 7 - (abs(2 * f - 7) + abs(2 * r - 7)) // 2                # 0 in a corner ... 6 in the centre
    if p == 1:
        push = (0, 60, 28, 14, 6, 0, 0, 0)[r]
        return push + ((0, 0, 4, 16, 16, 0, 0, 0)[f] if 2 <= r <= 4 else -14 if r == 6 and f in (3, 4) else 0)
    if p == 2:
        return 7 * mid - 28 - (8 if r == 7 else 0)
    if p == 3:
        return 4 * mid - 10 - (10 if r == 7 else 0) + (8 if r == 6 and f in (1, 6) else 0)
    if p == 4:
        return 14 if r == 1 else (6 if r == 7 and f in (3, 4) else 0)
    if p == 5:
        return mid - 4
    return (24 if f in (1, 2, 6) else 12 if f in (0, 7) else -8) if r == 7 else -12 if r == 6 else -45


_PST = {}
for _p in range(1, 7):
    _w, _b = [0] * 120, [0] * 120
    for _r in range(8):
        for _f in range(8):
            _w[21 + _r * 10 + _f] = _WORTH[_p] + _place(_p, _r, _f)
            _b[21 + (7 - _r) * 10 + _f] = -_WORTH[_p] - _place(_p, _r, _f)
    _PST[_p], _PST[-_p] = _w, _b
_rnd = random.Random(20261223)
_ZOB = {p: [_rnd.getrandbits(62) for _ in range(120)] for p in list(range(-6, 0)) + list(range(1, 7))}
_ZCASTLE, _ZEP, _ZTURN = [_rnd.getrandbits(62) for _ in range(16)], [_rnd.getrandbits(62) for _ in range(120)], _rnd.getrandbits(62)
_KEEP = [15] * 120                       # what a move from or to this square leaves of the castling rights (KQkq = 1 2 4 8)
_KEEP[95], _KEEP[98], _KEEP[91], _KEEP[25], _KEEP[28], _KEEP[21] = 12, 14, 13, 3, 11, 7


class _Pos:
    """A chess position that moves can be made on and taken back from. A move = from | to << 7 | promotion << 14."""
    __slots__ = ("b", "turn", "castle", "ep", "half", "score", "key", "kings", "past", "seen", "heavy")

    def __init__(self, fen: str):
        parts = fen.split()
        rows = parts[0].split("/")
        if len(rows) != 8:
            raise GameError("a chess position needs 8 rows (FEN)")
        self.b = [7] * 120
        self.kings = {}
        for r, row in enumerate(rows):
            f = 0
            for ch in row:
                if ch.isdigit():
                    for _ in range(int(ch)):
                        if f < 8:
                            self.b[21 + r * 10 + f] = 0
                        f += 1
                else:
                    ch = _GLYPH.get(ch, ch)
                    if ch not in _LETTER or f > 7:
                        raise GameError(f"row {r + 1} of the chess board can't be read: {row!r}")
                    v = _LETTER[ch]
                    self.b[21 + r * 10 + f] = v
                    if abs(v) == 6:
                        if v in self.kings:
                            raise GameError("there are two kings of one colour: look at the board again")
                        self.kings[v] = 21 + r * 10 + f
                    f += 1
            if f != 8:
                raise GameError(f"row {r + 1} of the chess board has {f} squares, not 8")
        if len(self.kings) != 2:
            raise GameError("both kings must be on the board: look at the board again")
        self.turn = -1 if len(parts) > 1 and parts[1].lower().startswith("b") else 1
        rights = parts[2] if len(parts) > 2 else "KQkq"
        self.castle = sum(v for c, v in zip("KQkq", (1, 2, 4, 8)) if c in rights)
        for bit, king, rook, side in ((1, 95, 98, 1), (2, 95, 91, 1), (4, 25, 28, -1), (8, 25, 21, -1)):
            if self.b[king] != 6 * side or self.b[rook] != 4 * side:
                self.castle &= ~bit
        self.ep = _sq(parts[3]) if len(parts) > 3 and re.fullmatch(r"[a-h][36]", parts[3]) else 0
        self.half = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 0
        self.score = sum(_PST[p][i] for i, p in enumerate(self.b) if p not in (0, 7))
        self.heavy = sum(_WORTH[abs(p)] for p in self.b if p not in (0, 7) and abs(p) > 1)
        self.key = 0
        for i, p in enumerate(self.b):
            if p not in (0, 7):
                self.key ^= _ZOB[p][i]
        self.key ^= _ZCASTLE[self.castle] ^ _ZEP[self.ep] ^ (_ZTURN if self.turn < 0 else 0)
        self.past, self.seen = [], []
        if self.hit(self.kings[-6 * self.turn], self.turn):
            raise GameError("the side that just moved is in check: that position can't be; look again, or it's the other side's turn")

    def fen(self) -> str:
        rows = []
        for r in range(8):
            row, gap = "", 0
            for f in range(8):
                p = self.b[21 + r * 10 + f]
                if p:
                    row, gap = row + (str(gap) if gap else "") + _NAME[p], 0
                else:
                    gap += 1
            rows.append(row + (str(gap) if gap else ""))
        rights = "".join(c for c, v in zip("KQkq", (1, 2, 4, 8)) if self.castle & v) or "-"
        return f"{'/'.join(rows)} {'w' if self.turn > 0 else 'b'} {rights} {_sqname(self.ep) if self.ep else '-'} {self.half} 1"

    def hit(self, sq: int, by: int) -> bool:
        """Is this square attacked by side `by`?"""
        b = self.b
        pawn = 10 * by
        if b[sq + pawn - 1] == by or b[sq + pawn + 1] == by:
            return True
        n = 2 * by
        for d in _N:
            if b[sq + d] == n:
                return True
        q = 5 * by
        for ds, piece in ((_B, 3 * by), (_R, 4 * by)):
            for d in ds:
                t = sq + d
                if b[t] == 6 * by:
                    return True
                while not b[t]:
                    t += d
                x = b[t]
                if x == piece or x == q:
                    return True
        return False

    def gen(self, only_takes: bool = False) -> list[int]:
        b, side, out = self.b, self.turn, []
        add = out.append
        for i in range(21, 99):
            p = b[i] * side
            if p < 1 or p > 6:
                continue
            if p == 1:
                up = -10 * side
                last = 2 if side > 0 else 9
                t = i + up
                for d in (up - 1, up + 1):
                    x = b[i + d]
                    if (x != 7 and x * side < 0) or (self.ep and i + d == self.ep):
                        if (i + d) // 10 == last:
                            for q in (5, 2, 4, 3):
                                add(i | (i + d) << 7 | q << 14)
                        else:
                            add(i | (i + d) << 7)
                if not b[t]:
                    if t // 10 == last:
                        for q in (5,) if only_takes else (5, 2, 4, 3):
                            add(i | t << 7 | q << 14)
                    elif not only_takes:
                        add(i | t << 7)
                        if i // 10 == (8 if side > 0 else 3) and not b[t + up]:
                            add(i | (t + up) << 7)
            else:
                slide = 3 <= p <= 5
                for d in _STEPS[p]:
                    t = i + d
                    while True:
                        x = b[t]
                        if x == 7:
                            break
                        if x:
                            if x * side < 0:
                                add(i | t << 7)
                            break
                        if not only_takes:
                            add(i | t << 7)
                        if not slide:
                            break
                        t += d
                if p == 6 and not only_takes and self.castle & (3 if side > 0 else 12) and not self.hit(i, -side):
                    short, long = (1, 2) if side > 0 else (4, 8)
                    if self.castle & short and not b[i + 1] and not b[i + 2] and not self.hit(i + 1, -side):
                        add(i | (i + 2) << 7)
                    if self.castle & long and not b[i - 1] and not b[i - 2] and not b[i - 3] and not self.hit(i - 1, -side):
                        add(i | (i - 2) << 7)
        return out

    def make(self, m: int) -> bool:
        """Make the move; False (and nothing changed) if it leaves the own king in check."""
        b, side = self.b, self.turn
        a, t, q = m & 127, m >> 7 & 127, m >> 14
        p, x = b[a], b[t]
        self.past.append((m, x, self.castle, self.ep, self.half, self.score, self.key, self.heavy))
        self.seen.append(self.key)
        key = self.key ^ _ZOB[p][a] ^ _ZCASTLE[self.castle] ^ _ZEP[self.ep] ^ _ZTURN
        score = self.score - _PST[p][a]
        self.half = 0 if x or p == side else self.half + 1
        if x:
            key ^= _ZOB[x][t]
            score -= _PST[x][t]
            if abs(x) > 1:
                self.heavy -= _WORTH[abs(x)]
        b[a], ep = 0, 0
        if p == side:
            if t == self.ep and self.ep and not x:
                v = t + 10 * side
                key ^= _ZOB[-side][v]
                score -= _PST[-side][v]
                b[v] = 0
            elif abs(t - a) == 20:
                ep = (a + t) // 2
                if b[t - 1] != -side and b[t + 1] != -side:       # only when it can be used: equal positions stay equal
                    ep = 0
            if q:
                p = q * side
                self.heavy += _WORTH[q]
        elif p == 6 * side:
            self.kings[p] = t
            if abs(t - a) == 2:
                r1, r2 = (a + 3, a + 1) if t > a else (a - 4, a - 1)
                rook = 4 * side
                b[r1], b[r2] = 0, rook
                key ^= _ZOB[rook][r1] ^ _ZOB[rook][r2]
                score += _PST[rook][r2] - _PST[rook][r1]
        b[t] = p
        self.castle &= _KEEP[a] & _KEEP[t]
        self.ep = ep
        self.score = score + _PST[p][t]
        self.key = key ^ _ZOB[p][t] ^ _ZCASTLE[self.castle] ^ _ZEP[ep]
        self.turn = -side
        if self.hit(self.kings[6 * side], -side):
            self.undo()
            return False
        return True

    def undo(self):
        m, x, self.castle, self.ep, self.half, self.score, self.key, self.heavy = self.past.pop()
        self.seen.pop()
        b, side = self.b, -self.turn
        self.turn = side
        a, t = m & 127, m >> 7 & 127
        p = side if m >> 14 else b[t]
        b[a], b[t] = p, x
        if p == side and t == self.ep and self.ep and not x:
            b[t + 10 * side] = -side
        elif p == 6 * side:
            self.kings[p] = a
            if abs(t - a) == 2:
                r1, r2 = (a + 3, a + 1) if t > a else (a - 4, a - 1)
                b[r1], b[r2] = 4 * side, 0

    def legal(self) -> list[int]:
        out = []
        for m in self.gen():
            if self.make(m):
                self.undo()
                out.append(m)
        return out

    def check(self) -> bool:
        return self.hit(self.kings[6 * self.turn], -self.turn)

    def judge(self) -> int:
        """Material and placing, for the side to move; the king comes out when few pieces are left."""
        v, b = self.score, self.b
        if self.heavy < 2600:
            for side in (1, -1):
                k = self.kings[6 * side]
                r, f = (k // 10 - 2) if side > 0 else 9 - k // 10, k % 10 - 1
                mid = 7 - (abs(2 * f - 7) + abs(2 * r - 7)) // 2
                v += side * (9 * mid - _place(6, r, f))
            if abs(v) > 350:                                 # to win, drive the king to the edge and bring the own one near
                up = 1 if v > 0 else -1
                a, z = self.kings[6 * up], self.kings[-6 * up]
                far = abs(2 * (z % 10) - 9) + abs(2 * (z // 10) - 11)
                near = max(abs(a % 10 - z % 10), abs(a // 10 - z // 10))
                v += up * (6 * far - 7 * near)
        for side in (1, -1):
            own = [i for i in range(31, 89) if b[i] == side]
            files = [i % 10 for i in own]
            for i in own:
                f = i % 10
                if files.count(f) > 1:
                    v -= 7 * side
                if f - 1 not in files and f + 1 not in files:
                    v -= 10 * side
                j, free = i - 10 * side, True
                while 30 < j < 90:
                    if b[j] == -side or b[j - 1] == -side or b[j + 1] == -side:
                        free = False
                        break
                    j -= 10 * side
                if free:
                    gone = (8 - i // 10) if side > 0 else i // 10 - 3
                    v += side * (6 + gone * gone * (4 if self.heavy < 2600 else 2))
        return v * self.turn + 10

    def bare(self) -> bool:
        """Too little left for anyone to mate."""
        left = [abs(p) for p in self.b if p not in (0, 7) and abs(p) != 6]
        return not left or left in ([2], [3])


class Chess(TwoPlayer):
    """States are (cells, turn, fen, keys seen): the whole rules, and a search of a few seconds. A decent club player, not Stockfish."""
    name, rows, cols, first, second = "chess", 8, 8, "w", "b"
    START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

    def _state(self, pos: _Pos, seen: tuple = ()):
        cells = "".join(_NAME[pos.b[21 + r * 10 + f]] for r in range(8) for f in range(8))
        return (cells, "w" if pos.turn > 0 else "b", pos.fen(), (*seen, pos.key))

    def _pos(self, s) -> _Pos:
        pos = _Pos(s[2])
        pos.seen = list(s[3][:-1])
        return pos

    def start(self):
        return self._state(_Pos(self.START))

    def parse(self, board, turn=""):
        text = str(board or "").strip()
        if not text or text.lower() in ("start", "startpos", "new", "initial"):
            return self.start()
        if isinstance(board, (list, tuple)) or "\n" in text or text.count("/") != 7:
            rows = [[_GLYPH.get(x, x) for x in r] for r in _rows(board)]
            if len(rows) != 8 or len(rows[0]) != 8:
                raise GameError("give the chess position as FEN, or 8 rows of 8 (KQRBNP white, kqrbnp black, . empty, rank 8 first)")
            fen = "/".join("".join("1" if x in "._-*" else x for x in r) for r in rows)
            if not str(turn).strip():
                raise GameError("say whose turn it is: white or black")
            text = f"{fen} {str(turn).strip().lower()[0]} KQkq - 0 1"
        elif len(text.split()) == 1:
            text += f" {(str(turn).strip().lower() or 'w')[0]} KQkq - 0 1"
        return self._state(_Pos(text))

    def moves(self, s):
        return [] if self._drawn(s) else self._pos(s).legal()

    def play(self, s, m):
        pos = self._pos(s)
        if m not in pos.legal():
            raise GameError(f"{self._uci(m)} isn't a legal move here")
        pos.make(m)
        return self._state(pos, s[3])

    def _drawn(self, s) -> str:
        pos = self._pos(s)
        if s[3].count(s[3][-1]) >= 3:
            return "the same position three times"
        return "fifty moves without progress" if pos.half >= 100 else "too few pieces left to mate" if pos.bare() else ""

    def result(self, s):
        pos = self._pos(s)
        if not pos.legal():
            return ("b" if pos.turn > 0 else "w") if pos.check() else "draw"
        return "draw" if self._drawn(s) else None

    def clicks(self, m):
        a, t = m & 127, m >> 7 & 127
        return [(i // 10 - 2) * 8 + i % 10 - 1 for i in (a, t)]

    def _uci(self, m):
        return _sqname(m & 127) + _sqname(m >> 7 & 127) + (" nbrq"[(m >> 14) - 1] if m >> 14 else "")

    def say(self, s, m):
        """The move the way chess players write it (Nf3, exd5, O-O, e8=Q+), with the squares."""
        pos = self._pos(s)
        a, t, q = m & 127, m >> 7 & 127, m >> 14
        p = abs(pos.b[a])
        if p == 6 and abs(a - t) == 2:
            san = "O-O" if t > a else "O-O-O"
        else:
            takes = pos.b[t] or (p == 1 and a % 10 != t % 10)
            if p == 1:
                san = (_sqname(a)[0] + "x" if takes else "") + _sqname(t) + (f"={' NBRQ'[q - 1]}" if q else "")
            else:
                same = [x & 127 for x in pos.legal() if x >> 7 & 127 == t and x & 127 != a and pos.b[x & 127] == pos.b[a]]
                which = "" if not same else _sqname(a)[0] if all(x % 10 != a % 10 for x in same) else \
                    _sqname(a)[1] if all(x // 10 != a // 10 for x in same) else _sqname(a)
                san = " PNBRQK"[p] + which + ("x" if takes else "") + _sqname(t)
        pos.make(m)
        if pos.check():
            san += "+" if pos.legal() else "#"
        return f"{san} ({self._uci(m)})"

    def read_move(self, s, text):
        t = re.sub(r"[\s+#!?x=-]", "", str(text).strip())
        for m in self._pos(s).legal():
            san = self.say(s, m).split(" ")[0]
            if t.lower() == self._uci(m) or t == re.sub(r"[+#x=-]", "", san):
                return m
        raise GameError(f"{text!r} isn't a legal move here (write Nf3 or g1f3)")

    def best(self, s, seconds=4.0):
        if self.result(s):
            raise GameError("the game is already over")
        pos = self._pos(s)
        legal = pos.legal()
        if len(legal) == 1:
            return legal[0], "it's the only legal move"
        end, nodes, table = time.time() + max(0.3, seconds), [0], {}
        killers, history = [[0, 0] for _ in range(70)], {}
        b = pos.b

        def tick():
            nodes[0] += 1
            if nodes[0] % 256 == 0 and time.time() > end:
                raise _TimeUp

        def rank(m):
            x, p = b[m >> 7 & 127], b[m & 127]
            return (_WORTH[abs(x)] * 10 - abs(p) if x else 0) + (9000 if m >> 14 == 5 else 0)

        def quiet(alpha, beta):
            """Only takes, until the position is calm: a queen that can be taken back isn't won."""
            tick()
            v = pos.judge()
            if v >= beta:
                return v
            alpha, top = max(alpha, v), v
            for m in sorted(pos.gen(True), key=rank, reverse=True):
                if v + _WORTH[abs(b[m >> 7 & 127]) or 1] + (850 if m >> 14 else 0) + 160 < alpha:
                    continue
                if not pos.make(m):
                    continue
                got = -quiet(-beta, -alpha)
                pos.undo()
                if got > top:
                    top = got
                    alpha = max(alpha, got)
                    if alpha >= beta:
                        break
            return top

        def search(depth, alpha, beta, ply, null=True):
            tick()
            if ply and (pos.half >= 100 or pos.key in pos.seen or pos.bare()):
                return 0
            check = pos.check()
            if check:
                depth += 1
            if depth <= 0:
                return quiet(alpha, beta)
            hit, tried, a0 = table.get(pos.key), 0, alpha
            if hit:
                hd, hv, hf, tried = hit
                if ply and hd >= depth and (hf == 0 or (hf == 1 and hv >= beta) or (hf == 2 and hv <= alpha)):
                    return hv
            if null and not check and depth >= 3 and ply and pos.heavy > 1500 and abs(beta) < 20000:
                saved = (pos.ep, pos.key)
                pos.key ^= _ZEP[pos.ep] ^ _ZEP[0] ^ _ZTURN
                pos.ep, pos.turn = 0, -pos.turn
                try:
                    v = -search(depth - 3, -beta, -beta + 1, ply + 1, False)
                finally:
                    pos.turn = -pos.turn
                    pos.ep, pos.key = saved
                if v >= beta:
                    return v
            k1, k2 = killers[min(ply, 69)]
            ms = sorted(pos.gen(), key=lambda m: 1e9 if m == tried else 1e6 + r if (r := rank(m)) else 9e5 if m == k1 else
                        8e5 if m == k2 else history.get(m, 0), reverse=True)
            top, pick, n = -99999, 0, 0
            for m in ms:
                takes = b[m >> 7 & 127] or m >> 14
                if not pos.make(m):
                    continue
                n += 1
                if n == 1:
                    v = -search(depth - 1, -beta, -alpha, ply + 1)
                else:
                    less = 1 if depth >= 3 and n > 4 and not takes and not check else 0
                    v = -search(depth - 1 - less, -alpha - 1, -alpha, ply + 1)
                    if v > alpha and (less or v < beta):
                        v = -search(depth - 1, -beta, -alpha, ply + 1)
                pos.undo()
                if v > top:
                    top, pick = v, m
                    if v > alpha:
                        alpha = v
                        if alpha >= beta:
                            if not takes:
                                if k1 != m:
                                    killers[min(ply, 69)] = [m, k1]
                                history[m] = history.get(m, 0) + depth * depth
                            break
            if not n:
                return -30000 + ply if check else 0
            table[pos.key] = (depth, top, 1 if top >= beta else 2 if top <= a0 else 0, pick)
            return top

        choice, top, reached = max(legal, key=rank), 0, 0
        try:
            for depth in range(1, 40):
                v = search(depth, -99999, 99999, 0)
                got = table.get(pos.key)
                if got and got[3] in legal:
                    choice, top, reached = got[3], v, depth
                if abs(top) > 29000:
                    break
        except _TimeUp:
            pass
        if top > 29000:
            why = f"it mates in {(30000 - top + 1) // 2}"
        elif top < -29000:
            why = "it puts off the mate the longest"
        else:
            feel = ("about equal" if abs(top) < 60 else f"{'better' if top > 0 else 'worse'} for the side to move by about "
                    f"{abs(top) / 100:.1f} pawns")
            why = f"the best of {len(legal)} legal moves, looking {reached} deep; the position is {feel}"
        return choice, why


# ───────────────────────── puzzles and games for one ─────────────────────────
def nim(piles: list[int], misere: bool = False, most: int = 0) -> tuple[int, int, str]:
    """(pile, how many, why). most = the largest number that may be taken at once (0 = no limit)."""
    if not any(p > 0 for p in piles) or any(p < 0 for p in piles):
        raise GameError("the piles must be numbers, and at least one must not be empty")
    size = [p % (most + 1) if most else p for p in piles]
    x = 0
    for p in size:
        x ^= p
    if misere and all(p <= 1 for p in piles):                    # only single pieces left: nothing to choose
        i = max(range(len(piles)), key=lambda i: piles[i])
        left = sum(piles)
        return i, 1, "it leaves an even number of single pieces, so the other side takes the last" if left % 2 == 0 else \
            "the count is against me here; hope for a mistake"
    if misere and most:
        return _nim_search(piles, most)
    if misere and sum(p > 1 for p in piles) == 1:                 # leave an odd number of ones
        i = max(range(len(piles)), key=lambda i: piles[i])
        ones = sum(p == 1 for p in piles)
        keep = 0 if ones % 2 else 1
        return i, piles[i] - keep, "it leaves an odd number of single pieces, so the other side must take the last"
    if x == 0:
        i = max(range(len(piles)), key=lambda i: piles[i])
        return i, 1, "the position is lost against perfect play (the piles balance out); taking one keeps it complicated"
    for i, p in enumerate(size):
        if p ^ x < p:
            return i, p - (p ^ x), "it balances the piles (their XOR becomes 0), which wins with perfect play"
    raise GameError("no move found")


def _nim_search(piles, most):
    @lru_cache(None)
    def wins(ps):
        if not any(ps):
            return True                                    # the other side took the last one: with misère that loses
        return any(not wins(tuple(sorted(ps[:i] + (p - k,) + ps[i + 1:]))) for i, p in enumerate(ps) for k in range(1, min(p, most) + 1))
    if math.prod(p + 1 for p in piles) > 60000:
        raise GameError("these piles are too big to search with both rules at once")
    for i, p in enumerate(piles):
        for k in range(1, min(p, most) + 1):
            if not wins(tuple(sorted(piles[:i] + [p - k] + piles[i + 1:]))):
                return i, k, "it wins with perfect play (every line was checked)"
    i = max(range(len(piles)), key=lambda i: piles[i])
    return i, 1, "the position is lost against perfect play; this keeps it going"


class Tiles2048:
    """2048 by looking ahead over my moves and the tiles that may appear."""
    DIRS = ("left", "up", "right", "down")

    @staticmethod
    @lru_cache(200000)
    def row(line: tuple) -> tuple[tuple, int]:
        out, got, held = [], 0, 0
        for v in line:
            if not v:
                continue
            if v == held:
                out[-1] = v * 2
                got += v * 2
                held = 0
            else:
                out.append(v)
                held = v
        return tuple(out + [0] * (len(line) - len(out))), got

    @classmethod
    def slide(cls, g: tuple, way: str) -> tuple[tuple, int]:
        flip, turn = way in ("right", "down"), way in ("up", "down")
        rows = tuple(zip(*g)) if turn else g
        done = [cls.row(r[::-1] if flip else r) for r in rows]
        rows = tuple(r[::-1] if flip else r for r, _ in done)
        return (tuple(zip(*rows)) if turn else rows), sum(p for _, p in done)

    @staticmethod
    @lru_cache(200000)
    def line_worth(line: tuple) -> float:
        logs = [math.log2(v) if v else 0 for v in line]
        down = sum(max(0, b ** 3.5 - a ** 3.5) for a, b in zip(logs, logs[1:]))
        up = sum(max(0, a ** 3.5 - b ** 3.5) for a, b in zip(logs, logs[1:]))
        pairs = sum(a == b and a > 0 for a, b in zip(line, line[1:]))
        return 200 + 270 * line.count(0) + 500 * pairs - 47 * min(up, down) / 4 - 11 * sum(x ** 3.5 for x in logs) / 8

    @classmethod
    def worth(cls, g):
        return sum(cls.line_worth(r) for r in g) + sum(cls.line_worth(c) for c in zip(*g))

    @classmethod
    def best(cls, g: tuple, seconds: float = 0.25) -> tuple[str, str]:
        ways = [(w, *cls.slide(g, w)) for w in cls.DIRS]
        ways = [(w, n, p) for w, n, p in ways if n != g]
        if not ways:
            raise GameError("no move is left: the game is over")
        memo: dict = {}
        end = time.time() + seconds

        def mine(g, depth, chance):
            top = None
            for w in cls.DIRS:
                n, p = cls.slide(g, w)
                if n != g:
                    v = tile(n, depth, chance)
                    top = v if top is None or v > top else top
            return -60000 if top is None else top

        def tile(g, depth, chance):
            if depth == 0 or chance < 0.003:
                return cls.worth(g)
            key = (g, depth)
            if key in memo:
                return memo[key]
            if time.time() > end:
                raise _TimeUp
            free = [(r, c) for r, row in enumerate(g) for c, v in enumerate(row) if not v]
            if len(free) > 6:                    # many are free: nothing is urgent, a sample is enough
                free = free[::len(free) // 5]
            total = 0.0
            for r, c in free:
                for v, p in ((2, 0.9), (4, 0.1)):
                    line = g[r][:c] + (v,) + g[r][c + 1:]
                    total += p * mine(g[:r] + (line,) + g[r + 1:], depth - 1, chance * p / len(free))
            memo[key] = total / len(free)
            return memo[key]

        choice, reached = ways[0][0], 0
        try:
            for depth in range(1, 7):
                memo.clear()
                scored = [(tile(n, depth, 1.0), w) for w, n, _ in ways]
                choice, reached = max(scored)[1], depth
        except _TimeUp:
            pass
        return choice, f"it keeps the most room and order, looking {max(1, reached)} turns ahead"

    @staticmethod
    def parse(board) -> tuple:
        rows = [[0 if not str(x).strip(". _-0") else int(re.sub(r"\D", "", str(x)) or 0) for x in r] for r in _rows(board)]
        if len(rows) < 2 or any(v and (v < 2 or v & (v - 1)) for r in rows for v in r):
            raise GameError("a 2048 board is rows of numbers like '2 0 4 8' (0 = empty), all powers of two")
        return tuple(tuple(r) for r in rows)


def minesweeper(board, mines: int = 0) -> dict:
    """{'safe': [...], 'mines': [...], 'guess': cell, 'risk': chance} from a board of digits, '#' = closed, 'F' = flag. Exact:
    every way the mines can lie along the numbers is counted, together with how many mines are left for the rest."""
    g = [[str(x).upper() for x in r] for r in board]
    R, C = len(g), len(g[0])
    shut = {(r, c) for r in range(R) for c in range(C) if g[r][c] in ("#", "F", "?", "■", "□", "*")}
    rules = []
    for r in range(R):
        for c in range(C):
            if g[r][c].isdigit():
                near = frozenset((y, x) for y in range(r - 1, r + 2) for x in range(c - 1, c + 2) if (y, x) in shut)
                n = int(g[r][c])
                if n > len(near):
                    raise GameError(f"the {n} at {spot(r, c)} has only {len(near)} closed cells around it: a cell was read wrongly")
                if near:
                    rules.append((near, n))
    rules = list(dict.fromkeys(rules))
    border = set().union(*(a for a, _ in rules)) if rules else set()
    known: dict = {}
    changed = True
    while changed:                                         # the simple deductions first: they make the counting small
        changed = False
        fresh = []
        for a, n in rules:
            n -= sum(known.get(x, 0) for x in a)
            a = frozenset(x for x in a if x not in known)
            if n < 0 or n > len(a):
                raise GameError("these numbers contradict each other: a cell was read wrongly")
            if a and n in (0, len(a)):
                for x in a:
                    known[x] = int(n > 0)
                changed = True
            elif a:
                fresh.append((a, n))
        rules = list(dict.fromkeys(fresh))
        for a, n in rules:
            for b, m in rules:
                if a < b and (b - a, m - n) not in rules:
                    rules.append((b - a, m - n))
                    changed = True
            if len(rules) > 700:
                break
    groups = []                                            # cells that share no number are counted apart
    for a, n in rules:
        hit = [grp for grp in groups if grp[0] & a]
        cells = set(a).union(*(grp[0] for grp in hit))
        rs = [(a, n)] + [r for grp in hit for r in grp[1]]
        groups = [grp for grp in groups if grp not in hit] + [(cells, rs)]
    tables = []                                            # per group: {mines used: (ways, {cell: ways with a mine there})}
    for cells, rs in groups:
        order = sorted(cells, key=lambda x: (x[0] + x[1], x))
        by = {x: [i for i, (a, _) in enumerate(rs) if x in a] for x in order}
        need, room, table, steps = [n for _, n in rs], [len(a) for a, _ in rs], {}, [0]

        def fill(i, placed):
            steps[0] += 1
            if steps[0] > 250000:
                raise _TimeUp
            if i == len(order):
                ways, per = table.setdefault(len(placed), [0, {}])
                table[len(placed)][0] = ways + 1
                for x in placed:
                    per[x] = per.get(x, 0) + 1
                return
            x = order[i]
            for v in (0, 1):
                if all(need[k] - v >= 0 and need[k] - v <= room[k] - 1 for k in by[x]):
                    for k in by[x]:
                        need[k] -= v
                        room[k] -= 1
                    fill(i + 1, placed + [x] if v else placed)
                    for k in by[x]:
                        need[k] += v
                        room[k] += 1
        try:
            fill(0, [])
        except _TimeUp:                                    # an enormous tangle: average what the numbers say
            table = {0: [1, {}]}
            for x in order:
                table[0][1][x] = sum(n / len(a) for a, n in rs if x in a) / len(by[x])
        if not table:
            raise GameError("these numbers contradict each other: a cell was read wrongly")
        tables.append((order, table))
    far = sorted(shut - border)
    left = (mines - sum(known.values())) if mines else None
    risk = {x: float(v) for x, v in known.items()}
    combos = [(1, 0, [])]                                  # (ways, mines used, what each group used)
    for _, table in tables:
        combos = [(w * t[0], used + k, picks + [k]) for w, used, picks in combos for k, t in table.items()
                  if left is None or used + k <= left]
        if len(combos) > 60000:
            combos = combos[:60000]
    weights = []
    for w, used, picks in combos:
        rest = (left - used) if left is not None else 0
        weights.append(w * math.comb(len(far), rest) if left is not None and rest <= len(far) else
                       0 if left is not None else w * 0.25 ** used)
    total = sum(weights)
    if tables and not total:
        raise GameError("the number of mines doesn't fit these numbers: a cell was read wrongly")
    if tables:
        for gi, (order, table) in enumerate(tables):
            for x in order:
                risk[x] = float(sum(wt * table[p[2][gi]][1].get(x, 0) / table[p[2][gi]][0] for wt, p in zip(weights, combos)) / total)
    if far:
        if left is not None and (total or not tables):
            exp = sum(wt * (left - p[1]) for wt, p in zip(weights, combos)) / (total or 1) if tables else left
            each = exp / len(far)
        else:
            each = 0.2
        for x in far:
            risk[x] = max(0.0, min(1.0, float(each)))
    if not risk:
        return {"safe": [], "mines": [], "guess": None, "risk": 1.0}
    open_ones = {x: p for x, p in risk.items() if g[x[0]][x[1]] != "F" or p < 1e-9}
    safe = sorted(x for x, p in open_ones.items() if p < 1e-9)
    sure = sorted(x for x, p in risk.items() if p > 1 - 1e-9)

    def corner(x):                                         # equal risk: a corner opens the most, then an edge
        return -(x[0] in (0, R - 1)) - (x[1] in (0, C - 1))
    pick = min(open_ones, key=lambda x: (round(open_ones[x], 4), corner(x), x)) if open_ones else None
    return {"safe": safe, "mines": sure, "guess": pick, "risk": open_ones.get(pick, 1.0)}


def sudoku(board, limit: int = 2) -> list[list[list[int]]]:
    """Up to `limit` solutions (two are enough to know whether the puzzle has just one)."""
    g = [[int(x) if str(x).isdigit() else (ord(str(x).upper()) - 55 if str(x).isalpha() and str(x).lower() != "x" else 0) for x in r] for r in board]
    n = len(g)
    box = {4: (2, 2), 6: (2, 3), 8: (2, 4), 9: (3, 3), 12: (3, 4), 16: (4, 4)}.get(n)
    if not box or any(len(r) != n for r in g):
        raise GameError("a sudoku is a square of 4, 6, 8, 9, 12 or 16 with 0 or . for the empty cells")
    allv = (1 << n) - 1
    rows, cols, boxes = [0] * n, [0] * n, [0] * n
    at = [[r // box[0] * box[0] + c // box[1] for c in range(n)] for r in range(n)]
    empty = []
    for r in range(n):
        for c in range(n):
            v = g[r][c]
            if not v:
                empty.append((r, c))
                continue
            bit = 1 << (v - 1)
            if v > n or (rows[r] | cols[c] | boxes[at[r][c]]) & bit:
                raise GameError(f"the {v} at {spot(r, c)} clashes with another {v}: a number was read wrongly")
            rows[r] |= bit
            cols[c] |= bit
            boxes[at[r][c]] |= bit
    out = []

    def go():
        if not empty:
            out.append([r[:] for r in g])
            return
        few, best = 99, None
        for i, (r, c) in enumerate(empty):
            free = allv & ~(rows[r] | cols[c] | boxes[at[r][c]])
            k = free.bit_count()
            if k < few:
                few, best = k, (i, r, c, free)
                if k < 2:
                    break
        if few == 0:
            return
        i, r, c, free = best
        empty[i], empty[-1] = empty[-1], empty[i]
        empty.pop()
        while free and len(out) < limit:
            bit = free & -free
            free ^= bit
            rows[r] |= bit
            cols[c] |= bit
            boxes[at[r][c]] |= bit
            g[r][c] = bit.bit_length()
            go()
            rows[r] ^= bit
            cols[c] ^= bit
            boxes[at[r][c]] ^= bit
        g[r][c] = 0
        empty.append((r, c))
        empty[i], empty[-1] = empty[-1], empty[i]
    go()
    return out


# ── words ──
# Common five-letter words, for Wordle and friends when the speech model's word list isn't on this laptop.
_FIVE = """about above abuse actor acute admit adopt adult after again agent agree ahead alarm album alert alike alive allow alone along
alter among anger angle angry apart apple apply arena argue arise array aside asset audio avoid award aware badly baker basic beach began
begin being below bench birth black blame blank blast blind block blood bloom board boost booth bound brain brand brave bread break breed
brick bride brief bring broad broke brown brush build built burst buyer cabin cable candy carry catch cause chain chair chalk charm chart
chase cheap check cheek cheer chess chest chief child china choir chose civil claim clash class clean clear clerk click cliff climb clock
close cloth cloud coach coast could count court cover crack craft crane crash crazy cream crime crisp cross crowd crown crude curve cycle
daily dance dated dealt death debut decay delay depth diary dirty doubt dozen draft drain drama drank drawn dream dress dried drift drill
drink drive drove dying eager early earth eight elect elite empty enemy enjoy enter entry equal error essay event every exact exist extra
faith false fancy fatal fault favor feast fence fewer fiber field fifth fifty fight final first fixed flame flash fleet flesh float flood
floor flour fluid focus force forth forty forum found frame frank fraud fresh front frost fruit fully funny ghost giant given glass globe
glory glove going grace grade grain grand grant grape graph grasp grass grave great green greet grief gross group grown guard guess guest
guide habit happy harsh heart heavy hence honey honor horse hotel house human humor ideal image imply index inner input irony issue ivory
jelly jewel joint judge juice knife knock known label labor large laser later laugh layer learn lease least leave legal lemon level light
limit linen liver local logic loose lorry lover lower loyal lucky lunch magic major maker march match maybe mayor medal media mercy merit
metal meter might minor minus mixed model money month moral motor mount mouse mouth movie music naive nerve never newly night noble noise
north novel nurse ocean offer often onion opera orbit order other ought outer owner paint panel panic paper party pasta patch pause peace
pearl phase phone photo piano piece pilot pinch pitch place plain plane plant plate point porch pound power press price pride prime print
prior prize proof proud prove punch pupil queen query quest quick quiet quite quota quote radar radio raise rally ranch range rapid ratio
reach react ready realm rebel refer relax reply rider ridge rifle right rigid risky rival river roast robot rocky roman rough round route
royal rugby ruler rural saint salad salon sauce scale scare scene scent scope score scout screw seize sense serve seven shade shake shall
shame shape share shark sharp sheep sheer sheet shelf shell shift shine shirt shock shoot shore short shout shown sight silly since sixth
sixty skill skirt slate sleep slice slide slope small smart smell smile smoke snake solar solid solve sorry sound south space spare spark
speak speed spell spend spent spice spine spite split spoke spoon sport spray squad stack staff stage stain stair stake stamp stand stare
start state steal steam steel steep steer stick stiff still stock stone stood store storm story stove strip stuck study stuff style sugar
suite sunny super surge swear sweat sweep sweet swift swing sword table taken taste teach teeth thank theft their theme there these thick
thief thing think third those three threw throw thumb tiger tight timer tired title toast today token tooth topic total touch tough tower
toxic trace track trade trail train trait trash treat trend trial tribe trick tried troop truck truly trunk trust truth tutor twice twist
ultra uncle under union unite unity until upper upset urban usage usual valid value vapor vault video virus visit vital vocal voice voter
wagon waist waste watch water weary weigh weird whale wheat wheel where which while white whole whose widow width woman world worry worse
worst worth would wound wrist write wrong wrote yield young youth zebra""".split()


@lru_cache(1)
def words() -> dict[str, int]:
    """English words with their rank (0 = most common): the list above, and the whole words the speech model already on this
    laptop knows. Not a full dictionary: a rare word can be missing."""
    out = {w: 400 + i * 4 for i, w in enumerate(_FIVE)}
    try:
        from ..config import DATA
        for f in (DATA / "models").glob("models--Systran--faster-whisper-*/snapshots/*/vocabulary.txt"):
            rank = 0
            for ln in f.read_text(encoding="utf-8", errors="ignore").splitlines():
                if re.fullmatch(r"[\u0120 ][a-z]{2,}", ln):
                    rank += 1
                    out[ln[1:]] = min(out.get(ln[1:], 10 ** 9), rank)
            break
    except OSError:
        pass
    return out


@lru_cache(400000)
def wordle_marks(guess: str, answer: str) -> str:
    """g = right place, y = elsewhere, - = not (again) in the word."""
    out, left = ["-"] * len(guess), {}
    for i, (a, b) in enumerate(zip(guess, answer)):
        if a == b:
            out[i] = "g"
        else:
            left[b] = left.get(b, 0) + 1
    for i, a in enumerate(guess):
        if out[i] == "-" and left.get(a):
            out[i] = "y"
            left[a] -= 1
    return "".join(out)


def _tries(guesses) -> list[tuple[str, str]]:
    """'crane -y--g, sloth gg---' or a list of such: (guess, marks) pairs."""
    text = " ".join(str(x) if not isinstance(x, dict) else f"{x.get('guess')} {x.get('marks') or x.get('result')}" for x in guesses) \
        if isinstance(guesses, (list, tuple)) else str(guesses or "")
    text = text.translate(str.maketrans({"🟩": "g", "🟨": "y", "⬛": "-", "⬜": "-", "🟧": "g", "🟦": "y"}))
    parts = [p for p in re.split(r"[\s,;:=]+", text) if p]
    if len(parts) % 2:
        raise GameError("give each guess with its marks, e.g. 'crane -y--g' (g = right place, y = in the word, - = not in it)")
    out = []
    for a, m in zip(parts[::2], parts[1::2]):
        m = re.sub(r"[bxnw._0*]", "-", m.lower())
        if len(a) != len(m) or not re.fullmatch(r"[gy-]+", m):
            raise GameError(f"the marks {m!r} don't fit the guess {a!r}: one of g, y or - for every letter")
        out.append((a.lower(), m))
    return out


def wordle(guesses, length: int = 5) -> tuple[str, list[str], str]:
    """(best guess, words still possible, why)."""
    tries = _tries(guesses)
    n = len(tries[0][0]) if tries else length
    known = {w: r for w, r in words().items() if len(w) == n}
    left = [w for w in known if all(wordle_marks(a, w) == m for a, m in tries)]
    left.sort(key=known.get)
    if not tries and n == 5:
        return "crane", left, "a strong opening: its letters are common in the right places"
    if not left:
        raise GameError("no word I know fits all these marks. Check the marks; if they are right, the answer is a rare word: think of "
                        "one that fits and try it")
    if len(left) <= 2:
        return left[0], left, "it's the only word I know that fits" if len(left) == 1 else "it's the commoner of the two that fit"
    pool = left[:400]
    asks = left[:250] + ([w for w in sorted(known, key=known.get)[:1500] if w not in left] if len(left) > 3 else [])

    def cost(w):
        split: dict = {}
        for a in pool:
            k = wordle_marks(w, a)
            split[k] = split.get(k, 0) + 1
        return sum(v * v for v in split.values()) / len(pool) - (0.7 if w in left else 0) - 0.2 * (known[w] < 2000)
    top = min(asks, key=cost)
    return top, left, f"{len(left)} words still fit; this guess splits them up best" + ("" if top in left else " (it can't be the answer itself)")


def hangman(pattern: str, wrong: str = "") -> tuple[str, list[str]]:
    """(best letter, words that fit). pattern like '_ a _ e'."""
    p = re.sub(r"\s", "", pattern.lower()) if re.search(r"[_?.*-]\s", pattern + " ") or " " in pattern.strip() else pattern.lower()
    p = re.sub(r"[?.*-]", "_", p)
    gone = set(re.findall(r"[a-z]", str(wrong).lower())) - set(p)
    shown = set(p) - {"_"}
    fits = [w for w in words() if len(w) == len(p) and all((a == b) if a != "_" else (b not in gone and b not in shown) for a, b in zip(p, w))]
    fits.sort(key=words().get)
    count: dict = {}
    for w in fits:
        for ch in set(w) - shown:
            count[ch] = count.get(ch, 0) + 1 / (1 + words()[w] / 3000)
    if not count:
        rest = [c for c in "etaoinshrdlucmfwypvbgkjqxz" if c not in gone and c not in shown]
        if not rest or "_" not in p:
            raise GameError("nothing is left to guess")
        return rest[0], []
    return max(sorted(count), key=count.get), fits


def anagrams(letters: str, shortest: int = 0) -> list[str]:
    from collections import Counter
    have = Counter(re.findall(r"[a-z]", letters.lower()))
    n = sum(have.values())
    shortest = shortest or n
    return sorted((w for w in words() if shortest <= len(w) <= n and not Counter(w) - have), key=lambda w: (-len(w), words()[w]))


def make_number(numbers: list[int], target: int, use_all: bool = False, seconds: float = 6.0) -> tuple[str, float]:
    """The numbers game (Countdown, 24): (expression, its value), the nearest one if the target can't be made."""
    from fractions import Fraction
    end, best, seen = time.time() + seconds, ["", None], set()

    def go(items):
        key = tuple(sorted(v for v, _ in items))
        if key in seen:
            return False
        seen.add(key)
        for v, e in items if not use_all or len(items) == 1 else ():
            if best[1] is None or abs(v - target) < abs(best[1] - target):
                best[:] = [e, v]
                if v == target:
                    return True
        if time.time() > end:
            return True
        for (i, (a, ea)), (j, (b, eb)) in combinations(enumerate(items), 2):
            rest = [x for k, x in enumerate(items) if k not in (i, j)]
            opts = [(a + b, f"({ea} + {eb})"), (a * b, f"{ea} * {eb}"), (a - b, f"({ea} - {eb})"), (b - a, f"({eb} - {ea})")]
            if b:
                opts.append((a / b, f"{ea} / {eb if eb.isdigit() or _wraps(eb) else '(' + eb + ')'}"))
            if a:
                opts.append((b / a, f"{eb} / {ea if ea.isdigit() or _wraps(ea) else '(' + ea + ')'}"))
            for v, e in opts:
                if not use_all and (v <= 0 or v.denominator != 1):      # Countdown: whole numbers all the way
                    continue
                if go(rest + [(v, e)]):
                    return True
        return False
    go([(Fraction(n), str(n)) for n in numbers])
    e = best[0]
    return (e[1:-1] if e.startswith("(") and e.endswith(")") and _wraps(e) else e), float(best[1]) if best[1] is not None else 0.0


def _wraps(e: str) -> bool:
    depth = 0
    for i, ch in enumerate(e):
        depth += (ch == "(") - (ch == ")")
        if depth == 0:
            return i == len(e) - 1
    return False


def mastermind(guesses: list, colours: int = 6, pegs: int = 4) -> tuple[str, int]:
    """guesses like ['1122 1 0', ...] = code, right place, right colour elsewhere. (next guess, codes still possible)."""
    if colours ** pegs > 60000:
        raise GameError("that is too many codes to search")

    def score(a, b):
        same = sum(x == y for x, y in zip(a, b))
        return same, sum(min(a.count(c), b.count(c)) for c in set(a)) - same
    seen = []
    for g in guesses:
        nums = re.findall(r"\d+", str(g))
        if len(nums) != 3 or len(nums[0]) != pegs:
            raise GameError("write every guess as 'code exact near', e.g. '1123 1 2'")
        seen.append((nums[0], (int(nums[1]), int(nums[2]))))
    codes = ["".join(p) for p in product("123456789"[:colours], repeat=pegs)]
    left = [c for c in codes if all(score(g, c) == s for g, s in seen)]
    if not left:
        raise GameError("no code fits all these answers: one of them was read wrongly")
    if not seen:
        return ("1122" + "3344")[:pegs], len(left)
    if len(left) < 3:
        return left[0], len(left)

    def worst(g):
        split: dict = {}
        for c in left[:300]:
            k = score(g, c)
            split[k] = split.get(k, 0) + 1
        return max(split.values()), g not in left_set
    left_set = set(left)
    return min((codes if len(codes) <= 1300 else left[:300]), key=worst), len(left)


# ───────────────────────── which game is it? ─────────────────────────
def engine(game: str, rows: int = 0, cols: int = 0, line: int = 0) -> TwoPlayer | None:
    """The engine for a two-player game by any of its names (None: it's a puzzle, or unknown)."""
    g = re.sub(r"[^a-z0-9]", "", str(game).lower())
    if g in ("tictactoe", "noughtsandcrosses", "noughtscrosses", "xo", "xoxo", "xando", "ttt", "tic", "tictactic", "tictac"):
        r = rows or 3
        c = cols or r
        return _krow(r, c, line or (3 if min(r, c) == 3 else 4 if min(r, c) < 10 else 5))
    if g in ("gomoku", "fiveinarow", "5inarow", "caro", "renju", "gobang", "omok", "connect5", "connectfive"):
        return _krow(rows or 15, cols or rows or 15, line or 5)
    if g in ("connect4", "connectfour", "fourinarow", "4inarow", "4inaline", "fourinaline"):
        return ConnectFour(rows or 6, cols or 7)
    if g in ("reversi", "othello"):
        return Reversi()
    if g in ("checkers", "draughts", "englishdraughts", "draft", "drafts"):
        return Checkers()
    if g == "chess":
        return Chess()
    return None


@lru_cache(8)
def _krow(rows, cols, k):
    if not (3 <= rows <= 20 and 3 <= cols <= 20 and 3 <= k <= max(rows, cols)):
        raise GameError("the board can be 3 to 20 cells wide and high, with at least 3 in a row to win")
    return KRow(rows, cols, k)


GAMES = ["tic-tac-toe", "connect four", "gomoku", "reversi", "checkers", "chess", "nim", "2048", "minesweeper", "sudoku", "wordle",
         "hangman", "anagram", "numbers", "mastermind"]


def _ints(x) -> list[int]:
    return [int(n) for n in re.findall(r"\d+", " ".join(map(str, x)) if isinstance(x, (list, tuple)) else str(x or ""))]


@tool("game_move",
      "Work out the best move in a game or puzzle by computing it (exact look-ahead in code). ALWAYS use this instead of choosing a move "
      "yourself: a guessed move loses. Give the position exactly as you see it; it checks the rules, so an impossible board comes back as "
      "an error (then look at the board again). To play a game on a web page use `play_game`, which does everything itself. "
      "game: " + ", ".join(GAMES) + ". board: rows from top to bottom, '.' = empty. tic-tac-toe / gomoku: X and O; connect four: X and O or R "
      "and Y; reversi: B and W; checkers: b w (kings B W), b starts at the top; chess: FEN, or 8 rows; 2048: numbers, 0 = empty; "
      "minesweeper: digits, # closed, F flag, with mines = how many; sudoku: digits, 0 = empty. "
      "turn: whose move it is. move: a move to check (is it allowed, what comes of it) instead of asking for the best. "
      "line: how many in a row win on a bigger board. clues: wordle = guesses with marks 'crane -y--g, ...' (g right place, y in the word, "
      "- not); hangman = '_ a _ e' (letters = wrong ones so far); anagram = letters; nim = the piles '3 4 5' (misere=true when "
      "taking the last loses); numbers = the numbers, target = what to reach (Countdown, 24); mastermind = '1122 1 0, ...'.",
      {"game": {"type": "string"}, "board": {"type": "string"}, "turn": {"type": "string"}, "move": {"type": "string"},
       "line": {"type": "integer"}, "clues": {"type": "string"}, "letters": {"type": "string"}, "target": {"type": "integer"},
       "mines": {"type": "integer"}, "misere": {"type": "boolean"}, "limit": {"type": "integer", "description": "nim: most that may be taken at once"},
       "seconds": {"type": "number"}},
      ["game"], group="games")
def game_move(ctx, game: str, board: str = "", turn: str = "", move: str = "", line: int = 0, clues: str = "", letters: str = "",
              target: int = 0, mines: int = 0, misere: bool = False, limit: int = 0, seconds: float = 0):
    try:
        return _answer(game, board, turn, move, line, clues, letters, target, mines, misere, limit, max(0.2, min(30.0, float(seconds or 3))))
    except GameError as e:
        return f"Error: {e}."


def _answer(game, board, turn, move, line, clues, letters, target, mines, misere, limit, seconds) -> str:
    g = re.sub(r"[^a-z0-9]", "", str(game).lower())
    rows = _rows(board) if board and g != "chess" else []
    e = engine(game, len(rows), len(rows[0]) if rows else 0, line)
    if e is not None:
        if not board and g != "chess":
            s = e.start()
        else:
            s = e.parse(board, turn)
        over = e.result(s)
        if over:
            return f"The game is already over: {'a draw' if over == 'draw' else over + ' has won'}.\n{e.show(s)}"
        if move:
            m = e.read_move(s, move)
            after = e.play(s, m)
            best, why = e.best(s, seconds)
            res = e.result(after)
            same = best == m
            return (f"{e.say(s, m)} is allowed" + (f" and ends the game: {'a draw' if res == 'draw' else res + ' wins'}." if res else ".") +
                    ("" if res else f" It is also the best move ({why})." if same else f" Better: {e.say(s, best)}, because {why}.") +
                    f"\nBoard after it:\n{e.show(after)}")
        m, why = e.best(s, seconds)
        after = e.play(s, m)
        res = e.result(after)
        return (f"Best move for {s[1]}: {e.say(s, m)}. Why: {why}.\nBoard after it:\n{e.show(after)}" +
                (f"\nThat ends the game: {'a draw' if res == 'draw' else res + ' wins'}." if res else "") +
                (f"\nFEN after it: {after[2]}" if g == "chess" else ""))
    if g == "nim":
        piles = _ints(clues or board)
        i, k, why = nim(piles, misere, limit)
        return f"Take {k} from pile {i + 1} (it has {piles[i]}). Why: {why}."
    if g == "2048":
        grid = Tiles2048.parse(board)
        way, why = Tiles2048.best(grid, min(seconds, 3))
        after, _ = Tiles2048.slide(grid, way)
        return f"Best move: {way}. Why: {why}.\nBoard after it (before the new tile):\n" + "\n".join(" ".join(map(str, r)) for r in after)
    if g in ("minesweeper", "mines"):
        if not rows:
            raise GameError("give the minesweeper board: digits, # for closed cells, F for flags")
        got = minesweeper(rows, mines)
        if got["safe"]:
            return ("Certainly safe: " + ", ".join(spot(*x) for x in got["safe"][:40]) + "." +
                    (" Certainly mines: " + ", ".join(spot(*x) for x in got["mines"][:40]) + "." if got["mines"] else ""))
        if got["guess"] is None:
            return "Every closed cell left is a mine: the board is solved."
        return (f"Nothing is certain here. The best chance: {spot(*got['guess'])}, a mine with {got['risk']:.0%}." +
                (" Certainly mines: " + ", ".join(spot(*x) for x in got["mines"][:40]) + "." if got["mines"] else ""))
    if g == "sudoku":
        found = sudoku(rows)
        if not found:
            raise GameError("this sudoku has no solution: a number was read wrongly")
        return (("Solved (it's the only solution):\n" if len(found) == 1 else "It has more than one solution; one of them:\n") +
                "\n".join(" ".join(str(v) if v < 10 else chr(55 + v) for v in r) for r in found[0]))
    if g in ("wordle", "wordguess"):
        w, left, why = wordle(clues, int(target or 5))
        return f"Next guess: {w.upper()}. Why: {why}." + (f" Possible: {', '.join(left[:12])}." if len(left) <= 40 and clues else "")
    if g == "hangman":
        ch, fits = hangman(clues or board, letters)
        return f"Next letter: {ch.upper()}. " + (f"{len(fits)} words I know fit, e.g. {', '.join(fits[:8])}." if fits else
                                                 "No word I know fits; it's the most common letter left.")
    if g in ("anagram", "anagrams", "wordscramble", "unscramble"):
        src = clues or letters or board
        full = anagrams(src)
        some = full or anagrams(src, max(3, len(re.findall(r'[a-z]', src.lower())) - 3))
        return ("Uses every letter: " if full else "No word I know uses every letter. Longest: ") + (", ".join(some[:15]) or "none") + "."
    if g in ("numbers", "countdown", "24", "24game", "makeanumber"):
        nums = _ints(clues or board)
        goal = target or (24 if "24" in g else 0)
        if len(nums) < 2 or not goal or len(nums) > 7:
            raise GameError("give 2 to 7 numbers in clues and the target")
        all_of_them = goal == 24 and len(nums) == 4
        text, got = make_number(nums, goal, use_all=all_of_them)
        return f"{text} = {got:g}" + ("." if got == goal else f". {goal} itself can't be made" +
                                      (" with all of them." if all_of_them else "; this is the nearest I found."))
    if g == "mastermind":
        code, n = mastermind([x for x in re.split(r"[,;\n]", str(clues)) if x.strip()], int(limit or 6), int(line or 4))
        return f"Next guess: {code} ({n} code{'s' if n != 1 else ''} still possible)."
    raise GameError(f"I have no engine for {game!r}; I have {', '.join(GAMES)}. For another exact puzzle write a short program with the "
                    "coding tools and let it search, instead of guessing")


# ───────────────────────── eyes for a board on a page ─────────────────────────
_WORDS_FOR = {
    "x": {"x", "✕", "✖", "×", "❌", "✗", "✘", "╳", "cross", "ex", "xmark", "playerx", "markx", "isx"},
    "o": {"o", "○", "⭕", "◯", "nought", "naught", "circle", "playero", "marko", "iso", "ring"},
    "red": {"red", "🔴", "🟥"}, "yellow": {"yellow", "🟡", "🟨"}, "black": {"black", "⚫", "●"}, "white": {"white", "⚪"},
    "blue": {"blue", "🔵"}, "green": {"green", "🟢"},
    "p1": {"p1", "player1", "playerone", "human", "you"}, "p2": {"p2", "player2", "playertwo", "computer", "cpu", "ai", "bot", "opponent"}}
_MEANS = {w: k for k, ws in _WORDS_FOR.items() for w in ws}


def dom_mark(cell: dict, base: set | frozenset = frozenset()) -> str | None:
    """What a cell of a page says it holds, by its text, names and classes; None = nothing, '?' = it says two things."""
    text = (cell.get("text") or "").strip()
    low = text.lower()
    if low in _MEANS:
        return _MEANS[low]
    if low == "0":
        return "o"
    got = {_MEANS[t] for t in set(cell.get("names") or ()) - set(base) if t in _MEANS}
    if len(got) > 1:                                     # "player1 x", "disc red p1": the plainest one says it
        for kinds in (("x", "o"), ("red", "yellow", "black", "white", "blue", "green"), ("p1", "p2")):
            hit = got & set(kinds)
            if len(hit) == 1:
                return hit.pop()
        return "?"
    return got.pop() if got else None


class Eyes:
    """Reads one board on the page again and again: what the page says about a cell where it says something, else what the cell
    looks like next to how it looked before. The looks of the pieces are learned from positions that are certain."""

    def __init__(self, b, rows: int, cols: int, on_lines: bool = False):
        self.b, self.rows, self.cols, self.on_lines = b, rows, cols, on_lines
        self.grid = None
        self.base_names: list = []
        self.base_look: list = []
        self.words: dict[str, str] = {}               # what the page calls a piece -> the engine's symbol
        self.looks: dict[tuple, object] = {}          # (symbol, shade) -> how it looks
        self.trust_page = False                       # the page's own words have proved right: no pictures needed

    def find(self) -> bool:
        self.grid = self.b.board(self.rows, self.cols, self.on_lines)
        return self.grid is not None

    def cell(self, i: int) -> tuple[float, float]:
        c = self.grid["cells"][i]
        return c["x"], c["y"]

    def _pictures(self) -> list | None:
        import io

        import numpy as np
        from PIL import Image, ImageFilter
        img = Image.open(io.BytesIO(self.b.screenshot(quality=92, pointer=False))).convert("RGB")
        vw, _ = self.b.js("[innerWidth, innerHeight]") or [img.width, 0]
        k = img.width / vw
        half_w, half_h = self.grid["w"] * 0.36 * k, self.grid["h"] * 0.36 * k
        out = []
        for c in self.grid["cells"]:
            x, y = c["x"] * k, c["y"] * k
            out.append(np.asarray(img.crop((int(x - half_w), int(y - half_h), int(x + half_w) + 1, int(y + half_h) + 1))
                                  .filter(ImageFilter.BoxBlur(0.6)).resize((26, 26), Image.BILINEAR), dtype=np.int16))
        return out

    @staticmethod
    def _apart(a, b) -> float:
        """0 = the same picture, 1 = nothing in common."""
        import numpy as np
        return float((np.abs(a - b).max(axis=2) > 30).mean())

    @classmethod
    def _unlike(cls, a, b) -> float:
        """The same, but a piece that only got paler or darker (a finished board fades) still counts as itself."""
        import numpy as np
        d = cls._apart(a, b)
        if d > 0.02 and a.std() > 5 and b.std() > 5:
            x, y = (v - v.mean(axis=(0, 1)) for v in (a, b))        # colour by colour: a red disc isn't a paler white one
            d = min(d, 0.02 + 0.5 * (1 - float((x * y).sum() / (np.sqrt((x * x).sum() * (y * y).sum()) + 1e-6))))
        return d

    @staticmethod
    def _piece(a):
        """The cell without its background, whatever colour that is: pages colour the last move's cells."""
        import numpy as np
        rim = np.concatenate([a[:3].reshape(-1, 3), a[-3:].reshape(-1, 3), a[:, :3].reshape(-1, 3), a[:, -3:].reshape(-1, 3)])
        out = a.copy()
        out[np.abs(a - np.median(rim, axis=0)).max(axis=2) <= 40] = -200
        return out

    def _alike(self, a, b, bare_a, bare_b) -> float:
        return min(self._apart(a, b), 0.01 + self._apart(bare_a, bare_b))

    def glance(self) -> tuple[list, list | None] | None:
        """(what the page says per cell, pictures per cell or None); None while the board isn't there."""
        if self.grid is None or self.grid["how"] == "page":
            fresh = self.b.board(self.rows, self.cols, self.on_lines, picture=self.grid is None)
            if fresh is None:
                return None
            self.grid = fresh
        says = [dom_mark(c, self.base_names[i] if self.base_names else frozenset()) for i, c in enumerate(self.grid["cells"])] \
            if self.grid["how"] == "page" else [None] * len(self.grid["cells"])
        return says, (None if self.trust_page else self._pictures())

    def blank(self) -> bool:
        """Remember the board as it is now as an empty one. False if the cells don't look alike (then it isn't empty)."""
        self.base_names, self.trust_page = [], False
        common = set.intersection(*(set(c.get("names") or ()) for c in self.grid["cells"]))
        seen = self.glance()
        if seen is None:
            return False
        says, looks = seen
        texts = [(c.get("text") or "").strip() for c in self.grid["cells"]]
        if self.grid["how"] == "page":
            marks = [dom_mark(c, common) for c in self.grid["cells"]]
            numbered = len(set(texts)) == len(texts) and all(re.fullmatch(r"\w{1,3}", t) for t in texts)      # 1..9 printed in empty cells
            if any(m for m in marks) and not numbered and len(set(marks)) > 1:
                return False
        for shade in (0, 1):                     # chequered boards: compare like with like
            group = [looks[i] for i in range(len(looks)) if (i // self.cols + i % self.cols) % 2 == shade]
            if sum(self._apart(group[0], g) > 0.09 for g in group[1:]) > 0:
                import numpy as np
                mid = np.median(np.stack(group), axis=0)
                if sum(self._apart(mid, g) > 0.09 for g in group):
                    if not (self.grid["how"] == "page" and all(texts)):
                        return False
        self.base_names = [frozenset(c.get("names") or ()) for c in self.grid["cells"]]
        self.base_look = looks
        return True

    def learn(self, cells: str):
        """The position is certain: remember how its pieces look and what the page calls them."""
        seen = self.glance()
        if seen is None:
            return
        says, looks = seen
        self._learn(cells, says, looks)

    def _learn(self, cells, says, looks):
        if self.grid["how"] == "page":
            full = [(says[i], x) for i, x in enumerate(cells) if x != "."]
            names = {}
            ok = bool(full) and all(m and m != "?" for m, _ in full) and not any(says[i] for i, x in enumerate(cells) if x == ".")
            for m, x in full:
                ok = ok and names.setdefault(m, x) == x
            ok = ok and len(set(names.values())) == len(names)
            if ok:
                for m, x in names.items():
                    if self.words.get(m, x) != x:
                        ok = False
                    self.words[m] = x
                if ok and len(set(self.words.values())) == 2:      # both sides seen, and the page named every piece right
                    self.trust_page = True
        for i, x in enumerate(cells):
            shade = (i // self.cols + i % self.cols) % 2
            if looks is not None and (x != "." or not self.base_look):
                self.looks.setdefault((x, shade), looks[i])
                self.looks.setdefault((x, 1 - shade), looks[i]) if self.base_look else None

    def costs(self, says, looks) -> list[dict]:
        """Per cell: how badly each symbol fits (0 = certainly it, 1 = certainly not); '' = a piece not seen before."""
        out = []
        kinds = {x for x, _ in self.looks} | set(self.words.values())
        bare = {} if self.trust_page or self.base_look else {k: self._piece(pic) for k, pic in self.looks.items()}
        for i in range(self.rows * self.cols):
            if self.trust_page:
                x = self.words.get(says[i], "." if says[i] is None else "?")
                out.append({k: float(k != x) for k in kinds | {"."}} | {"": 1.0})
                continue
            shade = (i // self.cols + i % self.cols) % 2
            if self.base_look:
                apart = {x: self._unlike(looks[i], pic) for (x, sh), pic in self.looks.items() if sh == shade and x != "."}
                apart["."] = self._unlike(looks[i], self.base_look[i])
            else:
                mine, apart = self._piece(looks[i]), {}
                for (x, sh), pic in self.looks.items():
                    if sh == shade or (x, shade) not in self.looks:         # not seen yet on this colour of square: the piece alone counts
                        d = self._alike(looks[i], pic, mine, bare[(x, sh)])
                        apart[x] = min(d, apart.get(x, 9.0))
            cost, strange = {}, 1.0
            for x, d in apart.items():
                rest = min((v for y, v in apart.items() if y != x), default=1.0)
                near = 0.0 if x == "." and d < 0.012 else d
                off = min(1.0, near / (0.04 if x == "." and self.base_look else 0.1))        # how far from what it should look like
                cost[x] = 0.5 * near / (near + rest + 0.004) + 0.5 * off
                strange = min(strange, off)
            cost[""] = 1.0 - strange                      # like nothing seen so far: a piece that is new here
            word = says[i]
            if word and word != "?" and self.words.get(word):
                for x in list(cost):
                    cost[x] = 0.0 if x == self.words[word] else 1.0
            elif word and word != "?":
                cost[""], cost["."] = 0.1, 1.0
            out.append(cost)
        return out

    @staticmethod
    def misfit(costs: list[dict], cells: str) -> float:
        return sum(c.get(x, c[""]) for c, x in zip(costs, cells))


# ───────────────────────── playing on a page ─────────────────────────
_STAKES = re.compile(r"casino|\bbets?\b|betting|bookmaker|\bslots?\b|roulette|poker|blackjack|jackpot|wager|gambl|sportsbook|stake\.com|"
                     r"1xbet|bet9ja|betway|sportybet|deposit (now|bonus)|play for (real )?money|real[- ]money", re.I)
_ONLINE = re.compile(r"(^|\.)(chess\.com|lichess\.org|chess24\.com|playok\.com|boardgamearena\.com|buddyboardgames\.com|gameknot\.com|"
                     r"flyordie\.com|chesstempo\.com|vint\.ee|papergames\.io|playchess\.com|livegames\.\w+|lidraughts\.org|eothello\.com)$", re.I)
_VS_COMPUTER = re.compile(r"\b(computer|bots?|cpu|stockfish|engine|a\.?i\.?|robot|1 ?player|single ?player|machine)\b|/(ai|computer|bot)\b", re.I)
_RATED = re.compile(r"\brated (game|match|\u2022|·|blitz|rapid|bullet|classical)|\branked (match|game)|\brating:? ?\d{3,4}\b", re.I)
_FRIEND = re.compile(r"\b(friend|brother|sister|me|us|mum|mom|dad|cousin|wife|husband|son|daughter|against me|with me)\b", re.I)
_BEGIN = re.compile(r"^\W*(play|start|start game|play now|new game|start new game|play game|let'?s (go|play)|vs\.? computer|play (vs\.?|against|with) "
                    r"(the )?(computer|ai|bot|cpu)|(1|one|single) player|computer|continue to game|begin)\W*$", re.I)
_AGAIN = re.compile(r"^\W*(play again|new game|restart( game)?|rematch|reset( game| board)?|start new game|next (game|round)|try again|again|start over|replay)\W*$", re.I)


def unfair(url: str, title: str, text: str, said: str) -> str:
    """Why this game mustn't be played by Angelic ('' = it's fine): money, or strangers who think they play a person."""
    from urllib.parse import urlparse
    host = (urlparse(url).hostname or "").lower()
    if _STAKES.search(f"{host} {title}") or len(_STAKES.findall(text[:4000])) >= 3:
        return "this is a gambling or betting site: I don't play for money"
    if _RATED.search(text[:4000]) and not _VS_COMPUTER.search(f"{url} {title}"):
        return ("this is a rated game against a person online. Playing it with a computer's help is cheating, so I won't. I can play the "
                "site's computer, or practise with the user")
    if _ONLINE.search(host) and not _VS_COMPUTER.search(f"{url} {title}") and not _FRIEND.search(
            re.sub(r"\b(play|show|tell|let|for|give|open)\b[^.]{0,12}\bme\b", " ", said)):
        return ("on this site the other side is usually a stranger, and using a computer's help against them is cheating. I can play "
                "the site's computer instead (open its 'play the computer' page), or a friend who knows it's me")
    return ""


class Table:
    """One sitting at a game in the browser: clicking with the send guard, adverts, buttons, waiting, stopping."""

    def __init__(self, ctx, b, minutes: float, wait: float):
        self.ctx, self.b, self.wait = ctx, b, wait
        self.t0, self.end = time.time(), time.time() + 60 * minutes
        self.home = str(b.js("location.href") or "").split("#")[0]
        self.notes: list[str] = []

    def alive(self):
        from ..core import runtime
        runtime.check()
        if self.ctx.cancel is not None and self.ctx.cancel.is_set():
            raise runtime.Cancelled("stopped by the user")
        if time.time() > self.end:
            raise GameError("the time I was given for this game is over")

    def rest(self, seconds: float):
        from ..core import runtime
        self.alive()
        runtime.sleep(seconds)

    def press(self, x: float, y: float, label: str = "") -> None:
        """A real click with Angelic's mouse, after the same look at what's there as every other click (tools/browser.py)."""
        from .browser import _hold
        self.alive()
        no = _hold(self.ctx, self.b, "click", x, y, label)
        if no:
            raise GameError(no)
        self.b._mouse(x, y)

    def button(self, pattern: re.Pattern, below: bool = False) -> bool:
        """Press the page's button whose words match (never a link that leaves the page). below: also one further down, scrolled to first."""
        if below and not any(pattern.search(it["label"]) for it in self.b.js(BUTTONS_JS) or []):
            hit = next((it for it in self.b.js(BUTTONS_JS.replace("r.bottom < 0 || r.top > innerHeight", "false")) or [] if pattern.search(it["label"])), None)
            if hit is None:
                return False
            self.b.js(f"scrollBy({{top: {hit['y']:.0f} - innerHeight / 2, behavior: 'instant'}})")
            self.rest(0.3)
        for it in self.b.js(BUTTONS_JS) or []:
            if pattern.search(it["label"]):
                self.press(it["x"], it["y"], it["label"])
                self.rest(0.7)
                return True
        return False

    def clear(self, x: float, y: float) -> bool:
        """Is this spot of the page free to click? An advert or pop-up on top is closed the way a person would (its own close
        button, waiting for it if it counts down). False if it can't be."""
        from .browser import _close_ad
        said = _close_ad(self.b)
        if said:
            self.notes.append("closed a full-page advert")
        end, told = time.time() + 16, False
        while True:
            self.alive()
            over = self.b.js(f"({COVER_JS})({x:.1f}, {y:.1f})")
            if not over:
                if told:
                    self.notes.append("closed an advert or pop-up that covered the board")
                return True
            told = True
            if over.get("close"):
                c = over["close"]
                self.press(c["x"], c["y"], c.get("label") or "")
                self.rest(0.5)
                if str(self.b.js("location.href") or "").split("#")[0] != self.home:
                    self.b.back()
                    self.rest(0.5)
            else:
                self.b.key("Escape")
                self.rest(0.8)
            if time.time() > end:
                self.notes.append(f"something covers the board: {over.get('what', '')[:80]!r}")
                return False

    def aside(self, grid):
        """Take the mouse off the board, so that no hover effect is mistaken for a move."""
        cells = grid["cells"]
        y = max(c["y"] for c in cells) + grid["h"]
        x = min(c["x"] for c in cells) - grid["w"]
        vw, vh = self.b.js("[innerWidth, innerHeight]") or [1200, 800]
        x, y = (x if x > 2 else 2), (y if y < vh - 2 else vh - 2)
        self.b.cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        self.b._cur = (x, y)

    def words(self) -> str:
        return str(self.b.js("document.body ? document.body.innerText : ''") or "")


# the page's own buttons (and things that act like one), with where they are
BUTTONS_JS = r"""(() => { const out = [];
  for (const e of document.querySelectorAll('button,[role=button],input[type=button],input[type=submit],a,[onclick],label,div,span')) {
    if (/^(DIV|SPAN)$/.test(e.tagName) && (e.children.length > 1 || getComputedStyle(e).cursor !== 'pointer')) continue;
    const link = e.closest('a'); if (link) { const h = link.getAttribute('href') || ''; if (h && !/^(#|javascript:)/i.test(h)) continue; }
    const t = (e.innerText || e.value || e.getAttribute('aria-label') || e.title || '').trim().replace(/\s+/g, ' ');
    if (!t || t.length > 40) continue;
    const r = e.getBoundingClientRect();
    if (r.width < 8 || r.height < 8 || r.bottom < 0 || r.top > innerHeight || (e.checkVisibility && !e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}))) continue;
    out.push({label: t, x: r.left + r.width / 2, y: r.top + r.height / 2}); if (out.length > 150) break;
  } return out; })()"""

# is something lying over the game at this point (an advert, a pop-up), and where is its close button?
COVER_JS = r"""((x, y) => {
  let e = document.elementFromPoint(x, y); if (!e) return null;
  let top = null;
  for (let n = e; n && n !== document.body && n !== document.documentElement; n = n.parentElement) {
    const s = getComputedStyle(n), r = n.getBoundingClientRect();
    if ((s.position === 'fixed' || (s.position === 'absolute' && +s.zIndex > 9)) && r.width * r.height > innerWidth * innerHeight * 0.12) top = n;
  }
  if (!top) return null;
  const holdsBoard = window.__angelicCell && top.contains(window.__angelicCell);
  const bg = getComputedStyle(top).backgroundColor, clear = /rgba\(.*, ?0\)|transparent/.test(bg);
  if (holdsBoard || (clear && !top.innerText.trim() && !top.querySelector('iframe,img,video') && top.tagName !== 'IFRAME')) return null;
  const words = (top.innerText || top.getAttribute('aria-label') || top.tagName).trim().replace(/\s+/g, ' ').slice(0, 200);
  const consent = /cookie|consent|privacy/i.test(words + top.id + top.className);
  const good = consent ? /^\W*(reject( all)?|decline( all)?|only necessary|necessary only|continue without accepting)\W*$/i :
    /^\W*([x\u00d7\u2715\u2716]|close( ad)?|skip( ad)?|no,? thanks|not now|dismiss|maybe later|continue( to (the )?game)?|back to (the )?game|resume)\W*$/i;
  for (const b of [...top.querySelectorAll('button,[role=button],a,div,span,svg,i')].slice(0, 400)) {
    const r = b.getBoundingClientRect(); if (r.width < 6 || r.height < 6 || r.width > 320 || r.height > 120) continue;
    if (b.disabled || b.getAttribute('aria-disabled') === 'true') continue;
    if (b.tagName === 'A') { const h = b.getAttribute('href') || ''; if (h && !/^(#|javascript:)/i.test(h)) continue; }
    const t = (b.innerText || b.getAttribute('aria-label') || b.getAttribute('title') || '').trim();
    const c = typeof b.className === 'string' ? b.className : '';
    if (good.test(t) || (!consent && !t && /(^|[-_ ])(close|dismiss|skip)([-_ ]|$)/i.test(c + ' ' + b.id)))
      return {what: words, close: {x: r.left + r.width / 2, y: r.top + r.height / 2, label: t.slice(0, 40)}};
  }
  return {what: words};
})"""


def _changed_words(before: str, after: str) -> str:
    """The words on the page that weren't there before: the score, "You lose", "DRAW!"."""
    old = [ln.strip() for ln in before.splitlines() if ln.strip()]
    new = [ln.strip() for ln in after.splitlines() if ln.strip()]
    import difflib
    out = []
    for op, _, _, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if op in ("insert", "replace"):
            out += [f"{new[j - 1]} {new[j]}" if new[j].isdigit() and j else new[j] for j in range(j1, j2)]
    return " | ".join(dict.fromkeys(x[:60] for x in out[:8]))


class Match:
    """A two-player game on the page, from the first look to the end."""

    def __init__(self, table: Table, e: TwoPlayer, me: str, think: float):
        self.t, self.e, self.think = table, e, think
        self.me_said = str(me or "").strip().lower()
        self.eyes = Eyes(table.b, e.rows, e.cols, on_lines=isinstance(e, KRow) and e.k >= 5)
        self.me = ""
        self.log: list[str] = []
        self.took: list[float] = []
        self.s = None
        self.flipped = False                     # chess / checkers seen from the other side

    # ── the position at the beginning ──
    def sit_down(self) -> None:
        """Find the board and be sure of the position and of which side is mine."""
        e, eyes, t = self.e, self.eyes, self.t
        late = time.time() + 12                                    # a page that is still loading has no board yet
        while not eyes.find() and time.time() < late and t.b.js("document.readyState") != "complete":
            t.rest(0.7)
        for turn in range(4):
            if eyes.grid is not None or eyes.find():
                break
            if turn == 3 or not t.button(_BEGIN):
                if turn < 2:
                    t.rest(1.0)
                    continue
                raise GameError(f"I see no {e.rows} x {e.cols} board for {e.name} on this page")
        if not t.clear(*eyes.cell(len(eyes.grid["cells"]) // 2)):
            raise GameError("something covers the board and can't be closed")
        t.aside(eyes.grid)
        t.rest(0.25)
        if isinstance(e, (KRow, ConnectFour)):
            self._from_marks()
        else:
            self._from_start()

    def _from_marks(self):
        """Games that start empty. For the engine I am always X; which mark that is on the page shows itself."""
        e, eyes = self.e, self.eyes
        self.me = "X"
        seen = self._stable()
        if seen is None:
            raise GameError("the board went away while I was looking at it")
        if not eyes.blank():
            marks = self._marks_now() or self._marks_by_look()
            if marks is None or self._done(marks):           # a finished or unreadable game: start a fresh one
                if not self.new_game():
                    raise GameError("the board isn't empty and I can't tell the pieces apart; start a new game first" if marks is None else
                                    "the game on this page is already finished and I found no button for a new one")
            else:
                return
        cells = "." * (e.rows * e.cols)
        self.s = (cells, "X")
        if self.me_said in ("second", "o", "them", "computer", "yellow", "white"):
            self.s = (cells, "O")

    def _done(self, marks: str) -> bool:
        """`marks` as X / O with no empty '.' or a line made."""
        return self.e.result((marks, "X")) is not None

    def _marks_now(self) -> str | None:
        """A game already under way: only when the page itself names the pieces. Sets self.s and returns the cells."""
        eyes = self.eyes
        common = set.intersection(*(set(c.get("names") or ()) for c in eyes.grid["cells"]))
        says = [dom_mark(c, common) for c in eyes.grid["cells"]]
        kinds = sorted({m for m in says if m})
        if eyes.grid["how"] != "page" or not kinds or "?" in kinds or len(kinds) > 2:
            return None
        n = {k: says.count(k) for k in kinds}
        if len(kinds) == 1:
            kinds.append("o" if kinds[0] == "x" else "?")
            n[kinds[1]] = 0
        if abs(n[kinds[0]] - n[kinds[1]]) > 1:
            return None
        mine = next((k for k in kinds if self.me_said and self.me_said[:1] == k[:1]), None)
        if mine is None:                       # the side with fewer pieces is to move, and it's my move; level: the first mark
            mine = min(kinds, key=lambda k: (n[k], {"x": 0, "red": 0, "black": 0, "p1": 0}.get(k, 1)))
        other = next(k for k in kinds if k != mine)
        cells = "".join("." if not m else "X" if m == mine else "O" for m in says)
        self.s = (cells, "X" if n[mine] <= n[other] else "O")
        eyes.words = {mine: "X", other: "O"} if other != "?" else {mine: "X"}
        eyes.trust_page = other != "?"
        eyes.base_names = [frozenset(common)] * len(says)
        seen = eyes._pictures()
        for i, x in enumerate(cells):
            eyes.looks.setdefault((x, 0), seen[i])
            eyes.looks.setdefault((x, 1), seen[i])
        self.log.append("(joined a game under way)")
        return cells

    def _marks_by_look(self) -> str | None:
        """The same from the picture: cells unlike the empty ones, in at most two kinds. Only when the numbers of each say whose is
        whose (it's my move, so mine are fewer or the board has just their first one). Sets self.s and returns the cells."""
        import numpy as np
        eyes = self.eyes
        looks = eyes._pictures()
        shade = [(i // eyes.cols + i % eyes.cols) % 2 for i in range(len(looks))]
        plain = [np.median(np.stack([x for x, s in zip(looks, shade) if s == k]), axis=0) for k in (0, 1)]
        kinds: list[list[int]] = []
        for i, x in enumerate(looks):
            if eyes._apart(x, plain[shade[i]]) <= 0.02:
                continue
            for k in kinds:
                if eyes._apart(x, looks[k[0]]) < 0.12:
                    k.append(i)
                    break
            else:
                kinds.append([i])
        kinds.sort(key=len)
        n = sum(map(len, kinds))
        if len(kinds) == 1 and n == 1:
            kinds.insert(0, [])
        if len(kinds) != 2 or len(kinds[1]) - len(kinds[0]) != 1 or 2 * n > len(looks):       # (over half full: "empty" can't be told)
            return None
        cells = "".join("X" if i in kinds[0] else "O" if i in kinds[1] else "." for i in range(len(looks)))
        eyes.base_look = [plain[k] for k in shade]
        eyes.base_names = [frozenset()] * len(looks)
        for sym, k in zip("XO", kinds):
            for j in (0, 1) if k else ():
                eyes.looks[(sym, j)] = looks[k[0]]
        self.s = (cells, "X")
        self.log.append("(joined a game under way)" if n > 1 else f"other: {self.e.say(('.' * len(cells), 'O'), kinds[1][0])}"
                        if isinstance(self.e, KRow) else "(the other side had already begun)")
        return cells

    def _from_start(self):
        """Games with a set-up everyone knows: the pieces' looks are learned from it, whatever they look like."""
        import numpy as np
        e, eyes = self.e, self.eyes
        self._stable()
        looks = eyes._pictures()
        want = e.start()
        cells = want[0]
        groups: dict = {}
        for i, x in enumerate(cells):
            groups.setdefault((x, (i // 8 + i % 8) % 2), []).append(i)

        def fits(order) -> float:
            """How alike the cells are that should be alike, and how different the others."""
            within = [eyes._apart(looks[order[g[0]]], looks[order[j]]) for g in groups.values() for j in g[1:]]
            across = [eyes._apart(looks[order[g[0]]], looks[order[h[0]]]) for (x, g), (y, h) in combinations(groups.items(), 2) if x[0] != y[0]]
            return max(within, default=0) if min(across, default=0) > 0.03 else 1.0
        same, turned = list(range(64)), list(range(63, -1, -1))
        late = time.time() + 14
        while fits(same) > 0.3 and time.time() < late:             # pieces still being drawn, or a box that came up over the board
            self.t.rest(0.7)
            eyes.find()
            if eyes.grid is None or not self.t.clear(*eyes.cell(len(eyes.grid["cells"]) // 2)):
                continue
            self._stable()
            looks = eyes._pictures()
        if fits(same) > 0.3:
            raise GameError(f"the board isn't at the start of a game of {e.name}; press the page's new-game button first, so that I can learn its pieces")
        bright = {x: float(np.mean([looks[i][8:18, 8:18].mean() for i in range(64) if cells[i] == x])) for x in set(cells) - {"."}}
        dark, light = {"Reversi": "BW", "checkers": "bw", "chess": "pP"}[e.name]
        if bright[dark] > bright[light] + 4:                 # the other colour is at the bottom
            if isinstance(e, Reversi):
                cells = cells.translate(str.maketrans("BW", "WB"))
                want = (cells, want[1])
            else:
                self.flipped = True
        if isinstance(e, Chess) and self.flipped is False and self.me_said.startswith("b"):
            self.flipped = False
        self.order = turned if self.flipped else same
        eyes.looks, eyes.base_look, eyes.base_names = {}, [], [frozenset()] * 64
        self.s = want
        seen = eyes.glance()
        eyes._learn(self._page_cells(want), seen[0], seen[1])
        if eyes._apart(eyes.looks[(".", 0)], eyes.looks[(".", 1)]) < 0.05:        # no chequers: a piece looks the same everywhere
            for (x, shade), pic in list(eyes.looks.items()):
                eyes.looks.setdefault((x, 1 - shade), pic)
        near = "w" if e.name in ("chess", "checkers") and not self.flipped else e.first
        self.me = {"b": "B" if e.name == "Reversi" else "b", "w": "W" if e.name == "Reversi" else "w", "r": "b"}.get(
            self.me_said[:1], e.first if self.me_said in ("first", "me") or e.name == "Reversi" else "b" if self.flipped else near)
        if self.me_said == "second":
            self.me = e.second

    def _page_cells(self, s) -> str:
        """The position the way it lies on the page."""
        return s[0][::-1] if self.flipped else s[0]

    def _on_page(self, i: int) -> int:
        return len(self.s[0]) - 1 - i if self.flipped else i

    # ── looking ──
    def _stable(self, tries: int = 14):
        """Look until two looks in a row agree (animations are over)."""
        import numpy as np
        last = None
        for _ in range(tries):
            self.t.alive()
            seen = self.eyes.glance()
            if seen is None:
                last = None
                self.t.rest(0.2)
                continue
            if last is not None and seen[0] == last[0] and (seen[1] is None or all(
                    self.eyes._apart(a, b) < 0.03 for a, b in zip(seen[1], last[1]) if not np.array_equal(a, b))):
                return seen
            last = seen
            self.t.rest(0.05 if self.eyes.trust_page else 0.12)
        return last

    def _which(self, seen, options: list) -> tuple[int, float]:
        """The option (a state) that fits what is seen best, and how far ahead of the next best it is."""
        costs = self.eyes.costs(*seen)
        fit = [self.eyes.misfit(costs, self._page_cells(o)) for o in options]
        order = sorted(range(len(options)), key=fit.__getitem__)
        rest = next((fit[i] for i in order[1:] if options[i][0] != options[order[0]][0]), fit[order[0]] + 9)
        return order[0], rest - fit[order[0]]

    def _await(self, options: list, patience: float, wait_past: int = 0):
        """Watch the board until it settles on an option other than the first `wait_past` + 1 ones. (index, seen) or (index, None)
        when the time is up: then the index says what the board still shows."""
        end, last, idx = time.time() + patience, -1, 0
        while time.time() < end:
            seen = self.eyes.glance()
            if seen is None:                          # the board is gone: an advert, or the page went to an end screen
                self.t.rest(0.3)
                last = -1
                continue
            idx, lead = self._which(seen, options)
            if lead >= 0.15 and idx == last and idx > wait_past:
                return idx, seen
            last = idx if lead >= 0.15 else -1
            self.t.rest(0.06 if self.eyes.trust_page else 0.12)
        return idx, None

    # ── moving ──
    def my_move(self) -> None:
        e, t = self.e, self.t
        t0 = time.time()
        first = not self.s[0].strip(".") and isinstance(e, (KRow, ConnectFour))
        if first and not self.log:                    # an empty board: does the other side begin?
            if self._they_begin(1.0):
                return self.my_move()
        m, why = e.best(self.s, self.think)
        after = e.play(self.s, m)
        text = e.say(self.s, m)
        if not e.clicks(m):                                      # a pass
            if t.button(re.compile(r"^\W*pass\W*$", re.I)):
                t.rest(0.4)
            self.s = after
            self.log.append(f"me: {text}")
            return
        replies = [] if e.result(after) else [e.play(after, r) for r in e.moves(after)]
        options = [self.s, after, *replies]
        before = self.eyes.glance()
        for go in (1, 2):
            for c in e.clicks(m):
                at = self._on_page(c)
                x, y = self.eyes.cell(at)
                if self.eyes.grid["how"] == "picture" and t.b.js(f"({COVER_JS})({x:.1f}, {y:.1f})") and self.eyes.find():       # (a bar of the page: the board is moved out from under it)
                    x, y = self.eyes.cell(at)
                if not t.clear(x, y):
                    raise GameError("something covers the board and can't be closed")
                x, y = self.eyes.cell(at)
                t.press(x, y)
                if len(e.clicks(m)) > 1:
                    t.rest(0.15)
            if isinstance(e, Chess) and m >> 14:
                self._promote(m >> 14)
            t.aside(self.eyes.grid)
            idx, seen = self._await(options, 2.6 if go == 1 else 4.0)
            if seen is not None:
                break
            if self._reacted(before):
                # something did happen on the board, but the board as a whole looks different now (faded, an end screen). Never
                # click again then: on many pages that starts a new game
                idx, seen = self._await(options, 6.0)
                if seen is None and not e.result(after):
                    raise GameError(f"after {text} the page looks different and I can't read the board any more, so I stopped clicking")
                break
            if not self.log and go == 1 and t.button(_BEGIN, below=True):       # nothing moved: this page wants its "Play" pressed first
                t.rest(2.0)
                if self.eyes.find() and t.clear(*self.eyes.cell(len(self.eyes.grid["cells"]) // 2)):
                    before = self.eyes.glance()
                    continue
            if first and self._they_begin(0.6):       # it wasn't my turn: they had the first move
                self.log.append("(the other side had the first move)")
                return self.my_move()
            if time.time() > t.end:
                break
            self.eyes.find()                          # the page may have moved: aim again
        else:
            raise GameError(f"I clicked {text} twice and the board didn't take it: this isn't my turn, or the page doesn't accept "
                            "my clicks. The game was not finished")
        self.took.append(time.time() - t0)
        self.log.append(f"me: {text}")
        log.info("game: %s because %s (%.1f s)", text, why, self.took[-1])
        if idx >= 2:                                    # the answer came at once
            self._they_played(after, options[idx], seen)
        else:
            self.s = after
            if seen is not None:
                self.eyes._learn(self._page_cells(after), *seen)

    def _reacted(self, before) -> bool:
        """Does any cell look different from before the click?"""
        now = self.eyes.glance()
        if now is None or before is None:
            return now is not before
        return now[0] != before[0] or bool(now[1] and before[1] and any(self.eyes._apart(a, b) > 0.05 for a, b in zip(now[1], before[1])))

    def _promote(self, piece: int):
        """A queen from the little box that opens, when there is one."""
        self.t.rest(0.4)
        name = {5: "queen", 4: "rook", 3: "bishop", 2: "knight"}[piece]
        hit = self.t.b.js("""(n => { for (const e of document.querySelectorAll('[class],[aria-label],[title],[data-piece],button')) {
            const s = [e.className && e.className.baseVal || e.className, e.getAttribute('aria-label'), e.title, e.dataset.piece, e.innerText].join(' ');
            const p = e.closest('[class*=promot],[id*=promot],dialog,[role=dialog]'); const r = e.getBoundingClientRect();
            if (p && r.width > 8 && r.width < 200 && new RegExp('\\\\b' + n + '\\\\b|\\\\b[wb]' + (n === 'knight' ? 'n' : n[0]) + '\\\\b', 'i').test(s))
              return {x: r.left + r.width / 2, y: r.top + r.height / 2}; } return null; })""" + f"('{name}')")
        if hit:
            self.t.press(hit["x"], hit["y"])

    def _they_begin(self, patience: float) -> bool:
        e = self.e
        empty = "." * (e.rows * e.cols)
        options = [(empty, "O"), *[e.play((empty, "O"), m) for m in e.moves((empty, "O"))]]
        idx, seen = self._await(options, patience)
        if seen is None:
            return False
        self._they_played((empty, "O"), options[idx], seen)
        return True

    def _they_played(self, before, after, seen):
        m = next(m for m in self.e.moves(before) if self.e.play(before, m)[0] == after[0])
        self.log.append(f"other: {self.e.say(before, m)}")
        self.s = after
        self.eyes._learn(self._page_cells(after), *seen)

    def their_move(self) -> None:
        e = self.e
        ms = e.moves(self.s)
        if ms == ["pass"]:
            self.log.append("other: pass")
            self.s = e.play(self.s, "pass")
            return
        options = [self.s, *[e.play(self.s, m) for m in ms]]
        end = time.time() + self.t.wait
        while True:
            idx, seen = self._await(options, min(4.0, max(0.5, end - time.time())))
            if seen is not None:
                return self._they_played(self.s, options[idx], seen)
            self.t.clear(*self.eyes.cell(len(self.s[0]) // 2))
            if self.eyes.grid is None or not self.eyes.find():
                raise GameError("the board disappeared from the page before the game was over")
            if time.time() > end:
                raise GameError(f"the other side hasn't moved for {int(self.t.wait)} seconds. Is the page set to two players?")

    def play(self) -> str:
        """To the end. The winner's symbol or 'draw'."""
        while True:
            self.t.alive()
            res = self.e.result(self.s)
            if res:
                return res
            if self.s[1] == self.me:
                self.my_move()
            else:
                self.their_move()

    def new_game(self) -> bool:
        """Start again: the page's own button, else a click on the finished board (some pages work like that)."""
        e, t, eyes = self.e, self.t, self.eyes
        t.rest(0.8)
        for way in ("button", "board"):
            if way == "button":
                if not t.button(_AGAIN):
                    continue
            else:
                t.press(*eyes.cell(len(eyes.grid["cells"]) // 2))
            for _ in range(8):
                t.aside(eyes.grid)
                t.rest(0.3)
                if eyes.find() and self._empty_again():
                    self.s = ("." * (e.rows * e.cols), "X")
                    return True
        return False

    def _empty_again(self) -> bool:
        if not isinstance(self.e, (KRow, ConnectFour)):
            seen = self._stable()
            return seen is not None and self._which(seen, [self.e.start(), self.s])[0] == 0
        keep = (self.eyes.words, self.eyes.looks, self.eyes.trust_page, self.eyes.base_look, self.eyes.base_names)
        self._stable()
        if self.eyes.blank():
            self.eyes.words, self.eyes.looks, self.eyes.trust_page = keep[:3]
            return True
        self.eyes.base_look, self.eyes.base_names, self.eyes.trust_page = keep[3], keep[4], keep[2]
        return self._one_move_in()

    def _one_move_in(self) -> bool:
        """Emptied, and the other side has already begun again."""
        if not self.eyes.words and not self.eyes.looks:
            return False
        empty = "." * (self.e.rows * self.e.cols)
        begun = [self.e.play((empty, "O"), m) for m in self.e.moves((empty, "O"))]
        seen = self.eyes.glance()
        return seen is not None and self._which(seen, [self.s, (empty, "X"), *begun])[0] > 0

    def as_seen(self) -> str:
        """The last position in the page's own marks."""
        back = {v: k for k, v in self.eyes.words.items()}
        show = {x: (back.get(x) or x)[0].upper() if back.get(x) in ("x", "o", "red", "yellow", "black", "white") else x for x in "XO"}
        text = self.e.show(self.s)
        if isinstance(self.e, (KRow, ConnectFour)) and show["X"] != show["O"] and back:
            text = text.translate(str.maketrans({"X": show["X"], "O": show["O"]}))
            return text + f"\n(I am {show['X']}, the other side {show['O']}, . = empty)"
        return text + (f"\n(I am {self.me})" if back or not isinstance(self.e, (KRow, ConnectFour)) else "\n(X = me, O = the other side, whatever they look like there)")


def _report(m: Match, res: str | None, before: str, why: str = "") -> str:
    b = m.t.b
    m.t.rest(0.9) if res else None                       # scores and "you win" come a moment later
    says = _changed_words(before, m.t.words())
    n = len(m.took)
    head = ("RESULT: I WON." if res == m.me else "RESULT: A DRAW." if res == "draw" else "RESULT: I LOST.") if res else f"NOT FINISHED: {why}."
    lines = [head, f"{m.e.name} at {b.js('location.host') or 'the page'}; one game, {n} moves of mine, {time.time() - m.t.t0:.0f} s" +
             (f" ({sum(m.took) / n:.1f} s per move with checking)." if n else "."),
             "Moves: " + "; ".join(m.log) + "."]
    if m.s is not None:
        lines.append("Final board, read from the page:\n" + m.as_seen())
    if says:
        lines.append(f"New on the page since the start: {says}")
    if m.t.notes:
        lines.append("Also: " + "; ".join(dict.fromkeys(m.t.notes)) + ".")
    return "\n".join(lines)


def _two_player(ctx, table: Table, e: TwoPlayer, me: str, think: float, rounds: int) -> str:
    m = Match(table, e, me, think)
    out, score = [], {"won": 0, "drawn": 0, "lost": 0}
    for n in range(rounds):
        before = table.words()
        table.t0 = time.time()
        try:
            if n == 0:
                m.sit_down()
            res = m.play()
        except GameError as err:
            out.append(_report(m, None, before, str(err).rstrip(".")))
            break
        score["won" if res == m.me else "drawn" if res == "draw" else "lost"] += 1
        out.append(_report(m, res, before))
        if n + 1 < rounds:
            m.log, m.took = [], []
            if not m.new_game():
                out.append("I couldn't start another game: no button for it, and the board stayed as it was.")
                break
    if rounds > 1:
        out.insert(0, f"Games finished: {sum(score.values())} (won {score['won']}, drawn {score['drawn']}, lost {score['lost']}).")
    out.append("Report this result as it is. The game is over: don't click the board again (that may start a new game).")
    return "\n\n".join(out)


def _solo_grid(table: Table, sizes: list[tuple[int, int]]) -> dict:
    for turn in range(3):
        for r, c in sizes:
            g = table.b.board(r, c, False, picture=False)
            if g is not None:
                return g
        if turn == 0 and not table.button(_BEGIN):
            table.rest(1.0)
    raise GameError("I can't read this board: the page draws it as a picture, without words or numbers I can take from it")


def _play_2048(ctx, table: Table, goal: int) -> str:
    b = table.b

    def read():
        g = b.board(4, 4, False, picture=False)
        if g is None:
            return None
        vals = [max([int(x) for x in re.findall(r"\d+", c.get("text") or "")] or [0]) for c in g["cells"]]
        return tuple(tuple(vals[r * 4:r * 4 + 4]) for r in range(4))
    _solo_grid(table, [(4, 4)])
    grid, n = read(), 0
    if grid is None or not any(map(any, grid)):
        raise GameError("I can't read the numbers on this board")
    if any(v & (v - 1) for r in grid for v in r):
        raise GameError("the numbers on this board aren't those of 2048")
    end_says = ""
    while True:
        table.alive()
        top = max(map(max, grid))
        if top >= goal:
            end_says = f"RESULT: I reached the {top} tile."
            break
        try:
            way, _ = Tiles2048.best(grid, 0.12)
        except GameError:
            end_says = f"RESULT: the game is over, no move is left. Highest tile {top}."
            break
        want, _ = Tiles2048.slide(grid, way)
        b.key(way)
        n += 1
        t0, last = time.time(), None
        while True:
            table.rest(0.03)
            now = read()
            new = now is not None and now == last and sum(a != z for x, y in zip(now, want) for a, z in zip(x, y)) == 1
            if new:
                break
            last = now
            if time.time() - t0 > 2.5:
                if now is None or now == grid:
                    raise GameError(f"the board doesn't react to the arrow keys any more (after {n} moves, highest tile {top})")
                break                                # not exactly as expected, but it moved: go on from what is there
        grid = now
    return (f"{end_says} {n} moves in {time.time() - table.t0:.0f} s. The board now:\n" + "\n".join(" ".join(f"{v:>4}" for v in r) for r in grid) +
            "\nReport this result as it is.")


def _mine_cell(c: dict, base: set) -> str:
    """A minesweeper cell from its text and classes: a digit, '#', 'F' or '*' (a mine that shows)."""
    text, names = (c.get("text") or "").strip(), set(c.get("names") or ())
    raw = c.get("raw") or ""
    if re.search(r"flag|🚩|⚑", raw + text, re.I):
        return "F"
    if re.search(r"💣|💥|\b(mine|bomb|exploded|boom|bombdeath|bombrevealed)\b", f"{' '.join(names - base)} {text}", re.I) or "✹" in text:
        return "*"
    if re.fullmatch(r"[1-8]", text):
        return text
    m = re.search(r"(?:open|opened|revealed|num|number|count|value|type|n|mines?|adjacent|near)[-_ ]?([0-8])\b", raw, re.I)
    if m and not re.search(r"\b(closed|hidden|covered|unopened|unrevealed|blank)\b", raw, re.I):
        return m.group(1)
    if re.search(r"(^|[-_\s])(open(ed)?|revealed|empty|uncovered|cleared|pressed|visited|safe|shown|discovered)([-_\s]|$)", " ".join(names - base), re.I) or c.get("disabled"):
        return "0"
    return "#"


def _play_mines(ctx, table: Table, mines: int) -> str:
    b = table.b
    g = _solo_grid(table, [(9, 9), (8, 8), (16, 16), (10, 10), (16, 30), (0, 0)])
    R, C = g["rows"], g["cols"]
    base = set.intersection(*(set(c.get("names") or ()) for c in g["cells"]))

    def read():
        now = b.board(R, C, False, picture=False)
        return None if now is None else (now, [[_mine_cell(now["cells"][r * C + c], base) for c in range(C)] for r in range(R)])
    known = {(9, 9): 10, (8, 8): 10, (16, 16): 40, (16, 30): 99, (10, 10): 10}
    if not mines:
        m = re.search(r"\b(\d{1,3}) ?(mines|bombs)\b|\b(?:mines|bombs)\W{0,3}(\d{1,3})\b", table.words(), re.I)
        mines = int(m.group(1) or m.group(3)) if m else known.get((R, C), 0)
    clicks = guesses = 0
    note = ""
    while True:
        table.alive()
        got = read()
        if got is None:
            raise GameError("the board disappeared from the page")
        grid, board = got
        if any("*" in r for r in board):
            head = f"RESULT: I LOST: a mine went off after {clicks} clicks" + (f" (one of {guesses} unavoidable guesses)." if guesses else ".")
            break
        shut = sum(x in "#F" for r in board for x in r)
        if mines and shut == mines:
            head = f"RESULT: I WON: every cell without a mine is open, {clicks} clicks, {guesses} of them guesses."
            break
        try:
            told = minesweeper(board, mines)
        except GameError:
            if note or not mines:
                raise
            note, mines = "(the number of mines isn't what I assumed; went on without it) ", 0
            continue
        if not told["safe"] and told["guess"] is None:
            head = f"RESULT: I WON: only mines are left closed, {clicks} clicks, {guesses} of them guesses."
            break
        picks = told["safe"] or [told["guess"]]
        if clicks == 0 and not told["safe"]:
            picks = [(R // 2, C // 2)]
        guesses += bool(clicks and not told["safe"])
        for r, c in picks:
            now = read()
            if now is None or now[1][r][c] != "#":
                continue                              # opened meanwhile by an earlier click
            cell = now[0]["cells"][r * C + c]
            if clicks == 0 and not table.clear(cell["x"], cell["y"]):
                raise GameError("something covers the board and can't be closed")
            table.press(cell["x"], cell["y"])
            clicks += 1
            t0 = time.time()
            while (now := read()) and now[1][r][c] == "#":
                table.rest(0.06)
                if time.time() - t0 > 2.5:
                    raise GameError(f"I clicked {spot(r, c)} and it didn't open")
    return f"{head} {note}{time.time() - table.t0:.0f} s, {R} x {C} board.\nReport this result as it is."


def _play_sudoku(ctx, table: Table) -> str:
    b = table.b
    g = _solo_grid(table, [(9, 9), (6, 6), (4, 4)])
    n = g["rows"]

    def read():
        now = b.board(n, n, False, picture=False)
        return now, [[(re.sub(r"\D", "", c.get("text") or "") or "0") if len((c.get("text") or "").strip()) < 3 else "0"
                      for c in now["cells"][r * n:(r + 1) * n]] for r in range(n)] if now else None
    _, board = read()
    given = sum(x != "0" for r in board for x in r)
    if given < 4 and n > 4:
        raise GameError("I can't read the numbers of this sudoku from the page")
    found = sudoku(board)
    if not found:
        raise GameError("this sudoku has no solution: a number was read wrongly")
    typed = 0
    for r in range(n):
        for c in range(n):
            if board[r][c] != "0":
                continue
            for _ in range(2):
                now, seen = read()
                if now is None:
                    raise GameError("the board disappeared from the page")
                cell = now["cells"][r * n + c]
                if typed == 0 and not table.clear(cell["x"], cell["y"]):
                    raise GameError("something covers the board and can't be closed")
                table.press(cell["x"], cell["y"])
                b.key(str(found[0][r][c]))
                table.rest(0.05)
                _, seen = read()
                if seen and seen[r][c] == str(found[0][r][c]):
                    typed += 1
                    break
            else:
                raise GameError(f"the page didn't take a number at {spot(r, c)} ({typed} filled in so far)")
    _, seen = read()
    done = seen == [[str(v) for v in row] for row in found[0]]
    return (f"RESULT: {'SOLVED' if done else 'filled in, but the page shows something else now'}. {typed} numbers filled in, "
            f"{time.time() - table.t0:.0f} s.\n" + "\n".join(" ".join(r) for r in seen))


@tool("play_game",
      "Play a WHOLE game by yourself in your own browser, from the first move to the end: it reads the board, computes each move exactly, "
      "clicks, checks the move landed, waits for the answer, closes adverts in the way, and reports the true result. Use it for every "
      "'play <game>' on a website instead of clicking cells one by one. One call plays the game; don't click or restart in between. "
      "game: tic-tac-toe, connect four, gomoku, reversi, checkers, chess, 2048, minesweeper, sudoku. url: the page (left out = the page "
      "that is open). me: the side to play when the user said it (X, O, first, second, white, black). rounds: only when they want several "
      "games. size: a board of another size, like '4x4' (line = how many in a row win). minutes: the most it may take (default 10). "
      "goal: the tile to reach in 2048. ANY OTHER game (mini golf, pool, cards, puzzles, 'the latest game'): the same call with its name; without "
      "url it uses the game that is open or finds a page itself (don't search first). It gets past start screens, works out the rules, plays, and learns from "
      "its shots and tries. Strong at boards and exact puzzles, good at aiming and at games that wait. Action games (runners, platform, football, fighting, "
      "shooting, racing) he plays with a plan every few seconds plus quick reflexes for one danger spot: he tries several times, but tell the user upfront that he "
      "isn't as quick as a person there and may lose. Not possible: games that want an account or a download. Only against a computer or a friend: never strangers in rated or online games (that is cheating), "
      "never for money.",
      {"game": {"type": "string"}, "url": {"type": "string"}, "me": {"type": "string"}, "rounds": {"type": "integer"},
       "size": {"type": "string"}, "line": {"type": "integer"}, "minutes": {"type": "number"}, "goal": {"type": "integer"},
       "mines": {"type": "integer"}},
      ["game"], group="games")
def play_game(ctx, game: str, url: str = "", me: str = "", rounds: int = 1, size: str = "", line: int = 0, minutes: float = 10,
              goal: int = 2048, mines: int = 0):
    from ..browser_pane import get_browser
    from .browser import _captcha_gate
    g = re.sub(r"[^a-z0-9]", "", str(game).lower())
    dims = _ints(size)[:2]
    try:
        e = engine(game, *(dims if len(dims) == 2 else dims * 2 if dims else (0, 0)), line)
    except GameError as err:
        return f"Error: {err}."
    other = e is None and g not in ("2048", "minesweeper", "mines", "sudoku")      # no engine for it: learned from the page (gameplay.py)
    if _STAKES.search(f"{game} {url}"):
        return "Refused: that is gambling, and I don't play for money."
    if other:
        from . import gameplay
    b = get_browser()
    tries = ctx.extra.setdefault("game_tries", {})
    host = lambda u: (re.search(r"//([^/]+)", str(u or "")) or [0, ""])[1].removeprefix("www.")
    here = (ctx.extra.get("task_id"), g, host(url) or host(b.js("location.href") if not b.asleep else ""))
    if tries.get(here, 0) >= 2:
        return ("NOT PLAYED: this page didn't take my moves twice already, so I don't try it a third time. Tell the user plainly that I couldn't play "
                f"{game} there, and offer another page or a board in our own chat. Don't open this page again.")
    b.show()
    if other and not url:
        now = b.js("location.href + ' ' + document.title") or ""
        if not (gameplay._SITES.search(now) and not gameplay.asked_words(game) or any(w in now.lower() for w in gameplay.asked_words(game) if len(w) > 3)):
            url = gameplay.find_page(ctx, b, str(game))
            if not url:
                return f"NOT PLAYED: I found no page with {game!r} that runs in the browser without an account. Ask the user for a link, or offer another game."
    if url:
        b.open(url)
    gate = _captcha_gate(ctx, b)
    if gate.startswith("\n\nBLOCKED"):
        return gate.strip()
    info = b.js("({u: location.href, t: document.title, b: document.body ? document.body.innerText.slice(0, 5000) : ''})") or {}
    no = unfair(info.get("u", ""), info.get("t", ""), info.get("b", ""), request_of(ctx))
    if no:
        return f"Refused: {no}."
    table = Table(ctx, b, max(0.5, min(60.0, float(minutes or 10))), wait=45)
    think = 2.0 if e is not None and not isinstance(e, Chess) else 4.0
    try:
        if other:
            return gameplay.play_any(ctx, table, str(game))
        if e is not None:
            return _two_player(ctx, table, e, me, think, max(1, min(20, int(rounds or 1))))
        if g == "2048":
            return _play_2048(ctx, table, max(16, int(goal or 2048)))
        return _play_sudoku(ctx, table) if g == "sudoku" else _play_mines(ctx, table, int(mines or 0))
    except GameError as err:
        tries[here] = tries.get(here, 0) + 1
        return f"NOT FINISHED: {err}." + (f" ({'; '.join(dict.fromkeys(table.notes))})" if table.notes else "")
    finally:
        b.unfit()
