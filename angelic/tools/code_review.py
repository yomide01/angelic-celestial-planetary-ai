"""A second look at finished work, before "done": the faults that real projects of Angelic's had and that tests don't show.
Only UK postcodes accepted, no limit on password guessing, times shown in UTC, no Content-Security-Policy; and the usual ones:
keys in the code, SQL glued together, errors swallowed, dead links, pictures without a description, debug lines left behind.

Every rule is plain code and names a line. "must" is a fault, "check" needs a decision: the rule can't know what was asked for.
"""
from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from pathlib import Path

from ..core.redact import SHAPES
from . import code_edit as ce
from . import code_map as cm
from . import code_text as ct

FRONT = (".html", ".htm", ".js", ".mjs", ".jsx", ".tsx", ".ts", ".vue", ".svelte")


@dataclass(frozen=True)
class Finding:
    level: str          # must | check
    file: str
    line: int
    what: str
    fix: str
    rule: str


# ── where the user is ──
COUNTRIES = {"NG": ("Nigeria", "\u20a6 (NGN)", "+234", "Africa/Lagos"), "GH": ("Ghana", "GH\u20b5 (GHS)", "+233", "Africa/Accra"),
             "KE": ("Kenya", "KSh (KES)", "+254", "Africa/Nairobi"), "ZA": ("South Africa", "R (ZAR)", "+27", "Africa/Johannesburg"),
             "GB": ("the United Kingdom", "\u00a3 (GBP)", "+44", "Europe/London"), "US": ("the United States", "$ (USD)", "+1", "America/New_York"),
             "IN": ("India", "\u20b9 (INR)", "+91", "Asia/Kolkata"), "CA": ("Canada", "$ (CAD)", "+1", "America/Toronto")}


def _by_clock() -> str:
    """The country the laptop's time zone points to, when there is little doubt."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\TimeZoneInformation") as k:
            zone = str(winreg.QueryValueEx(k, "TimeZoneKeyName")[0])
    except (ImportError, OSError):
        return ""
    return {"W. Central Africa Standard Time": "NG", "India Standard Time": "IN", "South Africa Standard Time": "ZA", "E. Africa Standard Time": "KE",
            "GMT Standard Time": "GB"}.get(zone, "")


def country(ctx=None) -> str:
    """Two letters. The user's own setting first; the time zone beats Windows' region, which is often left on United States."""
    cfg = getattr(ctx, "cfg", None) or {}
    said = str((cfg.get("assistant") or {}).get("country") or (cfg.get("coding") or {}).get("country") or "").upper()
    if said:
        return said
    if clock := _by_clock():
        return clock
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(16)
        if ctypes.windll.kernel32.GetUserDefaultGeoName(buf, 16) and buf.value.isalpha():
            return buf.value.upper()
    except (AttributeError, OSError):
        pass
    return ""


# ── the project, with comments and strings told apart ──
class Look:
    def __init__(self, root: Path, home: str = "", request: str = ""):
        self.root, self.home, self.request = root, home, request
        self.index = cm.index(root)
        self.text: dict[str, str] = {}
        for p in ct.walk(root, set(cm.LANGS) | {".json", ".env", ".yml", ".yaml", ".toml", ".ini", ".cfg"}, 1500):
            rel = p.relative_to(root).as_posix()
            if p.name not in ("package-lock.json",) and p.stat().st_size < 600_000:
                self.text[rel] = ct.text_of(p)
        self.mine = [r for r in self.text if not cm.is_test(r) and not re.search(r"(^|/)(vendor|third_party|lib/vendor|assets/vendor)/|\.min\.(js|css)$", r)]
        self.found: list[Finding] = []
        self._bare: dict[str, str] = {}

    def bare(self, rel: str) -> str:
        if rel not in self._bare:
            t, ext = self.text[rel], Path(rel).suffix.lower()
            self._bare[rel] = cm.bare_js(t) if ext in ct.SCRIPT else cm._bare_python(t) if ext == ".py" else t
        return self._bare[rel]

    def add(self, level: str, rel: str, at: int, what: str, fix: str, rule: str, is_line: bool = False):
        line = at if is_line else self.text[rel].count("\n", 0, at) + 1
        self.found.append(Finding(level, rel, line, what, fix, rule))

    def code(self, *exts) -> list[str]:
        return [r for r in self.mine if Path(r).suffix.lower() in exts]

    def anywhere(self, pattern: str, files: list[str] | None = None, flags=re.I) -> bool:
        rx = re.compile(pattern, flags)
        return any(rx.search(self.text[r]) for r in (files if files is not None else self.mine))


SCRIPTS = tuple(ct.SCRIPT)
_KEYNAME = re.compile(r"""(?ix)\b([\w-]*(?:password|passwd|secret|api[_-]?key|access[_-]?key|auth[_-]?token|private[_-]?key|client[_-]?secret)[\w-]*)["']?\s*(?:[:=]|=>)\s*
                      (["'])([^"'\n]{8,})\2""")
_NOT_A_KEY = re.compile(r"(?i)^(your|change|example|placeholder|xxx+|test|dummy|<|\$\{|\{\{|enter |choose |password|secret|please|must |invalid|wrong|incorrect|"
                        r"process\.env|os\.environ|[a-z]+( [a-z']+)+)|\s.*\s")


def secrets(k: Look):
    for rel in k.mine:
        t = k.text[rel]
        if re.search(r"(^|/)\.env(\.\w+)?$", rel):
            continue
        for rx in SHAPES:
            for m in rx.finditer(t):
                k.add("must", rel, m.start(), "a real-looking key or token is in the code", "move it to .env (listed in .gitignore) and make a new key: this one counts as known", "secret")
        for m in _KEYNAME.finditer(t):
            v = m.group(3)
            if _NOT_A_KEY.search(v) or re.fullmatch(r"[a-z_.-]+", v) or "error" in m.group(1).lower() or Path(rel).suffix in (".html", ".css"):
                continue
            seed = re.search(r"seed|demo|sample|fixture", rel, re.I)
            k.add("check" if seed else "must", rel, m.start(), f"{m.group(1)} is written into the code", "read it from the environment; no default in the code", "secret")
    if (k.root / ".env").is_file() and (k.root / ".git").exists():
        if not re.search(r"^/?\.env\b|^\*\.env|^\.env\*", ct.text_of(k.root / ".gitignore"), re.M):
            k.found.append(Finding("must", ".gitignore", 1, ".env isn't ignored by git, so its keys go into every commit", "add a line .env to .gitignore", "secret"))


_SQLISH = r"\b(?:SELECT\s.+?\sFROM|INSERT\s+INTO|UPDATE\s+[\w\"`]+\s+SET|DELETE\s+FROM)\b"


def _fixed(t: str, name: str) -> bool:
    """Can this variable only hold the programmer's own words? ("ASC" or "DESC", a list of "a = ?" joined, a look-up in a fixed table)"""
    name = name.strip()
    if re.fullmatch(r"[A-Z][A-Z0-9_]*(?:[\[.].*)?|\d+", name) or re.search(r"\?\s*(['\"`])[^'\"`]*\1\s*:\s*(['\"`])[^'\"`]*\2$|\.join\(|placeholders?$|\.map\(\s*\(?\w*\)?\s*=>\s*['\"]\?", name):
        return True
    sets = re.findall(rf"\b{re.escape(name)}\s*\+?=(?!=)\s*([^\n;]+)", t) if re.fullmatch(r"\w+", name) else []
    return bool(sets) and all(re.fullmatch(r"\s*(?:[^?]*\?\s*)?(?:(['\"`])(?:(?!\1|\$\{).)*\1|[A-Z][A-Z0-9_]*(?:\[[^\]]*\]|\.\w+))\s*"
                                           r"(?:(?:\+\s*[\w.]+\.join\([^)]*\)\s*)|(?::|\|\|)\s*(?:(['\"`])(?:(?!\2|\$\{).)*\2|[A-Z][A-Z0-9_.]*\w*)\s*)*(?::\s*(['\"`])[^'\"`]*\3\s*)?,?", x)
                              for x in sets)


def injection(k: Look):
    for rel in k.code(*SCRIPTS):
        t, b = k.text[rel], k.bare(rel)
        for m in re.finditer(r"`([^`]*)`", t):
            if re.search(_SQLISH, m.group(1), re.S | re.I) and "${" in m.group(1):
                inner = [x for x in re.findall(r"\$\{([^}]*)\}", m.group(1)) if not _fixed(t, x)]
                if inner:
                    k.add("must", rel, m.start(), f"SQL is glued together with a value: ${{{inner[0].strip()[:40]}}}", "use ? placeholders and pass the value separately", "injection")
        for m in re.finditer(r"['\"][^'\"\n]*" + _SQLISH + r"[^'\"\n]*['\"]\s*\+\s*(\w[\w.\[\]]*)", t, re.I):
            if _fixed(t, m.group(1)):
                continue
            k.add("must", rel, m.start(), f"SQL is glued together with {m.group(1)}", "use ? placeholders and pass the value separately", "injection")
        for m in re.finditer(r"\b(?:exec|execSync)\s*\(\s*(?:`[^`]*\$\{|['\"][^'\"\n]*['\"]\s*\+)", t):
            if b[m.start()] == t[m.start()] and "child_process" in t:
                k.add("must", rel, m.start(), "a shell command is glued together with a value", "use execFile / spawn with a list of arguments", "injection")
        for m in re.finditer(r"\.(?:innerHTML|outerHTML)\s*\+?=(?!=)\s*([^;\n]*)|insertAdjacentHTML\(\s*['\"]\w+['\"]\s*,\s*([^;\n]*)|document\.write\(([^;\n]*)", t):
            v = next((g for g in m.groups() if g), "")
            raw = [x for x in re.findall(r"\$\{([^}]*)\}", v) if re.search(r"\b(name|title|text|message|query|search|email|comment|value|user|input|desc\w*|address)\b", x, re.I)
                   and not re.search(r"\b\w*(esc|escape|sanit|encode|purify|safe|clean|format|money|render|icon|html|count|length|Number)\w*\s*\(|\.length|[?]\s*['\"]", x, re.I)]
            raw += re.findall(r"\+\s*((?:\w+\.)*(?:value|name|title|message|query|text|comment)\b)(?!\s*\()", v)
            if raw or re.search(r"location\.(hash|search)|\.value\b", v) and not re.search(r"esc|sanit|encode", v, re.I):
                k.add("must", rel, m.start(), f"text goes into the page as HTML without being escaped ({(raw or [v])[0].strip()[:50]})", "use textContent, or escape it first", "injection")
        for m in re.finditer(r"\beval\s*\(|\bnew Function\s*\(", b):
            k.add("check", rel, m.start(), "eval runs text as code", "find a way without it", "injection")
    for rel in k.code(".py"):
        t = k.text[rel]
        try:
            tree = ast.parse(t)
        except (SyntaxError, ValueError):
            continue
        glued, own = {}, _own_words(tree)
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and _glued_sql(n.value, own):
                glued[n.targets[0].id] = n
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            name = n.func.attr if isinstance(n.func, ast.Attribute) else n.func.id if isinstance(n.func, ast.Name) else ""
            owner = n.func.value.id if isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) else ""
            first = n.args[0] if n.args else None
            if name in ("execute", "executemany", "raw", "executescript", "read_sql") and first is not None and (
                    _glued_sql(first, own) or isinstance(first, ast.Name) and first.id in glued):
                k.add("must", rel, n.lineno, "SQL is glued together with a value", "use placeholders: execute(\"... WHERE id = ?\", (id,))", "injection", True)
            shell = any(w.arg == "shell" and isinstance(w.value, ast.Constant) and w.value.value is True for w in n.keywords)
            if (shell or owner == "os" and name in ("system", "popen")) and first is not None and not isinstance(first, (ast.Constant, ast.List)):
                k.add("must", rel, n.lineno, "a shell command is put together from values", "subprocess.run([...]) with a list and no shell", "injection", True)
            if owner == "pickle" and name in ("load", "loads") or owner == "yaml" and name == "load" and not any("Safe" in ast.dump(a) for a in [*n.args, *n.keywords]):
                k.add("check", rel, n.lineno, f"{owner}.{name} can run code hidden in the data", "json, or yaml.safe_load, for anything from outside", "injection", True)
            if name in ("eval", "exec") and not owner and first is not None and not isinstance(first, ast.Constant):
                k.add("check", rel, n.lineno, f"{name} runs text as code", "find a way without it (ast.literal_eval for plain values)", "injection", True)


def _own_words(tree) -> set[str]:
    """Names that only ever hold the programmer's own words: fixed texts, and "?, ?" or "a = ?" put together with join."""
    sets: dict[str, list] = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    sets.setdefault(t.id, []).append(n.value)
        elif isinstance(n, (ast.AugAssign, ast.AnnAssign)) and isinstance(n.target, ast.Name) and n.value is not None:
            sets.setdefault(n.target.id, []).append(n.value)
    return {k for k, v in sets.items() if all(_own(x, set()) for x in v)}


def _own(v, own: set[str]) -> bool:
    if isinstance(v, ast.Constant):
        return True
    if isinstance(v, ast.Name):
        return v.id.isupper() or v.id in own
    if isinstance(v, (ast.Subscript, ast.Attribute)):            # COLUMNS[sort]: only what the table holds
        return _own(v.value, own) or isinstance(v, ast.Attribute) and v.attr.isupper()
    if isinstance(v, ast.IfExp):
        return _own(v.body, own) and _own(v.orelse, own)
    if isinstance(v, ast.BinOp):
        return _own(v.left, own) and _own(v.right, own)
    if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute):
        if v.func.attr == "join":
            return any(isinstance(c, ast.Constant) and "?" in str(c.value) or isinstance(c, ast.Name) and c.id.isupper() for a in v.args for c in ast.walk(a))
        return v.func.attr == "get" and _own(v.func.value, own) and all(_own(a, own) for a in v.args[1:])
    return False


def _glued_sql(n, own: set[str]) -> bool:
    words = " ".join(str(c.value) for c in ast.walk(n) if isinstance(c, ast.Constant) and isinstance(c.value, str))
    if not re.search(r"\b(select\s.+\sfrom|insert\s+into|update\s+\S+\s+set|delete\s+from|where\s)", words, re.I | re.S):
        return False
    if isinstance(n, ast.JoinedStr):
        return any(isinstance(v, ast.FormattedValue) and not _own(v.value, own) for v in n.values)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        return any(_glued_sql(x, own) if isinstance(x, (ast.JoinedStr, ast.BinOp)) else not _own(x, own) for x in (n.left, n.right))
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod):
        return not all(_own(x, own) for x in (n.right.elts if isinstance(n.right, ast.Tuple) else [n.right]))
    return isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "format" and not all(_own(a, own) for a in [*n.args, *(k.value for k in n.keywords)])


def signing_in(k: Look):
    back = [r for r in k.code(*SCRIPTS, ".py") if not re.search(r"(^|/)(public|static|client|assets|www)/", r)]
    login = None
    for rel in back:
        t = k.text[rel]
        for m in re.finditer(r"\b(?:verify|check|compare)_?(?:password|pw|pass|hash)\w*\s*\(|\bbcrypt\.(?:compare|checkpw)\w*\(|\bcheck_password_hash\(|"
                             r"\bauthenticate\(\s*(?:request|username|email)", t, re.I):
            row = t[t.rfind("\n", 0, m.start()) + 1:t.find("\n", m.end())]
            makes_it = re.search(r"\b(?:def|function)\s+" + re.escape(m.group(0)) + r"|^\s*(?:async\s+|static\s+)*" + re.escape(m.group(0)) + r"[^()]*\)\s*\{", row)
            if not makes_it and login is None and k.bare(rel)[m.start()] == t[m.start()]:
                login = (rel, m.start())
    if login and not k.anywhere(r"rate.?limit|limiter|too many|throttl|attempts?\b|lock(ed)?.?out|\b429\b|brute|slowDown|failed_?(logins?|tries)", back):
        k.add("must", *login, "nothing slows down password guessing", "count wrong tries per account and address; after 5 answer 429 and wait longer each time", "sign-in")
    for rel in back:
        t, b = k.text[rel], k.bare(rel)
        for m in re.finditer(r"(?:md5|sha1|sha256)\W{1,3}[^;\n]{0,60}\bpass(?:word|wd)?\b|\bpass(?:word|wd)?\b[^;\n]{0,40}(?:hashlib\.)?(?:md5|sha1|sha256)\(", t, re.I):
            k.add("must", rel, m.start(), "passwords are kept with a fast hash", "scrypt, bcrypt or argon2 with a salt per user", "sign-in")
        for m in re.finditer(r"Set-Cookie['\"]\s*,\s*([^\n]*)|\.cookie\(\s*['\"`](\w*(?:sess|token|auth|sid)\w*)['\"`]([^\n]*)|set_cookie\(([^\n]*)", t, re.I):
            near = t[m.start():m.start() + 320]
            if b[m.start()] == t[m.start()] and not re.search(r"http_?only", near, re.I) and re.search(r"sess|token|auth|sid", near[:160], re.I):
                k.add("must", rel, m.start(), "the sign-in cookie can be read by scripts", "HttpOnly; SameSite=Lax; Secure on https", "sign-in")
        for m in re.finditer(r"Access-Control-Allow-Origin['\"]\s*[,:]\s*['\"]\*|CORS\(\s*app\s*\)|allow_origins\s*=\s*\[\s*['\"]\*", t):
            if k.anywhere(r"cookie|session|authorization", back):
                k.add("check", rel, m.start(), "every website may call this", "allow only the site's own address", "sign-in")
        for m in re.finditer(r"\bdebug\s*=\s*True", b):
            k.add("must", rel, m.start(), "debug mode lets a visitor run code", "debug only when an environment setting says so", "sign-in")


def headers(k: Look):
    back = [r for r in k.code(*SCRIPTS, ".py")]
    page = any(r.endswith((".html", ".htm", ".jsx", ".tsx", ".vue")) for r in k.text) or k.anywhere(r"render_template|<html|sendFile", back)
    server = next(((r, m.start()) for r in back for m in [re.search(r"createServer\s*\(|=\s*express\s*\(|=\s*Flask\(|=\s*FastAPI\(|fastify\(", k.bare(r))] if m), None)
    if not (page and server):
        return
    if not k.anywhere(r"content-security-policy|helmet|talisman|contentSecurityPolicy|\bCSP\b"):
        k.add("must", *server, "no Content-Security-Policy header", "send one with every page, e.g. default-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'", "headers")
    if not k.anywhere(r"x-content-type-options|helmet|talisman|nosniff"):
        k.add("must", *server, "no X-Content-Type-Options: nosniff header", "send it with every answer", "headers")


def the_country(k: Look):
    name, money, dial, zone = COUNTRIES.get(k.home, ("", "", "", ""))
    if not name:
        return
    here = f"the user is in {name}"
    asked = k.request.lower()
    files = k.code(*FRONT, ".py")
    done = set()

    def once(kind, rel, at, what, fix):
        if kind not in done:
            done.add(kind)
            k.add("check", rel, at, what, fix, "country")
    for rel in files:
        t = k.text[rel]
        m = re.search(r"/\^?\(?(?:\[A-Z\]\{1,2\}|\[a-z\]\{1,2\}|\(\[A-Z)[^/\n]*\\d[^/\n]*\[A-Z(?:a-z)?\]\{2\}|\bUK postcode|SW1A ?\d", t)
        if m and k.home != "GB" and not re.search(r"\buk\b|united kingdom|england|british", asked):
            level = "must" if not re.search(r"\bcountry\b", t, re.I) else "check"
            if "postcode" not in done:
                done.add("postcode")
                k.add(level, rel, m.start(), f"only UK postcodes are accepted, but {here}", f"make it optional or accept 3 to 10 letters and digits ({name}: " + ("6 digits, often left out" if k.home == "NG" else "its own form") + ")", "country")
        m = re.search(r"\\d\{5\}\(?\??:?-?\??\[?-?\s?\]?\\d\{4\}|\bZIP code\b", t)
        if m and k.home != "US" and not re.search(r"\b(usa?|united states|america)\b", asked):
            once("zip", rel, m.start(), f"it asks for a US ZIP code, but {here}", "a postal code that fits every country, or none")
        for sign, code, own in (("\u00a3", "GBP", "GB"), ("$", "USD", "US"), ("\u20ac", "EUR", "EU")):
            rx = (rf"['\"`>(]\s*{re.escape(sign)}(?:\s?\d|\$\{{|['\"`]\s*\+|['\"`)]|\{{\{{)" if sign != "$" else r"['\"`>(]\s*\$(?:\s?\d|\$\{|['\"`]\s*\+|\{\{)") + rf"|currency['\"]?\s*[:=]\s*['\"]{code}['\"]"
            m = re.search(rx, t)
            if m and k.home != own and not (own == "US" and k.home == "CA") and not re.search(rf"{re.escape(sign)}|\b{code.lower()}\b|" + {"GBP": "pound", "USD": "dollar", "EUR": "euro"}[code], asked):
                once("money", rel, m.start(), f"prices are in {sign} ({code}), but {here}", f"{money}, unless the user asked for {sign}")
        m = re.search(r"\\\+44|\\\+1\b|\+44 ?\d|020 7946|555-?01|\(555\)", t)
        if m and dial not in ("+44", "+1"):
            once("phone", rel, m.start(), f"phone numbers follow another country's form, but {here}", f"accept {dial} and 0... numbers, and numbers from abroad")


def times(k: Look):
    zone = COUNTRIES.get(k.home, ("", "", "", ""))[3]
    front = [r for r in k.code(*FRONT) if re.search(r"(^|/)(public|static|client|src|www|assets|templates)/|\.html?$|\.(jsx|tsx|vue|svelte)$", r)]
    stored = next(((r, m.start()) for r in k.mine for m in [re.search(r"datetime\('now'\)|CURRENT_TIMESTAMP|datetime\.utcnow\(\)", k.text[r])] if m), None)
    front_or_all = front or k.code(*FRONT)
    if stored and front_or_all:
        shown = next(((r, m.start()) for r in front_or_all for m in [re.search(
            r"\$\{(?![^}]*(?:Date|format|date\w*\(|time\w*\(|when|ago))[^}]*\b(?:created_?at|updated_?at|placed_?at|createdAt|timestamp|ordered_?at)\b[^}]*\}|"
            r"\{\{(?![^}]*(?:localtime|date|strftime|format))[^}]*\b(?:created_at|updated_at|timestamp)\b[^}]*\}\}", k.text[r])] if m), None)
        if shown:
            k.add("must", *shown, f"the time is stored in UTC ({stored[0]}) and shown as it is, so it's wrong for the user", "add 'Z' and show it with toLocaleString()" + (f" (here {zone})" if zone else ""), "times")
    for rel in k.code(*SCRIPTS):
        b, t = k.bare(rel), k.text[rel]
        for m in re.finditer(r"new Date\(\)\.toISOString\(\)\s*\.\s*(?:slice\(0,\s*10\)|split\()", t):
            if b[m.start()] == t[m.start()]:
                k.add("must", rel, m.start(), "\"today\" is taken from UTC: around midnight that is the wrong day", "build it from getFullYear / getMonth / getDate", "times")
    for rel in k.code(".py"):
        for m in re.finditer(r"datetime\.utcnow\(\)|utcfromtimestamp\(", k.bare(rel)):
            k.add("check", rel, m.start(), "utcnow has no time zone, so comparing or showing it goes wrong", "datetime.now(timezone.utc), and .astimezone() to show it", "times")


def inputs(k: Look):
    for rel in k.code(".py"):
        t, b = k.text[rel], k.bare(rel)
        for m in re.finditer(r"\b(?:int|float)\(\s*request\.(?:args|form|json|values|GET|POST)\b", b):
            line = b.rfind("\n", 0, m.start())
            if not re.search(r"\btry:\s*(?:\n[^\n]*){0,4}$", b[max(0, line - 300):m.start()]):
                k.add("must", rel, m.start(), "a number from the user is converted without a check: letters give a 500 error", "try / except ValueError with a clear 400 message", "input")
        for m in re.finditer(r"(?:open|send_file|FileResponse)\([^)\n]*request\.", b):
            k.add("must", rel, m.start(), "a file name comes straight from the user (../ reaches any file)", "send_from_directory, or compare the resolved path with the folder", "input")
    for rel in k.code(*SCRIPTS):
        t, b = k.text[rel], k.bare(rel)
        m = re.search(r"\b(?:req|request)\.on\(\s*['\"]data['\"]", t)
        if m and not re.search(r"[\w)]\s*>=?\s*\w", b[m.start():m.start() + 400].replace("=>", "")):
            k.add("must", rel, m.start(), "the size of what people send isn't limited", "stop at e.g. 1 MB with 413", "input")
        for m in re.finditer(r"(?:readFile\w*|createReadStream|sendFile)\(\s*(?:path\.join\()?[^;\n]*\b(?:req\.(?:url|params|query)|pathname|urlPath)\b", b):
            if not re.search(r"startsWith\s*\(|relative\s*\(|express\.static", b):
                k.add("must", rel, m.start(), "a file is opened by a name from the address (../ reaches any file)", "resolve it and check that it stays in the public folder", "input")
        front = "document." in b or "window." in b
        if not front and re.search(r"req\.body|body\.\w+", b):
            uses = re.search(r"\b(?:INSERT|UPDATE)\b", t)
            if uses and not re.search(r"valid|schema|zod|joi|typeof|\.test\(|isNaN|isInteger|Number\.is|trim\(|check\w*\(|\.length\s*[<>]", b, re.I):
                k.add("must", rel, uses.start(), "what people send is stored without any check", "check type, length and meaning of every field; answer 400 with the field's name", "input")
    for rel in k.code(".html", ".htm"):
        t = k.text[rel]
        if re.search(r"<form\b", t, re.I) and not re.search(r"\brequired\b|pattern=|minlength|type=[\"'](email|number|tel)", t, re.I) and not k.anywhere(
                r"valid|checkValidity|setCustomValidity", k.code(*SCRIPTS)):
            k.add("must", rel, re.search(r"<form\b", t, re.I).start(), "the form is sent without checking anything", "check each box and say beside it what's wrong", "input")


def errors(k: Look):
    for rel in k.code(".py"):
        t = k.text[rel]
        rows = t.split("\n")
        try:
            tree = ast.parse(t)
        except (SyntaxError, ValueError):
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.ExceptHandler) and len(n.body) == 1 and isinstance(n.body[0], ast.Pass) and (
                    n.type is None or isinstance(n.type, ast.Name) and n.type.id in ("Exception", "BaseException")) \
                    and not any("#" in x for x in rows[n.lineno - 1:n.body[0].end_lineno]):          # (a comment there says why)
                k.add("check", rel, n.lineno, "every error is swallowed here", "catch only the error you expect, or at least log it", "errors", True)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "requests" \
                    and n.func.attr in ("get", "post", "put", "patch", "delete", "head") and not any(w.arg in ("timeout", None) for w in n.keywords):
                k.add("must", rel, n.lineno, "a web call without a time limit can hang for ever", "timeout=15", "errors", True)
    for rel in k.code(*SCRIPTS):
        t, b = k.text[rel], k.bare(rel)
        for m in re.finditer(r"catch\s*(?:\(\s*\w*\s*\))?\s*\{\s*\}", b):
            inside = t[m.start():m.end()]
            guarded = re.search(r"\b(localStorage|sessionStorage|decodeURI\w*|JSON\.parse|close|abort|unlink|focus|play)\b", t[max(0, m.start() - 160):m.start()])
            if not re.search(r"//|/\*", inside) and not guarded:
                k.add("check", rel, m.start(), "an error is swallowed here", "tell the user, or say in a comment why it doesn't matter", "errors")
        calls = [m for m in re.finditer(r"(?<![\w.])fetch\s*\(", b)]
        if calls and not re.search(r"\.ok\b|\.status\b", b):
            k.add("must", rel, calls[0].start(), "the answer of fetch is used without looking whether it worked", "if (!res.ok) show a message", "errors")
        if calls and not re.search(r"\bcatch\b", b):
            k.add("must", rel, calls[0].start(), "no internet (fetch failing) isn't handled", "try / catch with a message and a way to try again", "errors")
        for m in re.finditer(r"JSON\.parse\(\s*(?:localStorage|sessionStorage)\.getItem", b):
            if "try" not in b[max(0, m.start() - 160):m.start()]:
                k.add("must", rel, m.start(), "damaged saved data stops the whole page", "JSON.parse in try / catch, with an empty start as fallback", "errors")


def pages(k: Look):
    ids = {i for r in k.mine for i in re.findall(r"\b(?:id|name)\s*=\s*[\"'`]([\w-]+)[\"'`]", k.text[r])}
    for rel in k.code(".html", ".htm", ".js", ".jsx", ".tsx", ".vue", ".svelte"):
        t, is_page = k.text[rel], rel.endswith((".html", ".htm"))
        t = re.sub(r"<!--.*?-->", lambda m: re.sub(r"[^\n]", " ", m.group(0)), t, flags=re.S)
        for m in re.finditer(r"<img\b[^>]*>", t, re.I):
            if not re.search(r"\balt\s*=", m.group(0), re.I):
                k.add("must", rel, m.start(), "a picture without a description", "alt=\"what it shows\" (alt=\"\" when it's only decoration)", "accessibility")
        for m in re.finditer(r"<(input|select|textarea)\b((?:[^>\"'`]|\"[^\"]*\"|'[^']*')*)>", t, re.I):
            a = m.group(2)
            if re.search(r"type\s*=\s*[\"']?(hidden|submit|button|reset|image)", a, re.I) or re.search(r"aria-label|title\s*=|\$\{|\{\.\.\.|['\"]\s*\+|\+\s*['\"]", a, re.I):
                continue
            own = re.search(r"\bid\s*=\s*[\"'{]*([\w-]+)", a)
            before = t[max(0, m.start() - 400):m.start()]
            wrapped = before.lower().rfind("<label") > before.lower().rfind("</label")
            if not wrapped and not (own and re.search(rf"(?:for|htmlFor)\s*=\s*[\"'{{]*{re.escape(own.group(1))}\b", k.text[rel])):
                k.add("must", rel, m.start(), f"a box without a label ({(re.search(r'name\s*=\s*.([\w-]+)', a) or [m.group(1), m.group(1)])[1]})", "<label for=...>: a placeholder isn't one", "accessibility")
        for m in re.finditer(r"<(button|a)\b((?:[^>\"'`]|\"[^\"]*\"|'[^']*')*)>((?:(?!</?\1\b).){0,1500})</\1>", t, re.I | re.S):
            inside = re.sub(r"<svg\b.*?</svg>|<!--.*?-->", "", m.group(3), flags=re.S | re.I)
            if not re.search(r"aria-label|title\s*=", m.group(2) + inside, re.I) and not re.search(r"\balt\s*=\s*[\"'{]+[^\"'}]", inside) \
                    and not re.sub(r"<[^>]*>|&times;|[\s\u00d7\u2715\u2716]", "", inside):
                k.add("must", rel, m.start(), f"a {'button' if m.group(1).lower() == 'button' else 'link'} with only a picture: a screen reader says nothing", "aria-label=\"what it does\"", "accessibility")
        if is_page and re.search(r"<html\b", t, re.I):
            for rx, what, fix in ((r"<html\b[^>]*\blang\s*=", "the page doesn't say its language", '<html lang="en">'),
                                  (r"<meta\b[^>]*name\s*=\s*[\"']viewport", "it isn't made for phones", '<meta name="viewport" content="width=device-width, initial-scale=1">'),
                                  (r"<title\b[^>]*>\s*\S", "the page has no title", "<title>")):
                if not re.search(rx, t, re.I):
                    k.add("must", rel, 0, what, fix, "accessibility")
        for m in re.finditer(r"<(?:a|link|script|img|source)\b[^>]*?\b(?:href|src)\s*=\s*([\"'])([^\"'<>]*)\1", t, re.I):
            ref = m.group(2).strip()
            if ref in ("#", "") and m.group(0)[1:3].lower() in ("a ", "a\n") and not re.search(r"\b(onclick|data-|role=|id=|class=\"[^\"]*js-)", t[m.start():t.find(">", m.start()) + 1]):
                k.add("must", rel, m.start(), "a link that goes nowhere", "give it its page, or make it a button", "links")
            elif re.fullmatch(r"#[\w-]+", ref) and is_page and ref[1:] not in ids and ref[1:] not in ("top", "main"):
                k.add("must", rel, m.start(), f"the link {ref} has no place to go to", "add that id", "links")
            elif is_page and ref and not re.search(r"^[a-z][\w+.-]*:|^//|^#|[{}<>$%]", ref, re.I):
                path = re.split(r"[?#]", ref)[0]
                here = (k.root / rel).parent
                tops = [k.root, k.root / "public", k.root / "static", here]
                tries = [(b / path.lstrip("/")) for b in (tops if path.startswith("/") else [here])]
                served = k.anywhere(re.escape(path), k.code(*SCRIPTS, ".py")) if "/" in path else False
                if path and not any(x.exists() or (x.suffix == "" and x.with_suffix(".html").exists()) for x in tries) and not served:
                    k.add("must" if not path.startswith("/") else "check", rel, m.start(), f"{path} isn't there", "fix the name or add the file", "links")
    for rel in k.code(".css"):
        for m in re.finditer(r"outline\s*:\s*(?:none|0)\b", k.text[rel]):
            if not re.search(r":focus(-visible)?[^{]*\{[^}]*(outline|box-shadow|border)[^:]*:\s*(?!none|0\b)", k.text[rel]):
                k.add("must", rel, m.start(), "with the keyboard you can't see where you are", "a clear :focus-visible outline", "accessibility")
                break


def leftovers(k: Look):
    for rel in k.mine:
        t, ext = k.text[rel], Path(rel).suffix.lower()
        for m in re.finditer(r"^(?:<{7} |={7}$|>{7} )", t, re.M):
            k.add("must", rel, m.start(), "a merge conflict is still in the file", "choose one side", "leftovers")
            break
        for i, x in enumerate(t.split("\n"), 1):
            if len(x) < 400 and ce.ELIDED.match(x) and x.strip() not in ("...", "\u2026", "# ...", "// ...", "/* ... */") and ext not in (".html", ".css", ".json"):
                k.add("must", rel, i, f"a placeholder where code should be: {x.strip()[:60]}", "write the real code", "leftovers", True)
        for m in re.finditer(r"(?:#|//|<!--|/\*)\s*(TODO|FIXME|XXX|HACK)\b[^\n]{0,70}|\blorem ipsum\b|\b(your[-_ ]?(?:domain|company|name|api[-_ ]?key))\b(?=[^\n]{0,30}(?:here|\.com))", t, re.I):
            k.add("check", rel, m.start(), f"not finished: {m.group(0).strip()[:70]}", "finish it, or tell the user", "leftovers")
        if ext in ct.SCRIPT:
            b = k.bare(rel)
            for m in re.finditer(r"\bdebugger\b\s*;?", b):
                k.add("must", rel, m.start(), "debugger stops the page", "take it out", "leftovers")
            front = re.search(r"(^|/)(public|static|client|assets|www)/", rel) or "document." in b
            logs = list(re.finditer(r"\bconsole\.(?:log|debug)\s*\(", b))
            if logs and front:
                k.add("must", rel, logs[0].start(), f"{len(logs)} console.log left in the page's code", "take them out", "leftovers")
        if ext == ".py":
            b = k.bare(rel)
            for m in re.finditer(r"\bbreakpoint\(\)|\bpdb\.set_trace\(\)|^\s*print\(\s*f?(?=\s)", b, re.M):
                if "print" in m.group(0) and not re.match(r"\s*print\(\s*f?[\"'](DEBUG|debug|here|xxx|>>>|---)", t[m.start():m.start() + 80].lstrip("\n")):
                    continue
                k.add("must", rel, m.start(), "a debugging line is still there", "take it out", "leftovers")
    for rel in [r for r in k.text if cm.is_test(r)]:
        m = re.search(r"\b(?:it|test|describe)\.only\(", k.text[rel])
        if m:
            k.add("must", rel, m.start(), ".only leaves all other tests out", "take .only away", "leftovers")


RULES = [secrets, injection, signing_in, headers, the_country, times, inputs, errors, pages, leftovers]
LABEL = {"secret": "Keys", "injection": "Injection", "sign-in": "Sign-in", "headers": "Headers", "country": "Country and currency", "times": "Times", "input": "Input checks",
         "errors": "Error handling", "accessibility": "Accessibility", "links": "Links", "leftovers": "Left behind"}


def review(root: Path, home: str = "", request: str = "") -> list[Finding]:
    k = Look(root, home, request)
    for rule in RULES:
        rule(k)
    return sorted(set(k.found), key=lambda f: (f.level != "must", list(LABEL).index(f.rule), f.file, f.line))


# ── what changed ──
def changed(root: Path) -> dict[str, set[int] | None]:
    """The files changed since the last commit, or else in Angelic's last sets of changes, with the new lines (None: the whole file)."""
    from . import code_git
    got = code_git.changed_lines(root)
    if got is not None:
        return got
    out: dict[str, set[int] | None] = {}
    box = ce._box(root)
    for d in sorted(box.iterdir()) if box.is_dir() else []:
        try:
            note = json.loads((d / "set.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for f in note["files"]:
            rel, p = f["path"].replace("\\", "/"), root / f["path"]
            if not p.is_file():
                continue
            if f["old"] is None:
                out[rel] = None
            elif out.get(rel, set()) is not None:
                try:
                    old = ct.plain(ct.decode((d / f["old"]).read_bytes())[0]).split("\n")
                except (OSError, UnicodeError, ct.NotText):
                    continue
                rows = ce._changed_rows(old, ct.text_of(p).split("\n"))
                out[rel] = (out.get(rel) or set()) | {i for a, b in rows for i in range(a, b + 1)}
    return out


def _in(f: Finding, what: dict[str, set[int] | None]) -> bool:
    if f.file not in what:
        return False
    lines = what[f.file]
    # what is missing (a header, a limit) has no line of its own: it counts when its file was touched
    return lines is None or f.rule in ("headers", "sign-in", "times") or any(abs(f.line - n) <= 2 for n in lines)


def rows(found: list[Finding], most: int = 25) -> str:
    out, last = [], ""
    for f in found[:most]:
        if f.rule != last:
            out.append(LABEL[f.rule] + ":")
            last = f.rule
        same = [g for g in found if (g.rule, g.what) == (f.rule, f.what)]
        if same[0] is not f:
            continue
        more = f" (and {len(same) - 1} more: {', '.join(f'{Path(g.file).name}:{g.line}' for g in same[1:4])})" if len(same) > 1 else ""
        out.append(f"  {'!' if f.level == 'must' else '?'} {f.file}:{f.line} {f.what}{more}. Fix: {f.fix}")
    keep = [x for i, x in enumerate(out) if x.startswith("  ") or i + 1 < len(out) and out[i + 1].startswith("  ")]
    return "\n".join(keep)


def report(ctx, root: Path, everything: bool = False, only: str = "") -> str:
    from . import request_of
    try:
        asked = request_of(ctx)
    except AttributeError:
        asked = ""
    what = {} if everything else changed(root)
    if only:
        only = only.replace("\\", "/").strip("./")
        what = {r: None for r in cm.index(root) if r == only or r.startswith(only + "/")}
        if not what:
            return f"Error: no source file {only!r} in {root.name}."
    found = review(root, country(ctx), asked)
    mine = found if everything or not what else [f for f in found if _in(f, what)]
    others = len(found) - len(mine)
    head = f"Review of {'the whole project' if everything or not what else f'{len(what)} changed files'} in {root.name}: "
    must = sum(f.level == "must" for f in mine)
    gone = cm.tests_for(root, set(what)) if what else ["-"]
    src = [r for r in what if Path(r).suffix.lower() in ct.SOURCE - {".css", ".html", ".sql"} and not cm.is_test(r)]
    tail = ("\nTests: no test reaches " + ", ".join(src[:5]) + ". Add one that fails without this change.") if src and not gone else ""
    if others and what:
        tail += f"\n({others} more in files or lines you didn't change: path=all shows them. Mention them to the user; don't fix them unasked.)"
    if not mine:
        return head + "nothing from the checklist. That's no proof it works: code_check is." + tail
    return (head + f"{must} to fix (!), {len(mine) - must} to decide (?: right only if the user asked for it)\n" + rows(mine) + tail
            + "\nFix the ! ones with edit_file, then code_check again.")
