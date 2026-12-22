"""Helpers: Junior hands minor, self-contained jobs to smaller (still very capable) models.

They run on their own free allowances (config.yaml > helpers), so the main brains' quotas last longer and
hit rate limits less often. A helper can use a safe set of tools (reading files, searching the web, reading
pages in Junior's browser) and reports back; Junior keeps the decisions and talks to the user.
"""
from __future__ import annotations

import json
import logging

from . import TOOLS, run_tool, tool

log = logging.getLogger("junior.helpers")

# read-and-look tools only: a helper never changes, deletes, sends, buys or trades anything
HELPER_TOOLS = ["web_search", "read_webpage", "read_file", "list_folder", "find_files", "laptop_info", "recall",
                "browser"]
BROWSER_OK = {"open", "read", "scroll", "look", "wait", "back", "forward", "reload", "click", "hover", "press"}


def helper_router(ctx):
    return ctx.extra.get("helpers") or ctx.router


def helper_vision(ctx, prompt: str, image: bytes) -> str:
    """Describe an image with a helper (falls back to the main brains)."""
    hr = ctx.extra.get("helpers")
    if hr is not None and any(b.vision and b.ready() for b in hr.brains):
        try:
            return hr.vision(prompt, image)[0]
        except Exception as e:
            log.info("helper vision failed (%s); using the main brains", e)
    return ctx.router.vision(prompt, image)[0]


def _schemas():
    out = []
    for name in HELPER_TOOLS:
        t = TOOLS.get(name)
        if t:
            out.append({"type": "function", "function": {"name": t.name, "description": t.description[:900],
                                                          "parameters": t.parameters}})
    return out


def _fit(messages: list, limit_tokens: int) -> list:
    """Keep the request inside the helper's size limit by shortening the oldest tool results first."""
    def size():
        return sum(len(json.dumps(m, default=str)) for m in messages) // 4
    for m in messages:
        if size() <= limit_tokens:
            break
        if m.get("role") == "tool" and len(m.get("content") or "") > 400:
            m["content"] = m["content"][:400] + " ...[shortened]"
    return messages


DIGEST_TOOLS = {"read_webpage", "read_file", "browser", "web_search", "find_files", "list_folder", "google",
                 "run_powershell", "run_cmd", "terminal_run"}
CODE_EXT = (".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".html", ".css", ".java", ".c", ".cpp", ".cs", ".go",
            ".rs", ".mq5", ".mqh", ".yaml", ".yml", ".toml", ".sql", ".sh", ".ps1")


def digest(ctx, request: str, tool_name: str, args: dict, text: str, limit: int = 7000) -> str:
    """A sub-agent at work, automatically: when a tool brings back a huge result (a long page, file or listing),
    a helper model - on its own free allowance - pulls out what matters for the user's request, so the main
    brain reads ~1-2k tokens instead of ~10k+ (fewer 'request too large' and per-minute limit errors, and its
    daily quota lasts longer). Code files are never condensed: code needs the exact text."""
    from ..brains import AllBrainsBusy
    path = str(args.get("path") or "")
    if (len(text) <= limit or tool_name not in DIGEST_TOOLS or ctx.extra.get("helpers") is None
            or path.lower().endswith(CODE_EXT) or text.startswith(("Error", "Not run"))):
        return text
    msgs = [{"role": "system", "content": "You condense tool output for an assistant. Keep EVERYTHING relevant to "
                                          "the user's request: exact numbers, prices, dates, names, file paths, "
                                          "links, error messages, quotes. Drop navigation, ads, boilerplate. "
                                          "Plain text, no preamble. If nothing is relevant, say so in one line."},
            {"role": "user", "content": f"User's request: {request[:1500]}\n\nTool: {tool_name} "
                                        f"{json.dumps(args, default=str)[:300]}\n\nOutput:\n{text[:60000]}"}]
    try:
        brain, resp = ctx.extra["helpers"].complete(lambda b: _fit([dict(m) for m in msgs], b.prompt_budget - 1500),
                                                    max_tokens=1500, role="fast")
        short = (resp.choices[0].message.content or "").strip()
    except (AllBrainsBusy, Exception) as e:   # helpers busy / failing: the main brain gets the (cut) original
        log.info("digest skipped (%s)", e)
        return text
    if not short:
        return text
    log.info("digest: %s result %d chars -> %d (by %s)", tool_name, len(text), len(short), brain.name)
    return (f"[This {tool_name} result was {len(text)} characters; a helper condensed it for your request. Ask "
            f"again for specific parts if you need exact detail.]\n{short}\n\n[Start of the original:]\n{text[:1200]}")


@tool("delegate",
      "Hand a minor, self-contained job to a helper (a smaller, fast, still very capable model with its own free "
      "allowance) so your own quota lasts: summarising a long page/file/text, pulling facts or numbers out of "
      "something, a quick web look-up, comparing a few items, drafting a short simple text, describing what's on "
      "a web page. Write `job` as complete instructions (it can't see this conversation); put any text it needs in "
      "`material`. It can read files, search the web and read pages in your browser, but never changes anything. "
      "Keep decisions, actions and talking to the user for yourself.",
      {"job": {"type": "string"}, "material": {"type": "string"}},
      ["job"])
def delegate(ctx, job: str, material: str = ""):
    from ..brains import AllBrainsBusy
    router = helper_router(ctx)
    tools = _schemas()
    steps = int(ctx.cfg.get("helper_max_steps", 10))
    messages = [
        {"role": "system", "content": "You are a helper working for Junior, a personal assistant on the user's "
                                      "Windows laptop. Do exactly the job you're given, using the tools when "
                                      "needed, then reply with just the result: complete, accurate, concise. If "
                                      "something can't be done, say what blocked it."},
        {"role": "user", "content": job + (f"\n\nMaterial:\n{material[:60000]}" if material else "")},
    ]
    for _ in range(steps):
        try:
            brain, resp = router.complete(
                lambda b: _fit([dict(m) for m in messages], max(2000, b.prompt_budget - 1500)), tools=tools)
        except AllBrainsBusy:
            return "The helpers are busy right now - do this part yourself."
        msg = resp.choices[0].message
        if not msg.tool_calls:
            log.info("delegate done by %s", brain.name)
            return f"Helper's result:\n{(msg.content or '').strip()}"
        messages.append({"role": "assistant", "content": msg.content or "",
                         "tool_calls": [{"id": tc.id, "type": "function",
                                         "function": {"name": tc.function.name,
                                                      "arguments": tc.function.arguments or "{}"}}
                                        for tc in msg.tool_calls]})
        for tc in msg.tool_calls:
            name = tc.function.name
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = None
            if name not in HELPER_TOOLS or not isinstance(args, dict):
                out = "Error: helpers can only read and look; that tool or those arguments aren't allowed."
            elif name == "browser" and args.get("action") not in BROWSER_OK:
                out = "Error: helpers can't type or change anything in the browser."
            else:
                out = run_tool(name, args, ctx)
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": str(out)[:6000]})
    return "The helper ran out of steps; here's where it got:\n" + str(messages[-1].get("content", ""))[:3000]
