"""Helpers: smaller, fast models (config.yaml > helpers) that do side jobs on their own free allowances, so the main
brains' quotas last longer: condensing huge tool results, and describing pictures when no main brain that can see
is free."""
from __future__ import annotations

import json
import logging

log = logging.getLogger("angelic.helpers")


def helper_vision(ctx, prompt: str, image: bytes) -> str:
    """Describe an image with a helper (falls back to the main brains)."""
    hr = ctx.extra.get("helpers")
    if hr is not None and any(b.vision and b.ready() for b in hr.brains):
        try:
            return hr.vision(prompt, image)[0]
        except Exception as e:
            log.info("helper vision failed (%s); using the main brains", e)
    return ctx.router.vision(prompt, image)[0]


DIGEST_TOOLS = {"read_webpage", "read_file", "browser", "web_search", "find_files", "list_folder", "google",
                 "run_powershell", "code_run"}
CODE_EXT = (".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".html", ".css", ".java", ".c", ".cpp", ".cs", ".go",
            ".rs", ".mq5", ".mqh", ".yaml", ".yml", ".toml", ".sql", ".sh", ".ps1")


def digest(ctx, request: str, tool_name: str, args: dict, text: str, limit: int = 7000) -> str:
    """A sub-agent at work, automatically: when a tool brings back a huge result (a long page, file or listing),
    a helper model - on its own free allowance - pulls out what matters for the user's request, so the main
    brain reads ~1-2k tokens instead of ~10k+ (fewer 'request too large' and per-minute limit errors, and its
    daily quota lasts longer). Code files are never condensed: code needs the exact text. Nor are `papers` and the
    calculations: a reference or a number must stay exactly as it was."""
    if tool_name == "browser" and args.get("action") == "snapshot":        # the refs and boards on it are needed as they are
        return text
    path = str(args.get("path") or "")
    if (len(text) <= limit or tool_name not in DIGEST_TOOLS or ctx.extra.get("helpers") is None
            or path.lower().endswith(CODE_EXT) or text.startswith(("Error", "Not run"))):
        return text

    def ask(brain):
        room = max(4000, int((brain.prompt_budget - 900) * 3))      # characters that fit this helper
        return [{"role": "system", "content": "You condense tool output for an assistant. Keep EVERYTHING relevant to "
                                              "the user's request: exact numbers, prices, dates, names, file paths, "
                                              "links, error messages, quotes. Drop navigation, ads, boilerplate. "
                                              "Plain text, no preamble. If nothing is relevant, say so in one line."},
                {"role": "user", "content": f"User's request: {request[:1500]}\n\nTool: {tool_name} "
                                            f"{json.dumps(args, default=str)[:300]}\n\nOutput:\n"
                                            f"{text[:min(room, 60000)]}"}]
    try:
        brain, resp = ctx.extra["helpers"].complete(ask, max_tokens=1500, role="fast")
        short = (resp.choices[0].message.content or "").strip()
    except Exception as e:   # helpers busy / failing: the main brain gets the (cut) original
        log.info("digest skipped (%s)", e)
        return text
    if not short:
        return text
    log.info("digest: %s result %d chars -> %d (by %s)", tool_name, len(text), len(short), brain.name)
    return (f"[This {tool_name} result was {len(text)} characters; a helper condensed it for your request. Ask "
            f"again for specific parts if you need exact detail.]\n{short}\n\n[Start of the original:]\n{text[:1200]}")
