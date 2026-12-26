"""Angelic looks after the laptop by himself: a round twice a day, while nobody is using it.

What he does without asking can't hurt: leftover temporary files nobody has touched for a week and that were there before the laptop last
started, and his own old screenshots. Documents, pictures and the like are left alone wherever they are. What needs a decision (a
full drive, a full Recycle Bin, a new program that starts with Windows, protection that is off, a sick disk) he only tells you.
Every round is written down in data/care.json, so "what did you do for my laptop?" has a true answer.
"""
from __future__ import annotations

import json
import logging
import os
import stat
import tempfile
import threading
import time
from pathlib import Path

import psutil

from .config import DATA

log = logging.getLogger("angelic.care")
FILE = DATA / "care.json"
WEEK = 7 * 86400
# somebody's work, even in a temporary folder
KEEP = {".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".pdf", ".odt", ".rtf", ".csv", ".jpg", ".jpeg", ".png", ".heic", ".mp4", ".mov", ".mkv", ".mp3", ".wav", ".psd", ".ai", ".blend",
        ".zip", ".rar", ".7z", ".py", ".js", ".ts", ".ipynb", ".sql", ".db", ".sqlite", ".kdbx", ".pem", ".key", ".txt", ".md"}
HANDS_OFF = ("claude", "angelic", "vscode", "code", "wsl", "docker")

CHECK = r"""
$ErrorActionPreference='SilentlyContinue'
$d=Get-MpComputerStatus
$c=@(Get-WinEvent -FilterHashtable @{LogName='Application';ProviderName='Application Error';Id=1000;StartTime=(Get-Date).AddDays(-2)} -MaxEvents 30 | ForEach-Object { $_.Properties[0].Value })
$p=@(Get-PhysicalDisk | Where-Object { $_.HealthStatus -ne 'Healthy' } | ForEach-Object { "$($_.FriendlyName): $($_.HealthStatus)" })
$b=(New-Object -ComObject Shell.Application).Namespace(10).Items() | Measure-Object -Property Size -Sum
[pscustomobject]@{ protection=$d.RealTimeProtectionEnabled; signatures=$d.AntivirusSignatureAge; crashes=$c; sick=$p; bin=[double]$b.Sum } | ConvertTo-Json -Compress -Depth 3
"""


def _plain(path: str) -> bool:
    """A real file or folder, not a link to somewhere else."""
    s = os.lstat(path)
    return not stat.S_ISLNK(s.st_mode) and not getattr(s, "st_file_attributes", 0) & 0x400


def sweep(folder: str | Path, before: float, keep=KEEP, hands_off=HANDS_OFF) -> tuple[int, int]:
    """Remove files in it that were last touched before that moment. Returns (how many, bytes). Whatever is in use stays."""
    count = size = 0

    def tidy(here: str, top: bool) -> bool:                  # True if it is empty now
        nonlocal count, size
        empty = True
        try:
            entries = list(os.scandir(here))
        except OSError:
            return False
        for e in entries:
            try:
                if top and e.name.lower().startswith(hands_off) or not _plain(e.path):
                    empty = False
                elif e.is_dir(follow_symlinks=False):
                    old = os.lstat(e.path).st_ctime < before
                    if tidy(e.path, False) and old:
                        os.rmdir(e.path)
                    else:
                        empty = False
                else:
                    s = os.lstat(e.path)
                    if max(s.st_mtime, s.st_ctime) >= before or os.path.splitext(e.name)[1].lower() in keep:
                        empty = False
                        continue
                    os.unlink(e.path)
                    count, size = count + 1, size + s.st_size
            except OSError:
                empty = False
        return empty
    tidy(str(folder), True)
    return count, size


class Caretaker:
    def __init__(self, hud):
        self.hud = hud
        self.cfg = getattr(hud, "hcfg", None) or {}
        self.kept = {"rounds": [], "startup": None}
        try:
            self.kept.update(json.loads(FILE.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            pass
        self.working = False

    @property
    def last(self) -> float:
        return self.kept["rounds"][-1]["at"] if self.kept["rounds"] else 0.0

    def _tell(self, kind: str, what: str, weight: int = 1, days: float = 3):
        mind = self.hud.ctx.extra.get("initiative")
        if mind:
            mind.notice("care: " + kind, what, weight, days * 86400)

    # ── the round ──
    def tidy(self) -> list[str]:
        """The harmless cleaning. Returns what was done, in words."""
        done, old = [], min(time.time() - WEEK, psutil.boot_time())
        n, size = sweep(tempfile.gettempdir(), old)
        if n:
            done.append(f"removed {n:,} leftover temporary files older than a week ({size / 1e6:.0f} MB)")
        shots = DATA / "captures"
        if shots.is_dir():
            n, size = sweep(shots, time.time() - 14 * 86400, keep=frozenset(), hands_off=())
            if n:
                done.append(f"removed {n} of my own old screenshots ({size / 1e6:.0f} MB)")
        return done

    def check(self) -> list[str]:
        """What isn't right, in words. Each finding is also passed to his initiative, which picks the moment to say it."""
        from . import laptop
        from .util import run_powershell
        found = []

        def say(kind, what, weight=1, days=3.0):
            found.append(what)
            self._tell(kind, "While looking after the laptop you found this: " + what, weight, days)
        try:
            _, out = run_powershell(CHECK, timeout=60)
            s = json.loads(out[out.index("{"):out.rindex("}") + 1])
        except (ValueError, OSError) as e:
            log.info("part of the check didn't work: %s", e)
            s = {}
        if s.get("protection") is False:
            say("protection", "Windows Defender's live protection is switched off.", 2, 1)
        if (s.get("signatures") or 0) > 7 and s.get("signatures") < 60000:
            say("signatures", f"Windows Defender's virus list is {s['signatures']} days old; updating it needs some data.", 1, 4)
        for x in s.get("sick") or []:
            say("disk", f"Windows says the disk isn't healthy ({x}). Important files should be copied somewhere else.", 3, 1)
        apps = s.get("crashes") or []
        worst = max(set(apps), key=apps.count, default="")
        if worst and apps.count(worst) >= 3:
            say("crash " + worst, f"{worst} has crashed {apps.count(worst)} times in the last two days.", 1, 3)
        if (s.get("bin") or 0) > 3e9:
            say("bin", f"The Recycle Bin holds {s['bin'] / 1e9:.1f} GB. Emptying it can't be undone, so it stays until you say 'empty the bin'.", 1, 7)
        free = psutil.disk_usage("C:\\")
        if free.free < 12e9:
            say("space", f"Drive C has {free.free / 1e9:.1f} GB left of {free.total / 1e9:.0f} GB.", 1, 5)
        up = (time.time() - psutil.boot_time()) / 86400
        if up > 9:
            say("restart", f"The laptop hasn't been restarted for {up:.0f} days; a restart would make it quicker.", 1, 5)
        now = set(laptop.startup_items().split("\n"))
        was, self.kept["startup"] = self.kept.get("startup"), sorted(now)
        for x in sorted(now - set(was or now))[:2]:
            say("startup " + x[:40], f"Something new starts together with Windows since the last look: {x[:160]}", 2, 30)
        return found

    def round(self) -> str:
        """Clean, check, write it down. Returns the report."""
        if self.working:
            return "I'm in the middle of a round right now."
        self.working = True
        try:
            t0 = time.time()
            done, found = self.tidy(), self.check()
            self.kept["rounds"] = [*self.kept["rounds"][-59:], {"at": t0, "done": done, "found": found}]
            tmp = FILE.with_suffix(".new")
            tmp.write_text(json.dumps(self.kept, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, FILE)
            log.info("looked after the laptop in %.0fs: %s | %s", time.time() - t0, "; ".join(done) or "nothing to clean", "; ".join(found) or "all well")
            self.hud.him("feel", "cared", done=done, found=found)
            did = "I " + " and ".join(done) + "." if done else "There was nothing worth cleaning."
            return did + (" What I noticed: " + " ".join(found) if found else " Protection, disk, start-up programs and crashes: all in order.")
        finally:
            self.working = False

    def report(self, rounds: int = 6) -> str:
        if not self.kept["rounds"]:
            return "I haven't made a round yet: I do it when the laptop is resting, or now if you say so."
        out = []
        for r in self.kept["rounds"][-rounds:]:
            out.append(f"{time.strftime('%A %d %b %H:%M', time.localtime(r['at']))}: " + ("; ".join(r["done"]) or "nothing needed cleaning") + ". " +
                       ("Found: " + " ".join(r["found"]) if r["found"] else "Protection, disk, start-up programs and crashes: all in order."))
        return "\n".join(out)

    # ── by himself ──
    def due(self, idle: float) -> bool:
        from .cooling import watch
        b = psutil.sensors_battery()
        return (not watch.easy and time.time() - self.last > float(self.cfg.get("care_every_hours", 12)) * 3600 and idle > 240 and not self.hud.busy
                and (b is None or b.power_plugged or b.percent > 45) and psutil.cpu_percent(None) < 50)

    def spare(self):
        """Short of memory: his own small model is the first to go."""
        local = getattr(self.hud.router, "local", None)
        if local is not None and local.running and not local.busy and not self.hud.busy and psutil.virtual_memory().available < 450e6 and self.hud.router.mode == "online":
            log.info("memory is short: my own small model makes room")
            local.stop()

    def start(self):
        if self.cfg.get("look_after_laptop", True):
            threading.Thread(target=self._run, name="care", daemon=True).start()

    def _run(self):
        from .hud import winutil
        while not getattr(self.hud, "quitting", False):
            time.sleep(60)
            try:
                self.spare()
                if self.due(winutil.idle_seconds()):
                    self.round()
            except Exception:
                log.exception("looking after the laptop")
                time.sleep(1800)
