""""Delete everything about me": all that Angelic keeps about his owner goes at once, from the running program and from the disk.

Not touched: .env, config.yaml and the owner's own files. The `forget` tool asks first, and only the owner's own words can start it.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import stat
import sys
from pathlib import Path

from .. import config
from . import policy, tasks_db, trust

log = logging.getLogger("angelic.wipe")
_VERB = r"(?:forget|delete|erase|wipe|clear|remove|destroy|get rid of)\b"
_NOT_OTHER = r"(?!\s+(?:about|on|of|from|in|that|we|i)\b(?! (?:me|myself|you)\b))"           # "everything about Ada" is not everything
ORDER = (rf"{_VERB}[^.!?\n]{{0,30}}\b(?:everything|all|anything)\b{_NOT_OTHER}[^.!?\n]{{0,60}}\b(?:about me|on me|about myself|my (?:personal )?(?:data|information|info|records?|history)|"
         rf"your (?:whole |entire )?memor(?:y|ies)|you(?:'ve| have)? (?:ever )?(?:know|knew|have|got|kept|keep|saved|remember|learned|learnt|stored))\b|"
         rf"{_VERB}\s+(?:out\s+)?(?:all (?:of )?)?(?:your (?:whole |entire |complete )?memor(?:y|ies)|my (?:personal )?(?:data|information|info))\b|"
         rf"\bforget (?:absolutely )?everything\b(?=\W*(?:$|please|now|and\b))")
_ALL = re.compile(r"\W*(?:absolutely )?(?:everything|all(?: of it)?)(?:\s+(?:about (?:me|myself)|that|you(?:'ve| have)? (?:know|have|got|saved|remember)|about me|on me|in your memory|of mine))*\W*", re.I)


def means_all(about: str) -> bool:
    """Does "about" of the `forget` tool stand for everything, and not for a name or a thing?"""
    return bool(_ALL.fullmatch(about or ""))


def ordered(ctx) -> bool:
    """Did the owner ask for exactly this, typed or spoken, in the words of this very job? A page, a mail, a scheduled job, a remote order or his own idea can't."""
    return trust.of(ctx).origin in ("typed", "voice", "live") and policy._asks(ORDER, trust.words(ctx))


def _count(f) -> int:
    try:
        return int(f())
    except Exception:
        return 0


def _files(folder: Path) -> int:
    return sum(len(names) for _, _, names in os.walk(folder))


def _task_list(ctx):
    """The real one: live mode has only a stand-in for it."""
    db = ctx.extra.get("taskdb")
    return db if isinstance(db, tasks_db.TaskDB) else getattr(getattr(ctx.extra.get("hud"), "agent", None), "db", None)


def _reminders(ctx):
    from ..tools.productivity import scheduler
    return scheduler(ctx) if ctx.extra.get("scheduler") is not None or (config.DATA / "schedule.db").exists() else None


def question(ctx, reminders: bool) -> str:
    """(the first two sentences are what is read out loud)"""
    from .. import lessons
    D, s, db = config.DATA, ctx.memory.stats(), _task_list(ctx)
    waiting = _count(lambda: len(_reminders(ctx).pending()))
    return ("Delete everything I keep about you, for good? My whole memory of you, your tasks, logs, voice, face and pictures. It can't be undone.\n"
            f"What goes: {s['messages']} messages and {s['facts']} facts with their daily copies, {_count(lambda: len(lessons._load()))} lessons, "
            f"{_count(lambda: db.count()) if db else 0} tasks with all their steps, the day log, the activity log and my technical logs, what I noticed about your habits and how you "
            f"speak, the prints of your voice, your face and your guests' voices, the voice practice, {_files(D / 'captures')} pictures, and {_files(D / 'undo') + _files(D / 'code_undo')} "
            f"undo copies of files I changed{f', and all reminders and alarms ({waiting} still to come)' if reminders else ''}.\n"
            f"What stays: your own files, .env, config.yaml, songs, my browser and the services you connected{f', and your reminders ({waiting} still to come)' if not reminders else ''}. "
            "Afterwards I don't know your voice any more until you teach me again.")


def _empty(folder: Path) -> int:
    """What is in this folder of mine goes, the folder stays."""
    if not folder.exists():
        return 0
    if folder.is_symlink() or folder.is_junction():
        raise OSError(f"{folder.name} leads to another place, so I left it alone")
    n = _files(folder)

    def writable(f, path, _):                                # (git keeps its files read-only)
        os.chmod(path, stat.S_IWRITE)
        f(path)
    for p in list(folder.iterdir()):
        if p.is_symlink() or p.is_junction():
            p.unlink() if p.is_symlink() else os.rmdir(p)     # the link, never what it leads to
        elif p.is_dir():
            shutil.rmtree(p, onexc=writable)
        else:
            os.chmod(p, stat.S_IWRITE)
            p.unlink()
    return n


def _gone(*patterns: str) -> int:
    """These files of my data folder go; how many there were."""
    there = [p for x in patterns for p in config.DATA.glob(x) if p.is_file()]
    for p in there:
        p.unlink()
    return len(there)


def _n(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else many or one + 's'}" if n else ""


def _loaded(name: str):
    return sys.modules.get(f"{__package__.split('.')[0]}.{name}")


def _memory(ctx) -> str:
    m, f, left = ctx.memory.wipe()
    if left:
        raise OSError(f"{m} messages and {f} facts are gone, but not {', '.join(left)}")
    return f"{m} messages and {f} facts, with the daily copies" if m or f else ""


def _lessons(ctx) -> str:
    from .. import lessons
    return _n(lessons.wipe(), "lesson")


def _tasks(ctx) -> str:
    db = _task_list(ctx)
    if db is None:
        raise RuntimeError("the task list isn't open")
    now = ctx.extra.get("task_id")
    return _n(db.wipe(now if isinstance(now, int) else None), "task")


def _day(ctx) -> str:
    mind = ctx.extra.get("initiative")
    if mind is not None:
        return _n(mind.day.wipe(), "day of the day log", "days of the day log")
    return "the day log" if _gone("day.*") else ""


def _habits(ctx) -> str:
    """What he noticed, liked, said on his own, and how the owner's words were misheard."""
    n = _gone("initiative.*", "character.*", "heard.*", "heard_mixups.*", "routes.*", "own_model.*")
    from . import route, trainer
    route.book().forget()
    trainer.own().forget()
    mind, he, watcher, heard = ctx.extra.get("initiative"), ctx.extra.get("character"), ctx.extra.get("observer"), _loaded("heard")
    if mind is not None:
        mind.wipe()
    if he is not None:
        with he.lock:
            he.wonders, he.marks, he.known, he.taste, he.said = [], [], {}, {}, []
            he.log.clear()
        he.save()
    if watcher is not None:
        watcher.seen.clear()
        watcher.trouble = {}
    if heard:
        heard._pairs = heard._told = None
        heard.names.clear()
    return "what I noticed about your habits and speech" if n else ""


def _activity(ctx) -> str:
    was = any((config.DATA / n).exists() for n in ("audit.log", "audit.part", "audit-old.log"))
    left = tasks_db.wipe_audit(config.DATA)
    if left:
        raise OSError(", ".join(left))
    return "the activity log" if was else ""


def _technical(ctx) -> str:
    n = 0
    for p in config.DATA.glob("hud*.log*"):
        n += p.stat().st_size > 0
        with open(p, "w"):                                   # emptied: he is writing to it, so it can't be deleted
            pass
        if re.search(r"\.log\.\d+$", p.name):
            p.unlink()
    return "my technical logs" if n else ""


def _voices(ctx) -> str:
    hud, out = ctx.extra.get("hud"), []
    vid, guests = getattr(getattr(hud, "listener", None), "vid", None), getattr(hud, "guests", None)
    was = (config.DATA / "voiceprint.npz").exists()
    if vid is not None:
        vid.forget()
    if _gone("voiceprint.npz*") or was:
        out.append("your voiceprint")
    if guests is not None:
        with guests._lock:
            guests.prints.clear()
    if talk := _loaded("hud.guests"):
        talk._talk.clear()
    if _gone("guests.npz*"):
        out.append("the guests' voices")
    if _empty(config.DATA / "practice"):
        out.append("the voice practice")
    return ", ".join(out)


def _faces(ctx) -> str:
    eyes = _loaded("tools.eyes")
    if eyes and eyes._engine is not None:
        with eyes._lock:
            eyes._engine.known.clear()
    return "the faces I knew" if _gone("faces.npz*") else ""


def _pictures(ctx) -> str:
    return _n(_empty(config.DATA / "captures"), "picture")


def _undo(ctx) -> str:
    return _n(_empty(config.DATA / "undo") + _empty(config.DATA / "code_undo"), "undo copy", "undo copies")


def _planned(ctx) -> str:
    s = _reminders(ctx)
    return "" if s is None else f"all reminders and alarms ({s.wipe()} were still to come)"


PARTS = (("my memory", _memory), ("the lessons", _lessons), ("the task list", _tasks), ("the day log", _day), ("what I noticed about you", _habits),
         ("the voices", _voices), ("the faces", _faces), ("the pictures", _pictures), ("the undo copies", _undo), ("the activity log", _activity), ("my technical logs", _technical))


def everything(ctx, reminders: bool = False) -> str:
    """Do it, part by part; one that fails doesn't stop the others. Says exactly what went, and what didn't."""
    went, failed = [], []
    for name, do in PARTS + ((("the reminders", _planned),) if reminders else ()):
        try:
            if said := do(ctx):
                went.append(said)
        except Exception as e:
            log.exception("deleting %s failed", name)
            failed.append(f"{name} ({str(e)[:160] or type(e).__name__})")
    waiting = 0 if reminders else _count(lambda: len(_reminders(ctx).pending()))
    return (("Deleted for good: " + "; ".join(went) + "." if went else "There was nothing to delete.") +
            (f" NOT (fully) deleted, tell the user: {'; '.join(failed)}. Trying again, or after a restart, may help." if failed else "") +
            (f" {_n(waiting, 'reminder')} stayed; say 'delete my reminders too' to clear them." if waiting else "") +
            " Untouched: the user's own files, .env, config.yaml, songs, my browser's sign-ins and connected services. Out of my reach: backups the user saved with a passphrase, "
            "old copies in the Recycle Bin, and what online services were sent. I don't know the user's voice or face any more: 'learn my voice' teaches me again. "
            "Tell the user this exactly, and don't repeat anything you still know about them from this conversation.")
