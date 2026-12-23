"""Jarvis's brains: several free AI models with automatic failover.

Brains are tried in the order given in config.yaml. A brain that is rate-limited,
out of daily quota or down "rests" for a while and the next one answers. As soon
as the main brain's rest is over it answers again.
"""
from __future__ import annotations

import base64
import concurrent.futures as cf
import dataclasses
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

from .util import fmt_seconds

log = logging.getLogger("junior.brains")
_POOL = cf.ThreadPoolExecutor(max_workers=16, thread_name_prefix="brain")


def is_free(base_url: str, model: str | None) -> bool:
    """Free models only: the user has no budget. A paid model is never asked, whatever config.yaml says.
    (Gemini and Groq keys without billing can't be charged; their paid-only models are refused here all the same.)"""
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
    token_ratio: float = 1.0  # real prompt tokens / Junior's estimate, learned from replies (so requests fit)
    tpm_limit: int | None = None   # the provider's tokens-per-minute limit, when it says (Groq: 8000)
    daily_limit: int | None = None  # requests a day, when known (from the provider's headers or config)
    daily_left: int | None = None
    used: int = 0            # answers given since Junior started
    avg_seconds: float = 0.0  # how long this model usually takes (smoothed), so "slow" is judged per model
    local: bool = False      # the offline brain on this laptop (local_brain.py): short prompt, few tools

    @property
    def label(self) -> str:
        return f"{self.name} ({self.provider}/{self.model or '?'})"

    @property
    def key(self) -> str:
        return f"{self.name}:{self.model}"

    @property
    def prompt_budget(self) -> int:
        """How many tokens (by Junior's estimate) a prompt may have so the REAL count still fits."""
        return int(self.max_prompt_tokens / max(1.0, self.token_ratio))

    def provider_rest(self, now: float | None = None) -> tuple[float, str] | None:
        r = PROVIDER_REST.get(self.base_url)
        return r if r and r[0] > (now or time.time()) else None

    def ready(self, now: float | None = None) -> bool:
        now = now or time.time()
        return (self.disabled is None and bool(self.model) and self.cooldown_until <= now
                and is_free(self.base_url, self.model) and self.provider_rest(now) is None)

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
        return "ready"


# A provider whose WHOLE account is out (e.g. OpenRouter's 50 free requests a day are shared by every free model):
# base_url -> (until, reason). Every brain/helper of that provider rests, instead of each wasting a request to
# find out.
PROVIDER_REST: dict[str, tuple[float, str]] = {}


def build_brains(cfg: dict) -> list[Brain]:
    brains = []
    for b in cfg.get("brains", []):
        env = b.get("api_key_env", "")
        key = (os.getenv(env) or "").strip() or None
        vision_cfg = b.get("vision", False)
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
            daily_limit=int(b["daily_requests"]) if b.get("daily_requests") else None,
        )
        brain.group = brain.name
        if key:
            brain.client = OpenAI(api_key=key, base_url=brain.base_url,
                                  max_retries=0, timeout=float(b.get("timeout", 120)))
        else:
            brain.disabled = f"no API key: put {env} in .env"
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


class TooLarge(Exception):
    """Known before sending: the request can't fit this model's per-minute token limit."""


def _error_text(exc: Exception) -> str:
    parts = [str(exc)]
    body = getattr(exc, "body", None)
    if body:
        parts.append(str(body))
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
    m = re.search(r"try again in (?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", text, re.I)
    if m and any(m.groups()):
        h, mi, s = (float(g) if g else 0.0 for g in m.groups())
        return h * 3600 + mi * 60 + s
    m = re.search(r"retry in (\d+(?:\.\d+)?)\s*s", text, re.I)
    if m:
        return float(m.group(1))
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
    text = _error_text(exc)
    low = text.lower()
    detail = text[:700]
    if isinstance(exc, openai.APITimeoutError):
        return "slow", 180, detail  # overloaded provider: let a faster brain answer for a few minutes
    if isinstance(exc, openai.APIConnectionError):
        return "network", 30, detail
    status = getattr(exc, "status_code", None)
    retry = _retry_after(exc, text)
    if status in (401, 403) and "quota" not in low:
        return "auth", 0, detail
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
    "unknown": "unknown error",
}


DAILY = {FRIENDLY["daily_quota"], FRIENDLY["account_daily"]}      # "used up until tomorrow", not just busy

SWITCH_NOTES = {
    "no internet": "(There's no internet right now, so I'm in offline mode: simpler and slower until it's back.)",
    "all used up": "(My online capacity for today is all used up, so I'm in offline mode: simpler and slower until it "
                   "renews.)",
    "online": "(I'm back online, at full strength.)"}


class AllBrainsBusy(RuntimeError):
    pass


from .config import DATA  # noqa: E402
from .net import net  # noqa: E402

REST_FILE = DATA / "brain_rests.json"
_REST_LOCK = threading.Lock()
LONG_REST = 600.0      # rests longer than this (used-up daily quotas...) are remembered across restarts


class _Either:
    """Set when you stop Junior, or when something else says so."""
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
        # Junior's usage, since a thinking model often takes 5-10 s).
        self.hedge_after = 12.0
        self.max_hedges = 1
        self.band = 0.5         # models within this score of the best share the work (spreads the free quotas)
        self.slow_rest = 45.0   # a brain that lost a race: just that model, briefly
        self.min_hedge = 6.0    # a model that normally answers in 2 s gets company after 6 s, not 15
        self.stick_for = 90.0   # the brain that just answered keeps the next steps of the task
        self.local = None       # the offline brain (local_brain.LocalBrain), if installed
        self.mode = "online"    # or why the offline brain is answering: "no internet" / "all used up"
        self._switched = ""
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
            return bool(pr and pr[1] in DAILY) or (b.cooldown_until > now and b.cooldown_reason in DAILY)
        online = [b for b in self.brains if b.disabled is None and b.model and is_free(b.base_url, b.model)]
        return all(spent(b) for b in online)

    def _set_mode(self, mode: str):
        if mode != self.mode:
            log.info("switching: %s -> %s", self.mode, mode)
            self.mode = self._switched = mode
            if mode == "online" and self.local is not None:
                self.local.release()

    def switch_note(self) -> str:
        """One line for the user, once per switch, so a weaker or slower answer is never a mystery."""
        note, self._switched = SWITCH_NOTES.get(self._switched, ""), ""
        return note

    def _offline_answer(self, why: str, build_messages, tools, need_vision: bool, max_tokens, cancel, role):
        """No online model can answer. The offline brain takes the main work; planning, checking and pictures are
        beyond it, and whoever asked for those carries on without."""
        lead = "I have no internet" if why == "no internet" else "My online capacity for today is used up"
        if need_vision:
            raise AllBrainsBusy(f"{lead}, and I can't look at pictures in offline mode.")
        if self.local is None or not self.local.installed or role not in (None, "executor", "coder"):
            raise AllBrainsBusy(f"{lead}, so I can't think that through right now.")
        from .local_brain import LocalUnavailable
        b = self.local.brain
        back = _Either(cancel, (lambda: net.state is True) if why == "no internet" else (lambda: False))
        try:
            resp = self.local.complete(build_messages(b), tools(b) if callable(tools) else tools,
                                       min(max_tokens or b.max_output_tokens, b.max_output_tokens), back)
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

    def _hedge_delay(self, brain: Brain) -> float:
        """How long to wait before asking a second model too: about 2.5x this model's usual time."""
        if not brain.avg_seconds:
            return self.hedge_after
        return min(self.hedge_after, max(self.min_hedge, 2.5 * brain.avg_seconds))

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
            s = saved.get(b.name)
            if s and s.get("until", 0) > now and (not b.model or s.get("model") in (None, b.model,
                                                                                    b.configured_model)):
                until = min(s["until"], now + 600) if "googleapis" in b.base_url else s["until"]
                b.cooldown_until, b.cooldown_reason = until, s.get("reason", "resting")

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
              spent_last: bool = False) -> Brain | None:
        """The best ready brain: by capability for the role (core.models), else in config order.
        `prefer_not` (model ids) are only used when nothing else is free, e.g. so the verifier isn't the
        model that did the work."""
        from .core import models
        now = time.time()
        if stick and self.active_name and now - self.active_at < self.stick_for and not avoid_groups:
            # keep a task on the brain that just answered (fast, and it knows the conversation's details)
            b = next((x for x in self.brains if x.name == self.active_name), None)
            if (b and b.name not in skip and b.ready(now) and (b.vision or not need_vision)
                    and b.model not in prefer_not):
                mine = models.score(b, role) if role else 10
                better = role and any(x.ready(now) and x.name not in skip and (x.vision or not need_vision)
                                      and models.score(x, role) >= mine + 1 for x in self.brains if not x.reserve)
                if not better:          # a stand-in hands the task back as soon as a clearly stronger model is free
                    return b
        fallback = None
        ranked = models.rank(self.brains, role)
        if role and self.band > 0:
            ranked = self._share(ranked, role, now)
        if spent_last:
            ranked = sorted(ranked, key=lambda b: b.cooldown_reason in DAILY)     # (sorting keeps the order otherwise)
        # reserve (helper) models come after every main brain, whatever their role score
        for b in [x for x in ranked if not x.reserve] + [x for x in ranked if x.reserve]:
            if b.name in skip or not b.ready(now):
                continue
            if need_vision and not b.vision:
                continue
            if role and models.score(b, role) <= 0:
                continue
            if b.group in avoid_groups or b.model in prefer_not:
                fallback = fallback or b   # same provider / same model: only if no other is free
                continue
            if b.reserve and fallback is not None:
                return fallback            # a main brain (even a less ideal one) beats a helper
            return b
        return fallback

    def _share(self, ranked: list, role: str, now: float) -> list:
        """Spread the work: among READY models about as good as the best one (within `band`), the one with
        the most of its free allowance left goes first, so one model isn't used up while equally good ones
        sit idle. Models whose allowance isn't known count as half full."""
        from .core import models
        ready = [b for b in ranked if b.ready(now) and not b.reserve and models.score(b, role) > 0]
        if len(ready) < 2:
            return ranked
        top = models.score(ready[0], role)
        band = [b for b in ready if models.score(b, role) >= top - self.band]
        if len(band) < 2:
            return ranked

        def left(b):
            if b.daily_left is not None and b.daily_limit:
                return b.daily_left / b.daily_limit
            return 0.5
        # ties: the one used least since start, then the better model
        best = max(band, key=lambda b: (round(left(b), 1), -b.used, models.score(b, role)))
        return [best] + [b for b in ranked if b is not best]

    def _read_limits(self, brain: Brain, headers) -> None:
        """Providers say how much is left (Groq: requests today and tokens this minute; OpenRouter similar).
        Rest BEFORE hitting the wall, instead of finding out with a failed request."""
        try:
            h = {k.lower(): v for k, v in headers.items()}
        except Exception:
            return
        lim = h.get("x-ratelimit-limit-requests") or h.get("x-ratelimit-limit")
        left = h.get("x-ratelimit-remaining-requests") or h.get("x-ratelimit-remaining")
        try:
            if lim is not None and left is not None:
                brain.daily_limit, brain.daily_left = int(float(lim)), int(float(left))
                if brain.daily_left <= 0:
                    reset = _duration(h.get("x-ratelimit-reset-requests")) or 3600.0
                    self._rest(brain, reset, FRIENDLY["daily_quota"])
            tl = h.get("x-ratelimit-limit-tokens")
            if tl:
                brain.tpm_limit = int(float(tl))
                tleft = h.get("x-ratelimit-remaining-tokens")
                if tleft is not None and int(float(tleft)) < brain.tpm_limit * 0.25:
                    # this minute's tokens are nearly gone: wait for them instead of a guaranteed 429
                    self._rest(brain, (_duration(h.get("x-ratelimit-reset-tokens")) or 20.0) + 0.5,
                               "this minute's tokens used")
        except (TypeError, ValueError):
            pass

    def _call(self, brain: Brain, messages, tools, max_tokens):
        from .util import est_tokens
        out_tokens = max_tokens or brain.max_output_tokens
        kwargs: dict[str, Any] = dict(model=brain.model, messages=messages, max_tokens=out_tokens)
        if tools:
            kwargs["tools"] = tools
        if brain.extra:
            kwargs["extra_body"] = brain.extra
        est_in = est_tokens(messages) + (est_tokens(tools) if tools else 0)
        brain._last_est = est_in
        t0 = time.time()
        if brain.tpm_limit and est_in * brain.token_ratio + out_tokens > brain.tpm_limit:
            # it can't fit in the provider's per-minute limit: don't spend a request finding that out
            raise TooLarge(f"needs about {int(est_in * brain.token_ratio + out_tokens)} tokens; "
                           f"{brain.name} allows {brain.tpm_limit} a minute")
        raw_api = getattr(brain.client.chat.completions, "with_raw_response", None)
        if raw_api is not None:
            raw = raw_api.create(**kwargs)
            self._read_limits(brain, raw.headers)
            resp = raw.parse()
        else:
            resp = brain.client.chat.completions.create(**kwargs)
        took = time.time() - t0
        brain.avg_seconds = 0.7 * brain.avg_seconds + 0.3 * took if brain.avg_seconds else took
        usage = getattr(resp, "usage", None)
        real = getattr(usage, "prompt_tokens", None) if usage is not None else None
        if isinstance(real, int) and real > 0 and est_in > 200:
            # learn how far off the estimate is for this model (tokenizers differ), smoothed
            brain.token_ratio = min(3.0, max(0.6, 0.7 * brain.token_ratio + 0.3 * real / est_in))
        choices = getattr(resp, "choices", None)
        if not choices or getattr(choices[0], "finish_reason", None) == "error":
            raise EmptyResponse("provider returned no usable answer")
        msg = choices[0].message
        if not ((msg.content or "").strip() or msg.tool_calls):
            # e.g. a thinking model that spent its whole token budget thinking
            raise EmptyResponse(f"provider returned an empty message ({choices[0].finish_reason})")
        return resp

    def complete(self, build_messages: Callable[[Brain], list], tools: list | Callable | None = None,
                 need_vision: bool = False, max_tokens: int | None = None, cancel: threading.Event | None = None,
                 stick: bool = False, role: str | None = None, prefer_not: frozenset = frozenset()):
        """Send a chat request to the best available brain. Returns (brain, response).

        `tools` is a list, or a function of the brain (small models get a shorter list that fits them).

        Speed: the best brain gets the first `hedge_after` seconds. If it hasn't answered by then, the next
        brain from another provider is asked too, and whichever answers first wins. The slower one then
        rests a couple of minutes, so the rest of the task stays on the fast one."""
        skip: set[str] = set()
        repicks: dict[str, int] = {}
        problems: list[str] = []
        waited = 0.0
        pending: dict[cf.Future, Brain] = {}
        hedge_at = float("inf")
        hedges, fails, rushed = 0, 0, False
        spent_seen = False                     # a model that ran out earlier today still says so: its sisters go last
        failed_groups: dict[str, int] = {}     # provider slot -> overloads seen during this request

        def ask(b: Brain) -> cf.Future:
            return _POOL.submit(self._call, b, build_messages(b), tools(b) if callable(tools) else tools, max_tokens)

        def congested() -> set[str]:
            """Providers that were overloaded twice just now: their sister models usually are too, so go to
            another provider instead of trying each of them in turn."""
            return {g for g, n in failed_groups.items() if n >= 2}

        def nap(seconds: float):   # a wait you can cut short by stopping or correcting Junior
            end = time.time() + seconds
            while time.time() < end:
                if cancel is not None and cancel.wait(min(0.25, max(0.0, end - time.time()))):
                    return
                if cancel is None:
                    time.sleep(max(0.0, end - time.time()))
        for _ in range(len(self.brains) * 4 + 8):
            if cancel is not None and cancel.is_set():
                raise AllBrainsBusy("Okay, I stopped.")
            if not pending:
                if net.offline():
                    got = self._offline_answer("no internet", build_messages, tools, need_vision, max_tokens, cancel, role)
                    if got is None:             # the internet came back while the offline brain was thinking
                        continue
                    return got
                brain = None if self.pretend_spent else self._next(
                    need_vision, skip, avoid_groups=congested(), stick=stick, role=role, prefer_not=prefer_not,
                    spent_last=spent_seen)
                if brain is None and self.local is not None and self.spent_today():
                    return self._offline_answer("all used up", build_messages, tools, need_vision, max_tokens, cancel, role)
                if brain is None:
                    # Every brain is resting. Free tiers often recover in seconds: wait if it's short.
                    soon = [b.cooldown_until - time.time() for b in self.brains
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
                hedge_at = time.time() + (delay if hedges < self.max_hedges else float("inf"))
            while True:   # wait for an answer, the time to ask a second brain, or you stopping me
                timeout = None if hedge_at == float("inf") else max(0.0, hedge_at - time.time())
                if cancel is not None:
                    timeout = 0.5 if timeout is None else min(timeout, 0.5)
                done, _ = cf.wait(list(pending), timeout=timeout, return_when=cf.FIRST_COMPLETED)
                if done or time.time() >= hedge_at:
                    break
                if cancel is not None and cancel.is_set():
                    raise AllBrainsBusy("Okay, I stopped.")
            if not done:
                if not net.online():        # not slow: the internet is gone (or the data bundle is finished)
                    pending.clear()
                    continue
                # the current brain is slow: ask another provider at the same time
                busy = {b.name for b in pending.values()} | {b.group for b in pending.values()}
                scarce = {b.name for b in self.brains if b.scarce}   # too few requests to spend on a race
                other = self._next(need_vision, skip | busy | scarce, avoid_groups=busy, role=role,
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
                except (openai.APIError, EmptyResponse, TooLarge) as exc:
                    kind, wait, detail = classify(exc)
                    problems.append(f"{brain.name}: {FRIENDLY.get(kind, kind)}")
                    log.info("%s failed: %s (%s)", brain.name, kind, detail[:160])
                    if getattr(exc, "status_code", None):
                        net.seen()
                    spent_seen = spent_seen or kind == "daily_quota"
                    if kind in ("server", "slow"):
                        failed_groups[brain.group] = failed_groups.get(brain.group, 0) + 1
                    if (kind == "rate_limit" and wait <= 8 and not repicks.get("short:" + brain.name)
                            and not pending and self._next(need_vision, skip | {brain.name}) is None):
                        # a per-minute limit that clears in seconds, and nobody else free: wait for it
                        repicks["short:" + brain.name] = 1
                        nap(wait + 0.3)
                        continue
                    self._handle_failure(brain, kind, wait, detail, skip, repicks)
                    if kind == "network":
                        net.online(max_age=2)       # the whole internet, or just this provider?
                    if pending and hedges < 5:      # another model is still thinking: ask the next one right away
                        hedges -= 1
                        fails += 1
                        hedge_at = time.time() if fails < 6 else float("inf")
                    elif kind in ("server", "slow"):
                        rushed = True               # the services are struggling: don't wait long for the next one
                    continue
                for loser in pending.values():  # still thinking after a faster brain answered: only that
                    self._rest(loser, self.slow_rest, "slow right now")   # model rests, briefly
                    log.info("%s answered first; %s rests %ds", brain.name, loser.name, self.slow_rest)
                # planner / verifier / vision calls don't take the task over: the working model keeps it
                self._after_success(brain, resp, problems, track=role in (None, "executor", "coder"))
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
                return text, b
            except (openai.APIError, EmptyResponse) as exc:
                kind, wait, detail = classify(exc)
                problems.append(f"{b.name}: {FRIENDLY.get(kind, kind)}")
                log.info("%s (video) failed: %s (%s)", b.name, kind, detail[:140])
                if kind in ("rate_limit", "daily_quota", "server", "slow"):
                    self._rest(b, wait, FRIENDLY.get(kind, kind))
                if kind == "network":
                    break
        raise AllBrainsBusy("No model that can watch video is free right now. " + "; ".join(problems))

    # ── internals ──
    def _rest(self, brain: Brain, seconds: float, reason: str):
        until = time.time() + max(5.0, seconds)
        if until >= brain.cooldown_until:   # a short rest never relabels a longer one
            brain.cooldown_until = until
            brain.cooldown_reason = reason
        if seconds > LONG_REST:
            self._save_rests()

    def _handle_failure(self, brain, kind, wait, detail, skip, repicks):
        reason = FRIENDLY.get(kind, kind)
        if kind == "auth":
            brain.disabled = "API key rejected: check it in .env"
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
        elif kind in ("bad_request", "empty"):
            skip.add(brain.name)  # just for this request
        elif kind == "account_daily":
            # every free model of this provider shares the allowance: they all rest until it resets
            PROVIDER_REST[brain.base_url] = (time.time() + wait, reason)
            self._rest(brain, wait, reason)
            log.info("%s: %s; every %s model rests %s", brain.provider, reason, brain.provider, fmt_seconds(wait))
            self._save_rests()
        elif kind == "daily_quota":
            if "googleapis" in brain.base_url:
                # Google often lets a "used up" model answer again minutes later, and a refused try costs nothing:
                # look again after 10 minutes, then 20, 40... instead of benching a good model until tomorrow
                brain.strikes += 1
                wait = min(wait, 600.0 * 2 ** min(brain.strikes - 1, 4))
            self._rest(brain, wait, reason)
        elif kind == "network":
            # the laptop's internet dropped - not this model's fault: a short pause, no growing penalty (it used to
            # rest every model for minutes, so Junior kept refusing after the Wi-Fi was back)
            self._rest(brain, 6, reason)
        else:
            # Overloaded / slow / limited: a model that keeps failing rests twice as long each time
            # (90 s, 3 min, 6 min ... up to 30 min), so Junior stops wasting time on it. One answer resets it.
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
                # Switching is invisible to the user (Junior is one mind); it's only logged.
                log.info("now thinking with %s (%s)%s", brain.name, brain.model,
                         f" because {'; '.join(problems)}" if problems else "")
                self.active_name = brain.name
        served = getattr(resp, "model", None)
        if served and self.watcher and not _same_model(brain.model, served):
            self.watcher.note_redirect(brain, served)

    def _busy_message(self, problems: list[str], need_vision: bool) -> str:
        log.warning("all brains unavailable: %s | %s", "; ".join(problems),
                    "; ".join(f"{b.name}={b.state()}" for b in self.brains))
        waits = [b.cooldown_until - time.time() for b in self.brains if b.disabled is None and b.model]
        waits = [w for w in waits if w > 0]
        msg = "I can't think right now: my free AI capacity is used up or the AI services are overloaded."
        if need_vision and not any(b.vision and b.ready() for b in self.brains):
            msg = "I can't look at images right now: the AI services that can see are busy."
        if waits:
            msg += f" Try again in about {fmt_seconds(min(waits))}."
        return msg


def _same_model(asked: str | None, served: str) -> bool:
    if not asked:
        return True

    def norm(s: str) -> str:
        s = s.lower().removeprefix("models/").split(":")[0]
        return s.split("/")[-1]

    a, s = norm(asked), norm(served)
    return s.startswith(a) or a.startswith(s)
