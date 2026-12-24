"""How hard a model should think: little for simple and medium jobs, more for hard ones.

Thinking is paid for in tokens like any other words, so it is what empties the free allowances (Groq: 200,000 tokens a day, 8,000 a
minute). Measured on 24 Dec 2026 with one arithmetic question: gpt-oss-20b used 203 tokens on low and 590 on medium. Each provider
has its own switch. NVIDIA's models take "low" and "medium" without an error and ignore them; Nano Omni does keep to a cap (7 s
instead of more than 45). With thinking switched off two of three NVIDIA models got the question wrong, so it is never switched off.
"""
from __future__ import annotations

import re

LOW, MEDIUM = "low", "medium"

_HARD = re.compile(
    r"\b(?:analy[sz]e|analysis|debug|refactor|optimi[sz]e|architect\w*|algorithm|prove|proof|derive|calculus|integral|equation|theorem|physics|chemistry|"
    r"strateg\w+|research|investigate|compare|evaluate|review (?:my|the|this) (?:code|project|repo|app)|step by step|in depth|in detail|thorough\w*|carefully|"
    r"complex|difficult|hard (?:problem|question|one)|diagnose|root cause|why (?:is|does|do|did|are|won'?t|isn'?t|doesn'?t) (?:my|the|this|it)|"
    r"trade|trading|chart|setup|forex|xauusd|gold price|market|backtest|"
    r"business plan|legal|contract|thesis|essay|report)\b", re.I)
_BUILD = re.compile(r"\b(?:build|create|make|write|develop|code|design|fix|implement|program)\b[^.?!\n]{0,60}\b(?:app|application|website|web ?site|site|game|script|program|"
                    r"api|bot|database|dashboard|extension|plugin|tool|software|system|function|class|module|bug|error|code|project|animation|3d|model)\b", re.I)


def level(text: str, groups: set[str] | frozenset = frozenset(), steps: int = 0) -> str:
    """"low" for simple and medium jobs, "medium" for hard ones."""
    t = text or ""
    if steps >= 5 or len(t) > 700 or _BUILD.search(t):
        return MEDIUM
    if len(t.split()) >= 5 and _HARD.search(t):
        return MEDIUM
    return LOW


def fields(provider: str, model: str, how: str) -> dict:
    """The request fields that ask this provider's model for that much thinking ({} = it has no such switch)."""
    m = (model or "").lower()
    if provider == "groq":
        return {"reasoning_effort": how} if "gpt-oss" in m else {}
    if provider == "gemini":
        return {"reasoning_effort": how} if re.search(r"gemini-(?:[3-9]|2\.5)", m) else {}
    if provider == "openrouter":
        return {"reasoning": {"effort": how}}
    if provider == "nvidia" and "nano-omni" in m:
        return {"reasoning_budget": 500 if how == LOW else 2500, "chat_template_kwargs": {"enable_thinking": True}}
    return {}
