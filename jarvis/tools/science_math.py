"""The calculator behind `calculate`: a small language close to how people write sums, with units, uncertainties, equations,
integrals, differential equations, optimisation, matrices, statistics and chemistry.

Written for weak models: every line is checked for units, anything that can be read two ways is an error that says how to write
it instead of a silent guess, and a name that was guessed at (is `m` a metre?) is said under the result. The text is read by the
parser below and nothing else: there is no eval, no attribute access and no import, and size, depth and time are limited."""
from __future__ import annotations

import cmath
import math
import re
import time
from fractions import Fraction

from . import science_symbolic as sym
from . import science_units as units
from .science_units import Q, U, UnitError, add, div, exact, fmt, func, mul, neg, parse_unit, power, quantity, show, unit, what

MAX_TEXT, MAX_DEPTH, SECONDS = 12000, 60, 25


class CalcError(ValueError):
    pass


class Sym:
    """An expression in letters, as diff(), expand()... give back."""

    def __init__(self, node):
        self.node = node


class Rec:
    """Several named results at once (a fit, a solution of a differential equation...): read with a dot, fit.slope."""

    def __init__(self, fields: dict, lines: list[str] | None = None, value=None, hidden: dict | None = None):
        self.fields, self.lines, self.value, self.hidden = fields, lines, value, hidden or {}

    def get(self, name):
        return self.fields[name] if name in self.fields else self.hidden.get(name)


# ── reading ──
_TOKEN = re.compile(r"""\s*(?:
    (?P<num>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)
  | (?P<str>"[^"\n]*"|(?<=[(,\s])'[^'\n]*')
  | (?P<name>[A-Za-z_\u00b0\u0370-\u03ff\u00c5\u212b\u2103\u2109\u2126\u20a6\u221e\u0394\u2206\u00b5][\w\u0370-\u03ff\u2103\u2109]*(?:\.[A-Za-z_]\w*)?'*)
  | (?P<op>\*\*|\+/-|\+-|\u00b1|<=|>=|==|!=|->|\.\.|[-+*/^()=,\[\]<>%@!:])
)""", re.X)
_TIDY = {"\u2212": "-", "\u2013": "-", "\u00d7": "*", "\u22c5": "*", "\u00b7": "*", "\u00f7": "/", "\u2264": "<=", "\u2265": ">=", "\u2260": "!=", "\u221a": "sqrt",
         "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u00a0": " ", "\u202f": " ", "\u2192": "->", "\u03bc": "\u00b5", "\u2126": "\u03a9", "\u2206": "\u0394"}
_COMPOUND = {"N*m", "kN*m", "N*mm", "kN*mm", "N*cm", "MN*m", "W*h", "kW*h", "A*h", "A*s", "N*s", "Pa*s", "V*s", "J*s", "kg*m", "ft*lbf", "in*lbf", "lbf*ft",
             "lbf*in", "kip*ft", "kip*in", "ohm*m", "V*A", "W*s", "g*cm", "g*mm", "mPa*s", "kW*s", "kg*K", "mol*K", "m*K"}


def clean(text: str) -> str:
    for a, b in _TIDY.items():
        text = text.replace(a, b)
    text = re.sub(r"(?m)^[ \t]*(import|from)[ \t]+\w+.*$", "", text)                      # habits from Python
    text = re.sub(r"\b(?:math|cmath|np|numpy|sp|scipy\.stats|stats)\.(?=[A-Za-z])", "", text)
    text = re.sub(r"(?m)^([ \t]*)print\((.*)\)[ \t]*$", r"\1\2", text)
    text = re.sub(r"(?<=[\w)])[ \t]+per[ \t]+(?=[A-Za-z])", "/", text)
    text = re.sub(r"[\u2070\u00b9\u00b2\u00b3\u2074-\u2079\u207b]+", lambda m: "^" + m.group(0).translate(units.SUPER), text)
    return re.sub(r"sqrt\s*(\d+(?:\.\d+)?|[A-Za-z]\w*)(?![\w(])", r"sqrt(\1)", text)


class Tok:
    __slots__ = ("k", "v", "a", "b", "gap")

    def __init__(self, k, v, a, b, gap):
        self.k, self.v, self.a, self.b, self.gap = k, v, a, b, gap


def tokens(line: str) -> list[Tok]:
    out, i, depth = [], 0, 0
    while i < len(line):
        if line[i:].strip() == "":
            break
        big = re.match(r"\s*(\d{1,3}(?:,\d{3})+)(\.\d+)?(?![\d,])", line[i:]) if depth == 0 else None
        if big:                               # 1,250,000 (inside brackets a comma separates)
            start = i + len(big.group(0)) - len(big.group(0).lstrip())
            out.append(Tok("num", big.group(0).strip().replace(",", ""), start, i + big.end(), start > i))
            i += big.end()
            continue
        m = _TOKEN.match(line, i)
        if not m:
            raise CalcError(f"I can't read '{line[i:].strip()[:12]}'")
        kind = m.lastgroup
        v = m.group(kind)
        a = m.start(kind)
        out.append(Tok(kind, v[1:-1] if kind == "str" else "^" if v == "**" else "\u00b1" if v in ("+/-", "+-") else v, a, m.end(), a > i))
        depth += v in "([" and kind == "op"
        depth -= v in ")]" and kind == "op"
        i = m.end()
    return out


class Parser:
    def __init__(self, line: str, known: set[str], funcs: set[str]):
        self.toks, self.i, self.known, self.funcs, self.line = tokens(line), 0, known, funcs, line
        self.depth, self.notes = 0, []
        for n, t in enumerate(self.toks):                # names a solver works on (solve(..., t), t = 0 to 5, x'') aren't units here
            before, after = self.toks[n - 1].v if n else "", self.toks[n + 1].v if n + 1 < len(self.toks) else ""
            if t.k == "name" and ("'" in t.v or before in ("(", ",", "[") and after in (",", ")", "]", "=")):
                self.known = self.known | {t.v.rstrip("'")}

    def peek(self, n=0) -> Tok | None:
        return self.toks[self.i + n] if self.i + n < len(self.toks) else None

    def at(self, *ops) -> bool:
        t = self.peek()
        return t is not None and t.k == "op" and t.v in ops

    def word(self, *w) -> bool:
        t = self.peek()
        return t is not None and t.k == "name" and t.v in w

    def take(self, op):
        if not self.at(op):
            t = self.peek()
            raise CalcError(f"expected '{op}' " + (f"before '{t.v}'" if t else "at the end") + ": check the brackets and commas")
        self.i += 1

    # whole line
    def statement(self):
        """("def", name, params, tree) | ("set", [names], tree) | ("show", tree)"""
        eq = self._top("=")
        if eq is None:
            node = self.converted()
        else:
            left, node = self.toks[:eq], None
            names = [t.v for t in left if t.k == "name"]
            if len(left) == 1 and left[0].k == "name":
                self.i = eq + 1
                return self._end(("set", names, self.converted()))
            if len(left) >= 3 and all(t.k == "name" if n % 2 == 0 else t.v == "," for n, t in enumerate(left)) and len(left) % 2:
                self.i = eq + 1
                return self._end(("set", names, self.converted()))
            if len(left) >= 4 and left[0].k == "name" and left[1].v == "(" and left[-1].v == ")" and names and \
                    all(t.k == "name" if n % 2 == 0 else t.v == "," for n, t in enumerate(left[2:-1])):
                self.i = eq + 1
                self.known = self.known | set(names[1:])
                return self._end(("def", names[0], names[1:], self.converted()))
            raise CalcError("only a single name can stand left of '='. To solve an equation write solve(left = right, x)")
        return self._end(("show", node))

    def _end(self, out):
        t = self.peek()
        if t is not None:
            raise CalcError(f"I don't understand '{self.line[t.a:t.a + 20].strip()}'" + (
                " here: write * between things that are multiplied" if t.k in ("name", "num") or t.v == "(" else " here"))
        return out

    def _top(self, op):
        depth = 0
        for n, t in enumerate(self.toks):
            if t.k == "op":
                depth += t.v in ("(", "[")
                depth -= t.v in (")", "]")
                if t.v == op and depth == 0:
                    return n
        return None

    def converted(self):
        node = self.compare()
        return self._convert(node)

    def _convert(self, node):
        if self.word("to", "in", "as") or self.at("->"):
            u, j = self._unit_at(self.i + 1, conversion=True)
            if u is None:
                rest = self.line[self.toks[self.i].b:].strip()
                raise CalcError(f"after 'to' comes a unit, and '{rest[:20]}' isn't one I know{units._near(rest.split(' ')[0])}")
            self.i = j
            return ("conv", node, u)
        return node

    def compare(self):
        node = self.sum()
        while self.at("==", "!=", "<", ">", "<=", ">="):
            op = self.toks[self.i].v
            self.i += 1
            node = ("cmp", op, node, self.sum())
        return node

    def sum(self):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise CalcError("too many brackets inside each other")
        node = self.product()
        while self.at("+", "-"):
            op = self.toks[self.i].v
            self.i += 1
            node = ("bin", op, node, self.product())
        self.depth -= 1
        return node

    def product(self):
        node = self.unary()
        while True:
            if self.at("*", "/", "@"):
                op = self.toks[self.i].v
                self.i += 1
                node = ("bin", op, node, self.unary())
            elif self.at("%") and self.peek(1) is not None and (self.peek(1).k in ("num", "name") or self.peek(1).v == "("):
                self.i += 1
                node = ("call", "mod", [node, self.unary()])
            elif self.word("of"):                 # 20% of 50
                self.i += 1
                node = ("bin", "*", node, self.unary())
            else:
                return node

    def unary(self):
        if self.at("-"):
            self.i += 1
            self.depth += 1
            if self.depth > MAX_DEPTH:
                raise CalcError("too many signs inside each other")
            node = ("neg", self.unary())
            self.depth -= 1
            if node[1][0] == "lit" and node[1][2].temp:          # -5 degC is a place on the scale, not minus 278 K
                return ("lit", -node[1][1], *node[1][2:])
            return node
        if self.at("+"):
            self.i += 1
            return self.unary()
        return self.pow()

    def pow(self):
        node = self.postfix()
        if self.at("^"):
            self.i += 1
            node = ("bin", "^", node, self.unary())
        return node

    def postfix(self):
        node = self.atom()
        while True:
            if self.at("!"):
                self.i += 1
                node = ("call", "factorial", [node])
            elif self.at("[") and node[0] in ("name", "index", "call"):
                self.i += 1
                node = ("index", node, self.sum())
                self.take("]")
            else:
                return node

    def _alone(self, before: int) -> bool:
        """Is what was just read the whole right-hand side, list item or argument?"""
        j = before - 1
        while j >= 0 and self.toks[j].k == "op" and self.toks[j].v in "+-" and (j == 0 or self.toks[j - 1].v in ("=", "(", ",", "[", "to", "..")):
            j -= 1
        p, n = self.toks[j] if j >= 0 else None, self.peek()
        opens = p is None or p.v in ("=", ",", "[", "to", "..", "\u00b1") or p.v == "(" and j > 0 and self.toks[j - 1].k == "name"
        return opens and (n is None or n.v in (",", "]", ")", "\u00b1", "to", "in", "->", "..", "as"))

    def atom(self):
        t = self.peek()
        if t is None:
            raise CalcError("something is missing at the end")
        if t.k == "num":
            return self.number()
        if t.k == "str":
            self.i += 1
            return ("str", t.v)
        if t.v == "(":
            self.i += 1
            node = self.converted()
            if self.at(","):
                raise CalcError("a list is written in square brackets: [1, 2, 3]")
            if self.at("\u00b1"):
                self.i += 1
                node = ("pm", node, self.sum())
            self.take(")")
            n = self.peek()                       # (5.0 ± 0.1) m
            if n is not None and n.k == "name" and n.v not in self.known and n.v not in ("to", "in", "as", "of") and not self._called(self.i):
                u, j = self._unit_at(self.i)
                if u is not None:
                    self.i = j
                    return ("bin", "*", node, ("lit", Fraction(1), u, None, 0))
            return node
        if t.v == "[":
            self.i += 1
            items = []
            while not self.at("]"):
                if self.peek() is None:
                    raise CalcError("a [ isn't closed")
                items.append(self.arg())
                if not self.at("]"):
                    self.take(",")
            self.i += 1
            u, j = (None, 0)
            n = self.peek()                       # [1.2, 1.3] mm
            if n is not None and (n.k == "name" and n.v not in ("to", "in", "as", "of") and n.v not in self.known or n.v == "%"):
                u, j = self._unit_at(self.i)
            if u is not None:
                self.i = j
                items = [("lit", i[1], u, None, 0) if i[0] == "num" else ("neg", ("lit", i[1][1], u, None, 0)) if i[0] == "neg" and i[1][0] == "num"
                         else ("bin", "*", i, ("lit", Fraction(1), u, None, 0)) for i in items]
            return ("list", items)
        if t.k == "name":
            self.i += 1
            if self.at("("):
                self.i += 1
                args = []
                while not self.at(")"):
                    if self.peek() is None:
                        raise CalcError(f"the bracket after {t.v} isn't closed")
                    args.append(self.arg())
                    if not self.at(")"):
                        self.take(",")
                self.i += 1
                return ("call", t.v, args)
            return ("name", t.v)
        raise CalcError(f"I don't understand '{self.line[t.a:t.a + 15].strip()}'")

    def _called(self, j) -> bool:
        return j + 1 < len(self.toks) and self.toks[j + 1].v == "("

    def arg(self):
        node = self.compare()
        if self.at("="):
            self.i += 1
            node = ("eq", node, self._range(self.compare()))
        else:
            node = self._range(node)
        return node

    def _range(self, node):
        if self.at(".."):
            self.i += 1
            return ("range", node, self.sum())
        if self.word("to"):
            u, j = self._unit_at(self.i + 1, conversion=True)
            if u is not None and self.toks[self.i + 1].k == "name" and self.toks[self.i + 1].v not in self.known:
                self.i = j
                return ("conv", node, u)
            self.i += 1
            return ("range", node, self.sum())
        return self._convert(node) if self.word("in", "as") or self.at("->") else node

    # numbers with a unit and an uncertainty
    def number(self):
        start = self.i
        t = self.toks[self.i]
        self.i += 1
        value = Fraction(t.v) if len(t.v) < 400 and abs(int(re.split(r"[eE]", t.v)[1]) if re.search(r"[eE]", t.v) else 0) < 400 else None
        if value is None:
            raise CalcError("that number is too large to write out; use powers and logarithms")
        n = self.peek()
        if n is not None and n.k == "name" and n.v in ("i", "j") and not n.gap and n.v not in self.known:
            self.i += 1
            return ("num", complex(0, float(value)))
        sigma, unit1, pct = None, None, False
        unit1, j = self._unit_at(self.i)
        if unit1 is None:                          # 120 1/s and 120/s
            slash = self.i + (n is not None and n.k == "num" and n.v == "1" and n.gap)
            if slash + 1 < len(self.toks) and self.toks[slash].v == "/" and not self.toks[slash + 1].gap and \
                    self.toks[slash + 1].k == "name" and self.toks[slash + 1].v not in self.known:
                unit1, j = self._unit_at(slash, below=True)
        if unit1 is None and self.at("*") and self.peek(1) is not None and self.peek(1).k == "name" and self.peek(1).v not in self.known:
            unit1, j = self._unit_at(self.i + 1)            # 5*m/s, as programmers write it
            if unit1 is not None:
                self.notes.append(f"'{t.v}*{unit1.text}' was read as {t.v} {unit1.text} (a unit)")
        if unit1 is not None:
            self._check_meaning(start, j)
            self.i = j
        if self.at("\u00b1"):
            self.i += 1
            s = self.peek()
            if s is None or s.k != "num":
                raise CalcError("after \u00b1 comes the uncertainty as a number")
            self.i += 1
            sigma = Fraction(s.v)
            unit2, j = self._unit_at(self.i)
            if unit2 is not None:
                self.i = j
                if unit2.text in ("%", "percent"):
                    pct = True
                    if unit1 is None:
                        unit1, j = self._unit_at(self.i)
                        self.i = j if unit1 is not None else self.i
                elif unit1 is None:
                    unit1 = unit2
                elif unit1.d == unit2.d:
                    sigma = sigma * unit2.f / unit1.f
                else:
                    raise CalcError(f"the uncertainty is in {unit2.text}, which doesn't fit {unit1.text}")
            if pct:
                sigma = abs(value) * sigma / 100
        if unit1 is None and sigma is None:
            n = self.peek()
            if n is not None and not self.at("^") and (n.k == "name" and n.v not in ("to", "in", "as", "of", "mod") or n.v == "("):
                b = self.toks[start - 1] if start else None        # 2x, 3(x+1)
                if n.k == "name" and n.v not in self.known and not self._called(self.i) and n.v not in CONSTANT_NAMES and len(n.v) > 2:
                    raise CalcError(f"'{n.v}' isn't a unit I know{units._near(n.v)}, nor a name you defined")
                if b is not None and b.v == "/":
                    raise CalcError(f"'/{t.v}{n.v}' can be read two ways: write /({t.v}*{n.v}) or put * between them")
                node = ("bin", "*", ("num", value), self.pow())
                return node
            return ("num", value)
        node = ("lit", value, unit1 or U(Fraction(1), (), ""), sigma, next(units._ids) if sigma else 0)     # one typed number = one measurement
        b = self.toks[start - 1] if start else None
        if b is not None and b.v == "/" and not b.gap and not t.gap and start > 1 and self.toks[start - 2].k == "num" and unit1 is not None:
            raise CalcError(f"'{self.toks[start - 2].v}/{t.v} {unit1.text}' can be read two ways: write ({self.toks[start - 2].v}/{t.v}) * 1 {unit1.text}, or 1/({t.v} {unit1.text})")
        n = self.peek()                               # 5 ft 3 in, 2 h 30 min
        if n is not None and n.k == "num" and unit1 is not None and unit1.text in ("ft", "h", "min", "lb", "deg"):
            more = self.number()
            if more[0] == "lit" and more[2].d == unit1.d and more[2].f < unit1.f:
                return ("bin", "+", node, more)
            raise CalcError("two numbers stand next to each other: something is missing between them")
        return node

    def _check_meaning(self, start: int, j: int):
        """`2 g` when g is also the user's variable: grams or 2*g?"""
        toks = self.toks[self.i:j]
        if len(toks) == 1 and toks[0].v in self.known:
            save, self.i = self.i, j
            alone = self._alone(start)
            self.i = save
            if not alone:
                n = toks[0].v
                raise CalcError(f"'{self.toks[start].v} {n}' can be read two ways, because {n} is a unit and also your own variable: write "
                                f"{self.toks[start].v}*{n} for the variable, or give the variable another name")

    def _unit_at(self, i: int, conversion: bool = False, below: bool = False) -> tuple[U | None, int]:
        """The unit written at token i: (unit, the token after it), or (None, i)."""
        T, j, text = self.toks, i, ""
        used: list[str] = []

        def is_unit(n: int) -> bool:
            if n >= len(T) or T[n].k != "name" or "'" in T[n].v:
                return False
            w = T[n].v
            if "." in w:                         # kN.m
                return w.split(".")[0] not in self.known and all(unit(x) for x in w.split("."))
            return bool(unit(w) or units._joined(w) and w not in self.known or
                        re.fullmatch(r"([A-Za-z\u00b5]+)([2-4])", w) and w not in self.known and unit(w[:-1]))

        def powers(n: int) -> tuple[str, int]:
            if n + 1 < len(T) and T[n].v == "^":
                k, s = n + 1, ""
                bracket = T[k].v == "("
                k += bracket
                if k < len(T) and T[k].v == "-":
                    s, k = "-", k + 1
                if k < len(T) and T[k].k == "num" and re.fullmatch(r"\d+(\.\d+)?", T[k].v):
                    s += T[k].v
                    k += 1
                    if bracket and k + 1 < len(T) and T[k].v == "/" and T[k + 1].k == "num":
                        s, k = f"{s}/{T[k + 1].v}", k + 2
                    if bracket:
                        if k >= len(T) or T[k].v != ")":
                            return "", n
                        k += 1
                    return "^" + s, k
            return "", n
        if j < len(T) and T[j].v == "%" and T[j].k == "op":
            nxt = T[j + 1] if j + 1 < len(T) else None
            if nxt is not None and (nxt.k == "num" or nxt.k == "name" and nxt.v not in ("of", "to", "in", "as") or nxt.v == "("):
                return None, i
            return U(Fraction(1, 100), (), "percent"), j + 1
        if below:
            text = "1"
        elif conversion and j < len(T) and T[j].k == "num" and T[j].v == "1" and j + 1 < len(T) and T[j + 1].v == "/":      # to 1/s
            text, j = "1", j + 1
        elif not is_unit(j) or self._called(j):
            return None, i
        else:
            p, k = powers(j + 1)
            used.append(T[j].v)
            text, j = T[j].v + p, k
        start = j
        while j < len(T):
            t = T[j]
            if t.v in ("*", "/") and t.k == "op" and j + 1 < len(T):
                nxt = T[j + 1]
                tight = not t.gap and not nxt.gap
                if t.v == "/" and nxt.v == "(":
                    k, depth = j + 1, 0
                    while k < len(T):
                        depth += T[k].v == "("
                        depth -= T[k].v == ")"
                        if depth == 0:
                            break
                        k += 1
                    inside = T[j + 2:k]
                    ok = inside and k < len(T) and all(x.k == "num" and re.fullmatch(r"\d", x.v) and inside[n - 1].v in ("^", "-") or x.v in ("*", "^", "-", "/") or
                                                        x.k == "name" and is_unit(j + 2 + n) for n, x in enumerate(inside))
                    if not ok or not tight and any(x.v in self.known for x in inside if x.k == "name"):
                        break
                    used += [x.v for x in inside if x.k == "name"]
                    text += self.line[t.a:T[k].b].strip()
                    j = k + 1
                    continue
                if not is_unit(j + 1) or self._called(j + 1) or t.v == "*" and not tight:
                    break
                if nxt.v in self.known:
                    pair = (used[-1] if used else "") + "*" + nxt.v
                    if not tight or t.v == "*" and pair not in _COMPOUND:
                        break
                p, k = powers(j + 2)
                used.append(nxt.v)
                text, j = text + t.v + nxt.v + p, k
            elif t.k == "name" and is_unit(j) and t.v not in self.known and not (t.v in ("in", "as") and self._converts(j)) and not self._called(j):
                p, k = powers(j + 1)
                used.append(t.v)
                text, j = text + " " + t.v + p, k
            else:
                break
        if below and j == start:
            return None, i
        try:
            u = parse_unit(text)
        except UnitError as e:
            raise CalcError(str(e)) from e
        mine = [w for w in used[1:] if w in self.known]
        if mine and not conversion:
            self.notes.append(f"'{mine[0]}' in '{text}' was read as the unit, not as your variable {mine[0]}")
        for w in used:
            if units._SLIPS.get(w, w) != w and unit(w) and unit(w)[2] == units._SLIPS[w]:
                self.notes.append(f"'{w}' was read as {units._SLIPS[w]}")
        return u, j

    def _converts(self, j: int) -> bool:
        """5 ft in m: is this 'in' a conversion (a unit follows and then nothing)?"""
        return j + 1 < len(self.toks) and self.toks[j + 1].k == "name"


# ── constants that may be used by name when the user didn't define them ──
CONSTANT_NAMES = {
    "pi": (math.pi, ""), "\u03c0": (math.pi, ""), "e": (math.e, ""), "inf": (math.inf, ""), "\u221e": (math.inf, ""),
    "g0": (Fraction("9.80665"), "m/s^2"), "c0": (299792458, "m/s"), "N_A": (Fraction("6.02214076e23"), "1/mol"),
    "k_B": (Fraction("1.380649e-23"), "J/K"), "h_planck": (Fraction("6.62607015e-34"), "J*s"), "q_e": (Fraction("1.602176634e-19"), "C"),
}
_LIBRARY = {        # name: CODATA name in scipy.constants
    "R_gas": "molar gas constant", "hbar": "reduced Planck constant", "G_newton": "Newtonian constant of gravitation", "sigma_sb": "Stefan-Boltzmann constant",
    "m_e": "electron mass", "m_p": "proton mass", "m_n": "neutron mass", "m_u": "atomic mass constant", "eps0": "vacuum electric permittivity",
    "mu0": "vacuum mag. permeability", "F_faraday": "Faraday constant", "a_0": "Bohr radius", "R_inf": "Rydberg constant", "alpha_fs": "fine-structure constant",
    "b_wien": "Wien wavelength displacement law constant", "mu_B": "Bohr magneton"}
# a bare letter the user never defined: used, and said
_GUESSES = {"R": "R_gas", "kB": "k_B", "Na": "N_A", "NA": "N_A", "epsilon0": "eps0", "epsilon_0": "eps0", "\u03b50": "eps0", "eps_0": "eps0", "mu_0": "mu0",
            "\u03bc0": "mu0", "\u00b50": "mu0", "sigma_SB": "sigma_sb", "G_N": "G_newton", "c_light": "c0", "g_0": "g0", "g_n": "g0", "\u0127": "hbar",
            "N_a": "N_A", "k_b": "k_B", "h_bar": "hbar", "e_charge": "q_e"}
_ASK = {"g": "write g = 9.81 m/s^2 first (or use g0, standard gravity); grams are written with a number, like 5 g",
        "h": "write h = ... first (Planck's constant is h_planck); hours are written with a number, like 2 h",
        "c": "write c = ... first (the speed of light is c0)", "G": "write G = ... first (the gravitational constant is G_newton)",
        "k": "write k = ... first (Boltzmann's constant is k_B)", "F": "write F = ... first (Faraday's constant is F_faraday)"}


def constant(name: str) -> Q | None:
    if name in CONSTANT_NAMES:
        v, u = CONSTANT_NAMES[name]
        if not u:
            return Q(v)
        u = parse_unit(u)
        return Q(v * u.f, u.d, u)
    if name in _LIBRARY:
        from .science_tables import codata
        return codata(_LIBRARY[name])
    return None


def broadcast(f, a, b):
    if isinstance(a, Sym) or isinstance(b, Sym) or isinstance(a, (Rec, str)) or isinstance(b, (Rec, str)):
        raise CalcError("that needs numbers" + (": pick one of the results with a dot, like fit.slope" if isinstance(a, Rec) or isinstance(b, Rec) else ""))
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            raise CalcError(f"lists of different length ({len(a)} and {len(b)})")
        return [broadcast(f, x, y) for x, y in zip(a, b, strict=True)]
    if isinstance(a, list):
        return [broadcast(f, x, b) for x in a]
    if isinstance(b, list):
        return [broadcast(f, a, y) for y in b]
    return f(a, b)


def matrix(x) -> bool:
    return isinstance(x, list) and bool(x) and isinstance(x[0], list)


# plain functions of one number: name -> (function, derivative, version for complex numbers)
PLAIN = {
    "sin": (math.sin, math.cos, cmath.sin), "cos": (math.cos, lambda x: -math.sin(x), cmath.cos), "tan": (math.tan, lambda x: 1 / math.cos(x) ** 2, cmath.tan),
    "asin": (math.asin, lambda x: 1 / math.sqrt(1 - x * x) if abs(x) < 1 else math.inf, cmath.asin),
    "acos": (math.acos, lambda x: -1 / math.sqrt(1 - x * x) if abs(x) < 1 else math.inf, cmath.acos),
    "atan": (math.atan, lambda x: 1 / (1 + x * x), cmath.atan), "sinh": (math.sinh, math.cosh, cmath.sinh), "cosh": (math.cosh, math.sinh, cmath.cosh),
    "tanh": (math.tanh, lambda x: 1 / math.cosh(x) ** 2, cmath.tanh), "exp": (math.exp, math.exp, cmath.exp),
    "ln": (math.log, lambda x: 1 / x, cmath.log), "log10": (math.log10, lambda x: 1 / (x * math.log(10)), cmath.log10),
    "log2": (math.log2, lambda x: 1 / (x * math.log(2)), None), "erf": (math.erf, lambda x: 2 / math.sqrt(math.pi) * math.exp(-x * x), None),
    "erfc": (math.erfc, lambda x: -2 / math.sqrt(math.pi) * math.exp(-x * x), None), "gamma": (math.gamma, lambda x: (math.gamma(x + 1e-6) - math.gamma(x - 1e-6)) / 2e-6, None),
    "asinh": (math.asinh, lambda x: 1 / math.sqrt(x * x + 1), cmath.asinh), "acosh": (math.acosh, lambda x: 1 / math.sqrt(x * x - 1), cmath.acosh),
    "atanh": (math.atanh, lambda x: 1 / (1 - x * x), cmath.atanh)}
ALSO = {"arcsin": "asin", "arccos": "acos", "arctan": "atan", "asine": "asin", "loge": "ln", "lg": "log10", "log_10": "log10", "root": "sqrt", "average": "mean", "avg": "mean",
        "stdev": "sd", "std": "sd", "stddev": "sd", "variance": "var", "nsolve": "solve", "roots": "solve", "fsolve": "solve", "dsolve": "ode", "odeint": "ode",
        "integral": "integrate", "derivative": "diff", "differentiate": "diff", "minimise": "minimize", "maximise": "maximize", "min_of": "minimize",
        "C": "ncr", "nCr": "ncr", "comb": "ncr", "choose": "ncr", "nPr": "npr", "perm": "npr", "is_prime": "isprime", "factorint": "factors", "prime_factors": "factors",
        "fact": "factorial", "series": "taylor", "length": "len", "count": "len", "molarmass": "molar_mass", "molecular_weight": "molar_mass", "MW": "molar_mass", "normcdf": "norm_cdf",
        "norminv": "norm_inv", "t_test": "ttest", "linregress": "linfit", "determinant": "det", "inverse": "inv", "eigenvalues": "eig", "eigvals": "eig",
        "matmul": "matmul", "summation": "sum", "prod": "product", "ceiling": "ceil", "fabs": "abs", "norm_ppf": "norm_inv", "t_ppf": "t_inv", "angle": "arg",
        "atan_2": "atan2", "corrcoef": "corr", "correlation": "corr", "equals": "same", "Sum": "sum", "Max": "max", "Min": "min", "cbrt": "cbrt"}
SPECIAL: dict = {}          # work on the tree itself: solve, integrate, ode...      f(calc, args) -> value
FUNCS: dict = {}            # work on values                                          f(calc, values, named) -> value


def special(*names):
    def deco(fn):
        for n in names:
            SPECIAL[n] = fn
        return fn
    return deco


def function(*names):
    def deco(fn):
        for n in names:
            FUNCS[n] = fn
        return fn
    return deco


class Calc:
    """Works through the lines of one calculation."""

    def __init__(self, seconds: float = SECONDS):
        self.vars: dict[str, object] = {}
        self.funcs: dict[str, tuple] = {}
        self.notes: list[str] = []
        self.end = time.monotonic() + seconds
        self.deep = 0

    def note(self, text: str):
        if text not in self.notes and len(self.notes) < 12:
            self.notes.append(text)

    def tick(self):
        if time.monotonic() > self.end:
            raise CalcError("this takes too long here. Make it smaller, or write it as a program and run it (code_run / run_powershell with python)")

    # one line
    def parse(self, line: str):
        p = Parser(line, set(self.vars) | set(self.funcs), set(FUNCS) | set(SPECIAL))
        try:
            return p.statement()
        finally:
            for n in p.notes:
                self.note(n)

    def run_line(self, line: str):
        """Returns (label, value) or None for a definition."""
        st = self.parse(line)
        if st[0] == "def":
            if st[1] in SPECIAL or st[1] in ("sin", "cos", "exp", "ln", "sqrt"):
                raise CalcError(f"{st[1]} is already a function of mine: give yours another name")
            self.funcs[st[1]] = (st[2], st[3])
            return None
        value = self.ev(st[2] if st[0] == "set" else st[1])
        if st[0] == "show":
            return re.sub(r"\s+", " ", line.strip()), value
        targets = st[1]
        if len(targets) == 1:
            if isinstance(value, Q) and value.point and re.match(r"(d|delta_?|\u0394|D)[T\u03b8t]|.*(rise|drop|diff|delta)", targets[0]):
                f = units.TEMPS[value.point][0]
                n = units.in_unit(value)[0]
                value = Q(n * f, value.d, U(Fraction(1), value.d, "K"), value.src)
                self.note(f"{targets[0]} was read as a temperature difference ({show(value)})")
            self.vars[targets[0]] = value
            return targets[0], value
        items = list(value.fields.values()) if isinstance(value, Rec) else value
        if not isinstance(items, list) or len(items) != len(targets):
            raise CalcError(f"{len(targets)} names on the left, but the right side gives {len(items) if isinstance(items, list) else 1} value(s)")
        for t, v in zip(targets, items, strict=True):
            self.vars[t] = v
        return ", ".join(targets), items

    # trees
    def ev(self, node):
        kind = node[0]
        if kind == "num":
            return Q(node[1])
        if kind == "lit":
            return self.literal(node)
        if kind == "name":
            return self.name(node[1])
        if kind == "bin":
            return self.binary(node[1], self.ev(node[2]), self.ev(node[3]))
        if kind == "neg":
            v = self.value(self.ev(node[1]))
            return self._each(neg, v)
        if kind == "list":
            return [self.ev(x) for x in node[1]]
        if kind == "conv":
            return self.convert(self.ev(node[1]), node[2])
        if kind == "cmp":
            a, b = self.scalar(self.ev(node[2])), self.scalar(self.ev(node[3]))
            if a.d != b.d and a.v != 0 and b.v != 0:
                raise CalcError(f"can't compare {what(a.d)} with {what(b.d)}")
            x, y = (a.v, b.v)
            op = node[1]
            if op in ("==", "!="):
                return Q(units.same(a, b) == (op == "=="))
            return Q({"<": x < y, ">": x > y, "<=": x <= y or units.same(a, b), ">=": x >= y or units.same(a, b)}[op])
        if kind == "pm":
            v, s = self.scalar(self.ev(node[1])), self.scalar(self.ev(node[2]))
            if s.d != v.d:
                raise CalcError("the uncertainty needs the same unit as the value")
            return units.measured(v.v, abs(float(s.v)), v.d, v.u)
        if kind == "call":
            return self.call(node[1], node[2])
        if kind == "index":
            v, i = self.ev(node[1]), self.scalar(self.ev(node[2]))
            if not isinstance(v, list) or not isinstance(i.v, int):
                raise CalcError("only a list can be read with [number]")
            if not -len(v) <= i.v < len(v):
                raise CalcError(f"the list has {len(v)} items, counted from 0: there is no [{i.v}]")
            return v[i.v]
        if kind == "str":
            return node[1]
        if kind == "eq":
            raise CalcError("an '=' inside an expression: for an equation use solve(left = right, x), to compare use ==")
        raise CalcError("a range like '0 to 5' only makes sense inside solve, integrate, minimize, ode or table")

    def literal(self, node) -> Q:
        value, u, sigma = node[1], node[2], node[3]
        if u.temp:
            f, off = units.TEMPS[u.temp]
            q = Q(value * f + off, u.d, u, None, u.temp)
        else:
            q = Q(value * u.f, u.d, u if u.text else None)
        if sigma:
            q.src = {node[4]: float(sigma * u.f)}
        return q

    def name(self, n: str):
        if n in self.vars:
            return self.vars[n]
        if "." in n:
            head, _, tail = n.partition(".")
            rec = self.vars.get(head)
            if isinstance(rec, Rec):
                got = rec.get(tail)
                if got is None:
                    raise CalcError(f"{head} has no '{tail}': it has {', '.join([*rec.fields, *rec.hidden])}")
                return got
            raise CalcError(f"'{n}' isn't defined")
        if n == "pi" or n == "\u03c0" or n == "e":
            return constant(n)
        got = constant(n)
        if got is not None:
            return got
        if n in _GUESSES:
            q = constant(_GUESSES[n])
            self.note(f"{n} isn't defined, so it was taken as {_GUESSES[n]} = {show(q)}")
            return q
        if n in ("i", "j"):
            return Q(1j)
        if n in ("true", "True", "false", "False"):
            return Q(n.lower() == "true")
        if n in _ASK:
            raise CalcError(f"{n} isn't defined: {_ASK[n]}")
        u = unit(n) if "'" not in n else None
        if u is not None and len(n) == 1:
            raise CalcError(f"{n} isn't defined: give it a value on a line before this one (the unit {n} is written after a number, like 5 {n})")
        if u is not None or "'" not in n and units._joined(n):
            u = parse_unit(n)
            if u.temp:
                raise CalcError(f"write the temperature as a number with its unit, like 25 {n}")
            self.note(f"'{n}' was read as the unit {u.text}, because no variable {n} is defined")
            return Q(u.f, u.d, u)
        import difflib
        near = difflib.get_close_matches(n, [*self.vars, *self.funcs, *CONSTANT_NAMES, *_LIBRARY], 3, 0.6)
        raise CalcError(f"'{n}' isn't defined" + (f" (did you mean {', '.join(near)}?)" if near else ": give it a value on a line before this one"))

    def value(self, v):
        """An expression in letters becomes a number when all its letters have values."""
        if isinstance(v, Sym):
            return self.ev(v.node)
        if isinstance(v, Rec) and v.value is not None:
            return v.value
        return v

    def scalar(self, v, why: str = "a single number") -> Q:
        v = self.value(v)
        if isinstance(v, list) and len(v) == 1:
            v = v[0]
        if not isinstance(v, Q):
            raise CalcError(f"{why} is needed here, not {'a list' if isinstance(v, list) else 'text' if isinstance(v, str) else 'a set of results'}")
        return v

    def _each(self, f, v):
        return [self._each(f, x) for x in v] if isinstance(v, list) else f(v if isinstance(v, Q) else self.scalar(v))

    def binary(self, op: str, a, b):
        a, b = self.value(a), self.value(b)
        if op == "@":
            return FUNCS["matmul"](self, [a, b], {})
        if op == "*" and matrix(a) and isinstance(b, list):
            raise CalcError("for the matrix product write A @ B (for element by element: times(A, B))")
        if op in "*/^":
            for q in (a, b):
                if isinstance(q, Q) and q.point:
                    self.note(f"CHECK: {show(q)} was used as the absolute temperature {fmt(float(q.v))} K. If you meant a temperature difference, write it in K")
        if op == "+":
            return broadcast(add, a, b)
        if op == "-":
            return broadcast(lambda x, y: add(x, y, -1), a, b)
        if op == "*":
            return broadcast(mul, a, b)
        if op == "/":
            return broadcast(div, a, b)
        if op == "^":
            if matrix(a):
                raise CalcError("for a power of a matrix multiply it out: A @ A")
            return broadcast(power, a, b)
        raise CalcError(f"unknown operation {op}")

    def convert(self, v, u: U):
        v = self.value(v)
        if isinstance(v, list):
            return [self.convert(x, u) for x in v]
        if isinstance(v, Rec):
            raise CalcError("pick one of the results first, like fit.slope")
        q = quantity(v)
        if u.d != q.d:
            hint = " (degrees Celsius are written degC)" if u.text == "C" or q.u and q.u.text == "C" else ""
            raise CalcError(f"{what(q.d)} can't be turned into {u.text} ({what(u.d)}){hint}")
        spins, cycles = {"rpm", "rad", "deg", "rev"}, {"Hz", "Bq"}
        had = set(q.u.plain) if q.u else set()
        wants = set(u.plain)
        f = 1
        if q.d == units._d(s=-1):
            root = {re.sub(r"^(k|M|G|m)(?=Hz)", "", x) for x in had}
            goal = {re.sub(r"^(k|M|G|m)(?=Hz)", "", x) for x in wants}
            if root & cycles and goal & spins:
                f = 2 * math.pi
                self.note("1 Hz was taken as one turn a second (2*pi rad/s)")
            elif root & spins and goal & cycles:
                f = 1 / (2 * math.pi)
                self.note("one turn a second (2*pi rad/s) was taken as 1 Hz")
            elif goal & cycles and not root & cycles:
                self.note("taken as cycles per second; if this is an angular frequency (rad/s), divide by 2*pi first")
        if u.temp and not q.point:
            self.note(f"read as an absolute temperature ({fmt(float(q.v))} K), not a difference")
        out = Q(q.v if f == 1 else float(q.v) * f, q.d, u, None if not q.src else {k: s * f for k, s in q.src.items()}, u.temp or "")
        return out

    def call(self, name: str, args: list):
        self.deep += 1
        if self.deep > 40:
            self.deep = 0
            raise CalcError(f"{name} calls itself too deeply")
        self.tick()
        try:
            return self._call(name, args)
        finally:
            self.deep = max(0, self.deep - 1)

    def _call(self, name: str, args: list):
        if name in self.funcs:
            params, body = self.funcs[name]
            if len(args) != len(params):
                raise CalcError(f"{name} takes {len(params)} value(s) ({', '.join(params)}), not {len(args)}")
            if any(sym.names(a) - set(self.vars) - set(CONSTANT_NAMES) - set(_LIBRARY) for a in args):
                return Sym(self.inline(("call", name, args)))
            return self.within(dict(zip(params, [self.ev(a) for a in args], strict=True)), lambda: self._number_if(self.ev(body)))
        real = name if name in SPECIAL or name in FUNCS or name in PLAIN else ALSO.get(name) or (name.lower() if name.lower() in {**SPECIAL, **FUNCS, **PLAIN} else name)
        if real in SPECIAL:
            return SPECIAL[real](self, args)
        if name in self.vars:
            raise CalcError(f"{name} is a value, not a function: to multiply write {name}*(...)")
        if name == "log":
            if len(args) == 2:
                x, b = (self.scalar(self.ev(a)) for a in args)
                return div(func(x, *PLAIN["ln"][:2], "log"), func(b, *PLAIN["ln"][:2], "log"))
            raise CalcError("log can mean two things: write ln(x) for the natural logarithm or log10(x) for base 10")
        named, plain = {}, []
        for a in args:
            if a[0] == "eq" and a[1][0] == "name":
                named[a[1][1]] = self.ev(a[2])
            else:
                plain.append(self.value(self.ev(a)))
        if real in PLAIN:
            if len(plain) != 1:
                raise CalcError(f"{real} takes one value")
            f, df, cf = PLAIN[real]
            if real in ("sin", "cos", "tan") and isinstance(plain[0], Q) and plain[0].u is None and isinstance(plain[0].v, (int, Fraction)) and abs(plain[0].v) > 7 \
                    and args[0][0] == "num":
                self.note(f"{real}({fmt(float(plain[0].v))}) was worked out in radians; for degrees write {real}({fmt(float(plain[0].v))} deg)")

            def one(q):
                if isinstance(q.v, complex) or cf and real in ("ln",) and not q.d and not isinstance(q.v, complex) and q.v < 0:
                    if cf is None:
                        raise CalcError(f"{real} of a complex number isn't available")
                    return Q(cf(complex(q.v)))
                if exact(q.v) and not q.d and not q.src:
                    if q.v == 0 and real in ("sin", "tan", "asin", "atan", "sinh", "tanh", "erf", "asinh", "atanh"):
                        return Q(0)
                    if q.v == 0 and real in ("cos", "cosh", "exp"):
                        return Q(1)
                    if real == "log10" and 0 < q.v < 10 ** 300 and re.fullmatch("10*", str(q.v)):
                        return Q(len(str(q.v)) - 1)
                out = func(q, f, df, real)
                if real in ("asin", "acos", "atan"):
                    out.u = U(units.PI / 180, (), "deg", plain=("deg",))
                return out
            return self._each(one, plain[0])
        if real in FUNCS:
            return FUNCS[real](self, plain, named)
        import difflib
        near = difflib.get_close_matches(name, [*FUNCS, *SPECIAL, *PLAIN, *self.funcs], 3, 0.6)
        raise CalcError(f"there is no function {name}()" + (f" (did you mean {', '.join(near)}?)" if near else "") +
                        (f". To multiply write {name}*(...)" if len(name) < 3 else ""))

    def _number_if(self, v):
        if isinstance(v, Sym):
            try:
                return self.ev(v.node)
            except (CalcError, UnitError):
                return v
        return v

    def within(self, extra: dict, work):
        """Do some work with a few names set to other values, then put everything back."""
        gone = object()
        old = {k: self.vars.get(k, gone) for k in extra}
        self.vars.update(extra)
        try:
            return work()
        finally:
            for k, v in old.items():
                if v is gone:
                    self.vars.pop(k, None)
                else:
                    self.vars[k] = v

    # ── trees made ready for algebra and for speed ──
    def inline(self, node, keep: set[str] = frozenset(), depth: int = 0):
        """The user's own functions and results in letters written out in full."""
        if depth > 30:
            raise CalcError("a function calls itself too deeply")
        if not isinstance(node, tuple) or not node:
            return node
        if node[0] == "name" and isinstance(self.vars.get(node[1]), Sym) and node[1] not in keep:
            return self.inline(self.vars[node[1]].node, keep, depth + 1)
        if node[0] == "call" and node[1] in self.funcs:
            params, body = self.funcs[node[1]]
            if len(params) != len(node[2]):
                raise CalcError(f"{node[1]} takes {len(params)} value(s)")
            args = [self.inline(a, keep, depth + 1) for a in node[2]]
            return sym.replace(self.inline(body, keep | set(params), depth + 1), dict(zip(params, args, strict=True)))
        if node[0] == "call" and node[1] in ("diff", "derivative") and len(node[2]) == 2 and node[2][1][0] == "name":
            return sym.simplify(sym.derivative(self.inline(node[2][0], keep, depth + 1), node[2][1][1]))
        if node[0] == "call":
            return ("call", ALSO.get(node[1], node[1]), [self.inline(a, keep, depth + 1) for a in node[2]])
        return tuple(self.inline(p, keep, depth) if isinstance(p, tuple) else [self.inline(q, keep, depth) for q in p] if isinstance(p, list) else p for p in node)

    def quick(self, node, free: tuple[str, ...]):
        """The tree as a fast function of the free variables, all in SI units: f(x, y, ...) -> float. The units have been checked
        once before with check_units; after that only numbers matter."""
        node = self.inline(node, set(free))
        place = {n: i for i, n in enumerate(free)}

        def build(n):
            k = n[0]
            if k == "num":
                v = n[1] if isinstance(n[1], complex) else float(n[1])
                return lambda a: v
            if k == "lit":
                v = float(self.literal(n).v)
                return lambda a: v
            if k == "name" and n[1] in place:
                i = place[n[1]]
                return lambda a: a[i]
            if k == "neg":
                f = build(n[1])
                return lambda a: -f(a)
            if k == "bin" and n[1] in "+-*/^":
                f, g, op = build(n[2]), build(n[3]), n[1]
                if op == "+":
                    return lambda a: f(a) + g(a)
                if op == "-":
                    return lambda a: f(a) - g(a)
                if op == "*":
                    return lambda a: f(a) * g(a)
                if op == "/":
                    return lambda a: f(a) / g(a)

                def pw(a):
                    x, y = f(a), g(a)
                    if x < 0 and y != int(y):
                        if abs(y * 3 - round(y * 3)) < 1e-12:
                            return (-((-x) ** y)) if round(y * 3) % 2 else (-x) ** y
                        return math.nan
                    return x ** y
                return pw
            if k == "call":
                name, args = n[1], n[2]
                if name in PLAIN and len(args) == 1:
                    f, g = PLAIN[name][0], build(args[0])
                    return lambda a: f(g(a))
                if name in _FAST and not any(x[0] in ("eq", "list") for x in args):
                    fs, h = [build(x) for x in args], _FAST[name]
                    return lambda a: h(*[f(a) for f in fs])
                if name == "if" and len(args) == 3:
                    c, x, y = (build(z) for z in args)
                    return lambda a: x(a) if c(a) else y(a)
            if k == "cmp":
                import operator
                op = {"<": operator.lt, ">": operator.gt, "<=": operator.le, ">=": operator.ge, "==": operator.eq, "!=": operator.ne}[n[1]]
                f, g = build(n[2]), build(n[3])
                return lambda a: op(f(a), g(a))
            if not sym.names(n) & set(free):
                v = self.scalar(self.ev(n))
                v = v.v if isinstance(v.v, (complex, bool)) else float(v.v)
                return lambda a: v
            raise CalcError(f"{sym.text(n)} can't be used here")
        f, calls = build(node), [0]

        def run(*a):
            calls[0] += 1
            if calls[0] % 512 == 0:
                self.tick()
            try:
                return f(a)
            except (ValueError, ZeroDivisionError, OverflowError):
                return math.nan
        return run

    def spread(self, names: set[str], work):
        """work() -> (list of plain numbers): run once as things are, and once per uncertain input with that input moved, so results
        of solvers carry their uncertainty too. Returns (numbers, [contributions per number])."""
        base = work()
        ids: dict[int, None] = {}
        for n in names:
            v = self.vars.get(n)
            for q in (v if isinstance(v, list) else [v]):
                if isinstance(q, Q) and q.src:
                    ids.update(dict.fromkeys(q.src))
        out: list[dict] = [{} for _ in base]
        for i in list(ids)[:40]:
            moved = []
            for side in (1, -1):
                def shift(q, side=side, i=i):
                    if isinstance(q, list):
                        return [shift(x) for x in q]
                    return Q(float(q.v) + side * q.src[i], q.d, q.u, None, q.point) if isinstance(q, Q) and q.src and i in q.src else q
                moved.append(self.within({n: shift(self.vars[n]) for n in names if n in self.vars}, work))
            for k, (a, b) in enumerate(zip(moved[0], moved[1], strict=False)):
                if k < len(out) and math.isfinite(a - b):
                    out[k][i] = (a - b) / 2
        return base, out


def _step(x):
    return 1.0 if x >= 0 else 0.0


_FAST = {"sqrt": math.sqrt, "abs": abs, "min": min, "max": max, "cbrt": math.cbrt, "floor": math.floor, "ceil": math.ceil, "atan2": math.atan2,
         "sign": lambda x: (x > 0) - (x < 0), "step": _step, "mod": lambda a, b: a % b, "exp": math.exp, "hypot": math.hypot}


# ── finding out the unit of an unknown ──
def infer(calc: Calc, equations: list, unknowns: list[str]) -> dict[str, tuple] | None:
    """The dimensions the unknowns must have for the equations to balance; None if that can't be told."""
    rules: list[dict] = []
    ANY = object()

    def same(a, b):
        if a is ANY:
            return b
        if b is ANY:
            return a
        rules.append(units.dmul(a, b, -1))
        return a

    def d(n):
        k = n[0]
        if k == "num":
            return ANY if n[1] == 0 else ()
        if k == "lit":
            return n[2].d
        if k == "name" and n[1] in unknowns:
            return (("?" + n[1], Fraction(1)),)
        if not sym.names(n) & set(unknowns):
            v = calc.scalar(calc.ev(n))
            return ANY if v.v == 0 and not v.d else v.d
        if k == "neg":
            return d(n[1])
        if k == "bin":
            if n[1] in "+-":
                return same(d(n[2]), d(n[3]))
            if n[1] in "*/":
                a, b = d(n[2]), d(n[3])
                return ANY if a is ANY else () if b is ANY else units.dmul(a, b, 1 if n[1] == "*" else -1)
            a = d(n[2])
            if sym.names(n[3]) & set(unknowns):
                same(a, ())
                same(d(n[3]), ())
                return ()
            e = calc.scalar(calc.ev(n[3])).v
            return a if a is ANY else units.dpow(a, Fraction(e).limit_denominator(1000))
        if k == "call":
            if n[1] == "sqrt":
                return units.dpow(d(n[2][0]), Fraction(1, 2))
            if n[1] == "cbrt":
                return units.dpow(d(n[2][0]), Fraction(1, 3))
            if n[1] in ("abs", "min", "max", "hypot"):
                out = d(n[2][0])
                for a in n[2][1:]:
                    out = same(out, d(a))
                return out
            if n[1] in PLAIN:
                same(d(n[2][0]), ())
                return ()
            if n[1] == "if":
                return same(d(n[2][1]), d(n[2][2]))
            raise KeyError(n[1])
        raise KeyError(k)
    try:
        for e in equations:
            e = calc.inline(e, set(unknowns))
            same(d(e[1]), d(e[2]))
    except (KeyError, TypeError, OverflowError):
        return None
    out = {u: {} for u in unknowns}
    for base in units.BASES:                      # one small linear system per base unit
        rows = []
        for r in rules:
            r = dict(r)
            row = [r.get("?" + u, Fraction(0)) for u in unknowns] + [-r.get(base, Fraction(0))]
            if any(row):
                rows.append([Fraction(x) for x in row])
        piv = []
        for c in range(len(unknowns)):
            p = next((i for i in range(len(piv), len(rows)) if rows[i][c]), None)
            if p is None:
                continue
            k = len(piv)
            rows[k], rows[p] = rows[p], rows[k]
            rows[k] = [x / rows[k][c] for x in rows[k]]
            for i in range(len(rows)):
                if i != k and rows[i][c]:
                    f = rows[i][c]
                    rows[i] = [x - f * y for x, y in zip(rows[i], rows[k], strict=True)]
            piv.append(c)
        if any(r[-1] and not any(r[:-1]) for r in rows):
            raise CalcError("the units of the equation don't balance: no unit for the unknown makes both sides the same kind of quantity. Check each term's unit")
        for k, c in enumerate(piv):
            if rows[k][-1]:
                out[unknowns[c]][base] = rows[k][-1]
    return {u: units._dims(v) for u, v in out.items()}


def shown(value, digits: int = 6, most: int = 12) -> str:
    """Any result as text."""
    if isinstance(value, Q):
        return show(value, digits)
    if isinstance(value, Sym):
        return sym.text(value.node)
    if isinstance(value, Rec):
        if value.lines is not None:
            return "\n  ".join(value.lines)
        return ", ".join(f"{k} = {shown(v, digits)}" for k, v in value.fields.items())
    if isinstance(value, list):
        if matrix(value):
            rows = ["[" + ", ".join(shown(x, digits) for x in r[:10]) + (", ..." if len(r) > 10 else "") + "]" for r in value[:10]]
            return "[" + ",\n   ".join(rows) + (", ..." if len(value) > 10 else "") + "]"
        return "[" + ", ".join(shown(x, digits) for x in value[:most]) + (f", ... ({len(value)} in all)" if len(value) > most else "") + "]"
    return str(value)


def lines_of(text: str) -> list[str]:
    """The lines of a calculation: comments and code fences off, a line with an open bracket goes on in the next one."""
    out, hold, depth = [], "", 0
    for raw in re.sub(r"\\n", "\n", text) .split("\n") if "\n" not in text else text.split("\n"):
        ln = re.sub(r"(#|//(?=\s|$)).*", "", raw).strip().strip("`").strip()
        if ln.startswith("```") or not ln:
            continue
        ln = re.sub(r"^(let|calculate|compute|print)\s+(?=[A-Za-z(])", "", ln, flags=re.I)
        for piece in _semicolons(ln):
            hold = f"{hold} {piece}".strip()
            depth = hold.count("(") + hold.count("[") - hold.count(")") - hold.count("]")
            if depth <= 0:
                out.append(hold)
                hold = ""
    if hold:
        out.append(hold)
    return out


def _semicolons(ln: str) -> list[str]:
    out, depth, cur, quote = [], 0, "", False
    for ch in ln:
        quote ^= ch == '"'
        depth += (ch in "([") - (ch in ")]")
        if ch == ";" and depth <= 0 and not quote:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    return [p.strip() for p in [*out, cur] if p.strip()]


def work_through(text: str, to: str = "", seconds: float = SECONDS, calc: Calc | None = None) -> tuple[list[tuple[str, object]], str, Calc]:
    """Runs a whole calculation: ([(what, value)...], error text or "", the calculator with every variable)."""
    from . import science_solve  # noqa: F401  (registers solve, integrate, ode, statistics...)
    calc = calc or Calc(seconds)
    done: list[tuple[str, object]] = []
    if len(text or "") > MAX_TEXT:
        return done, f"the calculation is too long (more than {MAX_TEXT} characters)", calc
    try:
        lines = lines_of(clean(text or ""))
    except (CalcError, UnitError) as e:
        return done, str(e), calc
    if not lines:
        return done, "nothing to calculate: give lines like  F = 5 kN", calc
    for n, ln in enumerate(lines, 1):
        try:
            got = calc.run_line(ln)
            if got is not None:
                done.append(got)
        except (CalcError, UnitError, sym.SymError) as e:
            return done, f"line {n}, `{ln[:120]}`: {e}", calc
        except RecursionError:
            return done, f"line {n}, `{ln[:120]}`: nested too deeply", calc
        except (ArithmeticError, ValueError, TypeError, IndexError, KeyError, MemoryError) as e:
            return done, f"line {n}, `{ln[:120]}`: this can't be calculated ({type(e).__name__}: {str(e)[:120]})", calc
    if to and done:
        label, v = done[-1]
        try:
            done[-1] = (label, calc.convert(v, parse_unit(to)))
        except (CalcError, UnitError) as e:
            return done, f"the result in '{to}': {e}", calc
    return done, "", calc
