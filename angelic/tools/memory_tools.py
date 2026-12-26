"""Long-term memory tools."""
import re
import time

from ..memory import CATEGORIES, _whole, _words, outline, period, say
from ..core import wipe
from . import ask_if, request_of, tool

PAGE = 6300         # a longer answer would be summed up by a helper model (agent._run_call), and the exact words lost


@tool("remember", "Save a lasting fact about the user or their life (preferences, people, projects, routines, "
      "important details). Never save passwords or other secrets.",
      {"fact": {"type": "string"}, "category": {"type": "string", "enum": list(CATEGORIES)}},
      ["fact"])
def remember(ctx, fact: str, category: str = "other"):
    fid, was, like = ctx.memory.save_fact(fact, category)
    if not fid:
        return "Not saved: that looks like a password, code or other secret."
    if was:
        return f"Remembered (#{fid}). It replaces what I had: {was} (kept as history). Tell the user in a few words that it changed."
    return f"Remembered (#{fid})." + (" I also have: " + "; ".join(f"#{i} {t}" for i, t in like) + ". If the new one makes one of these untrue, use forget with its fact_id." if like else "")


def _with_before(mem, i: int) -> str:
    """What a fact said earlier, for "what was it before?"."""
    olds = mem.before(i)
    return f" (before: {'; '.join(t for _, t in olds[-2:])})" if olds else ""


def _pages(lines: list[str], page: int) -> str:
    """Every word, a page at a time."""
    parts, pages, now = [], [], ""
    for x in lines:
        while len(x) > PAGE - 200:         # a very long message is cut between two words
            cut = x.rfind(" ", PAGE - 900, PAGE - 200) + 1 or PAGE - 200
            parts.append(x[:cut])
            x = x[cut:]
        parts.append(x)
    for p in parts:
        if now and len(now) + len(p) + 1 > PAGE:
            pages.append(now)
            now = ""
        now += ("\n" if now else "") + p
    pages.append(now)
    page = max(1, min(int(page or 1), len(pages)))
    return pages[page - 1] + (f"\n[page {page} of {len(pages)}: page={page + 1} for more]" if page < len(pages) else "")


@tool("recall", "Your memory: facts about the user and every past conversation, word for word. query = words to look for; when = a day or period "
      "('yesterday', 'last Tuesday', 'the 24th', 'from 1 Dec to 5 Dec'), alone it lists all that was asked then; read = a message number (#) from the "
      "results: that whole conversation.",
      {"query": {"type": "string"}, "when": {"type": "string"}, "read": {"type": "integer"}, "page": {"type": "integer"}})
def recall(ctx, query: str = "", when: str = "", read: int = 0, page: int = 1):
    mem = ctx.memory
    if read:
        talk = mem.conversation(int(read))
        return _pages([say(m) for m in talk], page) if talk else f"There is no message #{read}."
    span = period(when) if when else None
    if when and span is None:
        return f"Error: couldn't tell which day '{when}' is. Try 'yesterday', '24 Dec', '2026-12-24' or 'from 1 Dec to 5 Dec'."
    if not when:                       # the date may stand in the question itself
        span = period(query)
        if span and not mem.find("", span[0], span[1], 1):
            span = None
    words = span[2] if span and not when else query
    with mem.vault.lock:               # the present question is no memory
        now = {m[0] for m in mem.vault.msgs[-3:] if m[2] == "user" and time.time() - m[1] / 1000 < 3 * 3600}
        now = {max(now)} if now else set()
    out, facts = [], mem.recall(query, k=10) if _words(query) else [] if when else mem.facts()[-40:]
    if facts:
        out.append("Facts:\n" + "\n".join(f"#{i} [{c}] {t}{_with_before(mem, i)}" for i, c, t in facts))
    if span and not _words(words):
        found = mem.find("", span[0], span[1], 100_000, now)
        if not found:
            return "\n\n".join([*out, f"Nothing was said on {span[3]}."])
        if sum(len(m[3]) + 30 for m in found) < PAGE - 500:
            return "\n\n".join([*out, f"{span[3]}, everything that was said:\n" + "\n".join(map(say, found))])
        from_ = 0
        for _ in range(max(1, int(page or 1)) - 1):         # the pages before this one
            asked = [i for i in range(from_, len(found)) if found[i][2] == "user"] or [from_]
            left = outline(found[from_:], PAGE - 300)[1]
            if not left:
                break
            from_ = asked[-left] if left <= len(asked) else asked[-1]
        text, left = outline(found[from_:], PAGE - 300)
        more = f"\n[{left} more requests: page={max(1, int(page or 1)) + 1}]" if left else ""
        return f"{span[3]}: {len(found)} messages. What was asked -> how it ended (cut short; read=# gives every word):\n{text}{more}"
    hits = mem.find(words, *(span[:2] if span else ()), k=8, skip=now) if _words(words) else []
    if not hits and span:
        hits = mem.find(re.sub(re.escape(when), "", query) if when else query, 0, 1 << 62, 6, now)
        if hits:
            out.append(f"(Nothing about that on {span[3]}; this is from other days.)")
    room, told, lines = PAGE - sum(map(len, out)) - 200, set(), []
    for n, h in enumerate(hits):       # the best ones with what was said just before and after
        for m in mem.around(h[0], 1) if n < 3 else [h]:
            line = say(m, 1500 if m[0] == h[0] else 400)
            if m[0] in told or m[0] in now or len(line) > room:
                continue
            told.add(m[0])
            room -= len(line) + 1
            lines.append(line)
        lines.append("")
    if any(lines):
        out.append("From past conversations (exact words, best first; read=# gives the whole talk):\n" + re.sub(r"\n{2,}", "\n--\n", "\n".join(lines)).strip("\n-"))
    return "\n\n".join(out) or "Nothing found in memory. If this is something about the user, simply say you don't know it; don't go looking through their files for it."


def _which(ctx, about: str) -> tuple[list[int], list[int]]:
    return ctx.memory.last_exchange() if about.strip().lower() in ("last", "that", "this", "it") else ctx.memory.about(about)


def _forget_question(a, ctx):
    about = str(a.get("about") or "").strip()
    if a.get("everything") or wipe.means_all(about):
        return wipe.question(ctx, bool(a.get("reminders"))) if wipe.ordered(ctx) else None      # (then `forget` itself says no)
    if not about:
        return ask_if(ctx, "ask_before_file_changes", f"Forget memory #{a.get('fact_id')}?")
    msgs, facts = _which(ctx, about)
    what = "what we just said" if about.lower() in ("last", "that", "this", "it") else f"everything about \"{about}\""
    return f"Forget {what} for good: {len(msgs)} messages and {len(facts)} facts? This can't be undone." if msgs or facts else None


def _forget_in_tasks(ctx, about: str) -> None:
    """The task list keeps requests and results too: the same words go out of there ("" = the task before this one)."""
    db = ctx.extra.get("taskdb")
    words = [_whole(w) for w in _words(about)]
    if db is None:
        return
    with db.lock:
        db.db.create_function("hits", -1, lambda *t: int(all(w.search(" ".join(str(db.box.text(x)) for x in t)) for w in words)), deterministic=True)
        db.db.execute("PRAGMA secure_delete=ON")                   # overwritten, not only marked as free
        ids = [r[0] for r in (db.db.execute("SELECT id FROM tasks WHERE hits(request, goal, result)") if words else
                              db.db.execute("SELECT id FROM tasks WHERE id<? ORDER BY id DESC LIMIT 1", (ctx.extra.get("task_id") or 0,)))]
        db.db.executemany("UPDATE tasks SET request='[forgotten]', goal='', result='' WHERE id=?", [(i,) for i in ids])
        db.db.executemany("UPDATE steps SET text='[forgotten]', done_when='', note='' WHERE task_id=?", [(i,) for i in ids])
        db.db.executemany("UPDATE actions SET args='{}', result='[forgotten]' WHERE task_id=?", [(i,) for i in ids])
        if words:
            db.db.execute("UPDATE actions SET args='{}', result='[forgotten]' WHERE hits(args, result)")
            db.db.execute("UPDATE steps SET text='[forgotten]', done_when='', note='' WHERE hits(text, done_when, note)")
        db.db.commit()
        db.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()


@tool("forget", "Delete from your memory for good. about = the name or words (everything said about it goes), or 'last' for what was just said; "
      "or fact_id = the number of one saved fact; or everything=true when the user wants ALL you keep about them deleted (memory, tasks, logs, voice, face, pictures; "
      "reminders=true takes the reminders along).", {"about": {"type": "string"}, "fact_id": {"type": "integer"}, "everything": {"type": "boolean"}, "reminders": {"type": "boolean"}},
      [], group="self", confirm=_forget_question)
def forget(ctx, about: str = "", fact_id: int = 0, everything: bool = False, reminders: bool = False):
    if everything or wipe.means_all(about):
        if not wipe.ordered(ctx):
            return "Not done: deleting everything needs the user's own clear words, typed or spoken now, like 'delete everything you know about me'. If they want that, ask them to say it so."
        return wipe.everything(ctx, reminders)
    if fact_id and not about:
        return "Forgotten." if ctx.memory.forget(int(fact_id)) else "No memory with that number."
    last = about.strip().lower() in ("last", "that", "this", "it")
    if not last and not _words(about):
        return "Error: say what to forget: a name, some words, or 'last'."
    msgs, facts = _which(ctx, about)
    if not msgs and not facts:
        if not last and ctx.memory.forget_history(about):
            ctx.memory.vault.renew()
            return "Forgotten for good: it was only left in what a fact said earlier."
        return "There was nothing about that in memory."
    m, f = ctx.memory.forget_these(msgs, facts, "" if last else about)
    note = ""
    try:
        _forget_in_tasks(ctx, "" if last else about)
        if not last:
            ctx.memory.sweep = lambda: _forget_in_tasks(ctx, about)
    except Exception as e:
        note = f" (My task list couldn't be cleaned: {e})"
    return f"Forgotten for good: {m} messages and {f} facts.{note} Backups the user saved with a passphrase still have them (my automatic daily copies are made anew without them), and my activity log may still name it. Don't repeat the words that were forgotten."


@tool("lesson",
      "Your training notebook: rules learned from the user's corrections, read before every request. add: save a "
      "rule the user gives you ('remember: always use my MT5 terminal, not TradingView') or a lesson from your "
      "own mistake; list; remove (index from list).",
      {"action": {"type": "string", "enum": ["add", "list", "remove"]}, "text": {"type": "string"},
       "index": {"type": "integer"}},
      ["action"], group="self")
def lesson(ctx, action: str, text: str = "", index: int = 0):
    from .. import lessons
    if action == "add":
        said = request_of(ctx)             # a casual remark is no rule: without the user's clear word it is asked about first
        if not lessons.lasting(said) and not re.search(r"\b(rules?|lessons?|remember|note|learn|keep in mind|don'?t forget|memori[sz]e)\b", said, re.I):
            if not ctx.confirm(f"Shall I keep this as a standing rule for every request? \"{re.sub(chr(10), ' ', text)[:200]}\""):
                return "Not saved: the user didn't ask for a lasting rule. Do it for this request only."
        return lessons.add(text, source="told")
    if action == "remove":
        return lessons.remove(int(index or 0))
    return lessons.listing()
