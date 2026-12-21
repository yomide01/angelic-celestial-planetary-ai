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
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any, Callable

import logging

import openai
from openai import OpenAI

from .util import fmt_seconds

log = logging.getLogger("junior.brains")
_POOL = cf.ThreadPoolExecutor(max_workers=8, thread_name_prefix="brain")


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

    @property
    def label(self) -> str:
        return f"{self.name} ({self.provider}/{self.model or '?'})"

    @property
    def key(self) -> str:
        return f"{self.name}:{self.model}"

    def ready(self, now: float | None = None) -> bool:
        now = now or time.time()
        return self.disabled is None and bool(self.model) and self.cooldown_until <= now

    def state(self) -> str:
        if self.disabled:
            return f"off: {self.disabled}"
        if not self.model:
            return "no model picked yet"
        left = self.cooldown_until - time.time()
        if left > 0:
            return f"resting {fmt_seconds(left)} ({self.cooldown_reason})"
        return "ready"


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
    return None


def classify(exc: Exception) -> tuple[str, float, str]:
    """Return (kind, seconds to rest, detail) for a failed request."""
    if isinstance(exc, EmptyResponse):
        return "empty", 0, str(exc)
    text = _error_text(exc)
    low = text.lower()
    detail = text[:300]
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


class AllBrainsBusy(RuntimeError):
    pass


from .config import DATA  # noqa: E402

REST_FILE = DATA / "brain_rests.json"
_REST_LOCK = threading.Lock()
LONG_REST = 600.0      # rests longer than this (used-up daily quotas...) are remembered across restarts


class BrainRouter:
    def __init__(self, brains: list[Brain], watcher=None, notify: Callable[[str], None] = print):
        self.brains = brains
        self.watcher = watcher
        self.notify = notify
        self.active_name: str | None = None
        self.active_at = 0.0
        self.max_wait = 65.0   # one wait for a resting brain (per-minute limits clear within a minute)
        self.max_total_wait = 150.0
        self.hedge_after = 4.0  # seconds before a slow brain gets company
        self.slow_rest = 45.0   # a brain that lost a race: just that model, briefly
        self.stick_for = 90.0   # the brain that just answered keeps the next steps of the task
        self._load_rests()

    # ── remembering used-up quotas across restarts ──
    def _load_rests(self):
        try:
            saved = json.loads(REST_FILE.read_text(encoding="utf-8"))
        except Exception:
            return
        now = time.time()
        for b in self.brains:
            s = saved.get(b.name)
            if s and s.get("until", 0) > now and (not b.model or s.get("model") in (None, b.model,
                                                                                    b.configured_model)):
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
            try:
                REST_FILE.parent.mkdir(parents=True, exist_ok=True)
                REST_FILE.write_text(json.dumps(saved, indent=1), encoding="utf-8")
            except OSError:
                pass

    def usable(self) -> list[Brain]:
        return [b for b in self.brains if b.disabled is None and b.model]

    def _next(self, need_vision: bool, skip: set[str], avoid_groups: set[str] = frozenset(),
              stick: bool = False, role: str | None = None, prefer_not: frozenset = frozenset()) -> Brain | None:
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
                return b
        fallback = None
        ranked = models.rank(self.brains, role)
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

    def _call(self, brain: Brain, messages, tools, max_tokens):
        kwargs: dict[str, Any] = dict(model=brain.model, messages=messages,
                                      max_tokens=max_tokens or brain.max_output_tokens)
        if tools:
            kwargs["tools"] = tools
        if brain.extra:
            kwargs["extra_body"] = brain.extra
        resp = brain.client.chat.completions.create(**kwargs)
        choices = getattr(resp, "choices", None)
        if not choices or getattr(choices[0], "finish_reason", None) == "error":
            raise EmptyResponse("provider returned no usable answer")
        msg = choices[0].message
        if not ((msg.content or "").strip() or msg.tool_calls):
            # e.g. a thinking model that spent its whole token budget thinking
            raise EmptyResponse(f"provider returned an empty message ({choices[0].finish_reason})")
        return resp

    def complete(self, build_messages: Callable[[Brain], list], tools: list | None = None,
                 need_vision: bool = False, max_tokens: int | None = None, cancel: threading.Event | None = None,
                 stick: bool = False, role: str | None = None, prefer_not: frozenset = frozenset()):
        """Send a chat request to the best available brain. Returns (brain, response).

        Speed: the best brain gets the first `hedge_after` seconds. If it hasn't answered by then, the next
        brain from another provider is asked too, and whichever answers first wins. The slower one then
        rests a couple of minutes, so the rest of the task stays on the fast one."""
        skip: set[str] = set()
        repicks: dict[str, int] = {}
        problems: list[str] = []
        waited = 0.0
        pending: dict[cf.Future, Brain] = {}
        hedge_at = float("inf")
        hedges = 0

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
                brain = self._next(need_vision, skip, stick=stick, role=role, prefer_not=prefer_not)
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
                pending[_POOL.submit(self._call, brain, build_messages(brain), tools, max_tokens)] = brain
                hedge_at = time.time() + (self.hedge_after if hedges < 2 else float("inf"))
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
                # the current brain is slow: ask another provider at the same time
                busy = {b.name for b in pending.values()} | {b.group for b in pending.values()}
                other = self._next(need_vision, skip | busy, avoid_groups=busy, role=role, prefer_not=prefer_not)
                hedges += 1
                hedge_at = time.time() + self.hedge_after if hedges < 2 else float("inf")
                if other is not None:
                    log.info("%s is slow; asking %s too", ", ".join(b.name for b in pending.values()), other.name)
                    pending[_POOL.submit(self._call, other, build_messages(other), tools, max_tokens)] = other
                continue
            for fut in done:
                brain = pending.pop(fut)
                try:
                    resp = fut.result()
                except (openai.APIError, EmptyResponse) as exc:
                    kind, wait, detail = classify(exc)
                    problems.append(f"{brain.name}: {FRIENDLY.get(kind, kind)}")
                    log.info("%s failed: %s (%s)", brain.name, kind, detail[:160])
                    if (kind == "rate_limit" and wait <= 8 and not repicks.get("short:" + brain.name)
                            and not pending and self._next(need_vision, skip | {brain.name}) is None):
                        # a per-minute limit that clears in seconds, and nobody else free: wait for it
                        repicks["short:" + brain.name] = 1
                        nap(wait + 0.3)
                        continue
                    self._handle_failure(brain, kind, wait, detail, skip, repicks)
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
        elif kind in ("too_large", "bad_request", "empty"):
            skip.add(brain.name)  # just for this request
        elif kind == "daily_quota":
            self._rest(brain, wait, reason)
        else:
            # Overloaded / slow / limited: a model that keeps failing rests twice as long each time
            # (90 s, 3 min, 6 min ... up to 30 min), so Junior stops wasting time on it. One answer resets it.
            brain.strikes += 1
            self._rest(brain, min(wait * 2 ** (brain.strikes - 1), 1800.0), reason)

    def _after_success(self, brain: Brain, resp, problems: list[str], track: bool = True):
        brain.strikes = 0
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
