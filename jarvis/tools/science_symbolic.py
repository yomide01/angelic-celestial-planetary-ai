"""Algebra with letters for science.py: simplify, expand, factor, differentiate, and the integrals that have a simple rule.
Small on purpose (no sympy needed). What it can't do it says, and then a number can still be had by integrating numerically.

An expression is a small tree of tuples made by science_math.py: ("num", 3), ("name", "x"), ("bin", "+", a, b), ("neg", a),
("call", "sin", [a])."""
from __future__ import annotations

import math
from fractions import Fraction

MAX_TERMS = 2000


class SymError(ValueError):
    pass


def num(v):
    return ("num", v)


ZERO, ONE = num(0), num(1)


def names(node) -> set[str]:
    """Every variable in a tree."""
    if not isinstance(node, tuple) or not node:
        return set()
    if node[0] == "name":
        return {node[1]}
    out: set[str] = set()
    for part in node[1:]:
        if isinstance(part, tuple):
            out |= names(part)
        elif isinstance(part, list):
            for p in part:
                out |= names(p)
    return out


def replace(node, table: dict):
    """The tree with variables put in the place of others."""
    if not isinstance(node, tuple) or not node:
        return node
    if node[0] == "name":
        return table.get(node[1], node)
    return tuple(replace(p, table) if isinstance(p, tuple) else [replace(q, table) for q in p] if isinstance(p, list) else p for p in node)


# ── sums of products: the one form every equal expression ends up in ──
class Poly:
    def __init__(self, terms: dict, atoms: dict):
        self.t = {m: c for m, c in terms.items() if c != 0}
        self.atoms = atoms                   # text -> tree of what isn't a plain variable, e.g. "sin(x)"
        if len(self.t) > MAX_TERMS:
            raise SymError("the expression gets too long when it is worked out")

    def const(self):
        return 0 if not self.t else self.t[()] if set(self.t) == {()} else None


def _c(v) -> Poly:
    return Poly({(): v}, {})


def _atom(text: str, node, power=Fraction(1)) -> Poly:
    return Poly({((text, power),): Fraction(1)}, {text: node})


def _add(a: Poly, b: Poly, k=1) -> Poly:
    t = dict(a.t)
    for m, c in b.t.items():
        t[m] = t.get(m, 0) + k * c
    return Poly(t, {**a.atoms, **b.atoms})


def _mono(m, n) -> tuple:
    d = dict(m)
    for a, p in n:
        d[a] = d.get(a, 0) + p
    return tuple(sorted((a, p) for a, p in d.items() if p))


def _mul(a: Poly, b: Poly) -> Poly:
    if len(a.t) * len(b.t) > MAX_TERMS * 20:
        raise SymError("the expression gets too long when it is worked out")
    t: dict = {}
    for m, c in a.t.items():
        for n, d in b.t.items():
            k = _mono(m, n)
            t[k] = t.get(k, 0) + c * d
    return _trig(Poly(t, {**a.atoms, **b.atoms}))


def _trig(p: Poly) -> Poly:
    """sin(u)^2 + cos(u)^2 = 1"""
    for m, c in list(p.t.items()):
        for a, n in m:
            if a.startswith("sin(") and n >= 2:
                other = _mono(m, ((a, Fraction(-2)), ("cos(" + a[4:], Fraction(2))))
                if p.t.get(other) == c and c:
                    t = dict(p.t)
                    del t[m], t[other]
                    rest = _mono(m, ((a, Fraction(-2)),))
                    t[rest] = t.get(rest, 0) + c
                    return _trig(Poly(t, p.atoms))
    return p


def _root(c, n: Fraction):
    """c**n if that is exact, else None."""
    if not isinstance(c, (int, Fraction)) or c < 0:
        return None
    c = Fraction(c)
    out = []
    for v in (c.numerator, c.denominator):
        r = round(v ** (1 / n.denominator)) if v.bit_length() < 200 else 0
        if r ** n.denominator != v:
            return None
        out.append(r)
    return Fraction(out[0], out[1]) ** n.numerator if out[0] or n > 0 else None


def poly(node) -> Poly:
    kind = node[0]
    if kind == "num":
        return _c(node[1])
    if kind == "name":
        return _atom(node[1], node)
    if kind == "neg":
        return _mul(_c(-1), poly(node[1]))
    if kind == "bin":
        op, a, b = node[1], node[2], node[3]
        if op in "+-":
            return _trig(_add(poly(a), poly(b), 1 if op == "+" else -1))
        if op == "*":
            return _mul(poly(a), poly(b))
        if op == "/":
            return _divide(poly(a), poly(b))
        if op == "^":
            return _power(poly(a), b)
    if kind == "call":
        f, args = node[1], node[2]
        if f == "sqrt" and len(args) == 1:
            return _power(poly(args[0]), num(Fraction(1, 2)))
        inner = [poly(a) for a in args]
        if len(inner) == 1:
            c = inner[0].const()
            if c == 0 and f in ("sin", "tan", "asin", "atan", "sinh", "tanh", "abs", "erf"):
                return _c(0)
            if c == 0 and f in ("cos", "cosh", "exp"):
                return _c(1)
            if c == 1 and f in ("ln", "log10"):
                return _c(0)
            if f == "ln" and args[0][0] == "call" and args[0][1] == "exp":
                return poly(args[0][2][0])
            if f == "exp" and args[0][0] == "call" and args[0][1] == "ln":
                return poly(args[0][2][0])
        tidy = ("call", f, [tree(p) for p in inner])
        return _atom(text(tidy), tidy)
    raise SymError("that can't be worked out with letters")


def _power(base: Poly, exponent) -> Poly:
    e = poly(exponent)
    n = e.const()
    if n is None or not isinstance(n, (int, Fraction)):
        c = base.const()
        if len(base.t) == 1 and set(base.t) == {(("e", Fraction(1)),)}:
            inner = tree(e)
            return _atom(text(("call", "exp", [inner])), ("call", "exp", [inner]))
        if c == 1:
            return _c(1)
        node = ("bin", "^", tree(base), tree(e))
        return _atom(text(node), node)
    n = Fraction(n)
    if n == 0:
        return _c(1)
    if len(base.t) == 1:
        (m, c), = base.t.items()
        k = c ** n if n.denominator == 1 else _root(c, n)
        if k is not None and (n.denominator == 1 or all(a == "pi" or p % 2 or p * n % 2 == 0 for a, p in m)):       # sqrt(x^2) isn't x
            return Poly({tuple((a, p * n) for a, p in m): k}, base.atoms)
    if n.denominator == 1 and 0 < n <= 12:
        out = base
        for _ in range(int(n) - 1):
            out = _mul(out, base)
        return out
    if not base.t:
        if n < 0:
            raise SymError("division by zero")
        return _c(0)
    inner = tree(base)
    return _atom("(" + text(inner) + ")", inner, n)


def _divide(a: Poly, b: Poly) -> Poly:
    if not b.t:
        raise SymError("division by zero")
    if len(b.t) == 1:
        (m, c), = b.t.items()
        return _mul(a, Poly({tuple((x, -p) for x, p in m): (Fraction(1) / c if isinstance(c, (int, Fraction)) else 1 / c)}, b.atoms))
    one = _variables(a) | _variables(b)
    if len(one) == 1:                         # (x^2-1)/(x-1): cancel what divides exactly
        x = one.pop()
        p, q = coefficients(a, x), coefficients(b, x)
        if p and q:
            quo, rem = _longdiv(p, q)
            if not any(rem):
                return Poly({((x, Fraction(i)),) if i else (): c for i, c in enumerate(quo)}, a.atoms | b.atoms)
    return _mul(a, _power(b, num(-1)))


def _variables(p: Poly) -> set[str]:
    return {a for m in p.t for a, _ in m}


def coefficients(p: Poly, x: str) -> list | None:
    """[c0, c1, ...] of a polynomial in x with plain numbers in front, else None."""
    out: dict[int, object] = {}
    for m, c in p.t.items():
        if any(a != x for a, _ in m):
            return None
        n = dict(m).get(x, Fraction(0))
        if n.denominator != 1 or n < 0 or n > 60:
            return None
        out[int(n)] = c
    return [out.get(i, Fraction(0)) for i in range(max(out, default=0) + 1)]


def _longdiv(p: list, q: list) -> tuple[list, list]:
    p, out = list(p), [Fraction(0)] * max(1, len(p) - len(q) + 1)
    for i in range(len(p) - len(q), -1, -1):
        k = Fraction(p[i + len(q) - 1]) / Fraction(q[-1]) if isinstance(p[i + len(q) - 1], (int, Fraction)) and isinstance(q[-1], (int, Fraction)) \
            else p[i + len(q) - 1] / q[-1]
        out[i] = k
        for j, c in enumerate(q):
            p[i + j] -= k * c
    return out, p


# ── back to a tree, and to text ──
def tree(p: Poly):
    if not p.t:
        return ZERO

    def degree(m):
        return (-sum(float(n) for a, n in m if a not in ("pi",)), [(a, -float(n)) for a, n in m])
    out = None
    for m in sorted(p.t, key=degree):
        c = p.t[m]
        minus = c < 0
        c = -c if minus else c
        up, down = [], []
        for a, n in sorted(m, key=lambda t: (len(t[0]) > 1 and t[0] != "pi", t[0])):
            base = p.atoms.get(a, ("name", a))
            (up if n > 0 else down).append(base if abs(n) == 1 else ("call", "sqrt", [base]) if abs(n) == Fraction(1, 2) else ("bin", "^", base, num(abs(n))))
        top, bottom = (Fraction(c).numerator, Fraction(c).denominator) if isinstance(c, (int, Fraction)) else (c, 1)
        if top != 1 or not up:
            up.insert(0, num(top))
        if bottom != 1:
            down.insert(0, num(bottom))
        term = _product(up)
        if down:
            term = ("bin", "/", term, _product(down))
        out = (("neg", term) if minus else term) if out is None else ("bin", "-" if minus else "+", out, term)
    return out


def _product(parts):
    out = parts[0]
    for p in parts[1:]:
        out = ("bin", "*", out, p)
    return out


_PREC = {"+": 1, "-": 1, "*": 2, "/": 2, "@": 2, "^": 4}


def text(node, above: int = 0) -> str:
    kind = node[0]
    if kind == "num":
        v = node[1]
        if isinstance(v, Fraction) and v.denominator != 1:
            s = f"{v.numerator}/{v.denominator}"
            if v.denominator in (10, 100, 1000, 10000) or v.denominator > 9999:
                return f"{float(v):.10g}"
            return f"({s})" if above > 1 else s
        if isinstance(v, float):
            return f"{v:.10g}"
        return str(int(v)) if isinstance(v, Fraction) else str(v)
    if kind == "name":
        return node[1]
    if kind == "neg":
        s = "-" + text(node[1], 2)
        return f"({s})" if above > 0 else s
    if kind == "bin":
        p = _PREC.get(node[1], 1)
        left, right = text(node[2], p + (node[1] == "^")), text(node[3], p + (node[1] in "-/^"))
        s = f"{left}{node[1]}{right}" if node[1] in "*/^" else f"{left} {node[1]} {right}"
        return f"({s})" if p < above else s
    if kind == "call":
        return f"{node[1]}({', '.join(text(a) for a in node[2])})"
    if kind == "lit":
        return f"{text(num(node[1]))} {node[2].text}" if len(node) > 2 else "?"
    if kind == "eq":
        return f"{text(node[1])} = {text(node[2])}"
    if kind == "cmp":
        return f"{text(node[2])} {node[1]} {text(node[3])}"
    if kind == "list":
        return "[" + ", ".join(text(a) for a in node[1]) + "]"
    if kind == "str":
        return f'"{node[1]}"'
    return "..."


def simplify(node):
    return tree(poly(node))


# ── differentiate ──
def _b(op, a, b):
    return ("bin", op, a, b)


def _f(name, a):
    return ("call", name, [a])


_DERIV = {
    "sin": lambda u: _f("cos", u), "cos": lambda u: ("neg", _f("sin", u)), "tan": lambda u: _b("/", ONE, _b("^", _f("cos", u), num(2))),
    "exp": lambda u: _f("exp", u), "ln": lambda u: _b("/", ONE, u), "log10": lambda u: _b("/", ONE, _b("*", u, _f("ln", num(10)))),
    "sqrt": lambda u: _b("/", ONE, _b("*", num(2), _f("sqrt", u))), "sinh": lambda u: _f("cosh", u), "cosh": lambda u: _f("sinh", u),
    "tanh": lambda u: _b("/", ONE, _b("^", _f("cosh", u), num(2))), "asin": lambda u: _b("/", ONE, _f("sqrt", _b("-", ONE, _b("^", u, num(2))))),
    "acos": lambda u: ("neg", _b("/", ONE, _f("sqrt", _b("-", ONE, _b("^", u, num(2)))))), "atan": lambda u: _b("/", ONE, _b("+", ONE, _b("^", u, num(2)))),
    "abs": lambda u: _b("/", u, _f("abs", u)),
    "erf": lambda u: _b("*", _b("/", num(2), _f("sqrt", ("name", "pi"))), _f("exp", ("neg", _b("^", u, num(2))))),
}


def derivative(node, x: str):
    """d node / d x, not yet tidied."""
    if x not in names(node):
        return ZERO
    kind = node[0]
    if kind == "name":
        return ONE
    if kind == "neg":
        return ("neg", derivative(node[1], x))
    if kind == "bin":
        op, a, b = node[1], node[2], node[3]
        if op in "+-":
            return _b(op, derivative(a, x), derivative(b, x))
        if op == "*":
            return _b("+", _b("*", derivative(a, x), b), _b("*", a, derivative(b, x)))
        if op == "/":
            return _b("/", _b("-", _b("*", derivative(a, x), b), _b("*", a, derivative(b, x))), _b("^", b, num(2)))
        if op == "^":
            if x not in names(b):
                return _b("*", _b("*", b, _b("^", a, _b("-", b, ONE))), derivative(a, x))
            return _b("*", node, _b("+", _b("*", derivative(b, x), _f("ln", a)), _b("*", b, _b("/", derivative(a, x), a))))
    if kind == "call" and node[1] in _DERIV and len(node[2]) == 1:
        return _b("*", _DERIV[node[1]](node[2][0]), derivative(node[2][0], x))
    raise SymError(f"I have no rule to differentiate {text(node)}")


# ── indefinite integrals with a simple rule ──
def antiderivative(node, x: str):
    p = poly(node)
    out = _c(0)
    for m, c in p.t.items():
        free, bound = [], []
        for a, n in m:
            (bound if a == x or x in names(p.atoms.get(a, ("name", a))) else free).append((a, n))
        part = _integral_of(bound, p.atoms, x)
        if part is None:
            raise SymError(f"I know no simple rule for the integral of {text(tree(Poly({m: c}, p.atoms)))}")
        out = _add(out, _mul(Poly({tuple(sorted(free)): c}, p.atoms), poly(part)))
    return tree(out)


def _linear(node, x: str):
    """(a, b) when node = a*x + b, as trees; a not zero."""
    a = simplify(derivative(node, x))
    if x in names(a) or a == ZERO:
        return None
    return a, simplify(replace(node, {x: ZERO}))


def _integral_of(bound, atoms, x):
    X = ("name", x)
    n = dict(bound).get(x, Fraction(0))
    others = [(a, k) for a, k in bound if a != x]
    if not others:
        return _f("ln", _f("abs", X)) if n == -1 else _b("/", _b("^", X, num(n + 1)), num(n + 1))
    if len(others) > 1:
        return None
    (a, k), = others
    node = atoms.get(a)
    if node is None:
        return None
    if node[0] == "call" and len(node[2]) == 1 and k == 1:
        f, u = node[1], node[2][0]
        lin = _linear(u, x)
        if lin and f in ("exp", "sin", "cos") and n.denominator == 1 and 0 <= n <= 12:
            s, out, d, sign = lin[0], None, _b("^", X, num(n)) if n else ONE, 1        # by parts, n times
            for i in range(int(n) + 1):
                g = _nth_integral(f, u, i + 1)
                term = _b("*", d, _b("/", g, _b("^", s, num(i + 1))))
                out = term if out is None else _b("+" if sign > 0 else "-", out, term)
                d, sign = simplify(derivative(d, x)), -sign
            return out
        if f == "ln" and u == X and n != -1:
            return _b("-", _b("*", _b("/", _b("^", X, num(n + 1)), num(n + 1)), node), _b("/", _b("^", X, num(n + 1)), num((n + 1) ** 2)))
        if f == "ln" and u == X:
            return _b("/", _b("^", node, num(2)), num(2))
        if f == "tan" and lin and n == 0:
            return ("neg", _b("/", _f("ln", _f("abs", _f("cos", u))), lin[0]))
    if n == 0:
        lin = _linear(node, x)
        if lin:
            return _b("/", _f("ln", _f("abs", node)), lin[0]) if k == -1 else _b("/", _b("^", node, num(k + 1)), _b("*", num(k + 1), lin[0]))
    if node[0] == "call" and node[1] in ("sin", "cos") and k == 2 and n == 0:
        lin = _linear(node[2][0], x)
        if lin:
            wave = _b("/", _f("sin", _b("*", num(2), node[2][0])), _b("*", num(4), lin[0]))
            return _b("-" if node[1] == "sin" else "+", _b("/", X, num(2)), wave)
    if k == -1 and n in (0, 1):                      # 1/(a x^2 + b) and x/(a x^2 + b)
        second = simplify(derivative(simplify(derivative(node, x)), x))
        b0 = simplify(replace(node, {x: ZERO}))
        slope0 = simplify(replace(simplify(derivative(node, x)), {x: ZERO}))
        if x not in names(second) and second != ZERO and slope0 == ZERO:
            a2 = simplify(_b("/", second, num(2)))
            if n == 1:
                return _b("/", _f("ln", _f("abs", node)), _b("*", num(2), a2))
            if (a2[0] != "num" or a2[1] > 0) and (b0[0] != "num" or b0[1] > 0) and b0[0] != "neg" and a2[0] != "neg":
                root = _f("sqrt", _b("*", a2, b0))
                return _b("/", _f("atan", _b("/", _b("*", a2, X), root)), root)
    return None


def _nth_integral(f, u, n):
    if f == "exp":
        return _f("exp", u)
    order = [_f("sin", u), ("neg", _f("cos", u)), ("neg", _f("sin", u)), _f("cos", u)]
    return order[(n if f == "sin" else n - 1) % 4]


# ── factor ──
def factor(node) -> str:
    """A polynomial in one letter with whole or fractional coefficients, split over the rational numbers."""
    p = poly(node)
    v = _variables(p)
    if len(v) != 1:
        return text(tree(p))
    x = v.pop()
    c = coefficients(p, x)
    if not c or not all(isinstance(k, (int, Fraction)) for k in c):
        return text(tree(p))
    c = [Fraction(k) for k in c]
    lcm = math.lcm(*(k.denominator for k in c))
    ints = [int(k * lcm) for k in c]
    g = math.gcd(*ints) * (-1 if ints[-1] < 0 else 1)
    front, ints = Fraction(g, lcm), [k // g for k in ints]
    parts: list[str] = []
    while ints and ints[0] == 0:
        ints.pop(0)
        parts.append(x)
    todo = True
    while todo and len(ints) > 2:
        todo = False
        for r in _candidates(ints):
            quo, rem = _longdiv([Fraction(k) for k in ints], [Fraction(-r.numerator), Fraction(r.denominator)])
            if not any(rem):
                parts.append(f"({text(simplify(_b('-', _b('*', num(r.denominator), ('name', x)), num(r.numerator))))})")
                ints, todo = [int(k) for k in quo], True
                break
    if len(ints) > 1:
        rest = Poly({((x, Fraction(i)),) if i else (): Fraction(k) for i, k in enumerate(ints)}, p.atoms)
        parts.append(f"({text(tree(rest))})")
    elif ints and ints[0] != 1:
        front *= ints[0]
    out = []
    for q in dict.fromkeys(parts):
        out.append(q if parts.count(q) == 1 else f"{q}^{parts.count(q)}")
    return ("" if front == 1 else "-" if front == -1 else text(num(front), 2) + "*") + "*".join(out)


def _candidates(ints):
    def divisors(n):
        n = abs(n)
        if n > 10 ** 10:
            return []
        return [d for i in range(1, min(math.isqrt(n), 100000) + 1) if n % i == 0 for d in {i, n // i}]
    tops, bottoms = divisors(ints[0]), divisors(ints[-1])
    if len(tops) * len(bottoms) > 5000:
        return
    for r in sorted({Fraction(a, b) for a in tops for b in bottoms}, key=lambda f: (f.denominator, abs(f))):
        for s in (r, -r):
            if sum(k * s ** i for i, k in enumerate(ints)) == 0:
                yield s
