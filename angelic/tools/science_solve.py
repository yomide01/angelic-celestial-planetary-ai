"""What `calculate` can do beyond arithmetic: solve, integrate, differentiate, optimise, differential equations, matrices, statistics,
number theory and chemistry. Everything is checked for units, put back into the equation it came from where that is possible, and
says so when a method didn't converge. scipy and numpy are only loaded when something needs them (they take a second)."""
from __future__ import annotations

import math
import warnings
from fractions import Fraction

from . import science_symbolic as sym
from . import science_units as units
from .science_math import CONSTANT_NAMES, PLAIN, Calc, CalcError, Rec, Sym, broadcast, function, infer, matrix, shown, special
from .science_units import Q, UnitError, add, div, exact, fmt, mul, neg, power, show, what


# ── small helpers ──
def _name(node, why: str) -> str:
    if node[0] != "name":
        raise CalcError(why)
    return node[1]


def _limits(calc: Calc, node) -> tuple[Q, Q]:
    a, b = calc.scalar(calc.ev(node[1])), calc.scalar(calc.ev(node[2]))
    if a.d != b.d:
        if a.v == 0 or math.isinf(a.v):
            a = Q(a.v, b.d)
        elif b.v == 0 or math.isinf(b.v):
            b = Q(b.v, a.d)
        else:
            raise CalcError(f"the range goes from {what(a.d)} to {what(b.d)}")
    return a, b


def _unknown(calc: Calc, args: list, at: int):
    """(name, low, high, args left) for 'x, a, b' or 'x = a to b' standing at args[at]."""
    if len(args) <= at:
        raise CalcError("say which variable, e.g. integrate(x^2, x, 0, 2)")
    n = args[at]
    if n[0] == "eq" and n[2][0] == "range":
        lo, hi = _limits(calc, n[2])
        return _name(n[1], "the variable must be a single name"), lo, hi, args[at + 1:]
    x = _name(n, "the variable must be a single name, e.g. integrate(x^2, x, 0, 2)")
    if len(args) >= at + 3:
        lo, hi = _limits(calc, ("range", args[at + 1], args[at + 2]))
        return x, lo, hi, args[at + 3:]
    if len(args) == at + 2 and args[at + 1][0] == "range":
        lo, hi = _limits(calc, args[at + 1])
        return x, lo, hi, []
    return x, None, None, args[at + 1:]


def _value_at(calc: Calc, node, point: dict[str, Q]) -> Q:
    return calc.within(point, lambda: calc.scalar(calc.ev(calc.inline(node, set(point)))))


def _probe(lo: float, hi: float) -> float:
    if math.isinf(lo) and math.isinf(hi):
        return 0.7318
    if math.isinf(hi):
        return lo + 0.7318 * (abs(lo) or 1)
    if math.isinf(lo):
        return hi - 0.7318 * (abs(hi) or 1)
    return lo + 0.38197 * (hi - lo)


def _tidy(x: float):
    """A float that is a simple fraction to all its digits is given as that fraction."""
    if not math.isfinite(x):
        return x
    f = Fraction(x).limit_denominator(1000)
    return f if f and abs(float(f) - x) <= 1e-12 * abs(x) else 0 if x == 0 else x


# ── equations ──
def _powers(calc: Calc, node, x: str, depth: int = 0) -> dict | None:
    """{power: coefficient} if the tree is a polynomial in x (its coefficients with units), else None."""
    if depth > 40:
        return None
    if x not in sym.names(node):
        return {0: calc.scalar(calc.ev(node))}
    k = node[0]
    if k == "name":
        return {1: Q(1)}
    if k == "neg":
        p = _powers(calc, node[1], x, depth + 1)
        return p and {n: neg(c) for n, c in p.items()}
    if k != "bin":
        return None
    op, a = node[1], _powers(calc, node[2], x, depth + 1)
    if a is None:
        return None
    if op == "^":
        if x in sym.names(node[3]):
            return None
        n = calc.scalar(calc.ev(node[3]))
        if not isinstance(n.v, int) or not 0 <= n.v <= 12:
            return None
        out = {0: Q(1)}
        for _ in range(n.v):
            out = _times(out, a)
        return out
    b = _powers(calc, node[3], x, depth + 1)
    if b is None:
        return None
    if op in "+-":
        out = dict(a)
        for n, c in b.items():
            c = c if op == "+" else neg(c)
            out[n] = add(out[n], c) if n in out else c
        return out
    if op == "*":
        return _times(a, b)
    if op == "/" and set(b) == {0}:
        return {n: div(c, b[0]) for n, c in a.items()}
    return None


def _times(a, b):
    out: dict = {}
    for n, c in a.items():
        for m, d in b.items():
            p = mul(c, d)
            out[n + m] = add(out[n + m], p) if n + m in out else p
    return out


def _by_formula(calc: Calc, eq, x: str) -> list[Q] | None:
    """Straight lines, quadratics (exact, with uncertainty) and higher polynomials."""
    p = _powers(calc, ("bin", "-", eq[1], eq[2]), x)
    if p is None:
        return None
    p = {n: c for n, c in p.items() if c.v != 0 or n == 0}
    top = max(p, default=0)
    if top == 0:
        raise CalcError("every value solves this equation" if p.get(0, Q(0)).v == 0 else "this equation has no solution: the unknown cancels out")
    c = [p.get(n) for n in range(top + 1)]
    if top == 1:
        return [div(neg(c[0]), c[1]) if c[0] is not None else Q(0)]
    if top == 2:
        if c[0] is None or c[0].v == 0:
            c[0] = None
        if c[1] is None and c[0] is None:
            return [Q(0)]
        half = Q(Fraction(1, 2))
        if c[0] is None:
            return sorted([Q(0, div(c[1], c[2]).d), div(neg(c[1]), c[2])], key=lambda q: q.v if not isinstance(q.v, complex) else 0)
        if c[1] is None:
            r = power(div(neg(c[0]), c[2]), half) if _pos(div(neg(c[0]), c[2])) else _imag_root(div(neg(c[0]), c[2]))
            return [neg(r), r]
        disc = add(mul(c[1], c[1]), mul(Q(4), mul(c[2], c[0])), -1)
        two = mul(Q(2), c[2])
        if disc.v == 0:
            return [div(neg(c[1]), two)]
        root = power(disc, half) if disc.v > 0 else _imag_root(disc)
        if disc.v > 0 and not exact(root.v):         # the way that doesn't lose digits when one root is tiny
            q = mul(Q(Fraction(-1, 2)), add(c[1], root if c[1].v >= 0 else neg(root)))
            return sorted([div(q, c[2]), div(c[0], q)], key=lambda r: r.v)
        out = [div(add(neg(c[1]), root, -1), two), div(add(neg(c[1]), root), two)]
        return sorted(out, key=lambda r: r.v) if disc.v > 0 else out
    if any(q is not None and q.src for q in c):
        return None                                  # the general way carries the uncertainty
    import numpy as np
    d_x = _x_dims(c)
    raw = np.roots([float(q.v) if q is not None else 0.0 for q in reversed(c)])
    f = [Fraction(q.v) if q is not None and exact(q.v) else None if q is not None else Fraction(0) for q in c]
    out = []
    for r in raw:
        r = complex(r)
        for _ in range(3):
            fx = sum(float(q.v) * r ** n for n, q in enumerate(c) if q is not None)
            dx = sum(n * float(q.v) * r ** (n - 1) for n, q in enumerate(c) if q is not None and n)
            r = r - fx / dx if dx else r
        if abs(r.imag) < 1e-7 * max(1e-300, abs(r)):
            v = r.real
            t = Fraction(v).limit_denominator(10000)
            if None not in f and abs(float(t) - v) < 1e-5 * max(1.0, abs(v)) and sum(k * t ** n for n, k in enumerate(f)) == 0:
                v = t
            out.append(Q(v, d_x))
        else:
            out.append(Q(r, d_x))
    seen: list[Q] = []
    for q in out:
        if not any(abs(complex(q.v) - complex(s.v)) < 1e-9 * max(1e-300, abs(complex(q.v))) for s in seen):
            seen.append(q)
    real = sorted((q for q in seen if not isinstance(q.v, complex)), key=lambda q: q.v)
    return real + [q for q in seen if isinstance(q.v, complex)]


def _x_dims(c: list):
    have = [(n, q) for n, q in enumerate(c) if q is not None and q.v != 0]
    (n0, a), (n1, b) = have[0], have[-1]
    if n0 == n1:
        return ()
    return units.dpow(units.dmul(a.d, b.d, -1), Fraction(1, n1 - n0))


def _pos(q: Q) -> bool:
    return not isinstance(q.v, complex) and q.v > 0


def _imag_root(q: Q) -> Q:
    return Q(1j * math.sqrt(-float(q.v)), units.dpow(q.d, Fraction(1, 2)))


def _equation(calc: Calc, node):
    """An equation as ("eq", left, right); an expression alone means '= 0'."""
    if node[0] in ("eq",):
        return ("eq", calc.inline(node[1]), calc.inline(node[2]))
    if node[0] == "cmp" and node[1] == "==":
        return ("eq", calc.inline(node[2]), calc.inline(node[3]))
    if node[0] == "cmp":
        raise CalcError("solve needs equations with '='; for a limit give the range of the unknown: x = 0 to 10")
    node = calc.inline(node)
    if node[0] == "bin" and node[1] == "-":
        return ("eq", node[2], node[3])
    return ("eq", node, sym.ZERO)


@special("solve")
def solve(calc: Calc, args: list):
    flat = []
    for a in args:
        flat += a[1] if a[0] == "list" else [a]
    plain = {a[1] for a in flat if a[0] == "name"}
    eqs, unknown = [], {}
    for n, a in enumerate(flat):
        if a[0] == "name" and (n or len(flat) == 1):
            unknown.setdefault(a[1], None)
        elif a[0] == "eq" and a[1][0] == "name" and a[1][1] not in plain and eqs and any(a[1][1] in sym.names(e) for e in eqs) and \
                not (sym.names(a[2]) - set(calc.vars) - set(CONSTANT_NAMES)):
            unknown[a[1][1]] = a[2]                  # x = 2 m (a guess) or x = 0 to 5 m
        elif a[0] == "eq" and a[2][0] == "range":
            unknown[_name(a[1], "a range belongs to one unknown: x = 0 to 5")] = a[2]
        elif unknown and a[0] in ("num", "lit", "neg", "range"):
            last = list(unknown)[-1]                 # solve(eq, x, 2) or solve(eq, x, 0, 5)
            unknown[last] = ("range", unknown[last], a) if unknown[last] is not None and unknown[last][0] != "range" and a[0] != "range" else a
        else:
            eqs.append(a)
    if not eqs:
        raise CalcError("write it like solve(x^2 - 4 = 0, x) or solve([x + y = 3, x - y = 1], [x, y])")
    if len(eqs) == 1 and eqs[0][0] == "str":
        raise CalcError("write the equation without quotes")
    if not unknown:
        free = set().union(*(sym.names(calc.inline(e[1] if e[0] == "eq" else e)) | (sym.names(calc.inline(e[2])) if e[0] == "eq" else set()) for e in eqs))
        unknown = dict.fromkeys(sorted(free - set(calc.vars) - set(CONSTANT_NAMES)))
        if not unknown:
            raise CalcError("say what to solve for: solve(equation, x)")
    if len(unknown) != len(eqs):
        raise CalcError(f"{len(eqs)} equation(s) for {len(unknown)} unknown(s) ({', '.join(unknown)}): there must be as many equations as unknowns")
    hidden = {n: calc.vars.pop(n) for n in list(unknown) if n in calc.vars}      # an old value of the unknown isn't used
    try:
        eqs = [_equation(calc, e) for e in eqs]
        for n in unknown:
            if not any(n in sym.names(e) for e in eqs):
                raise CalcError(f"{n} isn't in the equation" + ("s" if len(eqs) > 1 else ""))
        if len(eqs) == 1:
            found = _one(calc, eqs[0], *next(iter(unknown.items())))
        else:
            found = _many(calc, eqs, unknown)
    finally:
        calc.vars.update(hidden)
    if len(eqs) == 1:
        x = next(iter(unknown))
        if len(found) == 1:
            if x not in calc.vars:
                calc.vars[x] = found[0]
            return found[0]
        calc.note(f"{x} has {len(found)} solutions: choose the one that makes sense here (or give a range: {x} = 0 to ...)")
        return found
    return found


def _one(calc: Calc, eq, x: str, hint) -> list[Q]:
    lo = hi = start = None
    if hint is not None:
        if hint[0] == "range":
            lo, hi = _limits(calc, hint)
        else:
            start = calc.scalar(calc.ev(hint))
    direct = _by_formula(calc, eq, x)
    if direct is not None:
        real = [q for q in direct if not isinstance(q.v, complex)]
        for g in (start, lo, hi):
            if g is not None and g.d and real and g.d != real[0].d:
                raise CalcError(f"{x} comes out as {what(real[0].d)}, but the range or starting value is {what(g.d)}")
        if lo is not None:
            inside = [q for q in real if min(lo.v, hi.v) <= q.v <= max(lo.v, hi.v)]
            if not inside:
                raise CalcError(f"no solution between {show(lo)} and {show(hi)}" + (f"; outside it: {shown(real)}" if real else ""))
            real = inside
        if real:
            if len(real) < len(direct) and lo is None:
                calc.note(f"{len(direct) - len(real)} further solutions are complex: {shown([q for q in direct if isinstance(q.v, complex)])}")
            return real
        calc.note("there is no real solution, only complex ones")
        return direct
    dims = (infer(calc, [eq], [x]) or {}).get(x, ())
    given = start or (lo if lo is not None and lo.v != 0 else hi)
    if given is not None and given.d:
        if dims and dims != given.d:
            raise CalcError(f"{x} must be {what(dims)} for the equation to balance, but the range or starting value is {what(given.d)}")
        dims = given.d
    probe = Q(float(start.v) if start is not None and start.v else _probe(float(lo.v), float(hi.v)) if lo is not None else 0.7318, dims)
    for tries in (probe, Q(float(probe.v) * 1e-3, dims), Q(float(probe.v) * 1e3, dims)):
        try:
            a, b = _value_at(calc, eq[1], {x: tries}), _value_at(calc, eq[2], {x: tries})
            if a.d != b.d and a.v != 0 and b.v != 0:
                raise CalcError(f"the two sides don't match: left is {what(a.d)}, right is {what(b.d)}")
            break
        except UnitError as e:
            if "no (finite) value" not in str(e) and "division by zero" not in str(e):
                raise

    def roots() -> list[float]:
        f, g = calc.quick(eq[1], (x,)), calc.quick(eq[2], (x,))
        return _scan(calc, f, g, None if lo is None else (float(lo.v), float(hi.v)), None if start is None else float(start.v))
    names = sym.names(eq) - {x}
    base, spread = calc.spread(names, roots)
    if not base:
        raise CalcError("I found no solution" + (f" between {show(lo)} and {show(hi)}" if lo is not None else ". Give a range to look in: x = 0 to 10 (with units)"))
    if lo is None and start is None and len(base) >= 2:
        calc.note("found by searching; there may be more solutions further out")
    return [Q(_tidy(v) if not s else v, dims, None, s) for v, s in zip(base, spread, strict=True)]


def _scan(calc: Calc, f, g, span, start) -> list[float]:
    """All sign changes of f - g on a grid, each one closed in on, poles thrown out."""
    from scipy.optimize import brentq, minimize_scalar

    def h(x):
        return f(x) - g(x)

    def size(x):
        return abs(f(x)) + abs(g(x)) or 1.0
    if span:
        a, b = min(span), max(span)
        xs = [a + (b - a) * i / 600 for i in range(601)]
        if a >= 0 and b > 0:
            low = max(a, b * 1e-9) or b * 1e-9
            xs = sorted({*xs, *(low * (b / low) ** (i / 200) for i in range(201))})
    else:
        logs = [10 ** (e / 25) for e in range(-300, 301)]
        near = [i / 20 for i in range(-400, 401)]
        around = [start * (1 + i / 50) for i in range(-60, 61)] + [start + s * abs(start or 1) * 10 ** (e / 10) for e in range(-40, 21) for s in (1, -1)] if start is not None else []
        xs = sorted({*logs, *(-v for v in logs), *near, *around})
    ys = [h(x) for x in xs]
    out: list[float] = []

    def keep(r):
        if not any(abs(r - o) <= 1e-7 * max(abs(r), abs(o), 1e-300) for o in out):
            out.append(r)
    for i in range(len(xs)):
        y = ys[i]
        if y == 0:
            keep(xs[i])
        if i == 0 or not (math.isfinite(y) and math.isfinite(ys[i - 1])):
            continue
        if y * ys[i - 1] < 0:
            try:
                r = brentq(h, xs[i - 1], xs[i], xtol=1e-300, rtol=1e-14, maxiter=300)
            except (ValueError, RuntimeError):
                continue
            if abs(h(r)) <= 1e-6 * size(r) and abs(h(r)) <= 1e-3 * max(abs(y), abs(ys[i - 1])) + 1e-9 * size(r):
                keep(r)
        elif 0 < i < len(xs) - 1 and math.isfinite(ys[i + 1]) and abs(y) < abs(ys[i - 1]) and abs(y) < abs(ys[i + 1]) and y * ys[i + 1] > 0:
            m = minimize_scalar(lambda v: abs(h(v)), bounds=(xs[i - 1], xs[i + 1]), method="bounded", options={"xatol": 1e-13 * abs(xs[i] or 1)})      # touches without crossing
            if m.fun <= 1e-11 * size(m.x):
                keep(float(m.x))
    calc.tick()
    if start is not None and out:
        return [min(out, key=lambda r: abs(r - start))]
    return sorted(sorted(out, key=abs)[:10])


def _many(calc: Calc, eqs: list, unknown: dict):
    import numpy as np
    names = list(unknown)
    dims = infer(calc, eqs, names) or dict.fromkeys(names, ())
    guess, span = {}, {}
    for n, h in unknown.items():
        if h is not None and h[0] == "range":
            span[n] = tuple(float(v.v) for v in _limits(calc, h))
            dims[n] = _limits(calc, h)[1].d or dims[n]
        elif h is not None:
            q = calc.scalar(calc.ev(h))
            guess[n], dims[n] = float(q.v), q.d or dims[n]
    point = {n: Q(guess.get(n, _probe(*span[n]) if n in span else 0.7318 + 0.1 * i), dims[n]) for i, n in enumerate(names)}
    for e in eqs:
        try:
            a, b = _value_at(calc, e[1], point), _value_at(calc, e[2], point)
        except UnitError as err:
            if "no (finite) value" in str(err) or "division by zero" in str(err):
                continue
            raise
        if a.d != b.d and a.v != 0 and b.v != 0:
            raise CalcError(f"in {sym.text(e)} the left side is {what(a.d)} and the right side {what(b.d)}")

    def work():
        pairs = [(calc.quick(e[1], tuple(names)), calc.quick(e[2], tuple(names))) for e in eqs]

        def F(v):
            return np.array([f(*v) - g(*v) for f, g in pairs], float)

        def good(v):
            return all(math.isfinite(f(*v)) and abs(f(*v) - g(*v)) <= 1e-8 * (abs(f(*v)) + abs(g(*v)) + 1e-300) for f, g in pairs)
        zero = F(np.zeros(len(names)))
        if np.all(np.isfinite(zero)):               # a linear system is solved in one step
            A = np.array([F(np.eye(len(names))[i]) - zero for i in range(len(names))]).T
            test = np.array([0.37 * (i + 2) for i in range(len(names))])
            if np.all(np.isfinite(A)) and np.allclose(F(test), A @ test + zero, rtol=1e-9, atol=1e-12 * (np.abs(A).max() + np.abs(zero).max())):
                scale = np.abs(A).max(axis=0)
                rows = np.abs(A).max(axis=1)
                if not scale.all() or not rows.all() or np.linalg.cond(A / rows[:, None] / np.abs(A / rows[:, None]).max(axis=0)) > 1e13:
                    raise CalcError("these equations don't fix the unknowns: they repeat or contradict each other")
                return list(np.linalg.solve(A / rows[:, None], -zero / rows))
        from scipy.optimize import root
        rng, seen = np.random.default_rng(1), []
        starts = [np.array([float(point[n].v) for n in names])]
        for _ in range(60):
            starts.append(np.array([rng.uniform(*span[n]) if n in span else (guess[n] * rng.uniform(0.3, 3) if guess.get(n) else
                                    10 ** rng.uniform(-4, 4) * (1 if rng.random() < 0.75 else -1)) for n in names]))
        for s in starts:
            calc.tick()
            size = np.where(s == 0, 1.0, np.abs(s))
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                first = np.abs(F(s))
                first = np.where(np.isfinite(first) & (first > 0), first, 1.0)
                try:
                    r = root(lambda v, size=size, first=first: np.nan_to_num(F(v * size) / first, nan=1e6, posinf=1e6, neginf=-1e6), s / size, method="hybr", tol=1e-13)
                except (ValueError, ArithmeticError):
                    continue
            v = r.x * size
            if good(v) and not any(np.allclose(v, o, rtol=1e-6) for o in seen) and all(
                    min(span[n]) - 1e-9 * abs(min(span[n])) <= x <= max(span[n]) * (1 + 1e-9) for n, x in zip(names, v, strict=True) if n in span):
                seen.append(v)
            if guess and seen or len(seen) >= 6:
                break
        if not seen:
            raise CalcError("I found no solution; give a first guess for each unknown, e.g. solve([...], x = 2 m, y = 1 m)")
        work.more = sorted((list(v) for v in seen), key=lambda v: [round(x, 9) for x in v])
        return work.more[0]
    used = set().union(*(sym.names(e) for e in eqs)) - set(names)
    base, spread = calc.spread(used, work)
    more = getattr(work, "more", None)
    if more and len(more) > 1:
        calc.note(f"{len(more)} solutions found (shown one per line): choose the one that makes sense")
        recs = [{n: Q(_tidy(v), dims[n]) for n, v in zip(names, sol, strict=True)} for sol in more]
        return Rec({n: [r[n] for r in recs] for n in names}, ["  or  "[2 if not i else 0:] + ", ".join(f"{n} = {show(q)}" for n, q in r.items()) for i, r in enumerate(recs)])
    out = {n: Q(_tidy(v) if not s else v, dims[n], None, s) for n, v, s in zip(names, base, spread, strict=True)}
    for n, q in out.items():
        calc.vars.setdefault(n, q)
    return Rec(out)


# ── calculus ──
def _steep(g, p: float, side: int, reach: float) -> float:
    """How fast |g| grows on the way to p: like 1/distance^this. 0 = it doesn't; from 1 on the area under it is infinite."""
    at = []
    for k in range(3, 11):
        h = reach * 10.0 ** -k
        if abs(h) < 1e-13 * max(1.0, abs(p)):
            break
        v = abs(g(p + side * h))
        if not math.isfinite(v):
            return 9.0
        at.append(v)
    if len(at) < 3 or not at[-1] or not at[-3]:
        return 0.0
    return math.log10(at[-1] / at[-3]) / 2


def _breaks(g, a: float, b: float) -> list[float]:
    """The places between a and b where g jumps off to infinity or can't be worked out. An infinite area is an error, not a number."""
    n = 4000
    xs = [a + (b - a) * i / n for i in range(n + 1)]
    ys = [g(x) for x in xs]
    size = [abs(y) if math.isfinite(y) else math.inf for y in ys]
    usual = sorted(size)[n // 2]
    found: list[float] = []
    for i in range(1, n):
        if size[i] < size[i - 1] or size[i] < size[i + 1]:
            continue
        p = xs[i]
        if math.isfinite(size[i]):
            if size[i] < 4 * usual and size[i] < 3 * min(size[max(0, i - 8)], size[min(n, i + 8)]) and ys[i] * ys[i + 1] >= 0 and ys[i] * ys[i - 1] >= 0:
                continue                                     # a gentle hill
            lo, hi = xs[i - 1], xs[i + 1]
            for _ in range(200):                             # climb to the top
                u, v = lo + (hi - lo) / 3, hi - (hi - lo) / 3
                gu, gv = abs(g(u)), abs(g(v))
                if not math.isfinite(gu) or not math.isfinite(gv):
                    p = u if not math.isfinite(gu) else v
                    break
                lo, hi = (u, hi) if gu < gv else (lo, v)
            else:
                p = (lo + hi) / 2
        if not found or p - found[-1] > 1e-9 * (b - a):
            found.append(p)
    reach = (b - a) / n
    for p, sides in [(a, (1,)), (b, (-1,)), *((p, (1, -1)) for p in found)]:
        for side in sides:
            if _steep(g, p, side, reach) > 0.995:
                p = 0.0 if abs(p) < 1e-12 * (b - a) else p
                raise CalcError(f"the function becomes infinite at about {p:.6g}, and the area up to there has no finite value, so this integral doesn't exist"
                                + ("" if p in (a, b) else " (left and right of it don't cancel out: that would only be the Cauchy principal value)"))
    return [p for p in found if a < p < b]


@special("integrate")
def integrate(calc: Calc, args: list):
    if len(args) >= 2 and args[0][0] == "list" or len(args) == 2 and args[1][0] == "name" and isinstance(calc.vars.get(args[1][1]), list):
        ys, xs = calc.ev(args[0]), calc.ev(args[1])             # measured points: trapezium rule
        if isinstance(ys, list) and isinstance(xs, list) and len(ys) == len(xs) >= 2:
            calc.note("points joined by straight lines (trapezium rule)")
            total = None
            for i in range(1, len(xs)):
                part = mul(mul(add(ys[i], ys[i - 1]), add(xs[i], xs[i - 1], -1)), Q(Fraction(1, 2)))
                total = part if total is None else add(total, part)
            return total
    x, lo, hi, _ = _unknown(calc, args, 1)
    if lo is None:
        old = calc.vars.pop(x, None)
        try:
            return Sym(sym.antiderivative(calc.inline(args[0], {x}), x))
        except sym.SymError as e:
            raise CalcError(f"{e}. For a number give the limits: integrate(f, {x}, a, b)") from e
        finally:
            if old is not None:
                calc.vars[x] = old
    f = None
    for k in (0.0, 0.0137, -0.0211, 0.3, -0.25):                 # one point to learn the unit from; not every point will do (sin(x)/x at 0)
        try:
            f = _value_at(calc, args[0], {x: Q(_probe(float(lo.v), float(hi.v)) + (k * (float(hi.v) - float(lo.v)) if k and math.isfinite(float(hi.v) - float(lo.v)) else k), lo.d)})
            break
        except (ArithmeticError, ValueError) as e:
            if isinstance(e, UnitError) or k == -0.25:
                raise

    def work():
        from scipy.integrate import quad
        raw = calc.quick(args[0], (x,))

        def g(t):
            try:
                y = raw(t)
                return math.nan if isinstance(y, complex) else float(y)
            except (ArithmeticError, ValueError):
                return math.nan
        a, b = float(lo.v), float(hi.v)
        cuts = [min(a, b), max(a, b)]
        if a == b:
            work.err = 0.0
            return [0.0]
        near = [c if math.isfinite(c) else s * (abs(next((o for o in cuts if math.isfinite(o)), 0.0)) + 1000.0) for c, s in zip(cuts, (-1, 1))]
        cuts[1:1] = _breaks(g, *near)                             # (an endless range: the part around where things happen)
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            parts = [quad(g, p, q, limit=400, epsabs=0, epsrel=1e-11) for p, q in zip(cuts, cuts[1:])]
        v, err = math.fsum(p[0] for p in parts) * (1 if a < b else -1), math.fsum(p[1] for p in parts)
        bad = [str(m.message) for m in w if "divergent" in str(m.message) or "maximum number" in str(m.message)]
        if not math.isfinite(v) or (bad and err > 1e-6 * abs(v)) or err > 1e-3 * abs(v) and abs(v) > 1e-9:
            raise CalcError("this integral doesn't settle on a value (it may be infinite, or the function has a jump or a pole in between). Split the range there")
        work.err = err
        return [v]
    base, spread = calc.spread(sym.names(calc.inline(args[0], {x})) - {x}, work)
    if work.err > 1e-8 * abs(base[0]) + 1e-14:
        calc.note(f"the integral is good to about {fmt(work.err, 2)} (in base units)")
    v = 0.0 if abs(base[0]) < 10 * work.err and abs(base[0]) < 1e-12 else base[0]
    return Q(_tidy(v) if not spread[0] else v, units.dmul(f.d, lo.d), None, spread[0])


@special("diff")
def diff(calc: Calc, args: list):
    if len(args) < 2:
        raise CalcError("write diff(x^3, x), or diff(x^3, x, 2) for the slope at x = 2")
    x, at = args[1], args[2] if len(args) > 2 else None
    if x[0] == "eq":
        x, at = x[1], x[2]
    x = _name(x, "the second value is the variable: diff(x^3, x)")
    d = sym.derivative(calc.inline(args[0], {x}), x)
    try:
        d = sym.simplify(d)
    except sym.SymError:
        pass
    if at is None:
        return Sym(d)
    return _value_at(calc, d, {x: calc.scalar(calc.ev(at))})


@special("simplify", "expand")
def expand(calc: Calc, args: list):
    return Sym(sym.simplify(calc.inline(args[0])))


@special("factor")
def factor(calc: Calc, args: list):
    node = calc.inline(args[0])
    if not sym.names(node):
        return f_factors(calc, [calc.ev(node)], {})
    return sym.factor(node)


@special("taylor")
def taylor(calc: Calc, args: list):
    x = _name(args[1], "write taylor(sin(x), x, 0, 5)")
    at = calc.scalar(calc.ev(args[2])) if len(args) > 2 else Q(0)
    n = calc.scalar(calc.ev(args[3])).v if len(args) > 3 else 5
    if not isinstance(n, int) or not 0 <= n <= 12:
        raise CalcError("the order must be a whole number up to 12")
    node, out, step = calc.inline(args[0], {x}), sym.ZERO, ("name", x) if at.v == 0 else ("bin", "-", ("name", x), sym.num(at.v))
    for i in range(n + 1):
        c = _value_at(calc, node, {x: at}).v
        c = _tidy(float(c) / math.factorial(i)) if not exact(c) else Fraction(c, math.factorial(i))
        if c:
            power_ = step if i == 1 else ("bin", "^", step, sym.num(i))

            def term(k, i=i, power_=power_):
                return sym.num(k) if i == 0 else power_ if k == 1 else ("bin", "*", sym.num(k), power_)
            out = term(c) if out == sym.ZERO else ("bin", "+", out, term(c)) if c > 0 else ("bin", "-", out, term(-c))
        node = sym.simplify(sym.derivative(node, x)) if i < n else node
        calc.tick()
    return Sym(out)


@special("limit")
def limit(calc: Calc, args: list):
    if len(args) < 2:
        raise CalcError("write limit(sin(x)/x, x, 0)")
    x, at = (args[1][1], args[1][2]) if args[1][0] == "eq" else (args[1], args[2] if len(args) > 2 else None)
    if at is None:
        raise CalcError("write limit(sin(x)/x, x, 0)")
    x, a = _name(x, "write limit(sin(x)/x, x, 0)"), calc.scalar(calc.ev(at))
    f = calc.quick(args[0], (x,))

    def side(s):
        v = [f(s * 2.0 ** k) if math.isinf(a.v) else f(float(a.v) + s * max(1.0, abs(float(a.v))) * 2.0 ** -k) for k in range(6, 22)]
        v = [y for y in v if math.isfinite(y)]
        if len(v) < 6:
            return None
        if abs(v[-1]) > 1e4 * abs(v[0] or 1e-9) and abs(v[-1]) > 1.8 * abs(v[-2]) - 1e-9:
            return math.copysign(math.inf, v[-1])
        t = [list(v)]                              # Richardson: takes out the h, h^2... parts of the error
        for k in range(1, 5):
            t.append([(2 ** k * t[-1][i + 1] - t[-1][i]) / (2 ** k - 1) for i in range(len(t[-1]) - 1)])
        best = min((abs(r[i + 1] - r[i]), r[i + 1]) for r in t for i in range(len(r) - 1))
        return best[1] if best[0] <= 1e-6 * max(1.0, abs(best[1])) else None
    got = [side(math.copysign(1, a.v))] if math.isinf(a.v) else [side(1), side(-1)]
    if None in got and any(g is not None for g in got):
        calc.note("only from one side")
        got = [g for g in got if g is not None]
    if None in got:
        raise CalcError("the limit doesn't settle on a value")
    if len(got) == 2 and got[0] != got[1] and not abs(got[0] - got[1]) <= 1e-6 * max(1.0, abs(got[0])):
        raise CalcError(f"there is no limit: from the right {fmt(got[0])}, from the left {fmt(got[1])}")
    calc.note("the limit was found with numbers close to the point, not by proof")
    v = got[0]
    f_ = Fraction(v).limit_denominator(1000) if math.isfinite(v) else v
    try:
        d = _value_at(calc, args[0], {x: Q(float(a.v) * 1.01 + 0.01 if math.isfinite(a.v) else 100.0, a.d)}).d
    except (CalcError, UnitError):
        d = ()
    return Q(f_ if math.isfinite(v) and abs(float(f_) - v) < 1e-7 * max(1, abs(v)) else v, d)


def _sum_or_product(calc: Calc, args: list, first, step, what_: str):
    if len(args) == 1 or args[1][0] not in ("name", "eq"):
        v = calc.value(calc.ev(args[0])) if len(args) == 1 else [calc.scalar(calc.ev(a)) for a in args]
        if not isinstance(v, list):
            raise CalcError(f"write {what_}([1, 2, 3]) or {what_}(k^2, k, 1, 10)")
        out = first
        for q in _flat(v):
            out = q if out is None else step(out, q)
        return out if out is not None else Q(0)
    x, lo, hi, _ = _unknown(calc, args, 1)
    if lo is None:
        v = calc.value(calc.ev(args[0]))
        raise CalcError(f"write {what_}(k^2, k, 1, 10): the first and the last number are missing")
    if lo.d or hi.d or lo.v != int(lo.v if math.isfinite(lo.v) else 0) or hi.v == math.inf or hi.v != int(hi.v):
        raise CalcError(f"{what_} runs over whole numbers from the first to the last" + (": for an endless sum give a large last number" if hi.v == math.inf else ""))
    a, b = int(lo.v), int(hi.v)
    node, out = calc.inline(args[0], {x}), None
    if b - a > 5000:
        if b - a > 3_000_000:
            raise CalcError("that is too many terms")
        d = _value_at(calc, node, {x: Q(a)}).d
        f = calc.quick(node, (x,))
        if what_ == "sum":
            return Q(math.fsum(f(k) for k in range(a, b + 1)), d)
        raise CalcError("that is too many factors")
    for k in range(a, b + 1):
        if k % 64 == 0:
            calc.tick()
        v = calc.within({x: Q(k)}, lambda: calc.scalar(calc.ev(node)))
        out = v if out is None else step(out, v)
    return out if out is not None else Q(0 if what_ == "sum" else 1)


@special("sum")
def total(calc, args):
    return _sum_or_product(calc, args, None, add, "sum")


@special("product")
def product(calc, args):
    return _sum_or_product(calc, args, None, mul, "product")


@special("table")
def table(calc: Calc, args: list):
    """table(f, x = 0 to 10, 6): values at evenly spaced points."""
    x, lo, hi, rest = _unknown(calc, args, 1)
    if lo is None:
        raise CalcError("write table(x^2, x = 0 to 10, 6)")
    n = int(calc.scalar(calc.ev(rest[0])).v) if rest else 11
    n = max(2, min(n, 201))
    xs = [add(lo, mul(add(hi, lo, -1), Q(Fraction(i, n - 1)))) for i in range(n)]
    for q in xs:
        q.u = hi.u or lo.u
    ys = [calc.within({x: q}, lambda: calc.scalar(calc.ev(args[0]))) for q in xs]
    return Rec({x: xs, "y": ys}, [f"{x} = {show(a)}: {show(b)}" for a, b in list(zip(xs, ys, strict=True))[:40]])


# ── best values ──
def _optimise(calc: Calc, args: list, sign: int):
    word = "minimum" if sign > 0 else "maximum"
    flat, limits = [], []
    for a in args[1:]:
        flat += a[1] if a[0] == "list" else [a]
    span: dict[str, list] = {}
    order: list[str] = []
    loose: list = []
    for a in flat:
        if a[0] == "cmp":
            limits.append(a)
        elif a[0] == "eq" and a[1][0] == "name" and a[2][0] == "range":
            span[a[1][1]] = list(_limits(calc, a[2]))
            order.append(a[1][1])
        elif a[0] == "eq" and a[1][0] == "name" and a[1][1] not in order and not sym.names(a[2]) and a[1][1] not in calc.vars:
            order.append(a[1][1])
            loose.append(("guess", a[1][1], calc.scalar(calc.ev(a[2]))))
        elif a[0] == "eq":
            limits.append(("cmp", "==", a[1], a[2]))
        elif a[0] == "name" and a[1] not in calc.vars:
            order.append(a[1])
        elif a[0] == "range" and order:
            span[order[-1]] = list(_limits(calc, a))
        else:
            loose.append(("value", None, calc.scalar(calc.ev(a))))
    values = [v for k, _, v in loose if k == "value"]
    if len(order) == 1 and len(values) == 2 and order[0] not in span:
        span[order[0]] = values
        values = []
    guess = {n: v for k, n, v in loose if k == "guess"}
    if values and len(values) == len(order):
        guess = dict(zip(order, values, strict=True))
    if not order:
        raise CalcError(f"write {word[:3]}imize(cost, x = 0 to 10) or {word[:3]}imize(cost, x = 0 to 10, y = 0 to 5, x + y <= 8)")
    for n in order:
        if n not in span and n not in guess:
            if limits or len(order) > 1:
                span[n] = [Q(0), Q(1e4)] if limits else [Q(-1e3), Q(1e3)]
                calc.note(f"no range was given for {n}: looked between {fmt(float(span[n][0].v))} and {fmt(float(span[n][1].v))}")
            else:
                raise CalcError(f"give a range for {n}: {n} = 0 to 10 (with its unit)")
    dims = {n: (span[n][1] if n in span else guess[n]).d for n in order}
    mid = {n: Q(_probe(float(span[n][0].v), float(span[n][1].v)) if n in span else float(guess[n].v), dims[n]) for n in order}
    goal = _value_at(calc, args[0], mid)
    rules = []
    for c in limits:
        a, b = _value_at(calc, c[2], mid), _value_at(calc, c[3], mid)
        if a.d != b.d and a.v != 0 and b.v != 0:
            raise CalcError(f"in the condition {sym.text(c)} the units don't match ({what(a.d)} and {what(b.d)})")
        rules.append((c[1], calc.quick(c[2], tuple(order)), calc.quick(c[3], tuple(order)), sym.text(c)))
    f0 = calc.quick(args[0], tuple(order))

    def f(v):
        y = sign * f0(*v)
        return y if math.isfinite(y) else 1e300

    def broken(v):
        worst = 0.0
        for op, a, b, _ in rules:
            x, y = a(*v), b(*v)
            size = abs(x) + abs(y) + 1e-300
            miss = abs(x - y) if op == "==" else x - y if op in ("<", "<=") else y - x
            worst = max(worst, miss / size if math.isfinite(miss) else 1.0)
        return worst
    import numpy as np
    from scipy.optimize import differential_evolution, minimize, minimize_scalar
    if len(order) == 1 and not rules:
        n = order[0]
        if n in span:
            a, b = sorted(float(v.v) for v in span[n])
            xs = [a + (b - a) * i / 400 for i in range(401)]
            i = min(range(401), key=lambda k: f([xs[k]]))
            r = minimize_scalar(lambda t: f([t]), bounds=(xs[max(0, i - 1)], xs[min(400, i + 1)]), method="bounded", options={"xatol": 1e-12 * max(abs(a), abs(b))})
            best = min([float(r.x), xs[i]], key=lambda t: f([t]))
            # the bottom of a smooth curve is flat: its place is sharper where the slope is zero
            h = (b - a) * 1e-5
            if a + 2 * h < best < b - 2 * h:
                for _ in range(3):
                    up, down, here = f([best + h]), f([best - h]), f([best])
                    bend = up - 2 * here + down
                    step = h * (up - down) / (2 * bend) if bend > 0 else 0.0
                    if abs(step) < h and f([best - step]) <= here + 1e-12 * abs(here):
                        best -= step
            at_edge = best - a < 1e-7 * (b - a) or b - best < 1e-7 * (b - a)
            if at_edge:
                best = a if best - a < b - best else b
                calc.note(f"the {word} lies at the edge of the range for {n}: outside it there may be a better one")
        else:
            r = minimize(lambda v: f(v), [float(guess[n].v)], method="Nelder-Mead", options={"xatol": 1e-12, "fatol": 1e-14, "maxiter": 5000})
            best = float(r.x[0])
        found = [best]
    else:
        lo = np.array([float(min(span[n], key=lambda q: q.v).v) if n in span else -abs(float(guess[n].v)) * 100 - 1 for n in order])
        hi = np.array([float(max(span[n], key=lambda q: q.v).v) if n in span else abs(float(guess[n].v)) * 100 + 1 for n in order])
        width = np.where(hi > lo, hi - lo, 1.0)
        rng = np.random.default_rng(1)
        ref = [abs(f(lo + width * rng.random(len(order)))) for _ in range(30)]
        ref = float(np.median([r for r in ref if r < 1e299] or [1.0])) or 1.0

        def wide(u):
            v = lo + width * u
            return f(v) / ref + 1e3 * max(0.0, broken(v) - 1e-9)
        cons = [{"type": "eq" if op == "==" else "ineq", "fun": (lambda u, a=a, b=b, op=op: _gap(op, a, b, lo + width * u, ref_of))} for op, a, b, _ in rules
                for ref_of in [abs(a(*(lo + width * 0.5))) + abs(b(*(lo + width * 0.5))) or 1.0]]
        de = differential_evolution(wide, [(0, 1)] * len(order), seed=1, maxiter=250 if len(order) < 6 else 120, popsize=12, tol=1e-10, polish=False)
        calc.tick()
        starts = [de.x, *(rng.random(len(order)) for _ in range(12))]
        if guess:
            starts.insert(0, np.clip((np.array([float(mid[n].v) for n in order]) - lo) / width, 0, 1))
        best = None
        for s in starts:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                r = minimize(lambda u: f(lo + width * u) / ref, s, method="SLSQP", bounds=[(0, 1)] * len(order), constraints=cons, options={"ftol": 1e-15, "maxiter": 500})
            for u in (r.x, s):
                v = lo + width * np.clip(u, 0, 1)
                if broken(v) <= 1e-7 and (best is None or f(v) < f(best)):
                    best = v
            calc.tick()
        if best is None:
            raise CalcError("no point in these ranges meets all the conditions")
        found = [float(v) for v in best]
        for n, v, a, b in zip(order, found, lo, hi, strict=True):
            if min(v - a, b - v) < 1e-7 * (b - a):
                calc.note(f"{n} ended at the edge of its range")
        used = [t for op, a, b, t in rules if op != "==" and abs(a(*found) - b(*found)) < 1e-6 * (abs(a(*found)) + abs(b(*found)))]
        if used:
            calc.note(f"what holds it back: {'; '.join(used)}")
    near = {n: Q(_near(v), dims[n], (span[n][1] if n in span else guess[n]).u) for n, v in zip(order, found, strict=True)}
    value = _value_at(calc, args[0], near)
    value.u = value.u or goal.u
    if len(order) > 1:
        calc.note("found by a search over the whole range and refined; not a proof that nothing is better")
    return Rec({"value": value, **near}, [f"{word} {show(value)} at " + ", ".join(f"{n} = {show(q)}" for n, q in near.items())], value)


def _gap(op, a, b, v, size):
    d = (a(*v) - b(*v)) / size
    return d if op == "==" else -d if op in ("<", "<=") else d


def _near(x: float):
    f = Fraction(x).limit_denominator(1000)
    return f if abs(float(f) - x) < 2e-8 * max(1e-3, abs(x)) else x


@special("minimize")
def minimise(calc, args):
    return _optimise(calc, args, 1)


@special("maximize")
def maximise(calc, args):
    return _optimise(calc, args, -1)


# ── differential equations ──
@special("ode")
def ode(calc: Calc, args: list):
    """ode(x'' = -k/m*x, x(0) = 0.1 m, x'(0) = 0 m/s, t = 0 s to 10 s [, until(x = 0)])"""
    example = "write it like ode(x'' = -9.81 m/s^2, x(0) = 10 m, x'(0) = 0 m/s, t = 0 s to 1 s)"
    flat = []
    for a in args:
        flat += a[1] if a[0] == "list" else [a]
    rules, starts, t, span, stop = [], {}, None, None, None
    for a in flat:
        if a[0] == "call" and a[1] in ("until", "stop") and len(a[2]) == 1:
            stop = a[2][0]
        elif a[0] != "eq":
            raise CalcError(example)
        elif a[2][0] == "range":
            t, span = _name(a[1], example), _limits(calc, a[2])
        elif a[1][0] == "call" and len(a[1][2]) == 1 and a[1][1] not in calc.funcs and a[1][1] not in PLAIN:
            starts[a[1][1]] = calc.scalar(calc.ev(a[2]))
        else:
            rules.append(a)
    if not rules or span is None:
        raise CalcError(example)
    order: dict[str, int] = {}
    for r in rules:
        for n in sym.names(r):
            if n.endswith("'"):
                order[n.rstrip("'")] = max(order.get(n.rstrip("'"), 0), len(n) - len(n.rstrip("'")))
    order = {x: k for x, k in order.items() if x != t}
    if len(order) != len(rules):
        raise CalcError(f"{len(rules)} equation(s) for {len(order)} function(s) ({', '.join(order) or 'none: write derivatives with a dash, x-dash = ' + chr(39)}); {example}")
    state = [x + "'" * k for x, n in order.items() for k in range(n)]
    missing = [s for s in state if s not in starts]
    if missing:
        raise CalcError("the starting value is missing for " + ", ".join(f"{s}(0)" for s in missing))
    td = span[1].d
    for x, n in order.items():                    # a plain 0 takes the unit the others give it
        ref = next((units.dmul(starts[x + "'" * k].d, units.dpow(td, k)) for k in range(n) if starts[x + "'" * k].v != 0 or starts[x + "'" * k].d), ())
        for k in range(n):
            s, d = x + "'" * k, units.dmul(ref, units.dpow(td, k), -1)
            if starts[s].v == 0 and not starts[s].d:
                starts[s] = Q(0, d)
            elif starts[s].d != d:
                raise CalcError(f"{s}(0) is {what(starts[s].d)}, but {x} and {t} ask for {what(d)}")
    tops = [x + "'" * n for x, n in order.items()]
    free = (t, *state)
    here = {t: span[0], **{s: starts[s] for s in state}}
    hidden = {n: calc.vars.pop(n) for n in [*free, *tops] if n in calc.vars}
    try:
        right = []
        for r in rules:
            left = r[1]
            if left[0] == "name" and left[1] in tops and not sym.names(r[2]) & set(tops):
                top = left[1]
                base = top.rstrip("'")
                n = len(top) - len(base)
                want = units.dmul(starts[base].d, units.dpow(td, n), -1)
                for nudge in (0.0, 1e-3, 0.7318):
                    try:
                        got = _value_at(calc, r[2], {k: Q(float(v.v) + nudge * (abs(float(v.v)) or 1), v.d) for k, v in here.items()})
                        break
                    except UnitError as e:
                        if nudge > 0.5 or ("division by zero" not in str(e) and "no (finite)" not in str(e)):
                            raise
                if got.d != want and got.v != 0:
                    raise CalcError(f"{top} should be {what(want)}, but its right side is {what(got.d)}")
                right.append((top, r[2], None))
            else:                                 # m*x'' + c*x' + k*x = 0: the highest derivative is worked out
                top = next((n for n in tops if n in sym.names(r) and n not in [q[0] for q in right]), None)
                if top is None:
                    raise CalcError(example)
                base = top.rstrip("'")
                want = units.dmul(starts[base].d, units.dpow(td, len(top) - len(base)), -1)
                probe = {**here, **{n: Q(0.7, units.dmul(starts[n.rstrip(chr(39))].d, units.dpow(td, order[n.rstrip(chr(39))]), -1)) for n in tops}, top: Q(1.0, want)}
                a, b = _value_at(calc, r[1], probe), _value_at(calc, r[2], probe)
                if a.d != b.d and a.v != 0 and b.v != 0:
                    raise CalcError(f"the two sides of {sym.text(r)} don't match: {what(a.d)} and {what(b.d)}")
                right.append((top, r[1], r[2]))
        right.sort(key=lambda q: tops.index(q[0]))

        def work(full=False):
            import numpy as np
            from scipy.integrate import solve_ivp
            fs = []
            for top, a, b in right:
                if b is None:
                    fs.append(calc.quick(a, free))
                else:
                    if any(n != top and n in sym.names(a) | sym.names(b) for n in tops):
                        raise CalcError("give each equation with only one highest derivative in it")
                    g, h = calc.quick(a, (*free, top)), calc.quick(b, (*free, top))

                    def f(*v, g=g, h=h):
                        r0, r1 = g(*v, 0.0) - h(*v, 0.0), g(*v, 1.0) - h(*v, 1.0)
                        return -r0 / (r1 - r0)
                    fs.append(f)

            def rhs(time_, y):
                tops_now = iter(f(time_, *y) for f in fs)
                out, i = [], 0
                for n in order.values():
                    out += [*y[i + 1:i + n], next(tops_now)]
                    i += n
                return out
            y0 = [float(starts[s].v) for s in state]
            a, b = float(span[0].v), float(span[1].v)
            events = None
            if stop is not None:
                e = _equation(calc, stop)
                p, q = calc.quick(e[1], free), calc.quick(e[2], free)

                def hit(time_, y):
                    return p(time_, *y) - q(time_, *y)
                hit.terminal = True
                began = hit(a, y0)
                hit.direction = -1 if began > 0 else 1 if began < 0 else 0
                events = hit
            size = np.array([max(abs(v), 1e-3 * abs(b - a) * max([abs(u) for u in y0] or [0]), 1e-9) for v in y0])
            sol = solve_ivp(rhs, (a, b), y0, method="LSODA", rtol=1e-9, atol=1e-11 * size, events=events, dense_output=True, max_step=abs(b - a) / 50)
            if not sol.success or not np.all(np.isfinite(sol.y)):
                raise CalcError(f"the solution can't be followed past {t} = {fmt(float(sol.t[-1]))} (it blows up, or the equation is badly scaled)")
            if full:
                other = solve_ivp(rhs, (a, float(sol.t[-1])), y0, method="DOP853", rtol=1e-8, atol=1e-10 * size, max_step=abs(b - a) / 20) if sol.nfev < 20000 else None
                return sol, other
            return [float(sol.t[-1]), *(float(v) for v in sol.y[:, -1])]
        sol, other = work(True)
        used = set().union(*(sym.names(r) for r in rules)) - set(free) - set(tops)
        for s in [*starts.values(), *span]:
            if s.src:
                calc.note("the uncertainty of the starting values isn't carried through the differential equation")
        base, spread = calc.spread(used, work)
    finally:
        calc.vars.update(hidden)
    import numpy as np
    if stop is not None and not len(sol.t_events[0]):
        calc.note(f"the stop condition was never met before {t} = {show(span[1])}")
    ends = [Q(v, d, u, s) for v, d, u, s in zip(base, [td, *(starts[s].d for s in state)], [span[1].u or span[0].u, *(starts[s].u for s in state)], spread, strict=True)]
    grid = np.linspace(sol.t[0], sol.t[-1], 401)
    ys = sol.sol(grid)
    for i, row in enumerate(ys):                  # 3e-16 m left over from rounding is zero
        top = float(np.max(np.abs(row))) or 1.0
        row[np.abs(row) < 1e-12 * top] = 0.0
        if abs(float(ends[i + 1].v)) < 1e-12 * top:
            ends[i + 1] = Q(0, ends[i + 1].d, ends[i + 1].u, ends[i + 1].src)
    fields, lines = {f"{t}_end": ends[0]}, []
    if stop is not None and len(sol.t_events[0]):
        lines.append(f"stops at {t} = {show(ends[0])}")
    hidden_lists = {t: [Q(float(v), td, ends[0].u) for v in grid]}
    for i, s in enumerate(state):
        e = ends[i + 1]
        name = s.replace("'", "_dot") if "'" in s else s
        top, low = int(np.argmax(ys[i])), int(np.argmin(ys[i]))
        hidden_lists[name] = hidden_lists[s] = [Q(float(v), e.d, e.u) for v in ys[i]]
        fields.update({f"{name}_end": e, f"{name}_max": _peak(sol, i, grid, top, e, 1), f"{name}_min": _peak(sol, i, grid, low, e, -1)})
        lines.append(f"{s}: at the end {show(e)}; highest {show(fields[name + '_max'])} at {t} = {show(Q(float(grid[top]), td, ends[0].u), 4)}, "
                     f"lowest {show(fields[name + '_min'])} at {t} = {show(Q(float(grid[low]), td, ends[0].u), 4)}")
    rows = [f"{t} = {show(Q(float(grid[k]), td, ends[0].u), 4)}: " + ", ".join(f"{s} = {show(Q(float(ys[i][k]), starts[s].d, starts[s].u), 5)}" for i, s in enumerate(state))
            for k in range(0, 401, 50)]
    if other is not None and other.success:
        gap = max(abs(a - b) / (np.max(np.abs(row)) or 1) for a, b, row in zip(other.y[:, -1], sol.y[:, -1], ys, strict=True))
        lines.append(f"check: a second method (Dormand-Prince) gives the same end values to {fmt(max(gap, 1e-12) * 100, 2)}%" if gap < 1e-3 else
                     f"CHECK: a second method differs by {fmt(gap * 100, 2)}%: the problem is sensitive, don't trust the later digits")
    return Rec(fields, [*lines, *rows, f"(use NAME.{state[0].replace(chr(39), '_dot')}_end, ..._max, ..._min, NAME.{t}_end, or the lists NAME.{t} and NAME.{state[0]})"], None, hidden_lists)


def _peak(sol, i, grid, k, like: Q, sign):
    if 0 < k < len(grid) - 1:
        from scipy.optimize import minimize_scalar
        r = minimize_scalar(lambda x: -sign * float(sol.sol(x)[i]), bounds=(grid[k - 1], grid[k + 1]), method="bounded", options={"xatol": 1e-10 * abs(grid[-1] - grid[0])})
        return Q(-sign * float(r.fun), like.d, like.u)
    v = float(sol.sol(grid[k])[i])
    return Q(0 if like.v == 0 and k == len(grid) - 1 else v, like.d, like.u)


# ── numbers and lists ──
def _flat(v) -> list:
    return [x for y in v for x in _flat(y)] if isinstance(v, list) else [v]


def _list(calc: Calc, args: list, why: str = "a list of numbers is needed, like [1, 2, 3]") -> list[Q]:
    v = args[0] if len(args) == 1 and isinstance(args[0], list) else list(args)
    out = _flat(v)
    if not out or not all(isinstance(q, Q) for q in out):
        raise CalcError(why)
    d = next((q.d for q in out if q.d), ())
    for q in out:
        if q.d != d and q.v != 0:
            raise CalcError(f"the list mixes {what(d)} with {what(q.d)}")
        if isinstance(q.v, complex):
            raise CalcError("this doesn't work with complex numbers")
    return out


def _floats(calc, v) -> tuple[list[float], tuple, object, str]:
    qs = _list(calc, [v] if isinstance(v, list) else v)
    d = next((q.d for q in qs if q.d), ())
    return [float(q.v) for q in qs], d, next((q.u for q in qs if q.u), None), qs[0].point


def _whole(calc, q, name: str, most: int = 10 ** 18) -> int:
    q = calc.scalar(q)
    if q.d or not exact(q.v) or Fraction(q.v).denominator != 1:
        raise CalcError(f"{name} needs whole numbers")
    if abs(q.v) > most:
        raise CalcError(f"that is too large for {name} here")
    return int(q.v)


@function("sqrt")
def f_sqrt(calc, a, k):
    def one(q):
        q = calc.scalar(q)
        if isinstance(q.v, complex):
            import cmath
            return Q(cmath.sqrt(q.v), units.dpow(q.d, Fraction(1, 2)))
        if q.v < 0:
            calc.note("the square root of a negative number is imaginary (j)")
            return _imag_root(q)
        return power(q, Q(Fraction(1, 2)))
    return calc._each(one, a[0])


@function("cbrt")
def f_cbrt(calc, a, k):
    return calc._each(lambda q: power(q, Q(Fraction(1, 3))), a[0])


@function("abs")
def f_abs(calc, a, k):
    return calc._each(lambda q: Q(abs(q.v), q.d, q.u, q.src, q.point) if isinstance(q.v, complex) or q.v >= 0 else neg(q), a[0])


def _part(f):
    return lambda calc, a, k: calc._each(lambda q: Q(f(complex(q.v)), q.d, q.u), a[0])


function("re", "real")(_part(lambda z: z.real))
function("im", "imag")(_part(lambda z: z.imag))
function("conj")(_part(lambda z: z.conjugate()))


@function("arg", "phase")
def f_arg(calc, a, k):
    import cmath
    return calc._each(lambda q: Q(cmath.phase(complex(q.v)), (), units.U(units.PI / 180, (), "deg", plain=("deg",))), a[0])


@function("atan2")
def f_atan2(calc, a, k):
    y, x = (calc.scalar(v) for v in a)
    if y.d != x.d:
        raise CalcError("atan2 needs two quantities of the same kind")
    return Q(math.atan2(float(y.v), float(x.v)), (), units.U(units.PI / 180, (), "deg", plain=("deg",)))


@function("hypot")
def f_hypot(calc, a, k):
    t = None
    for q in _list(calc, a):
        t = mul(q, q) if t is None else add(t, mul(q, q))
    return power(t, Q(Fraction(1, 2)))


@function("exp10")
def f_exp10(calc, a, k):
    return calc._each(lambda q: power(Q(10), q), a[0])


def _rounder(kind):
    def go(calc, a, k):
        n = _whole(calc, a[1], "round", 30) if len(a) > 1 else 0

        def one(q):
            if q.d and q.u is None or q.point:
                raise CalcError(f"say in which unit to {kind}: {kind}(x / (1 mm)) * 1 mm")
            f = q.u.f if q.d else Fraction(1)
            v = (Fraction(q.v) if exact(q.v) else Fraction(float(q.v))) / f * 10 ** n
            if kind != "round" and abs(v - round(v)) < Fraction(1, 10 ** 9):       # 3.0000000001 is 3, not the next one up
                v = Fraction(round(v))
            v = {"floor": math.floor, "ceil": math.ceil, "trunc": math.trunc, "round": lambda z: math.floor(z + Fraction(1, 2)) if z >= 0 else -math.floor(-z + Fraction(1, 2))}[kind](v)
            return Q(Fraction(v, 1) / 10 ** n * f, q.d, q.u)
        return calc._each(one, a[0])
    return go


for _k in ("floor", "ceil", "round", "trunc"):
    function(_k)(_rounder(_k))


@function("sign")
def f_sign(calc, a, k):
    return calc._each(lambda q: Q((q.v > 0) - (q.v < 0)), a[0])


@function("step")
def f_step(calc, a, k):
    return calc._each(lambda q: Q(int(q.v >= 0)), a[0])


@function("mod")
def f_mod(calc, a, k):
    x, y = (calc.scalar(v) for v in a)
    if x.d != y.d:
        raise CalcError("mod needs two quantities of the same kind")
    return Q(x.v % y.v if exact(x.v) and exact(y.v) else float(x.v) % float(y.v), x.d, x.u)


@special("if")
def f_if(calc, args):
    if len(args) != 3:
        raise CalcError("write if(x > 2, a, b)")
    return calc.ev(args[1]) if calc.scalar(calc.ev(args[0])).v else calc.ev(args[2])


@special("same")
def f_same(calc, args):
    """Two expressions: are they equal? With letters: tried at many points."""
    a, b = calc.inline(args[0]), calc.inline(args[1])
    free = sorted((sym.names(a) | sym.names(b)) - set(calc.vars) - set(CONSTANT_NAMES))
    if not free:
        return Q(units.same(calc.scalar(calc.ev(a)), calc.scalar(calc.ev(b)), 1e-6))
    import random
    r, f, g, hits = random.Random(3), calc.quick(a, tuple(free)), calc.quick(b, tuple(free)), 0
    for _ in range(60):
        v = [r.uniform(0.1, 4) for _ in free]
        x, y = f(*v), g(*v)
        if math.isfinite(x) and math.isfinite(y):
            hits += 1
            if abs(x - y) > 1e-7 * (abs(x) + abs(y) + 1e-9):
                calc.note("different at " + ", ".join(f"{n} = {fmt(z)}" for n, z in zip(free, v, strict=True)) + f": {fmt(x)} and {fmt(y)}")
                return Q(False)
    if hits < 5:
        raise CalcError("they can't be compared: no point where both have a value")
    calc.note(f"equal at {hits} random points (strong evidence, not a proof)")
    return Q(True)


@function("factorial")
def f_factorial(calc, a, k):
    q = calc.scalar(a[0])
    if exact(q.v) and Fraction(q.v).denominator != 1:
        return Q(math.gamma(float(q.v) + 1))
    n = _whole(calc, q, "factorial", 20000)
    if n < 0:
        raise CalcError("there is no factorial of a negative number")
    return Q(math.factorial(n))


@function("ncr")
def f_ncr(calc, a, k):
    return Q(math.comb(_whole(calc, a[0], "ncr", 10 ** 5), _whole(calc, a[1], "ncr", 10 ** 5)))


@function("npr")
def f_npr(calc, a, k):
    return Q(math.perm(_whole(calc, a[0], "npr", 10 ** 4), _whole(calc, a[1], "npr", 10 ** 4)))


@function("gcd")
def f_gcd(calc, a, k):
    return Q(math.gcd(*(_whole(calc, q, "gcd", 10 ** 400) for q in _flat(a))))


@function("lcm")
def f_lcm(calc, a, k):
    return Q(math.lcm(*(_whole(calc, q, "lcm", 10 ** 100) for q in _flat(a))))


@function("powmod")
def f_powmod(calc, a, k):
    if len(a) != 3:
        raise CalcError("write powmod(base, exponent, modulus) with 3 whole numbers")
    base, exp, mod = (_whole(calc, q, "powmod", 10 ** 400) for q in a)
    if mod <= 0:
        raise CalcError("powmod modulus must be a positive whole number")
    return Q(pow(base, exp, mod))


def _isprime(n: int) -> bool:
    if n < 2:
        return False
    for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41):
        if n % p == 0:
            return n == p
    d, s = n - 1, 0
    while d % 2 == 0:
        d, s = d // 2, s + 1
    for a in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41):          # certain up to 3.3e24
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(s - 1):
            x = x * x % n
            if x == n - 1:
                break
        else:
            return False
    return True


@function("isprime")
def f_isprime(calc, a, k):
    return Q(_isprime(_whole(calc, a[0], "isprime", 3 * 10 ** 24)))


def _split(calc, n: int) -> list[int]:
    if n == 1:
        return []
    if _isprime(n):
        return [n]
    for p in range(2, 2000):
        if n % p == 0:
            return [p, *_split(calc, n // p)]
    c = 1
    while True:                                    # Pollard's rho
        x = y = 2
        d, i = 1, 0
        while d == 1:
            x = (x * x + c) % n
            y = (y * y + c) % n
            y = (y * y + c) % n
            d = math.gcd(abs(x - y), n)
            i += 1
            if i % 4096 == 0:
                calc.tick()
        if d != n:
            return _split(calc, d) + _split(calc, n // d)
        c += 1


@function("factors")
def f_factors(calc, a, k):
    n = _whole(calc, a[0], "factors", 10 ** 24)
    if n < 2:
        raise CalcError("factors needs a whole number above 1")
    p = sorted(_split(calc, n))
    return " * ".join(f"{q}^{p.count(q)}" if p.count(q) > 1 else str(q) for q in dict.fromkeys(p))


@function("divisors")
def f_divisors(calc, a, k):
    n = _whole(calc, a[0], "divisors", 10 ** 14)
    p = _split(calc, abs(n)) if abs(n) > 1 else []
    out = {1}
    for q in p:
        out |= {d * q for d in out}
    return [Q(d) for d in sorted(out)]


def _extreme(pick):
    def go(calc, a, k):
        qs = _list(calc, a)
        return pick(qs, key=lambda q: float(q.v))
    return go


function("max")(_extreme(max))
function("min")(_extreme(min))
function("len")(lambda calc, a, k: Q(len(a[0]) if isinstance(a[0], list) else len(a)))
function("sort")(lambda calc, a, k: sorted(_list(calc, a), key=lambda q: float(q.v)))
function("first")(lambda calc, a, k: a[0][0])
function("last")(lambda calc, a, k: a[0][-1])
function("times")(lambda calc, a, k: broadcast(mul, a[0], a[1]))


@function("cumsum")
def f_cumsum(calc, a, k):
    out: list[Q] = []
    for q in _list(calc, a):
        out.append(add(out[-1], q) if out else q)
    return out


@function("linspace")
def f_linspace(calc, a, k):
    lo, hi, n = calc.scalar(a[0]), calc.scalar(a[1]), _whole(calc, a[2], "linspace", 1000)
    return [add(lo, mul(add(hi, lo, -1), Q(Fraction(i, max(1, n - 1))))) for i in range(n)]


@function("interp")
def f_interp(calc, a, k):
    """interp(x, [x values], [y values]): straight line between the neighbours."""
    if len(a) != 3 or not isinstance(a[1], list):
        raise CalcError("write interp(2.5, [1, 2, 3], [10, 20, 40]): the point, the x values, the y values")
    x, xs, ys = calc.scalar(a[0]), _list(calc, [a[1]]), _list(calc, [a[2]])
    if len(xs) != len(ys):
        raise CalcError("interp needs as many y values as x values")
    if x.d != next((q.d for q in xs if q.d), ()):
        raise CalcError(f"interp: the point is {what(x.d)}, the list isn't")
    p = sorted(zip(xs, ys, strict=True), key=lambda t: float(t[0].v))
    if not float(p[0][0].v) <= float(x.v) <= float(p[-1][0].v):
        raise CalcError(f"{show(x)} is outside the table ({show(p[0][0])} to {show(p[-1][0])}): I don't extend a table beyond its ends")
    for (x0, y0), (x1, y1) in zip(p, p[1:], strict=False):
        if float(x0.v) <= float(x.v) <= float(x1.v):
            if x0.v == x1.v:
                return y0
            out = add(y0, mul(add(y1, y0, -1), div(add(x, x0, -1), add(x1, x0, -1))))
            out.u = y0.u
            return out
    return p[-1][1]


# ── matrices ──
def _numbers(calc, m, name: str):
    """A list or matrix as a numpy array, with its one common dimension."""
    import numpy as np
    qs = _flat(m)
    if not qs or not all(isinstance(q, Q) for q in qs):
        raise CalcError(f"{name} needs numbers in square brackets: [[1, 2], [3, 4]]")
    d = next((q.d for q in qs if q.d), ())
    if any(q.d != d and q.v != 0 for q in qs):
        raise CalcError(f"{name}: all numbers must have the same unit (for equations with different units use solve([...], [...]))")
    if matrix(m) and len({len(r) if isinstance(r, list) else -1 for r in m}) != 1:
        raise CalcError("the rows of the matrix have different lengths")
    kind = complex if any(isinstance(q.v, complex) for q in qs) else float
    out = np.array([[kind(q.v) for q in r] for r in m] if matrix(m) else [kind(q.v) for q in m])
    if out.size > 40000:
        raise CalcError("that matrix is too large here")
    return out, d


def _back(a, d=()):
    if getattr(a, "ndim", 0) == 0:
        v = complex(a) if isinstance(a, complex) or getattr(a, "dtype", None) is not None and a.dtype.kind == "c" else float(a)
        return Q(v if isinstance(v, complex) and v.imag else _tidy(v.real), d)
    return [_back(x, d) for x in a]


def _square(calc, a, name):
    m, d = _numbers(calc, a[0], name)
    if m.ndim != 2 or m.shape[0] != m.shape[1]:
        raise CalcError(f"{name} needs a square matrix like [[1, 2], [3, 4]]")
    return m, d


@function("det")
def f_det(calc, a, k):
    m, d = _square(calc, a, "det")
    if len(m) <= 8 and all(isinstance(q, Q) and exact(q.v) for q in _flat(a[0])):         # exact, by fractions
        r, out = [[Fraction(q.v) for q in row] for row in a[0]], Fraction(1)
        for c in range(len(r)):
            p = next((i for i in range(c, len(r)) if r[i][c]), None)
            if p is None:
                return Q(0, units.dpow(d, len(r)))
            if p != c:
                r[c], r[p], out = r[p], r[c], -out
            out *= r[c][c]
            for i in range(c + 1, len(r)):
                f = r[i][c] / r[c][c]
                r[i] = [x - f * y for x, y in zip(r[i], r[c], strict=True)]
        return Q(out, units.dpow(d, len(r)))
    import numpy as np
    return _back(np.linalg.det(m), units.dpow(d, len(m)))


def _cond(calc, m):
    import numpy as np
    c = np.linalg.cond(m)
    if c > 1e14:
        raise CalcError("the matrix is singular: its rows depend on each other, so there is no single answer")
    if c > 1e8:
        calc.note(f"the matrix is badly conditioned ({fmt(float(c), 2)}): about {int(math.log10(c))} digits of the inputs are lost in the result")


@function("inv")
def f_inv(calc, a, k):
    import numpy as np
    if isinstance(a[0], Q):
        return div(Q(1), a[0])
    m, d = _square(calc, a, "inv")
    _cond(calc, m)
    return _back(np.linalg.inv(m), units.dpow(d, -1))


@function("linsolve")
def f_linsolve(calc, a, k):
    """linsolve(A, b): x with A x = b"""
    import numpy as np
    m, d = _square(calc, a, "linsolve")
    b, e = _numbers(calc, a[1], "linsolve")
    _cond(calc, m)
    x = np.linalg.solve(m, b)
    if not np.allclose(m @ x, b, rtol=1e-6, atol=1e-9 * (np.abs(b).max() or 1)):
        raise CalcError("the solution doesn't satisfy the equations: the matrix is nearly singular")
    return _back(x, units.dmul(e, d, -1))


@function("matmul", "dot")
def f_matmul(calc, a, k):
    x, y = a[0], a[1]
    if not isinstance(x, list) or not isinstance(y, list):
        raise CalcError("@ multiplies matrices or vectors in square brackets")
    left, right = x if matrix(x) else [x], y if matrix(y) else [[q] for q in y]
    if len(left[0]) != len(right):
        raise CalcError(f"these don't fit together: {len(left)}x{len(left[0])} and {len(right)}x{len(right[0])}")
    if len(left) * len(right) * len(right[0]) > 30000:
        raise CalcError("that product is too large here")
    out = []
    for r in left:
        row = []
        for c in range(len(right[0])):
            t = None
            for i, q in enumerate(r):
                p = mul(q, right[i][c])
                t = p if t is None else add(t, p)
            row.append(t)
        out.append(row)
    if not matrix(x) and not matrix(y):
        return out[0][0]
    return out[0] if not matrix(x) else [r[0] for r in out] if not matrix(y) else out


@function("cross")
def f_cross(calc, a, k):
    (a1, a2, a3), (b1, b2, b3) = a[0], a[1]
    return [add(mul(a2, b3), mul(a3, b2), -1), add(mul(a3, b1), mul(a1, b3), -1), add(mul(a1, b2), mul(a2, b1), -1)]


@function("transpose")
def f_transpose(calc, a, k):
    return [list(r) for r in zip(*a[0], strict=True)] if matrix(a[0]) else [[q] for q in a[0]]


@function("trace")
def f_trace(calc, a, k):
    t = None
    for i, r in enumerate(a[0]):
        t = r[i] if t is None else add(t, r[i])
    return t


@function("identity")
def f_identity(calc, a, k):
    n = _whole(calc, a[0], "identity", 100)
    return [[Q(int(i == j)) for j in range(n)] for i in range(n)]


@function("rank")
def f_rank(calc, a, k):
    import numpy as np
    return Q(int(np.linalg.matrix_rank(_numbers(calc, a[0], "rank")[0])))


@function("norm")
def f_norm(calc, a, k):
    return f_hypot(calc, [_flat(a[0])], k)


@function("eig")
def f_eig(calc, a, k):
    import numpy as np
    m, d = _square(calc, a, "eig")
    even = np.allclose(m, m.T.conj())
    w, v = np.linalg.eigh(m) if even else np.linalg.eig(m)
    order = np.argsort(w.real)
    w, v = w[order], v[:, order]
    if m.dtype.kind != "c" and np.allclose(w.imag, 0, atol=1e-10 * (np.abs(w).max() or 1)):
        w, v = w.real, v.real if np.allclose(v.imag, 0) else v
    return Rec({"values": _back(w, d), "vectors": [_back(v[:, i]) for i in range(len(w))]},
               ["eigenvalues " + shown(_back(w, d)), *(f"  for {show(_back(w[i], d))}: vector {shown(_back(v[:, i]), 5)}" for i in range(min(len(w), 8)))])


# ── statistics ──
@function("mean")
def f_mean(calc, a, k):
    qs = _list(calc, a)
    if qs[0].point:
        return Q(math.fsum(float(q.v) for q in qs) / len(qs), qs[0].d, qs[0].u, None, qs[0].point)
    t = qs[0]
    for q in qs[1:]:
        t = add(t, q)
    out = div(t, Q(len(qs)))
    out.u = qs[0].u
    return out


@function("median")
def f_median(calc, a, k):
    qs = sorted(_list(calc, a), key=lambda q: float(q.v))
    n = len(qs)
    return qs[n // 2] if n % 2 else f_mean(calc, [qs[n // 2 - 1:n // 2 + 1]], k)


def _spread_of(ddof, square=False, over=False):
    def go(calc, a, k):
        x, d, u, _ = _floats(calc, a if len(a) > 1 else a[0])
        if len(x) < 2:
            raise CalcError("at least two values are needed to see how they spread")
        m = math.fsum(x) / len(x)
        v = math.fsum((t - m) ** 2 for t in x) / (len(x) - ddof)
        if square:
            return Q(v, units.dpow(d, 2))
        if u is not None and u.temp:
            u = units.U(Fraction(1), d, "K")
        return Q(math.sqrt(v / (len(x) if over else 1)), d, u)
    return go


function("sd")(_spread_of(1))
function("sdp")(_spread_of(0))
function("var")(_spread_of(1, True))
function("sem")(_spread_of(1, over=True))


@function("quantile", "percentile")
def f_quantile(calc, a, k):
    x, d, u, pt = _floats(calc, a[0])
    p = float(calc.scalar(a[1]).v)
    p = p / 100 if p > 1 else p
    x.sort()
    i = p * (len(x) - 1)
    j = min(int(i), len(x) - 2) if len(x) > 1 else 0
    return Q(x[j] + (i - j) * (x[min(j + 1, len(x) - 1)] - x[j]), d, u, None, pt)


def _conf(calc, k, default=0.95) -> float:
    v = float(calc.scalar(k["conf"]).v) if "conf" in k else default
    return v / 100 if v > 1 else v


def _p(p: float) -> str:
    return "p < 1e-6" if p < 1e-6 else f"p = {fmt(p, 3)}"


def _verdict(p: float, yes: str, no: str) -> str:
    return (yes if p < 0.05 else no) + (" (borderline: more data would settle it)" if 0.01 < p < 0.1 else "")


@function("ci")
def f_ci(calc, a, k):
    """ci([values]) or ci([values], conf = 99%): the mean with its confidence interval (Student t)."""
    from scipy import stats
    x, d, u, pt = _floats(calc, a[0])
    n = len(x)
    if n < 2:
        raise CalcError("a confidence interval needs at least two values")
    c = _conf(calc, k)
    m, s = math.fsum(x) / n, float(f_sem(calc, [a[0]], {}).v)
    h = float(stats.t.ppf(0.5 + c / 2, n - 1)) * s
    f = {"mean": Q(m, d, u, None, pt), "low": Q(m - h, d, u, None, pt), "high": Q(m + h, d, u, None, pt), "n": Q(n)}
    return Rec(f, [f"mean {show(f['mean'])}, {c:.0%} confidence interval {show(f['low'])} to {show(f['high'])} (n = {n}, Student t; assumes independent, roughly normal values)"], f["mean"])


f_sem = _spread_of(1, over=True)


@function("ttest")
def f_ttest(calc, a, k):
    """ttest(a, b): two groups (Welch); ttest(a, 5 mm) or mu = 5 mm: one group against a value; ttest(a, b, paired = 1)"""
    from scipy import stats
    x, d, u, _ = _floats(calc, a[0])
    c = _conf(calc, k)
    mu = k.get("mu") or (a[1] if len(a) > 1 and isinstance(a[1], Q) else None)
    if len(x) < 2:
        raise CalcError("a t-test needs at least two values in each group")
    if mu is not None:
        r, m0 = stats.ttest_1samp(x, float(mu.v)), float(mu.v)
        if mu.d != d:
            raise CalcError(f"the value to compare with is {what(mu.d)}, the list is {what(d)}")
        diff, name, sd = math.fsum(x) / len(x) - m0, "one group against a fixed value", float(_spread_of(1)(calc, [a[0]], {}).v)
    else:
        if len(a) < 2:
            raise CalcError("write ttest(group1, group2) or ttest(group, mu = 5)")
        y, e, _, _ = _floats(calc, a[1])
        if e != d:
            raise CalcError(f"the groups aren't the same kind of quantity ({what(d)} and {what(e)})")
        if "paired" in k and calc.scalar(k["paired"]).v:
            if len(x) != len(y):
                raise CalcError("a paired test needs as many values before as after")
            gaps = [p - q for p, q in zip(x, y, strict=True)]
            if len(set(gaps)) == 1:
                raise CalcError("every pair differs by the same amount: there is no spread to test against")
            r, diff, name = stats.ttest_1samp(gaps, 0.0), math.fsum(gaps) / len(gaps), "paired"
            sd = math.sqrt(math.fsum((g - diff) ** 2 for g in gaps) / (len(gaps) - 1))
        else:
            r, diff, name = stats.ttest_ind(x, y, equal_var=False), math.fsum(x) / len(x) - math.fsum(y) / len(y), "Welch, unequal spreads allowed"
            vx, vy = (math.fsum((t - math.fsum(z) / len(z)) ** 2 for t in z) / (len(z) - 1) for z in (x, y))
            sd = math.sqrt((vx + vy) / 2)
    if not math.isfinite(float(r.statistic)):
        raise CalcError("the values have no spread at all: a t-test says nothing here")
    ci = r.confidence_interval(c)
    off = float(mu.v) if mu is not None else 0.0
    diff_u = units.U(Fraction(1), d, "K") if u is not None and u.temp else u
    lo, hi = Q(float(ci.low) - off, d, diff_u), Q(float(ci.high) - off, d, diff_u)
    f = {"t": Q(float(r.statistic)), "df": Q(float(r.df)), "p": Q(float(r.pvalue)), "diff": Q(diff, d, diff_u), "low": lo, "high": hi, "effect": Q(diff / sd if sd else 0.0)}
    return Rec(f, [f"t-test ({name}): t = {fmt(float(r.statistic), 4)}, df = {fmt(float(r.df), 4)}, {_p(float(r.pvalue))} (two-sided)",
                   f"difference {show(f['diff'], 4)}, {c:.0%} confidence interval {show(lo, 4)} to {show(hi, 4)}; effect size d = {fmt(float(f['effect'].v), 3)}",
                   _verdict(float(r.pvalue), "a difference this large is unlikely to be chance (below the usual 5% level)",
                            "no clear difference: the data also fit 'no difference' (that isn't proof that there is none)")])


@function("anova")
def f_anova(calc, a, k):
    from scipy import stats
    groups = [_floats(calc, g)[0] for g in (a if len(a) > 1 else a[0])]
    if len(groups) < 2 or min(map(len, groups)) < 2:
        raise CalcError("anova needs at least two groups of two or more values: anova([..], [..], [..])")
    r = stats.f_oneway(*groups)
    lev = stats.levene(*groups)
    if lev.pvalue < 0.05:
        calc.note("the groups spread differently (Levene p < 0.05), which this test assumes they don't")
    return Rec({"F": Q(float(r.statistic)), "p": Q(float(r.pvalue))}, [
        f"one-way ANOVA: F({len(groups) - 1}, {sum(map(len, groups)) - len(groups)}) = {fmt(float(r.statistic), 4)}, {_p(float(r.pvalue))}",
        _verdict(float(r.pvalue), "at least one group mean differs (this test doesn't say which)", "no clear difference between the group means")])


@function("chi2test")
def f_chi2(calc, a, k):
    """chi2test(observed, expected) for counts, or chi2test([[..], [..]]) for a table"""
    from scipy import stats
    if matrix(a[0]):
        m, _ = _numbers(calc, a[0], "chi2test")
        r = stats.chi2_contingency(m, correction=False)
        low, dof, stat, p = float(r.expected_freq.min()), int(r.dof), float(r.statistic), float(r.pvalue)
        say = "rows and columns are related", "no clear relation between rows and columns"
    else:
        o = _floats(calc, a[0])[0]
        e = _floats(calc, a[1])[0] if len(a) > 1 else [math.fsum(o) / len(o)] * len(o)
        if len(o) != len(e):
            raise CalcError("as many expected counts as observed ones are needed")
        e = [x * math.fsum(o) / math.fsum(e) for x in e]
        r = stats.chisquare(o, e)
        low, dof, stat, p = min(e), len(o) - 1, float(r.statistic), float(r.pvalue)
        say = "the counts don't fit what was expected", "the counts fit what was expected"
    if low < 5:
        calc.note(f"the smallest expected count is {fmt(low, 3)}: below 5 the chi-square test is unreliable")
    return Rec({"chi2": Q(stat), "df": Q(dof), "p": Q(p)}, [f"chi-square = {fmt(stat, 4)}, df = {dof}, {_p(p)}", _verdict(p, *say)])


@function("mannwhitney")
def f_mann(calc, a, k):
    from scipy import stats
    r = stats.mannwhitneyu(_floats(calc, a[0])[0], _floats(calc, a[1])[0], alternative="two-sided")
    return Rec({"U": Q(float(r.statistic)), "p": Q(float(r.pvalue))}, [f"Mann-Whitney U = {fmt(float(r.statistic), 4)}, {_p(float(r.pvalue))} (two-sided, no assumption of normal values)"])


@function("normaltest")
def f_normal(calc, a, k):
    from scipy import stats
    r = stats.shapiro(_floats(calc, a[0])[0])
    return Rec({"W": Q(float(r.statistic)), "p": Q(float(r.pvalue))}, [f"Shapiro-Wilk W = {fmt(float(r.statistic), 4)}, {_p(float(r.pvalue))}: " +
                                                                    ("not normally distributed" if r.pvalue < 0.05 else "nothing speaks against a normal distribution (with few values that says little)")])


@function("corr")
def f_corr(calc, a, k):
    from scipy import stats
    x, y = _floats(calc, a[0])[0], _floats(calc, a[1])[0]
    if len(x) != len(y) or len(x) < 3:
        raise CalcError("corr needs two lists of the same length, three values or more")
    r = stats.pearsonr(x, y)
    ci = r.confidence_interval() if len(x) > 3 else None
    v = Q(float(r.statistic))
    return Rec({"r": v, "p": Q(float(r.pvalue))}, [f"correlation r = {fmt(float(r.statistic), 4)}" + (f" (95% interval {fmt(float(ci.low), 3)} to {fmt(float(ci.high), 3)})" if ci else "") +
                                                   f", {_p(float(r.pvalue))}, n = {len(x)}. Correlation alone doesn't show cause"], v)


@function("linfit")
def f_linfit(calc, a, k):
    """linfit(x, y): the straight line y = slope*x + intercept, with 95% intervals"""
    from scipy import stats
    x, dx, ux, _ = _floats(calc, a[0])
    y, dy, uy, _ = _floats(calc, a[1])
    if len(x) != len(y) or len(x) < 2:
        raise CalcError("linfit needs two lists of the same length")
    if len(set(x)) < 2:
        raise CalcError("all x values are the same: no line can be drawn through them")
    r = stats.linregress(x, y)
    n, d = len(x), units.dmul(dy, dx, -1)
    su = units.U((uy.f if uy else 1) / (ux.f if ux else 1), d, f"{uy.text if uy else '1'}/{ux.text if ' ' not in ux.text and '/' not in ux.text and '*' not in ux.text else '(' + ux.text + ')'}") \
        if ux and uy and not ux.temp and not uy.temp and uy.text and ux.text else None
    t = float(stats.t.ppf(0.975, n - 2)) if n > 2 else math.nan
    slope, inter = Q(float(r.slope), d, su), Q(float(r.intercept), dy, uy if not (uy and uy.temp) else None)
    out = Rec({"slope": slope, "intercept": inter, "r2": Q(float(r.rvalue) ** 2), "slope_err": Q(float(r.stderr), d, su) if n > 2 else Q(0, d),
               "intercept_err": Q(float(r.intercept_stderr), dy, inter.u) if n > 2 else Q(0, dy)}, [], None)
    res = [b - float(r.slope) * q - float(r.intercept) for q, b in zip(x, y, strict=True)]
    out.lines = [f"slope {show(slope)}, intercept {show(inter)}, r^2 = {fmt(float(r.rvalue) ** 2, 5)} (n = {n})"]
    if n > 2:
        out.lines.append(f"95% intervals: slope +- {show(Q(t * float(r.stderr), d, su), 3)}, intercept +- {show(Q(t * float(r.intercept_stderr), dy, inter.u), 3)}")
        signs = [z > 0 for z in res]
        runs = 1 + sum(p != q for p, q in zip(signs, signs[1:], strict=False))
        if n >= 8 and runs <= max(2, n // 4) and max(map(abs, res)) > 1e-9 * max(map(abs, y)):
            calc.note("the leftovers follow a pattern: the points bend away from a straight line, so try another shape")
    else:
        out.lines.append("two points always fit a line exactly: this says nothing about the uncertainty")
    return out


def _dist(name, needs, build):
    def go(calc, a, k):
        v = [float(calc.scalar(q).v) for q in a]
        if len(v) not in needs:
            raise CalcError(f"{name} takes {' or '.join(map(str, needs))} values")
        ds = {calc.scalar(q).d for q in a} - {()}
        from scipy import stats
        out = float(build(stats, *v))
        if not math.isfinite(out):
            raise CalcError(f"{name}: these values make no sense for this distribution")
        inv = name.endswith("_inv") and ds
        if ds and (len(ds) > 1 or name.split("_")[0] != "norm"):
            raise CalcError(f"{name} needs plain numbers")
        return Q(out, ds.pop() if inv else ())
    function(name)(go)


_dist("norm_cdf", (1, 3), lambda s, x, m=0, d=1: s.norm.cdf(x, m, d))
_dist("norm_sf", (1, 3), lambda s, x, m=0, d=1: s.norm.sf(x, m, d))
_dist("norm_inv", (1, 3), lambda s, p, m=0, d=1: s.norm.ppf(p, m, d))
_dist("t_cdf", (2,), lambda s, x, n: s.t.cdf(x, n))
_dist("t_inv", (2,), lambda s, p, n: s.t.ppf(p, n))
_dist("chi2_cdf", (2,), lambda s, x, n: s.chi2.cdf(x, n))
_dist("chi2_inv", (2,), lambda s, p, n: s.chi2.ppf(p, n))
_dist("f_cdf", (3,), lambda s, x, a, b: s.f.cdf(x, a, b))
_dist("f_inv", (3,), lambda s, p, a, b: s.f.ppf(p, a, b))
_dist("binom_pmf", (3,), lambda s, k, n, p: s.binom.pmf(k, n, p))
_dist("binom_cdf", (3,), lambda s, k, n, p: s.binom.cdf(k, n, p))
_dist("poisson_pmf", (2,), lambda s, k, m: s.poisson.pmf(k, m))
_dist("poisson_cdf", (2,), lambda s, k, m: s.poisson.cdf(k, m))
_dist("expon_cdf", (2,), lambda s, x, m: s.expon.cdf(x, scale=m))
_dist("weibull_cdf", (3,), lambda s, x, shape, scale: s.weibull_min.cdf(x, shape, scale=scale))


@function("prop_ci")
def f_prop(calc, a, k):
    """prop_ci(successes, trials): share with its Wilson confidence interval"""
    x, n, c = _whole(calc, a[0], "prop_ci"), _whole(calc, a[1], "prop_ci"), _conf(calc, k)
    if not 0 <= x <= n or n == 0:
        raise CalcError("prop_ci(successes, trials): successes can't be more than trials")
    from scipy import stats
    z, p = float(stats.norm.ppf(0.5 + c / 2)), x / n
    mid, h = (p + z * z / (2 * n)) / (1 + z * z / n), z / (1 + z * z / n) * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    f = {"share": Q(Fraction(x, n)), "low": Q(max(0.0, mid - h)), "high": Q(min(1.0, mid + h))}
    return Rec(f, [f"{x} of {n} = {p:.2%}, {c:.0%} confidence interval {max(0.0, mid - h):.2%} to {min(1.0, mid + h):.2%} (Wilson)"], f["share"])


@function("prop_test")
def f_proptest(calc, a, k):
    """prop_test(x1, n1, x2, n2): do two shares differ?"""
    if len(a) != 4:
        raise CalcError("write prop_test(successes1, trials1, successes2, trials2)")
    x1, n1, x2, n2 = (_whole(calc, q, "prop_test") for q in a)
    if n1 <= 0 or n2 <= 0 or not (0 <= x1 <= n1) or not (0 <= x2 <= n2):
        raise CalcError("trials must be positive and successes must be between 0 and trials")
    from scipy import stats
    p1, p2, p = x1 / n1, x2 / n2, (x1 + x2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    if not se:
        raise CalcError("both shares are 0% or both 100%: nothing to test")
    z = (p1 - p2) / se
    pv = 2 * float(stats.norm.sf(abs(z)))
    h = 1.959964 * math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    if min(x1, x2, n1 - x1, n2 - x2) < 5:
        calc.note("fewer than 5 cases in a cell: this test is only rough here")
    return Rec({"z": Q(z), "p": Q(pv), "diff": Q(p1 - p2)}, [f"{p1:.2%} against {p2:.2%}: difference {p1 - p2:+.2%} (95% interval {p1 - p2 - h:+.2%} to {p1 - p2 + h:+.2%}), z = {fmt(z, 4)}, {_p(pv)}",
                                                             _verdict(pv, "the shares differ by more than chance explains", "no clear difference between the shares")])


@function("sample_size")
def f_samples(calc, a, k):
    """sample_size(difference, sd): how many per group to see it (80% power, 5% level); power=, alpha= to change"""
    if len(a) < 2:
        raise CalcError("sample_size(difference to detect, standard deviation), both in the same unit")
    d, s = calc.scalar(a[0]), calc.scalar(a[1])
    if d.d != s.d or d.v == 0 or s.v <= 0:
        raise CalcError("sample_size(difference to detect, standard deviation), both in the same unit")
    from scipy import stats
    pw, al = float(calc.scalar(k.get("power", Q(0.8))).v), float(calc.scalar(k.get("alpha", Q(0.05))).v)
    if not (0.0 < al < 1.0) or not (0.0 < pw < 1.0):
        raise CalcError("alpha and power must both be strictly between 0 and 1")
    e = abs(float(d.v)) / float(s.v)
    est = max(2, math.ceil(2 * ((stats.norm.ppf(1 - al / 2) + stats.norm.ppf(pw)) / e) ** 2))

    def _ok(n_val: int) -> bool:
        calc.tick()
        nc, df = e * math.sqrt(n_val / 2), 2 * n_val - 2
        t = stats.t.ppf(1 - al / 2, df)
        return float(stats.nct.sf(t, df, nc)) >= pw

    lo, hi = 2, min(10 ** 7, max(2, est))
    while not _ok(hi) and hi < 10 ** 7:
        lo, hi = hi, min(10 ** 7, hi * 2)
    if not _ok(hi):
        raise CalcError("required sample size exceeds 10,000,000 per group")
    while lo < hi:
        mid = (lo + hi) // 2
        if _ok(mid):
            hi = mid
        else:
            lo = mid + 1
    n = lo
    calc.note(f"two groups, two-sided {al:.0%} level, {pw:.0%} chance to see a true difference of that size")
    return Rec({"per_group": Q(n)}, [f"{n} per group"], Q(n))


# ── chemistry ──
@special("molar_mass")
def f_molar(calc, args):
    from .science_tables import molar_mass
    return molar_mass(_formula(args[0]))


def _formula(node) -> str:
    return node[1] if node[0] in ("str", "name") else sym.text(node).replace("*", "").replace(" ", "")


@special("mass_share")
def f_share(calc, args):
    """mass_share("H2SO4"): the mass percent of each element"""
    from .science_tables import atoms_of, molar_mass, weight_of
    f = _formula(args[0])
    m = molar_mass(f)
    parts = {el: Q(weight_of(el) * n / Fraction(m.v) / 1000, (), units.U(Fraction(1, 100), (), "percent")) for el, n in atoms_of(f).items()}
    return Rec(parts)


@special("balance")
def f_balance(calc, args):
    from .science_tables import balance
    text = args[0][1] if args and args[0][0] == "str" else ""
    if not text:
        raise CalcError('write the reaction in quotes: balance("C3H8 + O2 -> CO2 + H2O")')
    return balance(text)


@function("ph")
def f_ph(calc, a, k):
    """ph(H+ concentration), or ph(c, Ka = 1.8e-5) for a weak acid, ph(c, Kb = ..) for a weak base"""
    c = calc.scalar(a[0])
    if c.d == units._d(mol=1, m=-3):
        c = Q(float(c.v) / 1000)
    elif c.d:
        raise CalcError("ph needs a concentration in mol/L")
    c = float(c.v)
    if c <= 0:
        raise CalcError("the concentration must be above zero")
    kw = 1.0e-14                                # at 25 degC
    named = {n.lower(): float(calc.scalar(v).v) for n, v in k.items()}
    ka, kb = named.get("ka"), named.get("kb")
    if "pka" in named:
        ka = 10 ** -named["pka"]
    if "pkb" in named:
        kb = 10 ** -named["pkb"]
    strong = ka or kb
    from scipy.optimize import brentq

    def charge(ph_):                            # charge balance, water's own ions included
        h = 10 ** -ph_
        if not strong:
            return h - kw / h - c
        return h - kw / h - c * ka / (ka + h) if ka else h - kw / h + c * kb / (kb + kw / h)
    v = brentq(charge, -2, 16, xtol=1e-12)
    calc.note("at 25 degC (Kw = 1.0e-14), activities taken as concentrations" + (", which is rough above 0.1 mol/L" if c > 0.1 else "") + ("" if strong else "; read as a strong acid"))
    return Q(v)
