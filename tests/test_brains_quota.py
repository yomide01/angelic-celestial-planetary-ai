"""Quota fixes in the brain router (offline, fake providers):
- a provider whose WHOLE account is out (OpenRouter free: 50/day) rests every one of its models at once;
- the reset time comes from OpenRouter's X-RateLimit-Reset, not a guess;
- Groq's "Limit 8000, Requested 9512" teaches Junior the real token count, so the next prompt is cut to fit and
  a prompt that can't fit isn't sent at all (no wasted request);
- remaining-requests headers make a used-up model rest BEFORE it fails;
- a slow model gets company only after 12 s, only once, and never a 'scarce' (OpenRouter) model;
- equally good models share the work by how much allowance each has left.
Run:  .venv\\Scripts\\python tests\\test_brains_quota.py"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_quota_test_")

import httpx as hx  # noqa: E402
import openai  # noqa: E402

from test_offline import FakeClient, FakeWatcher, completion  # noqa: E402

from jarvis import brains as B  # noqa: E402
from jarvis.brains import Brain, BrainRouter, PROVIDER_REST, classify, _retry_after  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok  " if ok else "  FAIL ") + name + (f"   ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def brain(name, model, script, base="https://x/v1", **kw):
    b = Brain(name=name, provider=name.split("~")[0], base_url=base, api_key="k", model=model,
              max_prompt_tokens=kw.pop("max_prompt_tokens", 50000), **kw)
    b.group = name.split("~")[0]
    b.client = FakeClient(script)
    return b


def err(status, message, headers=None):
    req = hx.Request("POST", "https://x/v1/chat/completions")
    cls = {429: openai.RateLimitError, 413: openai.APIStatusError}.get(status, openai.APIStatusError)
    return cls(message, response=hx.Response(status, request=req, headers=headers or {}), body=None)


class RawClient(FakeClient):
    """Like FakeClient, but also answers with_raw_response (headers), as the real SDK does."""

    def __init__(self, script, headers):
        super().__init__(script)
        outer = self

        class Raw:
            def __init__(self, resp):
                self.resp, self.headers = resp, headers

            def parse(self):
                return self.resp

        class WR:
            @staticmethod
            def create(**kw):
                return Raw(outer.create(**kw))
        self.with_raw_response = WR()


OR = "https://openrouter.ai/api/v1"
reset_ms = int((time.time() + 5 * 3600) * 1000)
# ── free models only ──
OR, GG = "https://openrouter.ai/api/v1", "https://generativelanguage.googleapis.com/v1beta/openai/"
check("paid OpenRouter models are refused", not any(B.is_free(OR, m) for m in (
    "anthropic/claude-opus-5.6", "openai/gpt-6.3-astra", "google/gemini-4-hydrogen", "z-ai/glm-5.3", "", None)))
check("free OpenRouter models are allowed", B.is_free(OR, "z-ai/glm-5.3:free") and B.is_free(OR, "openrouter/free"))
check("paid-only Gemini models are refused", not B.is_free(GG, "gemini-4-carbon") and not B.is_free(GG, "gemini-3-pro")
      and B.is_free(GG, "gemini-4-helium"))
paid = brain("p", "openai/gpt-6.3-astra", [], base=OR)
check("a paid model written in the config never runs", not paid.ready() and "not a free model" in paid.state())
from jarvis.config import load_config  # noqa: E402
check("every configured model is free", all(B.is_free(b.base_url, b.configured_model) for b in
                                            B.build_brains(load_config()) + B.build_helpers(load_config())))

print("whole-account daily limit (OpenRouter free)")
e = err(429, "Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day "
             f'{{"headers":{{"X-RateLimit-Limit":"50","X-RateLimit-Remaining":"0","X-RateLimit-Reset":"{reset_ms}"}}}}')
kind, wait, _ = classify(e)
check("recognised as the whole account's allowance", kind == "account_daily", kind)
check("reset time read from X-RateLimit-Reset (about 5 h)", 4.9 * 3600 < wait < 5.1 * 3600, str(wait))
nemo = brain("backup-2", "nvidia/nemotron:free", [e], base=OR)
glm = brain("backup-2~glm", "z-ai/glm-5.3:free", [completion("z-ai/glm-5.3:free", "hi from glm")], base=OR)
groq = brain("backup-1", "openai/gpt-oss-120b", [completion("openai/gpt-oss-120b", "hi from groq")])
r = BrainRouter([nemo, glm, groq], FakeWatcher())
r.band = 0
b, resp = r.complete(lambda _b: [{"role": "user", "content": "hi"}])
check("after one 'per day' error the other OpenRouter model isn't tried (no wasted request)",
      b is groq and len(glm.client.calls) == 0, f"{b.name}, glm calls {len(glm.client.calls)}")
helper = brain("helper-3", "nvidia/lightning:free", [], base=OR)
check("a helper on the same account (another router) rests too", not helper.ready(), helper.state())
check("its state says why", "used up" in helper.state(), helper.state())
PROVIDER_REST.clear()

print("Groq per-minute token limit (413 'Request too large')")
big = [{"role": "user", "content": "x" * 21000}]           # about 6000 tokens by Junior's estimate
e413 = err(413, "Request too large for model `qwen/qwen3.8-27b` in organization `org_x` service tier `on_demand` on "
                "tokens per minute (TPM): Limit 8000, Requested 9512, please reduce your message size and try again.")
qwen = brain("backup-1~qwen", "qwen/qwen3.8-27b", [e413], max_prompt_tokens=5600, max_output_tokens=1500)
gem = brain("main", "gemini-4-helium", [completion("gemini-4-helium", "ok"), completion("gemini-4-helium", "ok2")])
r = BrainRouter([qwen, gem], FakeWatcher())
r.band = 0
b, _ = r.complete(lambda _b: big)
check("the 413 is learned: real tokens run higher than estimated", qwen.token_ratio > 1.4 and qwen.tpm_limit == 8000,
      f"ratio {qwen.token_ratio:.2f}, tpm {qwen.tpm_limit}")
check("so its prompt budget shrinks (prompts get cut to fit)", qwen.prompt_budget < 5600 / 1.4, str(qwen.prompt_budget))
calls = len(qwen.client.calls)
b, _ = r.complete(lambda _b: big)
check("a prompt that can't fit is not sent (no wasted request)", len(qwen.client.calls) == calls and b is gem,
      f"calls {len(qwen.client.calls)} vs {calls}")

print("rest before the wall (remaining-requests headers)")
hdr = {"x-ratelimit-limit-requests": "100", "x-ratelimit-remaining-requests": "0",
       "x-ratelimit-reset-requests": "2h0m0s", "x-ratelimit-limit-tokens": "8000",
       "x-ratelimit-remaining-tokens": "7900", "x-ratelimit-reset-tokens": "577ms"}
oss = brain("backup-1", "openai/gpt-oss-120b", [])
oss.client = RawClient([completion("openai/gpt-oss-120b", "last one")], hdr)
r = BrainRouter([oss], FakeWatcher())
b, resp = r.complete(lambda _b: [{"role": "user", "content": "hi"}])
check("answer still used", resp.choices[0].message.content == "last one")
check("then it rests ~2 h without a failed request", 1.9 * 3600 < oss.cooldown_until - time.time() < 2.1 * 3600,
      oss.state())
check("limits remembered", oss.daily_limit == 100 and oss.daily_left == 0 and oss.tpm_limit == 8000)
check("Groq durations parse", abs(B._duration("18h14m24s") - 65664) < 1 and abs(B._duration("577ms") - 0.577) < 1e-6
      and abs(B._duration("7.66s") - 7.66) < 1e-6)

print("asking a second model when one is slow")
r = BrainRouter([], FakeWatcher())
check("only after 12 s, and only once", r.hedge_after >= 12 and r.max_hedges == 1)


class Slow(FakeClient):
    def create(self, **kw):
        time.sleep(0.6)
        return super().create(**kw)


slow = brain("main", "gemini-4-helium", [])
slow.client = Slow([completion("gemini-4-helium", "slow answer")])
scarce = brain("backup-2", "nvidia/nemotron:free", [completion("nvidia/nemotron:free", "nemo")], base=OR, scarce=True)
r = BrainRouter([slow, scarce], FakeWatcher())
r.hedge_after = 0.1
b, resp = r.complete(lambda _b: [{"role": "user", "content": "hi"}])
check("a scarce (OpenRouter) model is never asked 'as well'", b is slow and len(scarce.client.calls) == 0,
      f"{b.name} / scarce calls {len(scarce.client.calls)}")

print("sharing the work between equally good models")
h1 = brain("main", "gemini-4-helium", [])
h2 = brain("main~hydrogen", "gemini-4-hydrogen", [])
h1.daily_limit, h1.daily_left = 100, 10
h2.daily_limit, h2.daily_left = 100, 80
r = BrainRouter([h1, h2], FakeWatcher())
check("the one with more allowance left goes first", r._next(False, set(), role="executor") is h2)
h1.daily_left = h2.daily_left = None
h1.used, h2.used = 7, 2
check("no known daily limit: the main model (the winner of the tests) goes first", r._next(False, set(), role="executor") is h1)
h1.avg_seconds, h1.timed_at = 20.0, time.time()
check("...but not while it is slow", r._next(False, set(), role="executor") is h2)
h1.avg_seconds = 0.0
weak = brain("backup-1~20b", "openai/gpt-oss-20b", [])
weak.daily_limit, weak.daily_left = 100, 100
r = BrainRouter([h1, weak], FakeWatcher())
check("a clearly weaker model doesn't take over just because it's unused",
      r._next(False, set(), role="executor") is h1)
check("_retry_after reads OpenRouter's reset", 4.9 * 3600 < (_retry_after(e, str(e)) or 0) < 5.1 * 3600)

print()
print("All checks passed." if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
