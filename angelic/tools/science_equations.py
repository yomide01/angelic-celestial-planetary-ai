"""Equations in documents. A formula in simple LaTeX (\\frac{M c}{I}) or as plain text (sigma = M*c/I) becomes a real Word equation, is
set with fractions and roots in a PDF, and turns into readable text elsewhere."""
from __future__ import annotations

import re
from xml.sax.saxutils import escape

GREEK = dict(zip("alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon phi chi psi omega".split(),
                 "αβγδεζηθικλμνξοπρστυφχψω", strict=True))
GREEK |= {"varepsilon": "ε", "vartheta": "ϑ", "varphi": "φ", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω"}
SIGNS = {"cdot": "·", "times": "×", "div": "÷", "pm": "±", "mp": "∓", "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "ne": "≠", "neq": "≠", "approx": "≈", "sim": "~", "propto": "∝",
         "equiv": "≡", "to": "→", "rightarrow": "→", "Rightarrow": "⇒", "infty": "∞", "partial": "∂", "nabla": "∇", "sum": "∑", "prod": "∏", "int": "∫", "oint": "∮", "degree": "°", "circ": "°",
         "ldots": "…", "dots": "…", "cdots": "⋯", "hbar": "ħ", "ell": "ℓ", "in": "∈", "forall": "∀", "angle": "∠", "prime": "′", "ll": "≪", "gg": "≫", "%": "%", "$": "$", "&": "&", "_": "_", "#": "#",
         "{": "{", "}": "}", ",": " ", ";": " ", ":": " ", " ": " ", "!": "", "quad": "   ", "qquad": "      ", "|": "‖"}
WORDS = {"sin", "cos", "tan", "cot", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "ln", "log", "exp", "lim", "max", "min", "det", "arg", "erf"}
_RELATION = set("=≈≤≥≠<>→⇒∝≡~≪≫∈")
_BINARY = set("+−±∓·×÷")
_TOKEN = re.compile(r"\\([A-Za-z]+|.)|([A-Za-z\u0370-\u03ff]+|\d+(?:[.,]\d+)*)|(\s+)|(<=|>=|!=|->|\*\*|\+/-|.)", re.S)
_ACCENT = {"bar": "\u0304", "overline": "\u0304", "hat": "\u0302", "vec": "\u20d7", "dot": "\u0307", "ddot": "\u0308", "tilde": "\u0303"}


# ── reading ──
class _Reader:
    def __init__(self, text: str):
        self.latex = "\\" in text
        self.t = [m.groups() for m in _TOKEN.finditer(text)]
        self.i = 0

    def row(self, stop: str = "") -> list:
        out: list = []
        while self.i < len(self.t):
            cmd, word, space, sign = self.t[self.i]
            if stop and (sign == stop or stop == "right" and cmd == "right"):
                break
            self.i += 1
            if space:
                if not self.latex and out and out[-1][0] == "t" and out[-1][1][0].isdigit() and self.i < len(self.t) and self.t[self.i][1]:
                    out += self.unit() or [("t", " ", "r")]
                continue
            if sign in ("^", "**", "_"):
                script = self.script()
                if not script:
                    continue
                base = out.pop() if out else ("t", "", "r")
                sub, sup = (script, None) if sign == "_" else (None, script)
                if base[0] == "scr" and (base[2] is None or sub is None) and (base[3] is None or sup is None):
                    base, sub, sup = base[1], sub or base[2], sup or base[3]
                out.append(("scr", base, sub, sup))
            elif sign == "/" and out and not self.latex:
                k = len(out)                            # the product on the left goes above the line
                while k and not (out[k - 1][0] == "t" and (out[k - 1][1] in _RELATION or out[k - 1][1] in "+−±∓,")):
                    k -= 1
                top = [n for n in out[k:]]
                del out[k:]
                low = self.one()
                while self.i < len(self.t) and self.t[self.i][3] in ("^", "_", "**"):
                    op = self.t[self.i][3]
                    self.i += 1
                    s = self.script()
                    low = [("scr", low[-1], s if op == "_" else None, None if op == "_" else s)]
                out.append(("frac", _bare(top), _bare(low)))
            else:
                self.i -= 1
                out += self.one()
        return out

    def unit(self) -> list:
        """The unit after a number, upright and on one line: 5 m/s, 210 kN/mm²."""
        from .science_units import UnitError, parse_unit
        text, i, good = "", self.i, None
        while i < len(self.t) and not self.t[i][2] and self.t[i][0] is None and (self.t[i][1] or self.t[i][3] in ("*", "/", "^", "(", ")", "-")):
            text += self.t[i][1] or self.t[i][3]
            i += 1
            try:
                parse_unit(text)
                good = (text, i)
            except (UnitError, ValueError, IndexError):
                pass
        if good is None:
            return []
        self.i = good[1]
        shown = re.sub(r"\^(-?\d+)", lambda m: m.group(1).translate(str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")), good[0])
        return [("t", " " + shown.replace("*", "·"), "r")]

    def script(self) -> list:
        while self.i < len(self.t) and self.t[self.i][2]:
            self.i += 1
        neg = self.i < len(self.t) and self.t[self.i][3] in ("-", "+") and self.t[self.i][3]
        if neg:
            self.i += 1
        got = self.one()
        if got and got[0][0] == "paren" and not self.latex:
            got = got[0][2]
        return ([("t", "−" if neg == "-" else "+", "r")] if neg else []) + got

    def one(self) -> list:
        """The next single thing: a letter, number, group, command or bracket."""
        while self.i < len(self.t) and self.t[self.i][2]:
            self.i += 1
        if self.i >= len(self.t):
            return []
        cmd, word, _, sign = self.t[self.i]
        self.i += 1
        if cmd is not None:
            return self.command(cmd)
        if word:
            if word[0].isdigit():
                return [("t", word, "r")]
            if word == "sqrt" and self.i < len(self.t) and self.t[self.i][3] == "(":
                self.i += 1
                inner = self.row(")")
                self.i += 1
                return [("sqrt", inner, None)]
            if not self.latex and word in ("inf", "infinity"):
                return [("t", "∞", "r")]
            word = {"eps": "epsilon"}.get(word, word) if not self.latex else word
            if not self.latex and word in GREEK:
                return [("t", GREEK[word], "i" if word[0].islower() else "r")]
            if len(word) == 1:
                return [("t", word, "i")]
            if self.latex and word not in WORDS:
                return [("t", c, "i") for c in word]
            return [("t", word, "r")]
        if sign == "{":
            inner = self.row("}")
            self.i += 1
            return inner
        if sign in "([":
            close = ")" if sign == "(" else "]"
            inner = self.row(close)
            self.i += 1
            return [("paren", sign, inner, close)]
        if sign in "&}":
            return []
        return [("t", {"-": "−", "*": "·", "<=": "≤", ">=": "≥", "!=": "≠", "->": "→", "+/-": "±", "'": "′"}.get(sign, sign), "r")]

    def command(self, c: str) -> list:
        if c in ("frac", "dfrac", "tfrac"):
            return [("frac", self.one(), self.one())]
        if c == "sqrt":
            index = None
            if self.i < len(self.t) and self.t[self.i][3] == "[":
                self.i += 1
                index = self.row("]")
                self.i += 1
            return [("sqrt", self.one(), index)]
        if c in ("text", "mathrm", "textrm", "operatorname", "mathbf", "mathit", "mathsf", "unit"):
            out, depth = "", 0
            while self.i < len(self.t):
                g = self.t[self.i]
                self.i += 1
                s = SIGNS.get(g[0], GREEK.get(g[0], g[0])) if g[0] is not None else g[1] or g[2] or g[3]
                depth += (g[3] == "{") - (g[3] == "}")
                if g[3] not in ("{", "}"):
                    out += s
                if depth <= 0:
                    break
            return [("t", out, "r")]
        if c == "left":
            got = self.i < len(self.t) and self.t[self.i]
            self.i += 1
            left = (got[3] or SIGNS.get(got[0] or "", "")) if got else ""
            inner = self.row("right")
            self.i += 1
            got = self.t[self.i] if self.i < len(self.t) else None
            self.i += 1
            return [("paren", left.replace(".", ""), inner, ((got[3] or SIGNS.get(got[0] or "", "")) if got else "").replace(".", ""))]
        if c in _ACCENT:
            inner = self.one()
            return [("t", linear(inner) + _ACCENT[c], "i")]
        if c in WORDS:
            return [("t", c, "r")]
        if c in GREEK:
            return [("t", GREEK[c], "i" if c[0].islower() else "r")]
        if c in SIGNS:
            return [("t", SIGNS[c], "r")]
        return [] if c in ("displaystyle", "begin", "end", "\\", "big", "Big", "bigg", "Bigg", "limits", "right") else [("t", c, "r")]


def _bare(nodes: list) -> list:
    return nodes[0][2] if len(nodes) == 1 and nodes[0][0] == "paren" and nodes[0][1] == "(" else nodes


def parse(text: str) -> list:
    text = re.sub(r"\blog(10|2)(?=\s*\()", r"log_\1", text)
    return _Reader(re.sub(r"\\(begin|end)\{[^}]*\}", " ", text.strip().strip("$").strip())).row()


# ── as readable text ──
_SUP = dict(zip("0123456789+−=()nix", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱˣ", strict=True))
_SUB = dict(zip("0123456789+−=()aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ", strict=True))


def _spaced(s: str) -> str:
    return f" {s} " if s in _RELATION or s in _BINARY and s != "·" else s


def _row(nodes, one) -> str:
    out = ""
    for n, x in enumerate(nodes):
        t = one(x)
        if x[0] == "t" and x[1] == "−" and (n == 0 or nodes[n - 1][0] == "t" and (nodes[n - 1][1] in _RELATION or nodes[n - 1][1] in _BINARY)):
            t = t.strip()                               # a sign, not a subtraction
        elif x[0] == "t" and x[2] == "r" and x[1] in WORDS and n + 1 < len(nodes) and nodes[n + 1][0] != "paren":
            t += " "
        if out and out[-1].isalnum() and t[:1].isalnum() and (len(x[1]) > 1 if x[0] == "t" else False) and nodes[n - 1][0] == "t" and not nodes[n - 1][1].isdigit():
            t = " " + t
        out += t
    return out


_CODE = re.compile(r"(```.*?(?:```|\Z)|`[^`\n]*`)", re.S)
_MATHS = re.compile(r"\\\[(.+?)\\\]|\\\((.+?)\\\)|\$\$(.+?)\$\$|(?<![\w$\\])\$(?=\S)([^$\n]{1,300}?)(?<=\S)\$(?![\w$])", re.S)


def readable(text: str) -> str:
    """An answer whose formulas are in LaTeX, as ordinary text: x², δ_max ≈ 0.76 mm. Code and prices ("$5 and $10") stay as they are."""
    if "$" not in text and "\\(" not in text and "\\[" not in text:
        return text

    def formula(m):
        raw = next(g for g in m.groups() if g is not None)
        if m.group(4) is not None and not re.search(r"[\\^_=<>]|^[A-Za-z]$|^[A-Za-z\d]\s*[-+*/]", raw):       # money, or a name in the shell
            return m.group(0)
        try:
            lines = [linear(parse(x)).strip() for x in re.split(r"\\\\", raw.replace("&", " ")) if x.strip()]
        except Exception:
            return m.group(0)
        out = re.sub(r"[ \t]{2,}", " ", "\n".join(lines)).replace("*", "·")
        return f"\n\n{out}\n\n" if m.group(1) is not None or m.group(3) is not None else out
    parts = _CODE.split(text)
    parts[::2] = [_MATHS.sub(formula, x) for x in parts[::2]]
    return re.sub(r"\n{3,}", "\n\n", "".join(parts))


def linear(nodes: list) -> str:
    def group(ns):
        t = linear(ns)
        return t if len(ns) == 1 and ns[0][0] != "frac" or re.fullmatch(r"[^\W\d]\w*|[\d.]+", t) else f"({t})"

    def one(x):
        k = x[0]
        if k == "t":
            return _spaced(x[1])
        if k == "frac":
            return f"{group(x[1])}/{group(x[2])}"
        if k == "sqrt":
            return f"{linear(x[2]) if x[2] else ''}√{'(' + linear(x[1]) + ')' if len(x[1]) != 1 or x[1][0][0] != 't' else linear(x[1])}"
        if k == "paren":
            return x[1] + linear(x[2]) + x[3]
        t = one(x[1])
        for part, table, mark in ((x[2], _SUB, "_"), (x[3], _SUP, "^")):
            if part:
                s = linear(part).replace(" ", "")
                t += "".join(table[c] for c in s) if all(c in table for c in s) else mark + (s if len(s) == 1 else s if mark == "_" and s.isalnum() else f"({s})")
        return t
    return _row(nodes, one)


def markup(nodes: list) -> str:
    """For a line of text in a PDF: italics, raised and lowered parts."""
    def one(x):
        k = x[0]
        if k == "t":
            t = escape(_spaced(x[1]))
            return f"<i>{t}</i>" if x[2] == "i" else t
        if k == "frac":
            return "/".join(markup(p) if len(p) == 1 else f"({markup(p)})" for p in x[1:3])
        if k == "sqrt":
            return f"√({markup(x[1])})"
        if k == "paren":
            return escape(x[1]) + markup(x[2]) + escape(x[3])
        return one(x[1]) + (f'<sub rise="2.5" size="7.5">{markup(x[2])}</sub>' if x[2] else "") + (f'<super rise="4" size="7.5">{markup(x[3])}</super>' if x[3] else "")
    return _row(nodes, one)


# ── as a Word equation ──
def omml(nodes: list) -> str:
    ns = 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'

    def row(ns_):
        return "".join(one(x) for x in ns_)

    def one(x):
        k = x[0]
        if k == "t":
            plain = '<m:rPr><m:sty m:val="p"/></m:rPr>' if x[2] == "r" else ""
            return f'<m:r>{plain}<w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/></w:rPr><m:t xml:space="preserve">{escape(x[1])}</m:t></m:r>' if x[1] else ""
        if k == "frac":
            return f"<m:f><m:num>{row(x[1])}</m:num><m:den>{row(x[2])}</m:den></m:f>"
        if k == "sqrt":
            return f"<m:rad><m:radPr>{'' if x[2] else '<m:degHide m:val=\"1\"/>'}</m:radPr><m:deg>{row(x[2] or [])}</m:deg><m:e>{row(x[1])}</m:e></m:rad>"
        if k == "paren":
            return f'<m:d><m:dPr><m:begChr m:val="{escape(x[1])}"/><m:endChr m:val="{escape(x[3])}"/></m:dPr><m:e>{row(x[2])}</m:e></m:d>'
        base = f"<m:e>{one(x[1])}</m:e>"
        if x[2] and x[3]:
            return f"<m:sSubSup>{base}<m:sub>{row(x[2])}</m:sub><m:sup>{row(x[3])}</m:sup></m:sSubSup>"
        return f"<m:sSub>{base}<m:sub>{row(x[2])}</m:sub></m:sSub>" if x[2] else f"<m:sSup>{base}<m:sup>{row(x[3] or [])}</m:sup></m:sSup>"
    return f"<m:oMath {ns}>{row(nodes)}</m:oMath>"


# ── set on a PDF page ──
def _fonts() -> tuple[str, str]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFError, TTFont
    try:
        if "Cambria" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("Cambria", r"C:\Windows\Fonts\cambria.ttc", subfontIndex=1))
            pdfmetrics.registerFont(TTFont("Cambria-Italic", r"C:\Windows\Fonts\cambriai.ttf"))
            pdfmetrics.registerFontFamily("Cambria", normal="Cambria", bold="Cambria", italic="Cambria-Italic", boldItalic="Cambria-Italic")
        return "Cambria", "Cambria-Italic"
    except (TTFError, OSError):
        from .documents import _pdf_fonts
        f = _pdf_fonts()[0]
        return f, f + "-Italic" if f == "Arial" else "Helvetica-Oblique"


def placed(nodes: list, size: float):
    """(width, height above the line, depth below it, draw(canvas, x, y)) of a formula."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    roman, italic = _fonts()

    def glyphs(text, font, s):
        w = stringWidth(text, font, s)

        def draw(c, x, y):
            c.setFont(font, s)
            c.drawString(x, y, text)
        return w, 0.7 * s, 0.22 * s, draw

    def join(parts):
        up, down = max((p[1] for p in parts), default=0), max((p[2] for p in parts), default=0)

        def draw(c, x, y):
            for w, _, _, d in parts:
                d(c, x, y)
                x += w
        return sum(p[0] for p in parts), up, down, draw

    def row(ns, s):
        out = []
        for n, x in enumerate(ns):
            if x[0] == "t" and (x[1] in _RELATION or x[1] in _BINARY):
                sign = x[1] in "−+±" and (n == 0 or ns[n - 1][0] == "t" and (ns[n - 1][1] in _RELATION or ns[n - 1][1] in _BINARY))
                gap = (0, 0) if sign else (0.28 * s,) * 2 if x[1] in _RELATION else (0.1 * s,) * 2 if x[1] == "·" else (0.22 * s,) * 2
                w, u, d, dr = glyphs(x[1], roman, s)
                out.append((w + sum(gap), u, d, lambda c, a, b, dr=dr, g=gap[0]: dr(c, a + g, b)))
            else:
                if n and x[0] == "t" and ns[n - 1][0] == "t" and len(x[1]) > 1 and x[1][0].isalpha() or n and x[0] != "t" and ns[n - 1][0] == "t" and ns[n - 1][1] in WORDS and x[0] != "paren" \
                        or n and x[0] == "t" and ns[n - 1][0] == "t" and ns[n - 1][1] in WORDS and x[1].isalnum():
                    out.append((0.16 * s, 0, 0, lambda c, a, b: None))
                out.append(one(x, s))
        return join(out)

    def one(x, s):
        k = x[0]
        if k == "t":
            if x[1] in ("∑", "∏", "∫", "∮"):
                w, u, d, dr = glyphs(x[1], roman, s * 1.5)
                return w + 0.1 * s, u, d + 0.15 * s, lambda c, a, b: dr(c, a, b - 0.15 * s)
            return glyphs(x[1], italic if x[2] == "i" else roman, s)
        if k == "frac":
            a, b = row(x[1], s * 0.92), row(x[2], s * 0.92)
            w, axis = max(a[0], b[0]) + 0.3 * s, 0.26 * s
            up, low = axis + 0.16 * s + a[2], axis - 0.16 * s - b[1]

            def draw(c, p, q):
                a[3](c, p + (w - a[0]) / 2, q + up)
                b[3](c, p + (w - b[0]) / 2, q + low)
                c.setLineWidth(0.05 * s)
                c.line(p + 0.06 * s, q + axis, p + w - 0.06 * s, q + axis)
            return w + 0.08 * s, up + a[1], b[2] - low, draw
        if k == "sqrt":
            a = row(x[1], s)
            i = row(x[2], s * 0.6) if x[2] else (0, 0, 0, None)
            hook = 0.62 * s + max(0, i[0] - 0.25 * s)
            top = a[1] + 0.14 * s

            def draw(c, p, q):
                if i[3]:
                    i[3](c, p, q + 0.45 * s)
                e = p + hook
                c.setLineWidth(0.05 * s)
                path = c.beginPath()
                path.moveTo(e - 0.55 * s, q + 0.22 * s)
                path.lineTo(e - 0.42 * s, q + 0.3 * s)
                path.lineTo(e - 0.24 * s, q - a[2])
                path.lineTo(e - 0.05 * s, q + top)
                path.lineTo(e + a[0] + 0.06 * s, q + top)
                c.drawPath(path, stroke=1, fill=0)
                a[3](c, e, q)
            return hook + a[0] + 0.12 * s, top + 0.05 * s, a[2], draw
        if k == "paren":
            a = row(x[2], s)
            tall = max(1.0, (a[1] + a[2]) / (0.95 * s))
            marks = [glyphs(m, roman, s * tall) if m else (0, 0, 0, None) for m in (x[1], x[3])]
            shift = (a[1] - a[2]) / 2 - 0.27 * s * tall if tall > 1.02 else 0

            def draw(c, p, q):
                if marks[0][3]:
                    marks[0][3](c, p, q + shift)
                a[3](c, p + marks[0][0], q)
                if marks[1][3]:
                    marks[1][3](c, p + marks[0][0] + a[0], q + shift)
            return marks[0][0] + a[0] + marks[1][0], max(a[1], 0.72 * s * tall + shift), max(a[2], 0.2 * s * tall - shift), draw
        base = one(x[1], s)
        sub, sup = (row(p, s * 0.68) if p else None for p in (x[2], x[3]))
        big = x[1][0] == "t" and x[1][1] in ("∑", "∏")
        if big:
            w = max(base[0], *(p[0] for p in (sub, sup) if p))

            def draw(c, p, q):
                base[3](c, p + (w - base[0]) / 2, q)
                if sub:
                    sub[3](c, p + (w - sub[0]) / 2, q - base[2] - sub[1])
                if sup:
                    sup[3](c, p + (w - sup[0]) / 2, q + base[1] + sup[2] + 0.12 * s)
            return w + 0.1 * s, base[1] + (sup[1] + sup[2] + 0.12 * s if sup else 0), base[2] + (sub[1] + sub[2] if sub else 0), draw
        rise, drop = max(0.36 * s, base[1] - 0.32 * s), max(0.18 * s, base[2] - 0.05 * s)

        def draw(c, p, q):
            base[3](c, p, q)
            if sub:
                sub[3](c, p + base[0] + 0.02 * s, q - drop)
            if sup:
                sup[3](c, p + base[0] + 0.05 * s, q + rise)
        return base[0] + max(p[0] for p in (sub, sup) if p) + 0.08 * s, max(base[1], rise + sup[1] if sup else 0), max(base[2], drop + sub[2] if sub else 0), draw
    return row(nodes, size)


def flowable(text: str, number: str = "", size: float = 12):
    """A formula on a line of its own, centred, with its number at the right."""
    from reportlab.platypus import Flowable

    class Formula(Flowable):
        def wrap(self, room, _):
            self.room, s = room, size
            self.f = placed(parse(text), s)
            limit = room - (50 if number else 0)
            if self.f[0] > limit:
                self.f = placed(parse(text), s * max(0.5, limit / self.f[0]))
            return room, self.f[1] + self.f[2] + 12

        def draw(self):
            w, _, down, draw = self.f
            y = down + 6
            self.canv.setFillGray(0)
            self.canv.setStrokeGray(0)
            draw(self.canv, max(0, (self.room - w) / 2), y)
            if number:
                self.canv.setFont(_fonts()[0], 10.5)
                self.canv.drawRightString(self.room, y, number)
    return Formula()
