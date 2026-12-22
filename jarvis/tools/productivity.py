"""Windows productivity: reminders / alarms / timers, battery alerts, running programs (processes) and CMD.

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
from ..core.scheduler import Scheduler
from ..util import truncate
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
        "$t.Item(0).AppendChild($x.CreateTextNode($env:JUNIOR_T))|Out-Null;"
        "$t.Item(1).AppendChild($x.CreateTextNode($env:JUNIOR_B))|Out-Null;"
        "$n=[Windows.UI.Notifications.ToastNotification]::new($x);"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
        "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe').Show($n)")
    env = dict(os.environ, JUNIOR_T=title[:120], JUNIOR_B=body[:400])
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


@tool("reminder",
      "Reminders, alarms and timers (they survive restarts; when one is due I show a Windows notification and say "
      "it; an alarm keeps ringing until the user says stop). action add: text (what to remind about), when ('in 20 "
      "minutes', '6:30pm', 'tomorrow 7am', 'friday 3pm', '2026-12-24 09:00'), kind reminder|alarm|timer|task, "
      "repeat none|hourly|daily|weekdays|weekly|'every 30 minutes'. kind task = a scheduled job (like a cron job): "
      "when it's due I DO what `text` says, as if the user had just asked (e.g. text 'check the gold market and give "
      "me a report', when '8am', repeat weekdays) - write text as the full request. list. cancel (id, or text "
      "words). snooze (id, default the one that just went off; minutes, default 10).",
      {"action": {"type": "string", "enum": ["add", "list", "cancel", "snooze"]},
       "text": {"type": "string"}, "when": {"type": "string"},
       "kind": {"type": "string", "enum": ["reminder", "alarm", "timer", "task"]},
       "repeat": {"type": "string"}, "id": {"type": "integer"}, "minutes": {"type": "number"}},
      ["action"], group="productivity")
def reminder(ctx, action: str, text: str = "", when: str = "", kind: str = "reminder", repeat: str = "none",
             id: int = 0, minutes: float = 10):
    s = scheduler(ctx)
    now = datetime.now()
    if action == "add":
        if not when:
            return "Error: say when (e.g. 'in 20 minutes', '6:30pm', 'tomorrow 7am')."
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
        try:
            item = s.add(kind or "reminder", text, due, repeat or "none")
        except ValueError as e:
            return f"Error: {e}"
        left = due - now
        mins = int(left.total_seconds() // 60)
        span = (f"{mins // 60}h {mins % 60}m" if mins >= 60 else f"{mins} min" if mins else
                f"{int(left.total_seconds())} s")
        return f"Set: {_fmt(item, now)} (in {span})."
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
            "secure system", "audiodg.exe", "spoolsv.exe", "msmpeng.exe", "sihost.exe", "ctfmon.exe", "conhost.exe"}


def _junior_pids() -> set[int]:
    """Junior itself: this process, its Python launcher and the Edge WebView2 processes that draw it. (Programs
    Junior merely started for you - Notepad, a script - can still be ended.)"""
    import psutil
    me = psutil.Process(os.getpid())
    pids = {me.pid}
    try:
        pids |= {c.pid for c in me.children(recursive=True) if _safe(c.name).lower() == "msedgewebview2.exe"}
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


def _end_question(a, ctx):
    if (a.get("action") or "") != "end":
        return None
    procs = _matches(a.get("name", ""), a.get("pid", 0))
    if not procs:
        return None      # the tool will say it found nothing
    names = sorted({(p.name() if p.is_running() else "?") for p in procs})
    pids = ", ".join(str(p.pid) for p in procs[:8]) + ("…" if len(procs) > 8 else "")
    return (f"End {', '.join(names)} ({len(procs)} process{'es' if len(procs) > 1 else ''}: PID {pids})? "
            "Anything unsaved in it is lost.")


@tool("processes",
      "Running programs (like Task Manager). list: the top ones by cpu or memory (sort), or those whose name "
      "contains `name`. info: details for a pid. end: stop a program by pid or exact name (e.g. chrome) - asks "
      "first, tries a clean close then forces it. Never ends Windows' own core processes or me.",
      {"action": {"type": "string", "enum": ["list", "info", "end"]}, "name": {"type": "string"},
       "pid": {"type": "integer"}, "sort": {"type": "string", "enum": ["cpu", "memory"]},
       "limit": {"type": "integer"}},
      ["action"], group="productivity", confirm=_end_question)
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
        mine = _junior_pids()
        for p in procs:
            if p.pid in mine:
                return "Not run: that's me (Junior). To close my browser use browser action hide."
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


# ── CMD ──
CMD_READ_ONLY = re.compile(r"^\s*(dir|type|echo|ver|vol|where|tree|findstr|whoami|hostname|ipconfig|systeminfo|"
                           r"ping|tracert|nslookup|netstat|tasklist|driverquery|getmac|path)\b", re.I)


def cmd_read_only(command: str) -> bool:
    from .shell import DANGER
    return bool(CMD_READ_ONLY.match(command)) and not DANGER.search(command) and "&" not in command


@tool("run_cmd",
      "Run a classic Command Prompt (cmd.exe) command and get its output - for batch files and cmd-only commands. "
      "Prefer run_powershell for everything else. Changes need approval like PowerShell.",
      {"command": {"type": "string"}, "cwd": {"type": "string"},
       "timeout_seconds": {"type": "integer", "description": "Default 60"}},
      ["command"], group="productivity")
def run_cmd(ctx, command: str, cwd: str = "", timeout_seconds: int = 60):
    from ..util import run_process
    from .shell import kills_junior
    if kills_junior(command):
        return ("Not run: that command would also stop me (I run as Python and draw myself with Edge WebView2). "
                "Use processes end with a specific program instead.")
    folder = os.path.expanduser(cwd) if cwd else os.path.expanduser("~")
    if not os.path.isdir(folder):
        return f"Error: no folder {folder}."
    code, out, err = run_process(f'cmd.exe /d /s /c "{command}"', timeout=min(int(timeout_seconds or 60), 600),
                                 cwd=folder)
    out = truncate(((out or "") + ("\n" + err if (err or "").strip() else "")).strip(), 12000)
    return f"(exit code {code})\n{out}" if out else f"(exit code {code}, no output)"
