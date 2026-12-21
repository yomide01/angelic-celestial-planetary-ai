"""Long-term memory tools."""
import datetime

from ..memory import CATEGORIES
from . import tool


@tool("remember", "Save a lasting fact about the user or their life (preferences, people, projects, routines, "
      "important details). Never save passwords or other secrets.",
      {"fact": {"type": "string"}, "category": {"type": "string", "enum": list(CATEGORIES)}},
      ["fact"])
def remember(ctx, fact: str, category: str = "other"):
    fid = ctx.memory.remember(fact, category)
    return f"Remembered (#{fid})."


@tool("recall", "Search long-term memory and past conversations.", {"query": {"type": "string"}}, ["query"])
def recall(ctx, query: str):
    facts = ctx.memory.recall(query, k=10)
    msgs = ctx.memory.search_messages(query, k=5)
    out = []
    if facts:
        out.append("Facts:\n" + "\n".join(f"#{i} [{c}] {t}" for i, c, t in facts))
    if msgs:
        out.append("From past conversations:\n" + "\n".join(
            f"{datetime.datetime.fromtimestamp(ts):%Y-%m-%d} {role}: {content[:300]}" for ts, role, content in msgs))
    return "\n\n".join(out) or "Nothing found in memory."


@tool("forget", "Delete a saved fact by its number.", {"fact_id": {"type": "integer"}}, ["fact_id"],
      confirm=lambda a, ctx: __import__("jarvis.tools", fromlist=["ask_if"]).ask_if(
          ctx, "ask_before_file_changes", f"Forget memory #{a.get('fact_id')}?"))
def forget(ctx, fact_id: int):
    return "Forgotten." if ctx.memory.forget(int(fact_id)) else "No memory with that number."


@tool("lesson",
      "Your training notebook: rules learned from the user's corrections, read before every request. add: save a "
      "rule the user gives you ('remember: always use my MT5 terminal, not TradingView') or a lesson from your "
      "own mistake; list; remove (index from list).",
      {"action": {"type": "string", "enum": ["add", "list", "remove"]}, "text": {"type": "string"},
       "index": {"type": "integer"}},
      ["action"])
def lesson(ctx, action: str, text: str = "", index: int = 0):
    from .. import lessons
    if action == "add":
        return lessons.add(text, source="told")
    if action == "remove":
        return lessons.remove(int(index or 0))
    return lessons.listing()