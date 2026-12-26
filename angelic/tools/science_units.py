"""Quantities for science.py: a number with its unit and its uncertainty.

Small free models get arithmetic, unit conversions and error bars wrong when they do them in their heads, so all three
live here. A quantity is kept in SI base units; dimensions are checked at every step (adding metres to seconds is an
error, not a number); whole numbers and typed decimals stay exact as long as they can; uncertainties remember which
measurement they came from, so x - x is exactly 0 and x*x isn't x*y."""
from __future__ import annotations

import cmath
import itertools
import math
import re
from fractions import Fraction


class UnitError(ValueError):
    """Something about units or dimensions that doesn't fit; the text is written for the model to act on."""


BASES = ("kg", "m", "s", "A", "K", "mol", "cd", "bit", "NGN", "USD", "EUR", "GBP")
Dims = tuple           # sorted ((base, power), ...)


def _dims(d: dict) -> Dims:
    return tuple(sorted((k, v) for k, v in d.items() if v))


def dmul(a: Dims, b: Dims, sign: int = 1) -> Dims:
    if not b:
        return a
    d = dict(a)
    for k, v in b:
        d[k] = d.get(k, 0) + sign * v
    return _dims(d)


def dpow(a: Dims, n) -> Dims:
    return _dims({k: v * n for k, v in a}) if a else a


def _d(**kw) -> Dims:
    return _dims({k: Fraction(v) for k, v in kw.items()})


F = Fraction
FORCE, ENERGY = _d(kg=1, m=1, s=-2), _d(kg=1, m=2, s=-2)
PRESSURE, POWER = _d(kg=1, m=-1, s=-2), _d(kg=1, m=2, s=-3)
PI = F(math.pi)
LB, INCH, G0 = F("0.45359237"), F("0.0254"), F("9.80665")
LBF = LB * G0

# name: (factor to SI, dimensions, may take SI prefixes, other spellings)
_UNITS: dict[str, tuple] = {
    "m": (1, _d(m=1), 1, "meter metre meters metres"),
    "g": (F(1, 1000), _d(kg=1), 1, "gram grams gramme"),
    "s": (1, _d(s=1), 1, "sec secs second seconds"),
    "A": (1, _d(A=1), 1, "amp amps ampere amperes"),
    "K": (1, _d(K=1), 1, "kelvin kelvins deltaC delta_degC"),
    "mol": (1, _d(mol=1), 1, "mole moles"),
    "cd": (1, _d(cd=1), 0, "candela"),
    "lm": (1, _d(cd=1), 0, "lumen lumens"),
    "lx": (1, _d(cd=1, m=-2), 0, "lux"),
    "rad": (1, (), 1, "radian radians"),
    "sr": (1, (), 0, "steradian"),
    "deg": (PI / 180, (), 0, "\u00b0 degree degrees"),
    "arcmin": (PI / 10800, (), 0, ""),
    "arcsec": (PI / 648000, (), 0, ""),
    "rev": (2 * PI, (), 0, "turn turns revolution revolutions"),
    "Hz": (1, _d(s=-1), 1, "hertz hz"),
    "rpm": (2 * PI / 60, _d(s=-1), 0, "RPM"),
    "N": (1, FORCE, 1, "newton newtons"),
    "Pa": (1, PRESSURE, 1, "pascal pascals"),
    "J": (1, ENERGY, 1, "joule joules"),
    "W": (1, POWER, 1, "watt watts"),
    "V": (1, _d(kg=1, m=2, s=-3, A=-1), 1, "volt volts"),
    "VA": (1, POWER, 1, "var VAR"),
    "ohm": (1, _d(kg=1, m=2, s=-3, A=-2), 1, "\u03a9 \u2126 ohms Ohm Ohms"),
    "S": (1, _d(kg=-1, m=-2, s=3, A=2), 1, "siemens"),
    "F": (1, _d(kg=-1, m=-2, s=4, A=2), 1, "farad farads"),
    "H": (1, _d(kg=1, m=2, s=-2, A=-2), 1, "henry henries"),
    "C": (1, _d(s=1, A=1), 1, "coulomb coulombs"),
    "T": (1, _d(kg=1, s=-2, A=-1), 1, "tesla"),
    "Wb": (1, _d(kg=1, m=2, s=-2, A=-1), 1, "weber"),
    "gauss": (F(1, 10000), _d(kg=1, s=-2, A=-1), 0, ""),
    "Bq": (1, _d(s=-1), 1, "becquerel"),
    "Ci": (F(37 * 10 ** 9), _d(s=-1), 1, "curie"),
    "Gy": (1, _d(m=2, s=-2), 1, "gray"),
    "Sv": (1, _d(m=2, s=-2), 1, "sievert"),
    # length, area, volume
    "in": (INCH, _d(m=1), 0, "inch inches"),
    "ft": (INCH * 12, _d(m=1), 0, "foot feet"),
    "yd": (INCH * 36, _d(m=1), 0, "yard yards"),
    "mi": (F("1609.344"), _d(m=1), 0, "mile miles"),
    "nmi": (F(1852), _d(m=1), 0, ""),
    "mil": (INCH / 1000, _d(m=1), 0, "mils thou"),
    "micron": (F(1, 10 ** 6), _d(m=1), 0, "microns"),
    "angstrom": (F(1, 10 ** 10), _d(m=1), 0, "\u00c5 \u212b"),
    "au": (F(149597870700), _d(m=1), 0, "AU"),
    "ly": (F(9460730472580800), _d(m=1), 0, "lightyear"),
    "pc": (F(149597870700) * 648000 / PI, _d(m=1), 1, "parsec"),
    "ha": (F(10000), _d(m=2), 0, "hectare hectares"),
    "acre": (F("4046.8564224"), _d(m=2), 0, "acres"),
    "L": (F(1, 1000), _d(m=3), 1, "l liter litre liters litres"),
    "cc": (F(1, 10 ** 6), _d(m=3), 0, ""),
    "gal": (F("0.003785411784"), _d(m=3), 0, "gallon gallons"),
    "bbl": (F("0.158987294928"), _d(m=3), 0, "barrel barrels"),
    # mass
    "t": (F(1000), _d(kg=1), 0, "tonne tonnes"),
    "lb": (LB, _d(kg=1), 0, "lbs lbm pound pounds"),
    "oz": (LB / 16, _d(kg=1), 0, "ounce ounces"),
    "slug": (LBF / (INCH * 12), _d(kg=1), 0, "slugs"),
    "u": (F("1.66053906892e-27"), _d(kg=1), 0, "amu Da"),
    # time
    "min": (F(60), _d(s=1), 0, "mins minute minutes"),
    "h": (F(3600), _d(s=1), 0, "hr hrs hour hours"),
    "day": (F(86400), _d(s=1), 0, "days d"),
    "week": (F(604800), _d(s=1), 0, "weeks"),
    "year": (F(31557600), _d(s=1), 0, "years yr yrs"),
    # force, pressure, energy, power
    "lbf": (LBF, FORCE, 0, ""),
    "kip": (LBF * 1000, FORCE, 0, "kips"),
    "kgf": (G0, FORCE, 0, ""),
    "dyn": (F(1, 10 ** 5), FORCE, 0, "dyne"),
    "bar": (F(100000), PRESSURE, 1, "bars"),
    "atm": (F(101325), PRESSURE, 0, ""),
    "psi": (LBF / INCH ** 2, PRESSURE, 0, "PSI"),
    "ksi": (LBF * 1000 / INCH ** 2, PRESSURE, 0, "KSI"),
    "mmHg": (F("133.322387415"), PRESSURE, 0, ""),
    "Torr": (F(101325, 760), PRESSURE, 0, "torr"),
    "eV": (F("1.602176634e-19"), ENERGY, 1, ""),
    "cal": (F("4.184"), ENERGY, 1, "calorie calories"),
    "Btu": (F("1055.05585262"), ENERGY, 0, "BTU btu"),
    "Wh": (F(3600), ENERGY, 1, ""),
    "erg": (F(1, 10 ** 7), ENERGY, 0, ""),
    "therm": (F("105505585.262"), ENERGY, 0, ""),
    "hp": (LBF * 12 * INCH * 550, POWER, 0, "HP horsepower"),
    "Ah": (F(3600), _d(s=1, A=1), 1, ""),
    # speed, flow, viscosity
    "mph": (F("0.44704"), _d(m=1, s=-1), 0, ""),
    "kph": (F(5, 18), _d(m=1, s=-1), 0, "kmh"),
    "mpg": (F("1609.344") / F("0.003785411784"), _d(m=-2), 0, ""),
    "knot": (F(1852, 3600), _d(m=1, s=-1), 0, "knots kn"),
    "gpm": (F("0.003785411784") / 60, _d(m=3, s=-1), 0, "GPM"),
    "cfm": ((INCH * 12) ** 3 / 60, _d(m=3, s=-1), 0, "CFM"),
    "lpm": (F(1, 60000), _d(m=3, s=-1), 0, "LPM"),
    "poise": (F(1, 10), _d(kg=1, m=-1, s=-1), 0, ""),
    "cP": (F(1, 1000), _d(kg=1, m=-1, s=-1), 0, ""),
    "cSt": (F(1, 10 ** 6), _d(m=2, s=-1), 0, ""),
    # chemistry
    "M": (F(1000), _d(mol=1, m=-3), 1, "molar"),
    # counting and shares
    "percent": (F(1, 100), (), 0, "% pct"),
    "ppm": (F(1, 10 ** 6), (), 0, ""),
    "ppb": (F(1, 10 ** 9), (), 0, ""),
    "strain": (1, (), 1, ""),
    # information
    "bit": (1, _d(bit=1), 1, "bits"),
    "B": (F(8), _d(bit=1), 1, "byte bytes"),
    "bps": (1, _d(bit=1, s=-1), 1, ""),
    # money (no exchange rates: each is a dimension of its own, so they can't be mixed by accident)
    "NGN": (1, _d(NGN=1), 0, "naira \u20a6"),
    "USD": (1, _d(USD=1), 0, "dollars"),
    "EUR": (1, _d(EUR=1), 0, "euros"),
    "GBP": (1, _d(GBP=1), 0, ""),
}
_PREFIX = {"Q": 30, "R": 27, "Y": 24, "Z": 21, "E": 18, "P": 15, "T": 12, "G": 9, "M": 6, "k": 3, "h": 2, "da": 1, "d": -1, "c": -2,
           "m": -3, "u": -6, "\u00b5": -6, "\u03bc": -6, "n": -9, "p": -12, "f": -15, "a": -18, "z": -21, "y": -24}
_BINARY = {"Ki": 10, "Mi": 20, "Gi": 30, "Ti": 40, "Pi": 50}
# offset temperatures: (factor, offset in kelvin)
TEMPS = {"degC": (F(1), F("273.15")), "degF": (F(5, 9), F("459.67") * F(5, 9))}
_TEMP_NAMES = {"degC": "degC", "\u00b0C": "degC", "\u2103": "degC", "celsius": "degC", "Celsius": "degC", "oC": "degC", "deg_C": "degC",
               "degF": "degF", "\u00b0F": "degF", "\u2109": "degF", "fahrenheit": "degF", "Fahrenheit": "degF", "deg_F": "degF"}
# what people write by mistake, and it can only mean one thing
_SLIPS = {"KN": "kN", "Kn": "kN", "KG": "kg", "Kg": "kg", "KM": "km", "Km": "km", "KW": "kW", "Kw": "kW", "kw": "kW", "KWh": "kWh", "kwh": "kWh",
          "KWH": "kWh", "KPa": "kPa", "Kpa": "kPa", "kpa": "kPa", "Mpa": "MPa", "mpa": "MPa", "MPA": "MPa", "Gpa": "GPa", "gpa": "GPa",
          "GPA": "GPa", "KJ": "kJ", "Kj": "kJ", "kj": "kJ", "KHz": "kHz", "khz": "kHz", "Mhz": "MHz", "mhz": "MHz", "Ghz": "GHz",
          "ghz": "GHz", "KV": "kV", "Kv": "kV", "ML": "mL", "MM": "mm", "CM": "cm", "mah": "mAh", "MAH": "mAh", "mAH": "mAh",
          "uf": "uF", "nf": "nF", "pf": "pF", "KB": "kB", "Kbps": "kbps", "kohm": "kohm", "kOhm": "kohm", "Kohm": "kohm",
          "Mohm": "Mohm", "MOhm": "Mohm", "ev": "eV", "Mev": "MeV", "Lb": "lb", "LB": "lb", "Ft": "ft", "psig": "psi", "psia": "psi"}
_ALIAS = {}
for _n, (_f, _dm, _p, _names) in _UNITS.items():
    for _a in _names.split():
        _ALIAS[_a] = _n
_cache: dict[str, tuple | None] = {}


def unit(name: str) -> tuple | None:
    """(factor to SI, dimensions, tidy name) of a unit symbol, or None."""
    if name in _cache:
        return _cache[name]
    got = _find(name)
    if len(_cache) < 5000:
        _cache[name] = got
    return got


def _find(name: str):
    if name in _TEMP_NAMES:               # inside a compound (W/(m degC)) a degree is just the size of a step
        t = _TEMP_NAMES[name]
        return TEMPS[t][0], _d(K=1), t
    base = name if name in _UNITS else _ALIAS.get(name)
    if base:
        f, d, _, _ = _UNITS[base]
        return F(f), d, base
    for p, ten in _PREFIX.items():
        rest = name[len(p):]
        if name.startswith(p) and rest:
            b = rest if rest in _UNITS else _ALIAS.get(rest)
            if b and _UNITS[b][2] and not (p in ("h", "da", "d", "c") and b not in ("m", "g", "L", "Pa", "s", "N", "P")):
                return F(_UNITS[b][0]) * F(10) ** ten, _UNITS[b][1], ("u" if ten == -6 else p) + b
    for p, two in _BINARY.items():
        if name.startswith(p) and name[2:] in ("B", "bit"):
            return F(_UNITS[name[2:]][0]) * 2 ** two, _UNITS["B"][1], name
    if name in _SLIPS and _SLIPS[name] != name:
        return _find(_SLIPS[name])
    return None


SUPER = str.maketrans("\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207b", "0123456789-")
_UTOK = re.compile(r"\s*(?:(\^|\*\*)?\s*(\(?[-+]?\d+(?:[./]\d+)?\)?)|([A-Za-z\u00b0\u00b5\u03bc\u03a9\u2126\u00c5\u212b\u2103\u2109%\u20a6_]+)|([*/()\u00b7\u22c5.-]))")


class U:
    """A unit as written: the factor to SI, the dimensions and the text to show."""
    __slots__ = ("f", "d", "text", "temp", "plain")

    def __init__(self, f, d, text, temp=None, plain=()):
        self.f, self.d, self.text, self.temp, self.plain = f, d, text, temp, plain


def parse_unit(text: str) -> U:
    """'kN/m^2', 'W/m2K', 'kg m/s\u00b2', 'J/(kg K)', 'N\u00b7m' -> U. After a slash, units standing next to each other all belong
    below the line, as in every textbook."""
    raw = (text or "").strip()
    raw = re.sub(r"[\u2070\u00b9\u00b2\u00b3\u2074-\u2079\u207b]+", lambda m: "^" + m.group(0).translate(SUPER), raw)
    if raw in ("", "1", "-", "none", "dimensionless", "ratio"):
        return U(F(1), (), "")
    if raw in _TEMP_NAMES:
        t = _TEMP_NAMES[raw]
        return U(TEMPS[t][0], _d(K=1), t, temp=t)
    raw = raw.replace("ft-lbf", "ft*lbf").replace("ft-lb", "ft*lbf").replace("lbf-ft", "lbf*ft").replace("in-lb", "in*lbf")
    toks, i = [], 0
    while i < len(raw):
        m = _UTOK.match(raw, i)
        if not m or m.end() == i:
            raise UnitError(f"I can't read the unit '{text}' (at '{raw[i:i + 8]}'). Write it like kN/m^2 or J/(kg K).")
        if m.group(3):
            toks.append(("u", m.group(3)))
        elif m.group(4):
            toks.append(("*" if m.group(4) in "\u00b7\u22c5.-" else m.group(4), m.group(4)))
        else:
            toks.append(("n", F(m.group(2).strip("()"))))
        i = m.end()
        while i < len(raw) and raw[i] == " ":
            i += 1
    pos, plain = 0, []

    def factor():
        nonlocal pos
        kind, val = toks[pos]
        pos += 1
        if kind == "(":
            f, d = product()
            if pos >= len(toks) or toks[pos][0] != ")":
                raise UnitError(f"the unit '{text}' has a bracket that isn't closed.")
            pos += 1
        elif kind == "u":
            got = unit(val) or _joined(val)
            if got is None:
                raise UnitError(f"'{val}' isn't a unit I know{_near(val)}.")
            f, d = got[0], got[1]
            plain.append(got[2])
        elif kind == "n" and val == 1:
            f, d = F(1), ()
        else:
            raise UnitError(f"I can't read the unit '{text}'.")
        if pos < len(toks) and toks[pos][0] == "n":
            n = toks[pos][1]
            pos += 1
            if abs(n) > 12:
                raise UnitError(f"the power {n} in '{text}' can't be right.")
            f, d = (f ** int(n) if n.denominator == 1 else F(float(f) ** float(n))), dpow(d, n)
        return f, d

    def product():
        nonlocal pos
        f, d = factor()
        below = False
        while pos < len(toks) and toks[pos][0] != ")":
            op = toks[pos][0]
            if op == "/":
                if below:
                    pass                          # a/b/c = a/(b c)
                below = True
                pos += 1
            elif op == "*":
                if below:
                    raise UnitError(f"'{text}' can be read two ways: write what is below the line in brackets, e.g. J/(kg*K).")
                pos += 1
            if pos >= len(toks):
                raise UnitError(f"the unit '{text}' ends too early.")
            g, e = factor()
            f, d = (f / g, dmul(d, e, -1)) if below else (f * g, dmul(d, e))
        return f, d
    f, d = product()
    if pos != len(toks):
        raise UnitError(f"I can't read the unit '{text}'.")
    return U(f, d, tidy(raw), plain=tuple(plain))


def _joined(word: str):
    """'Nm', 'kNm', 'Ns', 'VAh', 'mAs': two units written as one word."""
    for i in range(len(word) - 1, 0, -1):
        a, b = unit(word[:i]), unit(word[i:])
        if a and b and word[i:] in ("m", "s", "h", "mm", "K", "cm"):
            return a[0] * b[0], dmul(a[1], b[1]), f"{a[2]}*{b[2]}"
    return None


def _near(word: str) -> str:
    import difflib
    close = difflib.get_close_matches(word, [*_UNITS, *_ALIAS, "kN", "mm", "cm", "km", "kPa", "MPa", "GPa", "kW", "MW", "kg", "mg", "kJ", "MJ", "mA",
                                             "uF", "nF", "kohm"], 3, 0.6)
    return f" (did you mean {', '.join(close)}?)" if close else ""


def tidy(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("**", "^")).strip()


# ── quantities ──
_ids = itertools.count(1)
MAX_BITS = 400_000


def exact(v) -> bool:
    return isinstance(v, (int, Fraction)) and not isinstance(v, bool)


def trim(v):
    """Fractions that grow without end become ordinary floats; whole ones become ints."""
    if isinstance(v, Fraction):
        if v.denominator == 1:
            return int(v)
        if v.denominator.bit_length() + v.numerator.bit_length() > 3000:
            return float(v)
    elif isinstance(v, int) and v.bit_length() > MAX_BITS:
        raise UnitError("that number has more than 100,000 digits; work with its logarithm instead.")
    elif isinstance(v, complex) and v.imag == 0:
        return v.real
    return v


class Q:
    """value in SI units, dimensions, unit to show it in, where its uncertainty comes from, and whether it is a point on the
    Celsius/Fahrenheit scale (25 degC) rather than an amount."""
    __slots__ = ("v", "d", "u", "src", "point")

    def __init__(self, v, d: Dims = (), u: U | None = None, src: dict | None = None, point: str = ""):
        self.v, self.d, self.u, self.src, self.point = trim(v), d, u, src or None, point

    @property
    def sigma(self) -> float:
        return math.sqrt(sum(float(s) ** 2 for s in self.src.values())) if self.src else 0.0

    def __repr__(self):
        return show(self)

    # so that formulas in science_design.py read like formulas, units checked
    def __add__(self, o):
        return add(self, quantity(o))

    def __sub__(self, o):
        return add(self, quantity(o), -1)

    def __rsub__(self, o):
        return add(quantity(o), self, -1)

    def __mul__(self, o):
        return mul(self, quantity(o))

    def __truediv__(self, o):
        return div(self, quantity(o))

    def __rtruediv__(self, o):
        return div(quantity(o), self)

    def __pow__(self, n):
        return power(self, Q(Fraction(n) if isinstance(n, float) and Fraction(n).denominator < 1000 else n))

    def __neg__(self):
        return neg(self)

    def __lt__(self, o):
        return add(self, quantity(o), -1).v < 0

    def __gt__(self, o):
        return add(self, quantity(o), -1).v > 0

    __radd__, __rmul__ = __add__, __mul__


def measured(v, sigma, d: Dims = (), u: U | None = None, point: str = "") -> Q:
    return Q(v, d, u, {next(_ids): float(sigma)} if sigma else None, point)


def quantity(x) -> Q:
    return x if isinstance(x, Q) else Q(x)


NAMES = {_d(m=1): "a length", _d(kg=1): "a mass", _d(s=1): "a time", _d(K=1): "a temperature", _d(m=1, s=-1): "a speed", _d(m=1, s=-2): "an acceleration",
         FORCE: "a force", ENERGY: "an energy or torque", POWER: "a power", PRESSURE: "a pressure or stress", _d(m=2): "an area", _d(m=3): "a volume",
         _d(s=-1): "a frequency", _d(A=1): "a current", _UNITS["V"][1]: "a voltage", _UNITS["ohm"][1]: "a resistance", _UNITS["F"][1]: "a capacitance",
         _d(kg=1, m=-3): "a density", _d(mol=1): "an amount", (): "a plain number", _d(kg=1, s=-2): "a stiffness (force per length)", _d(m=4): "an area moment",
         _d(bit=1): "an amount of data", _d(bit=1, s=-1): "a data rate", _d(kg=1, m=1, s=-1): "a momentum", _d(m=3, s=-1): "a flow rate",
         _d(kg=1, m=-1, s=-1): "a viscosity"}


def what(d: Dims) -> str:
    """'a force (kg*m/s^2)' for messages."""
    n = NAMES.get(d)
    return f"{n} ({base_text(d)})" if n and d else n or f"something in {base_text(d)}"


def base_text(d: Dims) -> str:
    def one(k, p):
        p = abs(p)
        return k if p == 1 else f"{k}^{p}" if Fraction(p).denominator == 1 else f"{k}^({p})"
    up, down = [one(k, p) for k, p in d if p > 0], [one(k, p) for k, p in d if p < 0]
    if not d:
        return ""
    if not up:
        return "1/" + (down[0] if len(down) == 1 else f"({'*'.join(down)})")
    return "*".join(up) + ("" if not down else "/" + (down[0] if len(down) == 1 else f"({'*'.join(down)})"))


def _merge(a: Q, ka, b: Q | None = None, kb=0) -> dict | None:
    """Uncertainty contributions of ka*a + kb*b (first order, correlations kept)."""
    if not a.src and not (b is not None and b.src):
        return None
    if isinstance(ka, complex) or isinstance(kb, complex):
        raise UnitError("uncertainties with complex numbers aren't supported: work on the real parts separately.")
    out = {k: v * float(ka) for k, v in (a.src or {}).items()}
    if b is not None:
        for k, v in (b.src or {}).items():
            out[k] = out.get(k, 0.0) + v * float(kb)
    return {k: v for k, v in out.items() if v}


def _fl(v):
    try:
        return v if isinstance(v, (float, complex)) else float(v)
    except OverflowError as e:
        raise UnitError("that number is too large for ordinary arithmetic; use logarithms.") from e


def add(a: Q, b: Q, sign: int = 1) -> Q:
    if a.d != b.d:
        if a.v == 0 and not a.d and exact(a.v):       # 0 fits every unit
            return neg(b) if sign < 0 else b
        if b.v == 0 and not b.d and exact(b.v):
            return a
        raise UnitError(f"can't {'subtract' if sign < 0 else 'add'} {what(b.d)} {'from' if sign < 0 else 'to'} {what(a.d)}")
    v = a.v + sign * b.v if exact(a.v) and exact(b.v) or not (exact(a.v) or exact(b.v)) else _fl(a.v) + sign * _fl(b.v)
    point = ""
    if a.point and b.point:
        if sign > 0:
            raise UnitError("two temperatures on the Celsius/Fahrenheit scale can't be added: write the change in K (e.g. 25 degC + 10 K)")
        return Q(v, a.d, U(F(1), a.d, "K"), _merge(a, 1, b, -1))
    point = a.point or (b.point if sign > 0 else "")
    return Q(v, a.d, a.u if a.point or not b.point else b.u, _merge(a, 1, b, sign), point)


def neg(a: Q) -> Q:
    return Q(-a.v, a.d, a.u, _merge(a, -1))


def mul(a: Q, b: Q) -> Q:
    v = a.v * b.v if exact(a.v) and exact(b.v) or not (exact(a.v) or exact(b.v)) else _fl(a.v) * _fl(b.v)
    return Q(v, dmul(a.d, b.d), _keep(a, b), _merge(a, _r(b.v), b, _r(a.v)))


def div(a: Q, b: Q) -> Q:
    if b.v == 0:
        raise UnitError("division by zero")
    if exact(a.v) and exact(b.v):
        v = F(a.v) / F(b.v)
    else:
        v = _fl(a.v) / _fl(b.v)
    return Q(v, dmul(a.d, b.d, -1), None if b.d else a.u, _merge(a, 1 / _r(b.v), b, -_r(v) / _r(b.v)) if a.src or b.src else None)


def _r(v):
    return v if isinstance(v, complex) else _fl(v)


def _keep(a: Q, b: Q) -> U | None:
    return a.u if a.u and not b.d and not a.u.temp and not (b.u and b.u.text) else b.u if b.u and not a.d and not b.u.temp and not (a.u and a.u.text) else None


def power(a: Q, b: Q) -> Q:
    if b.d:
        raise UnitError(f"a power must be a plain number, not {what(b.d)}")
    if a.d and b.src:
        raise UnitError("a power with an uncertainty needs a base without units")
    n = b.v
    if a.d:
        if isinstance(n, complex):
            raise UnitError("a quantity with units can't have a complex power")
        r = F(n).limit_denominator(1000)
        if abs(float(r) - float(n)) > 1e-12:
            raise UnitError("a quantity with units needs a simple power like 2, 0.5 or 1/3")
        d = dpow(a.d, r)
    else:
        d = ()
    if a.v == 0 and (n.real if isinstance(n, complex) else n) < 0:
        raise UnitError("division by zero (0 to a negative power)")
    if exact(a.v) and exact(n) and F(n).denominator == 1:
        n = int(n)
        size = max(F(a.v).numerator.bit_length(), F(a.v).denominator.bit_length()) * abs(n)
        if size > MAX_BITS and a.v not in (0, 1, -1):
            raise UnitError("that power has more than 100,000 digits; work with its logarithm: n*log10(x)")
        v = F(a.v) ** n if size < 6000 or F(a.v).denominator == 1 and n >= 0 else _fl(a.v) ** n
    elif exact(a.v) and a.v > 0 and exact(n) and F(n).denominator == 2 and (r := _sqrt(F(a.v))) is not None and abs(F(n).numerator) < 50:
        v = r ** F(n).numerator
    else:
        x, y = _r(a.v), _r(n)
        try:
            v = x ** y if isinstance(x, complex) or isinstance(y, complex) or x >= 0 or float(y).is_integer() else complex(x) ** y
        except (OverflowError, ZeroDivisionError) as e:
            raise UnitError("that power is too large to calculate; use logarithms") from e
        if isinstance(v, complex) and not isinstance(x, complex) and not isinstance(y, complex) and abs(y * 3 - round(y * 3)) < 1e-12 \
                and round(y * 3) % 3 and x < 0:
            v = -((-x) ** y) if round(y * 3) % 2 else (-x) ** y           # the real cube root, as people mean it
    src = None
    if a.src or b.src:
        x, y, w = _r(a.v), _r(n), _r(v)
        src = _merge(a, y * x ** (y - 1) if x or y >= 1 else 0.0, b, w * math.log(x) if b.src and x > 0 else 0.0)
    return Q(v, d, None, src)


def _sqrt(v: Fraction):
    """The square root if it is exact."""
    if v.numerator.bit_length() + v.denominator.bit_length() > 4000:
        return None
    a, b = math.isqrt(v.numerator), math.isqrt(v.denominator)
    return F(a, b) if a * a == v.numerator and b * b == v.denominator else None


def func(a: Q, f, df, name: str) -> Q:
    """A function of a plain number (sin, exp, ln...), with its derivative for the uncertainty."""
    if a.d:
        raise UnitError(f"{name}() needs a plain number, not {what(a.d)}: divide by a reference quantity first")
    x = _r(a.v)
    try:
        v = f(x)
    except (ValueError, OverflowError, ZeroDivisionError) as e:
        raise UnitError(f"{name}({fmt(x)}) has no (finite) value") from e
    return Q(v, (), None, _merge(a, df(x)) if a.src else None)


def same(a: Q, b: Q, rel: float = 1e-9) -> bool:
    if a.d != b.d and not (a.v == 0 or b.v == 0):
        return False
    x, y = _r(a.v), _r(b.v)
    return a.v == b.v or abs(x - y) <= rel * max(abs(x), abs(y))


# ── writing them out ──
def fmt(x, digits: int = 6) -> str:
    """A number as people read it: 0.00123, 1.25e-7, 12345.7, exact whole numbers in full."""
    if isinstance(x, bool):
        return str(x).lower()
    if isinstance(x, int):
        s = str(x) if x.bit_length() < 14000 else ""
        if s and len(s) <= 60:
            return s
        if not s:
            try:
                return f"about 10^{math.log10(abs(x)):.4f}"
            except (OverflowError, ValueError):
                return "a number too long to show"
        return f"{s[:30]}...{s[-10:]} ({len(s.lstrip('-'))} digits, about {s[0] if x > 0 else s[:2]}.{s.lstrip('-')[1:6]}e{len(s.lstrip('-')) - 1})"
    if isinstance(x, complex):
        if abs(x.imag) < 1e-13 * abs(x.real):
            return fmt(x.real, digits)
        if abs(x.real) < 1e-13 * abs(x.imag):
            return f"{fmt(x.imag, digits)}j"
        return f"{fmt(x.real, digits)} {'-' if x.imag < 0 else '+'} {fmt(abs(x.imag), digits)}j  (size {fmt(abs(x), digits)}, angle {fmt(math.degrees(cmath.phase(x)), digits)} deg)"
    x = float(x)
    if math.isinf(x) or math.isnan(x):
        return "infinite" if math.isinf(x) else "undefined"
    if x == 0:
        return "0"
    if 1e-4 <= abs(x) < 10 ** max(digits, 7):
        s = f"{x:.{max(0, digits - 1 - math.floor(math.log10(abs(x))))}f}"
        return s.rstrip("0").rstrip(".") if "." in s else s
    s = f"{x:.{digits - 1}e}"
    m, e = s.split("e")
    return f"{m.rstrip('0').rstrip('.') if '.' in m else m}e{int(e)}"


# the unit a bare result is shown in, by its dimensions; True = scaled with k, M, m...
_SHOW = {_d(m=1): ("m", True), _d(kg=1): ("kg", False), _d(s=1): ("s", False), _d(A=1): ("A", True), _d(K=1): ("K", False), _d(mol=1): ("mol", False),
         FORCE: ("N", True), PRESSURE: ("Pa", True), ENERGY: ("J", True), POWER: ("W", True), _UNITS["V"][1]: ("V", True), _UNITS["ohm"][1]: ("ohm", True),
         _UNITS["F"][1]: ("F", True), _UNITS["H"][1]: ("H", True), _UNITS["S"][1]: ("S", True), _UNITS["T"][1]: ("T", True), _UNITS["Wb"][1]: ("Wb", True),
         _d(s=1, A=1): ("C", True), _d(m=2): ("m^2", False), _d(m=3): ("m^3", False), _d(m=1, s=-1): ("m/s", False), _d(m=1, s=-2): ("m/s^2", False),
         _d(kg=1, m=-3): ("kg/m^3", False), _d(kg=1, s=-2): ("N/m", False), _d(kg=1, s=-3): ("W/m^2", False), _d(kg=1, m=1, s=-3, K=-1): ("W/(m*K)", False),
         _d(kg=1, s=-3, K=-1): ("W/(m^2*K)", False), _d(m=2, s=-2, K=-1): ("J/(kg*K)", False), _d(m=2, s=-2): ("J/kg", False),
         _d(kg=1, m=-1, s=-1): ("Pa*s", False), _d(kg=1, m=2, s=-2, K=-1): ("J/K", False), _d(kg=1, m=2, s=-3, K=-1): ("W/K", False),
         _d(kg=-1, m=-2, s=3, K=1): ("K/W", False), _d(kg=1, m=2, s=-2, K=-1, mol=-1): ("J/(mol*K)", False), _d(kg=1, m=2, s=-2, mol=-1): ("J/mol", False),
         _d(mol=1, m=-3): ("mol/m^3", False), _d(m=4): ("m^4", False), _d(kg=1, m=1, s=-1): ("kg*m/s", False), _d(kg=1, m=2): ("kg*m^2", False),
         _d(kg=1, m=1, s=-3, A=-1): ("V/m", False), _d(kg=1, mol=-1): ("kg/mol", False), _d(kg=1, m=2, s=-1): ("J*s", False)}
_STEPS = {"G": 9, "M": 6, "k": 3, "": 0, "m": -3, "u": -6, "n": -9, "p": -12}


def _pick(q: Q) -> U:
    """The unit to show: the one it was typed or asked in, else the usual one with a sensible prefix."""
    if q.u is not None and q.u.d == q.d:
        return q.u
    got = _SHOW.get(q.d)
    size = abs(_r(q.v)) if not isinstance(q.v, bool) else 0
    if got and got[1] and size and math.isfinite(size):
        ten = math.floor(math.log10(size) / 3 + 1e-9) * 3
        best = min(_STEPS.items(), key=lambda kv: abs(kv[1] - ten))
        if got[0] == "m" and best[1] > 3:
            best = ("k", 3)
        if got[0] == "ohm" and best[1] == 9:
            best = ("M", 6)
        return U(F(10) ** best[1], q.d, best[0] + got[0])
    if got:
        if got[0] in ("m^2", "m^3", "m^4") and 0 < size:
            n = int(got[0][-1])
            if size < 0.1 ** n * 0.1:
                return U(F(1, 1000 ** n), q.d, f"mm^{n}")
        if got[0] == "kg" and 0 < size < 0.1 and size > 1e-9:
            return U(F(1, 1000), q.d, "g") if size >= 1e-3 else U(F(1, 10 ** 6), q.d, "mg")
        return U(F(1), q.d, got[0])
    if q.d == _UNITS["B"][1]:
        return U(F(8) * 10 ** (9 if size >= 8e9 else 6 if size >= 8e6 else 3 if size >= 8e3 else 0), q.d,
                 "GB" if size >= 8e9 else "MB" if size >= 8e6 else "kB" if size >= 8e3 else "B")
    return U(F(1), q.d, base_text(q.d))


def in_unit(q: Q, u: U | None = None):
    """(number, uncertainty, unit text) of a quantity in unit u (or the one that suits it)."""
    u = u or _pick(q)
    if u.d != q.d:
        raise UnitError(f"{what(q.d)} can't be given in {u.text or 'plain numbers'} ({what(u.d)})")
    if u.temp:
        f, off = TEMPS[u.temp]
        v = (F(q.v) if exact(q.v) else q.v) / (f if exact(q.v) else float(f)) - ((off / f) if exact(q.v) else float(off / f))
        return trim(v), q.sigma / float(f), u.text
    if exact(q.v):
        return trim(F(q.v) / u.f), q.sigma / float(u.f), u.text
    return q.v / float(u.f), q.sigma / float(u.f), u.text


def pair(v: float, s: float) -> str:
    """'9.79 \u00b1 0.12': the uncertainty with two digits, the value to the same decimal place."""
    if not s or not math.isfinite(s):
        return fmt(v)
    e = math.floor(math.log10(s))
    e = math.floor(math.log10(round(s, 1 - e)))         # 0.0998 rounds up to 0.10
    big = max(abs(v), s)
    if big >= 1e6 or big < 1e-3:
        ten = math.floor(math.log10(big))
        n = max(0, ten - e + 1)
        return f"({v / 10 ** ten:.{n}f} \u00b1 {s / 10 ** ten:.{n}f})e{ten}"
    n = max(0, 1 - e)
    return f"{v:.{n}f} \u00b1 {s:.{n}f}"


def show(q: Q, digits: int = 6, u: U | None = None) -> str:
    if isinstance(q.v, bool):
        return "true" if q.v else "false"
    v, s, unit_text = in_unit(q, u)
    if s:
        text = pair(float(v), s)
        rel = abs(s / float(v)) * 100 if v else 0
        tail = f" ({fmt(rel, 2)}%)" if rel else ""
    else:
        text, tail = fmt(v, digits), ""
        if isinstance(v, Fraction) and not unit_text:
            text = f"{v} = {fmt(float(v), digits)}" if v.denominator <= 10 ** 6 and v.denominator not in (2, 4, 5, 8, 10, 20, 25, 40, 50, 100, 1000) \
                and len(str(float(v))) > 8 else fmt(float(v), max(digits, 10) if len(str(float(v))) <= 11 else digits)
    out = f"{text} {unit_text}".strip() if unit_text != "percent" else text + "%"
    if unit_text and unit_text[0] == "1" and "/" in unit_text[:2]:
        out = f"{text} per {unit_text[2:]}"
    return out.replace(" degC", " \u00b0C").replace(" degF", " \u00b0F") + tail
