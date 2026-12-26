"""Windows productivity: reminders / alarms / timers, battery alerts and running programs (processes).

Calendar lives in the `google` tool (Google Calendar). The new Outlook app on this laptop has no automation
interface, so Outlook's calendar isn't wired up.
"""
from __future__ import annotations

import os
import re
import subprocess
import time
from datetime import datetime

from ..core import when as when_
from ..core.scheduler import Scheduler, alike
from ..util import truncate
from ..core import trust
from . import tool

_SCHED: Scheduler | None = None


def scheduler(ctx=None) -> Scheduler:
    """The running scheduler (the HUD's), or one on the data folder for a plain command-line run."""
    global _SCHED
    s = ctx.extra.get("scheduler") if ctx is not None else None
    if s is not None:
        return s
    if _SCHED is None:
        from ..config import DATA
        _SCHED = Scheduler(DATA / "schedule.db")
    return _SCHED


def windows_notification(title: str, body: str) -> bool:
    """A Windows toast (Action Center) through PowerShell's built-in WinRT access: nothing to install.
    The text goes in through environment variables, so it is never parsed as code."""
    script = (
        "[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]"
        "|Out-Null;"
        "$x=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
        "[Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$t=$x.GetElementsByTagName('text');"
        "$t.Item(0).AppendChild($x.CreateTextNode($env:ANGELIC_T))|Out-Null;"
        "$t.Item(1).AppendChild($x.CreateTextNode($env:ANGELIC_B))|Out-Null;"
        "$n=[Windows.UI.Notifications.ToastNotification]::new($x);"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
        "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe').Show($n)")
    from ..core.redact import without_keys
    env = dict(without_keys(), ANGELIC_T=title[:120], ANGELIC_B=body[:400])
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], env=env,
                           capture_output=True, timeout=20, creationflags=0x08000000)
        return r.returncode == 0
    except Exception:
        return False


def _fmt(item: dict, now: datetime | None = None) -> str:
    due = datetime.fromtimestamp(item["due"])
    rep = f", repeats {item['repeat']}" if item["repeat"] != "none" else ""
    return f"#{item['id']} {item['kind']} {when_.say_time(due, now)}: {item['text']}{rep}"


_ASKED_SCHEDULE = re.compile(r"\b(schedule|cron|every\s+(?:\d+\s+)?(?:hour|day|morning|evening|night|week|weekday|monday|tuesday|wednesday|thursday|friday|saturday|sunday|minute)|daily|weekly|hourly|automatically\s+at)\b", re.I)


_REMIND = re.compile(r"\bremind\w*\b|\b(?:don'?t|do not|never) let me forget\b|\bso (?:that )?i (?:don'?t|won'?t) forget\b|\b(?:nudge|ping) me to\b|\bhelp me remember\b", re.I)
_FOR_ME = r"(?:send|tell|give|show|read|email|mail|message|bring|get|find|write|make|prepare|play) (?:it (?:to )?)?me\b(?! to\b)"
_NEXT_WISH = re.compile(rf"[.;!?\n]\s+|,?\s+(?:and|then)\s+(?:also\s+|then\s+)?(?=(?:every|each|at \d|by yourself)\b|{_FOR_ME})", re.I)
# Nobody but the person can do these, however the job was worded
_ONLY_A_PERSON = re.compile(r"^\W*(?:(?:it'?s time )?to |please |go and )*(?:water|drink|eat|pray|sleep|wash|bath\w*|shower|brush|exercise|stretch|walk|feed|rest|stand up|iron|cook|sweep|"
                            r"take (?:(?:my|your|the|a|an|his|her|some)\s+)?(?:\w+ )?(?:medicines?|medication|pills?|tablets?|drugs?|vitamins?|insulin|break|bath|shower|nap|walk|rest)|"
                            r"go to (?:the )?(?:bed|sleep|gym|church|mosque|school|work|class|market|bank|doctor|hospital))\b", re.I)
_MOVES = re.compile(r"\b(?:move|change|shift|push|postpone|reschedule|bring (?:it )?forward|put (?:it )?(?:off|back)|make (?:it|that|this)|instead|rather|earlier|edit|update|correct)\b", re.I)


def _said(ctx) -> str:
    """The request as the user put it. (A model's wording counts here too: this only chooses between a reminder and a job, it is no yes.)"""
    try:
        from . import request_of
        return trust.words(ctx) or request_of(ctx)
    except Exception:
        return ""


def _true_kind(ctx, kind: str, text: str) -> str:
    """"Remind me to water the plant" is a reminder, whatever the model made of it: a `task` is work that Angelic does himself."""
    kind = (kind or "reminder").strip().lower()
    if kind == "reminder" and re.search(r"\bwake\b.{0,12}\b(?:me|up|user|them)\b", text or "", re.I):
        return "alarm"                           # a sleeper needs a ringing one, not a sentence said once
    if kind != "task":
        return kind
    if _REMIND.match((text or "").strip()) or _ONLY_A_PERSON.match(text or ""):
        return "reminder"
    # Which of the user's wishes is this item for? "Remind me to water the plant, and every morning send me the news" has one of each
    wishes = [w for w in _NEXT_WISH.split(_said(ctx)) if w and w.strip()]
    mine = trust.words_in(text)
    if not wishes or not mine:
        return kind
    best = max(wishes, key=lambda w: (len(mine & trust.words_in(w)), bool(_REMIND.search(w))))
    m = _REMIND.search(best)
    # "remind me of the gold price" is for Angelic to look up; "remind me to check it" is for the user
    if not m or re.match(r"(?:(?!\bto\b).){0,40}?\b(?:what|how|(?:of|about) the (?:\w+ )?(?:latest|current|price|weather|news|score))\b", best[m.end():], re.I) or re.search(_FOR_ME, best, re.I):
        return kind
    return "reminder"


def _as_reminder(text: str) -> str:
    """"Remind me to water the plant" -> "water the plant": he says "Reminder: ..." himself."""
    return re.sub(r"^\W*(?:please )?remind (?:me|us|the user|them|him|her)(?: (?:to|about|that|of))?\s+(?=\S)", "", (text or "").strip(), flags=re.I)


def _when_and_repeat(when: str, repeat: str) -> tuple[str, str]:
    """"every weekday at 7:15" says how often too, and a repeat like "every monday" names the day."""
    given, told = (repeat or "").strip().lower(), when_.repeat_in(when)
    if told or given in ("", "none", "no", "once", "never"):
        return when, told or "none"
    known = given if when_.valid_repeat(given) else when_.repeat_in(given) or given
    if known == "weekly" and when_.names_day(given) and not when_.names_day(when):
        when = f"{given} {when}"
    return when, known


def _job_question(a, ctx):
    """A scheduled job runs later on its own: confirm unless the user explicitly asked for a schedule/cron. The same for a change that gives a job other
    work, and for any change once outside text was read that the user's own words don't speak of."""
    if a.get("action") == "change":
        said, new = trust.words(ctx), str(a.get("new_text") or "")
        item = scheduler(ctx).get(int(a.get("id") or 0)) or next(iter(scheduler(ctx).find(str(a.get("text") or ""))), None)
        job = a.get("kind") == "task" or bool(item and item["kind"] == "task" and a.get("kind") in (None, "", "task") and (new or a.get("id") and a.get("text")))
        if job and not (_ASKED_SCHEDULE.search(said) and not trust.of(ctx).tainted) or trust.of(ctx).tainted and not (_MOVES.search(said) or trust.WANTS_PLAN.search(said)):
            what = new or (a.get("text") if a.get("id") else "") or (item["text"] if item else "")
            return f"Change {_fmt(item) if item else 'a reminder'}{' to ' + str(a['when']) if a.get('when') else ''}{', ' + str(a['repeat']) if a.get('repeat') else ''}?\n\"{str(what)[:300]}\""
        return None
    if a.get("action") != "add" or _true_kind(ctx, a.get("kind"), str(a.get("text") or "")) != "task" or _ASKED_SCHEDULE.search(trust.words(ctx)) and not trust.of(ctx).tainted:
        return None
    rep = f", {a['repeat']}" if a.get("repeat") not in (None, "", "none") else ""
    return f"Do this by myself at {a.get('when')}{rep}?\n\"{str(a.get('text') or '')[:300]}\""


def _span(due: datetime, now: datetime) -> str:
    left = (due - now).total_seconds()
    mins = int(left // 60)
    return f"{mins // 60}h {mins % 60}m" if mins >= 60 else f"{mins} min" if mins else f"{int(left)} s"


@tool("reminder",
      "Reminders, alarms and timers (they survive restarts; when one is due I show a Windows notification and say "
      "it; an alarm keeps ringing until the user says stop). action add: text (what to remind about), when ('in 20 "
      "minutes', '6:30pm', 'half past 6', 'tomorrow 7am', 'friday 3pm', 'every weekday at 7:15', '2026-12-24 09:00'), kind reminder "
      "(the default: the USER does it; every 'remind me to ...' is one, repeating or not)|alarm|timer|task, "
      "repeat none|hourly|daily|weekdays|weekly|'every 30 minutes'. kind task = a scheduled job (like a cron job), only for work I can do MYSELF: "
      "when it's due I DO what `text` says, as if the user had just asked (e.g. text 'check the gold market and give "
      "me a report', when '8am', repeat weekdays) - write text as the full request. change = move or reword one that is already set, "
      "keeping its number (never add a second one for that): id, or text = words from it, plus what is new: when ('8 am' keeps its day), repeat, new_text, kind. "
      "list. cancel (id, or text words). snooze (id, default the one that just went off; minutes, default 10). "
      "another=true with add: only when they want a second one with the same words at another time.",
      {"action": {"type": "string", "enum": ["add", "change", "list", "cancel", "snooze"]},
       "text": {"type": "string"}, "when": {"type": "string"},
       "kind": {"type": "string", "enum": ["reminder", "alarm", "timer", "task"]},
       "repeat": {"type": "string"}, "id": {"type": "integer"}, "minutes": {"type": "number"},
       "new_text": {"type": "string"}, "another": {"type": "boolean"}},
      ["action"], group="productivity", confirm=_job_question)
def reminder(ctx, action: str, text: str = "", when: str = "", kind: str = "", repeat: str = "",
             id: int = 0, minutes: float = 0, new_text: str = "", another: bool = False):
    s = scheduler(ctx)
    now = datetime.now()
    if action == "add":
        if not when and minutes:                 # "timer, 20 minutes" without the word for it
            when = f"in {float(minutes):g} minutes"
        if not when:
            return "Error: say when (e.g. 'in 20 minutes', '6:30pm', 'tomorrow 7am')."
        asked, kind = kind, _true_kind(ctx, kind, text)
        if kind == "reminder":
            text = _as_reminder(text)
        when, repeat = _when_and_repeat(when, repeat)
        try:
            due = when_.parse(when, now)
        except ValueError as e:
            return f"Error: {e}. Ask the user if unsure."
        if due <= now:
            return f"Error: {due:%Y-%m-%d %H:%M} has already passed."
        if kind == "timer" and not text:
            text = f"{when.strip()} timer"
        if not text:
            return "Error: say what the reminder is for."
        # The same words again: they want the one that is there at another time, or it is already set. (Timers and alarms may be many: "wake me at 6 and at 7")
        many = kind == "timer" or kind == "alarm" and not _MOVES.search(_said(ctx))
        same = [] if many else [i for i in s.pending() if i["kind"] != "timer" and alike(text, i["text"])]
        if same and any(abs(i["due"] - due.timestamp()) < 60 and i["repeat"] == repeat for i in same):
            return f"Already set, so I added nothing: {_fmt(next(i for i in same if abs(i['due'] - due.timestamp()) < 60 and i['repeat'] == repeat), now)}."
        if same and (not another or _MOVES.search(_said(ctx))):
            return (f"Error: not added, because this is already set: {'; '.join(_fmt(i, now) for i in same[:3])}. To move or reword it use action change with id {same[0]['id']}"
                    + (f" and when '{when.strip()}'" if len(same) == 1 else "") + ". Only if they want both, add it again with another=true.")
        try:
            item = s.add(kind, text, due, repeat)
        except ValueError as e:
            return f"Error: {e}"
        due = datetime.fromtimestamp(item["due"])
        return f"Set: {_fmt(item, now)} (in {_span(due, now)})." + (" (Stored as a reminder for them, not as a job for me.)" if asked == "task" and kind == "reminder" else "")
    if action == "change":
        targets = [s.get(id)] if id else s.find(text) if text else s.pending()
        targets = [t for t in targets if t and t["status"] == "pending"]
        if not targets:
            return "Error: no pending reminder matches that. Use list to see them."
        if len(targets) > 1:
            return "More than one matches - which one?\n" + "\n".join(_fmt(t, now) for t in targets)
        old = targets[0]
        words = (new_text or (text if id else "")).strip()
        if not new_text and (when or repeat or minutes) and alike(words, old["text"], part=True):
            words = ""                           # they only named it again ("the plant one"): no new wording
        if not when and minutes:
            when = f"in {float(minutes):g} minutes"
        rep = ""
        if repeat.strip().lower() in ("none", "no", "once", "never"):
            rep = "none"                         # (said on purpose here: it is to stop repeating)
        elif when or repeat:
            when, rep = _when_and_repeat(when, repeat)
            rep = "" if rep == "none" else rep
        if not (when or rep or words or kind):
            return "Error: say what to change: when, repeat, new_text or kind."
        due = None
        if when.strip():
            try:
                due = when_.move(datetime.fromtimestamp(old["due"]), when, rep or old["repeat"], now)
            except ValueError as e:
                return f"Error: {e}. Ask the user if unsure."
            if due <= now:
                return f"Error: {due:%Y-%m-%d %H:%M} has already passed."
        new_kind = _true_kind(ctx, kind, words or old["text"]) if kind else ""
        try:
            item = s.change(old["id"], due, rep or None, words or None, new_kind or None)
        except ValueError as e:
            return f"Error: {e}"
        if item is None:
            return "Error: it has just gone off. Set a new one."
        return f"Changed: {_fmt(item, now)} (in {_span(datetime.fromtimestamp(item['due']), now)}). It was {_fmt(old, now)}."
    if action == "list":
        items = s.pending()
        return "\n".join(_fmt(i, now) for i in items) if items else "No reminders, alarms or timers set."
    if action == "cancel":
        targets = [s.get(id)] if id else s.find(text)
        targets = [t for t in targets if t and t["status"] == "pending"]
        if not targets:
            return "Error: no pending reminder matches that. Use list to see them."
        if len(targets) > 1:
            return "More than one matches - which one?\n" + "\n".join(_fmt(t, now) for t in targets)
        s.cancel(targets[0]["id"])
        return f"Cancelled {_fmt(targets[0], now)}."
    if action == "snooze":
        hud = ctx.extra.get("hud")
        if hud is not None and hasattr(hud, "silence_alarm"):
            hud.silence_alarm()
        item = s.snooze(id or None, minutes or 10)
        return f"Snoozed: {_fmt(item, now)}." if item else "Error: nothing has gone off to snooze."
    return "Unknown action."


@tool("battery_alert",
      "Battery warnings (checked every minute, even while I'm busy): status shows the charge and the alert levels; "
      "set changes them - low (percent, default 20) and critical (default 10) warn when unplugged; full on/off "
      "says when it reaches 100% while plugged in (unplugging then helps battery health).",
      {"action": {"type": "string", "enum": ["status", "set"]}, "low": {"type": "integer"},
       "critical": {"type": "integer"}, "full": {"type": "string", "enum": ["on", "off"]}},
      ["action"], group="productivity")
def battery_alert(ctx, action: str, low: int = 0, critical: int = 0, full: str = ""):
    import psutil
    s = scheduler(ctx)
    if action == "set":
        if low:
            if not 5 <= int(low) <= 95:
                return "Error: low must be 5-95%."
            s.set_setting("battery_low", int(low))
        if critical:
            if not 2 <= int(critical) <= 50:
                return "Error: critical must be 2-50%."
            s.set_setting("battery_critical", int(critical))
        if full:
            s.set_setting("battery_full", full)
    lv = s.battery_levels()
    b = psutil.sensors_battery()
    now = (f"{b.percent:.0f}% {'plugged in' if b.power_plugged else 'on battery'}" if b else "no battery found")
    return (f"Battery {now}. I warn at {lv['low']}% (low) and {lv['critical']}% (critical) when unplugged"
            + (", and say when it's full while plugged in." if lv["full"] else "; full-charge alert is off."))


# ── running programs ──
CRITICAL = {"system", "system idle process", "registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe",
            "services.exe", "lsass.exe", "lsaiso.exe", "svchost.exe", "fontdrvhost.exe", "dwm.exe", "memory compression",
            "secure system", "audiodg.exe", "spoolsv.exe", "msmpeng.exe", "sihost.exe", "ctfmon.exe", "conhost.exe",
            "explorer.exe", "msedgewebview2.exe", "searchhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe"}


def _angelic_pids() -> set[int]:
    """Angelic itself: this process, its Python launcher, and its own helper children (WebView2, llama-server, overlay).
    (Ordinary programs or scripts started for the user can still be ended.)"""
    import psutil
    me = psutil.Process(os.getpid())
    pids = {me.pid}
    try:
        for c in me.children(recursive=True):
            nm = (_safe(c.name) or "").lower()
            if nm in ("msedgewebview2.exe", "llama-server.exe"):
                pids.add(c.pid)
            elif nm in ("python.exe", "pythonw.exe") and "angelic" in " ".join(_safe(c.cmdline) or []).lower():
                pids.add(c.pid)
        for p in me.parents():
            if p.name().lower() in ("python.exe", "pythonw.exe"):
                pids.add(p.pid)
    except psutil.Error:
        pass
    return pids


def _matches(name: str = "", pid: int = 0):
    import psutil
    if pid:
        try:
            return [psutil.Process(int(pid))]
        except psutil.Error:
            return []
    want = name.lower().strip()
    want = want if want.endswith(".exe") else want + ".exe"
    out = []
    for p in psutil.process_iter(["name"]):
        if (p.info["name"] or "").lower() == want:
            out.append(p)
    return out


@tool("processes",
      "Running programs (like Task Manager). list: the top ones by cpu or memory (sort), or those whose name "
      "contains `name`. info: details for a pid. end: stop a program by pid or exact name (e.g. chrome): "
      "tries a clean close then forces it. Never ends Windows' own core processes or me.",
      {"action": {"type": "string", "enum": ["list", "info", "end"]}, "name": {"type": "string"},
       "pid": {"type": "integer"}, "sort": {"type": "string", "enum": ["cpu", "memory"]},
       "limit": {"type": "integer"}},
      ["action"], group="productivity")
def processes(ctx, action: str, name: str = "", pid: int = 0, sort: str = "memory", limit: int = 15):
    import psutil
    if action == "list":
        procs = list(psutil.process_iter(["pid", "name", "memory_info"]))
        if name:
            procs = [p for p in procs if name.lower() in (p.info["name"] or "").lower()]
        if sort == "cpu":
            for p in procs:
                try:
                    p.cpu_percent(None)
                except psutil.Error:
                    pass
            time.sleep(0.8)
        rows = []
        cores = psutil.cpu_count() or 1
        for p in procs:
            try:
                cpu = p.cpu_percent(None) / cores if sort == "cpu" else 0.0
                mem = (p.info["memory_info"].rss if p.info["memory_info"] else 0) / 2**20
                rows.append((cpu, mem, p.info["pid"], p.info["name"] or "?"))
            except psutil.Error:
                continue
        rows.sort(key=lambda r: r[0] if sort == "cpu" else r[1], reverse=True)
        limit = max(1, min(int(limit or 15), 60))
        vm = psutil.virtual_memory()
        head = (f"CPU {psutil.cpu_percent(0.3):.0f}%, memory {vm.percent:.0f}% used "
                f"({vm.used / 2**30:.1f} of {vm.total / 2**30:.1f} GB). Top {min(limit, len(rows))} by {sort}"
                + (f" matching '{name}'" if name else "") + ":")
        return head + "\n" + "\n".join(f"{r[3]} (PID {r[2]}): {r[1]:.0f} MB" + (f", {r[0]:.1f}% CPU" if sort == "cpu"
                                                                                else "") for r in rows[:limit])
    if action == "info":
        try:
            p = psutil.Process(int(pid))
            with p.oneshot():
                return (f"{p.name()} (PID {p.pid}), status {p.status()}, started "
                        f"{datetime.fromtimestamp(p.create_time()):%Y-%m-%d %H:%M}, memory "
                        f"{p.memory_info().rss / 2**20:.0f} MB, threads {p.num_threads()}\npath: "
                        f"{_safe(p.exe)}\ncommand: {truncate(' '.join(_safe(p.cmdline) or []), 600)}")
        except (psutil.Error, ValueError) as e:
            return f"Error: {e}"
    if action == "end":
        procs = _matches(name, pid)
        if not procs:
            return f"Error: no running process {'PID ' + str(pid) if pid else repr(name)}."
        mine = _angelic_pids()
        for p in procs:
            if p.pid in mine:
                return "Not run: that's me (Angelic). To close my browser use browser action hide."
            try:
                if p.name().lower() in CRITICAL:
                    return f"Not run: {p.name()} is a core part of Windows; ending it could crash the laptop."
            except psutil.Error:
                pass
        if len(procs) > 25:
            return f"Not run: {len(procs)} processes match - be more specific (use a pid)."
        label = ", ".join(sorted({_safe(p.name) or "?" for p in procs}))
        for p in procs:
            try:
                p.terminate()
            except psutil.Error:
                pass
        gone, alive = psutil.wait_procs(procs, timeout=4)
        for p in alive:
            try:
                p.kill()
            except psutil.Error:
                pass
        gone2, alive2 = psutil.wait_procs(alive, timeout=3) if alive else ([], [])
        if alive2:
            return (f"Ended {len(gone) + len(gone2)} of {len(procs)}; {len(alive2)} wouldn't stop (it may need "
                    "administrator rights).")
        return f"Ended {label} ({len(procs)} process{'es' if len(procs) > 1 else ''})."
    return "Unknown action."


def _safe(fn):
    try:
        return fn()
    except Exception:
        return ""
