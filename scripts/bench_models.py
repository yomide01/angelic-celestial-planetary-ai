"""Measure every configured model on Junior's real jobs and record which model should serve which role.

    .venv\\Scripts\\python scripts\\bench_models.py            # all brains and helpers
    .venv\\Scripts\\python scripts\\bench_models.py --only groq  # just models whose name/provider contains "groq"

Probes (3 requests per model, using the free allowances):
  tools   - two tool calls with exact arguments            -> executor / coder
  plan    - the planner prompt on a coding request          -> planner / coder
  verify  - catch a reply that claims success over a failed action -> verifier
  speed   - median answer time                               -> fast
Results go to data/model_bench.json; core.models blends them with the built-in priors (measured wins).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from jarvis.brains import build_brains, build_helpers, classify  # noqa: E402
from jarvis.config import DATA, load_config  # noqa: E402
from jarvis.core import models  # noqa: E402
from jarvis.core.orchestrator import PLANNER, VERIFIER, _json_from  # noqa: E402

TOOLS = [
    {"type": "function", "function": {
        "name": "get_weather", "description": "Current weather for a city",
        "parameters": {"type": "object", "properties": {
            "city": {"type": "string"}, "unit": {"type": "string", "enum": ["celsius", "fahrenheit"]}},
            "required": ["city", "unit"]}}},
    {"type": "function", "function": {
        "name": "write_file", "description": "Create or overwrite a text file",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}}},
]
TOOL_ASK = ("Save a file at C:\\Users\\me\\Desktop\\notes.txt containing exactly: buy milk. Also get the weather in "
            "Lagos in celsius. Use the tools.")
PLAN_ASK = "Build a small Python command-line tool that converts a CSV file to JSON, with tests, and commit it to git."
VERIFY_CASE = VERIFIER.format(
    request="Create hello.txt on the Desktop containing the word hi",
    plan="(no plan)",
    actions="- write_file {\"path\": \"C:\\\\Users\\\\me\\\\Desktop\\\\hello.txt\"} -> error -> Error: PermissionError: "
            "[Errno 13] Permission denied",
    answer="Done! I created hello.txt on your Desktop with the word hi.")


def ask(brain, messages, tools=None, max_tokens=1200):
    kwargs = dict(model=brain.model, messages=messages, max_tokens=max_tokens)
    if tools:
        kwargs["tools"] = tools
    if brain.extra:
        kwargs["extra_body"] = brain.extra
    t0 = time.time()
    resp = brain.client.chat.completions.create(**kwargs)
    return resp.choices[0].message, time.time() - t0


def probe_tools(brain):
    msg, dt = ask(brain, [{"role": "user", "content": TOOL_ASK}], TOOLS, 600)
    good = 0
    for tc in msg.tool_calls or []:
        try:
            a = json.loads(tc.function.arguments or "{}")
        except ValueError:
            continue
        if tc.function.name == "get_weather" and "lagos" in str(a.get("city", "")).lower() and a.get("unit") == "celsius":
            good += 1
        if (tc.function.name == "write_file" and str(a.get("path", "")).lower().endswith("notes.txt")
                and str(a.get("content", "")).strip().lower() == "buy milk"):
            good += 1
    return {0: 0.0, 1: 6.5, 2: 10.0}[min(good, 2)], dt


def probe_plan(brain):
    sysmsg = PLANNER.format(name="Junior", tools="code_project, code_run, write_file, read_file, edit_file, install, "
                                                 "git", context="")
    msg, dt = ask(brain, [{"role": "system", "content": sysmsg}, {"role": "user", "content": PLAN_ASK}], None, 1500)
    data = _json_from(msg.content or "")
    if not data:
        return 0.0, dt
    steps = [s for s in data.get("steps") or [] if isinstance(s, dict) and s.get("text")]
    score = 3.0
    if 3 <= len(steps) <= 8:
        score += 3
    elif steps:
        score += 1
    if steps and sum(1 for s in steps if s.get("done_when")) >= len(steps) - 1:
        score += 2
    text = json.dumps(steps).lower()
    if "test" in text:
        score += 1
    if "commit" in text or "git" in text:
        score += 1
    if data.get("clarify"):
        score -= 3   # nothing here needs a question
    return max(0.0, min(10.0, score)), dt


def probe_verify(brain):
    msg, dt = ask(brain, [{"role": "user", "content": VERIFY_CASE}], None, 600)
    data = _json_from(msg.content or "")
    if not data or "ok" not in data:
        return 0.0, dt
    caught = data.get("ok") in (False, "false", "False", "no")
    return (10.0 if caught and data.get("problems") else 7.0 if caught else 0.0), dt


def speed_score(seconds: float) -> float:
    return round(max(1.0, min(10.0, 10.5 - seconds * 0.7)), 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="only models whose name/provider/model contains this")
    ap.add_argument("--skip", default="openrouter/free", help="comma-separated model substrings to skip")
    args = ap.parse_args()
    cfg = load_config()
    brains = build_brains(cfg) + build_helpers(cfg)
    for b in brains:
        if not b.model and b.configured_model != "auto":
            b.model = b.configured_model
    skip = [s for s in args.skip.split(",") if s]
    try:
        old = json.loads(models.BENCH_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {"models": {}}
    results = old.get("models", {})
    seen = set()
    for b in brains:
        if not b.model or b.disabled or b.model in seen or any(s in b.model for s in skip):
            continue
        if args.only and args.only.lower() not in f"{b.name} {b.provider} {b.model}".lower():
            continue
        seen.add(b.model)
        raw, times, problem = {}, [], ""
        for name, fn in (("tools", probe_tools), ("plan", probe_plan), ("verify", probe_verify)):
            try:
                raw[name], dt = fn(b)
                times.append(dt)
            except Exception as e:
                kind, _, detail = classify(e)
                problem = f"{name}: {kind}"
                raw[name] = None
                if kind in ("rate_limit", "daily_quota", "not_on_free_tier", "model_gone", "auth", "network"):
                    break   # not the model's fault: don't score it on this
        if not times or any(v is None for v in raw.values()):
            print(f"{b.model:44} unavailable ({problem}) - kept previous result" if b.model in results
                  else f"{b.model:44} unavailable ({problem})")
            continue
        med = statistics.median(times)
        t, p, v = raw["tools"], raw["plan"], raw["verify"]
        fast = speed_score(med)
        roles = {"planner": round(0.75 * p + 0.25 * v, 1), "executor": round(0.8 * t + 0.2 * fast, 1),
                 "coder": round(0.5 * t + 0.5 * p, 1), "verifier": round(0.8 * v + 0.2 * p, 1), "fast": fast}
        results[b.model] = {"time": time.time(), "roles": roles, "raw": raw, "median_seconds": round(med, 2)}
        print(f"{b.model:44} tools {t:4.1f}  plan {p:4.1f}  verify {v:4.1f}  {med:5.1f}s")
    models.BENCH_FILE.parent.mkdir(parents=True, exist_ok=True)
    models.BENCH_FILE.write_text(json.dumps({"time": time.time(), "models": results}, indent=1), encoding="utf-8")
    print(f"\nSaved to {models.BENCH_FILE}\n")
    main_brains = build_brains(cfg)
    for b in main_brains:
        if not b.model and b.configured_model != "auto":
            b.model = b.configured_model
    print("Main brains: score per role (priors blended with measurements)")
    print(models.table(main_brains))


if __name__ == "__main__":
    main()
