"""Reference data for the science tools: physical constants (CODATA, from scipy), the periodic table, common engineering materials,
water and air; and the chemistry that needs the periodic table (formulas, balancing). Each answer names its source."""
from __future__ import annotations

import difflib
import json
import math
import re
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

from . import science_units as units
from .science_units import Q, U, UnitError, fmt, parse_unit, show

DATA_DIR = Path(__file__).resolve().parent.parent / "data_science"


@lru_cache(None)
def _load(name: str) -> dict:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


@lru_cache(None)
def elements() -> dict[str, list]:
    return {r[1]: r for r in _load("elements.json")["elements"]}


# ── constants ──
def codata(name: str) -> Q:
    from scipy.constants import physical_constants
    v, unit_text, err = physical_constants[name]
    u = parse_unit(unit_text) if unit_text else U(Fraction(1), (), "")
    q = Q(Fraction(repr(v)) * u.f, u.d, u if u.text else None)
    return q if not err else units.measured(q.v, err * float(u.f), q.d, q.u)


def find_constants(text: str, most: int = 4) -> list[str]:
    """Lines like 'Planck constant = 6.62607015e-34 J Hz^-1 (exact)'."""
    from scipy.constants import physical_constants
    q = re.sub(r"[^a-z0-9 ]", " ", (text or "").lower().replace("'s", ""))
    q = re.sub(r"\b(the|value|of|constant|exact|what|is|codata|in|si|a|an|and)\b", " ", q)
    q = {"gravitational": "newtonian gravitation", "gravitation": "newtonian gravitation", "gas": "molar gas", "ideal gas": "molar gas", "universal gas": "molar gas",
         "speed light": "speed light vacuum", "boltzmann": "boltzmann", "coulomb": "vacuum electric permittivity", "permittivity": "vacuum electric permittivity",
         "permeability": "vacuum mag permeability", "vacuum permeability": "vacuum mag permeability", "vacuum permittivity": "vacuum electric permittivity",
         "electron charge": "elementary charge", "gravity": "standard acceleration gravity", "g": "standard acceleration gravity", "standard gravity": "standard acceleration gravity",
         "avogadro number": "avogadro", "stefan boltzmann": "stefan boltzmann", "amu": "atomic mass"}.get(" ".join(q.split()), q).split()
    if not q:
        return []
    hits = []
    for name, (_, unit_text, _) in physical_constants.items():
        if any(w in name for w in ("90", "x unit", "lattice", "natural unit", "Hartree", "hartree")) and not {"90", "hartree", "natural", "lattice"} & set(q):
            continue
        words = re.findall(r"[a-z0-9]+", name.lower())
        if all(any(w.startswith(p) for w in words) for p in q):
            hits.append((len(words) if set(words) != set(q) else 0, name))
    if hits and min(hits)[0] == 0:                 # exactly this one was asked for
        hits = [h for h in hits if h[0] == 0]
    out, seen = [], set()
    for _, name in sorted(hits):
        v, unit_text, err = physical_constants[name]
        if (v, unit_text) in seen:
            continue
        seen.add((v, unit_text))
        up = " ".join(w for w in unit_text.split() if "^-" not in w)
        down = [re.sub(r"\^-(?=\d)", "^", w).removesuffix("^1") for w in unit_text.split() if "^-" in w]
        nice = (up or "1") + ("/" + (down[0] if len(down) == 1 else f"({'*'.join(down)})") if down else "") if unit_text else ""
        out.append(f"{name} = {v!r} {nice.replace(' ', '*')}".strip() + (f" \u00b1 {err!r}" if err else " (exact)"))
        if len(out) >= most:
            break
    return out


# ── elements and formulas ──
def element(text: str) -> list | None:
    t = (text or "").strip()
    e = elements()
    if t in e:
        return e[t]
    low = {"aluminum": "aluminium", "cesium": "caesium", "sulphur": "sulfur"}.get(t.lower(), t.lower())
    for r in e.values():
        if r[2].lower() == low or t.isdigit() and int(t) == r[0]:
            return r
    return None


def describe_element(r: list) -> str:
    z, s, n, w, rho, melt, boil = r
    out = f"{n} ({s}), element {z}: atomic weight {w}" + (" (mass number of a long-lived isotope: it has no standard weight)" if w.startswith("[") else " g/mol")
    if rho:
        out += f"; density {rho:g} g/cm^3" + (" (gas, 0 degC, 1 atm)" if rho < 0.02 else "")
    if melt is not None:
        out += f"; melts at {melt:g} degC"
    if boil is not None:
        out += f"; boils at {boil:g} degC"
    if s in ("C", "As"):
        out += "; turns straight into gas at 1 atm (sublimes) instead of melting"
    return out


def weight_of(symbol: str) -> Fraction:
    r = elements().get(symbol)
    if r is None:
        raise UnitError(f"there is no element {symbol}" + (" (capital letters matter: Co is cobalt, CO is carbon monoxide)" if symbol else ""))
    return Fraction(r[3].strip("[]"))


def atoms_of(formula: str) -> dict[str, int]:
    """{'H': 2, 'S': 1, 'O': 4} of a formula; brackets, hydrates (CuSO4*5H2O) and charges (SO4^2-) are understood. The charge is
    left under the key '+'."""
    f = re.sub(r"\s|\((s|l|g|aq)\)$", "", (formula or "").strip().translate(str.maketrans("\u2080\u2081\u2082\u2083\u2084\u2085\u2086\u2087\u2088\u2089", "0123456789")))
    f = f.translate(units.SUPER).replace("\u207a", "+").replace("[", "(").replace("]", ")")
    charge = 0
    if f in ("e-", "e^-"):
        return {"+": -1}
    m = re.search(r"\^\(?(\d*)([+-])\)?$|\^?([+-])(\d*)$", f)
    if m:
        n, s = (m.group(1), m.group(2)) if m.group(2) else (m.group(4), m.group(3))
        charge, f = int(n or 1) * (1 if s == "+" else -1), f[:m.start()]
    out: dict[str, int] = {}
    for part in re.split(r"[\u00b7*.\u2022]", f):
        k = re.match(r"\d+(?=[A-Z(])", part)
        times, part = (int(k.group(0)), part[k.end():]) if k else (1, part)
        stack: list[dict] = [{}]
        i = 0
        while i < len(part):
            t = re.match(r"([A-Z][a-z]?)(\d*)|(\()|\)(\d*)", part[i:])
            if not t:
                raise UnitError(f"I can't read the formula {formula!r} at {part[i:]!r}. Write it like H2SO4 or Ca(OH)2, capitals matter")
            if t.group(1):
                sym = t.group(1)
                if sym not in elements() and sym[0] in elements() and len(sym) == 2:
                    raise UnitError(f"there is no element {sym} in {formula!r}: capitals matter")
                weight_of(sym)
                stack[-1][sym] = stack[-1].get(sym, 0) + int(t.group(2) or 1)
            elif t.group(3):
                stack.append({})
            else:
                if len(stack) < 2:
                    raise UnitError(f"a bracket in {formula!r} was never opened")
                top, n = stack.pop(), int(t.group(4) or 1)
                for s, c in top.items():
                    stack[-1][s] = stack[-1].get(s, 0) + c * n
            i += t.end()
        if len(stack) != 1 or not part:
            raise UnitError(f"I can't read the formula {formula!r}: check its brackets")
        for s, c in stack[0].items():
            out[s] = out.get(s, 0) + c * times
    if charge:
        out["+"] = charge
    return out


def molar_mass(formula: str) -> Q:
    total = sum((weight_of(s) * n for s, n in atoms_of(formula).items() if s != "+"), Fraction(0))
    u = parse_unit("g/mol")
    return Q(total * u.f, u.d, u)


def balance(text: str) -> str:
    """'C3H8 + O2 -> CO2 + H2O' with the smallest whole numbers in front."""
    t = re.sub(r"\u2192|\u21cc|<=>|=>|-->|=", "->", text)
    if t.count("->") != 1:
        raise UnitError('write the reaction with one arrow: "C3H8 + O2 -> CO2 + H2O"')

    def side(s):
        return [re.sub(r"^\d+\s*(?=[A-Z(])", "", p.strip()) for p in re.split(r"\s\+\s|(?<=[\w)])\+(?=[A-Z(])", s) if p.strip()]
    left, right = (side(s) for s in t.split("->"))
    if not left or not right:
        raise UnitError("both sides of the reaction need at least one substance")
    parts = [atoms_of(f) for f in left + right]
    names = sorted({s for p in parts for s in p})
    for s in names:
        if s != "+" and (not any(s in p for p in parts[:len(left)]) or not any(s in p for p in parts[len(left):])):
            raise UnitError(f"{s} stands on one side only, so this can't be balanced: a substance is missing or wrong")
    rows = [[Fraction(p.get(s, 0) * (1 if i < len(left) else -1)) for i, p in enumerate(parts)] for s in names]
    piv, n = [], len(parts)
    for c in range(n):
        k = next((i for i in range(len(piv), len(rows)) if rows[i][c]), None)
        if k is None:
            continue
        r = len(piv)
        rows[r], rows[k] = rows[k], rows[r]
        rows[r] = [x / rows[r][c] for x in rows[r]]
        for i in range(len(rows)):
            if i != r and rows[i][c]:
                f = rows[i][c]
                rows[i] = [x - f * y for x, y in zip(rows[i], rows[r], strict=True)]
        piv.append(c)
    free = [c for c in range(n) if c not in piv]
    if not free:
        raise UnitError("this reaction can't be balanced: a substance is missing or a formula is wrong")
    if len(free) > 1:
        raise UnitError("this reaction can be balanced in many ways: it is really several reactions at once. Split it up")
    v = [Fraction(0)] * n
    v[free[0]] = Fraction(1)
    for r, c in enumerate(piv):
        v[c] = -rows[r][free[0]]
    lcm = math.lcm(*(x.denominator for x in v))
    ints = [int(x * lcm) for x in v]
    g = math.gcd(*ints)
    ints = [x // g for x in ints]
    if all(x <= 0 for x in ints):
        ints = [-x for x in ints]
    if any(x <= 0 for x in ints):
        raise UnitError("this reaction can't be balanced as written: a substance would have to change sides")
    for s in names:                               # counted again, atom by atom
        if sum(k * p.get(s, 0) * (1 if i < len(left) else -1) for i, (k, p) in enumerate(zip(ints, parts, strict=True))):
            raise UnitError("the balancing went wrong")

    def join(names_, nums):
        return " + ".join((f"{k} " if k > 1 else "") + f for k, f in zip(nums, names_, strict=True))
    return f"{join(left, ints[:len(left)])} -> {join(right, ints[len(left):])}"


# ── materials and fluids ──
_KEYS = ["E", "nu", "yield", "ultimate", "density", "k", "cp", "alpha"]
_UNIT = {"E": "GPa", "nu": "", "yield": "MPa", "ultimate": "MPa", "density": "kg/m^3", "k": "W/(m*K)", "cp": "J/(kg*K)", "alpha": "um/(m*K)"}


def material(text: str) -> dict | None:
    """{'name', 'note', 'E': Q, 'yield': Q or None, ...}"""
    rows = _load("materials.json")["materials"]
    want = re.sub(r"[^a-z0-9/.%\- ]", " ", (text or "").lower()).strip()
    if not want:
        return None
    best, score = None, 0.0
    words = {w for w in re.split(r"[ ]+", want) if w not in ("grade", "aisi", "type", "alloy", "the", "of", "and", "properties", "material")}
    for r in rows:
        names = set(re.split(r"[ ]+", (r[0] + " " + r[1]).lower()))
        full = set(names) | {p for n in names for p in n.split("-")}
        if want in (r[0].lower(), *r[1].split("  ")):
            best, score = r, 99
            break
        s = sum(1.0 + 0.5 * any(c.isdigit() for c in w) for w in words if w in full) / (sum(1.0 + 0.5 * any(c.isdigit() for c in w) for w in words) or 1)
        if any(any(c.isdigit() for c in w) and w not in full for w in words):       # a grade it doesn't have isn't that material
            continue
        if s > score:
            best, score = r, s
    if best is None or score < 0.6:
        return None
    out = {"name": best[0], "note": best[-1]}
    for key, v in zip(_KEYS, best[2:10], strict=True):
        u = parse_unit(_UNIT[key])
        out[key] = None if v is None else Q(Fraction(repr(v)) * u.f, u.d, u if u.text else None)
    return out


def describe_material(m: dict) -> str:
    label = {"E": "E (Young's modulus)", "nu": "Poisson's ratio", "yield": "yield strength", "ultimate": "ultimate strength", "density": "density", "k": "thermal conductivity",
             "cp": "specific heat", "alpha": "thermal expansion"}
    return f"{m['name']}: " + "; ".join(f"{label[k]} {show(m[k])}" for k in _KEYS if m[k] is not None) + f". Note: {m['note']}."


def fluid(text: str, temperature: Q | None = None) -> dict | None:
    """Water or air at 1 atm and a temperature, from the table (straight lines between the rows)."""
    low = (text or "").lower()
    name = "water" if "water" in low and "sea" not in low else "air" if re.search(r"\bair\b", low) else ""
    if not name:
        return None
    t = _load("materials.json")[name]
    T = 20.0 if temperature is None else float(temperature.v) - 273.15
    rows = t["rows"]
    if not rows[0][0] - 1e-6 <= T <= rows[-1][0] + 1e-6:
        raise UnitError(f"my table for {name} goes from {rows[0][0]} to {rows[-1][0]} degC at 1 atm; {fmt(T, 4)} degC is outside it")
    for a, b in zip(rows, rows[1:], strict=False):
        if T <= b[0] + 1e-9:
            f = (T - a[0]) / (b[0] - a[0])
            v = [x + f * (y - x) if n != 2 else math.exp(math.log(x) + f * (math.log(y) - math.log(x))) for n, (x, y) in enumerate(zip(a, b, strict=True))]
            break
    keys = [("density", "kg/m^3"), ("viscosity", "mPa*s"), ("k", "W/(m*K)"), ("cp", "J/(kg*K)"), ("vapour_pressure", "kPa")]
    out = {"name": f"{name} at {fmt(T, 4)} degC, 1 atm", "source": t["source"]}
    for (key, un), val in zip(keys, v[1:], strict=False):
        u = parse_unit(un)
        out[key] = Q(val * float(u.f), u.d, u)
    return out


def look_up(text: str, calc=None) -> str:
    """The answer to science_data(find=...): constants, elements, compounds, materials, water and air."""
    want = (text or "").strip()
    if not want:
        return "Error: say what to look up, e.g. 'Planck constant', 'copper', 'aluminium 6061', 'water at 60 degC', 'H2SO4'."
    out = []
    t = re.search(r"(-?\d+(?:\.\d+)?)\s*(\u00b0\s*C|deg\s*C|degC|C\b|K\b|\u00b0\s*F|degF|F\b)", want)
    try:
        temp = None
        if t:
            n = Fraction(t.group(1))
            un = t.group(2)
            temp = Q(n if "K" in un else n + Fraction("273.15") if "C" in un else (n + Fraction("459.67")) * Fraction(5, 9), units._d(K=1))
        f = fluid(want, temp)
        if f:
            out.append(f"{f['name']}: " + "; ".join(f"{k.replace('_', ' ')} {show(q, 4)}" for k, q in f.items() if isinstance(q, Q)) + f". Source: {f['source']}.")
    except UnitError as e:
        out.append(str(e))
    e = element(want)
    if e:
        out.append(describe_element(e) + ". Source: IUPAC/CIAAW 2021 (weight), CRC-type handbook values (the rest).")
    m = material(want)
    if m and not (e and e[2].lower() not in m["name"].lower()):
        out.append(describe_material(m) + " Source: " + _load("materials.json")["source"])
    if not out or re.search(r"constant|speed of light|mass|charge|magneton|radius", want, re.I):
        got = find_constants(want)
        if got:
            out.append("CODATA 2022 (through scipy): " + "; ".join(got) + ".")
    if not out and re.fullmatch(r"[A-Z(\[][\w()\[\]*\u00b7.^+-]*", want):
        try:
            out.append(f"{want}: molar mass {show(molar_mass(want), 6)} (IUPAC 2021 weights).")
        except UnitError as err:
            out.append(str(err))
    if not out:
        names = [r[0] for r in _load("materials.json")["materials"]]
        near = difflib.get_close_matches(want.lower(), [n.lower() for n in names] + [r[2].lower() for r in elements().values()], 4, 0.45)
        return (f"I have no entry for '{want}'" + (f" (closest: {', '.join(near)})" if near else "") + ". I have CODATA constants, all elements, "
                f"{len(names)} engineering materials ({', '.join(names[::5])}...), water and air. Look it up with web_search and name the source; don't guess a value.")
    return "\n".join(out)
