"""Angelic's brains: several free AI models with automatic failover.

Brains are tried in the order given in config.yaml. A brain that is rate-limited,
out of daily quota or down "rests" for a while and the next one answers. As soon
as the main brain's rest is over it answers again.
"""
from __future__ import annotations

import base64
import concurrent.futures as cf
import dataclasses
import datetime
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import logging

import openai
from openai import OpenAI
from openai.types.chat import ChatCompletion

from .config import DATA
from .net import net
from . import naming
from .util import est_tokens, fmt_seconds

log = logging.getLogger("angelic.brains")
_POOL = cf.ThreadPoolExecutor(max_workers=16, thread_name_prefix="brain")


PAID: set[str] = set()             # addresses of services the owner agreed to pay for


def is_free(base_url: str, model: str | None) -> bool:
    """Free models only, unless the owner said that this service may cost money (setup: "paid"): then PAID has its address.
    (Gemini and Groq keys without billing can't be charged; their paid-only models are refused here all the same.)"""
    if any(p in base_url for p in PAID):
        return True
    m = (model or "").lower()
    if "openrouter.ai" in base_url:
        return m.endswith(":free") or m == "openrouter/free"
    if "googleapis.com" in base_url:
        return not re.search(r"gemini-4-(carbon|neon|argon)|gemini-[\d.]+-pro\b", m)
    return not re.search(r"api\.(openai|anthropic)\.com", base_url)      # these have no free tier


@dataclass
class Brain:
    name: str
    provider: str
    base_url: str
    api_key: str | None
    configured_model: str = "auto"
    prefer: list[str] = field(default_factory=list)
    avoid: list[str] = field(default_factory=list)
    max_prompt_tokens: int = 30000
    max_output_tokens: int = 4096
    vision: bool = False
    vision_auto: bool = False
    model: str | None = None
    context_window: int | None = None
    cooldown_until: float = 0.0
    cooldown_reason: str = ""
    strikes: int = 0         # failures in a row: each one makes the next rest twice as long
    disabled: str | None = None
    client: Any = None
    group: str = ""          # the brain slot this belongs to (main / backup-1 / backup-2)
    fixed: bool = False      # an extra model of a slot: never auto-replaced, just switched off if it goes away
    extra: dict = field(default_factory=dict)  # extra request fields (e.g. reasoning_effort) from config
    roles: dict = field(default_factory=dict)  # role scores from config, overriding the registry (core.models)
    reserve: bool = False    # a helper model: answers main requests only when every main brain is unavailable
    scarce: bool = False     # tiny shared allowance (OpenRouter free: 50 a day for the whole account): never
                             # asked "as well" just because another model is slow
    token_ratio: float = 1.0  # real prompt tokens / Angelic's estimate, learned from replies (so requests fit)
    tpm_limit: int | None = None   # the provider's tokens-per-minute limit, when it says (Groq: 8000)
    daily_limit: int | None = None  # requests a day, when known (from the provider's headers or config)
    daily_left: int | None = None
    used: int = 0            # answers given since Angelic started
    avg_seconds: float = 0.0  # how long this model usually takes (smoothed), so "slow" is judged per model
    timed_at: float = 0.0     # when that was last seen (services recover: an old "slow" is forgotten)
    local: bool = False      # the offline brain on this laptop (local_brain.py): short prompt, few tools
    limits: dict = field(default_factory=dict)  # the provider's published limits (config): rpm, rpd, tpm, tpd
    streams: int = 2         # answers piece by piece: 2 = and counts the tokens at the end, 1 = without the count, 0 = it can't

    @property
    def label(self) -> str:
        return f"{self.name} ({self.provider}/{self.model or '?'})"

    @property
    def key(self) -> str:
        return f"{self.name}:{self.model}"

    @property
    def prompt_budget(self) -> int:
        """How many tokens (by Angelic's estimate) a prompt may have so the REAL count still fits."""
        return int(self.max_prompt_tokens / max(1.0, self.token_ratio))

    def provider_rest(self, now: float | None = None) -> tuple[float, str] | None:
        """The whole provider, or the allowance this model shares with others, is used up: (until, reason)."""
        now = now or time.time()
        r, p = PROVIDER_REST.get(self.base_url), LEDGER.pool(self)
        if p.until > now and not (r and r[0] > p.until):
            r = (p.until, FRIENDLY["daily_quota"] if p.day else "this minute's allowance used")
        return r if r and r[0] > now else None

    def rest_left(self, now: float | None = None) -> float:
        """Seconds until it may be asked again (0 or less = now)."""
        now = now or time.time()
        pr = self.provider_rest(now)
        return max(self.cooldown_until, pr[0] if pr else 0.0) - now

    def ready(self, now: float | None = None) -> bool:
        now = now or time.time()
        return (self.disabled is None and bool(self.model) and self.cooldown_until <= now
                and is_free(self.base_url, self.model) and self.provider_rest(now) is None)

    def allowance(self, now: float | None = None) -> tuple[float, float, float] | None:
        """(share of today's allowance left 0-1, requests a day, share of the day still to come), or None if the provider
        never said there is a daily limit."""
        got = LEDGER.pool(self).today(now or time.time())
        if got is None and self.daily_left is not None and self.daily_limit:
            got = self.daily_left / self.daily_limit, self.daily_limit, 0.5
        return got

    def state(self) -> str:
        if self.disabled:
            return f"off: {self.disabled}"
        if not self.model:
            return "no model picked yet"
        if not is_free(self.base_url, self.model):
            return "off: not a free model"
        pr = self.provider_rest()
        left = self.cooldown_until - time.time()
        if pr and pr[0] - time.time() > left:
            return f"resting {fmt_seconds(pr[0] - time.time())} ({pr[1]})"
        if left > 0:
            return f"resting {fmt_seconds(left)} ({self.cooldown_reason})"
        if self.daily_left is not None and self.daily_limit:
            return f"ready ({self.daily_left}/{self.daily_limit} left today)"
        a = self.allowance()
        return f"ready ({a[0]:.0%} of today's allowance left)" if a else "ready"


# A provider whose WHOLE account is out (e.g. OpenRouter's 50 free requests a day are shared by every free model):
# base_url -> (until, reason). Every brain/helper of that provider rests, instead of each wasting a request to
# find out.
PROVIDER_REST: dict[str, tuple[float, str]] = {}


# ── What is left of every free allowance, known BEFORE asking ──────────────
# Counted here (and kept across restarts), corrected by what the providers say in their headers and refusals.
USAGE_FILE = DATA / "brain_usage.json"
DAY = 86400.0
LEARNED_FOR = 7 * DAY       # a limit a provider told us is believed this long, then found out again (it may have changed)
_COST = {"rpm": lambda i, o: 1, "rpd": lambda i, o: 1, "tpm": lambda i, o: i + o, "tpd": lambda i, o: i + o,
         "itpm": lambda i, o: i, "otpm": lambda i, o: o}


def _day_zone(base_url: str) -> str | None:
    """Whose midnight starts a new allowance. None = no midnight: it refills bit by bit (Groq: 100 a day = one every 14m24s,
    measured from its own reset headers)."""
    return "America/Los_Angeles" if "googleapis" in base_url else "UTC" if "openrouter.ai" in base_url else None


def _next_midnight(zone: str, now: float) -> float:
    try:
        from zoneinfo import ZoneInfo
        d = datetime.datetime.fromtimestamp(now, ZoneInfo(zone))
        return (d.replace(hour=0, minute=0, second=0, microsecond=0) + datetime.timedelta(days=1)).timestamp()
    except Exception:                       # no time zone data: UTC, or Pacific standard time
        shift = 0 if zone == "UTC" else 8 * 3600
        return now - (now - shift) % DAY + DAY


class Pool:
    """One free allowance: usually one model's. OpenRouter counts all its free models together, and Google counts some
    models as one (its refusals name the one that is counted)."""

    def __init__(self, zone: str | None = None, saved: dict | None = None):
        s = saved or {}
        self.zone = zone
        self.log: list[list] = [list(x) for x in s.get("log", [])]           # [time, tokens in, tokens out] per request
        self.lim: dict[str, list] = dict(s.get("lim", {}))                   # kind -> [limit, when the provider said so]
        self.mark: dict[str, list] = dict(s.get("mark", {}))                 # kind -> [time, used at that time], from the provider
        self.until, self.day = float(s.get("until", 0)), bool(s.get("day"))  # refused until then

    def limits(self, now: float) -> dict[str, float]:
        return {k: v[0] for k, v in self.lim.items() if v[1] == 0 or now - v[1] < LEARNED_FOR}

    def learn(self, kind: str, limit: float, now: float, used: float | None = None):
        if kind in _COST and limit > 0:
            self.lim[kind] = [limit, now]
            if used is not None:
                self.mark[kind] = [now, max(0.0, used)]

    def used(self, kind: str, limit: float, now: float) -> float:
        cost, (t0, level) = _COST[kind], self.mark.get(kind) or (0.0, 0.0)
        if kind.endswith("d") and self.zone:
            start = _next_midnight(self.zone, now) - DAY
            return (level if t0 >= start else 0) + sum(cost(i, o) for t, i, o in self.log if t > max(t0, start))
        drain = limit / (DAY if kind.endswith("d") else 60.0)
        for t, i, o in [x for x in self.log if x[0] > t0]:           # (several can have the same time)
            level, t0 = max(0.0, level - max(0.0, t - t0) * drain) + cost(i, o), max(t, t0)
        return max(0.0, level - max(0.0, now - t0) * drain)

    def wait(self, tin: int, tout: int, now: float) -> tuple[float, bool]:
        """How long until a request of this size is allowed (0 = now), and whether it is the DAY's allowance that is short."""
        worst = (self.until - now, self.day) if self.until > now else (0.0, False)
        for kind, limit in self.limits(now).items():
            need, day = _COST[kind](tin, tout), kind.endswith("d")
            over = self.used(kind, limit, now) + need - limit
            if over <= 0 or need > limit:
                continue
            w = _next_midnight(self.zone, now) - now if day and self.zone else over * (DAY if day else 60.0) / limit
            worst = max(worst, (w, day))
        return worst

    def today(self, now: float) -> tuple[float, float, float] | None:
        lim = {k: v for k, v in self.limits(now).items() if k.endswith("d")}
        if not lim:
            return None
        share = min(1 - self.used(k, v, now) / v for k, v in lim.items())
        return max(0.0, share), lim.get("rpd", 1e9), (_next_midnight(self.zone, now) - now) / DAY if self.zone else 0.5


class Ledger:
    """Every pool, shared by the main brains and the helpers, saved in data/brain_usage.json."""

    def __init__(self):
        self.lock = threading.RLock()
        self.pools: dict[str, Pool] = {}
        self.alias: dict[str, str] = {}
        self.keys: dict[str, str] = {}
        self.saved_at = 0.0
        try:
            d = json.loads(USAGE_FILE.read_text(encoding="utf-8"))
            self.alias = dict(d.get("alias", {}))
            self.pools = {k: Pool(_day_zone(k), v) for k, v in d.get("pools", {}).items()}
        except Exception:
            pass

    @staticmethod
    def _key(b: Brain) -> str:
        return f"{b.base_url}|" + ("*" if "openrouter.ai" in b.base_url else str(b.model or b.configured_model))

    def pool(self, b: Brain) -> Pool:
        with self.lock:
            k = self._key(b)
            k = self.alias.get(k, k)
            p = self.pools.get(k)
            if p is None:
                p = self.pools[k] = Pool(_day_zone(b.base_url))
            for kind, v in b.limits.items():
                if kind in _COST and (kind not in p.lim or time.time() - p.lim[kind][1] > LEARNED_FOR):
                    p.lim[kind] = [float(v), 0]
            return p

    def same_as(self, b: Brain, counted_as: str):
        """Google says this model is counted as another one: from now on they share one allowance."""
        with self.lock:
            k, into = self._key(b), f"{b.base_url}|{counted_as}"
            if k == into or self.alias.get(k) == into:
                return
            old = self.pools.pop(k, None)
            self.alias[k] = into
            p = self.pool(b)
            if old:
                p.log = sorted(p.log + old.log)
                p.lim = {**old.lim, **p.lim}
            log.info("%s is counted as %s by its provider: one shared allowance", b.model, counted_as)

    def new_key(self, base_url: str, key: str):
        """Another key was entered: what the old one had used no longer matters. (Only a fingerprint, only in memory.)"""
        mark = hashlib.sha256(key.encode()).hexdigest()
        with self.lock:
            if self.keys.get(base_url, mark) != mark:
                self.pools = {k: p for k, p in self.pools.items() if not k.startswith(base_url + "|")}
                PROVIDER_REST.pop(base_url, None)
            self.keys[base_url] = mark

    def save(self, now: float | None = None, soon: bool = False):
        now = now or time.time()
        with self.lock:
            if soon and now - self.saved_at < 10:
                return
            self.saved_at = now
            for p in self.pools.values():
                p.log = [x for x in p.log if now - x[0] < 1.05 * DAY][-3000:]
            data = {"alias": self.alias, "pools": {
                k: {"log": [[round(t, 1), i, o] for t, i, o in p.log], "lim": p.lim, "mark": p.mark, "until": p.until, "day": p.day}
                for k, p in self.pools.items() if p.log or p.until > now or any(v[1] for v in p.lim.values())}}
            try:
                USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
                tmp = USAGE_FILE.with_suffix(f".{os.getpid()}.tmp")
                tmp.write_text(json.dumps(data), encoding="utf-8")
                os.replace(tmp, USAGE_FILE)
            except OSError:
                pass

    # ── what the providers say ──
    def headers(self, b: Brain, h: dict[str, str], now: float):
        """Groq: requests today, tokens this minute. SambaNova: requests this minute, and "-day" ones."""
        p, per_day = self.pool(b), "x-ratelimit-limit-requests-day" in h
        for kind, name in (("rpd", "requests-day" if per_day else "requests"), ("rpm", "requests" if per_day else ""), ("tpm", "tokens")):
            try:
                limit, left = float(h[f"x-ratelimit-limit-{name}"]), float(h[f"x-ratelimit-remaining-{name}"])
            except (KeyError, ValueError):
                continue
            p.learn(kind, limit, now, limit - left)
            reset = _duration(h.get(f"x-ratelimit-reset-{name}"))
            if kind == "rpd" and left <= 0 and reset and abs(reset - DAY) > 0.2 * DAY:      # not the bit-by-bit refill: a real reset time
                p.until, p.day = now + reset, True

    def refused(self, b: Brain, exc: Exception, now: float):
        """A refusal names the limit it hit (and often how much is used): believe it."""
        for kind, limit, used, counted_as in _named_limits(exc):
            if counted_as:
                self.same_as(b, counted_as)
            p = self.pool(b)
            p.learn(kind, limit, now, used)


def _named_limits(exc: Exception) -> list[tuple[str, float, float | None, str | None]]:
    """[(kind, limit, used or None, the model it is counted as)] from Google's QuotaFailure or Groq's
    "tokens per day (TPD): Limit 200000, Used 198500, Requested 6900"."""
    out = []
    try:
        d = exc.response.json()
        d = d[0] if isinstance(d, list) else d
        for x in (d.get("error") or {}).get("details") or []:
            for v in x.get("violations") or []:
                qid, value = str(v.get("quotaId", "")), float(v.get("quotaValue") or 0)
                kind = ("itpm" if "Token" in qid else "rpm") if "PerMinute" in qid else "tpd" if "Token" in qid else "rpd"
                if value > 0 and ("PerMinute" in qid or "PerDay" in qid):
                    out.append((kind, value, value, (v.get("quotaDimensions") or {}).get("model")))
    except Exception:
        pass
    m = re.search(r"on ([a-z ]*?)(requests|tokens) per (minute|day)[^:]*:\s*limit\s*([\d,]+)(?:\D{1,12}used\s*([\d,]+))?",
                  _error_text(exc), re.I)
    if m and not out:
        kind = ("rp" if m[2].lower() == "requests" else "tp") + m[3][0].lower()
        kind = {"input ": "i", "output ": "o"}.get(m[1].lower(), "") + kind
        out.append((kind, float(m[4].replace(",", "")), float(m[5].replace(",", "")) if m[5] else None, None))
    return [x for x in out if x[0] in _COST]


def build_brains(cfg: dict) -> list[Brain]:
    brains = []
    for b in cfg.get("brains", []):
        env = b.get("api_key_env", "")
        key = (os.getenv(env) or "").strip() or ("none" if re.match(r"http://(localhost|127\.0\.0\.1)[:/]", b["base_url"]) else None)     # (a server on this computer asks for no key)
        vision_cfg = b.get("vision", False)
        if b.get("paid"):
            PAID.add(b["base_url"])
        brain = Brain(
            name=b["name"],
            provider=b.get("provider", "generic"),
            base_url=b["base_url"],
            api_key=key,
            configured_model=str(b.get("model", "auto")),
            prefer=list(b.get("prefer") or []),
            avoid=list(b.get("avoid") or []),
            max_prompt_tokens=int(b.get("max_prompt_tokens", 30000)),
            max_output_tokens=int(b.get("max_output_tokens", 4096)),
            vision=vision_cfg is True,
            vision_auto=str(vision_cfg).lower() == "auto",
            extra=dict(b.get("extra") or {}),
            roles=dict(b.get("roles") or {}),
            scarce=bool(b.get("scarce", False)),
            limits=dict(b.get("limits") or {}),
        )
        brain.group = brain.name
        if key:
            LEDGER.new_key(brain.base_url, key)
            brain.client = OpenAI(api_key=key, base_url=brain.base_url,
                                  max_retries=0, timeout=float(b.get("timeout", 120)))
        else:
            brain.disabled = f"no API key: {env} is missing"
        brains.append(brain)
        # Free tiers limit each MODEL separately, so extra models of the same provider multiply the
        # free capacity. They take over (silently) before the next provider does.
        for extra in b.get("fallback_models") or []:
            opts = extra if isinstance(extra, dict) else {"model": extra}
            model = str(opts["model"])
            brains.append(dataclasses.replace(
                brain, name=f"{brain.name}~{model}", configured_model=model, prefer=[], fixed=True,
                vision=opts.get("vision", brain.vision) is True, vision_auto=False,
                extra=dict(opts.get("extra", brain.extra) or {}), roles=dict(opts.get("roles") or {})))
    return brains


def build_helpers(cfg: dict) -> list[Brain]:
    """The helper team (smaller models for minor jobs). Their models are pinned, so they're ready at once."""
    helpers = build_brains({"brains": cfg.get("helpers") or []})
    for h in helpers:
        if h.configured_model != "auto":
            h.model = h.configured_model
    return helpers


def build_reserves(cfg: dict) -> list[Brain]:
    """The helpers again, as a last resort for the main work: when every main brain has used up its free
    allowance, a smaller model that still has some is better than not answering at all."""
    out = []
    for h in build_helpers(cfg):
        h.reserve = True
        h.name = "reserve:" + h.name
        h.group = h.name
        out.append(h)
    return out


# ── Understanding provider errors ──────────────────────────────────────────

class EmptyResponse(Exception):
    """The provider answered 200 but without a usable reply."""


class NoRoom(Exception):
    """Known before sending: the free allowance has no room for this request yet. Nothing was sent."""
    def __init__(self, wait: float, day: bool):
        super().__init__(f"no room for {fmt_seconds(wait)}")
        self.wait, self.day = wait, day


class TooLarge(Exception):
    """Known before sending: the request can't fit this model's per-minute token limit."""


def _error_text(exc: Exception) -> str:
    parts = [str(exc)]
    body = getattr(exc, "body", None)
    if body:
        parts.append(str(body))
    elif getattr(exc, "response", None) is not None:            # httpx's errors keep what the service said in the answer
        try:
            parts.append(exc.response.text[:900])
        except Exception:
            pass
    return " ".join(parts)


def _retry_after(exc: Exception, text: str) -> float | None:
    resp = getattr(exc, "response", None)
    if resp is not None:
        try:
            v = resp.headers.get("retry-after")
            if v:
                return float(v)
        except Exception:
            pass
    m = re.search(r'retryDelay["\']?\s*[:=]\s*["\']?(\d+(?:\.\d+)?)s', text)
    if m:
        return float(m.group(1))
    m = re.search(r"(?:try again|retry) in (?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", text, re.I)
    if m and any(m.groups()):
        h, mi, s = (float(g) if g else 0.0 for g in m.groups())
        return h * 3600 + mi * 60 + s
    m = re.search(r"X-RateLimit-Reset['\"]?\s*[:=]\s*['\"]?(\d{12,14})", text, re.I)   # OpenRouter: epoch ms
    if m:
        return max(60.0, int(m.group(1)) / 1000 - time.time())
    return None


MIN_TPM = 2000     # no provider has a usable model with fewer tokens a minute: a smaller number is a misread message


def _tpm_from_error(detail: str) -> tuple[int, int] | None:
    """(limit, requested) from Groq's "tokens per minute (TPM): Limit 8000, Requested 9512"; None if the message
    is about something else (requests, output tokens...) or the numbers make no sense."""
    m = re.search(r"\(TPM\)\D{0,4}limit\D{0,3}([\d,]+)\D{1,24}requested\D{0,3}([\d,]+)", detail, re.I)
    if not m:
        return None
    limit, asked = (int(g.replace(",", "") or 0) for g in m.groups())
    return (limit, asked) if limit >= MIN_TPM and asked > limit else None


def _duration(v: str | None) -> float | None:
    """Groq-style durations in headers: '18h14m24s', '577ms', '7.66s'."""
    if not v:
        return None
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m(?!s))?(?:(\d+(?:\.\d+)?)s)?(?:(\d+(?:\.\d+)?)ms)?", v.strip())
    if not m or not any(m.groups()):
        try:
            return float(v)
        except ValueError:
            return None
    h, mi, s, ms = (float(g) if g else 0.0 for g in m.groups())
    return h * 3600 + mi * 60 + s + ms / 1000


def classify(exc: Exception) -> tuple[str, float, str]:
    """Return (kind, seconds to rest, detail) for a failed request."""
    if isinstance(exc, EmptyResponse):
        return "empty", 0, str(exc)
    if isinstance(exc, TooLarge):
        return "too_large", 0, str(exc)
    if not isinstance(exc, (NoRoom, openai.APIError)) and getattr(exc, "response", None) is None:
        return ("network", 30, str(exc)[:700]) if isinstance(exc, OSError) else ("garbled", 60, f"{type(exc).__name__}: {str(exc)[:600]}")
    if isinstance(exc, NoRoom):
        return "daily_quota" if exc.day else "minute_used", exc.wait, str(exc)
    text = _error_text(exc)
    low = text.lower()
    detail = text[:700]
    if isinstance(exc, openai.APITimeoutError):
        return "slow", 180, detail  # overloaded provider: let a faster brain answer for a few minutes
    if isinstance(exc, openai.APIConnectionError):
        return "network", 30, detail
    status = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)      # (openai's errors, or httpx's)
    retry = _retry_after(exc, text)
    if status in (401, 403) and "quota" not in low or re.search(r"api[ _]key (?:not valid|expired)|api_key_invalid|invalid[ _]api[ _]key|incorrect api key", low):
        return "auth", 0, detail        # (Google says a wrong key with 400)
    if status == 413 or "request too large" in low:
        return "too_large", 0, detail   # (Groq says "rate_limit_exceeded" here too: retrying can't help)
    if status == 429 and "upstream" in low:
        # OpenRouter: the model's own servers are full. Retrying in seconds just burns the daily allowance.
        return "rate_limit", max(retry or 0, 90), detail
    if status == 429 or "resource_exhausted" in low or "rate limit" in low or "rate_limit" in low:
        if re.search(r"limit:\s*0\b", low) or "not available on the free tier" in low:
            return "not_on_free_tier", 0, detail
        if "free-models-per-day" in low or "openrouter_free_tier_daily" in low:
            return "account_daily", retry or 6 * 3600, detail   # the whole account, every free model
        if any(w in low for w in ("perday", "per day", "per_day", "daily", "(rpd)", "(tpd)")):
            return "daily_quota", retry or 3600, detail
        return "rate_limit", retry or 60, detail
    if status == 404 or any(w in low for w in ("model_not_found", "decommission", "no longer supported",
                                                  "no longer available", "has been deprecated",
                                                  "is deprecated", "does not exist")):
        return "model_gone", 0, detail
    if status == 413 or any(w in low for w in ("too large", "context length", "context_length",
                                                  "maximum context", "too many tokens", "reduce the length")):
        return "too_large", 0, detail
    if status and status >= 500:
        busy = status == 503 or "high demand" in low or "overloaded" in low
        return "server", retry or (90 if busy else 30), detail
    if status in (400, 422):
        return "bad_request", 0, detail
    return "unknown", 30, detail


FRIENDLY = {
    "rate_limit": "rate-limited",
    "minute_used": "this minute's allowance used",
    "daily_quota": "daily free quota used up",
    "account_daily": "the provider's free requests for today are used up (all its models)",
    "not_on_free_tier": "model not free",
    "model_gone": "model removed",
    "auth": "API key rejected",
    "too_large": "request too big for it",
    "bad_request": "couldn't handle this request",
    "server": "provider error",
    "network": "can't reach provider",
    "slow": "too slow right now (provider overloaded)",
    "empty": "empty reply",
    "garbled": "an answer I couldn't read",
    "unknown": "unknown error",
}


DAILY = {FRIENDLY["daily_quota"], FRIENDLY["account_daily"]}      # "used up until tomorrow", not just busy

SWITCH_NOTES = {
    "no internet": "(No internet, so I'm using my offline side.)",
    "all used up": "(My online allowance for today is used up, so I'm using my offline side.)",
    "no keys": "(None of my AI keys works, so I'm using my offline side. Right-click my dot: Connect / change API keys.)",
    "online": "(I'm back online.)"}


class AllBrainsBusy(RuntimeError):
    pass


LEDGER = Ledger()
REST_FILE = DATA / "brain_rests.json"
_REST_LOCK = threading.Lock()
LONG_REST = 600.0      # rests longer than this (used-up daily quotas...) are remembered across restarts


# ── the answer while it is still being written ──
_SENTENCE = re.compile(r"(?<!\d)[.!?…][\"'”’)\]*_`]*(?=\s)|[。！？]|\n")       # (not the "1." of a list; a key never has a space in it)


def presentable(text: str, begun: bool = False) -> str:
    """What may be shown of a half-written answer: whole sentences only, keys masked. "" = nothing yet."""
    from .core.redact import mask
    t = text.lstrip()
    if t[:1] in ("{", "[", "<", "@"):        # a tool call or thoughts written out as text, or a note to itself
        return ""
    ends = [m.end() for m in _SENTENCE.finditer(t)]
    if not ends or not begun and len(ends) < 2 and ends[-1] < 120:      # "Let me look." usually has a tool call behind it
        return ""
    t = t[:ends[-1]]
    i = t.rfind("-----BEGIN")                # a private key goes over many lines: nothing of it before its end is there
    if i >= 0 and not re.search(r"-----END [A-Z ]*-----", t[i:]):
        t = t[:i]
    return mask(t).rstrip()                  # (always from the beginning, so what belongs together is seen together)


class _HungUp(Exception):
    """Nobody waits for this answer any more."""


class Drafts:
    """One question's answer on its way to the panel. show(text) gets all there is so far, show(None) takes it away. Of several
    models asked at once only one is shown: the first with something to show."""

    def __init__(self, show: Callable[[str | None], None]):
        self._show, self.lock = show, threading.RLock()
        self.owner: Any = None
        self.shown, self.shown_at = "", 0.0
        self.at, self.over = 0.0, False        # at: when the last words came in
        self.open: dict[Any, Any] = {}

    def show(self, text: str | None):
        self.shown, self.shown_at = text or "", time.time()
        try:
            self._show(text)
        except Exception:
            log.exception("showing the draft failed")

    def opened(self, who, response):
        with self.lock:
            if not self.over:
                self.open[who] = response
                return
        response.close()
        raise _HungUp

    def wrote(self, who, text: str, calls: bool = False):
        with self.lock:
            if self.over:
                raise _HungUp
            if text or calls:
                self.at = time.time()
            if calls:
                self.drop(who)
            elif self.owner in (None, who) and time.time() - self.shown_at > 0.12:
                ready = presentable(text, self.owner is who)
                if ready and ready != self.shown:
                    self.owner = who
                    self.show(ready)

    def local(self, text: str):
        """The laptop's own model writes its tool calls as lines with an @."""
        self.wrote("local", text, bool(re.search(r"^\s*@", text, re.M)))

    def drop(self, who):
        with self.lock:
            if self.owner is not None and self.owner == who:
                self.owner = None
                self.show(None)

    def flowing(self) -> bool:
        return time.time() - self.at < 3

    def hang_up(self):
        with self.lock:
            lines, self.open = list(self.open.values()), {}
            self.drop(self.owner)
        for r in lines:
            threading.Thread(target=r.close, name="hang-up", daemon=True).start()       # (it may have to wait for the other side)

    def end(self, resp=None):
        """The answer is there, or there won't be one. Shown until it has been checked: the one that counts, whoever was shown before."""
        with self.lock:
            self.over = True
            c = resp.choices[0] if resp is not None else None
            if self.shown and c is not None and not c.message.tool_calls:
                whole = presentable((c.message.content or "") + ("\n" if c.finish_reason != "length" else ""), True)
                if whole != self.shown:
                    self.show(whole or None)
                self.owner = None
        self.hang_up()


def _add_call(calls: list[dict], at: dict, tc):
    """A piece of a tool call. Google gives several calls the same number: a new name with another id is a new call."""
    i = tc.index if tc.index is not None else max(at, default=0)
    name, args = (tc.function.name, tc.function.arguments) if tc.function else (None, None)
    now = at.get(i)
    if now is None or name and (tc.id != now["id"] if tc.id else bool(args) and _is_json(now["function"]["arguments"])):
        now = at[i] = {"id": tc.id, "type": "function", "function": {"name": "", "arguments": ""}}
        calls.append(now)
    now["id"] = now["id"] or tc.id
    now["function"]["name"] = now["function"]["name"] or name or ""
    now["function"]["arguments"] += args or ""
    now.update(tc.model_extra or {})           # (Gemini's thought signatures)


def _is_json(s: str) -> bool:
    try:
        json.loads(s)
        return True
    except ValueError:
        return False


class _Either:
    """Set when you stop Angelic, or when something else says so."""
    def __init__(self, cancel, also):
        self.cancel, self.also = cancel, also

    def is_set(self) -> bool:
        return (self.cancel is not None and self.cancel.is_set()) or self.also()


class BrainRouter:
    def __init__(self, brains: list[Brain], watcher=None, notify: Callable[[str], None] = print):
        self.brains = brains
        self.watcher = watcher
        self.notify = notify
        self.active_name: str | None = None
        self.active_at = 0.0
        self.max_wait = 65.0   # one wait for a resting brain (per-minute limits clear within a minute)
        self.max_total_wait = 150.0
        # Seconds before a slow brain gets company. Asking a second model costs a request from ITS free allowance
        # and one answer is thrown away, so only for a brain that is really stuck (it was 4 s: that doubled
        # Angelic's usage, since a thinking model often takes 5-10 s).
        self.hedge_after = 12.0
        self.max_hedges = 1
        self.free_hedge = 0.7   # a second model WITHOUT a daily limit costs nothing: it is asked this soon
        self.band = 0.5         # models within this score of the best share the work (spreads the free quotas)
        self.slow_rest = 45.0   # a brain that lost a race: just that model, briefly
        self.min_hedge = 6.0    # a model that normally answers in 2 s gets company after 6 s, not 15
        self.keep_for_you = 0.4 # the last 40% of a daily allowance is for the user: background thoughts may not touch it
        self.background = ("initiative",)       # threads that think on their own, without being asked
        self._answers: dict[str, tuple[float, Brain, Any]] = {}      # recent answers to identical small questions
        self.stick_for = 90.0   # the brain that just answered keeps the next steps of the task
        self.local = None       # the offline brain (local_brain.LocalBrain), if installed
        self.mode = "online"    # or why the offline brain is answering: "no internet" / "all used up"
        self._switched = ""
        self.sort, self.pace = "", 1.0  # what sort of request this is, and how much waiting counts for it (core/route.py)
        self.effort = "low"             # "medium" while the job is a hard one (core/effort.py)
        self.local_first = False        # this job is for the laptop's own model (long quiet work, or you asked for it)
        self.pinned = ""                # the brain they chose by name ("local" = the laptop's own), "" = I choose
        self.pretend_spent = False      # testing
        self._load_rests()
        net.on_back.append(self._back_online)

    def _back_online(self):
        """The internet returned: forget everything that was only the line's fault, so the next answer comes at full strength."""
        for b in self.brains:
            if b.cooldown_until > time.time() and b.cooldown_reason not in DAILY:
                b.cooldown_until, b.cooldown_reason, b.strikes = 0.0, "", 0
            b.avg_seconds = 0.0
        if self.mode == "no internet":
            self._set_mode("online")

    # ── online <-> offline ──
    def spent_today(self) -> bool:
        """True only if EVERY online model has used up its free allowance for the day. Busy, slow or limited for a
        minute doesn't count: those are waited for, because even the weakest of them beats the offline brain."""
        if self.pretend_spent:
            return True
        now = time.time()

        def spent(b: Brain) -> bool:
            pr = b.provider_rest(now)
            if pr and pr[1] in DAILY or b.cooldown_until > now and b.cooldown_reason in DAILY:
                return True
            wait, day = LEDGER.pool(b).wait(1, 1, now)
            return day and wait > LONG_REST
        online = [b for b in self.brains if b.disabled is None and b.model and is_free(b.base_url, b.model)]
        return bool(online) and all(spent(b) for b in online)

    def _wait_for_line(self, cancel, minutes: float = 15.0) -> bool:
        """The internet dropped in the middle of a job: wait for it, as long as nobody stops me. True = it is back."""
        log.info("no internet in the middle of a job: waiting")
        end = time.time() + minutes * 60
        while time.time() < end:
            if cancel is not None and cancel.is_set():
                return False
            if not net.offline():
                return True
            if cancel is not None:
                cancel.wait(1.0)
            else:
                time.sleep(1.0)
        return False

    def key_trouble(self) -> str:
        """In words, when it is the keys and not the services: none given, or none accepted. "" = at least one key is fine."""
        mine = [b for b in self.brains if not b.reserve] or self.brains
        if any(b.api_key and not str(b.disabled or "").startswith("API key rejected") for b in mine):
            return ""
        where = "Right-click my dot and choose \"Connect / change API keys\"."
        refused = list(dict.fromkeys(b.provider.capitalize() for b in mine if b.api_key))
        if not refused:
            return f"I have no AI key yet, so I can't think online. {where}"
        return f"My AI key was not accepted by {', '.join(refused)}: it may have been mistyped, deleted or expired. {where}"

    def _set_mode(self, mode: str):
        if mode != self.mode:
            log.info("switching: %s -> %s", self.mode, mode)
            self.mode = self._switched = mode
            if mode == "online" and self.local is not None:
                self.local.release()

    def standing(self) -> str:
        """Which half of me can think right now, and why: the internet, and what this laptop has room for."""
        line = {True: "there", False: "gone", None: "there (nothing has failed)"}[net.state]
        if self.local is None or not self.local.installed:
            return f"Internet: {line}. My offline side isn't installed."
        ok, why = self.local.fits()
        now = "offline" if net.state is False or self.mode != "online" else "online"
        return (f"I'm one mind with an online and an offline side; both share the same memory and conversation. Now thinking {now}. Internet: {line}. "
                f"This laptop: {'has room for' if ok else 'has no room for'} my offline side ({why}).")

    def switch_note(self) -> str:
        """One line for the user, once per switch, so a weaker or slower answer is never a mystery."""
        note, self._switched = SWITCH_NOTES.get(self._switched, ""), ""
        return note

    def _offline_answer(self, why: str, build_messages, tools, need_vision: bool, max_tokens, cancel, role, drafts=None):
        """No online model can answer. The offline brain takes the main work; planning, checking and pictures are
        beyond it, and whoever asked for those carries on without."""
        lead = {"no internet": "I have no internet", "no keys": self.key_trouble().rstrip(".")}.get(why, "My online capacity for today is used up")
        if need_vision:
            raise AllBrainsBusy(f"{lead}, and I can't look at pictures in offline mode.")
        if self.local is None or not self.local.installed or role not in (None, "executor", "coder"):
            raise AllBrainsBusy(f"{lead}, so I can't think that through right now.")
        from .local_brain import LocalUnavailable
        b = self.local.brain
        back = _Either(cancel, (lambda: net.state is True) if why == "no internet" else (lambda: False))
        try:
            resp = self._ask_local(build_messages, tools, max_tokens, back, drafts)
        except LocalUnavailable as e:
            if cancel is not None and cancel.is_set():
                raise AllBrainsBusy("Okay, I stopped.") from e
            if back.is_set():
                log.info("internet is back: an online model takes over this answer")
                return None
            raise AllBrainsBusy(f"{lead}, and {e}.") from e
        self.active_name = b.name
        self._set_mode(why)
        return b, resp

    def _ask_local(self, build_messages, tools, max_tokens, cancel, drafts=None):
        b = self.local.brain
        more = {"on_text": drafts.local} if drafts is not None and hasattr(self.local, "on_text") else {}
        try:
            return self.local.complete(build_messages(b), tools(b) if callable(tools) else tools, min(max_tokens or b.max_output_tokens, b.max_output_tokens), cancel, **more)
        except Exception:
            if drafts is not None:
                drafts.drop("local")
            raise

    def _own_model(self, build_messages, tools, max_tokens, cancel, drafts=None):
        """The laptop's own model although the internet is there. None if it can't, or says itself that this needs the internet: then an online one does it."""
        if self.local is None or not self.local.installed:
            self.local_first = False
            return None
        from .local_brain import LocalUnavailable
        b = self.local.brain
        try:
            resp = self._ask_local(build_messages, tools, max_tokens, cancel, drafts)
        except LocalUnavailable as e:
            if cancel is not None and cancel.is_set():
                raise AllBrainsBusy("Okay, I stopped.") from e
            log.info("my own model can't take this (%s): online", e)
            self.local_first = False
            return None
        m = resp.choices[0].message
        if not m.tool_calls and re.search(r"offline mode|back online|(have|has) to wait", m.content or "", re.I):
            log.info("my own model says this needs the internet: online")
            if drafts is not None:
                drafts.drop("local")
            self.local_first = False
            return None
        self.active_name = b.name
        return b, resp

    def _hedge_delay(self, brain: Brain) -> float:
        """How long to wait before asking a second model too: about 2.5x this model's usual time."""
        from .core import models
        usual = brain.avg_seconds or models.seconds(brain)
        if not usual:
            return self.hedge_after
        return min(self.hedge_after, max(self.min_hedge, 2.5 * usual))

    def _sister(self, brain: Brain, role: str | None, skip: set[str], prefer_not: frozenset, need_vision: bool) -> Brain | None:
        """Another good model that has no daily limit: asking it as well costs nothing but the asking."""
        from .core import models
        now = time.time()
        best = [b for b in self.brains if b is not brain and b.model != brain.model and b.name not in skip and not b.reserve and not b.scarce and not b.local and b.limits == {}
                and b.ready(now) and b.allowance(now) is None and b.provider == "nvidia" and b.model not in prefer_not and (b.vision or not need_vision)
                and (not role or models.score(b, role) >= 6)]
        return max(best, key=lambda b: self._worth(b, role, now) if role else 0) if best else None

    def _quickest(self, role: str | None, need_vision: bool, skip: set[str], prefer_not: frozenset) -> Brain | None:
        """For the first step of a short everyday request: a good model that answers within about a second, while it has plenty left today."""
        from .core import models
        now, got = time.time(), []
        for b in self.brains:
            a = b.allowance(now)
            secs = self._seconds(b, now)
            if (not b.reserve and not b.local and b.name not in skip and b.ready(now) and b.model not in prefer_not and (b.vision or not need_vision)
                    and a is not None and a[0] > 0.25 and a[0] >= a[2] - 0.15 and 0 < secs <= 1.6 and models.score(b, role or "executor") >= 8):
                got.append((round(a[0], 1), models.score(b, role or "executor"), b))
        return max(got, key=lambda g: g[:2])[2] if got else None

    @staticmethod
    def _seconds(b: Brain, now: float) -> float:
        """How long it takes at the moment: as seen lately (a very slow one is remembered longer), else as in the tests."""
        from .core import models
        if b.avg_seconds and now - b.timed_at < (7200 if b.avg_seconds > 8 else 1800):
            return b.avg_seconds
        return models.seconds(b)

    # ── remembering used-up quotas across restarts ──
    def _load_rests(self):
        try:
            saved = json.loads(REST_FILE.read_text(encoding="utf-8"))
        except Exception:
            return
        now = time.time()
        for k, s in saved.items():
            if k.startswith("provider:") and s.get("until", 0) > now:
                PROVIDER_REST[k[9:]] = (s["until"], s.get("reason", "resting"))
        for b in self.brains:
            # the rest belongs to the model, not to its place in the list: after the order in config.yaml changed, the new main
            # model was thought to be used up because the old one was
            mine = {m for m in (b.model, b.configured_model) if m and m != "auto"}
            s = next((x for x in saved.values() if x.get("model") in mine), None) if mine else saved.get(b.name)
            if s and s.get("until", 0) > now:
                b.cooldown_until, b.cooldown_reason = s["until"], s.get("reason", "resting")

    def _save_rests(self):
        now = time.time()
        with _REST_LOCK:
            try:
                saved = json.loads(REST_FILE.read_text(encoding="utf-8"))
            except Exception:
                saved = {}
            saved = {k: v for k, v in saved.items() if v.get("until", 0) > now}
            for b in self.brains:
                if b.cooldown_until - now > LONG_REST:
                    saved[b.name] = {"model": b.model or b.configured_model, "until": b.cooldown_until,
                                     "reason": b.cooldown_reason}
                elif b.name in saved and b.cooldown_until <= now:
                    saved.pop(b.name)
            for url, (until, reason) in PROVIDER_REST.items():
                if until > now:
                    saved["provider:" + url] = {"until": until, "reason": reason}
            try:
                REST_FILE.parent.mkdir(parents=True, exist_ok=True)
                REST_FILE.write_text(json.dumps(saved, indent=1), encoding="utf-8")
            except OSError:
                pass

    def usable(self) -> list[Brain]:
        return [b for b in self.brains if b.disabled is None and b.model]

    def _next(self, need_vision: bool, skip: set[str], avoid_groups: set[str] = frozenset(),
              stick: bool = False, role: str | None = None, prefer_not: frozenset = frozenset(),
              spent_last: bool = False, background: bool = False, only: frozenset = frozenset()) -> Brain | None:
        """The best ready brain: by capability for the role (core.models), else in config order.
        `prefer_not` (model ids) are only used when nothing else is free, e.g. so the verifier isn't the
        model that did the work."""
        from .core import models
        now = time.time()
        if self.pinned and not background and not only:         # their choice comes first, as long as it can do it
            b = next((x for x in self.brains if x.name == self.pinned), None)
            if b and b.name not in skip and b.ready(now) and (b.vision or not need_vision) and b.model not in prefer_not:
                return b
        if stick and self.active_name and now - self.active_at < self.stick_for and not avoid_groups:
            # keep a task on the brain that just answered (fast, and it knows the conversation's details)
            b = next((x for x in self.brains if x.name == self.active_name), None)
            if (b and b.name not in skip and b.ready(now) and (b.vision or not need_vision)
                    and b.model not in prefer_not):
                mine = self._worth(b, role, now) if role else 10
                better = role and any(x.ready(now) and x.name not in skip and (x.vision or not need_vision)
                                      and self._worth(x, role, now) >= mine + 1 for x in self.brains if not x.reserve)
                if not better:          # a stand-in hands the task back as soon as a clearly stronger model is free
                    return b
        fallback = None
        ranked = models.rank(self.brains, role)
        if only:                   # words from the screen: these services and no others
            ranked = [b for b in ranked if b.provider in only]
        if background:             # no known daily limit first; never the part kept for the user, never a tiny allowance
            room = {b.name: b.allowance(now) for b in ranked}
            ranked = sorted((b for b in ranked if not b.scarce and (room[b.name] is None or round(room[b.name][0], 2) > self.keep_for_you)),
                            key=lambda b: room[b.name] is not None)
        elif role and self.band > 0:
            ranked = self._share(ranked, role, now)
        if spent_last:
            ranked = sorted(ranked, key=lambda b: b.cooldown_reason in DAILY)     # (sorting keeps the order otherwise)
        # reserve (helper) models come after every main brain, whatever their role score
        # (but for looking they are as good as the big ones and answer in a second or two, where those are often overloaded)
        for b in ranked if role == "vision" or need_vision else [x for x in ranked if not x.reserve] + [x for x in ranked if x.reserve]:
            if b.name in skip or not b.ready(now):
                continue
            if need_vision and not b.vision:
                continue
            if role and models.score(b, role) <= 0:
                continue
            if b.group in avoid_groups or b.model in prefer_not:
                fallback = fallback or b   # same provider / same model: only if no other is free
                continue
            if b.reserve and fallback is not None and not need_vision:
                return fallback            # a main brain (even a less ideal one) beats a helper
            return b
        return fallback

    def _worth(self, b: Brain, role: str, now: float) -> float:
        """How good a choice this model is right now: its skill for the role, less when its daily allowance is going faster
        than the day. Everyday steps save the strongest models sooner than the hard parts (planning, code, checking, seeing)."""
        from .core import models
        skill, a = models.score(b, role), b.allowance(now)
        secs = self._seconds(b, now)
        if skill > 0 and secs:                           # seconds count too: every step of a job waits for it
            pace = self.pace if role == "executor" else 1.0
            skill = max(0.1, skill - (min(5.0, pace * 0.4 * max(0.0, secs - 2)) if role in ("executor", "fast", "vision") else min(3.0, 0.15 * max(0.0, secs - 5))))
        if skill > 0 and self.sort and role in ("executor", "coder"):       # what it did with such requests before
            from .core import route
            skill = max(0.1, skill + route.book().bonus(self.sort, b.model or ""))
        if skill <= 0 or a is None:
            return skill
        left, limit, ahead = a
        worth = skill - (1.0 if role in ("planner", "coder", "verifier", "vision") else 3.0) * max(0.0, ahead - left)
        if role in ("executor", "coder") and left * limit < 5:
            worth -= 1.0            # it would run dry in the middle of the job
        return max(0.1, worth)

    def _share(self, ranked: list, role: str, now: float) -> list:
        """Spread the work: best worth first, and among READY models about as good as the best one (within `band`), the one
        with the most of its free allowance left, so one model isn't used up while equally good ones sit idle. Models
        whose allowance isn't known count as half full."""
        from .core import models
        worth = {id(b): self._worth(b, role, now) for b in ranked}
        ranked = sorted(ranked, key=lambda b: -worth[id(b)])           # (sorting keeps the order otherwise)
        ready = [b for b in ranked if b.ready(now) and (not b.reserve or role == "vision") and models.score(b, role) > 0]
        if len(ready) < 2:
            return ranked
        # the main model in config.yaml won the test of all of them, reliability included: with no daily limit to save, it is taken
        # when it is about as good (a model with a slightly better mark kept Angelic waiting 20 s a step on 2026-12-24)
        # (it or its sister, also without a limit: whichever is quicker at the moment)
        home = next((b for b in self.brains if not b.reserve), None)
        homes = [b for b in ready if home is not None and b.group == home.group and b.allowance(now) is None and worth[id(b)] >= worth[id(ready[0])] - 1.0]
        if home is not None and home.allowance(now) is None and homes:
            home = homes[0]
            return [home] + [b for b in ranked if b is not home]
        band = [b for b in ready if worth[id(b)] >= worth[id(ready[0])] - self.band]

        def left(b):
            a = b.allowance(now)
            return a[0] if a else 0.5
        # ties: the one used least since start, then the better model
        best = max(band, key=lambda b: (round(left(b), 1), -b.used, worth[id(b)]))
        return [best] + [b for b in ranked if b is not best]

    def _read_limits(self, brain: Brain, headers) -> None:
        """Providers say how much is left (Groq: requests today and tokens this minute; OpenRouter similar).
        Rest BEFORE hitting the wall, instead of finding out with a failed request."""
        try:
            h = {k.lower(): v for k, v in headers.items()}
        except Exception:
            return
        now, day = time.time(), "-day" if "x-ratelimit-limit-requests-day" in h else ""
        LEDGER.headers(brain, h, now)
        lim = h.get(f"x-ratelimit-limit-requests{day}") or h.get("x-ratelimit-limit")
        left = h.get(f"x-ratelimit-remaining-requests{day}") or h.get("x-ratelimit-remaining")
        try:
            if lim is not None and left is not None:
                brain.daily_limit, brain.daily_left = int(float(lim)), int(float(left))
                pool = LEDGER.pool(brain)
                if brain.daily_left <= 0:
                    wait = pool.until - now if pool.until > now else DAY / max(1, brain.daily_limit)     # one more every 14 minutes (Groq)
                    self._rest(brain, wait, FRIENDLY["daily_quota"])
            if h.get("x-ratelimit-limit-tokens"):
                brain.tpm_limit = int(float(h["x-ratelimit-limit-tokens"]))
        except (TypeError, ValueError):
            pass

    def _stream(self, brain: Brain, raw_api, kwargs: dict, drafts: Drafts, slip: list):
        """The same request, answered piece by piece: (headers, the whole answer). A provider that can't is asked the normal way."""
        raw = None
        while raw is None and brain.streams:
            count = {"stream_options": {"include_usage": True}} if brain.streams == 2 else {}
            try:
                raw = raw_api.create(**kwargs, **count, stream=True)
            except openai.APIStatusError as exc:
                said = _error_text(exc).lower()
                if exc.status_code not in (400, 405, 415, 422, 501) or "stream" not in said:
                    raise
                brain.streams = 1 if count and "stream_options" in said else 0
                log.info("%s doesn't stream%s", brain.name, " with a token count" if brain.streams else "")
        if raw is None:
            raw = raw_api.create(**kwargs)
            return raw.headers, raw.parse()
        me, text, calls, at, more, finish, usage, head = object(), "", [], {}, {}, None, None, None
        try:
            drafts.opened(me, raw.http_response)
            if "json" in raw.headers.get("content-type", ""):          # it took no notice and sent the answer in one piece
                return raw.headers, ChatCompletion.construct(**json.loads(raw.http_response.read()))
            for chunk in raw.parse():
                head, usage = head or chunk, getattr(chunk, "usage", None) or usage
                if not chunk.choices and usage:                        # the count comes last
                    finish = finish or "stop"
                for c in [c for c in chunk.choices or [] if not c.index]:
                    finish = c.finish_reason or finish
                    if c.delta is None:
                        continue
                    if not isinstance(c.delta.content, (str, type(None))):
                        raise EmptyResponse("provider returned an answer that isn't text")
                    text += c.delta.content or ""
                    for tc in c.delta.tool_calls or []:
                        _add_call(calls, at, tc)
                    for k, v in (c.delta.model_extra or {}).items():   # (its thoughts, Gemini's signatures)
                        more[k] = more[k] + v if isinstance(v, str) and isinstance(more.get(k), str) else v
                drafts.wrote(me, text, bool(calls))
            if finish in (None, "error"):
                raise EmptyResponse("the answer broke off in the middle")
        except Exception as exc:
            exc.counted = True               # it was being answered, so the provider has counted it
            drafts.drop(me)
            raise
        finally:
            drafts.open.pop(me, None)
            wrote = [text, *(c["function"]["arguments"] for c in calls), *(v for v in more.values() if isinstance(v, str))]
            slip[2] = est_tokens("".join(wrote))                       # unless it says so itself
        return raw.headers, ChatCompletion.construct(
            id=head.id, object="chat.completion", created=head.created, model=head.model, usage=usage.model_dump() if usage else None,
            choices=[{"index": 0, "finish_reason": finish, "message": {**more, "role": "assistant", "content": text or None, "tool_calls": calls or None}}])

    def _call(self, brain: Brain, messages, tools, max_tokens, effort: str = "low", drafts: Drafts | None = None):
        from .core import effort as thinking
        out_tokens = max_tokens or brain.max_output_tokens
        kwargs: dict[str, Any] = dict(model=brain.model, messages=messages, max_tokens=out_tokens)
        if tools:
            kwargs["tools"] = tools
        extra = {**brain.extra, **thinking.fields(brain.provider, brain.model or "", effort)}
        if extra:
            kwargs["extra_body"] = extra
        est_in = est_tokens(messages) + (est_tokens(tools) if tools else 0)
        brain._last_est = est_in
        t0 = time.time()
        need, pool = int(est_in * brain.token_ratio), LEDGER.pool(brain)
        with LEDGER.lock:
            caps = pool.limits(t0)
            if caps.get("itpm", need) < need:
                raise TooLarge(f"needs about {need} tokens; {brain.name} reads {int(caps['itpm'])} a minute")
            # Groq sets aside the longest reply it is allowed, not the real one: ask for less rather than not at all
            room = min(caps.get("otpm", out_tokens), max(200, (brain.tpm_limit or caps.get("tpm", 1e9)) - need))
            out_tokens = kwargs["max_tokens"] = int(min(out_tokens, room))
            fits = not brain.tpm_limit or need + out_tokens <= brain.tpm_limit
            wait, day = pool.wait(need, out_tokens, t0) if fits else (0.0, False)
            if wait > 0:
                raise NoRoom(wait, day)
            slip = [t0, need, out_tokens]          # counted while it is on its way, so parallel helpers don't overbook
            if fits:
                pool.log.append(slip)
        if brain.tpm_limit and est_in * brain.token_ratio + out_tokens > brain.tpm_limit:
            # it can't fit in the provider's per-minute limit: don't spend a request finding that out
            raise TooLarge(f"needs about {int(est_in * brain.token_ratio + out_tokens)} tokens; "
                           f"{brain.name} allows {brain.tpm_limit} a minute")
        raw_api, headers = getattr(brain.client.chat.completions, "with_raw_response", None), None
        for part in ("messages", "tools"):
            if kwargs.get(part):
                kwargs[part] = naming.deep(kwargs[part])                  # the name the owner chose
        if brain.provider == "openai":                                    # (its newer models know only this word for it)
            kwargs["max_completion_tokens"] = kwargs.pop("max_tokens")
            kwargs.pop("temperature", None)
        try:
            if raw_api is not None and drafts is not None and brain.streams:
                headers, resp = self._stream(brain, raw_api, kwargs, drafts, slip)
            elif raw_api is not None:
                raw = raw_api.create(**kwargs)
                headers, resp = raw.headers, raw.parse()
            else:
                resp = brain.client.chat.completions.create(**kwargs)
        except openai.APITimeoutError:
            raise                                  # it may have been counted there: so it is here
        except Exception as exc:
            if getattr(exc, "counted", False):
                raise
            with LEDGER.lock:
                pool.log = [x for x in pool.log if x is not slip]
                if getattr(exc, "status_code", None) in (413, 429):
                    LEDGER.refused(brain, exc, time.time())
            raise
        took = time.time() - t0
        brain.avg_seconds = 0.7 * brain.avg_seconds + 0.3 * took if brain.avg_seconds else took
        brain.timed_at = time.time()
        usage = getattr(resp, "usage", None)
        real = getattr(usage, "prompt_tokens", None) if usage is not None else None
        if isinstance(real, int) and real > 0:
            cached = getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", None) or 0
            with LEDGER.lock:
                slip[1] = real - (cached if brain.provider == "groq" else 0)      # (Groq doesn't count what it had cached)
                slip[2] = getattr(usage, "completion_tokens", None) or 0
        if headers is not None:
            self._read_limits(brain, headers)
        LEDGER.save(soon=True)
        if isinstance(real, int) and real > 0 and est_in > 200:
            # learn how far off the estimate is for this model (tokenizers differ), smoothed
            brain.token_ratio = min(3.0, max(0.6, 0.7 * brain.token_ratio + 0.3 * real / est_in))
        choices = getattr(resp, "choices", None)
        if not choices or getattr(choices[0], "finish_reason", None) == "error":
            raise EmptyResponse("provider returned no usable answer")
        msg = choices[0].message
        if msg is None or any(getattr(tc, "function", None) is None or not tc.function.name for tc in msg.tool_calls or []):
            raise EmptyResponse("provider returned half an answer")
        if not isinstance(msg.content, (str, type(None))):
            raise EmptyResponse("provider returned an answer that isn't text")
        if not ((msg.content or "").strip() or msg.tool_calls):
            # e.g. a thinking model that spent its whole token budget thinking
            raise EmptyResponse(f"provider returned an empty message ({choices[0].finish_reason})")
        return resp

    def complete(self, *args, draft: Callable[[str | None], None] | None = None, **kw):
        """Send a chat request to the best available brain (see `_complete`). Returns (brain, response).

        `draft`: called with the answer so far while it is being written (whole sentences, keys masked), and with None when that
        was nothing: it became a tool call, or that model failed. The answer still has to be checked, so it is only a draft."""
        if draft is None:
            return self._complete(*args, **kw)
        drafts, resp = Drafts(draft), None
        try:
            brain, resp = self._complete(*args, drafts=drafts, **kw)
            return brain, resp
        finally:
            drafts.end(resp)                  # (also hangs up on a slower model that is still writing)

    def _complete(self, build_messages: Callable[[Brain], list], tools: list | Callable | None = None,
                 need_vision: bool = False, max_tokens: int | None = None, cancel: threading.Event | None = None,
                 stick: bool = False, role: str | None = None, prefer_not: frozenset = frozenset(),
                 background: bool | None = None, only: frozenset = frozenset(), effort: str | None = None, quick: bool = False, drafts: Drafts | None = None):
        """`tools` is a list, or a function of the brain (small models get a shorter list that fits them).

        Speed: the best brain gets the first `hedge_after` seconds. If it hasn't answered by then, the next
        brain from another provider is asked too, and whichever answers first wins. The slower one then
        rests a couple of minutes, so the rest of the task stays on the fast one. A model without a daily limit is asked
        as well after 1.5 s already. `quick`: the first step of a short request, for the model that answers in a second.

        `background`: a thought nobody asked for (known by its thread when not said). It gets one quick try with what the user
        doesn't need: no second model, no waiting, never the last part of a daily allowance."""
        if background is None:
            background = threading.current_thread().name.startswith(self.background)
        how = "low" if background or role == "fast" else effort or self.effort          # how hard to think (core/effort.py)
        same = None
        if tools is None and role in ("fast", "planner", "verifier") and not need_vision and not prefer_not and self.brains:
            same = hashlib.sha256(json.dumps([role, max_tokens, build_messages(self.brains[0])], default=str).encode()).hexdigest()
            t, b, resp = self._answers.get(same, (0.0, None, None))
            if time.time() - t < 600:       # the very same question again: the answer is already here
                log.info("same question as %ds ago: no new request", time.time() - t)
                return b, resp
        skip: set[str] = set()
        repicks: dict[str, int] = {}
        problems: list[str] = []
        waited = 0.0
        pending: dict[cf.Future, Brain] = {}
        began: dict[str, float] = {}
        hedge_at = float("inf")
        hedges, fails, rushed = 0, 0, False
        raced, asked_at = False, time.time()
        first = self._quickest(role, need_vision, skip, prefer_not) if quick and not (background or only or self.pinned or self.pretend_spent) else None
        spent_seen = False                     # a model that ran out earlier today still says so: its sisters go last
        failed_groups: dict[str, int] = {}     # provider slot -> overloads seen during this request

        def ask(b: Brain) -> cf.Future:
            began[b.name] = time.time()
            return _POOL.submit(self._call, b, build_messages(b), tools(b) if callable(tools) else tools, max_tokens,
                                *((how,) if how != "low" else ()), **({"drafts": drafts} if drafts is not None else {}))

        def congested() -> set[str]:
            """Providers that were overloaded twice just now: their sister models usually are too, so go to
            another provider instead of trying each of them in turn."""
            return {g for g, n in failed_groups.items() if n >= 2}

        def nap(seconds: float):   # a wait you can cut short by stopping or correcting Angelic
            end = time.time() + seconds
            while time.time() < end:
                if cancel is not None and cancel.wait(min(0.25, max(0.0, end - time.time()))):
                    return
                if cancel is None:
                    time.sleep(max(0.0, end - time.time()))
        if (self.local_first or self.pinned == "local") and not (need_vision or background or only) and role in (None, "executor", "coder"):
            got = self._own_model(build_messages, tools, max_tokens, cancel, drafts)
            if got is not None:
                return got
        for _ in range(len(self.brains) * 4 + 8):
            if cancel is not None and cancel.is_set():
                raise AllBrainsBusy("Okay, I stopped.")
            if not pending:
                if stick and self.mode == "online" and not (background or only) and net.offline():
                    if not self._wait_for_line(cancel):        # in the middle of a job: the small offline model couldn't take it over, so it waits
                        raise AllBrainsBusy("Okay, I stopped." if cancel is not None and cancel.is_set() else
                                            "The internet has been gone for a while, so I paused here. What's done is saved: say \"continue\" when it's back.")
                    continue
                if net.offline():
                    got = self._offline_answer("no internet", build_messages, tools, need_vision, max_tokens, cancel, role, drafts)
                    if got is None:             # the internet came back while the offline brain was thinking
                        continue
                    return got
                brain, first = first or (None if self.pretend_spent else self._next(
                    need_vision, skip, avoid_groups=congested(), stick=stick, role=role, prefer_not=prefer_not,
                    spent_last=spent_seen, background=background, only=only)), None
                if brain is None and (background or only):
                    raise AllBrainsBusy("Nothing to spare for a thought of my own right now.")
                if brain is None and not (background or only) and self.key_trouble():
                    if self.local is None or not self.local.installed or need_vision or role not in (None, "executor", "coder"):
                        raise AllBrainsBusy(self.key_trouble())
                    return self._offline_answer("no keys", build_messages, tools, need_vision, max_tokens, cancel, role, drafts)
                if brain is None and self.local is not None and self.spent_today():
                    return self._offline_answer("all used up", build_messages, tools, need_vision, max_tokens, cancel, role, drafts)
                if brain is None:
                    # Every brain is resting. Free tiers often recover in seconds: wait if it's short.
                    soon = [b.rest_left() for b in self.brains
                            if b.name not in skip and b.disabled is None and b.model and (b.vision or not need_vision)]
                    pause = min(soon) + 0.5 if soon else None
                    if pause is not None and pause <= self.max_wait and waited + pause <= self.max_total_wait:
                        log.info("all brains busy; waiting %.0fs", pause)
                        nap(max(0.0, pause))
                        waited += pause
                        continue
                    break
                pending[ask(brain)] = brain
                delay = min(5.0, self._hedge_delay(brain)) if rushed else self._hedge_delay(brain)
                hedge_at = time.time() + (delay if hedges < self.max_hedges and not background else float("inf"))
                late = hedge_at
                sister = None if raced or background or only else self._sister(brain, role, skip, prefer_not, need_vision)
                if sister is not None:
                    hedge_at = min(hedge_at, time.time() + self.free_hedge)
            while True:   # wait for an answer, the time to ask a second brain, or you stopping me
                timeout = None if hedge_at == float("inf") else max(0.0, hedge_at - time.time())
                if cancel is not None:
                    timeout = 0.5 if timeout is None else min(timeout, 0.5)
                done, _ = cf.wait(list(pending), timeout=timeout, return_when=cf.FIRST_COMPLETED)
                if not done and time.time() >= hedge_at and drafts is not None and drafts.flowing():
                    hedge_at = time.time() + 1.0           # it is writing already: no need for a second one
                elif done or time.time() >= hedge_at:
                    break
                if cancel is not None and cancel.is_set():
                    raise AllBrainsBusy("Okay, I stopped.")
            if not done:
                if not net.online():        # not slow: the internet is gone (or the data bundle is finished)
                    pending.clear()
                    if drafts is not None:
                        drafts.hang_up()
                    continue
                if not raced and sister is not None and time.time() < late:
                    raced, hedge_at = True, late
                    if sister.ready() and sister.name not in {b.name for b in pending.values()}:
                        log.info("%s hasn't answered yet; %s may be quicker", ", ".join(b.name for b in pending.values()), sister.name)
                        pending[ask(sister)] = sister
                    continue
                # the current brain is slow: ask another provider at the same time
                busy = {b.name for b in pending.values()} | {b.group for b in pending.values()}
                scarce = {b.name for b in self.brains if b.scarce}   # too few requests to spend on a race
                small = {b.name for b in self.brains for a in [b.allowance()] if a and (a[1] <= 50 or a[0] < self.keep_for_you)}
                other = None        # the extra answer is thrown away: one from a big allowance, a small one only if there's no other
                for more in (small, set()):
                    other = other or self._next(need_vision, skip | busy | scarce | more, avoid_groups=busy, role=role,
                                                prefer_not=prefer_not, spent_last=spent_seen)
                hedges += 1
                hedge_at = time.time() + self.hedge_after if hedges < self.max_hedges else float("inf")
                if other is not None:
                    log.info("%s is slow; asking %s too", ", ".join(b.name for b in pending.values()), other.name)
                    pending[ask(other)] = other
                continue
            for fut in done:
                brain = pending.pop(fut)
                try:
                    resp = fut.result()
                except Exception as exc:            # a reply nobody can read (broken JSON, a web page, half an answer) is that model's failure too: the next one is asked
                    kind, wait, detail = classify(exc)
                    if kind == "garbled":
                        log.warning("%s sent something I can't read: %s", brain.name, detail[:300])
                    problems.append(f"{brain.name}: {FRIENDLY.get(kind, kind)}")
                    log.info("%s failed: %s (%s)", brain.name, kind, detail[:160])
                    if getattr(exc, "status_code", None):
                        net.seen()
                    spent_seen = spent_seen or kind == "daily_quota"
                    exact = isinstance(exc, NoRoom) or kind in ("rate_limit", "daily_quota") and "upstream" not in detail.lower() \
                        and _retry_after(exc, _error_text(exc)) is not None
                    if kind in ("server", "slow"):
                        failed_groups[brain.group] = failed_groups.get(brain.group, 0) + 1
                    if (kind == "rate_limit" and wait <= 8 and not repicks.get("short:" + brain.name)
                            and not pending and self._next(need_vision, skip | {brain.name}) is None):
                        # a per-minute limit that clears in seconds, and nobody else free: wait for it
                        repicks["short:" + brain.name] = 1
                        nap(wait + 0.3)
                        continue
                    self._handle_failure(brain, kind, wait, detail, skip, repicks, exact)
                    if kind == "network":
                        net.online(max_age=2)       # the whole internet, or just this provider?
                    if pending and hedges < 5:      # another model is still thinking: ask the next one right away
                        hedges = max(0, hedges - 1)
                        fails += 1
                        hedge_at = time.time() if fails < 6 else float("inf")
                    elif kind in ("server", "slow"):
                        rushed = True               # the services are struggling: don't wait long for the next one
                    continue
                for loser in pending.values():  # still thinking after a faster brain answered: only that
                    if time.time() - began.get(loser.name, 0) < 5:
                        continue                                   # asked a moment ago: nothing was learned about it
                    took = time.time() - began.get(loser.name, time.time())        # ...it isn't the first choice next time
                    loser.avg_seconds, loser.timed_at = max(loser.avg_seconds, took), time.time()
                    if raced and took < 8 and loser.group == brain.group:
                        continue                                   # two sisters, one a little quicker: no reason to rest
                    loser.strikes += 1                             # (longer each time it happens again: 45 s, 90 s ... 15 minutes)
                    rest = min(self.slow_rest * 2 ** (loser.strikes - 1), 900.0)
                    self._rest(loser, rest, "slow right now")      # model rests, briefly
                    log.info("%s answered first; %s rests %ds", brain.name, loser.name, rest)
                log.info("answer from %s after %.1f s%s", brain.name, time.time() - asked_at, f" ({role})" if role else "")
                # planner / verifier / vision calls don't take the task over: the working model keeps it
                self._after_success(brain, resp, problems, track=role in (None, "executor", "coder"))
                if same and resp.choices[0].finish_reason != "length":
                    self._answers = {**dict(list(self._answers.items())[-31:]), same: (time.time(), brain, resp)}
                return brain, resp
        for loser in pending.values():
            self._rest(loser, self.slow_rest, "slow right now")
        raise AllBrainsBusy(self._busy_message(problems, need_vision))

    def vision(self, prompt: str, image: bytes, mime: str = "image/jpeg") -> tuple[str, Brain]:
        """Ask a vision-capable brain about an image."""
        b64 = base64.b64encode(image).decode()
        msgs = [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
        ]}]
        brain, resp = self.complete(lambda _b: msgs, need_vision=True, max_tokens=4096, role="vision")
        return (resp.choices[0].message.content or "").strip(), brain

    def video(self, prompt: str, mp4: bytes, still: bytes | None = None, fps: float = 2.0, role: str = "vision") -> tuple[str, Brain]:
        """Show a model real VIDEO (Gemini's own endpoint: the OpenAI-style one takes only pictures), and optionally one sharp
        picture with it. Raises AllBrainsBusy when no model that takes video is free: fall back to `vision`."""
        import httpx2

        from .core import models
        parts = [{"inlineData": {"mimeType": "video/mp4", "data": base64.b64encode(mp4).decode()},
                  "videoMetadata": {"fps": round(fps, 2)}}]
        if still:
            parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(still).decode()}})
        body = {"contents": [{"parts": parts + [{"text": prompt}]}], "generationConfig": {"maxOutputTokens": 3000}}
        problems: list[str] = []
        for b in models.rank(self.brains, role):
            if b.provider != "gemini" or not b.vision or not b.ready() or self.pretend_spent or net.offline():
                continue
            pool = LEDGER.pool(b)
            if pool.wait(0, 0, time.time())[0] > 0:
                continue
            try:
                try:
                    r = httpx2.post(f"https://generativelanguage.googleapis.com/v1beta/models/{b.model}:generateContent", json=body,
                                    headers={"x-goog-api-key": b.api_key or ""}, timeout=40)
                except httpx2.TimeoutException as e:
                    raise openai.APITimeoutError(request=e.request) from e
                except httpx2.TransportError as e:
                    raise openai.APIConnectionError(request=e.request) from e
                if r.status_code != 200:
                    raise openai.APIStatusError(r.text[:900], response=r, body=None)
                got = (r.json().get("candidates") or [{}])[0].get("content", {}).get("parts") or []
                text = "".join(p.get("text", "") for p in got if not p.get("thought")).strip()
                if not text:
                    raise EmptyResponse("the model said nothing about the video")
                b.used += 1
                used = r.json().get("usageMetadata") or {}
                pool.log.append([time.time(), used.get("promptTokenCount", 0), used.get("candidatesTokenCount", 0)])
                LEDGER.save(soon=True)
                return text, b
            except Exception as exc:
                kind, wait, detail = classify(exc)
                if getattr(exc, "status_code", None) == 429:
                    LEDGER.refused(b, exc, time.time())
                problems.append(f"{b.name}: {FRIENDLY.get(kind, kind)}")
                log.info("%s (video) failed: %s (%s)", b.name, kind, detail[:140])
                if kind in ("rate_limit", "daily_quota", "server", "slow"):
                    self._handle_failure(b, kind, wait, detail, set(), {}, _retry_after(exc, _error_text(exc)) is not None)
                if kind == "network":
                    break
        raise AllBrainsBusy("No model that can watch video is free right now. " + "; ".join(problems))

    # ── internals ──
    def _rest(self, brain: Brain, seconds: float, reason: str):
        until = time.time() + max(0.5, seconds)
        if until >= brain.cooldown_until:   # a short rest never relabels a longer one
            brain.cooldown_until = until
            brain.cooldown_reason = reason
        if seconds > LONG_REST:
            self._save_rests()

    def _handle_failure(self, brain, kind, wait, detail, skip, repicks, exact: bool = False):
        reason = FRIENDLY.get(kind, kind)
        if kind in ("server", "slow"):                 # overloaded: for the next two hours not the first choice (it kept him waiting again and again)
            brain.avg_seconds, brain.timed_at = max(brain.avg_seconds, 12.0), time.time()
        if kind == "auth":
            brain.disabled = "API key rejected: check it"
            self.notify(f"{brain.name}: the provider rejected the API key.")
        elif kind in ("model_gone", "not_on_free_tier"):
            n = repicks.get(brain.name, 0)
            if self.watcher and n < 2:
                repicks[brain.name] = n + 1
                old = brain.model
                self.watcher.mark_bad(brain, old, reason)
                try:
                    self.watcher.resolve(brain, force=True)
                except Exception as e:  # listing failed
                    self.notify(f"{brain.name}: couldn't pick a new model ({e}).")
                if brain.model and brain.model != old:
                    self.watcher.add_notice(
                        f"Brain '{brain.name}': {old} stopped working ({reason}); now using {brain.model}.", "warn")
                    return  # retry the same brain with its new model
            skip.add(brain.name)
        elif kind == "too_large":
            skip.add(brain.name)  # just for this request
            # Groq says the real numbers ("Limit 8000, Requested 9512"): learn them, so the next prompt is cut
            # to fit instead of being refused again
            m = _tpm_from_error(detail)
            if m:
                brain.tpm_limit, asked = m
                est = getattr(brain, "_last_est", 0)
                if est > 200:
                    brain.token_ratio = min(3.0, max(brain.token_ratio, asked / est * 1.05))
        elif kind == "garbled":
            skip.add(brain.name)
            brain.strikes += 1
            self._rest(brain, min(wait * 2 ** (brain.strikes - 1), 1800.0), reason)
        elif kind in ("bad_request", "empty"):
            skip.add(brain.name)  # just for this request
        elif kind == "account_daily":
            # every free model of this provider shares the allowance: they all rest until it resets
            PROVIDER_REST[brain.base_url] = (time.time() + wait, reason)
            self._rest(brain, wait, reason)
            log.info("%s: %s; every %s model rests %s", brain.provider, reason, brain.provider, fmt_seconds(wait))
            self._save_rests()
        elif kind == "daily_quota":
            # until the provider says it renews, to the second: looking again after 10, 20, 40 minutes got 196 refusals on
            # 2026-12-23 and not one answer. Every brain and helper on the same allowance rests with it.
            pool, now = LEDGER.pool(brain), time.time()
            if not exact and pool.zone:
                wait = _next_midnight(pool.zone, now) - now
            if pool.zone:
                pool.until, pool.day = now + wait, True
            self._rest(brain, wait + 1, reason)
            LEDGER.save()
        elif exact:
            self._rest(brain, wait + 0.5, reason)      # the time is known: no growing penalty, no early try
        elif kind == "network":
            # the laptop's internet dropped - not this model's fault: a short pause, no growing penalty (it used to
            # rest every model for minutes, so Angelic kept refusing after the Wi-Fi was back)
            self._rest(brain, 6, reason)
        else:
            # Overloaded / slow / limited: a model that keeps failing rests twice as long each time
            # (90 s, 3 min, 6 min ... up to 30 min), so Angelic stops wasting time on it. One answer resets it.
            brain.strikes += 1
            self._rest(brain, min(wait * 2 ** (brain.strikes - 1), 1800.0), reason)

    def _after_success(self, brain: Brain, resp, problems: list[str], track: bool = True):
        brain.strikes, brain.cooldown_reason = 0, ""
        brain.used += 1
        net.seen()
        self._set_mode("online")
        if track:
            self.active_at = time.time()
            if self.active_name != brain.name:
                # Switching is invisible to the user (Angelic is one mind); it's only logged.
                log.info("now thinking with %s (%s)%s", brain.name, brain.model,
                         f" because {'; '.join(problems)}" if problems else "")
                self.active_name = brain.name
        served = getattr(resp, "model", None)
        if served and self.watcher and not _same_model(brain.model, served):
            self.watcher.note_redirect(brain, served)

    def _busy_message(self, problems: list[str], need_vision: bool) -> str:
        log.warning("all brains unavailable: %s | %s", "; ".join(problems),
                    "; ".join(f"{b.name}={b.state()}" for b in self.brains))
        waits = [b.rest_left() for b in self.brains if b.disabled is None and b.model]
        waits = [w for w in waits if w > 0]
        if self.key_trouble():
            return self.key_trouble()
        up = [b for b in self.brains if b.disabled is None and b.model]
        msg = ("I can't think right now: my free AI allowance for today is used up." if self.spent_today() else
               "I can't think right now: " + ("the AI services are overloaded or don't answer." if any(b.cooldown_reason in (FRIENDLY["server"], FRIENDLY["slow"], FRIENDLY["garbled"]) for b in up)
                                               else "my free AI allowance for this minute is used up."))
        if need_vision and not any(b.vision and b.ready() for b in self.brains):
            msg = "I can't look at images right now: the AI services that can see are busy."
        if waits:
            msg += f" Try again in about {fmt_seconds(min(waits))}."
        return msg


def _same_model(asked: str | None, served: str) -> bool:
    if not asked:
        return True

    def norm(s: str) -> str:
        s = s.lower().removeprefix("models/").removeprefix("private/").split(":")[0]
        return s.split("/")[-1]

    a, s = norm(asked), norm(served)
    if s.startswith(a) or a.startswith(s):
        return True
    # Provider internal aliases (e.g. NVIDIA strips '-vl' in 'private/nvidia/nemotron-3.5-super-120b-a12b')
    return a.replace("-vl-", "-") == s.replace("-vl-", "-") or a.removesuffix("-vl") == s.removesuffix("-vl")
