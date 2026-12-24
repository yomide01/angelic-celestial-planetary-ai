"""Engineering calculations for `engineering`: each card takes named inputs with units and gives back the formulas used, the result,
what was assumed, the factor of safety, and a flag when an input is outside the range the formula was made for.

A card is a function decorated with @card(name, about, inputs). Inputs are "name unit: meaning" with "= default" where one makes
sense; the driver reads them with the same language as `calculate`, checks the unit of each one and says what is missing."""
from __future__ import annotations

import math
import re
from fractions import Fraction

from . import science_units as units
from .science_math import CalcError, work_through
from .science_tables import fluid, material
from .science_units import Q, UnitError, fmt, parse_unit, show

CARDS: dict = {}
REVIEW = "If anyone's safety depends on this, a qualified engineer must check it before it is built or used."


class Need(ValueError):
    pass


class Card:
    def __init__(self, name, about, inputs, fn, safety):
        self.name, self.about, self.fn, self.safety = name, about, fn, safety
        self.inputs = {}
        for ln in inputs.strip().split("\n"):
            head, _, meaning = ln.strip().partition(":")
            left, _, default = head.partition("=")
            names, _, unit_text = left.strip().partition(" ")
            first, *other = names.split("|")
            self.inputs[first] = {"unit": unit_text.strip(), "default": default.strip(), "about": meaning.strip(), "also": other}


def card(name: str, about: str, inputs: str, safety: bool = False):
    def deco(fn):
        CARDS[name] = Card(name, about, inputs, fn, safety)
        return fn
    return deco


def qty(v, unit_text: str = "") -> Q:
    u = parse_unit(unit_text) if unit_text else None
    return Q(v * (float(u.f) if isinstance(v, float) else u.f) if u else v, u.d if u else (), u)


class Out:
    """What a card writes down as it goes."""

    def __init__(self):
        self.work, self.results, self.assumed, self.flags, self.safe = [], [], [], [], []

    def step(self, label: str, value, formula: str = "", unit_text: str = ""):
        self.work.append(f"{label} = {formula + ' = ' if formula else ''}{self.text(value, unit_text)}")
        return value

    def result(self, label: str, value, formula: str = "", unit_text: str = ""):
        self.results.append(f"{label} = {formula + ' = ' if formula else ''}{self.text(value, unit_text)}")
        return value

    @staticmethod
    def text(value, unit_text=""):
        if isinstance(value, Q):
            return show(value, 5, parse_unit(unit_text) if unit_text else None)
        return fmt(value, 5) if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)

    def assume(self, *t):
        self.assumed += t

    def flag(self, *t):
        self.flags += t

    def safety(self, name: str, n, aim: float = 1.5):
        """A factor of safety, the margin (factor - 1), and what to make of it."""
        n = float(n.v) if isinstance(n, Q) else float(n)
        say = "FAILS" if n < 1 else f"below the usual target of {aim:g}" if n < aim else "meets the usual target"
        self.safe.append(f"{name}: factor of safety {fmt(n, 3)}, margin {n - 1:+.2f} ({say})" if math.isfinite(n) else f"{name}: no load")
        return n


class In:
    """The inputs of one card: g.L, g.F ... (None when not given)."""

    def __init__(self, values: dict, card_: Card):
        self.__dict__.update(values)
        self._card = card_

    def need(self, *names):
        gone = [n for n in names if getattr(self, n, None) is None]
        if gone:
            raise Need(", ".join(gone))


def _split_given(given) -> list[tuple[str, str]]:
    """[(name, text)] from 'L = 2 m, F = 5 kN', separate lines, or a dictionary."""
    if isinstance(given, dict):
        return [(str(k), str(v)) for k, v in given.items()]
    text = re.sub(r"\\n", "\n", str(given or ""))
    out = []
    for ln in re.split(r"\n|;|,(?=\s*[A-Za-z_\u0370-\u03ff][\w\u0370-\u03ff]*(?:[ \t]+[A-Za-z_]\w*){0,3}\s*[=:](?!=))", text):
        ln = re.sub(r"#.*", "", ln).strip().rstrip(",")
        if not ln or ln.startswith("```"):
            continue
        k, s, v = re.sub(r"^[-*]\s+", "", ln).partition("=")
        if not s:
            k, s, v = ln.partition(":")
        if not s:
            raise CalcError(f"I can't read '{ln[:60]}': write each input as name = value unit")
        v = re.split(r"(?<=\w)\s*=\s*(?=[\d.])", v.strip())[0]            # "100 mm = 0.1 m": the same said twice
        out.append((k.strip(), v.strip().strip('"').strip("'")))
    return out


def usage(c: Card) -> str:
    def one(n, i):
        return f"{n}" + (f" [{i['unit']}]" if i["unit"] not in ("", "text", "list") else " (text)" if i["unit"] == "text" else "") + f": {i['about']}" + \
            (f" (default {i['default']})" if i["default"] else "")
    return f"{c.name}: {c.about}\nInputs:\n" + "\n".join("  " + one(n, i) for n, i in c.inputs.items())


def find(name: str) -> Card | None:
    low = re.sub(r"[\s-]+", "_", (name or "").strip().lower())
    if low in CARDS:
        return CARDS[low]
    also = {"cantilever": "beam", "bending": "beam", "deflection": "beam", "buckling": "column", "torsion": "shaft", "mohr": "stress", "von_mises": "stress", "goodman": "fatigue",
            "bolted_joint": "bolt", "bolts": "bolt", "pipe": "pipe_flow", "pressure_drop": "pipe_flow", "darcy": "pipe_flow", "voltage_divider": "divider", "filter": "rc_filter",
            "low_pass": "rc_filter", "ldo": "regulator", "buck": "regulator", "battery": "battery_life", "led": "led_resistor", "pid": "control_loop", "tolerance": "tolerance_stack",
            "heat_loss": "wall", "conduction": "wall", "insulation": "wall", "lmtd": "heat_exchanger", "manning": "open_channel", "cable": "wire", "voltage_drop": "wire",
            "vessel": "pressure_vessel", "tank": "pressure_vessel", "load_balancer": "queue", "uptime": "availability", "reliability": "availability", "npsh": "pump",
            "foundation": "footing", "rc_beam": "concrete_beam", "expansion": "thermal_expansion", "thermal_stress": "thermal_expansion", "trace": "pcb_trace", "pv": "solar"}
    if low in also:
        return CARDS[also[low]]
    hits = [c for n, c in CARDS.items() if n in low or low in n]
    return hits[0] if len(hits) == 1 else None


def design(what: str, given) -> str:
    """One engineering calculation, as text."""
    c = find(what)
    if c is None:
        return "Error: there is no calculation '" + str(what) + "'. I have: " + "; ".join(f"{n} ({k.about.split(':')[0]})" for n, k in CARDS.items()) + ". For anything else use `calculate` with the formula."
    try:
        pairs = _split_given(given)
    except CalcError as e:
        return f"Error: {e}.\n{usage(c)}"
    if not pairs:
        return usage(c)
    names = {}
    for n, i in c.inputs.items():
        for a in (n, *i["also"]):
            names[a] = names[a.lower()] = n
    names.update({n: n for n in c.inputs})
    values, seen, notes, calc = dict.fromkeys(c.inputs), [], [], None
    for k, text in pairs:
        key = names.get(k) or names.get(k.lower()) or names.get(re.sub(r"[\s-]+", "_", k.lower()))
        if key is None and re.search(r"midspan|mid|cent(re|er)|middle", text, re.I) and re.search(r"position|location|where|load", k, re.I):
            notes.append("the load stands in the middle")
            continue
        if key is None:
            return f"Error: '{k}' isn't an input of {c.name}.\n{usage(c)}"
        i = c.inputs[key]
        if i["unit"] == "text":
            values[key] = text.strip()
            seen.append(f"{key} = {text.strip()}")
            continue
        done, err, calc = work_through(f"{key}_ = {text}", calc=calc)
        if err:
            return f"Error in {k} = {text}: {err.split(': ', 1)[-1]}"
        q = done[-1][1]
        want = parse_unit(i["unit"]) if i["unit"] not in ("", "list") else units.U(Fraction(1), (), "")
        for x in q if isinstance(q, list) else [q]:
            if not isinstance(x, Q):
                return f"Error: {k} must be a number with its unit."
            if isinstance(x.v, complex) or not math.isfinite(float(x.v)):
                return f"Error: {k} isn't a usable number."
            if i["unit"] != "list" and x.d != want.d:
                if not x.d and x.v == 0:
                    x.d = want.d
                    continue
                ask = f"give it with its unit, e.g. {k} = {text} {i['unit']}" if not x.d else f"it should be {units.what(want.d)}, like {i['unit']}"
                return f"Error: {k} = {show(x)} doesn't fit: {ask}. (No unit is guessed.)"
        if key in ("dT",) and isinstance(q, Q) and q.point:
            q = Q(units.in_unit(q)[0] * units.TEMPS[q.point][0], q.d)
        values[key] = q
        seen.append(f"{key} = {show(q) if isinstance(q, Q) else [show(x) for x in q]}".replace("'", ""))
    if calc is not None:
        notes = [n for n in calc.notes if "absolute temperature" not in n]
    for n, i in c.inputs.items():
        if values[n] is None and i["default"]:
            values[n] = i["default"] if i["unit"] == "text" else work_through(f"x_ = {i['default']}")[0][-1][1]
            seen.append(f"{n} = {i['default']} (default)")
    o = Out()
    try:
        c.fn(In(values, c), o)
    except Need as e:
        return f"Error: still needed for {c.name}: {e}.\n{usage(c)}"
    except (UnitError, CalcError) as e:
        return f"Error: {e}"
    except (ArithmeticError, ValueError, TypeError) as e:
        return f"Error: these inputs give no usable result ({str(e)[:140]}). Check for zero or negative sizes.\n{usage(c)}"
    out = [f"{c.name.replace('_', ' ').capitalize()}: {c.about}", "Given: " + "; ".join(seen)]
    if o.work:
        out.append("Working:\n" + "\n".join("  " + w for w in o.work))
    out.append("Result:\n" + "\n".join("  " + r for r in o.results))
    if o.safe:
        out.append("Safety:\n" + "\n".join("  " + s for s in o.safe))
    if o.assumed:
        out.append("Assumes: " + "; ".join(o.assumed) + ".")
    if o.flags or notes:
        out.append("CHECK: " + " ".join(f"({n}) {t}." for n, t in enumerate([*o.flags, *notes], 1)))
    if c.safety:
        out.append(REVIEW)
    return "\n".join(out)


# ── shared pieces ──
def positive(g, *names):
    for n in names:
        v = getattr(g, n)
        if v is not None and not float(v.v) > 0:
            raise CalcError(f"{n} must be above zero")


def pick_material(g, o, **want):
    """E, yield... from the inputs, or from the materials table when a material is named."""
    m = material(g.material) if getattr(g, "material", None) else None
    if getattr(g, "material", None) and m is None:
        raise CalcError(f"I have no data for the material '{g.material}': give {', '.join(want)} yourself, from a datasheet")
    out = []
    for name, key in want.items():
        v = getattr(g, name, None)
        if v is None and m is not None:
            v = m[key]
            if v is not None:
                o.work.append(f"{name} = {show(v)} ({m['name']}, table)")
        out.append(v)
    if m is not None:
        o.assume(f"{m['name']}: {m['note']}")
    return out


SECTION = """b m: width of a rectangular section
h m: height of a rectangular section (in the direction of the load)
d|diameter m: outer diameter of a round section
di m: inner diameter (tube)
t m: wall thickness (rectangular or round tube)
I m^4: second moment of area, instead of the sizes
c m: distance from the neutral axis to the outermost fibre (with I)
A m^2: area (with I)"""


def section(g, o, weak=False):
    """(I, c, A, shear factor, height) of the section given by sizes."""
    positive(g, "b", "h", "d", "t", "I", "c", "A")
    pi = Q(math.pi)
    if g.I is not None:
        return g.I, g.c, g.A, None, None if g.c is None else g.c * 2
    if g.b is not None and g.h is not None:
        b, h = (g.b, g.h) if not weak or g.h < g.b else (g.h, g.b)
        if g.t is not None:
            if not g.t * 2 < (b if b < h else h):
                raise CalcError("the wall is thicker than half the section")
            bi, hi = b - g.t * 2, h - g.t * 2
            I = o.step("I", (b * h ** 3 - bi * hi ** 3) / 12, "(b*h^3 - bi*hi^3)/12")
            A = o.step("A", b * h - bi * hi, "b*h - bi*hi")
            first = b * h ** 2 / 8 - bi * hi ** 2 / 8
            return I, h / 2, A, first * A / (I * g.t * 2), h
        I = o.step("I", b * h ** 3 / 12, "b*h^3/12")
        return I, h / 2, o.step("A", b * h, "b*h"), Q(Fraction(3, 2)), h
    if g.d is not None:
        di = g.di if g.di is not None else g.d - g.t * 2 if g.t is not None else None
        if di is not None:
            if not (di > 0 and di < g.d):
                raise CalcError("the inner diameter must be smaller than the outer one")
            I, A = pi * (g.d ** 4 - di ** 4) / 64, pi * (g.d ** 2 - di ** 2) / 4
            first = (g.d ** 3 - di ** 3) / 12
            return o.step("I", I, "pi*(d^4 - di^4)/64"), g.d / 2, o.step("A", A, "pi*(d^2 - di^2)/4"), first * A / (I * (g.d - di)), g.d
        return o.step("I", pi * g.d ** 4 / 64, "pi*d^4/64"), g.d / 2, o.step("A", pi * g.d ** 2 / 4, "pi*d^2/4"), Q(Fraction(4, 3)), g.d
    raise Need("a section: b and h, or d, or I with c")


# ── structures and machine parts ──
@card("beam", "bending of a straight beam: moment, shear, stress and deflection", """
support text = simple: simple, cantilever, fixed (both ends) or propped (fixed at the left, pinned at the right)
L|length|span m: span (cantilever: its length)
F|P|load N: point load
a|at m: where F acts, from the left end or the fixed end (default: middle; cantilever: the tip)
w|q|udl N/m: load spread evenly over the whole length
""" + SECTION + """
material text: name from the materials table, e.g. S275 or aluminium 6061
E Pa: Young's modulus
yield Pa: yield strength
limit = 360: allowed deflection is L/limit""", safety=True)
def beam(g, o):
    import numpy as np
    g.need("L")
    positive(g, "L", "limit")
    if g.F is None and g.w is None:
        raise Need("a load: F and/or w")
    E, sy = pick_material(g, o, E="E", **{"yield": "yield"})
    I, c, A, k, h = section(g, o)
    s = re.sub(r"[\s_-]+", " ", g.support.lower()).strip()
    s = ("cantilever" if re.search(r"cantilever|one end|free", s) else "propped" if "propped" in s or "fixed" in s and re.search(r"pin|simpl|roller", s) else
         "fixed" if re.search(r"fix|clamp|built in|encastre", s) else "simple" if re.search(r"simpl|pin|roller|support|both ends", s) else s)
    if s not in ("simple", "cantilever", "fixed", "propped"):
        raise CalcError("support must be simple, cantilever, fixed or propped")
    L, F, w = float(g.L.v), float(g.F.v) if g.F else 0.0, float(g.w.v) if g.w else 0.0
    a = float(g.a.v) if g.a is not None else (L if s == "cantilever" else L / 2)
    if not 0 <= a <= L:
        raise CalcError("the load must stand on the beam: a between 0 and L")
    # EI*y = R*x^3/6 + M0*x^2/2 - w*x^4/24 - F<x-a>^3/6 + C*x, with the unknown R, M0, C from the supports (dimensionless in x/L)
    al, q = a / L, w * L
    ld = lambda n: q / math.factorial(n + 1) + F * (1 - al) ** n / math.factorial(n)      # load terms of V (n=0), M (1), slope (2), deflection (3) at the right end
    if s == "simple":
        R = ld(1)
        M0, C = 0.0, ld(3) - R / 6
    elif s == "cantilever":
        R, C = ld(0), 0.0
        M0 = ld(1) - R
    else:
        rows = [[1 / 6, 1 / 2], [1 / 2, 1.0]] if s == "fixed" else [[1 / 6, 1 / 2], [1.0, 1.0]]
        R, M0 = np.linalg.solve(np.array(rows), np.array([ld(3), ld(2) if s == "fixed" else ld(1)]))
        C = 0.0
    x = np.unique(np.concatenate([np.linspace(0, 1, 4001), [al], [min(1.0, max(0.0, R / q))] if q else [], [min(1.0, max(0.0, (R - F) / q))] if q else []]))
    past = np.clip(x - al, 0, None)
    M = (R * x + M0 - q * x ** 2 / 2 - F * past) * L
    V = np.concatenate([R - q * x[x <= al], R - q * x[x >= al] - F])
    y = (R * x ** 3 / 6 + M0 * x ** 2 / 2 - q * x ** 4 / 24 - F * past ** 3 / 6 + C * x) * L ** 3
    i, j = int(np.argmax(np.abs(M))), int(np.argmax(np.abs(y)))
    Mq = Q(abs(float(M[i])), units.ENERGY, parse_unit("kN*m" if abs(M[i]) >= 1e3 else "N*m"))
    Vq = Q(float(np.max(np.abs(V))), units.FORCE)
    right = q + F - R
    o.step("left reaction" if s != "cantilever" else "reaction at the fixed end", Q(float(R), units.FORCE))
    if s != "cantilever":
        o.step("right reaction", Q(float(right), units.FORCE))
    o.result("largest bending moment", Mq)
    o.results[-1] += f" at x = {show(Q(float(x[i]) * L, g.L.d, g.L.u), 4)}"
    o.result("largest shear force", Vq)
    if c is not None:
        sig = o.result("largest bending stress", Mq * c / I, "M*c/I", "MPa")
        if sy is not None:
            o.safety("yielding in bending", sy / sig)
            if sy < sig:
                o.flag("the stress is above yield, so the elastic stress and deflection given here no longer hold: the beam bends for good")
    if A is not None and k is not None:
        tau = o.result("largest shear stress", k * Vq / A, f"{fmt(float(k.v), 3)}*V/A", "MPa")
        if sy is not None:
            o.safety("yielding in shear (0.577*yield)", sy * 0.577 / tau)
    if E is not None:
        yq = Q(abs(float(y[j])), units.dmul(units.FORCE, units._d(m=3))) / (E * I)
        yq.u = parse_unit("mm")
        o.result("largest deflection", yq)
        o.results[-1] += f" at x = {show(Q(float(x[j]) * L, g.L.d, g.L.u), 4)}"
        if yq.v:
            r = float((g.L / yq).v)
            o.results.append(f"deflection is L/{r:.0f}: " + ("within" if r >= float(g.limit.v) else "MORE than") + f" the L/{fmt(float(g.limit.v), 4)} limit")
            if r < 10:
                o.flag("the deflection is more than a tenth of the span: small-deflection theory doesn't hold")
    else:
        o.flag("no E or material was given, so there is no deflection")
    if h is not None and float((g.L / h).v) < 10:
        o.flag(f"span/height is {fmt(float((g.L / h).v), 3)}: below 10 the shear adds noticeably to the deflection, which this leaves out")
    if g.h is not None and g.b is not None and float((g.h / g.b).v) > 4 and g.t is None:
        o.flag("a tall thin section can tip over sideways (lateral-torsional buckling), which isn't checked here")
    m = material(g.material) if g.material else None
    if m and m["density"] is not None and A is not None:
        own = m["density"] * A * qty(Fraction("9.80665"), "m/s^2")
        total = w + F / L
        o.assume(f"the beam's own weight ({show(own, 3, parse_unit('N/m'))}, {float(own.v) / total * 100:.1f}% of the load) is NOT included: add it to w if it matters")
    else:
        o.assume("the beam's own weight is not included")
    o.assume("straight, uniform, linear elastic beam, small deflections (Euler-Bernoulli), load in the plane of symmetry, static load")


@card("column", "buckling of a straight column in compression", """
F|P|load N: compressive load
L|length m: length between supports
ends text = pinned: pinned, fixed, fixed-pinned or cantilever
""" + SECTION + """
material text: name from the materials table
E Pa: Young's modulus
yield Pa: yield strength""", safety=True)
def column(g, o):
    g.need("L")
    positive(g, "L", "F")
    E, sy = pick_material(g, o, E="E", **{"yield": "yield"})
    if E is None or sy is None:
        raise Need("material, or E and yield")
    ends = g.ends.lower().replace(" ", "-")
    K = {"pinned": 1.0, "pinned-pinned": 1.0, "fixed": 0.65, "fixed-fixed": 0.65, "fixed-pinned": 0.8, "pinned-fixed": 0.8, "cantilever": 2.1, "fixed-free": 2.1, "free": 2.1}.get(ends)
    if K is None:
        raise CalcError("ends must be pinned, fixed, fixed-pinned or cantilever")
    I, _, A, _, _ = section(g, o, weak=True)
    if A is None:
        raise Need("A (the area) together with I")
    r = o.step("r", (I / A) ** 0.5, "sqrt(I/A)", "mm")
    s = o.step("slenderness K*L/r", g.L * K / r, f"{K:g}*L/r")
    lim = o.step("limit between long and short columns", (Q(2 * math.pi ** 2) * E / sy) ** 0.5, "sqrt(2*pi^2*E/yield)")
    if s > lim:
        crit = o.step("critical stress (Euler)", Q(math.pi ** 2) * E / s ** 2, "pi^2*E/(K*L/r)^2", "MPa")
    else:
        crit = o.step("critical stress (Johnson)", sy * (Q(1) - sy * s ** 2 / (E * (4 * math.pi ** 2))), "yield*(1 - yield*(K*L/r)^2/(4*pi^2*E))", "MPa")
    P = o.result("buckling load", crit * A, "critical stress * A")
    if g.F is not None:
        o.safety("buckling", P / g.F, 2.0)
        o.safety("squashing (yield)", sy * A / g.F)
    if float(s.v) > 200:
        o.flag("slenderness above 200: too slender for a main member in the usual codes")
    if float(s.v) < 20:
        o.flag("a very short column: it yields before it buckles")
    o.assume(f"K = {K:g} (recommended design value for {ends} ends)", "straight column, load exactly through the centre, bending about the weaker axis; real columns are a little bent, codes (AISC 360, EN 1993) allow less than this")


@card("shaft", "round shaft under torque and bending: stress, twist, or the diameter needed", """
T|torque N*m: torque (or give power and speed)
power W: power carried
speed rpm: speed of rotation
M|moment N*m = 0 N*m: bending moment
d|diameter m: outer diameter (leave out to get the diameter needed)
di m: inner diameter
L|length m: length, for the twist
material text: name from the materials table
yield Pa: yield strength
E Pa: Young's modulus
n = 2: wanted factor of safety (when the diameter is worked out)""", safety=True)
def shaft(g, o):
    E, sy = pick_material(g, o, E="E", **{"yield": "yield"})
    T = g.T
    if T is None:
        if g.power is None or g.speed is None:
            raise Need("T, or power and speed")
        T = o.step("T", g.power / g.speed, "power/omega", "N*m")
    positive(g, "d", "speed")
    if g.d is None:
        if sy is None:
            raise Need("material or yield (to find the diameter)")
        d = (Q(16) * g.n / (Q(math.pi) * sy) * (Q(4) * g.M ** 2 + Q(3) * T ** 2) ** 0.5) ** Fraction(1, 3)
        o.result("diameter needed", d, "(16*n/(pi*yield)*sqrt(4*M^2 + 3*T^2))^(1/3)", "mm")
        o.assume("static load, no keyways or steps: those raise the stress locally, and a turning shaft in bending must also be checked for fatigue")
        return
    r4 = g.d ** 4 - (g.di ** 4 if g.di is not None else g.d ** 4 * 0)
    J = o.step("J", Q(math.pi) * r4 / 32, "pi*(d^4 - di^4)/32")
    tau = o.result("shear stress from torque", T * g.d / 2 / J, "T*(d/2)/J", "MPa")
    sig = o.result("bending stress", g.M * g.d / J, "M*(d/2)/(J/2)", "MPa")
    vm = o.result("von Mises stress", (sig ** 2 + Q(3) * tau ** 2) ** 0.5, "sqrt(sigma^2 + 3*tau^2)", "MPa")
    if sy is not None:
        o.safety("yielding", sy / vm, float(g.n.v))
    if E is not None and g.L is not None:
        G = o.step("G", E / 2.6, "E/(2*(1+0.3))", "GPa")
        o.result("twist", T * g.L / (G * J), "T*L/(G*J)", "deg")
    o.assume("static load, linear elastic, no stress raisers (keyway: about 2 to 3 times the shear stress locally)")
    if g.M.v:
        o.flag("a turning shaft in bending sees the stress reverse every turn: check fatigue as well")


@card("stress", "principal stresses, von Mises and Tresca from a stress state", """
sx Pa = 0 MPa: normal stress x
sy Pa = 0 MPa: normal stress y
sz Pa = 0 MPa: normal stress z
txy Pa = 0 MPa: shear stress
tyz Pa = 0 MPa: shear stress
tzx Pa = 0 MPa: shear stress
material text: name from the materials table
yield Pa: yield strength""", safety=True)
def stress(g, o):
    import numpy as np
    sy, = pick_material(g, o, **{"yield": "yield"})
    v = [float(q.v) for q in (g.sx, g.sy, g.sz, g.txy, g.tyz, g.tzx)]
    p = np.linalg.eigvalsh(np.array([[v[0], v[3], v[5]], [v[3], v[1], v[4]], [v[5], v[4], v[2]]]))[::-1]
    s = [Q(float(x) if abs(x) > 1e-9 * (np.abs(p).max() or 1) else 0, units.PRESSURE) for x in p]
    for n, q in enumerate(s, 1):
        o.result(f"principal stress {n}", q, "", "MPa")
    tmax = o.result("largest shear stress", (s[0] - s[2]) / 2, "(s1 - s3)/2", "MPa")
    vm = o.result("von Mises stress", (((s[0] - s[1]) ** 2 + (s[1] - s[2]) ** 2 + (s[2] - s[0]) ** 2) / 2) ** 0.5, "sqrt(((s1-s2)^2 + (s2-s3)^2 + (s3-s1)^2)/2)", "MPa")
    if not any(v[2:3] + v[4:]):
        o.results.append(f"angle of the principal axes in the x-y plane = {fmt(math.degrees(0.5 * math.atan2(2 * v[3], v[0] - v[1])), 4)} deg")
    if sy is not None and vm.v:
        o.safety("yielding (von Mises)", sy / vm)
        o.safety("yielding (Tresca, more cautious)", sy / (tmax * 2))
    o.assume("ductile, isotropic material, static load; brittle materials (cast iron, glass, ceramics, concrete) need another criterion")


@card("fatigue", "steel part under a load that repeats: endurance limit, Goodman safety factor, life", """
smax Pa: largest stress in a cycle
smin Pa: smallest stress in a cycle (negative = compression; fully reversed = -smax)
ultimate|Sut Pa: ultimate strength
yield|Sy Pa: yield strength
material text: name from the materials table
surface text = machined: ground, machined, hot-rolled or forged
d|size m: diameter or effective size (default 7.6 mm: no size effect)
load text = bending: bending, axial or torsion
reliability percent = 99%: 50, 90, 95, 99 or 99.9%
Kf = 1: fatigue stress concentration factor at the notch
N|cycles = 1e6: wanted number of cycles""", safety=True)
def fatigue(g, o):
    su, sy = pick_material(g, o, ultimate="ultimate", **{"yield": "yield"})
    g.need("smax", "smin")
    if su is None or sy is None:
        raise Need("material, or ultimate and yield")
    if g.material and not re.search(r"steel|iron", (material(g.material) or {}).get("name", "")):
        raise CalcError("this method is for steel. Aluminium and most other metals have no endurance limit: use measured S-N data for the alloy")
    S = float(su.v) / 1e6
    surf = {"ground": (1.58, -0.085), "machined": (4.51, -0.265), "cold-drawn": (4.51, -0.265), "hot-rolled": (57.7, -0.718), "forged": (272.0, -0.995), "as-forged": (272.0, -0.995)}.get(g.surface.lower().replace(" ", "-"))
    kc = {"bending": 1.0, "axial": 0.85, "torsion": 0.59}.get(g.load.lower())
    rel = {50: 1.0, 90: 0.897, 95: 0.868, 99: 0.814, 99.9: 0.753}.get(round(float(g.reliability.v) * 100, 1))
    if surf is None or kc is None or rel is None:
        raise CalcError("surface: ground, machined, hot-rolled or forged; load: bending, axial or torsion; reliability: 50, 90, 95, 99 or 99.9%")
    se0 = o.step("Se' (test bar)", su * 0.5 if S <= 1400 else qty(700, "MPa"), "0.5*ultimate (700 MPa at most)", "MPa")
    ka = min(1.0, surf[0] * S ** surf[1])
    dm = float(g.d.v) * 1000 if g.d is not None else 7.62
    kb = 1.0 if g.load.lower() == "axial" or dm <= 7.62 else 1.24 * dm ** -0.107 if dm <= 51 else 1.51 * dm ** -0.157
    o.work.append(f"factors: surface ka = {ka:.3f}, size kb = {kb:.3f}, load kc = {kc:g}, reliability ke = {rel:g}")
    se = o.step("Se", se0 * (ka * kb * kc * rel), "ka*kb*kc*ke*Se'", "MPa")
    sa = o.step("alternating stress", (g.smax - g.smin) / 2 * g.Kf, "Kf*(smax - smin)/2", "MPa")
    sm = o.step("mean stress", (g.smax + g.smin) / 2 * g.Kf, "Kf*(smax + smin)/2", "MPa")
    if sa.v <= 0:
        raise CalcError("smax must be larger than smin")
    mean = sm if sm.v > 0 else sm * 0
    n = o.safety("endless life (Goodman)", Q(1) / (sa / se + mean / su))
    peak = g.smax if abs(float(g.smax.v)) > abs(float(g.smin.v)) else -g.smin
    o.safety("yielding in the first cycle", sy / Q(abs(float(peak.v)), peak.d))
    if mean < su:
        rev = o.step("equivalent reversed stress", sa / (Q(1) - mean / su), "sa/(1 - sm/ultimate)", "MPa")
        k = S / 6.895
        f = 0.9 if k < 70 else max(0.77, 1.06 - 2.8e-3 * k + 6.9e-6 * k * k)
        hi, lo, x = f * S, float(se.v) / 1e6, float(rev.v) / 1e6
        if x <= lo:
            o.results.append("life: more than 1e6 cycles (below the endurance limit, treated as endless)")
        elif x >= hi:
            o.results.append("life: under 1000 cycles: this is low-cycle fatigue, which needs a strain-based method")
        else:
            b = -math.log10(hi / lo) / 3
            life = (x / (hi ** 2 / lo)) ** (1 / b)
            o.result("estimated life", life, "(Srev/a)^(1/b)")
            o.results[-1] += f" cycles ({'enough for' if life >= float(g.N.v) else 'LESS than'} the {fmt(float(g.N.v))} wanted)"
    else:
        o.flag("the mean stress is above the ultimate strength")
    if n < 1.5:
        o.flag("fatigue lives scatter by a factor of ten or more: test the part")
    if S > 1400:
        o.flag("above 1400 MPa the endurance limit no longer rises with strength")
    if g.Kf.v == 1:
        o.flag("Kf = 1 means no notch at all: holes, fillets, threads and welds need a higher value")
    o.assume("steel, stress-life method with Marin factors as in Shigley's Mechanical Engineering Design (10th ed.), room temperature, no corrosion, no welds")


BOLTS = {3: (0.5, 5.03), 4: (0.7, 8.78), 5: (0.8, 14.2), 6: (1.0, 20.1), 8: (1.25, 36.6), 10: (1.5, 58.0), 12: (1.75, 84.3), 14: (2.0, 115.0), 16: (2.0, 157.0), 18: (2.5, 192.0),
         20: (2.5, 245.0), 22: (2.5, 303.0), 24: (3.0, 353.0), 27: (3.0, 459.0), 30: (3.5, 561.0), 36: (4.0, 817.0)}
GRADES = {"4.6": (225, 400, 240), "4.8": (310, 420, 340), "5.8": (380, 520, 420), "8.8": (580, 800, 640), "10.9": (830, 1040, 940), "12.9": (970, 1220, 1100)}


@card("bolt", "metric bolted joint: preload, tightening torque, strength in tension and shear", """
size text: M3 to M36 (coarse thread)
grade text = 8.8: 4.6, 4.8, 5.8, 8.8, 10.9 or 12.9
n = 1: number of bolts sharing the load equally
F|tension N = 0 N: total load pulling the joint apart
V|shear N = 0 N: total load across the bolts
planes = 1: shear planes per bolt
preload percent = 75%: preload as a share of the proof load
K = 0.2: torque factor (0.2 dry steel, 0.15 lightly oiled, 0.12 greased)
C = 0.25: share of the outside load the bolt itself takes (0.2 to 0.35 for steel on steel)""", safety=True)
def bolt(g, o):
    g.need("size")
    m = re.fullmatch(r"[Mm]?\s*(\d+)(\s*[xX]\s*[\d.]+)?", g.size.strip())
    if not m or int(m.group(1)) not in BOLTS:
        raise CalcError("size must be one of " + ", ".join(f"M{k}" for k in BOLTS))
    gr = GRADES.get(g.grade.strip().removeprefix("grade ").strip())
    if gr is None:
        raise CalcError("grade must be one of " + ", ".join(GRADES))
    k = int(m.group(1))
    pitch, at = BOLTS[k]
    if m.group(2) and abs(float(re.sub(r"[^\d.]", "", m.group(2))) - pitch) > 1e-6:
        raise CalcError(f"only the coarse thread is in my table (M{k} x {pitch:g})")
    positive(g, "n", "planes", "K")
    if g.grade.strip() == "8.8" and k > 16:
        gr = (600, 830, 660)
    d, At = qty(k, "mm"), qty(Fraction(repr(at)), "mm^2")
    o.work.append(f"M{k} x {pitch:g} coarse: tensile stress area {at:g} mm^2; grade {g.grade}: proof {gr[0]} MPa, ultimate {gr[1]} MPa, yield {gr[2]} MPa (ISO 898-1)")
    proof = qty(gr[0], "MPa") * At
    Fi = o.result("preload per bolt", proof * g.preload, "preload share * proof stress * At")
    o.result("tightening torque", g.K * Fi * d, "K*Fi*d", "N*m")
    P, Vb = g.F / g.n, g.V / g.n
    ft = P * g.C + Fi
    if P.v:
        o.step("force in the bolt under load", ft, "C*P + Fi")
        o.safety("bolt reaching its proof load", proof / ft, 1.2)
        o.safety("joint opening up", Fi / (P * (Q(1) - g.C)) if g.C.v < 1 else Q(math.inf), 1.5)
        o.safety("bolt breaking in tension if the preload is lost", qty(gr[1], "MPa") * At / P, 2.0)
    if Vb.v:
        cap = qty(gr[2], "MPa") * At * 0.577 * g.planes
        o.step("shear capacity at yield, thread in the shear plane", cap, "0.577*yield*At*planes")
        o.safety("bolt yielding in shear", cap / Vb)
        if P.v:
            use = float((Vb / cap).v) ** 2 + float((P / (qty(gr[2], "MPa") * At)).v) ** 2
            o.results.append(f"tension and shear together: (V/Vcap)^2 + (P/Pcap)^2 = {fmt(use, 3)} (" + ("fine below 1)" if use < 1 else "ABOVE 1: fails)"))
    o.flag("the torque method scatters by about +-25 to 30% in preload")
    o.assume("the bolts share the load equally, no prying, static load; the plates (bearing, tear-out) and fatigue aren't checked")


@card("pressure_vessel", "cylinder under internal pressure: stresses and the wall needed", """
p|pressure Pa: internal gauge pressure
D|diameter m: inner diameter
t|wall m: wall thickness (leave out to get the wall needed)
material text: name from the materials table
yield Pa: yield strength
ultimate Pa: ultimate strength
S|allowable Pa: allowed stress from the code, if you have it
E_weld = 0.85: weld joint efficiency (1 = fully X-rayed)
corrosion m = 0 mm: corrosion allowance""", safety=True)
def vessel(g, o):
    g.need("p", "D")
    positive(g, "p", "D", "t", "E_weld")
    sy, su = pick_material(g, o, ultimate="ultimate", **{"yield": "yield"})[::-1]
    S = g.S
    if S is None:
        if sy is None:
            raise Need("material, or yield (and ultimate), or S")
        S = sy / 1.5
        if su is not None and su / 3.5 < S:
            S = su / 3.5
        o.step("allowed stress S", S, "the smaller of yield/1.5 and ultimate/3.5", "MPa")
    R = g.D / 2
    if not g.p * 0.6 < S * g.E_weld:
        raise CalcError("this pressure is beyond what the material can take in any wall thickness by this formula")
    need = o.result("wall needed", g.p * R / (S * g.E_weld - g.p * 0.6) + g.corrosion, "p*R/(S*E - 0.6*p) + corrosion", "mm")
    o.assume("wall formula of ASME VIII-1 UG-27 (hoop stress), room temperature, no nozzles, heads or supports checked")
    if g.t is not None:
        t = g.t - g.corrosion
        if not t > 0:
            raise CalcError("nothing is left of the wall after corrosion")
        ro = R + t
        hoop = o.result("largest hoop stress (inner surface, thick-wall formula)", g.p * (ro ** 2 + R ** 2) / (ro ** 2 - R ** 2), "p*(ro^2 + ri^2)/(ro^2 - ri^2)", "MPa")
        o.result("thin-wall hoop stress", g.p * g.D / (t * 2), "p*D/(2*t)", "MPa")
        o.result("lengthwise stress", g.p * g.D / (t * 4), "p*D/(4*t)", "MPa")
        if sy is not None:
            o.safety("yielding (hoop)", sy / hoop)
        o.results.append("wall " + ("is enough" if not g.t < need else "is TOO THIN") + f" by the code formula ({show(g.t)} against {show(need, 4)})")
        if float((t / R).v) > 0.1:
            o.flag("t/R above 0.1: a thick wall, use the thick-wall value")
    o.flag("pressure vessels are regulated: pressurised gas stores enough energy to kill, so design, welding and testing must follow the code and be certified")


@card("spring", "round-wire compression spring: rate and stress", """
d|wire m: wire diameter
D|coil m: mean coil diameter
n = 10: number of active coils
F|load N: load
x m: deflection (instead of F)
G Pa = 79 GPa: shear modulus (79 GPa spring steel, 69 GPa stainless)
allowable Pa: allowed shear stress (default 45% of music-wire strength)""", safety=True)
def spring(g, o):
    g.need("d", "D")
    positive(g, "d", "D", "n")
    C = o.step("spring index C", g.D / g.d, "D/d")
    k = o.result("spring rate", g.d ** 4 * g.G / (g.D ** 3 * g.n * 8), "d^4*G/(8*D^3*n)", "N/mm")
    F = g.F if g.F is not None else k * g.x if g.x is not None else None
    if float(C.v) < 1.5:
        raise CalcError("the coil must be larger than the wire")
    if F is not None:
        c = float(C.v)
        kw = (4 * c - 1) / (4 * c - 4) + 0.615 / c
        tau = o.result("shear stress with the Wahl factor", Q(kw) * F * g.D * 8 / (Q(math.pi) * g.d ** 3), f"{kw:.3f}*8*F*D/(pi*d^3)", "MPa")
        o.result("deflection", F / k, "F/k", "mm")
        lim = g.allowable
        if lim is None:
            dm = float(g.d.v) * 1000
            lim = o.step("allowed shear stress", qty(0.45 * 2211 / dm ** 0.145, "MPa"), "0.45*2211/d^0.145 (music wire, ASTM A228)", "MPa")
            if not 0.1 <= dm <= 6.5:
                o.flag("the strength formula for music wire holds from 0.10 to 6.5 mm")
        o.safety("yielding of the wire", lim / tau, 1.2)
    if not 4 <= float(C.v) <= 12:
        o.flag("spring index outside 4 to 12: hard to make or prone to tangle")
    o.assume("static load, no buckling or coil contact checked, no fatigue")


@card("weld", "fillet weld loaded in shear", """
F|load N: load on the weld
leg m: leg size of the fillet
L|length m: total weld length
electrode Pa = 482 MPa: electrode strength (E70: 482 MPa, E60: 413 MPa)""", safety=True)
def weld(g, o):
    g.need("F", "leg", "L")
    positive(g, "leg", "L")
    a = o.step("throat", g.leg * 0.7071, "0.707*leg", "mm")
    tau = o.result("shear stress in the throat", g.F / (a * g.L), "F/(throat*L)", "MPa")
    allow = o.step("allowed (AISC ASD)", g.electrode * 0.3, "0.30*electrode strength", "MPa")
    o.result("load the weld may carry", allow * a * g.L, "0.30*Fexx*throat*L")
    o.safety("against the allowed stress (which already holds a factor of 2)", allow / tau, 1.0)
    if float((g.L / g.leg).v) < 4:
        o.flag("a weld shorter than 4 times its leg isn't counted at full strength")
    o.assume("load through the centre of the weld, static, base metal at least as strong as the weld (check it as well)")


@card("bearing", "rolling bearing life L10", """
C|rating N: dynamic load rating from the catalogue
P|load N: equivalent load
speed rpm: speed
type text = ball: ball or roller""")
def bearing(g, o):
    g.need("C", "P")
    positive(g, "C", "P", "speed")
    p = Fraction(3) if g.type.lower().startswith("ball") else Fraction(10, 3)
    L = float((g.C / g.P).v) ** float(p)
    o.result("life L10", L, f"(C/P)^{'3' if p == 3 else '(10/3)'}")
    o.results[-1] += " million turns"
    if g.speed is not None:
        o.result("life in hours", Q(L * 1e6 * 2 * math.pi) / g.speed, "L10/speed", "h")
    if float((g.C / g.P).v) < 4:
        o.flag("load above a quarter of C: heavy, check the static rating too")
    o.assume("90% of bearings reach this life with clean, correct lubrication (ISO 281 basic life)")


@card("thermal_expansion", "length change with temperature, and the stress if it is held", """
L|length m: length
dT K: temperature change (difference, in K)
material text: name from the materials table
alpha 1/K: expansion coefficient
E Pa: Young's modulus
yield Pa: yield strength""", safety=True)
def expansion(g, o):
    g.need("dT")
    al, E, sy = pick_material(g, o, alpha="alpha", E="E", **{"yield": "yield"})
    if al is None:
        raise Need("material or alpha")
    if g.L is not None:
        o.result("free change in length", al * g.L * g.dT, "alpha*L*dT", "mm")
    if E is not None:
        s = o.result("stress if fully held at both ends", E * al * g.dT, "E*alpha*dT", "MPa")
        if sy is not None and s.v:
            o.safety("yielding when held", sy / Q(abs(float(s.v)), s.d))
    o.assume("alpha stays constant over the range (within about 100 K of room temperature)", "slender compressed parts buckle before they yield")


# ── civil ──
@card("concrete_beam", "singly reinforced rectangular concrete section in bending (ACI 318)", """
b m: width
d m: effective depth (top of the concrete to the centre of the steel)
As m^2: steel area
fc Pa: concrete cylinder strength
fy Pa = 420 MPa: steel yield strength
Mu N*m: factored moment the section must carry""", safety=True)
def concrete(g, o):
    g.need("b", "d", "As", "fc")
    positive(g, "b", "d", "As", "fc", "fy")
    f = float(g.fc.v) / 1e6
    b1 = 0.85 if f <= 28 else max(0.65, 0.85 - 0.05 * (f - 28) / 7)
    a = o.step("a", g.As * g.fy / (g.fc * g.b * 0.85), "As*fy/(0.85*fc*b)", "mm")
    c = o.step("c", a / b1, f"a/{b1:.3f}", "mm")
    et = 0.003 * (float((g.d / c).v) - 1)
    ey = float(g.fy.v) / 200e9
    if et < ey:
        raise CalcError(f"over-reinforced: the concrete crushes before the steel yields (steel strain {et:.4f}). Make the section deeper or use less steel; this is not allowed by ACI 318")
    phi = 0.9 if et >= ey + 0.003 else 0.65 + 0.25 * (et - ey) / 0.003
    o.work.append(f"steel strain at failure = {et:.4f}, strength reduction phi = {phi:.3f}")
    Mn = o.result("nominal moment Mn", g.As * g.fy * (g.d - a / 2), "As*fy*(d - a/2)", "kN*m")
    M = o.result("design moment phi*Mn", Mn * phi, "phi*Mn", "kN*m")
    low = max(0.25 * math.sqrt(f), 1.4) / (float(g.fy.v) / 1e6) * float((g.b * g.d).v)
    if float(g.As.v) < low:
        o.flag(f"less steel than the minimum ({low * 1e6:.0f} mm^2): it can fail suddenly when it cracks")
    if et < 0.005:
        o.flag("the section isn't tension-controlled; ACI 318-19 asks for a steel strain of at least yield strain + 0.003 in beams")
    if g.Mu is not None:
        o.safety("bending (phi already in it)", M / g.Mu, 1.0)
    o.assume("ACI 318-19 rectangular stress block, concrete carries no tension; shear, deflection, cracking, cover and anchorage aren't checked; loads must already be factored")


@card("footing", "ground pressure under a rectangular footing", """
P|load N: vertical load including the footing's own weight
M|moment N*m = 0 N*m: moment
B|width m: width
L|length m: length (in the direction of the moment)
q_allow Pa: allowed ground pressure""", safety=True)
def footing(g, o):
    g.need("P", "B", "L")
    positive(g, "P", "B", "L")
    e = o.step("eccentricity e", g.M / g.P, "M/P", "m")
    A = g.B * g.L
    if float(e.v) <= float(g.L.v) / 6:
        q = o.result("largest pressure", g.P / A * (Q(1) + e * 6 / g.L), "P/(B*L)*(1 + 6*e/L)", "kPa")
        o.result("smallest pressure", g.P / A * (Q(1) - e * 6 / g.L), "P/(B*L)*(1 - 6*e/L)", "kPa")
    elif float(e.v) < float(g.L.v) / 2:
        q = o.result("largest pressure", g.P * 2 / (g.B * 3 * (g.L / 2 - e)), "2*P/(3*B*(L/2 - e))", "kPa")
        o.flag("e is more than L/6: part of the footing lifts off the ground")
    else:
        raise CalcError("the load falls outside the footing: it tips over")
    if g.q_allow is not None:
        o.safety("against the allowed ground pressure", g.q_allow / q, 1.0)
    o.assume("rigid footing, straight-line pressure; the allowed pressure must come from a soil investigation; settlement, sliding and the concrete itself aren't checked")


@card("open_channel", "water flow in a channel (Manning)", """
b m: bottom width
y|depth m: water depth
z = 0: side slope (horizontal per 1 vertical; 0 = rectangular)
S|slope = 0.001: slope of the bed
n = 0.013: Manning roughness (0.013 concrete, 0.025 earth, 0.035 natural stream)""")
def channel(g, o):
    g.need("b", "y")
    positive(g, "y", "S", "n")
    A = o.step("A", (g.b + g.z * g.y) * g.y, "(b + z*y)*y")
    P = o.step("wetted perimeter", g.b + g.y * 2 * (1 + float(g.z.v) ** 2) ** 0.5, "b + 2*y*sqrt(1 + z^2)")
    R = o.step("hydraulic radius", A / P, "A/P")
    v = o.result("speed", qty(float(R.v) ** (2 / 3) * float(g.S.v) ** 0.5 / float(g.n.v), "m/s"), "R^(2/3)*sqrt(S)/n")
    o.result("flow", v * A, "v*A")
    fr = float(v.v) / math.sqrt(9.80665 * float((A / (g.b + g.z * g.y * 2)).v))
    o.results.append(f"Froude number {fmt(fr, 3)} ({'fast, supercritical' if fr > 1 else 'calm, subcritical'} flow)")
    if 0.8 < fr < 1.2:
        o.flag("close to critical flow: the surface is wavy and the depth unsure")
    if float(g.S.v) > 0.1:
        o.flag("steeper than 10%: Manning's formula isn't meant for that")
    o.assume("steady, uniform flow, clean water")


# ── heat and flow ──
@card("wall", "heat through a wall of layers, or an insulated pipe", """
thickness m: thickness of each layer, inside to outside, e.g. [0.1, 0.05] m
k W/(m*K): conductivity of each layer, e.g. [0.72, 0.035] W/(m*K)
A|area m^2: wall area (flat wall)
r_in m: inner radius (pipe: then the layers are around it)
L|length m: pipe length
T_in K: temperature inside (air or fluid)
T_out K: temperature outside
h_in W/(m^2*K): film coefficient inside (left out = surface at T_in)
h_out W/(m^2*K): film coefficient outside""")
def wall(g, o):
    g.need("thickness", "k", "T_in", "T_out")
    th, k = (x if isinstance(x, list) else [x] for x in (g.thickness, g.k))
    if len(th) != len(k):
        raise CalcError("give as many conductivities as thicknesses")
    if any(float(q.v) <= 0 for q in th + k):
        raise CalcError("thickness and conductivity must be above zero")
    dT = Q(float(g.T_in.v) - float(g.T_out.v), g.T_in.d)
    faces = []
    if g.r_in is not None:
        L = g.L if g.L is not None else qty(1, "m")
        r, parts = g.r_in, []
        if g.h_in is not None:
            parts.append(("inside film", 1 / (g.h_in * Q(2 * math.pi) * r * L)))
        for n, (t, c) in enumerate(zip(th, k, strict=True), 1):
            parts.append((f"layer {n}, ln(ro/ri)/(2*pi*k*L)", Q(math.log(float(((r + t) / r).v))) / (Q(2 * math.pi) * c * L)))
            r = r + t
        if g.h_out is not None:
            parts.append(("outside film", 1 / (g.h_out * Q(2 * math.pi) * r * L)))
            rc = float(k[-1].v) / float(g.h_out.v)
            if rc > float(r.v):
                o.flag(f"the critical radius k/h is {rc * 1000:.1f} mm, more than the outer radius: a little more insulation would RAISE the loss")
    else:
        g.need("A")
        parts = [("inside film, 1/(h*A)", 1 / (g.h_in * g.A))] if g.h_in is not None else []
        parts += [(f"layer {n}, t/(k*A)", t / (c * g.A)) for n, (t, c) in enumerate(zip(th, k, strict=True), 1)]
        if g.h_out is not None:
            parts.append(("outside film, 1/(h*A)", 1 / (g.h_out * g.A)))
    R = None
    for name, q in parts:
        o.step(f"resistance of {name}", q)
        R = q if R is None else R + q
    o.step("total resistance", R)
    H = o.result("heat flow", dT / R, "(T_in - T_out)/R")
    T = float(g.T_in.v)
    for name, q in parts[:-1]:
        T -= float((H * q).v)
        faces.append(f"after {name.split(',')[0]}: {T - 273.15:.1f} degC")
    if faces:
        o.results.append("temperatures: " + ", ".join(faces))
    if g.A is not None and g.r_in is None:
        o.result("U-value", 1 / (R * g.A), "1/(R*A)", "W/(m^2*K)")
    o.assume("steady state, heat goes straight through, perfect contact between layers" + ("" if g.h_in is not None and g.h_out is not None else ", surfaces without a film coefficient are at the given temperature"))


@card("convection", "heat transfer coefficient of a flow", """
geometry text = pipe: pipe (inside), cylinder (across it) or plate (along it)
fluid text = water: water or air (at 1 atm)
T|T_fluid K: temperature of the fluid (film temperature for cylinder and plate)
v|speed m/s: flow speed
D|L|size m: inner diameter, cylinder diameter or plate length
density kg/m^3: instead of the table
viscosity Pa*s: instead of the table
k W/(m*K): instead of the table
cp J/(kg*K): instead of the table""")
def convection(g, o):
    g.need("v", "D")
    positive(g, "v", "D")
    rho, mu, k, cp = _fluid(g, o, "density", "viscosity", "k", "cp")
    Re = float((rho * g.v * g.D / mu).v)
    Pr = float((cp * mu / k).v)
    o.work.append(f"Re = rho*v*D/mu = {fmt(Re, 4)}, Pr = cp*mu/k = {fmt(Pr, 4)}")
    kind = g.geometry.lower()
    if kind == "pipe":
        if Re < 2300:
            Nu, name = 3.66, "laminar, fully developed, constant wall temperature: 3.66"
        else:
            f = (0.79 * math.log(Re) - 1.64) ** -2
            Nu, name = (f / 8) * (Re - 1000) * Pr / (1 + 12.7 * math.sqrt(f / 8) * (Pr ** (2 / 3) - 1)), "Gnielinski, smooth pipe"
            if Re < 4000:
                o.flag("Re between 2300 and 4000 is the changeover to turbulence: the result is uncertain")
            if Re > 5e6 or not 0.5 < Pr < 2000:
                o.flag("outside the range of Gnielinski's formula (3000 < Re < 5e6, 0.5 < Pr < 2000)")
    elif kind == "cylinder":
        Nu = 0.3 + 0.62 * Re ** 0.5 * Pr ** (1 / 3) / (1 + (0.4 / Pr) ** (2 / 3)) ** 0.25 * (1 + (Re / 282000) ** 0.625) ** 0.8
        name = "Churchill-Bernstein"
        if Re * Pr < 0.2:
            o.flag("Re*Pr below 0.2: outside the range of the formula")
    elif kind == "plate":
        if Re < 5e5:
            Nu, name = 0.664 * Re ** 0.5 * Pr ** (1 / 3), "laminar plate, average: 0.664*Re^0.5*Pr^(1/3)"
        else:
            Nu, name = (0.037 * Re ** 0.8 - 871) * Pr ** (1 / 3), "plate, laminar then turbulent from Re = 5e5"
        if Re > 1e8 or Pr < 0.6:
            o.flag("outside the range of the formula (Re < 1e8, Pr > 0.6)")
    else:
        raise CalcError("geometry must be pipe, cylinder or plate")
    o.results.append(f"Nusselt number = {fmt(Nu, 4)} ({name})")
    o.result("heat transfer coefficient h", Q(Nu) * k / g.D, "Nu*k/D", "W/(m^2*K)")
    o.assume("forced flow, steady; such formulas are good to about +-10 to 25%")


def _fluid(g, o, *keys):
    vals = [getattr(g, k) for k in keys]
    if any(v is None for v in vals):
        f = fluid(getattr(g, "fluid", None) or "", getattr(g, "T", None)) if getattr(g, "fluid", None) else None
        if f is None:
            raise Need(" and ".join(k for k, v in zip(keys, vals, strict=True) if v is None) + " (my table only has water and air)")
        vals = [v if v is not None else f[k] for k, v in zip(keys, vals, strict=True)]
        o.work.append(f"{f['name']}: " + ", ".join(f"{k} = {show(v, 4)}" for k, v in zip(keys, vals, strict=True)))
    if any(float(v.v) <= 0 for v in vals):
        raise CalcError("the fluid's properties must be above zero")
    return vals


@card("heat_exchanger", "area of a heat exchanger (LMTD method)", """
Th_in K: hot side in
Th_out K: hot side out
Tc_in K: cold side in
Tc_out K: cold side out
Q W: heat to transfer (or give the hot or cold flow)
m_hot kg/s: hot flow
cp_hot J/(kg*K) = 4186 J/(kg*K): its specific heat
m_cold kg/s: cold flow
cp_cold J/(kg*K) = 4186 J/(kg*K): its specific heat
U W/(m^2*K): overall coefficient
flow text = counter: counter or parallel
F = 1: correction factor for crossflow or several passes""")
def exchanger(g, o):
    g.need("Th_in", "Th_out", "Tc_in", "Tc_out")
    a, b, c, d = (float(x.v) for x in (g.Th_in, g.Th_out, g.Tc_in, g.Tc_out))
    if not (a > b and d > c):
        raise CalcError("the hot side must cool down and the cold side warm up")
    par = g.flow.lower().startswith("par")
    d1, d2 = (a - c, b - d) if par else (a - d, b - c)
    if d1 <= 0 or d2 <= 0:
        raise CalcError("impossible: the cold side would get warmer than the hot side at that end" + (" (counterflow may allow it)" if par else ""))
    lm = (d1 - d2) / math.log(d1 / d2) if abs(d1 - d2) > 1e-9 * d1 else d1
    o.work.append(f"temperature differences at the ends {d1:.2f} K and {d2:.2f} K, LMTD = (dT1 - dT2)/ln(dT1/dT2) = {fmt(lm, 5)} K")
    H = g.Q
    hot = g.m_hot * g.cp_hot * qty(a - b, "K") if g.m_hot is not None else None
    cold = g.m_cold * g.cp_cold * qty(d - c, "K") if g.m_cold is not None else None
    H = H or hot or cold
    if H is None:
        raise Need("Q, or m_hot, or m_cold")
    if hot is not None and cold is not None and abs(float((hot / cold).v) - 1) > 0.03:
        o.flag(f"the heat balance is off: the hot side gives {show(hot, 4)}, the cold side takes {show(cold, 4)}")
    o.result("heat", H)
    if g.U is not None:
        o.result("area needed", H / (g.U * g.F * qty(lm, "K")), "Q/(U*F*LMTD)", "m^2")
    if g.F.v < Fraction(3, 4):
        o.flag("a correction factor below 0.75 means a poor arrangement")
    o.assume("steady, no loss to the surroundings, constant U and specific heats; allow 10 to 25% more area for fouling")


@card("cooling_time", "how long a small body takes to cool or warm (lumped)", """
T0 K: starting temperature
T_inf K: temperature around it
T_end K: temperature to reach
h W/(m^2*K): heat transfer coefficient (still air about 5 to 10, fan 25 to 100, water 500 up)
V|volume m^3: volume
A|area m^2: surface
d m: diameter, for a sphere (instead of V and A)
material text: name from the materials table
density kg/m^3: density
cp J/(kg*K): specific heat
k W/(m*K): conductivity""")
def cooling(g, o):
    g.need("T0", "T_inf", "T_end", "h")
    rho, cp, k = pick_material(g, o, density="density", cp="cp", k="k")
    if rho is None or cp is None:
        raise Need("material, or density and cp")
    if g.d is not None:
        Lc = g.d / 6
    else:
        g.need("V", "A")
        Lc = g.V / g.A
    o.step("V/A", Lc, "d/6 for a sphere" if g.d is not None else "")
    ratio = (float(g.T_end.v) - float(g.T_inf.v)) / (float(g.T0.v) - float(g.T_inf.v))
    if not 0 < ratio < 1:
        raise CalcError("T_end must lie between T0 and T_inf (it never quite reaches T_inf)")
    tau = o.step("time constant", rho * cp * Lc / g.h, "rho*cp*(V/A)/h", "s")
    t = o.result("time", tau * -math.log(ratio), "-tau*ln((T_end - T_inf)/(T0 - T_inf))", "s")
    if float(t.v) > 300:
        o.results[-1] += f" ({show(t, 4, parse_unit('min'))})"
    if k is not None:
        bi = float((g.h * Lc / k).v)
        o.work.append(f"Biot number h*(V/A)/k = {fmt(bi, 3)}")
        if bi > 0.1:
            o.flag("Biot number above 0.1: the inside lags behind the surface, so this method gives too short a time; use a transient conduction solution")
    else:
        o.flag("without k the Biot number can't be checked (it must be below 0.1)")
    o.assume("the same temperature all through the body, constant h, no radiation counted separately")


@card("radiation", "heat radiated between a surface and its surroundings", """
T1 K: surface temperature
T2 K: temperature of the surroundings
A|area m^2 = 1 m^2: surface area
e|emissivity = 0.9: emissivity (0.9 paint, 0.8 oxidised steel, 0.05 polished metal)""")
def radiation(g, o):
    g.need("T1", "T2")
    from .science_tables import codata
    s = Q(codata("Stefan-Boltzmann constant").v, codata("Stefan-Boltzmann constant").d)
    if not 0 <= float(g.e.v) <= 1:
        raise CalcError("emissivity lies between 0 and 1")
    H = o.result("net heat radiated", g.e * s * g.A * (Q(g.T1.v, g.T1.d) ** 4 - Q(g.T2.v, g.T2.d) ** 4), "e*sigma*A*(T1^4 - T2^4), T in kelvin", "W")
    if g.T1.v != g.T2.v:
        o.result("as a heat transfer coefficient", H / (g.A * (Q(g.T1.v, g.T1.d) - Q(g.T2.v, g.T2.d))), "", "W/(m^2*K)")
    o.assume("a small grey surface in large surroundings")


ROUGH = {"steel": 0.045, "stainless": 0.015, "galvanized": 0.15, "galvanised": 0.15, "cast iron": 0.26, "pvc": 0.0015, "plastic": 0.0015, "hdpe": 0.0015, "copper": 0.0015, "concrete": 0.3,
         "glass": 0.0015, "smooth": 0.0, "drawn": 0.0015}


def friction(Re: float, rel: float) -> tuple[float, str]:
    """Darcy friction factor and how it was found."""
    if Re < 2300:
        return 64 / Re, "laminar: 64/Re"
    f = 0.25 / math.log10(rel / 3.7 + 5.74 / Re ** 0.9) ** 2
    for _ in range(50):
        f = (-2 * math.log10(rel / 3.7 + 2.51 / (Re * math.sqrt(f)))) ** -2
    return f, "Colebrook-White"


@card("pipe_flow", "pressure drop in a pipe (Darcy-Weisbach)", """
Q|flow m^3/s: flow rate (or give v)
v|speed m/s: average speed
D|diameter m: inner diameter
L|length m: pipe length
fluid text = water: water or air
T K = 20 degC: temperature
density kg/m^3: instead of the table
viscosity Pa*s: instead of the table
pipe text = steel: steel, stainless, galvanized, cast iron, pvc, copper, concrete or smooth
roughness m: instead of the pipe material
K_minor = 0: sum of the loss factors of bends and valves (elbow 0.9, open gate valve 0.2, globe valve 10, entry 0.5, exit 1)
dz m = 0 m: height the fluid is lifted
eff = 0.7: pump efficiency""")
def pipe(g, o):
    g.need("D", "L")
    positive(g, "D", "L", "Q", "v", "eff")
    A = Q(math.pi) * g.D ** 2 / 4
    if g.Q is None and g.v is None:
        raise Need("Q or v")
    v = g.v if g.v is not None else o.step("speed", g.Q / A, "Q/(pi*D^2/4)", "m/s")
    flow = g.Q if g.Q is not None else o.step("flow", g.v * A, "v*pi*D^2/4", "m^3/s")
    rho, mu = _fluid(g, o, "density", "viscosity")
    rough = g.roughness
    if rough is None:
        r = next((x for k, x in ROUGH.items() if k in g.pipe.lower() and not (k == "steel" and re.search("stainless|galv", g.pipe.lower()))), None)
        if r is None:
            raise CalcError("pipe must be one of " + ", ".join(ROUGH) + ", or give roughness")
        rough = o.step("roughness", qty(r, "mm"), "table value for new pipe")
    Re = float((rho * v * g.D / mu).v)
    rel = float((rough / g.D).v)
    f, how = friction(Re, rel)
    o.work.append(f"Re = rho*v*D/mu = {fmt(Re, 4)}; relative roughness {fmt(rel, 3)}; friction factor f = {fmt(f, 4)} ({how})")
    head = rho * v ** 2 / 2
    dp = o.result("friction loss", Q(f) * g.L / g.D * head, "f*(L/D)*rho*v^2/2", "kPa")
    if g.K_minor.v:
        dp = dp + o.result("loss in bends and valves", g.K_minor * head, "K*rho*v^2/2", "kPa")
    grav = qty(Fraction("9.80665"), "m/s^2")
    if g.dz.v:
        dp = dp + o.result("lift", rho * grav * g.dz, "rho*g*dz", "kPa")
    o.result("total pressure drop", dp, "", "kPa")
    o.result("as head", dp / (rho * grav), "dp/(rho*g)", "m")
    if dp.v > 0:
        o.result("pump power", dp * flow / g.eff, "dp*Q/efficiency")
    if 2300 <= Re < 4000:
        o.flag("Re between 2300 and 4000: the flow switches between laminar and turbulent, and the loss is uncertain")
    if rel > 0.05:
        o.flag("relative roughness above 0.05: outside the Colebrook range")
    if float(rho.v) > 500 and float(v.v) > 3:
        o.flag("a liquid faster than 3 m/s wears the pipe and is noisy; 1 to 2.5 m/s is usual")
    if float(rho.v) < 50 and float(v.v) > 100:
        o.flag("gas faster than about 100 m/s (Mach 0.3) must be treated as compressible")
    if float(rho.v) < 50 and float(dp.v) > 1e4:
        o.flag("the pressure of the gas changes by more than 10% of an atmosphere: use a compressible formula")
    o.assume("steady, full, straight pipe with developed flow; new pipe (old steel can be 10 times rougher)")


@card("pump", "pump power and suction head (NPSH)", """
Q|flow m^3/s: flow rate
H|head m: total head
eff = 0.7: efficiency
density kg/m^3 = 998 kg/m^3: density
z_s m: height of the liquid surface above the pump (negative = pump above the liquid)
h_loss m = 0 m: loss in the suction pipe
p_surface Pa = 101.325 kPa: absolute pressure on the liquid surface
p_vapour Pa = 2.34 kPa: vapour pressure (water at 20 degC)
NPSHr m: suction head the pump needs, from its curve""")
def pump(g, o):
    g.need("Q", "H")
    positive(g, "Q", "H", "eff", "density")
    grav = qty(Fraction("9.80665"), "m/s^2")
    P = o.result("power into the water", g.density * grav * g.Q * g.H, "rho*g*Q*H")
    o.result("shaft power", P / g.eff, "rho*g*Q*H/efficiency")
    if float(g.eff.v) > 0.92:
        o.flag("a pump efficiency above 92% isn't realistic")
    if g.z_s is not None:
        n = o.result("suction head available (NPSHa)", (g.p_surface - g.p_vapour) / (g.density * grav) + g.z_s - g.h_loss, "(p_surface - p_vapour)/(rho*g) + z_s - h_loss", "m")
        if g.NPSHr is not None:
            gap = float((n - g.NPSHr).v)
            o.results.append(f"that is {gap:+.2f} m against what the pump needs: " + ("enough (0.5 to 1 m spare is wanted)" if gap >= 0.5 else "TOO LITTLE: the pump will cavitate" if gap < 0 else "very little to spare"))
        elif n.v < 3:
            o.flag("little suction head: compare it with the NPSHr of the pump")
    o.assume("steady flow, water-like liquid")


# ── electronics ──
E24 = [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1]


def standard(x: float, up: bool = False) -> float:
    """The nearest E24 value (or the next one up)."""
    ten = 10.0 ** math.floor(math.log10(x))
    near = [round(e * t, 15) for t in (ten / 10, ten, ten * 10) for e in E24]
    return min((v for v in near if v >= x * (1 - 1e-9)), default=near[-1]) if up else min(near, key=lambda v: abs(math.log(v / x)))


OHM, VOLT, AMP, FARAD, HENRY, WATT = (parse_unit(x).d for x in ("ohm", "V", "A", "F", "H", "W"))


@card("divider", "voltage divider: output, loading, or resistors for a wanted voltage", """
Vin V: input voltage
R1 ohm: upper resistor
R2 ohm: lower resistor
Vout V: wanted output (then R1 and R2 are chosen)
R_load ohm: load on the output
I_div A = 1 mA: current through the divider when resistors are chosen""")
def divider(g, o):
    g.need("Vin")
    positive(g, "R1", "R2", "R_load")
    R1, R2 = g.R1, g.R2
    if R1 is None or R2 is None:
        g.need("Vout")
        if not 0 < float((g.Vout / g.Vin).v) < 1:
            raise CalcError("the output must lie between 0 and the input voltage")
        total = float((g.Vin / g.I_div).v)
        want = float((g.Vout / g.Vin).v)
        low = [standard(total * want * s) for s in (0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.1, 1.2, 1.35, 1.5, 1.7, 2)]
        best = min(((abs(b / (a + b) - want), a, b) for b in low for a in (standard(b * (1 - want) / want), ) if a > 0), key=lambda t: t[0])
        R1, R2 = Q(best[1], OHM), Q(best[2], OHM)
        o.result("R1 (E24 value)", R1)
        o.result("R2 (E24 value)", R2)
    v = o.result("output without load", g.Vin * R2 / (R1 + R2), "Vin*R2/(R1 + R2)")
    if g.Vout is not None:
        o.results.append(f"that is {float((v / g.Vout).v) * 100 - 100:+.2f}% from the wanted voltage; 1% resistors add up to about {2 * (1 - float((v / g.Vin).v)):.1f}%")
    rout = o.step("output resistance", R1 * R2 / (R1 + R2), "R1*R2/(R1 + R2)")
    if g.R_load is not None:
        lv = o.result("output with the load", v * g.R_load / (g.R_load + rout), "Vout*RL/(RL + Rout)")
        if float((lv / v).v) < 0.95:
            o.flag("the load pulls the output down by more than 5%: use smaller resistors, a buffer or a regulator")
    i = o.result("current through the divider", g.Vin / (R1 + R2), "Vin/(R1 + R2)")
    big = max(float((i ** 2 * R1).v), float((i ** 2 * R2).v))
    o.result("heat in the hotter resistor", Q(big, WATT), "I^2*R")
    if big > 0.125:
        o.flag("more than 1/8 W in one resistor: choose the power rating with a factor of 2")
    o.assume("a divider only sets a voltage; it can't supply a changing load")


@card("rc_filter", "first-order RC or RL filter, or LC resonance: corner frequency and damping at a frequency", """
R ohm: resistor
C F: capacitor
L H: inductor
fc Hz: wanted corner frequency (then the missing part is chosen)
f Hz: frequency at which to give the damping
type text = low: low or high (pass)""")
def rc(g, o):
    positive(g, "R", "C", "L", "fc", "f")
    two = Q(2 * math.pi)
    if g.L is not None and g.C is not None:
        f0 = Q(1) / (two * (g.L * g.C) ** 0.5)
        o.result("resonance frequency", f0, "1/(2*pi*sqrt(L*C))", "Hz")
        o.result("characteristic impedance", (g.L / g.C) ** 0.5, "sqrt(L/C)")
        if g.R is not None:
            q = float(((g.L / g.C) ** 0.5 / g.R).v)
            o.results.append(f"Q = {fmt(q, 3)} (R in series), damping ratio {fmt(1 / (2 * q), 3)}, bandwidth {show(f0 / q, 4, parse_unit('Hz'))}")
        o.assume("ideal parts")
        return
    R, C = g.R, g.C
    if g.fc is not None and (R is None) != (C is None):
        ideal = Q(1) / (two * g.fc * (C if R is None else R))
        o.step("ideal " + ("R" if R is None else "C"), ideal, "1/(2*pi*fc*" + ("C)" if R is None else "R)"))
        part = Q(standard(float(ideal.v)), ideal.d)
        o.result(("R" if R is None else "C") + " (nearest E24 value)", part)
        R, C = (part, C) if R is None else (R, part)
    if R is not None and C is not None:
        fc = o.result("corner frequency (-3 dB)", Q(1) / (two * R * C), "1/(2*pi*R*C)", "Hz")
        o.step("time constant", R * C, "R*C")
    elif R is not None and g.L is not None:
        fc = o.result("corner frequency (-3 dB)", R / (two * g.L), "R/(2*pi*L)", "Hz")
    else:
        raise Need("R and C, or R and L, or L and C, or fc with one of them")
    if g.f is not None:
        x = float((g.f / fc).v)
        low = not g.type.lower().startswith("high")
        gain = 1 / math.sqrt(1 + x * x) if low else x / math.sqrt(1 + x * x)
        o.results.append(f"at {show(g.f)}: gain {fmt(gain, 4)} ({20 * math.log10(gain):.2f} dB), phase {-math.degrees(math.atan(x)) if low else 90 - math.degrees(math.atan(x)):.1f} deg ({'low' if low else 'high'} pass)")
    o.assume("the source has a low and the load a high impedance (10 times R or more)", "capacitors are often +-10 to 20%")


@card("led_resistor", "series resistor for LEDs", """
Vs V: supply voltage
Vf V = 2 V: forward voltage of one LED (red 2, green/blue/white about 3.1)
If A = 15 mA: current
n = 1: LEDs in series""")
def led(g, o):
    g.need("Vs")
    rest = g.Vs - g.Vf * g.n
    if not rest > 0:
        raise CalcError("the supply is lower than the LEDs need: use fewer in series")
    R = o.step("ideal resistor", rest / g.If, "(Vs - n*Vf)/If")
    r = Q(standard(float(R.v), up=True), OHM)
    o.result("resistor (next E24 value up)", r)
    i = o.result("current with it", rest / r, "(Vs - n*Vf)/R")
    p = o.result("heat in the resistor", i ** 2 * r, "I^2*R")
    o.results.append(f"use a resistor rated for at least {next((s for s in (0.125, 0.25, 0.5, 1, 2, 5) if s >= 2 * float(p.v)), 10):g} W")
    if float((rest / g.Vs).v) < 0.15:
        o.flag("little voltage is left over the resistor: the current will change a lot with the supply and the LED; use a current source")
    if float(g.If.v) > 0.1:
        o.flag("power LEDs should be driven with a constant-current driver")


@card("regulator", "voltage regulator: linear (heat) or buck (coil and capacitor)", """
type text = linear: linear or buck
Vin V: input voltage
Vout V: output voltage
I A: load current
theta K/W = 50 K/W: junction to air thermal resistance (TO-220 bare about 60, SOT-223 about 60 to 90, with a heat sink 5 to 20)
T_amb K = 25 degC: air temperature
Tj_max K = 125 degC: highest junction temperature
dropout V = 2 V: dropout voltage of the linear regulator
f_sw Hz = 500 kHz: switching frequency (buck)
ripple percent = 30%: current ripple of the coil (buck)
dV V = 20 mV: allowed output ripple (buck)
eff percent = 90%: efficiency (buck)""")
def regulator(g, o):
    g.need("Vin", "Vout", "I")
    positive(g, "Vin", "Vout", "I", "f_sw", "ripple", "dV", "eff")
    if not g.Vout < g.Vin:
        raise CalcError("the output must be below the input (a boost converter is needed otherwise)")
    if g.type.lower().startswith("b"):
        D = o.step("duty cycle", g.Vout / g.Vin, "Vout/Vin")
        dI = o.step("coil ripple current", g.I * g.ripple, "ripple*I")
        o.result("coil", g.Vout * (Q(1) - D) / (g.f_sw * dI), "Vout*(1 - D)/(f*dI)", "uH")
        o.result("peak coil current (saturation rating above this)", g.I + dI / 2, "I + dI/2")
        o.result("output capacitor, at least", dI / (g.f_sw * g.dV * 8), "dI/(8*f*dV)", "uF")
        o.result("loss", g.Vout * g.I * (Q(1) / g.eff - 1), "Pout*(1/eff - 1)")
        if not 0.1 < float(D.v) < 0.9:
            o.flag("an extreme duty cycle: check the controller's shortest on and off time")
        o.assume("continuous current, ideal switch; ESR of the capacitor and load steps usually ask for more capacitance (ceramics also lose capacitance under voltage)")
        return
    P = o.result("heat in the regulator", (g.Vin - g.Vout) * g.I, "(Vin - Vout)*I")
    Tj = Q(float(g.T_amb.v) + float((P * g.theta).v), g.T_amb.d, parse_unit("degC"))
    o.result("junction temperature", Tj, "T_amb + P*theta")
    o.results.append(f"efficiency = Vout/Vin = {float((g.Vout / g.Vin).v):.0%}")
    room = float(g.Tj_max.v) - float(g.T_amb.v)
    o.result("largest thermal resistance that keeps it cool enough", qty(room, "K") / P, "(Tj_max - T_amb)/P", "K/W")
    if float(Tj.v) > float(g.Tj_max.v):
        o.flag("TOO HOT: it needs a heat sink, or use a buck converter")
    elif float(Tj.v) > float(g.Tj_max.v) - 25:
        o.flag("less than 25 K to spare: too little on a hot day")
    if (g.Vin - g.Vout) < g.dropout:
        o.flag(f"less than the {show(g.dropout)} dropout between input and output: it won't regulate (use a low-dropout type)")


@card("battery_life", "how long a battery lasts", """
capacity A*s: capacity, e.g. 2000 mAh
I_active A: current while working
I_sleep A = 0 A: current while asleep
duty percent = 100%: share of the time it works
usable percent = 80%: usable share of the capacity (age, cold, cut-off voltage)
self_discharge percent = 2%: loss per month
V_bat V: battery voltage (when the load has its own voltage)
V_load V: voltage of the load (with a converter)
eff percent = 90%: converter efficiency""")
def battery(g, o):
    g.need("capacity", "I_active")
    positive(g, "capacity", "I_active", "usable")
    i = o.step("average current", g.I_active * g.duty + g.I_sleep * (Q(1) - g.duty), "I_active*duty + I_sleep*(1 - duty)", "mA")
    if g.V_bat is not None and g.V_load is not None:
        i = o.step("drawn from the battery", i * g.V_load / (g.V_bat * g.eff), "I*V_load/(V_bat*eff)", "mA")
    leak = g.capacity * g.self_discharge / qty(Fraction(3044, 100), "day")
    t = o.result("battery life", g.capacity * g.usable / (i + leak), "capacity*usable/(I + self-discharge)", "h")
    o.results[-1] += f" = {show(t, 4, parse_unit('day'))}"
    o.assume("constant temperature and load; measure the real sleep current, it is often far above the datasheet")
    if float((i / g.capacity).v) * 3600 > 1:
        o.flag("the battery is emptied in under an hour (above 1C): it gives less than its rated capacity, and its maximum current must be checked")


AWG = {n: 0.127 * 92 ** ((36 - n) / 39) for n in range(0, 41)}


@card("wire", "voltage drop and heat in a cable", """
I|current A: current
L|length m: one-way length
A|area m^2: conductor area, e.g. 2.5 mm^2
awg: wire gauge, instead of the area
V V = 230 V: supply voltage
material text = copper: copper or aluminium
limit percent = 3%: allowed voltage drop
T K = 50 degC: conductor temperature""", safety=True)
def wire(g, o):
    g.need("I", "L")
    positive(g, "I", "L", "A", "V")
    al = g.material.lower().startswith("al")
    rho = (0.02826 if al else 0.017241) * (1 + (0.00403 if al else 0.00393) * (float(g.T.v) - 293.15))
    r = o.step("resistivity", qty(rho, "ohm*mm^2/m"), f"{'aluminium' if al else 'annealed copper'} at the conductor temperature", "ohm*mm^2/m")
    need = o.result("area needed for the allowed drop", r * g.L * g.I * 2 / (g.V * g.limit), "2*rho*L*I/(limit*V)", "mm^2")
    size = next((s for s in (0.5, 0.75, 1, 1.5, 2.5, 4, 6, 10, 16, 25, 35, 50, 70, 95, 120, 150, 185, 240) if s >= float(need.v) * 1e6), None)
    o.results.append(f"next standard size: {size:g} mm^2" if size else "no single standard cable is large enough")
    A = g.A
    if A is None and g.awg is not None:
        if int(g.awg.v) not in AWG:
            raise CalcError("awg must be between 0 and 40")
        A = o.step("area", qty(math.pi / 4 * AWG[int(g.awg.v)] ** 2, "mm^2"), f"AWG {int(g.awg.v)}")
    if A is not None:
        R = o.step("resistance there and back", r * g.L * 2 / A, "2*rho*L/A")
        dv = o.result("voltage drop", g.I * R, "I*R", "V")
        pc = float((dv / g.V).v)
        o.results.append(f"that is {pc:.2%} of the supply: " + ("within" if pc <= float(g.limit.v) else "MORE than") + f" the {show(g.limit)} allowed")
        o.result("heat in the cable", g.I ** 2 * R, "I^2*R")
        j = float((g.I / A).v) / 1e6
        if j > 6:
            o.flag(f"{j:.1f} A/mm^2 is a high current density: check the ampacity table of your wiring code, the cable may overheat")
    o.assume("direct current or single phase with power factor near 1 (there and back); the drop alone doesn't make a cable safe: its ampacity, the fuse and the way it is laid must meet the wiring code")


@card("pcb_trace", "width of a circuit board track for a current (IPC-2221)", """
I|current A: current
dT K = 10 K: allowed temperature rise
t|thickness m = 35 um: copper thickness (35 um = 1 oz)
layer text = outer: outer or inner
L|length m: length, for the voltage drop""")
def trace(g, o):
    g.need("I")
    positive(g, "I", "dT", "t")
    inner = g.layer.lower().startswith("in")
    k, i, dt = 0.024 if inner else 0.048, float(g.I.v), float(g.dT.v)
    area = (i / (k * dt ** 0.44)) ** (1 / 0.725)                # in square mils
    o.step("area needed", qty(area * 0.0254 ** 2, "mm^2"), f"(I/({k:g}*dT^0.44))^(1/0.725) square mils", "mm^2")
    w = o.result("track width", qty(area * 0.0254 ** 2, "mm^2") / g.t, "area/thickness", "mm")
    if g.L is not None:
        R = o.result("resistance", qty(0.017241 * (1 + 0.00393 * (5 + dt)), "ohm*mm^2/m") * g.L / (w * g.t), "rho*L/(w*t)", "mohm")
        o.result("voltage drop", R * g.I, "I*R", "mV")
    if i > 35 or not 10 <= dt <= 100 or float(w.v) > 0.01016:
        o.flag("outside the range of the IPC-2221 curves (up to 35 A, 10 to 100 K, 0.4 inch wide)")
    o.assume("IPC-2221 curves for a single track in still air; IPC-2152 is newer and often allows more")


@card("solar", "off-grid solar: panels and battery", """
E|energy J: energy used per day, e.g. 3 kWh
sun s = 4.5 h: full-sun hours per day in the worst month (southern Nigeria about 3.5 to 4.5, north 5 to 6)
eff percent = 70%: efficiency from panel to load
days = 1: days the battery must last without sun
dod percent = 80%: usable depth of the battery (lead-acid 50%, LiFePO4 80%)
V V = 24 V: battery voltage
P_peak W: largest load at one time""", safety=True)
def solar(g, o):
    g.need("E")
    positive(g, "E", "sun", "eff", "dod", "V")
    o.result("panels", g.E / (g.sun * g.eff), "E/(sun hours*efficiency)", "W")
    bat = o.result("battery", g.E * g.days / (g.dod * 0.9), "E*days/(depth*0.9 inverter)", "kWh")
    o.result("battery capacity", bat / g.V, "energy/V", "Ah")
    o.result("charge controller current, at least", g.E / (g.sun * g.eff) * 1.25 / g.V, "1.25*panel power/V")
    if g.P_peak is not None:
        o.result("inverter, at least", g.P_peak * 1.25, "1.25*peak load")
        o.flag("motors, pumps and fridges draw 3 to 7 times their power when they start: the inverter must take that")
    o.assume("sun hours are for a panel tilted well and not shaded; dust and heat are in the 70%")


# ── control, tolerances, software ──
@card("control_loop", "feedback loop: stability, margins and step response, or PID settings", """
num list: numerator of the plant, highest power of s first, e.g. [1] or [2, 1]
den list: denominator, e.g. [1, 3, 2] for s^2 + 3s + 2
Kp = 1: proportional gain
Ki = 0: integral gain (1/s)
Kd = 0: derivative gain (s)
gain list: for tuning: steady gain of the process
tau s: for tuning: time constant of the process
delay s: for tuning: dead time""")
def control(g, o):
    import numpy as np
    if g.den is None:
        if g.gain is None or g.tau is None or g.delay is None:
            raise Need("num and den to check a loop, or gain, tau and delay to get PID settings")
        positive(g, "tau", "delay")
        K, T, L = float(g.gain.v), float(g.tau.v), float(g.delay.v)
        lam = max(L, 0.1 * T)
        kp = T / (K * (lam + L))
        o.results.append(f"PI, robust (SIMC/IMC with closed-loop time {fmt(lam, 3)} s): Kp = {fmt(kp, 4)}, Ti = {fmt(min(T, 4 * (lam + L)), 4)} s, Ki = Kp/Ti = {fmt(kp / min(T, 4 * (lam + L)), 4)} 1/s")
        o.results.append(f"PID, quick (Ziegler-Nichols step method): Kp = {fmt(1.2 * T / (K * L), 4)}, Ti = {fmt(2 * L, 4)} s, Td = {fmt(0.5 * L, 4)} s (expect 20 to 50% overshoot)")
        if L / T > 1:
            o.flag("the dead time is longer than the time constant: PID control will be sluggish")
        if L / T < 0.05:
            o.flag("Ziegler-Nichols gives far too high a gain when the dead time is this short")
        o.assume("process like gain*exp(-delay*s)/(tau*s + 1); start with the robust values and try them carefully")
        return
    num = [float(q.v) for q in (g.num if isinstance(g.num, list) else [g.num] if g.num else [Q(1)])]
    den = [float(q.v) for q in (g.den if isinstance(g.den, list) else [g.den])]
    kp, ki, kd = (float(q.v) for q in (g.Kp, g.Ki, g.Kd))
    if not any(den) or len(num) > len(den):
        raise CalcError("the denominator needs at least the order of the numerator")
    pid = [kd, kp, ki] if ki else [kd, kp]
    ln, ld = np.trim_zeros(np.polymul(num, np.trim_zeros(pid, "f")), "f"), np.polymul(den, [1, 0] if ki else [1])
    if not len(ln):
        raise CalcError("all gains are zero")
    if len(ln) > len(ld):
        raise CalcError("with this derivative gain the loop isn't realisable: add a filter pole to the denominator")
    cl = np.polyadd(ld, ln)
    poles = np.roots(cl)
    o.work.append(f"open loop L(s) = {_poly(ln)} / ({_poly(ld)}); closed loop poles from {_poly(cl)} = 0")
    o.results.append("closed-loop poles: " + ", ".join(fmt(complex(p), 4).split("  (")[0] for p in sorted(poles, key=lambda z: -z.real)))
    stable = bool(np.all(poles.real < -1e-9 * max(1.0, float(np.abs(poles).max()))))
    o.results.append("the closed loop is " + ("STABLE" if stable else "UNSTABLE" if poles.real.max() > 1e-9 else "on the edge of instability"))
    mags = np.abs(np.concatenate([np.roots(ln) if len(ln) > 1 else [], np.roots(ld), poles]))
    mags = mags[mags > 1e-9] if len(mags) else np.array([1.0])
    w = np.logspace(math.log10(mags.min() if len(mags) else 1) - 3, math.log10(mags.max() if len(mags) else 1) + 3, 20001)
    H = np.polyval(ln, 1j * w) / np.polyval(ld, 1j * w)
    mag, ph = np.abs(H), np.unwrap(np.angle(H))
    ph -= 2 * math.pi * round((ph[0] - _start_phase(ln, ld)) / (2 * math.pi))
    margins = []
    for i in np.nonzero(np.diff(np.sign(mag - 1)))[0]:
        t = (0 - math.log(mag[i])) / (math.log(mag[i + 1]) - math.log(mag[i]))
        margins.append((180 + math.degrees(ph[i] + t * (ph[i + 1] - ph[i])), w[i] * (w[i + 1] / w[i]) ** t))
    if margins:
        pm, wc = min(margins)
        o.results.append(f"phase margin {pm:.1f} deg at {fmt(wc, 4)} rad/s")
        if stable and pm < 45:
            o.flag("phase margin below 45 deg: the loop rings; 45 to 60 deg is usual")
    gains = []
    for i in np.nonzero(np.diff(np.floor((ph + math.pi) / (2 * math.pi))))[0]:
        t = 0.5
        target = -math.pi + 2 * math.pi * max(math.floor((ph[i] + math.pi) / (2 * math.pi)), math.floor((ph[i + 1] + math.pi) / (2 * math.pi)))
        if ph[i + 1] != ph[i]:
            t = (target - ph[i]) / (ph[i + 1] - ph[i])
        gains.append((mag[i] * (mag[i + 1] / mag[i]) ** t, w[i] * (w[i + 1] / w[i]) ** t))
    if gains:
        m, wg = max(gains)
        o.results.append(f"gain margin {fmt(1 / m, 4)} times ({-20 * math.log10(m):.1f} dB) at {fmt(wg, 4)} rad/s")
    elif stable:
        o.results.append("gain margin: endless (the phase never reaches -180 deg)")
    if stable:
        from scipy import signal
        slow = float(np.abs(poles.real).min())
        t = np.linspace(0, 12 / slow, 6001)
        _, y = signal.step((ln, cl), T=t)
        end = float(ln[-1] / cl[-1])
        o.results.append(f"step response settles at {fmt(end, 4)} of the target" + (" (no lasting error)" if abs(end - 1) < 1e-9 else f": a lasting error of {(1 - end) * 100:.1f}%"))
        if end:
            z = y / end
            top = float(z.max())
            out = np.nonzero(np.abs(z - 1) > 0.02)[0]
            rise = [t[int(np.argmax(z >= q))] for q in (0.1, 0.9)]
            o.results.append(f"overshoot {max(0.0, top - 1) * 100:.1f}%, rise time (10 to 90%) {fmt(float(rise[1] - rise[0]), 3)} s, settling time (2%) {fmt(float(t[min(out[-1] + 1, len(t) - 1)]) if len(out) else 0.0, 3)} s")
        if not ki and abs(end - 1) > 0.01:
            o.flag("without an integral part (Ki) an error remains")
    o.assume("linear, continuous, unity feedback, PID = Kp + Ki/s + Kd*s; delays, sampling and actuator limits make it worse")


def _poly(c) -> str:
    n = len(c) - 1
    out = " + ".join((fmt(float(x), 5) if x != 1 or i == n else "") + ("" if i == n else ("*" if x != 1 else "") + ("s" if n - i == 1 else f"s^{n - i}")) for i, x in enumerate(c) if x)
    return out.replace("+ -", "- ") or "0"


def _start_phase(num, den) -> float:
    """The phase at very low frequency, by counting poles at zero."""
    import numpy as np
    low = [next((float(c) for c in reversed(p) if c), 1.0) for p in (np.atleast_1d(num), np.atleast_1d(den))]
    zeros = [next((i for i, c in enumerate(reversed(list(np.atleast_1d(p)))) if c), 0) for p in (num, den)]
    return (zeros[0] - zeros[1]) * math.pi / 2 - (math.pi if low[0] * low[1] < 0 else 0.0)


@card("tolerance_stack", "tolerances adding up along a chain of dimensions", """
sizes m: nominal sizes with their sign, e.g. [50, -20, -29.8] mm
tol m: plus/minus tolerance of each, e.g. [0.1, 0.05, 0.05] mm
low m: smallest allowed gap
high m: largest allowed gap
sigma = 3: how many standard deviations each tolerance stands for""")
def stack(g, o):
    g.need("sizes", "tol")
    s, t = (x if isinstance(x, list) else [x] for x in (g.sizes, g.tol))
    if len(t) == 1:
        t = t * len(s)
    if len(s) != len(t):
        raise CalcError("give one tolerance for each size")
    s, t, k = [float(q.v) for q in s], [abs(float(q.v)) for q in t], float(g.sigma.v)
    nom, wc, rss = math.fsum(s), math.fsum(t), math.sqrt(math.fsum(x * x for x in t))
    u = parse_unit("mm")
    mm = lambda v: show(Q(0 if abs(v) < 1e-9 * wc else v, u.d, u), 5)
    o.results += [f"nominal = sum of the sizes = {mm(nom)}", f"worst case = sum of the tolerances: +- {mm(wc)}, so {mm(nom - wc)} to {mm(nom + wc)}",
                  f"statistical = root of the sum of squares: +- {mm(rss)}, so {mm(nom - rss)} to {mm(nom + rss)} ({math.erf(k / math.sqrt(2)):.2%} of assemblies)"]
    if g.low is not None or g.high is not None:
        lo, hi = (float(q.v) if q is not None else x for q, x in ((g.low, -math.inf), (g.high, math.inf)))
        ok = nom - wc >= lo - 1e-12 and nom + wc <= hi + 1e-12
        sd = rss / k
        phi = lambda z: 0.5 * math.erfc(-z / math.sqrt(2))
        bad = (phi((lo - nom) / sd) + 1 - phi((hi - nom) / sd)) if sd else 0.0 if lo <= nom <= hi else 1.0
        o.results.append("worst case: " + ("always fits" if ok else "can fall OUTSIDE the limits"))
        o.results.append(f"statistical: about {bad * 1e6:.0f} in a million fall outside" + (f", Cpk = {min(hi - nom, nom - lo) / (3 * sd):.2f}" if sd else ""))
    i = max(range(len(t)), key=lambda n: t[n])
    o.results.append(f"the largest share comes from size {i + 1} ({mm(s[i])}): {t[i] ** 2 / rss ** 2:.0%} of the variation" if rss else "no tolerance at all")
    o.assume(f"the statistical result needs independent parts, centred on their nominal size, normally spread, with the tolerance at {k:g} standard deviations; if parts are sorted or a tool has worn to one side, use the worst case")


@card("queue", "requests, servers and waiting (M/M/c queue): load, delay, servers needed", """
rate 1/s: arrivals, e.g. 120 1/s or 5000 1/min
service s: average time to serve one, e.g. 50 ms
servers|c = 1: number of servers, workers or threads
target s: wanted average time in the system (then the servers needed are given)""")
def queue(g, o):
    g.need("rate", "service")
    positive(g, "rate", "service", "servers")
    lam, S = float(g.rate.v), float(g.service.v)
    a = lam * S
    o.work.append(f"offered load = rate*service = {fmt(a, 4)} servers kept busy (Little's law)")

    def wait(c):                       # Erlang C, the way that doesn't overflow
        b = 1.0
        for n in range(1, c + 1):
            b = a * b / (n + a * b)
        pw = b / (1 - a / c * (1 - b))
        return pw, pw * S / (c - a)
    c = int(g.servers.v)
    if a >= 1e6 or c > 1e6:
        raise CalcError("too large for this queue model")
    sec = parse_unit("ms")
    if a >= c:
        o.results.append(f"OVERLOADED: {c} server(s) at {a / c:.0%} load, the queue grows without end; at least {math.floor(a) + 1} are needed")
    else:
        pw, wq = wait(c)
        o.results.append(f"load per server {a / c:.1%}; {pw:.1%} of the requests have to wait")
        o.results.append(f"average wait {show(Q(wq, units._d(s=1), sec), 4)}, average time in the system {show(Q(wq + S, units._d(s=1), sec), 4)}, on average {fmt(lam * (wq + S), 4)} requests inside")
        p95 = 0.0 if pw < 0.05 else S / (c - a) * math.log(pw / 0.05)
        o.results.append(f"95% wait less than {show(Q(p95, units._d(s=1), sec), 4)}")
        if a / c > 0.8:
            o.flag("above 80% load small peaks cause long queues")
    if g.target is not None:
        if float(g.target.v) <= S:
            raise CalcError("the target is shorter than the service time itself: no number of servers can do that")
        n = math.floor(a) + 1
        while wait(n)[1] + S > float(g.target.v):
            n += 1
        o.results.append(f"servers needed for {show(g.target)}: {n} (load {a / n:.0%})")
    o.assume("requests come at random and independently (Poisson), service times vary exponentially, one shared queue, a steady rate; real traffic comes in bursts, so leave room")


@card("availability", "uptime of a system of parts", """
parts percent: availability of each part, e.g. [99.9, 99.95] %
arrangement text = series: series (all needed) or parallel (one is enough)
mtbf s: mean time between failures (instead of parts)
mttr s: mean time to repair
copies = 1: identical copies in parallel (with mtbf and mttr)""")
def availability(g, o):
    if g.parts is None:
        g.need("mtbf", "mttr")
        a = float((g.mtbf / (g.mtbf + g.mttr)).v)
        o.step("one part", Q(a, (), parse_unit("percent")), "MTBF/(MTBF + MTTR)")
        out = 1 - (1 - a) ** int(g.copies.v)
    else:
        p = [float(q.v) for q in (g.parts if isinstance(g.parts, list) else [g.parts])]
        if any(not 0 <= x <= 1 for x in p):
            raise CalcError("each availability lies between 0 and 100% (write 99.9%, not 99.9)")
        par = g.arrangement.lower().startswith("par")
        out = 1 - math.prod(1 - x for x in p) if par else math.prod(p)
        o.work.append("parallel: 1 - product of (1 - a)" if par else "series: product of the availabilities")
    o.results.append(f"availability = {out * 100:.6g}%")
    down = (1 - out) * 8766
    o.results.append(f"downtime: about {fmt(down, 3)} h a year = {fmt(down * 60 / 12, 3)} min a month")
    o.assume("parts fail independently: shared power, network, software bugs and bad releases break that, and are the usual cause of real outages")
