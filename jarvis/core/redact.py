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

SHAPES = [
    re.compile(r"\b(sk-(?:or-|ant-|proj-)?[A-Za-z0-9_\-]{16,})"),        # OpenAI / OpenRouter / Anthropic style
    re.compile(r"\b(gsk_[A-Za-z0-9]{20,})"),                             # Groq
    re.compile(r"\b(AIza[0-9A-Za-z_\-]{30,})"),                          # Google
    re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{30,})"),                       # GitHub
    re.compile(r"\b(xox[abposr]-[A-Za-z0-9\-]{10,})"),                   # Slack
    re.compile(r"\b(ya29\.[A-Za-z0-9_\-]{20,})"),                        # Google OAuth access token
    re.compile(r"\b(eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,})"),   # JWT
    re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._\-]{16,})"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]+?-----END [A-Z ]*PRIVATE KEY-----"),
]
CREDENTIAL = re.compile(
    r"(?i)\b(password|passwd|pwd|passcode|pass code|pin(?: code| number)?|otp|one[- ]time (?:code|password)|"
    r"verification code|security code|cvv|cvc|api[_ ]?key|secret|token)\b(\s*(?:is|was|=|:|-)\s*|\s+)"
    r"([^\s,;\"']{3,})")
CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
SECRET_ENV = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASS|CREDENTIAL", re.I)
_known: dict[str, str] | None = None


def _known_secrets() -> dict[str, str]:
    global _known
    if _known is None:
        _known = {v: k for k, v in os.environ.items() if SECRET_ENV.search(k) and v and len(v) >= 8}
    return _known


def refresh():
    """Call after .env changes (e.g. new keys saved)."""
    global _known
    _known = None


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
        except Exception:
            pass
        return True
