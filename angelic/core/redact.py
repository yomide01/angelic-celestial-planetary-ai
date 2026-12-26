"""Secret redaction: nothing that looks like a key, token, password or card number reaches a log, the memory
database or (where avoidable) an AI provider.

Three layers:
  1. Known secrets: the values of every KEY / TOKEN / SECRET / PASSWORD variable in the environment (.env).
  2. Shapes of secrets: provider API keys, bearer tokens, JWTs, private-key blocks, card numbers (Luhn-checked).
  3. Spoken / typed credentials: "password is ...", "pin: ...", "otp 123456" keep the label, lose the value.
"""
from __future__ import annotations

import os
import re
import traceback

SHAPES = [
    re.compile(r"\b(sk-(?:or-|ant-|proj-)?[A-Za-z0-9_\-]{16,})"),        # OpenAI / OpenRouter / Anthropic style
    re.compile(r"\b(gsk_[A-Za-z0-9_\-]{20,})"),                          # Groq
    re.compile(r"\b(AIza[0-9A-Za-z_\-]{30,})"),                          # Google
    re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{30,})"),                       # GitHub
    re.compile(r"\b(github_pat_[A-Za-z0-9_]{30,}|hf_[A-Za-z0-9]{30,}|nvapi-[A-Za-z0-9_\-]{30,}|GOCSPX-[A-Za-z0-9_\-]{20,}|AKIA[0-9A-Z]{16})\b"),
    re.compile(r"\b(xox[abposr]-[A-Za-z0-9\-]{10,})"),                   # Slack
    re.compile(r"\b(ya29\.[A-Za-z0-9_\-]{20,})"),                        # Google OAuth access token
    re.compile(r"\b(eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,})"),   # JWT
    re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._\-]{16,})"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]+?-----END [A-Z ]*PRIVATE KEY-----"),
]
CREDENTIAL = re.compile(
    r"(?i)\b(password|passwd|pwd|passcode|pass code|pin(?: code| number)?|otp|one[- ]time (?:code|password)|"
    r"verification code|security code|cvv|cvc|api[_ ]?key|secret|token)\b([\"']?\s*(?:is|was|=|:|-)\s*[\"']?|\s+)"
    r"([^\s,;\"']{3,})")
CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
SECRET_ENV = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASS|CREDENTIAL", re.I)
_own: tuple[float, frozenset] = (-1.0, frozenset())


# Files that are there to hold keys and passwords, whoever they belong to
_KEY_FILE = re.compile(r"^(?:[\w-]*\.env(?:\.[\w.-]+)?|\.envrc|credentials\.\w+|client_secret.*\.json|service[-_]?account.*\.json|[\w-]*secrets?\.(?:json|ya?ml|toml|ini|txt)|"
                       r".*passwords?[\w ().-]*\.(?:txt|csv|json)|\.npmrc|\.pypirc|[._]netrc|\.git-credentials|\.pgpass|id_(?:rsa|dsa|ecdsa|ed25519)|"
                       r"[^\\/]+\.(?:pem|ppk|pfx|p12|key|kdbx?|jks|keystore))$", re.I)
_NO_KEYS_IN_IT = re.compile(r"example|sample|template|\.dist$|^(?:process|meta|import\.meta)\.env|^(?:e|ev|evt|event|item|obj|this|self|props|entry|row|x)\.key$", re.I)
_LOOKS_ONLY = re.compile(r"^\s*(?:get-content|gc|cat|type|select-string|sls|findstr|test-path|get-item|gi|get-childitem|gci|ls|dir|git\s+(?:check-ignore|status|ls-files))\b[^|;&{}()`<>\n]*$", re.I)
_PLAIN = re.compile(r"^(?:x+|\*+|\.+|change[_ -]?me|your[_ -].*|<.*>|example|test|none|null|true|false|yes|no|on|off|\d{1,5}|development|production|staging|local|debug|info|warn(?:ing)?|error|"
                    r"localhost|(?:https?://)?(?:localhost|127\.0\.0\.1)(?::\d+)?(?:/[\w/-]*)?)?$", re.I)
_GIVEN = re.compile(r"([A-Za-z_][\w.-]*[\"']?[ \t]*[=:][ \t]*)(\S.*)$")


def key_file(path) -> bool:
    """A .env, a private key, a list of passwords...: in any folder, also in the user's own projects."""
    text = str(path or "").replace("/", "\\").rstrip("\\")
    name = text.rsplit("\\", 1)[-1]
    return bool(_KEY_FILE.match(name) and not _NO_KEYS_IN_IT.search(name)) or bool(re.search(r"\\\.aws\\credentials$", text, re.I))


def names_key_file(cmd: str) -> bool:
    """Does a command name such a file?"""
    return any(key_file(w) for w in re.split(r"[\s'\"|;,()<>{}=]+", cmd or "") if w)


_PRIVATE_KEY = re.compile(r"(?:^|[\\/])(?:id_(?:rsa|dsa|ecdsa|ed25519)|[^\\/]+\.(?:pem|ppk|key))$|[\\/]\.ssh[\\/][^\\/]*\*", re.I)


def names_private_key(cmd: str) -> bool:
    """Does a command name a private key file (or a wildcard in .ssh)?"""
    return any(_PRIVATE_KEY.search(w) for w in re.split(r"[\s'\"|;,()<>{}=]+", cmd or "") if w)


def only_shows(cmd: str) -> bool:
    """It just shows or lists it, so what it prints can be hidden. Anything else (encoding it, copying it, a program that reads it) can't be followed."""
    return bool(_LOOKS_ONLY.match(cmd or ""))


def _value(v: str) -> str:
    bare = re.sub(r"\s+#.*$", "", v).strip().strip("\"',")
    return v if _PLAIN.match(bare) else "[hidden]"


def hide_given(text: str) -> str:
    """NAME=value: the name stays, the value goes."""
    return "\n".join(_GIVEN.sub(lambda m: m.group(1) + _value(m.group(2)), line) for line in text.split("\n"))


def hide_values(text: str, name: str = "") -> str:
    """What is in a file of keys, without the keys: which names are set, never to what."""
    import json
    text = re.sub(r"-----BEGIN [^-]+-----[\s\S]*?(?:-----END [^-]+-----|\Z)", "[a private key or certificate: hidden]", text)
    if name.lower().endswith(".csv"):
        rows = [r for r in text.splitlines() if r.strip()]
        return f"{rows[0]}\n[{len(rows) - 1} rows with passwords: hidden]" if rows else ""
    if text.lstrip()[:1] in "{[":
        def clean(x):
            if isinstance(x, dict):
                return {k: clean(v) for k, v in x.items()}
            if isinstance(x, list):
                return [clean(v) for v in x]
            return x if isinstance(x, bool) or x is None else _value(str(x))
        try:
            return json.dumps(clean(json.loads(text)), indent=2, ensure_ascii=False)
        except ValueError:
            pass
    out = []
    for line in text.split("\n"):
        s = line.strip()
        if not s or re.fullmatch(r"\[[^\]]+\]", s) or s.startswith("[a private key"):
            out.append(line)
        elif _GIVEN.search(line):
            out.append(_GIVEN.sub(lambda m: m.group(1) + _value(m.group(2)), line))
        elif s.startswith(("#", ";", "//")) and " " in s:
            out.append(line)
        else:                       # the rest of a value over several lines, or a list without names
            out.append("[hidden]")
    return "\n".join(out)


def hide_quoted_lines(text: str) -> str:
    """A search that found something in a file of keys shows its lines: "app\\.env:3: KEY=..."."""
    if not re.search(r"\.env\b|secret|credential|password|netrc|npmrc|pypirc", text, re.I):
        return text
    out = []
    for line in text.split("\n"):
        m = re.match(r"\s*[\[(>-]*\s*((?:[A-Za-z]:)?[^:|\n]{1,240}?)(:\d+[: ]|:\s)(.*)$", line)
        out.append(f"{line[:m.start(3)]}{hide_given(m.group(3))}" if m and key_file(m.group(1).strip()) else line)
    return "\n".join(out)


def _known_secrets() -> dict[str, str]:
    """Read afresh each time: keys are loaded after the first log line, and new ones can be saved while Angelic runs."""
    got = {v: k for k in list(os.environ) if SECRET_ENV.search(k) and len(v := os.environ.get(k) or "") >= 8}
    return dict(sorted(got.items(), key=lambda x: -len(x[0])))


def own_keys() -> frozenset:
    """The values of Angelic's own keys (config.py)."""
    global _own
    from ..config import KEYS, ROOT, keys
    at = 0.0
    for p in (ROOT / ".env", KEYS):
        try:
            at += p.stat().st_mtime
        except OSError:
            pass
    if at != _own[0]:
        from dotenv import dotenv_values
        _own = at, frozenset(v for k, v in (*dotenv_values(ROOT / ".env").items(), *keys().items()) if SECRET_ENV.search(k) and v and len(v) >= 8)
    return _own[1]


def without_keys(env=None) -> dict:
    """An environment for programs Angelic starts: a script or package it runs has no business with Angelic's own AI keys."""
    mine = own_keys()
    return {k: v for k, v in (os.environ if env is None else env).items() if v not in mine}


def _runtime_tokens() -> frozenset:
    """Short-lived local tokens (control.token, mcp.json OAuth tokens) that must never reach cloud models."""
    from ..config import DATA
    out = set()
    try:
        tok = (DATA / "control.token").read_text(encoding="ascii").strip()
        if len(tok) >= 12:
            out.add(tok)
    except OSError:
        pass
    try:
        import json
        mcp = json.loads((DATA / "mcp.json").read_text(encoding="utf-8"))
        for v in (mcp.values() if isinstance(mcp, dict) else []):
            if isinstance(v, dict):
                for k in ("access", "refresh", "token"):
                    val = v.get(k)
                    if isinstance(val, str) and len(val) >= 12:
                        out.add(val)
    except (OSError, ValueError):
        pass
    return frozenset(out)


def mask(text: str) -> str:
    """Tool output on its way to a model: strips Angelic's own keys, runtime tokens, private keys, OAuth tokens, and Luhn cards."""
    if not text:
        return text
    for v in own_keys() | _runtime_tokens():
        if v in text:
            text = text.replace(v, "[my own key: hidden]")
    for rx in SHAPES[:6]:       # keys of the well-known services, wherever they stood (with a figure in them: "sk-loading-spinner" is a style, not a key)
        text = rx.sub(lambda m: m.group(0).replace(m.group(1), "[key: hidden]") if re.search(r"\d", m.group(1)) else m.group(0), text)
    for rx in SHAPES[6:]:       # ya29.*, JWT, Bearer, PEM private keys
        text = rx.sub(lambda m: m.group(0).replace(m.group(1), "[secret]") if m.re.groups else "[secret]", text)

    def _card(m):
        digits = re.sub(r"\D", "", m.group(0))
        return "[card number]" if 13 <= len(digits) <= 19 and _luhn(digits) else m.group(0)
    return CARD.sub(_card, text)


_projects: dict[str, tuple] = {}
NO_REAL_KEY = re.compile(r"^(x+|\*+|\.+|change[_ -]?me|your[_ -].*|<.*>|example|test|none|null|true|false|\d{1,5})$", re.I)


def project_keys(root) -> dict[str, str]:
    """{value: name} of the keys and passwords in a project's own .env files (not the .example ones)."""
    from pathlib import Path
    files = []
    try:
        for f in dict.fromkeys([*Path(root).glob(".env*"), *Path(root).glob("*.env"), *Path(root).glob("*/.env*")][:16]):
            if f.is_file() and key_file(f) and f.stat().st_size < 200_000:
                files.append((str(f), f.stat().st_mtime_ns))
    except OSError:
        return {}
    was = _projects.get(str(root))
    if was and was[0] == files:
        return was[1]
    from dotenv import dotenv_values
    got: dict[str, str] = {}
    for f, _ in files:
        try:
            for k, v in dotenv_values(f, interpolate=False).items():
                if v and SECRET_ENV.search(k) and not NO_REAL_KEY.match(v):
                    got[v] = k
                elif v and re.fullmatch(r"[\w+/=.\-]{20,}", v) and re.search(r"\d", v) and re.search(r"[A-Za-z]", v):      # no telling name, but it looks like one
                    got[v] = k
                elif v and (m := re.search(r"://[^/\s:@]*:([^@\s]{4,})@", v)):      # a database address with its password in it
                    got[m.group(1)] = k
        except (OSError, UnicodeError):
            continue
    if len(_projects) > 20:
        _projects.clear()
    _projects[str(root)] = (files, got)
    return got


def mask_project(text: str, roots) -> str:
    """The same for the keys of the user's projects: a model works with their names, it never needs the values."""
    for root in roots:
        for v, k in sorted(project_keys(root).items(), key=lambda x: -len(x[0])):
            said = f"[{k}: hidden]"
            if len(v) >= 8:
                text = text.replace(v, said)
            # a short one, or one that was cut off: only where it is given to its name
            text = re.sub(rf"(\b{re.escape(k)}[ \t]*=[ \t]*[\"']?){re.escape(v[:6])}[^\s\"']*", lambda m, said=said: m.group(1) + said, text)
    return text


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def _hide(m) -> str:
    """"password is X" / "pin: X" hide any X; "password X" only when X looks like one (it has a digit or symbol),
    so ordinary talk ("password manager", "pin the tab") stays readable in Angelic's memory."""
    if not m.group(2).strip() and not re.search(r"[\d@#$%^&*!]", m.group(3)):
        return m.group(0)
    return f"{m.group(1)}{m.group(2)}[hidden]"


def redact(text) -> str:
    if text is None:
        return ""
    s = str(text)
    if not s:
        return s
    for value, name in _known_secrets().items():
        if value in s:
            s = s.replace(value, f"[secret:{name}]")
    for rx in SHAPES:
        s = rx.sub(lambda m: m.group(0).replace(m.group(1), "[secret]") if m.re.groups else "[secret]", s)
    s = CREDENTIAL.sub(_hide, s)

    def card(m):
        digits = re.sub(r"\D", "", m.group(0))
        return "[card number]" if 13 <= len(digits) <= 19 and _luhn(digits) else m.group(0)
    return CARD.sub(card, s)


BULKY = {"content", "code", "text", "body", "html", "data", "lyrics"}


def redact_args(args) -> dict:
    """Tool arguments as they may be logged: secrets removed, bulky text reduced to its size."""
    if not isinstance(args, dict):
        return {"_": redact(args)[:300]}
    out = {}
    for k, v in args.items():
        if isinstance(v, str):
            if k.lower() in BULKY and len(v) > 160:
                out[k] = f"<{len(v)} characters>"
            else:
                out[k] = redact(v)[:400]
        elif isinstance(v, (list, dict)):
            out[k] = redact(str(v))[:400]
        else:
            out[k] = v
    return out


class RedactingFilter:
    """logging filter: scrubs every log record before any handler writes it."""

    def filter(self, record) -> bool:
        try:
            msg = record.getMessage()
            clean = redact(msg)
            if clean != msg:
                record.msg, record.args = clean, ()
            if record.exc_info and record.exc_info[0] and not record.exc_text:      # crash texts too
                record.exc_text = redact("".join(traceback.format_exception(*record.exc_info)).rstrip())
        except Exception:
            pass
        return True
