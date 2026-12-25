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


def _known_secrets() -> dict[str, str]:
    """Read afresh each time: keys are loaded after the first log line, and new ones can be saved while Junior runs."""
    got = {v: k for k in list(os.environ) if SECRET_ENV.search(k) and len(v := os.environ.get(k) or "") >= 8}
    return dict(sorted(got.items(), key=lambda x: -len(x[0])))


def own_keys() -> frozenset:
    """The values of the keys in Junior's own .env."""
    global _own
    from ..config import ROOT
    try:
        at = (ROOT / ".env").stat().st_mtime
    except OSError:
        return frozenset()
    if at != _own[0]:
        from dotenv import dotenv_values
        _own = at, frozenset(v for k, v in dotenv_values(ROOT / ".env").items() if SECRET_ENV.search(k) and v and len(v) >= 8)
    return _own[1]


def without_keys(env=None) -> dict:
    """An environment for programs Junior starts: a script or package it runs has no business with Junior's own AI keys."""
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
    """Tool output on its way to a model: strips Junior's own keys, runtime tokens, private keys, OAuth tokens, and Luhn cards."""
    if not text:
        return text
    for v in own_keys() | _runtime_tokens():
        if v in text:
            text = text.replace(v, "[my own key: hidden]")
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
        for f in [*Path(root).glob(".env*"), *Path(root).glob("*/.env*")][:12]:
            if f.is_file() and not re.search(r"example|sample|template", f.name, re.I) and f.stat().st_size < 200_000:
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
    so ordinary talk ("password manager", "pin the tab") stays readable in Junior's memory."""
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
